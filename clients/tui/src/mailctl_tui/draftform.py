"""A stored draft on the form, to go on writing it (#544 - drafts in the
TUI): opened as a reply is, from what ``mail.draft.show`` says of it, and
then a new message's form in all but the rows only a draft can have."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, ClassVar

from textual import work
from textual.app import ComposeResult
from textual.widgets import Static

from . import reply
from .client import ApiError, ApiGone
from .drafting import ORIGINAL_GONE, Stored
from .drafts import Both, Key, Memory, Tries
from .newmessage import MESSAGE, MessageFields, MessageScreen
from .render import quoted
from .reply import Sheet
from .replybox import ReplyText, Shutter
from .replyform import ANOTHER, Closed
from .replysend import ReviewScreen
from .text import one_line
from .wait import Stopped

__all__ = ["DraftScreen"]

FIXED = "(can't be changed here)"


class DraftFields(MessageFields, can_focus=False):
    """The rows of ``held``, a ``mail.draft.show``'s draft."""

    # ------------------------------------------------------------------------
    def __init__(self, given: dict, sender: str | None, held: dict):
        super().__init__(given, sender)
        self.held = held

    # ------------------------------------------------------------------------
    def compose_first(self) -> ComposeResult:
        yield Static("", id="draft-answers", classes="says", markup=False)

    # ------------------------------------------------------------------------
    def compose_about(self) -> ComposeResult:
        yield Static("", id="draft-bcc", classes="says", markup=False)
        yield Static("", id="draft-headers", classes="says", markup=False)
        yield from super().compose_about()

    # ------------------------------------------------------------------------
    def opening(self, name: str) -> str:
        if name in ("subject", "body"):
            return str(self.held.get(name) or "")

        return reply.first_to({"to": self.held.get(name)})


class DraftScreen(MessageScreen):
    """The draft ``key`` of Mail's list, sent from one of the addresses
    ``sending`` lists. ``memory`` is what is remembered of it."""

    KIND = MESSAGE
    OPENING = "the draft is still being opened."

    DEFAULT_CSS: ClassVar[str] = """
    DraftScreen #reply-opening {
        padding: 0;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, key: Key, sending: dict, memory: Memory | None):
        super().__init__(sending)
        self.key = key
        self.memory = memory or self.memory
        self.held: dict | None = None

    # ------------------------------------------------------------------------
    @property
    def past(self) -> Tries:
        answers = self.stored.answers if self.stored is not None else None

        if answers is None:
            return self.memory.tries

        return Both(self.memory.tries, self.mailctl.past_of(answers))

    # ------------------------------------------------------------------------
    def closed(self, words: str = "", answered: bool = False) -> Closed:
        # The message marked is not the one Mail has under its highlight.
        return super().closed(words)

    # ------------------------------------------------------------------------
    def show_tip_prompt(self) -> None:
        self.show_prompt("Ctrl+D saves this as a draft.")

    # ------------------------------------------------------------------------
    def compose_form(self) -> ComposeResult:
        yield Static(
            " Opening the draft ...", id="reply-opening", markup=False
        )

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        self.query_one(Shutter).shut()
        self.open_form()

    # ------------------------------------------------------------------------
    @property
    def half_made(self) -> bool:
        return self.held is not None and not self.filled

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="open")
    async def open_form(self) -> None:
        folder, validity, uid = self.key

        try:
            document = await self.ask(
                "mail.draft.show",
                {"uid": uid, "uidvalidity": validity},
                doing="Opening the draft",
                redo=self.begin,
            )

        except Stopped:
            # Left for another section, it opens on coming back.
            if not self.left:
                self.close(Closed())

            return

        except (ApiError, ApiGone) as exc:
            self.close(Closed(refusal=exc, opening=True))

            return

        held = document.get("draft") if isinstance(document, dict) else None
        held = held if isinstance(held, dict) else {}

        if held.get("folder") != folder:
            there = quoted(held.get("folder") or "")
            self.close(
                Closed(
                    elsewhere=f"mailctl keeps drafts in {there}, not in "
                    f"{quoted(folder)}. Open {there}, and press e there."
                )
            )

            return

        await self.fill(held)

    # ------------------------------------------------------------------------
    async def fill(self, held: dict) -> None:
        self.held = held
        sender = held.get("from")
        address = str((sender or {}).get("address") or "")
        listed = [str(each["address"]) for each in self.choices()]
        same = [
            each for each in listed if each.casefold() == address.casefold()
        ]
        chosen = same[0] if same else (ANOTHER if address else None)
        await self.query_one("#reply-opening").remove()
        await self.query_one("#reply-form").mount(
            DraftFields(self.given, chosen, held)
        )

        if chosen == ANOTHER:
            self.set_field("from-other", address)

        # As the form gives them back, which may not be as mailctl did.
        self.filled = True
        self.stored = Stored.read(self.key, held, self.fields())
        lost = held.get("lost")
        self.stored.lost = (
            lost if isinstance(lost, dict) and lost.get("any") else {}
        )
        self.checked(held, self.stored.fields)
        self.filled = False
        self.mailctl.drafts[self.key] = self.memory
        text = self.query_one(ReplyText)
        # The top of the form says what is wrong with the draft, so the form
        # opens there, though the focus may be further down.
        text.sight.on = False
        self.opened(text)

    # ------------------------------------------------------------------------
    def show_title(self) -> None:
        self.row("reply-title").update(self.titled("Draft"))
        self.show_earlier()
        stored = self.stored

        if stored is None:
            return

        sheet = Sheet(self.columns)

        if stored.in_reply_to:
            folder = one_line(str((stored.answers or {}).get("folder") or ""))
            sheet.words(
                "Answers",
                f"A message in {folder}. It will be marked answered."
                if stored.answers is not None
                else "The message can't be found, so none will be marked "
                "answered.",
            )

        self.put("draft-answers", sheet.text())
        self.put("draft-bcc", "\n".join(self.bcc_lines()))
        self.put("draft-headers", "\n".join(self.header_lines()))

    # ------------------------------------------------------------------------
    def draft_lines(self) -> list[str]:
        lines = super().draft_lines()

        return [ORIGINAL_GONE, *lines] if self.save_first else lines

    # ------------------------------------------------------------------------
    def bcc_lines(self) -> list[str]:
        assert self.stored is not None
        people = self.stored.bcc

        if not people:
            return []

        sheet = Sheet(self.columns)
        sheet.people("Bcc", people[: ReviewScreen.FOLD_AFTER])
        more = len(people) - ReviewScreen.FOLD_AFTER

        if more > 0:
            sheet.words("", f"and {more} more")

        return self.with_note(sheet)

    # ------------------------------------------------------------------------
    def header_lines(self) -> list[str]:
        assert self.stored is not None
        sheet = Sheet(self.columns)
        said = header_words(self.stored.headers)

        for number, words in enumerate(said):
            sheet.words("" if number else "Headers", words)

        return self.with_note(sheet) if self.stored.headers else []

    # ------------------------------------------------------------------------
    def with_note(self, sheet: Sheet) -> list[str]:
        """That it can't be changed, on the last line where that fits."""
        *lines, last = sheet.text().split("\n")

        if len(last) + len(FIXED) + 2 <= self.columns:
            return [*lines, f"{last}  {FIXED}"]

        return [*lines, last, f"         {FIXED}"]


# ----------------------------------------------------------------------------
def header_words(headers: list[Any]) -> Iterator[str]:
    for each in headers:
        if isinstance(each, dict):
            name = one_line(str(each.get("name") or ""))

            yield f"{name}: {one_line(str(each.get('value') or ''))}"
