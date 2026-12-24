"""The tips the row over the status line turns through while nothing new
has happened (#584).

A tip names its keys from :data:`.offer.COMMANDS`, so a key that moves is
never named wrong, and one whose command the provider does not offer is
not shown. One tip at a time, whole: a tip wider than the row is skipped,
never cut and never joined to another. A screen may have tips of its own,
shown ahead of these while it is (:func:`own`).
"""

from dataclasses import dataclass

from rich.cells import cell_len

from .offer import (
    ANYWHERE,
    COMMANDS,
    FILTERS,
    MAIL,
    command,
    key_words,
    offered,
)

__all__ = ["FILTERS_TIPS", "TIPS", "TIP_SECONDS", "Tip", "fits", "own"]

# How long a notification stays, how long the row is then blank, and how
# long each tip shows.
TIP_SECONDS = 15.0


@dataclass(frozen=True)
class Tip:
    """A tip's words, a ``{}`` for each key, and the commands, by screen
    and action, whose keys those are."""

    words: str
    keys: tuple[tuple[str, str], ...] = ()

    # ------------------------------------------------------------------------
    def text(self) -> str:
        return self.words.format(
            *(key_words(command(*key).key or "") for key in self.keys)
        )

    # ------------------------------------------------------------------------
    def applies(
        self, capabilities: dict, filters_read: bool, showing: str = ""
    ) -> bool:
        """Whether every command it names is offered, and none has a key
        that is another command's on the screen ``showing`` (#521); one
        about Filters waits until the filters have been read."""
        for screen, action in self.keys:
            named = command(screen, action)

            if not offered(named, capabilities):
                return False

            if screen not in (ANYWHERE, showing) and any(
                item.screen == showing and item.key == named.key
                for item in COMMANDS
            ):
                return False

            if screen == FILTERS and not filters_read:
                return False

        return True


# In the order they are shown.
TIPS: tuple[Tip, ...] = (
    Tip(
        "Tip: {} opens the menus; Left and Right move from one to the next.",
        ((ANYWHERE, "menu"),),
    ),
    Tip(
        "Tip: {} lists every command and finds one as you type.",
        ((ANYWHERE, "command_palette"),),
    ),
    Tip("Tip: {} shows every key this screen offers.", ((ANYWHERE, "keys"),)),
    Tip(
        "Tip: {} finds mail by any header or by its text; {} searches again.",
        ((MAIL, "find"), (MAIL, "search_again")),
    ),
    Tip("Tip: Space opens or closes a folder in the tree; + and - do too."),
    Tip(
        "Tip: In the folder tree, {} makes a folder; {} renames it.",
        ((MAIL, "screen.new_folder"), (MAIL, "screen.rename_folder")),
    ),
    Tip(
        "Tip: ~ marks a folder hidden in webmail; {} shows it there.",
        ((MAIL, "screen.toggle_webmail"),),
    ),
    Tip(
        "Tip: Drag the line right of the folders to widen them, or press {} "
        "and {}.",
        ((MAIL, "narrower"), (MAIL, "wider")),
    ),
    Tip(
        "Tip: {} hides the folder tree and shows it again.",
        ((MAIL, "tree"),),
    ),
    Tip("Tip: Tab moves between the folders, the list and the message."),
    Tip(
        "Tip: {} and {} move down and up a list, as the arrow keys do.",
        ((MAIL, "cursor_down"), (MAIL, "cursor_up")),
    ),
    Tip("Tip: Down on the last message listed looks for more."),
    Tip(
        "Tip: {} puts the message beside the list instead of under it.",
        ((MAIL, "flip"),),
    ),
    Tip(
        "Tip: {} shows the message's raw source; {} again shows it readable.",
        ((MAIL, "source"), (MAIL, "source")),
    ),
    Tip(
        "Tip: {} shows every header of the message, and its UID.",
        ((MAIL, "screen.every_header"),),
    ),
    Tip(
        "Tip: {} starts a filter from the message you are reading.",
        ((MAIL, "add_like"),),
    ),
    Tip(
        "Tip: {} deletes the message; {} moves it to another folder.",
        ((MAIL, "delete"), (MAIL, "move_message")),
    ),
    Tip(
        "Tip: {} moves all listed, or all that match; it asks first.",
        ((MAIL, "move_listed"),),
    ),
    Tip(
        "Tip: {} deletes every message listed, as a search's; it asks first.",
        ((MAIL, "delete_listed"),),
    ),
    Tip(
        "Tip: In Filters, {} applies a filter to mail already in a folder.",
        ((FILTERS, "apply"),),
    ),
    Tip("Tip: Esc goes back, or stops what mailctl is waiting on."),
    Tip("Tip: 1, 2 and 3 go to Mail, Filters and Account."),
    Tip("Tip: Help, Check the connection: do both servers answer?"),
    Tip(
        "Tip: View, then Save settings to file, keeps today's choices for "
        "good."
    ),
)


# Filters' own: what its heading said before (#584, the operator's fifth
# note).
FILTERS_TIPS: tuple[Tip, ...] = (
    Tip("Tip: The mail server tries the filters from the top down."),
    Tip(
        "Tip: A filter marked stop keeps the mail it takes from the filters "
        "below it."
    ),
    Tip(
        "Tip: {} shows the filter's raw source; {} again shows it readable.",
        ((FILTERS, "source"), (FILTERS, "source")),
    ),
    Tip(
        "Tip: Drag the line under the filters to move it, or press {} and {}.",
        ((FILTERS, "shorter"), (FILTERS, "taller")),
    ),
)


# ----------------------------------------------------------------------------
def own(screen: object) -> tuple[Tip, ...]:
    """The tips ``screen`` has of its own, as its ``TIPS``; none where it
    has none."""
    return getattr(screen, "TIPS", ())


# ----------------------------------------------------------------------------
def fits(words: str, columns: int) -> bool:
    """Whether ``words`` fit whole in the row of a terminal ``columns``
    wide, its padding aside."""
    return cell_len(words) <= columns - 2
