"""``utilities.new_message``: a message that answers no other, planned from
what a user gives (#541).
"""

import email.policy
import time
from email import message_from_bytes

import pytest
from test_providers import BARE, BareTransport, FakeTransport

from mailctl import MailctlError
from mailctl.config import Config
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE
from mailctl.utilities import new_message, send
from mailctl.utilities.compose import read_recipients

ME = "me@example.com"
OTHER = "help@example.com"
ANN = "ann@shop.example"
BOB = "bob@shop.example"
TEXT = "Hello.\n"
SENTINEL = "s3ntinel-not-a-real-password"


# ----------------------------------------------------------------------------
@pytest.fixture
def session():
    live = Session(MXROUTE, FakeTransport())

    yield live

    live.close()


# ----------------------------------------------------------------------------
def plan(session, text=TEXT, user=ME, **options):
    return new_message.plan_new_message(
        session,
        Config(user=user, send_as=(OTHER,)),
        text,
        **{"to": [ANN], "subject": "Hi", **options},
    )


# ----------------------------------------------------------------------------
def test_a_plan_is_the_whole_message_and_sends_nothing(session):
    made = plan(
        session, to=["Zoë Q <zoe@shop.example>", ANN], cc=[BOB], subject="Für"
    )
    read = message_from_bytes(made.send.source, policy=email.policy.default)

    assert read["From"] == ME
    assert read["To"].addresses[0].display_name == "Zoë Q"
    assert (read["Cc"], read["Subject"]) == (BOB, "Für")
    assert read.get_content().splitlines() == TEXT.splitlines()
    assert read["In-Reply-To"] is None
    assert read["Message-ID"].endswith("@example.com>")
    assert made.send.recipients == ("zoe@shop.example", ANN, BOB)
    assert made.send.answered == send.AnsweredPlan(None, send.NOT_A_REPLY)
    assert session.connection.sent == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("options", "sender"),
    [({}, ME), ({"sender": "info@elsewhere.example"}, None)],
)
def test_who_it_is_from(session, options, sender):
    """The mailbox's own unless another is named, and one the host documents
    against is never refused."""
    made = plan(session, **options)

    assert made.send.sender == (sender or options["sender"])
    assert made.sender.send_as.own is (sender is not None)
    assert [choice.send_as.address.address for choice in made.choices] == [
        ME,
        OTHER,
    ]


# ----------------------------------------------------------------------------
def test_a_person_given_twice_gets_it_once_and_stands_in_to(session):
    """Red if a repeat, or one in To, is left in Cc."""
    made = plan(session, to=[ANN, "Ann <ANN@shop.example>"], cc=[ANN, BOB])

    assert [str(address) for address in made.message.to] == [ANN]
    assert [str(address) for address in made.message.cc] == [BOB]
    assert made.send.recipients == (ANN, BOB)


# ----------------------------------------------------------------------------
def test_what_is_shown_is_what_is_sent(session):
    """Red if the text or the subject is cleaned only as it is sent, or a
    line break in the subject can add a header."""
    made = plan(
        session, text="a\x1b[2J\r\nb", subject=" Hi\r\nBcc: eve@evil.example"
    )

    assert made.message.body == "a[2J\nb\n"
    assert made.message.subject == "Hi Bcc: eve@evil.example"
    assert message_from_bytes(made.send.source)["Bcc"] is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("to", [[ANN], []])
def test_bcc_is_sent_to_kept_and_not_in_what_is_sent(session, to):
    """With nobody in To as well. Red if the plan's own bytes, which are
    what go to the server, name whom Bcc does."""
    made = plan(session, to=to, bcc=[f"Bob <{BOB}>, {BOB}"])

    assert made.send.recipients == (*to, BOB)
    assert [str(address) for address in made.message.bcc] == [f"Bob <{BOB}>"]
    assert b"bob" not in made.send.source.lower()
    assert message_from_bytes(made.send.kept)["Bcc"] == f"Bob <{BOB}>"


# ----------------------------------------------------------------------------
def test_headers_are_added(session):
    made = plan(session, headers=["X-Tag=a=b", f"Reply-To={BOB}"])
    read = message_from_bytes(made.send.source)

    assert (read["X-Tag"], read["Reply-To"]) == ("a=b", BOB)


# ----------------------------------------------------------------------------
def test_an_empty_subject_is_left_out(session):
    made = plan(session, subject=" ")

    assert made.message.subject == ""
    assert message_from_bytes(made.send.source)["Subject"] is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("values", "found"),
    [
        ([ANN, BOB], [ANN, BOB]),
        ([f"{ANN}; Bob <{BOB}>"], [ANN, f"Bob <{BOB}>"]),
        ([f'"Buyer, Ann" <{ANN}>'], [f'"Buyer, Ann" <{ANN}>']),
        ([f'"for bob@shop.example" <{ANN}>'], None),
        # An address as its own name, as some clients copy it.
        ([f"{ANN} <{ANN}>"], None),
        ([f"Ann@Shop.example <{ANN}>"], None),
        ([rf'"Ann \"at\" \\ {BOB}" <{ANN}>'], None),
        ([f'"Team: Ann" <{ANN}>'], None),
        ([f"Ann (tel: 5) <{ANN}>"], None),
        (["ann@[IPv6:2001:db8::1]"], ["ann@[IPv6:2001:db8::1]"]),
        ([f"{ANN} (Ann)"], [f"Ann <{ANN}>"]),
        ([], []),
    ],
)
def test_recipients_are_read_as_a_user_writes_them(values, found):
    readable, unreadable = read_recipients(values)

    assert unreadable == ()

    if found is None:
        assert [address.address for address in readable] == [ANN]

    else:
        assert [str(address) for address in readable] == found


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("values", "places"),
    [
        (["ann at shop"], (1,)),
        (["ann@"], (1,)),
        (["zoë@shop.example"], (1,)),
        ([ANN, "", BOB], (2,)),
        ([" , "], (1, 2)),
        # What '$A, $B' becomes where one of them is unset.
        ([f"{ANN}, "], (2,)),
        ([f", {ANN}"], (1,)),
        ([f"{ANN},, {BOB}"], (2,)),
        ([f"{ANN}; "], (2,)),
        ([f"{ANN},", BOB], (2,)),
        ([f"{ANN}, nobody", "none"], (2, 3)),
        # Each would otherwise send to one of the two, saying nothing.
        ([f"{ANN} {BOB}"], (1,)),
        ([f"Ann <{ANN}> Bob <{BOB}>"], (1,)),
        ([f"{ANN} <{BOB}>"], (1,)),
        ([f"{ANN}: {BOB}"], (1,)),
        ([f"{ANN} (Ann) {BOB} (Bob)"], (1,)),
        ([f'"Ann <{ANN}>, Bob <{BOB}>'], (1,)),
        (["undisclosed-recipients:;"], (1, 2)),
        ([f"Team: Ann <{ANN}>, {BOB}"], (1,)),
        ([f'"Our" Team: "Ann" <{ANN}>'], (1,)),
        ([f"{ANN}\r\nBcc: {BOB}"], (1,)),
    ],
)
def test_nobody_a_user_names_is_passed_over(values, places):
    assert read_recipients(values)[1] == places


# ----------------------------------------------------------------------------
def test_a_quote_never_closed_does_not_stall_the_reading():
    """Red if the search starts again at each quote inside it: that takes
    minutes at this length, and reading it once takes milliseconds."""
    value = '"' + '\\"' * 30_000 + f" <{ANN}>"
    before = time.process_time()
    read_recipients([value, value + "\\"])

    assert time.process_time() - before < 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"text": " \n"}, "text_empty"),
        ({"sender": f"Me <{ME}>"}, "address_invalid"),
        ({"to": []}, "no_recipients"),
        ({"to": [], "cc": [BOB]}, "no_recipients"),
        ({"to": [SENTINEL]}, "recipient_unreadable"),
        ({"cc": [SENTINEL]}, "recipient_unreadable"),
        ({"bcc": [SENTINEL]}, "recipient_unreadable"),
        ({"bcc": [f"{BOB}\r\nX-A: {SENTINEL}"]}, "recipient_unreadable"),
        ({"to": [], "bcc": [""]}, "recipient_unreadable"),
        ({"headers": [f"X-A={SENTINEL}\r\nBcc: a"]}, "added_header_invalid"),
        ({"user": "mailbox"}, "no_sender"),
    ],
)
def test_what_cannot_be_sent_is_refused_before_anything_is_read(
    session, options, code
):
    with pytest.raises(MailctlError) as refused:
        plan(session, **options)

    assert refused.value.code == code
    assert SENTINEL not in f"{refused.value} {refused.value.fields}"
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_a_refusal_says_which_addresses_cannot_be_read(session):
    with pytest.raises(MailctlError) as refused:
        plan(session, to=[f"{ANN}, no", "none"], cc=["nobody"], bcc=[""])

    assert refused.value.fields == {"to": (2, 3), "cc": (1,), "bcc": (1,)}
    assert str(refused.value) == (
        "no e-mail address could be read at To address 2, To address 3, "
        "Cc address 1, Bcc address 1"
    )


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_refuses():
    with pytest.raises(MailctlError) as refused:
        plan(Session(BARE, BareTransport()))

    assert refused.value.code == "unsupported"


# ----------------------------------------------------------------------------
def test_a_copy_that_cannot_be_planned_stops_the_message(session, monkeypatch):
    """Red if the message is planned with its copy silently given up."""

    def lost(*_):
        raise MailctlError("LIST failed", code="folder_list_failed")

    monkeypatch.setattr(session.connection, "list_folders", lost)

    with pytest.raises(MailctlError) as refused:
        plan(session)

    assert refused.value.code == "folder_list_failed"
