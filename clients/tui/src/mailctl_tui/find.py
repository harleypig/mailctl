"""Mail's search form, in a popup over it (#584): the filter form's own
matches (:class:`.matches.When`), then the folder to search and how many
messages to list in place of what a filter does.

It opens on the search in force, so a search is changed rather than typed
again. Enter in a field, or Ctrl+S, searches; Ctrl+L lists the folder
whole; Escape closes it and changes nothing.
"""

from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import VerticalScroll
from textual.widget import Widget
from textual.widgets import Input, Select, Static

from .matches import (
    FILTER_VERSION,
    OTHER_FOLDER,
    FolderGroups,
    HeaderName,
    MatchRow,
    MatchValue,
    SearchFolder,
    When,
    go_to,
    row,
    row_css,
    search_folders,
    value_in,
)
from .offer import FIND, bindings, command, enter_binding, key_words
from .popup import Popup

__all__ = ["FindField", "FindName", "FindRow", "FindScreen", "FindValue"]

# A search not yet made: the two headers most searched, each left out
# while it is blank, and every one given has to match.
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


class FindField(Input):
    """The folder to search, typed; its Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(FIND, "submit")]


class FindName(HeaderName):
    """A header's name, typed; its Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(FIND, "submit")]


class FindValue(MatchValue):
    """The text a row looks for; its Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(FIND, "submit")]


class FindRow(MatchRow):
    """The filter form's match row, whose fields' Enter searches."""

    NAME = FindName
    VALUE = FindValue


class FindScreen(Popup):
    """The search ``asked``, as ``mail.search`` takes it, to change and
    run; ``folders`` are the account's, None where they are not known.

    Dismissed with ``search`` or ``clear``, :attr:`asked` then holding
    the search to run, or with None."""

    SCREEN = FIND
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FIND)]

    # As the filter form's: below this width a label goes above its field.
    NARROW = 70

    HINT = (
        f"Empty rows are left out. {key_words('ctrl+y')} removes the row "
        "you are in."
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
    FindScreen #find-hint.-gap {
        color: $warning;
    }
    """
    )

    # ------------------------------------------------------------------------
    def __init__(self, asked: dict, folders: FolderGroups | None):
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
        self.asked = asked
        self.folders = folders
        document = asked.get("filter") or {}
        self.version = document.get("version", FILTER_VERSION)
        self.when = When(
            document.get("criteria") or FRESH,
            blank_rows=True,
            made_of=FindRow,
        )

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with VerticalScroll(can_focus=False):
            yield self.when
            yield from row(
                "Folder",
                self.folder_cell(str(self.asked.get("folder") or "")),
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

        yield Static(self.HINT, id="find-hint", markup=False)

    # ------------------------------------------------------------------------
    def limit_asked(self) -> int | str:
        if "limit" not in self.asked:
            return USUAL

        return ALL if self.asked["limit"] is None else self.asked["limit"]

    # ------------------------------------------------------------------------
    def folder_cell(self, folder: str) -> Widget:
        """The folders to choose from; a field to type in where they are
        not known, or ``folder`` is not among them."""
        if self.folders is not None and (
            not folder or any(folder in group for group in self.folders)
        ):
            return SearchFolder(
                search_folders(self.folders), folder or None, id="find-folder"
            )

        return FindField(
            value=folder, placeholder="your default folder", id="find-folder"
        )

    # ------------------------------------------------------------------------
    async def type_folder(self) -> None:
        """``Other folder...`` chosen: a field to type its name in takes
        the list's place, with the focus."""
        field = FindField(placeholder="the folder's name", id="find-folder")
        await self.query_one("#find-folder").remove()
        await self.query_one("#find-in").mount(field)
        field.focus()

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
        """Name the first thing a row still needs, or say what blank rows
        do."""
        gaps = self.when.gaps()
        hint = self.query_one("#find-hint", Static)
        hint.update(Text(gaps[0][0] if gaps else self.HINT))
        hint.set_class(bool(gaps), "-gap")

    # ------------------------------------------------------------------------
    def on_when_changed(self, event: When.Changed) -> None:
        event.stop()
        self.changed()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        self.changed()

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value == OTHER_FOLDER:
            self.run_worker(self.type_folder())

        self.changed()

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
        """Run the search; or, where a row needs something, go to it."""
        if gaps := self.when.gaps():
            go_to(gaps[0][1])

            return

        self.asked = self.params()
        self.dismiss("search")

    # ------------------------------------------------------------------------
    def action_clear(self) -> None:
        """Drop the criteria and the number: the folder's newest, as the
        tree lists them."""
        folder = self.folder()
        self.asked = {"folder": folder} if folder else {}
        self.dismiss("clear")

    # ------------------------------------------------------------------------
    async def action_add_match(self) -> None:
        await self.when.add_row()

    # ------------------------------------------------------------------------
    def action_remove_match(self) -> None:
        if (match := self.when.focused_row()) is not None:
            self.when.remove_row(match)
