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
    folder_choices,
    grouped,
)
from mailctl_tui.popup import ResetScreen
from mailctl_tui.screens import AddScreen, FormField, MoveTo, PlanScreen
from mailctl_tui.tree import folder_groups
from test_form import EDIT_PLAN, EDITABLE, open_edit, open_scratch
from textual.widgets import Button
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
    first of all, and New folder... and New subfolder... end the server's.
    Break: list the folders as sent, or in one group, and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        select = await chooser(pilot, app)

        assert [words for _key, words, _ in select.entries] == [
            "Don't move it",
            *SERVER,
            "New folder...",
            "New subfolder...",
            "─" * 52,
            *USER,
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
        # Don't move it, INBOX, drafts, Trash, New folder..., New
        # subfolder..., the divider, bills.
        await pilot.click(overlay, offset=(3, 7))
        await pilot.pause(0.1)

        assert select.value is FolderSelect.NULL
        assert select.expanded

        await pilot.click(overlay, offset=(3, 8))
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

        # One row an entry, the scroll bar there too.
        assert overlay.virtual_size.height == len(select.entries)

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
@pytest.mark.parametrize(
    ("groups", "keys"),
    [
        (
            (["INBOX", "Trash"], ["bills", "Zeta"]),
            [
                NO_FOLDER,
                "INBOX",
                "Trash",
                NEW_FOLDER,
                DIVIDER,
                "bills",
                "Zeta",
            ],
        ),
        ((["INBOX", "Trash"], []), [NO_FOLDER, "INBOX", "Trash", NEW_FOLDER]),
    ],
)
def test_new_folder_ends_the_server_s_group(groups, keys):
    """The operator: "at the bottom of the server folders list, not at the
    bottom of the complete list". Break: put it after the user's."""
    assert [key for key, _, _ in folder_choices(groups)] == keys


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("delimiter", [".", "/"])
@pytest.mark.parametrize("spam", [True, False])
def test_the_inbox_s_own_folders_come_right_after_it(delimiter, spam):
    """The operator: "INBOX and INBOX.spam should show next to each other".
    Only the server's group is so ordered; the user's stays by name. Break:
    sort the server's by name alone."""
    under = f"INBOX{delimiter}spam"
    roles = {
        "Archive": "archive",
        "Drafts": "drafts",
        "Junk": "junk",
        "Sent": "sent",
        "Trash": "trash",
        "INBOX": None,
        "Accounts": None,
        "Lists": None,
        f"INBOX{delimiter}work": None,
        **({under: "junk"} if spam else {}),
    }
    document = {
        "delimiter": delimiter,
        "folders": [
            {"name": name, "role": role} for name, role in roles.items()
        ],
    }

    assert folder_groups(document) == (
        [
            "INBOX",
            *([under] if spam else []),
            "Archive",
            "Drafts",
            "Junk",
            "Sent",
            "Trash",
        ],
        ["Accounts", f"INBOX{delimiter}work", "Lists"],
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


# ############################################################################
# From the list to a name typed, and back
# ############################################################################


# ----------------------------------------------------------------------------
def back(app) -> Button:
    return app.screen.query_one(".to-list", Button)


# ----------------------------------------------------------------------------
async def type_new(pilot, app) -> FormField:
    """New folder... chosen from the list."""
    (await chooser(pilot, app)).value = NEW_FOLDER
    # The name is a field of the same kind, so the id tells them apart.
    await settle(
        pilot,
        lambda: (
            isinstance(app.focused, FormField) and app.focused.id == "move_to"
        ),
    )
    field = app.focused
    assert isinstance(field, FormField)

    return field


# ----------------------------------------------------------------------------
async def to_list(pilot, app, how: str) -> FolderSelect:
    """Back to the list, by Tab and Enter or by a click; it opens.

    The button is first waited for on the screen. Displayed is not yet
    drawn: Textual lays it out at its next frame, up to 1/60 s later, and
    until then Tab goes past it to the option below (#701)."""
    await settle(pilot, lambda: bool(back(app).region))

    if how == "keys":
        await pilot.press("tab", "enter")

    else:
        back(app).scroll_visible(animate=False)
        await pilot.pause(0.1)
        await pilot.click(".to-list")

    select = await chooser(pilot, app)
    await settle(pilot, lambda: select.expanded)

    return select


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["keys", "mouse"])
@pytest.mark.parametrize("size", [SMALL, (60, 20)])
async def test_the_list_and_a_typed_name_each_keep_their_last(
    scene, how, size
):
    """The operator: "I should be able to come back to that and change my
    mind back and forth (it should remember what I typed the last time".
    Break: build either side empty, or leave no way back."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        select = await chooser(pilot, app)

        assert not back(app).display

        select.value = "Lists"
        await pilot.pause(0.1)
        await type_new(pilot, app)
        await pilot.press(*"Brand")
        select = await to_list(pilot, app, how)

        assert select.value == "Lists"
        assert not back(app).display

        # A letter goes to the folder it begins, and Enter chooses it.
        await pilot.press("z", "enter")
        await settle(pilot, lambda: select.value == "Zeta")
        field = await type_new(pilot, app)

        assert field.value == "Brand"

        await pilot.press("end", *"New")
        select = await to_list(pilot, app, how)

        assert select.value == "Zeta"

        await pilot.press("escape")
        field = await type_new(pilot, app)

        assert field.value == "BrandNew"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("showing", ["list", "field"])
async def test_the_side_that_shows_is_the_one_sent(scene, showing):
    """Break: send the typed name while the list shows, or the reverse."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        (await chooser(pilot, app)).value = "Zeta"
        await pilot.pause(0.1)
        await type_new(pilot, app)
        await pilot.press(*"Brand")

        if showing == "list":
            await to_list(pilot, app, "keys")
            await pilot.press("escape")

        actions = await saved_actions(pilot, app, scene)

    assert actions["move_to"] == ("Zeta" if showing == "list" else "Brand")


# ----------------------------------------------------------------------------
async def test_a_cleared_name_still_goes_back_and_is_forgotten(scene):
    """The operator's case: the name typed, then deleted. Break: offer the
    list only while there is text."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await type_new(pilot, app)
        await pilot.press("a", "backspace")
        select = await to_list(pilot, app, "keys")

        assert select.value is FolderSelect.NULL

        await pilot.press("escape")

        assert (await type_new(pilot, app)).value == ""


# ----------------------------------------------------------------------------
async def test_a_reopened_form_remembers_no_typed_name(scene):
    """Break: keep the typed name on the app, or the class."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        first = app.screen
        await type_new(pilot, app)
        await pilot.press(*"Brand", "escape")
        await settle(pilot, lambda: not first.is_attached)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)

        assert (await type_new(pilot, app)).value == ""


# ----------------------------------------------------------------------------
async def test_reset_puts_the_folder_back_and_forgets_the_typed_name(scene):
    """Break: carry the typed name into the form reset builds."""
    scene.flow(filters=EDITABLE, plan=EDIT_PLAN, folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await type_new(pilot, app)
        edited = app.screen
        await pilot.press(*"Brand", "ctrl+o")
        await reach(pilot, app, ResetScreen)
        await pilot.press("y")
        await settle(pilot, lambda: not edited.is_attached)
        await reach(pilot, app, AddScreen)

        assert (await chooser(pilot, app)).value == "Lists"
        assert (await type_new(pilot, app)).value == ""


# ----------------------------------------------------------------------------
async def test_a_folder_the_account_lost_can_be_left_and_come_back_to(scene):
    """An edit's folder that is gone opens typed, with the way to the list,
    and is still there on coming back. Break: offer the list only after
    New folder... was chosen."""
    gone = {**FOLDERS, "folders": [{"name": "INBOX"}, {"name": "Zeta"}]}
    scene.flow(filters=EDITABLE, plan=EDIT_PLAN, folders=gone)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        cell(app).focus()
        await pilot.pause()
        await to_list(pilot, app, "keys")
        await pilot.press("escape")

        assert (await type_new(pilot, app)).value == "Lists"


# ----------------------------------------------------------------------------
async def test_the_folders_read_while_typing_offer_the_list(scene):
    """The folders not read yet, the field stands alone, with no list to
    go to; read while a name is being typed, the name stays and the way to
    the list appears. Break: show the button only on New folder..."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)

        assert not back(app).display

        cell(app).focus()
        await pilot.press(*"Bra")
        await app.screen.query_one(MoveTo).know(folder_groups(FOLDERS))

        assert cell(app).value == "Bra"
        assert back(app).display

        await to_list(pilot, app, "keys")
