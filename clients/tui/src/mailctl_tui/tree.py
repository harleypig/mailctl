"""Mail's folder tree, and the line beside it that widens it (#584).

The folders are drawn one level of the tree at a time, each row its mark
and its name: ``+`` for a folder with folders in it, closed, ``-`` open,
and a space for one with none. A top-level folder's mark is in the
tree's first column, and each level down sets the mark in by one column
more, to the third. Textual's own nesting would cost two columns a level
(``Tree.guide_depth`` is held to 2 or more), so the tree is one flat list
of the rows shown, drawn again as a folder is opened or closed.

The inbox is first, whatever the sort says; the rest are sorted without
regard to case. On a server that keeps every folder inside the inbox, the
inbox's prefix is left out of what is shown, as webmail does.

Each row ends in how many messages the folder holds, where that row has
room for it beside the name: the whole number, or one from 1000 up
shortened, or none (#600). The count is the folder's own messages, never
those of the folders inside it; an empty folder, or one the server gave no
count for, shows none (#584).

The tree has no scroll bar, which would take two columns from every row:
the line beside it shows which of the folders are in view (#600).
"""

from dataclasses import dataclass, field
from typing import ClassVar

from rich.cells import cell_len
from rich.style import Style
from rich.text import Text
from textual import events
from textual.binding import BindingType
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from .fit import cut
from .frame import Gated
from .offer import MAIL, TREE, enter_binding, widget_bindings
from .text import one_line

__all__ = [
    "DEEPEST",
    "FOLDER_WIDTH",
    "NARROWEST",
    "PANES_KEEP",
    "WIDEST",
    "Divider",
    "Folder",
    "FolderTree",
    "folder_groups",
    "folders_of",
    "kept_inside",
    "mail_folders",
    "only_folders",
    "recounted",
    "widest",
]

# The folder column's width in characters, the divider aside: as it is
# at the start, at the least, and at the most. However wide it is set, the
# panes beside it keep this many columns.
# TODO: #601 - folder_width (simple): folder column; in tui.toml
FOLDER_WIDTH = 10
# TODO: #601 - folder_width_limits (advanced): least
NARROWEST = 6
# TODO: #601 - folder_width_limits (advanced): most
WIDEST = 40
# TODO: #601 - panes_width (advanced): least beside the tree
PANES_KEEP = 40

# The level from which a row is set in no further.
# TODO: #601 - folder_indent_levels (advanced): most levels set in
DEEPEST = 3

# The fewest columns a name longer than this keeps beside its whole count,
# and beside a shortened one; with less, the count gives way.
# TODO: #601 - folder_name_width (advanced): before counts give way
NAME_KEEPS = 5
# TODO: #601 - folder_name_least (advanced): before short counts give way
NAME_LEAST = 3


# ----------------------------------------------------------------------------
def widest(columns: int) -> int:
    """The widest the folder column may be in a terminal ``columns``
    wide: its own limit, or what leaves the panes and the divider their
    room, but never under the narrowest."""
    return max(NARROWEST, min(WIDEST, columns - 1 - PANES_KEEP))


@dataclass
class Folder:
    """A row the tree can show: the folder's full name, which is what is
    opened; the name shown; its level; its parent and its folders; and
    whether the server lists it as one that takes mail. One it does not
    holds folders, not mail: only folders inside it are listed, or it is
    ``parent_only`` (#711). How many messages it holds itself, where the
    server said; the ``role`` the server or a setting gives it, empty for
    none; and whether webmail hides it, which it never does the inbox or a
    folder that holds only folders (#526)."""

    name: str
    part: str
    depth: int
    parent: str | None
    listed: bool
    children: list[str] = field(default_factory=list)
    messages: int | None = None
    role: str = ""
    hidden: bool = False

    # ------------------------------------------------------------------------
    @property
    def inbox(self) -> bool:
        """IMAP's one name matched in any case (RFC 3501)."""
        return self.name.casefold() == "inbox"


# ----------------------------------------------------------------------------
def order(part: str, depth: int) -> tuple[int, str, str]:
    """Where a folder sorts among its siblings: the inbox first at the top
    level, IMAP's one name matched in any case (RFC 3501), then by name in
    any case, then by the exact name."""
    inbox = depth == 0 and part.casefold() == "inbox"

    return (0 if inbox else 1, part.casefold(), part)


# ----------------------------------------------------------------------------
def count(value: object) -> int | None:
    """A count as ``folder.list`` gave it; None where it gave none."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value

    return None


# ----------------------------------------------------------------------------
def short_count(messages: int) -> str:
    """A count in fewer columns, rounded down so that it never says more
    than there are; one under 1000 as it is (#600)."""
    if messages >= 1_000_000:
        return f"{messages // 1_000_000}m"

    if messages >= 1000:
        return f"{messages // 1000}k"

    return str(messages)


# ----------------------------------------------------------------------------
def kept_inside(document: dict) -> bool:
    """Whether the server of ``folder.list``'s ``document`` keeps every
    folder inside the inbox, so its top level is the inbox's."""
    delimiter = str(document.get("delimiter") or "")
    prefix = str(document.get("prefix") or "")

    return (
        bool(delimiter)
        and prefix.endswith(delimiter)
        and prefix[: -len(delimiter)].casefold() == "inbox"
    )


# ----------------------------------------------------------------------------
def only_folders(document: dict | None) -> frozenset[str]:
    """The folders ``folder.list``'s ``document`` lists that hold only
    other folders, so no mail can go there until they are created (#711)."""
    return frozenset(
        str(item["name"])
        for item in (document or {}).get("folders", [])
        if isinstance(item, dict)
        and item.get("name")
        and item.get("parent_only") is True
    )


# ----------------------------------------------------------------------------
def folders_of(document: dict) -> tuple[dict[str, Folder], list[str]]:
    """``folder.list``'s folders as the tree's rows, by full name, and the
    top level's names in order."""
    delimiter = str(document.get("delimiter") or "")
    prefix = str(document.get("prefix") or "")
    # Folders kept inside the inbox are shown at the top level.
    inside = kept_inside(document)
    items = {
        str(item.get("name")): item
        for item in document.get("folders", [])
        if isinstance(item, dict) and item.get("name")
    }
    names = list(items)
    marked = only_folders(document)
    found: dict[str, Folder] = {}

    for name in names:
        start = prefix if inside and name.startswith(prefix) else ""
        rest = name[len(start) :]
        parts = rest.split(delimiter) if delimiter else [rest]
        parent: str | None = None

        for depth, part in enumerate(parts):
            full = start + delimiter.join(parts[: depth + 1])
            listed = full == name and name not in marked

            if full in found:
                found[full].listed = found[full].listed or listed

            else:
                found[full] = Folder(full, part, depth, parent, listed)

                if parent is not None:
                    found[parent].children.append(full)

            parent = full

        folder = found[name]
        folder.messages = count(items[name].get("messages"))
        folder.role = str(items[name].get("role") or "")
        folder.hidden = (
            items[name].get("subscribed") is False
            and folder.listed
            and not folder.inbox
        )

    for folder in found.values():
        folder.children.sort(
            key=lambda name: order(found[name].part, found[name].depth)
        )

    top = sorted(
        (name for name, folder in found.items() if folder.parent is None),
        key=lambda name: order(found[name].part, 0),
    )

    return found, top


# ----------------------------------------------------------------------------
def folder_groups(document: dict) -> tuple[list[str], list[str]]:
    """Every folder ``folder.list`` lists, by its full name, in the two
    groups a drop-down shows: the server's own, which are the inbox and
    each folder with a ``role``, then the user's (#584).

    Each group is by name in any case, a folder's folders after it, the
    inbox first of all, and the server's own folders inside it right after
    it, before the rest of the server's. A folder with no role inside one
    of the server's is the user's."""
    delimiter = str(document.get("delimiter") or "")
    server: list[str] = []
    user: list[str] = []

    for item in document.get("folders", []):
        if not isinstance(item, dict) or not item.get("name"):
            continue

        name = str(item["name"])
        own = item.get("role") or name.casefold() == "inbox"
        (server if own else user).append(name)

    def place(name: str) -> tuple:
        parts = name.split(delimiter) if delimiter else [name]

        return [part.casefold() for part in parts], name

    def server_place(name: str) -> tuple:
        parts, _ = place(name)

        return parts[0] != "inbox", parts, name

    return sorted(server, key=server_place), sorted(user, key=place)


# ----------------------------------------------------------------------------
def mail_folders(document: dict) -> tuple[list[str], list[str]]:
    """:func:`folder_groups`, without the folders that hold only folders,
    which have no mail to find (#711)."""
    only = only_folders(document)
    server, user = folder_groups(document)

    return (
        [name for name in server if name not in only],
        [name for name in user if name not in only],
    )


# ----------------------------------------------------------------------------
def recounted(
    document: dict, folder: str, destination: str, count: int
) -> dict:
    """``folder.list``'s document with ``count`` messages gone from
    ``folder``, to ``destination`` where one is named. A folder the server
    gave no count for keeps none."""
    change = {destination: count, folder: -count}

    def counted(item: object) -> object:
        if not isinstance(item, dict) or item.get("name") not in change:
            return item

        held = item.get("messages")

        if not isinstance(held, int):
            return item

        return {**item, "messages": max(0, held + change[item["name"]])}

    return {
        **document,
        "folders": [counted(item) for item in document.get("folders", [])],
    }


class FolderTree(Tree[str]):
    """The account's folders: Enter on one lists its messages; Space, a
    click on its mark, ``+`` and ``-``, Right and Left (``l`` and ``h``)
    open and close one with folders in it. Opening a folder never opens or
    closes it. Which are open is told as it changes, to be remembered."""

    class Changed(Message):
        """A folder has been opened or closed."""

    OWN_KEYS = TREE
    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(MAIL, "select_cursor"),
        *widget_bindings(TREE),
    ]

    DEFAULT_CSS = """
    FolderTree {
        overflow-x: hidden;
        scrollbar-size-vertical: 0;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, *args, **kwargs) -> None:
        # Set first: Textual's own start measures the root's label.
        self.folders: dict[str, Folder] = {}
        self.top: list[str] = []
        # The folders open: the app's, so it outlasts this screen.
        self.open: set[str] = set()
        # The folder listed, drawn bold.
        self.listed = ""
        # Whether a folder hidden in webmail is marked: only where the
        # provider hides one (#526).
        self.marks_hidden = False
        super().__init__(*args, **kwargs)
        self.auto_expand = False
        self.show_root = False
        self.show_guides = False

    # ------------------------------------------------------------------------
    def load(self, document: dict, open_folders: set[str]) -> None:
        """Show ``folder.list``'s folders; of ``open_folders``, a folder
        that no longer has folders in it is forgotten."""
        self.folders, self.top = folders_of(document)
        open_folders.intersection_update(
            name for name, folder in self.folders.items() if folder.children
        )
        self.open = open_folders
        self.redraw()

    # ------------------------------------------------------------------------
    def reload(self, document: dict, open_folders: set[str]) -> None:
        """Show ``folder.list``'s folders, read by themselves: the user's
        place in the tree stays as it is, scroll included, and no folder is
        opened (#600). Where the highlighted folder is gone, the highlight
        goes to the folder it was in, or to the row that took its place."""
        before, rows = self.folders, self.rows()
        cursor = self.cursor_node.data if self.cursor_node else None
        top = round(self.scroll_y)
        self.folders, self.top = folders_of(document)
        open_folders.intersection_update(
            name for name, folder in self.folders.items() if folder.children
        )
        self.open = open_folders
        now = self.rows()

        if now == rows:
            for node in self.root.children:
                node.refresh()

            return

        def place_of(name: str) -> int:
            """The row now of ``name``, which was shown, or of the next one
            that still is; else the last."""
            left = [each for each in rows[rows.index(name) :] if each in now]

            return now.index(left[0]) if left else len(now) - 1

        self.draw_rows()
        # Off and on again: Textual sees no move to a new row on the same
        # line, and would keep the folder that was there.
        self.cursor_line = -1

        if not now:
            return

        if cursor in rows:
            above: str | None = cursor

            while above is not None and above not in now:
                above = before[above].parent

            self.cursor_line = now.index(above) if above else place_of(cursor)

        if 0 < top < len(rows):
            self.scroll_to(
                y=place_of(rows[top]),
                animate=False,
                immediate=True,
                force=True,
            )

    # ------------------------------------------------------------------------
    def role_inside(self, name: str) -> str:
        """The role of the first folder inside ``name`` with one; empty for
        none (#526)."""
        for child in self.folders[name].children:
            if role := self.folders[child].role or self.role_inside(child):
                return role

        return ""

    # ------------------------------------------------------------------------
    def rows(self) -> list[str]:
        """The folders shown, in order: each open one's folders under it."""
        shown: list[str] = []

        def add(names: list[str]) -> None:
            for name in names:
                shown.append(name)

                if name in self.open:
                    add(self.folders[name].children)

        add(self.top)

        return shown

    # ------------------------------------------------------------------------
    def shown_for(self, name: str) -> str:
        """``name``, or the nearest folder above it that is shown."""
        rows = set(self.rows())
        found: str | None = name

        while found is not None and found not in rows:
            found = (
                self.folders[found].parent if found in self.folders else None
            )

        return found or ""

    # ------------------------------------------------------------------------
    def redraw(self) -> None:
        """Draw the rows shown again, the cursor kept on its folder, or on
        the folder above it once that is closed."""
        cursor = self.cursor_node.data if self.cursor_node else None
        self.draw_rows()

        if cursor:
            self.point_at(self.shown_for(cursor))

    # ------------------------------------------------------------------------
    def draw_rows(self) -> None:
        self.clear()

        for name in self.rows():
            self.root.add_leaf(Text(self.folders[name].part), data=name)

        self.root.expand()
        # The rows' line numbers are worked out as the lines are read.
        _ = self.last_line

    # ------------------------------------------------------------------------
    def point_at(self, name: str) -> None:
        """Put the cursor on the row of ``name``, if it is shown."""
        for node in self.root.children:
            if node.data == name:
                self.move_cursor(node)

    # ------------------------------------------------------------------------
    def scroll_to_line(self, line: int, animate: bool = True) -> None:
        """Bring ``line`` into sight from where a scroll still moving will
        end: Textual asks whether it is in sight now, so Home pressed just
        after End left the cursor out of sight (#652)."""
        self.app.animator.force_stop_animation(self, "scroll_y")
        super().scroll_to_line(line, animate)

    # ------------------------------------------------------------------------
    def mark(
        self, folder: str, stay: bool = False, again: bool = False
    ) -> None:
        """``folder`` is the one listed: drawn bold, its parents opened so
        it is seen, and the cursor on it; or ``stay``, left where it
        is. Listed ``again``, a parent the user closed stays closed, and
        the cursor goes to it (#591)."""
        self.listed = folder
        opened = not again and self.open_above(folder)
        self.redraw()

        if not stay:
            self.point_at(self.shown_for(folder))

        if opened:
            self.post_message(self.Changed())

    # ------------------------------------------------------------------------
    def open_above(self, folder: str) -> bool:
        """Open every folder above ``folder``; whether any was closed."""
        parent = (
            self.folders[folder].parent if folder in self.folders else None
        )
        opened = False

        while parent is not None:
            opened = opened or parent not in self.open
            self.open.add(parent)
            parent = self.folders[parent].parent

        return opened

    # ------------------------------------------------------------------------
    def reveal(self, folder: str) -> None:
        """Put the cursor on ``folder``, the folders above it opened; where
        it is not there, leave the cursor alone (#526)."""
        if folder not in self.folders:
            return

        if self.open_above(folder):
            self.redraw()
            self.post_message(self.Changed())

        self.point_at(folder)

    # ------------------------------------------------------------------------
    def in_view(self) -> tuple[int, int, int]:
        """The first row in view, how many are, and how many there are."""
        return (
            self.scroll_offset.y,
            self.scrollable_content_region.height,
            self.virtual_size.height,
        )

    # ------------------------------------------------------------------------
    def more_than_fits(self) -> bool:
        _, height, rows = self.in_view()

        return rows > height

    # ------------------------------------------------------------------------
    def wheel(self, turns: int) -> None:
        """Scroll as the wheel does over the folders; down where ``turns``
        is above 0."""
        self.scroll_to(
            y=self.scroll_target_y + turns * self.app.scroll_sensitivity_y,
            animate=False,
            immediate=True,
        )

    # ------------------------------------------------------------------------
    def room(self) -> int:
        """The columns a row has."""
        return self.scrollable_content_region.width

    # ------------------------------------------------------------------------
    def name_of(self, folder: Folder) -> tuple[str, str]:
        """The folder's name as its row shows it, uncut, and what ends it:
        ``/`` for one that holds only folders, cut or not (#711)."""
        hidden = "~" if folder.hidden and self.marks_hidden else ""

        return (
            hidden + one_line(folder.part),
            "" if folder.listed else "/",
        )

    # ------------------------------------------------------------------------
    def count_shown(self, folder: Folder) -> str:
        """The count the folder's row has room for at the column's width
        now: whole, shortened, or none (#600)."""
        if not folder.messages:
            return ""

        name = cell_len("".join(self.name_of(folder)))
        room = self.room() - min(folder.depth, DEEPEST) - 1

        for words, keeps in (
            (str(folder.messages), NAME_KEEPS),
            (short_count(folder.messages), NAME_LEAST),
        ):
            if min(name, keeps) + 1 + len(words) <= room:
                return words

        return ""

    # ------------------------------------------------------------------------
    def shows_whole(self, name: str) -> bool:
        """Whether the row of ``name`` is shown, with its whole count."""
        folder = self.folders.get(name)

        return (
            folder is not None
            and name in self.rows()
            and self.count_shown(folder) == str(folder.messages)
        )

    # ------------------------------------------------------------------------
    def render_label(
        self, node: TreeNode[str], base_style: Style, style: Style
    ) -> Text:
        """The row: its mark in the column left of its name, the name cut
        to the room the tree has now, and its count at the right edge."""
        folder = self.folders.get(node.data or "")

        if folder is None:
            return super().render_label(node, base_style, style)

        indent = " " * min(folder.depth, DEEPEST)
        mark = " "

        if folder.children:
            mark = "-" if folder.name in self.open else "+"

        count = self.count_shown(folder)
        taken = len(count) + 1 if count else 0
        room = max(1, self.room() - len(indent) - 1 - taken)
        name, ending = self.name_of(folder)
        name = cut(name, room - len(ending)) + ending
        label = Text(indent + mark + name)

        if count:
            label.append(" " * (room - cell_len(name)) + " " + count)

        # The folder listed, or the row it is hidden under, is bold.
        if self.listed and folder.name == self.shown_for(self.listed):
            label.stylize("bold")

        label.stylize(style)

        return label

    # ------------------------------------------------------------------------
    def set_open(self, name: str, wanted: bool) -> None:
        if wanted:
            self.open.add(name)

        else:
            self.open.discard(name)

        self.redraw()
        self.post_message(self.Changed())

    # ------------------------------------------------------------------------
    def set_all(self, wanted: bool) -> None:
        """Every folder with folders in it opened, or closed."""
        self.open.clear()

        if wanted:
            self.open.update(
                name
                for name, folder in self.folders.items()
                if folder.children
            )

        self.redraw()
        self.post_message(self.Changed())

    # ------------------------------------------------------------------------
    def at_cursor(self) -> Folder | None:
        node = self.cursor_node

        return self.folders.get(node.data or "") if node else None

    # ------------------------------------------------------------------------
    def say(self, words: str) -> None:
        """Say so on the screen's status line."""
        show = getattr(self.screen, "show_status", None)

        if show is not None:
            show(words)

    # ------------------------------------------------------------------------
    def action_toggle_folder(self) -> None:
        folder = self.at_cursor()

        if folder is None:
            return

        if not folder.children:
            self.say(f"{one_line(folder.part)} has no folders inside it.")

            return

        self.set_open(folder.name, folder.name not in self.open)

    # ------------------------------------------------------------------------
    def action_unfold(self) -> None:
        folder = self.at_cursor()

        if folder is not None and folder.children:
            self.set_open(folder.name, True)

    # ------------------------------------------------------------------------
    def action_fold(self) -> None:
        folder = self.at_cursor()

        if folder is not None and folder.children:
            self.set_open(folder.name, False)

    # ------------------------------------------------------------------------
    def action_unfold_or_down(self) -> None:
        """Open a closed folder; in an open one, go to its first folder."""
        folder = self.at_cursor()

        if folder is None or not folder.children:
            return

        if folder.name in self.open:
            self.point_at(folder.children[0])

        else:
            self.set_open(folder.name, True)

    # ------------------------------------------------------------------------
    def action_fold_or_up(self) -> None:
        """Close an open folder; otherwise go to the folder above."""
        folder = self.at_cursor()

        if folder is None:
            return

        if folder.name in self.open:
            self.set_open(folder.name, False)

        elif folder.parent is not None:
            self.point_at(folder.parent)

    # ------------------------------------------------------------------------
    def action_toggle_node(self) -> None:
        # Textual's own Space; the tree's nodes are all leaves to it.
        self.action_toggle_folder()

    # ------------------------------------------------------------------------
    async def _on_click(self, event: events.Click) -> None:
        """A click on a folder's mark opens or closes it, and moves
        neither the cursor nor the listing; a click on a name is Textual's
        own, which opens the folder."""
        line = event.style.meta.get("line")
        node = self.get_node_at_line(line) if isinstance(line, int) else None
        folder = self.folders.get(node.data or "") if node else None

        # TODO: #601 - double_click_time (advanced): Textual's own 0.5 s
        if event.chain >= 2:
            # A double click does no more than its first click did, unless
            # the double_click_folder setting says to open or close a
            # folder of mail that holds folders (#584).
            event.prevent_default()
            screen = self.screen

            if (
                folder is not None
                and folder.children
                and folder.listed
                and event.x + self.scroll_x != min(folder.depth, DEEPEST)
                and isinstance(screen, Gated)
                and screen.mailctl.prefs.double_click_folder
            ):
                self.set_open(folder.name, folder.name not in self.open)

            return

        if folder is None or not folder.children:
            return

        if event.x + self.scroll_x == min(folder.depth, DEEPEST):
            # Textual's own handler, on the class above, is not run.
            event.prevent_default()
            self.set_open(folder.name, folder.name not in self.open)


# ----------------------------------------------------------------------------
def mark_place(first: int, height: int, rows: int) -> tuple[int, int]:
    """Where the mark for the rows in view starts on a line ``height``
    rows long, and how long it is, ``first`` being the first in view of
    ``rows``. It touches an end of the line only where the first or the
    last row is in view."""
    size = max(1, height * height // rows)
    free, hidden = height - size, rows - height

    if first <= 0:
        return 0, size

    if first >= hidden:
        return free, size

    start = max(1, min(round(free * first / hidden), free - 1))

    return min(start, free), size


class Divider(Widget):
    """The line right of the folder tree, which a drag widens or narrows
    the tree by, and a double click puts back to its usual width. Where
    not every folder fits, a mark on it shows which are in view, and the
    wheel over it scrolls them (#600). Heavy while the pointer is on it or
    it is being dragged."""

    # A press on it must not start a text selection.
    ALLOW_SELECT = False

    DEFAULT_CSS = """
    Divider {
        width: 1;
        height: 1fr;
        color: $border-blurred;
        pointer: ew-resize;
    }
    """

    class Drag(Message):
        """The divider is being dragged: ``x`` is the pointer's column on
        the screen, ``None`` once the button is let go; ``start`` on the
        press. ``sideways``, whether the pointer has left the column it
        was pressed in, and so may be setting the width."""

        def __init__(
            self, x: int | None, start: bool = False, sideways: bool = False
        ) -> None:
            super().__init__()
            self.x = x
            self.start = start
            self.sideways = sideways

    class Reset(Message):
        """A double click: the usual width."""

    # ------------------------------------------------------------------------
    def __init__(self, folders: FolderTree, **kwargs) -> None:
        super().__init__(**kwargs)
        self.folders = folders
        self.hot = False
        self.dragging = False
        self.pressed_at = 0
        self.sideways = False

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        for changes in ("scroll_y", "virtual_size"):
            self.watch(self.folders, changes, self.redraw, init=False)

    # ------------------------------------------------------------------------
    def redraw(self) -> None:
        self.refresh()

    # ------------------------------------------------------------------------
    def render(self) -> Text:
        heavy = self.hot or self.dragging
        line, mark = ("┃", "█") if heavy else ("│", "▐")
        start, size = 0, 0

        if self.folders.more_than_fits():
            start, size = mark_place(*self.folders.in_view())

        return Text(
            "\n".join(
                mark if start <= row < start + size else line
                for row in range(self.size.height)
            )
        )

    # ------------------------------------------------------------------------
    def on_enter(self, event: events.Enter) -> None:
        self.hot = True
        self.refresh()

    # ------------------------------------------------------------------------
    def on_leave(self, event: events.Leave) -> None:
        self.hot = False
        self.refresh()

    # ------------------------------------------------------------------------
    def on_mouse_down(self, event: events.MouseDown) -> None:
        event.stop()
        self.capture_mouse()
        self.dragging = True
        self.pressed_at = event.screen_x
        self.sideways = False
        self.refresh()
        self.post_message(self.Drag(event.screen_x, start=True))

    # ------------------------------------------------------------------------
    def on_mouse_move(self, event: events.MouseMove) -> None:
        # Keyed on the press seen, never on the move's button: a terminal
        # reports the button held, Textual's Pilot reports none.
        if self.dragging:
            event.stop()

            if event.screen_x != self.pressed_at:
                self.sideways = True

            if self.sideways:
                self.post_message(self.Drag(event.screen_x, sideways=True))

    # ------------------------------------------------------------------------
    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self.dragging:
            event.stop()
            self.end()
            self.post_message(self.Drag(None, sideways=self.sideways))

    # ------------------------------------------------------------------------
    def on_mouse_release(self, event: events.MouseRelease) -> None:
        # A popup opened meanwhile takes the mouse, so no button let go is
        # ever seen here: the drag ends as if it were let go now (#705). The
        # last drag's own release can come after the next press: the line
        # then has the mouse, and the new drag goes on.
        if self.dragging and self.app.mouse_captured is not self:
            self.end()
            self.post_message(self.Drag(None, sideways=self.sideways))

    # ------------------------------------------------------------------------
    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        self.turn_wheel(event, 1)

    # ------------------------------------------------------------------------
    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        self.turn_wheel(event, -1)

    # ------------------------------------------------------------------------
    def turn_wheel(self, event: events.MouseEvent, turns: int) -> None:
        event.stop()

        # With either held, the wheel scrolls sideways, as Textual has it.
        if not (event.ctrl or event.shift):
            self.folders.wheel(turns)

    # ------------------------------------------------------------------------
    def on_click(self, event: events.Click) -> None:
        event.stop()

        # TODO: #601 - double_click_time (advanced): Textual's own 0.5 s
        if event.chain >= 2:
            self.post_message(self.Reset())

    # ------------------------------------------------------------------------
    def end(self) -> None:
        """The drag is over, let go or called off."""
        if self.dragging:
            self.dragging = False
            self.release_mouse()
            self.refresh()
