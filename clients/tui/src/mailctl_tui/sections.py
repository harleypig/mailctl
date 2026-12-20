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
from textual.widgets import DataTable, RichLog, Static

from .apply import FiltersApplyScreen
from .client import ApiError, ApiGone
from .fit import fill
from .frame import Framed
from .offer import (
    ACCOUNT,
    FILTERS,
    FOLDERS,
    bindings,
    list_keys,
    widget_bindings,
)
from .render import condition, failure, findings, marks, quoted, steps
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


class FiltersScreen(Framed):
    """The filters in the filter set, in the order they run, what each
    does, which cannot fire, and the server's alerts so far."""

    SCREEN = FILTERS
    SECTION = "filters"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FILTERS)]

    # The list's columns: what the filter is and does share the width, and
    # its number and marks keep theirs (R19).
    HEADINGS = ("#", "Filter", "When", "Does", "Marks")
    WEIGHTS = (0, 2, 3, 3, 0)

    DEFAULT_CSS = """
    FiltersScreen #filters {
        height: 1fr;
    }
    FiltersScreen #filter-detail {
        padding: 0 1;
        height: auto;
        max-height: 4;
    }
    FiltersScreen #findings {
        padding: 0 1;
        height: auto;
        max-height: 8;
        color: $warning;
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
    def compose_body(self) -> ComposeResult:
        yield FilterList(id="filters", cursor_type="row", zebra_stripes=True)
        yield Static("", id="filter-detail", markup=False)
        yield Static("", id="findings", markup=False)
        yield RichLog(id="alerts", markup=False, wrap=True)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.rows: list[tuple[str, ...]] = []
        self.names: list[str] = []
        self.query_one("#filters", DataTable).focus()
        self.mailctl.filters_screen = self

        for words in self.mailctl.alerts:
            self.add_alert(words)

        if self.mailctl.filters is not None:
            self.show_filters(self.mailctl.filters)

        elif self.mailctl.filters_words:
            self.show_status(self.mailctl.filters_words)

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action == "apply":
            return bool(self.highlighted())

        if action == "edit":
            return self.editable() is not None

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
    def editable(self) -> dict | None:
        """The highlighted filter's document, the form's to fill in; None
        where there is no filter, or mailctl cannot read it back (D25)."""
        document = self.highlighted_filter().get("document")

        return document if isinstance(document, dict) else None

    # ------------------------------------------------------------------------
    def action_add(self) -> None:
        """A filter from scratch."""
        self.app.push_screen(FiltersAddScreen())

    # ------------------------------------------------------------------------
    def action_edit(self) -> None:
        """The highlighted filter in the form, filled in from its own
        document, to change it (#523)."""
        document = self.editable()

        if document is None:
            return

        self.app.push_screen(
            FiltersAddScreen(
                document=document.get("filter"),
                note=(
                    "Saving changes this filter. It stays where it is in the "
                    "order."
                ),
                editing=str(self.highlighted_filter().get("name", "")),
                actions=document.get("actions")
                if isinstance(document.get("actions"), dict)
                else {},
            )
        )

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
    def why(self, action: str) -> str | None:
        if action == "back":
            return (
                "this is the first screen of Filters; 1 to 4 go to a section."
            )

        if action == "apply":
            return "there is no filter to apply."

        if action == "edit":
            found = self.highlighted_filter()

            if not found:
                return "there is no filter to edit."

            error = found.get("document_error")
            reason = (
                error.get("message") if isinstance(error, dict) else None
            ) or "mailctl cannot read it back."

            return (
                f"Can't edit {quoted(found.get('name', ''))}: "
                f"{one_line(str(reason))}"
            )

        return None

    # ------------------------------------------------------------------------
    def show_filters(self, document: dict) -> None:
        """Lay out ``filter.list``'s document, as it is."""
        filters = document.get("filters", [])
        name = one_line(str(document.get("filterset") or ""))
        # Each row's name as the server has it, for applying it by name.
        self.names = [str(item.get("name", "")) for item in filters]
        self.rows = [
            (
                one_line(str(item.get("position", ""))),
                one_line(str(item.get("name", ""))),
                condition(item),
                steps(item),
                marks(item),
            )
            for item in filters
        ]
        self.lay_out()

        if not filters:
            self.show_status(
                f"No filters yet in filter set {name!r}. 1 finds a message "
                "to make one from."
            )

        else:
            self.show_status(
                f"Filter set {name!r}: {len(filters)} filter(s), in the "
                "order they run."
            )

        self.query_one("#findings", Static).update(
            Text(
                findings(
                    document.get("findings", []),
                    "Filters that cannot fire where they are:",
                )
            )
        )

    # ------------------------------------------------------------------------
    def lay_out(self) -> None:
        """The list at the width there is, each cell cut to its column."""
        fill(
            self.query_one("#filters", DataTable),
            self.HEADINGS,
            [(None, row) for row in self.rows],
            self.WEIGHTS,
        )
        self.show_detail()

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(self.lay_out)

    # ------------------------------------------------------------------------
    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        self.show_detail()

    # ------------------------------------------------------------------------
    def show_detail(self) -> None:
        """The filter under the cursor in full, where its row may be cut:
        its name, when it acts, and what it does."""
        row = self.query_one("#filters", DataTable).cursor_row
        words = ""

        if 0 <= row < len(self.rows):
            _, name, when, does, _ = self.rows[row]
            words = f"{name}: when {when}; does {does}"

        self.query_one("#filter-detail", Static).update(Text(words))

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
