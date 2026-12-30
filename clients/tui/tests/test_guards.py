"""The two lines the TUI is held to (ADR 0009).

1. **It imports nothing from mailctl.** It is a client of the API, so
   every fact reaches it as a document across the process boundary.
   Every module of the package is walked, not listed, and an import of
   ``mailctl`` or anything under it, static or by name at run time, is
   refused. ``mailctl_tui`` is the TUI's own name and is not ``mailctl``.
2. **It offers only what ``initialize``'s capabilities allow.** Every key
   binding comes from ``offer.COMMANDS``, and a command whose capability
   the provider does not declare is hidden and will not run. The command
   list (``Ctrl+P``) lists only those commands: none of Textual's own, and
   none the provider withholds (D4, amending ADR 0009).

Each guard is seen to catch a planted violation, so neither passes for
reading nothing.
"""

import ast
from pathlib import Path

import mailctl_tui
import pytest
from conftest import CAPABILITIES, FILTERS, SIZE, reach, settle
from mailctl_tui import app as app_module
from mailctl_tui import frame as frame_module
from mailctl_tui.about import AboutScreen
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import MailctlApp, PasswordScreen, StoppedScreen
from mailctl_tui.apply import ApplyScreen, FiltersApplyScreen
from mailctl_tui.change import ChangeScreen, PlaceScreen
from mailctl_tui.checks import ConnectionCheck, ServersTest
from mailctl_tui.draftask import (
    DeleteDraftScreen,
    DeleteTooScreen,
    KeepScreen,
    SentAlreadyScreen,
    WithoutScreen,
)
from mailctl_tui.editor import EmptyTextScreen, KeptFileScreen
from mailctl_tui.filterview import FilterText
from mailctl_tui.find import FindField, FindName, FindScreen, FindValue
from mailctl_tui.folders import (
    FolderChangeScreen,
    FolderName,
    FolderNameScreen,
)
from mailctl_tui.frame import GatedCommands, KeyMapScreen, MenuScreen
from mailctl_tui.matches import HeaderName, MatchValue
from mailctl_tui.offer import (
    ANYWHERE,
    COMMANDS,
    ENTER,
    Command,
    offered,
)
from mailctl_tui.offer import FILTERS as FILTER_LIST
from mailctl_tui.popup import (
    CeilingScreen,
    ErrorScreen,
    FolderAliasScreen,
    ResetScreen,
    SetChangedScreen,
)
from mailctl_tui.remove import (
    DeleteLimitScreen,
    DeleteScopeScreen,
    DeleteScreen,
    MoveField,
    MoveLimitScreen,
    MoveListedField,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScopeScreen,
    MoveScreen,
)
from mailctl_tui.replyform import ReplyField, ReplyScreen
from mailctl_tui.replysend import QuitScreen, ReviewScreen
from mailctl_tui.screens import (
    AddScreen,
    FolderTree,
    FormField,
    Gated,
    MailScreen,
    MessageList,
    PlanScreen,
    Reader,
)
from mailctl_tui.sections import CantEditScreen, FilterList, FiltersScreen
from mailctl_tui.settings import SaveSettingsScreen
from mailctl_tui.subfolder import SubfolderName, SubfolderScreen
from textual.app import get_system_commands_provider
from textual.binding import Binding
from textual.command import CommandList, CommandPalette

PACKAGE = Path(mailctl_tui.__file__).parent

# What loads a module by its name, given as a string.
DYNAMIC_IMPORTS = {"import_module", "__import__"}


# ############################################################################
# 1. Nothing from mailctl
# ############################################################################


# ----------------------------------------------------------------------------
def is_mailctl(name: str) -> bool:
    return name == "mailctl" or name.startswith("mailctl.")


# ----------------------------------------------------------------------------
def mailctl_imports(source: str) -> list[str]:
    """Every ``mailctl`` module ``source`` imports, by line."""
    found = []

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]

        elif isinstance(node, ast.ImportFrom):
            # A relative import stays inside the TUI's own package.
            names = [node.module or ""] if node.level == 0 else []

        elif (
            isinstance(node, ast.Call)
            and (
                getattr(node.func, "id", None) in DYNAMIC_IMPORTS
                or getattr(node.func, "attr", None) in DYNAMIC_IMPORTS
            )
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            names = [node.args[0].value]

        else:
            continue

        found += [
            f"{node.lineno}: {name}" for name in names if is_mailctl(name)
        ]

    return found


# ----------------------------------------------------------------------------
def modules() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


# ----------------------------------------------------------------------------
def test_the_walk_reaches_every_module():
    names = {path.name for path in modules()}

    assert {"__init__.py", "app.py", "client.py", "offer.py"} <= names


# ----------------------------------------------------------------------------
def test_the_tui_imports_nothing_from_mailctl():
    found = {
        str(path.relative_to(PACKAGE)): imports
        for path in modules()
        if (imports := mailctl_imports(path.read_text(encoding="utf-8")))
    }

    assert found == {}


# ----------------------------------------------------------------------------
def test_the_import_guard_catches_each_kind_of_import():
    planted = "\n".join(
        [
            "import mailctl",
            "import os, mailctl.config",
            "from mailctl import api",
            "from mailctl.json_output import dumps",
            "importlib.import_module('mailctl.engine')",
            "__import__('mailctl')",
        ]
    )

    assert mailctl_imports(planted) == [
        "1: mailctl",
        "2: mailctl.config",
        "3: mailctl",
        "4: mailctl.json_output",
        "5: mailctl.engine",
        "6: mailctl",
    ]


# ----------------------------------------------------------------------------
def test_the_import_guard_lets_the_tuis_own_name_through():
    allowed = "\n".join(
        [
            "import mailctl_tui",
            "from mailctl_tui.offer import COMMANDS",
            "from . import client",
            "import mailctlx",
        ]
    )

    assert mailctl_imports(allowed) == []


# ############################################################################
# 2. Only what the capabilities allow
# ############################################################################


SCREENS = (
    ReplyScreen,
    ReviewScreen,
    DeleteDraftScreen,
    DeleteTooScreen,
    KeepScreen,
    SentAlreadyScreen,
    WithoutScreen,
    QuitScreen,
    EmptyTextScreen,
    KeptFileScreen,
    MailScreen,
    AddScreen,
    PlanScreen,
    ApplyScreen,
    FiltersApplyScreen,
    FiltersScreen,
    AccountScreen,
    KeyMapScreen,
    MenuScreen,
    StoppedScreen,
    SaveSettingsScreen,
    CantEditScreen,
    CeilingScreen,
    SetChangedScreen,
    ErrorScreen,
    FolderAliasScreen,
    ResetScreen,
    FindScreen,
    DeleteScreen,
    DeleteScopeScreen,
    DeleteLimitScreen,
    MoveScreen,
    MoveListedToScreen,
    MoveListedScreen,
    MoveScopeScreen,
    MoveLimitScreen,
    SubfolderScreen,
    AboutScreen,
    ChangeScreen,
    PlaceScreen,
    FolderNameScreen,
    FolderChangeScreen,
    ConnectionCheck,
    ServersTest,
)

# The widgets that bind keys to their own actions, and the screen each is
# on: Enter (offer.ENTER), and the keys a widget lists as its own
# (``OWN_KEYS``: the tree's, a list's, the message's).
ENTER_WIDGETS = {
    MessageList: "mail",
    FolderTree: "mail",
    Reader: "mail",
    FilterList: "filters",
    FilterText: "filters",
    FormField: "add",
    HeaderName: "add",
    MatchValue: "add",
    FindField: "find",
    FindName: "find",
    FindValue: "find",
    MoveField: "move",
    MoveListedField: "move-listed-to",
    FolderName: "folder-name",
    SubfolderName: "subfolder",
    ReplyField: "reply",
}


# ----------------------------------------------------------------------------
def screens_of(widget) -> set[str]:
    """The screens whose commands ``widget`` binds: the app binds the ones
    offered anywhere."""
    if issubclass(widget, MailctlApp):
        return {ANYWHERE}

    return {widget.SCREEN}


# ----------------------------------------------------------------------------
def stray_bindings(*classes) -> list[str]:
    """Every binding on ``classes`` that is not one of its own screen's
    commands, with that command's key, by class and key. A widget that
    binds Enter is held to ``offer.ENTER`` for its screen instead."""
    stray = []

    for widget in classes:
        if widget in ENTER_WIDGETS:
            listed = (*ENTER, *getattr(widget, "OWN_KEYS", ()))
            screens = {ENTER_WIDGETS[widget]}

        else:
            listed, screens = COMMANDS, screens_of(widget)

        commands = {
            (command.key, command.action)
            for command in listed
            if command.screen in screens
        }

        for binding in widget.BINDINGS:
            assert isinstance(binding, Binding)

            if (binding.key, binding.action) not in commands:
                stray.append(f"{widget.__name__}: {binding.key}")

    return stray


# ----------------------------------------------------------------------------
def test_every_binding_is_an_offered_command():
    assert stray_bindings(MailctlApp, *SCREENS, *ENTER_WIDGETS) == []


# ----------------------------------------------------------------------------
def test_the_enter_guard_catches_a_widgets_stray_binding():
    """A field binding another key than its Enter is stray. Break: skip
    the widgets in the walk and this goes red."""

    class Planted(FormField):
        BINDINGS = [  # noqa: RUF012 -- a class built to break the guard
            *FormField.BINDINGS,
            Binding("ctrl+d", "delete", "Delete"),
        ]

    ENTER_WIDGETS[Planted] = "add"

    try:
        assert stray_bindings(Planted) == ["Planted: ctrl+d"]

    finally:
        del ENTER_WIDGETS[Planted]


# ----------------------------------------------------------------------------
def test_every_screen_is_gated_and_named():
    """A screen outside ``Gated`` would run its keys untested."""
    screens = {widget.SCREEN for widget in SCREENS}

    assert all(issubclass(widget, Gated) for widget in SCREENS)
    assert {command.screen for command in COMMANDS} == screens | {ANYWHERE}


# ----------------------------------------------------------------------------
def test_the_binding_guard_catches_another_screens_command():
    """A key from the filter list bound on the search screen is stray
    there. Break: compare keys alone and this goes red."""

    class Planted(MailScreen):
        BINDINGS = [  # noqa: RUF012 -- a class built to break the guard
            *MailScreen.BINDINGS,
            Binding("ctrl+r", "reload_filters", "Reload"),
        ]

    assert stray_bindings(Planted) == ["Planted: ctrl+r"]


# ----------------------------------------------------------------------------
def test_the_binding_guard_catches_a_quit_key_on_a_screen():
    """The way out offered anywhere is the app's to bind; a screen binding
    it is stray. Break: let a screen bind the commands offered anywhere
    and this goes red."""

    class Planted(MailScreen):
        BINDINGS = [  # noqa: RUF012 -- a class built to break the guard
            *MailScreen.BINDINGS,
            Binding("ctrl+q", "quit_now", "Quit"),
        ]

    assert stray_bindings(Planted) == ["Planted: ctrl+q"]


# ----------------------------------------------------------------------------
def test_the_binding_guard_catches_a_stray_binding():
    class Planted(MailctlApp):
        BINDINGS = [  # noqa: RUF012 -- a class built to break the guard
            *MailctlApp.BINDINGS,
            Binding("m", "mark", "Mark"),
        ]

    assert stray_bindings(Planted) == ["Planted: m"]


# ----------------------------------------------------------------------------
def test_the_command_list_has_one_provider_the_gated_commands():
    """Textual's system commands would be offered from outside the list;
    no screen adds a provider of its own."""
    assert {GatedCommands} == MailctlApp.COMMANDS
    assert all(not getattr(widget, "COMMANDS", set()) for widget in SCREENS)


# ----------------------------------------------------------------------------
def test_the_password_screen_binds_only_its_own_cancel():
    """The one binding outside the list: a modal's way out, which offers
    no operation."""
    bindings = PasswordScreen.BINDINGS
    actions = [b.action for b in bindings if isinstance(b, Binding)]

    assert len(actions) == len(bindings)
    assert actions == ["decline"]


# ----------------------------------------------------------------------------
def test_offered_reads_the_capability_and_fails_closed():
    command = Command(FILTER_LIST, "m", "mark", "Mark", requires="mark")

    assert offered(command, {"mark": True})
    assert not offered(command, {"mark": False})
    assert not offered(command, {})
    assert not offered(command, {"mark": "yes"})
    assert offered(Command(FILTER_LIST, "r", "reload", "Reload"), {})


# ----------------------------------------------------------------------------
def test_offered_reads_the_actions_list_and_fails_closed():
    command = Command(
        FILTER_LIST, None, "move_to", "Move", needs_action="fileinto"
    )

    assert offered(command, {"actions": ["fileinto", "flag"]})
    assert not offered(command, {"actions": ["flag"]})
    assert not offered(command, {})
    assert not offered(command, {"actions": "fileinto"})


# ----------------------------------------------------------------------------
async def test_a_command_is_hidden_unless_its_capability_is_declared(
    scene, monkeypatch
):
    """A planted command needing ``mark``: absent from the footer and
    refused under a provider without it, present under one with it.

    Break: have ``check_action`` return True for every action and the
    first half goes red."""
    planted = Command(ANYWHERE, "w", "mark", "Mark", requires="mark")
    monkeypatch.setattr(app_module, "COMMANDS", (*COMMANDS, planted))

    class Planted(MailctlApp):
        BINDINGS = [  # noqa: RUF012 -- a class built to break the guard
            *MailctlApp.BINDINGS,
            Binding("w", "mark", "Mark"),
        ]
        marked = 0

        def action_mark(self) -> None:
            self.marked += 1

    for declared in (False, True):
        scene.write(capabilities={"mark": declared}, filters=FILTERS)
        app = scene.app(Planted)

        async with app.run_test(size=SIZE) as pilot:
            await settle(pilot, lambda app=app: app.filters is not None)
            await pilot.press("w")
            await pilot.pause()

            keys = {key for key, _binding in footer_keys(app)}

            assert ("w" in keys) is declared
            assert app.marked == (1 if declared else 0)


# ----------------------------------------------------------------------------
def footer_keys(app) -> list[tuple[str, object]]:
    """The keys the footer would show now: active and allowed."""
    shown = []

    for key, active in app.active_bindings.items():
        if active.enabled and active.binding.show:
            shown.append((key, active.binding))

    return shown


# ############################################################################
# 3. The command list offers only the gated commands
# ############################################################################


# ----------------------------------------------------------------------------
async def listed(pilot, app, query: str = "") -> list[str]:
    """What ``Ctrl+P`` lists over the screen up now, for ``query``."""
    await pilot.press("ctrl+p")
    await reach(pilot, app, CommandPalette)

    if query:
        await pilot.press(*query)

    found = app.screen.query_one(CommandList)
    await settle(pilot, lambda: found.option_count > 0)
    await pilot.pause(0.3)

    return [
        str(found.get_option_at_index(index).hit.text)
        for index in range(found.option_count)
    ]


# ----------------------------------------------------------------------------
def allowed(app, screen) -> set[str]:
    """The words of every command the list may offer over ``screen``: its
    own and the global ones, each offered under the capabilities."""
    return {
        command.description
        for command in COMMANDS
        if (
            command.key is not None
            or command.screen == ANYWHERE
            or command.listed
        )
        and command.screen in (ANYWHERE, getattr(screen, "SCREEN", None))
        and offered(command, app.capabilities)
    }


# ----------------------------------------------------------------------------
async def strays(scene, app_class=MailctlApp, query: str = "") -> list[str]:
    """Every entry ``Ctrl+P`` lists, on Mail and on Filters, that is not a
    gated command offered there, by screen."""
    app = scene.app(app_class)
    found = []

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.filters is not None)

        for key in ("1", "2"):
            await pilot.press(key)
            await pilot.pause(0.2)
            under = app.screen
            found += [
                f"{type(under).__name__}: {text}"
                for text in await listed(pilot, app, query)
                if text not in allowed(app, under)
            ]
            await pilot.press("escape")
            await pilot.pause(0.2)

    return found


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("query", ["", "e"])
async def test_the_command_list_lists_only_gated_commands(scene, query):
    """Offered, discovered with nothing typed, or searched."""
    scene.write(capabilities={"mark": False}, filters=FILTERS)

    assert await strays(scene, query=query) == []


# ----------------------------------------------------------------------------
async def test_the_command_list_guard_catches_a_system_command(scene):
    """Let Textual's system commands into ``Ctrl+P`` and the guard goes
    red. Break: drop the check that an entry is a gated command, and this
    goes red."""
    scene.write(capabilities={}, filters=FILTERS)

    class Planted(MailctlApp):
        COMMANDS = {  # noqa: RUF012 -- a class built to break the guard
            GatedCommands,
            get_system_commands_provider,
        }

    found = await strays(scene, Planted)

    assert found
    assert "MailScreen: Theme" in found, found


# ----------------------------------------------------------------------------
async def test_the_command_list_guard_catches_a_withheld_command(
    scene, monkeypatch
):
    """A command needing ``mark``, under a provider without it: listed
    only when the list stops asking the capabilities, and then the guard
    goes red."""
    planted = Command(ANYWHERE, "m", "mark", "Mark", requires="mark")
    monkeypatch.setattr(app_module, "COMMANDS", (*COMMANDS, planted))
    monkeypatch.setattr(frame_module, "COMMANDS", (*COMMANDS, planted))
    scene.write(capabilities={**CAPABILITIES, "mark": False}, filters=FILTERS)

    class Planted(MailctlApp):
        def action_mark(self) -> None:
            pass

    assert await strays(scene, Planted) == []

    monkeypatch.setattr(frame_module, "offered", lambda *_args: True)
    monkeypatch.setattr(app_module, "offered", lambda *_args: True)

    # And the TUI's own: the one that needs it (#527), and a new message.
    assert await strays(scene, Planted) == [
        "MailScreen: New message...",
    ] + [
        f"{screen}: {words}"
        for screen in ("MailScreen", "FiltersScreen")
        for words in ("When to mark mail read", "Mark")
    ]
