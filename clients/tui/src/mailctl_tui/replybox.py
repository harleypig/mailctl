"""The box a reply or a new message is written in, its other fields, and
what holds the keys while its screen waits (#540 - reply in the TUI, #542 -
a new message)."""

import re
from collections.abc import Callable

from rich.text import Text
from textual import events
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Input, Static, TextArea
from textual.widgets.text_area import Edit

from .text import UNSAFE, UNSAFE_IN_BLOCK

__all__ = ["InSight", "MailField", "ReplyText", "Shutter"]

# Textual's own keys in a field that are the form's: the user's editor, and
# saving a draft (#544).
FORM_KEYS = ("ctrl+e", "ctrl+d")

# The characters ``block`` escapes, or ``one_line`` in a field, each held as
# one of Unicode's last private characters: those take a column and are
# drawn as one, so the cursor stands where the text is shown, no line ends
# at U+2028, and none of them reaches the terminal. A lone carriage return
# is a line's end here.
HELD_FROM = 0x10F000
SURROGATES_FROM = 0xD800
SHOWN_AS = "\ufffd"

# Two that the sums below have no room for.
ODD = {0x061C: 0x700, 0xFEFF: 0x701}
ODD_BACK = {held: code for code, held in ODD.items()}
HELD = re.compile("[\U0010f000-\U0010ffff]")
LINE_ENDS = re.compile("\r\n?")


# ----------------------------------------------------------------------------
def _hold(match: re.Match) -> str:
    code = ord(match.group())

    if code in ODD:
        code = ODD[code]

    elif code >= SURROGATES_FROM:
        code -= SURROGATES_FROM - 0x800

    elif code >= 0x2000:
        code -= 0x2000 - 0x100

    return chr(HELD_FROM + code)


# ----------------------------------------------------------------------------
def _let_go(match: re.Match) -> str:
    code = ord(match.group()) - HELD_FROM

    if code in ODD_BACK:
        code = ODD_BACK[code]

    elif code >= 0x800:
        code += SURROGATES_FROM - 0x800

    elif code >= 0x100:
        code += 0x2000 - 0x100

    return chr(code)


# ----------------------------------------------------------------------------
def _shown(match: re.Match) -> str:
    """The stand-in in a field: a tab is a blank there, as ``one_line`` has
    it."""
    return " " if _let_go(match) == "\t" else SHOWN_AS


# ----------------------------------------------------------------------------
def held(text: str) -> str:
    """``text`` as the box holds it. One of the characters it holds others
    as is replaced: let go as it came, U+10F00A in a quoted line would end the
    line, and the rest be sent as the user's own words."""
    text = HELD.sub(SHOWN_AS, LINE_ENDS.sub("\n", text))

    return UNSAFE_IN_BLOCK.sub(_hold, text)


# ----------------------------------------------------------------------------
def held_in_field(text: str) -> str:
    """``text`` as a field holds it."""
    return UNSAFE.sub(_hold, HELD.sub(SHOWN_AS, text))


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
        # Off while the form stays at its top, though the focus is lower.
        self.on = True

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
        user's own moves nothing, and is left alone. The screen counts too:
        with the form taller than it, only its own size changes."""
        place = (
            self.part.virtual_region,
            self.part.container_size,
            self.part.screen.size,
        )

        if place != self.place:
            self.place = place
            self.keep()

    # ------------------------------------------------------------------------
    @property
    def wanted(self) -> bool:
        """Whether the focus is here, as the screen has it: ``has_focus`` is
        told of it later, so the part that lost it would still scroll the
        form to itself, and the one that got it would not."""
        return (
            self.on
            and self.part.is_attached
            and self.part.screen.focused is self.part
        )

    # ------------------------------------------------------------------------
    def keep(self) -> None:
        if self.wanted:
            self.part.call_after_refresh(self._scroll)

    # ------------------------------------------------------------------------
    def _scroll(self) -> None:
        if self.wanted:
            self.part.scroll_visible(animate=False, immediate=True)

            if self.then is not None:
                self.then()


class MailField(Input):
    """A field of one line. What is typed, pasted or put in is
    :attr:`written`, unchanged but for its line breaks; a character the
    terminal must not get is drawn as one visible stand-in."""

    # ------------------------------------------------------------------------
    def __init__(self, value: str = "", *, between: str = " ", **kwargs):
        """``between`` takes the place of a line break pasted: ``", "``
        where a field holds several addresses."""
        super().__init__(held_in_field(value), select_on_focus=False, **kwargs)
        self.between = between
        self.sight = InSight(self)
        # Ctrl+E and Ctrl+D are the form's here too, as in the text box.
        for key in FORM_KEYS:
            self._bindings.key_to_bindings.pop(key, None)

    # ------------------------------------------------------------------------
    @property
    def written(self) -> str:
        return HELD.sub(_let_go, self.value)

    # ------------------------------------------------------------------------
    @property
    def selected_text(self) -> str:
        """What a copy takes, as it was written."""
        return HELD.sub(_let_go, super().selected_text)

    # ------------------------------------------------------------------------
    def put(self, text: str) -> None:
        self.value = held_in_field(text)

    # ------------------------------------------------------------------------
    def replace(self, text: str, start: int, end: int) -> None:
        """Every edit but a deletion comes here: a key, a paste, and
        Textual's own clipboard."""
        super().replace(held_in_field(self.joined(text)), start, end)

    # ------------------------------------------------------------------------
    def joined(self, text: str) -> str:
        """``text`` on one line, every line of it kept: what separates two
        of them stands once between them."""
        blank = " \t" + self.between.strip() + ";" * (self.between != " ")
        lines = text.splitlines()
        parts = [
            line.lstrip(blank if index else "").rstrip(
                blank if index < len(lines) - 1 else ""
            )
            for index, line in enumerate(lines)
        ]

        return self.between.join(part for part in parts if part)

    # ------------------------------------------------------------------------
    def _on_paste(self, event: events.Paste) -> None:
        """As Textual's, which takes the first line alone."""
        event.prevent_default()
        event.stop()

        if event.text:
            self.replace(event.text, *sorted(self.selection))

    # ------------------------------------------------------------------------
    @property
    def _value(self) -> Text:
        """What is drawn, a column for each character held as the cursor's
        place is worked out by."""
        return Text(
            HELD.sub(_shown, self.value),
            no_wrap=True,
            overflow="ignore",
            end="",
        )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.sight.begin()

    # ------------------------------------------------------------------------
    def on_focus(self) -> None:
        self.sight.keep()


class ReplyText(TextArea):
    """The text of the mail. What is typed, pasted or put in is
    :attr:`written`, unchanged; a character the terminal must not get is
    drawn as one visible stand-in."""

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
        # The form's keys; End still goes to the end of the line, and
        # Delete deletes the next character.
        for key in FORM_KEYS:
            self._bindings.key_to_bindings.pop(key, None)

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
    def on_key(self) -> None:
        self.into_sight()

    # ------------------------------------------------------------------------
    def on_paste(self) -> None:
        self.into_sight()

    # ------------------------------------------------------------------------
    def into_sight(self) -> None:
        """Whoever types here sees it, though the form opened at its top."""
        if not self.sight.on:
            self.sight.on = True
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
