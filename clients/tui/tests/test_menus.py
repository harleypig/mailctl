"""The frame of #584, against the stub API: the menu bar and its menus,
the two lines at the bottom, and Mail's folder tree, list and reader.

Most run at 80x24, the smallest terminal the TUI is held to; the tree's
opening state is checked at a wide one too.
"""

import tomllib

from conftest import LISTING, MESSAGE, opened, settle
from mailctl_tui import prefs
from mailctl_tui.app import FIRST_HINT
from mailctl_tui.frame import KeyMapScreen, MenuBar, MenuScreen, menus_shown
from mailctl_tui.offer import ADD, COMMANDS, FILTERS, MAIL, PLAN
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from textual.widgets import DataTable, Static

SMALL = (80, 24)
WIDE = (140, 40)

FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [
        {"name": name, "subscribed": True}
        for name in ("INBOX", "INBOX.Lists", "INBOX.Sent", "Archive")
    ],
}

SOURCE = {
    "version": 2,
    "source": {
        "uid": 41,
        "folder": "INBOX.Lists",
        "uidvalidity": 1700,
        "size": 80,
        "truncated": False,
        "omitted": 0,
        "text": "From: GitHub <noreply@github.com>\r\n"
        "Subject: [repo] New [bold]issue[/]\r\n\r\nBody\x1b[2J",
    },
}


# ----------------------------------------------------------------------------
def shown(app, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


# ----------------------------------------------------------------------------
def bar(app) -> str:
    return str(app.screen.query_one(MenuBar).render())


# ----------------------------------------------------------------------------
def entries(app) -> list[str]:
    """The open menu's lines, as drawn."""
    from mailctl_tui.frame import MenuList

    return str(app.screen.query_one(MenuList).render()).splitlines()


# ----------------------------------------------------------------------------
async def listed(pilot, app) -> None:
    """Mail open, its folders read and the default folder listed."""
    await settle(
        pilot,
        lambda: (
            isinstance(app.screen, MailScreen)
            and app.screen.folders_read
            and bool(app.screen.listing)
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
async def closed(pilot, app) -> None:
    await settle(pilot, lambda: not isinstance(app.screen, MenuScreen))


# ----------------------------------------------------------------------------
async def test_the_frame_at_80x24(scene):
    """The menu bar on the first row, the notice and status lines on the
    last two, the tree hidden at 80 columns with the folder still named,
    and the list over the reader. Break: start the tree open, or drop the
    notice line while it is blank, and this goes red."""
    scene.flow(folders=FOLDERS, source=SOURCE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        mail = app.screen

        assert mail.query_one(MenuBar).region.y == 0
        assert bar(app).split()[:5] == [
            "Mail",
            "Message",
            "View",
            "Go",
            "Help",
        ]
        assert "F10 menus" in bar(app)
        assert mail.query_one("Notice").region.y == 22
        assert mail.query_one("#status-line").region.y == 23
        assert shown(app, "Notice") == FIRST_HINT
        assert shown(app, "#place").startswith("Mail  stub")
        assert mail.has_class("-tree-hidden")
        assert "'INBOX.Lists'" in shown(app, "#list-title")
        assert "t shows the folders" in shown(app, "#list-title")
        # Stacked: the list pane over the reader, the middle's 21 rows
        # shared 8 and 13.
        assert mail.query_one("#list-pane").region.height == 8
        assert mail.query_one("#reader-pane").region.height == 13
        assert "Choose a message" in shown(app, "#body")


# ----------------------------------------------------------------------------
async def test_the_tree_starts_open_when_wide_and_t_hides_it(scene):
    """Break: decide the tree by a fixed state and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await listed(pilot, app)
        mail = app.screen

        assert not mail.has_class("-tree-hidden")

        mail.query_one("#tree").focus()
        await pilot.pause()
        await pilot.press("t")
        await settle(pilot, lambda: mail.has_class("-tree-hidden"))

        # The tree had the focus, so the list has it now.
        assert app.focused is mail.query_one("#messages")

        await pilot.press("t")
        await settle(pilot, lambda: not mail.has_class("-tree-hidden"))


# ----------------------------------------------------------------------------
async def test_choosing_a_folder_lists_it(scene):
    """Enter on a folder in the tree lists that folder. Break: search the
    default folder whatever is chosen and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await listed(pilot, app)
        tree = app.screen.query_one("#tree")
        tree.focus()
        await pilot.pause()
        names = [node.data for node in tree.root.children]

        assert names == ["Archive", "INBOX"]

        tree.move_cursor(tree.root.children[0])
        await pilot.press("enter")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)

    assert scene.params("mail.search") == [{}, {"folder": "Archive"}]


# ----------------------------------------------------------------------------
async def test_f10_opens_the_menus_and_an_entry_runs_its_command(scene):
    """F10 opens the first menu, Right the next, Down and Enter run the
    entry as its key does; the focus goes back to the list. Raw source
    is the message's source, escaped as the body is. Break: run the entry
    on the menu's own screen, or pass the source through unescaped, and
    this goes red."""
    scene.flow(folders=FOLDERS, source=SOURCE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await pilot.press("enter")
        await opened(pilot, app)
        await open_menu(pilot, app, "f10", "Mail")
        await pilot.press("right")
        await settle(pilot, lambda: app.screen.name_open == "Message")

        assert "[Message]" in str(app.screen.under.query_one(MenuBar).render())
        assert entries(app)[0].startswith(">")
        assert "Filter mail like this message" in entries(app)[0]
        assert "[ ] Raw source" in entries(app)[1]

        await pilot.press("down", "enter")
        await closed(pilot, app)
        mail = app.screen
        await settle(pilot, lambda: "Body" in shown(app, "#body"))

        assert mail.raw
        assert app.focused is mail.query_one("#messages")
        assert "raw source" in shown(app, "#reader-title")
        assert "\\x1b[2J" in shown(app, "#body")
        assert "[bold]issue[/]" in shown(app, "#body")
        assert scene.params("mail.view")[-1] == {
            "uid": 41,
            "folder": "INBOX.Lists",
            "raw": True,
            "uidvalidity": 1700,
        }

        await pilot.press("u")
        await settle(pilot, lambda: not mail.raw)

        assert "readable" in shown(app, "#reader-title")
        assert "First line" in shown(app, "#body")


# ----------------------------------------------------------------------------
async def test_alt_and_a_letter_opens_its_menu_and_escape_runs_nothing(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        focused = app.focused
        await open_menu(pilot, app, "alt+v", "View")

        assert any("[ ] Side by side" in line for line in entries(app))

        await pilot.press("escape")
        await closed(pilot, app)

        assert not app.screen.side
        assert app.focused is focused


# ----------------------------------------------------------------------------
async def test_a_click_opens_a_menu_and_runs_an_entry(scene):
    """A click on a title opens its menu, on an entry runs it, and outside
    the menu closes it. Break: ignore the bar's clicks and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        menubar = app.screen.query_one(MenuBar)
        _name, start, _end = next(
            span for span in menubar.spans if span[0] == "Help"
        )
        await pilot.click(MenuBar, offset=(start + 1, 0))
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, MenuScreen)
                and app.screen.name_open == "Help"
            ),
        )
        await pilot.click(offset=(40, 15))
        await closed(pilot, app)

        await pilot.click(MenuBar, offset=(start + 1, 0))
        await settle(pilot, lambda: isinstance(app.screen, MenuScreen))
        from mailctl_tui.frame import MenuList

        await pilot.click(MenuList, offset=(3, 0))
        await settle(pilot, lambda: isinstance(app.screen, KeyMapScreen))


# ----------------------------------------------------------------------------
async def test_a_menu_is_shown_only_where_the_view_can_use_it(scene):
    """Mail has Message and View, Filters has neither but has Filters;
    a menu's key where it is not shown says so. Break: show every menu
    everywhere and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)

        assert menus_shown(app, app.screen) == [
            "Mail",
            "Message",
            "View",
            "Go",
            "Help",
        ]

        # Moving the focus between panes changes no menu.
        app.screen.query_one("#reader").focus()
        await pilot.pause()

        assert "Message" in bar(app)

        await pilot.press("2")
        await settle(pilot, lambda: isinstance(app.screen, FiltersScreen))
        await settle(pilot, lambda: app.screen.is_mounted)

        assert menus_shown(app, app.screen) == [
            "Filters",
            "View",
            "Go",
            "Help",
        ]
        assert "Message" not in bar(app)

        await pilot.press("alt+e")
        await pilot.pause()

        assert not isinstance(app.screen, MenuScreen)
        assert "has nothing for this screen" in shown(app, "#status")


# ----------------------------------------------------------------------------
async def test_an_entry_not_usable_now_is_listed_and_says_why(scene):
    """Before a message is open, Filter mail like this message is listed
    ``(not now)``; choosing it says why and sends nothing. Break: run it
    anyway and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await open_menu(pilot, app, "alt+e", "Message")

        assert entries(app)[0].endswith("(not now)")

        await pilot.press("enter")
        await closed(pilot, app)

        assert "no message is open" in shown(app, "#status")

    assert all("like" not in params for params in scene.params("mail.search"))


# ----------------------------------------------------------------------------
async def test_the_go_menu_marks_the_section_shown(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await open_menu(pilot, app, "alt+g", "Go")
        lines = entries(app)

        assert any("[x] Go to Mail" in line and " 1" in line for line in lines)
        assert any("[ ] Go to Filters" in line for line in lines)
        assert any("Quit" in line and " q" in line for line in lines)

        await pilot.press("escape")
        await closed(pilot, app)


# ----------------------------------------------------------------------------
async def test_a_resize_closes_an_open_menu(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await open_menu(pilot, app, "f10", "Mail")
        await pilot.resize_terminal(60, 20)
        await closed(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_flip_is_kept_and_survives_a_restart(scene, own_config):
    """``v`` puts the list beside the message and keeps it; a new run
    starts so, and choosing a theme keeps it too. Break: save the theme
    alone and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        cursor = app.screen.query_one("#messages", DataTable)
        cursor.move_cursor(row=1)
        await pilot.press("v")
        await settle(pilot, lambda: app.screen.has_class("-side"))

        assert cursor.cursor_row == 1
        assert "Kept in" in shown(app, "#status")

        await app.run_action("theme('dark')")

    kept = tomllib.loads(prefs.path().read_text(encoding="utf-8"))

    assert kept == {"theme": "dark", "layout": "side"}

    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await listed(pilot, again)

        assert again.screen.has_class("-side")


# ----------------------------------------------------------------------------
def test_a_spoilt_preference_leaves_the_others(tmp_path):
    """Break: fall back to every default on one bad value and this goes
    red, in both directions."""
    where = tmp_path / "tui.toml"
    where.write_text('theme = "plaid"\nlayout = "side"\n', encoding="utf-8")

    assert prefs.load(where).layout == "side"
    assert prefs.load(where).theme == "terminal"

    where.write_text('theme = "dark"\nlayout = "sideways"\n', encoding="utf-8")

    assert prefs.load(where).theme == "dark"
    assert prefs.load(where).layout == "stacked"


# ----------------------------------------------------------------------------
def test_every_keyed_command_of_a_view_is_in_a_menu():
    """What the mail view, the filters and the forms offer by a key is
    also in a menu, with that key. Break: leave a command out of the menus
    and this goes red."""
    missing = [
        f"{item.screen}: {item.action}"
        for item in COMMANDS
        if item.screen in (MAIL, FILTERS, ADD, PLAN)
        and (item.key is not None or item.enter)
        and item.menu is None
    ]

    assert missing == []


# ----------------------------------------------------------------------------
async def test_a_long_status_stays_one_line(scene):
    """Break: let the status line wrap and the panes move, so this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        before = app.screen.query_one("#reader-pane").region
        app.screen.show_status("x" * 300)
        app.notice = "y" * 300
        await pilot.pause()

        assert app.screen.query_one("#status").region.height == 1
        assert app.screen.query_one("Notice").region.height == 1
        assert app.screen.query_one("#reader-pane").region == before


# ----------------------------------------------------------------------------
async def test_a_listing_with_wide_characters_fits_its_pane(scene):
    """Break: cut the cells by characters rather than columns and a row
    runs past the pane."""
    listing = {
        **LISTING,
        "messages": [
            {
                **LISTING["messages"][0],
                "subject": "会議の議事録" * 6,
                "from": "Zoë 👩‍💻 <zoe@example.com>" * 3,
            }
        ],
    }
    scene.flow(folders=FOLDERS, listing=listing, message=MESSAGE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        table = app.screen.query_one("#messages", DataTable)
        widths = [column.width for column in table.columns.values()]

        assert sum(widths) + 2 * len(widths) <= table.size.width
