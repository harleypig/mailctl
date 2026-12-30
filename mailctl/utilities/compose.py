"""Building a message to send, new or a reply to one read, for any front-end.

Offline. Nothing here sends a message or reads one from a server: a reply
is built from a ``MessageContent`` already read. Either is an
:class:`OutgoingMessage` whose fields a front-end lets its user edit
(``dataclasses.replace``) before the message is sent.

What the original holds is untrusted: its headers fill in the reply's
recipients and subject, so none of it may add a header or a recipient that
the original did not plainly name.
"""

import quopri
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from email.header import Header
from email.parser import BytesHeaderParser
from email.utils import (
    format_datetime,
    formataddr,
    make_msgid,
    parsedate_to_datetime,
)

from .. import MailctlError
from ..providers.base import decode_header_value
from .mail import unfold
from .messages import LONE_SURROGATES, MessageContent

# An address that can be written in a header and given to a mail server as
# it stands: ASCII, with no space, bracket, or control character outside a
# quoted local part, and nothing a reader would decode to something else.
# Repeated spaces are refused, since a header is written with single ones,
# and so is an address longer than RFC 5321 makes every server take.
ADDRESS = re.compile(
    r"(?!.*(?:=\?|  ))(?=.{1,254}\Z)"
    r"""(?:[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+|"(?:[ !#-\[\]-~]|\\[ -~])+")"""
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?|\[[0-9A-Za-z.:]+\])"
)

# The last <...> of an entry, and the name before it.
NAMED = re.compile(r"(.*)<([^<>]*)>\s*", re.DOTALL)

# An address with the older form of a name, a comment after it.
COMMENTED = re.compile(r"([^()]*)\((.*)\)\s*", re.DOTALL)

# A quote never closed runs to the end. Were it no match, the search would
# start again at each quote after it, and a long header would stall a reply.
# The second group is empty where it was never closed.
QUOTED_STRING = re.compile(r'"((?:[^"\\]|\\.?)*)("?)', re.DOTALL)

# A comment that holds no other.
COMMENT = re.compile(r"\([^()]*\)")

# Bounded so that no ID makes a header line longer than a server takes.
MESSAGE_ID = re.compile(r"<[!-;=?-~]{1,900}>")

REPLY_PREFIX = re.compile(r"(?:re\s*:\s*)+", re.IGNORECASE)

# A header's name, bounded so that a value always fits on the line after it.
HEADER_NAME = re.compile(r"[!-9;-~]{1,900}")

# What an added header's value may not hold. A tab is written as a space.
HEADER_CONTROLS = re.compile("[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]")

# The headers a user may not add, in lower case: those mailctl writes or has
# an option for, and those only a mail server on the way should write, which a
# reader or a provider's dialect may trust for that. A refusal names these, so
# the known ones of each reserved family are here too.
RESERVED_HEADERS = frozenset(
    {
        "arc-authentication-results",
        "arc-message-signature",
        "arc-seal",
        "authentication-results",
        "bcc",
        "cc",
        "content-description",
        "content-disposition",
        "content-id",
        "content-transfer-encoding",
        "content-type",
        "date",
        "delivered-to",
        "dkim-signature",
        "domainkey-signature",
        "envelope-to",
        "from",
        "in-reply-to",
        "message-id",
        "mime-version",
        "received",
        "received-spf",
        "references",
        "resent-bcc",
        "resent-cc",
        "resent-date",
        "resent-from",
        "resent-message-id",
        "resent-sender",
        "resent-to",
        "return-path",
        "sender",
        "subject",
        "to",
        "x-original-to",
    }
)

# Every other header that begins so is refused too.
# The last is mailctl's own, for what it keeps in a draft.
RESERVED_FAMILIES = ("ARC-", "Content-", "Resent-", "X-Mailctl-")

# Spacing, and what would end a header line or is no character at all.
SPACING = re.compile("[\x00-\x20\x7f-\x9f\u2028\u2029]+")

# Body text keeps its tabs and line breaks.
BODY_CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f]")

# The longest line RFC 5322 recommends, without its CRLF.
LINE_LENGTH = 78

# The longest line RFC 5322 allows, without its CRLF.
LINE_LIMIT = 998

# The longest encoded word written: one fits beside any header's name.
ENCODED_LENGTH = 60


# ############################################################################
# Addresses
# ############################################################################


@dataclass(frozen=True)
class Address:
    """One mail address, and the name shown with it, "" where none is.

    ``address`` is always one a header and a mail server can take, so
    build one from text through :func:`read_addresses`, which says what it
    could not read; anything else given here is a caller's mistake.
    """

    address: str
    name: str = ""

    # ------------------------------------------------------------------------
    def __post_init__(self):
        if not ADDRESS.fullmatch(self.address):
            raise MailctlError(
                "a mail address was used before it was checked",
                code="internal_error",
            )

    # ------------------------------------------------------------------------
    def __str__(self) -> str:
        """The address as a person writes it, its name undecorated by any
        encoding: ``Zoë Q <zoe@example.com>``."""
        name = one_line(self.name)

        if not name:
            return self.address

        if re.search(r'[()<>@,:;".\[\]\\]', name):
            name = '"' + re.sub(r'(["\\])', r"\\\1", name) + '"'

        return f"{name} <{self.address}>"

    # ------------------------------------------------------------------------
    @property
    def key(self) -> str:
        """What two spellings of one address share. The part before the @
        may differ by case in principle; in practice it is one mailbox."""
        return self.address.lower()


# ----------------------------------------------------------------------------
def read_addresses(
    text: str,
) -> tuple[tuple[Address, ...], tuple[str, ...]]:
    """The addresses in ``text``, and each entry that is not one mailctl
    can write to, as given.

    ``text`` is what a header holds or a user types: entries separated by
    commas or semicolons, each an address alone or after a name. A group
    is read as its members. An address outside ASCII is among the
    unreadable, since not every server can take one. Never raises.
    """
    readable = []
    unreadable = []

    for entry in _entries(text):
        address = _read_entry(entry)

        if address is None:
            unreadable.append(one_line(decode_header_value(entry)))

        else:
            readable.append(address)

    return tuple(readable), tuple(unreadable)


# ----------------------------------------------------------------------------
def read_recipients(
    values: Iterable[str],
) -> tuple[tuple[Address, ...], tuple[int, ...]]:
    """The addresses a user gave, and the place, counted from 1 across all
    of ``values``, of each that cannot be read. Never raises.

    Each value is one address or a list, as for :func:`read_addresses`, but
    nobody named in one is passed over in silence, since the user means every
    word. So these are unreadable too: an entry with nothing in it, as where
    a script's variable is unset; a group; and an entry that holds a second
    address, as where a comma was left out.
    """
    readable = []
    unreadable = []
    place = 0

    for value in values:
        for entry in _entries(value, typed=True):
            place += 1
            address = _read_entry(entry)

            if address is None or _holds_more(entry, address):
                unreadable.append(place)

            else:
                readable.append(address)

    return tuple(readable), tuple(unreadable)


# ----------------------------------------------------------------------------
def given_recipients(
    to: Iterable[str], cc: Iterable[str], bcc: Iterable[str]
) -> tuple[tuple[Address, ...], tuple[Address, ...], tuple[Address, ...]]:
    """The To, Cc and Bcc a user gave, as :func:`read_recipients` reads each;
    refused, naming the place of each that cannot be read.

    By place and never quoted: it may be a password given to the wrong
    option.
    """
    to_read, to_unreadable = read_recipients(to)
    cc_read, cc_unreadable = read_recipients(cc)
    bcc_read, bcc_unreadable = read_recipients(bcc)
    places = [
        f"{field} address {place}"
        for field, found in (
            ("To", to_unreadable),
            ("Cc", cc_unreadable),
            ("Bcc", bcc_unreadable),
        )
        for place in found
    ]

    if places:
        raise MailctlError(
            f"no e-mail address could be read at {', '.join(places)}",
            code="recipient_unreadable",
            fields={
                "to": to_unreadable,
                "cc": cc_unreadable,
                "bcc": bcc_unreadable,
            },
        )

    return to_read, cc_read, bcc_read


# ----------------------------------------------------------------------------
def _holds_more(entry: str, address: Address) -> bool:
    """Whether ``entry`` holds, outside quotes, an address besides
    ``address`` or a group's name. An address given as its own name is
    neither."""
    if address.name.lower() == address.key:
        return False

    outside = QUOTED_STRING.sub(
        lambda found: "" if found[2] else found[0], entry
    )
    name = COMMENT.sub("", outside).rpartition("<")[0]

    return outside.count("@") > 1 or ":" in name


# ----------------------------------------------------------------------------
def _entries(text: str, typed: bool = False) -> Iterator[str]:
    """Split an address list where a separator stands outside quotes,
    comments, and angle brackets. An entry with nothing in it, and a group's
    name, are left out, but not of a list a user ``typed``: there the first
    is an entry, and the second is left on the group's first member.

    The stdlib's parsers are not used: one bad entry costs them the whole
    list, what follows a semicolon is silently dropped, and both differ
    between Python versions. Encoded words are still encoded here, so a
    comma inside one separates nothing.
    """
    entry = ""
    quoted = escaped = angled = False
    comments = 0

    for char in text + ",":
        if escaped:
            escaped = False

        elif char == "\\" and (quoted or comments):
            escaped = True

        elif char == '"' and not comments:
            quoted = not quoted

        elif quoted:
            pass

        elif char == "(":
            comments += 1

        elif char == ")":
            comments = max(0, comments - 1)

        elif comments:
            pass

        elif char in "<>":
            angled = char == "<"

        elif angled:
            pass

        elif char in ",;":
            if typed or entry.strip():
                yield entry.strip()

            entry = ""

            continue

        # The end of a group's name, which names nobody.
        elif char == ":" and not typed:
            entry = ""

            continue

        entry += char

    # Something was never closed, so the final separator was taken for
    # part of it.
    if entry[:-1].strip():
        yield entry[:-1].strip()


# ----------------------------------------------------------------------------
def _read_entry(entry: str) -> Address | None:
    """One entry of a list as an address, or None where it is not one."""
    if match := NAMED.fullmatch(entry):
        name, address = match.groups()

    elif match := COMMENTED.fullmatch(entry):
        address, name = match.groups()

    else:
        name, address = "", entry

    address = address.strip()

    if not ADDRESS.fullmatch(address):
        return None

    name = QUOTED_STRING.sub(
        lambda found: re.sub(r"\\(.)", r"\1", found[1], flags=re.DOTALL),
        name,
    )

    return Address(address, one_line(decode_header_value(name.strip())))


# ----------------------------------------------------------------------------
def one_line(text: str) -> str:
    """``text`` as one line a header can hold: no line break or control
    character, single spaces, and nothing UTF-8 cannot encode."""
    return SPACING.sub(" ", LONE_SURROGATES.sub("\ufffd", text)).strip()


# ############################################################################
# Headers a user adds
# ############################################################################


@dataclass(frozen=True)
class AddedHeader:
    """A header a user added, from :func:`read_headers`: its ``value`` as a
    person reads it, and ``encoded`` as the message holds it."""

    name: str
    value: str
    encoded: str


# ----------------------------------------------------------------------------
def read_headers(values: Iterable[str]) -> tuple[AddedHeader, ...]:
    """The headers a user gave, each as ``NAME=VALUE``, in that order.

    Refused where one is not that, has a name no header can have, one in
    ``RESERVED_HEADERS`` or of ``RESERVED_FAMILIES``, or a value that is
    empty, only ``=``, or could end the header; and where Reply-To is given
    twice or holds an address that cannot be read.

    A refusal gives the header's place, counted from 1, and its name only
    where the whole of it is one mailctl knows: anything else may be a
    password given to the wrong option.
    """
    added: list[AddedHeader] = []

    for place, given in enumerate(values, 1):
        name, pair, value = given.partition("=")
        known = name.lower()

        if not pair:
            raise _header_refused(place, "is not NAME=VALUE")

        if not HEADER_NAME.fullmatch(name):
            raise _header_refused(place, "has a name no header can have")

        if known in RESERVED_HEADERS:
            raise _header_refused(
                place,
                f"is {name}, which only mailctl or a mail server may write",
                name,
            )

        for family in RESERVED_FAMILIES:
            if known.startswith(family.lower()):
                raise _header_refused(
                    place,
                    f"is a {family} header, which only mailctl or a mail "
                    f"server may write",
                )

        if HEADER_CONTROLS.search(value):
            raise _header_refused(
                place, "has a line break or a control character in its value"
            )

        shown = one_line(value)

        # A base64 password may end in several "=", the first taken as ours.
        if not shown.strip("= "):
            raise _header_refused(place, "has no value")

        if known == "reply-to":
            if any(header.name.lower() == known for header in added):
                raise _header_refused(place, "is a second Reply-To", name)

            addresses, unreadable = read_recipients([value])

            if unreadable:
                raise _header_refused(
                    place, "is a Reply-To with an unreadable address", name
                )

            addresses = _distinct(addresses)
            shown = ", ".join(map(str, addresses))
            encoded = _address_list(addresses)

        else:
            # Its reader may take no encoded word, so one that is not needed
            # is not used: a long link in List-Unsubscribe goes as it is.
            encoded = _encoded(shown, LINE_LIMIT - len(f"{name}: "))

        added.append(AddedHeader(name, shown, encoded))

    return tuple(added)


# ----------------------------------------------------------------------------
def _header_refused(place: int, why: str, name: str = "") -> MailctlError:
    return MailctlError(
        f"added header {place} {why}",
        code="added_header_invalid",
        fields={"place": place, **({"name": name} if name else {})},
    )


# ############################################################################
# The message
# ############################################################################


@dataclass(frozen=True)
class Original:
    """Which message a reply answers: its UID in ``folder``, valid under
    ``uidvalidity``, which is None where the host reports none."""

    folder: str
    uid: int
    uidvalidity: int | None = None


@dataclass(frozen=True)
class OutgoingMessage:
    """A plain-text message to be sent, as fields a front-end can show and
    change; :meth:`as_bytes` is what is sent, and :meth:`copy_bytes` what
    its sender keeps.

    ``bcc`` is who gets the message without being named in it. ``headers``
    is what a user added, in order.

    ``message_id`` and ``date`` are fixed when it is built, so the message
    reviewed, sent, and kept in Sent is the same one. ``in_reply_to``
    and ``references`` are message IDs with their angle brackets.

    ``to`` may be empty, where the original names nobody who can be written
    to; whatever sends the message refuses one with no
    ``recipients``. ``unreadable`` is each recipient of the original that
    was left out because its address could not be read, for a front-end to
    show; it is never sent, and is untrusted text. ``unreadable_in`` says,
    in the same order, whether each would have been in ``to`` or ``cc``.

    ``answers`` is the message this one replies to, to be marked as
    answered once this one is sent; None where it is no reply, or the
    original was not read from a folder. It is never sent.
    """

    sender: Address
    to: tuple[Address, ...]
    subject: str
    body: str
    message_id: str
    date: datetime
    cc: tuple[Address, ...] = ()
    in_reply_to: str = ""
    references: tuple[str, ...] = ()
    unreadable: tuple[str, ...] = ()
    unreadable_in: tuple[str, ...] = ()
    answers: Original | None = None
    bcc: tuple[Address, ...] = ()
    headers: tuple[AddedHeader, ...] = ()

    # ------------------------------------------------------------------------
    @property
    def recipients(self) -> tuple[str, ...]:
        """Every address the message goes to, each once."""
        return tuple(
            address.address
            for address in _distinct((*self.to, *self.cc, *self.bcc))
        )

    # ------------------------------------------------------------------------
    def as_bytes(self) -> bytes:
        """The message as RFC 5322 bytes, ASCII throughout, with CRLF line
        endings. The same bytes every time. No header names whom ``bcc``
        does."""
        return self._written()

    # ------------------------------------------------------------------------
    def copy_bytes(self) -> bytes:
        """The message as its sender keeps it: :meth:`as_bytes`, with a Bcc
        header where there is anyone in ``bcc``. Never to be sent."""
        return self._written(self.bcc)

    # ------------------------------------------------------------------------
    def draft_bytes(self, notes: Iterable[tuple[str, str]] = ()) -> bytes:
        """The message as a draft holds it: :meth:`copy_bytes`, with
        ``notes``, headers mailctl writes for itself. Never to be sent."""
        return self._written(self.bcc, notes)

    # ------------------------------------------------------------------------
    def _written(
        self,
        bcc: tuple[Address, ...] = (),
        notes: Iterable[tuple[str, str]] = (),
    ) -> bytes:
        fields = (
            ("From", _address_list([self.sender])),
            ("To", _address_list(self.to)),
            ("Cc", _address_list(self.cc)),
            ("Bcc", _address_list(bcc)),
            ("Subject", _encoded(one_line(self.subject))),
            ("Date", format_datetime(self.date)),
            ("Message-ID", self.message_id),
            ("In-Reply-To", self.in_reply_to),
            ("References", " ".join(self.references)),
            *((header.name, header.encoded) for header in self.headers),
            *notes,
            ("MIME-Version", "1.0"),
            ("Content-Type", 'text/plain; charset="utf-8"'),
            ("Content-Transfer-Encoding", "quoted-printable"),
        )
        head = "".join(_field(name, value) for name, value in fields if value)

        # Quoted-printable, so no server needs 8BITMIME, no line is too
        # long to send, and the source stays readable.
        body = quopri.encodestring(body_text(self.body).encode())

        return (head.encode("ascii") + b"\n" + body).replace(b"\n", b"\r\n")


# ----------------------------------------------------------------------------
def _field(name: str, value: str) -> str:
    """One header, folded at its spaces.

    Never folded straight after its name: some readers take that for an
    empty header, or keep the space, and the stdlib writes a long message
    ID that way.
    """
    lines = []
    line = f"{name}:"

    for word in one_line(value).split(" "):
        if len(line) + 1 + len(word) > LINE_LENGTH and line != f"{name}:":
            lines.append(line)
            line = ""

        line += f" {word}"

    return "\n".join([*lines, line]) + "\n"


# ----------------------------------------------------------------------------
def _address_list(addresses: Iterable[Address]) -> str:
    """An address list as an ASCII header value.

    A name is encoded apart from its address and from the commas between
    them; some Python versions, left to fold a list themselves, encode a
    comma along with a name and so merge two recipients.
    """
    written = []

    for address in addresses:
        name = one_line(address.name)
        encoded = _encoded(name)

        written.append(
            formataddr((name, address.address))
            if encoded == name
            else f"{encoded} <{address.address}>"
        )

    return ", ".join(written)


# ----------------------------------------------------------------------------
def _encoded(text: str, longest: int = LINE_LENGTH) -> str:
    """``text`` as RFC 2047 encoded words where a header needs them: it is
    not ASCII, would itself be read as an encoded word, or has a word over
    ``longest``, too long for a line, which only encoding can split."""
    too_long = any(len(word) > longest for word in text.split(" "))

    if text.isascii() and "=?" not in text and not too_long:
        return text

    return " ".join(
        Header(text, "utf-8", maxlinelen=ENCODED_LENGTH).encode().split()
    )


# ----------------------------------------------------------------------------
def body_text(text: str) -> str:
    """Body text with one kind of line ending, always ending in one, and
    nothing a text part cannot hold."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = BODY_CONTROLS.sub("", LONE_SURROGATES.sub("\ufffd", text))

    return text if text.endswith("\n") else text + "\n"


# ----------------------------------------------------------------------------
def build_message(
    sender: Address,
    to: Iterable[Address],
    *,
    cc: Iterable[Address] = (),
    bcc: Iterable[Address] = (),
    subject: str = "",
    text: str = "",
    headers: tuple[AddedHeader, ...] = (),
    now: datetime | None = None,
) -> OutgoingMessage:
    """A new message, ready to edit or send. Each recipient is in it once,
    in the first of To, Cc and Bcc it was given for. ``now`` is its date,
    the current time unless given."""
    to = _distinct(to)
    cc = _besides(cc, to)

    return OutgoingMessage(
        sender=sender,
        to=to,
        cc=cc,
        bcc=_besides(bcc, (*to, *cc)),
        subject=one_line(subject),
        body=text,
        headers=headers,
        message_id=_new_message_id(sender),
        date=now or datetime.now().astimezone(),
    )


# ----------------------------------------------------------------------------
def _new_message_id(sender: Address) -> str:
    """An ID in the sender's domain, since the default is this machine's
    name."""
    return make_msgid(domain=sender.address.rpartition("@")[2])


# ############################################################################
# Replying
# ############################################################################


@dataclass(frozen=True)
class ReplyParts:
    """What a message read gives a reply to it, whatever the reply says.

    ``author`` is who its From names. ``to`` is its Reply-To, or its From
    where there is no Reply-To. ``recipients`` is everyone in its To and Cc,
    and ``own`` the account's addresses, in lower case.

    ``unreadable`` is each entry of the headers ``to`` came from that could
    not be read, and ``others_unreadable`` the same for ``others``; both are
    untrusted text. ``reply_to_unreadable`` says it asked for replies at an
    address that could not be read, so ``to`` is its From. ``quote`` is the
    original under a line saying who wrote it and when, "" where it has no
    text.
    """

    original: MessageContent
    author: tuple[Address, ...]
    to: tuple[Address, ...]
    recipients: tuple[Address, ...]
    own: frozenset[str]
    unreadable: tuple[str, ...]
    others_unreadable: tuple[str, ...]
    reply_to_unreadable: bool
    subject: str
    quote: str

    # ------------------------------------------------------------------------
    @property
    def others(self) -> tuple[Address, ...]:
        """Whom a reply to all that goes to ``to`` adds in Cc."""
        return self.others_beside(self.to)[0]

    # ------------------------------------------------------------------------
    def others_beside(
        self, to: Iterable[Address]
    ) -> tuple[tuple[Address, ...], tuple[Address, ...]]:
        """The recipients a reply to all that goes to ``to`` adds in Cc, and
        those it leaves out as the account's own."""
        in_to = {address.key for address in to}
        rest = [item for item in self.recipients if item.key not in in_to]

        return (
            tuple(item for item in rest if item.key not in self.own),
            tuple(item for item in rest if item.key in self.own),
        )


# ----------------------------------------------------------------------------
def read_reply_parts(
    original: MessageContent, own: Collection[str] = ()
) -> ReplyParts:
    """What ``original`` gives a reply to it. ``own`` is the account's
    addresses, compared without regard to case. Never raises on what the
    original holds."""
    headers = raw_headers(original.source)

    def addresses(
        *names: str,
    ) -> tuple[tuple[Address, ...], tuple[str, ...]]:
        read = [
            read_addresses(value)
            for name in names
            for value in headers.get(name, ())
        ]

        return (
            _distinct(address for found, _ in read for address in found),
            tuple(dict.fromkeys(entry for _, bad in read for entry in bad)),
        )

    author, author_unreadable = addresses("from")
    asked, unreadable = addresses("reply-to")
    reply_to_unreadable = bool(unreadable) and not asked
    recipients, others_unreadable = addresses("to", "cc")
    to = asked or author

    if not asked:
        unreadable = tuple(dict.fromkeys((*unreadable, *author_unreadable)))

    return ReplyParts(
        original,
        author,
        to,
        recipients,
        frozenset(address.lower() for address in own),
        unreadable,
        others_unreadable,
        reply_to_unreadable,
        _reply_subject(original.header("Subject")),
        _quote(original, author),
    )


# ----------------------------------------------------------------------------
def build_reply(
    parts: ReplyParts,
    sender: Address,
    *,
    to_all: bool = False,
    to: Iterable[Address] | None = None,
    cc: Iterable[Address] | None = None,
    bcc: Iterable[Address] = (),
    text: str = "",
    quote: bool = True,
    headers: tuple[AddedHeader, ...] = (),
    now: datetime | None = None,
) -> OutgoingMessage:
    """A reply from ``sender`` to the message ``parts`` was read from, ready
    to edit or send.

    It goes to ``parts.to``; with ``to_all``, everyone else the original was
    sent to is in Cc, less ``sender`` and the account's own addresses.
    ``to`` and ``cc``, where given, each take the place of what would be
    filled in, and are never left out, even an address of the account's own;
    someone in both is in To. ``bcc`` adds whoever is in neither.

    ``text`` is placed above the quoted original, or is the whole body where
    ``quote`` is false. ``now`` is the reply's date, the current time unless
    given.
    """
    original = parts.original
    unreadable: dict[str, str] = {}

    if to is None:
        to = parts.to
        unreadable |= dict.fromkeys(parts.unreadable, "to")

    to = _distinct(to)

    if cc is None:
        cc = ()

        if to_all:
            others, _ = parts.others_beside(to)
            cc = [item for item in others if item.key != sender.key]

            for entry in parts.others_unreadable:
                unreadable.setdefault(entry, "cc")

    cc = _besides(cc, to)
    in_reply_to, references = _thread(original)

    return OutgoingMessage(
        sender=sender,
        to=to,
        cc=cc,
        bcc=_besides(bcc, (*to, *cc)),
        subject=parts.subject,
        body=(
            "\n".join([text.rstrip("\n"), "", parts.quote])
            if quote and parts.quote
            else text
        ),
        message_id=_new_message_id(sender),
        date=now or datetime.now().astimezone(),
        in_reply_to=in_reply_to,
        references=references,
        headers=headers,
        unreadable=tuple(unreadable),
        unreadable_in=tuple(unreadable.values()),
        # A message parsed from bytes alone has no UID.
        answers=(
            Original(original.folder, original.uid, original.uidvalidity)
            if original.uid
            else None
        ),
    )


# ----------------------------------------------------------------------------
def raw_headers(source: bytes) -> dict[str, list[str]]:
    """Every header of a message, by lower-case name, unfolded and still
    encoded, each one's values in the order they stand.

    ``MessageContent.headers`` are decoded, and a name that decodes to
    ``a, eve@example.net`` would there read as a second recipient.
    """
    headers: dict[str, list[str]] = {}

    for name, value in BytesHeaderParser().parsebytes(source).raw_items():
        # Bytes outside ASCII arrive as surrogates, and are usually UTF-8.
        text = str(value).encode("ascii", "surrogateescape")
        headers.setdefault(name.lower(), []).append(
            unfold(text.decode("utf-8", "replace"))
        )

    return headers


# ----------------------------------------------------------------------------
def _distinct(addresses: Iterable[Address]) -> tuple[Address, ...]:
    """Each address once, as first given."""
    first: dict[str, Address] = {}

    for address in addresses:
        first.setdefault(address.key, address)

    return tuple(first.values())


# ----------------------------------------------------------------------------
def _besides(
    addresses: Iterable[Address], others: Iterable[Address]
) -> tuple[Address, ...]:
    """Each address once, less those among ``others``."""
    taken = {address.key for address in others}

    return tuple(
        address for address in _distinct(addresses) if address.key not in taken
    )


# ----------------------------------------------------------------------------
def _reply_subject(subject: str) -> str:
    """The original's subject after one "Re:", however many it had."""
    rest = one_line(subject)

    if prefix := REPLY_PREFIX.match(rest):
        rest = rest[prefix.end() :]

    return f"Re: {rest}".rstrip()


# ----------------------------------------------------------------------------
def _thread(original: MessageContent) -> tuple[str, tuple[str, ...]]:
    """The reply's In-Reply-To and References (RFC 5322 section 3.6.4):
    the original's own ID, after the IDs it referred to. An original with
    no ID is not named, but the thread before it still is."""
    own = MESSAGE_ID.findall(original.header("Message-ID"))[:1]
    earlier = MESSAGE_ID.findall(original.header("References"))

    # In-Reply-To stands in only where it names one message: with several,
    # nothing says which of them the thread runs through.
    if not earlier:
        answered = MESSAGE_ID.findall(original.header("In-Reply-To"))
        earlier = answered if len(answered) == 1 else []

    earlier = [name for name in earlier if name not in own]

    return "".join(own), (*dict.fromkeys(earlier), *own)


# ----------------------------------------------------------------------------
def _quote(original: MessageContent, author: tuple[Address, ...]) -> str:
    """The original quoted under a line saying who wrote it and when, ""
    where it has no text."""
    quoted = body_text(original.body).strip("\n")

    if not quoted.strip():
        return ""

    lines = [
        # A line already quoted keeps its marks together: ">> ".
        f">{line}" if line.startswith(">") else f"> {line}".rstrip()
        for line in quoted.split("\n")
    ]

    return "\n".join([_attribution(original, author), *lines, ""])


# ----------------------------------------------------------------------------
def _attribution(original: MessageContent, author: tuple[Address, ...]) -> str:
    """``On Thu 17 Dec 2026 09:14, Ann Buyer wrote:``, the time as the
    sender's own clock had it; without a date where none can be read."""
    who = (author[0].name or author[0].address) if author else "the sender"

    try:
        sent = parsedate_to_datetime(original.header("Date"))

    except (TypeError, ValueError, IndexError, OverflowError):
        return f"{who} wrote:"

    return f"On {sent:%a %d %b %Y %H:%M}, {who} wrote:"
