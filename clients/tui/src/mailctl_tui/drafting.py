"""Saving what a form holds as a draft, and leaving the form (#544 - drafts
in the TUI): what a reply, a new message and a stored draft have in common.

A save is a plan and its execute at once. Ctrl+D lets the user type on
meanwhile; any other save shuts the form, since the form closes, or is sent,
on its answer. Once a form is stored it belongs to that draft, and later
saves send only what changed, so that mailctl keeps the rest.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from textual import work
from textual.widgets import Button, Input, Static

from . import pause, retry
from .client import CANCELLED, NO_METHOD, ApiError, ApiGone
from .draftask import (
    DeleteDraftScreen,
    DeleteTooScreen,
    KeepScreen,
    WithoutScreen,
)
from .drafts import (
    GONE,
    OLD_TO_SAVE,
    UNVOUCHED,
    Copy,
    Key,
    Memory,
    anew,
    asks_about,
    holds_words,
    saved_words,
    short,
    stored_kind,
)
from .fit import cut
from .frame import Framed
from .matches import go_to
from .popup import ErrorScreen, error_words
from .render import error_code
from .reply import Kind, Outcome, Sheet
from .replybox import Shutter
from .wait import Stopped, Wait

if TYPE_CHECKING:
    from .replyform import Closed
    from .replysend import Sending

__all__ = ["Drafting", "Save", "Stored"]

SAVE_PLAN = "mail.draft.save.plan"
SAVE = "mail.draft.save.execute"
DISCARD_PLAN = "mail.draft.discard.plan"
DISCARD = "mail.draft.discard.execute"

NOT_SAVED = "The draft was not saved."
MAY_BE_SAVED = "The draft may have been saved."
EMPTIED = "The draft is empty now. Discard it, or write something."
STILL_SAVING = "the draft is still being saved."
WAITING_TO_HEAR = "Esc: waiting to hear whether the draft was saved."
CORRECT_ADDRESS = "Not saved: correct the address, or clear it."
HEADING = "Save as a draft"
DELETE_HEADING = "Delete this draft"
NOT_KEPT = "What you wrote is not kept anywhere."

UNEXPECTED = -32603


@dataclass
class Stored:
    """The draft a form belongs to: ``fields``, as the form last stood to
    it; ``at``, when it was saved from here; what mailctl holds of it that
    no field does; and in ``gone`` how it was found to be there no more."""

    key: Key
    fields: dict[str, Any]
    at: str = ""
    to: list = field(default_factory=list)
    cc: list = field(default_factory=list)
    bcc: list = field(default_factory=list)
    headers: list = field(default_factory=list)
    subject: str = ""
    answers: dict | None = None
    in_reply_to: bool = False
    marked: bool = True
    lost: dict = field(default_factory=dict)
    gone: str = ""

    # ------------------------------------------------------------------------
    @classmethod
    def read(cls, key: Key, held: dict, fields: dict, at: str = "") -> Stored:
        """From a ``mail.draft.show``'s draft, or a save's plan."""

        def those(name: str) -> list:
            found = held.get(name)

            return found if isinstance(found, list) else []

        answers = held.get("answers")

        return cls(
            key,
            fields,
            at,
            to=those("to"),
            cc=those("cc"),
            bcc=those("bcc"),
            headers=those("headers"),
            subject=str(held.get("subject") or ""),
            answers=answers if isinstance(answers, dict) else None,
            in_reply_to=bool(held.get("in_reply_to")),
            marked=held.get("marked_as_draft") is not False,
        )


@dataclass
class Save:
    """A save under way: why, ``"key"``, ``"close"``, ``"quit"`` or
    ``"send"``; what of the form it saves; and since when."""

    by: str
    fields: dict[str, Any]
    began: float
    plan: dict = field(default_factory=dict)
    # Whether the request that writes has gone, and whether Escape has
    # asked for it to be stopped.
    writing: bool = False
    stopped: bool = False
    wait: Wait | None = None

    # ------------------------------------------------------------------------
    def answered(self) -> dict | None:
        """The result, where one came though nobody waits for it now."""
        call = self.wait.call if self.wait is not None else None

        if (
            not self.writing
            or call is None
            or not call.future.done()
            or call.future.cancelled()
            or call.future.exception() is not None
        ):
            return None

        found = call.future.result()

        return found if isinstance(found, dict) else None


# ----------------------------------------------------------------------------
def named(people: list) -> list[str]:
    """``people`` as a plan is asked with them, their names too."""
    found = []

    for each in people:
        if not isinstance(each, dict) or not each.get("address"):
            continue

        name = str(each.get("name") or "")
        quoted = name.replace("\\", "\\\\").replace('"', '\\"')
        address = str(each["address"])
        found.append(f'"{quoted}" <{address}>' if name else address)

    return found


class Drafting(Framed):
    """The part of a form that its draft is about. ``memory`` is what no
    stored copy can say (:mod:`.drafts`)."""

    KIND: ClassVar[Kind]

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.filled = False
        self.planning = False
        self.tried: Outcome | None = None
        self.refused: dict[str, str] = {}
        self.memory = Memory()
        self.stored: Stored | None = None
        self.saving: Save | None = None
        # How the last save failed: "failed", or "unsure" where nobody can
        # say whether it did.
        self.failed_save = ""
        # Whether the user has said that something may be left out.
        self.agreed = False
        # The message a first save was to answer is gone.
        self.answers_none = False
        # Whether anything was done to the folder for drafts, and what the
        # last save's plan read of whoever the mail is to.
        self.touched = False
        self.last_read: dict = {}
        self.quit_saved = False
        # A failure that waits for the typing to stop.
        self.holds_failure = False

    # ########################################################################
    # What each form has of its own
    # ########################################################################

    # ------------------------------------------------------------------------
    def fields(self) -> dict[str, Any]:
        """Every field, as a save sends it; From only where there is one."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def first_params(self, fields: dict) -> dict:
        """What the first save sends."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def nothing_written(self) -> bool:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def changed(self) -> bool:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def close(self, closed: Closed) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def shut(self, shut: bool) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def show_all(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def refuse(self, refused: dict[str, str], first: str = "") -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def unreadable(self, exc: ApiError) -> bool:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def printed(self, sending: Sending | None) -> str:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def tried_lines(self) -> list[str]:
        """What quitting prints of tries, over the line on the draft."""
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def message_text(self) -> str:
        """The message, as quitting prints it."""
        raise NotImplementedError

    # ########################################################################
    # How the form stands to its draft
    # ########################################################################

    # ------------------------------------------------------------------------
    @property
    def drafts_folder(self) -> str:
        """The folder's name, as a line of words has it."""
        return short(
            self.stored.key[0]
            if self.stored is not None
            else self.mailctl.drafts_folder()
        )

    # ------------------------------------------------------------------------
    @property
    def in_store(self) -> bool:
        """Whether a draft of this is known to be stored."""
        return self.stored is not None and not self.stored.gone

    # ------------------------------------------------------------------------
    @property
    def kind(self) -> Kind:
        """The words and methods as the form now stands."""
        if self.stored is None or not self.in_store:
            return self.KIND

        kind = stored_kind(self.KIND, self.drafts_folder)
        kind = replace(kind, marks=self.stored.in_reply_to)

        if self.unsaved():
            kind = replace(kind, stands=self.KIND.stands)

        return kind

    # ------------------------------------------------------------------------
    def since_saved(self) -> dict[str, Any]:
        """The fields that differ from the stored draft's."""
        if self.stored is None or not self.filled:
            return {}

        then = self.stored.fields

        return {
            name: value
            for name, value in self.fields().items()
            if value != then.get(name)
        }

    # ------------------------------------------------------------------------
    def unsaved(self) -> bool:
        """Whether closing would lose something the user wrote."""
        if self.stored is None:
            return self.changed()

        return bool(self.stored.gone or self.since_saved())

    # ------------------------------------------------------------------------
    def emptied(self) -> bool:
        """Whether there is nothing left of a stored draft to save."""
        if self.stored is None or self.stored.bcc:
            return False

        held = self.fields()

        return not (
            held["to"]
            or held["cc"]
            or held.get("subject", self.stored.subject).strip()
            or held["text"].strip()
        )

    # ------------------------------------------------------------------------
    def state_words(self) -> str:
        """The right half of the title row."""
        if self.stored is None:
            return ""

        if self.unsaved():
            return "Changed since it was saved"

        return f"Saved as a draft at {self.stored.at}" * bool(self.stored.at)

    # ------------------------------------------------------------------------
    def draft_lines(self) -> list[str]:
        """What the draft has to warn of, under the title."""
        stored = self.stored
        folder = self.drafts_folder
        memory = self.memory

        if stored is None or not stored.gone:
            lines = memory.form_lines(folder)

        else:
            # Its own line says more than that an earlier one was gone.
            lines = replace(memory, gone="").form_lines(folder)
            lines.insert(
                0,
                f"The numbers in {folder} changed, so this draft can't be "
                "found again. It may still be there, or have been sent. "
                "Ctrl+D saves it as a new draft."
                if stored.gone == "renumbered"
                else f"This draft is no longer in {folder}. It may have been "
                "sent or deleted elsewhere. Ctrl+D saves it again.",
            )

        if stored is not None and not stored.gone:
            if words := holds_words(stored.lost):
                lines.append(words)

            if not stored.marked:
                lines.append(
                    "This message is not marked as a draft. You may have "
                    "received it, so it stays where it is."
                )

        return lines

    # ------------------------------------------------------------------------
    def titled(self, title: str) -> str:
        """``title`` with how the form stands to its draft beside its first
        line, which is cut where there is no room for both."""
        state = self.state_words()

        if not state:
            return title

        first, *rest = title.split("\n")
        room = max(10, self.size.width - 4 - len(state) - 2)
        first = cut(first, room).ljust(min(room, 21))

        return "\n".join([f"{first}{state}", *rest])

    # ########################################################################
    # Ctrl+D
    # ########################################################################

    # ------------------------------------------------------------------------
    def may_save(self) -> str:
        """Why Ctrl+D has nothing to do now; empty where it has."""
        if self.saving is not None:
            return STILL_SAVING

        if self.mailctl.old_drafts:
            return "this mailctl is too old to save drafts."

        if self.wait is not None or self.planning:
            return "the review is being prepared."

        if self.stored is None:
            return "nothing is written yet." * self.nothing_written()

        if self.stored.gone or self.since_saved() or self.stored.lost:
            return ""

        return "nothing has changed since it was saved."

    # ------------------------------------------------------------------------
    def action_save_draft(self) -> None:
        if self.emptied():
            self.show_status(EMPTIED, attention=True)

        else:
            self.save_by_key()

    # ------------------------------------------------------------------------
    @work(group="saving")
    async def save_by_key(self) -> None:
        await self.save("key")

    # ------------------------------------------------------------------------
    @work(group="saving")
    async def save_and_quit(self) -> None:
        if await self.save("quit"):
            self.quit_saved = True
            # Not from here: leaving cancels every worker, and this is one.
            self.mailctl.call_later(self.mailctl.leave)

    # ------------------------------------------------------------------------
    def save_params(self, fields: dict) -> dict:
        stored = self.stored

        if stored is None:
            return self.first_params(fields)

        if not stored.gone:
            return {
                "replaces": stored.key[2],
                "uidvalidity": stored.key[1],
                **self.since_saved(),
            }

        params = {
            "subject": stored.subject,
            **fields,
            "bcc": named(stored.bcc),
            "headers": [
                f"{each.get('name')}={each.get('value')}"
                for each in stored.headers
                if isinstance(each, dict)
            ],
        }

        # A field not changed still has the names in it.
        for name, people in (("to", stored.to), ("cc", stored.cc)):
            if fields[name] == stored.fields.get(name):
                params[name] = named(people)

        if stored.answers is not None:
            params |= {
                "answers": stored.answers.get("uid"),
                "folder": stored.answers.get("folder"),
                "uidvalidity": stored.answers.get("uidvalidity"),
            }

        return {name: value for name, value in params.items() if value != []}

    # ------------------------------------------------------------------------
    async def save(self, by: str) -> bool:
        """Save what is on the form now; whether that worked, and whoever
        asked is still to go on."""
        if self.emptied():
            self.show_status(EMPTIED, attention=True)

            return False

        stored = self.stored

        if (
            stored is not None
            and not stored.gone
            and not self.agreed
            and asks_about(stored.lost)
        ):
            try:
                answer = await self.question(
                    WithoutScreen(stored.lost, self.drafts_folder)
                )

            except Stopped:
                return False

            if answer != "without":
                return False

            self.agreed = True

        saving = self.saving = Save(by, self.fields(), pause.clock())
        params = self.save_params(saving.fields)
        self.refused.clear()
        self.show_status("")
        had = None

        if by != "key":
            had = self.query_one(Shutter).shut()
            self.shut(True)

        doing = "Saving the draft" + " first" * (by == "send")
        failure: ApiError | ApiGone | None = None
        document: Any = None

        try:
            made = await self.ask(
                SAVE_PLAN, params, doing=doing, if_stopped=NOT_SAVED
            )
            saving.plan = (made.get("document") or {}).get("plan") or {}
            saving.writing = True
            document = await self.ask(
                SAVE, {"plan_id": made.get("plan_id")}, doing=doing, write=True
            )

        except Stopped:
            pass

        except (ApiError, ApiGone) as exc:
            failure = exc

        if by != "key" and not saving.stopped:
            self.shut(False)

            if had is not None:
                had.focus(scroll_visible=False)

        if document is not None:
            self.saving = None
            words = self.now_saved(saving, document)
            self.show_all()
            self.say(words)
            self.mailctl.save_settled()

            return not saving.stopped

        if failure is not None:
            # Held until it was told: no second save before that.
            await self.save_failed(failure, saving, params)

        self.saving = None
        self.show_all()
        self.mailctl.save_settled()

        return False

    # ------------------------------------------------------------------------
    def say(self, words: str, attention: bool = False) -> None:
        self.show_status(words, attention)

        if self.mailctl.current_mode != self.SECTION:
            self.mailctl.show_message(words)

    # ------------------------------------------------------------------------
    def now_saved(self, saving: Save, document: dict) -> str:
        """The form belongs to the draft just saved; what to say of it."""
        result = document.get("result")
        result = result if isinstance(result, dict) else {}
        plan = saving.plan
        stored = self.stored
        before = stored.key if stored is not None and not stored.gone else None
        lost = plan.get("lost")
        lost = lost if isinstance(lost, dict) else {}

        if stored is not None and stored.gone:
            lost = stored.lost

        replaced = result.get("replaced")
        anew(self.memory, replaced, before, lost)
        key: Key = (
            str(result.get("folder") or plan.get("folder") or ""),
            result.get("uidvalidity"),
            int(result.get("uid") or 0),
        )
        now = datetime.now().strftime("%H:%M")
        self.stored = Stored.read(key, plan, saving.fields, now)
        self.last_read = plan
        self.failed_save = ""
        self.touched = True
        drafts = self.mailctl.drafts

        if before is not None:
            drafts.pop(before, None)

            if not isinstance(replaced, dict) or replaced.get("removed"):
                self.mailctl.draft_struck(before)

        drafts[key] = self.memory

        return saved_words(replaced, self.drafts_folder)

    # ------------------------------------------------------------------------
    def waiting(self, wait: Wait) -> None:
        super().waiting(wait)

        if self.saving is not None:
            self.saving.wait = wait

    # ------------------------------------------------------------------------
    def leave(self) -> None:
        """A save goes on in another section."""
        if self.saving is None:
            super().leave()

    # ------------------------------------------------------------------------
    def action_stop(self) -> None:
        """Escape during a save: a plan is dropped; a write is asked to
        stop, once, and its answer still counts. Either way nobody leaves."""
        saving = self.saving

        if saving is None or not saving.writing:
            if saving is not None:
                saving.stopped = True
                self.reopen(saving)

            super().action_stop()

            return

        if saving.stopped:
            self.show_status(WAITING_TO_HEAR)

            return

        saving.stopped = True
        self.reopen(saving)

        if saving.wait is not None and saving.wait.call is not None:
            self.mailctl.client.cancel(saving.wait.call)

        self.show_stopping("Stopping: Saving the draft ...")

    # ------------------------------------------------------------------------
    def reopen(self, saving: Save) -> None:
        if saving.by != "key":
            self.shut(False)
            part = getattr(self, "part", "text")
            self.query_one(f"#{part}").focus(scroll_visible=False)

    # ########################################################################
    # When a save fails
    # ########################################################################

    # ------------------------------------------------------------------------
    @property
    def typing_on(self) -> bool:
        """Whether the user may be typing on, over a save by Ctrl+D."""
        return self.saving is not None and self.saving.by == "key"

    # ------------------------------------------------------------------------
    def typed_since(self) -> bool:
        """Whether anything was typed since the save under way began."""
        return (
            self.saving is not None
            and self.mailctl.pause.typed > self.saving.began
        )

    # ------------------------------------------------------------------------
    def unsure_copy(self) -> None:
        """A save nobody can vouch for: a copy may be there."""
        self.failed_save = "unsure"
        self.touched = True
        self.memory.copies.append(Copy(None, sure=False, earlier=False))

    # ------------------------------------------------------------------------
    async def save_failed(
        self, exc: ApiError | ApiGone, saving: Save, params: dict
    ) -> None:
        code = error_code(exc)
        self.failed_save = "failed"

        if isinstance(exc, ApiGone):
            # The app says so on a screen of its own.
            if saving.writing:
                self.unsure_copy()

            self.show_all()

        elif exc.code == NO_METHOD:
            self.mailctl.old_drafts = True
            self.say(OLD_TO_SAVE, True)

        elif exc.code == CANCELLED or code == "password_declined":
            self.say(NOT_SAVED, True)

        elif code in UNVOUCHED or (saving.writing and exc.code == UNEXPECTED):
            self.unsure_copy()
            self.show_all()
            await self.tell_failure(
                exc,
                HEADING,
                MAY_BE_SAVED,
                "Another mail program can show whether it is in "
                f"{self.drafts_folder}. If you save again, there may be two.",
            )

        elif code in ("recipient_unreadable", "address_invalid"):
            if code == "address_invalid" or not self.unreadable(exc):
                self.refuse(
                    {
                        "from": "This can't be used as an address to send "
                        "from. Choose or type another."
                    }
                )

            self.say(CORRECT_ADDRESS, True)

        elif code == "draft_empty":
            self.say(EMPTIED, True)

        elif code == "draft_characters" and self.point_at(exc):
            return

        elif code in GONE and "replaces" in params:
            self.found_gone(str(code))
            self.say(NOT_SAVED, True)

        elif code in GONE and "answers" in params:
            self.answers_none = True

            if self.stored is not None:
                self.stored.answers = None

            await self.tell_failure(
                exc,
                HEADING,
                NOT_SAVED,
                "The message it answers is gone. Ctrl+D saves it as a draft "
                "that answers none.",
            )

        elif code == "no_drafts_folder":
            await self.tell_failure(
                exc,
                HEADING,
                NOT_SAVED,
                "Set drafts_folder in mailctl's settings to the folder for "
                "drafts, then start the TUI again.",
            )

        else:
            await self.tell_failure(exc, HEADING, NOT_SAVED, again="Ctrl+D")

    # ------------------------------------------------------------------------
    def point_at(self, exc: ApiError) -> bool:
        """Say which part has a character that can't be read, with the
        focus there; False where no field holds it."""
        fields = (exc.data.get("error") or {}).get("fields")
        part = fields.get("part") if isinstance(fields, dict) else None

        if part not in ("subject", "text") or not self.query(f"#{part}"):
            return False

        self.say(f"Not saved: a character in the {part} can't be read.", True)

        if not self.typed_since():
            go_to(self.query_one(f"#{part}"))

        return True

    # ------------------------------------------------------------------------
    def found_gone(self, code: str) -> None:
        """The stored draft is not where it was."""
        stored = self.stored

        if stored is None:
            return

        renumbered = code == "uidvalidity_changed"
        stored.gone = self.memory.gone = "renumbered" if renumbered else "gone"
        self.touched = True
        self.mailctl.drafts.pop(stored.key, None)

        if renumbered:
            self.mailctl.drafts_renumbered(*stored.key[:2])
            self.memory.renumber(*stored.key[:2])
            self.memory.copies.append(Copy(None, sure=False))

        else:
            self.mailctl.draft_struck(stored.key)
            self.memory.strike(stored.key)

        self.show_all()

    # ------------------------------------------------------------------------
    async def tell_failure(
        self,
        exc: ApiError | ApiGone,
        heading: str,
        lead: str,
        then: str = "",
        again: str = "",
    ) -> None:
        """A popup headed ``heading``: ``lead``, mailctl's words, and how
        to go on. During a save by Ctrl+D it waits until nobody types."""
        why, next_step = error_words(exc, again)
        popup = ErrorScreen(
            heading, why, then or next_step, retry.may_be_silent(exc)
        )
        popup.lines.insert(0, ("error-lead", lead))
        waits = self.typing_on

        if waits:
            await self.mailctl.wait_for_pause()

        self.say(lead, True)
        self.mailctl.open_or_owe(popup, self)

        if waits:
            self.mailctl.pause_guard(popup)

    # ########################################################################
    # Leaving
    # ########################################################################

    # ------------------------------------------------------------------------
    def keep_words(self) -> str:
        """The keep question's: what would be lost."""
        if self.stored is not None and not self.stored.gone:
            since = self.stored.at or "you opened it"

            return f"What you wrote since {since} is not saved."

        if self.stored is None and self.failed_save == "unsure":
            return "What you wrote may not be kept anywhere."

        if self.tried is None:
            return NOT_KEPT

        return (
            self.KIND.discard_maybe
            if self.maybe_sent()
            else self.KIND.discard_unsent
        )

    # ------------------------------------------------------------------------
    def maybe_sent(self) -> bool:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def closed(self, words: str = "", answered: bool = False) -> Closed:
        """What Mail is told as the form closes."""
        from .replyform import Closed

        return Closed(
            answered=answered,
            words=words,
            touched=self.touched,
            draft=self.stored.key if self.stored and self.in_store else None,
        )

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="discarding")
    async def ask_keep(self) -> None:
        """Escape on a form that holds something: what is to become of
        it."""
        try:
            answer = await self.question(
                KeepScreen(
                    self.KIND.discard,
                    self.keep_words(),
                    saves=not self.mailctl.old_drafts
                    and self.mailctl.capabilities.get("send") is True,
                )
            )

            if answer == "save":
                if await self.save("close"):
                    self.close(self.closed(self.note_words))

                return

            if answer != "discard":
                return

            if self.stored is None or not self.in_store:
                self.close(self.closed())

                return

            answer = await self.question(
                DeleteTooScreen(
                    self.stored.at, self.drafts_folder, self.stored.marked
                )
            )

        except Stopped:
            return

        if answer == "keep":
            self.close(self.closed())

        elif answer == "delete":
            await self.delete_stored(asks=False)

    # ------------------------------------------------------------------------
    def action_delete_draft(self) -> None:
        self.ask_delete()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="discarding")
    async def ask_delete(self) -> None:
        await self.delete_stored(asks=True)

    # ------------------------------------------------------------------------
    async def delete_stored(self, asks: bool) -> None:
        """Delete the stored draft for good, and close; first asking, where
        it ``asks``."""
        assert self.stored is not None
        key = self.stored.key

        try:
            made = await self.ask(
                DISCARD_PLAN,
                {"uid": key[2], "uidvalidity": key[1]},
                doing="Deleting the draft",
            )
            plan_id = str(made.get("plan_id") or "")
            plan = (made.get("document") or {}).get("plan") or {}

            if asks:
                answer = await self.question(
                    DeleteDraftScreen(
                        plan.get("draft") or {}, bool(self.since_saved())
                    ),
                    plan_id,
                )

                if answer != "delete":
                    self.discarding(plan_id)

                    return

            await self.ask(
                DISCARD,
                {"plan_id": plan_id},
                doing="Deleting the draft",
                write=True,
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            await self.delete_failed(exc)

            return

        self.touched = True
        stays = any(each.sure for each in self.memory.copies)
        self.mailctl.draft_ended(key)
        self.stored.gone = "deleted"
        self.close(
            self.closed(
                "Draft deleted. An earlier copy is still there."
                if stays
                else "The draft was deleted."
            )
        )

    # ------------------------------------------------------------------------
    async def delete_failed(self, exc: ApiError | ApiGone) -> None:
        code = error_code(exc)

        if isinstance(exc, ApiGone):
            return

        if code in GONE:
            self.found_gone(str(code))
            self.show_status("The draft was gone already.", True)

            return

        await self.tell_failure(
            exc,
            DELETE_HEADING,
            "The draft was not deleted.",
            "Delete in the list moves it to the trash folder."
            if code == "remove_unsupported"
            else "",
        )

    # ########################################################################
    # Quitting
    # ########################################################################

    # ------------------------------------------------------------------------
    def to_print(self, sending: Sending | None) -> str:
        """What quitting prints of the mail, once mailctl has ended."""
        if (sending is not None and sending.end().went) or (
            sending is None and self.tried is not None and self.tried.went
        ):
            return self.printed(sending)

        saving = self.saving
        lead = ""

        if saving is not None:
            if document := saving.answered():
                self.now_saved(saving, document)
                self.quit_saved = not self.unsaved()
                lead = (
                    "What you wrote last is not in the draft in "
                    f"{self.drafts_folder}."
                )

            else:
                lead = (
                    f"Your {self.KIND.noun} may not have been saved as a "
                    "draft."
                )

        tried = self.tried is not None or sending is not None

        if self.stored is not None and not self.unsaved():
            if not (self.quit_saved or tried):
                return ""

            return "\n".join(
                [
                    *(self.tried_lines() if tried else []),
                    f"Your {self.KIND.noun} is saved as a draft in "
                    f"{self.drafts_folder}.",
                ]
            )

        if not self.unsaved() and not tried:
            return ""

        if not lead and self.failed_save == "unsure":
            lead = f"Your {self.KIND.noun} may not have been saved as a draft."

        elif not lead and (self.failed_save or self.mailctl.stopped):
            lead = f"Your {self.KIND.noun} was not saved as a draft."

        if not lead:
            return self.printed(sending)

        return "\n".join(
            [
                *(self.tried_lines() if tried else []),
                lead,
                "",
                self.message_text(),
            ]
        )

    # ------------------------------------------------------------------------
    def save_button(self) -> Button:
        return Button("Save  Ctrl+D", id="save", compact=True)

    # ------------------------------------------------------------------------
    def show_save(self) -> None:
        for button in self.query("#save"):
            button.set_class(not self.wanted("save_draft"), "-not-now")

    # ------------------------------------------------------------------------
    def warn_of_draft(self, sheet: Sheet) -> None:
        for words in self.draft_lines():
            sheet.warn(words)

    # ------------------------------------------------------------------------
    def set_field(self, ident: str, words: str) -> None:
        self.query_one(f"#{ident}", Input).value = words

    # ------------------------------------------------------------------------
    def row(self, ident: str) -> Static:
        return self.query_one(f"#{ident}", Static)
