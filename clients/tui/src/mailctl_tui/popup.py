"""A refusal said in a popup over the screen it was met on (#584).

Each says what was asked, why it cannot be done, and what to do instead,
every word wrapped and none cut. Enter, Escape or a click on Close
closes it, and the focus goes back where it was. :class:`Popup` is that
shape; a filter that can't be edited (``sections.CantEditScreen``), an
apply over the message limit and a save refused because the filter set
changed are its three.
"""

from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from . import render
from .frame import Gated
from .offer import (
    ADD,
    CEILING,
    FILTERS,
    PLAN,
    SET_CHANGED,
    bindings,
    command,
    key_words,
)

__all__ = ["CeilingScreen", "Popup", "SetChangedScreen"]


# ----------------------------------------------------------------------------
def named(screen: str, action: str) -> str:
    """A command by its key and its words: ``l (Raise the limit for this
    run)``."""
    item = command(screen, action)

    return f"{key_words(str(item.key))} ({item.description.rstrip('.')})"


class Popup(Gated, ModalScreen[str | None]):
    """``heading`` over ``lines``, each an id and its words, then Close and
    any ``buttons`` more, each an id and its label. Dismissed with the id
    of the button pressed, or None for Close."""

    # As the settings save is drawn: over the frame, which stays seen
    # round it, in the terminal's colours too.
    DEFAULT_CSS = """
    Popup {
        background: transparent;
        align: center middle;
        &:ansi {
            background: transparent;
        }
    }
    Popup > Vertical {
        width: 74;
        max-width: 100%;
        height: auto;
        max-height: 100%;
        padding: 0 1;
        border: solid $accent;
        border-title-style: bold;
        background: $panel;
    }
    Popup > Vertical > Static {
        margin: 1 0 0 0;
    }
    Popup Horizontal {
        height: auto;
        margin: 1 0 0 0;
    }
    Popup Horizontal Button {
        margin-right: 2;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        heading: str,
        lines: list[tuple[str, str]],
        buttons: tuple[tuple[str, str], ...] = (),
    ):
        super().__init__()
        self.heading = heading
        self.lines = lines
        self.buttons = buttons

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        box = Vertical()
        box.border_title = self.heading

        with box:
            for ident, words in self.lines:
                yield Static(Text(words), id=ident, markup=False)

            with Horizontal():
                yield Button("Close  Esc", id="close", compact=True)

                for ident, label in self.buttons:
                    yield Button(label, id=ident, compact=True)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.query_one("#close", Button).focus()

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(None if event.button.id == "close" else event.button.id)


class CeilingScreen(Popup):
    """An apply that matches more messages than mailctl changes in one
    run: nothing was changed, and ``l`` or the button plans it again with
    the limit at the count, a plan that still asks first."""

    SCREEN = CEILING
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CEILING)]

    # ------------------------------------------------------------------------
    def __init__(self, name: str, count: int, limit: object, where: str):
        raise_key = key_words(str(command(CEILING, "raise_limit").key))
        super().__init__(
            command(FILTERS, "apply").description.rstrip("."),
            [
                (
                    "ceiling-why",
                    f"Can't apply {render.quoted(name)}: "
                    f"{render.messages_words(count)} match {where}, and "
                    f"mailctl changes at most {limit} in one run. It never "
                    "changes only some of them, so nothing has been changed.",
                ),
                (
                    "ceiling-raise",
                    f"To apply it to all {count}, press "
                    f"{named(CEILING, 'raise_limit')}. That makes a fresh "
                    "plan, which still asks before anything changes.",
                ),
            ],
            (("raise", f"Raise the limit to {count}  {raise_key}"),),
        )

    # ------------------------------------------------------------------------
    def action_raise_limit(self) -> None:
        self.dismiss("raise")


class SetChangedScreen(Popup):
    """A save refused because the filter set changed on the server after
    the change was planned: nothing was sent, and the form plans it
    again."""

    SCREEN = SET_CHANGED
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(SET_CHANGED)]

    # ------------------------------------------------------------------------
    def __init__(self, why: str):
        super().__init__(
            command(PLAN, "save").description.rstrip("."),
            [
                ("set-changed-why", why),
                (
                    "set-changed-again",
                    f"Close this, then Enter goes back to the form, where "
                    f"{named(ADD, 'plan')} plans it again.",
                ),
            ],
        )
