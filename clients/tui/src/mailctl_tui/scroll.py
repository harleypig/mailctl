"""What scrolls by its keys: a message, a filter read whole, and the
forms, popups and screens taller than the terminal."""

from textual.actions import SkipAction
from textual.containers import ScrollableContainer, VerticalScroll
from textual.widget import Widget
from textual.widgets import RichLog

__all__ = ["AlertLog", "ScrollPane", "TextPane", "move_soon"]


# ----------------------------------------------------------------------------
def move_soon(pane: Widget, rows: int) -> None:
    """Move ``pane`` by ``rows`` after the next refresh, from where it is
    by then."""
    if not pane.allow_vertical_scroll:
        raise SkipAction()

    pane.call_after_refresh(_move_by, pane, rows)


# ----------------------------------------------------------------------------
def _move_by(pane: Widget, rows: int) -> None:
    # From where a scroll still moving will end, not where it is now.
    pane.app.animator.force_stop_animation(pane, "scroll_y")
    pane.scroll_relative(y=rows, immediate=True)


class TextPane(ScrollableContainer):
    """Text whose line and page keys add up, however quickly they are
    pressed (#652 - quick presses lost).

    Textual's own actions work out where to go as the key arrives, and go
    there after the next refresh: every press before that refresh starts from
    the same line, and all but the last are lost. These wait for the
    refresh too, and only then work out where to go."""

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


# Textual takes a widget's styles, and what a query finds it by, from its
# first base alone, so the kind of widget it is comes before TextPane.
class ScrollPane(VerticalScroll, TextPane):
    """The contents of a form, a popup or a screen, scrolled up and down
    only, by the same keys as a :class:`TextPane` (#655 - quick presses
    lost elsewhere)."""


class AlertLog(RichLog):
    """The mail server's alerts, one after another, whose keys add up as a
    :class:`TextPane`'s do (#655)."""

    # ------------------------------------------------------------------------
    def __init__(self, **kwargs) -> None:
        # Textual's own least width, 78, would run past a narrower window.
        super().__init__(min_width=1, **kwargs)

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
