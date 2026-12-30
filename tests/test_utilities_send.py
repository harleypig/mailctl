"""``utilities.send``: a message planned offline, then sent once (#533),
its copy kept in the sent folder (#536), and the message it answers marked
as answered (#537)."""

import json
from dataclasses import replace

import pytest
from outgoing import From, Outgoing
from test_providers import BARE, FAKE, BareTransport, FakeTransport

from mailctl import MailctlError, cli, json_output
from mailctl.components.imap.client import ONLY_READ
from mailctl.config import Config
from mailctl.engine import Session
from mailctl.providers.base import MAIL, SEND, FolderListing
from mailctl.utilities import send
from mailctl.utilities.compose import Original

ME = "me@example.com"
ANN, BOB = "ann@example.com", "bob@example.com"
MESSAGE = Outgoing(From(ME), (ANN, BOB))


# ----------------------------------------------------------------------------
@pytest.fixture
def session():
    live = Session(FAKE, FakeTransport())

    yield live

    live.close()


# ----------------------------------------------------------------------------
def test_a_plan_sends_nothing_and_an_execute_sends_it_once(session):
    plan = send.plan_send(session, MESSAGE)

    assert session.connection.sent == []
    assert session.opened == ()

    result = send.execute_send(session, plan)

    assert session.connection.sent == [(ME, (ANN, BOB), MESSAGE.as_bytes())]
    assert session.opened == (SEND,)
    assert result == send.SendResult((ANN, BOB), "taken")


# ----------------------------------------------------------------------------
def test_a_failed_send_is_not_tried_again(session, monkeypatch):
    """Not by the utility, nor by the session, even for a connection it
    knows was lost: the message may have gone. Red with ``send_message``
    classified a read, which the session sends again."""
    tried = []

    def lost(_self, *message):
        tried.append(message)

        raise MailctlError("lost", code="send_unconfirmed")

    monkeypatch.setattr(FakeTransport, "send_message", lost)
    monkeypatch.setattr(FakeTransport, "dropped", lambda *_: True)
    plan = send.plan_send(session, MESSAGE)

    with pytest.raises(MailctlError):
        send.execute_send(session, plan)

    assert len(tried) == 1


# ----------------------------------------------------------------------------
def test_the_caller_is_told_once_the_server_has_the_message(
    session, folders, monkeypatch
):
    """Before the copy, so an interrupt there is known to follow a send."""
    folders(SENT, roles={SENT: "sent"})
    steps = []
    monkeypatch.setattr(
        FakeTransport, "append_message", lambda *_: steps.append("copy")
    )
    plan = send.plan_send(session, MESSAGE, send.CopyPlan(SENT, ""))

    send.execute_send(
        session,
        plan,
        lambda: steps.append(f"{len(session.connection.sent)} sent"),
    )

    assert steps == ["1 sent", "copy"]


# ----------------------------------------------------------------------------
def test_a_refused_message_is_not_reported_as_taken(session, monkeypatch):
    def refused(*_):
        raise MailctlError("no", code="send_refused")

    monkeypatch.setattr(FakeTransport, "send_message", refused)
    told = []

    with pytest.raises(MailctlError):
        send.execute_send(
            session, send.plan_send(session, MESSAGE), lambda: told.append(1)
        )

    assert told == []


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_refuses_the_plan():
    session = Session(BARE, BareTransport())

    with pytest.raises(MailctlError, match="send a message") as refused:
        send.plan_send(session, MESSAGE)

    assert refused.value.code == "unsupported"


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_refuses_a_plan_made_elsewhere(session):
    """Refused before the transport is asked, which would refuse too."""
    plan = send.plan_send(session, MESSAGE)

    with pytest.raises(MailctlError, match="does not declare") as refused:
        send.execute_send(Session(BARE, BareTransport()), plan)

    assert refused.value.code == "unsupported"


# ----------------------------------------------------------------------------
def test_a_message_to_nobody_is_refused(session):
    """And says who was left out, which is usually why."""
    message = Outgoing(From(ME), (), unreadable=("ann at example",))

    with pytest.raises(MailctlError) as refused:
        send.plan_send(session, message)

    assert refused.value.code == "no_recipients"
    assert refused.value.fields["unreadable"] == ("ann at example",)


# ----------------------------------------------------------------------------
def test_a_plan_names_who_was_left_out(session):
    message = Outgoing(From(ME), (ANN,), unreadable=("bob at example",))

    plan = send.plan_send(session, message)

    assert plan.unreadable == ("bob at example",)
    assert plan.recipients == (ANN,)


# ############################################################################
# The copy in the sent folder
# ############################################################################

SENT = "INBOX.Sent"
OTHER = "INBOX.Outbox"
PARENT = "INBOX.Parent"


# ----------------------------------------------------------------------------
@pytest.fixture
def folders(session, monkeypatch):
    """Give the account these folders, some marked with a role; the fake
    host documents ``Sent Items`` as a sent folder."""

    def give(*names, roles=None, unselectable=()):
        listing = FolderListing(
            ".",
            ["INBOX", *names],
            [],
            roles=roles or {},
            unselectable=list(unselectable),
        )
        monkeypatch.setattr(
            session.connection, "list_folders", lambda: listing
        )
        session.provider = replace(FAKE, folder_aliases={"Sent Items": "sent"})

    return give


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("names", "roles", "setting", "expected"),
    [
        pytest.param(
            (OTHER, SENT),
            {SENT: "sent"},
            OTHER,
            send.CopyPlan(SENT, ""),
            id="marked-before-the-setting",
        ),
        pytest.param(
            (PARENT, SENT),
            {PARENT: "sent", SENT: "sent"},
            "",
            send.CopyPlan(SENT, ""),
            id="of-two-marked-the-one-that-holds-mail",
        ),
        pytest.param(
            (OTHER, "INBOX.Sent Items"),
            {},
            OTHER,
            send.CopyPlan(OTHER, ""),
            id="the-setting-before-an-alias",
        ),
        pytest.param(
            (OTHER,),
            {OTHER: "archive"},
            OTHER,
            send.CopyPlan(OTHER, ""),
            id="the-setting-though-it-has-another-role",
        ),
        pytest.param(
            ("INBOX.Sent Items",),
            {},
            "",
            send.CopyPlan("INBOX.Sent Items", ""),
            id="an-alias",
        ),
        pytest.param(
            (SENT,),
            {},
            "",
            send.CopyPlan("", "no_sent_folder"),
            id="a-name-alone-is-not-guessed-from",
        ),
        pytest.param(
            ("INBOX.Sent Items",),
            {},
            "INBOX.Gone",
            send.CopyPlan("INBOX.Gone", "sent_folder_missing"),
            id="a-missing-setting-falls-back-to-nothing",
        ),
        pytest.param(
            (PARENT,),
            {},
            PARENT,
            send.CopyPlan(PARENT, "sent_folder_parent_only"),
            id="a-setting-that-holds-no-mail",
        ),
        pytest.param(
            (PARENT, OTHER),
            {PARENT: "sent"},
            OTHER,
            send.CopyPlan(PARENT, "sent_folder_parent_only"),
            id="a-mark-that-holds-no-mail",
        ),
    ],
)
def test_the_copy_goes_to_the_sent_folder(
    session, folders, names, roles, setting, expected
):
    folders(*names, roles=roles, unselectable=(PARENT,))

    assert send.plan_copy(session, Config(sent_folder=setting)) == expected
    assert session.opened == (MAIL,)
    assert session.connection.folders == ["INBOX", "INBOX.Lists"]


# ----------------------------------------------------------------------------
def test_a_session_without_mail_plans_no_copy():
    session = Session(FAKE, FakeTransport(), mail=False)

    plan = send.plan_copy(session, Config(sent_folder=SENT))

    assert plan == send.CopyPlan("", "no_mail_connection")
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_the_copy_is_the_senders_own_marked_read_and_made_once(session):
    """Red if the copy is the bytes sent, which lack Bcc, or the bytes sent
    are the copy."""
    copy = send.CopyPlan(SENT, "")

    result = send.execute_send(session, send.plan_send(session, MESSAGE, copy))

    assert result.copy == send.CopyResult(True, SENT, "")
    assert session.connection.appended == [
        (SENT, MESSAGE.copy_bytes(), ("\\Seen",))
    ]
    assert session.connection.sent == [(ME, (ANN, BOB), MESSAGE.as_bytes())]
    assert session.opened == (SEND, MAIL)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "copy",
    [
        None,
        send.CopyPlan("", "no_sent_folder"),
        send.CopyPlan("INBOX.Gone", "sent_folder_missing"),
    ],
    ids=["not-planned", "no-folder", "missing"],
)
def test_with_no_folder_the_message_goes_and_the_result_says_no_copy(
    session, copy
):
    """Red if a copy is tried anyway, or the reason is dropped."""
    result = send.execute_send(session, send.plan_send(session, MESSAGE, copy))

    assert len(session.connection.sent) == 1
    assert session.connection.appended == []
    assert result.copy == send.CopyResult(
        False,
        copy.folder if copy else "",
        copy.reason if copy else "not_planned",
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "kept", "reason"),
    [
        ("append_failed", False, "append_failed"),
        ("append_unconfirmed", None, "append_unconfirmed"),
        ("connection_failed", False, "copy_not_kept"),
        ("auth_failed", False, "copy_not_kept"),
    ],
)
@pytest.mark.parametrize("dropped", [False, True])
def test_a_failed_copy_is_reported_and_nothing_is_sent_again(
    session, monkeypatch, code, kept, reason, dropped
):
    """Red if the error is raised, which reads as a send that failed; if the
    message goes twice; or if the append goes twice, as it would if it were
    classified as a read."""
    error = MailctlError("no room", code=code)
    tried = []

    def refuse(_self, *copy):
        tried.append(copy)

        raise error

    monkeypatch.setattr(FakeTransport, "append_message", refuse)
    monkeypatch.setattr(FakeTransport, "dropped", lambda *_: dropped)
    plan = send.plan_send(session, MESSAGE, send.CopyPlan(SENT, ""))

    result = send.execute_send(session, plan)

    assert len(session.connection.sent) == 1
    assert len(tried) == 1
    assert (result.recipients, result.answer) == ((ANN, BOB), "taken")
    assert (result.copy.kept, result.copy.folder) == (kept, SENT)
    assert result.copy.reason == reason
    assert result.copy.error is not None
    assert result.copy.error.code == reason
    assert result.copy.error.fields == {"met": code}
    assert result.copy.error.__cause__ is error


# ----------------------------------------------------------------------------
def failed_copy(session, monkeypatch, error) -> send.CopyResult:
    """What a send says of its copy where the append raises ``error``."""

    def fail(*_):
        raise error

    monkeypatch.setattr(FakeTransport, "append_message", fail)
    plan = send.plan_send(session, MESSAGE, send.CopyPlan(SENT, ""))

    return send.execute_send(session, plan).copy


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "cause", "expected"),
    [
        (
            "append_failed",
            OSError("over quota"),
            "the message was sent, but no copy was kept in 'INBOX.Sent' -- "
            "the mail server or the connection reported: over quota",
        ),
        (
            "connection_failed",
            OSError("refused"),
            "the message was sent, but no copy was kept in 'INBOX.Sent' -- "
            "mailctl could not connect to the mail server.",
        ),
        (
            "append_unconfirmed",
            OSError("EOF"),
            "the message was sent, but the connection was lost before the "
            "server said whether it kept a copy in 'INBOX.Sent', so the copy "
            "may be there -- the mail server or the connection reported: EOF",
        ),
    ],
)
def test_a_failed_copy_says_first_that_the_message_was_sent(
    session, monkeypatch, code, cause, expected
):
    """Only what the server answered is quoted: the cause of a login error
    may hold what the transport took care to leave out."""
    error = MailctlError(
        "the transport's words", code=code, fields={"half": "mail"}
    )
    error.__cause__ = cause

    told = failed_copy(session, monkeypatch, error).error

    assert str(told) == expected
    assert str(told).startswith("the message was sent")


# ----------------------------------------------------------------------------
def test_an_unexpected_error_in_the_copy_still_says_the_message_was_sent(
    session, monkeypatch
):
    """Red if only a ``MailctlError`` is caught. Its text is not shown,
    since nobody has vetted it."""
    error = BrokenPipeError("something private")
    tried = []

    def fail(*copy):
        tried.append(copy)

        raise error

    monkeypatch.setattr(FakeTransport, "append_message", fail)
    plan = send.plan_send(session, MESSAGE, send.CopyPlan(SENT, ""))

    result = send.execute_send(session, plan)

    assert (len(session.connection.sent), len(tried)) == (1, 1)
    assert (result.copy.kept, result.copy.reason) == (None, "copy_unexpected")
    assert result.copy.error is not None
    assert result.copy.error.code == "copy_unexpected"
    assert result.copy.error.__cause__ is error

    text = str(result.copy.error)

    assert text.startswith("the message was sent")
    assert "BrokenPipeError" in text
    assert "private" not in text


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, SystemExit])
def test_an_interrupt_during_the_copy_gets_through(
    session, monkeypatch, interrupt
):
    with pytest.raises(interrupt):
        failed_copy(session, monkeypatch, interrupt())

    assert len(session.connection.sent) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["send_refused", "send_unconfirmed"])
def test_a_message_not_known_to_be_sent_leaves_no_copy(
    session, monkeypatch, code
):
    """A copy in the sent folder would say it went."""

    def fail(*_):
        raise MailctlError("no", code=code)

    monkeypatch.setattr(FakeTransport, "send_message", fail)
    plan = send.plan_send(session, MESSAGE, send.CopyPlan(SENT, ""))

    with pytest.raises(MailctlError) as failed:
        send.execute_send(session, plan)

    assert failed.value.code == code
    assert session.connection.appended == []


# ############################################################################
# Marking the message a reply answers
# ############################################################################

# Message 7 of the fake mailbox, whose folders are valid under 42.
ORIGINAL = Original("INBOX", 7, 42)
REPLY = replace(MESSAGE, answers=ORIGINAL)
FLAGS_FAILED = "flags_failed"

# What stands before words that are the server's, or the connection's.
REPORTED = "the mail server or the connection reported: "


# ----------------------------------------------------------------------------
@pytest.fixture
def stores(monkeypatch):
    """Every request to add flags, and what the server does with it: raise
    ``stores.error``, or drop the flag where ``stores.drop`` is set."""

    class Stores(list):
        error: BaseException | None = None
        drop = False

    seen = Stores()
    real = FakeTransport.add_flags

    def add_flags(self, folder, uids, flags, uidvalidity=None):
        seen.append((folder, uids, flags, uidvalidity))

        if seen.error is not None:
            raise seen.error

        if not seen.drop:
            real(self, folder, uids, flags)

    monkeypatch.setattr(FakeTransport, "add_flags", add_flags)

    return seen


# ----------------------------------------------------------------------------
def failure(code=FLAGS_FAILED, cause="NO [NOPERM] not here") -> MailctlError:
    """An error as the transport raises one."""
    error = MailctlError("the transport's words", code=code)
    error.__cause__ = OSError(cause)

    return error


# ----------------------------------------------------------------------------
def answer(session, copy=None) -> send.AnsweredResult:
    """Send the reply, and return what became of the mark. Whatever that
    is, the message goes once, and an error opens by saying it went."""
    result = send.execute_send(session, send.plan_send(session, REPLY, copy))

    assert len(session.connection.sent) == 1
    assert (result.recipients, result.answer) == ((ANN, BOB), "taken")

    if result.answered.error is not None:
        assert str(result.answered.error).startswith(
            "the message was sent, but "
        )
        assert result.answered.error.code == result.answered.reason

    return result.answered


# ----------------------------------------------------------------------------
def test_a_reply_marks_the_message_it_answers(session, stores):
    plan = send.plan_send(session, REPLY)

    assert plan.answered == send.AnsweredPlan(ORIGINAL, "")
    assert session.opened == ()
    assert stores == []

    assert answer(session) == send.AnsweredResult(True, "")
    assert stores == [("INBOX", [7], ["\\Answered"], 42)]


# ----------------------------------------------------------------------------
def test_a_message_that_is_no_reply_marks_nothing(session, stores):
    plan = send.plan_send(session, MESSAGE)
    result = send.execute_send(session, plan)

    assert plan.answered == send.AnsweredPlan(None, "not_a_reply")
    assert result.answered == send.AnsweredResult(False, "not_a_reply")
    assert stores == []
    assert session.opened == (SEND,)


# ----------------------------------------------------------------------------
def test_a_session_without_mail_sends_the_reply_and_marks_nothing(stores):
    session = Session(FAKE, FakeTransport(), mail=False)

    plan = send.plan_send(session, REPLY)

    assert plan.answered == send.AnsweredPlan(ORIGINAL, "no_mail_connection")
    assert answer(session) == send.AnsweredResult(False, "no_mail_connection")
    assert stores == []


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_mark_is_not_asked_to(session, stores):
    session.provider = replace(
        FAKE, capabilities=replace(FAKE.capabilities, mark=False)
    )

    plan = send.plan_send(session, REPLY)

    assert plan.answered == send.AnsweredPlan(ORIGINAL, "mark_unsupported")
    assert answer(session) == send.AnsweredResult(False, "mark_unsupported")
    assert stores == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("flag", ["\\Answered", "\\answered"])
def test_a_message_answered_before_is_not_marked_again(session, stores, flag):
    session.connection.flags[7] = (flag,)

    assert answer(session) == send.AnsweredResult(True, "")
    assert stores == []


# ----------------------------------------------------------------------------
def test_an_original_with_no_uidvalidity_is_still_marked(session, stores):
    """As ``mail mark`` marks one on a host that reports none."""
    plan = replace(
        send.plan_send(session, REPLY),
        answered=send.AnsweredPlan(Original("INBOX", 7), ""),
    )

    assert send.execute_send(session, plan).answered.marked is True
    assert stores == [("INBOX", [7], ["\\Answered"], None)]


# ----------------------------------------------------------------------------
def test_a_renumbered_folder_marks_nothing_and_says_so_after_the_send(
    session, stores
):
    """Red if the UIDVALIDITY is not checked, or is checked before the
    send, where it would stop the reply."""
    plan = send.plan_send(session, REPLY)
    session.connection.validity["INBOX"] = 43

    result = send.execute_send(session, plan)

    assert len(session.connection.sent) == 1
    assert stores == []
    assert result.answered.marked is False
    assert result.answered.reason == "answered_failed"
    assert result.answered.error is not None
    assert result.answered.error.fields == {"met": "uidvalidity_changed"}
    assert str(result.answered.error) == (
        "the message was sent, but the message it answers, in 'INBOX', was "
        "not marked as answered -- the server has renumbered the folder, so "
        "the message's UID may now name another message."
    )


# ----------------------------------------------------------------------------
def test_a_mark_refused_as_renumbered_is_known_not_to_be_there(
    session, stores
):
    """The folder is remade after the look, so the store itself is refused
    (#773). Red if that reads as a mark that may be there, or the error's
    own code comes out."""
    stores.error = failure("uidvalidity_changed")

    result = answer(session)

    assert (result.marked, result.reason) == (False, "answered_failed")
    assert result.error is not None
    assert result.error.fields == {"met": "uidvalidity_changed"}
    assert len(stores) == 1


# ----------------------------------------------------------------------------
def test_the_numbering_is_checked_on_a_fresh_look_at_the_folder(
    session, monkeypatch, stores
):
    """A connection that still has the folder open from before the user
    wrote the reply answers with the numbering from then. Red if the
    UIDVALIDITY is read before the flags."""
    order = []

    for name in ("message_flags", "uidvalidity"):
        real = getattr(FakeTransport, name)

        def noted(self, *args, _real=real, _name=name):
            order.append(_name)

            return _real(self, *args)

        monkeypatch.setattr(FakeTransport, name, noted)

    answer(session)

    assert order[:2] == ["message_flags", "uidvalidity"]


# ----------------------------------------------------------------------------
def test_an_original_gone_by_the_send_is_reported(session, stores):
    """Deleted, or moved elsewhere, by another client. A server accepts a
    flag for a UID it does not have, so asking it would report success."""
    del session.connection.messages[7]

    result = answer(session)

    assert (result.marked, result.reason) == (False, "answered_failed")
    assert result.error is not None
    assert result.error.fields == {"met": "no_such_message"}
    assert stores == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "text"),
    [
        (FLAGS_FAILED, "NO [NOPERM] not here"),
        ("folder_unopenable", "NO [NOPERM] not here"),
    ],
    ids=["store", "read-only-folder"],
)
def test_a_refused_mark_is_reported(session, stores, code, text):
    stores.error = failure(code)

    result = answer(session)

    assert (result.marked, result.reason) == (False, "answered_failed")
    assert str(result.error) == (
        f"the message was sent, but the message it answers, in 'INBOX', was "
        f"not marked as answered -- {REPORTED}{text}"
    )
    assert result.error is not None
    assert result.error.fields == {"met": code}
    assert result.error.__cause__ is stores.error
    assert len(stores) == 1


# ----------------------------------------------------------------------------
def test_a_mark_the_server_drops_without_a_word_is_reported(session, stores):
    """Red if the server's acceptance is taken as the mark being there."""
    stores.drop = True

    result = answer(session)

    assert (result.marked, result.reason) == (False, "answered_not_kept")
    assert len(stores) == 1


# ----------------------------------------------------------------------------
def test_a_connection_lost_during_the_mark_leaves_it_unknown(
    session, monkeypatch, stores
):
    """Red if it is reported as not marked, or if the mark or the message
    is sent again."""
    stores.error = failure(cause="socket error: EOF")
    monkeypatch.setattr(FakeTransport, "dropped", lambda *_: True)

    result = answer(session)

    assert (result.marked, result.reason) == (None, "answered_unconfirmed")
    assert str(result.error).endswith(f" -- {REPORTED}socket error: EOF")
    assert "could not tell whether" in str(result.error)
    assert len(stores) == 1
    assert MAIL not in session.opened


# ----------------------------------------------------------------------------
def test_a_connection_lost_opening_the_folder_means_not_marked(
    session, monkeypatch, stores
):
    """The mark had not been sent."""
    stores.error = failure("folder_select_failed")
    monkeypatch.setattr(FakeTransport, "dropped", lambda *_: True)

    result = answer(session)

    assert (result.marked, result.reason) == (False, "answered_failed")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("fetch_failed", f"{REPORTED}EOF"),
        ("auth_failed", "the mail server refused the login."),
    ],
)
def test_a_mark_that_cannot_be_checked_is_unknown(
    session, monkeypatch, stores, code, text
):
    """Accepted, and then the read that would confirm it fails. The cause
    of a login error is not shown: the transport left it out on purpose."""
    real = FakeTransport.message_flags

    def once(self, folder, uid):
        if stores:
            raise failure(code, "EOF")

        return real(self, folder, uid)

    monkeypatch.setattr(FakeTransport, "message_flags", once)

    result = answer(session)

    assert (result.marked, result.reason) == (None, "answered_unconfirmed")
    assert str(result.error).endswith(f"so the mark may be there -- {text}")


# ----------------------------------------------------------------------------
def test_an_unexpected_error_in_the_mark_is_reported_without_its_text(
    session, stores
):
    """Red if only a ``MailctlError`` is caught."""
    stores.error = BrokenPipeError("something private")

    result = answer(session)

    assert (result.marked, result.reason) == (None, "answered_unexpected")
    assert "BrokenPipeError" in str(result.error)
    assert "private" not in str(result.error)
    assert result.error is not None
    assert result.error.__cause__ is stores.error


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, SystemExit])
def test_an_interrupt_during_the_mark_gets_through(session, stores, interrupt):
    stores.error = interrupt()

    with pytest.raises(interrupt):
        answer(session)

    assert len(session.connection.sent) == 1


# ----------------------------------------------------------------------------
def test_the_copy_is_kept_before_the_mark(session, monkeypatch, stores):
    """So an interrupt during the mark cannot cost the user the copy."""
    stores.error = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        answer(session, send.CopyPlan(SENT, ""))

    assert len(session.connection.appended) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "error",
    [
        failure("append_failed"),
        failure("append_unconfirmed"),
        BrokenPipeError("unforeseen"),
    ],
    ids=["append_failed", "append_unconfirmed", "copy_unexpected"],
)
def test_a_failed_copy_does_not_stop_the_mark(
    session, monkeypatch, stores, error
):
    def refuse(*_):
        raise error

    monkeypatch.setattr(FakeTransport, "append_message", refuse)

    assert answer(session, send.CopyPlan(SENT, "")).marked is True


# ----------------------------------------------------------------------------
def test_a_failed_mark_leaves_the_copy_s_result_alone(session, stores):
    stores.error = failure()
    plan = send.plan_send(session, REPLY, send.CopyPlan(SENT, ""))

    result = send.execute_send(session, plan)

    assert result.copy == send.CopyResult(True, SENT, "")
    assert result.answered.marked is False


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "code", ["auth_failed", "connection_failed", "tls_failed"]
)
def test_a_login_the_copy_was_refused_is_not_sent_again(
    session, monkeypatch, stores, code
):
    """Red if the mark connects anyway: a password just refused would be
    sent a second time."""
    connects = []

    def refuse(_self, half):
        connects.append(half)

        if half == MAIL:
            raise failure(code, "private")

    monkeypatch.setattr(FakeTransport, "connect", refuse)

    result = answer(session, send.CopyPlan(SENT, ""))

    assert connects == [SEND, MAIL]
    assert (result.marked, result.reason) == (False, "answered_failed")
    assert result.error is not None
    assert result.error.fields == {"met": code}
    assert "the transport's words" not in str(result.error)
    assert "private" not in str(result.error)
    assert stores == []


# ----------------------------------------------------------------------------
def test_a_reply_not_known_to_be_sent_marks_nothing(
    session, monkeypatch, stores
):
    def fail(*_):
        raise MailctlError("no", code="send_unconfirmed")

    monkeypatch.setattr(FakeTransport, "send_message", fail)

    with pytest.raises(MailctlError):
        answer(session)

    assert stores == []


# ############################################################################
# No error met after the send reads as a send to try again
# ############################################################################

# Every field a front-end's advice, or a client's own retry, is built from.
ADVICE = {
    "advice": "check_settings",
    "reason": "cannot reach h:993 -- refused",
    "settings": ("imap_host", "imap_port"),
    "login_sent": False,
    "operation": "mail search",
    "given": 42,
    "current": 43,
}

# A server's own words may suggest it.
HINT = "Try again later"

AFTER_SEND = {
    "append_failed",
    "append_unconfirmed",
    "copy_not_kept",
    "copy_unexpected",
    "answered_failed",
    "answered_not_kept",
    "answered_unconfirmed",
    "answered_unexpected",
}


# ----------------------------------------------------------------------------
def assert_no_resend(told: MailctlError | None, met: str) -> None:
    """However ``told`` is shown, it opens with the news that the message
    went, and nothing mailctl says suggests doing anything again. Only words
    named as the server's or the connection's may, and they come last."""
    assert told is not None
    assert told.code in AFTER_SEND
    assert told.fields == {"met": met}

    document = json.loads(
        json.dumps(json_output.error(str(told), told.code, told.fields))
    )["error"]

    assert document["code"] == told.code
    assert document["fields"] == {"met": met}

    for text in (str(told), cli.error_text(told), document["message"]):
        assert text.startswith("the message was sent, but ")
        assert (REPORTED in text) is (HINT in text)

        text = text.partition(REPORTED)[0]

        assert "again" not in text
        assert "safe to" not in text
        assert "--imap" not in text
        assert "--uidvalidity" not in text
        assert "Run '" not in text


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("met", sorted(cli.ERROR_TEXT))
def test_no_error_met_after_the_send_suggests_another(
    session, monkeypatch, stores, met
):
    """Whichever of mailctl's errors is met, and at each step that can meet
    one. Red if an error's own text, code, or fields are passed on."""
    error = MailctlError(
        f"fetch failed{ONLY_READ}. Try again from a network you trust.",
        code=met,
        fields=ADVICE,
    )
    error.__cause__ = OSError(f"NO [UNAVAILABLE] {HINT}")
    copy = send.CopyPlan(SENT, "")
    real = FakeTransport.message_flags

    def fail(*_):
        raise error

    def fail_once_stored(self, folder, uid):
        return fail() if stores else real(self, folder, uid)

    def result():
        plan = send.plan_send(session, REPLY, copy)

        return send.execute_send(session, plan)

    with monkeypatch.context() as patch:
        patch.setattr(FakeTransport, "append_message", fail)
        assert_no_resend(result().copy.error, met)

    session.connection.flags.clear()
    stores.clear()

    with monkeypatch.context() as patch:
        patch.setattr(FakeTransport, "message_flags", fail)
        assert_no_resend(result().answered.error, met)

    with monkeypatch.context() as patch:
        patch.setattr(FakeTransport, "message_flags", fail_once_stored)
        assert_no_resend(result().answered.error, met)

    session.connection.flags.clear()
    stores.clear()
    stores.error = error
    assert_no_resend(result().answered.error, met)


# ----------------------------------------------------------------------------
def test_an_error_wrapped_in_another_of_mailctl_s_is_not_quoted(
    session, stores
):
    """Its text may hold advice as the outer one's may."""
    stores.error = failure()
    stores.error.__cause__ = MailctlError(f"no{ONLY_READ}", code="x")

    assert_no_resend(answer(session).error, FLAGS_FAILED)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("cause", [OSError(), OSError(" "), None])
def test_an_error_whose_cause_says_nothing_is_named_by_its_code(
    session, stores, cause
):
    """Red if the text ends where the reason should stand."""
    stores.error = failure()
    stores.error.__cause__ = cause

    assert str(answer(session).error).endswith(
        " -- mailctl met the error 'flags_failed'."
    )


# ----------------------------------------------------------------------------
def test_a_server_that_says_to_try_again_is_quoted_as_saying_it(
    session, monkeypatch
):
    """Red if its words stand as mailctl's own, or are dropped."""
    error = failure("append_failed", f"NO [UNAVAILABLE] {HINT}")
    told = failed_copy(session, monkeypatch, error).error

    assert str(told).endswith(f" -- {REPORTED}NO [UNAVAILABLE] {HINT}")
