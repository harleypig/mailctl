"""The menus and the keys of #584's second layer, against the stub API:
menus named for what they act on (the operator's tree A), Enter's entry
keyed by the pane with the focus, search on ``/`` and ``n``, Reload on
Ctrl+R, and vim's keys in the lists and the tree.

The acceptance checks are the design input's, numbered as there.
"""

from conftest import FILTERS, keep_settings, opened, reach, settle
from mailctl_tui.find import FindScreen
from mailctl_tui.frame import KeyMapScreen, MenuList, MenuScreen, key_map
from mailctl_tui.matches import MatchValue
from mailctl_tui.offer import COMMANDS, key_words
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.tree import FolderTree
from test_tree import folders, note, on_tree, ready, tree_rows
from textual.widgets import DataTable, Input

SMALL = (80, 24)
WIDE = (120, 40)

FOLDERS = folders("INBOX", "Archive", "Work", "Work.Clients", "Work.Old")

LONG_LISTING = {
    "version": 2,
    "folder": "INBOX",
    "uidvalidity": 1700,
    "more": False,
    "messages": [
        {
            "uid": uid,
            "from": f"Sender {uid} <s{uid}@example.com>",
            "subject": f"Subject {uid}",
            "received": "2026-12-20T09:00:00",
            "size": 100,
            "flags": [],
            "has_attachments": False,
            "folder": "INBOX",
        }
        for uid in range(1, 6)
    ],
}


# ----------------------------------------------------------------------------
def entries(app) -> list[str]:
    """The open menu's rows, as drawn."""
    return str(app.screen.query_one(MenuList).render()).splitlines()


# ----------------------------------------------------------------------------
def entry(app, words: str) -> str:
    """The open menu's row holding ``words``."""
    return next(line for line in entries(app) if words in line)


# ----------------------------------------------------------------------------
async def searched(pilot, app, scene, number: int) -> None:
    """``number`` searches have been asked, and the last one answered: until
    it is, the keys that need its results are off (#705)."""
    await settle(
        pilot,
        lambda: (
            len(scene.params("mail.search")) == number
            and not app.mail_screen().busy
        ),
    )


# ----------------------------------------------------------------------------
async def open_menu(pilot, app, key: str, name: str) -> None:
    await pilot.press(key)
    await settle(
        pilot,
        lambda: (
            isinstance(app.screen, MenuScreen)
            and app.screen.is_mounted
            and app.screen.name_open == name
        ),
    )


# ----------------------------------------------------------------------------
async def close_menu(pilot, app) -> None:
    await pilot.press("escape")
    await settle(pilot, lambda: not isinstance(app.screen, MenuScreen))


# ----------------------------------------------------------------------------
async def choose(pilot, app, words: str) -> None:
    """Choose the open menu's entry holding ``words``, by the keyboard."""
    listing = app.screen.query_one(MenuList)
    index = next(
        i
        for i, item in enumerate(listing.entries)
        if words in item.command.description
    )
    await pilot.press(*["down"] * index, "enter")
    await settle(pilot, lambda: not isinstance(app.screen, MenuScreen))


# ############################################################################
# Menus
# ############################################################################


# ----------------------------------------------------------------------------
async def test_enter_is_keyed_in_the_menu_of_the_pane_with_the_focus(scene):
    """Checks 31 and 34. With the list focused, Message shows Open
    message with Enter and Folder shows Open folder with none; with the
    tree focused, the other way round; F10 opens the focused pane's menu.
    Break: key both entries Enter, or open the first menu on F10, and this
    goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await open_menu(pilot, app, "f10", "Message")

        assert entry(app, "Open message").rstrip().endswith("Enter")

        await close_menu(pilot, app)
        await open_menu(pilot, app, "alt+o", "Folder")

        assert entry(app, "Open folder").rstrip().endswith("Open folder")
        assert entry(app, "Open or close").rstrip().endswith("Open or close")

        await close_menu(pilot, app)
        await on_tree(pilot, app, "Archive")
        await open_menu(pilot, app, "f10", "Folder")

        assert entry(app, "Open folder").rstrip().endswith("Enter")
        assert entry(app, "Open or close").rstrip().endswith("Space")

        await close_menu(pilot, app)
        await open_menu(pilot, app, "alt+m", "Message")

        assert entry(app, "Open message").rstrip().endswith("Open message")


# ----------------------------------------------------------------------------
async def test_open_folder_from_the_menu_opens_the_trees_cursor(scene):
    """Check 32. Break: run Open folder on the list's cursor, or not at
    all from the list, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        mail.query_one(FolderTree).point_at("Archive")
        mail.query_one("#messages", DataTable).focus()
        await pilot.pause()
        await open_menu(pilot, app, "alt+o", "Folder")
        await choose(pilot, app, "Open folder")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)

    assert scene.params("mail.search")[-1] == {"folder": "Archive"}


# ----------------------------------------------------------------------------
async def test_search_again_shows_only_after_a_search_with_criteria(scene):
    """Check 33. Break: list Search again from the start, and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await open_menu(pilot, app, "alt+s", "Search")

        assert not any("Search again" in line for line in entries(app))
        assert entry(app, "Find...").rstrip().endswith("/")

        await close_menu(pilot, app)
        await pilot.press("slash", *"amazon", "enter")
        await searched(pilot, app, scene, 2)
        await open_menu(pilot, app, "alt+s", "Search")

        assert entry(app, "Search again").rstrip().endswith("n")


# ----------------------------------------------------------------------------
async def test_go_shows_stop_only_while_something_waits(scene):
    """Check 33's second half. Break: list Stop and Back together and
    this goes red."""
    scene.flow(folders=FOLDERS, hold="folder.list")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: scene.seen().get("held") == "folder.list")
        await open_menu(pilot, app, "alt+g", "Go")

        assert any("Stop" in line for line in entries(app))
        assert not any("Back" in line for line in entries(app))

        await close_menu(pilot, app)
        scene.release()
        # Not ``ready``: Mail reads the first message by itself just after
        # it is listed, and that read is a wait of its own (#676 - the
        # menu opened during it).
        await opened(pilot, app)
        await open_menu(pilot, app, "alt+g", "Go")

        assert any("Back" in line for line in entries(app))
        assert not any("Stop" in line for line in entries(app))


# ----------------------------------------------------------------------------
async def test_f10_on_filters_opens_filter(scene):
    """Check 34, Filters, and check 30 there."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await open_menu(pilot, app, "f10", "Filter")

        assert entry(app, "Apply to mail already here").rstrip().endswith("x")
        assert entry(app, "Reload").rstrip().endswith("Ctrl+R")


# ----------------------------------------------------------------------------
async def test_the_view_menu_marks_the_theme_and_draws_its_groups(scene):
    """Check 36, and 5.0's groups: ``(x)`` beside the theme in force, and
    a line between the layout, the themes and Save. Break: draw the
    themes with no mark, or the groups with no line, and this goes
    red."""
    keep_settings(theme="dark")
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await open_menu(pilot, app, "alt+v", "View")
        lines = entries(app)

        assert any("(x) Theme: dark" in line for line in lines)
        assert any("( ) Theme: light" in line for line in lines)
        assert any("[x] Folder tree" in line for line in lines)
        assert sum(1 for line in lines if set(line.strip()) == {"─"}) == 2
        assert "Save settings to file..." in lines[-1]


# ----------------------------------------------------------------------------
def test_every_command_with_a_menu_is_in_it_on_its_own_screen():
    """Check 35: the table of 5.4, tree A's column, walked whole. Break:
    move a command to another menu and this goes red."""
    tree_a = {
        "open_folder": "Folder",
        "toggle_folder": "Folder",
        "open_all": "Folder",
        "close_all": "Folder",
        "new_folder": "Folder",
        "rename_folder": "Folder",
        "toggle_webmail": "Folder",
        "open": "Message",
        "find": "Search",
        "search_again": "Search",
        "leave_search": "Search",
        "add_like": "Message",
        "new_message": "Message",
        "reply": "Message",
        "reply_all": "Message",
        "reply_as": "Message",
        "source": "Message",
        "every_header": "Message",
        "toggle_unread": "Message",
        "toggle_flag": "Message",
        "tree": "View",
        "wider": "View",
        "narrower": "View",
        "usual_width": "View",
        "taller": "View",
        "shorter": "View",
        "usual_height": "View",
        "flip": "View",
        "save_settings": "View",
        "plan": "Filter",
        "save": "Filter",
        "diff": "Filter",
        "apply": "Filter",
        "done": "Filter",
        "done_saved": "Filter",
        "raise_limit": "Filter",
        "replan": "Filter",
        "add": "Filter",
        "edit": "Filter",
        "switch": "Filter",
        "move_filter": "Filter",
        "remove": "Filter",
        "add_match": "Filter",
        "remove_match": "Filter",
        "reset": "Filter",
        "next_finding": "Filter",
        "next": "Filter",
        "previous": "Filter",
        "move_message": "Message",
        "move_listed": "Message",
        "delete": "Message",
        "delete_for_good": "Message",
        "edit_draft": "Message",
        "delete_listed": "Message",
        "next_message": "Message",
        "previous_message": "Message",
        "list_more": "Search",
        "stop": "Go",
        "back": "Go",
        "quit": "Go",
        "keys": "Help",
        "command_palette": "Help",
        "show_tip": "Help",
        "about": "Help",
        "check_connection": "Help",
        "test_servers": "Help",
        "mark_when": "View",
    }
    wrong = []

    for item in COMMANDS:
        action = item.action.split("(")[0]

        if item.menu is None:
            continue

        if action in ("section", "theme"):
            expected = {"section": "Go", "theme": "View"}[action]

        elif item.screen in ("reply", "reply-review"):
            # Both are of one message, whatever an action of the name does
            # elsewhere (#540 - reply).
            expected = "Message"

        elif action == "reload":
            expected = "Folder" if item.screen == "mail" else "Filter"

        elif action in ("open", "source"):
            # Mail opens a message, or shows it raw; Filters a filter
            # (#584 D16).
            expected = "Message" if item.screen == "mail" else "Filter"

        elif action == "save_now":
            expected = "Filter"

        else:
            expected = tree_a.get(action, "")

        if item.menu != expected:
            wrong.append(f"{item.screen}: {action} in {item.menu}")

    assert wrong == []


# ############################################################################
# Keys
# ############################################################################


# ----------------------------------------------------------------------------
async def test_slash_finds_from_the_first_value_and_n_asks_again(scene):
    """Check 37. Break: start on a header, or have ``n``
    send other parameters, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("slash")
        await reach(pilot, app, FindScreen)

        assert app.focused is app.screen.query(MatchValue).first()

        await pilot.press(*"amazon", "enter")
        await searched(pilot, app, scene, 2)
        await pilot.press("n")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 3)

    first, second = scene.params("mail.search")[1:]

    assert first == second
    assert first["filter"]["criteria"]["terms"] == [
        {"header": "From", "value": "amazon"}
    ]


# ----------------------------------------------------------------------------
async def test_s_says_where_find_went_and_sends_nothing(scene):
    """Check 38. Break: leave ``s`` opening the fields and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("s")
        await pilot.pause(0.2)

        assert note(app) == "Find is / now."
        assert not isinstance(app.focused, Input)

    assert len(scene.params("mail.search")) == 1


# ----------------------------------------------------------------------------
async def test_ctrl_r_on_mail_reads_the_folders_and_the_listing_again(scene):
    """Check 39. Break: keep Ctrl+R as Search again, which reads no
    folders, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        before = scene.seen()["methods"].count("folder.list")
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)

        assert scene.seen()["methods"].count("folder.list") == before + 1

    assert scene.params("mail.search")[-1] == {"folder": "INBOX.Lists"}


# ----------------------------------------------------------------------------
async def test_vim_keys_move_the_list_and_type_in_a_field(scene):
    """Check 40. Break: bind the letters on the screen with priority, or
    not at all, and this goes red."""
    scene.flow(folders=FOLDERS, listing=LONG_LISTING)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        table = mail.query_one("#messages", DataTable)
        await settle(pilot, lambda: table.row_count == 5)
        table.focus()
        await pilot.press("j", "j")

        assert table.cursor_row == 2

        await pilot.press("k")

        assert table.cursor_row == 1

        await pilot.press("G")

        assert table.cursor_row == 4

        await pilot.press("g")

        assert table.cursor_row == 0

        await pilot.press("slash", "j", "slash", "n", "G")
        await pilot.pause()

        assert app.screen.query(MatchValue).first().value == "j/nG"


# ----------------------------------------------------------------------------
async def test_h_and_l_open_close_and_move_in_the_tree(scene):
    """Check 5's ``h`` and ``l`` half, with ``j``, ``k``, ``g``, ``G``.
    Break: bind them anywhere but the tree, or not at all, and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, "Work")

        assert "+Work" in tree_rows(app)

        await pilot.press("l")
        await pilot.pause()

        assert "-Work" in tree_rows(app)

        await pilot.press("l")
        await pilot.pause()

        assert tree.cursor_node is not None
        assert tree.cursor_node.data == "Work.Clients"

        await pilot.press("h")
        await pilot.pause()

        assert tree.cursor_node.data == "Work"

        await pilot.press("h")
        await pilot.pause()

        assert "+Work" in tree_rows(app)

        await pilot.press("g")
        await pilot.pause()

        assert tree.cursor_node.data == "INBOX"

        await pilot.press("j")
        await pilot.pause()

        assert tree.cursor_node.data == "Archive"

        await pilot.press("G", "k")
        await pilot.pause()

        assert tree.cursor_node.data == "Archive"


# ----------------------------------------------------------------------------
async def test_the_key_map_lists_the_new_keys_by_focus(scene):
    """Check 41. The list focused: ``/``, ``n`` once it applies, ``j,
    k``, ``g, G, Home, End`` and ``<``, ``>``, ``=``; the tree focused:
    Space, ``+, -`` and ``l`` and ``h``. Break: list the tree's keys
    whatever has the focus, or print Textual's names for them, and this
    goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("slash", *"x", "enter")
        await searched(pilot, app, scene, 2)
        mail.query_one("#messages").focus()
        await pilot.pause()
        here = dict(key_map(app, mail))["This screen"]
        keys = {keys for keys, _words in here}

        assert {"/", "n", "j, k", "g, G, Home, End", "<", ">", "="} <= keys
        assert "Space" not in keys
        assert not any("_" in each for each in keys)

        await on_tree(pilot, app, "Work")
        here = dict(key_map(app, mail))["This screen"]
        keys = {keys for keys, _words in here}

        assert {"Space", "+, -", "Right, l", "Left, h"} <= keys
        assert "s" not in keys


# ----------------------------------------------------------------------------
async def test_q_closes_the_key_map_and_leaves_the_app_running(scene):
    """The key map's own ``q`` closes it, as help's does in less and man;
    it no longer quits. Break: bind it to quit again and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)
        await pilot.press("q")
        await settle(pilot, lambda: isinstance(app.screen, MailScreen))

        assert app.is_running


# ----------------------------------------------------------------------------
def test_keys_are_written_as_a_person_writes_them():
    """Textual's names for the keys of this layer are never shown."""
    assert key_words("slash") == "/"
    assert key_words("greater_than_sign") == ">"
    assert key_words("less_than_sign") == "<"
    assert key_words("equals_sign") == "="
    assert key_words("ctrl+left") == "Ctrl+Left"
    assert key_words("ctrl+r") == "Ctrl+R"
    assert key_words("G") == "G"


# ----------------------------------------------------------------------------
async def test_the_filters_list_moves_on_j_and_k(scene):
    """Break: leave Filters' list on the arrows alone and this goes red."""
    scene.flow(folders=FOLDERS, filters=FILTERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        table = app.screen.query_one("#filters", DataTable)
        await settle(pilot, lambda: table.row_count >= 2)
        table.focus()
        await pilot.press("j")

        assert table.cursor_row == 1

        await pilot.press("k")

        assert table.cursor_row == 0
