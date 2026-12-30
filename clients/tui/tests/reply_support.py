"""What the tests of replying share: the messages answered, and the steps
to the form, the review and the outcome. Not a test module."""

import copy
from typing import Any

from conftest import CAPABILITIES, MESSAGE, find, opened, reach, settle
from mailctl_tui.draftask import KeepScreen, Question
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ReplyScreen
from mailctl_tui.replysend import ReviewScreen
from mailctl_tui.screens import MailScreen
from textual.widgets import Input, Static

OWN = "you@example.com"
ALIAS = "sales@example.com"
ANN = {"name": "Ann Buyer", "address": "ann@shop.example"}
BO = {"name": "Bo", "address": "bo@shop.example"}
QUOTE = "On Wed 17 Dec 2026 09:14, Ann Buyer wrote:\n> Hello, 40 units?\n"


# ----------------------------------------------------------------------------
def choice(address: str, **changes) -> dict:
    """One of ``from_choices``."""
    return {
        "address": address,
        "own": False,
        "configured": True,
        "header": None,
        "documented": "needs_host_setting",
        "reference": "https://host.example/aliases",
        **changes,
    }


# The address the message was sent to, and the mailbox's own.
SENT_TO = choice(ALIAS, header="Delivered-To")
MAILBOX = choice(OWN, own=True, documented="allowed", reference=None)


# ----------------------------------------------------------------------------
def people(*addresses: str) -> list[dict]:
    return [{"name": "", "address": each} for each in addresses]


# ----------------------------------------------------------------------------
def start(**changes) -> dict:
    """What ``mail.reply.start`` says of message 41, from Ann."""
    return {
        "folder": "INBOX.Lists",
        "uid": 41,
        "uidvalidity": 1700,
        "author": [ANN],
        "from_choices": [SENT_TO, MAILBOX],
        "to": [ANN],
        "others": [],
        "others_left_out": [],
        "unreadable": [],
        "others_unreadable": [],
        "reply_to_unreadable": False,
        "subject": "Re: Quote for 40 units",
        "quote": QUOTE,
        **changes,
    }


# ----------------------------------------------------------------------------
def message(sent_to: list[dict] | None = None) -> dict:
    """``mail.view``'s document of message 41."""
    document = copy.deepcopy(MESSAGE)
    document["message"]["sent_to"] = (
        [{"address": ALIAS, "own": False, "header": "Delivered-To"}]
        if sent_to is None
        else sent_to
    )

    return document


# ----------------------------------------------------------------------------
def replying(scene, given: dict | None = None, **changes) -> None:
    """Write the scene of a mailbox that can send, with message 41."""
    capabilities = {**CAPABILITIES, "send": True, "mark": True}
    scene.flow(
        **{
            "capabilities": capabilities,
            "message": message(),
            "reply": given or start(),
            **changes,
        }
    )


# ----------------------------------------------------------------------------
async def read_it(pilot, app) -> None:
    """Message 41 open in Mail, and the focus on the list."""
    await find(pilot, app)
    await pilot.press("enter")
    await opened(pilot, app)
    app.screen.query_one("#messages").focus()
    await pilot.pause()


# ----------------------------------------------------------------------------
async def form_open(pilot, app, key: str = "r") -> Any:
    """The form, filled in, by ``key`` on the message list."""
    if not (isinstance(app.screen, MailScreen) and app.screen.message):
        await read_it(pilot, app)

    await pilot.press(key)
    await filled(pilot, app)

    return app.screen


# ----------------------------------------------------------------------------
async def filled(pilot, app) -> None:
    await reach(pilot, app, ReplyScreen)
    await settle(
        pilot,
        lambda: (
            bool(app.screen.query(ReplyText))
            and app.screen.focused is not None
            and app.screen.focused.id != "shutter"
        ),
    )


# ----------------------------------------------------------------------------
async def reviewed(pilot, app, key: str = "r", text: str = "Hello") -> Any:
    """The review of a reply saying ``text``."""
    await form_open(pilot, app, key)
    await write(pilot, app, text)
    await review(pilot, app)

    return app.screen


# ----------------------------------------------------------------------------
async def write(pilot, app, text: str) -> None:
    app.screen.query_one(ReplyText).insert(text)
    await pilot.pause()


# ----------------------------------------------------------------------------
async def review(pilot, app) -> None:
    """Ctrl+S on the form, and the review drawn."""
    await pilot.press("ctrl+s")
    await reach(pilot, app, ReviewScreen)
    await settle(pilot, lambda: app.screen.drawn)


# ----------------------------------------------------------------------------
async def over(pilot, app) -> Any:
    """The outcome, once it takes keys."""
    await reach(pilot, app, ReviewScreen)
    await settle(
        pilot,
        lambda: app.screen.state == ReviewScreen.OVER and not app.screen.fresh,
    )

    return app.screen


# ----------------------------------------------------------------------------
async def sent(pilot, app, key: str = "r", text: str = "Hello", yes="y"):
    """A reply written, reviewed and sent; its outcome."""
    await reviewed(pilot, app, key, text)
    await pilot.press(yes)

    return await over(pilot, app)


# ----------------------------------------------------------------------------
async def put(pilot, app, ident: str, value: str) -> None:
    """``value`` typed over the field ``ident``, which then has the
    focus."""
    field = app.screen.query_one(f"#{ident}", Input)
    field.focus()
    await pilot.pause()
    field.value = value
    await pilot.pause()


# ----------------------------------------------------------------------------
def words(screen, ident: str) -> str:
    """What the row ``ident`` says, on one line."""
    return " ".join(rows(screen, ident).split())


# ----------------------------------------------------------------------------
def rows(screen, ident: str) -> str:
    return str(screen.query_one(f"#{ident}", Static).render())


# ----------------------------------------------------------------------------
def value(screen, ident: str) -> str:
    return screen.query_one(f"#{ident}", Input).value


# ----------------------------------------------------------------------------
def title(screen) -> str:
    return rows(screen, "review-title")


# ----------------------------------------------------------------------------
def drawn(app) -> str:
    """The whole screen as the terminal gets it, a line to a row."""
    height = app.size.height
    strips = app.screen._compositor.render_strips()

    return "\n".join(strip.text for strip in strips[:height])


# ----------------------------------------------------------------------------
async def question_up(pilot, app, question: type = KeepScreen) -> Any:
    """The question ``question``, once it takes keys."""
    await reach(pilot, app, question)
    screen = app.screen

    if isinstance(screen, Question):
        await settle(pilot, lambda: not screen.resting)

    return screen
