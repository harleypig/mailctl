"""Drafts: a message being written, kept in the account's drafts folder.

A draft is saved, read back into the fields it was written in, sent, or
discarded. :func:`read_draft` and every ``plan_`` function are read-only;
the ``execute_`` functions carry a plan out.

**One draft, one copy.** IMAP cannot change a message, so saving a draft
again puts the new copy in the folder, finds it there, and only then removes
the earlier one: a failure leaves two copies, never none. A draft keeps its
Message-ID from save to save, and is sent under it. That is how the new copy
is found, and how a draft already sent is known by the copy in the sent
folder where removing the draft failed.

**Removing is of one message, by UID**, held to the folder's UIDVALIDITY, by
a transport write that never takes another message with it. A host that
cannot promise that removes nothing, and the draft stays.

**What mailctl cannot write back, it does not destroy.** Another mail
program's draft may hold formatting, attachments, or addresses mailctl has
no field for. :class:`Losses` says which, and a draft with any is never
removed by saving over it or by sending it, only by discarding it.

A stored draft is untrusted: another program wrote it, or anybody who can
reach the mailbox. Its addresses and added headers go through the checks a
user's own do, and the message sent is built from the fields, never from the
stored bytes.
"""

import email
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from urllib.parse import quote, unquote

from .. import MailctlError
from ..config import Config
from ..criteria import Criteria, Term
from ..engine import Session
from ..providers.base import MAIL, decode_header_value
from .compose import (
    MESSAGE_ID,
    RESERVED_FAMILIES,
    RESERVED_HEADERS,
    AddedHeader,
    Address,
    Original,
    OutgoingMessage,
    body_text,
    build_message,
    build_reply,
    given_recipients,
    one_line,
    raw_headers,
    read_addresses,
    read_headers,
    read_reply_parts,
)
from .folder_rename import LOGIN_FAILURES
from .folders import case_variant_hint
from .identities import (
    FromChoice,
    own_sender,
    read_sender,
    send_as,
    send_as_addresses,
)
from .mail import folder_roles, message_id
from .messages import (
    Attachment,
    MessageContent,
    read_message,
)
from .rules import require_capability
from .send import (
    ORIGINAL_UNKNOWN,
    SEEN,
    AnsweredPlan,
    SendPlan,
    SendResult,
    after_send,
    execute_send,
    plan_copy,
    plan_send,
)
from .uids import (
    check_uid,
    check_uidvalidity,
    read_pinned,
    recheck_uidvalidity,
    require_pinnable,
)

# IMAP's flag for a message still being written.
DRAFT = "\\Draft"

DRAFTS_ROLE = "drafts"

# What mailctl keeps in a draft for itself: the names of the headers its
# user added, in order, and which message it answers, as its folder's
# UIDVALIDITY, its UID, and its folder. Neither is ever sent.
ADDED_NOTE = "X-Mailctl-Headers"
ANSWERS_NOTE = "X-Mailctl-Answers"

# Why a draft will be left where it is, known before anything is done. After
# that the reason can also be the code of the result's error.
HOLDS_MORE = "holds_more"
REMOVE_UNSUPPORTED = "remove_unsupported"


@dataclass(frozen=True)
class Losses:
    """What a stored draft holds that its fields do not.

    ``unreadable`` is each address that could not be read, as the field it
    was in and its text. ``formatting`` says there is more to the text than
    plain text, and ``characters`` that some could not be decoded.
    ``headers`` names each header another program wrote that mailctl does
    not carry over; most are that program's own, so they alone do not make a
    draft incomplete. All of it but the two flags is untrusted text.
    """

    unreadable: tuple[tuple[str, str], ...] = ()
    attachments: tuple[Attachment, ...] = ()
    formatting: bool = False
    characters: bool = False
    headers: tuple[str, ...] = ()

    # ------------------------------------------------------------------------
    @property
    def any(self) -> bool:
        """Whether something its writer put in the draft would be lost."""
        return self.formatting or self.unsendable

    # ------------------------------------------------------------------------
    @property
    def unsendable(self) -> bool:
        """Whether a message sent from the fields would lack something said
        in the draft, or somebody it was for."""
        return bool(self.unreadable or self.attachments or self.characters)


@dataclass(frozen=True)
class Draft:
    """A stored draft, read back into the fields it was written in.

    ``sender`` is None where its From names nobody, or more than one.
    ``answers`` is the message it replies to, found and checked to be the one
    ``in_reply_to`` names, and None where that cannot be done.
    ``message_id`` is "" where it has none that can be used.
    """

    folder: str
    uid: int
    uidvalidity: int | None
    sender: Address | None
    to: tuple[Address, ...]
    cc: tuple[Address, ...]
    bcc: tuple[Address, ...]
    subject: str
    body: str
    headers: tuple[AddedHeader, ...]
    message_id: str
    in_reply_to: str
    references: tuple[str, ...]
    answers: Original | None
    losses: Losses


@dataclass(frozen=True)
class RemovalPlan:
    """The stored draft to remove once what replaces it is safe.

    ``reason`` is empty where it will be removed, and otherwise
    ``HOLDS_MORE`` or ``REMOVE_UNSUPPORTED``.
    """

    folder: str
    uid: int
    uidvalidity: int | None
    reason: str = ""


@dataclass(frozen=True)
class RemovalResult:
    """What became of a draft to be removed after a save or a send.

    ``removed`` is None where nobody knows. ``reason`` is empty where it was
    removed, and otherwise the plan's reason, or the code of ``error``,
    whose text says first what was done all the same.
    """

    removed: bool | None
    reason: str = ""
    error: MailctlError | None = None


@dataclass(frozen=True)
class SavePlan:
    """A draft ready to save, not yet saved. ``source`` is its exact bytes.
    ``replaces`` is the earlier copy, None for a new draft, and ``losses``
    what of that copy is not in this one."""

    folder: str
    message: OutgoingMessage
    source: bytes
    replaces: RemovalPlan | None = None
    losses: Losses = Losses()


@dataclass(frozen=True)
class SaveResult:
    """A draft that is saved, whatever ``replaced`` says of the earlier copy,
    None where there was none."""

    folder: str
    uid: int
    uidvalidity: int | None
    replaced: RemovalResult | None = None


@dataclass(frozen=True)
class DraftSendPlan:
    """A stored draft ready to send, not yet sent. ``sender`` and
    ``choices`` are as in ``NewMessagePlan``."""

    draft: Draft
    message: OutgoingMessage
    sender: FromChoice
    choices: tuple[FromChoice, ...]
    send: SendPlan
    removal: RemovalPlan


@dataclass(frozen=True)
class DiscardPlan:
    """A stored draft to be deleted for good."""

    draft: Draft
    removal: RemovalPlan


# ############################################################################
# Reading one back
# ############################################################################


# ----------------------------------------------------------------------------
def find_drafts_folder(session: Session, config: Config) -> str:
    """The folder drafts are kept in: the one the server marks, else the one
    ``drafts_folder`` names, else one with a name the provider documents for
    it. Read-only. Refused, coded ``no_drafts_folder``, where there is none
    that can hold mail; none is created."""
    listing = session.transport.list_folders()
    roles = folder_roles(session, config, listing)
    named = [name for name, role in roles.items() if role == DRAFTS_ROLE]

    for folder in named:
        if listing.holds_mail(folder):
            return folder

    if not named:
        why = (
            "the server marks no folder as the one for drafts, and the "
            "drafts_folder setting names none"
        )

    else:
        hint = case_variant_hint(listing.case_variants(named[0]))
        why = (
            f"the folder for drafts, {named[0]!r}, does not exist or cannot "
            f"hold mail. {hint}"
        ).rstrip(". ")

    raise MailctlError(
        f"{why}. Set drafts_folder to the folder drafts are kept in.",
        code="no_drafts_folder",
        fields={"setting": "drafts_folder", "operation": "folder list"},
    )


# ----------------------------------------------------------------------------
def read_draft(
    session: Session, config: Config, uid: int, uidvalidity: int | None = None
) -> Draft:
    """Read draft ``uid`` back into its fields, whichever program wrote it.

    Read-only: nothing is marked read. Refused as ``read_message`` refuses a
    UID. What cannot be read back is in ``losses``, never a refusal.
    """
    require_capability(session, "send")
    check_uid(uid)
    require_pinnable(session, uidvalidity)

    folder = find_drafts_folder(session, config)
    draft, noted = parse_draft(read_message(session, folder, uid, uidvalidity))

    return replace(
        draft, answers=_find_original(session, noted, draft.in_reply_to)
    )


# ----------------------------------------------------------------------------
def parse_draft(content: MessageContent) -> tuple[Draft, Original | None]:
    """``content`` as a draft, and the message it says it answers, which has
    not been looked for. Offline, and never raises on what it holds."""
    raw = raw_headers(content.source)
    unreadable: list[tuple[str, str]] = []

    def addresses(field: str) -> tuple[Address, ...]:
        found: list[Address] = []

        for value in raw.get(field, ()):
            readable, bad = read_addresses(value)
            found += readable
            unreadable.extend((field, entry) for entry in bad)

        return tuple(found)

    senders = addresses("from")

    if len(senders) > 1:
        unreadable += [("from", str(sender)) for sender in senders]

    to, cc, bcc = addresses("to"), addresses("cc"), addresses("bcc")
    subject = one_line(content.header("Subject"))
    headers, unread, left_out = _read_added(content, raw)
    unreadable += unread

    def ids(field: str) -> list[str]:
        return [
            found
            for value in raw.get(field, ())
            for found in MESSAGE_ID.findall(value)
        ]

    # Decoding puts this where a byte was no character in the charset named.
    shown = (subject, content.body, *map(str, (*senders, *to, *cc, *bcc)))

    draft = Draft(
        folder=content.folder,
        uid=content.uid,
        uidvalidity=content.uidvalidity,
        sender=senders[0] if len(senders) == 1 else None,
        to=to,
        cc=cc,
        bcc=bcc,
        subject=subject,
        body=body_text(content.body) if content.body else "",
        headers=headers,
        message_id="".join(ids("message-id")[:1]),
        in_reply_to="".join(ids("in-reply-to")[:1]),
        references=tuple(dict.fromkeys(ids("references"))),
        answers=None,
        losses=Losses(
            unreadable=tuple(unreadable),
            attachments=tuple(content.attachments),
            formatting=content.body_from_html or _has_other_forms(content),
            characters=any("\ufffd" in text for text in shown),
            headers=left_out,
        ),
    )

    return draft, _read_answers(raw.get(ANSWERS_NOTE.lower(), ()))


# ----------------------------------------------------------------------------
def _has_other_forms(content: MessageContent) -> bool:
    """Whether the text is there in another form too, such as HTML, of which
    only the plain one is read."""
    return any(
        part.get_content_type() == "multipart/alternative"
        and part.is_multipart()
        and len(part.get_payload()) > 1
        for part in email.message_from_bytes(content.source).walk()
    )


# ----------------------------------------------------------------------------
def _read_added(
    content: MessageContent, raw: dict[str, list[str]]
) -> tuple[
    tuple[AddedHeader, ...], tuple[tuple[str, str], ...], tuple[str, ...]
]:
    """The headers its user added to a draft; any Reply-To that cannot be
    read; and the names of the headers not carried over.

    mailctl notes which its user added. Of another program's, only Reply-To
    is taken: the rest may be that program's own notes, and would be sent.
    """
    names = " ".join(raw.get(ADDED_NOTE.lower(), ["Reply-To"])).split()
    waiting = {name: list(values) for name, values in raw.items()}
    added: list[AddedHeader] = []

    for name in names:
        known = name.lower()
        values = waiting.get(known)

        # A message has one Reply-To; any other is left for below.
        if not values or (
            known == "reply-to"
            and any(header.name.lower() == known for header in added)
        ):
            continue

        # An address list is decoded name by name, or a name that decodes to
        # a comma would add an address.
        text = (
            values[0]
            if known == "reply-to"
            else decode_header_value(values[0])
        )

        try:
            added += read_headers([f"{name}={text}"])
            values.pop(0)

        except MailctlError:
            continue

    unreadable = tuple(
        ("reply-to", one_line(decode_header_value(value)))
        for value in waiting.get("reply-to", ())
    )

    ours = tuple(family.lower() for family in RESERVED_FAMILIES)
    left_out = dict.fromkeys(
        name
        for name, _ in content.headers
        if waiting.get(name.lower())
        and name.lower() not in RESERVED_HEADERS
        and not name.lower().startswith(ours)
        and name.lower() != "reply-to"
    )

    return tuple(added), unreadable, tuple(left_out)


# ----------------------------------------------------------------------------
def _read_answers(values: Sequence[str]) -> Original | None:
    """The message a draft's note says it answers, if it is a note mailctl
    could have written."""
    parts = values[0].split(" ") if values else []

    if len(parts) != 3 or not all(
        part.isascii() and part.isdigit() and len(part) <= 10
        for part in parts[:2]
    ):
        return None

    validity, uid = map(int, parts[:2])

    return Original(unquote(parts[2]), uid, validity or None) if uid else None


# ----------------------------------------------------------------------------
def _find_original(
    session: Session, noted: Original | None, in_reply_to: str
) -> Original | None:
    """``noted``, where the server still has it there and its Message-ID is
    ``in_reply_to``; otherwise None, since another message would be marked
    as answered."""
    if noted is None or not in_reply_to:
        return None

    # The note may have been written by anybody, so only a folder the server
    # itself lists is opened.
    if noted.folder not in session.transport.list_folders().folders:
        return None

    try:
        headers = read_pinned(
            session,
            noted.folder,
            noted.uid,
            noted.uidvalidity,
            lambda: session.transport.message_headers(noted.folder, noted.uid),
        )
        check_uidvalidity(session, noted.folder, noted.uidvalidity)

    except MailctlError:
        if MAIL not in session.opened:
            raise

        return None

    return noted if message_id(headers) == in_reply_to else None


# ############################################################################
# Saving
# ############################################################################


# ----------------------------------------------------------------------------
def plan_save(
    session: Session,
    config: Config,
    *,
    text: str | None = None,
    to: Sequence[str] | None = None,
    cc: Sequence[str] | None = None,
    bcc: Sequence[str] | None = None,
    subject: str | None = None,
    headers: Sequence[str] | None = None,
    sender: str | None = None,
    replaces: int | None = None,
    answers: int | None = None,
    folder: str = "",
    uidvalidity: int | None = None,
) -> SavePlan:
    """Plan saving a draft. Read-only.

    Each field is as ``plan_new_message`` takes it, except that any may be
    missing: a draft may lack text, a subject, or anybody to go to, but not
    all three. ``replaces`` is the UID of an earlier draft to save over, whose
    fields stand in for each one not given. ``answers`` is the UID in
    ``folder`` of the message this is a reply to, whose sender and subject
    do; the text is saved as given, with nothing quoted. Only one of the two
    is given, and ``uidvalidity`` is for it.
    """
    require_capability(session, "send")

    given = None if sender is None else read_sender(sender)
    to_read, cc_read, bcc_read = given_recipients(
        to or (), cc or (), bcc or ()
    )
    added = read_headers(headers or ())
    body = body_text(text) if text else ""

    earlier: Draft | None = None

    if replaces is not None:
        earlier = read_draft(session, config, replaces, uidvalidity)
        where = earlier.folder
        message = replace(
            build_message(
                given or earlier.sender or _own(session, config),
                earlier.to if to is None else to_read,
                cc=earlier.cc if cc is None else cc_read,
                bcc=earlier.bcc if bcc is None else bcc_read,
                subject=earlier.subject if subject is None else subject,
                text=earlier.body if text is None else body,
                headers=earlier.headers if headers is None else added,
            ),
            in_reply_to=earlier.in_reply_to,
            references=earlier.references,
            answers=earlier.answers,
        )

        if earlier.message_id:
            message = replace(message, message_id=earlier.message_id)

    elif answers is not None:
        where = find_drafts_folder(session, config)
        parts = read_reply_parts(
            read_message(session, folder, answers, uidvalidity)
        )
        message = build_reply(
            parts,
            given or _own(session, config),
            to=None if to is None else to_read,
            cc=cc_read,
            bcc=bcc_read,
            text=body,
            quote=False,
            headers=added,
        )

        if subject is not None:
            message = replace(message, subject=one_line(subject))

    else:
        where = find_drafts_folder(session, config)
        message = build_message(
            given or _own(session, config),
            to_read,
            cc=cc_read,
            bcc=bcc_read,
            subject=subject or "",
            text=body,
            headers=added,
        )

    if not (message.body.strip() or message.subject or message.recipients):
        raise MailctlError(
            "the draft has no text, no subject, and nobody to go to, so there "
            "is nothing to save",
            code="draft_empty",
        )

    return SavePlan(
        where,
        message,
        message.draft_bytes(_notes(message)),
        None if earlier is None else _plan_removal(session, earlier),
        Losses() if earlier is None else earlier.losses,
    )


# ----------------------------------------------------------------------------
def _own(session: Session, config: Config) -> Address:
    return own_sender(send_as_addresses(session, config))


# ----------------------------------------------------------------------------
def _notes(message: OutgoingMessage) -> list[tuple[str, str]]:
    """What mailctl writes in a draft for itself, to read it back by. The
    first is there even with no header to name, and then reads ``none``,
    since without it another program is taken to have written the draft."""
    names = " ".join(header.name for header in message.headers)
    notes = [(ADDED_NOTE, names or "none")]

    if original := message.answers:
        notes.append(
            (
                ANSWERS_NOTE,
                f"{original.uidvalidity or 0} {original.uid} "
                f"{quote(original.folder, safe='')}",
            )
        )

    return notes


# ----------------------------------------------------------------------------
def execute_save(session: Session, plan: SavePlan) -> SaveResult:
    """Save an approved plan: put the draft in its folder, find it there,
    and only then remove the copy it replaces.

    An error raised here means the earlier copy was not touched, and says
    whether the new one may be there. Once the new one is found, a failure
    to remove the earlier is in the result.
    """
    earlier = plan.replaces

    if earlier is not None:
        recheck_uidvalidity(session, earlier.folder, earlier.uidvalidity)

    try:
        session.transport.append_message(
            plan.folder, plan.source, [DRAFT, SEEN]
        )

    except MailctlError as exc:
        raise _save_failed(exc, earlier) from exc

    try:
        uid = _find_saved(session, plan)
        validity = check_uidvalidity(session, plan.folder, None)

    except MailctlError as exc:
        raise _unconfirmed(plan, exc) from exc

    if uid is None:
        raise _unconfirmed(plan)

    return SaveResult(
        plan.folder,
        uid,
        validity,
        None
        if earlier is None
        else _try_remove(session, earlier, "the draft was saved"),
    )


# ----------------------------------------------------------------------------
def _still_there(earlier: RemovalPlan | None) -> str:
    if earlier is None:
        return ""

    return f" The earlier copy, message {earlier.uid}, was left as it was."


# ----------------------------------------------------------------------------
def _save_failed(
    exc: MailctlError, earlier: RemovalPlan | None
) -> MailctlError:
    """``exc``, met putting the draft in its folder, saying what is there."""
    return MailctlError(
        f"{str(exc).rstrip('.')}.{_still_there(earlier)}",
        code=exc.code,
        fields=exc.fields,
    )


# ----------------------------------------------------------------------------
def _unconfirmed(
    plan: SavePlan, exc: MailctlError | None = None
) -> MailctlError:
    """The server took the draft, and it was not seen in the folder."""
    why = f" -- {str(exc).rstrip('.')}" if exc else ""

    return MailctlError(
        f"the server accepted the draft, but mailctl could not find it in "
        f"{plan.folder!r} afterwards, so look there before saving it "
        f"again{why}.{_still_there(plan.replaces)}",
        code="draft_unconfirmed",
        fields={"folder": plan.folder},
    )


# ----------------------------------------------------------------------------
def _find_saved(session: Session, plan: SavePlan) -> int | None:
    """The UID the saved draft has, or None where it is not in the folder.

    By its exact bytes, since an earlier copy has the same Message-ID, and
    one is about to be removed on the strength of this.
    """
    earlier = None if plan.replaces is None else plan.replaces.uid

    for uid in reversed(
        _holding(session, plan.folder, plan.message.message_id)
    ):
        if uid == earlier:
            continue

        found = session.transport.message_source(plan.folder, uid)

        if found is not None and found[0] == plan.source:
            return uid

    return None


# ----------------------------------------------------------------------------
def _holding(session: Session, folder: str, ident: str) -> list[int]:
    """The UIDs in ``folder``, in order, of each message whose Message-ID is
    ``ident``. The host's search only narrows them, so each is checked."""
    transport = session.transport
    uids = transport.search(
        folder, Criteria(terms=[Term("Message-ID", ident)])
    )

    return sorted(
        item.summary.uid
        for item in (transport.fetch_headers(uids, folder) if uids else [])
        if message_id(item.headers) == ident
    )


# ############################################################################
# Removing
# ############################################################################


# ----------------------------------------------------------------------------
def _plan_removal(session: Session, draft: Draft) -> RemovalPlan:
    """Whether a draft can go once it is saved again or sent."""
    reason = ""

    if draft.losses.any:
        reason = HOLDS_MORE

    elif not _can_remove(session):
        reason = REMOVE_UNSUPPORTED

    return RemovalPlan(draft.folder, draft.uid, draft.uidvalidity, reason)


# ----------------------------------------------------------------------------
def _can_remove(session: Session) -> bool:
    return session.dialect.removes_one_message(
        session.transport.mail_capabilities()
    )


# ----------------------------------------------------------------------------
def _remove(session: Session, plan: RemovalPlan) -> None:
    """Remove the one message, and check that it is gone."""
    session.transport.remove_message(plan.folder, plan.uid, plan.uidvalidity)

    try:
        left = session.transport.message_flags(plan.folder, plan.uid)

    except MailctlError as exc:
        raise MailctlError(
            f"the server accepted the removal of message {plan.uid} from "
            f"{plan.folder!r}, but mailctl could not check that it is gone "
            f"-- {exc}",
            code="remove_unconfirmed",
            fields={"folder": plan.folder, "uid": plan.uid},
        ) from exc

    if left is not None:
        raise MailctlError(
            f"the server accepted the removal of message {plan.uid}, but it "
            f"is still in {plan.folder!r}",
            code="remove_not_kept",
            fields={"folder": plan.folder, "uid": plan.uid},
        )


# ----------------------------------------------------------------------------
def _try_remove(
    session: Session, plan: RemovalPlan, done: str
) -> RemovalResult:
    """Remove a draft after ``done``, which a failure must not hide: one of
    any kind is returned, and only an interrupt gets through."""
    if plan.reason:
        return RemovalResult(False, plan.reason)

    try:
        _remove(session, plan)

    except Exception as error:
        return _not_removed(plan, done, error)

    return RemovalResult(True)


# ----------------------------------------------------------------------------
def _not_removed(
    plan: RemovalPlan, done: str, error: BaseException
) -> RemovalResult:
    """The result where ``error`` was met removing a draft after ``done``."""
    what = f"message {plan.uid} in {plan.folder!r}"

    if not isinstance(error, MailctlError) or (
        error.code == "remove_unconfirmed"
    ):
        told = after_send(
            f"mailctl could not tell whether the stored draft, {what}, was "
            f"removed, so it may still be there",
            error,
            code="draft_removal_unconfirmed",
            done=done,
        )

        return RemovalResult(None, "draft_removal_unconfirmed", told)

    told = after_send(
        f"the stored draft, {what}, is still there",
        error,
        code="draft_not_removed",
        done=done,
    )

    return RemovalResult(False, "draft_not_removed", told)


# ############################################################################
# Sending
# ############################################################################


# ----------------------------------------------------------------------------
def plan_draft_send(
    session: Session, config: Config, uid: int, uidvalidity: int | None = None
) -> DraftSendPlan:
    """Plan sending draft ``uid`` as it is stored. Read-only.

    Refused where the message sent would lack something the draft holds,
    coded ``draft_incomplete``; where it has no text or nobody to go to, as
    a new message is; and where the sent folder has it already, coded
    ``draft_already_sent``.
    """
    draft = read_draft(session, config, uid, uidvalidity)
    where = {"folder": draft.folder, "uid": draft.uid}

    if draft.losses.unsendable:
        raise MailctlError(
            f"draft {draft.uid} holds {_describe(draft.losses)}, which "
            f"mailctl cannot send, so nothing was sent. Send it with the mail "
            f"program that wrote it.",
            code="draft_incomplete",
            fields=where,
        )

    if not draft.body.strip():
        raise MailctlError(
            f"draft {draft.uid} has no text", code="text_empty", fields=where
        )

    if not (draft.to or draft.cc or draft.bcc):
        raise MailctlError(
            f"draft {draft.uid} has nobody to go to",
            code="no_recipients",
            fields={"unreadable": (), **where},
        )

    account = send_as_addresses(session, config)
    address = draft.sender or own_sender(account)
    message = build_message(
        address,
        draft.to,
        cc=draft.cc,
        bcc=draft.bcc,
        subject=draft.subject,
        text=draft.body,
        headers=draft.headers,
    )
    message = replace(
        message,
        message_id=draft.message_id or message.message_id,
        in_reply_to=draft.in_reply_to,
        references=draft.references,
        answers=draft.answers,
    )
    send = plan_send(session, message, plan_copy(session, config))

    if draft.in_reply_to and draft.answers is None:
        send = replace(send, answered=AnsweredPlan(None, ORIGINAL_UNKNOWN))

    plan = DraftSendPlan(
        draft,
        message,
        FromChoice(send_as(session, config, address)),
        tuple(FromChoice(known) for known in account),
        send,
        _plan_removal(session, draft),
    )
    _refuse_sent(session, plan)

    return plan


# ----------------------------------------------------------------------------
def _describe(losses: Losses) -> str:
    """What makes a draft unsendable, quoting none of it."""
    found = []

    if losses.attachments:
        found.append("attached files")

    if losses.unreadable:
        found.append("addresses that cannot be read")

    if losses.characters:
        found.append("characters that cannot be read")

    return " and ".join(found)


# ----------------------------------------------------------------------------
def _refuse_sent(session: Session, plan: DraftSendPlan) -> None:
    """Refuse a draft that is in the sent folder already: it was sent, and
    could not be removed. A draft with no Message-ID cannot be looked for."""
    folder = plan.send.copy.folder

    if plan.send.copy.reason or not plan.draft.message_id:
        return

    if _holding(session, folder, plan.draft.message_id):
        raise MailctlError(
            f"draft {plan.draft.uid} was not sent, because {folder!r} holds a "
            f"copy of it, so it has been sent before",
            code="draft_already_sent",
            fields={"folder": plan.draft.folder, "uid": plan.draft.uid},
        )


# ----------------------------------------------------------------------------
def execute_draft_send(
    session: Session,
    plan: DraftSendPlan,
    on_sending: Callable[[], None] | None = None,
    on_accepted: Callable[[], None] | None = None,
) -> tuple[SendResult, RemovalResult]:
    """Send an approved plan, once, as ``execute_send`` does, then remove
    the stored draft.

    First the draft is looked for again, and refused where it is gone or has
    been sent since the plan was made: another plan of the same draft may
    have sent it. ``on_sending`` is called once that is done, just before the
    message goes, so an error raised before it means nothing was sent. A
    failure after the send raises nothing, and is in the results.
    """
    _recheck(session, plan.removal)
    _refuse_sent(session, plan)

    if on_sending is not None:
        on_sending()

    sent = execute_send(session, plan.send, on_accepted)
    login = _login_failure(sent)

    # Trying again could send a refused password again.
    if login is not None and not plan.removal.reason:
        return sent, _not_removed(plan.removal, "the message was sent", login)

    return sent, _try_remove(session, plan.removal, "the message was sent")


# ----------------------------------------------------------------------------
def _recheck(session: Session, plan: RemovalPlan) -> None:
    """Refuse a plan whose draft is no longer where it was read."""
    folder, uid = plan.folder, plan.uid
    recheck_uidvalidity(session, folder, plan.uidvalidity)
    read_pinned(
        session,
        folder,
        uid,
        plan.uidvalidity,
        lambda: session.transport.message_flags(folder, uid),
    )


# ----------------------------------------------------------------------------
def _login_failure(sent: SendResult) -> BaseException | None:
    """The failure to connect or log in that the copy or the mark met."""
    for error in (sent.copy.error, sent.answered.error):
        if error is not None and error.fields.get("met") in LOGIN_FAILURES:
            return error.__cause__ or error

    return None


# ############################################################################
# Discarding
# ############################################################################


# ----------------------------------------------------------------------------
def plan_discard(
    session: Session, config: Config, uid: int, uidvalidity: int | None = None
) -> DiscardPlan:
    """Plan deleting draft ``uid`` for good, whatever it holds. Read-only.
    Refused, coded ``remove_unsupported``, where the host cannot delete one
    message alone."""
    draft = read_draft(session, config, uid, uidvalidity)

    if not _can_remove(session):
        raise MailctlError(
            "the mail server cannot remove one message without also removing "
            "any other that is marked as deleted, so nothing was removed",
            code="remove_unsupported",
            fields={"folder": draft.folder, "uid": draft.uid},
        )

    return DiscardPlan(
        draft, RemovalPlan(draft.folder, draft.uid, draft.uidvalidity)
    )


# ----------------------------------------------------------------------------
def execute_discard(session: Session, plan: DiscardPlan) -> None:
    """Delete an approved plan's draft for good. A failure is raised."""
    _recheck(session, plan.removal)
    _remove(session, plan.removal)
