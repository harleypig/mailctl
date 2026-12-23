"""A new folder inside an existing one, from the filter form's Move it to
(#634): the acceptance checks of the design on the issue, by number,
against the stub."""

import pytest
from conftest import name_it, reach, settle
from mailctl_tui.find import FindScreen
from mailctl_tui.matches import (
    DIVIDER,
    NEW_FOLDER,
    NEW_SUBFOLDER,
    FolderSelect,
    SearchFolder,
)
from mailctl_tui.popup import ResetScreen
from mailctl_tui.remove import MoveFolder, MoveScreen
from mailctl_tui.screens import AddScreen, FormField
from mailctl_tui.subfolder import (
    ParentFolder,
    SubfolderName,
    SubfolderScreen,
    parent_for,
    parents,
)
from mailctl_tui.tree import folder_groups
from test_folder_choice import back, cell, chooser, filled, to_list, type_new
from test_folder_choice import saved_actions as saved
from test_form import open_scratch
from textual.widgets import Static
from textual.widgets._select import SelectOverlay

SMALL = (80, 24)
NARROW = (60, 20)
READY = '"Finances.HSA": created when the filter is saved.'


# ----------------------------------------------------------------------------
def account(*names: str, delimiter: str | None = ".") -> dict:
    """``folder.list``'s document; the inbox and the trash are the
    server's."""
    listed = ("INBOX", "Trash", *names)

    return {
        "version": 2,
        "delimiter": delimiter,
        "prefix": "",
        "folders": [
            {
                "name": name,
                "subscribed": True,
                "role": "trash" if name == "Trash" else None,
            }
            for name in listed
        ],
    }


FOLDERS = account("Finances", "Finances.Amazon", "Lists")


# ----------------------------------------------------------------------------
async def open_form(pilot, app, folder: str = "") -> FolderSelect:
    """A new filter's form, ready to save, ``folder`` chosen."""
    await open_scratch(pilot, app)
    await filled(pilot, app)
    select = await chooser(pilot, app)

    if folder:
        select.value = folder
        await pilot.pause(0.1)

    return select


# ----------------------------------------------------------------------------
async def ask(pilot, app) -> SubfolderScreen:
    """New subfolder... chosen by keys."""
    (await chooser(pilot, app)).focus()
    await pilot.press("enter")
    await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
    await pilot.press(*"new", "space", "s", "enter")
    await reach(pilot, app, SubfolderScreen)
    await pilot.pause(0.1)

    return app.screen


# ----------------------------------------------------------------------------
def says(app) -> tuple[str, bool]:
    """The line under the fields, and whether it is a warning."""
    line = app.screen.query_one("#subfolder-says", Static)

    return str(line.render()), line.has_class("-warning")


# ----------------------------------------------------------------------------
def create(app) -> bool:
    return app.screen.query_one("#create_folder").value


# ----------------------------------------------------------------------------
async def test_the_entry_follows_new_folder(scene):
    """1. Break: put it before New folder..., or after the divider."""
    scene.flow(folders=FOLDERS)

    for size in (SMALL, NARROW):
        app = scene.app()

        async with app.run_test(size=size) as pilot:
            select = await open_form(pilot, app)
            keys = [key for key, _, _ in select.entries]
            at = keys.index(NEW_FOLDER)

            assert keys[at + 1 : at + 3] == [NEW_SUBFOLDER, DIVIDER]

            select.scroll_visible(animate=False)
            select.focus()
            await pilot.press("enter")
            await pilot.pause(0.2)
            overlay = select.query_one(SelectOverlay)

            # One row an entry.
            assert overlay.virtual_size.height == len(keys)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("delimiter", [None, ""])
async def test_no_entry_without_a_separator(scene, delimiter):
    """2. Break: offer it whatever the separator."""
    scene.flow(folders=account("Lists", delimiter=delimiter))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await open_form(pilot, app)
        keys = [key for key, _, _ in select.entries]

        assert NEW_FOLDER in keys
        assert NEW_SUBFOLDER not in keys


# ----------------------------------------------------------------------------
async def test_no_entry_without_a_folder(scene):
    """2. Break: offer it with nothing to put a folder under."""
    scene.flow(folders={**FOLDERS, "folders": []})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await open_form(pilot, app)

        assert NEW_SUBFOLDER not in [key for key, _, _ in select.entries]


# ----------------------------------------------------------------------------
async def test_no_entry_where_a_folder_is_only_chosen(scene):
    """2. The search form's list, and the move popup's. Break: put the
    entry in ``grouped``, which every list is made from."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        app.push_screen(FindScreen({}, folder_groups(app.folders)))
        await reach(pilot, app, FindScreen)
        listed = app.screen.query_one(SearchFolder).entries

        assert "Finances" in [key for key, _, _ in listed]
        assert NEW_SUBFOLDER not in [key for key, _, _ in listed]

        app.push_screen(
            MoveScreen({}, "INBOX", (["INBOX", "Trash"], ["Lists"]))
        )
        await reach(pilot, app, MoveScreen)
        listed = app.screen.query_one(MoveFolder).entries

        assert [key for key, _, _ in listed] == ["Trash", DIVIDER, "Lists"]


# ----------------------------------------------------------------------------
async def test_the_folders_read_late_bring_the_entry(scene):
    """The form opened before the folders were read. Break: leave the
    document out when they arrive."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        app.folders = None
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)

        assert app.screen.parent_folder == "Finances"


# ----------------------------------------------------------------------------
async def test_typing_finds_the_entry(scene):
    """3."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await open_form(pilot, app)
        select.focus()
        await pilot.press("enter")
        await pilot.pause(0.1)
        await pilot.press(*"new", "space", "s")
        overlay = select.query_one(SelectOverlay)

        assert select.entries[overlay.highlighted or 0][0] == NEW_SUBFOLDER


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("delimiter", [".", "/"])
async def test_a_subfolder_is_named_and_sent(scene, delimiter):
    """4, 5, 9 and 14. Break: join with a fixed separator, or leave the
    create tick alone, or let Enter in the name reach the form."""
    whole = f"Finances{delimiter}HSA"
    scene.flow(
        folders=account(
            "Finances", f"Finances{delimiter}Amazon", delimiter=delimiter
        )
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")

        assert not create(app)

        await ask(pilot, app)

        assert isinstance(app.focused, SubfolderName)

        await pilot.press(*"HSA")
        await pilot.pause(0.1)

        assert says(app) == (
            f'"{whole}": created when the filter is saved.',
            False,
        )

        await pilot.press("enter")
        await reach(pilot, app, AddScreen)
        await settle(pilot, lambda: isinstance(cell(app), FormField))
        await pilot.pause(0.2)

        assert cell(app).value == whole
        assert cell(app).has_focus
        assert back(app).display
        assert create(app)
        assert scene.params("filter.add.plan") == []

        actions = await saved(pilot, app, scene)

        assert actions["move_to"] == whole
        assert scene.params("filter.add.plan")[-1]["create_folder"] is True


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("chosen", "offered"),
    [
        ("Finances", "Finances"),
        ("Finances.Amazon", "Finances"),
        ("Lists", "Lists"),
        ("", ""),
    ],
)
async def test_the_parent_offered(scene, chosen, offered):
    """6. Break: offer the folder chosen, whatever it is."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, chosen)
        await ask(pilot, app)
        parent = app.screen.query_one(ParentFolder)

        assert app.screen.parent_folder == offered
        assert parent.value == (offered or ParentFolder.NULL)

        await settle(pilot, lambda: parent.expanded is not bool(offered))

        assert isinstance(
            app.focused, SubfolderName if offered else SelectOverlay
        )


# ----------------------------------------------------------------------------
def test_top_level_is_as_the_tree_shows_it():
    """6. Folders kept inside the inbox are at the tree's top level.
    Break: split the name by hand."""
    document = {
        **account("INBOX.work", "INBOX.work.a"),
        "prefix": "INBOX.",
    }

    assert parent_for(account("INBOX.work"), "INBOX.work") == "INBOX"
    assert parent_for(document, "INBOX.work.a") == "INBOX.work"
    assert (
        parent_for({**account("INBOX.x"), "prefix": "INBOX."}, "INBOX.x")
        == "INBOX.x"
    )


# ----------------------------------------------------------------------------
def test_a_folder_only_part_of_a_longer_name_can_be_the_parent():
    """7. Break: offer only what the server lists."""
    assert parents(account("Clients.a", "Zeta")) == (
        ["INBOX", "Trash"],
        ["Clients", "Clients.a", "Zeta"],
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("letter", "folder"), [("l", "Lists"), ("f", "Finances")]
)
async def test_choosing_a_parent_goes_to_the_name(scene, letter, folder):
    """8. Finances is the one already chosen. Break: go on
    ``Select.Changed``, which is not sent for it."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        await pilot.press("shift+tab", "enter")
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press(letter, "enter")
        await settle(pilot, lambda: isinstance(app.focused, SubfolderName))

        assert app.screen.parent_folder == folder


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("ticked", [False, True])
async def test_a_folder_already_there_is_chosen(scene, ticked):
    """10. Break: type it as a new one, or tick create."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        app.screen.query_one("#create_folder").value = ticked
        await ask(pilot, app)
        await pilot.press(*"Amazon")
        await pilot.pause(0.1)

        assert says(app) == (
            '"Finances.Amazon" is already there. The filter will use it.',
            False,
        )

        await pilot.press("enter")
        await reach(pilot, app, AddScreen)
        await pilot.pause(0.2)

        assert isinstance(cell(app), FolderSelect)
        assert cell(app).value == "Finances.Amazon"
        assert create(app) is ticked


# ----------------------------------------------------------------------------
async def test_a_name_unlike_only_in_capitals_is_warned_of(scene):
    """11. Break: compare the names in any case, and choose the other."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        await pilot.press(*"amazon")
        await pilot.pause(0.1)

        assert says(app) == (
            '"Finances.Amazon" is already there. Capitals count, so the '
            "name you typed makes a second folder.",
            True,
        )

        await pilot.press("enter")
        await reach(pilot, app, AddScreen)
        await settle(pilot, lambda: isinstance(cell(app), FormField))

        assert cell(app).value == "Finances.amazon"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("typed", [[], ["space", "space"]])
async def test_an_empty_name_is_refused(scene, typed):
    """12. A hint until it is tried. Break: accept the parent alone."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        await pilot.press(*typed)
        await pilot.pause(0.1)

        assert says(app) == ("Give the new folder a name.", False)

        await pilot.press("tab", "tab", "enter")
        await pilot.pause(0.2)

        assert isinstance(app.screen, SubfolderScreen)
        assert says(app) == ("Give the new folder a name.", True)
        assert isinstance(app.focused, SubfolderName)


# ----------------------------------------------------------------------------
async def test_no_parent_is_refused(scene):
    """12. Break: accept a name with no parent."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        await ask(pilot, app)
        await pilot.press("escape", "tab", *"HSA")
        await pilot.pause(0.1)

        assert says(app) == ("Choose the folder to put it under.", False)

        await pilot.press("enter")
        await pilot.pause(0.2)

        assert isinstance(app.screen, SubfolderScreen)
        assert says(app) == ("Choose the folder to put it under.", True)
        assert isinstance(app.focused, ParentFolder)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("delimiter", "typed", "words"),
    [
        (
            ".",
            "Amazon.com",
            'The name can\'t contain "." or "/": they separate one folder '
            "from the next.",
        ),
        (
            ".",
            "a/b",
            'The name can\'t contain "." or "/": they separate one folder '
            "from the next.",
        ),
        (
            "/",
            "a/b",
            'The name can\'t contain "/": it separates one folder from the '
            "next.",
        ),
    ],
)
async def test_a_separator_is_refused(scene, delimiter, typed, words):
    """13. Said as it is typed, and the text kept. Break: look for the
    server's own separator alone."""
    scene.flow(folders=account("Finances", delimiter=delimiter))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        await pilot.press(*typed)
        await pilot.pause(0.1)

        assert says(app) == (words, True)

        await pilot.press("enter")
        await pilot.pause(0.2)

        assert isinstance(app.screen, SubfolderScreen)
        assert says(app) == (words, True)
        assert app.screen.query_one(SubfolderName).value == typed


# ----------------------------------------------------------------------------
async def test_escape_closes_the_list_then_the_popup(scene):
    """15. Break: close the popup with its list, as Move does."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        form = app.screen
        await ask(pilot, app)
        parent = app.screen.query_one(ParentFolder)
        await settle(pilot, lambda: parent.expanded)
        await pilot.press("escape")
        await pilot.pause(0.2)

        assert isinstance(app.screen, SubfolderScreen)
        assert not parent.expanded

        await pilot.press("escape")
        await pilot.pause(0.2)

        assert app.screen is form


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("chosen", ["", "Lists"])
async def test_close_leaves_the_form_as_it_was(scene, chosen):
    """16 and 18. The popup opens again, with what was typed. Break: let
    the entry become the list's value, or drop the name on Close."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await open_form(pilot, app, chosen)
        before = app.screen.form_state()
        await ask(pilot, app)

        if not chosen:
            await pilot.press("escape", "tab")

        await pilot.press(*"HSA", "escape")
        await reach(pilot, app, AddScreen)
        await pilot.pause(0.2)

        assert app.screen.form_state() == before
        assert cell(app) is select
        assert select.has_focus
        assert not create(app)

        await ask(pilot, app)

        assert app.screen.query_one(SubfolderName).value == "HSA"


# ----------------------------------------------------------------------------
async def test_the_parent_is_kept_until_another_folder_is_chosen(scene):
    """Break: forget it on Close, or keep it whatever is chosen after."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        await pilot.press("shift+tab", "enter")
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press("t", "r", "enter")
        await settle(pilot, lambda: isinstance(app.focused, SubfolderName))
        await pilot.press("escape")
        await reach(pilot, app, AddScreen)
        await ask(pilot, app)

        assert app.screen.parent_folder == "Trash"

        await pilot.press("escape")
        await reach(pilot, app, AddScreen)
        select.value = "Lists"
        await pilot.pause(0.1)
        await ask(pilot, app)

        assert app.screen.parent_folder == "Lists"


# ----------------------------------------------------------------------------
async def test_new_folder_remembers_the_name_accepted(scene):
    """17."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        await type_new(pilot, app)
        await pilot.press(*"Brand")
        await to_list(pilot, app, "keys")
        await pilot.press("escape")
        await ask(pilot, app)
        await pilot.press(*"HSA", "enter")
        await settle(pilot, lambda: isinstance(cell(app), FormField))
        select = await to_list(pilot, app, "keys")

        assert select.value == "Finances"

        await pilot.press("escape")

        assert (await type_new(pilot, app)).value == "Finances.HSA"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["reset", "reopened"])
async def test_the_name_goes_with_the_form(scene, how):
    """18. Break: keep it on the app, or the class."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        first = app.screen
        await ask(pilot, app)
        await pilot.press(*"HSA", "escape")
        await reach(pilot, app, AddScreen)

        if how == "reset":
            await pilot.press("ctrl+o")
            await reach(pilot, app, ResetScreen)
            await pilot.press("y")

        else:
            await pilot.press("escape")
            await settle(pilot, lambda: not first.is_attached)
            await pilot.press("a")

        await settle(pilot, lambda: not first.is_attached)
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)
        await ask(pilot, app)

        assert app.screen.query_one(SubfolderName).value == ""
        assert app.screen.parent_folder == ""


# ----------------------------------------------------------------------------
async def click_entry(pilot, select, key: str) -> None:
    """Click ``key``'s row of the open list."""
    overlay = select.query_one(SelectOverlay)
    at = [each for each, _, _ in select.entries].index(key)
    row = at - overlay.scroll_offset.y

    # Inside the overlay's border.
    assert await pilot.click(overlay, offset=(3, row + 1))

    await pilot.pause(0.2)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW])
async def test_the_mouse_alone_does_it(scene, size):
    """19, with every part of the popup in view. The name is still typed.
    Break: leave out the button, or let the popup outgrow 60x20."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        select = await open_form(pilot, app)
        select.scroll_visible(animate=False)
        await pilot.pause(0.1)
        await pilot.click("#move_to")
        await pilot.pause(0.2)
        await click_entry(pilot, select, NEW_SUBFOLDER)
        await reach(pilot, app, SubfolderScreen)
        parent = app.screen.query_one(ParentFolder)
        await settle(pilot, lambda: parent.expanded)
        await click_entry(pilot, parent, "Finances")

        assert isinstance(app.focused, SubfolderName)

        await pilot.press(*"HSA")
        await pilot.pause(0.1)

        assert says(app)[0] == READY

        for part in (
            "#subfolder-parent",
            "#subfolder-name",
            "#subfolder-says",
            "#close",
            "#use",
        ):
            region = app.screen.query_one(part).region

            assert region.area
            assert app.screen.region.contains_region(region), part

        # Closed, it changes nothing; opened again, it is used.
        await pilot.click("#close")
        await reach(pilot, app, AddScreen)
        await pilot.pause(0.2)

        assert cell(app) is select
        assert select.value is FolderSelect.NULL

        await pilot.click("#move_to")
        await pilot.pause(0.2)
        await click_entry(pilot, select, NEW_SUBFOLDER)
        await reach(pilot, app, SubfolderScreen)
        await pilot.pause(0.1)
        await pilot.click("#use")
        await reach(pilot, app, AddScreen)
        await settle(pilot, lambda: isinstance(cell(app), FormField))

        assert cell(app).value == "Finances.HSA"


# ----------------------------------------------------------------------------
async def test_a_long_name_is_wrapped_and_never_cut(scene):
    """Break: cut the line at the popup's width."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        app.screen.query_one(SubfolderName).value = "x" * 90
        await pilot.pause(0.2)
        line = app.screen.query_one("#subfolder-says", Static)

        assert line.size.height >= 3
        assert app.screen.region.contains_region(
            app.screen.query_one("#use").region
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW])
async def test_typing_moves_nothing_in_the_popup(scene, size):
    """Each message the line can hold, in the room it has. Break: let the
    line take one row and grow."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        popup = app.screen
        seen = set()

        for name in ("", "HSA", "Amazon", "amazon", "a/b"):
            popup.query_one(SubfolderName).value = name
            await pilot.pause(0.1)
            seen.add(
                tuple(
                    popup.query_one(part).region
                    for part in (
                        "#subfolder-parent",
                        "#subfolder-says",
                        "#use",
                    )
                )
            )

        assert len(seen) == 1
        assert popup.region.contains_region(popup.query_one("#use").region)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["", "amazon", "a/b"])
async def test_a_warning_is_told_without_colour(scene, name):
    """The terminal theme draws a warning in the text's own colour. Break:
    tell it by colour alone."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app, "Finances")
        await ask(pilot, app)
        line = app.screen.query_one("#subfolder-says", Static)

        assert not line.styles.text_style.bold

        if name:
            app.screen.query_one(SubfolderName).value = name

        else:
            await pilot.press("enter")

        await pilot.pause(0.1)

        assert line.styles.text_style.bold


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW])
async def test_the_parent_list_stays_inside_the_popup(scene, size):
    """Break: open the list from the field's own left edge."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        await ask(pilot, app)
        parent = app.screen.query_one(ParentFolder)
        await settle(pilot, lambda: parent.expanded)
        await pilot.pause(0.1)
        listed = parent.query_one(SelectOverlay).region
        box = app.screen.query_one("#close").parent.parent.region

        assert listed.x >= box.x
        assert listed.right <= box.right
