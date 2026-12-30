"""Mail: the folders, a folder's messages, and the message read beside
them in one view (#584); and adding a filter like a message, through plan,
decide, execute.

Each screen sits in the frame (:class:`.frame.Framed`), and its keys come
from :data:`.offer.COMMANDS` and pass the capability test (:class:`Gated`).
Every request goes to the API through the app's one client, and every
answer is laid out by :mod:`.render`.
"""

import asyncio
import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from rich.cells import cell_len
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import (
    Container,
    Horizontal,
    ScrollableContainer,
    Vertical,
    VerticalScroll,
)
from textual.coordinate import Coordinate
from textual.message import Message
from textual.timer import Timer
from textual.visual import Visual
from textual.widget import Widget
from textual.widgets import (
    Button,
    DataTable,
    Input,
    RadioSet,
    Rule,
    Select,
    Static,
    Tree,
)
from textual.worker import Worker

from . import derived, folders, popup, render, retry, tips
from .apply import ApplyScreen
from .checks import ConnectionCheck
from .client import NO_METHOD, ApiError, ApiGone
from .draftask import DeleteDraftScreen
from .draftform import DraftScreen
from .drafts import OLD_TO_OPEN
from .find import FindScreen
from .fit import cut_middle, fill, kept_top, scroll_to_top
from .frame import NOWHERE_BACK, Framed, Gated
from .matches import (
    ANYWHERE,
    FILTER_VERSION,
    NEW_FOLDER,
    NO_FOLDER,
    Choice,
    FolderCell,
    FolderGroups,
    FolderSelect,
    MatchRow,
    MatchValue,
    RadioChoice,
    When,
    folder_choices,
    go_to,
    row,
    row_css,
    value_in,
)
from .newmessage import MessageScreen
from .offer import (
    ADD,
    LIST_KEYS,
    MAIL,
    PLAN,
    READER_KEYS,
    SECTIONS,
    bindings,
    command,
    enter_binding,
    key_words,
    widget_bindings,
)
from .popup import FolderAliasScreen, ResetScreen, SetChangedScreen
from .prefs import NEVER
from .remove import (
    DELETING,
    MOVING,
    MOVING_TO_NEW,
    DeleteScreen,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScreen,
    Removal,
    Scope,
    heading,
)
from .replyform import Closed, ReplyScreen
from .scroll import ScrollPane, TextPane
from .subfolder import SubfolderScreen, parent_for
from .text import block, one_line
from .themes import Toggle
from .tree import (
    FOLDER_WIDTH,
    NARROWEST,
    Divider,
    Folder,
    FolderTree,
    folder_groups,
    mail_folders,
    only_folders,
    recounted,
    widest,
)
from .wait import NOTHING_CHANGED, RESTART, Stopped, Wait

__all__ = [
    "FILTER_VERSION",
    "AddScreen",
    "FiltersAddScreen",
    "FiltersPlanScreen",
    "FolderTree",
    "Gated",
    "MailScreen",
    "PlanScreen",
    "like_filter",
]

# The API's code for parameters it refuses (JSON-RPC's own), and how its
# refusal of a parameter it does not know begins (mailctl/api/server.py,
# ``Params.done``). Only that refusal, naming a ``like`` parameter, means
# an API from before ``like``; any other is a refusal to show.
INVALID_PARAMS = -32602
UNKNOWN_PARAMETERS = "unknown parameter(s) "
LIKE_PARAMETERS = ("like", "build_filter")

# How long the highlight rests on a message before the pane reads it, in
# seconds: longer than a held key repeats (about 30 a second), so running
# down the list asks for nothing until it stops, and short enough that a
# single press reads as at once. Tests patch it, as Textual has no clock
# to fake.
# TODO: #601 - follow_after (advanced): seconds of rest
FOLLOW_AFTER = 0.2

# After a click on the line beside the folders, or a drag along it, which
# set no width: whoever did it wanted to scroll (#600).
WHEEL_HINT = "The wheel scrolls the folders; drag sideways for width."

# How long each second of the countdown before a message is marked read
# lasts (#519). Tests patch it, for the same reason.
COUNT_EVERY = 1.0

# How long, in seconds, Escape only warns after a load of more messages in a
# search: pressed a moment too late to stop the load, it would leave the
# search and lose the longer list (#623). Tests patch it, for the same reason.
# TODO: #601 - escape_grace (advanced): seconds
ESCAPE_GRACE = 1.0

# How many requests one load of more messages may send, where so much new
# mail came in that the message highlighted is past what was asked for; and
# what is said where it still is after the last (#623).
# TODO: #601 - load_requests (advanced): most requests
LOAD_REQUESTS = 3
MUCH_NEW_MAIL = "A lot of new mail came in; the highlight has moved."

# What the pane says of a message whose read was stopped, or not begun.
NOT_READ = "This message was not read. Enter reads it."

# What it says while the tree is empty because its read failed (#599).
FOLDERS_UNREAD = "The folders could not be read. Ctrl+R tries again."

# Both, where no key would send another password than the one refused
# (#529).
NOT_READ_REFUSED = "This message was not read: login refused."
FOLDERS_REFUSED = "The folders could not be read: login refused."

# What the pane says of a message not read yet while more are listed (#623).
AFTER_LOADING = (
    "This message opens once the list has loaded; Esc stops the loading."
)

# The commands on the folder the tree's cursor is on, and the API's methods
# they are carried out by (#526).
FOLDER_ACTIONS = ("new_folder", "rename_folder", "toggle_webmail")

# The commands on the message highlighted, or on every one listed, which
# wait for the list or the message to have the focus (#529).
ON_MESSAGES = (
    "delete",
    "delete_for_good",
    "delete_listed",
    "move_message",
    "move_listed",
    "toggle_unread",
    "toggle_flag",
)

# Those that answer the message shown, and the widest a menu shows the one
# that names an address (#540 - reply).
DRAFT_HEADING = "Edit the draft"
REPLIES = ("reply", "reply_all", "reply_as")
REPLY_AS_WIDTH = 40

FOLDER_METHODS = (
    "folder.create",
    "folder.rename",
    "folder.subscribe",
    "folder.unsubscribe",
)

# The refusals of a delete, a move or a mark that mean the list is out of
# date.
LIST_STALE = ("no_such_message", "uidvalidity_changed")

# A rename that did not fully land, on the tip row beside its popup.
CHECK_RENAMED = "Renamed; check the folder and your filters."


# ############################################################################
# Mail: the folders, the list, and the message
# ############################################################################


class MessageList(DataTable):
    """The messages listed, the one highlighted shown in the pane, whose
    Enter goes into it; j and k move, g and G go to the first and last,
    as Home and End do, and Left and Right to the message before or after."""

    OWN_KEYS = LIST_KEYS
    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(MAIL, "select_cursor"),
        *widget_bindings(LIST_KEYS),
    ]

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Dimmed while the view waits on an answer other than the message
        # the pane follows: a listing about to replace it (#401, #514).
        if action == "select_cursor" and getattr(self.screen, "busy", False):
            return None

        return True

    # ------------------------------------------------------------------------
    def further(self, move: Callable[[], None]) -> None:
        """``move`` down the list; or, on its last row already, look for
        more messages (#623). The wheel only scrolls, and never comes
        through here."""
        screen = self.screen

        if (
            isinstance(screen, MailScreen)
            and self.row_count
            and self.cursor_row == self.row_count - 1
        ):
            screen.past_the_end()

        else:
            move()

    # ------------------------------------------------------------------------
    def action_cursor_down(self) -> None:
        self.further(super().action_cursor_down)

    # ------------------------------------------------------------------------
    def action_page_down(self) -> None:
        self.further(super().action_page_down)

    # ------------------------------------------------------------------------
    def action_scroll_bottom(self) -> None:
        self.further(super().action_scroll_bottom)

    # ------------------------------------------------------------------------
    async def _on_click(self, event: events.Click) -> None:
        # Textual calls each class's own click handler in turn, so the
        # table's is kept from running a second time here: run twice, a
        # click on another row moved to it and then opened it (#584).
        event.prevent_default()
        meta = event.style.meta

        # TODO: #601 - double_click_time (advanced): Textual's own 0.5 s
        if event.chain >= 2:
            # A double click opens the message, as Enter does, where the
            # double_click_message setting says to; else it does no more
            # than its first click did (#584).
            screen = self.screen

            if (
                isinstance(screen, Gated)
                and screen.mailctl.prefs.double_click_message
                and meta.get("row") == self.cursor_row
                and self.check_action("select_cursor", ()) is True
            ):
                self.action_select_cursor()

            return

        # One click moves to the message, which the pane then shows; on
        # the one highlighted it does nothing more (#584).
        if meta.get("row") != self.cursor_row:
            await super()._on_click(event)


class Reader(TextPane):
    """The message highlighted, which j and k scroll a line, and g and G
    to its top and bottom; Left and Right go to the message before or
    after, so it never scrolls sideways."""

    OWN_KEYS = READER_KEYS
    BINDINGS: ClassVar[list[BindingType]] = [*widget_bindings(READER_KEYS)]

    # Those above that scroll, and Textual's own.
    SCROLL_KEYS = frozenset(
        ["j", "k", "g", "G", "up", "down", "home", "end", "pageup", "pagedown"]
    )

    class Resized(Message):
        """The pane's size has changed, whatever the cause."""

    # ------------------------------------------------------------------------
    def on_resize(self) -> None:
        self.post_message(self.Resized())

    class Touched(Message):
        """The user scrolled or clicked in the message, whether or not
        its text is long enough to move (#519)."""

    class Entered(Message):
        """Enter, which the pane's words offer where the message in it was
        not read (#599)."""

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        if event.key in self.SCROLL_KEYS:
            self.post_message(self.Touched())

        elif event.key == "enter":
            self.post_message(self.Entered())

    # ------------------------------------------------------------------------
    def on_click(self) -> None:
        self.post_message(self.Touched())

    # ------------------------------------------------------------------------
    def on_mouse_scroll_down(self) -> None:
        self.post_message(self.Touched())

    # ------------------------------------------------------------------------
    def on_mouse_scroll_up(self) -> None:
        self.post_message(self.Touched())

    # The scroll bar keeps its clicks to itself, and sends these instead.
    # ------------------------------------------------------------------------
    def on_scroll_to(self) -> None:
        self.post_message(self.Touched())

    # ------------------------------------------------------------------------
    def on_scroll_down(self) -> None:
        self.post_message(self.Touched())

    # ------------------------------------------------------------------------
    def on_scroll_up(self) -> None:
        self.post_message(self.Touched())


class TreeStrip(Static):
    """What is left of the folder tree while it is hidden: a column that
    says it is there, and opens it when clicked."""

    # ------------------------------------------------------------------------
    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.app.call_later(self.app.run_action, "tree", self.screen)


class MailScreen(Framed):
    """Mail: the folder tree at the left, which can be hidden; the
    folder's messages over the message highlighted, or beside it, the
    message following the highlight as it moves; and the message readable
    or as its raw source (#584)."""

    SCREEN = MAIL
    SECTION = "mail"
    SERVER = retry.MAIL
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MAIL)]

    # The list's columns: the state, a letter or two with no heading, and
    # the date keep their width; From and Subject share the rest (R19).
    # The state's heading is blanks, as wide as the longest state, so the
    # columns after it stay put when a message is flagged (#520).
    HEADINGS = ("  ", "Date", "From", "Subject")
    # TODO: #601 - mail_column_shares (advanced): From to Subject
    WEIGHTS = (0, 0, 2, 3)
    # TODO: #601 - mail_from_width (advanced): most columns of From
    CAPS = (None, None, 18, None)

    # The ways on from a search that has no results, by the command each
    # button runs.
    EMPTY_WAYS = (
        ("leave_search", f"Show the whole folder  {key_words('escape')}"),
        (
            "find",
            f"Change the search  {key_words(command(MAIL, 'find').key or '')}",
        ),
    )

    DEFAULT_CSS = """
    MailScreen #mail {
        height: 1fr;
    }
    MailScreen #folder-pane {
        /* TODO: #601 - folder_width (simple): folder column; in tui.toml */
        width: 10;
    }
    MailScreen.-tree-hidden #folder-pane {
        display: none;
    }
    MailScreen.-tree-hidden #divider {
        display: none;
    }
    MailScreen #tree-strip {
        width: 1;
        height: 1fr;
        display: none;
    }
    MailScreen.-tree-hidden #tree-strip {
        display: block;
    }
    MailScreen #tree {
        height: 1fr;
    }
    MailScreen #panes {
        width: 1fr;
        layout: vertical;
    }
    MailScreen.-side #panes {
        layout: horizontal;
    }
    MailScreen #list-pane {
        /* TODO: #601 - message_list_height (simple): list over message */
        height: 40%;
    }
    MailScreen.-side #list-pane {
        height: 1fr;
        width: 1fr;
    }
    MailScreen #between {
        margin: 0;
        color: $border-blurred;
    }
    MailScreen.-side #between {
        display: none;
    }
    MailScreen #reader-pane {
        height: 1fr;
    }
    MailScreen.-side #reader-pane {
        width: 1fr;
        border-left: solid $border-blurred;
    }
    MailScreen.-side #reader-pane:focus-within {
        border-left: heavy $border;
    }
    MailScreen #messages {
        height: 1fr;
    }
    MailScreen #empty {
        height: 1fr;
        padding: 0 1;
        display: none;
    }
    MailScreen #list-pane.-empty #messages {
        height: auto;
    }
    MailScreen #list-pane.-empty #empty {
        display: block;
    }
    MailScreen #empty-ways {
        height: auto;
        margin-top: 1;
        layout: horizontal;
    }
    MailScreen #empty-ways.-stacked {
        layout: vertical;
    }
    MailScreen #empty-ways.-close {
        margin-top: 0;
    }
    MailScreen #empty-ways Button {
        height: auto;
        max-width: 100%;
        margin-right: 2;
    }
    MailScreen #reader {
        height: 1fr;
        overflow-x: hidden;
    }
    MailScreen #headers {
        padding: 0 1;
    }
    MailScreen #headers.-raw {
        display: none;
    }
    MailScreen #body {
        padding: 0 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.listing: dict = {}
        # What was last asked for, and what the listing shown came from:
        # a search refused, stopped or on its way is only the first (#636).
        self.searched: dict | None = None
        # The criteria last sent from Find, and which of their terms hold a
        # value picked from a message and never edited, by place among
        # them; and Find itself, while it is open (#639).
        self.find_picks: tuple[object, tuple[int, ...]] = (None, ())
        self.finding: FindScreen | None = None
        self.listed: dict = {}
        # How many messages the open folder held when it was listed; None
        # until that is known (#600).
        self.total_then: int | None = None
        # Whether the folders have been read since: an older count says
        # nothing of the list (#600).
        self.counted = False
        # Whether what was last asked for is new, its results not shown
        # yet: asked again, it starts at the top (#646).
        self.unshown = True
        # How many messages the listing's own search lists at a time: the
        # number it was asked for, else as many as it first gave, once it
        # said there may be more; 0 until then. Kept apart from what was
        # asked for, which the search form shows (#623).
        self.own_number = 0
        # Whether more messages are being listed; whether to list them once
        # the message on its way is read; and when they last were listed.
        self.loading_more = False
        self.more_owed = False
        self.loaded_at = float("-inf")
        # The message the pane is for, the one highlighted, as (folder,
        # UIDVALIDITY, UID); the timer that reads it once the highlight
        # rests there, and the read under way; what the pane says while it
        # holds no message; and what the listing asked is doing.
        self.shown: tuple | None = None
        self.follow_timer: Timer | None = None
        self.read_worker: Worker | None = None
        self.pane_words = ""
        self.listing_doing = ""
        self.message: dict = {}
        self.source: dict | None = None
        # Whether the source of the message shown was being read when
        # something else was asked, and so is still to be read (#646).
        self.source_owed = False
        # TODO: #601 - message_source (advanced): start on the source
        self.raw = False
        # Whether every header is shown, for this run only; the message it
        # was turned on over, and the text being read there; and how wide
        # the pane was when the headers were last drawn (#624).
        # TODO: #601 - every_header (simple): start with them all
        self.every_header = False
        self.read_before: tuple[tuple | None, tuple[str, int] | None] = (
            None,
            None,
        )
        self.drawn_width = 0
        self.side = False
        self.tree_shown = True
        self.folders_read = False
        # Whether reading them was tried and got nowhere, for want of
        # anything but the settings a first run asks for.
        self.folders_unread = False
        # A delete or a move under way, or a folder being created, renamed,
        # shown or hidden, from its key to its answer, the question it may
        # ask between the two included.
        self.removing = False
        # The delete or the move last sent to be carried out.
        self.carrying_out = ""
        # The folder being renamed, its new name, and the separator between
        # names, until the folders are read again (#526).
        self.renamed: tuple[str, str, str] | None = None
        # Whether the message pane has the focus; the message the user has
        # opened there, as ``shown`` is, and whether its text has shown
        # since; the seconds left before it is marked read, 0 with no
        # countdown, and what counts them (#519).
        self.in_pane = False
        self.open_key: tuple | None = None
        self.open_seen = False
        self.counting = 0
        self.count_timer: Timer | None = None
        # The message the highlight is on because a list read again no
        # longer had the one it was on; None once the user has shown that
        # they know, or been told (#591 - a key just as a reload lands).
        self.moved_to: tuple | None = None
        # The message U left unread, until the highlight leaves it; the
        # folder mailctl refused a mark in, until it is listed again; and
        # whether the user is in another section.
        self.kept_unread: tuple | None = None
        # The message a form was opened on with e, and the UID of the draft
        # that form left: the highlight goes from the one to the other.
        self.wants_row: tuple[tuple, int] | None = None
        self.marks_refused: object = None
        self.away = False
        # Marks go one at a time, so each knows what the last one did.
        self.mark_turn = asyncio.Lock()
        # The folder column's width where a drag began, while it goes on.
        self.drag_from: int | None = None
        # Where Mail is while no folder is open, so the status line's.
        self.steady_words = self.status_words = (
            f"Choose a folder, or {key_words(command(MAIL, 'find').key or '')}"
            " to find mail."
        )

    # ------------------------------------------------------------------------
    @property
    def opening(self) -> bool:
        """Whether the message the pane follows is on its way."""
        return self.wait is not None and self.wait.method == "mail.view"

    # ------------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        """Whether a wait is on other than the read of the message the pane
        follows, which nothing waits for: moving on stops it (#584); or a
        message is being deleted or moved."""
        return (
            self.removing
            or self.loading_more
            or (self.wait is not None and not self.opening)
        )

    # ------------------------------------------------------------------------
    @property
    def reading(self) -> bool:
        """Whether the message the pane follows is about to be read, or
        is on its way."""
        return self.follow_timer is not None or (
            self.read_worker is not None and not self.read_worker.is_finished
        )

    # ------------------------------------------------------------------------
    @property
    def may_be_more(self) -> bool:
        """Whether the folder, or the search, may hold more messages than
        are listed."""
        return bool(self.listing.get("messages") and self.listing.get("more"))

    # ------------------------------------------------------------------------
    @property
    def in_search(self) -> bool:
        """Whether the listing shown is a search's results, and not a
        folder's newest messages."""
        return bool(self.listed.get("filter"))

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        tree = FolderTree("Folders", id="tree")

        with Horizontal(id="mail"):
            with Vertical(id="folder-pane"):
                yield tree

            yield Divider(tree, id="divider")
            # Not "+", which marks a closed folder.
            yield TreeStrip("›", id="tree-strip", markup=False)  # noqa: RUF001

            with Container(id="panes"):
                with Vertical(id="list-pane"):
                    yield MessageList(
                        id="messages", cursor_type="row", zebra_stripes=True
                    )

                    with VerticalScroll(id="empty", can_focus=False):
                        yield Static("", id="empty-words", markup=False)

                        with Container(id="empty-ways"):
                            for action, words in self.EMPTY_WAYS:
                                button = Button(words, id=action, compact=True)
                                # Each has a key, so the list keeps the
                                # focus.
                                button.can_focus = False

                                yield button

                # Between the list and the message, one plain line.
                yield Rule(id="between")

                with (
                    Vertical(id="reader-pane"),
                    Reader(id="reader"),
                ):
                    yield Static("", id="headers", markup=False)
                    yield Static("", id="body", markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.side = self.mailctl.prefs.layout == "side"
        # Shown at the start at every width, unless the settings or the
        # last run hid it (#584, the operator's Q4).
        self.tree_shown = self.mailctl.prefs.folder_tree == "shown"
        self.set_class(self.side, "-side")
        self.set_class(not self.tree_shown, "-tree-hidden")
        self.show_width()
        self.show_message()
        self.lay_out()
        self.query_one("#messages", DataTable).focus()

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.show_width()
        self.show_where()

    # ------------------------------------------------------------------------
    def folder_width(self) -> int:
        """The folder column's width as drawn: as chosen, within what the
        terminal has room for now (#584)."""
        return max(
            NARROWEST,
            min(self.mailctl.folder_width, widest(self.app.size.width)),
        )

    # ------------------------------------------------------------------------
    def show_width(self) -> None:
        """Draw the folder column at its width, and the panes beside it
        laid out again."""
        self.query_one("#folder-pane").styles.width = self.folder_width()
        self.call_after_refresh(self.lay_out)
        self.call_after_refresh(self.restate)

    # ------------------------------------------------------------------------
    def set_width(self, width: int) -> None:
        self.mailctl.folder_width = width
        self.show_width()

    # ------------------------------------------------------------------------
    def keep_width(self) -> None:
        """Remember the width chosen, and say what it is."""
        self.show_status(
            self.mailctl.kept(
                "folder_width",
                f"Folder column: {self.folder_width()} wide",
                quiet=True,
            )
        )

    # ------------------------------------------------------------------------
    def usual_width(self) -> int:
        """The folder column's usual width: the settings file's, or the
        TUI's own."""
        return self.mailctl.prefs.settings.get("folder_width", FOLDER_WIDTH)

    # ------------------------------------------------------------------------
    def action_wider(self) -> None:
        width = self.folder_width()

        if width >= widest(self.app.size.width):
            self.show_status(
                f"Folder column: {width} is the widest at this size."
            )

            return

        self.set_width(width + 1)
        self.keep_width()

    # ------------------------------------------------------------------------
    def action_narrower(self) -> None:
        width = self.folder_width()

        if width <= NARROWEST:
            self.show_status(f"Folder column: {width} is the narrowest.")

            return

        self.set_width(width - 1)
        self.keep_width()

    # ------------------------------------------------------------------------
    def action_usual_width(self) -> None:
        usual = self.usual_width()
        self.set_width(usual)
        self.mailctl.keep_state()
        self.show_status(f"Folder column: back to {usual}.")

    # ------------------------------------------------------------------------
    def tree_scrolls(self) -> bool:
        return self.query_one("#tree", FolderTree).more_than_fits()

    # ------------------------------------------------------------------------
    def on_divider_drag(self, event: Divider.Drag) -> None:
        """The divider dragged: the width follows the pointer, within its
        limits; let go, it is kept."""
        event.stop()

        if event.start:
            self.drag_from = self.mailctl.folder_width
            self.refresh_bindings()

        if event.x is None:
            self.drag_from = None
            self.refresh_bindings()

            if not event.sideways and self.tree_scrolls():
                self.show_status(WHEEL_HINT)

            else:
                self.keep_width()

            return

        left = self.query_one("#folder-pane").region.x
        width = max(
            NARROWEST, min(event.x - left, widest(self.app.size.width))
        )

        if event.start:
            # A press alone moves nothing.
            return

        self.set_width(width)
        self.show_status(f"Folder column: {width} wide.")

    # ------------------------------------------------------------------------
    def on_divider_reset(self, event: Divider.Reset) -> None:
        event.stop()
        self.action_usual_width()

    # ------------------------------------------------------------------------
    def cancel_drag(self) -> None:
        """Escape while dragging: the width as it was before the drag."""
        if self.drag_from is None:
            return

        self.query_one(Divider).end()
        self.set_width(self.drag_from)
        self.drag_from = None
        self.keep_width()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def on_descendant_focus(self) -> None:
        # Escape's use follows the focus, and the line above the message is
        # heavy while the message has it.
        self.query_one("#between", Rule).line_style = (
            "heavy" if self.pane_with_focus() == "reader-pane" else "solid"
        )
        self.show_where()
        self.restate()
        self.refresh_bindings()

        # The terminal losing the focus and getting it back is no change.
        if (inside := self.pane_with_focus() == "reader-pane") != self.in_pane:
            self.in_pane = inside

            if inside:
                self.open_message()

            else:
                self.close_message()

    # ------------------------------------------------------------------------
    def focused_menu(self, names: list[str]) -> str:
        """F10's menu: Folder while the tree has the focus, Message while
        the list or the message has it (#584)."""
        wanted = (
            "Folder"
            if self.pane_with_focus() == "folder-pane"
            else ("Message")
        )

        return wanted if wanted in names else names[0]

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Search again is there only once a search has had criteria.
        if action == "search_again" and not (self.searched or {}).get(
            "filter"
        ):
            return False

        if action == "leave_search" and not self.in_search:
            return False

        if action == "reply_as" and self.recipient() is None:
            return False

        if action == "edit_draft" and not self.edits_drafts:
            return False

        if action in REPLIES and self.on_draft():
            return False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    @property
    def in_drafts(self) -> bool:
        """Whether the folder for drafts is the one listed."""
        folder = self.mailctl.drafts_folder()

        return bool(folder) and self.listing.get("folder") == folder

    # ------------------------------------------------------------------------
    @property
    def edits_drafts(self) -> bool:
        return self.in_drafts and not self.mailctl.old_drafts

    # ------------------------------------------------------------------------
    def on_draft(self) -> bool:
        """Whether the highlight is on a draft that ``e`` opens, which a
        reply would answer to the user."""
        key = self.highlighted_key()
        item = self.listed_item(key) if key is not None else None

        return self.edits_drafts and item is not None and render.is_draft(item)

    # ------------------------------------------------------------------------
    def recipient(self) -> str | None:
        """The address the message was sent to, where a header says so and
        it is not the mailbox's own: the one a reply can go from (#540 -
        reply)."""
        sent_to = self.message.get("sent_to")
        first = sent_to[0] if isinstance(sent_to, list) and sent_to else None

        if (
            not isinstance(first, dict)
            or not first.get("header")
            or first.get("own") is not False
            or self.mailctl.capabilities.get("send") is not True
        ):
            return None

        return str(first.get("address") or "") or None

    # ------------------------------------------------------------------------
    def reworded(self, action: str) -> str:
        if action == "delete_for_good" and self.discards():
            return "Delete this draft for good..."

        address = self.recipient() if action == "reply_as" else None

        if address is None:
            return ""

        # Whole in the headers' "Sent to" line and on the form.
        room = REPLY_AS_WIDTH - len("Reply as ")

        return f"Reply as {cut_middle(one_line(address), room)}"

    # ------------------------------------------------------------------------
    def repathed(self, action: str) -> str:
        if action == "delete_for_good" and self.discards():
            return "mail draft discard"

        return ""

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """``A`` answers where it is offered nowhere too: a user who knows
        it learns why this message has no address to reply from. So do the
        replies on a draft, and ``e`` where there is none to edit."""
        if self.said_of_drafts(event.key):
            return

        if (
            event.key == command(MAIL, "reply_as").key
            and self.offers("reply_as")
            and self.recipient() is None
        ):
            self.show_status(f"A: {self.why_not_as()}")

            return

        super().on_key(event)

    # ------------------------------------------------------------------------
    def said_of_drafts(self, key: str) -> bool:
        """Whether ``key`` is about a draft and has just said why it does
        nothing here."""
        if not self.offers("edit_draft") or self.busy:
            return False

        if self.on_draft() and any(
            key == command(MAIL, action).key and self.offers(action)
            for action in REPLIES
        ):
            self.show_status(
                f"{key}: this is a draft. e opens it to go on writing."
            )

            return True

        if (
            key != "e"
            or self.edits_drafts
            or self.pane_with_focus() == "folder-pane"
        ):
            return False

        self.show_status(
            "e: this mailctl is too old to open drafts."
            if self.in_drafts
            else "e: only a message in the drafts folder can be edited."
        )

        return True

    # ------------------------------------------------------------------------
    def why_not_as(self) -> str:
        if not self.message or not self.wanted("reply"):
            return self.why("reply") or "not now."

        sent_to = self.message.get("sent_to")

        if isinstance(sent_to, list) and any(
            isinstance(each, dict) and each.get("header") for each in sent_to
        ):
            return "sent to your mailbox's own address; r replies."

        return "no header says which address it was sent to; r replies."

    # ------------------------------------------------------------------------
    def pane_with_focus(self) -> str:
        focused = self.focused

        for pane in ("folder-pane", "list-pane", "reader-pane"):
            node = focused

            while node is not None:
                if node.id == pane:
                    return pane

                node = node.parent

        return ""

    # ------------------------------------------------------------------------
    def tip_states(self) -> frozenset[str]:
        # Composing: the panes are not there yet.
        if not self.query("#body"):
            return frozenset()

        messages = self.listing.get("messages")
        key = self.highlighted_key()
        folder = self.query_one("#tree", FolderTree).at_cursor()
        holds = {
            tips.TREE_SHOWN: self.tree_shown,
            tips.EMPTY: bool(self.listing)
            and not messages
            and not self.in_search,
            tips.SEARCH: bool(messages) and self.in_search,
            tips.UNREAD: self.message_unread,
            tips.READ: key is not None and not self.message_unread,
            tips.REPLY_AS: self.recipient() is not None
            and not self.on_draft(),
            tips.NO_DRAFT: not self.on_draft(),
            tips.DRAFTS: self.edits_drafts and key is not None,
            tips.ON_DRAFT: self.on_draft(),
            tips.HIDDEN: folder is not None and folder.hidden,
            tips.CLOSED: folder is not None
            and bool(folder.children)
            and folder.name not in self.mailctl.open_folders,
        }

        return frozenset(name for name, held in holds.items() if held)

    # ------------------------------------------------------------------------
    def where_words(self) -> Text:
        """The status line's start: the folder by its full path, which
        the tree may cut or hide, or the one the tree's cursor is on while
        the tree has the focus; the message by its place in the list. Not
        whether it is unread, nor whether the raw source is shown, which
        the list and the pane show (#584)."""
        if not self.query("#tree"):
            # Composing: the panes are not there yet.
            return Text("")

        tree = self.query_one("#tree", FolderTree)
        listed = str(self.listing.get("folder") or "")

        if self.focused is tree and tree.cursor_node is not None:
            folder = one_line(str(tree.cursor_node.data or ""))
            notes = self.folder_notes()

            return self.fitted_place(
                folder, f"  ({', '.join(notes)})" if notes else ""
            )

        if not listed:
            return Text("")

        messages = self.listing.get("messages", [])
        row = self.query_one("#messages", DataTable).cursor_row
        said = (
            f"  {row + 1} of {len(messages)}"
            if messages and 0 <= row < len(messages)
            else ""
        )

        return self.fitted_place(one_line(listed), said)

    # ------------------------------------------------------------------------
    def fitted_place(self, folder: str, said: str) -> Text:
        """``folder`` and what is ``said`` of it, which is never cut: the
        middle of its name is, to fit (#591). Beside a wait whose words
        leave too little for both, nothing."""
        room = self.place_room() - cell_len(said)

        if self.status_kind == self.WAITING and room < 1:
            return Text("")

        return Text(cut_middle(folder, max(1, room)) + said)

    # ------------------------------------------------------------------------
    def folder_notes(self) -> list[str]:
        """What the status line says of the folder the tree's cursor is on,
        while the tree has the focus."""
        tree = self.query_one("#tree", FolderTree)
        found = tree.at_cursor()

        if self.focused is not tree or found is None:
            return []

        notes = ["open"] if found.name == self.listing.get("folder") else []

        if tree.marks_hidden and found.hidden:
            notes.append("hidden in webmail")

        return notes

    # ------------------------------------------------------------------------
    def show_status_line(self, *args: object) -> None:
        super().show_status_line(*args)
        # Its words take room from the folder's name.
        self.show_where()

    # ------------------------------------------------------------------------
    def lay_out(self) -> None:
        """The listing at the width there is, each cell cut to its
        column."""
        table = self.query_one("#messages", DataTable)
        now = datetime.now()
        messages = self.listing.get("messages", [])
        rows = [
            (
                str(item.get("uid")),
                (
                    render.state_mark(item),
                    render.short_date(item.get("received"), now),
                    render.sender(item.get("from")),
                    one_line(str(item.get("subject") or "")),
                ),
            )
            for item in messages
        ]
        styles = [self.row_style(item) for item in messages]
        fill(table, self.HEADINGS, rows, self.WEIGHTS, self.CAPS, styles)
        self.show_empty()

    # ------------------------------------------------------------------------
    def row_style(self, item: dict) -> str:
        """An unread row is bold, so the letter is not its only mark."""
        return "bold" if render.read_mark(item) == "u" else ""

    # ------------------------------------------------------------------------
    def show_empty(self) -> None:
        """Under the headings, that nothing is listed and what to do about
        it; not while another listing is on its way (#636)."""
        pane = self.query_one("#list-pane")
        words = "" if self.listing_doing else self.empty_words()
        pane.set_class(bool(words), "-empty")
        self.query_one("#empty-words", Static).update(Text(words))
        ways = self.query_one("#empty-ways")
        ways.display = self.in_search
        # The buttons side by side where they fit, each with its margin;
        # the pane's padding is a column either side.
        needed = sum(len(label) + 2 for _, label in self.EMPTY_WAYS)
        ways.set_class(pane.size.width - 2 < needed, "-stacked")
        # A pane too short for the headings, three lines of words, a blank
        # and both buttons goes without the blank.
        ways.set_class(pane.size.height < 7, "-close")

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        # While an answer is on its way, a key that asks again or opens
        # something would act on what is about to change (#401); Escape
        # stops the wait instead (#502).
        if action == "back" and self.drag_from is not None:
            return True

        if action in ("wider", "narrower", "usual_width"):
            return self.tree_shown

        if action in ("tree", "flip", "find_moved"):
            return True

        # It asks mailctl for nothing, so it waits for nothing.
        if action == "every_header":
            return self.highlighted_key() is not None and not self.raw

        if action in ("find", "new_message"):
            # Something else may be about to open, and would cover the form:
            # the filter form, or a delete's question.
            return not self.removing and not any(
                worker.group == "like" and not worker.is_finished
                for worker in self.workers
            )

        if action in ("toggle_folder", "open_all", "close_all"):
            return self.folders_read

        if action in ("toggle_unread", "toggle_flag") and self.counting:
            return True

        if self.busy:
            return False

        if action == "back":
            return (
                self.more_owed
                or self.pane_with_focus() == "reader-pane"
                or self.in_search
            )

        if action == "list_more":
            return self.may_be_more

        if action in ("add_like", "source"):
            return bool(self.message)

        if action in REPLIES:
            return (
                bool(self.message) and self.pane_with_focus() != "folder-pane"
            )

        if action == "open":
            return self.shown is not None

        if action == "edit_draft":
            return (
                self.highlighted_key() is not None
                and self.pane_with_focus() != "folder-pane"
            )

        if action in ON_MESSAGES:
            # Not from the tree, where it would read as the folder's.
            return (
                self.highlighted_key() is not None
                and self.pane_with_focus() != "folder-pane"
            )

        if action in ("previous_message", "next_message"):
            return self.step_to(action) is not None or (
                action == "next_message" and self.may_be_more
            )

        if action == "open_folder":
            return self.folders_read

        if action in FOLDER_ACTIONS:
            return self.folder_refusal(action) is None

        return True

    # ------------------------------------------------------------------------
    def nothing_listed(self) -> str:
        """Why a key that needs a message cannot be used, with none listed:
        a search's results have another way on than an empty folder."""
        if self.in_search:
            return "nothing matches this search; Esc leaves it."

        return "the list is empty; choose a folder first."

    # ------------------------------------------------------------------------
    def waiting_words(self) -> str:
        """Why a key cannot be used during a wait, and what Escape does
        then, as the status line says it."""
        escape = (
            "Esc undoes the drag"
            if self.drag_from is not None
            else "Esc stops it"
        )

        return f"waiting for mailctl; {escape}."

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action in ("wider", "narrower", "usual_width"):
            return "the folder tree is hidden; t shows it."

        if action == "every_header":
            if self.highlighted_key() is None:
                return self.nothing_listed()

            return "the raw source is shown; u leaves it."

        if action == "new_message" and self.removing:
            return "mail or a folder is changing; try again when it's done."

        if self.busy or action == "new_message":
            return self.waiting_words()

        if action == "back":
            return NOWHERE_BACK

        if action in REPLIES:
            if self.highlighted_key() is None:
                return self.nothing_listed()

            if self.pane_with_focus() == "folder-pane":
                return "it acts on a message; Tab goes to the list."

        if action == "edit_draft":
            return self.nothing_listed()

        if action in ("add_like", "source", *REPLIES):
            if self.shown is not None and self.reading:
                return "the message is still being read."

            return "no message is shown; choose one in the list."

        if action == "open":
            return self.nothing_listed()

        if action in ON_MESSAGES:
            if self.highlighted_key() is None:
                return self.nothing_listed()

            if action in ("delete_listed", "move_listed"):
                return "it acts on the list; Tab goes there."

            return "it acts on a message; Tab goes to the list."

        if not self.listing.get("messages") and action in (
            "previous_message",
            "next_message",
        ):
            return self.nothing_listed()

        if action == "previous_message":
            return "this is the first message."

        if action == "next_message":
            return "this is the last; there are no more."

        if action == "list_more":
            if not self.listing.get("messages"):
                return "the list is empty."

            return "there are no more messages."

        if action in ("open_folder", "toggle_folder", "open_all", "close_all"):
            return "the folders have not been read."

        if action in FOLDER_ACTIONS:
            return self.folder_refusal(action)

        return None

    # ------------------------------------------------------------------------
    def action_find(self) -> None:
        """The search form over Mail, holding the search in force, one
        refused or stopped too, in the folder listed (#584)."""
        searched = self.searched or {}
        asked: dict = searched.get("filter") or {}
        document = self.mailctl.folders
        criteria, picks = self.find_picks
        form = FindScreen(
            {"folder": self.listing.get("folder"), **searched},
            mail_folders(document) if isinstance(document, dict) else None,
            self.message,
            picks if criteria == asked.get("criteria") else (),
        )
        self.finding = form
        self.app.push_screen(form, lambda answer: self.found(form, answer))

    # ------------------------------------------------------------------------
    def found(self, form: FindScreen, answer: str | None) -> None:
        """The search form closed: run what it asks, if anything."""
        self.finding = None

        if answer is not None:
            self.find_picks = (
                (form.asked.get("filter") or {}).get("criteria"),
                form.picks,
            )
            self.search(form.asked)

    # ------------------------------------------------------------------------
    def action_find_moved(self) -> None:
        self.show_status(
            f"Find is {key_words(command(MAIL, 'find').key or '')} now."
        )

    # ------------------------------------------------------------------------
    def action_search_again(self) -> None:
        if self.searched is not None:
            self.search(self.searched, keep=True, say=True)

    # ------------------------------------------------------------------------
    def action_leave_search(self) -> None:
        """List the newest messages of the folder searched."""
        self.search({"folder": self.listing.get("folder")}, leaving=True)

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        """A button of the empty list's: what its key does."""
        event.stop()
        action = event.button.id or ""

        if self.check_action(action, ()) is True:
            self.app.call_later(self.app.run_action, action, self)

    # ------------------------------------------------------------------------
    def action_reload(self) -> None:
        """Read the folders again, then the listing shown, and say so."""
        self.read_folders(again=True, say=True)

    # ------------------------------------------------------------------------
    def action_toggle_folder(self) -> None:
        self.query_one("#tree", FolderTree).action_toggle_folder()

    # ------------------------------------------------------------------------
    def action_open_all(self) -> None:
        self.query_one("#tree", FolderTree).set_all(True)

    # ------------------------------------------------------------------------
    def action_close_all(self) -> None:
        self.query_one("#tree", FolderTree).set_all(False)

    # ------------------------------------------------------------------------
    def on_folder_tree_changed(self, event: FolderTree.Changed) -> None:
        """A folder opened or closed: remembered for the next run."""
        event.stop()
        self.mailctl.keep_state()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """Call off a drag of the divider, or a load of more messages that
        waits for the message to open; or from the message, back to the
        list, as on Filters; or from the list or the tree, leave the search
        (#636), but only warn just after a load (#623)."""
        if self.drag_from is not None:
            self.cancel_drag()

            return

        if self.more_owed:
            self.more_owed = False
            self.show_status(NOTHING_CHANGED)
            self.refresh_bindings()

            return

        if self.pane_with_focus() == "reader-pane":
            self.query_one("#messages", DataTable).focus()

        elif self.in_search:
            if time.monotonic() - self.loaded_at < ESCAPE_GRACE:
                self.loaded_at = float("-inf")
                self.show_status(
                    f"The messages are listed; {key_words('escape')} again "
                    "leaves the search."
                )

                return

            self.action_leave_search()

    # ------------------------------------------------------------------------
    def action_open(self) -> None:
        self.query_one("#messages", DataTable).action_select_cursor()

    # ------------------------------------------------------------------------
    def step_to(self, action: str) -> int | None:
        """The row Left or Right goes to, from the one highlighted; None
        past either end of the list."""
        count = len(self.listing.get("messages", []))
        row = self.query_one("#messages", DataTable).cursor_row
        row += 1 if action == "next_message" else -1

        return row if 0 <= row < count else None

    # ------------------------------------------------------------------------
    def step(self, action: str) -> None:
        """Highlight the message before or after, which the pane follows,
        the focus left where it is (#584)."""
        if (row := self.step_to(action)) is not None:
            self.query_one("#messages", DataTable).move_cursor(row=row)

            if self.in_pane:
                self.open_message()

    # ------------------------------------------------------------------------
    def action_previous_message(self) -> None:
        self.step("previous_message")

    # ------------------------------------------------------------------------
    def action_next_message(self) -> None:
        if self.step_to("next_message") is None:
            self.ask_for_more()

        else:
            self.step("next_message")

    # ------------------------------------------------------------------------
    def action_list_more(self) -> None:
        self.ask_for_more()

    # ------------------------------------------------------------------------
    def past_the_end(self) -> None:
        """A key that goes down the list, pressed on its last message:
        list more, or say there are none; nothing while a request that
        would replace the list is on its way (#623)."""
        if self.busy:
            return

        if self.may_be_more:
            self.ask_for_more()

        else:
            self.show_status(render.LAST_MESSAGE)

    # ------------------------------------------------------------------------
    def action_open_folder(self) -> None:
        tree = self.query_one("#tree", FolderTree)

        if tree.cursor_node is not None and tree.cursor_node.data:
            self.open_folder(tree.cursor_node.data)

    # ------------------------------------------------------------------------
    def action_tree(self) -> None:
        """Show or hide the folder tree; hiding it while it has the focus
        gives the focus to the list."""
        self.tree_shown = not self.tree_shown
        self.set_class(not self.tree_shown, "-tree-hidden")
        self.mailctl.prefs.folder_tree = (
            "shown" if self.tree_shown else ("hidden")
        )
        self.show_status(
            self.mailctl.kept(
                "folder_tree",
                "Folder tree shown"
                if self.tree_shown
                else "Folder tree hidden",
                quiet=True,
            )
        )

        if not self.tree_shown and self.pane_with_focus() == "folder-pane":
            self.query_one("#messages", DataTable).focus()

        elif self.tree_shown:
            self.query_one("#tree", FolderTree).focus()

        self.refresh_bindings()
        self.call_after_refresh(self.lay_out)
        self.call_after_refresh(self.restate)

    # ------------------------------------------------------------------------
    def action_flip(self) -> None:
        """The list and the message side by side, or one over the other;
        kept for the next run."""
        self.side = not self.side
        self.set_class(self.side, "-side")
        self.refresh_bindings()
        self.call_after_refresh(self.lay_out)
        app = self.mailctl
        app.prefs.layout = "side" if self.side else "stacked"
        words = "Side by side" if self.side else "The list over the message"
        self.show_status(app.kept("layout", words))

    # ------------------------------------------------------------------------
    def action_source(self) -> None:
        """The message readable, or its raw source as the server has it."""
        self.raw = not self.raw

        if self.raw and self.source is None:
            self.read_source()

        self.show_message()
        self.refresh_bindings()
        self.text_shown()

    # ------------------------------------------------------------------------
    def action_every_header(self) -> None:
        """Every header of the message, or the short list again, back at
        the text being read before, where it is the same message."""
        place = None

        if not self.every_header:
            self.read_before = (self.shown, self.place())

        elif self.read_before[0] == self.shown:
            place = self.read_before[1]

        self.every_header = not self.every_header
        self.show_message(place)
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def read_again(self) -> object:
        if self.searched is None and not self.folders_read:
            self.read_folders()

        else:
            self.read_folders(again=True)

        return None

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="folders")
    async def read_folders(
        self, again: bool = False, say: bool = False
    ) -> None:
        """Read the account's folders into the tree, then list the default
        one's messages; ``again``, the listing shown read again, and
        ``say`` so."""
        self.stop_reading()
        self.folders_unread = False
        self.listing_doing = "Reading the folders"
        self.note_pane()
        # A reload is one wait, the list's read included (#599).
        since = time.monotonic() if again else None

        try:
            listing = await self.read_folder_list(
                since=since, redo=lambda: self.read_folders(again, say)
            )

        except Stopped:
            self.follow_on()

            return

        except (ApiError, ApiGone) as exc:
            # A first run says what settings are missing; that stays.
            if not self.mailctl.needs_settings:
                self.folders_unread = not self.folders_read
                self.failed(
                    exc,
                    "Read the folders",
                    "Couldn't read the folders",
                    "Ctrl+R",
                )

            # A reload whose folders failed still reads the listing again,
            # since that is no reason to keep a stale list (#584). It does
            # not where the list would fail in the same way, or where
            # reading it would send again a password that was not accepted
            # (#599).
            if (
                not again
                or isinstance(exc, ApiGone)
                or retry.never_connected(exc)
                or retry.tls_unsafe(exc)
                or retry.login_unaccepted(exc)
            ):
                self.follow_on()

                return

            # What failed stays on the tip row.
            say = False

        else:
            self.show_folders(listing if isinstance(listing, dict) else {})

        finally:
            self.listing_doing = ""
            self.note_pane()

        if again:
            self.list_again(say=say, since=since)

        elif self.searched is None:
            self.search({})

    # ------------------------------------------------------------------------
    def list_again(
        self,
        asked: dict | None = None,
        say: bool = False,
        since: float | None = None,
    ) -> None:
        """Read the listing shown again, keeping the user's place: what it
        is ``asked`` by, or the last search as it was asked, the folder
        the API named only where it was asked without one; ``since``, when
        the reload it is part of began."""
        if asked is not None:
            self.unshown = False

        params = dict(self.searched or {} if asked is None else asked)

        if "folder" not in params and (folder := self.listing.get("folder")):
            params["folder"] = folder

        self.search(params, keep=True, say=say, since=since)

    # ------------------------------------------------------------------------
    async def read_folder_list(
        self,
        if_stopped: str = "",
        since: float | None = None,
        redo: Callable[[], object] | None = None,
    ) -> object:
        """``folder.list`` with how many messages each folder holds, for
        the tree; without, where the provider or the server cannot count
        them in one request, so the folders still show (#584)."""
        refresher = self.mailctl.refresher

        while True:
            try:
                return await self.ask(
                    "folder.list",
                    refresher.params(),
                    doing="Reading the folders",
                    if_stopped=if_stopped,
                    since=since,
                    redo=redo,
                )

            except ApiError as exc:
                if not refresher.no_counts(exc):
                    refresher.unread(exc)

                    raise

    # ------------------------------------------------------------------------
    def show_folders(self, document: dict) -> None:
        """The folders as a tree, the inbox first; the folder listed is
        shown, and the folders open stay open for the run (#584)."""
        tree = self.query_one("#tree", FolderTree)
        cursor = tree.at_cursor()
        was_on = cursor.name if cursor is not None else ""
        now_on = self.follow_rename(document, was_on)
        self.mailctl.folders = document
        tree.marks_hidden = self.offers("toggle_webmail")
        tree.load(document, self.mailctl.open_folders)
        self.mark_folder(
            str(self.listing.get("folder") or ""),
            stay=now_on in tree.folders,
        )

        if now_on != was_on:
            tree.reveal(now_on)
            self.mailctl.keep_state()

        self.folders_read = True
        self.note_total()
        self.mailctl.refresher.was_read()
        self.refresh_bindings()
        self.call_after_refresh(self.restate)

    # ------------------------------------------------------------------------
    def show_refreshed(self, document: dict) -> None:
        """The folders read by themselves: their counts and rows change,
        and nothing else of the screen's (#600)."""
        # The user's own rename, whose read of the folders failed.
        if self.renamed is not None:
            self.show_folders(document)

            return

        tree = self.query_one("#tree", FolderTree)
        opened = str(self.listing.get("folder") or "")
        was_there = opened in tree.folders
        self.mailctl.folders = document
        tree.reload(document, self.mailctl.open_folders)
        self.note_total()
        self.refresh_bindings()
        self.restate()

        if was_there and opened not in tree.folders:
            self.show_status(
                "The open folder is gone; choose another in the tree."
            )

    # ------------------------------------------------------------------------
    def total_now(self) -> int | None:
        """How many messages the open folder holds, as last read; None
        where that is not known."""
        tree = self.query_one("#tree", FolderTree)
        folder = tree.folders.get(str(self.listing.get("folder") or ""))

        return folder.messages if folder is not None else None

    # ------------------------------------------------------------------------
    def note_total(self) -> None:
        """The folders have been read: the first count after the list is
        the one the list goes with, where the list has not everything."""
        self.counted = True

        if self.total_then is None and self.listing:
            self.total_then = self.total_now()

    # ------------------------------------------------------------------------
    def list_behind(self) -> bool:
        """Whether the open folder holds another number of messages than
        when it was listed, a search aside (#600)."""
        total = self.total_now()

        return (
            self.counted
            and not self.in_search
            and None not in (total, self.total_then)
            and total != self.total_then
        )

    # ------------------------------------------------------------------------
    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        """The folder the tree's cursor is on, by its full path, which the
        narrow tree may have cut."""
        event.stop()
        self.show_where()
        self.restate()

    # ------------------------------------------------------------------------
    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        """The pane follows the highlight."""
        event.stop()

        # Not the reload's own move, which this event may be.
        if self.highlighted_key() != self.moved_to:
            self.moved_to = None

        self.follow()
        self.show_where()
        self.restate()

    # ------------------------------------------------------------------------
    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        event.stop()

        if event.node.data and not self.busy:
            self.open_folder(str(event.node.data))

    # ------------------------------------------------------------------------
    def open_folder(self, folder: str) -> None:
        """List ``folder``'s messages, its newest first; one that holds
        folders, not mail, is opened or closed instead, where any are inside
        it."""
        tree = self.query_one("#tree", FolderTree)
        found = tree.folders.get(folder)

        if found is not None and not found.listed:
            if found.children:
                tree.set_open(folder, folder not in tree.open)

            self.show_status(
                f"{one_line(found.part)} holds folders, not mail."
            )

            return

        self.search({"folder": folder})

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="search")
    async def search(
        self,
        params: dict,
        leaving: bool = False,
        keep: bool = False,
        say: bool = False,
        since: float | None = None,
    ) -> None:
        """List what ``params`` ask for; ``leaving`` a search, which stays
        in force until the folder is read (#636). ``keep``, the listing
        shown is read again, as many messages as it holds, and the user's
        place in it kept, unless its results were never shown; ``say``, the
        tip row tells it (#646)."""
        self.stop_reading()
        before = self.searched, self.unshown
        self.searched = params
        self.unshown = self.unshown or not keep
        self.refresh_bindings()
        folder = params.get("folder")
        doing = (
            f"{'Listing' if leaving else 'Searching'} {render.quoted(folder)}"
            if folder
            else "Searching the default folder"
        )
        self.listing_doing = doing
        self.note_pane()

        try:
            listing = await self.ask(
                "mail.search",
                params if self.unshown else self.as_many(params),
                doing=doing,
                since=since,
                redo=lambda: self.search(params, leaving, keep, say),
            )

        except Stopped:
            if leaving:
                self.searched, self.unshown = before

            self.follow_on()

            return

        except (ApiError, ApiGone) as exc:
            if leaving:
                self.searched, self.unshown = before
                again = key_words("escape")
                # In the popup itself Escape is Close.
                self.failed(
                    exc,
                    command(MAIL, "leave_search").description,
                    "Couldn't leave the search",
                    again,
                    ""
                    if retry.refusal(exc)
                    else f"Close this, then {again} tries again.",
                    retry_key=again,
                )

            else:
                self.failed(
                    exc, "Find mail", "Couldn't find the mail", "Ctrl+R"
                )

            self.follow_on()

            return

        finally:
            self.listing_doing = ""
            self.note_pane()
            self.refresh_bindings()

        self.show_listing(listing, params, say)

        if leaving:
            self.query_one("#messages", DataTable).focus()

    # ------------------------------------------------------------------------
    def as_many(self, params: dict) -> dict:
        """``params``, by which the listing shown is read again, asking for
        as many messages as it holds, where more were listed than its
        search lists at a time (#623)."""
        listed = len(self.listing.get("messages", []))

        return (
            {**params, "limit": listed}
            if 0 < self.own_number < listed
            else params
        )

    # ------------------------------------------------------------------------
    def ask_for_more(self) -> None:
        """List more messages, once the message on its way, if any, has
        been read: the API answers one request at a time, so asking now
        would leave the pane empty meanwhile (#623)."""
        if self.reading or any(
            worker.group == "source" and not worker.is_finished
            for worker in self.workers
        ):
            self.more_owed = True
            self.refresh_bindings()

        else:
            self.load_more()

    # ------------------------------------------------------------------------
    def load_owed(self) -> None:
        """The message is read: list more, where that waited for it."""
        if self.more_owed:
            self.more_owed = False
            self.load_more()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="search")
    async def load_more(self) -> None:
        """Read the listing shown again with its search's own number more,
        the API having no way to ask for those after the last one (#623).
        Where new mail has pushed the message highlighted past the end of
        that, ask again for enough to hold it."""
        folder = self.listing.get("folder")
        listed = len(self.listing.get("messages", []))
        limit = listed + self.own_number
        listing: dict = {}
        pushed = False
        self.loading_more = True
        self.refresh_bindings()

        try:
            for _ in range(LOAD_REQUESTS):
                listing = await self.ask(
                    "mail.search",
                    {
                        **self.listed,
                        "folder": folder,
                        "limit": limit,
                        "previews": False,
                    },
                    doing="Listing more messages",
                )
                pushed = self.pushed_off(listing, limit - listed)

                if not pushed:
                    break

                limit = listed + self.own_number + self.new_in(listing)[0]

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            named = command(MAIL, "list_more")
            self.failed(
                exc,
                named.description,
                "Couldn't list more messages",
                then="The messages already listed are still here. To try "
                f"again, press {key_words('down')} on the last one, or choose "
                f'"{named.description}" in the {named.menu} menu.',
                retry_key=key_words("down"),
            )

            return

        finally:
            self.loading_more = False
            self.note_pane()
            self.refresh_bindings()

        words = MUCH_NEW_MAIL if pushed else self.loaded_words(listing)
        self.show_listing(listing, self.listed, say=False, loaded=True)
        self.show_status(words)

    # ------------------------------------------------------------------------
    def new_in(self, listing: dict) -> tuple[int, int]:
        """How many messages of ``listing``, the one shown with more asked
        for, are new to it: at the top, and below the first one it had."""
        before = {item.get("uid") for item in self.listing["messages"]}
        new = [
            item.get("uid") not in before
            for item in listing.get("messages", [])
        ]
        top = new.index(False) if False in new else len(new)

        return top, sum(new) - top

    # ------------------------------------------------------------------------
    def pushed_off(self, listing: dict, added: int) -> bool:
        """Whether the message highlighted is not in ``listing`` because
        more new ones came in at the top than the rows ``added`` to what
        was asked for, and not because it is gone."""
        place = self.kept_place(listing)

        return (
            place is not None
            and not place[1]
            and bool(listing.get("more"))
            and self.new_in(listing)[0] > added
        )

    # ------------------------------------------------------------------------
    def loaded_words(self, listing: dict) -> str:
        """What ``listing``, the one shown with more asked for, brought."""
        if (place := self.kept_place(listing)) is None:
            return "The folder changed on the server; the list starts again."

        table = self.query_one("#messages", DataTable)
        last = table.cursor_row == table.row_count - 1
        top, more = self.new_in(listing)

        return render.loaded_words(
            more, top, bool(listing.get("more")), place[1], last
        )

    # ------------------------------------------------------------------------
    def show_listing(
        self, listing: dict, asked: dict, say: bool, loaded: bool = False
    ) -> None:
        """Lay out ``mail.search``'s document, the answer to ``asked``; the
        folder named is the one the API searched, which may be spelt
        otherwise than typed. A new listing starts at its top, with the
        focus; one read again keeps the user's place and focus (#646), and
        one ``loaded`` with more messages also keeps the tree's cursor and
        a refused mark (#623)."""
        table = self.query_one("#messages", DataTable)
        again = not self.unshown
        was_on = self.highlighted_key()
        place = None if self.unshown else self.kept_place(listing)
        row, still_listed = place or (0, False)
        top = kept_top(table, row) if place else 0

        # Whether the user was on the draft whose form was left, and it has
        # gone for the one saved in its place: nothing there is new to them.
        replaced = False

        if place and self.wants_row and was_on == self.wants_row[0]:
            uids = [each.get("uid") for each in listing.get("messages", [])]
            left, saved = self.wants_row

            if saved in uids:
                row, still_listed = uids.index(saved), True
                replaced = left[2] not in uids

        self.wants_row = None
        self.listing = listing
        self.listed = asked

        if self.unshown:
            self.own_number = 0

        if "limit" in asked:
            self.own_number = asked["limit"] or 0

        elif listing.get("more") and not self.own_number:
            self.own_number = len(listing.get("messages", []))

        # ``mail.search`` gives no total, so a list with more to it takes
        # the next count read (#600).
        self.total_then = (
            None if listing.get("more") else len(listing.get("messages", []))
        )
        self.counted = False

        if self.unshown and not self.in_search:
            self.mailctl.refresher.due_now()

        self.unshown = False
        self.loaded_at = time.monotonic() if loaded else float("-inf")

        if not (loaded and place):
            self.marks_refused = None

        self.lay_out()
        table.move_cursor(row=row)
        now_on = self.highlighted_key()

        if not again or replaced:
            self.moved_to = None

        elif was_on is not None and now_on != was_on:
            self.moved_to = now_on

        if place:
            # The table knows its new height, so how far it scrolls, only
            # once it is drawn.
            table.call_after_refresh(scroll_to_top, table, top)

        self.show_steady(self.listing_steady())
        self.show_where()

        if not (loaded and place):
            self.mark_folder(
                str(listing.get("folder") or ""), stay=place is not None
            )

        self.follow()
        self.note_pane()
        self.refresh_bindings()
        self.look_for_drafts()

        # An empty listing leaves nothing in the message to read either.
        if self.pane_with_focus() == "reader-pane":
            leaves = place is None or not listing.get("messages")

        else:
            leaves = place is None and bool(listing.get("messages"))

        if leaves:
            table.focus()

        if place and say:
            self.show_status(
                "Reloaded."
                if still_listed or not listing.get("messages")
                else "Reloaded. The message you were on is no longer listed."
            )

    # ------------------------------------------------------------------------
    def look_for_drafts(self) -> None:
        """Ask, once for each mailctl started, whether it knows drafts: an
        older one is Mail's as it was (#544 - drafts)."""
        if (
            self.in_drafts
            and self.mailctl.old_drafts is None
            and self.mailctl.capabilities.get("send") is True
        ):
            self.mailctl.old_drafts = False
            self.ask_of_drafts()

    # ------------------------------------------------------------------------
    @work(group="drafts")
    async def ask_of_drafts(self) -> None:
        """With no ``uid``, so that nothing is read: a mailctl that knows
        the method refuses it for that. Said nowhere, whatever it is."""
        client = self.mailctl.client

        try:
            await client.request("mail.draft.show", {})

        except ApiError as exc:
            if exc.code == NO_METHOD and client is self.mailctl.client:
                self.mailctl.old_drafts = True
                self.refresh_bindings()

        except ApiGone:
            return

    # ------------------------------------------------------------------------
    def kept_place(self, listing: dict) -> tuple[int, bool] | None:
        """The row of ``listing``, the one shown read again, that keeps the
        user's place, and whether the message highlighted now is still
        listed. Where it is gone, the nearest one left: the first below it,
        else above it, else the top. None where the folder has been
        renumbered, so a UID may name another message."""
        for part in ("folder", "uidvalidity"):
            if self.listing.get(part) != listing.get(part):
                return None

        messages = self.listing.get("messages", [])
        row = self.query_one("#messages", DataTable).cursor_row
        rows = {
            item.get("uid"): place
            for place, item in enumerate(listing.get("messages", []))
        }

        for item in [*messages[row:], *reversed(messages[:row])]:
            if (uid := item.get("uid")) in rows:
                return rows[uid], item is messages[row]

        return 0, not messages

    # ------------------------------------------------------------------------
    def mark_folder(self, folder: str, stay: bool = False) -> None:
        """Draw the folder listed bold, its parents open, and put the
        tree's cursor on it; or ``stay``, leave its parents as they are,
        and the cursor where the user has it, while the tree has the focus
        (#646)."""
        tree = self.query_one("#tree", FolderTree)
        tree.mark(folder, stay=stay and self.focused is tree, again=stay)

    # ------------------------------------------------------------------------
    def empty_words(self) -> str:
        """What the list pane says where nothing is listed, and for an
        empty folder the next step; a search's are its buttons."""
        if not self.listing or self.listing.get("messages"):
            return ""

        folder = render.quoted(self.listing.get("folder", ""))

        if self.in_search:
            return f"Nothing in {folder} matches this search."

        if self.edits_drafts and self.offers("edit_draft"):
            return (
                "No drafts. A message you are writing can be saved here. c "
                "writes one."
            )

        if not self.tree_shown:
            return (
                f"{folder} is empty. t shows the folders, to choose another."
            )

        return f"{folder} is empty. Choose another folder in the tree."

    # ------------------------------------------------------------------------
    def other_folder(self) -> str:
        """What the status line says of the folder highlighted in the tree,
        while the tree has the focus and that folder is not the open one;
        empty otherwise (#529)."""
        tree = self.query_one("#tree", FolderTree)
        found = tree.at_cursor()

        if (
            self.focused is not tree
            or found is None
            or found.name == self.listing.get("folder")
        ):
            return ""

        return "Enter opens it." if found.listed else "Holds only folders."

    # ------------------------------------------------------------------------
    def listing_steady(self) -> str:
        """The status line while the listing shows: only what the screen
        does not. On the last message, the key that looks for more, first
        so that it is never the part cut off (#623). That it is a search's
        results, and what leaves them; how many messages the open folder
        holds, where the tree does not show it whole and the listing has
        fewer; and that there may be more than are listed. Before those two,
        that the folders are out of date, which is also said beside another
        folder's name, and that the list is behind its folder (#600). The
        folder and the count listed are at the line's start, and an empty
        listing is said in the list pane (#584, #636). The rest is not said
        beside another folder's name (#529)."""
        stale = self.mailctl.refresher.words()

        if other := self.other_folder():
            return f"{other} {stale}".rstrip()

        words = []
        table = self.query_one("#messages", DataTable)
        key = {"list-pane": "down", "reader-pane": "right"}.get(
            self.pane_with_focus()
        )
        at_end = (
            self.may_be_more
            and key is not None
            and table.cursor_row == len(self.listing["messages"]) - 1
        )

        if at_end and key is not None:
            words.append(f"{key_words(key)} looks for more.")

        if self.in_search and self.listing.get("messages"):
            words.append(f"Search; {key_words('escape')} leaves it.")

        if stale:
            words.append(stale)

        if self.list_behind():
            words.append("Folder changed; Ctrl+R lists it.")

        if counts := self.folder_counts():
            words.append(counts)

        if self.may_be_more and not at_end:
            words.append("The newest messages only; there may be more.")

        return " ".join(words)

    # ------------------------------------------------------------------------
    def folder_counts(self) -> str:
        """How many messages the open folder holds, as the folders were
        last read, where the tree does not show it and the line's start,
        which counts those listed, says fewer; empty otherwise."""
        tree = self.query_one("#tree", FolderTree)
        opened = str(self.listing.get("folder") or "")

        if self.tree_shown and tree.shows_whole(opened):
            return ""

        total = self.total_now()
        listed = len(self.listing.get("messages", []) or [])

        if not total or total == listed:
            return ""

        return f"{total} message{'' if total == 1 else 's'} in the folder."

    # ------------------------------------------------------------------------
    def restate(self) -> None:
        """The steady words again, as the tree's width or the folders read
        or the highlight there changes; a note or a wait is left standing."""
        if not self.query("#tree"):
            # Composing: the panes are not there yet.
            return

        self.show_steady(self.listing_steady())

    # ------------------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter on a row, or a double click on it, goes into the message,
        as on Filters; one whose read failed or was stopped is read again
        (#584)."""
        event.stop()

        if self.shown is None or self.busy:
            return

        self.moved_to = None
        self.read_unread(self.shown)
        self.query_one("#reader", Reader).focus()
        self.touched()

    # ------------------------------------------------------------------------
    def on_reader_entered(self, event: Reader.Entered) -> None:
        event.stop()

        if self.shown is not None and not self.busy:
            self.moved_to = None
            self.read_unread(self.shown)

    # ------------------------------------------------------------------------
    def read_unread(self, key: tuple) -> None:
        """Read the message ``key`` names, where the pane has not got it
        and it is not on its way."""
        if not self.message and not self.reading:
            self.pane_words = "Opening the message ..."
            self.show_message()
            self.read_worker = self.view(key)

    # ------------------------------------------------------------------------
    def highlighted_key(self) -> tuple | None:
        """The message highlighted, as (folder, UIDVALIDITY, UID); None
        where the list is empty."""
        messages = self.listing.get("messages", [])
        row = self.query_one("#messages", DataTable).cursor_row

        if not 0 <= row < len(messages) or not isinstance(messages[row], dict):
            return None

        return (
            self.listing.get("folder"),
            self.listing.get("uidvalidity"),
            messages[row].get("uid"),
        )

    # ------------------------------------------------------------------------
    def follow(self) -> None:
        """The pane to the message highlighted: what it shows goes at once,
        and the message is read once the highlight has rested on it for
        ``FOLLOW_AFTER``, so a run of quick moves reads only the last
        (#584). Nothing is read once a login was not accepted, since each
        move would send it again; Enter reads the message (#599)."""
        may_read = self.mailctl.retries.may_send(retry.MAIL)
        key = self.highlighted_key()

        # One that comes into the pane by itself is not open (#519).
        if key != self.open_key:
            self.close_message()

        if key is not None and key != self.kept_unread:
            self.kept_unread = None

        if key == self.shown:
            if self.source_owed and self.raw and not self.busy and may_read:
                self.read_source()

            return

        self.stop_reading(moving=True)
        self.shown = key
        self.message = {}
        self.source = None
        self.source_owed = False
        self.pane_words = "Opening the message ..." if key else ""

        if key is not None and not may_read:
            self.pane_words = self.not_read()

        elif key is not None:
            self.follow_timer = self.set_timer(FOLLOW_AFTER, self.read_shown)

        self.show_message()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def not_read(self) -> str:
        """What the pane says of a message not read because a login was not
        accepted."""
        return (
            NOT_READ_REFUSED
            if self.mailctl.login_refused_for(retry.MAIL)
            else NOT_READ
        )

    # ------------------------------------------------------------------------
    def follow_on(self) -> None:
        """A listing asked for did not come: read on with the message that
        was being read when it was asked. Under a popup or in another
        section, that waits until Mail is back (:meth:`on_screen_resume`)."""
        if self.is_current and self.app.is_running:
            self.follow()

    # ------------------------------------------------------------------------
    def read_afresh(self) -> None:
        """Back from another section: read what the pane could not."""
        if not self.message:
            self.shown = None

        elif self.raw and self.source is None:
            self.source_owed = True

        self.follow()

    # ------------------------------------------------------------------------
    def read_shown(self) -> None:
        """The highlight has rested: read the message it is on, once
        nothing else is on its way."""
        self.follow_timer = None

        if self.shown is None:
            return

        if self.busy:
            self.follow_timer = self.set_timer(FOLLOW_AFTER, self.read_shown)

            return

        # A login may have been refused since the wait began (#599).
        if self.mailctl.retries.may_send(retry.MAIL):
            self.read_worker = self.view(self.shown)

        else:
            self.pane_words = self.not_read()
            self.show_message()

        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def stop_reading(self, moving: bool = False) -> None:
        """Stop reading the message the pane follows: the highlight has
        left it (``moving``), or something else is asked, and the API
        answers one request at a time. Whatever was not read is read again
        once the highlight next rests on it. A load of more messages that
        waited for it is dropped, unless the highlight only moved."""
        if not moving:
            self.more_owed = False

        if self.follow_timer is not None:
            self.follow_timer.stop()
            self.follow_timer = None

        wait = self.wait

        if wait is not None and self.opening:
            # As Escape stops it, without the words: the worker ends on
            # Stopped, and an answer that still comes is no one's.
            self.mailctl.retries.end(wait, Stopped())
            self.wait = None
            self.waited(wait)

        else:
            # A read not yet waiting has nothing to cancel yet.
            self.workers.cancel_group(self, "view")
            self.workers.cancel_group(self, "source")

        if not self.message:
            self.shown = None

        elif self.raw and self.source is None:
            self.source_owed = True

    # ------------------------------------------------------------------------
    def not_read_again(self) -> None:
        # The folders' read was the one stopped, if they never showed.
        self.folders_unread = not self.folders_read
        self.note_pane()
        super().not_read_again()

    # ------------------------------------------------------------------------
    def leave(self) -> None:
        """Going to another section: the message the pane follows is not
        read meanwhile, and is read on coming back; nor is it open."""
        self.close_message()
        self.away = True
        self.more_owed = False

        if self.opening or self.follow_timer is not None:
            self.stop_reading()
            self.refresh_bindings()

        super().leave()

    # ------------------------------------------------------------------------
    def action_stop(self) -> None:
        """Stop the wait, and the load of more messages it is ahead of."""
        self.more_owed = False
        super().action_stop()

    # ------------------------------------------------------------------------
    def on_screen_suspend(self) -> None:
        """Something is over Mail, or another section is up."""
        self.mailctl.refresher.give_way()

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        # A menu closed on the way to another section.
        if self.app.screen is not self:
            return

        self.mailctl.refresher.arm()
        self.follow()

        # Back from another section, not from a popup.
        if self.away:
            self.away = False

            if self.in_pane:
                self.open_message()

    # ------------------------------------------------------------------------
    def note_pane(self) -> None:
        """Say again what each pane holds, where it holds no message."""
        # Composing: the panes are not there yet, and say so once they are.
        if self.query("#body"):
            self.show_empty()

            if not self.message:
                self.show_message()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="view")
    async def view(self, key: tuple) -> None:
        """Read the message ``key`` names from the folder the listing came
        from, pinned to the UIDVALIDITY the listing reported, so the API
        refuses it should the folder have been renumbered since. Every
        read is a peek: only opening the message marks it read (#519). An
        answer for a message the highlight has left is no one's."""
        folder, uidvalidity, uid = key
        params: dict = {"uid": uid, "folder": folder}

        if uidvalidity is not None:
            params["uidvalidity"] = uidvalidity

        try:
            document = await self.ask(
                "mail.view",
                params,
                doing=f"Opening the message in {render.quoted(folder)}",
                redo=self.read_afresh,
            )

        except Stopped:
            if key == self.shown and not self.message:
                self.pane_words = NOT_READ
                self.show_message()

            return

        except (ApiError, ApiGone) as exc:
            if key == self.shown and not self.message:
                words = (
                    popup.error_words(exc)[0]
                    if retry.connection_failed(exc)
                    else render.failure(exc, again="Enter")
                )

                if retry.same_password(exc):
                    words += f"\n\n{RESTART}"

                # A declined password already says Enter asks again.
                elif "Enter" not in words:
                    words += (
                        "\n\nEnter reads it again; the list works as before."
                    )

                self.pane_words = words
                self.show_message()
                self.refresh_bindings()

                # The pane says a refusal of this message where it would
                # be, and the list works on; a connection that failed is
                # the user's to see to, so a popup says that (#584).
                if retry.connection_failed(exc):
                    self.failed(
                        exc,
                        "Open the message",
                        "Couldn't open the message",
                        "Enter",
                        once=True,
                    )

                # The list would fail as this did, send again the password
                # just refused, or ask for the one just declined.
                if (
                    isinstance(exc, ApiGone)
                    or retry.connection_failed(exc)
                    or retry.login_unaccepted(exc)
                ):
                    self.more_owed = False

                self.load_owed()

            return

        if key != self.shown:
            return

        self.message = (
            document.get("message", {}) if isinstance(document, dict) else {}
        )
        self.source = None
        self.pane_words = ""

        if self.finding is not None:
            self.finding.know(self.message)

        self.show_message()
        self.show_where()
        self.refresh_bindings()

        self.text_shown()

        if self.raw:
            self.read_source()

        else:
            self.load_owed()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="source")
    async def read_source(self) -> None:
        """Read the open message's raw source, as the server has it."""
        self.source_owed = False
        message = self.message

        if not message:
            return

        params: dict = {
            "uid": message.get("uid"),
            "folder": message.get("folder"),
            "raw": True,
        }

        if message.get("uidvalidity") is not None:
            params["uidvalidity"] = message["uidvalidity"]

        try:
            document = await self.ask(
                "mail.view",
                params,
                doing="Reading the message's raw source",
                redo=self.read_afresh,
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.failed(
                exc,
                "Show the raw source",
                "Couldn't read the raw source",
                "u",
            )
            self.more_owed = False

            return

        if message is self.message and isinstance(document, dict):
            self.source = document.get("source") or {}
            self.show_message()
            self.text_shown()
            self.load_owed()

    # ------------------------------------------------------------------------
    def show_message(self, place: tuple[str, int] | None = None) -> None:
        """The message open, readable or as its source, in the reader; at
        ``place`` in its text, or at the top."""
        headers = self.query_one("#headers", Static)
        body = self.query_one("#body", Static)
        headers.set_class(self.raw or not self.message, "-raw")

        if not self.message:
            body.update(Text(self.pane_note()))

        elif self.raw:
            body.update(Text(self.source_text()))

        else:
            headers.update(Text(self.headers()))
            body.update(Text(self.body()))

        if place is None:
            self.query_one("#reader", ScrollableContainer).scroll_home(
                animate=False
            )

        else:
            self.go_to_place(place)

        self.show_where()

    # ------------------------------------------------------------------------
    def pane_note(self) -> str:
        """What the pane says while it holds no message: the message being
        read, or why it was not; or the folder being read (#584). Nothing
        where the list is empty, which the list pane says (#636)."""
        if self.loading_more and self.reading:
            return AFTER_LOADING

        if self.pane_words:
            return self.pane_words

        if self.listing_doing:
            return f"{self.listing_doing} ..."

        if self.listing and not self.listing.get("messages"):
            return ""

        if self.folders_unread:
            return (
                FOLDERS_REFUSED
                if self.mailctl.login_refused_for(retry.MAIL)
                else FOLDERS_UNREAD
            )

        return "Choose a folder; the message highlighted in it shows here."

    # ------------------------------------------------------------------------
    def headers(self) -> str:
        """The headers the preferences name, or every one, then a blank
        line before the body; none named, and nothing at all."""
        self.drawn_width = self.query_one("#reader", Reader).size.width
        width = self.beside_bar(self.drawn_width)

        if self.every_header:
            words = render.every_header(self.message, width)

        else:
            words = render.header_block(
                self.message, self.mailctl.prefs.headers, width
            )
            words = "\n".join(
                filter(None, [words, *self.sent_to_lines(width)])
            )

        return words + "\n" if words else ""

    # ------------------------------------------------------------------------
    def sent_to_lines(self, width: int) -> list[str]:
        """The addresses the message was sent to beside the mailbox's own,
        and the header each is from (#540 - reply)."""
        sent_to = self.message.get("sent_to")
        lines = []

        for index, each in enumerate(
            sent_to if isinstance(sent_to, list) else []
        ):
            if (
                not isinstance(each, dict)
                or not each.get("header")
                or each.get("own") is not False
            ):
                continue

            words = (
                f"Sent to: {one_line(str(each.get('address') or ''))} "
                f"({one_line(str(each['header']))})"
            )

            if index == 0 and self.recipient() is not None:
                words += "   A replies from it"

            lines += render.fold(words, width, "  ")

        return lines

    # ------------------------------------------------------------------------
    def beside_bar(self, width: int) -> int:
        """The columns for text in a pane ``width`` wide, its scroll bar
        shown and its padding a column either side."""
        reader = self.query_one("#reader", Reader)

        return max(10, width - 2 - reader.styles.scrollbar_size_vertical)

    # ------------------------------------------------------------------------
    def text_lines(self, part: str, width: int) -> list[int]:
        """How much text is on each line of ``part`` of the message, the
        headers or the body, wrapped to ``width``: its characters but for
        spaces, which wrapping adds and drops, and one for a blank line."""
        widget = self.query_one(f"#{part}", Static)
        strips = Visual.to_strips(
            widget, widget.visual, width, None, widget.visual_style
        )

        return [len("".join(strip.text.split())) or 1 for strip in strips]

    # ------------------------------------------------------------------------
    def place(self) -> tuple[str, int] | None:
        """The text at the top of the pane, as the part it is in and how
        much of that is above it, which holds at any width; None at the
        top, and where no readable message is shown. Only text longer
        than the pane scrolls, so the scroll bar is there."""
        top = round(self.query_one("#reader", Reader).scroll_target_y)

        if not self.message or self.raw or not top:
            return None

        width = self.beside_bar(self.drawn_width)

        if top < len(lines := self.text_lines("headers", width)):
            return "headers", sum(lines[:top])

        top -= len(lines)

        return "body", sum(self.text_lines("body", width)[:top])

    # ------------------------------------------------------------------------
    def go_to_place(self, place: tuple[str, int]) -> None:
        """Put the text ``place`` names back at the top of the pane."""
        reader = self.query_one("#reader", Reader)
        width = self.beside_bar(reader.size.width)
        part, above = place
        top = len(self.text_lines("headers", width)) if part == "body" else 0

        for line in self.text_lines(part, width):
            if above < line:
                break

            above -= line
            top += 1

        reader.scroll_to(y=top, animate=False, immediate=True, force=True)

        # At the text's end there is no such line until the new text is
        # laid out.
        if reader.scroll_target_y < top:
            reader.call_after_refresh(
                reader.scroll_to,
                y=top,
                animate=False,
                immediate=True,
                force=True,
            )

    # ------------------------------------------------------------------------
    def on_reader_resized(self, event: Reader.Resized) -> None:
        """The headers wrapped to the pane's new width, the text being read
        kept at its top."""
        event.stop()

        if self.query_one("#reader", Reader).size.width != self.drawn_width:
            self.redraw_headers()

    # ------------------------------------------------------------------------
    def body(self) -> str:
        body = self.message.get("body")

        if not isinstance(body, str) or not body.strip():
            return "This message has no text.\nu shows the source."

        return block(body)

    # ------------------------------------------------------------------------
    def source_text(self) -> str:
        """The raw source, its control characters escaped as the body's
        are; where it was cut short, how much was left out."""
        source = self.source

        if source is None:
            return "Reading the source ..."

        text = block(str(source.get("text", "")))

        if source.get("truncated"):
            text += (
                f"\n\n(The rest, {one_line(str(source.get('omitted')))} "
                "bytes, is left out.)"
            )

        return text

    # ------------------------------------------------------------------------
    # Marking read and unread, and flagging
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def open_message(self) -> None:
        """The user has opened the message highlighted: the focus put in
        the pane, or something done there (#519)."""
        self.close_message()
        self.open_key = self.highlighted_key()
        self.text_shown()

    # ------------------------------------------------------------------------
    def close_message(self) -> None:
        """No message is open: a countdown for one ends, nothing sent."""
        self.stop_counting()
        self.open_key = None
        self.open_seen = False

    # ------------------------------------------------------------------------
    def touched(self) -> None:
        """Something done in the pane opens a message that came into it by
        itself."""
        if self.in_pane and self.open_key != self.highlighted_key():
            self.open_message()

    # ------------------------------------------------------------------------
    def on_reader_touched(self, event: Reader.Touched) -> None:
        event.stop()
        self.touched()

    # ------------------------------------------------------------------------
    def text_shown(self) -> None:
        """Once the text of the message open shows, readable or as its
        source, mark it read after the ``mark_read_after`` delay; once for
        each time it is opened, so a mark that fails is not tried again."""
        key = self.open_key

        if (
            self.open_seen
            or key is None
            or key != self.shown
            or not self.message
            or (self.raw and self.source is None)
        ):
            return

        self.open_seen = True
        delay = self.mailctl.prefs.mark_read_after

        if (
            delay == NEVER
            or not self.offers("toggle_unread")
            or not self.marks_itself(key)
        ):
            return

        if not delay:
            self.mark(key)

            return

        self.counting = int(delay)
        self.prompt_first = True
        self.show_prompt(self.count_words())
        self.count_timer = self.set_interval(COUNT_EVERY, self.count)

    # ------------------------------------------------------------------------
    def marks_itself(self, key: tuple) -> bool:
        """Whether opening the message ``key`` names marks it read; not
        where that would send again a login not accepted (#599)."""
        item = self.listed_item(key)

        return (
            item is not None
            and render.read_mark(item) == "u"
            and key != self.kept_unread
            and key[0] != self.marks_refused
            and self.mailctl.retries.may_send(retry.MAIL)
        )

    # ------------------------------------------------------------------------
    def count_words(self) -> str:
        return (
            f"Marks read in {self.counting} s. "
            f"{self.mark_key()} keeps it unread."
        )

    # ------------------------------------------------------------------------
    def mark_key(self, action: str = "toggle_unread") -> str:
        return key_words(command(MAIL, action).key or "")

    # ------------------------------------------------------------------------
    def count(self) -> None:
        """A second of the delay has passed."""
        # A tick already on its way when the countdown ended.
        if not self.counting:
            return

        # Another section, gone to from a screen over this one.
        if self.app.current_mode != self.SECTION:
            self.close_message()
            self.away = True

            return

        key = self.open_key

        if key is None or not self.marks_itself(key):
            self.stop_counting()

            return

        if self.counting > 1:
            self.counting -= 1
            self.show_prompt(self.count_words())

            return

        self.stop_counting()
        self.mark(key)

    # ------------------------------------------------------------------------
    def stop_counting(self) -> None:
        if self.count_timer is None:
            return

        self.count_timer.stop()
        self.count_timer = None
        self.counting = 0
        self.prompt_first = False
        self.prompt_words = ""
        # A note from under the countdown is old by now.
        self.show_status("")

    # ------------------------------------------------------------------------
    @property
    def message_unread(self) -> bool:
        """Whether the message highlighted is unread, for its menu entry."""
        key = self.highlighted_key()
        item = self.listed_item(key) if key is not None else None

        return item is not None and render.read_mark(item) == "u"

    # ------------------------------------------------------------------------
    @property
    def message_flagged(self) -> bool:
        """Whether the message highlighted is flagged, for its menu entry."""
        key = self.highlighted_key()
        item = self.listed_item(key) if key is not None else None

        return item is not None and render.is_flagged(item)

    # ------------------------------------------------------------------------
    def listed_item(self, key: tuple) -> dict | None:
        """The message ``key`` names, where it is still listed."""
        folder, uidvalidity, uid = key

        if (folder, uidvalidity) != (
            self.listing.get("folder"),
            self.listing.get("uidvalidity"),
        ):
            return None

        for item in self.listing.get("messages", []):
            if item.get("uid") == uid:
                return item

        return None

    # ------------------------------------------------------------------------
    def held_back(self, action: str) -> bool:
        """Whether ``action`` is not done, and says so, once, since a list
        read again has moved the highlight to a message the user may not
        have looked at (#591)."""
        if self.moved_to is None or self.moved_to != self.highlighted_key():
            return False

        self.moved_to = None
        self.show_status(
            "Not done: the highlight moved. Check, then press "
            f"{self.mark_key(action)}.",
            attention=True,
        )

        return True

    # ------------------------------------------------------------------------
    def action_toggle_unread(self) -> None:
        """Mark the message highlighted read, or unread; while a countdown
        goes on, end it and leave the message unread."""
        if self.counting:
            self.kept_unread = self.open_key
            self.stop_counting()
            self.show_status(f"Left unread. {self.mark_key()} marks it read.")

        elif (
            key := self.highlighted_key()
        ) is not None and not self.held_back("toggle_unread"):
            self.mark(key, asked=True)

    # ------------------------------------------------------------------------
    @work(group="mark")
    async def mark(self, key: tuple, asked: bool = False) -> None:
        """Mark the message ``key`` names read, having been opened; or,
        ``asked`` for by its key, read or unread, whichever it is not when
        its turn comes. In the background: no wait shows and no key is
        dimmed, and moving on does not stop it."""
        async with self.mark_turn:
            item = self.listed_item(key)

            if item is None or not (asked or self.marks_itself(key)):
                return

            read = render.read_mark(item) == "u"

            if asked and key == self.highlighted_key():
                self.kept_unread = None if read else key

            word = "read" if read else "unread"

            try:
                changes = await self.send_mark(key, "read", read)

            except (ApiError, ApiGone) as exc:
                # A folder mailctl refuses one in marks nothing more by
                # itself until it is listed again.
                if not (
                    render.error_code(exc) in LIST_STALE
                    or isinstance(exc, ApiGone)
                    or retry.connection_failed(exc)
                ):
                    self.marks_refused = key[0]

                self.mark_failed(
                    exc,
                    key,
                    f"Mark {word}",
                    f"Couldn't mark it {word}",
                    self.mark_key(),
                    asked,
                )

                return

            # On another message by now, the key would not undo this.
            if (changes or asked) and key == self.highlighted_key():
                self.show_status(f"Marked {word}. {self.mark_key()} undoes.")

    # ------------------------------------------------------------------------
    def action_toggle_flag(self) -> None:
        if (key := self.highlighted_key()) is not None and not self.held_back(
            "toggle_flag"
        ):
            self.flag(key)

    # ------------------------------------------------------------------------
    @work(group="mark")
    async def flag(self, key: tuple) -> None:
        """Flag the message ``key`` names, or unflag it, whichever it is
        not when its turn comes; in the background, as :meth:`mark` (#520).
        Unlike there, a refusal does not stop messages being marked read
        by opening them: a server may keep one mark and not the other."""
        async with self.mark_turn:
            item = self.listed_item(key)

            if item is None:
                return

            on = not render.is_flagged(item)
            word = "flag" if on else "unflag"
            again = self.mark_key("toggle_flag")

            try:
                await self.send_mark(key, "flagged", on)

            except (ApiError, ApiGone) as exc:
                self.mark_failed(
                    exc,
                    key,
                    f"{word.capitalize()} message",
                    f"Couldn't {word} it",
                    again,
                    asked=True,
                )

                return

            # On another message by now, the key would not undo this.
            if key == self.highlighted_key():
                self.show_status(f"{word.capitalize()}ged. {again} undoes.")

    # ------------------------------------------------------------------------
    async def send_mark(self, key: tuple, mark: str, on: bool) -> bool:
        """Set or clear ``mark``, as ``mail.mark.plan`` names it, on the
        message ``key`` names, and show it. Returns whether that changed
        anything on the server."""
        folder, uidvalidity, uid = key
        params: dict = {"folder": folder, "uids": [uid], mark: on}

        if uidvalidity is not None:
            params["uidvalidity"] = uidvalidity

        reply = await self.in_background("mail.mark.plan", params)
        plan_id = str(reply.get("plan_id", ""))
        plan = (reply.get("document") or {}).get("plan") or {}
        changes = plan.get("changes") is not False

        if changes:
            await self.in_background("mail.mark.execute", {"plan_id": plan_id})

        else:
            # Another client marked it first; an execute of a plan that
            # changes nothing is refused.
            self.discarding(plan_id)

        self.show_marked(key, mark, on)

        return changes

    # ------------------------------------------------------------------------
    async def in_background(self, method: str, params: dict) -> Any:
        """Send a request no screen waits on."""
        client = self.mailctl.client
        reply = await self.mailctl.logging_in(
            lambda: client.request(method, params, "Marking the message"),
            None,
            again=not method.endswith(".execute"),
        )

        # As in ``ask``: the app is ending, and its widgets may be gone.
        if not self.app.is_running:
            raise asyncio.CancelledError

        return reply

    # ------------------------------------------------------------------------
    def show_marked(self, key: tuple, mark: str, on: bool) -> None:
        """Redraw the one row, ``mark`` now set or cleared, the list left
        where it is and not read again; and the message's headers, where it
        is the one shown and they say so."""
        shown_by = ("flagged", "answered")

        if mark in shown_by and key == self.shown and self.message:
            self.message["flags"] = render.flags_marked(self.message, mark, on)
            self.redraw_headers()

        item = self.listed_item(key)

        if item is None:
            return

        item["flags"] = render.flags_marked(item, mark, on)
        table = self.query_one("#messages", DataTable)
        row = table.get_row_index(str(key[2]))
        style = self.row_style(item)

        for column, cell in enumerate(table.get_row_at(row)):
            words = cell.plain if column else render.state_mark(item)
            table.update_cell_at(
                Coordinate(row, column), Text(words, style=style)
            )

    # ------------------------------------------------------------------------
    def redraw_headers(self) -> None:
        """The headers again, a line more or less or at another width, the
        text being read kept on its line of the screen; at the top, the
        headers are what is read. Hidden behind the raw source, they are
        drawn on leaving it."""
        if self.raw or not self.message:
            return

        place = self.place()
        self.query_one("#headers", Static).update(Text(self.headers()))

        if place is not None:
            self.go_to_place(place)

    # ------------------------------------------------------------------------
    def mark_failed(
        self,
        exc: ApiError | ApiGone,
        key: tuple,
        heading: str,
        short: str,
        again: str,
        asked: bool,
    ) -> None:
        """Say why a mark failed: on the tip row, and in a popup too where
        the user ``asked`` for it. ``again`` is the key that tries again."""
        stale = render.error_code(exc) in LIST_STALE

        # On another message by now, the key would not try this one again.
        if key != self.highlighted_key():
            again = ""

        reload = key_words(command(MAIL, "reload").key or "")

        if asked:
            self.failed(
                exc,
                heading,
                short,
                again,
                f"The list is out of date; {reload} reloads it."
                if stale
                else "",
            )

        elif isinstance(exc, ApiGone) or self.listed_item(key) is None:
            # mailctl ending has a screen of its own, and a message gone
            # from the list needs no mark.
            return

        if stale:
            self.show_status(
                f"{short}: list out of date. {reload} reloads.",
                attention=True,
            )

        elif not asked:
            self.show_status(
                popup.short_words(exc, short, again), attention=True
            )

    # ------------------------------------------------------------------------
    # Deleting and moving
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def action_delete(self) -> None:
        """Delete the message highlighted, as mailctl's settings say to."""
        self.take_out("delete")

    # ------------------------------------------------------------------------
    def action_delete_for_good(self) -> None:
        self.take_out("delete_for_good")

    # ------------------------------------------------------------------------
    def action_delete_listed(self) -> None:
        self.take_out("delete_listed")

    # ------------------------------------------------------------------------
    def action_move_message(self) -> None:
        self.take_out("move_message")

    # ------------------------------------------------------------------------
    def action_move_listed(self) -> None:
        self.take_out("move_listed")

    # ------------------------------------------------------------------------
    def take_out(self, action: str) -> None:
        """Start ``action`` on the message highlighted, or on every one
        listed, pinned to the listing they were chosen from."""
        key = self.highlighted_key()

        if key is None or self.busy:
            return

        # The others act on the whole list, and ask first.
        if action not in (
            "delete_listed",
            "move_listed",
        ) and self.held_back(action):
            return

        messages = self.listing.get("messages", [])
        message = messages[self.query_one("#messages", DataTable).cursor_row]
        self.take_out_of(key, action, message, messages)

    # ------------------------------------------------------------------------
    def take_out_of(
        self, key: tuple, action: str, message: dict, messages: list[dict]
    ) -> None:
        """Start ``action`` on the message ``key``, or on all ``messages``,
        wherever the highlight is by now."""
        folder, uidvalidity, uid = key
        # TODO: #601 - delete_max_messages (simple): mailctl's own
        params: dict = {"folder": folder}

        if uidvalidity is not None:
            params["uidvalidity"] = uidvalidity

        self.removing = True
        self.stop_reading()
        self.refresh_bindings()

        if action == "delete_for_good" and self.discards():
            self.discard_draft(key, message)

            return

        if action == "move_message":
            self.moving({**params, "uid": uid}, message)

            return

        # TODO: #601 - delete_action (simple): what each key does
        if action == "delete_for_good":
            params["discard"] = True

        params["uids"] = (
            [item.get("uid") for item in messages]
            if action in ("delete_listed", "move_listed")
            else [uid]
        )

        if action == "move_listed":
            self.moving_listed(params)

        else:
            self.deleting(params, action)

    # ------------------------------------------------------------------------
    @work(group="remove")
    async def deleting(self, params: dict, action: str) -> None:
        """Plan a delete and carry it out. Whether it moves the messages or
        destroys them is the plan's to say: one that does not say plainly
        that it only moves them is asked about first, as every delete but
        the plain one is. Every one listed, where more match, is asked about
        with all that match beside them (#635)."""
        asks = action != "delete"
        changing = False
        doing = "Deleting the message"
        left = None

        try:
            scope = (
                await self.choose_scope(params, DELETING)
                if action == "delete_listed" and self.listing.get("more")
                else None
            )

            if scope is not None:
                plan_id, plan, left = scope.plan_id, scope.plan, scope.left
                doing = f"Deleting {render.messages_words(scope.count)}"

            else:
                plan_id, plan = await self.plan_removal(
                    params, DELETING, DELETING.looking if asks else doing
                )

            if scope is None and (asks or plan.get("discard") is not False):
                listed = action == "delete_listed"
                answer = await self.question(
                    DeleteScreen(plan, listed), plan_id
                )

                if answer != "delete":
                    self.discarding(plan_id)
                    self.show_status("Nothing was deleted.")

                    return

                if listed:
                    count = int(plan.get("count") or 0)
                    doing = f"Deleting {render.messages_words(count)}"

            changing = True
            self.carrying_out = action
            self.removed(
                await self.ask(
                    "mail.delete.execute",
                    {"plan_id": plan_id},
                    doing=doing,
                    write=True,
                ),
                left=left,
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.remove_failed(exc, action, changing)

        finally:
            self.done_removing()

    # ------------------------------------------------------------------------
    async def choose_scope(
        self, params: dict, removal: Removal
    ) -> Scope | None:
        """Ask whether ``removal`` takes the messages listed, ``params``
        naming them, or every one the listing's own search finds, counted
        now; both are planned before the question, and the one not chosen
        is dropped.
        None where the list holds every one after all. A message gone
        between the count and the plans has them counted once more.
        Declined, ``Stopped`` is raised."""
        folder = params["folder"]

        for recounted_once in (False, True):
            found = await self.ask(
                "mail.search",
                {
                    **self.listed,
                    "folder": folder,
                    "limit": None,
                    "previews": False,
                },
                doing="Counting",
                if_stopped=removal.nothing,
            )
            uids = [item.get("uid") for item in found.get("messages", [])]
            unlisted = len(set(uids) - set(params["uids"]))

            if not unlisted:
                return None

            every = {**params, "uids": uids}
            every.pop("uidvalidity", None)

            if found.get("uidvalidity") is not None:
                every["uidvalidity"] = found["uidvalidity"]

            scopes: list[Scope] = []

            try:
                scopes.append(await self.plan_scope(params, removal, unlisted))
                scopes.append(await self.plan_scope(every, removal, 0))

            except (Stopped, ApiError, ApiGone) as exc:
                for scope in scopes:
                    self.discarding(scope.plan_id)

                if (
                    recounted_once
                    or isinstance(exc, Stopped)
                    or render.error_code(exc) != "no_such_message"
                ):
                    raise

            else:
                return await self.ask_scope(removal, *scopes)

        raise AssertionError("the second count returns or raises")

    # ------------------------------------------------------------------------
    async def plan_scope(
        self, params: dict, removal: Removal, left: int
    ) -> Scope:
        """Plan one of the two choices, ``left`` of the matches staying. The
        limit is raised for one over it, as choosing it will be the user's
        leave to; nothing is carried out before that."""
        limit = None

        while True:
            try:
                reply = await self.ask(
                    f"{removal.method}.plan",
                    params,
                    doing=removal.looking,
                    if_stopped=removal.if_stopped,
                )

            except ApiError as exc:
                fields = render.error_fields(exc)

                if (
                    render.error_code(exc) != "max_messages"
                    or not isinstance(fields.get("count"), int)
                    or "max_messages" in params
                ):
                    raise

                limit = fields.get("limit")
                params = {**params, "max_messages": fields["count"]}

            else:
                return Scope(
                    str(reply.get("plan_id", "")),
                    (reply.get("document") or {}).get("plan") or {},
                    left,
                    limit,
                )

    # ------------------------------------------------------------------------
    async def ask_scope(
        self, removal: Removal, listed: Scope, every: Scope
    ) -> Scope:
        answer = await self.question(
            removal.scope(listed, every, self.in_search),
            listed.plan_id,
            every.plan_id,
        )
        chosen = {"listed": listed, "all": every}.get(answer or "")

        for scope in (listed, every):
            if scope is not chosen:
                self.discarding(scope.plan_id)

        if chosen is None:
            self.show_status(removal.nothing)

            raise Stopped

        return chosen

    # ------------------------------------------------------------------------
    async def plan_removal(
        self, params: dict, removal: Removal, doing: str
    ) -> tuple[str, dict]:
        """The id and plan of ``removal``. One over the limit offers to
        raise it for this run, which ``params`` then says, so a second plan
        does not ask again; declined, ``Stopped`` is raised."""
        while True:
            try:
                reply = await self.ask(
                    f"{removal.method}.plan",
                    params,
                    doing=doing,
                    if_stopped=removal.if_stopped,
                )

            except ApiError as exc:
                fields = render.error_fields(exc)
                count = fields.get("count")

                if (
                    render.error_code(exc) != "max_messages"
                    or not isinstance(count, int)
                    or "max_messages" in params
                ):
                    raise

                answer = await self.question(
                    removal.limit(count, fields.get("limit"))
                )

                if answer != "raise":
                    self.show_status(removal.nothing)

                    raise Stopped from None

                params["max_messages"] = count

            else:
                plan = (reply.get("document") or {}).get("plan") or {}

                return str(reply.get("plan_id", "")), plan

    # ------------------------------------------------------------------------
    @work(group="remove")
    async def moving(self, params: dict, message: dict) -> None:
        """Ask for the folder, then move the message there: choosing it is
        the decision, so nothing more is asked, unless the folder has to be
        created first (#711)."""
        document = self.mailctl.folders
        form = MoveScreen(
            message,
            str(params["folder"]),
            folder_groups(document) if isinstance(document, dict) else None,
            only_folders(document),
        )
        changing = created = unshown = False

        try:
            destination = await self.app.push_screen_wait(form)

            if destination is None:
                return

            doing = f"Moving the message to {render.quoted(destination)}"
            params = {**params, "destination": destination}

            try:
                reply = await self.ask("mail.move.plan", params, doing=doing)

            except ApiError as exc:
                if render.error_code(exc) != render.PARENT_ONLY:
                    raise

                made = await self.create_for_mail(exc, "move_message")
                created, unshown = made is not None, self.webmail_failed(made)
                reply = await self.ask(
                    "mail.move.plan",
                    params,
                    doing=doing,
                    if_stopped=MOVING_TO_NEW.if_stopped if created else "",
                )

            changing = True
            self.carrying_out = "move_message"
            self.removed(
                await self.ask(
                    "mail.move.execute",
                    {"plan_id": reply.get("plan_id")},
                    doing=doing,
                    write=True,
                ),
                unshown=unshown,
            )

            if created:
                self.read_folders_quietly()

        except Stopped:
            if created:
                self.read_folders_quietly()

        except (ApiError, ApiGone) as exc:
            self.remove_failed(exc, "move_message", changing, created)

        finally:
            self.done_removing()

    # ------------------------------------------------------------------------
    @work(group="remove")
    async def moving_listed(self, params: dict) -> None:
        """Ask for the folder, then once whether to move there the messages
        ``params`` names, every one listed, or, where more match, those or
        all that match (#647). A folder that has to be created first is
        asked about before that (#711)."""
        document = self.mailctl.folders
        form = MoveListedToScreen(
            len(params["uids"]),
            str(params["folder"]),
            folder_groups(document) if isinstance(document, dict) else None,
            only_folders(document),
        )
        changing = created = unshown = False

        try:
            destination = await self.question(form)

            if destination is None:
                return

            params = {**params, "destination": destination}

            try:
                agreed = await self.move_agreed(params, MOVING)

            except ApiError as exc:
                if render.error_code(exc) != render.PARENT_ONLY:
                    raise

                made = await self.create_for_mail(exc, "move_listed")
                created, unshown = made is not None, self.webmail_failed(made)
                agreed = await self.move_agreed(
                    params, MOVING_TO_NEW if created else MOVING
                )

            plan_id, plan, left = agreed
            count = int(plan.get("count") or 0)
            changing = True
            self.carrying_out = "move_listed"
            self.removed(
                await self.ask(
                    "mail.move.execute",
                    {"plan_id": plan_id},
                    doing=f"Moving {render.messages_words(count)}",
                    write=True,
                ),
                left=left,
                unshown=unshown,
            )

            if created:
                self.read_folders_quietly()

        except Stopped:
            if created:
                # A question that could not open says that nothing was
                # changed, but the folder was created.
                if self.note_words == NOTHING_CHANGED:
                    self.show_status(MOVING_TO_NEW.nothing)

                self.read_folders_quietly()

        except (ApiError, ApiGone) as exc:
            self.remove_failed(exc, "move_listed", changing, created)

        finally:
            self.done_removing()

    # ------------------------------------------------------------------------
    async def move_agreed(
        self, params: dict, removal: Removal
    ) -> tuple[str, dict, int | None]:
        """The id and plan of the move the user says yes to, of every
        message listed or every match, and how many matches it leaves, where
        that was asked about. Declined, ``Stopped`` is raised."""
        if self.listing.get("more"):
            scope = await self.choose_scope(params, removal)

            if scope is not None:
                return scope.plan_id, scope.plan, scope.left

        plan_id, plan = await self.plan_removal(
            params, removal, removal.looking
        )

        if await self.question(MoveListedScreen(plan), plan_id) != "move":
            self.discarding(plan_id)
            self.show_status(removal.nothing)

            raise Stopped

        return plan_id, plan, None

    # ------------------------------------------------------------------------
    def webmail_failed(self, made: dict | None) -> bool:
        """Whether the folder ``made`` could not be shown in webmail, where
        the mail server lets that be chosen."""
        return bool(
            made
            and made.get("subscribe_error")
            and self.offers("toggle_webmail")
        )

    # ------------------------------------------------------------------------
    async def create_for_mail(
        self, refused: ApiError, action: str
    ) -> dict | None:
        """Offer to create the folder that the move ``action`` was
        ``refused`` for, since it holds only folders, and create it on a
        yes (#711). Returns the create's result; None where the folder
        takes mail by now, so there was nothing to create. Declined or
        failed, the tip row says that nothing was moved, and ``Stopped`` is
        raised."""
        plan_id = ""
        changing = False

        try:
            reply = await self.ask(
                "folder.create.plan",
                {"folder": render.error_fields(refused).get("folder")},
                doing="Planning the change",
                if_stopped=MOVING.nothing,
            )
            plan_id = str(reply.get("plan_id", ""))
            plan = (reply.get("document") or {}).get("plan") or {}

            if not plan.get("changes"):
                self.discarding(plan_id)

                return None

            question = folders.creation_for_mail(
                plan, heading(action), moves=action == "move_message"
            )

            if await self.question(question, plan_id) != "carry_out":
                self.discarding(plan_id)
                self.show_status(MOVING.nothing)

                raise Stopped

            changing = True
            document = await self.ask(
                "folder.create.execute",
                {"plan_id": plan_id},
                doing="Creating the folder",
                write=True,
            )

        except (ApiError, ApiGone) as exc:
            self.failed(
                exc,
                heading(action),
                "Couldn't create the folder",
                change=True,
            )

            if isinstance(exc, ApiError):
                # A password not given has no popup to say so.
                if render.error_code(exc) != "password_declined":
                    self.show_status(
                        "Couldn't create the folder. Nothing was moved.",
                        attention=True,
                    )

                if changing:
                    self.read_folders_quietly()

            raise Stopped from None

        return document.get("result") or {}

    # ------------------------------------------------------------------------
    def done_removing(self) -> None:
        """The keys are the user's again, and the pane follows the
        highlight; under a popup or in another section, once Mail is back
        (:meth:`on_screen_resume`). Quitting over a popup ends here too,
        the screen's widgets already gone."""
        self.removing = False

        if self.is_current and self.app.is_running:
            self.follow()
            self.refresh_bindings()

    # ------------------------------------------------------------------------
    def remove_failed(
        self,
        exc: ApiError | ApiGone,
        action: str,
        changing: bool,
        created: bool = False,
    ) -> None:
        """Say why a delete or a move failed, and how to go on. A list out
        of date is read again, and so is one whose change had begun, the
        folders first where it failed part way; and the folders where the
        one to move to was ``created`` for it (#711)."""
        code = render.error_code(exc)
        part_way = render.part_way(exc)
        stale = code in LIST_STALE
        reload = key_words(command(MAIL, "reload").key or "")
        # Reading by itself would send again a login not accepted (#599).
        may_read = stale or self.mailctl.retries.may_send(retry.MAIL)
        then = first = ""

        if code == "no_trash_folder":
            then = (
                "There is no trash folder to move it to. "
                f"{popup.named(MAIL, 'delete_for_good')} deletes a message "
                "without one."
            )

        elif stale:
            then = (
                "Something else changed the folder since it was listed, so "
                "the list is read again."
            )

        elif action == "move_listed" and code == "no_such_folder":
            then = f"{reload} reads the folders again."

        elif changing and action in ("move_listed", "delete_listed"):
            happened = "have moved" if action == "move_listed" else "be gone"
            words = f"Some of the messages may already {happened}"

            if may_read:
                then = f"{words}, so the list is read again."

            elif retry.refusal(exc):
                first = f"{words}."

            else:
                first = f"{words}; {reload} reads the list again."

        if action == "move_message":
            short = "Couldn't move the message"

        elif action == "move_listed":
            short = f"Couldn't move them{' all' if part_way else ''}"

        elif action == "delete_listed":
            short = f"Couldn't delete them{' all' if part_way else ''}"

        else:
            short = "Couldn't delete it"

        self.failed(
            exc,
            heading(action),
            short,
            key_words(command(MAIL, action).key or ""),
            then,
            first=first,
            also="The folder was created." if created else "",
            change=True,
        )

        if not may_read:
            return

        if part_way:
            self.read_what_is_left()

            return

        if created:
            self.read_folders_quietly()

        if stale or changing:
            self.list_again(self.listed)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="folders")
    async def read_what_is_left(self) -> None:
        """Read the folders again, for their counts, and then the list, some
        of whose messages may have gone; the list alone is left as it is
        where the user has asked for another meanwhile, or where the
        folders' login was not accepted (#599)."""
        reading = self.wait is not None and not self.opening
        searched = self.searched
        await self.folders_again(lambda: "")

        if (
            self.searched is searched
            and not reading
            and self.mailctl.retries.may_send(retry.MAIL)
        ):
            self.list_again(self.listed)

    # ------------------------------------------------------------------------
    def removed(
        self,
        document: object,
        say: bool = True,
        left: int | None = None,
        unshown: bool = False,
    ) -> None:
        """What a delete or a move did: the messages leave the list, the
        folders' counts follow, and the tip row says so. ``left``, how many
        more the list's search finds, is given where that was asked about,
        and the list is then read again to show them. ``unshown``: webmail
        does not show the folder just created for them, which is said
        instead of ``left``, since the row does not hold both."""
        result = document.get("result") if isinstance(document, dict) else None

        if not isinstance(result, dict):
            return

        uids = result.get("uids") or [result.get("uid")]
        folder = str(result.get("folder") or "")

        if self.total_then is not None:
            opened = self.listing.get("folder")
            gone = len(uids) if folder == opened else 0
            came = len(uids) if result.get("destination") == opened else 0
            self.total_then = max(0, self.total_then + came - gone)

        if isinstance(self.mailctl.folders, dict):
            self.mailctl.folders = recounted(
                self.mailctl.folders,
                folder,
                str(result.get("destination") or ""),
                len(uids),
            )
            self.query_one("#tree", FolderTree).load(
                self.mailctl.folders, self.mailctl.open_folders
            )

        validity = self.listing.get("uidvalidity")

        for uid in uids:
            if isinstance(uid, int):
                self.mailctl.draft_ended((folder, validity, uid))

        if folder == self.listing.get("folder"):
            self.drop(set(uids), left)

        if say:
            more = ""

            if unshown:
                more = f" {folders.not_in_webmail(len(uids) > 1)}"

            elif left:
                more = f" {render.left_words(left, self.in_search)}"

            # The row's padding is two columns.
            room = self.size.width - 2 - cell_len(more)
            self.show_status(render.removed_words(result, room) + more)

    # ------------------------------------------------------------------------
    def drop(self, uids: set, left: int | None = None) -> None:
        """Take ``uids`` out of the list, reading it again only where
        nothing is left of a list that had more, or where ``left``, how
        many more its search finds, is known. The highlight stays on its
        message, or goes to the next one left, or the last, and the pane
        follows it."""
        messages = self.listing.get("messages", [])
        table = self.query_one("#messages", DataTable)
        above = messages[: table.cursor_row]
        kept = [item for item in messages if item.get("uid") not in uids]
        place = sum(item.get("uid") not in uids for item in above)
        self.listing = {**self.listing, "messages": kept}

        if left is not None or (not kept and self.listing.get("more")):
            # The folder holds more than were listed. A search refused
            # since is not what they were listed by.
            self.list_again(self.listed)

        table.move_cursor(row=min(place, max(0, len(kept) - 1)))
        self.lay_out()
        self.restate()
        self.show_where()
        self.follow()
        self.note_pane()

        if not kept and not left and self.pane_with_focus() == "reader-pane":
            table.focus()

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """A change stopped too late has still been made; a plan made after
        its stop is wanted by nobody."""
        if wait.write and wait.method.startswith("folder."):
            self.read_folders_quietly()

        elif wait.method in ("mail.delete.execute", "mail.move.execute"):
            self.removed(result, say=False)

        elif wait.method in (
            "mail.delete.plan",
            "mail.move.plan",
            *(f"{method}.plan" for method in FOLDER_METHODS),
        ) and isinstance(result, dict):
            self.discarding(str(result.get("plan_id", "")))

    # ------------------------------------------------------------------------
    def failed_anyway(self, wait: Wait, exc: ApiError) -> None:
        """A delete or a move that failed after a stop may have taken some
        of them, so the list is read again, unless it is being read now;
        one of a group that failed part way says so in full, as one nobody
        stopped does. A folder's change may have been made, so the folders
        are read. Nothing is read where a login was not accepted (#599)."""
        may_read = self.mailctl.retries.may_send(retry.MAIL)

        if wait.write and wait.method.startswith("folder."):
            if may_read:
                self.read_folders_quietly()

        elif render.part_way(exc):
            words = self.note_words
            self.remove_failed(exc, self.carrying_out, True)
            self.show_status(words, attention=True)

        elif wait.write and may_read and not self.busy:
            self.list_again(self.listed)

    # ------------------------------------------------------------------------
    # The folder the tree's cursor is on (#526)
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def folder_refusal(self, action: str) -> str | None:
        """Why ``action`` cannot be used on the folder the tree's cursor is
        on; None where it can."""
        if self.busy:
            return self.waiting_words()

        tree = self.query_one("#tree", FolderTree)
        folder = tree.at_cursor()

        if not self.folders_read or folder is None:
            return "the folders have not been read."

        if not self.tree_shown:
            return "the tree is hidden; t shows it."

        if action == "new_folder":
            return None

        if folder.inbox:
            return (
                "the inbox can't be renamed."
                if action == "rename_folder"
                else "the inbox always shows there."
            )

        if not folder.listed:
            return "it holds folders, not mail."

        if action == "toggle_webmail":
            return None

        if folder.role:
            return f"it is used as the {one_line(folder.role)} folder."

        if role := tree.role_inside(folder.name):
            return f"it holds the {one_line(role)} folder."

        return None

    # ------------------------------------------------------------------------
    @property
    def webmail_shown(self) -> bool:
        """Whether webmail shows the folder the tree's cursor is on."""
        folder = self.query_one("#tree", FolderTree).at_cursor()

        return folder is not None and folder.listed and not folder.hidden

    # ------------------------------------------------------------------------
    def folder_chosen(self, action: str) -> Folder | None:
        """The folder ``action`` is for, the screen's keys held until it is
        done; None where it cannot be used."""
        folder = self.query_one("#tree", FolderTree).at_cursor()

        if folder is None or self.folder_refusal(action) is not None:
            return None

        self.removing = True
        self.stop_reading()
        self.refresh_bindings()

        return folder

    # ------------------------------------------------------------------------
    def action_new_folder(self) -> None:
        if (folder := self.folder_chosen("new_folder")) is not None:
            top = folder.inbox or folder.role
            self.name_folder("" if top else folder.name)

    # ------------------------------------------------------------------------
    def action_rename_folder(self) -> None:
        if (folder := self.folder_chosen("rename_folder")) is not None:
            self.name_folder(folder.parent or "", folder.part, folder.name)

    # ------------------------------------------------------------------------
    def action_toggle_webmail(self) -> None:
        if (folder := self.folder_chosen("toggle_webmail")) is not None:
            self.show_in_webmail(folder.name, folder.hidden)

    # ------------------------------------------------------------------------
    @work(group="remove")
    async def name_folder(
        self, parent: str, name: str = "", old: str = ""
    ) -> None:
        """Ask for a folder's place and name, starting from ``parent`` and
        ``name``, then create it, or rename ``old`` to it."""
        action = "rename_folder" if old else "new_folder"
        method = "folder.rename" if old else "folder.create"
        agreed = False
        plan: dict = {}

        try:
            planned = await self.folder_agreed(method, parent, name, old)

            if planned is None:
                return

            plan_id, plan = planned
            agreed = True

            if old:
                document = self.mailctl.folders or {}
                self.renamed = (
                    str(plan.get("old") or ""),
                    str(plan.get("new") or ""),
                    str(document.get("delimiter") or ""),
                )
                self.mailctl.filters_stale = True

            reply = await self.ask(
                f"{method}.execute",
                {"plan_id": plan_id},
                doing="Renaming the folder" if old else "Creating the folder",
                write=True,
            )
            result = reply.get("result") if isinstance(reply, dict) else None
            await self.folder_done(plan, result or {})

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.failed(
                exc,
                folders.heading(action),
                f"Couldn't {'rename' if old else 'create'} it",
                change=True,
            )

            if agreed and not isinstance(exc, ApiGone):
                await self.folder_failed(str(plan.get("new") or ""))

        finally:
            self.done_removing()

    # ------------------------------------------------------------------------
    async def folder_agreed(
        self, method: str, parent: str, name: str, old: str
    ) -> tuple[str, dict] | None:
        """The plan for the folder named, by its id, once the user has said
        yes to it; None where they closed the naming. A no, a plan mailctl
        refuses, and one that would change nothing go back to it, both its
        fields kept."""
        document = self.mailctl.folders or {}
        heading = folders.heading("rename_folder" if old else "new_folder")

        while True:
            form = folders.FolderNameScreen(document, parent, name, old)
            whole = await self.question(form)

            if whole is None:
                return None

            parent, name = form.parent_folder, form.own_name
            asked = whole if form.full_name_known else ""

            try:
                reply = await self.ask(
                    f"{method}.plan",
                    {"old": old, "new": whole} if old else {"folder": whole},
                    doing="Planning the change",
                )

            except ApiError as exc:
                if not self.is_active or render.error_code(exc) in (
                    "",
                    "password_declined",
                ):
                    raise

                answer = await self.question(
                    popup.ErrorScreen(
                        heading,
                        *popup.error_words(exc),
                        check=retry.may_be_silent(exc),
                    )
                )

                if answer == "check":
                    await self.question(ConnectionCheck())

                continue

            plan_id = str(reply.get("plan_id", ""))
            plan = (reply.get("document") or {}).get("plan") or {}

            if not plan.get("changes"):
                self.discarding(plan_id)
                there = (plan.get("folder") or {}).get("folder") or whole
                await self.question(
                    popup.ErrorScreen(
                        heading,
                        f"{folders.folder_name(there)} is already there. "
                        "Choose another name.",
                    )
                )

                continue

            question = (
                folders.renaming(plan, asked)
                if old
                else folders.creation(
                    plan, asked, self.offers("toggle_webmail")
                )
            )

            if await self.question(question, plan_id) == "carry_out":
                return plan_id, plan

            self.discarding(plan_id)

    # ------------------------------------------------------------------------
    async def folder_done(self, plan: dict, result: dict) -> None:
        """Say what creating or renaming the folder did, once the folders
        are read again; what mailctl found wrong after a rename, in a
        popup too."""
        if not plan.get("old"):
            name = str(result.get("folder") or "")
            await self.folders_again(
                lambda: folders.created_words(
                    name, result, self.offers("toggle_webmail")
                ),
                name,
                "Created",
            )

            return

        name = str(plan.get("new") or "")

        if result.get("ok") is not False:
            await self.folders_again(
                lambda: folders.renamed_words(plan), name, "Renamed"
            )

            return

        self.mailctl.open_error(
            popup.ErrorScreen(
                folders.heading("rename_folder"),
                folders.failed_checks(result),
                "Check the folder and your filters.",
            )
        )
        await self.folders_again(
            lambda: CHECK_RENAMED, name, "Renamed", attention=True
        )

    # ------------------------------------------------------------------------
    async def folder_failed(self, new: str = "") -> None:
        """Read the folders again after a change that failed, what the tip
        row says now kept on it; or, where the folder is called ``new``
        all the same, that it is."""
        if not self.mailctl.retries.may_send(retry.MAIL):
            return

        words = self.note_words
        tree = self.query_one("#tree", FolderTree)
        had = new in tree.folders

        def say() -> str:
            moved = bool(new) and not had and new in tree.folders

            return CHECK_RENAMED if moved else words

        await self.folders_again(say, attention=True)

    # ------------------------------------------------------------------------
    @work(group="remove")
    async def show_in_webmail(self, name: str, show: bool) -> None:
        """Show the folder ``name`` in webmail, or hide it there, at once:
        no mail is touched, and the same key puts it back."""
        method = "folder.subscribe" if show else "folder.unsubscribe"
        doing = f"{'Showing' if show else 'Hiding'} the folder in webmail"
        word = "shown" if show else "hidden"
        changing = False

        try:
            reply = await self.ask(
                f"{method}.plan", {"folder": name}, doing=doing
            )
            plan_id = str(reply.get("plan_id", ""))
            plan = (reply.get("document") or {}).get("plan") or {}

            # Another client did it first.
            if not plan.get("changes"):
                self.discarding(plan_id)
                await self.folders_again(
                    lambda: f"It was already {word} in webmail.", name
                )

                return

            changing = True
            await self.ask(
                f"{method}.execute",
                {"plan_id": plan_id},
                doing=doing,
                write=True,
            )
            await self.folders_again(
                lambda: folders.webmail_words(
                    name, show, self.focused is self.query_one("#tree")
                ),
                name,
                word.capitalize(),
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.failed(
                exc,
                f"{'Show' if show else 'Hide'} in webmail",
                f"Couldn't {'show' if show else 'hide'} it in webmail",
                key_words(command(MAIL, "screen.toggle_webmail").key or ""),
                change=True,
            )

            if changing and not isinstance(exc, ApiGone):
                await self.folder_failed()

        finally:
            self.done_removing()

    # ------------------------------------------------------------------------
    async def folders_again(
        self,
        say: Callable[[], str],
        name: str = "",
        done: str = "",
        attention: bool = False,
    ) -> None:
        """Read the folders again after a change, the cursor on ``name``;
        then ``say`` gives what the tip row says. ``done`` is what was
        done, for a tree left as it was before. A renamed folder's list is
        read again under its new name."""
        reload = key_words(command(MAIL, "reload").key or "")
        stale = (
            f"{done}, but the tree is out of date. {reload} reloads."
            if done
            else ""
        )
        listed = self.listing.get("folder")

        # It would send again a login not accepted (#599).
        if not self.mailctl.retries.may_send(retry.MAIL):
            if stale:
                self.show_status(stale, attention=True)

            return

        try:
            document = await self.read_folder_list(if_stopped=stale)

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.failed(
                exc, "Read the folders", "Couldn't read the folders", reload
            )

            if stale:
                self.show_status(stale, attention=True)

            return

        self.show_folders(document if isinstance(document, dict) else {})
        self.query_one("#tree", FolderTree).reveal(name)
        self.show_where()

        if self.listing.get("folder") != listed:
            self.list_again(self.listed)

        if words := say():
            self.show_status(words, attention=attention)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="folders")
    async def read_folders_quietly(self) -> None:
        """Read the folders again after a change that was stopped, what the
        tip row says now kept on it."""
        words, attention = self.note_words, self.attention
        await self.folders_again(lambda: words, attention=attention)

    # ------------------------------------------------------------------------
    def follow_rename(self, document: dict, name: str) -> str:
        """Once ``folder.list``'s ``document`` shows the rename sent was
        made, put everything held under the old name under the new one, for
        the folder and each inside it. Returns ``name`` as it is now."""
        if self.renamed is None:
            return name

        old, new, delimiter = self.renamed
        self.renamed = None
        names = {
            item.get("name")
            for item in document.get("folders", [])
            if isinstance(item, dict)
        }

        if old in names or new not in names:
            return name

        def now(folder: str) -> str:
            inside = bool(delimiter) and folder.startswith(old + delimiter)

            if folder == old or inside:
                return new + folder[len(old) :]

            return folder

        def held(params: dict) -> dict:
            if not params.get("folder"):
                return params

            return {**params, "folder": now(str(params["folder"]))}

        def key(message: tuple | None) -> tuple | None:
            return message and (now(str(message[0])), *message[1:])

        self.listing = held(self.listing)
        self.listed = held(self.listed)
        self.message = held(self.message)

        if self.searched is not None:
            self.searched = held(self.searched)

        self.shown = key(self.shown)
        self.open_key = key(self.open_key)
        self.kept_unread = key(self.kept_unread)

        if self.marks_refused:
            self.marks_refused = now(str(self.marks_refused))

        opened = {now(folder) for folder in self.mailctl.open_folders}
        self.mailctl.open_folders.clear()
        self.mailctl.open_folders.update(opened)

        return now(name)

    # ------------------------------------------------------------------------
    def action_reply(self) -> None:
        self.open_reply()

    # ------------------------------------------------------------------------
    def action_reply_all(self) -> None:
        self.open_reply(to_all=True)

    # ------------------------------------------------------------------------
    def action_reply_as(self) -> None:
        self.open_reply(sender=self.recipient())

    # ------------------------------------------------------------------------
    def open_reply(
        self, to_all: bool = False, sender: str | None = None
    ) -> None:
        """The form at once, before mailctl says how the reply begins: the
        next key typed is meant for it, and here could move or delete the
        message (#540 - reply)."""
        if self.shown is not None:
            self.app.push_screen(
                ReplyScreen(self.shown, to_all, sender), self.reply_closed
            )

    # ------------------------------------------------------------------------
    def action_new_message(self) -> None:
        """The form of a new message, filled in from what ``initialize``
        said (#542 - a new message). What Mail reads meanwhile stops, as on
        going to another section, and is read on coming back."""
        sending = self.mailctl.send_from

        if not isinstance(sending, dict):
            self.show_status(
                "This mailctl is too old to write mail. Update mailctl.",
                attention=True,
            )

            return

        if isinstance(error := sending.get("error"), dict):
            self.failed(
                ApiError(1, str(error.get("message") or ""), {"error": error}),
                "New message",
                "Couldn't start the message",
                then="No message can be written until mailctl's send_as "
                "setting is corrected. mailctl reads it as it starts, so "
                "correct it, then quit and start the TUI again.",
            )

            return

        if self.opening or self.follow_timer is not None:
            self.stop_reading()

        Gated.leave(self)
        self.app.push_screen(MessageScreen(sending), self.reply_closed)

    # ------------------------------------------------------------------------
    def action_edit_draft(self) -> None:
        """The draft under the highlight, on the form."""
        key = self.highlighted_key()
        sending = self.mailctl.send_from

        if key is None:
            return

        # Whoever opens it has seen where the highlight is.
        self.moved_to = None

        if self.opening or self.follow_timer is not None:
            self.stop_reading()

        Gated.leave(self)
        self.app.push_screen(
            DraftScreen(
                key,
                sending if isinstance(sending, dict) else {},
                self.mailctl.drafts.get(key),
            ),
            lambda closed: self.reply_closed(closed, key),
        )

    # ------------------------------------------------------------------------
    def draft_not_opened(self, exc: ApiError) -> None:
        if exc.code == NO_METHOD:
            self.mailctl.old_drafts = True
            self.refresh_bindings()
            self.show_status(OLD_TO_OPEN, attention=True)

            return

        code = render.error_code(exc)
        reload = key_words(command(MAIL, "reload").key or "")
        then = ""

        if code in LIST_STALE:
            then = f"The list is out of date; {reload} reloads it."

        elif code == "draft_too_deep":
            then = "Open it with the program that wrote it."

        self.failed(exc, DRAFT_HEADING, "Couldn't open the draft", "e", then)

    # ------------------------------------------------------------------------
    def discards(self) -> bool:
        """Whether ``D`` here deletes a draft, by the request for that."""
        return (
            self.edits_drafts
            and self.highlighted_key() is not None
            and self.mailctl.capabilities.get("send") is True
        )

    # ------------------------------------------------------------------------
    @work(group="remove")
    async def discard_draft(self, key: tuple, message: dict) -> None:
        """Delete the draft ``key`` for good, once a capital Y says so; as
        any message is, where mailctl is too old to know drafts."""
        folder, validity, uid = key

        try:
            made = await self.ask(
                "mail.draft.discard.plan",
                {"uid": uid, "uidvalidity": validity},
                doing="Looking at the draft",
            )
            plan_id = str(made.get("plan_id") or "")
            plan = (made.get("document") or {}).get("plan") or {}
            draft = plan.get("draft") or {}

            # The same number there is another message.
            if draft.get("folder") not in (None, folder):
                self.discarding(plan_id)
                here, there = map(render.quoted, (folder, draft["folder"]))
                self.app.push_screen(
                    popup.ErrorScreen(
                        "Delete this draft",
                        f"Nothing was deleted. mailctl keeps drafts in {there}"
                        f", and can't delete one in {here} for good. Delete "
                        "moves it to the trash folder.",
                    )
                )

                return

            answer = await self.question(DeleteDraftScreen(draft), plan_id)

            if answer != "delete":
                self.discarding(plan_id)
                self.show_status("Nothing was deleted.")

                return

            await self.ask(
                "mail.draft.discard.execute",
                {"plan_id": plan_id},
                doing="Deleting the draft",
                write=True,
            )
            self.removed(
                {"result": {"folder": folder, "uids": [uid], "deleted": 1}},
                say=False,
            )
            self.show_status("The draft was deleted.")

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            if isinstance(exc, ApiError) and exc.code == NO_METHOD:
                self.mailctl.old_drafts = True
                self.refresh_bindings()
                self.done_removing()
                self.take_out_of(key, "delete_for_good", message, [message])

                return

            self.draft_not_deleted(exc)

        finally:
            if not self.mailctl.old_drafts:
                self.done_removing()

    # ------------------------------------------------------------------------
    def draft_not_deleted(self, exc: ApiError | ApiGone) -> None:
        stale = render.error_code(exc) in LIST_STALE
        then = ""

        if stale:
            then = "It was gone already, so the list is read again."

        elif render.error_code(exc) == "remove_unsupported":
            then = "Delete in the list moves the draft to the trash folder."

        self.failed(
            exc,
            "Delete this draft",
            "Couldn't delete it",
            "D",
            then,
            change=True,
        )

        if stale:
            self.list_again(self.listed)

    # ------------------------------------------------------------------------
    def reply_closed(
        self, closed: Closed | None, edited: tuple | None = None
    ) -> None:
        """Back from a reply or a new message, or from the draft
        ``edited``: what it changed, or why none was started."""
        if closed is None:
            return

        if closed.answered and self.shown is not None:
            self.show_marked(self.shown, "answered", True)

        if closed.elsewhere:
            self.app.push_screen(
                popup.ErrorScreen(DRAFT_HEADING, closed.elsewhere)
            )

        if closed.touched and self.in_drafts:
            if closed.draft is not None and edited is not None:
                self.wants_row = (edited, closed.draft[2])

            self.list_again(self.listed)

        if closed.words:
            self.show_status(closed.words, attention=True)

        if closed.refusal is None or isinstance(closed.refusal, ApiGone):
            return

        if closed.opening:
            self.draft_not_opened(closed.refusal)

            return

        if closed.refusal.code == NO_METHOD:
            self.show_status(
                "This mailctl is too old to reply. Update mailctl.",
                attention=True,
            )

            return

        code = render.error_code(closed.refusal)
        then = ""

        if code == "setting_invalid":
            then = (
                "No reply can be started until mailctl's send_as setting is "
                "corrected. mailctl reads it as it starts, so correct it, "
                "then quit and start the TUI again."
            )

        elif code in LIST_STALE:
            reload = key_words(command(MAIL, "reload").key or "")
            then = f"The list is out of date; {reload} reloads it."

        self.failed(
            closed.refusal, "Reply", "Couldn't start the reply", "r", then
        )

    # ------------------------------------------------------------------------
    def action_add_like(self) -> None:
        self.add_like()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="like")
    async def add_like(self) -> None:
        try:
            document, note = await like_filter(self, self.message)

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.failed(
                exc,
                command(MAIL, "add_like").description.rstrip("."),
                "Couldn't fill in a filter",
                "a",
            )

            return

        # Not over a menu or the key map opened meanwhile, whose next key
        # would be typed into the form.
        if not self.may_ask():
            return

        self.show_status("")
        headers = self.message.get("headers")
        self.app.push_screen(
            AddScreen(
                document=document,
                note=note,
                headers=[
                    item for item in headers or [] if isinstance(item, dict)
                ],
                like=derived.like_params(self.message),
            )
        )


# ----------------------------------------------------------------------------
async def like_filter(screen: Gated, message: dict) -> tuple[dict | None, str]:
    """The filter document for mail like ``message``, as the API derives
    it, and a line saying where the form's criteria came from; the wait
    shows on ``screen``, and stopping it raises ``Stopped``.

    The seam for ``--like``: which headers identify a message, and what
    of each one a filter matches, is the core's decision, never this
    client's, and the API offers it as ``mail.search`` with ``like`` and
    ``build_filter``. An older API refuses those parameters; then the form
    opens empty and says so, and nothing is worked out here in its place.
    Any other refusal is raised, for the screen to say (#584).
    """
    try:
        document = await screen.ask(
            "mail.search",
            derived.like_params(message),
            doing="Working out what to match",
        )

    except ApiError as exc:
        if predates_like(exc):
            return None, (
                "This mailctl cannot fill a filter in from a message yet, "
                "so the criteria are empty."
            )

        raise

    if not isinstance(document, dict) or not isinstance(
        document.get("criteria"), dict
    ):
        return None, "mailctl sent no filter for this message."

    return document, (
        "Filled in with mailctl's best guess from that message. Check every "
        "field."
    )


# ----------------------------------------------------------------------------
def predates_like(exc: ApiError) -> bool:
    """Whether ``exc`` is an API from before ``like`` refusing it as a
    parameter it does not know, rather than refusing what was sent."""
    if exc.code != INVALID_PARAMS or not exc.message.startswith(
        UNKNOWN_PARAMETERS
    ):
        return False

    named = exc.message.removeprefix(UNKNOWN_PARAMETERS).split(", ")

    return any(name in LIKE_PARAMETERS for name in named)


# ############################################################################
# Adding a filter
# ############################################################################


class FormField(Input):
    """A field of the add form, whose Enter saves the filter, after the
    confirmation, as Ctrl+S does."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(ADD, "submit")]


class MoveTo(FolderCell):
    """Move it to: one of the account's folders, none, or a new one typed
    (#523), or named in a popup as a folder inside another (#634). One that
    holds only folders says so in the list, and is one to create (#711).

    The popup's name and parent are kept while the form is open, its
    parent only until another folder is chosen from the list.
    ``document`` is ``folder.list``'s, None until it has been read."""

    IDENT = "move_to"
    LIST = FolderSelect
    FIELD = FormField
    TYPING = NEW_FOLDER
    TYPED = "the new folder's name"

    class Added(Message):
        """A folder the filter's save has to create was named in the popup,
        or chosen."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        folders: FolderGroups | None,
        folder: str,
        document: dict | None = None,
    ):
        super().__init__(folders, folder)
        self.document = document
        self.popup_parent = ""
        self.popup_name = ""

    # ------------------------------------------------------------------------
    def entries(self, folders: FolderGroups) -> list[Choice]:
        nests = bool((self.document or {}).get("delimiter"))

        return folder_choices(
            folders,
            subfolders=nests and any(folders),
            only=only_folders(self.document),
        )

    # ------------------------------------------------------------------------
    async def on_select_changed(self, event: Select.Changed) -> None:
        # Runs before the cell's own handler, which keeps the new choice.
        chosen = "" if event.value in (Select.NULL, NO_FOLDER) else event.value

        if chosen not in (self.chosen, NEW_FOLDER):
            self.popup_parent = ""

            if chosen in only_folders(self.document):
                self.post_message(self.Added())

    # ------------------------------------------------------------------------
    def on_folder_select_subfolder_asked(
        self, event: FolderSelect.SubfolderAsked
    ) -> None:
        event.stop()
        document = self.document or {}
        asked = SubfolderScreen(
            document,
            self.popup_parent or parent_for(document, self.chosen),
            self.popup_name,
        )

        async def answered(folder: str | None) -> None:
            self.popup_parent = asked.parent_folder
            self.popup_name = asked.own_name

            if folder is not None:
                await self.use(folder)

        self.app.push_screen(asked, answered)

    # ------------------------------------------------------------------------
    async def use(self, folder: str) -> None:
        """Choose ``folder`` where the account has it and it takes mail,
        else type it."""
        if self.lists(folder) and folder not in only_folders(self.document):
            self.chosen = folder
            self.query_one(FolderSelect).value = folder

            return

        self.typed = folder
        await self.switch(typing=True)
        self.query_one(FormField).focus()
        self.post_message(self.Added())


@dataclass
class Edit:
    """An edit of the filter ``name``, saved as ``new_name``: the rename's
    plan where the name changed, and the replace's parameters under the
    new name, planned again once the rename is saved (#523)."""

    name: str
    new_name: str
    form: "AddScreen"
    rename_id: str = ""
    rename_diff: str = ""
    params: dict = field(default_factory=dict)

    # ------------------------------------------------------------------------
    @property
    def renamed(self) -> bool:
        return self.new_name != self.name


class AddScreen(Framed):
    """The filter to add, or to change: its name, its matches, and what it
    does, offering only the options the provider declares.

    It opens from a message, filled in with what mailctl guessed; from
    scratch; or, as ``editing``, from a filter's own document. What the
    form cannot show is carried as it came and shown, never dropped.
    """

    SCREEN = ADD
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ADD)]

    # Below this width a label goes above its field, so nothing scrolls
    # sideways (R19).
    # TODO: #601 - narrow_below (advanced): labels above fields
    NARROW = 70

    DEFAULT_CSS = (
        row_css("AddScreen")
        + """
    AddScreen VerticalScroll {
        padding: 0 1;
    }
    AddScreen #add-title {
        text-style: bold;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    AddScreen #add-note {
        margin-top: 1;
    }
    AddScreen #name-row {
        margin: 1 0 0 0;
    }
    AddScreen #name-row > Label {
        width: 16;
    }
    AddScreen .note {
        color: $text-muted;
    }
    AddScreen .part {
        text-style: bold;
        margin-top: 1;
    }
    AddScreen Toggle {
        margin-left: 15;
    }
    AddScreen.-narrow Toggle {
        margin-left: 2;
    }
    AddScreen #add-actions {
        height: auto;
        border-top: solid $primary;
        padding: 0 1;
    }
    AddScreen #add-actions Button {
        margin-right: 2;
    }
    AddScreen #add-save:disabled {
        border: none !important;
        text-style: dim;
    }
    AddScreen #add-status {
        width: 1fr;
        content-align: right middle;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    AddScreen #add-status.refused {
        color: $warning;
        content-align: left middle;
    }
    """
    )

    # What the action row says while nothing is still needed.
    NOT_SAVED = "Not saved yet."

    # What it says while values are on their way, whole at 60 columns.
    READING = "Reading values."

    # Why it cannot be saved while its values are on their way (#689).
    STILL_READING = "the values are still being read."

    # ------------------------------------------------------------------------
    def takes_text(self) -> bool:
        """The whole form is fields to type in, whichever has the focus."""
        return True

    # ------------------------------------------------------------------------
    def __init__(
        self,
        document: dict | None = None,
        note: str = "",
        *,
        headers: list[dict] | None = None,
        editing: str | None = None,
        actions: dict | None = None,
        like: dict | None = None,
    ):
        """``headers``, the message's, where the form came from one, and
        ``like``, what asks mailctl for values from it (``like_params``);
        ``editing``, the name of the filter whose ``document`` and
        ``actions`` fill it in."""
        super().__init__()
        # What the form opened with, so reset builds it again from them.
        self.opened_with = (document, note, headers, actions)
        # What the form held once it was drawn, which reset compares with.
        self.opened_state: dict | None = None
        self.note = note
        self.headers = headers
        self.editing = editing
        self.original_actions = dict(actions or {})
        self.refusal = ""
        self.version = (document or {}).get("version", FILTER_VERSION)
        self.like = like
        self.when = When(
            (document or {}).get("criteria", {}),
            headers,
            asks=like is not None,
        )
        # The comparison the form's own values go with, and whether it is
        # waiting for the values of another, or of a header (#689).
        self.fitted = self.when.compare
        self.fitting = False

    # ------------------------------------------------------------------------
    def heading(self) -> str:
        if self.editing is not None:
            return f"Edit the filter {render.quoted(self.editing)}"

        if self.headers is not None:
            return "Add a filter from the selected message"

        return "Add a filter"

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with ScrollPane():
            yield Static(Text(self.heading()), id="add-title", markup=False)

            if self.note:
                yield Static(
                    Text(self.note),
                    id="add-note",
                    classes="note",
                    markup=False,
                )

            yield from row(
                "Name",
                FormField(
                    value=self.editing or "",
                    placeholder="name your filter",
                    id="name",
                ),
                ident="name-row",
            )
            yield Static("When", classes="part", markup=False)
            yield self.when
            yield Static("Then", classes="part", markup=False)
            yield from self.compose_actions()

            if self.editing is not None and (words := self.also_set()):
                yield from row(
                    "Also, as set",
                    Static(
                        Text(words),
                        id="also-set",
                        classes="carried",
                        markup=False,
                    ),
                )

            if self.offers("placement") and self.editing is None:
                yield Static("Where", classes="part", markup=False)
                yield from self.compose_placement()

        # The way to save never scrolls away with the form (#584 D5).
        with Horizontal(id="add-actions"):
            yield Button(
                f"Save filter  {key_words('ctrl+s')}",
                id="add-save",
                compact=True,
            )
            yield Button(
                f"Cancel  {key_words('escape')}", id="add-cancel", compact=True
            )
            yield Static(self.NOT_SAVED, id="add-status", markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        """Start on Name; an edit, whose name is there, on its first
        value (D16)."""
        if self.editing is not None:
            self.query(MatchValue).first().focus(scroll_visible=False)

        else:
            self.query_one("#name", Input).focus(scroll_visible=False)

        self.narrow(self.size.width)
        self.check()
        self.call_after_refresh(self.keep_opened_state)

        if (
            self.offers("move_to")
            and self.folders() is None
            and self.mailctl.retries.may_send(retry.MAIL)
        ):
            self.read_folders()

    # ------------------------------------------------------------------------
    def keep_opened_state(self) -> None:
        self.opened_state = self.form_state()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def form_state(self) -> dict:
        """What the form holds, as the user sees it: an empty match row
        added counts, and the folder list read in place of the field to
        type in does not."""
        return {
            "name": self.value("#name"),
            "criteria": self.when.criteria(),
            "folder": self.folder(),
            "toggles": [
                (toggle.id, toggle.value)
                for toggle in self.query(Toggle).results(Toggle)
            ],
            "where": self.value("#where"),
            "anchor": self.value("#anchor"),
        }

    # ------------------------------------------------------------------------
    def changed_since_opened(self) -> bool:
        return (
            self.opened_state is not None
            and self.form_state() != self.opened_state
        )

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.narrow(event.size.width)

    # ------------------------------------------------------------------------
    def narrow(self, width: int) -> None:
        """Labels above their fields below ``NARROW`` columns."""
        self.set_class(width < self.NARROW, "-narrow")

    # ------------------------------------------------------------------------
    def compose_actions(self) -> ComposeResult:
        """The options the provider declares, and no others; an edit's
        filled in from what the filter does."""
        done = self.original_actions
        flags = [str(flag).lower() for flag in done.get("flags", [])]
        start = {
            # TODO: #601 - new_folder_in_webmail (simple): box ticked
            "subscribe": True,
            "mark_read": "\\seen" in flags,
            "keep": bool(done.get("keep")),
            "discard": bool(done.get("discard")),
            "no_stop": done.get("stop") is False,
        }

        if self.offers("move_to"):
            yield from row(
                "Move it to",
                MoveTo(
                    self.folders(),
                    str(done.get("move_to") or ""),
                    self.mailctl.folders,
                ),
                ident="move-row",
            )

        for action in (
            "create_folder",
            "subscribe",
            "mark_read",
            "keep",
            "discard",
            "no_stop",
        ):
            if self.offers(action):
                yield Toggle(
                    command(ADD, action).description,
                    value=start.get(action, False),
                    id=action,
                )

    # ------------------------------------------------------------------------
    def folders(self) -> FolderGroups | None:
        """Every folder the account has, the server's own and the user's;
        None until ``folder.list`` has been read."""
        document = self.mailctl.folders

        return folder_groups(document) if isinstance(document, dict) else None

    # ------------------------------------------------------------------------
    @work(group="folders")
    async def read_folders(self) -> None:
        """Read the folders for Move it to, where Mail has not: quietly,
        since the field to type in works meanwhile."""
        try:
            document = await self.mailctl.logging_in(
                lambda: self.mailctl.client.request(
                    "folder.list", doing="Reading the folders"
                ),
                None,
            )

        except (ApiError, ApiGone):
            return

        if not isinstance(document, dict):
            return

        self.mailctl.folders = document
        folders = self.folders()

        for cell in self.query(MoveTo).results(MoveTo):
            if folders is not None:
                cell.document = document
                await cell.know(folders)

    # ------------------------------------------------------------------------
    def on_folder_cell_switched(self, event: FolderCell.Switched) -> None:
        self.changed()

    # ------------------------------------------------------------------------
    def compose_placement(self) -> ComposeResult:
        yield from row(
            "Where it goes",
            Select(
                [
                    ("first", "first"),
                    ("last", "last"),
                    ("before the filter", "before"),
                    ("after the filter", "after"),
                ],
                prompt="where mailctl puts it",
                id="where",
            ),
        )
        yield from row(
            "The filter",
            Select(
                [
                    (Text(one_line(name)), name)
                    for name in self.mailctl.filter_names
                ],
                prompt="for before or after",
                id="anchor",
            ),
        )

    # ------------------------------------------------------------------------
    def also_set(self) -> str:
        """What the filter does that the form has no toggle for, kept and
        sent back as it came (D26)."""
        done = self.original_actions
        words = []
        flags = [
            one_line(str(flag))
            for flag in done.get("flags", [])
            if not (self.offers("mark_read") and str(flag).lower() == "\\seen")
        ]

        if flags:
            words.append(f"sets the flags {', '.join(flags)}")

        if done.get("move_to") and not self.offers("move_to"):
            words.append(f"moves it to {render.quoted(done['move_to'])}")

        if done.get("keep") and not self.offers("keep"):
            words.append("keeps it in the inbox too")

        if done.get("discard") and not self.offers("discard"):
            words.append("deletes it")

        return "; ".join(words)

    # ------------------------------------------------------------------------
    def gaps(self) -> list[tuple[str, Widget]]:
        """What is still needed before the filter can be saved, top to
        bottom: the words that say so, and the field to go to (#584 6)."""
        found: list[tuple[str, Widget]] = []
        name_field = self.query_one("#name", Input)
        name = name_field.value.strip()

        if not name:
            found.append(("Needs a name.", name_field))

        elif name != self.editing and name in self.mailctl.filter_names:
            found.append(("Another filter has that name.", name_field))

        found += self.when.gaps()
        where = self.value("#where")

        if where in ("before", "after") and not self.value("#anchor"):
            found.append(
                (f"Needs the filter to go {where}.", self.query_one("#anchor"))
            )

        return found

    # ------------------------------------------------------------------------
    def check(self) -> None:
        """Save is offered only once nothing is still needed, and the
        action row names the first thing that is (D15)."""
        gaps = self.gaps()
        self.query_one("#add-save", Button).disabled = (
            bool(gaps) or self.fitting
        )
        self.say(self.refusal, gaps)
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def say(
        self, refusal: str, gaps: list[tuple[str, Widget]] | None = None
    ) -> None:
        """The action row's state: a refusal; else what is still needed;
        else that values are being read; else not saved yet."""
        self.refusal = refusal
        gaps = self.gaps() if gaps is None else gaps
        words = self.NOT_SAVED

        if self.fitting:
            words = self.READING

        elif gaps:
            more = f" (+{len(gaps) - 1} more)" if len(gaps) > 1 else ""
            words = gaps[0][0] + more

        for widget in self.query("#add-status").results(Static):
            widget.update(Text(refusal or words))
            widget.set_class(bool(refusal), "refused")

    # ------------------------------------------------------------------------
    def changed(self) -> None:
        """A refusal shown on the form goes as soon as any field changes,
        since it was about what the form held then (R16)."""
        self.refusal = ""
        self.check()

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_plan()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        self.changed()

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        select = event.select

        if isinstance(select, FolderSelect) and event.value == NEW_FOLDER:
            self.tick_create()

        self.changed()

    # ------------------------------------------------------------------------
    def on_move_to_added(self, event: MoveTo.Added) -> None:
        self.tick_create()

    # ------------------------------------------------------------------------
    def tick_create(self) -> None:
        """A folder new to the account, or one that holds only folders, is
        one to create: ticked for the person, who can untick it; nothing
        after changes it."""
        for toggle in self.query("#create_folder").results(Toggle):
            toggle.value = True

    # ------------------------------------------------------------------------
    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        if event.radio_set.id == "compare":
            self.fit_values()

        self.changed()

    # ------------------------------------------------------------------------
    def on_when_wanted(self, event: When.Wanted) -> None:
        event.stop()
        self.fit_values()
        self.changed()

    # ------------------------------------------------------------------------
    def fit_values(self) -> None:
        """Make the values the user has not touched go with the comparison
        chosen (#689). mailctl gives them, since which part of a header a
        comparison tests is its to say; the form has only those for
        ``ANYWHERE``. Called only for a comparison or a header the user
        has just chosen."""
        if self.like is None:
            return

        compare = self.when.compared()
        rows = [
            match
            for match in self.when.untouched_rows()
            if match.wanted or compare != self.fitted
        ]

        if compare == ANYWHERE:
            for match in rows:
                match.fill(match.anywhere)

        elif rows:
            self.fitting = True
            self.read_values(
                compare, [(match, match.message_header()) for match in rows]
            )

            return

        self.workers.cancel_group(self, "values")
        self.fitted = compare
        self.fitting = False

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="values")
    async def read_values(
        self, compare: str, asked: list[tuple[MatchRow, str]]
    ) -> None:
        """Ask mailctl for each row's value from its header under
        ``compare``. Without them the comparison goes back to the one the
        values fit, so the two never disagree."""
        params = derived.value_params(
            self.like or {},
            self.version,
            compare,
            [header for _match, header in asked],
        )

        try:
            document = await self.ask(
                "mail.search",
                params,
                doing="Reading values from the message",
            )

        except Stopped:
            self.unfit()

        except (ApiError, ApiGone) as exc:
            header_only = compare == self.fitted
            self.unfit()
            self.not_fitted(exc, header_only)

        else:
            self.fitted = compare
            self.fitting = False
            self.show_status(self.fill_values(asked, document))
            self.changed()

    # ------------------------------------------------------------------------
    def fill_values(
        self, asked: list[tuple[MatchRow, str]], document: object
    ) -> str:
        """Put the values of ``document`` in the rows ``asked`` for that
        are still as they were, and return what to say of it, if anything:
        that a value the user had seen changed, or that one is missing. A
        header it lacks leaves its row as it is; a value no field can show
        leaves it empty, to be typed."""
        values = derived.values_in(document)
        replaced = unshown = False
        untouched = self.when.untouched_rows()

        for match, header in asked:
            if match not in untouched or match.message_header() != header:
                continue

            value = values.get(header.lower(), match.text())
            old = match.text()
            shows = derived.shows(value)
            match.fill(value if shows else "")
            replaced = replaced or bool(old and match.text() != old)
            unshown = unshown or not shows

        if unshown:
            return derived.CANT_SHOW

        return (
            "The values were changed to fit; check them." if replaced else ""
        )

    # ------------------------------------------------------------------------
    def unfit(self) -> None:
        """No values came: the comparison is again the one the form's
        values go with, and a header just chosen has none, but for
        ``ANYWHERE``, whose values the form has."""
        self.fitting = False
        self.when.query_one("#compare", RadioChoice).put_back(self.fitted)

        for match in self.when.untouched_rows():
            if match.wanted:
                match.fill(match.anywhere if self.fitted == ANYWHERE else "")

        self.changed()

    # ------------------------------------------------------------------------
    def not_fitted(self, exc: ApiError | ApiGone, header_only: bool) -> None:
        """Say that the values could not be read, and how to go on."""
        if derived.declined(exc):
            # No key asks again here, so the usual words would mislead.
            self.show_status(
                derived.NO_PASSWORD
                if header_only
                else derived.NO_PASSWORD_COMPARISON,
                attention=True,
            )

        elif header_only:
            heading, then = derived.READ_FAILED
            self.failed(exc, heading, "Couldn't read its value", then=then)

        else:
            heading, then = derived.COMPARISON_FAILED
            self.failed(
                exc, heading, "Couldn't change the comparison", then=then
            )

    # ------------------------------------------------------------------------
    def on_checkbox_changed(self, event: Toggle.Changed) -> None:
        self.changed()

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        button = event.button

        if button.id == "add-save":
            self.action_plan()

        else:
            self.action_back()

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action == "plan":
            return not self.fitting and not self.gaps()

        if action == "remove_match":
            return (
                self.when.focused_row() is not None
                and len(self.when.rows()) > 1
            )

        if action == "reset":
            return self.changed_since_opened()

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        """Why Save or Remove cannot be used now. Save, pressed or chosen
        while something is still needed, goes to it (#584 6)."""
        if action == "plan" and self.fitting:
            return self.STILL_READING

        if action == "plan" and (gaps := self.gaps()):
            go_to(gaps[0][1])

            return gaps[0][0]

        if action == "remove_match":
            if len(self.when.rows()) <= 1:
                return "A filter needs at least one match."

            return "the focus is not in a match."

        if action == "reset":
            since = (
                "it was last saved"
                if self.editing is not None
                else "it opened"
            )

            return f"nothing has changed since {since}."

        return None

    # ------------------------------------------------------------------------
    async def action_add_match(self) -> None:
        await self.when.add_row()

    # ------------------------------------------------------------------------
    def action_remove_match(self) -> None:
        if (match := self.when.focused_row()) is not None:
            self.when.remove_row(match)

    # ------------------------------------------------------------------------
    def on_when_changed(self, event: When.Changed) -> None:
        """A match added or removed."""
        event.stop()

        if event.said:
            self.show_status(event.said)

        self.changed()

    # ------------------------------------------------------------------------
    def action_reset(self) -> None:
        """Ask, then put every field back as the form opened: the filter as
        last saved, or a new one as it began (#584). One step; no undo."""
        if not self.changed_since_opened():
            self.show_status(f"Reset the form: {self.why('reset')}")

            return

        self.app.push_screen(ResetScreen(self.editing), self.reset_answered)

    # ------------------------------------------------------------------------
    async def reset_answered(self, answer: str | None) -> None:
        if answer != "reset":
            return

        document, note, headers, actions = self.opened_with
        again = type(self)(
            document,
            note,
            headers=headers,
            editing=self.editing,
            actions=actions,
            like=self.like,
        )
        await self.app.switch_screen(again)
        again.show_status(
            "Reset: the filter as it was last saved."
            if self.editing is not None
            else "Reset: the form as it opened."
        )

    # ------------------------------------------------------------------------
    def action_plan(self) -> None:
        if self.fitting:
            self.show_status(f"Save filter: {self.STILL_READING}")

            return

        if gaps := self.gaps():
            go_to(gaps[0][1])
            self.say(self.refusal, gaps)

            return

        self.plan()

    # ------------------------------------------------------------------------
    def value(self, selector: str) -> object:
        """A form control's value, or None where it is not on the form."""
        return value_in(self, selector)

    # ------------------------------------------------------------------------
    def folder(self) -> str:
        """The folder Move it to names, chosen or typed; empty for none."""
        value = self.value("#move_to")

        if value in (None, NO_FOLDER, NEW_FOLDER):
            return ""

        return str(value).strip()

    # ------------------------------------------------------------------------
    def added_actions(self) -> dict:
        """A new filter's actions: only what the user gave; the API
        supplies every default."""
        actions: dict = {}

        if move_to := self.folder():
            actions["move_to"] = move_to

        if self.value("#mark_read"):
            actions["mark_read"] = True

        if self.value("#keep"):
            actions["keep"] = True

        if self.value("#discard"):
            actions["discard"] = True

        if self.value("#no_stop"):
            actions["stop"] = False

        return actions

    # ------------------------------------------------------------------------
    def edited_actions(self) -> dict:
        """An edited filter's actions: what it did, with each option the
        form shows set as the form has it, so an untouched form sends
        them back unchanged (D26)."""
        actions = dict(self.original_actions)

        if self.offers("move_to"):
            if move_to := self.folder():
                actions["move_to"] = move_to

            else:
                actions.pop("move_to", None)

        for key in ("keep", "discard"):
            if self.offers(key):
                if self.value(f"#{key}"):
                    actions[key] = True

                else:
                    actions.pop(key, None)

        if self.offers("mark_read"):
            flags = list(actions.get("flags", []))
            seen = any(str(flag).lower() == "\\seen" for flag in flags)

            if self.value("#mark_read") and not seen:
                flags.insert(0, "\\Seen")

            elif not self.value("#mark_read"):
                flags = [
                    flag for flag in flags if str(flag).lower() != "\\seen"
                ]

            if flags:
                actions["flags"] = flags

            else:
                actions.pop("flags", None)

        if self.offers("no_stop"):
            actions["stop"] = not self.value("#no_stop")

        return actions

    # ------------------------------------------------------------------------
    def params(self, name: str | None = None) -> dict:
        """``filter.add.plan``'s parameters, from the form as it stands,
        under ``name`` where given. An edit replaces the filter and sends
        no placement, so it stays where it is (D23)."""
        params: dict = {
            "filter": {
                "version": self.version,
                "criteria": self.when.criteria(),
            },
            "actions": self.edited_actions()
            if self.editing is not None
            else self.added_actions(),
            "name": name or str(self.value("#name") or "").strip(),
        }

        if self.editing is not None:
            params["replace"] = True

        if self.value("#create_folder"):
            params["create_folder"] = True

            # Showing the folder in webmail only shapes a folder this
            # change creates, so it is sent only beside create_folder.
            if self.value("#subscribe") is False:
                params["subscribe"] = False

        if where := self.value("#where"):
            params["placement"] = {"where": where}

            if where in ("before", "after") and self.value("#anchor"):
                params["placement"]["filter"] = self.value("#anchor")

        return params

    # ------------------------------------------------------------------------
    def renamed(self, name: str) -> None:
        """The filter was renamed on the server: the form edits it under
        its new name from now on (#523 D27)."""
        self.editing = name
        self.query_one("#add-title", Static).update(Text(self.heading()))

        if self.opened_state is not None:
            # Saved under it, so reset puts it back to this name.
            self.opened_state["name"] = name

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="plan")
    async def plan(self) -> None:
        self.say("")
        params = self.params()
        edit = None

        try:
            if self.editing is not None:
                edit = Edit(self.editing, params["name"], self)

            if edit is not None and edit.renamed:
                # Planned under the name it has now, to show the change;
                # planned again under the new one once the rename is saved,
                # since a plan is refused once the filter set has changed.
                edit.params = params
                reply = await self.ask(
                    "filter.add.plan",
                    self.params(edit.name),
                    doing="Working out what would change",
                )
                rename = await self.renaming(edit, reply)

                if rename is None:
                    return

            else:
                reply = await self.ask(
                    "filter.add.plan",
                    params,
                    doing="Working out what would change",
                )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            # The form's own row says it, and goes once a field changes
            # (R16); the popup says it whole.
            self.say(
                render.failure(exc, again="Ctrl+S")
                if isinstance(exc, ApiGone)
                or render.error_code(exc) == "password_declined"
                else popup.short_words(exc, "Not saved", "Ctrl+S")
            )
            self.show_status("")
            self.failed(
                exc,
                command(ADD, "plan").description.rstrip("."),
                "Not saved",
                "Ctrl+S",
                in_place=True,
            )

            return

        self.show_status("")
        plan_id = str(reply.get("plan_id", ""))
        document = reply.get("document", {})
        plan_ids = (plan_id, edit.rename_id if edit else "")

        if not self.may_ask(*plan_ids):
            return

        if not await self.folder_name_accepted(document.get("plan", {})):
            await self.discard_plans(*plan_ids)

            return

        self.app.push_screen(self.plan_screen(plan_id, document, edit))

    # ------------------------------------------------------------------------
    async def folder_name_accepted(self, plan: dict) -> bool:
        """Whether to go on with ``plan``: asked where it would create a
        folder under a name the mail server gives one of its own. mailctl
        finds the name, and its ``notice`` is false where the user's
        settings silence this (#616)."""
        alias = plan.get("alias")

        if not alias or not alias.get("notice") or not plan.get("changes"):
            return True

        folder = str((plan.get("folder") or {}).get("folder", ""))
        answer = await self.app.push_screen_wait(
            FolderAliasScreen(folder, alias)
        )

        return answer == "create"

    # ------------------------------------------------------------------------
    async def discard_plans(self, *plan_ids: str) -> None:
        for plan_id in filter(None, plan_ids):
            # A plan the API no longer holds needs no discarding.
            with contextlib.suppress(ApiError, ApiGone):
                await self.mailctl.client.request(
                    "plan.discard", {"plan_id": plan_id}
                )

    # ------------------------------------------------------------------------
    async def renaming(self, edit: Edit, reply: dict) -> dict | None:
        """The rename's plan, kept on ``edit``; where it is refused, the
        change's plan is discarded and the refusal raised."""
        try:
            rename = await self.ask(
                "filter.rename.plan",
                {"name": edit.name, "new_name": edit.new_name},
                doing="Working out the new name",
            )

        except BaseException:
            with contextlib.suppress(ApiError, ApiGone):
                await self.mailctl.client.request(
                    "plan.discard", {"plan_id": str(reply.get("plan_id", ""))}
                )

            raise

        plan = (rename.get("document") or {}).get("plan", {})
        edit.rename_id = str(rename.get("plan_id", ""))
        edit.rename_diff = str((plan.get("diff") or {}).get("text", ""))

        return rename

    # ------------------------------------------------------------------------
    def plan_screen(
        self, plan_id: str, document: dict, edit: Edit | None
    ) -> "PlanScreen":
        return PlanScreen(plan_id, document, edit)


class FiltersAddScreen(AddScreen):
    """The same form on Filters: a filter from scratch, or one to edit;
    Esc and Done go back to Filters."""

    SECTION = "filters"

    # ------------------------------------------------------------------------
    def plan_screen(
        self, plan_id: str, document: dict, edit: Edit | None
    ) -> "PlanScreen":
        return FiltersPlanScreen(plan_id, document, edit)


# ----------------------------------------------------------------------------
def section(ident: str, words: str) -> Static:
    """A part of the plan, kept off the screen where it has nothing to
    say, so the parts that do sit together."""
    return Static(
        Text(words), id=ident, markup=False, classes="" if words else "empty"
    )


# ############################################################################
# The plan, the decision, and the change
# ############################################################################


class PlanScreen(Framed):
    """The confirmation, *Save this filter on the mail server?*: what
    ``filter.add.plan`` says would change, in words, and the decision.

    The Sieve change is behind ``v``. ``y`` carries the plan out with
    ``filter.add.execute``, and so does Enter, unless the plan has
    something to check first; one that deletes mail for good takes a
    capital ``Y`` (#529). Once saved, the screen says so, naming the mail
    server; cancelling discards the plan with ``plan.discard``, so
    the API holds no plan nobody will use.
    """

    SCREEN = PLAN
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(PLAN)]

    DEFAULT_CSS = """
    PlanScreen VerticalScroll {
        padding: 0 1;
    }
    PlanScreen #plan-title {
        text-style: bold;
    }
    PlanScreen #warnings {
        color: $warning;
        margin-top: 1;
    }
    PlanScreen #plan-note {
        margin-top: 1;
    }
    PlanScreen #diff {
        margin-top: 1;
        border: solid $primary;
        padding: 0 1;
        display: none;
    }
    PlanScreen #diff.shown {
        display: block;
    }
    PlanScreen #steps {
        height: auto;
        margin-top: 1;
        display: none;
    }
    PlanScreen #steps.shown {
        display: block;
    }
    PlanScreen .empty {
        display: none;
    }
    PlanScreen #plan-status {
        padding: 0 1;
        border-top: solid $primary;
        height: auto;
    }
    """

    # States, in the order a plan goes through them.
    WAITING, SAVING, SAVED, FAILED = "waiting", "saving", "saved", "failed"

    # ------------------------------------------------------------------------
    def __init__(self, plan_id: str, document: dict, edit: Edit | None = None):
        """``edit``, where the plan changes a filter the form opened to
        edit, and may rename it first (#523)."""
        super().__init__()
        self.plan_id = plan_id
        self.plan: dict = document.get("plan", {})
        self.edit = edit
        # A rename is a change even where the filter's content is not.
        self.changes = bool(self.plan.get("changes")) or bool(
            edit and edit.renamed
        )
        self.state = self.WAITING
        self.steps: list[str] = []
        self.diff_shown = False

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with ScrollPane():
            yield Static(Text(self.heading()), id="plan-title", markup=False)
            yield Static(Text(self.summary()), id="summary", markup=False)
            yield section("warnings", "\n".join(self.warnings()))
            yield Static(Text(self.note()), id="plan-note", markup=False)
            yield Static(Text(self.diff()), id="diff", markup=False)
            yield Static("", id="steps", markup=False)

        yield Static(Text(self.prompt()), id="plan-status", markup=False)

    # ------------------------------------------------------------------------
    def heading(self) -> str:
        if not self.changes:
            return "Nothing to save"

        if self.edit is None:
            return "Save this filter on the mail server?"

        if self.edit.renamed:
            return (
                f"Rename {render.quoted(self.edit.name)} to "
                f"{render.quoted(self.edit.new_name)} and save the changes?"
            )

        return f"Save the changes to {render.quoted(self.edit.name)}?"

    # ------------------------------------------------------------------------
    def summary(self) -> str:
        plan = self.plan
        # A folder worth a warning is said among the warnings instead.
        folder = (
            []
            if render.folder_warned(plan)
            else render.folder_lines(plan.get("folder"))
        )

        return "\n".join(
            [
                f"Name    {one_line(str(plan.get('filter', '')))}",
                f"When    {render.criteria(plan.get('criteria', {}))}",
                f"Then    {render.actions(plan.get('actions', {}))}",
                *(f"        {line}" for line in folder),
                f"Runs    {render.runs_line(plan)}",
            ]
        )

    # ------------------------------------------------------------------------
    def warnings(self) -> list[str]:
        if not self.changes:
            return []

        return render.plan_warnings(self.plan)

    # ------------------------------------------------------------------------
    def note(self) -> str:
        if not self.changes and self.edit is not None:
            return (
                f"Nothing changed in {render.quoted(self.edit.name)}. "
                "Nothing to save."
            )

        if not self.changes:
            return "The server already has this filter. Nothing to save."

        return (
            "Saved, it sorts new mail as it arrives. Mail already in the "
            "mailbox is not touched."
        )

    # ------------------------------------------------------------------------
    def diff(self) -> str:
        """The change to the filter set, in its own language and shown as
        it is, with its control characters escaped."""
        diff = self.plan.get("diff")
        renamed = (
            block(self.edit.rename_diff) + "\n\n"
            if self.edit is not None and self.edit.renamed
            else ""
        )

        if not self.plan.get("changes") or not isinstance(diff, dict):
            return renamed or "Nothing would change."

        note = (
            "The filter set on the server is laid out otherwise than "
            "mailctl lays it out, so saving re-indents all of it. Only the "
            "filter's own change is shown.\n\n"
            if diff.get("reformats")
            else ""
        )
        text = str(diff.get("text", ""))

        return (
            renamed + note + (block(text) if text.strip() else "(no change)")
        )

    # ------------------------------------------------------------------------
    def prompt(self) -> str:
        if not self.changes:
            return "Enter applies it to mail already here; Esc goes back."

        if self.deletes:
            return (
                "Check the ! lines first. Capital Y saves, v shows the "
                "change, Esc goes back and saves nothing."
            )

        if render.needs_care(self.plan):
            return (
                "Check the ! lines first. y saves anyway, v shows the "
                "change, Esc goes back and saves nothing."
            )

        return (
            "Enter or y saves on the server. v shows the change, Esc goes "
            "back and saves nothing."
        )

    # ------------------------------------------------------------------------
    @property
    def deletes(self) -> bool:
        """Whether the filter deletes mail for good, so that saving it takes
        a capital Y (#529)."""
        return render.deletes(self.plan.get("actions") or {})

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("save", "save_for_good"):
            return (
                self.state == self.WAITING
                and bool(self.changes)
                and (action == "save_for_good") is self.deletes
            )

        if action == "back":
            return self.state != self.SAVING

        if action == "done":
            return self.state in (self.SAVED, self.FAILED)

        if action == "diff":
            return bool(self.changes)

        return True

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Enter is Save on a plan with nothing to check, and Done once it
        # is saved; the one not in force is hidden, so Enter runs the other.
        # Where only a capital Y saves, it is dimmed, to say so (#529).
        if action == "save_now":
            if self.state != self.WAITING or not self.changes:
                return False

            if self.deletes:
                return None

            return not render.needs_care(self.plan)

        if action == "apply":
            return self.can_apply() or False

        if action == "done" and self.state != self.FAILED:
            return False

        # Escape's entry once saved, under the overlay's word for it.
        if action == "done_saved":
            return self.state == self.SAVED or False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def action_done_saved(self) -> None:
        self.action_back()

    # ------------------------------------------------------------------------
    def can_apply(self) -> bool:
        """Whether the filter is on the server to apply by its name: once
        saved, or where the server already had it."""
        return self.state == self.SAVED or (
            self.state == self.WAITING and not self.changes
        )

    # ------------------------------------------------------------------------
    def action_apply(self) -> None:
        """Apply the filter, as the server holds it, to mail already
        here."""
        name = str(self.plan.get("filter") or "")
        self.app.push_screen(ApplyScreen(name))

    # ------------------------------------------------------------------------
    def set_state(self, state: str, words: str) -> None:
        self.state = state
        self.query_one("#plan-status", Static).update(Text(words))
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def action_diff(self) -> None:
        """Show the Sieve change, or hide it again."""
        self.diff_shown = not self.diff_shown
        widget = self.query_one("#diff", Static)
        widget.set_class(self.diff_shown, "shown")

        if self.diff_shown:
            self.call_after_refresh(widget.scroll_visible, animate=False)

    # ------------------------------------------------------------------------
    def action_save_now(self) -> None:
        self.action_save()

    # ------------------------------------------------------------------------
    def action_save_for_good(self) -> None:
        self.action_save()

    # ------------------------------------------------------------------------
    def action_save(self) -> None:
        self.set_state(self.SAVING, "Saving on the mail server ...")
        self.save()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="save")
    async def save(self) -> None:
        if self.edit is not None and self.edit.renamed:
            await self.rename_and_save(self.edit)

            return

        self.mailctl.event_sink = self.show_event

        try:
            result = await self.ask(
                "filter.add.execute",
                {"plan_id": self.plan_id},
                doing="Saving on the mail server",
                write=True,
            )

        except Stopped:
            self.set_state(self.FAILED, "Stopping ...")

            return

        except (ApiError, ApiGone) as exc:
            self.set_state(
                self.FAILED, "Not saved.  Enter goes back to the form."
            )
            self.show_status("")
            self.refused(
                exc,
                f"Can't save {render.quoted(self.plan.get('filter', ''))}",
            )

            return

        finally:
            self.mailctl.event_sink = None

        self.show_status("")
        self.finished(result)

    # ------------------------------------------------------------------------
    async def rename_and_save(self, edit: Edit) -> None:
        """Rename the filter, then save its changes under the new name,
        planned again now the filter set holds it (D27). The change's
        first plan, made to show it, is discarded, never carried out: the
        rename changed the filter set under it."""
        try:
            result = await self.ask(
                "filter.rename.execute",
                {"plan_id": edit.rename_id},
                doing="Renaming the filter on the mail server",
                write=True,
            )

        except Stopped:
            self.set_state(self.FAILED, "Stopping ...")

            return

        except (ApiError, ApiGone) as exc:
            self.set_state(
                self.FAILED, "Not saved.  Enter goes back to the form."
            )
            self.show_status("")
            self.refused(
                exc,
                f"Can't save {render.quoted(self.plan.get('filter', ''))}",
            )

            return

        edit.form.renamed(edit.new_name)
        self.plan["filter"] = edit.new_name

        with contextlib.suppress(ApiError, ApiGone):
            await self.mailctl.client.request(
                "plan.discard", {"plan_id": self.plan_id}
            )

        if self.plan.get("changes"):
            self.mailctl.event_sink = self.show_event

            try:
                reply = await self.ask(
                    "filter.add.plan",
                    edit.params,
                    doing="Working out the change under the new name",
                )
                self.plan_id = str(reply.get("plan_id", ""))
                result = await self.ask(
                    "filter.add.execute",
                    {"plan_id": self.plan_id},
                    doing="Saving on the mail server",
                    write=True,
                )

            except (Stopped, ApiError, ApiGone) as exc:
                reason = (
                    "it was stopped"
                    if isinstance(exc, Stopped)
                    else render.failure(exc, again="Ctrl+S").rstrip(".")
                )
                words = (
                    f"Renamed to {render.quoted(edit.new_name)}; the other "
                    f"changes were not saved: {reason}."
                )
                edit.form.say(words)

                if self.mailctl.retries.may_send(retry.FILTER):
                    self.mailctl.reload()

                self.set_state(
                    self.FAILED, f"{words}  Enter goes back to the form."
                )
                self.show_status("")

                if not isinstance(exc, Stopped):
                    self.refused(
                        exc,
                        f"Renamed to {render.quoted(edit.new_name)}, but "
                        "the other changes were not saved",
                    )

                return

            finally:
                self.mailctl.event_sink = None

        self.show_status("")
        self.finished(result)

    # ------------------------------------------------------------------------
    def refused(self, exc: ApiError | ApiGone, first: str) -> None:
        """A save refused, said in a popup: because the filter set changed
        since it was planned, ``first`` and then mailctl's words, and how
        to plan it again; else mailctl's words, and the way back to the
        form (#584)."""
        if isinstance(exc, ApiError) and (
            render.error_code(exc) == "filterset_changed"
        ):
            self.show_status(
                f"{first}: the filter set changed.", attention=True
            )
            self.app.push_screen(
                SetChangedScreen(f"{first}: {render.error_message(exc)}")
            )

            return

        self.failed(
            exc,
            command(PLAN, "save").description.rstrip("."),
            first,
            "y",
            "Close this, then Enter goes back to the form.",
        )

    # ------------------------------------------------------------------------
    def finished(self, result: object, first: str = "") -> None:
        """Saved: say so, naming the mail server, keep it on the notice
        line, and read the filters again from the server."""
        title, lines = render.saved_lines(
            result if isinstance(result, dict) else {},
            self.plan,
            self.mailctl.host,
        )
        self.query_one("#plan-title", Static).update(Text(title))
        self.query_one("#summary", Static).update(Text("\n".join(lines)))

        for ident in ("#warnings", "#plan-note", "#diff"):
            self.query_one(ident, Static).add_class("empty")

        self.mailctl.record(
            f"{self.saved_words()} on the mail server: filter "
            f"{render.quoted(self.plan.get('filter', ''))}."
        )
        self.mailctl.reload()
        self.set_state(self.SAVED, f"{first}{self.saved_prompt()}")
        self.to_top()

    # ------------------------------------------------------------------------
    def saved_words(self) -> str:
        """What saving did, by the way in: saved, changed, or renamed and
        changed (D28)."""
        if self.edit is None:
            return "Saved"

        if self.edit.renamed:
            return "Renamed and changed"

        return "Changed"

    # ------------------------------------------------------------------------
    def saved_prompt(self) -> str:
        back = dict(SECTIONS).get(self.SECTION, "")

        return (
            f"Enter applies it to mail already here; Esc is done, back to "
            f"{back}."
        )

    # ------------------------------------------------------------------------
    def to_top(self) -> None:
        for scroll in self.query(VerticalScroll).results(VerticalScroll):
            scroll.scroll_home(animate=False)

    # ------------------------------------------------------------------------
    def stopped_answer(self, words: str) -> None:
        """A stopped save's answer, where the decision was asked for."""
        self.show_status(words)
        self.set_state(self.FAILED, f"{words}  Enter goes back.")

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """Stopped too late: it saved, so say what it did, as a save that
        was not stopped does, after the words that say it ran."""
        self.finished(
            result, "It had already started writing, so it finished. "
        )

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        """What a change did stays in view at the new size."""
        if self.steps:
            widget = self.query_one("#steps", Static)
            self.call_after_refresh(
                widget.scroll_visible, animate=False, top=True
            )

    # ------------------------------------------------------------------------
    def show_event(self, document: dict) -> None:
        self.add_step(f"  {render.event_line(document)}")

    # ------------------------------------------------------------------------
    def add_step(self, line: str) -> None:
        """One more line under the plan: a step as it lands."""
        self.steps.append(line)
        widget = self.query_one("#steps", Static)
        widget.add_class("shown")
        widget.update(Text("\n".join(self.steps)))
        self.call_after_refresh(widget.scroll_visible, animate=False, top=True)

    # ------------------------------------------------------------------------
    def action_cancel(self) -> None:
        self.discard()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="save")
    async def discard(self) -> None:
        self.state = self.FAILED

        # A plan the API no longer holds needs no discarding.
        with contextlib.suppress(ApiError, ApiGone):
            await self.mailctl.client.request(
                "plan.discard", {"plan_id": self.plan_id}
            )

        self.dismiss()

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if self.state == self.SAVING:
            return "the change is being saved."

        saves = action in ("save", "save_now", "save_for_good")

        if (saves or action == "diff") and self.state == self.WAITING:
            if not self.changes:
                return "nothing would change, so there is nothing to save."

            if action == "save_for_good":
                return "this filter deletes no mail; y saves it."

            return "it deletes mail for good; press capital Y."

        if saves:
            return "it is saved already."

        return None

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """Before a save, discard the plan; after one, or a refused one,
        leave as Enter does (R4)."""
        if self.state == self.WAITING:
            self.action_cancel()

        else:
            self.action_done()

    # ------------------------------------------------------------------------
    def action_done(self) -> None:
        if self.state == self.SAVED:
            self.app.call_later(self.mailctl.saved)

        else:
            self.dismiss()


class FiltersPlanScreen(PlanScreen):
    """The same confirmation, from a form opened on Filters."""

    SECTION = "filters"
