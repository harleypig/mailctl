"""Sending a message: checked and shown first, then sent once, and a copy
kept in the folder for sent mail.

:func:`plan_send` takes a finished message and is offline: it fixes who the
message goes from and to, and its exact bytes, and refuses one that could
not be sent. :func:`execute_send` hands those bytes to the server once. A
send that fails is never tried again here, or by the session: where the
answer was lost, the message may have gone, and only a person can tell.

:func:`plan_copy` finds the folder the copy goes to, and its answer goes
into the plan. The copy is made only once the server has taken the message,
and a copy that fails raises nothing: a send that raised after the message
had gone would invite a second one. The result says what became of it.

Building the message, and checking the addresses in it, is not done here.
"""

from dataclasses import dataclass
from typing import Protocol

from .. import MailctlError
from ..config import Config
from ..engine import Session
from .mail import SENT_ROLE, folder_roles
from .rules import require_capability

# IMAP's flag for a message that has been read (RFC 9051 section 2.3.2).
SEEN = "\\Seen"

# Why no copy is kept, known before anything is sent. After a send the
# reason can also be the code of the error that stopped the copy.
NOT_PLANNED = "not_planned"
NO_MAIL_CONNECTION = "no_mail_connection"
NO_SENT_FOLDER = "no_sent_folder"
SENT_FOLDER_MISSING = "sent_folder_missing"
SENT_FOLDER_PARENT_ONLY = "sent_folder_parent_only"

# The one error after which nobody knows whether the copy was kept.
UNCONFIRMED = "append_unconfirmed"


class Sender(Protocol):
    """The address a message is from."""

    @property
    def address(self) -> str: ...


class Message(Protocol):
    """A finished message, as sending needs it (#534 - the builder).

    Every address is bare, already checked, and safe to give a server;
    ``recipients`` holds each once. ``unreadable`` is any recipient left
    out because it could not be read. ``as_bytes`` is the whole message,
    ASCII with CRLF line ends.
    """

    @property
    def sender(self) -> Sender: ...

    @property
    def recipients(self) -> tuple[str, ...]: ...

    @property
    def unreadable(self) -> tuple[str, ...]: ...

    def as_bytes(self) -> bytes: ...


@dataclass(frozen=True)
class CopyPlan:
    """Where a copy of a sent message will go, or why none will be kept.

    ``reason`` is empty where one will be, and otherwise one of
    ``NOT_PLANNED``, ``NO_MAIL_CONNECTION``, ``NO_SENT_FOLDER``,
    ``SENT_FOLDER_MISSING``, and ``SENT_FOLDER_PARENT_ONLY``, the last for
    a folder that only holds other folders. The last two name the
    ``folder``.
    """

    folder: str = ""
    reason: str = NOT_PLANNED


@dataclass(frozen=True)
class CopyResult:
    """What became of the copy of a message that was sent.

    ``kept`` is None where the connection was lost before the server
    answered, so the copy may be in ``folder``. ``reason`` is empty where
    it was kept, and otherwise the plan's reason, or the code of ``error``,
    which stopped the copy.
    """

    kept: bool | None = False
    folder: str = ""
    reason: str = NOT_PLANNED
    error: MailctlError | None = None


@dataclass(frozen=True)
class SendPlan:
    """A message ready to send, not yet sent.

    ``sender`` is the address the server is told it comes from,
    ``recipients`` everyone it goes to, and ``source`` its exact bytes.
    ``unreadable`` is who it will not go to, for a front-end to show before
    asking: untrusted text, never sent. ``copy`` is where a copy goes.
    """

    sender: str
    recipients: tuple[str, ...]
    source: bytes
    unreadable: tuple[str, ...] = ()
    copy: CopyPlan = CopyPlan()


@dataclass(frozen=True)
class SendResult:
    """A message the server took: who for, and its words on taking it,
    which often name the message in the server's own log.

    To have one of these is to know the message was sent, whatever ``copy``
    says.
    """

    recipients: tuple[str, ...]
    answer: str
    copy: CopyResult = CopyResult()


# ----------------------------------------------------------------------------
def plan_copy(session: Session, config: Config) -> CopyPlan:
    """Find the folder a copy of a sent message goes to. Read-only.

    It is the folder the server marks for sent mail; where it marks none,
    the one ``sent_folder`` names; where that is unset, one named as the
    provider says such a folder may be. A folder that cannot be used is
    reported, never created and never swapped for a lower choice.
    """
    if not session.has_mail:
        return CopyPlan(reason=NO_MAIL_CONNECTION)

    listing = session.transport.list_folders()
    folders = [
        name for name, role in listing.roles.items() if role == SENT_ROLE
    ]

    if not folders and config.sent_folder:
        folders = [session.dialect.normalize(config.sent_folder, listing)]

    elif not folders:
        roles = folder_roles(session, config, listing)
        folders = [name for name, role in roles.items() if role == SENT_ROLE]

    if not folders:
        return CopyPlan(reason=NO_SENT_FOLDER)

    for folder in folders:
        if listing.holds_mail(folder):
            return CopyPlan(folder, reason="")

    return CopyPlan(
        folders[0],
        SENT_FOLDER_PARENT_ONLY
        if listing.parent_only(folders[0])
        else SENT_FOLDER_MISSING,
    )


# ----------------------------------------------------------------------------
def plan_send(
    session: Session, message: Message, copy: CopyPlan | None = None
) -> SendPlan:
    """Work out what sending ``message`` would send, and to whom.

    Read-only and offline. ``copy`` is :func:`plan_copy`'s answer; without
    one, no copy is kept, and the plan and the result say so. Refused where
    the provider does not declare ``send``, or where the message goes to
    nobody.
    """
    require_capability(session, "send")

    if not message.recipients:
        raise MailctlError(
            "the message has no recipient",
            code="no_recipients",
            fields={"unreadable": message.unreadable},
        )

    return SendPlan(
        _envelope_sender(message),
        message.recipients,
        message.as_bytes(),
        message.unreadable,
        copy or CopyPlan(),
    )


# ----------------------------------------------------------------------------
def execute_send(session: Session, plan: SendPlan) -> SendResult:
    """Send an approved plan, once, then keep the copy it plans. Each call
    sends the message again.

    An error raised here is about the send, never about the copy.
    """
    require_capability(session, "send")

    answer = session.transport.send_message(
        plan.sender, plan.recipients, plan.source
    )

    return SendResult(plan.recipients, answer, _keep_copy(session, plan))


# ----------------------------------------------------------------------------
def _keep_copy(session: Session, plan: SendPlan) -> CopyResult:
    """Put a message already sent in its folder, marked read. A failure is
    returned, never raised."""
    folder, reason = plan.copy.folder, plan.copy.reason

    if reason:
        return CopyResult(False, folder, reason)

    try:
        session.transport.append_message(folder, plan.source, [SEEN])

    except MailctlError as error:
        code = error.code or "append_failed"

        return CopyResult(
            None if code == UNCONFIRMED else False, folder, code, error
        )

    return CopyResult(True, folder, "")


# ----------------------------------------------------------------------------
def _envelope_sender(message: Message) -> str:
    """The address the server is told ``message`` comes from: its From.

    The one place that is decided. Whether the login may send as that
    address is the server's answer, never guessed here (#531 - send as an
    alias).
    """
    return message.sender.address
