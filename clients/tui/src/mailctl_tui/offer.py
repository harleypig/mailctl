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
    "COMMANDS",
    "ENTER",
    "FILTERS",
    "FOLDERS",
    "KEYS",
    "MESSAGE",
    "PLAN",
    "SEARCH",
    "SECTIONS",
    "STOPPED",
    "Command",
    "bindings",
    "command",
    "enter_binding",
    "key_words",
    "offered",
]

# The screens a command belongs to. A command is offered on its own screen
# and nowhere else, but for one on ANYWHERE: the way out of the app, the
# sections, the key map and the command list, which no screen and no wait
# may take away (#502, #513).
FILTERS = "filters"
SEARCH = "search"
MESSAGE = "message"
ADD = "add"
PLAN = "plan"
FOLDERS = "folders"
ACCOUNT = "account"
KEYS = "keys"
STOPPED = "stopped"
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


@dataclass(frozen=True)
class Command:
    """A command: the screen it is on, its key, the Textual action it
    runs, and the words the footer or the form shows for it.

    A command with no ``key`` is an option on a form, shown or hidden by
    the same test; on ANYWHERE, one only the command list offers.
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


# Escape stops what a screen waits on while it waits, and is Back the rest
# of the time: two commands on one key, of which only one is ever offered
# (``Gated.check_action``), so the footer names what Escape will do (#514).
COMMANDS: tuple[Command, ...] = (
    Command(FILTERS, "ctrl+r", "reload", "Reload", path="filter list"),
    Command(FILTERS, "escape", "stop", "Stop"),
    Command(FILTERS, "escape", "back", "Back"),
    Command(SEARCH, "s", "find", "Search fields", path="mail search"),
    Command(SEARCH, "ctrl+r", "reload", "Search again", path="mail search"),
    Command(SEARCH, "escape", "stop", "Stop"),
    Command(SEARCH, "escape", "back", "Back"),
    Command(
        MESSAGE,
        "a",
        "add_like",
        "Add a filter like this",
        path="filter add --like",
    ),
    Command(MESSAGE, "escape", "stop", "Stop"),
    Command(MESSAGE, "escape", "back", "Back"),
    Command(
        ADD, "ctrl+s", "plan", "Show what would change", path="filter add"
    ),
    Command(ADD, "escape", "stop", "Stop"),
    Command(ADD, "escape", "back", "Back"),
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
    Command(PLAN, "y", "save", "Save it"),
    Command(PLAN, "escape", "stop", "Stop"),
    Command(PLAN, "escape", "back", "Back"),
    Command(PLAN, "enter", "done", "Done"),
    Command(FOLDERS, "escape", "back", "Back"),
    Command(ACCOUNT, "escape", "back", "Back"),
    Command(KEYS, "escape", "back", "Back"),
    Command(KEYS, "?", "back", "Close", shown=False),
    Command(KEYS, "q", "app.quit", "Quit", shown=False),
    Command(STOPPED, "ctrl+r", "restart", "Start it again"),
    *(
        Command(
            ANYWHERE,
            str(number),
            f"section('{name}')",
            f"Go to {words}",
            shown=False,
        )
        for number, (name, words) in enumerate(SECTIONS, 1)
    ),
    Command(ANYWHERE, "?", "keys", "Keys", shown=False),
    # The theme has no key of its own; the command list reaches it (D16).
    *(
        Command(ANYWHERE, None, f"theme('{choice}')", f"Theme: {words}")
        for choice, words in THEME_NAMES.items()
    ),
    Command(ANYWHERE, "ctrl+p", "command_palette", "Commands", shown=False),
    Command(ANYWHERE, "q", "quit", "Quit", shown=False),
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
    Command(SEARCH, "enter", "submit", "Search"),
    Command(SEARCH, "enter", "select_cursor", "Open"),
    Command(ADD, "enter", "submit", "Show what would change"),
)

# How a key is written for the user, where Textual's name is not it.
KEY_WORDS = {"escape": "Esc", "question_mark": "?", "enter": "Enter"}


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
def key_words(key: str) -> str:
    """``key`` as the user reads it: ``ctrl+r`` is ``Ctrl+R``."""
    if key in KEY_WORDS:
        return KEY_WORDS[key]

    *modifiers, last = key.split("+")

    if not modifiers:
        return last

    return "+".join([*(part.capitalize() for part in modifiers), last.upper()])
