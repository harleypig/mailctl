"""What the tests of drafts share: the folder for them, and the steps to a
form, a save and a question. Not a test module."""

import copy
import json
from typing import Any

from conftest import reach, settle
from mailctl_tui.draftform import DraftScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replysend import ReviewScreen
from mailctl_tui.screens import MailScreen
from message_support import account, message_open, messaging
from reply_support import ANN, drawn, message, put, start
from stub_draft import FOLDER, NOTHING_LOST, UIDVALIDITY
from test_delete import FOLDERS
from textual.widgets import DataTable

SAVE_PLAN = "mail.draft.save.plan"
SAVE = "mail.draft.save.execute"
SEND_PLAN = "mail.draft.send.plan"
SEND = "mail.draft.send.execute"
SHOW = "mail.draft.show"
DISCARD_PLAN = "mail.draft.discard.plan"
DISCARD = "mail.draft.discard.execute"
SEARCH = "mail.search"

PDF = {"name": "quote.pdf", "content_type": "application/pdf", "size": 9}
ORIGINAL = {"folder": "INBOX.Lists", "uid": 41, "uidvalidity": 1700}


# ----------------------------------------------------------------------------
def lost(**what) -> dict:
    return {
        **NOTHING_LOST,
        "any": True,
        "sendable": set(what) <= {"formatting"},
        **what,
    }


PLAIN = {
    "uid": 13,
    "to": [ANN],
    "subject": "Quote for 40 units",
    "body": "Hello Ann",
}
ANSWER = {
    **PLAIN,
    "uid": 14,
    "bcc": [{"name": "Bo", "address": "bo@shop.example"}],
    "headers": [{"name": "X-Order", "value": "40 units"}],
    "in_reply_to": "<41@shop.example>",
    "references": ["<41@shop.example>"],
    "answers": ORIGINAL,
}
WITH_FILE = {**PLAIN, "uid": 15, "lost": lost(attachments=[PDF])}
FORMATTED = {**PLAIN, "uid": 16, "lost": lost(formatting=True)}
UNMARKED = {
    **PLAIN,
    "uid": 17,
    "marked_as_draft": False,
    "flags": ["\\Seen"],
}
DRAFTS = [PLAIN, ANSWER, WITH_FILE, FORMATTED, UNMARKED]


# ----------------------------------------------------------------------------
def with_drafts() -> dict:
    """The folders, that for drafts among them."""
    folders = copy.deepcopy(FOLDERS)
    folders["folders"].append(
        {
            "name": FOLDER,
            "subscribed": True,
            "role": "drafts",
            "messages": len(DRAFTS),
            "unseen": 0,
            "size": 0,
        }
    )

    return folders


# ----------------------------------------------------------------------------
def viewed(uid: int) -> dict:
    """``mail.view``'s document of a message in the folder for drafts."""
    document = message()
    document["message"] |= {
        "uid": uid,
        "folder": FOLDER,
        "uidvalidity": UIDVALIDITY,
    }

    return document


# ----------------------------------------------------------------------------
def drafting(scene, **changes) -> None:
    """Write the scene of a mailbox that can send, with five drafts."""
    messaging(
        scene,
        **{
            "folders": with_drafts(),
            "drafts": DRAFTS,
            "message": message(),
            "messages": {
                "41": message(),
                **{str(uid): viewed(uid) for uid in range(13, 30)},
            },
            "reply": start(),
            "account": account(),
            **changes,
        },
    )


# ----------------------------------------------------------------------------
def change(scene, **now) -> None:
    """Change the scene while the stub runs."""
    held = json.loads(scene.path.read_text(encoding="utf-8"))
    scene.write(**{**held, **now})


# ----------------------------------------------------------------------------
def failure(code: str, message: str = "it was refused", **fields) -> dict:
    return {"code": code, "message": message, "fields": fields}


# ----------------------------------------------------------------------------
def calls(scene, method: str) -> list[dict]:
    """The requests for ``method``, but not the one that asks whether
    mailctl knows drafts."""
    return [each for each in scene.params(method) if each]


# ----------------------------------------------------------------------------
def cancels(scene) -> int:
    """How often mailctl was asked to stop something since the first save
    was planned. Opening the form may have stopped a list still read."""
    methods = scene.seen()["methods"]

    return methods[methods.index(SAVE_PLAN) :].count("$/cancelRequest")


# ----------------------------------------------------------------------------
def held(scene) -> dict[int, dict]:
    """What the folder holds, by UID, once anything was done to it."""
    return {each["uid"]: each for each in scene.seen()["drafts"]}


# ----------------------------------------------------------------------------
async def listed(pilot, app, uid: int | None = 13) -> MailScreen:
    """Mail with the folder for drafts listed, and ``uid`` highlighted."""
    await settle(pilot, lambda: app.folders is not None and app.started)
    screen = app.mail_screen()
    screen.search({"folder": FOLDER})
    await settle(pilot, lambda: screen.listing.get("folder") == FOLDER)

    if uid is not None:
        await on_row(pilot, app, uid)

    return screen


# ----------------------------------------------------------------------------
async def on_row(pilot, app, uid: int) -> None:
    screen = app.mail_screen()
    table = screen.query_one("#messages", DataTable)
    table.focus()
    rows = [each["uid"] for each in screen.listing["messages"]]
    table.move_cursor(row=rows.index(uid))
    await settle(
        pilot,
        lambda: (
            screen.highlighted_key()[2] == uid
            and screen.message.get("uid") == uid
            and not screen.busy
        ),
    )


# ----------------------------------------------------------------------------
async def draft_open(pilot, app, uid: int = 13) -> Any:
    """The draft ``uid`` on its form, by ``e``."""
    if not isinstance(app.screen, MailScreen) or (
        app.screen.listing.get("folder") != FOLDER
    ):
        await listed(pilot, app, uid)

    else:
        await on_row(pilot, app, uid)

    await pilot.press("e")
    await reach(pilot, app, DraftScreen)
    await settle(pilot, lambda: app.screen.filled)

    return app.screen


# ----------------------------------------------------------------------------
async def type_more(pilot, app, text: str = " more") -> None:
    box = app.screen.query_one(ReplyText)
    box.focus()
    box.move_cursor(box.document.end)
    box.insert(text)
    await pilot.pause()


# ----------------------------------------------------------------------------
async def saved(pilot, app) -> Any:
    """Ctrl+D on the form, and the save over."""
    form = app.screen
    await pilot.press("ctrl+d")
    await settle(
        pilot, lambda: form.saving is None and "saved" in form.note_words
    )

    return form


# ----------------------------------------------------------------------------
def under_title(form) -> str:
    """What the form says under its title, on one line."""
    return " ".join(str(form.query_one("#reply-earlier").render()).split())


# ----------------------------------------------------------------------------
def flat(app) -> str:
    """The screen's words on one line, without any frame."""
    shown = drawn(app)

    for each in "│║┌┐└┘─▊▎▔▁":
        shown = shown.replace(each, " ")

    return " ".join(shown.split())


# ----------------------------------------------------------------------------
async def written(pilot, app, text: str = "Hello Ann") -> Any:
    """A new message with ``text`` in it."""
    form = await message_open(pilot, app)
    await put(pilot, app, "to", ANN["address"])
    await put(pilot, app, "subject", "Quote")
    form.query_one(ReplyText).insert(text)
    form.query_one(ReplyText).focus()
    await pilot.pause()

    return form


# ----------------------------------------------------------------------------
async def reviewing(pilot, app) -> Any:
    await pilot.press("ctrl+s")
    await reach(pilot, app, ReviewScreen)
    await settle(pilot, lambda: app.screen.drawn)

    return app.screen
