"""The TUI: mailctl's mail, its filters, and a filter added like a
message, read and changed through its API.

Presentation only (ADR 0008, ADR 0009). It starts ``mailctl-api`` with
whatever arguments it was given beyond its own, calls ``initialize``, and
reads ``filter.list``; the frame is in :mod:`.frame`, the sections' first
screens in :mod:`.sections`, and Mail's screens in :mod:`.screens`. Every
fact on the screen is one of the API's documents rendered, never worked
out here.
"""

import argparse
import asyncio
import os
import shlex
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, cast

from rich.console import RenderableType
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.command import CommandPalette, Provider
from textual.containers import Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen, Screen
from textual.timer import Timer
from textual.widgets import Footer, Input, Label, Static

from . import about, configtest, prefs, retry, tips
from .account import AccountScreen
from .badinput import drop_bad_input
from .checks import CheckScreen, ConnectionCheck, ServersTest
from .client import NO_METHOD, ApiClient, ApiError, ApiGone, Call, Declined
from .draftask import Question
from .drafts import Key, Memory
from .frame import (
    ClosesOnce,
    CommandScreen,
    Framed,
    Gated,
    GatedCommands,
    KeyMapScreen,
    MenuScreen,
    action_name,
    menus_shown,
)
from .offer import ANYWHERE, COMMANDS, STOPPED, bindings, offered
from .pause import LOOK, NEEDS_YOU, Pause, Rest, key_of
from .popup import ErrorScreen, error_words, short_words
from .refresh import Refresher
from .render import (
    alert_line,
    error_code,
    error_message,
    failure,
    needs_settings,
    old_name_line,
)
from .reply import REPLY, Kind, Past
from .replyform import WriteScreen
from .replysend import QuitScreen, ReviewScreen, Sending
from .screens import AddScreen, MailScreen, PlanScreen
from .scroll import ScrollPane
from .sections import FiltersScreen
from .settings import SaveSettingsScreen, home_words
from .text import block, one_line
from .themes import CSS as THEME_CSS
from .themes import NAMES, THEMES, theme_name
from .wait import Stopped, Wait

__all__ = ["MailctlApp", "PasswordScreen", "StoppedScreen", "main"]

# TODO: #601 - api_command (advanced): what starts the API
DEFAULT_API = "mailctl-api"

# How long a toast stays: while one alert's toast shows, the next alert
# goes to the status line alone, so a burst raises one toast (R18).
# TODO: #601 - toast_seconds (advanced): how long a toast stays
TOAST_SECONDS = 5.0

# The row's time counts as up when no more than this many seconds of it
# are left.
SLACK = 0.01

# The global commands the "mailctl stopped" screen leaves on: only the way
# out, since nothing else has an API to talk to (section 3.10).
WHILE_STOPPED = {"quit", "quit_now"}

# The global commands that need mailctl started, with its settings (#527).
CHECKS: dict[str, type[CheckScreen]] = {
    each.ACTION: each for each in (ConnectionCheck, ServersTest)
}


# ############################################################################
# The password prompt
# ############################################################################


STOPPED_KEYS = "Ctrl+R starts it again. q quits."
SAVE_NEEDS_IT = "The draft is not saved yet. Saving it needs the password."
BEING_SAVED = (
    "The draft is still being saved. If you quit now, what you wrote is "
    "printed in the terminal."
)
CANNOT_SAVE = (
    "mailctl stopped, so this can't be saved now. Quitting prints what you "
    "wrote in the terminal."
)


class PasswordScreen(ModalScreen[str | None], ClosesOnce):
    """Asks for the password the API needs, masked.

    It hands the value to whoever pushed it and keeps nothing: the field
    is cleared as it is dismissed, so the screen holds no copy after it.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "decline", "Cancel")
    ]

    # As wide as the terminal allows, down to 40 columns (R19).
    DEFAULT_CSS = """
    PasswordScreen {
        align: center middle;
    }
    PasswordScreen > Vertical {
        /* TODO: #601 - password_width (advanced): password box */
        width: 60;
        max-width: 100%;
        height: auto;
        padding: 1 1;
        border: tall $accent;
        background: $panel;
    }
    PasswordScreen Label {
        width: 100%;
        margin-bottom: 1;
    }
    PasswordScreen #refused, PasswordScreen #altered {
        color: $error;
    }
    PasswordScreen #altered {
        display: none;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        prompt: str,
        refused: str = "",
        sent: bool | None = None,
        writing: bool = False,
        kind: Kind = REPLY,
        first: str = "",
    ):
        """``sent``, where mail of the ``kind`` is being sent, is whether it
        has gone: the password is no longer needed for that; ``writing``,
        whether any is open (#540 - reply); ``first``, what it says first
        where a draft is being saved (#544)."""
        super().__init__()
        self.prompt = prompt
        self.refused = refused
        self.sent = sent
        self.writing = writing
        self.kind = kind
        self.first = first
        # The app's count of drops when the field was last empty.
        self.drops = 0

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        with Vertical():
            if self.sent is not None:
                yield Label(
                    Text(
                        self.kind.prompt_sent
                        if self.sent
                        else self.kind.prompt_unsent
                    ),
                    id="stands",
                )

            elif self.first:
                yield Label(Text(self.first), id="stands")

            if self.refused:
                yield Label(
                    Text(
                        "The server refused that password.\n"
                        + one_line(self.refused)
                    ),
                    id="refused",
                )

            yield Label(
                Text(
                    "Some of the password was not valid text. Type it again."
                ),
                id="altered",
            )
            yield Label(Text(one_line(self.prompt) or "Password:"))
            yield Input(password=True, id="password")
            yield Label(Text(self.keys_words()), id="password-keys")

    # ------------------------------------------------------------------------
    def keys_words(self) -> str:
        if self.sent is None and not self.writing:
            return "Enter to send it, Escape to cancel."

        # Not "send", which would read as sending the mail.
        if self.sent is None:
            return "Enter uses the password, Escape cancels."

        return "Enter uses the password.\n" + (
            "Escape skips that." if self.sent else "Escape sends nothing."
        )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.drops = cast("MailctlApp", self.app).drops

    # ------------------------------------------------------------------------
    def altered(self, drops: int) -> None:
        """Input was dropped, the ``drops``th time this run: the field may
        hold a password with a part missing, so start it again."""
        self.drops = drops
        self.query_one(Input).value = ""
        self.query_one("#altered").display = True

        for stands in self.query("#stands"):
            stands.display = False

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        value = event.value
        drops = cast("MailctlApp", self.app).drops

        if drops != self.drops:
            self.altered(drops)

            return

        if not value and self.query_one("#altered").display:
            # Enter meant for what was just cleared.
            return

        event.input.value = ""
        self.dismiss(value)

    # ------------------------------------------------------------------------
    def action_decline(self) -> None:
        self.query_one(Input).value = ""
        self.dismiss(None)


# ############################################################################
# mailctl stopped
# ############################################################################


class StoppedScreen(Gated):
    """The API has ended: what ended it, and the last it said on stderr;
    Ctrl+R starts it again and q quits, and nothing else is offered
    (section 3.10)."""

    SCREEN = STOPPED
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(STOPPED)]

    DEFAULT_CSS = """
    StoppedScreen VerticalScroll {
        padding: 1 2;
    }
    StoppedScreen #stopped-title {
        text-style: bold;
        margin-bottom: 1;
    }
    StoppedScreen #stderr {
        color: $text-muted;
        margin-top: 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, cause: str, stderr: list[str], stands: str = ""):
        """``stands``, where a reply or a new message is open, is what
        became of it."""
        super().__init__()
        self.cause = cause
        self.stderr = stderr
        self.stands = stands
        self.note_words = ""

    # ------------------------------------------------------------------------
    def show_status(self, words: str, attention: bool = False) -> None:
        """``words`` in place of the line on its keys, or that line."""
        self.note_words = words

        for keys in self.query("#stopped-keys").results(Static):
            keys.update(words or STOPPED_KEYS)

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        with ScrollPane():
            yield Static("mailctl stopped", id="stopped-title", markup=False)
            yield Static(Text(one_line(self.cause)), id="cause", markup=False)

            if self.stands:
                yield Static(Text(self.stands), id="stands", markup=False)

            if self.stderr:
                yield Static(
                    Text(
                        "The last it said:\n"
                        + "\n".join(block(line) for line in self.stderr)
                    ),
                    id="stderr",
                    markup=False,
                )

            yield Static(STOPPED_KEYS, id="stopped-keys")

        yield Footer(show_command_palette=False)

    # ------------------------------------------------------------------------
    async def action_restart(self) -> None:
        await self.mailctl.restart()


# ----------------------------------------------------------------------------
def account_words(reply: dict) -> tuple[str, str]:
    """The mailbox ``initialize`` opened, as the user knows it, and its
    server's host; the provider's name where an older API sends no
    account. Never the password, which the API does not send."""
    account = reply.get("account")

    if not isinstance(account, dict):
        return one_line(str(reply.get("provider", ""))), ""

    user = one_line(str(account.get("user") or ""))
    host = one_line(str(account.get("host") or ""))

    if user and host and "@" not in user:
        return f"{user}@{host}", host

    return user or host, host


# ############################################################################
# The app
# ############################################################################


@dataclass(frozen=True)
class Owed:
    """An error popup that waits until what is open over ``screen``
    closes. ``screen`` is the one whose request failed; the first read of
    the filters has none. If the request was a ``read``, the popup is
    dropped when the user leaves the section, and ``redo``, where there is
    one, starts the read again when they come back. ``change``, where the
    request was to change mail or a folder, is what quitting prints of it;
    a mark's is not printed."""

    popup: ErrorScreen
    screen: Gated | None
    read: bool = False
    redo: Callable[[], object] | None = None
    change: str = ""


class MailctlApp(App[None]):
    """Three sections, each its own stack of screens (Textual's modes):
    Mail, Filters, Account. The app holds what more than one
    screen shows: the capabilities, the filter list, the alerts, and the
    notice line."""

    TITLE = "mailctl"
    CSS = THEME_CSS
    # The command list's one provider: the gated commands, never Textual's
    # own system commands (D4, amending ADR 0009).
    COMMANDS: ClassVar[set[type[Provider] | Callable[[], type[Provider]]]] = {
        GatedCommands
    }
    MODES: ClassVar[dict[str, str | Callable[[], Screen]]] = {
        "mail": MailScreen,
        "filters": FiltersScreen,
        "account": AccountScreen,
    }

    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ANYWHERE)]

    # The header's account, and the notice line's words, on every screen.
    account: reactive[str] = reactive("")

    # The mail server's host name, as the API names it.
    host = ""
    notice: reactive[str] = reactive("")
    # The status line's message of the app's or the server's, as an alert,
    # on every screen until its time is up or a wait takes the line.
    message: reactive[str] = reactive("")
    # The menu open, and the screen it is open over.
    menu_open: reactive[str | None] = reactive(None)
    menu_owner: Screen | None = None

    # ------------------------------------------------------------------------
    def __init__(self, command: list[str], env: dict[str, str] | None = None):
        # Under NO_COLOR, Textual strips every colour only where it was
        # told the colours are the terminal's own; else it draws grey.
        super().__init__(
            ansi_color=True if os.environ.get("NO_COLOR") is not None else None
        )

        for theme in THEMES.values():
            self.register_theme(theme)

        self.prefs_path = prefs.path()
        self.state_path = prefs.state_path()
        self.prefs = prefs.load(self.prefs_path, self.state_path)
        self.theme = theme_name(self.prefs.theme, self.no_color)
        self.command = command
        self.env = env
        self.capabilities: dict = {}
        self.filters: dict | None = None
        self.filter_names: list[str] = []
        # A folder has been renamed since the filters were read, so Filters
        # reads them again when it is next shown (#526).
        self.filters_stale = False
        self.filters_screen: FiltersScreen | None = None
        self.account_screen: AccountScreen | None = None
        self.filters_words = ""
        # The first read of the filters failed, and none have been read.
        self.filters_failed = False
        # folder.list's document, once Mail or the form has read it.
        self.folders: dict | None = None
        # The alerts as mailctl sent them, each screen wording its own.
        self.alerts: list[dict] = []
        self.alert_toast_until = 0.0
        self.old_name = ""
        # The addresses mailctl can send from, as ``initialize`` lists them;
        # None where an older one does not.
        self.send_from: dict | None = None
        self.start_failure = ""
        # What mailctl said as it refused to start, whole, for Account.
        self.start_refusal = ""
        # Whether ``initialize`` has been answered.
        self.started = False
        # The first-run line, once a request has been refused for want of
        # settings: every section shows it in place of its work.
        self.needs_settings = ""
        # The password prompts answered, the API's words for the last login
        # refused, and the screens a refused or declined login left
        # unread, to read again once a login succeeds.
        self.prompts_answered = 0
        self.login_refused = ""
        self.unread: list[Gated] = []
        # The reads being waited for, and whether one may be tried again;
        # the first read of the filters, which no screen waits for; and the
        # error popups that wait for another to close (#599).
        self.retries = retry.Retries(lambda call: self.client.cancel(call))
        self.first_read: Wait | None = None
        self.owed: list[Owed] = []
        self.stopped: StoppedScreen | None = None
        # Where an ``event`` notification goes: the screen carrying a plan
        # out, while it does.
        self.event_sink: Callable[[dict], None] | None = None
        # The mail being sent, or whose outcome is still up; what became
        # of the replies to each message, by (folder, UIDVALIDITY, UID); and
        # what quitting prints of the mail open (#540 - reply).
        self.sending: Sending | None = None
        self.replies: dict[tuple, Past] = {}
        # What is remembered of each draft, by the same; whether mailctl is
        # known to be too old for drafts, None before it was asked; and what
        # waits while somebody types over a save (#544 - drafts).
        self.drafts: dict[Key, Memory] = {}
        self.old_drafts: bool | None = None
        # Whether a popup has said so.
        self.told_old = False
        self.pause = Pause()
        self.last_words = ""
        # What is remembered from run to run: the folder column's width as
        # chosen, the folders open, and where each list of tips has got to
        # (#584, #597).
        self.folder_width = self.prefs.folder_width
        # The filter list's height as chosen; 0 is under the last filter.
        self.filter_list = self.prefs.filter_list
        self.open_folders: set[str] = set(self.prefs.open_folders)
        self.turns = tips.Turns(
            {tips.GENERAL: [self.prefs.next_tip], **self.prefs.tip_lists}
        )
        # The tip row: a notification, then blank, then the tips in turn,
        # each for tips.TIP_SECONDS; and the reminders that go before the
        # next tip.
        self.notice_is_tip = False
        # The tip on the row, None for a reminder or nothing; and the last
        # one shown, which is not shown again next.
        self.tip: tips.Tip | None = None
        self.last_tip: tips.Tip | None = None
        self.row_state = "tip"
        self.row_timer: Timer | None = None
        self.message_timer: Timer | None = None
        self.reminders: list[str] = []
        # ``row_age`` is how long the row had shown its words when its time
        # last started or stopped. ``row_since`` is when its time last
        # started, or None while it is stopped.
        self.row_age = 0.0
        self.row_since: float | None = None
        # The screen and pane the focus is in, and since when; and those
        # whose tips have been shown this run (#597).
        self.place: tuple[str, str] | None = None
        self.place_since = 0.0
        self.arrived: set[tuple[str, str]] = set()
        # Whether the user has pressed a key or clicked yet.
        self.acted = False
        # Set as the app quits, so that no timer starts again (#696).
        self.quitting = False
        # Whether a fatal error has ended the app. Textual sets a return
        # code for an error raised in a handler, but not for a ``panic``.
        self.died = False
        # For input dropped as not UTF-8 (#666). ``drops`` counts the drops;
        # the driver's input thread raises it before it sends the keys that
        # follow. ``altered_pastes`` holds the numbers of the pastes that
        # lost something, the first paste being 1. ``pastes`` counts the
        # pastes seen.
        self.drops = 0
        self.altered_pastes: set[int] = set()
        self.pastes = 0
        self.said_dropped = False
        self.event_loop: asyncio.AbstractEventLoop | None = None
        # The folder tree read again by itself (#600).
        self.refresher = Refresher(self, self.prefs.refresh_folders_every)
        self.client = self.new_client()

    # ------------------------------------------------------------------------
    def panic(self, *_renderables: RenderableType) -> None:
        """End the app on a fatal error, saying so in one sentence. What
        Textual would show is left out, since a traceback may hold what was
        typed (#666); the error's type is all that is said of it."""
        if self.died:
            return

        self.died = True
        super().panic(Text(stopped_on(sys.exception())))

    # ------------------------------------------------------------------------
    def _fatal_error(self) -> None:
        # Overrides a private Textual method, which prints a traceback with
        # every local variable, a password among them. In Textual 8.2.8
        # ``_handle_exception`` calls it; test_bad_input.py fails if that
        # stops being so.
        self.panic()

    # ------------------------------------------------------------------------
    def finish_output(self) -> None:
        """Wait until everything sent to the terminal has been written.
        Textual writes on a separate thread, and waits for that thread as
        its last step in closing. An error while closing skips the wait,
        which could leave the terminal on the TUI's own screen (#696)."""
        if self._driver is not None:
            self._driver.close()

    # ------------------------------------------------------------------------
    def new_client(self) -> ApiClient:
        # Its requests are numbered from the start again.
        self.refresher.call = None

        return ApiClient(
            self.command,
            on_notification=self.on_api_notification,
            on_request=self.on_api_request,
            on_gone=self.on_api_gone,
            on_answer=self.api_answered,
            on_send=self.refresher.sending,
            env=self.env,
        )

    # ------------------------------------------------------------------------
    def api_answered(self, call: Call, answer: object) -> None:
        self.retries.answered(call, answer)
        self.refresher.answered(call, answer)

    # ------------------------------------------------------------------------
    async def on_mount(self) -> None:
        self.event_loop = asyncio.get_running_loop()
        # Mail opens first (D18). Switched to here, not named Textual's
        # DEFAULT_MODE: a first mode's screen mounts before it is on the
        # stack, and an Input mounting then asks for a screen there is
        # none of, in a real terminal though not under Pilot.
        # TODO: #601 - start_section (simple): what opens first
        await self.switch_mode("mail")
        self.show_tip()
        self.start()

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Hide a global command the provider's capabilities do not allow;
        the way out, the sections, and help are on every screen, whatever
        is waiting (D14). Once the API has stopped, only the way out is.
        """
        if self.stopped is not None and action not in WHILE_STOPPED:
            return False

        for command in COMMANDS:
            if command.screen == ANYWHERE and action_name(command.action) == (
                action
            ):
                if not offered(command, self.capabilities):
                    return False

                return None if self.why(action) else True

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        """Why the global command ``action`` cannot be used now, if it
        cannot: the checks need a mailctl that has started (#527)."""
        if action not in CHECKS:
            return None

        if self.needs_settings:
            return "mailctl needs settings first."

        if self.start_failure:
            return "not started; Account says why."

        return None if self.started else "mailctl is still starting."

    # ------------------------------------------------------------------------
    @work(group="start")
    async def start(self) -> None:
        try:
            try:
                await self.client.start()
                reply = await self.client.request(
                    "initialize", doing="Starting mailctl"
                )

            finally:
                # The app is closing and its screens may be gone (#696), so
                # whatever the answer, end this worker as cancelled, as
                # quitting does.
                if not self.is_running:
                    raise asyncio.CancelledError

        except ApiGone as exc:
            # One that could not start at all: the API's ending, once it
            # has started, is ``on_api_gone``'s to show.
            if not self.client.running and self.stopped is None:
                self.show_stopped(str(exc))

            return

        except ApiError as exc:
            if error_code(exc) == "missing_settings":
                await self.first_run(exc)

                return

            # Kept for a section not yet shown; a popup says it whole.
            self.start_failure = short_words(exc, "Couldn't start mailctl")
            self.start_refusal = error_message(exc)
            self.show_account()

            if (
                isinstance(self.screen, Framed)
                and not self.screen.SAYS_TROUBLE
            ):
                self.screen.show_status(self.start_failure, attention=True)

            self.show_error("Start mailctl", exc)

            return

        self.started = True
        self.capabilities = reply.get("capabilities", {})
        self.account, self.host = account_words(reply)
        account = reply.get("account")
        self.send_from = (
            account.get("sending") if isinstance(account, dict) else None
        )
        self.old_name = old_name_line(reply.get("old_name"))

        if self.old_name:
            self.show_message(self.old_name)

        self.refresh_bindings()
        self.show_account()

        mail = self.mail_screen()

        if mail is not None:
            mail.read_folders()

        await self.load_filters()

    # ------------------------------------------------------------------------
    def mail_screen(self) -> MailScreen | None:
        """Mail's first screen, where it has been made."""
        for screen in self._screen_stacks.get("mail", []):
            if isinstance(screen, MailScreen):
                return screen

        return None

    # ------------------------------------------------------------------------
    def show_account(self) -> None:
        """Who mailctl is connected as, or why it is not, on Account."""
        if self.account_screen is not None:
            self.account_screen.show_connection()

    # ------------------------------------------------------------------------
    def filters_status(self, words: str, waiting: bool = False) -> None:
        """The Filters status line, kept for a screen not yet shown; a
        wait, or a failure the user must see."""
        self.filters_words = words

        if self.filters_screen is not None:
            self.filters_screen.show_filters_words(words, waiting)

    # ------------------------------------------------------------------------
    async def load_filters(self) -> None:
        """Read the filters at the start, before Filters is shown: no
        screen waits on this request, so the Filters status line keeps
        what came of it, and Ctrl+R there takes its place."""
        self.end_first_read()
        wait = self.first_read = Wait("filter.list", "Reading the filters")
        self.filters_status(f"{wait.doing} ...", waiting=True)

        def trying() -> None:
            self.filters_status(
                f"{retry.retrying_words(wait.retry)}; Ctrl+R starts again.",
                waiting=True,
            )

        try:
            document = await self.carry(wait, None, trying)

        except Stopped:
            return

        except ApiError as exc:
            if error_code(exc) == "missing_settings":
                await self.first_run(exc)

                return

            self.filters_unread(exc)

            return

        except ApiGone as exc:
            self.filters_unread(exc)

            return

        finally:
            # Its line goes with it, unless Ctrl+R's own read has the row.
            if self.first_read is wait:
                self.first_read = None

                if self.filters_screen is not None:
                    self.filters_screen.waited(wait)

        self.show_filters(document)

    # ------------------------------------------------------------------------
    def end_first_read(self) -> None:
        """Stop the first read of the filters: another takes its place."""
        if self.first_read is not None:
            self.retries.end(self.first_read, Stopped())
            self.first_read = None

    # ------------------------------------------------------------------------
    @property
    def asked_password(self) -> bool:
        """Whether the TUI was asked for the password in this run; if not,
        mailctl read it as it started, and asking again sends the same."""
        return self.prompts_answered > 0

    # ------------------------------------------------------------------------
    def login_refused_for(self, server: str) -> bool:
        """Whether what the screens show of ``server`` was not read because
        the password was refused, and no key asks for another (#529)."""
        return (
            not self.asked_password
            and not self.retries.may_send(server)
            and self.retries.why in (retry.REFUSED, retry.UNSENDABLE)
        )

    # ------------------------------------------------------------------------
    def asks(self, screen: Gated | None) -> str | None:
        """``ApiError.asks``, for a request of ``screen``'s."""
        if not self.asked_password:
            return None

        reloads = screen is None or any(
            item.screen == screen.SCREEN and item.action == "reload"
            for item in COMMANDS
        )

        return "Ctrl+R" if reloads else ""

    # ------------------------------------------------------------------------
    async def carry(
        self, wait: Wait, params: dict | None, trying: Callable[[], None]
    ) -> Any:
        """Send what ``wait`` is for and return its result, through the
        password's turns and its retries, ``trying`` called as each retry
        is announced; raise what ended it otherwise."""
        screen = wait.screen if isinstance(wait.screen, Gated) else None

        try:
            return await self.retries.run(
                wait,
                lambda: self.logging_in(
                    lambda: self.send_once(wait, params, screen),
                    screen,
                    again=not wait.method.endswith(".execute"),
                ),
                trying,
            )

        except ApiError as exc:
            exc.asks = self.asks(screen)

            # Read again once a login succeeds, as one refused itself is.
            if exc.halted and screen is not None and screen not in self.unread:
                self.unread.append(screen)

            raise

    # ------------------------------------------------------------------------
    async def send_once(
        self, wait: Wait, params: dict | None, screen: Gated | None
    ) -> Any:
        """One try of ``wait``'s request: its result, or what ended the
        wait before there was one."""
        first = wait.call is None
        wait.refusals = self.retries.refusals
        call = await self.client.send(wait.method, params, wait.doing)
        wait.call = call
        wait.pausing = False

        if screen is not None and first:
            screen.take(wait)

        if wait.over.done():
            # Ended while it was being sent.
            self.client.cancel(call)

        try:
            await asyncio.wait(
                {call.future, wait.over}, return_when=asyncio.FIRST_COMPLETED
            )

        except asyncio.CancelledError:
            self.client.cancel(call)

            raise

        # The app is ending and its widgets may be gone: the answer is no
        # one's, and the worker ends as quitting ends it.
        if not self.is_running:
            raise asyncio.CancelledError

        wait.check()

        return call.future.result()

    # ------------------------------------------------------------------------
    def filters_unread(self, exc: ApiError | ApiGone) -> None:
        """The first read of the filters failed: Filters says so, and a
        popup does where only the user can go on."""
        self.filters_failed = True

        if (
            isinstance(exc, ApiGone)
            or exc.code == NO_METHOD
            or error_code(exc) == "password_declined"
        ):
            self.filters_status(failure(exc))

        else:
            self.filters_status(
                short_words(exc, "Couldn't read the filters", "Ctrl+R")
            )

            if not (isinstance(exc, ApiError) and exc.halted):
                self.show_error(
                    "Read the filters",
                    exc,
                    "Ctrl+R",
                    short="Couldn't read the filters",
                    once=True,
                )

        if self.filters_screen is not None:
            self.filters_screen.unread()

    # ------------------------------------------------------------------------
    def failed(
        self,
        screen: Gated,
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
        """A request of ``screen``'s that failed, after any retries: in a
        popup, and short on its status line. The API ended, and its own
        screen says so; a password the user declined, and the status line
        alone says so, as the user has only just answered; and a method
        an older mailctl does not have, which trying again cannot change,
        is said on the status line alone, as a filter it cannot fill in
        from a message is (#584). So is a read not tried again because a
        login was not accepted, which has a popup or a prompt of its own;
        and one whose section the user has left starts again when they come
        back (#599)."""
        say = screen.show_status if not in_place else (lambda *_args: None)

        if isinstance(exc, ApiGone) or exc.code == NO_METHOD:
            say(failure(exc))

            return

        if error_code(exc) == "password_declined":
            say(failure(exc, again or "Ctrl+R"), True)

            return

        key = "" if then else again

        if not in_place:
            if retry.connection_failed(exc):
                key = retry_key or key

            screen.show_status(short_words(exc, short, key), attention=True)

        if exc.halted:
            return

        if (
            exc.read
            and retry.connection_failed(exc)
            and screen not in self.screen_stack
        ):
            if exc.redo is not None:
                screen.left += (exc.redo,)

            return

        self.show_error(
            heading,
            exc,
            again,
            then,
            also,
            short,
            once=once,
            screen=screen,
            first=first,
            change=change,
        )

    # ------------------------------------------------------------------------
    def show_error(
        self,
        heading: str,
        exc: ApiError | ApiGone,
        again: str = "",
        then: str = "",
        also: str = "",
        short: str = "",
        once: bool = False,
        screen: Gated | None = None,
        first: str = "",
        change: bool = False,
    ) -> None:
        """The error popup, over the screen up now, ``then`` in place of
        the key that tries ``again``, ``also`` after either, and ``first``
        what to do before pressing the key; one saying
        the same is not opened twice, as two reads failing on one connection
        would. While a check is up it is a line there instead, after
        ``short``. ``once``, there is none where one has said that the
        connection failed and nothing has been read since. ``screen`` is
        the one whose request failed, which may be a popup itself, as Find
        is (#639). Something else open, a menu say, is left alone, and the
        popup opens once it closes: it may come long after the key that
        asked (#599). One of a ``change`` takes the place of any other that
        waits and says the same."""
        if retry.same_password(exc):
            then = ""

        why, next_step = error_words(exc, "" if then else again, first)
        then = " ".join(words for words in (next_step, then, also) if words)
        up = [
            each for each in self.screen_stack if isinstance(each, ErrorScreen)
        ]

        if change:
            self.owed = [
                owed
                for owed in self.owed
                if owed.change or owed.popup.lines[0][1] != why
            ]

        if any(
            popup.lines[0][1] == why
            for popup in (*up, *(owed.popup for owed in self.owed))
        ):
            return

        said = error_message(exc) if isinstance(exc, ApiError) else why
        popup = ErrorScreen(
            heading, why, then, self.started and retry.may_be_silent(exc)
        )
        lost = retry.connection_failed(exc)

        if any(isinstance(each, CheckScreen) for each in self.screen_stack):
            self.retries.told = self.retries.told or lost
            self.open_error(
                popup,
                " ".join(words for words in (said, first, also) if words),
                short,
            )

            return

        if lost:
            told, self.retries.told = self.retries.told, True

            if once and told:
                return

            # The popup about the screen shown takes the place of the one
            # about the first read of the filters, which belongs to none.
            self.owed = [owed for owed in self.owed if owed.screen]

            if isinstance(self.screen, ErrorScreen) and self.screen.of_none:
                self.screen.dismiss(None)

        popup.of_none = screen is None and once

        if (
            isinstance(self.screen, Framed) or self.screen is screen
        ) and not self.waits_for_form(screen):
            self.open_error(popup)

        else:
            words = f"{short}: {why}" if change else ""
            self.owed.append(
                Owed(popup, screen, exc.read, exc.redo, words)
                if isinstance(exc, ApiError)
                else Owed(popup, screen, change=words)
            )

    # ------------------------------------------------------------------------
    def show_owed(self) -> None:
        """Open the next error popup that waited for another to close, but
        not one of a section the user has left; nor yet one of Mail's under
        a form."""
        ready = [
            owed for owed in self.owed if not self.waits_for_form(owed.screen)
        ]

        while ready and isinstance(self.screen, Framed):
            owed = ready.pop(0)
            self.owed.remove(owed)

            if (
                not owed.read
                or owed.screen is None
                or owed.screen in self.screen_stack
            ):
                self.open_error(owed.popup)

            elif owed.redo is not None:
                owed.screen.left += (owed.redo,)

    # ------------------------------------------------------------------------
    def waits_for_form(self, screen: Gated | None) -> bool:
        """Whether ``screen``'s error is Mail's own while a reply or a new
        message is open: it is about something else, and would take the keys
        being typed there (#542 - a new message)."""
        return (
            screen is not None
            and screen is self.mail_screen()
            and self.open_form() is not None
        )

    # ------------------------------------------------------------------------
    def open_error(
        self, popup: ErrorScreen, words: str = "", short: str = ""
    ) -> None:
        """Open ``popup`` over the screen up now; or, over a check still
        up, whose answer it would hide, add ``words`` there, after
        ``short``, what could not be done (#527)."""
        for screen in self.screen_stack:
            if isinstance(screen, CheckScreen):
                words = words or popup.lines[0][1]
                what = short or f'"{popup.heading}" failed'
                screen.add_failure(f"{what}: {words}")

                return

        def answered(answer: str | None) -> None:
            if answer == "check":
                self.push_screen(ConnectionCheck())

        self.push_screen(popup, answered)

    # ------------------------------------------------------------------------
    def action_check_connection(self) -> None:
        self.open_check("check_connection")

    # ------------------------------------------------------------------------
    def action_test_servers(self) -> None:
        self.open_check("test_servers")

    # ------------------------------------------------------------------------
    def open_check(self, action: str) -> None:
        """Open a check over the section's screen shown, whatever it is
        doing; never over a popup, so a second Enter on the way here opens
        no second one (#527)."""
        if isinstance(self.screen, Framed) and self.why(action) is None:
            self.push_screen(CHECKS[action]())

    # ------------------------------------------------------------------------
    async def action_mark_when(self) -> None:
        """Go to the choice of when opening a message marks it read."""
        if not isinstance(self.screen, Framed):
            return

        await self.action_section("account")

        if isinstance(self.screen, AccountScreen):
            self.screen.go_to_choice()

    # ------------------------------------------------------------------------
    async def on_event(self, event: events.Event) -> None:
        """A key: dropped where nothing takes one yet (:meth:`takes`).
        Else the status line's note of what was done before it goes,
        before the key does anything, a priority key's action too (#584).
        A click is the screen's own to see (``Framed.on_mouse_down``)."""
        if (
            isinstance(event, events.Key | events.Paste)
            and not event.is_forwarded
            and not self.takes(event)
        ):
            return

        if (
            isinstance(event, events.Key)
            and not event.is_forwarded
            and isinstance(self.screen, Framed)
        ):
            self.screen.user_acted()

        self.note_input(event)

        # A paste comes here first, then again if no widget takes it.
        pasted = isinstance(event, events.Paste) and not event.is_forwarded
        await super().on_event(event)

        if pasted:
            self.pastes += 1

            if self.pastes in self.altered_pastes:
                self.input_dropped(self.drops)

    # ------------------------------------------------------------------------
    def takes(self, event: events.Key | events.Paste) -> bool:
        """Whether a key or a paste goes anywhere: not to a screen that
        rests first (:mod:`.pause`), nor to a question just opened. While
        something waits for somebody typing to stop, Escape, the form's own
        keys, and the keys that send show it, and do nothing else (#544 -
        drafts)."""
        key = key_of(event)
        pause = self.pause
        screen = self.screen

        if key in ("ctrl+q", "ctrl+c"):
            pause.key = key

            return True

        reviews = isinstance(screen, ReviewScreen)
        shows = ("escape", "ctrl+s", "ctrl+d", *(("y", "Y") * reviews))

        if (
            pause.holding
            and key in shows
            and (reviews or screen is self.open_form())
        ):
            if pause.prompt and key == "escape":
                return True

            pause.show_now = True
            pause.note(event)

            return False

        rest = getattr(screen, "rest", None)

        if rest is not None and not rest.takes(event):
            pause.note(event)

            if isinstance(screen, ReviewScreen):
                screen.rests_on()

            return False

        # One with a rest of its own was asked above, and may let Escape by.
        if isinstance(screen, Question) and rest is None and screen.resting:
            return False

        pause.note(event)

        return True

    # ------------------------------------------------------------------------
    async def wait_for_pause(self, prompt: bool = False) -> bool:
        """Wait until nobody types where a form is open; False where the
        save that asked for the ``prompt`` was stopped meanwhile."""
        form = self.open_form()

        if form is None:
            return True

        told: list[Framed] = []

        def tell() -> None:
            line = self.screen if isinstance(self.screen, Framed) else form

            if line.note_words != NEEDS_YOU:
                line.show_status(NEEDS_YOU, attention=True)
                told.append(line)

        def over() -> bool:
            return prompt and (form.saving is None or form.saving.stopped)

        await self.pause.wait(tell, over, prompt)

        for line in told:
            if line.note_words == NEEDS_YOU:
                line.show_status("")

        return not over()

    # ------------------------------------------------------------------------
    def rest_on(self, screen: ClosesOnce, *lets: str) -> None:
        """``screen``, opened now, takes no key but ``lets`` until it has
        stood a second without one, and the lower line says so once it
        dropped one."""
        screen.rest = Rest(*lets)
        screen.rest.begin()
        self.listen_again(screen, screen.rest)

    # ------------------------------------------------------------------------
    @work(group="pause")
    async def listen_again(self, screen: ClosesOnce, rest: Rest) -> None:
        line: Framed | StoppedScreen | None = None
        before = ""

        while not rest.over:
            if rest.dropped:
                if line is None and (line := self.line_under(screen)):
                    before = line.note_words

                if line is not None and line.note_words != NEEDS_YOU:
                    line.show_status(NEEDS_YOU, attention=True)

            await asyncio.sleep(LOOK)

        if line is not None and line.note_words == NEEDS_YOU:
            line.show_status(before, attention=True)

    # ------------------------------------------------------------------------
    def line_under(self, screen: Screen) -> Framed | StoppedScreen | None:
        """The screen whose lower line is seen while ``screen`` is up."""
        stack = list(self.screen_stack)
        under = stack[: stack.index(screen) + 1] if screen in stack else stack

        for each in reversed(under):
            if isinstance(each, Framed | StoppedScreen):
                return each

        return None

    # ------------------------------------------------------------------------
    @property
    def saves_drafts(self) -> bool:
        """Whether a draft can be saved, as far as is known."""
        return not self.old_drafts and self.capabilities.get("send") is True

    # ------------------------------------------------------------------------
    def drafts_folder(self) -> str:
        """The folder for drafts, as the last listing of the folders has
        it; empty where that is not known."""
        listed = self.folders if isinstance(self.folders, dict) else {}

        for each in listed.get("folders") or []:
            if isinstance(each, dict) and each.get("role") == "drafts":
                return str(each.get("name") or "")

        return ""

    # ------------------------------------------------------------------------
    def past_of(self, answers: dict) -> Past:
        """What became of the replies to the message ``answers`` names."""
        key = tuple(
            answers.get(name) for name in ("folder", "uidvalidity", "uid")
        )

        return self.replies.setdefault(key, Past())

    # ------------------------------------------------------------------------
    def draft_struck(self, key: Key) -> None:
        """A draft left its folder: no other counts it as a copy now."""
        for memory in self.drafts.values():
            memory.strike(key)

    # ------------------------------------------------------------------------
    def draft_ended(self, key: Key) -> None:
        self.drafts.pop(key, None)
        self.draft_struck(key)

    # ------------------------------------------------------------------------
    def drafts_renumbered(self, folder: str, validity: int | None) -> None:
        for memory in self.drafts.values():
            memory.renumber(folder, validity)

    # ------------------------------------------------------------------------
    def save_settled(self) -> None:
        """A save is over: quitting asks something else now."""
        for each in self.screen_stack:
            if isinstance(each, QuitScreen) and each.about == each.SAVE:
                each.settle()

    # ------------------------------------------------------------------------
    def open_or_owe(self, popup: ErrorScreen, screen: Gated) -> None:
        """``popup`` about ``screen`` now, or once what is open closes."""
        if isinstance(self.screen, Framed):
            self.open_error(popup)

        else:
            self.owed.append(Owed(popup, screen))

    # ------------------------------------------------------------------------
    def note_input(self, event: events.Event) -> None:
        """The folders are refreshed only once the user is still, and the
        pointer moving alone is not the user at work (#600)."""
        if event.is_forwarded or not isinstance(
            event, events.InputEvent | events.Paste
        ):
            return

        if isinstance(event, events.MouseDown | events.MouseUp):
            self.refresher.acted(held=isinstance(event, events.MouseDown))

        elif not isinstance(event, events.MouseMove):
            self.refresher.acted()

    # ------------------------------------------------------------------------
    def show_filters(self, document: dict) -> None:
        """Keep ``filter.list``'s document, and show it on Filters."""
        if not isinstance(document, dict):
            document = {}

        self.filters = document
        self.filter_names = [
            str(item.get("name", "")) for item in document.get("filters", [])
        ]

        if self.filters_screen is not None:
            self.filters_screen.show_filters(document)

    # ------------------------------------------------------------------------
    def reload(self) -> None:
        """Read the filters again: on the Filters screen, where its wait
        shows, or here before it has been shown."""
        if self.filters_screen is not None and self.filters_screen.is_attached:
            self.filters_screen.read_again()

        else:
            self.run_worker(
                self.load_filters(), exclusive=True, group="reload"
            )

    # ------------------------------------------------------------------------
    async def first_run(self, exc: ApiError) -> None:
        """No settings to connect with: open on Account, saying which are
        missing and where to give them; every other section says the same
        rather than offer keys with nothing behind them (section 3.10)."""
        self.needs_settings = needs_settings(exc)
        self.filters_status(self.needs_settings)

        for mode in ("mail", "filters", "account"):
            for screen in self._screen_stacks.get(mode, []):
                if isinstance(screen, Framed) and not screen.SAYS_TROUBLE:
                    screen.show_status(self.needs_settings)

        self.refresh_bindings()
        self.show_account()
        await self.switch_mode("account")

    # ------------------------------------------------------------------------
    async def logging_in(
        self,
        send: Callable[[], Awaitable[Any]],
        screen: Gated | None,
        again: bool = True,
    ) -> Any:
        """Run a request, ``send``, through the password's turns.

        A login refused for a password just typed asks again, the refusal
        shown on the prompt, and runs the request again; one refused or
        declined otherwise is noted on ``screen``, which reads again once a
        later login succeeds (section 3.10). ``again`` is false for a
        request whose plan its first try used up: sent again, it would be
        refused for that, and the user shown the wrong reason (#540 -
        reply)."""
        while True:
            answered = self.prompts_answered

            try:
                result = await send()

            except ApiError as exc:
                code = error_code(exc)

                if code == "auth_failed" and self.prompts_answered > answered:
                    self.login_refused = str(
                        (exc.data.get("error") or {}).get("message")
                        or exc.message
                    )

                    if again:
                        continue

                if (
                    code in ("auth_failed", "password_declined")
                    and screen is not None
                    and screen not in self.unread
                ):
                    self.unread.append(screen)

                raise

            if self.prompts_answered > answered:
                self.logged_in(screen)

            return result

    # ------------------------------------------------------------------------
    def logged_in(self, screen: Gated | None) -> None:
        """A login has succeeded: every screen a refused one left unread
        reads again, and so do the filters where they were never read."""
        self.login_refused = ""
        unread, self.unread = self.unread, []

        for other in unread:
            if other is not screen and other.is_attached:
                other.read_again()

        if self.filters is None and screen is not self.filters_screen:
            self.reload()

    # ------------------------------------------------------------------------
    async def action_section(self, name: str) -> None:
        """Go to a section, as it was left; the screen left stops waiting
        for what it was reading."""
        if isinstance(self.screen, MenuScreen):
            self.screen.dismiss()

        if name == self.current_mode:
            return

        if isinstance(self.screen, Gated):
            self.screen.leave()

        await self.switch_mode(name)

    # ------------------------------------------------------------------------
    def action_theme(self, choice: str) -> None:
        """Put the theme ``choice`` in force and remember it for the next
        run; the status line says whether the settings file will put
        another back (#584)."""
        self.prefs.theme = choice
        self.theme = theme_name(choice, self.no_color)
        words = self.kept("theme", f"Theme: {NAMES[choice]}")

        if self.no_color:
            words += " NO_COLOR is set, so the terminal's colours stay."

        if isinstance(self.screen, Gated):
            self.screen.show_status(words)

    # ------------------------------------------------------------------------
    def keep_state(self) -> str:
        """Write what the TUI remembers to the state file; why it could
        not, or nothing."""
        self.prefs.folder_width = self.folder_width
        self.prefs.filter_list = self.filter_list
        self.prefs.open_folders = sorted(self.open_folders)
        self.prefs.tip_lists = dict(self.turns.places)
        self.prefs.next_tip = self.prefs.tip_lists.pop(tips.GENERAL)[0]

        try:
            prefs.save_state(self.state_path, self.prefs, self.prefs_path)

        except OSError as exc:
            return str(exc.strerror or exc)

        return ""

    # ------------------------------------------------------------------------
    def kept(self, key: str, words: str, quiet: bool = False) -> str:
        """Remember the setting ``key`` changed, and say so after
        ``words``: kept for next time; or for this run, where the settings
        file says otherwise and so wins at the next start; or for this run
        only, where it could not be kept. ``quiet`` says nothing more where
        it was kept."""
        failed = self.keep_state()
        now = getattr(self.prefs, key)
        filed = self.prefs.settings.get(key, now)

        if failed:
            return (
                f"{words}, for this run only; it could not be kept: {failed}."
            )

        if filed != now:
            return (
                f"{words}, for this run. Your settings file says "
                f"{prefs.shown(filed)}; View, Save settings to file keeps "
                f"{prefs.shown(now)}."
            )

        return f"{words}." if quiet else f"{words}. Kept for next time."

    # ------------------------------------------------------------------------
    def action_save_settings(self) -> None:
        """Offer to save the settings in force into the settings file,
        saying first what it would change (#584)."""
        under = self.screen

        if isinstance(under, MenuScreen):
            under.dismiss()

        self.keep_state()
        plan = prefs.plan_save(self.prefs_path, self.prefs)
        self.push_screen(SaveSettingsScreen(plan))

    # ------------------------------------------------------------------------
    def settings_saved(self, plan: prefs.SavePlan, keys: list[str]) -> None:
        """The settings file now says what ``keys`` are in force."""
        for key in keys:
            self.prefs.settings[key] = plan.values[key]

        if self.account_screen is not None:
            self.account_screen.show_kept()

        names = " and ".join(
            [", ".join(keys[:-1]), keys[-1]] if len(keys) > 1 else keys
        )
        self.record(f"Saved {names} to {home_words(plan.where)}.")

    # ------------------------------------------------------------------------
    def action_keys(self) -> None:
        under = self.screen

        if isinstance(under, MenuScreen):
            under.dismiss()
            under = under.under

        self.push_screen(KeyMapScreen(under))

    # ------------------------------------------------------------------------
    def action_command_palette(self) -> None:
        if not isinstance(self.screen, CommandPalette):
            self.push_screen(CommandScreen(id="--command-palette"))

    # ------------------------------------------------------------------------
    def action_about(self) -> None:
        # The client is looked up as it asks: a restart replaces it.
        self.push_screen(
            about.AboutScreen(lambda: self.client.request("version"))
        )

    # ------------------------------------------------------------------------
    def action_menu(self, name: str | None = None) -> None:
        """Open a menu: ``name``, or the first on the bar. Over an open
        menu, its own key or F10 closes it and another's opens that one.
        A menu the screen has nothing in says so (#584)."""
        screen = self.screen

        if isinstance(screen, MenuScreen):
            if name is None or name == screen.name_open:
                screen.dismiss()

            elif name in menus_shown(self, screen.under):
                screen.opened(name)

            return

        if not isinstance(screen, Framed):
            return

        names = menus_shown(self, screen)

        if not names:
            return

        if name is None:
            # F10 opens the menu of the pane with the focus (#584).
            name = screen.focused_menu(names)

        if name not in names:
            screen.show_status(f"The {name} menu has nothing for this screen.")

            return

        self.push_screen(MenuScreen(screen, name))

    # ------------------------------------------------------------------------
    def on_resize(self) -> None:
        """A menu open is closed, rather than left where its title was; a
        tip the row has become too narrow for gives way to one that fits,
        where a notification is cut instead (#584)."""
        if isinstance(self.screen, MenuScreen):
            self.screen.dismiss()

        # Later, once the app's own size is the new one.
        self.call_later(self.refit_tip)

    # ------------------------------------------------------------------------
    def refit_tip(self) -> None:
        if self.notice_is_tip and not tips.fits(self.notice, self.size.width):
            self.show_tip(reminders=False)

    # ------------------------------------------------------------------------
    async def saved(self) -> None:
        """Done with a filter saved from Mail: close the form and its plan,
        back where the path began, Mail on the same message (#584 D6). The
        filters were read again when it was saved."""
        while isinstance(self.screen, AddScreen | PlanScreen):
            await self.pop_screen()

    # ------------------------------------------------------------------------
    async def applied(self, screen: Screen) -> None:
        """Applying a filter is closed: back where the path began, the
        form and its plan closed too where it began there, and the folder
        open in Mail read again, so what moved is seen to have gone; not
        where a login was not accepted (#599)."""
        if self.screen is screen:
            await self.pop_screen()

        if isinstance(self.screen, PlanScreen):
            await self.saved()

        if (mail := self.mail_screen()) is None:
            return

        if self.retries.may_send(retry.MAIL):
            mail.read_folders(again=True)

        else:
            mail.not_read_again()

    # ------------------------------------------------------------------------
    def record(self, words: str) -> None:
        """Say what just happened on the tip row, with the time."""
        self.notification(f"{datetime.now().strftime('%H:%M')} {words}")

    # ------------------------------------------------------------------------
    def notification(self, words: str) -> None:
        """Show ``words`` on the tip row at once, in place of what was
        there, for ``tips.TIP_SECONDS``; one too long is cut, never
        skipped (#584)."""
        self.put_row(words, "notification")

    # ------------------------------------------------------------------------
    def dropped(self, paste: int) -> None:
        """Called on the driver's input thread as it drops input that was
        not UTF-8, in the ``paste``th paste, or in none for 0."""
        self.drops += 1

        if paste:
            # Said once the paste has reached the field, in ``on_event``.
            self.altered_pastes.add(paste)

        elif self.event_loop is not None:
            # Sent the way the driver sends a key, so that it keeps its
            # place among the keys.
            asyncio.run_coroutine_threadsafe(
                self.tell_dropped(self.drops), self.event_loop
            )

    # ------------------------------------------------------------------------
    async def tell_dropped(self, drops: int) -> None:
        self.call_later(self.input_dropped, drops)

    # ------------------------------------------------------------------------
    def input_dropped(self, drops: int) -> None:
        """Say that input was dropped: at the password prompt each time,
        the field cleared; anywhere else once a run, on the tip row."""
        screen = self.screen

        if isinstance(screen, PasswordScreen):
            if screen.is_mounted and drops > screen.drops:
                # Through the field's own queue, after what was typed.
                screen.query_one(Input).call_later(screen.altered, drops)

        elif not self.said_dropped:
            self.said_dropped = True
            self.notification("Dropped input that was not valid text.")

    # ------------------------------------------------------------------------
    def show_message(self, words: str) -> None:
        """Show an app's or a server's message on the status line of every
        screen, for ``tips.TIP_SECONDS`` (#584)."""
        self.message = words

        if self.message_timer is not None:
            self.message_timer.stop()

        # TODO: #601 - message_seconds (advanced): status message
        self.message_timer = self.set_timer(tips.TIP_SECONDS, self.end_message)

    # ------------------------------------------------------------------------
    def end_message(self) -> None:
        """The message's time is up: the next tip turn starts with the
        reminders, so a server alert gone from the line is not lost."""
        self.message = ""
        self.message_timer = None
        self.reminders = self.reminders_now()

    # ------------------------------------------------------------------------
    def put_row(
        self, words: str, state: str, tip: tips.Tip | None = None
    ) -> None:
        """Put ``words`` on the row, from the start of their time."""
        self.notice_is_tip = state != "notification"
        self.notice = words
        self.row_state = state
        self.tip = tip
        self.row_age = 0.0
        self.row_since = time.monotonic() if self.row_runs() else None
        self.time_row()

    # ------------------------------------------------------------------------
    def framed(self) -> Framed | None:
        """The framed screen shown, under a popup or not."""
        for screen in reversed(self.screen_stack):
            if isinstance(screen, Framed):
                return screen

        return None

    # ------------------------------------------------------------------------
    def row_runs(self) -> bool:
        """Whether the row's time runs: a tip's, or a reminder's, only
        while nothing covers it, a popup or a menu included (#597)."""
        if self.row_state != "tip":
            return True

        framed = self.framed()

        return (
            framed is not None
            and framed is self.screen
            and not framed.note_words
            and not framed.prompt_words
        )

    # ------------------------------------------------------------------------
    def row_shown(self) -> float:
        """How long the row has shown what it shows, in seconds."""
        if self.row_since is None:
            return self.row_age

        return self.row_age + time.monotonic() - self.row_since

    # ------------------------------------------------------------------------
    def row_moved(self) -> None:
        """The screen, the focus, or what covers the row may have changed:
        see where the user is, take off a tip that is not true there, and
        time the row again."""
        framed = self.framed()

        if framed is None or not self.is_running or self.quitting:
            return

        now = time.monotonic()
        pane = framed.pane_with_focus()

        # A screen with panes, none with the focus: still where it was.
        if pane or framed.SCREEN not in tips.PANES:
            place = (framed.SCREEN, pane)

            if not self.acted:
                # Where the TUI starts is not an arrival, and the screen
                # moves the focus about as it mounts.
                self.arrived = {place}

            if place != self.place:
                self.place, self.place_since = place, now

        if self.tip is not None and not tips.stays(
            self.tip, framed.SCREEN, framed.takes_text()
        ):
            self.show_tip(reminders=False)

            return

        if self.row_runs() == (self.row_since is None):
            self.row_age = self.row_shown()
            self.row_since = now if self.row_since is None else None
            # Whatever covered the row restarts the wait on arriving, so the
            # focus must rest again from now.
            self.place_since = now

        self.time_row()

    # ------------------------------------------------------------------------
    def arriving(self) -> bool:
        """Whether a tip is on the row, and the user is where no tip of
        the place's has been shown this run."""
        return (
            tips.SHOW_TIPS
            and self.tip is not None
            and self.place is not None
            and self.place[0] in tips.SCREENS
            and self.place not in self.arrived
        )

    # ------------------------------------------------------------------------
    def row_due(self) -> float:
        """The seconds until the row changes: when its time is up, or
        sooner on an arrival, once the focus has rested and the tip has
        had its least time."""
        due = tips.TIP_SECONDS - self.row_shown()

        if self.arriving():
            rested = time.monotonic() - self.place_since
            due = min(
                due,
                max(
                    tips.REST_SECONDS - rested,
                    tips.LEAST_SECONDS - self.row_shown(),
                ),
            )

        return due

    # ------------------------------------------------------------------------
    def time_row(self) -> None:
        if self.row_timer is not None:
            self.row_timer.stop()
            self.row_timer = None

        if self.row_since is not None and not self.quitting:
            self.row_timer = self.set_timer(
                max(SLACK, self.row_due()), self.row_turn
            )

    # ------------------------------------------------------------------------
    def stop_timers(self) -> None:
        self.quitting = True
        self.refresher.stop()

        for timer in (self.row_timer, self.message_timer):
            if timer is not None:
                timer.stop()

        self.row_timer = self.message_timer = None

    # ------------------------------------------------------------------------
    def row_turn(self) -> None:
        """The row's time is up: a notification clears, and the row stays
        blank for a turn before the tips come back, the reminders first;
        after that, the next tip. Or a tip gives way to one of the place
        the user has arrived in."""
        # The app is closing and its screens may be gone (#696).
        if not self.is_running:
            return

        # Something changed as the timer ran out: covered, or a new time.
        if self.row_since is None or self.row_due() > SLACK:
            self.time_row()

            return

        if self.row_state == "notification":
            self.put_row("", "blank")
            self.reminders = self.reminders_now()

        else:
            # A reminder does not cut a tip short.
            up = tips.TIP_SECONDS - self.row_shown() <= SLACK
            self.show_tip(reminders=up)

    # ------------------------------------------------------------------------
    def reminders_now(self) -> list[str]:
        """What comes before the next tip once a notification or a message
        clears, so that it is not lost: the server's alerts this session,
        and the old name's line."""
        found = []

        if count := len(self.alerts):
            found.append(
                f"{count} server alert{'s' if count > 1 else ''} this "
                "session; 3 shows them under Account."
            )

        if self.old_name:
            found.append(self.old_name)

        return found

    # ------------------------------------------------------------------------
    def show_tip(self, reminders: bool = True, asked: bool = False) -> None:
        """The next reminder, where ``reminders`` may come first, or else
        the next tip; the row is blank where there is neither. With the
        tips off, a tip only where the user ``asked`` for one."""
        while reminders and self.reminders:
            words = self.reminders.pop(0)

            if tips.fits(words, self.size.width):
                self.put_row(words, "tip")

                return

        tip = self.next_tip() if tips.SHOW_TIPS or asked else None
        self.put_row(tip.text() if tip else "", "tip", tip)

        if tip is not None:
            # The next run carries on from the next tip.
            self.keep_state()

    # ------------------------------------------------------------------------
    def next_tip(self) -> tips.Tip | None:
        framed = self.framed()

        if framed is None:
            return None

        # In a place not shown a tip of its own yet, the round starts there.
        if self.place is not None and self.place not in self.arrived:
            self.arrived.add(self.place)
            self.turns.turn = tips.Turns.PANE

        here = tips.Here(
            framed.SCREEN,
            framed.pane_with_focus(),
            framed.tip_states(),
            self.capabilities,
            self.size.width,
            framed.takes_text(),
        )
        tip = self.turns.take(here, self.last_tip)

        if self.turns.round_over:
            self.turns.round_over = False
            self.reminders = self.reminders_now()

        self.last_tip = tip or self.last_tip

        return tip

    # ------------------------------------------------------------------------
    def action_show_tip(self) -> None:
        """The next tip, now, for a whole turn; a reminder that was due,
        or that a notification cut short now owes, comes after it."""
        if self.row_state == "notification":
            self.reminders = self.reminders_now()

        self.show_tip(reminders=False, asked=True)

    # ------------------------------------------------------------------------
    async def action_quit(self) -> None:
        """Quit; where that would lose a reply or a new message, only once
        the user has said so. The quit keys do nothing to a question already
        asked."""
        # To somebody typing, q is a letter, and the d of the same word would
        # quit.
        await self.ask_to_quit(self.pause.key == "q")

    # ------------------------------------------------------------------------
    async def ask_to_quit(self, rests: bool) -> None:
        """``rests``, whether the question may have opened under somebody
        typing."""
        if any(isinstance(each, QuitScreen) for each in self.screen_stack):
            return

        question = self.quit_question()

        if question is None:
            await self.leave()

            return

        async def answered(answer: str | None) -> None:
            if answer == "save":
                await self.save_to_quit()

            elif answer is not None:
                await self.leave()

        if rests and question.about != QuitScreen.SEND:
            self.rest_on(question, "escape")

        self.push_screen(question, answered)

    # ------------------------------------------------------------------------
    async def save_to_quit(self) -> None:
        """Save what is on the form, in front of the user, then quit."""
        await self.action_section("mail")
        form = self.open_form()

        if isinstance(self.screen, ReviewScreen):
            self.screen.to_form()

        elif isinstance(self.screen, Question):
            # The keep question, which asked of what is saved now, and would
            # hide why it was not.
            self.screen.dismiss(None)

        if form is not None:
            form.save_and_quit()

    # ------------------------------------------------------------------------
    def open_form(self) -> WriteScreen | None:
        """The reply or new message open in Mail, whatever is shown now."""
        for screen in self._screen_stacks.get("mail", []):
            if isinstance(screen, WriteScreen):
                return screen

        return None

    # ------------------------------------------------------------------------
    def quit_question(self) -> QuitScreen | None:
        """What quitting would lose of the mail open; None where nothing."""
        form = self.open_form()

        if form is None:
            return None

        sending = self.sending

        if sending is not None and sending.outcome is None:
            return QuitScreen(
                form.KIND.quit_sent
                if sending.handed_over
                else form.KIND.quit_sending,
                QuitScreen.SEND,
            )

        if sending is not None and sending.went:
            return None

        if sending is None and form.tried is not None and form.tried.went:
            # It only waits to close.
            return None

        words = form.quit_words()

        if self.stopped is not None and (words or form.saving is not None):
            return QuitScreen(CANNOT_SAVE, QuitScreen.STOPPED)

        if form.saving is not None:
            return QuitScreen(BEING_SAVED, QuitScreen.SAVE)

        if not words:
            return None

        return QuitScreen(words, saves=self.saves_drafts)

    # ------------------------------------------------------------------------
    def words_to_print(self) -> str:
        """What quitting prints, once mailctl has ended: each change that
        failed with its popup still waiting; then the mail open, last, so
        that its text can be copied whole. An answer that came while mailctl
        was closing counts."""
        form = self.open_form()
        failed = "\n".join(owed.change for owed in self.owed if owed.change)
        mail = "" if form is None else form.to_print(self.sending)

        return "\n\n".join(words for words in (failed, mail) if words)

    # ------------------------------------------------------------------------
    async def leave(self) -> None:
        self.stop_timers()

        # A request still waiting is cancelled first, so its answer opens
        # no screen while the app ends, and the API is asked to stop it.
        self.workers.cancel_all()
        await self.client.close()
        self.last_words = self.words_to_print()
        self.exit()

    # ------------------------------------------------------------------------
    def on_api_gone(self, cause: str) -> None:
        """The API ended while the app ran: say so on a screen of its own."""
        self.show_stopped(cause)

    # ------------------------------------------------------------------------
    def show_stopped(self, cause: str) -> None:
        if self.stopped is not None:
            return

        # What waits for a retry would send it to the mailctl started next.
        for wait in list(self.retries.waits):
            if wait.pausing:
                self.retries.end(wait, Stopped())

        self.owed = [owed for owed in self.owed if owed.change]
        form = self.open_form()
        saving = form is not None and form.saving is not None
        self.stopped = StoppedScreen(
            cause, list(self.client.stderr), self.cut_off(saving)
        )
        self.open_stopped(self.stopped, saving)

    # ------------------------------------------------------------------------
    @work(group="stopped-screen")
    async def open_stopped(self, stopped: StoppedScreen, saving: bool) -> None:
        """The screen that says so, once nobody types where a form is open;
        at once over a password prompt, whose letters it must take. Either
        way it rests first. A question about quitting is asked again over
        it, since nothing can be saved now. ``saving``, whether mailctl
        stopped during a save."""
        prompted = isinstance(self.screen, PasswordScreen)
        rests = prompted or self.open_form() is not None

        if not prompted:
            await self.wait_for_pause()

        up = self.screen
        asked = (
            up
            if isinstance(up, QuitScreen) and up.about != QuitScreen.SEND
            else None
        )

        if asked is not None:
            asked.dismiss(None)

        # Not before: what was typed during the wait is not in the draft.
        stopped.stands = " ".join(
            each for each in (stopped.stands, self.form_stands(saving)) if each
        )

        if rests:
            self.rest_on(stopped)

        self.push_screen(stopped)
        self.refresh_bindings()

        if asked is not None:
            await self.ask_to_quit(asked.rest is not None)

    # ------------------------------------------------------------------------
    def cut_off(self, saving: bool) -> str:
        """What became of the save or the send that mailctl stopped
        during."""
        if saving:
            return "The draft may not have been saved."

        if self.open_form() is None or self.sending is None:
            return ""

        self.sending.end()

        return f"{self.sending.in_a_line()}."

    # ------------------------------------------------------------------------
    def form_stands(self, saving: bool) -> str:
        """Where the mail open is kept, as it stands now; nothing, where
        none is, or it was sent."""
        form = self.open_form()

        if form is None or (self.sending is not None and self.sending.went):
            return ""

        return (form.KIND if saving else form.kind).stands

    # ------------------------------------------------------------------------
    def send_mail(self, sending: Sending, screen: ReviewScreen) -> None:
        self.carry_out(sending, screen)

    # ------------------------------------------------------------------------
    @work(group="sending")
    async def carry_out(self, sending: Sending, screen: ReviewScreen) -> None:
        """Send the one request that sends the mail, once, and show its
        first answer. Never through :meth:`carry`: its plan is used up as it
        begins, so a second try would say nothing of the first."""
        self.sending = sending
        asked = self.prompts_answered
        refusals = self.retries.refusals

        try:
            sending.call = await self.client.send(
                sending.kind.execute,
                {"plan_id": sending.plan_id},
                sending.kind.sending,
            )

            if sending.stopping:
                self.client.cancel(sending.call)

            # Not awaited itself: quitting would cancel it, and its answer
            # still says whether the mail went.
            await asyncio.wait({sending.call.future})
            sending.end()

        except ApiError as exc:
            sending.end(exc)

        except ApiGone as exc:
            sending.end(exc)

        if not self.is_running:
            raise asyncio.CancelledError

        if self.prompts_answered > asked:
            if self.retries.refusals > refusals:
                self.login_refused = sending.login_refused()

            elif sending.went:
                self.logged_in(screen)

        for each in self.screen_stack:
            if isinstance(each, QuitScreen) and each.about == each.SEND:
                each.settle()

        if screen.is_attached:
            screen.ended()

        if self.current_mode != "mail":
            self.show_message(f"{sending.in_a_line()}; Mail has the rest.")

    # ------------------------------------------------------------------------
    async def restart(self) -> None:
        """Start the API again, as at the start, from the screen it stopped
        on: what was waiting on the old one has had its answer."""
        stopped, self.stopped = self.stopped, None
        self.client = self.new_client()
        # Another one may be started now.
        self.old_drafts = None
        self.told_old = False
        self.start_failure = ""
        self.start_refusal = ""
        self.started = False
        self.show_account()

        if stopped is not None and stopped.is_attached:
            await stopped.dismiss()

        self.refresh_bindings()
        self.start()

    # ------------------------------------------------------------------------
    async def action_quit_now(self) -> None:
        """Quit from any screen, while a request waits too (#502)."""
        await self.action_quit()

    # ------------------------------------------------------------------------
    def on_api_notification(self, method: str, params: dict) -> None:
        """``server.alert`` is shown as it arrives on the status line of
        every screen, and kept under the filters; the API sends each once
        per session, so each is shown once. An ``event`` goes to the screen
        carrying a plan out."""
        document = params.get("document", {})

        sending = self.sending

        # One of another send, or of a filter's, says nothing of this one.
        if (
            method == "event"
            and isinstance(document, dict)
            and (document.get("event") or {}).get("kind") == "message_sent"
            and sending is not None
            and sending.outcome is None
            and sending.is_for(params.get("request"))
        ):
            sending.handed_over = True

            for screen in self._screen_stacks.get("mail", []):
                if isinstance(screen, ReviewScreen) and self.is_running:
                    screen.handed_over()

        if method == "event" and self.event_sink is not None:
            self.event_sink(document if isinstance(document, dict) else {})

        if method != "server.alert" or not isinstance(document, dict):
            return

        alert = document.get("alert", {})
        words = alert_line(alert)
        self.alerts.append(alert)
        more = len(self.alerts) - 1
        self.show_message(
            f"{words}  and {more} more: 3 Account" if more else words
        )

        if self.filters_screen is not None:
            self.filters_screen.add_alert(words)

        if self.account_screen is not None:
            self.account_screen.add_alert(alert)

        # One toast for a burst: the status line counts the rest (R18).
        now = time.monotonic()

        if now >= self.alert_toast_until:
            self.alert_toast_until = now + TOAST_SECONDS
            self.notify(
                words, severity="warning", markup=False, timeout=TOAST_SECONDS
            )

    # ------------------------------------------------------------------------
    async def on_api_request(self, method: str, params: dict) -> dict:
        """Answer what the API asks: only ``credentials.prompt``.

        The password goes from the masked field into the reply and nowhere
        else: not logged, not printed, not kept on this object.
        """
        if method != "credentials.prompt":
            raise Declined

        # Nobody asked for the refresh, so nobody is asked for it (#600).
        if self.refresher.asked_for(params.get("request")):
            raise Declined

        answer: asyncio.Future[str | None] = (
            asyncio.get_running_loop().create_future()
        )
        prompt = str(params.get("prompt", ""))
        sending = self.sending

        # A mailctl started again numbers its requests from the start.
        if (
            sending is not None
            and sending.outcome is None
            and sending.is_for(params.get("request"))
        ):
            asks = PasswordScreen(
                prompt, sent=sending.handed_over, kind=sending.kind
            )

        else:
            form = self.open_form()
            saving = form is not None and form.saving is not None
            waits = form is not None and form.typing_on

            if waits and not await self.wait_for_pause(prompt=True):
                raise Declined

            asks = PasswordScreen(
                prompt,
                self.login_refused,
                writing=form is not None,
                first=SAVE_NEEDS_IT if saving else "",
            )

            if waits:
                self.rest_on(asks)

        self.push_screen(asks, callback=answer.set_result)
        password = await answer

        if password is None:
            raise Declined

        self.prompts_answered += 1

        return {"password": password}

    # ------------------------------------------------------------------------
    async def on_unmount(self) -> None:
        await self.client.close()


# ############################################################################
# Starting it
# ############################################################################


# ----------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mailctl-tui",
        description="A terminal UI for mailctl. Arguments it does not "
        "know are passed to mailctl-api, which takes mailctl's connection "
        "settings.",
        epilog="'mailctl-tui config test' runs the configuration check, "
        "and 'mailctl-tui version' says which versions of the TUI, mailctl "
        "and their libraries are in use. Each prints what it found and "
        "exits, without opening the interface, and takes the same "
        "arguments.",
    )
    parser.add_argument(
        "--version", action="version", version=about.version_line()
    )
    parser.add_argument(
        "--api",
        default=DEFAULT_API,
        metavar="COMMAND",
        help=f"the command that starts the API; default {DEFAULT_API}",
    )

    return parser


# ----------------------------------------------------------------------------
def stopped_on(error: BaseException | None) -> str:
    """What a fatal error says: its type, never its own words."""
    kind = f" ({type(error).__name__})" if error else ""

    return f"mailctl-tui stopped on an unexpected error{kind}."


# ----------------------------------------------------------------------------
def print_words(words: str) -> None:
    """``words`` on the terminal the TUI has given back, whatever its
    encoding can hold."""
    encoding = sys.stdout.encoding or "utf-8"
    print(words.encode(encoding, "backslashreplace").decode(encoding))


# ----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    args, passed = build_parser().parse_known_args(argv)
    api = shlex.split(args.api)
    check = configtest.without_words(passed)

    if check is not None:
        return configtest.run([*api, *check])

    asked = about.without_word(passed)

    if asked is not None:
        return about.run([*api, *asked])

    if not hasattr(App, "_fatal_error"):
        # MailctlApp overrides it to keep what was typed off the screen.
        print(
            "mailctl-tui: the installed version of the Textual library is "
            "not supported; reinstall mailctl-tui.",
            file=sys.stderr,
        )

        return 1

    try:
        tui = MailctlApp([*api, *passed])
        drop_bad_input(tui.driver_class, tui.dropped)

        try:
            tui.run()

        except BaseException:
            tui.finish_output()

            raise

        if tui.last_words:
            print_words(tui.last_words)

    except BaseException as exc:
        # Python's own traceback has the error's words, which may hold what
        # was typed.
        print(stopped_on(exc), file=sys.stderr)

        return 1

    return 1 if tui.died else tui.return_code or 0


if __name__ == "__main__":
    sys.exit(main())
