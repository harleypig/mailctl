"""Building a reply: ``utilities.compose``, offline.

What is checked is mostly the bytes that would be sent, read back with the
stdlib's strict parser, since those are what a recipient's client gets.
Two properties matter beyond the right fields. Nothing the original holds
may add a header or a recipient, because all of it is written by a
stranger. And no recipient is lost without being named in ``unreadable``.
"""

import email
import socket
from dataclasses import replace
from datetime import UTC, datetime
from email.policy import default

import pytest

from mailctl import MailctlError
from mailctl.utilities.compose import (
    Address,
    build_reply,
    read_addresses,
)
from mailctl.utilities.messages import parse_message

ME = Address("you@example.com", "You")

NOW = datetime(2026, 12, 18, 10, 30, tzinfo=UTC)

# ############################################################################
# Helpers
# ############################################################################


# ----------------------------------------------------------------------------
def original(*headers: str, body: str = "Hello,\r\nTwo lines.\r\n"):
    """A message as ``read_message`` returns it, from its header lines."""
    source = "\r\n".join(headers) + "\r\n\r\n" + body

    return parse_message(source.encode())


# ----------------------------------------------------------------------------
def ann(*headers: str, **parts):
    """A message from Ann, with any further headers."""
    return original(
        "From: Ann Buyer <ann@shop.example>",
        "Date: Thu, 17 Dec 2026 09:14:05 -0700",
        "Message-ID: <m1@shop.example>",
        *headers,
        **parts,
    )


# ----------------------------------------------------------------------------
def reply(message, **options):
    return build_reply(message, ME, now=NOW, **options)


# ----------------------------------------------------------------------------
def sent(outgoing):
    """The message's bytes as a recipient's client reads them."""
    return email.message_from_bytes(outgoing.as_bytes(), policy=default)


# ----------------------------------------------------------------------------
def received(outgoing) -> str:
    """The text a recipient's client shows, its line endings read."""
    return sent(outgoing).get_content().replace("\r\n", "\n")


# ----------------------------------------------------------------------------
def listed(header) -> list[str]:
    """The bare addresses in a parsed address header."""
    return [address.addr_spec for address in header.addresses]


# ############################################################################
# Who it goes to
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_reply_goes_to_reply_to_where_there_is_one():
    message = reply(ann("Reply-To: Orders <orders@shop.example>"))

    assert message.to == (Address("orders@shop.example", "Orders"),)
    assert message.recipients == ("orders@shop.example",)
    assert str(sent(message)["To"]) == "Orders <orders@shop.example>"


# ----------------------------------------------------------------------------
def test_a_reply_goes_to_from_where_there_is_no_reply_to():
    message = reply(ann("To: you@example.com", "Cc: bob@example.net"))

    assert message.to == (Address("ann@shop.example", "Ann Buyer"),)
    assert message.cc == ()
    assert "Cc" not in sent(message)


# ----------------------------------------------------------------------------
def test_an_unreadable_reply_to_falls_back_to_from_and_is_named():
    message = reply(ann("Reply-To: nobody at all"))

    assert message.recipients == ("ann@shop.example",)
    assert message.unreadable == ("nobody at all",)


# ----------------------------------------------------------------------------
def test_reply_to_all_leaves_out_the_accounts_own_addresses():
    """The sender is left out unasked, the account's other addresses as
    given, both whatever their case; nobody is listed twice."""
    message = reply(
        ann(
            "To: YOU@example.com, Bob <bob@example.net>, ann@shop.example",
            "Cc: Sales@Example.com, carol@example.org, BOB@example.net",
        ),
        to_all=True,
        own=["SALES@example.com"],
    )

    assert message.recipients == (
        "ann@shop.example",
        "bob@example.net",
        "carol@example.org",
    )
    assert listed(sent(message)["To"]) == ["ann@shop.example"]
    assert listed(sent(message)["Cc"]) == [
        "bob@example.net",
        "carol@example.org",
    ]


# ----------------------------------------------------------------------------
def test_reply_to_all_as_an_alias_still_leaves_out_the_mailbox():
    message = build_reply(
        ann("To: sales@example.com", "Cc: you@example.com, bob@example.net"),
        Address("sales@example.com"),
        to_all=True,
        own=["you@example.com"],
        now=NOW,
    )

    assert listed(sent(message)["From"]) == ["sales@example.com"]
    assert message.recipients == ("ann@shop.example", "bob@example.net")


# ----------------------------------------------------------------------------
def test_a_recipient_that_cannot_be_read_is_named_not_dropped():
    message = reply(
        ann("To: bob@example.net, broken@, zoë@example.org"), to_all=True
    )

    assert message.recipients == ("ann@shop.example", "bob@example.net")
    assert message.unreadable == ("broken@", "zoë@example.org")
    assert b"broken" not in message.as_bytes()


# ----------------------------------------------------------------------------
def test_a_message_naming_nobody_has_no_recipient_and_no_to():
    message = reply(original("Subject: x", "To: undisclosed-recipients:;"))

    assert message.recipients == ()
    assert message.unreadable == ()
    assert "To" not in sent(message)
    assert "the sender wrote:\n> Hello," in message.body


# ############################################################################
# What a stranger's headers cannot do
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_comma_inside_an_encoded_name_adds_no_recipient():
    """Decoded first, this name reads as a second address."""
    message = reply(
        original("From: =?utf-8?q?Ann=2C_eve=40evil=2Eexample=2C?= <a@b.c>")
    )

    assert message.recipients == ("a@b.c",)
    assert listed(sent(message)["To"]) == ["a@b.c"]


# ----------------------------------------------------------------------------
def test_an_encoded_line_break_adds_no_header():
    message = reply(
        original(
            "From: =?utf-8?q?Ann=0D=0ABcc=3A_eve=40evil=2Eexample?= <a@b.c>",
            "Subject: =?utf-8?q?Hi=0D=0ABcc=3A_eve=40evil=2Eexample?=",
        )
    )
    parsed = sent(message)

    assert "Bcc" not in parsed
    assert listed(parsed["To"]) == ["a@b.c"]
    assert parsed["Subject"] == "Re: Hi Bcc: eve@evil.example"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "address",
    ["", "you", "a@b.c\r\nBcc: x@y.z", "a b@c.d", "a@b.c>", "zoë@example.com"],
)
def test_an_address_never_checked_is_refused(address):
    with pytest.raises(MailctlError) as refused:
        Address(address)

    assert refused.value.code == "internal_error"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "source",
    [
        b"",
        b"\r\n\r\n",
        b"no headers here",
        b'From: "x <\\\r\nTo: <<>>,;:"\r\nDate: x\r\n\r\n\x00\xff',
        b"From: \xff\xfe <a@b.c>\r\nSubject: \xff\r\n\r\nx",
        b"From: =?utf-8?b?!!!?= <a@b.c>\r\nDate: 1 Jan 99999\r\n\r\nx",
        b"From: (((((\r\nReply-To: =?nope?q?x?=\r\nReferences: <<<\r\n\r\n",
        b"Content-Type: text/plain; charset=nope\r\n\r\n\xe9",
    ],
)
def test_a_malformed_original_still_gives_a_message(source):
    message = reply(parse_message(source), to_all=True)

    assert message.as_bytes().isascii()
    assert sent(message)["From"]


# ############################################################################
# Subject and thread
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Quote for 40 units", "Re: Quote for 40 units"),
        ("Re: Quote", "Re: Quote"),
        ("RE: re : Quote", "Re: Quote"),
        ("Regarding: Re: Quote", "Re: Regarding: Re: Quote"),
        ("=?utf-8?q?Re=3A_Caf=C3=A9?=", "Re: Café"),
        ("", "Re:"),
    ],
)
def test_the_subject_has_re_once(subject, expected):
    message = reply(ann(f"Subject: {subject}"))

    assert message.subject == expected
    assert sent(message)["Subject"] == expected


# ----------------------------------------------------------------------------
def test_the_reply_joins_the_originals_thread():
    message = reply(
        ann("In-Reply-To: <b@x>", "References: <a@x>\r\n <b@x> <a@x>")
    )
    parsed = sent(message)

    assert parsed["In-Reply-To"] == "<m1@shop.example>"
    assert parsed["References"] == "<a@x> <b@x> <m1@shop.example>"


# ----------------------------------------------------------------------------
def test_in_reply_to_stands_in_for_missing_references_when_it_is_one():
    one = reply(ann("In-Reply-To: <a@x>"))
    several = reply(ann("In-Reply-To: <a@x> <b@x>"))

    assert one.references == ("<a@x>", "<m1@shop.example>")
    assert several.references == ("<m1@shop.example>",)


# ----------------------------------------------------------------------------
def test_a_message_with_no_message_id_is_answered_without_naming_it():
    bare = sent(reply(original("From: a@b.c", "Subject: x")))
    in_thread = sent(reply(original("From: a@b.c", "References: <a@x>")))

    assert "In-Reply-To" not in bare
    assert "References" not in bare
    assert bare["Message-ID"]
    assert "In-Reply-To" not in in_thread
    assert in_thread["References"] == "<a@x>"


# ----------------------------------------------------------------------------
def test_the_message_id_is_new_and_does_not_name_this_machine(monkeypatch):
    monkeypatch.setattr(socket, "getfqdn", lambda *_: "laptop.home.example")

    first, second = reply(ann()), reply(ann())

    assert first.message_id != second.message_id
    assert first.message_id.endswith("@example.com>")
    assert b"laptop" not in first.as_bytes()


# ############################################################################
# The text, and the bytes sent
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_original_is_quoted_under_the_text():
    message = reply(
        ann(body="Hello,\r\n\r\n> earlier\r\nBye\r\n\r\n"), text="Yes.\n"
    )

    assert message.body == (
        "Yes.\n"
        "\n"
        "On Thu 17 Dec 2026 09:14, Ann Buyer wrote:\n"
        "> Hello,\n"
        ">\n"
        ">> earlier\n"
        "> Bye\n"
    )


# ----------------------------------------------------------------------------
def test_with_no_text_there_is_a_line_to_write_on():
    assert reply(ann()).body.startswith("\n\nOn Thu 17 Dec 2026")


# ----------------------------------------------------------------------------
def test_an_original_with_no_text_is_not_quoted():
    assert reply(ann(body="\r\n"), text="Yes.").body == "Yes."


# ----------------------------------------------------------------------------
def test_subject_name_and_body_outside_ascii_arrive_whole():
    """Sent as ASCII, so no server needs an extension to take it."""
    message = reply(
        original(
            "From: Zoë Ångström <zoe@example.org>",
            "Subject: Crème brûlée — 注文 " + "très long " * 20,
            "Content-Type: text/plain; charset=utf-8",
            "Content-Transfer-Encoding: 8bit",
            body="Prix : 40 €\r\n",
        ),
        text="Déjà vu ✓",
    )
    source = message.as_bytes()
    parsed = sent(message)

    assert source.isascii()
    assert max(map(len, source.split(b"\r\n"))) <= 78
    assert source.count(b"\n") == source.count(b"\r\n")
    assert parsed["Subject"] == message.subject
    assert message.subject.startswith("Re: Crème brûlée — 注文 très")
    assert parsed["To"].addresses[0].display_name == "Zoë Ångström"
    assert parsed.get_content_type() == "text/plain"
    assert parsed.get_content_charset() == "utf-8"
    assert received(message) == message.body
    assert "Déjà vu ✓" in message.body
    assert "> Prix : 40 €" in message.body


# ----------------------------------------------------------------------------
def test_every_recipient_of_a_long_list_survives_folding():
    """Names that need encoding or quoting, enough to fold many times: a
    comma folded or encoded wrongly merges two recipients."""
    names = ["Zoë, Ångström", 'Q "x" Smith, Jr', "=?plain?", "Bob", ""]
    people = tuple(
        Address(f"user{number}@example.com", names[number % len(names)])
        for number in range(60)
    )
    parsed = sent(replace(reply(ann()), cc=people))

    assert [
        (address.addr_spec, address.display_name)
        for address in parsed["Cc"].addresses
    ] == [(person.address, person.name) for person in people]


# ----------------------------------------------------------------------------
def test_what_a_front_end_edits_is_what_is_sent():
    """Edited fields cannot add a header either, and a line of text that
    starts "From " or "." is sent as typed."""
    edited = replace(
        reply(ann()),
        to=(Address("new@example.org"),),
        subject="Changed\nBcc: eve@evil.example",
        body="From here\r\n.\rend\x00",
    )
    parsed = sent(edited)

    assert edited.recipients == ("new@example.org",)
    assert parsed["Subject"] == "Changed Bcc: eve@evil.example"
    assert "Bcc" not in parsed
    assert received(edited) == "From here\n.\nend\n"


# ----------------------------------------------------------------------------
def test_the_bytes_are_the_same_every_time_and_carry_the_date():
    message = reply(ann())

    assert message.as_bytes() == message.as_bytes()
    assert sent(message)["Date"].datetime == NOW


# ----------------------------------------------------------------------------
def test_the_date_is_now_with_its_zone_unless_given():
    before = datetime.now(UTC)
    message = build_reply(ann(), ME)

    assert message.date.tzinfo is not None
    assert before <= message.date <= datetime.now(UTC)


# ----------------------------------------------------------------------------
def test_no_header_starts_on_a_second_line():
    """Even one too long for its line, which the stdlib folds that way."""
    long = f"<{'x' * 90}@shop.example>"
    source = reply(original("From: a@b.c", f"Message-ID: {long}")).as_bytes()

    assert f"\r\nIn-Reply-To: {long}\r\n".encode() in source
    assert f"\r\nReferences: {long}\r\n".encode() in source


# ############################################################################
# Reading addresses
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "readable", "unreadable"),
    [
        ("", [], ()),
        ("a@b.c", [("a@b.c", "")], ()),
        ("a@b.c, D E <d@e.f>;g@h.i", ["a@b.c", ("d@e.f", "D E"), "g@h.i"], ()),
        ('"Doe, J \\"x\\"" <j@d.e>', [("j@d.e", 'Doe, J "x"')], ()),
        ("a@b.c (Ann, A)", [("a@b.c", "Ann, A")], ()),
        ("Team: a@b.c, d@e.f;", ["a@b.c", "d@e.f"], ()),
        ("a..b@docomo.example", ["a..b@docomo.example"], ()),
        ('"a b"@c.d', ['"a b"@c.d'], ()),
        ("a@[192.0.2.1]", ["a@[192.0.2.1]"], ()),
        ("Zoë <z@x.y>", [("z@x.y", "Zoë")], ()),
        ("ann, a@b.c", ["a@b.c"], ("ann",)),
        ('"open <a@b.c>, d@e.f', [], ('"open <a@b.c>, d@e.f',)),
        ("a@b@c.d", [], ("a@b@c.d",)),
        ('"<e@v.il>"', [], ('"<e@v.il>"',)),
        ("=?utf-8?q?a=2C_e=40v=2Eil?=@b.c", [], ("a, e@v.il @b.c",)),
        ("a@b.c\nBcc: x@y.z d", [], ("x@y.z d",)),
    ],
)
def test_addresses_are_read_or_named(text, readable, unreadable):
    pairs = [
        entry if isinstance(entry, tuple) else (entry, "")
        for entry in readable
    ]

    found, others = read_addresses(text)

    assert [(address.address, address.name) for address in found] == pairs
    assert others == unreadable


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "address",
    [
        Address("a@b.c"),
        Address("a@b.c", "Zoë Q"),
        Address("a@b.c", 'Doe, "J" \\ (x)'),
    ],
)
def test_an_address_as_shown_reads_back(address):
    """A front-end fills a field with it, and reads the field again."""
    assert read_addresses(str(address)) == ((address,), ())
