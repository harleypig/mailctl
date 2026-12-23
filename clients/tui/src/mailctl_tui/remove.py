"""The popups over Mail that ask about a message leaving its folder
(#548): deleting it, where that cannot be undone or takes every message
listed, and choosing the folder to move it to.

What a delete does is mailctl's to say, never worked out here:
:class:`DeleteScreen` words the plan mailctl made.
"""

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.widget import Widget
from textual.widgets import Input, Select
from textual.widgets._select import SelectOverlay

from . import render
from .fit import cut
from .matches import FolderGroups, ListSelect, grouped, row, row_css
from .offer import (
    CEILING,
    DELETE,
    MAIL,
    MOVE,
    bindings,
    command,
    enter_binding,
    key_words,
)
from .popup import LimitScreen, Popup, named
from .text import one_line

__all__ = [
    "DeleteLimitScreen",
    "DeleteScreen",
    "MoveField",
    "MoveScreen",
    "about",
    "heading",
]

# How much of a From or a Subject a popup shows: two lines of it.
ABOUT_WIDTH = 120


# ----------------------------------------------------------------------------
def heading(action: str) -> str:
    """Mail's command ``action``, as the heading of a popup about it."""
    return command(MAIL, action).description.rstrip(".")


# ----------------------------------------------------------------------------
def about(message: dict) -> str:
    """Which message a popup is about: its From and its Subject."""
    sender = one_line(str(message.get("from") or "(none)"))
    subject = one_line(str(message.get("subject") or "(none)"))

    return (
        f"From:    {cut(sender, ABOUT_WIDTH)}\n"
        f"Subject: {cut(subject, ABOUT_WIDTH)}"
    )


class DeleteScreen(Popup):
    """Asked before ``plan``, a ``mail.delete.plan``'s, is carried out:
    one message for good, or, ``listed``, every message in the list.
    Close, the button the focus starts on, or ``n`` keeps them. ``y`` or
    the button moves those listed to the trash folder; for good, only a
    capital ``Y`` does it, so there is no button for Enter to press."""

    SCREEN = DELETE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DELETE)]

    # ------------------------------------------------------------------------
    def __init__(self, plan: dict, listed: bool = False):
        # Anything but a plain False is read as the delete that cannot be
        # undone.
        for_good = plan.get("discard") is not False
        self.for_good = for_good
        folder = render.quoted(plan.get("folder", ""))
        count = int(plan.get("count") or 0)

        if listed:
            them = f"the {render.messages_words(count)} listed from {folder}"
            lines = [
                (
                    "delete-what",
                    f"Delete {them} for good? They cannot be brought back."
                    if for_good
                    else f"Move {them} to "
                    f"{render.quoted(plan.get('destination', ''))}?",
                ),
                (
                    "delete-only",
                    "Only the messages in the list go. Any others in the "
                    "folder stay.",
                ),
            ]

        else:
            here = (
                f"This message is already in {folder}, the trash folder, so "
                "deleting it deletes it for good."
                if plan.get("in_trash")
                else "This message will be deleted for good, not moved to a "
                "trash folder."
            )
            messages = plan.get("messages") or [{}]
            lines = [
                ("delete-what", f"{here} It cannot be brought back."),
                ("delete-about", about(messages[0])),
            ]

        them = "them" if listed else "it"

        if for_good:
            key = key_words(str(command(DELETE, "delete_for_good").key))
            keys = (
                f"Press capital {key} to delete {them} for good, or Close "
                f"to keep {them}. A lower-case {key.lower()} does nothing."
            )
            buttons = ()

        else:
            key = key_words(str(command(DELETE, "delete").key))
            keys = f"Press {key} to move them, or Close to keep them."
            buttons = (("delete", f"Move them  {key}"),)

        lines.append(("delete-keys", keys))
        super().__init__(
            heading("delete_listed" if listed else "delete_for_good"),
            lines,
            buttons,
        )

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("delete", "delete_for_good"):
            return (action == "delete_for_good") is self.for_good

        return True

    # ------------------------------------------------------------------------
    def action_delete(self) -> None:
        self.dismiss("delete")

    # ------------------------------------------------------------------------
    def action_delete_for_good(self) -> None:
        self.dismiss("delete")


class DeleteLimitScreen(LimitScreen):
    """Every message listed, but more than mailctl deletes in one run."""

    SCREEN = CEILING
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CEILING)]

    # ------------------------------------------------------------------------
    def __init__(self, count: int, limit: object):
        super().__init__(
            heading("delete_listed"),
            f"Can't delete all {render.messages_words(count)} listed: "
            f"mailctl deletes at most {limit} in one run. Nothing has been "
            "deleted.",
            f"To delete all {count}, press {named(CEILING, 'raise_limit')}. "
            "It still asks before anything is deleted.",
            count,
        )


class MoveField(Input):
    """The folder to move a message to, typed; its Enter moves it."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(MOVE, "submit")]


class MoveFolder(ListSelect):
    """The folder to move a message to: the filter form's drop-down, open
    as the popup opens. Choosing one moves the message; Escape closes the
    popup with it."""

    PROMPT = "choose a folder"
    NAME_WIDTH = 40

    # ------------------------------------------------------------------------
    def on_select_overlay_dismiss(self, event: SelectOverlay.Dismiss) -> None:
        if not event.lost_focus:
            self.screen.dismiss(None)


class MoveScreen(Popup):
    """The folder to move ``message``, in ``folder``, to: chosen from the
    account's ``folders``, its own left out; or typed, where they are not
    known. Dismissed with the folder, or None."""

    SCREEN = MOVE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MOVE)]

    DEFAULT_CSS = row_css("MoveScreen")

    # ------------------------------------------------------------------------
    def __init__(
        self, message: dict, folder: str, folders: FolderGroups | None
    ):
        super().__init__(
            heading("move_message"),
            [
                ("move-about", about(message)),
                (
                    "move-keys",
                    f"It is in {render.quoted(folder)}. Enter on another "
                    "folder moves it there; typing a name finds it.",
                )
                if folders is not None
                else (
                    "move-keys",
                    f"It is in {render.quoted(folder)}. Type another "
                    "folder's name; Enter moves it there.",
                ),
            ],
        )
        server, user = folders or ([], [])
        self.entries = grouped(
            (
                [name for name in server if name != folder],
                [name for name in user if name != folder],
            )
        )

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        yield from super().compose_lines()
        yield from row(
            "Move it to",
            MoveFolder(self.entries, None, id="move-folder")
            if self.entries
            else MoveField(placeholder="the folder's name", id="move-folder"),
        )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()

        for select in self.query(MoveFolder):
            self.call_after_refresh(select.action_show_overlay)

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        return self.query_one("#move-folder")

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()

        if isinstance(event.value, str):
            self.dismiss(event.value)

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()

        if name := event.value.strip():
            self.dismiss(name)
