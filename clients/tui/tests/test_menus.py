"""The frame of #584, against the stub API: the menu bar and its menus,
the two lines at the bottom, and Mail's folder tree, list and reader.

Most run at 80x24, the smallest terminal the TUI is held to; the tree's
opening state is checked at a wide one too.
"""

import re
import tomllib
from pathlib import Path

import pytest
from conftest import FILTERS as FILTER_LIST
from conftest import (
    LISTING,
    MESSAGE,
    digest,
    keep_settings,
    opened,
    reach,
    settle,
)
from mailctl_tui import prefs
from mailctl_tui.about import AboutScreen
from mailctl_tui.app import PasswordScreen
from mailctl_tui.change import ChangeScreen, PlaceScreen
from mailctl_tui.checks import CheckScreen, ConnectionCheck, ServersTest
from mailctl_tui.draftask import (
    DeleteDraftScreen,
    DeleteTooScreen,
    ForGood,
    KeepScreen,
    Question,
    SentAlreadyScreen,
    WithoutScreen,
)
from mailctl_tui.editor import EmptyTextScreen, KeptFileScreen
from mailctl_tui.find import FindScreen
from mailctl_tui.folders import FolderChangeScreen, FolderNameScreen
from mailctl_tui.frame import (
    CommandScreen,
    KeyMapScreen,
    MenuBar,
    MenuList,
    MenuScreen,
    menu_entries,
    menus_shown,
)
from mailctl_tui.offer import ADD, COMMANDS, FILTERS, MAIL, PLAN
from mailctl_tui.popup import (
    CeilingScreen,
    ErrorScreen,
    FolderAliasScreen,
    LimitScreen,
    Popup,
    ResetScreen,
    SetChangedScreen,
)
from mailctl_tui.remove import (
    DeleteLimitScreen,
    DeleteScopeScreen,
    DeleteScreen,
    MoveLimitScreen,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScopeScreen,
    MoveScreen,
    Scope,
    ScopeScreen,
    ToFolderScreen,
)
from mailctl_tui.render import header_block
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen
from mailctl_tui.settings import SaveSettingsScreen
from mailctl_tui.subfolder import SubfolderScreen
from mailctl_tui.tips import TIPS
from textual.command import CommandPalette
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
    """The menu bar on the first row, the band's line, the tip row and
    the status line on the last three, the tree shown at 80 columns, and
    the list over the reader. Break: start the tree hidden below 100
    columns, or drop the tip row while it is blank, and this goes red."""
    scene.flow(folders=FOLDERS, source=SOURCE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        mail = app.screen

        assert mail.query_one(MenuBar).region.y == 0
        assert bar(app).split()[:6] == [
            "Folder",
            "Message",
            "Search",
            "View",
            "Go",
            "Help",
        ]
        assert "F10 menus" in bar(app)
        assert mail.query_one("Notice").region.y == 22
        assert mail.query_one("#status-line").region.y == 23
        assert shown(app, "Notice") == TIPS[0].text()
        # The folder and the place in the list; not that it is unread,
        # which its row shows, nor the section or the account (#584).
        assert shown(app, "#place") == "INBOX.Lists  1 of 2"
        assert not mail.has_class("-tree-hidden")
        # No title row (#584): the list's headings are on the row under
        # the menu bar, and one plain line parts the list from the
        # message. Stacked, the middle's 20 rows share 8, 1 and 11.
        drawn = screen_text(app).splitlines()

        assert drawn[1].split() == ["-INBOX", "│", "Date", "From", "Subject"]
        assert not mail.query(".title")
        assert mail.query_one("#list-pane").region.height == 8
        assert set(drawn[9][11:].strip()) == {"─"}
        assert mail.query_one("#reader-pane").region.height == 11
        # The pane follows the highlight, the first message's (#584).
        await opened(pilot, app)

        assert "First line" in shown(app, "#body")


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

        # The inbox first, open on the folder listed (#584).
        assert names == ["INBOX", "INBOX.Lists", "INBOX.Sent", "Archive"]

        tree.move_cursor(tree.root.children[3])
        await pilot.press("enter")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)

    assert scene.params("mail.search") == [{}, {"folder": "Archive"}]


# ----------------------------------------------------------------------------
async def test_f10_opens_the_menus_and_an_entry_runs_its_command(scene):
    """F10 opens the menu of the pane with the focus, Message for the
    list; Down and Enter run the entry as its key does; the focus goes
    back to the list. Raw source is the message's source, escaped as the
    body is. Break: run the entry on the menu's own screen, or pass the
    source through unescaped, and this goes red."""
    scene.flow(folders=FOLDERS, source=SOURCE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await opened(pilot, app)
        await open_menu(pilot, app, "f10", "Message")

        assert "[Message]" in str(app.screen.under.query_one(MenuBar).render())
        assert entries(app)[0].startswith(">")
        assert "Open message" in entries(app)[0]
        assert "Filter mail like this message" in entries(app)[1]
        assert "[ ] Raw source" in entries(app)[2]

        await pilot.press("down", "down", "enter")
        await closed(pilot, app)
        mail = app.screen
        await settle(pilot, lambda: "Body" in shown(app, "#body"))

        assert mail.raw
        assert app.focused is mail.query_one("#messages")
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

        assert "raw source" not in shown(app, "#place")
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

        # The first entry's line, under the menu's top border.
        await pilot.click(MenuList, offset=(3, 1))
        await settle(pilot, lambda: isinstance(app.screen, KeyMapScreen))


# ----------------------------------------------------------------------------
def line_of(app, words: str) -> tuple[int, int]:
    """Where ``words`` are drawn on the screen: column and row."""
    for y, strip in enumerate(app.screen._compositor.render_strips()):
        line = "".join(segment.text for segment in strip)

        if words in line:
            return line.index(words), y

    raise AssertionError(f"{words!r} is not on the screen")


# ----------------------------------------------------------------------------
async def test_a_click_in_a_menu_runs_the_entry_drawn_there(scene):
    """A click runs the entry drawn where it lands; one on the border, on
    the line between two groups, or on an entry not usable now does
    nothing, and the menu stays open. Break: count the click's row from
    the border, as Textual's ``event.y`` does, and the click on the line
    between groups runs the theme under it, and the click on Raw source
    runs the entry under it, and this goes red (#584)."""
    scene.flow(folders=FOLDERS, source=SOURCE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        mail = app.screen
        theme = app.theme
        await app.run_action("menu('View')")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, MenuScreen)
                and app.screen.name_open == "View"
            ),
        )
        await pilot.pause()
        x, y = line_of(app, "Side by side")

        # The top border, over the first entry, and the line between the
        # groups, under Side by side.
        for row in (line_of(app, "Folder tree")[1] - 1, y + 1):
            await pilot.click(offset=(x, row))
            await pilot.pause(0.1)

            assert isinstance(app.screen, MenuScreen), row
            assert app.theme == theme

        await pilot.click(offset=(x, y))
        await closed(pilot, app)

        assert mail.side

        # An entry not usable now: nothing, the menu open.
        await app.run_action("menu('Message')")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, MenuScreen)
                and app.screen.name_open == "Message"
            ),
        )
        await pilot.pause()
        x, y = line_of(app, "Previous message")

        assert "(not now)" in entries(app)[y - 2]

        await pilot.click(offset=(x, y))
        await pilot.pause(0.1)

        assert isinstance(app.screen, MenuScreen)

        x, y = line_of(app, "Raw source")
        await pilot.click(offset=(x, y))
        await closed(pilot, app)
        await settle(pilot, lambda: mail.raw)

        assert not [
            params
            for params in scene.params("mail.search")
            if "build_filter" in params
        ]


# ----------------------------------------------------------------------------
async def test_a_menu_is_shown_only_where_the_view_can_use_it(scene):
    """Mail has Folder, Message and Search, Filters has none of them but
    has Filter; a menu's key where it is not shown says so. Break: show
    every menu everywhere and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)

        assert menus_shown(app, app.screen) == [
            "Folder",
            "Message",
            "Search",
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
            "Filter",
            "View",
            "Go",
            "Help",
        ]
        assert "Message" not in bar(app)
        assert "Mail" not in bar(app).split()

        await pilot.press("alt+m")
        await pilot.pause()

        assert not isinstance(app.screen, MenuScreen)
        assert "has nothing for this screen" in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_an_entry_not_usable_now_is_listed_and_says_why(scene):
    """While the message highlighted is still being read, Filter mail like
    this message is listed ``(not now)``; choosing it says why and sends
    nothing. Break: run it anyway and this goes red."""
    scene.flow(folders=FOLDERS, hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await open_menu(pilot, app, "alt+m", "Message")

        assert entries(app)[1].endswith("(not now)")

        await pilot.press("down", "enter")
        await closed(pilot, app)

        assert "the message is still being read" in shown(app, "Notice")

    assert all("like" not in params for params in scene.params("mail.search"))


# ----------------------------------------------------------------------------
async def test_the_go_menu_marks_the_section_shown(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await open_menu(pilot, app, "alt+g", "Go")
        lines = entries(app)

        assert any("(x) Go to Mail" in line and " 1" in line for line in lines)
        assert any("( ) Go to Filters" in line for line in lines)
        assert any("Quit" in line and " q" in line for line in lines)

        await pilot.press("escape")
        await closed(pilot, app)


# ----------------------------------------------------------------------------
def screen_text(app) -> str:
    """The screen up now as characters, the screens under an overlay
    included, one line a row."""
    return "\n".join(
        "".join(segment.text for segment in strip)
        for strip in app.screen._compositor.render_strips()
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("choice", ["terminal", "dark", "light", "no colour"])
@pytest.mark.parametrize(
    ("key", "overlay", "beside"),
    [
        ("f10", MenuScreen, "-INBOX"),
        ("ctrl+p", CommandPalette, "-INBOX"),
    ],
)
async def test_an_overlay_leaves_the_frame_under_it_on_screen(
    scene, monkeypatch, choice, key, overlay, beside
):
    """The operator's report of 2026-12-20: in the terminal's colours, the
    default theme, an open menu blanked every row but its own. The frame
    under an overlay stays drawn: the menu bar, what the overlay does not
    cover (a message or a folder), and the status line. Break: give the
    menu screen a background of the theme's own colour at any opacity,
    which an ANSI colour cannot have, and the menu case goes red in the
    terminal's colours and under NO_COLOR, which forces them."""
    if choice == "no colour":
        monkeypatch.setenv("NO_COLOR", "1")

    else:
        keep_settings(theme=choice)

    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await listed(pilot, app)
        await pilot.press(key)
        await settle(
            pilot,
            lambda: isinstance(app.screen, overlay) and app.screen.is_mounted,
        )
        await pilot.pause(0.3)
        drawn = screen_text(app)

        assert "F10 menus" in drawn.splitlines()[0]
        assert {"Folder", "View", "Help"} <= set(drawn.splitlines()[0].split())
        assert beside in drawn
        assert "INBOX.Lists  1 of 2" in drawn.splitlines()[-1]


# ----------------------------------------------------------------------------
def overlays() -> list[type]:
    """Every modal screen the TUI defines, found by walking the package,
    never listed by hand."""
    import importlib
    import inspect
    import pkgutil

    import mailctl_tui
    from textual.screen import ModalScreen

    found = []

    for module in pkgutil.iter_modules(mailctl_tui.__path__):
        if module.name == "__main__":
            # Importing it runs the app.
            continue

        loaded = importlib.import_module(f"mailctl_tui.{module.name}")

        for _name, value in inspect.getmembers(loaded, inspect.isclass):
            # A shape several popups share is never shown on its own.
            if (
                issubclass(value, ModalScreen)
                and value.__module__ == loaded.__name__
                and value
                not in (
                    CheckScreen,
                    ForGood,
                    Popup,
                    Question,
                    ScopeScreen,
                    ToFolderScreen,
                )
            ):
                found.append(value)

    return found


# Each overlay as the app opens one; a new overlay with none here fails.
OVERLAYS = {
    "KeepScreen": lambda _app: KeepScreen("Keep this reply?", "It is lost."),
    "DeleteTooScreen": lambda _app: DeleteTooScreen("10:02", "Drafts"),
    "DeleteDraftScreen": lambda _app: DeleteDraftScreen({}),
    "WithoutScreen": lambda _app: WithoutScreen({"any": True}, "Drafts"),
    "SentAlreadyScreen": lambda _app: SentAlreadyScreen("Sent", 5),
    "QuitScreen": lambda _app: QuitScreen("It is not kept."),
    "EmptyTextScreen": lambda _app: EmptyTextScreen(),
    "KeptFileScreen": lambda _app: KeptFileScreen("Why.", Path("/a/b.txt")),
    "MenuScreen": lambda app: MenuScreen(app.screen, "Folder"),
    "KeyMapScreen": lambda app: KeyMapScreen(app.screen),
    "CommandScreen": lambda app: CommandScreen(),
    "PasswordScreen": lambda app: PasswordScreen("Password"),
    "SaveSettingsScreen": lambda app: SaveSettingsScreen(
        prefs.plan_save(prefs.path(), app.prefs)
    ),
    "CantEditScreen": lambda app: CantEditScreen(
        {"name": "big-mail", "source": "# rule:[big-mail]"}
    ),
    "CeilingScreen": lambda app: CeilingScreen(
        "github", 612, 500, "in 'INBOX'"
    ),
    "SetChangedScreen": lambda app: SetChangedScreen("Can't save 'github'"),
    "ResetScreen": lambda app: ResetScreen("github"),
    "FolderAliasScreen": lambda app: FolderAliasScreen(
        "Spam", {"name": "Spam", "role": "junk"}
    ),
    "FindScreen": lambda app: FindScreen({}, (["INBOX"], [])),
    "LimitScreen": lambda app: LimitScreen("Delete", "Too many", "l", 612),
    "DeleteLimitScreen": lambda app: DeleteLimitScreen(612, 500),
    "DeleteScreen": lambda app: DeleteScreen({"count": 1}),
    "DeleteScopeScreen": lambda app: DeleteScopeScreen(
        Scope("d-1", {"count": 1}, 1), Scope("d-2", {"count": 2}, 0), True
    ),
    "MoveScreen": lambda app: MoveScreen({}, "INBOX", (["INBOX"], ["Lists"])),
    "MoveListedToScreen": lambda app: MoveListedToScreen(
        20, "INBOX", (["INBOX"], ["Lists"])
    ),
    "MoveListedScreen": lambda app: MoveListedScreen({"count": 20}),
    "MoveScopeScreen": lambda app: MoveScopeScreen(
        Scope("d-1", {"count": 1}, 1), Scope("d-2", {"count": 2}, 0), True
    ),
    "MoveLimitScreen": lambda app: MoveLimitScreen(612, 500),
    "SubfolderScreen": lambda app: SubfolderScreen(FOLDERS, "INBOX"),
    "AboutScreen": lambda app: AboutScreen(
        lambda: app.client.request("version")
    ),
    "ChangeScreen": lambda app: ChangeScreen(
        "Remove filter", ["Remove it?"], {}, "Remove it", "keep it"
    ),
    "PlaceScreen": lambda app: PlaceScreen(
        [("github", False), ("old-work", True)], 0, 1
    ),
    "FolderNameScreen": lambda app: FolderNameScreen(FOLDERS, "INBOX"),
    "FolderChangeScreen": lambda app: FolderChangeScreen(
        "New folder", ['Create "Lists"?'], "Create it", "create it"
    ),
    "ConnectionCheck": lambda app: ConnectionCheck(),
    "ServersTest": lambda app: ServersTest(),
    "ErrorScreen": lambda app: ErrorScreen(
        "Read the folders", "mailctl refused: no", "Ctrl+R tries again."
    ),
}

# Drawn opaque on purpose: the key map covers the screen in every theme.
OPAQUE = {"KeyMapScreen"}


# ----------------------------------------------------------------------------
async def test_every_overlay_is_see_through_where_it_means_to_be(scene):
    """In the terminal's colours, every overlay the TUI defines but the
    key map lets the screen under it show. Break: give an overlay a
    background of a theme colour at any opacity and this goes red; add
    one with no entry above and it goes red too."""
    found = overlays()

    assert {cls.__name__ for cls in found} == set(OVERLAYS)

    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await listed(pilot, app)

        for cls in found:
            app.push_screen(OVERLAYS[cls.__name__](app))
            await settle(
                pilot,
                lambda cls=cls: (
                    isinstance(app.screen, cls) and app.screen.is_mounted
                ),
            )
            see_through = app.screen.styles.background.a < 1

            assert see_through is (cls.__name__ not in OPAQUE), cls
            app.pop_screen()
            await listed(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_password_prompt_leaves_the_frame_under_it(scene):
    """The one overlay the API asks for: in the terminal's colours, the
    menu bar and the status line still show round the prompt."""
    scene.write(
        capabilities={}, filters=FILTER_LIST, password_sha256=digest("x")
    )
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.pause(0.3)
        drawn = screen_text(app).splitlines()

        assert "F10 menus" in drawn[0]
        assert drawn[-2].strip() == TIPS[0].text()


# ----------------------------------------------------------------------------
async def test_a_resize_closes_an_open_menu(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await open_menu(pilot, app, "f10", "Message")
        await pilot.resize_terminal(60, 20)
        await closed(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_flip_is_kept_and_survives_a_restart(scene, own_config):
    """``v`` puts the list beside the message and remembers it in the
    state file, not the settings file; a new run starts so, and choosing a
    theme keeps it too. Break: remember the theme alone and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        cursor = app.screen.query_one("#messages", DataTable)
        cursor.move_cursor(row=1)
        await pilot.press("v")
        await settle(pilot, lambda: app.screen.has_class("-side"))

        assert cursor.cursor_row == 1
        assert "Side by side. Kept for next time." in shown(app, "Notice")

        await app.run_action("theme('dark')")

    kept = tomllib.loads(prefs.state_path().read_text(encoding="utf-8"))

    assert kept["theme"] == "dark"
    assert kept["layout"] == "side"
    assert not prefs.path().exists()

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
    # The bad value is named, with what it may be.
    assert '"sideways"' in prefs.load(where).note
    assert '"stacked", "side"' in prefs.load(where).note


# ----------------------------------------------------------------------------
def test_every_keyed_command_of_a_view_is_in_a_menu():
    """What the mail view, the filters and the forms offer by a key is
    also in a menu, with that key. Break: leave a command out of the menus
    and this goes red."""
    missing = [
        f"{item.screen}: {item.action}"
        for item in COMMANDS
        if item.screen in (MAIL, FILTERS, ADD, PLAN)
        and (item.key is not None or item.menu_key is not None)
        and item.menu is None
        and not item.retired
        # Kept out of every menu on purpose (#529).
        and not item.key_only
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


# ----------------------------------------------------------------------------
def test_a_listed_date_takes_ten_columns_at_most():
    """The time today, the month and day this year, the date before; a
    value that is no ISO time is shown as it came, cut to ten."""
    from datetime import datetime

    from mailctl_tui.render import short_date

    now = datetime(2026, 12, 20, 12, 0)

    assert short_date("2026-12-20T09:14:00", now) == "09:14"
    assert short_date("2026-10-29T08:15:02", now) == "Oct 29"
    assert short_date("2025-11-02T10:00:00", now) == "2025-11-02"
    assert short_date("yesterday afternoon", now) == "yesterday "
    assert short_date(None, now) == ""


# ----------------------------------------------------------------------------
def test_a_sender_is_its_name_or_else_its_address():
    from mailctl_tui.render import sender

    assert sender("GitHub <noreply@github.com>") == "GitHub"
    assert sender("<noreply@github.com>") == "noreply@github.com"
    assert sender("ann@example.com") == "ann@example.com"
    assert "\x1b" not in sender("\x1b[2J")


# ############################################################################
# The readable view (#584)
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_readable_view_shows_the_headers_the_preferences_name(
    scene,
):
    """The headers named in the preferences, in their order, a header the
    message lacks left out; the raw view unchanged. Break: show every
    header, or the default four whatever is kept, and this goes red."""
    keep_settings(headers=["Subject", "List-Id", "Cc"])
    scene.flow(folders=FOLDERS, source=SOURCE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await pilot.press("enter")
        await opened(pilot, app)

        assert shown(app, "#headers").splitlines()[:2] == [
            "Subject: [repo] New issue",
            "List-Id: <repo.github.com>",
        ]
        assert "From" not in shown(app, "#headers")
        # List-Id is named, so the list is not said a second time.
        assert "List:" not in shown(app, "#headers")


# ----------------------------------------------------------------------------
def test_headers_that_are_no_list_of_names_fall_back_and_say_so(tmp_path):
    where = tmp_path / "tui.toml"
    where.write_text("headers = 3\n", encoding="utf-8")
    kept = prefs.load(where)

    assert kept.headers == list(prefs.HEADERS)
    assert "a list of header names" in kept.note


# ----------------------------------------------------------------------------
def test_a_long_address_list_is_cut_to_three_lines_with_a_count():
    """A To with dozens of addresses takes three lines and says how many
    more there are; Date is shown in local time. Break: show the value
    whole and this goes red."""
    from mailctl_tui.render import local_date

    many = ", ".join(f"Person {n} <p{n}@example.com>" for n in range(40))
    message = {
        "headers": [
            {"name": "To", "value": many},
            {"name": "Date", "value": "Wed, 17 Dec 2026 08:02:00 +0000"},
        ],
    }
    lines = header_block(message, ["To", "Date"], 60).splitlines()

    assert len(lines) == 4
    assert lines[0].startswith("To:   Person 0 <p0@example.com>")
    assert lines[2].rstrip().endswith("more")
    assert lines[3] == "Date: " + local_date("Wed, 17 Dec 2026 08:02:00 +0000")
    assert local_date("Wed, 17 Dec 2026 08:02:00 +0000")[:3] in ("Wed", "Thu")
    assert local_date("not a date") == "not a date"


# ----------------------------------------------------------------------------
def message_with(**headers: str) -> dict:
    """A message with ``headers``, ``_`` standing for ``-``, From first as
    mail often has it."""
    named = {"From": "Stranger <s@example.net>", **headers}

    return {
        "headers": [
            {"name": name.replace("_", "-"), "value": value}
            for name, value in named.items()
        ]
    }


# ----------------------------------------------------------------------------
def test_cc_is_shown_under_to_only_where_the_message_has_one():
    """Break: take Cc out of the default headers, or put it after From,
    and this goes red."""
    copied = message_with(
        Cc="me@example.com", To="team@example.com", Subject="Lunch"
    )

    assert header_block(copied, list(prefs.HEADERS), 60).splitlines() == [
        "To:      team@example.com",
        "Cc:      me@example.com",
        "From:    Stranger <s@example.net>",
        "Subject: Lunch",
    ]
    assert "Cc" not in header_block(
        message_with(To="me@example.com"), list(prefs.HEADERS), 60
    )


# ----------------------------------------------------------------------------
def test_a_long_cc_list_is_cut_to_three_lines_with_a_count():
    many = ", ".join(f"Person {n} <p{n}@example.com>" for n in range(40))
    lines = header_block(message_with(Cc=many), ["Cc"], 60).splitlines()

    assert len(lines) == 3
    assert lines[0].startswith("Cc: Person 0 <p0@example.com>")
    assert re.search(r"… and \d+ more$", lines[2])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("headers", "words"),
    [
        (
            {"List_Id": "Python Dev <python-dev.python.org>"},
            "Python Dev <python-dev.python.org>",
        ),
        (
            {"List_Id": '"Python Dev" <python-dev.python.org>'},
            "Python Dev <python-dev.python.org>",
        ),
        ({"List_Id": "<python-dev.python.org>"}, "python-dev.python.org"),
        ({"List_Id": "python-dev.python.org"}, "python-dev.python.org"),
        (
            {"List_Id": "<a.example>", "List_Post": "<mailto:b@example>"},
            "a.example",
        ),
        ({"List_Post": "<mailto:dev@python.org>"}, "dev@python.org"),
        (
            {
                "List_Post": "<https://example.org/post>, "
                "<MAILTO:dev%2Bx@python.org?subject=hello>"
            },
            "dev+x@python.org",
        ),
        ({"List_Id": " ", "List_Post": "<mailto:a@b.org>"}, "a@b.org"),
    ],
)
def test_a_mailing_list_is_named_after_the_headers(headers, words):
    """The list's description and identifier from List-Id, or the address
    to post to where there is no List-Id. Break: read List-Post first, or
    keep its mailto, and this goes red."""
    lines = header_block(message_with(**headers), ["From"], 60).splitlines()

    assert lines == ["From: Stranger <s@example.net>", f"List: {words}"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"List_Post": "NO"},
        {"List_Post": "NO (posting not allowed on this list)"},
        {"List_Post": "<https://example.org/post>"},
        {"List_Id": "<>"},
        {"List_Unsubscribe": "<mailto:leave@example.org>"},
    ],
)
def test_mail_naming_no_list_has_no_list_line(headers):
    """Break: show List-Post as it came, or read List-Unsubscribe, and
    this goes red."""
    assert "List" not in header_block(message_with(**headers), ["From"], 60)


# ----------------------------------------------------------------------------
def test_a_list_description_cannot_put_controls_on_the_screen():
    block = header_block(
        message_with(List_Id="Evil\x1b[2J\nFrom: boss <a.example>"), [], 60
    )

    assert block == "List: Evil\\x1b[2J From: boss <a.example>"


# ----------------------------------------------------------------------------
def test_the_old_default_headers_the_tui_wrote_get_the_new_default(tmp_path):
    """An earlier TUI wrote its default headers into the settings file, so
    that list is no choice of the user's; any other is, and stays. Break:
    take the file's list as it is and Cc never reaches that install."""
    where = tmp_path / "tui.toml"
    where.write_text(
        'headers = ["To", "From", "Subject", "Date"]\n', encoding="utf-8"
    )

    assert prefs.load(where).headers == ["To", "Cc", "From", "Subject", "Date"]

    where.write_text('headers = ["From", "To"]\n', encoding="utf-8")

    assert prefs.load(where).headers == ["From", "To"]


# ############################################################################
# Left and Right: the message before and after (#584, the fifth note)
# ############################################################################


# ----------------------------------------------------------------------------
async def test_left_and_right_go_to_the_message_before_and_after(scene):
    """From the list and from the message, Right highlights the message
    after the one highlighted and Left the one before, the pane following
    and the focus staying where it is; at either end they say so, and [
    and ] do nothing. Break: bind them on the list alone, and the
    message's half goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        mail = app.screen
        assert isinstance(mail, MailScreen)
        table = mail.query_one("#messages", DataTable)
        # The pane follows the first message highlighted (#584).
        await settle(pilot, lambda: mail.message.get("uid") == 41)
        await pilot.press("right")
        await settle(pilot, lambda: len(scene.params("mail.view")) == 2)

        assert scene.params("mail.view")[-1]["uid"] == 40
        assert table.cursor_row == 1
        assert table.has_focus

        await opened(pilot, app)
        await pilot.press("right")
        await pilot.pause(0.1)

        assert "this is the last; there are no more." in mail.note_words

        mail.query_one("#reader").focus()
        await pilot.press("left")
        await settle(pilot, lambda: len(scene.params("mail.view")) == 3)

        assert scene.params("mail.view")[-1]["uid"] == 41
        assert table.cursor_row == 0
        assert mail.query_one("#reader").has_focus

        await pilot.pause(0.2)
        await pilot.press("left")
        await pilot.pause(0.1)

        assert "this is the first message." in mail.note_words

        await pilot.press("right_square_bracket", "left_square_bracket")
        await pilot.pause(0.4)

        assert len(scene.params("mail.view")) == 3


# ----------------------------------------------------------------------------
async def test_the_message_menu_shows_left_and_right_where_they_step(scene):
    """The Message menu names Left and Right while the list or the message
    has the focus, and not while the tree does, where they open and close
    a folder. Break: give the entries a key of their own."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        mail = app.screen
        steps = {
            entry.command.description: entry.keys
            for entry in menu_entries(app, mail, "Message")
            if entry.command.action.endswith("s_message")
            or entry.command.action == "next_message"
        }

        assert steps == {"Previous message": "Left", "Next message": "Right"}

        mail.query_one("#tree").focus()
        await pilot.pause(0.1)
        steps = {
            entry.command.description: entry.keys
            for entry in menu_entries(app, mail, "Message")
            if entry.command.action.endswith("s_message")
            or entry.command.action == "next_message"
        }

        assert steps == {"Previous message": "", "Next message": ""}


# ----------------------------------------------------------------------------
async def test_the_raw_source_never_scrolls_sideways(scene):
    """The operator's fifth note: with Left and Right stepping, the
    message must not scroll sideways, so a long raw line wraps. Break:
    draw the source unwrapped, and this goes red."""
    long = {
        **SOURCE,
        "source": {
            **SOURCE["source"],
            "text": "X-Long: " + "y" * 300 + "\r\n\r\nBody",
        },
    }
    scene.flow(folders=FOLDERS, source=long)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await pilot.press("enter")
        await opened(pilot, app)
        await pilot.press("u")
        await settle(pilot, lambda: "Body" in shown(app, "#body"))
        await pilot.pause(0.2)

        assert app.screen.query_one("#reader").max_scroll_x == 0


# ----------------------------------------------------------------------------
async def test_the_raw_source_wraps_at_a_space(scene):
    """The operator, 2026-12-21: a message's raw source wraps at a space,
    so no word is cut; a run with no space wider than the pane is cut at
    its edge and shown whole across the lines; a line's leading spaces
    stay on its first line. At 80x24. Break: give the body
    ``text-wrap: nowrap`` and ``text-overflow: fold``, and this goes
    red."""
    words = " ".join(f"word{n:02d}abc" for n in range(30))
    run = "z" * 120
    long = {
        **SOURCE,
        "source": {
            **SOURCE["source"],
            "text": f"X-Long: {words}\r\n    {words}\r\n\r\n{run}",
        },
    }
    scene.flow(folders=FOLDERS, source=long)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)
        await pilot.press("enter")
        await opened(pilot, app)
        await pilot.press("u")
        await settle(pilot, lambda: run[:10] in shown(app, "#body"))
        await pilot.pause(0.2)
        body = app.screen.query_one("#body", Static)
        width = body.content_region.width
        # Each line as drawn, the body's padding of one column aside.
        lines = [
            "".join(segment.text for segment in strip)[1:].rstrip()
            for strip in body.render_lines(body.region.reset_offset)
        ]
        lines = [line for line in lines if line.strip()]

        assert all(len(line) <= width for line in lines)
        pieces = " ".join(lines).split()
        tail = [line for line in lines if line[:1] == "z"]

        assert pieces == ["X-Long:", *words.split(), *words.split(), *tail]
        indented = [line for line in lines if line.startswith(" ")]

        assert indented == [f"    {words}"[: len(indented[0])]]
        assert len(tail) == 2
        assert "".join(tail) == run


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["alt+g", "alt+m", "alt+v"])
async def test_a_menu_at_the_right_edge_keeps_its_border(scene, key):
    """Item 73 of #591. Break: leave the padding out of its width."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await listed(pilot, app)
        await pilot.press(key)
        await reach(pilot, app, MenuScreen)
        await pilot.wait_for_scheduled_animations()
        menu = app.screen.query_one(MenuList).region

        assert menu.right <= 60
        assert menu.x >= 0
