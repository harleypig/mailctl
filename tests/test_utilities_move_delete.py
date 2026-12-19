"""Moving or deleting one message: ``utilities.move_delete``, over the
mxroute transport and the conftest IMAP double.

Planning reads and never writes, and refuses a UID the folder does not
hold, a destination that does not exist, and a UID pinned to a numbering
the folder no longer has, before anything is moved or deleted. Executing
checks the folder's UIDVALIDITY again, then sends the one write.
"""

import pytest
from utilities_support import DEFAULT_UIDVALIDITY

from mailctl import MailctlError
from mailctl.utilities import move_delete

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
def test_a_delete_plan_reads_the_message_and_writes_nothing(sessions, mailbox):
    plan = move_delete.plan_delete(sessions, "Lists", 3)

    assert (plan.source, plan.destination) == ("INBOX.Lists", "")
    assert plan.discard and not plan.moves
    assert plan.uids == [3]
    assert writes(mailbox) == set()


# ----------------------------------------------------------------------------
def test_executing_a_delete_expunges_only_that_uid(sessions, mailbox):
    """Red if the delete expunges the whole folder, taking with it mail
    another client marked deleted."""
    plan = move_delete.plan_delete(sessions, "INBOX", 3)
    result = move_delete.execute_message(sessions, plan)

    assert result.deleted == 1
    assert ("add_flags", (3,), (b"\\Deleted",)) in mailbox.calls
    assert ("uid_expunge", (3,)) in mailbox.calls
    assert "expunge" not in mailbox.names()


# ############################################################################
# Refusals common to both
# ############################################################################


PLANS = {
    "move": lambda sessions, uid, **pin: move_delete.plan_move(
        sessions, "INBOX", uid, "INBOX.Lists", **pin
    ),
    "delete": lambda sessions, uid, **pin: move_delete.plan_delete(
        sessions, "INBOX", uid, **pin
    ),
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

    assert plan.uidvalidity == DEFAULT_UIDVALIDITY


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
        move_delete.execute_message(sessions, plan)

    assert caught.value.code == "uidvalidity_changed"
    assert writes(mailbox) == set()
