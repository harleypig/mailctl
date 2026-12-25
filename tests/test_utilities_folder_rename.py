"""A folder renamed and its rules repointed (#5), driven as a front-end
would drive it.

The Sieve side is a session-level fake that keeps what it is sent, so the
read-back after a rename sees the stored script; the IMAP side is the real
``ImapSession`` over the conftest double, whose RENAME leaves the
subscription list alone as RFC 3501 section 6.3.5 says a server's does.
"""

from dataclasses import replace
from ssl import SSLError
from types import SimpleNamespace

import pytest
from imapclient.exceptions import (
    IMAPClientAbortError,
    IMAPClientError,
    LoginError,
)
from utilities_support import FakeSieveSession, mxroute

from mailctl import MailctlError, utilities
from mailctl.cli import error_text
from mailctl.components.managesieve import client as sieve_client
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE, MxrouteTransport
from mailctl.utilities.folder_rename import (
    FolderRenamePlan,
    execute_folder_rename,
    plan_folder_rename,
    verify_folder_rename,
)

# A script as it might really look: CRLF line ends, a hand comment, a
# trailing comment, tags before the folder, a disabled rule filing into a
# folder under the renamed one, and a folder whose name only starts the
# same way. Every byte not naming a moved folder must survive.
SCRIPT = (
    'require ["fileinto","imap4flags","mailbox"];\r\n'
    "# my own note, keep me\r\n"
    "# rule:[lists]\r\n"
    'if header :contains "list-id" "INBOX.Lists"\r\n'
    "{\r\n"
    '\tfileinto :create "INBOX.Lists"; # into the lists\r\n'
    "\tstop;\r\n"
    "}\r\n"
    "# rule:[github]\r\n"
    'if false # header :contains "from" "noreply@github.com"\r\n'
    "{\r\n"
    '\tfileinto   "INBOX.Lists.GitHub";\r\n'
    "}\r\n"
    "# rule:[listsy]\r\n"
    'if header :contains "subject" "x"\r\n'
    "{\r\n"
    '    fileinto "INBOX.Listsy";\r\n'
    "}\r\n"
)


class StoringSieve(FakeSieveSession):
    """The session-level Sieve fake, keeping what is stored.

    ``fail_put`` makes PUTSCRIPT fail after it has been asked, as a server
    that drops the connection mid-upload would.
    """

    def __init__(self, script):
        super().__init__(script=script)
        self.fail_put = False

    def put_script(self, name, content):
        super().put_script(name, content)

        if self.fail_put:
            raise MailctlError("PUTSCRIPT failed -- connection reset")

        self.script = content


# ----------------------------------------------------------------------------
@pytest.fixture
def sieve() -> StoringSieve:
    return StoringSieve(SCRIPT)


# ----------------------------------------------------------------------------
@pytest.fixture
def mailbox(fake_imap):
    """INBOX.Lists with a subscribed child, and a look-alike beside it."""
    fake_imap.listing += [
        ((), b".", b"INBOX.Lists.GitHub"),
        ((), b".", b"INBOX.Listsy"),
    ]
    fake_imap.subscriptions += [((), b".", b"INBOX.Lists.GitHub")]
    fake_imap.counts["INBOX.Lists"] = (360, 0, 0)

    return fake_imap


# ----------------------------------------------------------------------------
@pytest.fixture
def live(sieve, mailbox, imap_session):
    return mxroute(sieve=sieve, imap=imap_session)


# ----------------------------------------------------------------------------
def plan(live, old="Lists", new="Archive") -> FolderRenamePlan:
    return plan_folder_rename(live, old, new)


# ############################################################################
# Planning -- read-only
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_plan_names_every_folder_that_moves(live):
    result = plan(live)

    assert (result.old, result.new) == ("INBOX.Lists", "INBOX.Archive")
    assert [(m.old, m.new, m.subscribed) for m in result.moves] == [
        ("INBOX.Lists", "INBOX.Archive", True),
        ("INBOX.Lists.GitHub", "INBOX.Archive.GitHub", True),
    ]
    assert result.messages == 360


# ----------------------------------------------------------------------------
@pytest.fixture
def parent(fake_imap, sieve):
    """Money, listed only as the parent of Money.Shop, beside INBOX.Money,
    which holds mail. The server has no count for a folder that is not
    there, so asking for one fails, as Dovecot's STATUS does."""
    fake_imap.listing += [
        ((b"\\Noselect",), b".", b"Money"),
        ((), b".", b"Money.Shop"),
        ((), b".", b"INBOX.Money"),
    ]
    asked = fake_imap.folder_status

    def status(folder, what=None):
        if folder in ("Money", "Cash"):
            raise IMAPClientError(f"Mailbox doesn't exist: {folder}")

        return asked(folder, what)

    fake_imap.folder_status = status
    sieve.script = 'require ["fileinto"];\r\n'

    return fake_imap


# ----------------------------------------------------------------------------
def test_a_folder_that_only_holds_folders_is_renamed(
    parent, sieve, imap_session, imap_config
):
    """#591. Red if its messages are counted, before or after: it has none,
    and the server refuses to count them. Red too if the name finds
    INBOX.Money, since a rename can act on either."""
    session = mxroute(sieve=sieve, imap=imap_session)
    planned = plan_folder_rename(session, "Money", "INBOX/Cash")

    assert (planned.old, planned.new) == ("Money", "INBOX.Cash")
    assert [move.old for move in planned.moves] == ["Money", "Money.Shop"]
    assert (planned.messages, planned.parent_only) == (0, True)
    assert planned.mail_folder == "INBOX.Money"

    result = execute_folder_rename(session, imap_config, planned)

    assert ("rename_folder", "Money", "INBOX.Cash") in parent.calls
    assert all(check.ok for check in result.checks), result.checks
    assert not any("message" in check.label for check in result.checks)


# ----------------------------------------------------------------------------
def test_the_plan_says_the_new_name_is_an_alias(live):
    """#616. Red if the old name is looked at, or a resembling or nested one
    taken."""
    alias = plan(live, new="Archive").alias

    assert alias is not None
    assert (alias.name, alias.role) == ("Archive", "archive")
    assert plan(live, new="Archived").alias is None
    assert plan(live, new="Work/Archive").alias is None


# ----------------------------------------------------------------------------
def test_the_plan_finds_the_rules_filing_into_it_and_its_children(live):
    """The look-alike INBOX.Listsy is not under INBOX.Lists."""
    result = plan(live)

    assert [(r.rule, r.old, r.new) for r in result.retargets] == [
        ("lists", "INBOX.Lists", "INBOX.Archive"),
        ("github", "INBOX.Lists.GitHub", "INBOX.Archive.GitHub"),
    ]
    assert result.rules_change


# ----------------------------------------------------------------------------
def test_only_the_folder_strings_change(live):
    """Byte-identity of everything else, the rule not touched included:
    the header test naming "INBOX.Lists", both comments, the odd spacing,
    and every CRLF."""
    result = plan(live)

    expected = SCRIPT.replace(
        'fileinto :create "INBOX.Lists";',
        'fileinto :create "INBOX.Archive";',
    ).replace('"INBOX.Lists.GitHub"', '"INBOX.Archive.GitHub"')

    assert result.after == expected
    assert (
        result.after.split("# rule:[listsy]")[1]
        == (SCRIPT.split("# rule:[listsy]")[1])
    )
    assert not result.diff.reformats


# ----------------------------------------------------------------------------
def test_planning_writes_nothing(live, sieve, mailbox):
    plan(live)

    assert not {
        "rename_folder",
        "subscribe_folder",
        "unsubscribe_folder",
        "create_folder",
    } & set(mailbox.names())
    assert sieve.names() == ["get_script"]


# ----------------------------------------------------------------------------
def test_a_case_only_rename_is_allowed(live):
    result = plan(live, "Lists", "INBOX.lists")

    assert result.new == "INBOX.lists"


# ----------------------------------------------------------------------------
def test_a_missing_parent_is_named(live):
    result = plan(live, "Lists", "Old/Lists")

    assert result.new == "INBOX.Old.Lists"
    assert result.missing_parents == ("INBOX.Old",)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("old", "new", "message", "code"),
    [
        ("INBOX", "Archive", "INBOX cannot be renamed", "rename_inbox"),
        ("inbox", "Archive", "INBOX cannot be renamed", "rename_inbox"),
        ("Nope", "Archive", "no folder named 'INBOX.Nope'", "no_such_folder"),
        (
            "lists",
            "Archive",
            "'INBOX.Lists' exists, but folder names are",
            "no_such_folder",
        ),
        ("Lists", "spam", "'INBOX.spam' already exists", "folder_exists"),
        (
            "Lists",
            "Spam",
            "'INBOX.spam' exists, but folder names are",
            "folder_case_variant",
        ),
        ("Lists", "INBOX.Lists", "is already named", "rename_same_name"),
        ("Lists", "Lists/Inner", "inside itself", "rename_into_itself"),
    ],
)
def test_a_rename_that_cannot_or_should_not_happen_is_refused(
    live, mailbox, old, new, message, code
):
    with pytest.raises(MailctlError, match=message) as caught:
        plan(live, old, new)

    assert caught.value.code == code

    assert "rename_folder" not in mailbox.names()


# ----------------------------------------------------------------------------
def test_a_child_landing_on_an_existing_folder_is_refused(
    live, mailbox, imap_session
):
    mailbox.listing.append(((), b".", b"INBOX.Archive.GitHub"))
    imap_session.create_folder("INBOX.Unrelated")

    with pytest.raises(
        MailctlError, match=r"'INBOX\.Archive\.GitHub'"
    ) as caught:
        plan(live)

    assert caught.value.code == "rename_subfolder_clash"
    assert caught.value.fields == {
        "folder": "INBOX.Lists",
        "taken": ["INBOX.Archive.GitHub"],
    }


# ----------------------------------------------------------------------------
def test_no_referencing_rule_leaves_the_script_alone(live):
    result = plan(live, "spam", "Junk")

    assert result.retargets == ()
    assert result.after == result.before
    assert not result.rules_change
    assert not result.subscribed


# ############################################################################
# Carrying it out
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_script_is_validated_before_the_folder_moves(
    live, sieve, mailbox, imap_config
):
    """CHECKSCRIPT, then RENAME, then PUTSCRIPT: the order that keeps the
    rules pointing at a missing folder for the shortest time."""
    order = []
    sieve_check, imap_rename = sieve.check_script, mailbox.rename_folder

    sieve.check_script = lambda c: (order.append("check"), sieve_check(c))
    mailbox.rename_folder = lambda o, n: (
        order.append("rename"),
        imap_rename(o, n),
    )
    stored = sieve.put_script
    sieve.put_script = lambda n, c: (order.append("put"), stored(n, c))

    execute_folder_rename(live, imap_config, plan(live))

    assert order == ["check", "rename", "put"]


# ----------------------------------------------------------------------------
def test_a_rename_carries_subscriptions_and_lands_whole(
    live, sieve, mailbox, imap_config
):
    events = []
    before = plan(live)

    result = execute_folder_rename(live, imap_config, before, events.append)

    assert ("rename_folder", "INBOX.Lists", "INBOX.Archive") in mailbox.calls
    assert result.subscribed == ("INBOX.Archive", "INBOX.Archive.GitHub")
    assert result.unsubscribed == ("INBOX.Lists", "INBOX.Lists.GitHub")
    assert result.subscription_errors == ()
    assert sieve.script == before.after
    assert result.backup is not None
    assert result.backup.read_bytes() == SCRIPT.encode()
    assert [type(event).__name__ for event in events] == [
        "ScriptBackedUp",
        "FolderRenamed",
        "SubscriptionChanged",
        "SubscriptionChanged",
        "SubscriptionChanged",
        "SubscriptionChanged",
        "ScriptUploaded",
    ]
    assert result.ok, result.checks


# ----------------------------------------------------------------------------
def test_an_unsubscribed_folder_stays_unsubscribed(
    live, sieve, mailbox, imap_config
):
    result = execute_folder_rename(live, imap_config, plan(live, "spam", "J"))

    assert result.subscribed == ()
    assert "subscribe_folder" not in mailbox.names()
    assert sieve.names() == ["get_script", "get_script", "get_script"]
    assert result.backup is None
    assert result.ok, result.checks


# ----------------------------------------------------------------------------
def test_with_no_rule_to_repoint_an_unchanged_filter_set_renames(
    live, sieve, mailbox, imap_config
):
    """Red if the re-check refuses a filter set the plan saw unchanged,
    or the folder half stops running without a rule to repoint (#332)."""
    planned = plan(live, "spam", "Junk")

    result = execute_folder_rename(live, imap_config, planned)

    assert ("rename_folder", "INBOX.spam", "INBOX.Junk") in mailbox.calls
    assert sieve.script == SCRIPT
    assert "put_script" not in sieve.names()
    assert result.backup is None
    assert result.ok, result.checks


# ----------------------------------------------------------------------------
def test_with_no_rule_to_repoint_a_changed_filter_set_stops_the_rename(
    live, sieve, mailbox, imap_config
):
    """Red if the rename moves the folder without reading the filter set
    again when the plan had no rule to repoint: a rule filing into the old
    name, added since, would be left pointing at nothing (#332)."""
    planned = plan(live, "spam", "Junk")
    sieve.script += (
        '# rule:[spam]\r\nif true\r\n{\r\n\tfileinto "INBOX.spam";\r\n}\r\n'
    )
    edited = sieve.script

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, planned)

    assert caught.value.code == "filterset_changed"
    assert caught.value.fields["operation"] == "filterset show"
    assert "rename_folder" not in mailbox.names()
    assert "subscribe_folder" not in mailbox.names()
    assert "unsubscribe_folder" not in mailbox.names()
    assert "check_script" not in sieve.names()
    assert "put_script" not in sieve.names()
    assert sieve.script == edited


# ----------------------------------------------------------------------------
def test_with_no_rule_to_repoint_a_switched_filter_set_stops_the_rename(
    live, sieve, mailbox, imap_config
):
    """Red if the re-check without a rule to repoint compares the bytes
    and not which filter set runs: the set switched to may file into the
    old name (#332, as #308)."""
    planned = plan(live, "spam", "Junk")
    sieve.active = "elsewhere"
    sieve.others = ["managesieve"]

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, planned)

    assert caught.value.code == "filterset_changed"
    assert caught.value.fields["operation"] == "filterset list"
    assert "rename_folder" not in mailbox.names()
    assert "subscribe_folder" not in mailbox.names()
    assert "unsubscribe_folder" not in mailbox.names()
    assert "put_script" not in sieve.names()
    assert "set_active" not in sieve.names()


# ----------------------------------------------------------------------------
def test_a_checkscript_refusal_stops_before_any_write(
    live, sieve, mailbox, imap_config
):
    sieve.reject = True

    with pytest.raises(MailctlError, match="Nothing was renamed, and the"):
        execute_folder_rename(live, imap_config, plan(live))

    assert "rename_folder" not in mailbox.names()
    assert "put_script" not in sieve.names()


# ----------------------------------------------------------------------------
def test_a_changed_filter_set_stops_the_rename_before_any_write(
    live, sieve, mailbox, imap_config
):
    """Red if the rename uploads the plan's script over an edit made since
    (#257), or wraps the refusal so its code is lost."""
    planned = plan(live)
    sieve.script += "# rule:[made-elsewhere]\r\nif true { keep; }\r\n"

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, planned)

    assert caught.value.code == "filterset_changed"
    assert "rename_folder" not in mailbox.names()
    assert "check_script" not in sieve.names()
    assert "put_script" not in sieve.names()


# ----------------------------------------------------------------------------
def test_a_switched_active_filter_set_stops_the_rename_before_any_write(
    live, sieve, mailbox, imap_config
):
    """Red if the rename does not hand the plan's active filter set to the
    check: it would repoint the rules of a set that no longer runs, and
    activate it again over the switch made since (#308)."""
    planned = plan(live)
    sieve.active = "elsewhere"
    sieve.others = ["managesieve"]

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, planned)

    assert caught.value.code == "filterset_changed"
    assert "rename_folder" not in mailbox.names()
    assert "put_script" not in sieve.names()
    assert "set_active" not in sieve.names()


# ----------------------------------------------------------------------------
def test_a_rename_refused_by_the_server_uploads_nothing(
    live, sieve, mailbox, imap_config
):
    mailbox.failures["rename_folder"] = IMAPClientError("NO [INUSE]")

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, plan(live))

    message = str(caught.value)

    assert caught.value.code == "rename_not_started"
    assert caught.value.fields["cause"] == "folder_rename_failed"
    assert caught.value.fields["backup"] is not None
    assert "could not rename folder 'INBOX.Lists'" in message
    assert (
        "Nothing was renamed, and the filter set on the server is as"
        in message
    )
    assert "backed up to" in message
    assert "put_script" not in sieve.names()
    assert sieve.names().count("check_script") == 1


# ----------------------------------------------------------------------------
def test_a_failed_subscribe_is_reported_and_the_rules_still_follow(
    live, sieve, mailbox, imap_config
):
    """The folder has moved; leaving the rules behind would be worse."""
    mailbox.failures["subscribe_folder"] = IMAPClientError("NO quota")

    result = execute_folder_rename(live, imap_config, plan(live))

    assert "put_script" in sieve.names()
    assert len(result.subscription_errors) == 2
    assert (
        "could not subscribe to folder 'INBOX.Archive'"
        in (result.subscription_errors[0])
    )
    assert not result.ok

    failed = [
        (check.label, check.operation, check.arguments)
        for check in result.checks
        if not check.ok
    ]

    # Each folder left hidden names the subscribe that shows it (#350).
    assert failed == [
        (
            "'INBOX.Archive' is subscribed, as 'INBOX.Lists' was",
            "folder subscribe",
            ("INBOX.Archive",),
        ),
        (
            "'INBOX.Archive.GitHub' is subscribed, as 'INBOX.Lists.GitHub' "
            "was",
            "folder subscribe",
            ("INBOX.Archive.GitHub",),
        ),
    ]


# ----------------------------------------------------------------------------
def test_an_upload_failing_after_the_rename_says_how_to_undo(
    live, sieve, mailbox, imap_config
):
    sieve.fail_put = True

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, plan(live))

    assert "rename 'INBOX.Archive' back to 'INBOX.Lists'" in str(caught.value)
    assert caught.value.code == "rename_interrupted"

    message = error_text(caught.value)

    assert "'INBOX.Lists' was renamed to 'INBOX.Archive'" in message
    assert "is still the old one" in message
    assert "2 filters still file into the old name" in message
    assert "'mailctl folder rename INBOX.Archive INBOX.Lists'" in message
    assert sieve.names().count("put_script") == 1


# ----------------------------------------------------------------------------
def test_one_filter_left_behind_is_spoken_of_as_one(live, sieve, imap_config):
    planned = plan(live, "Lists/GitHub", "Code")
    sieve.fail_put = True

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(live, imap_config, planned)

    assert (
        "1 filter still files into the old name, so mail it matches cannot "
        "be filed there."
    ) in str(caught.value)


# ----------------------------------------------------------------------------
def test_an_activation_failure_after_the_store_says_it_was_stored(
    live, sieve, mailbox, imap_config
):
    def refuse(name):
        raise MailctlError("SETACTIVE failed")

    sieve.set_active = refuse

    with pytest.raises(MailctlError, match="stored as 'managesieve'"):
        execute_folder_rename(live, imap_config, plan(live))


# ############################################################################
# A login refused after the connection drops (#704)
# ############################################################################


class RefusingSieveClient:
    """A filter server that refuses every login, counting them."""

    login_sent = True

    def __init__(self, logins):
        self.logins = logins

    def connect(self, *_args, **_kwargs):
        self.logins.append("rules")

        return False

    def logout(self):
        pass


# ----------------------------------------------------------------------------
@pytest.fixture
def dropping(sieve, mailbox, imap_config, monkeypatch):
    """A session that can log in again, with two subscribed folders under
    INBOX.Lists, and the logins sent after the first one.

    ``cut(name, *errors)`` makes the mail command ``name`` fail with each
    error in turn; ``refuse(error)`` makes every later mail login fail."""
    mailbox.listing.append(((), b".", b"INBOX.Lists.Python"))
    mailbox.subscriptions.append(((), b".", b"INBOX.Lists.Python"))

    logins: list[str] = []
    accept = mailbox.login
    refused: list[Exception] = []

    def login(user, password):
        logins.append("mail")

        if refused:
            raise refused[0]

        accept(user, password)

    monkeypatch.setattr(mailbox, "login", login)
    monkeypatch.setattr(
        sieve_client,
        "SieveClient",
        lambda *a, **k: RefusingSieveClient(logins),
    )

    session = Session(
        MXROUTE, MxrouteTransport(sieve=sieve, config=imap_config)
    )
    session.transport.list_folders()
    logins.clear()

    def cut(name, *errors):
        waiting, real = list(errors), getattr(mailbox, name)

        def failing(*args):
            if waiting:
                raise waiting.pop(0)

            return real(*args)

        monkeypatch.setattr(mailbox, name, failing)

    return SimpleNamespace(
        session=session, logins=logins, cut=cut, refuse=refused.append
    )


RESET = ConnectionResetError("connection reset by peer")

# Every subscription change the rename below makes, in order.
CHANGES = [
    ("INBOX.Archive", True),
    ("INBOX.Lists", False),
    ("INBOX.Archive.GitHub", True),
    ("INBOX.Lists.GitHub", False),
    ("INBOX.Archive.Python", True),
    ("INBOX.Lists.Python", False),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "text"),
    [
        (LoginError("no"), "refused the login"),
        (ConnectionRefusedError("refused"), "cannot reach"),
        (SSLError("handshake failed"), "TLS failure"),
    ],
    ids=["auth_failed", "connection_failed", "tls_failed"],
)
def test_a_failed_reconnection_stops_the_subscriptions(
    dropping, sieve, imap_config, error, text
):
    """#704. Red if mailctl connects again for each change left, or to read
    the account back, or if a change not attempted goes unnamed."""
    planned = plan(dropping.session)
    dropping.cut("subscribe_folder", RESET)
    dropping.refuse(error)

    result = execute_folder_rename(dropping.session, imap_config, planned)

    assert dropping.logins == ["mail"]
    assert len(result.subscription_errors) == 2
    assert "'INBOX.Archive'" in result.subscription_errors[0]
    assert (
        "unsubscribe from folder 'INBOX.Lists'"
        in (result.subscription_errors[1])
    )
    assert text in result.subscription_errors[1]
    assert [
        (change.folder, change.subscribe) for change in result.not_attempted
    ] == CHANGES[2:]

    # The filters still follow the folder, over the other server.
    assert sieve.script == planned.after

    # Each change not made names its command, tried or not.
    assert not result.ok
    assert [
        (check.operation, check.arguments)
        for check in result.checks
        if check.operation
    ] == [
        (f"folder {'' if subscribe else 'un'}subscribe", (folder,))
        for folder, subscribe in CHANGES
    ]
    assert [
        "not attempted" in check.detail
        for check in result.checks
        if check.operation
    ] == [False, False, True, True, True, True]
    assert "not-a-real-password" not in repr(result)


# ----------------------------------------------------------------------------
def test_a_dropped_change_reconnects_for_the_next_one(dropping, imap_config):
    """Red if the loop stops because the connection is gone rather than
    because it could not be made again (#704)."""
    planned = plan(dropping.session)
    dropping.cut("subscribe_folder", RESET)

    result = execute_folder_rename(dropping.session, imap_config, planned)

    assert dropping.logins == ["mail"]
    assert len(result.subscription_errors) == 1
    assert result.not_attempted == ()
    assert result.subscribed == (
        "INBOX.Archive.GitHub",
        "INBOX.Archive.Python",
    )
    assert len(result.unsubscribed) == 3


# ----------------------------------------------------------------------------
def test_a_refused_change_lets_the_others_go_on(dropping, imap_config):
    planned = plan(dropping.session)
    dropping.cut("subscribe_folder", IMAPClientError("NO quota"))

    result = execute_folder_rename(dropping.session, imap_config, planned)

    assert dropping.logins == []
    assert len(result.subscription_errors) == 1
    assert result.not_attempted == ()
    assert len(result.subscribed) == 2
    assert len(result.unsubscribed) == 3


# ----------------------------------------------------------------------------
def test_an_upload_failing_after_a_refused_login_reads_nothing_back(
    dropping, sieve, imap_config, monkeypatch
):
    """Red if the filter set is read back over a new connection, which sends
    the refused password to the other server, or if the error leaves out
    the subscription changes not made (#704)."""
    planned = plan(dropping.session)
    dropping.cut("subscribe_folder", RESET)
    dropping.refuse(LoginError("no"))

    def put(name, content):
        raise MailctlError(
            "PUTSCRIPT failed", code="filterset_upload_failed"
        ) from RESET

    monkeypatch.setattr(sieve, "put_script", put)

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(dropping.session, imap_config, planned)

    assert dropping.logins == ["mail"]
    assert caught.value.code == "rename_interrupted"

    message = error_text(caught.value)

    assert "could not be read back to tell" in message

    for folder, subscribe in CHANGES:
        verb = "subscribe to" if subscribe else "unsubscribe from"

        assert f"{verb} {folder!r}" in message


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("step", "code", "text"),
    [
        ("put_script", "rename_interrupted", "is still the old one"),
        ("set_active", "rename_not_activated", "could not be activated"),
    ],
)
def test_an_open_filter_connection_still_tells_what_was_stored(
    dropping, sieve, imap_config, monkeypatch, step, code, text
):
    """Red if a refused mail login keeps the filter set from being read
    over the filter server's open connection, which needs no login: the
    error would have another code and say the wrong thing (#704)."""
    planned = plan(dropping.session)
    dropping.cut("subscribe_folder", RESET)
    dropping.refuse(LoginError("no"))

    def refuse(*_args):
        raise MailctlError("NO over quota")

    monkeypatch.setattr(sieve, step, refuse)

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(dropping.session, imap_config, planned)

    assert dropping.logins == ["mail"]
    assert caught.value.code == code
    assert text in str(caught.value)
    assert text in error_text(caught.value)
    assert caught.value.fields["subscriptions_not_made"] == [
        {"folder": folder, "subscribe": subscribe}
        for folder, subscribe in CHANGES
    ]

    for message in (str(caught.value), error_text(caught.value)):
        assert "unsubscribe from 'INBOX.Lists.Python'" in message


# ----------------------------------------------------------------------------
def test_an_interrupted_rename_names_a_subscription_the_server_refused(
    dropping, sieve, imap_config
):
    """Red if only the changes a failed login stopped are named."""
    planned = plan(dropping.session)
    dropping.cut("subscribe_folder", IMAPClientError("NO quota"))
    sieve.fail_put = True

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(dropping.session, imap_config, planned)

    assert caught.value.code == "rename_interrupted"
    assert caught.value.fields["subscriptions_not_made"] == [
        {"folder": "INBOX.Archive", "subscribe": True}
    ]


# ----------------------------------------------------------------------------
def test_a_filter_server_refusing_the_login_is_not_asked_again(
    dropping, sieve, imap_config, monkeypatch
):
    """Red if a login refused as the filter set is stored is sent again to
    read the filter set back (#704)."""
    planned = plan(dropping.session)

    def put(name, content):
        raise MailctlError("refused", code="auth_failed") from RESET

    monkeypatch.setattr(sieve, "put_script", put)

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(dropping.session, imap_config, planned)

    assert dropping.logins == []
    assert caught.value.code == "rename_interrupted"


# ----------------------------------------------------------------------------
def test_reading_back_stops_at_a_refused_login(
    dropping, sieve, mailbox, monkeypatch
):
    """Red if the filter set is read after the mail login was refused: the
    filter server's connection may be gone too, and reading would log in
    again (#704)."""
    planned = plan(dropping.session)
    mailbox.rename_folder("INBOX.Lists", "INBOX.Archive")
    dropping.session.transport.read_folders()
    dropping.cut("folder_status", RESET)
    dropping.refuse(LoginError("no"))

    def gone(name):
        raise MailctlError("GETSCRIPT failed") from RESET

    monkeypatch.setattr(sieve, "get_script", gone)

    checks = verify_folder_rename(dropping.session, planned)

    assert dropping.logins == ["mail"]
    assert not checks[-1].ok
    assert checks[-1].label == "the filters in 'managesieve' could be read"


# ############################################################################
# A connection that fails as the folder is renamed (#724)
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", ["list_folders", "list_sub_folders"])
def test_a_rename_accepted_and_not_read_back_says_it_was_renamed(
    dropping, imap_config, command
):
    """Red if a rename the server accepted is called one that did not
    happen, or if the login is sent again to find out (#704)."""
    planned = plan(dropping.session)
    dropping.cut(command, RESET)
    events = []

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(
            dropping.session, imap_config, planned, events.append
        )

    assert caught.value.code == "rename_interrupted"
    assert dropping.logins == []
    assert "FolderRenamed" in [type(event).__name__ for event in events]
    assert caught.value.fields["subscriptions_not_made"] == [
        {"folder": folder, "subscribe": subscribe}
        for folder, subscribe in CHANGES
    ]

    for message in (str(caught.value), error_text(caught.value)):
        assert "Nothing was renamed" not in message
        assert "'INBOX.Lists' was renamed to 'INBOX.Archive'" in message
        assert "2 filters still file into the old name" in message


# ----------------------------------------------------------------------------
def test_a_rename_not_read_back_with_no_filter_to_change_says_so(
    dropping, sieve, imap_config
):
    """Red if the error speaks of filters left on the old name, or of a
    filter set stored, where none had to change."""
    planned = plan(dropping.session, "spam", "Junk")
    dropping.cut("list_folders", RESET)

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(dropping.session, imap_config, planned)

    message = error_text(caught.value)

    assert caught.value.code == "rename_interrupted"
    assert "'INBOX.spam' was renamed to 'INBOX.Junk'" in message
    assert caught.value.fields["subscriptions_not_made"] == []
    assert "No filter files into the old name" in message
    assert "still file into" not in message
    assert "'mailctl folder rename INBOX.Junk INBOX.spam'" in message
    assert "put_script" not in sieve.names()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "error",
    [RESET, TimeoutError("timed out"), IMAPClientAbortError("BYE")],
    ids=["reset", "timeout", "bye"],
)
@pytest.mark.parametrize(
    ("old", "new", "filters"), [("Lists", "Archive", 1), ("spam", "Junk", 0)]
)
def test_a_rename_with_no_answer_says_it_may_have_happened(
    dropping, sieve, imap_config, error, old, new, filters
):
    """Red if a rename nobody answered is called one that did not happen,
    does not say how to check, or is checked by logging in again."""
    planned = plan(dropping.session, old, new)
    dropping.cut("rename_folder", error)

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(dropping.session, imap_config, planned)

    assert caught.value.code == "rename_unconfirmed"
    assert caught.value.fields["cause"] == "folder_rename_failed"
    assert dropping.logins == []
    assert "put_script" not in sieve.names()

    for message in (str(caught.value), error_text(caught.value)):
        assert "Nothing was renamed" not in message
        assert (
            f"{planned.old!r} may have been renamed to {planned.new!r}"
            in message
        )
        assert message.count("still file into the old name") == filters

    message = error_text(caught.value)

    assert "'mailctl folder list'" in message
    assert f"'mailctl folder rename {planned.new} {planned.old}'" in message


# ----------------------------------------------------------------------------
def test_a_reconnection_that_cannot_list_folders_sent_no_rename(
    dropping, sieve, mailbox, imap_config
):
    """Connecting reads the folder list too, and fails with the code a
    rename read back does. Red if that is taken for an accepted rename."""
    planned = plan(dropping.session)
    fresh = Session(MXROUTE, MxrouteTransport(sieve=sieve, config=imap_config))
    dropping.cut("list_folders", RESET)

    with pytest.raises(MailctlError) as caught:
        execute_folder_rename(fresh, imap_config, planned)

    assert caught.value.code == "rename_not_started"
    assert caught.value.fields["cause"] == "folder_list_failed"
    assert "rename_folder" not in mailbox.names()


# ############################################################################
# Reading it back
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_rule_left_on_the_old_name_fails_the_check(live, imap_session):
    """What the issue's by-hand run could not see: checking the folder
    list alone reports success while a rule still points at nothing."""
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")
    imap_session.subscribe("INBOX.Archive")

    checks = {c.label: c for c in verify_folder_rename(live, before)}
    rules = checks[
        "no filter in 'managesieve' files into 'INBOX.Lists' or a "
        "folder under it"
    ]

    assert not rules.ok
    assert rules.detail == "'github' still does, 'lists' still does"
    assert rules.operation == "folder rename"
    assert rules.arguments == ("INBOX.Archive", "INBOX.Lists")


# ----------------------------------------------------------------------------
@pytest.fixture
def no_filter_set(sieve):
    """A filter server holding nothing, which refuses to send a filter set
    it does not hold, as a real one does."""
    sieve.active, sieve.others, sieve.script = None, [], ""

    def refuse(name):
        raise MailctlError(f"GETSCRIPT {name!r} failed -- NO")

    sieve.get_script = refuse

    return sieve


# ----------------------------------------------------------------------------
def test_a_rename_with_no_filter_set_passes_every_check(
    no_filter_set, live, imap_config
):
    """#723. Red if a filter set the server does not hold is read back."""
    result = execute_folder_rename(live, imap_config, plan(live))

    assert result.ok, [check for check in result.checks if not check.ok]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("made", ["active", "others"])
def test_a_filter_set_made_since_and_unreadable_fails_the_check(
    no_filter_set, live, imap_session, made
):
    """Red if a plan made with no filter set excuses one that is there now
    and cannot be read (#723)."""
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")
    name = before.script
    setattr(no_filter_set, made, name if made == "active" else [name])

    check = verify_folder_rename(live, before)[-1]

    assert not check.ok
    assert check.label == f"the filters in {name!r} could be read"
    assert "GETSCRIPT" in check.detail


# ----------------------------------------------------------------------------
def test_a_filter_set_gone_since_the_plan_fails_the_check(
    no_filter_set, live, imap_session
):
    """Red if a filter set the plan read, no longer there, passes as an
    account with none (#723)."""
    before = replace(plan(live), before=SCRIPT)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")

    check = verify_folder_rename(live, before)[-1]

    assert (check.ok, "could be read" in check.label) == (False, True)


# ----------------------------------------------------------------------------
def test_an_unsubscribed_new_name_fails_the_check(live, imap_session):
    """The #5 comment's failure: LIST and STATUS pass, LSUB does not."""
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")

    checks = {c.label: c for c in verify_folder_rename(live, before)}
    check = checks["'INBOX.Archive' is subscribed, as 'INBOX.Lists' was"]

    assert not checks["'INBOX.Lists' is off the subscription list"].ok
    assert not check.ok
    assert (check.operation, check.arguments) == (
        "folder subscribe",
        ("INBOX.Archive",),
    )


# ----------------------------------------------------------------------------
def test_an_unsubscribed_child_names_the_subscribe_for_it(live, imap_session):
    """One check per hidden folder, since the subscribe takes one (#350)."""
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")
    imap_session.subscribe("INBOX.Archive")
    imap_session.unsubscribe("INBOX.Lists")
    imap_session.unsubscribe("INBOX.Lists.GitHub")

    failed = [
        (c.label, c.detail, c.operation, c.arguments)
        for c in verify_folder_rename(live, before)
        if not c.ok and "subscribed" in c.label
    ]

    assert failed == [
        (
            "'INBOX.Archive.GitHub' is subscribed, as 'INBOX.Lists.GitHub' "
            "was",
            "webmail will not show it",
            "folder subscribe",
            ("INBOX.Archive.GitHub",),
        )
    ]


# ----------------------------------------------------------------------------
def test_no_subscription_is_checked_or_offered_without_visibility(
    live, imap_session
):
    """A host that does not show folders by subscription has no subscribe
    to offer, whatever the subscription list says."""
    before = replace(plan(live), by_subscription=False)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")

    checks = verify_folder_rename(live, before)

    assert not any("subscri" in c.label for c in checks)
    assert not any(c.operation == "folder subscribe" for c in checks)


# ----------------------------------------------------------------------------
def test_an_old_name_still_subscribed_names_the_unsubscribe(
    live, imap_session
):
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")
    imap_session.subscribe("INBOX.Archive")
    imap_session.subscribe("INBOX.Lists")

    check = next(
        c
        for c in verify_folder_rename(live, before)
        if c.label == "'INBOX.Lists' is off the subscription list"
    )

    assert not check.ok
    assert (check.operation, check.arguments) == (
        "folder unsubscribe",
        ("INBOX.Lists",),
    )


# ----------------------------------------------------------------------------
def test_fewer_messages_after_fails_the_check(live, mailbox, imap_session):
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")
    mailbox.counts["INBOX.Archive"] = (359, 0, 0)

    checks = verify_folder_rename(live, before)
    count = next(c for c in checks if "message" in c.label)

    assert not count.ok
    assert count.label == (
        "'INBOX.Archive' holds 359 messages; 'INBOX.Lists' held 360"
    )
    assert "mailctl cannot bring them back" in count.detail
    assert count.operation == ""


# ----------------------------------------------------------------------------
def test_a_rename_that_never_happened_fails_every_folder_check(live):
    checks = verify_folder_rename(live, plan(live))
    failed = [c.label for c in checks if not c.ok]

    assert "'INBOX.Lists' is gone" in failed
    assert "'INBOX.Archive' exists" in failed
    assert "the 1 folder under it moved with it" in failed

    fixes = {c.label: (c.operation, c.arguments) for c in checks}

    # Asking for the rename again fixes each of the three (#350).
    retry = ("folder rename", ("INBOX.Lists", "INBOX.Archive"))

    assert fixes["'INBOX.Archive' exists"] == retry
    assert fixes["'INBOX.Lists' is gone"] == retry
    assert fixes["the 1 folder under it moved with it"] == retry

    # So does every subscription check: nothing is offered a subscribe
    # for a folder that is not there, or an unsubscribe from the one
    # still in use.
    assert fixes["'INBOX.Archive' is subscribed, as 'INBOX.Lists' was"] == (
        retry
    )
    assert fixes["'INBOX.Lists' is off the subscription list"] == retry
    assert fixes["those subscribed before are subscribed now"] == retry


# ----------------------------------------------------------------------------
def test_an_old_name_left_beside_the_new_says_it_cannot_be_removed(
    live, imap_session
):
    before = plan(live)
    imap_session.create_folder("INBOX.Archive")

    check = next(
        c
        for c in verify_folder_rename(live, before)
        if c.label == "'INBOX.Lists' is gone"
    )

    assert not check.ok
    assert check.operation == ""
    assert check.detail == "mailctl cannot remove a folder"


# ----------------------------------------------------------------------------
def test_a_child_lost_in_the_move_says_it_cannot_be_brought_back(
    live, mailbox, imap_session
):
    before = plan(live)
    mailbox.listing = [
        entry for entry in mailbox.listing if b"GitHub" not in entry[2]
    ]
    imap_session.rename_folder("INBOX.Lists", "INBOX.Archive")

    checks = verify_folder_rename(live, before)
    check = next(
        c for c in checks if c.label == "the 1 folder under it moved with it"
    )

    assert not check.ok
    assert check.operation == ""
    assert check.detail == (
        "'INBOX.Archive.GitHub' is missing; mailctl cannot bring a folder back"
    )
    # Subscribing to a folder that is not there would fix nothing.
    assert ("INBOX.Archive.GitHub",) not in [c.arguments for c in checks]


# ----------------------------------------------------------------------------
def test_a_new_name_missing_with_the_old_gone_offers_nothing(
    live, imap_session
):
    before = plan(live)
    imap_session.rename_folder("INBOX.Lists", "INBOX.Elsewhere")

    check = next(
        c
        for c in verify_folder_rename(live, before)
        if c.label == "'INBOX.Archive' exists"
    )

    assert not check.ok
    assert check.operation == ""
    assert check.detail == (
        "neither name is listed, and mailctl cannot bring the folder back"
    )


# ----------------------------------------------------------------------------
def test_the_utility_is_exported():
    assert utilities.folder_rename.plan_folder_rename is plan_folder_rename
