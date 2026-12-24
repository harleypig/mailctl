"""Whether a failed connection says that a login had been sent (#599).

A front-end may try a failed connection again by itself only where no login
was sent, or a wrong password would be sent over and over. So each failure
here is met on a real socket, against a server on the loopback address that
hangs up, or says nothing more, at the step a test names.

The mail server speaks implicit TLS, as port 993 does. The filter server
speaks plainly, since what is tested is not its TLS.
"""

import contextlib
import functools
import json
import signal
import socket
import ssl
import struct
import threading
import time
from collections.abc import Callable

import pytest

from mailctl import MailctlError
from mailctl.cli import main
from mailctl.components.imap.client import ImapSession
from mailctl.components.managesieve.client import SieveSession
from mailctl.config import Config, Secret
from mailctl.providers.mxroute import imap as mxroute_imap
from mailctl.providers.mxroute import managesieve as mxroute_managesieve

# Seconds. STALL is the limit a test expects to be reached, and HOLD one no
# test should reach.
STALL = 0.3
HOLD = 8.0

LOOPBACK = "127.0.0.1"
PASSWORD = "made-up-Pa55word-599"
SIEVE_GREETING = b'"SASL" "PLAIN"\r\n"STARTTLS"\r\nOK\r\n'

# What a server does, before or after it reads a login: it closes the
# connection, resets it, says nothing more, or sends a line.
CLOSE, RESET, SILENCE = "close", "reset", "silence"


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def no_network():
    """Replaces the suite's guard: these tests need a socket, and every
    address in them is the loopback one."""


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def no_hang():
    """Fail the test, rather than stall the suite, if a wait has no end."""

    def hung(_signum, _frame):
        raise AssertionError(f"still waiting after {HOLD}s")

    previous = signal.signal(signal.SIGALRM, hung)
    signal.setitimer(signal.ITIMER_REAL, HOLD)

    yield

    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, previous)


# ----------------------------------------------------------------------------
def anonymous(protocol: int) -> ssl.SSLContext:
    """A context for real TLS with no certificate on either side, so that no
    key has to be kept with the tests."""
    context = ssl.SSLContext(protocol)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers("AECDH-AES256-SHA:@SECLEVEL=0")

    return context


# ----------------------------------------------------------------------------
def finish(client: socket.socket, how: str | bytes) -> None:
    """End the conversation ``how`` says, or answer with that line."""
    if how == RESET:
        client.setsockopt(
            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
        )

    elif how == SILENCE:
        while client.recv(4096):
            pass

    elif isinstance(how, bytes):
        client.sendall(how)

        while client.recv(4096):
            pass


# ----------------------------------------------------------------------------
def mail_server(
    client: socket.socket, step: str, how: str | bytes, logins: list[bytes]
) -> None:
    """Speak IMAP up to ``step``, keeping any login read in ``logins``."""
    context = anonymous(ssl.PROTOCOL_TLS_SERVER)

    with context.wrap_socket(client, server_side=True) as secure:
        if step == "greeting":
            return finish(secure, how)

        secure.sendall(b"* OK ready\r\n")

        while line := secure.recv(4096):
            tag, command = line.split()[:2]

            if command == b"LOGIN":
                logins.append(line)

            if command == b"LOGIN" or step == "capability":
                return finish(
                    secure,
                    tag + b" " + how if isinstance(how, bytes) else how,
                )

            secure.sendall(
                b"* CAPABILITY IMAP4rev1\r\n" + tag + b" OK done\r\n"
            )


# ----------------------------------------------------------------------------
def filter_server(
    client: socket.socket, step: str, how: str | bytes, logins: list[bytes]
) -> None:
    """Speak ManageSieve up to ``step``, keeping any login read in
    ``logins``."""
    if step != "greeting":
        client.sendall(SIEVE_GREETING)
        line = client.recv(4096)

        if line.startswith(b"AUTHENTICATE"):
            logins.append(line)

    finish(client, how)


# ----------------------------------------------------------------------------
@pytest.fixture
def serve():
    """Start a server for one connection; return its port and the logins it
    read."""
    with contextlib.ExitStack() as stack:

        def start(
            speak: Callable[
                [socket.socket, str, str | bytes, list[bytes]], None
            ],
            step: str,
            how: str | bytes,
        ) -> tuple[int, list[bytes]]:
            listener = stack.enter_context(socket.create_server((LOOPBACK, 0)))
            logins: list[bytes] = []

            def run() -> None:
                # The client hanging up first is how several tests end.
                with contextlib.suppress(OSError):
                    client, _ = listener.accept()

                    with client:
                        client.settimeout(HOLD)
                        speak(client, step, how, logins)

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            stack.callback(thread.join, HOLD)

            return listener.getsockname()[1], logins

        yield start


# ----------------------------------------------------------------------------
@pytest.fixture
def unanswered():
    """The port of an address that never answers a connection attempt.

    Its accept queue is kept full, and Linux drops an attempt on a full
    queue without a word, as a firewall that discards packets does.
    """
    with contextlib.ExitStack() as stack:
        listener = stack.enter_context(socket.socket())
        listener.bind((LOOPBACK, 0))
        listener.listen(0)

        for _ in range(4):
            waiting = stack.enter_context(socket.socket())
            waiting.setblocking(False)
            waiting.connect_ex(listener.getsockname())

        time.sleep(0.05)

        yield listener.getsockname()[1]


# ----------------------------------------------------------------------------
@pytest.fixture
def refused_port() -> int:
    """A port nothing listens on."""
    with socket.create_server((LOOPBACK, 0)) as listener:
        return listener.getsockname()[1]


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    """Give both sessions waits of ``STALL``, and have the client accept
    :func:`mail_server`'s TLS."""
    monkeypatch.setattr(
        mxroute_imap,
        "ImapSession",
        functools.partial(
            ImapSession, connect_timeout=STALL, read_timeout=STALL
        ),
    )
    monkeypatch.setattr(
        mxroute_managesieve,
        "SieveSession",
        functools.partial(
            SieveSession,
            timeout=STALL,
            connect_timeout=STALL,
            login_timeout=STALL,
        ),
    )
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda *_args, **_kwargs: anonymous(ssl.PROTOCOL_TLS_CLIENT),
    )


# ----------------------------------------------------------------------------
def failure(half: str, port: int, sieve_tls: str = "none") -> MailctlError:
    """The error of opening ``half``'s server at ``port``."""
    config = Config(
        host=LOOPBACK,
        imap_host=LOOPBACK,
        imap_port=port,
        sieve_port=port,
        sieve_tls=sieve_tls,
        user="user@example.com",
    )
    config._password = Secret(PASSWORD)

    opening = (
        mxroute_imap.imap_session
        if half == "mail"
        else mxroute_managesieve.sieve_session
    )

    with pytest.raises(MailctlError) as caught, opening(config):
        pass

    assert PASSWORD not in str(caught.value)

    return caught.value


SERVERS = {"mail": mail_server, "filter": filter_server}
both_halves = pytest.mark.parametrize("half", list(SERVERS))


# ############################################################################
# Before the login
# ############################################################################


# ----------------------------------------------------------------------------
@both_halves
def test_a_refused_connection_sent_no_login(refused_port, half):
    error = failure(half, refused_port)

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is False
    assert "advice" in error.fields


# ----------------------------------------------------------------------------
@both_halves
def test_an_address_that_never_answers_was_sent_no_login(unanswered, half):
    started = time.monotonic()
    error = failure(half, unanswered)

    assert STALL <= time.monotonic() - started < HOLD / 2
    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is False


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", [CLOSE, RESET, SILENCE])
@pytest.mark.parametrize(
    ("half", "step"),
    [
        ("mail", "greeting"),
        ("mail", "capability"),
        ("filter", "greeting"),
        ("filter", "starttls"),
    ],
)
def test_a_hang_up_or_silence_before_the_login_says_none_was_sent(
    serve, half, step, how
):
    """Red if the error for a mail server that hangs up lacks the field. It
    is a different error from the one for a refused connection."""
    port, logins = serve(SERVERS[half], step, how)
    error = failure(
        half, port, sieve_tls="starttls" if step == "starttls" else "none"
    )

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is False
    assert logins == []


# ----------------------------------------------------------------------------
def test_an_unreadable_refusal_before_the_login_says_none_was_sent(serve):
    port, _ = serve(filter_server, "greeting", b'NO "\xff\xfe"\r\n')
    error = failure("filter", port)

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is False


# ############################################################################
# After the login
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", [CLOSE, RESET, SILENCE])
@both_halves
def test_a_hang_up_or_silence_after_the_login_never_says_none_was_sent(
    serve, half, how
):
    """Red if a client that retries automatically could resend a login the
    server may have judged. Today a hang-up by the mail server is reported
    as a refused login (#621)."""
    port, logins = serve(SERVERS[half], "login", how)
    error = failure(half, port)

    assert len(logins) == 1
    assert error.code == "auth_failed" or (
        error.code == "connection_failed"
        and error.fields["login_sent"] is True
    )

    if half == "filter" or how == SILENCE:
        assert error.code == "connection_failed"


# ----------------------------------------------------------------------------
def test_an_unreadable_answer_to_the_login_says_it_was_sent(serve):
    port, _ = serve(filter_server, "login", b'NO "\xff\xfe"\r\n')
    error = failure("filter", port)

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is True


# ----------------------------------------------------------------------------
@both_halves
def test_a_refused_password_is_still_a_refused_login(serve, half):
    port, _ = serve(SERVERS[half], "login", b'NO "no"\r\n')
    error = failure(half, port)

    assert error.code == "auth_failed"
    assert "login_sent" not in error.fields


# ############################################################################
# What a script sees
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_json_error_says_a_login_was_sent(
    serve, monkeypatch, tmp_path, capsys
):
    """The field is in the JSON, and the message's words do not mention it."""
    port, _ = serve(filter_server, "login", CLOSE)

    for name, value in {
        "MAILCTL_HOST": LOOPBACK,
        "MAILCTL_USER": "user@example.com",
        "MAILCTL_SIEVE_PORT": str(port),
        "MAILCTL_SIEVE_TLS": "none",
        "MAILCTL_PASSWORD": PASSWORD,
        "XDG_CONFIG_HOME": str(tmp_path),
    }.items():
        monkeypatch.setenv(name, value)

    assert main(["filterset", "list", "--json"]) == 1

    shown = capsys.readouterr()
    error = json.loads(shown.err)["error"]

    assert error["code"] == "connection_failed"
    assert error["fields"]["login_sent"] is True
    assert "login_sent" not in error["message"]
    assert PASSWORD not in shown.out + shown.err
