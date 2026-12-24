"""Saving the settings in force into the user's settings file (#584).

View, then Save settings to file, opens :class:`SaveSettingsScreen` over
the frame: what the save would change, line by line, before it changes
anything. ``y`` saves and Escape leaves the file alone.
"""

from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from . import prefs
from .frame import Gated
from .offer import SETTINGS, bindings
from .text import one_line

__all__ = ["SaveSettingsScreen", "home_words"]


# ----------------------------------------------------------------------------
def home_words(where: Path) -> str:
    """``where``, the home directory written ``~``."""
    try:
        return "~/" + str(where.relative_to(Path.home()))

    except ValueError:
        return str(where)


class SaveSettingsScreen(Gated, ModalScreen[None]):
    """What saving the settings in force would change in the settings
    file: each line, its value now and the value it gets; or the file it
    would make. Focus starts on Save; ``y`` saves, Escape cancels."""

    SCREEN = SETTINGS
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(SETTINGS)]

    # Over the frame, which stays seen round it, in the terminal's
    # colours too.
    DEFAULT_CSS = """
    SaveSettingsScreen {
        background: transparent;
        align: center middle;
        &:ansi {
            background: transparent;
        }
    }
    SaveSettingsScreen > Vertical {
        /* TODO: #601 - popup_width (advanced): a popup's width */
        width: 74;
        max-width: 100%;
        height: auto;
        max-height: 100%;
        padding: 0 1;
        border: solid $accent;
        border-title-style: bold;
        background: $panel;
    }
    SaveSettingsScreen #save-plan {
        margin: 1 0;
    }
    SaveSettingsScreen #save-refusal {
        color: $error;
        display: none;
    }
    SaveSettingsScreen #save-refusal.shown {
        display: block;
    }
    SaveSettingsScreen Horizontal {
        height: auto;
    }
    SaveSettingsScreen Button {
        margin-right: 2;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, plan: prefs.SavePlan):
        super().__init__()
        self.plan = plan

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        box = Vertical()
        box.border_title = "Save settings to your settings file?"

        with box:
            yield Static(
                Text(home_words(self.plan.where)), id="save-path", markup=False
            )
            yield Static(Text(self.words()), id="save-plan", markup=False)
            yield Static("", id="save-refusal", markup=False)

            with Horizontal():
                if self.plan.can_save:
                    yield Button("Save  y", id="save", compact=True)

                yield Button(
                    "Cancel  Esc" if self.plan.can_save else "Close  Esc",
                    id="cancel",
                    compact=True,
                )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.query_one(Button).focus()

    # ------------------------------------------------------------------------
    def words(self) -> str:
        """What the save would do, as the overlay says it."""
        plan = self.plan

        if plan.error:
            return (
                "Your settings file could not be read, so nothing can be "
                f"saved to it: {one_line(plan.error)}. Fix it by hand first."
            )

        if plan.create:
            width = max(len(key) for key in plan.values) + 3
            lines = [
                f"  {key:<{width}}{prefs.shown(value)}"
                for key, value in plan.values.items()
            ]

            return (
                "There is no settings file yet. Saving makes one with the "
                "settings in use now:\n\n" + "\n".join(lines)
            )

        lines = []

        if plan.changes:
            width = max(len(change.key) for change in plan.changes) + 3
            old = max(len(change.old) for change in plan.changes) + 3
            lines += [
                f"  {change.key:<{width}}{one_line(change.old):<{old}}"
                f"becomes   {change.new}"
                for change in plan.changes
            ]
            count = len(plan.changes)
            lines += [
                "",
                (
                    "Only this line changes."
                    if count == 1
                    else f"Only these {count} lines change."
                )
                + " Your comments and everything else in the file stay "
                "as you wrote them.",
            ]

        else:
            lines.append(
                "Your settings file already says this. Nothing to save."
            )

        if plan.refused:
            lines.append("")
            lines += [
                f"! {key} is written in a way mailctl will not rewrite; "
                "change it by hand."
                for key in plan.refused
            ]

        return "\n".join(lines)

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Save is offered only where there is something to save.
        if action == "save" and not self.plan.can_save:
            return False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()

        if event.button.id == "save":
            self.action_save()

        else:
            self.dismiss()

    # ------------------------------------------------------------------------
    def action_save(self) -> None:
        """Save, then say so on the tip row; a save that fails says why
        here, and the file is as it was."""
        try:
            keys = prefs.execute_save(self.plan)

        except (OSError, prefs.SaveRefused) as exc:
            reason = getattr(exc, "strerror", None) or str(exc)
            refusal = self.query_one("#save-refusal", Static)
            refusal.update(Text(f"Not saved: {one_line(reason)}."))
            refusal.add_class("shown")

            return

        self.dismiss()
        self.mailctl.settings_saved(self.plan, keys)
