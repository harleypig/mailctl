"""The frame every screen sits in, and how the user finds what it offers.

A screen of a section is framed (:class:`Framed`): the menu bar across the
top (:class:`MenuBar`), the screen's own body, and a band across the
bottom: a line, the tip row over the status line (#584). F10, Alt and a
menu's letter, or a click opens a menu (:class:`MenuScreen`); ``?`` opens
the key map (:class:`KeyMapScreen`) and ``Ctrl+P`` the command list
(:class:`GatedCommands`). All three are built from :data:`.offer.COMMANDS`
and nothing else, so none offers what the provider withholds, nor any of
Textual's own commands.
"""

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar, cast

from rich.cells import cell_len
from rich.text import Text
from textual import events, on, work
from textual.actions import parse
from textual.app import ComposeResult
from textual.await_complete import AwaitComplete
from textual.binding import BindingType
from textual.command import (
    CommandPalette,
    DiscoveryHit,
    Hit,
    Hits,
    Matcher,
    Provider,
)
from textual.containers import Horizontal, Vertical
from textual.dom import DOMNode
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Input, OptionList, Rule, Static, TextArea

from .client import CANCELLED, ApiError, ApiGone, Call
from .fit import cut
from .offer import (
    ANYWHERE,
    COMMANDS,
    ENTER,
    KEYS,
    MENU,
    MENUS,
    Command,
    bindings,
    key_words,
    offered,
)
from .pause import Rest
from .scroll import ScrollPane
from .text import one_line
from .wait import (
    NOTHING_CHANGED,
    SHOW_AFTER,
    Stopped,
    Wait,
    halted_words,
    stopped_words,
    wait_line,
)

if TYPE_CHECKING:
    from .app import MailctlApp

__all__ = [
    "NOWHERE_BACK",
    "ClosesOnce",
    "CommandScreen",
    "Framed",
    "Gated",
    "GatedCommands",
    "KeyMapScreen",
    "MenuBar",
    "MenuEntry",
    "MenuScreen",
    "key_map",
    "menu_entries",
    "menus_shown",
]

# How a list and a form are moved around in, by Textual's own keys: no
# command of ours, so they are written here for the key map.
MOVE_AROUND = (
    ("Up, Down", "move in a list"),
    ("PgUp, PgDn, Home, End", "move further in a list"),
    ("Tab, Shift+Tab", "move between fields"),
)


# ----------------------------------------------------------------------------
def action_name(action: str) -> str:
    """The name of ``action``, without its namespace or parameters."""
    return parse(action)[1]


# ############################################################################
# Closing
# ############################################################################


class ClosesOnce(Screen):
    """A screen that closes itself and never the one under it.

    Textual's ``dismiss`` closes whichever screen is on top, so a second
    Enter queued before this one had gone closed the screen underneath,
    or ended the app where that was the last (#645). Name it after a
    Textual screen among the bases: Textual takes its styles from the
    first."""

    # The second it takes no key for, where it can open under somebody
    # typing (#544 - drafts).
    rest: Rest | None = None

    # ------------------------------------------------------------------------
    def dismiss(self, result: Any = None) -> AwaitComplete:
        if not self.is_active:
            return AwaitComplete.nothing()

        return super().dismiss(result)


# ############################################################################
# Gating
# ############################################################################


class Gated(ClosesOnce):
    """A screen whose keys are its commands in ``offer.COMMANDS``. One the
    provider does not offer is hidden; one the screen, as it stands, has
    no use for is dimmed, and pressing it says why (R5, D5)."""

    SCREEN: ClassVar[str]

    # Whether its commands wait for mailctl to have its settings. A menu's
    # and About's do not: they only move about, on a first run too.
    NEEDS_SETTINGS: ClassVar[bool] = True

    # ------------------------------------------------------------------------
    @property
    def mailctl(self) -> "MailctlApp":
        return cast("MailctlApp", self.app)

    # The request this screen waits on, if any: one at a time.
    wait: Wait | None = None

    # What a drag of the screen's line started from, while one is on.
    drag_from: int | None = None

    # The server the screen's own reads ask (:mod:`.retry`), where it has
    # any.
    SERVER: ClassVar[str] = ""

    # Leaving the section stopped these reads; each starts again when the
    # user comes back to it (#599).
    left: tuple[Callable[[], object], ...] = ()

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Escape is Stop while a wait is on and Back otherwise, and only
        # the one in force is offered, so the footer says which (#514). A
        # drag comes before the wait: Escape calls it off, and the wait
        # goes on (#705).
        stops = self.wait is not None and self.drag_from is None

        if action == "stop":
            return stops

        if action == "back" and stops:
            return False

        for item in COMMANDS:
            if item.screen == self.SCREEN and item.action == action:
                if not offered(item, self.mailctl.capabilities):
                    return False

                if (
                    self.NEEDS_SETTINGS
                    and self.mailctl.needs_settings
                    and action != "back"
                ):
                    return None

                return True if self.wanted(action) else None

        return True

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        """Whether the screen, as it stands, has a use for ``action``."""
        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        """Why ``action`` cannot be used now, where the screen can say."""
        return None

    # ------------------------------------------------------------------------
    def reworded(self, action: str) -> str:
        """The words of ``action`` as the screen stands, as the address a
        reply goes from; empty where its own words do."""
        return ""

    # ------------------------------------------------------------------------
    def repathed(self, action: str) -> str:
        """The command path of ``action`` as the screen stands; empty where
        its own is right."""
        return ""

    # ------------------------------------------------------------------------
    def offers(self, action: str) -> bool:
        """Whether this screen's command or form option ``action`` is
        offered under the provider's capabilities."""
        return any(
            offered(item, self.mailctl.capabilities)
            for item in COMMANDS
            if item.screen == self.SCREEN and item.action == action
        )

    # ------------------------------------------------------------------------
    def leave(self) -> None:
        """Stop what this screen waits on to read, as the user goes to
        another section, so the API's one-at-a-time queue is not held by an
        answer nobody will see; a change under way is left to finish. A
        read that can be started again is, on coming back."""
        for wait in self.waits():
            if wait.write:
                continue

            if wait.redo is not None:
                wait.quiet = True
                self.left += (wait.redo,)

            if wait is self.wait:
                self.action_stop()

            else:
                self.mailctl.retries.end(wait, Stopped())

    # ------------------------------------------------------------------------
    def come_back(self) -> None:
        """Start again what leaving the section stopped; not once a login
        was not accepted, since going to a section is not asking for the
        password to be sent again (#599)."""
        left, self.left = self.left, ()

        if left and not self.mailctl.retries.may_send(self.SERVER):
            self.not_read_again()

            return

        for redo in left:
            self.show_status("")
            redo()

    # ------------------------------------------------------------------------
    def not_read_again(self) -> None:
        """Coming back started no read that leaving had stopped."""

    # ------------------------------------------------------------------------
    def waits(self) -> list[Wait]:
        """Every request of this screen's still waited for, the oldest
        first: one asked while another is on takes the line from it."""
        return [
            wait
            for wait in self.mailctl.retries.waits
            if wait.screen is self and not wait.over.done()
        ]

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        self.dismiss()

    # ------------------------------------------------------------------------
    def action_stop(self) -> None:
        """Stop the wait: ask the API to stop the request, and give the
        screen back at once. Its answer, when it comes, says what it did;
        in the pause before a retry there is none to come."""
        wait = self.wait

        if wait is None or wait.call is None:
            return

        for other in self.waits():
            # Its retry is on no line, so this is the one way to stop it.
            if other is not wait and other.retry:
                self.mailctl.retries.end(other, Stopped())

        self.mailctl.retries.end(wait, Stopped())
        self.wait = None
        self.waited(wait)

        if wait.pausing:
            self.stopped_answer(
                "" if wait.quiet else stopped_words(wait, wait.failure)
            )

        else:
            self.show_stopping(f"Stopping: {wait.doing} ...")
            self.app.run_worker(
                self._stopped(wait, wait.call), group="stopped"
            )

        self.refresh_bindings()

    # ------------------------------------------------------------------------
    async def _stopped(self, wait: Wait, call: Call) -> None:
        try:
            answer: Any = await call.future

        except ApiError as exc:
            answer = exc

        except Exception:
            # The API ended: the app says so on a screen of its own.
            return

        self.stopped_answer("" if wait.quiet else stopped_words(wait, answer))

        if not isinstance(answer, ApiError):
            self.ran_anyway(wait, answer)

        elif answer.code != CANCELLED:
            self.failed_anyway(wait, answer)

    # ------------------------------------------------------------------------
    def stopped_answer(self, words: str) -> None:
        """Say what a stopped request did, once the API has answered;
        nothing, where the user has left its section."""
        self.show_status(words)

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """A stopped request that ran to its end: show what it did, where
        that is more than the status line says."""

    # ------------------------------------------------------------------------
    def failed_anyway(self, wait: Wait, exc: ApiError) -> None:
        """A stopped request that had begun, and then failed with ``exc``:
        show what it may have left."""

    # ------------------------------------------------------------------------
    def waiting(self, wait: Wait) -> None:
        """A wait has begun on this screen."""

    # ------------------------------------------------------------------------
    def waited(self, wait: Wait) -> None:
        """A wait has ended on this screen, answered or stopped."""

    # ------------------------------------------------------------------------
    def show_status(self, words: str, attention: bool = False) -> None:
        """Say what is happening on the screen; a framed screen has a
        status line for it."""

    # ------------------------------------------------------------------------
    def show_stopping(self, words: str) -> None:
        """Say that a request is being stopped."""
        self.show_status(words)

    # ------------------------------------------------------------------------
    async def ask(
        self,
        method: str,
        params: dict | None = None,
        *,
        doing: str,
        write: bool = False,
        if_stopped: str = "",
        since: float | None = None,
        redo: Callable[[], object] | None = None,
    ) -> Any:
        """Send a request and wait for its answer, showing the wait.

        Returns the result; raises ``ApiError`` or ``ApiGone`` as the client
        does, and ``Stopped`` once the user has stopped it. A worker that is
        cancelled, as quitting does, asks the API to stop it too. A login
        the server refuses for a password just typed is asked again, by the
        app (section 3.10); a read that could not connect is tried again,
        all of it one wait (:mod:`.retry`). ``since`` and ``redo`` are
        :class:`Wait`'s."""
        wait = Wait(method, doing, write, if_stopped, since, redo)
        wait.screen = self

        try:
            return await self.mailctl.carry(
                wait, params, lambda: self.retrying(wait)
            )

        finally:
            if self.wait is wait:
                self.wait = None
                self.waited(wait)
                self.refresh_bindings()
                self.hand_back()

    # ------------------------------------------------------------------------
    def take(self, wait: Wait) -> None:
        """``wait`` is the one the screen shows, and Escape stops."""
        self.wait = wait
        self.waiting(wait)
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def retrying(self, wait: Wait) -> None:
        """``wait`` is to be tried again; one that lost the line to a wait
        now over shows itself again."""
        if self.wait is None:
            self.take(wait)

    # ------------------------------------------------------------------------
    def hand_back(self) -> None:
        """A wait is over: an older one being tried again has the line."""
        if self.app.is_running:
            for wait in reversed(self.waits()):
                if wait.retry:
                    self.take(wait)

                    return

    # ------------------------------------------------------------------------
    def read_again(self) -> object:
        """Read again what this screen shows, after a login that came too
        late for its own request."""
        return None


# ############################################################################
# The frame
# ############################################################################


@dataclass(frozen=True)
class MenuEntry:
    """One entry of an open menu: the command, what runs it, whether it
    can be used now (None while it cannot), its switch's state, None for
    an entry that is no switch, whether that switch is one of a set
    (``(x)``, not ``[x]``), and the key it shows here."""

    command: Command
    target: DOMNode
    usable: bool
    checked: bool | None
    radio: bool = False
    keys: str = ""


# ----------------------------------------------------------------------------
def described(item: Command, under: DOMNode) -> Command:
    """``item`` in the words ``under`` has for it now, and with the command
    line of what it does there."""
    if not isinstance(under, Gated):
        return item

    return replace(
        item,
        description=under.reworded(item.action) or item.description,
        path=under.repathed(item.action) or item.path,
    )


# ----------------------------------------------------------------------------
def shown_key(item: Command, under: Screen) -> str:
    """The key ``item``'s menu entry shows over ``under``: its own, or the
    key a widget binds for it, while that widget's pane has the focus."""
    if item.key:
        return key_words(item.key)

    if item.menu_key is None:
        return ""

    focused = getattr(under, "pane_with_focus", None)
    panes = (item.pane,) if isinstance(item.pane, str) else item.pane

    if panes is not None and (focused is None or focused() not in panes):
        return ""

    return key_words(item.menu_key)


# ----------------------------------------------------------------------------
def menu_entries(
    app: "MailctlApp", under: Screen, menu: str
) -> list[MenuEntry]:
    """The entries of ``menu`` over the screen ``under``: its own commands
    and those offered anywhere, each offered by the provider. One the
    screen hides, as Stop while nothing waits, is left out; one it has no
    use for now is listed, to say why when chosen."""
    screen = getattr(under, "SCREEN", None)
    found: list[MenuEntry] = []
    seen: set[str] = set()

    # Each group together, in the list's order within it.
    for item in sorted(COMMANDS, key=lambda each: each.group):
        if item.menu != menu or item.description in seen:
            continue

        target: DOMNode

        if item.screen == ANYWHERE:
            target = app

        elif item.screen == screen:
            target = under

        else:
            continue

        if not offered(item, app.capabilities):
            continue

        state = usable(target, item)

        if state is False:
            continue

        _namespace, name, parameters = parse(item.action)
        radio = name in ("section", "theme")

        if name == "section":
            # The Go menu marks the section shown.
            checked = parameters[:1] == (app.current_mode,)

        elif name == "theme":
            # The View menu marks the theme in force.
            checked = parameters[:1] == (app.prefs.theme,)

        elif item.checked:
            checked = bool(getattr(under, item.checked, False))

        else:
            checked = None

        seen.add(item.description)
        found.append(
            MenuEntry(
                described(item, target),
                target,
                state is True,
                checked,
                radio,
                shown_key(item, under),
            )
        )

    return found


# ----------------------------------------------------------------------------
def menus_shown(app: "MailctlApp", under: Screen) -> list[str]:
    """The menus with an entry over ``under``, in the bar's order: a menu
    the screen has no use for is not on the bar (#584)."""
    return [name for name, _key in MENUS if menu_entries(app, under, name)]


class MenuBar(Widget):
    """The menus the screen offers, across the top, and how to open them;
    the account at the right. The open menu's title is bracketed and
    reversed, so it reads without colour (R20)."""

    DEFAULT_CSS = """
    MenuBar {
        height: 1;
        width: 1fr;
        background: $panel;
    }
    """

    # What opens a menu, said on the bar itself.
    HINT = "F10 menus"

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.spans: list[tuple[str, int, int]] = []

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.screen.bindings_updated_signal.subscribe(self, self.changed)
        self.watch(self.app, "account", self.changed, init=False)
        self.watch(self.app, "menu_open", self.changed, init=False)

    # ------------------------------------------------------------------------
    def on_unmount(self) -> None:
        self.screen.bindings_updated_signal.unsubscribe(self)

    # ------------------------------------------------------------------------
    def changed(self, *_args: object) -> None:
        self.refresh()

    # ------------------------------------------------------------------------
    def render(self) -> Text:
        app = cast("MailctlApp", self.app)
        bar = Text(" ")
        self.spans = []
        open_name = app.menu_open if app.menu_owner is self.screen else None

        for name in menus_shown(app, self.screen):
            start = bar.cell_len

            if name == open_name:
                bar.append(f"[{name}]", style="bold reverse")

            else:
                bar.append(f" {name} ")

            self.spans.append((name, start, bar.cell_len))
            bar.append(" ")

        right = self.HINT
        account = one_line(app.account)

        if account:
            right = f"{account}  {right}"

        room = self.size.width - bar.cell_len - 1

        if room > len(self.HINT):
            right = cut(right, room)
            bar.append(" " * (room - Text(right).cell_len))
            bar.append(right)

        return bar

    # ------------------------------------------------------------------------
    def name_at(self, x: int) -> str | None:
        """The menu whose title is at column ``x``, if any."""
        for name, start, end in self.spans:
            if start <= x < end:
                return name

        return None

    # ------------------------------------------------------------------------
    def start_of(self, name: str) -> int:
        for each, start, _end in self.spans:
            if each == name:
                return start

        return 0

    # ------------------------------------------------------------------------
    async def on_click(self, event: events.Click) -> None:
        name = self.name_at(event.x)

        if name is not None:
            event.stop()
            await self.app.run_action(f"menu({name!r})")


# The tip row's kinds of words, each a class for its colour.
KINDS = ("-attention", "-note", "-notification", "-prompt", "-tip")


class Notice(Static):
    """The tip row, above the status line: what the user must see, first;
    then a notification of what just happened, the screen's own prompt,
    and, with none of those, a tip, muted. A screen may put its prompt
    over its own notes (``prompt_first``). Always there, blank when there
    is nothing to say, so the panes never move (#584). The tips are the
    only filler, kept apart from the rest (:meth:`filler`)."""

    DEFAULT_CSS = """
    Notice {
        height: 1;
        padding: 0 1;
        color: $warning;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    Notice.-note, Notice.-prompt {
        color: $text;
    }
    Notice.-tip {
        color: $text-muted;
    }
    """

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.watch(self.app, "notice", self.show_notice)

    # ------------------------------------------------------------------------
    def filler(self) -> str:
        """The tip, shown only while there is nothing else to say."""
        app = cast("MailctlApp", self.app)

        return app.notice if app.notice_is_tip else ""

    # ------------------------------------------------------------------------
    def show_notice(self, *_args: object) -> None:
        app = cast("MailctlApp", self.app)
        screen = self.screen
        note = getattr(screen, "note_words", "")
        prompt = getattr(screen, "prompt_words", "")
        prompt_first = getattr(screen, "prompt_first", False)

        if note and not prompt_first:
            urgent = getattr(screen, "attention", False)
            words, kind = note, "-attention" if urgent else "-note"

        elif app.notice and not app.notice_is_tip:
            words, kind = app.notice, "-notification"

        elif prompt:
            words, kind = prompt, "-prompt"

        else:
            words, kind = self.filler(), "-tip"

        self.update(Text(words))
        self.set_class(bool(words), "shown")

        for each in KINDS:
            self.set_class(each == kind, each)


# Why Escape does nothing on the first screen of a section.
NOWHERE_BACK = "nothing to go back to; 1 to 3 change section."


class Framed(Gated):
    """A screen in a section: the frame around the body it composes."""

    SECTION: ClassVar[str]

    # Whether the screen's own body says why mailctl could not start, so
    # that the tip row need not (#527).
    SAYS_TROUBLE: ClassVar[bool] = False

    DEFAULT_CSS = """
    Framed #band {
        height: 1;
        margin: 0;
        color: $border-blurred;
    }
    Framed #status-line {
        height: 1;
        padding: 0 1;
    }
    Framed #place {
        width: auto;
        padding: 0 2 0 0;
        text-style: bold;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    Framed #place.-empty {
        display: none;
    }
    /* Which retry it is, and how to stop it, need the room (#599). */
    Framed.-retrying #place {
        display: none;
    }
    Framed #status {
        width: 1fr;
        color: $text-muted;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    """

    # The status line says what the app and the server are doing: a wait
    # under way, or, while nothing is, what the screen shows of where it
    # is (STEADY). The tip row says what the user must see: a note of what
    # was just done, or one needing attention, which goes at the next key
    # or click; and the screen's own prompt, while it stands (#584).
    STEADY = "steady"
    WAITING = "wait"
    NOTE = "note"
    ATTENTION = "attention"

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.status_words = ""
        self.steady_words = ""
        self.status_kind = self.STEADY
        self.note_words = ""
        self.note_kind = ""
        self.prompt_words = ""
        # Whether the prompt shows over a note, as one that runs out must.
        self.prompt_first = False
        self.ticker: Timer | None = None
        self.tick = 0

    # ------------------------------------------------------------------------
    @property
    def attention(self) -> bool:
        """Whether the tip row says something the user must see."""
        return self.note_kind == self.ATTENTION

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield MenuBar()
        yield from self.compose_body()
        # Drawn, not tinted, so it is there without colour too.
        yield Rule(id="band", line_style="solid")
        yield Notice(markup=False)

        with Horizontal(id="status-line"):
            yield Static(self.where_words(), id="place", markup=False)
            yield Static(Text(self.status_shown()), id="status", markup=False)

    # ------------------------------------------------------------------------
    def where_words(self) -> Text:
        """The status line's start: where in the section the screen is,
        where the screen does not show it already. Never the section or
        the account, which the screen and the menu bar show (#584)."""
        return Text(self.where())

    # ------------------------------------------------------------------------
    def where(self) -> str:
        """Where in the section the screen is, for the status line."""
        return ""

    # ------------------------------------------------------------------------
    def place_room(self) -> int:
        """The columns there are for where the screen is: its usual share
        of the status line, or more where the words after it leave more
        (#526); beside a wait, only what its words leave, so that what
        Escape does is never the part cut off (#591)."""
        # The line's padding, and the gap after where the screen is.
        line = self.app.size.width - 2
        # TODO: #601 - place_share (advanced): share of the status line
        usual = line * 60 // 100 - 2
        left = line - 2 - cell_len(self.status_shown())

        return left if self.status_kind == self.WAITING else max(usual, left)

    # ------------------------------------------------------------------------
    def show_where(self) -> None:
        words = self.where_words()

        for widget in self.query("#place").results(Static):
            widget.set_class(not words.plain, "-empty")
            widget.update(words)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.watch(self.app, "message", self.show_status_line)

        trouble = not self.SAYS_TROUBLE

        if trouble and self.mailctl.needs_settings:
            self.show_prompt(self.mailctl.needs_settings)

        elif trouble and self.mailctl.start_failure:
            self.show_status(self.mailctl.start_failure, attention=True)

        elif self.mailctl.prefs.note:
            # Said once, on the first screen shown.
            self.show_status(self.mailctl.prefs.note)
            self.mailctl.prefs.note = ""

    # ------------------------------------------------------------------------
    def waiting(self, wait: Wait) -> None:
        """Show the wait on the status line once it has lasted a moment,
        moving, its seconds counting (R15)."""
        self.tick = 0

        # A search asked while the folders are still being read takes the
        # line from that wait, whose ticker nothing else would stop.
        if self.ticker is not None:
            self.ticker.stop()

        # TODO: #601 - wait_tick (advanced): indicator's step, seconds
        self.ticker = self.set_interval(0.1, self.show_wait)

    # ------------------------------------------------------------------------
    def waited(self, wait: Wait) -> None:
        """The wait's line goes with it: what the line said is no longer
        so (#584)."""
        if self.ticker is not None:
            self.ticker.stop()
            self.ticker = None

        self.remove_class("-retrying")

        if self.status_kind == self.WAITING:
            self.put_status(self.steady_words, self.STEADY)

    # ------------------------------------------------------------------------
    def not_read_again(self) -> None:
        """Say so, where what the read last said is not still there."""
        if not self.note_words:
            self.show_status(
                halted_words(
                    "Not read",
                    self.mailctl.retries.why,
                    "Ctrl+R",
                    self.mailctl.asked_password,
                ),
                attention=True,
            )

    # ------------------------------------------------------------------------
    def show_wait(self) -> None:
        wait = self.wait

        if wait is None or not (wait.retry or wait.elapsed() >= SHOW_AFTER):
            return

        self.tick += 1
        self.set_class(bool(wait.retry), "-retrying")
        dragging = self.drag_from is not None
        # The line's padding is two columns.
        room = self.app.size.width - 2
        self.put_status(
            wait_line(wait, self.tick, dragging, room), self.WAITING
        )

    # ------------------------------------------------------------------------
    def retrying(self, wait: Wait) -> None:
        super().retrying(wait)
        self.show_wait()

    # ------------------------------------------------------------------------
    def show_stopping(self, words: str) -> None:
        """A stopped request, until the API says what it did: the app at
        work, so on the status line."""
        self.put_status(words, self.WAITING)

    # ------------------------------------------------------------------------
    def stopped_answer(self, words: str) -> None:
        """What a stopped request did, on the tip row; the status line is
        the screen's again, unless another wait has begun."""
        if self.wait is None and self.status_kind == self.WAITING:
            self.put_status(self.steady_words, self.STEADY)

        if words:
            self.show_status(words)

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield from ()

    # ------------------------------------------------------------------------
    def focused_menu(self, names: list[str]) -> str:
        """The menu, of ``names`` on the bar, that F10 opens: the first,
        where the screen has no pane to choose by."""
        return names[0]

    # ------------------------------------------------------------------------
    def show_status(self, words: str, attention: bool = False) -> None:
        """Say what just happened on the tip row, until the next key or
        click; ``attention``, something the user must see. No words, and
        the row is the prompt's or the tips' again (#584)."""
        if not words:
            self.put_note("", "")

        else:
            self.put_note(words, self.ATTENTION if attention else self.NOTE)

    # ------------------------------------------------------------------------
    def show_prompt(self, words: str) -> None:
        """What the screen is waiting for the user to do, as a plan's
        question, on the tip row while it stands. Shown at once, in place
        of a note, since the screen it was about has changed; none, and a
        note stands."""
        self.prompt_words = words
        if words:
            self.put_note("", "")

        else:
            self.put_note(self.note_words, self.note_kind)

    # ------------------------------------------------------------------------
    def show_steady(self, words: str) -> None:
        """What the status line says while nothing else stands: what the
        screen shows of where it is, as Mail's count in the folder."""
        self.steady_words = words

        if self.status_kind == self.STEADY:
            self.put_status(words, self.STEADY)

    # ------------------------------------------------------------------------
    def user_acted(self) -> None:
        """A key pressed or a click: a note of what was done before it is
        no longer what is happening (#584)."""
        self.mailctl.acted = True

        if self.note_kind:
            self.put_note("", "")

    # ------------------------------------------------------------------------
    def on_mouse_down(self, event: events.MouseDown) -> None:
        """A click anywhere on the screen, before the click itself: as a
        key, the app's to see before any binding, is (#584)."""
        self.user_acted()

    # ------------------------------------------------------------------------
    def status_shown(self) -> str:
        """The status line: a wait first; then a message of the app's or
        the server's; then the screen's steady words."""
        if self.status_kind == self.WAITING:
            return self.status_words

        return self.mailctl.message or self.status_words

    # ------------------------------------------------------------------------
    def show_status_line(self, *_args: object) -> None:
        for widget in self.query("#status").results(Static):
            widget.update(Text(self.status_shown()))

    # ------------------------------------------------------------------------
    def put_status(self, words: str, kind: str) -> None:
        """The status line's words, one line, cut short rather than
        wrapped."""
        self.status_words = words
        self.status_kind = kind
        self.show_status_line()

    # ------------------------------------------------------------------------
    def put_note(self, words: str, kind: str) -> None:
        """The tip row's note, or none, and the row drawn again."""
        self.note_words = words
        self.note_kind = kind

        for notice in self.query(Notice).results(Notice):
            notice.show_notice()

        # A tip's time does not run under a note or a prompt.
        if self.is_attached:
            self.mailctl.row_moved()

    # ------------------------------------------------------------------------
    def pane_with_focus(self) -> str:
        """The pane with the focus; empty where the screen has none."""
        return ""

    # ------------------------------------------------------------------------
    def tip_states(self) -> frozenset[str]:
        """The states this screen is in that a tip depends on (``tips``)."""
        return frozenset()

    # ------------------------------------------------------------------------
    def takes_text(self) -> bool:
        """Whether a plain key, such as ``c`` or ``1``, is typed into a
        field rather than run as a command."""
        return isinstance(self.focused, (Input, TextArea))

    # ------------------------------------------------------------------------
    def failed(
        self,
        exc: ApiError | ApiGone,
        heading: str,
        short: str,
        again: str = "",
        then: str = "",
        in_place: bool = False,
        also: str = "",
        retry_key: str = "",
        once: bool = False,
        first: str = "",
        change: bool = False,
    ) -> None:
        """A request that failed where only the user can go on: said in
        full in a popup over the screen, and ``short`` left on the status
        line, until the next key after it closes; or nowhere, where the
        screen says it ``in_place``. ``again`` names the key that tries
        again; ``then``, how to go on, where no key does (#584); ``also``,
        what the popup adds to either; ``first``, what it says to do
        before pressing ``again``; ``retry_key``, the key the status
        line names after a failed connection where ``then`` has the
        popup's words; ``once``, no popup where one has said that the
        connection failed and nothing has been read since (#599);
        ``change``, that mail or a folder was to be changed, so that the
        popup is never lost unseen (#542)."""
        self.mailctl.failed(
            self,
            exc,
            heading,
            short,
            again,
            then,
            in_place=in_place,
            also=also,
            retry_key=retry_key,
            once=once,
            first=first,
            change=change,
        )

    # ------------------------------------------------------------------------
    @work(group="discard")
    async def discarding(self, plan_id: str) -> None:
        """Tell the API that nobody will carry out the plan ``plan_id``."""
        # A plan the API no longer holds needs no discarding.
        with contextlib.suppress(ApiError, ApiGone):
            await self.mailctl.client.request(
                "plan.discard", {"plan_id": plan_id}
            )

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        self.mailctl.row_moved()

        # Not where a menu closed on the way to another section.
        if self.app.screen is self:
            self.come_back()
            self.mailctl.show_owed()

    # ------------------------------------------------------------------------
    def on_screen_suspend(self) -> None:
        self.mailctl.row_moved()

    # ------------------------------------------------------------------------
    def on_descendant_focus(self) -> None:
        self.mailctl.row_moved()

    # ------------------------------------------------------------------------
    def may_ask(self, *plan_ids: str) -> bool:
        """Whether a question may open over this screen: not once the user
        has opened something else over it, the command list say, where the
        next letter typed would answer it. The plans ``plan_ids`` are then
        discarded, and the tip row says that nothing was changed (#521)."""
        if self.is_active:
            return True

        for plan_id in filter(None, plan_ids):
            self.discarding(plan_id)

        self.show_status(NOTHING_CHANGED)

        return False

    # ------------------------------------------------------------------------
    async def question(self, popup: Screen[Any], *plan_ids: str) -> Any:
        """Open ``popup``, about ``plan_ids``, and return its answer;
        ``Stopped`` is raised where it may not open."""
        if not self.may_ask(*plan_ids):
            raise Stopped

        return await self.app.push_screen_wait(popup)

    # ------------------------------------------------------------------------
    def dimmed_words(self, key: str, what: str, reason: str) -> str:
        """What a dimmed ``key`` pressed says, ``what`` being its command's
        words."""
        return f"{key}: {reason}" if what == key else f"{key} {what}: {reason}"

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """A dimmed key pressed says why it cannot be used now (R5)."""
        active = self.active_bindings.get(event.key)

        if active is None or active.enabled:
            return

        reason = self.why(action_name(active.binding.action)) or "not now."
        key = key_words(event.key)
        words = self.dimmed_words(key, active.binding.description, reason)

        # Cut, it would lose what to do; the key alone still names it.
        if cell_len(words) > self.app.size.width - 2:
            words = f"{key}: {reason}"

        self.show_status(words)


# ############################################################################
# The key map
# ############################################################################


# ----------------------------------------------------------------------------
def usable(target: DOMNode, item: Command) -> bool | None:
    """``target``'s answer for ``item``: True, None for dimmed, or False
    for hidden."""
    _namespace, name, parameters = parse(item.action)

    return target.check_action(name, parameters)


# ----------------------------------------------------------------------------
def key_map(app: "MailctlApp", under: Screen) -> list[tuple[str, list]]:
    """Every key of ``under`` and every global key, grouped as the key map
    shows them, each a ``(keys, words)`` row. A key the provider does not
    offer is left out; one not usable now says so."""
    screen = getattr(under, "SCREEN", None)
    here: dict[str, list[str]] = {}
    # The keys the widget with the focus binds for itself: the tree's,
    # a list's, the message's.
    own = getattr(getattr(under, "focused", None), "OWN_KEYS", ())

    for item in (*COMMANDS, *ENTER, *own):
        if item.screen != screen or item.key is None or item.retired:
            continue

        if not offered(item, app.capabilities):
            continue

        # A widget's key for one of the screen's commands is dimmed as
        # the command is.
        state = (
            usable(under, item)
            if item in COMMANDS or item.action.startswith("screen.")
            else True
        )

        if state is False:
            continue

        words = described(item, under).description
        words += "" if state else " (not now)"
        here.setdefault(words, []).append(key_words(item.key))

    go_to: list[tuple[str, str]] = []
    whole: dict[str, list[str]] = {}

    for item in COMMANDS:
        if item.screen != ANYWHERE or item.key is None:
            continue

        if action_name(item.action) == "menu" and item.action != "menu":
            continue

        if action_name(item.action) == "section":
            go_to.append((item.key, item.description))

        else:
            whole.setdefault(item.description, []).append(key_words(item.key))

    return [
        ("Move around", list(MOVE_AROUND)),
        (
            "This screen",
            [(", ".join(keys), words) for words, keys in here.items()],
        ),
        ("Go to", go_to),
        (
            "App",
            [
                (
                    ", ".join(keys),
                    words + ("; q not in a text field" if "q" in keys else ""),
                )
                for words, keys in whole.items()
            ],
        ),
    ]


class KeyMapScreen(Gated, ModalScreen[None]):
    """Every key of the screen under it and the global keys, grouped;
    ``?`` or Escape closes it (R2)."""

    SCREEN = KEYS
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(KEYS)]

    DEFAULT_CSS = """
    KeyMapScreen {
        align: center middle;
    }
    KeyMapScreen > Vertical {
        /* TODO: #601 - key_list_width (advanced): the key list's popup */
        width: 76;
        max-width: 100%;
        height: auto;
        max-height: 100%;
        padding: 0 1;
        border: tall $accent;
        background: $panel;
    }
    KeyMapScreen VerticalScroll {
        height: auto;
        max-height: 1fr;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, under: Screen):
        super().__init__()
        self.under = under

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        with Vertical():
            with ScrollPane():
                yield Static(self.lines(), id="key-map", markup=False)

            yield Static("Esc or ? closes it.", markup=False)

    # ------------------------------------------------------------------------
    def lines(self) -> Text:
        rows = []

        for group, items in key_map(self.mailctl, self.under):
            if not items:
                continue

            rows.append(group)
            rows += [f"  {keys:<24}{words}" for keys, words in items]

        return Text("\n".join(rows))


# ############################################################################
# The command list
# ############################################################################


class GatedCommands(Provider):
    """``Ctrl+P``'s list: the commands of the screen it was opened over,
    and the global ones, each offered by the provider and usable now. The
    app's only command provider, so none of Textual's own commands is
    listed (D4)."""

    # ------------------------------------------------------------------------
    def entries(self) -> list[tuple[Command, DOMNode]]:
        """Each command the list offers, with what runs it."""
        app = cast("MailctlApp", self.app)
        screen = getattr(self.screen, "SCREEN", None)
        found: list[tuple[Command, DOMNode]] = []
        seen: set[str] = set()

        for item in COMMANDS:
            if action_name(item.action) in ("command_palette", "menu"):
                continue

            # A command with no key is a form's option, but on ANYWHERE,
            # where only this list offers it, or one that says otherwise.
            if (
                item.key is None
                and item.screen != ANYWHERE
                and not item.listed
            ):
                continue

            if item.retired or item.key_only:
                continue

            target: DOMNode

            if item.screen == ANYWHERE:
                target = app

            elif item.screen == screen:
                target = self.screen

            else:
                continue

            if not offered(item, app.capabilities):
                continue

            if usable(target, item) is not True:
                continue

            if item.description in seen:
                continue

            seen.add(item.description)
            found.append((described(item, target), target))

        return found

    # ------------------------------------------------------------------------
    def runner(self, item: Command, target: DOMNode):
        async def run() -> None:
            await self.app.run_action(item.action, target)

        return run

    # ------------------------------------------------------------------------
    def help(self, item: Command) -> str:
        key = shown_key(item, self.screen)
        words = f"Key: {key}" if key else "No key"

        if item.path:
            words += f". On the command line: mailctl {item.path}"

        return words

    # ------------------------------------------------------------------------
    @staticmethod
    def highlighted(matcher: Matcher, words: str) -> Text:
        """``words`` with what matched marked. Textual's own ``highlight``
        reads them as markup, and one may name an address."""
        shown = Text(words)
        _score, offsets = matcher.fuzzy_search.match(matcher.query, words)

        for offset in offsets:
            if not words[offset].isspace():
                shown.stylize(
                    matcher.match_style.rich_style, offset, offset + 1
                )

        return shown

    # ------------------------------------------------------------------------
    async def discover(self) -> Hits:
        for item, target in self.entries():
            yield DiscoveryHit(
                # As text: a description may name an address.
                Text(item.description),
                self.runner(item, target),
                text=item.description,
                help=self.help(item),
            )

    # ------------------------------------------------------------------------
    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)

        for item, target in self.entries():
            score = max(
                matcher.match(item.description),
                matcher.match(item.path or ""),
            )

            if score > 0:
                yield Hit(
                    score,
                    self.highlighted(matcher, item.description),
                    self.runner(item, target),
                    text=item.description,
                    help=self.help(item),
                )


# Textual's own CommandPalette and Screen differ in how their private
# handlers are declared, which pyright reports of any class with both.
class CommandScreen(  # pyright: ignore[reportIncompatibleMethodOverride]
    CommandPalette, ClosesOnce
):
    """The command list itself: Textual's, run once however quickly Enter
    is pressed again (#645)."""

    # ------------------------------------------------------------------------
    @on(Input.Submitted)
    @on(OptionList.OptionSelected)
    def chosen(self, event: Message) -> None:
        # Textual's own handlers run the command each time they are told.
        if not self.is_active:
            event.prevent_default()


# ############################################################################
# The menus
# ############################################################################


class MenuList(Widget, can_focus=True):
    """An open menu's entries, one a line: each with its key, a switch
    with ``[x]`` or ``[ ]``, and one not usable now ending ``(not now)``.
    The entry the cursor is on starts with ``>`` and is reversed, so it
    reads without colour (R20)."""

    DEFAULT_CSS = """
    MenuList {
        width: auto;
        height: auto;
        border: solid $border;
        padding: 0 1 0 0;
        background: $panel;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, entries: list[MenuEntry], highlighted: int = 0):
        super().__init__()
        self.entries = entries
        self.highlighted = highlighted

    # ------------------------------------------------------------------------
    def lines(self) -> list[str]:
        """Each entry's line, the cursor's mark aside."""
        boxed = any(entry.checked is not None for entry in self.entries)
        words = []

        for entry in self.entries:
            box = ""

            if boxed and entry.checked is None:
                box = "    "

            elif boxed:
                marks = "()" if entry.radio else "[]"
                box = f"{marks[0]}{'x' if entry.checked else ' '}{marks[1]} "

            words.append(box + entry.command.description)

        width = max((len(word) for word in words), default=0)
        keys = max((len(entry.keys) for entry in self.entries), default=0)

        return [
            f"{word:<{width}}  {entry.keys:<{keys}}"
            + ("" if entry.usable else "  (not now)")
            for word, entry in zip(words, self.entries, strict=True)
        ]

    # ------------------------------------------------------------------------
    def rows(self) -> list[int | None]:
        """What each row shows: an entry, by its index, or None for the
        line between two groups."""
        found: list[int | None] = []

        for index, entry in enumerate(self.entries):
            if index and entry.command.group != (
                self.entries[index - 1].command.group
            ):
                found.append(None)

            found.append(index)

        return found

    # ------------------------------------------------------------------------
    def get_content_width(self, container, viewport) -> int:
        return max((len(line) for line in self.lines()), default=0) + 2

    # ------------------------------------------------------------------------
    def get_content_height(self, container, viewport, width: int) -> int:
        return len(self.rows())

    # ------------------------------------------------------------------------
    def render(self) -> Text:
        text = Text()
        lines = self.lines()
        width = max((len(line) for line in lines), default=0) + 2

        for row, index in enumerate(self.rows()):
            if row:
                text.append("\n")

            if index is None:
                text.append("─" * width)

            elif index == self.highlighted:
                text.append(f"> {lines[index]}", style="bold reverse")

            else:
                text.append(f"  {lines[index]}")

        return text

    # ------------------------------------------------------------------------
    def entry_at(self, event: events.Click) -> int | None:
        """The entry a click is on: counted from the first drawn line, not
        the border above it, whose line ``event.y`` counts (#584)."""
        offset = event.get_content_offset(self)
        rows = self.rows()

        if offset is None or not 0 <= offset.y < len(rows):
            return None

        return rows[offset.y]

    # ------------------------------------------------------------------------
    async def on_click(self, event: events.Click) -> None:
        """A click on an entry runs it; one on the border, a line between
        groups, or an entry not usable now does nothing, the menu open."""
        event.stop()
        index = self.entry_at(event)

        if index is None or not self.entries[index].usable:
            return

        self.highlighted = index
        self.refresh()
        await cast(MenuScreen, self.screen).action_choose()


class MenuScreen(Gated, ModalScreen[None]):
    """An open menu, drawn over the screen under it below its title, so
    the panes do not move. Up and Down move in it, Enter or a click runs
    the entry, Left and Right go to the menu beside it, and Escape, F10
    or a click outside closes it; the focus goes back to where it was."""

    SCREEN = MENU
    NEEDS_SETTINGS = False
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MENU)]

    # Transparent, in the terminal's colours too: an ANSI colour has no
    # opacity, so a screen's own ANSI background hid everything under the
    # menu (#584).
    DEFAULT_CSS = """
    MenuScreen {
        background: transparent;
        align: left top;
        &:ansi {
            background: transparent;
        }
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, under: Screen, name: str):
        super().__init__()
        self.under = under
        self.name_open = name

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield MenuList(self.entries())

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.opened(self.name_open)

    # ------------------------------------------------------------------------
    def on_unmount(self) -> None:
        if self.mailctl.menu_owner is self.under:
            self.mailctl.menu_open = None
            self.mailctl.menu_owner = None

    # ------------------------------------------------------------------------
    def entries(self) -> list[MenuEntry]:
        return menu_entries(self.mailctl, self.under, self.name_open)

    # ------------------------------------------------------------------------
    def bar(self) -> MenuBar | None:
        found = self.under.query(MenuBar)

        return found.first() if found else None

    # ------------------------------------------------------------------------
    def opened(self, name: str) -> None:
        """Show ``name``'s entries, under its title on the bar."""
        self.name_open = name
        listing = self.query_one(MenuList)
        listing.entries = self.entries()
        listing.highlighted = 0
        self.mailctl.menu_owner = self.under
        self.mailctl.menu_open = name
        bar = self.bar()
        start = bar.start_of(name) if bar else 0
        # Beside the lines: the cursor's mark, the border and the padding.
        width = max((len(line) for line in listing.lines()), default=0) + 5
        listing.styles.offset = (
            max(0, min(start, self.size.width - width)),
            1,
        )
        listing.refresh(layout=True)
        listing.focus()

    # ------------------------------------------------------------------------
    def action_close(self) -> None:
        self.dismiss()

    # ------------------------------------------------------------------------
    def action_up(self) -> None:
        self.move(-1)

    # ------------------------------------------------------------------------
    def action_down(self) -> None:
        self.move(1)

    # ------------------------------------------------------------------------
    def move(self, step: int) -> None:
        listing = self.query_one(MenuList)

        if listing.entries:
            listing.highlighted = (listing.highlighted + step) % len(
                listing.entries
            )
            listing.refresh()

    # ------------------------------------------------------------------------
    def action_beside(self, step: int) -> None:
        """The menu beside this one on the bar, round from the end."""
        names = menus_shown(self.mailctl, self.under)

        if self.name_open in names:
            index = names.index(self.name_open)
            self.opened(names[(index + step) % len(names)])

    # ------------------------------------------------------------------------
    async def action_choose(self) -> None:
        """Run the entry the cursor is on, as its key does, on the screen
        under the menu; one not usable now says why on its status line."""
        # The second click of a double click, the menu closed by the first.
        if not self.is_active:
            return

        listing = self.query_one(MenuList)

        if not listing.entries:
            return

        entry = listing.entries[listing.highlighted]
        under = self.under
        self.dismiss()

        if not entry.usable:
            action = action_name(entry.command.action)

            if entry.target is self.app:
                reason = self.mailctl.why(action)

            elif isinstance(under, Gated):
                reason = under.why(action)

            else:
                reason = None

            if isinstance(under, Framed):
                under.show_status(
                    f"{entry.command.description}: {reason or 'not now.'}"
                )

            return

        self.app.call_later(
            self.app.run_action, entry.command.action, entry.target
        )

    # ------------------------------------------------------------------------
    async def on_click(self, event: events.Click) -> None:
        """A click on another title opens that menu; anywhere else outside
        the menu closes it."""
        bar = self.bar()

        if event.screen_y == 0 and bar is not None:
            name = bar.name_at(event.screen_x)

            if name is not None and name != self.name_open:
                self.opened(name)

                return

        self.dismiss()
