"""The popups over Mail that ask about a message leaving its folder
(#548): deleting it, where that cannot be undone or takes every message
listed, or every one that matches (#635), and choosing the folder to move
it to.

What a delete does is mailctl's to say, never worked out here:
:class:`DeleteScreen` words the plan mailctl made, and
:class:`DeleteScopeScreen` the two it chooses between.
"""

from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import Button, Input, RadioSet, Select, Static
from textual.widgets._select import SelectOverlay

from . import render
from .apply import CountField
from .fit import cut
from .matches import (
    FolderGroups,
    ListSelect,
    RadioChoice,
    grouped,
    row,
    row_css,
)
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
    "DeleteScopeScreen",
    "DeleteScreen",
    "MoveField",
    "MoveScreen",
    "Scope",
    "about",
    "heading",
]

# How much of a From or a Subject a popup shows: two lines of it.
ABOUT_WIDTH = 120

# How much of a folder's name DeleteScopeScreen shows: one line of it at 60
# columns, with its quotes and what follows it.
FOLDER_WIDTH = 48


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


@dataclass(frozen=True)
class Scope:
    """One answer to how many to delete: the ``mail.delete.plan`` that does
    it, how many of the matches it leaves, and the limit it is over, if it
    is over one."""

    plan_id: str
    plan: dict
    left: int
    limit: object = None

    # ------------------------------------------------------------------------
    @property
    def count(self) -> int:
        return int(self.plan.get("count") or 0)

    # ------------------------------------------------------------------------
    @property
    def for_good(self) -> bool:
        """Anything but a plain False is the delete that cannot be
        undone."""
        return self.plan.get("discard") is not False


class ScopeCountField(CountField):
    """The count that deletes every match for good. ``n`` closes the popup
    from here too."""

    SCREEN_KEYS = ("y", "Y", "n")


class DeleteScopeScreen(Popup):
    """Asked where more match than are ``listed``: whether those go, or
    ``every`` match, each planned already (#635). It starts on those
    listed, or on neither where even they are over the limit, as choosing
    one is what raises it. ``y`` or the button moves the choice to the
    trash folder; for good takes a capital ``Y``, and every match its count
    typed first, as nobody has seen them all. Dismissed with ``listed``,
    ``all`` or None. ``search`` says whether the list is a search's, or a
    folder's own."""

    SCREEN = DELETE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DELETE)]

    DEFAULT_CSS = """
    DeleteScopeScreen > Vertical > RadioChoice {
        margin: 1 0 0 0;
        width: 100%;
    }
    DeleteScopeScreen > Vertical > RadioChoice.-line {
        layout: vertical;
    }
    DeleteScopeScreen > Vertical > #scope-typed-row Static {
        width: auto;
        padding: 0 1 0 0;
    }
    DeleteScopeScreen > Vertical > #scope-typed-row {
        /* Tight, so Close stays on a screen of 20 lines. */
        margin: 0;
    }
    DeleteScopeScreen #scope-typed {
        width: 12;
        margin-right: 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, listed: Scope, every: Scope, search: bool):
        self.scopes = {"listed": listed, "all": every}
        self.chosen = "" if listed.limit is not None else "listed"
        folder = self.folder_words(every.plan.get("folder"))
        total = every.count
        are = "message is" if listed.count == 1 else "messages are"
        holds = (
            f"{total} match this search in {folder}."
            if search
            else f"{folder} holds {render.messages_words(total)}."
        )
        rest = f"{listed.left} not listed"
        self.choices = [
            (f"The {listed.count} listed", "listed"),
            (
                f"All {total} that match, {rest}"
                if search
                else f"All {total} in the folder, {rest}",
                "all",
            ),
        ]
        go = key_words(str(command(DELETE, "delete").key))
        self.labels = {
            "listed": f"Move {listed.count}  {go}",
            "all": f"Move all {total}  {go}",
        }
        super().__init__(
            "Delete messages",
            [
                ("scope-what", f"{listed.count} {are} listed. {holds}"),
                ("scope-keys", self.key_lines()),
            ],
            (("delete", self.labels["all"]),),
        )

    # ------------------------------------------------------------------------
    @staticmethod
    def folder_words(name: object) -> str:
        return render.quoted(cut(one_line(str(name or "")), FOLDER_WIDTH))

    # ------------------------------------------------------------------------
    @property
    def scope(self) -> Scope | None:
        return self.scopes.get(self.chosen)

    # ------------------------------------------------------------------------
    def key_lines(self) -> str:
        """What the keys do for the choice as it stands."""
        scope = self.scope

        if scope is None:
            return (
                "Choose which to delete. mailctl deletes at most "
                f"{self.scopes['listed'].limit} in one run; either choice "
                "raises that for this run."
            )

        every = self.chosen == "all"
        them = f"all {scope.count}" if every else f"the {scope.count} listed"
        one = scope.count == 1 and not every
        close = f"or Close to keep {'it' if one else 'them'}."

        if not scope.for_good:
            key = key_words(str(command(DELETE, "delete").key))
            trash = self.folder_words(scope.plan.get("destination"))
            words = f"Press {key} to move {them} to {trash}, {close}"

        else:
            key = key_words(str(command(DELETE, "delete_for_good").key))
            words = (
                f"Type {scope.count}, then press capital {key} to delete "
                f"them all for good, {close} They cannot be brought back."
                if every
                else f"Press capital {key} to delete {them} for good, {close} "
                f"{'It' if one else 'They'} cannot be brought back. A "
                f"lower-case {key.lower()} does nothing."
            )

        if scope.limit is None:
            return words

        return (
            f"mailctl deletes at most {scope.limit} in one run; this choice "
            f"raises that for this run. {words}"
        )

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        what, keys = super().compose_lines()

        yield what
        yield RadioChoice(self.choices, self.chosen, id="scope")
        yield keys

        with Horizontal(id="scope-typed-row"):
            yield Static(
                f"Type {self.scopes['all'].count} to confirm:", markup=False
            )
            yield ScopeCountField(id="scope-typed", type="integer")
            yield Static("", id="scope-first", markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()
        # Enter never deletes, so the button is the mouse's; ``y`` is its
        # key.
        self.query_one("#delete", Button).can_focus = False
        self.show_choice()

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        return self.query_one("#scope")

    # ------------------------------------------------------------------------
    def show_choice(self) -> None:
        """The sentence, the button and the count's field, as the choice
        now is."""
        scope = self.scope
        self.lines[1] = ("scope-keys", self.key_lines())
        self.query_one("#scope-keys", Static).update(Text(self.lines[1][1]))

        go = self.query_one("#delete", Button)
        go.display = scope is not None and not scope.for_good

        if go.display:
            go.label = Text(self.labels[self.chosen])
            # A new label alone keeps the old one's width.
            go.refresh(layout=True)

        self.query_one("#scope-typed-row").display = self.typing
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    @property
    def typing(self) -> bool:
        """Whether the choice takes its count typed first."""
        scope = self.scope

        return self.chosen == "all" and scope is not None and scope.for_good

    # ------------------------------------------------------------------------
    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        event.stop()
        self.chosen = self.query_one("#scope", RadioChoice).value
        # A count typed for one choice never stands for a later one.
        self.query_one("#scope-typed", Input).value = ""
        self.query_one("#scope-first", Static).update("")
        self.show_choice()

        if self.typing:
            self.query_one("#scope-typed").focus()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.query_one("#scope-first", Static).update("")

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        # Enter never deletes.
        event.stop()

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("delete", "delete_for_good"):
            scope = self.scope

            return scope is not None and (
                (action == "delete_for_good") is scope.for_good
            )

        return True

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        self.dismiss(self.chosen if ident == "delete" else None)

    # ------------------------------------------------------------------------
    def action_delete(self) -> None:
        self.dismiss(self.chosen)

    # ------------------------------------------------------------------------
    def action_delete_for_good(self) -> None:
        count = str(self.scopes["all"].count)
        typed = self.query_one("#scope-typed", Input).value.strip()

        if self.typing and typed != count:
            self.query_one("#scope-first", Static).update(
                f"Type {count} first."
            )

            return

        self.dismiss(self.chosen)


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
