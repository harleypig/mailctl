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
import shlex
import sys
from collections.abc import Callable
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.command import Provider
from textual.containers import Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen, Screen
from textual.widgets import Input, Label

from .client import ApiClient, ApiError, ApiGone, Declined
from .frame import Framed, Gated, GatedCommands, KeyMapScreen, action_name
from .offer import ANYWHERE, COMMANDS, bindings, offered
from .render import alert_line, failure, old_name_line
from .screens import AddScreen, PlanScreen, SearchScreen
from .sections import AccountScreen, FiltersScreen, FoldersScreen
from .text import one_line

__all__ = ["MailctlApp", "PasswordScreen", "main"]

DEFAULT_API = "mailctl-api"


# ############################################################################
# The password prompt
# ############################################################################


class PasswordScreen(ModalScreen[str | None]):
    """Asks for the password the API needs, masked.

    It hands the value to whoever pushed it and keeps nothing: the field
    is cleared as it is dismissed, so the screen holds no copy after it.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "decline", "Cancel")
    ]

    DEFAULT_CSS = """
    PasswordScreen {
        align: center middle;
    }
    PasswordScreen > Vertical {
        width: 60;
        height: auto;
        padding: 1 2;
        border: tall $accent;
        background: $panel;
    }
    PasswordScreen Label {
        margin-bottom: 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, prompt: str):
        super().__init__()
        self.prompt = prompt

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(Text(one_line(self.prompt) or "Password:"))
            yield Input(password=True, id="password")
            yield Label(Text("Enter to send it, Escape to cancel."))

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        value = event.value
        event.input.value = ""
        self.dismiss(value)

    # ------------------------------------------------------------------------
    def action_decline(self) -> None:
        self.query_one(Input).value = ""
        self.dismiss(None)


# ############################################################################
# The app
# ############################################################################


class MailctlApp(App[None]):
    """Four sections, each its own stack of screens (Textual's modes):
    Mail, Filters, Folders, Account. The app holds what more than one
    screen shows: the capabilities, the filter list, the alerts, and the
    notice line."""

    TITLE = "mailctl"
    # The command list's one provider: the gated commands, never Textual's
    # own system commands (D4, amending ADR 0009).
    COMMANDS: ClassVar[set[type[Provider] | Callable[[], type[Provider]]]] = {
        GatedCommands
    }
    MODES: ClassVar[dict[str, str | Callable[[], Screen]]] = {
        "mail": SearchScreen,
        "filters": FiltersScreen,
        "folders": FoldersScreen,
        "account": AccountScreen,
    }

    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ANYWHERE)]

    # The header's account, and the notice line's words, on every screen.
    account: reactive[str] = reactive("")
    notice: reactive[str] = reactive("")

    # ------------------------------------------------------------------------
    def __init__(self, command: list[str], env: dict[str, str] | None = None):
        super().__init__()
        self.capabilities: dict = {}
        self.filters: dict | None = None
        self.filter_names: list[str] = []
        self.filters_screen: FiltersScreen | None = None
        self.filters_words = ""
        self.alerts: list[str] = []
        self.old_name = ""
        self.start_failure = ""
        # Where an ``event`` notification goes: the screen carrying a plan
        # out, while it does.
        self.event_sink: Callable[[dict], None] | None = None
        self.client = ApiClient(
            command,
            on_notification=self.on_api_notification,
            on_request=self.on_api_request,
            env=env,
        )

    # ------------------------------------------------------------------------
    async def on_mount(self) -> None:
        # Mail opens first (D18). Switched to here, not named Textual's
        # DEFAULT_MODE: a first mode's screen mounts before it is on the
        # stack, and an Input mounting then asks for a screen there is
        # none of, in a real terminal though not under Pilot.
        await self.switch_mode("mail")
        self.start()

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Hide a global command the provider's capabilities do not allow;
        the way out, the sections, and help are on every screen, whatever
        is waiting (D14)."""
        for command in COMMANDS:
            if command.screen == ANYWHERE and action_name(command.action) == (
                action
            ):
                return offered(command, self.capabilities)

        return True

    # ------------------------------------------------------------------------
    @work(group="start")
    async def start(self) -> None:
        try:
            await self.client.start()
            reply = await self.client.request("initialize")

        except (ApiError, ApiGone) as exc:
            self.start_failure = failure(exc)

            if isinstance(self.screen, Framed):
                self.screen.show_status(self.start_failure)

            return

        self.capabilities = reply.get("capabilities", {})
        self.account = one_line(str(reply.get("provider", "")))
        self.old_name = old_name_line(reply.get("old_name"))
        self.notice = self.old_name
        self.refresh_bindings()

        await self.load_filters()

    # ------------------------------------------------------------------------
    def filters_status(self, words: str) -> None:
        """The Filters status line, kept for a screen not yet shown."""
        self.filters_words = words

        if self.filters_screen is not None:
            self.filters_screen.show_status(words)

    # ------------------------------------------------------------------------
    async def load_filters(self) -> None:
        self.filters_status("Reading the filters ...")

        try:
            document = await self.client.request("filter.list")

        except (ApiError, ApiGone) as exc:
            self.filters_status(failure(exc))

            return

        self.filters = document
        self.filter_names = [
            str(item.get("name", "")) for item in document.get("filters", [])
        ]

        if self.filters_screen is not None:
            self.filters_screen.show_filters(document)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="reload")
    async def reload(self) -> None:
        await self.load_filters()

    # ------------------------------------------------------------------------
    async def action_section(self, name: str) -> None:
        """Go to a section, as it was left; the screen left stops waiting
        for what it was reading."""
        if name == self.current_mode:
            return

        if isinstance(self.screen, Gated):
            self.screen.leave()

        await self.switch_mode(name)

    # ------------------------------------------------------------------------
    def action_keys(self) -> None:
        self.push_screen(KeyMapScreen(self.screen))

    # ------------------------------------------------------------------------
    async def saved(self) -> None:
        """A filter has been saved from Mail: close the form and its plan,
        leaving Mail on the message, and show the filters read again."""
        while isinstance(self.screen, AddScreen | PlanScreen):
            await self.pop_screen()

        self.reload()
        await self.switch_mode("filters")

    # ------------------------------------------------------------------------
    async def action_quit(self) -> None:
        # A request still waiting is cancelled first, so its answer opens
        # no screen while the app ends, and the API is asked to stop it.
        self.workers.cancel_all()
        await self.client.close()
        self.exit()

    # ------------------------------------------------------------------------
    async def action_quit_now(self) -> None:
        """Quit from any screen, while a request waits too (#502)."""
        await self.action_quit()

    # ------------------------------------------------------------------------
    def on_api_notification(self, method: str, params: dict) -> None:
        """``server.alert`` is shown as it arrives on the notice line of
        every screen, and kept under the filters; the API sends each once
        per session, so each is shown once. An ``event`` goes to the screen
        carrying a plan out."""
        document = params.get("document", {})

        if method == "event" and self.event_sink is not None:
            self.event_sink(document if isinstance(document, dict) else {})

        if method != "server.alert" or not isinstance(document, dict):
            return

        words = alert_line(document.get("alert", {}))
        self.alerts.append(words)
        self.notice = words

        if self.filters_screen is not None:
            self.filters_screen.add_alert(words)

        self.notify(words, severity="warning", markup=False)

    # ------------------------------------------------------------------------
    async def on_api_request(self, method: str, params: dict) -> dict:
        """Answer what the API asks: only ``credentials.prompt``.

        The password goes from the masked field into the reply and nowhere
        else: not logged, not printed, not kept on this object.
        """
        if method != "credentials.prompt":
            raise Declined

        answer: asyncio.Future[str | None] = (
            asyncio.get_running_loop().create_future()
        )
        self.push_screen(
            PasswordScreen(str(params.get("prompt", ""))),
            callback=answer.set_result,
        )
        password = await answer

        if password is None:
            raise Declined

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
    )
    parser.add_argument(
        "--api",
        default=DEFAULT_API,
        metavar="COMMAND",
        help=f"the command that starts the API; default {DEFAULT_API}",
    )

    return parser


# ----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    args, passed = build_parser().parse_known_args(argv)
    MailctlApp([*shlex.split(args.api), *passed]).run()

    return 0


if __name__ == "__main__":
    sys.exit(main())
