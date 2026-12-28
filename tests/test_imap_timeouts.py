"""What the mail half does when the server stops answering (#609).

A socket double cannot show this: what is under test is a wait on a real
socket ending. So these tests run IMAPClient against ``SilentServer``, a few
lines of IMAP on a loopback port that stop answering where a test says to.
The timeouts are a fraction of a second, injected through the session's own
arguments.
"""

import contextlib
import socketserver
import threading
import time

import pytest
from imapclient import IMAPClient, SocketTimeout
from imapclient.exceptions import IMAPClientAbortError, IMAPClientError
from utilities_support import criteria

from mailctl import MailctlError, engine
from mailctl.components.imap import client as imap_client
from mailctl.components.imap.client import (
    CHANGE_ACCEPTED,
    MAY_HAVE_LANDED,
    ONLY_READ,
    ImapSession,
)
from mailctl.config import Config, Secret
from mailctl.providers.base import MailActionPlan, MessageSummary
from mailctl.providers.mxroute import MXROUTE, MxrouteTransport
from mailctl.providers.mxroute import imap as mxroute_imap

# Seconds. A wait the client should give up on lasts STALL at most; the
# server holds a silent connection for HOLD before closing it, so a client
# with no timeout fails its test instead of hanging the suite.
STALL = 0.4
HOLD = 8.0

GREETING = "greeting"

ANSWERS = {
    b"CAPABILITY": [b"* CAPABILITY IMAP4rev1 MOVE UIDPLUS"],
    b"LIST": [b'* LIST () "." INBOX', b'* LIST () "." INBOX.Lists'],
    b"LSUB": [b'* LSUB () "." INBOX'],
    b"EXAMINE": [b"* 1 EXISTS", b"* OK [UIDVALIDITY 1] ok"],
    b"SELECT": [b"* 1 EXISTS", b"* OK [UIDVALIDITY 1] ok"],
    b"SEARCH": [b"* SEARCH 7"],
    b"LOGOUT": [b"* BYE bye"],
}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def no_network():
    """Replaces the suite's guard: these tests need a socket, and every
    address in them is the loopback one."""


class SilentServer(socketserver.ThreadingTCPServer):
    """An IMAP server that stops answering where it is told to.

    ``silences`` holds, for each connection in turn, what it goes silent
    on: a command and which use of it, or ``GREETING``. ``received`` is
    every command read, with the number of the connection it came on.
    ``pace`` is how long to wait before each untagged line of a SEARCH,
    and ``slow_move`` how long before a MOVE is answered at all.
    ``hung_up`` is released as each silent connection ends.
    """

    daemon_threads = True

    # ------------------------------------------------------------------------
    def __init__(self, *silences, pace: float = 0.0, slow_move: float = 0.0):
        self.silences = silences
        self.pace = pace
        self.slow_move = slow_move
        self.received: list[tuple[int, str]] = []
        self.connections = 0
        self.outwaited = False
        self.hung_up = threading.Semaphore(0)
        super().__init__(("127.0.0.1", 0), Conversation)

    # ------------------------------------------------------------------------
    def count(self, command: str) -> int:
        return [name for _, name in self.received].count(command)


class Conversation(socketserver.StreamRequestHandler):
    """One connection to a ``SilentServer``."""

    # ------------------------------------------------------------------------
    def handle(self) -> None:
        assert isinstance(self.server, SilentServer)

        self.host = self.server
        number = self.host.connections
        self.host.connections += 1

        silences = self.host.silences
        silent_on = silences[number] if number < len(silences) else None

        # The client hangs up on a connection it has given up on.
        with contextlib.suppress(OSError):
            self._converse(number, silent_on)

    # ------------------------------------------------------------------------
    def _converse(self, number: int, silent_on) -> None:
        if silent_on == GREETING:
            return self._hold(number)

        self.wfile.write(b"* OK ready\r\n")
        seen: dict[bytes, int] = {}

        while line := self.rfile.readline():
            tag, *words = line.split()
            command = words[0].upper()

            if command == b"UID":
                command = words[1].upper()

            self.host.received.append((number, command.decode()))
            seen[command] = seen.get(command, 0) + 1

            if silent_on == (command.decode(), seen[command]):
                return self._hold(number)

            answers = ANSWERS.get(command, [])

            if command == b"SEARCH" and self.host.pace:
                answers = [b"* OK still searching"] * 5 + answers

            if command == b"MOVE":
                time.sleep(self.host.slow_move)

            for answer in answers:
                if command == b"SEARCH":
                    time.sleep(self.host.pace)

                self.wfile.write(answer + b"\r\n")

            self.wfile.write(tag + b" OK done\r\n")

    # ------------------------------------------------------------------------
    def _hold(self, number: int) -> None:
        """Answer nothing more, noting what is still sent, until the client
        hangs up or ``HOLD`` has passed."""
        self.connection.settimeout(HOLD)

        try:
            while line := self.rfile.readline():
                command = line.split()[1].upper()
                self.host.received.append((number, command.decode()))

        except TimeoutError:
            self.host.outwaited = True

        finally:
            self.host.hung_up.release()


class Clock:
    """A clock a test moves by hand."""

    now = 1000.0

    # ------------------------------------------------------------------------
    def __call__(self) -> float:
        return self.now


# ----------------------------------------------------------------------------
@pytest.fixture
def serve(monkeypatch):
    """Start a ``SilentServer`` and hand back it and a session on it, whose
    timeouts are ``STALL`` unless given, and its clock."""
    running = []

    # The STARTTLS mode is the one that opens a plain connection, and the
    # server speaks no TLS, so the upgrade is left out.
    monkeypatch.setattr(IMAPClient, "starttls", lambda self: None)

    def start(*silences, pace=0.0, slow_move=0.0, **timeouts):
        server = SilentServer(*silences, pace=pace, slow_move=slow_move)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        waits = {
            "connect_timeout": STALL,
            "read_timeout": STALL,
            "write_timeout": STALL,
            "probe_timeout": STALL,
            **timeouts,
        }

        def plain(**settings):
            return ImapSession(**{**settings, "tls": "starttls", **waits})

        monkeypatch.setattr(mxroute_imap, "ImapSession", plain)

        config = Config(
            host="127.0.0.1",
            imap_host="127.0.0.1",
            imap_port=server.server_address[1],
            user="user@example.com",
        )
        config._password = Secret("not-a-real-password")

        clock = Clock()
        live = engine.Session(
            MXROUTE, MxrouteTransport.open(config), rules=False, clock=clock
        )
        running.append((server, live))

        return server, live, clock

    yield start

    for server, live in running:
        live.close()
        server.shutdown()
        server.server_close()

        assert not server.outwaited, "the client waited for the server"


# ----------------------------------------------------------------------------
def one_message(destination: str = "INBOX.Lists") -> MailActionPlan:
    return MailActionPlan(
        "INBOX",
        destination,
        [],
        False,
        [MessageSummary(7, "", "a@example.com", "", "INBOX")],
    )


# ############################################################################
# A server that goes silent
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_read_the_server_never_answers_recovers_on_a_fresh_connection(
    serve,
):
    """Red with no read timeout, when the search waits until the server
    closes the connection; and red if a timeout is not read as a lost
    connection, when it is raised instead of sent again."""
    server, live, _ = serve(("SEARCH", 1))

    assert live.transport.search("INBOX", criteria()) == [7]
    assert server.connections == 2
    assert server.count("SEARCH") == 2


# ----------------------------------------------------------------------------
def test_a_read_never_answered_twice_is_a_coded_error(serve):
    server, live, _ = serve(("SEARCH", 1), ("SEARCH", 1))

    with pytest.raises(MailctlError, match="timed out") as caught:
        live.transport.search("INBOX", criteria())

    assert caught.value.code == "search_failed"
    assert ONLY_READ in str(caught.value)
    assert server.connections == 2
    assert live.opened == ()


# ----------------------------------------------------------------------------
def test_a_write_the_server_never_answers_is_not_sent_again(serve):
    """Red if a timed-out write is resent, or its message lets the user
    think nothing happened."""
    server, live, _ = serve(("MOVE", 1))

    with pytest.raises(MailctlError) as caught:
        live.transport.apply_mail(one_message())

    assert caught.value.code == "move_failed"
    assert MAY_HAVE_LANDED in str(caught.value)
    assert server.count("MOVE") == 1
    assert server.connections == 1


# ----------------------------------------------------------------------------
def test_a_slow_write_outlasts_the_read_timeout(serve):
    """Red if a write waits only as long as a read: a bulk move the server
    is still working on would be reported as failed."""
    server, live, _ = serve(slow_move=STALL * 3, write_timeout=HOLD)

    assert live.transport.apply_mail(one_message()).moved == 1
    assert server.count("MOVE") == 1
    assert server.connections == 1


# ----------------------------------------------------------------------------
def test_a_write_past_its_own_allowance_fails_and_is_not_resent(serve):
    """It waits the write allowance, longer than a read's, and no more."""
    server, live, _ = serve(("MOVE", 1), write_timeout=STALL * 3)
    live.transport.list_folders()
    started = time.monotonic()

    with pytest.raises(MailctlError) as caught:
        live.transport.apply_mail(one_message())

    assert STALL * 3 <= time.monotonic() - started < HOLD
    assert caught.value.code == "move_failed"
    assert MAY_HAVE_LANDED in str(caught.value)
    assert server.count("MOVE") == 1
    assert server.connections == 1


# ----------------------------------------------------------------------------
def test_a_read_after_a_write_waits_only_the_read_timeout(serve):
    """Red if the write's allowance is left on the connection."""
    server, live, _ = serve(("SEARCH", 1), write_timeout=HOLD * 2)

    live.transport.apply_mail(one_message())

    assert live.transport.search("INBOX", criteria()) == [7]
    assert server.connections == 2


# ----------------------------------------------------------------------------
def test_a_connection_that_timed_out_is_sent_no_logout(serve):
    """Red if closing it logs out: from Python 3.14 that waits for the
    silent server a second time before the read is sent again."""
    server, live, _ = serve(("SEARCH", 1))

    live.transport.search("INBOX", criteria())

    assert server.hung_up.acquire(timeout=HOLD)
    assert (0, "LOGOUT") not in server.received


# ----------------------------------------------------------------------------
def test_a_change_whose_folder_list_is_never_sent_says_it_was_made(serve):
    """CREATE was answered and the LIST after it was not, so the error must
    not read as if the folder had not been made."""
    server, live, _ = serve(("LIST", 2))

    with pytest.raises(MailctlError) as caught:
        live.transport.create_folder("INBOX.New")

    assert caught.value.code == "folder_list_failed"
    assert CHANGE_ACCEPTED in str(caught.value)
    assert server.count("CREATE") == 1


# ----------------------------------------------------------------------------
def test_a_server_that_accepts_and_never_greets_is_a_coded_error(serve):
    """The connect timeout: the read timeout is not set until the greeting
    has been read."""
    _, live, _ = serve(GREETING, read_timeout=HOLD * 2)

    with pytest.raises(MailctlError) as caught:
        live.transport.search("INBOX", criteria())

    assert caught.value.code == "connection_failed"


# ----------------------------------------------------------------------------
def test_an_idle_connection_gone_silent_is_found_by_the_short_probe(serve):
    """Coming back to an open front-end: red if the read itself has to find
    out, when it waits the read timeout, here longer than the server
    holds."""
    server, live, clock = serve(("NOOP", 1), read_timeout=HOLD * 2)

    live.transport.list_folders()
    clock.now += engine.IDLE_PROBE_AFTER

    assert live.transport.search("INBOX", criteria()) == [7]
    assert (0, "SEARCH") not in server.received
    assert (1, "SEARCH") in server.received


# ----------------------------------------------------------------------------
def test_a_slow_answer_that_keeps_arriving_is_not_cut_off(serve):
    """The timeout is on one wait, not the command: this search takes
    longer than it in all, and never as long between two lines."""
    server, live, _ = serve(pace=0.3, read_timeout=1.2)
    started = time.monotonic()

    assert live.transport.search("INBOX", criteria()) == [7]
    assert time.monotonic() - started > 1.2
    assert server.connections == 1


# ############################################################################
# What is set on the connection, and what a write's error says
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_defaults_reach_the_connection(fake_imap, imap_session):
    assert fake_imap.timeout == SocketTimeout(
        connect=imap_client.CONNECT_TIMEOUT, read=imap_client.READ_TIMEOUT
    )
    assert (
        0
        < imap_client.PROBE_TIMEOUT
        < imap_client.CONNECT_TIMEOUT
        < imap_client.READ_TIMEOUT
        < imap_client.WRITE_TIMEOUT
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refusal", [None, IMAPClientError("NO not now")])
def test_the_probe_s_short_timeout_lasts_only_for_the_probe(
    fake_imap, imap_session, refusal
):
    """Refused or not, the connection stays in use, and a slow search on it
    must get the read timeout back."""
    if refusal is not None:
        fake_imap.failures["noop"] = refusal

    with contextlib.suppress(MailctlError):
        imap_session.noop()

    assert fake_imap.socket_timeouts == [
        imap_client.PROBE_TIMEOUT,
        imap_client.READ_TIMEOUT,
    ]


# ----------------------------------------------------------------------------
def sending_timed_out() -> IMAPClientAbortError:
    """imaplib's abort for a send that timed out, made as it makes one."""
    try:
        try:
            raise TimeoutError("timed out")

        except OSError as error:
            raise IMAPClientAbortError(f"socket error: {error}")  # noqa: B904

    except IMAPClientAbortError as abort:
        return abort


WRITES = [
    ("subscribe_folder", lambda s: s.subscribe("INBOX.spam")),
    ("unsubscribe_folder", lambda s: s.unsubscribe("INBOX.Lists")),
    ("create_folder", lambda s: s.create_folder("INBOX.New")),
    ("rename_folder", lambda s: s.rename_folder("INBOX.Lists", "INBOX.L")),
    ("add_flags", lambda s: s.add_flags([7], ["\\Seen"])),
    ("add_flags", lambda s: s.add_folder_flags("INBOX", [7], ["\\Seen"])),
    (
        "remove_flags",
        lambda s: s.remove_folder_flags("INBOX", [7], ["\\Seen"]),
    ),
    ("move", lambda s: s.move([7], "INBOX.Lists")),
    ("copy", lambda s: s.copy_messages("INBOX", [7], "INBOX.Lists")),
    ("append", lambda s: s.append_message("INBOX.Lists", b"x", [])),
    ("add_flags", lambda s: s.delete([7])),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("method", "write"), WRITES)
@pytest.mark.parametrize(
    ("error", "unsure"),
    [
        (TimeoutError("timed out"), True),
        (sending_timed_out(), True),
        (IMAPClientError("NO refused"), False),
    ],
    ids=["reading", "sending", "refused"],
)
def test_every_write_that_timed_out_says_it_may_have_landed(
    fake_imap, imap_session, method, write, error, unsure
):
    """And one the server refused does not: that change was not made."""
    fake_imap.failures[method] = error

    with pytest.raises(MailctlError) as caught:
        write(imap_session)

    assert (MAY_HAVE_LANDED in str(caught.value)) is unsure
    assert fake_imap.socket_timeouts == [
        imap_client.WRITE_TIMEOUT,
        imap_client.READ_TIMEOUT,
    ]


READS = [
    ("noop", lambda s: s.noop()),
    ("folder_status", lambda s: s.message_count("INBOX")),
    ("select_folder", lambda s: s.uidvalidity("INBOX")),
    ("search", lambda s: s.search_uids(criteria(), "INBOX")),
    ("search", lambda s: s.raw_search("INBOX", "UNSEEN")),
    ("sort", lambda s: s.sort_uids("INBOX", ["SIZE"])),
    ("fetch", lambda s: s.fetch_headers([7], "INBOX")),
    ("fetch", lambda s: s.fetch_summaries([7], "INBOX")),
    ("fetch", lambda s: s.fetch_openings([7], "INBOX")),
    ("fetch", lambda s: s.fetch_message_source("INBOX", 7)),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("method", "read"), READS)
@pytest.mark.parametrize(
    ("error", "silent"),
    [(TimeoutError("timed out"), True), (IMAPClientError("NO"), False)],
    ids=["silent", "refused"],
)
def test_every_read_that_timed_out_says_it_is_safe_to_try_again(
    fake_imap, imap_session, method, read, error, silent
):
    """And one the server refused does not: trying again would not help. A
    raw search gives its syntax advice only where it was refused."""
    fake_imap.failures[method] = error

    with pytest.raises(MailctlError) as caught:
        read(imap_session)

    assert (ONLY_READ in str(caught.value)) is silent
    assert not (silent and "IMAP syntax" in str(caught.value))
