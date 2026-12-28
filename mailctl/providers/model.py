"""The provider-neutral model: the records the engine speaks (ADR 0006).

Every provider translates to and from these, and the engine and every
front-end build and read nothing else. They are defined here, not borrowed
from a layer-1 library: a protocol component keeps whatever records suit
its protocol, and the provider that composes it converts between the two.
That is what lets a provider with no Sieve and no IMAP import this module
without importing either protocol.

All of it is plain data. Nothing here speaks a protocol, reads a
configuration, or prints.
"""

from dataclasses import dataclass, field
from datetime import datetime
from email.errors import HeaderParseError
from email.header import Header, decode_header, make_header
from email.message import Message
from typing import Literal

from ..config import Source

__all__ = [
    "ALLOWED",
    "COPY",
    "DELETE",
    "DISCARD",
    "DISPOSITIONS",
    "FILEINTO",
    "FLAG",
    "KEEP",
    "LEAVE",
    "MOVE",
    "NAMESPACE_KINDS",
    "NEEDS_HOST_SETTING",
    "NOT_ALLOWED",
    "OTHER",
    "OTHER_DOMAIN",
    "OWN_ADDRESS",
    "PLACE_AFTER",
    "PLACE_BEFORE",
    "PLACE_FIRST",
    "PLACE_LAST",
    "SAME_DOMAIN",
    "SORT_KEYS",
    "SORT_RECEIVED",
    "SORT_SENT",
    "SORT_SIZE",
    "STOP",
    "UNDOCUMENTED",
    "UNFLAG",
    "ActionSpec",
    "ActionStep",
    "Address",
    "Capability",
    "CountSupport",
    "DeliveryCreate",
    "DisplayDiff",
    "DriftTerms",
    "ExtensionState",
    "Fact",
    "FetchedMessage",
    "FolderCreation",
    "FolderListing",
    "FolderReference",
    "FolderStatus",
    "MailActionPlan",
    "MailActionResult",
    "MessageSummary",
    "Namespace",
    "Placement",
    "ProbeRecord",
    "SendAsTerms",
    "ServerAlert",
    "ServerDescription",
    "SortOrder",
    "Wording",
    "action_names",
    "decode_header_value",
    "disposition",
    "same_folder",
]

# The neutral names of the things a rule can do, as ActionSpec spells them.
FILEINTO = "fileinto"
DISCARD = "discard"
FLAG = "flag"
KEEP = "keep"

# What a stored rule can do besides those, as ActionStep reports it:
# ending the run, taking a flag off, and anything else the host's rule
# language has, which is named in its own words.
STOP = "stop"
UNFLAG = "unflag"
OTHER = "other"

# What a rule does with the message, the kinds a provider declares by
# whether a rule usually stops later rules (``usual_stop``): files it into
# a folder, files a copy and keeps it where it lands, leaves it where it
# lands (marking or flagging it at most), or deletes it.
MOVE = "move"
COPY = "copy"
LEAVE = "leave"
DELETE = "delete"
DISPOSITIONS = (MOVE, COPY, LEAVE, DELETE)

# Where a rule goes in evaluation order, for a provider that declares
# ``ordering``. Position is part of what a rule means there, so appending
# is a choice rather than a neutral default, and these are the vocabulary
# for saying so.
PLACE_FIRST = "first"
PLACE_LAST = "last"
PLACE_BEFORE = "before"
PLACE_AFTER = "after"

# How an address stands to the login that would send as it, the kinds a
# provider's ``send_as`` is keyed by. A subdomain is another domain.
OWN_ADDRESS = "own_address"
SAME_DOMAIN = "same_domain"
OTHER_DOMAIN = "other_domain"

# What a host's documentation says of sending as an address: it may be, it
# may be once a setting at the host is on, it may not be through this login,
# or nothing mailctl knows of. The server's answer to a send may differ.
ALLOWED = "allowed"
NEEDS_HOST_SETTING = "needs_host_setting"
NOT_ALLOWED = "not_allowed"
UNDOCUMENTED = "undocumented"

# What a message listing can be ordered by. ``sent`` is the message's own
# Date header, which its sender's clock wrote; ``received`` is when the
# server took it in (IMAP's INTERNALDATE), which is what a listing shows.
SORT_SIZE = "size"
SORT_SENT = "sent"
SORT_RECEIVED = "received"
SORT_KEYS = (SORT_SIZE, SORT_SENT, SORT_RECEIVED)

# ICEBOX: 2026-09-29 (#159) -- sort by from / sender / subject / cc
# (search --sort from|subject, SORT=DISPLAY DISPLAYFROM). IMAP SORT has
# them, but RFC 5256 sorts FROM by the address's local part and SUBJECT by
# its base subject; a server without SORT would need both rules copied
# client-side to agree. Revisit if someone asks to sort by sender.


# ############################################################################
# Folder names and headers -- the two readings every record shares
# ############################################################################


# ----------------------------------------------------------------------------
def same_folder(left: str, right: str) -> bool:
    """Whether two folder names name the same folder.

    Names are case-sensitive except ``INBOX`` itself (RFC 3501 section
    5.1): ``INBOX.Foo`` and ``INBOX.foo`` are two folders, so folding case
    everywhere would treat a move between them as a no-op.
    """
    if left.upper() == "INBOX" and right.upper() == "INBOX":
        return True

    return left == right


# ----------------------------------------------------------------------------
def decode_header_value(raw: "str | Header") -> str:
    """Decode RFC 2047 encoded words, falling back to the raw value.

    A raw 8-bit header (RFC 6532) is read as the UTF-8 it usually is,
    rather than as replacement characters; one that is not valid UTF-8 is
    read as before.
    """
    raw = _utf8_header(raw)

    try:
        return str(make_header(decode_header(raw)))

    # HeaderParseError is not a ValueError: a bad base64 encoded word
    # raises it, and one such header must not abort a whole listing.
    except (UnicodeDecodeError, LookupError, ValueError, HeaderParseError):
        return str(raw)


# ----------------------------------------------------------------------------
def _utf8_header(raw: "str | Header") -> "str | Header":
    """Read ``email``'s ``unknown-8bit`` chunks as UTF-8 where they are.

    The IMAP component has the same reading for its message summaries; the
    layers may not import each other, so each keeps its own (ADR 0006).
    """
    if not isinstance(raw, Header):
        return raw

    try:
        return "".join(
            chunk.decode(
                "utf-8" if charset in (None, "unknown-8bit") else charset
            )
            if isinstance(chunk, bytes)
            else chunk
            for chunk, charset in decode_header(raw)
        )

    except (UnicodeError, LookupError):
        return raw


# ############################################################################
# Rules
# ############################################################################


@dataclass(frozen=True)
class ActionSpec:
    """What a rule, or the existing-mail pass, should do to a message.

    ``fileinto`` is the folder as the user named it, before normalization;
    None falls back to ``Config.default_folder``. ``flags`` are IMAP flag
    names, unescaped and in the order they should be added.

    ``stop`` None is the provider's default: the rule ends evaluation where
    the provider declares ``stop`` and simply runs where it does not.
    True or False is an explicit request, and True is refused by a
    provider without ``stop``.
    """

    fileinto: str | None = None
    discard: bool = False
    flags: tuple[str, ...] = ()
    keep: bool = False
    stop: bool | None = None


@dataclass(frozen=True)
class ActionStep:
    """One thing a rule does, in neutral terms, for a person to read.

    ``kind`` is one of FILEINTO, DISCARD, FLAG, UNFLAG, KEEP, STOP, or
    OTHER. ``argument`` is the folder or flag it acts with, where the
    provider knows it, else None; for OTHER it is the action's name as the
    host writes it, since there is no neutral word for it. ``creates`` is
    true for a FILEINTO that also creates its folder as mail arrives.
    """

    kind: str
    argument: str | None = None
    creates: bool = False


# ----------------------------------------------------------------------------
def disposition(spec: ActionSpec, folder: str) -> str:
    """What a spec does with the message, given its resolved folder: one of
    ``DISPOSITIONS``. A discard deletes it whatever else is asked, as it
    files nothing (:func:`action_names`)."""
    if spec.discard:
        return DELETE

    if folder:
        return COPY if spec.keep else MOVE

    return LEAVE


# ----------------------------------------------------------------------------
def action_names(spec: ActionSpec, folder: str) -> frozenset[str]:
    """The neutral actions a spec asks for, given its resolved folder."""
    names = set()

    if spec.flags:
        names.add(FLAG)

    if spec.discard:
        names.add(DISCARD)

    elif folder:
        names.add(FILEINTO)

    if spec.keep:
        names.add(KEEP)

    return frozenset(names)


@dataclass(frozen=True)
class Placement:
    """A request to put a rule somewhere, resolved against a real rule set.

    ``anchor`` names the existing rule that ``before`` and ``after`` are
    relative to, and is unused by ``first`` and ``last``. Carrying the pair
    as one value rather than as two parallel parameters is what stops a
    caller passing an anchor with nowhere for it to apply.
    """

    where: str
    anchor: str | None = None


@dataclass(frozen=True)
class DisplayDiff:
    """A diff meant for a person, and the one thing it deliberately hides.

    ``reformats`` is true when the rule set the host holds is not already
    in the formatting the provider writes, so the upload rewrites more than
    ``text`` shows; carrying the flag beside the diff is what lets the
    front-end say so. ``label`` names the language ``text`` is written
    in, in the host's own word (``sieve``): data for a script reading the
    JSON plan, never a heading, which is the same for every provider.
    """

    text: str
    reformats: bool
    label: str


@dataclass(frozen=True)
class ExtensionState:
    """One rule-language extension as a run of mailctl sees it.

    ``advertised`` is whether the server lists it; ``required`` is whether
    mailctl's own rules can need it. ``disabled_by`` is where
    ``disabled_extensions`` came from when the name is in it, else None.
    """

    name: str
    advertised: bool
    required: bool = False
    disabled_by: Source | None = None

    # ------------------------------------------------------------------------
    @property
    def enabled(self) -> bool | None:
        """Whether mailctl may use it; None when the server lacks it.

        Disabling is a narrowing of what mailctl emits, never a claim about
        the server, so for an unadvertised name it decides nothing.
        """
        if not self.advertised:
            return None

        return self.disabled_by is None


@dataclass(frozen=True)
class DeliveryCreate:
    """Whether a rule can create its target folder when mail arrives.

    ``advertised`` is whether the host offers it at all; ``disabled_by``
    names the setting that turned it off, when one did.
    """

    advertised: bool
    disabled_by: Source | None = None

    # ------------------------------------------------------------------------
    @property
    def usable(self) -> bool:
        return self.advertised and self.disabled_by is None


# ############################################################################
# Folders
# ############################################################################


@dataclass(frozen=True)
class FolderListing:
    """The account's folders, the hierarchy delimiter, and which folders
    are subscribed -- the ones webmail actually draws.

    ``prefix`` is where a new top-level folder belongs, as the host
    reports it; None when it does not say, which is not the same as
    ``""`` (the root).

    ``roles`` maps a folder to the role the host marks it with --
    ``trash``, ``junk``, ``drafts``, ``sent``, ``archive``, ``all`` or
    ``flagged`` -- and holds only the folders it marks. ``unselectable``
    are the names that hold no messages, such as a parent that exists
    only to hold others.
    """

    delimiter: str
    folders: list[str]
    subscribed: list[str] = field(default_factory=list)
    prefix: str | None = None
    roles: dict[str, str] = field(default_factory=dict)
    unselectable: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------------
    def exists(self, folder: str) -> bool:
        """Whether a folder, already in the host's spelling, exists."""
        return any(same_folder(name, folder) for name in self.folders)

    # ------------------------------------------------------------------------
    def parent_only(self, folder: str) -> bool:
        """Whether ``folder`` is listed only because it holds other folders,
        so that no mail can go in it."""
        return any(same_folder(name, folder) for name in self.unselectable)

    # ------------------------------------------------------------------------
    def holds_mail(self, folder: str) -> bool:
        """Whether a folder exists and can hold messages."""
        return self.exists(folder) and not self.parent_only(folder)

    # ------------------------------------------------------------------------
    def case_variants(self, folder: str) -> list[str]:
        """Existing folders that differ from ``folder`` only in case.

        Matching is exact (``same_folder``), which makes these the folders
        a user most likely meant: ones a lookup does not resolve to, and
        ones a create would put a second folder beside.
        """
        return [
            name
            for name in self.folders
            if name.casefold() == folder.casefold()
            and not same_folder(name, folder)
        ]

    # ------------------------------------------------------------------------
    def is_subscribed(self, folder: str) -> bool:
        return any(same_folder(name, folder) for name in self.subscribed)

    # ------------------------------------------------------------------------
    @property
    def unsubscribed(self) -> list[str]:
        """Folders that exist but that webmail will not show."""
        return [name for name in self.folders if not self.is_subscribed(name)]


@dataclass(frozen=True)
class FolderStatus:
    """One folder's message counts, as the host reported them.

    ``unseen`` is the messages not yet read; ``size`` is in bytes. Each is
    None where the host reported nothing -- ``size`` from a host that does
    not report sizes, and all three for a folder the host gave no counts
    for, such as one that cannot hold mail.
    """

    folder: str
    messages: int | None = None
    unseen: int | None = None
    size: int | None = None


@dataclass(frozen=True)
class CountSupport:
    """Whether the mail half can count every folder in one request.

    ``missing`` is what the host lacks for it, in the host's own name for
    that capability, or None when it lacks nothing; ``sizes`` is whether
    the counts can carry each folder's size.
    """

    missing: str | None = None
    sizes: bool = False


@dataclass(frozen=True)
class FolderCreation:
    """What creating a folder actually achieved.

    Creating and subscribing are two steps, so they can disagree: the
    folder can exist while the subscription that makes it visible does
    not. Reporting them as one boolean would lose exactly the case this
    record exists for.

    ``subscribed`` false with an empty ``subscribe_error`` means the caller
    declined to subscribe; with an error it means the attempt failed. The
    folder exists either way -- mail filed there will arrive.

    ``by_subscription`` false means the host does not show folders by
    subscription, so none was attempted and the folder is not hidden.
    """

    folder: str
    subscribed: bool
    subscribe_error: str = ""
    by_subscription: bool = True


@dataclass(frozen=True)
class FolderReference:
    """A rule that files mail into a folder, named as the rule names it.

    One per filing action, in rule order, so a rule filing into two
    folders is two references. ``rule`` is the rule's name in the stored
    rule set; ``folder`` is the target exactly as stored, unescaped.
    """

    rule: str
    folder: str


# ############################################################################
# Messages and the existing-mail pass
# ############################################################################


@dataclass(frozen=True)
class MessageSummary:
    """One matched message, as data.

    Deliberately carries no rendering of itself: how a message is displayed
    is the front-end's business.
    """

    uid: int
    date: str
    sender: str
    subject: str
    folder: str
    size: int = 0
    flags: tuple[str, ...] = ()
    has_attachments: bool = False

    # The message's opening line of text, where a listing asked for it.
    preview: str = ""


@dataclass(frozen=True)
class SortOrder:
    """How to order a message listing: one of :data:`SORT_KEYS`, smallest
    or oldest first unless ``reverse``.

    Messages the key cannot tell apart keep mailbox (UID) order, reversed
    or not, as IMAP SORT does (RFC 5256 section 3).
    """

    key: str
    reverse: bool = False


@dataclass(frozen=True)
class FetchedMessage:
    """One candidate message, as the host sent it: headers and summary.

    A search returns candidates; the utilities re-check ``headers`` against
    a rule's real comparison semantics and keep ``summary`` for a match.
    """

    headers: Message
    summary: MessageSummary


@dataclass(frozen=True)
class MailActionPlan:
    """What the existing-mail pass would do, worked out but not yet done.

    Produced by a read-only selection, so building a plan is always safe.
    The front-end decides whether to render it, confirm it, or have it
    carried out -- which is what makes a dry run a matter of not executing
    it.

    ``discard`` means the messages are deleted. ``keep`` leaves them where
    they are, so a plan with a destination files a copy there rather than
    moving them -- what ``fileinto`` then ``keep`` does in a rule.

    A copying plan skips the matches the destination already holds, so
    running it again files nothing twice. ``held`` is their UIDs, found by
    Message-ID. ``unidentified`` is the matches with no Message-ID: there
    is nothing to find them by, so they are copied whether or not the
    destination has them.

    ``uidvalidity`` is what the source's UIDs were valid under when they
    were selected, or None where the host reports none; executing the plan
    checks it again before anything is written.
    """

    source: str
    destination: str
    flags: list[str]
    discard: bool
    messages: list[MessageSummary] = field(default_factory=list)
    keep: bool = False
    held: tuple[int, ...] = ()
    unidentified: tuple[int, ...] = ()
    uidvalidity: int | None = None

    # ------------------------------------------------------------------------
    @property
    def count(self) -> int:
        """How many messages the plan covers."""
        return len(self.messages)

    # ------------------------------------------------------------------------
    @property
    def uids(self) -> list[int]:
        """The UIDs the plan would act on."""
        return [message.uid for message in self.messages]

    # ------------------------------------------------------------------------
    @property
    def moves(self) -> bool:
        """Whether executing this plan relocates mail."""
        return self._files and not self.keep

    # ------------------------------------------------------------------------
    @property
    def copies(self) -> bool:
        """Whether executing this plan files a copy, leaving the original."""
        return self._files and self.keep

    # ------------------------------------------------------------------------
    @property
    def copy_uids(self) -> list[int]:
        """The UIDs a copying plan files: the matches not already held."""
        held = set(self.held)

        return [uid for uid in self.uids if uid not in held]

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        """Whether executing this plan would do anything.

        A copying plan with no flags does nothing once the destination
        holds every match.
        """
        if self.copies and not self.flags:
            return bool(self.copy_uids)

        return bool(self.messages)

    # ------------------------------------------------------------------------
    @property
    def _files(self) -> bool:
        """Whether the plan puts its messages in another folder."""
        return bool(
            self.destination
            and not self.discard
            and not same_folder(self.destination, self.source)
        )

    # ------------------------------------------------------------------------
    @property
    def is_empty(self) -> bool:
        """Whether the plan would do nothing at all."""
        return not self.messages


@dataclass(frozen=True)
class MailActionResult:
    """What carrying out a plan actually did."""

    flagged: int = 0
    moved: int = 0
    deleted: int = 0
    copied: int = 0


# ############################################################################
# The host, in its own words
# ############################################################################


@dataclass(frozen=True)
class ServerAlert:
    """Something the server asked to be shown to the user, in its words.

    ``kind`` says which: an ``alert`` is IMAP's ALERT (RFC 9051 section
    7.1), a server warning -- a mailbox over quota, maintenance tonight --
    that a client is to present so it catches the user's attention; a
    ``warning`` is ManageSieve's WARNINGS (RFC 5804 section 1.3), a script
    stored but perhaps not doing what was meant, which a client should
    present. It reaches a front-end on the session's progress callback, as
    the message, whatever the front-end does with ordinary progress.
    ``text`` is untrusted, like mail content, and may run to several lines.
    """

    text: str
    kind: Literal["alert", "warning"]


@dataclass(frozen=True)
class Fact:
    """One labelled line about the host, for a front-end to show.

    ``text`` may run to several lines. ``settings`` pairs a label with each
    setting the line reports, as ``(label, setting)``, so a front-end can
    say where each value came from; it is empty for a fact the server
    reported.
    """

    label: str
    text: str
    settings: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Address:
    """Where one half connects; ``host`` is empty while no setting gives
    it."""

    host: str
    port: int


@dataclass(frozen=True)
class Wording:
    """The words a provider's host is described in, as data.

    Only where mailctl describes the host itself: the server reports
    (``server test``, ``server probe``, the baselines, the unrecognised-
    server report) and the help of an option only this host has. Every
    other line a front-end shows is its own, the same for every provider.

    * ``rules_service`` / ``mail_service`` -- what each half connects to,
      as a person would name it (``ManageSieve``, ``IMAP``).
    * ``extensions`` / ``extension`` -- what the rule language calls its
      extensions, plural and singular, for a provider that declares
      ``extensions``.
    * ``rule_set`` / ``rule_sets`` -- one stored rule set and several, as
      the host names them (``Sieve script``, ``Sieve scripts``), for the
      unrecognised-server report.
    * ``notes`` -- what a report about the host should end by saying: the
      host's policies and the limits of what mailctl can see there.
    """

    rules_service: str
    mail_service: str
    extensions: str
    extension: str
    rule_set: str
    rule_sets: str
    notes: tuple[str, ...] = ()


# ############################################################################
# What a server says about itself
# ############################################################################


@dataclass(frozen=True)
class Capability:
    """One thing a server advertised, named as the server named it.

    ``value`` is None for a capability sent bare (``IDLE``, ``STARTTLS``).
    """

    name: str
    value: str | None = None


@dataclass(frozen=True)
class ServerDescription:
    """What one half's server says about itself, as it said it.

    * ``identity`` -- how the server names its software, as ``(field,
      value)`` pairs; empty when it says nothing.
    * ``capabilities`` -- everything it advertised.
    * ``after_login`` -- whether ``capabilities`` was read once logged in.
      A server may advertise a different list before and after, so two
      lists read at different stages are not evidence of a change.
    * ``software`` -- the server software mailctl recognised it as, or
      None where it matched none and the plain protocol is assumed. This
      is what this mailctl made of the server, not something the server
      said, so a probe document does not store it.
    """

    identity: tuple[tuple[str, str], ...]
    capabilities: tuple[Capability, ...]
    after_login: bool
    software: str | None = None


# The kinds of namespace a mail server reports, in the order it reports
# them: the user's own folders, other users', and shared ones.
NAMESPACE_KINDS = ("personal", "other", "shared")


@dataclass(frozen=True)
class Namespace:
    """One namespace the mail half reported.

    ``kind`` is one of :data:`NAMESPACE_KINDS`. ``prefix`` is where its
    folders sit (``""`` is the root); ``delimiter`` is None where the
    server gave none.
    """

    kind: str
    prefix: str
    delimiter: str | None


@dataclass(frozen=True)
class DriftTerms:
    """What a host's capability lists mean when one is compared with another.

    * ``relied`` -- mail-half capabilities mailctl behaves differently
      without, so their coming or going is serious rather than
      informational.
    * ``account`` -- capabilities that describe the logged-in account
      rather than the server; a baseline keeps them apart, and a drift
      check does not compare them.
    * ``carriers`` -- rule-half capabilities whose value is the extension
      list, compared extension by extension rather than as one value.

    Names are upper-case; capability names compare without regard to case.
    """

    relied: frozenset[str] = frozenset()
    account: frozenset[str] = frozenset()
    carriers: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ProbeRecord:
    """What the servers said about themselves at one moment, as data.

    Everything a provider's record observes, in one place: when, where,
    each half's identity and capabilities, and the account's shape. Lists
    are sorted, so two records of an unchanged server differ only in
    ``taken``. A half this provider does not have is None, with its
    fields below empty.

    * ``taken`` -- when, in UTC.
    * ``endpoints`` -- where each half connects, as the configuration
      resolves it, in the provider's words.
    * ``extensions`` -- the rule-language extensions the rule half
      advertises, for a provider that declares ``extensions``.
    """

    taken: datetime
    provider: str
    endpoints: tuple[Fact, ...]
    rules: ServerDescription | None
    extensions: tuple[str, ...]
    active_rule_set: str | None
    mail: ServerDescription | None
    delimiter: str | None
    namespaces: tuple[Namespace, ...]


# ############################################################################
# Sending -- what a host says a login may send as
# ############################################################################


@dataclass(frozen=True)
class SendAsTerms:
    """What a host documents of sending as one kind of address: ``says`` is
    ``ALLOWED``, ``NEEDS_HOST_SETTING``, ``NOT_ALLOWED``, or
    ``UNDOCUMENTED``, and ``reference`` the page that says so."""

    says: str = UNDOCUMENTED
    reference: str = ""
