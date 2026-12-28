"""The existing-mail pass and deriving a rule from a message, driven as a
front-end would drive them.

No argparse and no stdout here: every test builds plain inputs, calls
the utility, and asserts on what comes back and on what the fakes were
asked to do.

The Sieve side is a session-level fake (``FakeSieveSession``); the IMAP
side is the real ``ImapSession`` over the ``FakeIMAPClient`` double from
conftest, so folder normalization and planning run for real.
"""

import email
import email.message
from dataclasses import replace

import pytest
from imapclient.exceptions import IMAPClientError
from utilities_support import Checkpoint, Stopped, checked, criteria

from mailctl import MailctlError, utilities
from mailctl.criteria import Criteria
from mailctl.providers.base import FetchedMessage, MessageSummary
from mailctl.providers.mxroute import MxrouteDialect
from mailctl.utilities.rules import (
    ActionSpec,
)

# ############################################################################
# Fakes and helpers
# ############################################################################


# ----------------------------------------------------------------------------
def headers(**fields) -> email.message.Message:
    text = "".join(
        f"{name.replace('_', '-')}: {value}\r\n"
        for name, value in fields.items()
    )

    return email.message_from_string(text + "\r\n")


# ----------------------------------------------------------------------------
def raw_message(sender: str, subject: str) -> bytes:
    return (
        f"From: Someone <{sender}>\r\nSubject: {subject}\r\n"
        f"Date: Tue, 3 Feb 2026 04:05:06 +0000\r\n\r\n"
    ).encode()


# ############################################################################
# The existing-mail pass
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def mailbox(fake_imap):
    fake_imap.messages = {
        1: raw_message("noreply@github.com", "PR opened"),
        2: raw_message("noreply@github.com", "Issue closed"),
        3: raw_message("friend@example.com", "Lunch"),
    }

    return fake_imap


# ----------------------------------------------------------------------------
def test_planning_the_mail_pass_is_read_only(sessions, mailbox):
    plan = utilities.mail.plan_mail(
        sessions, criteria(), ActionSpec(), "INBOX", "INBOX.Lists"
    )

    assert plan.uids == [1, 2]
    assert plan.moves
    assert ("select_folder", "INBOX", True) in mailbox.calls
    assert "move" not in mailbox.names()


# ----------------------------------------------------------------------------
def test_the_recheck_keeps_only_the_candidates_the_rule_matches():
    """The host's search is coarse; the utility decides (ADR 0007).

    Both candidates contain the address, as a substring search would find
    them, but only one is it exactly under ``--compare is``.
    """
    rule = Criteria(compare="is")
    rule.add("from", "a@example.com")
    candidates = [
        FetchedMessage(
            headers(From=sender),
            MessageSummary(uid, "", sender, "", "INBOX"),
        )
        for uid, sender in ((1, "xa@example.com"), (2, "a@example.com"))
    ]

    kept = utilities.mail.recheck(rule, candidates)

    assert [summary.uid for summary in kept] == [2]


# ----------------------------------------------------------------------------
def test_the_recheck_reads_decoded_and_raw_header_forms():
    """Sieve compares the decoded value; the literal encoded text still
    finds its message."""
    values = utilities.mail.header_values(
        headers(Subject="=?utf-8?q?caf=C3=A9?=")
    )

    assert values["SUBJECT"] == ["café", "=?utf-8?q?caf=C3=A9?="]


# ----------------------------------------------------------------------------
def test_an_approved_plan_is_executed(sessions, mailbox):
    plan = utilities.mail.plan_mail(
        sessions, criteria(), ActionSpec(), "INBOX", "INBOX.Lists"
    )

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert result.moved == 2
    assert ("move", (1, 2), "INBOX.Lists") in mailbox.calls


# ----------------------------------------------------------------------------
def test_keep_with_a_folder_copies_rather_than_moves(sessions, mailbox):
    """``fileinto "X"; keep;`` files a copy and leaves the original (#188).

    Red if the pass ignores ``keep`` and moves, or expunges after copying.
    """
    plan = utilities.mail.plan_mail(
        sessions,
        criteria(),
        ActionSpec(fileinto="Lists", keep=True),
        "INBOX",
        "INBOX.Lists",
    )

    assert plan.copies
    assert not plan.moves

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert result.copied == 2
    assert result.moved == 0
    assert ("copy", (1, 2), "INBOX.Lists") in mailbox.calls
    assert not {"move", "expunge", "uid_expunge"} & set(mailbox.names())
    assert not any(
        call[0] == "add_flags" and b"\\Deleted" in call[2]
        for call in mailbox.calls
    )


# ----------------------------------------------------------------------------
def test_a_kept_copy_carries_the_flags_added_first(sessions, mailbox):
    """``addflag`` reaches what a rule files and what it keeps, so the
    originals are flagged before the copy is made. Red if the copy goes
    first, and the copies lack the flag."""
    plan = utilities.mail.plan_mail(
        sessions,
        criteria(),
        ActionSpec(fileinto="Lists", keep=True, flags=("\\Seen",)),
        "INBOX",
        "INBOX.Lists",
    )

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert (result.flagged, result.copied, result.moved) == (2, 2, 0)
    assert [
        name for name in mailbox.names() if name in ("add_flags", "copy")
    ] == [
        "add_flags",
        "copy",
    ]


# ----------------------------------------------------------------------------
def test_discard_with_keep_neither_deletes_nor_files(sessions, mailbox):
    """``discard; keep;`` leaves the message where it is (RFC 5228 section
    4.4), and a discarding rule writes no ``fileinto``. Red if keep is lost
    under discard, which deletes, or if the folder survives, which files."""
    plan = utilities.mail.plan_mail(
        sessions,
        criteria(),
        ActionSpec(fileinto="Lists", discard=True, keep=True, flags=("x",)),
        "INBOX",
        "INBOX.Lists",
    )

    assert not plan.discard
    assert not plan.moves
    assert not plan.copies

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert (result.flagged, result.deleted, result.copied) == (2, 0, 0)
    assert not {"copy", "move", "expunge", "uid_expunge"} & set(
        mailbox.names()
    )


# ----------------------------------------------------------------------------
def test_discard_without_keep_still_deletes(sessions, mailbox):
    plan = utilities.mail.plan_mail(
        sessions, criteria(), ActionSpec(discard=True), "INBOX", ""
    )

    assert plan.discard
    assert utilities.mail.execute_mail(sessions, plan, 2).deleted == 2


# ----------------------------------------------------------------------------
def identified(sender: str, subject: str, message_id: str) -> bytes:
    return raw_message(sender, subject).replace(
        b"\r\n\r\n", f"\r\nMessage-ID: <{message_id}>\r\n\r\n".encode()
    )


# ----------------------------------------------------------------------------
@pytest.fixture
def rerun(fake_imap):
    """The inbox a second ``apply --move-to Lists --keep`` finds: the
    Lists folder already holds a copy of the first match."""
    fake_imap.messages = {
        1: identified("noreply@github.com", "PR opened", "1@gh"),
        2: identified("noreply@github.com", "Issue closed", "2@gh"),
        3: raw_message("friend@example.com", "Lunch"),
    }
    fake_imap.folder_messages = {
        "INBOX.Lists": {
            9: identified("noreply@github.com", "PR opened", "1@gh"),
        },
    }

    return fake_imap


# ----------------------------------------------------------------------------
def plan_copy(sessions, spec=None, rule=None):
    return utilities.mail.plan_mail(
        sessions,
        rule or criteria(),
        spec or ActionSpec(fileinto="Lists", keep=True),
        "INBOX",
        "INBOX.Lists",
    )


# ----------------------------------------------------------------------------
def test_a_second_copying_run_copies_only_what_the_folder_lacks(
    sessions, rerun
):
    """Re-running ``apply --keep`` duplicated every copy (#192). Red if
    the plan ignores what the destination holds: the copy then sends both
    UIDs again."""
    plan = plan_copy(sessions)

    assert plan.held == (1,)
    assert plan.copy_uids == [2]

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert result.copied == 1
    assert [call for call in rerun.calls if call[0] == "copy"] == [
        ("copy", (2,), "INBOX.Lists")
    ]


# ----------------------------------------------------------------------------
def test_the_destination_is_only_read_while_planning(sessions, rerun):
    """The check is part of the read-only plan. Red if it selects the
    destination read-write or writes anything."""
    plan_copy(sessions)

    assert ("select_folder", "INBOX.Lists", True) in rerun.calls
    assert ("select_folder", "INBOX.Lists", False) not in rerun.calls
    assert not {"copy", "move", "add_flags", "expunge"} & set(rerun.names())


# ----------------------------------------------------------------------------
def test_a_message_with_no_message_id_is_copied_and_said_so(sessions, rerun):
    """Nothing identifies it, so it cannot be looked for; it is copied,
    and the plan names it."""
    rerun.messages[4] = raw_message("noreply@github.com", "No id")

    plan = plan_copy(sessions)

    assert plan.unidentified == (4,)
    assert plan.copy_uids == [2, 4]


# ----------------------------------------------------------------------------
def test_the_destination_is_not_searched_when_nothing_can_be_looked_for(
    sessions, mailbox
):
    plan = plan_copy(sessions)

    assert plan.unidentified == (1, 2)
    assert ("select_folder", "INBOX.Lists", True) not in mailbox.calls


# ----------------------------------------------------------------------------
def test_a_destination_still_to_be_created_holds_nothing(sessions, rerun):
    rerun.folder_messages = {"INBOX.New": {}}

    plan = utilities.mail.plan_mail(
        sessions,
        criteria(),
        ActionSpec(fileinto="New", keep=True),
        "INBOX",
        "INBOX.New",
    )

    assert plan.held == ()
    assert plan.copy_uids == [1, 2]
    assert not any(
        call[:2] == ("select_folder", "INBOX.New") for call in rerun.calls
    )


# ----------------------------------------------------------------------------
def test_the_destination_search_drops_the_date_and_state_filters(
    sessions, rerun
):
    """A copy is read or flagged on its own, so ``--unread`` would miss a
    copy somebody has read. Red if the filters reach the second search."""
    rule = criteria()
    rule.unread = True

    plan_copy(sessions, rule=rule)

    searches = [call[1] for call in rerun.calls if call[0] == "search"]

    assert searches == [
        [["FROM", "noreply@github.com"], "UNSEEN"],
        [["FROM", "noreply@github.com"]],
    ]


# ----------------------------------------------------------------------------
def test_a_rule_of_state_filters_alone_looks_for_every_message_id(
    sessions, rerun
):
    """With no header or body test there is nothing to narrow the
    destination by, so every message there with a Message-ID is read."""
    plan = plan_copy(sessions, rule=Criteria(unread=True))

    searches = [call[1] for call in rerun.calls if call[0] == "search"]

    assert searches[-1] == [["HEADER", "Message-ID", ""]]
    assert plan.held == (1,)


# ----------------------------------------------------------------------------
def test_a_move_does_not_look_in_the_destination(sessions, rerun):
    """A move takes the message out of the source, so a second run never
    finds it again; nothing needs checking."""
    plan = plan_copy(sessions, spec=ActionSpec(fileinto="Lists"))

    assert plan.moves
    assert plan.held == ()
    assert ("select_folder", "INBOX.Lists", True) not in rerun.calls


# ----------------------------------------------------------------------------
def test_a_copy_the_folder_already_holds_whole_changes_nothing(
    sessions, rerun
):
    rerun.folder_messages["INBOX.Lists"][10] = identified(
        "noreply@github.com", "Issue closed", "2@gh"
    )

    plan = plan_copy(sessions)

    assert not plan.changes

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert result.copied == 0
    assert "copy" not in rerun.names()


# ----------------------------------------------------------------------------
def test_flags_still_reach_originals_the_folder_already_holds(sessions, rerun):
    """``addflag`` reaches the kept original whether or not it is copied
    again, so a held match is still flagged."""
    plan = plan_copy(
        sessions, spec=ActionSpec(fileinto="Lists", keep=True, flags=("x",))
    )

    assert plan.changes

    result = utilities.mail.execute_mail(sessions, plan, max_messages=2)

    assert (result.flagged, result.copied) == (2, 1)
    assert ("add_flags", (1, 2), (b"x",)) in rerun.calls


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("<a@b>", "<a@b>"),
        (" <a@b>\r\n", "<a@b>"),
        ("<long-id\r\n @example.com>", "<long-id@example.com>"),
        (None, None),
        ("  ", None),
    ],
)
def test_a_message_id_is_read_without_its_folding(header, expected):
    message = email.message.Message()

    if header is not None:
        message["Message-ID"] = header

    assert utilities.mail.message_id(message) == expected


# ----------------------------------------------------------------------------
def test_a_plan_over_the_cap_is_refused_whole(sessions, mailbox):
    plan = utilities.mail.plan_mail(
        sessions, criteria(), ActionSpec(), "INBOX", "INBOX.Lists"
    )

    with pytest.raises(MailctlError, match="NO existing message"):
        utilities.mail.check_message_cap(plan, 1)

    with pytest.raises(MailctlError, match="NO existing message"):
        utilities.mail.execute_mail(sessions, plan, max_messages=1)

    assert "move" not in mailbox.names()


# ----------------------------------------------------------------------------
def test_a_mail_pass_that_would_do_nothing_is_refused(sessions, imap_config):
    folder = utilities.folders.plan_folder(sessions, imap_config, None)

    with pytest.raises(MailctlError, match="nothing to do"):
        utilities.mail.require_mail_action(folder, ActionSpec())

    utilities.mail.require_mail_action(folder, ActionSpec(discard=True))


# ############################################################################
# Deriving a rule from a message
# ############################################################################


# ----------------------------------------------------------------------------
def test_auto_derivation_prefers_list_id_over_from():
    listed = headers(From="A <a@x.org>", List_Id="Dev <dev.x.org>")
    plain = headers(From="A <a@x.org>")

    assert utilities.mail.derive_criteria(listed).criteria.terms[0].value == (
        "dev.x.org"
    )
    assert (
        utilities.mail.derive_criteria(plain).criteria.terms[0].value
        == "a@x.org"
    )


# ----------------------------------------------------------------------------
def test_a_missing_header_is_reported_as_skipped_not_raised():
    derived = utilities.mail.derive_criteria(
        headers(From="a@x.org"), "cc,from"
    )

    assert derived.skipped == ["cc"]
    assert [term.value for term in derived.criteria.terms] == ["a@x.org"]

    empty = utilities.mail.derive_criteria(headers(From="a@x.org"), "cc")

    with pytest.raises(MailctlError):
        empty.criteria.require_terms()


# A message holding each header --like can build from, in the forms that
# hold more than the part worth matching on: names, brackets, a folded
# line, an encoded word, raw 8-bit text, and wildcard characters.
FULL_HEADERS = (
    "From: GitHub <noreply@github.com>\r\n"
    'To: "Doe, J" <j+tag@x.org>,\r\n\tB <b@x.org>\r\n'
    "Cc: =?utf-8?q?J=C3=B6rg?= <jorg@x.org>\r\n"
    "Sender: Jörg <sender@x.org>\r\n"
    "Reply-To: <reply@x.org>\r\n"
    'List-Id: The "x" list\r\n <l.example.com>\r\n'
    "Subject: [a] what*? is\r\n\tthis \\ thing\r\n"
    "Delivered-To: me@x.org\r\n"
    "\r\n"
).encode()

DERIVABLE = [
    "from",
    "to",
    "cc",
    "sender",
    "reply-to",
    "list-id",
    "subject",
    "delivered-to",
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("compare", ["contains", "is", "matches"])
@pytest.mark.parametrize("header", DERIVABLE)
def test_derived_criteria_match_the_message_they_came_from(header, compare):
    """Every header and comparison, against that message's own headers and
    read back from the saved filter (#680). Red if a value leaves out part
    of what the comparison tests, keeps a line break, or holds a live
    wildcard."""
    message = email.message_from_bytes(FULL_HEADERS)
    criteria = utilities.mail.derive_criteria(
        message, header, compare=compare
    ).criteria

    assert criteria.matches(utilities.mail.header_values(message))
    assert "\n" not in criteria.terms[0].value

    script = MxrouteDialect.add_rule(
        "", "it", criteria, [("keep",)], replace=False, placement=None
    )

    assert MxrouteDialect.read_filter(script, "it")[0] == criteria


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "compare", "value"),
    [
        ("from", "contains", "noreply@github.com"),
        ("from", "is", "GitHub <noreply@github.com>"),
        ("from", "matches", "*noreply@github.com*"),
        ("cc", "is", "Jörg <jorg@x.org>"),
        ("list-id", "contains", "l.example.com"),
        ("list-id", "is", 'The "x" list <l.example.com>'),
        ("list-id", "matches", "*l.example.com*"),
        ("subject", "is", "[a] what*? is this \\ thing"),
        ("subject", "matches", "[a] what\\*\\? is this \\\\ thing"),
    ],
)
def test_a_derived_value_suits_the_comparison(header, compare, value):
    message = email.message_from_bytes(FULL_HEADERS)
    derived = utilities.mail.derive_criteria(message, header, compare=compare)

    assert derived.criteria.terms[0].value == value


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("compare", ["contains", "is", "matches"])
def test_a_raw_8_bit_header_that_does_not_match_is_only_a_miss(compare):
    """Red if the header's raw form, which is not text, is compared: every
    pass over a folder holding one such message then crashed (#680)."""
    message = email.message_from_bytes("From: Jörg <j@x.org>\r\n\r\n".encode())
    criteria = Criteria(compare=compare)
    criteria.add("from", "someone@else.org")

    assert not criteria.matches(utilities.mail.header_values(message))


# ############################################################################
# Criteria like a message (search --like)
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def listed(fake_imap):
    fake_imap.messages = {
        1: raw_message("noreply@github.com", "PR opened"),
        7: (
            b"From: Dev <dev@x.org>\r\nSubject: Digest\r\n"
            b"List-Id: Dev list <dev.x.org>\r\n\r\n"
        ),
    }

    return fake_imap


# ----------------------------------------------------------------------------
def test_criteria_like_a_message_are_derived_from_it(sessions, listed):
    like = utilities.mail.criteria_like(sessions, "INBOX", 7)

    assert like.message.uid == 7
    assert like.message.folder == "INBOX"
    assert like.message.headers["Subject"] == "Digest"
    assert like.criteria == criteria_of(("List-Id", "dev.x.org"))
    assert like.skipped == []


# ----------------------------------------------------------------------------
def test_the_folder_is_normalized_before_the_message_is_read(sessions, listed):
    like = utilities.mail.criteria_like(sessions, "Lists", 7)

    assert like.message.folder == "INBOX.Lists"
    assert ("select_folder", "INBOX.Lists", True) in listed.calls


# ----------------------------------------------------------------------------
def test_derive_chooses_the_headers(sessions, listed):
    like = utilities.mail.criteria_like(
        sessions, "INBOX", 7, derive="from,cc,subject"
    )

    assert like.criteria == criteria_of(
        ("From", "dev@x.org"), ("Subject", "Digest")
    )
    assert like.skipped == ["cc"]


# ----------------------------------------------------------------------------
def test_explicit_criteria_override_and_extend_what_is_derived(
    sessions, listed
):
    explicit = Criteria(match="all", compare="is")
    explicit.add("list-id", "other.x.org")
    explicit.add("subject", "Digest")

    like = utilities.mail.criteria_like(
        sessions, "INBOX", 7, explicit, derive="list-id,from"
    )

    assert like.criteria == criteria_of(
        ("From", "Dev <dev@x.org>"),
        ("List-Id", "other.x.org"),
        ("Subject", "Digest"),
        match="all",
        compare="is",
    )


# ----------------------------------------------------------------------------
def test_a_message_lacking_every_header_asked_for_derives_nothing(
    sessions, listed
):
    like = utilities.mail.criteria_like(sessions, "INBOX", 1, derive="cc")

    assert not like.criteria
    assert like.skipped == ["cc"]


# ----------------------------------------------------------------------------
def test_a_uid_that_is_not_there_is_refused_naming_folder_and_uid(
    sessions, listed
):
    with pytest.raises(MailctlError, match=r"uid 99 in 'INBOX.Lists'"):
        utilities.mail.criteria_like(sessions, "Lists", 99)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("uid", [0, -3])
def test_a_uid_below_one_is_refused_before_any_fetch(sessions, listed, uid):
    with pytest.raises(MailctlError, match="start at 1"):
        utilities.mail.criteria_like(sessions, "INBOX", uid)

    assert not any(call[0] == "fetch" for call in listed.calls)


# ----------------------------------------------------------------------------
def test_criteria_like_a_missing_uid_is_refused_coded(sessions, listed):
    """Red if the read's own uncoded refusal is let through, or a missing
    message is taken as a read that found nothing to derive from."""
    with pytest.raises(MailctlError) as caught:
        utilities.mail.criteria_like(sessions, "INBOX", 99)

    assert str(caught.value) == "no message with uid 99 in 'INBOX'"
    assert caught.value.code == "no_such_message"
    assert dict(caught.value.fields) == {"folder": "INBOX", "uids": [99]}
    assert [call[0] for call in listed.calls].count("fetch") == 1


# ----------------------------------------------------------------------------
def test_criteria_like_a_message_reads_and_marks_nothing(sessions, listed):
    utilities.mail.criteria_like(sessions, "INBOX", 7)

    assert listed.marked_seen == set()
    assert {call[0] for call in listed.calls} <= {
        "login",
        "select_folder",
        "fetch",
    }


# ----------------------------------------------------------------------------
def criteria_of(*pairs, match="any", compare="contains") -> Criteria:
    result = Criteria(match=match, compare=compare)

    for header, value in pairs:
        result.add(header, value)

    return result


# ############################################################################
# Folder creation happens on execute
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_mail_pass_creates_its_folder_once_and_only_on_execute(
    sessions, imap_config, mailbox
):
    sessions.transport.sieve = None
    folder = utilities.folders.plan_folder(
        sessions, imap_config, "New", create=True
    )
    plan = utilities.mail.plan_mail(
        sessions, criteria(), ActionSpec(), "INBOX", "INBOX.New"
    )

    assert utilities.folders.folder_pending(sessions, folder)
    assert "create_folder" not in mailbox.names()

    utilities.mail.execute_mail(sessions, plan, 10, folder)
    utilities.folders.realize_folder(sessions, folder)

    assert mailbox.names().count("create_folder") == 1
    assert not utilities.folders.folder_pending(sessions, folder)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("spec", "destination", "noop"),
    [
        (ActionSpec(keep=True), "", True),
        (ActionSpec(fileinto="INBOX"), "inbox", True),
        (ActionSpec(fileinto="Lists"), "INBOX.Lists", False),
        (ActionSpec(keep=True, flags=("\\Seen",)), "", False),
        (ActionSpec(discard=True), "", False),
        (ActionSpec(fileinto="Lists", keep=True), "INBOX.Lists", False),
        (ActionSpec(fileinto="INBOX", keep=True), "inbox", True),
        (ActionSpec(discard=True, keep=True), "", True),
        (ActionSpec(discard=True, keep=True), "INBOX.Lists", True),
        (ActionSpec(discard=True, keep=True, flags=("\\Seen",)), "", False),
    ],
)
def test_a_mail_pass_that_changes_nothing_is_recognised(
    spec, destination, noop
):
    assert utilities.mail.mail_pass_is_noop(spec, "INBOX", destination) is noop


# ############################################################################
# Stopped part-way
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_mail_plan_stopped_after_its_search_reads_no_headers(
    sessions, mailbox
):
    """The search and the header fetch are two exchanges, and a front-end's
    cancel lands between them. Red if a stopped plan fetches."""
    with pytest.raises(Stopped):
        utilities.mail.plan_mail(
            checked(sessions, Checkpoint(allowed=1)),
            criteria(),
            ActionSpec(),
            "INBOX",
            "INBOX.Lists",
        )

    assert "search" in mailbox.names()
    assert "fetch" not in mailbox.names()


# ----------------------------------------------------------------------------
def test_an_execute_stopped_before_its_first_write_moves_nothing(
    sessions, mailbox
):
    """Its reads -- the UIDVALIDITY check -- are asked about first, so a
    front-end that stops before a write stops it with nothing sent. Red if
    the move is sent before the checkpoint is asked."""
    plan = utilities.mail.plan_mail(
        sessions, criteria(), ActionSpec(), "INBOX", "INBOX.Lists"
    )
    checkpoint = Checkpoint(before_write=True)

    with pytest.raises(Stopped):
        utilities.mail.execute_mail(
            checked(sessions, checkpoint), plan, max_messages=2
        )

    assert checkpoint.asked[-1] is True
    assert False in checkpoint.asked
    assert "move" not in mailbox.names()


# ############################################################################
# The existing-mail pass over several folders (#511)
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def three_folders(fake_imap):
    """Matching mail in INBOX, INBOX.Lists, and INBOX.Old."""
    fake_imap.listing.append(((), b".", b"INBOX.Old"))
    fake_imap.folder_messages = {
        "INBOX": {1: raw_message("noreply@github.com", "One")},
        "INBOX.Lists": {
            4: raw_message("noreply@github.com", "Two"),
            5: raw_message("noreply@github.com", "Three"),
        },
        "INBOX.Old": {9: raw_message("noreply@github.com", "Four")},
        "INBOX.spam": {},
    }

    return fake_imap


# ----------------------------------------------------------------------------
def plan_three(sessions, spec=None):
    sources = utilities.mail.source_folders(
        sessions, ["INBOX", "Lists", "Old"]
    )

    return utilities.mail.plan_mail_folders(
        sessions, criteria(), spec or ActionSpec(), sources, "INBOX.spam"
    )


# ----------------------------------------------------------------------------
def test_a_pass_over_several_folders_plans_each_and_totals_them(
    sessions, three_folders
):
    three_folders.uidvalidity = {"INBOX.Lists": 77}

    plan = plan_three(sessions)

    assert [each.source for each in plan.plans] == [
        "INBOX",
        "INBOX.Lists",
        "INBOX.Old",
    ]
    assert [each.uids for each in plan.plans] == [[1], [4, 5], [9]]
    assert plan.plans[1].uidvalidity == 77
    assert plan.count == 4
    assert plan.changes
    assert "move" not in three_folders.names()


# ----------------------------------------------------------------------------
def test_a_folder_named_twice_is_read_once(sessions, three_folders):
    assert utilities.mail.source_folders(
        sessions, ["Lists", "INBOX.Lists", "inbox"]
    ) == ["INBOX.Lists", "INBOX"]


# ----------------------------------------------------------------------------
def test_a_source_that_is_the_destination_is_left_out(sessions, three_folders):
    plan = utilities.mail.plan_mail_folders(
        sessions, criteria(), ActionSpec(), ["INBOX", "INBOX.Lists"], "INBOX"
    )

    assert [each.source for each in plan.plans] == ["INBOX.Lists"]
    assert plan.left_out == (utilities.mail.LeftOut("INBOX", "destination"),)


# ----------------------------------------------------------------------------
def test_the_ceiling_holds_over_the_total_and_refuses_the_whole_pass(
    sessions, three_folders
):
    """Each folder is under the ceiling; together they are over it, and
    nothing is moved (D29: a ceiling per folder lets a large total slip
    through in small parts)."""
    plan = plan_three(sessions)

    with pytest.raises(MailctlError) as caught:
        utilities.mail.execute_mail_folders(sessions, plan, max_messages=3)

    assert caught.value.code == "max_messages"
    assert caught.value.fields["count"] == 4
    assert "move" not in three_folders.names()


# ----------------------------------------------------------------------------
def test_the_pass_is_carried_out_folder_by_folder(sessions, three_folders):
    result = utilities.mail.execute_mail_folders(
        sessions, plan_three(sessions)
    )

    assert [(source, done.moved) for source, done in result.results] == [
        ("INBOX", 1),
        ("INBOX.Lists", 2),
        ("INBOX.Old", 1),
    ]
    assert result.total("moved") == 4
    assert [call for call in three_folders.calls if call[0] == "move"] == [
        ("move", (1,), "INBOX.spam"),
        ("move", (4, 5), "INBOX.spam"),
        ("move", (9,), "INBOX.spam"),
    ]


# ----------------------------------------------------------------------------
def test_a_failure_stops_the_pass_and_says_what_was_done_and_left(
    sessions, three_folders, monkeypatch
):
    """R9: the second of three folders failing leaves the first done, the
    second failed with its own message, and the third not started."""
    plan = plan_three(sessions)
    move = three_folders.move

    def failing(uids, destination):
        if three_folders.selected == "INBOX.Lists":
            raise IMAPClientError("NO [SERVERBUG] the move failed")

        move(uids, destination)

    monkeypatch.setattr(three_folders, "move", failing)

    with pytest.raises(MailctlError) as caught:
        utilities.mail.execute_mail_folders(sessions, plan)

    error = caught.value

    assert error.code == "apply_stopped"
    assert error.fields["done"] == ["INBOX"]
    assert error.fields["failed"] == "INBOX.Lists"
    assert error.fields["left"] == ["INBOX.Old"]
    assert error.fields["cause"] is not None
    assert "the move failed. Done: 'INBOX'; not started" in str(error)
    assert ("move", (9,), "INBOX.spam") not in three_folders.calls


# ----------------------------------------------------------------------------
def test_a_renumbered_folder_refuses_the_pass_before_anything_moves(
    sessions, three_folders
):
    """Every folder's UIDVALIDITY is checked before the first write, so a
    renumbered third folder leaves the first two as they were."""
    plan = plan_three(sessions)
    three_folders.uidvalidity = {"INBOX.Old": 999}

    with pytest.raises(MailctlError) as caught:
        utilities.mail.execute_mail_folders(sessions, plan)

    assert caught.value.code == "uidvalidity_changed"
    assert "move" not in three_folders.names()


# ----------------------------------------------------------------------------
@pytest.fixture
def marked(fake_imap):
    """Folders the server marks with their roles, set before the session
    opens and reads LIST; one holds no mail."""
    fake_imap.listing += [
        ((b"\\Trash",), b".", b"Trash"),
        ((b"\\HasNoChildren", b"\\junk"), b".", b"Junk"),
        ((b"\\Drafts",), b".", b"Drafts"),
        ((b"\\Sent",), b".", b"Sent"),
        ((b"\\Noselect",), b".", b"Archive"),
    ]


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("marked")
def test_every_folder_leaves_out_the_destination_and_the_marked_roles(
    sessions, imap_config
):
    sources, left_out = utilities.mail.every_folder(
        sessions, imap_config, "INBOX.Lists"
    )

    # INBOX.spam is the host's own spam folder, left out beside the Junk
    # the server marks (#584).
    assert sources == ["INBOX", "Sent"]
    assert [(item.folder, item.reason) for item in left_out] == [
        ("INBOX.Lists", "destination"),
        ("INBOX.spam", "junk"),
        ("Trash", "trash"),
        ("Junk", "junk"),
        ("Drafts", "drafts"),
    ]


# ----------------------------------------------------------------------------
@pytest.fixture
def partly_marked(fake_imap):
    fake_imap.listing += [
        ((b"\\Trash",), b".", b"Deleted"),
        ((), b".", b"Trash"),
        ((), b".", b"Junk"),
    ]


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("partly_marked")
def test_a_role_the_server_marks_none_with_comes_from_its_setting(
    sessions, imap_config
):
    """The setting names a role's folder only where the server marks no
    folder with it: here the server marks a Trash, so trash_folder is not
    read, and marks no Junk, so junk_folder is."""
    imap_config.trash_folder = "Trash"
    imap_config.junk_folder = "Junk"

    sources, left_out = utilities.mail.every_folder(sessions, imap_config, "")

    assert sources == ["INBOX", "INBOX.Lists", "Trash"]
    assert [(item.folder, item.reason) for item in left_out] == [
        ("INBOX.spam", "junk"),
        ("Deleted", "trash"),
        ("Junk", "junk"),
    ]


# ----------------------------------------------------------------------------
def roles_of(sessions, config, **changes):
    """The roles of the account's folders, with its listing changed."""
    listing = replace(sessions.transport.list_folders(), **changes)

    return utilities.mail.folder_roles(sessions, config, listing)


# ----------------------------------------------------------------------------
def test_the_hosts_own_spam_folder_is_junk(sessions, imap_config):
    """#584. Red if the provider's aliases are not read."""
    assert roles_of(sessions, imap_config) == {"INBOX.spam": "junk"}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("setting", "marks", "expected"),
    [
        pytest.param(
            "",
            {"INBOX.Lists": "junk"},
            {"INBOX.Lists": "junk", "INBOX.spam": "junk"},
            id="the-servers-junk-mark",
        ),
        pytest.param(
            "Lists",
            {},
            {"INBOX.Lists": "junk", "INBOX.spam": "junk"},
            id="junk_folder",
        ),
        pytest.param(
            "Missing",
            {},
            {"INBOX.Missing": "junk", "INBOX.spam": "junk"},
            id="junk_folder-naming-no-folder",
        ),
        pytest.param(
            "Missing",
            {"INBOX.Lists": "junk"},
            {"INBOX.Lists": "junk", "INBOX.spam": "junk"},
            id="junk_folder-not-read-for-a-marked-role",
        ),
    ],
)
def test_the_hosts_own_spam_folder_is_junk_beside_another(
    sessions, imap_config, setting, marks, expected
):
    """#584. Red if another folder's junk role, marked or set, takes it from
    the host's own, or the host's own takes it from that folder."""
    imap_config.junk_folder = setting

    assert roles_of(sessions, imap_config, roles=marks) == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("setting", "marks", "expected"),
    [
        pytest.param("Lists", {}, {"INBOX.Lists": "sent"}, id="named"),
        pytest.param(
            "Lists",
            {"INBOX": "sent"},
            {"INBOX": "sent"},
            id="not-read-for-a-marked-role",
        ),
        pytest.param(
            "Lists",
            {"INBOX.Lists": "trash"},
            {"INBOX.Lists": "trash"},
            id="the-trash-stays-the-trash",
        ),
        pytest.param("spam", {}, {}, id="the-hosts-junk-stays-junk"),
    ],
)
def test_sent_folder_names_a_folder_that_has_no_other_role(
    sessions, imap_config, setting, marks, expected
):
    """Were the trash or the junk to become the sent folder, a pass over
    every folder would read it."""
    imap_config.sent_folder = setting

    assert roles_of(sessions, imap_config, roles=marks) == {
        **expected,
        "INBOX.spam": "junk",
    }


# ----------------------------------------------------------------------------
def test_a_pass_over_every_folder_leaves_out_the_hosts_spam_folder(
    sessions, imap_config
):
    """#584. Red if mail in the spam folder is read by --all-folders."""
    sources, left_out = utilities.mail.every_folder(sessions, imap_config, "")

    assert sources == ["INBOX", "INBOX.Lists"]
    assert [(item.folder, item.reason) for item in left_out] == [
        ("INBOX.spam", "junk")
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("setting", "marks", "expected"),
    [
        pytest.param(
            {},
            {"INBOX.spam": "archive"},
            {"INBOX.spam": "archive"},
            id="the-servers-other-mark-on-it",
        ),
        pytest.param(
            {"trash_folder": "spam"},
            {},
            {"INBOX.spam": "trash"},
            id="trash_folder-naming-it",
        ),
        pytest.param(
            {"drafts_folder": "spam"},
            {},
            {"INBOX.spam": "drafts"},
            id="drafts_folder-naming-it",
        ),
    ],
)
def test_another_role_on_the_hosts_own_spam_folder_is_kept(
    sessions, imap_config, setting, marks, expected
):
    """#584. Red if the provider's name replaces a role the server or a
    setting gives the folder."""
    for name, value in setting.items():
        setattr(imap_config, name, value)

    assert roles_of(sessions, imap_config, roles=marks) == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("delimiter", "folders", "expected"),
    [
        pytest.param(".", ["INBOX", "INBOX.Lists"], {}, id="no-such-folder"),
        pytest.param(
            "/",
            ["INBOX", "INBOX/spam"],
            {"INBOX/spam": "junk"},
            id="the-servers-delimiter",
        ),
        pytest.param(
            ".",
            ["INBOX", "INBOX.SPAM"],
            {},
            id="a-case-not-documented",
        ),
        pytest.param(
            "",
            ["INBOX", "spam", "INBOX.spam"],
            {"spam": "junk"},
            id="no-delimiter",
        ),
    ],
)
def test_a_spam_folder_is_matched_with_the_accounts_own_delimiter(
    sessions, imap_config, delimiter, folders, expected
):
    """#584, #616. Red if a role is invented for a folder the account
    lacks."""
    roles = roles_of(
        sessions, imap_config, delimiter=delimiter, folders=folders
    )

    assert roles == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("folder", "role"),
    [
        ("spam", "junk"),
        ("Spam", "junk"),
        ("Sent Messages", "sent"),
        ("Sent Items", "sent"),
        ("Archive", "archive"),
        ("Archives", "archive"),
        ("INBOX.Spam", "junk"),
        ("INBOX.Sent Items", "sent"),
        ("inbox.Archives", "archive"),
        ("Lists.Spam", None),
        ("Work.Archive", None),
        ("INBOX.Lists.Spam", None),
        ("INBOX.INBOX.Spam", None),
        ("SPAM", None),
        ("Spammy", None),
        ("spam2", None),
        ("sent items", None),
        ("Archives.2026", None),
        ("INBOX", None),
    ],
)
def test_a_folder_named_as_a_documented_alias_has_its_role(
    sessions, imap_config, folder, role
):
    """#616. Red if an alias is missed, or a resembling name, or a folder
    nested anywhere but directly under the inbox, is taken for one."""
    roles = roles_of(sessions, imap_config, folders=[folder])

    assert roles.get(folder) == role


# ----------------------------------------------------------------------------
def test_an_alias_has_its_role_beside_the_folder_the_server_marks(
    sessions, imap_config
):
    """#616. Red if one folder's role takes it from another, or the alias
    outranks the server's mark on the folder itself."""
    roles = roles_of(
        sessions,
        imap_config,
        folders=["Sent", "Sent Items", "Archive", "Archives"],
        roles={"Sent": "sent", "Archives": "all"},
    )

    assert roles == {
        "Sent": "sent",
        "Sent Items": "sent",
        "Archive": "archive",
        "Archives": "all",
    }


# ----------------------------------------------------------------------------
def test_a_setting_naming_an_alias_folder_wins(sessions, imap_config):
    """#616. Red if the alias outranks a ``*_folder`` setting."""
    imap_config.trash_folder = "Archives"

    roles = roles_of(
        sessions, imap_config, prefix="", folders=["INBOX", "Archives"]
    )

    assert roles == {"Archives": "trash"}


# ----------------------------------------------------------------------------
def test_a_provider_naming_no_aliases_gives_none_a_role(sessions, imap_config):
    """#584, #616. Red if the utility names the folder itself."""
    sessions.provider = replace(sessions.provider, folder_aliases={})

    assert roles_of(sessions, imap_config) == {}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("spec", "destination", "expected"),
    [
        pytest.param(ActionSpec(), "INBOX.Lists", False, id="move"),
        pytest.param(ActionSpec(keep=True), "", True, id="keep-only"),
        pytest.param(ActionSpec(flags=("\\Seen",)), "", False, id="flag"),
        pytest.param(ActionSpec(discard=True), "", False, id="discard"),
        pytest.param(
            ActionSpec(discard=True, keep=True), "", True, id="discard-keep"
        ),
    ],
)
def test_a_pass_that_changes_nothing_anywhere_is_recognised(
    spec, destination, expected
):
    assert utilities.mail.mail_pass_does_nothing(spec, destination) is expected


# ############################################################################
# A saved filter, applied by its name (#512)
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_saved_filter_gives_the_criteria_and_actions_its_flags_would(
    sessions,
):
    """``keep-boss`` in the fixture script is ``--from boss@example.com
    --move-to INBOX.Boss --flag \\Flagged``. Red if it reads otherwise."""
    found, spec = utilities.mail.saved_filter(sessions, "keep-boss")
    flags = Criteria()
    flags.add("From", "boss@example.com")

    assert found == flags
    assert spec == ActionSpec(fileinto="INBOX.Boss", flags=("\\Flagged",))


# ----------------------------------------------------------------------------
def apply_saved(sessions, fake_sieve, actions: str):
    """The plan ``filter apply --name`` makes for a filter taking
    ``actions`` on mail from GitHub, and what executing it did."""
    fake_sieve.script = (
        'require ["fileinto","imap4flags"];\n# rule:[it]\n'
        f'if header :contains "from" "noreply@github.com" {{ {actions} }}\n'
    )
    found, spec = utilities.mail.saved_filter(sessions, "it")

    # A default folder can stand in as the destination of a filter that
    # names none, so one is always passed here.
    plan = utilities.mail.plan_mail(
        sessions, found, spec, "INBOX", "INBOX.Lists"
    )

    return plan, utilities.mail.execute_mail(sessions, plan, max_messages=2)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "actions",
    [
        'fileinto "INBOX.Lists"; discard;',
        'discard; fileinto "INBOX.Lists";',
        'addflag "\\\\Seen"; fileinto "INBOX.Lists"; discard; stop;',
    ],
    ids=["file-first", "discard-first", "flagged"],
)
def test_a_saved_filter_that_files_and_discards_moves_its_mail(
    sessions, fake_sieve, mailbox, actions
):
    """#731: ``fileinto`` with ``discard`` is ``fileinto`` (RFC 5228
    section 4.4). Red if the plan deletes the mail the filter files."""
    plan, result = apply_saved(sessions, fake_sieve, actions)

    assert (plan.discard, plan.moves) == (False, True)
    assert (result.moved, result.deleted) == (2, 0)


# ----------------------------------------------------------------------------
def test_a_saved_filter_that_only_discards_still_deletes(
    sessions, fake_sieve, mailbox
):
    """Red if a destination the filter does not name stops the delete."""
    plan, result = apply_saved(sessions, fake_sieve, "discard;")

    assert (plan.discard, plan.moves) == (True, False)
    assert (result.moved, result.deleted) == (0, 2)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "actions",
    [
        'fileinto "INBOX.Lists"; discard; keep;',
        'fileinto :copy "INBOX.Lists"; discard;',
    ],
    ids=["keep", "copy"],
)
def test_a_saved_filter_that_files_discards_and_keeps_is_left_alone(
    sessions, fake_sieve, actions
):
    """Both read as filing, discarding and keeping, so which of a copy and
    a move is meant is not known. Red if the pass files the mail anyway."""
    fake_sieve.script = (
        'require ["fileinto","copy"];\n# rule:[it]\n'
        f'if header :contains "from" "noreply@github.com" {{ {actions} }}\n'
    )
    _, spec = utilities.mail.saved_filter(sessions, "it")

    assert utilities.mail.mail_pass_is_noop(spec, "INBOX", "INBOX.Lists")


# ----------------------------------------------------------------------------
def test_a_saved_filter_is_read_from_the_active_set_as_it_is_now(
    sessions, fake_sieve
):
    fake_sieve.script = fake_sieve.script.replace("boss@", "chief@")

    found, _ = utilities.mail.saved_filter(sessions, "keep-boss")

    assert found.terms[0].value == "chief@example.com"
