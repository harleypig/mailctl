"""What the tests of writing a new message share: the addresses it can go
from, and the steps to the form, the review and the outcome. Not a test
module."""

from typing import Any

from conftest import CAPABILITIES, MESSAGE, reach, settle
from mailctl_tui.newmessage import MessageScreen
from reply_support import choice, over, put, review, write
from test_delete import FOLDERS
from textual import events

YOU = "you@example.org"
SALES = "sales@example.org"
HELP = "help@example.test"
ANN = "ann@shop.example.test"
BO = "bo@shop.example.test"

PLAN = "mail.send.plan"
EXECUTE = "mail.send.execute"

ADDRESSES = [
    choice(YOU, own=True, documented="allowed", reference=None),
    choice(SALES),
    choice(HELP, documented="not_allowed"),
]


# ----------------------------------------------------------------------------
def account(addresses: list[dict] | None = None, error=None) -> dict:
    """``initialize``'s account, as ``docs/API.md`` has its ``sending``."""
    listed = ADDRESSES if addresses is None else addresses

    return {
        "user": YOU,
        "host": "mail.example.org",
        "sending": {
            "addresses": [
                {
                    name: each[name]
                    for name in ("address", "own", "documented", "reference")
                }
                for each in listed
            ],
            "error": error,
        },
    }


# ----------------------------------------------------------------------------
def messaging(scene, **changes) -> None:
    """Write the scene of a mailbox that can send."""
    scene.flow(
        **{
            "capabilities": {**CAPABILITIES, "send": True, "mark": True},
            "account": account(),
            "folders": FOLDERS,
            "message": MESSAGE,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
async def message_open(pilot, app) -> Any:
    """The form, by ``c`` from wherever Mail's focus is."""
    await settle(pilot, lambda: app.folders is not None and app.started)
    await pilot.press("c")
    await reach(pilot, app, MessageScreen)
    await settle(pilot, lambda: app.screen.filled)

    return app.screen


# ----------------------------------------------------------------------------
async def fill_in(
    pilot,
    app,
    to: str = ANN,
    cc: str = "",
    subject: str = "Quote for 40 units",
    text: str = "Hello Ann",
) -> None:
    for name, value in (("to", to), ("cc", cc), ("subject", subject)):
        await put(pilot, app, name, value)

    app.screen.query_one("#text").focus()
    await write(pilot, app, text)


# ----------------------------------------------------------------------------
async def message_reviewed(pilot, app, **given: str) -> Any:
    await message_open(pilot, app)
    await fill_in(pilot, app, **given)
    await review(pilot, app)

    return app.screen


# ----------------------------------------------------------------------------
async def message_sent(pilot, app, yes: str = "y", **given: str) -> Any:
    """A message written, reviewed and sent; its outcome."""
    await message_reviewed(pilot, app, **given)
    await pilot.press(yes)

    return await over(pilot, app)


# ----------------------------------------------------------------------------
async def back_to_form(pilot, app) -> Any:
    await pilot.press("escape")
    await reach(pilot, app, MessageScreen)

    return app.screen


# ----------------------------------------------------------------------------
async def paste(pilot, app, text: str) -> None:
    """``text`` as the terminal hands on what is pasted."""
    app.post_message(events.Paste(text))
    await pilot.pause()
    await pilot.pause()


# ----------------------------------------------------------------------------
def executes(scene) -> int:
    return scene.seen()["methods"].count(EXECUTE)
