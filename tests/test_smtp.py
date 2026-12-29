"""Sending over SMTP: the layer-1 session and MXroute's side of it (#533).

Each test meets a real socket: a server on the loopback address that
answers from a script and records every line it is sent, so *sent once* is
counted at the server, not at a double of the client.

The password is made up for this file, and the servers that echo it back
are the point: a real one may quote the login line in its refusal.
"""

import base64
import contextlib
import re
import signal
import socket
import ssl
import threading

import pytest
from outgoing import From, Outgoing

from mailctl import MailctlError
from mailctl.components import smtp as component
from mailctl.components.smtp.client import WITHHELD, SmtpSession
from mailctl.config import Config, Secret
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE, MxrouteTransport
from mailctl.providers.mxroute import smtp as mxroute_smtp
from mailctl.providers.mxroute.smtp import smtp_session
from mailctl.utilities import send

LOOPBACK = "127.0.0.1"
USER = "me@example.com"
PASSWORD = "made-up-Pa55word-533"
PLAIN = base64.b64encode(f"\0{USER}\0{PASSWORD}".encode()).decode()
LOGIN = base64.b64encode(PASSWORD.encode()).decode()

# Every form the password travels in, and a server quoting them all.
FORMS = (PASSWORD, PLAIN, LOGIN)
ECHO = " ".join(FORMS)

# Taken before any test replaces it.
REAL_CONTEXT = ssl.create_default_context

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
def config(server: Server, password: str = PASSWORD) -> Config:
    made = Config(
        host=LOOPBACK, smtp_host=LOOPBACK, smtp_port=server.port, user=USER
    )
    made._password = Secret(password)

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
    """The text of ``error`` and of everything chained to it, shown in a
    traceback or not."""
    seen, pending = [], [error]

    while pending:
        current = pending.pop()
        seen += [str(current), repr(current), repr(vars(current))]
        pending += [
            chained
            for chained in (current.__cause__, current.__context__)
            if chained is not None
        ]

    return "\n".join(seen)


# ----------------------------------------------------------------------------
def leaks(text: str) -> bool:
    """Whether ``text`` holds the password in any form it travels in."""
    return any(form in text for form in FORMS)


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
    here = server(AUTH=f"535 bad login: {ECHO}\r\n".encode())

    with pytest.raises(component.SmtpAuthenticationError) as refused:
        session(here).open()

    assert here.verbs().count("AUTH") == 1
    assert refused.value.code == "auth_failed"
    assert refused.value.reason == "SMTP 535"

    assert not leaks(everything_in(refused.value))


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

    with pytest.raises(MailctlError, match="no login method") as refused:
        session(here).open()

    # Not auth_failed, for which the API forgets a password just typed.
    assert refused.value.code == "login_method_missing"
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
        ({"AUTH": f"454 try later {ECHO}\r\n".encode()}, True),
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
    assert not leaks(everything_in(failed.value))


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
@pytest.mark.parametrize("tls", ["ssl", "starttls"])
def test_the_certificate_and_its_name_are_checked(server, monkeypatch, tls):
    """What the handshake is asked to check, read as it starts, since this
    server's has no certificate and fails either way. The container tier
    meets a real one, untrusted."""
    asked = []
    wrap = ssl.SSLContext.wrap_socket

    def watched(self, *args, server_side=False, **options):
        if not server_side:
            asked.append(
                (
                    self.verify_mode,
                    self.check_hostname,
                    options["server_hostname"],
                )
            )

        return wrap(self, *args, server_side=server_side, **options)

    monkeypatch.setattr(ssl, "create_default_context", REAL_CONTEXT)
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", watched)
    here = server(
        tls, EHLO=b"250-here\r\n250 STARTTLS\r\n", STARTTLS=b"220 go\r\n"
    )

    with pytest.raises(component.SmtpTLSError):
        session(here).open()

    assert asked == [(ssl.CERT_REQUIRED, True, LOOPBACK)]
    assert "AUTH" not in here.verbs()


# ----------------------------------------------------------------------------
def test_a_password_that_cannot_be_sent_is_not_quoted(server):
    here = server()

    with pytest.raises(MailctlError) as refused:
        session(here, password=f"{PASSWORD}\udce9").open()

    assert refused.value.code == "credentials_not_utf8"
    assert refused.value.fields == {"which": "password"}
    assert not leaks(everything_in(refused.value))
    assert "AUTH" not in here.verbs()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["PLAIN", "LOGIN"])
def test_no_output_holds_the_password(server, capsys, method):
    """Red with smtplib's debug output on, which writes each command to
    stderr."""
    here = server(
        EHLO=f"250-here\r\n250 AUTH {method}\r\n".encode(),
        **{
            "AUTH LOGIN": b"334 VXNlcm5hbWU6\r\n",
            base64.b64encode(USER.encode()).decode(): b"334 UGFz\r\n",
            LOGIN: b"235 welcome\r\n",
        },
    )
    said = []
    live = session(here)
    live.progress = said.append
    live.open()
    live.send(USER, [FRIEND], SOURCE)
    live.close()
    captured = capsys.readouterr()

    assert said
    assert not leaks("\n".join([*said, captured.out, captured.err]))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("form", FORMS, ids=["raw", "plain", "login"])
@pytest.mark.parametrize("answer", ["MAIL", "RCPT", "DATA", "text"])
def test_a_later_refusal_quoting_the_login_is_withheld(server, answer, form):
    """In whole, cut short, and wrapped over two lines."""
    cut = form[:-3]
    wrapped = f"{form[:-6]}\r\n550-{form[-6:]}"

    for quoted in (form, cut, wrapped):
        here = server(
            **{answer: f"550-no\r\n550-{quoted}\r\n550 no\r\n".encode()}
        )

        with (
            opened(here) as live,
            pytest.raises(component.SmtpRefusedError) as refused,
        ):
            live.send(USER, [FRIEND], SOURCE)

        assert refused.value.status == 550
        assert refused.value.reply == WITHHELD
        assert cut not in everything_in(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("form", FORMS, ids=["raw", "plain", "login"])
def test_an_acceptance_quoting_the_login_is_withheld(server, form):
    here = server(text=f"250 queued {form}\r\n".encode())

    with opened(here) as live:
        assert live.send(USER, [FRIEND], SOURCE) == WITHHELD


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("form", FORMS, ids=["raw", "plain", "login"])
@pytest.mark.parametrize(
    "before",
    ["550", "55", "5", "", "550-no\r\n550"],
    ids=["status", "two digits", "one digit", "bare", "last line"],
)
@pytest.mark.parametrize("answer", ["MAIL", "RCPT", "DATA"])
def test_a_malformed_refusal_quoting_the_login_is_withheld(
    server, answer, before, form
):
    """#762. smtplib drops the first four characters of each line, where a
    malformed answer has the start of what it repeats. Red if only what
    smtplib hands on is looked at."""
    here = server(**{answer: f"{before}{form}\r\n".encode()})

    with (
        opened(here) as live,
        pytest.raises(component.SmtpRefusedError) as refused,
    ):
        live.send(USER, [FRIEND], SOURCE)

    assert refused.value.reply == WITHHELD
    assert form[4:] not in everything_in(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("form", FORMS, ids=["raw", "plain", "login"])
def test_a_malformed_acceptance_quoting_the_login_is_withheld(server, form):
    """#762. As above, for the answer to the text."""
    here = server(text=f"250{form}\r\n".encode())

    with opened(here) as live:
        assert live.send(USER, [FRIEND], SOURCE) == WITHHELD


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("password", "after"),
    [("762-made-up", "550 no\r\n"), ("762 made-up", ""), ("  made-up", "")],
    ids=["dash", "space", "leading spaces"],
)
def test_a_password_that_looks_like_an_answer_is_withheld(
    server, password, after
):
    """#762. Sent alone, the first two read as a status and its text, and
    smtplib trims the spaces off the last."""
    here = server(MAIL=f"{password}\r\n{after}".encode())
    live = session(here, password=password)
    live.open()

    with pytest.raises(component.SmtpRefusedError) as refused:
        live.send(USER, [FRIEND], SOURCE)

    live.close()

    assert refused.value.reply == WITHHELD
    assert password[4:] not in everything_in(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("before", ["550:", "550=", ">>>>", "550 ", "550"])
@pytest.mark.parametrize("form", FORMS, ids=["raw", "plain", "login"])
def test_a_login_folded_over_two_lines_is_withheld(server, form, before):
    """#762. Folded early in the password, so neither line holds enough of
    its start. Red if the lines are not joined, without their statuses and
    without the four characters smtplib takes for one."""
    # PLAIN's holds the username first, in five fours of base64.
    start = 20 if form == PLAIN else 0

    for cut in range(start + 1, start + 4):
        here = server(
            MAIL=f"550-{form[:cut]}\r\n{before}{form[cut:]}\r\n".encode()
        )

        with (
            opened(here) as live,
            pytest.raises(component.SmtpRefusedError) as refused,
        ):
            live.send(USER, [FRIEND], SOURCE)

        assert refused.value.reply == WITHHELD
        assert form[cut + 1 :] not in everything_in(refused.value)


# ----------------------------------------------------------------------------
def test_an_encoded_login_that_starts_with_digits_is_withheld(server):
    """#762. This password's base64 starts with three digits, so sent alone
    it reads as a status. Red if its first three are not looked at."""
    password = "\u05edade-up-762"
    form = base64.b64encode(password.encode()).decode()
    here = server(MAIL=f"{form}\r\n".encode())
    live = session(here, password=password)
    live.open()

    with pytest.raises(component.SmtpRefusedError) as refused:
        live.send(USER, [FRIEND], SOURCE)

    live.close()

    assert form[:3].isdigit()
    assert refused.value.reply == WITHHELD
    assert form[4:] not in everything_in(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "written",
    [
        lambda text: text.encode("ascii", "backslashreplace"),
        lambda text: ascii(text.encode())[2:-1].encode(),
        lambda text: text.encode("ascii", "xmlcharrefreplace"),
        lambda text: text.encode("ascii", "replace"),
        lambda text: text.encode("iso-8859-2"),
    ],
    ids=["code point", "bytes", "html", "question mark", "latin-2"],
)
@pytest.mark.parametrize(
    "password", ["\u017dmade-up-762", "a\u017d\u010dmade-up"]
)
def test_a_password_repeated_with_its_letters_escaped_is_withheld(
    server, password, written
):
    """#762. Red if only the start of the password is looked for, which an
    escape changes."""
    here = server(MAIL=b"550 no " + written(password) + b"\r\n")
    live = session(here, password=password)
    live.open()

    with pytest.raises(component.SmtpRefusedError) as refused:
        live.send(USER, [FRIEND], SOURCE)

    live.close()

    assert refused.value.reply == WITHHELD
    assert "made-up" not in everything_in(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answer", "shown"),
    [
        (b"550 no such user\r\n", "no such user"),
        (b"550-no\r\n550 such user\r\n", "no such user"),
        (b"550no such user\r\n", "no such user"),
        (b"no such user\r\n", "no such user"),
        (b"550\r\n", ""),
        (b"5\n", "5"),
    ],
    ids=["usual", "two lines", "no space", "bare", "status", "short"],
)
def test_an_answer_that_repeats_nothing_is_shown(server, answer, shown):
    """Red if a refusal is withheld for no reason, or shown with the status
    of each line among its words."""
    here = server(MAIL=answer)

    with (
        opened(here) as live,
        pytest.raises(component.SmtpRefusedError) as refused,
    ):
        live.send(USER, [FRIEND], SOURCE)

    assert refused.value.reply == shown


# ----------------------------------------------------------------------------
def test_text_after_the_login_is_a_lost_connection(server):
    """Red without the check: the stray line is read as MAIL's answer, and
    every answer after it as the one before."""
    here = server(AUTH=f"235 welcome\r\n550 {ECHO}\r\n".encode())

    with pytest.raises(component.SmtpConnectionError) as lost:
        session(here).open()

    assert lost.value.code == "connection_failed"
    assert lost.value.fields["login_sent"] is True
    assert not leaks(everything_in(lost.value))
    assert "MAIL" not in here.verbs()


# ----------------------------------------------------------------------------
def test_text_nobody_asked_for_stops_the_next_message(server):
    """A server saying it will close, between two messages."""
    here = server(text=b"250 queued\r\n421 closing, idle\r\n")

    with opened(here) as live:
        live.send(USER, [FRIEND], SOURCE)

        with pytest.raises(
            component.SmtpConnectionError, match="was not sent"
        ) as lost:
            live.send(USER, [FRIEND], SOURCE)

    assert component.connection_lost(lost.value)
    assert here.verbs().count("MAIL") == 1


# ############################################################################
# Sending
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sender", "recipients", "source", "part"),
    [
        (f"{USER}\r\nRSET", [FRIEND], SOURCE, "sender"),
        (f"{USER}> SIZE=1", [FRIEND], SOURCE, "sender"),
        (USER, [FRIEND, f"{OTHER}\r\nDATA"], SOURCE, "recipients"),
        (USER, [FRIEND, f"{OTHER}\n"], SOURCE, "recipients"),
        (USER, [f"{OTHER}> NOTIFY=SUCCESS"], SOURCE, "recipients"),
        (USER, ["zo\u00eb@example.com"], SOURCE, "recipients"),
        (USER, [""], SOURCE, "recipients"),
        (USER, [FRIEND], b"a\r\n\r.\r\nMAIL FROM:<x@y.test>\r\n", "content"),
        (USER, [FRIEND], b"a\n.\nMAIL FROM:<x@y.test>\r\n", "content"),
        (USER, [FRIEND], b"a\r\n\0.\r\nMAIL FROM:<x@y.test>\r\n", "content"),
        (USER, [FRIEND], "gr\u00fc\u00dfe\r\n".encode(), "content"),
    ],
)
def test_what_could_be_read_as_a_command_is_refused_unsent(
    server, sender, recipients, source, part
):
    here = server()

    with (
        opened(here) as live,
        pytest.raises(MailctlError) as refused,
    ):
        live.send(sender, recipients, source)

    assert refused.value.code == "message_unsafe"
    assert refused.value.fields == {"parts": (part,)}
    assert "example.com" not in str(refused.value)
    assert "MAIL" not in here.verbs()


# ----------------------------------------------------------------------------
def test_an_address_goes_out_as_it_was_given(server):
    """A bracket is safe inside a quoted local part."""
    odd = '"a > b"@example.com'
    here = server()

    with opened(here) as live:
        live.send(odd, [odd], SOURCE)

    sent = [line for line in here.commands if odd in line]

    assert sent == [
        f"MAIL FROM:<{odd}> SIZE={len(SOURCE)}",
        f"RCPT TO:<{odd}>",
    ]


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

    # The server is told to forget it, or the next message would join it.
    assert "RSET" in here.verbs()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answers", "code", "words"),
    [
        ({"MAIL": HANG_UP}, "connection_failed", "It was not sent"),
        ({"DATA": HANG_UP}, "connection_failed", "It was not sent"),
        ({"text": HANG_UP}, "send_unconfirmed", "It may have been sent"),
        ({"text": SILENCE}, "send_unconfirmed", "It may have been sent"),
        ({"text": b"what?\r\n"}, "send_unconfirmed", "may have been sent"),
        (
            {"text": b"354 go on\r\n"},
            "send_unconfirmed",
            "no usable answer came back -- the server answered with an "
            "unexpected status (354). It may have been sent: check with "
            "the recipient before sending it again.",
        ),
    ],
)
def test_a_lost_answer_says_whether_the_message_may_have_gone(
    server, answers, code, words
):
    here = server(**answers)

    with (
        opened(here, send_timeout=STALL) as live,
        pytest.raises(
            component.SmtpConnectionError, match=re.escape(words)
        ) as lost,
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
        ({"RCPT": b"550 no such user\r\n"}, "send_refused"),
        (
            {"RCPT": b"550 no such user friend@example.com\r\n"},
            "recipients_refused",
        ),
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
@pytest.mark.parametrize("answer", ["MAIL", "RCPT", "text"])
@pytest.mark.parametrize("start", ["zzQx", "From", "send", "perm"])
def test_the_password_does_not_decide_the_code(server, start, answer):
    """Red with the refusal told apart by the words shown, which are
    withheld where they hold the start of the password."""
    reply = b"550 From: sender is not permitted for your login\r\n"
    here = server(**{answer: reply})
    transport = MxrouteTransport.open(config(here, f"{start}-made-up-533"))
    transport.connect("send")

    with pytest.raises(MailctlError) as refused:
        transport.send_message("sales@example.com", [FRIEND], SOURCE)

    transport.disconnect("send")

    assert refused.value.code == "sender_refused"
    assert (refused.value.fields["reply"] == WITHHELD) == (start != "zzQx")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("friend", "other", "blamed"),
    [
        (b"550 no\r\n", b"550 no\r\n", None),
        (b"250 ok\r\n", b"550 no\r\n", (OTHER,)),
        (b"550 no\r\n", b"550 full\r\n", (FRIEND, OTHER)),
        (b"250 ok\r\n", b"421 closing\r\n", None),
    ],
    ids=["alike", "one accepted", "answers differ", "closing"],
)
def test_a_recipient_is_blamed_only_where_the_answers_show_it(
    server, friend, other, blamed
):
    """A server may refuse the sender only once it is given a recipient,
    in words mailctl does not know."""
    here = server(
        **{f"RCPT TO:<{FRIEND}>": friend, f"RCPT TO:<{OTHER}>": other}
    )
    transport = MxrouteTransport.open(config(here))
    transport.connect("send")

    with pytest.raises(MailctlError) as refused:
        transport.send_message(USER, [FRIEND, OTHER], SOURCE)

    transport.disconnect("send")

    assert refused.value.fields.get("recipients") == blamed

    if blamed is None:
        assert refused.value.code == "send_refused"
        assert "does not say" in str(refused.value)
        assert FRIEND not in str(refused.value)

    else:
        assert refused.value.code == "recipients_refused"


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


# ############################################################################
# Through the session and the utility, as a front-end sends
# ############################################################################

MESSAGE = Outgoing(From(USER), (FRIEND,))


# ----------------------------------------------------------------------------
@pytest.fixture
def live(server):
    """A session on MXroute's provider and a server; the server's answers
    may be changed as a test goes."""
    here = server()
    made = Session(MXROUTE, MxrouteTransport.open(config(here)))

    yield made, here

    made.close()


# ----------------------------------------------------------------------------
def test_a_temporary_refusal_is_not_tried_again(live):
    """Red with ``execute_send`` sending once more on a 4xx."""
    session, here = live
    here.answers["text"] = b"451 try later\r\n"
    plan = send.plan_send(session, MESSAGE)

    with pytest.raises(MailctlError) as refused:
        send.execute_send(session, plan)

    assert refused.value.code == "send_refused"
    assert here.verbs().count("MAIL") == 1


# ----------------------------------------------------------------------------
def test_a_session_can_send_after_a_lost_answer(live):
    """Red with the transport keeping the dead connection."""
    session, here = live
    here.answers["text"] = HANG_UP
    plan = send.plan_send(session, MESSAGE)

    with pytest.raises(MailctlError) as lost:
        send.execute_send(session, plan)

    assert lost.value.code == "send_unconfirmed"
    assert (len(here.texts), here.connections) == (1, 1)

    here.answers["text"] = b"250 ok\r\n"
    send.execute_send(session, plan)

    assert (len(here.texts), here.connections) == (2, 2)
