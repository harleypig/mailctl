"""``utilities.identities``: who mail may be sent from, and was sent to.

The headers are shaped as MXroute's were on the messages read for #532 (the
sent-to headers), with made-up names. Every message is listed under the
address it was sent to; the mailbox is ``mailbox@example.com``.
"""

from dataclasses import replace

import pytest
from test_providers import FAKE, FakeTransport
from utilities_support import mxroute

from mailctl import MailctlError
from mailctl.config import ENVIRONMENT, Config, Source
from mailctl.engine import Session
from mailctl.utilities.compose import Address
from mailctl.utilities.identities import (
    SendAs,
    SentTo,
    send_as,
    send_as_addresses,
    sent_to,
)
from mailctl.utilities.messages import parse_message

MAILBOX = "mailbox@example.com"
ALIAS = "sales@example.com"
CONFIG = Config(user=MAILBOX)

ALIAS_PAGE = "https://docs.mxroute.com/docs/send-as-alias.html"
REJECTIONS_PAGE = (
    "https://docs.mxroute.com/docs/troubleshooting/smtp-rejections.html"
)

# ############################################################################
# Headers, as the host writes them
# ############################################################################

DELIVERED = f"Delivered-To: {MAILBOX}"
LMTP = (
    "Received: from mx.example.net\r\n"
    "\tby mx.example.net with LMTP\r\n"
    "\tid aBcDeFgH\r\n"
    "\t(envelope-from <ann@shop.example>)\r\n"
    f"\tfor <{MAILBOX}>; Mon, 28 Dec 2026 10:00:02 -0700"
)

# The sender's side: a line older than the host's, naming someone else.
OLDER = (
    "Received: by out.shop.example with SMTP id x1\r\n"
    "        for <list@lists.example.org>; Mon, 28 Dec 2026 09:59:59 -0700"
)


# ----------------------------------------------------------------------------
def exim(
    address: str | None, *, sender: str = "ann@shop.example", helo: str = ""
) -> str:
    """The line the host adds on taking a message in for ``address``."""
    named = f"\r\n\tfor {address}" if address else ""

    return (
        f"Received: from out.shop.example ([192.0.2.7]{helo})\r\n"
        "\tby mx.example.net with esmtps (TLS1.3) tls TLS_AES_256\r\n"
        "\t(Exim 4.100.2)\r\n"
        f"\t(envelope-from <{sender}>)\r\n"
        f"\tid 1abcDE-000000001Ab-2cDe{named};\r\n"
        "\tMon, 28 Dec 2026 10:00:01 -0700"
    )


# ----------------------------------------------------------------------------
def message(*headers: str):
    source = "\r\n".join((*headers, "Subject: hello", "", "Hi.", ""))

    return parse_message(source.encode())


# ----------------------------------------------------------------------------
def delivered(
    address: str,
    to: str,
    *further: str,
    envelope: str | None = None,
):
    """A message as delivered for ``address``, whose sender wrote ``to``."""
    return message(
        DELIVERED,
        LMTP,
        f"Envelope-to: {envelope or address}",
        exim(address),
        OLDER,
        f"To: {to}",
        *further,
    )


# ----------------------------------------------------------------------------
def found(content, config: Config = CONFIG) -> list[tuple[str, str, bool]]:
    return [
        (item.address.address, item.header, item.own)
        for item in sent_to(mxroute(), config, content)
    ]


# ############################################################################
# What a message was sent to
# ############################################################################

EVERYONE = f"{ALIAS}, nobody@example.com, {MAILBOX}"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("address", "headers"),
    [
        pytest.param(MAILBOX, [EVERYONE], id="direct"),
        pytest.param(ALIAS, [EVERYONE], id="alias-in-to"),
        pytest.param(
            "info@example.com",
            [EVERYONE, "Cc: info@example.com"],
            id="alias-in-cc",
        ),
        pytest.param("nobody@example.com", [EVERYONE], id="catch-all"),
        pytest.param(
            "mailbox+tag@example.com",
            ["mailbox+tag@example.com"],
            id="plus-address",
        ),
        pytest.param("quiet@example.com", [EVERYONE], id="bcc"),
        pytest.param(
            "lists@example.com",
            ["list@lists.example.org", "Cc: bob@example.org"],
            id="mailing-list",
        ),
    ],
)
def test_each_recorded_case_gives_the_address_and_its_header(address, headers):
    """Every case #532 recorded. Red if To, Cc, or Delivered-To is read, if
    Received outranks Envelope-to, or if one address is listed twice."""
    content = delivered(address, *headers)

    assert found(content) == [(address, "Envelope-to", address == MAILBOX)]


# ----------------------------------------------------------------------------
def test_a_message_a_filter_moved_still_says():
    """The headers survive the move, so the folder must not matter."""
    content = replace(
        delivered(ALIAS, "list@lists.example.org"), folder="INBOX.Lists"
    )

    assert found(content) == [(ALIAS, "Envelope-to", False)]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "envelope",
    [
        pytest.param([], id="none"),
        pytest.param([f"Envelope-to: {ALIAS}, {MAILBOX}"], id="two"),
        pytest.param(
            [f"Envelope-to: {MAILBOX}", f"Envelope-to: {ALIAS}"],
            id="two-headers",
        ),
        pytest.param([f"Envelope-to: {ALIAS}, not one"], id="one-unreadable"),
        pytest.param(["Envelope-to:"], id="empty"),
    ],
)
def test_without_one_envelope_address_the_hosts_received_line_says(envelope):
    """Red if the LMTP line is read (it names the mailbox), or if the first
    of several addresses is taken."""
    content = message(
        DELIVERED, LMTP, *envelope, exim("info@example.com"), OLDER
    )

    assert found(content) == [("info@example.com", "Received", False)]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "received",
    [
        pytest.param([], id="no-received"),
        pytest.param([LMTP], id="only-lmtp"),
        pytest.param([LMTP, exim(None), OLDER], id="host-line-names-nobody"),
        pytest.param([LMTP, "Received: junk", OLDER], id="malformed"),
    ],
)
def test_where_no_header_says_it_is_the_mailboxs_own(received):
    """Red if an older line is read on past the host's own, or if LMTP's is
    taken for an answer: it would be given as Received."""
    content = message(DELIVERED, *received, f"To: {ALIAS}")

    assert found(content) == [(MAILBOX, "", True)]


# ----------------------------------------------------------------------------
def test_two_headers_that_disagree_are_both_given_in_order():
    content = message(LMTP, f"Envelope-to: {ALIAS}", exim("info@example.com"))

    assert found(content) == [
        (ALIAS, "Envelope-to", False),
        ("info@example.com", "Received", False),
    ]


# ----------------------------------------------------------------------------
def test_a_folded_header_is_read_whole():
    content = message(LMTP, f"Envelope-to:\r\n {ALIAS}", exim(ALIAS))

    assert found(content) == [(ALIAS, "Envelope-to", False)]


# ----------------------------------------------------------------------------
def test_an_address_in_another_case_is_the_same_address():
    content = message(LMTP, "Envelope-to: MailBox@Example.COM", exim(MAILBOX))

    assert found(content) == [("MailBox@Example.COM", "Envelope-to", True)]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "planted",
    [
        {"sender": '"a) for eve@example.net; "@shop.example'},
        {"helo": " helo=x for eve@example.net; y"},
        {"sender": '"a) with LMTP ("@shop.example'},
    ],
    ids=["sender", "helo", "posing-as-lmtp"],
)
def test_a_sender_cannot_plant_an_address_in_the_hosts_line(planted):
    """The host's line quotes what the sender's server said. Red if a
    ``for`` is read anywhere but last, or if a second line can pass for the
    LMTP one, which leaves the sender's own line to be read."""
    content = message(LMTP, exim(None, **planted), OLDER)

    assert found(content) == [(MAILBOX, "", True)]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "said",
    [
        {},
        {"helo": " helo=x with LMTP y"},
        {"sender": '"by x with LMTP y"@shop.example'},
    ],
    ids=["plain", "helo", "sender"],
)
def test_a_newest_line_that_is_not_the_lmtp_one_is_read(said):
    """No hand-off line on top. Red if the newest line is dropped whatever
    it is, or for ``with LMTP`` in what the sender's server said: the
    sender's own line would then be read, and the list named."""
    content = message(exim(ALIAS, **said), OLDER)

    assert found(content) == [(ALIAS, "Received", False)]


# ----------------------------------------------------------------------------
def test_an_lmtp_line_with_comments_is_still_the_lmtp_one():
    """Red if the tighter match misses it: the mailbox would be given as
    named by Received."""
    line = LMTP.replace(
        "\r\n\tby mx.example.net",
        (" ([192.0.2.1])\r\n\tby mx.example.net (Dovecot)"),
    )

    assert found(message(line, exim(ALIAS))) == [(ALIAS, "Received", False)]


# ----------------------------------------------------------------------------
def test_a_lone_envelope_to_is_believed_whoever_wrote_it():
    """Pinned, not wished for: nothing tells the host's from the sender's.
    The host's own line is still given, after it."""
    content = message(LMTP, exim(ALIAS), OLDER, "Envelope-to: eve@example.net")

    assert found(content) == [
        ("eve@example.net", "Envelope-to", False),
        (ALIAS, "Received", False),
    ]


# ----------------------------------------------------------------------------
def test_a_name_in_the_header_is_not_kept():
    content = message(LMTP, f"Envelope-to: Your Bank <{ALIAS}>")

    (only,) = sent_to(mxroute(), CONFIG, content)

    assert only == SentTo(Address(ALIAS), "Envelope-to", False)


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_say_gives_the_mailboxs_own():
    session = Session(FAKE, FakeTransport())
    content = delivered(ALIAS, ALIAS)

    assert sent_to(session, CONFIG, content) == (
        SentTo(Address(MAILBOX), "", True),
    )
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_a_user_that_is_no_address_is_never_a_candidate():
    config = Config(user="mailbox")

    assert found(message(LMTP), config) == []
    assert found(delivered(ALIAS, ALIAS), config) == [
        (ALIAS, "Envelope-to", False)
    ]


# ############################################################################
# What the account may send as
# ############################################################################


# ----------------------------------------------------------------------------
def test_each_address_says_what_the_host_documents_of_it():
    """The other domain and the alias are cautions: both are listed. Red if
    a subdomain is taken for the mailbox's domain."""
    config = Config(
        user=MAILBOX,
        send_as=("Sales@Example.com", "me@example.org", "x@sub.example.com"),
    )

    assert send_as_addresses(mxroute(), config) == (
        SendAs(Address(MAILBOX), True, "allowed", REJECTIONS_PAGE, True),
        SendAs(
            Address("Sales@Example.com"),
            False,
            "needs_host_setting",
            ALIAS_PAGE,
            True,
        ),
        SendAs(
            Address("me@example.org"), False, "not_allowed", ALIAS_PAGE, True
        ),
        SendAs(
            Address("x@sub.example.com"),
            False,
            "not_allowed",
            ALIAS_PAGE,
            True,
        ),
    )


# ----------------------------------------------------------------------------
def test_an_address_given_twice_is_listed_once():
    config = Config(
        user=MAILBOX, send_as=(ALIAS, "MAILBOX@example.com", ALIAS.upper())
    )

    listed = send_as_addresses(mxroute(), config)

    assert [item.address.address for item in listed] == [MAILBOX, ALIAS]


# ----------------------------------------------------------------------------
def test_an_address_the_setting_does_not_name_can_be_asked_about():
    """As a front-end does for the address a message was sent to."""
    asked = send_as(mxroute(), CONFIG, Address("me@example.org"))

    assert (asked.own, asked.says) == (False, "not_allowed")
    assert not asked.configured


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("Mailbox@Example.com", True),
        ("sales@example.com", True),
        ("help@example.com", False),
    ],
)
def test_only_the_settings_make_an_address_configured(address, expected):
    config = Config(user=MAILBOX, send_as=(ALIAS.upper(),))

    assert send_as(mxroute(), config, Address(address)).configured is expected


# ----------------------------------------------------------------------------
def test_a_provider_that_documents_nothing_says_so():
    session = Session(FAKE, FakeTransport())
    config = Config(user=MAILBOX, send_as=(ALIAS,))

    assert send_as_addresses(session, config) == (
        SendAs(Address(MAILBOX), True, "undocumented", "", True),
        SendAs(Address(ALIAS), False, "undocumented", "", True),
    )
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_a_user_that_is_no_address_leaves_nothing_to_compare_with():
    """Red if every address is then called another domain's."""
    config = Config(user="mailbox", send_as=(ALIAS,))

    assert send_as_addresses(mxroute(), config) == (
        SendAs(Address(ALIAS), False, "undocumented", "", True),
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "entry", ["sales", f"Sales <{ALIAS}>", f"{ALIAS}\r\nBcc: eve@example.net"]
)
def test_a_setting_that_is_no_bare_address_is_refused(entry):
    config = Config(
        user=MAILBOX,
        send_as=(ALIAS, entry),
        sources={"send_as": Source(ENVIRONMENT, "MAILCTL_SEND_AS")},
    )

    with pytest.raises(
        MailctlError, match=r"plain e-mail address.*from environment"
    ) as refused:
        send_as_addresses(mxroute(), config)

    assert refused.value.code == "setting_invalid"
    assert refused.value.fields == {"setting": "send_as"}
