"""Sending a message: it is checked and shown first, then sent once; then a
copy is kept in the folder for sent mail, and the message it answers is
marked as answered.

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

An error met after the send must never read as a send to try again, however
a front-end shows it. So it has a code of its own, never the one it met: a
front-end adds advice, or tries again, by the code and the fields. The code
it met is the field ``met``, and none of that error's fields or advice is
passed on (:func:`after_send`, :func:`_detail`).

Building the message, and checking the addresses in it, is not done here.
"""

from collections.abc import Callable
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
# reason can also be the code of the result's error.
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

# What an error met after a send says, by its code. The error's own text is
# never shown, since it may say that the step is safe to try again. For the
# first group its cause is shown: what the server or the connection answered.
ANSWERED_BY_SERVER = frozenset(
    {
        "append_failed",
        "append_unconfirmed",
        "fetch_failed",
        "flags_failed",
        "folder_select_failed",
        "folder_unopenable",
        "remove_failed",
        "remove_unconfirmed",
    }
)
DETAILS = {
    "answered_not_kept": "the server accepted the mark but did not keep it.",
    "auth_failed": "the mail server refused the login.",
    "connection_failed": "mailctl could not connect to the mail server.",
    "no_such_message": "that message is no longer in the folder.",
    "no_uidvalidity": (
        "the server does not say how the folder is numbered, so the "
        "message's UID may now name another message."
    ),
    "remove_not_kept": (
        "the server accepted the removal but did not carry it out."
    ),
    "remove_unsupported": (
        "the mail server cannot remove one message without also removing "
        "any other that is marked as deleted."
    ),
    "tls_failed": "no secure connection to the mail server could be made.",
    "uidvalidity_changed": (
        "the server has renumbered the folder, so the message's UID may now "
        "name another message."
    ),
}

# The codes that prove the server never took the message, where
# :func:`execute_send` raised one. With any other it may have, so a new one is
# unproven until listed. A password that could not be had is among them, since
# the login comes before the message.
NOT_TAKEN = frozenset(
    {
        "auth_failed",
        "connection_failed",
        "credentials_not_utf8",
        "login_method_missing",
        "message_unsafe",
        "no_password",
        "password_declined",
        "prompt_input_full",
        "recipients_refused",
        "send_refused",
        "sender_refused",
        "tls_failed",
    }
)

# Why no message is marked as answered, known before anything is sent.
# After a send the reason can also be the code of the result's error.
NOT_A_REPLY = "not_a_reply"
ORIGINAL_UNKNOWN = "original_unknown"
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
    ASCII with CRLF line ends, and ``copy_bytes`` the same as its sender
    keeps it, which may name a recipient the message sent must not.
    ``answers`` is the message it replies to,
    None where it is no reply or the original was not read from a folder.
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

    def copy_bytes(self) -> bytes: ...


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
    plan's reason, or the code of ``error``. The text of ``error`` says
    first that the message was sent; its ``met`` field, absent where that
    error has no code, is the code of the error the copy met, and that error
    is its cause.
    """

    kept: bool | None = False
    folder: str = ""
    reason: str = NOT_PLANNED
    error: MailctlError | None = None


@dataclass(frozen=True)
class AnsweredPlan:
    """Which message will be marked as answered, or why none will be.

    ``reason`` is empty where one will be, and otherwise ``NOT_A_REPLY``,
    ``NO_MAIL_CONNECTION``, ``MARK_UNSUPPORTED``, or, for a draft whose
    original cannot be found, ``ORIGINAL_UNKNOWN``.
    """

    original: Original | None = None
    reason: str = NOT_A_REPLY


@dataclass(frozen=True)
class AnsweredResult:
    """Whether the message a sent reply answers is marked as answered.

    ``marked`` is None where nobody knows. ``reason`` is empty where it is
    marked, and otherwise the plan's reason, or the code of ``error``, which
    is made as the copy's is.
    """

    marked: bool | None = False
    reason: str = NOT_A_REPLY
    error: MailctlError | None = None


@dataclass(frozen=True)
class SendPlan:
    """A message ready to send, not yet sent.

    ``sender`` is the address the server is told it comes from,
    ``recipients`` everyone it goes to, and ``source`` its exact bytes.
    ``kept`` is what the copy holds: ``source``, and who is in Bcc.
    ``unreadable`` is who it will not go to, for a front-end to show before
    asking: untrusted text, never sent. ``copy`` is where a copy
    will go, or why none will be kept, and ``answered`` which message will
    be marked as answered, or why none will be.
    """

    sender: str
    recipients: tuple[str, ...]
    source: bytes
    kept: bytes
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
            "the message has nobody to go to",
            code="no_recipients",
            fields={"unreadable": message.unreadable},
        )

    return SendPlan(
        _envelope_sender(message),
        message.recipients,
        message.as_bytes(),
        message.copy_bytes(),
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
def execute_send(
    session: Session,
    plan: SendPlan,
    on_accepted: Callable[[], None] | None = None,
) -> SendResult:
    """Send an approved plan, once, then keep the copy it plans and mark
    the message it answers. Each call sends the message again.

    ``on_accepted`` is called as soon as the server has taken the message,
    so that a caller interrupted later can say it was sent. It must not
    raise.

    A ``MailctlError`` raised here is about the send, never about what
    follows it. An interrupt, such as ``KeyboardInterrupt``, is not caught:
    one that comes after the send leaves the message sent, and the copy and
    the mark unknown, and the caller has to say so.
    """
    require_capability(session, "send")

    answer = session.transport.send_message(
        plan.sender, plan.recipients, plan.source
    )

    if on_accepted is not None:
        on_accepted()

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
        session.transport.append_message(folder, plan.kept, [SEEN])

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
    gone. Its codes are literals, and not the constants they equal, for the
    test that finds every code by reading the source."""
    if not isinstance(error, MailctlError):
        return after_send(
            f"mailctl met an unexpected error while keeping a copy in "
            f"{folder!r}, so the copy may be there",
            error,
            code="copy_unexpected",
        )

    if error.code == UNCONFIRMED:
        return after_send(
            f"the connection was lost before the server said whether it kept "
            f"a copy in {folder!r}, so the copy may be there",
            error,
            code="append_unconfirmed",
        )

    text = f"no copy was kept in {folder!r}"

    if error.code == REFUSED:
        return after_send(text, error, code="append_failed")

    return after_send(text, error, code="copy_not_kept")


# ----------------------------------------------------------------------------
def after_send(
    text: str,
    error: BaseException,
    *,
    code: str,
    done: str = "the message was sent",
) -> MailctlError:
    """The error for a step after the send that met ``error``: ``text``
    behind the news that the message went, then what went wrong. ``done`` is
    that news, for a step that follows something else.

    ``met`` is the only field. The met error's own would have a front-end
    advise, or do, what was right before the send: ``login_sent`` false says
    a request may be tried again.
    """
    met = error.code if isinstance(error, MailctlError) else None
    told = MailctlError(
        f"{done}, but {text} -- {_detail(error)}",
        code=code,
        fields={} if met is None else {"met": met},
    )
    told.__cause__ = error

    return told


# ----------------------------------------------------------------------------
def _detail(error: BaseException) -> str:
    """What went wrong, in words that hold no advice of mailctl's. What the
    server said is quoted as its own, since it may say to try again.

    A code this module does not know is named and nothing more, so an error
    that comes to give advice later cannot bring it here.
    """
    if not isinstance(error, MailctlError):
        # Its type alone: the text of an error nobody foresaw may hold
        # anything, a password included.
        return type(error).__name__

    cause = error.__cause__

    if (
        error.code in ANSWERED_BY_SERVER
        and not isinstance(cause, MailctlError)
        and (words := str(cause or "").strip())
    ):
        return f"the mail server or the connection reported: {words}"

    # Never the cause of any other: the cause of a login error may hold what
    # the transport took care to leave out.
    return DETAILS.get(
        error.code or "", f"mailctl met the error {error.code!r}."
    )


# ----------------------------------------------------------------------------
def _mark_answered(
    session: Session, plan: SendPlan, copy: CopyResult
) -> AnsweredResult:
    """Mark the message the sent one answers, and check that it is marked.

    A failure of any kind is returned, as the copy's is. Where the copy
    could not connect or log in, this does not try to: that could send a
    refused password again (#704 - refused login repeated).

    The mark itself is held to the folder's UIDVALIDITY too, so where the
    folder is made again after the check, the mark is refused and nothing is
    marked (#773 - a check that can be out of date).
    """
    original, reason = plan.answered.original, plan.answered.reason

    if original is None or reason:
        return AnsweredResult(False, reason or NOT_A_REPLY)

    if (
        copy.error is not None
        and copy.error.fields.get("met") in LOGIN_FAILURES
    ):
        return _not_marked(original, copy.error.__cause__ or copy.error)

    accepted = False

    try:
        if _is_answered(session, original):
            return AnsweredResult(True, "")

        session.transport.add_flags(
            original.folder,
            [original.uid],
            [ANSWERED],
            original.uidvalidity,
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

        # A refusal leaves the connection open; a loss does not. Until the
        # mark is accepted, an error of any other code came before it was
        # sent.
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
    """The result where ``error`` was met marking ``original``. ``unknown``
    is where the server may have marked it all the same."""
    subject = f"the message it answers, in {original.folder!r},"

    if not isinstance(error, MailctlError):
        told = after_send(
            f"mailctl met an unexpected error while marking {subject} as "
            f"answered, so the mark may be there",
            error,
            code="answered_unexpected",
        )

        return AnsweredResult(None, "answered_unexpected", told)

    if unknown:
        told = after_send(
            f"mailctl could not tell whether {subject} was marked as "
            f"answered, so the mark may be there",
            error,
            code="answered_unconfirmed",
        )

        return AnsweredResult(None, "answered_unconfirmed", told)

    text = f"{subject} was not marked as answered"

    if error.code == ANSWERED_NOT_KEPT:
        told = after_send(text, error, code="answered_not_kept")

    else:
        told = after_send(text, error, code="answered_failed")

    return AnsweredResult(False, told.code or "", told)


# ----------------------------------------------------------------------------
def _envelope_sender(message: Message) -> str:
    """The address the server is told ``message`` comes from: its From.

    The one place that is decided. Whether the login may send as that
    address is the server's answer, never guessed here (#531 - send as an
    alias).
    """
    return message.sender.address
