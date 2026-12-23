"""The first screen of the Filters and Account sections.

Filters is today's filter list, as ``filter.list``'s document has it. The
redesign gives each section its own content later; until then, Account
says it is not built yet, and where the command line does what it will
(#513).
"""

from collections.abc import Callable
from typing import ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import DataTable, RichLog, Rule, Static

from . import tips
from .apply import FiltersApplyScreen
from .change import (
    GONE,
    Change,
    PlaceScreen,
    movement,
    moving,
    removal,
    removing,
    reordered,
    switched,
    switching,
)
from .client import ApiError, ApiGone
from .filterview import (
    FilterText,
    broken,
    cant_edit,
    edit_form,
    finding_marks,
    has_source,
    in_words,
    on_cell,
    then_cell,
    view_lines,
    when_cell,
)
from .fit import cut, fill, kept_top, scroll_to_top
from .frame import Framed
from .offer import (
    ACCOUNT,
    CANT_EDIT,
    FILTER_LIST,
    FILTER_PANE,
    FILTER_STEPS,
    FILTERS,
    bindings,
    command,
    key_words,
    list_keys,
    widget_bindings,
)
from .popup import ErrorScreen, Popup
from .render import error_code, failure
from .screens import FiltersAddScreen
from .scroll import move_soon
from .text import one_line
from .wait import Stopped, Wait

__all__ = [
    "AccountScreen",
    "CantEditScreen",
    "FilterList",
    "FiltersScreen",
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
        # Textual calls each class's own click handler in turn, so the
        # table's is kept from running a second time here: run twice, a
        # click on another row moved to it and then opened it (#584).
        event.prevent_default()
        meta = event.style.meta

        if event.chain >= 2:
            # A double click edits the filter, as e does, where the
            # double_click_filter setting says to; else it does no more
            # than its first click did (#584).
            screen = self.screen

            if (
                isinstance(screen, Framed)
                and screen.mailctl.prefs.double_click_filter
                and meta.get("row") == self.cursor_row
            ):
                await self.app.run_action("edit", screen)

            return

        # One click moves to the filter, which the pane then shows; on the
        # one highlighted it does nothing more (#584).
        if meta.get("row") != self.cursor_row:
            await super()._on_click(event)


class AlertLog(RichLog):
    """The mail server's alerts, one after another, whose keys add up as a
    :class:`.scroll.TextPane`'s do (#655)."""

    # ------------------------------------------------------------------------
    def action_scroll_down(self) -> None:
        move_soon(self, 1)

    # ------------------------------------------------------------------------
    def action_scroll_up(self) -> None:
        move_soon(self, -1)

    # ------------------------------------------------------------------------
    def action_page_down(self) -> None:
        move_soon(self, self.scrollable_content_region.height)

    # ------------------------------------------------------------------------
    def action_page_up(self) -> None:
        move_soon(self, -self.scrollable_content_region.height)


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

        if item.get("disabled") and in_words(item):
            key = key_words(str(command(FILTERS, "switch").key))
            self.lines.append(
                (
                    "cant-edit-on",
                    f"{key} turns it on, and then it can be edited.",
                )
            )

        # Such a filter is shown under the list only as its code.
        elif has_source(item):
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

    # What waits while a filter is being changed, beside another change.
    HELD = ("add", "edit", "apply", "reload")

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
        # The filter the pane shows, by name, and whether its raw source
        # is, as Mail's message (#584).
        self.shown = ""
        self.raw = False
        # The form an edit opened: it may rename the filter.
        self.form: FiltersAddScreen | None = None
        # Whether a filter is being turned on or off, removed or moved,
        # from the key to the answer (#521).
        self.changing = False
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
            yield AlertLog(id="alerts", markup=False, wrap=True)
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
        # The question about a change would open over what these open, and
        # take a key typed there for its answer (#521).
        if self.changing and action in self.HELD:
            return False

        if action in ("apply", "open"):
            return bool(self.highlighted())

        if action == "edit":
            # One that cannot be edited says why in a popup, so the key,
            # the menu and the command list all open it (#584).
            return bool(self.highlighted())

        if action == "next_finding":
            return any(self.broken_rows())

        if action == "source":
            # One mailctl cannot read back shows only its code (#584).
            item = self.highlighted_filter()

            return has_source(item) and in_words(item)

        if action in ("switch", "move_filter", "remove"):
            return (
                bool(self.highlighted())
                and not self.busy
                and (action != "move_filter" or len(self.names) > 1)
            )

        if action in ("previous", "next"):
            return self.step_to(action) is not None

        if action == "back":
            return (
                self.drag_from is not None
                or self.pane_with_focus() == FILTER_PANE
            )

        return True

    # ------------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        """Whether mailctl is at work for this screen."""
        return self.changing or self.wait is not None

    # ------------------------------------------------------------------------
    @property
    def filter_on(self) -> bool:
        """The menu's switch: whether the filter highlighted is on."""
        item = self.highlighted_filter()

        return bool(item) and not item.get("disabled")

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
    def action_switch(self) -> None:
        """Turn the highlighted filter off, or on where it is off."""
        self.start_change(switching)

    # ------------------------------------------------------------------------
    def action_move_filter(self) -> None:
        self.start_change(moving)

    # ------------------------------------------------------------------------
    def action_remove(self) -> None:
        self.start_change(removing)

    # ------------------------------------------------------------------------
    def start_change(self, kind: Callable[[dict], Change]) -> None:
        item = self.highlighted_filter()

        if not item or self.busy:
            return

        self.changing = True
        self.refresh_bindings()
        self.carry_out(kind(item), item)

    # ------------------------------------------------------------------------
    @work(group="change")
    async def carry_out(self, change: Change, item: dict) -> None:
        """Plan ``change`` to the filter ``item``, ask, carry it out, and
        read the filters again (#521)."""
        agreed = False

        try:
            if (planned := await self.agreed(change, item)) is None:
                return

            plan_id, plan = planned

            # Another client did it first.
            if not plan.get("changes"):
                self.discarding(plan_id)
                self.read_again(lambda: change.already)

                return

            agreed = True
            result = await self.ask(
                f"{change.method}.execute",
                {"plan_id": plan_id},
                doing=change.doing,
                write=True,
            )
            self.read_again(
                lambda: change.done_words(
                    plan, result, self.highlighted() == change.name
                ),
                done=change.done,
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.change_failed(exc, change, agreed)

        finally:
            self.changing = False
            self.refresh_bindings()

    # ------------------------------------------------------------------------
    async def agreed(
        self, change: Change, item: dict
    ) -> tuple[str, dict] | None:
        """The plan for ``change``, by its id, once the user has said yes to
        it, or one that would change nothing, unasked; None where they said
        no, the plan discarded. A move's place is chosen first, and a no to
        its plan goes back to choosing."""
        moves = change.action == "move_filter"
        ask = {"switch": switched, "remove": removal}.get(
            change.action, movement
        )
        start = place = self.names.index(change.name)

        while True:
            params: dict = {"name": change.name}

            if moves:
                chosen = await self.question(
                    PlaceScreen(self.names_and_off(), start, place)
                )

                if chosen is None:
                    return None

                place = int(chosen)
                params["placement"] = self.placement(start, place)

            reply = await self.ask(
                f"{change.method}.plan", params, doing="Planning the change"
            )
            plan_id = str(reply.get("plan_id", ""))
            plan = (reply.get("document") or {}).get("plan") or {}

            if not plan.get("changes"):
                return plan_id, plan

            screen = ask(change, plan, item)

            if await self.question(screen, plan_id) == "carry_out":
                return plan_id, plan

            self.discarding(plan_id)

            if not moves:
                return None

    # ------------------------------------------------------------------------
    def names_and_off(self) -> list[tuple[str, bool]]:
        """Each filter's name, and whether it is off."""
        filters = (self.mailctl.filters or {}).get("filters", []) or []

        return [
            (str(item.get("name", "")), bool(item.get("disabled")))
            for item in filters
            if isinstance(item, dict)
        ]

    # ------------------------------------------------------------------------
    def placement(self, start: int, place: int) -> dict:
        """Where the filter at ``start`` goes to be at ``place``, as
        ``filter.move.plan`` takes it."""
        if place == 0:
            return {"where": "first"}

        if place == len(self.names) - 1:
            return {"where": "last"}

        above = reordered(self.names, start, place)[place - 1]

        return {"where": "after", "filter": above}

    # ------------------------------------------------------------------------
    def change_failed(
        self, exc: ApiError | ApiGone, change: Change, agreed: bool
    ) -> None:
        """Say why ``change`` was not made, and read the filters again
        where they are not as listed, or, once it was ``agreed``, may not
        be."""
        code = error_code(exc) if isinstance(exc, ApiError) else ""

        if code == "filterset_changed" or code in GONE:
            words = f"{change.undone}: the filter set changed."
            check = "The filters are read again. Check them"
            popup = ErrorScreen(change.heading, failure(exc), f"{check}.")

            def say() -> str:
                # Where the filter is gone, the key would change another.
                if change.name in self.names:
                    popup.go_on(f"{check}, then press {change.key} again.")

                return words

            self.show_status(words, attention=True)
            self.app.push_screen(popup)
            self.read_again(say, attention=True)

            return

        self.failed(
            exc,
            change.heading,
            change.couldnt,
            change.key,
            also="The change may have been made, so the filters are read "
            "again."
            if agreed
            else "",
        )

        if agreed and isinstance(exc, ApiError):
            self.read_again_saying_so()

    # ------------------------------------------------------------------------
    def read_again_saying_so(self) -> None:
        """Read the filters again, what the tip row says now kept on it."""
        words, attention = self.note_words, self.attention
        self.read_again(lambda: words, attention=attention)

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """A change stopped too late has still been made; a plan made after
        its stop is wanted by nobody."""
        if wait.write:
            self.read_again_saying_so()

        elif wait.call.method.endswith(".plan") and isinstance(result, dict):
            self.discarding(str(result.get("plan_id", "")))

    # ------------------------------------------------------------------------
    def failed_anyway(self, wait: Wait, exc: ApiError) -> None:
        """A change that had begun when it was stopped, and then failed,
        may have been made."""
        if wait.write:
            self.read_again_saying_so()

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        # A folder renamed in Mail changed the filters that name it (#526).
        if self.mailctl.filters_stale:
            self.mailctl.filters_stale = False
            self.read_again()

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
        """Enter on a row opens it."""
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
    def action_source(self) -> None:
        """The filter readable, or its raw source, from the top, as Mail's
        u does a message (#584)."""
        self.raw = not self.raw
        self.query_one(FilterText).scroll_home(animate=False)
        self.draw()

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
    def why(self, action: str) -> str | None:
        if self.changing and action in self.HELD:
            return "waiting for mailctl; Esc stops it."

        if action == "back":
            return (
                "this is the first screen of Filters; 1 to 3 go to a section."
            )

        if action == "apply":
            return "there is no filter to apply."

        if action == "open":
            return "there is no filter to open."

        if action == "edit":
            return cant_edit(self.highlighted_filter())

        if action in ("switch", "move_filter", "remove"):
            if self.busy:
                return "waiting for mailctl; Esc stops it."

            if self.names:
                return "there is only one filter."

            does = {"switch": "turn on or off", "move_filter": "move"}

            return f"there is no filter to {does.get(action, action)}."

        if action == "next_finding":
            return "No filter here is broken."

        if action == "source":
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
        sorts (#584). The filter highlighted stays so, on its line of the
        screen, under its new name where an edit renamed it; where it is
        gone, the nearest one still listed is (#521)."""
        table = self.query_one("#filters", DataTable)
        was = self.highlighted()
        old, old_row = self.names, table.cursor_row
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
        renamed = self.form.editing if self.form is not None else None

        if was and was not in self.names and renamed in self.names:
            was = str(renamed)
            old = [*old[:old_row], was, *old[old_row + 1 :]]

        row = self.nearest(old, old_row)
        top = kept_top(table, row)
        table.set_class(not filters, "empty")
        self.lay_out()
        table.move_cursor(row=row)

        if was:
            # The table knows its new height, so how far it scrolls, only
            # once it is drawn.
            table.call_after_refresh(scroll_to_top, table, top)

        self.show_status(
            f"Read {len(filters)} filter{'' if len(filters) == 1 else 's'}."
        )

        if was and was not in self.names:
            self.show_status(
                f'"{one_line(was)}" is no longer in the filter set.'
            )

        self.draw()

    # ------------------------------------------------------------------------
    def nearest(self, old: list[str], row: int) -> int:
        """The row now of the filter that was at ``row`` of ``old``; where
        it is gone, of the first still listed below it there, else above
        it, else the top."""
        for name in [*old[row:], *reversed(old[:row])]:
            if name in self.names:
                return self.names.index(name)

        return 0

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
    def draw(self) -> None:
        """The pane: the filter highlighted at the width there is, readable
        or raw as last chosen, at its top when it is another filter than
        was shown; or, with none, why not."""
        item = self.highlighted_filter()
        name = self.highlighted()
        scroll = self.query_one(FilterText)
        text = self.query_one("#filter-text", Static)

        if name != self.shown:
            self.shown = name
            scroll.scroll_home(animate=False)

        if name:
            lines = view_lines(
                item, self.mailctl.filters or {}, self.pane_width(), self.raw
            )
            text.update(Text("\n").join(lines))

        else:
            text.update(Text(self.nothing_shown()))

        self.show_where()
        self.refresh_bindings()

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
    async def read_again(
        self,
        say: Callable[[], str] | None = None,
        attention: bool = False,
        done: str = "",
    ) -> None:
        """Read the filters again, the wait shown here. After a change,
        ``say`` gives what the tip row says once they are listed, and
        ``done`` what was done, for a list left as it was before (#521)."""
        stale = (
            f"{done}, but the list is out of date. "
            f"{key_words(str(command(FILTERS, 'reload').key))} reloads."
            if done
            else ""
        )

        try:
            document = await self.ask(
                "filter.list", doing="Reading the filters", if_stopped=stale
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            if self.mailctl.filters is None:
                self.unread()

            self.failed(
                exc, "Read the filters", "Couldn't read the filters", "Ctrl+R"
            )

            if stale:
                self.show_status(stale, attention=True)

            return

        self.mailctl.show_filters(document)

        if say is not None:
            self.show_status(say(), attention=attention)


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
                "this is the first screen of its section; 1 to 3 go to a "
                "section."
            )

        return None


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
        yield AlertLog(id="account-alerts", markup=False, wrap=True)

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
