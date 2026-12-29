"""A refusal said in a popup over the screen it was met on (#584).

Each says what was asked, why it cannot be done, and what to do instead,
every word wrapped and none cut. Enter, Escape or a click on Close
closes it, and the focus goes back where it was. :class:`Popup` is that
shape; a filter that can't be edited (``sections.CantEditScreen``), an
apply over the message limit, a save refused because the filter set
changed, and any other request that failed where only the user can go on
(:class:`ErrorScreen`) are its four. The form's reset asks in the same
shape before it throws changes away (:class:`ResetScreen`), as it does
before a filter creates a folder under a name the mail server gives one of
its own (:class:`FolderAliasScreen`). Mail's search form is one too
(``find.FindScreen``), as are what is asked before a message is deleted
or moved (:mod:`.remove`) and before a filter is turned on or off, removed
or moved (:mod:`.change`), and a folder is created or renamed
(:mod:`.folders`).
"""

from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, Static

from . import render, retry
from .client import ApiError, ApiGone
from .fit import cut
from .frame import Gated
from .offer import (
    ADD,
    CEILING,
    ERROR,
    FILTERS,
    FOLDER_ALIAS,
    PLAN,
    RESET,
    SET_CHANGED,
    bindings,
    command,
    key_words,
)
from .scroll import ScrollPane
from .text import in_quotes, one_line
from .wait import halted_words, login_words

__all__ = [
    "NAME_WIDTH",
    "CeilingScreen",
    "ErrorScreen",
    "FolderAliasScreen",
    "LimitScreen",
    "Popup",
    "ResetScreen",
    "SetChangedScreen",
    "alias_words",
    "also",
    "error_words",
    "named",
    "short_words",
]


# How much of a filter's or a filter set's name a popup shows, so each fits
# 60 columns by 20 rows.
# TODO: #601 - popup_name (advanced): filter's name shown
NAME_WIDTH = 30

# What the popup adds to mailctl's words after a refused login, where the
# TUI was not asked for the password (#529).
RESTART_WHOLE = (
    "mailctl reads the password once, when it starts. Close this, correct "
    "the password, then quit with q and start the TUI again."
)

# The rows of a popup that are not its words: its border, and its buttons
# under a blank row.
AROUND = 4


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

    # The first button, which changes nothing.
    CLOSE = "Close  Esc"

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
    Popup > Vertical > Static {
        margin: 1 0 0 0;
    }
    Popup > Vertical > Horizontal {
        height: auto;
        margin: 1 0 0 0;
    }
    Popup > Vertical > Horizontal > Button {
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
            yield from self.compose_lines()

            with Horizontal():
                yield Button(self.CLOSE, id="close", compact=True)

                for ident, label in self.buttons:
                    yield Button(label, id=ident, compact=True)

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        """What the popup holds over its buttons."""
        for ident, words in self.lines:
            yield Static(Text(words), id=ident, markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.start().focus()

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        """What has the focus as the popup opens."""
        return self.query_one("#close", Button)

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.pressed(event.button.id)

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        """The button ``ident`` was pressed."""
        self.dismiss(None if ident == "close" else ident)

    # ------------------------------------------------------------------------
    async def action_words(self, way: str) -> None:
        """Scroll the popup's words by running their pane's own action
        ``way``. The keys in ``offer.scroll_keys`` run this, so the focus
        stays on the buttons."""
        await self.app.run_action(way, self.query_one(ScrollableContainer))


class LimitScreen(Popup):
    """More messages than mailctl changes in one run: ``why``, nothing
    having been changed, and ``again``, what raising the limit to
    ``count`` does, by ``l`` or the button."""

    SCREEN = CEILING
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CEILING)]

    # ------------------------------------------------------------------------
    def __init__(self, heading: str, why: str, again: str, count: int):
        raise_key = key_words(str(command(CEILING, "raise_limit").key))
        super().__init__(
            heading,
            [("ceiling-why", why), ("ceiling-raise", again)],
            (("raise", f"Raise the limit to {count}  {raise_key}"),),
        )

    # ------------------------------------------------------------------------
    def action_raise_limit(self) -> None:
        self.dismiss("raise")


class CeilingScreen(LimitScreen):
    """An apply that matches more messages than mailctl changes in one
    run: nothing was changed, and raising the limit plans it again, a
    plan that still asks first."""

    SCREEN = CEILING
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CEILING)]

    # ------------------------------------------------------------------------
    def __init__(self, name: str, count: int, limit: object, where: str):
        super().__init__(
            command(FILTERS, "apply").description.rstrip("."),
            f"Can't apply {render.quoted(name)}: "
            f"{render.messages_words(count)} match {where}, and mailctl "
            f"changes at most {limit} in one run. It never changes only "
            "some of them, so nothing has been changed.",
            f"To apply it to all {count}, press "
            f"{named(CEILING, 'raise_limit')}. That makes a fresh plan, "
            "which still asks before anything changes.",
            count,
        )


class ErrorScreen(Popup):
    """A request that failed where only the user can go on: what was
    asked as its heading, mailctl's words, and how to go on (#584). With
    ``check``, where a server may not be answering, it offers the check of
    the connection, and is dismissed with ``"check"`` for it: the menus do
    not open over a popup (#527). Words too long for the screen scroll, so
    the buttons are always on it (#599)."""

    SCREEN = ERROR
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ERROR)]

    DEFAULT_CSS = """
    ErrorScreen ScrollPane {
        height: auto;
    }
    ErrorScreen ScrollPane > Static {
        margin: 1 0 0 0;
    }
    """

    # Whether it is about a read no screen asked for, the first read of the
    # filters, so one about the screen shown takes its place (#599).
    of_none = False

    # ------------------------------------------------------------------------
    def __init__(
        self, heading: str, why: str, then: str = "", check: bool = False
    ):
        lines = [("error-why", why)]
        item = command(ERROR, "check")

        if then:
            lines.append(("error-then", then))

        super().__init__(
            heading,
            lines,
            ((("check", f"{item.description}  {item.key}"),) if check else ()),
        )
        self.check = check

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with ScrollPane(can_focus=False):
            yield from super().compose_lines()

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.query_one(ScrollPane).styles.max_height = max(
            1, event.size.height - AROUND
        )

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "check" and not self.check:
            return False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def action_check(self) -> None:
        self.dismiss("check")

    # ------------------------------------------------------------------------
    def go_on(self, then: str) -> None:
        """Say ``then`` of how to go on, in place of what was said."""
        self.lines = [self.lines[0], ("error-then", then)]

        for line in self.query("#error-then").results(Static):
            line.update(Text(then))


# ----------------------------------------------------------------------------
def error_words(
    exc: ApiError | ApiGone, again: str = "", first: str = ""
) -> tuple[str, str]:
    """What the error popup says of ``exc``: what happened, in mailctl's
    words, and how to go on, ``again`` the key that tries again and
    ``first`` what to do before that. After a
    failed connection they name no server, since its code does not say
    which it was; mailctl's words do (#591). After a refused login they
    name only a key that asks for the password, not one that sends the
    same one (#529)."""
    then = f"{again} tries again." if again else ""

    if isinstance(exc, ApiError) and retry.connection_failed(exc):
        steps = ["Check the network."]

        if exc.tries > 1:
            steps.insert(0, f"mailctl tried {exc.tries} times.")

        if first:
            steps.append(first)

        if then:
            # The key does nothing while the popup is open.
            steps.append(f"Close this, then {then}")

        return (
            f"The connection failed: {render.error_message(exc)}",
            " ".join(steps),
        )

    if retry.refusal(exc) and isinstance(exc, ApiError):
        if exc.asks is None:
            then = RESTART_WHOLE

        elif again:
            then = (
                f"Close this, then {exc.asks or again} asks for the "
                "password again."
            )

        return render.failure(exc), " ".join(filter(None, (first, then)))

    if first:
        then = f"{first} Close this, then {then}" if then else first

    return render.failure(exc), then


# ----------------------------------------------------------------------------
def short_words(exc: ApiError | ApiGone, short: str, again: str = "") -> str:
    """What the status line keeps of ``exc`` once its popup closes:
    ``short``, what could not be done, and why in a word; after a failed
    connection, short enough for 60 columns (#599). A refused login says
    so in their place, and how to go on (#529)."""
    refused = retry.refusal(exc)

    if render.part_way(exc):
        why = "it stopped part way"

        if retry.same_password(exc):
            again = ""

    elif refused and isinstance(exc, ApiError) and (again or exc.asks is None):
        return login_words(refused, exc.asks or again, exc.asks is not None)

    elif retry.connection_failed(exc):
        if isinstance(exc, ApiError) and (halted := exc.halted):
            return halted_words(short, halted, again, exc.asks is not None)

        return f"{short}: no connection." + (
            f" {again} retries." if again else ""
        )

    else:
        why = "mailctl refused"

    words = f"{short}: {why}."

    return f"{words} {again} tries again." if again else words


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


class ResetScreen(Popup):
    """Asked before the form's reset throws away what was changed: Close,
    the button the focus starts on, keeps the changes; ``y`` or the
    button resets (#584)."""

    SCREEN = RESET
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(RESET)]

    # ------------------------------------------------------------------------
    def __init__(self, editing: str | None):
        if editing is not None:
            back = f"the filter {render.quoted(editing)} as it was last saved"

        else:
            back = "how the form was when it opened"

        super().__init__(
            command(ADD, "reset").description.rstrip("."),
            [
                (
                    "reset-what",
                    f"Put every field back to {back}? What you changed "
                    "here since then is lost; nothing on the mail server "
                    "changes.",
                ),
                (
                    "reset-keys",
                    f"Press {named(RESET, 'reset')} to reset, or Close to "
                    "keep your changes.",
                ),
            ],
            (
                (
                    "reset",
                    f"Reset  {key_words(str(command(RESET, 'reset').key))}",
                ),
            ),
        )

    # ------------------------------------------------------------------------
    def action_reset(self) -> None:
        self.dismiss("reset")


# ----------------------------------------------------------------------------
def also(plan: dict) -> list[str]:
    """What ``plan`` changes beside the filter, a sentence each: how the
    whole set is laid out, and which filter set runs."""
    diff = plan.get("diff")
    found = []

    if isinstance(diff, dict) and diff.get("reformats"):
        found.append(
            "This also re-indents the whole filter set. No other filter "
            "changes."
        )

    # No active filter set is None, and stays so.
    names = {
        key: cut(one_line(str(plan[key])), NAME_WIDTH)
        for key in ("filterset", "active")
        if plan.get(key) is not None
    }

    if "activate" in plan and (words := render.activation({**plan, **names})):
        found.append(words)

    return found


# ----------------------------------------------------------------------------
def alias_words(folder: str, alias: dict) -> tuple[str, str]:
    """What is said of a folder to be called ``folder``, named as
    ``alias``, and the page that says so (#616)."""
    return (
        f"{in_quotes(alias.get('name', ''))} is a name the mail "
        "server's documentation gives its "
        f"{one_line(str(alias.get('role', '')))} folder, so the server may "
        f"treat {in_quotes(folder)} as one. See:",
        one_line(str(alias.get("reference", ""))),
    )


class FolderAliasScreen(Popup):
    """Asked before a filter creates ``folder``, named as ``alias``, a name
    the mail server's documentation gives one of its own folders: Close,
    the button the focus starts on, goes back to the form; ``y`` or the
    button goes on (#616)."""

    SCREEN = FOLDER_ALIAS
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FOLDER_ALIAS)]

    # ------------------------------------------------------------------------
    def __init__(self, folder: str, alias: dict):
        create = command(FOLDER_ALIAS, "create")
        what, reference = alias_words(folder, alias)
        super().__init__(
            "Folder name",
            [
                ("alias-what", what),
                ("alias-reference", reference),
                (
                    "alias-keys",
                    f"Press {named(FOLDER_ALIAS, 'create')} to go on, which "
                    "still asks before anything is saved, or Close to go "
                    "back to the form.",
                ),
            ],
            (
                (
                    "create",
                    f"{create.description}  {key_words(str(create.key))}",
                ),
            ),
        )

    # ------------------------------------------------------------------------
    def action_create(self) -> None:
        self.dismiss("create")
