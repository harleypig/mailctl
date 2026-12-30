"""Building a reply: ``utilities.compose``, offline.

What is checked is mostly the bytes that would be sent, read back with the
stdlib's strict parser, since those are what a recipient's client gets.
Two properties matter beyond the right fields. Nothing the original holds
may add a header or a recipient, because all of it is written by a
stranger. And no recipient is lost without being named in ``unreadable``.
"""

import email
import socket
import time
from dataclasses import replace
from datetime import UTC, datetime
from email.policy import default

import pytest

from mailctl import MailctlError
from mailctl.utilities.compose import (
    HEADER_NAME,
    Address,
    Original,
    build_message,
    build_reply,
    read_addresses,
    read_headers,
    read_reply_parts,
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
def reply(message, sender=ME, own=(), **options):
    parts = read_reply_parts(message, own)

    return build_reply(parts, sender, now=NOW, **options)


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
def test_an_address_in_both_to_and_cc_is_sent_to_once():
    """A front-end may put it in both, whatever a reply does."""
    bob = Address("bob@example.net", "Bob")
    message = replace(
        reply(ann()), to=(bob,), cc=(Address("BOB@example.net"), ME)
    )

    assert message.recipients == ("bob@example.net", "you@example.com")


# ----------------------------------------------------------------------------
def test_the_to_header_names_the_mailbox_sent_to():
    """Written with one space, a quoted "a  b" is somebody else."""
    kept = reply(original('From: "a b"@c.d'))
    refused = reply(original('From: "a  b"@c.d'))

    assert kept.recipients == ('"a b"@c.d',)
    assert tuple(listed(sent(kept)["To"])) == kept.recipients
    assert refused.recipients == ()
    assert refused.unreadable == ('"a b"@c.d',)
    assert "To" not in sent(refused)


# ----------------------------------------------------------------------------
def test_reply_to_all_as_an_alias_still_leaves_out_the_mailbox():
    message = reply(
        ann("To: sales@example.com", "Cc: you@example.com, bob@example.net"),
        Address("sales@example.com"),
        to_all=True,
        own=["you@example.com"],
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


# ----------------------------------------------------------------------------
def test_whom_the_user_names_takes_the_place_of_whom_the_original_does():
    """Never left out, even an address of the account's own. Red if either
    is added to what the original names, or filtered as it is."""
    asked = ann("Reply-To: desk@shop.example, no one", "To: bob@example.net")
    to = reply(asked, to=[ME, Address("eve@example.net")], to_all=True)
    cc = reply(asked, own=[ME.address], cc=[ME, Address("Desk@shop.example")])

    assert [item.address for item in to.to] == [ME.address, "eve@example.net"]
    assert [item.address for item in to.cc] == ["bob@example.net"]
    assert to.unreadable == ()
    assert [item.address for item in cc.to] == ["desk@shop.example"]
    # Named in both, so in To alone.
    assert [item.address for item in cc.cc] == [ME.address]
    assert (cc.unreadable, cc.unreadable_in) == (("no one",), ("to",))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("headers", "to", "cc"),
    [
        pytest.param(
            [
                "Reply-To: Ann <ann@shop.example>, bob@shop.example",
                "To: me@example.com, Bob <bob@shop.example>",
                "Cc: eve@shop.example",
            ],
            "ann@shop.example",
            ["bob@shop.example", "eve@shop.example"],
            id="one-of-two-asked-for-is-kept",
        ),
        pytest.param(
            [
                "Reply-To: Team <team@example.org>",
                "To: me@example.com, Team <team@example.org>, bob@example.org",
            ],
            "Ann@example.org",
            ["team@example.org", "bob@example.org"],
            id="the-list-it-was-sent-to",
        ),
        pytest.param(
            ["Reply-To: desk@shop.example", "To: bob@example.org"],
            "eve@example.org",
            ["bob@example.org"],
            id="only-asked-for-is-no-recipient",
        ),
        pytest.param(
            ["To: ann@shop.example, bob@example.org"],
            "bob@example.org",
            ["ann@shop.example"],
            id="its-author-where-it-was-sent-to-them-too",
        ),
    ],
)
def test_changing_to_loses_no_recipient_from_a_reply_to_all(headers, to, cc):
    """Red if anyone in the original's To or Cc is in neither, or someone
    who is in neither there is added."""
    made = reply(
        ann(*headers), own=["me@example.com"], to=[Address(to)], to_all=True
    )

    assert made.recipients == (to, *cc)


# ----------------------------------------------------------------------------
def test_each_unreadable_entry_says_where_it_would_have_been():
    asked = ann("Reply-To: a b", "To: a b, c d", "Cc: e f")
    parts = read_reply_parts(asked)
    made = reply(asked, to_all=True)

    assert parts.unreadable == ("a b",)
    assert parts.others_unreadable == ("a b", "c d", "e f")
    assert made.unreadable == ("a b", "c d", "e f")
    assert made.unreadable_in == ("to", "cc", "cc")
    assert reply(asked).unreadable_in == ("to",)
    assert reply(asked, cc=[]).unreadable == ("a b",)


# ----------------------------------------------------------------------------
def test_the_quote_read_is_the_quote_a_reply_gets():
    parts = read_reply_parts(ann(body="Hello,\r\n"))

    assert parts.quote == (
        "On Thu 17 Dec 2026 09:14, Ann Buyer wrote:\n> Hello,\n"
    )
    assert reply(ann(body="Hello,\r\n"), text="Yes.\n").body == (
        f"Yes.\n\n{parts.quote}"
    )
    assert reply(ann(), text="Yes.\n", quote=False).body == "Yes.\n"
    assert read_reply_parts(ann(body="\r\n")).quote == ""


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
            "Message-ID: =?utf-8?q?<a=0D=0ABcc:_e=40v.il>?=",
            "References: <r@x> =?utf-8?q?<b=0D=0ABcc:_e=40v.il>?=",
        )
    )
    parsed = sent(message)

    assert message.in_reply_to == ""
    assert message.references == ("<r@x>",)
    assert "Bcc" not in parsed
    assert listed(parsed["To"]) == ["a@b.c"]
    assert parsed["Subject"] == "Re: Hi Bcc: eve@evil.example"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("end", ["", "\\"])
def test_a_quote_never_closed_does_not_stall_a_reply(end):
    """Read again from each quote in it, this takes over ten seconds."""
    name = '"' + '\\"' * 30_000 + end
    started = time.perf_counter()

    message = reply(original(f"From: {name}<a@b.c>"))

    assert time.perf_counter() - started < 2
    assert message.recipients == ("a@b.c",)


# ----------------------------------------------------------------------------
def test_no_header_line_is_longer_than_a_server_takes():
    """RFC 5322 allows 998 characters, and a server may refuse more."""
    long = "x" * 2000
    message = reply(
        ann(
            f"Reply-To: {long} <a@b.c>",
            f"Cc: {long}@d.e, f@{long}.g",
            f"Subject: {long}",
            f"Message-ID: <{long}@b.c>",
            f"References: <r@x> <{long}@b.c>",
        ),
        to_all=True,
    )
    parsed = sent(message)

    assert max(map(len, message.as_bytes().split(b"\r\n"))) <= 998
    assert parsed["Subject"] == f"Re: {long}"
    # The stdlib's strict parser wrongly keeps the space between two encoded
    # words of a name.
    written = email.message_from_bytes(message.as_bytes())["To"]
    assert read_addresses(written) == ((Address("a@b.c", long),), ())
    assert message.recipients == ("a@b.c",)
    assert message.unreadable == (f"{long}@d.e", f"f@{long}.g")
    assert message.references == ("<r@x>", "<m1@shop.example>")


# ----------------------------------------------------------------------------
def test_a_message_id_too_long_for_a_line_is_not_named():
    message = reply(original("From: a@b.c", f"Message-ID: <{'x' * 2000}@b.c>"))

    assert message.in_reply_to == ""
    assert message.references == ()


# ----------------------------------------------------------------------------
def test_the_longest_address_a_server_must_take_is_read():
    longest = "a@" + "x" * 250 + ".c"

    assert read_addresses(longest) == ((Address(longest),), ())
    assert read_addresses("a" + longest) == ((), ("a" + longest,))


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
def test_a_subject_that_reads_as_an_encoded_word_is_sent_encoded():
    """Sent as it stands, it would arrive as "Re: Hi"."""
    message = reply(ann("Subject: =?utf-8?q?=3D=3Futf-8=3Fq=3FHi=3F=3D?="))

    assert message.subject == "Re: =?utf-8?q?Hi?="
    assert b"=?utf-8?q?Hi?=" not in message.as_bytes()
    assert sent(message)["Subject"] == message.subject


# ----------------------------------------------------------------------------
def test_the_originals_own_id_is_last_in_references_and_there_once():
    message = reply(ann("References: <m1@shop.example> <a@x>"))

    assert message.references == ("<a@x>", "<m1@shop.example>")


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
    message = build_reply(read_reply_parts(ann()), ME)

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


# ----------------------------------------------------------------------------
def test_a_reply_says_which_message_it_answers_and_never_sends_it():
    """``answers`` survives a front-end's edit of the reply, since the
    original is marked from it."""
    read = replace(ann(), uid=7, folder="INBOX.Shop", uidvalidity=42)

    made = replace(reply(read), body="Edited.\n")

    assert made.answers == Original("INBOX.Shop", 7, 42)
    assert b"INBOX.Shop" not in made.as_bytes()


# ----------------------------------------------------------------------------
def test_a_reply_to_a_message_from_no_folder_answers_none():
    assert reply(ann()).answers is None


# ############################################################################
# Bcc, and headers a user adds (#785 - Bcc and added headers)
# ############################################################################

SENTINEL = "s3ntinel-not-a-real-password"
ANN = Address("ann@shop.example", "Ann")
BOB = Address("bob@shop.example")
EVE = Address("eve@hidden.example", "Eve Secret")


# ----------------------------------------------------------------------------
def with_headers(*given: str):
    return build_message(ME, [ANN], text="Hi.", headers=read_headers(given))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answers", [False, True])
def test_who_is_in_bcc_is_in_the_copy_and_nowhere_in_what_is_sent(answers):
    """Red if a Bcc line is in the bytes for the server, or is not in the
    sender's own copy."""
    made = (
        reply(ann(), cc=[BOB], bcc=[EVE])
        if answers
        else build_message(ME, [ANN], cc=[BOB], bcc=[EVE], text="Hi.")
    )
    source, copy = made.as_bytes(), made.copy_bytes()

    assert made.recipients == (ANN.address, BOB.address, EVE.address)
    assert b"bcc" not in source.lower()
    assert b"eve" not in source.lower()
    assert b"hidden" not in source.lower()
    assert copy.replace(b"Bcc: Eve Secret <eve@hidden.example>\r\n", b"") == (
        source
    )
    assert copy != source


# ----------------------------------------------------------------------------
def test_without_a_bcc_the_copy_is_what_is_sent():
    made = build_message(ME, [ANN], text="Hi.")

    assert made.copy_bytes() == made.as_bytes()


# ----------------------------------------------------------------------------
def test_someone_in_bcc_and_in_view_stays_in_view_and_gets_it_once():
    """Red if they are in both, or are hidden from a line they are in."""
    given = [
        Address("ANN@shop.example"),
        Address("Bob@shop.example"),
        EVE,
        Address("EVE@hidden.example"),
    ]

    for made in (
        build_message(ME, [ANN], cc=[BOB], bcc=given, text="Hi."),
        reply(ann("Cc: bob@shop.example"), to_all=True, bcc=given),
    ):
        assert [item.address for item in made.to] == [ANN.address]
        assert made.cc == (BOB,)
        assert made.bcc == (EVE,)
        assert made.recipients == (ANN.address, BOB.address, EVE.address)


# ----------------------------------------------------------------------------
def test_a_message_to_bcc_alone_has_no_to_line():
    made = build_message(ME, [], bcc=[EVE], text="Hi.")

    assert made.recipients == (EVE.address,)
    assert sent(made)["To"] is None
    assert sent(made)["Cc"] is None


# ----------------------------------------------------------------------------
def test_added_headers_arrive_as_given_and_in_order():
    """Each value reads back whole, whatever it needed to be sent. The
    first = ends the name."""
    link = f"<https://shop.example/{'x' * 300}?a=b>"
    long = "word " * 60 + "ende für alle"
    made = with_headers(
        "X-Tag=one",
        f"List-Unsubscribe={link}",
        "x-tag=two = 2",
        "X-Name=Zoë",
        f"X-Long={long}",
        "X-Tab=a\tb",
        "X-Looks=a: b",
    )
    parsed = sent(made)

    assert parsed.get_all("X-Tag") == ["one", "two = 2"]
    assert parsed["X-Name"] == "Zoë"
    assert parsed["X-Long"] == long
    assert parsed["X-Tab"] == "a b"
    assert parsed["X-Looks"] == "a: b"
    # Whole, since what reads this header reads no encoded word.
    assert f"List-Unsubscribe: {link}\r\n".encode() in made.as_bytes()
    assert [header.value for header in made.headers][-2:] == ["a b", "a: b"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [997, 5000, 60_000])
@pytest.mark.parametrize("letter", ["x", "ü"])
def test_a_long_value_makes_no_line_too_long(size, letter):
    name, value = "X-" + "n" * 100, letter * size
    made = with_headers(f"{name}={value}")

    assert max(map(len, made.as_bytes().split(b"\r\n"))) <= 998
    assert sent(made)[name] == value


# ----------------------------------------------------------------------------
def test_reply_to_is_read_as_addresses():
    """A name outside ASCII is encoded apart from its address."""
    made = with_headers("reply-to=Zoë <zoe@shop.example>; bob@shop.example")

    assert made.headers[0].value == (
        "Zoë <zoe@shop.example>, bob@shop.example"
    )
    assert listed(sent(made)["Reply-To"]) == [
        "zoe@shop.example",
        "bob@shop.example",
    ]
    assert b"<zoe@shop.example>, bob@shop.example" in made.as_bytes()


# ----------------------------------------------------------------------------
def test_an_encoded_word_in_a_value_is_sent_as_the_text_it_is():
    """Red if a reader decodes it, here to a line break and a Bcc."""
    trick = "=?utf-8?q?a=0D=0ABcc:_eve=40hidden.example?="
    made = with_headers(f"X-Note={trick}")

    assert trick.encode() not in made.as_bytes()
    assert sent(made)["X-Note"] == trick
    assert sent(made)["Bcc"] is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("given", "said"),
    [
        (SENTINEL, "is not NAME=VALUE"),
        ("", "is not NAME=VALUE"),
        (f"={SENTINEL}", "has a name no header can have"),
        (f"X {SENTINEL}=a", "has a name no header can have"),
        (f"X:{SENTINEL}=a", "has a name no header can have"),
        (f"X-Ü{SENTINEL}=a", "has a name no header can have"),
        (f"X\r\nBcc: {SENTINEL}=a", "has a name no header can have"),
        (f"X\x7f{SENTINEL}=a", "has a name no header can have"),
        ("Bcc =a@b.example", "has a name no header can have"),
        ("x" * 901 + "=a", "has a name no header can have"),
        # What a base64 password given here by mistake looks like.
        (f"{SENTINEL}=", "has no value"),
        (f"{SENTINEL}==", "has no value"),
        (f"{SENTINEL}===", "has no value"),
        ("X-A= \t ", "has no value"),
        ("X-A== =", "has no value"),
        (f"{SENTINEL}=a\rb", "has a line break or a control character"),
        *(
            (
                f"X-A={SENTINEL}{end}Bcc: eve@hidden.example",
                "has a line break or a control character",
            )
            for end in (
                *("\r", "\n", "\r\n", "\r\n ", "\0", "\x0b", "\x0c"),
                *("\x1b", "\x7f", "\x85", "\u2028", "\u2029"),
            )
        ),
        (f"X-A={SENTINEL}\n", "has a line break or a control character"),
        (f"Reply-To={SENTINEL}", "is a Reply-To with an unreadable address"),
        ("Reply-To=a@b.example, ", "is a Reply-To with an unreadable"),
    ],
)
def test_a_header_that_cannot_be_added_is_refused_unquoted(given, said):
    with pytest.raises(MailctlError) as refused:
        read_headers(["X-Fine=yes", given])

    assert refused.value.code == "added_header_invalid"
    assert refused.value.fields["place"] == 2
    assert str(refused.value).startswith(f"added header 2 {said}")
    assert SENTINEL not in f"{refused.value} {refused.value.fields}"
    assert "eve" not in str(refused.value)


# ----------------------------------------------------------------------------
def test_a_second_reply_to_is_refused():
    with pytest.raises(MailctlError) as refused:
        read_headers(["Reply-To=a@b.example", "REPLY-TO=c@d.example"])

    assert str(refused.value) == "added header 2 is a second Reply-To"


# ----------------------------------------------------------------------------
# Written out, not taken from the module: a name dropped there is red here.
@pytest.mark.parametrize(
    "name",
    [
        *("From", "Sender", "To", "Cc", "Bcc", "BCC", "Subject", "Date"),
        *("Message-ID", "In-Reply-To", "References", "MIME-Version"),
        *("Content-Type", "content-type", "Content-Transfer-Encoding"),
        *("Content-Disposition", "Content-ID", "Content-Description"),
        *("Received", "Return-Path", "DKIM-Signature"),
        *("Authentication-Results", "Delivered-To", "Envelope-To"),
        *("Envelope-to", "X-Original-To", "Received-SPF"),
        "DomainKey-Signature",
        *("ARC-Seal", "ARC-Message-Signature", "ARC-Authentication-Results"),
        *("Resent-From", "Resent-Sender", "Resent-To", "Resent-Cc"),
        *("Resent-Bcc", "Resent-Date", "Resent-Message-ID"),
    ],
)
def test_a_header_mailctl_or_a_server_writes_is_refused_by_name(name):
    with pytest.raises(MailctlError) as refused:
        read_headers([f"{name}={SENTINEL}"])

    assert refused.value.code == "added_header_invalid"
    assert refused.value.fields == {"place": 1, "name": name}
    assert name in str(refused.value)
    assert SENTINEL not in str(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("start", "family"),
    [
        ("content-", "Content-"),
        ("Resent-", "Resent-"),
        ("aRC-", "ARC-"),
        ("x-mailctl-", "X-Mailctl-"),
    ],
)
def test_the_rest_of_a_name_of_a_reserved_family_is_not_repeated(
    start, family
):
    """It may be a password that happens to begin so."""
    with pytest.raises(MailctlError) as refused:
        read_headers([f"{start}{SENTINEL}=x"])

    assert refused.value.code == "added_header_invalid"
    assert refused.value.fields == {"place": 1}
    assert f"added header 1 is a {family} header" in str(refused.value)
    assert SENTINEL not in str(refused.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name",
    [
        *("Disposition-Notification-To", "Return-Receipt-To", "Errors-To"),
        *("X-Originating-IP", "X-Authenticated-Id"),
        *("List-Id", "List-Unsubscribe", "Reply-To", "Organization"),
    ],
)
def test_a_header_that_is_the_users_to_write_is_taken(name):
    (header,) = read_headers([f"{name}=a@b.example"])

    assert (header.name, header.value) == (name, "a@b.example")


# ----------------------------------------------------------------------------
def test_every_header_mailctl_writes_is_one_that_cannot_be_added():
    """Red when mailctl comes to write one more that a user could repeat."""
    written = reply(ann("References: <r@x>"), cc=[BOB], bcc=[EVE]).copy_bytes()
    names = email.message_from_bytes(written).keys()

    assert {"From", "Bcc", "References", "Content-Type"} <= set(names)

    for name in names:
        assert HEADER_NAME.fullmatch(name)

        with pytest.raises(MailctlError):
            read_headers([f"{name}=x"])
