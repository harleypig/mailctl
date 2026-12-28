"""Message UIDs kept between runs, checked against the folder's numbering.

A UID names one message only together with the folder's UIDVALIDITY (RFC
9051 section 2.3.1.1). A server that cannot keep a folder's UIDs --
because it was deleted and made again, or its store rebuilt -- gives it a
new UIDVALIDITY, and every UID from before may then name another message.
RFC 4549 section 4.1 has a client drop what it remembered and cancel what
it meant to do with those UIDs, which is what a refusal here does.

A plan's UIDs are held to this twice when it is carried out. First
:func:`recheck_uidvalidity` asks the server afresh, before anything is
written to the folder, though a pass over several may have changed earlier
ones: the connection may still have the folder open as it was when the plan
was made, and that would answer with the old value. Then each
write by UID is handed the value too, and the transport refuses it unless
the folder it opens for that write still has it. That narrows the gap to the
time between opening the folder and the write's own commands, in which a
server may still apply a move to a folder made again.

Only a provider declaring the ``uidvalidity`` capability can be checked; a
pin given to one that does not is refused rather than ignored.
"""

from collections.abc import Callable
from typing import TypeVar

from .. import MailctlError
from ..engine import Session
from ..providers.base import MAIL
from .rules import require_capability

# UIDVALIDITY is a non-zero unsigned 32-bit number (RFC 9051 section 9,
# nz-number32).
MAX_UIDVALIDITY = 2**32 - 1

T = TypeVar("T")


# ----------------------------------------------------------------------------
def check_uid(uid: int) -> int:
    """Return ``uid``; refuse one below 1, which no message has."""
    if uid < 1:
        raise MailctlError(
            f"message UIDs start at 1, not {uid}",
            code="uid_below_one",
            fields={"uid": uid},
        )

    return uid


# ----------------------------------------------------------------------------
def require_pinnable(session: Session, uidvalidity: int | None) -> None:
    """Refuse a pin the provider cannot check or no folder could have.

    Needs no connection, so a utility calls it before any other work.
    """
    if uidvalidity is None:
        return

    require_capability(session, "uidvalidity")

    if not 1 <= uidvalidity <= MAX_UIDVALIDITY:
        raise MailctlError(
            f"a UIDVALIDITY is a number from 1 to {MAX_UIDVALIDITY}, not "
            f"{uidvalidity}",
            code="uidvalidity_out_of_range",
            fields={"uidvalidity": uidvalidity, "limit": MAX_UIDVALIDITY},
        )


# ----------------------------------------------------------------------------
def current_uidvalidity(session: Session, folder: str) -> int | None:
    """What ``folder``'s UIDs are valid under now; None where the provider
    has no such value or the host reported none. Read-only."""
    if not session.capabilities.uidvalidity:
        return None

    return session.transport.uidvalidity(folder)


# ----------------------------------------------------------------------------
def check_uidvalidity(
    session: Session, folder: str, expected: int | None
) -> int | None:
    """Refuse UIDs issued under ``expected`` when ``folder`` has another.

    ``expected`` None checks nothing and returns what the folder has now,
    for reporting. Otherwise the value the folder reports must equal it,
    and a host that reports none cannot vouch for the UIDs, so it is
    refused too. Read-only; called before the UIDs are used for anything.

    The value may come from the folder as this connection has it open. UIDs
    read next on the connection are valid under that value, so it is the one
    a plan records. To carry a plan out, use :func:`recheck_uidvalidity`.
    """
    if expected is None:
        return current_uidvalidity(session, folder)

    require_pinnable(session, expected)

    return _held_to(folder, expected, session.transport.uidvalidity(folder))


# ----------------------------------------------------------------------------
def recheck_uidvalidity(
    session: Session, folder: str, expected: int | None
) -> None:
    """Refuse a plan's UIDs as :func:`check_uidvalidity` does, but ask the
    server about ``folder`` now, whatever this connection has open.

    Called before anything is written to ``folder``; in a pass over several,
    earlier folders may already be done. ``expected`` None, a
    plan made where the host reports no value, checks nothing.
    """
    if expected is None:
        return

    require_pinnable(session, expected)
    _held_to(
        folder, expected, session.transport.uidvalidity(folder, fresh=True)
    )


# ----------------------------------------------------------------------------
def _held_to(folder: str, expected: int, current: int | None) -> int:
    """``current``, refused unless it is ``expected``."""
    if current is None:
        raise MailctlError(
            f"the server reports no UIDVALIDITY for {folder!r}, so UIDs "
            f"given as valid under {expected} cannot be checked; none was "
            f"used",
            code="no_uidvalidity",
            fields={"folder": folder},
        )

    if current != expected:
        raise stale(folder, expected, current)

    return current


# ----------------------------------------------------------------------------
def read_pinned(
    session: Session,
    folder: str,
    uid: int,
    uidvalidity: int | None,
    read: Callable[[], T | None],
) -> T:
    """Return ``read()``, a read of ``uid`` in ``folder``, refusing it as
    stale where it failed or found nothing and the UID was pinned to a
    UIDVALIDITY the folder no longer has, and otherwise refusing a read
    that found nothing as a missing message.

    The read selects the folder, and the selection reports its
    UIDVALIDITY, so checking after it costs no round trip; the caller
    checks a read that succeeded. A failed or empty one is checked here,
    so a UID lost in a renumbering is refused as stale, not as missing.

    A failure that left no connection is raised as it is. Checking would
    make another, whose own failure would hide this one, and would send
    again a password the server had just refused.
    """
    try:
        found = read()

    except MailctlError:
        if uidvalidity is not None and MAIL in session.opened:
            check_uidvalidity(session, folder, uidvalidity)

        raise

    if found is None:
        if uidvalidity is not None:
            check_uidvalidity(session, folder, uidvalidity)

        raise MailctlError(
            f"no message with uid {uid} in {folder!r}",
            code="no_such_message",
            fields={"folder": folder, "uids": [uid]},
        )

    return found


# ----------------------------------------------------------------------------
def stale(folder: str, given: int, current: int) -> MailctlError:
    """The one refusal for UIDs from a numbering the folder no longer has.

    Returned rather than raised, so the traceback points at the caller.
    """
    return MailctlError(
        f"the UIDs for {folder!r} were valid under UIDVALIDITY {given}, but "
        f"the folder's is now {current}: the server has renumbered it, so "
        f"they may name other messages. None was used, and nothing in "
        f"this folder was changed.",
        code="uidvalidity_changed",
        fields={
            "folder": folder,
            "given": given,
            "current": current,
            "operation": "mail search",
        },
    )
