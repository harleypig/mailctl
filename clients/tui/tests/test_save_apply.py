"""Saving a filter where the user can see it, and applying a filter to
the mail already delivered (#584, #524), against the stub API.

Each test drives the real app with Pilot over the stub, and reads the
screen as drawn, or what the stub was sent.
"""

from conftest import reach, settle
from mailctl_tui.frame import MenuScreen
from mailctl_tui.screens import AddScreen
from test_flow import open_form
from test_menus import entries, open_menu, screen_text
from textual.command import CommandPalette
from textual.containers import VerticalScroll

SMALL = (80, 24)


# ############################################################################
# Saving is obvious
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_save_row_stays_on_screen_while_the_form_scrolls(scene):
    """At 80x24 the way to save is on screen with the cursor in the first
    field and with the form scrolled to its end. Break: put the row back
    inside the scrolling form and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        app.screen.query_one("#name").focus()
        await pilot.pause()
        top = screen_text(app)

        form = app.screen.query_one(VerticalScroll)
        form.scroll_end(animate=False)
        await pilot.pause()
        bottom = screen_text(app)

        assert form.max_scroll_y > 0

    # Above the notice line and the status line.
    for text in (top, bottom):
        row = text.splitlines()[-3]

        assert "Save filter  Ctrl+S" in row
        assert "Cancel  Esc" in row
        assert "Not saved yet." in row


# ----------------------------------------------------------------------------
async def test_the_save_command_is_named_for_what_it_does(scene):
    """The New filter menu and the command list name it Save filter...,
    with Ctrl+S, and nothing reads "Show what would change". Break: keep
    the old name in offer.COMMANDS and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        await open_menu(pilot, app, "alt+n", "New filter")
        menu = "\n".join(entries(app))

        assert "Save filter..." in menu
        assert "Ctrl+S" in menu
        assert "Show what would change" not in menu

        await pilot.press("escape")
        await settle(pilot, lambda: isinstance(app.screen, AddScreen))
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandPalette)
        await pilot.press(*"Save filter")
        await settle(pilot, lambda: "Save filter..." in screen_text(app))

        assert "Show what would change" not in screen_text(app)
        assert not isinstance(app.screen, MenuScreen)
