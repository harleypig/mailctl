"""The form a reply is written on (#540 - reply in the TUI).

It opens over Mail at once, asks mailctl how the reply begins, and fills
itself in from the answer. Ctrl+S asks mailctl for the plan, which the
review shows (:mod:`.replysend`); nothing is sent from here. What the
fields mean, and what is said of them, is :mod:`.reply`'s.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Input, Select, Static, TextArea
from textual.widgets.input import Selection

from . import editor, reply, retry
from .client import ApiError, ApiGone
from .frame import Framed
from .matches import OVERLAY_WIDTH, ListSelect, go_to
from .offer import DISCARD, REPLY, bindings, enter_binding, key_words
from .popup import Popup
from .render import error_code, fold
from .reply import Caution, Copies, Draft, Outcome, Sheet
from .replybox import InSight, ReplyText, Shutter
from .replysend import Left, ReviewScreen
from .scroll import ScrollPane
from .text import one_line
from .themes import Toggle
from .wait import Stopped, Wait

__all__ = ["Closed", "DiscardScreen", "ReplyScreen"]

# The value of the From list's last entry, which no address is.
ANOTHER = "\x00 another"

CORRECT_IT = "it, or take it out"

# Under a field that mailctl refused, by the field.
FIELDS = ("from", "to", "cc")

NOTHING_WRITTEN = "nothing is written yet."

# The codes of a refusal that no second try can change: the message answered
# is not there any more.
GONE = ("uidvalidity_changed", "no_such_message")


@dataclass(frozen=True)
class Closed:
    """What Mail is told as the form closes: why mailctl would not start
    the reply; or whether the original is now marked answered, and what an
    outcome left to say."""

    refusal: ApiError | ApiGone | None = None
    answered: bool = False
    words: str = ""


class DiscardScreen(Popup):
    """Asked before what was written is thrown away: ``y`` alone does."""

    SCREEN = DISCARD
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(DISCARD)]
    CLOSE = "Keep writing  Esc"

    # ------------------------------------------------------------------------
    def __init__(
        self, tried: Outcome | None = None, maybe: bool = False
    ) -> None:
        """``tried``, what became of the last try from the form; ``maybe``,
        whether one to this message may have been sent."""
        lost = "What you wrote is not kept anywhere."

        if tried is not None:
            lost = (
                "A reply may have been sent. This text may be the only "
                "record of it."
                if maybe
                else "Your reply was not sent. Its text is lost if you "
                "discard it."
            )

        super().__init__(
            "Discard this reply?",
            [("discard-lost", lost)],
            (("discard", "Discard  y"),),
        )

    # ------------------------------------------------------------------------
    def action_discard(self) -> None:
        self.dismiss("discard")


class ReplyField(Input):
    """An address field: Enter goes to the next part of the form."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(REPLY, "submit")]

    # ------------------------------------------------------------------------
    def __init__(self, **kwargs):
        super().__init__(select_on_focus=False, **kwargs)


class FromSelect(ListSelect):
    """The addresses to send from, each with whose it is beside it."""

    PROMPT = "Choose an address"
    UNFOUND = "No address here has that in it."
    NAME_WIDTH = 34

    # ------------------------------------------------------------------------
    def width_beside(self, beside: str) -> int:
        # One too long for its column keeps the row to itself.
        return self.NAME_WIDTH if beside else OVERLAY_WIDTH - 5


class ToAll(Toggle):
    """The "Reply to all" box. What ticking it brings is said above it, and
    must not push it off the screen."""

    # ------------------------------------------------------------------------
    def __init__(self, **kwargs):
        super().__init__("Reply to all", **kwargs)
        self.sight = InSight(self)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.sight.begin()

    # ------------------------------------------------------------------------
    def on_focus(self) -> None:
        self.sight.keep()


class ReplyFields(ScrollPane, can_focus=False):
    """The form's rows, made once mailctl has said how the reply begins."""

    # ------------------------------------------------------------------------
    def __init__(self, given: dict, sender: str | None, to_all: bool):
        super().__init__(id="reply-fields")
        self.given = given
        self.sender = sender
        self.to_all = to_all

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        given = self.given
        yield Static("", id="reply-title", markup=False)
        yield Static("", id="reply-earlier", markup=False)

        with Horizontal(classes="field"):
            yield Static("From", classes="label", markup=False)
            yield FromSelect(self.choices(), self.sender, id="from")

        with Horizontal(classes="field", id="other-row"):
            yield Static("", classes="label", markup=False)
            yield ReplyField(
                placeholder="the address to send from", id="from-other"
            )

        yield Static("", id="from-says", classes="says", markup=False)

        for ident, label in (("to", "To"), ("cc", "Cc")):
            with Horizontal(classes="field"):
                yield Static(label, classes="label", markup=False)
                yield ReplyField(
                    value=reply.first_to(given) if ident == "to" else "",
                    id=ident,
                )
                yield Static(
                    "", id=f"{ident}-count", classes="count", markup=False
                )

            yield Static("", id=f"{ident}-says", classes="says", markup=False)

        yield Static("", id="reply-subject", markup=False)
        yield ToAll(value=self.to_all, id="to-all")
        yield ReplyText(reply.quoted_original(given.get("quote")), id="text")

    # ------------------------------------------------------------------------
    def choices(self) -> list[tuple[str, str, str]]:
        listed = []

        for each in from_choices(self.given):
            address = str(each.get("address") or "")
            words = one_line(address)
            beside = ""

            if each.get("own"):
                beside = "your mailbox's own"

            elif each.get("header"):
                beside = f"sent to it ({one_line(str(each['header']))})"

            if len(words) >= FromSelect.NAME_WIDTH:
                beside = ""

            listed.append((address, words, beside))

        return [*listed, (ANOTHER, "Another address...", "")]


# ----------------------------------------------------------------------------
def from_choices(given: dict) -> list[dict]:
    """The addresses mailctl offers to send from, each once."""
    choices = given.get("from_choices")
    found: dict[str, dict] = {}

    for each in choices if isinstance(choices, list) else []:
        if isinstance(each, dict) and each.get("address"):
            found.setdefault(str(each["address"]), each)

    return list(found.values())


class ReplyScreen(Framed):
    """A reply to the message ``key``, as (folder, UIDVALIDITY, UID)."""

    SCREEN = REPLY
    SECTION = "mail"
    SERVER = retry.MAIL
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(REPLY)]

    DEFAULT_CSS = """
    ReplyScreen #reply-form {
        height: 1fr;
    }
    ReplyScreen #reply-fields {
        height: 1fr;
        padding: 0 1;
    }
    ReplyScreen #reply-title {
        text-style: bold;
    }
    ReplyScreen .field {
        height: 1;
    }
    ReplyScreen .label {
        width: 9;
    }
    ReplyScreen .field > Input, ReplyScreen .field > Select {
        width: 1fr;
    }
    ReplyScreen .count {
        width: auto;
        padding: 0 0 0 1;
        color: $text-muted;
    }
    ReplyScreen #reply-gone {
        padding: 0 1;
    }
    ReplyScreen .says, ReplyScreen #reply-earlier, ReplyScreen #reply-gone {
        display: none;
    }
    ReplyScreen .says.-shown, ReplyScreen #reply-earlier.-shown,
    ReplyScreen #reply-gone.-shown {
        display: block;
    }
    ReplyScreen #other-row {
        display: none;
    }
    ReplyScreen #other-row.-shown {
        display: block;
    }
    ReplyScreen #to-all {
        padding: 0 0 0 9;
    }
    ReplyScreen #reply-actions {
        height: auto;
        border-top: solid $primary;
        padding: 0 1;
    }
    /* Compact, a button is one row; Textual's ansi themes give a disabled
       or a pressed one a border all the same. */
    ReplyScreen #reply-actions Button {
        margin-right: 2;
        border: none !important;
    }
    ReplyScreen #reply-actions .-not-now {
        text-style: dim;
    }
    ReplyScreen #reply-actions .-not-now:focus {
        text-style: dim reverse;
    }
    ReplyScreen #reply-fields:disabled, ReplyScreen #reply-actions:disabled {
        opacity: 100%;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self,
        key: tuple[str, int, int],
        to_all: bool = False,
        sender: str | None = None,
    ):
        """``sender``, the address to reply from where it is not to be the
        mailbox's own."""
        super().__init__()
        self.key = key
        self.to_all = to_all
        self.asked_sender = sender
        # What mail.reply.start said; None until it has.
        self.given: dict | None = None
        # Whether every row is there to be read: they come one by one, and a
        # key or the menu bar can ask for one meanwhile.
        self.filled = False
        self.opened_text = ""
        self.copies = Copies({})
        self.refused: dict[str, str] = {}
        # What became of the last try from here, which quitting tells of.
        self.tried: Outcome | None = None
        # How the screen closes once it is the one in front again, with
        # every row there.
        self.closing: Closed | None = None
        self.planning = False
        # Whether the message answered is known to be gone, so that nothing
        # written here can be sent.
        self.gone = False

    # ------------------------------------------------------------------------
    @property
    def past(self) -> reply.Past:
        """What became of earlier replies to this message."""
        return self.mailctl.replies.setdefault(self.key, reply.Past())

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Shutter("escape", id="shutter")

        with Vertical(id="reply-form"):
            # Over the rows, not among them, so that it never scrolls away.
            yield Static("", id="reply-gone", markup=False)
            yield Static(
                " Opening the reply ...", id="reply-opening", markup=False
            )

        with Horizontal(id="reply-actions", disabled=True):
            yield Button(
                f"Review  {key_words('ctrl+s')}", id="review", compact=True
            )
            yield Button(
                f"Cancel  {key_words('escape')}", id="cancel", compact=True
            )

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.query_one(Shutter).shut()
        self.begin()

    # ------------------------------------------------------------------------
    def takes_text(self) -> bool:
        """Whether a plain key is typed into the form: while it opens too,
        where it is dropped."""
        return super().takes_text() or isinstance(self.focused, Shutter)

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        """Ask how the reply begins; again, on coming back to a form that
        was left while it opened."""
        self.open_form()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="open")
    async def open_form(self) -> None:
        folder, validity, uid = self.key

        try:
            document = await self.ask(
                "mail.reply.start",
                {"uid": uid, "folder": folder, "uidvalidity": validity},
                doing="Opening the reply",
                redo=self.begin,
            )

        except Stopped:
            # Left for another section, it opens on coming back.
            if not self.left:
                self.close(Closed())

            return

        except (ApiError, ApiGone) as exc:
            self.close(Closed(refusal=exc))

            return

        given = document.get("reply") if isinstance(document, dict) else None
        await self.fill(given if isinstance(given, dict) else {})

    # ------------------------------------------------------------------------
    async def fill(self, given: dict) -> None:
        """The form, from what mailctl said of the reply."""
        self.given = given
        self.copies = Copies(given)
        choices = [str(each["address"]) for each in from_choices(given)]
        own = [
            str(each["address"])
            for each in from_choices(given)
            if each.get("own")
        ]
        sender = own[0] if own else None

        if self.asked_sender in choices:
            sender = self.asked_sender

        await self.query_one("#reply-opening").remove()
        await self.query_one("#reply-form").mount(
            ReplyFields(given, sender, self.to_all)
        )
        text = self.query_one(ReplyText)
        # As the box gives it back, which may not be as mailctl gave it.
        self.opened_text = text.written
        self.filled = True
        self.query_one("#reply-actions").disabled = False

        if self.closing is not None:
            self.close(self.closing)

            return

        self.show_tip_prompt()
        self.refill()
        self.show_all()

        if sender is None:
            start: Widget = self.query_one("#from")

        elif not reply.addresses(given.get("to")):
            start = self.query_one("#to")

        else:
            start = text

        start.focus(scroll_visible=False)
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    @property
    def half_made(self) -> bool:
        """Whether the rows are being put in."""
        return self.given is not None and not self.filled

    # ------------------------------------------------------------------------
    def show_tip_prompt(self) -> None:
        has_editor = bool(editor.command())
        key = key_words("ctrl+e")
        self.show_prompt(
            (f"{key} opens your own editor. " if has_editor else "")
            + "F10 opens the menu."
        )

    # ------------------------------------------------------------------------
    def close(self, closed: Closed) -> None:
        """Back to the message; once whatever is over the form has gone, and
        never while its rows are being put in, which fails on a screen that
        is gone."""
        self.past.unsent = False

        if self.is_active and not self.half_made:
            self.dismiss(closed)

        else:
            self.closing = closed

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        if (
            self.closing is not None
            and self.app.screen is self
            and not self.half_made
        ):
            self.dismiss(self.closing)

            return

        super().on_screen_resume()

        for kind in (ReplyText, ToAll):
            for part in self.query(kind).results(kind):
                part.sight.keep()

    # ########################################################################
    # What the form holds
    # ########################################################################

    # ------------------------------------------------------------------------
    def value(self, ident: str) -> str:
        return self.query_one(f"#{ident}", Input).value

    # ------------------------------------------------------------------------
    @property
    def written(self) -> str:
        """The text as it would go; empty while the form opens."""
        for box in self.query(ReplyText).results(ReplyText):
            return box.written

        return ""

    # ------------------------------------------------------------------------
    @property
    def ticked(self) -> bool:
        return self.query_one("#to-all", Toggle).value

    # ------------------------------------------------------------------------
    @property
    def sender(self) -> str:
        """The address the reply is from; empty while there is none."""
        chosen = self.query_one("#from", FromSelect).value

        if chosen is Select.NULL:
            return ""

        if chosen == ANOTHER:
            return self.value("from-other").strip()

        return str(chosen)

    # ------------------------------------------------------------------------
    @property
    def to_changed(self) -> bool:
        # Never by its pieces: the sender chose what the form put there.
        return reply.tidied(self.value("to")) != reply.tidied(
            reply.first_to(self.given or {})
        )

    # ------------------------------------------------------------------------
    def text_changed(self) -> bool:
        return not reply.same_text(self.written, self.opened_text)

    # ------------------------------------------------------------------------
    def changed(self) -> bool:
        """Whether closing would lose something the user wrote."""
        if not self.filled:
            return False

        return (
            self.text_changed()
            or (
                self.to_changed
                and reply.typed_in(self.value("to"), self.copies.asked_for)
            )
            or reply.typed_in(self.value("cc"), self.copies.placed)
        )

    # ########################################################################
    # What it shows of that
    # ########################################################################

    # ------------------------------------------------------------------------
    @property
    def columns(self) -> int:
        # The body's padding, and the scroll bar's.
        return max(20, self.size.width - 4)

    # ------------------------------------------------------------------------
    def show_all(self) -> None:
        if not self.filled:
            return

        self.show_title()
        self.show_from()
        self.show_people()

    # ------------------------------------------------------------------------
    def put(self, ident: str, words: str) -> None:
        """``words`` in the row ``ident``, which is there only for them."""
        widget = self.query_one(f"#{ident}", Static)
        widget.update(Text(words))
        widget.set_class(bool(words), "-shown")

    # ------------------------------------------------------------------------
    def show_title(self) -> None:
        given = self.given or {}
        authors = given.get("author")
        lines = [
            line
            for each in (authors if isinstance(authors, list) else [])
            for line in reply.who(each, self.columns - 9)
        ]
        first, *rest = lines or ["a message whose writer can't be read"]
        self.query_one("#reply-title", Static).update(
            Text("\n".join([f"Reply to {first}", *(f"  {x}" for x in rest)]))
        )
        sheet = Sheet(self.columns)

        if self.gone:
            sheet.warn(self.gone_words())

        self.put("reply-gone", sheet.text())
        sheet = Sheet(self.columns)

        for words in reply.earlier_words(self.past):
            sheet.warn(words)

        if self.past.unsent:
            sheet.say("The last try was not sent.")

        self.put("reply-earlier", sheet.text())
        sheet = Sheet(self.columns)
        sheet.words("Subject", one_line(str(given.get("subject") or "")))
        self.query_one("#reply-subject", Static).update(Text(sheet.text()))

    # ------------------------------------------------------------------------
    def gone_words(self) -> str:
        editing = "Ctrl+E opens it in your editor, and " * bool(
            editor.command()
        )

        return (
            "The message you are answering is gone, so this reply can't be "
            f"sent. Save its text elsewhere: {editing}quitting prints it in "
            "the terminal."
        )

    # ------------------------------------------------------------------------
    def show_from(self) -> None:
        select = self.query_one("#from", FromSelect)
        other = select.value == ANOTHER
        self.query_one("#other-row").set_class(other, "-shown")
        sheet = Sheet(self.columns)

        if "from" in self.refused:
            sheet.caution(Caution(0, self.refused["from"]))

        if other:
            sheet.words("", reply.from_hint(None))

        else:
            for each in from_choices(self.given or {}):
                if each["address"] == select.value:
                    address = one_line(str(each["address"]))

                    # The field has its sides, its padding and an arrow.
                    if len(address) > sheet.room - 7:
                        sheet.row("", fold(address, sheet.room, ""))

                    sheet.words("", reply.from_hint(each))
                    alias = reply.alias_hint(
                        each, from_choices(self.given or {})
                    )

                    if alias:
                        sheet.words("", alias)

        self.put("from-says", sheet.text())

    # ------------------------------------------------------------------------
    def show_people(self) -> None:
        """How many To and Cc hold, and what to check under each."""
        cc = self.value("cc")
        under = dict(
            zip(
                ("to", "cc"),
                reply.form_rows(
                    self.given or {},
                    self.to_changed,
                    cc,
                    self.copies.still_moved(cc),
                    self.sender,
                    self.ticked,
                ),
                strict=True,
            )
        )

        for ident, cautions in under.items():
            sheet = Sheet(self.columns)

            if ident in self.refused:
                sheet.caution(Caution(0, self.refused[ident]))

            for each in reply.with_send_as(cautions):
                sheet.caution(each)

            self.put(f"{ident}-says", sheet.text())
            self.query_one(f"#{ident}-count", Static).update(
                Text(reply.count_words(self.value(ident)))
            )

        self.show_review()

    # ------------------------------------------------------------------------
    def show_review(self) -> None:
        """Review drawn as it can be used now, and the menus with it."""
        self.query_one("#review").set_class(
            not self.wanted("review"), "-not-now"
        )
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def refill(self) -> None:
        """Cc as "Reply to all" keeps it."""
        field = self.query_one("#cc", Input)
        filled = self.copies.filled(
            field.value,
            self.value("to"),
            self.to_changed,
            self.sender,
            self.ticked,
        )

        if filled != field.value:
            field.value = filled

        self.show_people()

    # ------------------------------------------------------------------------
    def on_resize(self, _event: events.Resize) -> None:
        self.show_all()

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()

        if not self.filled:
            return

        self.refused.pop("from", None)
        self.show_from()
        self.refill()

        if event.value == ANOTHER:
            self.query_one("#from-other", Input).focus()

    # ------------------------------------------------------------------------
    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        event.stop()

        if not self.filled:
            return

        self.refill()
        given = self.given or {}

        if event.value and not any(
            given.get(name)
            for name in ("others", "others_unreadable", "others_left_out")
        ):
            self.show_status("There is no one else to add.")

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()

        if not self.filled:
            return

        ident = "from" if event.input.id == "from-other" else event.input.id

        if self.refused.pop(str(ident), None) is not None:
            self.show_from()

        self.show_people()

    # ------------------------------------------------------------------------
    def on_input_blurred(self, event: Input.Blurred) -> None:
        event.stop()

        if event.input.id in ("to", "from-other") and self.filled:
            self.refill()

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.focus_next()

    # ------------------------------------------------------------------------
    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        event.stop()
        self.show_review()

    # ########################################################################
    # Commands
    # ########################################################################

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("review", "edit", "select_text") and (
            not self.filled or self.wait is not None or self.planning
        ):
            return False

        if action == "review":
            return (
                not self.gone
                and self.text_changed()
                and bool(self.written.strip())
                and bool(self.sender)
            )

        if action == "edit":
            return bool(editor.command())

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if not self.filled:
            return "the reply is still being opened."

        if action == "review":
            if self.gone:
                return (
                    "the message you are answering is gone, so this can't "
                    "be sent."
                )

            if not self.sender:
                return "choose the address to send from first."

            return NOTHING_WRITTEN

        if action == "edit":
            return editor.HOW_TO_SET

        return None

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        super().on_key(event)

        if event.key == "ctrl+s":
            self.to_what_is_missing()

    # ------------------------------------------------------------------------
    def to_what_is_missing(self) -> None:
        """The focus where the review waits for something."""
        if not self.filled or self.wanted("review"):
            return

        go_to(self.query_one("#text" if self.sender else "#from"))

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()

        if event.button.id == "cancel":
            self.action_back()

        elif self.wanted("review"):
            self.action_review()

        else:
            self.show_status(f"Ctrl+S: {self.why('review')}")
            self.to_what_is_missing()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        if self.changed():
            self.ask_discard()

        else:
            self.close(Closed())

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="discarding")
    async def ask_discard(self) -> None:
        asked = DiscardScreen(self.tried, bool(self.past.maybe))

        if await self.question(asked):
            self.close(Closed())

    # ------------------------------------------------------------------------
    def shut(self, shut: bool) -> None:
        """Keep the form from being changed, or let it be again."""
        self.query_one("#reply-fields").disabled = shut
        self.query_one("#reply-actions").disabled = shut

    # ------------------------------------------------------------------------
    def action_review(self) -> None:
        # Leaving To is what fills Cc in, and this leaves it.
        self.refill()
        cc = self.value("cc")
        to_changed = self.to_changed
        params = reply.plan_params(
            self.given or {},
            self.written,
            self.sender,
            self.value("to") if to_changed else None,
            cc,
            self.copies.untouched(cc, self.sender, self.ticked),
            self.ticked,
        )
        draft = Draft(
            self.given or {},
            params,
            self.ticked,
            tuple(self.copies.still_moved(cc)),
        )
        self.refused.clear()
        self.planning = True
        self.show_status("")
        self.plan(draft)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="plan")
    async def plan(self, draft: Draft) -> None:
        """Ask for the plan, the form held as it is, and show it."""
        had = self.query_one(Shutter).shut()
        self.shut(True)
        plan: Any = None
        refusal: ApiError | ApiGone | None = None

        try:
            plan = await self.ask(
                "mail.reply.plan", draft.params, doing="Preparing the review"
            )

        except Stopped:
            pass

        except (ApiError, ApiGone) as exc:
            refusal = exc

        finally:
            self.planning = False

        self.shut(False)

        if had is not None:
            had.focus(scroll_visible=False)

        self.show_all()

        if refusal is not None:
            self.plan_refused(refusal)

        elif plan is None:
            if not self.is_active:
                self.review_again()

        elif not self.is_active:
            # Something else is in front, where a y typed would send it.
            self.discarding(str(plan.get("plan_id", "")))
            self.review_again()

        else:
            self.app.push_screen(
                ReviewScreen(
                    str(plan.get("plan_id", "")),
                    plan.get("document") or {},
                    draft,
                    self,
                ),
                self.review_left,
            )

    # ------------------------------------------------------------------------
    def review_again(self) -> None:
        self.show_status("Not reviewed yet: press Ctrl+S again.", True)

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """A plan that came after its wait was stopped is nobody's."""
        if wait.method == "mail.reply.plan" and isinstance(result, dict):
            self.discarding(str(result.get("plan_id", "")))

    # ------------------------------------------------------------------------
    def plan_refused(self, exc: ApiError | ApiGone) -> None:
        """What mailctl would not plan, said by the field at fault."""
        if isinstance(exc, ApiGone):
            # The app says so on a screen of its own.
            return

        code = error_code(exc)

        if code == "text_empty":
            self.show_status(f"Ctrl+S: {NOTHING_WRITTEN}", True)
            go_to(self.query_one("#text"))

        elif code in ("address_invalid", "no_sender"):
            self.refuse(
                {
                    "from": "This can't be used as an address to send from. "
                    "Choose or type another."
                }
            )

        elif code == "no_recipients":
            self.refuse({"to": "Nobody is in To. Type an address."})

        elif code == "recipient_unreadable" and self.unreadable(exc):
            return

        elif code in GONE:
            self.gone = True
            self.show_title()
            self.show_review()
            self.failed(
                exc,
                "Review the reply",
                "Couldn't prepare the review",
                then=self.gone_words(),
            )

        else:
            self.failed(
                exc,
                "Review the reply",
                "Couldn't prepare the review",
                "Ctrl+S",
            )

    # ------------------------------------------------------------------------
    def refuse(self, refused: dict[str, str], first: str = "") -> None:
        """Say ``refused`` under its fields, ``first`` with the focus, or
        the first of them."""
        self.refused = refused
        self.show_from()
        self.show_people()
        first = first or next(name for name in FIELDS if name in refused)

        if first == "from" and self.query_one("#from", Select).value == (
            ANOTHER
        ):
            first = "from-other"

        go_to(self.query_one(f"#{first}"))

    # ------------------------------------------------------------------------
    def unreadable(self, exc: ApiError) -> bool:
        """Say which addresses can't be read, by place, and select the
        first; False where mailctl does not say which."""
        fields = (exc.data.get("error") or {}).get("fields")
        places = {
            name: [each for each in found if isinstance(each, int)]
            for name in ("to", "cc")
            if isinstance(fields, dict)
            and isinstance(found := fields.get(name), list)
        }
        places = {name: found for name, found in places.items() if found}

        if not places:
            return False

        self.refuse(
            {
                name: reply.places_words(found, name.capitalize())
                for name, found in places.items()
            }
        )
        first, found = next(iter(places.items()))
        field = self.query_one(f"#{first}", Input)
        where = reply.place_of(field.value, found[0])
        field.selection = Selection(*(where or (0, 0)))

        return True

    # ------------------------------------------------------------------------
    def review_left(self, left: Left | None) -> None:
        """Back from the review, or from what became of the reply."""
        if left is None:
            left = Left()

        if left.tried is not None:
            self.tried = left.tried

        if left.sent:
            self.close(Closed(answered=left.answered, words=left.words))

            return

        self.show_all()

        if left.words:
            self.show_status(left.words, attention=True)

        if left.refusal is not None:
            self.plan_refused(left.refusal)

        elif left.refused:
            self.refuse(*self.refused_words(left.refused))

        elif left.fix_from:
            select = self.query_one("#from", FromSelect)
            go_to(select)
            select.expanded = True

        else:
            self.query_one("#text").focus(scroll_visible=False)

    # ------------------------------------------------------------------------
    def refused_words(
        self, people: tuple[str, ...]
    ) -> tuple[dict[str, str], str]:
        """Under each field, whom of it the mail server refused, or under
        To where neither holds them as typed; and the field to go to, that
        of the first."""
        found = {
            name: [
                each for each in people if reply.holds(self.value(name), each)
            ]
            for name in ("to", "cc")
        }

        if not any(found.values()):
            found["to"] = list(people)

        words = {
            name: f"The mail server refused {reply.listed(named)}. Correct "
            f"{'them, or take them out' if len(named) > 1 else CORRECT_IT}."
            for name, those in found.items()
            if (named := [one_line(each) for each in those])
        }

        return words, "to" if people[0] in found["to"] else "cc"

    # ------------------------------------------------------------------------
    def action_select_text(self) -> None:
        box = self.query_one(ReplyText)
        box.focus()
        box.select_all()

    # ------------------------------------------------------------------------
    def action_edit(self) -> None:
        editor.edit(self)
