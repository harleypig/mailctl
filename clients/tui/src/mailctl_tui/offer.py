"""Every command the TUI offers, and the capability each needs.

The one list a key binding or a gated form option is built from, so
nothing reaches the screen without passing :func:`offered`. ``initialize``
returns the provider's capabilities; a command whose capability is absent
or false is hidden, as the CLI hides an option its provider does not
declare (CONVENTIONS *Providers*). Before ``initialize`` answers there are
no capabilities, so only the commands that need none are offered.
"""

from dataclasses import dataclass

from textual.binding import Binding

from .themes import NAMES as THEME_NAMES

__all__ = [
    "ACCOUNT",
    "ADD",
    "ANYWHERE",
    "APPLY",
    "COMMANDS",
    "ENTER",
    "FILTERS",
    "FOLDERS",
    "KEYS",
    "MAIL",
    "MENU",
    "MENUS",
    "PLAN",
    "SECTIONS",
    "STOPPED",
    "TREE",
    "Command",
    "bindings",
    "command",
    "enter_binding",
    "key_words",
    "offered",
    "widget_bindings",
]

# The screens a command belongs to. A command is offered on its own screen
# and nowhere else, but for one on ANYWHERE: the way out of the app, the
# sections, the key map and the command list, which no screen and no wait
# may take away (#502, #513).
FILTERS = "filters"
MAIL = "mail"
ADD = "add"
PLAN = "plan"
APPLY = "apply"
FOLDERS = "folders"
ACCOUNT = "account"
KEYS = "keys"
STOPPED = "stopped"
MENU = "menu"
ANYWHERE = "anywhere"

# The four sections, in the order of their number keys: each a Textual
# mode, with its own stack of screens. Mail is first, and the TUI opens
# on it.
SECTIONS: tuple[tuple[str, str], ...] = (
    ("mail", "Mail"),
    ("filters", "Filters"),
    ("folders", "Folders"),
    ("account", "Account"),
)

# The menus of the menu bar, in the order they stand, each with the key
# that opens it. A menu is on the bar only where the screen shown has an
# entry for it (#584); its key stays the same whatever else is shown. F10
# opens the first menu shown; Alt and a letter is a second way only, since
# a terminal sends it as Escape and the letter, which can arrive apart.
MENUS: tuple[tuple[str, str], ...] = (
    ("Mail", "alt+m"),
    ("Message", "alt+e"),
    ("Filters", "alt+f"),
    ("New filter", "alt+n"),
    ("Plan", "alt+p"),
    ("View", "alt+v"),
    ("Go", "alt+g"),
    ("Help", "alt+h"),
)


@dataclass(frozen=True)
class Command:
    """A command: the screen it is on, its key, the Textual action it
    runs, and the words the footer or the form shows for it.

    A command with no ``key`` is an option on a form, shown or hidden by
    the same test; on ANYWHERE, one only the command list offers.
    ``menu`` names the menu the command is listed in, if any, and
    ``enter`` that a keyless one is what Enter does where the focus is,
    so its menu entry shows Enter as its key. ``checked`` names the
    attribute of the screen that says whether a switch is on, for its
    menu entry's ``[x]``.
    ``requires`` names a key of ``initialize``'s ``capabilities`` that
    must be true; ``needs_action`` names an entry its ``actions`` list
    must hold. Either may be None. A command not ``shown`` works without
    a place in the footer. A ``priority`` key works over a modal and in a
    text field. ``path`` is the CLI's command path for the same
    operation, which the command list searches too.
    """

    screen: str
    key: str | None
    action: str
    description: str
    requires: str | None = None
    needs_action: str | None = None
    shown: bool = True
    priority: bool = False
    path: str | None = None
    menu: str | None = None
    enter: bool = False
    checked: str | None = None


# Escape stops what a screen waits on while it waits, and is Back the rest
# of the time: two commands on one key, of which only one is ever offered
# (``Gated.check_action``), so the footer names what Escape will do (#514).
COMMANDS: tuple[Command, ...] = (
    Command(
        FILTERS,
        "ctrl+r",
        "reload",
        "Reload",
        path="filter list",
        menu="Filters",
    ),
    Command(
        FILTERS,
        "x",
        "apply",
        "Apply to mail already here...",
        path="filter apply",
        menu="Filters",
    ),
    Command(FILTERS, "escape", "stop", "Stop", menu="Go"),
    Command(FILTERS, "escape", "back", "Back", menu="Go"),
    Command(MAIL, "s", "find", "Find...", path="mail search", menu="Mail"),
    Command(
        MAIL,
        "ctrl+r",
        "reload",
        "Search again",
        path="mail search",
        menu="Mail",
    ),
    Command(
        MAIL, None, "open_folder", "Open the folder", menu="Mail", enter=True
    ),
    Command(MAIL, None, "open", "Open the message", menu="Mail", enter=True),
    Command(
        MAIL,
        "a",
        "add_like",
        "Filter mail like this message",
        path="filter add --like",
        menu="Message",
    ),
    Command(MAIL, "u", "source", "Raw source", menu="Message", checked="raw"),
    Command(
        MAIL, "t", "tree", "Folder tree", menu="View", checked="tree_shown"
    ),
    Command(MAIL, "v", "flip", "Side by side", menu="View", checked="side"),
    # The folder column's width, by key as well as by dragging the line
    # right of it (#584).
    Command(
        MAIL, ">", "wider", "Wider folder column", shown=False, menu="View"
    ),
    Command(
        MAIL,
        "<",
        "narrower",
        "Narrower folder column",
        shown=False,
        menu="View",
    ),
    Command(
        MAIL,
        "=",
        "usual_width",
        "Usual folder width",
        shown=False,
        menu="View",
    ),
    Command(MAIL, "escape", "stop", "Stop", menu="Go"),
    Command(MAIL, "escape", "back", "Back", menu="Go"),
    Command(
        ADD,
        "ctrl+s",
        "plan",
        "Save filter...",
        path="filter add",
        menu="New filter",
    ),
    Command(ADD, "escape", "stop", "Stop", menu="Go"),
    Command(ADD, "escape", "back", "Back", menu="Go"),
    Command(ADD, None, "move_to", "Move it to", needs_action="fileinto"),
    Command(
        ADD,
        None,
        "create_folder",
        "Create the folder if it is missing",
        needs_action="fileinto",
    ),
    Command(
        ADD,
        None,
        "subscribe",
        "Show a folder it creates in webmail",
        requires="folder_visibility",
        needs_action="fileinto",
    ),
    Command(ADD, None, "mark_read", "Mark it read", needs_action="flag"),
    Command(
        ADD, None, "keep", "Keep it in the inbox too", needs_action="keep"
    ),
    Command(ADD, None, "discard", "Delete it", needs_action="discard"),
    Command(
        ADD, None, "no_stop", "Let later filters see it too", requires="stop"
    ),
    Command(ADD, None, "placement", "Where it goes", requires="ordering"),
    # Enter saves too, but only a plan with nothing to check first; once
    # saved, Enter applies the filter to mail already here and Escape is
    # Done; after a refused save Enter goes back (#584).
    Command(PLAN, "y", "save", "Save on the server", menu="Plan"),
    Command(PLAN, "enter", "save_now", "Save on the server", menu="Plan"),
    Command(
        PLAN, "v", "diff", "Show the change", menu="Plan", checked="diff_shown"
    ),
    Command(PLAN, "escape", "stop", "Stop", menu="Go"),
    Command(PLAN, "escape", "back", "Back", menu="Go"),
    Command(
        PLAN,
        "enter",
        "apply",
        "Apply it to mail already here...",
        path="filter apply",
        menu="Plan",
    ),
    Command(PLAN, "enter", "done", "Done", menu="Plan"),
    # Applying a filter to mail already here: y carries the plan out, and
    # Enter never does (#584 D7).
    Command(APPLY, "y", "apply", "Carry out the plan", menu="Plan"),
    Command(
        APPLY, "l", "raise_limit", "Raise the limit for this run", menu="Plan"
    ),
    Command(APPLY, "p", "replan", "Make a fresh plan", menu="Plan"),
    Command(APPLY, "escape", "stop", "Stop", menu="Go"),
    Command(APPLY, "escape", "back", "Back", menu="Go"),
    Command(FOLDERS, "escape", "back", "Back", menu="Go"),
    Command(ACCOUNT, "escape", "back", "Back", menu="Go"),
    Command(KEYS, "escape", "back", "Back"),
    Command(KEYS, "?", "back", "Close", shown=False),
    Command(KEYS, "q", "app.quit", "Quit", shown=False),
    Command(STOPPED, "ctrl+r", "restart", "Start it again"),
    # An open menu's own keys; Up, Down, Enter and Escape act in it, Left
    # and Right go to the menu beside it.
    Command(MENU, "escape", "close", "Close the menu"),
    Command(MENU, "up", "up", "Up"),
    Command(MENU, "down", "down", "Down"),
    Command(MENU, "enter", "choose", "Choose"),
    Command(MENU, "left", "beside(-1)", "Menu to the left"),
    Command(MENU, "right", "beside(1)", "Menu to the right"),
    *(
        Command(
            ANYWHERE,
            str(number),
            f"section('{name}')",
            f"Go to {words}",
            shown=False,
            menu="Go",
        )
        for number, (name, words) in enumerate(SECTIONS, 1)
    ),
    Command(ANYWHERE, "q", "quit", "Quit", shown=False, menu="Go"),
    Command(ANYWHERE, "?", "keys", "Keys", shown=False, menu="Help"),
    Command(
        ANYWHERE,
        "ctrl+p",
        "command_palette",
        "Commands",
        shown=False,
        menu="Help",
    ),
    Command(ANYWHERE, None, "show_tip", "Show a tip", menu="Help"),
    # The theme has no key of its own; the View menu and the command list
    # reach it (D16).
    *(
        Command(
            ANYWHERE,
            None,
            f"theme('{choice}')",
            f"Theme: {words}",
            menu="View",
        )
        for choice, words in THEME_NAMES.items()
    ),
    Command(ANYWHERE, "f10", "menu", "Menus", shown=False, priority=True),
    # F9 too, for a terminal that keeps F10 for its own menu.
    Command(ANYWHERE, "f9", "menu", "Menus", shown=False, priority=True),
    *(
        Command(
            ANYWHERE,
            key,
            f"menu('{name}')",
            f"The {name} menu",
            shown=False,
            priority=True,
        )
        for name, key in MENUS
    ),
    Command(
        ANYWHERE, "ctrl+q", "quit_now", "Quit", shown=False, priority=True
    ),
    Command(
        ANYWHERE, "ctrl+c", "quit_now", "Quit", shown=False, priority=True
    ),
)

# What Enter does where a widget acts on it: its own action, described for
# the footer and the key map (R2). Bound on the widget, so a field or a
# list keeps Enter while it has the focus.
ENTER: tuple[Command, ...] = (
    Command(MAIL, "enter", "submit", "Search"),
    Command(MAIL, "enter", "select_cursor", "Open"),
    Command(ADD, "enter", "submit", "Save filter..."),
)

# The folder tree's own keys, bound on the tree so they reach neither a
# text field nor the list (#584).
TREE: tuple[Command, ...] = (
    Command(MAIL, "space", "toggle_folder", "Open or close a folder"),
    Command(MAIL, "plus", "unfold", "Open a folder"),
    Command(MAIL, "minus", "fold", "Close a folder"),
    Command(MAIL, "right", "unfold_or_down", "Open a folder, or go into it"),
    Command(MAIL, "left", "fold_or_up", "Close a folder, or go up"),
)

# How a key is written for the user, where Textual's name is not it.
KEY_WORDS = {
    "space": "Space",
    "plus": "+",
    "minus": "-",
    "escape": "Esc",
    "question_mark": "?",
    "enter": "Enter",
    "f10": "F10",
    "f9": "F9",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
}


# ----------------------------------------------------------------------------
def offered(item: Command, capabilities: dict) -> bool:
    """Whether ``item`` is offered; a capability the provider does not
    name counts as not declared, and so does an ``actions`` that is not a
    list."""
    if item.requires is not None and (
        capabilities.get(item.requires) is not True
    ):
        return False

    if item.needs_action is not None:
        actions = capabilities.get("actions")

        return isinstance(actions, list) and item.needs_action in actions

    return True


# ----------------------------------------------------------------------------
def command(screen: str, action: str) -> Command:
    """The command ``action`` on ``screen``."""
    for item in COMMANDS:
        if item.screen == screen and item.action == action:
            return item

    raise KeyError(f"{screen}: {action}")


# ----------------------------------------------------------------------------
def bindings(screen: str) -> list[Binding]:
    """The key bindings of ``screen``, from the list and nothing else."""
    return [
        Binding(
            item.key,
            item.action,
            item.description,
            show=item.shown,
            priority=item.priority,
        )
        for item in COMMANDS
        if item.screen == screen and item.key is not None
    ]


# ----------------------------------------------------------------------------
def enter_binding(screen: str, action: str) -> list[Binding]:
    """The shown Enter binding of a widget on ``screen`` whose own
    ``action`` Enter runs, from :data:`ENTER`."""
    return [
        Binding(item.key, item.action, item.description)
        for item in ENTER
        if item.screen == screen and item.action == action and item.key
    ]


# ----------------------------------------------------------------------------
def widget_bindings(listed: tuple[Command, ...]) -> list[Binding]:
    """The bindings of a widget whose own keys are ``listed``."""
    return [
        Binding(item.key, item.action, item.description, show=False)
        for item in listed
        if item.key is not None
    ]


# ----------------------------------------------------------------------------
def key_words(key: str) -> str:
    """``key`` as the user reads it: ``ctrl+r`` is ``Ctrl+R``."""
    if key in KEY_WORDS:
        return KEY_WORDS[key]

    *modifiers, last = key.split("+")

    if not modifiers:
        return last

    return "+".join([*(part.capitalize() for part in modifiers), last.upper()])
