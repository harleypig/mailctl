"""The reply form while its rows are being put in: mailctl has said how the
reply begins, and there is nothing to read or write yet (#540 - reply).

``pilot.press`` and ``pilot.pause`` wait for the rows, so a key is posted
here and waited for by the clock: with them no test is ever in time."""

import asyncio
import contextlib
from typing import Any

import pytest
from conftest import SIZE, reach, settle
from mailctl_tui import replyform
from mailctl_tui.app import StoppedScreen
from mailctl_tui.frame import MenuScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ReplyScreen
from mailctl_tui.screens import MailScreen
from reply_support import read_it, replying
from test_reply_send import PLAN
from textual import events
from textual.message import Message
from textual.widgets import Checkbox, Input, Select, TextArea

# Where the rows stop: before any of them, or with some of them there.
PARTS = pytest.mark.parametrize("part", ["ReplyFields", "Horizontal"])


# ----------------------------------------------------------------------------
async def until(holds) -> None:
    """As ``settle``, waiting for no widget."""
    for _ in range(1000):
        if holds():
            return

        await asyncio.sleep(0.01)

    raise AssertionError("the app never reached the expected state")


# ----------------------------------------------------------------------------
class Held:
    """The form of a reply, its rows held back until :meth:`release`."""

    # ------------------------------------------------------------------------
    def __init__(self, monkeypatch, part: str):
        self.gate = asyncio.Event()
        self.stopped = False
        self.handled: list[str] = []
        self.monkeypatch = monkeypatch
        held = self

        class Slow(getattr(replyform, part)):
            async def _compose(self) -> None:
                if self.id != "reply-actions":
                    held.stopped = True

                    # Bounded, so that a test that fails still ends.
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(held.gate.wait(), 15)

                await super()._compose()

        monkeypatch.setattr(replyform, part, Slow)

        for name in ("action_back", "to_what_is_missing"):
            self.note(name)

    # ------------------------------------------------------------------------
    def note(self, name: str) -> None:
        """Keep that the form's method ``name`` has run."""
        real = getattr(ReplyScreen, name)

        def noted(form):
            real(form)
            self.handled.append(name)

        self.monkeypatch.setattr(ReplyScreen, name, noted)

    # ------------------------------------------------------------------------
    async def open(self, pilot, app) -> Any:
        await read_it(pilot, app)
        app.post_message(events.Key("r", "r"))
        await until(lambda: self.stopped)
        form = app.reply_form()
        assert form.given is not None and not form.filled

        return form

    # ------------------------------------------------------------------------
    async def escape(self, app) -> None:
        app.post_message(events.Key("escape", None))
        await until(lambda: "action_back" in self.handled)
        # What closing the form would set going, before the rows go on.
        await asyncio.sleep(0.05)

    # ------------------------------------------------------------------------
    def release(self) -> None:
        self.gate.set()


# ----------------------------------------------------------------------------
@PARTS
@pytest.mark.parametrize("times", [1, 2])
async def test_escape_goes_back_once_the_rows_are_in(
    scene, monkeypatch, part, times
):
    """Break: close the form while its rows are being put in, or forget
    that it was to close."""
    held = Held(monkeypatch, part)
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held.open(pilot, app)

        for _ in range(times):
            await held.escape(app)
            held.handled.clear()

        held.release()
        await until(lambda: isinstance(app.screen, MailScreen))
        await pilot.pause()
        assert app.is_running
        assert app.reply_form() is None
        assert app.screen.message
        # Another opens as ever.
        await pilot.press("r")
        await reach(pilot, app, ReplyScreen)
        await settle(pilot, lambda: app.screen.filled)


# ----------------------------------------------------------------------------
@PARTS
@pytest.mark.parametrize("over", ["closed first", "still open"])
async def test_escape_with_a_menu_opened_after_it(
    scene, monkeypatch, part, over
):
    """Break: close the form as it comes to the front, its rows there or
    not."""
    held = Held(monkeypatch, part)
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await held.open(pilot, app)
        await held.escape(app)
        app.post_message(events.Key("f10", None))
        await until(
            lambda: isinstance(app.screen, MenuScreen) and app.screen.focused
        )

        if over == "still open":
            held.release()
            await until(lambda: form.filled)
            assert isinstance(app.screen, MenuScreen)

        app.post_message(events.Key("escape", None))
        await until(lambda: not isinstance(app.screen, MenuScreen))
        await asyncio.sleep(0.05)
        held.release()
        await until(lambda: isinstance(app.screen, MailScreen))
        await pilot.pause()
        assert app.is_running
        assert app.reply_form() is None


# ----------------------------------------------------------------------------
@PARTS
async def test_quitting_while_the_rows_are_put_in(scene, monkeypatch, part):
    held = Held(monkeypatch, part)
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held.open(pilot, app)
        app.post_message(events.Key("ctrl+q", None))
        await asyncio.sleep(0.05)
        held.release()
        await until(lambda: not app.is_running)

    assert app.return_code == 0
    assert app.last_words == ""


# ----------------------------------------------------------------------------
@PARTS
@pytest.mark.parametrize("leaving", [True, False])
async def test_mailctl_ending_while_the_rows_are_put_in(
    scene, monkeypatch, part, leaving
):
    held = Held(monkeypatch, part)
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await held.open(pilot, app)

        if leaving:
            await held.escape(app)

        app.on_api_gone("it ended")
        await until(lambda: isinstance(app.screen, StoppedScreen))
        held.release()
        await until(lambda: form.filled)
        await pilot.pause()
        assert isinstance(app.screen, StoppedScreen)
        await app.restart()
        await reach(pilot, app, MailScreen if leaving else ReplyScreen)
        assert app.is_running


# ----------------------------------------------------------------------------
async def test_ctrl_s_before_the_rows_are_in(scene, monkeypatch):
    """With the focus on nothing, as a click on no part leaves it, the key
    comes to the form itself. Break: look for the sender once mailctl has
    answered."""
    held = Held(monkeypatch, "Horizontal")
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await held.open(pilot, app)
        form.set_focus(None)
        app.post_message(events.Key("ctrl+s", None))
        await until(lambda: "to_what_is_missing" in held.handled)
        assert form.query(ReplyText)
        assert form.why("review") == "the reply is still being opened."
        assert "still being opened" in form.note_words
        held.release()
        await settle(pilot, lambda: form.filled)
        assert app.screen is form
        assert not form.changed()
        assert not scene.params(PLAN)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "early",
    [
        lambda: Select.Changed(Select[Any]([], id="from"), Select.NULL),
        lambda: Checkbox.Changed(Checkbox("all", id="to-all"), True),
        lambda: Input.Changed(Input(id="to"), "ann@shop.example"),
        lambda: Input.Blurred(Input(id="to"), "ann@shop.example"),
        lambda: TextArea.Changed(TextArea(id="text")),
    ],
    ids=["select", "checkbox", "input", "blurred", "text"],
)
async def test_a_field_that_speaks_before_the_rest_is_in(
    scene, monkeypatch, early
):
    """Each part says it changed as it is put in. Break: read the other
    rows at once."""
    held = Held(monkeypatch, "ReplyFields")
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await held.open(pilot, app)
        heard: list[Message] = []
        event = early()
        real = form._on_message

        async def on_message(message: Message) -> None:
            await real(message)
            heard.append(message)

        monkeypatch.setattr(form, "_on_message", on_message)
        form.post_message(event)
        await until(lambda: event in heard or not app.is_running)
        held.release()
        await settle(pilot, lambda: form.filled)
        assert app.screen is form
        assert not form.changed()
