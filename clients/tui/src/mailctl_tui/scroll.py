"""Text that scrolls by its keys: a message, and a filter read whole."""

from textual.actions import SkipAction
from textual.containers import ScrollableContainer

__all__ = ["TextPane"]


class TextPane(ScrollableContainer):
    """Text whose line and page keys add up, however quickly they are
    pressed (#652 - quick presses lost).

    Textual's own work out where to go as the key arrives, and go there
    after the next refresh: every press before that refresh starts from
    the same line, and all but the last are lost. These wait for the
    refresh too, and only then work out where to go."""

    # ------------------------------------------------------------------------
    def action_scroll_down(self) -> None:
        self.move_soon(1)

    # ------------------------------------------------------------------------
    def action_scroll_up(self) -> None:
        self.move_soon(-1)

    # ------------------------------------------------------------------------
    def action_page_down(self) -> None:
        self.move_soon(self.scrollable_content_region.height)

    # ------------------------------------------------------------------------
    def action_page_up(self) -> None:
        self.move_soon(-self.scrollable_content_region.height)

    # ------------------------------------------------------------------------
    def move_soon(self, rows: int) -> None:
        if not self.allow_vertical_scroll:
            raise SkipAction()

        self.call_after_refresh(self.move_by, rows)

    # ------------------------------------------------------------------------
    def move_by(self, rows: int) -> None:
        # From where a scroll still moving will end, not where it is now.
        self.app.animator.force_stop_animation(self, "scroll_y")
        self.scroll_relative(y=rows, immediate=True)
