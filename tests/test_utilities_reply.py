"""``utilities.reply``: a reply planned from a message in a folder (#538).

The mail half is the fake provider's; the headers that say who a message
was sent to are read as MXroute writes them.
"""

import email.policy
from email import message_from_bytes

import pytest
from test_providers import BARE, BareTransport, FakeTransport

from mailctl import MailctlError
from mailctl.config import Config
from mailctl.engine import Session
from mailctl.providers.base import MAIL, FolderListing
from mailctl.providers.mxroute import MXROUTE
from mailctl.utilities import reply, send

ME = "me@example.com"
ALIAS = "sales@example.com"
OTHER = "help@example.com"
TEXT = "Yes.\n"

HEADERS = (
    "From: Ann <ann@shop.example>",
    f"To: {ALIAS}, {OTHER}, bob@shop.example",
    "Subject: A question",
)


# ----------------------------------------------------------------------------
@pytest.fixture
def session():
    """An account whose message 7 came in to the alias, 9 to the mailbox,
    and 8 says nothing of the address it was sent to."""
    transport = FakeTransport()
    transport.messages = {
        7: "\r\n".join([f"Envelope-to: {ALIAS}", *HEADERS, "", "Well?\r\n"]),
        8: "\r\n".join([*HEADERS, "", "Well?\r\n"]),
        9: "\r\n".join([f"Envelope-to: {ME}", *HEADERS, "", "Well?\r\n"]),
    }
    live = Session(MXROUTE, transport)

    yield live

    live.close()


# ----------------------------------------------------------------------------
def config(user: str = ME) -> Config:
    """The settings of an account that may also send as ``OTHER``."""
    return Config(user=user, send_as=(OTHER,))


# ----------------------------------------------------------------------------
def plan(session, uid=7, settings=None, text=TEXT, **options):
    return reply.plan_reply(
        session, settings or config(), "INBOX", uid, text, **options
    )


# ----------------------------------------------------------------------------
def test_a_plan_reads_the_original_and_sends_nothing(session):
    made = plan(session)

    assert (made.original.uid, made.send.recipients) == (
        7,
        ("ann@shop.example",),
    )
    assert made.send.source == made.message.as_bytes()
    assert made.message.body.startswith(TEXT)
    assert session.opened == (MAIL,)
    assert session.connection.sent == []


# ----------------------------------------------------------------------------
def test_every_known_address_is_a_choice_with_the_header_naming_it(session):
    """Sent-to first, then the mailbox's own, then the setting's."""
    choices = plan(session).choices

    assert [
        (choice.send_as.address.address, choice.header, choice.send_as.own)
        for choice in choices
    ] == [
        (ALIAS, "Envelope-to", False),
        (ME, "", True),
        (OTHER, "", False),
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("uid", "options", "address", "header"),
    [
        pytest.param(7, {}, ME, "", id="the-mailboxs-own-by-default"),
        pytest.param(
            7, {"as_recipient": True}, ALIAS, "Envelope-to", id="as-recipient"
        ),
        pytest.param(
            9,
            {"as_recipient": True},
            ME,
            "Envelope-to",
            id="as-recipient-the-mailboxs-own",
        ),
        pytest.param(
            7, {"sender": "x@example.org"}, "x@example.org", "", id="given"
        ),
        pytest.param(
            7,
            {"sender": "Sales@example.com"},
            "Sales@example.com",
            "Envelope-to",
            id="given-in-another-case",
        ),
    ],
)
def test_who_the_reply_is_from(session, uid, options, address, header):
    made = plan(session, uid, **options)

    assert made.send.sender == address
    assert made.sender.send_as.address.address == address
    assert made.sender.header == header


# ----------------------------------------------------------------------------
def test_a_reply_to_all_leaves_out_every_address_of_the_accounts(session):
    made = plan(session, to_all=True)

    assert made.send.recipients == ("ann@shop.example", "bob@shop.example")


# ----------------------------------------------------------------------------
def test_with_no_address_to_send_from_the_reply_is_refused(session):
    """The login is no address; the ``send_as`` setting is not picked from
    without being asked to."""
    with pytest.raises(MailctlError, match="user setting") as refused:
        plan(session, 8, config("mailbox"))

    assert refused.value.code == "no_sender"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("user", [ME, "mailbox"])
def test_as_recipient_never_falls_back_to_the_mailboxs_own(session, user):
    """Which the user asked not to write from."""
    with pytest.raises(MailctlError, match="no header") as refused:
        plan(session, 8, config(user), as_recipient=True)

    assert refused.value.code == "no_sender"


# ----------------------------------------------------------------------------
def test_a_second_delivery_header_does_not_bring_the_mailboxs_own_back(
    session,
):
    """A sender can add one. Which address it was sent to is then unsaid,
    or is one a header names; never the fallback."""
    source = session.connection.messages[7]
    session.connection.messages[7] = f"Envelope-to: x@example.net\r\n{source}"

    try:
        made = plan(session, as_recipient=True)

    except MailctlError as refused:
        assert refused.code == "no_sender"

    else:
        assert made.sender.header
        assert made.send.sender != ME


# ----------------------------------------------------------------------------
def test_the_text_shown_is_the_text_sent(session):
    made = plan(session, text="a\x1b[2Jb\x00\r\nc")
    sent = message_from_bytes(made.send.source, policy=email.policy.default)

    assert made.message.body.startswith("a[2Jb\nc\n")
    assert sent.get_content().splitlines() == made.message.body.splitlines()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reply_to", "expected"),
    [
        (None, False),
        ("", False),
        ("ann at shop", True),
        ("ann at shop, bob@shop.example", False),
    ],
)
def test_a_reply_to_that_cannot_be_read_is_told(session, reply_to, expected):
    if reply_to is not None:
        source = session.connection.messages[7]
        session.connection.messages[7] = f"Reply-To: {reply_to}\r\n{source}"

    assert plan(session).reply_to_unreadable is expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reply_to", "expected"),
    [
        ("Me@example.com", True),
        (f"{ME}, {OTHER}", True),
        # Only the original's Envelope-to says it is ours, and whoever sent
        # it may have written that.
        (ALIAS, False),
        (f"{ME}, bob@shop.example", False),
    ],
)
def test_a_reply_only_to_oneself_is_told(session, reply_to, expected):
    source = session.connection.messages[7]
    session.connection.messages[7] = f"Reply-To: {reply_to}\r\n{source}"

    assert plan(session).only_to_self is expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"text": " \n"}, "text_empty"),
        ({"text": "\x00\x1b"}, "text_empty"),
        ({"sender": "Sales <sales@example.com>"}, "address_invalid"),
        (
            {"sender": "sales@example.com\r\nBcc: x@example.org"},
            "address_invalid",
        ),
    ],
)
def test_what_cannot_be_sent_is_refused_before_anything_is_read(
    session, options, code
):
    with pytest.raises(MailctlError) as refused:
        plan(session, **options)

    assert refused.value.code == code
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_refuses_before_the_original_is_read():
    session = Session(BARE, BareTransport())

    with pytest.raises(MailctlError, match="send a message") as refused:
        plan(session)

    assert refused.value.code == "unsupported"
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_an_original_renumbered_since_it_was_listed_is_refused(session):
    with pytest.raises(MailctlError) as refused:
        plan(session, uidvalidity=41)

    assert refused.value.code == "uidvalidity_changed"


# ----------------------------------------------------------------------------
def test_a_copy_that_cannot_be_planned_stops_the_reply(session, monkeypatch):
    """Rather than sending it with the copy silently given up."""

    def lost(*_):
        raise MailctlError("lost", code="connection_lost")

    monkeypatch.setattr(reply, "plan_copy", lost)

    with pytest.raises(MailctlError) as refused:
        plan(session)

    assert refused.value.code == "connection_lost"
    assert session.connection.sent == []


# ----------------------------------------------------------------------------
def test_the_plan_carries_the_copy_and_the_original_to_mark(
    session, monkeypatch
):
    listing = FolderListing(
        ".", ["INBOX", "INBOX.Sent"], [], roles={"INBOX.Sent": "sent"}
    )
    monkeypatch.setattr(session.connection, "list_folders", lambda: listing)

    made = plan(session)

    assert made.send.copy == send.CopyPlan("INBOX.Sent", "")
    assert made.send.answered.original is not None
    assert made.send.answered.original.uid == 7
