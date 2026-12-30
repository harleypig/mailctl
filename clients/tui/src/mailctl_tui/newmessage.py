"""A new message, written on the form a reply is (#542 - a new message in
the TUI).

This holds what differs from a reply: the form is filled in from what
``initialize`` said, all of it is the user's own typing, and what may already
have been sent is remembered, with whom it was to, for as long as the form is
open. The rest is :class:`.replyform.WriteScreen` and
:mod:`.replysend`. The design is ``clients/tui/design/new-message.md``.
"""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Select, Static

from . import reply
from .drafting import BACK_TO_MAIL, SAVE_FIRST
from .drafts import Tries
from .reply import Draft, Kind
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
    discard="Keep this message?",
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
    goes_back=BACK_TO_MAIL,
    unfinished="Sent; a copy may not have been kept. Don't send it again.",
    not_now="Not sent now, but it may have been sent earlier.",
    quit_sending="Your message is being sent. If you quit now, you may "
    "never know whether it was sent.",
    quit_sent="The message was sent, but its copy may not be kept if you "
    "quit now.",
    quit_unsent="Your message was not sent. Quitting without saving prints "
    "it in the terminal.",
    quit_maybe="Your message may have been sent. Quitting without saving "
    "prints it in the terminal.",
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
    "To and Cc as mailctl last checked them. Later changes are not shown."
)
NEVER_CHECKED = (
    "What you typed in To and Cc is not printed: mailctl never checked it."
)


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


# ----------------------------------------------------------------------------
def message_lines(
    read: dict, fixed: dict, subject: str, text: str
) -> list[str]:
    """A message as it is printed: To and Cc of the plan ``read``, and the
    Bcc and added headers that ``fixed`` holds."""
    subject = one_line(subject)
    headers = fixed.get("headers")

    return [
        *people_line("To", read.get("to")),
        *people_line("Cc", read.get("cc")),
        *people_line("Bcc", fixed.get("bcc")),
        *(
            f"{one_line(str(each.get('name') or ''))}: "
            f"{one_line(str(each.get('value') or ''))}"
            for each in (headers if isinstance(headers, list) else [])
            if isinstance(each, dict)
        ),
        *([f"Subject: {subject}"] if subject else []),
        "",
        block(text).rstrip("\n"),
    ]


# ############################################################################
# The form
# ############################################################################


class MessageFields(WriteFields, can_focus=False):
    TO_HINT = "addresses, separated by commas"

    # ------------------------------------------------------------------------
    def compose_about(self) -> ComposeResult:
        with Horizontal(classes="field"):
            yield Static("Subject", classes="label", markup=False)
            yield ReplyField(self.opening("subject"), id="subject")


class MessageScreen(WriteScreen):
    """A new message, from one of the addresses ``sending`` lists, as
    ``initialize`` gave them."""

    KIND = MESSAGE

    # ------------------------------------------------------------------------
    def __init__(self, sending: dict):
        super().__init__()
        self.given = {"from_choices": sending.get("addresses")}

    # ------------------------------------------------------------------------
    @property
    def past(self) -> Tries:
        return self.memory.tries

    # ------------------------------------------------------------------------
    def fields(self) -> dict[str, Any]:
        sender = self.sender

        return {
            **({"from": sender} if sender else {}),
            "to": reply.as_field(self.value("to")),
            "cc": reply.as_field(self.value("cc")),
            "subject": self.value("subject"),
            "text": self.written,
        }

    # ------------------------------------------------------------------------
    def first_params(self, fields: dict) -> dict:
        return fields

    # ------------------------------------------------------------------------
    def nothing_written(self) -> bool:
        return not any(
            each.strip()
            for each in (
                self.written,
                *(self.value(name) for name in ("to", "cc", "subject")),
            )
        )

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

            return "\n".join(
                [
                    MESSAGE.printed_no_copy,
                    "",
                    *message_lines(
                        plan,
                        plan,
                        str(plan.get("subject") or ""),
                        str(plan.get("body") or ""),
                    ),
                ]
            )

        return "\n".join([*self.tried_lines(), "", self.message_text()])

    # ------------------------------------------------------------------------
    def tried_lines(self) -> list[str]:
        if self.past.maybe:
            return [
                MESSAGE.printed_maybe,
                *self.past.reached("The try at {}"),
            ]

        return ["Your message was not sent."]

    # ------------------------------------------------------------------------
    def message_text(self) -> str:
        # Never To and Cc as they stand: a password may be typed there.
        now = tuple(reply.as_field(self.value(name)) for name in ("to", "cc"))
        note = ""

        if self.last_asked is None:
            note = NEVER_CHECKED * any(now)

        elif now != self.last_asked:
            note = CHANGED_SINCE

        stored = self.stored
        fixed = (
            {"bcc": stored.bcc, "headers": stored.headers} if stored else {}
        )

        return "\n".join(
            [
                *([note] if note else []),
                *message_lines(
                    self.last_read,
                    fixed,
                    self.value("subject"),
                    self.written,
                ),
            ]
        )

    # ########################################################################
    # What it shows, and commands
    # ########################################################################

    # ------------------------------------------------------------------------
    def show_title(self) -> None:
        self.query_one("#reply-title", Static).update(
            Text(self.titled("New message"))
        )
        self.show_earlier()

    # ------------------------------------------------------------------------
    def missing(self) -> tuple[str, str] | None:
        if self.save_first:
            return SAVE_FIRST, "text"

        if not self.sender:
            typed = self.query_one("#from", Select).value == ANOTHER

            return CHOOSE_SENDER, "from-other" if typed else "from"

        if self.stored is None and not reply.as_field(self.value("to")):
            return "nobody is in To.", "to"

        if not self.written.strip():
            return NOTHING_WRITTEN, "text"

        return self.stored_missing()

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
