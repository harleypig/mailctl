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
        ({"text": " \n", "quote": False}, "text_empty"),
        ({"to": ["ann at shop"]}, "recipient_unreadable"),
        ({"to": [""]}, "recipient_unreadable"),
        ({"bcc": [""]}, "recipient_unreadable"),
        ({"headers": ["Bcc=a@b.example"]}, "added_header_invalid"),
        (
            {"cc": ["ann@shop.example bob@shop.example"]},
            "recipient_unreadable",
        ),
        ({"to": []}, "no_recipients"),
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


# ----------------------------------------------------------------------------
def test_a_start_says_how_a_reply_begins_and_changes_nothing(session):
    start = reply.start_reply(session, config(), "INBOX", 7)
    made = plan(session, to_all=True)

    assert start.choices == made.choices
    assert start.parts.author == start.parts.to == made.message.to
    assert start.parts.others == made.message.cc
    assert start.parts.subject == made.message.subject
    assert made.message.body == f"{TEXT}\n{start.parts.quote}"
    assert session.opened == (MAIL,)
    assert session.connection.sent == []


# ----------------------------------------------------------------------------
def test_a_start_is_not_refused_for_want_of_a_sender_or_a_recipient(session):
    session.connection.messages[7] = "Subject: hi\r\n\r\nWell?\r\n"
    start = reply.start_reply(session, Config(user="mailbox"), "INBOX", 7)

    assert start.choices == ()
    assert start.parts.to == start.parts.author == ()


# ----------------------------------------------------------------------------
def test_a_start_is_refused_where_nothing_can_be_sent():
    session = Session(BARE, BareTransport())

    with pytest.raises(MailctlError) as refused:
        reply.start_reply(session, config(), "INBOX", 7)

    assert refused.value.code == "unsupported"
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_an_address_only_a_header_names_is_not_configured(session):
    """Red if a header can vouch for an address: its sender wrote it."""
    made = plan(session, as_recipient=True)

    assert {
        choice.send_as.address.address: choice.send_as.configured
        for choice in made.choices
    } == {ALIAS: False, ME: True, OTHER: True}
    assert made.sender.header
    assert not made.sender.send_as.configured


# ----------------------------------------------------------------------------
def test_whom_a_forged_header_leaves_out_of_cc_is_told(session):
    """The original says it was sent to Bob, so he passes for an address of
    the account's. Red if he is dropped in silence."""
    source = session.connection.messages[9]
    session.connection.messages[9] = source.replace(
        f"Envelope-to: {ME}", "Envelope-to: bob@shop.example"
    )
    start = reply.start_reply(session, config(), "INBOX", 9)
    made = plan(session, 9, to_all=True)

    def named(people) -> list[str]:
        return [person.address for person in people]

    assert named(start.left_out) == ["bob@shop.example"]
    assert named(made.left_out) == ["bob@shop.example"]
    assert "bob@shop.example" not in made.send.recipients
    # Nobody is missing from one that is not to all, or that names him.
    assert plan(session, 9).left_out == ()
    assert plan(session, 9, cc=["bob@shop.example"]).left_out == ()
    assert (
        plan(session, 9, to_all=True, to=["bob@shop.example"]).left_out == ()
    )


# ----------------------------------------------------------------------------
def test_changing_to_still_tells_whom_a_header_leaves_out(session):
    """The original asks for replies at Bob's address and says it was sent
    there. Red if taking him out of To drops him in silence."""
    source = session.connection.messages[9]
    session.connection.messages[9] = source.replace(
        f"Envelope-to: {ME}",
        "Envelope-to: bob@shop.example\r\nReply-To: bob@shop.example",
    )
    asked = plan(session, 9, to_all=True)
    made = plan(session, 9, to_all=True, to=["ann@shop.example"])

    assert asked.send.recipients == ("bob@shop.example", ALIAS)
    assert asked.left_out == ()
    assert made.send.recipients == ("ann@shop.example", ALIAS)
    assert [item.address for item in made.left_out] == ["bob@shop.example"]


# ----------------------------------------------------------------------------
def test_the_addresses_the_settings_name_are_left_out_without_a_word(session):
    settings = Config(user=ME, send_as=(OTHER, ALIAS))

    assert plan(session, settings=settings, to_all=True).left_out == ()
    # The alias it is from is left out too, and is no surprise.
    assert plan(session, to_all=True, as_recipient=True).left_out == ()


# ----------------------------------------------------------------------------
def test_the_user_can_say_who_it_goes_to(session):
    source = session.connection.messages[7]
    session.connection.messages[7] = f"Reply-To: ann at shop\r\n{source}"

    made = plan(session, to=["Bob <bob@shop.example>, me@example.com"], cc=[])

    assert made.send.recipients == ("bob@shop.example", ME)
    assert made.reply_to_unreadable is False
    assert made.message.unreadable == ()
    assert plan(session, cc=["eve@example.net"]).reply_to_unreadable is True


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("around", ["{}", "\r\n \n{}\n\n"])
def test_an_untouched_quote_is_no_text_of_ones_own(session, around):
    quote = reply.start_reply(session, config(), "INBOX", 7).parts.quote

    with pytest.raises(MailctlError) as refused:
        plan(session, text=around.format(quote), quote=False)

    assert refused.value.code == "text_empty"
    assert (
        plan(session, text=f"Yes.\n{quote}", quote=False).message.body
        == f"Yes.\n{quote}"
    )


# ----------------------------------------------------------------------------
def test_a_quote_a_text_box_broke_into_more_lines_is_still_untouched(session):
    """Some boxes break a line at U+0085 and U+2028 too, and give back a
    line feed. Red if that passes for something the user wrote."""
    source = session.connection.messages[7]
    session.connection.messages[7] = source.replace(
        "Well?", "Well\u2028then\x85now?"
    ).replace(
        "Subject:", "Content-Type: text/plain; charset=utf-8\r\nSubject:"
    )
    quote = reply.start_reply(session, config(), "INBOX", 7).parts.quote
    given = "\n".join(quote.splitlines())

    assert given + "\n" != quote

    with pytest.raises(MailctlError) as refused:
        plan(session, text=given, quote=False)

    assert refused.value.code == "text_empty"
    assert plan(session, text=f"{given}!", quote=False)


# ----------------------------------------------------------------------------
def test_the_whole_body_can_be_the_users(session):
    made = plan(session, text="Yes.\r\n> Well?", quote=False)

    assert made.message.body == "Yes.\n> Well?\n"
    assert made.message.in_reply_to == plan(session).message.in_reply_to
    assert made.send.answered == plan(session).send.answered


# ----------------------------------------------------------------------------
def test_a_reply_takes_bcc_and_headers_beside_whom_it_goes_to(session):
    """Red if Bcc takes the place of whom the original names."""
    made = plan(session, bcc=["eve@hidden.example"], headers=["X-Tag=a"])

    assert made.send.recipients == ("ann@shop.example", "eve@hidden.example")
    assert b"hidden" not in made.send.source
    assert b"Bcc: eve@hidden.example\r\n" in made.send.kept
    assert b"X-Tag: a\r\n" in made.send.source


# ----------------------------------------------------------------------------
def test_a_reply_can_go_to_bcc_alone(session):
    made = plan(session, to=[], bcc=["eve@hidden.example"])

    assert made.send.recipients == ("eve@hidden.example",)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("options", [{}, {"to_all": True}, {"cc": []}])
def test_bcc_does_not_stand_in_for_whom_the_reply_answers(session, options):
    """Red if the reply goes to Bcc alone, and the original is marked as
    answered, though nobody chose to leave its author out."""
    session.connection.messages[7] = (
        "From: Ann <ann at broken>\r\nSubject: hi\r\n\r\nWell?\r\n"
    )

    with pytest.raises(MailctlError) as refused:
        plan(session, bcc=["eve@hidden.example"], **options)

    assert refused.value.code == "no_recipients"
    assert refused.value.fields == {"unreadable": ("Ann <ann at broken>",)}

    named = plan(session, to=[], bcc=["eve@hidden.example"])

    assert named.send.recipients == ("eve@hidden.example",)

    copied = plan(session, cc=["bob@x.example"], bcc=["eve@hidden.example"])

    assert copied.send.recipients == ("bob@x.example", "eve@hidden.example")


# ----------------------------------------------------------------------------
def test_a_reply_with_a_stranger_in_bcc_is_not_only_to_the_user(session):
    """Red if the front-end is told so while someone else gets it."""
    assert plan(session, to=[ME]).only_to_self
    assert plan(session, to=[ME], bcc=[OTHER]).only_to_self
    assert not plan(session, to=[ME], bcc=["eve@x.example"]).only_to_self


# ----------------------------------------------------------------------------
def test_someone_in_bcc_is_not_said_to_be_left_out(session):
    """The alias is left out of a reply to all by a header alone."""
    left_out = plan(session, to_all=True).left_out

    assert [person.address for person in left_out] == [ALIAS]
    assert plan(session, to_all=True, bcc=[ALIAS]).left_out == ()
