"""Creating and renaming a folder from Mail's folder tree (#526): the popup
that names it, the question asked before it is done, and what the tip row
says after.

What a change does is mailctl's to say, never worked out here:
:class:`FolderChangeScreen` words the plan mailctl made.
"""

from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import Static

from . import tree
from .fit import cut_middle
from .matches import Choice
from .offer import (
    FOLDER_CHANGE,
    FOLDER_NAME,
    MAIL,
    bindings,
    command,
    enter_binding,
    key_words,
)
from .popup import Popup, alias_words, also
from .scroll import TextPane
from .subfolder import ParentFolder, SubfolderName, SubfolderScreen
from .text import in_quotes, one_line

__all__ = [
    "FolderChangeScreen",
    "FolderName",
    "FolderNameScreen",
    "created_words",
    "creation",
    "creation_for_mail",
    "failed_checks",
    "folder_name",
    "heading",
    "not_in_webmail",
    "renamed_words",
    "renaming",
    "webmail_words",
]

# How much of a folder's full name a question shows, and the widest a note
# on the tip row is.
# TODO: #601 - popup_folder_name (advanced): name shown
NAME_WIDTH = 48
# TODO: #601 - folder_note_width (advanced): note on the tip row
NOTE_WIDTH = 58

# How wide a popup is, where the terminal is wide enough (``Popup``).
# TODO: #601 - popup_width (advanced): a popup's width
BOX_WIDTH = 74

# The entry of "Put it under" that is no folder; no folder's name can hold
# a NUL.
TOP = "\x00 top"
TOP_WORDS = "Top level"


# ----------------------------------------------------------------------------
def heading(action: str) -> str:
    """The popups' heading for Mail's command ``action``."""
    return command(MAIL, action).description.rstrip(".")


# ----------------------------------------------------------------------------
def folder_name(name: object, width: int = NAME_WIDTH) -> str:
    """A folder's full name in double quotes, its middle cut to fit
    ``width``."""
    return in_quotes(cut_middle(one_line(str(name or "")), width))


# ############################################################################
# Naming
# ############################################################################


class FolderName(SubfolderName):
    """The folder's own name; its Enter shows what it would do."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(FOLDER_NAME, "submit")
    ]


class FolderNameScreen(SubfolderScreen):
    """A folder's place and name, for one to create, or for ``renaming``,
    the full name of the one to rename. ``parent`` empty is the top level.
    Dismissed with the whole name, or with None; nothing is changed by
    either."""

    SCREEN = FOLDER_NAME
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FOLDER_NAME)]
    USE = "Show what it does"
    NAME = FolderName

    # ------------------------------------------------------------------------
    def __init__(
        self,
        document: dict,
        parent: str = "",
        name: str = "",
        renaming: str = "",
    ):
        super().__init__(document, parent, name)
        self.heading = heading("rename_folder" if renaming else "new_folder")
        self.renaming = renaming
        # None where the account's settings and server give none.
        self.prefix = document.get("prefix")
        server, user = (
            [each for each in group if self.takes(each, document)]
            for group in self.parents
        )
        self.parents = server, user

    # ------------------------------------------------------------------------
    def takes(self, parent: str, document: dict) -> bool:
        """Whether the folder can go under ``parent``: not itself nor one
        inside it, nor the inbox where that is the top level."""
        if tree.kept_inside(document) and parent.casefold() == "inbox":
            return False

        inside = f"{self.renaming}{self.delimiter}"

        return not self.renaming or not (
            parent == self.renaming
            or (bool(self.delimiter) and parent.startswith(inside))
        )

    # ------------------------------------------------------------------------
    def entries(self) -> list[Choice]:
        return [(TOP, TOP_WORDS, ""), *super().entries()]

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        if self.renaming:
            yield Static(
                Text(f"Renaming {in_quotes(one_line(self.renaming))}."),
                id="folder-renaming",
                markup=False,
            )

        yield from super().compose_lines()

    # ------------------------------------------------------------------------
    def chosen(self) -> str:
        return self.parent_folder or TOP

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        field = self.query_one(self.NAME)
        field.cursor_position = len(self.own_name)

        return field

    # ------------------------------------------------------------------------
    @property
    def full_name_known(self) -> bool:
        """Whether :attr:`whole_name` is the name on the mail server: not
        at the top level of an account that gives no prefix."""
        return bool(self.parent_folder) or self.prefix is not None

    # ------------------------------------------------------------------------
    @property
    def whole_name(self) -> str:
        if self.parent_folder:
            return super().whole_name

        return f"{self.prefix or ''}{self.own_name.strip()}"

    # ------------------------------------------------------------------------
    def refusal(self) -> tuple[str, type[Widget]] | None:
        if self.holds_separator():
            return super().refusal()

        if not self.own_name.strip():
            return "Give the folder a name.", self.NAME

        whole = self.whole_name
        shown = in_quotes(one_line(whole))

        if whole == self.renaming:
            return f"{shown} is its name now.", self.NAME

        # Creating it is what lets it take mail (#711).
        if whole in self.only_folders and not self.renaming:
            return None

        if whole in self.listed:
            return (
                f"{shown} is already there. Choose another name.",
                self.NAME,
            )

        for name in self.listed:
            if name.casefold() == whole.casefold() and name != self.renaming:
                return (
                    f"{in_quotes(one_line(name))} is already there. A name "
                    "that differs only in capitals can't be used.",
                    self.NAME,
                )

        return None

    # ------------------------------------------------------------------------
    def said(self, refused: bool) -> tuple[str, bool]:
        if (refusal := self.refusal()) is not None:
            hint = (
                not self.own_name.strip() or self.whole_name == self.renaming
            )

            return refusal[0], refused or not hint

        if not self.full_name_known:
            return "The next step shows its full name.", False

        shown = in_quotes(one_line(self.whole_name))

        return f"{shown} will be its full name.", False

    # ------------------------------------------------------------------------
    def on_parent_folder_picked(self, event: ParentFolder.Picked) -> None:
        if event.folder == TOP:
            event.folder = ""

        super().on_parent_folder_picked(event)


# ############################################################################
# Asking
# ############################################################################


class FolderChangeScreen(Popup):
    """Asked before a folder's plan is carried out: ``what`` it does, a
    paragraph each, then the last line and the buttons, which stay in sight
    however long the paragraphs are; Up, Down, PgUp, PgDn, Home and End
    scroll those. Close, the button the focus starts on, changes nothing;
    ``y`` or the button, ``label``, carries it out. The last line says that
    ``y`` is to ``do_it`` and Close to ``leave`` it. Dismissed with
    ``carry_out`` or None."""

    SCREEN = FOLDER_CHANGE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(FOLDER_CHANGE)]

    DEFAULT_CSS = """
    FolderChangeScreen > Vertical > TextPane {
        height: auto;
    }
    FolderChangeScreen TextPane > Static {
        margin: 1 0 0 0;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        heading: str,
        what: list[str],
        label: str,
        do_it: str,
        leave: str = "change the name",
    ):
        key = key_words(str(command(FOLDER_CHANGE, "carry_out").key))
        super().__init__(
            heading,
            [(f"folder-{index}", words) for index, words in enumerate(what)],
            (("carry_out", f"{label}  {key}"),),
        )
        self.last = f"Press {key} to {do_it}, or Close to {leave}."

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with TextPane(can_focus=False):
            yield from super().compose_lines()

        yield Static(Text(self.last), id="folder-last", markup=False)

    # ------------------------------------------------------------------------
    def on_resize(self, _event: events.Resize) -> None:
        """Give the paragraphs what the border, the last line and the
        buttons leave, where they want more; the last line then says that
        they scroll."""
        box = self.query_one("FolderChangeScreen > Vertical", Vertical)
        pane = self.query_one(TextPane)
        last = self.query_one("#folder-last", Static)
        width = min(BOX_WIDTH, self.size.width) - box.gutter.width

        def rows(line: Static) -> int:
            """The rows ``line`` takes, with the blank one over it."""
            return 1 + line.get_content_height(self.size, self.size, width)

        last.update(Text(self.last))
        # The buttons are a row, with a blank one over it.
        room = self.size.height - box.gutter.height - 2
        wanted = sum(rows(each) for each in pane.query(Static).results())

        if wanted <= room - rows(last):
            pane.styles.height = "auto"

            return

        up, down = (
            key_words(str(command(FOLDER_CHANGE, f"words('{way}')").key))
            for way in ("scroll_up", "scroll_down")
        )
        last.update(Text(f"{up} and {down} scroll. {self.last}"))
        pane.styles.height = max(1, room - rows(last))

    # ------------------------------------------------------------------------
    def action_carry_out(self) -> None:
        self.dismiss("carry_out")


# ----------------------------------------------------------------------------
def moved_by_server(name: str, asked: str) -> list[str]:
    """That mailctl's plan is for ``name``, where the popup showed
    ``asked``; empty where they are one, or it showed none."""
    if not asked or asked == name:
        return []

    return [
        f"The mail server uses that name; you asked for {folder_name(asked)}."
    ]


# ----------------------------------------------------------------------------
def alias_paragraph(name: str, alias: object) -> list[str]:
    """What a folder called ``name`` may be taken for, unless the user's
    settings silence it (#616)."""
    if not isinstance(alias, dict) or not alias.get("notice"):
        return []

    what, reference = alias_words(cut_middle(name, NAME_WIDTH), alias)

    return [f"{what}\n{reference}"]


# ----------------------------------------------------------------------------
def listed(names: list[str]) -> str:
    """The names as a sentence lists them: A, B and C."""
    *before, last = names

    return f"{', '.join(before)} and {last}" if before else last


# ----------------------------------------------------------------------------
def also_made(plan: dict) -> list[str]:
    """The other folders a ``folder.create.plan`` makes, as a paragraph;
    empty for none."""
    missing = [folder_name(each) for each in plan.get("missing_parents") or []]

    if not missing:
        return []

    are = (
        "is not a folder of its own yet."
        if len(missing) == 1
        else "are not folders of their own yet."
    )

    return [f"This also makes {listed(missing)}, which {are}"]


# ----------------------------------------------------------------------------
def creation(plan: dict, asked: str, webmail: bool) -> FolderChangeScreen:
    """The question for a ``folder.create.plan`` of the folder the popup
    showed as ``asked``, empty where it could not; ``webmail``, whether the
    provider hides folders from it."""
    name = str((plan.get("folder") or {}).get("folder") or "")
    alias = alias_paragraph(name, plan.get("alias"))
    shows = " It will show in webmail too." if webmail else ""
    what = [f"Create {folder_name(name)}?{shows}"]
    what += moved_by_server(name, asked)

    return FolderChangeScreen(
        heading("new_folder"),
        [*what, *also_made(plan), *alias],
        "Create it anyway" if alias else "Create it",
        "create it",
    )


# ----------------------------------------------------------------------------
def creation_for_mail(
    plan: dict, heading: str, moves: bool
) -> FolderChangeScreen:
    """The question for a ``folder.create.plan`` of a folder that mail was
    to be moved to but that holds only folders, under the move's own
    ``heading``; ``moves``, whether a yes moves the mail as well (#711)."""
    name = str((plan.get("folder") or {}).get("folder") or "")
    label = "Create it and move" if moves else "Create it"

    return FolderChangeScreen(
        heading,
        [
            f"{folder_name(name)} holds only folders, so mail can't go there."
            "\nCreate it? The folders inside it stay as they are.",
            *also_made(plan),
            *alias_paragraph(name, plan.get("alias")),
        ],
        label,
        label.lower(),
        "move nothing",
    )


# ----------------------------------------------------------------------------
def changed_filters(plan: dict) -> list[str]:
    """The filters a rename changes, once each."""
    names = [
        str(item.get("filter") or "")
        for item in plan.get("filters") or []
        if isinstance(item, dict)
    ]

    return list(dict.fromkeys(names))


# ----------------------------------------------------------------------------
def renaming(plan: dict, asked: str) -> FolderChangeScreen:
    """The question for a ``folder.rename.plan``, ``asked`` as in
    :func:`creation`."""
    name = str(plan.get("new") or "")
    alias = alias_paragraph(name, plan.get("alias"))
    # The first is the folder itself.
    inside = len(plan.get("folders") or [None]) - 1
    moves = {
        0: ".",
        1: ", and the folder inside it moves with it.",
    }.get(inside, f", and the {inside} folders inside it move with it.")
    what = [
        f"Rename {folder_name(plan.get('old'))} to {folder_name(name)}? "
        f"Its mail stays in it{moves}",
        *moved_by_server(name, asked),
        *alias,
    ]
    place = "these folders" if inside else "this folder"
    use = "the new names" if inside else "its new name"
    filters = changed_filters(plan)

    if filters:
        puts = (
            f"1 filter puts mail in {place}"
            if len(filters) == 1
            else f"{len(filters)} filters put mail in {place}"
        )
        names = [
            f"  {cut_middle(one_line(each), NAME_WIDTH)}" for each in filters
        ]
        what += [
            "\n".join([f"{puts} and will use {use}:", *names]),
            "A backup of all the filters is kept first.",
            *also(plan),
        ]

    else:
        what.append(f"No filter in use puts mail in {place}.")

    return FolderChangeScreen(
        heading("rename_folder"),
        what,
        "Rename it anyway" if alias else "Rename it",
        "rename it",
    )


# ############################################################################
# What was done, for the tip row
# ############################################################################


# ----------------------------------------------------------------------------
def noted(before: str, name: str, after: str) -> str:
    """``name`` in quotes between the two, cut so the tip row holds it."""
    room = NOTE_WIDTH - len(before) - len(after) - 2

    return f"{before}{folder_name(name, room)}{after}"


# ----------------------------------------------------------------------------
def created_words(name: str, result: dict, webmail: bool) -> str:
    if webmail and result.get("subscribe_error"):
        key = key_words(str(command(MAIL, "screen.toggle_webmail").key))

        return f"Created, but not shown in webmail. {key} tries that again."

    return noted("Created ", name, ".")


# ----------------------------------------------------------------------------
def renamed_words(plan: dict) -> str:
    count = len(changed_filters(plan))

    if not count:
        return noted("Renamed to ", str(plan.get("new") or ""), ".")

    filters = "1 filter" if count == 1 else f"{count} filters"

    return f"Renamed; {filters} changed. A backup was kept."


# ----------------------------------------------------------------------------
def not_in_webmail(many: bool) -> str:
    """What follows the words of a move to a folder just created that
    webmail could not be made to show; shorter after ``many`` messages, to
    fit the tip row with their number (#711)."""
    return f"Webmail doesn't show {'it' if many else 'the folder'}."


# ----------------------------------------------------------------------------
def webmail_words(name: str, shown: bool, in_tree: bool) -> str:
    """What ``w`` did to the folder ``name``; ``in_tree``, whether the tree
    has the focus, so the key would undo it."""
    if not in_tree:
        word = "shown" if shown else "hidden"

        return noted("", name, f" is {word} in webmail.")

    key = key_words(str(command(MAIL, "screen.toggle_webmail").key))

    return (
        f"Shown in webmail. {key} hides it again."
        if shown
        else f"Hidden in webmail; mail still arrives. {key} shows it again."
    )


# ----------------------------------------------------------------------------
def failed_checks(result: dict) -> str:
    """What mailctl found wrong once a rename was made, in its own words, a
    line each."""
    lines = [str(each) for each in result.get("subscription_errors") or []]

    for check in result.get("checks") or []:
        if isinstance(check, dict) and not check.get("ok"):
            detail = check.get("detail")
            lines.append(
                f"This should be true but is not: {check.get('label')}"
                + (f" ({detail})" if detail else "")
            )

    return "\n".join(one_line(line) for line in lines)
