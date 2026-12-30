"""A popup closed twice before it has gone closes once (#645): two quick
Enters in Find closed the screen under it too, which ended the app.

``pilot.press`` lets the app settle between keys, so these queue both at
once, as a terminal's quick keys arrive.
"""

import pytest
from conftest import SIZE, open_find, reach, settle
from mailctl_tui.about import AboutScreen
from mailctl_tui.checks import CheckScreen
from mailctl_tui.draftask import Question
from mailctl_tui.frame import KeyMapScreen, MenuList
from mailctl_tui.matches import MatchValue
from mailctl_tui.remove import MoveScreen
from test_menus import FOLDERS, OVERLAYS, listed, open_menu
from textual import events
from textual.command import CommandList, CommandPalette
from textual.widgets import Button, Input
from textual.widgets._select import SelectOverlay

# A menu's Enter runs an entry, and a command list's a command: each has a
# test of its own below.
POPUPS = sorted(set(OVERLAYS) - {"MenuScreen", "CommandScreen"})


# ----------------------------------------------------------------------------
def key_twice(app, key: str) -> None:
    for _ in range(2):
        app.post_message(events.Key(key, "\r" if key == "enter" else None))


# ----------------------------------------------------------------------------
def click_twice(app, x: int, y: int) -> None:
    for _ in range(2):
        for kind in (events.MouseDown, events.MouseUp):
            app.post_message(
                kind(
                    widget=app.screen,
                    x=x,
                    y=y,
                    delta_x=0,
                    delta_y=0,
                    button=1,
                    shift=False,
                    meta=False,
                    ctrl=False,
                    screen_x=x,
                    screen_y=y,
                )
            )


# ----------------------------------------------------------------------------
async def test_two_quick_enters_in_find_search_once(scene):
    """Break: let ``dismiss`` close whichever screen is on top, and this
    goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        before = len(scene.params("mail.search"))
        form = await open_find(pilot, app)
        form.query(MatchValue).first().value = "github"
        await settle(pilot, lambda: isinstance(app.focused, MatchValue))

        key_twice(app, "enter")
        await settle(pilot, lambda: not form.is_attached)
        await settle(pilot, lambda: mail.listed is form.asked)

        assert app.screen_stack == [mail]
        assert len(scene.params("mail.search")) == before + 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", POPUPS)
async def test_a_popup_closed_twice_closes_once(scene, name):
    """Each popup the TUI has, by Enter, by Escape, by each button and by
    Enter in its first field, each sent twice: Mail under it stays, and
    whoever opened it is answered once. Break: as above."""
    scene.flow(folders=FOLDERS)
    app = scene.app()
    closed = []

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen

        async def put_up(answers: list):
            popup = OVERLAYS[name](app)
            app.push_screen(popup, answers.append)
            await reach(pilot, app, type(popup))
            await pilot.pause()

            if isinstance(popup, Question):
                await settle(pilot, lambda: not popup.resting)

            return popup

        popup = await put_up([])
        # Pressed first: once the settings are saved, by Enter too, that
        # popup has no Save.
        buttons = [
            str(button.id)
            for button in popup.query("Popup > Vertical > Horizontal > Button")
            or popup.query(Button)
        ]
        await popup.dismiss()

        for way in (*buttons, "submit", "enter", "escape"):
            answers: list = []
            popup = await put_up(answers)

            for field in popup.query(Input).results(Input):
                field.value = "abc"
                break

            await pilot.pause()

            if way in ("enter", "escape"):
                key_twice(app, way)

            elif way == "submit":
                for field in popup.query(Input).results(Input):
                    for _ in range(2):
                        field.post_message(Input.Submitted(field, "abc"))

                    break

            else:
                for button in popup.query(f"#{way}").results(Button):
                    for _ in range(2):
                        button.post_message(Button.Pressed(button))

            await pilot.pause()

            if popup.is_active:
                # Not a way out of this one.
                assert answers == []

                await popup.dismiss()

            else:
                await settle(pilot, lambda popup=popup: not popup.is_attached)

                assert len(answers) == 1, way

                closed.append(way)

            assert app.screen_stack == [mail], way

    assert "escape" in closed
    # A check's own button runs it again, in the same popup (#527).
    stays = {"again"} if isinstance(popup, CheckScreen) else set()

    assert set(buttons) - stays <= set(closed)
    assert not stays & set(closed)


# ----------------------------------------------------------------------------
async def test_two_quick_escapes_from_the_folders_to_move_to(scene):
    """The list open over the popup closes it, not the popup's own key."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        popup = OVERLAYS["MoveScreen"](app)
        app.push_screen(popup)
        await reach(pilot, app, MoveScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))

        key_twice(app, "escape")
        await settle(pilot, lambda: not popup.is_attached)

        assert app.screen_stack == [mail]


# ----------------------------------------------------------------------------
async def test_two_quick_enters_in_the_command_list_run_it_once(scene):
    """Break: open Textual's own list, or let its handler run the command
    again, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandPalette)
        palette = app.screen
        await pilot.press(*"about")
        found = palette.query_one(CommandList)
        await settle(
            pilot,
            lambda: found.option_count == 1 and found.highlighted == 0,
        )

        key_twice(app, "enter")
        await reach(pilot, app, AboutScreen)
        await settle(pilot, lambda: not palette.is_attached)
        await pilot.pause()

        assert app.screen_stack == [mail, app.screen]


# ----------------------------------------------------------------------------
async def test_a_double_click_on_a_menu_entry_runs_it_once(scene):
    """Break: run the entry from a menu already closed, and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        await open_menu(pilot, app, "alt+h", "Help")
        menu = app.screen
        listing = menu.query_one(MenuList).region

        assert menu.entries()[0].command.action == "keys"

        click_twice(app, listing.x + 3, listing.y + 1)
        await reach(pilot, app, KeyMapScreen)
        await settle(pilot, lambda: not menu.is_attached)
        await pilot.pause()

        assert app.screen_stack == [mail, app.screen]


# ----------------------------------------------------------------------------
async def test_a_double_click_outside_a_menu_closes_only_the_menu(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        await open_menu(pilot, app, "alt+h", "Help")
        menu = app.screen

        click_twice(app, 2, 30)
        await settle(pilot, lambda: not menu.is_attached)

        assert app.screen_stack == [mail]
