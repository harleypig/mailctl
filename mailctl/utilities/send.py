"""Sending a message: checked and shown first, then sent once, a copy kept
in the folder for sent mail, and the message it answers marked as answered.

:func:`plan_send` takes a finished message and is offline: it fixes who the
message goes from and to, and its exact bytes, and refuses one that could
not be sent. :func:`execute_send` hands those bytes to the server once. A
send that fails is never tried again here, or by the session: where the
answer was lost, the message may have gone, and only a person can tell.

:func:`plan_copy` finds the folder the copy goes to, and its answer goes
into the plan. The copy is made only once the server has taken the message,
and a copy that fails raises nothing: a send that raised after the message
had gone would invite a second one. The result says what became of it.

Where the message is a reply, marking the original as answered comes last,
on the same terms. The copy goes first because it is the user's record of
what was sent, and an interrupt costs whatever is left to do.

Building the message, and checking the addresses in it, is not done here.
"""

from dataclasses import dataclass
from typing import Protocol

from .. import MailctlError
from ..config import Config
from ..engine import Session
from ..providers.base import MAIL
from .compose import Original
from .folder_rename import LOGIN_FAILURES
from .mail import SENT_ROLE, folder_roles
from .rules import require_capability
from .uids import check_uidvalidity, read_pinned

# IMAP's flags for a message that has been read, and one that has been
# answered (RFC 9051 section 2.3.2).
SEEN = "\\Seen"
ANSWERED = "\\Answered"

# Why no copy is kept, known before anything is sent. After a send the
# reason can also be the code of the error the copy met.
NOT_PLANNED = "not_planned"
NO_MAIL_CONNECTION = "no_mail_connection"
NO_SENT_FOLDER = "no_sent_folder"
SENT_FOLDER_MISSING = "sent_folder_missing"
SENT_FOLDER_PARENT_ONLY = "sent_folder_parent_only"

# The server's answer to the copy: refused, or lost, after which nobody
# knows whether the copy was kept.
REFUSED = "append_failed"
UNCONFIRMED = "append_unconfirmed"

# The copy met an error mailctl did not expect, so nobody knows either.
UNEXPECTED = "copy_unexpected"

# Why no message is marked as answered, known before anything is sent.
# After a send the reason can also be the code of the error the mark met.
NOT_A_REPLY = "not_a_reply"
MARK_UNSUPPORTED = "mark_unsupported"

# The server's answer to the mark: refused, or accepted and then not kept.
FLAG_REFUSED = "flags_failed"
ANSWERED_NOT_KEPT = "answered_not_kept"


class Sender(Protocol):
    """The address a message is from."""

    @property
    def address(self) -> str: ...


class Message(Protocol):
    """A finished message, as sending needs it (#534 - the builder).

    Every address is bare, already checked, and safe to give a server;
    ``recipients`` holds each once. ``unreadable`` is any recipient left
    out because it could not be read. ``as_bytes`` is the whole message,
    ASCII with CRLF line ends. ``answers`` is the message it replies to,
    None where it is no reply.
    """

    @property
    def sender(self) -> Sender: ...

    @property
    def recipients(self) -> tuple[str, ...]: ...

    @property
    def unreadable(self) -> tuple[str, ...]: ...

    @property
    def answers(self) -> Original | None: ...

    def as_bytes(self) -> bytes: ...


@dataclass(frozen=True)
class CopyPlan:
    """Where a copy of a sent message will go, or why none will be kept.

    ``reason`` is empty where one will be, and otherwise one of
    ``NOT_PLANNED``, ``NO_MAIL_CONNECTION``, ``NO_SENT_FOLDER``,
    ``SENT_FOLDER_MISSING``, and ``SENT_FOLDER_PARENT_ONLY``.
    ``SENT_FOLDER_PARENT_ONLY`` is for a folder that only holds other
    folders. It and ``SENT_FOLDER_MISSING`` come with the ``folder``.
    """

    folder: str = ""
    reason: str = NOT_PLANNED


@dataclass(frozen=True)
class CopyResult:
    """What became of the copy of a message that was sent.

    ``kept`` is None where the connection was lost before the server
    answered, or mailctl met an error it did not expect, so the copy may be
    in ``folder``. ``reason`` is empty where it was kept, and otherwise the
    plan's reason, or the code of ``error``, the error the copy met. The
    text of ``error`` says first that the message was sent; the error as it
    was raised is its cause.
    """

    kept: bool | None = False
    folder: str = ""
    reason: str = NOT_PLANNED
    error: MailctlError | None = None


@dataclass(frozen=True)
class AnsweredPlan:
    """Which message will be marked as answered, or why none will be.

    ``reason`` is empty where one will be, and otherwise ``NOT_A_REPLY``,
    ``NO_MAIL_CONNECTION``, or ``MARK_UNSUPPORTED``.
    """

    original: Original | None = None
    reason: str = NOT_A_REPLY


@dataclass(frozen=True)
class AnsweredResult:
    """Whether the message a sent reply answers is marked as answered.

    ``marked`` is None where nobody knows. ``reason`` is empty where it is
    marked, and otherwise the plan's reason, or the code of ``error``, whose
    text says first that the message was sent; the error as it was raised is
    its cause.
    """

    marked: bool | None = False
    reason: str = NOT_A_REPLY
    error: MailctlError | None = None


@dataclass(frozen=True)
class SendPlan:
    """A message ready to send, not yet sent.

    ``sender`` is the address the server is told it comes from,
    ``recipients`` everyone it goes to, and ``source`` its exact bytes.
    ``unreadable`` is who it will not go to, for a front-end to show before
    asking: untrusted text, never sent. ``copy`` is where a copy
    will go, or why none will be kept, and ``answered`` which message will
    be marked as answered, or why none will be.
    """

    sender: str
    recipients: tuple[str, ...]
    source: bytes
    unreadable: tuple[str, ...] = ()
    copy: CopyPlan = CopyPlan()
    answered: AnsweredPlan = AnsweredPlan()


@dataclass(frozen=True)
class SendResult:
    """A message the server took: who for, and its words on taking it,
    which often name the message in the server's own log.

    To have one of these is to know the message was sent, whatever ``copy``
    and ``answered`` say.
    """

    recipients: tuple[str, ...]
    answer: str
    copy: CopyResult = CopyResult()
    answered: AnsweredResult = AnsweredResult()


# ----------------------------------------------------------------------------
def plan_copy(session: Session, config: Config) -> CopyPlan:
    """Find the folder a copy of a sent message goes to. Read-only.

    It is the folder the server marks for sent mail; where it marks none,
    the one ``sent_folder`` names; where that is unset, a folder with a
    name the provider documents for sent mail. A folder that cannot be used
    is reported, never created and never swapped for a lower choice.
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
        _plan_answered(session, message),
    )


# ----------------------------------------------------------------------------
def _plan_answered(session: Session, message: Message) -> AnsweredPlan:
    """Whether the message ``message`` replies to can be marked. Offline."""
    if message.answers is None:
        return AnsweredPlan()

    if not session.has_mail:
        return AnsweredPlan(message.answers, NO_MAIL_CONNECTION)

    if not session.capabilities.mark:
        return AnsweredPlan(message.answers, MARK_UNSUPPORTED)

    return AnsweredPlan(message.answers, "")


# ----------------------------------------------------------------------------
def execute_send(session: Session, plan: SendPlan) -> SendResult:
    """Send an approved plan, once, then keep the copy it plans and mark
    the message it answers. Each call sends the message again.

    A ``MailctlError`` raised here is about the send, never about what
    follows it. An interrupt, such as ``KeyboardInterrupt``, is not caught:
    one that comes after the send leaves the message sent, and the copy and
    the mark unknown, and the caller has to say so.
    """
    require_capability(session, "send")

    answer = session.transport.send_message(
        plan.sender, plan.recipients, plan.source
    )

    copy = _keep_copy(session, plan)

    return SendResult(
        plan.recipients, answer, copy, _mark_answered(session, plan, copy)
    )


# ----------------------------------------------------------------------------
def _keep_copy(session: Session, plan: SendPlan) -> CopyResult:
    """Put a copy of the sent message in the planned folder, marked read.

    A failure of any kind is returned, since raising it would lose the fact
    that the message was sent; only an interrupt gets through.
    """
    folder, reason = plan.copy.folder, plan.copy.reason

    if reason:
        return CopyResult(False, folder, reason)

    try:
        session.transport.append_message(folder, plan.source, [SEEN])

    except Exception as error:
        told = _copy_error(folder, error)
        unknown = told.code in (UNCONFIRMED, UNEXPECTED)

        return CopyResult(
            None if unknown else False, folder, told.code or REFUSED, told
        )

    return CopyResult(True, folder, "")


# ----------------------------------------------------------------------------
def _copy_error(folder: str, error: Exception) -> MailctlError:
    """``error``, met by the copy, worded for a user whose message has
    gone, with the error itself as its cause."""
    if not isinstance(error, MailctlError):
        # Its type alone: the text of an error nobody foresaw may hold
        # anything, a password included.
        told = MailctlError(
            f"the message was sent, but mailctl met an unexpected error "
            f"while keeping a copy in {folder!r}, so the copy may be there "
            f"-- {type(error).__name__}",
            code="copy_unexpected",
        )

    elif error.code == UNCONFIRMED:
        told = MailctlError(
            f"the message was sent, but the connection was lost before the "
            f"server said whether it kept a copy in {folder!r}, so the copy "
            f"may be there -- {error.__cause__ or error}",
            code=UNCONFIRMED,
            fields=error.fields,
        )

    else:
        # The transport's own words for a refusal repeat this sentence,
        # so the server's are shown; any other error has its own.
        detail = error.__cause__ if error.code == REFUSED else None
        told = MailctlError(
            f"the message was sent, but no copy was kept in {folder!r} -- "
            f"{detail or error}",
            code=error.code or REFUSED,
            fields=error.fields,
        )

    told.__cause__ = error

    return told


# ----------------------------------------------------------------------------
def _mark_answered(
    session: Session, plan: SendPlan, copy: CopyResult
) -> AnsweredResult:
    """Mark the message the sent one answers, and check that it is marked.

    A failure of any kind is returned, as the copy's is. Where the copy
    could not connect or log in, this does not try to: that could send a
    refused password again (#704 - refused login repeated).
    """
    original, reason = plan.answered.original, plan.answered.reason

    if original is None or reason:
        return AnsweredResult(False, reason or NOT_A_REPLY)

    if copy.error is not None and copy.error.code in LOGIN_FAILURES:
        return _not_marked(original, copy.error.__cause__ or copy.error)

    accepted = False

    try:
        if _is_answered(session, original):
            return AnsweredResult(True, "")

        session.transport.add_flags(
            original.folder, [original.uid], [ANSWERED]
        )
        accepted = True

        # A server may accept a flag and drop it, saying nothing (RFC 9051
        # section 7.1, PERMANENTFLAGS).
        if _is_answered(session, original):
            return AnsweredResult(True, "")

        raise MailctlError(
            "the server accepted the mark but did not keep it",
            code="answered_not_kept",
        )

    except Exception as error:
        code = error.code if isinstance(error, MailctlError) else None

        # A refusal leaves the connection open; a loss does not. An error
        # of any other code came before the mark was sent.
        lost = code == FLAG_REFUSED and MAIL not in session.opened
        unchecked = accepted and code != ANSWERED_NOT_KEPT

        return _not_marked(original, error, unknown=lost or unchecked)


# ----------------------------------------------------------------------------
def _is_answered(session: Session, original: Original) -> bool:
    """Whether ``original`` is marked as answered now. Refused where it is
    gone, or where its folder was renumbered, since its UID may then name
    another message."""
    folder, uid, validity = (
        original.folder,
        original.uid,
        original.uidvalidity,
    )
    flags = read_pinned(
        session,
        folder,
        uid,
        validity,
        lambda: session.transport.message_flags(folder, uid),
    )

    # After the read, which selects the folder afresh: before it, this
    # would answer from a selection as old as the plan.
    if validity is not None:
        check_uidvalidity(session, folder, validity)

    return ANSWERED.casefold() in (flag.casefold() for flag in flags)


# ----------------------------------------------------------------------------
def _not_marked(
    original: Original, error: BaseException, unknown: bool = False
) -> AnsweredResult:
    """The result where ``error`` was met marking ``original``, worded for a
    user whose message has gone, with the error itself as its cause.
    ``unknown`` is where the server may have marked it all the same."""
    subject = f"the message it answers, in {original.folder!r},"
    code = error.code if isinstance(error, MailctlError) else None
    detail: object = error

    if code == "uidvalidity_changed":
        detail = (
            "the server has renumbered the folder, so its UID may now name "
            "another message"
        )

    # Only this one gives way to its cause: a login's may hold what the
    # transport took care to leave out.
    elif code == FLAG_REFUSED:
        detail = error.__cause__ or error

    if not isinstance(error, MailctlError):
        # Its type alone, as for the copy.
        unknown = True
        told = MailctlError(
            f"the message was sent, but mailctl met an unexpected error "
            f"while marking {subject} as answered, so it may not be marked "
            f"-- {type(error).__name__}",
            code="answered_unexpected",
        )

    elif unknown:
        told = MailctlError(
            f"the message was sent, but mailctl could not tell whether "
            f"{subject} was marked as answered -- {detail}",
            code="answered_unconfirmed",
            fields=error.fields,
        )

    else:
        told = MailctlError(
            f"the message was sent, but {subject} was not marked as answered "
            f"-- {detail}",
            code=error.code or FLAG_REFUSED,
            fields=error.fields,
        )

    told.__cause__ = error

    return AnsweredResult(None if unknown else False, told.code or "", told)


# ----------------------------------------------------------------------------
def _envelope_sender(message: Message) -> str:
    """The address the server is told ``message`` comes from: its From.

    The one place that is decided. Whether the login may send as that
    address is the server's answer, never guessed here (#531 - send as an
    alias).
    """
    return message.sender.address
