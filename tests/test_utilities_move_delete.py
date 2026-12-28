"""Moving and deleting messages by UID: ``utilities.move_delete``, over
the mxroute transport and the conftest IMAP double.

Planning reads and never writes, and refuses a UID the folder does not
hold, a destination that does not exist, and a UID pinned to a numbering
the folder no longer has, before anything is moved or deleted. Executing
checks the folder's UIDVALIDITY again, then sends the one write.
"""

from dataclasses import replace

import pytest
from imapclient.exceptions import IMAPClientError
from utilities_support import DEFAULT_UIDVALIDITY

from mailctl import MailctlError
from mailctl.config import Config
from mailctl.utilities import move_delete
from mailctl.utilities.messages import LIST_PAGE

WRITES = {
    "add_flags",
    "remove_flags",
    "move",
    "copy",
    "uid_expunge",
    "expunge",
}
STALE = DEFAULT_UIDVALIDITY - 1


# ----------------------------------------------------------------------------
def note(uid: int) -> bytes:
    return f"From: a@example.com\r\nSubject: note {uid}\r\n\r\n".encode()


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def bin_folder(fake_imap):
    """A folder marked as holding deleted mail. Autouse, since the session
    reads LIST as it opens, so ``sessions`` must come after it."""
    fake_imap.listing.append(((b"\\Trash",), b".", b"Bin"))


# ----------------------------------------------------------------------------
@pytest.fixture
def mailbox(fake_imap):
    """Three messages in every folder."""
    fake_imap.messages = {uid: note(uid) for uid in (1, 2, 3)}

    return fake_imap


# ----------------------------------------------------------------------------
def writes(fake_imap) -> set[str]:
    return WRITES & set(fake_imap.names())


# ----------------------------------------------------------------------------
def renumber(fake_imap, sessions, folder: str = "INBOX") -> None:
    """Give ``folder`` a new UIDVALIDITY and reconnect, as a server that
    rebuilt the folder after the plan was made would be met."""
    fake_imap.uidvalidity[folder] = DEFAULT_UIDVALIDITY + 1

    imap = sessions.transport.imap
    imap.close()
    imap.open()


# ############################################################################
# Moving
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_move_plan_reads_the_message_and_writes_nothing(sessions, mailbox):
    plan = move_delete.plan_move(sessions, "INBOX", 2, "Lists")

    assert (plan.source, plan.destination) == ("INBOX", "INBOX.Lists")
    assert plan.uids == [2]
    assert plan.moves and not plan.discard
    assert plan.messages[0].subject == "note 2"
    assert plan.uidvalidity == DEFAULT_UIDVALIDITY
    assert ("select_folder", "INBOX", False) not in mailbox.calls
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_executing_a_move_sends_one_move_of_the_one_uid(sessions, mailbox):
    plan = move_delete.plan_move(sessions, "INBOX", 2, "INBOX.Lists")
    result = move_delete.execute_message(sessions, plan)

    assert result.moved == 1
    assert ("move", (2,), "INBOX.Lists") in mailbox.calls
    assert writes(mailbox) == {"move"}


# ----------------------------------------------------------------------------
def test_a_destination_that_does_not_exist_is_refused_creating_nothing(
    sessions, mailbox
):
    """Red if a move to a misspelt folder is sent, or the folder made."""
    with pytest.raises(MailctlError) as caught:
        move_delete.plan_move(sessions, "INBOX", 2, "Archive")

    assert caught.value.code == "no_such_folder"
    assert caught.value.fields == {"operation": "folder list"}
    assert "create_folder" not in mailbox.names()
    assert "fetch" not in mailbox.names()


# ----------------------------------------------------------------------------
def test_a_missing_destination_names_its_case_variant(sessions, mailbox):
    with pytest.raises(MailctlError, match=r"'INBOX\.lists'") as caught:
        move_delete.plan_move(sessions, "INBOX", 2, "INBOX.lists")

    assert "'INBOX.Lists' exists" in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("destination", ["INBOX", "inbox"])
def test_moving_into_the_folder_it_is_in_is_refused(
    sessions, mailbox, destination
):
    with pytest.raises(MailctlError) as caught:
        move_delete.plan_move(sessions, "INBOX", 2, destination)

    assert caught.value.code == "move_same_folder"
    assert caught.value.fields == {"folder": "INBOX", "uid": 2}


# ----------------------------------------------------------------------------
@pytest.fixture(params=[b"\\Noselect", b"\\NonExistent"])
def parent_only(request, mailbox):
    """INBOX.Money is listed only as the parent of INBOX.Money.Shop, by
    either mark a server may give it."""
    mailbox.listing += [
        ((request.param, b"\\HasChildren"), b".", b"INBOX.Money"),
        ((), b".", b"INBOX.Money.Shop"),
    ]

    return mailbox


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("several", [False, True])
def test_a_destination_that_only_holds_folders_is_refused_sending_nothing(
    parent_only, sessions, several
):
    """#711: red if the move is planned, and so sent for the server to
    refuse, or if the refusal does not name the operation that helps."""
    with pytest.raises(MailctlError) as caught:
        if several:
            group(sessions, [1, 2], "Money")

        else:
            move_delete.plan_move(sessions, "INBOX", 2, "Money")

    assert caught.value.code == "folder_parent_only"
    assert caught.value.fields == {
        "folder": "INBOX.Money",
        "operation": "folder create",
        "arguments": ("INBOX.Money",),
    }
    assert "only as a parent of other folders" in str(caught.value)
    assert "nothing was moved" in str(caught.value)
    assert "fetch" not in parent_only.names()
    assert writes(parent_only) == set()


# ############################################################################
# Moving a group (#647)
# ############################################################################


# ----------------------------------------------------------------------------
def group(sessions, uids, destination: str = "INBOX.Lists", **options):
    return move_delete.plan_move_group(
        sessions, "INBOX", uids, destination, **options
    )


# ----------------------------------------------------------------------------
def test_a_group_plan_reads_each_message_once_and_writes_nothing(
    sessions, mailbox
):
    """Red if a UID given twice is counted twice, or the order is lost."""
    plan = group(sessions, [3, 1, 3], "Lists")

    assert (plan.mail.source, plan.mail.destination) == (
        "INBOX",
        "INBOX.Lists",
    )
    assert plan.mail.uids == [3, 1]
    assert plan.mail.count == 2
    assert plan.mail.moves and not plan.mail.discard
    assert plan.mail.uidvalidity == DEFAULT_UIDVALIDITY
    assert ("fetch", (3, 1)) in mailbox.calls
    assert ("select_folder", "INBOX", False) not in mailbox.calls
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_executing_a_group_sends_one_move_of_all_of_it(sessions, mailbox):
    result = move_delete.execute_move_group(sessions, group(sessions, [3, 1]))

    assert result.moved == 2
    assert ("move", (3, 1), "INBOX.Lists") in mailbox.calls
    assert mailbox.names().count("move") == 1
    assert writes(mailbox) == {"move"}


# ----------------------------------------------------------------------------
def test_a_group_of_one_sends_what_moving_one_message_does(sessions, mailbox):
    """Red if a group of one reaches the server any other way."""
    before = len(mailbox.calls)
    one = move_delete.plan_move(sessions, "INBOX", 2, "INBOX.Lists")
    move_delete.execute_message(sessions, one)
    middle = len(mailbox.calls)

    # The one-message move left INBOX selected; start the group alike.
    sessions.transport.uidvalidity("INBOX.Lists")
    start = len(mailbox.calls)
    plan = group(sessions, [2])
    move_delete.execute_move_group(sessions, plan)

    assert plan.mail == one
    assert mailbox.calls[start:] == mailbox.calls[before:middle]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("uids", "options", "code", "fields"),
    [
        pytest.param([], {}, "no_uids", {}, id="none"),
        pytest.param([1, 0], {}, "uid_below_one", {"uid": 0}, id="below-one"),
        pytest.param(
            [1, 98, 2, 99],
            {},
            "no_such_message",
            {"folder": "INBOX", "uids": [98, 99]},
            id="gone",
        ),
        pytest.param(
            [1, 2],
            {"destination": "Archive"},
            "no_such_folder",
            {"operation": "folder list"},
            id="no-folder",
        ),
        pytest.param(
            [1, 2],
            {"destination": "inbox"},
            "move_same_folder",
            {"folder": "INBOX", "uids": [1, 2]},
            id="same-folder",
        ),
        pytest.param(
            [1, 2],
            {"uidvalidity": STALE},
            "uidvalidity_changed",
            None,
            id="stale",
        ),
    ],
)
def test_a_group_is_refused_whole(
    sessions, mailbox, uids, options, code, fields
):
    """Red if the messages that could move are moved."""
    with pytest.raises(MailctlError) as caught:
        group(sessions, uids, **options)

    assert caught.value.code == code
    assert fields is None or caught.value.fields == fields
    assert "create_folder" not in mailbox.names()
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_a_group_over_the_ceiling_is_refused_reading_none(sessions, mailbox):
    """Red if some are moved, or a repeated UID counts toward it."""
    assert group(sessions, [1, 2, 1], max_messages=2).mail.count == 2

    before = mailbox.names().count("fetch")

    with pytest.raises(MailctlError) as caught:
        group(sessions, [1, 2, 3], max_messages=2)

    assert caught.value.code == "max_messages"
    assert (caught.value.fields["count"], caught.value.fields["limit"]) == (
        3,
        2,
    )
    assert mailbox.names().count("fetch") == before
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_one_message_is_held_to_a_ceiling_of_none(sessions, mailbox):
    with pytest.raises(MailctlError) as caught:
        move_delete.plan_move(
            sessions, "INBOX", 2, "INBOX.Lists", max_messages=0
        )

    assert caught.value.code == "max_messages"
    assert "fetch" not in mailbox.names()


# ----------------------------------------------------------------------------
def test_executing_a_group_checks_the_ceiling_again(sessions, mailbox):
    """Red if execute trusts the plan rather than counting it."""
    plan = replace(group(sessions, [1, 2]), max_messages=1)

    with pytest.raises(MailctlError) as caught:
        move_delete.execute_move_group(sessions, plan)

    assert caught.value.code == "max_messages"
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def fail_move_of(fake_imap, uid: int) -> None:
    """Refuse the one MOVE that takes ``uid``."""
    move = fake_imap.move

    def refusing(uids, destination):
        if uid in uids:
            raise IMAPClientError("over quota")

        move(uids, destination)

    fake_imap.move = refusing


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("at", "code", "done", "failed", "left"),
    [
        pytest.param(
            1, "move_failed", (1, 1), (1, 251), (251, 601), id="first-batch"
        ),
        pytest.param(
            251,
            "partial_execution",
            (1, 251),
            (251, 501),
            (501, 601),
            id="second-batch",
        ),
        pytest.param(
            600,
            "partial_execution",
            (1, 501),
            (501, 601),
            (601, 601),
            id="last-batch",
        ),
    ],
)
def test_a_group_that_stops_part_way_names_what_moved_and_what_did_not(
    sessions, mailbox, at, code, done, failed, left
):
    """Red if a message is in none of the three lists or in two, if a batch
    is sent after the one that failed, or if the message advises running
    the same UIDs again, which is refused once any of them has gone."""
    mailbox.messages = {uid: note(uid) for uid in range(1, 601)}
    plan = group(sessions, range(1, 601), max_messages=600)
    fail_move_of(mailbox, at)

    with pytest.raises(MailctlError) as caught:
        move_delete.execute_move_group(sessions, plan)

    assert caught.value.code == code
    assert caught.value.fields == {
        "done": list(range(*done)),
        "failed": list(range(*failed)),
        "left": list(range(*left)),
    }
    assert [
        uid for call in mailbox.calls if call[0] == "move" for uid in call[1]
    ] == list(range(*done))

    said = str(caught.value)

    assert "over quota" in said
    assert f"{len(range(*done))} of 600 message(s) were moved" in said
    assert "Re-running" not in said

    # Nothing is said of messages left where none were.
    count = len(range(*left))
    untouched = f"The remaining {count} were not touched."
    assert (untouched in said) is bool(count)
    assert ("not touched" in said) is bool(count)


# ----------------------------------------------------------------------------
def test_a_batch_whose_folder_was_remade_is_reported_as_never_sent(
    sessions, mailbox, monkeypatch
):
    """The folder is remade once the first batch has gone. Red if the
    second goes, or is reported as one that may have moved."""
    mailbox.messages = {uid: note(uid) for uid in range(1, 601)}
    plan = group(sessions, range(1, 601), max_messages=600)
    move = mailbox.move

    def then_remade(uids, destination):
        move(uids, destination)
        mailbox.uidvalidity[plan.mail.source] = 99

    monkeypatch.setattr(mailbox, "move", then_remade)

    with pytest.raises(MailctlError) as caught:
        move_delete.execute_move_group(sessions, plan)

    error = caught.value

    assert error.code == "partial_execution"
    assert error.fields["current"] == 99
    assert error.fields["done"] == list(range(1, 251))
    assert error.fields["failed"] == []
    assert error.fields["left"] == list(range(251, 601))
    assert "stays made -- stopped part-way: 250 of 600" in str(error)
    assert "The remaining 350 were not touched." in str(error)
    assert "may be in either" not in str(error)


# ############################################################################
# Deleting
# ############################################################################


# ----------------------------------------------------------------------------
def delete(sessions, uids, folder: str = "INBOX", config=None, **options):
    return move_delete.plan_delete(
        sessions, config or Config(), folder, uids, **options
    )


# ----------------------------------------------------------------------------
def test_a_delete_plan_moves_to_the_marked_trash_and_writes_nothing(
    sessions, mailbox
):
    """Red if a plain delete plans an expunge, or finds the folder by a
    name rather than by the server's mark."""
    plan = delete(sessions, [3, 1, 3], "Lists")

    assert (plan.mail.source, plan.mail.destination) == ("INBOX.Lists", "Bin")
    assert plan.mail.moves and not plan.mail.discard
    assert plan.mail.uids == [3, 1]
    assert not plan.in_trash
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_executing_a_delete_sends_one_move_and_no_expunge(sessions, mailbox):
    result = move_delete.execute_delete(sessions, delete(sessions, [1, 3]))

    assert (result.moved, result.deleted) == (2, 0)
    assert ("move", (1, 3), "Bin") in mailbox.calls
    assert writes(mailbox) == {"move"}


# ----------------------------------------------------------------------------
def test_executing_a_discard_expunges_only_those_uids(sessions, mailbox):
    """Red if the delete expunges the whole folder, taking with it mail
    another client marked deleted."""
    plan = delete(sessions, [1, 3], discard=True)
    result = move_delete.execute_delete(sessions, plan)

    assert (plan.mail.discard, plan.mail.destination) == (True, "")
    assert (result.moved, result.deleted) == (0, 2)
    assert ("add_flags", (1, 3), (b"\\Deleted",)) in mailbox.calls
    assert ("uid_expunge", (1, 3)) in mailbox.calls
    assert {"expunge", "move"}.isdisjoint(mailbox.names())


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "discard", "for_good"),
    [
        ("trash", None, False),
        ("trash", True, True),
        ("discard", None, True),
        ("discard", False, False),
    ],
)
@pytest.mark.usefixtures("mailbox")
def test_what_is_asked_for_outranks_delete_mode(
    sessions, mode, discard, for_good
):
    plan = delete(
        sessions, [1], config=Config(delete_mode=mode), discard=discard
    )

    assert plan.mail.discard is for_good


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("mailbox")
def test_a_plain_delete_in_the_trash_folder_is_for_good(sessions):
    """Red if the plan moves the mail to where it is, which does nothing,
    or does not say why it is for good."""
    plan = delete(sessions, [2], "Bin")

    assert plan.mail.discard and plan.in_trash


# ----------------------------------------------------------------------------
def test_moving_to_trash_what_is_in_it_is_refused(sessions, mailbox):
    """Red if asking outright for the trash folder deletes for good."""
    with pytest.raises(MailctlError) as caught:
        delete(sessions, [2], "Bin", discard=False)

    assert caught.value.code == "move_same_folder"
    assert caught.value.fields == {"folder": "Bin", "uids": [2]}
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
@pytest.fixture
def unmarked(mailbox):
    """No folder marked as holding deleted mail, one of that name there."""
    mailbox.listing[-1] = ((), b".", b"Trash")


# ----------------------------------------------------------------------------
@pytest.fixture
def unselectable(mailbox):
    """The marked folder only holds other folders."""
    mailbox.listing[-1] = ((b"\\Trash", b"\\Noselect"), b".", b"Bin")


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("unmarked")
def test_trash_folder_names_the_folder_where_the_server_marks_none(sessions):
    plan = delete(sessions, [2], config=Config(trash_folder="spam"))

    assert plan.mail.destination == "INBOX.spam"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("named", "said"),
    [
        ("", "trash_folder names none"),
        ("Gone", "trash_folder names 'INBOX.Gone'"),
        ("INBOX.Spam", "'INBOX.spam' exists"),
    ],
)
@pytest.mark.usefixtures("unmarked")
def test_no_trash_folder_refuses_the_delete_creating_nothing(
    sessions, fake_imap, named, said
):
    """Red if a folder is taken for its name, one is made, or the mail is
    expunged for want of one."""
    with pytest.raises(MailctlError) as caught:
        delete(sessions, [2], config=Config(trash_folder=named))

    assert caught.value.code == "no_trash_folder"
    assert caught.value.fields["setting"] == "trash_folder"
    assert said in str(caught.value)
    assert "create_folder" not in fake_imap.names()
    assert writes(fake_imap) == set()


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("unselectable")
def test_a_trash_folder_that_can_hold_no_mail_is_not_used(sessions):
    """Red if the refusal blames trash_folder, which is not read where the
    server marks a folder."""
    with pytest.raises(MailctlError) as caught:
        delete(sessions, [2])

    assert caught.value.code == "no_trash_folder"
    assert caught.value.fields["folder"] == "Bin"
    assert "trash_folder" not in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("unmarked")
def test_a_discard_needs_no_trash_folder(sessions):
    assert delete(sessions, [2], discard=True).mail.discard


# ----------------------------------------------------------------------------
def test_one_missing_uid_among_several_refuses_them_all(sessions, mailbox):
    """Red if the ones that are there are deleted, or the missing one is
    not named."""
    with pytest.raises(MailctlError, match="uids 98, 99 in") as caught:
        delete(sessions, [1, 98, 2, 99])

    assert caught.value.code == "no_such_message"
    assert caught.value.fields == {"folder": "INBOX", "uids": [98, 99]}
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_no_uid_at_all_is_refused(sessions, mailbox):
    with pytest.raises(MailctlError) as caught:
        delete(sessions, [])

    assert caught.value.code == "no_uids"
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_more_uids_than_the_ceiling_are_refused_reading_none(
    sessions, mailbox
):
    assert delete(sessions, [1, 2], max_messages=2).mail.count == 2

    before = mailbox.names().count("fetch")

    with pytest.raises(MailctlError) as caught:
        delete(sessions, [1, 2, 3], max_messages=2)

    assert caught.value.code == "max_messages"
    assert caught.value.fields["count"] == 3
    assert mailbox.names().count("fetch") == before


# ----------------------------------------------------------------------------
def test_executing_a_delete_checks_the_ceiling_again(sessions, mailbox):
    """Red if execute trusts the plan rather than counting it."""
    plan = replace(delete(sessions, [1, 2]), max_messages=1)

    with pytest.raises(MailctlError) as caught:
        move_delete.execute_delete(sessions, plan)

    assert caught.value.code == "max_messages"
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("discard", "call", "code", "did", "unsure"),
    [
        pytest.param(
            False,
            "move",
            "move_failed",
            "moved to 'Bin'",
            "in either folder, or in both",
            id="to-trash",
        ),
        pytest.param(
            True,
            "uid_expunge",
            "delete_failed",
            "deleted from 'INBOX'",
            "still there and marked deleted",
            id="for-good",
        ),
    ],
)
@pytest.mark.parametrize("batch", [1, 2, 3])
def test_a_delete_that_stops_part_way_does_not_advise_the_same_uids_again(
    sessions, mailbox, monkeypatch, discard, call, code, did, unsure, batch
):
    """Red if it says running the same command again is safe: the UIDs
    already gone would refuse it. The codes are the transport's own."""
    mailbox.messages = {uid: note(uid) for uid in range(1, 601)}
    plan = delete(sessions, range(1, 601), discard=discard, max_messages=600)
    write = getattr(mailbox, call)
    sent = []

    def refusing(*args):
        sent.append(args)

        if len(sent) == batch:
            raise IMAPClientError("over quota")

        write(*args)

    monkeypatch.setattr(mailbox, call, refusing)

    with pytest.raises(MailctlError) as caught:
        move_delete.execute_delete(sessions, plan)

    said = str(caught.value)
    done = 250 * (batch - 1)
    left = max(600 - 250 * batch, 0)

    assert caught.value.code == (code if batch == 1 else "partial_execution")
    assert caught.value.fields["done"] == list(range(1, done + 1))
    assert caught.value.fields["left"] == list(range(601 - left, 601))
    assert "over quota" in said
    assert f"{done} of 600 message(s) were {did}" in said
    assert unsure in said
    assert (f"remaining {left} were not touched" in said) is bool(left)
    assert ("not touched" in said) is bool(left)
    assert "Re-running" not in said


# ----------------------------------------------------------------------------
def test_a_long_list_is_read_a_page_at_a_time(sessions, mailbox):
    """Red if every UID goes in one FETCH, past what a server's command
    line may hold."""
    count = LIST_PAGE + 1
    mailbox.messages = {uid: note(uid) for uid in range(1, count + 1)}

    plan = delete(sessions, range(1, count + 1))

    assert plan.mail.count == count
    assert mailbox.names().count("fetch") == 2


# ############################################################################
# Refusals common to all
# ############################################################################


PLANS = {
    "move": lambda sessions, uid, **pin: move_delete.plan_move(
        sessions, "INBOX", uid, "INBOX.Lists", **pin
    ),
    "group": lambda sessions, uid, **pin: group(sessions, [uid], **pin),
    "delete": lambda sessions, uid, **pin: delete(sessions, [uid], **pin),
    "discard": lambda sessions, uid, **pin: delete(
        sessions, [uid], discard=True, **pin
    ),
}
EXECUTES = {
    "move": move_delete.execute_message,
    "group": move_delete.execute_move_group,
    "delete": move_delete.execute_delete,
    "discard": move_delete.execute_delete,
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", PLANS)
def test_a_uid_the_folder_does_not_hold_is_refused(sessions, mailbox, kind):
    with pytest.raises(MailctlError) as caught:
        PLANS[kind](sessions, 99)

    assert caught.value.code == "no_such_message"
    assert caught.value.fields == {"folder": "INBOX", "uids": [99]}
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", PLANS)
def test_a_uid_below_one_is_refused_before_connecting(sessions, mailbox, kind):
    with pytest.raises(MailctlError) as caught:
        PLANS[kind](sessions, 0)

    assert caught.value.code == "uid_below_one"
    assert {"select_folder", "fetch"}.isdisjoint(mailbox.names())


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", PLANS)
def test_a_stale_uidvalidity_is_refused_before_the_uid_is_read(
    sessions, mailbox, kind
):
    """Red if a UID from before a renumbering is read, or acted on."""
    with pytest.raises(MailctlError) as caught:
        PLANS[kind](sessions, 2, uidvalidity=STALE)

    assert caught.value.code == "uidvalidity_changed"
    assert "fetch" not in mailbox.names()
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", PLANS)
def test_a_current_uidvalidity_is_taken(sessions, mailbox, kind):
    plan = PLANS[kind](sessions, 2, uidvalidity=DEFAULT_UIDVALIDITY)
    mail = plan if kind == "move" else plan.mail

    assert mail.uidvalidity == DEFAULT_UIDVALIDITY


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", PLANS)
def test_a_folder_renumbered_after_the_plan_is_refused_at_execute(
    sessions, mailbox, kind
):
    """Red if execute moves or deletes by the plan's UID without checking
    the folder was not renumbered in between -- with no pin given."""
    plan = PLANS[kind](sessions, 2)
    renumber(mailbox, sessions)

    with pytest.raises(MailctlError) as caught:
        EXECUTES[kind](sessions, plan)

    assert caught.value.code == "uidvalidity_changed"
    assert writes(mailbox) == set()
