"""Account (#527): who mailctl is connected as, the two checks' buttons,
when opening a message marks it read, and the server's alerts.

The numbered checks are the design's; the popups are ``test_checks``.
"""

import json
import tomllib
from typing import Any

import pytest
from check_documents import CHECKED
from conftest import CAPABILITIES, keep_settings, reach, settle
from mailctl_tui import prefs
from mailctl_tui.account import AccountScreen, DelayField, MarkChoice
from mailctl_tui.app import MailctlApp
from mailctl_tui.checks import ConnectionCheck
from mailctl_tui.frame import MenuList, MenuScreen, Notice
from mailctl_tui.screens import MailScreen
from mailctl_tui.scroll import AlertLog
from mailctl_tui.settings import SaveSettingsScreen
from test_checks import keys
from test_mark_read import SECOND, THIRD, answered, mail_of, marks, ready
from test_menus import FOLDERS, open_menu, screen_text
from test_reload import on_message
from textual import events
from textual.widgets import Button, Static

SMALL = [(80, 24), (60, 20)]
MARKS = {**CAPABILITIES, "mark": True}
ACCOUNT = {"user": "user@example.com", "host": "mail.example.com"}

UNSET: dict[str, Any] = {
    "refuse": "initialize",
    "refusal_code": "missing_settings",
    "refusal_message": "missing required setting(s): host, user",
    "refusal_fields": {
        "settings": ["host", "user"],
        "config": "/home/me/.config/mailctl/config.toml",
    },
}


# ----------------------------------------------------------------------------
def play(scene, **changes) -> None:
    scene.flow(
        **{
            "folders": FOLDERS,
            "capabilities": MARKS,
            "account": ACCOUNT,
            "config_test": CHECKED,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
def alerts(count: int) -> list[dict]:
    return [
        {
            "version": 2,
            "alert": {"channel": "mail", "kind": "alert", "text": f"no. {n}"},
        }
        for n in range(1, count + 1)
    ]


# ----------------------------------------------------------------------------
async def on_account(pilot, app) -> AccountScreen:
    """Account, once mailctl has started and read the filters."""
    await settle(pilot, lambda: app.filters is not None)
    await pilot.press("3")
    await reach(pilot, app, AccountScreen)
    await settle(pilot, lambda: app.focused is not None)

    return app.screen


# ----------------------------------------------------------------------------
def kept(app) -> str:
    """The line under the choice."""
    line = app.account_screen.query_one("#mark-kept", Static)

    return " ".join(str(line.render()).split())


# ----------------------------------------------------------------------------
def tip(app) -> str:
    return str(app.screen.query_one(Notice).render())


# ----------------------------------------------------------------------------
def state() -> dict:
    return tomllib.loads(prefs.state_path().read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------
async def choose(pilot, app, value: str, by: str = "space") -> None:
    """Choose ``value`` by its key, or by a click on it."""
    choice = app.screen.query_one(MarkChoice)

    if by == "click":
        await pilot.click(choice.options[value])

    else:
        choice.focus()
        await settle(pilot, lambda: choice.has_focus)
        order = list(choice.options)
        steps = order.index(value) - (choice._selected or 0)
        await pilot.press(*["right" if steps > 0 else "left"] * abs(steps))
        await pilot.press(by)

    await settle(pilot, lambda: choice.value == value)
    await pilot.pause()


# ############################################################################
# The section
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
async def test_account_shows_its_parts_in_order(scene, size):
    """Check 1, as drawn. Break: put the alerts first, or leave the old
    words up, and this goes red."""
    play(scene, alerts=alerts(2))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_account(pilot, app)
        rows = [row.strip() for row in screen_text(app).splitlines()]
        found = [
            next(i for i, row in enumerate(rows) if words in row)
            for words in (
                "user@example.com on mail.example.com",
                "Check the connection  c",
                "Test the servers  t",
                "Mark mail read when you open it",
                "(•) At once   ( ) After a delay   ( ) Never",
                "Seconds, 1 to 60",
                "At once.",
                "Server alerts this session:",
                "mail server: no. 1",
                "mail server: no. 2",
            )
        ]

        assert found == sorted(found)
        assert "Do both servers answer?" in rows[found[1]]
        assert "What can each server do?" in rows[found[2]]
        assert "not in the TUI yet" not in screen_text(app)
        assert app.focused.id == "check_connection"


# ----------------------------------------------------------------------------
async def test_the_buttons_labels_start_in_one_column(scene):
    """As the design draws them. Break: centre the labels, as Textual
    does, and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        rows = screen_text(app).splitlines()

        assert {
            row.index(words)
            for words in ("Check the connection", "Test the servers")
            for row in rows
            if words in row
        } == {2}


# ----------------------------------------------------------------------------
async def test_a_long_alert_wraps_to_the_window(scene):
    """Every word of it in view at 60 columns, the scrollbar taken off.
    Break: leave the log its own least width and this goes red."""
    text = " ".join(f"word{n:02}" for n in range(30))
    play(
        scene,
        alerts=[
            {"version": 2, "alert": {"channel": "mail", "text": text}},
            *alerts(9),
        ],
    )
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        screen = await on_account(pilot, app)
        log = screen.query_one(AlertLog)
        await settle(pilot, lambda: log.max_scroll_y > 0)

        assert log.max_scroll_x == 0

        log.scroll_home(animate=False)
        shown = ""

        for top in range(log.max_scroll_y + 1):
            log.scroll_to(y=top, animate=False)
            await settle(pilot, lambda top=top: log.scroll_y == top)
            await pilot.pause()
            shown += screen_text(app)

        assert [w for w in text.split() if w not in shown] == []
        assert not any("Alert from" in line.text for line in log.lines)


# ----------------------------------------------------------------------------
async def test_an_empty_alert_list_is_no_stop_for_tab(scene):
    """And is one once an alert comes. Break: let it take the focus
    whatever it holds and this goes red."""
    play(scene, alerts=alerts(1), alerts_on="config.test")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await on_account(pilot, app)
        screen.query_one(MarkChoice).focus()
        await pilot.press("tab")
        await settle(
            pilot,
            lambda: app.focused is screen.query_one("#check_connection"),
        )

        await pilot.press("c")
        await reach(pilot, app, ConnectionCheck)
        await settle(pilot, lambda: not app.screen.running)
        await pilot.press("escape")
        await reach(pilot, app, AccountScreen)
        screen.query_one(MarkChoice).focus()
        await pilot.press("tab")
        await settle(pilot, lambda: app.focused is screen.query_one(AlertLog))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
async def test_the_reasons_for_a_key_fit_the_tip_row(scene, size):
    """A check mailctl never started for, and Escape with nowhere to go,
    each whole at 60 columns. Break: word either longer and this goes
    red."""
    play(
        scene,
        refuse="initialize",
        refusal_code="setting_invalid",
        refusal_message="no",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await settle(pilot, lambda: bool(app.start_refusal))
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)

        for key, words in (
            (
                "c",
                "c Check the connection: not started; Account says why.",
            ),
            ("escape", "nothing to go back to; 1 to 3 change section."),
        ):
            await pilot.press(key)
            await settle(pilot, lambda words=words: words in screen_text(app))


# ----------------------------------------------------------------------------
async def test_many_alerts_scroll_under_the_rest(scene):
    """Check 2."""
    play(scene, alerts=alerts(30))
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        screen = await on_account(pilot, app)
        log = screen.query_one(AlertLog)
        await settle(pilot, lambda: log.max_scroll_y > 0)

        assert screen.query_one("#account-body").max_scroll_y == 0
        assert screen.query_one("#account-who").region.y == 1
        assert log.region.height >= 3

        log.focus()
        await pilot.press("home")
        await settle(pilot, lambda: "no. 1" in screen_text(app))


# ----------------------------------------------------------------------------
async def test_with_no_settings_the_rest_still_works(scene):
    """Check 3. Break: show the choice only where mailctl has started, or
    let ``c`` ask, and this goes red."""
    play(scene, **UNSET)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await reach(pilot, app, AccountScreen)
        await settle(pilot, lambda: bool(app.needs_settings))
        await pilot.pause()
        screen = app.screen
        said = " ".join(screen_text(app).split())

        assert "mailctl needs settings before it can connect." in said
        assert "Check the connection" not in said
        assert "needs settings" not in tip(app)
        assert screen.query_one("#account-body").max_scroll_y == 0
        assert screen.query_one(AlertLog).region.height >= 3
        assert app.focused is screen.query_one(MarkChoice)

        await pilot.press("c")
        await settle(
            pilot, lambda: "mailctl needs settings first." in tip(app)
        )
        await open_menu(pilot, app, "alt+h", "Help")

        assert "not now" in next(
            row
            for row in str(app.screen.query_one(MenuList).render()).split("\n")
            if "Test the servers" in row
        )

        entries = [e.command.description for e in app.screen.entries()]
        await pilot.press(
            *["down"] * entries.index("Test the servers"), "enter"
        )
        await settle(
            pilot,
            lambda: (
                not isinstance(app.screen, MenuScreen)
                and tip(app)
                == "Test the servers: mailctl needs settings first."
            ),
        )

        assert scene.seen()["methods"] == ["initialize"]

        await choose(pilot, app, "never")

        assert app.prefs.mark_read_after == "never"


# ----------------------------------------------------------------------------
async def test_a_mailctl_that_will_not_start_says_why_there(scene):
    """Whole on Account, and on the dimmed entries elsewhere where to look.
    Break: show the short words and this goes red."""
    message = "--imap-port: 'x' is not a number"
    play(
        scene,
        refuse="initialize",
        refusal_code="setting_invalid",
        refusal_message=message,
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot, lambda: bool(app.start_refusal))
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert app.why("check_connection") == (
            "not started; Account says why."
        )

        app.action_check_connection()

        assert isinstance(app.screen, MailScreen)

        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        await pilot.pause()

        assert f"mailctl couldn't start: {message}" in screen_text(app)


# ----------------------------------------------------------------------------
async def test_before_mailctl_answers_it_says_it_is_starting(scene):
    play(scene, hold="initialize")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot, lambda: "held" in scene.seen())
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        await pilot.pause()

        assert "Starting mailctl ..." in screen_text(app)
        assert app.screen.query_one("#check_connection", Button).disabled

        await pilot.press("c")
        await settle(pilot, lambda: "mailctl is still starting." in tip(app))
        scene.release()
        await settle(
            pilot,
            lambda: "user@example.com on mail" in screen_text(app),
        )

        assert not app.screen.query_one("#check_connection", Button).disabled


# ----------------------------------------------------------------------------
async def test_the_buttons_by_keyboard_and_by_mouse(scene):
    """Check 39, and the order Tab goes in."""
    play(scene, server_test=None, alerts=alerts(30))
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        order = []

        for _ in range(4):
            order.append(app.focused.id)
            await pilot.press("tab")

        # The seconds are passed over while no delay is on.
        assert order == [
            "check_connection",
            "test_servers",
            "mark-choice",
            "account-alerts",
        ]

        await pilot.click("#check_connection")
        await reach(pilot, app, ConnectionCheck)
        await settle(pilot, lambda: not app.screen.running)
        await pilot.click("#close")
        await reach(pilot, app, AccountScreen)


# ############################################################################
# When a message is marked read
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_choice_is_in_force_for_the_next_message(scene):
    """Check 29. Break: keep the choice without putting it in force and
    this goes red."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        # Leaving Mail stops its first read, and coming back does not ask
        # again (#599), so the list has to be there first.
        await ready(pilot, app)
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        await choose(pilot, app, "never")

        assert kept(app) == (
            "Never; U marks a message read. Kept for next time."
        )

        await pilot.press("1")
        await ready(pilot, app)
        await pilot.press("down")
        await on_message(pilot, app, SECOND)
        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.open_seen)
        await answered(pilot, app)

        assert marks(scene) == []

        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        await choose(pilot, app, "once")

        assert kept(app) == "At once. Kept for next time."

        # Coming back opens the message again, which marks it; Right then
        # opens the next, which marks that one too.
        await pilot.press("1")
        await settle(pilot, lambda: marks(scene) == [(SECOND, True)])
        await pilot.press("right")
        await settle(
            pilot,
            lambda: marks(scene) == [(SECOND, True), (THIRD, True)],
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
@pytest.mark.parametrize("by", ["space", "enter", "click"])
async def test_a_delay_is_chosen_and_its_seconds_typed(scene, size, by):
    """Check 30. Break: leave the focus on the choice, where a digit goes to
    a section, and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_account(pilot, app)
        choice, field = (
            screen.query_one(MarkChoice),
            screen.query_one(DelayField),
        )

        assert field.disabled

        choice.focus()
        await pilot.press("right", "right", "left")

        assert app.prefs.mark_read_after == 0

        choice._selected = 0
        await choose(pilot, app, "delay", by)
        await settle(pilot, lambda: app.focused is field)

        assert app.prefs.mark_read_after == 3

        await pilot.press("x", "1", "0", "enter")
        await settle(pilot, lambda: app.prefs.mark_read_after == 10)

        assert app.focused is field
        assert app.screen is screen
        assert kept(app) == "After 10 s. Kept for next time."
        assert state()["mark_read_after"] == 10

        await choose(pilot, app, "once")
        await choose(pilot, app, "delay")

        assert field.value == "10"


# ----------------------------------------------------------------------------
async def test_a_delay_is_in_force_after_a_restart(scene):
    """Check 31's restart; ``test_mark_read`` has the countdown itself.
    Break: leave it out of the state file and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await choose(pilot, app, "delay")
        await pilot.press("5", "tab")
        await settle(pilot, lambda: app.prefs.mark_read_after == 5)

    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await on_account(pilot, app)

        assert app.prefs.mark_read_after == 5
        assert screen.query_one(DelayField).value == "5"
        assert not screen.query_one(DelayField).disabled
        assert kept(app) == "After 5 s. Kept for next time."


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("filed", "said"), [(3, "after 3 s"), ("never", "never"), (0, "at once")]
)
async def test_the_settings_file_wins_until_it_is_saved(scene, filed, said):
    """Checks 32 and 33. Break: write the settings file as the choice is
    made, or say the file's own ``0``, and this goes red."""
    where = keep_settings(mark_read_after=filed)
    before = where.read_text(encoding="utf-8")
    play(scene)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        screen = await on_account(pilot, app)

        assert kept(app).endswith("Set in your settings file.")

        if filed != 3:
            await choose(pilot, app, "delay")

        else:
            screen.query_one(DelayField).focus()

        await settle(pilot, lambda: isinstance(app.focused, DelayField))
        await pilot.press("home", *["delete"] * 2, *"10", "enter")
        await settle(pilot, lambda: app.prefs.mark_read_after == 10)

        assert kept(app) == (
            f"For this run: after 10 s. Your settings file says {said}; "
            "to keep this choice, use View, Save settings to file."
        )
        assert screen.query_one("#account-body").max_scroll_y == 0

    assert where.read_text(encoding="utf-8") == before

    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await on_account(pilot, app)

        assert app.prefs.mark_read_after == filed

        app.account_screen.put_in_force(10)
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)
        await pilot.press("y")
        await reach(pilot, app, AccountScreen)

        assert kept(app) == "After 10 s. Set in your settings file."

    assert tomllib.loads(where.read_text(encoding="utf-8")) == {
        "mark_read_after": 10
    }


# ----------------------------------------------------------------------------
async def test_escape_puts_the_seconds_back(scene):
    """Check 34, and Escape does nothing elsewhere on Account."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await on_account(pilot, app)
        await choose(pilot, app, "delay")
        await pilot.press("7", "escape")
        await settle(
            pilot, lambda: app.focused is screen.query_one(MarkChoice)
        )

        assert screen.query_one(DelayField).value == "3"
        assert app.prefs.mark_read_after == 3
        assert app.screen is screen


# ----------------------------------------------------------------------------
async def test_half_a_number_is_never_kept(scene):
    """Check 35: the terminal losing the focus takes nothing, nor does
    going to another section by a menu. Break: take the number on every
    blur and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await on_account(pilot, app)
        await choose(pilot, app, "delay")
        await pilot.press("1")
        app.post_message(events.AppBlur())
        await settle(pilot, lambda: not app.app_focus)
        await pilot.pause()

        assert app.prefs.mark_read_after == 3

        app.post_message(events.AppFocus())
        await settle(
            pilot, lambda: app.focused is screen.query_one(DelayField)
        )
        await pilot.press("0", "enter")
        await settle(pilot, lambda: app.prefs.mark_read_after == 10)

        await pilot.press("end", "backspace")
        await app.run_action("section('mail')")
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)

        assert app.prefs.mark_read_after == 10
        assert screen.query_one(DelayField).value == "10"


# ----------------------------------------------------------------------------
async def test_a_choice_that_cannot_be_kept_is_in_force_all_the_same(
    scene, monkeypatch
):
    """Check 36, and choosing it again tries again. Break: say it was kept
    and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)

        def refused(*_args) -> None:
            raise PermissionError(13, "Permission denied")

        with monkeypatch.context() as patched:
            patched.setattr(prefs, "save_state", refused)
            await choose(pilot, app, "never")

            assert app.prefs.mark_read_after == "never"
            assert kept(app) == (
                "For this run: never. It could not be kept: Permission denied."
            )

        await pilot.press("space")
        await settle(pilot, lambda: kept(app).endswith("Kept for next time."))

        assert state()["mark_read_after"] == "never"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["enter", "tab", "click"])
@pytest.mark.parametrize("typed", ["0", "61", ""])
async def test_what_is_not_a_delay_changes_nothing(scene, typed, by):
    """Check 37. Break: clamp the number instead and this goes red."""
    play(scene, alerts=alerts(1))
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await on_account(pilot, app)
        await choose(pilot, app, "delay")
        await settle(pilot, lambda: isinstance(app.focused, DelayField))
        await pilot.press("backspace", *typed)

        if by == "click":
            await pilot.click("#account-alerts")

        else:
            await pilot.press(by)

        await settle(
            pilot,
            lambda: tip(app) == "Not changed: the delay is 1 to 60 seconds.",
        )

        assert app.prefs.mark_read_after == 3
        assert screen.query_one(DelayField).value == "3"


# ----------------------------------------------------------------------------
async def test_a_provider_that_cannot_mark_has_no_choice_to_make(scene):
    """Check 38, and the value kept is left alone. Break: show it always
    and this goes red."""
    keep_settings(mark_read_after=5)
    play(scene, capabilities={**CAPABILITIES, "mark": False})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)

        assert "Mark mail read" not in screen_text(app)
        assert app.prefs.mark_read_after == 5
        assert app.check_action("mark_when", ()) is False


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("opened", ["mail", "form"])
async def test_the_view_menu_goes_to_the_choice(scene, opened):
    play(scene)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await settle(pilot, lambda: app.filters is not None)

        if opened == "form":
            await pilot.press("2")
            await pilot.pause()
            await pilot.press("a")
            await settle(pilot, lambda: len(app.screen_stack) == 2)

        await open_menu(pilot, app, "alt+v", "View")
        entries = [e.command.description for e in app.screen.entries()]
        place = entries.index("When to mark mail read")

        assert entries[place + 1] == "Save settings to file..."

        keys(app, *["down"] * place, "enter")
        await reach(pilot, app, AccountScreen)
        await settle(pilot, lambda: isinstance(app.focused, MarkChoice))


# ----------------------------------------------------------------------------
async def test_without_colour_each_choice_and_focus_reads(scene, monkeypatch):
    """Check 40: the choice by its mark, and the focus by the sides of what
    has it."""
    monkeypatch.setenv("NO_COLOR", "1")
    play(scene)
    app: MailctlApp = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await choose(pilot, app, "never")
        text = screen_text(app)

        assert "║ ( ) At once   ( ) After a delay   (•) Never" in text

        await choose(pilot, app, "delay")
        await pilot.pause()

        assert "Seconds, 1 to 60 ║ 3" in screen_text(app)
        assert json.dumps(app.prefs.mark_read_after) == "3"
