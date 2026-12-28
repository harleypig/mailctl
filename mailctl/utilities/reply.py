"""Planning a reply to a message in a folder, for any front-end.

:func:`plan_reply` reads the original, works out who the reply is from and
to, and returns the finished message with what sending it will do. It is
read-only; ``send.execute_send`` carries out the plan's ``send``.
"""

from dataclasses import dataclass

from .. import MailctlError
from ..config import Config
from ..engine import Session
from .compose import ADDRESS, Address, OutgoingMessage, build_reply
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
    """

    original: MessageContent
    message: OutgoingMessage
    sender: FromChoice
    choices: tuple[FromChoice, ...]
    send: SendPlan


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
    with ``as_recipient``, from the address the original was sent to; and
    otherwise from the mailbox's own. An address is never refused for what
    the host documents of it: ``ReplyPlan.sender`` carries that, for a
    front-end to caution with.

    Refused before anything is read where ``text`` is blank or ``sender`` is
    no address. An error finding the folder for the copy is raised, so that
    a message never goes out with its copy silently given up.
    """
    require_capability(session, "send")

    if not text.strip():
        raise MailctlError(
            "the reply has no text, so there is nothing to send",
            code="text_empty",
        )

    if sender is not None and not ADDRESS.fullmatch(sender):
        raise MailctlError(
            f"{sender!r} is not a plain e-mail address, such as "
            f"sales@example.com",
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

    elif as_recipient and recipients:
        address = recipients[0].address

    elif not as_recipient and account and account[0].own:
        address = account[0].address

    else:
        raise MailctlError(
            "nothing says which address to reply from: the user setting is "
            "not a whole e-mail address"
            + (
                ", and no header says which address the message was sent to"
                if as_recipient
                else ""
            ),
            code="no_sender",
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
    )
