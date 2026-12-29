"""Planning a reply to a message in a folder, for any front-end.

:func:`plan_reply` reads the original, works out who the reply is from and
to, and returns the finished message with what sending it will do. It is
read-only; ``send.execute_send`` carries out the plan's ``send``.
"""

from dataclasses import dataclass

from .. import MailctlError
from ..config import Config
from ..engine import Session
from .compose import (
    ADDRESS,
    Address,
    OutgoingMessage,
    body_text,
    build_reply,
    raw_headers,
    read_addresses,
)
from .identities import SendAs, send_as, send_as_addresses, sent_to
from .messages import MessageContent, read_message
from .rules import require_capability
from .send import SendPlan, plan_copy, plan_send


@dataclass(frozen=True)
class FromChoice:
    """An address the reply could be from.

    ``header`` is the original's header that names it as the address the
    message was sent to, "" where none does.
    """

    send_as: SendAs
    header: str = ""


@dataclass(frozen=True)
class ReplyPlan:
    """A reply ready to send, not yet sent.

    ``sender`` is who it is from. ``choices`` is every address it could be
    from that mailctl knows of: those the original was sent to, the
    likeliest first, then the mailbox's own, then the ``send_as`` setting's.
    ``reply_to_unreadable`` says the original asked for replies at an
    address that could not be read, so this one goes to its From.
    """

    original: MessageContent
    message: OutgoingMessage
    sender: FromChoice
    choices: tuple[FromChoice, ...]
    send: SendPlan
    reply_to_unreadable: bool = False

    # ------------------------------------------------------------------------
    @property
    def only_to_self(self) -> bool:
        """Whether every recipient is one of the account's own addresses."""
        own = {choice.send_as.address.key for choice in self.choices}

        return all(
            address.key in own
            for address in (*self.message.to, *self.message.cc)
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
) -> ReplyPlan:
    """Plan a reply saying ``text`` to message ``uid`` of ``folder``.

    It is from ``sender``, a bare address, where one is given; otherwise,
    with ``as_recipient``, from the address a header says the original was
    sent to, and refused where none does, since falling back to the
    mailbox's own would show an address the user meant to keep out; and
    otherwise from the mailbox's own. An address is never refused for what
    the host documents of it: ``ReplyPlan.sender`` carries that, for a
    front-end to caution with.

    Refused before anything is read where ``text`` is blank or ``sender`` is
    no address. An error finding the folder for the copy is raised, so that
    a message never goes out with its copy silently given up.
    """
    require_capability(session, "send")

    # As it is sent, so that what a front-end shows is what goes.
    text = body_text(text)

    if not text.strip():
        raise MailctlError(
            "the reply has no text of its own",
            code="text_empty",
        )

    if sender is not None and not ADDRESS.fullmatch(sender):
        raise MailctlError(
            # Not quoted: it may be a password given to the wrong option.
            "that is not a plain e-mail address, such as sales@example.com",
            code="address_invalid",
        )

    account = send_as_addresses(session, config)
    original = read_message(session, folder, uid, uidvalidity)
    recipients = sent_to(session, config, original)

    choices = {
        found.address.key: FromChoice(
            send_as(session, config, found.address), found.header
        )
        for found in recipients
    }

    for known in account:
        choices.setdefault(known.address.key, FromChoice(known))

    if sender is not None:
        address = Address(sender)

    elif as_recipient:
        if not (recipients and recipients[0].header):
            raise MailctlError(
                "no header says which address the message was sent to",
                code="no_sender",
                fields={"as_recipient": True},
            )

        address = recipients[0].address

    elif account and account[0].own:
        address = account[0].address

    else:
        raise MailctlError(
            "nothing says which address to reply from: the user setting is "
            "not a whole e-mail address",
            code="no_sender",
            fields={"as_recipient": False},
        )

    message = build_reply(
        original,
        address,
        to_all=to_all,
        own=[choice.send_as.address.address for choice in choices.values()],
        text=text,
    )

    known_as = choices.get(address.key)

    return ReplyPlan(
        original,
        message,
        # As it was typed, which may differ from the choice in case.
        FromChoice(
            send_as(session, config, address),
            known_as.header if known_as else "",
        ),
        tuple(choices.values()),
        plan_send(session, message, plan_copy(session, config)),
        _reply_to_unreadable(original),
    )


# ----------------------------------------------------------------------------
def _reply_to_unreadable(original: MessageContent) -> bool:
    """Whether ``original`` has a Reply-To and none of it can be read."""
    read = [
        read_addresses(value)
        for value in raw_headers(original.source).get("reply-to", ())
    ]

    return any(others for _, others in read) and not any(
        addresses for addresses, _ in read
    )
