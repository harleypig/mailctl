"""Whether a failed connection says that a login had been sent (#599, #591).

A front-end may try a failed connection again by itself only where no login
was sent, or a wrong password would be sent over and over. So each failure
here is met on a real socket, against a server on the loopback address that
hangs up, or says nothing more, at the step a test names.

The mail server speaks implicit TLS, as port 993 does. The filter server
speaks plainly, except where a test is of TLS failing.
"""

import contextlib
import functools
import json
import os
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
from mailctl.components.managesieve.client import SieveClient, SieveSession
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
# connection, resets it, says nothing more, sends bytes that are not TLS
# inside a TLS connection, or sends a line.
CLOSE, RESET, SILENCE, GARBLE = "close", "reset", "silence", "garble"

# How each server says it is hanging up: a line answering no command.
BYES = {
    "mail": b"* BYE Too many connections\r\n",
    "filter": b'BYE "Too many connections"\r\n',
}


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

    elif how == GARBLE:
        os.write(client.fileno(), b"this is not a TLS record")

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
                if isinstance(how, bytes):
                    how = b"".join(
                        line if line.startswith(b"* ") else tag + b" " + line
                        for line in how.splitlines(keepends=True)
                    )

                return finish(secure, how)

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
def filter_server_over_tls(
    client: socket.socket, step: str, how: str | bytes, logins: list[bytes]
) -> None:
    """:func:`filter_server`, over implicit TLS."""
    context = anonymous(ssl.PROTOCOL_TLS_SERVER)

    with context.wrap_socket(client, server_side=True) as secure:
        filter_server(secure, step, how, logins)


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

SERVERS_OVER_TLS = {"mail": mail_server, "filter": filter_server_over_tls}

# How each half codes bytes that are not TLS, read once TLS has started. The
# filter half reports any failed read as a lost connection.
GARBLED_CODES = {"mail": "tls_failed", "filter": "connection_failed"}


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


# ----------------------------------------------------------------------------
@both_halves
def test_a_tls_failure_before_the_login_says_none_was_sent(serve, half):
    """#591. Red if ``tls_failed`` lacks the field."""
    port, logins = serve(SERVERS_OVER_TLS[half], "greeting", GARBLE)
    error = failure(half, port, sieve_tls="ssl")

    assert error.code == GARBLED_CODES[half]
    assert error.fields["login_sent"] is False
    assert logins == []


# ----------------------------------------------------------------------------
@both_halves
def test_a_failed_handshake_says_no_login_was_sent(serve, half):
    port, _ = serve(filter_server, "greeting", b"no TLS here\r\n")
    error = failure(half, port, sieve_tls="ssl")

    assert error.code == "tls_failed"
    assert error.fields["login_sent"] is False


# ############################################################################
# After the login
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", [CLOSE, RESET, SILENCE, "bye"])
@both_halves
def test_a_hang_up_or_silence_after_the_login_is_not_a_refusal(
    serve, half, how
):
    """#621. Red if it is reported as a refused login, which sends the user
    after a password nobody refused and drops one typed at a prompt; or if
    a client that retries automatically could resend the login."""
    port, logins = serve(
        SERVERS[half], "login", BYES[half] if how == "bye" else how
    )
    error = failure(half, port)

    assert len(logins) == 1
    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is True


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", [CLOSE, RESET, BYES["mail"]])
def test_a_mail_server_that_hangs_up_at_the_login_is_said_to(serve, how):
    """#621. Red if the message does not say the connection was lost, or
    advises checking the host and port of a server that was reached."""
    port, _ = serve(mail_server, "login", how)
    error = failure("mail", port)

    assert str(error).startswith(
        f"lost the connection to {LOOPBACK}:{port} during the login -- "
    )
    assert "advice" not in error.fields

    if how == BYES["mail"]:
        assert "Too many connections" in str(error)


# ----------------------------------------------------------------------------
@both_halves
def test_a_tls_failure_after_the_login_says_it_was_sent(serve, half):
    """#591. Red if ``tls_failed`` lacks the field, or says no login went
    out: a client could then send the password again without asking."""
    port, logins = serve(SERVERS_OVER_TLS[half], "login", GARBLE)
    error = failure(half, port, sieve_tls="ssl")

    assert len(logins) == 1
    assert error.code == GARBLED_CODES[half]
    assert error.fields["login_sent"] is True


# ----------------------------------------------------------------------------
def test_a_filter_login_tls_cannot_send_says_it_may_have_been_sent(
    serve, monkeypatch
):
    """#591. Red if the filter server's ``tls_failed`` lacks the field. TLS
    failing on a write is not something a server can be made to do on cue,
    so the write is replaced."""

    def fail(*_args):
        raise ssl.SSLError("the write failed")

    monkeypatch.setattr(SieveClient, "_Client__authenticate", fail)
    port, _ = serve(filter_server_over_tls, "login", CLOSE)
    error = failure("filter", port, sieve_tls="ssl")

    assert error.code == "tls_failed"
    assert error.fields["login_sent"] is True


# ----------------------------------------------------------------------------
def test_an_unreadable_answer_to_the_login_says_it_was_sent(serve):
    port, _ = serve(filter_server, "login", b'NO "\xff\xfe"\r\n')
    error = failure("filter", port)

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is True


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("then_hangs_up", [False, True])
@both_halves
def test_a_refused_password_is_still_a_refused_login(
    serve, half, then_hangs_up
):
    port, _ = serve(
        SERVERS[half],
        "login",
        b'NO "no"\r\n' + (BYES[half] if then_hangs_up else b""),
    )
    error = failure(half, port)

    assert error.code == "auth_failed"
    assert "login_sent" not in error.fields


# ----------------------------------------------------------------------------
def test_a_mail_server_that_says_bye_before_its_refusal_is_read_as_hung_up(
    serve,
):
    """#621. A known limit, not what a user would want: imaplib stops at the
    BYE, so the NO after it is never read. ``login_sent`` is what still keeps
    a client from sending the password again unasked."""
    port, _ = serve(mail_server, "login", BYES["mail"] + b'NO "no"\r\n')
    error = failure("mail", port)

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is True


# ----------------------------------------------------------------------------
def test_an_unreadable_answer_to_the_mail_login_is_not_a_lost_connection(
    serve,
):
    """Red if the message says the connection was lost, or quotes the
    answer, which may repeat what the server was sent."""
    port, _ = serve(mail_server, "login", b"hello there\r\n")
    error = failure("mail", port)

    assert error.code == "connection_failed"
    assert error.fields["login_sent"] is True
    assert "lost the connection" not in str(error)
    assert "could not be read" in str(error)
    assert "hello" not in str(error)


# ----------------------------------------------------------------------------
@both_halves
def test_a_refusal_met_while_handling_a_lost_connection_is_a_refusal(
    serve, half
):
    """#621. Python chains the error being handled to any raised meanwhile.
    Red if that earlier loss is taken for the reason the login failed."""
    port, _ = serve(SERVERS[half], "login", b'NO "no"\r\n')

    try:
        raise ConnectionResetError("an earlier connection")

    except ConnectionResetError:
        error = failure(half, port)

    assert error.code == "auth_failed"


# ############################################################################
# What a script sees
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("half", "how", "command"),
    [
        ("filter", CLOSE, ["filterset", "list"]),
        ("mail", CLOSE, ["folder", "list"]),
        ("mail", BYES["mail"], ["folder", "list"]),
    ],
    ids=["filter-close", "mail-close", "mail-bye"],
)
def test_the_json_error_says_a_login_was_sent(
    serve, monkeypatch, tmp_path, capsys, half, how, command
):
    """The field is in the JSON, and the message's words do not mention it.
    Red for the mail server if a hang-up is a refused login (#621)."""
    port, _ = serve(SERVERS[half], "login", how)

    for name, value in {
        "MAILCTL_HOST": LOOPBACK,
        "MAILCTL_USER": "user@example.com",
        "MAILCTL_IMAP_PORT": str(port),
        "MAILCTL_SIEVE_PORT": str(port),
        "MAILCTL_SIEVE_TLS": "none",
        "MAILCTL_PASSWORD": PASSWORD,
        "XDG_CONFIG_HOME": str(tmp_path),
    }.items():
        monkeypatch.setenv(name, value)

    assert main([*command, "--json"]) == 1

    shown = capsys.readouterr()
    error = json.loads(shown.err)["error"]

    assert error["code"] == "connection_failed"
    assert error["fields"]["login_sent"] is True
    assert "login_sent" not in error["message"]
    assert PASSWORD not in shown.out + shown.err
