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
    "ABOUT",
    "ACCOUNT",
    "ADD",
    "ANYWHERE",
    "APPLY",
    "CANT_EDIT",
    "CEILING",
    "CHANGE",
    "CHECK",
    "COMMANDS",
    "DELETE",
    "DRAFT_DELETE",
    "DRAFT_SENT",
    "DRAFT_TOO",
    "EMPTY_TEXT",
    "ENTER",
    "ERROR",
    "FILTERS",
    "FILTER_KEYS",
    "FILTER_STEPS",
    "FIND",
    "FOLDER_ALIAS",
    "FOLDER_CHANGE",
    "FOLDER_NAME",
    "KEEP",
    "KEPT_FILE",
    "KEYS",
    "LIST_KEYS",
    "MAIL",
    "MENU",
    "MENUS",
    "MESSAGE_STEPS",
    "MOVE",
    "PLACE",
    "PLAN",
    "QUIT_ASK",
    "READER_KEYS",
    "REPLY",
    "REPLY_REVIEW",
    "RESET",
    "SECTIONS",
    "SETTINGS",
    "SET_CHANGED",
    "STOPPED",
    "SUBFOLDER",
    "TREE",
    "WITHOUT",
    "Command",
    "bindings",
    "command",
    "enter_binding",
    "key_words",
    "list_keys",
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
ACCOUNT = "account"
KEYS = "keys"
SETTINGS = "settings"
CANT_EDIT = "cant-edit"
CEILING = "ceiling"
SET_CHANGED = "set-changed"
RESET = "reset"
FOLDER_ALIAS = "folder-alias"
ERROR = "error"
FIND = "find"
DELETE = "delete"
MOVE = "move"
MOVE_LISTED_TO = "move-listed-to"
MOVE_LISTED = "move-listed"
SUBFOLDER = "subfolder"
FOLDER_NAME = "folder-name"
FOLDER_CHANGE = "folder-change"
CHANGE = "filter-change"
PLACE = "filter-place"
REPLY = "reply"
REPLY_REVIEW = "reply-review"
KEEP = "keep"
DRAFT_TOO = "draft-too"
DRAFT_DELETE = "draft-delete"
DRAFT_SENT = "draft-sent"
WITHOUT = "save-without"
QUIT_ASK = "quit-ask"
EMPTY_TEXT = "empty-text"
KEPT_FILE = "kept-file"
ABOUT = "about"
CHECK = "check"
STOPPED = "stopped"
MENU = "menu"
ANYWHERE = "anywhere"

# The three sections, in the order of their number keys: each a Textual
# mode, with its own stack of screens. Mail is first, and the TUI opens
# on it.
SECTIONS: tuple[tuple[str, str], ...] = (
    ("mail", "Mail"),
    ("filters", "Filters"),
    ("account", "Account"),
)

# The menus of the menu bar, in the order they stand, each with the key
# that opens it, each named for what it acts on (#584, the operator's
# tree A). A menu is on the bar only where the screen shown has an entry
# for it; its key stays the same whatever else is shown. F10 opens the
# menu of the pane with the focus; Alt and a letter is a second way only,
# since a terminal sends it as Escape and the letter, which can arrive
# apart. Folder is Alt+O, for F is Filter's.
MENUS: tuple[tuple[str, str], ...] = (
    ("Folder", "alt+o"),
    ("Message", "alt+m"),
    ("Search", "alt+s"),
    ("Filter", "alt+f"),
    ("View", "alt+v"),
    ("Go", "alt+g"),
    ("Help", "alt+h"),
)

# The panes of Mail, for a menu entry whose key is the focused pane's.
TREE_PANE = "folder-pane"
LIST_PANE = "list-pane"
READER_PANE = "reader-pane"
# Filters' list, for Open filter's Enter, and the filter shown under it.
FILTER_LIST = "filters"
FILTER_PANE = "filter-pane"


@dataclass(frozen=True)
class Command:
    """A command: the screen it is on, its key, the Textual action it
    runs, and the words the footer or the form shows for it.

    A command with no ``key`` is an option on a form, shown or hidden by
    the same test; on ANYWHERE, one only the command list offers.
    ``menu`` names the menu the command is listed in, if any, and
    ``group`` its group there, a line drawn between two groups.
    ``menu_key`` is the key a keyless entry shows, bound on a widget
    rather than the screen, and ``pane`` the pane, or panes, that widget
    is in: the key is shown only while one of them has the focus, so the
    menu never says Enter does what it will not (#584). ``checked`` names
    the attribute of the screen that says whether a switch is on, for its
    menu entry's ``[x]``.
    ``requires`` names a key of ``initialize``'s ``capabilities`` that
    must be true; ``needs_action`` names an entry its ``actions`` list
    must hold. Either may be None. A command not ``shown`` works without
    a place in the footer. A ``priority`` key works over a modal and in a
    text field. ``path`` is the CLI's command path for the same
    operation, which the command list searches too. A ``retired`` key is
    kept for one release to say where its command went, and is listed
    nowhere. A ``key_only`` command is done by its key alone: the command
    list, where Enter would do it, leaves it out (#632). A ``listed`` one
    is a screen's with no ``key`` that the command list offers all the
    same (#636).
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
    group: int = 0
    menu_key: str | None = None
    pane: str | tuple[str, ...] | None = None
    checked: str | None = None
    retired: bool = False
    key_only: bool = False
    listed: bool = False


# ----------------------------------------------------------------------------
def scroll_keys(screen: str) -> tuple[Command, ...]:
    """The keys that scroll the words of the popup ``screen``: not ``j``
    and ``k``, since a popup takes letters as answers (#655)."""
    return (
        Command(screen, "up", "words('scroll_up')", "Up"),
        Command(screen, "down", "words('scroll_down')", "Down"),
        *(
            Command(screen, key, f"words('{way}')", described, shown=False)
            for key, way, described in (
                ("pageup", "page_up", "Up a page"),
                ("pagedown", "page_down", "Down a page"),
                ("home", "scroll_home", "Top"),
                ("end", "scroll_end", "Bottom"),
            )
        ),
    )


# Escape stops what a screen waits on while it waits, and is Back the rest
# of the time: two commands on one key, of which only one is ever offered
# (``Gated.check_action``), so the footer names what Escape will do (#514).
# TODO: #601 - keys (advanced): the key of each command
COMMANDS: tuple[Command, ...] = (
    # The highlighted filter, read whole: Enter on the list, which binds
    # it, so the menu shows it while the list has the focus (#584 D16).
    Command(
        FILTERS,
        None,
        "open",
        "Open filter",
        path="filter list",
        menu="Filter",
        menu_key="enter",
        pane=FILTER_LIST,
    ),
    # A filter from scratch, on the key that starts one on Mail (D20); and
    # the highlighted filter's own form, to change it (D21).
    Command(
        FILTERS,
        "a",
        "add",
        "Add a filter...",
        path="filter add",
        menu="Filter",
    ),
    Command(
        FILTERS,
        "e",
        "edit",
        "Edit filter...",
        path="filter add --replace",
        menu="Filter",
    ),
    # On or off, where it runs, and out of the set: each asks first (#521).
    Command(
        FILTERS,
        "t",
        "switch",
        "Filter on...",
        requires="disable",
        path="filter enable|disable",
        menu="Filter",
        checked="filter_on",
    ),
    Command(
        FILTERS,
        "m",
        "move_filter",
        "Move in the order...",
        requires="ordering",
        path="filter move",
        menu="Filter",
    ),
    Command(
        FILTERS,
        "x",
        "apply",
        "Apply to mail already here...",
        path="filter apply",
        menu="Filter",
    ),
    # The filter readable or as its code, on Mail's key for a message's
    # raw source and under its words (#584).
    Command(
        FILTERS, "u", "source", "Raw source", menu="Filter", checked="raw"
    ),
    # The next broken filter, wrapping (#584 D15): the ones the heading
    # counts.
    Command(
        FILTERS,
        "exclamation_mark",
        "next_finding",
        "Next broken filter",
        menu="Filter",
        group=1,
    ),
    # Mail's key for a message; "Remove", since "Delete" is what a filter
    # does to mail (#521).
    Command(
        FILTERS,
        "delete",
        "remove",
        "Remove filter...",
        path="filter remove",
        menu="Filter",
        group=2,
    ),
    Command(
        FILTERS,
        "ctrl+r",
        "reload",
        "Reload",
        path="filter list",
        menu="Filter",
        group=3,
    ),
    Command(FILTERS, "escape", "stop", "Stop", menu="Go", group=1),
    Command(FILTERS, "escape", "back", "Back", menu="Go", group=1),
    # The previous and next filter, Left and Right on the list and on the
    # filter shown under it (#584, the operator's fifth note).
    Command(
        FILTERS,
        None,
        "previous",
        "Previous filter",
        menu="Filter",
        group=1,
        menu_key="left",
        pane=(FILTER_LIST, FILTER_PANE),
    ),
    Command(
        FILTERS,
        None,
        "next",
        "Next filter",
        menu="Filter",
        group=1,
        menu_key="right",
        pane=(FILTER_LIST, FILTER_PANE),
    ),
    # The line between the list and the filter, by key as well as by
    # dragging it, as Mail's folder column (#584).
    Command(
        FILTERS,
        "plus",
        "taller",
        "Taller list",
        shown=False,
        menu="View",
    ),
    Command(
        FILTERS,
        "minus",
        "shorter",
        "Shorter list",
        shown=False,
        menu="View",
    ),
    Command(
        FILTERS,
        "=",
        "usual_height",
        "Usual list height",
        shown=False,
        menu="View",
    ),
    # Mail's Folder menu: what the tree does, Enter's entry keyed while the
    # tree has the focus (#584).
    Command(
        MAIL,
        None,
        "open_folder",
        "Open folder",
        menu="Folder",
        menu_key="enter",
        pane=TREE_PANE,
    ),
    Command(
        MAIL,
        None,
        "toggle_folder",
        "Open or close",
        menu="Folder",
        menu_key="space",
        pane=TREE_PANE,
    ),
    Command(MAIL, None, "open_all", "Open all folders", menu="Folder"),
    Command(MAIL, None, "close_all", "Close all folders", menu="Folder"),
    # What changes the folder the tree's cursor is on: their keys are the
    # tree's own (TREE), since e and w beside a message would read as the
    # message's (#526).
    Command(
        MAIL,
        None,
        "new_folder",
        "New folder...",
        path="folder create",
        menu="Folder",
        group=1,
        menu_key="N",
        pane=TREE_PANE,
        listed=True,
    ),
    Command(
        MAIL,
        None,
        "rename_folder",
        "Rename folder...",
        path="folder rename",
        menu="Folder",
        group=1,
        menu_key="e",
        pane=TREE_PANE,
        listed=True,
    ),
    Command(
        MAIL,
        None,
        "toggle_webmail",
        "Shown in webmail",
        requires="folder_visibility",
        path="folder subscribe|unsubscribe",
        menu="Folder",
        group=1,
        menu_key="w",
        pane=TREE_PANE,
        checked="webmail_shown",
        listed=True,
    ),
    # Reads the folders and the listing shown again; the name Filters'
    # Ctrl+R has.
    Command(
        MAIL,
        "ctrl+r",
        "reload",
        "Reload",
        path="folder list",
        menu="Folder",
        group=2,
    ),
    # The message highlighted, which the pane already shows: Enter on the
    # list goes into it, as Open filter does on Filters (#584).
    Command(
        MAIL,
        None,
        "open",
        "Open message",
        menu="Message",
        menu_key="enter",
        pane=LIST_PANE,
    ),
    Command(
        MAIL,
        "a",
        "add_like",
        "Filter mail like this message",
        path="filter add --like",
        menu="Message",
    ),
    Command(MAIL, "u", "source", "Raw source", menu="Message", checked="raw"),
    # Shows the message's folder, UID and UIDVALIDITY, and every header
    # whole, in the message pane.
    Command(
        MAIL,
        None,
        "every_header",
        "Every header",
        path="mail view",
        menu="Message",
        menu_key="h",
        pane=(LIST_PANE, READER_PANE),
        checked="every_header",
        listed=True,
    ),
    # Opening a message marks it read; this is how that is undone, or done
    # by hand (#519). r is Reply's.
    Command(
        MAIL,
        "U",
        "toggle_unread",
        "Unread",
        requires="mark",
        path="mail mark",
        menu="Message",
        checked="message_unread",
    ),
    Command(
        MAIL,
        "f",
        "toggle_flag",
        "Flagged",
        requires="mark",
        path="mail mark",
        menu="Message",
        checked="message_flagged",
    ),
    # Mail of the user's own, from anywhere in Mail (#542 - a new message).
    Command(
        MAIL,
        "c",
        "new_message",
        "New message...",
        requires="send",
        path="mail send",
        menu="Message",
        group=1,
    ),
    # In the folder for drafts alone (#544 - drafts).
    Command(
        MAIL,
        "e",
        "edit_draft",
        "Edit draft...",
        requires="send",
        path="mail draft show",
        menu="Message",
        group=1,
    ),
    # An answer to the message shown (#540 - reply). The last names the
    # address it goes from (``Gated.described``).
    Command(
        MAIL,
        "r",
        "reply",
        "Reply...",
        requires="send",
        path="mail reply",
        menu="Message",
        group=1,
    ),
    Command(
        MAIL,
        "R",
        "reply_all",
        "Reply to all...",
        requires="send",
        path="mail reply --to-all",
        menu="Message",
        group=1,
    ),
    Command(
        MAIL,
        "A",
        "reply_as",
        "Reply as the recipient...",
        requires="send",
        path="mail reply --as-recipient",
        menu="Message",
        group=1,
    ),
    # The message before or after the one highlighted, which the pane
    # follows: Left and Right on the list and on the message (#584, the
    # operator's fifth note).
    Command(
        MAIL,
        None,
        "previous_message",
        "Previous message",
        menu="Message",
        group=2,
        menu_key="left",
        pane=(LIST_PANE, READER_PANE),
    ),
    Command(
        MAIL,
        None,
        "next_message",
        "Next message",
        menu="Message",
        group=2,
        menu_key="right",
        pane=(LIST_PANE, READER_PANE),
    ),
    # The message highlighted, gone from its folder (#548). Whether a
    # delete moves it to the trash folder or is for good is the plan's to
    # say. A terminal may keep Shift+Delete for itself, so D does it too.
    Command(
        MAIL,
        "m",
        "move_message",
        "Move to folder...",
        path="mail move",
        menu="Message",
        group=3,
    ),
    # Every message in the list, as X deletes them (#647).
    Command(
        MAIL,
        "M",
        "move_listed",
        "Move all listed...",
        path="mail move",
        menu="Message",
        group=3,
    ),
    Command(
        MAIL,
        "delete",
        "delete",
        "Delete",
        path="mail delete",
        menu="Message",
        group=3,
    ),
    Command(
        MAIL,
        "D",
        "delete_for_good",
        "Delete for good...",
        path="mail delete --discard",
        menu="Message",
        group=3,
    ),
    Command(
        MAIL,
        "shift+delete",
        "delete_for_good",
        "Delete for good...",
        shown=False,
        path="mail delete --discard",
        menu="Message",
        group=3,
    ),
    # Every message in the list, as a search's results.
    Command(
        MAIL,
        "X",
        "delete_listed",
        "Delete all listed...",
        path="mail delete",
        menu="Message",
        group=3,
    ),
    # Search on vim's keys, the operator's choice (#584).
    Command(MAIL, "/", "find", "Find...", path="mail search", menu="Search"),
    Command(
        MAIL,
        "n",
        "search_again",
        "Search again",
        path="mail search",
        menu="Search",
    ),
    # What Down on the last message does, and the mouse's way to do it: no
    # key of its own to show (#623).
    Command(
        MAIL,
        None,
        "list_more",
        "List more messages",
        path="mail search",
        menu="Search",
        listed=True,
    ),
    # Escape leaves a search from the list and the tree; in the message it
    # goes to the list first, so no key shows there (#636).
    Command(
        MAIL,
        None,
        "leave_search",
        "Leave the search",
        path="mail search",
        menu="Search",
        menu_key="escape",
        pane=(TREE_PANE, LIST_PANE),
        listed=True,
    ),
    # Find's old key, for one release: it says where Find went.
    Command(
        MAIL, "s", "find_moved", "Find is / now", shown=False, retired=True
    ),
    Command(
        MAIL, "t", "tree", "Folder tree", menu="View", checked="tree_shown"
    ),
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
    Command(MAIL, "v", "flip", "Side by side", menu="View", checked="side"),
    Command(MAIL, "escape", "stop", "Stop", menu="Go", group=1),
    Command(MAIL, "escape", "back", "Back", menu="Go", group=1),
    Command(
        ADD,
        "ctrl+s",
        "plan",
        "Save filter...",
        path="filter add",
        menu="Filter",
    ),
    # A match row more, or the one with the focus gone (#584 D11): keys
    # neither a text field nor a drop-down takes.
    Command(ADD, "ctrl+n", "add_match", "Add a match", menu="Filter"),
    Command(ADD, "ctrl+y", "remove_match", "Remove this match", menu="Filter"),
    # Every field back as the filter was last saved, or as a new one's
    # form opened: one step, no undo history (#584).
    Command(ADD, "ctrl+o", "reset", "Reset the form...", menu="Filter"),
    Command(ADD, "escape", "stop", "Stop", menu="Go", group=1),
    Command(ADD, "escape", "back", "Back", menu="Go", group=1),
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
    Command(
        ADD, None, "discard", "Delete it for good", needs_action="discard"
    ),
    Command(
        ADD, None, "no_stop", "Let later filters see it too", requires="stop"
    ),
    Command(ADD, None, "placement", "Where it goes", requires="ordering"),
    # Enter saves too, but only a plan with nothing to check first; once
    # saved, Enter applies the filter to mail already here and Escape is
    # Done; after a refused save Enter goes back (#584). A filter that
    # deletes mail for good takes a capital Y instead, in no menu (#529).
    Command(PLAN, "y", "save", "Save on the server", menu="Filter"),
    Command(
        PLAN,
        "Y",
        "save_for_good",
        "Save a filter that deletes mail for good",
        key_only=True,
    ),
    Command(PLAN, "enter", "save_now", "Save on the server", menu="Filter"),
    Command(
        PLAN,
        "v",
        "diff",
        "Show the change",
        menu="Filter",
        checked="diff_shown",
    ),
    Command(PLAN, "escape", "stop", "Stop", menu="Go", group=1),
    Command(PLAN, "escape", "back", "Back", menu="Go", group=1),
    Command(
        PLAN,
        "enter",
        "apply",
        "Apply it to mail already here...",
        path="filter apply",
        menu="Filter",
    ),
    Command(PLAN, "enter", "done", "Done", menu="Filter"),
    # Escape once saved, under the word the overlay's button has: Back's
    # key, so it is bound as Back and only listed here.
    Command(
        PLAN, None, "done_saved", "Done", menu="Filter", menu_key="escape"
    ),
    # Applying a filter to mail already here: y carries the plan out, and
    # Enter never does (#584 D7). One that deletes mail for good takes its
    # count typed and then a capital Y, and is in no menu, where Enter or a
    # click would do it (#632).
    Command(APPLY, "y", "apply", "Carry out the plan", menu="Filter"),
    Command(
        APPLY,
        "Y",
        "apply_for_good",
        "Delete the mail for good",
        key_only=True,
    ),
    Command(
        APPLY,
        "l",
        "raise_limit",
        "Raise the limit for this run",
        menu="Filter",
    ),
    Command(APPLY, "p", "replan", "Make a fresh plan", menu="Filter"),
    Command(APPLY, "escape", "stop", "Stop", menu="Go", group=1),
    Command(APPLY, "escape", "back", "Back", menu="Go", group=1),
    Command(ACCOUNT, "escape", "back", "Back", menu="Go", group=1),
    # The checks have keys here alone; c and t are other commands' on the
    # other sections, where Help has both below, keyless (#527).
    Command(
        ACCOUNT,
        "c",
        "check_connection",
        "Check the connection",
        path="config test",
        menu="Help",
        group=1,
    ),
    Command(
        ACCOUNT,
        "t",
        "test_servers",
        "Test the servers",
        path="server test",
        menu="Help",
        group=1,
    ),
    # q closes the key map, as it closes less and man's help; Ctrl+Q
    # still quits from it.
    Command(KEYS, "escape", "back", "Back"),
    Command(KEYS, "?", "back", "Close", shown=False),
    Command(KEYS, "q", "back", "Close", shown=False),
    # Saving the settings in force into the settings file (#584).
    Command(SETTINGS, "y", "save", "Save"),
    Command(SETTINGS, "escape", "back", "Cancel"),
    # Why a filter cannot be edited, over Filters; Enter presses its
    # button (#584).
    Command(CANT_EDIT, "escape", "back", "Close"),
    # An apply over the message limit, and a save refused because the
    # filter set changed since it was planned: popups as can't-edit's is,
    # the first offering the limit raised, on the plan's own key (#584).
    Command(CEILING, "escape", "back", "Close"),
    Command(CEILING, "l", "raise_limit", "Raise the limit for this run"),
    Command(SET_CHANGED, "escape", "back", "Close"),
    # Asked before the form's changes are thrown away.
    Command(RESET, "escape", "back", "Close"),
    Command(RESET, "y", "reset", "Reset the form"),
    # Asked before a filter creates a folder under a name the mail server
    # gives one of its own (#616).
    Command(FOLDER_ALIAS, "escape", "back", "Close"),
    Command(FOLDER_ALIAS, "y", "create", "Create it anyway"),
    # A request that failed where only the user can go on (#584).
    Command(ERROR, "escape", "back", "Close"),
    # Where the failure can mean a server is not answering (#527).
    Command(ERROR, "c", "check", "Check the connection"),
    *scroll_keys(ERROR),
    # A reply or a new message being written (#540 - reply). F10 opens the
    # menu from inside its text, where ? is a letter.
    Command(REPLY, "ctrl+s", "review", "Review...", menu="Message"),
    # Its own key too in a text field, where Delete does the same (#544).
    Command(
        REPLY,
        "ctrl+d",
        "save_draft",
        "Save as a draft",
        path="mail draft save",
        menu="Message",
    ),
    Command(REPLY, "ctrl+e", "edit", "Edit in your editor", menu="Message"),
    # The text box's own key too; how the quoted original is dropped.
    Command(
        REPLY,
        "f7",
        "select_text",
        "Select all the text",
        shown=False,
        menu="Message",
    ),
    Command(REPLY, "escape", "stop", "Stop", menu="Message", group=1),
    Command(REPLY, "escape", "back", "Cancel", menu="Message", group=1),
    Command(
        REPLY,
        None,
        "delete_draft",
        "Delete this draft...",
        path="mail draft discard",
        menu="Message",
        group=1,
        listed=True,
    ),
    # The whole of it before it goes, then what became of it. Sending is in
    # no menu and not in the command list, where Enter would do it; Y is
    # for one that may already have been sent once.
    Command(REPLY_REVIEW, "y", "send", "Send", key_only=True),
    Command(REPLY_REVIEW, "Y", "send_again", "Send anyway", key_only=True),
    Command(
        REPLY_REVIEW,
        "p",
        "again",
        "Review it and send again",
        menu="Message",
    ),
    Command(REPLY_REVIEW, "f", "fix", "Change the address", menu="Message"),
    Command(
        REPLY_REVIEW, "c", "check", "Check the connection", menu="Message"
    ),
    Command(
        REPLY_REVIEW,
        "escape",
        "try_to_stop",
        "Try to stop",
        menu="Message",
        group=1,
    ),
    Command(REPLY_REVIEW, "escape", "stop", "Stop", menu="Message", group=1),
    Command(REPLY_REVIEW, "escape", "back", "Back", menu="Message", group=1),
    Command(REPLY_REVIEW, "enter", "done", "Done", shown=False),
    # What was written would be lost, or part of a draft, or the draft for
    # good, which takes a capital Y as mail deleted for good does (#544); or
    # an editor left the text empty: each asks.
    Command(KEEP, "escape", "back", "Keep writing"),
    Command(KEEP, "n", "back", "Keep writing", shown=False),
    Command(KEEP, "s", "save", "Save as a draft"),
    Command(KEEP, "d", "discard", "Discard"),
    Command(DRAFT_TOO, "escape", "back", "Keep writing"),
    Command(DRAFT_TOO, "n", "back", "Keep writing", shown=False),
    Command(DRAFT_TOO, "k", "keep", "Keep the saved draft"),
    Command(DRAFT_TOO, "Y", "delete", "Delete for good"),
    Command(DRAFT_TOO, "y", "not_that", "Says which key", shown=False),
    Command(DRAFT_DELETE, "escape", "back", "Close"),
    Command(DRAFT_DELETE, "n", "back", "Close", shown=False),
    Command(DRAFT_DELETE, "Y", "delete", "Delete for good"),
    Command(DRAFT_DELETE, "y", "not_that", "Says which key", shown=False),
    Command(DRAFT_SENT, "escape", "back", "Close"),
    Command(WITHOUT, "escape", "back", "Keep writing"),
    Command(WITHOUT, "n", "back", "Keep writing", shown=False),
    Command(WITHOUT, "y", "without", "Save without it"),
    # ``y`` is for a send under way alone.
    Command(QUIT_ASK, "escape", "back", "Stay"),
    Command(QUIT_ASK, "n", "back", "Stay", shown=False),
    Command(QUIT_ASK, "y", "leave", "Quit"),
    Command(QUIT_ASK, "s", "save", "Save as a draft and quit"),
    Command(QUIT_ASK, "d", "discard", "Quit without saving"),
    Command(EMPTY_TEXT, "escape", "back", "Keep the text"),
    Command(EMPTY_TEXT, "n", "back", "Keep the text", shown=False),
    Command(EMPTY_TEXT, "y", "empty", "Use the empty text"),
    Command(KEPT_FILE, "escape", "back", "Close"),
    # Mail's search form, on the filter form's keys where they do the same;
    # clearing lists the folder whole (#584).
    Command(FIND, "escape", "back", "Close"),
    # While a value picked from the message is read (#639).
    Command(FIND, "escape", "stop", "Stop"),
    Command(FIND, "ctrl+s", "search", "Search"),
    Command(FIND, "ctrl+l", "clear", "Clear the search"),
    Command(FIND, "ctrl+n", "add_match", "Add a match"),
    Command(FIND, "ctrl+y", "remove_match", "Remove this match"),
    # Asked before mail is deleted for good, or every message listed is;
    # and the folder to move one to (#548). For good takes a capital Y, so
    # that Shift is held to do what cannot be undone; the popup offers the
    # one of the two that is its own.
    Command(DELETE, "escape", "back", "Close"),
    Command(DELETE, "n", "back", "Close", shown=False),
    Command(DELETE, "y", "delete", "Delete"),
    Command(DELETE, "Y", "delete_for_good", "Delete for good"),
    Command(MOVE, "escape", "back", "Close"),
    # The folder to move every message listed to, then which of them go. A
    # move loses nothing, so a lower-case y is enough for any of it (#647).
    Command(MOVE_LISTED_TO, "escape", "back", "Close"),
    Command(MOVE_LISTED, "escape", "back", "Close"),
    Command(MOVE_LISTED, "n", "back", "Close", shown=False),
    Command(MOVE_LISTED, "y", "move", "Move"),
    # A new folder inside another, for the filter form (#634).
    Command(SUBFOLDER, "escape", "back", "Close"),
    # A folder named, to create or rename it from the tree; and the
    # question mailctl's plan for it asks, whose words scroll (#526).
    Command(FOLDER_NAME, "escape", "back", "Close"),
    Command(FOLDER_CHANGE, "escape", "back", "Close"),
    Command(FOLDER_CHANGE, "y", "carry_out", "Do it"),
    *scroll_keys(FOLDER_CHANGE),
    # Asked before a filter is turned on or off, removed or moved; and the
    # place to move it to, chosen by carrying it through the list (#521).
    Command(CHANGE, "escape", "back", "Close"),
    Command(CHANGE, "y", "carry_out", "Do it"),
    Command(PLACE, "escape", "back", "Close"),
    Command(PLACE, "up", "carry(-1)", "Up"),
    Command(PLACE, "k", "carry(-1)", "Up", shown=False),
    Command(PLACE, "down", "carry(1)", "Down"),
    Command(PLACE, "j", "carry(1)", "Down", shown=False),
    Command(PLACE, "home", "first", "First"),
    Command(PLACE, "g", "first", "First", shown=False),
    Command(PLACE, "end", "last", "Last"),
    Command(PLACE, "G", "last", "Last", shown=False),
    Command(PLACE, "enter", "show", "Show the change"),
    # Help's About, which scrolls where it is taller than the
    # terminal (#612).
    Command(ABOUT, "escape", "back", "Close"),
    *scroll_keys(ABOUT),
    # The check of the connection and the test of the servers: Escape stops
    # one still running, and Ctrl+R runs it again (#527).
    Command(CHECK, "escape", "back", "Close"),
    Command(CHECK, "ctrl+r", "again", "Run it again"),
    *scroll_keys(CHECK),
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
    Command(ANYWHERE, "q", "quit", "Quit", shown=False, menu="Go", group=1),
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
    Command(ANYWHERE, None, "about", "About", menu="Help"),
    Command(
        ANYWHERE,
        None,
        "check_connection",
        "Check the connection",
        path="config test",
        menu="Help",
        group=1,
    ),
    Command(
        ANYWHERE,
        None,
        "test_servers",
        "Test the servers",
        path="server test",
        menu="Help",
        group=1,
    ),
    # The theme has no key of its own; the View menu and the command list
    # reach it (D16).
    *(
        Command(
            ANYWHERE,
            None,
            f"theme('{choice}')",
            f"Theme: {words}",
            menu="View",
            group=1,
        )
        for choice, words in THEME_NAMES.items()
    ),
    Command(
        ANYWHERE,
        None,
        "mark_when",
        "When to mark mail read",
        requires="mark",
        menu="View",
        group=2,
    ),
    Command(
        ANYWHERE,
        None,
        "save_settings",
        "Save settings to file...",
        menu="View",
        group=2,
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
# TODO: #601 - keys (advanced): what Enter does
ENTER: tuple[Command, ...] = (
    Command(FIND, "enter", "submit", "Search"),
    Command(MOVE, "enter", "submit", "Move it there"),
    Command(MOVE_LISTED_TO, "enter", "submit", "Use this folder"),
    Command(SUBFOLDER, "enter", "submit", "Use this folder"),
    Command(FOLDER_NAME, "enter", "submit", "Show what it does"),
    Command(MAIL, "enter", "select_cursor", "Open"),
    Command(ADD, "enter", "submit", "Save filter..."),
    Command(REPLY, "enter", "submit", "Next field"),
)

# A list's own keys, on vim's habit as well as the arrows' (#584): bound
# on the list, so a text field keeps the letters. The same words for two
# keys list them together in the key map.
DOWN_UP = "Down and up a row"
FIRST_LAST = "First and last row"


# ----------------------------------------------------------------------------
def list_keys(screen: str) -> tuple[Command, ...]:
    """The keys of a list of rows on ``screen``: a table's. Textual's own
    Home and End go to a table's first and last column, which a list of
    rows has no use for."""
    return (
        Command(screen, "j", "cursor_down", DOWN_UP),
        Command(screen, "k", "cursor_up", DOWN_UP),
        Command(screen, "g", "scroll_top", FIRST_LAST),
        Command(screen, "G", "scroll_bottom", FIRST_LAST),
        Command(screen, "home", "scroll_top", FIRST_LAST),
        Command(screen, "end", "scroll_bottom", FIRST_LAST),
    )


# ----------------------------------------------------------------------------
def step_keys(screen: str, noun: str, suffix: str = "") -> tuple[Command, ...]:
    """Left and Right on a list, or on what it shows, for the ``noun``
    before and after: the screen's own commands, bound on the widget so
    that a text field keeps them (#584)."""
    return (
        Command(
            screen, "left", f"screen.previous{suffix}", f"Previous {noun}"
        ),
        Command(screen, "right", f"screen.next{suffix}", f"Next {noun}"),
    )


# Mail's list's keys, and the message's steps.
MESSAGE_STEPS = step_keys(MAIL, "message", "_message")
# Not the screen's key: in the tree, h closes a folder (#624).
EVERY_HEADER = Command(MAIL, "h", "screen.every_header", "Every header")
# TODO: #601 - keys (advanced): the message list's
LIST_KEYS = (
    *list_keys(MAIL),
    *MESSAGE_STEPS,
    EVERY_HEADER,
)


# ----------------------------------------------------------------------------
def reader_keys(screen: str) -> tuple[Command, ...]:
    """The keys of text to read on ``screen``: a line at a time, and its
    top and bottom."""
    return (
        Command(screen, "j", "scroll_down", "Down and up a line"),
        Command(screen, "k", "scroll_up", "Down and up a line"),
        Command(screen, "g", "scroll_home", "Top and bottom"),
        Command(screen, "G", "scroll_end", "Top and bottom"),
    )


# The message's own keys, and the filter shown's; each steps as its list
# does.
FILTER_STEPS = step_keys(FILTERS, "filter")
# TODO: #601 - keys (advanced): the message's
READER_KEYS = (*reader_keys(MAIL), *MESSAGE_STEPS, EVERY_HEADER)
# TODO: #601 - keys (advanced): the filter's
FILTER_KEYS = (*reader_keys(FILTERS), *FILTER_STEPS)

# The folder tree's own keys, bound on the tree so they reach neither a
# text field nor the list (#584).
# TODO: #601 - keys (advanced): the folder tree's
TREE: tuple[Command, ...] = (
    Command(MAIL, "space", "toggle_folder", "Open or close a folder"),
    Command(MAIL, "plus", "unfold", "Open, close a folder"),
    Command(MAIL, "minus", "fold", "Open, close a folder"),
    Command(MAIL, "right", "unfold_or_down", "Open a folder, or go into it"),
    Command(MAIL, "l", "unfold_or_down", "Open a folder, or go into it"),
    Command(MAIL, "left", "fold_or_up", "Close a folder, or go up"),
    Command(MAIL, "h", "fold_or_up", "Close a folder, or go up"),
    Command(MAIL, "j", "cursor_down", DOWN_UP),
    Command(MAIL, "k", "cursor_up", DOWN_UP),
    Command(MAIL, "g", "scroll_home", FIRST_LAST),
    Command(MAIL, "G", "scroll_end", FIRST_LAST),
    # The screen's own commands on the folder the cursor is on (#526).
    Command(MAIL, "N", "screen.new_folder", "New folder..."),
    Command(MAIL, "e", "screen.rename_folder", "Rename folder..."),
    Command(
        MAIL,
        "w",
        "screen.toggle_webmail",
        "Shown in webmail",
        requires="folder_visibility",
    ),
)

# How a key is written for the user, where Textual's name is not it.
KEY_WORDS = {
    "space": "Space",
    "plus": "+",
    "minus": "-",
    "slash": "/",
    "greater_than_sign": ">",
    "less_than_sign": "<",
    "equals_sign": "=",
    "escape": "Esc",
    "question_mark": "?",
    "exclamation_mark": "!",
    "enter": "Enter",
    "delete": "Delete",
    "f10": "F10",
    "f9": "F9",
    "f7": "F7",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "PgUp",
    "pagedown": "PgDn",
    "tab": "Tab",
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
    """The command ``action`` on ``screen``, or a key a widget there
    binds for it."""
    for item in (*COMMANDS, *TREE, *LIST_KEYS):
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

    last = KEY_WORDS.get(last) or (last.upper() if len(last) == 1 else last)

    return "+".join([*(part.capitalize() for part in modifiers), last])
