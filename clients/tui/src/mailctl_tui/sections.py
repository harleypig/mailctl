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
from textual.containers import Vertical
from textual.coordinate import Coordinate
from textual.message import Message
from textual.widgets import DataTable, RichLog, Rule, Static

from . import tips
from .apply import FiltersApplyScreen
from .client import ApiError, ApiGone
from .filterview import (
    FilterText,
    broken,
    cant_edit,
    edit_form,
    finding_marks,
    has_source,
    on_cell,
    readable,
    then_cell,
    view_lines,
    when_cell,
)
from .fit import cut, fill
from .frame import Framed
from .offer import (
    ACCOUNT,
    CANT_EDIT,
    FILTER_LIST,
    FILTER_PANE,
    FILTER_STEPS,
    FILTERS,
    FOLDERS,
    bindings,
    command,
    list_keys,
    widget_bindings,
)
from .popup import Popup
from .screens import FiltersAddScreen
from .text import one_line
from .wait import Stopped

__all__ = [
    "AccountScreen",
    "CantEditScreen",
    "FilterList",
    "FiltersScreen",
    "FoldersScreen",
    "ListEdge",
    "NotBuilt",
]


class FilterList(DataTable):
    """The filters, in the order they run; j and k move, g and G go to the
    first and last, and Left and Right to the filter before and after, as
    on the pane under it (#584)."""

    OWN_KEYS = (*list_keys(FILTERS), *FILTER_STEPS)
    BINDINGS: ClassVar[list[BindingType]] = [*widget_bindings(OWN_KEYS)]

    # ------------------------------------------------------------------------
    async def _on_click(self, event: events.Click) -> None:
        # Textual's table selects a row only where the click lands in the
        # column its cursor was last in, so a click anywhere on the
        # highlighted row opens it, as Enter does (#584 4.1).
        meta = event.style.meta

        if event.chain >= 2:
            # A double click edits the filter, as e does, where the
            # double_click_filter setting says to; else it does no more
            # than its first click did (#584).
            event.prevent_default()
            screen = self.screen

            if (
                isinstance(screen, Framed)
                and screen.mailctl.prefs.double_click_filter
                and meta.get("row") == self.cursor_row
            ):
                await self.app.run_action("edit", screen)

            return

        if meta.get("row") == self.cursor_row and "column" in meta:
            self.cursor_coordinate = Coordinate(
                self.cursor_row, meta["column"]
            )

        await super()._on_click(event)


class ListEdge(Rule):
    """The line between the filter list and the filter under it, which a
    drag moves, and a double click puts back under the last filter. Heavy
    while the pointer is on it, it is being dragged, or the filter under
    it has the focus, as Mail's line over the message is (#584)."""

    # A press on it must not start a text selection.
    ALLOW_SELECT = False

    DEFAULT_CSS = """
    ListEdge {
        pointer: ns-resize;
    }
    """

    class Drag(Message):
        """The line is being dragged: ``y`` is the pointer's row on the
        screen, ``None`` once the button is let go; ``start`` on the
        press."""

        def __init__(self, y: int | None, start: bool = False) -> None:
            super().__init__()
            self.y = y
            self.start = start

    class Reset(Message):
        """A double click: the line back under the last filter."""

    # ------------------------------------------------------------------------
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.hot = False
        self.dragging = False
        self.pane_focused = False

    # ------------------------------------------------------------------------
    def restyle(self) -> None:
        self.line_style = (
            "heavy"
            if self.hot or self.dragging or self.pane_focused
            else "solid"
        )

    # ------------------------------------------------------------------------
    def on_enter(self, event: events.Enter) -> None:
        self.hot = True
        self.restyle()

    # ------------------------------------------------------------------------
    def on_leave(self, event: events.Leave) -> None:
        self.hot = False
        self.restyle()

    # ------------------------------------------------------------------------
    def on_mouse_down(self, event: events.MouseDown) -> None:
        event.stop()
        self.capture_mouse()
        self.dragging = True
        self.restyle()
        self.post_message(self.Drag(event.screen_y, start=True))

    # ------------------------------------------------------------------------
    def on_mouse_move(self, event: events.MouseMove) -> None:
        # Keyed on the press seen, as Mail's divider is.
        if self.dragging:
            event.stop()
            self.post_message(self.Drag(event.screen_y))

    # ------------------------------------------------------------------------
    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self.dragging:
            event.stop()
            self.end()
            self.post_message(self.Drag(None))

    # ------------------------------------------------------------------------
    def on_click(self, event: events.Click) -> None:
        event.stop()

        if event.chain >= 2:
            self.post_message(self.Reset())

    # ------------------------------------------------------------------------
    def end(self) -> None:
        """The drag is over, let go or called off."""
        if self.dragging:
            self.dragging = False
            self.release_mouse()
            self.restyle()


class CantEditScreen(Popup):
    """Why the filter asked to be edited cannot be, over Filters; Enter,
    Escape or a click on Close closes it, and the focus goes back where
    it was (#584)."""

    SCREEN = CANT_EDIT
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CANT_EDIT)]

    # ------------------------------------------------------------------------
    def __init__(self, item: dict):
        super().__init__(command(FILTERS, "edit").description.rstrip("."), [])
        self.item = item
        self.lines = [("cant-edit-why", cant_edit(item))]

        # Such a filter is shown under the list only as its code.
        if has_source(item):
            self.lines.append(
                (
                    "cant-edit-code",
                    "Its code, as the mail server stores it, is shown "
                    "under the list.",
                )
            )


class FiltersScreen(Framed):
    """The filters in the filter set, in the order the server tries them,
    what each does, which are off, which stop and which cannot run, and
    the server's alerts so far; under them, the filter highlighted, read
    whole, following the highlight as it moves (#584)."""

    SCREEN = FILTERS
    SECTION = "filters"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FILTERS)]
    TIPS = tips.FILTERS_TIPS

    # The list's columns: what the filter is and does share the width, and
    # its number and its state keep theirs, never cut (R19, D5, D7).
    HEADINGS = ("#", "On", "Filter", "When", "Then", "Stop")
    WEIGHTS = (0, 0, 2, 3, 3, 0)
    CAPS = (None, None, 18, None, None, None)

    # Below this width the list drops When; the pane has it (D17).
    NARROW = 70

    # The fewest rows the list is given: its heading and one filter.
    FEWEST = 2

    # The list over the filter, a line between them as Mail has between
    # its list and the message. The line sits under the last filter, so
    # the filter gets the room; the list never takes more than half the
    # room the two share, and the line moves within that (#584).
    DEFAULT_CSS = """
    FiltersScreen #filters-heading {
        padding: 0 1;
        height: auto;
    }
    FiltersScreen #filter-panes {
        height: 1fr;
    }
    FiltersScreen #filters {
        height: 2;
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
    FiltersScreen #between {
        margin: 0;
        color: $border-blurred;
    }
    FiltersScreen #filter-view {
        height: 1fr;
        scrollbar-gutter: stable;
        overflow-x: hidden;
    }
    FiltersScreen #filter-text {
        width: 100%;
        text-wrap: nowrap;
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
        # The filter the pane shows, by name, and whether its code is.
        self.shown = ""
        self.code_shown = False
        # The form an edit opened: it may rename the filter.
        self.form: FiltersAddScreen | None = None
        # The list's height where a drag of the line began, while it goes
        # on.
        self.drag_from: int | None = None

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Static("", id="filters-heading", markup=False)

        with Vertical(id="filter-panes"):
            yield FilterList(
                id="filters", cursor_type="row", zebra_stripes=True
            )
            yield RichLog(id="alerts", markup=False, wrap=True)
            yield ListEdge(id="between")

            with FilterText(id="filter-view"):
                yield Static("", id="filter-text", markup=False)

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

            else:
                self.draw()

            if self.mailctl.filters_words:
                self.show_filters_words(
                    self.mailctl.filters_words,
                    not (
                        self.mailctl.filters_failed
                        or self.mailctl.needs_settings
                    ),
                )

    # ------------------------------------------------------------------------
    def show_filters_words(self, words: str, waiting: bool) -> None:
        """What came of reading the filters before this screen asked: a
        wait, the settings a first run needs, or a failure to see."""
        if waiting:
            self.put_status(words, self.WAITING)

        elif self.mailctl.needs_settings:
            self.show_prompt(words)

        else:
            self.show_status(words, attention=self.mailctl.filters_failed)

    # ------------------------------------------------------------------------
    def pane_with_focus(self) -> str:
        """The list or the filter under it, whichever has the focus."""
        focused = self.focused

        if isinstance(focused, FilterList):
            return FILTER_LIST

        return FILTER_PANE if isinstance(focused, FilterText) else ""

    # ------------------------------------------------------------------------
    def on_descendant_focus(self) -> None:
        # The line over the filter is heavy while the filter has the focus,
        # as Mail's over the message is; Esc's use follows the focus.
        edge = self.query_one(ListEdge)
        edge.pane_focused = self.pane_with_focus() == FILTER_PANE
        edge.restyle()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("apply", "open"):
            return bool(self.highlighted())

        if action == "edit":
            # One that cannot be edited says why in a popup, so the key,
            # the menu and the command list all open it (#584).
            return bool(self.highlighted())

        if action == "next_finding":
            return any(self.broken_rows())

        if action == "code":
            # One mailctl cannot read back shows only its code (#584).
            item = self.highlighted_filter()

            return has_source(item) and readable(item)

        if action in ("previous", "next"):
            return self.step_to(action) is not None

        if action == "back":
            return (
                self.drag_from is not None
                or self.pane_with_focus() == FILTER_PANE
            )

        return True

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
        document, to change it (#523); one mailctl cannot read back, why
        not, in a popup (#584)."""
        item = self.highlighted_filter()

        if (form := edit_form(item)) is not None:
            self.form = form
            self.app.push_screen(form)

        elif item:
            self.app.push_screen(CantEditScreen(item))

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
        """The filter highlighted, to read: the focus to the pane under
        the list, which already shows it."""
        if self.highlighted():
            self.query_one(FilterText).focus()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """From the filter, back to the list; while the line is dragged,
        the line back where it was."""
        if self.drag_from is not None:
            self.cancel_drag()

            return

        self.query_one("#filters", DataTable).focus()

    # ------------------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter on a row, or a click on the highlighted one, opens it."""
        event.stop()
        self.action_open()

    # ------------------------------------------------------------------------
    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        """The pane follows the highlight."""
        event.stop()
        self.draw()

    # ------------------------------------------------------------------------
    def step_to(self, action: str) -> int | None:
        """The row Left or Right goes to; None past either end."""
        row = self.query_one("#filters", DataTable).cursor_row
        row += 1 if action == "next" else -1

        return row if 0 <= row < len(self.names) else None

    # ------------------------------------------------------------------------
    def action_previous(self) -> None:
        if (row := self.step_to("previous")) is not None:
            self.query_one("#filters", DataTable).move_cursor(row=row)

    # ------------------------------------------------------------------------
    def action_next(self) -> None:
        if (row := self.step_to("next")) is not None:
            self.query_one("#filters", DataTable).move_cursor(row=row)

    # ------------------------------------------------------------------------
    def action_code(self) -> None:
        """Show the code, its heading scrolled into view; or hide it, the
        scroll left where it was."""
        self.code_shown = not self.code_shown
        heading = self.draw()
        self.refresh_bindings()

        if heading is not None:
            scroll = self.query_one(FilterText)
            self.call_after_refresh(scroll.scroll_to, y=heading, animate=False)

    # ------------------------------------------------------------------------
    def broken_rows(self) -> list[bool]:
        """Whether each row's filter is broken, as the heading counts."""
        filters = (self.mailctl.filters or {}).get("filters", []) or []

        return [
            isinstance(item, dict) and broken(item, self.marks)
            for item in filters
        ]

    # ------------------------------------------------------------------------
    def action_next_finding(self) -> None:
        """The cursor to the next broken filter, from the top again after
        the last (D15): the ones the heading counts."""
        table = self.query_one("#filters", DataTable)
        rows = self.broken_rows()
        count = len(rows)

        for step in range(1, count + 1):
            row = (table.cursor_row + step) % count

            if rows[row]:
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
            return "No filter here is broken."

        if action == "code":
            if not self.highlighted():
                return "there is no filter to show."

            if has_source(self.highlighted_filter()):
                return (
                    "mailctl can't read this filter back, so its code is "
                    "all it shows."
                )

            return "mailctl doesn't send a filter's code yet."

        if action in ("previous", "next") and not self.names:
            return "there is no filter to go to."

        if action == "previous":
            return "This is the first filter."

        if action == "next":
            return "This is the last filter."

        return None

    # ------------------------------------------------------------------------
    def show_filters(self, document: dict) -> None:
        """Lay out ``filter.list``'s document in the order it sends the
        filters, which is the order the server tries them: nothing here
        sorts (#584). The filter shown stays highlighted, under its new
        name where an edit renamed it."""
        was = self.shown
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
        self.heading = self.counted(document)
        self.query_one("#filters", DataTable).set_class(not filters, "empty")
        self.lay_out()
        self.show_status(
            f"Read {len(filters)} filter{'' if len(filters) == 1 else 's'}."
        )
        renamed = self.form.editing if self.form is not None else None

        if was and was not in self.names and renamed in self.names:
            self.shown = str(renamed)
            self.move_to(self.shown)

        elif was in self.names:
            self.move_to(was)

        elif was:
            self.show_status(
                f'"{one_line(was)}" is no longer in the filter set.'
            )

        self.draw()

    # ------------------------------------------------------------------------
    def counted(self, document: dict) -> str:
        """Row 2's words: the set's name, cut to keep the counts whole; how
        many filters, and how many are broken, where any is (#584, the
        operator's fifth note)."""
        name = one_line(str(document.get("filterset") or ""))
        filters = [
            item
            for item in document.get("filters", []) or []
            if isinstance(item, dict)
        ]
        count = sum(1 for item in filters if broken(item, self.marks))
        total = len(filters)
        rest = f" ({total} filter{'' if total == 1 else 's'}"
        rest += f", {count} broken)" if count else ")"
        room = max(self.size.width - 2, 40) - len("Filter set: ") - len(rest)

        return f"Filter set: {cut(name, max(room, 3))}{rest}"

    # ------------------------------------------------------------------------
    def unread(self) -> None:
        """The filters could not be read and none were before."""
        self.heading = "The filters could not be read. Ctrl+R tries again."
        self.query_one("#filters-heading", Static).update(Text(self.heading))
        self.draw()

    # ------------------------------------------------------------------------
    def pane_width(self) -> int:
        region = self.query_one(FilterText).scrollable_content_region

        return (region.width or self.app.size.width - 2) - 1

    # ------------------------------------------------------------------------
    def draw(self) -> int | None:
        """The pane: the filter highlighted at the width there is, at its
        top and its code hidden, but where mailctl cannot read it back,
        when it is another filter than was shown (D13); or, with none, why
        not. The line the code's heading is on, where it is shown."""
        item = self.highlighted_filter()
        name = self.highlighted()
        scroll = self.query_one(FilterText)
        text = self.query_one("#filter-text", Static)
        heading = None

        if name != self.shown:
            self.shown = name
            self.code_shown = False
            scroll.scroll_home(animate=False)

        if name:
            lines, heading = view_lines(
                item,
                self.mailctl.filters or {},
                self.pane_width(),
                self.code_shown,
            )
            text.update(Text("\n").join(lines))

        else:
            text.update(Text(self.nothing_shown()))

        self.show_where()
        self.refresh_bindings()

        return heading

    # ------------------------------------------------------------------------
    def nothing_shown(self) -> str:
        """Why the pane shows no filter, and what to do."""
        if self.mailctl.filters is None:
            if self.mailctl.filters_failed:
                return (
                    "No filter to show: the filters could not be read. "
                    "Ctrl+R tries again."
                )

            return "The filters are being read."

        return (
            "No filters yet. a adds one; or, in Mail, a makes one from a "
            "message."
        )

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
            self.heading = self.counted(self.mailctl.filters)

        self.query_one("#filters-heading", Static).update(Text(self.heading))
        self.call_after_refresh(self.place_edge)

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(self.lay_out)
        self.call_after_refresh(self.draw)

    # ------------------------------------------------------------------------
    def fit_rows(self) -> int:
        """The list's height with the line just under the last filter."""
        return 1 + len(self.names)

    # ------------------------------------------------------------------------
    def most_rows(self) -> int:
        """The most the list may have: every filter, but never more than
        half the room it shares with the filter under it."""
        panes = self.query_one("#filter-panes")
        alerts = self.query_one("#alerts", RichLog)
        shared = panes.size.height - alerts.outer_size.height - 1
        half = max(self.FEWEST, shared // 2)

        return min(self.fit_rows(), half)

    # ------------------------------------------------------------------------
    def list_rows(self) -> int:
        """The list's height now: as chosen, else under the last filter;
        never more than it may have."""
        chosen = self.mailctl.filter_list or self.fit_rows()

        return max(
            min(self.FEWEST, self.fit_rows()), min(chosen, self.most_rows())
        )

    # ------------------------------------------------------------------------
    def place_edge(self) -> None:
        """Give the list its height; the filter has the rest."""
        self.query_one("#filters", DataTable).styles.height = self.list_rows()

    # ------------------------------------------------------------------------
    def set_rows(self, rows: int) -> None:
        """The list ``rows`` high, as chosen: none chosen where that puts
        the line under the last filter."""
        self.mailctl.filter_list = 0 if rows >= self.fit_rows() else rows
        self.place_edge()

    # ------------------------------------------------------------------------
    def keep_rows(self) -> None:
        """Remember the height chosen, and say what it is."""
        self.show_status(
            self.mailctl.kept(
                "filter_list",
                f"Filter list: {self.list_rows()} rows",
                quiet=True,
            )
        )

    # ------------------------------------------------------------------------
    def action_taller(self) -> None:
        rows = self.list_rows()

        if rows >= self.most_rows():
            self.show_status(
                "Filter list: every filter shows already."
                if rows >= self.fit_rows()
                else f"Filter list: {rows} rows, half the room, is the most."
            )

            return

        self.set_rows(rows + 1)
        self.keep_rows()

    # ------------------------------------------------------------------------
    def action_shorter(self) -> None:
        rows = self.list_rows()

        if rows <= min(self.FEWEST, self.fit_rows()):
            self.show_status(f"Filter list: {rows} rows is the fewest.")

            return

        self.set_rows(rows - 1)
        self.keep_rows()

    # ------------------------------------------------------------------------
    def action_usual_height(self) -> None:
        self.set_rows(self.fit_rows())
        self.mailctl.keep_state()
        self.show_status("Filter list: back to under the last filter.")

    # ------------------------------------------------------------------------
    def on_list_edge_drag(self, event: ListEdge.Drag) -> None:
        """The line dragged: the list's height follows the pointer, within
        its limits; let go, it is kept."""
        event.stop()

        if event.start:
            self.drag_from = self.list_rows()
            self.refresh_bindings()

            return

        if event.y is None:
            self.drag_from = None
            self.refresh_bindings()
            self.keep_rows()

            return

        top = self.query_one("#filters", DataTable).region.y
        rows = max(
            min(self.FEWEST, self.fit_rows()),
            min(event.y - top, self.most_rows()),
        )
        self.set_rows(rows)
        self.show_status(f"Filter list: {self.list_rows()} rows.")

    # ------------------------------------------------------------------------
    def on_list_edge_reset(self, event: ListEdge.Reset) -> None:
        event.stop()
        self.action_usual_height()

    # ------------------------------------------------------------------------
    def cancel_drag(self) -> None:
        """Escape while dragging: the line where it was before the drag."""
        if self.drag_from is None:
            return

        self.query_one(ListEdge).end()
        self.set_rows(self.drag_from)
        self.drag_from = None
        self.keep_rows()
        self.refresh_bindings()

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
            if self.mailctl.filters is None:
                self.unread()

            self.failed(
                exc, "Read the filters", "Couldn't read the filters", "Ctrl+R"
            )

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
