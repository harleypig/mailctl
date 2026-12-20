"""Mail: the folders, a folder's messages, and the message read beside
them in one view (#584); and adding a filter like a message, through plan,
decide, execute.

Each screen sits in the frame (:class:`.frame.Framed`), and its keys come
from :data:`.offer.COMMANDS` and pass the capability test (:class:`Gated`).
Every request goes to the API through the app's one client, and every
answer is laid out by :mod:`.render`.
"""

import contextlib
from datetime import datetime
from typing import ClassVar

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
from textual.widgets import (
    Button,
    DataTable,
    Input,
    Label,
    Rule,
    Select,
    Static,
    Tree,
)

from . import render
from .apply import ApplyScreen
from .client import ApiError, ApiGone
from .fit import fill
from .frame import Framed, Gated
from .offer import (
    ADD,
    LIST_KEYS,
    MAIL,
    PLAN,
    READER_KEYS,
    bindings,
    command,
    enter_binding,
    key_words,
    widget_bindings,
)
from .text import block, one_line
from .themes import Toggle
from .tree import FOLDER_WIDTH, NARROWEST, Divider, FolderTree, widest
from .wait import Stopped, Wait

__all__ = [
    "FILTER_VERSION",
    "AddScreen",
    "FolderTree",
    "Gated",
    "MailScreen",
    "PlanScreen",
    "like_filter",
]

# The filter document's format, as the API reads ``filter`` (mailctl's
# filter document, version 1). The TUI writes one for a search or a filter
# the user fills in; one the API hands back keeps its own version.
FILTER_VERSION = 1

# The headers the search and the add form take as fields, in the CLI's
# spelling of them.
SEARCH_HEADERS = ("From", "Subject")
FORM_HEADERS = ("From", "To", "Subject", "List-Id")

# The API's code for parameters it refuses (JSON-RPC's own), and how its
# refusal of a parameter it does not know begins (mailctl/api/server.py,
# ``Params.done``). Only that refusal, naming a ``like`` parameter, means
# an API from before ``like``; any other is a refusal to show.
INVALID_PARAMS = -32602
UNKNOWN_PARAMETERS = "unknown parameter(s) "
LIKE_PARAMETERS = ("like", "build_filter")


# ----------------------------------------------------------------------------
def criteria_document(terms: list[dict], match: str, compare: str) -> dict:
    return {
        "version": FILTER_VERSION,
        "criteria": {"match": match, "compare": compare, "terms": terms},
    }


# ############################################################################
# Mail: the folders, the list, and the message
# ############################################################################


class SearchField(Input):
    """A search field, whose Enter searches."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(MAIL, "submit")]

    # ------------------------------------------------------------------------
    def check_consume_key(self, key: str, character: str | None) -> bool:
        # Textual finds no character for some keys it names, "slash" among
        # them, and so offers the screen's "/" as a key while the field
        # would type it; the field types it, so it is the field's (#584).
        if character is None and len(words := key_words(key)) == 1:
            character = words

        return super().check_consume_key(key, character)


class MessageList(DataTable):
    """The messages listed, whose Enter opens one; j and k move, g and G go
    to the first and last."""

    OWN_KEYS = LIST_KEYS
    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(MAIL, "select_cursor"),
        *widget_bindings(LIST_KEYS),
    ]

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Dimmed while the view waits on an answer: a message about to
        # open, or a listing about to replace it (#401, #514).
        if action == "select_cursor" and getattr(self.screen, "wait", None):
            return None

        return True


class Reader(ScrollableContainer):
    """The message open, which j and k scroll a line, and g and G to its
    top and bottom."""

    OWN_KEYS = READER_KEYS
    BINDINGS: ClassVar[list[BindingType]] = [*widget_bindings(READER_KEYS)]


class TreeStrip(Static):
    """What is left of the folder tree while it is hidden: a column that
    says it is there, and opens it when clicked."""

    # ------------------------------------------------------------------------
    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.app.call_later(self.app.run_action, "tree", self.screen)


class MailScreen(Framed):
    """Mail: the folder tree at the left, which can be hidden; the
    folder's messages over the message open, or beside it; and the message
    readable or as its raw source (#584)."""

    SCREEN = MAIL
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MAIL)]

    # The list's columns: the state, one letter with no heading, and the
    # date keep their width; From and Subject share the rest (R19).
    HEADINGS = ("", "Date", "From", "Subject")
    WEIGHTS = (0, 0, 2, 3)
    CAPS = (None, None, 18, None)

    DEFAULT_CSS = """
    MailScreen #mail {
        height: 1fr;
    }
    MailScreen #folder-pane {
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
    MailScreen #search {
        height: auto;
        padding: 0 1;
        display: none;
    }
    MailScreen #search.shown {
        display: block;
    }
    MailScreen #search > Label {
        width: auto;
        padding: 0 1 0 0;
    }
    MailScreen #search > Input {
        width: 1fr;
        margin-right: 1;
    }
    MailScreen #messages {
        height: 1fr;
    }
    MailScreen #reader {
        height: 1fr;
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
    MailScreen #body.-raw {
        width: auto;
        text-wrap: nowrap;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.listing: dict = {}
        self.searched: dict | None = None
        self.opening_uid: int | None = None
        self.message: dict = {}
        self.source: dict | None = None
        self.raw = False
        self.side = False
        self.tree_shown = True
        self.folders_read = False
        # The folder column's width where a drag began, while it goes on.
        self.drag_from: int | None = None
        self.status_words = (
            f"Choose a folder, or {key_words(command(MAIL, 'find').key or '')}"
            " to find mail."
        )

    # ------------------------------------------------------------------------
    @property
    def opening(self) -> bool:
        """Whether a message is on its way to be opened."""
        return self.wait is not None and self.wait.call.method == "mail.view"

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with Horizontal(id="mail"):
            with Vertical(id="folder-pane"):
                yield FolderTree("Folders", id="tree")

            yield Divider(id="divider")
            # Not "+", which marks a closed folder.
            yield TreeStrip("›", id="tree-strip", markup=False)  # noqa: RUF001

            with Container(id="panes"):
                with Vertical(id="list-pane"):
                    # Each field's label stays beside it once it has a
                    # value (R20).
                    with Horizontal(id="search"):
                        yield Label("Folder")
                        yield SearchField(
                            placeholder="the one listed", id="folder"
                        )

                        for header in SEARCH_HEADERS:
                            yield Label(f"{header} has")
                            yield SearchField(id=f"search-{header.lower()}")

                    yield MessageList(
                        id="messages", cursor_type="row", zebra_stripes=True
                    )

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
        self.call_after_refresh(self.show_message)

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
        self.refresh_bindings()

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

        return super().check_action(action, parameters)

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
    def where_words(self) -> Text:
        """The status line's start: the folder by its full path, or the
        one the tree's cursor is on while the tree has the focus; the
        message by its place in the list, whether it is unread, and
        whether the raw source is shown (#584)."""
        if not self.query("#tree"):
            # Composing: the panes are not there yet.
            return Text("")

        tree = self.query_one("#tree", FolderTree)
        listed = str(self.listing.get("folder") or "")

        if self.focused is tree and tree.cursor_node is not None:
            folder = str(tree.cursor_node.data or "")

            return Text(
                one_line(folder) + ("  (open)" if folder == listed else "")
            )

        if not listed:
            return Text("")

        words = one_line(listed)
        messages = self.listing.get("messages", [])
        row = self.query_one("#messages", DataTable).cursor_row

        if messages and 0 <= row < len(messages):
            words += f"  {row + 1} of {len(messages)}"

            if render.read_mark(messages[row]) == "u":
                words += ", unread"

        if self.raw and self.message:
            words += ", raw source"

        return Text(words)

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
                    render.read_mark(item),
                    render.short_date(item.get("received"), now),
                    render.sender(item.get("from")),
                    one_line(str(item.get("subject") or "")),
                ),
            )
            for item in messages
        ]
        # An unread row is bold, so the letter is not its only mark.
        styles = [
            "bold" if render.read_mark(item) == "u" else ""
            for item in messages
        ]
        fill(table, self.HEADINGS, rows, self.WEIGHTS, self.CAPS, styles)

    # ------------------------------------------------------------------------
    def in_field(self) -> bool:
        return isinstance(self.focused, Input)

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        # While an answer is on its way, a key that asks again or opens
        # something would act on what is about to change (#401); Escape
        # stops the wait instead (#502).
        if action == "back" and self.drag_from is not None:
            return True

        if action in ("wider", "narrower", "usual_width"):
            return self.tree_shown

        if action in ("tree", "flip", "find", "find_moved"):
            return not self.opening

        if action in ("toggle_folder", "open_all", "close_all"):
            return self.folders_read

        if self.wait is not None:
            return False

        if action == "back":
            return self.in_field()

        if action in ("add_like", "source"):
            return bool(self.message)

        if action == "open":
            return bool(self.listing.get("messages"))

        if action == "open_folder":
            return self.folders_read

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action in ("wider", "narrower", "usual_width"):
            return "the folder tree is hidden; t shows it."

        if self.opening:
            return "waiting for the message; Esc stops it."

        if self.wait is not None:
            return "waiting for mailctl; Esc stops it."

        if action == "back":
            return "this is the first screen of Mail; 1 to 4 go to a section."

        if action in ("add_like", "source"):
            return "no message is open; Enter on one in the list opens it."

        if action == "open":
            return "the list is empty; choose a folder first."

        if action in ("open_folder", "toggle_folder", "open_all", "close_all"):
            return "the folders have not been read."

        return None

    # ------------------------------------------------------------------------
    def action_find(self) -> None:
        """The search fields, the cursor in the first header's: the folder
        is already the one listed, and a vim user types the pattern after
        / (#584)."""
        self.query_one("#search").add_class("shown")
        self.query_one(f"#search-{SEARCH_HEADERS[0].lower()}", Input).focus()

    # ------------------------------------------------------------------------
    def action_find_moved(self) -> None:
        self.show_status(
            f"Find is {key_words(command(MAIL, 'find').key or '')} now."
        )

    # ------------------------------------------------------------------------
    def action_search_again(self) -> None:
        if self.searched is not None:
            self.search(self.searched)

    # ------------------------------------------------------------------------
    def action_reload(self) -> None:
        """Read the folders again, then the listing shown."""
        self.read_folders(again=True)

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
        """Call off a drag of the divider; or leave the search field, the
        fields going when they are empty."""
        if self.drag_from is not None:
            self.cancel_drag()

            return

        if not self.in_field():
            return

        if not any(
            field.value for field in self.query("#search Input").results(Input)
        ):
            self.query_one("#search").remove_class("shown")

        self.query_one("#messages", DataTable).focus()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def action_open(self) -> None:
        self.query_one("#messages", DataTable).action_select_cursor()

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

    # ------------------------------------------------------------------------
    def read_again(self) -> object:
        if self.searched is None and not self.folders_read:
            self.read_folders()

        else:
            self.action_reload()

        return None

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="folders")
    async def read_folders(self, again: bool = False) -> None:
        """Read the account's folders into the tree, then list the default
        one's messages; ``again``, the listing shown read again."""
        try:
            listing = await self.ask(
                "folder.list", doing="Reading the folders"
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            # A first run says what settings are missing; that stays.
            if not self.mailctl.needs_settings:
                self.show_status(render.failure(exc))

            # Reload still reads the listing again: the folders failing
            # is no reason to keep a stale list (#584).
            if not again or isinstance(exc, ApiGone):
                return

        else:
            self.show_folders(listing if isinstance(listing, dict) else {})

        if again:
            params = dict(self.searched or {})

            # The search as it was asked; the folder the API named only
            # where it was asked without one.
            if "folder" not in params and (
                folder := self.listing.get("folder")
            ):
                params["folder"] = folder

            self.search(params)

        elif self.searched is None:
            self.search({})

    # ------------------------------------------------------------------------
    def show_folders(self, document: dict) -> None:
        """The folders as a tree, the inbox first; the folder listed is
        shown, and the folders open stay open for the run (#584)."""
        tree = self.query_one("#tree", FolderTree)
        tree.load(document, self.mailctl.open_folders)
        self.mark_folder(str(self.listing.get("folder") or ""))
        self.folders_read = True
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        """The folder the tree's cursor is on, by its full path, which the
        narrow tree may have cut."""
        event.stop()
        self.show_where()

    # ------------------------------------------------------------------------
    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        event.stop()
        self.show_where()

    # ------------------------------------------------------------------------
    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        event.stop()

        if event.node.data and self.wait is None:
            self.open_folder(str(event.node.data))

    # ------------------------------------------------------------------------
    def open_folder(self, folder: str) -> None:
        """List ``folder``'s messages, its newest first; a folder the server
        does not list holds folders, not mail, so it is opened or closed
        instead."""
        tree = self.query_one("#tree", FolderTree)
        found = tree.folders.get(folder)

        if found is not None and not found.listed:
            tree.set_open(folder, folder not in tree.open)
            self.show_status(
                f"{one_line(found.part)} holds folders, not mail."
            )

            return

        self.search({"folder": folder})

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()

        if self.wait is None:
            self.search(self.params())

    # ------------------------------------------------------------------------
    def params(self) -> dict:
        """A search by what the fields hold, of the folder typed, or else
        the one listed."""
        folder = self.query_one(
            "#folder", Input
        ).value.strip() or self.listing.get("folder")
        terms = [
            {"header": header, "value": value}
            for header in SEARCH_HEADERS
            if (
                value := self.query_one(
                    f"#search-{header.lower()}", Input
                ).value
            )
        ]
        params: dict = {}

        if folder:
            params["folder"] = folder

        if terms:
            params["filter"] = criteria_document(terms, "all", "contains")

        return params

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="search")
    async def search(self, params: dict) -> None:
        self.searched = params
        self.refresh_bindings()
        folder = params.get("folder")
        doing = (
            f"Searching {render.quoted(folder)}"
            if folder
            else "Searching the default folder"
        )

        try:
            listing = await self.ask("mail.search", params, doing=doing)

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(render.failure(exc))

            return

        self.show_listing(listing)

    # ------------------------------------------------------------------------
    def show_listing(self, listing: dict) -> None:
        """Lay out ``mail.search``'s document; the folder named is the one
        the API searched, which may be spelt otherwise than typed."""
        self.listing = listing
        messages = listing.get("messages", [])
        table = self.query_one("#messages", DataTable)
        table.move_cursor(row=0)
        self.lay_out()
        self.show_status(self.listing_words())
        self.show_where()
        self.mark_folder(str(listing.get("folder") or ""))
        self.refresh_bindings()

        if messages:
            table.focus()

    # ------------------------------------------------------------------------
    def mark_folder(self, folder: str) -> None:
        """Draw the folder listed bold, its parents open, and put the
        tree's cursor on it."""
        self.query_one("#tree", FolderTree).mark(folder)

    # ------------------------------------------------------------------------
    def listing_words(self) -> str:
        """The status line for the listing shown; an empty one names the
        next step (section 3.10)."""
        messages = self.listing.get("messages", [])
        folder = render.quoted(self.listing.get("folder", ""))

        find = key_words(command(MAIL, "find").key or "")

        if not messages and (self.searched or {}).get("filter"):
            return (
                f"Nothing in {folder} matches. {find} changes the criteria, "
                "or choose another folder."
            )

        if not messages:
            return f"{folder} is empty. Choose another folder in the tree."

        if self.listing.get("more"):
            return (
                f"The {len(messages)} newest message(s) in {folder}; there "
                "may be more."
            )

        return f"{len(messages)} message(s) in {folder}."

    # ------------------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()

        if event.row_key.value is not None and self.wait is None:
            self.opening_uid = int(event.row_key.value)
            self.view(self.opening_uid)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="view")
    async def view(self, uid: int) -> None:
        """Read one message from the folder the listing came from, pinned
        to the UIDVALIDITY the listing reported, so the API refuses it
        should the folder have been renumbered since."""
        folder = self.listing.get("folder")
        params: dict = {"uid": uid, "folder": folder}

        if self.listing.get("uidvalidity") is not None:
            params["uidvalidity"] = self.listing["uidvalidity"]

        try:
            document = await self.ask(
                "mail.view",
                params,
                doing=f"Opening the message in {render.quoted(folder)}",
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(render.failure(exc))

            return

        self.message = (
            document.get("message", {}) if isinstance(document, dict) else {}
        )
        self.source = None
        self.show_status(self.listing_words())
        self.show_message()
        self.show_where()
        self.refresh_bindings()

        if self.raw:
            self.read_source()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="source")
    async def read_source(self) -> None:
        """Read the open message's raw source, as the server has it."""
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
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(render.failure(exc, again="u"))

            return

        if message is self.message and isinstance(document, dict):
            self.source = document.get("source") or {}
            self.show_message()

    # ------------------------------------------------------------------------
    def show_message(self) -> None:
        """The message open, readable or as its source, in the reader."""
        headers = self.query_one("#headers", Static)
        body = self.query_one("#body", Static)
        headers.set_class(self.raw or not self.message, "-raw")
        body.set_class(self.raw and bool(self.message), "-raw")

        if not self.message:
            body.update(
                Text(
                    "Choose a message in the list and press Enter to read it "
                    "here."
                )
            )

        elif self.raw:
            body.update(Text(self.source_text()))

        else:
            headers.update(Text(self.headers()))
            body.update(Text(self.body()))

        self.query_one("#reader", ScrollableContainer).scroll_home(
            animate=False
        )
        self.show_where()

    # ------------------------------------------------------------------------
    def headers(self) -> str:
        """The headers the preferences name, then a blank line before
        the body; none named, and nothing at all."""
        width = self.query_one("#reader", ScrollableContainer).size.width
        words = render.header_block(
            self.message, self.mailctl.prefs.headers, max(20, width - 2)
        )

        return words + "\n" if words else ""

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
    def action_add_like(self) -> None:
        self.add_like()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="like")
    async def add_like(self) -> None:
        try:
            document, note = await like_filter(self, self.message)

        except Stopped:
            return

        self.show_status("")
        self.app.push_screen(AddScreen(document=document, note=note))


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
    """
    params: dict = {
        "folder": message.get("folder"),
        "like": {"uid": message.get("uid")},
        "build_filter": True,
    }

    if message.get("uidvalidity") is not None:
        params["like"]["uidvalidity"] = message["uidvalidity"]

    try:
        document = await screen.ask(
            "mail.search",
            params,
            doing="Reading what makes mail like this one",
        )

    except ApiError as exc:
        if predates_like(exc):
            return None, (
                "This mailctl cannot fill a filter in from a message yet, "
                "so the criteria are empty."
            )

        return None, render.failure(exc, again="a")

    except ApiGone as exc:
        return None, render.failure(exc)

    if not isinstance(document, dict) or not isinstance(
        document.get("criteria"), dict
    ):
        return None, "mailctl sent no filter for this message."

    return document, "Filled in from the message, as mailctl reads it."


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


class AddScreen(Framed):
    """The filter to add: its criteria, filled in from a message, and what
    it does, offering only the options the provider declares.

    Criteria the form has no field for are carried as the API sent them
    and shown, never dropped or re-worded.
    """

    SCREEN = ADD
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ADD)]

    # Below this width a label goes above its field, so nothing scrolls
    # sideways (R19).
    NARROW = 70

    DEFAULT_CSS = """
    AddScreen VerticalScroll {
        padding: 0 1;
    }
    AddScreen #add-title {
        text-style: bold;
    }
    AddScreen .row {
        height: auto;
    }
    AddScreen .row > Label {
        width: 14;
        padding: 0 1 0 0;
    }
    AddScreen .row > Input, AddScreen .row > Select, AddScreen #carried {
        width: 1fr;
    }
    AddScreen.-narrow .row {
        layout: vertical;
    }
    AddScreen.-narrow .row > Label {
        width: 100%;
    }
    AddScreen .note {
        color: $text-muted;
    }
    AddScreen .part {
        text-style: bold;
    }
    AddScreen Toggle {
        margin-left: 13;
    }
    AddScreen.-narrow Toggle {
        margin-left: 0;
    }
    AddScreen #add-actions {
        height: auto;
        border-top: solid $primary;
        padding: 0 1;
    }
    AddScreen #add-actions Button {
        margin-right: 2;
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

    # What the action row says until the filter is saved.
    NOT_SAVED = "Not saved yet."

    # ------------------------------------------------------------------------
    def __init__(self, document: dict | None, note: str):
        super().__init__()
        self.note = note
        self.version = (document or {}).get("version", FILTER_VERSION)
        given = dict((document or {}).get("criteria", {}))
        self.match = given.pop("match", "any")
        self.compare = given.pop("compare", "contains")
        self.fields, self.carried = split_terms(given.pop("terms", []))
        # Anything else the API put in the criteria goes back as it came.
        self.carried_rest = given

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with VerticalScroll():
            yield Static("Add a filter", id="add-title", markup=False)
            yield Static(Text(self.note), classes="note", markup=False)
            yield from row(
                "Name",
                FormField(placeholder="made from the criteria", id="name"),
            )
            yield Static("When", classes="part", markup=False)
            yield from row(
                "Match",
                Select(
                    [("any of these", "any"), ("all of these", "all")],
                    value=self.match
                    if self.match in ("any", "all")
                    else "any",
                    allow_blank=False,
                    id="match",
                ),
            )
            yield from row(
                "Each value",
                Select(
                    [
                        ("is contained in the header", "contains"),
                        ("is the whole header", "is"),
                        ("is a pattern the header matches", "matches"),
                    ],
                    value=self.compare
                    if self.compare in ("contains", "is", "matches")
                    else "contains",
                    allow_blank=False,
                    id="compare",
                ),
            )

            for header in FORM_HEADERS:
                yield from row(
                    header,
                    FormField(
                        value=self.fields.get(header, ""),
                        id=f"term-{header.lower()}",
                    ),
                )

            if self.carried or self.carried_rest:
                yield from row(
                    "Also, as sent",
                    Static(
                        Text(self.carried_words()), id="carried", markup=False
                    ),
                )

            yield Static("Then", classes="part", markup=False)
            yield from self.compose_actions()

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
        """Start where the user has something to give: the first criterion
        of an empty form, or what to do with mail like the message."""
        target = "#term-from" if not self.fields else "#move_to"
        found = self.query(target) or self.query("#name")
        found.first().focus(scroll_visible=False)
        self.narrow(self.size.width)

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.narrow(event.size.width)

    # ------------------------------------------------------------------------
    def narrow(self, width: int) -> None:
        """Labels above their fields below ``NARROW`` columns."""
        self.set_class(width < self.NARROW, "-narrow")

    # ------------------------------------------------------------------------
    def compose_actions(self) -> ComposeResult:
        """The options the provider declares, and no others."""
        if self.offers("move_to"):
            yield from row("Move it to", FormField(id="move_to"))

        for action in ("create_folder", "subscribe"):
            if self.offers(action):
                yield Toggle(
                    command(ADD, action).description,
                    value=action == "subscribe",
                    id=action,
                )

        for action in ("mark_read", "keep", "discard", "no_stop"):
            if self.offers(action):
                yield Toggle(command(ADD, action).description, id=action)

        if self.offers("placement"):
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
    def carried_words(self) -> str:
        return render.criteria(
            {
                **self.carried_rest,
                "match": self.match,
                "compare": self.compare,
                "terms": self.carried,
            }
        )

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_plan()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        self.clear_refusal()

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        self.clear_refusal()

    # ------------------------------------------------------------------------
    def on_checkbox_changed(self, event: Toggle.Changed) -> None:
        self.clear_refusal()

    # ------------------------------------------------------------------------
    def clear_refusal(self) -> None:
        """A refusal shown on the form goes as soon as any field changes,
        since it was about what the form held then (R16)."""
        self.say("")

    # ------------------------------------------------------------------------
    def say(self, refusal: str) -> None:
        """The action row's state: a refusal, or else not saved yet."""
        for widget in self.query("#add-status").results(Static):
            widget.update(Text(refusal or self.NOT_SAVED))
            widget.set_class(bool(refusal), "refused")

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()

        if event.button.id == "add-save":
            self.action_plan()

        else:
            self.action_back()

    # ------------------------------------------------------------------------
    def action_plan(self) -> None:
        self.plan()

    # ------------------------------------------------------------------------
    def value(self, selector: str) -> object:
        """A form control's value, or None where it is not on the form."""
        found = self.query(selector)

        if not found:
            return None

        widget = found.first()

        if isinstance(widget, Select):
            return None if widget.value is Select.NULL else widget.value

        return getattr(widget, "value", None)

    # ------------------------------------------------------------------------
    def params(self) -> dict:
        """``filter.add.plan``'s parameters, from the form as it stands.

        Only what the user gave is sent; the API supplies every default
        and refuses what it will not take.
        """
        terms = [
            {"header": header, "value": value}
            for header in FORM_HEADERS
            if (value := str(self.value(f"#term-{header.lower()}") or ""))
        ] + self.carried
        criteria = {
            **self.carried_rest,
            "match": self.value("#match"),
            "compare": self.value("#compare"),
            "terms": terms,
        }
        actions: dict = {}

        if move_to := str(self.value("#move_to") or "").strip():
            actions["move_to"] = move_to

        if self.value("#mark_read"):
            actions["mark_read"] = True

        if self.value("#keep"):
            actions["keep"] = True

        if self.value("#discard"):
            actions["discard"] = True

        if self.value("#no_stop"):
            actions["stop"] = False

        params: dict = {
            "filter": {"version": self.version, "criteria": criteria},
            "actions": actions,
        }

        if name := str(self.value("#name") or "").strip():
            params["name"] = name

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
    @work(exclusive=True, group="plan")
    async def plan(self) -> None:
        self.say("")

        try:
            reply = await self.ask(
                "filter.add.plan",
                self.params(),
                doing="Working out what would change",
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.say(render.failure(exc, again="Ctrl+S"))
            self.show_status("")

            return

        self.show_status("")
        self.app.push_screen(
            PlanScreen(
                str(reply.get("plan_id", "")), reply.get("document", {})
            )
        )


# ----------------------------------------------------------------------------
def row(label: str, widget) -> ComposeResult:
    """A form row: the label, then the field it names."""
    with Horizontal(classes="row"):
        yield Label(label)
        yield widget


# ----------------------------------------------------------------------------
def split_terms(terms: list) -> tuple[dict[str, str], list[dict]]:
    """A filter document's terms, split into the form's fields and the
    rest: the first term for each field's header goes in the field, and
    every other term, or one whose value would not show as it is, is
    carried unchanged."""
    fields: dict[str, str] = {}
    carried: list[dict] = []
    known = {header.lower(): header for header in FORM_HEADERS}

    for term in terms:
        header = known.get(str(term.get("header", "")).lower())
        value = term.get("value")

        if (
            header is None
            or header in fields
            or not isinstance(value, str)
            or one_line(value) != value
        ):
            carried.append(term)

        else:
            fields[header] = value

    return fields, carried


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
    something to check first. Once saved, the screen says so, naming the
    mail server; cancelling discards the plan with ``plan.discard``, so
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
    def __init__(self, plan_id: str, document: dict):
        super().__init__()
        self.plan_id = plan_id
        self.plan: dict = document.get("plan", {})
        self.state = self.WAITING
        self.steps: list[str] = []
        self.diff_shown = False

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with VerticalScroll():
            yield Static(Text(self.heading()), id="plan-title", markup=False)
            yield Static(Text(self.summary()), id="summary", markup=False)
            yield section("warnings", "\n".join(self.warnings()))
            yield Static(Text(self.note()), id="plan-note", markup=False)
            yield Static(Text(self.diff()), id="diff", markup=False)
            yield Static("", id="steps", markup=False)

        yield Static(Text(self.prompt()), id="plan-status", markup=False)

    # ------------------------------------------------------------------------
    def heading(self) -> str:
        if not self.plan.get("changes"):
            return "Nothing to save"

        return "Save this filter on the mail server?"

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
        if not self.plan.get("changes"):
            return []

        return render.plan_warnings(self.plan)

    # ------------------------------------------------------------------------
    def note(self) -> str:
        if not self.plan.get("changes"):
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

        if not self.plan.get("changes") or not isinstance(diff, dict):
            return "Nothing would change."

        note = (
            "The filter set on the server is laid out otherwise than "
            "mailctl lays it out, so saving re-indents all of it. Only the "
            "filter's own change is shown.\n\n"
            if diff.get("reformats")
            else ""
        )
        text = str(diff.get("text", ""))

        return note + (block(text) if text.strip() else "(no change)")

    # ------------------------------------------------------------------------
    def prompt(self) -> str:
        if not self.plan.get("changes"):
            return "Enter applies it to mail already here; Esc goes back."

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
    def wanted(self, action: str) -> bool:
        if action == "save":
            return self.state == self.WAITING and bool(
                self.plan.get("changes")
            )

        if action == "back":
            return self.state != self.SAVING

        if action == "done":
            return self.state in (self.SAVED, self.FAILED)

        if action == "diff":
            return bool(self.plan.get("changes"))

        return True

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Enter is Save on a plan with nothing to check, and Done once it
        # is saved; the one not in force is hidden, so Enter runs the other.
        if action == "save_now":
            return (
                self.state == self.WAITING
                and bool(self.plan.get("changes"))
                and not render.needs_care(self.plan)
            ) or False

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
            self.state == self.WAITING and not self.plan.get("changes")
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
    def action_save(self) -> None:
        self.set_state(self.SAVING, "Saving on the mail server ...")
        self.save()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="save")
    async def save(self) -> None:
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
                self.FAILED,
                f"Not saved. {render.failure(exc, again='y')}  Enter goes "
                "back to the form.",
            )
            self.show_status("")

            return

        finally:
            self.mailctl.event_sink = None

        self.show_status("")
        self.finished(result)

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
            "Saved on the mail server: filter "
            f"{render.quoted(self.plan.get('filter', ''))}."
        )
        self.mailctl.reload()
        self.set_state(self.SAVED, f"{first}{self.saved_prompt()}")
        self.to_top()

    # ------------------------------------------------------------------------
    def saved_prompt(self) -> str:
        return (
            "Enter applies it to mail already here; Esc is done, back to Mail."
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

        if action in ("save", "diff") and self.state == self.WAITING:
            return "nothing would change, so there is nothing to save."

        if action == "save":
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
