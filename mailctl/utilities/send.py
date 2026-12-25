"""Sending a message: checked and shown first, then sent once.

:func:`plan_send` takes a finished message and is offline: it fixes who the
message goes from and to, and its exact bytes, and refuses one that could
not be sent. :func:`execute_send` hands those bytes to the server once. A
send that fails is never tried again here, or by the session: where the
answer was lost the message may have gone, and only a person can tell.

Building the message, and checking the addresses in it, is not done here.
"""

from dataclasses import dataclass
from typing import Protocol

from .. import MailctlError
from ..engine import Session
from .rules import require_capability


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
class SendPlan:
    """A message ready to send, not yet sent.

    ``sender`` is the address the server is told it comes from,
    ``recipients`` everyone it goes to, and ``source`` its exact bytes.
    ``unreadable`` is who it will not go to, for a front-end to show before
    asking: untrusted text, never sent.
    """

    sender: str
    recipients: tuple[str, ...]
    source: bytes
    unreadable: tuple[str, ...] = ()


@dataclass(frozen=True)
class SendResult:
    """A message the server took: who for, and its words on taking it,
    which often name the message in the server's own log."""

    recipients: tuple[str, ...]
    answer: str


# ----------------------------------------------------------------------------
def plan_send(session: Session, message: Message) -> SendPlan:
    """Work out what sending ``message`` would send, and to whom.

    Read-only and offline. Refused by a provider that does not declare
    ``send``, and for a message that goes to nobody.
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
    )


# ----------------------------------------------------------------------------
def execute_send(session: Session, plan: SendPlan) -> SendResult:
    """Send an approved plan, once. Each call sends the message again."""
    require_capability(session, "send")

    answer = session.transport.send_message(
        plan.sender, plan.recipients, plan.source
    )

    return SendResult(plan.recipients, answer)


# ----------------------------------------------------------------------------
def _envelope_sender(message: Message) -> str:
    """The address the server is told ``message`` comes from: its From.

    The one place that is decided. Whether the login may send as that
    address is the server's answer, never guessed here (#531 - send as an
    alias).
    """
    return message.sender.address
