"""Mail's search form, in a popup over it (#584): the filter form's own
matches (:class:`.matches.When`), then the folder to search and how many
messages to list in place of what a filter does.

It opens on the search in force, so a search is changed rather than typed
again. Enter in a field, or Ctrl+S, searches; Ctrl+L lists the folder
whole; Escape closes it and changes nothing.

Opened on a message, its header lists have that message's values to pick
(#639, :mod:`.parts`). mailctl gives the value a pick puts in, so there is
a short wait, which a search asked for meanwhile waits for too.
"""

import re
import time
from email.utils import getaddresses
from typing import ClassVar

from rich.cells import cell_len
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import VerticalScroll
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Input, RadioSet, Select, Static

from . import derived
from .client import ApiError, ApiGone
from .matches import (
    ANYWHERE,
    FILTER_VERSION,
    OTHER_FOLDER,
    Choice,
    FolderCell,
    FolderGroups,
    HeaderName,
    MatchValue,
    RadioChoice,
    SearchFolder,
    When,
    choices,
    go_to,
    row,
    row_css,
    search_folders,
    value_in,
)
from .offer import FIND, bindings, command, enter_binding, key_words
from .parts import PartRow, PartSelect, short_name
from .popup import Popup
from .scroll import ScrollPane
from .wait import SHOW_AFTER, Stopped

__all__ = ["FindField", "FindName", "FindRow", "FindScreen", "FindValue"]

# A search not yet made: the two headers most searched, each left out
# while it is blank, and every one given has to match.
# TODO: #601 - find_first_rows (advanced): a new search's headers
FRESH = {
    "match": "all",
    "terms": [
        {"header": "From", "value": ""},
        {"header": "Subject", "value": ""},
    ],
}

# How many messages a search lists. The usual number is mailctl's own, so
# nothing is sent for it; ALL is sent as null.
USUAL = "usual"
ALL = "all"
# TODO: #601 - find_sizes (advanced): numbers offered
LIMITS: tuple[tuple[str, int | str], ...] = (
    ("the newest, as many as usual", USUAL),
    ("the newest 100", 100),
    ("the newest 500", 500),
    ("the newest 1000", 1000),
    ("every one that matches", ALL),
)

# The popup's lines outside its form, and the menu bar's and the tip and
# status lines it leaves in view: the form scrolls in what is left.
AROUND = 10

# What the line under the form says after a pick or a wait, until the user
# types or picks again.
STOPPED = "Stopped. Type the value yourself, or pick it again."
STOPPED_COMPARISON = "Stopped; the comparison is back as it was."
NOT_READ = "Couldn't read the value. Type it, or pick it again."
NOT_COMPARED = "Couldn't change the comparison; it is back as it was."

# The headers that hold addresses, any of which may hold several; and one
# address by itself, a pattern's ``*`` round it or not.
ADDRESSED = ("from", "to", "cc", "sender", "reply-to")
ONE_ADDRESS = re.compile(r"\**[^\s<>,;*]+@[^\s<>,;*]+\**")

# Every ``Re:`` a subject begins with, and the most of them quoted.
REPLY = re.compile(r"(?:re:\s*)+", re.IGNORECASE)
REPLY_WIDTH = 24


# ----------------------------------------------------------------------------
def headers_of(message: dict | None) -> list[dict] | None:
    """The headers of ``message``, or None where none is shown."""
    if not message:
        return None

    return [
        each for each in message.get("headers") or () if isinstance(each, dict)
    ]


# ----------------------------------------------------------------------------
def advice(header: str, value: str, compare: str, edited: bool) -> str:
    """What a value picked from ``header`` would miss under ``compare``,
    and what to do about it; empty where there is nothing to say."""
    header = header.lower()

    if header == "subject" and compare == ANYWHERE:
        if (reply := REPLY.match(value)) is None:
            return ""

        delete = (
            f"'{reply[0]}'"
            if cell_len(reply[0]) <= REPLY_WIDTH
            else "every 'Re: ' at its start"
        )

        return (
            f"Finds only the replies. Delete {delete} to find the first "
            "message too."
        )

    if header not in ADDRESSED or compare == "is":
        return ""

    pattern = compare != ANYWHERE

    if edited:
        if not value.strip() or ONE_ADDRESS.fullmatch(value.strip()):
            return ""

        return (
            "Keep one address, without its name or < >, between the two *."
            if pattern
            else "Keep one address, without the name or < > around it."
        )

    count = sum("@" in each for _, each in getaddresses([value.strip("*")]))

    if count < 2:
        return ""

    keep = (
        "Keep one, without its name or < >, between the two *."
        if pattern
        else "Keep one, without the name or < > around it."
    )

    return f"Finds only mail with exactly these {count} addresses. {keep}"


class FindField(Input):
    """The folder to search, typed; its Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(FIND, "submit")]


class FindFolder(FolderCell):
    """The folder to search: one of the account's, or one typed."""

    IDENT = "find-folder"
    LIST = SearchFolder
    FIELD = FindField
    TYPING = OTHER_FOLDER
    ALONE = "your default folder"
    TYPED = "the folder's name"

    # ------------------------------------------------------------------------
    def entries(self, folders: FolderGroups) -> list[Choice]:
        return search_folders(folders)


class FindName(HeaderName):
    """A header's name, typed; its Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(FIND, "submit")]


class FindValue(MatchValue):
    """The text a row looks for; its Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(FIND, "submit")]


class FindRow(PartRow):
    """The match row, whose fields' Enter searches."""

    NAME = FindName
    VALUE = FindValue


class FindScreen(Popup):
    """The search ``asked``, as ``mail.search`` takes it, to change and
    run; ``folders`` are the account's, None where they are not known;
    ``message``, the one Mail shows, if any; and ``picks``, which of the
    terms asked hold a value picked from a message and never edited.

    Dismissed with ``search`` or ``clear``, :attr:`asked` then holding
    the search to run, and :attr:`picks` its own, or with None."""

    SCREEN = FIND
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FIND)]

    # As the filter form's: below this width a label goes above its field.
    # TODO: #601 - narrow_below (advanced): labels above fields
    NARROW = 70

    HINT = (
        f"Empty rows are left out. {key_words('ctrl+y')} removes the row "
        "you are in."
    )

    # With a message, by where the focus is: in a value beside a header
    # list, and anywhere else.
    IN_VALUE = f"{key_words('shift+tab')}, Enter lists"
    ELSEWHERE = "Enter on a header lists"
    VALUES = (
        " this message's values to pick. Empty rows are left out. "
        f"{key_words('ctrl+y')} removes this row."
    )

    DEFAULT_CSS = (
        row_css("FindScreen")
        + """
    FindScreen > Vertical > VerticalScroll {
        height: auto;
        margin-top: 1;
    }
    FindScreen #find-in {
        margin: 1 0 0 2;
    }
    FindScreen #find-hint {
        color: $text-muted;
    }
    /* Every line it may say with a message fits two rows; one of fewer
       keeps them, so the form does not move as it changes. */
    FindScreen #find-hint.-message {
        min-height: 2;
    }
    FindScreen #find-hint.-gap {
        color: $warning;
    }
    """
    )

    # ------------------------------------------------------------------------
    def __init__(
        self,
        asked: dict,
        folders: FolderGroups | None,
        message: dict | None = None,
        picks: tuple[int, ...] = (),
    ):
        super().__init__(
            "Find mail",
            [],
            tuple(
                (
                    action,
                    f"{words}  {key_words(str(command(FIND, action).key))}",
                )
                for action, words in (("search", "Search"), ("clear", "Clear"))
            ),
        )
        self.asked: dict = asked
        self.folders = folders
        document = asked.get("filter") or {}
        self.version = document.get("version", FILTER_VERSION)
        self.when = When(
            document.get("criteria") or FRESH,
            headers_of(message),
            blank_rows=True,
            made_of=FindRow,
        )
        self.message = message or {}
        self.picks = picks
        # The comparison the values picked go with; what mailctl has been
        # asked for, each row and its header, and since when; and whether
        # to search once it answers.
        self.fitted = self.when.compare
        self.reading: list[tuple[PartRow, str]] = []
        self.compare_asked = ""
        self.began = 0.0
        self.ticker: Timer | None = None
        self.remembered = False
        # What the last pick or read has to say, and the rows filled whose
        # values may need advice.
        self.said = ""
        self.advised: list[PartRow] = []
        # Whether every row and the hint are there, and whether the message
        # came before they were.
        self.made = False
        self.early = False

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with ScrollPane(can_focus=False):
            yield self.when
            yield from row(
                "Folder",
                FindFolder(self.folders, str(self.asked.get("folder") or "")),
                ident="find-in",
            )
            yield from row(
                "List",
                Select(
                    LIMITS,
                    value=self.limit_asked(),
                    allow_blank=False,
                    id="find-limit",
                ),
            )

        yield Static(
            self.usual(),
            id="find-hint",
            classes="-message" if headers_of(self.message) else "",
            markup=False,
        )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        """Mark the rows whose values came back picked."""
        document: dict = self.asked.get("filter") or {}
        criteria = document.get("criteria") or {}
        carried = self.when.carried
        shown = [
            place
            for place, term in enumerate(criteria.get("terms", []))
            if not any(term is each for each in carried)
        ]

        for place, match in zip(shown, self.part_rows(), strict=False):
            match.picked = match.came_back = place in self.picks

        self.made = True

        if self.early:
            self.show_message()

    # ------------------------------------------------------------------------
    def know(self, message: dict) -> None:
        """The message Mail shows, read after the form was asked for, and
        maybe before its rows are there."""
        if self.message or not message:
            return

        self.message = message
        self.when.entries = choices(headers_of(message))
        self.early = not self.made

        if self.made:
            self.show_message()

    # ------------------------------------------------------------------------
    def show_message(self) -> None:
        for match in self.query(PartRow):
            match.know(self.when.entries)

        self.query_one("#find-hint").set_class(
            bool(headers_of(self.message)), "-message"
        )
        self.changed()

    # ------------------------------------------------------------------------
    def part_rows(self) -> list[PartRow]:
        return [
            match for match in self.when.rows() if isinstance(match, PartRow)
        ]

    # ------------------------------------------------------------------------
    def limit_asked(self) -> int | str:
        if "limit" not in self.asked:
            # TODO: #601 - messages_listed (simple): how many are listed
            return USUAL

        return ALL if self.asked["limit"] is None else self.asked["limit"]

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        """The first value, so what to look for is typed at once."""
        return self.query(MatchValue).first()

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < self.NARROW, "-narrow")
        self.query_one(VerticalScroll).styles.max_height = max(
            3, event.size.height - AROUND
        )

    # ------------------------------------------------------------------------
    def folder(self) -> str:
        """The folder chosen or typed; empty for the default one."""
        value = value_in(self, "#find-folder")

        return "" if value in (None, OTHER_FOLDER) else str(value).strip()

    # ------------------------------------------------------------------------
    def params(self) -> dict:
        """``mail.search``'s parameters, from the form as it stands; no
        ``filter`` where no row has a value, so the folder is listed."""
        params: dict = {}

        if folder := self.folder():
            params["folder"] = folder

        criteria = self.when.criteria()

        if criteria.keys() - {"match", "compare"}:
            params["filter"] = {"version": self.version, "criteria": criteria}

        limit = value_in(self, "#find-limit")

        if limit != USUAL:
            params["limit"] = None if limit == ALL else limit

        return params

    # ------------------------------------------------------------------------
    def changed(self) -> None:
        """Say under the form, first to last: the wait; the first thing a
        row still needs; what the last pick or read has to say; or how the
        form is used."""
        gaps = self.when.gaps()
        waiting = self.wait_words()
        words = (
            waiting
            or (gaps[0][0] if gaps else "")
            or self.said
            or self.advice()
            or self.usual()
        )
        hint = self.query_one("#find-hint", Static)
        hint.update(Text(words))
        hint.set_class(bool(gaps) and not waiting, "-gap")

    # ------------------------------------------------------------------------
    def usual(self) -> str:
        if not headers_of(self.message):
            return self.HINT

        focused = self.focused
        in_value = (
            isinstance(focused, MatchValue)
            and focused.parent is not None
            and bool(focused.parent.query(PartSelect))
        )

        return (self.IN_VALUE if in_value else self.ELSEWHERE) + self.VALUES

    # ------------------------------------------------------------------------
    def advice(self) -> str:
        """The first of the rows' own that there is."""
        rows = self.part_rows()

        for match in self.advised:
            if match in rows and (words := self.advice_on(match)):
                return words

        return ""

    # ------------------------------------------------------------------------
    def advice_on(self, match: PartRow) -> str:
        return advice(
            match.chosen()[1],
            match.text(),
            self.when.compared(),
            not match.holds_pick(),
        )

    # ------------------------------------------------------------------------
    def on_descendant_focus(self) -> None:
        self.changed()

    # ------------------------------------------------------------------------
    def altered(self) -> None:
        """The user has changed the form: a search asked for before that is
        not run, and a wait no row needs any more is over."""
        self.remembered = False

        if self.reading and not self.pending():
            self.end_wait()

        self.changed()

    # ------------------------------------------------------------------------
    def on_when_changed(self, event: When.Changed) -> None:
        event.stop()
        self.altered()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        match = event.input.parent

        if isinstance(event.input, MatchValue) and isinstance(match, PartRow):
            match.edited()

            # Advice taken does not come back as more is typed.
            if match in self.advised and not (
                self.when.compared() == "is" or self.advice_on(match)
            ):
                self.advised.remove(match)

        self.said = ""
        self.altered()

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        self.said = ""
        self.altered()

    # ------------------------------------------------------------------------
    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        if event.radio_set.id == "compare":
            self.read()

        self.altered()

    # ------------------------------------------------------------------------
    # A value picked
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def on_part_row_picked(self, event: PartRow.Picked) -> None:
        event.stop()
        match = event.row
        self.said = ""
        self.advised = []

        if (
            not event.with_value
            and match.message_header()
            and (not match.text())
        ):
            name = short_name(match.message_header())
            self.said = (
                f"{name} chosen without its value. To pick the value: "
                f"{key_words('shift+tab')}, Enter, Right, Enter."
            )

        self.read()
        self.altered()

    # ------------------------------------------------------------------------
    def read(self) -> None:
        """Ask mailctl for every value picked and not here yet, and for
        those that no longer go with the comparison, which it alone can
        give (#689)."""
        compare = self.when.compared()
        asked = [
            (match, match.message_header())
            for match in self.part_rows()
            if match.waits() or (match.follows() and compare != self.fitted)
        ]

        if not asked:
            self.fitted = compare
            self.end_wait()

        elif asked != self.reading or compare != self.compare_asked:
            if not self.reading:
                self.began = time.monotonic()
                self.ticker = self.set_interval(0.1, self.changed)

            self.said = ""
            self.reading = asked
            self.compare_asked = compare
            self.read_values(compare, asked)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="values")
    async def read_values(
        self, compare: str, asked: list[tuple[PartRow, str]]
    ) -> None:
        params = derived.value_params(
            derived.like_params(self.message),
            self.version,
            compare,
            [header for _match, header in asked],
        )

        try:
            document = await self.ask(
                "mail.search",
                params,
                doing="Reading values from the message",
                since=self.began,
            )

        except Stopped:
            self.not_read(STOPPED, STOPPED_COMPARISON)

        except (ApiError, ApiGone) as exc:
            if derived.declined(exc):
                self.not_read(
                    derived.NO_PASSWORD, derived.NO_PASSWORD_COMPARISON
                )

                return

            picked = self.not_read(NOT_READ, NOT_COMPARED)
            heading, then = (
                derived.READ_FAILED if picked else derived.COMPARISON_FAILED
            )
            self.mailctl.failed(self, exc, heading, self.said, then=then)

        else:
            self.fitted = compare
            self.put_in(derived.values_in(document))

    # ------------------------------------------------------------------------
    def put_in(self, values: dict[str, str]) -> None:
        """Put the values read in the rows still waiting for them, then
        run the search asked for meanwhile, unless there is something to
        read first."""
        pending = self.pending()
        self.end_wait(answered=True)

        for match, header in pending:
            value = values.get(header.lower())
            shows = value is not None and derived.shows(value)
            match.fill(value if value is not None and shows else "")

            if value is None:
                self.said = NOT_READ

            elif not shows:
                self.said = derived.CANT_SHOW

            elif match not in self.advised:
                self.advised.append(match)

        search = self.remembered and not (self.said or self.advice())
        self.remembered = False
        self.changed()

        if search:
            self.action_search()

    # ------------------------------------------------------------------------
    def not_read(self, picked: str, compared: str) -> bool:
        """No values came. A row picked keeps its header, with no value;
        and where a value it had goes with the comparison before, that is
        put back. Say ``picked`` or ``compared``, and return whether it was
        ``picked``."""
        pending = [match for match, _header in self.pending()]
        waited = [match for match in pending if match.waits()]
        self.end_wait(answered=True)
        self.remembered = False

        for match in waited:
            match.awaited = False

        if len(waited) < len(pending):
            self.when.query_one("#compare", RadioChoice).put_back(self.fitted)

        else:
            self.fitted = self.when.compared()

        self.said = picked if waited else compared
        self.changed()

        return bool(waited)

    # ------------------------------------------------------------------------
    def pending(self) -> list[tuple[PartRow, str]]:
        """What was asked for that is still wanted: a row typed in since,
        or removed, wants nothing."""
        rows = self.part_rows()

        return [
            (match, header)
            for match, header in self.reading
            if match in rows and (match.waits() or match.follows())
        ]

    # ------------------------------------------------------------------------
    def end_wait(self, answered: bool = False) -> None:
        """Take the wait's line away, and stop asking unless mailctl has
        ``answered``."""
        if self.ticker is not None:
            self.ticker.stop()
            self.ticker = None

        if not answered:
            self.workers.cancel_group(self, "values")

        self.reading = []

    # ------------------------------------------------------------------------
    def wait_words(self) -> str:
        """The wait's line: at once where a search waits too, else only
        once it has lasted a moment."""
        elapsed = time.monotonic() - self.began
        pending = self.pending()

        if not pending or (elapsed < SHOW_AFTER and not self.remembered):
            return ""

        what = (
            f"{short_name(pending[0][1])}'s value"
            if len(pending) == 1
            else f"{len(pending)} values"
        )
        doing = "Will search with" if self.remembered else "Reading"

        return f"{doing} {what} ... {int(elapsed)} s  Esc stops it"

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_search()

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        if ident == "search":
            self.action_search()

        elif ident == "clear":
            self.action_clear()

        else:
            self.dismiss(None)

    # ------------------------------------------------------------------------
    def action_search(self) -> None:
        """Run the search; or, where a row needs something, go to it; or,
        while a value picked is still to come, run it once it has."""
        if gaps := self.when.gaps():
            go_to(gaps[0][1])

            return

        if self.pending():
            self.remembered = True
            self.changed()

            return

        self.asked = self.params()
        self.picks = self.picks_now()
        self.dismiss("search")

    # ------------------------------------------------------------------------
    def picks_now(self) -> tuple[int, ...]:
        """Which of the criteria's terms hold a value as it was picked."""
        terms = [
            match
            for _number, match in self.when.used_rows()
            if match.chosen()[0] != "body"
        ]

        return tuple(
            place
            for place, match in enumerate(terms)
            if isinstance(match, PartRow) and match.holds_pick()
        )

    # ------------------------------------------------------------------------
    def action_clear(self) -> None:
        """Drop the criteria and the number: the folder's newest, as the
        tree lists them."""
        folder = self.folder()
        self.asked = {"folder": folder} if folder else {}
        self.picks = ()
        self.dismiss("clear")

    # ------------------------------------------------------------------------
    async def action_add_match(self) -> None:
        await self.when.add_row()

    # ------------------------------------------------------------------------
    def action_remove_match(self) -> None:
        if (match := self.when.focused_row()) is not None:
            self.when.remove_row(match)
