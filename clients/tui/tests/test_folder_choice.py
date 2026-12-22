"""Move it to, chosen from the account's folders or typed new (#523, the
operator: "the field where a folder is needed should be a dropdown with
all the folders listed and choosable"), against the stub at 80x24."""

import pytest
from conftest import name_it, reach, settle
from mailctl_tui.matches import (
    DIVIDER,
    NEW_FOLDER,
    NO_FOLDER,
    FolderSelect,
    HeaderSelect,
    MatchRow,
    MatchValue,
    grouped,
)
from mailctl_tui.screens import FormField, PlanScreen
from mailctl_tui.tree import folder_groups
from test_form import EDIT_PLAN, EDITABLE, open_edit, open_scratch
from textual.widgets._select import SelectOverlay

SMALL = (80, 24)

FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [
        {"name": name, "subscribed": True, "role": role}
        for name, role in (
            ("Lists-old", None),
            ("Lists", None),
            ("Trash", "trash"),
            ("INBOX", None),
            ("bills", None),
            ("INBOX.Lists", None),
            ("Lists.GitHub", None),
            ("Trash.old", None),
            ("drafts", "drafts"),
            ("Zeta", None),
        )
    ],
}

# The server's own, the inbox first; then the user's, by name in any case,
# a folder's folders right after it.
SERVER = ["INBOX", "drafts", "Trash"]
USER = [
    "bills",
    "INBOX.Lists",
    "Lists",
    "Lists.GitHub",
    "Lists-old",
    "Trash.old",
    "Zeta",
]


# ----------------------------------------------------------------------------
def cell(app):
    return app.screen.query_one("#move_to")


# ----------------------------------------------------------------------------
async def chooser(pilot, app) -> FolderSelect:
    await settle(pilot, lambda: isinstance(cell(app), FolderSelect))
    found = cell(app)
    assert isinstance(found, FolderSelect)

    return found


# ----------------------------------------------------------------------------
async def filled(pilot, app) -> None:
    """A name and one match, so the form can be saved."""
    await name_it(pilot, app)
    row = app.screen.query_one(MatchRow)
    row.query_one(HeaderSelect).value = "From"
    row.query_one(MatchValue).value = "someone@example.com"
    await pilot.pause(0.1)


# ----------------------------------------------------------------------------
async def saved_actions(pilot, app, scene) -> dict:
    """Save, and the actions ``filter.add.plan`` was sent."""
    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)

    return scene.params("filter.add.plan")[-1]["actions"]


# ----------------------------------------------------------------------------
async def test_the_server_s_folders_come_first_then_the_user_s(scene):
    """The operator: "grouped by server provided first, then user created
    in alphabetic order", with "a divider line between". No folder is
    first of all, and New folder... last. Break: list the folders as
    sent, or in one group, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        select = await chooser(pilot, app)

        assert [words for _key, words, _ in select.entries] == [
            "Don't move it",
            *SERVER,
            "─" * 52,
            *USER,
            "New folder...",
        ]
        assert select.value is FolderSelect.NULL
        # The closed field, nothing chosen.
        assert str(select.query_one("#label").render()) == "don't move it"


# ----------------------------------------------------------------------------
async def test_the_form_reads_the_folders_when_mail_has_not(scene):
    """Opened before the folders were read, the form asks ``folder.list``
    and the field becomes the list. Break: build the list only from what
    Mail read, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        asked = scene.seen()["methods"].count("folder.list")
        app.folders = None
        await open_scratch(pilot, app)
        await chooser(pilot, app)

        assert scene.seen()["methods"].count("folder.list") == asked + 1


# ----------------------------------------------------------------------------
async def test_without_the_folders_the_field_is_typed(scene):
    """``folder.list`` refused: Move it to stays a field to type in, and
    what is typed is sent."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        await pilot.pause(0.3)
        field = cell(app)

        assert isinstance(field, FormField)

        field.value = "GitHub"
        actions = await saved_actions(pilot, app, scene)

        assert actions["move_to"] == "GitHub"


# ----------------------------------------------------------------------------
async def test_a_folder_is_chosen_by_keys_and_typing_a_letter(scene):
    """Enter opens the list, a letter moves to the folder it begins, Enter
    chooses it, and it is sent. Break: send the words shown rather than
    the folder, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        select = await chooser(pilot, app)
        select.focus()
        await pilot.press("enter")
        await pilot.pause(0.1)

        assert select.expanded

        await pilot.press("z", "enter")
        await pilot.pause(0.1)

        assert select.value == "Zeta"

        actions = await saved_actions(pilot, app, scene)

        assert actions["move_to"] == "Zeta"


# ----------------------------------------------------------------------------
async def test_a_folder_is_chosen_by_the_mouse(scene):
    """A click opens the list and a click on a folder chooses it."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        select = await chooser(pilot, app)
        select.scroll_visible(animate=False)
        await pilot.pause(0.1)
        await pilot.click(FolderSelect)
        await pilot.pause(0.1)

        assert select.expanded

        overlay = select.query_one(SelectOverlay)
        # The entries in order, one a row, inside the overlay's border:
        # Don't move it, INBOX, drafts, Trash, the divider, bills.
        await pilot.click(overlay, offset=(3, 5))
        await pilot.pause(0.1)

        assert select.value is FolderSelect.NULL
        assert select.expanded

        await pilot.click(overlay, offset=(3, 6))
        await pilot.pause(0.1)

        assert select.value == "bills"


# ----------------------------------------------------------------------------
async def test_no_key_lands_on_the_divider(scene):
    """Down and Up step over it, and typing finds a folder on either side.
    Break: leave the divider enabled, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        select = await chooser(pilot, app)
        select.focus()
        await pilot.press("enter")
        await pilot.pause(0.1)
        overlay = select.query_one(SelectOverlay)
        keys = [key for key, _, _ in select.entries]
        seen = []

        for key in ["down"] * len(keys) + ["up"] * len(keys):
            await pilot.press(key)
            seen.append(keys[overlay.highlighted or 0])

        assert set(seen) == set(keys) - {DIVIDER}

        await pilot.press("t", "r")

        assert keys[overlay.highlighted or 0] == "Trash"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("names", "groups"),
    [
        (["INBOX", "Trash"], (["INBOX", "Trash"], [])),
        (["b", "A"], ([], ["A", "b"])),
        ([], ([], [])),
    ],
)
def test_no_divider_with_one_group_empty(names, groups):
    """Break: always draw the divider, and this goes red."""
    document = {
        "delimiter": ".",
        "folders": [
            {"name": name, "role": "trash" if name == "Trash" else None}
            for name in names
        ],
    }

    assert folder_groups(document) == groups
    assert [key for key, _, _ in grouped(groups)] == [*groups[0], *groups[1]]


# ----------------------------------------------------------------------------
def test_folders_kept_inside_the_inbox_are_grouped_by_role():
    """A server that keeps every folder under the inbox: its own are told
    by their role, not by where they are."""
    document = {
        "delimiter": ".",
        "prefix": "INBOX.",
        "folders": [
            {"name": "INBOX.work", "role": None},
            {"name": "INBOX.Trash", "role": "trash"},
            {"name": "INBOX.Archive", "role": "archive"},
            {"name": "INBOX", "role": None},
        ],
    }

    assert folder_groups(document) == (
        ["INBOX", "INBOX.Archive", "INBOX.Trash"],
        ["INBOX.work"],
    )


# ----------------------------------------------------------------------------
async def test_new_folder_is_typed_and_sent(scene):
    """New folder... becomes a field, focused, whose name is sent, beside
    the option to create it. Break: leave the list in place, and this
    goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        select = await chooser(pilot, app)
        select.value = NEW_FOLDER
        await settle(pilot, lambda: isinstance(cell(app), FormField))
        field = cell(app)

        assert field.has_focus
        assert field.placeholder == "the new folder's name"

        await pilot.press(*"Brand")
        app.screen.query_one("#create_folder").value = True
        actions = await saved_actions(pilot, app, scene)
        params = scene.params("filter.add.plan")[-1]

        assert actions["move_to"] == "Brand"
        assert params["create_folder"] is True


# ----------------------------------------------------------------------------
async def test_new_folder_ticks_create_and_it_can_be_unticked(scene):
    """The operator's fifth note: choosing New folder... ticks Create the
    folder if it is missing; unticked, it stays unticked and is not sent.
    Break: leave the tick alone, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        create = app.screen.query_one("#create_folder")

        assert not create.value

        select = await chooser(pilot, app)
        select.value = NEW_FOLDER
        await settle(pilot, lambda: isinstance(cell(app), FormField))

        assert create.value

        await pilot.press(*"Brand")
        create.value = False
        await pilot.pause(0.1)
        await saved_actions(pilot, app, scene)
        params = scene.params("filter.add.plan")[-1]

        assert params["actions"]["move_to"] == "Brand"
        assert "create_folder" not in params


# ----------------------------------------------------------------------------
async def test_an_existing_folder_leaves_create_unticked(scene):
    """Choosing a folder the account has ticks nothing. Break: tick it on
    every choice."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        select = await chooser(pilot, app)
        select.value = "Zeta"
        await pilot.pause(0.2)

        assert not app.screen.query_one("#create_folder").value


# ----------------------------------------------------------------------------
async def test_an_edit_shows_its_folder_chosen_or_typed(scene):
    """A filter's folder is chosen in the list where the account has it;
    one it no longer has shows as typed text, never a blank. Break: build
    the list whatever the folder, and the second half goes red."""
    scene.flow(filters=EDITABLE, plan=EDIT_PLAN, folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        select = await chooser(pilot, app)

        assert select.value == "Lists"

    gone = {**FOLDERS, "folders": [{"name": "INBOX"}]}
    scene.flow(filters=EDITABLE, plan=EDIT_PLAN, folders=gone)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        await open_edit(pilot, app)
        await pilot.pause(0.2)
        field = cell(app)

        assert isinstance(field, FormField)
        assert field.value == "Lists"


# ----------------------------------------------------------------------------
async def test_don_t_move_it_drops_the_folder_from_an_edit(scene):
    """Break: send the entry's own value as a folder, and this goes red."""
    scene.flow(filters=EDITABLE, plan=EDIT_PLAN, folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        select = await chooser(pilot, app)
        select.value = NO_FOLDER
        await pilot.pause(0.1)
        actions = await saved_actions(pilot, app, scene)

        assert "move_to" not in actions


# ----------------------------------------------------------------------------
async def test_the_folder_list_is_the_header_list_s_kind_and_scrolls(scene):
    """One form, one kind of drop-down: the same overlay width as the
    header's; and with many folders the list scrolls."""
    many = {
        **FOLDERS,
        "folders": [{"name": f"Folder-{n:02}"} for n in range(60)],
    }
    scene.flow(folders=many)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        select = await chooser(pilot, app)
        header = app.screen.query_one(HeaderSelect)
        select.scroll_visible(animate=False)
        select.focus()
        await pilot.press("enter")
        await pilot.pause(0.2)
        overlay = select.query_one(SelectOverlay)

        assert overlay.outer_size.width == 60
        assert str(overlay.styles.width) == str(
            header.query_one(SelectOverlay).styles.width
        )
        assert overlay.max_scroll_y > 0
