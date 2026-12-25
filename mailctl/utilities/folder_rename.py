"""A folder renamed, and the rules that file into it repointed (#5).

Three writes, not one. RENAME moves the folder and every folder under it,
but leaves subscriptions where they were (RFC 3501 section 6.3.5), so the
new names are subscribed and the old ones dropped as a step of their own;
without it the renamed folder vanishes from webmail. And every rule filing
into an old name is repointed, as an edit of that one string, so the rest
of the script stays byte for byte as it was.

The order keeps the window in which a rule points at a missing folder as
short as it can be: the rewritten script is backed up and validated
(CHECKSCRIPT) first, then the folder is renamed and its subscriptions
fixed, and the script is stored straight after. A write that fails is
never retried; the error says what state the account is left in and how
to put it back. What landed is then read back, not assumed.
"""

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from .. import MailctlError
from ..config import Config
from ..engine import Session
from ..providers.base import RULES, DisplayDiff, FolderListing, same_folder
from .events import (
    EventSink,
    FolderRenamed,
    ScriptBackedUp,
    SubscriptionChanged,
)
from .folders import (
    FolderAlias,
    case_variant_hint,
    folder_alias,
    mail_folder_beside,
)
from .scripts import (
    activates,
    fetch_active,
    require_unchanged,
    upload_script,
)

# ############################################################################
# The plan
# ############################################################################


@dataclass(frozen=True)
class FolderMove:
    """One folder RENAME moves, and whether it was subscribed before."""

    old: str
    new: str
    subscribed: bool


@dataclass(frozen=True)
class RuleRetarget:
    """One filing action repointed from an old folder name to its new one."""

    rule: str
    old: str
    new: str


@dataclass(frozen=True)
class FolderRenamePlan:
    """A folder rename worked out, nothing changed yet.

    ``moves`` is the folder itself first, then every folder under it, which
    the server renames with it. ``messages`` is what the folder holds now,
    for the check afterwards. ``missing_parents`` are levels above the new
    name that do not exist; RENAME is expected to create them (RFC 3501
    section 6.3.5, a SHOULD).

    ``before`` and ``after`` are the active script as stored and as it
    will be; they are equal when no rule files into a folder that moves,
    and then the script is neither validated nor uploaded.

    ``by_subscription`` false means the host does not show folders by
    subscription, so no subscription is carried to the new names, none is
    dropped from the old, and none is checked afterwards.

    ``alias`` is set where the new name is one of the host's aliases. It is
    a finding, never a refusal.

    ``parent_only`` is set where the folder only holds others. It then has
    no messages, and the server refuses to count them. ``mail_folder`` is
    then as in :class:`~.folders.FolderPlan`.
    """

    requested_old: str
    requested_new: str
    delimiter: str
    moves: tuple[FolderMove, ...]
    messages: int
    missing_parents: tuple[str, ...]
    retargets: tuple[RuleRetarget, ...]
    script: str
    before: str
    after: str
    diff: DisplayDiff
    active: str | None
    activate: bool
    by_subscription: bool = True
    alias: FolderAlias | None = None
    parent_only: bool = False
    mail_folder: str = ""

    # ------------------------------------------------------------------------
    @property
    def old(self) -> str:
        return self.moves[0].old

    # ------------------------------------------------------------------------
    @property
    def new(self) -> str:
        return self.moves[0].new

    # ------------------------------------------------------------------------
    @property
    def subscribed(self) -> bool:
        """Whether the folder itself is subscribed now."""
        return self.moves[0].subscribed

    # ------------------------------------------------------------------------
    @property
    def children(self) -> tuple[FolderMove, ...]:
        """The folders under it, which move with it."""
        return self.moves[1:]

    # ------------------------------------------------------------------------
    @property
    def rules_change(self) -> bool:
        return self.after != self.before

    # ------------------------------------------------------------------------
    @property
    def renames(self) -> dict[str, str]:
        """Every old name and the name it becomes."""
        return {move.old: move.new for move in self.moves}


# ----------------------------------------------------------------------------
def _under(folder: str, parent: str, delimiter: str) -> bool:
    """Whether ``folder`` sits somewhere below ``parent``."""
    return bool(delimiter) and folder.startswith(parent + delimiter)


# ----------------------------------------------------------------------------
def _check_names(
    listing: FolderListing, old: str, new: str, requested: str
) -> None:
    """Refuse a rename the server would refuse, or that is a mistake."""
    delimiter = listing.delimiter

    if same_folder(old, "INBOX"):
        raise MailctlError(
            "INBOX cannot be renamed: the server moves its messages into "
            "the new folder and leaves an empty INBOX behind (RFC 3501 "
            "section 6.3.5), which is not a rename.",
            code="rename_inbox",
            fields={"operation": "filter apply"},
        )

    if not listing.exists(old):
        raise MailctlError(
            (
                f"no folder named {old!r} on the server, so there is "
                f"nothing to rename. "
                f"{case_variant_hint(listing.case_variants(old))}"
            ).rstrip(),
            code="no_such_folder",
            fields={"operation": "folder list"},
        )

    if same_folder(old, new):
        raise MailctlError(
            f"{requested!r} is already named {old!r}",
            code="rename_same_name",
            fields={"folder": old},
        )

    if _under(new, old, delimiter):
        raise MailctlError(
            f"cannot rename {old!r} to {new!r}: a folder cannot be moved "
            f"inside itself",
            code="rename_into_itself",
            fields={"folder": old, "new": new},
        )

    if listing.exists(new):
        raise MailctlError(
            f"not renaming {old!r}: {new!r} already exists. Rename or "
            f"remove it first; merging two folders is not a rename.",
            code="folder_exists",
            fields={"folder": new},
        )

    # A case-only rename ('Lists' to 'lists') has the old name as its one
    # variant, and is what was asked for.
    variants = [
        name
        for name in listing.case_variants(new)
        if not same_folder(name, old)
    ]

    if variants:
        raise MailctlError(
            f"not renaming {old!r} to {new!r}: {case_variant_hint(variants)}"
            f"The new name would put a second folder beside "
            f"{'it' if len(variants) == 1 else 'them'}.",
            code="folder_case_variant",
            fields={"folder": new, "variants": variants},
        )


# ----------------------------------------------------------------------------
def plan_folder_rename(
    session: Session, old_name: str, new_name: str
) -> FolderRenamePlan:
    """Work out renaming a folder and repointing its rules; change nothing.

    Both names are normalized like every other folder name, so one copied
    out of the folder listing works and a new one goes where the server
    puts new folders. Every folder under the old one moves with it, and
    every rule in the active script filing into any of them is repointed.
    """
    transport = session.transport
    dialect = session.dialect
    listing = transport.list_folders()
    delimiter = listing.delimiter
    old = dialect.normalize(old_name, listing, parent_ok=True)
    new = dialect.normalize(new_name, listing, parent_ok=True)

    _check_names(listing, old, new, new_name)

    parent_only = listing.parent_only(old)
    moves = [FolderMove(old, new, listing.is_subscribed(old))]
    moves += [
        FolderMove(
            folder, new + folder[len(old) :], listing.is_subscribed(folder)
        )
        for folder in sorted(listing.folders)
        if _under(folder, old, delimiter)
    ]

    taken = [move.new for move in moves[1:] if listing.exists(move.new)]

    if taken:
        raise MailctlError(
            f"not renaming {old!r}: folders it would move a subfolder onto "
            f"already exist ({', '.join(repr(name) for name in taken)})",
            code="rename_subfolder_clash",
            fields={"folder": old, "taken": taken},
        )

    parts = new.split(delimiter) if delimiter else [new]
    parents = [delimiter.join(parts[:depth]) for depth in range(1, len(parts))]

    name, before, active = fetch_active(session)
    renames = {move.old: move.new for move in moves}
    references = dialect.folder_references(before) if before.strip() else []
    retargets = tuple(
        RuleRetarget(
            reference.rule, reference.folder, renames[reference.folder]
        )
        for reference in references
        if reference.folder in renames
    )
    after = dialect.retarget_folders(before, renames) if retargets else before

    return FolderRenamePlan(
        requested_old=old_name,
        requested_new=new_name,
        delimiter=delimiter,
        moves=tuple(moves),
        messages=0 if parent_only else transport.message_count(old),
        missing_parents=tuple(
            parent for parent in parents if not listing.exists(parent)
        ),
        retargets=retargets,
        script=name,
        before=before,
        after=after,
        diff=dialect.raw_diff(before, after, name),
        active=active,
        activate=activates(name, active, False),
        by_subscription=session.capabilities.folder_visibility,
        alias=folder_alias(session, new, delimiter),
        parent_only=parent_only,
        mail_folder=mail_folder_beside(session, old_name, old, listing),
    )


# ############################################################################
# Carrying it out
# ############################################################################

# The error codes for failing to connect or to log in. The next call would
# send the same login again, and a server may lock an account out after a
# few refused ones (#704).
LOGIN_FAILURES = frozenset({"auth_failed", "connection_failed", "tls_failed"})


@dataclass(frozen=True)
class SubscriptionChange:
    """One subscription a rename carries over: ``folder`` subscribed, or
    dropped from the list. ``counterpart`` is its name on the other side
    of the rename."""

    folder: str
    subscribe: bool
    counterpart: str


@dataclass(frozen=True)
class PostCondition:
    """One fact about the account after a rename, read back from it.

    ``operation`` names the command that would set a failed check right,
    and ``arguments`` what it is given; a front-end offers it in its own
    terms. Empty where there is none.
    """

    label: str
    ok: bool
    detail: str = ""
    operation: str = ""
    arguments: tuple[str, ...] = ()


@dataclass(frozen=True)
class FolderRenameResult:
    """What a rename did, and what reading the account back found.

    ``subscribed`` and ``unsubscribed`` are the subscription changes made
    after RENAME; ``subscription_errors`` the ones that failed, which do
    not stop the rename: the folder has moved, and its rules still need
    to follow it. ``not_attempted`` are the changes left once the server
    could not be reached or refused the login; the account is then not
    read back either, and ``read_back`` is False. ``backup`` is None when
    no rule changed.
    """

    plan: FolderRenamePlan
    backup: Path | None
    subscribed: tuple[str, ...]
    unsubscribed: tuple[str, ...]
    subscription_errors: tuple[str, ...]
    checks: tuple[PostCondition, ...]
    not_attempted: tuple[SubscriptionChange, ...] = ()
    read_back: bool = True

    # ------------------------------------------------------------------------
    @property
    def ok(self) -> bool:
        """Whether every check afterwards held."""
        return all(check.ok for check in self.checks)


# ----------------------------------------------------------------------------
def _rules_left(plan: FolderRenamePlan) -> str:
    """How many filters the rename left behind, and what that means."""
    count = len({retarget.rule for retarget in plan.retargets})
    subject, matches = (
        ("1 filter still files", "it matches")
        if count == 1
        else (f"{count} filters still file", "they match")
    )

    return (
        f"{subject} into the old name, so mail {matches} cannot be filed "
        f"there."
    )


# ----------------------------------------------------------------------------
def _unmade_text(unmade: tuple[SubscriptionChange, ...]) -> str:
    """The sentence naming ``unmade``, or nothing where there are none."""
    if not unmade:
        return ""

    changes = ", ".join(
        f"{_verb(change)} {change.folder!r}" for change in unmade
    )

    return f" These subscription changes were not made: {changes}."


# ----------------------------------------------------------------------------
def _verb(change: SubscriptionChange) -> str:
    return "subscribe to" if change.subscribe else "unsubscribe from"


# ----------------------------------------------------------------------------
def _interrupted(
    session: Session,
    plan: FolderRenamePlan,
    error: MailctlError,
    renamed: bool,
    unanswered: bool,
    backup: Path | None,
    unmade: tuple[SubscriptionChange, ...],
    halted: bool,
) -> MailctlError:
    """The error for a rename stopped part-way: what failed, what state the
    account is in, and how to finish or undo it. Nothing is retried.

    ``unanswered`` is a RENAME sent and never answered, so nobody knows
    whether the folder moved; ``renamed`` is then False.
    ``unmade`` are the subscription changes that failed or were not tried,
    and ``halted`` whether a failed login stopped them. After one, the
    filter set is read back only over a connection still open; after one in
    ``error`` it is not read at all. Reading would send the login again.
    """
    saved = f" The filter set was backed up to {backup}." if backup else ""

    # Refused before anything was sent, and already saying so; wrapped, it
    # would lose the code a front-end renders its advice from.
    if error.code == "filterset_changed":
        return error

    if unanswered:
        return _unconfirmed(plan, error, backup, saved)

    if not renamed:
        return MailctlError(
            f"{error}\nNothing was renamed, and the filter set on the server "
            f"is as it was.{saved}",
            code="rename_not_started",
            fields={"cause": error.code, "backup": backup},
        )

    stored = None
    left = _unmade_text(unmade)
    not_made = [
        {"folder": change.folder, "subscribe": change.subscribe}
        for change in unmade
    ]

    if (
        plan.rules_change
        and error.code not in LOGIN_FAILURES
        and (not halted or RULES in session.opened)
    ):
        with suppress(MailctlError):
            stored = session.transport.read_rule_set(plan.script) == plan.after

    if stored:
        before = (
            f"{error}\n{plan.old!r} was renamed to {plan.new!r} and the "
            f"rewritten filter set was stored as {plan.script!r}, but it "
            f"could not be activated.{left}"
        )

        return MailctlError(
            f"{before}{saved}",
            code="rename_not_activated",
            fields={
                "before": before,
                "saved": saved,
                "operation": "filterset list",
                "subscriptions_not_made": not_made,
            },
        )

    state = (
        "is still the old one"
        if stored is False
        else "could not be read back to tell"
    )

    filters = (
        f", but the filter set {plan.script!r} {state}: {_rules_left(plan)}"
        if plan.rules_change
        else ". No filter files into the old name, so the filter set did not "
        "have to change."
    )

    before = (
        f"{error}\n{plan.old!r} was renamed to {plan.new!r}{filters}{saved}"
        f"{left}"
    )

    return MailctlError(
        f"{before} To undo the rename, rename {plan.new!r} back to "
        f"{plan.old!r}; then it can be tried again.",
        code="rename_interrupted",
        fields={
            "before": before,
            "operation": "folder rename",
            "arguments": (plan.new, plan.old),
            "subscriptions_not_made": not_made,
        },
    )


# ----------------------------------------------------------------------------
def _unconfirmed(
    plan: FolderRenamePlan,
    error: MailctlError,
    backup: Path | None,
    saved: str,
) -> MailctlError:
    """The error for a RENAME that got no answer: the folder may have
    moved, and which of the two names is there tells."""
    filters = (
        " If it was, its filters still file into the old name, so mail they "
        "match cannot be filed there."
        if plan.rules_change
        else ""
    )

    before = (
        f"{error}\nThe server gave no answer, so {plan.old!r} may have been "
        f"renamed to {plan.new!r}.{filters} The filter set on the server is "
        f"as it was.{saved}"
    )

    return MailctlError(
        f"{before} List the folders to see which name is there. If it is "
        f"{plan.new!r}, rename it back to {plan.old!r}. Either way, the "
        f"rename can then be tried again.",
        code="rename_unconfirmed",
        fields={
            "before": before,
            "cause": error.code,
            "backup": backup,
            "folder": plan.old,
            "new": plan.new,
            "operations": ("folder list", "folder rename"),
            "arguments": (plan.new, plan.old),
        },
    )


# ----------------------------------------------------------------------------
def _changes_to_carry(plan: FolderRenamePlan) -> list[SubscriptionChange]:
    """Every subscription change the plan calls for, for when the list
    RENAME left could not be read."""
    if not plan.by_subscription:
        return []

    return [
        change
        for move in plan.moves
        if move.subscribed
        for change in (
            SubscriptionChange(move.new, True, move.old),
            SubscriptionChange(move.old, False, move.new),
        )
    ]


# ----------------------------------------------------------------------------
def _subscription_changes(
    plan: FolderRenamePlan, listing: FolderListing
) -> list[SubscriptionChange]:
    """What RENAME left to do to the subscription list, a folder at a
    time, its new name before its old."""
    changes = []

    for move in plan.moves:
        if move.subscribed and not listing.is_subscribed(move.new):
            changes.append(SubscriptionChange(move.new, True, move.old))

        if listing.is_subscribed(move.old):
            changes.append(SubscriptionChange(move.old, False, move.new))

    return changes


# ----------------------------------------------------------------------------
def _not_carried(change: SubscriptionChange, error: MailctlError) -> str:
    return f"could not {_verb(change)} folder {change.folder!r} -- {error}"


# ----------------------------------------------------------------------------
def execute_folder_rename(
    session: Session,
    config: Config,
    plan: FolderRenamePlan,
    on_event: EventSink | None = None,
) -> FolderRenameResult:
    """Rename the folder, fix its subscriptions, and upload the script.

    Through ``scripts.upload_script``: the script is backed up and
    validated before anything else, the folder is renamed and its
    subscriptions carried over once the server has accepted the script,
    and the script is stored straight after. With no rule to repoint the
    script is left alone and only the folder half runs, once the script
    is read again and found as the plan saw it: a rule filing into the
    old name added since would otherwise be left pointing at nothing
    (#332).

    A failed subscription is recorded, not raised, and the next one is
    tried, on a fresh connection if that one was lost. Where the
    connection cannot be made again (``LOGIN_FAILURES``), the rest are
    recorded as not attempted. Any other failure raises, naming the state
    the account is left in; nothing is retried. Last, the account is read
    back (:func:`verify_folder_rename`), unless mailctl could not connect
    or log in again.
    """
    emit = on_event or (lambda event: None)
    transport = session.transport
    subscribed: list[str] = []
    unsubscribed: list[str] = []
    errors: list[str] = []
    failed: list[SubscriptionChange] = []
    not_attempted: list[SubscriptionChange] = []
    halted = False
    renamed = False
    unanswered = False
    backup: Path | None = None

    def record(event: object) -> None:
        nonlocal backup

        if isinstance(event, ScriptBackedUp):
            backup = event.path

        emit(event)

    def carry(change: SubscriptionChange) -> None:
        nonlocal halted

        try:
            if change.subscribe:
                transport.subscribe(change.folder)
                subscribed.append(change.folder)

            else:
                transport.unsubscribe(change.folder)
                unsubscribed.append(change.folder)

            emit(SubscriptionChanged(change.folder, change.subscribe))

        except MailctlError as exc:
            failed.append(change)
            halted = exc.code in LOGIN_FAILURES

            # A failed login does not say which folder it was for.
            errors.append(_not_carried(change, exc) if halted else str(exc))

    def moved() -> None:
        nonlocal renamed

        renamed = True
        not_attempted.extend(_changes_to_carry(plan))
        emit(FolderRenamed(plan.old, plan.new, len(plan.children)))

    def move_folders() -> None:
        nonlocal unanswered

        try:
            transport.rename_folder(plan.old, plan.new)

        except MailctlError as exc:
            # The code alone does not tell: connecting reads the folder
            # list too, and that failure comes before RENAME is sent.
            if exc.fields.get("accepted"):
                moved()

            unanswered = (
                exc.code == "folder_rename_failed" and transport.dropped(exc)
            )

            raise

        moved()

        if not plan.by_subscription:
            return

        listing = transport.list_folders()
        not_attempted.clear()

        for change in _subscription_changes(plan, listing):
            if halted:
                not_attempted.append(change)

            else:
                carry(change)

    try:
        if plan.rules_change:
            upload_script(
                session,
                config,
                plan.script,
                plan.before,
                plan.after,
                record,
                move_folders,
                active=plan.active,
                activate=plan.activate,
            )

        else:
            require_unchanged(session, plan.script, plan.before, plan.active)
            move_folders()

    except MailctlError as exc:
        unmade = (*failed, *not_attempted)

        raise _interrupted(
            session, plan, exc, renamed, unanswered, backup, unmade, halted
        ) from exc

    return FolderRenameResult(
        plan=plan,
        backup=backup,
        subscribed=tuple(subscribed),
        unsubscribed=tuple(unsubscribed),
        subscription_errors=tuple(errors),
        checks=_unread(failed, not_attempted)
        if halted
        else verify_folder_rename(session, plan),
        not_attempted=tuple(not_attempted),
        read_back=not halted,
    )


# ############################################################################
# Reading it back
# ############################################################################


# ----------------------------------------------------------------------------
def _unread(
    failed: list[SubscriptionChange], not_attempted: list[SubscriptionChange]
) -> tuple[PostCondition, ...]:
    """The checks for an account not read back, since mailctl could not log
    in again: one failed check for that, and one for each subscription
    change not known to have been made, with the command that makes it."""
    unmade = [(change, "the change failed") for change in failed]
    unmade += [
        (change, "the change was not attempted") for change in not_attempted
    ]

    return (
        PostCondition(
            "the folder list could be read",
            False,
            "mailctl could not connect or log in again, so nothing was "
            "checked",
        ),
        *(
            PostCondition(
                f"{change.folder!r} is subscribed, as "
                f"{change.counterpart!r} was"
                if change.subscribe
                else f"{change.folder!r} is off the subscription list",
                False,
                why,
                operation="folder subscribe"
                if change.subscribe
                else "folder unsubscribe",
                arguments=(change.folder,),
            )
            for change, why in unmade
        ),
    )


# ----------------------------------------------------------------------------
def _filters_now(session: Session, plan: FolderRenamePlan) -> str:
    """The filter set as the server holds it now; empty where the plan was
    made with none and there is still none (#723). One the plan did read
    is always asked for, so losing it is a failed read."""
    if not plan.before:
        active, others = session.transport.list_rule_sets()

        if plan.script != active and plan.script not in others:
            return ""

    return session.transport.read_rule_set(plan.script)


# ----------------------------------------------------------------------------
def verify_folder_rename(
    session: Session, plan: FolderRenamePlan
) -> tuple[PostCondition, ...]:
    """Read the account back and say whether the rename landed.

    Not merely that the new folder exists: that it is subscribed where the
    old one was (webmail draws the subscription list, not the folder
    list), holds at least the messages the old one did, if it could hold
    any, took the folders
    under it along, and that no rule in the script still files into an
    old name. Read-only; a read that fails is a failed check, not an
    error, so every other check is still reported. The subscription checks
    are made only where the host shows folders by subscription. Once a
    login fails (``LOGIN_FAILURES``), nothing more is read.
    """
    transport = session.transport
    checks: list[PostCondition] = []

    try:
        listing = transport.list_folders()

    except MailctlError as exc:
        return (
            PostCondition("the folder list could be read", False, str(exc)),
        )

    old, new = plan.old, plan.new

    # Asking for the rename again is the fix only while the old name is
    # there and the new one is not; mailctl removes no folder, and with
    # neither name listed no command brings the folder back.
    again = listing.exists(old) and not listing.exists(new)
    retry = {"operation": "folder rename", "arguments": (old, new)}

    label = f"{old!r} is gone"

    if not listing.exists(old):
        checks.append(PostCondition(label, True))

    elif again:
        checks.append(PostCondition(label, False, **retry))

    else:
        checks.append(
            PostCondition(label, False, "mailctl cannot remove a folder")
        )

    label = f"{new!r} exists"

    if listing.exists(new):
        checks.append(PostCondition(label, True))

    elif again:
        checks.append(PostCondition(label, False, **retry))

    else:
        checks.append(
            PostCondition(
                label,
                False,
                "neither name is listed, and mailctl cannot bring the "
                "folder back",
            )
        )

    carried = plan.by_subscription

    if carried and plan.subscribed:
        label = f"{new!r} is subscribed, as {old!r} was"

        # A rename asked for again carries the subscription with it.
        fix = (
            retry
            if again
            else {
                "operation": "folder subscribe",
                "arguments": (new,),
            }
        )

        checks.append(
            PostCondition(label, True)
            if listing.is_subscribed(new)
            else PostCondition(label, False, "webmail will not show it", **fix)
        )

    if carried:
        fix = (
            retry
            if again
            else {
                "operation": "folder unsubscribe",
                "arguments": (old,),
            }
        )

        checks.append(
            PostCondition(f"{old!r} is off the subscription list", True)
            if not listing.is_subscribed(old)
            else PostCondition(
                f"{old!r} is off the subscription list", False, **fix
            )
        )

    if plan.children:
        missing = [
            move.new for move in plan.children if not listing.exists(move.new)
        ]
        hidden = [
            move
            for move in plan.children
            if move.subscribed and not listing.is_subscribed(move.new)
        ]
        count = len(plan.children)
        label = (
            f"the {count} folder{'s' if count != 1 else ''} under it "
            f"moved with it"
        )
        lost = ", ".join(f"{name!r} is missing" for name in missing)

        if not missing:
            checks.append(PostCondition(label, True))

        elif again:
            checks.append(PostCondition(label, False, lost, **retry))

        else:
            checks.append(
                PostCondition(
                    label,
                    False,
                    f"{lost}; mailctl cannot bring a folder back",
                )
            )

        # One check per folder left hidden, since the command that fixes
        # it takes one folder. A folder that is missing is the check
        # above's; subscribing to it would fix nothing.
        label = "those subscribed before are subscribed now"

        if carried and not hidden:
            checks.append(PostCondition(label, True))

        elif carried and again:
            checks.append(
                PostCondition(
                    label,
                    False,
                    ", ".join(f"{move.new!r} is not" for move in hidden),
                    **retry,
                )
            )

        elif carried:
            checks.extend(
                PostCondition(
                    f"{move.new!r} is subscribed, as {move.old!r} was",
                    False,
                    "webmail will not show it",
                    operation="folder subscribe",
                    arguments=(move.new,),
                )
                for move in hidden
                if listing.exists(move.new)
            )

    if listing.exists(new) and not plan.parent_only:
        try:
            count = transport.message_count(new)

            checks.append(
                PostCondition(
                    f"{new!r} holds {count} message"
                    f"{'s' if count != 1 else ''}; {old!r} held "
                    f"{plan.messages}",
                    count >= plan.messages,
                    ""
                    if count >= plan.messages
                    else "messages are missing, and mailctl cannot bring "
                    "them back",
                )
            )

        except MailctlError as exc:
            checks.append(
                PostCondition(f"{new!r}'s message count", False, str(exc))
            )

            if exc.code in LOGIN_FAILURES:
                checks.append(
                    PostCondition(
                        f"the filters in {plan.script!r} could be read",
                        False,
                        "mailctl could not connect or log in again, so they "
                        "were not read",
                    )
                )

                return tuple(checks)

    renames = plan.renames

    try:
        source = _filters_now(session, plan)
        references = (
            session.dialect.folder_references(source) if source.strip() else []
        )
        left = sorted(
            {
                reference.rule
                for reference in references
                if reference.folder in renames
            }
        )

        label = (
            f"no filter in {plan.script!r} files into {old!r} or a folder "
            f"under it"
        )

        checks.append(
            PostCondition(label, True)
            if not left
            else PostCondition(
                label,
                False,
                ", ".join(f"{rule!r} still does" for rule in left),
                operation="folder rename",
                arguments=(new, old),
            )
        )

    except MailctlError as exc:
        checks.append(
            PostCondition(
                f"the filters in {plan.script!r} could be read",
                False,
                str(exc),
            )
        )

    return tuple(checks)
