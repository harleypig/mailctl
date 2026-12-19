"""Moving one message to another folder, or deleting it, by its UID.

The write twins of reading one message, for a message picked by hand
rather than matched by a filter. :func:`plan_move` and :func:`plan_delete`
are read-only: the folder is examined and the message's listing read, so
looking marks nothing read. Each returns the same plan record the
existing-mail pass carries out, and :func:`execute_message` carries it out
by the same transport write, so a message moved or deleted here goes the
way a filter's would.

A UID names one message only together with its folder's UIDVALIDITY
(:mod:`~mailctl.utilities.uids`): a pinned one is checked when the plan is
made, and the folder's is checked again before the write.
"""

from .. import MailctlError
from ..engine import Session
from ..providers.base import MailActionPlan, MailActionResult, same_folder
from .folders import case_variant_hint
from .mail import execute_mail
from .uids import check_uid, check_uidvalidity, require_pinnable


# ----------------------------------------------------------------------------
def plan_move(
    session: Session,
    folder: str,
    uid: int,
    destination: str,
    uidvalidity: int | None = None,
) -> MailActionPlan:
    """Plan moving message ``uid`` from ``folder`` into ``destination``.

    Read-only. Both folders are normalized against the server's list. A
    destination that does not exist is refused, coded ``no_such_folder``,
    and so is the folder the message is already in, coded
    ``move_same_folder``; nothing is created.
    """
    check_uid(uid)
    require_pinnable(session, uidvalidity)

    listing = session.transport.list_folders()
    folder = session.dialect.normalize(folder, listing)
    destination = session.dialect.normalize(destination, listing)

    if not listing.exists(destination):
        raise MailctlError(
            (
                f"no folder named {destination!r} on the server, so there "
                f"is nowhere to move the message to; nothing was moved. "
                f"{case_variant_hint(listing.case_variants(destination))}"
            ).rstrip(),
            code="no_such_folder",
            fields={"operation": "folder list"},
        )

    if same_folder(folder, destination):
        raise MailctlError(
            f"message {uid} is already in {folder!r}; nothing was moved",
            code="move_same_folder",
            fields={"folder": folder, "uid": uid},
        )

    return _plan(session, folder, uid, uidvalidity, destination, False)


# ----------------------------------------------------------------------------
def plan_delete(
    session: Session,
    folder: str,
    uid: int,
    uidvalidity: int | None = None,
) -> MailActionPlan:
    """Plan deleting message ``uid`` from ``folder``, permanently.

    Read-only. The deletion is the one a filter's ``discard`` makes on
    delivered mail: the message is expunged, not moved to a trash folder.
    """
    check_uid(uid)
    require_pinnable(session, uidvalidity)

    listing = session.transport.list_folders()
    folder = session.dialect.normalize(folder, listing)

    return _plan(session, folder, uid, uidvalidity, "", True)


# ----------------------------------------------------------------------------
def execute_message(
    session: Session, plan: MailActionPlan
) -> MailActionResult:
    """Carry out a plan from :func:`plan_move` or :func:`plan_delete`.

    The folder's UIDVALIDITY is checked again first, so a message
    renumbered since the plan was made is refused before anything is
    written.
    """
    return execute_mail(session, plan, max_messages=1)


# ----------------------------------------------------------------------------
def _plan(
    session: Session,
    folder: str,
    uid: int,
    uidvalidity: int | None,
    destination: str,
    discard: bool,
) -> MailActionPlan:
    """The plan for one message: the folder's UIDVALIDITY checked against
    ``uidvalidity`` before the UID is read, then its listing read."""
    validity = check_uidvalidity(session, folder, uidvalidity)
    found = session.transport.fetch_summaries([uid], folder)

    if not found:
        raise MailctlError(
            f"no message with uid {uid} in {folder!r}; nothing was changed",
            code="no_such_message",
            fields={"folder": folder, "uids": [uid]},
        )

    return MailActionPlan(
        folder,
        destination,
        [],
        discard,
        [found[0].summary],
        uidvalidity=validity,
    )
