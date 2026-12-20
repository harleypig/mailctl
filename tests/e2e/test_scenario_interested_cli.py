"""#448: an interested user on the command line -- how do I make a filter?

The scenario's automated twin, on each install route. The person has
mailctl installed, configured and looked around (#446's twin), and now
makes a filter with the commands ``docs/USAGE.md`` and
``docs/VERIFYING.md`` give, typed as those pages type them:

1. ``mailctl mail search --from newsletter@example.com`` finds the mail
   the filter should catch, and nothing else;
2. ``mailctl filter add ... --dry-run`` shows what saving it would
   change, and changes nothing;
3. ``mailctl filter add ...`` saves it: merged into the active filter set
   beside the filters another client wrote, with the set backed up
   first and the target folder made by ``--create-folder``; new mail
   matching it is then filed by the server, and other new mail is not;
4. ``mailctl filter apply ... --dry-run`` previews the mail already
   there, changing nothing, and ``mailctl filter apply ... --yes`` moves
   it;
5. then the change of mind: ``filter rename``, ``filter disable`` (new
   matching mail stays in INBOX) and ``filter remove`` (the filter set is
   back to the bytes the other client wrote).

``--yes`` is the one word added to what the docs type. ``filter apply``,
``rename``, ``disable`` and ``remove`` ask before they change anything,
and a person at a terminal answers ``y``; the installed command here has
no terminal and empty stdin, so ``--yes``, which each command's help
gives for skipping the question, answers it.

The account is a new mailbox on the test server, seeded by the oracle
(``scenario_oracle.py``; IMAPClient and sievelib, not mailctl): INBOX
holding three messages from the newsletter and three from other senders,
two folders besides INBOX, and an active filter set of two filters
written by another client. The oracle reads the account between the
steps: folders, subscriptions, each message's UID and flags, the filter
sets and which is active, each set's bytes off the server's disk, and
the backups mailctl wrote into the config directory. New mail is
delivered through the server's own delivery agent, which runs the
stored filter set, as the container tier delivers it.

The questions only a person can answer -- were the docs the right size,
was the output readable, did it feel easy -- are the manual run's, and
not asked here.

Red under: any command exiting non-zero on a route; ``mail search``
listing a message the criteria do not match, or missing one they do; a
dry run that uploads, makes a folder, or moves mail; ``filter add`` that
drops or changes a filter already there, stores the set without backing
up the bytes it replaces, leaves the filter set inactive, touches mail
already delivered, or saves a filter that does not file new mail (or
files mail it should not); ``filter apply`` moving a message the criteria
do not match, or leaving one they do; a rename that leaves the old name
or does not write the new; a disable after which the filter still files;
a remove that leaves the filter, or leaves the set after its require
line anything but the bytes the other client wrote; and the password
reaching either stream of any command.
"""

import re
import uuid

import pytest
from live_write import SievelibClient
from scenario_oracle import Oracle

pytestmark = pytest.mark.e2e

# The mailing list the person wants out of INBOX, and the folder for it.
# Both are the ones docs/USAGE.md and docs/VERIFYING.md use, so the
# commands below are the docs' own; the folder is made by --create-folder.
NEWSLETTER = "newsletter@example.com"
TARGET = "News"

# The name filter add derives from --from NEWSLETTER, as docs/USAGE.md
# names it under "Manage the filters"; and the name the person gives it.
DERIVED = "from-newsletter-example-com"
RENAMED = "Newsletters"

# INBOX before the filter: (sender, subject). Three from the newsletter,
# three that a --from NEWSLETTER filter must leave alone -- one of them
# naming the newsletter in its subject, so a filter that tested the
# wrong header would catch it.
NEWS_MAIL = [
    (NEWSLETTER, "Newsletter, week 1"),
    (NEWSLETTER, "Newsletter, week 2"),
    (NEWSLETTER, "Newsletter, week 3"),
]
FRIEND = "friend@example.org"
OTHER_MAIL = [
    (FRIEND, "Lunch on Friday?"),
    ("boss@example.net", "About the newsletter@example.com list"),
    ("shop@example.org", "Your order has shipped"),
]

# The folders a real account has besides INBOX, each subscribed.
FOLDERS = ("Receipts", "Archive")

# The filter set another client wrote, in mailctl's ``# rule:[NAME]``
# blocks. Neither filter matches any message here, so whatever files the
# newsletter is the new filter alone. It is laid out as mailctl writes a
# set: mailctl re-renders the whole set on every upload, which
# docs/VERIFYING.md step 4 says to expect, so a set laid out any other way
# could never come back byte for byte, and "the other filters are as they
# were" could only be checked loosely.
SCRIPT_NAME = "roundcube"
FILTERS = ("receipts", "old-news")
SCRIPT = """require ["fileinto"];

# rule:[receipts]
if header :contains "subject" "receipt" {
    fileinto "Receipts";
}
# rule:[old-news]
if header :contains "from" "news@" {
    fileinto "Archive";
}
"""

# The criteria and action every filter command below is given, as the
# docs give them: filter add makes the folder (docs/VERIFYING.md step 4,
# "Add --create-folder"), so filter apply finds it there.
CRITERIA = ("--from", NEWSLETTER)
MOVE = ("--move-to", TARGET)


# ############################################################################
# The account, seeded by the oracle without mailctl
# ############################################################################


# ----------------------------------------------------------------------------
def message(sender: str, subject: str) -> bytes:
    lines = [
        f"From: {sender}",
        "To: someone@example.test",
        f"Subject: {subject}",
        "Date: Mon, 07 Dec 2026 09:00:00 +0000",
        f"Message-ID: <{uuid.uuid4().hex}@example.test>",
    ]

    return ("\r\n".join(lines) + "\r\n\r\nbody\r\n").encode()


# ----------------------------------------------------------------------------
def seed(oracle: Oracle) -> None:
    """Make the account a person would make a filter in."""
    with oracle.imap() as client:
        # A new mailbox's INBOX is not subscribed; a real one's is.
        client.subscribe_folder("INBOX")

        for folder in FOLDERS:
            client.create_folder(folder)
            client.subscribe_folder(folder)

        for sender, subject in NEWS_MAIL + OTHER_MAIL:
            client.append("INBOX", message(sender, subject))

    # sievelib's own client, sending the set's LF bytes as given (#232);
    # the plain client would store CRLF, which no other client writes.
    client = SievelibClient("127.0.0.1", oracle.server.sieve_port)

    assert client.connect(
        oracle.user, oracle.server.password_file.read_text(), starttls=True
    ), "the oracle's ManageSieve login failed"

    try:
        assert client.putscript(SCRIPT_NAME, SCRIPT), "PUTSCRIPT refused"
        assert client.setactive(SCRIPT_NAME), "SETACTIVE refused"

    finally:
        client.logout()


# ############################################################################
# Reading a filter set without mailctl
# ############################################################################


# ----------------------------------------------------------------------------
def names_in(script: bytes) -> list[str]:
    """The ``# rule:[NAME]`` names in a filter set, in order."""
    return re.findall(r"^# rule:\[(.*)\]\r?$", script.decode(), re.M)


# ----------------------------------------------------------------------------
def block(script: bytes, name: str) -> bytes:
    """One filter's bytes: its ``# rule:[NAME]`` line to the next one's,
    or to the end of the set."""
    found = re.search(
        rb"^# rule:\[" + re.escape(name.encode()) + rb"\].*?(?=^# rule:\[|\Z)",
        script,
        re.M | re.S,
    )

    assert found is not None, f"no filter {name!r} in the set"

    return found.group(0)


# ############################################################################
# The scenario
# ############################################################################


# ----------------------------------------------------------------------------
def test_interested_cli(installed, mail_config, dovecot, monkeypatch):
    # sievelib's STARTTLS trusts only the default store, so the oracle's
    # process is pointed at the test server's certificate, as the
    # container tier's is. The installed commands get their own.
    monkeypatch.setenv("SSL_CERT_FILE", str(dovecot.cert_file))

    config = mail_config()
    oracle = Oracle(dovecot, config.user)
    backups = config.directory / "backups"

    seed(oracle)

    start = oracle.state()
    seeded = start["scripts"][SCRIPT_NAME]
    news = sorted(subject for _, subject in NEWS_MAIL)
    others = sorted(subject for _, subject in OTHER_MAIL)

    # The seed is what the test thinks it is, or every check below is
    # checking the wrong account.
    assert sorted(start["folders"]) == sorted(["INBOX", *FOLDERS])
    assert oracle.subjects("INBOX") == sorted(news + others)
    assert start["active"] == SCRIPT_NAME
    assert seeded == SCRIPT.encode()
    assert names_in(seeded) == list(FILTERS)

    # A bool, never the value: an assertion would print what it compares.
    secret = dovecot.password_file.read_text()

    def run(*args: str):
        done = installed.run("mailctl", *args, config=config)

        leaked = secret in done.out or secret in done.err

        assert not leaked, f"the password reached the output of {args}"
        assert done.code == 0, (args, done.out, done.err)

        return done

    # 1. Find the mail the filter should catch: the newsletter's three,
    # and none of the others.
    search = run("mail", "search", *CRITERIA)

    assert "3 message(s) in 'INBOX'" in search.out, search.out

    for subject in news:
        assert subject in search.out, search.out

    for subject in others:
        assert subject not in search.out, search.out

    # 2. See what the filter would do before saving it: a plan naming the
    # new filter, and nothing on the account changed -- no upload, no
    # folder, no backup.
    preview = run(
        "filter", "add", *CRITERIA, *MOVE, "--create-folder", "--dry-run"
    )

    assert "[dry-run] the filter set was NOT uploaded." in preview.out, (
        preview.out
    )
    assert f"+# rule:[{DERIVED}]" in preview.out, preview.out
    assert oracle.state() == start
    assert not backups.exists() or not any(backups.iterdir())

    # 3. Save it. The set stays the active one, now holding the other
    # client's two filters byte for byte and the new one after them; the
    # bytes it replaced were backed up first; the folder was made and
    # subscribed; and no mail already delivered moved.
    add = run("filter", "add", *CRITERIA, *MOVE, "--create-folder")

    saved = oracle.state()
    script = saved["scripts"][SCRIPT_NAME]

    assert saved["active"] == SCRIPT_NAME, add.out
    assert names_in(script) == [*FILTERS, DERIVED], script

    for name in FILTERS:
        assert block(script, name) == block(seeded, name), name

    assert [path.read_bytes() for path in backups.iterdir()] == [seeded]

    assert TARGET in saved["folders"], sorted(saved["folders"])
    assert TARGET in saved["subscribed"], saved["subscribed"]
    assert saved["folders"]["INBOX"] == start["folders"]["INBOX"]
    assert oracle.subjects(TARGET) == []

    # 4. New mail: the server files the newsletter's next issue by the
    # saved filter, and leaves other new mail in INBOX.
    oracle.deliver(message(NEWSLETTER, "Newsletter, week 4"), NEWSLETTER)
    oracle.deliver(message(FRIEND, "Dinner?"), FRIEND)

    assert oracle.subjects(TARGET) == ["Newsletter, week 4"]
    assert oracle.subjects("INBOX") == sorted([*news, *others, "Dinner?"])

    # 5. The mail already there: previewed, changing nothing, then moved.
    # The three seeded issues join the fourth; the others stay.
    before_apply = oracle.state()
    plan = run("filter", "apply", *CRITERIA, *MOVE, "--dry-run")

    assert "3 message(s) match:" in plan.out, plan.out
    assert oracle.state() == before_apply

    run("filter", "apply", *CRITERIA, *MOVE, "--yes")

    assert oracle.subjects(TARGET) == sorted([*news, "Newsletter, week 4"])
    assert oracle.subjects("INBOX") == sorted([*others, "Dinner?"])

    # 6. Change your mind. A rename writes the new name over the old and
    # nothing else.
    renamed_from = oracle.script_bytes(SCRIPT_NAME)

    run("filter", "rename", DERIVED, RENAMED, "--yes")

    renamed = oracle.script_bytes(SCRIPT_NAME)

    assert names_in(renamed) == [*FILTERS, RENAMED], renamed
    assert renamed == renamed_from.replace(
        f"# rule:[{DERIVED}]".encode(), f"# rule:[{RENAMED}]".encode()
    )

    # A disabled filter stays in the set and files nothing: the next
    # issue stays in INBOX.
    run("filter", "disable", RENAMED, "--yes")

    assert names_in(oracle.script_bytes(SCRIPT_NAME)) == [*FILTERS, RENAMED]

    oracle.deliver(message(NEWSLETTER, "Newsletter, week 5"), NEWSLETTER)

    assert oracle.subjects(TARGET) == sorted([*news, "Newsletter, week 4"])
    assert "Newsletter, week 5" in oracle.subjects("INBOX")

    # Removed, the set is the other client's again: every byte after the
    # require line as it was seeded, and still the active one. The require
    # line is held only to what the other filters need: mailctl keeps the
    # extension the removed filter added to it (``mailbox``, for
    # ``fileinto :create``), which is harmless, and is not this
    # scenario's to pin either way.
    run("filter", "remove", RENAMED, "--yes")

    end = oracle.state()
    require, _, body = end["scripts"][SCRIPT_NAME].partition(b"\n")

    assert end["active"] == SCRIPT_NAME
    assert names_in(end["scripts"][SCRIPT_NAME]) == list(FILTERS)
    assert body == seeded.partition(b"\n")[2]
    assert require.startswith(b"require [") and b'"fileinto"' in require
