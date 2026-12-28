"""Mail already delivered: the existing-mail pass, and rules from a message.

Sieve only ever sees new mail, so this is the half that applies a rule to
what is already in the mailbox. The ``--max-messages`` ceiling is checked
again when a plan is executed, not only when it is made.

Selection is done here, on the transport's candidates: the host's search
narrows the mailbox, and :func:`recheck` keeps only the messages the rule
really matches (ADR 0007).
"""

import email.utils
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from email.header import Header
from email.message import Message

from .. import MailctlError
from ..config import Config
from ..criteria import (
    Criteria,
    Term,
    escape_sieve_pattern,
    merge_criteria,
)
from ..engine import Session
from ..providers.base import (
    ActionSpec,
    FetchedMessage,
    FolderListing,
    MailActionPlan,
    MailActionResult,
    MessageSummary,
    decode_header_value,
    same_folder,
)
from .events import EventSink
from .folders import (
    FOLDER_MISSING,
    FolderPlan,
    folder_alias,
    parent_only_refusal,
    realize_folder,
)
from .uids import (
    check_uid,
    check_uidvalidity,
    current_uidvalidity,
    read_pinned,
    recheck_uidvalidity,
    require_pinnable,
)

DEFAULT_MAX_MESSAGES = 500

# The roles of the folders a pass over every folder leaves out (RFC 6154):
# mail there was put there on purpose, and a draft moved is lost from
# Drafts. Each has a setting naming it, for a server that marks none.
LEFT_OUT_ROLES = ("trash", "junk", "drafts")

# The role of the folder a copy of each sent message goes to.
SENT_ROLE = "sent"

# Why a folder is left out of a pass over several: it is where the mail
# goes, or one of LEFT_OUT_ROLES.
DESTINATION = "destination"

# The headers a criterion made from a message takes an address from.
ADDRESS_HEADERS = ("from", "to", "cc", "sender", "reply-to")

# A line break inside a header value, and the space or tab after it.
_FOLD = re.compile(r"\r?\n[ \t]")


# ############################################################################
# The existing-mail pass
# ############################################################################


# ----------------------------------------------------------------------------
def require_mail_action(folder: FolderPlan, spec: ActionSpec) -> None:
    """Refuse an existing-mail pass that would do nothing to a message."""
    if not folder.folder and not spec.discard and not spec.flags:
        raise MailctlError("nothing to do", code="no_mail_action")


# ----------------------------------------------------------------------------
def require_target_folder(folder: FolderPlan) -> None:
    """Refuse an existing-mail pass into a folder that does not exist, or
    only holds other folders, and was not planned to be created."""
    if folder.status != FOLDER_MISSING:
        return

    if folder.parent_only:
        raise parent_only_refusal(folder.folder, "nothing was changed")

    raise MailctlError(
        f"target folder {folder.folder!r} does not exist",
        code="folder_missing",
        fields={"folder": folder.folder},
    )


# ----------------------------------------------------------------------------
def mail_pass_is_noop(spec: ActionSpec, source: str, destination: str) -> bool:
    """Whether the existing-mail pass would change nothing at all.

    A rule that only keeps mail, or files it into the folder it is already
    in, has nothing to do to delivered mail -- searching for it and asking
    about it would be a prompt that changes nothing. Nor has one that
    discards and keeps: an explicit ``keep`` outlives ``discard`` (RFC 5228
    section 4.4), and mailctl writes no ``fileinto`` beside a ``discard``.
    """
    if spec.flags:
        return False

    if spec.discard:
        return spec.keep

    return not destination or same_folder(destination, source)


# ----------------------------------------------------------------------------
def source_folder(session: Session, name: str) -> str:
    """Normalize the folder the existing-mail pass reads from.

    The same normalization the target gets, so ``--folder Lists/X`` and
    ``--move-to Lists/X`` are recognised as one folder, and the search
    selects the server's real name for it.
    """
    return session.dialect.normalize(name, session.transport.list_folders())


# ----------------------------------------------------------------------------
def plan_mail(
    session: Session,
    criteria: Criteria,
    spec: ActionSpec,
    source: str,
    destination: str,
) -> MailActionPlan:
    """Select the matches in ``source`` read-only and plan what is done.

    Read-only by construction -- the host is only searched and read -- so
    a caller can always build a plan first and decide afterwards. That is
    what a dry run is: a plan that is never executed.
    """
    criteria.require_terms()

    transport = session.transport
    uids = transport.search(source, criteria)
    matched = (
        matching(criteria, transport.fetch_headers(uids, source))
        if uids
        else []
    )

    # Read while the search's selection of the source is current, so it
    # costs no round trip; execute_mail checks it again.
    validity = current_uidvalidity(session, source)

    # What a rule saved from this spec does: mailctl writes no fileinto
    # beside a discard, and an explicit keep outlives the discard (RFC 5228
    # section 4.4), so only a discard without keep deletes. saved_filter
    # settles a rule written elsewhere that has both.
    plan = MailActionPlan(
        source,
        "" if spec.discard else destination,
        list(spec.flags),
        spec.discard and not spec.keep,
        [candidate.summary for candidate in matched],
        keep=spec.keep,
        uidvalidity=validity,
    )

    if not plan.copies or not matched:
        return plan

    held, unidentified = already_held(session, criteria, matched, destination)

    return replace(plan, held=held, unidentified=unidentified)


# ----------------------------------------------------------------------------
def already_held(
    session: Session,
    criteria: Criteria,
    matched: list[FetchedMessage],
    destination: str,
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Which matches ``destination`` already holds, read-only.

    Returns the UIDs of the matches whose Message-ID the destination has,
    and of those with no Message-ID, which cannot be looked for. A copy
    has the same headers and body as its original, so one search of the
    destination with the rule's own header and body tests finds every
    copy; the date and state filters are left out, since a copy is read
    or flagged on its own. A rule of date and state filters alone has no
    such test, so every message with a Message-ID is fetched instead.
    """
    transport = session.transport

    if not transport.list_folders().holds_mail(destination):
        return (), ()

    ids = {
        candidate.summary.uid: message_id(candidate.headers)
        for candidate in matched
    }
    unidentified = tuple(uid for uid, value in ids.items() if value is None)

    if len(unidentified) == len(ids):
        return (), unidentified

    if criteria.terms or criteria.body:
        copies = replace(
            criteria,
            since=None,
            before=None,
            older_than=None,
            unread=False,
            flagged=False,
        )

    else:
        # RFC 3501 section 6.4.4: an empty HEADER string matches every
        # message that has the field.
        copies = Criteria(terms=[Term("Message-ID", "")])

    uids = transport.search(destination, copies)
    present = {
        message_id(candidate.headers)
        for candidate in (
            transport.fetch_headers(uids, destination) if uids else []
        )
    }
    held = tuple(
        uid for uid, value in ids.items() if value and value in present
    )

    return held, unidentified


# ----------------------------------------------------------------------------
def message_id(headers: Message) -> str | None:
    """A message's Message-ID, or None when it has none.

    Folding whitespace is dropped: a msg-id holds none (RFC 5322 section
    3.6.4), and a server may fold a long one differently in each copy.
    """
    value = headers.get("Message-ID")

    if value is None:
        return None

    return "".join(str(value).split()) or None


# ----------------------------------------------------------------------------
def recheck(
    criteria: Criteria, candidates: Iterable[FetchedMessage]
) -> list[MessageSummary]:
    """Keep the candidates whose headers really match ``criteria``.

    The host's search narrows the mailbox; the fetched headers then decide.
    That second pass is not belt-and-braces -- IMAP can only substring
    match, so it is the only thing that makes ``--compare is`` and
    ``--compare matches`` mean the same here as they will in Sieve.
    """
    return [candidate.summary for candidate in matching(criteria, candidates)]


# ----------------------------------------------------------------------------
def matching(
    criteria: Criteria, candidates: Iterable[FetchedMessage]
) -> list[FetchedMessage]:
    """The candidates :func:`recheck` keeps, with their headers."""
    return [
        candidate
        for candidate in candidates
        if criteria.matches(header_values(candidate.headers))
    ]


# ----------------------------------------------------------------------------
def header_values(message: Message) -> dict[str, list[str]]:
    """Map upper-cased header names to every occurrence of that header.

    Each occurrence contributes both its decoded and its raw form. Sieve
    compares against the MIME-decoded value, so that is the one that
    matters; keeping the raw form as well means a search for the literal
    encoded text still finds its message, and costs only a wider candidate
    set.
    """
    collected: dict[str, list[str]] = {}

    for name, raw in message.items():
        key = name.upper()
        decoded = header_text(raw)

        values = collected.setdefault(key, [])
        values.append(decoded)

        # A header holding 8-bit bytes is a Header, not text, and has no
        # raw form to compare.
        if isinstance(raw, str) and decoded != unfold(raw):
            values.append(unfold(raw))

    return collected


# ----------------------------------------------------------------------------
def check_message_cap(
    plan: "MailActionPlan | MailPassPlan", max_messages: int
) -> None:
    """Refuse a plan larger than the cap, whole; a pass over several
    folders is held to it over its total.

    Processing the first N and reporting success would read as "it handled
    everything", so a partial batch is never processed.
    """
    check_message_count(plan.count, max_messages)


# ----------------------------------------------------------------------------
def check_message_count(count: int, max_messages: int) -> None:
    """:func:`check_message_cap` for ``count`` messages, before there is a
    plan to hold them."""
    if count <= max_messages:
        return

    why = (
        f"NO existing message was touched -- a partial batch is never "
        f"processed, because handling the first {max_messages} and "
        f"reporting success would read as having handled them all."
    )
    raise MailctlError(
        f"{count} message(s) selected but the ceiling is {max_messages}. "
        f"{why} A ceiling of {count} (or higher) processes them all; "
        f"confirming does not lift it, since the ceiling is set "
        f"deliberately.",
        code="max_messages",
        fields={
            "count": count,
            "limit": max_messages,
            "why": why,
        },
    )


# ----------------------------------------------------------------------------
def execute_mail(
    session: Session,
    plan: MailActionPlan,
    max_messages: int = DEFAULT_MAX_MESSAGES,
    folder: FolderPlan | None = None,
    on_event: EventSink | None = None,
) -> MailActionResult:
    """Carry out an approved plan, re-checking the cap and the source's
    UIDVALIDITY first: UIDs renumbered since the plan was made are refused
    before anything is created or written. Each write is held to the
    UIDVALIDITY as well.

    ``folder`` is the destination's plan; one due for IMAP creation is
    created here, after the decision, rather than while planning.

    A plan that keeps its messages is flagged where they are and then
    copied, so the copy carries the flags too -- as a rule's ``addflag``
    reaches both what it files and what it keeps. Only the matches the
    destination did not already hold are copied.
    """
    check_message_cap(plan, max_messages)

    if plan.messages:
        recheck_uidvalidity(session, plan.source, plan.uidvalidity)

    if folder is not None:
        realize_folder(session, folder, on_event)

    if not plan.copies:
        return session.transport.apply_mail(plan)

    transport = session.transport
    flagged = 0

    if plan.flags and plan.uids:
        transport.add_flags(
            plan.source, plan.uids, plan.flags, plan.uidvalidity
        )
        flagged = plan.count

    uids = plan.copy_uids
    copied = (
        transport.copy_messages(
            plan.source, uids, plan.destination, plan.uidvalidity
        )
        if uids
        else 0
    )

    return MailActionResult(flagged=flagged, copied=copied)


# ############################################################################
# The existing-mail pass over several folders
# ############################################################################


@dataclass(frozen=True)
class LeftOut:
    """A folder a pass over several leaves alone, and why: ``destination``
    or one of ``LEFT_OUT_ROLES``."""

    folder: str
    reason: str


@dataclass(frozen=True)
class MailPassPlan:
    """The existing-mail pass over several folders: one plan per folder,
    in the order they are carried out, and the folders left out. The
    ``--max-messages`` ceiling holds over the total."""

    plans: tuple[MailActionPlan, ...]
    left_out: tuple[LeftOut, ...] = ()

    # ------------------------------------------------------------------------
    @property
    def count(self) -> int:
        return sum(plan.count for plan in self.plans)

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return any(plan.changes for plan in self.plans)

    # ------------------------------------------------------------------------
    @property
    def is_empty(self) -> bool:
        return all(plan.is_empty for plan in self.plans)


@dataclass(frozen=True)
class MailPassResult:
    """What a pass over several folders did, one result per folder."""

    results: tuple[tuple[str, MailActionResult], ...]

    # ------------------------------------------------------------------------
    def total(self, name: str) -> int:
        """One count (``moved``, ``flagged``, ...) over every folder."""
        return sum(getattr(result, name) for _, result in self.results)


# ----------------------------------------------------------------------------
def mail_pass_does_nothing(spec: ActionSpec, destination: str) -> bool:
    """Whether the pass changes nothing in any folder at all, as
    :func:`mail_pass_is_noop` has it for a folder that is not the
    destination."""
    if spec.flags:
        return False

    if spec.discard:
        return spec.keep

    return not destination


# ----------------------------------------------------------------------------
def source_folders(session: Session, names: Iterable[str]) -> list[str]:
    """Normalize the folders a pass reads from, each once, in order."""
    folders: list[str] = []

    for name in names:
        folder = source_folder(session, name)

        if not any(same_folder(folder, seen) for seen in folders):
            folders.append(folder)

    return folders


# ----------------------------------------------------------------------------
def folder_roles(
    session: Session, config: Config, listing: FolderListing
) -> dict[str, str]:
    """Each folder's role, as the server marks them; where it marks no
    folder with one of ``LEFT_OUT_ROLES``, the setting for that role names
    it, whether or not that folder exists.

    A folder still without a role that is named as one of the provider's
    aliases has the role the alias stands for, whichever other folder has
    it too.

    ``sent_folder`` names a folder the same way, except that it takes no
    role from a folder that has one: the trash named as the sent folder is
    still left out of a pass over every folder.
    """
    roles = dict(listing.roles)

    for role in LEFT_OUT_ROLES:
        named = getattr(config, f"{role}_folder")

        if named and role not in roles.values():
            roles[session.dialect.normalize(named, listing)] = role

    for folder in listing.folders:
        alias = folder_alias(session, folder, listing.delimiter)

        if alias:
            roles.setdefault(folder, alias.role)

    if config.sent_folder and SENT_ROLE not in listing.roles.values():
        roles.setdefault(
            session.dialect.normalize(config.sent_folder, listing), SENT_ROLE
        )

    return roles


# ----------------------------------------------------------------------------
def every_folder(
    session: Session, config: Config, destination: str
) -> tuple[list[str], list[LeftOut]]:
    """Every folder that can hold mail, and the ones a pass leaves out.

    Left out are the destination and the folders whose role is one of
    ``LEFT_OUT_ROLES`` (:func:`folder_roles`).
    """
    listing = session.transport.list_folders()
    roles = folder_roles(session, config, listing)

    sources: list[str] = []
    left_out: list[LeftOut] = []

    for name in listing.folders:
        role = roles.get(name)

        if name in listing.unselectable:
            continue

        if destination and same_folder(name, destination):
            left_out.append(LeftOut(name, DESTINATION))

        elif role in LEFT_OUT_ROLES:
            left_out.append(LeftOut(name, role))

        else:
            sources.append(name)

    return sources, left_out


# ----------------------------------------------------------------------------
def plan_mail_folders(
    session: Session,
    criteria: Criteria,
    spec: ActionSpec,
    sources: Iterable[str],
    destination: str,
    left_out: Iterable[LeftOut] = (),
) -> MailPassPlan:
    """Plan the pass in each of ``sources``, read-only, as
    :func:`plan_mail` plans one; a source that is the destination is left
    out, since its mail is already there."""
    plans = []
    left = list(left_out)

    for source in sources:
        if mail_pass_is_noop(spec, source, destination):
            left.append(LeftOut(source, DESTINATION))

            continue

        plans.append(plan_mail(session, criteria, spec, source, destination))

    return MailPassPlan(tuple(plans), tuple(left))


# ----------------------------------------------------------------------------
def execute_mail_folders(
    session: Session,
    plan: MailPassPlan,
    max_messages: int = DEFAULT_MAX_MESSAGES,
    folder: FolderPlan | None = None,
    on_event: EventSink | None = None,
) -> MailPassResult:
    """Carry out a pass over several folders, one folder at a time.

    The ceiling is checked over the total, and every folder's UIDVALIDITY
    before anything is created or written; then each folder is carried out
    as :func:`execute_mail` carries out one, checking its UIDVALIDITY
    again. A failure stops the pass, and is raised with the folders done,
    the one that failed, and the ones left, coded ``apply_stopped``.
    """
    check_message_cap(plan, max_messages)

    for each in plan.plans:
        if each.messages:
            recheck_uidvalidity(session, each.source, each.uidvalidity)

    if folder is not None:
        realize_folder(session, folder, on_event)

    results: list[tuple[str, MailActionResult]] = []

    for index, each in enumerate(plan.plans):
        if not each.changes:
            results.append((each.source, MailActionResult()))

            continue

        try:
            result = execute_mail(session, each, max_messages)

        except MailctlError as exc:
            raise stopped(exc, plan, index, results) from exc

        results.append((each.source, result))

    return MailPassResult(tuple(results))


# ----------------------------------------------------------------------------
def stopped(
    cause: MailctlError,
    plan: MailPassPlan,
    index: int,
    results: list[tuple[str, MailActionResult]],
) -> MailctlError:
    """The error a pass over several folders stops with, when the folder
    at ``index`` failed with ``cause``."""
    done = [source for source, _ in results]
    failed = plan.plans[index].source
    left = [each.source for each in plan.plans[index + 1 :]]
    why = str(cause).rstrip(".")

    return MailctlError(
        f"stopped at {failed!r}: {why}. Done: "
        f"{', '.join(map(repr, done)) or 'none'}; not started: "
        f"{', '.join(map(repr, left)) or 'none'}.",
        code="apply_stopped",
        fields={
            "failed": failed,
            "done": done,
            "left": left,
            "cause": cause.code,
        },
    )


# ############################################################################
# A saved filter, applied by its name
# ############################################################################


# ----------------------------------------------------------------------------
def saved_filter(session: Session, name: str) -> tuple[Criteria, ActionSpec]:
    """The criteria and actions of the filter called ``name`` in the active
    filter set, as they stand on the server now, read-only.

    So a scheduled run applies the filter as it is today, not a copy of
    its criteria taken when the schedule was written. Refused, coded
    ``filter_not_modelled``, where the filter is switched off or does
    something the existing-mail pass cannot.

    A filter that files and discards comes back as one that files, which
    is what the server makes of it (RFC 5228 section 4.4).
    """
    script = session.transport.active_rule_set()

    if not script:
        raise MailctlError(
            "no active filter set on the server, so there is no filter to "
            "apply.",
            code="no_active_script",
            fields={"operation": "filterset list"},
        )

    criteria, spec = session.dialect.read_filter(
        session.transport.read_rule_set(script), name
    )

    # With keep as well, the discard stays and the pass leaves the mail
    # alone: a ``fileinto :copy`` reads as keep too, so which of a copy and
    # a move the filter means is not known here.
    if spec.fileinto and spec.discard and not spec.keep:
        spec = replace(spec, discard=False)

    return criteria, spec


# ############################################################################
# Deriving a rule from a message
# ############################################################################


@dataclass(frozen=True)
class PickedMessage:
    """The message a rule is derived from."""

    uid: int
    folder: str
    headers: Message


@dataclass(frozen=True)
class DerivedCriteria:
    """Criteria built from a message, and the headers it lacked."""

    criteria: Criteria
    skipped: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LikeMessage:
    """Criteria for mail like one message, and that message.

    ``criteria`` is what was derived from the message merged with the
    criteria given outright; ``skipped`` names the headers asked for that
    the message did not have.
    """

    message: PickedMessage
    criteria: Criteria
    skipped: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------
def derive_criteria(
    message,
    derive: str = "auto",
    match: str = "any",
    compare: str = "contains",
) -> DerivedCriteria:
    """Build criteria from a message's headers.

    The default order is deliberate: a List-Id identifies a mailing list far
    more reliably than a sender address does, so it wins when present.

    The result is not validated, so the caller can report the skipped
    headers before ``criteria.require_terms()`` refuses an empty set.
    """
    criteria = Criteria(match=match, compare=compare)
    skipped = []

    wanted = [
        item.strip().lower()
        for item in (derive or "auto").split(",")
        if item.strip()
    ]

    if wanted == ["auto"]:
        wanted = ["list-id"] if message.get("List-Id") else ["from"]

    for header in wanted:
        raw = message.get(header)

        if not raw:
            skipped.append(header)
            continue

        criteria.add(header, derived_value(header, raw, compare))

    return DerivedCriteria(criteria, skipped)


# ----------------------------------------------------------------------------
def criteria_like(
    session: Session,
    folder: str,
    uid: int,
    explicit: Criteria | None = None,
    derive: str = "auto",
    uidvalidity: int | None = None,
) -> LikeMessage:
    """Criteria matching mail like message ``uid`` in ``folder``, read-only.

    The criteria are derived from the message's headers as ``derive``
    says, then merged with ``explicit`` by ``merge_criteria``: a header
    given outright replaces what was derived for it, and ``match`` and
    ``compare`` are the explicit ones. The folder is normalized against
    the server's list; the message is not marked read. The result is not
    validated, so the caller can report ``skipped`` before
    ``require_terms`` refuses an empty set.

    ``uidvalidity`` is what ``uid`` was valid under when it was listed;
    where the folder's is now another, the message is refused, since the
    UID may name a different one and a rule would be built from it.
    """
    check_uid(uid)

    require_pinnable(session, uidvalidity)

    explicit = explicit if explicit is not None else Criteria()

    transport = session.transport
    folder = session.dialect.normalize(folder, transport.list_folders())

    headers = read_pinned(
        session,
        folder,
        uid,
        uidvalidity,
        lambda: transport.message_headers(folder, uid),
    )
    check_uidvalidity(session, folder, uidvalidity)

    derived = derive_criteria(
        headers, derive, explicit.match, explicit.compare
    )

    return LikeMessage(
        PickedMessage(uid, folder, headers),
        merge_criteria(derived.criteria, explicit),
        derived.skipped,
    )


# ----------------------------------------------------------------------------
def unfold(value: str) -> str:
    """A folded header value on one line, each line break and the one space
    or tab after it read as a space, as Pigeonhole reads it in a rule."""
    return _FOLD.sub(" ", value)


# ----------------------------------------------------------------------------
def header_text(raw: str | Header) -> str:
    """A header's value as a rule tests it: decoded, and on one line."""
    return unfold(decode_header_value(raw))


# ----------------------------------------------------------------------------
def derived_value(header: str, raw: str | Header, compare: str) -> str:
    """What a criterion on ``header`` compares with, so that ``compare``
    matches the message it came from.

    ``is`` and ``matches`` test the whole header, display name and angle
    brackets included, and a saved filter cannot make them test only part
    of it (#680 - like with is). So ``is`` takes the whole value, and
    ``matches`` the part :func:`extract_value` keeps, between wildcards
    where the header holds more than that part.
    """
    if compare == "is":
        return header_text(raw).strip()

    part = extract_value(header, raw)

    if compare != "matches":
        return part

    pattern = escape_sieve_pattern(part)

    if header in (*ADDRESS_HEADERS, "list-id"):
        return f"*{pattern}*"

    return pattern


# ----------------------------------------------------------------------------
def extract_value(header: str, raw: str | Header) -> str:
    """Reduce a header to the part worth matching on.

    An address header keeps only the address, and a List-Id keeps only the
    bracketed identifier -- the display name around either is cosmetic and
    changes between messages.
    """
    value = header_text(raw).strip()

    if header in ADDRESS_HEADERS:
        address = email.utils.parseaddr(value)[1]

        return address or value

    if header == "list-id":
        match = re.search(r"<([^>]+)>", value)

        return match.group(1) if match else value

    return value
