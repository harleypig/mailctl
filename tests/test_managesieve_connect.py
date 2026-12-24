"""How long connecting to the filter server may wait, and what a failure on
the way is called (#690), and what is refused before TLS starts (#693).

These tests check that a wait on a real socket ends. A scripted socket
cannot show that, so they connect to a loopback port. The limits are a
fraction of a second, injected through the session's own arguments.
"""

import contextlib
import hashlib
import inspect
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable

import pytest
from sievelib.managesieve import Client

from mailctl import MailctlError
from mailctl.cli import main
from mailctl.components.managesieve.client import (
    SieveAuthenticationError,
    SieveConnectionError,
    SieveSession,
)
from mailctl.config import Secret, password_refused

# Seconds. STALL is the limit a test expects to be reached, LATE a delay
# longer than STALL, and HOLD a limit no test should reach.
STALL = 0.3
LATE = 0.8
HOLD = 8.0

GREETING = b'"IMPLEMENTATION" "x"\r\n"SASL" "PLAIN"\r\n"STARTTLS"\r\nOK\r\n'
LOOPBACK = "127.0.0.1"

Answer = Callable[[socket.socket, list[bytes]], None]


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
@pytest.fixture
def serve():
    """Start a server that greets one client, then does what it is given;
    return its port and the lines it received."""
    with contextlib.ExitStack() as stack:

        def start(
            answer: Answer, greeting: bytes = GREETING
        ) -> tuple[int, list[bytes]]:
            received: list[bytes] = []
            listener = stack.enter_context(socket.create_server((LOOPBACK, 0)))

            def run() -> None:
                # The client hanging up first is how several tests end.
                with contextlib.suppress(OSError):
                    client, _ = listener.accept()

                    with client:
                        client.settimeout(HOLD)
                        client.sendall(greeting)
                        answer(client, received)

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            stack.callback(thread.join, HOLD)

            return listener.getsockname()[1], received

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
def session(
    port: int,
    tls: str = "none",
    timeout: float = HOLD,
    connect_timeout: float = HOLD,
    login_timeout: float = HOLD,
) -> SieveSession:
    return SieveSession(
        LOOPBACK,
        port,
        "user@example.com",
        lambda: Secret("not-a-real-password"),
        tls=tls,
        timeout=timeout,
        connect_timeout=connect_timeout,
        login_timeout=login_timeout,
    )


# ----------------------------------------------------------------------------
def reply(line: bytes, after: float = 0.0) -> Answer:
    """Answer the first command with ``line``, ``after`` seconds later, then
    wait for the client to say more or go."""

    def answer(client: socket.socket, received: list[bytes]) -> None:
        received.append(client.recv(4096))
        time.sleep(after)
        client.sendall(line)

        while said := client.recv(4096):
            received.append(said)

    return answer


# ############################################################################
# Connecting
# ############################################################################


# ----------------------------------------------------------------------------
def test_an_address_that_never_answers_is_given_up_on(unanswered):
    """Red if the wait is left to the operating system, whose own limit is
    over two minutes."""
    started = time.monotonic()

    with pytest.raises(SieveConnectionError) as caught:
        session(unanswered, connect_timeout=STALL).open()

    assert STALL <= time.monotonic() - started < HOLD / 2
    assert caught.value.code == "connection_failed"


# ----------------------------------------------------------------------------
def test_each_address_is_given_the_limit(serve, unanswered, monkeypatch):
    """Red if one address that never answers uses up the wait of the next,
    which would have logged in."""
    port, _ = serve(reply(b"OK\r\n"))

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (LOOPBACK, at))
            for at in (unanswered, port)
        ],
    )

    with session(port, timeout=STALL, connect_timeout=STALL) as opened:
        assert opened.client is not None


# ############################################################################
# STARTTLS
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_refused_starttls_is_not_a_refused_login(serve):
    """Red if it is coded ``auth_failed``: no login was sent, and the
    password would be forgotten and asked for again."""
    port, received = serve(reply(b'NO "TLS is not available"\r\n'))

    with pytest.raises(MailctlError) as caught:
        session(port, tls="starttls").open()

    assert caught.value.code == "tls_failed"
    assert not password_refused(caught.value)
    assert "STARTTLS" in str(caught.value)
    assert received == [b"STARTTLS\r\n"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tls", "code"), [("starttls", "tls_failed"), ("none", "auth_failed")]
)
def test_a_refusal_that_gives_no_reason_is_still_a_refusal(serve, tls, code):
    """RFC 5804 lets a ``NO`` stand alone. Red if reading its missing text
    raises an unexpected error instead."""
    port, _ = serve(reply(b"NO\r\n"))

    with pytest.raises(MailctlError) as caught:
        session(port, tls=tls).open()

    assert caught.value.code == code


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("tls", ["starttls", "ssl"])
def test_a_handshake_never_answered_is_a_tls_failure(serve, tls):
    """Red if it is coded ``connection_failed``: the server was reached,
    and TLS is what did not start."""

    def silent(client: socket.socket, _received: list[bytes]) -> None:
        if tls == "starttls":
            client.recv(4096)
            client.sendall(b"OK\r\n")

        while client.recv(4096):
            pass

    # Implicit TLS starts with the handshake, so the greeting has to go too.
    port, _ = serve(silent, greeting=GREETING * (tls == "starttls"))
    started = time.monotonic()

    with pytest.raises(SieveConnectionError) as caught:
        session(port, tls=tls, timeout=STALL).open()

    assert STALL <= time.monotonic() - started < HOLD / 2
    assert caught.value.code == "tls_failed"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("tls", ["starttls", "ssl"])
def test_a_failed_handshake_is_a_tls_failure(serve, tls):
    """The server answers the handshake with something that is not TLS. Red
    if it is coded ``connection_failed``, as an unreachable server is."""
    received = []

    def not_tls(client: socket.socket, _received: list[bytes]) -> None:
        if tls == "starttls":
            received.append(client.recv(4096))
            client.sendall(b"OK\r\n")

        received.append(client.recv(4096))
        client.sendall(b"this is not TLS\r\n")

    port, _ = serve(not_tls)

    with pytest.raises(MailctlError) as caught:
        session(port, tls=tls).open()

    assert caught.value.code == "tls_failed"
    assert b"AUTHENTICATE" not in b"".join(received)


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
def starts_tls(
    injected: bytes, inside: list[bytes], greeting: bytes = GREETING
) -> Answer:
    """Answer STARTTLS with ``injected`` in the same write as the OK, then
    say ``greeting`` over TLS, keeping in ``inside`` what the client says
    there."""

    def answer(client: socket.socket, received: list[bytes]) -> None:
        received.append(client.recv(4096))
        client.sendall(b"OK\r\n" + injected)

        context = anonymous(ssl.PROTOCOL_TLS_SERVER)

        with context.wrap_socket(client, server_side=True) as secure:
            secure.sendall(greeting)

            while said := secure.recv(4096):
                inside.append(said)
                secure.sendall(b"OK\r\n")

    return answer


# ----------------------------------------------------------------------------
@pytest.fixture
def trusting(monkeypatch):
    """Have the client accept :func:`starts_tls`'s server."""
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda: anonymous(ssl.PROTOCOL_TLS_CLIENT),
    )


# ----------------------------------------------------------------------------
def test_a_login_goes_out_over_tls(serve, trusting):
    """The server of the next test accepts a login when nothing is
    injected, so a refusal there is for the injected text."""
    inside: list[bytes] = []
    port, received = serve(starts_tls(b"", inside))

    with session(port, tls="starttls") as opened:
        assert opened.client is not None

    assert received == [b"STARTTLS\r\n"]
    assert inside[0].startswith(b"AUTHENTICATE")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "injected",
    [
        b'"IMPLEMENTATION" "forged"\r\n"SASL" "PLAIN"\r\nOK\r\n',
        b"\r\n",
        b"f",
    ],
    ids=["capabilities", "an-empty-line", "one-byte"],
)
def test_text_sent_before_tls_starts_is_refused(serve, trusting, injected):
    """Red if it is read as the server's first words over TLS, where a
    forged answer is believed and the login is sent (GHSA-m36c-mjgf-j579),
    or if the refusal is coded as an ordinary lost connection."""
    inside: list[bytes] = []
    port, received = serve(starts_tls(injected, inside))

    with pytest.raises(SieveConnectionError) as caught:
        session(port, tls="starttls").open()

    assert caught.value.code == "tls_failed"
    assert "unexpected text arrived before TLS started" in str(caught.value)
    assert "forged" not in str(caught.value)
    assert received == [b"STARTTLS\r\n"]
    assert inside == []


# ----------------------------------------------------------------------------
@pytest.fixture
def tampered(serve, monkeypatch, tmp_path):
    """The environment of a run whose STARTTLS is answered with more text
    than the OK."""
    port, _ = serve(reply(b"OK\r\nforged\r\n"))
    settings = {
        "MAILCTL_HOST": LOOPBACK,
        "MAILCTL_USER": "user@example.com",
        "MAILCTL_SIEVE_PORT": str(port),
        "MAILCTL_SIEVE_TLS": "starttls",
        "MAILCTL_PASSWORD": "not-a-real-password",
        "XDG_CONFIG_HOME": str(tmp_path),
    }

    for name, value in settings.items():
        monkeypatch.setenv(name, value)


# ----------------------------------------------------------------------------
def assert_only_warns(message: str) -> None:
    assert "somebody may be altering the connection" in message
    assert message.endswith("Try again from a network you trust.")
    assert "--sieve-tls" not in message
    assert "alternative" not in message


# ----------------------------------------------------------------------------
def test_the_cli_gives_no_settings_advice_for_injected_text(tampered, capsys):
    """Red if the provider's advice follows the warning: it sends the user
    to a setting, and buries what matters."""
    assert main(["filterset", "list"]) == 1

    assert_only_warns(capsys.readouterr().err.strip())


# ----------------------------------------------------------------------------
def test_the_json_error_gives_no_settings_advice_for_injected_text(
    tampered, capsys
):
    assert main(["filterset", "list", "--json"]) == 1

    error = json.loads(capsys.readouterr().err)["error"]

    assert error["code"] == "tls_failed"
    assert error["fields"] == {"login_sent": False}
    assert_only_warns(error["message"])


# ----------------------------------------------------------------------------
def test_the_api_gives_no_settings_advice_for_injected_text(tampered):
    with subprocess.Popen(
        [sys.executable, "-m", "mailctl.api"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as api:
        assert api.stdin is not None
        assert api.stdout is not None

        answer = {}

        for number, method in enumerate(["initialize", "filterset.list"]):
            request = {"jsonrpc": "2.0", "id": number, "method": method}
            print(json.dumps(request), file=api.stdin, flush=True)
            answer = json.loads(api.stdout.readline())

        api.stdin.close()

    error = answer["error"]["data"]["error"]

    assert error["code"] == "tls_failed"
    assert error["fields"] == {"login_sent": False}
    assert_only_warns(error["message"])


# ----------------------------------------------------------------------------
def test_a_capability_list_refused_over_tls_is_a_failure(serve, trusting):
    """Red if the refusal is passed over, as sievelib passes it over, and
    the login is tried with no capabilities known."""
    inside: list[bytes] = []
    port, _ = serve(starts_tls(b"", inside, greeting=b"NO\r\n"))

    with pytest.raises(SieveConnectionError, match="after TLS started"):
        session(port, tls="starttls").open()

    assert inside == []


# ----------------------------------------------------------------------------
# The source of the sievelib method that ``_start_tls`` stands in for.
STARTTLS_SHA256 = (
    "ae9b01bf835c9bea2a1b7a26acf3f1c1e9b1e237ed4abf7df4d27fa517c45fc1"
)


@pytest.mark.skipif(
    not os.environ.get("GITHUB_ACTIONS"),
    reason="only CI installs the newest sievelib on every run",
)
def test_sievelib_has_not_changed_its_own_starttls():
    """mailctl sends STARTTLS itself, so a fix sievelib makes to its own
    method does not reach it. Red when a release changes that method."""
    source = inspect.getsource(vars(Client)["_Client__starttls"])

    assert hashlib.sha256(source.encode()).hexdigest() == STARTTLS_SHA256, (
        "sievelib changed Client.__starttls: compare with _start_tls in "
        "mailctl/components/managesieve/client.py, then update the hash"
    )


# ############################################################################
# A refusal that is not UTF-8
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("tls", ["starttls", "none"])
def test_a_refusal_that_is_not_utf8_is_coded_and_not_quoted(serve, tls):
    """The refusal of STARTTLS, then of the login. Red if the decoding
    error escapes, or if what the server sent is shown: it may repeat what
    it was sent, the login included."""
    port, _ = serve(reply(b'NO "sent-back \xff\xfe"\r\n'))

    with pytest.raises(MailctlError) as caught:
        session(port, tls=tls).open()

    shown = "".join(traceback.format_exception(caught.value))

    assert caught.value.code == "connection_failed"
    assert "UTF-8" in str(caught.value)
    assert "sent-back" not in shown
    assert "0xff" not in shown


# ############################################################################
# The login
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_login_refused_late_is_a_refused_login(serve):
    """Red if it is ``connection_failed``: Dovecot holds back its answer to
    a login that follows a refused one."""
    port, _ = serve(reply(b'NO "Authentication failed."\r\n', after=LATE))

    with pytest.raises(SieveAuthenticationError) as caught:
        session(port, timeout=STALL).open()

    assert caught.value.code == "auth_failed"


# ----------------------------------------------------------------------------
def test_a_login_accepted_late_is_logged_in(serve):
    port, _ = serve(reply(b"OK\r\n", after=LATE))

    with session(port, timeout=STALL) as opened:
        assert opened.client is not None


# ----------------------------------------------------------------------------
def test_a_login_never_answered_is_a_lost_connection(serve):
    """The login's wait has an end too, and its own."""
    port, _ = serve(reply(b""))
    started = time.monotonic()

    with pytest.raises(SieveConnectionError) as caught:
        session(port, login_timeout=STALL).open()

    assert STALL <= time.monotonic() - started < HOLD / 2
    assert caught.value.code == "connection_failed"


# ----------------------------------------------------------------------------
def test_only_the_login_is_given_the_longer_wait(serve):
    """Red if a server that goes silent after the login is waited for as
    long as the login was."""
    port, received = serve(reply(b"OK\r\n"))

    with session(port, timeout=STALL) as opened:
        started = time.monotonic()

        with pytest.raises(MailctlError, match="LISTSCRIPTS failed"):
            opened.list_scripts()

        assert STALL <= time.monotonic() - started < HOLD / 2

    assert b"LISTSCRIPTS\r\n" in received
