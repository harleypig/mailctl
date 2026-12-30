"""Folder naming, the post-filtered search, and the plan/execute split.

Nothing here opens a socket: ``IMAPClient`` is replaced at mailctl's own
import boundary by the ``fake_imap`` double, so what is under test is
mailctl's logic and never IMAPClient's.

Folder naming carries the most risk of anything offline in this tool.
Getting the delimiter wrong does not fail -- it files mail into a folder
nobody opens, which looks exactly like the filter not running.
"""

import ast
from pathlib import Path

import pytest
from imapclient.exceptions import (
    IMAPClientAbortError,
    IMAPClientError,
    LoginError,
)
from utilities_support import mxroute

from mailctl import MailctlError, utilities
from mailctl.cli import error_text
from mailctl.components.imap import (
    BULK_CHUNK,
    ImapAuthenticationError,
    ImapSession,
    MailActionPlan,
    MessageSummary,
    PartialExecution,
    case_variants,
    connection_lost,
    decode_header_value,
    normalize_folder,
    split_path,
)
from mailctl.components.imap import capabilities as imap_capabilities
from mailctl.components.imap import client as imap_client
from mailctl.config import Secret
from mailctl.criteria import Criteria
from mailctl.providers.base import ActionSpec
from mailctl.providers.mxroute import records
from mailctl.utilities.mail import header_values

# ############################################################################
# Helpers
# ############################################################################


# ----------------------------------------------------------------------------
def matching(imap_session, criteria, folder="INBOX"):
    """What the existing-mail pass selects: the session's candidates,
    re-checked against the real comparison by the mail utility."""
    session = mxroute(imap=imap_session)

    return utilities.mail.plan_mail(
        session, criteria, ActionSpec(), folder, ""
    ).messages


# ----------------------------------------------------------------------------
def normalized(session: ImapSession, name: str) -> str:
    """``name`` normalized against what this session read at open."""
    return normalize_folder(
        name, session.delimiter, session.folders, session.namespace_prefix
    )


# ----------------------------------------------------------------------------
def plan_actions(
    imap_session, criteria, source, destination="", flags=(), discard=False
):
    """The existing-mail pass's plan, as this session executes it."""
    plan = utilities.mail.plan_mail(
        mxroute(imap=imap_session),
        criteria,
        ActionSpec(flags=tuple(flags), discard=discard),
        source,
        destination,
    )

    return records.session_plan(plan)


# ----------------------------------------------------------------------------
def message(sender: str, subject: str = "Subject line") -> bytes:
    """Return a minimal RFC 822 header block for the fetch double."""
    return (
        f"From: {sender}\r\nSubject: {subject}\r\nTo: me@example.com\r\n\r\n"
    ).encode()


# ----------------------------------------------------------------------------
def plain_session(**overrides) -> ImapSession:
    """An unopened session from plain parameters, as any provider builds it."""
    settings = {
        "host": "mail.example.com",
        "port": 993,
        "username": "user@example.com",
        "password": lambda: Secret("not-a-real-password"),
        **overrides,
    }

    return ImapSession(**settings)


# ----------------------------------------------------------------------------
def summary(uid: int) -> MessageSummary:
    """Return a MessageSummary, for plan tests that need no real mail."""
    return MessageSummary(
        uid=uid, date="", sender="a@example.com", subject="s", folder="INBOX"
    )


# ############################################################################
# Folder naming
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "delimiter", "known", "expected"),
    [
        pytest.param(
            "Lists/GitHub",
            ".",
            None,
            "INBOX.Lists.GitHub",
            id="maildir-new-folder-gains-the-inbox-prefix",
        ),
        pytest.param(
            "INBOX.Lists.GitHub",
            ".",
            None,
            "INBOX.Lists.GitHub",
            id="maildir-name-already-carrying-the-prefix",
        ),
        pytest.param(
            "Lists/GitHub",
            "/",
            None,
            "Lists/GitHub",
            id="slash-server-keeps-it-top-level",
        ),
        pytest.param(
            "INBOX/Lists/GitHub",
            "/",
            None,
            "INBOX/Lists/GitHub",
            id="slash-name-already-carrying-the-prefix",
        ),
        # A dot is only a separator on a server that reports it as one, so
        # on a /-delimited server this stays one literal folder name. That
        # is deliberate: the alternative is deciding that no folder may
        # ever contain a dot in its name.
        pytest.param(
            "INBOX.Lists.GitHub",
            "/",
            None,
            "INBOX.Lists.GitHub",
            id="dots-are-not-separators-on-a-slash-server",
        ),
        pytest.param(
            "INBOX", ".", None, "INBOX", id="inbox-itself-is-untouched"
        ),
        pytest.param(
            "Lists/GitHub",
            ".",
            ["INBOX.Lists.GitHub"],
            "INBOX.Lists.GitHub",
            id="existing-folder-looked-up",
        ),
        # Only INBOX is case-insensitive (RFC 3501 section 5.1, #56): the
        # rest of the name is taken as typed, never matched to a folder
        # whose case differs.
        pytest.param(
            "inbox.lists.github",
            ".",
            ["INBOX.Lists.GitHub"],
            "INBOX.lists.github",
            id="only-inbox-case-is-folded",
        ),
        pytest.param(
            "Inbox/Lists/GitHub",
            ".",
            ["INBOX.Lists.GitHub"],
            "INBOX.Lists.GitHub",
            id="inbox-in-any-case-finds-the-folder",
        ),
        pytest.param(
            "spam",
            ".",
            ["INBOX.spam"],
            "INBOX.spam",
            id="lowercase-spam-folder-is-found-not-guessed",
        ),
    ],
)
def test_normalize_folder(name, delimiter, known, expected):
    """``Lists/GitHub`` and ``INBOX.Lists.GitHub`` name the same folder.

    Users type whichever spelling they have seen. The delimiter comes from
    the server's own LIST response, so this function is where a
    ``.``-delimited Maildir++ account and a ``/``-delimited one stop being
    two different user experiences.
    """
    assert normalize_folder(name, delimiter, known) == expected


# ----------------------------------------------------------------------------
def test_normalize_prefers_an_existing_folder_over_the_guess():
    """Matching the server's list is what avoids a near-duplicate folder.

    Filing into ``INBOX.Junk`` when the account's spam folder is
    ``INBOX.spam`` creates a second folder beside the real one, and the
    mail lands where nothing looks.
    """
    assert normalize_folder("spam", ".", ["INBOX.spam"]) == "INBOX.spam"

    # No such folder: the guess is used, and it is a *new* folder name.
    assert normalize_folder("Junk", ".", ["INBOX.spam"]) == "INBOX.Junk"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "prefix", "expected"),
    [
        pytest.param("Probe", "", "Probe", id="empty-prefix-is-the-root"),
        pytest.param(
            "Lists/GitHub", "", "Lists.GitHub", id="empty-prefix-nested"
        ),
        pytest.param(
            "INBOX/Probe", "", "INBOX.Probe", id="empty-prefix-asked-inbox"
        ),
        pytest.param(
            "Probe", "INBOX.", "INBOX.Probe", id="inbox-prefix-goes-under"
        ),
        pytest.param(
            "inbox.Probe",
            "INBOX.",
            "INBOX.Probe",
            id="inbox-prefix-not-doubled",
        ),
        pytest.param(
            "Probe", None, "INBOX.Probe", id="no-prefix-keeps-the-guess"
        ),
    ],
)
def test_a_new_folder_goes_under_the_namespace_prefix(name, prefix, expected):
    """#116: the server's personal namespace decides a new folder's parent.

    MXroute is ``.``-delimited with an empty personal prefix, so a new
    folder belongs at the root; the old Maildir++ guess put it under
    ``INBOX``. The guess survives only where the prefix is unknown.
    """
    assert normalize_folder(name, ".", ["INBOX"], prefix) == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("prefix", ["", "INBOX.", None])
def test_the_namespace_prefix_never_changes_an_existing_folders_lookup(
    prefix,
):
    """#116: only a folder that does not exist yet is placed by the prefix."""
    known = ["INBOX", "INBOX.Lists.GitHub", "Archive", "INBOX.spam"]

    assert (
        normalize_folder("Lists/GitHub", ".", known, prefix)
        == "INBOX.Lists.GitHub"
    )
    assert (
        normalize_folder("INBOX.Lists.GitHub", ".", known, prefix)
        == "INBOX.Lists.GitHub"
    )
    assert normalize_folder("spam", ".", known, prefix) == "INBOX.spam"
    assert normalize_folder("Archive", ".", known, prefix) == "Archive"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("parents", "expected"),
    [
        pytest.param([], "Finances", id="the-name-as-listed-first"),
        pytest.param(
            ["Finances"], "INBOX.Finances", id="one-that-holds-mail-first"
        ),
        pytest.param(
            ["Finances", "INBOX.Finances"], "Finances", id="neither-holds-mail"
        ),
    ],
)
def test_a_name_two_folders_match_finds_the_one_that_holds_mail(
    parents, expected
):
    """#591. Red if a folder that only holds others hides the real one."""
    known = ["Finances", "Finances.2026", "INBOX.Finances", "INBOX"]

    assert normalize_folder("Finances", ".", known, "", parents) == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("prefix", ["", "INBOX.", None])
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("Work/2027", "Work.2027", id="top-level-parent"),
        pytest.param("Work/2026/May", "Work.2026.May", id="deepest-parent"),
        pytest.param("Work/2027/May", "Work.2027.May", id="missing-between"),
        pytest.param("Lists/New", "INBOX.Lists.New", id="parent-under-inbox"),
        pytest.param("Both/New", "Both.New", id="parent-as-listed-first"),
    ],
)
def test_a_new_folder_goes_under_the_parent_that_exists(
    name, expected, prefix
):
    """#591. Red if the namespace prefix, or the guess made without one,
    puts it under a second parent of the same name."""
    known = [
        "INBOX",
        "Work",
        "Work.2026",
        "INBOX.Lists",
        "Both",
        "INBOX.Both",
    ]

    assert normalize_folder(name, ".", known, prefix) == expected


# ----------------------------------------------------------------------------
def test_case_variants_are_the_folders_that_differ_only_in_case():
    """#56: what exact matching would otherwise hide from the user."""
    known = ["INBOX", "INBOX.Lists", "INBOX.LISTS", "INBOX.spam"]

    assert case_variants("INBOX.lists", known) == [
        "INBOX.Lists",
        "INBOX.LISTS",
    ]
    assert case_variants("INBOX.Lists", known) == ["INBOX.LISTS"]
    assert case_variants("inbox", known) == []
    assert case_variants("INBOX.Junk", known) == []


# ----------------------------------------------------------------------------
def test_exists_is_exact_except_for_inbox(imap_session):
    """#56: on Dovecot Maildir++ INBOX.Lists and INBOX.lists are two
    folders, so one existing says nothing about the other."""
    listing = mxroute(imap=imap_session).transport.list_folders()

    assert listing.exists("INBOX.Lists") is True
    assert listing.exists("INBOX.lists") is False
    assert listing.exists("inbox") is True


# ----------------------------------------------------------------------------
def test_a_missing_folder_names_its_case_variant(imap_session, fake_imap):
    """Selecting a folder that exists only in another case says so."""
    fake_imap.failures["select_folder"] = IMAPClientError("no such mailbox")

    with pytest.raises(MailctlError, match=r"'INBOX\.Lists' exists"):
        imap_session._select("INBOX.lists")


# ----------------------------------------------------------------------------
def test_normalize_refuses_an_empty_folder_name():
    with pytest.raises(MailctlError, match="empty folder name"):
        normalize_folder("///", ".")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "delimiter", "parts"),
    [
        pytest.param("Lists/GitHub", ".", ["Lists", "GitHub"], id="slashes"),
        pytest.param("A.B", ".", ["A", "B"], id="delimiter"),
        pytest.param("A.B/C", ".", ["A", "B", "C"], id="both-mixed"),
        pytest.param("//a//", ".", ["a"], id="empty-components-dropped"),
        pytest.param("A.B", "/", ["A.B"], id="dot-is-not-special-here"),
    ],
)
def test_split_path(name, delimiter, parts):
    assert split_path(name, delimiter) == parts


# ############################################################################
# Header decoding
# ############################################################################


# ----------------------------------------------------------------------------
def test_decode_header_value_decodes_an_encoded_word():
    """Sieve compares against the decoded value, so mailctl must too."""
    assert decode_header_value("=?utf-8?q?caf=C3=A9?=") == "café"


# ----------------------------------------------------------------------------
def test_decode_header_value_falls_back_to_the_raw_text():
    """A malformed encoded word must not abort the whole retroactive pass."""
    malformed = "=?bogus-charset?q?x?="

    assert decode_header_value(malformed) == malformed


# ----------------------------------------------------------------------------
def test_decode_header_value_survives_a_bad_base64_encoded_word():
    """The stdlib raises HeaderParseError, which is not a ValueError."""
    malformed = "=?utf-8?b?G=?="

    assert decode_header_value(malformed) == malformed


# ----------------------------------------------------------------------------
def test_header_values_keeps_both_the_decoded_and_the_raw_form():
    """Broader candidates cost nothing; a missed match costs a lost mail.

    A user who copied the literal encoded text out of a header dump still
    finds their message, while ``matches`` against the decoded value works
    the way Sieve will.
    """
    import email

    raw = b"Subject: =?utf-8?q?caf=C3=A9?=\r\nFrom: a@example.com\r\n\r\n"
    values = header_values(email.message_from_bytes(raw))

    assert "café" in values["SUBJECT"]
    assert "=?utf-8?q?caf=C3=A9?=" in values["SUBJECT"]
    assert values["FROM"] == ["a@example.com"]


# ############################################################################
# Session lifecycle
# ############################################################################


# ----------------------------------------------------------------------------
def test_open_reads_the_delimiter_and_the_folder_list(imap_session):
    """Discovered, never hardcoded -- MXroute documents neither."""
    assert imap_session.delimiter == "."
    assert imap_session.folders == ["INBOX", "INBOX.Lists", "INBOX.spam"]


# ----------------------------------------------------------------------------
def test_open_reads_an_empty_personal_prefix_and_places_new_folders_at_root(
    fake_imap,
):
    """#116: MXroute answers NAMESPACE with personal ``(("", "."),)``."""
    fake_imap.caps.add("NAMESPACE")
    fake_imap.namespace_response = ((("", "."),), None, None)
    fake_imap.listing = [((), b".", b"INBOX"), ((), b".", b"Archive")]

    with plain_session() as session:
        assert session.namespace_prefix == ""
        assert (
            normalized(session, "MailctlDryRunProbe") == "MailctlDryRunProbe"
        )

    assert fake_imap.names().count("namespace") == 1


# ----------------------------------------------------------------------------
def test_open_reads_an_inbox_personal_prefix(fake_imap):
    fake_imap.caps.add("NAMESPACE")
    fake_imap.namespace_response = ((("INBOX.", "."),), None, None)

    with plain_session() as session:
        assert session.namespace_prefix == "INBOX."
        assert normalized(session, "Probe") == "INBOX.Probe"


# ----------------------------------------------------------------------------
def test_without_namespace_the_prefix_is_unknown_and_the_guess_stands(
    fake_imap,
):
    """Not advertised: NAMESPACE is never sent, and the fallback applies."""
    with plain_session() as session:
        assert session.namespace_prefix is None
        assert normalized(session, "Probe") == "INBOX.Probe"

    assert "namespace" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_a_failing_namespace_falls_back_rather_than_failing_open(fake_imap):
    fake_imap.caps.add("NAMESPACE")
    fake_imap.failures["namespace"] = IMAPClientError("BAD")

    with plain_session() as session:
        assert session.namespace_prefix is None
        assert normalized(session, "Probe") == "INBOX.Probe"


# ----------------------------------------------------------------------------
def test_no_personal_namespace_falls_back(fake_imap):
    fake_imap.caps.add("NAMESPACE")
    fake_imap.namespace_response = (None, None, None)

    with plain_session() as session:
        assert session.namespace_prefix is None


# ----------------------------------------------------------------------------
def test_ssl_is_implicit_tls_and_starttls_upgrades_a_plain_socket(fake_imap):
    """Implicit TLS and STARTTLS are different protocols, not port numbers."""
    plain_session().open()

    assert fake_imap.connected_to == ("mail.example.com", 993, True)
    assert fake_imap.starttls_called is False

    plain_session(port=143, tls="starttls").open()

    assert fake_imap.connected_to == ("mail.example.com", 143, False)
    assert fake_imap.starttls_called is True


# ----------------------------------------------------------------------------
def test_a_login_failure_is_its_own_error_and_never_holds_the_password(
    fake_imap,
):
    """The provider adds host advice; the session says only what failed."""
    fake_imap.failures["login"] = LoginError("no")

    with pytest.raises(ImapAuthenticationError) as caught:
        plain_session().open()

    assert caught.value.username == "user@example.com"
    assert caught.value.reason == "no"
    assert "not-a-real-password" not in str(caught.value)


# ----------------------------------------------------------------------------
def test_the_password_is_asked_for_only_as_the_login_is_made(fake_imap):
    """A prompt or a credential command runs when needed, never before."""
    asked = []

    def password():
        asked.append(True)

        return Secret("not-a-real-password")

    session = plain_session(password=password)

    assert asked == []

    session.open()

    assert asked == [True]


# ----------------------------------------------------------------------------
class Interrupted(BaseException):
    """Raised by a password callable, as a cancelled prompt raises: a
    ``BaseException``, so no ``except Exception`` stops it."""


# ----------------------------------------------------------------------------
def refused_login(fake_imap):
    fake_imap.failures["login"] = LoginError("no")

    return plain_session(), ImapAuthenticationError


# ----------------------------------------------------------------------------
def cancelled_prompt(_fake_imap):
    def password():
        raise Interrupted

    return plain_session(password=password), Interrupted


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("failure", [refused_login, cancelled_prompt])
def test_a_connection_that_does_not_log_in_is_closed(fake_imap, failure):
    """The client connects before the password is asked for, so a login
    that fails, or a prompt stopped while it waits, leaves a socket that
    nothing else holds. It is shut down, not logged out, and the failure
    is raised as it was. Red if the session leaves it open."""
    session, raised = failure(fake_imap)

    with pytest.raises(raised):
        session.open()

    assert fake_imap.calls.count(("shutdown",)) == 1
    assert ("logout",) not in fake_imap.calls
    assert session.client is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "error", "raised", "code"),
    [
        pytest.param(
            "list_folders",
            IMAPClientError("LIST refused"),
            MailctlError,
            "folder_list_failed",
            id="list",
        ),
        pytest.param(
            "list_sub_folders",
            IMAPClientError("LSUB refused"),
            MailctlError,
            "folder_list_failed",
            id="lsub",
        ),
        pytest.param(
            "namespace",
            OSError("reset"),
            MailctlError,
            "folder_list_failed",
            id="namespace",
        ),
    ],
)
def test_a_connection_whose_folders_cannot_be_read_is_logged_out(
    fake_imap, method, error, raised, code
):
    """Once logged in, the session reads the folders and the namespace;
    a failure there leaves a socket nothing holds, since the caller never
    got a session to close. It is logged out, and the failure is raised
    as it was. Red if the session leaves it open (#362)."""
    fake_imap.caps.add("NAMESPACE")
    fake_imap.failures[method] = error
    session = plain_session()

    with pytest.raises(raised) as caught:
        session.open()

    assert caught.value is error or caught.value.__cause__ is error
    assert getattr(caught.value, "code", None) == code
    assert fake_imap.calls.count(("logout",)) == 1
    assert session.client is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["list_folders", "list_sub_folders"])
def test_only_a_list_read_after_a_change_is_marked_accepted(
    fake_imap, imap_session, method
):
    """#724. ``fields.accepted`` is how a caller knows its change was made.
    Red if it is missing after one, or set where only a read was asked."""
    fake_imap.failures[method] = IMAPClientError("refused")

    with pytest.raises(MailctlError) as caught:
        imap_session.rename_folder("INBOX.Lists", "INBOX.L")

    assert caught.value.code == "folder_list_failed"
    assert caught.value.fields == {"accepted": True}

    with pytest.raises(MailctlError) as caught:
        imap_session.read_folders()

    assert caught.value.fields == {}


# ----------------------------------------------------------------------------
def test_a_logout_that_fails_still_closes_the_socket(fake_imap):
    """imaplib closes the socket only after a LOGOUT that went through, so
    a connection that dropped -- the likeliest reason a read failed -- is
    shut down when the LOGOUT fails too, and the read's failure is the one
    raised. Red if a failed LOGOUT leaves the socket open (#362)."""
    fake_imap.failures["list_folders"] = IMAPClientError("dropped")
    fake_imap.failures["logout"] = OSError("broken pipe")
    session = plain_session()

    with pytest.raises(MailctlError) as caught:
        session.open()

    assert caught.value.code == "folder_list_failed"
    assert fake_imap.calls.count(("shutdown",)) == 1
    assert session.client is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method", ["list_folders", "list_sub_folders", "namespace"]
)
@pytest.mark.parametrize("logout_fails", [False, True])
def test_a_socket_error_reading_the_folders_is_coded_and_closes_it(
    fake_imap, method, logout_fails
):
    """A reset socket during the reads after login arrives as an OSError,
    not an IMAPClientError. It is raised coded, with the socket error as
    its cause so the session still reads it as a lost connection, and the
    connection is logged out -- or, that LOGOUT failing on the same dead
    socket, shut down (#362). Red if the OSError escapes uncoded (#376)."""
    fake_imap.caps.add("NAMESPACE")
    error = OSError("connection reset by peer")
    fake_imap.failures[method] = error

    if logout_fails:
        fake_imap.failures["logout"] = OSError("broken pipe")

    session = plain_session()

    with pytest.raises(MailctlError) as caught:
        session.open()

    assert caught.value.code == "folder_list_failed"
    assert caught.value.__cause__ is error
    assert connection_lost(caught.value)
    assert fake_imap.calls.count(("logout",)) == (0 if logout_fails else 1)
    assert fake_imap.calls.count(("shutdown",)) == (1 if logout_fails else 0)
    assert session.client is None


# ----------------------------------------------------------------------------
def from_criteria() -> Criteria:
    """Criteria with one test, since an empty set is refused unsent."""
    criteria = Criteria()
    criteria.add("from", "a@example.com")

    return criteria


# Each command after login, the IMAPClient call armed to fail, and the code
# the session raises. Every one of the session's calls to IMAPClient is
# here but the capability list it caches at login, the folder reads above,
# and ``uid_expunge`` / ``expunge``, which ``move`` and ``delete`` send
# inside the same ``try`` as the call armed for them.
SOCKET_ERROR_COMMANDS = [
    (
        "subscribe",
        lambda s: s.subscribe("INBOX.Lists"),
        "subscribe_folder",
        "subscription_failed",
    ),
    (
        "unsubscribe",
        lambda s: s.unsubscribe("INBOX.Lists"),
        "unsubscribe_folder",
        "subscription_failed",
    ),
    (
        "create_folder",
        lambda s: s.create_folder("INBOX.New"),
        "create_folder",
        "folder_create_failed",
    ),
    (
        "rename_folder",
        lambda s: s.rename_folder("INBOX.Lists", "INBOX.L"),
        "rename_folder",
        "folder_rename_failed",
    ),
    (
        "message_count",
        lambda s: s.message_count("INBOX"),
        "folder_status",
        "message_count_failed",
    ),
    (
        "list_status",
        lambda s: s.list_status(),
        "list_status",
        "folder_counts_failed",
    ),
    ("identity", lambda s: s.identity(), "id_", "server_identity_failed"),
    (
        "namespaces",
        lambda s: s.namespaces(),
        "namespace",
        "folder_list_failed",
    ),
    ("noop", lambda s: s.noop(), "noop", "noop_failed"),
    (
        "select",
        lambda s: s.uidvalidity("INBOX"),
        "select_folder",
        "folder_select_failed",
    ),
    (
        "search_uids",
        lambda s: s.search_uids(from_criteria(), "INBOX"),
        "search",
        "search_failed",
    ),
    (
        "raw_search",
        lambda s: s.raw_search("INBOX", "ALL"),
        "search",
        "raw_query_failed",
    ),
    (
        "sort_uids",
        lambda s: s.sort_uids("INBOX", ["DATE"]),
        "sort",
        "search_failed",
    ),
    (
        "fetch_headers",
        lambda s: s.fetch_headers([1], "INBOX"),
        "fetch",
        "fetch_failed",
    ),
    (
        "fetch_summaries",
        lambda s: s.fetch_summaries([1], "INBOX"),
        "fetch",
        "fetch_failed",
    ),
    (
        "fetch_message_headers",
        lambda s: s.fetch_message_headers("INBOX", 1),
        "fetch",
        "fetch_failed",
    ),
    (
        "add_folder_flags",
        lambda s: s.add_folder_flags("INBOX", [1], ["\\Seen"]),
        "add_flags",
        "flags_failed",
    ),
    (
        "remove_folder_flags",
        lambda s: s.remove_folder_flags("INBOX", [1], ["\\Seen"]),
        "remove_flags",
        "flags_failed",
    ),
    (
        "move",
        lambda s: (s.uidvalidity("INBOX"), s.move([1], "INBOX.Lists")),
        "move",
        "move_failed",
    ),
    (
        "copy_messages",
        lambda s: s.copy_messages("INBOX", [1], "INBOX.Lists"),
        "copy",
        "copy_failed",
    ),
    (
        "append_message",
        lambda s: s.append_message("INBOX.Lists", b"x", ["\\Seen"]),
        "append",
        "append_unconfirmed",
    ),
    (
        "delete",
        lambda s: (s.uidvalidity("INBOX"), s.delete([1])),
        "add_flags",
        "delete_failed",
    ),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("call", "method", "code"),
    [entry[1:] for entry in SOCKET_ERROR_COMMANDS],
    ids=[entry[0] for entry in SOCKET_ERROR_COMMANDS],
)
def test_a_socket_error_during_any_command_is_coded(
    imap_session, fake_imap, call, method, code
):
    """A reset socket mid-command arrives as an ``OSError``, which
    imaplib does not turn into its abort. It is raised as the command's
    own coded error, the socket error its cause, so the session still
    reads it as a lost connection and retries a read on a fresh one
    (#402). Red if any command lets the ``OSError`` through uncoded."""
    fake_imap.caps |= {"ID", "NAMESPACE", "LIST-STATUS", "SORT"}
    error = ConnectionResetError("connection reset by peer")
    fake_imap.failures[method] = error

    with pytest.raises(MailctlError) as caught:
        call(imap_session)

    assert caught.value.code == code
    assert caught.value.__cause__ is error
    assert connection_lost(caught.value)


# ----------------------------------------------------------------------------
def test_calling_a_method_before_open_fails_clearly():
    session = plain_session()

    with pytest.raises(MailctlError, match="IMAP session is not open"):
        session.search_uids(Criteria(), "INBOX")


# ----------------------------------------------------------------------------
def test_close_is_safe_to_call_twice(imap_session, fake_imap):
    """Cleanup runs on the error path too, where the socket may be gone."""
    imap_session.close()
    imap_session.close()

    assert fake_imap.names().count("logout") == 1


# ----------------------------------------------------------------------------
def test_the_session_works_as_a_context_manager(fake_imap):
    with plain_session() as session:
        assert session.delimiter == "."

    assert "logout" in fake_imap.names()


# ----------------------------------------------------------------------------
def test_the_progress_callback_receives_steps_instead_of_printing(fake_imap):
    """The core returns data and reports through a callback; only the CLI
    prints (CONVENTIONS.md). A second front-end depends on that holding."""
    seen = []

    plain_session(progress=seen.append).open()

    assert any("connecting to" in line for line in seen)
    assert any("delimiter" in line for line in seen)


# ############################################################################
# Search and the post-filter
# ############################################################################


# ----------------------------------------------------------------------------
def test_search_rejects_an_imap_hit_that_fails_the_strict_comparison(
    imap_session, fake_imap
):
    """The gap between IMAP SEARCH and Sieve, closed in Python.

    IMAP can only substring-match, so searching for the longest literal of
    ``*@lists.example.com`` returns both messages below. Only the bare
    address satisfies Sieve's whole-value ``:matches``; the one with a
    display name must be dropped, or the retroactive pass moves mail the
    server-side filter will leave alone.
    """
    fake_imap.messages = {
        1: message("Announce <announce@lists.example.com>"),
        2: message("announce@lists.example.com"),
        3: message("someone@other.example.com"),
    }

    criteria = Criteria(compare="matches")
    criteria.add("from", "*@lists.example.com")

    found = matching(imap_session, criteria, "INBOX")

    assert [item.uid for item in found] == [2]

    # The IMAP side really was broader -- all three were fetched.
    assert ("fetch", (1, 2, 3)) in fake_imap.calls


# ----------------------------------------------------------------------------
def test_search_rejects_a_substring_hit_under_compare_is(
    imap_session, fake_imap
):
    """``--compare is`` is exact; IMAP's SUBJECT key is not."""
    fake_imap.messages = {
        1: message("a@example.com", subject="Re: Weekly Report"),
        2: message("a@example.com", subject="Weekly Report"),
    }

    criteria = Criteria(compare="is")
    criteria.add("subject", "Weekly Report")

    assert [
        item.uid for item in matching(imap_session, criteria, "INBOX")
    ] == [2]


# ----------------------------------------------------------------------------
def test_the_session_searches_by_the_key_alone_and_narrows_nothing(
    imap_session, fake_imap
):
    """The re-check left the component (ADR 0007): it needs only a search
    key, and hands back every candidate the server matched."""
    fake_imap.messages = {
        1: message("a@example.com"),
        2: message("b@example.com"),
    }

    class KeyOnly:
        def imap_search_key(self):
            return [["FROM", "a@example.com"]]

    uids = imap_session.search_uids(KeyOnly(), "INBOX")
    fetched = imap_session.fetch_headers(uids, "INBOX")

    assert uids == [1, 2]
    assert [item.summary.uid for item in fetched] == [1, 2]
    assert fetched[1].headers["From"] == "b@example.com"


# ----------------------------------------------------------------------------
def selects(fake_imap) -> list[str]:
    """Every folder the double was asked to select, in order."""
    return [call[1] for call in fake_imap.calls if call[0] == "select_folder"]


# ----------------------------------------------------------------------------
def test_a_fetch_selects_its_own_folder_rather_than_trusting_the_last(
    imap_session, fake_imap
):
    """A fetch names its folder: after a search elsewhere it selects the
    one it was given, and right after a search of the same folder it
    sends nothing more."""
    fake_imap.messages = {1: message("a@example.com")}

    class KeyOnly:
        def imap_search_key(self):
            return [["ALL"]]

    uids = imap_session.search_uids(KeyOnly(), "INBOX")
    imap_session.fetch_headers(uids, "INBOX")

    assert selects(fake_imap) == ["INBOX"]

    imap_session.fetch_summaries(uids, "INBOX.Lists")
    imap_session.fetch_headers(uids, "INBOX")

    assert selects(fake_imap) == ["INBOX", "INBOX.Lists", "INBOX"]


# ----------------------------------------------------------------------------
def test_a_new_connection_selects_before_it_fetches(imap_session, fake_imap):
    """A reconnect starts with nothing selected, whatever the last
    connection had."""
    fake_imap.messages = {1: message("a@example.com")}
    imap_session.fetch_headers([1], "INBOX")

    imap_session.close()
    imap_session.open()
    imap_session.fetch_headers([1], "INBOX")

    assert selects(fake_imap) == ["INBOX", "INBOX"]


# ----------------------------------------------------------------------------
def test_search_returns_nothing_without_fetching_when_imap_found_nothing(
    imap_session, fake_imap
):
    criteria = Criteria()
    criteria.add("from", "nobody@example.com")

    assert matching(imap_session, criteria, "INBOX") == []
    assert "fetch" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_a_matched_message_carries_its_decoded_summary(
    imap_session, fake_imap
):
    fake_imap.messages = {
        7: b"From: =?utf-8?q?Jos=C3=A9?= <j@example.com>\r\n"
        b"Subject: Hola\r\n\r\n"
    }

    criteria = Criteria()
    criteria.add("from", "j@example.com")

    found = matching(imap_session, criteria, "INBOX")

    assert found[0].sender == "José <j@example.com>"
    assert found[0].subject == "Hola"
    assert found[0].date == "2026-02-03 04:05:06"
    assert found[0].folder == "INBOX"


# ----------------------------------------------------------------------------
def test_a_raw_utf8_header_is_summarized_as_its_text(imap_session, fake_imap):
    """RFC 6532: an 8-bit header is UTF-8, not replacement characters (#97)."""
    fake_imap.messages = {
        7: "From: zoë@exemple.fr\r\nSubject: café\r\n\r\n".encode()
    }

    criteria = Criteria()
    criteria.add("from", "zoë@exemple.fr")

    found = matching(imap_session, criteria, "INBOX")

    assert found[0].sender == "zoë@exemple.fr"
    assert found[0].subject == "café"


# ----------------------------------------------------------------------------
def test_a_header_that_is_not_utf8_is_summarized_as_before(
    imap_session, fake_imap
):
    """Latin-1 bytes still read as replacement characters, and never raise."""
    fake_imap.messages = {7: b"From: Jos\xe9 <j@example.com>\r\n\r\n"}

    criteria = Criteria()
    criteria.add("from", "j@example.com")

    found = matching(imap_session, criteria, "INBOX")

    assert found[0].sender == "Jos\ufffd <j@example.com>"


# ----------------------------------------------------------------------------
def test_a_search_failure_names_the_folder(imap_session, fake_imap):
    fake_imap.messages = {1: message("a@example.com")}
    fake_imap.failures["search"] = IMAPClientError("SEARCH rejected")

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    with pytest.raises(MailctlError, match=r"search in 'INBOX' failed"):
        matching(imap_session, criteria, "INBOX")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["no such mailbox", "no such mailbox."])
def test_selecting_a_missing_folder_points_at_the_folders_command(
    imap_session, fake_imap, said
):
    """Folder names are discovered, so the error has to say where to look.
    Red if a server's own full stop is followed by a second."""
    fake_imap.failures["select_folder"] = IMAPClientError(said)

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    with pytest.raises(MailctlError, match="cannot open folder") as caught:
        matching(imap_session, criteria, "INBOX.Nope")

    # The session names the operation; the CLI names the command (#183).
    assert "mailctl" not in str(caught.value)
    assert caught.value.code == "folder_unopenable"
    assert error_text(caught.value).endswith(
        "-- no such mailbox. Run 'mailctl folder list' to see the exact names "
        "this server uses."
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mark", [b"\\Noselect", b"\\NonExistent"])
def test_opening_a_folder_that_only_holds_folders_says_so(
    imap_session, fake_imap, mark
):
    """#711: red if the server's "doesn't exist" is passed on for a folder
    the folder list shows."""
    fake_imap.listing.append(((mark,), b".", b"INBOX.Money"))
    imap_session.read_folders()
    fake_imap.failures["select_folder"] = IMAPClientError("no such mailbox")

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    with pytest.raises(MailctlError) as caught:
        matching(imap_session, criteria, "INBOX.Money")

    assert caught.value.code == "folder_unopenable"
    assert error_text(caught.value) == (
        "cannot open folder 'INBOX.Money': it exists only as a parent of "
        "other folders, so it holds no mail."
    )


# ############################################################################
# Plan / execute
# ############################################################################


# ----------------------------------------------------------------------------
def test_planning_never_writes_anything(imap_session, fake_imap):
    """A dry run is a plan that is not executed, not a flag threaded down.

    The mailbox is opened read-only while planning, so building a plan is
    safe even when the caller then decides against it.
    """
    fake_imap.messages = {1: message("a@example.com")}

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    plan = plan_actions(
        imap_session,
        criteria,
        "INBOX",
        destination="INBOX.Lists",
        flags=["\\Seen"],
    )

    assert plan.count == 1
    assert ("select_folder", "INBOX", True) in fake_imap.calls

    mutations = {"add_flags", "move", "copy", "expunge", "uid_expunge"}
    assert mutations.isdisjoint(fake_imap.names())


# ----------------------------------------------------------------------------
def test_execute_flags_before_it_moves(imap_session, fake_imap):
    """A move invalidates the UIDs, so the order is load-bearing."""
    fake_imap.messages = {1: message("a@example.com")}

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    plan = plan_actions(
        imap_session,
        criteria,
        "INBOX",
        destination="INBOX.Lists",
        flags=["\\Seen"],
    )
    result = imap_session.execute(plan)

    names = fake_imap.names()

    assert names.index("add_flags") < names.index("move")
    assert ("add_flags", (1,), (b"\\Seen",)) in fake_imap.calls
    assert ("move", (1,), "INBOX.Lists") in fake_imap.calls
    assert result.flagged == 1
    assert result.moved == 1
    assert result.deleted == 0


# ----------------------------------------------------------------------------
def test_execute_reopens_the_folder_writable(imap_session, fake_imap):
    fake_imap.messages = {1: message("a@example.com")}

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    imap_session.execute(plan_actions(imap_session, criteria, "INBOX"))

    assert ("select_folder", "INBOX", False) in fake_imap.calls


# ----------------------------------------------------------------------------
def test_execute_on_an_empty_plan_touches_nothing(imap_session, fake_imap):
    plan = MailActionPlan(
        source="INBOX",
        destination="INBOX.Lists",
        flags=["\\Seen"],
        discard=False,
        messages=[],
    )

    result = imap_session.execute(plan)

    assert result == type(result)()
    assert "select_folder" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_discard_deletes_and_never_moves(imap_session, fake_imap):
    fake_imap.messages = {1: message("a@example.com")}

    criteria = Criteria()
    criteria.add("from", "a@example.com")

    plan = plan_actions(
        imap_session,
        criteria,
        "INBOX",
        destination="INBOX.Lists",
        discard=True,
    )
    result = imap_session.execute(plan)

    assert result.deleted == 1
    assert result.moved == 0
    assert "move" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_the_move_falls_back_to_copy_and_expunge_without_the_capability(
    imap_session, fake_imap
):
    """RFC 6851 MOVE is atomic; the fallback has to be exactly equivalent.

    UID EXPUNGE is used when UIDPLUS is advertised so a concurrent client's
    deleted mail is not expunged along with ours.
    """
    fake_imap.caps = {"UIDPLUS"}

    assert imap_session.move([1, 2], "INBOX.Lists") == 2

    assert ("copy", (1, 2), "INBOX.Lists") in fake_imap.calls
    assert ("add_flags", (1, 2), (b"\\Deleted",)) in fake_imap.calls
    assert ("uid_expunge", (1, 2)) in fake_imap.calls
    assert "expunge" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_the_move_fallback_uses_a_plain_expunge_without_uidplus(
    imap_session, fake_imap
):
    fake_imap.caps = set()

    imap_session.move([1], "INBOX.Lists")

    assert "expunge" in fake_imap.names()
    assert "uid_expunge" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_a_move_failure_names_the_destination(imap_session, fake_imap):
    fake_imap.failures["move"] = IMAPClientError("over quota")

    with pytest.raises(MailctlError, match=r"move messages to 'INBOX.Lists'"):
        imap_session.move([1], "INBOX.Lists")


# ----------------------------------------------------------------------------
def test_moving_or_deleting_nothing_is_a_no_op(imap_session, fake_imap):
    assert imap_session.move([], "INBOX.Lists") == 0
    assert imap_session.delete([]) == 0
    assert fake_imap.calls == [("login", "user@example.com")]


# ############################################################################
# Plan reporting
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("source", "destination", "discard", "moves"),
    [
        pytest.param("INBOX", "INBOX.Lists", False, True, id="a-real-move"),
        pytest.param("INBOX", "", False, False, id="no-destination"),
        pytest.param("INBOX", "INBOX", False, False, id="same-folder"),
        pytest.param("INBOX", "inbox", False, False, id="same-folder-cased"),
        pytest.param("INBOX", "INBOX.Lists", True, False, id="discard-wins"),
    ],
)
def test_a_plan_knows_whether_it_relocates_mail(
    source, destination, discard, moves
):
    """The CLI's confirmation prompt escalates on this, so it must be right."""
    plan = MailActionPlan(
        source=source,
        destination=destination,
        flags=[],
        discard=discard,
        messages=[summary(1)],
    )

    assert plan.moves is moves


# ----------------------------------------------------------------------------
def test_a_plan_reports_its_size_and_uids():
    plan = MailActionPlan(
        source="INBOX",
        destination="",
        flags=[],
        discard=False,
        messages=[summary(3), summary(1)],
    )

    assert plan.count == 2
    assert plan.uids == [3, 1]
    assert plan.is_empty is False


# ----------------------------------------------------------------------------
def test_an_empty_plan_reports_itself_as_empty():
    plan = MailActionPlan(
        source="INBOX", destination="", flags=[], discard=False, messages=[]
    )

    assert plan.is_empty is True
    assert plan.count == 0
    assert plan.uids == []


# ############################################################################
# Chunked bulk operations (#24)
# ############################################################################

MANY = 600  # three chunks: 250, 250, 100


# ----------------------------------------------------------------------------
def big_plan(**kwargs) -> MailActionPlan:
    fields = {"source": "INBOX", "destination": "INBOX.Lists", "flags": []}
    fields.update(kwargs)

    return MailActionPlan(
        discard=fields.pop("discard", False),
        messages=[summary(uid) for uid in range(1, MANY + 1)],
        **fields,
    )


# ----------------------------------------------------------------------------
def chunk_sizes(fake_imap, name: str) -> list[int]:
    return [len(call[1]) for call in fake_imap.calls if call[0] == name]


# ----------------------------------------------------------------------------
def test_the_worst_case_chunk_fits_the_command_line_budget():
    """RFC 7162 section 4: keep a command line to about 8192 octets.

    IMAPClient writes a UID set as every UID joined by commas, so the
    worst case is a chunk of the largest UID IMAP allows (2**32 - 1).
    1000 octets are kept for the tag, the command, and a long folder
    name. Red if the chunk is raised past what the line can carry.
    """
    from imapclient.imapclient import join_message_ids

    worst = join_message_ids([2**32 - 1] * BULK_CHUNK)

    assert len(worst) + 1000 <= 8192


# ----------------------------------------------------------------------------
def test_a_large_move_goes_out_in_chunks_each_flagged_first(
    imap_session, fake_imap
):
    result = imap_session.execute(big_plan(flags=["\\Seen"]))

    assert result.moved == MANY
    assert result.flagged == MANY
    assert chunk_sizes(fake_imap, "move") == [250, 250, 100]
    assert chunk_sizes(fake_imap, "add_flags") == [250, 250, 100]

    writes = [
        name for name in fake_imap.names() if name in ("add_flags", "move")
    ]

    assert writes == ["add_flags", "move"] * 3


# ----------------------------------------------------------------------------
def test_a_large_delete_is_chunked_too(imap_session, fake_imap):
    result = imap_session.execute(big_plan(discard=True, destination=""))

    assert result.deleted == MANY
    assert chunk_sizes(fake_imap, "uid_expunge") == [250, 250, 100]


# ----------------------------------------------------------------------------
def test_the_copy_fallback_is_chunked(imap_session, fake_imap):
    fake_imap.caps = {"UIDPLUS"}

    imap_session.execute(big_plan())

    assert chunk_sizes(fake_imap, "copy") == [250, 250, 100]
    assert chunk_sizes(fake_imap, "uid_expunge") == [250, 250, 100]


# ----------------------------------------------------------------------------
def test_the_header_fetch_for_a_broad_search_is_chunked(
    imap_session, fake_imap
):
    fake_imap.messages = {
        uid: message("list@example.com") for uid in range(1, MANY + 1)
    }
    criteria = Criteria()
    criteria.add("From", "list@example.com")

    found = matching(imap_session, criteria, "INBOX")

    assert len(found) == MANY
    assert chunk_sizes(fake_imap, "fetch") == [250, 250, 100]


# ----------------------------------------------------------------------------
def fail_on_call(fake_imap, name: str, number: int):
    """Make the ``number``th call to ``name`` raise, and only that one."""
    original = getattr(fake_imap, name)
    seen = []

    def flaky(*args, **kwargs):
        seen.append(1)

        if len(seen) == number:
            raise IMAPClientError("line too long")

        return original(*args, **kwargs)

    setattr(fake_imap, name, flaky)


# ----------------------------------------------------------------------------
def test_a_failure_part_way_reports_what_completed_and_stops(
    imap_session, fake_imap
):
    fail_on_call(fake_imap, "move", 2)

    with pytest.raises(PartialExecution) as caught:
        imap_session.execute(big_plan())

    assert caught.value.result.moved == 250
    assert caught.value.total == MANY
    assert caught.value.fields == {
        "done": list(range(1, 251)),
        "failed": list(range(251, 501)),
        "left": list(range(501, 601)),
    }
    assert chunk_sizes(fake_imap, "move") == [250]

    message = str(caught.value)

    assert "250 of 600" in message
    assert "Re-running the same command is safe" in message
    assert "not yet removed from the source" not in message


# ----------------------------------------------------------------------------
def test_a_failure_in_the_copy_fallback_warns_of_duplicates(
    imap_session, fake_imap
):
    fake_imap.caps = {"UIDPLUS"}
    fail_on_call(fake_imap, "copy", 2)

    with pytest.raises(PartialExecution) as caught:
        imap_session.execute(big_plan())

    message = str(caught.value)

    # Re-running copies the failed batch again, so "safe" would be false.
    assert "not yet removed from the source" in message
    assert "is safe" not in message
    assert "copies them again" in message
    assert "'INBOX.Lists'" in message


# ----------------------------------------------------------------------------
def test_copying_leaves_the_originals_in_chunks(imap_session, fake_imap):
    """COPY only, per chunk: red if anything flags ``\\Deleted`` or
    expunges, which is a move."""
    uids = list(range(1, MANY + 1))

    assert imap_session.copy_messages("INBOX", uids, "INBOX.Lists") == MANY
    assert chunk_sizes(fake_imap, "copy") == [250, 250, 100]
    assert not {"move", "add_flags", "expunge", "uid_expunge"} & set(
        fake_imap.names()
    )


# ----------------------------------------------------------------------------
def test_a_copy_failing_part_way_says_how_many_were_copied(
    imap_session, fake_imap
):
    fail_on_call(fake_imap, "copy", 2)

    with pytest.raises(MailctlError) as caught:
        imap_session.copy_messages(
            "INBOX", list(range(1, MANY + 1)), "INBOX.Lists"
        )

    message = str(caught.value)

    assert "copy messages to 'INBOX.Lists'" in message
    assert "250 of 600 were copied" in message
    assert "a second time" in message


# ----------------------------------------------------------------------------
def test_appending_sends_the_bytes_and_flags_once(imap_session, fake_imap):
    """And selects nothing, so the folder being read stays selected."""
    before = len(fake_imap.calls)

    imap_session.append_message("INBOX.Lists", b"A: b\r\n\r\nc", ["\\Seen"])

    assert fake_imap.calls[before:] == [
        ("append", "INBOX.Lists", b"A: b\r\n\r\nc", (b"\\Seen",))
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (IMAPClientError("append failed: NO over quota"), "append_failed"),
        (IMAPClientAbortError("socket error: EOF"), "append_unconfirmed"),
        (TimeoutError("timed out"), "append_unconfirmed"),
    ],
    ids=["refused", "hung-up", "silent"],
)
def test_an_append_with_no_answer_is_told_apart_from_a_refused_one(
    imap_session, fake_imap, error, code
):
    """A refused message is not in the folder; one unanswered may be. Neither
    says to try again, which a user would read as sending again."""
    fake_imap.failures["append"] = error

    with pytest.raises(MailctlError) as caught:
        imap_session.append_message("INBOX.Lists", b"x", [])

    message = str(caught.value)

    assert caught.value.code == code
    assert "a copy of the message in 'INBOX.Lists'" in message
    assert ("may be there" in message) is (code == "append_unconfirmed")
    assert "again" not in message
    assert fake_imap.socket_timeouts == [
        imap_client.WRITE_TIMEOUT,
        imap_client.READ_TIMEOUT,
    ]


# ----------------------------------------------------------------------------
def test_removing_one_message_expunges_that_uid_alone(imap_session, fake_imap):
    """Red if a plain EXPUNGE is sent, which takes every message marked as
    deleted with it."""
    before = len(fake_imap.calls)

    imap_session.remove_message("INBOX.Drafts", 7, None)

    assert fake_imap.calls[before:] == [
        ("select_folder", "INBOX.Drafts", False),
        ("add_flags", (7,), (b"\\Deleted",)),
        ("uid_expunge", (7,)),
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("caps", "validity", "code"),
    [
        ({"MOVE"}, None, "remove_unsupported"),
        ({"UIDPLUS"}, 1, "uidvalidity_changed"),
    ],
)
def test_a_removal_that_cannot_be_exact_marks_nothing(
    imap_session, fake_imap, caps, validity, code
):
    """Red if the message is marked as deleted first: the next client to
    expunge the folder would remove it."""
    fake_imap.caps = caps

    with pytest.raises(MailctlError) as caught:
        imap_session.remove_message("INBOX.Drafts", 7, validity)

    assert caught.value.code == code
    assert not {"add_flags", "uid_expunge", "expunge"} & set(fake_imap.names())


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (IMAPClientError("NO not allowed"), "remove_failed"),
        (IMAPClientAbortError("socket error: EOF"), "remove_unconfirmed"),
        (TimeoutError("timed out"), "remove_unconfirmed"),
    ],
)
def test_a_removal_with_no_answer_is_told_apart_from_a_refused_one(
    imap_session, fake_imap, monkeypatch, error, code
):
    def refuse(_uids):
        raise error

    monkeypatch.setattr(fake_imap, "uid_expunge", refuse)

    with pytest.raises(MailctlError) as caught:
        imap_session.remove_message("INBOX.Drafts", 7, None)

    assert caught.value.code == code


# ----------------------------------------------------------------------------
def test_one_message_s_flags_are_read_on_a_fresh_selection(
    imap_session, fake_imap
):
    """Though the folder is selected already: a flag the server took only
    for that selection is not kept, and the numbering may have changed.
    Red if the selection held is reused."""
    fake_imap.messages = {7: b"A: b\r\n\r\nc"}
    fake_imap.flags = {7: (b"\\Answered",)}
    before_validity = imap_session.uidvalidity("INBOX")
    fake_imap.uidvalidity["INBOX"] = before_validity + 1
    before = len(fake_imap.calls)

    assert imap_session.fetch_message_flags("INBOX", 7) == ("\\Answered",)
    assert fake_imap.calls[before:] == [
        ("select_folder", "INBOX", True),
        ("fetch", (7,)),
    ]
    assert imap_session.uidvalidity("INBOX") == before_validity + 1


# ----------------------------------------------------------------------------
def test_the_flags_of_a_message_that_is_gone_are_none(imap_session, fake_imap):
    """None, and not the empty flags of a message that has none."""
    fake_imap.messages = {7: b"A: b\r\n\r\nc"}
    transport = mxroute(imap=imap_session).transport

    assert transport.message_flags("INBOX", 7) == ()
    assert transport.message_flags("INBOX", 8) is None


# ----------------------------------------------------------------------------
def test_copying_nothing_is_a_no_op(imap_session, fake_imap):
    assert imap_session.copy_messages("INBOX", [], "INBOX.Lists") == 0
    assert fake_imap.calls == [("login", "user@example.com")]


# ----------------------------------------------------------------------------
def test_a_partial_delete_says_re_running_is_safe(imap_session, fake_imap):
    fail_on_call(fake_imap, "uid_expunge", 2)

    with pytest.raises(PartialExecution, match="is safe"):
        imap_session.execute(big_plan(discard=True, destination=""))


# ----------------------------------------------------------------------------
def test_a_failure_in_the_first_chunk_is_the_plain_error(
    imap_session, fake_imap
):
    """Nothing completed, so there is no partial state to describe -- but
    which messages were being sent, and which never were, is still said."""
    fail_on_call(fake_imap, "move", 1)

    with pytest.raises(MailctlError) as caught:
        imap_session.execute(big_plan())

    assert not isinstance(caught.value, PartialExecution)
    assert caught.value.code == "move_failed"
    assert caught.value.fields == {
        "done": [],
        "failed": list(range(1, 251)),
        "left": list(range(251, 601)),
    }


# ----------------------------------------------------------------------------
def test_a_failure_moving_one_message_carries_no_fields(
    imap_session, fake_imap
):
    """The v1 promise: one message's error document stays as it was."""
    fail_on_call(fake_imap, "move", 1)
    plan = MailActionPlan("INBOX", "INBOX.Lists", [], False, [summary(1)])

    with pytest.raises(MailctlError) as caught:
        imap_session.execute(plan)

    assert (caught.value.code, dict(caught.value.fields)) == (
        "move_failed",
        {},
    )


# ############################################################################
# Setting and clearing flags by UID (#150)
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "call"),
    [
        ("add_folder_flags", "add_flags"),
        ("remove_folder_flags", "remove_flags"),
    ],
)
def test_a_flag_store_selects_its_folder_writable_and_sends_one_sign(
    imap_session, fake_imap, method, call
):
    """Red if the folder is opened read-only (the server refuses STORE),
    or if a method sends the other sign's STORE."""
    getattr(imap_session, method)("INBOX.Lists", [3, 4], ["\\Seen", "$Todo"])

    assert fake_imap.calls[-2:] == [
        ("select_folder", "INBOX.Lists", False),
        (call, (3, 4), (b"\\Seen", b"$Todo")),
    ]
    other = "remove_flags" if call == "add_flags" else "add_flags"

    assert other not in fake_imap.names()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["add_folder_flags", "remove_folder_flags"])
def test_a_flag_store_with_nothing_to_do_sends_nothing(
    imap_session, fake_imap, method
):
    before = list(fake_imap.calls)

    getattr(imap_session, method)("INBOX", [], ["\\Seen"])
    getattr(imap_session, method)("INBOX", [1], [])

    assert fake_imap.calls == before


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "call", "verb"),
    [
        ("add_folder_flags", "add_flags", "set"),
        ("remove_folder_flags", "remove_flags", "clear"),
    ],
)
def test_a_refused_flag_store_names_the_folder(
    imap_session, fake_imap, method, call, verb
):
    fake_imap.failures[call] = IMAPClientError("STORE failed")

    with pytest.raises(
        MailctlError, match=f"could not {verb} flags in 'INBOX'"
    ):
        getattr(imap_session, method)("INBOX", [1], ["\\Flagged"])


# ----------------------------------------------------------------------------
def test_a_large_flag_store_goes_out_in_chunks(imap_session, fake_imap):
    imap_session.remove_folder_flags(
        "INBOX", list(range(1, MANY + 1)), ["\\Seen"]
    )

    assert chunk_sizes(fake_imap, "remove_flags") == [250, 250, 100]


# ############################################################################
# A write held to a UIDVALIDITY (#773)
# ############################################################################

# Each write by UID, given the UIDVALIDITY its UIDs are valid under.
PINNED_WRITES = {
    "set": lambda s, pin: s.add_folder_flags("INBOX", [1], ["\\Seen"], pin),
    "clear": lambda s, pin: s.remove_folder_flags(
        "INBOX", [1], ["\\Seen"], pin
    ),
    "copy": lambda s, pin: s.copy_messages("INBOX", [1], "INBOX.Lists", pin),
    "move": lambda s, pin: s.execute(pinned_plan(pin)),
    "delete": lambda s, pin: s.execute(pinned_plan(pin, discard=True)),
}

each_write = pytest.mark.parametrize(
    "write", PINNED_WRITES.values(), ids=PINNED_WRITES
)


# ----------------------------------------------------------------------------
def pinned_plan(pin, discard=False) -> MailActionPlan:
    return MailActionPlan(
        "INBOX",
        "" if discard else "INBOX.Lists",
        ["\\Flagged"],
        discard,
        [summary(1)],
        pin,
    )


# ----------------------------------------------------------------------------
def sent_after_select(fake_imap) -> list[str]:
    """What went out after the last SELECT, which is the write's own."""
    names = fake_imap.names()

    return names[len(names) - names[::-1].index("select_folder") :]


# ----------------------------------------------------------------------------
@each_write
def test_a_write_is_refused_by_its_own_select(imap_session, fake_imap, write):
    """The folder is open with the expected value, and is then remade. Red
    if the write trusts the open one, or anything is sent after the SELECT
    that says otherwise."""
    fake_imap.uidvalidity["INBOX"] = 7
    assert imap_session.uidvalidity("INBOX") == 7
    fake_imap.uidvalidity["INBOX"] = 8

    with pytest.raises(MailctlError) as caught:
        write(imap_session, 7)

    assert caught.value.code == "uidvalidity_changed"
    assert caught.value.fields == {
        "folder": "INBOX",
        "given": 7,
        "current": 8,
        "operation": "mail search",
    }
    assert sent_after_select(fake_imap) == []


# ----------------------------------------------------------------------------
@each_write
def test_a_write_is_refused_where_the_value_is_no_longer_reported(
    imap_session, fake_imap, write
):
    fake_imap.uidvalidity["INBOX"] = None

    with pytest.raises(MailctlError) as caught:
        write(imap_session, 7)

    assert caught.value.code == "no_uidvalidity"
    assert sent_after_select(fake_imap) == []


# ----------------------------------------------------------------------------
@each_write
@pytest.mark.parametrize("pin", [7, None])
def test_a_write_goes_out_on_the_select_that_was_checked(
    imap_session, fake_imap, write, pin
):
    """Red if a matching value, or none, stops the write."""
    fake_imap.uidvalidity["INBOX"] = 7
    write(imap_session, pin)

    assert sent_after_select(fake_imap)


# ----------------------------------------------------------------------------
def test_each_batch_is_held_to_the_value(imap_session, fake_imap, monkeypatch):
    """The folder is remade after the first of three batches. Red if a later
    one goes out, or the error says that any of it may have been."""
    fake_imap.uidvalidity["INBOX"] = 7
    move = fake_imap.move

    def then_remade(uids, destination):
        move(uids, destination)
        fake_imap.uidvalidity["INBOX"] = 8

    monkeypatch.setattr(fake_imap, "move", then_remade)

    with pytest.raises(PartialExecution) as caught:
        imap_session.execute(big_plan(uidvalidity=7))

    assert chunk_sizes(fake_imap, "move") == [250]
    assert caught.value.result.moved == 250
    assert caught.value.fields["given"] == 7
    assert caught.value.fields["failed"] == []
    assert caught.value.fields["left"] == list(range(251, MANY + 1))
    assert "may be partly applied" not in str(caught.value)
    assert "later batches were not touched" in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "write"),
    [
        (
            "add_flags",
            lambda s, uids: s.add_folder_flags("INBOX", uids, ["\\Seen"], 7),
        ),
        (
            "remove_flags",
            lambda s, uids: s.remove_folder_flags(
                "INBOX", uids, ["\\Seen"], 7
            ),
        ),
        (
            "copy",
            lambda s, uids: s.copy_messages("INBOX", uids, "INBOX.Lists", 7),
        ),
    ],
    ids=["set", "clear", "copy"],
)
def test_each_batch_of_flags_or_copies_is_held_to_the_value(
    imap_session, fake_imap, monkeypatch, name, write
):
    """As above, for the writes that are not a mail plan's. Red if one
    SELECT serves every batch."""
    fake_imap.uidvalidity["INBOX"] = 7
    send = getattr(fake_imap, name)

    def then_remade(*args):
        send(*args)
        fake_imap.uidvalidity["INBOX"] = 8

    monkeypatch.setattr(fake_imap, name, then_remade)

    with pytest.raises(MailctlError) as caught:
        write(imap_session, list(range(1, MANY + 1)))

    assert chunk_sizes(fake_imap, name) == [250]
    assert caught.value.code == "partial_execution"
    assert caught.value.fields == {
        "folder": "INBOX",
        "given": 7,
        "current": 8,
        "operation": "mail search",
        "done": list(range(1, 251)),
        "failed": [],
        "left": list(range(251, MANY + 1)),
    }
    assert f"250 of {MANY} message(s)" in str(caught.value)


# ----------------------------------------------------------------------------
def test_a_first_batch_refused_names_no_uids(imap_session, fake_imap):
    """An error without ``done`` changed nothing, so a caller need not ask
    which it reached."""
    fake_imap.uidvalidity["INBOX"] = 8

    with pytest.raises(MailctlError) as caught:
        imap_session.execute(big_plan(uidvalidity=7))

    assert caught.value.code == "uidvalidity_changed"
    assert "done" not in caught.value.fields


# ----------------------------------------------------------------------------
def test_uidvalidity_is_read_afresh_only_when_asked(imap_session, fake_imap):
    """Red if the plain read selects again, which would pair UIDs read from
    the open folder with the value of its replacement."""
    fake_imap.uidvalidity["INBOX"] = 7
    imap_session.uidvalidity("INBOX")
    fake_imap.uidvalidity["INBOX"] = 8

    assert imap_session.uidvalidity("INBOX") == 7
    assert imap_session.uidvalidity("INBOX", fresh=True) == 8


# ############################################################################
# The whole NAMESPACE response (#101)
# ############################################################################


# ----------------------------------------------------------------------------
def test_every_namespace_is_read_kind_by_kind(fake_imap, imap_session):
    """All three kinds, in the server's order; bytes decoded, a missing
    delimiter kept as None rather than guessed."""
    fake_imap.caps.add("NAMESPACE")
    fake_imap.namespace_response = (
        (("", "."), (b"INBOX.", b".")),
        None,
        ((b"#shared", None),),
    )

    assert imap_session.namespaces() == (
        (("", "."), ("INBOX.", ".")),
        (),
        (("#shared", None),),
    )
    assert records.mail_namespaces(imap_session.namespaces())[-1].kind == (
        "shared"
    )


# ----------------------------------------------------------------------------
def test_a_server_without_namespace_is_not_asked(fake_imap, imap_session):
    before = fake_imap.names().count("namespace")

    assert imap_session.namespaces() == ((), (), ())
    assert fake_imap.names().count("namespace") == before


# ----------------------------------------------------------------------------
def test_a_refused_namespace_is_empty(fake_imap, imap_session):
    """Like ID, the response is advisory; not getting one is ordinary."""
    fake_imap.caps.add("NAMESPACE")
    fake_imap.failures["namespace"] = IMAPClientError("BAD")

    assert imap_session.namespaces() == ((), (), ())


# ############################################################################
# Sorting (#159)
# ############################################################################


# ----------------------------------------------------------------------------
def test_sort_examines_the_folder_and_sends_one_sort(imap_session, fake_imap):
    fake_imap.caps.add("SORT")
    fake_imap.messages = {1: b"x" * 50, 2: b"x" * 10, 3: b"x" * 30}
    criteria = Criteria()
    criteria.add("From", "a@example.com")

    uids = imap_session.sort_uids("INBOX", ["REVERSE", "SIZE"], criteria)

    assert uids == [1, 3, 2]
    assert ("select_folder", "INBOX", True) in fake_imap.calls
    assert fake_imap.calls[-1] == (
        "sort",
        ("REVERSE", "SIZE"),
        [["FROM", "a@example.com"]],
        "UTF-8",
    )


# ----------------------------------------------------------------------------
def test_sort_takes_a_raw_expression_or_everything(imap_session, fake_imap):
    fake_imap.caps.add("SORT")

    imap_session.sort_uids("INBOX", ["ARRIVAL"], expression="UNSEEN")
    imap_session.sort_uids("INBOX", ["DATE"])

    sorts = [call for call in fake_imap.calls if call[0] == "sort"]

    assert sorts == [
        ("sort", ("ARRIVAL",), "UNSEEN", "UTF-8"),
        ("sort", ("DATE",), "ALL", "UTF-8"),
    ]


# ----------------------------------------------------------------------------
def test_a_non_ascii_raw_expression_is_refused_before_sorting(
    imap_session, fake_imap
):
    fake_imap.caps.add("SORT")

    with pytest.raises(MailctlError, match="non-ASCII"):
        imap_session.sort_uids("INBOX", ["SIZE"], expression="SUBJECT café")

    assert "sort" not in fake_imap.names()


# ----------------------------------------------------------------------------
def test_a_refused_sort_names_the_folder(imap_session, fake_imap):
    """A server without SORT is not meant to be asked; if it is, the
    library's refusal comes back as mailctl's error, naming the folder."""
    with pytest.raises(MailctlError, match="sort in 'INBOX' failed"):
        imap_session.sort_uids("INBOX", ["SIZE"])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "reverse", "expected"),
    [
        ("size", False, ["SIZE"]),
        ("size", True, ["REVERSE", "SIZE"]),
        ("sent", False, ["DATE"]),
        ("received", True, ["REVERSE", "ARRIVAL"]),
    ],
)
def test_a_neutral_order_is_sent_as_rfc_5256_criteria(key, reverse, expected):
    """``sent`` is the Date header (DATE); ``received`` is INTERNALDATE
    (ARRIVAL) -- swapping the two would sort by the wrong clock."""
    order = utilities.messages.SortOrder(key, reverse)

    assert records.sort_criteria(order) == expected


# ############################################################################
# The capabilities the component behaves differently without (#19)
# ############################################################################


# ----------------------------------------------------------------------------
def checked_in_source() -> set[str]:
    """Every name the component passes to ``has_capability``, from its AST.

    Walked, not listed, so a check added anywhere in the package is found
    the day it lands.
    """
    package = Path(imap_capabilities.__file__).parent
    found = set()

    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "has_capability"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                found.add(node.args[0].value)

    return found


# ----------------------------------------------------------------------------
def test_the_checked_capabilities_are_the_ones_the_source_checks():
    """Red if a ``has_capability`` check is added or dropped without the
    list a drift check reads being changed with it. MOVE is the known
    positive: the walk must see the move fallback's own check."""
    found = checked_in_source()

    assert "MOVE" in found
    assert found == imap_capabilities.CHECKED_CAPABILITIES


# ############################################################################
# UIDVALIDITY -- what a folder's UIDs are valid under
# ############################################################################


# ----------------------------------------------------------------------------
def test_uidvalidity_is_the_value_the_folders_selection_reported(
    imap_session, fake_imap
):
    """Red if the session reads another folder's value, or a stale one:
    each folder answers with its own."""
    fake_imap.uidvalidity = {"INBOX": 11, "INBOX.Lists": 22}

    assert imap_session.uidvalidity("INBOX") == 11
    assert imap_session.uidvalidity("INBOX.Lists") == 22
    assert imap_session.uidvalidity("INBOX") == 11


# ----------------------------------------------------------------------------
def test_uidvalidity_of_the_selected_folder_costs_no_round_trip(
    imap_session, fake_imap
):
    """The SELECT or EXAMINE a read already made reports it, so asking
    after a search sends nothing more. Red if it is fetched with a
    command of its own."""
    imap_session.raw_search("INBOX", "ALL")
    before = list(fake_imap.calls)

    assert imap_session.uidvalidity("INBOX") == 1727000000
    assert fake_imap.calls == before


# ----------------------------------------------------------------------------
def test_uidvalidity_of_another_folder_examines_it_and_keeps_it_selected(
    imap_session, fake_imap
):
    """One EXAMINE, read-only, which a fetch that follows then reuses."""
    imap_session.uidvalidity("INBOX.Lists")
    imap_session.fetch_summaries([1], "INBOX.Lists")

    assert fake_imap.names().count("select_folder") == 1
    assert ("select_folder", "INBOX.Lists", True) in fake_imap.calls


# ----------------------------------------------------------------------------
def test_uidvalidity_is_none_where_the_server_reported_none(
    imap_session, fake_imap
):
    fake_imap.uidvalidity["INBOX"] = None

    assert imap_session.uidvalidity("INBOX") is None


# ----------------------------------------------------------------------------
def test_uidvalidity_is_read_afresh_after_a_reconnect(imap_session, fake_imap):
    """A new connection has nothing selected, so the value is the
    server's now, not the one the last connection saw."""
    assert imap_session.uidvalidity("INBOX") == 1727000000

    fake_imap.uidvalidity["INBOX"] = 1727000001
    imap_session.close()
    imap_session.open()

    assert imap_session.uidvalidity("INBOX") == 1727000001
