"""The frame every screen sits in, and how the user finds what it offers.

A screen of a section is framed (:class:`Framed`): the header naming the
account, the section bar, a notice line that shows only while it has
something to say, the screen's own body, a one-line status line, and the
footer. ``?`` opens the key map (:class:`KeyMapScreen`) and ``Ctrl+P`` the
command list (:class:`GatedCommands`); both are built from
:data:`.offer.COMMANDS` and nothing else, so neither offers what the
provider withholds, nor any of Textual's own commands.
"""

import asyncio
from typing import TYPE_CHECKING, Any, ClassVar, cast

from rich.text import Text
from textual import events
from textual.actions import parse
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.command import DiscoveryHit, Hit, Hits, Provider
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.dom import DOMNode
from textual.screen import ModalScreen, Screen
from textual.timer import Timer
from textual.widgets import Footer, Static

from .client import ApiError
from .offer import (
    ANYWHERE,
    COMMANDS,
    ENTER,
    KEYS,
    SECTIONS,
    Command,
    bindings,
    key_words,
    offered,
)
from .wait import SHOW_AFTER, Stopped, Wait, stopped_words, wait_line

if TYPE_CHECKING:
    from .app import MailctlApp

__all__ = [
    "Framed",
    "Gated",
    "GatedCommands",
    "KeyMapScreen",
    "key_map",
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
# Gating
# ############################################################################


class Gated(Screen):
    """A screen whose keys are its commands in ``offer.COMMANDS``. One the
    provider does not offer is hidden; one the screen, as it stands, has
    no use for is dimmed, and pressing it says why (R5, D5)."""

    SCREEN: ClassVar[str]

    # ------------------------------------------------------------------------
    @property
    def mailctl(self) -> "MailctlApp":
        return cast("MailctlApp", self.app)

    # The request this screen waits on, if any: one at a time.
    wait: Wait | None = None

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Escape is Stop while a wait is on and Back otherwise, and only
        # the one in force is offered, so the footer says which (#514).
        if action == "stop":
            return self.wait is not None

        if action == "back" and self.wait is not None:
            return False

        for item in COMMANDS:
            if item.screen == self.SCREEN and item.action == action:
                if not offered(item, self.mailctl.capabilities):
                    return False

                if self.mailctl.needs_settings and action != "back":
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
        answer nobody will see; a change under way is left to finish."""
        if self.wait is not None and not self.wait.write:
            self.action_stop()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        self.dismiss()

    # ------------------------------------------------------------------------
    def action_stop(self) -> None:
        """Stop the wait: ask the API to stop the request, and give the
        screen back at once. Its answer, when it comes, says what it did."""
        wait = self.wait

        if wait is None:
            return

        self.mailctl.client.cancel(wait.call)
        self.wait = None

        if not wait.stopped.done():
            wait.stopped.set_result(None)

        self.waited(wait)
        self.show_status(f"Stopping: {wait.doing} ...")
        self.refresh_bindings()
        self.app.run_worker(self._stopped(wait), group="stopped")

    # ------------------------------------------------------------------------
    async def _stopped(self, wait: Wait) -> None:
        try:
            answer: Any = await wait.call.future

        except ApiError as exc:
            answer = exc

        except Exception:
            # The API ended: the app says so on a screen of its own.
            return

        self.stopped_answer(stopped_words(wait, answer))

        if not isinstance(answer, ApiError):
            self.ran_anyway(wait, answer)

    # ------------------------------------------------------------------------
    def stopped_answer(self, words: str) -> None:
        """Say what a stopped request did, once the API has answered."""
        self.show_status(words)

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """A stopped request that ran to its end: show what it did, where
        that is more than the status line says."""

    # ------------------------------------------------------------------------
    def waiting(self, wait: Wait) -> None:
        """A wait has begun on this screen."""

    # ------------------------------------------------------------------------
    def waited(self, wait: Wait) -> None:
        """A wait has ended on this screen, answered or stopped."""

    # ------------------------------------------------------------------------
    def show_status(self, words: str) -> None:
        """Say what is happening on the screen; a framed screen has a
        status line for it."""

    # ------------------------------------------------------------------------
    async def ask(
        self,
        method: str,
        params: dict | None = None,
        *,
        doing: str,
        write: bool = False,
    ) -> Any:
        """Send a request and wait for its answer, showing the wait.

        Returns the result; raises ``ApiError`` or ``ApiGone`` as the client
        does, and ``Stopped`` once the user has stopped it. A worker that is
        cancelled, as quitting does, asks the API to stop it too. A login
        the server refuses for a password just typed is asked again, by the
        app (section 3.10)."""
        return await self.mailctl.logging_in(
            lambda: self._ask_once(method, params, doing, write), self
        )

    # ------------------------------------------------------------------------
    async def _ask_once(
        self, method: str, params: dict | None, doing: str, write: bool
    ) -> Any:
        call = await self.mailctl.client.send(method, params)
        wait = Wait(call, doing, write)
        self.wait = wait
        self.waiting(wait)
        self.refresh_bindings()

        try:
            await asyncio.wait(
                {call.future, wait.stopped},
                return_when=asyncio.FIRST_COMPLETED,
            )

        except asyncio.CancelledError:
            self.mailctl.client.cancel(call)

            raise

        finally:
            if self.wait is wait:
                self.wait = None
                self.waited(wait)
                self.refresh_bindings()

        if wait.stopped.done():
            raise Stopped

        return call.future.result()

    # ------------------------------------------------------------------------
    def read_again(self) -> object:
        """Read again what this screen shows, after a login that came too
        late for its own request."""
        return None


# ############################################################################
# The frame
# ############################################################################


class FrameHeader(Horizontal):
    """mailctl and the account on the left; where the keys are, right."""

    DEFAULT_CSS = """
    FrameHeader {
        height: 1;
        background: $panel;
    }
    FrameHeader #title {
        width: 1fr;
        padding: 0 1;
        text-style: bold;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    FrameHeader #hints {
        width: auto;
        padding: 0 1;
    }
    """

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Static("mailctl", id="title", markup=False)
        yield Static("? Keys  Ctrl+P Commands", id="hints", markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.watch(self.app, "account", self.show_account)

    # ------------------------------------------------------------------------
    def show_account(self, account: str) -> None:
        words = f"mailctl  {account}" if account else "mailctl"
        self.query_one("#title", Static).update(Text(words))


# ----------------------------------------------------------------------------
def section_bar(current: str) -> Text:
    """Every section with its number key; the one shown is marked by more
    than colour, so it reads without it (R1, R20)."""
    bar = Text()

    for number, (name, words) in enumerate(SECTIONS, 1):
        label = f"{number} {words}"

        if name == current:
            bar.append(f"[{label}]", style="bold reverse")

        else:
            bar.append(f" {label} ")

        bar.append(" ")

    return bar


class Notice(Static):
    """One line, shown only while the app has a notice: a server's alert,
    or what the old name left behind."""

    DEFAULT_CSS = """
    Notice {
        height: 1;
        padding: 0 1;
        color: $warning;
        text-wrap: nowrap;
        text-overflow: ellipsis;
        display: none;
    }
    Notice.shown {
        display: block;
    }
    """

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.watch(self.app, "notice", self.show_notice)

    # ------------------------------------------------------------------------
    def show_notice(self, words: str) -> None:
        self.update(Text(words))
        self.set_class(bool(words), "shown")


class Framed(Gated):
    """A screen in a section: the frame around the body it composes."""

    SECTION: ClassVar[str]

    DEFAULT_CSS = """
    Framed #section-bar {
        height: 1;
        padding: 0 1;
    }
    Framed #status {
        height: 1;
        padding: 0 1;
        color: $text-muted;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.status_words = ""
        self.ticker: Timer | None = None
        self.tick = 0

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield FrameHeader()
        yield Static(section_bar(self.SECTION), id="section-bar", markup=False)
        yield Notice(markup=False)
        yield from self.compose_body()
        yield Static(Text(self.status_words), id="status", markup=False)
        yield Footer(show_command_palette=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        if self.mailctl.needs_settings:
            self.show_status(self.mailctl.needs_settings)

        elif self.mailctl.start_failure:
            self.show_status(self.mailctl.start_failure)

        elif self.mailctl.prefs.note:
            # Said once, on the first screen shown.
            self.show_status(self.mailctl.prefs.note)
            self.mailctl.prefs.note = ""

    # ------------------------------------------------------------------------
    def waiting(self, wait: Wait) -> None:
        """Show the wait on the status line once it has lasted a moment,
        moving, its seconds counting (R15)."""
        self.tick = 0
        self.ticker = self.set_interval(0.1, self.show_wait)

    # ------------------------------------------------------------------------
    def waited(self, wait: Wait) -> None:
        if self.ticker is not None:
            self.ticker.stop()
            self.ticker = None

    # ------------------------------------------------------------------------
    def show_wait(self) -> None:
        wait = self.wait

        if wait is None or wait.elapsed() < SHOW_AFTER:
            return

        self.tick += 1
        self.show_status(wait_line(wait, self.tick))

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield from ()

    # ------------------------------------------------------------------------
    def show_status(self, words: str) -> None:
        """Say what is happening, or what just happened, on the status
        line: one line, cut short rather than wrapped."""
        self.status_words = words

        for widget in self.query("#status").results(Static):
            widget.update(Text(words))

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """A dimmed key pressed says why it cannot be used now (R5)."""
        active = self.active_bindings.get(event.key)

        if active is None or active.enabled:
            return

        reason = self.why(action_name(active.binding.action))
        self.show_status(
            f"{key_words(event.key)} {active.binding.description}: "
            f"{reason or 'not now.'}"
        )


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

    for item in (*COMMANDS, *ENTER):
        if item.screen != screen or item.key is None:
            continue

        if not offered(item, app.capabilities):
            continue

        state = usable(under, item) if item in COMMANDS else True

        if state is False:
            continue

        words = item.description + ("" if state else " (not now)")
        here.setdefault(words, []).append(key_words(item.key))

    go_to: list[tuple[str, str]] = []
    whole: dict[str, list[str]] = {}

    for item in COMMANDS:
        if item.screen != ANYWHERE or item.key is None:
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
            with VerticalScroll():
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
            if item.action == "command_palette":
                continue

            # A command with no key is a form's option, but on ANYWHERE,
            # where only this list offers it.
            if item.key is None and item.screen != ANYWHERE:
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
            found.append((item, target))

        return found

    # ------------------------------------------------------------------------
    def runner(self, item: Command, target: DOMNode):
        async def run() -> None:
            await self.app.run_action(item.action, target)

        return run

    # ------------------------------------------------------------------------
    @staticmethod
    def help(item: Command) -> str:
        words = f"Key: {key_words(item.key)}" if item.key else "No key"

        if item.path:
            words += f". On the command line: mailctl {item.path}"

        return words

    # ------------------------------------------------------------------------
    async def discover(self) -> Hits:
        for item, target in self.entries():
            yield DiscoveryHit(
                item.description,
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
                    matcher.highlight(item.description),
                    self.runner(item, target),
                    text=item.description,
                    help=self.help(item),
                )
