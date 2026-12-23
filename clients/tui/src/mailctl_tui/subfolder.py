"""The popup that names a new folder inside one the account has (#634),
opened by the filter form's ``New subfolder...``. The mail server's own
separator joins the two, so nobody has to know or type it.
"""

from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Input, Static
from textual.widgets._select import SelectOverlay

from .matches import FolderGroups, ListSelect, grouped, row, row_css
from .offer import SUBFOLDER, bindings, enter_binding, key_words
from .popup import Popup
from .text import one_line
from .tree import folder_groups, folders_of

__all__ = [
    "ParentFolder",
    "SubfolderName",
    "SubfolderScreen",
    "parent_for",
    "parents",
]


# ----------------------------------------------------------------------------
def parents(document: dict) -> FolderGroups:
    """The folders of ``folder.list``'s ``document`` a new one can go
    under, grouped as the form's list is: every one listed, and every one
    that is only part of a longer name."""
    found, _top = folders_of(document)
    implied = [
        {"name": name} for name, folder in found.items() if not folder.listed
    ]

    return folder_groups(
        {**document, "folders": [*document.get("folders", []), *implied]}
    )


# ----------------------------------------------------------------------------
def parent_for(document: dict, chosen: str) -> str:
    """The parent to offer where ``chosen`` is the form's folder: itself
    where it holds folders or is at the top level as the tree shows it,
    else the one it is in; empty for no folder."""
    found, _top = folders_of(document)

    if chosen not in found:
        return ""

    folder = found[chosen]

    return chosen if folder.children else folder.parent or chosen


class SubfolderName(Input):
    """The new folder's own name; its Enter puts it in the form."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(SUBFOLDER, "submit")
    ]


class ParentFolder(ListSelect):
    """The folder the new one goes under."""

    PROMPT = "choose a folder"
    NAME_WIDTH = 40

    # The list is wider than the field: moved left, it ends inside the
    # popup's border rather than past it.
    DEFAULT_CSS = """
    ParentFolder > SelectOverlay {
        offset-x: -5;
    }
    """

    class Picked(Message):
        """``folder`` was chosen from the list, whether or not it already
        was: ``Select.Changed`` is not sent for the one that was."""

        # --------------------------------------------------------------------
        def __init__(self, folder: str):
            super().__init__()
            self.folder = folder

    # ------------------------------------------------------------------------
    def on_select_overlay_update_selection(
        self, event: SelectOverlay.UpdateSelection
    ) -> None:
        self.post_message(self.Picked(self.entries[event.option_index][0]))


class SubfolderScreen(Popup):
    """A folder of ``document``, ``folder.list``'s, ``parent`` where it is
    not empty, then the new folder's own ``name``. Dismissed with the
    whole name, which may be a folder already there, or with None;
    :attr:`parent_folder` and :attr:`own_name` hold what was given."""

    SCREEN = SUBFOLDER
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(SUBFOLDER)]

    DEFAULT_CSS = (
        row_css("SubfolderScreen")
        + """
    /* Room for the longest message, so typing moves nothing. */
    SubfolderScreen #subfolder-says {
        min-height: 2;
    }
    /* Bold too: the terminal theme's warning has no colour of its own. */
    SubfolderScreen #subfolder-says.-warning {
        color: $warning;
        text-style: bold;
    }
    """
    )

    # ------------------------------------------------------------------------
    def __init__(self, document: dict, parent: str = "", name: str = ""):
        super().__init__(
            "New subfolder",
            [],
            (("use", f"Use this folder  {key_words('enter')}"),),
        )
        self.parents = parents(document)
        self.listed = [
            name for group in folder_groups(document) for name in group
        ]
        self.delimiter = str(document.get("delimiter") or "")
        self.parent_folder = parent
        self.own_name = name

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        yield from row(
            "Put it under",
            ParentFolder(
                grouped(self.parents),
                self.parent_folder or None,
                id="subfolder-parent",
            ),
        )
        yield from row(
            "Its name",
            SubfolderName(self.own_name, id="subfolder-name"),
        )
        yield Static(id="subfolder-says", markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()
        self.say()

        if not self.parent_folder:
            select = self.query_one(ParentFolder)
            self.call_after_refresh(select.action_show_overlay)

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        return self.query_one(
            SubfolderName if self.parent_folder else ParentFolder
        )

    # ------------------------------------------------------------------------
    @property
    def whole_name(self) -> str:
        return f"{self.parent_folder}{self.delimiter}{self.own_name.strip()}"

    # ------------------------------------------------------------------------
    def holds_separator(self) -> bool:
        """mailctl reads ``/`` as a separator on every server, beside the
        server's own."""
        return self.delimiter in self.own_name or "/" in self.own_name

    # ------------------------------------------------------------------------
    def refusal(self) -> tuple[str, type[Widget]] | None:
        """Why the folder cannot be used as it stands, and the field to go
        to; None where it can."""
        if self.holds_separator():
            words = (
                'The name can\'t contain "/": it separates one folder from '
                "the next."
                if self.delimiter == "/"
                else f'The name can\'t contain "{self.delimiter}" or "/": '
                "they separate one folder from the next."
            )

            return words, SubfolderName

        if not self.parent_folder:
            return "Choose the folder to put it under.", ParentFolder

        if not self.own_name.strip():
            return "Give the new folder a name.", SubfolderName

        return None

    # ------------------------------------------------------------------------
    def say(self, refused: bool = False) -> None:
        """What using the folder would do, or why it cannot be used: a
        plain hint for what is only not given yet, until it is
        ``refused``."""
        whole = self.whole_name
        alike = [
            name for name in self.listed if name.casefold() == whole.casefold()
        ]
        warning = False

        if (refusal := self.refusal()) is not None:
            words = refusal[0]
            warning = refused or self.holds_separator()

        elif whole in alike:
            words = (
                f'"{one_line(whole)}" is already there. The filter will '
                "use it."
            )

        elif alike:
            words = (
                f'"{one_line(alike[0])}" is already there. Capitals count, '
                "so the name you typed makes a second folder."
            )
            warning = True

        else:
            words = f'"{one_line(whole)}": created when the filter is saved.'

        says = self.query_one("#subfolder-says", Static)
        says.update(Text(words))
        says.set_class(warning, "-warning")

    # ------------------------------------------------------------------------
    def on_parent_folder_picked(self, event: ParentFolder.Picked) -> None:
        event.stop()
        self.parent_folder = event.folder
        self.say()
        self.query_one(SubfolderName).focus()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.own_name = event.value
        self.say()

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.use()

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        if ident == "use":
            self.use()

        else:
            self.dismiss(None)

    # ------------------------------------------------------------------------
    def use(self) -> None:
        """Close with the whole name; or say why not, and go to the field
        at fault."""
        if (refusal := self.refusal()) is not None:
            self.say(refused=True)
            self.query_one(refusal[1]).focus()

            return

        self.dismiss(self.whole_name)
