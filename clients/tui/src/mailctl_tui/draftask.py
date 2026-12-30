"""The questions asked of a draft, and of what would be lost without one
(#544 - drafts in the TUI)."""

from __future__ import annotations

import time
from typing import ClassVar

from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.widgets import Static

from .drafts import holds, short
from .fit import cut_middle
from .offer import (
    DRAFT_DELETE,
    DRAFT_SENT,
    DRAFT_TOO,
    KEEP,
    WITHOUT,
    bindings,
)
from .popup import AROUND, Popup
from .reply import addresses, listed
from .scroll import ScrollPane
from .text import one_line

__all__ = [
    "DeleteDraftScreen",
    "DeleteTooScreen",
    "KeepScreen",
    "Question",
    "SentAlreadyScreen",
    "WithoutScreen",
]

# How long a question takes no key once it is up: Escape and then a letter,
# in quick keys, is a habit from other programs.
# TODO: #601 - question_rest (advanced): seconds
QUESTION_REST = 0.5

# Told apart from another time.monotonic so that tests can move it.
clock = time.monotonic

UNMARKED = "It is not marked as a draft, so it may be a message you received."


class Question(Popup):
    """A popup that takes no key for its first half second; or, where it
    can open under somebody typing, none but Escape until it has stood a
    second without one (``rest``). Its words
    scroll where they are too long, so the buttons are always seen."""

    DEFAULT_CSS = """
    Question > Vertical {
        width: auto;
        min-width: 40;
        max-width: 74;
    }
    Question ScrollPane {
        height: auto;
        width: 100%;
    }
    Question ScrollPane > Static {
        margin: 1 0 0 0;
    }
    Question > Vertical > Horizontal {
        width: auto;
        max-width: 100%;
    }
    Question.-stacked > Vertical > Horizontal {
        layout: vertical;
    }
    """

    # Whether it takes no key at first.
    RESTS = True

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with ScrollPane(can_focus=False):
            yield from super().compose_lines()

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()
        self.opened_at = clock()

    # ------------------------------------------------------------------------
    @property
    def resting(self) -> bool:
        """Whether it still takes no key."""
        if self.rest is not None:
            return not self.rest.over

        return self.RESTS and (
            clock() - getattr(self, "opened_at", clock()) < QUESTION_REST
        )

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        """The words scroll by keys too, with the focus on a button."""
        lines = {"up": -1, "down": 1, "pageup": -5, "pagedown": 5}

        if event.key in lines:
            event.stop()
            self.query_one(ScrollPane).scroll_relative(
                y=lines[event.key], animate=False
            )

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        labels = [self.CLOSE, *(label for _, label in self.buttons)]
        # A button is 16 wide at least, with a blank column after it.
        needed = sum(max(16, len(each) + 4) + 1 for each in labels)
        stacked = min(74, event.size.width) - 6 < needed
        self.set_class(stacked, "-stacked")
        rows = AROUND - 1 + (len(labels) if stacked else 1)
        self.query_one(ScrollPane).styles.max_height = max(
            1, event.size.height - rows
        )


class KeepScreen(Question):
    """Asked before what was written is let go of: ``s`` saves it as a
    draft, ``d`` discards it. ``saves`` is false where mailctl is too old
    to save one."""

    SCREEN = KEEP
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(KEEP)]
    CLOSE = "Keep writing  Esc"

    # ------------------------------------------------------------------------
    def __init__(self, heading: str, lost: str, saves: bool = True):
        self.saves = saves
        super().__init__(
            heading,
            [("discard-lost", lost)],
            (
                *((("save", "Save as a draft  s"),) if saves else ()),
                ("discard", "Discard  d"),
            ),
        )

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "save" and not self.saves:
            return False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def action_save(self) -> None:
        self.dismiss("save")

    # ------------------------------------------------------------------------
    def action_discard(self) -> None:
        self.dismiss("discard")


class ForGood(Question):
    """One that a capital ``Y`` alone answers yes: words, not a button, so
    that neither Enter nor the mouse can."""

    # ------------------------------------------------------------------------
    def action_delete(self) -> None:
        self.dismiss("delete")

    # ------------------------------------------------------------------------
    def action_not_that(self) -> None:
        for line in self.query("#draft-keys").results(Static):
            line.update("y: a capital Y deletes the draft for good.")


class DeleteTooScreen(ForGood):
    """After ``d`` where a draft is stored: whether that goes too."""

    SCREEN = DRAFT_TOO
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DRAFT_TOO)]
    CLOSE = "Keep writing  Esc"

    # ------------------------------------------------------------------------
    def __init__(self, since: str, folder: str, marked: bool = True):
        """``since`` is when it was last saved, empty for one opened and
        not saved."""
        when = since or "you opened it"
        lines = [
            (
                "draft-lost",
                f"Your changes since {when} will be lost. The draft can stay "
                f"in {folder}.",
            ),
            ("draft-keys", "Capital Y deletes it for good."),
        ]

        if not marked:
            lines.append(("draft-unmarked", UNMARKED))

        super().__init__(
            "Delete the draft too?",
            lines,
            (("keep", "Keep the saved draft  k"),),
        )

    # ------------------------------------------------------------------------
    def action_keep(self) -> None:
        self.dismiss("keep")


class DeleteDraftScreen(ForGood):
    """Asked before ``draft``, as a discard's plan has it, is deleted."""

    SCREEN = DRAFT_DELETE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DRAFT_DELETE)]

    # ------------------------------------------------------------------------
    def __init__(self, draft: dict, changed: bool = False):
        to = [one_line(each) for each in addresses(draft.get("to"))]
        more = f" and {len(to) - 1} more" if len(to) > 1 else ""
        subject = one_line(str(draft.get("subject") or ""))
        about = (
            f"To:      {cut_middle(to[0], 27 - len(more)) if to else 'Nobody'}"
            f"{more}\nSubject: {cut_middle(subject, 27) or 'None'}"
        )
        lines = [("draft-about", about)]
        lost = draft.get("lost")
        held = [
            each
            for each in holds(lost if isinstance(lost, dict) else {})
            if each != "formatting"
        ]

        if held:
            lines.append(("draft-holds", f"It holds {listed(held)}."))

        if draft.get("marked_as_draft") is False:
            lines.append(("draft-unmarked", UNMARKED))

        if changed:
            lines.append(
                ("draft-lost", "What you wrote since it was saved is lost.")
            )

        lines.append(
            (
                "draft-keys",
                "It cannot be brought back. Capital Y deletes it for good.",
            )
        )
        super().__init__("Delete this draft for good?", lines)


class WithoutScreen(Question):
    """Before the first save that leaves out what ``lost`` names."""

    SCREEN = WITHOUT
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(WITHOUT)]
    CLOSE = "Keep writing  Esc"

    # ------------------------------------------------------------------------
    def __init__(self, lost: dict, folder: str):
        lines = [
            (
                "without-what",
                f"The new draft will not hold {listed(holds(lost))}.",
            ),
            (
                "without-stays",
                f"The earlier draft has that, and stays in {short(folder)}.",
            ),
        ]

        if lost.get("unreadable"):
            lines.append(
                (
                    "without-reach",
                    "To write to that address, type it on the form.",
                )
            )

        super().__init__(
            "Save without this?", lines, (("without", "Save without it  y"),)
        )

    # ------------------------------------------------------------------------
    def action_without(self) -> None:
        self.dismiss("without")


class SentAlreadyScreen(Question):
    """mailctl found the draft among the sent mail, and sent nothing. It
    asks nothing, so it takes a key at once."""

    RESTS = False

    # As wide as it is drawn, so that it is whole at 60x20.
    DEFAULT_CSS = """
    SentAlreadyScreen > Vertical {
        width: 58;
        max-width: 100%;
    }
    """

    SCREEN = DRAFT_SENT
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DRAFT_SENT)]

    # ------------------------------------------------------------------------
    def __init__(self, folder: object, uid: object):
        super().__init__(
            "Already sent",
            [
                (
                    "sent-already",
                    "This draft seems to have been sent already: a message "
                    f"in '{short(folder or 'Sent')}' is this one, perhaps "
                    f"with an earlier text. Its UID is {uid}; h in Mail "
                    "shows a message's UID.\nNothing was sent now.",
                ),
                (
                    "sent-compare",
                    "Compare the two. If the message is what you wanted, "
                    "delete the draft: D in the list. To send a changed "
                    "text, copy it into a new message.",
                ),
            ],
        )
