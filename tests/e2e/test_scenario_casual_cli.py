"""#446: a casual user on the command line -- does it work?

The scenario's automated twin, on each install route. The person
installed and configured mailctl from the README (#421 and #422, whose
modules pin those steps), then ran the README's *Quick start* read-only
commands to look around their account:

1. ``mailctl folder list`` shows their folders;
2. ``mailctl mail search --limit 10`` shows the ten newest messages in
   INBOX;
3. ``mailctl mail senders --since <date>`` shows who sent the most since
   then, busiest first;
4. ``mailctl filter list`` shows the filters they already have;

and nothing on the account changed. ``mailctl config test``, the
*Quick start*'s first command, is ``test_configure.py``'s and is not run
again here.

The account is a new mailbox on the test server, seeded before the run
by the oracle -- IMAPClient and sievelib, logged in as the same user, not
mailctl -- with what a real account has: two folders besides INBOX,
thirteen messages from four senders with some already read, and an
active filter set of two filters written by another client. The oracle
reads the account before and after the commands: every folder, its
subscription, each message's UID and flags, UIDVALIDITY and UIDNEXT, the
filter sets and which is active, and each set's bytes off the server's
disk.

The questions only a person can answer -- were the docs the right size,
was the output readable, did it feel easy -- are the manual run's, and
not asked here.

Red under: a *Quick start* command that exits non-zero on a route; a
seeded folder missing from ``folder list``; ``--limit`` not respected,
or a listing that is not the newest messages; a sender left out, counted
wrongly, ranked out of order, or counted from before ``--since``; a
seeded filter missing from ``filter list``; any change to the account a
read-only command made (a flag set or cleared -- ``\\Seen`` most likely
-- a message added or removed, a folder made or subscribed, a filter set
stored, changed or switched); and the password reaching either stream of
any command.
"""

import re
import ssl
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from dovecot_support import HOST
from imapclient import IMAPClient
from sievelib.managesieve import Client as SieveClient

pytestmark = pytest.mark.e2e

# The date given to ``mail senders --since``. The README's own is an
# example ("pick your own date"); this one sits between the old message
# and the rest, so a ``--since`` that is ignored counts the old sender.
SINCE = "2026-10-01"
OLD_DAY = datetime(2026, 9, 15, 9, 0, tzinfo=UTC)
FIRST_DAY = datetime(2026, 10, 2, 9, 0, tzinfo=UTC)

SEEN = (b"\\Seen",)

# The senders after SINCE, in the order appended (one message a day, so
# the order is also the arrival order), and whether each one was read.
# The counts differ so the ranking has one right order: alice 6 (2 read),
# bob 4 (all read), carol 2 (none read).
ALICE = "alice@example.org"
BOB = "bob@example.net"
CAROL = "carol@example.com"
OLD = "dave@old.example"

RECENT_MAIL = [
    (ALICE, True),
    (BOB, True),
    (ALICE, False),
    (CAROL, False),
    (BOB, True),
    (ALICE, True),
    (ALICE, False),
    (BOB, True),
    (CAROL, False),
    (ALICE, False),
    (BOB, True),
    (ALICE, False),
]

# (sender, total, unread) as ``mail senders --since SINCE`` must rank
# them. Written out rather than derived from RECENT_MAIL, so a slip in
# the list above shows as a mismatch instead of moving the expectation.
RANKED = [(ALICE, 6, 4), (BOB, 4, 0), (CAROL, 2, 2)]

LIMIT = 10

# The folders a real account has besides INBOX; each is subscribed, as
# INBOX is, so ``folder list`` marks none of them.
FOLDERS = ("Receipts", "Archive")

# The filter set another client (Roundcube, say) wrote, in mailctl's
# ``# rule:[NAME]`` blocks.
SCRIPT_NAME = "roundcube"
FILTERS = ("receipts", "old-news")
SCRIPT = """require ["fileinto"];
# rule:[receipts]
if header :contains "subject" "receipt"
{
\tfileinto "Receipts";
}
# rule:[old-news]
if header :contains "from" "news@"
{
\tfileinto "Archive";
}
"""


# ############################################################################
# The oracle: the account read without mailctl
# ############################################################################


# ----------------------------------------------------------------------------
def message(sender: str, number: int, when: datetime) -> bytes:
    stamp = when.strftime("%a, %d %b %Y %H:%M:%S +0000")
    lines = [
        f"From: {sender}",
        "To: someone@example.test",
        f"Subject: note {number:02d}",
        f"Date: {stamp}",
        f"Message-ID: <note-{number}@example.test>",
    ]

    return ("\r\n".join(lines) + "\r\n\r\nbody\r\n").encode()


class Oracle:
    """The test server's own view of one mailbox, through the libraries.

    The password is read from the server's file when a client logs in and
    is never kept, printed, or formatted into a message.
    """

    def __init__(self, server, user: str):
        self.server = server
        self.user = user

    # ------------------------------------------------------------------------
    @contextmanager
    def imap(self) -> Iterator[IMAPClient]:
        context = ssl.create_default_context(cafile=str(self.server.cert_file))
        client = IMAPClient(
            HOST, port=self.server.imap_port, ssl=True, ssl_context=context
        )

        client.login(self.user, self.server.password_file.read_text())

        try:
            yield client

        finally:
            client.logout()

    # ------------------------------------------------------------------------
    @contextmanager
    def sieve(self) -> Iterator[SieveClient]:
        client = SieveClient(HOST, self.server.sieve_port)

        if not client.connect(
            self.user, self.server.password_file.read_text(), starttls=True
        ):
            pytest.fail("the oracle's ManageSieve login failed")

        try:
            yield client

        finally:
            client.logout()

    # ------------------------------------------------------------------------
    def seed(self) -> None:
        """Make the account a person would look around in."""
        with self.imap() as client:
            # A new mailbox's INBOX is not subscribed; a real one's is.
            client.subscribe_folder("INBOX")

            for folder in FOLDERS:
                client.create_folder(folder)
                client.subscribe_folder(folder)

            # The one message from before SINCE goes first, so it is
            # the oldest and also outside the ten newest.
            client.append("INBOX", message(OLD, 0, OLD_DAY), msg_time=OLD_DAY)

            for number, (sender, read) in enumerate(RECENT_MAIL, 1):
                when = FIRST_DAY + timedelta(days=number)

                client.append(
                    "INBOX",
                    message(sender, number, when),
                    flags=SEEN if read else (),
                    msg_time=when,
                )

        with self.sieve() as client:
            assert client.putscript(SCRIPT_NAME, SCRIPT), "PUTSCRIPT refused"
            assert client.setactive(SCRIPT_NAME), "SETACTIVE refused"

    # ------------------------------------------------------------------------
    def script_bytes(self, name: str) -> bytes:
        """A stored set's exact bytes, off the server's disk.

        sievelib's GETSCRIPT is not byte-exact (ADR 0006, gap S1), so the
        file Pigeonhole wrote is what a byte-for-byte claim reads.
        """
        path = f"/srv/vmail/{self.user}/sieve/{name}.sieve"
        done = subprocess.run(
            ["docker", "exec", self.server.container, "cat", path],
            capture_output=True,
            check=False,
        )

        assert done.returncode == 0, f"no filter set file at {path}"

        return done.stdout

    # ------------------------------------------------------------------------
    def state(self) -> dict:
        """Everything a read-only command must leave as it found it.

        ``\\Recent`` is left out: the server clears it for whichever
        session sees a message first, read-only or not, so it moves under
        any reader, the oracle included, and says nothing about a write.
        """
        folders = {}

        with self.imap() as client:
            names = sorted(name for _, _, name in client.list_folders())
            subscribed = sorted(
                name for _, _, name in client.list_sub_folders()
            )

            for name in names:
                status = client.folder_status(
                    name, [b"MESSAGES", b"UIDVALIDITY", b"UIDNEXT"]
                )
                client.select_folder(name, readonly=True)
                flags = client.get_flags(client.search("ALL"))

                folders[name] = {
                    "status": dict(status),
                    "flags": {
                        uid: sorted(
                            set(cast(tuple[bytes, ...], found)) - {b"\\Recent"}
                        )
                        for uid, found in flags.items()
                    },
                }

                client.close_folder()

        with self.sieve() as client:
            active, others = client.listscripts()

        scripts = sorted(str(name) for name in [*others, active] if name)

        return {
            "folders": folders,
            "subscribed": subscribed,
            "active": active,
            "scripts": {name: self.script_bytes(name) for name in scripts},
        }


# ############################################################################
# The scenario
# ############################################################################


# ----------------------------------------------------------------------------
def rows_under_header(out: str, header: str) -> list[str]:
    """The non-blank lines after the line starting ``header``."""
    lines = out.splitlines()
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if line.lstrip().startswith(header)
        ),
        None,
    )

    assert start is not None, out

    return [line for line in lines[start + 1 :] if line.strip()]


# ----------------------------------------------------------------------------
def test_casual_cli(installed, mail_config, dovecot, monkeypatch):
    # sievelib's STARTTLS trusts only the default store, so the oracle's
    # process is pointed at the test server's certificate, as the
    # container tier's is. The installed commands get their own.
    monkeypatch.setenv("SSL_CERT_FILE", str(dovecot.cert_file))

    config = mail_config()
    oracle = Oracle(dovecot, config.user)

    oracle.seed()

    before = oracle.state()

    # The seed is what the test thinks it is, or every check below is
    # checking the wrong account.
    assert sorted(before["folders"]) == sorted(["INBOX", *FOLDERS])
    assert before["folders"]["INBOX"]["status"][b"MESSAGES"] == 13
    assert before["active"] == SCRIPT_NAME

    # A bool, never the value: an assertion would print what it compares.
    secret = dovecot.password_file.read_text()

    def run(*args: str):
        done = installed.run("mailctl", *args, config=config)

        leaked = secret in done.out or secret in done.err

        assert not leaked, f"the password reached the output of {args}"
        assert done.code == 0, (args, done.err)

        return done

    # 1. Your folders: every one the account has, none marked unsubscribed.
    folders = run("folder", "list")

    listed = [
        line.strip()
        for line in folders.out.splitlines()
        if line.startswith("  ")
    ]

    assert sorted(listed) == sorted(["INBOX", *FOLDERS]), folders.out

    # 2. The ten newest messages in INBOX, newest first: notes 12 to 03.
    # The three oldest (01, 02, and the old 00) are not listed.
    search = run("mail", "search", "--limit", str(LIMIT))

    assert f"{LIMIT} message(s) in 'INBOX'" in search.out, search.out

    subjects = re.findall(r"note (\d\d)", search.out)
    newest = [f"{number:02d}" for number in range(12, 12 - LIMIT, -1)]

    assert subjects == newest, search.out

    # 3. Who sent the most since SINCE: the three recent senders, busiest
    # first, with their unread; the old sender is not counted.
    senders = run("mail", "senders", "--since", SINCE)

    assert "12 message(s) in 'INBOX', 6 unread" in senders.out, senders.out

    ranked = []

    for line in rows_under_header(senders.out, "Total"):
        found = re.match(r"\s*(\d+)\s+(\d+)\s+\d+%\s+(\S+)", line)

        if found:
            total, unread, sender = found.groups()
            ranked.append((sender, int(total), int(unread)))

    assert ranked == RANKED, senders.out
    assert OLD not in senders.out, senders.out

    # 4. The filters already there, in their order.
    filters = run("filter", "list")

    names = re.findall(r"^\s+\d+\. (\S+)", filters.out, re.M)

    assert names == list(FILTERS), filters.out

    # Nothing on the account changed.
    after = oracle.state()

    for part in ("folders", "subscribed", "active", "scripts"):
        assert after[part] == before[part], part
