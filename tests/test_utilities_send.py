"""``utilities.send``: a message planned offline, then sent once (#533),
and its copy kept in the sent folder (#536)."""

from dataclasses import replace

import pytest
from outgoing import From, Outgoing
from test_providers import BARE, FAKE, BareTransport, FakeTransport

from mailctl import MailctlError
from mailctl.config import Config
from mailctl.engine import Session
from mailctl.providers.base import MAIL, SEND, FolderListing
from mailctl.utilities import send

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
def test_the_copy_is_the_bytes_sent_marked_read_and_made_once(session):
    copy = send.CopyPlan(SENT, "")

    result = send.execute_send(session, send.plan_send(session, MESSAGE, copy))

    assert result.copy == send.CopyResult(True, SENT, "")
    assert session.connection.appended == [
        (SENT, MESSAGE.as_bytes(), ("\\Seen",))
    ]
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
    ("code", "kept"),
    [
        ("append_failed", False),
        ("append_unconfirmed", None),
        ("connection_failed", False),
        ("auth_failed", False),
    ],
)
@pytest.mark.parametrize("dropped", [False, True])
def test_a_failed_copy_is_reported_and_nothing_is_sent_again(
    session, monkeypatch, code, kept, dropped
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
    assert result.copy.reason == code
    assert result.copy.error is not None
    assert result.copy.error.code == code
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
            "over quota",
        ),
        (
            "connection_failed",
            OSError("refused"),
            "the message was sent, but no copy was kept in 'INBOX.Sent' -- "
            "the transport's words",
        ),
        (
            "append_unconfirmed",
            OSError("EOF"),
            "the message was sent, but the connection was lost before the "
            "server said whether it kept a copy in 'INBOX.Sent', so the copy "
            "may be there -- EOF",
        ),
    ],
)
def test_a_failed_copy_says_first_that_the_message_was_sent(
    session, monkeypatch, code, cause, expected
):
    """Only the append's own errors give way to their cause: a login's may
    hold what the transport took care to leave out."""
    error = MailctlError(
        "the transport's words", code=code, fields={"half": "mail"}
    )
    error.__cause__ = cause

    told = failed_copy(session, monkeypatch, error).error

    assert str(told) == expected
    assert str(told).startswith("the message was sent")
    assert told is not None and told.fields["half"] == "mail"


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
