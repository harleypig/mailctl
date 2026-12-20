"""The first screen of the Filters, Folders and Account sections.

Filters is today's filter list, as ``filter.list``'s document has it. The
redesign gives each section its own content later; until then, Folders
and Account say they are not built yet, and where the command line does
what they will (#513).
"""

from typing import ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.coordinate import Coordinate
from textual.widgets import DataTable, RichLog, Static

from .apply import FiltersApplyScreen
from .client import ApiError, ApiGone
from .filterview import (
    FilterView,
    cant_edit,
    edit_form,
    finding_marks,
    on_cell,
    then_cell,
    when_cell,
)
from .fit import cut, fill
from .frame import Framed
from .offer import (
    ACCOUNT,
    FILTER_LIST,
    FILTERS,
    FOLDERS,
    bindings,
    list_keys,
    widget_bindings,
)
from .render import failure
from .screens import FiltersAddScreen
from .text import one_line
from .wait import Stopped

__all__ = [
    "AccountScreen",
    "FilterList",
    "FiltersScreen",
    "FoldersScreen",
    "NotBuilt",
]


class FilterList(DataTable):
    """The filters, in the order they run; j and k move, g and G go to the
    first and last (#584)."""

    OWN_KEYS = list_keys(FILTERS)
    BINDINGS: ClassVar[list[BindingType]] = [*widget_bindings(OWN_KEYS)]

    # ------------------------------------------------------------------------
    async def _on_click(self, event: events.Click) -> None:
        # Textual's table selects a row only where the click lands in the
        # column its cursor was last in, so a click anywhere on the
        # highlighted row opens it, as Enter does (#584 4.1).
        meta = event.style.meta

        if meta.get("row") == self.cursor_row and "column" in meta:
            self.cursor_coordinate = Coordinate(
                self.cursor_row, meta["column"]
            )

        await super()._on_click(event)


class FiltersScreen(Framed):
    """The filters in the filter set, in the order the server tries them,
    what each does, which are off, which stop and which cannot run, and
    the server's alerts so far. Enter opens one, read whole (#584)."""

    SCREEN = FILTERS
    SECTION = "filters"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FILTERS)]

    # The list's columns: what the filter is and does share the width, and
    # its number and its state keep theirs, never cut (R19, D5, D7).
    HEADINGS = ("#", "On", "Filter", "When", "Then", "Stop")
    WEIGHTS = (0, 0, 2, 3, 3, 0)
    CAPS = (None, None, 18, None, None, None)

    # Below this width the list drops When; the view has it (D17).
    NARROW = 70

    DEFAULT_CSS = """
    FiltersScreen #filters-heading, FiltersScreen #filters-legend {
        padding: 0 1;
        height: auto;
    }
    FiltersScreen #filters-legend {
        display: none;
    }
    FiltersScreen #filters-legend.shown {
        display: block;
    }
    FiltersScreen #filters {
        height: 1fr;
    }
    FiltersScreen #filters.empty {
        display: none;
    }
    FiltersScreen #alerts {
        height: auto;
        max-height: 6;
        border-top: solid $warning;
        display: none;
    }
    FiltersScreen #alerts.shown {
        display: block;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, ...]] = []
        self.names: list[str] = []
        self.row_styles: list[str] = []
        self.marks: dict[str, str] = {}
        self.heading = ""
        # The filter open over the list, read whole, while it is.
        self.view: FilterView | None = None

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Static("", id="filters-heading", markup=False)
        yield Static(
            "A filter marked stop keeps the mail it takes from the filters "
            "below it.",
            id="filters-legend",
            markup=False,
        )
        yield FilterList(id="filters", cursor_type="row", zebra_stripes=True)
        yield RichLog(id="alerts", markup=False, wrap=True)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.query_one("#filters", DataTable).focus()
        self.mailctl.filters_screen = self

        for words in self.mailctl.alerts:
            self.add_alert(words)

        if self.mailctl.filters is not None:
            self.show_filters(self.mailctl.filters)

        else:
            if self.mailctl.filters_failed:
                self.unread()

            if self.mailctl.filters_words:
                self.show_status(self.mailctl.filters_words)

    # ------------------------------------------------------------------------
    def pane_with_focus(self) -> str:
        """The list, where it has the focus, for Open filter's Enter."""
        focused = self.focused

        return FILTER_LIST if isinstance(focused, FilterList) else ""

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("apply", "open"):
            return bool(self.highlighted())

        if action == "edit":
            return edit_form(self.highlighted_filter()) is not None

        if action == "next_finding":
            return any(name in self.marks for name in self.names)

        return action != "back"

    # ------------------------------------------------------------------------
    def highlighted_filter(self) -> dict:
        """The highlighted filter as ``filter.list`` gave it; empty where
        none is."""
        row = self.query_one("#filters", DataTable).cursor_row
        filters = (self.mailctl.filters or {}).get("filters", [])

        if 0 <= row < len(filters) and isinstance(filters[row], dict):
            return filters[row]

        return {}

    # ------------------------------------------------------------------------
    def action_add(self) -> None:
        """A filter from scratch."""
        self.app.push_screen(FiltersAddScreen())

    # ------------------------------------------------------------------------
    def action_edit(self) -> None:
        """The highlighted filter in the form, filled in from its own
        document, to change it (#523)."""
        if (form := edit_form(self.highlighted_filter())) is not None:
            self.app.push_screen(form)

    # ------------------------------------------------------------------------
    def highlighted(self) -> str:
        """The name of the filter under the cursor; empty where none is."""
        row = self.query_one("#filters", DataTable).cursor_row

        return self.names[row] if 0 <= row < len(self.names) else ""

    # ------------------------------------------------------------------------
    def action_apply(self) -> None:
        """Apply the highlighted filter to mail already here."""
        if name := self.highlighted():
            self.app.push_screen(FiltersApplyScreen(name))

    # ------------------------------------------------------------------------
    def action_open(self) -> None:
        """The highlighted filter, read whole, on a screen of its own."""
        if name := self.highlighted():
            self.app.push_screen(FilterView(name))

    # ------------------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter on a row, or a click on the highlighted one, opens it."""
        event.stop()
        self.action_open()

    # ------------------------------------------------------------------------
    def action_next_finding(self) -> None:
        """The cursor to the next filter marked as unable to run, from the
        top again after the last (D15)."""
        table = self.query_one("#filters", DataTable)
        count = len(self.names)

        for step in range(1, count + 1):
            row = (table.cursor_row + step) % count

            if self.names[row] in self.marks:
                table.move_cursor(row=row)

                return

    # ------------------------------------------------------------------------
    def move_to(self, name: str) -> None:
        """The cursor on the filter ``name``, where it is listed."""
        if name in self.names:
            self.query_one("#filters", DataTable).move_cursor(
                row=self.names.index(name)
            )

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action == "back":
            return (
                "this is the first screen of Filters; 1 to 4 go to a section."
            )

        if action == "apply":
            return "there is no filter to apply."

        if action == "open":
            return "there is no filter to open."

        if action == "edit":
            return cant_edit(self.highlighted_filter())

        if action == "next_finding":
            return "No filter here is marked as unable to run."

        return None

    # ------------------------------------------------------------------------
    def show_filters(self, document: dict) -> None:
        """Lay out ``filter.list``'s document in the order it sends the
        filters, which is the order the server tries them: nothing here
        sorts (#584)."""
        filters = [
            item
            for item in document.get("filters", []) or []
            if isinstance(item, dict)
        ]
        self.marks = finding_marks(document)
        self.names = [str(item.get("name", "")) for item in filters]
        self.rows = [
            (
                one_line(str(item.get("position", ""))),
                on_cell(item, self.marks.get(str(item.get("name", "")), "")),
                one_line(str(item.get("name", ""))),
                when_cell(item),
                then_cell(item),
                "stop" if item.get("stops") else "",
            )
            for item in filters
        ]
        self.row_styles = [
            "dim" if item.get("disabled") else "" for item in filters
        ]
        name = one_line(str(document.get("filterset") or ""))

        if not filters:
            self.heading = (
                f'No filters yet in filter set "{name}". a adds one; or, in '
                "Mail, a makes one from a message."
            )

        else:
            count = sum(1 for each in self.names if each in self.marks)
            self.heading = self.counted(name, len(filters), count)

        self.query_one("#filters", DataTable).set_class(not filters, "empty")
        self.query_one("#filters-legend").set_class(
            any(item.get("stops") for item in filters), "shown"
        )
        self.lay_out()
        self.show_status(
            f"Read {len(filters)} filter{'' if len(filters) == 1 else 's'}."
        )

        if self.view is not None:
            self.view.read()

    # ------------------------------------------------------------------------
    def counted(self, name: str, total: int, marked: int) -> str:
        """Row 2's words, the set's name cut to keep the rest whole."""
        noun = "filter" if total == 1 else "filters"
        rest = f": {total} {noun}, tried from the top down."

        if marked:
            rest += f" {marked} can never run."

        room = max(self.size.width - 2, 40) - len('Filter set ""') - len(rest)

        return f'Filter set "{cut(name, max(room, 3))}"{rest}'

    # ------------------------------------------------------------------------
    def unread(self) -> None:
        """The filters could not be read and none were before."""
        self.heading = "The filters could not be read. Ctrl+R tries again."
        self.query_one("#filters-heading", Static).update(Text(self.heading))

    # ------------------------------------------------------------------------
    def lay_out(self) -> None:
        """The list at the width there is, each cell cut to its column;
        below ``NARROW`` columns, without When."""
        keep = [
            index
            for index, heading in enumerate(self.HEADINGS)
            if heading != "When" or self.size.width >= self.NARROW
        ]
        fill(
            self.query_one("#filters", DataTable),
            [self.HEADINGS[index] for index in keep],
            [(None, [row[index] for index in keep]) for row in self.rows],
            [self.WEIGHTS[index] for index in keep],
            [self.CAPS[index] for index in keep],
            self.row_styles,
        )

        if self.heading and self.mailctl.filters is not None:
            document = self.mailctl.filters
            filters = document.get("filters", []) or []

            if filters:
                self.heading = self.counted(
                    one_line(str(document.get("filterset") or "")),
                    len(filters),
                    sum(1 for each in self.names if each in self.marks),
                )

        self.query_one("#filters-heading", Static).update(Text(self.heading))

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(self.lay_out)

    # ------------------------------------------------------------------------
    def add_alert(self, words: str) -> None:
        log = self.query_one("#alerts", RichLog)
        log.add_class("shown")
        log.write(Text(words))

    # ------------------------------------------------------------------------
    def action_reload(self) -> None:
        self.read_again()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="reload")
    async def read_again(self) -> None:
        """Read the filters again, the wait shown here."""
        try:
            document = await self.ask(
                "filter.list", doing="Reading the filters"
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(failure(exc))

            if self.mailctl.filters is None:
                self.unread()

            return

        self.mailctl.show_filters(document)


class NotBuilt(Framed):
    """A section the redesign has not built yet: what it will hold, and
    what does it until then."""

    WORDS: ClassVar[str]

    DEFAULT_CSS = """
    NotBuilt #not-built {
        height: 1fr;
        padding: 1 2;
    }
    """

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Static(
            self.mailctl.needs_settings or self.WORDS,
            id="not-built",
            markup=False,
        )

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        return action != "back"

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action == "back":
            return (
                "this is the first screen of its section; 1 to 4 go to a "
                "section."
            )

        return None


class FoldersScreen(NotBuilt):
    SCREEN = FOLDERS
    SECTION = "folders"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FOLDERS)]
    WORDS = (
        "Folders are not in the TUI yet. They will be listed here, with how "
        "many messages each holds, to open, create, rename, and show or "
        "hide in webmail.\n\n"
        "Until then, the command line does it: mailctl folder list, and "
        "mailctl help folder for the rest."
    )


class AccountScreen(NotBuilt):
    """Not built yet but for one part: every server alert this session,
    kept here to be read again (R18)."""

    SCREEN = ACCOUNT
    SECTION = "account"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ACCOUNT)]
    WORDS = (
        "The account is not in the TUI yet. Its settings and the checks of "
        "the connection and the mail servers will be here; every server "
        "alert this session is listed below.\n\n"
        "The command line has the checks: mailctl config test, mailctl "
        "server test, and mailctl help server for the rest."
    )

    DEFAULT_CSS = """
    AccountScreen #not-built {
        height: auto;
    }
    AccountScreen #account-alerts {
        height: 1fr;
        padding: 0 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.headed = False

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield from super().compose_body()
        yield RichLog(id="account-alerts", markup=False, wrap=True)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.mailctl.account_screen = self
        log = self.query_one("#account-alerts", RichLog)

        if not self.mailctl.alerts:
            log.write(Text("No server alerts this session."))

        for words in self.mailctl.alerts:
            self.add_alert(words)

    # ------------------------------------------------------------------------
    def add_alert(self, words: str) -> None:
        log = self.query_one("#account-alerts", RichLog)

        if not self.headed:
            self.headed = True
            log.clear()
            log.write(Text("Server alerts this session:"))

        log.write(Text(words))
