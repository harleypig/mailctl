"""Find's header list (#639): the filter form's, but for a message shown,
each entry has two parts, the header and the message's value, and one of
them is picked. The highlight is on one part, a click picks the part it
lands on, and the list's bottom edge says what Enter does.
"""

from collections.abc import Iterable
from typing import Any

from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.message import Message
from textual.reactive import var
from textual.strip import Strip
from textual.widgets import Input, Select
from textual.widgets._select import SelectOverlay

from .fit import cut_middle
from .matches import (
    BODY,
    NAME_WIDTH,
    OTHER,
    Choice,
    FindingOverlay,
    HeaderSelect,
    MatchRow,
    MatchValue,
    go_to,
)

__all__ = ["PartOverlay", "PartRow", "PartSelect", "short_name"]

# What the bottom edge says: on a header with a value beside it, on that
# value, on a header the message has no value for, and on an entry that is
# no header.
ON_HEADER = "Enter: header alone   Right: go to its value"
ON_VALUE = "Enter: header and value   Left: header alone"
NO_VALUE = "Enter: header alone   No value in this message"
NO_HEADER = "Enter: choose this"


# ----------------------------------------------------------------------------
def short_name(name: str) -> str:
    """A header's name as wide as the list shows it, its middle cut, so
    that two long ones can be told apart."""
    return cut_middle(name, NAME_WIDTH - 1)


class PartOverlay(FindingOverlay):
    """The open list. ``on_value`` is the part the user is in, kept while
    the highlight passes an entry with no value."""

    DEFAULT_CSS = """
    PartOverlay {
        border-subtitle-color: $text-muted;
        border-subtitle-style: none;
    }
    PartOverlay.-missed {
        border-subtitle-color: $warning;
        border-subtitle-style: bold;
    }
    """

    on_value: var[bool] = var(False)
    # The part of its line the mouse is over.
    over_value: var[bool] = var(False)

    # The entries, set by the PartSelect it belongs to; which of them have
    # a value to pick; and whether a message is shown at all.
    entries: tuple[Choice, ...] = ()
    valued: frozenset[int] = frozenset()
    offers = False

    # Whether the entry last picked was picked with its value.
    with_value = False

    # ------------------------------------------------------------------------
    def value_lit(self) -> bool:
        """Whether the highlight is on a value."""
        return self.on_value and self.highlighted in self.valued

    # ------------------------------------------------------------------------
    def look_for(self, query: str) -> int | None:
        """The names alone are searched, each in full: the one that has
        ``query`` nearest its start, the first of those."""
        found = [
            (name.lower().find(query.lower()), index)
            for index, name in enumerate(self.names)
            if not self.options[index].disabled
            and query.lower() in name.lower()
        ]

        return min(found)[1] if found else None

    # ------------------------------------------------------------------------
    # The bottom edge
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def tell(self) -> None:
        """Say on the bottom edge what Enter does."""
        self.border_subtitle = self.unfound if self.missed else self.help()

    # ------------------------------------------------------------------------
    def help(self) -> str:
        if not self.offers or self.highlighted is None:
            return ""

        if self.entries[self.highlighted][0] in (BODY, OTHER):
            return NO_HEADER

        if self.highlighted not in self.valued:
            return NO_VALUE

        return ON_VALUE if self.on_value else ON_HEADER

    # ------------------------------------------------------------------------
    def watch_missed(self, missed: bool) -> None:
        super().watch_missed(missed)
        self.tell()

    # ------------------------------------------------------------------------
    def watch_highlighted(self, highlighted: int | None) -> None:
        super().watch_highlighted(highlighted)
        self.tell()

    # ------------------------------------------------------------------------
    def watch_on_value(self) -> None:
        self.tell()
        self.refresh()

    # ------------------------------------------------------------------------
    def watch_over_value(self) -> None:
        self.refresh()

    # ------------------------------------------------------------------------
    # Keys and mouse
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """Left and Right change part. Textual runs the base's ``on_key``
        too."""
        if event.key not in ("left", "right"):
            return

        event.stop()

        if self.highlighted in self.valued or event.key == "left":
            self.missed = False
            self.on_value = event.key == "right"

    # ------------------------------------------------------------------------
    def value_at(self, event: events.MouseEvent) -> bool | None:
        """Whether the mouse is on a value; None where it is on no entry
        that can be chosen."""
        index = event.style.meta.get("option")

        if index is None or self.options[index].disabled:
            return None

        offset = event.get_content_offset(self)

        return (
            offset is not None
            and index in self.valued
            and offset.x >= self.value_starts()
        )

    # ------------------------------------------------------------------------
    def on_mouse_move(self, event: events.MouseMove) -> None:
        self.over_value = bool(self.value_at(event))

    # ------------------------------------------------------------------------
    def on_click(self, event: events.Click) -> None:
        """The part clicked is the one picked; Textual's own handler runs
        next, and picks it."""
        if (on_value := self.value_at(event)) is not None:
            self.on_value = on_value

    # ------------------------------------------------------------------------
    def action_select(self) -> None:
        self.with_value = self.value_lit()
        super().action_select()

    # ------------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def value_starts(self) -> int:
        """The column of a line where its value starts."""
        padding = self.get_component_styles("option-list--option").padding

        return padding.left + NAME_WIDTH

    # ------------------------------------------------------------------------
    def render_line(self, y: int) -> Strip:
        """An entry with a value is lit only on the part highlighted, and
        on the one under the mouse."""
        strip = super().render_line(y)
        line = self.scroll_offset.y + y

        if not self.offers or line >= len(self._lines):
            return strip

        index, within = self._lines[line]

        if index not in self.valued:
            return self.lit(strip) if self.highlighted == index else strip

        def drawn(on_value: bool) -> Strip:
            highlighted = (
                self.highlighted == index and self.on_value == on_value
            )
            hovered = (
                self._mouse_hovering_over == index
                and self.over_value == on_value
            )
            state = []

            if highlighted:
                state = ["option-list--option-highlighted"]

            elif hovered:
                state = ["option-list--option-hover"]

            style = self.get_visual_style("option-list--option", *state)
            part = self._get_option_render(self.options[index], style)[within]

            return self.lit(part) if highlighted else part

        at = self.value_starts()

        return Strip.join([drawn(False).crop(0, at), drawn(True).crop(at)])

    # ------------------------------------------------------------------------
    def lit(self, strip: Strip) -> Strip:
        """``strip`` as the cursor's: a value at full strength, not dim,
        and reversed where the theme says so, which Textual leaves out of
        an option's style, so that without colour bold alone was left."""
        cursor = self.get_component_styles("option-list--option-highlighted")
        style = Style(dim=False, reverse=bool(cursor.text_style.reverse))

        return Strip(
            [
                Segment(words, (given or Style()) + style, control)
                for words, given, control in strip
            ],
            strip.cell_length,
        )


class PartSelect(HeaderSelect):
    """Find's header drop-down. With a message shown, what is picked goes
    to its row, :meth:`PartRow.pick`, the entry already chosen too; with
    none it is the filter form's."""

    OVERLAY = PartOverlay

    # The entries of a message that came after the list was made, for the
    # next time it opens.
    coming: list[Choice] | None = None

    # ------------------------------------------------------------------------
    def know(self, entries: list[Choice]) -> None:
        self.coming = entries

    # ------------------------------------------------------------------------
    def fitted(self, words: str, width: int) -> str:
        return cut_middle(words, width)

    # ------------------------------------------------------------------------
    def _setup_variables_for_options(self, options: Iterable[Any]) -> None:
        """The closed cell is as wide as a name in the list, and shows it
        the same."""
        super()._setup_variables_for_options(
            [(short_name(words), key) for words, key in options]
        )

    # ------------------------------------------------------------------------
    def _setup_options_renderables(self) -> None:
        super()._setup_options_renderables()
        overlay = self.query_one(PartOverlay)
        overlay.names = [words for _, words, _ in self.entries]
        overlay.entries = tuple(self.entries)
        overlay.valued = frozenset(
            index
            for index, (key, _, _) in enumerate(self.entries)
            if self.message_value(key)
        )
        overlay.offers = any(beside for _, _, beside in self.entries)

    # ------------------------------------------------------------------------
    def _watch_expanded(self, expanded: bool) -> None:
        """The list opens on the header part, on the row's own header or,
        where it has none, the first entry."""
        overlay = self.query_one(PartOverlay)

        if expanded:
            if self.coming is not None:
                self.entries, self.coming = self.coming, None
                self._setup_variables_for_options(
                    [(words, key) for key, words, _ in self.entries]
                )
                self._setup_options_renderables()

            overlay.on_value = False

        super()._watch_expanded(expanded)

        if expanded and overlay.highlighted is None:
            overlay.action_first()

    # ------------------------------------------------------------------------
    def on_select_overlay_update_selection(
        self, event: SelectOverlay.UpdateSelection
    ) -> None:
        overlay = self.query_one(PartOverlay)

        if not overlay.offers or not isinstance(self.parent, PartRow):
            return

        event.stop()
        event.prevent_default()

        # A second Enter, sent before the first had closed the list.
        if self.expanded:
            self.focus()
            self.expanded = False
            self.parent.pick(
                self.entries[event.option_index][0], overlay.with_value
            )


class PartRow(MatchRow):
    """A row of Find: whose value it holds, the user's or the message's.

    ``filled`` is the value a pick last put in, and ``picked`` whether the
    row still holds it, never edited; ``came_back``, that it did so with
    the last search, whose message this may not be, so the comparison
    leaves it alone; ``awaited``, that a value was picked and mailctl has
    not given it yet."""

    HEADER = PartSelect

    picked = False
    came_back = False
    awaited = False

    class Picked(Message):
        """The user picked from ``row``'s list."""

        # --------------------------------------------------------------------
        def __init__(self, row: "PartRow", with_value: bool):
            super().__init__()
            self.row = row
            self.with_value = with_value

    # ------------------------------------------------------------------------
    def know(self, entries: list[Choice]) -> None:
        """The message's entries, for the next time the list opens."""
        self.entries = entries

        for select in self.query(PartSelect):
            select.know(entries)

    # ------------------------------------------------------------------------
    def chose(self, key: str, ask: bool = False) -> None:
        """Only a pick changes the value here."""

    # ------------------------------------------------------------------------
    def fill(self, value: str) -> None:
        """Put in a value of the message's, or empty the row; the cursor
        goes to its start, since how it begins is what is worth editing."""
        field = self.query_one(MatchValue)

        with field.prevent(Input.Changed):
            field.value = value

        field.cursor_position = 0
        self.filled = value
        self.awaited = False
        self.came_back = False
        self.picked = bool(value)

    # ------------------------------------------------------------------------
    def edited(self) -> None:
        """The user has typed in the row: what it holds is theirs, even
        where it comes to read as it did."""
        if self.text() != self.filled:
            self.picked = self.came_back = self.awaited = False

    # ------------------------------------------------------------------------
    def waits(self) -> bool:
        """Whether a value picked is still to come, nothing typed since."""
        return self.awaited and not self.text()

    # ------------------------------------------------------------------------
    def holds_pick(self) -> bool:
        return self.picked and self.text() == self.filled

    # ------------------------------------------------------------------------
    def follows(self) -> bool:
        """Whether the row's value goes with the comparison."""
        return self.holds_pick() and not self.came_back

    # ------------------------------------------------------------------------
    def pick(self, key: str, with_value: bool) -> None:
        """An entry picked: the header ``key``, and the message's value,
        which mailctl has to give, or a value picked before taken out."""
        select = self.query_one(PartSelect)

        if with_value or self.waits() or self.holds_pick():
            self.fill("")

        self.awaited = with_value

        if key == OTHER:
            self.run_worker(self.type_name())

        else:
            with select.prevent(Select.Changed):
                select.value = key

            go_to(self.query_one(MatchValue))

        self.post_message(self.Picked(self, with_value))
