"""``utilities.send``: a message planned offline, then sent once (#533)."""

import pytest
from outgoing import From, Outgoing
from test_providers import BARE, FAKE, BareTransport, FakeTransport

from mailctl import MailctlError
from mailctl.engine import Session
from mailctl.providers.base import SEND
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
