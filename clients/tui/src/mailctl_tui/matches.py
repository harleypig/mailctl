"""The add form's match rows: each a header, or the message's text, and
the value to look for in it (#584, the operator's third layer).

A row's header is chosen from one drop-down: the common headers first,
then, where the form came from a message, a divider and that message's
other headers A to Z, each with its value beside it. ``Other header...``
turns the cell into a field to type a name in. The folder a filter moves
mail to is chosen from a drop-down of the same kind (#523).
"""

from collections.abc import Iterable
from typing import Any, ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Input, Select
from textual.widgets._select import SelectOverlay
from textual.widgets.option_list import Option

from .offer import ADD, enter_binding
from .text import one_line

__all__ = [
    "BODY",
    "COMMON",
    "DIVIDER",
    "NEW_FOLDER",
    "NO_FOLDER",
    "OTHER",
    "Choice",
    "FolderSelect",
    "HeaderName",
    "HeaderSelect",
    "ListSelect",
    "MatchRow",
    "MatchValue",
    "choices",
    "folder_choices",
    "valid_name",
]

# The headers most filters are made on, first in every drop-down, in the
# CLI's spelling of them.
COMMON = ("From", "To", "Cc", "Subject", "List-Id")

# The drop-down's values that name no header. Each holds a space, which no
# header's name can, so none is ever taken for one.
BODY = " body"
OTHER = " other"
DIVIDER = " divider"

BODY_WORDS = "Message body"
OTHER_WORDS = "Other header..."

# The folder drop-down's values that name no folder. Each starts with a
# NUL, which no folder's name can hold, so none is ever taken for one.
NO_FOLDER = "\x00 none"
NEW_FOLDER = "\x00 new"

NO_FOLDER_WORDS = "Don't move it"
NEW_FOLDER_WORDS = "New folder..."

# The overlay's width, and the column its values start in, inside its
# border and padding.
OVERLAY_WIDTH = 60
NAME_WIDTH = 17
TEXT_WIDTH = OVERLAY_WIDTH - 4

# A choice: its value, the words in the cell, and the dim words beside it
# in the list.
Choice = tuple[str, str, str]


# ----------------------------------------------------------------------------
def cut(words: str, width: int) -> str:
    return words if len(words) <= width else words[: width - 1] + "…"


# ----------------------------------------------------------------------------
def choices(headers: Iterable[dict] | None, *, body: bool) -> list[Choice]:
    """The drop-down's entries. From a message (``headers`` given): the
    common ones, ``Message body`` and ``Other header...``, a divider, and
    the message's other headers A to Z, each once, with its first value.
    From scratch (``headers`` None): the common ones and ``Other
    header...``, with ``Message body`` only where ``body`` says so."""
    given: dict[str, tuple[str, str]] = {}

    for header in headers or ():
        name = str(header.get("name", ""))

        if name and name.lower() not in given:
            words = one_line(str(header.get("value", "")))
            given[name.lower()] = (name, words)

    def value(name: str) -> str:
        return given.get(name.lower(), ("", ""))[1]

    found: list[Choice] = [(name, name, value(name)) for name in COMMON]

    if headers is not None or body:
        found.append(
            (BODY, BODY_WORDS, "the message's text" if headers else "")
        )

    found.append((OTHER, OTHER_WORDS, "a name you type" if headers else ""))
    common = {name.lower() for name in COMMON}
    rest = sorted(
        (name, words)
        for key, (name, words) in given.items()
        if key not in common
    )
    rest.sort(key=lambda item: item[0].lower())

    if headers is not None and rest:
        found.append((DIVIDER, "─" * (TEXT_WIDTH - 2), ""))
        found += [(name, name, words) for name, words in rest]

    return found


# ----------------------------------------------------------------------------
def folder_choices(folders: list[str]) -> list[Choice]:
    """The folder drop-down's entries: no folder, every folder by its full
    name in the order given, and a folder that does not exist yet, typed
    (#523)."""
    return [
        (NO_FOLDER, NO_FOLDER_WORDS, ""),
        *((name, one_line(name), "") for name in folders),
        (NEW_FOLDER, NEW_FOLDER_WORDS, "a name you type"),
    ]


# ----------------------------------------------------------------------------
def valid_name(name: str) -> bool:
    """RFC 5322's field-name: one or more printable ASCII characters, none
    of them ``:``."""
    return bool(name) and all(
        33 <= ord(char) <= 126 and char != ":" for char in name
    )


class ListSelect(Select[str]):
    """The form's drop-down: a divider no cursor, click or search lands
    on, dim words beside an entry, and an overlay wider than the cell, so
    one form has one kind of drop-down (#584). Typing moves to the entry
    the letters typed are found in, as Textual's ``Select`` does.

    Textual's ``Select`` offers neither a divider nor an option that
    cannot be chosen, so this overrides two of its private set-up methods,
    as Textual 8.2 has them; ``OptionList`` under it does both.
    """

    # What the closed cell says while nothing is chosen, and the width of
    # an entry's own words in the list before the dim words beside it.
    PROMPT: ClassVar[str] = ""
    NAME_WIDTH: ClassVar[int] = NAME_WIDTH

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
    def _setup_variables_for_options(self, options: Iterable[Any]) -> None:
        # No blank entry at the top: nothing chosen shows the prompt in the
        # cell, and the list holds only what can be chosen (#584).
        self._options: list[tuple[Any, Any]] = list(options)
        self._legal_values: set[Any] = {Select.NULL} | {
            value for _, value in self._options
        }

    # ------------------------------------------------------------------------
    def _setup_options_renderables(self) -> None:
        listed: list[Option] = []
        width = self.NAME_WIDTH

        for key, words, beside in self.entries:
            prompt = (
                Text(words, style="dim")
                if key == DIVIDER
                else Text(cut(words, width - 1).ljust(width))
            )

            if beside:
                prompt.append(cut(beside, TEXT_WIDTH - width), style="dim")

            listed.append(Option(prompt, disabled=key == DIVIDER))

        overlay = self.query_one(SelectOverlay)
        overlay.clear_options()
        overlay.add_options(listed)


class HeaderSelect(ListSelect):
    """The header drop-down: the common headers, and where the form came
    from a message, its other headers, each value dim beside it."""

    PROMPT = "choose a header"

    # ------------------------------------------------------------------------
    def message_value(self, key: str) -> str:
        """What the message holds in the header ``key``; empty for none."""
        for each, _, beside in self.entries:
            if each == key and key not in (BODY, OTHER, DIVIDER):
                return beside

        return ""


class FolderSelect(ListSelect):
    """The folder a filter moves mail to: every folder the account has, by
    its full name, and ``New folder...`` to type one it has not (#523)."""

    PROMPT = NO_FOLDER_WORDS.lower()
    NAME_WIDTH = 40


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
    fills the message's value in only while the user has typed none."""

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
        # The header last chosen: a Select says its value changed as it
        # mounts, which is no choice of the user's.
        self.last = header

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        if self.typed:
            yield HeaderName(
                value=self.header or "",
                placeholder="header name",
                classes="header",
            )

        else:
            yield HeaderSelect(self.entries, self.header, classes="header")

        yield MatchValue(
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
        field = HeaderName(placeholder="header name", classes="header")
        await self.mount(field, before=cell)
        await cell.remove()
        self.typed = True
        field.focus()

    # ------------------------------------------------------------------------
    def chose(self, key: str) -> None:
        """A header chosen from the list: the message's value goes in,
        unless the user has typed one of their own (D6)."""
        if key == self.last:
            return

        self.last = key
        field = self.query_one(MatchValue)
        select = self.query_one(HeaderSelect)
        found = select.message_value(key)

        if found and field.value == self.filled:
            field.value = found
            self.filled = found
