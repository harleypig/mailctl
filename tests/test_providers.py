"""The provider interface, the registry, and a second provider (ADR 0006).

Three things are held here.

* **Every registered provider answers every operation.** Each half -- the
  dialect and the transport (ADR 0007) -- either implements an operation
  of its interface or explicitly declines it, and what the two decline is
  exactly what the provider's capabilities say it declines. This is the
  exhaustiveness an in-tree ABC gives in place of a compiler.
* **The ``provider`` setting** climbs the same ladder as every other
  setting, with provenance, and an unknown name is refused naming the
  known ones -- before any connection.
* **Adding a provider needs no utility change.** A fake second provider,
  registered for the test, is driven through the utilities'
  representative operations; the calls they make on its dialect and its
  transport are recorded and compared with the calls they make on
  ``mxroute``'s. They are the same calls in the same shape, because the
  utilities read capabilities and never ask which provider they have. A
  capability the fake declines is refused at validation, before anything
  that would be network work.
"""

import argparse
import difflib
import email
import inspect
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from cli_support import command_parsers, group_paths
from utilities_support import mxroute

from mailctl import MailctlError, cli, engine, utilities
from mailctl.components.managesieve import SieveSession
from mailctl.components.managesieve.capabilities import Capabilities
from mailctl.config import (
    CONFIG_FILE,
    DEFAULT,
    ENV_FILE,
    ENVIRONMENT,
    FLAG,
    Config,
    Source,
    config_path,
    load_config,
)
from mailctl.criteria import Criteria
from mailctl.engine import Session
from mailctl.providers import model, registry
from mailctl.providers.base import (
    DIALECT_OPERATIONS,
    DISCARD,
    FILEINTO,
    KEEP,
    MAIL,
    OPERATIONS,
    RULES,
    TRANSPORT_OPERATIONS,
    ActionStep,
    Address,
    Capability,
    CountSupport,
    DeliveryCreate,
    Dialect,
    DisplayDiff,
    DriftTerms,
    Fact,
    FetchedMessage,
    FolderCreation,
    FolderListing,
    FolderReference,
    FolderStatus,
    MailActionResult,
    MessageSummary,
    Namespace,
    Placement,
    Provider,
    ProviderCapabilities,
    ServerDescription,
    Specific,
    Transport,
    Wording,
    declined,
    refuse,
)
from mailctl.providers.base import (
    FLAG as FLAG_ACTION,
)
from mailctl.providers.mxroute import MXROUTE, MxrouteDialect, MxrouteTransport
from mailctl.rules import rule_from_criteria
from mailctl.utilities.rules import ActionSpec, RuleRequest

# ############################################################################
# A second provider, for the test only
# ############################################################################

GITHUB = "noreply@github.com"

FULL = ProviderCapabilities(
    ordering=True,
    stop=True,
    rule_sets=True,
    disable=True,
    rename=True,
    actions=frozenset((FILEINTO, DISCARD, FLAG_ACTION, KEEP)),
    extensions=True,
    raw_query=True,
    mark=True,
    folder_counts=True,
    uidvalidity=True,
    folder_visibility=True,
    send=True,
    specifics={"fake.label": Specific(str, "a label to add")},
)


class FakeDialect(Dialect):
    """A host with nothing in common with MXroute but the interface.

    Rule sets are JSON, not Sieve, and every call is answered offline.
    """

    name = "fake"
    wording = Wording(
        rules_service="Fake rules",
        mail_service="Fake mail",
        extensions="Fake extensions",
        extension="Fake extension",
        rule_set="Fakescript rule set",
        rule_sets="Fakescript rule sets",
        notes=("the fake host keeps its rules as JSON.",),
    )

    # -- refusals and requirements -------------------------------------------

    @classmethod
    def validate(cls, config):
        pass

    @classmethod
    def refuse_actions(cls, requested):
        if "redirect" in set(requested):
            raise MailctlError("fake does not redirect")

    @classmethod
    def translate_actions(cls, spec, folder, use_create):
        actions = [f"flag:{flag}" for flag in spec.flags]
        actions += ["discard"] if spec.discard else []
        actions += [f"file:{folder}"] if folder and not spec.discard else []
        actions += ["keep"] if spec.keep else []

        if not actions:
            raise MailctlError("no action requested")

        return actions + (["stop"] if spec.stop else [])

    @classmethod
    def required_features(cls, spec, folder, use_create):
        return set()

    @classmethod
    def missing_features(cls, needed, advertised):
        return []

    @classmethod
    def delivery_create(cls, config, advertised):
        return DeliveryCreate(False)

    @classmethod
    def check_actions(cls, config, actions):
        pass

    @classmethod
    def check_criteria(cls, config, criteria, advertised):
        if criteria.body:
            raise refuse(
                cls.name,
                "test a message's body",
                "it keeps From",
                code="unsupported",
            )

    @classmethod
    def describe_actions(cls, actions):
        kinds: dict[str, str] = {"file": FILEINTO, "flag": FLAG_ACTION}
        steps = []

        for action in actions:
            name, _, argument = str(action).partition(":")
            steps.append(ActionStep(kinds.get(name, name), argument or None))

        return tuple(steps)

    @classmethod
    def candidate_rule(cls, name, criteria, actions):
        return rule_from_criteria(
            name, criteria, tuple(actions), stops="stop" in actions
        )

    # -- rule sets -----------------------------------------------------------

    @classmethod
    def rule_names(cls, source):
        return [entry["name"] for entry in json.loads(source or "[]")]

    @classmethod
    def rule_set_requires(cls, source):
        return []

    @classmethod
    def rule_sources(cls, source):
        return [json.dumps(entry) for entry in json.loads(source or "[]")]

    @classmethod
    def read_rules(cls, source):
        rules = []

        for index, entry in enumerate(json.loads(source or "[]")):
            senders = entry["from"]
            criteria = Criteria()
            criteria.add("From", senders if isinstance(senders, str) else "-")
            rule = rule_from_criteria(
                entry["name"],
                criteria,
                tuple(entry["actions"]),
                stops="stop" in entry["actions"],
                index=index,
            )

            # A merged rule's senders are a list, one test with many keys.
            if not isinstance(senders, str):
                test = replace(rule.tests[0], keys=tuple(senders))
                rule = replace(rule, tests=(test,))

            rules.append(replace(rule, disabled=entry.get("off", False)))

        return rules

    @classmethod
    def read_filter(cls, source, name):
        for entry in json.loads(source or "[]"):
            if entry["name"] == name:
                criteria = Criteria()

                for sender in (
                    [entry["from"]]
                    if isinstance(entry["from"], str)
                    else entry["from"]
                ):
                    criteria.add("From", sender)

                return criteria, ActionSpec(
                    discard="discard" in entry["actions"]
                )

        raise MailctlError(f"no filter {name!r}", code="no_such_filter")

    @classmethod
    def rearrange_rules(cls, source, layout):
        entries = json.loads(source or "[]")
        arranged = []

        for slot in layout:
            entry = dict(entries[slot.index])

            if slot.absorbs:
                senders = [entry["from"]]
                senders += [entries[index]["from"] for index in slot.absorbs]
                entry["from"] = senders

            arranged.append(entry)

        return json.dumps(arranged)

    @classmethod
    def add_rule(cls, source, name, criteria, actions, *, replace, placement):
        entries = [e for e in json.loads(source or "[]") if e["name"] != name]
        entry = {
            "name": name,
            "from": criteria.terms[0].value,
            "actions": actions,
        }
        at = cls.position([e["name"] for e in entries], placement, name)

        return json.dumps([*entries[:at], entry, *entries[at:]])

    @classmethod
    def remove_rule(cls, source, name):
        entries = json.loads(source)

        return json.dumps([e for e in entries if e["name"] != name])

    @classmethod
    def rename_rule(cls, source, old, new):
        entries = json.loads(source)
        entry = next((e for e in entries if e["name"] == old), None)

        if entry is None:
            raise MailctlError(f"no filter named {old!r}")

        entry["name"] = new

        return json.dumps(entries)

    @classmethod
    def disable_rule(cls, source, name):
        return cls._switch(source, name, off=True)

    @classmethod
    def enable_rule(cls, source, name):
        return cls._switch(source, name, off=False)

    @classmethod
    def _switch(cls, source, name, off):
        entries = json.loads(source)
        entry = next((e for e in entries if e["name"] == name), None)

        if entry is None:
            raise MailctlError(f"no filter named {name!r}")

        if entry.get("off", False) == off:
            return source

        entry["off"] = off

        return json.dumps(entries)

    @classmethod
    def move_rule(cls, source, name, placement):
        entries = json.loads(source)
        moving = next(e for e in entries if e["name"] == name)
        others = [e for e in entries if e["name"] != name]
        at = cls.position([e["name"] for e in others], placement, name)

        return json.dumps([*others[:at], moving, *others[at:]])

    @classmethod
    def position(cls, names, placement, name):
        others = [other for other in names if other != name]

        if placement is None or placement.where == "last":
            return names.index(name) if name in names else len(others)

        if placement.where == "first":
            return 0

        at = others.index(placement.anchor or "")

        return at if placement.where == "before" else at + 1

    @classmethod
    def diff(cls, before, after, name):
        lines = difflib.unified_diff(
            before.splitlines(), after.splitlines(), name, name, lineterm=""
        )

        return DisplayDiff("\n".join(lines), reformats=False, label="json")

    @classmethod
    def raw_diff(cls, before, after, name):
        return cls.diff(before, after, name)

    @classmethod
    def folder_references(cls, source):
        return [
            FolderReference(entry["name"], action.removeprefix("file:"))
            for entry in json.loads(source or "[]")
            for action in entry["actions"]
            if action.startswith("file:")
        ]

    @classmethod
    def retarget_folders(cls, source, renames):
        entries = json.loads(source or "[]")

        for entry in entries:
            entry["actions"] = [
                f"file:{renames.get(action[5:], action[5:])}"
                if action.startswith("file:")
                else action
                for action in entry["actions"]
            ]

        return json.dumps(entries)

    @classmethod
    def report_extensions(cls, advertised, config):
        return []

    # -- backups -------------------------------------------------------------

    @classmethod
    def backup_path(cls, name, backup_dir):
        return backup_dir / f"{name}.json"

    @classmethod
    def backup_target(cls, output, name, backup_dir):
        return cls.backup_path(name, backup_dir)

    @classmethod
    def backup_taken(cls, path):
        return None

    # -- folders -------------------------------------------------------------

    @classmethod
    def normalize(cls, name, listing, *, parent_ok=False):
        name = name.replace("/", listing.delimiter)

        return name if name.startswith("INBOX") else f"INBOX.{name}"

    @classmethod
    def assumed_folder(cls, name, delimiter):
        return name.replace("/", delimiter or "."), delimiter or "."

    # -- messages ------------------------------------------------------------

    @classmethod
    def delivery_headers(cls, headers):
        """This host does not say which address a message came in for."""
        return ()

    # -- describing the host -------------------------------------------------

    @classmethod
    def connection_facts(cls, config):
        return [Fact("Fake", "fake.example", (("host", "host"),))]

    @classmethod
    def addresses(cls, config):
        return {half: Address(config.host, 1) for half in (MAIL, RULES)}

    @classmethod
    def mail_facts(cls, capabilities):
        return [Fact("Labels", "yes\nevery folder is a label")]

    @classmethod
    def count_support(cls, capabilities):
        return CountSupport(sizes=True)

    @classmethod
    def removes_one_message(cls, capabilities):
        return "REMOVE-ONE" in capabilities

    @classmethod
    def sorts_messages(cls, capabilities):
        return "ORDERED" in capabilities

    @classmethod
    def drift_terms(cls):
        return DriftTerms(relied=frozenset({"LABELS"}))


class FakeTransport(Transport):
    """The fake host's servers: the rule sets and the mailbox are dicts.

    ``opened`` counts connections, which is what "before any network work"
    is checked on.
    """

    name = "fake"
    opened = 0

    # ------------------------------------------------------------------------
    def __init__(self, rules=True, mail=True):
        self.rules_on = rules
        self.mail_on = mail
        self.scripts = {"main": json.dumps([_stored("keep-boss", "boss")])}
        self.active = "main"
        self.folders = ["INBOX", "INBOX.Lists"]
        self.subscribed = list(self.folders)
        self.messages = {
            7: f"From: {GITHUB}\r\nSubject: hello\r\n\r\n",
            8: "From: someone@example.com\r\nSubject: hi\r\n\r\n",
        }
        self.flags: dict[int, tuple[str, ...]] = {}
        # Each folder's (messages, unseen, size).
        self.counts = {"INBOX": (2, 1, 512), "INBOX.Lists": (0, 0, 0)}
        self.mail_caps: list[str] = []
        self.sent: list[tuple[str, tuple[str, ...], bytes]] = []
        self.appended: list[tuple[str, bytes, tuple[str, ...]]] = []
        # What each folder's UIDs are valid under; one not named has 42.
        self.validity: dict[str, int] = {}

    # ------------------------------------------------------------------------
    @classmethod
    def open(cls, config, *, progress=None):
        return cls()

    def connect(self, half):
        type(self).opened += 1

    def disconnect(self, half):
        pass

    def dropped(self, error):
        return False

    # -- the rule half -------------------------------------------------------

    @property
    def has_rules(self):
        return self.rules_on

    def rules_capabilities(self):
        return []

    def list_rule_sets(self):
        return (self.active, [n for n in self.scripts if n != self.active])

    def active_rule_set(self):
        return self.active

    def read_rule_set(self, name):
        return self.scripts[name]

    def check_rule_set(self, source):
        json.loads(source)

    def store_rule_set(self, name, source):
        self.scripts[name] = source

    def activate_rule_set(self, name):
        self.active = name

    def deactivate_rule_sets(self):
        self.active = None

    def describe_rules_server(self):
        return ServerDescription(
            (("name", "fake rules"),), (Capability("JSON"),), True
        )

    # -- the send half -------------------------------------------------------

    @property
    def has_send(self) -> bool:
        return True

    def send_message(self, sender, recipients, source):
        self.sent.append((sender, tuple(recipients), source))

        return "taken"

    def send_noop(self):
        pass

    # -- the mail half -------------------------------------------------------

    @property
    def has_mail(self):
        return self.mail_on

    def mail_capabilities(self):
        return list(self.mail_caps)

    def mail_noop(self):
        pass

    def list_folders(self):
        return FolderListing(".", list(self.folders), list(self.subscribed))

    def read_folders(self):
        return self.list_folders()

    def create_folder(self, folder):
        self.folders.append(folder)

    def subscribe(self, folder):
        self.subscribed.append(folder)

    def unsubscribe(self, folder):
        self.subscribed.remove(folder)

    def describe_mail_server(self):
        return ServerDescription(
            (("name", "fake mail"),), (Capability("LABELS"),), True
        )

    def mail_namespaces(self):
        return [Namespace("personal", "", ".")]

    def folder_status(self, sizes):
        return [
            FolderStatus(name, messages, unseen, size if sizes else None)
            for name, (messages, unseen, size) in self.counts.items()
        ]

    def search(self, folder, criteria):
        # A host search coarser than the rule: every message is a
        # candidate, and the utilities' re-check has to narrow them.
        return sorted(self.messages)

    def search_messages(self, folder, expression):
        return sorted(self.messages)

    def uidvalidity(self, folder, fresh=False):
        return self.validity.get(folder, 42)

    def fetch_headers(self, uids, folder):
        return [self._fetched(uid, folder) for uid in sorted(uids)]

    def fetch_summaries(self, uids, folder):
        return [self._fetched(uid, folder) for uid in uids]

    def _fetched(self, uid, folder):
        headers = email.message_from_string(self.messages[uid])
        summary = MessageSummary(
            uid,
            "",
            headers["From"],
            "",
            folder,
            size=len(self.messages[uid]),
            flags=self.flags.get(uid, ()),
        )

        return FetchedMessage(headers, summary)

    def apply_mail(self, plan):
        return MailActionResult(moved=plan.count)

    def copy_messages(self, folder, uids, destination, uidvalidity=None):
        return len(uids)

    def append_message(self, folder, source, flags):
        self.appended.append((folder, source, tuple(flags)))

    def remove_message(self, folder, uid, uidvalidity=None):
        self.messages.pop(uid, None)

    def add_flags(self, folder, uids, flags, uidvalidity=None):
        for uid in uids:
            self.flags[uid] = (*self.flags.get(uid, ()), *flags)

    def remove_flags(self, folder, uids, flags, uidvalidity=None):
        for uid in uids:
            self.flags[uid] = tuple(
                flag for flag in self.flags.get(uid, ()) if flag not in flags
            )

    def message_headers(self, folder, uid):
        if uid not in self.messages:
            return None

        return email.message_from_string(self.messages[uid])

    def fetch_openings(self, uids, folder):
        return {
            uid: self.messages[uid].encode()
            for uid in uids
            if uid in self.messages
        }

    def message_source(self, folder, uid):
        if uid not in self.messages:
            return None

        return self.messages[uid].encode(), ()

    def message_flags(self, folder, uid):
        if uid not in self.messages:
            return None

        return self.flags.get(uid, ())

    def sort_messages(self, folder, order, criteria, expression):
        # As coarse as search: every message, ordered by size or by UID.
        def key(uid):
            return len(self.messages[uid]) if order.key == "size" else uid

        return sorted(sorted(self.messages), key=key, reverse=order.reverse)

    def rename_folder(self, old, new):
        self.folders = [
            new + name[len(old) :]
            if name == old or name.startswith(f"{old}.")
            else name
            for name in self.folders
        ]

    def message_count(self, folder):
        return len(self.messages)


FAKE = Provider("fake", FULL, FakeDialect, FakeTransport)


class UnorderedDialect(FakeDialect):
    """The fake again, with every rule evaluated on its own."""

    name = "unordered"

    @classmethod
    def add_rule(cls, source, name, criteria, actions, *, replace, placement):
        entries = [e for e in json.loads(source or "[]") if e["name"] != name]
        entry = {
            "name": name,
            "from": criteria.terms[0].value,
            "actions": actions,
        }

        return json.dumps([*entries, entry])

    @classmethod
    @declined
    def move_rule(cls, source, name, placement):
        """Nothing to move a rule within."""

    @classmethod
    @declined
    def rearrange_rules(cls, source, layout):
        """No order to improve."""

    @classmethod
    @declined
    def position(cls, names, placement, name):
        """No position to resolve."""


class UnorderedTransport(FakeTransport):
    name = "unordered"
    opened = 0


UNORDERED = Provider(
    "unordered",
    ProviderCapabilities(
        ordering=False,
        stop=True,
        rule_sets=True,
        disable=True,
        rename=True,
        actions=frozenset((FILEINTO, FLAG_ACTION, KEEP)),
        extensions=False,
        raw_query=False,
        mark=True,
        folder_counts=True,
        uidvalidity=True,
        folder_visibility=True,
        send=True,
        declined=frozenset(("move_rule", "position", "rearrange_rules")),
    ),
    UnorderedDialect,
    UnorderedTransport,
)


class StoplessDialect(FakeDialect):
    """The fake again, on a host where nothing ends evaluation early."""

    name = "stopless"


class StoplessTransport(FakeTransport):
    name = "stopless"
    opened = 0


STOPLESS = Provider(
    "stopless",
    ProviderCapabilities(
        ordering=True,
        stop=False,
        rule_sets=True,
        disable=True,
        rename=True,
        actions=frozenset((FILEINTO, DISCARD, FLAG_ACTION, KEEP)),
        extensions=False,
        raw_query=False,
        mark=True,
        folder_counts=True,
        uidvalidity=True,
        folder_visibility=True,
        send=True,
    ),
    StoplessDialect,
    StoplessTransport,
)


# ----------------------------------------------------------------------------
def _stored(name: str, sender: str) -> dict:
    return {"name": name, "from": sender, "actions": ["file:x", "stop"]}


# ----------------------------------------------------------------------------
def fake_session(provider: Provider = FAKE) -> Session:
    """A fake provider's session, both halves connected."""
    return Session(provider, provider.transport())


# ----------------------------------------------------------------------------
def fake_transport(session: Session) -> FakeTransport:
    """A fake session's transport, typed as the fake it is."""
    return cast(FakeTransport, session.transport)


# ----------------------------------------------------------------------------
@pytest.fixture
def fakes(monkeypatch):
    """Register the fakes for the test, and zero their counters."""
    for provider in (FAKE, UNORDERED, STOPLESS):
        monkeypatch.setitem(registry.PROVIDERS, provider.name, provider)
        monkeypatch.setattr(provider.transport, "opened", 0)


# ############################################################################
# Recording the utilities' calls
# ############################################################################


class RecordedHalf:
    """One half of a provider, writing down every operation called on it.

    Each call is kept as its half and name, and its shape: the type of each
    positional argument and the names of the keyword ones. Attributes that
    are data (``name``, ``wording``, the ``has_*`` properties) pass
    straight through unrecorded -- reading them is how a utility is meant
    to decide, so they are not part of what must match.
    """

    # ------------------------------------------------------------------------
    def __init__(self, half, label: str, operations, calls: list):
        self._half = half
        self._label = label
        self._operations = operations
        self._calls = calls

    # ------------------------------------------------------------------------
    def __getattr__(self, attribute):
        value = getattr(self._half, attribute)

        if attribute not in self._operations or not callable(value):
            return value

        def record(*args, **kwargs):
            self._calls.append(
                (
                    f"{self._label}.{attribute}",
                    tuple(type(arg).__name__ for arg in args),
                    tuple(sorted(kwargs)),
                )
            )

            return value(*args, **kwargs)

        return record


class Recorder:
    """A session whose dialect and transport both record their calls."""

    # ------------------------------------------------------------------------
    def __init__(self, session: Session):
        self.calls: list[tuple] = []

        dialect = RecordedHalf(
            session.dialect, "dialect", DIALECT_OPERATIONS, self.calls
        )
        transport = RecordedHalf(
            session.transport, "transport", TRANSPORT_OPERATIONS, self.calls
        )

        self.session = Session(
            replace(session.provider, dialect=cast(type[Dialect], dialect)),
            cast(Transport, transport),
        )


class RuleSession:
    """Just enough of ``SieveSession`` for the mxroute side of the proof."""

    # ------------------------------------------------------------------------
    def __init__(self, script):
        self.script = script

    def capabilities(self):
        return ["fileinto", "imap4flags", "mailbox"]

    def server_capabilities(self):
        return Capabilities((("SIEVE", " ".join(self.capabilities())),))

    def list_scripts(self):
        return ("managesieve", [])

    def active_script_name(self):
        return "managesieve"

    def get_script(self, name):
        return self.script

    def check_script(self, content):
        pass

    def put_script(self, name, content):
        self.script = content

    def set_active(self, name):
        pass


# ----------------------------------------------------------------------------
def rule_session(script: str) -> SieveSession:
    """A ``RuleSession``, typed as the session it stands in for."""
    return cast(SieveSession, RuleSession(script))


# ----------------------------------------------------------------------------
def github_message(uid: int) -> bytes:
    return (
        f"From: GitHub <{GITHUB}>\r\nSubject: note {uid}\r\n"
        f"Date: Tue, 3 Feb 2026 04:05:06 +0000\r\n\r\n"
    ).encode()


# ----------------------------------------------------------------------------
def drive(session: Session, config: Config) -> None:
    """The representative utility operations, as a front-end runs them."""
    criteria = Criteria()
    criteria.add("From", GITHUB)
    spec = ActionSpec(fileinto="Lists")
    request = RuleRequest(criteria=criteria, actions=spec, name="github")

    folder = utilities.folders.plan_folder(session, config, spec.fileinto)
    utilities.rules.missing_extensions(session, spec, folder)
    plan = utilities.rules.plan_rule(session, config, request, folder)
    utilities.rules.execute_script_change(session, config, plan)

    switch = utilities.rules.plan_switch(session, "github", enable=False)
    utilities.rules.execute_script_change(session, config, switch)

    rename = utilities.rules.plan_rename(session, "github", "GitHub mail")
    utilities.rules.execute_script_change(session, config, rename)

    utilities.scripts.list_scripts(session)
    utilities.rules.read_rules(session)

    source = utilities.mail.source_folder(session, "INBOX")
    mail = utilities.mail.plan_mail(
        session, criteria, spec, source, folder.folder
    )
    utilities.mail.execute_mail(session, mail, folder=folder)

    kept = utilities.mail.plan_mail(
        session, criteria, replace(spec, keep=True), source, folder.folder
    )
    utilities.mail.execute_mail(session, kept, folder=folder)

    add, remove = utilities.flags.mark_flags(read=True, flagged=False)
    marks = utilities.flags.plan_mark(session, "INBOX", [7, 8], add, remove)
    utilities.flags.execute_mark(session, marks)

    # The same UIDs, pinned to the value the host reports for them.
    pin = utilities.uids.current_uidvalidity(session, "INBOX")
    pinned = utilities.flags.plan_mark(
        session, "INBOX", [7], ("$Todo",), (), pin
    )
    utilities.flags.execute_mark(session, pinned)
    utilities.messages.read_message(session, "INBOX", 7, pin)
    utilities.mail.criteria_like(session, "INBOX", 7, uidvalidity=pin)

    utilities.folders.list_folder_counts(session)
    utilities.senders.count_senders(session, "INBOX", criteria)

    utilities.reports.probe_servers(session, config)


# ############################################################################
# Every provider answers every operation
# ############################################################################


# ----------------------------------------------------------------------------
def declined_operations(provider: Provider) -> set[str]:
    """The operations either half of a provider marks with ``declined``."""
    found = set()

    for half, operations in (
        (provider.dialect, DIALECT_OPERATIONS),
        (provider.transport, TRANSPORT_OPERATIONS),
    ):
        for operation in operations:
            member = inspect.getattr_static(half, operation)
            function = getattr(member, "__func__", None) or getattr(
                member, "fget", member
            )

            if getattr(function, "__declined__", False):
                found.add(operation)

    return found


# ----------------------------------------------------------------------------
def test_the_operation_lists_are_the_interface():
    """A list that drifted from its ABC would check the wrong set."""
    assert set(DIALECT_OPERATIONS) == Dialect.__abstractmethods__
    assert set(TRANSPORT_OPERATIONS) == Transport.__abstractmethods__
    assert not set(DIALECT_OPERATIONS) & set(TRANSPORT_OPERATIONS)
    assert set(OPERATIONS) == set(DIALECT_OPERATIONS) | set(
        TRANSPORT_OPERATIONS
    )
    assert {"add_rule", "validate", "diff"} <= set(DIALECT_OPERATIONS)
    assert {"search", "open", "store_rule_set"} <= set(TRANSPORT_OPERATIONS)
    assert len(OPERATIONS) > 40


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "provider",
    [*registry.PROVIDERS.values(), FAKE, UNORDERED, STOPLESS],
    ids=lambda provider: provider.name,
)
def test_every_provider_implements_or_declines_every_operation(provider):
    """No abstract operation is left in either half, both halves carry the
    provider's name, and what is declined is declared."""
    assert not provider.dialect.__abstractmethods__
    assert not provider.transport.__abstractmethods__
    assert provider.dialect.name == provider.transport.name == provider.name
    assert declined_operations(provider) == provider.capabilities.declined


# ----------------------------------------------------------------------------
def test_the_check_would_catch_a_missing_or_undeclared_operation():
    """Known positives: a gap in either half is abstract, and an
    undeclared decline shows."""

    class GapDialect(Dialect):
        name = "gap"

    class GapTransport(Transport):
        name = "gap"

    assert "add_rule" in GapDialect.__abstractmethods__
    assert "search" in GapTransport.__abstractmethods__

    class Undeclared(FakeDialect):
        @classmethod
        @declined
        def position(cls, names, placement, name):
            """Declined without saying so in the capabilities."""

    undeclared = replace(FAKE, dialect=Undeclared)

    assert declined_operations(undeclared) != FULL.declined


# ----------------------------------------------------------------------------
def test_a_declined_operation_refuses_through_the_one_error():
    with pytest.raises(MailctlError, match="the unordered provider cannot"):
        UnorderedDialect.position(["a"], None, "a")


# ############################################################################
# The registry and the provider setting
# ############################################################################


# ----------------------------------------------------------------------------
def test_mxroute_is_registered_and_is_the_default():
    config = load_config(argparse.Namespace())

    assert config.provider == "mxroute"
    assert config.sources["provider"] == Source(DEFAULT)
    assert registry.provider_for(config) is MXROUTE


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "rung", ["flag", "env file", "environment", "config file"]
)
def test_the_provider_setting_climbs_the_ladder(
    rung, fakes, monkeypatch, tmp_path
):
    args = argparse.Namespace()

    if rung == "flag":
        args.provider = "fake"

    elif rung == "env file":
        env = tmp_path / ".env"
        env.write_text("MAILCTL_PROVIDER=fake\n")
        args.env_file = str(env)

    elif rung == "environment":
        monkeypatch.setenv("MAILCTL_PROVIDER", "fake")

    else:
        config_path().parent.mkdir(parents=True)
        config_path().write_text('provider = "fake"\n')

    config = load_config(args)

    expected = {
        "flag": Source(FLAG, "--provider"),
        "env file": Source(ENV_FILE, "MAILCTL_PROVIDER", tmp_path / ".env"),
        "environment": Source(ENVIRONMENT, "MAILCTL_PROVIDER"),
        "config file": Source(CONFIG_FILE, "provider", config_path()),
    }[rung]

    assert config.provider == "fake"
    assert config.sources["provider"] == expected
    assert registry.provider_for(config) is FAKE


# ----------------------------------------------------------------------------
def test_an_unknown_provider_is_refused_naming_the_known_ones(monkeypatch):
    monkeypatch.setenv("MAILCTL_PROVIDER", "gmial")
    config = load_config(argparse.Namespace())
    opened = []
    monkeypatch.setattr(
        MxrouteTransport,
        "open",
        classmethod(lambda *a, **k: opened.append(1)),
    )

    with (
        pytest.raises(MailctlError) as caught,
        engine.connect(config),
    ):
        pass

    message = str(caught.value)

    assert "the name given is not a known provider" in message
    assert "gmial" not in message
    assert "(from environment)" in message
    assert "Known: mxroute" in message
    assert opened == []


# ----------------------------------------------------------------------------
def test_the_cli_takes_the_provider_flag_and_refuses_an_unknown_one(capsys):
    assert cli.main(["filterset", "list", "--provider", "nope"]) == 1

    error = capsys.readouterr().err

    assert "not a known provider (from flag --provider)" in error
    assert "nope" not in error


# ############################################################################
# A second provider needs no utility change
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_utilities_make_the_same_calls_whichever_provider_they_have(
    fake_imap, imap_session, imap_config, roundcube_script, fakes, tmp_path
):
    """The heart of it: identical calls, identical shapes, on each half."""
    imap_config.backup_dir = tmp_path / "backups"
    fake_imap.messages = {7: github_message(7), 8: github_message(8)}
    fake_imap.caps |= {"LIST-STATUS", "STATUS=SIZE"}

    real = Recorder(
        mxroute(sieve=rule_session(roundcube_script), imap=imap_session)
    )
    fake = Recorder(fake_session())

    drive(real.session, imap_config)
    drive(fake.session, imap_config)

    mxroute_calls = real.calls
    halves = {call[0].split(".")[0] for call in mxroute_calls}

    assert len(mxroute_calls) > 15
    assert halves == {"dialect", "transport"}
    assert [call[0] for call in fake.calls] == [
        call[0] for call in mxroute_calls
    ]
    assert fake.calls == mxroute_calls


# ----------------------------------------------------------------------------
def test_the_proof_would_see_a_utility_branch_on_the_provider(
    fake_imap, imap_session, imap_config, roundcube_script, fakes, tmp_path
):
    """Known positive: one extra call on either half is a difference."""
    imap_config.backup_dir = tmp_path / "backups"
    fake_imap.messages = {7: github_message(7), 8: github_message(8)}
    fake_imap.caps |= {"LIST-STATUS", "STATUS=SIZE"}

    for extra in ("transport", "dialect"):
        real = Recorder(
            mxroute(sieve=rule_session(roundcube_script), imap=imap_session)
        )
        fake = Recorder(fake_session())

        drive(real.session, imap_config)
        drive(fake.session, imap_config)

        if extra == "transport":
            fake.session.transport.list_rule_sets()

        else:
            fake.session.dialect.rule_names("[]")

        assert fake.calls != real.calls, extra


# ----------------------------------------------------------------------------
def test_the_fake_really_stored_the_rule_and_moved_the_mail(
    imap_config, fakes, tmp_path
):
    """The fake is a working host, not a recorder of no-ops."""
    imap_config.backup_dir = tmp_path / "backups"
    session = fake_session()

    drive(session, imap_config)

    stored = FakeDialect.read_rules(fake_transport(session).scripts["main"])

    assert [(rule.name, rule.disabled) for rule in stored] == [
        ("keep-boss", False),
        ("GitHub mail", True),
    ]


# ----------------------------------------------------------------------------
def test_the_probe_reports_the_fake_in_its_own_terms(imap_config, fakes):
    """#101: the document is the neutral model filled from the fake's
    transport and dialect -- nothing about Sieve or MXroute."""
    record = utilities.reports.probe_servers(fake_session(), imap_config)
    text = utilities.reports.dump_probe(record)
    document = json.loads(text)

    assert document["provider"] == "fake"
    assert document["endpoints"] == [
        {"label": "Fake", "value": "fake.example"}
    ]
    assert document["rules"]["identity"] == {"name": "fake rules"}
    assert document["rules"]["active_rule_set"] == "main"
    assert document["mail"]["capabilities"] == [
        {"name": "LABELS", "value": None}
    ]
    assert document["mail"]["namespaces"] == [
        {"kind": "personal", "prefix": "", "delimiter": "."}
    ]
    assert not re.search(r"(?i)sieve|mxroute|imap", text)


# ----------------------------------------------------------------------------
def test_the_unknown_server_report_is_in_the_fakes_own_terms(
    imap_config, fakes
):
    """#39: a host with no server modules reports both halves as
    unrecognised, and the body is filled from its own words."""
    session = fake_session()

    assert utilities.server_report.unrecognised_servers(session) == [
        "rules",
        "mail",
    ]

    report = utilities.server_report.build_server_report(session, imap_config)

    assert report is not None

    body = utilities.server_report.render_server_report(report)

    assert report.provider == "fake"
    assert report.title == (
        f"Unrecognised server: {FAKE.wording.rules_service} fake rules; "
        f"{FAKE.wording.mail_service} fake mail"
    )
    assert "  - `LABELS`" in body
    assert not re.search(r"(?i)sieve|mxroute|imap", body)


# ----------------------------------------------------------------------------
def test_the_probe_lists_no_extensions_for_a_host_without_them(
    imap_config, fakes
):
    """Extensions are asked for only where the capabilities declare
    them; the fake that does is the known positive."""
    asked = {}

    for provider in (FAKE, UNORDERED):
        recorder = Recorder(fake_session(provider))
        record = utilities.reports.probe_servers(recorder.session, imap_config)
        asked[provider.name] = [call[0] for call in recorder.calls]

        assert record.extensions == ()
        assert record.rules is not None

    assert "transport.rules_capabilities" in asked["fake"]
    assert "transport.rules_capabilities" not in asked["unordered"]


# ----------------------------------------------------------------------------
def test_a_coarse_host_search_is_narrowed_by_the_utilities(fakes):
    """The fake's search returns every message; selection is still exact,
    because the re-check is the utilities', not the transport's."""
    criteria = Criteria()
    criteria.add("From", GITHUB)

    plan = utilities.mail.plan_mail(
        fake_session(), criteria, ActionSpec(), "INBOX", "INBOX.Lists"
    )

    assert fake_session().transport.search("INBOX", criteria) == [7, 8]
    assert plan.uids == [7]


# ----------------------------------------------------------------------------
def test_a_declined_capability_is_refused_before_any_connection(fakes):
    """``check_rule`` needs only the config: nothing is opened."""
    criteria = Criteria()
    criteria.add("From", GITHUB)
    request = RuleRequest(
        criteria=criteria,
        actions=ActionSpec(fileinto="Lists"),
        placement=Placement("first"),
    )
    config = Config(provider="unordered")

    with pytest.raises(MailctlError) as caught:
        utilities.rules.check_rule(config, request)

    assert str(caught.value) == (
        "the unordered provider cannot place a filter at a position in "
        "evaluation order: it does not declare the 'ordering' capability"
    )
    assert UnorderedTransport.opened == 0


# ----------------------------------------------------------------------------
def test_plan_rule_refuses_it_before_touching_the_provider(fakes):
    criteria = Criteria()
    criteria.add("From", GITHUB)
    request = RuleRequest(
        criteria=criteria,
        actions=ActionSpec(fileinto="Lists"),
        placement=Placement("first"),
    )
    recorder = Recorder(fake_session(UNORDERED))
    session = recorder.session
    folder = utilities.folders.plan_folder(fake_session(), Config(), "Lists")

    with pytest.raises(MailctlError, match="'ordering'"):
        utilities.rules.plan_rule(session, Config(), request, folder)

    with pytest.raises(MailctlError, match="'ordering'"):
        utilities.rules.plan_move(session, "keep-boss", Placement("first"))

    assert recorder.calls == []


# ----------------------------------------------------------------------------
def test_the_cli_refuses_it_before_connecting(fakes, capsys):
    code = cli.main(
        [
            "filter",
            "add",
            "--provider",
            "unordered",
            "--from",
            GITHUB,
            "--move-to",
            "Lists",
            "--first",
        ]
    )

    assert code == 1
    assert "'ordering' capability" in capsys.readouterr().err
    assert UnorderedTransport.opened == 0


# ----------------------------------------------------------------------------
def test_without_ordering_no_position_can_shadow_a_rule(fakes):
    """The audit is about order; an unordered host has nothing to find."""
    session = fake_session(UNORDERED)
    fake_transport(session).scripts["main"] = json.dumps(
        [_stored("broad", "example.com"), _stored("narrow", "a@example.com")]
    )

    assert utilities.rules.read_rules(session).findings == []
    assert utilities.rules.read_rules(fake_session()).findings == []


# ----------------------------------------------------------------------------
def test_an_undeclared_action_is_refused_naming_what_is_declared(fakes):
    criteria = Criteria()
    criteria.add("From", GITHUB)
    request = RuleRequest(criteria=criteria, actions=ActionSpec(discard=True))

    with pytest.raises(MailctlError) as caught:
        utilities.rules.check_rule(Config(provider="unordered"), request)

    assert "cannot emit discard" in str(caught.value)
    assert "fileinto, flag, keep" in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("specifics", "refused"),
    [
        ({"fake.label": "work"}, None),
        ({"fake.colour": "red"}, "not one this provider declares"),
        ({"fake.label": 3}, "must be a str"),
        ({"label": "work"}, "namespaced"),
    ],
)
def test_specifics_are_checked_against_the_declared_schema(
    specifics, refused, fakes
):
    criteria = Criteria()
    criteria.add("From", GITHUB)
    request = RuleRequest(
        criteria=criteria,
        actions=ActionSpec(fileinto="Lists"),
        specifics=specifics,
    )

    if refused is None:
        assert (
            utilities.rules.check_rule(Config(provider="fake"), request)
            is None
        )

        return

    with pytest.raises(MailctlError, match=refused):
        utilities.rules.check_rule(Config(provider="fake"), request)


# ----------------------------------------------------------------------------
def test_mxroute_declares_no_specifics_so_any_is_refused():
    criteria = Criteria()
    criteria.add("From", GITHUB)
    request = RuleRequest(
        criteria=criteria,
        actions=ActionSpec(fileinto="Lists"),
        specifics={"gmail.label": "work"},
    )

    with pytest.raises(MailctlError, match="declared: none") as caught:
        utilities.rules.check_rule(Config(), request)

    assert caught.value.code == "setting_invalid"
    assert caught.value.fields == {"setting": "gmail.label"}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "actions",
    [ActionSpec(), ActionSpec(stop=True)],
    ids=["nothing", "stop-only"],
)
def test_a_rule_with_no_action_is_refused_before_connecting(actions):
    """#137: refused by the utilities, so a front-end never logs in for it."""
    criteria = Criteria()
    criteria.add("From", GITHUB)
    request = RuleRequest(criteria=criteria, actions=actions)

    with pytest.raises(MailctlError, match="no action requested"):
        utilities.rules.check_rule(Config(), request)


# ############################################################################
# mxroute hands back the neutral model, never its components' records
# ############################################################################


# ----------------------------------------------------------------------------
def test_mxroute_translates_every_record_it_returns(
    fake_imap, imap_session, roundcube_script
):
    """The components keep records of their own; the engine gets the
    model's. A record passed through untranslated would still work -- the
    fields agree -- which is why only the type can show it."""
    fake_imap.messages = {7: github_message(7)}
    transport = MxrouteTransport(
        sieve=rule_session(roundcube_script), imap=imap_session
    )
    criteria = Criteria()
    criteria.add("From", GITHUB)

    diff = MxrouteDialect.diff(
        roundcube_script, roundcube_script, "managesieve"
    )
    raw = MxrouteDialect.raw_diff(roundcube_script, "", "managesieve")
    listing = transport.list_folders()
    uids = transport.search("INBOX", criteria)
    fetched = [
        *transport.fetch_headers(uids, "INBOX"),
        *transport.fetch_summaries(uids, "INBOX"),
    ]
    result = transport.apply_mail(
        model.MailActionPlan(
            "INBOX", "INBOX.Lists", [], False, [fetched[0].summary]
        )
    )
    statuses = transport.folder_status(sizes=True)
    support = MxrouteDialect.count_support(["LIST-STATUS"])

    assert type(diff) is model.DisplayDiff
    assert type(raw) is model.DisplayDiff
    assert (diff.label, raw.label) == ("sieve", "sieve")
    assert type(listing) is model.FolderListing
    assert len(fetched) == 2
    assert {type(item) for item in fetched} == {model.FetchedMessage}
    assert {type(item.summary) for item in fetched} == {model.MessageSummary}
    assert type(result) is model.MailActionResult
    assert result.moved == 1
    assert {type(item) for item in statuses} == {model.FolderStatus}
    assert type(support) is model.CountSupport


# ############################################################################
# What mxroute declares
# ############################################################################


# ----------------------------------------------------------------------------
def test_mxroute_capabilities_are_what_sieve_over_managesieve_offers():
    caps = MXROUTE.capabilities

    assert (
        caps.ordering,
        caps.stop,
        caps.rule_sets,
        caps.disable,
        caps.rename,
        caps.extensions,
    ) == (True, True, True, True, True, True)
    assert caps.actions == {FILEINTO, DISCARD, FLAG_ACTION, KEEP}
    assert caps.declined == frozenset()
    assert dict(caps.specifics) == {}


# ----------------------------------------------------------------------------
def test_mxroute_declares_which_filters_usually_stop_later_ones():
    """Sieve runs every filter unless one stops: a move, a copy and a
    delete stop, one that only marks or flags does not (#510). Red if a
    value changes or a kind of filter is left out."""
    assert dict(MXROUTE.capabilities.usual_stop) == {
        model.MOVE: True,
        model.COPY: True,
        model.LEAVE: False,
        model.DELETE: True,
    }
    assert set(MXROUTE.capabilities.usual_stop) == set(model.DISPOSITIONS)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "provider",
    [*registry.PROVIDERS.values(), STOPLESS],
    ids=lambda provider: provider.name,
)
def test_a_provider_declares_usual_stops_only_where_it_can_stop(provider):
    """A provider without ``stop`` declares none; one with it names only
    the dispositions there are (#510)."""
    usual = provider.capabilities.usual_stop

    assert set(usual) <= set(model.DISPOSITIONS)

    if not provider.capabilities.stop:
        assert usual == {}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("spec", "folder", "expected"),
    [
        (ActionSpec(fileinto="Lists"), "INBOX.Lists", model.MOVE),
        (ActionSpec(fileinto="Lists", keep=True), "INBOX.Lists", model.COPY),
        (ActionSpec(flags=("\\Seen",)), "", model.LEAVE),
        (ActionSpec(keep=True), "", model.LEAVE),
        (ActionSpec(discard=True), "", model.DELETE),
        (ActionSpec(discard=True, keep=True), "INBOX.Lists", model.DELETE),
    ],
)
def test_what_a_filter_does_with_the_message(spec, folder, expected):
    """The kinds a provider declares its usual by: a discard deletes
    whatever else is asked, as it files nothing."""
    assert model.disposition(spec, folder) == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("advertised", "expected"),
    [
        (["IMAP4REV1", "MOVE"], model.CountSupport("LIST-STATUS", False)),
        (["LIST-STATUS"], model.CountSupport(None, False)),
        (["list-status", "status=size"], model.CountSupport(None, True)),
        (["STATUS=SIZE"], model.CountSupport("LIST-STATUS", True)),
    ],
)
def test_mxroute_counts_folders_only_where_list_status_is_advertised(
    advertised, expected
):
    assert MxrouteDialect.count_support(advertised) == expected


# ----------------------------------------------------------------------------
def test_the_redirect_policy_is_the_providers_not_the_engines(fakes):
    """The same refusal call reaches each provider's own policy."""
    with pytest.raises(MailctlError, match="mxroute_forwarder"):
        utilities.rules.reject_actions(Config(), ["redirect"])

    with pytest.raises(MailctlError, match="fake does not redirect"):
        utilities.rules.reject_actions(Config(provider="fake"), ["redirect"])


# ----------------------------------------------------------------------------
def test_an_unordered_host_plans_a_rule_with_no_placement_findings(
    fakes, tmp_path
):
    """Without ``ordering`` no utility asks where a rule would land."""
    criteria = Criteria()
    criteria.add("From", "example.com")
    request = RuleRequest(criteria=criteria, actions=ActionSpec(keep=True))
    session = fake_session(UNORDERED)
    fake_transport(session).scripts["main"] = json.dumps(
        [_stored("narrow", "a@example.com")]
    )
    folder = utilities.folders.plan_folder(session, Config(), None)

    plan = utilities.rules.plan_rule(session, Config(), request, folder)

    assert not plan.placement
    assert UnorderedDialect.rule_names(plan.after) == [
        "narrow",
        "from-example-com",
    ]


# ############################################################################
# The stop default is the provider's (#99)
# ############################################################################


# ----------------------------------------------------------------------------
def github_rule(**actions) -> RuleRequest:
    criteria = Criteria()
    criteria.add("From", GITHUB)

    return RuleRequest(
        criteria=criteria, actions=ActionSpec(fileinto="Lists", **actions)
    )


# ----------------------------------------------------------------------------
def test_a_host_without_stop_plans_a_default_rule(fakes, tmp_path):
    """A rule nobody asked to stop is not refused for lacking stop."""
    session = fake_session(STOPLESS)
    request = github_rule()
    folder = utilities.folders.plan_folder(session, Config(), "Lists")

    utilities.rules.check_rule(Config(provider="stopless"), request)
    plan = utilities.rules.plan_rule(session, Config(), request, folder)

    assert plan.actions == ["file:INBOX.Lists"]


# ----------------------------------------------------------------------------
def test_a_host_with_stop_still_stops_by_default():
    """mxroute's rules end evaluation unless --no-stop says otherwise."""
    folder = utilities.folders.plan_folder(
        mxroute(), Config(), "Lists", delimiter="."
    )
    spec = utilities.rules.resolve_stop(MXROUTE, ActionSpec(fileinto="Lists"))
    actions = MxrouteDialect.translate_actions(spec, folder.folder, False)

    assert spec.stop is True
    assert actions[-1] == ("stop",)


# ----------------------------------------------------------------------------
def test_asking_a_host_without_stop_to_stop_is_refused(fakes):
    """An explicit request is still one the provider has to honour."""
    with pytest.raises(MailctlError) as caught:
        utilities.rules.check_rule(
            Config(provider="stopless"), github_rule(stop=True)
        )

    assert str(caught.value) == (
        "the stopless provider cannot end evaluation after a filter: it does "
        "not declare the 'stop' capability"
    )


# ----------------------------------------------------------------------------
def test_the_cli_adds_a_default_rule_on_a_host_without_stop(fakes, capsys):
    code = cli.main(
        [
            "filter",
            "add",
            "--provider",
            "stopless",
            "--from",
            GITHUB,
            "--move-to",
            "Lists",
            "--dry-run",
        ]
    )

    captured = capsys.readouterr()

    assert code == 0, captured.err
    assert '"actions": ["file:INBOX.Lists"]}]' in captured.out


# ############################################################################
# The host's own wording is the provider's data (#99)
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_diff_and_its_actions_are_shown_in_generic_words(fakes, capsys):
    """No Sieve heading and no Sieve tuple rendering on a JSON host: the
    fake's steps worded by the front-end, as mxroute's are (#219)."""
    code = cli.main(
        [
            "filter",
            "add",
            "--provider",
            "fake",
            "--from",
            GITHUB,
            "--move-to",
            "Lists",
            "--dry-run",
        ]
    )

    out = capsys.readouterr().out

    assert code == 0
    assert "  then:  files the message into 'INBOX.Lists'; stops\n" in out
    assert "\n--- diff ---\n" in out
    assert "sieve" not in out.lower()


# ----------------------------------------------------------------------------
def test_the_test_report_is_laid_out_from_the_providers_data(
    fakes, capsys, monkeypatch
):
    """Service names, capability facts, and closing notes are all the
    provider's; nothing about MXroute or Sieve is left in the CLI."""
    monkeypatch.setenv("MAILCTL_PASSWORD", "not-a-real-password")

    code = cli.main(["server", "test", "--provider", "fake"])

    out = capsys.readouterr().out

    assert code == 0
    assert "\nFake:      fake.example  (default)\n" in out
    assert "\nFake rules: connected\n" in out
    assert "\nFake mail: connected\n" in out
    assert "\n  Labels:    yes\n             every folder is a label\n" in out
    assert "\nNote:\n  - the fake host keeps its rules as JSON.\n" in out
    assert "extensions" not in out
    assert "sieve" not in out.lower()
    assert "MXroute" not in out
    assert "MXRoute" not in out
    assert "Exim" not in out


# ############################################################################
# disabled_extensions belongs to a provider that declares extensions (#99)
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_connection_flag_the_provider_does_not_read_is_refused_coded(
    fakes, monkeypatch
):
    """#352: a setting refusal, coded as one, not as a capability the
    provider declines."""
    monkeypatch.setenv("MAILCTL_PROVIDER", "stopless")
    config = load_config(argparse.Namespace(imap_host="mail.example.com"))

    with pytest.raises(MailctlError) as caught, engine.connect(config):
        pass

    assert caught.value.code == "setting_not_read"
    assert caught.value.fields == {"setting": "imap_host"}
    assert StoplessTransport.opened == 0


# ----------------------------------------------------------------------------
def test_disabled_extensions_is_refused_by_a_host_without_extensions(
    fakes, monkeypatch
):
    """A setting the provider has no use for is an error, never ignored."""
    monkeypatch.setenv("MAILCTL_DISABLED_EXTENSIONS", "mailbox")
    monkeypatch.setenv("MAILCTL_PROVIDER", "stopless")
    config = load_config(argparse.Namespace())

    with pytest.raises(MailctlError) as caught, engine.connect(config):
        pass

    assert str(caught.value) == (
        "the stopless provider cannot take disabled_extensions (from "
        "environment): it does not declare the 'extensions' capability"
    )
    assert caught.value.code == "setting_not_read"
    assert caught.value.fields == {"setting": "disabled_extensions"}
    assert StoplessTransport.opened == 0


# ----------------------------------------------------------------------------
def test_an_empty_disabled_extensions_is_no_request_at_all(fakes):
    """Nothing disabled asks nothing of the provider."""
    with engine.connect(Config(provider="stopless")) as live:
        assert live.name == "stopless"


# ----------------------------------------------------------------------------
def test_the_cli_refuses_disable_extension_for_such_a_host(fakes, capsys):
    code = cli.main(
        [
            "filterset",
            "list",
            "--provider",
            "stopless",
            "--disable-extension",
            "mailbox",
        ]
    )

    assert code == 1
    assert (
        "the stopless provider cannot take disabled_extensions (from flag "
        "--disable-extension)" in capsys.readouterr().err
    )
    assert StoplessTransport.opened == 0


# ----------------------------------------------------------------------------
def test_mxroute_still_takes_disabled_extensions(monkeypatch):
    """The owner of the setting: accepted, and its names still checked."""
    config = Config(disabled_extensions=frozenset({"mailbox"}))

    MxrouteDialect.validate(config)

    with pytest.raises(MailctlError, match="unknown Sieve extension"):
        MxrouteDialect.validate(
            Config(disabled_extensions=frozenset({"nope"}))
        )


# ############################################################################
# Help offers only what the selected provider declares (#26, #99)
# ############################################################################

PLACEMENT_FLAGS = ("--first", "--last", "--before", "--after")

# Flags hidden for reasons that have nothing to do with the provider:
# refused actions, accepted only to explain the refusal, and apply's
# undocumented --delimiter.
ALWAYS_HIDDEN = {"--redirect", "--notify", "--vacation", "--delimiter"}


class BareDialect(UnorderedDialect):
    """The unordered fake's dialect, on a host with nothing else either."""

    name = "bare"

    @classmethod
    @declined
    def disable_rule(cls, source, name):
        """No rule can be switched off."""

    @classmethod
    @declined
    def enable_rule(cls, source, name):
        """No rule can be switched on."""

    @classmethod
    @declined
    def rename_rule(cls, source, old, new):
        """No rule's name can be changed."""

    @classmethod
    @declined
    def count_support(cls, capabilities):
        """No folder counts to read."""


class BareTransport(FakeTransport):
    name = "bare"
    opened = 0

    @property
    def has_send(self) -> bool:
        return False

    @declined
    def send_message(self, sender, recipients, source):
        """This host sends no mail."""

    @declined
    def send_noop(self):
        """No connection to keep alive."""

    @declined
    def add_flags(self, folder, uids, flags):
        """No message flags to set."""

    @declined
    def remove_flags(self, folder, uids, flags):
        """No message flags to clear."""

    @declined
    def folder_status(self, sizes):
        """No folder counts to read."""

    @declined
    def sort_messages(self, folder, order, criteria, expression):
        """No ordered search; the utilities sort what they fetch."""

    @declined
    def uidvalidity(self, folder):
        """No numbering a UID is valid under."""

    @declined
    def subscribe(self, folder):
        """Subscribing shows no folder on this host."""

    @declined
    def unsubscribe(self, folder):
        """Unsubscribing hides no folder on this host."""


# The fake with no connection settings, no ordering, no extensions.
BARE = Provider(
    "bare",
    ProviderCapabilities(
        ordering=False,
        stop=False,
        rule_sets=True,
        disable=False,
        rename=False,
        actions=frozenset((FILEINTO, FLAG_ACTION, KEEP)),
        extensions=False,
        raw_query=False,
        mark=False,
        folder_counts=False,
        uidvalidity=False,
        folder_visibility=False,
        send=False,
        declined=frozenset(
            (
                "send_message",
                "send_noop",
                "uidvalidity",
                "subscribe",
                "unsubscribe",
                "move_rule",
                "position",
                "rearrange_rules",
                "disable_rule",
                "enable_rule",
                "rename_rule",
                "add_flags",
                "remove_flags",
                "count_support",
                "folder_status",
                "sort_messages",
            )
        ),
    ),
    BareDialect,
    BareTransport,
)


# ----------------------------------------------------------------------------
@pytest.fixture
def bare(fakes, monkeypatch):
    monkeypatch.setitem(registry.PROVIDERS, BARE.name, BARE)
    monkeypatch.setattr(BareTransport, "opened", 0)


# ----------------------------------------------------------------------------
def help_text(capsys, *argv: str) -> str:
    """What ``mailctl ARGV --help`` prints."""
    with pytest.raises(SystemExit) as stopped:
        cli.main([*argv, "--help"])

    assert stopped.value.code == 0

    return capsys.readouterr().out


# ----------------------------------------------------------------------------
def connection_page(capsys) -> str:
    """What ``mailctl help connection`` prints: the connection options,
    which a command's own page names in a line and leaves to it (#458)."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(["help", "connection"])

    assert stopped.value.code == 0

    return capsys.readouterr().out


# ----------------------------------------------------------------------------
def offered_flags(parser: argparse.ArgumentParser) -> dict[str, set[str]]:
    """Every command's flags, split into shown and hidden."""
    found = {"shown": set(), "hidden": set()}

    for sub in command_parsers(parser).values():
        for action in sub._actions:
            key = "hidden" if action.help == argparse.SUPPRESS else "shown"
            found[key].update(action.option_strings)

    return found


# ----------------------------------------------------------------------------
def test_mxroute_declares_everything_so_nothing_is_hidden():
    """Its help is the help every earlier version printed."""
    flags = offered_flags(cli.build_parser())

    assert flags["hidden"] - {"--verbose", "--debug"} == ALWAYS_HIDDEN
    assert {*PLACEMENT_FLAGS, "--no-stop", "--disable-extension", "--raw"} <= (
        flags["shown"]
    )
    assert {"--host", "--sieve-port", "--sieve-tls", "--imap-host"} <= (
        flags["shown"]
    )


# ----------------------------------------------------------------------------
def test_placement_is_not_offered_without_ordering(bare, capsys):
    text = help_text(capsys, "filter", "add", "--provider", "bare")

    for flag in PLACEMENT_FLAGS:
        assert flag not in text

    assert "--name" in text


# ----------------------------------------------------------------------------
def listed(capsys, *group: str) -> set[str]:
    """What ``mailctl GROUP --help`` lists, read off its usage line."""
    usage = help_text(capsys, *group).split("\n\n")[0]
    choices = re.search(r"\{([\w,-]+)\}", usage)

    assert choices, usage

    return set(choices.group(1).split(","))


# ----------------------------------------------------------------------------
def test_move_is_not_listed_without_ordering(bare, capsys, monkeypatch):
    assert "move" in listed(capsys, "filter")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert "move" not in listed(capsys, "filter")
    assert "remove" in listed(capsys, "filter")
    assert "filter move" not in help_text(capsys, "filter")


# ----------------------------------------------------------------------------
def test_disable_and_enable_are_not_listed_without_disable(
    bare, capsys, monkeypatch
):
    assert {"disable", "enable"} <= listed(capsys, "filter")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert not {"disable", "enable"} & listed(capsys, "filter")


# ----------------------------------------------------------------------------
def test_rename_is_not_listed_without_rename(bare, capsys, monkeypatch):
    assert "rename" in listed(capsys, "filter")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert "rename" not in listed(capsys, "filter")
    assert "rename" in listed(capsys, "folder")


# ----------------------------------------------------------------------------
def test_sending_is_not_listed_without_send(bare, capsys, monkeypatch):
    assert {"send", "reply"} <= listed(capsys, "mail")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert not {"send", "reply"} & listed(capsys, "mail")


# ----------------------------------------------------------------------------
def test_filterset_is_listed_only_where_rule_sets_are(capsys, monkeypatch):
    """#219: a group with none of its commands offered is hidden whole,
    and still parses -- hidden, not removed."""
    single = replace(
        FAKE,
        name="single",
        capabilities=replace(FAKE.capabilities, rule_sets=False),
    )
    monkeypatch.setitem(registry.PROVIDERS, "single", single)

    assert "filterset" in listed(capsys)

    monkeypatch.setenv("MAILCTL_PROVIDER", "single")

    assert "filterset" not in listed(capsys)
    assert "filterset" not in help_text(capsys)
    assert "filter" in listed(capsys)
    assert listed(capsys, "filterset") == {
        "list",
        "show",
        "backup",
        "backups",
        "restore",
        "activate",
        "deactivate",
    }
    assert "usage: mailctl filterset list" in help_text(
        capsys, "filterset", "list"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "work",
    [
        pytest.param(utilities.scripts.list_scripts, id="list"),
        pytest.param(utilities.scripts.read_script, id="show"),
        pytest.param(
            lambda session: utilities.backup.plan_backup(session, Config()),
            id="backup",
        ),
        pytest.param(
            lambda session: utilities.backup.plan_restore(
                session, utilities.backup.BackupFile(Path("b"), "[]")
            ),
            id="restore",
        ),
        pytest.param(
            lambda session: utilities.scripts.plan_activate(session, "x"),
            id="activate",
        ),
        pytest.param(utilities.scripts.plan_deactivate, id="deactivate"),
    ],
)
def test_filterset_work_is_refused_where_rule_sets_are_not(work):
    """#219: hiding the filterset group is the CLI's; the refusal is the
    utility's, so every front-end meets it, before anything is read."""
    single = replace(
        FAKE,
        name="single",
        capabilities=replace(FAKE.capabilities, rule_sets=False),
    )
    session = Session(single, FakeTransport())

    with pytest.raises(MailctlError) as refused:
        work(session)

    assert str(refused.value) == (
        "the single provider cannot list, show, back up, restore, or "
        "activate one of several filter sets: it does not declare the "
        "'rule_sets' capability"
    )
    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_a_rename_is_refused_by_a_host_without_rename(bare):
    """The utility holds the line for any front-end, not only the CLI."""
    session = fake_session(BARE)

    with pytest.raises(MailctlError, match="'rename' capability"):
        utilities.rules.plan_rename(session, "keep-boss", "The boss")

    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_the_bare_fake_declines_exactly_what_it_does_not_declare():
    assert declined_operations(BARE) == BARE.capabilities.declined


# ----------------------------------------------------------------------------
def test_a_switch_is_refused_by_a_host_without_disable(bare):
    """The utility holds the line for any front-end, not only the CLI."""
    session = fake_session(BARE)

    with pytest.raises(MailctlError, match="'disable' capability"):
        utilities.rules.plan_switch(session, "keep-boss", enable=False)

    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_no_stop_is_not_offered_without_stop(bare, capsys):
    assert "--no-stop" not in help_text(
        capsys, "filter", "add", "--provider", "bare"
    )
    assert "--no-stop" in help_text(capsys, "filter", "add")


# ----------------------------------------------------------------------------
def test_disable_extension_is_not_offered_without_extensions(bare, capsys):
    text = help_text(capsys, "filterset", "list", "--provider", "bare")

    assert "--disable-extension" not in text


# ----------------------------------------------------------------------------
def test_raw_is_not_offered_without_raw_query(bare, capsys):
    assert "--raw" not in help_text(
        capsys, "mail", "search", "--provider", "bare"
    )
    assert "--raw" in help_text(capsys, "mail", "search")


# ----------------------------------------------------------------------------
def test_a_raw_query_is_refused_by_a_provider_without_raw_query(fakes):
    """The utility holds the line for any front-end, not only the CLI."""
    session = fake_session(UNORDERED)

    with pytest.raises(MailctlError, match="'raw_query'"):
        utilities.messages.list_messages(session, "INBOX", raw="ALL")

    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_bare_declines_exactly_what_it_says():
    """Held here, not in the registry-wide check, which runs before BARE
    is defined; without ``mark`` both flag writes are declined."""
    assert declined_operations(BARE) == BARE.capabilities.declined
    assert {"add_flags", "remove_flags"} <= BARE.capabilities.declined


# ----------------------------------------------------------------------------
def test_mark_is_listed_only_where_declared(bare, capsys, monkeypatch):
    assert "mark" in listed(capsys, "mail")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert "mark" not in listed(capsys, "mail")


# ----------------------------------------------------------------------------
def test_mark_is_refused_by_a_provider_without_mark(fakes):
    """The utility holds the line for any front-end, before connecting."""
    session = fake_session(BARE)

    with pytest.raises(MailctlError, match="'mark'"):
        utilities.flags.plan_mark(session, "INBOX", [7], ("\\Seen",))

    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_the_fake_really_marked_and_unmarked_the_mail(fakes):
    session = fake_session()
    transport = fake_transport(session)

    plan = utilities.flags.plan_mark(
        session, "INBOX", [7, 8], ("\\Seen", "$Todo"), ()
    )
    utilities.flags.execute_mark(session, plan)

    assert transport.flags == {
        7: ("\\Seen", "$Todo"),
        8: ("\\Seen", "$Todo"),
    }

    plan = utilities.flags.plan_mark(session, "INBOX", [7], (), ("$Todo",))
    utilities.flags.execute_mark(session, plan)

    assert transport.flags[7] == ("\\Seen",)
    assert transport.flags[8] == ("\\Seen", "$Todo")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "command",
    ["mail view", "mail mark", "mail search", "filter add", "filter apply"],
)
def test_uidvalidity_is_offered_only_where_declared(
    bare, capsys, monkeypatch, command
):
    assert "--uidvalidity" in help_text(capsys, *command.split())

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert "--uidvalidity" not in help_text(capsys, *command.split())


# ----------------------------------------------------------------------------
def test_a_pin_is_refused_by_a_provider_without_uidvalidity(fakes):
    """Refused, not ignored: an unchecked pin would read as a checked
    one. Before connecting, for any front-end."""
    session = fake_session(BARE)

    with pytest.raises(MailctlError, match="'uidvalidity'"):
        utilities.messages.read_message(session, "INBOX", 7, 5)

    with pytest.raises(MailctlError, match="'uidvalidity'"):
        utilities.mail.criteria_like(session, "INBOX", 7, uidvalidity=5)

    assert session.opened == ()
    assert "uidvalidity" in BARE.capabilities.declined


# ----------------------------------------------------------------------------
def test_a_host_without_uidvalidity_still_lists_and_reads(fakes):
    """The concept is optional: without it nothing is recorded or checked,
    and the declined operation is never asked. Red if a utility calls it
    regardless -- the decline raises."""
    session = fake_session(BARE)
    criteria = Criteria()
    criteria.add("From", GITHUB)

    listing = utilities.messages.list_messages(session, "INBOX")
    content = utilities.messages.read_message(session, "INBOX", 7)
    like = utilities.mail.criteria_like(session, "INBOX", 7)
    plan = utilities.mail.plan_mail(
        session, criteria, ActionSpec(fileinto="INBOX.Lists"), "INBOX", ""
    )
    utilities.mail.execute_mail(session, plan)

    assert listing.uidvalidity is None
    assert content.uidvalidity is None
    assert plan.uidvalidity is None
    assert like.criteria


# ----------------------------------------------------------------------------
def test_the_fake_refuses_a_uid_from_its_own_old_numbering(fakes):
    """The check reads the host's value through the neutral interface,
    so a second provider's renumbering is refused the same way."""
    session = fake_session()
    fake_transport(session).validity["INBOX"] = 43

    with pytest.raises(MailctlError) as caught:
        utilities.flags.plan_mark(session, "INBOX", [7], ("\\Seen",), (), 42)

    assert caught.value.code == "uidvalidity_changed"
    assert fake_transport(session).flags == {}


# ----------------------------------------------------------------------------
def test_counts_are_offered_only_where_declared(bare, capsys, monkeypatch):
    assert "--counts" in help_text(capsys, "folder", "list")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert "--counts" not in help_text(capsys, "folder", "list")


# ----------------------------------------------------------------------------
def test_counts_are_refused_by_a_provider_without_folder_counts(fakes):
    """The utility holds the line for any front-end, before connecting."""
    session = fake_session(BARE)

    with pytest.raises(MailctlError, match="'folder_counts'"):
        utilities.folders.list_folder_counts(session)

    assert session.opened == ()
    assert {"count_support", "folder_status"} <= BARE.capabilities.declined


# ----------------------------------------------------------------------------
def test_the_fake_counts_its_folders_in_its_own_terms(fakes):
    counts = utilities.folders.list_folder_counts(fake_session())

    assert counts.sizes
    assert [
        (s.folder, s.messages, s.unseen, s.size) for s in counts.statuses
    ] == [("INBOX", 2, 1, 512), ("INBOX.Lists", 0, 0, 0)]


# ----------------------------------------------------------------------------
def test_connection_flags_are_the_providers_own(bare, capsys, monkeypatch):
    """A host that reads no --sieve-port does not offer one, and its help
    says nothing about MXroute."""
    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    text = connection_page(capsys)

    for flag in ("--sieve-port", "--sieve-tls", "--imap-host", "--host "):
        assert flag not in text

    assert "MXroute" not in text
    assert "MXRoute" not in text
    assert "--user" in text


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "refusal"),
    [
        (
            ["filter", "add", "--from", GITHUB, "--move-to", "L", "--first"],
            "'ordering'",
        ),
        (["filter", "move", "x", "--first"], "'ordering'"),
        (["filter", "disable", "x", "--yes"], "'disable'"),
        (["filter", "enable", "x", "--yes"], "'disable'"),
        (["filter", "rename", "x", "y", "--yes"], "'rename'"),
        (["filterset", "list", "--sieve-port", "4190"], "flag --sieve-port"),
        (
            ["filterset", "list", "--disable-extension", "mailbox"],
            "disabled_extensions",
        ),
        (["mail", "search", "--raw", "ALL"], "'raw_query'"),
        (["mail", "mark", "7", "--flag"], "'mark'"),
        (["folder", "list", "--counts"], "'folder_counts'"),
        (["mail", "view", "7", "--uidvalidity", "5"], "'uidvalidity'"),
        (["folder", "subscribe", "INBOX.Lists"], "'folder_visibility'"),
        (["folder", "unsubscribe", "INBOX.Lists"], "'folder_visibility'"),
        (
            ["folder", "create", "Quiet", "--no-subscribe", "--yes"],
            "'folder_visibility'",
        ),
        (
            [
                "filter",
                "add",
                "--from",
                GITHUB,
                "--move-to",
                "Quiet",
                "--create-folder",
                "--no-subscribe",
            ],
            "'folder_visibility'",
        ),
    ],
    ids=[
        "placement",
        "move-rule",
        "disable-rule",
        "enable-rule",
        "rename-rule",
        "connection-flag",
        "disable-extension",
        "raw-query",
        "mark",
        "folder-counts",
        "uidvalidity",
        "subscribe",
        "unsubscribe",
        "create-hidden",
        "add-create-hidden",
    ],
)
def test_a_hidden_option_given_anyway_is_refused_by_name(
    bare, capsys, argv, refusal
):
    """Refusal stays the backstop: named, and before any connection."""
    assert cli.main([*argv, "--provider", "bare"]) == 1

    error = capsys.readouterr().err

    assert "the bare provider cannot" in error
    assert refusal in error
    assert BareTransport.opened == 0


# ############################################################################
# Folder visibility -- subscription shows a folder only where declared (#39)
# ############################################################################


# ----------------------------------------------------------------------------
def test_subscription_commands_are_listed_only_where_declared(
    bare, capsys, monkeypatch
):
    """Red if 'folder subscribe' is offered on a host where subscribing
    shows nothing."""
    assert {"subscribe", "unsubscribe"} <= listed(capsys, "folder")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert not {"subscribe", "unsubscribe"} & listed(capsys, "folder")
    assert {"list", "create", "rename"} <= listed(capsys, "folder")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", ["folder create", "filter add"])
def test_no_subscribe_is_offered_only_where_declared(bare, capsys, command):
    """Red if --no-subscribe, a promise to hide, is offered where it
    hides nothing."""
    assert "--no-subscribe" in help_text(capsys, *command.split())
    assert "--no-subscribe" not in help_text(
        capsys, *command.split(), "--provider", "bare"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "work",
    [
        pytest.param(
            lambda session: utilities.folders.plan_subscription(
                session, "Lists", True
            ),
            id="subscribe",
        ),
        pytest.param(
            lambda session: utilities.folders.plan_subscription(
                session, "Lists", False
            ),
            id="unsubscribe",
        ),
        pytest.param(
            lambda session: utilities.folders.plan_folder_creation(
                session, "Quiet", subscribe=False
            ),
            id="create-hidden",
        ),
        pytest.param(
            lambda session: utilities.folders.plan_folder(
                session, Config(), "Quiet", create=True, subscribe=False
            ),
            id="target-hidden",
        ),
    ],
)
def test_hiding_or_showing_is_refused_without_folder_visibility(bare, work):
    """The utility holds the line for any front-end, before anything is
    read. Red if a plan reads the folders first, or accepts the request."""
    session = fake_session(BARE)

    with pytest.raises(MailctlError, match="'folder_visibility'"):
        work(session)

    assert session.opened == ()


# ----------------------------------------------------------------------------
def test_a_folder_is_created_unsubscribed_where_subscription_shows_nothing(
    bare,
):
    """Nothing is subscribed, and nothing is reported hidden. The bare
    transport declines subscribe, so a create that still tried would come
    back with a subscribe_error and turn this red."""
    session = fake_session(BARE)
    plan = utilities.folders.plan_folder_creation(session, "Quiet")

    assert not plan.target.subscribe
    assert not plan.target.by_subscription

    result = utilities.folders.execute_folder_creation(session, plan)

    assert result == FolderCreation(
        "INBOX.Quiet", subscribed=False, by_subscription=False
    )


# ----------------------------------------------------------------------------
def test_a_rename_carries_no_subscription_where_it_shows_nothing(
    bare, tmp_path
):
    """No subscribe or unsubscribe is sent, and the read-back checks no
    subscription. Red if either is asked of the bare transport, which
    declines both, or if a subscription check is still made."""
    session = fake_session(BARE)
    transport = fake_transport(session)
    transport.scripts["main"] = json.dumps(
        [{"name": "lists", "from": "x", "actions": ["file:INBOX.Lists"]}]
    )

    plan = utilities.folder_rename.plan_folder_rename(
        session, "Lists", "Archive"
    )
    result = utilities.folder_rename.execute_folder_rename(
        session, Config(backup_dir=tmp_path), plan
    )

    assert not plan.by_subscription
    assert transport.folders == ["INBOX", "INBOX.Archive"]
    assert result.subscribed == result.unsubscribed == ()
    assert result.subscription_errors == ()
    assert not [
        check for check in result.checks if "subscri" in check.label
    ], result.checks
    assert result.ok, result.checks


# ----------------------------------------------------------------------------
def one_unsubscribed(self) -> FolderListing:
    """The fake's folders, with INBOX.Lists left off the subscribed list."""
    return FolderListing(".", ["INBOX", "INBOX.Lists"], ["INBOX"])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "shown", "unshown"),
    [
        (["folder", "list"], "INBOX.Lists  (not subscribed)", "INBOX.Lists"),
        (
            ["folder", "list", "--counts"],
            "0B  (not subscribed)",
            "INBOX.Lists",
        ),
        (
            ["server", "test"],
            "not subscribed (exist, but webmail will not show them)",
            "folders:   2\n",
        ),
    ],
    ids=["list", "counts", "server-test"],
)
def test_no_folder_is_called_hidden_where_subscription_shows_nothing(
    fakes, capsys, monkeypatch, argv, shown, unshown
):
    """The same listing, one folder unsubscribed: marked under the fake's
    full offer, and not marked, or counted as shown, once the offer lacks
    ``folder_visibility``. Red if subscription wording reaches the output
    there; the first half is the control that the wording is looked for
    where it is printed."""
    monkeypatch.setenv("MAILCTL_PASSWORD", "not-a-real-password")
    monkeypatch.setattr(FakeTransport, "list_folders", one_unsubscribed)
    monkeypatch.setitem(
        registry.PROVIDERS,
        "unshown",
        replace(
            FAKE,
            name="unshown",
            capabilities=replace(FULL, folder_visibility=False),
        ),
    )

    assert cli.main([*argv, "--provider", "fake"]) == 0
    assert shown in capsys.readouterr().out

    assert cli.main([*argv, "--provider", "unshown"]) == 0

    out = capsys.readouterr().out

    assert unshown in out
    assert "subscri" not in out
    assert "webmail" not in out


# ----------------------------------------------------------------------------
def test_a_created_folder_is_reported_without_subscription_words(bare, capsys):
    """Red if the CLI says 'not subscribed (--no-subscribe)' about a
    folder nobody asked to hide."""
    code = cli.main(
        ["folder", "create", "Quiet", "--yes", "--provider", "bare"]
    )
    out = capsys.readouterr().out

    assert code == 0
    assert "Will create folder 'INBOX.Quiet'\n" in out
    assert "Created folder 'INBOX.Quiet'\n" in out
    assert "subscri" not in out


# ----------------------------------------------------------------------------
def test_an_unreadable_selection_falls_back_to_offering_everything(
    capsys, monkeypatch
):
    """Help is never where a bad setting is reported; the run is."""
    monkeypatch.setenv("MAILCTL_PROVIDER", "no-such-provider")

    assert "--first" in help_text(capsys, "filter", "add")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["help", "filter", "add", "--provider", "bare"],
        ["help", "--provider", "bare", "filter", "add"],
    ],
)
def test_help_shows_the_selected_providers_offer(bare, capsys, argv):
    """#153: 'help filter add' resolves the provider as 'filter add
    --help' does."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)

    assert stopped.value.code == 0

    text = capsys.readouterr().out

    assert text == help_text(capsys, "filter", "add", "--provider", "bare")
    assert text != help_text(capsys, "filter", "add")
    assert "--first" not in text
    assert BareTransport.opened == 0


# ############################################################################
# Criteria a host's rules cannot test (#152)
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_host_that_cannot_test_the_body_refuses_it_by_name(fakes):
    """The dialect answers for its own rule language: the fake keeps only
    From, so a body test is refused naming the provider, before anything
    is stored."""
    request = github_rule()
    request.criteria.add_body("merged")
    session = fake_session()
    before = dict(fake_transport(session).scripts)
    folder = utilities.folders.plan_folder(session, Config(), "Lists")

    with pytest.raises(MailctlError, match="the fake provider cannot test"):
        utilities.rules.plan_rule(session, Config(), request, folder)

    assert fake_transport(session).scripts == before


# ############################################################################
# Sorting a listing (#159)
# ############################################################################


# ----------------------------------------------------------------------------
def sorted_listing(session: Session):
    """``search --sort size --reverse --limit 1`` for GitHub's mail."""
    criteria = Criteria()
    criteria.add("From", GITHUB)

    return utilities.messages.list_messages(
        session,
        "INBOX",
        criteria=criteria,
        limit=1,
        order=model.SortOrder(model.SORT_SIZE, reverse=True),
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("server", [True, False], ids=["sorts", "does-not"])
def test_a_sorted_listing_makes_the_same_calls_whichever_provider(
    fake_imap, imap_session, fakes, server
):
    """Whether the host sorts is the dialect's reading of what the mail
    half advertises; the utility then makes the same calls on either
    provider -- one ordered search, or a search and a local sort."""
    fake_imap.messages = {7: github_message(7), 8: github_message(8)}
    fake = fake_session()

    if server:
        fake_imap.caps.add("SORT")
        fake_transport(fake).mail_caps = ["ORDERED"]

    real = Recorder(mxroute(imap=imap_session))
    recorded = Recorder(fake)

    sorted_listing(real.session)
    sorted_listing(recorded.session)

    names = [call[0] for call in real.calls]

    assert ("transport.sort_messages" in names) is server
    assert ("transport.search" in names) is not server
    assert recorded.calls == real.calls


# ----------------------------------------------------------------------------
def test_the_fake_sorts_by_its_own_sizes(fakes):
    """The fake is a working host: its largest GitHub message is listed,
    though it is not the newest, on either path."""
    for caps in ([], ["ORDERED"]):
        session = fake_session()
        transport = fake_transport(session)
        transport.mail_caps = caps
        transport.messages[6] = transport.messages[7] + "Body: long\r\n" * 5

        listing = sorted_listing(session)

        assert [message.uid for message in listing.messages] == [6], caps
        assert listing.more is True


# ----------------------------------------------------------------------------
def test_a_host_that_cannot_sort_is_sorted_by_the_utilities(bare):
    """``bare`` declines the ordered search outright; its dialect never
    says it sorts, so the utility sorts what it fetched and the declined
    operation is never called."""
    session = fake_session(BARE)
    transport = fake_transport(session)
    transport.messages[6] = transport.messages[7] + "Body: long\r\n" * 5

    listing = sorted_listing(session)

    assert [message.uid for message in listing.messages] == [6]

    with pytest.raises(MailctlError, match="the bare provider cannot"):
        transport.sort_messages("INBOX", model.SortOrder("size"), None, None)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("advertised", "sorts"),
    [
        (["IMAP4REV1", "SORT", "SORT=DISPLAY"], True),
        (["imap4rev1", "sort"], True),
        (["IMAP4REV1", "ESEARCH", "THREAD=REFS"], False),
        ([], False),
    ],
)
def test_mxroute_sorts_on_the_server_where_it_advertises_sort(
    advertised, sorts
):
    """Read at runtime from the capability list, never assumed."""
    assert MxrouteDialect.sorts_messages(advertised) is sorts


# ############################################################################
# A folder rename, on a host with nothing in common with MXroute (#5)
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_folder_rename_runs_through_a_second_provider(fakes, tmp_path):
    """The rename is utilities over the interface: the fake's own folder
    move, subscription list, and JSON rules all follow it."""
    session = fake_session()
    transport = fake_transport(session)
    transport.scripts["main"] = json.dumps(
        [
            {"name": "lists", "from": "x", "actions": ["file:INBOX.Lists"]},
            _stored("keep-boss", "boss"),
        ]
    )
    config = Config(backup_dir=tmp_path)

    plan = utilities.folder_rename.plan_folder_rename(
        session, "Lists", "Archive"
    )
    result = utilities.folder_rename.execute_folder_rename(
        session, config, plan
    )

    assert transport.folders == ["INBOX", "INBOX.Archive"]
    assert "INBOX.Archive" in transport.subscribed
    assert "INBOX.Lists" not in transport.subscribed
    assert [
        reference.folder
        for reference in FakeDialect.folder_references(
            transport.scripts["main"]
        )
    ] == ["INBOX.Archive", "x"]
    assert result.ok, result.checks


# ############################################################################
# Nothing about MXroute in another host's help or errors (#109, #51)
# ############################################################################

# What would give MXroute away in text written for another host: its name,
# the rule language it speaks, the webmail that writes the same script, and
# ManageSieve's own command. Case matters: "mxroute", the provider's name
# as a setting takes it, is how --provider's help names the default.
HOST_WORDS = re.compile(r"Sieve|MXroute|MXRoute|Roundcube|CHECKSCRIPT")


# ----------------------------------------------------------------------------
def commands_for(provider: str) -> list[str]:
    """Every group and command the parser built for ``provider`` has,
    offered or not, read off the parser rather than listed."""
    offer = registry.PROVIDERS[provider]
    parser = cli.build_parser(offer.capabilities, offer.wording)

    return sorted([*command_parsers(parser), *group_paths(parser)])


# ----------------------------------------------------------------------------
def test_the_command_list_is_read_off_the_parser(fakes):
    """Vacuous if it read nothing; too narrow if it missed a command."""
    names = commands_for("fake")

    assert {
        "filter add",
        "filterset list",
        "filter move",
        "filter disable",
        "server baseline",
        "help",
    } <= set(names)
    assert len(names) > 20


# ----------------------------------------------------------------------------
def test_another_hosts_help_says_nothing_about_mxroute(
    fakes, capsys, monkeypatch
):
    """#109: every help page the fake's parser builds is in its own words.

    MXroute's help is unchanged: the snapshot and help tests hold that."""
    monkeypatch.setenv("MAILCTL_PROVIDER", "fake")
    pages = {
        "(top)": help_text(capsys),
        "help connection": connection_page(capsys),
    }

    for name in commands_for("fake"):
        pages[name] = help_text(capsys, *name.split())

    found = {
        name: sorted(set(HOST_WORDS.findall(text)))
        for name, text in pages.items()
        if HOST_WORDS.search(text)
    }

    assert found == {}
    assert "Read, sort, and filter the mail" in pages["(top)"]


# A str.format field nobody filled in, such as "{rule_language}". Choice
# lists argparse prints ("{starttls,ssl,none}") hold commas, so never match;
# a group of one command lists it alone ("{migrate}"), which is the name of
# a command rather than a field.
PLACEHOLDER = re.compile(r"\{[A-Za-z_]\w*\}")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("provider", ["mxroute", "fake"])
def test_no_help_page_leaves_a_placeholder_unfilled(
    fakes, capsys, monkeypatch, provider
):
    """Every help page is written in the provider's words, filled in.

    Red if any help text is a template passed on unformatted, as
    optimize-rules' --activate was.
    """
    monkeypatch.setenv("MAILCTL_PROVIDER", provider)
    pages = {
        "(top)": help_text(capsys),
        "help connection": connection_page(capsys),
    }

    for name in commands_for(provider):
        pages[name] = help_text(capsys, *name.split())

    commands = {f"{{{word}}}" for name in pages for word in name.split()}
    found = {
        name: unfilled
        for name, text in pages.items()
        if (unfilled := sorted(set(PLACEHOLDER.findall(text)) - commands))
    }

    assert found == {}


# ----------------------------------------------------------------------------
def test_the_placeholder_check_sees_an_unfilled_template():
    """The check above, pointed at a template it should catch: the one
    --activate's help was, when the provider named the rule language."""
    template = "make the script the active one, the one {rule_language} runs"

    assert PLACEHOLDER.findall(template) == ["{rule_language}"]
    assert not PLACEHOLDER.search("--sieve-tls {starttls,ssl,none}")


# ----------------------------------------------------------------------------
def test_the_host_words_check_sees_mxroutes_help(capsys):
    """The check above, pointed at a host it should catch: the connection
    page, where the provider's own settings are described in its words."""
    assert HOST_WORDS.search(connection_page(capsys))


# ----------------------------------------------------------------------------
def run_fake(capsys, *argv: str) -> tuple[int, str]:
    """``mailctl ARGV --provider fake``: its exit code, and all it said."""
    code = cli.main([*argv, "--provider", "fake"])
    captured = capsys.readouterr()

    return code, captured.out + captured.err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "said"),
    [
        pytest.param(
            [
                "filter",
                "add",
                "--from",
                GITHUB,
                "--move-to",
                "New",
                "--create-folder",
                "--no-mail",
            ],
            "the server does not advertise folder creation on delivery and "
            "--no-mail was given, so 'New' cannot be created",
            id="needs-mail",
        ),
        pytest.param(
            [
                "filter",
                "apply",
                "--from",
                GITHUB,
                "--move-to",
                "Lists",
                "--max-messages",
                "0",
                "--yes",
            ],
            "but --max-messages is 0. NO existing message",
            id="max-messages",
        ),
        pytest.param(
            [
                "filter",
                "add",
                "--from",
                GITHUB,
                "--move-to",
                "Lists",
                "--dry-run",
            ],
            "",
            id="add-plan",
        ),
        pytest.param(["filterset", "list"], "* main", id="list"),
    ],
)
def test_another_hosts_output_and_errors_are_in_its_own_words(
    fakes, capsys, monkeypatch, argv, said
):
    """#109: a refusal, a plan, and a listing under the fake carry its
    words, and #51's flags are the CLI's, added to the core's condition."""
    monkeypatch.setenv("MAILCTL_PASSWORD", "not-a-real-password")

    _code, text = run_fake(capsys, *argv)

    assert said in text
    assert not HOST_WORDS.search(text), text


# ----------------------------------------------------------------------------
def test_the_fake_says_it_has_no_rule_sets_in_generic_words(
    fakes, capsys, monkeypatch
):
    monkeypatch.setattr(FakeTransport, "list_rule_sets", lambda _: ("", []))

    code, text = run_fake(capsys, "filterset", "list")

    assert code == 0
    assert text == "No filter sets on the server.\n"


# ----------------------------------------------------------------------------
def test_the_test_report_has_no_host_row_for_a_host_without_one(
    fakes, capsys, monkeypatch
):
    """#109: the fake reads no host setting, so no Host row is printed."""
    monkeypatch.setenv("MAILCTL_PASSWORD", "not-a-real-password")

    code, text = run_fake(capsys, "server", "test")

    assert code == 0
    assert "\nHost:" not in text
    assert "\nUser:" in text


# ############################################################################
# Optimizing a rule set, on a host with nothing in common with MXroute (#21)
# ############################################################################

# The same two rules on each host: one filter apart from the sender.
TWIN_SIEVE = """require ["fileinto"];
# rule:[github]
if header :contains "from" "noreply@github.com"
{
\tfileinto "x";
\tstop;
}
# rule:[gitlab]
if header :contains "from" "noreply@gitlab.com"
{
\tfileinto "x";
\tstop;
}
"""


# ----------------------------------------------------------------------------
def optimize(session: Session, config: Config) -> None:
    plan = utilities.optimize.plan_optimize(session)
    utilities.optimize.execute_optimize(session, config, plan)


# ----------------------------------------------------------------------------
def test_optimizing_makes_the_same_calls_whichever_provider(fakes, tmp_path):
    """The proposals are the utility's, over the neutral rules: each host
    is asked the same things, in the same shape, and only rewrites."""
    config = Config(backup_dir=tmp_path)
    real = Recorder(mxroute(sieve=rule_session(TWIN_SIEVE)))
    session = fake_session()
    fake_transport(session).scripts["main"] = json.dumps(
        [_stored("github", GITHUB), _stored("gitlab", "noreply@gitlab.com")]
    )
    fake = Recorder(session)

    optimize(real.session, config)
    optimize(fake.session, config)

    assert "dialect.rearrange_rules" in [call[0] for call in real.calls]
    assert fake.calls == real.calls


# ----------------------------------------------------------------------------
def test_the_fake_really_merged_its_rules(fakes, tmp_path):
    session = fake_session()
    transport = fake_transport(session)
    transport.scripts["main"] = json.dumps(
        [_stored("github", GITHUB), _stored("gitlab", "noreply@gitlab.com")]
    )

    optimize(session, Config(backup_dir=tmp_path))

    (merged,) = FakeDialect.read_rules(transport.scripts["main"])

    assert merged.name == "github"
    assert merged.tests[0].keys == (GITHUB, "noreply@gitlab.com")


# ----------------------------------------------------------------------------
def test_optimizing_is_refused_by_a_host_without_ordering(fakes):
    """Refused before the rule set is read."""
    session = fake_session(UNORDERED)

    with pytest.raises(MailctlError, match="the unordered provider cannot"):
        utilities.optimize.plan_optimize(session)

    assert fake_transport(session).opened == 0


# ----------------------------------------------------------------------------
def test_optimize_is_listed_only_where_ordering_is(bare, capsys, monkeypatch):
    """Hidden, not removed: given anyway, it is refused by name before
    anything connects."""
    assert "optimize" in listed(capsys, "filter")

    monkeypatch.setenv("MAILCTL_PROVIDER", "bare")

    assert "optimize" not in listed(capsys, "filter")
    assert cli.main(["filter", "optimize", "--dry-run"]) == 1
    assert "the bare provider cannot" in capsys.readouterr().err
    assert BareTransport.opened == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("json_flag", [[], ["--json"]], ids=["text", "json"])
def test_optimize_rules_speaks_in_the_fake_hosts_words(
    fakes, capsys, monkeypatch, json_flag
):
    """#109 for #21: a proposal of each kind, in words owing nothing to
    Sieve -- no ``:contains``, no MXroute, no Roundcube."""
    stored = [
        {"name": "all", "from": "github.com", "actions": ["file:G", "stop"]},
        {
            "name": "bills",
            "from": "bills@github.com",
            "actions": ["file:B", "stop"],
        },
        {"name": "again", "from": GITHUB, "actions": ["file:G", "stop"]},
        _stored("one", "one@x.test"),
        _stored("two", "two@x.test"),
    ]
    start = FakeTransport.__init__

    def seeded(self, *args, **kwargs):
        start(self, *args, **kwargs)
        self.scripts["main"] = json.dumps(stored)

    monkeypatch.setattr(FakeTransport, "__init__", seeded)

    code, text = run_fake(
        capsys, "filter", "optimize", "--dry-run", *json_flag
    )

    assert code == 0, text
    assert not HOST_WORDS.search(text), text
    assert ":contains" not in text
    assert "again" in text and "bills" in text and "two" in text


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("report", [[], ["--report"]], ids=["probe", "report"])
def test_probe_names_an_unrecognised_server_in_the_fake_hosts_words(
    fakes, capsys, report
):
    """#39: the fake has no server modules, so both halves are
    unrecognised; what probe and its report say owes nothing to Sieve or
    MXroute."""
    code, text = run_fake(capsys, "server", "probe", *report)

    assert code == 0, text
    assert "fake rules" in text
    assert not HOST_WORDS.search(text), text
