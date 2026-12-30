"""What is known of a draft beside its fields, and how it is said (#544 -
drafts in the TUI).

The design is ``clients/tui/design/drafts.md``; the numbers of the cautions
and the sections named below are its. mailctl keeps the draft itself. Kept
here, until the TUI ends, is what the stored copy cannot say: the tries that
may have gone, that it was sent and stayed, that it was found gone, what a
save left out of it, and which other copies may lie in the folder.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .fit import cut_middle
from .reply import Kind, Outcome, Past, listed
from .text import one_line

__all__ = [
    "GONE",
    "NOT_KNOWN",
    "OLD_TO_OPEN",
    "OLD_TO_SAVE",
    "UNVOUCHED",
    "Both",
    "Copy",
    "Key",
    "LeftOut",
    "Memory",
    "Tries",
    "Try",
    "anew",
    "asks_about",
    "copies_there",
    "copy_unsure",
    "files",
    "holds",
    "holds_words",
    "left_out_words",
    "saved_words",
    "short",
    "stays_words",
    "stored_kind",
]

# A draft, as (folder, UIDVALIDITY, UID).
Key = tuple[str, int | None, int]

# What the outcome of a draft's send says where nothing else is known.
NOT_KNOWN = "Nobody can say whether the draft was removed."

OLD_TO_SAVE = "This mailctl is too old to save drafts. Update mailctl."
OLD_TO_OPEN = "This mailctl is too old to open drafts. Update mailctl."

# The codes of a save after which the draft may be stored all the same.
UNVOUCHED = ("draft_unconfirmed", "append_unconfirmed")

# The codes that mean that the draft is not where it was.
GONE = ("no_such_message", "uidvalidity_changed")

NO_REASON = "mailctl gave no reason this TUI knows."


# ----------------------------------------------------------------------------
def short(folder: object) -> str:
    """The name of the folder for drafts, as a line of words has it."""
    # TODO: #601 - drafts_name_width (advanced): columns of its name
    return cut_middle(one_line(str(folder or "Drafts")), 24)


# ############################################################################
# What mailctl can't keep of a draft
# ############################################################################


# ----------------------------------------------------------------------------
def files(lost: dict) -> str:
    """The files a draft holds, by number and name: two names at most."""
    found = lost.get("attachments")
    names = [
        one_line(str(each.get("name") or "")) or "a part with no name"
        for each in (found if isinstance(found, list) else [])
        if isinstance(each, dict)
    ]

    if not names:
        return ""

    more = len(names) - 2
    said = ", ".join(names[:2]) + (f" and {more} more" if more > 0 else "")

    return f"{len(names)} file{'s' if len(names) > 1 else ''} ({said})"


# ----------------------------------------------------------------------------
def holds(lost: dict) -> list[str]:
    """Each thing in ``lost`` the user would miss, in words (5.4)."""
    found = [each] if (each := files(lost)) else []
    unreadable = lost.get("unreadable")

    for each in unreadable if isinstance(unreadable, list) else []:
        if isinstance(each, dict):
            where = str(each.get("field") or "").capitalize() or "To"
            found.append(
                f"an address in {one_line(where)} that can't be read "
                f"({one_line(str(each.get('text') or ''))})"
            )

    if lost.get("characters") is True:
        found.append("characters that can't be read")

    if lost.get("formatting") is True:
        found.append("formatting")

    return found


# ----------------------------------------------------------------------------
def asks_about(lost: dict) -> bool:
    """Whether a save has to ask before it leaves this out: formatting
    alone loses no words."""
    return any(each != "formatting" for each in holds(lost))


# ----------------------------------------------------------------------------
def holds_words(lost: dict) -> str:
    """The line on a draft that holds what mailctl can't keep; empty where
    it holds nothing of the kind."""
    found = holds(lost)

    if not found:
        return ""

    ending = (
        "It can't be sent from here. Ctrl+D saves a draft you can send, "
        "without that."
        if lost.get("sendable") is False
        else "It is sent as plain text, and this draft stays."
    )

    return (
        f"This draft holds what mailctl can't keep: {listed(found)}. {ending}"
    )


# ############################################################################
# What is remembered
# ############################################################################


@dataclass(frozen=True)
class Try:
    """A try that may have been sent: when, and whom its plan had in To."""

    when: str
    to: tuple[str, ...]


class Tries:
    """What became of the tries from one form, or of one draft, in place of
    :class:`.reply.Past`: a new message has nothing else to be known again
    by."""

    # As the review folds To and Cc.
    # TODO: #601 - review_people (advanced): most listed at the top
    FOLD_AFTER = 3

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        self.gone: list[Try] = []
        self.unsent = False

    # ------------------------------------------------------------------------
    @property
    def maybe(self) -> bool:
        return bool(self.gone)

    # ------------------------------------------------------------------------
    def note(
        self, outcome: Outcome, _marked: bool, now: str, to: list[str]
    ) -> None:
        """Remember ``outcome``. Two that may have gone to the same people
        are one, at the later time."""
        self.unsent = outcome is Outcome.NOT_SENT

        if outcome is Outcome.MAYBE:
            people = {each.casefold() for each in to}
            self.gone = [
                each
                for each in self.gone
                if {one.casefold() for one in each.to} != people
            ]
            self.gone.append(Try(now, tuple(to)))

    # ------------------------------------------------------------------------
    def earlier(self) -> list[str]:
        """Each that may have gone, before the one there may be now."""
        return self.reached("An earlier try, at {},")

    # ------------------------------------------------------------------------
    def reached(self, which: str) -> list[str]:
        """Whom each that may have gone was to, the oldest first, ``which``
        naming it by its time."""
        words = []

        for each in self.gone:
            named = [one_line(one) for one in each.to[: self.FOLD_AFTER]]
            more = len(each.to) - len(named)
            words.append(
                f"{which.format(each.when)} may have reached "
                f"{', '.join(named)}{f' and {more} more' if more else ''}."
            )

        return words

    # ------------------------------------------------------------------------
    def whole(self) -> list[tuple[str, list[str]]]:
        return [
            (
                f"The try at {each.when} may have reached ({len(each.to)})",
                list(each.to),
            )
            for each in self.gone
            if len(each.to) > self.FOLD_AFTER
        ]


class Both(Tries):
    """The tries of a draft that answers a message: its own, and those of
    the replies to that message, which count one another in (reply.md 5.8).
    A try both know of is told of once."""

    # ------------------------------------------------------------------------
    def __init__(
        self, own: Tries, original: Past, stored: bool = True
    ) -> None:
        """``stored`` is false for a reply that is no draft yet, which
        tells of what its original remembers alone."""
        # Not ``Tries.__init__``: it holds nothing itself.
        self.own = own
        self.original = original
        self.stored = stored

    # ------------------------------------------------------------------------
    @property
    def gone(self) -> list[Try]:  # type: ignore[override]
        return self.own.gone

    # ------------------------------------------------------------------------
    @property
    def unsent(self) -> bool:  # type: ignore[override]
        return self.own.unsent

    # ------------------------------------------------------------------------
    @unsent.setter
    def unsent(self, now: bool) -> None:
        self.own.unsent = now
        self.original.unsent = now

    # ------------------------------------------------------------------------
    @property
    def maybe(self) -> bool:
        return self.own.maybe or bool(self.original.maybe)

    # ------------------------------------------------------------------------
    def note(
        self, outcome: Outcome, marked: bool, now: str, to: list[str]
    ) -> None:
        self.own.note(outcome, marked, now, to)
        self.original.note(outcome, marked, now, to)

    # ------------------------------------------------------------------------
    def earlier(self) -> list[str]:
        if not self.stored:
            return self.original.earlier()

        told = {each.when for each in self.own.gone}
        others = (
            replace(self.original, maybe="")
            if self.original.maybe in told
            else self.original
        )

        return [*self.own.earlier(), *others.earlier()]

    # ------------------------------------------------------------------------
    def whole(self) -> list[tuple[str, list[str]]]:
        own = self.own.whole() if self.stored else []

        return [*own, *self.original.whole()]


@dataclass(frozen=True)
class Copy:
    """Another copy of the draft that is in the folder, or may be: which,
    where that is known; why it stayed; and whether it is known to be
    there. ``earlier``, that it is one a save was to replace, and not one a
    save may have left (5.7)."""

    key: Key | None
    why: str = ""
    sure: bool = True
    earlier: bool = True


@dataclass(frozen=True)
class LeftOut:
    """What a save left out, and the draft that has it, while that one is
    known to be there."""

    what: tuple[str, ...]
    key: Key | None


@dataclass
class Memory:
    """What is remembered of one draft, or of a form with none yet (5.14).
    ``gone`` is why it was once not found; ``sent``, when it was sent and
    stayed."""

    tries: Tries = field(default_factory=Tries)
    sent: str = ""
    gone: str = ""
    left_out: list[LeftOut] = field(default_factory=list)
    copies: list[Copy] = field(default_factory=list)

    # ------------------------------------------------------------------------
    @property
    def shift(self) -> bool:
        """Whether sending it again takes a capital Y."""
        return bool(self.sent or self.gone)

    # ------------------------------------------------------------------------
    def strike(self, key: Key) -> None:
        """The draft ``key`` is not in its folder any more: nobody can send
        it by mistake, and it no longer has what was left out."""
        self.copies = [each for each in self.copies if each.key != key]
        self.left_out = [
            replace(each, key=None) if each.key == key else each
            for each in self.left_out
        ]

    # ------------------------------------------------------------------------
    def renumber(self, folder: str, uidvalidity: int | None) -> None:
        """The folder's numbers changed, so no copy known by one can be
        found again."""

        def old(key: Key | None) -> bool:
            return key is not None and key[:2] == (folder, uidvalidity)

        self.copies = [
            replace(each, key=None, sure=False) if old(each.key) else each
            for each in self.copies
        ]
        self.left_out = [
            replace(each, key=None) if old(each.key) else each
            for each in self.left_out
        ]

    # ------------------------------------------------------------------------
    def another(self) -> bool:
        """Whether another copy is there, or may be, to be sent by
        mistake: caution 16, or a 14 that says who has the rest."""
        return bool(self.copies) or any(each.key for each in self.left_out)

    # ------------------------------------------------------------------------
    def form_lines(self, folder: str) -> list[str]:
        """What the form says under its title, but for the tries."""
        lines = []

        if self.sent:
            lines.append(
                f"This draft was sent at {self.sent} and stayed in {folder}. "
                "Don't send it again."
            )

        if self.gone == "already":
            lines.append(
                "The earlier copy was gone. Another program may have saved "
                "or sent it."
            )

        elif self.gone:
            lines.append(
                f"An earlier copy of this draft was gone from {folder}. It "
                "may have been sent from another program."
            )

        lines += [
            left_out_words("Not in this draft", each, folder)
            for each in self.left_out
        ]
        there = [each for each in self.copies if each.earlier and each.sure]
        maybe = [
            each for each in self.copies if each.earlier and not each.sure
        ]

        if len(there) == 1:
            lines.append(
                f"An earlier copy is still in {folder}: {there[0].why}."
            )

        elif there:
            lines.append(
                f"{len(there)} earlier copies are still in {folder}: "
                f"{there[-1].why}."
            )

        if maybe:
            lines.append(f"An earlier copy may still be in {folder}.")

        if any(not each.earlier for each in self.copies):
            lines.append(copy_unsure(folder))

        return lines

    # ------------------------------------------------------------------------
    def review_lines(self, folder: str) -> list[str]:
        """Cautions 18, 17, 14 and 16, in that order: what asks for a
        capital Y stands first."""
        lines = []

        if self.sent:
            lines.append(
                f"This draft was sent already, at {self.sent}. Capital Y "
                "sends it again."
            )

        if self.gone:
            lines.append(
                f"An earlier copy of this draft was gone from {folder}. It "
                "may have been sent from another program. This one is saved: "
                "you can leave it and look in your sent mail first. Capital Y "
                "sends it."
            )

        lines += [
            f"{left_out_words('Not in this message', each, folder)} Esc goes "
            "back."
            for each in self.left_out
        ]

        return [*lines, *self.copy_lines(folder)]

    # ------------------------------------------------------------------------
    def copy_lines(self, folder: str) -> list[str]:
        """Caution 16."""
        known = sum(each.sure for each in self.copies)
        lines = [copies_there(folder, known)] if known else []

        if known < len(self.copies):
            lines.append(copy_unsure(folder))

        return lines

    # ------------------------------------------------------------------------
    def outcome_lines(self, folder: str) -> list[str]:
        """What an outcome says of the other copies: not for something left
        out that no copy is known to have."""
        lines = self.copy_lines(folder)

        if not any(each.sure for each in self.copies) and any(
            each.key for each in self.left_out
        ):
            lines.insert(0, copies_there(folder, 1))

        return lines


# ----------------------------------------------------------------------------
def left_out_words(start: str, left: LeftOut, folder: str) -> str:
    has = (
        f" The earlier draft has that, and was left in {folder}."
        if left.key
        else ""
    )

    return f"{start}: {listed(list(left.what))}.{has}"


# ----------------------------------------------------------------------------
def copies_there(folder: str, count: int) -> str:
    if count > 1:
        return (
            f"{count} earlier drafts are still in {folder}. Don't send those."
        )

    return f"The earlier draft is still in {folder}. Don't send that one."


# ----------------------------------------------------------------------------
def copy_unsure(folder: str) -> str:
    return f"A copy of this may be in {folder}. Don't send that one."


# ############################################################################
# What a save did
# ############################################################################


# ----------------------------------------------------------------------------
def why_stayed(replaced: dict) -> str:
    """Why an earlier copy is still there, after "is still in Drafts:"."""
    known = {
        "holds_more": "it holds what mailctl can't keep",
        "not_marked_as_draft": "it is not marked as a draft",
        "remove_unsupported": "the mail server can't delete one message alone",
        "draft_not_removed": "it could not be deleted",
    }.get(str(replaced.get("reason")))

    if known:
        return known

    error = replaced.get("error")

    if isinstance(error, dict):
        return "it could not be deleted"

    return NO_REASON.rstrip(".")


# ----------------------------------------------------------------------------
def saved_words(replaced: object, folder: str) -> str:
    """The status line once a draft is saved (5.2)."""
    if not isinstance(replaced, dict) or replaced.get("removed") is True:
        return f"Draft saved in {folder}."

    if replaced.get("reason") == "already_gone":
        return "Draft saved. The earlier copy was gone already."

    if replaced.get("removed") is None:
        return "Draft saved. The earlier copy may still be there."

    return "Draft saved. The earlier copy is still there too."


# ----------------------------------------------------------------------------
def anew(
    memory: Memory, replaced: object, before: Key | None, lost: dict
) -> None:
    """Add to ``memory`` what a save over ``before`` did: which copy
    stayed, and what of ``lost``, held by that one, the new one lacks."""
    stayed = before

    if isinstance(replaced, dict) and replaced.get("removed") is not True:
        if replaced.get("reason") == "already_gone":
            memory.gone = memory.gone or "already"
            stayed = None

            if before is not None:
                memory.strike(before)

        elif before is not None:
            sure = replaced.get("removed") is False
            memory.copies.append(Copy(before, why_stayed(replaced), sure))

    elif before is not None:
        stayed = None
        memory.strike(before)

    if what := holds(lost):
        memory.left_out.append(LeftOut(tuple(what), stayed))


# ############################################################################
# Sending one
# ############################################################################


# ----------------------------------------------------------------------------
def stays_words(reason: object) -> str:
    """Caution 13: why the draft will stay."""
    return {
        "holds_more": "The draft holds formatting, which mailctl can't keep. "
        "It is sent as plain text.",
        "not_marked_as_draft": "It is not marked as a draft, so it may be a "
        "message you received.",
        "no_copy_planned": "No copy of what is sent is kept, so the draft may "
        "be all you have of it. mailctl can't tell whether it was sent "
        "before.",
        "remove_unsupported": "The mail server can't delete one message "
        "alone. Don't send the draft again.",
    }.get(str(reason), NO_REASON)


# ----------------------------------------------------------------------------
def stored_kind(kind: Kind, folder: str) -> Kind:
    """``kind`` once it is a draft in ``folder``: sent as it is stored, and
    by nothing else, since the other methods would drop its Bcc, its added
    headers and the message it answers (T-4)."""
    noun = kind.noun

    return replace(
        kind,
        plan="mail.draft.send.plan",
        execute="mail.draft.send.execute",
        draft=folder,
        kept=f"What you wrote is saved as a draft in {folder}.",
        if_they_have="If the recipient has it, delete the draft. If not, "
        "send it again from the form.",
        quit_prints="Quitting loses nothing: e on the draft opens it again.",
        stands=f"Your {noun} is still open, and it is saved as a draft in "
        f"{folder}.",
    )
