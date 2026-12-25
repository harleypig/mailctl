"""Rules: checked, read, planned into a script, and uploaded.

Merge, never overwrite: a new rule is merged into the parsed existing
script, and a parse failure is raised rather than fallen back from
(ADR 0002). Every upload goes through ``scripts.upload_script``, which
backs up first.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from .. import MailctlError
from ..config import Config
from ..criteria import Criteria
from ..engine import Session

# The PLACE_* names, the step kinds and the dispositions are re-exported
# (``X as X``): a front-end builds and renders the neutral model through
# the utilities alone, never importing a provider or a component.
from ..providers.base import (
    COPY as COPY,
)
from ..providers.base import (
    DELETE as DELETE,
)
from ..providers.base import (
    DISCARD as DISCARD,
)
from ..providers.base import (
    FILEINTO as FILEINTO,
)
from ..providers.base import (
    FLAG as FLAG,
)
from ..providers.base import (
    KEEP as KEEP,
)
from ..providers.base import (
    LEAVE as LEAVE,
)
from ..providers.base import (
    MOVE as MOVE,
)
from ..providers.base import (
    OTHER as OTHER,
)
from ..providers.base import (
    PLACE_AFTER as PLACE_AFTER,
)
from ..providers.base import (
    PLACE_BEFORE as PLACE_BEFORE,
)
from ..providers.base import (
    PLACE_FIRST as PLACE_FIRST,
)
from ..providers.base import (
    PLACE_LAST as PLACE_LAST,
)
from ..providers.base import (
    STOP as STOP,
)
from ..providers.base import (
    UNFLAG as UNFLAG,
)
from ..providers.base import (
    ActionSpec,
    ActionStep,
    DisplayDiff,
    Placement,
    Provider,
    action_names,
    disposition,
    refuse,
    validate_specifics,
)
from ..providers.registry import provider_for
from ..rules import Analysis, Rule, Shadow, analyze_placement, audit
from .events import EventSink
from .folders import (
    FOLDER_MISSING,
    FOLDER_SIEVE_CREATES,
    FolderPlan,
    check_folder,
    folder_alias,
    realize_folder,
)
from .scripts import (
    DEFAULT_SCRIPT_NAME,
    activates,
    fetch_active,
    require_not_empty,
    upload_script,
)

# ############################################################################
# Inputs
# ############################################################################


@dataclass(frozen=True)
class RuleRequest:
    """A rule to merge into the account's rule set.

    ``script``, ``activate``, and ``placement`` need a provider declaring
    ``rule_sets`` and ``ordering``. ``specifics`` carries provider-only
    parameters under namespaced keys, checked against the provider's
    schema before any network work (:func:`check_rule`).
    """

    criteria: Criteria
    actions: ActionSpec
    name: str | None = None
    script: str | None = None
    replace: bool = False
    placement: Placement | None = None
    activate: bool = False
    specifics: Mapping[str, object] = field(default_factory=dict)


# ############################################################################
# Capabilities a request needs
# ############################################################################


# ----------------------------------------------------------------------------
def check_move(config: Config) -> None:
    """Refuse moving a rule under a provider without ``ordering``.

    Needs no connection, so a front-end calls it before connecting;
    :func:`plan_move` holds the same line for any other caller.
    """
    require_capability(provider_for(config), "ordering")


# ----------------------------------------------------------------------------
def check_switch(config: Config) -> None:
    """Refuse disabling or enabling a rule under a provider without
    ``disable``.

    Needs no connection, so a front-end calls it before connecting;
    :func:`plan_switch` holds the same line for any other caller.
    """
    require_capability(provider_for(config), "disable")


# ----------------------------------------------------------------------------
def check_rename(config: Config, new_name: str) -> None:
    """Refuse renaming a rule under a provider without ``rename``, or to
    an empty name.

    Needs no connection, so a front-end calls it before connecting;
    :func:`plan_rename` holds the same lines for any other caller.
    """
    require_capability(provider_for(config), "rename")
    _require_name(new_name)


# ----------------------------------------------------------------------------
def _require_name(name: str) -> None:
    """Refuse an empty or blank rule name."""
    if not name.strip():
        raise MailctlError(
            "a filter's new name cannot be empty", code="filter_name_empty"
        )


# ----------------------------------------------------------------------------
def require_capability(
    provider: Provider | Session, name: str, construct: str | None = None
) -> None:
    """Refuse work needing a capability the provider does not declare.

    ``construct`` says what was asked for, where the capability's usual
    words (:data:`CAPABILITY_CONSTRUCTS`) do not fit the request.
    """
    if getattr(provider.capabilities, name):
        return

    raise refuse(
        provider.name,
        construct or CAPABILITY_CONSTRUCTS[name],
        f"it does not declare the {name!r} capability",
        code="unsupported",
    )


# What a request asks for, in words, when it needs each capability.
CAPABILITY_CONSTRUCTS = {
    "disable": "switch a filter off or on without removing it",
    "folder_counts": "count the messages in every folder in one request",
    "folder_visibility": "show or hide a folder by subscribing to it",
    "mark": "set or clear a message's flags",
    "ordering": "place a filter at a position in evaluation order",
    "raw_query": "search with a query in its own search language",
    "rename": "change a filter's name",
    "rule_sets": "name or activate one of several filter sets",
    "send": "send a message",
    "stop": "end evaluation after a filter",
    "uidvalidity": "check a message UID against the numbering it came from",
}


# ############################################################################
# Reading rules
# ############################################################################


@dataclass(frozen=True)
class RulesReport:
    """A script's rules in evaluation order, and which cannot fire;
    ``source`` is the script as the host stores it."""

    script: str
    rules: list[Rule]
    findings: list[Shadow]
    source: str = ""


# ----------------------------------------------------------------------------
def read_rules(session: Session, script: str | None = None) -> RulesReport:
    """Read a script's rules and audit their order.

    The audit is about order, so a provider that does not declare
    ``ordering`` has nothing for it to find.
    """
    name = script or session.transport.active_rule_set()

    if not name:
        raise MailctlError(
            "no active filter set on the server, so there are no filters to "
            "show.",
            code="no_active_script",
            fields={"operation": "filterset list"},
        )

    source = session.transport.read_rule_set(name)
    rules = session.dialect.read_rules(source)
    findings = audit(rules) if session.capabilities.ordering else []

    return RulesReport(name, rules, findings, source)


# ----------------------------------------------------------------------------
def filter_sources(session: Session, report: RulesReport) -> list[str]:
    """Each read filter's own text in the filter set, one entry per rule
    in order, exactly as the host stores it. Offline."""
    return session.dialect.rule_sources(report.source)


@dataclass(frozen=True)
class FilterDocument:
    """A read filter as ``filter add`` takes it: written back with
    ``replace``, these make the same filter."""

    criteria: Criteria
    actions: ActionSpec


# ----------------------------------------------------------------------------
def filter_documents(
    session: Session, report: RulesReport
) -> list[FilterDocument | MailctlError]:
    """Each read filter's document, one entry per rule in order, or why
    it has none: the refusal, coded ``filter_not_modelled``. Offline.

    A document is given only where it is checked: the rule it writes
    with ``replace``, read back, is the one there now, and reads back as
    the same document. A ``fileinto :create`` is written back as it is:
    the document has no key for it, and a replace keeps it
    (:func:`keep_delivery_create`).
    """
    documents: list[FilterDocument | MailctlError] = []

    for rule in report.rules:
        try:
            documents.append(filter_document(session, report, rule))

        except MailctlError as exc:
            documents.append(exc)

    return documents


# ----------------------------------------------------------------------------
def filter_document(
    session: Session, report: RulesReport, rule: Rule
) -> FilterDocument:
    """One read filter's document, as :func:`filter_documents` gives it;
    refused, coded ``filter_not_modelled``, where it has none."""
    try:
        return _filter_document(session, report, rule)

    except MailctlError as exc:
        why = exc.fields.get("why", str(exc))

        raise _not_modelled(rule.name, str(why)) from exc


# ----------------------------------------------------------------------------
def _filter_document(
    session: Session, report: RulesReport, rule: Rule
) -> FilterDocument:
    """One rule's document, as ``read_filter`` reads it with the rule's
    own ``stop``, checked by writing it back."""
    dialect = session.dialect
    source = report.source

    if dialect.rule_names(source).count(rule.name) != 1:
        raise _not_modelled(rule.name, "another filter has the same name")

    criteria, spec = dialect.read_filter(source, rule.name)
    spec = replace(spec, stop=rule.stops)
    after = dialect.add_rule(
        source,
        rule.name,
        criteria,
        dialect.translate_actions(
            spec, spec.fileinto or "", creates_folder(session, rule)
        ),
        replace=True,
        placement=None,
    )
    rewritten = dialect.read_rules(after)

    # A rule with no name written is added again, not replaced.
    if len(rewritten) != len(report.rules):
        raise _not_modelled(
            rule.name, "it has no name written in the filter set"
        )

    reread, respec = dialect.read_filter(after, rule.name)
    same_rule = rewritten[rule.index] == rule
    same_document = (reread, replace(respec, stop=rule.stops)) == (
        criteria,
        spec,
    )

    if not (same_rule and same_document):
        raise _not_modelled(rule.name, "mailctl would write it differently")

    return FilterDocument(criteria, spec)


# ----------------------------------------------------------------------------
def _not_modelled(name: str, why: str) -> MailctlError:
    return MailctlError(
        f"filter {name!r} cannot be opened for editing: {why}",
        code="filter_not_modelled",
        fields={"filter": name, "why": why},
    )


# ----------------------------------------------------------------------------
def describe_actions(
    session: Session, actions: Iterable
) -> tuple[ActionStep, ...]:
    """What a rule's actions do, in neutral terms, for a front-end to word:
    a plan's translated actions, or a read rule's ``actions``."""
    return session.dialect.describe_actions(actions)


# ----------------------------------------------------------------------------
def describe_rule(session: Session, rule: Rule) -> tuple[ActionStep, ...]:
    """What a read rule does, in neutral terms, each step with the folder
    or flag it acts with (#504): from its ``commands``, or its ``actions``
    where it has none."""
    return describe_actions(session, rule.commands or rule.actions)


# ----------------------------------------------------------------------------
def describe_rules(
    session: Session, rules: Iterable[Rule]
) -> list[tuple[ActionStep, ...]]:
    """What each read rule does, in neutral terms: one entry per rule, in
    the order given, as :func:`describe_rule` reads it."""
    return [describe_rule(session, rule) for rule in rules]


# ############################################################################
# Actions
# ############################################################################


# ----------------------------------------------------------------------------
def reject_actions(config: Config, requested: Iterable[str]) -> None:
    """Refuse actions the configured provider will not emit, and say why.

    Needs no connection, so a front-end calls it before connecting.
    """
    provider_for(config).dialect.refuse_actions(requested)


# ----------------------------------------------------------------------------
def check_rule(
    config: Config,
    request: RuleRequest,
    provider: Provider | Session | None = None,
) -> None:
    """Refuse a rule the provider cannot express, before any network work.

    Every refusal goes through one error (``providers.base.refuse``) naming
    the provider, the construct, and why. ``provider`` defaults to the one
    ``config`` selects; :func:`plan_rule` passes its own.
    """
    provider = provider or provider_for(config)
    caps = provider.capabilities

    folder = request.actions.fileinto or config.default_folder or ""
    requested = action_names(request.actions, folder)

    if not requested:
        raise MailctlError("no action requested", code="no_action")

    unsupported = requested - caps.actions

    if unsupported:
        raise refuse(
            provider.name,
            f"emit {', '.join(sorted(unsupported))}",
            f"it declares only {', '.join(sorted(caps.actions)) or 'none'}",
            code="unsupported",
        )

    if request.placement is not None:
        require_capability(provider, "ordering")

    if request.script or request.activate:
        require_capability(provider, "rule_sets")

    if request.actions.stop:
        require_capability(provider, "stop")

    validate_specifics(provider.name, caps.specifics, request.specifics)

    request.criteria.check_deliverable()


# ----------------------------------------------------------------------------
def usual_stop(
    provider: Provider | Session, spec: ActionSpec, folder: str
) -> bool | None:
    """Whether a rule doing what ``spec`` does with the message, given its
    resolved ``folder``, usually ends evaluation on this provider: what it
    declares in ``usual_stop``, None where it declares nothing (#510).

    It is not the default :func:`resolve_stop` applies, which the command
    line's promise keeps as it is; a front-end shows it beside the value
    sent, and may start from it.
    """
    return provider.capabilities.usual_stop.get(disposition(spec, folder))


# ----------------------------------------------------------------------------
def resolve_stop(provider: Provider | Session, spec: ActionSpec) -> ActionSpec:
    """Settle a spec's ``stop`` default from the provider's capabilities.

    None asks for the provider's default, which is to stop where it
    declares ``stop``: a host that cannot end evaluation is not asked to,
    so a rule nobody asked to stop is never refused for it. An explicit
    True or False is left as it was.
    """
    if spec.stop is not None:
        return spec

    return replace(spec, stop=provider.capabilities.stop)


# ----------------------------------------------------------------------------
def default_rule_name(criteria: Criteria) -> str:
    """Derive a stable rule name from the first criterion.

    Letters and digits in any script are kept (``Café`` gives
    ``subject-café``): Roundcube's ``# rule:[...]`` marker holds UTF-8, so
    there is nothing to gain from dropping them. NFC first, so an accent
    typed as a combining mark stays on its letter instead of becoming a
    separator. With no header term, the first body test names it
    (``body-...``).
    """
    if criteria.terms:
        label, value = criteria.terms[0].header, criteria.terms[0].value

    else:
        label, value = "body", criteria.body[0]

    value = unicodedata.normalize("NFC", value)
    slug = re.sub(r"[\W_]+", "-", value).strip("-").lower()

    return f"{label.lower()}-{slug}"[:60] or DEFAULT_SCRIPT_NAME


# ############################################################################
# Adding and removing rules
# ############################################################################


@dataclass(frozen=True)
class RulePlan:
    """A rule merged into the script, not yet uploaded.

    ``actions`` are the provider's own and opaque here; ``steps`` are what
    they do, in neutral terms, for a front-end to word.
    """

    name: str
    script: str
    before: str
    after: str
    criteria: Criteria
    actions: list
    steps: tuple[ActionStep, ...]
    placement: Analysis
    diff: DisplayDiff
    folder: FolderPlan
    active: str | None
    activate: bool

    # Whether the rule ends evaluation, settled; what it does with the
    # message, one of the DISPOSITIONS; and whether stopping is what the
    # provider declares usual for that, None where it declares nothing
    # (#510).
    stop: bool = False
    disposition: str = ""
    usual_stop: bool | None = None


@dataclass(frozen=True)
class RemovalPlan:
    """A rule taken out of the script, not yet uploaded."""

    rule: str
    script: str
    before: str
    after: str
    diff: DisplayDiff
    active: str | None
    activate: bool

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return self.before != self.after


@dataclass(frozen=True)
class MovePlan:
    """A rule moved within the script, not yet uploaded.

    Positions are 0-based over the whole script. ``placement`` judges the
    rule where it lands, both ways: what would stop it running, and what it
    would now stop.
    """

    rule: str
    script: str
    before: str
    after: str
    from_index: int
    to_index: int
    count: int
    placement: Analysis
    diff: DisplayDiff
    active: str | None
    activate: bool

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return self.from_index != self.to_index


@dataclass(frozen=True)
class SwitchPlan:
    """A rule switched off or on, not yet uploaded.

    ``enable`` is the state asked for. A rule already in it leaves the
    script as it was, and ``changes`` is False.
    """

    rule: str
    enable: bool
    script: str
    before: str
    after: str
    diff: DisplayDiff
    active: str | None
    activate: bool

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return self.after != self.before


@dataclass(frozen=True)
class RenamePlan:
    """A rule given a new name, not yet uploaded.

    ``new_name`` the same as ``rule`` leaves the script as it was, and
    ``changes`` is False.
    """

    rule: str
    new_name: str
    script: str
    before: str
    after: str
    diff: DisplayDiff
    active: str | None
    activate: bool

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return self.after != self.before


# ----------------------------------------------------------------------------
def missing_extensions(
    session: Session, spec: ActionSpec, folder: FolderPlan
) -> list[str]:
    """Return the extensions the rule needs that the server does not list."""
    needed = session.dialect.required_features(
        resolve_stop(session, spec), folder.folder, folder.use_create
    )

    return session.dialect.missing_features(
        needed, session.transport.rules_capabilities()
    )


# ----------------------------------------------------------------------------
def placement_analysis(
    provider: Provider | Session,
    before: str,
    name: str,
    criteria: Criteria,
    actions: list,
    placement: Placement | None = None,
) -> Analysis:
    """Judge a rule at the position it will actually occupy.

    A rule of the same name is dropped from the comparison set first. With
    a replace the old copy is being overwritten, so leaving it in would
    have the new rule shadowed by the version it replaces -- and would put
    the indexes out by one, since ``position`` counts the other rules only.

    A provider that does not declare ``ordering`` evaluates every rule on
    its own, so no position can shadow one and the analysis is empty.
    """
    if not provider.capabilities.ordering:
        return Analysis()

    dialect = provider.dialect
    present = dialect.read_rules(before)
    rules = [entry for entry in present if entry.name != name]

    candidate = dialect.candidate_rule(name, criteria, actions)

    # Resolved against every name in the script, including the one being
    # replaced -- that is how "no placement, so leave it where it is" finds
    # where it currently is.
    #
    # NOT rule_from_criteria's index=-1 default: analyze_placement clamps
    # with max(0, at_index), so a -1 here would mean the FRONT of the
    # script rather than the end of it.
    at_index = dialect.position(
        [entry.name for entry in present], placement, name
    )

    return analyze_placement(rules, candidate, at_index=at_index)


# ----------------------------------------------------------------------------
def creates_folder(session: Session, rule: Rule) -> bool:
    """Whether ``rule``, as read from the server, creates the folder it
    files into as mail arrives."""
    return any(step.creates for step in describe_rule(session, rule))


# ----------------------------------------------------------------------------
def keep_delivery_create(
    session: Session,
    config: Config,
    request: RuleRequest,
    folder: FolderPlan,
    source: str | None = None,
) -> FolderPlan:
    """``folder`` as a replace leaves it: where the rule being replaced
    creates its folder as mail arrives, so does the new one (#679 - edit
    drops :create).

    Nothing a front-end sends says whether a rule creates its folder, so
    it is read off the rule in place rather than asked for. It is dropped
    only where ``disabled_extensions`` or the server rules it out, and
    ``mailbox_disabled_by`` then names the setting.

    :func:`plan_rule` settles this itself, from ``source``, the rule set
    it read. A front-end that reports the folder before planning calls it
    without ``source``, which reads the rule set. Read-only.
    """
    if not request.replace or not folder.folder or folder.use_create:
        return folder

    if source is None:
        _, source, _ = fetch_active(session, request.script)

    name = request.name or default_rule_name(request.criteria)
    replaced = next(
        (
            rule
            for rule in session.dialect.read_rules(source)
            if rule.name == name
        ),
        None,
    )

    if replaced is None or not creates_folder(session, replaced):
        return folder

    delivery = session.dialect.delivery_create(
        config, session.transport.rules_capabilities()
    )

    if not delivery.usable:
        return replace(folder, mailbox_disabled_by=delivery.disabled_by)

    if folder.status != FOLDER_MISSING:
        return replace(folder, keeps_create=True)

    return replace(
        folder,
        status=FOLDER_SIEVE_CREATES,
        alias=folder_alias(session, folder.folder, folder.delimiter),
    )


# ----------------------------------------------------------------------------
def plan_rule(
    session: Session,
    config: Config,
    request: RuleRequest,
    folder: FolderPlan,
) -> RulePlan:
    """Merge a rule into the active script without uploading it.

    Never overwrites: the rule is merged into the parsed existing script,
    and a parse failure is raised rather than fallen back from (ADR 0002).
    A rule the provider cannot express is refused before the script is
    read (:func:`check_rule`). A rule needing an extension named in
    ``disabled_extensions`` is refused; the one with a fallback,
    ``mailbox``, was already dropped by :func:`plan_folder`. Criteria the
    host's rules cannot test -- a body test on a server without the
    feature, say -- are refused too, since a test has no fallback.

    The plan's ``folder`` is ``folder`` as :func:`keep_delivery_create`
    leaves it.
    """
    check_rule(config, request, session)
    request.criteria.require_terms()
    check_folder(session, folder)

    dialect = session.dialect
    settled = resolve_stop(session, request.actions)
    actions = dialect.translate_actions(
        settled, folder.folder, folder.use_create
    )
    dialect.check_actions(config, actions)
    dialect.check_criteria(
        config, request.criteria, session.transport.rules_capabilities()
    )
    name = request.name or default_rule_name(request.criteria)
    script, before, active = fetch_active(session, request.script)

    # Translated again only now: the refusals above come before the rule
    # set is read, and only the rule set says what a replace keeps.
    folder = keep_delivery_create(session, config, request, folder, before)
    actions = dialect.translate_actions(
        settled, folder.folder, folder.use_create
    )

    after = dialect.add_rule(
        before,
        name,
        request.criteria,
        actions,
        replace=request.replace,
        placement=request.placement,
    )

    return RulePlan(
        name=name,
        script=script,
        before=before,
        after=after,
        criteria=request.criteria,
        actions=actions,
        steps=dialect.describe_actions(actions),
        placement=placement_analysis(
            session,
            before,
            name,
            request.criteria,
            actions,
            request.placement,
        ),
        diff=dialect.diff(before, after, script),
        folder=folder,
        active=active,
        activate=activates(script, active, request.activate),
        stop=bool(settled.stop),
        disposition=disposition(settled, folder.folder),
        usual_stop=usual_stop(session, settled, folder.folder),
    )


# ----------------------------------------------------------------------------
def plan_removal(
    session: Session,
    rule: str,
    script: str | None = None,
    activate: bool = False,
) -> RemovalPlan:
    """Take a named rule out of the script without uploading the result."""
    name, before, active = fetch_active(session, script)

    require_not_empty(name, before)

    after = session.dialect.remove_rule(before, rule)

    return RemovalPlan(
        rule,
        name,
        before,
        after,
        session.dialect.diff(before, after, name),
        active,
        activates(name, active, activate),
    )


# ----------------------------------------------------------------------------
def plan_move(
    session: Session,
    rule: str,
    placement: Placement,
    script: str | None = None,
    activate: bool = False,
) -> MovePlan:
    """Reorder a named rule without restating it, and without uploading.

    Refused, before the script is read, by a provider that does not
    declare ``ordering``.
    """
    require_capability(session, "ordering")

    name, before, active = fetch_active(session, script)

    require_not_empty(name, before)

    dialect = session.dialect
    after = dialect.move_rule(before, rule, placement)

    present = dialect.read_rules(before)
    names = [entry.name for entry in present]
    from_index = names.index(rule)
    to_index = dialect.position(names, placement, rule)

    candidate = present[from_index]
    others = present[:from_index] + present[from_index + 1 :]

    return MovePlan(
        rule=rule,
        script=name,
        before=before,
        after=after,
        from_index=from_index,
        to_index=to_index,
        count=len(present),
        placement=analyze_placement(others, candidate, at_index=to_index),
        diff=dialect.diff(before, after, name),
        active=active,
        activate=activates(name, active, activate),
    )


# ----------------------------------------------------------------------------
def plan_switch(
    session: Session,
    rule: str,
    enable: bool,
    script: str | None = None,
    activate: bool = False,
) -> SwitchPlan:
    """Switch a named rule off (``enable`` False) or on, without uploading.

    The rule is kept either way; only whether it runs changes. Refused,
    before the script is read, by a provider that does not declare
    ``disable``.
    """
    require_capability(session, "disable")

    name, before, active = fetch_active(session, script)

    require_not_empty(name, before)

    dialect = session.dialect
    switch = dialect.enable_rule if enable else dialect.disable_rule
    after = switch(before, rule)

    return SwitchPlan(
        rule=rule,
        enable=enable,
        script=name,
        before=before,
        after=after,
        diff=dialect.diff(before, after, name),
        active=active,
        activate=activates(name, active, activate),
    )


# ----------------------------------------------------------------------------
def plan_rename(
    session: Session,
    rule: str,
    new_name: str,
    script: str | None = None,
    activate: bool = False,
) -> RenamePlan:
    """Give a named rule a new name without uploading the result.

    Only the name changes: the dialect edits it in place, so the diff is
    of the script's own bytes. Refused, before the script is read, by a
    provider that does not declare ``rename`` and for an empty name; the
    dialect refuses an unknown rule, a name already taken, and one the
    host cannot store.
    """
    require_capability(session, "rename")
    _require_name(new_name)

    name, before, active = fetch_active(session, script)

    require_not_empty(name, before)

    dialect = session.dialect
    after = dialect.rename_rule(before, rule, new_name)

    return RenamePlan(
        rule=rule,
        new_name=new_name,
        script=name,
        before=before,
        after=after,
        diff=dialect.raw_diff(before, after, name),
        active=active,
        activate=activates(name, active, activate),
    )


# ----------------------------------------------------------------------------
def execute_script_change(
    session: Session,
    config: Config,
    plan: RulePlan | RemovalPlan | MovePlan | SwitchPlan | RenamePlan,
    on_event: EventSink | None = None,
) -> Path:
    """Upload a planned rule change; return the backup's path.

    A rule's target folder, when it is planned for IMAP creation, is
    created here -- after the server has accepted the script and before it
    is stored -- so neither a dry run nor a rejected script leaves a stray
    folder, and the rule never goes live pointing at a missing one.
    """
    before_put: Callable[[], None] | None = None

    if isinstance(plan, RulePlan):
        session.dialect.check_actions(config, plan.actions)
        session.dialect.check_criteria(
            config, plan.criteria, session.transport.rules_capabilities()
        )
        folder = plan.folder

        def create_target() -> None:
            realize_folder(session, folder, on_event)

        before_put = create_target

    return upload_script(
        session,
        config,
        plan.script,
        plan.before,
        plan.after,
        on_event,
        before_put,
        active=plan.active,
        activate=plan.activate,
    )
