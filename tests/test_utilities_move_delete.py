"""Moving one message and deleting several: ``utilities.move_delete``, over
the mxroute transport and the conftest IMAP double.

Planning reads and never writes, and refuses a UID the folder does not
hold, a destination that does not exist, and a UID pinned to a numbering
the folder no longer has, before anything is moved or deleted. Executing
checks the folder's UIDVALIDITY again, then sends the one write.
"""

from dataclasses import replace

import pytest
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
def test_a_long_list_is_read_a_page_at_a_time(sessions, mailbox):
    """Red if every UID goes in one FETCH, past what a server's command
    line may hold."""
    count = LIST_PAGE + 1
    mailbox.messages = {uid: note(uid) for uid in range(1, count + 1)}

    plan = delete(sessions, range(1, count + 1))

    assert plan.mail.count == count
    assert mailbox.names().count("fetch") == 2


# ############################################################################
# Refusals common to both
# ############################################################################


PLANS = {
    "move": lambda sessions, uid, **pin: move_delete.plan_move(
        sessions, "INBOX", uid, "INBOX.Lists", **pin
    ),
    "delete": lambda sessions, uid, **pin: delete(sessions, [uid], **pin),
    "discard": lambda sessions, uid, **pin: delete(
        sessions, [uid], discard=True, **pin
    ),
}
EXECUTES = {
    "move": move_delete.execute_message,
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
