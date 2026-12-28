"""A plan whose folder is deleted and made again before it is carried out, all
in one session, against a real Dovecot (#773 - a stale plan's wrong message).

``test_uidvalidity.py`` hands an old UIDVALIDITY to a new process, which has
no folder open. Here the plan and the write share a connection that still has
the old folder selected, so a check answered from that selection would pass.
The oracle is IMAPClient: every message of every folder, by Message-ID, with
its flags. Every test names, in its docstring, the break that turns it red.
"""

import argparse
import os
import sys
import uuid

import pytest
from api_support import Client
from imapclient import IMAPClient

from mailctl import MailctlError, engine, utilities
from mailctl.components.imap import client as imap_client
from mailctl.config import load_config
from mailctl.criteria import Criteria
from mailctl.providers.base import ActionSpec

pytestmark = pytest.mark.container

FOLDER = "INBOX.Remade"
ARCHIVE = "Archive"
TRASH = "Trash"
SENDER = "someone@example.org"

SEEN = "\\Seen"


# ----------------------------------------------------------------------------
def message(subject: str) -> bytes:
    return (
        f"From: Someone <{SENDER}>\r\n"
        f"To: user@example.test\r\n"
        f"Subject: {subject}\r\n"
        f"Date: Tue, 3 Feb 2026 04:05:06 +0000\r\n"
        f"Message-ID: <{uuid.uuid4().hex}@example.test>\r\n"
        f"\r\n"
        f"Body of {subject}.\r\n"
    ).encode()


# ----------------------------------------------------------------------------
def everything(account) -> dict[str, dict[bytes, set[bytes]]]:
    """Every folder's messages, by Message-ID, with the flags of each."""
    held = {}

    with account.imap() as client:
        for _flags, _delimiter, name in client.list_folders():
            client.select_folder(name, readonly=True)
            uids = client.search("ALL")
            items = ["BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)]", "FLAGS"]
            fetched = client.fetch(uids, items) if uids else {}

            held[name] = {
                item[b"BODY[HEADER.FIELDS (MESSAGE-ID)]"].strip(): set(
                    item[b"FLAGS"]
                )
                - {b"\\Recent"}
                for item in fetched.values()
            }

    return held


# ----------------------------------------------------------------------------
class Remade:
    """A folder holding one message, and what another client does to it."""

    # ------------------------------------------------------------------------
    def __init__(self, account):
        self.account = account
        self.folder = FOLDER
        self.flags: tuple[bytes, ...] = ()
        self.after: dict | None = None

        with account.imap() as client:
            for name in (FOLDER, ARCHIVE, TRASH):
                client.create_folder(name)

    # ------------------------------------------------------------------------
    def fill(self, flags: tuple[bytes, ...] = (), count: int = 1) -> None:
        """Put the messages the plan is made for in the folder."""
        self.flags = flags
        self.count = count
        self._append("before")

    # ------------------------------------------------------------------------
    def _append(self, subject: str) -> None:
        for expected in range(1, self.count + 1):
            uid = self.account.append(
                self.folder, message(subject), self.flags
            )

            assert uid == expected, "the folder did not number from 1"

    # ------------------------------------------------------------------------
    def remake(self, *_args) -> None:
        """Delete the folder, make it again, and put as many other messages
        in it, once. Dovecot's reuse of UID 1 is asserted, not assumed."""
        if self.after is not None:
            return

        with self.account.imap() as client:
            client.delete_folder(self.folder)
            client.create_folder(self.folder)

        self._append("after")
        self.after = everything(self.account)

    # ------------------------------------------------------------------------
    def untouched(self) -> bool:
        """Whether every folder is as it was once the folder was remade."""
        assert self.after is not None, "the folder was never remade"
        assert len(self.after[self.folder]) == self.count

        return everything(self.account) == self.after


# ----------------------------------------------------------------------------
@pytest.fixture
def remade(account) -> Remade:
    return Remade(account)


# ############################################################################
# The utilities, in one session
# ############################################################################


# ----------------------------------------------------------------------------
def planned_mark(session, _config, add=(), remove=(), uids=(1,)):
    plan = utilities.flags.plan_mark(session, FOLDER, list(uids), add, remove)

    return lambda: utilities.flags.execute_mark(session, plan)


# ----------------------------------------------------------------------------
def planned_unmark(session, config):
    return planned_mark(session, config, remove=(SEEN,))


# ----------------------------------------------------------------------------
def planned_move(session, _config):
    plan = utilities.move_delete.plan_move(session, FOLDER, 1, ARCHIVE)

    return lambda: utilities.move_delete.execute_message(session, plan)


# ----------------------------------------------------------------------------
def planned_delete(session, config, discard=False):
    plan = utilities.move_delete.plan_delete(
        session, config, FOLDER, [1], discard=discard
    )

    return lambda: utilities.move_delete.execute_delete(session, plan)


# ----------------------------------------------------------------------------
def planned_apply(session, _config, spec=None):
    criteria = Criteria()
    criteria.add("From", SENDER)
    spec = spec or ActionSpec(ARCHIVE)
    plan = utilities.mail.plan_mail(
        session, criteria, spec, FOLDER, spec.fileinto or ""
    )

    return lambda: utilities.mail.execute_mail(session, plan)


# Each operation, and the flags its message starts with.
OPERATIONS = {
    "mark": (lambda s, c: planned_mark(s, c, add=(SEEN,)), ()),
    "unmark": (planned_unmark, (b"\\Seen",)),
    "move": (planned_move, ()),
    "delete": (planned_delete, ()),
    "discard": (lambda s, c: planned_delete(s, c, discard=True), ()),
    "apply": (planned_apply, ()),
    "apply-copy": (
        lambda s, c: planned_apply(s, c, ActionSpec(ARCHIVE, keep=True)),
        (),
    ),
    "apply-discard": (
        lambda s, c: planned_apply(s, c, ActionSpec(discard=True)),
        (),
    ),
}

each_operation = pytest.mark.parametrize(
    ("planned", "flags"), OPERATIONS.values(), ids=OPERATIONS
)


# ----------------------------------------------------------------------------
@each_operation
def test_a_plan_is_refused_once_its_folder_is_remade(remade, planned, flags):
    """The issue's sequence. Red if the check at execute answers from the
    folder still open since the plan, and the write selects it afresh."""
    remade.fill(flags)
    config = load_config(argparse.Namespace())

    with engine.connect(config, rules=False) as session:
        execute = planned(session, config)
        remade.remake()

        with pytest.raises(MailctlError) as caught:
            execute()

    assert caught.value.code == "uidvalidity_changed"
    assert remade.untouched()


# ----------------------------------------------------------------------------
@each_operation
def test_a_folder_remade_after_the_check_is_still_refused(
    remade, planned, flags
):
    """The folder is remade when the check has passed and the write is next,
    so only the write's own SELECT can tell. Red if the write trusts the
    check before it."""
    remade.fill(flags)
    config = load_config(argparse.Namespace())

    def before_each_exchange(write: bool) -> None:
        if write:
            remade.remake()

    with engine.connect(
        config, rules=False, checkpoint=before_each_exchange
    ) as session:
        execute = planned(session, config)

        with pytest.raises(MailctlError) as caught:
            execute()

    assert caught.value.code == "uidvalidity_changed"
    assert caught.value.fields["given"] != caught.value.fields["current"]
    assert remade.untouched()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "planned"),
    [
        ("move", planned_apply),
        ("add_flags", lambda s, c: planned_mark(s, c, (SEEN,), uids=(1, 2))),
        ("copy", OPERATIONS["apply-copy"][0]),
    ],
    ids=["move", "mark", "copy"],
)
def test_a_folder_remade_between_two_batches_stops_the_second(
    remade, monkeypatch, name, planned
):
    """Red if the folder is opened once for every batch. Dovecot then
    applies the MOVE to the new folder's messages, and refuses the others
    itself, which is not mailctl's refusal."""
    remade.fill(count=2)
    config = load_config(argparse.Namespace())
    send = getattr(IMAPClient, name)

    def then_remake(self, *args):
        send(self, *args)
        remade.remake()

    monkeypatch.setattr(IMAPClient, name, then_remake)
    monkeypatch.setattr(
        imap_client, "chunked", lambda uids: [[uid] for uid in uids]
    )

    with engine.connect(config, rules=False) as session:
        execute = planned(session, config)

        with pytest.raises(MailctlError) as caught:
            execute()

    assert remade.untouched()
    assert caught.value.code == "partial_execution"
    assert caught.value.fields["given"] != caught.value.fields["current"]
    assert [caught.value.fields[n] for n in ("done", "failed", "left")] == [
        [1],
        [],
        [2],
    ]


# ############################################################################
# The CLI, waiting at its question
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "flags"),
    [
        (("filter", "apply", "--from", SENDER, "--discard"), ()),
        (("mail", "mark", "1", "--read"), ()),
        (("mail", "mark", "1", "--unread"), (b"\\Seen",)),
        (("mail", "move", "1", ARCHIVE), ()),
        (("mail", "delete", "1"), ()),
        (("mail", "delete", "1", "--discard"), ()),
        (("filter", "apply", "--from", SENDER, "--move-to", ARCHIVE), ()),
        (
            (
                *("filter", "apply", "--from", SENDER),
                *("--move-to", "Made", "--create-folder"),
            ),
            (),
        ),
    ],
    ids=[
        "apply-discard",
        "mark",
        "unmark",
        "move",
        "delete",
        "discard",
        "apply",
        "apply-create",
    ],
)
def test_the_cli_refuses_a_folder_remade_at_its_question(
    account, remade, monkeypatch, argv, flags
):
    """Red if answering yes acts on the message that now has the UID shown,
    or, for the last, if the folder to be created is made first."""
    remade.fill(flags)

    def answer(_prompt: str) -> str:
        remade.remake()

        return "y"

    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", answer)

    result = account.run(*argv, "--folder", FOLDER)

    assert result.code == 1, result.out
    assert "the server has renumbered it" in result.err
    assert remade.untouched()


# ----------------------------------------------------------------------------
def test_a_delete_in_the_trash_refuses_a_trash_remade_at_its_question(
    account, remade, monkeypatch
):
    """With no ``--discard``, a message already in the trash is deleted for
    good. Red if answering yes deletes the new one."""
    remade.folder = TRASH
    remade.fill()
    asked = []

    def answer(prompt: str) -> str:
        asked.append(prompt)
        remade.remake()

        return "y"

    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", answer)

    result = account.run("mail", "delete", "1", "--folder", TRASH)

    assert len(asked) == 1
    assert result.code == 1, result.out
    assert "the server has renumbered it" in result.err
    assert remade.untouched()


# ############################################################################
# The API, between a plan and its execute
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def api(account, tmp_path):
    """The API process on this account, asking for its password."""
    env = {**os.environ}
    del env["MAILCTL_PASSWORD_FILE"]

    client = Client([sys.executable, "-m", "mailctl.api"], env, tmp_path)
    client.answer = {"result": {"password": account._password()}}

    yield client

    if client.process.poll() is None:
        client.process.kill()
        client.process.wait()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("mail.mark", {"uids": [1], "read": True}),
        ("mail.move", {"uid": 1, "destination": ARCHIVE}),
        ("mail.delete", {"uids": [1]}),
        ("mail.delete", {"uids": [1], "discard": True}),
        (
            "filter.apply",
            {
                "filter": {
                    "version": 1,
                    "criteria": {
                        "match": "all",
                        "compare": "contains",
                        "terms": [{"header": "From", "value": SENDER}],
                    },
                },
                "actions": {"move_to": ARCHIVE},
            },
        ),
    ],
    ids=["mark", "move", "delete", "discard", "apply"],
)
def test_the_api_refuses_a_folder_remade_after_its_plan(
    remade, api, method, params
):
    """Red if the execute answers with a result: it acted on a message the
    client was never shown."""
    remade.fill()

    assert "result" in api.request("initialize")

    planned = api.request(f"{method}.plan", {**params, "folder": FOLDER})
    plan_id = planned["result"]["plan_id"]

    remade.remake()

    answer = api.request(f"{method}.execute", {"plan_id": plan_id})

    assert "error" in answer, answer
    assert answer["error"]["data"]["error"]["code"] == "uidvalidity_changed"
    assert remade.untouched()
