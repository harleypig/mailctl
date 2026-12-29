"""Planning a new message, one that answers no other, for any front-end.

:func:`plan_new_message` checks who it is from and to, and returns the
finished message with what sending it will do. It is read-only;
``send.execute_send`` carries out the plan's ``send``.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .. import MailctlError
from ..config import Config
from ..engine import Session
from .compose import (
    OutgoingMessage,
    body_text,
    build_message,
    read_recipients,
)
from .identities import (
    FromChoice,
    own_sender,
    read_sender,
    send_as,
    send_as_addresses,
)
from .rules import require_capability
from .send import SendPlan, plan_copy, plan_send


@dataclass(frozen=True)
class NewMessagePlan:
    """A new message ready to send, not yet sent.

    ``sender`` is who it is from. ``choices`` is every address it could be
    from that mailctl knows of: the mailbox's own, then the ``send_as``
    setting's. No header names any of them.
    """

    message: OutgoingMessage
    sender: FromChoice
    choices: tuple[FromChoice, ...]
    send: SendPlan


# ----------------------------------------------------------------------------
def plan_new_message(
    session: Session,
    config: Config,
    text: str,
    *,
    to: Sequence[str],
    subject: str,
    cc: Sequence[str] = (),
    sender: str | None = None,
) -> NewMessagePlan:
    """Plan a message saying ``text``.

    Each of ``to`` and ``cc`` is one address or several, as
    :func:`compose.read_recipients` takes them. It is from ``sender``, a bare
    address, where one is given, and otherwise from the mailbox's own;
    neither is refused for what the host documents of it, as for a reply.
    ``subject`` may be empty.

    Refused before anything is read where ``text`` is blank, an address
    cannot be read, or To names nobody. An error finding the folder for the
    copy is raised, as for a reply.
    """
    require_capability(session, "send")

    # As it is sent, so that what a front-end shows is what goes.
    text = body_text(text)

    if not text.strip():
        raise MailctlError("the message has no text", code="text_empty")

    given = None if sender is None else read_sender(sender)
    to_read, to_unreadable = read_recipients(to)
    cc_read, cc_unreadable = read_recipients(cc)

    if to_unreadable or cc_unreadable:
        raise _unreadable(to_unreadable, cc_unreadable)

    if not to_read:
        raise MailctlError(
            "the message has nobody in its To",
            code="no_recipients",
            fields={"unreadable": ()},
        )

    account = send_as_addresses(session, config)
    address = given or own_sender(account)
    message = build_message(
        address, to_read, cc=cc_read, subject=subject, text=text
    )

    return NewMessagePlan(
        message,
        FromChoice(send_as(session, config, address)),
        tuple(FromChoice(known) for known in account),
        plan_send(session, message, plan_copy(session, config)),
    )


# ----------------------------------------------------------------------------
def _unreadable(to: tuple[int, ...], cc: tuple[int, ...]) -> MailctlError:
    """The refusal naming each recipient that cannot be read by its place.

    By place and never quoted: it may be a password given to the wrong
    option.
    """
    places = [
        f"{field} address {place}"
        for field, found in (("To", to), ("Cc", cc))
        for place in found
    ]

    return MailctlError(
        f"cannot be read as an e-mail address: {', '.join(places)}",
        code="recipient_unreadable",
        fields={"to": to, "cc": cc},
    )
