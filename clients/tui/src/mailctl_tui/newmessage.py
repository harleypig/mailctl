"""A new message, written on the form a reply is (#542 - a new message in
the TUI).

This holds what differs from a reply: the form is filled in from what
``initialize`` said, all of it is the user's own typing, and what may already
have been sent is remembered, with whom it was to, for as long as the form is
open. The rest is :class:`.replyform.WriteScreen` and
:mod:`.replysend`. The design is ``clients/tui/design/new-message.md``.
"""

from __future__ import annotations

from dataclasses import dataclass

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Select, Static

from . import reply
from .reply import Draft, Kind, Outcome
from .replyform import (
    ANOTHER,
    CHOOSE_SENDER,
    NOTHING_WRITTEN,
    ReplyField,
    WriteFields,
    WriteScreen,
    from_choices,
)
from .replysend import Sending
from .text import block, one_line

__all__ = ["MESSAGE", "MessageScreen", "Tries"]

MESSAGE = Kind(
    plan="mail.send.plan",
    execute="mail.send.execute",
    preparing="Review the message",
    discard="Discard this message?",
    discard_maybe="This message may have been sent. What is here may be the "
    "only record of it.",
    discard_unsent="Your message was not sent. It is lost if you discard it.",
    asks="Send this message?",
    send="Send message",
    no_copy="There will be no copy of this message once it is sent.",
    needs_shift="it may have been sent already; Y sends anyway.",
    sending="Sending your message",
    stopping="Trying to stop the message",
    sent="Message sent",
    cannot_stop="the message was sent; it can't be stopped.",
    not_sent="Message not sent",
    maybe="Your message may have been sent",
    kept="What you wrote is kept while this message is open.",
    if_they_have="If the recipient has it, discard this message. If not, "
    "send it again from the form.",
    quit_prints="Quitting prints your message in the terminal.",
    ask_first="Ask them first.",
    ask_before="Ask them before you send again.",
    goes_back="Enter goes back to Mail.",
    unfinished="Sent; a copy may not have been kept. Don't send it again.",
    not_now="Not sent now, but it may have been sent earlier.",
    quit_sending="Your message is being sent. If you quit now, you may "
    "never know whether it was sent.",
    quit_sent="The message was sent, but its copy may not be kept if you "
    "quit now.",
    quit_unsent="Your message was not sent. Quitting prints it in the "
    "terminal.",
    quit_maybe="Your message may have been sent. Quitting prints it in the "
    "terminal.",
    stands="Your message is still open, and what you wrote is kept until "
    "you quit.",
    prompt_unsent="The message is not sent yet. Sending it needs the "
    "password.",
    prompt_sent="Message sent. The password is only to keep a copy.",
    printed_maybe="Your message may have been sent. Ask the recipient "
    "before you send it again.",
    printed_no_copy="Your message was sent. A copy may not have been kept, "
    "so here it is:",
    file="message.txt",
    folder="mailctl-message-",
    has_subject=True,
)

MESSAGE_SENT = "Your message was sent."
CHANGED_SINCE = (
    "These are the addresses of the last try. Changes to them since are not "
    "shown."
)


# ############################################################################
# What became of earlier tries
# ############################################################################


@dataclass(frozen=True)
class Try:
    """A try that may have been sent: when, and whom its plan had in To."""

    when: str
    to: tuple[str, ...]


class Tries:
    """What became of the tries from one form, in place of :class:`.Past`:
    a new message has nothing else to be known again by."""

    # As the review folds To and Cc.
    # TODO: #601 - review_people (advanced): most listed at the top
    FOLD_AFTER = 3

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        self.gone: list[Try] = []
        self.unsent = False

    # ------------------------------------------------------------------------
    @property
    def maybe(self) -> bool:
        return bool(self.gone)

    # ------------------------------------------------------------------------
    def note(
        self, outcome: Outcome, _marked: bool, now: str, to: list[str]
    ) -> None:
        """Remember ``outcome``. Two that may have gone to the same people
        are one, at the later time."""
        self.unsent = outcome is Outcome.NOT_SENT

        if outcome is Outcome.MAYBE:
            people = {each.casefold() for each in to}
            self.gone = [
                each
                for each in self.gone
                if {one.casefold() for one in each.to} != people
            ]
            self.gone.append(Try(now, tuple(to)))

    # ------------------------------------------------------------------------
    def earlier(self) -> list[str]:
        """Each that may have gone, before the one there may be now."""
        return self.reached("An earlier try, at {},")

    # ------------------------------------------------------------------------
    def reached(self, which: str) -> list[str]:
        """Whom each that may have gone was to, the oldest first, ``which``
        naming it by its time."""
        words = []

        for each in self.gone:
            named = [one_line(one) for one in each.to[: self.FOLD_AFTER]]
            more = len(each.to) - len(named)
            words.append(
                f"{which.format(each.when)} may have reached "
                f"{', '.join(named)}{f' and {more} more' if more else ''}."
            )

        return words

    # ------------------------------------------------------------------------
    def whole(self) -> list[tuple[str, list[str]]]:
        return [
            (
                f"The try at {each.when} may have reached ({len(each.to)})",
                list(each.to),
            )
            for each in self.gone
            if len(each.to) > self.FOLD_AFTER
        ]


# ----------------------------------------------------------------------------
def people_line(label: str, people: object) -> list[str]:
    """``people`` of a plan on the one line printed of them, each address
    before the name; none, where there is nobody."""
    named = [
        one_line(str(each.get("address") or ""))
        + (
            f' "{name}"'
            if (name := one_line(str(each.get("name") or "")))
            else ""
        )
        for each in (people if isinstance(people, list) else [])
        if isinstance(each, dict)
    ]

    return [f"{label}: {', '.join(named)}"] if named else []


# ############################################################################
# The form
# ############################################################################


class MessageFields(WriteFields, can_focus=False):
    TO_HINT = "addresses, separated by commas"

    # ------------------------------------------------------------------------
    def compose_about(self) -> ComposeResult:
        with Horizontal(classes="field"):
            yield Static("Subject", classes="label", markup=False)
            yield ReplyField(id="subject")


class MessageScreen(WriteScreen):
    """A new message, from one of the addresses ``sending`` lists, as
    ``initialize`` gave them."""

    KIND = MESSAGE

    # ------------------------------------------------------------------------
    def __init__(self, sending: dict):
        super().__init__()
        self.given = {"from_choices": sending.get("addresses")}
        self.tries = Tries()

    # ------------------------------------------------------------------------
    @property
    def past(self) -> Tries:
        return self.tries

    # ------------------------------------------------------------------------
    @property
    def own(self) -> str | None:
        """The mailbox's own address, where mailctl knows it."""
        for each in self.choices():
            if each.get("own"):
                return str(each["address"])

        return None

    # ------------------------------------------------------------------------
    def compose_form(self) -> ComposeResult:
        yield MessageFields(self.given, self.own)

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        self.opened(self.query_one("#from" if self.own is None else "#to"))

    # ########################################################################
    # What the form holds
    # ########################################################################

    # ------------------------------------------------------------------------
    def choices(self) -> list[dict]:
        return from_choices(self.given)

    # ------------------------------------------------------------------------
    def changed(self) -> bool:
        """Anything typed but blanks: all of it is the user's own."""
        if not self.filled:
            return False

        held = [
            self.written,
            *(self.value(name) for name in ("to", "cc", "subject")),
        ]

        if self.query_one("#from", Select).value == ANOTHER:
            held.append(self.value("from-other"))

        return any(each.strip() for each in held)

    # ------------------------------------------------------------------------
    def asks_first(self) -> bool:
        return self.tried is not None or super().asks_first()

    # ------------------------------------------------------------------------
    def printed(self, sending: Sending | None) -> str:
        """The recipients are the last try's as mailctl read them: what
        stands in the fields now may be a password typed there."""
        outcome = sending.end() if sending is not None else self.tried

        if outcome is None or self.last is None:
            return ""

        if sending is None and outcome.went:
            # Left already, with whatever there was to say of its copy.
            return MESSAGE_SENT

        plan = self.last.plan

        if sending is not None and sending.went:
            if sending.kept:
                return MESSAGE_SENT

            subject = str(plan.get("subject") or "")
            text = str(plan.get("body") or "")

            return "\n".join(
                [
                    MESSAGE.printed_no_copy,
                    "",
                    *self.message_lines(plan, subject, text),
                ]
            )

        lines = ["Your message was not sent."]

        if self.past.maybe:
            lines = [
                MESSAGE.printed_maybe,
                *self.past.reached("The try at {}"),
            ]

        asked = self.last.params
        since = any(
            reply.as_field(self.value(name)) != asked[name]
            for name in ("to", "cc")
        )

        return "\n".join(
            [
                *lines,
                "",
                *([CHANGED_SINCE] if since else []),
                *self.message_lines(plan, self.value("subject"), self.written),
            ]
        )

    # ------------------------------------------------------------------------
    @staticmethod
    def message_lines(plan: dict, subject: str, text: str) -> list[str]:
        subject = one_line(subject)

        return [
            *people_line("To", plan.get("to")),
            *people_line("Cc", plan.get("cc")),
            *([f"Subject: {subject}"] if subject else []),
            "",
            block(text).rstrip("\n"),
        ]

    # ########################################################################
    # What it shows, and commands
    # ########################################################################

    # ------------------------------------------------------------------------
    def show_title(self) -> None:
        self.query_one("#reply-title", Static).update("New message")
        self.show_earlier()

    # ------------------------------------------------------------------------
    def missing(self) -> tuple[str, str] | None:
        if not self.sender:
            typed = self.query_one("#from", Select).value == ANOTHER

            return CHOOSE_SENDER, "from-other" if typed else "from"

        if not reply.as_field(self.value("to")):
            return "nobody is in To.", "to"

        if not self.written.strip():
            return NOTHING_WRITTEN, "text"

        return None

    # ------------------------------------------------------------------------
    def draft(self) -> Draft:
        return Draft(
            {},
            {
                "from": self.sender,
                "to": reply.as_field(self.value("to")),
                "cc": reply.as_field(self.value("cc")),
                "subject": self.value("subject"),
                "text": self.written,
            },
        )
