"""What the mail connection does with text sent before TLS starts (#694).

imaplib and IMAPClient run for real here, over real TLS on a loopback port,
because which text imaplib keeps across the handshake differs between Python
versions (CVE-2026-115559), and no double would show it.
"""

import contextlib
import json
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import pytest

from mailctl import MailctlError
from mailctl.cli import main
from mailctl.components.imap.client import ImapSession, ImapTLSError
from mailctl.config import Secret

# Seconds; no wait in these tests should reach it.
HOLD = 8.0

# Seconds; long enough for the client to have read the OK and gone on.
LATE = 0.2

LOOPBACK = "127.0.0.1"
CAPABILITIES = b"IMAP4rev1 STARTTLS"
FORGED_FOLDER = b'* LIST () "." "INBOX.forged"\r\n'

# What the server says around its OK to STARTTLS. It is given the OK, and a
# function that returns the tag of the command that many places later.
Answer = Callable[[bytes, Callable[[int], bytes]], bytes]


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
@pytest.fixture(autouse=True)
def no_network():
    """Replaces the suite's guard: these tests need a socket, and every
    address in them is the loopback one."""


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def trusting(monkeypatch):
    """Have the client accept :class:`Server`'s TLS."""
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda *_args, **_kwargs: anonymous(ssl.PROTOCOL_TLS_CLIENT),
    )


@dataclass
class Server:
    """An IMAP server for one client, with one folder, ``INBOX``. It keeps
    the name of each command it reads, by whether TLS was on.

    ``capabilities`` is its answer over TLS to CAPABILITY, and ``late`` is
    sent in the clear, in a write of its own, after the OK to STARTTLS.
    """

    listener: socket.socket
    starttls: Answer
    implicit: bool = False
    capabilities: bytes = b"* CAPABILITY " + CAPABILITIES + b"\r\n"
    late: bytes = b""
    plain: list[bytes] = field(default_factory=list)
    secure: list[bytes] = field(default_factory=list)

    # ------------------------------------------------------------------------
    @property
    def port(self) -> int:
        return self.listener.getsockname()[1]

    # ------------------------------------------------------------------------
    def run(self) -> None:
        # The client hanging up is how a refusal ends.
        with contextlib.suppress(OSError):
            client, _ = self.listener.accept()

            with client:
                client.settimeout(HOLD)

                if self.implicit:
                    self.over_tls(client, greet=True)

                else:
                    client.sendall(b"* OK ready\r\n")
                    self.converse(client, self.plain)

    # ------------------------------------------------------------------------
    def over_tls(self, client: socket.socket, greet: bool = False) -> None:
        context = anonymous(ssl.PROTOCOL_TLS_SERVER)

        with context.wrap_socket(client, server_side=True) as secure:
            if greet:
                secure.sendall(b"* OK ready\r\n")

            self.converse(secure, self.secure)

    # ------------------------------------------------------------------------
    def converse(self, client: socket.socket, received: list[bytes]) -> None:
        answers = {
            b"CAPABILITY": (
                self.capabilities
                if received is self.secure
                else Server.capabilities
            ),
            b"LIST": b'* LIST () "." "INBOX"\r\n',
            b"LSUB": b'* LSUB () "." "INBOX"\r\n',
        }

        with client.makefile("rb") as lines:
            for line in lines:
                tag, name = line.split()[:2]
                received.append(name)
                done = tag + b" OK done\r\n"

                if name == b"STARTTLS":
                    client.sendall(self.starttls(done, after(tag)))

                    if self.late:
                        time.sleep(LATE)
                        client.sendall(self.late)

                    return self.over_tls(client)

                client.sendall(answers.get(name, b"") + done)


# ----------------------------------------------------------------------------
def after(tag: bytes) -> Callable[[int], bytes]:
    """imaplib's tags are four letters and a count, so anybody who has seen
    one knows the rest."""
    return lambda later: tag[:4] + str(int(tag[4:]) + later).encode()


# ----------------------------------------------------------------------------
@pytest.fixture
def serve():
    """Start a :class:`Server` that answers STARTTLS as it is told."""
    with contextlib.ExitStack() as stack:

        def start(
            starttls: Answer = lambda ok, _tag: ok, **settings
        ) -> Server:
            listener = stack.enter_context(socket.create_server((LOOPBACK, 0)))
            listener.settimeout(HOLD)
            server = Server(listener, starttls, **settings)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            stack.callback(thread.join, HOLD)

            return server

        yield start


# ----------------------------------------------------------------------------
def session(server: Server) -> ImapSession:
    return ImapSession(
        LOOPBACK,
        server.port,
        "user@example.com",
        lambda: Secret("not-a-real-password"),
        tls="ssl" if server.implicit else "starttls",
        connect_timeout=HOLD,
        read_timeout=HOLD,
        probe_timeout=HOLD,
    )


# ############################################################################
# A server nobody has altered
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_login_goes_out_over_starttls(serve):
    """The server of the tests below accepts a login when nothing is
    injected, so a refusal there is for the injected text."""
    server = serve()

    with session(server) as opened:
        assert opened.folders == ["INBOX"]

    assert server.plain == [b"CAPABILITY", b"STARTTLS"]
    assert b"LOGIN" in server.secure


# ----------------------------------------------------------------------------
def test_implicit_tls_is_unaffected(serve):
    server = serve(implicit=True)

    with session(server) as opened:
        assert opened.folders == ["INBOX"]

    assert server.plain == []
    assert b"LOGIN" in server.secure
    assert b"STARTTLS" not in server.secure


# ############################################################################
# Text after the OK to STARTTLS
# ############################################################################


# ----------------------------------------------------------------------------
def forged_answers(ok: bytes, tag: Callable[[int], bytes]) -> bytes:
    """Answers to the commands that follow: CAPABILITY and LOGIN."""
    return (
        ok
        + b"* CAPABILITY IMAP4rev1 FORGED\r\n"
        + tag(1)
        + b" OK done\r\n"
        + tag(2)
        + b" OK logged in\r\n"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "starttls",
    [
        forged_answers,
        lambda ok, _tag: ok + b"\r\n",
        lambda ok, _tag: ok + b"f",
    ],
    ids=["forged-answers", "an-empty-line", "one-byte"],
)
def test_text_after_the_ok_is_refused(serve, starttls):
    """Red if the extra text is read as the server's answer over TLS, if it
    is silently ignored, or if the refusal is coded as a lost connection.
    Which of these an unguarded run does depends on the Python version."""
    server = serve(starttls)

    with pytest.raises(ImapTLSError) as caught:
        session(server).open()

    assert caught.value.code == "tls_failed"
    assert "unexpected text arrived before TLS started" in str(caught.value)
    assert "FORGED" not in str(caught.value)
    assert server.plain == [b"CAPABILITY", b"STARTTLS"]
    assert server.secure == []


# ----------------------------------------------------------------------------
def test_text_that_arrives_after_the_check_is_refused(serve):
    """The text comes in a second write, so the TLS handshake meets it. Red
    if it is believed, or if the failure is coded as a lost connection. The
    message is not checked: where the text wins the race, it is the check's
    own."""
    server = serve(late=b"* CAPABILITY IMAP4rev1 FORGED\r\n")

    with pytest.raises(ImapTLSError) as caught:
        session(server).open()

    assert caught.value.code == "tls_failed"
    assert server.secure == []


# ----------------------------------------------------------------------------
def test_a_refused_starttls_sends_no_login(serve):
    server = serve(lambda ok, _tag: ok.replace(b" OK ", b" NO "))

    with pytest.raises(MailctlError) as caught:
        session(server).open()

    assert caught.value.code == "connection_failed"
    assert server.plain == [b"CAPABILITY", b"STARTTLS"]
    assert server.secure == []


# ############################################################################
# Text before the OK to STARTTLS
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_folder_named_before_tls_is_not_believed(serve):
    """Red if a folder sent in the clear joins the list read over TLS. The
    run goes on: a server may speak before its OK."""
    server = serve(lambda ok, _tag: FORGED_FOLDER + ok)

    with session(server) as opened:
        assert opened.folders == ["INBOX"]


# ----------------------------------------------------------------------------
def test_capabilities_named_before_tls_are_not_believed(serve):
    """The server names none over TLS. Red if the list sent in the clear is
    taken for its answer, and the login is sent."""
    server = serve(
        lambda ok, _tag: b"* CAPABILITY IMAP4rev1 FORGED\r\n" + ok,
        capabilities=b"",
    )

    with pytest.raises(MailctlError) as caught:
        session(server).open()

    assert caught.value.code == "connection_failed"
    assert server.secure == [b"CAPABILITY"]


# ############################################################################
# What the user is told
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def point_at(monkeypatch, tmp_path):
    """Set the environment of a run against a server. mailctl uses STARTTLS
    only on port 143, which a test cannot listen on, so this makes it treat
    the server's own port as 143."""

    def point(server: Server) -> int:
        port = server.port
        monkeypatch.setattr(
            "mailctl.providers.mxroute.imap.STARTTLS_PORT", port
        )
        settings = {
            "MAILCTL_HOST": LOOPBACK,
            "MAILCTL_USER": "user@example.com",
            "MAILCTL_IMAP_PORT": str(port),
            "MAILCTL_PASSWORD": "not-a-real-password",
            "XDG_CONFIG_HOME": str(tmp_path),
        }

        for name, value in settings.items():
            monkeypatch.setenv(name, value)

        return port

    return point


# ----------------------------------------------------------------------------
@pytest.fixture
def tampered(serve, point_at):
    """A run whose STARTTLS is answered with more text than the OK."""
    return point_at(serve(forged_answers))


# ----------------------------------------------------------------------------
def test_a_refused_starttls_says_no_login_was_sent(serve, point_at, capsys):
    """Red if a client is told to ask the user before it tries again."""
    point_at(serve(lambda ok, _tag: ok.replace(b" OK ", b" NO ")))

    assert main(["folder", "list", "--json"]) == 1

    error = json.loads(capsys.readouterr().err)["error"]

    assert error["code"] == "connection_failed"
    assert error["fields"] == {"login_sent": False}


# ----------------------------------------------------------------------------
def assert_only_warns(message: str) -> None:
    """The advice is looked for by its words: the message names the server's
    port, which is random and may hold the digits of another."""
    assert "somebody may be altering the connection" in message
    assert message.endswith("Try again from a network you trust.")
    assert "implicit TLS" not in message
    assert "settings" not in message


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("tampered")
def test_the_cli_gives_no_settings_advice(capsys):
    """Red if the provider's port advice follows the warning."""
    assert main(["folder", "list"]) == 1

    assert_only_warns(capsys.readouterr().err.strip())


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("tampered")
def test_the_json_error_gives_no_settings_advice(capsys):
    assert main(["folder", "list", "--json"]) == 1

    error = json.loads(capsys.readouterr().err)["error"]

    assert error["code"] == "tls_failed"
    assert error["fields"] == {"login_sent": False}
    assert_only_warns(error["message"])


# ----------------------------------------------------------------------------
def test_the_api_gives_no_settings_advice(tampered):
    """The API runs as a process of its own, so it is started with the port
    changed the way the fixture changes it here."""
    start = (
        "from mailctl.api import main\n"
        "from mailctl.providers.mxroute import imap\n"
        f"imap.STARTTLS_PORT = {tampered}\n"
        "main()"
    )

    with subprocess.Popen(
        [sys.executable, "-c", start],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as api:
        assert api.stdin is not None
        assert api.stdout is not None

        answer = {}

        for number, method in enumerate(["initialize", "folder.list"]):
            request = {"jsonrpc": "2.0", "id": number, "method": method}
            print(json.dumps(request), file=api.stdin, flush=True)
            answer = json.loads(api.stdout.readline())

        api.stdin.close()

    error = answer["error"]["data"]["error"]

    assert error["code"] == "tls_failed"
    assert error["fields"] == {"login_sent": False}
    assert_only_warns(error["message"])
