"""The band at the bottom of every framed screen, of #584's second layer,
against the stub API: a drawn line, then the tip row, then the status
line; and the tip row's turns, a notification clearing, a blank turn,
then one whole tip at a time.

Textual has no clock a test can move, so the tests shorten
``tips.TIP_SECONDS`` before the app is built; one plain check pins its
real value.
"""

import asyncio

import pytest
from conftest import CAPABILITIES, name_it, reach, settle
from mailctl_tui import tips
from mailctl_tui.account import AccountScreen
from mailctl_tui.client import ApiError
from mailctl_tui.frame import KeyMapScreen, MenuScreen
from mailctl_tui.offer import MAIL
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.tips import TIPS, fits
from test_filter_view import five, on_filters
from test_flow import open_form

SMALL = (80, 24)
WIDE = (120, 40)

FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [{"name": "INBOX", "subscribed": True}],
}

ALERT = {"kind": "alert", "channel": "mail", "text": "Quota at 90%"}


# ----------------------------------------------------------------------------
def drawn(app) -> list[str]:
    return [
        "".join(segment.text for segment in strip)
        for strip in app.screen._compositor.render_strips()
    ]


# ----------------------------------------------------------------------------
@pytest.fixture
def quick(monkeypatch):
    """A turn of the tip row a test can wait out."""
    monkeypatch.setattr(tips, "TIP_SECONDS", 0.4)


# ----------------------------------------------------------------------------
async def listed(pilot, app) -> MailScreen:
    await reach(pilot, app, MailScreen)
    await settle(pilot, lambda: bool(app.screen.listing))

    return app.screen


# ############################################################################
# The band
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_turn_is_fifteen_seconds():
    """The tests below shorten it; this holds the real value."""
    assert tips.TIP_SECONDS == 15.0


# ----------------------------------------------------------------------------
async def test_the_band_on_mail_at_80x24(scene):
    """Check 20: row 22 a line of 80, the tip row and the status line
    under it; the message pays the row, the list keeps 8. Break: tint the
    row rather than draw it, or take the row from the list, and this
    goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await listed(pilot, app)
        lines = drawn(app)

        assert lines[21] == "─" * 80
        assert mail.query_one("Notice").region.y == 22
        assert mail.query_one("#status-line").region.y == 23
        assert mail.query_one("#list-pane").region.height == 8
        assert mail.query_one("#reader-pane").region.height == 11


# ----------------------------------------------------------------------------
async def test_the_band_on_every_section_and_the_form(scene):
    """Check 21. Break: draw the line on Mail alone and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)

        for key, screen in (
            ("2", FiltersScreen),
            ("3", AccountScreen),
        ):
            await pilot.press(key)
            await reach(pilot, app, screen)
            await pilot.pause()

            assert drawn(app)[21] == "─" * 80, screen.__name__

        await pilot.press("1")
        await open_form(pilot, app)
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)
        await pilot.pause()

        assert drawn(app)[21] == "─" * 80


# ############################################################################
# The tip row
# ############################################################################


# ----------------------------------------------------------------------------
def test_every_tip_fits_80_columns_and_names_a_bound_key():
    """A tip too long for 80 columns would never be shown there, which
    looks like working; a tip naming a key no command has would lie."""
    for tip in TIPS:
        assert fits(tip.text(), 80), tip.text()
        assert tip.text().startswith("Tip: ")
        assert "None" not in tip.text()


# ----------------------------------------------------------------------------
async def test_a_notification_clears_then_a_blank_turn_then_a_tip(
    scene, quick
):
    """Check 22. Break: keep a notification until the next one, as the
    first layer did, or skip the blank turn, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        app.record('Saved on the mail server: filter "github".')

        assert app.notice.endswith(
            'Saved on the mail server: filter "github".'
        )
        assert not app.notice_is_tip

        await settle(pilot, lambda: app.notice == "")

        assert app.row_state == "blank"

        await settle(pilot, lambda: app.notice.startswith("Tip: "))

        assert app.screen.query_one("Notice").has_class("-tip")


# ----------------------------------------------------------------------------
async def test_a_newer_notification_starts_the_clock_again(scene, monkeypatch):
    """Check 23. Break: leave the first notification's timer running and
    it clears the second early."""
    monkeypatch.setattr(tips, "TIP_SECONDS", 1.0)
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        app.record("first")
        await pilot.pause(0.6)
        app.record("second")
        await pilot.pause(0.6)

        assert app.notice.endswith("second")

        await settle(pilot, lambda: app.notice == "")


# ----------------------------------------------------------------------------
async def test_tips_turn_one_whole_tip_at_a_time(scene):
    """Check 24: a whole round, each one tip from the list, in order, and
    never two joined."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await settle(pilot, lambda: app.filters is not None)
        texts = [tip.text() for tip in TIPS]
        seen = []

        for _ in TIPS:
            app.action_show_tip()
            seen.append(app.notice)

        for words in seen:
            assert words in texts
            assert words.count("Tip:") == 1
            assert fits(words, 80)

        assert sorted(seen) == sorted(texts)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("over", [False, True], ids=["", "under a popup"])
async def test_no_tip_names_a_key_that_does_something_else_here(scene, over):
    """A round in Filters, where ``t``, ``a``, ``u``, ``m`` and Delete are
    not Mail's (#521); in Mail each is shown. Break: show every tip in every
    section, or judge it by the popup on top."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()
    wrong = {
        tip.text()
        for tip in TIPS
        for screen, action in tip.keys
        if (screen, action)
        in {(MAIL, a) for a in ("tree", "add_like", "delete", "source")}
    }

    assert len(wrong) == 4

    def a_round() -> set[str]:
        seen = set()

        for _ in range(len(TIPS) * 2):
            app.action_show_tip()
            seen.add(app.notice)

        return seen

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters is not None)

        assert wrong <= a_round()

        await on_filters(pilot, app)

        if over:
            await pilot.press("question_mark")
            await reach(pilot, app, KeyMapScreen)

        seen = a_round()

        assert not seen & wrong
        # Its own keys, and one of Mail's that it does not use.
        assert any("In Filters, x applies" in each for each in seen)
        assert any("deletes every message listed" in each for each in seen)


# ----------------------------------------------------------------------------
async def test_a_tip_wrong_in_the_next_section_goes_with_the_key(scene):
    """Break: leave Mail's tip on the row until its time is up."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters is not None)
        app.next_tip = next(
            i
            for i, tip in enumerate(TIPS)
            if "hides the folder tree" in tip.words
        )
        app.reminders = []
        app.action_show_tip()

        assert "hides the folder tree" in app.notice

        await on_filters(pilot, app)

        assert "hides the folder tree" not in app.notice
        assert app.notice.startswith("Tip:")


# ----------------------------------------------------------------------------
async def test_a_tip_too_wide_for_the_row_is_skipped(scene):
    """Check 25: at 60 columns a tip of more than 58 characters is never
    shown, and the next that fits takes its turn. Break: cut the tip to
    the row and this goes red."""
    long = [tip.text() for tip in TIPS if not fits(tip.text(), 60)]

    assert long, "no tip is too wide for 60 columns: the check reads nothing"

    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=(60, 24)) as pilot:
        await listed(pilot, app)
        seen = []

        for _ in range(len(TIPS) * 2):
            app.action_show_tip()
            seen.append(app.notice)

        assert seen and all(words and fits(words, 60) for words in seen)
        assert not set(seen) & set(long)


# ----------------------------------------------------------------------------
async def test_a_resize_replaces_a_tip_that_no_longer_fits(scene):
    """Break: leave the tip to be cut by the narrower row."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await listed(pilot, app)
        long = next(
            i for i, tip in enumerate(TIPS) if not fits(tip.text(), 60)
        )
        app.next_tip = long
        app.action_show_tip()

        assert app.notice == TIPS[long].text()

        await pilot.resize_terminal(60, 24)
        await pilot.pause()

        assert app.notice and fits(app.notice, 60)


# ----------------------------------------------------------------------------
async def test_an_alert_cleared_comes_back_round(scene, quick):
    """Check 26: an alert on the status line, and once its time is up,
    named again on the tip row. Break: start the tips again without the
    reminder and the alert is gone for good."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        app.on_api_notification("server.alert", {"document": {"alert": ALERT}})

        assert "Quota at 90%" in app.message
        assert "Quota at 90%" not in app.notice

        await settle(pilot, lambda: app.message == "")
        await settle(pilot, lambda: "alert" in app.notice)

        assert app.notice == (
            "1 server alert this session; 3 shows them under Account."
        )

        await pilot.press("3")
        await reach(pilot, app, AccountScreen)

        assert "Quota at 90%" in "\n".join(drawn(app))


# ----------------------------------------------------------------------------
async def test_help_show_a_tip_shows_the_next_at_once(scene):
    """Check 28, but for the next run, which needs the state file. Break:
    leave the entry out of Help and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        before = app.next_tip
        app.record("something happened")
        await pilot.press("alt+h")
        await reach(pilot, app, MenuScreen)
        listing = str(app.screen.query_one("MenuList").render()).splitlines()
        index = next(
            i for i, line in enumerate(listing) if "Show a tip" in line
        )
        await pilot.press(*["down"] * index, "enter")
        await settle(pilot, lambda: app.notice.startswith("Tip: "))

        assert app.notice == TIPS[before].text()


# ----------------------------------------------------------------------------
async def test_a_wait_leaves_the_tip_row_alone(scene):
    """Check 29: a wait shows on the status line, not here."""
    scene.flow(folders=FOLDERS, hold="mail.search")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)
        mail = app.screen
        shown = app.notice
        await settle(pilot, lambda: mail.wait is not None)
        await pilot.pause(1.5)

        assert app.notice == shown
        assert "Esc" in str(mail.query_one("#status").render())


# ----------------------------------------------------------------------------
def rows(app) -> tuple[str, str]:
    """The tip row and the status line, as drawn."""
    lines = drawn(app)

    return lines[-2].strip(), lines[-1].strip()


# ----------------------------------------------------------------------------
async def test_each_kind_of_message_is_on_its_row(scene):
    """The tip row says what the user must see, a tip only while nothing
    does; the status line, what the app and the server are doing, and
    Mail's place while nothing is (#584). Break: put a note or a prompt
    back on the status line, an alert on the tip row, or leave the tip
    showing under a note, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        mail = await listed(pilot, app)
        app.screen.user_acted()
        await pilot.pause()
        tip, place = rows(app)

        assert tip.startswith("Tip: ")
        assert place.startswith("INBOX")

        # A note, and one needing attention: the tip row, until a key.
        for attention in (False, True):
            mail.show_status("Not saved.", attention=attention)
            await pilot.pause()

            assert rows(app) == ("Not saved.", place)
            assert mail.query_one("Notice").has_class(
                "-attention" if attention else "-note"
            )

            await pilot.press("ctrl+underscore")
            await pilot.pause()

            assert rows(app) == (tip, place)

        # A note of what was just done, from the app.
        app.record("Saved it.")
        await pilot.pause()

        assert rows(app)[0].endswith("Saved it.")
        assert rows(app)[1] == place

        # The screen's own prompt, while it stands, in place of the tip.
        app.notice_is_tip, app.notice = True, tip
        mail.show_prompt("Enter finds the mail there; Esc goes back.")
        await pilot.pause()

        assert rows(app) == (
            "Enter finds the mail there; Esc goes back.",
            place,
        )

        mail.show_prompt("")
        await pilot.pause()

        assert rows(app) == (tip, place)

        # The server's message, and a wait: the status line.
        app.show_message("Alert from the mail server: Quota at 90%")
        await pilot.pause()

        assert rows(app) == (
            tip,
            f"{place}  Alert from the mail server: Quota at 90%",
        )

        mail.show_retrying("Connecting again, try 2 of 3 ...")
        await pilot.pause()

        assert rows(app)[1].endswith("Connecting again, try 2 of 3 ...")
        assert rows(app)[0] == tip


# ############################################################################
# Closing
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_turn_once_the_screens_are_gone_does_nothing(scene):
    """A turn that comes due while the app closes finds no screen (#696).
    The test calls ``row_turn`` itself once the screens are gone, rather
    than timing a turn to land then.
    Break: let ``row_turn`` show a tip then, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)

    assert app.screen_stack == []

    shown, timer = app.notice, app.row_timer
    app.row_state = "tip"
    app.row_turn()

    assert app.notice == shown
    assert app.row_timer is timer, "the row was given another turn"


# ----------------------------------------------------------------------------
async def test_quitting_stops_the_timers_first(scene, monkeypatch):
    """The row's timer and the status line's are stopped before the wait
    for the API to end (#696). Break: leave either running and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()
    left = []

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        app.show_message("Connected.")

        assert app.row_timer is not None and app.message_timer is not None

        close = app.client.close

        async def closing() -> None:
            left.append((app.row_timer, app.message_timer))
            await close()

        monkeypatch.setattr(app.client, "close", closing)
        await pilot.press("ctrl+q")

    assert left[0] == (None, None)
    assert app.return_code == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refused", [False, True], ids=["answered", "refused"])
async def test_the_start_answered_once_the_screens_are_gone(
    scene, monkeypatch, refused
):
    """mailctl answers the start after the last screen has gone, and the
    app still ends without an error (#696). The test holds the
    answer until Textual has closed the screens, rather than relying on
    timing. Break: let the start go on with the answer and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()
    request, close_all = app.client.request, app._close_all
    asked, screens_gone = asyncio.Event(), asyncio.Event()

    async def late(method, *args, **kwargs):
        if method != "initialize":
            return await request(method, *args, **kwargs)

        asked.set()
        await screens_gone.wait()

        if refused:
            raise ApiError(1, "Not now.")

        return {"capabilities": CAPABILITIES}

    async def closing() -> None:
        starting = [w for w in app.workers if w.group == "start"]
        await close_all()

        assert starting and app.screen_stack == []

        screens_gone.set()

        async with asyncio.timeout(10):
            while not all(worker.is_finished for worker in starting):
                await asyncio.sleep(0.01)

    monkeypatch.setattr(app.client, "request", late)
    monkeypatch.setattr(app, "_close_all", closing)

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)
        await settle(pilot, asked.is_set)

    assert not app.died
