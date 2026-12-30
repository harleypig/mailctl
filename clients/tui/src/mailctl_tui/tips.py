"""The tips the row over the status line turns through while nothing else
wants it (#584), and which of them comes next (#597).

There is a list for each pane, one for each screen, and a general one, and
turns go round the three (:class:`Turns`). A tip names its keys from
:data:`.offer.COMMANDS`, so a key that moves is never named wrong, and one
whose command the provider does not offer is not shown. A tip is worded to
be true anywhere on its screen, and shown whole or not at all.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from rich.cells import cell_len

from .offer import (
    ACCOUNT,
    ADD,
    ANYWHERE,
    FILTER_LIST,
    FILTER_PANE,
    FILTERS,
    LIST_PANE,
    MAIL,
    PLAN,
    READER_PANE,
    TREE_PANE,
    Command,
    command,
    key_words,
    offered,
)

__all__ = [
    "GENERAL",
    "LEAST_SECONDS",
    "LISTS",
    "PANES",
    "REST_SECONDS",
    "SCREENS",
    "SHOW_TIPS",
    "STATES",
    "TIPS",
    "TIP_SECONDS",
    "Here",
    "State",
    "Tip",
    "Turns",
    "fits",
    "stays",
]

# TODO: #601 - show_tips (simple): on or off
SHOW_TIPS = True

# How long a notification stays, how long the row is then blank, and how
# long each tip shows.
# TODO: #601 - tip_seconds (advanced): how long each shows
TIP_SECONDS = 15.0

# On arriving in another pane or screen: how long the focus rests there
# before the tip changes to one of that place's, and the least time the tip
# on the row has shown by then.
# TODO: #601 - tip_rest_seconds (advanced): rest before a new tip
REST_SECONDS = 2.0
# TODO: #601 - tip_least_seconds (advanced): least time of a tip
LEAST_SECONDS = 5.0

# The states a screen may be in, as its ``tip_states`` reports.
TREE_SHOWN = "tree shown"
EMPTY = "folder empty"
SEARCH = "search results"
UNREAD = "message unread"
READ = "message read"
REPLY_AS = "sent to an address to reply from"
DRAFTS = "drafts listed"
NO_DRAFT = "not on a draft"
ON_DRAFT = "on a draft"
HIDDEN = "folder hidden in webmail"
CLOSED = "folder closed"
BROKEN = "a filter broken"
OFF = "filter off"


@dataclass(frozen=True)
class Tip:
    """A tip's words, a ``{}`` for each key; the commands, by screen and
    action, whose keys those are; commands it is about without naming a
    key, which the provider must offer too; and the state of its screen,
    if any, without which it is not shown."""

    words: str
    keys: tuple[tuple[str, str], ...] = ()
    about: tuple[tuple[str, str], ...] = ()
    only: str = ""

    # ------------------------------------------------------------------------
    def key_names(self) -> list[str]:
        def key_of(item: Command) -> str:
            return key_words(item.key or item.menu_key or "")

        return [key_of(command(*each)) for each in self.keys]

    # ------------------------------------------------------------------------
    def text(self) -> str:
        return self.words.format(*self.key_names())

    # ------------------------------------------------------------------------
    @property
    def typed(self) -> bool:
        """Whether it names a key that a text field takes as text."""
        return any(
            len(name) == 1 or name == "Space" for name in self.key_names()
        )


GENERAL = "general"

# The general list, in the order shown.
TIPS: tuple[Tip, ...] = (
    Tip(
        "Tip: {} opens the menus; Left and Right change menu.",
        ((ANYWHERE, "menu"),),
    ),
    Tip(
        "Tip: {} lists every command and finds one as you type.",
        ((ANYWHERE, "command_palette"),),
    ),
    Tip("Tip: {} shows every key this screen offers.", ((ANYWHERE, "keys"),)),
    Tip(
        "Tip: {}, {} and {} go to Mail, Filters and Account.",
        (
            (ANYWHERE, "section('mail')"),
            (ANYWHERE, "section('filters')"),
            (ANYWHERE, "section('account')"),
        ),
    ),
    Tip("Tip: Esc goes back, or stops what mailctl is waiting on."),
    Tip("Tip: Help, Check the connection: do both servers answer?"),
    Tip("Tip: The View menu has a light and a dark theme."),
    Tip("Tip: View, Save settings to file, keeps today's settings."),
)

# The tips a state brings forward (STATES).
FIND = Tip(
    "Tip: {} finds mail by any header or by its text.", ((MAIL, "find"),)
)
FOLD = Tip(
    "Tip: In the folder tree, {} opens or closes a folder.",
    ((MAIL, "toggle_folder"),),
    only=TREE_SHOWN,
)
WEBMAIL = Tip(
    "Tip: In the tree, ~ marks one webmail hides; {} shows it.",
    ((MAIL, "toggle_webmail"),),
    only=TREE_SHOWN,
)
MOVING = Tip("Tip: Moving through the list never marks mail read.")
MOVE_ALL = Tip(
    "Tip: {} moves all listed, or all that match; it asks first.",
    ((MAIL, "move_listed"),),
)
WRITE = Tip("Tip: {} writes a new message.", ((MAIL, "new_message"),))
REPLY = Tip(
    "Tip: {} replies to the message; {} to everyone on it.",
    ((MAIL, "reply"), (MAIL, "reply_all")),
    only=NO_DRAFT,
)
EDIT = Tip(
    "Tip: {} opens this draft to go on writing.",
    ((MAIL, "edit_draft"),),
    only=DRAFTS,
)
ANSWER_AS = Tip(
    "Tip: {} replies from the address the message was sent to.",
    ((MAIL, "reply_as"),),
    only=REPLY_AS,
)
MARK_UNREAD = Tip(
    "Tip: {} marks the message unread, or read again.",
    ((MAIL, "toggle_unread"),),
)
TURN_ON = Tip(
    "Tip: {} turns a filter off or on; {} moves it in the order.",
    ((FILTERS, "switch"), (FILTERS, "move_filter")),
)
NEXT_BROKEN = Tip(
    "Tip: {} goes to the next broken filter.",
    ((FILTERS, "next_finding"),),
    only=BROKEN,
)

# Every list, by the name the state file keeps its place under.
LISTS: dict[str, tuple[Tip, ...]] = {
    GENERAL: TIPS,
    "mail": (
        Tip(
            "Tip: Tab goes to the folders, the list and the message.",
            only=TREE_SHOWN,
        ),
        FIND,
        WRITE,
        Tip(
            "Tip: {} puts the message beside the list, or under it.",
            ((MAIL, "flip"),),
        ),
        Tip(
            "Tip: {} reads the folders and the list again.",
            ((MAIL, "reload"),),
        ),
        Tip(
            "Tip: {} hides the folder tree and shows it again.",
            ((MAIL, "tree"),),
        ),
        Tip(
            "Tip: Drag the line beside the folders to widen them.",
            only=TREE_SHOWN,
        ),
        Tip(
            "Tip: {} and {} change the folder column's width.",
            ((MAIL, "narrower"), (MAIL, "wider")),
            only=TREE_SHOWN,
        ),
    ),
    "mail-tree": (
        FOLD,
        Tip(
            "Tip: In the folder tree, {} makes a folder; {} renames it.",
            ((MAIL, "new_folder"), (MAIL, "rename_folder")),
            only=TREE_SHOWN,
        ),
        WEBMAIL,
    ),
    "mail-list": (
        MOVING,
        Tip(
            "Tip: {} starts a filter from the message you are reading.",
            ((MAIL, "add_like"),),
        ),
        EDIT,
        REPLY,
        ANSWER_AS,
        Tip(
            "Tip: {} moves the message to a folder; {} deletes it.",
            ((MAIL, "move_message"), (MAIL, "delete")),
        ),
        Tip("Tip: Down on the last message listed looks for more."),
        Tip(
            "Tip: {} flags the message, to find it again; {} unflags it.",
            ((MAIL, "toggle_flag"), (MAIL, "toggle_flag")),
        ),
        Tip(
            "Tip: In the list, {} shows every header, and the UID.",
            ((MAIL, "every_header"),),
        ),
        MOVE_ALL,
        Tip(
            "Tip: {} deletes all listed, or all matching; it asks first.",
            ((MAIL, "delete_listed"),),
        ),
        Tip(
            "Tip: In Find, the header list has this message's values.",
            about=((MAIL, "find"),),
        ),
        Tip(
            "Tip: In the list, {} goes down and {} goes up.",
            ((MAIL, "cursor_down"), (MAIL, "cursor_up")),
        ),
    ),
    "mail-message": (
        Tip(
            "Tip: In a message, {} and {} open the one beside it.",
            ((MAIL, "previous_message"), (MAIL, "next_message")),
        ),
        Tip(
            "Tip: {} shows the message's raw source, or its text again.",
            ((MAIL, "source"),),
        ),
        MARK_UNREAD,
        EDIT,
        REPLY,
        ANSWER_AS,
    ),
    "filters": (
        Tip("Tip: The mail server tries the filters from the top down."),
        Tip("Tip: A filter marked stop keeps its mail from later ones."),
        Tip(
            "Tip: {} applies a filter to mail already in a folder.",
            ((FILTERS, "apply"),),
        ),
        Tip(
            "Tip: {} and {} move the line under the filters.",
            ((FILTERS, "shorter"), (FILTERS, "taller")),
        ),
    ),
    "filters-list": (
        Tip(
            "Tip: {} adds a filter; {} edits the one highlighted.",
            ((FILTERS, "add"), (FILTERS, "edit")),
        ),
        TURN_ON,
        NEXT_BROKEN,
    ),
    "filters-shown": (
        Tip(
            "Tip: {} shows the filter's raw source, or its text again.",
            ((FILTERS, "source"),),
        ),
        Tip(
            "Tip: {} and {} go to the previous and next filter.",
            ((FILTERS, "previous"), (FILTERS, "next")),
        ),
    ),
    "account": (
        Tip(
            "Tip: {} checks that both servers answer.",
            ((ACCOUNT, "check_connection"),),
        ),
        Tip(
            "Tip: {} shows what each server can do for mailctl.",
            ((ACCOUNT, "test_servers"),),
        ),
        Tip(
            "Tip: Choose here when opening a message marks it read.",
            about=((ANYWHERE, "mark_when"),),
        ),
    ),
    "form": (
        Tip(
            "Tip: {} shows what would change before it is saved.",
            ((ADD, "plan"),),
        ),
        Tip(
            "Tip: {} adds a match; {} removes this one.",
            ((ADD, "add_match"), (ADD, "remove_match")),
        ),
        Tip(
            "Tip: {} puts the form back as it was; it asks first.",
            ((ADD, "reset"),),
        ),
    ),
    "change": (
        Tip(
            "Tip: {} shows the change to the filters line by line.",
            ((PLAN, "diff"),),
        ),
    ),
}

# Each screen's list, and its panes'. Applying a filter has none, since its
# own prompt always holds the row.
SCREENS = {
    MAIL: "mail",
    FILTERS: "filters",
    ACCOUNT: "account",
    ADD: "form",
    PLAN: "change",
}
PANES = {
    MAIL: {
        TREE_PANE: "mail-tree",
        LIST_PANE: "mail-list",
        READER_PANE: "mail-message",
    },
    FILTERS: {FILTER_LIST: "filters-list", FILTER_PANE: "filters-shown"},
}


@dataclass(frozen=True)
class State:
    """In ``panes`` of ``screen``, while ``name`` holds, ``tip`` of the
    list ``named`` comes forward at the pane's turn."""

    screen: str
    panes: tuple[str, ...]
    name: str
    named: str
    tip: Tip


# The first that holds, and whose tip may still come, wins.
STATES: tuple[State, ...] = (
    State(MAIL, (LIST_PANE, TREE_PANE), EMPTY, "mail", FIND),
    State(MAIL, (LIST_PANE,), ON_DRAFT, "mail-list", EDIT),
    State(MAIL, (READER_PANE,), ON_DRAFT, "mail-message", EDIT),
    State(MAIL, (LIST_PANE,), SEARCH, "mail-list", MOVE_ALL),
    State(MAIL, (LIST_PANE,), UNREAD, "mail-list", MOVING),
    State(MAIL, (READER_PANE,), READ, "mail-message", MARK_UNREAD),
    State(MAIL, (TREE_PANE,), HIDDEN, "mail-tree", WEBMAIL),
    State(MAIL, (TREE_PANE,), CLOSED, "mail-tree", FOLD),
    State(FILTERS, (FILTER_LIST,), BROKEN, "filters-list", NEXT_BROKEN),
    State(FILTERS, (FILTER_LIST,), OFF, "filters-list", TURN_ON),
)


@dataclass(frozen=True)
class Here:
    """Where the user is: the framed screen shown, the pane with the
    focus, the states that hold there, what the provider offers, the
    terminal's width, and whether plain keys are ``typing`` there."""

    screen: str = ""
    pane: str = ""
    states: frozenset[str] = frozenset()
    capabilities: dict = field(default_factory=dict)
    columns: int = 80
    typing: bool = False

    # ------------------------------------------------------------------------
    def lists(self) -> tuple[str | None, str | None, str]:
        """The round of turns: the pane's list, the screen's, and the
        general one; a screen without panes gives the first two."""
        screen = SCREENS.get(self.screen)

        return (
            PANES.get(self.screen, {}).get(self.pane, screen),
            screen,
            # TODO: #601 - general_tip_turn (advanced): every third
            GENERAL,
        )

    # ------------------------------------------------------------------------
    def allows(self, tip: Tip) -> bool:
        return (
            not (self.typing and tip.typed)
            and fits(tip.text(), self.columns)
            and (not tip.only or tip.only in self.states)
            and all(
                offered(command(*each), self.capabilities)
                for each in (*tip.keys, *tip.about)
            )
        )


class Turns:
    """Whose turn it is, and where each list has got to: the index of its
    next tip, then those of the tips after it that a state has already
    brought forward, which the list passes over."""

    PANE, SCREEN, REST = range(3)

    # ------------------------------------------------------------------------
    def __init__(self, places: Mapping[str, list[int]]) -> None:
        """``places`` are the last run's; a list whose place is past its
        end starts over."""
        self.places: dict[str, list[int]] = {}

        for named, tips in LISTS.items():
            place, *ahead = places.get(named) or [0]
            self.places[named] = (
                [place, *(i for i in ahead if place < i < len(tips))]
                if place < len(tips)
                else [0]
            )

        # The TUI starts on a general tip.
        self.turn = self.REST
        # Set when the general list starts over; for the app to clear.
        self.round_over = False

    # ------------------------------------------------------------------------
    def take(self, here: Here, last: Tip | None) -> Tip | None:
        """The next tip that may show ``here`` and is not ``last``, the
        one shown before; a list with none gives its turn to the next."""
        lists = here.lists()

        for step in range(len(lists)):
            turn = (self.turn + step) % len(lists)
            named = lists[turn]
            tip = self.brought(here, last) if turn == self.PANE else None

            if tip is None and named is not None:
                tip = self.following(named, here, last)

            if tip is not None:
                self.turn = (self.turn + 1) % len(lists)

                return tip

        return None

    # ------------------------------------------------------------------------
    def brought(self, here: Here, last: Tip | None) -> Tip | None:
        """The tip a state brings forward, if one does."""
        for state in STATES:
            if (
                state.screen != here.screen
                or here.pane not in state.panes
                or state.name not in here.states
                or state.tip == last
                or not here.allows(state.tip)
            ):
                continue

            place, *ahead = self.places[state.named]
            index = LISTS[state.named].index(state.tip)

            # Shown already since its list last began.
            if index < place or index in ahead:
                continue

            if index == place:
                self.put(state.named, place + 1, ahead)

            else:
                self.put(state.named, place, [*ahead, index])

            return state.tip

        return None

    # ------------------------------------------------------------------------
    def following(
        self, named: str, here: Here, last: Tip | None
    ) -> Tip | None:
        """The next tip of the list ``named``."""
        tips = LISTS[named]
        place, *ahead = self.places[named]

        for index in (*range(place, len(tips)), *range(place)):
            if index == 0 and place:
                ahead = []
                self.began(named)

            if (
                index not in ahead
                and tips[index] != last
                and here.allows(tips[index])
            ):
                self.put(named, index + 1, ahead)

                return tips[index]

        return None

    # ------------------------------------------------------------------------
    def put(self, named: str, place: int, ahead: list[int]) -> None:
        while place in ahead:
            place += 1

        if place >= len(LISTS[named]):
            place, ahead = 0, []
            self.began(named)

        self.places[named] = [place, *sorted(i for i in ahead if i > place)]

    # ------------------------------------------------------------------------
    def began(self, named: str) -> None:
        if named == GENERAL:
            self.round_over = True


# ----------------------------------------------------------------------------
def stays(tip: Tip, screen: str, typing: bool) -> bool:
    """Whether ``tip`` may stay on the row once ``screen`` is shown, or
    plain keys are ``typing``: a general one, or one of that screen's
    lists, that names no key now taken as text."""
    if typing and tip.typed:
        return False

    if tip in TIPS:
        return True

    names = {SCREENS.get(screen), *PANES.get(screen, {}).values()}

    return any(tip in LISTS[name] for name in names if name is not None)


# ----------------------------------------------------------------------------
def fits(words: str, columns: int) -> bool:
    """Whether ``words`` fit whole in the row of a terminal ``columns``
    wide, its padding aside."""
    return cell_len(words) <= columns - 2
