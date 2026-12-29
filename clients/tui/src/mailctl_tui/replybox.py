"""The box a reply is written in, and what holds the keys while a reply's
screen waits (#540 - reply in the TUI)."""

import re
from collections.abc import Callable

from rich.text import Text
from textual import events
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Static, TextArea
from textual.widgets.text_area import Edit

from .text import UNSAFE_IN_BLOCK

__all__ = ["InSight", "ReplyText", "Shutter"]

# The characters ``block`` escapes, each held in the box as one of Unicode's
# last private characters: those take a column and are drawn as one, so the
# cursor stands where the text is shown, no line ends at U+2028, and none
# of them reaches the terminal. A lone carriage return is a line's end here.
HELD_FROM = 0x10F000
SURROGATES_FROM = 0xD800
SHOWN_AS = "\ufffd"
HELD = re.compile("[\U0010f000-\U0010ffff]")
LINE_ENDS = re.compile("\r\n?")


# ----------------------------------------------------------------------------
def _hold(match: re.Match) -> str:
    code = ord(match.group())

    if code >= SURROGATES_FROM:
        code -= SURROGATES_FROM - 0x800

    elif code >= 0x2000:
        code -= 0x2000 - 0x100

    return chr(HELD_FROM + code)


# ----------------------------------------------------------------------------
def _let_go(match: re.Match) -> str:
    code = ord(match.group()) - HELD_FROM

    if code >= 0x800:
        code += SURROGATES_FROM - 0x800

    elif code >= 0x100:
        code += 0x2000 - 0x100

    return chr(code)


# ----------------------------------------------------------------------------
def held(text: str) -> str:
    """``text`` as the box holds it. One of the characters it holds others
    as is replaced: let go as it came, U+10F00A in a quoted line would end the
    line, and the rest be sent as the user's own words."""
    text = HELD.sub(SHOWN_AS, LINE_ENDS.sub("\n", text))

    return UNSAFE_IN_BLOCK.sub(_hold, text)


class InSight:
    """Keeps ``part`` of the form on the screen while it has the focus,
    however many rows the form has above it; ``then`` is called each time it
    has been brought there."""

    # ------------------------------------------------------------------------
    def __init__(
        self, part: Widget, then: Callable[[], object] | None = None
    ) -> None:
        self.part = part
        self.then = then
        self.place: tuple | None = None

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        """Once ``part`` is on its screen."""
        self.part.screen.screen_layout_refresh_signal.subscribe(
            self.part, self.laid_out
        )

    # ------------------------------------------------------------------------
    def laid_out(self, _screen: Screen) -> None:
        """Once the rows are where they will be: asked for with the change
        that moves them, a scroll can go by where they were. A scroll of the
        user's own moves nothing, and is left alone."""
        place = (self.part.virtual_region, self.part.container_size)

        if place != self.place:
            self.place = place
            self.keep()

    # ------------------------------------------------------------------------
    def keep(self) -> None:
        if self.part.has_focus:
            self.part.call_after_refresh(self._scroll)

    # ------------------------------------------------------------------------
    def _scroll(self) -> None:
        if self.part.has_focus:
            self.part.scroll_visible(animate=False, immediate=True)

            if self.then is not None:
                self.then()


class ReplyText(TextArea):
    """The reply's text. What is typed, pasted or put in is :attr:`written`,
    unchanged; a character the terminal must not get is drawn as one
    visible stand-in."""

    DEFAULT_CSS = """
    ReplyText {
        height: 1fr;
        min-height: 3;
        border: none;
        border-left: solid $border-blurred;
        border-right: solid $border-blurred;
        padding: 0 1;
        background: transparent;
    }
    ReplyText:focus {
        border: none;
        border-left: double $border;
        border-right: double $border;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, text: str = "", **kwargs):
        super().__init__(held(text), highlight_cursor_line=False, **kwargs)
        self.sight = InSight(self, self.scroll_cursor_visible)
        # Ctrl+E is the form's, for the user's own editor; End still goes to
        # the end of the line.
        self._bindings.key_to_bindings.pop("ctrl+e", None)

    # ------------------------------------------------------------------------
    @property
    def written(self) -> str:
        return HELD.sub(_let_go, self.text)

    # ------------------------------------------------------------------------
    @property
    def selected_text(self) -> str:
        """What a copy takes, as it was written."""
        return HELD.sub(_let_go, super().selected_text)

    # ------------------------------------------------------------------------
    def edit(self, edit: Edit):
        edit.text = held(edit.text)

        return super().edit(edit)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.sight.begin()

    # ------------------------------------------------------------------------
    def on_focus(self) -> None:
        self.sight.keep()

    # ------------------------------------------------------------------------
    def on_text_area_changed(self) -> None:
        self.sight.keep()

    # ------------------------------------------------------------------------
    def on_text_area_selection_changed(self) -> None:
        self.sight.keep()

    # ------------------------------------------------------------------------
    def get_line(self, line_index: int) -> Text:
        line = super().get_line(line_index)

        return Text(HELD.sub(SHOWN_AS, line.plain), end="", no_wrap=True)

    # ------------------------------------------------------------------------
    def put(self, text: str) -> None:
        """``text`` in place of what is there, as one step that undo takes
        back."""
        self.history.checkpoint()
        self.replace(text, (0, 0), self.document.end)
        self.history.checkpoint()
        self.move_cursor((0, 0))


class Shutter(Static):
    """What has the focus while a screen takes no keys: it drops each one
    but ``lets``, so that none meant for what is coming does something
    else on the way. The quit keys work over anything."""

    DEFAULT_CSS = """
    Shutter {
        height: 0;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, *lets: str, **kwargs):
        super().__init__("", **kwargs)
        self.lets = lets

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        if event.key not in self.lets:
            event.stop()
            event.prevent_default()

    # ------------------------------------------------------------------------
    def on_blur(self) -> None:
        """No stop for Tab once something else has the focus; kept one while
        it is the terminal that lost it, which gives it back here."""
        if self.app.app_focus:
            self.can_focus = False

    # ------------------------------------------------------------------------
    def shut(self) -> Widget | None:
        """Take the focus from what has it, and return that."""
        had = self.screen.focused
        self.can_focus = True
        self.focus(scroll_visible=False)

        return None if had is self else had
