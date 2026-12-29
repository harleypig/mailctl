"""The addresses mail may be sent from, and the one a message was sent to.

Offline, and it never rules an address out for what the host documents: that
is reported beside the address, as a caution at most. Only the server's
answer to a send says whether the login may use an address, and one server
was seen to take addresses that its host's documentation says it refuses
(#531 - send as an alias).
"""

from dataclasses import dataclass

from .. import MailctlError
from ..config import Config
from ..engine import Session
from ..providers.base import (
    NEEDS_HOST_SETTING,
    NOT_ALLOWED,
    OTHER_DOMAIN,
    OWN_ADDRESS,
    SAME_DOMAIN,
    SendAsTerms,
)
from .compose import ADDRESS, Address, raw_headers, read_addresses
from .messages import MessageContent

__all__ = [
    "NEEDS_HOST_SETTING",
    "NOT_ALLOWED",
    "FromChoice",
    "SendAs",
    "SentTo",
    "own_sender",
    "read_sender",
    "send_as",
    "send_as_addresses",
    "sent_to",
]


@dataclass(frozen=True)
class SendAs:
    """An address mail may be sent from.

    ``own`` is whether it is the mailbox's own. ``says`` is what the host
    documents of this login sending as it (``ALLOWED``,
    ``NEEDS_HOST_SETTING``, ``NOT_ALLOWED``, or ``UNDOCUMENTED``), and
    ``reference`` the page that says so, "" where none does. ``configured``
    is whether the user's own settings name it, as the login or in
    ``send_as``; one only a message names may be its sender's doing.
    """

    address: Address
    own: bool
    says: str
    reference: str
    configured: bool


@dataclass(frozen=True)
class FromChoice:
    """An address a message being written could be from.

    ``header`` is the header of the message it answers that names it as the
    address that one was sent to, "" where none does.
    """

    send_as: SendAs
    header: str = ""


@dataclass(frozen=True)
class SentTo:
    """An address a message was sent to.

    ``header`` is the header that names it, or "" where no header names an
    address and this is the mailbox's own. ``own`` is whether it is the
    mailbox's own, and so whether replying from it is an ordinary reply.
    """

    address: Address
    header: str
    own: bool


# ############################################################################
# The addresses the account may send as
# ############################################################################

# ICEBOX: 2026-12-28 (#535) -- read the account's aliases from the host
# (list forwarders, catch-all, mailboxes; discover send-as addresses).
# None of the protocols mailctl speaks lists them. MXroute's REST API covers
# forwarders and the catch-all, but takes an API key mailctl does not hold.
# Revisit if mailctl gains one, or a provider that can say.


# ----------------------------------------------------------------------------
def send_as_addresses(session: Session, config: Config) -> tuple[SendAs, ...]:
    """The mailbox's own address, then those the ``send_as`` setting names,
    in its order, each once.

    Where the ``user`` setting is not a whole address, the mailbox's own is
    left out.
    An entry that is not a bare address is refused.
    """
    found: dict[str, Address] = {}

    if own := _own_address(config):
        found[own.key] = own

    for entry in config.send_as:
        if not ADDRESS.fullmatch(entry):
            origin = config.sources.get("send_as")
            where = f" (from {origin.describe()})" if origin else ""

            raise MailctlError(
                f"send_as: {entry!r} is not a plain e-mail address, such as "
                f"sales@example.com{where}",
                code="setting_invalid",
                fields={"setting": "send_as"},
            )

        address = Address(entry)
        found.setdefault(address.key, address)

    return tuple(
        send_as(session, config, address) for address in found.values()
    )


# ----------------------------------------------------------------------------
def send_as(session: Session, config: Config, address: Address) -> SendAs:
    """What the host documents of sending as ``address``, which need not be
    one the account is known to have. Never refuses one."""
    own = _own_address(config)
    terms = SendAsTerms()

    if own is not None:
        terms = session.provider.send_as.get(_kind(own, address), terms)

    is_own = _same(own, address)

    return SendAs(
        address,
        is_own,
        terms.says,
        terms.reference,
        is_own or address.key in {entry.lower() for entry in config.send_as},
    )


# ----------------------------------------------------------------------------
def read_sender(text: str) -> Address:
    """The bare address a user gave to send from, refused where it is not
    one."""
    if not ADDRESS.fullmatch(text):
        raise MailctlError(
            # Not quoted: it may be a password given to the wrong option.
            "that is not a plain e-mail address, such as sales@example.com",
            code="address_invalid",
        )

    return Address(text)


# ----------------------------------------------------------------------------
def own_sender(account: tuple[SendAs, ...]) -> Address:
    """The mailbox's own address, from :func:`send_as_addresses`' answer, to
    send from; refused where it has none."""
    if not (account and account[0].own):
        raise MailctlError(
            "nothing says which address to send from: the user setting is "
            "not a whole e-mail address",
            code="no_sender",
            fields={"as_recipient": False},
        )

    return account[0].address


# ----------------------------------------------------------------------------
def _kind(own: Address, address: Address) -> str:
    """How ``address`` stands to the mailbox's own."""
    if _same(own, address):
        return OWN_ADDRESS

    if _domain(own) == _domain(address):
        return SAME_DOMAIN

    return OTHER_DOMAIN


# ----------------------------------------------------------------------------
def _domain(address: Address) -> str:
    return address.key.rpartition("@")[2]


# ----------------------------------------------------------------------------
def _same(own: Address | None, address: Address) -> bool:
    return own is not None and own.key == address.key


# ----------------------------------------------------------------------------
def _own_address(config: Config) -> Address | None:
    """The mailbox's own address: the login, where the login is a whole
    address."""
    return Address(config.user) if ADDRESS.fullmatch(config.user) else None


# ############################################################################
# The address a message was sent to
# ############################################################################


# ----------------------------------------------------------------------------
def sent_to(
    session: Session, config: Config, message: MessageContent
) -> tuple[SentTo, ...]:
    """The addresses ``message`` may have been sent to, the likeliest first.

    The first is the one to reply from as the recipient. There is another
    only where two of the host's headers disagree. A header that names
    several addresses, or one that cannot be read, does not say which it
    was, and is passed over. Where no header says, the result is the
    mailbox's own address, or empty where the ``user`` setting is not a whole
    address.
    """
    own = _own_address(config)
    found: dict[str, SentTo] = {}

    for header, text in session.dialect.delivery_headers(
        raw_headers(message.source)
    ):
        readable, unreadable = read_addresses(text)

        if len(readable) != 1 or unreadable:
            continue

        # Without any name: a stranger could have written it.
        address = Address(readable[0].address)
        found.setdefault(
            address.key, SentTo(address, header, _same(own, address))
        )

    if not found and own is not None:
        return (SentTo(own, "", True),)

    return tuple(found.values())
