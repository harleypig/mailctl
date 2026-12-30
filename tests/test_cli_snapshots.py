"""Whole-command snapshots: what each CLI invocation prints and does.

Every scenario runs ``cli.main`` end to end against a ManageSieve fake and
the conftest IMAP double, then records the exit code, stdout, stderr, and
the exact calls each server was asked to make -- including the script that
was uploaded. The record is compared with ``tests/snapshots/cli/<name>.txt``.

This is the guard for the engine/front-end split: a refactor that changes
nothing a user sees leaves every snapshot untouched, and a deliberate
behaviour change shows up as a reviewable snapshot diff in the same commit.

Regenerate after an intended change with::

    MAILCTL_UPDATE_SNAPSHOTS=1 pytest tests/test_cli_snapshots.py

and read the diff before committing it.
"""

import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path

import pytest
from imapclient.exceptions import IMAPClientError, LoginError
from utilities_support import DEFAULT_UIDVALIDITY

from mailctl import __version__, cli, criteria, json_output, utilities
from mailctl.components.managesieve import client as sieve_client
from mailctl.components.managesieve.responses import ServerWarning
from mailctl.components.smtp.client import (
    SmtpConnectionError,
    SmtpRefusedError,
)
from mailctl.utilities import baseline, reports
from mailctl.utilities.about import About, Library

SNAPSHOTS = Path(__file__).parent / "snapshots" / "cli"


# ----------------------------------------------------------------------------
def update_requested(environ) -> bool:
    """Whether to rewrite the snapshots rather than check them.

    Refused under CI: a run that rewrites every snapshot then compares it
    with itself passes whatever the output is, so a CI job inheriting the
    variable would stop checking anything while staying green.
    """
    if environ.get("MAILCTL_UPDATE_SNAPSHOTS") != "1":
        return False

    if environ.get("CI"):
        pytest.fail(
            "MAILCTL_UPDATE_SNAPSHOTS=1 under CI would rewrite every "
            "snapshot and pass unconditionally; unset it",
            pytrace=False,
        )

    return True


ABOUT = About(
    version="1.2.3",
    commit="0123456789abcdef0123456789abcdef01234567",
    python="3.12.0",
    libraries=(Library("sievelib", "1.5.0"), Library("IMAPClient", "4.1.0")),
)

FULL = ["fileinto", "imap4flags", "mailbox", "regex"]
NO_MAILBOX = ["fileinto", "imap4flags"]
GITHUB = ["--from", "noreply@github.com"]

# The filter document 'search --build-filter --json' prints for GITHUB.
FILTER_DOC = """{
  "version": 1,
  "criteria": {
    "match": "any",
    "compare": "contains",
    "terms": [
      {"header": "From", "value": "noreply@github.com"}
    ]
  }
}
"""

# ############################################################################
# Fakes
# ############################################################################


class FakeSieveClient:
    """A stand-in for ``SieveClient`` with a script store."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        caps,
        active,
        script,
        reject,
        others=None,
        stray=0,
        extra=b"",
        warnings=None,
    ):
        self.caps = caps
        self.extra = extra
        self.stray = stray
        self.scripts = {} if active is None else {active: script}
        self.scripts.update(others or {})
        self.active = active
        self.reject = reject
        self.login = True
        self.calls: list[tuple] = []

        # By command, the WARNINGS text its OK carries, as SieveClient
        # leaves it in ``warning`` (#208).
        self.warnings = warnings or {}
        self.warning = None

    # ------------------------------------------------------------------------
    def connect(self, user, password, starttls=False, ssl=False):
        self.calls.append(("connect",))

        return self.login

    # ------------------------------------------------------------------------
    def logout(self):
        self.calls.append(("logout",))

    # ------------------------------------------------------------------------
    def listscripts(self):
        self.calls.append(("listscripts",))

        others = sorted(name for name in self.scripts if name != self.active)

        # sievelib's reading of a stray line break in the listing (#119).
        return (self.active, others + [""] * self.stray)

    # ------------------------------------------------------------------------
    def getscript_bytes(self, name):
        self.calls.append(("getscript", name))

        script = self.scripts.get(name)

        return None if script is None else script.encode("utf-8")

    # ------------------------------------------------------------------------
    @property
    def capability_response(self) -> bytes:
        sieve = b'"SIEVE" "%s"\r\n' % " ".join(self.caps).encode()

        return self.extra + sieve

    # ------------------------------------------------------------------------
    def checkscript(self, content):
        self.calls.append(("checkscript",))
        self._warn("checkscript")

        return not self.reject

    # ------------------------------------------------------------------------
    def _warn(self, command):
        text = self.warnings.get(command)
        self.warning = None if text is None else ServerWarning(text)

    # ------------------------------------------------------------------------
    def putscript(self, name, content):
        self.calls.append(("putscript", name, content))
        self.scripts[name] = content
        self._warn("putscript")

        return True

    # ------------------------------------------------------------------------
    def setactive(self, name):
        self.calls.append(("setactive", name))
        self.active = name

        return True


# ----------------------------------------------------------------------------
def message(
    sender: str,
    subject: str,
    list_id: str | None = None,
    message_id: str | None = None,
) -> bytes:
    lines = [
        f"From: Someone <{sender}>",
        "To: user@example.com",
        f"Subject: {subject}",
        "Date: Tue, 3 Feb 2026 04:05:06 +0000",
    ]

    if list_id:
        lines.append(f"List-Id: Some list <{list_id}>")

    if message_id:
        lines.append(f"Message-ID: <{message_id}>")

    return ("\r\n".join(lines) + "\r\n\r\n").encode()


# ############################################################################
# Scenarios
# ############################################################################

# name -> (argv, options). Options: caps, active, script, reject, others
# (further stored scripts, by name), config
# (the text of config.toml), file (the text of a file that "<FILE>" in
# argv is replaced with the path of; mode 0600 unless file_mode), env
# (the text of a .env written, mode 0600, into the directory the command
# runs in), mail / flags
# (extra messages and their IMAP flags, by UID), folder_mail (the mail one
# folder holds instead, by folder name, then UID), and stray (how many empty
# names the script listing carries), sieve_extra (raw CAPABILITY lines sent
# ahead of SIEVE), imap_caps (what IMAP advertises), password
# (MAILCTL_PASSWORD's value), folders (further folders, as (name, subscribed)
# pairs), imap_failures (an IMAPClient method, and the error text it
# raises), imap_welcome (the greeting), imap_responses (an IMAPClient
# method, and the response lines the server sends while it runs),
# sieve_warnings (checkscript or putscript, and the WARNINGS text its OK
# carries), sieve_login (False for a ManageSieve login the server
# refuses), and answer (what a person at a terminal types at the question,
# None for Ctrl-C). ``fake_smtp`` reads smtp_refusal,
# smtp_down, stop, and drops_flags.

# Host from the env file over the exported MAILCTL_HOST, port from a flag
# over the env file, TLS from the config file, and the password named
# indirectly -- one rung each, so the report has to tell them apart.
ENV_FILE = """# written by hand
export MAILCTL_HOST=mail.from-env-file.example
MAILCTL_SIEVE_PORT='4191'
MAILCTL_PASSWORD_CMD="printf %s not-a-real-password"
OTHER_TOOL=ignored
"""

# Only the env file says where backups go, so where one lands shows the
# file was read (#243).
BACKUP_ENV_FILE = "MAILCTL_BACKUP_DIR=${XDG_CONFIG_HOME}/from-env-file\n"

# An inbox whose first match 'Lists' already holds a copy of, as a second
# run of 'apply --move-to Lists --keep' finds it; the third match has no
# Message-ID, so it cannot be looked for there.
KEEP_RERUN = {
    "mail": {
        1: message("noreply@github.com", "PR opened", message_id="1@gh"),
        2: message("noreply@github.com", "Issue closed", message_id="2@gh"),
        4: message("noreply@github.com", "No id"),
    },
    "folder_mail": {
        "INBOX.Lists": {
            7: message("noreply@github.com", "PR opened", message_id="1@gh"),
        },
    },
}

# #511: mail in two folders, and an account whose folders the server marks
# with their roles (RFC 6154), one of them unable to hold mail.
TWO_FOLDERS = {
    "folder_mail": {
        "INBOX": {
            1: message("noreply@github.com", "PR opened"),
            2: message("noreply@github.com", "Issue closed"),
        },
        "INBOX.Lists": {
            7: message("noreply@github.com", "Release published"),
        },
    },
}

# #616: folders named as the host's documented aliases, one of them holding
# mail, one whose name only resembles an alias, and one nested under a folder
# of the user's own.
ALIAS_FOLDERS = {
    "folders": [
        ("Spam", True),
        ("Sent Items", True),
        ("Archives", True),
        ("Spammy", True),
        ("INBOX.Lists.Spam", True),
    ],
    "folder_mail": {
        "INBOX": {1: message("noreply@github.com", "PR opened")},
        "Spam": {2: message("noreply@github.com", "Not read")},
        "Spammy": {3: message("noreply@github.com", "Read")},
        "INBOX.Lists.Spam": {4: message("noreply@github.com", "Read too")},
    },
}
ALIAS_SILENCED = {"config": "folder_alias_notice = false\n"}
MARKED_FOLDERS = {
    **TWO_FOLDERS,
    "folders": [
        ("Trash", True, b"\\Trash"),
        ("Junk", True, b"\\Junk"),
        ("Drafts", True, b"\\Drafts"),
        ("Archive", True, b"\\Noselect"),
    ],
}

# #548: a folder the server marks as holding deleted mail, one of its own
# in it.
WITH_TRASH = {"folders": [("Bin", True, b"\\Trash")]}
IN_TRASH = {
    **WITH_TRASH,
    "folder_mail": {"Bin": {5: message("noreply@github.com", "Old news")}},
}

# #711: INBOX.Money is listed only because a folder is under it.
PARENT_ONLY = {
    "folders": [
        ("INBOX.Money", False, b"\\Noselect"),
        ("INBOX.Money.Shop", True),
    ],
}


# #538: a folder the server marks for sent mail, and mail to answer: 4 came
# in to an alias, 5 to the mailbox, 6 to a list of people one of whom has no
# readable address, 7 is hostile, 8 and 10 leave nobody to answer, 9 has two
# headers that disagree, and 11 and 12 have a Reply-To of note.


# ----------------------------------------------------------------------------
def asked(*headers: str) -> bytes:
    return "\r\n".join(
        [
            "From: Ann Buyer <ann@shop.example>",
            "Subject: Quote for 40 units",
            "Date: Tue, 3 Feb 2026 04:05:06 +0000",
            "Message-ID: <q1@shop.example>",
            *headers,
            "",
            "Could you quote 40 units?",
            "",
        ]
    ).encode()


REPLIES = {
    "folders": [("Sent", True, b"\\Sent")],
    "stdin": "Hi Ann,\n\n40 units are 12.00 each.\n",
    "mail": {
        4: asked("Envelope-to: sales@example.com", "To: sales@example.com"),
        5: asked("Envelope-to: user@example.com", "To: user@example.com"),
        6: asked(
            "Envelope-to: user@example.com",
            "To: user@example.com, Bob <bob@shop.example>, x at y",
            "Cc: sales@example.com, eve@shop.example",
        ),
        # The composer drops terminal escapes; a direction override gets
        # past it, for the front-end to show.
        7: (
            "From: \x1b[31mEve\u202e <eve@shop.example>\r\n"
            "Subject: \x1b]0;owned\x07 h\u202ei\r\n"
            "To: \x1b[2J\u202e at nowhere\r\n"
            "Envelope-to: user@example.com\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n"
            "\x1b[2Jgo\u202ene\r\n"
        ).encode(),
        10: "From: ann\x1b[31m\u202e at shop\r\n\r\nhi\r\n".encode(),
        8: b"Subject: nobody to answer\r\n\r\nhi\r\n",
        9: asked(
            "Envelope-to: sales@example.com",
            "Received: from a.example by mx.example.net with esmtps"
            " for user@example.com; Tue, 3 Feb 2026 04:05:06 +0000",
        ),
        # Replies are asked for at an address that cannot be read; then at
        # the mailbox's own, as in a message its user sent.
        11: asked("Envelope-to: user@example.com", "Reply-To: ann at shop"),
        12: asked("Reply-To: User@example.com, help@example.com"),
        # Its sender says, falsely, that it was sent to the sender.
        13: asked("Envelope-to: ann@shop.example"),
        14: asked(
            "Envelope-to: bob@shop.example",
            "To: user@example.com, Bob <bob@shop.example>, eve@shop.example",
        ),
        # Replies are asked for at Bob's address too.
        15: asked(
            "Envelope-to: user@example.com",
            "Reply-To: Ann <ann@shop.example>, bob@shop.example",
            "To: user@example.com, Bob <bob@shop.example>",
            "Cc: eve@shop.example",
        ),
    },
}
# A drafts folder: a reply to a message that is no longer there; a message
# with a file, not marked as a draft; and another program's draft, in HTML and
# from an address the settings do not name.
DRAFTED = {
    "folders": [("Sent", True, b"\\Sent"), ("Drafts", True, b"\\Drafts")],
    "stdin": "Hi Ann.\n",
    "flags": {1: (b"\\Draft",), 3: (b"\\Draft",)},
    "folder_mail": {
        "Sent": {},
        "Drafts": {
            1: (
                b"From: user@example.com\r\n"
                b"To: Ann <ann@shop.example>\r\n"
                b"Bcc: eve@shop.example\r\n"
                b"Subject: Re: Quote\r\n"
                b"Message-ID: <d1@example.com>\r\n"
                b"In-Reply-To: <q1@shop.example>\r\n"
                b"X-Tag: a\r\n"
                b"X-Mailctl-Headers: X-Tag\r\n"
                b"\r\n"
                b"Forty.\r\n"
            ),
            2: (
                "From: user@example.com\r\n"
                "To: \x1b[2JAnn\u202e at shop\r\n"
                "Subject: \x1b]0;owned\x07 h\u202ei\r\n"
                "X-Other: x\r\n"
                "Content-Type: multipart/mixed; boundary=b\r\n"
                "\r\n"
                "--b\r\n"
                "Content-Type: text/plain; charset=utf-8\r\n"
                "\r\n"
                "\x1b[2Jgo\u202ene\r\n"
                "--b\r\n"
                "Content-Type: application/pdf\r\n"
                "Content-Disposition: attachment; filename=a.pdf\r\n"
                "\r\n"
                "x\r\n"
                "--b--\r\n"
            ).encode(),
            3: (
                b"From: ceo@victim.example\r\n"
                b"To: Ann <ann@shop.example>\r\n"
                b"Subject: Quote\r\n"
                b"Content-Type: text/html\r\n"
                b"\r\n"
                b"<p>For <b>you</b>.</p>\r\n"
            ),
        },
    },
}
REPLY = ["mail", "reply", "5", "--text", "-"]
SEND = [
    *("mail", "send", "--to", "Ann Buyer <ann@shop.example>"),
    *("--subject", "40 units", "--text", "-"),
]


# Thirty matching messages in each of two folders.
THIRTY_EACH = {
    "folder_mail": {
        folder: {
            uid: message("noreply@github.com", f"Note {uid}")
            for uid in range(1, 31)
        }
        for folder in ("INBOX", "INBOX.Lists")
    },
}

# A narrow rule ahead of a broad one that covers it. Moving the broad one
# first is the move that starves the narrow one.
NARROW_THEN_BROAD = """require ["fileinto"];
# rule:[announce]
if header :contains "to" "announce@lists.example.com"
{
\tfileinto "INBOX.Announce";
\tstop;
}
# rule:[all-lists]
if header :contains "to" "@lists.example.com"
{
\tfileinto "INBOX.Lists";
\tstop;
}
"""

# The Roundcube script with its second rule gone -- a backup taken before
# that rule was added.
ONE_RULE = """require ["fileinto","imap4flags"];
# rule:[keep-boss]
if header :contains "from" "boss@example.com"
{
\tfileinto "INBOX.Boss";
\tsetflag "\\\\Flagged";
\tstop;
}
"""

# #598: a filter any one match is enough for, one needing both of its two,
# and one with a single match saved as needing every one. Message 7 is from
# a mailing list the first one's owner wants there too; 8 has neither a
# List-Id nor a sender.
EXTENDABLE = {
    "script": """require ["fileinto"];
# rule:[code-hosts]
if anyof (header :contains "List-Id" "cli.github.com",
          header :contains "From" "notifications@gitlab.com") {
    fileinto "INBOX.Lists";
    stop;
}
# rule:[both]
if allof (header :contains "From" "@example.org",
          header :contains "Subject" "invoice") {
    fileinto "INBOX.Boss";
    stop;
}
# rule:[one-row]
if allof (header :contains "From" "boss@example.com") {
    fileinto "INBOX.Boss";
    stop;
}
""",
    "mail": {
        7: message("noreply@github.com", "New issue", "repo.github.com"),
        8: b"Subject: nobody\r\n\r\n",
    },
}

# The fixture script with keep-boss switched off in Roundcube, CRLF as the
# server sends it: `if false # <its test>`, the body kept (#158).
DISABLED_BOSS = """require ["fileinto","imap4flags"];
# rule:[keep-boss]
if false # allof (header :contains "from" "boss@example.com")
{
\tfileinto "INBOX.Boss";
\tsetflag "\\\\Flagged";
\tstop;
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter"
{
\tfileinto "INBOX.Noise";
\tstop;
}
""".replace("\n", "\r\n")

# The same rule off with nothing kept after `if false`: nothing to restore.
BARE_FALSE = DISABLED_BOSS.replace(
    ' # allof (header :contains "from" "boss@example.com")', ""
)

# A message worth reading: a plain part beside its HTML twin, and a PDF.
REPORT = (
    b"From: Boss <boss@example.com>\r\n"
    b"To: user@example.com\r\n"
    b"Subject: =?utf-8?q?Q3_report_=E2=80=94_draft?=\r\n"
    b"Date: Wed, 4 Feb 2026 09:00:00 +0000\r\n"
    b"MIME-Version: 1.0\r\n"
    b'Content-Type: multipart/mixed; boundary="outer"\r\n'
    b"\r\n"
    b"--outer\r\n"
    b'Content-Type: multipart/alternative; boundary="alt"\r\n'
    b"\r\n"
    b"--alt\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n"
    b"\r\n"
    b"Numbers attached.\r\n"
    b"\r\n"
    b"-- Boss\r\n"
    b"--alt\r\n"
    b"Content-Type: text/html; charset=utf-8\r\n"
    b"\r\n"
    b"<p>Numbers attached.</p>\r\n"
    b"--alt--\r\n"
    b"--outer\r\n"
    b"Content-Type: application/pdf\r\n"
    b'Content-Disposition: attachment; filename="q3.pdf"\r\n'
    b"Content-Transfer-Encoding: base64\r\n"
    b"\r\n"
    b"JVBERi0xLjQK\r\n"
    b"--outer--\r\n"
)

NEWSLETTER = (
    b"From: News <news@example.com>\r\n"
    b"Subject: Weekly\r\n"
    b"Content-Type: text/html; charset=utf-8\r\n"
    b"\r\n"
    b"<h1>This week</h1><p>One &amp; two.</p>\r\n"
)

MAIL = {"mail": {4: REPORT, 5: NEWSLETTER}, "flags": {1: (b"\\Seen",)}}

# MAIL on a server that sorts (#159).
SORTED = {**MAIL, "imap_caps": {"MOVE", "UIDPLUS", "SORT"}}

# A GitHub message larger than every other, so a size sort puts it last
# and the list message the re-check drops falls between two it keeps.
GITHUB_LONG = (
    b"From: Someone <noreply@github.com>\r\n"
    b"To: user@example.com\r\n"
    b"Subject: Release published, with a much longer subject line than "
    b"any other message here\r\n"
    b"Date: Tue, 3 Feb 2026 04:05:06 +0000\r\n\r\n"
)

# For 'mark': 1 read, 2 neither, 3 read, flagged, and keyword $Todo.
MARKED = {
    "flags": {
        1: (b"\\Seen",),
        3: (b"\\Seen", b"\\Flagged", b"$Todo"),
    }
}

# A bidi override reversing the tail of a Subject and an attachment name.
SPOOFED = (
    b"From: m@example.com\r\n"
    b"Subject: Pay =?utf-8?q?=E2=80=AEtoday?=\r\n"
    b'Content-Type: multipart/mixed; boundary="b"\r\n'
    b"\r\n"
    b"--b\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n"
    b"\r\n"
    b"see attached\r\n"
    b"--b\r\n"
    b"Content-Type: application/octet-stream\r\n"
    b"Content-Disposition: attachment;\r\n"
    b" filename*=utf-8''invoice_%E2%80%AEfdp.exe\r\n"
    b"\r\n"
    b"payload\r\n"
    b"--b--\r\n"
)

# Message- and script-derived text carrying terminal escapes: an OSC title
# change in a Subject that 'add --like --derive subject' copies into the
# rule and 'search --like --build-filter' into the filter, and colour
# sequences in a stored script's rule name, test, and folder, which 'show'
# and 'rules' print back.
HOSTILE_SUBJECT = (
    b"From: m@example.com\r\n"
    b"Subject: =?utf-8?q?Inv=1B]0;pwn=07oice?=\r\n"
    b"\r\n"
    b"b\r\n"
)

HOSTILE_SCRIPT = """require ["fileinto"];
# rule:[bad\x1b[31mname]
if header :contains "subject" "x\x1b]0;pwn\x07y"
{
\tfileinto "INBOX.\x1b[32mZ";
\tstop;
}
"""

# What a Dovecot sends about itself, for the probe scenarios: the
# ManageSieve lines around SIEVE (a hostile one included, to be escaped),
# and IMAP answering ID and NAMESPACE.
PROBE = {
    "sieve_extra": (
        b'"IMPLEMENTATION" "Dovecot Pigeonhole"\r\n'
        b'"SASL" "PLAIN"\r\n'
        b'"NOTIFY" "mailto"\r\n'
        b'"X-HOSTILE" "\x1b[31mred\x07"\r\n'
        b'"VERSION" "1.0"\r\n'
    ),
    "imap_caps": {"ID", "IMAP4REV1", "MOVE", "NAMESPACE", "UIDPLUS"},
}

# A server mailctl has no module for (#39), naming the account, the host,
# and a folder where a careless report would repeat them: OWNER is the
# logged-in user (RFC 5804), and the rest are a server being chatty.
UNKNOWN = {
    "sieve_extra": (
        b'"IMPLEMENTATION" "Acme Sieve 1.0"\r\n'
        b'"OWNER" "user@example.com"\r\n'
        b'"X-HOST" "mail.example.com 192.0.2.7"\r\n'
        b'"X-HOSTILE" "\x1b[31mred\x07"\r\n'
    ),
    "imap_caps": {"ID", "IMAP4REV1", "NAMESPACE", "UIDPLUS"},
    "imap_id": (
        (
            b"name",
            b"Acme IMAP",
            b"support-url",
            b"https://mail.example.com/help/Lists",
        ),
    ),
}

# ----------------------------------------------------------------------------
# Baselines (#18, #19). 'presave' runs 'save-baseline --yes' against the same
# fakes first, and 'baseline_edit' then changes the saved file: a function
# given the parsed document, which edits it in place or returns the text to
# write instead. Every edit moves the saved times back, so a save's diff
# does not depend on the clock.
OLD = "2026-01-01T00:00:00Z"


# ----------------------------------------------------------------------------
def aged(document):
    document["server"]["taken"] = OLD

    for account in document["accounts"].values():
        account["taken"] = OLD


# ----------------------------------------------------------------------------
def drifted(document):
    """Everything a check can report, from the stored side.

    Live has no 'fileinto' (the scenario's caps), which the active script
    requires; the stored side had it, lacked 'regex', saw another
    delimiter, namespace, active script, IMAP ID, ManageSieve SASL, and a
    hostile capability value, and lacked MOVE, which mailctl relies on.
    """
    aged(document)
    rules, mail = document["server"]["rules"], document["server"]["mail"]
    rules["extensions"] = ["fileinto", "imap4flags", "mailbox"]
    rules["identity"] = {"implementation": "Dovecot Pigeonhole 2.3"}

    for item in rules["capabilities"]:
        if item["name"] == "SASL":
            item["value"] = "PLAIN LOGIN"

        if item["name"] == "X-HOSTILE":
            item["value"] = "calm"

    mail["capabilities"] = [
        item for item in mail["capabilities"] if item["name"] != "MOVE"
    ] + [{"name": "QUOTA", "value": None}]
    mail["identity"] = {"name": "Dovecot", "version": "2.3.21"}
    mail["delimiter"] = "/"
    mail["namespaces"] = [{"kind": "personal", "prefix": "", "delimiter": "/"}]
    document["server"]["endpoints"][0]["value"] = "old.example.com:993"
    document["accounts"]["user@example.com"]["active_rule_set"] = "old"


# ----------------------------------------------------------------------------
def only_added(document):
    """The stored side lacked 'regex': informational drift only."""
    aged(document)
    document["server"]["rules"]["extensions"].remove("regex")


# ----------------------------------------------------------------------------
def other_account(document):
    aged(document)
    accounts = document["accounts"]
    accounts["other@example.com"] = accounts.pop("user@example.com")


BASELINE = {**PROBE, "presave": True, "baseline_edit": aged}
DRIFTED = {
    **PROBE,
    "caps": ["imap4flags", "mailbox", "regex"],
    "presave": True,
    "baseline_edit": drifted,
}

# #160: a sender report over the default three and four more -- an
# encoded display name, a shouting address, a domain shared by two
# senders -- with 1, 4, and 6 read. With 1-3 that is GitHub 3 (1 read),
# the list sender 1, boss 2 (1 read), news 1 (1 read).
SENDERS = {
    "mail": {
        4: b"From: =?utf-8?q?Boss_=C3=9Cber?= <boss@example.com>\r\n\r\n",
        5: b"From: GitHub <NoReply@GitHub.com>\r\n\r\n",
        6: b"From: News <news@example.com>\r\n\r\n",
        7: b"From: boss@example.com\r\n\r\n",
    },
    "flags": {1: (b"\\Seen",), 4: (b"\\Seen",), 6: (b"\\Seen",)},
}

# A display name and a List-Id description carrying terminal escapes.
HOSTILE_SENDER = {
    "mail": {
        9: b"From: =?utf-8?q?Evil=1B]0;pwn=07?= <evil@example.com>\r\n"
        b"List-Id: =?utf-8?q?L=1B[31m?= <l.example.com>\r\n\r\n",
    }
}

# #205: the same alert in the greeting and as an untagged OK during the
# login, then a second one on LIST's tagged completion.
ALERTS = {
    "imap_welcome": b"* OK [ALERT] Maintenance tonight at 22:00 UTC",
    "imap_responses": {
        "login": [
            b"* OK [ALERT] Maintenance tonight at 22:00 UTC",
            b"a1 OK Logged in",
        ],
        "list_folders": [b"a2 OK [ALERT] Mailbox is 95% full"],
    },
}

# #208: Pigeonhole's WARNINGS, one per line, naming the stored script on
# PUTSCRIPT and a temporary file on CHECKSCRIPT.
FLAG_WARNING = (
    "warning: IMAP flag '\\Bogus' specified for the addflag command is "
    "invalid and will be ignored (only first invalid is reported)."
)
SIEVE_WARNINGS = {
    "sieve_warnings": {
        "checkscript": f"1790698792.M906065P27.tmp: line 16: {FLAG_WARNING}",
        "putscript": (
            f"managesieve: line 16: {FLAG_WARNING}\r\n"
            "managesieve: line 17: warning: specified date part 'bogus' "
            "is not known.\r\n"
        ),
    }
}

HOSTILE = {
    "mail-reply-hostile": (
        ["mail", "reply", "7", "--text", "-", "--all", "--dry-run"],
        REPLIES,
    ),
    "add-like-hostile": (
        [
            "filter",
            "add",
            "--like",
            "9",
            "--derive",
            "subject",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"mail": {9: HOSTILE_SUBJECT}},
    ),
    "search-like-hostile": (
        [
            "mail",
            "search",
            "--like",
            "9",
            "--derive",
            "subject",
            "--build-filter",
        ],
        {"mail": {9: HOSTILE_SUBJECT}},
    ),
    "search-like-hostile-json": (
        [
            "mail",
            "search",
            "--like",
            "9",
            "--derive",
            "subject",
            "--build-filter",
            "--json",
        ],
        {"mail": {9: HOSTILE_SUBJECT}},
    ),
    # #205: a server's alert is its own text, escaped like mail's.
    "folders-alert-hostile": (
        ["folder", "list"],
        {"imap_welcome": b"* OK [ALERT] \x1b]0;pwned\x07\x1b[31mred"},
    ),
    # #208: a server's warning is its own text too.
    "add-warnings-hostile": (
        ["filter", "add", *GITHUB, "--flag", "\\Bogus"],
        {
            "sieve_warnings": {
                "putscript": "line 1: \x1b]0;pwned\x07\x1b[31mred\r\nnext"
            }
        },
    ),
    "show-hostile": (["filterset", "show"], {"script": HOSTILE_SCRIPT}),
    "rules-hostile": (["filter", "list"], {"script": HOSTILE_SCRIPT}),
    # #101: every line of both CAPABILITY answers, the identities, and the
    # namespaces, sorted -- a server's own text escaped like mail's.
    "probe": (["server", "probe"], PROBE),
    "probe-json": (["server", "probe", "--json"], PROBE),
    # --verbose's chatter goes to stderr, so stdout stays one document.
    "probe-json-verbose": (["server", "probe", "--json", "-v"], PROBE),
    # #39: a server with no module is named, and --report prints a body
    # with the account, host, folders, and script left out; a known one
    # has nothing to report, and --report is not a JSON document.
    "probe-unknown": (["server", "probe"], UNKNOWN),
    "probe-report": (["server", "probe", "--report"], UNKNOWN),
    "probe-report-known": (["server", "probe", "--report"], PROBE),
    "probe-report-json": (["server", "probe", "--report", "--json"], UNKNOWN),
    # #151: a document escapes what a sender or a script wrote, as the
    # filter document does, rather than carrying it raw.
    "rules-hostile-json": (
        ["filter", "list", "--json"],
        {"script": HOSTILE_SCRIPT},
    ),
    "search-hostile-json": (
        ["mail", "search", "--json"],
        {"mail": {9: HOSTILE_SUBJECT}},
    ),
    "view-hostile-json": (
        ["mail", "view", "9", "--json"],
        {"mail": {9: HOSTILE_SUBJECT}},
    ),
    # #160: a sender's name and a list's description are escaped too.
    "senders-hostile": (["mail", "senders"], HOSTILE_SENDER),
    "senders-hostile-list-id": (
        ["mail", "senders", "--by", "list-id"],
        HOSTILE_SENDER,
    ),
    "senders-hostile-json": (["mail", "senders", "--json"], HOSTILE_SENDER),
}

# A broad rule ahead of a narrow one it covers, so the narrow one never
# runs: the finding 'rules --json' reports.
BROAD_THEN_NARROW = """require ["fileinto"];
# rule:[all-lists]
if header :contains "to" "@lists.example.com"
{
\tfileinto "INBOX.Lists";
\tstop;
}
# rule:[announce]
if header :contains "to" "announce@lists.example.com"
{
\tfileinto "INBOX.Announce";
\tstop;
}
"""

# #151: --json on the data commands and on every write command's --dry-run
# plan; --uids-only on search. Each pins a document's shape.
# A server that counts every folder in one LIST (#157); the second leaves
# INBOX.Lists without a STATUS line, as a folder that cannot hold mail.
COUNTED = {"imap_caps": ["MOVE", "UIDPLUS", "LIST-STATUS", "STATUS=SIZE"]}
COUNTED_NO_SIZE = {
    "imap_caps": ["MOVE", "UIDPLUS", "LIST-STATUS"],
    "counts": {"INBOX": (3, 1, 2048), "INBOX.spam": (12, 12, 30822)},
}

# #711: two folders listed only as parents, by either mark, one of them
# subscribed to. LIST-STATUS gives neither a count (RFC 5819).
PARENTS_LISTED = {
    **COUNTED,
    "folders": [*PARENT_ONLY["folders"], ("Work", True, b"\\NonExistent")],
}

# What the IMAP double's folders report as UIDVALIDITY, and one from
# before a renumbering (#204).
CURRENT = str(DEFAULT_UIDVALIDITY)
STALE = str(DEFAULT_UIDVALIDITY - 1)

JSON_SCENARIOS = {
    "mark-dry-json": (
        ["mail", "mark", "1", "2", "--read", "--flag", "--dry-run", "--json"],
        MARKED,
    ),
    "mark-already-json": (
        ["mail", "mark", "1", "--read", "--dry-run", "--json"],
        MARKED,
    ),
    "mark-missing-json": (
        ["mail", "mark", "1", "98", "99", "--flag", "--dry-run", "--json"],
        MARKED,
    ),
    "mark-json-nodry": (
        ["mail", "mark", "2", "--flag", "--yes", "--json"],
        MARKED,
    ),
    # #204: a stale pin fails as one JSON line, coded.
    "mark-stale-uidvalidity-json": (
        [
            "mail",
            "mark",
            "1",
            "--read",
            "--uidvalidity",
            STALE,
            "--dry-run",
            "--json",
        ],
        MARKED,
    ),
    "mail-move-dry-json": (
        ["mail", "move", "2", "Lists", "--dry-run", "--json"],
        {},
    ),
    "mail-move-stale-uidvalidity-json": (
        [
            "mail",
            "move",
            "2",
            "Lists",
            "--uidvalidity",
            STALE,
            "--dry-run",
            "--json",
        ],
        {},
    ),
    # #647: several UIDs get 'count' and 'messages', not one 'message'.
    "mail-move-several-dry-json": (
        ["mail", "move", "3", "1", "Lists", "--dry-run", "--json"],
        {},
    ),
    "mail-delete-dry-json": (
        ["mail", "delete", "2", "--dry-run", "--json"],
        WITH_TRASH,
    ),
    "mail-delete-json-nodry": (["mail", "delete", "2", "--yes", "--json"], {}),
    "list-json": (
        ["filterset", "list", "--json"],
        {"others": {"spare": ONE_RULE}},
    ),
    "list-empty-json": (["filterset", "list", "--json"], {"active": None}),
    # Progress is said on the way, so it goes to stderr with the rest.
    "list-verbose-json": (["filterset", "list", "--verbose", "--json"], {}),
    "folders-json": (["folder", "list", "--json"], {}),
    # #584: each folder's role: INBOX.spam is junk beside the marked Junk, and
    # a setting is not read for a role the server marks.
    "folders-roles-json": (
        ["folder", "list", "--json"],
        {**MARKED_FOLDERS, "config": 'junk_folder = "Lists"\n'},
    ),
    # #616: a folder named as an alias has its role; a resembling or nested
    # one none.
    "folders-aliases-json": (["folder", "list", "--json"], ALIAS_FOLDERS),
    # #711: a folder listed only as the parent of others.
    "folders-parent-only-json": (["folder", "list", "--json"], PARENTS_LISTED),
    "folders-counts-parent-only-json": (
        ["folder", "list", "--counts", "--json"],
        PARENTS_LISTED,
    ),
    "create-folder-alias-dry-json": (
        ["folder", "create", "Sent Items", "--dry-run", "--json"],
        {},
    ),
    "create-folder-alias-silenced-json": (
        ["folder", "create", "Sent Items", "--dry-run", "--json"],
        ALIAS_SILENCED,
    ),
    # #616: a folder a filter command creates carries the alias too.
    "add-alias-dry-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "add-alias-silenced-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        ALIAS_SILENCED,
    ),
    "add-alias-nested-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/Spam",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-alias-dry-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-alias-silenced-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        ALIAS_SILENCED,
    ),
    "apply-alias-nested-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists/Spam",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-folders-alias-dry-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--all-folders",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    # #157: one LIST-STATUS; size only where STATUS=SIZE is advertised.
    "folders-counts-json": (["folder", "list", "--counts", "--json"], COUNTED),
    "folders-counts-nosize-json": (
        ["folder", "list", "--counts", "--json"],
        COUNTED_NO_SIZE,
    ),
    "folders-counts-refused-json": (
        ["folder", "list", "--counts", "--json"],
        {},
    ),
    "rules-json": (["filter", "list", "--json"], {}),
    "rules-findings-json": (
        ["filter", "list", "--json"],
        {"script": BROAD_THEN_NARROW},
    ),
    # The same findings as a person reads them, under their heading.
    "rules-findings": (["filter", "list"], {"script": BROAD_THEN_NARROW}),
    "rules-disabled-json": (
        ["filter", "list", "--json"],
        {"script": DISABLED_BOSS},
    ),
    "search-json": (["mail", "search", "--json"], MAIL),
    "search-limit-json": (["mail", "search", "--json", "--limit", "2"], MAIL),
    "search-none-json": (
        ["mail", "search", "--json", "--from", "nobody@x.y"],
        {},
    ),
    "search-like-json": (["mail", "search", "--like", "3", "--json"], {}),
    "search-uids-only": (["mail", "search", "--uids-only"], MAIL),
    "search-uids-only-from": (["mail", "search", "--uids-only", *GITHUB], {}),
    "search-uids-only-none": (
        ["mail", "search", "--uids-only", "--from", "nobody@x.y"],
        {},
    ),
    "search-uids-only-json": (["mail", "search", "--uids-only", "--json"], {}),
    "search-uids-only-build-filter": (
        ["mail", "search", "--uids-only", "--build-filter", *GITHUB],
        {},
    ),
    "search-like-uids-only": (
        ["mail", "search", "--like", "3", "--uids-only"],
        {},
    ),
    # #160: the sender report as a document, and its ceiling as an error.
    "senders-json": (["mail", "senders", "--json"], SENDERS),
    "senders-domain-json": (
        ["mail", "senders", "--by", "domain", "--json"],
        SENDERS,
    ),
    "senders-overcap-json": (
        ["mail", "senders", "--json", "--max-messages", "2"],
        SENDERS,
    ),
    "view-json": (["mail", "view", "4", "--json"], MAIL),
    "view-html-json": (["mail", "view", "5", "--json"], MAIL),
    "view-attachment-json": (
        ["mail", "view", "6", "--json"],
        {"mail": {6: SPOOFED}},
    ),
    "view-missing-json": (["mail", "view", "99", "--json"], MAIL),
    "view-json-raw": (["mail", "view", "4", "--json", "--raw"], MAIL),
    "add-dry-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "add-dry-imapcreate-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--mark-read",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "add-like-json": (
        [
            "filter",
            "add",
            "--like",
            "2",
            "--move-to",
            "Lists",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "add-json-nodry": (
        ["filter", "add", *GITHUB, "--move-to", "Lists", "--json"],
        {},
    ),
    "add-json-refused": (
        [
            "filter",
            "add",
            *GITHUB,
            "--redirect",
            "a@b.c",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-dry-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-create-dry-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-dry-overcap-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--max-messages",
            "1",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-nomatch-json": (
        [
            "filter",
            "apply",
            "--from",
            "nobody@x.y",
            "--move-to",
            "Lists",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-keep-only-json": (
        ["filter", "apply", *GITHUB, "--keep", "--dry-run", "--json"],
        {},
    ),
    "apply-keep-copy-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--keep",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "apply-json-nodry": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists", "--yes", "--json"],
        {},
    ),
    "remove-dry-json": (
        ["filter", "remove", "keep-boss", "--dry-run", "--json"],
        {},
    ),
    "remove-unknown-json": (
        ["filter", "remove", "phantom", "--dry-run", "--json"],
        {},
    ),
    "move-dry-json": (
        ["filter", "move", "bin-the-noise", "--first", "--dry-run", "--json"],
        {},
    ),
    "move-noop-json": (
        ["filter", "move", "keep-boss", "--first", "--dry-run", "--json"],
        {},
    ),
    "move-starves-json": (
        ["filter", "move", "all-lists", "--first", "--dry-run", "--json"],
        {"script": NARROW_THEN_BROAD},
    ),
    "disable-dry-json": (
        ["filter", "disable", "keep-boss", "--dry-run", "--json"],
        {},
    ),
    "enable-dry-json": (
        ["filter", "enable", "keep-boss", "--dry-run", "--json"],
        {"script": DISABLED_BOSS},
    ),
    "enable-already-json": (
        ["filter", "enable", "keep-boss", "--dry-run", "--json"],
        {},
    ),
    "rename-dry-json": (
        ["filter", "rename", "keep-boss", "The boss", "--dry-run", "--json"],
        {},
    ),
    "rename-taken-json": (
        [
            "filter",
            "rename",
            "keep-boss",
            "bin-the-noise",
            "--dry-run",
            "--json",
        ],
        {},
    ),
    "create-folder-dry-json": (
        ["folder", "create", "Lists/GitHub/New", "--dry-run", "--json"],
        {},
    ),
    "create-folder-parent-only-json": (
        ["folder", "create", "Money", "--dry-run", "--json"],
        PARENT_ONLY,
    ),
    "create-folder-exists-json": (
        ["folder", "create", "Lists", "--dry-run", "--json"],
        {},
    ),
    "subscribe-dry-json": (
        ["folder", "subscribe", "INBOX.spam", "--dry-run", "--json"],
        {},
    ),
    "subscribe-already-json": (
        ["folder", "subscribe", "Lists", "--dry-run", "--json"],
        {},
    ),
    "unsubscribe-dry-json": (
        ["folder", "unsubscribe", "Lists", "--dry-run", "--json"],
        {},
    ),
    "restore-dry-json": (
        ["filterset", "restore", "<FILE>", "--dry-run", "--json"],
        {"file": ONE_RULE},
    ),
    "restore-identical-json": (
        ["filterset", "restore", "<FILE>", "--dry-run", "--json"],
        {"file": "SAME"},
    ),
    "restore-json-nodry": (
        ["filterset", "restore", "<FILE>", "--yes", "--json"],
        {"file": ONE_RULE},
    ),
    # #551: the switch's plan, and the deactivate that leaves none.
    "activate-dry-json": (
        ["filterset", "activate", "spare", "--dry-run", "--json"],
        {"others": {"spare": "# nothing yet\n"}},
    ),
    "deactivate-dry-json": (
        ["filterset", "deactivate", "--dry-run", "--json"],
        {},
    ),
    "deactivate-json-nodry": (
        ["filterset", "deactivate", "--yes", "--json"],
        {},
    ),
}

# For 'rename-folder' (#5): a rule filing into INBOX.Lists, a disabled one
# filing into the folder under it, and a rule and a hand comment that must
# come through the rename byte for byte.
RENAME_SCRIPT = """require ["fileinto"];
# rule:[lists]
if header :contains "list-id" "lists.example.com"
{
\tfileinto "INBOX.Lists";
\tstop;
}
# my own note
# rule:[keep-boss]
if header :contains "from" "boss@example.com"
{
\tfileinto "INBOX.Boss";
}
# rule:[github]
if false # header :contains "from" "noreply@github.com"
{
\tfileinto "INBOX.Lists.GitHub";
}
"""

RENAME = {
    "script": RENAME_SCRIPT,
    "folders": [("INBOX.Lists.GitHub", True)],
    "counts": {"INBOX.Lists": (360, 0, 0)},
}

RENAME_ARGS = ["folder", "rename", "Lists", "Archive"]

# For 'optimize-rules' (#21): a catch-all starving a specific rule, a rule
# repeating the catch-all, three Trash rules to merge around a disabled
# one, and a glob that can only be suspected of shadowing.
OPTIMIZE_SCRIPT = """require ["fileinto"];
# rule:[Github catchall]
if allof (header :contains "from" "github.com")
{
\tfileinto "INBOX.Github";
\tstop;
}
# rule:[Github billing]
if allof (header :contains "from" "billing@github.com")
{
\tfileinto "INBOX.Github.Billing";
\tstop;
}
# rule:[Github again]
if allof (header :contains "from" "noreply@github.com")
{
\tfileinto "INBOX.Github";
\tstop;
}
# rule:[Herrschners Spam]
if allof (header :contains "to" "herrschners@example.com")
{
\tfileinto "Trash";
\tstop;
}
# rule:[Rumble]
if allof (header :contains "to" "rumble@example.com")
{
\tfileinto "Trash";
\tstop;
}
# rule:[Old list]
if false # allof (header :contains "to" "old@example.com")
{
\tfileinto "Trash";
\tstop;
}
# rule:[Dump list]
if allof (header :contains "to" "aur-general@lists.example.org")
{
\tfileinto "Trash";
\tstop;
}
# rule:[Any shop]
if allof (header :matches "from" "*shop*")
{
\tfileinto "INBOX.Shops";
\tstop;
}
# rule:[Bike shop]
if allof (header :contains "from" "bikeshop.example")
{
\tfileinto "INBOX.Bikes";
\tstop;
}
"""

# A filter that creates its folder as mail arrives (#679).
CREATES_ITS_FOLDER = """require ["fileinto","mailbox"];
# rule:[made]
if anyof (header :contains "Subject" "news")
{
\tfileinto :create "INBOX.Lists";
\tstop;
}
"""

OPTIMIZE = {"script": OPTIMIZE_SCRIPT}

SCENARIOS = {
    **HOSTILE,
    **JSON_SCENARIOS,
    # #18: a baseline saved, shown, and replaced; only a local file is
    # written, so no scenario here has a write among its server calls.
    "save-baseline": (["server", "baseline", "save"], PROBE),
    "save-baseline-dry": (["server", "baseline", "save", "--dry-run"], PROBE),
    "save-baseline-unchanged": (
        ["server", "baseline", "save", "--yes"],
        BASELINE,
    ),
    "save-baseline-notty": (["server", "baseline", "save"], DRIFTED),
    "save-baseline-yes": (["server", "baseline", "save", "--yes"], DRIFTED),
    "save-baseline-other-account": (
        ["server", "baseline", "save", "--yes"],
        {**BASELINE, "baseline_edit": other_account},
    ),
    "save-baseline-corrupt": (
        ["server", "baseline", "save", "--yes"],
        {**BASELINE, "baseline_edit": lambda document: "{not json\n"},
    ),
    "show-baseline": (["server", "baseline", "show"], BASELINE),
    "show-baseline-json": (["server", "baseline", "show", "--json"], BASELINE),
    "show-baseline-none": (["server", "baseline", "show"], PROBE),
    # #151: a failure under --json is one JSON line on stderr.
    "show-baseline-none-json": (
        ["server", "baseline", "show", "--json"],
        PROBE,
    ),
    "show-baseline-other-account": (
        ["server", "baseline", "show"],
        {**BASELINE, "baseline_edit": other_account},
    ),
    # #19: drift, in the terms of what it means for this account.
    "check-baseline": (["server", "baseline", "check"], BASELINE),
    "check-baseline-json": (
        ["server", "baseline", "check", "--json"],
        BASELINE,
    ),
    "check-baseline-none": (["server", "baseline", "check"], PROBE),
    "check-baseline-none-json": (
        ["server", "baseline", "check", "--json"],
        PROBE,
    ),
    "check-baseline-info": (
        ["server", "baseline", "check"],
        {**BASELINE, "baseline_edit": only_added},
    ),
    "check-baseline-other-account": (
        ["server", "baseline", "check"],
        {**DRIFTED, "baseline_edit": other_account},
    ),
    "check-baseline-version": (
        ["server", "baseline", "check"],
        {
            **BASELINE,
            "baseline_edit": lambda document: document.update(version=2),
        },
    ),
    "check-baseline-probe-version": (
        ["server", "baseline", "check"],
        {
            **BASELINE,
            "baseline_edit": lambda document: document["server"].update(
                version=9
            ),
        },
    ),
    "check-baseline-missing-key": (
        ["server", "baseline", "check", "--json"],
        {
            **BASELINE,
            "baseline_edit": lambda document: document.__delitem__("accounts"),
        },
    ),
    "check-baseline-unparseable-script": (
        ["server", "baseline", "check"],
        {**DRIFTED, "script": "this is not sieve {"},
    ),
    "test-baseline": (["server", "test"], BASELINE),
    "test-baseline-drift": (["server", "test"], DRIFTED),
    "test-baseline-corrupt": (
        ["server", "test"],
        {**BASELINE, "baseline_edit": lambda document: "[]\n"},
    ),
    # #704: the password is refused after the mail server's section; it is
    # not sent again for the filter server's.
    "test-baseline-login-refused": (
        ["server", "test"],
        {**BASELINE, "imap_logins": 1},
    ),
    "senders": (["mail", "senders"], SENDERS),
    "senders-domain": (["mail", "senders", "--by", "domain"], SENDERS),
    "senders-list-id": (["mail", "senders", "--by", "list-id"], SENDERS),
    "senders-top-min": (
        ["mail", "senders", "--top", "1", "--min", "2"],
        SENDERS,
    ),
    "senders-criteria": (
        ["mail", "senders", "--from", "example.com", "--since", "2026-01-01"],
        SENDERS,
    ),
    "senders-empty": (["mail", "senders", "--from", "nobody@x.y"], {}),
    "senders-overcap": (["mail", "senders", "--max-messages", "2"], SENDERS),
    "senders-bad-top": (["mail", "senders", "--top", "-1"], {}),
    "search": (["mail", "search"], MAIL),
    "search-from": (["mail", "search", *GITHUB], MAIL),
    "search-limit": (["mail", "search", "--limit", "2"], MAIL),
    "search-raw": (["mail", "search", "--raw", "UNSEEN"], MAIL),
    "search-both": (["mail", "search", *GITHUB, "--raw", "ALL"], MAIL),
    "search-none": (["mail", "search", "--from", "nobody@x.y"], MAIL),
    "search-folder": (["mail", "search", "--folder", "Lists"], MAIL),
    # #148: --like pre-fills the criteria from a message; a flag replaces
    # what was derived for its header, and --build-filter saves nothing.
    "search-like": (["mail", "search", "--like", "3"], {}),
    "search-like-combined": (
        [
            "mail",
            "search",
            "--like",
            "2",
            "--subject",
            "Issue",
            "--match",
            "all",
        ],
        {},
    ),
    "search-like-override": (
        ["mail", "search", "--like", "3", "--list-id", "other.example.com"],
        {},
    ),
    "search-like-missing": (["mail", "search", "--like", "99"], {}),
    "search-like-missing-json": (
        ["mail", "search", "--like", "99", "--json"],
        {},
    ),
    "search-like-derive-missing": (
        ["mail", "search", "--like", "2", "--derive", "cc"],
        {},
    ),
    "search-like-raw": (["mail", "search", "--like", "3", "--raw", "ALL"], {}),
    "search-derive-alone": (["mail", "search", "--derive", "from"], {}),
    "search-build-filter": (["mail", "search", "--build-filter", *GITHUB], {}),
    "search-build-filter-json": (
        ["mail", "search", "--build-filter", "--json", *GITHUB],
        {},
    ),
    "search-like-build-filter-json": (
        ["mail", "search", "--like", "3", "--build-filter", "--json"],
        {},
    ),
    "search-build-filter-nothing": (["mail", "search", "--build-filter"], {}),
    "search-json-alone": (["mail", "search", "--json", *GITHUB], {}),
    # #63: source_folder in the config file is where --folder defaults to.
    "search-config-folder": (
        ["mail", "search"],
        {**MAIL, "config": 'source_folder = "Lists"\n'},
    ),
    "apply-config-folder": (
        ["filter", "apply", *GITHUB, "--move-to", "spam", "--dry-run"],
        {"config": 'source_folder = "Lists"\n'},
    ),
    "test-config-folder": (
        ["server", "test"],
        {"config": 'source_folder = "Lists"\n'},
    ),
    "view": (["mail", "view", "4"], MAIL),
    "view-html": (["mail", "view", "5"], MAIL),
    "view-headers": (["mail", "view", "4", "--headers-only"], MAIL),
    "view-raw": (["mail", "view", "5", "--raw"], {**MAIL, "tty": True}),
    "view-raw-pipe": (["mail", "view", "5", "--raw"], MAIL),
    "view-bidi": (["mail", "view", "6"], {"mail": {6: SPOOFED}}),
    "view-missing": (["mail", "view", "99"], MAIL),
    "mark-dry": (
        ["mail", "mark", "1", "2", "--read", "--flag", "--dry-run"],
        MARKED,
    ),
    "mark-yes": (
        ["mail", "mark", "1", "2", "--read", "--flag", "--yes"],
        MARKED,
    ),
    "mark-clear-yes": (
        [
            "mail",
            "mark",
            "3",
            "--unread",
            "--unflag",
            "--no-keyword",
            "$Todo",
            "--yes",
        ],
        MARKED,
    ),
    "mark-folder-dry": (
        [
            "mail",
            "mark",
            "1",
            "--folder",
            "Lists",
            "--keyword",
            "$Todo",
            "--dry-run",
        ],
        MARKED,
    ),
    "mark-already": (["mail", "mark", "1", "--read"], MARKED),
    "mark-notty": (["mail", "mark", "2", "--flag"], MARKED),
    "mark-missing": (["mail", "mark", "1", "98", "99", "--flag"], MARKED),
    # #204: UIDs pinned to the folder's UIDVALIDITY. A stale pin refuses
    # the whole command with no STORE; a current one marks as before.
    "mark-stale-uidvalidity": (
        ["mail", "mark", "1", "2", "--read", "--uidvalidity", STALE, "--yes"],
        MARKED,
    ),
    "mark-uidvalidity-yes": (
        [
            "mail",
            "mark",
            "1",
            "2",
            "--read",
            "--uidvalidity",
            CURRENT,
            "--yes",
        ],
        MARKED,
    ),
    "mark-uidvalidity-range": (
        ["mail", "mark", "1", "--read", "--uidvalidity", "0", "--yes"],
        MARKED,
    ),
    # #547: one message moved or deleted by UID. A stale pin, a missing
    # UID, or a folder that is not there refuses with no write.
    "mail-move-dry": (["mail", "move", "2", "Lists", "--dry-run"], {}),
    "mail-move-yes": (["mail", "move", "2", "Lists", "--yes"], {}),
    "mail-move-notty": (["mail", "move", "2", "Lists"], {}),
    "mail-move-folder-yes": (
        ["mail", "move", "1", "INBOX", "--folder", "Lists", "--yes"],
        {},
    ),
    "mail-move-no-destination": (
        ["mail", "move", "2", "Archive", "--yes"],
        {},
    ),
    "mail-move-parent-only": (
        ["mail", "move", "2", "Money", "--yes"],
        PARENT_ONLY,
    ),
    "mail-move-same-folder": (["mail", "move", "2", "INBOX", "--yes"], {}),
    "mail-move-missing": (["mail", "move", "99", "Lists", "--yes"], {}),
    "mail-move-stale-uidvalidity": (
        ["mail", "move", "2", "Lists", "--uidvalidity", STALE, "--yes"],
        {},
    ),
    "mail-move-uidvalidity-yes": (
        ["mail", "move", "2", "Lists", "--uidvalidity", CURRENT, "--yes"],
        {},
    ),
    # #647: several at once, in one MOVE, or refused whole. The folder is
    # the last word, so options may stand before the UIDs or after it.
    "mail-move-several-dry": (
        ["mail", "move", "3", "1", "Lists", "--dry-run"],
        {},
    ),
    "mail-move-several-yes": (
        ["mail", "move", "--yes", "3", "1", "3", "Lists"],
        {},
    ),
    "mail-move-several-notty": (["mail", "move", "3", "1", "Lists"], {}),
    "mail-move-several-missing": (
        ["mail", "move", "2", "99", "Lists", "--yes"],
        {},
    ),
    "mail-move-several-same-folder": (
        ["mail", "move", "1", "2", "INBOX", "--yes"],
        {},
    ),
    "mail-move-several-stale-uidvalidity": (
        ["mail", "move", "1", "2", "Lists", "--uidvalidity", STALE, "--yes"],
        {},
    ),
    "mail-move-overcap": (
        ["mail", "move", "1", "2", "Lists", "--max-messages", "1", "--yes"],
        {},
    ),
    # One UID may still have an option between it and the folder.
    "mail-move-split-yes": (["mail", "move", "2", "--yes", "Lists"], {}),
    # A folder split from its UIDs by an option is refused, moving nothing:
    # '2' would otherwise be the folder.
    "mail-move-several-split": (
        ["mail", "move", "1", "2", "--yes", "Lists"],
        {},
    ),
    # #548: a delete moves to the marked trash folder; --discard, and a
    # delete from that folder, are for good. A refusal writes nothing.
    "mail-delete-dry": (["mail", "delete", "2", "--dry-run"], WITH_TRASH),
    "mail-delete-yes": (["mail", "delete", "2", "--yes"], WITH_TRASH),
    "mail-delete-notty": (["mail", "delete", "2"], WITH_TRASH),
    "mail-delete-several-yes": (
        ["mail", "delete", "3", "1", "--yes"],
        WITH_TRASH,
    ),
    "mail-delete-missing": (
        ["mail", "delete", "2", "99", "--yes"],
        WITH_TRASH,
    ),
    "mail-delete-stale-uidvalidity": (
        ["mail", "delete", "2", "--uidvalidity", STALE, "--yes"],
        WITH_TRASH,
    ),
    "mail-delete-overcap": (
        ["mail", "delete", "1", "2", "--max-messages", "1", "--yes"],
        WITH_TRASH,
    ),
    "mail-delete-no-trash": (["mail", "delete", "2", "--yes"], {}),
    "mail-delete-discard-dry": (
        ["mail", "delete", "1", "2", "--discard", "--dry-run"],
        {},
    ),
    "mail-delete-discard-yes": (
        ["mail", "delete", "2", "--discard", "--yes"],
        {},
    ),
    "mail-delete-discard-notty": (["mail", "delete", "2", "--discard"], {}),
    "mail-delete-in-trash-yes": (
        ["mail", "delete", "5", "--folder", "Bin", "--yes"],
        IN_TRASH,
    ),
    "mail-delete-in-trash-refused": (
        ["mail", "delete", "5", "--folder", "Bin", "--trash", "--yes"],
        IN_TRASH,
    ),
    "mail-delete-setting-notty": (
        ["mail", "delete", "2"],
        {**WITH_TRASH, "config": 'delete_mode = "discard"\n'},
    ),
    "mail-delete-setting-overridden": (
        ["mail", "delete", "2", "--trash", "--yes"],
        {**WITH_TRASH, "config": 'delete_mode = "discard"\n'},
    ),
    "mail-delete-both-refused": (
        ["mail", "delete", "2", "--trash", "--discard"],
        {},
    ),
    # #538: a reply is shown whole, then sent once, copied, and its original
    # marked. "smtp calls" is empty wherever nothing may be sent.
    "mail-reply-help": (["mail", "reply", "--help"], {}),
    "mail-reply-dry": ([*REPLY, "--dry-run"], REPLIES),
    "mail-reply-dry-json": ([*REPLY, "--dry-run", "--json"], REPLIES),
    "mail-reply-json-nodry": ([*REPLY, "--yes", "--json"], REPLIES),
    "mail-reply-yes": ([*REPLY, "--yes"], REPLIES),
    "mail-reply-notty": (REPLY, REPLIES),
    "mail-reply-answered-yes": (REPLY, {**REPLIES, "answer": "y"}),
    "mail-reply-declined": (REPLY, {**REPLIES, "answer": ""}),
    "mail-reply-file-yes": (
        ["mail", "reply", "5", "--text", "<FILE>", "--yes"],
        {**REPLIES, "file": "From a file: \u00e9.\n"},
    ),
    "mail-reply-as-recipient-yes": (
        ["mail", "reply", "4", "--text", "-", "--as-recipient", "--yes"],
        REPLIES,
    ),
    "mail-reply-as-recipient-dry-json": (
        [
            *("mail", "reply", "4", "--text", "-", "--as-recipient"),
            *("--dry-run", "--json"),
        ],
        REPLIES,
    ),
    "mail-reply-as-recipient-unknown": (
        ["mail", "reply", "2", "--text", "-", "--as-recipient", "--dry-run"],
        REPLIES,
    ),
    "mail-reply-two-candidates": (
        ["mail", "reply", "9", "--text", "-", "--dry-run"],
        {**REPLIES, "config": 'send_as = ["help@example.com"]\n'},
    ),
    "mail-reply-from-other-domain-yes": (
        [*REPLY, "--from", "me@example.org", "--yes"],
        REPLIES,
    ),
    "mail-reply-all-dry-json": (
        [
            *("mail", "reply", "6", "--text", "-", "--all"),
            *("--dry-run", "--json"),
        ],
        REPLIES,
    ),
    "mail-reply-reply-to-unreadable": (
        ["mail", "reply", "11", "--text", "-", "--dry-run"],
        REPLIES,
    ),
    # Not said to go only to an address of the user's own.
    "mail-reply-to-forged-self": (
        ["mail", "reply", "13", "--text", "-", "--dry-run"],
        REPLIES,
    ),
    "mail-reply-to-self": (
        ["mail", "reply", "12", "--text", "-", "--dry-run"],
        {**REPLIES, "config": 'send_as = ["help@example.com"]\n'},
    ),
    # Shown as it is sent: the mark and the control character are gone from
    # both, and the direction override is in both, escaped where it is shown.
    "mail-reply-text-cleaned-yes": (
        [*REPLY, "--yes"],
        {**REPLIES, "stdin": "\ufeffYes\x1b[2J \u202eno.\r\n"},
    ),
    "mail-reply-text-cleaned-json": (
        [*REPLY, "--dry-run", "--json"],
        {**REPLIES, "stdin": "\ufeffYes\x1b[2J.\r\n"},
    ),
    "mail-reply-all-dry": (
        ["mail", "reply", "6", "--text", "-", "--all", "--dry-run"],
        {**REPLIES, "config": 'send_as = ["sales@example.com"]\n'},
    ),
    # #540: whom it goes to, and its whole text, can be the user's.
    "mail-reply-to-cc-dry": (
        [
            *REPLY,
            *("--to", "Bob <bob@shop.example>, user@example.com"),
            *("--cc", "eve@shop.example", "--cc", "x@example.org"),
            "--dry-run",
        ],
        REPLIES,
    ),
    "mail-reply-to-no-quote-yes": (
        [*REPLY, "--to", "bob@shop.example", "--no-quote", "--yes"],
        REPLIES,
    ),
    "mail-reply-to-unreadable": (
        [*REPLY, "--to", "s3cret", "--cc", "a@b.example, ", "--yes"],
        REPLIES,
    ),
    "mail-reply-cc-and-all": (
        [*REPLY, "--cc", "bob@shop.example", "--all", "--yes"],
        REPLIES,
    ),
    # Its sender names Bob as whom it was sent to, so he is not in Cc.
    "mail-reply-all-forged": (
        ["mail", "reply", "14", "--text", "-", "--all", "--dry-run"],
        REPLIES,
    ),
    # Bob, no longer in To, is in Cc.
    "mail-reply-to-all-dry": (
        [
            *("mail", "reply", "15", "--text", "-", "--all"),
            *("--to", "ann@shop.example", "--dry-run"),
        ],
        REPLIES,
    ),
    "mail-reply-from-invalid": (
        [*REPLY, "--from", "Sales <sales@example.com>", "--yes"],
        REPLIES,
    ),
    "mail-reply-from-both": (
        [*REPLY, "--from", "sales@example.com", "--as-recipient"],
        REPLIES,
    ),
    "mail-reply-no-sender": (
        [*REPLY, "--user", "mailbox", "--yes"],
        REPLIES,
    ),
    "mail-reply-no-text-option": (["mail", "reply", "5"], REPLIES),
    "mail-reply-text-empty": ([*REPLY, "--yes"], {**REPLIES, "stdin": " \n"}),
    "mail-reply-text-missing": (
        ["mail", "reply", "5", "--text", "/no/such/file", "--yes"],
        REPLIES,
    ),
    "mail-reply-text-not-utf8": (
        [*REPLY, "--yes"],
        {**REPLIES, "stdin": "caf\udce9"},
    ),
    "mail-reply-no-recipient": (
        ["mail", "reply", "8", "--text", "-", "--yes"],
        REPLIES,
    ),
    "mail-reply-missing": (
        ["mail", "reply", "99", "--text", "-", "--yes"],
        REPLIES,
    ),
    "mail-reply-stale-uidvalidity": (
        [*REPLY, "--uidvalidity", STALE, "--yes"],
        REPLIES,
    ),
    "mail-reply-no-sent-folder-yes": (
        [*REPLY, "--yes"],
        {**REPLIES, "folders": []},
    ),
    "mail-reply-sent-folder-missing": (
        [*REPLY, "--dry-run"],
        {**REPLIES, "folders": [], "config": 'sent_folder = "Gone"\n'},
    ),
    "mail-reply-sent-folder-parent-only": (
        [*REPLY, "--dry-run"],
        {**REPLIES, "folders": [("Sent", True, b"\\Sent", b"\\Noselect")]},
    ),
    # The setting is obeyed as written, so the folder is named beforehand.
    "mail-reply-sent-folder-trash": (
        [*REPLY, "--dry-run"],
        {
            **REPLIES,
            "folders": [("Bin", True, b"\\Trash")],
            "config": 'sent_folder = "Bin"\n',
        },
    ),
    # After the send, a step that fails is a warning, and the exit is 0.
    "mail-reply-copy-refused": (
        [*REPLY, "--yes"],
        {**REPLIES, "imap_failures": {"append": "[OVERQUOTA] full"}},
    ),
    "mail-reply-copy-unknown": (
        [*REPLY, "--yes"],
        {**REPLIES, "imap_drops": ["append"]},
    ),
    "mail-reply-mark-refused": (
        [*REPLY, "--yes"],
        {**REPLIES, "imap_failures": {"add_flags": "[NOPERM] no"}},
    ),
    "mail-reply-mark-not-kept": (
        [*REPLY, "--yes"],
        {**REPLIES, "drops_flags": True},
    ),
    "mail-reply-mark-unknown": (
        [*REPLY, "--yes"],
        {**REPLIES, "imap_drops": ["add_flags"]},
    ),
    "mail-reply-sender-refused": (
        ["mail", "reply", "4", "--text", "-", "--as-recipient", "--yes"],
        {
            **REPLIES,
            "smtp_refusal": SmtpRefusedError(
                "content",
                550,
                "From header is not permitted for your login",
                sender_barred=True,
                code="send_refused",
            ),
        },
    ),
    "mail-reply-unconfirmed": (
        [*REPLY, "--yes"],
        {
            **REPLIES,
            "smtp_refusal": SmtpConnectionError(
                "the message was handed to mail.example.com:465, but no "
                "usable answer came back -- timed out. It may have been "
                "sent: check with the recipient before sending it again.",
                code="send_unconfirmed",
            ),
        },
    ),
    "mail-reply-smtp-down": (
        [*REPLY, "--yes"],
        {
            **REPLIES,
            "smtp_down": SmtpConnectionError(
                "lost the connection to mail.example.com:465 during the "
                "login -- connection reset by peer.",
                code="connection_failed",
            ),
        },
    ),
    "mail-reply-refused": (
        [*REPLY, "--yes"],
        {
            **REPLIES,
            "smtp_refusal": SmtpRefusedError(
                "content", 554, "no", code="send_refused"
            ),
        },
    ),
    # Ctrl-C: at the question nothing was sent; after that it says what is
    # known of the message.
    "mail-reply-interrupted-at-question": (REPLY, {**REPLIES, "answer": None}),
    "mail-reply-interrupted-at-password": (
        [*REPLY, "--yes"],
        {
            **REPLIES,
            "unset": ["MAILCTL_PASSWORD"],
            "prompt_eof": KeyboardInterrupt(),
        },
    ),
    # One listing finds both the original and the copy's folder.
    "mail-reply-folders-unreachable": (
        [*REPLY, "--yes"],
        {**REPLIES, "imap_drops": ["list_folders"]},
    ),
    "mail-reply-unexpected-error": (
        [*REPLY, "--yes"],
        {**REPLIES, "stop": ("send", RuntimeError("surprise"))},
    ),
    "mail-reply-no-readable-recipient": (
        ["mail", "reply", "10", "--text", "-", "--yes"],
        REPLIES,
    ),
    # Bcc adds people; it does not stand in for the author.
    "mail-reply-no-readable-recipient-bcc": (
        [
            *("mail", "reply", "10", "--text", "-"),
            *("--bcc", "eve@shop.example", "--yes"),
        ],
        REPLIES,
    ),
    "mail-reply-interrupted-sending": (
        [*REPLY, "--yes"],
        {**REPLIES, "stop": ("send", KeyboardInterrupt())},
    ),
    "mail-reply-interrupted-copying": (
        [*REPLY, "--yes"],
        {**REPLIES, "stop": ("copy", KeyboardInterrupt())},
    ),
    "mail-reply-interrupted-closing": (
        [*REPLY, "--yes"],
        {**REPLIES, "stop": ("logout", KeyboardInterrupt())},
    ),
    "mail-reply-interrupted-marking": (
        [*REPLY, "--yes"],
        {**REPLIES, "stop": ("mark", KeyboardInterrupt())},
    ),
    # #541: a new message is shown, sent, and copied as a reply is, and no
    # message is marked. What the two share is held by the cases above.
    "mail-send-help": (["mail", "send", "--help"], {}),
    "mail-send-dry": ([*SEND, "--dry-run"], REPLIES),
    "mail-send-dry-json": (
        [*SEND, "--cc", "bob@shop.example", "--dry-run", "--json"],
        REPLIES,
    ),
    "mail-send-json-nodry": ([*SEND, "--yes", "--json"], REPLIES),
    "mail-send-yes": ([*SEND, "--yes"], REPLIES),
    "mail-send-answered-yes": (SEND, {**REPLIES, "answer": "y"}),
    "mail-send-declined": (SEND, {**REPLIES, "answer": ""}),
    # Bob is in To as well as Cc, so he is in To alone.
    "mail-send-several-yes": (
        [
            *(*SEND, "--to", "bob@shop.example, eve@shop.example"),
            *("--cc", "Bob@shop.example", "--cc", "carl@shop.example"),
            "--yes",
        ],
        REPLIES,
    ),
    "mail-send-from-other-domain-yes": (
        [*SEND, "--from", "me@example.org", "--yes"],
        {**REPLIES, "config": 'send_as = ["sales@example.com"]\n'},
    ),
    "mail-send-no-subject": (
        [
            *("mail", "send", "--to", "ann@shop.example", "--subject", ""),
            *("--text", "-", "--dry-run"),
        ],
        REPLIES,
    ),
    "mail-send-hostile": (
        [
            *("mail", "send", "--to", "\x1b[31mAnn\u202e <ann@shop.example>"),
            *("--subject", "\x1b]0;owned\x07 h\u202ei\nBcc: eve@shop.example"),
            *("--text", "-", "--dry-run"),
        ],
        {**REPLIES, "stdin": "\x1b[2Jgo\u202ene\r\n"},
    ),
    "mail-send-unreadable": (
        [*SEND, "--to", "ann at shop, bob@shop.example", "--yes"],
        REPLIES,
    ),
    "mail-send-unreadable-json": (
        [*SEND, "--to", "nobody", "--cc", "", "--dry-run", "--json"],
        REPLIES,
    ),
    # What "$A, $B" becomes where the second is unset.
    "mail-send-empty-entry": (
        [*SEND, "--cc", "bob@shop.example, ", "--yes"],
        REPLIES,
    ),
    # #543 - drafts: their help, and one another program wrote, whose text
    # is hostile and which holds more than mailctl can keep. What a save, a
    # send, and a discard do is held by tests/test_utilities_drafts.py.
    "mail-draft-help": (["mail", "draft", "--help"], {}),
    "mail-draft-save-help": (["mail", "draft", "save", "--help"], {}),
    "mail-draft-show-help": (["mail", "draft", "show", "--help"], {}),
    "mail-draft-send-help": (["mail", "draft", "send", "--help"], {}),
    "mail-draft-discard-help": (["mail", "draft", "discard", "--help"], {}),
    "mail-draft-save-dry": (
        [
            *("mail", "draft", "save", "--to", "Ann <ann@shop.example>"),
            *("--bcc", "eve@shop.example", "--header", "X-Tag=a"),
            *("--subject", "40 units", "--text", "-", "--dry-run"),
        ],
        DRAFTED,
    ),
    "mail-draft-save-replace-dry": (
        [*("mail", "draft", "save", "--replace", "2"), "--dry-run"],
        DRAFTED,
    ),
    "mail-draft-save-replace-dry-json": (
        [
            *("mail", "draft", "save", "--replace", "1", "--subject", "New"),
            *("--dry-run", "--json"),
        ],
        DRAFTED,
    ),
    "mail-draft-save-empty": (["mail", "draft", "save"], DRAFTED),
    "mail-draft-save-no-folder": (
        ["mail", "draft", "save", "--subject", "Hi"],
        {},
    ),
    "mail-draft-show": (["mail", "draft", "show", "1"], DRAFTED),
    "mail-draft-show-hostile": (["mail", "draft", "show", "2"], DRAFTED),
    "mail-draft-show-hostile-json": (
        ["mail", "draft", "show", "2", "--json"],
        DRAFTED,
    ),
    "mail-draft-send-dry": (
        ["mail", "draft", "send", "1", "--dry-run"],
        DRAFTED,
    ),
    "mail-draft-send-dry-json": (
        ["mail", "draft", "send", "1", "--dry-run", "--json"],
        DRAFTED,
    ),
    "mail-draft-show-html": (["mail", "draft", "show", "3"], DRAFTED),
    "mail-draft-save-replace-html-dry": (
        [*("mail", "draft", "save", "--replace", "3"), "--dry-run"],
        DRAFTED,
    ),
    "mail-draft-send-html-dry": (
        ["mail", "draft", "send", "3", "--dry-run"],
        DRAFTED,
    ),
    "mail-draft-send-incomplete": (
        ["mail", "draft", "send", "2", "--yes"],
        DRAFTED,
    ),
    "mail-draft-discard-dry": (
        ["mail", "draft", "discard", "2", "--dry-run"],
        DRAFTED,
    ),
    "mail-draft-discard-dry-json": (
        ["mail", "draft", "discard", "1", "--dry-run", "--json"],
        DRAFTED,
    ),
    # #785 - Bcc and added headers: Bob is in Cc too, so he is not in Bcc.
    # What is sent names Eve nowhere, and the copy does.
    "mail-send-bcc-headers-yes": (
        [
            *(*SEND, "--cc", "bob@shop.example"),
            *("--bcc", "Eve <eve@shop.example>, bob@shop.example"),
            *("--header", "Reply-To=Zoë <zoe@shop.example>"),
            *("--header", "X-Campaign=für \u202ealle", "--yes"),
        ],
        REPLIES,
    ),
    "mail-send-bcc-headers-dry-json": (
        [
            *(*SEND, "--bcc", "eve@shop.example"),
            *("--header", "X-Tag=a=b", "--dry-run", "--json"),
        ],
        REPLIES,
    ),
    "mail-send-bcc-only-dry": (
        [
            *("mail", "send", "--bcc", "eve@shop.example"),
            *("--subject", "40 units", "--text", "-", "--dry-run"),
        ],
        REPLIES,
    ),
    # With no copy kept, nothing says a copy has the Bcc line. One person
    # gets it, and where answers go is still said again at the end.
    "mail-send-bcc-reply-to-no-copy": (
        [
            *("mail", "send", "--bcc", "eve@shop.example"),
            *("--header", "Reply-To=Zoë <zoe@shop.example>"),
            *("--subject", "40 units", "--text", "-", "--dry-run"),
        ],
        {**REPLIES, "folders": []},
    ),
    "mail-send-nobody": (
        [
            *("mail", "send", "--cc", "bob@shop.example"),
            *("--subject", "40 units", "--text", "-", "--yes"),
        ],
        REPLIES,
    ),
    "mail-send-header-reserved": (
        [*SEND, "--header", "bcc=eve@shop.example", "--yes"],
        REPLIES,
    ),
    "mail-send-header-reserved-json": (
        [*SEND, "--header", "Date=x", "--dry-run", "--json"],
        REPLIES,
    ),
    "mail-send-header-family": (
        [*SEND, "--header", "Content-Anything=x", "--yes"],
        REPLIES,
    ),
    "mail-send-header-line-break": (
        [*SEND, "--header", "X-Tag=a\r\nBcc: eve@shop.example", "--yes"],
        REPLIES,
    ),
    "mail-reply-bcc-headers-dry": (
        [
            *(*REPLY, "--bcc", "eve@shop.example"),
            *("--header", "X-Tag=one", "--header", "X-Tag=two", "--dry-run"),
        ],
        REPLIES,
    ),
    "mail-send-no-options": (["mail", "send"], REPLIES),
    "mail-send-text-empty": ([*SEND, "--yes"], {**REPLIES, "stdin": "\n"}),
    "mail-send-no-sender": ([*SEND, "--user", "mailbox", "--yes"], REPLIES),
    "mail-send-copy-refused": (
        [*SEND, "--yes"],
        {**REPLIES, "imap_failures": {"append": "[OVERQUOTA] full"}},
    ),
    "mail-send-interrupted-copying": (
        [*SEND, "--yes"],
        {**REPLIES, "stop": ("copy", KeyboardInterrupt())},
    ),
    "mail-send-unexpected-closing": (
        [*SEND, "--yes"],
        {**REPLIES, "stop": ("logout", RuntimeError("surprise"))},
    ),
    "view-stale-uidvalidity": (
        ["mail", "view", "4", "--uidvalidity", STALE],
        MAIL,
    ),
    "view-uidvalidity": (
        ["mail", "view", "4", "--uidvalidity", CURRENT],
        MAIL,
    ),
    "search-like-stale-uidvalidity": (
        ["mail", "search", "--like", "3", "--uidvalidity", STALE],
        {},
    ),
    "search-uidvalidity-no-like": (
        ["mail", "search", "--uidvalidity", CURRENT],
        {},
    ),
    "add-like-stale-uidvalidity": (
        [
            "filter",
            "add",
            "--like",
            "3",
            "--move-to",
            "Lists",
            "--uidvalidity",
            STALE,
            "--dry-run",
        ],
        {},
    ),
    "add-uidvalidity-no-like": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists",
            "--uidvalidity",
            CURRENT,
        ],
        {},
    ),
    "apply-like-stale-uidvalidity": (
        [
            "filter",
            "apply",
            "--like",
            "2",
            "--move-to",
            "Lists",
            "--uidvalidity",
            STALE,
            "--yes",
        ],
        {},
    ),
    "mark-read-unread": (["mail", "mark", "1", "--read", "--unread"], MARKED),
    "mark-nothing": (["mail", "mark", "1"], MARKED),
    "mark-bad-keyword": (
        ["mail", "mark", "1", "--keyword", "two words"],
        MARKED,
    ),
    "mark-system-keyword": (
        ["mail", "mark", "1", "--keyword", "\\Deleted"],
        MARKED,
    ),
    "mark-keyword-both": (
        ["mail", "mark", "1", "--keyword", "$Todo", "--no-keyword", "$todo"],
        MARKED,
    ),
    "list": (["filterset", "list"], {}),
    "list-verbose": (["filterset", "list", "--verbose"], {}),
    # One script, and a listing sievelib read an empty name out of (#119).
    "list-stray-line": (["filterset", "list"], {"stray": 1}),
    "test-stray-line": (["server", "test"], {"stray": 1}),
    "show": (["filterset", "show"], {}),
    "rules": (["filter", "list"], {}),
    "folders": (["folder", "list"], {}),
    # #205: an ALERT is shown on stderr without --verbose, once however
    # often it is sent -- in the greeting and again as the login runs --
    # and one on a refused login is shown before the failure.
    "folders-alert": (["folder", "list"], ALERTS),
    "folders-alert-json": (["folder", "list", "--json"], ALERTS),
    "folders-alert-verbose": (["folder", "list", "-v"], ALERTS),
    "folders-alert-login-refused": (
        ["folder", "list"],
        {
            "imap_responses": {
                "login": [b"a1 NO [ALERT] Account suspended; call support"]
            },
            "imap_failures": {"login": "Account suspended; call support"},
        },
    ),
    "folders-counts": (["folder", "list", "--counts"], COUNTED),
    # #711: marked beside "(not subscribed)", and without it.
    "folders-parent-only": (["folder", "list"], PARENTS_LISTED),
    "folders-counts-parent-only": (
        ["folder", "list", "--counts"],
        PARENTS_LISTED,
    ),
    "folders-counts-nosize": (["folder", "list", "--counts"], COUNTED_NO_SIZE),
    # A server without LIST-STATUS: refused, naming it, rather than a
    # STATUS per folder.
    "folders-counts-refused": (["folder", "list", "--counts"], {}),
    # #457: a first run with nothing set names host, the setting the
    # README asks for, not imap_host, which only overrides it for mail.
    "folders-no-host": (
        ["folder", "list"],
        {"unset": ("MAILCTL_HOST", "MAILCTL_USER")},
    ),
    # And 'config test' says so too, before any password prompt: nothing
    # is asked, so a prompt that ended at once is never reached.
    "config-test-no-host": (
        ["config", "test"],
        {
            "unset": ("MAILCTL_HOST", "MAILCTL_USER", "MAILCTL_PASSWORD"),
            "prompt_eof": True,
        },
    ),
    # A password prompt whose input ends is no password, coded, never an
    # unexpected EOFError.
    "folders-prompt-eof": (
        ["folder", "list"],
        {"unset": ("MAILCTL_PASSWORD",), "prompt_eof": True},
    ),
    # #466: and says the prompt ended, on --json's line as well.
    "folders-prompt-eof-json": (
        ["folder", "list", "--json"],
        {"unset": ("MAILCTL_PASSWORD",), "prompt_eof": True},
    ),
    # #485: with no terminal nothing is asked, so the refusal is the plain
    # no_password, the only line on stderr.
    "folders-no-terminal": (
        ["folder", "list"],
        {"unset": ("MAILCTL_PASSWORD",), "no_terminal": True},
    ),
    "folders-no-terminal-json": (
        ["folder", "list", "--json"],
        {"unset": ("MAILCTL_PASSWORD",), "no_terminal": True},
    ),
    # #489: and the two reports name no prompt as the password's source,
    # since none is offered: unset, with the same refusal as the run, or
    # the missing setting first where the account is not named (#457).
    "config-test-no-terminal": (
        ["config", "test"],
        {"unset": ("MAILCTL_PASSWORD",), "no_terminal": True},
    ),
    "config-test-no-host-no-terminal": (
        ["config", "test"],
        {
            "unset": ("MAILCTL_HOST", "MAILCTL_USER", "MAILCTL_PASSWORD"),
            "no_terminal": True,
        },
    ),
    "test-no-terminal": (
        ["server", "test"],
        {"unset": ("MAILCTL_PASSWORD",), "no_terminal": True},
    ),
    "test": (["server", "test"], {}),
    # #440: the settings, the mail half, and one line on the filter half;
    # each half failing in turn, the mail half first since it is probed
    # first.
    "config-test": (["config", "test"], {}),
    "config-test-mail-refused": (
        ["config", "test"],
        {"imap_failures": {"login": "[AUTHENTICATIONFAILED] failed"}},
    ),
    "config-test-filter-refused": (
        ["config", "test"],
        {"sieve_login": False},
    ),
    # A server that advertises neither ID nor NAMESPACE, and sends only
    # the SIEVE line: the report says so rather than leaving gaps.
    "probe-bare": (["server", "probe"], {}),
    "test-verbose": (["server", "test", "-v"], {}),
    "test-env-file": (
        ["server", "test", "--env-file", "--sieve-port", "4192"],
        {"env": ENV_FILE, "config": 'sieve_tls = "ssl"\n'},
    ),
    "test-env-file-missing": (
        ["server", "test", "--env-file", "nowhere.env"],
        {},
    ),
    # #243: --env-file and --provider before the command as well as after
    # it; the backup lands where the env file says, from either side.
    "backup-env-file-first": (
        ["--env-file", ".env", "filterset", "backup"],
        {"env": BACKUP_ENV_FILE},
    ),
    "backup-env-file-after": (
        ["filterset", "backup", "--env-file", ".env"],
        {"env": BACKUP_ENV_FILE},
    ),
    "backup-provider-first": (
        ["--provider", "mxroute", "filterset", "backup"],
        {},
    ),
    "provider-first-unknown": (
        ["--provider", "nosuch", "filter", "list"],
        {},
    ),
    # #265: and between the group and the action.
    "backup-env-file-between": (
        ["filterset", "--env-file", ".env", "backup"],
        {"env": BACKUP_ENV_FILE},
    ),
    "provider-between-unknown": (
        ["filter", "--provider", "nosuch", "list"],
        {},
    ),
    # #61: the Password line reports the outcome of reading it, so a
    # refused file is not shown as "set" above its own refusal.
    "test-password-refused": (
        ["server", "test", "--password-file", "<FILE>"],
        {"file": "not-a-real-password\n", "file_mode": 0o644},
    ),
    "test-password-file": (
        ["server", "test", "--password-file", "<FILE>"],
        {"file": "not-a-real-password\n"},
    ),
    # #50: backup_dir expands $VAR / ${VAR} and ~, like any path setting.
    "backup-dir-expanded": (
        ["filterset", "backup"],
        {"config": 'backup_dir = "${XDG_CONFIG_HOME}/elsewhere"\n'},
    ),
    "backup-dry": (["filterset", "backup", "--dry-run"], {}),
    "backup-noactive": (["filterset", "backup"], {"active": None}),
    "subscribe": (["folder", "subscribe", "spam"], {}),
    "subscribe-dry": (["folder", "subscribe", "INBOX.spam", "--dry-run"], {}),
    "subscribe-already": (["folder", "subscribe", "Lists"], {}),
    "subscribe-missing": (["folder", "subscribe", "Nowhere"], {}),
    "unsubscribe": (["folder", "unsubscribe", "Lists"], {}),
    "unsubscribe-already": (["folder", "unsubscribe", "spam"], {}),
    "unsubscribe-missing": (["folder", "unsubscribe", "Nowhere"], {}),
    # #155: a folder made on its own, not only by --create-folder.
    "create-folder-dry": (
        ["folder", "create", "Lists/GitHub", "--dry-run"],
        {},
    ),
    "create-folder-yes": (["folder", "create", "Lists/GitHub", "--yes"], {}),
    "create-folder-nosub": (
        ["folder", "create", "New", "--no-subscribe", "--yes"],
        {},
    ),
    # #616: a name the host documents as an alias is warned about and made.
    "create-folder-alias-yes": (
        ["folder", "create", "Sent Items", "--yes"],
        {},
    ),
    "create-folder-alias-silenced": (
        ["folder", "create", "Sent Items", "--yes"],
        ALIAS_SILENCED,
    ),
    "create-folder-alias-nested": (
        ["folder", "create", "Lists/Spam", "--yes"],
        {},
    ),
    # The same warning where a filter command creates the folder.
    "add-alias-dry": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "add-alias-silenced": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
        ],
        ALIAS_SILENCED,
    ),
    "add-alias-nested": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/Spam",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "apply-alias-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "apply-alias-silenced": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Sent Items",
            "--create-folder",
            "--dry-run",
        ],
        ALIAS_SILENCED,
    ),
    "apply-alias-nested": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists/Spam",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "rename-folder-alias-silenced": (
        ["folder", "rename", "Lists", "Archive", "--dry-run"],
        ALIAS_SILENCED,
    ),
    "apply-all-folders-aliases-dry": (
        [
            "filter",
            "apply",
            "--from",
            "github.com",
            "--move-to",
            "Lists",
            "--all-folders",
            "--dry-run",
        ],
        ALIAS_FOLDERS,
    ),
    "create-folder-notty": (["folder", "create", "New"], {}),
    "create-folder-parents": (
        ["folder", "create", "Work/2026/Q3", "--dry-run"],
        {},
    ),
    "create-folder-parent-nosub": (
        ["folder", "create", "Work/2026", "--no-subscribe", "--dry-run"],
        {},
    ),
    "create-folder-exists": (["folder", "create", "Lists"], {}),
    "create-folder-parent-only-dry": (
        ["folder", "create", "Money", "--dry-run"],
        PARENT_ONLY,
    ),
    "create-folder-parent-only-yes": (
        ["folder", "create", "Money", "--yes"],
        PARENT_ONLY,
    ),
    "create-folder-parent-only-variant": (
        ["folder", "create", "Money", "--dry-run"],
        {"folders": [*PARENT_ONLY["folders"], ("INBOX.money", True)]},
    ),
    "apply-parent-only-create-nosub": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Money",
            "--create-folder",
            "--no-subscribe",
            "--yes",
        ],
        PARENT_ONLY,
    ),
    "apply-name-parent-only": (
        ["filter", "apply", "--name", "money", "--dry-run"],
        {
            **PARENT_ONLY,
            "script": 'require ["fileinto"];\n# rule:[money]\n'
            'if header :contains "from" "github.com"\n{\n'
            '\tfileinto "INBOX.Money";\n}\n',
        },
    ),
    "subscribe-parent-only": (["folder", "subscribe", "Money"], PARENT_ONLY),
    "create-folder-exists-nosub": (
        ["folder", "create", "Lists", "--no-subscribe"],
        {},
    ),
    "create-folder-unsubscribed": (["folder", "create", "spam"], {}),
    "create-folder-case-variant": (["folder", "create", "lists", "--yes"], {}),
    "add-nosubscribe-alone": (
        ["filter", "add", *GITHUB, "--move-to", "Lists", "--no-subscribe"],
        {},
    ),
    "move-dry": (
        ["filter", "move", "bin-the-noise", "--first", "--dry-run"],
        {},
    ),
    "move-yes": (["filter", "move", "bin-the-noise", "--first", "--yes"], {}),
    "move-notty": (["filter", "move", "keep-boss", "--last"], {}),
    "move-noop": (["filter", "move", "keep-boss", "--first"], {}),
    "move-unknown": (["filter", "move", "phantom", "--first"], {}),
    "move-anchor-unknown": (
        ["filter", "move", "keep-boss", "--after", "phantom"],
        {},
    ),
    "move-self-anchor": (
        ["filter", "move", "keep-boss", "--before", "keep-boss"],
        {},
    ),
    "move-no-position": (["filter", "move", "keep-boss"], {}),
    "move-starves": (
        ["filter", "move", "all-lists", "--first", "--dry-run"],
        {"script": NARROW_THEN_BROAD},
    ),
    "restore-dry": (
        ["filterset", "restore", "<FILE>", "--dry-run"],
        {"file": ONE_RULE},
    ),
    "restore-yes": (
        ["filterset", "restore", "<FILE>", "--yes"],
        {"file": ONE_RULE},
    ),
    "restore-notty": (["filterset", "restore", "<FILE>"], {"file": ONE_RULE}),
    "restore-identical": (
        ["filterset", "restore", "<FILE>", "--yes"],
        {"file": "SAME"},
    ),
    "restore-over-unparseable": (
        ["filterset", "restore", "<FILE>", "--yes"],
        {"file": ONE_RULE, "script": "if {{{ broken\n"},
    ),
    "restore-rejected": (
        ["filterset", "restore", "<FILE>", "--yes"],
        {"file": ONE_RULE, "reject": True},
    ),
    "restore-missing-file": (
        ["filterset", "restore", "/nonexistent/x.sieve"],
        {},
    ),
    # #52: a named target, and an empty file refused unless asked for.
    "restore-script": (
        ["filterset", "restore", "<FILE>", "--filterset", "spare", "--yes"],
        {"file": ONE_RULE, "others": {"spare": "# nothing yet\n"}},
    ),
    # #54: with nothing active a bare restore names --filterset; naming the
    # deactivated script is the recovery, and activates it.
    "restore-noactive": (
        ["filterset", "restore", "<FILE>", "--yes"],
        {"file": ONE_RULE, "active": None, "others": {"managesieve": "x\n"}},
    ),
    "restore-noactive-script": (
        [
            "filterset",
            "restore",
            "<FILE>",
            "--filterset",
            "managesieve",
            "--yes",
        ],
        {"file": ONE_RULE, "active": None, "others": {"managesieve": "x\n"}},
    ),
    "restore-empty": (
        ["filterset", "restore", "<FILE>", "--yes"],
        {"file": "\n"},
    ),
    "restore-empty-allowed": (
        ["filterset", "restore", "<FILE>", "--allow-empty", "--dry-run"],
        {"file": ""},
    ),
    # #551: switching the filter set that runs, uploading nothing.
    "activate-dry": (
        ["filterset", "activate", "spare", "--dry-run"],
        {"others": {"spare": "# nothing yet\n"}},
    ),
    "activate-yes": (
        ["filterset", "activate", "spare", "--yes"],
        {"others": {"spare": "# nothing yet\n"}},
    ),
    "activate-notty": (
        ["filterset", "activate", "spare"],
        {"others": {"spare": "# nothing yet\n"}},
    ),
    "activate-already": (["filterset", "activate", "managesieve"], {}),
    "activate-unknown": (["filterset", "activate", "phantom"], {}),
    "activate-noactive": (
        ["filterset", "activate", "managesieve", "--yes"],
        {"active": None, "others": {"managesieve": "x\n"}},
    ),
    "deactivate-dry": (["filterset", "deactivate", "--dry-run"], {}),
    "deactivate-yes": (["filterset", "deactivate", "--yes"], {}),
    "deactivate-notty": (["filterset", "deactivate"], {}),
    "deactivate-none": (
        ["filterset", "deactivate", "--yes"],
        {"active": None, "others": {"managesieve": "x\n"}},
    ),
    "add-dry-missing": (
        ["filter", "add", *GITHUB, "--move-to", "Lists/GitHub", "--dry-run"],
        {},
    ),
    "add-dry-sievecreate": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "add-dry-sievecreate-nosub": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--no-subscribe",
            "--dry-run",
        ],
        {},
    ),
    "add-real-sievecreate": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
        ],
        {},
    ),
    "add-noimap-sievecreate": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--no-mail",
        ],
        {},
    ),
    "add-dry-imapcreate": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--dry-run",
        ],
        {"caps": NO_MAILBOX},
    ),
    "add-real-imapcreate": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--mark-read",
        ],
        {"caps": NO_MAILBOX},
    ),
    "add-real-imapcreate-verbose": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "-v",
        ],
        {"caps": NO_MAILBOX},
    ),
    "add-real-exists": (
        ["filter", "add", *GITHUB, "--move-to", "Lists", "--first"],
        {},
    ),
    "add-real-noconfirm": (
        ["filter", "add", *GITHUB, "--move-to", "Lists"],
        {},
    ),
    "apply-folders-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--folder",
            "INBOX",
            "--folder",
            "Lists",
            "--move-to",
            "spam",
            "--dry-run",
        ],
        TWO_FOLDERS,
    ),
    "apply-folders-yes": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--folder",
            "INBOX",
            "--folder",
            "Lists",
            "--move-to",
            "spam",
            "--yes",
        ],
        TWO_FOLDERS,
    ),
    "apply-folders-dry-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--folder",
            "INBOX",
            "--folder",
            "Lists",
            "--move-to",
            "spam",
            "--dry-run",
            "--json",
        ],
        TWO_FOLDERS,
    ),
    "apply-all-folders-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--all-folders",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        MARKED_FOLDERS,
    ),
    "apply-all-folders-settings-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--all-folders",
            "--flag",
            "\\Flagged",
            "--dry-run",
        ],
        {
            **TWO_FOLDERS,
            "folders": [("Trash", True), ("Junk", True)],
            "config": 'trash_folder = "Trash"\njunk_folder = "Junk"\n',
        },
    ),
    "apply-folders-overcap": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--folder",
            "INBOX",
            "--folder",
            "Lists",
            "--move-to",
            "spam",
            "--max-messages",
            "50",
            "--yes",
        ],
        THIRTY_EACH,
    ),
    "apply-folders-and-all-refused": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--folder",
            "INBOX",
            "--all-folders",
            "--move-to",
            "spam",
        ],
        {},
    ),
    "apply-folders-like-refused": (
        [
            "filter",
            "apply",
            "--like",
            "1",
            "--all-folders",
            "--move-to",
            "spam",
        ],
        {},
    ),
    # #512: a saved filter applied by its name, as it stands.
    "apply-name-dry": (
        ["filter", "apply", "--name", "keep-boss", "--dry-run"],
        {
            "mail": {4: message("boss@example.com", "Q3 numbers")},
            "folders": [("INBOX.Boss", True)],
        },
    ),
    "apply-name-criteria-dry": (
        [
            "filter",
            "apply",
            "--from",
            "boss@example.com",
            "--move-to",
            "INBOX.Boss",
            "--flag",
            "\\Flagged",
            "--dry-run",
        ],
        {
            "mail": {4: message("boss@example.com", "Q3 numbers")},
            "folders": [("INBOX.Boss", True)],
        },
    ),
    "apply-name-all-folders-dry": (
        [
            "filter",
            "apply",
            "--name",
            "keep-boss",
            "--all-folders",
            "--dry-run",
        ],
        {
            "mail": {4: message("boss@example.com", "Q3 numbers")},
            "folders": [("INBOX.Boss", True)],
        },
    ),
    "apply-name-unknown": (
        ["filter", "apply", "--name", "nope", "--dry-run"],
        {},
    ),
    "apply-name-not-modelled": (
        ["filter", "apply", "--name", "big", "--dry-run"],
        {
            "script": 'require ["fileinto"];\n# rule:[big]\n'
            'if size :over 100K\n{\n\tfileinto "INBOX.Big";\n}\n',
        },
    ),
    "apply-name-beside-criteria": (
        ["filter", "apply", "--name", "keep-boss", *GITHUB, "--dry-run"],
        {},
    ),
    # #510: --stop is an action flag too, refused beside --name as
    # --no-stop is.
    "apply-name-beside-stop": (
        ["filter", "apply", "--name", "keep-boss", "--stop", "--dry-run"],
        {},
    ),
    "apply-dry-overcap": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--dry-run",
            "--max-messages",
            "1",
        ],
        {},
    ),
    # #149: add saves the rule only, so the existing-mail pass's flags --
    # and from-message, which --like replaced -- are gone rather than
    # ignored.
    "add-noapply-gone": (
        ["filter", "add", *GITHUB, "--move-to", "Lists", "--no-apply"],
        {},
    ),
    "add-maxmessages-gone": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists",
            "--max-messages",
            "1",
        ],
        {},
    ),
    "from-message-gone": (["from-message", "--uid", "2"], {}),
    # #219: the commands are grouped; an old name is refused, naming the
    # command it is now, and never run.
    "gone-rules": (["rules"], {}),
    "gone-messages": (["messages", "--folder", "INBOX"], {}),
    "gone-add": (["add", "--from", "a@b.c", "--move-to", "X"], {}),
    "gone-save-baseline": (["--verbose", "save-baseline"], {}),
    "gone-help-rules": (["help", "rules"], {}),
    "help-top": (["--help"], {}),
    "help-filter": (["help", "filter"], {}),
    "help-server-baseline": (["server", "baseline", "--help"], {}),
    # #458: a command's own options, the connection options in a line, and
    # the page that lists them.
    "help-folder-list": (["folder", "list", "--help"], {}),
    "help-connection": (["help", "connection"], {}),
    # #612: which mailctl this is, by the command, as a document, and as
    # --version; it reads no settings, so it ignores one given.
    "version": (["version"], {}),
    "version-json": (["version", "--json"], {}),
    "version-flag": (["--version"], {}),
    "version-provider": (["--provider", "mxroute", "version"], {}),
    "group-without-action": (["filter"], {}),
    "add-noimap": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--no-mail",
            "--dry-run",
        ],
        {},
    ),
    "add-noimap-create-nomailbox": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "X",
            "--no-mail",
            "--create-folder",
        ],
        {"caps": NO_MAILBOX},
    ),
    "add-noaction": (["filter", "add", *GITHUB], {}),
    "add-nocriteria": (["filter", "add", "--move-to", "Lists"], {}),
    "add-redirect": (["filter", "add", *GITHUB, "--redirect", "x@y.z"], {}),
    "add-vacation": (["filter", "add", *GITHUB, "--vacation", "hi"], {}),
    "add-discard": (["filter", "add", *GITHUB, "--discard"], {}),
    "add-flag-only": (["filter", "add", *GITHUB, "--flag", "\\Flagged"], {}),
    # #510: --stop beside --no-stop. A filter that only flags usually lets
    # later filters see the message here, so --no-stop is the usual and a
    # stop is not; a move usually stops, so --no-stop is not the usual.
    # Both flags at once are refused, exit 2, coded. Without either, every
    # add above still uploads what it did before: the putscript lines.
    "add-flag-only-stop": (
        ["filter", "add", *GITHUB, "--flag", "\\Flagged", "--stop"],
        {},
    ),
    "add-flag-only-no-stop": (
        ["filter", "add", *GITHUB, "--flag", "\\Flagged", "--no-stop"],
        {},
    ),
    "add-move-no-stop-dry": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "INBOX.Boss",
            "--no-stop",
            "--dry-run",
        ],
        {},
    ),
    "add-stop-and-no-stop": (
        ["filter", "add", *GITHUB, "--discard", "--stop", "--no-stop"],
        {},
    ),
    "add-stop-and-no-stop-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--discard",
            "--stop",
            "--no-stop",
            "--json",
        ],
        {},
    ),
    # #208: PUTSCRIPT's WARNINGS are shown on stderr without --verbose, a
    # line each; CHECKSCRIPT's, the same warnings about a temporary file,
    # only under --verbose. --json is a dry run, which uploads nothing.
    "add-warnings": (
        ["filter", "add", *GITHUB, "--flag", "\\Bogus"],
        SIEVE_WARNINGS,
    ),
    "add-warnings-verbose": (
        ["filter", "add", *GITHUB, "--flag", "\\Bogus", "-v"],
        SIEVE_WARNINGS,
    ),
    "add-warnings-json": (
        ["filter", "add", *GITHUB, "--flag", "\\Bogus", "--dry-run", "--json"],
        SIEVE_WARNINGS,
    ),
    "add-keep-only": (["filter", "add", *GITHUB, "--keep"], {}),
    "add-default-folder-extmissing": (
        ["filter", "add", *GITHUB, "--dry-run"],
        {"caps": ["imap4flags"], "config": 'default_folder = "Lists"\n'},
    ),
    "apply-fileinto-source-normalized": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--folder",
            "Lists",
            "--move-to",
            "INBOX.Lists",
            "--yes",
        ],
        {},
    ),
    "apply-fileinto-source": (
        ["filter", "apply", *GITHUB, "--move-to", "INBOX", "--yes"],
        {},
    ),
    "apply-discard-yes": (
        ["filter", "apply", *GITHUB, "--discard", "--yes"],
        {},
    ),
    "apply-flag-only": (
        ["filter", "apply", *GITHUB, "--flag", "\\Flagged", "--yes"],
        {},
    ),
    "apply-keep-only": (["filter", "apply", *GITHUB, "--keep", "--yes"], {}),
    "apply-keep-copy-yes": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists", "--keep", "--yes"],
        {},
    ),
    "apply-keep-copy-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--keep",
            "--dry-run",
        ],
        {},
    ),
    "apply-keep-copy-flag-yes": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--keep",
            "--mark-read",
            "--yes",
        ],
        {},
    ),
    "apply-discard-keep": (
        ["filter", "apply", *GITHUB, "--discard", "--keep", "--yes"],
        {},
    ),
    "apply-keep-rerun-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--keep",
            "--dry-run",
        ],
        KEEP_RERUN,
    ),
    "apply-keep-rerun-yes": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists", "--keep", "--yes"],
        KEEP_RERUN,
    ),
    "apply-keep-rerun-json": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--keep",
            "--dry-run",
            "--json",
        ],
        KEEP_RERUN,
    ),
    "apply-keep-rerun-all-held": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists", "--keep", "--yes"],
        {
            "mail": {uid: KEEP_RERUN["mail"][uid] for uid in (1, 2)},
            "folder_mail": {
                "INBOX.Lists": {
                    7: KEEP_RERUN["mail"][1],
                    8: KEEP_RERUN["mail"][2],
                },
            },
        },
    ),
    "add-before-unknown": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists",
            "--before",
            "phantom",
        ],
        {},
    ),
    "add-replace-existing": (
        [
            "filter",
            "add",
            "--subject",
            "newsletter",
            "--move-to",
            "Lists",
            "--name",
            "keep-boss",
            "--replace",
            "--first",
            "--dry-run",
        ],
        {},
    ),
    "add-replace-keeps-create": (
        [
            "filter",
            "add",
            "--subject",
            "newsletter",
            "--move-to",
            "INBOX.Lists",
            "--name",
            "made",
            "--replace",
            "--dry-run",
        ],
        {"script": CREATES_ITS_FOLDER},
    ),
    "add-replace-keeps-create-missing": (
        [
            "filter",
            "add",
            "--subject",
            "newsletter",
            "--move-to",
            "INBOX.Gone",
            "--name",
            "made",
            "--replace",
            "--dry-run",
        ],
        {"script": CREATES_ITS_FOLDER},
    ),
    "add-replace-create-disabled": (
        [
            "filter",
            "add",
            "--subject",
            "newsletter",
            "--move-to",
            "INBOX.Lists",
            "--name",
            "made",
            "--replace",
            "--disable-extension",
            "mailbox",
            "--dry-run",
        ],
        {"script": CREATES_ITS_FOLDER},
    ),
    "add-dup-name": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists",
            "--name",
            "keep-boss",
        ],
        {},
    ),
    "add-rejected": (
        ["filter", "add", *GITHUB, "--move-to", "Lists"],
        {"reject": True},
    ),
    "add-empty-account": (
        ["filter", "add", *GITHUB, "--move-to", "Lists"],
        {"active": None},
    ),
    "add-extmissing": (
        [
            "filter",
            "add",
            *GITHUB,
            "--mark-read",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"caps": ["fileinto"]},
    ),
    "apply-yes": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists", "--yes"],
        {},
    ),
    "apply-dry": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists", "--dry-run"],
        {},
    ),
    "apply-missing": (
        ["filter", "apply", *GITHUB, "--move-to", "Lists/GitHub"],
        {},
    ),
    # #56: 'lists' is not INBOX.Lists; the near miss is named, missing or
    # about to be created beside it.
    "apply-case-variant": (
        ["filter", "apply", *GITHUB, "--move-to", "lists"],
        {},
    ),
    "add-dry-create-case-variant": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "lists",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "apply-create": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--yes",
        ],
        {},
    ),
    "apply-parent-only": (
        ["filter", "apply", *GITHUB, "--move-to", "Money", "--yes"],
        PARENT_ONLY,
    ),
    "apply-parent-only-create": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Money",
            "--create-folder",
            "--yes",
        ],
        PARENT_ONLY,
    ),
    "add-parent-only-saved": (
        ["filter", "add", *GITHUB, "--move-to", "Money"],
        PARENT_ONLY,
    ),
    "add-parent-only": (
        ["filter", "add", *GITHUB, "--move-to", "Money", "--dry-run"],
        PARENT_ONLY,
    ),
    "apply-create-dry": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--dry-run",
        ],
        {},
    ),
    "add-imapcreate-rejected": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
        ],
        {"caps": NO_MAILBOX, "reject": True},
    ),
    "apply-create-nomatch": (
        [
            "filter",
            "apply",
            "--from",
            "nobody@x.y",
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--yes",
        ],
        {},
    ),
    "apply-nothing": (["filter", "apply", *GITHUB], {}),
    "apply-overcap": (
        [
            "filter",
            "apply",
            *GITHUB,
            "--move-to",
            "Lists",
            "--max-messages",
            "1",
            "--yes",
        ],
        {},
    ),
    "apply-discard-notty": (["filter", "apply", *GITHUB, "--discard"], {}),
    "apply-nomatch": (
        [
            "filter",
            "apply",
            "--from",
            "nobody@x.y",
            "--move-to",
            "Lists",
            "--yes",
        ],
        {},
    ),
    "disable-yes": (["filter", "disable", "keep-boss", "--yes"], {}),
    "disable-dry": (["filter", "disable", "keep-boss", "--dry-run"], {}),
    "disable-notty": (["filter", "disable", "keep-boss"], {}),
    "disable-unknown": (["filter", "disable", "phantom", "--yes"], {}),
    "disable-already": (
        ["filter", "disable", "keep-boss", "--yes"],
        {"script": DISABLED_BOSS},
    ),
    "disable-empty": (
        ["filter", "disable", "keep-boss", "--yes"],
        {"script": ""},
    ),
    "enable-yes": (
        ["filter", "enable", "keep-boss", "--yes"],
        {"script": DISABLED_BOSS},
    ),
    "enable-dry": (
        ["filter", "enable", "keep-boss", "--dry-run"],
        {"script": DISABLED_BOSS},
    ),
    "enable-already": (["filter", "enable", "keep-boss", "--yes"], {}),
    "enable-unknown": (
        ["filter", "enable", "phantom", "--yes"],
        {"script": DISABLED_BOSS},
    ),
    "enable-no-test": (
        ["filter", "enable", "keep-boss", "--yes"],
        {"script": BARE_FALSE},
    ),
    "rules-disabled": (["filter", "list"], {"script": DISABLED_BOSS}),
    # #598: matches added to a saved filter, the rest of it kept.
    "extend-like-dry": (
        ["filter", "extend", "code-hosts", "--like", "7", "--dry-run"],
        EXTENDABLE,
    ),
    "extend-like-real": (
        ["filter", "extend", "code-hosts", "--like", "7"],
        EXTENDABLE,
    ),
    "extend-like-json": (
        [
            "filter",
            "extend",
            "code-hosts",
            "--like",
            "7",
            "--dry-run",
            "--json",
        ],
        EXTENDABLE,
    ),
    # Both sets hold the filter, so writing the wrong one would succeed.
    "extend-other-set": (
        [
            *("filter", "extend", "code-hosts", "--like", "7"),
            *("--filterset", "spare"),
        ],
        {**EXTENDABLE, "others": {"spare": EXTENDABLE["script"]}},
    ),
    "extend-other-set-activate": (
        [
            *("filter", "extend", "code-hosts", "--like", "7"),
            *("--filterset", "spare", "--activate"),
        ],
        {**EXTENDABLE, "others": {"spare": EXTENDABLE["script"]}},
    ),
    "extend-stale-uidvalidity": (
        [
            *("filter", "extend", "code-hosts", "--like", "7"),
            *("--uidvalidity", STALE),
        ],
        EXTENDABLE,
    ),
    "extend-derive": (
        [
            *("filter", "extend", "code-hosts", "--like", "7"),
            *("--derive", "subject,cc", "--dry-run"),
        ],
        EXTENDABLE,
    ),
    "extend-narrows-dry": (
        ["filter", "extend", "both", "--like", "7", "--dry-run"],
        EXTENDABLE,
    ),
    "extend-narrows-real": (
        ["filter", "extend", "both", "--like", "7"],
        EXTENDABLE,
    ),
    "extend-one-row": (
        ["filter", "extend", "one-row", "--from", "ceo@x.org", "--dry-run"],
        EXTENDABLE,
    ),
    "extend-some-there": (
        [
            "filter",
            "extend",
            "code-hosts",
            "--list-id",
            "CLI.github.com",
            "--list-id",
            "other.example.com",
        ],
        EXTENDABLE,
    ),
    "extend-already-there": (
        ["filter", "extend", "code-hosts", "--list-id", "cli.github.com"],
        EXTENDABLE,
    ),
    "extend-already-there-json": (
        [
            "filter",
            "extend",
            "code-hosts",
            "--list-id",
            "cli.github.com",
            "--dry-run",
            "--json",
        ],
        EXTENDABLE,
    ),
    "extend-unknown": (
        ["filter", "extend", "phantom", "--from", "a@b.c"],
        EXTENDABLE,
    ),
    "extend-disabled": (
        ["filter", "extend", "keep-boss", "--from", "a@b.c"],
        {"script": DISABLED_BOSS},
    ),
    "extend-like-nothing": (
        ["filter", "extend", "code-hosts", "--like", "8"],
        EXTENDABLE,
    ),
    "extend-no-match": (["filter", "extend", "code-hosts"], EXTENDABLE),
    "extend-folder-alone": (
        ["filter", "extend", "both", "--from", "a@b.c", "--folder", "INBOX"],
        EXTENDABLE,
    ),
    "extend-state-refused": (
        ["filter", "extend", "both", "--from", "a@b.c", "--unread"],
        EXTENDABLE,
    ),
    "extend-body-compare": (
        ["filter", "extend", "exact", "--body", "word"],
        {
            "script": 'require ["fileinto"];\n# rule:[exact]\n'
            'if anyof (header :is "Subject" "hi") {\n'
            '    fileinto "INBOX.Lists";\n}\n'
        },
    ),
    # #216: only the name marker changes, disabled or not.
    "rename-yes": (["filter", "rename", "keep-boss", "The boss", "--yes"], {}),
    "rename-dry": (
        ["filter", "rename", "keep-boss", "The boss", "--dry-run"],
        {},
    ),
    "rename-notty": (["filter", "rename", "keep-boss", "The boss"], {}),
    "rename-disabled": (
        ["filter", "rename", "keep-boss", "The boss", "--yes"],
        {"script": DISABLED_BOSS},
    ),
    "rename-same": (
        ["filter", "rename", "keep-boss", "keep-boss", "--yes"],
        {},
    ),
    "rename-unknown": (
        ["filter", "rename", "phantom", "The boss", "--yes"],
        {},
    ),
    "rename-taken": (
        ["filter", "rename", "keep-boss", "bin-the-noise", "--yes"],
        {},
    ),
    "rename-blank": (["filter", "rename", "keep-boss", " ", "--yes"], {}),
    "rename-unwritable": (
        ["filter", "rename", "keep-boss", "two\nlines", "--yes"],
        {},
    ),
    "rename-empty-script": (
        ["filter", "rename", "keep-boss", "The boss", "--yes"],
        {"script": ""},
    ),
    "remove-yes": (["filter", "remove", "keep-boss", "--yes"], {}),
    "remove-dry": (["filter", "remove", "keep-boss", "--dry-run"], {}),
    "remove-unknown": (["filter", "remove", "phantom", "--yes"], {}),
    "remove-notty": (["filter", "remove", "keep-boss"], {}),
    "remove-empty": (
        ["filter", "remove", "keep-boss", "--yes"],
        {"script": ""},
    ),
    # Editing a stored script that is not the active one must not switch
    # which script the server runs (#53); --activate asks for exactly that.
    "remove-other-script": (
        ["filter", "remove", "keep-boss", "--filterset", "spare", "--yes"],
        {"others": {"spare": ONE_RULE}},
    ),
    "remove-other-script-activate": (
        [
            "filter",
            "remove",
            "keep-boss",
            "--filterset",
            "spare",
            "--activate",
            "--yes",
        ],
        {"others": {"spare": ONE_RULE}},
    ),
    # #149: --like takes the criteria from a message, as 'search --like'
    # does; a criteria flag replaces what was derived for its header.
    "add-like": (
        ["filter", "add", "--like", "2", "--move-to", "Lists", "--dry-run"],
        {},
    ),
    "add-like-listid": (
        ["filter", "add", "--like", "3", "--move-to", "Lists", "--dry-run"],
        {},
    ),
    "add-like-real": (
        ["filter", "add", "--like", "3", "--move-to", "Lists"],
        {},
    ),
    "add-like-combined": (
        [
            "filter",
            "add",
            "--like",
            "2",
            "--subject",
            "Issue",
            "--match",
            "all",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {},
    ),
    "add-like-folder": (
        [
            "filter",
            "add",
            "--like",
            "2",
            "--folder",
            "Lists",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {},
    ),
    "add-like-derive-missing": (
        [
            "filter",
            "add",
            "--like",
            "2",
            "--derive",
            "cc,list-id",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {},
    ),
    "add-like-nothing-derived": (
        [
            "filter",
            "add",
            "--like",
            "2",
            "--derive",
            "cc",
            "--move-to",
            "Lists",
        ],
        {},
    ),
    "add-like-missing": (
        ["filter", "add", "--like", "99", "--move-to", "Lists"],
        {},
    ),
    "add-like-noimap": (
        ["filter", "add", "--like", "2", "--move-to", "Lists", "--no-mail"],
        {},
    ),
    "add-folder-alone": (
        ["filter", "add", *GITHUB, "--folder", "Lists", "--move-to", "Lists"],
        {},
    ),
    "add-derive-alone": (
        ["filter", "add", *GITHUB, "--derive", "from", "--move-to", "Lists"],
        {},
    ),
    "apply-like": (
        ["filter", "apply", "--like", "3", "--move-to", "Lists", "--dry-run"],
        {},
    ),
    "apply-like-yes": (
        ["filter", "apply", "--like", "2", "--move-to", "Lists", "--yes"],
        {},
    ),
    "apply-like-combined": (
        [
            "filter",
            "apply",
            "--like",
            "2",
            "--subject",
            "Issue",
            "--match",
            "all",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {},
    ),
    # #149: --filter reads the document 'search --build-filter --json'
    # prints, from a file or standard input, instead of criteria flags.
    "add-filter": (
        [
            "filter",
            "add",
            "--filter",
            "<FILE>",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"file": FILTER_DOC},
    ),
    "add-filter-stdin": (
        ["filter", "add", "--filter", "-", "--move-to", "Lists", "--dry-run"],
        {"stdin": FILTER_DOC},
    ),
    "add-filter-both": (
        [
            "filter",
            "add",
            "--filter",
            "<FILE>",
            *GITHUB,
            "--move-to",
            "Lists",
        ],
        {"file": FILTER_DOC},
    ),
    "add-filter-match": (
        [
            "filter",
            "add",
            "--filter",
            "<FILE>",
            "--match",
            "all",
            "--move-to",
            "L",
        ],
        {"file": FILTER_DOC},
    ),
    "add-filter-like": (
        [
            "filter",
            "add",
            "--filter",
            "<FILE>",
            "--like",
            "2",
            "--move-to",
            "Lists",
        ],
        {"file": FILTER_DOC},
    ),
    "add-filter-bad": (
        ["filter", "add", "--filter", "<FILE>", "--move-to", "Lists"],
        {"file": '{"version": 2, "criteria": {}}\n'},
    ),
    "add-filter-missing": (
        [
            "filter",
            "add",
            "--filter",
            "/nonexistent/f.json",
            "--move-to",
            "Lists",
        ],
        {},
    ),
    "apply-filter": (
        [
            "filter",
            "apply",
            "--filter",
            "<FILE>",
            "--move-to",
            "Lists",
            "--yes",
        ],
        {"file": FILTER_DOC},
    ),
    "apply-filter-stdin": (
        [
            "filter",
            "apply",
            "--filter",
            "-",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"stdin": FILTER_DOC},
    ),
    "apply-filter-stdin-bad": (
        [
            "filter",
            "apply",
            "--filter",
            "-",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"stdin": "not json\n"},
    ),
    "apply-filter-both": (
        ["filter", "apply", "--filter", "-", *GITHUB, "--move-to", "Lists"],
        {"stdin": FILTER_DOC},
    ),
    # #152: body, date, and state criteria. Dates are fixed ones, never
    # --older-than, whose date moves with the day the snapshot is run.
    "search-more": (
        [
            "mail",
            "search",
            "--body",
            "merged",
            "--since",
            "2026-09-01",
            "--before",
            "2026-09-28",
            "--unread",
            "--flagged",
        ],
        MAIL,
    ),
    "search-body-nonascii": (["mail", "search", "--body", "Café"], MAIL),
    "search-bad-date": (["mail", "search", "--since", "1/9/2026"], {}),
    "search-bad-age": (["mail", "search", "--older-than", "0d"], {}),
    "search-empty-range": (
        ["mail", "search", "--since", "2026-09-28", "--before", "2026-09-01"],
        {},
    ),
    "search-build-filter-more": (
        [
            "mail",
            "search",
            "--build-filter",
            *GITHUB,
            "--body",
            "merged",
            "--since",
            "2026-09-01",
            "--older-than",
            "3w",
            "--unread",
        ],
        {},
    ),
    # #159: --sort, by the server where it advertises SORT (SORTED) and
    # client-side where it does not; --limit is taken after sorting.
    "search-sort-size": (
        ["mail", "search", "--sort", "size", "--reverse", "--limit", "2"],
        SORTED,
    ),
    "search-sort-size-fallback": (
        ["mail", "search", "--sort", "size", "--reverse", "--limit", "2"],
        MAIL,
    ),
    "search-sort-size-json": (
        [
            "mail",
            "search",
            "--sort",
            "size",
            "--reverse",
            "--limit",
            "2",
            "--json",
        ],
        SORTED,
    ),
    "search-sort-sent": (["mail", "search", "--sort", "sent"], SORTED),
    "search-sort-received-fallback": (
        ["mail", "search", "--sort", "received", "--reverse"],
        MAIL,
    ),
    "search-sort-uids-only": (
        ["mail", "search", "--sort", "size", "--reverse", "--uids-only"],
        SORTED,
    ),
    "search-sort-from-uids-only": (
        ["mail", "search", "--sort", "size", "--uids-only", *GITHUB],
        {"mail": {6: GITHUB_LONG}, "imap_caps": SORTED["imap_caps"]},
    ),
    "search-sort-raw": (
        ["mail", "search", "--raw", "UNSEEN", "--sort", "size"],
        SORTED,
    ),
    "search-sort-nonascii": (
        [
            "mail",
            "search",
            "--subject",
            "Café",
            "--sort",
            "size",
            "--limit",
            "1",
        ],
        SORTED,
    ),
    "search-sort-bad": (["mail", "search", "--sort", "from"], {}),
    "search-reverse-alone": (["mail", "search", "--reverse"], {}),
    "search-sort-build-filter": (
        ["mail", "search", "--sort", "size", "--build-filter", *GITHUB],
        {},
    ),
    "search-build-filter-more-json": (
        [
            "mail",
            "search",
            "--build-filter",
            "--json",
            *GITHUB,
            "--body",
            "merged",
            "--before",
            "2026-09-28",
            "--older-than",
            "30d",
            "--flagged",
        ],
        {},
    ),
    "apply-more": (
        [
            "filter",
            "apply",
            "--body",
            "merged",
            "--since",
            "2026-09-01",
            "--flagged",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        MAIL,
    ),
    "add-body": (
        [
            "filter",
            "add",
            *GITHUB,
            "--body",
            "merged",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"caps": [*FULL, "body"]},
    ),
    "add-body-json": (
        [
            "filter",
            "add",
            *GITHUB,
            "--body",
            "merged",
            "--move-to",
            "Lists",
            "--dry-run",
            "--json",
        ],
        {"caps": [*FULL, "body"]},
    ),
    "apply-more-json": (
        [
            "filter",
            "apply",
            "--body",
            "merged",
            "--since",
            "2026-09-01",
            "--before",
            "2026-09-28",
            "--flagged",
            "--move-to",
            "Lists",
            "--dry-run",
            "--json",
        ],
        MAIL,
    ),
    "search-more-json": (
        [
            "mail",
            "search",
            "--body",
            "merged",
            "--unread",
            "--since",
            "2026-09-01",
            "--json",
        ],
        MAIL,
    ),
    "add-body-unadvertised": (
        [
            "filter",
            "add",
            "--body",
            "merged",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {},
    ),
    "add-body-disabled": (
        [
            "filter",
            "add",
            "--body",
            "merged",
            "--disable-extension",
            "body",
            "--move-to",
            "Lists",
            "--dry-run",
        ],
        {"caps": [*FULL, "body"]},
    ),
    "add-body-compare-is": (
        [
            "filter",
            "add",
            "--body",
            "merged",
            "--compare",
            "is",
            "--move-to",
            "L",
        ],
        {},
    ),
    "add-state-refused": (
        ["filter", "add", *GITHUB, "--unread", "--move-to", "Lists"],
        {},
    ),
    "add-before-is-placement": (
        [
            "filter",
            "add",
            *GITHUB,
            "--before",
            "2026-09-01",
            "--move-to",
            "Lists",
        ],
        {},
    ),
    # #196: an empty anchor is refused before connecting, not appended.
    "add-before-empty": (
        ["filter", "add", *GITHUB, "--before", "", "--move-to", "Lists"],
        {},
    ),
    "add-filter-state-refused": (
        ["filter", "add", "--filter", "<FILE>", "--move-to", "Lists"],
        {
            "file": FILTER_DOC.replace(
                '"compare"', '"since": "2026-09-01",\n    "compare"'
            )
        },
    ),
    # #82: disabled_extensions, from a flag and from the config file, and
    # what 'add' does with it -- refuse, or fall back to IMAP creation.
    "test-disabled": (
        [
            "server",
            "test",
            "--disable-extension",
            "Mailbox",
            "--disable-extension",
            "copy",
        ],
        {},
    ),
    "test-disabled-config": (
        ["server", "test"],
        {"config": 'disabled_extensions = ["imap4flags"]\n'},
    ),
    # #85: 'none' from the flag clears the config file's list, and says so.
    "test-disabled-none": (
        ["server", "test", "--disable-extension", "none"],
        {"config": 'disabled_extensions = ["imap4flags"]\n'},
    ),
    "test-disabled-none-mixed": (
        [
            "server",
            "test",
            "--disable-extension",
            "none",
            "--disable-extension",
            "copy",
        ],
        {},
    ),
    "test-disabled-unknown": (
        ["server", "test", "--disable-extension", "mailbx"],
        {},
    ),
    # A name only the server lists gets a row, folded to lower case once.
    "test-server-only": (
        ["server", "test"],
        {"caps": ["FileInto", "fileinto", "Body", "imap4flags"]},
    ),
    "test-no-extensions": (["server", "test"], {"caps": []}),
    # #19: every kind of drift, a hostile capability value among them.
    "check-baseline-drift": (["server", "baseline", "check"], DRIFTED),
    "check-baseline-drift-json": (
        ["server", "baseline", "check", "--json"],
        DRIFTED,
    ),
    "save-baseline-drift-dry": (
        ["server", "baseline", "save", "--dry-run"],
        DRIFTED,
    ),
    "add-disabled-mailbox": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--disable-extension",
            "mailbox",
        ],
        {},
    ),
    "add-disabled-mailbox-noimap": (
        [
            "filter",
            "add",
            *GITHUB,
            "--move-to",
            "Lists/GitHub",
            "--create-folder",
            "--no-mail",
            "--disable-extension",
            "mailbox",
        ],
        {},
    ),
    "add-disabled-imap4flags": (
        [
            "filter",
            "add",
            *GITHUB,
            "--mark-read",
            "--move-to",
            "Lists",
            "--disable-extension",
            "imap4flags",
        ],
        {},
    ),
    # #5: a folder renamed, its subfolder with it, its subscriptions
    # carried, and the rules filing into either repointed.
    "rename-folder-dry": ([*RENAME_ARGS, "--dry-run"], RENAME),
    "rename-folder-dry-json": ([*RENAME_ARGS, "--dry-run", "--json"], RENAME),
    "rename-folder-yes": ([*RENAME_ARGS, "--yes"], RENAME),
    "rename-folder-notty": (RENAME_ARGS, RENAME),
    "rename-folder-no-rules": (
        ["folder", "rename", "spam", "Junk", "--yes"],
        {},
    ),
    "rename-folder-inbox": (["folder", "rename", "INBOX", "Archive"], {}),
    "rename-folder-missing": (["folder", "rename", "lists", "Archive"], {}),
    "rename-folder-exists": (["folder", "rename", "Lists", "spam"], {}),
    "rename-folder-case-clash": (["folder", "rename", "Lists", "Spam"], {}),
    "rename-folder-rejected": (
        [*RENAME_ARGS, "--yes"],
        {**RENAME, "reject": True},
    ),
    "rename-folder-rename-fails": (
        [*RENAME_ARGS, "--yes"],
        {**RENAME, "imap_failures": {"rename_folder": "NO [INUSE]"}},
    ),
    "rename-folder-subscribe-fails": (
        [*RENAME_ARGS, "--yes"],
        {**RENAME, "imap_failures": {"subscribe_folder": "NO quota"}},
    ),
    # #704: one login refused after the drop, not one for each change left.
    "rename-folder-login-refused": (
        [*RENAME_ARGS, "--yes"],
        {**RENAME, "imap_drops": ["subscribe_folder"], "imap_logins": 1},
    ),
    # #724: the connection drops before RENAME is answered.
    "rename-folder-no-answer": (
        [*RENAME_ARGS, "--yes"],
        {**RENAME, "imap_drops": ["rename_folder"]},
    ),
    # #21: proposals shown, applied, refused, and each kind skipped.
    "optimize-dry": (["filter", "optimize", "--dry-run"], OPTIMIZE),
    "optimize-dry-json": (
        ["filter", "optimize", "--dry-run", "--json"],
        OPTIMIZE,
    ),
    "optimize-yes": (["filter", "optimize", "--yes"], OPTIMIZE),
    "optimize-notty": (["filter", "optimize"], OPTIMIZE),
    "optimize-rejected": (
        ["filter", "optimize", "--yes"],
        {**OPTIMIZE, "reject": True},
    ),
    "optimize-skip": (
        [
            "filter",
            "optimize",
            "--skip",
            "merge",
            "--skip",
            "redundant",
            "--dry-run",
        ],
        OPTIMIZE,
    ),
    "optimize-skip-unknown": (
        ["filter", "optimize", "--skip", "tidy", "--dry-run"],
        OPTIMIZE,
    ),
    "optimize-nothing": (["filter", "optimize", "--yes"], {}),
    "optimize-empty": (["filter", "optimize", "--dry-run"], {"script": ""}),
}

# ############################################################################
# Running and recording
# ############################################################################


# ----------------------------------------------------------------------------
class Stdout(io.TextIOWrapper):
    """A captured stdout that is a terminal or a pipe, as asked.

    Backed by bytes, as a real one is, so a command writing to
    ``sys.stdout.buffer`` is recorded in order with its text output.
    """

    def __init__(self, tty: bool):
        self._bytes = io.BytesIO()
        super().__init__(self._bytes, encoding="utf-8", newline="")
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty

    def text(self) -> str:
        self.flush()

        return self._bytes.getvalue().decode("utf-8")


# ----------------------------------------------------------------------------
def save_baseline(edit, sieve, imap) -> None:
    """Save a baseline through the CLI, then edit it; forget its calls."""
    quiet = io.StringIO()

    with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        code = cli.main(["server", "baseline", "save", "--yes"])

    assert code == 0, quiet.getvalue()

    path = (
        Path(os.environ["XDG_CONFIG_HOME"])
        / "mailctl"
        / "baselines"
        / "mail.example.com.json"
    )

    if edit is not None:
        document = json.loads(path.read_text(encoding="utf-8"))
        text = edit(document)

        if text is None:
            text = json.dumps(document, indent=2) + "\n"

        path.write_text(text, encoding="utf-8")

    sieve.calls.clear()
    imap.calls.clear()


# ----------------------------------------------------------------------------
def drop_once(imap, method, monkeypatch) -> None:
    """Reset the mail connection at the next ``method``, once."""
    real = getattr(imap, method)

    def dropping(*args, **kwargs):
        monkeypatch.setattr(imap, method, real)

        raise ConnectionResetError("connection reset by peer")

    monkeypatch.setattr(imap, method, dropping)


# ----------------------------------------------------------------------------
def refuse_logins_after(accepted, imap, monkeypatch) -> None:
    """Have the mail server take ``accepted`` logins, then refuse each one,
    recording it."""
    real = imap.login

    def login(user, password):
        nonlocal accepted

        if accepted:
            accepted -= 1

            return real(user, password)

        imap.calls.append(("login refused", user))

        raise LoginError("[AUTHENTICATIONFAILED] Authentication failed.")

    monkeypatch.setattr(imap, "login", login)


# ----------------------------------------------------------------------------
def fake_smtp(options, imap, monkeypatch) -> list[tuple]:
    """Stand in for the connection that sends, and return the calls it
    gets. The mail server keeps the flags it is given, so that a mark can be
    read back. ``smtp_refusal`` is the refusal the server answers with,
    ``smtp_down`` what connecting to it raises. ``stop`` is a step, "send",
    "copy", "mark", or "logout", and what is raised at it."""
    calls: list[tuple] = []
    stops_at, stop = options.get("stop", ("", KeyboardInterrupt()))

    class FakeSmtp:
        def __init__(self, **settings):
            calls.append(("connect", settings["host"], settings["port"]))

        def open(self):
            if "smtp_down" in options:
                raise options["smtp_down"]

            calls.append(("login",))

        def close(self):
            calls.append(("close",))

        def send(self, sender, recipients, source):
            calls.append(("send", sender, tuple(recipients), source))

            if stops_at == "send":
                raise stop

            if "smtp_refusal" in options:
                raise options["smtp_refusal"]

            return "2.0.0 Ok: queued"

    monkeypatch.setattr("mailctl.providers.mxroute.smtp.SmtpSession", FakeSmtp)

    store, append = imap.add_flags, imap.append

    def add_flags(uids, flags):
        if stops_at == "mark":
            raise stop

        store(uids, flags)

        if not options.get("drops_flags"):
            imap.flags = {uid: tuple(flags) for uid in uids}

    def append_copy(*args, **kwargs):
        if stops_at == "copy":
            raise stop

        append(*args, **kwargs)

    monkeypatch.setattr(imap, "add_flags", add_flags)
    monkeypatch.setattr(imap, "append", append_copy)

    if stops_at == "logout":

        def logout():
            raise stop

        monkeypatch.setattr(imap, "logout", logout)

    return calls


# ----------------------------------------------------------------------------
def run_scenario(argv, options, imap, script, monkeypatch, tmp_path) -> str:
    """Run one invocation and render everything observable as text.

    ``imap`` is the conftest double, already patched in by ``fake_imap``.
    """
    sieve = FakeSieveClient(
        options.get("caps", FULL),
        options.get("active", "managesieve"),
        options.get("script", script),
        options.get("reject", False),
        options.get("others"),
        options.get("stray", 0),
        options.get("sieve_extra", b""),
        options.get("sieve_warnings"),
    )

    sieve.login = options.get("sieve_login", True)

    imap.messages = {
        1: message("noreply@github.com", "PR opened"),
        2: message("noreply@github.com", "Issue closed"),
        3: message(
            "list@lists.example.com", "Digest", "dev.lists.example.com"
        ),
        **options.get("mail", {}),
    }
    imap.flags = options.get("flags", {})
    imap.folder_messages = options.get("folder_mail", {})

    if "imap_caps" in options:
        imap.caps = set(options["imap_caps"])

    if "counts" in options:
        imap.counts = options["counts"]

    if "imap_id" in options:
        imap.id_response = options["imap_id"]

    # A third member is the folder's LIST attributes, such as a role.
    for folder, subscribed, *marks in options.get("folders", ()):
        imap.listing.append((tuple(marks), b".", folder.encode()))

        if subscribed:
            imap.subscriptions.append(((), b".", folder.encode()))

    for method, text in options.get("imap_failures", {}).items():
        imap.failures[method] = IMAPClientError(text)

    if "imap_welcome" in options:
        imap.welcome = options["imap_welcome"]

    imap.responses = dict(options.get("imap_responses", {}))

    for method in options.get("imap_drops", ()):
        drop_once(imap, method, monkeypatch)

    monkeypatch.setattr(sieve_client, "SieveClient", lambda *a, **k: sieve)
    if "file" in options:
        restore_file = tmp_path / "restore.sieve"
        text = script if options["file"] == "SAME" else options["file"]
        restore_file.write_text(text, encoding="utf-8")
        restore_file.chmod(options.get("file_mode", 0o600))
        argv = [str(restore_file) if arg == "<FILE>" else arg for arg in argv]

    if "env" in options:
        env_file = tmp_path / ".env"
        env_file.write_text(options["env"], encoding="utf-8")
        env_file.chmod(0o600)
        monkeypatch.chdir(tmp_path)

    if "config" in options:
        config_dir = Path(os.environ["XDG_CONFIG_HOME"]) / "mailctl"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text(options["config"])

    monkeypatch.setenv("MAILCTL_HOST", "mail.example.com")
    monkeypatch.setenv("MAILCTL_USER", "user@example.com")
    monkeypatch.setenv(
        "MAILCTL_PASSWORD", options.get("password", "not-a-real-password")
    )
    for name in options.get("unset", ()):
        monkeypatch.delenv(name)

    # Ctrl-D, or what else is given to end it, at a terminal: the prompt is
    # shown, so one must be there.
    if ending := options.get("prompt_eof"):

        def ended(prompt):
            raise EOFError if ending is True else ending

        monkeypatch.setattr(cli, "terminal_available", lambda: True)
        monkeypatch.setattr("getpass.getpass", ended)

    if options.get("no_terminal"):
        monkeypatch.setattr(cli, "terminal_available", lambda: False)

    stdin = io.StringIO(options.get("stdin", ""))
    monkeypatch.setattr(sys, "stdin", stdin)
    sending = argv[:2] in (["mail", "reply"], ["mail", "send"])
    smtp_calls = fake_smtp(options, imap, monkeypatch) if sending else []

    # What a person at a terminal types at the question; None is Ctrl-C.
    if "answer" in options:

        def answer(prompt):
            print(prompt)

            if options["answer"] is None:
                raise KeyboardInterrupt

            return options["answer"]

        monkeypatch.setattr(stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", answer)

    # What is really installed and checked out differs by machine and by
    # commit; tests/test_utilities_about.py is what reads it.
    monkeypatch.setattr(utilities.about, "describe", lambda: ABOUT)

    if options.get("presave"):
        save_baseline(options.get("baseline_edit"), sieve, imap)

    if "imap_logins" in options:
        refuse_logins_after(options["imap_logins"], imap, monkeypatch)

    out, err = Stdout(tty=options.get("tty", False)), io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    try:
        code = str(cli.main(argv))

    except SystemExit as exc:
        code = f"SystemExit({exc.code})"

    # The suite's settings stay in place: undoing them here is what let a
    # test reach a real account on 2026-12-24 (#758). The record below is
    # built from these capture objects, not from ``sys.stdout``.

    def scrub(text: str) -> str:
        text = text.replace(str(tmp_path), "<TMP>")

        # 'view --raw' keeps the source's CRLFs; shown as \r so the
        # snapshot file itself holds plain LF line endings.
        text = text.replace("\r", "\\r")

        text = re.sub(r"\d{8}T\d{6}(\.\d+)?Z?", "<STAMP>", text)

        # 'probe --report' dates itself by the day, and names this mailctl.
        text = re.sub(r"(Probed: )\d{4}-\d\d-\d\d", r"\1<DATE>", text)
        text = text.replace(f"mailctl `{__version__}`", "mailctl `<VERSION>`")

        if sending:
            text = re.sub(
                r"(\\r\\nDate: ).*?(\\r\\nMessage-ID: <).*?@",
                r"\1<DATE>\2<ID>@",
                text,
            )

        # 'probe' dates itself, extended form.
        return re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "<STAMP>", text)

    sections = [
        scrub(f"$ mailctl {' '.join(argv)}"),
        f"exit: {code}",
        "--- stdout",
        scrub(out.text()),
        "--- stderr",
        scrub(err.getvalue()),
        "--- sieve calls",
        *(repr(call) for call in sieve.calls),
        "--- imap calls",
        *(scrub(repr(call)) if sending else repr(call) for call in imap.calls),
    ]

    # Present even where it is empty, which shows that nothing was sent.
    if sending:
        sections += ["--- smtp calls", *(scrub(repr(c)) for c in smtp_calls)]

    return "\n".join(sections).rstrip("\n") + "\n"


# ----------------------------------------------------------------------------
def argparse_neutral(record: str) -> str:
    """A record with what argparse words differently by version made one.

    Three pieces of argparse's own text vary with the Python running it,
    and none is mailctl's: where a usage line wraps (3.13 lets a group
    break across lines, and puts a subcommand's ``...`` beside its choices),
    whether an invalid choice's list is quoted (it is before 3.12.8), and
    whether a short option repeats its metavar (it does before 3.13). So a
    usage block is compared as its words, the choices unquoted, and the
    metavar once; which options a usage names, and in what order, still
    has to match.
    """
    record = re.sub(
        r"^usage: .*(?:\n[ \t]+\S.*)*",
        lambda block: " ".join(block.group().split()),
        record,
        flags=re.MULTILINE,
    )

    record = re.sub(
        r"\(choose from ([^)]*)\)",
        lambda match: f"(choose from {match.group(1).replace(chr(39), '')})",
        record,
    )

    # 3.13 names an option's metavar once, after its last spelling: '-p,
    # --password PASSWORD' where earlier versions print '-p PASSWORD,
    # --password PASSWORD'.
    return re.sub(
        r"^(\s+-\w) (\S+), (--[\w-]+) \2$",
        r"\1, \3 \2",
        record,
        flags=re.MULTILINE,
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_cli_output_matches_its_snapshot(
    name, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    argv, options = SCENARIOS[name]
    snapshot = SNAPSHOTS / f"{name}.txt"

    actual = run_scenario(
        argv, options, fake_imap, roundcube_script, monkeypatch, tmp_path
    )

    # Left alone when only argparse's version-dependent text differs, so
    # regenerating under another Python does not rewrite a snapshot.
    if update_requested(os.environ) and not (
        snapshot.exists()
        and argparse_neutral(snapshot.read_text(encoding="utf-8"))
        == argparse_neutral(actual)
    ):
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_text(actual, encoding="utf-8")

    assert snapshot.exists(), (
        f"no snapshot for {name!r}; run with MAILCTL_UPDATE_SNAPSHOTS=1"
    )
    assert argparse_neutral(actual) == argparse_neutral(
        snapshot.read_text(encoding="utf-8")
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_hostile_text_reaches_the_terminal_escaped(
    name, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """What a sender or a stored script wrote is data, never a command to
    the terminal. The snapshot shows the escapes; this names the defect."""
    argv, options = SCENARIOS[name]

    actual = run_scenario(
        argv, options, fake_imap, roundcube_script, monkeypatch, tmp_path
    )

    output = actual.split("--- sieve calls")[0]

    assert "\x1b" not in output
    assert "\x07" not in output


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["server", "probe"],
        ["server", "probe", "--json"],
        ["server", "probe", "-v"],
        ["server", "probe", "--json", "-v"],
    ],
    ids=" ".join,
)
def test_probe_never_prints_the_password(
    argv, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """#101: nothing of the credential reaches stdout, stderr, or the
    document -- verbose protocol chatter included. The login is checked to
    have been handed the sentinel, so the absence is not vacuous."""
    sentinel = "s3ntinel-PROBE-never-shown-4b1d"
    logins = []
    login = fake_imap.login

    def recording_login(user, password):
        logins.append(password == sentinel)
        login(user, password)

    monkeypatch.setattr(fake_imap, "login", recording_login)

    actual = run_scenario(
        argv,
        {**PROBE, "password": sentinel},
        fake_imap,
        roundcube_script,
        monkeypatch,
        tmp_path,
    )

    assert logins == [True]
    assert "exit: 0" in actual
    assert sentinel not in actual


# ----------------------------------------------------------------------------
def outputs(record: str) -> tuple[str, str, str]:
    """The exit, stdout, and stderr of a rendered scenario."""
    head, rest = record.split("\n--- stdout\n", 1)
    stdout, rest = rest.split("\n--- stderr\n", 1)
    stderr = rest.split("\n--- sieve calls", 1)[0]

    return head.splitlines()[-1].removeprefix("exit: "), stdout, stderr


MACHINE = sorted(
    name
    for name, (argv, _) in SCENARIOS.items()
    if "--json" in argv or "--uids-only" in argv
)


# ----------------------------------------------------------------------------
def test_the_machine_output_scenarios_are_found():
    """Vacuous if the filter matched nothing."""
    assert "folders-json" in MACHINE
    assert "search-uids-only" in MACHINE
    assert "add-json-nodry" in MACHINE


# Non-zero exits that are a result, not a failure: the document is still
# printed. 'server baseline check' exits 3 or 4 on drift (#19).
RESULT_EXITS = {"server baseline check": ("3", "4")}


# Documents with a version of their own; every other --json document, and
# every failure line, carries json_output.JSON_VERSION.
OWN_VERSIONS = {
    "server probe": reports.PROBE_VERSION,
    "server baseline check": cli.DRIFT_VERSION,
    "server baseline show": baseline.BASELINE_VERSION,
}


# ----------------------------------------------------------------------------
def document_version(argv: list[str]) -> int:
    """The version the document ``argv`` prints on success carries."""
    if "--build-filter" in argv:
        return criteria.FILTER_VERSION

    for size in (3, 2):
        if " ".join(argv[:size]) in OWN_VERSIONS:
            return OWN_VERSIONS[" ".join(argv[:size])]

    return json_output.JSON_VERSION


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", MACHINE)
def test_stdout_holds_only_the_data(
    name, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """#151: under --json stdout is one document and nothing else, and a
    failure is one JSON line, the last on stderr; under --uids-only stdout
    is UIDs alone."""
    argv, options = SCENARIOS[name]
    code, stdout, stderr = outputs(
        run_scenario(
            argv, options, fake_imap, roundcube_script, monkeypatch, tmp_path
        )
    )

    if code.startswith("SystemExit"):
        # argparse's own usage error, before any output is chosen.
        assert stdout == ""

    elif "--uids-only" in argv and code == "0":
        assert all(line.isdigit() for line in stdout.splitlines()), stdout

    elif code == "0" or code in RESULT_EXITS.get(" ".join(argv[:3]), ()):
        assert json.loads(stdout)["version"] == document_version(argv)

    elif "--json" not in argv:
        # --uids-only is not JSON, so neither is its failure.
        assert stdout == ""
        assert stderr.startswith("mailctl: ")

    else:
        assert stdout == ""

        failure = json.loads(stderr.rstrip("\n").splitlines()[-1])

        assert failure["version"] == json_output.JSON_VERSION
        assert set(failure) == {"version", "error"}
        assert failure["error"]["message"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", MACHINE)
def test_no_output_carries_the_password(
    name, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """A Secret is never serialised: the password each run is given
    appears nowhere it prints, document or error."""
    sentinel = "s3ntinel-VALUE-never-shown-151"
    argv, options = SCENARIOS[name]

    record = run_scenario(
        argv,
        {**options, "password": sentinel},
        fake_imap,
        roundcube_script,
        monkeypatch,
        tmp_path,
    )

    assert sentinel not in record


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "options"),
    [
        (["server", "baseline", "save"], PROBE),
        (["server", "baseline", "save", "--yes", "-v"], DRIFTED),
        (["server", "baseline", "show"], BASELINE),
        (["server", "baseline", "check", "-v"], DRIFTED),
        (["server", "baseline", "check", "--json", "-v"], DRIFTED),
        (["server", "test"], DRIFTED),
    ],
    ids=lambda value: " ".join(value) if isinstance(value, list) else "",
)
def test_a_baseline_never_holds_or_prints_the_password(
    argv, options, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """#18: nothing of the credential reaches the saved file, stdout, or
    stderr. The login is checked to have been handed the sentinel, so the
    absence is not vacuous."""
    sentinel = "s3ntinel-BASELINE-never-shown-7e0a"
    logins = []
    login = fake_imap.login

    def recording_login(user, password):
        logins.append(password == sentinel)
        login(user, password)

    monkeypatch.setattr(fake_imap, "login", recording_login)

    actual = run_scenario(
        argv,
        {**options, "password": sentinel},
        fake_imap,
        roundcube_script,
        monkeypatch,
        tmp_path,
    )
    saved = tmp_path / "config" / "mailctl" / "baselines"
    files = list(saved.glob("*.json"))

    assert logins and all(logins)
    assert files, "no baseline file was written -- the check reads nothing"
    assert sentinel not in actual

    for path in files:
        assert sentinel not in path.read_text(encoding="utf-8")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["server", "baseline", "check", "--json"],
        ["server", "baseline", "check", "--json", "-v"],
        ["server", "baseline", "show", "--json"],
    ],
    ids=" ".join,
)
def test_a_baseline_json_document_is_all_of_stdout(
    argv, fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """Red if anything but the document reaches stdout -- --verbose's
    protocol chatter included -- so a script can parse it whole."""
    actual = run_scenario(
        argv, DRIFTED, fake_imap, roundcube_script, monkeypatch, tmp_path
    )
    stdout = actual.split("--- stdout\n", 1)[1].split("\n--- stderr", 1)[0]

    assert json.loads(stdout)["version"] == 1


# ----------------------------------------------------------------------------
def test_every_snapshot_belongs_to_a_scenario():
    """A renamed or dropped scenario must not leave a stale file behind."""
    names = {path.stem for path in SNAPSHOTS.glob("*.txt")}

    assert names, "no snapshots found -- the glob reads nothing"
    assert names == set(SCENARIOS)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({}, False, id="unset"),
        pytest.param({"CI": "true"}, False, id="ci-checking"),
        pytest.param({"MAILCTL_UPDATE_SNAPSHOTS": "1"}, True, id="local"),
    ],
)
def test_snapshot_rewriting_is_opt_in(environ, expected):
    assert update_requested(environ) is expected


# ----------------------------------------------------------------------------
def test_snapshot_rewriting_is_refused_under_ci():
    """#55: CI inheriting the variable would turn the tier into a no-op."""
    environ = {"MAILCTL_UPDATE_SNAPSHOTS": "1", "CI": "true"}

    with pytest.raises(pytest.fail.Exception, match="under CI"):
        update_requested(environ)


# The same usage as Python 3.12 and 3.13 wrap it.
USAGE_312 = """usage: mailctl view [-h] [--host HOST]
                    [--password-file PATH | -p PASSWORD]
                    uid
mailctl view: error: argument --raw: not allowed with argument --json
"""
USAGE_313 = """usage: mailctl view [-h] [--host HOST] [--password-file PATH |
                    -p PASSWORD]
                    uid
mailctl view: error: argument --raw: not allowed with argument --json
"""


# ----------------------------------------------------------------------------
def test_a_usage_wrapped_another_way_is_the_same_record():
    assert argparse_neutral(USAGE_312) == argparse_neutral(USAGE_313)


# ----------------------------------------------------------------------------
def test_quoted_and_unquoted_choices_are_the_same_record():
    quoted = "invalid choice: 'x' (choose from 'size', 'sent')"
    bare = "invalid choice: 'x' (choose from size, sent)"

    assert argparse_neutral(quoted) == argparse_neutral(bare)


# ----------------------------------------------------------------------------
def test_a_metavar_named_once_or_twice_is_the_same_record():
    before = "  -p PASSWORD, --password PASSWORD\n"
    since = "  -p, --password PASSWORD\n"

    assert argparse_neutral(before) == argparse_neutral(since)
    assert argparse_neutral(before) != argparse_neutral(
        "  -q PASSWORD, --password PASSWORD\n"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "changed",
    [
        pytest.param(USAGE_313.replace("[--host HOST] ", ""), id="option"),
        pytest.param(
            USAGE_313.replace("-p PASSWORD", "-P PASSWORD"), id="flag"
        ),
        pytest.param(USAGE_313.replace("uid", "UID"), id="positional"),
        pytest.param(USAGE_313.replace("--raw", "--json"), id="error"),
        pytest.param(USAGE_313.replace(" |\n", "\n"), id="group"),
    ],
)
def test_a_usage_that_says_something_else_still_differs(changed):
    """Red if the neutral form drops more than where argparse wraps."""
    assert argparse_neutral(changed) != argparse_neutral(USAGE_312)


# ----------------------------------------------------------------------------
def test_text_after_a_usage_keeps_its_layout():
    """Only the usage block is joined; an indented line after a blank one,
    as in a help page's option list, is compared as it is."""
    page = "usage: mailctl x [-h]\n\noptions:\n  -h, --help  show\n"

    assert argparse_neutral(page) == page
    assert argparse_neutral(page.replace("  -h", " -h")) != page


# ----------------------------------------------------------------------------
def test_server_test_wraps_its_notes_to_the_terminal_width(
    fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """#439: the notes and a long fact are filled to the terminal's width,
    read from COLUMNS, under one Note heading. Turns red if the width is
    fixed at 80 again, since every snapshot is recorded at 80."""
    monkeypatch.setenv("COLUMNS", "50")

    record = run_scenario(
        ["server", "test"],
        {},
        fake_imap,
        roundcube_script,
        monkeypatch,
        tmp_path,
    )
    stdout = record.split("--- stdout\n", 1)[1].split("--- stderr", 1)[0]
    lines = stdout.splitlines()
    notes = lines[lines.index("Note:") + 1 :]
    sieve = next(i for i, line in enumerate(lines) if "FILTER=SIEVE" in line)
    wrapped = notes + lines[sieve : sieve + 4]

    assert stdout.count("Note:") == 1
    assert [line for line in notes if line.startswith("  - ")] == [
        line for line in notes if line.strip().startswith("- ")
    ]
    assert len([line for line in notes if line.startswith("  - ")]) == 2
    assert all(len(line) <= 50 for line in wrapped)
    assert len(notes) > 6, "the notes were not wrapped at all"
    assert lines[sieve + 1].startswith(" " * 16)


# ----------------------------------------------------------------------------
def test_server_test_wraps_its_servers_and_active_script_lines(
    fake_imap, roundcube_script, monkeypatch, tmp_path
):
    """#455: the Servers line and the line on the active script fill to
    the terminal's width as the notes do, each continued under its own
    text. Red if either is printed as one line again."""
    monkeypatch.setenv("COLUMNS", "50")

    record = run_scenario(
        ["server", "test"],
        {},
        fake_imap,
        roundcube_script,
        monkeypatch,
        tmp_path,
    )
    stdout = record.split("--- stdout\n", 1)[1].split("--- stderr", 1)[0]
    lines = stdout.splitlines()
    servers = next(i for i, line in enumerate(lines) if line.startswith("Ser"))
    active = next(i for i, line in enumerate(lines) if "ACTIVE" in line)

    assert lines[servers + 1].startswith(" " * 11)
    assert not lines[servers + 1].startswith(" " * 12)
    assert lines[active].startswith("  (mailctl")
    assert lines[active + 1].startswith("   ")
    assert all(len(line) <= 50 for line in lines[servers : servers + 3]), (
        lines[servers : servers + 3]
    )
    assert all(len(line) <= 50 for line in lines[active : active + 2])
