"""The popups over Mail that ask about a message leaving its folder
(#548): deleting it, where that cannot be undone or takes every message
listed, or every one that matches (#635); choosing the folder to move it
to; and moving every message listed, or every match (#647).

What a delete does is mailctl's to say, never worked out here:
:class:`DeleteScreen` words the plan mailctl made, and
:class:`DeleteScopeScreen` the two it chooses between.
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from typing import ClassVar

from rich.cells import cell_len
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import Button, Input, RadioSet, Select, Static
from textual.widgets._select import SelectOverlay

from . import render
from .apply import CountField
from .fit import cut, cut_middle
from .matches import (
    TEXT_WIDTH,
    FindingOverlay,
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
    MOVE_LISTED,
    MOVE_LISTED_TO,
    bindings,
    command,
    enter_binding,
    key_words,
)
from .popup import LimitScreen, Popup, named
from .text import one_line

__all__ = [
    "DELETING",
    "MOVING",
    "MOVING_TO_NEW",
    "DeleteLimitScreen",
    "DeleteScopeScreen",
    "DeleteScreen",
    "MoveField",
    "MoveLimitScreen",
    "MoveListedField",
    "MoveListedScreen",
    "MoveListedToScreen",
    "MoveScopeScreen",
    "MoveScreen",
    "Removal",
    "Scope",
    "ScopeScreen",
    "ToFolderScreen",
    "about",
    "heading",
]

# How much of a From or a Subject a popup shows: two lines of it.
# TODO: #601 - popup_message_words (advanced): From, Subject
ABOUT_WIDTH = 120

# How much of a folder's name a question about a group shows: one line of it
# at 60 columns, with its quotes and what follows it.
# TODO: #601 - popup_folder_name (advanced): name shown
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


# ----------------------------------------------------------------------------
def folder_words(name: object) -> str:
    """A folder's name, quoted, as a question about a group shows it: a
    long one keeps its end, which tells it from its siblings."""
    return render.quoted(cut_middle(one_line(str(name or "")), FOLDER_WIDTH))


# ----------------------------------------------------------------------------
def where_they_are(one: bool) -> str:
    """What Close does to mail not moved, ``one`` message or more."""
    return f"leave {'it where it is' if one else 'them where they are'}"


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
    """One answer to how many go: the plan that does it, how many of the
    matches it leaves, and the limit it is over, if it is over one."""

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


class ScopeScreen(Popup):
    """Asked where more match than are ``listed``: whether those go, or
    ``every`` match, each planned already (#635). It starts on those
    listed, or on neither where even they are over the limit, as choosing
    one is what raises it. Dismissed with ``listed``, ``all`` or None.
    ``search`` says whether the list is a search's, or a folder's own.

    ``GO`` is what the popup does to them: the action of its lower-case key
    and the id of the button that stands for it, both moving the choice to
    a folder."""

    GO: ClassVar[str]

    DEFAULT_CSS = """
    ScopeScreen > Vertical > RadioChoice {
        margin: 1 0 0 0;
        width: 100%;
    }
    ScopeScreen > Vertical > RadioChoice.-line {
        layout: vertical;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, listed: Scope, every: Scope, search: bool):
        self.scopes = {"listed": listed, "all": every}
        self.chosen = "" if listed.limit is not None else "listed"
        folder = folder_words(every.plan.get("folder"))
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
        go = key_words(str(command(self.SCREEN, self.GO).key))
        self.labels = {
            "listed": f"Move {listed.count}  {go}",
            "all": f"Move all {total}  {go}",
        }
        super().__init__(
            f"{self.GO.capitalize()} messages",
            [
                ("scope-what", f"{listed.count} {are} listed. {holds}"),
                ("scope-keys", self.key_lines()),
            ],
            ((self.GO, self.labels["all"]),),
        )

    # ------------------------------------------------------------------------
    @property
    def scope(self) -> Scope | None:
        return self.scopes.get(self.chosen)

    # ------------------------------------------------------------------------
    def choice_words(self, scope: Scope, them: str, one: bool) -> str:
        """What the keys do with ``scope``, the choice: ``them`` names its
        messages in the sentence, and ``one`` says it is a single
        message."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def key_lines(self) -> str:
        """What the keys do for the choice as it stands."""
        scope = self.scope

        if scope is None:
            return (
                f"Choose which to {self.GO}. mailctl {self.GO}s at most "
                f"{self.scopes['listed'].limit} in one run; either choice "
                "raises that for this run."
            )

        every = self.chosen == "all"
        them = f"all {scope.count}" if every else f"the {scope.count} listed"
        words = self.choice_words(scope, them, scope.count == 1 and not every)

        if scope.limit is None:
            return words

        return (
            f"mailctl {self.GO}s at most {scope.limit} in one run; this "
            f"choice raises that for this run. {words}"
        )

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        what, keys = super().compose_lines()

        yield what
        yield RadioChoice(self.choices, self.chosen, id="scope")
        yield keys

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()
        # Enter never answers, so the button is the mouse's; ``y`` is its
        # key.
        self.query_one(f"#{self.GO}", Button).can_focus = False
        self.show_choice()

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        return self.query_one("#scope")

    # ------------------------------------------------------------------------
    def show_choice(self) -> None:
        """The sentence and the button, as the choice now is."""
        self.lines[1] = ("scope-keys", self.key_lines())
        self.query_one("#scope-keys", Static).update(Text(self.lines[1][1]))

        go = self.query_one(f"#{self.GO}", Button)
        go.display = self.wanted(self.GO)

        if go.display:
            go.label = Text(self.labels[self.chosen])
            # A new label alone keeps the old one's width.
            go.refresh(layout=True)

        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        event.stop()
        self.chosen = self.query_one("#scope", RadioChoice).value
        self.show_choice()

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        return action != self.GO or self.scope is not None

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        self.dismiss(self.chosen if ident == self.GO else None)


class DeleteScopeScreen(ScopeScreen):
    """Whether those listed are deleted, or every match. ``y`` or the
    button moves the choice to the trash folder; for good takes a capital
    ``Y``, and every match its count typed first, as nobody has seen them
    all."""

    SCREEN = DELETE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DELETE)]
    GO = "delete"

    DEFAULT_CSS = """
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
    def choice_words(self, scope: Scope, them: str, one: bool) -> str:
        close = f"or Close to keep {'it' if one else 'them'}."

        if not scope.for_good:
            key = key_words(str(command(DELETE, "delete").key))
            trash = folder_words(scope.plan.get("destination"))

            return f"Press {key} to move {them} to {trash}, {close}"

        key = key_words(str(command(DELETE, "delete_for_good").key))

        return (
            f"Type {scope.count}, then press capital {key} to delete "
            f"them all for good, {close} They cannot be brought back."
            if self.chosen == "all"
            else f"Press capital {key} to delete {them} for good, {close} "
            f"{'It' if one else 'They'} cannot be brought back. A "
            f"lower-case {key.lower()} does nothing."
        )

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        yield from super().compose_lines()

        with Horizontal(id="scope-typed-row"):
            yield Static(
                f"Type {self.scopes['all'].count} to confirm:", markup=False
            )
            yield ScopeCountField(id="scope-typed", type="integer")
            yield Static("", id="scope-first", markup=False)

    # ------------------------------------------------------------------------
    def show_choice(self) -> None:
        """The count's field too, empty, as a count typed for one choice
        never stands for a later one; it has the focus where it is needed."""
        super().show_choice()
        self.query_one("#scope-typed", Input).value = ""
        self.query_one("#scope-first", Static).update("")
        self.query_one("#scope-typed-row").display = self.typing

        if self.typing:
            self.query_one("#scope-typed").focus()

    # ------------------------------------------------------------------------
    @property
    def typing(self) -> bool:
        """Whether the choice takes its count typed first."""
        scope = self.scope

        return self.chosen == "all" and scope is not None and scope.for_good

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


# ############################################################################
# Moving
# ############################################################################


class MoveField(Input):
    """The folder to move a message to, typed; its Enter moves it."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(MOVE, "submit")]


class MoveListedField(Input):
    """The folder to move every message listed to, typed; its Enter goes on
    to the question."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(MOVE_LISTED_TO, "submit")
    ]


class MoveFolder(ListSelect):
    """The folder to move mail to: the filter form's drop-down, open as the
    popup opens, on no folder until one is typed or gone to, so Enter alone
    moves nothing (#683). Choosing one answers the popup; Escape closes the
    popup with it."""

    PROMPT = "choose a folder"
    # The whole row, beside a scroll bar, but for what a note after the name
    # takes. Both its ends show, since choosing one with ``m`` moves the
    # message at once.
    NAME_WIDTH = TEXT_WIDTH - 3

    # ------------------------------------------------------------------------
    def width_beside(self, beside: str) -> int:
        return self.NAME_WIDTH - (cell_len(beside) + 1 if beside else 0)

    # ------------------------------------------------------------------------
    def fitted(self, words: str, width: int) -> str:
        return cut_middle(words, width)

    # ------------------------------------------------------------------------
    def action_show_overlay(self) -> None:
        if self.expanded:
            return

        super().action_show_overlay()
        # Textual highlights the first folder as the list opens; undo that.
        self.query_one(FindingOverlay).highlighted = None

    # ------------------------------------------------------------------------
    def on_select_overlay_dismiss(self, event: SelectOverlay.Dismiss) -> None:
        if not event.lost_focus:
            self.screen.dismiss(None)


class ToFolderScreen(Popup):
    """The folder to move mail in ``folder`` to, asked as ``label`` under
    ``lines``: chosen from the account's ``folders``, its own left out; or
    typed, where they are not known. ``only`` are those that hold only
    folders, which the list says beside them (#711). Dismissed with the
    folder, or None."""

    FIELD: ClassVar[type[Input]]

    DEFAULT_CSS = row_css("ToFolderScreen")

    # ------------------------------------------------------------------------
    def __init__(
        self,
        heading: str,
        lines: list[tuple[str, str]],
        label: str,
        folder: str,
        folders: FolderGroups | None,
        only: Collection[str] = (),
    ):
        super().__init__(heading, lines)
        self.label = label
        # What is typed before the list is open to read it; None once it is
        # open.
        self.early: str | None = ""
        server, user = folders or ([], [])
        self.entries = grouped(
            (
                [name for name in server if name != folder],
                [name for name in user if name != folder],
            ),
            only=only,
        )

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        yield from super().compose_lines()
        yield from row(
            self.label,
            MoveFolder(self.entries, None, id="move-folder")
            if self.entries
            else self.FIELD(placeholder="the folder's name", id="move-folder"),
        )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()

        for select in self.query(MoveFolder):
            self.call_after_refresh(self.open_list, select)

    # ------------------------------------------------------------------------
    def open_list(self, select: MoveFolder) -> None:
        select.action_show_overlay()

        if self.early:
            select.query_one(FindingOverlay).find(self.early)

        self.early = None

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """A letter typed while the list is still opening finds a folder
        once it is open."""
        if not (event.is_printable and event.character):
            return

        if self.early is not None:
            self.early += event.character

        else:
            for select in self.query(MoveFolder):
                if select.expanded:
                    select.query_one(FindingOverlay).find(event.character)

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


class MoveScreen(ToFolderScreen):
    """The folder to move ``message`` to, which choosing it does."""

    SCREEN = MOVE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MOVE)]
    FIELD = MoveField

    # ------------------------------------------------------------------------
    def __init__(
        self,
        message: dict,
        folder: str,
        folders: FolderGroups | None,
        only: Collection[str] = (),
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
            "Move it to",
            folder,
            folders,
            only,
        )


class MoveListedToScreen(ToFolderScreen):
    """The folder to move the ``count`` messages listed to, which choosing
    it does not yet do. At the top of the screen, its list short, so the
    list open under the field covers neither the field nor the words at 60
    columns by 20 rows (#647)."""

    SCREEN = MOVE_LISTED_TO
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MOVE_LISTED_TO)]
    FIELD = MoveListedField

    DEFAULT_CSS = """
    MoveListedToScreen {
        align: center top;
    }
    MoveListedToScreen MoveFolder > SelectOverlay {
        max-height: 10;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        count: int,
        folder: str,
        folders: FolderGroups | None,
        only: Collection[str] = (),
    ):
        are = "is" if count == 1 else "are"
        choose = (
            "Choose a folder."
            if folders is not None
            else "Type another folder's name and press Enter."
        )
        super().__init__(
            heading("move_listed"),
            [
                (
                    "move-listed-what",
                    f"{render.messages_words(count)} {are} listed from "
                    f"{folder_words(folder)}. {choose} Nothing moves until "
                    "you answer the next question.",
                )
            ],
            "Move it to" if count == 1 else "Move them to",
            folder,
            folders,
            only,
        )


class MoveListedScreen(Popup):
    """Asked before ``plan``, a ``mail.move.plan``'s of every message
    listed, is carried out. Close, the button the focus starts on, or ``n``
    leaves them; ``y`` or the button moves them (#647)."""

    SCREEN = MOVE_LISTED
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MOVE_LISTED)]

    # ------------------------------------------------------------------------
    def __init__(self, plan: dict):
        count = int(plan.get("count") or 0)
        key = key_words(str(command(MOVE_LISTED, "move").key))
        them = "it" if count == 1 else "them"
        super().__init__(
            heading("move_listed"),
            [
                (
                    "move-what",
                    f"Move the {render.messages_words(count)} listed from "
                    f"{folder_words(plan.get('folder'))} to "
                    f"{folder_words(plan.get('destination'))}?",
                ),
                (
                    "move-only",
                    "Only the messages in the list go. Any others in the "
                    "folder stay.",
                ),
                (
                    "move-keys",
                    f"Press {key} to move {them}, or Close to "
                    f"{where_they_are(count == 1)}.",
                ),
            ],
            (("move", f"Move {them}  {key}"),),
        )

    # ------------------------------------------------------------------------
    def action_move(self) -> None:
        self.dismiss("move")


class MoveLimitScreen(LimitScreen):
    """Every message listed, but more than mailctl moves in one run."""

    SCREEN = CEILING
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CEILING)]

    # ------------------------------------------------------------------------
    def __init__(self, count: int, limit: object):
        super().__init__(
            heading("move_listed"),
            f"Can't move all {render.messages_words(count)} listed: mailctl "
            f"moves at most {limit} in one run. Nothing has been moved.",
            f"To move all {count}, press {named(CEILING, 'raise_limit')}. "
            "It still asks before anything is moved.",
            count,
        )


class MoveScopeScreen(ScopeScreen):
    """Whether those listed are moved, or every match, to the folder
    already chosen: ``y`` or the button does either (#647)."""

    SCREEN = MOVE_LISTED
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MOVE_LISTED)]
    GO = "move"

    # ------------------------------------------------------------------------
    def choice_words(self, scope: Scope, them: str, one: bool) -> str:
        key = key_words(str(command(MOVE_LISTED, "move").key))

        return (
            f"Press {key} to move {them} to "
            f"{folder_words(scope.plan.get('destination'))}, or Close to "
            f"{where_they_are(one)}."
        )

    # ------------------------------------------------------------------------
    def action_move(self) -> None:
        self.dismiss(self.chosen)


# ############################################################################
# A group of messages
# ############################################################################


@dataclass(frozen=True)
class Removal:
    """What is done to every message listed, or every match, and how it is
    asked about: the API's ``method``, whose ``.plan`` is waited on as
    ``looking``; ``nothing``, what a no comes to, and ``if_stopped``, what
    stopping the plan does; and the popups that ask which of them go
    (``scope``) and offer to raise the ``limit``."""

    method: str
    looking: str
    nothing: str
    scope: type[ScopeScreen]
    limit: Callable[[int, object], LimitScreen]
    if_stopped: str = ""


DELETING = Removal(
    "mail.delete",
    "Looking at what to delete",
    "Nothing was deleted.",
    DeleteScopeScreen,
    DeleteLimitScreen,
)
MOVING = Removal(
    "mail.move",
    "Looking at what to move",
    "Nothing was moved.",
    MoveScopeScreen,
    MoveLimitScreen,
    if_stopped="Nothing was moved.",
)

# The same once the folder has been created for it (#711).
MOVING_TO_NEW = replace(
    MOVING,
    nothing="The folder was created. Nothing was moved.",
    if_stopped="The folder was created. Nothing was moved.",
)
