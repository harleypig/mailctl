"""Moving and deleting messages against a real Dovecot (#547, #548, #647).

The oracle is IMAPClient, logged in beside mailctl: which folder holds
each message, found by its Message-ID, never by the UID mailctl was given.
Every test names, in its docstring, the break that turns it red.
"""

import json
import os
import sys
import uuid

import pytest
from api_support import Client

pytestmark = pytest.mark.container

ARCHIVE = "Archive"
TRASH = "Trash"
RENUMBERED = "INBOX.Renumbered"


# ----------------------------------------------------------------------------
def message(subject: str) -> tuple[bytes, str]:
    """A minimal RFC 5322 message, and its Message-ID."""
    ident = f"<{uuid.uuid4().hex}@example.test>"

    return (
        f"From: Someone <someone@example.org>\r\n"
        f"To: user@example.test\r\n"
        f"Subject: {subject}\r\n"
        f"Date: Tue, 3 Feb 2026 04:05:06 +0000\r\n"
        f"Message-ID: {ident}\r\n"
        f"\r\n"
        f"Body of {subject}.\r\n"
    ).encode(), ident


# ----------------------------------------------------------------------------
def held(account, folder: str) -> set[str]:
    """The Message-IDs ``folder`` holds, as the server reports them."""
    with account.imap() as client:
        client.select_folder(folder, readonly=True)
        uids = client.search("ALL")
        fetched = (
            client.fetch(uids, ["BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)]"])
            if uids
            else {}
        )

    return {
        item[b"BODY[HEADER.FIELDS (MESSAGE-ID)]"]
        .decode()
        .split(":", 1)[1]
        .strip()
        for item in fetched.values()
    }


# ----------------------------------------------------------------------------
@pytest.fixture
def three(account):
    """Three messages in INBOX, an empty Archive, and an empty Trash, which
    the server marks; their Message-IDs, and their UIDs, in order."""
    with account.imap() as client:
        client.create_folder(ARCHIVE)
        client.create_folder(TRASH)

    ids, uids = [], []

    for subject in ("one", "two", "three"):
        raw, ident = message(subject)
        uids.append(account.append("INBOX", raw))
        ids.append(ident)

    return ids, uids


# ----------------------------------------------------------------------------
@pytest.fixture
def renumbered(account):
    """A folder whose UID 1 was one message and is now another, and the
    UIDVALIDITY from before. Dovecot's renumbering is asserted, not
    assumed, as in ``test_uidvalidity.py``."""
    with account.imap() as client:
        client.create_folder(RENUMBERED)
        client.create_folder(ARCHIVE)
        client.create_folder(TRASH)

    account.append(RENUMBERED, message("before")[0])

    with account.imap() as client:
        before = client.select_folder(RENUMBERED, readonly=True)[
            b"UIDVALIDITY"
        ]

    with account.imap() as client:
        client.delete_folder(RENUMBERED)
        client.create_folder(RENUMBERED)

    raw, ident = message("after")
    uid = account.append(RENUMBERED, raw)

    with account.imap() as client:
        after = client.select_folder(RENUMBERED, readonly=True)[b"UIDVALIDITY"]

    assert uid == 1, "the new folder did not reuse UID 1"
    assert before != after, "Dovecot kept the UIDVALIDITY across a remake"

    return int(before), ident


# ############################################################################
# Through the CLI
# ############################################################################


# ----------------------------------------------------------------------------
def test_move_puts_the_one_message_in_the_folder(account, three):
    """Red if the message stays where it was, is copied rather than moved,
    or another message goes with it."""
    ids, uids = three

    result = account.run("mail", "move", str(uids[1]), "Archive", "--yes")

    assert result.code == 0, result.err
    assert held(account, ARCHIVE) == {ids[1]}
    assert held(account, "INBOX") == {ids[0], ids[2]}


# ----------------------------------------------------------------------------
def test_move_puts_the_group_in_the_folder_and_leaves_the_rest(account, three):
    """Red if one of the two stays or is copied, or the third goes too."""
    ids, uids = three

    result = account.run(
        "mail", "move", str(uids[2]), str(uids[0]), "Archive", "--yes"
    )

    assert result.code == 0, result.err
    assert held(account, ARCHIVE) == {ids[0], ids[2]}
    assert held(account, "INBOX") == {ids[1]}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refused", ["ceiling", "missing"])
def test_a_group_move_refused_moves_none_of_it(account, three, refused):
    """Red if the messages that could move are moved."""
    ids, uids = three
    extra = {
        "ceiling": [str(uids[1]), "Archive", "--max-messages", "1"],
        "missing": [str(uids[2] + 50), "Archive"],
    }[refused]

    result = account.run("mail", "move", str(uids[0]), *extra, "--yes")

    assert result.code == 1
    assert held(account, "INBOX") == set(ids)
    assert held(account, ARCHIVE) == set()


# ----------------------------------------------------------------------------
def test_delete_leaves_the_messages_in_trash_and_gone_from_inbox(
    account, three
):
    """Red if a message is expunged, copied and left, or only flagged
    \\Deleted, or if the third goes with them."""
    ids, uids = three

    result = account.run("mail", "delete", str(uids[0]), str(uids[2]), "--yes")

    assert result.code == 0, result.err
    assert held(account, "INBOX") == {ids[1]}
    assert held(account, TRASH) == {ids[0], ids[2]}


# ----------------------------------------------------------------------------
def test_delete_discard_leaves_the_message_nowhere(account, three):
    """Red if the message is only flagged \\Deleted and left, if another
    goes with it, or if it is filed somewhere instead of deleted."""
    ids, uids = three

    result = account.run("mail", "delete", str(uids[0]), "--discard", "--yes")

    assert result.code == 0, result.err
    assert held(account, "INBOX") == {ids[1], ids[2]}
    assert held(account, ARCHIVE) == set()
    assert held(account, TRASH) == set()

    with account.imap() as client:
        client.select_folder("INBOX", readonly=True)

        assert client.search("DELETED") == []


# ----------------------------------------------------------------------------
def test_delete_from_trash_is_for_good(account, three):
    """Red if a message in Trash is moved onto itself, and so kept."""
    ids, uids = three

    assert account.run("mail", "delete", str(uids[0]), "--yes").code == 0

    with account.imap() as client:
        client.select_folder(TRASH, readonly=True)
        (uid,) = client.search("ALL")

    result = account.run(
        "mail", "delete", str(uid), "--folder", TRASH, "--yes"
    )

    assert result.code == 0, result.err
    assert held(account, TRASH) == set()
    assert held(account, "INBOX") == {ids[1], ids[2]}


# ----------------------------------------------------------------------------
@pytest.fixture
def parent(account):
    """``Money``, never created: only ``Money.Shop`` is, with one message
    in it. That Dovecot lists the parent, as one that cannot be opened, is
    asserted, not assumed. Returns the Message-ID of the message in
    ``Money.Shop``."""
    with account.imap() as client:
        client.create_folder("Money.Shop")
        marks = {
            name: flags for flags, _delimiter, name in client.list_folders()
        }

    raw, ident = message("under it")
    account.append("Money.Shop", raw)

    assert b"\\Noselect" in marks["Money"]

    return ident


# ----------------------------------------------------------------------------
def test_a_folder_that_only_holds_folders_is_refused_until_created(
    account, parent
):
    """#711. Red if the move reaches the server, if 'folder create' takes
    the parent as already there, if the folder under it loses its mail, if
    the move is still refused once the folder is made, or if 'folder list'
    does not mark the folder until then, and only until then."""
    raw, ident = message("one")
    uid = str(account.append("INBOX", raw))

    def parents() -> list[str]:
        listed = account.run("folder", "list", "--json")

        assert listed.code == 0

        return [
            item["name"]
            for item in json.loads(listed.out)["folders"]
            if item["parent_only"]
        ]

    assert parents() == ["Money"]

    refused = account.run("--verbose", "mail", "move", uid, "Money", "--yes")

    assert refused.code == 1
    assert "only as a parent of other folders" in refused.err
    assert "'mailctl folder create Money'" in refused.err
    assert "TRYCREATE" not in refused.err
    assert held(account, "INBOX") == {ident}

    created = account.run("folder", "create", "Money", "--yes")

    assert created.code == 0
    assert "Created folder 'Money' and subscribed to it" in created.out
    assert parents() == []

    with account.imap() as client:
        assert "Money" in {name for *_, name in client.list_sub_folders()}

    assert held(account, "Money") == set()

    moved = account.run("mail", "move", uid, "Money", "--yes")

    assert moved.code == 0
    assert held(account, "INBOX") == set()
    assert held(account, "Money") == {ident}
    assert held(account, "Money.Shop") == {parent}


# ----------------------------------------------------------------------------
def test_a_name_that_is_also_such_a_folder_finds_the_one_with_mail(
    account, parent
):
    """#591. Red if 'Money' is taken as the top-level parent, which mail
    cannot go to, where INBOX.Money exists."""
    with account.imap() as client:
        client.create_folder("INBOX.Money")

    raw, ident = message("one")
    uid = str(account.append("INBOX", raw))

    moved = account.run("mail", "move", uid, "Money", "--yes")

    assert moved.code == 0, moved.err
    assert held(account, "INBOX.Money") == {ident}
    assert held(account, "Money.Shop") == {parent}

    # What can act on the parent does, and says the other is there.
    for command in (
        ("folder", "rename", "Money", "Cash"),
        ("folder", "create", "Money"),
        [
            "filter",
            "apply",
            "--subject",
            "one",
            "--move-to",
            "Money",
            "--create-folder",
        ],
    ):
        planned = account.run(*command, "--dry-run")

        assert planned.code == 0, planned.err
        assert planned.err.count("'INBOX.Money' can hold mail") == 1


# ----------------------------------------------------------------------------
def test_apply_makes_such_a_folder_only_when_told_to(account, parent):
    """#711. Red if 'filter apply' sends the move for the server to refuse,
    or --create-folder leaves the parent as it is."""
    raw, ident = message("one")
    account.append("INBOX", raw)
    command = ("filter", "apply", "--subject", "one", "--move-to", "Money")

    refused = account.run(*command, "--yes")

    assert refused.code == 1
    assert "only as a parent of other folders" in refused.err
    assert held(account, "INBOX") == {ident}

    # --keep copies, so the plan looks for copies already in the folder,
    # which cannot be opened yet.
    moved = account.run(*command, "--keep", "--create-folder", "--yes")

    assert moved.code == 0
    assert held(account, "Money") == {ident}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mail", [True, False])
def test_a_filter_makes_such_a_folder(account, mail):
    """#711. Red if --create-folder leaves the folder unable to hold mail,
    so new mail filed there stays in INBOX. With ``--no-mail`` the making
    is left to the filter's own ``:create``."""
    with account.imap() as client:
        client.create_folder("INBOX.Money.Shop")

    added = account.run(
        "filter",
        "add",
        "--subject",
        "one",
        "--move-to",
        "INBOX.Money",
        "--create-folder",
        *([] if mail else ["--no-mail"]),
    )

    assert added.code == 0

    raw, ident = message("one")
    account.deliver(raw, "someone@example.org")

    assert held(account, "INBOX.Money") == {ident}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "command",
    [
        ("mail", "search", "--folder", "Money", "--subject", "one"),
        ("mail", "view", "1", "--folder", "Money"),
        ("mail", "mark", "1", "--read", "--folder", "Money"),
        ("mail", "move", "1", "INBOX", "--folder", "Money", "--yes"),
        ("mail", "delete", "1", "--discard", "--folder", "Money", "--yes"),
        ("mail", "senders", "--folder", "Money"),
        (
            "filter",
            "apply",
            "--subject",
            "x",
            "--folder",
            "Money",
            "--mark-read",
        ),
    ],
    ids=lambda command: " ".join(command[:2]),
)
def test_reading_such_a_folder_says_what_it_is(account, parent, command):
    """#711. Red if the server's "Mailbox doesn't exist" is passed on for a
    folder the folder list shows."""
    result = account.run(*command)

    assert result.code == 1
    assert "only as a parent of other folders" in result.err
    assert "doesn't exist" not in result.err


# ----------------------------------------------------------------------------
def test_delete_with_no_trash_folder_deletes_and_creates_nothing(account):
    """Red if a folder is made for it, or the message expunged instead."""
    raw, ident = message("kept")
    uid = account.append("INBOX", raw)

    result = account.run("mail", "delete", str(uid), "--yes")

    assert result.code == 1
    assert "trash_folder" in result.err
    assert held(account, "INBOX") == {ident}

    with account.imap() as client:
        assert not client.folder_exists(TRASH)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ("move", "1", "Archive"),
        ("move", "1", "2", "Archive"),
        ("delete", "1"),
        ("delete", "1", "--discard"),
    ],
    ids=["move", "move-group", "delete", "discard"],
)
def test_a_stale_uidvalidity_is_refused_and_nothing_moves(
    account, renumbered, argv
):
    """The issue's done-condition. UID 1 under the old UIDVALIDITY named
    the deleted message; now it names another. Red if that other message
    is moved or deleted."""
    before, ident = renumbered

    result = account.run(
        "mail",
        *argv,
        "--folder",
        RENUMBERED,
        "--uidvalidity",
        str(before),
        "--yes",
    )

    assert result.code == 1
    assert "renumbered" in result.err
    assert held(account, RENUMBERED) == {ident}
    assert held(account, ARCHIVE) == set()
    assert held(account, TRASH) == set()


# ----------------------------------------------------------------------------
def test_a_move_to_a_folder_that_is_not_there_creates_nothing(account, three):
    """Red if the folder is made, or the message moved anywhere."""
    ids, uids = three

    result = account.run("mail", "move", str(uids[0]), "Nowhere", "--yes")

    assert result.code == 1
    assert "no folder named" in result.err

    with account.imap() as client:
        names = {name for _flags, _delim, name in client.list_folders()}

    assert "Nowhere" not in names
    assert held(account, "INBOX") == set(ids)


# ############################################################################
# Through the API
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
def test_the_api_moves_one_message_then_deletes_another(account, three, api):
    """Red if a plan writes, or an execute moves or deletes anything but
    the message its plan showed."""
    ids, uids = three

    assert "result" in api.request("initialize")

    moving = api.request(
        "mail.move.plan", {"uid": uids[2], "destination": "Archive"}
    )["result"]

    assert moving["document"]["plan"]["message"]["subject"] == "three"
    assert held(account, ARCHIVE) == set()

    moved = api.request("mail.move.execute", {"plan_id": moving["plan_id"]})

    assert moved["result"]["result"]["moved"] == 1
    assert held(account, ARCHIVE) == {ids[2]}

    deleting = api.request("mail.delete.plan", {"uids": [uids[0]]})["result"]

    assert held(account, "INBOX") == {ids[0], ids[1]}

    deleted = api.request(
        "mail.delete.execute", {"plan_id": deleting["plan_id"]}
    )

    assert deleted["result"]["result"]["moved"] == 1
    assert held(account, TRASH) == {ids[0]}
    assert held(account, "INBOX") == {ids[1]}
    assert api.request("shutdown")["result"] is None
    assert api.close()[0] == 0


# ----------------------------------------------------------------------------
def test_the_api_moves_a_group_past_one_batch(account, three, api):
    """More than the 250 sent at once: red if the later batch is dropped,
    or the message left out of ``uids`` goes too."""
    ids, uids = three
    raw = {}

    for number in range(300):
        text, ident = message(f"bulk {number}")
        raw[account.append("INBOX", text)] = ident

    assert "result" in api.request("initialize")

    moving = [*raw, uids[0]]
    planned = api.request(
        "mail.move.plan", {"uids": moving, "destination": "Archive"}
    )["result"]

    assert planned["document"]["plan"]["count"] == 301
    assert held(account, ARCHIVE) == set()

    done = api.request("mail.move.execute", {"plan_id": planned["plan_id"]})

    assert done["result"]["result"]["moved"] == 301
    assert held(account, ARCHIVE) == {*raw.values(), ids[0]}
    assert held(account, "INBOX") == {ids[1], ids[2]}


# ----------------------------------------------------------------------------
def test_the_api_refuses_a_stale_uidvalidity_and_nothing_moves(
    account, renumbered, api
):
    before, ident = renumbered

    assert "result" in api.request("initialize")

    answer = api.request(
        "mail.move.plan",
        {
            "uid": 1,
            "folder": RENUMBERED,
            "destination": "Archive",
            "uidvalidity": before,
        },
    )

    assert answer["error"]["data"]["error"]["code"] == "uidvalidity_changed"
    assert held(account, RENUMBERED) == {ident}
    assert held(account, ARCHIVE) == set()
