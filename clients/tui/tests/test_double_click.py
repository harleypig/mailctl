"""What a double click does on a filter, a message and a folder, each by
a setting of its own (#584): ``double_click_filter`` and
``double_click_message`` on by default, ``double_click_folder`` off. A
double click where its setting is off does no more than its first click
did, and a single click means what it always has.

Against the stub API with Textual's Pilot, whose ``double_click`` sends a
click with a chain of two, as a terminal's two quick clicks are.
"""

import pytest
from conftest import LISTING, keep_settings, reach, settle
from mailctl_tui import prefs
from mailctl_tui.filterview import FilterText
from mailctl_tui.screens import AddScreen, MailScreen, MessageList, Reader
from mailctl_tui.sections import FilterList, FiltersScreen
from mailctl_tui.tree import FolderTree
from test_form import EDITABLE, open_edit
from test_tree import folders, ready

SMALL = (80, 24)
WIDE = (120, 40)


# ----------------------------------------------------------------------------
def test_the_settings_default_as_asked():
    """Filter and message on, folder off. Break: flip a default and this
    goes red."""
    assert prefs.Prefs().double_click_filter is True
    assert prefs.Prefs().double_click_message is True
    assert prefs.Prefs().double_click_folder is False


# ----------------------------------------------------------------------------
async def filters_shown(pilot, app) -> FiltersScreen:
    await open_edit(pilot, app, down=0)
    await reach(pilot, app, AddScreen)
    await pilot.press("escape")
    await reach(pilot, app, FiltersScreen)
    await pilot.pause(0.1)

    return app.screen


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("on", [True, False])
async def test_a_double_click_on_a_filter_edits_it(scene, on):
    """On, a double click on a filter opens it in the form, as e does;
    off, it does what one click did. Break: drop the chained click, or
    ignore the setting, and this goes red."""
    if not on:
        keep_settings(double_click_filter=False)

    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await filters_shown(pilot, app)
        table = screen.query_one(FilterList)
        table.focus()
        await pilot.pause()

        # One click on another filter only moves to it.
        await pilot.click(FilterList, offset=(6, 2))
        await pilot.pause(0.1)

        assert table.cursor_row == 1
        assert app.screen is screen

        await pilot.double_click(FilterList, offset=(6, 1))
        await pilot.pause(0.2)

        if on:
            await reach(pilot, app, AddScreen)

            assert app.screen.editing == "all-lists"

        else:
            assert app.screen is screen
            assert table.cursor_row == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("on", [True, False])
async def test_a_double_click_on_a_message_opens_it(scene, on):
    """On, a double click on a message goes into it, as Enter does; off,
    it only moves to it, as one click on it did. Break: drop the chained
    click, or ignore the setting, and this goes red."""
    if not on:
        keep_settings(double_click_message=False)

    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        mail = await ready(pilot, app)
        table = mail.query_one(MessageList)
        table.focus()
        await pilot.pause()

        await pilot.double_click(MessageList, offset=(8, 2))
        await pilot.pause(0.2)

        assert table.cursor_row == 1

        if on:
            await settle(pilot, lambda: app.focused is mail.query_one(Reader))

        else:
            assert app.focused is table


# ----------------------------------------------------------------------------
async def one_click(scene, widget, place, size) -> tuple:
    """Where one click on ``widget`` at ``place`` leaves the cursor and
    the focus, on Mail's list or Filters'."""
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        if widget is MessageList:
            screen = await ready(pilot, app)

        else:
            screen = await filters_shown(pilot, app)

        table = screen.query_one(widget)
        table.focus()
        await pilot.pause()
        await pilot.click(widget, offset=place)
        await pilot.pause(0.3)

        return table.cursor_row, getattr(app.focused, "id", None), app.screen

    raise AssertionError("never ran")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("widget", "setting", "size"),
    [
        (MessageList, "double_click_message", WIDE),
        (FilterList, "double_click_filter", SMALL),
    ],
)
async def test_one_click_means_the_same_either_way(
    scene, widget, setting, size
):
    """A single click on a row does the same with its double click's
    setting on or off. Break: act on the setting for a click of one and
    this goes red."""
    scene.flow(folders=folders("INBOX"), filters=EDITABLE)
    on = await one_click(scene, widget, (8, 2), size)
    keep_settings(**{setting: False})
    off = await one_click(scene, widget, (8, 2), size)

    assert on[:2] == off[:2]
    assert on[0] == 1
    assert type(on[2]) is type(off[2])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("widget", "size"), [(MessageList, WIDE), (FilterList, SMALL)]
)
async def test_one_click_focuses_the_list_and_shows_the_row(
    scene, widget, size
):
    """The operator, 2026-12-21: a single click focuses the list and shows
    the row clicked in the pane, and opens nothing; a click on the row
    already highlighted, nothing more. Break: let the table's own click
    handler run a second time after the list's, which opens the row it
    has just moved to, and this goes red."""
    scene.flow(folders=folders("INBOX"), filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        if widget is MessageList:
            screen = await ready(pilot, app)
            pane = screen.query_one(Reader)

        else:
            screen = await filters_shown(pilot, app)
            pane = screen.query_one(FilterText)

        table = screen.query_one(widget)
        pane.focus()
        await pilot.pause()

        await pilot.click(widget, offset=(8, 2))
        await pilot.pause(0.3)

        assert table.cursor_row == 1
        assert app.focused is table
        assert app.screen is screen

        if isinstance(screen, MailScreen):
            mail = screen
            await settle(pilot, lambda: mail.shown == mail.highlighted_key())

        else:
            assert isinstance(screen, FiltersScreen)
            assert screen.shown == screen.names[1]

        await pilot.click(widget, offset=(30, 2))
        await pilot.pause(0.3)

        assert table.cursor_row == 1
        assert app.focused is table
        assert app.screen is screen


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("on", [True, False])
async def test_a_double_click_on_a_folder_holding_folders(scene, on):
    """Off, the default, a double click on a folder holding folders reads
    it once, as one click does, and leaves it open or closed; on, it
    opens or closes it too. Break: let the second click read the folder
    again, or ignore the setting, and this goes red."""
    if on:
        keep_settings(double_click_folder=True)

    # The answer names the folder asked for: naming one inside it, it would
    # open the folder again whenever it came after the second click.
    scene.flow(
        folders=folders("INBOX", "INBOX.Lists", "Archive"),
        listing={**LISTING, "folder": "INBOX"},
    )
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        mail = await ready(pilot, app)
        tree = mail.query_one(FolderTree)
        was = "INBOX" in tree.open
        before = len(scene.params("mail.search"))

        await pilot.double_click(FolderTree, offset=(4, 0))
        await settle(pilot, lambda: not mail.busy)
        await pilot.pause(0.2)

        searched = scene.params("mail.search")[before:]

        assert [params.get("folder") for params in searched] == ["INBOX"]
        assert ("INBOX" in tree.open) is (was is not on)


# ----------------------------------------------------------------------------
def test_a_setting_that_is_not_true_or_false_is_refused():
    """Read from the settings file as the others are: one that is not true
    or false keeps its default and is named. Break: take any truthy value
    and this goes red."""
    keep_settings(double_click_folder="yes", double_click_message=False)
    read = prefs.load(prefs.path(), prefs.state_path())

    assert read.double_click_folder is False
    assert read.double_click_message is False
    assert "double_click_folder" in read.note
    assert "true or false" in read.note
