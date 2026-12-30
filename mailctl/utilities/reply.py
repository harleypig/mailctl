"""Planning a reply to a message in a folder, for any front-end.

:func:`start_reply` reads the original and says how a reply to it would
begin, before anything is written. :func:`plan_reply` takes the text and
returns the finished message with what sending it will do. Both are
read-only; ``send.execute_send`` carries out the plan's ``send``.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .. import MailctlError
from ..config import Config
from ..engine import Session
from .compose import (
    Address,
    OutgoingMessage,
    ReplyParts,
    body_text,
    build_reply,
    given_recipients,
    read_headers,
    read_reply_parts,
)
from .identities import (
    FromChoice,
    SendAs,
    own_sender,
    read_sender,
    send_as,
    send_as_addresses,
    sent_to,
)
from .messages import MessageContent, read_message
from .rules import require_capability
from .send import SendPlan, plan_copy, plan_send


@dataclass(frozen=True)
class ReplyStart:
    """How a reply to a message begins.

    ``choices`` is every address it could be from that mailctl knows of:
    those the original was sent to, the likeliest first, then the
    ``account``'s: the mailbox's own, then the ``send_as`` setting's.
    ``left_out`` is each other recipient a reply to all leaves out only
    because a header of the original names it as where that was sent. Its
    sender may have written that header, so a front-end says who they are.
    """

    parts: ReplyParts
    account: tuple[SendAs, ...]
    choices: tuple[FromChoice, ...]
    left_out: tuple[Address, ...]


@dataclass(frozen=True)
class ReplyPlan:
    """A reply ready to send, not yet sent.

    ``sender`` is who it is from, and ``choices`` is ``ReplyStart``'s.
    ``author`` is who the original's From names.
    ``reply_to_unreadable`` says the original asked for replies at an
    address that could not be read, so this one goes to its From.
    ``only_to_self`` says every recipient is the mailbox's own address or in
    the ``send_as`` setting. An address only a header of the original names
    does not count, since its sender may have written that header.
    ``left_out`` is as in ``ReplyStart``, for whom this reply goes to and is
    from; empty unless it is to all.
    """

    original: MessageContent
    message: OutgoingMessage
    sender: FromChoice
    choices: tuple[FromChoice, ...]
    send: SendPlan
    author: tuple[Address, ...]
    reply_to_unreadable: bool = False
    only_to_self: bool = False
    left_out: tuple[Address, ...] = ()


# ----------------------------------------------------------------------------
def start_reply(
    session: Session,
    config: Config,
    folder: str,
    uid: int,
    *,
    uidvalidity: int | None = None,
) -> ReplyStart:
    """How a reply to message ``uid`` of ``folder`` begins, before anything
    is written. Never refused for want of an address to send from, or of
    anybody to send to."""
    require_capability(session, "send")

    account = send_as_addresses(session, config)
    original = read_message(session, folder, uid, uidvalidity)
    choices = {
        found.address.key: FromChoice(
            send_as(session, config, found.address), found.header
        )
        for found in sent_to(session, config, original)
    }

    for known in account:
        choices.setdefault(known.address.key, FromChoice(known))

    parts = read_reply_parts(
        original,
        [choice.send_as.address.address for choice in choices.values()],
    )

    known_choices = tuple(choices.values())

    return ReplyStart(
        parts,
        account,
        known_choices,
        _left_out(parts, known_choices, parts.to),
    )


# ----------------------------------------------------------------------------
def plan_reply(
    session: Session,
    config: Config,
    folder: str,
    uid: int,
    text: str,
    *,
    uidvalidity: int | None = None,
    sender: str | None = None,
    as_recipient: bool = False,
    to_all: bool = False,
    to: Sequence[str] | None = None,
    cc: Sequence[str] | None = None,
    bcc: Sequence[str] = (),
    headers: Sequence[str] = (),
    quote: bool = True,
) -> ReplyPlan:
    """Plan a reply saying ``text`` to message ``uid`` of ``folder``.

    It is from ``sender``, a bare address, where one is given; otherwise,
    with ``as_recipient``, from the address a header says the original was
    sent to, and refused where none does, since falling back to the
    mailbox's own would write from an address the user did not ask for; and
    otherwise from the mailbox's own. An address is never refused for what
    the host documents of it: ``ReplyPlan.sender`` carries that, for a
    front-end to caution with.

    ``to`` and ``cc``, where given, take the place of whom the original
    would fill in, ``to_all`` included; each item is one address or several,
    as :func:`compose.read_recipients` takes them. ``bcc``, given the same
    way, only adds to them. Each of ``headers`` is one to add, as
    :func:`compose.read_headers` takes it. With ``quote`` false ``text`` is
    the whole body, and is refused as empty where it is only the quoted
    original.

    Refused before anything is read where ``text`` is blank, ``sender`` is
    no address, a recipient or a header given cannot be read, or neither
    ``to``, where given, nor ``bcc`` names anybody. Refused too where
    ``to`` is not given and the original names nobody to answer, whoever is
    in ``bcc``: the original would be marked as answered with nobody
    answered. An error finding the folder for the copy is raised, so that a
    message never goes out with its copy silently given up.
    """
    require_capability(session, "send")

    # As it is sent, so that what a front-end shows is what goes.
    text = body_text(text)

    if not text.strip():
        raise _text_empty()

    given = None if sender is None else read_sender(sender)
    to_read, cc_read, bcc_read = given_recipients(to or (), cc or (), bcc)
    added = read_headers(headers)

    if to is not None and not to_read and not bcc_read:
        raise MailctlError(
            "the reply has nobody in its To or Bcc",
            code="no_recipients",
            fields={"unreadable": ()},
        )

    start = start_reply(session, config, folder, uid, uidvalidity=uidvalidity)
    parts, choices = start.parts, start.choices

    if not quote and _same_lines(text, parts.quote):
        raise _text_empty()

    if given is not None:
        address = given

    elif as_recipient:
        # The addresses it was sent to come first.
        if not (choices and choices[0].header):
            raise MailctlError(
                "no header says which address the message was sent to",
                code="no_sender",
                fields={"as_recipient": True},
            )

        address = choices[0].send_as.address

    else:
        address = own_sender(start.account)

    message = build_reply(
        parts,
        address,
        to_all=to_all,
        to=None if to is None else to_read,
        cc=None if cc is None else cc_read,
        bcc=bcc_read,
        text=text,
        quote=quote,
        headers=added,
    )

    if to is None and not message.to and not message.cc:
        raise MailctlError(
            "the message has nobody to go to",
            code="no_recipients",
            fields={"unreadable": message.unreadable},
        )

    goes_to = {recipient.lower() for recipient in message.recipients}
    header = next(
        (
            choice.header
            for choice in choices
            if choice.send_as.address.key == address.key
        ),
        "",
    )

    return ReplyPlan(
        parts.original,
        message,
        # As it was typed, which may differ from the choice in case.
        FromChoice(send_as(session, config, address), header),
        choices,
        plan_send(session, message, plan_copy(session, config)),
        parts.author,
        reply_to_unreadable=parts.reply_to_unreadable and to is None,
        only_to_self=goes_to <= {known.address.key for known in start.account},
        left_out=tuple(
            person
            for person in _left_out(parts, choices, message.to)
            if to_all
            and cc is None
            and person.key not in {address.key, *goes_to}
        ),
    )


# ----------------------------------------------------------------------------
def _left_out(
    parts: ReplyParts,
    choices: tuple[FromChoice, ...],
    to: tuple[Address, ...],
) -> tuple[Address, ...]:
    """Whom a reply to all that goes to ``to`` leaves out only because a
    header of the original names them."""
    configured = {
        choice.send_as.address.key
        for choice in choices
        if choice.send_as.configured
    }
    _, ours = parts.others_beside(to)

    return tuple(item for item in ours if item.key not in configured)


# ----------------------------------------------------------------------------
def _same_lines(text: str, quote: str) -> bool:
    """Whether they differ only in how lines end and what is blank around
    them. A form's text box may also break a line at U+0085 or U+2028."""
    return (
        "\n".join(text.splitlines()).strip()
        == "\n".join(quote.splitlines()).strip()
    )


# ----------------------------------------------------------------------------
def _text_empty() -> MailctlError:
    return MailctlError("the reply has no text of its own", code="text_empty")
