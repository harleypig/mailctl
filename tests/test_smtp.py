"""Sending over SMTP: the layer-1 session and MXroute's side of it (#533).

Each test meets a real socket: a server on the loopback address that
answers from a script and records every line it is sent, so *sent once* is
counted at the server, not at a double of the client.

The password is made up for this file, and the servers that echo it back
are the point: a real one may quote the login line in its refusal.
"""

import base64
import contextlib
import signal
import socket
import ssl
import threading

import pytest

from mailctl import MailctlError
from mailctl.components import smtp as component
from mailctl.components.smtp.client import SmtpSession
from mailctl.config import Config, Secret
from mailctl.providers.mxroute import MxrouteTransport
from mailctl.providers.mxroute import smtp as mxroute_smtp
from mailctl.providers.mxroute.smtp import smtp_session

LOOPBACK = "127.0.0.1"
USER = "me@example.com"
PASSWORD = "made-up-Pa55word-533"
PLAIN = base64.b64encode(f"\0{USER}\0{PASSWORD}".encode()).decode()

SOURCE = b"Subject: hi\r\n\r\none\r\n.two\r\n"
FRIEND, OTHER = "friend@example.com", "other@example.com"

# What a scripted server does instead of answering: hang up, or say nothing.
HANG_UP, SILENCE = "hang up", "silence"

# Seconds: the limit a stalled exchange is expected to reach, and one no
# test should.
STALL, HOLD = 0.3, 10.0


# ############################################################################
# The server
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def no_network():
    """Replaces the suite's guard: every address here is the loopback."""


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
    """Real TLS with no certificate on either side, so no key is kept with
    the tests."""
    context = ssl.SSLContext(protocol)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers("AECDH-AES256-SHA:@SECLEVEL=0")

    return context


# What a server says to each command unless a test says otherwise.
ANSWERS = {
    "greeting": b"220 ready\r\n",
    "EHLO": b"250-here\r\n250-SIZE 1000000\r\n250 AUTH PLAIN LOGIN\r\n",
    "AUTH": b"235 welcome\r\n",
    "MAIL": b"250 ok\r\n",
    "RCPT": b"250 ok\r\n",
    "DATA": b"354 go on\r\n",
    "text": b"250 2.0.0 queued as ABC123\r\n",
    "RSET": b"250 ok\r\n",
    "NOOP": b"250 ok\r\n",
    "QUIT": b"221 bye\r\n",
}


class Server:
    """A submission server that answers from a table.

    ``commands`` is every command line it was sent, and ``texts`` every
    message. An answer is bytes, :data:`HANG_UP`, or :data:`SILENCE`; a key
    may be a whole command line, which wins over its verb.
    """

    def __init__(self, tls: str = "ssl", **answers):
        self.tls = tls
        self.answers = {
            said.lower(): answer
            for said, answer in {**ANSWERS, **answers}.items()
        }
        self.commands: list[str] = []
        self.texts: list[bytes] = []
        self.connections = 0
        self.listener = socket.create_server((LOOPBACK, 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                client, _ = self.listener.accept()

            except OSError:
                return

            self.connections += 1

            with contextlib.suppress(OSError), client:
                self._talk(client)

    def _wrap(self, client: socket.socket) -> socket.socket:
        return anonymous(ssl.PROTOCOL_TLS_SERVER).wrap_socket(
            client, server_side=True
        )

    def _talk(self, client: socket.socket) -> None:
        if self.tls == "ssl":
            client = self._wrap(client)

        with client:
            if not self._answer(client, "greeting"):
                return

            lines = client.makefile("rb")

            while line := lines.readline():
                command = line.decode().rstrip("\r\n")
                self.commands.append(command)

                if not self._answer(client, command):
                    return

                if command == "STARTTLS":
                    client = self._wrap(client)
                    lines = client.makefile("rb")

                elif command == "DATA" and self._goes_on():
                    self.texts.append(self._text(lines))

                    if not self._answer(client, "text"):
                        return

                elif command == "QUIT":
                    return

    def _goes_on(self) -> bool:
        return self.answers["data"].startswith(b"354")

    @staticmethod
    def _text(lines) -> bytes:
        text = b""

        while (line := lines.readline()) not in (b".\r\n", b""):
            text += line

        return text

    def _answer(self, client: socket.socket, command: str) -> bool:
        """Answer; False where the conversation is over."""
        # In any case: how smtplib writes one differs between Pythons.
        line = command.lower()
        answer = self.answers.get(
            line, self.answers.get(line.split(" ")[0], b"500 ?\r\n")
        )

        if answer == HANG_UP:
            return False

        if answer == SILENCE:
            while client.recv(4096):
                pass

            return False

        client.sendall(answer)

        return True

    def verbs(self) -> list[str]:
        return [command.split(" ")[0].upper() for command in self.commands]


# ----------------------------------------------------------------------------
@pytest.fixture
def server(monkeypatch):
    """Start servers with ``server(**answers)``; all are closed after."""
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda *_, **__: anonymous(ssl.PROTOCOL_TLS_CLIENT),
    )
    started = []

    def start(tls: str = "ssl", **answers) -> Server:
        started.append(Server(tls, **answers))

        return started[-1]

    yield start

    for each in started:
        each.listener.close()


# ----------------------------------------------------------------------------
def session(server: Server, password: str = PASSWORD, **limits) -> SmtpSession:
    return SmtpSession(
        LOOPBACK,
        server.port,
        USER,
        lambda: Secret(password),
        tls=server.tls,
        **limits,
    )


# ----------------------------------------------------------------------------
def config(server: Server) -> Config:
    made = Config(
        host=LOOPBACK, smtp_host=LOOPBACK, smtp_port=server.port, user=USER
    )
    made._password = Secret(PASSWORD)

    return made


# ----------------------------------------------------------------------------
@contextlib.contextmanager
def opened(server: Server, **limits):
    live = session(server, **limits)
    live.open()

    try:
        yield live

    finally:
        live.close()


# ----------------------------------------------------------------------------
def everything_in(error: BaseException) -> str:
    """The text of ``error`` and of everything chained to it."""
    seen, current = [], error

    while current is not None:
        seen += [str(current), repr(current), repr(vars(current))]
        current = current.__cause__ or current.__context__

    return "\n".join(seen)


# ############################################################################
# Logging in
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("tls", ["ssl", "starttls"])
def test_a_message_goes_out_after_a_login_over_tls(server, tls):
    here = server(
        tls,
        EHLO=b"250-here\r\n250-STARTTLS\r\n250 AUTH PLAIN\r\n",
        STARTTLS=b"220 go\r\n",
    )

    with opened(here) as live:
        answer = live.send(USER, [FRIEND], SOURCE)

    assert answer == "2.0.0 queued as ABC123"

    # The dot starting a line is doubled on the way.
    assert here.texts == [SOURCE.replace(b"\r\n.two", b"\r\n..two")]

    before = here.commands[: here.commands.index(f"AUTH PLAIN {PLAIN}")]

    assert ("STARTTLS" in before) == (tls == "starttls")


# ----------------------------------------------------------------------------
def test_the_machine_is_not_named(server):
    here = server()

    with opened(here):
        pass

    assert here.commands[0].lower() == "ehlo [127.0.0.1]"


# ----------------------------------------------------------------------------
def test_a_refused_password_is_sent_once_and_never_repeated(server):
    """Two methods offered, one tried, and a server quoting the login line
    back. Red with ``smtplib.login``, which tries both, and red with the
    server's words put in the refusal."""
    here = server(AUTH=f"535 bad login: AUTH PLAIN {PLAIN}\r\n".encode())

    with pytest.raises(component.SmtpAuthenticationError) as refused:
        session(here).open()

    assert here.verbs().count("AUTH") == 1
    assert refused.value.code == "auth_failed"
    assert refused.value.reason == "SMTP 535"

    text = everything_in(refused.value)

    assert PASSWORD not in text
    assert PLAIN not in text


# ----------------------------------------------------------------------------
def test_login_is_used_where_plain_is_not_offered(server):
    user, password = (
        base64.b64encode(text.encode()).decode() for text in (USER, PASSWORD)
    )
    here = server(
        EHLO=b"250-here\r\n250 AUTH CRAM-MD5 LOGIN\r\n",
        AUTH=b"334 VXNlcm5hbWU6\r\n",
        **{user: b"334 UGFzc3dvcmQ6\r\n", password: b"235 welcome\r\n"},
    )

    with opened(here):
        pass

    assert here.commands[1:4] == ["AUTH LOGIN", user, password]


# ----------------------------------------------------------------------------
def test_no_password_goes_to_a_server_with_no_method_mailctl_has(server):
    here = server(EHLO=b"250-here\r\n250 AUTH CRAM-MD5\r\n")

    with pytest.raises(component.SmtpAuthenticationError, match="no login"):
        session(here).open()

    assert "AUTH" not in here.verbs()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answers", "sent"),
    [
        ({"greeting": HANG_UP}, False),
        ({"greeting": b"421 busy\r\n"}, False),
        ({"greeting": SILENCE}, False),
        ({"EHLO": HANG_UP}, False),
        ({"AUTH": HANG_UP}, True),
        ({"AUTH": SILENCE}, True),
        ({"AUTH": b"454 try later\r\n"}, True),
    ],
)
def test_a_failed_connection_says_whether_the_login_was_sent(
    server, answers, sent
):
    """A 454 is the server's own trouble, so it is no refused password."""
    here = server(**answers)

    with pytest.raises(component.SmtpConnectionError) as failed:
        session(here, connect_timeout=STALL, read_timeout=STALL).open()

    assert failed.value.code == "connection_failed"
    assert failed.value.fields["login_sent"] is sent
    assert PASSWORD not in everything_in(failed.value)
    assert PLAIN not in everything_in(failed.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "answers",
    [
        {"EHLO": b"250-here\r\n250 AUTH PLAIN\r\n"},
        {
            "EHLO": b"250-here\r\n250 STARTTLS\r\n",
            "STARTTLS": b"454 not now\r\n",
        },
    ],
    ids=["not offered", "refused"],
)
def test_no_login_goes_out_without_tls(server, answers):
    """Red where a missing or refused STARTTLS is passed over."""
    here = server("starttls", **answers)

    with pytest.raises(component.SmtpTLSError) as failed:
        session(here).open()

    assert failed.value.code == "tls_failed"
    assert failed.value.fields["login_sent"] is False
    assert "AUTH" not in here.verbs()


# ----------------------------------------------------------------------------
def test_an_unverified_certificate_is_refused(server, monkeypatch):
    """The real default context against a server with no certificate."""
    here = server()
    monkeypatch.undo()

    with pytest.raises(component.SmtpTLSError):
        session(here).open()

    assert here.commands == []


# ----------------------------------------------------------------------------
def test_a_password_that_cannot_be_sent_is_not_quoted(server):
    here = server()

    with pytest.raises(MailctlError) as refused:
        session(here, password=f"{PASSWORD}\udce9").open()

    assert refused.value.code == "credentials_not_utf8"
    assert refused.value.fields == {"which": "password"}
    assert refused.value.__cause__ is None
    assert refused.value.__suppress_context__
    assert "AUTH" not in here.verbs()


# ----------------------------------------------------------------------------
def test_progress_never_holds_the_password(server):
    said = []
    live = session(server())
    live.progress = said.append
    live.open()
    live.send(USER, [FRIEND], SOURCE)
    live.close()

    assert said
    assert PASSWORD not in "\n".join(said)
    assert PLAIN not in "\n".join(said)


# ############################################################################
# Sending
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answers", "step", "status"),
    [
        ({"MAIL": b"550 no sender\r\n"}, "sender", 550),
        ({"RCPT": b"550 no such user\r\n"}, "recipients", 550),
        ({"DATA": b"451 not now\r\n"}, "content", 451),
        ({"text": b"550 spam\r\n"}, "content", 550),
    ],
)
def test_a_refusal_is_reported_and_nothing_is_sent_again(
    server, answers, step, status
):
    here = server(**answers)

    with opened(here) as live:
        with pytest.raises(component.SmtpRefusedError) as refused:
            live.send(USER, [FRIEND], SOURCE)

        assert not component.connection_lost(refused.value)

        # The connection is still good for the next message.
        live.noop()

    assert (refused.value.step, refused.value.status) == (step, status)
    assert here.verbs().count("MAIL") == 1
    assert here.connections == 1


# ----------------------------------------------------------------------------
def test_one_refused_recipient_stops_the_whole_message(server):
    """Red with ``smtplib.sendmail``, which sends to the ones accepted."""
    here = server(**{f"RCPT TO:<{OTHER}>": b"550 no such user\r\n"})

    with (
        opened(here) as live,
        pytest.raises(component.SmtpRefusedError) as refused,
    ):
        live.send(USER, [FRIEND, OTHER], SOURCE)

    assert refused.value.refused == (OTHER,)
    assert here.texts == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answers", "code", "words"),
    [
        ({"MAIL": HANG_UP}, "connection_failed", "It was not sent"),
        ({"DATA": HANG_UP}, "connection_failed", "It was not sent"),
        ({"text": HANG_UP}, "send_unconfirmed", "It may have been sent"),
        ({"text": SILENCE}, "send_unconfirmed", "It may have been sent"),
        ({"text": b"what?\r\n"}, "send_unconfirmed", "may have been sent"),
    ],
)
def test_a_lost_answer_says_whether_the_message_may_have_gone(
    server, answers, code, words
):
    here = server(**answers)

    with (
        opened(here, send_timeout=STALL) as live,
        pytest.raises(component.SmtpConnectionError, match=words) as lost,
    ):
        live.send(USER, [FRIEND], SOURCE)

    assert lost.value.code == code
    assert component.connection_lost(lost.value)
    assert here.verbs().count("AUTH") == 1


# ----------------------------------------------------------------------------
def test_a_server_closing_as_it_refuses_is_a_lost_connection(server):
    here = server(MAIL=b"421 closing\r\n")

    with (
        opened(here) as live,
        pytest.raises(component.SmtpRefusedError) as refused,
    ):
        live.send(USER, [FRIEND], SOURCE)

    assert component.connection_lost(refused.value)


# ----------------------------------------------------------------------------
def test_a_servers_words_reach_nobody_with_control_characters(server):
    here = server(MAIL=b"550-no \x1b[31mway\r\n550 at all\x07\r\n")

    with (
        opened(here) as live,
        pytest.raises(component.SmtpRefusedError) as refused,
    ):
        live.send(USER, [FRIEND], SOURCE)

    assert refused.value.reply == "no [31mway at all"


# ----------------------------------------------------------------------------
def test_a_probe_finds_a_dead_connection(server):
    here = server(NOOP=HANG_UP)

    with (
        opened(here) as live,
        pytest.raises(component.SmtpConnectionError) as lost,
    ):
        live.noop()

    assert component.connection_lost(lost.value)


# ############################################################################
# MXroute's side
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("port", "tls"), [(465, "ssl"), (587, "starttls"), (2525, "starttls")]
)
def test_the_port_decides_the_tls(monkeypatch, port, tls):
    made = {}

    class Recorder:
        def __init__(self, **settings):
            made.update(settings)

        def open(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(mxroute_smtp, "SmtpSession", Recorder)

    with smtp_session(Config(smtp_host="h", smtp_port=port, user=USER)):
        pass

    assert (made["port"], made["tls"]) == (port, tls)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sender", "reply", "allowed_by"),
    [
        (
            "sales@example.com",
            b"550 From header is not permitted for your login [me]\r\n",
            "turn on Alias Sending for example.com",
        ),
        (
            "sales@example.com",
            b"550 Envelope sender [s] is not permitted for your login [m]\r\n",
            "turn on Alias Sending for example.com",
        ),
        (
            "me@elsewhere.test",
            b"553 <x>: Sender address rejected: not owned by user me\r\n",
            "log in as a mailbox on the other domain",
        ),
    ],
)
def test_a_refused_sender_is_told_what_would_allow_it(
    server, sender, reply, allowed_by
):
    here = server(text=reply)
    transport = MxrouteTransport.open(config(here))
    transport.connect("send")

    with pytest.raises(MailctlError, match=allowed_by) as refused:
        transport.send_message(sender, [FRIEND], SOURCE)

    transport.disconnect("send")

    assert refused.value.code == "sender_refused"
    assert refused.value.fields["sender"] == sender
    assert refused.value.fields["status"] == int(reply[:3])
    assert not transport.dropped(refused.value)
    assert here.verbs().count("MAIL") == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answers", "code"),
    [
        ({"RCPT": b"550 no such user\r\n"}, "recipients_refused"),
        ({"text": b"550 spam\r\n"}, "send_refused"),
        ({"text": b"450 limit reached\r\n"}, "send_refused"),
        ({"MAIL": b"421 closing\r\n"}, "send_refused"),
    ],
)
def test_any_other_refusal_keeps_the_servers_answer(server, answers, code):
    here = server(**answers)
    transport = MxrouteTransport.open(config(here))
    transport.connect("send")

    with pytest.raises(MailctlError, match="Nothing was sent") as refused:
        transport.send_message(USER, [FRIEND], SOURCE)

    transport.disconnect("send")
    status, reply = next(iter(answers.values())).decode().strip().split(" ", 1)

    assert refused.value.code == code
    assert refused.value.fields["status"] == int(status)
    assert refused.value.fields["reply"] == reply
    assert transport.dropped(refused.value) == (status == "421")


# ----------------------------------------------------------------------------
def test_a_failed_connection_names_the_settings_to_check(server):
    here = server(greeting=HANG_UP)

    with (
        pytest.raises(MailctlError) as failed,
        smtp_session(config(here)),
    ):
        pass

    assert failed.value.code == "connection_failed"
    assert failed.value.fields["login_sent"] is False
    assert failed.value.fields["advice"] == "check_settings"
    assert failed.value.fields["settings"] == ("smtp_host", "smtp_port")


# ----------------------------------------------------------------------------
def test_a_refused_login_never_repeats_the_password(server):
    here = server(AUTH=f"535 {PLAIN} {PASSWORD}\r\n".encode())

    with (
        pytest.raises(MailctlError) as refused,
        smtp_session(config(here)),
    ):
        pass

    assert refused.value.code == "auth_failed"
    assert PASSWORD not in everything_in(refused.value)
    assert PLAIN not in everything_in(refused.value)
