"""The form a reply is written on (#540 - reply in the TUI), and what a
new message's form (:mod:`.newmessage`) has of it: :class:`WriteScreen`.

A reply's opens over Mail at once, asks mailctl how the reply begins, and
fills itself in from the answer. Ctrl+S asks mailctl for the plan, which the
review shows (:mod:`.replysend`); nothing is sent from here. What the
fields mean, and what is said of them, is :mod:`.reply`'s.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from rich.text import Text
from textual import events, on, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Input, Select, Static, TextArea
from textual.widgets.input import Selection

from . import editor, reply, retry
from .client import ApiError, ApiGone
from .draftask import SentAlreadyScreen
from .drafting import (
    EMPTIED,
    ORIGINAL_GONE,
    SAVE_FIRST,
    STILL_SAVING,
    TOO_OLD,
    Drafting,
    elsewhere,
)
from .drafts import GONE, Both, Key, Tries
from .frame import Framed
from .matches import OVERLAY_WIDTH, Choice, ListSelect, go_to
from .offer import REPLY, bindings, enter_binding, key_words
from .render import error_code, fold
from .reply import REPLY as REPLY_KIND
from .reply import Caution, Copies, Draft, Kind, Outcome, Sheet
from .replybox import InSight, MailField, ReplyText, Shutter
from .replysend import (
    Left,
    ReviewScreen,
    Sending,
    Tried,
    exit_text,
)
from .scroll import ScrollPane
from .text import block, one_line
from .themes import Toggle
from .wait import Stopped, Wait

__all__ = [
    "ANOTHER",
    "CHOOSE_SENDER",
    "NOTHING_WRITTEN",
    "Closed",
    "ReplyField",
    "ReplyScreen",
    "WriteFields",
    "WriteScreen",
    "from_choices",
]

# The value of the From list's last entry, which no address is.
ANOTHER = "\x00 another"

CORRECT_IT = "it, or take it out"

# Under a field that mailctl refused, by the field.
FIELDS = ("from", "to", "cc")

# What the focus can be on, by its id, less the buttons.
PARTS = ("from", "from-other", "to", "cc", "subject", "to-all", "text")

CHOOSE_SENDER = "choose the address to send from first."
NOTHING_WRITTEN = "nothing is written yet."


@dataclass(frozen=True)
class Closed:
    """What Mail is told as the form closes: why mailctl would not start
    the reply; or whether the original is now marked answered, and what an
    outcome left to say. ``touched`` is whether anything was done to the
    folder for drafts, and ``draft`` the one the form leaves there;
    ``opening``, that the refusal was to open a draft, and ``elsewhere``,
    that it lies in another folder than the one listed."""

    refusal: ApiError | ApiGone | None = None
    answered: bool = False
    words: str = ""
    touched: bool = False
    draft: Key | None = None
    opening: bool = False
    elsewhere: str = ""


NOBODY = "nobody is in To, Cc or Bcc."
NOT_FROM_HERE = "send it with the program that wrote it."
SHORT = (STILL_SAVING, NOBODY, NOT_FROM_HERE, SAVE_FIRST)


class ReplyField(MailField):
    """A field of the form: Enter goes to the next part."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(REPLY, "submit")]


class FromSelect(ListSelect):
    """The addresses to send from, each with whose it is beside it."""

    PROMPT = "Choose an address"
    UNFOUND = "No address here has that in it."
    NAME_WIDTH = 34

    # ------------------------------------------------------------------------
    def __init__(self, entries: list[Choice], value: str | None, **kwargs):
        super().__init__(entries, value, **kwargs)
        self.sight = InSight(self)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.sight.begin()

    # ------------------------------------------------------------------------
    def on_focus(self) -> None:
        self.sight.keep()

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


class WriteFields(ScrollPane, can_focus=False):
    """The form's rows: ``given`` holds the addresses to send from, and
    ``sender`` is the one chosen."""

    # What an empty To says of itself.
    TO_HINT = ""

    # ------------------------------------------------------------------------
    def __init__(self, given: dict, sender: str | None):
        super().__init__(id="reply-fields")
        self.given = given
        self.sender = sender

    # ------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Static("", id="reply-title", markup=False)
        yield Static("", id="reply-earlier", markup=False)
        yield from self.compose_first()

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
                    self.opening(ident),
                    between=", ",
                    placeholder=self.TO_HINT if ident == "to" else "",
                    id=ident,
                )
                yield Static(
                    "", id=f"{ident}-count", classes="count", markup=False
                )

            yield Static("", id=f"{ident}-says", classes="says", markup=False)

        yield from self.compose_about()
        yield ReplyText(self.opening("body"), id="text")

    # ------------------------------------------------------------------------
    def opening(self, name: str) -> str:
        """What the field ``name`` holds as the form opens."""
        if name == "body":
            return reply.quoted_original(self.given.get("quote"))

        return reply.first_to(self.given) if name == "to" else ""

    # ------------------------------------------------------------------------
    def compose_first(self) -> ComposeResult:
        """What stands between the title and From."""
        yield from ()

    # ------------------------------------------------------------------------
    def compose_about(self) -> ComposeResult:
        """What stands between Cc and the text."""
        yield from ()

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


class ReplyFields(WriteFields, can_focus=False):
    """A reply's, made once mailctl has said how it begins."""

    # ------------------------------------------------------------------------
    def __init__(self, given: dict, sender: str | None, to_all: bool):
        super().__init__(given, sender)
        self.to_all = to_all

    # ------------------------------------------------------------------------
    def compose_about(self) -> ComposeResult:
        yield Static("", id="reply-subject", markup=False)
        yield ToAll(value=self.to_all, id="to-all")


# ----------------------------------------------------------------------------
def from_choices(given: dict) -> list[dict]:
    """The addresses mailctl offers to send from, each once."""
    choices = given.get("from_choices")
    found: dict[str, dict] = {}

    for each in choices if isinstance(choices, list) else []:
        if isinstance(each, dict) and each.get("address"):
            found.setdefault(str(each["address"]), each)

    return list(found.values())


class WriteScreen(Drafting):
    """What a reply's form and a new message's have in common. Each adds
    its own; a method that each must have raises here."""

    KIND: ClassVar[Kind]
    # Why nothing can be done yet.
    OPENING = "the form is still being opened."
    SCREEN = REPLY
    SECTION = "mail"
    SERVER = retry.MAIL
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(REPLY)]

    DEFAULT_CSS = """
    WriteScreen #reply-form {
        height: 1fr;
    }
    WriteScreen #reply-fields {
        height: 1fr;
        padding: 0 1;
    }
    WriteScreen #reply-title {
        text-style: bold;
    }
    WriteScreen .field {
        height: 1;
    }
    WriteScreen .label {
        width: 9;
    }
    WriteScreen .field > Input, WriteScreen .field > Select {
        width: 1fr;
    }
    WriteScreen .count {
        width: auto;
        padding: 0 0 0 1;
        color: $text-muted;
    }
    WriteScreen .says, WriteScreen #reply-earlier {
        display: none;
    }
    WriteScreen .says.-shown, WriteScreen #reply-earlier.-shown {
        display: block;
    }
    WriteScreen #other-row {
        display: none;
    }
    WriteScreen #other-row.-shown {
        display: block;
    }
    WriteScreen #reply-actions {
        height: auto;
        border-top: solid $primary;
        padding: 0 1;
    }
    /* Compact, a button is one row; Textual's ansi themes give a disabled
       or a pressed one a border all the same. */
    WriteScreen #reply-actions Button {
        margin-right: 2;
        border: none !important;
    }
    WriteScreen #reply-actions .-not-now {
        text-style: dim;
    }
    WriteScreen #reply-actions .-not-now:focus {
        text-style: dim reverse;
    }
    WriteScreen #reply-fields:disabled, WriteScreen #reply-actions:disabled {
        opacity: 100%;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        # Whether every row is there to be read: they come one by one, and a
        # key or the menu bar can ask for one meanwhile.
        self.filled = False
        # What the last try from here was; ``tried`` says what became of
        # it, which quitting tells of.
        self.last: Tried | None = None
        # How the screen closes once it is the one in front again, with
        # every row there.
        self.closing: Closed | None = None
        self.state_shown = ""
        # The part of the form that had the focus last, by its id.
        self.part = "text"

    # ------------------------------------------------------------------------
    @property
    def past(self) -> Tries:
        """What became of earlier tries."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Shutter("escape", id="shutter")

        with Vertical(id="reply-form"):
            yield from self.compose_form()

        with Horizontal(id="reply-actions", disabled=True):
            yield Button(
                f"Review  {key_words('ctrl+s')}", id="review", compact=True
            )
            yield self.save_button()
            yield Button(
                f"Cancel  {key_words('escape')}", id="cancel", compact=True
            )

    # ------------------------------------------------------------------------
    def compose_form(self) -> ComposeResult:
        """The form, or what stands in its place until it is filled in."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        # Quitting just as it opens leaves it with no parts.
        if self.query(Shutter):
            self.begin()

    # ------------------------------------------------------------------------
    def takes_text(self) -> bool:
        """Whether a plain key is typed into the form: while it opens too,
        where it is dropped."""
        return super().takes_text() or isinstance(self.focused, Shutter)

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        """Fill the form in, and then :meth:`opened`."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def opened(self, start: Widget) -> None:
        """Every row is there: the form is the user's, from ``start``."""
        self.filled = True
        self.query_one("#reply-actions").disabled = False

        if self.closing is not None:
            self.close(self.closing)

            return

        self.show_tip_prompt()
        self.refill()
        self.show_all()
        # At once, so that a key already on its way is typed there.
        self.set_focus(start, scroll_visible=False)
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    @property
    def half_made(self) -> bool:
        """Whether the rows are being put in."""
        return False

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
        """Back to Mail; once whatever is over the form has gone, and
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

        if isinstance(self.focused, (FromSelect, MailField, ReplyText, ToAll)):
            self.focused.sight.keep()

    # ------------------------------------------------------------------------
    @on(events.DescendantFocus)
    def note_part(self, event: events.DescendantFocus) -> None:
        for widget in event.widget.ancestors_with_self:
            if widget.id in PARTS:
                self.part = widget.id

    # ########################################################################
    # What the form holds
    # ########################################################################

    # ------------------------------------------------------------------------
    def value(self, ident: str) -> str:
        """The field ``ident``, as it was typed."""
        return self.query_one(f"#{ident}", MailField).written

    # ------------------------------------------------------------------------
    @property
    def written(self) -> str:
        """The text as it would go; empty while the form opens."""
        for box in self.query(ReplyText).results(ReplyText):
            return box.written

        return ""

    # ------------------------------------------------------------------------
    @property
    def sender(self) -> str:
        """The address the mail is from; empty while there is none."""
        chosen = self.query_one("#from", FromSelect).value

        if chosen is Select.NULL:
            return ""

        if chosen == ANOTHER:
            return self.value("from-other").strip()

        return str(chosen)

    # ------------------------------------------------------------------------
    def choices(self) -> list[dict]:
        """The addresses to send from."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def changed(self) -> bool:
        """Whether closing would lose something the user wrote."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def asks_first(self) -> bool:
        """Whether Escape asks before it closes the form."""
        return self.changed()

    # ------------------------------------------------------------------------
    def maybe_sent(self) -> bool:
        return bool(self.past.maybe)

    # ------------------------------------------------------------------------
    def quit_words(self) -> str:
        """What quitting would lose; empty where nothing."""
        if self.in_store:
            return self.keep_words() if self.unsaved() else ""

        if self.tried in (Outcome.NOT_SENT, Outcome.MAYBE):
            return (
                self.KIND.quit_maybe
                if self.past.maybe
                else self.KIND.quit_unsent
            )

        return self.keep_words() if self.unsaved() else ""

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
        """The title, and the rows no field stands in."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def show_earlier(self) -> None:
        """What became of earlier tries, under the title."""
        sheet = Sheet(self.columns)

        for words in self.past.earlier():
            sheet.warn(words)

        self.warn_of_draft(sheet)

        if self.past.unsent:
            sheet.say("The last try was not sent.")

        self.put("reply-earlier", sheet.text())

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
            for each in self.choices():
                if each["address"] == select.value:
                    address = one_line(str(each["address"]))

                    # The field has its sides, its padding and an arrow.
                    if len(address) > sheet.room - 7:
                        sheet.row("", fold(address, sheet.room, ""))

                    sheet.words("", reply.from_hint(each))
                    alias = reply.alias_hint(each, self.choices())

                    if alias:
                        sheet.words("", alias)

        self.put("from-says", sheet.text())

    # ------------------------------------------------------------------------
    def cautions(self) -> tuple[list[Caution], list[Caution]]:
        """What there is to check under To, and under Cc."""
        return [], []

    # ------------------------------------------------------------------------
    def show_people(self) -> None:
        """How many To and Cc hold, and what to check under each."""
        under = dict(zip(("to", "cc"), self.cautions(), strict=True))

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
        self.show_save()
        self.show_state()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def show_state(self) -> None:
        """The title row, whose words follow what is typed."""
        state = self.state_words()

        if self.filled and state != self.state_shown:
            self.state_shown = state
            self.show_title()

    # ------------------------------------------------------------------------
    def refill(self) -> None:
        """Cc, and what is said of it, once To or From has changed."""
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
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "delete_draft" and not self.in_store:
            return False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action == "save_draft":
            return self.filled and not self.may_save()

        if action == "delete_draft":
            return (
                self.filled
                and self.in_store
                and self.wait is None
                and self.saving is None
                and not self.planning
            )

        if action in ("review", "edit", "select_text") and (
            not self.filled
            or self.wait is not None
            or self.planning
            or self.saving is not None
        ):
            return False

        if action == "review":
            return self.missing() is None

        if action == "edit":
            return bool(editor.command())

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if not self.filled:
            return self.OPENING

        if action == "save_draft":
            return EMPTIED if self.emptied() else self.may_save()

        if self.saving is not None:
            return STILL_SAVING

        if action == "delete_draft":
            return "the review is being prepared."

        if action == "review":
            missing = self.missing()

            return missing[0] if missing else None

        if action == "edit":
            return editor.HOW_TO_SET

        return None

    # ------------------------------------------------------------------------
    def missing(self) -> tuple[str, str] | None:
        """What the review waits for, and the part of the form to go to for
        it."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def stored_missing(self) -> tuple[str, str] | None:
        """What the review of a stored draft waits for beside the text and
        an address to send from."""
        if self.stored is None:
            return None

        if not (
            reply.as_field(self.value("to"))
            or reply.as_field(self.value("cc"))
            or self.stored.bcc
        ):
            return NOBODY, "to"

        if self.stored.lost.get("sendable") is False and not self.stored.gone:
            return NOT_FROM_HERE, "text"

        return None

    # ------------------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        super().on_key(event)

        if event.key == "ctrl+s":
            self.to_what_is_missing()

        elif event.key == "ctrl+d" and self.why("save_draft") == TOO_OLD:
            self.why_not_saved()

    # ------------------------------------------------------------------------
    def dimmed_words(self, key: str, what: str, reason: str) -> str:
        # Without the command's own words, which leave no room for these.
        if key == "Ctrl+D" or reason in SHORT:
            what = key

        return super().dimmed_words(key, what, reason)

    # ------------------------------------------------------------------------
    def to_what_is_missing(self) -> None:
        """The focus where the review waits for something."""
        if not self.filled or self.wanted("review"):
            return

        if missing := self.missing():
            go_to(self.query_one(f"#{missing[1]}"))

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()

        if event.button.id == "cancel":
            self.action_back()

        elif event.button.id == "save":
            if self.wanted("save_draft"):
                self.action_save_draft()

            else:
                self.why_not_saved()

        elif self.wanted("review"):
            self.action_review()

        else:
            self.show_status(f"Ctrl+S: {self.why('review')}")
            self.to_what_is_missing()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        if self.saving is not None:
            self.action_stop()

        elif self.unsaved() if self.stored is not None else self.asks_first():
            self.ask_keep()

        else:
            self.close(self.closed())

    # ------------------------------------------------------------------------
    def shut(self, shut: bool) -> None:
        """Keep the form from being changed, or let it be again."""
        self.query_one("#reply-fields").disabled = shut
        self.query_one("#reply-actions").disabled = shut

    # ------------------------------------------------------------------------
    def action_review(self) -> None:
        if self.saving is not None or self.planning:
            return

        # Leaving To is what fills Cc in, and this leaves it.
        self.refill()

        if self.stored is not None:
            self.planning = True
            self.save_and_review()

            return

        draft = self.draft()
        self.refused.clear()
        self.planning = True
        self.show_status("")
        self.plan(draft)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="saving")
    async def save_and_review(self) -> None:
        """A draft is sent as it is stored, so what was changed since is
        saved first; a save that fails has said so."""
        saved = not self.unsaved() or await self.save("send")

        if not saved or self.stored is None:
            self.planning = False
            self.show_all()

            return

        self.refused.clear()
        self.show_status("")
        self.plan(
            Draft(
                {},
                {"uid": self.stored.key[2], "uidvalidity": self.stored.key[1]},
                stored=self.stored.fields,
            )
        )

    # ------------------------------------------------------------------------
    def draft(self) -> Draft:
        """What the plan is asked with, and what it can't say itself."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="plan")
    async def plan(self, draft: Draft) -> None:
        """Ask for the plan, the form held as it is, and show it."""
        had = self.query_one(Shutter).shut()
        self.shut(True)
        plan: Any = None
        refusal: ApiError | ApiGone | None = None

        try:
            plan = await self.plan_of(draft)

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
    async def plan_of(self, draft: Draft, asker: Framed | None = None) -> Any:
        """The plan that sends ``draft``, asked for by ``asker``, or by the
        form. One of a draft in another folder is of another message, so it
        is dropped, and the draft counts as gone."""
        asker = asker or self
        kind = self.kind
        made = await asker.ask(
            kind.plan, draft.params, doing="Preparing the review"
        )
        found = (made.get("document") or {}).get("plan") or {}

        if kind.draft and self.stored is not None:
            if moved := elsewhere(found.get("folder"), self.stored.key):
                self.discarding(str(made.get("plan_id") or ""))

                raise moved

            self.checked(found, self.stored.fields)

        else:
            self.checked(found, draft.params)

        return made

    # ------------------------------------------------------------------------
    def review_again(self) -> None:
        self.show_status("Not reviewed yet: press Ctrl+S again.", True)

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """A plan that came after its wait was stopped is nobody's."""
        if wait.method.endswith(".plan") and isinstance(result, dict):
            self.discarding(str(result.get("plan_id", "")))

    # ------------------------------------------------------------------------
    def plan_refused(self, exc: ApiError | ApiGone) -> None:
        """What mailctl would not plan, said by the field at fault."""
        if isinstance(exc, ApiGone):
            # The app says so on a screen of its own.
            return

        code = error_code(exc)

        if self.stored is not None and code in GONE:
            self.found_gone(str(code))

        elif code == "draft_already_sent":
            self.sent_already(exc)

        elif code == "text_empty":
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

        else:
            self.failed(
                exc,
                self.KIND.preparing,
                "Couldn't prepare the review",
                "Ctrl+S",
            )

    # ------------------------------------------------------------------------
    def sent_already(self, exc: ApiError) -> None:
        fields = (exc.data.get("error") or {}).get("fields")
        fields = fields if isinstance(fields, dict) else {}

        if self.is_active:
            self.app.push_screen(
                SentAlreadyScreen(
                    fields.get("sent_folder"), fields.get("sent_uid")
                )
            )

        else:
            self.review_again()

    # ------------------------------------------------------------------------
    def refuse(self, refused: dict[str, str], first: str = "") -> None:
        """Say ``refused`` under its fields, ``first`` with the focus, or
        the first of them."""
        self.refused = refused
        self.show_from()
        self.show_people()
        first = first or next(name for name in FIELDS if name in refused)

        self.correct(first)

    # ------------------------------------------------------------------------
    def correct(self, field: str) -> None:
        """The focus in ``field``; where that is From and its address was
        typed, in the field under it. Not under somebody typing on."""
        if self.typed_since():
            return

        if field == "from" and self.query_one("#from", Select).value == (
            ANOTHER
        ):
            field = "from-other"

        go_to(self.query_one(f"#{field}"))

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
        field = self.query_one(f"#{first}", MailField)
        where = reply.place_of(field.written, found[0])

        if not self.typed_since():
            field.selection = Selection(*(where or (0, 0)))

        return True

    # ------------------------------------------------------------------------
    def review_left(self, left: Left | None) -> None:
        """Back from the review, or from what became of the mail."""
        if left is None:
            left = Left(reviewed=True)

        if left.tried is not None:
            self.tried = left.tried

        if left.sent:
            self.touched = self.touched or self.stored is not None
            self.close(self.closed(left.words, left.answered))

            return

        self.show_all()

        if left.words:
            self.show_status(left.words, attention=True)

        if left.gone and self.stored is not None:
            self.found_gone(left.gone)

        if left.refusal is not None:
            self.plan_refused(left.refusal)

        elif left.refused:
            self.refuse(*self.refused_words(left.refused))

        elif left.fix_from:
            select = self.query_one("#from", FromSelect)
            go_to(select)
            select.expanded = True

        elif left.correct:
            self.correct(left.correct)

        elif left.reviewed:
            go_to(self.query_one(f"#{self.part}"))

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


class ReplyScreen(WriteScreen):
    """A reply to the message ``key``, as (folder, UIDVALIDITY, UID)."""

    KIND = REPLY_KIND
    OPENING = "the reply is still being opened."

    DEFAULT_CSS = """
    ReplyScreen #reply-gone {
        display: none;
        padding: 0 1;
    }
    ReplyScreen #reply-gone.-shown {
        display: block;
    }
    ReplyScreen #to-all {
        padding: 0 0 0 9;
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
        self.opened_text = ""
        self.copies = Copies({})

    # ------------------------------------------------------------------------
    @property
    def past(self) -> Tries:
        """What became of earlier replies to this message, and of tries of
        the draft this is."""
        return Both(
            self.memory.tries,
            self.mailctl.replies.setdefault(self.key, reply.Past()),
            stored=self.stored is not None,
        )

    # ------------------------------------------------------------------------
    def fields(self) -> dict[str, Any]:
        sender = self.sender

        return {
            **({"from": sender} if sender else {}),
            "to": reply.as_field(self.value("to")),
            "cc": reply.as_field(self.value("cc")),
            "text": self.written,
        }

    # ------------------------------------------------------------------------
    def first_params(self, fields: dict) -> dict:
        if self.answers_none:
            subject = str((self.given or {}).get("subject") or "")

            return {**fields, "subject": subject}

        folder, validity, uid = self.key
        params = {
            **fields,
            "answers": uid,
            "folder": folder,
            "uidvalidity": validity,
        }

        if not self.to_changed:
            del params["to"]

        return params

    # ------------------------------------------------------------------------
    def nothing_written(self) -> bool:
        return not self.changed()

    # ------------------------------------------------------------------------
    def compose_form(self) -> ComposeResult:
        # Over the rows, not among them, so that it never scrolls away.
        yield Static("", id="reply-gone", markup=False)
        yield Static(
            " Opening the reply ...", id="reply-opening", markup=False
        )

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        """Ask how the reply begins; again, on coming back to a form that
        was left while it opened."""
        self.query_one(Shutter).shut()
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
        if sender is None:
            start: Widget = self.query_one("#from")

        elif not reply.addresses(given.get("to")):
            start = self.query_one("#to")

        else:
            start = text

        self.opened(start)

    # ------------------------------------------------------------------------
    @property
    def half_made(self) -> bool:
        """Whether the rows are being put in."""
        return self.given is not None and not self.filled

    # ########################################################################
    # What the form holds
    # ########################################################################

    # ------------------------------------------------------------------------
    @property
    def ticked(self) -> bool:
        return self.query_one("#to-all", Toggle).value

    # ------------------------------------------------------------------------
    def choices(self) -> list[dict]:
        return from_choices(self.given or {})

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

    # ------------------------------------------------------------------------
    def quit_words(self) -> str:
        if self.save_first and not self.in_store and self.changed():
            return (
                "The message you are answering is gone. Quitting without "
                "saving prints your text in the terminal."
                if self.mailctl.saves_drafts
                else "Your reply can't be sent, since the message it answers "
                "is gone. Quitting prints your text in the terminal."
            )

        return super().quit_words()

    # ------------------------------------------------------------------------
    def tried_lines(self) -> list[str]:
        if self.past.maybe:
            return [REPLY_KIND.printed_maybe, *self.past.earlier()]

        return ["Your reply was not sent."]

    # ------------------------------------------------------------------------
    def message_text(self) -> str:
        return block(self.written).rstrip("\n")

    # ------------------------------------------------------------------------
    def printed(self, sending: Sending | None) -> str:
        outcome = sending.end() if sending is not None else self.tried
        tried = outcome is not None

        if not tried and self.save_first and self.changed():
            outcome = Outcome.NOT_SENT

        if outcome is None:
            return ""

        return exit_text(outcome, self.past, sending, self.written, tried)

    # ########################################################################
    # What it shows of that
    # ########################################################################

    # ------------------------------------------------------------------------
    def show_title(self) -> None:
        given = self.given or {}
        authors = given.get("author")
        people = [
            reply.who(each, self.columns - 9)
            for each in (authors if isinstance(authors, list) else [])
        ]

        if people and self.state_words():
            # One row, which is cut: the rest of it would read as a person.
            people[0] = [" ".join(people[0])]

        lines = [line for each in people for line in each]
        first, *rest = lines or ["a message whose writer can't be read"]
        self.query_one("#reply-title", Static).update(
            Text(
                self.titled(
                    "\n".join([f"Reply to {first}", *(f"  {x}" for x in rest)])
                )
            )
        )
        sheet = Sheet(self.columns)

        if self.save_first:
            sheet.warn(self.gone_words())

        self.put("reply-gone", sheet.text())
        self.show_earlier()
        sheet = Sheet(self.columns)
        sheet.words("Subject", one_line(str(given.get("subject") or "")))
        self.query_one("#reply-subject", Static).update(Text(sheet.text()))

    # ------------------------------------------------------------------------
    def gone_words(self) -> str:
        if self.mailctl.saves_drafts:
            return ORIGINAL_GONE

        editing = "Ctrl+E opens it in your editor, and " * bool(
            editor.command()
        )

        return (
            "The message you are answering is gone, so this reply can't be "
            f"sent. Save its text elsewhere: {editing}quitting prints it in "
            "the terminal."
        )

    # ------------------------------------------------------------------------
    def cautions(self) -> tuple[list[Caution], list[Caution]]:
        cc = self.value("cc")

        return reply.form_rows(
            self.given or {},
            self.to_changed,
            cc,
            self.copies.still_moved(cc),
            self.sender,
            self.ticked,
        )

    # ------------------------------------------------------------------------
    def refill(self) -> None:
        """Cc as "Reply to all" keeps it."""
        cc = self.value("cc")
        filled = self.copies.filled(
            cc,
            self.value("to"),
            self.to_changed,
            self.sender,
            self.ticked,
        )

        if filled != cc:
            self.query_one("#cc", MailField).put(filled)

        self.show_people()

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

    # ########################################################################
    # Commands
    # ########################################################################

    # ------------------------------------------------------------------------
    def missing(self) -> tuple[str, str] | None:
        if self.save_first and self.mailctl.saves_drafts:
            return SAVE_FIRST, "text"

        if self.save_first:
            return (
                "the message you are answering is gone, so this can't be "
                "sent.",
                "text",
            )

        if not self.sender:
            return CHOOSE_SENDER, "from"

        if not self.text_changed() or not self.written.strip():
            return NOTHING_WRITTEN, "text"

        return self.stored_missing()

    # ------------------------------------------------------------------------
    def draft(self) -> Draft:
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

        return Draft(
            self.given or {},
            params,
            self.ticked,
            tuple(self.copies.still_moved(cc)),
        )

    # ------------------------------------------------------------------------
    def plan_refused(self, exc: ApiError | ApiGone) -> None:
        if (
            self.stored is not None
            or isinstance(exc, ApiGone)
            or error_code(exc) not in GONE
        ):
            super().plan_refused(exc)

            return

        self.answers_none = True
        self.show_title()
        self.show_review()
        self.failed(
            exc,
            self.KIND.preparing,
            "Couldn't prepare the review",
            then=self.gone_words(),
        )
