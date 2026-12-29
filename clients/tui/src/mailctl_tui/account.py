"""Account: who mailctl is connected as, the checks of the connection and
the servers, when opening a message marks it read, and the server's alerts
this session (#527).

The checks come first, since somebody whose mail is not loading comes here
in a hurry; the alerts come last, being the only part that grows.
"""

from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    Input,
    RadioButton,
    RadioSet,
    Static,
)

from .checks import ConnectionCheck, ServersTest
from .frame import NOWHERE_BACK, Framed
from .matches import RadioChoice
from .offer import ACCOUNT, ANYWHERE, MAIL, bindings, command, key_words
from .prefs import LONGEST_DELAY, NEVER
from .render import alert_row
from .reply import account_rows
from .scroll import AlertLog

__all__ = ["AccountScreen", "DelayField", "MarkChoice"]

ONCE = "once"
DELAY = "delay"

# The seconds a delay starts at, where none has been given this run.
# TODO: #601 - first_delay (advanced): delay offered first
FIRST_DELAY = 3


# ----------------------------------------------------------------------------
def when_words(value: int | str) -> str:
    """When ``value`` of ``mark_read_after`` marks a message read."""
    if value == NEVER:
        return "never"

    return f"after {value} s" if value else "at once"


class MarkChoice(RadioChoice):
    """When opening a message marks it read. Choosing the one that is on
    already is a choice too, so one that could not be kept can be tried
    again."""

    # ------------------------------------------------------------------------
    def __init__(self, value: int | str, **kwargs):
        super().__init__(
            [
                ("At once", ONCE),
                ("After a delay", DELAY),
                ("Never", NEVER),
            ],
            self.kind(value),
            **kwargs,
        )

    # ------------------------------------------------------------------------
    @staticmethod
    def kind(value: int | str) -> str:
        if value == NEVER:
            return NEVER

        return DELAY if value else ONCE

    # ------------------------------------------------------------------------
    def on_radio_button_changed(self, event: RadioButton.Changed) -> None:
        # Textual's own handler, run after this one, turns the button on
        # again and tells nobody.
        if not event.radio_button.value:
            self.post_message(self.Changed(self, event.radio_button))


class DelayField(Input):
    """The seconds a message is open before it is marked read: digits
    alone, and no more of them than the longest delay has."""

    # ------------------------------------------------------------------------
    def __init__(self, value: str, **kwargs):
        super().__init__(
            value,
            restrict=r"[0-9]*",
            max_length=len(str(LONGEST_DELAY)),
            **kwargs,
        )


class AccountScreen(Framed):
    """The third section. Each part is drawn whatever state mailctl is in;
    where it has no settings, or would not start, its own words stand in
    place of the first two."""

    SCREEN = ACCOUNT
    SECTION = "account"
    SAYS_TROUBLE = True
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ACCOUNT)]

    DEFAULT_CSS = """
    AccountScreen #account-body {
        height: 1fr;
        padding: 0 1;
    }
    AccountScreen #account-body > Vertical {
        height: auto;
        margin-top: 1;
    }
    AccountScreen #account-checks Horizontal, AccountScreen #mark-seconds {
        height: 1;
    }
    AccountScreen #account-checks Button {
        width: 28;
        text-align: left;
        content-align: left middle;
    }
    AccountScreen #account-checks Static {
        width: 1fr;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    AccountScreen MarkChoice {
        width: 100%;
    }
    AccountScreen #mark-seconds Static {
        width: auto;
        margin-right: 1;
    }
    AccountScreen DelayField {
        width: 7;
    }
    AccountScreen #alerts-heading {
        margin-top: 1;
    }
    AccountScreen #account-alerts {
        height: 1fr;
        min-height: 3;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.last_delay = FIRST_DELAY
        # What came of the last choice made here: whether there was one,
        # and why it could not be kept.
        self.chosen = False
        self.unkept = ""

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        value = self.mailctl.prefs.mark_read_after

        if isinstance(value, int) and value:
            self.last_delay = value

        body = VerticalScroll(id="account-body")
        body.can_focus = False

        with body:
            yield Static("", id="account-who", markup=False)

            with Vertical(id="account-checks"):
                for check, asks in (
                    (ConnectionCheck, "Do both servers answer?"),
                    (ServersTest, "What can each server do?"),
                ):
                    item = command(ACCOUNT, check.ACTION)

                    with Horizontal():
                        yield Button(
                            f"{item.description}  {item.key}",
                            id=check.ACTION,
                            compact=True,
                        )
                        yield Static(asks, markup=False)

            with Vertical(id="account-reading"):
                yield Static("Mark mail read when you open it", markup=False)
                yield MarkChoice(value, id="mark-choice")

                with Horizontal(id="mark-seconds"):
                    yield Static(
                        f"Seconds, 1 to {LONGEST_DELAY}", markup=False
                    )
                    yield DelayField(str(self.last_delay), id="mark-delay")

                yield Static("", id="mark-kept", markup=False)

            with Vertical(id="account-sending"):
                yield Static("Addresses you can send from", markup=False)
                yield Static("", id="send-from", markup=False)

            yield Static("", id="alerts-heading", markup=False)
            yield AlertLog(id="account-alerts", markup=False, wrap=True)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.mailctl.account_screen = self
        self.show_connection()
        self.show_kept()

        for alert in self.mailctl.alerts:
            self.add_alert(alert)

        self.show_heading()

    # ------------------------------------------------------------------------
    # The connection
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def show_connection(self) -> None:
        """Who mailctl is connected as, or why it is not; and the parts
        that then have a use."""
        app = self.mailctl
        trouble = app.needs_settings

        if app.start_refusal:
            trouble = f"mailctl couldn't start: {app.start_refusal}"

        if trouble:
            words = trouble

        elif not app.started:
            words = "Starting mailctl ..."

        elif app.account and app.host:
            words = f"{app.account} on {app.host}"

        else:
            words = app.account

        self.query_one("#account-who", Static).update(Text(words))
        self.query_one("#account-checks").display = not trouble

        for check in (ConnectionCheck, ServersTest):
            self.query_one(f"#{check.ACTION}", Button).disabled = bool(
                app.why(check.ACTION)
            )

        # Before mailctl says what the provider offers, the choice shows:
        # it is the TUI's own, and works with no connection.
        self.query_one("#account-reading").display = bool(
            not app.capabilities
            or app.capabilities.get(command(ANYWHERE, "mark_when").requires)
        )
        self.show_send_from()

    # ------------------------------------------------------------------------
    def show_send_from(self) -> None:
        """The addresses a reply can go from; not the list alone decides,
        since mailctl fills it in where it can send nothing too."""
        app = self.mailctl
        listed = app.send_from
        shown = app.capabilities.get("send") is True and isinstance(
            listed, dict
        )
        self.query_one("#account-sending").display = shown

        if shown and listed is not None:
            # The body's padding, and its scroll bar.
            words = account_rows(listed, self.size.width - 4)
            self.query_one("#send-from", Static).update(Text(words))

    # ------------------------------------------------------------------------
    def on_resize(self) -> None:
        if self.query("#send-from"):
            self.show_send_from()

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action == "back":
            return self.query_one(DelayField).has_focus

        return self.mailctl.why(action) is None

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action == "back":
            return NOWHERE_BACK

        return self.mailctl.why(action)

    # ------------------------------------------------------------------------
    def action_check_connection(self) -> None:
        self.mailctl.action_check_connection()

    # ------------------------------------------------------------------------
    def action_test_servers(self) -> None:
        self.mailctl.action_test_servers()

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.mailctl.open_check(str(event.button.id))

    # ------------------------------------------------------------------------
    # When a message is marked read
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def go_to_choice(self) -> None:
        self.query_one(MarkChoice).focus()

    # ------------------------------------------------------------------------
    @on(RadioSet.Changed, "#mark-choice")
    def chose(self, event: RadioSet.Changed) -> None:
        """A choice made is in force at once; a delay goes on to its
        seconds, where the next digit typed belongs: on the choice it
        would be a section's key."""
        event.stop()
        choice = self.query_one(MarkChoice)
        kind = next(
            key
            for key, button in choice.options.items()
            if button is event.pressed
        )

        if kind != DELAY:
            self.put_in_force(NEVER if kind == NEVER else 0)

            return

        self.put_in_force(self.last_delay)
        field = self.query_one(DelayField)
        field.value = str(self.last_delay)
        field.focus()

    # ------------------------------------------------------------------------
    def put_in_force(self, value: int | str) -> None:
        """Mark mail read by ``value`` from the next message opened on, and
        keep it as the theme is kept: in the state file, which the
        settings file overrides at the next start."""
        self.mailctl.prefs.mark_read_after = value
        self.chosen = True
        self.unkept = self.mailctl.keep_state()

        if isinstance(value, int) and value:
            self.last_delay = value

        self.show_kept()

    # ------------------------------------------------------------------------
    def show_kept(self) -> None:
        """What is in force, and whether it will be at the next start."""
        prefs = self.mailctl.prefs
        value = prefs.mark_read_after
        now = when_words(value)
        filed = prefs.settings.get("mark_read_after")
        self.query_one(DelayField).disabled = MarkChoice.kind(value) != DELAY

        if filed is not None and filed != value:
            words = (
                f"For this run: {now}. Your settings file says "
                f"{when_words(filed)}; to keep this choice, use View, Save "
                "settings to file."
            )

        elif filed is None and self.unkept:
            words = (
                f"For this run: {now}. It could not be kept: {self.unkept}."
            )

        else:
            words = f"{now[0].upper()}{now[1:]}."

            if value == NEVER:
                key = key_words(str(command(MAIL, "toggle_unread").key))
                words = f"Never; {key} marks a message read."

            if filed is not None:
                words += " Set in your settings file."

            elif self.chosen or value:
                words += " Kept for next time."

        self.query_one("#mark-kept", Static).update(Text(words))

    # ------------------------------------------------------------------------
    @on(Input.Submitted, "#mark-delay")
    def entered(self, event: Input.Submitted) -> None:
        event.stop()
        self.take_delay()

    # ------------------------------------------------------------------------
    @on(Input.Blurred, "#mark-delay")
    def left_field(self, event: Input.Blurred) -> None:
        """Tab, or a click elsewhere, takes the number; the terminal's
        window losing the focus does not, so half a number never is."""
        event.stop()

        if self.app.app_focus and self.is_active:
            self.take_delay(leaving=True)

    # ------------------------------------------------------------------------
    def take_delay(self, leaving: bool = False) -> None:
        """Put the seconds typed in force, or the ones in force back in the
        field where they are not a delay."""
        field = self.query_one(DelayField)
        value = self.mailctl.prefs.mark_read_after

        # Another choice was made as the field was left, or Escape has put
        # the number back.
        if MarkChoice.kind(value) != DELAY or (
            leaving and field.value == str(value)
        ):
            return

        seconds = int(field.value or 0)

        if 1 <= seconds <= LONGEST_DELAY:
            field.value = str(seconds)
            self.put_in_force(seconds)

            return

        field.value = str(value)
        # After the refresh: a click's own press, which reaches the screen
        # after the field has lost the focus, clears the row's note.
        self.call_after_refresh(
            self.show_status,
            f"Not changed: the delay is 1 to {LONGEST_DELAY} seconds.",
        )

    # ------------------------------------------------------------------------
    def put_back(self) -> None:
        self.query_one(DelayField).value = str(self.last_delay)

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """Escape in the seconds: the number in force again, and back to
        the choice."""
        self.put_back()
        self.go_to_choice()

    # ------------------------------------------------------------------------
    def leave(self) -> None:
        # A number half typed is not one the user gave.
        self.put_back()
        super().leave()

    # ------------------------------------------------------------------------
    # The server's alerts
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def show_heading(self) -> None:
        # Empty, the list would be a stop on Tab's way that shows nothing.
        self.query_one(AlertLog).can_focus = bool(self.mailctl.alerts)
        self.query_one("#alerts-heading", Static).update(
            "Server alerts this session:"
            if self.mailctl.alerts
            else "No server alerts this session."
        )

    # ------------------------------------------------------------------------
    def add_alert(self, alert: dict) -> None:
        self.query_one(AlertLog).write(Text(alert_row(alert)))
        self.show_heading()
