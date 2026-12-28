"""Moving messages to another folder, or deleting them, by UID.

The write twins of reading a message, for messages picked by hand rather
than matched by a filter. :func:`plan_move`, :func:`plan_move_group`, and
:func:`plan_delete` are read-only: the folder is examined and each message's
listing read, so looking marks nothing read. Each plan holds the record the
existing-mail pass carries out, and :func:`execute_message`,
:func:`execute_move_group`, and :func:`execute_delete` carry it out by the
same transport write, so a message moved or deleted here goes the way a
filter's would.

A delete moves the messages to the folder holding deleted mail, unless
they are in it already or are to be deleted for good.

A UID names one message only together with its folder's UIDVALIDITY
(:mod:`~mailctl.utilities.uids`): a pinned one is checked when the plan is
made, and the folder's is checked again before the write.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from .. import MailctlError
from ..config import DELETE_FOR_GOOD, Config
from ..engine import Session
from ..providers.base import (
    FolderListing,
    MailActionPlan,
    MailActionResult,
    same_folder,
)
from .folders import case_variant_hint, parent_only_refusal
from .mail import (
    DEFAULT_MAX_MESSAGES,
    check_message_count,
    execute_mail,
    folder_roles,
)
from .messages import LIST_PAGE
from .uids import check_uid, check_uidvalidity, require_pinnable


@dataclass(frozen=True)
class GroupMovePlan:
    """What moving a group of messages by UID would do, not yet done, and
    the ceiling its execute holds it to."""

    mail: MailActionPlan
    max_messages: int


@dataclass(frozen=True)
class DeletePlan:
    """What deleting messages by UID would do, worked out but not yet done.

    ``mail`` moves them to the folder holding deleted mail, or discards
    them. ``in_trash`` is whether they are in that folder already, which
    is why a delete nobody asked to be for good is.
    """

    mail: MailActionPlan
    in_trash: bool
    max_messages: int


# ----------------------------------------------------------------------------
def plan_move(
    session: Session,
    folder: str,
    uid: int,
    destination: str,
    uidvalidity: int | None = None,
    max_messages: int = DEFAULT_MAX_MESSAGES,
) -> MailActionPlan:
    """Plan moving message ``uid`` from ``folder`` into ``destination``.

    Read-only. Both folders are normalized against the server's list. A
    destination that does not exist is refused, coded ``no_such_folder``;
    so is one that only holds other folders, coded ``folder_parent_only``,
    and the folder the message is already in, coded ``move_same_folder``.
    Nothing is created.
    """
    check_uid(uid)
    require_pinnable(session, uidvalidity)
    check_message_count(1, max_messages)
    folder, destination = _move_folders(
        session, folder, destination, "the message"
    )

    if same_folder(folder, destination):
        raise MailctlError(
            f"message {uid} is already in {folder!r}; nothing was moved",
            code="move_same_folder",
            fields={"folder": folder, "uid": uid},
        )

    return _plan(session, folder, [uid], uidvalidity, destination, False)


# ----------------------------------------------------------------------------
def plan_move_group(
    session: Session,
    folder: str,
    uids: Iterable[int],
    destination: str,
    uidvalidity: int | None = None,
    max_messages: int = DEFAULT_MAX_MESSAGES,
) -> GroupMovePlan:
    """Plan moving ``uids`` from ``folder`` into ``destination``, together.

    Read-only, and refused as :func:`plan_move` is. A UID given twice
    counts once. No UID at all, more than ``max_messages``, or one the
    folder does not hold refuses the whole plan.
    """
    wanted = _wanted(uids, "move")
    require_pinnable(session, uidvalidity)
    check_message_count(len(wanted), max_messages)
    folder, destination = _move_folders(
        session, folder, destination, "the messages"
    )

    if same_folder(folder, destination):
        raise MailctlError(
            f"the messages are already in {folder!r}; nothing was moved",
            code="move_same_folder",
            fields={"folder": folder, "uids": wanted},
        )

    plan = _plan(session, folder, wanted, uidvalidity, destination, False)

    return GroupMovePlan(plan, max_messages)


# ----------------------------------------------------------------------------
def _wanted(uids: Iterable[int], verb: str) -> list[int]:
    """``uids``, each checked and kept once, in the order given; none at
    all is refused."""
    wanted = list(dict.fromkeys(map(check_uid, uids)))

    if not wanted:
        raise MailctlError(
            f"name at least one message UID to {verb}", code="no_uids"
        )

    return wanted


# ----------------------------------------------------------------------------
def _move_folders(
    session: Session, folder: str, destination: str, what: str
) -> tuple[str, str]:
    """Both folders as the server names them, the destination refused
    where it does not exist or cannot hold mail; ``what`` is what was to
    move there."""
    listing = session.transport.list_folders()
    folder = session.dialect.normalize(folder, listing)
    destination = session.dialect.normalize(destination, listing)

    if not listing.exists(destination):
        raise MailctlError(
            (
                f"no folder named {destination!r} on the server, so there "
                f"is nowhere to move {what} to; nothing was moved. "
                f"{case_variant_hint(listing.case_variants(destination))}"
            ).rstrip(),
            code="no_such_folder",
            fields={"operation": "folder list"},
        )

    if listing.parent_only(destination):
        raise parent_only_refusal(destination, "nothing was moved")

    return folder, destination


# ----------------------------------------------------------------------------
def plan_delete(
    session: Session,
    config: Config,
    folder: str,
    uids: Iterable[int],
    uidvalidity: int | None = None,
    discard: bool | None = None,
    max_messages: int = DEFAULT_MAX_MESSAGES,
) -> DeletePlan:
    """Plan deleting ``uids`` from ``folder``: moved to the folder holding
    deleted mail, or for good.

    Read-only. ``discard`` is True for good, False to move them there, and
    None for what ``config.delete_mode`` says. Messages already in that
    folder are deleted for good where ``discard`` is None, and refused,
    coded ``move_same_folder``, where it is False. An account with no such
    folder is refused, coded ``no_trash_folder``; none is created.

    More UIDs than ``max_messages``, or one the folder does not hold,
    refuse the whole plan.
    """
    wanted = _wanted(uids, "delete")
    require_pinnable(session, uidvalidity)
    check_message_count(len(wanted), max_messages)

    listing = session.transport.list_folders()
    folder = session.dialect.normalize(folder, listing)
    trash = _trash_folders(session, config, listing)
    in_trash = any(same_folder(folder, name) for name in trash)

    if in_trash and discard is False:
        raise MailctlError(
            f"{folder!r} is the trash folder, so its messages cannot be "
            f"moved there; nothing was deleted",
            code="move_same_folder",
            fields={"folder": folder, "uids": wanted},
        )

    if discard is None:
        discard = in_trash or config.delete_mode == DELETE_FOR_GOOD

    if not discard and not trash:
        raise _no_trash_folder(session, config, listing)

    plan = _plan(
        session,
        folder,
        wanted,
        uidvalidity,
        "" if discard else trash[0],
        discard,
    )

    return DeletePlan(plan, in_trash, max_messages)


# ----------------------------------------------------------------------------
def _trash_folders(
    session: Session, config: Config, listing: FolderListing
) -> list[str]:
    """The folders on the server that hold deleted mail and can hold it."""
    roles = folder_roles(session, config, listing)

    return [
        name
        for name in listing.folders
        if roles.get(name) == "trash" and name not in listing.unselectable
    ]


# ----------------------------------------------------------------------------
def _no_trash_folder(
    session: Session, config: Config, listing: FolderListing
) -> MailctlError:
    """The refusal of a delete that has no folder to move mail to."""
    marked = [name for name, role in listing.roles.items() if role == "trash"]

    # A setting is not read for a role the server marks, so there is no
    # setting to point at here.
    if marked:
        return MailctlError(
            f"{marked[0]!r}, the folder the server marks as holding deleted "
            f"mail, cannot hold messages itself. Nothing was deleted.",
            code="no_trash_folder",
            fields={"folder": marked[0], "operation": "folder list"},
        )

    why = "the server marks no folder as the one holding deleted mail, and "

    if config.trash_folder:
        named = session.dialect.normalize(config.trash_folder, listing)
        hint = case_variant_hint(listing.case_variants(named))
        why += (
            f"trash_folder names {named!r}, which is not a folder on the "
            f"server that can hold mail. {hint}"
        )

    else:
        why += "trash_folder names none. "

    return MailctlError(
        f"{why}Nothing was deleted. Set trash_folder to the folder deleted "
        f"mail goes to.",
        code="no_trash_folder",
        fields={"setting": "trash_folder", "operation": "folder list"},
    )


# ----------------------------------------------------------------------------
def execute_message(
    session: Session, plan: MailActionPlan
) -> MailActionResult:
    """Carry out a plan from :func:`plan_move`.

    The folder's UIDVALIDITY is checked again first, so a message
    renumbered since the plan was made is refused before anything is
    written.
    """
    return execute_mail(session, plan, max_messages=1)


# ----------------------------------------------------------------------------
def execute_move_group(
    session: Session, plan: GroupMovePlan
) -> MailActionResult:
    """Carry out a plan from :func:`plan_move_group`, its ceiling and the
    folder's UIDVALIDITY checked again before anything is written.

    A move that fails once started is raised under the failure's own code,
    its ``fields`` naming the UIDs ``done``, the ones ``failed`` with it,
    and the ones ``left``. A failure without them moved nothing.
    """
    try:
        return execute_mail(session, plan.mail, plan.max_messages)

    except MailctlError as exc:
        if "done" not in exc.fields:
            raise

        raise _stopped(exc, plan.mail) from exc


# ----------------------------------------------------------------------------
def _stopped(exc: MailctlError, plan: MailActionPlan) -> MailctlError:
    """``exc`` reworded for messages named by UID: the transport advises
    running the same command again, which here is refused, since the UIDs
    moved or deleted are gone from the folder."""
    done, failed, left = (
        len(exc.fields[name])  # type: ignore[arg-type]
        for name in ("done", "failed", "left")
    )

    cause = str(exc.__cause__ or exc).rstrip(".")

    if plan.discard:
        did = f"deleted from {plan.source!r}"
        unsure = (
            f" The {failed} being deleted when it failed may be gone, or "
            f"still there and marked deleted."
        )

    else:
        did = f"moved to {plan.destination!r}"
        unsure = (
            f" The {failed} being moved when it failed may be in either "
            f"folder, or in both."
        )

    # None were, where the next batch was refused, or its folder could not
    # be opened.
    if not failed:
        unsure = ""

    rest = f" The remaining {left} were not touched." if left else ""

    # The transport's own words end in that advice; its cause's do not.
    return MailctlError(
        f"{cause} -- stopped part-way: {done} of {plan.count} "
        f"message(s) were {did}.{unsure}{rest} List {plan.source!r} again "
        f"before trying the rest.",
        code=exc.code,
        fields=exc.fields,
    )


# ----------------------------------------------------------------------------
def execute_delete(session: Session, plan: DeletePlan) -> MailActionResult:
    """Carry out a plan from :func:`plan_delete`, its ceiling and the
    folder's UIDVALIDITY checked again before anything is written. A
    failure once started is raised as :func:`execute_move_group` raises
    one."""
    try:
        return execute_mail(session, plan.mail, plan.max_messages)

    except MailctlError as exc:
        if "done" not in exc.fields:
            raise

        raise _stopped(exc, plan.mail) from exc


# ----------------------------------------------------------------------------
def _plan(
    session: Session,
    folder: str,
    uids: list[int],
    uidvalidity: int | None,
    destination: str,
    discard: bool,
) -> MailActionPlan:
    """The plan for ``uids``: the folder's UIDVALIDITY checked against
    ``uidvalidity`` before a UID is read, then their listings read, a page
    per FETCH."""
    validity = check_uidvalidity(session, folder, uidvalidity)
    found = [
        item.summary
        for start in range(0, len(uids), LIST_PAGE)
        for item in session.transport.fetch_summaries(
            uids[start : start + LIST_PAGE], folder
        )
    ]
    held = {summary.uid for summary in found}
    missing = [uid for uid in uids if uid not in held]

    if missing:
        noun = "uid" if len(missing) == 1 else "uids"

        raise MailctlError(
            f"no message with {noun} {', '.join(map(str, missing))} in "
            f"{folder!r}; nothing was changed",
            code="no_such_message",
            fields={"folder": folder, "uids": missing},
        )

    return MailActionPlan(
        folder,
        destination,
        [],
        discard,
        found,
        uidvalidity=validity,
    )
