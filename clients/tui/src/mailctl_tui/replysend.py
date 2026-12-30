"""A reply or a new message before it goes, while it goes, and what became
of it (#540 - reply in the TUI, #542 - a new message).

One screen in three states. The review shows the whole message from
mailctl's plan; ``y`` sends it, once; and the outcome says whether it went.
Mail sent twice, or taken for sent when it was not, cannot be put right
from here, so the first answer to the one request is the only one that
counts, and one this does not understand means that it may have gone.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal
from textual.timer import Timer
from textual.widgets import Button, Static

from . import reply, retry
from .client import CANCELLED, ApiError, ApiGone, Call
from .draftask import Question
from .drafts import GONE, NOT_KNOWN, Memory, Tries, stays_words
from .frame import Framed
from .offer import QUIT_ASK, REPLY_REVIEW, bindings
from .pause import LOOK, Rest, ReviewRest
from .render import error_code, error_message
from .reply import Caution, Draft, Kind, Outcome, Past, Sheet
from .replybox import Shutter
from .scroll import ScrollPane
from .text import block, one_line
from .wait import Stopped, Wait

if TYPE_CHECKING:
    from .replyform import WriteScreen

__all__ = [
    "Left",
    "QuitScreen",
    "ReviewScreen",
    "Sending",
    "Tried",
    "exit_text",
]

# How long an outcome takes no key once it is seen, so that an Escape meant
# to stop the send does not dismiss what it became.
# TODO: #601 - outcome_rest (advanced): seconds
OUTCOME_REST = 1.0

# After this long, the wait says that it can be normal.
# TODO: #601 - send_long (advanced): seconds
LONG_AFTER = 60

# Told apart from another time.monotonic so that tests can move it.
clock = time.monotonic

SENDING_LONG = (
    "This can be normal: a server can take up to ten minutes over a "
    "message. The other sections open meanwhile, but what you ask for there "
    "waits for this."
)
CHECK = (
    "c checks the connection. It does not try the server that sends mail, so "
    "sending can still fail when it finds nothing wrong."
)
CORRECT_PASSWORD = (
    "Correct the password setting, quit, and start the TUI again."
)
UNKNOWN_COPY = "Nobody can say whether a copy was kept."
UNKNOWN_MARK = "Nobody can say whether the original was marked answered."


@dataclass(frozen=True)
class Tried:
    """The last try from a form: its ``plan``, and what was asked for it."""

    plan: dict
    params: dict


@dataclass(frozen=True)
class Left:
    """What the form is told as the review, or an outcome, is left:
    ``tried``, what became of a send; ``sent``, that there is no way back to
    the form; ``refused``, the addresses to correct, or ``fix_from``, the
    one it is from; ``refusal``, why a fresh plan was not made;
    ``reviewed``, that no send was asked for, and ``correct``, the field
    whose caution on the review says that Escape goes to it."""

    tried: Outcome | None = None
    sent: bool = False
    answered: bool = False
    words: str = ""
    refused: tuple[str, ...] = ()
    fix_from: bool = False
    refusal: ApiError | ApiGone | None = None
    reviewed: bool = False
    correct: str = ""
    # The code that said that the draft to send is not where it was.
    gone: str = ""


# ############################################################################
# The one send
# ############################################################################


class Sending:
    """The one request that sends the mail: what is known of it as it goes,
    and its first answer, which decides the outcome.

    The app holds it, not the screen: going to another section, or quitting,
    does not take it from whoever has to say whether the mail went."""

    # ------------------------------------------------------------------------
    def __init__(
        self, plan_id: str, plan: dict, past: Past | Tries, kind: Kind
    ):
        self.plan_id = plan_id
        self.plan = plan
        self.past = past
        self.kind = kind
        # What was still so before this try, which it may change.
        self.earlier = past.earlier()
        self.since = clock()
        self.call: Call | None = None
        self.stopping = False
        # mailctl said that the mail was sent (``message_sent``).
        self.handed_over = False
        self.answer: Any = None
        self.outcome: Outcome | None = None

    # ------------------------------------------------------------------------
    def is_for(self, request: object) -> bool:
        return self.call is not None and request == self.call.ident

    # ------------------------------------------------------------------------
    @property
    def result(self) -> dict:
        answer = self.answer
        found = answer.get("result") if isinstance(answer, dict) else None

        return found if isinstance(found, dict) else {}

    # ------------------------------------------------------------------------
    def part(self, name: str) -> dict:
        found = self.result.get(name)

        return found if isinstance(found, dict) else {}

    # ------------------------------------------------------------------------
    def left_out(self, name: str) -> str | None:
        """Why the plan had left this part out; None where it had not. One
        that failed gives its error's code as its ``reason``."""
        part = self.part(name)
        reason = part.get("reason")

        if reason is None or part.get("error") is not None:
            return None

        return str(reason)

    # ------------------------------------------------------------------------
    def settled(self, name: str, done: str) -> bool:
        """Whether this part owes nothing: done, or never planned, as a
        new message has no original to mark."""
        if name == "answered" and not self.kind.marks:
            return True

        if name == "draft":
            return (
                not self.kind.draft
                or self.part(name).get(done) is True
                or self.part(name).get("reason") == "already_gone"
            )

        return (
            self.part(name).get(done) is True
            or self.left_out(name) is not None
        )

    # ------------------------------------------------------------------------
    @property
    def marked(self) -> bool:
        return self.part("answered").get("marked") is True

    # ------------------------------------------------------------------------
    @property
    def kept(self) -> bool:
        return self.part("copy").get("kept") is True

    # ------------------------------------------------------------------------
    def unfinished(self) -> bool:
        """Whether something after the send failed, or is not known."""
        if self.outcome is Outcome.SENT_REST_UNKNOWN:
            return True

        return self.outcome is Outcome.SENT and not (
            self.settled("copy", "kept")
            and self.settled("answered", "marked")
            and self.settled("draft", "removed")
        )

    # ------------------------------------------------------------------------
    @property
    def draft_there(self) -> bool:
        """Whether the draft is known to be stored still."""
        return (
            bool(self.kind.draft)
            and self.part("draft").get("removed") is False
            and not self.settled("draft", "removed")
        )

    # ------------------------------------------------------------------------
    @property
    def done(self) -> bool:
        """Whether it went, and the draft with it."""
        return self.went and bool(
            self.kind.draft and self.settled("draft", "removed")
        )

    # ------------------------------------------------------------------------
    def end(self, answer: object = None) -> Outcome:
        """Decide by ``answer``, or by what the request was answered, if by
        anything: mailctl ending is what is left. Only the first counts."""
        if self.outcome is not None:
            return self.outcome

        future = self.call.future if self.call is not None else None

        if answer is None and future is not None and future.done():
            answer = (
                ApiGone("mailctl ended")
                if future.cancelled()
                else future.exception() or future.result()
            )

        if answer is None:
            answer = ApiGone("mailctl ended")

        self.answer = answer
        self.outcome = reply.judge(answer, self.handed_over)
        self.past.note(
            self.outcome,
            self.settled("answered", "marked"),
            datetime.now().strftime("%H:%M"),
            reply.addresses(self.plan.get("to")),
        )

        return self.outcome

    # ------------------------------------------------------------------------
    @property
    def went(self) -> bool:
        """Whether the mail is known to have been sent."""
        return self.outcome is not None and self.outcome.went

    # ------------------------------------------------------------------------
    def login_refused(self) -> str:
        """The server's words, where it refused the password, whether for
        the send or for what comes after it; empty otherwise."""
        if isinstance(self.answer, ApiError):
            if error_code(self.answer) == "auth_failed":
                return error_message(self.answer)

            return ""

        for part in ("copy", "answered", "draft"):
            error = self.part(part).get("error")

            if not isinstance(error, dict):
                continue

            fields = error.get("fields")

            if isinstance(fields, dict) and fields.get("met") == "auth_failed":
                return one_line(str(error.get("message") or ""))

        return ""

    # ------------------------------------------------------------------------
    def in_a_line(self) -> str:
        """The outcome in a few words, for another section."""
        return {
            Outcome.NOT_SENT: self.kind.not_sent,
            Outcome.MAYBE: self.kind.maybe,
        }.get(self.outcome or Outcome.MAYBE, self.kind.sent)

    # ------------------------------------------------------------------------
    def afterwards(self) -> str:
        """What the row says once the outcome is left; nothing, where it
        left nothing to look out for."""
        if self.went and self.kind.draft and not self.done:
            return (
                "Sent; the draft is still there. Don't send it again."
                if self.draft_there
                else "Sent; the draft may still be there. Don't send it again."
            )

        if self.unfinished():
            return self.kind.unfinished

        if self.outcome is Outcome.MAYBE:
            return "May have been sent: ask the recipient before you resend."

        if self.outcome is Outcome.NOT_SENT and self.earlier:
            return (
                self.kind.not_now
                if self.past.maybe
                else "Not sent now, but an earlier reply was sent."
            )

        return ""


# ----------------------------------------------------------------------------
def exit_text(
    outcome: Outcome,
    past: Tries,
    sending: Sending | None,
    written: str,
    tried: bool,
) -> str:
    """What quitting prints of a reply: whether it went, what is still so
    of one before it, and the text where quitting would lose it. As in the
    question before it, one that may have gone is told of first, but where
    this one was never ``tried``."""
    if outcome is Outcome.NOT_SENT:
        lines = [
            reply.REPLY.printed_maybe
            if tried and past.maybe
            else "Your reply was not sent.",
            *past.earlier(),
        ]

    elif outcome is Outcome.MAYBE:
        lines = [reply.REPLY.printed_maybe]

    else:
        lines = ["Your reply was sent."]
        written = ""

        if sending is not None and not sending.kept:
            written = str(sending.plan.get("body") or "")

        if written:
            lines = [reply.REPLY.printed_no_copy]

    if written:
        lines += ["", block(written).rstrip("\n")]

    return "\n".join(lines)


class QuitScreen(Question):
    """Asked before quitting loses what is written, or whether it went.
    ``about`` is what is under way, and once that is known the question
    closes by itself: a send, where ``y`` quits, or a save, where ``d``
    does; or ``STOPPED``, where mailctl has and nothing can be saved. With
    none, ``s`` saves a draft first, where one can be."""

    SCREEN = QUIT_ASK
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(QUIT_ASK)]
    CLOSE = "Stay  Esc"
    SEND, SAVE, STOPPED = "send", "save", "stopped"

    # ------------------------------------------------------------------------
    def __init__(self, words: str, about: str = "", saves: bool = True):
        if about == self.SEND:
            buttons = (("leave", "Quit  y"),)

        elif about:
            buttons = (("discard", "Quit now  d"),)

        else:
            buttons = (
                *((("save", "Save as a draft and quit  s"),) if saves else ()),
                ("discard", "Quit without saving  d"),
            )

        super().__init__("Quit?", [("quit-risks", words)], buttons)
        self.about = about
        self.settled = False

    # ------------------------------------------------------------------------
    @property
    def resting(self) -> bool:
        return self.about != self.SEND and super().resting

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action in ("leave", "save", "discard") and action not in [
            ident for ident, _label in self.buttons
        ]:
            return False

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def settle(self) -> None:
        """What it asked about is over: close, once in front."""
        self.settled = True
        self.dismiss(None)

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        if self.settled:
            self.dismiss(None)

    # ------------------------------------------------------------------------
    def answer(self, how: str) -> None:
        if not self.settled:
            self.dismiss(how)

    # ------------------------------------------------------------------------
    def action_leave(self) -> None:
        self.answer("leave")

    # ------------------------------------------------------------------------
    def action_discard(self) -> None:
        self.answer("leave")

    # ------------------------------------------------------------------------
    def action_save(self) -> None:
        self.answer("save")

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        super().pressed("leave" if ident == "discard" else ident)


# ############################################################################
# The review, the wait, and the outcome
# ############################################################################


class ReviewScreen(Framed):
    """The plan ``document`` of the form ``form``, as ``draft`` asked."""

    SCREEN = REPLY_REVIEW
    SECTION = "mail"
    SERVER = retry.MAIL
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(REPLY_REVIEW)]

    DEFAULT_CSS = """
    ReviewScreen #review-pane {
        height: 1fr;
        padding: 0 1;
    }
    ReviewScreen #review-title {
        text-style: bold;
    }
    ReviewScreen #review-body {
        margin-top: 1;
    }
    ReviewScreen #review-actions {
        height: auto;
        border-top: solid $primary;
        padding: 0 1;
    }
    /* As on the form (WriteScreen); and as wide as its words, so that three
       of them are whole at 60 columns. */
    ReviewScreen #review-actions Button {
        min-width: 0;
        margin-right: 2;
        border: none !important;
    }
    ReviewScreen #review-actions .-not-now {
        text-style: dim;
    }
    ReviewScreen #review-actions .-not-now:focus {
        text-style: dim reverse;
    }
    ReviewScreen #review-actions:disabled {
        opacity: 100%;
    }
    """

    # The states, in the order the mail goes through them.
    REVIEW, SENDING, OVER = "review", "sending", "over"

    # More people than this in To or Cc are listed whole further down.
    # TODO: #601 - review_people (advanced): most listed at the top
    FOLD_AFTER = 3

    BUTTONS: ClassVar[tuple[tuple[str, str], ...]] = (
        ("back", "Back  Esc"),
        ("try_to_stop", "Try to stop  Esc"),
        ("send", "Send  y"),
        ("again", "Review  p"),
        ("fix", "Change the address  f"),
        ("check", "Check the connection  c"),
    )

    # ------------------------------------------------------------------------
    def __init__(
        self, plan_id: str, document: dict, draft: Draft, form: WriteScreen
    ):
        super().__init__()
        self.plan_id = plan_id
        self.plan: dict = document.get("plan") or {}
        self.draft = draft
        self.form = form
        self.kind = form.kind
        self.past = form.past
        self.memory: Memory = form.memory
        self.folder = form.drafts_folder
        self.state = self.REVIEW
        # Whether the review has been on the screen: a y typed ahead of it
        # sends nothing.
        self.drawn = False
        # How long the review has been left alone, once it is seen: the y of
        # a word typed on would send the mail.
        self.rest: Rest | None = None
        self.looking: Timer | None = None
        self.marks: list[int] = []
        self.sending: Sending | None = None
        self.ticking: Timer | None = None
        # An outcome not seen yet, or seen for less than ``OUTCOME_REST``.
        self.unseen = False
        self.fresh = False
        # How it closes once it is the one in front again.
        self.leaving: Left | None = None
        # The mailctl that holds the plan.
        self.held_by: object = None

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Shutter("q", id="shutter")

        with ScrollPane(id="review-pane"):
            yield Static("", id="review-title", markup=False)
            yield Static("", id="review-rows", markup=False)
            yield Static("", id="review-body", markup=False)

        with Horizontal(id="review-actions"):
            for ident, label in self.BUTTONS:
                button = Button(label, id=f"do-{ident}", compact=True)
                # Tab never lands on it, so Enter never sends.
                button.can_focus = ident != "send"

                yield button

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        pane = self.query_one("#review-pane", ScrollPane)
        self.watch(pane, "scroll_y", self.count_marks, init=False)
        self.show_review()

    # ------------------------------------------------------------------------
    @property
    def shift(self) -> bool:
        """Whether somebody may have it already, so that sending it takes
        a capital Y."""
        return bool(self.past.maybe) or self.memory.shift

    # ------------------------------------------------------------------------
    def show_review(self) -> None:
        self.state = self.REVIEW
        self.held_by = self.mailctl.client
        self.drawn = False
        self.rest = ReviewRest(
            lambda key: key in ("y", "Y") or key in self.active_bindings
        )
        self.draw(top=True)
        self.query_one("#review-pane").focus(scroll_visible=False)
        self.call_after_refresh(self.now_drawn)

    # ------------------------------------------------------------------------
    def now_drawn(self) -> None:
        self.drawn = True

        if self.app.screen is self:
            self.rests_on()

        else:
            self.count_marks()
            self.refresh_bindings()

    # ------------------------------------------------------------------------
    @property
    def rests(self) -> bool:
        """Whether the review takes no key that sends yet."""
        return self.rest is not None and not self.rest.over

    # ------------------------------------------------------------------------
    def rests_on(self) -> None:
        """The review was seen now, or dropped a key: draw it as it is until
        it has rested."""
        if self.rest is None:
            return

        if self.rest.since is None:
            self.rest.begin()

        if self.looking is None:
            self.looking = self.set_interval(LOOK, self.look)

        self.draw()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def look(self) -> None:
        if self.rests:
            return

        if self.looking is not None:
            self.looking.stop()
            self.looking = None

        self.draw()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def on_resize(self, _event: events.Resize) -> None:
        if self.is_mounted:
            self.draw()

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        if self.leaving is not None:
            self.dismiss(self.leaving)

            return

        if (
            self.state == self.REVIEW
            and self.held_by is not None
            and self.held_by is not self.mailctl.client
            and self.app.screen is self
        ):
            # Its plan went with the mailctl that stopped.
            self.dismiss(None)

            return

        super().on_screen_resume()

        if (
            self.drawn
            and self.rest is not None
            and self.rest.since is None
            and self.app.screen is self
        ):
            self.rests_on()

        if self.unseen and self.app.screen is self:
            self.now_seen()

    # ------------------------------------------------------------------------
    @property
    def removed(self) -> bool:
        """Whether the review was closed: a timer, or what was to run after
        a refresh, can still come then, and finds no widget. It is asked of
        Mail's screens, since a send goes on under another section."""
        # App.screen_stack is that of the section shown.
        return self not in self.app._screen_stacks.get(self.SECTION, [])

    # ########################################################################
    # What it shows
    # ########################################################################

    # ------------------------------------------------------------------------
    def draw(self, top: bool = False) -> None:
        if self.removed:
            return

        # The body's padding and its scroll bar.
        sheet = Sheet(self.size.width - 4)
        title = {
            self.REVIEW: self.review_rows,
            self.SENDING: self.sending_rows,
            self.OVER: self.outcome_rows,
        }[self.state](sheet)
        self.marks = sheet.marks
        self.query_one("#review-title", Static).update(Text(title))
        self.query_one("#review-rows", Static).update(Text(sheet.text()))
        self.query_one("#review-body", Static).update(
            Text(block(str(self.plan.get("body") or "")))
        )
        shown = self.buttons()

        for ident, _label in self.BUTTONS:
            button = self.query_one(f"#do-{ident}", Button)
            button.display = ident in shown

            if ident in shown:
                button.label = shown[ident]

        self.query_one("#do-try_to_stop").set_class(
            self.sending is not None and self.sending.stopping, "-not-now"
        )
        self.query_one("#do-send").set_class(self.rests, "-not-now")

        if top:
            self.query_one("#review-pane").scroll_home(animate=False)

        self.call_after_refresh(self.count_marks)

    # ------------------------------------------------------------------------
    def buttons(self) -> dict[str, str]:
        """The buttons there are now, by the action each runs."""
        labels = dict(self.BUTTONS)

        if self.state == self.REVIEW:
            key = "Y" if self.shift else "y"
            labels["send"] = (
                f"{'Send anyway' if self.marks else self.kind.send}  {key}"
            )

            return {name: labels[name] for name in ("back", "send")}

        if self.state == self.SENDING:
            handed = self.sending is not None and self.sending.handed_over

            return {} if handed else {"try_to_stop": labels["try_to_stop"]}

        if self.went:
            labels["back"] = "Done  Esc"

        return {
            name: labels[name]
            for name in ("back", "again", "fix", "check")
            if name == "back" or self.check_action(name, ()) is not False
        }

    # ------------------------------------------------------------------------
    def count_marks(self, *_args: object) -> None:
        """The tip row: how many rows to check, and how many are further
        down than the screen shows."""
        if self.removed:
            return

        if self.state == self.SENDING:
            stops = self.check_action("try_to_stop", ()) is True
            self.show_prompt("Esc tries to stop it." if stops else "")

            return

        if self.state == self.OVER:
            self.show_prompt(
                self.kind.goes_back
                if self.went
                else "Enter goes back to the form."
            )

            return

        key = "Y" if self.shift else "y"
        dropped = self.rest is not None and self.rest.dropped

        if self.rests and dropped:
            self.show_prompt(f"Not sent yet. Wait a second, then press {key}.")

            return

        # With cautions there is no room at 60 columns for Esc as well.
        if self.rests:
            send = f"{key} works in a second" + (
                "." if self.marks else ", Esc goes back."
            )

        elif dropped:
            send = (
                f"Not sent yet: {key} sends."
                if self.marks
                else f"Not sent yet. {key} sends, Esc goes back."
            )

        else:
            send = f"{key} sends, Esc goes back."

        if self.marks:
            pane = self.query_one("#review-pane", ScrollPane)
            rows = self.query_one("#review-rows", Static)
            bottom = (
                pane.scroll_offset.y + pane.scrollable_content_region.height
            )
            start = rows.virtual_region.y
            below = sum(start + mark >= bottom for mark in self.marks)
            send = (
                f"{len(self.marks)} to check (!), {below} further down. {send}"
            )

        if send != self.prompt_words:
            self.show_prompt(send)

    # ------------------------------------------------------------------------
    @property
    def went(self) -> bool:
        """Whether the mail is known to have been sent."""
        return self.sending is not None and self.sending.went

    # ------------------------------------------------------------------------
    def people(self, name: str) -> list[dict]:
        found = self.plan.get(name)

        return [
            each
            for each in (found if isinstance(found, list) else [])
            if isinstance(each, dict)
        ]

    # ------------------------------------------------------------------------
    def source(self) -> dict:
        found = self.plan.get("from")

        return found if isinstance(found, dict) else {}

    # ------------------------------------------------------------------------
    def review_rows(self, sheet: Sheet) -> str:
        """The whole of what would go, each caution under its row."""
        rows = reply.review_rows(self.plan, self.draft, self.kind)
        source = self.source()

        to = reply.addresses(self.people("to"))
        asked = one_line(to[0]) if len(to) == 1 else "the recipients"

        for words in self.past.earlier():
            sheet.warn(
                f"{words} {self.kind.ask_first.format(asked)}"
                if "may have" in words
                else words
            )

        for words in self.memory.review_lines(self.folder):
            sheet.warn(words)

        sheet.words("From", one_line(str(source.get("address") or "")))
        said = reply.with_send_as([*rows.sender, *rows.cc])
        under_cc = said[len(rows.sender) :]

        def cautioned(cautions: Iterable[Caution]) -> None:
            for each in cautions:
                sheet.caution(each)

        cautioned(said[: len(rows.sender)])

        # Caution 2 has said it of one the host does not allow.
        if source.get("documented") == "needs_host_setting":
            sheet.words(
                "",
                "Your host may refuse this address until a setting there is "
                "on.",
            )

            # Under caution 7 it would push To off a small screen; the
            # outcome gives it, should the host refuse.
            link = one_line(str(source.get("reference") or ""))

            if link and not rows.sender:
                sheet.words("", link)

        own = [
            one_line(str(each.get("address")))
            for each in self.people("from_choices")
            if each.get("own") is True
        ]

        if source.get("own") is False and own:
            sheet.words(
                "",
                f"The recipient may still see {own[0]}.",
            )

        self.people_rows(sheet, "To", "to")
        cautioned(rows.to)
        self.people_rows(sheet, "Cc", "cc")
        cautioned(under_cc)
        self.fixed_rows(sheet)
        self.subject_row(sheet)
        cautioned(rows.subject)
        copy = self.plan.get("copy") or {}
        sheet.words(
            "Copy",
            f"Will be kept in {one_line(str(copy.get('folder') or 'Sent'))}"
            if copy.get("reason") is None
            else reply.not_kept(copy.get("reason")),
        )
        cautioned(rows.copy)

        if self.form.answers_none:
            sheet.words(
                "Answered", "No message: the one you were answering is gone"
            )

        elif self.kind.marks:
            reason = (self.plan.get("answered") or {}).get("reason")
            sheet.words(
                "Answered",
                "The original will be marked answered"
                if reason is None
                else reply.not_marked(reason),
            )

        if self.kind.draft:
            reason = (self.plan.get("draft") or {}).get("reason")
            sheet.words(
                "Draft",
                f"Will be removed from {self.folder}"
                if reason is None
                else f"Will stay in {self.folder}",
            )

            if reason is not None:
                sheet.caution(Caution(13, stays_words(reason)))

        self.whole_lists(sheet)

        for heading, tried in self.past.whole():
            sheet.lines.append("")
            sheet.say(heading)
            sheet.people("", [{"address": each} for each in tried])

        return self.kind.asks

    # ------------------------------------------------------------------------
    def subject_row(self, sheet: Sheet) -> None:
        subject = one_line(str(self.plan.get("subject") or ""))
        sheet.words(
            "Subject",
            subject or ("None" if self.kind.has_subject else ""),
        )

    # ------------------------------------------------------------------------
    def fixed_rows(self, sheet: Sheet) -> None:
        """What only a draft can have, where it has any."""
        if self.people("bcc"):
            self.people_rows(sheet, "Bcc", "bcc")

        for number, each in enumerate(self.people("headers")):
            name = one_line(str(each.get("name") or ""))
            sheet.words(
                "" if number else "Headers",
                f"{name}: {one_line(str(each.get('value') or ''))}",
            )

    # ------------------------------------------------------------------------
    def host_words(self) -> list[str]:
        """Once the host refused the address the mail is from, what it
        documents against it, and where."""
        source = self.source()
        link = one_line(str(source.get("reference") or ""))

        if source.get("documented") == "needs_host_setting":
            said = (
                "Your host may need a setting turned on before it takes this "
                "address"
            )

            return [f"{said}: {link}" if link else f"{said}."]

        if source.get("documented") == "not_allowed":
            said = "Your host's documentation says it refuses this address."

            return [said, link] if link else [said]

        return []

    # ------------------------------------------------------------------------
    def people_rows(self, sheet: Sheet, label: str, name: str) -> None:
        """Who is in To or Cc: the first few, where there are many."""
        people = self.people(name)

        if not people:
            sheet.words(label, "Nobody")

        elif len(people) <= self.FOLD_AFTER:
            sheet.people(label, people)

        else:
            sheet.people(label, people[: self.FOLD_AFTER])
            sheet.words(
                "",
                f"and {len(people) - self.FOLD_AFTER} more, all listed below",
            )

    # ------------------------------------------------------------------------
    def whole_lists(self, sheet: Sheet) -> None:
        for label, name in (("To", "to"), ("Cc", "cc"), ("Bcc", "bcc")):
            people = self.people(name)

            if len(people) > self.FOLD_AFTER:
                sheet.lines.append("")
                sheet.say(f"Everyone in {label} ({len(people)})")
                sheet.people("", people)

    # ------------------------------------------------------------------------
    def message_rows(self, sheet: Sheet) -> None:
        """What went, or did not, under what became of it."""
        sheet.lines.append("")
        sheet.words("From", one_line(str(self.source().get("address") or "")))
        self.people_rows(sheet, "To", "to")
        self.people_rows(sheet, "Cc", "cc")
        self.fixed_rows(sheet)
        self.subject_row(sheet)
        self.whole_lists(sheet)

    # ------------------------------------------------------------------------
    def sending_rows(self, sheet: Sheet) -> str:
        sending = self.sending
        elapsed = int(clock() - sending.since) if sending is not None else 0

        if sending is not None and sending.handed_over:
            title = self.kind.sent
            doing = (
                "Keeping the copy"
                if (self.plan.get("copy") or {}).get("reason") is None
                else "Finishing"
            )

        else:
            title = "Sending"
            doing = (
                self.kind.stopping
                if sending is not None and sending.stopping
                else self.kind.sending
            )

        sheet.say(f"{doing} ... {elapsed} s")

        if elapsed > LONG_AFTER:
            sheet.say(SENDING_LONG)

        self.message_rows(sheet)

        return title

    # ------------------------------------------------------------------------
    def outcome_rows(self, sheet: Sheet) -> str:
        assert self.sending is not None
        outcome = self.sending.end()
        title = {
            Outcome.SENT: self.sent_rows,
            Outcome.SENT_REST_UNKNOWN: self.sent_rows,
            Outcome.NOT_SENT: self.not_sent_rows,
            Outcome.MAYBE: self.maybe_rows,
        }[outcome](sheet, self.sending)
        self.message_rows(sheet)

        return title

    # ------------------------------------------------------------------------
    @staticmethod
    def said(sheet: Sheet, answer: object) -> None:
        """mailctl's own words for what went wrong, last: they are long."""
        words = (
            error_message(answer)
            if isinstance(answer, ApiError)
            else one_line(str(answer))
        )
        sheet.say(f"mailctl said: {words}")

    # ------------------------------------------------------------------------
    def sent_rows(self, sheet: Sheet, sending: Sending) -> str:
        if sending.stopping:
            sheet.say("It was sent before it could be stopped.")

        if sending.unfinished():
            sheet.warn("Do not send it again.")

        for words in self.memory.outcome_lines(self.folder):
            sheet.warn(words)

        if sending.outcome is Outcome.SENT_REST_UNKNOWN:
            sheet.words("Copy", "Not known")
            sheet.caution(Caution(0, UNKNOWN_COPY))

            if self.kind.marks:
                sheet.words("Answered", "Not known")
                sheet.caution(Caution(0, UNKNOWN_MARK))

            if self.kind.draft:
                sheet.words("Draft", "Not known")
                sheet.caution(Caution(0, NOT_KNOWN))

            self.said(sheet, sending.answer)

            return self.kind.sent

        copy = sending.part("copy")
        only = (
            f"The draft in {self.folder} still has the text."
            if sending.draft_there
            else "This text is the only copy. It is lost when you leave."
        )
        folder = one_line(str(copy.get("folder") or "Sent"))
        why = self.why_failed(copy)

        if copy.get("kept") is True:
            sheet.words("Copy", f"Kept in {folder}")

        elif sending.left_out("copy") is not None:
            sheet.words(
                "Copy", reply.not_kept(sending.left_out("copy"), sent=True)
            )
            sheet.words("", only)

        elif copy.get("kept") is False:
            sheet.words("Copy", "Not kept")
            sheet.caution(
                Caution(0, f"{why.strip()} {only}".strip())
                if sending.draft_there
                else Caution(0, f"{only}{why}")
            )

        else:
            sheet.words("Copy", "Not known")
            sheet.caution(
                Caution(
                    0,
                    f"It may or may not be in {folder}.{why}",
                )
            )

        if self.kind.marks:
            self.answered_rows(sheet, sending)

        if self.kind.draft:
            self.draft_rows(sheet, sending)

        return self.kind.sent

    # ------------------------------------------------------------------------
    def draft_rows(self, sheet: Sheet, sending: Sending) -> None:
        """What became of the stored draft."""
        part = sending.part("draft")
        notice = one_line(str(part.get("notice") or ""))

        if part.get("removed") is True:
            sheet.words("Draft", f"Removed from {self.folder}")

        elif part.get("reason") == "already_gone":
            sheet.words("Draft", f"Was gone from {self.folder} already")

        else:
            sheet.words(
                "Draft",
                f"Still in {self.folder}"
                if sending.draft_there
                else "Not known",
            )
            sheet.caution(
                Caution(0, f"mailctl said: {notice}" if notice else NOT_KNOWN)
            )

    # ------------------------------------------------------------------------
    def answered_rows(self, sheet: Sheet, sending: Sending) -> None:
        answered = sending.part("answered")
        why = self.why_failed(answered)

        if answered.get("marked") is True:
            sheet.words("Answered", "The original is marked answered")

        elif sending.left_out("answered") is not None:
            sheet.words(
                "Answered",
                reply.not_marked(sending.left_out("answered"), sent=True),
            )

        elif answered.get("marked") is False:
            sheet.words("Answered", "The original is not marked answered")
            sheet.caution(Caution(0, why.strip() or "It failed."))

        else:
            sheet.words("Answered", "Not known")
            sheet.caution(Caution(0, f"{UNKNOWN_MARK}{why}"))

    # ------------------------------------------------------------------------
    @staticmethod
    def why_failed(part: dict) -> str:
        error = part.get("error")
        words = error.get("message") if isinstance(error, dict) else None

        return f" mailctl said: {one_line(str(words))}" if words else ""

    # ------------------------------------------------------------------------
    def not_sent_rows(self, sheet: Sheet, sending: Sending) -> str:
        exc = sending.answer
        code = error_code(exc)

        if sending.stopping and getattr(exc, "code", None) == CANCELLED:
            sheet.say("You stopped it.")

        if sending.earlier:
            sheet.say("This try sent nothing.")

            for words in sending.earlier:
                sheet.warn(
                    f"{words} {self.kind.ask_before}"
                    if "may have" in words
                    else words
                )

        else:
            sheet.say("Nothing went to anybody.")

        if code == "sender_refused":
            for words in self.host_words():
                sheet.say(words)

        sheet.say(self.kind.kept)

        if code in retry.PASSWORD_CODES:
            if self.mailctl.asked_password or code == "password_declined":
                sheet.say(
                    "p asks for the password again, then opens the review; "
                    "you send from there."
                )

            else:
                sheet.say(f"{CORRECT_PASSWORD} {self.kind.quit_prints}")

        else:
            sheet.say("p opens the review; you send from there.")

        if self.fixable:
            sheet.say("f goes to the address to change.")

        if code in retry.LOGIN_CODES:
            sheet.say(CHECK)

        sheet.say("Esc goes back to the form.")
        self.said(sheet, exc)

        return "Not sent"

    # ------------------------------------------------------------------------
    def maybe_rows(self, sheet: Sheet, sending: Sending) -> str:
        sheet.warn(
            "Ask the recipient before you send it again. No copy is in the "
            "folder for sent mail, and that says nothing about whether it "
            "went."
        )

        # One that may have gone before this one, at its own time.
        for words in sending.earlier:
            sheet.warn(words)

        sheet.say(self.kind.if_they_have)
        sheet.say(self.kind.kept)
        sheet.say("Esc goes back to the form.")
        self.said(sheet, sending.answer)

        return self.kind.maybe

    # ########################################################################
    # Commands
    # ########################################################################

    # ------------------------------------------------------------------------
    @property
    def fixable(self) -> bool:
        """Whether it was not sent for an address the form can change."""
        sending = self.sending

        return (
            sending is not None
            and sending.outcome is Outcome.NOT_SENT
            and error_code(sending.answer)
            in ("sender_refused", "recipients_refused")
        )

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        sending = self.sending
        over = self.state == self.OVER and not self.fresh

        if action in ("send", "send_again"):
            if self.state != self.REVIEW or not self.drawn:
                return False

            if action == "send_again" and not self.shift:
                return False

            if self.rests:
                return None

            return None if self.shift and action == "send" else True

        if action == "try_to_stop":
            if self.state != self.SENDING or sending is None:
                return False

            return None if sending.handed_over or sending.stopping else True

        if action == "back" and self.state == self.SENDING:
            return False

        if action == "back" and self.state == self.OVER and self.fresh:
            return None

        if action == "done":
            return over and self.wait is None

        if action in ("again", "fix", "check"):
            if (
                self.state != self.OVER
                or sending is None
                or sending.outcome is not Outcome.NOT_SENT
            ):
                return False

            if action == "fix" and not self.fixable:
                return False

            if action == "check" and (
                error_code(sending.answer) not in retry.LOGIN_CODES
            ):
                return False

            return None if self.fresh or self.wait is not None else True

        return super().check_action(action, parameters)

    # ------------------------------------------------------------------------
    def reworded(self, action: str) -> str:
        if action == "back" and self.state == self.OVER and self.went:
            return "Done"

        if action == "send":
            return "Send anyway" if self.marks else self.kind.send

        return ""

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action in ("send", "send_again") and self.rests:
            return "not in the first second."

        if action == "send":
            return self.kind.needs_shift

        if action == "try_to_stop":
            if self.sending is not None and self.sending.handed_over:
                return self.kind.cannot_stop

            return "already trying to stop it."

        return None

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        action = str(event.button.id).removeprefix("do-")

        if action == "send" and self.shift:
            action = "send_again"

        if action in ("send", "send_again") and self.rests:
            assert self.rest is not None
            self.rest.dropped = True
            self.count_marks()

            return

        if self.check_action(action, ()) is True:
            getattr(self, f"action_{action}")()

    # ------------------------------------------------------------------------
    def action_send_again(self) -> None:
        self.action_send()

    # ------------------------------------------------------------------------
    def action_send(self) -> None:
        self.state = self.SENDING
        self.rest = None
        self.sending = Sending(self.plan_id, self.plan, self.past, self.kind)
        self.form.last = Tried(self.plan, self.draft.fields)
        self.mailctl.send_mail(self.sending, self)
        self.ticking = self.set_interval(0.5, self.draw)
        self.draw(top=True)
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def action_try_to_stop(self) -> None:
        if self.sending is not None:
            self.sending.stopping = True

            if self.sending.call is not None:
                self.mailctl.client.cancel(self.sending.call)

        self.draw()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def handed_over(self) -> None:
        """mailctl said that the mail was sent."""
        self.draw()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def ended(self) -> None:
        """The send has its answer: show what became of the mail, taking
        no key until it has been seen a moment."""
        assert self.sending is not None

        if self.ticking is not None:
            self.ticking.stop()
            self.ticking = None

        if error_code(self.sending.answer) == "draft_already_sent" and (
            self.leave_sent_already()
        ):
            return

        self.form.tried = self.sending.end()
        self.note_draft(self.sending)
        self.state = self.OVER
        self.fresh = True
        self.unseen = True
        self.show_status("")
        self.query_one(Shutter).shut()
        self.draw(top=True)
        self.query_one("#review-actions").disabled = True
        self.refresh_bindings()

        if self.app.screen is self:
            self.now_seen()

    # ------------------------------------------------------------------------
    def leave_sent_already(self) -> bool:
        """The draft was sent already, and nothing went now: that is no try,
        and the form says so."""
        sending = self.sending

        if sending is None or sending.outcome is not Outcome.NOT_SENT:
            return False

        self.past.unsent = False
        self.mailctl.sending = None
        self.leave_with(Left(reviewed=True, refusal=sending.answer))

        return True

    # ------------------------------------------------------------------------
    def leave_with(self, left: Left) -> None:
        """Back to the form, once whatever is over the review has gone: an
        answer can come under another section, or under a popup."""
        self.leaving = left
        self.dismiss(left)

    # ------------------------------------------------------------------------
    def note_draft(self, sending: Sending) -> None:
        """Remember what the send left of the draft: gone, or there to be
        sent again by mistake."""
        stored = self.form.stored

        if stored is None or not sending.went:
            return

        if sending.done:
            self.mailctl.draft_ended(stored.key)
            stored.gone = "sent"

        else:
            self.memory.sent = datetime.now().strftime("%H:%M")

    # ------------------------------------------------------------------------
    def now_seen(self) -> None:
        self.unseen = False
        self.set_timer(OUTCOME_REST, self.rested)

    # ------------------------------------------------------------------------
    def rested(self) -> None:
        if self.removed:
            return

        self.fresh = False
        self.query_one("#review-actions").disabled = False
        self.query_one("#review-pane").focus(scroll_visible=False)
        self.draw()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def to_form(self) -> None:
        """Back to the form at once, to be saved before quitting."""
        if self.state == self.REVIEW:
            self.discarding(self.plan_id)
            self.dismiss(Left(reviewed=True))

        elif self.state == self.OVER:
            self.leave_outcome()

    # ------------------------------------------------------------------------
    def action_done(self) -> None:
        self.action_back()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        if self.state == self.REVIEW:
            self.discarding(self.plan_id)
            self.dismiss(
                Left(
                    reviewed=True,
                    correct=reply.to_correct(
                        reply.review_rows(self.plan, self.draft, self.kind)
                    ),
                )
            )

        elif self.state == self.OVER:
            self.leave_outcome()

    # ------------------------------------------------------------------------
    def leave_outcome(self, **how: Any) -> None:
        """Back to the form, or past it to Mail once sent."""
        sending = self.sending
        assert sending is not None
        self.mailctl.sending = None
        words = sending.afterwards()
        code = error_code(sending.answer)

        # The row holds one of the two, and the draft itself comes first.
        if (
            self.went
            and self.memory.another()
            and (not self.kind.draft or sending.done)
        ):
            words = "Sent. The drafts folder may hold a copy. Don't send it."

        self.leave_with(
            Left(
                tried=sending.outcome,
                sent=self.went,
                answered=sending.marked,
                words=words,
                gone=str(code) if self.kind.draft and code in GONE else "",
                **how,
            )
        )

    # ------------------------------------------------------------------------
    def action_fix(self) -> None:
        assert self.sending is not None
        refused = reply.refused_in(self.sending.answer)

        if refused:
            self.leave_outcome(refused=tuple(refused))

        else:
            self.leave_outcome(fix_from=True)

    # ------------------------------------------------------------------------
    def action_check(self) -> None:
        self.mailctl.open_check("check_connection")

    # ------------------------------------------------------------------------
    def action_again(self) -> None:
        self.plan_again()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="again")
    async def plan_again(self) -> None:
        """A fresh plan of the same mail, reviewed as the first was."""
        try:
            made = await self.form.plan_of(self.draft, self)

        except Stopped:
            return

        except ApiError as exc:
            self.leave_outcome(refusal=exc)

            return

        except ApiGone:
            return

        if not self.is_active:
            self.discarding(str(made.get("plan_id", "")))
            self.show_status("Not reviewed yet: press p again.", True)

            return

        self.plan_id = str(made.get("plan_id", ""))
        self.plan = (made.get("document") or {}).get("plan") or {}
        self.mailctl.sending = None
        self.sending = None
        self.show_review()

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        if isinstance(result, dict):
            self.discarding(str(result.get("plan_id", "")))
