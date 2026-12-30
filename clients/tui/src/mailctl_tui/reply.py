"""What a reply holds and what is said of it, apart from the screens that
show it (:mod:`.replyform`, :mod:`.replysend`) (#540 - reply in the TUI);
and of a new message, where that is the same (:mod:`.newmessage`).

The design is ``clients/tui/design/reply.md``, and the numbers of the
cautions below are its. mailctl decides who a reply goes to and what is
sent; this only fills in the form's fields from what mailctl said, and
words its answers.
"""

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from rich.cells import cell_len

from .client import ApiError
from .fit import cut
from .render import error_code, fold
from .text import every_mark, one_line

__all__ = [
    "REPLY",
    "Caution",
    "Copies",
    "Draft",
    "Kind",
    "Outcome",
    "Past",
    "Sheet",
    "account_rows",
    "addresses",
    "alias_hint",
    "as_field",
    "count_words",
    "first_to",
    "form_rows",
    "from_hint",
    "holds",
    "judge",
    "listed",
    "not_kept",
    "not_marked",
    "place_of",
    "places_words",
    "plan_params",
    "quoted_original",
    "reason_words",
    "refused_in",
    "review_rows",
    "same_people",
    "same_text",
    "tidied",
    "to_correct",
    "typed_in",
    "who",
    "with_send_as",
]

# Beside a line feed, what ``str.splitlines`` ends a line at. Textual's text
# box splits its text with that, so what stood after one in a quoted line
# would become a line of its own without ``>``, the user's own words.
BREAKS = re.compile("\r(?!\n)|[\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")

SEPARATORS = re.compile(r"[,;]")

# What a field is made of: a comma inside quotes separates nothing.
TOKENS = re.compile(r'"(?:[^"\\]|\\.)*"|[,;]|[^,;"]+|"', re.DOTALL)

# A field with one of the first may hold a comma that separates nothing; one
# with any of the second may hold more than addresses alone.
NOT_SPLIT = re.compile(r'["()\\]')
NOT_PLAIN = re.compile(r'["()<>\\]')

# The fewest columns a name is shown in, beside its address.
NAME_LEAST = 8


@dataclass(frozen=True)
class Kind:
    """A reply or a new message: the methods that send it, and the words
    said of it where the two differ."""

    plan: str
    execute: str
    # Of the form.
    preparing: str
    discard: str
    discard_maybe: str
    discard_unsent: str
    # Of the review.
    asks: str
    send: str
    no_copy: str
    needs_shift: str
    # While it goes, and once it has.
    sending: str
    stopping: str
    sent: str
    cannot_stop: str
    not_sent: str
    maybe: str
    # Under an outcome.
    kept: str
    if_they_have: str
    quit_prints: str
    ask_first: str
    ask_before: str
    goes_back: str
    # Once an outcome is left.
    unfinished: str
    not_now: str
    # The questions, the stopped screen and the password prompt.
    quit_sending: str
    quit_sent: str
    quit_unsent: str
    quit_maybe: str
    stands: str
    prompt_unsent: str
    prompt_sent: str
    # Printed on quitting.
    printed_maybe: str
    printed_no_copy: str
    # The file of the user's own editor, and its directory's first letters.
    file: str
    folder: str
    # What the mail is called.
    noun: str = "message"
    # Whether there is an original to mark answered; and whether the user
    # writes the subject.
    marks: bool = False
    has_subject: bool = False
    # The folder it is stored in, once it is a draft (:mod:`.drafts`).
    draft: str = ""


REPLY = Kind(
    plan="mail.reply.plan",
    execute="mail.reply.execute",
    preparing="Review the reply",
    discard="Keep this reply?",
    discard_maybe="A reply may have been sent. This text may be the only "
    "record of it.",
    discard_unsent="Your reply was not sent. Its text is lost if you "
    "discard it.",
    asks="Send this reply?",
    send="Send reply",
    no_copy="There will be no copy of this reply once it is sent.",
    needs_shift="an earlier reply may have been sent; Y sends anyway.",
    sending="Sending your reply",
    stopping="Trying to stop the reply",
    sent="Reply sent",
    cannot_stop="the reply was sent; it can't be stopped.",
    not_sent="Reply not sent",
    maybe="Your reply may have been sent",
    kept="Your text is kept while this reply is open.",
    if_they_have="If the recipient has it, discard this reply. If not, "
    "send it again from the form.",
    quit_prints="Quitting prints your text in the terminal.",
    ask_first="Ask {} first.",
    ask_before="Ask the recipient before you send again.",
    goes_back="Enter goes back to the message.",
    unfinished="Sent, but not all was done: don't send it again.",
    not_now="Not sent now, but an earlier reply may have been sent.",
    quit_sending="Your reply is being sent. If you quit now, you may never "
    "know whether it was sent.",
    quit_sent="The reply was sent, but its copy may not be kept if you quit "
    "now.",
    quit_unsent="Your reply was not sent. Quitting without saving prints its "
    "text in the terminal.",
    quit_maybe="Your reply may have been sent. Quitting without saving prints "
    "its text in the terminal.",
    stands="Your reply is still open, and its text is kept until you quit.",
    prompt_unsent="The reply is not sent yet. Sending it needs the password.",
    prompt_sent="Reply sent. The password is only to keep a copy and mark "
    "the original.",
    printed_maybe="Your reply may have been sent. Ask the recipient before "
    "you send it again.",
    printed_no_copy="Your reply was sent. A copy may not have been kept, so "
    "here is its text:",
    file="reply.txt",
    folder="mailctl-reply-",
    noun="reply",
    marks=True,
)


# ----------------------------------------------------------------------------
def addresses(people: object) -> list[str]:
    """The addresses of a list of the API's ``{"name", "address"}``."""
    if not isinstance(people, list):
        return []

    return [
        str(each["address"])
        for each in people
        if isinstance(each, dict) and each.get("address")
    ]


# ----------------------------------------------------------------------------
def same(one: str, other: str) -> bool:
    return one.casefold() == other.casefold()


# ----------------------------------------------------------------------------
def among(address: str, others: Iterable[str]) -> bool:
    return any(same(address, other) for other in others)


# ############################################################################
# The text
# ############################################################################


# ----------------------------------------------------------------------------
def quoted_original(quote: object) -> str:
    """How the text box opens: two empty lines, then the original as
    mailctl quoted it, each quoted line still one line in the box; empty
    where there is nothing to quote."""
    if not isinstance(quote, str) or not quote:
        return ""

    return "\n\n" + BREAKS.sub(" ", quote).replace("\r\n", "\n")


# ----------------------------------------------------------------------------
def same_text(one: str, other: str) -> bool:
    """Whether two texts differ by no more than the blank lines around
    them, or by how their lines end."""

    def kept(text: str) -> list[str]:
        lines = text.splitlines()

        while lines and not lines[0].strip():
            del lines[0]

        while lines and not lines[-1].strip():
            del lines[-1]

        return lines

    return kept(one) == kept(other)


# ############################################################################
# To and Cc
# ############################################################################


# ----------------------------------------------------------------------------
def tidied(field: str) -> str:
    """A field as it is sent: as typed, less what its end holds that
    separates nothing."""
    return field.strip().rstrip(",; \t")


# ----------------------------------------------------------------------------
def as_field(field: str) -> list[str]:
    """To or Cc as a plan is asked with it: never ``[""]``, an address that
    can't be read."""
    kept = tidied(field)

    return [kept] if kept else []


# ----------------------------------------------------------------------------
def first_to(start: dict) -> str:
    """To as the form fills it in."""
    return ", ".join(addresses(start.get("to")))


# ----------------------------------------------------------------------------
def parted(field: str) -> list[str]:
    """``field``'s pieces, and between each two what separates them."""
    parts = [""]

    for token in TOKENS.findall(field):
        if token in (",", ";"):
            parts += [token, ""]

        else:
            parts[-1] += token

    return parts


# ----------------------------------------------------------------------------
def pieces(field: str) -> list[str]:
    """What stands between a field's commas and semicolons."""
    field = tidied(field)

    if not field:
        return []

    return [piece.strip() for piece in parted(field)[::2]]


# ----------------------------------------------------------------------------
def holds(field: str, address: str) -> bool:
    """Whether ``field`` holds ``address``, alone or in ``<`` and ``>``
    after a name. A field where a comma may be part of a name holds
    nobody: a miss repeats somebody, whom mailctl then sends to once."""
    if NOT_SPLIT.search(field):
        return False

    return any(
        same(piece, address)
        or piece.casefold().endswith(f"<{address.casefold()}>")
        for piece in pieces(field)
    )


# ----------------------------------------------------------------------------
def same_people(field: str, others: Collection[str]) -> bool:
    """Whether ``field`` holds ``others`` and nothing else."""
    return sorted(piece.casefold() for piece in pieces(field)) == sorted(
        other.casefold() for other in others
    )


# ----------------------------------------------------------------------------
def typed_in(field: str, others: Iterable[str]) -> bool:
    """Whether ``field`` holds anything but ``others``."""
    return any(not among(piece, others) for piece in pieces(field))


# ----------------------------------------------------------------------------
def count_words(field: str) -> str:
    """How many addresses ``field`` holds, where that is more than one and
    every comma in it separates two."""
    if NOT_PLAIN.search(field):
        return ""

    count = len(pieces(field))

    return str(count) if count > 1 else ""


# ----------------------------------------------------------------------------
def place_of(field: str, place: int) -> tuple[int, int] | None:
    """Where the ``place``th address of ``field``, the first being 1,
    starts and ends; None where only mailctl can tell its addresses
    apart."""
    if NOT_PLAIN.search(field):
        return None

    start = 0

    for number, piece in enumerate(SEPARATORS.split(field), 1):
        if number == place:
            blank = len(piece) - len(piece.lstrip())

            return start + blank, start + len(piece.rstrip() or piece)

        start += len(piece) + 1

    return None


class Copies:
    """What "Reply to all" keeps in Cc: the original's others and, once
    the user has changed To, whoever the message asked for replies to that
    To no longer holds. It never touches what the user typed there."""

    # ------------------------------------------------------------------------
    def __init__(self, start: dict):
        self.others = addresses(start.get("others"))
        self.asked_for = addresses(start.get("to"))
        choices = start.get("from_choices")
        self.own = [
            str(each.get("address"))
            for each in (choices if isinstance(choices, list) else [])
            if isinstance(each, dict) and each.get("configured") is True
        ]
        # What the form put in the field, those of them it put there because
        # To changed, and whom the user has taken out since.
        self.placed: list[str] = []
        self.moved: list[str] = []
        self.taken_out: list[str] = []

    # ------------------------------------------------------------------------
    def filled(
        self, field: str, to: str, to_changed: bool, sender: str, ticked: bool
    ) -> str:
        """Cc as it should now read, from what it reads."""
        for address in list(self.placed):
            if not among(address, pieces(field)):
                self.placed.remove(address)
                self.taken_out.append(address)

        moved = []

        if ticked and to_changed:
            moved = [
                address
                for address in self.asked_for
                if not holds(to, address)
                and not same(address, sender)
                and not among(address, self.own)
            ]

        wanted = [
            *(
                address
                for address in (self.others if ticked else [])
                if not same(address, sender)
                and not (to_changed and holds(to, address))
            )
        ]
        wanted += [each for each in moved if not among(each, wanted)]

        # Put back in To, somebody taken out is as if never taken out.
        self.taken_out = [
            address
            for address in (self.taken_out if ticked else [])
            if not (to_changed and holds(to, address))
        ]

        for address in list(self.placed):
            if not among(address, wanted):
                self.placed.remove(address)
                field = without(field, address)

        for address in wanted:
            if (
                not among(address, self.placed)
                and not among(address, self.taken_out)
                and not holds(field, address)
            ):
                self.placed.append(address)
                kept = tidied(field)
                field = f"{kept}, {address}" if kept else address

        self.moved = [each for each in moved if among(each, self.placed)]

        return field

    # ------------------------------------------------------------------------
    def still_moved(self, field: str) -> list[str]:
        """Whom To's change put in Cc and who is still there."""
        there = pieces(field)

        return [each for each in self.moved if among(each, there)]

    # ------------------------------------------------------------------------
    def untouched(self, field: str, sender: str, ticked: bool) -> bool:
        """Whether Cc holds exactly what a To as it opened puts there."""
        return same_people(
            field,
            [each for each in self.others if not same(each, sender)]
            if ticked
            else [],
        )


# ----------------------------------------------------------------------------
def without(field: str, address: str) -> str:
    """``field`` less the piece that is ``address``; the rest as typed."""
    parts = parted(field)

    for index in range(0, len(parts), 2):
        if same(parts[index].strip(), address):
            # With the separator after it, or before it where it is last.
            del parts[index : index + 2]

            if index and index >= len(parts):
                del parts[index - 1]

            break

    return "".join(parts).strip()


# ----------------------------------------------------------------------------
def plan_params(
    start: dict,
    text: str,
    sender: str,
    to: str | None,
    cc: str,
    cc_untouched: bool,
    ticked: bool,
) -> dict[str, Any]:
    """What ``mail.reply.plan`` is asked, ``to`` None where the user has
    not changed it. ``to_all`` goes with neither ``to`` nor ``cc``: mailctl
    would drop whoever only its Reply-To or From names."""
    params: dict[str, Any] = {
        "uid": start.get("uid"),
        "folder": start.get("folder"),
        "uidvalidity": start.get("uidvalidity"),
        "text": text,
        "quote": False,
        "from": sender,
    }

    if to is not None:
        params["to"] = as_field(to)

    if ticked:
        if to is None and cc_untouched:
            params["to_all"] = True

        else:
            params["cc"] = as_field(cc)

    elif as_field(cc):
        params["cc"] = as_field(cc)

    else:
        params["to_all"] = False

    return params


@dataclass(frozen=True)
class Draft:
    """The form as a plan was asked of it: what the plan cannot say of
    whoever a field it was given leaves out."""

    start: dict
    params: dict
    ticked: bool = False
    moved: tuple[str, ...] = ()
    # Of one sent as it is stored, the fields it was saved with: its
    # ``params`` name the stored copy alone.
    stored: dict | None = None

    # ------------------------------------------------------------------------
    @property
    def fields(self) -> dict:
        """What was asked of each field."""
        return self.params if self.stored is None else self.stored

    # ------------------------------------------------------------------------
    @property
    def cc_given(self) -> bool:
        return self.ticked and "cc" in self.params


# ############################################################################
# People
# ############################################################################


# ----------------------------------------------------------------------------
def who(person: object, width: int) -> list[str]:
    """``person`` in lines of ``width``: the address whole and first,
    then the name, which whoever wrote it chose, quoted and cut."""
    if not isinstance(person, dict):
        person = {}

    lines = fold(one_line(str(person.get("address") or "")), width, "")
    name = one_line(str(person.get("name") or ""))

    if name:
        room = width - cell_len(lines[-1]) - 3

        if room < NAME_LEAST:
            lines.append(f'"{cut(name, width - 2)}"')

        else:
            lines[-1] += f' "{cut(name, room)}"'

    return lines


# ----------------------------------------------------------------------------
def listed(names: list[str]) -> str:
    """``names`` as a sentence has them."""
    if len(names) < 2:
        return "".join(names)

    return f"{', '.join(names[:-1])} and {names[-1]}"


# ----------------------------------------------------------------------------
def nth(number: int) -> str:
    if number % 100 in (11, 12, 13):
        return f"{number}th"

    return f"{number}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th') }"


# ----------------------------------------------------------------------------
def places_words(places: list[int], field: str) -> str:
    """Which of ``field``'s addresses mailctl could not read, by place:
    mailctl does not say what stood there, since it may be a password."""
    many = len(places) > 1

    return (
        f"The {listed([nth(place) for place in places])} "
        f"address{'es' if many else ''} in {field} can't be read. "
        f"Correct {'them' if many else 'it'}."
    )


# ############################################################################
# From
# ############################################################################


# ----------------------------------------------------------------------------
def sent_here(choice: dict) -> str:
    # "To this address" would take a third row at 60 columns.
    return (
        f"The message was sent here ({one_line(str(choice.get('header')))})."
    )


# ----------------------------------------------------------------------------
def from_hint(choice: dict | None) -> str:
    """What the form says under From of ``choice``, or of an address
    typed by hand."""
    if choice is None:
        return "The review will say what your host says about this address."

    if choice.get("own"):
        whose = "Your mailbox's own address."

    elif choice.get("header"):
        whose = sent_here(choice)

    else:
        whose = "One of your addresses."

    said = {
        "allowed": "",
        "needs_host_setting": "Your host may refuse it until a setting "
        "there is on.",
        "not_allowed": "Your host's documentation says it refuses this "
        "address. You can still try.",
    }.get(
        str(choice.get("documented")),
        "Your host does not say whether it allows it.",
    )

    return f"{whose} {said}".strip()


# ----------------------------------------------------------------------------
def alias_hint(chosen: dict, choices: list[dict]) -> str:
    """Which address the message was sent to, where the mailbox's own is
    ``chosen`` and it was not that one."""
    if not chosen.get("own") or chosen.get("header"):
        return ""

    for each in choices:
        if each.get("header") and not each.get("own"):
            return (
                f"The message was sent to {one_line(str(each['address']))}. "
                "Choose it here to reply from it."
            )

    return ""


# ----------------------------------------------------------------------------
def account_rows(sending: dict, width: int) -> str:
    """Account's list of the addresses to send from: each whole, and what
    the host says of it beside it, or under it where there is no room."""
    error = sending.get("error")

    if isinstance(error, dict):
        return "\n".join(
            [
                *fold(one_line(str(error.get("message") or "")), width, ""),
                *fold(
                    "No mail can be written until the setting is corrected "
                    "and the TUI started again.",
                    width,
                    "",
                ),
            ]
        )

    choices = sending.get("addresses")
    found = [
        (one_line(str(each["address"])), account_note(each))
        for each in (choices if isinstance(choices, list) else [])
        if isinstance(each, dict) and each.get("address")
    ]
    column = max((cell_len(address) for address, _ in found), default=0) + 3
    lines = [] if found else ["None is known."]

    for address, note in found:
        if column + cell_len(note) <= width - 2:
            lines.append(f"  {address:<{column}}{note}")

        else:
            lines += fold(f"  {address}", width, "  ")
            lines += [f"    {line}" for line in fold(note, width - 4, "")]

    lines += fold(
        "To add one, list it in mailctl's send_as setting.", width, ""
    )

    return "\n".join(lines)


# ----------------------------------------------------------------------------
def account_note(choice: dict) -> str:
    if choice.get("own"):
        return "your mailbox's own"

    return {
        "allowed": "your host allows it",
        "needs_host_setting": "your host may refuse it until a setting is on",
        "not_allowed": "your host's documentation says it refuses it",
    }.get(
        str(choice.get("documented")),
        "your host does not say whether it allows it",
    )


# ############################################################################
# Cautions
# ############################################################################


@dataclass(frozen=True)
class Caution:
    """One thing to check: its number in the design, and what it says. A
    row for each of ``people`` stands before ``words``, where they are not
    named in them."""

    number: int
    words: str
    people: tuple[str, ...] = ()
    link: str = ""


# ----------------------------------------------------------------------------
def answers_elsewhere(start: dict, to: list[str], back: str) -> list[Caution]:
    """Caution 3, where a reply does not go to exactly who wrote."""
    authors = addresses(start.get("author"))

    if not to or {each.casefold() for each in to} == {
        each.casefold() for each in authors
    }:
        return []

    if not authors:
        return [
            Caution(
                3,
                "Nobody can be read as the writer: the message asks for "
                f"replies here. {back} to answer somebody else.",
            )
        ]

    asks = "the message asks for replies here."

    if len(authors) == 1:
        return [
            Caution(
                3,
                f"Not {one_line(authors[0])}, who wrote it: {asks} {back} "
                "to answer the writer.",
            )
        ]

    return [
        Caution(
            3,
            f"Not exactly who wrote it: {asks} {back} to answer the writers.",
            tuple(one_line(each) for each in authors),
        )
    ]


# ----------------------------------------------------------------------------
def not_read(entries: list[str], back: str) -> list[Caution]:
    """Caution 5, for the entries of a field that could not be read."""
    if not entries:
        return []

    many = len(entries) > 1

    return [
        Caution(
            5,
            f"{'These' if many else 'This'} can't be read as "
            f"{'addresses' if many else 'an address'}, so the reply won't "
            f"go there. {back}",
            tuple(every_mark(each) or '""' for each in entries),
        )
    ]


# ----------------------------------------------------------------------------
def left_out(people: list[str], start: dict, back: str) -> list[Caution]:
    """Caution 9: whoever a delivery header says is the user."""
    choices = start.get("from_choices")
    headers = {
        str(each.get("address")).casefold(): one_line(str(each["header"]))
        for each in (choices if isinstance(choices, list) else [])
        if isinstance(each, dict) and each.get("header")
    }
    named = [headers.get(each.casefold(), "") for each in people]

    if not people:
        return []

    alike = len(set(named)) == 1
    ending = f" ({named[0]})" if alike and named[0] else ""

    if len(people) == 1:
        return [
            Caution(
                9,
                f"{one_line(people[0])} won't get this reply. The message "
                "says it was delivered there, so it looks like yours. If "
                "this is your address, do nothing. If it is someone else's, "
                f"{back}add it to Cc.{ending}",
            )
        ]

    return [
        Caution(
            9,
            "They won't get this reply. The message says it was delivered "
            "to them, so they look like yours. If these are your "
            f"addresses, do nothing. If they are someone else's, {back}add "
            f"them to Cc.{ending}",
            tuple(
                one_line(each)
                + (f" ({header})" if header and not alike else "")
                for each, header in zip(people, named, strict=True)
            ),
        )
    ]


# ----------------------------------------------------------------------------
def moved_to_cc(people: list[str], start: dict, back: str) -> list[Caution]:
    """Caution 11: whoever is in Cc because To changed; ``back`` ends in
    "take", said before "it out" or "them out"."""
    if not people:
        return []

    authors = addresses(start.get("author"))
    named = [one_line(each) for each in people]
    wrote = [
        name
        for name, each in zip(named, people, strict=True)
        if among(each, authors)
    ]
    asked = [name for name in named if name not in wrote]
    asks = "the message asks for replies there."
    them = f"{back} them out if they should not get this reply."

    if wrote and asked:
        return [
            Caution(
                11,
                f"{listed(wrote)} wrote the message, and it asks for replies "
                f"at {listed(asked)}. They are now in Cc. {them}",
            )
        ]

    if len(named) > 1:
        now = (
            "They wrote the message and are now in Cc."
            if wrote
            else f"These are now in Cc: {asks}"
        )

        return [Caution(11, f"{now} {them}", tuple(named))]

    if wrote:
        return [
            Caution(
                11, f"{named[0]} wrote the message and is now in Cc. {them}"
            )
        ]

    return [
        Caution(
            11,
            f"{named[0]} is now in Cc: {asks} {back} it out if it should not "
            "get this reply.",
        )
    ]


# ----------------------------------------------------------------------------
def with_send_as(cautions: Iterable[Caution]) -> list[Caution]:
    """``cautions``, and how to be rid of 7 and 9 said once, at the end of
    the last of them."""
    found = list(cautions)
    about = [each for each in found if each.number in (7, 9)]

    if not about:
        return found

    several = len(about) > 1 or len(about[-1].people) > 1
    stop = (
        "To stop these warnings from the next start, add the addresses"
        if several
        else "To stop this warning from the next start, add the address"
    )
    place = found.index(about[-1])
    found[place] = replace(
        about[-1],
        words=f"{about[-1].words} {stop} to the send_as setting in "
        "config.toml.",
    )

    return found


# ----------------------------------------------------------------------------
def form_rows(
    start: dict,
    to_changed: bool,
    cc: str,
    moved: list[str],
    sender: str,
    ticked: bool,
) -> tuple[list[Caution], list[Caution]]:
    """The cautions the form shows under To, and under Cc."""
    under_to: list[Caution] = []
    under_cc: list[Caution] = []

    if not to_changed:
        filled = addresses(start.get("to"))

        if not filled:
            under_to.append(
                Caution(
                    3,
                    "No address to reply to can be read from the message. "
                    "Type one.",
                )
            )

        under_to += answers_elsewhere(start, filled, "Change To")

        if start.get("reply_to_unreadable"):
            under_to.append(unread_reply_to("Change To if you know it."))

        under_to += not_read(
            texts(start.get("unreadable")), "Type the right address in To."
        )

    if ticked:
        under_cc += not_read(
            texts(start.get("others_unreadable")),
            "Type the right address in Cc.",
        )
        under_cc += left_out(nobodys(start, [sender], cc), start, "")
        under_cc += moved_to_cc(moved, start, "Take")

    return under_to, under_cc


# ----------------------------------------------------------------------------
def unread_reply_to(back: str) -> Caution:
    return Caution(
        4,
        "The address the message asks for replies at can't be read, so "
        f"this goes to the writer. {back}",
    )


# ----------------------------------------------------------------------------
def texts(entries: object) -> list[str]:
    return [str(each) for each in entries] if isinstance(entries, list) else []


# ----------------------------------------------------------------------------
def nobodys(start: dict, reached: list[str], field: str = "") -> list[str]:
    """Whom a reply to all leaves out for a delivery header, less those
    ``reached`` or in ``field``."""
    return [
        each
        for each in addresses(start.get("others_left_out"))
        if not among(each, reached) and not holds(field, each)
    ]


# ----------------------------------------------------------------------------
def reason_words(reason: object) -> str:
    """Why no copy is kept or the original is not marked, where mailctl
    knew as it planned."""
    return {
        "no_mail_connection": "mailctl has no mail server to keep it on.",
        "no_sent_folder": "mailctl does not know which folder holds sent "
        "mail.",
        "sent_folder_missing": "the folder for sent mail is not there.",
        "sent_folder_parent_only": "the folder for sent mail can only hold "
        "other folders.",
        "mark_unsupported": "this folder can't keep that mark.",
        "original_unknown": "the message this one answers can't be found.",
    }.get(str(reason), "")


# ----------------------------------------------------------------------------
def not_kept(reason: object, sent: bool = False) -> str:
    why = reason_words(reason)
    lacks = "Not" if sent else "Won't be"

    return f"{lacks} kept: {why}" if why else f"{lacks} kept."


# ----------------------------------------------------------------------------
def not_marked(reason: object, sent: bool = False) -> str:
    why = reason_words(reason)
    lacks = "is not" if sent else "won't be"

    return (
        f"The original {lacks} marked: {why}"
        if why
        else f"The original {lacks} marked answered."
    )


@dataclass(frozen=True)
class Rows:
    """The cautions of a review, under the row each is about."""

    sender: tuple[Caution, ...] = ()
    to: tuple[Caution, ...] = ()
    cc: tuple[Caution, ...] = ()
    copy: tuple[Caution, ...] = ()
    subject: tuple[Caution, ...] = ()


# ----------------------------------------------------------------------------
def to_correct(rows: Rows) -> str:
    """The field that Escape goes to from a review: the first whose caution
    says that Escape goes back to it; empty where none does."""
    for field, cautions in (
        ("subject", rows.subject),
        ("from", rows.sender),
        ("to", rows.to),
        ("cc", rows.cc),
    ):
        if any("Esc goes back to" in each.words for each in cautions):
            return field

    return ""


# ----------------------------------------------------------------------------
def review_rows(plan: dict, draft: Draft, kind: Kind = REPLY) -> Rows:
    """What a review cautions, from the plan; and for a Cc the form gave,
    from how the reply began, since a plan says nothing of a field it was
    given."""
    start = draft.start
    source = plan.get("from")
    source = source if isinstance(source, dict) else {}
    to = addresses(plan.get("to"))
    cc = addresses(plan.get("cc"))
    sender: list[Caution] = []
    under_to: list[Caution] = []
    under_cc: list[Caution] = []

    if source.get("documented") == "not_allowed":
        sender.append(
            Caution(
                2,
                "Your host's documentation says it refuses this address. "
                "Esc goes back to choose another.",
                link=one_line(str(source.get("reference") or "")),
            )
        )

    if source.get("header") and source.get("configured") is False:
        sender.append(
            Caution(
                7,
                "The message says it was delivered here "
                f"({one_line(str(source['header']))}), so it looks like "
                "yours. If not, Esc goes back.",
            )
        )

    if (
        draft.stored is not None
        and source.get("configured") is False
        and not source.get("header")
    ):
        sender.append(
            Caution(
                15,
                "This address is the draft's, not one in your settings. Your "
                "host may refuse it. Esc goes back to choose another.",
            )
        )

    if draft.stored is None and "to" not in draft.params:
        under_to += answers_elsewhere(plan, to, "Esc goes back to change To")

        if plan.get("reply_to_unreadable"):
            under_to.append(
                unread_reply_to("Esc goes back to change To if you know it.")
            )

    unread = texts(plan.get("unreadable"))
    where = texts(plan.get("unreadable_in"))
    where += ["to"] * (len(unread) - len(where))
    under_to += not_read(
        [
            each
            for each, field in zip(unread, where, strict=False)
            if field != "cc"
        ],
        "Esc goes back to type the right address in To.",
    )

    if plan.get("only_to_self"):
        under_to.append(
            Caution(
                6, "This goes to nobody but you. Esc goes back to change To."
            )
        )

    unread_cc = [
        each
        for each, field in zip(unread, where, strict=False)
        if field == "cc"
    ]
    lost = addresses(plan.get("left_out"))

    if draft.cc_given:
        unread_cc = texts(start.get("others_unreadable"))
        lost = nobodys(start, [*to, *cc, str(source.get("address") or "")])

    under_cc += not_read(
        unread_cc,
        "Esc goes back to type the right address in Cc, if you have not."
        if draft.cc_given
        else "Esc goes back to type the right address in Cc.",
    )
    under_cc += left_out(lost, start, "Esc goes back to ")
    under_cc += moved_to_cc(
        [each for each in draft.moved if among(each, cc)],
        start,
        "Esc goes back to take",
    )

    copy = plan.get("copy")
    reason = copy.get("reason") if isinstance(copy, dict) else None

    return Rows(
        tuple(sender),
        tuple(under_to),
        tuple(under_cc),
        (Caution(8, kind.no_copy),) if reason is not None else (),
        (
            Caution(
                12,
                "This message has no subject. Esc goes back to add one.",
            ),
        )
        if kind.has_subject and not plan.get("subject")
        else (),
    )


# ############################################################################
# The sheet
# ############################################################################


class Sheet:
    """Rows of a review or an outcome in lines of ``width``: a label, what
    it says, and the cautions about it, the first line of each noted in
    ``marks``."""

    LABEL = 9

    # ------------------------------------------------------------------------
    def __init__(self, width: int):
        self.width = max(20, width)
        self.lines: list[str] = []
        self.marks: list[int] = []

    # ------------------------------------------------------------------------
    @property
    def room(self) -> int:
        return self.width - self.LABEL

    # ------------------------------------------------------------------------
    def say(self, words: str) -> None:
        """A line of its own, across the sheet."""
        self.lines += fold(words, self.width, "")

    # ------------------------------------------------------------------------
    def warn(self, words: str) -> None:
        """A caution about the whole, across the sheet."""
        self.marks.append(len(self.lines))
        first, *rest = fold(words, self.width - 2, "")
        self.lines += [f"! {first}", *(f"  {line}" for line in rest)]

    # ------------------------------------------------------------------------
    def row(self, label: str, lines: list[str]) -> None:
        self.lines += [
            f"{label if index == 0 else '':<{self.LABEL}}{line}"
            for index, line in enumerate(lines or [""])
        ]

    # ------------------------------------------------------------------------
    def words(self, label: str, words: str) -> None:
        self.row(label, fold(words, self.room, ""))

    # ------------------------------------------------------------------------
    def people(self, label: str, people: list) -> None:
        self.row(
            label,
            [line for each in people for line in who(each, self.room)],
        )

    # ------------------------------------------------------------------------
    def caution(self, caution: Caution) -> None:
        self.marks.append(len(self.lines))
        lines = [
            line
            for person in caution.people
            for line in fold(person, self.room, "")
        ]
        lines += fold(caution.words, self.room, "")

        if caution.link:
            lines += fold(caution.link, self.room, "")

        first, *rest = lines
        self.lines.append(f"{'! ':>{self.LABEL}}{first}")
        self.row("", rest) if rest else None

    # ------------------------------------------------------------------------
    def text(self) -> str:
        return "\n".join(self.lines)


# ############################################################################
# What became of it
# ############################################################################


class Outcome(Enum):
    """What an execute's answer says of the reply."""

    SENT = "sent"
    # Sent, and nothing is known of its copy or the original's mark.
    SENT_REST_UNKNOWN = "sent, the rest unknown"
    NOT_SENT = "not sent"
    MAYBE = "may have been sent"

    # ------------------------------------------------------------------------
    @property
    def went(self) -> bool:
        """Whether it is known to have been sent."""
        return self in (Outcome.SENT, Outcome.SENT_REST_UNKNOWN)


# ----------------------------------------------------------------------------
def judge(answer: object, handed_over: bool) -> Outcome:
    """The outcome of ``answer``, a result or what was raised;
    ``handed_over``, mailctl had said the message was sent. ``sent`` null
    is not ``sent`` left out: mailctl leaves it out only where sending never
    began. What is not understood may have been sent."""
    if not isinstance(answer, BaseException):
        return Outcome.SENT

    data = answer.data if isinstance(answer, ApiError) else {"sent": None}

    if handed_over or data.get("sent") is True:
        return Outcome.SENT_REST_UNKNOWN

    if "sent" not in data or data["sent"] is False:
        return Outcome.NOT_SENT

    return Outcome.MAYBE


# ----------------------------------------------------------------------------
def refused_in(exc: ApiError) -> list[str]:
    """The recipients a send was refused for, where it was."""
    if error_code(exc) != "recipients_refused":
        return []

    error = exc.data.get("error")
    fields = error.get("fields") if isinstance(error, dict) else None

    return texts(fields.get("recipients")) if isinstance(fields, dict) else []


@dataclass
class Past:
    """What became of the replies to one message, until the TUI ends:
    when one may have been sent, when one was with the original not marked,
    and whether the last try was not sent. None says anything of the
    others, so each is kept apart."""

    maybe: str = ""
    sent: str = ""
    unsent: bool = False

    # ------------------------------------------------------------------------
    def note(
        self, outcome: Outcome, marked: bool, now: str, to: list[str]
    ) -> None:
        """Remember ``outcome``; ``marked`` says whether nothing is owed
        about the original's mark. Whom it was ``to`` is not kept: the
        original says who that is."""
        self.unsent = outcome is Outcome.NOT_SENT

        if outcome is Outcome.MAYBE:
            self.maybe = now

        elif outcome is not Outcome.NOT_SENT:
            self.maybe = ""
            self.sent = "" if marked else now

    # ------------------------------------------------------------------------
    def earlier(self) -> list[str]:
        """What is still so of the replies before this try."""
        words = []

        if self.maybe:
            words.append(
                f"An earlier reply, at {self.maybe}, may have been sent."
            )

        if self.sent:
            words.append(f"A reply was already sent, at {self.sent}.")

        return words

    # ------------------------------------------------------------------------
    def whole(self) -> list[tuple[str, list[str]]]:
        """Each list of people that :meth:`earlier` names in part, and its
        heading: none, for a reply's names nobody."""
        return []
