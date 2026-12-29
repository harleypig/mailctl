"""The match rows of the filter form and the search form: each a header,
or the message's text, and the value to look for in it (#584, the
operator's third layer); and :class:`When`, the half of a form that holds
them, which both forms share.

A row's header is chosen from one drop-down: the common headers first,
then, where the form came from a message, a divider and that message's
other headers A to Z, each with its value beside it. ``Other header...``
turns the cell into a field to type a name in. The folder a filter moves
mail to is chosen from a drop-down of the same kind (#523).
"""

from collections.abc import Collection, Iterable
from typing import Any, ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.dom import DOMNode
from textual.message import Message
from textual.reactive import var
from textual.widget import Widget
from textual.widgets import Button, Input, Label, RadioSet, Select, Static
from textual.widgets._select import SelectCurrent, SelectOverlay
from textual.widgets.option_list import Option

from . import render
from .fit import cut
from .offer import ADD, enter_binding, key_words
from .text import one_line
from .themes import Radio

__all__ = [
    "ANYWHERE",
    "BODY",
    "COMMON",
    "DIVIDER",
    "FILTER_VERSION",
    "NEW_FOLDER",
    "NEW_SUBFOLDER",
    "NO_FOLDER",
    "OTHER",
    "OTHER_FOLDER",
    "Choice",
    "FindingOverlay",
    "FolderCell",
    "FolderGroups",
    "FolderSelect",
    "HeaderName",
    "HeaderSelect",
    "ListSelect",
    "MatchRow",
    "MatchValue",
    "RadioChoice",
    "SearchFolder",
    "When",
    "choices",
    "folder_choices",
    "go_to",
    "grouped",
    "row",
    "row_css",
    "search_folders",
    "split_criteria",
    "valid_name",
    "value_in",
]

# The filter document's format, as the API reads ``filter`` (mailctl's
# filter document, version 1). The TUI writes one for a search or a filter
# the user fills in; one the API hands back keeps its own version.
FILTER_VERSION = 1

# The comparison a form from a message opens with, whose values it has: the
# part of each header that mailctl matches on, or the header as it is.
ANYWHERE = "contains"

# The headers most filters are made on, first in every drop-down, in the
# CLI's spelling of them.
# TODO: #601 - common_headers (simple): headers listed first
COMMON = ("From", "To", "Cc", "Subject", "List-Id")

# The drop-down's values that name no header. Each holds a space, which no
# header's name can, so none is ever taken for one.
BODY = " body"
OTHER = " other"

# The line between two groups of a drop-down, of headers or of folders: a
# value neither can have, for the space and for the NUL.
DIVIDER = "\x00 divider"

BODY_WORDS = "Message body"
OTHER_WORDS = "Other header..."

# The folder drop-down's values that name no folder. Each starts with a
# NUL, which no folder's name can hold, so none is ever taken for one.
NO_FOLDER = "\x00 none"
NEW_FOLDER = "\x00 new"
NEW_SUBFOLDER = "\x00 new subfolder"
OTHER_FOLDER = "\x00 other"

NO_FOLDER_WORDS = "Don't move it"
NEW_FOLDER_WORDS = "New folder..."
NEW_SUBFOLDER_WORDS = "New subfolder..."
OTHER_FOLDER_WORDS = "Other folder..."

# Beside them: short enough for one row beside a scroll bar.
TYPE_IT = "you type it"
IN_A_FOLDER = "in a folder"
ONLY_FOLDERS = "only folders"

# The overlay's width, and the column its values start in, inside its
# border and padding.
# TODO: #601 - dropdown_width (advanced): an open drop-down
OVERLAY_WIDTH = 60
NAME_WIDTH = 17
TEXT_WIDTH = OVERLAY_WIDTH - 4

# The columns an entry has beside a scroll bar and its own padding, so that
# each is one line with a scroll bar or without (#639).
LINE_WIDTH = TEXT_WIDTH - 4

# A choice: its value, the words in the cell, and the dim words beside it
# in the list.
Choice = tuple[str, str, str]


LINE: Choice = (DIVIDER, "─" * LINE_WIDTH, "")

# The account's folders, the server's own and the user's
# (``tree.folder_groups``).
FolderGroups = tuple[list[str], list[str]]


# ----------------------------------------------------------------------------
def choices(headers: Iterable[dict] | None) -> list[Choice]:
    """The drop-down's entries: the common ones, ``Message body`` and
    ``Other header...``; from a message (``headers`` given), a divider
    and the message's other headers A to Z after them, each once, with
    its first value."""
    given: dict[str, tuple[str, str]] = {}

    for header in headers or ():
        name = str(header.get("name", ""))

        if name and name.lower() not in given:
            words = one_line(str(header.get("value", "")))
            given[name.lower()] = (name, words)

    def value(name: str) -> str:
        return given.get(name.lower(), ("", ""))[1]

    found: list[Choice] = [(name, name, value(name)) for name in COMMON]

    found.append((BODY, BODY_WORDS, "the message's text" if headers else ""))

    found.append((OTHER, OTHER_WORDS, "a name you type" if headers else ""))
    common = {name.lower() for name in COMMON}
    rest = sorted(
        (name, words)
        for key, (name, words) in given.items()
        if key not in common
    )
    rest.sort(key=lambda item: item[0].lower())

    if headers is not None and rest:
        found.append(LINE)
        found += [(name, name, words) for name, words in rest]

    return found


# ----------------------------------------------------------------------------
def grouped(
    folders: FolderGroups,
    after_server: tuple[Choice, ...] = (),
    only: Collection[str] = (),
) -> list[Choice]:
    """Every folder by its full name: the server's own, with
    ``after_server`` below them, a divider, then the user's; no divider
    with nothing on either side of it (#584). Beside each of ``only``, that
    it holds only folders (#711)."""
    server, user = (
        [
            (name, one_line(name), ONLY_FOLDERS if name in only else "")
            for name in group
        ]
        for group in folders
    )
    server += after_server

    return [*server, *([LINE] if server and user else []), *user]


# ----------------------------------------------------------------------------
def folder_choices(
    folders: FolderGroups,
    subfolders: bool = False,
    only: Collection[str] = (),
) -> list[Choice]:
    """The folder drop-down's entries: no folder, every folder, and a
    folder that does not exist yet, typed (#523), which comes before the
    user's, so it is reached without passing them all (#584); after it,
    with ``subfolders``, one inside another folder (#634). ``only`` is
    :func:`grouped`'s."""
    new: list[Choice] = [(NEW_FOLDER, NEW_FOLDER_WORDS, TYPE_IT)]

    if subfolders:
        new.append((NEW_SUBFOLDER, NEW_SUBFOLDER_WORDS, IN_A_FOLDER))

    return [
        (NO_FOLDER, NO_FOLDER_WORDS, ""),
        *grouped(folders, tuple(new), only),
    ]


# ----------------------------------------------------------------------------
def search_folders(folders: FolderGroups) -> list[Choice]:
    """The search's folder drop-down's entries: every folder, and one not
    listed, typed."""
    return [
        *grouped(folders),
        (OTHER_FOLDER, OTHER_FOLDER_WORDS, TYPE_IT),
    ]


# ----------------------------------------------------------------------------
def valid_name(name: str) -> bool:
    """RFC 5322's field-name: one or more printable ASCII characters, none
    of them ``:``."""
    return bool(name) and all(
        33 <= ord(char) <= 126 and char != ":" for char in name
    )


class FindingOverlay(SelectOverlay):
    """The open list of a :class:`ListSelect`; ``names`` are its entries in
    full, and ``noted`` the places of those with a note beside them that
    typing does not search (#711). While the letters last typed are found in
    no entry, Enter chooses nothing and the list's bottom edge says
    ``unfound``. The words go there because an open list covers the lines
    where its form or popup shows messages (#683)."""

    DEFAULT_CSS = """
    FindingOverlay {
        border-subtitle-color: $warning;
        border-subtitle-style: bold;
    }
    /* The row Enter would not take is drawn as in a list without the
       focus. */
    FindingOverlay.-missed:focus > .option-list--option-highlighted {
        color: $block-cursor-blurred-foreground;
        background: $block-cursor-blurred-background;
        text-style: $block-cursor-blurred-text-style;
    }
    """

    missed: var[bool] = var(False)

    # ------------------------------------------------------------------------
    def __init__(
        self, names: list[str], unfound: str, noted: Collection[int] = ()
    ):
        super().__init__()
        self.names = names
        self.noted = noted
        self.unfound = unfound
        self.waiting = ""
        # The letters last typed, kept when Textual forgets them, for
        # Backspace; the entry they find; and where the highlight was
        # before them.
        self.typed = ""
        self.found: int | None = None
        self.before: int | None = None

    # ------------------------------------------------------------------------
    def _find_search_match(self, query: str) -> int | None:
        if not self.typed or not query.startswith(self.typed):
            self.before = self.highlighted

        found = self.look_for(query)
        self.typed = query
        self.found = found
        self.missed = found is None

        return found

    # ------------------------------------------------------------------------
    def look_for(self, query: str) -> int | None:
        """The entry ``query`` is found in, if any."""
        found = super()._find_search_match(query)

        # A note comes after every name, so one is found only where no name
        # as listed is.
        if (
            found is not None
            and found in self.noted
            and query.lower() not in self.names[found].lower()
        ):
            found = None

        if found is None:
            # A long name is listed with part of it cut out, so search the
            # full names too.
            found = next(
                (
                    index
                    for index, name in enumerate(self.names)
                    if query.lower() in name.lower()
                ),
                None,
            )

        return found

    # ------------------------------------------------------------------------
    def validate_highlighted(self, highlighted: int | None) -> int | None:
        # Textual calls this each time the highlight is put somewhere, by a
        # key, a click or letters found, even where it already was.
        self.missed = False

        if highlighted != self.found:
            self.typed = self._search_query = ""

        return super().validate_highlighted(highlighted)

    # ------------------------------------------------------------------------
    def watch_missed(self, missed: bool) -> None:
        self.border_subtitle = self.unfound if missed else ""
        self.set_class(missed, "-missed")

    # ------------------------------------------------------------------------
    def watch_has_focus(self, value: bool) -> None:
        super().watch_has_focus(value)
        self.typed = ""

        if value and self.waiting:
            waiting, self.waiting = self.waiting, ""
            self.find(waiting)

    # ------------------------------------------------------------------------
    def find(self, letters: str) -> None:
        """Go to the entry ``letters`` find, as typing them here does.
        Without the focus, the list keeps them until it has it, since gaining
        the focus forgets the letters typed."""
        if not self.has_focus:
            self.waiting += letters

            return

        self._search_reset_timer.reset()
        self.search(self._search_query + letters)

    # ------------------------------------------------------------------------
    def search(self, letters: str) -> None:
        """Go to the entry that ``letters``, all that is typed, find."""
        self._search_query = letters
        index = self._find_search_match(letters)

        if index is not None:
            self.select(index)

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """Backspace takes off the last letter typed and searches for the
        rest; with none left, the highlight is where it was before them."""
        if event.key != "backspace":
            return

        event.stop()

        if not self.typed:
            return

        before = self.before

        if left := self.typed[:-1]:
            self.search(left)
            self.before = before

        else:
            self.typed = self._search_query = ""
            self.highlighted = before

    # ------------------------------------------------------------------------
    def action_select(self) -> None:
        if not self.missed:
            super().action_select()


class ListSelect(Select[str]):
    """The form's drop-down: a divider no cursor, click or search lands
    on, dim words beside an entry, and an overlay wider than the cell, so
    one form has one kind of drop-down (#584). Typing moves to the entry
    the letters typed are found in, as Textual's ``Select`` does; letters
    found in none choose nothing (:class:`FindingOverlay`).

    Textual's ``Select`` offers neither a divider nor an option that
    cannot be chosen, though the ``OptionList`` under it does, so this
    overrides two of its private set-up methods. It overrides ``compose`` to
    use :class:`FindingOverlay`. All three are as Textual 8.2 has them.
    """

    # What the closed cell says while nothing is chosen, what the list says
    # of letters found in no entry, and the width of an entry's own words in
    # the list before the dim words beside it.
    PROMPT: ClassVar[str] = ""
    UNFOUND: ClassVar[str] = "No folder here has that name."
    NAME_WIDTH: ClassVar[int] = NAME_WIDTH
    OVERLAY: ClassVar[type[FindingOverlay]] = FindingOverlay

    DEFAULT_CSS = f"""
    ListSelect > SelectOverlay {{
        width: {OVERLAY_WIDTH};
        constrain: inside inside;
    }}
    """

    # ------------------------------------------------------------------------
    def __init__(self, entries: list[Choice], value: str | None, **kwargs):
        self.entries = entries
        super().__init__(
            [(words, key) for key, words, _ in entries],
            prompt=self.PROMPT,
            value=value if value is not None else Select.NULL,
            **kwargs,
        )

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield SelectCurrent(self.prompt)
        yield self.OVERLAY(
            [words for _, words, _ in self.entries],
            self.UNFOUND,
            [
                index
                for index, (_, _, beside) in enumerate(self.entries)
                if beside == ONLY_FOLDERS
            ],
        ).data_bind(compact=Select.compact)

    # ------------------------------------------------------------------------
    def _setup_variables_for_options(self, options: Iterable[Any]) -> None:
        # No blank entry at the top: nothing chosen shows the prompt in the
        # cell, and the list holds only what can be chosen (#584).
        # As text: a folder or an address may read as markup.
        self._options: list[tuple[Any, Any]] = [
            (Text(words), key) for words, key in options
        ]
        self._legal_values: set[Any] = {Select.NULL} | {
            value for _, value in self._options
        }

    # ------------------------------------------------------------------------
    def width_beside(self, beside: str) -> int:
        """The width of an entry's own words with ``beside`` after them."""
        return self.NAME_WIDTH

    # ------------------------------------------------------------------------
    def fitted(self, words: str, width: int) -> str:
        """An entry's own words, in ``width`` columns of the list."""
        return cut(words, width)

    # ------------------------------------------------------------------------
    def _setup_options_renderables(self) -> None:
        listed: list[Option] = []

        for key, words, beside in self.entries:
            width = self.width_beside(beside)
            prompt = (
                Text(words, style="dim")
                if key == DIVIDER
                else Text(self.fitted(words, width - 1))
            )

            if beside:
                prompt.append(" " * (width - prompt.cell_len))
                prompt.append(cut(beside, LINE_WIDTH - width), style="dim")

            listed.append(Option(prompt, disabled=key == DIVIDER))

        overlay = self.query_one(SelectOverlay)
        overlay.clear_options()
        overlay.add_options(listed)


class HeaderSelect(ListSelect):
    """The header drop-down: the common headers, and where the form came
    from a message, its other headers, each value dim beside it."""

    PROMPT = "choose a header"
    UNFOUND = "No header here has that name."

    # ------------------------------------------------------------------------
    def message_value(self, key: str) -> str:
        """What the message holds in the header ``key``; empty for none."""
        for each, _, beside in self.entries:
            if each == key and key not in (BODY, OTHER, DIVIDER):
                return beside

        return ""


class FolderSelect(ListSelect):
    """The folder a filter moves mail to: every folder the account has, by
    its full name, ``New folder...`` to type one it has not (#523), and
    ``New subfolder...``, which opens a popup and is never the value."""

    PROMPT = NO_FOLDER_WORDS.lower()
    NAME_WIDTH = 40

    class SubfolderAsked(Message):
        """``New subfolder...`` was chosen."""

    # ------------------------------------------------------------------------
    def on_select_overlay_update_selection(
        self, event: SelectOverlay.UpdateSelection
    ) -> None:
        if self.entries[event.option_index][0] != NEW_SUBFOLDER:
            return

        event.stop()
        event.prevent_default()
        self.focus()
        self.expanded = False
        self.post_message(self.SubfolderAsked())


class SearchFolder(ListSelect):
    """The folder to search: every folder the account has, by its full
    name, and ``Other folder...`` to type one."""

    PROMPT = "your default folder"
    NAME_WIDTH = 40


class FolderCell(Horizontal):
    """A form's folder: the list of the account's folders, or, once its
    entry ``TYPING`` is chosen, a field to type a name in with a
    button back to the list (#584).

    What was last chosen and what was last typed are both kept while the
    form is open, so going from one to the other and back loses neither;
    the form's value is the one that shows. ``folders`` None, there is no
    list to go to, so the field stands alone. The list or the field has
    the id ``IDENT``."""

    IDENT: ClassVar[str]
    LIST: ClassVar[type[ListSelect]]
    FIELD: ClassVar[type[Input]]
    TYPING: ClassVar[str]
    # What the field says while empty: opened with no list to choose from,
    # and typed in place of the list.
    ALONE: ClassVar[str] = ""
    TYPED: ClassVar[str]

    DEFAULT_CSS = """
    FolderCell {
        width: 1fr;
        height: auto;
    }
    FolderCell > Input, FolderCell > Select {
        width: 1fr;
    }
    FolderCell > Button {
        margin-left: 1;
    }
    """

    class Switched(Message):
        """The list has given way to the field, or the field to the
        list."""

    # ------------------------------------------------------------------------
    def __init__(self, folders: FolderGroups | None, folder: str):
        super().__init__()
        self.folders = folders
        listed = self.lists(folder)
        self.chosen = folder if listed else ""
        self.typed = "" if listed else folder
        self.typing = not listed

    # ------------------------------------------------------------------------
    def entries(self, folders: FolderGroups) -> list[Choice]:
        """The list's entries."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def lists(self, folder: str) -> bool:
        """Whether the list can show ``folder``, or no folder; one that is
        not in it is typed, so it shows as it is and not as a blank."""
        return self.folders is not None and (
            not folder or any(folder in group for group in self.folders)
        )

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield self.cell()
        back = Button("Choose from the list", classes="to-list", compact=True)
        back.display = self.typing and self.folders is not None

        yield back

    # ------------------------------------------------------------------------
    def cell(self) -> Widget:
        if self.typing or self.folders is None:
            return self.FIELD(
                value=self.typed,
                placeholder=self.ALONE if self.folders is None else self.TYPED,
                id=self.IDENT,
            )

        return self.LIST(
            self.entries(self.folders), self.chosen or None, id=self.IDENT
        )

    # ------------------------------------------------------------------------
    async def switch(self, typing: bool) -> None:
        """Show the field, or the list."""
        self.typing = typing
        old = self.query_one(f"#{self.IDENT}")

        if isinstance(old, Input):
            self.typed = old.value

        await old.remove()
        await self.mount(self.cell(), before=0)
        self.show_button()
        self.post_message(self.Switched())

    # ------------------------------------------------------------------------
    def show_button(self) -> None:
        self.query_one(".to-list").display = (
            self.typing and self.folders is not None
        )

    # ------------------------------------------------------------------------
    async def know(self, folders: FolderGroups) -> None:
        """The account's folders, read after the form opened: a field
        nobody is in, holding nothing the list cannot show, becomes the
        list; any other keeps its text and gains the way to it."""
        self.folders = folders
        field = self.query_one(f"#{self.IDENT}", Input)

        if field.has_focus or not self.lists(field.value):
            self.show_button()

            return

        self.chosen = field.value
        await self.switch(typing=False)
        self.typed = ""

    # ------------------------------------------------------------------------
    async def on_select_changed(self, event: Select.Changed) -> None:
        if event.value != self.TYPING:
            self.chosen = (
                event.value
                if isinstance(event.value, str) and event.value != NO_FOLDER
                else ""
            )

            return

        await self.switch(typing=True)
        self.query_one(f"#{self.IDENT}").focus()

    # ------------------------------------------------------------------------
    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Back to the list, open, on the folder last chosen from it."""
        event.stop()
        await self.switch(typing=False)
        select = self.query_one(f"#{self.IDENT}", ListSelect)
        select.focus()
        self.call_after_refresh(select.action_show_overlay)


class RadioChoice(RadioSet):
    """One of a few values, each a radio button: ``options`` its words and
    its value, ``value`` the one on (#584), or none where it names none of
    them. On one line where they all fit, else one under the other.

    Textual's keys: the arrows move, Space or Enter chooses."""

    GAP = 2

    DEFAULT_CSS = f"""
    RadioChoice > Radio {{
        width: auto;
        margin-right: {GAP};
    }}
    RadioChoice.-line {{
        layout: horizontal;
    }}
    """

    # ------------------------------------------------------------------------
    def __init__(self, options: list[tuple[str, str]], value: str, **kwargs):
        self.options = {
            key: Radio(words, value=key == value) for words, key in options
        }
        super().__init__(*self.options.values(), **kwargs)

    # ------------------------------------------------------------------------
    @property
    def value(self) -> str:
        """The value of the button that is on, or empty where none is."""
        return next(
            (key for key, each in self.options.items() if each.value), ""
        )

    # ------------------------------------------------------------------------
    def put_back(self, value: str) -> None:
        """Turn the button for ``value`` on, as the form's doing and not
        the user's: no ``Changed`` is posted."""
        for key, each in self.options.items():
            with each.prevent(Radio.Changed):
                each.value = key == value

            if each.value:
                self._pressed_button = each

    # ------------------------------------------------------------------------
    def on_focus(self) -> None:
        # Textual starts on the first button, whichever is on; its index
        # for none, -1, would be the last.
        self._selected = max(self.pressed_index, 0)

    # ------------------------------------------------------------------------
    def on_resize(self) -> None:
        size = self.content_size
        needed = sum(
            each.get_content_width(size, size) + self.GAP
            for each in self.options.values()
        )
        self.set_class(needed <= size.width, "-line")


class HeaderName(Input):
    """The header cell once ``Other header...`` is chosen: a name typed;
    its Enter saves, as every field's does."""

    BINDINGS: ClassVar = [*enter_binding(ADD, "submit")]


class MatchValue(Input):
    """The text a row looks for; its Enter saves, as every field's does."""

    BINDINGS: ClassVar = [*enter_binding(ADD, "submit")]


class MatchRow(Horizontal):
    """One match: the header cell, the value, and ``Remove``.

    ``filled`` is the value the form last put in, so choosing a header
    fills the message's value in only while the user has typed none;
    ``anywhere``, the one it has for "appears anywhere in it"; and
    ``wanted``, whether the row is empty until mailctl gives its value.
    ``NAME`` and ``VALUE`` are the fields it is made of, whose Enter is
    the form's, and ``HEADER`` its drop-down."""

    NAME: ClassVar[type[HeaderName]] = HeaderName
    VALUE: ClassVar[type[MatchValue]] = MatchValue
    HEADER: ClassVar[type[HeaderSelect]] = HeaderSelect

    DEFAULT_CSS = """
    MatchRow {
        height: auto;
        margin-left: 2;
    }
    MatchRow > HeaderSelect, MatchRow > HeaderName {
        width: 22;
    }
    MatchRow > MatchValue {
        width: 1fr;
    }
    MatchRow > Button {
        margin-left: 1;
        min-width: 8;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        entries: list[Choice],
        header: str | None = None,
        value: str = "",
        typed: bool = False,
    ):
        super().__init__(classes="match")
        self.entries = entries
        self.header = header
        self.value = value
        self.typed = typed
        self.filled = value
        self.anywhere = value
        self.wanted = False
        # The header last chosen: a Select says its value changed as it
        # mounts, which is no choice of the user's.
        self.last = header

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        if self.typed:
            yield self.NAME(
                value=self.header or "",
                placeholder="header name",
                classes="header",
            )

        else:
            yield self.HEADER(self.entries, self.header, classes="header")

        yield self.VALUE(
            value=self.value, placeholder="text to look for", classes="value"
        )
        yield Button("Remove", classes="remove", compact=True)

    # ------------------------------------------------------------------------
    def chosen(self) -> tuple[str, str]:
        """The row's header as ``(kind, name)``: kind ``none``, ``header``,
        ``body`` or ``typed``."""
        cell = self.query_one(".header")

        if isinstance(cell, HeaderName):
            return "typed", cell.value.strip()

        value = cell.value if isinstance(cell, HeaderSelect) else Select.NULL

        if value is Select.NULL or value in (OTHER, DIVIDER):
            return "none", ""

        if value == BODY:
            return "body", BODY_WORDS

        return "header", str(value)

    # ------------------------------------------------------------------------
    def text(self) -> str:
        return self.query_one(MatchValue).value

    # ------------------------------------------------------------------------
    async def type_name(self) -> None:
        """``Other header...`` chosen: the cell becomes a field to type the
        name in, with the focus. Back to the list is by a new row (D9)."""
        cell = self.query_one(HeaderSelect)
        field = self.NAME(placeholder="header name", classes="header")
        await self.mount(field, before=cell)
        await cell.remove()
        self.typed = True
        field.focus()

    # ------------------------------------------------------------------------
    def fill(self, value: str) -> None:
        """Put in a value of the form's, not the user's."""
        self.query_one(MatchValue).value = value
        self.filled = value
        self.wanted = False

    # ------------------------------------------------------------------------
    def message_header(self) -> str:
        """The row's header, where it was chosen from the list and the
        message holds it; else empty."""
        kind, name = self.chosen()

        if kind != "header":
            return ""

        return name if self.query_one(HeaderSelect).message_value(name) else ""

    # ------------------------------------------------------------------------
    def untouched(self) -> bool:
        """Whether the row's value is the form's own, for a header of the
        message, so that it follows the comparison (#689)."""
        return (
            self.text() == self.filled
            and bool(self.filled or self.wanted)
            and bool(self.message_header())
        )

    # ------------------------------------------------------------------------
    def chose(self, key: str, ask: bool = False) -> None:
        """A header chosen from the list: the message's value goes in,
        unless the user has typed one of their own (D6). With ``ask``,
        mailctl has to give the value, and the row is ``wanted`` until it
        does."""
        if key == self.last:
            return

        self.last = key
        self.wanted = False
        found = self.query_one(HeaderSelect).message_value(key)

        if found and self.text() == self.filled:
            self.anywhere = found
            self.fill("" if ask else found)
            self.wanted = ask


# ############################################################################
# The half of a form that says which mail
# ############################################################################


# ----------------------------------------------------------------------------
def row_css(screen: str) -> str:
    """How ``screen`` lays out the rows :func:`row` makes: the label
    beside its field, or above it while the screen is ``-narrow``."""
    return f"""
    {screen} .row {{
        height: auto;
        margin-left: 2;
    }}
    {screen} .row > Label {{
        width: 14;
        padding: 0 1 0 0;
    }}
    {screen} .row > Input, {screen} .row > Select, {screen} .carried {{
        width: 1fr;
    }}
    {screen}.-narrow .row {{
        layout: vertical;
    }}
    {screen}.-narrow .row > Label {{
        width: 100%;
    }}
    """


# ----------------------------------------------------------------------------
def row(label: str, widget, ident: str | None = None) -> ComposeResult:
    """A form row: the label, then the field it names."""
    with Horizontal(classes="row", id=ident):
        yield Label(label)
        yield widget


# ----------------------------------------------------------------------------
def value_in(node: DOMNode, selector: str) -> object:
    """The value of the control ``selector`` finds in ``node``, or None
    where it is not there or nothing is chosen."""
    found = node.query(selector)

    if not found:
        return None

    widget = found.first()

    if isinstance(widget, Select):
        return None if widget.value is Select.NULL else widget.value

    return getattr(widget, "value", None)


# ----------------------------------------------------------------------------
def go_to(widget: Widget) -> None:
    """Focus ``widget`` and bring it into view."""
    widget.focus(scroll_visible=False)
    widget.call_after_refresh(widget.scroll_visible, animate=False)


# ----------------------------------------------------------------------------
def split_criteria(
    terms: list, body: list, entries: list[Choice]
) -> tuple[list[tuple[str | None, str, bool]], list[dict], list]:
    """A filter document's terms and body values, as rows of the form, in
    the order they came, and what no row can hold, carried unchanged: a
    value that would not show as itself, or a name no header has (4.3).

    A row is ``(header, value, typed)``: ``header`` the drop-down's value,
    or the name typed where the list does not hold it."""
    rows: list[tuple[str | None, str, bool]] = []
    carried: list[dict] = []
    carried_body: list = []
    listed = {
        key.lower(): key
        for key, _, _ in entries
        if key not in (BODY, OTHER, DIVIDER)
    }

    for term in terms:
        header = term.get("header") if isinstance(term, dict) else None
        value = term.get("value") if isinstance(term, dict) else None

        if (
            not isinstance(header, str)
            or not valid_name(header)
            or not isinstance(value, str)
            or one_line(value) != value
        ):
            carried.append(term)

        elif header.lower() in listed:
            rows.append((listed[header.lower()], value, False))

        else:
            rows.append((header, value, True))

    for value in body:
        if isinstance(value, str) and one_line(value) == value:
            rows.append((BODY, value, False))

        else:
            carried_body.append(value)

    return rows, carried, carried_body


class When(Vertical):
    """Which mail a form is about: whether any match will do or every one
    must, how each value is compared, and the matches, which can be added
    and removed. What no match can show is carried as it came and shown.

    With ``blank_rows``, a match with no value is left out rather than
    wanted: a search's. ``made_of`` is the row the form's matches are.
    With ``asks``, the values come from a message, and mailctl gives the
    ones to go with any comparison but "appears anywhere in it" (#689)."""

    class Wanted(Message):
        """A header was chosen whose value mailctl has to give."""

    class Changed(Message):
        """A match was added or removed; ``said``, what was done, where
        the form should say so."""

        # --------------------------------------------------------------------
        def __init__(self, said: str = ""):
            super().__init__()
            self.said = said

    DEFAULT_CSS = """
    When {
        height: auto;
    }
    When #matches {
        height: auto;
    }
    When.-single .remove {
        display: none;
    }
    When #add-match {
        margin-left: 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        criteria: dict,
        headers: list[dict] | None = None,
        *,
        blank_rows: bool = False,
        made_of: type[MatchRow] = MatchRow,
        asks: bool = False,
    ):
        super().__init__()
        self.asks = asks
        self.blank_rows = blank_rows
        self.made_of = made_of
        given = dict(criteria)
        # TODO: #601 - filter_match (simple): a new filter's any or all
        self.match = given.pop("match", "any")
        # TODO: #601 - filter_compare (simple): a new filter's comparison
        self.compare = given.pop("compare", "contains")
        self.entries = choices(headers)
        self.given, self.carried, self.carried_body = split_criteria(
            given.pop("terms", []), given.pop("body", []), self.entries
        )
        # Anything else in the criteria goes back as it came.
        self.carried_rest = given

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield from row(
            "Mail matches",
            RadioChoice(
                [
                    ("when any row below matches", "any"),
                    ("when every row below matches", "all"),
                ],
                self.match if self.match in ("any", "all") else "any",
                id="match",
            ),
        )
        yield from row(
            "In every row",
            RadioChoice(
                [
                    ("the value appears anywhere in it", ANYWHERE),
                    ("the value is the whole of it", "is"),
                    (
                        "the value is a pattern (* and ?) for all of it",
                        "matches",
                    ),
                ],
                self.compare
                if self.compare in ("contains", "is", "matches")
                else "contains",
                id="compare",
            ),
        )

        with Vertical(id="matches"):
            for header, value, typed in self.given or [(None, "", False)]:
                yield self.made_of(self.entries, header, value, typed)

        yield Button(
            f"Add a match  {key_words('ctrl+n')}",
            id="add-match",
            compact=True,
        )

        if self.carried or self.carried_body or self.carried_rest:
            yield from row(
                "Also, as sent",
                Static(
                    Text(self.carried_words()),
                    id="carried",
                    classes="carried",
                    markup=False,
                ),
            )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.mark_single()

    # ------------------------------------------------------------------------
    def mark_single(self) -> None:
        """The only match offers no Remove."""
        self.set_class(len(self.rows()) == 1, "-single")

    # ------------------------------------------------------------------------
    def carried_words(self) -> str:
        """What no row holds: the tests it carries, then each criterion
        that is no header or body test, as it came."""
        words = []

        if self.carried or self.carried_body:
            words.append(
                render.criteria(
                    {
                        "match": self.match,
                        "compare": self.compare,
                        "terms": self.carried,
                        "body": self.carried_body,
                    }
                )
            )

        words += [
            f"{one_line(str(key))}: {render.quoted(value)}"
            for key, value in self.carried_rest.items()
        ]

        return "; ".join(words)

    # ------------------------------------------------------------------------
    def rows(self) -> list[MatchRow]:
        """The matches, but for one just added whose fields are not made
        yet, and one on its way out: its own change follows either."""
        # A removed row stays in the DOM until its fields have left it, each
        # in its own time, so its value can be gone while its header is
        # still there. ``display`` is False from the moment it is removed.
        return [
            match
            for match in self.query(MatchRow).results(MatchRow)
            if match.display and match.query(".header")
        ]

    # ------------------------------------------------------------------------
    def compared(self) -> str:
        """How each value is compared, as the form has it now."""
        return self.query_one("#compare", RadioChoice).value

    # ------------------------------------------------------------------------
    def untouched_rows(self) -> list[MatchRow]:
        return [match for match in self.rows() if match.untouched()]

    # ------------------------------------------------------------------------
    def used_rows(self) -> list[tuple[int, MatchRow]]:
        """The matches that count, each with its number from the top."""
        return [
            (number, match)
            for number, match in enumerate(self.rows(), 1)
            if match.text().strip() or not self.blank_rows
        ]

    # ------------------------------------------------------------------------
    def gaps(self) -> list[tuple[str, Widget]]:
        """What the matches still need, top to bottom: the words that say
        so, and the field to go to (#584 6)."""
        found: list[tuple[str, Widget]] = []
        body = False

        for match in self.rows():
            kind, header = match.chosen()
            match.query_one(".header").set_class(
                kind == "typed" and not valid_name(header), "-invalid"
            )

        for number, match in self.used_rows():
            kind, header = match.chosen()
            cell = match.query_one(".header")
            body = body or kind == "body"
            known = kind in ("header", "body") or valid_name(header)

            if kind == "none" or (kind == "typed" and not header):
                found.append((f"Needs a header on row {number}.", cell))

            elif not known:
                found.append(
                    (
                        f"Row {number}'s header name can't hold spaces or "
                        "':'.",
                        cell,
                    )
                )

            if not match.text().strip():
                found.append(
                    (
                        f"Needs a value for {header}."
                        if known and header
                        else f"Needs a value on row {number}.",
                        match.query_one(MatchValue),
                    )
                )

        if body and self.compared() != ANYWHERE:
            found.append(
                (
                    "A body row needs 'appears anywhere in it'.",
                    self.query_one("#compare"),
                )
            )

        return found

    # ------------------------------------------------------------------------
    def criteria(self) -> dict:
        """The criteria: a term for each header row and a ``body`` value
        for each body row, in row order, then what was carried."""
        terms: list[dict] = []
        body: list[str] = []

        for _number, match in self.used_rows():
            kind, header = match.chosen()

            if kind == "body":
                body.append(match.text())

            else:
                terms.append({"header": header, "value": match.text()})

        criteria = {
            **self.carried_rest,
            "match": value_in(self, "#match"),
            "compare": self.compared(),
        }

        if terms := terms + self.carried:
            criteria["terms"] = terms

        if body := body + self.carried_body:
            criteria["body"] = body

        return criteria

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        select = event.select

        # A row on its way out may have lost its value already (``rows``).
        if (
            isinstance(select, HeaderSelect)
            and isinstance(match := select.parent, MatchRow)
            and match.display
        ):
            if event.value == OTHER:
                self.run_worker(match.type_name())

            elif isinstance(event.value, str):
                match.chose(
                    event.value, self.asks and self.compared() != ANYWHERE
                )

                if match.wanted:
                    self.post_message(self.Wanted())

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()

        if event.button.id == "add-match":
            self.run_worker(self.add_row())

        elif isinstance(match := event.button.parent, MatchRow):
            self.remove_row(match)

    # ------------------------------------------------------------------------
    def focused_row(self) -> MatchRow | None:
        node: DOMNode | None = self.screen.focused

        while node is not None and node is not self:
            if isinstance(node, MatchRow):
                return node

            node = node.parent

        return None

    # ------------------------------------------------------------------------
    async def add_row(self) -> None:
        """One more match, empty, its header cell focused and in view."""
        match = self.made_of(self.entries)
        await self.query_one("#matches").mount(match)
        self.mark_single()
        go_to(match.query_one(".header"))
        self.post_message(self.Changed())

    # ------------------------------------------------------------------------
    def remove_row(self, match: MatchRow) -> None:
        """Remove a match, the focus going to the next row's header, or
        the previous one's where it was the last (D11, D12)."""
        rows = self.rows()

        if len(rows) <= 1 or match not in rows:
            return

        index = rows.index(match)
        rest = rows[index + 1 :] or rows[:index][-1:]
        kind, header = match.chosen()
        named = header if kind != "none" and header else "empty"
        said = f"Removed the {one_line(named)} match."

        match.remove()
        go_to(rest[0].query_one(".header"))
        self.call_after_refresh(self.removed, said)

    # ------------------------------------------------------------------------
    def removed(self, said: str) -> None:
        self.mark_single()
        self.post_message(self.Changed(said))
