"""Adding matches to a filter already saved, changing nothing else in it.

``filter add --replace`` states a filter whole; this adds to the one that is
there, keeping its place, its name, what it does, and how its rows are
compared. The matches may come from a message, and are then worked out here,
so that every front-end adds the same ones.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from email.message import Message
from pathlib import Path

from .. import MailctlError
from ..config import Config
from ..criteria import Criteria, Term
from ..engine import Session
from ..providers.base import ActionStep, DisplayDiff, Provider
from ..providers.registry import provider_for
from ..rules import Analysis
from .events import EventSink, require_changes
from .mail import PickedMessage, criteria_like, header_text
from .rules import (
    FilterDocument,
    RulesReport,
    creates_folder,
    filter_document,
    placement_analysis,
    require_capability,
    usual_stop,
)
from .scripts import (
    activates,
    fetch_active,
    require_not_empty,
    upload_script,
)

# What the added matches do to the mail the filter takes: any one match is
# enough, so it takes more; every match is needed, so it takes less; or
# nothing was added.
WIDENS = "widens"
NARROWS = "narrows"
UNCHANGED = "none"


@dataclass(frozen=True)
class LikeMessage:
    """The message to take a match from, as ``criteria_like`` finds it."""

    uid: int
    folder: str
    derive: str = "auto"
    uidvalidity: int | None = None


@dataclass(frozen=True)
class ExtendRequest:
    """Matches to add to the saved filter ``name``.

    ``matches`` holds the ones given outright; only its header and body
    tests are read, since how they are combined and compared is the
    filter's own. One on the header ``like`` picks replaces what it picks.
    """

    name: str
    matches: Criteria = field(default_factory=Criteria)
    like: LikeMessage | None = None
    script: str | None = None
    activate: bool = False


@dataclass(frozen=True)
class ExtendPlan:
    """A filter with matches added, not yet uploaded.

    ``extended`` is the whole filter as it would be. ``added`` holds the
    matches it gains, and ``present`` the filter's own rows that already do
    what was asked for. ``match_changed`` is set where its one row was
    saved as "every row must match" and now any row is enough.
    ``message`` is the one a match was taken from, and ``skipped`` the
    headers asked for that it lacks.
    """

    name: str
    script: str
    before: str
    after: str
    extended: FilterDocument
    added: Criteria
    present: Criteria
    match_changed: bool
    steps: tuple[ActionStep, ...]
    missing_extensions: tuple[str, ...]
    placement: Analysis
    diff: DisplayDiff
    active: str | None
    activate: bool
    usual_stop: bool | None = None
    message: PickedMessage | None = None
    skipped: tuple[str, ...] = ()

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return bool(self.added)

    # ------------------------------------------------------------------------
    @property
    def effect(self) -> str:
        """``WIDENS``, ``NARROWS``, or ``UNCHANGED``."""
        if not self.added:
            return UNCHANGED

        return WIDENS if self.extended.criteria.match == "any" else NARROWS


# ############################################################################
# Planning
# ############################################################################


# ----------------------------------------------------------------------------
def check_extend(
    config: Config,
    request: ExtendRequest,
    provider: Provider | Session | None = None,
) -> None:
    """Refuse a request no server could carry out.

    Needs no connection, so a front-end calls it before connecting;
    :func:`plan_extend` holds the same lines for any other caller.
    """
    if request.script or request.activate:
        require_capability(provider or provider_for(config), "rule_sets")

    request.matches.check_deliverable()

    if request.like is None:
        request.matches.require_terms()


# ----------------------------------------------------------------------------
def plan_extend(
    session: Session, config: Config, request: ExtendRequest
) -> ExtendPlan:
    """Add matches to a saved filter without uploading the result.

    Refused, coded ``no_such_filter``, where no filter has the name;
    ``filter_not_modelled`` where it is switched off or mailctl cannot
    write it back as it is; and ``no_criteria`` where the message has none
    of the headers a match is taken from.
    """
    check_extend(config, request, session)

    dialect = session.dialect
    script, before, active = fetch_active(session, request.script)

    require_not_empty(script, before)

    saved, creates = _saved(session, script, before, request.name)
    explicit = _explicit(request, saved.criteria)
    asked, message, skipped = explicit, None, ()

    if request.like is not None:
        like = criteria_like(
            session,
            request.like.folder,
            request.like.uid,
            explicit,
            request.like.derive,
            request.like.uidvalidity,
        )
        asked, message = like.criteria, like.message
        skipped = tuple(like.skipped)

        if not asked:
            raise _nothing_taken(request.name, request.like, message)

    added, present = _sort_out(
        saved.criteria, asked, explicit, message and message.headers
    )
    capabilities = session.transport.rules_capabilities()

    # Only what is added: disabled_extensions governs what mailctl writes,
    # not what the filter already held.
    if added:
        dialect.check_criteria(config, added, capabilities)

    criteria, match_changed = _with_added(saved.criteria, added)
    extended = FilterDocument(criteria, saved.actions)
    folder = saved.actions.fileinto or ""
    actions = dialect.translate_actions(saved.actions, folder, creates)
    after = before

    if added:
        after = dialect.add_rule(
            before,
            request.name,
            criteria,
            actions,
            replace=True,
            placement=None,
        )

    needed = dialect.required_features(saved.actions, folder, creates)

    return ExtendPlan(
        name=request.name,
        script=script,
        before=before,
        after=after,
        extended=extended,
        added=added,
        present=present,
        match_changed=match_changed,
        steps=dialect.describe_actions(actions),
        missing_extensions=tuple(
            dialect.missing_features(needed, capabilities)
        ),
        placement=placement_analysis(
            session, before, request.name, criteria, actions
        ),
        diff=dialect.diff(before, after, script),
        active=active,
        activate=activates(script, active, request.activate),
        usual_stop=usual_stop(session, saved.actions, folder),
        message=message,
        skipped=skipped,
    )


# ----------------------------------------------------------------------------
def _saved(
    session: Session, script: str, source: str, name: str
) -> tuple[FilterDocument, bool]:
    """The filter ``name`` as it stands, and whether it creates the folder
    it files into; refused where it cannot be written back as it is."""
    report = RulesReport(
        script, session.dialect.read_rules(source), [], source
    )
    rule = next((item for item in report.rules if item.name == name), None)

    if rule is None:
        known = ", ".join(item.name for item in report.rules) or "(none)"

        raise MailctlError(
            f"no filter named {name!r} in filter set {script!r}. Known "
            f"filters: {known}",
            code="no_such_filter",
            fields={"filter": name},
        )

    try:
        document = filter_document(session, report, rule)

    except MailctlError as exc:
        why = exc.fields["why"]
        hint = "; enable it first" if rule.disabled else ""

        raise MailctlError(
            f"filter {name!r} cannot be extended: {why}{hint}",
            code=exc.code,
            fields=exc.fields,
        ) from exc

    return document, creates_folder(session, rule)


# ----------------------------------------------------------------------------
def _explicit(request: ExtendRequest, saved: Criteria) -> Criteria:
    """The matches given outright, compared as the filter compares."""
    if request.matches.body and saved.compare != "contains":
        raise MailctlError(
            f"every match of filter {request.name!r} compares by "
            f"{saved.compare!r}, and a body match is always a substring "
            f"test, so the filter cannot take one",
            code="body_compare",
            fields={"compare": saved.compare, "filter": request.name},
        )

    return Criteria(
        terms=list(request.matches.terms),
        match=saved.match,
        compare=saved.compare,
        body=list(request.matches.body),
    )


# ----------------------------------------------------------------------------
def _nothing_taken(
    name: str, like: LikeMessage, message: PickedMessage
) -> MailctlError:
    headers = "List-Id or From" if like.derive == "auto" else repr(like.derive)

    return MailctlError(
        f"message uid {message.uid} in {message.folder!r} has no {headers} "
        f"header, so there is no match to take from it",
        code="no_criteria",
        fields={
            "filter": name,
            "folder": message.folder,
            "uid": message.uid,
        },
    )


# ----------------------------------------------------------------------------
def _sort_out(
    saved: Criteria,
    asked: Criteria,
    explicit: Criteria,
    headers: Message | None,
) -> tuple[Criteria, Criteria]:
    """``asked`` split into the matches ``saved`` lacks, and the rows of
    ``saved`` that already do the rest.

    A match given outright is there where the same header and value are,
    ignoring case. One taken from the message is there where a row on its
    header already matches that message.
    """
    added = replace(saved, terms=[], body=[])
    present = replace(saved, terms=[], body=[])
    given = {term.header.upper() for term in explicit.terms}

    for term in asked.terms:
        if term.header.upper() in given or headers is None:
            row = _same(saved.terms, term)

        else:
            row = _matching(saved, term.header, headers)

        if row is not None:
            if row not in present.terms:
                present.terms.append(row)

        elif _same(added.terms, term) is None:
            added.terms.append(term)

    for value in asked.body:
        held = _same_text(saved.body, value)

        if held is not None:
            if held not in present.body:
                present.body.append(held)

        elif _same_text(added.body, value) is None:
            added.body.append(value)

    return added, present


# ----------------------------------------------------------------------------
def _same(rows: Iterable[Term], term: Term) -> Term | None:
    """The row with ``term``'s header and value, ignoring case."""
    wanted = (term.header.casefold(), term.value.casefold())

    return next(
        (
            row
            for row in rows
            if (row.header.casefold(), row.value.casefold()) == wanted
        ),
        None,
    )


# ----------------------------------------------------------------------------
def _same_text(values: Iterable[str], value: str) -> str | None:
    wanted = value.casefold()

    return next((item for item in values if item.casefold() == wanted), None)


# ----------------------------------------------------------------------------
def _matching(saved: Criteria, header: str, headers: Message) -> Term | None:
    """The row of ``saved`` on ``header`` that matches the message.

    Only the decoded value is tested, since that is what the filter sees:
    ``mail.header_values`` adds the raw form, and a row matching that alone
    would never take the message as it is delivered.
    """
    name = header.upper()
    values = {name: [header_text(raw) for raw in headers.get_all(header, [])]}

    return next(
        (
            row
            for row in saved.terms
            if row.header.upper() == name
            and Criteria(terms=[row], compare=saved.compare).matches(values)
        ),
        None,
    )


# ----------------------------------------------------------------------------
def _with_added(saved: Criteria, added: Criteria) -> tuple[Criteria, bool]:
    """``saved`` with ``added``, and whether its match mode had to change.

    With one row, "every" and "any" mean the same, and other mail programs
    often save such a filter as "every". Kept, it would make a filter given
    a second row take almost nothing.
    """
    one_row = len(saved.terms) + len(saved.body) == 1
    match_changed = bool(added) and one_row and saved.match == "all"
    extended = replace(
        saved,
        terms=[*saved.terms, *added.terms],
        body=[*saved.body, *added.body],
        match="any" if match_changed else saved.match,
    )

    return extended, match_changed


# ############################################################################
# Carrying it out
# ############################################################################


# ----------------------------------------------------------------------------
def execute_extend(
    session: Session,
    config: Config,
    plan: ExtendPlan,
    on_event: EventSink | None = None,
) -> Path:
    """Upload a planned extension; return the backup's path."""
    require_changes(plan.changes, "filter extend")
    session.dialect.check_criteria(
        config, plan.added, session.transport.rules_capabilities()
    )

    return upload_script(
        session,
        config,
        plan.script,
        plan.before,
        plan.after,
        on_event,
        active=plan.active,
        activate=plan.activate,
    )
