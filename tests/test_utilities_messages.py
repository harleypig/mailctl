"""Finding and reading messages: ``utilities.messages.list_messages`` and
``utilities.messages.read_message``, over the conftest IMAP double.

Two properties matter beyond "it returns the right data". Reading must
never mark a message read -- the double records every SELECT's mode and
every FETCH's items, and emulates the \\Seen a real server would set, so
each of the two guards is checked on its own. And decoding must never
raise on the malformed, mislabelled mail that real mailboxes hold.
"""

import pytest
from imapclient.response_parser import parse_fetch_response
from utilities_support import Checkpoint, Stopped, checked, criteria, mxroute

from mailctl import MailctlError, utilities
from mailctl.components.imap import structure_has_attachment
from mailctl.criteria import Criteria
from mailctl.engine import Session

# ############################################################################
# Messages
# ############################################################################


# ----------------------------------------------------------------------------
def rfc822(*lines: str, body: str = "") -> bytes:
    """Join header lines and a body into CRLF message bytes."""
    return ("\r\n".join(lines) + "\r\n\r\n" + body).encode("latin-1")


PLAIN = rfc822(
    "From: Boss <boss@example.com>",
    "To: user@example.com",
    "Subject: =?utf-8?q?Caf=C3=A9_plans?=",
    "Date: Tue, 3 Feb 2026 04:05:06 +0000",
    "Content-Type: text/plain; charset=utf-8",
    body="Lunch at noon.\r\nBring the report.\r\n",
)

HTML_ONLY = rfc822(
    "From: News <news@example.com>",
    "Subject: Weekly",
    "Content-Type: text/html; charset=utf-8",
    body="<html><head><style>p {color: red}</style></head><body>"
    "<h1>Headline</h1><p>First &amp; best</p>"
    "<script>alert('x')</script><p>Second</p></body></html>",
)

MULTIPART = rfc822(
    "From: Sender <sender@example.com>",
    "Subject: Report attached",
    "MIME-Version: 1.0",
    'Content-Type: multipart/mixed; boundary="outer"',
    body="--outer\r\n"
    'Content-Type: multipart/alternative; boundary="alt"\r\n'
    "\r\n"
    "--alt\r\n"
    "Content-Type: text/plain; charset=utf-8\r\n"
    "\r\n"
    "Plain version.\r\n"
    "--alt\r\n"
    "Content-Type: text/html; charset=utf-8\r\n"
    "\r\n"
    "<p>HTML version.</p>\r\n"
    "--alt--\r\n"
    "--outer\r\n"
    "Content-Type: application/pdf\r\n"
    'Content-Disposition: attachment; filename="report.pdf"\r\n'
    "Content-Transfer-Encoding: base64\r\n"
    "\r\n"
    "JVBERi0xLjQK\r\n"
    "--outer\r\n"
    "Content-Type: message/rfc822\r\n"
    "\r\n"
    "From: inner@example.com\r\n"
    "Subject: Forwarded\r\n"
    "\r\n"
    "Inner body that is not this message's text.\r\n"
    "--outer--\r\n",
)

LATIN1 = rfc822(
    "From: pierre@example.fr",
    "Subject: Menu",
    "Content-Type: text/plain; charset=iso-8859-1",
    body="Caf\xe9 cr\xe8me\r\n",
)

BOGUS_CHARSET = rfc822(
    "From: odd@example.com",
    "Subject: Odd",
    "Content-Type: text/plain; charset=x-no-such-charset",
    body="Caf\xe9\r\n",
)

# A charset name no codec lookup can even attempt: str.decode raises
# ValueError for the NUL, not LookupError.
NUL_CHARSET = rfc822(
    "From: odd@example.com",
    "Subject: nul",
    'Content-Type: text/plain; charset="utf\x00x"',
    body="body\r\n",
)


# ----------------------------------------------------------------------------
def with_attachment(*headers: str) -> bytes:
    """A text body and one part carrying ``headers``, octet-stream unless
    they give a Content-Type of their own."""
    if not any(line.startswith("Content-Type:") for line in headers):
        headers = ("Content-Type: application/octet-stream", *headers)

    part = "\r\n".join(headers)

    return rfc822(
        "From: a@example.com",
        "Subject: s",
        "MIME-Version: 1.0",
        'Content-Type: multipart/mixed; boundary="b"',
        body="--b\r\nContent-Type: text/plain\r\n\r\nhi\r\n"
        f"--b\r\n{part}\r\n\r\nzz\r\n--b--\r\n",
    )


EIGHT_BIT_HEADER = rfc822(
    "From: Jos\xe9 <jose@example.com>",
    "Subject: raw 8-bit",
    body="hi\r\n",
)

# ############################################################################
# Fixtures and helpers
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def sessions(imap_session) -> Session:
    return mxroute(imap=imap_session)


# ----------------------------------------------------------------------------
def seen_setting(item: str) -> bool:
    """Whether a FETCH item sets \\Seen outside a read-only folder."""
    item = item.upper()

    return item.startswith("BODY[") or item in ("RFC822", "RFC822.TEXT")


# ----------------------------------------------------------------------------
def assert_left_unread(fake) -> None:
    """Both guards against marking mail read, checked independently."""
    selects = [call for call in fake.calls if call[0] == "select_folder"]

    assert selects, "nothing was selected -- the check read nothing"
    assert all(readonly for _, _, readonly in selects)

    items = [item for _, parts in fake.fetches for item in parts]

    assert items, "nothing was fetched -- the check read nothing"
    assert not [item for item in items if seen_setting(item)]

    assert fake.marked_seen == set()


# ----------------------------------------------------------------------------
def structure(text: bytes):
    """Parse a BODYSTRUCTURE the way IMAPClient hands it over."""
    parsed = parse_fetch_response([b"1 (UID 1 BODYSTRUCTURE " + text + b")"])

    return parsed[1][b"BODYSTRUCTURE"]


PLAIN_STRUCTURE = (
    b'("text" "plain" ("charset" "utf-8") NIL NIL "7bit" 12 1 NIL NIL NIL NIL)'
)
PDF_PART = (
    b'("application" "pdf" ("name" "a.pdf") NIL NIL "base64" 100 NIL '
    b'("attachment" ("filename" "a.pdf")) NIL NIL)'
)

# ############################################################################
# list_messages
# ############################################################################


# ----------------------------------------------------------------------------
def test_listing_is_newest_first_and_capped(sessions, fake_imap):
    fake_imap.messages = dict.fromkeys(range(1, 6), PLAIN)

    listing = utilities.messages.list_messages(sessions, "INBOX", limit=3)

    assert [message.uid for message in listing.messages] == [5, 4, 3]
    assert listing.more is True
    assert listing.folder == "INBOX"


# ----------------------------------------------------------------------------
def test_previews_are_read_for_the_listed_messages_alone(sessions, fake_imap):
    """One more FETCH, of the listed UIDs only and with .PEEK forms, so
    nothing is marked read; without ``previews`` none, and empty lines.
    Red if every candidate is read, or a preview is fetched unasked."""
    fake_imap.messages = dict.fromkeys(range(1, 6), PLAIN)

    plain = utilities.messages.list_messages(sessions, "INBOX", limit=2)
    fetches = len(fake_imap.fetches)

    assert {message.preview for message in plain.messages} == {""}

    listing = utilities.messages.list_messages(
        sessions, "INBOX", limit=2, previews=True
    )
    uids, parts = fake_imap.fetches[-1]

    assert len(fake_imap.fetches) == fetches * 2 + 1
    assert uids == (5, 4)
    assert all(".PEEK[" in part for part in parts)
    assert not fake_imap.marked_seen
    assert {message.preview for message in listing.messages} != {""}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("opening", "line"),
    [
        pytest.param(
            rfc822("Subject: x", body="\r\n\r\n  Hello   there \r\nmore"),
            "Hello there",
            id="plain-after-blank-lines",
        ),
        pytest.param(
            rfc822(
                "Subject: x",
                'Content-Type: multipart/alternative; boundary="b"',
                body="--b\r\nContent-Type: text/plain\r\n\r\nFirst\r\n"
                "--b\r\nContent-Type: text/html\r\n\r\n<p>Other</p>\r\n",
            ),
            "First",
            id="multipart-cut-before-its-end",
        ),
        pytest.param(
            rfc822(
                "Subject: x",
                "Content-Type: text/plain",
                "Content-Transfer-Encoding: base64",
                body="SGVsbG8gd29y",
            ),
            "Hello wor",
            id="base64-cut-short",
        ),
        pytest.param(rfc822("Subject: x"), "", id="no-text"),
        pytest.param(b"", "", id="nothing-fetched"),
    ],
)
def test_the_opening_line_is_the_first_line_of_text(opening, line):
    """Red if a blank line, a MIME boundary, or a cut-off part is read as
    the opening, or a cut-off message raises."""
    assert utilities.messages.opening_line(opening) == line


# ----------------------------------------------------------------------------
def test_a_listing_that_fits_the_limit_has_no_more(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN, 2: PLAIN}

    listing = utilities.messages.list_messages(sessions, "INBOX", limit=2)

    assert [message.uid for message in listing.messages] == [2, 1]
    assert listing.more is False


# ----------------------------------------------------------------------------
def test_limit_none_lists_everything(sessions, fake_imap):
    fake_imap.messages = dict.fromkeys(range(1, 31), PLAIN)

    listing = utilities.messages.list_messages(sessions, "INBOX", limit=None)

    assert len(listing.messages) == 30
    assert listing.more is False


# ----------------------------------------------------------------------------
def test_summaries_carry_size_flags_and_attachments(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN, 2: MULTIPART}
    fake_imap.flags = {1: (b"\\Seen", b"\\Flagged")}
    fake_imap.structures = {
        1: structure(PLAIN_STRUCTURE),
        2: structure(b"(" + PLAIN_STRUCTURE + PDF_PART + b' "mixed")'),
    }

    listing = utilities.messages.list_messages(sessions, "INBOX")
    by_uid = {message.uid: message for message in listing.messages}

    assert by_uid[1].flags == ("\\Seen", "\\Flagged")
    assert by_uid[1].size == len(PLAIN)
    assert by_uid[1].has_attachments is False
    assert by_uid[1].subject == "Café plans"
    assert by_uid[1].sender == "Boss <boss@example.com>"
    assert by_uid[2].has_attachments is True
    assert by_uid[2].flags == ()


# ----------------------------------------------------------------------------
def test_criteria_are_rechecked_against_the_headers(sessions, fake_imap):
    """The double's SEARCH returns everything; only the re-check narrows."""
    fake_imap.messages = {1: PLAIN, 2: HTML_ONLY, 3: LATIN1}
    criteria = Criteria()
    criteria.add("From", "news@example.com")

    listing = utilities.messages.list_messages(
        sessions, "INBOX", criteria=criteria
    )

    assert [message.uid for message in listing.messages] == [2]
    assert ("search", [["FROM", "news@example.com"]]) in fake_imap.calls


# ----------------------------------------------------------------------------
def test_one_undecodable_subject_does_not_break_the_listing(
    sessions, fake_imap
):
    fake_imap.messages = {
        1: PLAIN,
        2: rfc822("From: a@example.com", "Subject: =?utf-8?b?G=?=", body="x"),
    }

    listing = utilities.messages.list_messages(sessions, "INBOX")

    assert [message.subject for message in listing.messages] == [
        "=?utf-8?b?G=?=",
        "Café plans",
    ]


# ----------------------------------------------------------------------------
def test_a_raw_query_is_passed_through(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN}

    utilities.messages.list_messages(sessions, "INBOX", raw="UNSEEN")

    assert ("search", "UNSEEN") in fake_imap.calls


# ----------------------------------------------------------------------------
def test_empty_criteria_list_everything(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN, 2: PLAIN}

    listing = utilities.messages.list_messages(
        sessions, "INBOX", criteria=Criteria()
    )

    assert len(listing.messages) == 2
    assert ("search", "ALL") in fake_imap.calls


# ----------------------------------------------------------------------------
def test_criteria_and_a_raw_query_are_refused_together(sessions):
    criteria = Criteria()
    criteria.add("From", "x@example.com")

    with pytest.raises(MailctlError, match="not both"):
        utilities.messages.list_messages(
            sessions, criteria=criteria, raw="ALL"
        )


# ----------------------------------------------------------------------------
def test_a_limit_below_one_is_refused(sessions):
    with pytest.raises(MailctlError, match="at least 1"):
        utilities.messages.list_messages(sessions, limit=0)


# ----------------------------------------------------------------------------
def test_the_folder_is_normalized(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN}

    listing = utilities.messages.list_messages(sessions, "Lists")

    assert listing.folder == "INBOX.Lists"
    assert ("select_folder", "INBOX.Lists", True) in fake_imap.calls


# ----------------------------------------------------------------------------
def test_listing_leaves_mail_unread(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN, 2: MULTIPART}

    utilities.messages.list_messages(sessions, "INBOX")

    assert_left_unread(fake_imap)


# ----------------------------------------------------------------------------
def test_a_uid_expunged_between_search_and_fetch_is_skipped(
    sessions, fake_imap, monkeypatch
):
    fake_imap.messages = {1: PLAIN, 2: PLAIN}
    monkeypatch.setattr(fake_imap, "search", lambda key: [1, 2, 3])

    listing = utilities.messages.list_messages(sessions, "INBOX")

    assert [message.uid for message in listing.messages] == [2, 1]


# ############################################################################
# read_message
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_plain_message_is_decoded(sessions, fake_imap):
    fake_imap.messages = {7: PLAIN}
    fake_imap.flags = {7: (b"\\Answered",)}

    content = utilities.messages.read_message(sessions, "INBOX", 7)

    assert content.uid == 7
    assert content.header("subject") == "Café plans"
    assert content.header("From") == "Boss <boss@example.com>"
    assert content.header("Cc") == ""
    assert content.body == "Lunch at noon.\nBring the report.\n"
    assert content.body_from_html is False
    assert content.attachments == []
    assert content.flags == ("\\Answered",)
    assert content.source == PLAIN
    assert content.size == len(PLAIN)


# ----------------------------------------------------------------------------
def test_a_missing_uid_names_the_uid_and_folder(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN}

    with pytest.raises(MailctlError) as caught:
        utilities.messages.read_message(sessions, "INBOX", 99)

    assert str(caught.value) == "no message with uid 99 in 'INBOX'"
    assert caught.value.code == "no_such_message"
    assert dict(caught.value.fields) == {"folder": "INBOX", "uids": [99]}
    assert [call[0] for call in fake_imap.calls].count("fetch") == 1


# ----------------------------------------------------------------------------
def test_a_uid_below_one_is_refused(sessions):
    with pytest.raises(MailctlError, match="start at 1"):
        utilities.messages.read_message(sessions, "INBOX", 0)


# ----------------------------------------------------------------------------
def test_reading_leaves_the_message_unread(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN}

    utilities.messages.read_message(sessions, "INBOX", 1)

    assert_left_unread(fake_imap)


# ----------------------------------------------------------------------------
def test_html_only_mail_is_converted_and_flagged(sessions, fake_imap):
    fake_imap.messages = {1: HTML_ONLY}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert content.body_from_html is True
    assert content.body == "Headline\n\nFirst & best\n\nSecond"
    assert "<" not in content.body
    assert "alert" not in content.body
    assert "color" not in content.body


# ----------------------------------------------------------------------------
def test_multipart_prefers_plain_and_lists_attachments(sessions, fake_imap):
    fake_imap.messages = {1: MULTIPART}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert content.body == "Plain version."
    assert content.body_from_html is False
    assert "Inner body" not in content.body

    kinds = [(item.name, item.content_type) for item in content.attachments]

    assert kinds == [
        ("report.pdf", "application/pdf"),
        ("", "message/rfc822"),
    ]
    assert content.attachments[0].size == len(b"%PDF-1.4\n")
    assert content.attachments[1].size > 0


# ----------------------------------------------------------------------------
def test_a_declared_legacy_charset_decodes(sessions, fake_imap):
    fake_imap.messages = {1: LATIN1}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert content.body == "Café crème\n"


# ----------------------------------------------------------------------------
def test_an_unknown_charset_falls_back_without_raising(sessions, fake_imap):
    fake_imap.messages = {1: BOGUS_CHARSET}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert content.body == "Caf�\n"


# ----------------------------------------------------------------------------
def test_a_charset_with_a_nul_falls_back_without_raising(sessions, fake_imap):
    fake_imap.messages = {1: NUL_CHARSET}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert content.body == "body\n"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "header",
    [
        # Before 3.13 the stdlib raises TypeError on both of these; from
        # 3.13 it reads the first as "a" and the second as "bc".
        "Content-Disposition: attachment; filename*0*=utf-8''a; "
        "filename*=utf-8''b",
        "Content-Disposition: attachment; filename*=utf-8''b; filename*1=c",
        "Content-Disposition: attachment; filename=b; filename*0=a",
        # No filename, so the Content-Type's name is the one read.
        "Content-Type: application/octet-stream; name*0=a; name=b",
    ],
)
def test_a_name_given_whole_and_in_sections_is_unnamed(
    sessions, fake_imap, header
):
    """Red if a name RFC 2231 gives two values for is shown as either."""
    fake_imap.messages = {1: with_attachment(header)}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert content.body == "hi"
    assert [(a.name, a.content_type) for a in content.attachments] == [
        ("", "application/octet-stream")
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "name"),
    [
        (
            "Content-Disposition: attachment; filename*0*=utf-8''a%C3%A9; "
            "filename*1=b",
            "a\xe9b",
        ),
        ("Content-Disposition: attachment; filename*=utf-8''b", "b"),
        # The look-alike sits inside a quoted value, so is not a parameter.
        (
            'Content-Disposition: attachment; filename="x; filename*0=y"',
            "x; filename*0=y",
        ),
        # A good filename wins over a mixed name, as the stdlib reads it.
        (
            (
                "Content-Disposition: attachment; filename=f",
                "Content-Type: application/octet-stream; name*0=a; name=b",
            ),
            "f",
        ),
    ],
)
def test_a_name_in_one_form_is_read(sessions, fake_imap, header, name):
    """Red if a well-formed name, whole or in sections, is lost."""
    headers = header if isinstance(header, tuple) else (header,)
    fake_imap.messages = {1: with_attachment(*headers)}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    assert [a.name for a in content.attachments] == [name]


# ----------------------------------------------------------------------------
def test_an_undecodable_8bit_header_is_still_printable(sessions, fake_imap):
    """Lone surrogates would raise in whichever front-end printed them."""
    fake_imap.messages = {1: EIGHT_BIT_HEADER}

    content = utilities.messages.read_message(sessions, "INBOX", 1)

    sender = content.header("From")
    sender.encode("utf-8")

    assert sender == "Jos� <jose@example.com>"


# ----------------------------------------------------------------------------
def test_a_raw_utf8_header_reads_as_its_text(sessions, fake_imap):
    """RFC 6532 mail is shown as sent, in the listing and the view (#97)."""
    fake_imap.messages = {
        1: "From: zoë@exemple.fr\r\nSubject: café\r\n\r\nhi\r\n".encode()
    }

    content = utilities.messages.read_message(sessions, "INBOX", 1)
    listing = utilities.messages.list_messages(sessions, "INBOX", limit=1)

    assert content.header("From") == "zoë@exemple.fr"
    assert content.header("Subject") == "café"
    assert listing.messages[0].sender == "zoë@exemple.fr"


# ----------------------------------------------------------------------------
def test_a_folded_header_is_unfolded():
    source = rfc822("Subject: one\r\n two", body="x")

    assert (
        utilities.messages.parse_message(source).header("Subject") == "one two"
    )


# ----------------------------------------------------------------------------
def test_the_message_folder_is_normalized(sessions, fake_imap):
    fake_imap.messages = {1: PLAIN}

    content = utilities.messages.read_message(sessions, "Lists", 1)

    assert content.folder == "INBOX.Lists"


# ############################################################################
# structure_has_attachment
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(PLAIN_STRUCTURE, False, id="plain"),
        pytest.param(
            b"(" + PLAIN_STRUCTURE + PDF_PART + b' "mixed")',
            True,
            id="mixed-with-pdf",
        ),
        pytest.param(
            b"("
            + PLAIN_STRUCTURE
            + b'("text" "html" ("charset" "utf-8") NIL NIL "7bit" 20 1 '
            b'NIL NIL NIL NIL) "alternative")',
            False,
            id="alternative",
        ),
        pytest.param(
            b'("text" "plain" ("charset" "utf-8") NIL NIL "7bit" 12 1 '
            b'NIL ("inline" ("filename" "notes.txt")) NIL NIL)',
            True,
            id="text-with-filename",
        ),
        pytest.param(
            b'("image" "png" NIL "<id>" NIL "base64" 40 NIL NIL NIL NIL)',
            True,
            id="image",
        ),
    ],
)
def test_attachments_are_read_from_the_structure(text, expected):
    assert structure_has_attachment(structure(text)) is expected


# ----------------------------------------------------------------------------
def test_no_structure_means_no_attachment():
    assert structure_has_attachment(None) is False


# ############################################################################
# Sorting a listing (#159)
# ############################################################################

# Where the server sorts (SORT advertised) and where the utility does.
PATHS = pytest.mark.parametrize("server", [True, False], ids=["sort", "local"])


# ----------------------------------------------------------------------------
def sized(uid: int, size: int, sender: str = "a@example.com") -> bytes:
    """A message of exactly ``size`` bytes, its UID in the subject."""
    head = rfc822(f"From: {sender}", f"Subject: {uid}")

    return head + b"x" * (size - len(head))


# ----------------------------------------------------------------------------
def dated(date: str | None) -> bytes:
    """A message with the given Date header, or none."""
    lines = ["From: a@example.com", "Subject: dated"]

    if date is not None:
        lines.append(f"Date: {date}")

    return rfc822(*lines)


# ----------------------------------------------------------------------------
def by(key: str, reverse: bool = False) -> utilities.messages.SortOrder:
    return utilities.messages.SortOrder(key, reverse)


# ----------------------------------------------------------------------------
def uids_of(listing) -> list[int]:
    return [message.uid for message in listing.messages]


# ----------------------------------------------------------------------------
@PATHS
def test_the_limit_is_taken_after_sorting(sessions, fake_imap, server):
    """The N largest, not the largest of the N newest. Red if the limit
    were applied to the newest candidates before ordering them."""
    if server:
        fake_imap.caps.add("SORT")

    fake_imap.messages = {1: sized(1, 900), 2: sized(2, 100), 3: sized(3, 500)}
    fake_imap.messages |= {uid: sized(uid, 200) for uid in range(4, 9)}

    listing = utilities.messages.list_messages(
        sessions, "INBOX", limit=2, order=by("size", reverse=True)
    )

    assert uids_of(listing) == [1, 3]
    assert [message.size for message in listing.messages] == [900, 500]
    assert listing.more is True
    assert listing.order == by("size", reverse=True)


# ----------------------------------------------------------------------------
def test_a_sorting_server_is_asked_and_only_the_first_are_fetched(
    sessions, fake_imap
):
    """One UID SORT, then a FETCH of just what is shown; no SEARCH."""
    fake_imap.caps.add("SORT")
    fake_imap.messages = {uid: sized(uid, 100 + uid) for uid in range(1, 9)}

    utilities.messages.list_messages(
        sessions, "INBOX", limit=3, order=by("size", reverse=True)
    )

    assert ("sort", ("REVERSE", "SIZE"), "ALL", "UTF-8") in fake_imap.calls
    assert "search" not in fake_imap.names()
    assert [uids for uids, _ in fake_imap.fetches] == [(8, 7, 6)]


# ----------------------------------------------------------------------------
def test_without_sort_every_candidate_is_fetched_a_page_at_a_time(
    sessions, fake_imap
):
    """The local sort needs every size: one FETCH per page, never one per
    message, and no SORT is sent to a server that does not offer it."""
    page = utilities.messages.LIST_PAGE
    fake_imap.messages = {
        uid: sized(uid, 100 + uid % 7) for uid in range(1, page + 11)
    }

    listing = utilities.messages.list_messages(
        sessions, "INBOX", limit=1, order=by("size", reverse=True)
    )

    assert "sort" not in fake_imap.names()
    assert [len(uids) for uids, _ in fake_imap.fetches] == [page, 10]
    assert listing.messages[0].size == 106
    assert listing.more is True


# ----------------------------------------------------------------------------
@PATHS
def test_the_recheck_keeps_the_sort_order(sessions, fake_imap, server):
    """Criteria narrow the sorted candidates without reordering them: the
    non-matches fall between matches in size order and are dropped."""
    if server:
        fake_imap.caps.add("SORT")

    news = "news@example.com"
    fake_imap.messages = {
        1: sized(1, 400, news),
        2: sized(2, 300),
        3: sized(3, 200, news),
        4: sized(4, 500),
        5: sized(5, 600, news),
    }
    criteria = Criteria()
    criteria.add("From", news)

    listing = utilities.messages.list_messages(
        sessions, "INBOX", criteria=criteria, order=by("size")
    )

    assert uids_of(listing) == [3, 1, 5]


# ----------------------------------------------------------------------------
@PATHS
def test_ties_keep_uid_order_either_way(sessions, fake_imap, server):
    """RFC 5256: equal keys stay in mailbox order, reversed or not, so the
    server and the local sort list the same thing."""
    if server:
        fake_imap.caps.add("SORT")

    fake_imap.messages = {
        1: sized(1, 300),
        2: sized(2, 300),
        3: sized(3, 100),
        4: sized(4, 300),
    }

    ascending = utilities.messages.list_messages(
        sessions, "INBOX", order=by("size")
    )
    descending = utilities.messages.list_messages(
        sessions, "INBOX", order=by("size", reverse=True)
    )

    assert uids_of(ascending) == [3, 1, 2, 4]
    assert uids_of(descending) == [1, 2, 4, 3]


# ----------------------------------------------------------------------------
def test_sent_is_the_date_header_in_utc_then_the_arrival_time(
    sessions, fake_imap
):
    """Locally, as RFC 5256's DATE: zones are compared in UTC, a date with
    no zone (-0000) is UTC, and a missing or unreadable Date falls back
    to INTERNALDATE, which the double reports as 2026-02-03."""
    fake_imap.messages = {
        1: dated("Mon, 1 Jun 2026 10:00:00 +0500"),
        2: dated("Mon, 1 Jun 2026 06:00:00 +0000"),
        3: dated(None),
        4: dated("not a date"),
        5: dated("Fri, 1 Jan 2027 00:00:00 -0000"),
        6: dated("Wed, 1 Jan 2025 00:00:00 +0000"),
    }

    listing = utilities.messages.list_messages(
        sessions, "INBOX", order=by("sent")
    )

    assert uids_of(listing) == [6, 3, 4, 1, 2, 5]


# ----------------------------------------------------------------------------
def test_received_is_the_arrival_time_not_the_date_header(sessions, fake_imap):
    """Every message arrived at the double's one INTERNALDATE, so however
    their Date headers differ, received order is UID order."""
    fake_imap.messages = {
        1: dated("Fri, 1 Jan 2027 00:00:00 +0000"),
        2: dated("Wed, 1 Jan 2025 00:00:00 +0000"),
    }

    listing = utilities.messages.list_messages(
        sessions, "INBOX", order=by("received")
    )

    assert uids_of(listing) == [1, 2]


# ----------------------------------------------------------------------------
def test_a_raw_query_is_sorted_by_the_server_as_given(sessions, fake_imap):
    fake_imap.caps.add("SORT")
    fake_imap.messages = {1: sized(1, 200), 2: sized(2, 100)}

    listing = utilities.messages.list_messages(
        sessions, "INBOX", raw="UNSEEN", order=by("size")
    )

    assert uids_of(listing) == [2, 1]
    assert ("sort", ("SIZE",), "UNSEEN", "UTF-8") in fake_imap.calls


# ----------------------------------------------------------------------------
def test_an_unknown_sort_key_is_refused_naming_the_known_ones(sessions):
    with pytest.raises(MailctlError, match="size, sent, received"):
        utilities.messages.list_messages(sessions, "INBOX", order=by("from"))


# ############################################################################
# Stopped part-way
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_listing_stopped_at_its_checkpoint_fetches_no_further_page(
    sessions, fake_imap
):
    """Each page is its own exchange, so a front-end's cancel lands between
    pages. Three messages the re-check drops, a page of one each: the
    folder list, the search, and the first page go, and the second page
    is stopped. Red if a stopped listing reads another page."""
    fake_imap.messages = {
        uid: f"From: a{uid}@example.com\r\n\r\nbody\r\n".encode()
        for uid in (1, 2, 3)
    }
    checkpoint = Checkpoint(allowed=3)

    with pytest.raises(Stopped):
        utilities.messages.list_messages(
            checked(sessions, checkpoint),
            "INBOX",
            criteria=criteria("From", "nobody@example.invalid"),
            limit=1,
        )

    assert len(fake_imap.fetches) == 1
    assert checkpoint.asked == [False] * 4


# ############################################################################
# html_to_text: an HTML-only body made readable (#584)
# ############################################################################


# ----------------------------------------------------------------------------
def test_html_table_rows_are_one_line_each():
    """Break: put each cell on its own line and this goes red."""
    markup = (
        "<table><tr><td>Item</td><td>Price</td></tr>"
        "<tr><td>Tea</td><td>3</td></tr></table>"
    )

    assert utilities.messages.html_to_text(markup) == "Item  Price\nTea  3"


# ----------------------------------------------------------------------------
def test_html_links_keep_their_addresses_numbered_at_the_end():
    """A link's text, then its number; one whose text is its address is
    written once. Break: drop the href and this goes red."""
    markup = (
        '<p><a href="https://track.example/1">Track it</a> or '
        '<a href="https://help.example">https://help.example</a> or '
        '<a href="https://track.example/1">again</a></p>'
    )

    assert utilities.messages.html_to_text(markup) == (
        "Track it [1] or https://help.example or again [1]\n\n"
        "[1] https://track.example/1"
    )


# ----------------------------------------------------------------------------
def test_html_images_show_their_alt_text_and_nothing_else():
    markup = (
        '<p><img src="logo.png" alt="Acme logo"><img src="pixel.gif">Hi</p>'
    )

    assert utilities.messages.html_to_text(markup) == "[image: Acme logo]Hi"


# ----------------------------------------------------------------------------
def test_html_lists_are_marked():
    markup = (
        "<ul><li>one</li><li>two</li></ul>"
        "<ol><li>first</li><li>second</li></ol>"
    )

    assert (
        utilities.messages.html_to_text(markup)
        == "- one\n- two\n\n1. first\n2. second"
    )


# ----------------------------------------------------------------------------
def test_html_hidden_and_invisible_text_is_left_out():
    """Preview text hidden by style, and zero-width filler, are not
    shown. Break: pass either through and this goes red."""
    markup = (
        '<div style="display: none; max-height: 0">Preview <b>text</b>'
        "<br>\u200b\u200c\u00ad</div><p>Hel\u200blo\ufeff</p>"
    )

    assert utilities.messages.html_to_text(markup) == "Hello"
