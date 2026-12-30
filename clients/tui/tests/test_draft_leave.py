"""Leaving what is written: keeping it, throwing it away, quitting, and what
a key does that comes too early (#544 - drafts in the TUI). DR numbers are
those of ``design/drafts.md`` section 8."""

import asyncio
from typing import Any

import pytest
from conftest import digest, reach, settle
from draft_support import (
    DISCARD,
    DISCARD_PLAN,
    SAVE,
    SAVE_PLAN,
    SEND,
    change,
    draft_open,
    drafting,
    failure,
    flat,
    held,
    listed,
    reviewing,
    saved,
    type_more,
    under_title,
    written,
)
from mailctl_tui import draftask
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.draftask import (
    DeleteDraftScreen,
    DeleteTooScreen,
    KeepScreen,
    WithoutScreen,
)
from mailctl_tui.pause import NEEDS_YOU
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from message_support import message_open
from reply_support import (
    form_open,
    over,
    put,
    question_up,
    value,
    words,
)
from test_message_leaving import ends, type_fast
from test_reply_send import MAYBE
from textual.widgets import Input

SIZE = (80, 24)
SECRET = "correct horse"
SAVED = "Your message is saved as a draft in Drafts."


# ----------------------------------------------------------------------------
async def test_escape_offers_to_keep_it(scene):
    """DR16 and DR17. Break: let ``y`` or Enter discard."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)

        for key in ("escape", "n", "enter", "y"):
            await pilot.press("escape")
            asks = await question_up(pilot, app, KeepScreen)
            assert "Keep this message?" in flat(app)
            await pilot.press(key)

            if key == "y":
                await pilot.pause()
                assert app.screen is asks
                await pilot.press("escape")

            await settle(pilot, lambda: app.screen is form)
            assert form.written == "Hello Ann"

        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, MailScreen)
        assert SAVE_PLAN not in scene.seen()["methods"]

        form = await form_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert "Keep this reply?" in flat(app)
        await pilot.press("s")
        await reach(pilot, app, MailScreen)
        assert app.screen.note_words == "Draft saved in Drafts."

    assert held(scene)[21]["flags"][0] == "\\Draft"


# ----------------------------------------------------------------------------
async def test_a_save_refused_keeps_the_form(scene):
    """DR18, DR22 and DR23. Break: close, or quit, whatever came."""
    drafting(scene, failures={SAVE: [failure("append_failed")]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("s")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.note_words == "The draft was not saved."
        assert form.written == "Hello Ann"
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("s")
        await reach(pilot, app, ErrorScreen)
        assert app.is_running
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    assert app.last_words.startswith("Your message was not saved as a draft.")
    assert "Subject: Quote\n\nHello Ann" in app.last_words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("which", ["message", "reply", "draft", "opened"])
async def test_escape_right_after_a_save_asks_nothing(scene, which):
    """DR19. Break: ask by whether anything was typed at all."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if which == "message":
            await written(pilot, app)

        elif which == "reply":
            await form_open(pilot, app)
            await type_more(pilot, app)

        else:
            await draft_open(pilot, app)

            if which == "draft":
                await type_more(pilot, app)

        if which != "opened":
            await saved(pilot, app)

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def test_the_stored_draft_can_stay_or_go(scene):
    """DR20. Break: delete it with the changes, or take ``y`` for ``Y``."""
    drafting(scene)
    app: Any = scene.app()

    async def to_second(form) -> Any:
        await type_more(pilot, app)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")

        return await question_up(pilot, app, DeleteTooScreen)

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        asks = await to_second(form)
        assert "Delete the draft too?" in flat(app)
        await pilot.press("y")
        await pilot.pause()
        assert app.screen is asks
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Ann more"
        await to_second(form)
        await pilot.press("k")
        await reach(pilot, app, MailScreen)
        methods = scene.seen()["methods"]
        assert SAVE_PLAN not in methods and DISCARD_PLAN not in methods

        form = await draft_open(pilot, app)
        assert form.written == "Hello Ann"
        await to_second(form)
        await pilot.press("Y")
        await reach(pilot, app, MailScreen)

    assert len(scene.params(DISCARD)) == 1
    assert 13 not in held(scene)


# ----------------------------------------------------------------------------
async def test_deleting_from_the_form(scene):
    """DR21."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await app.run_action("screen.delete_draft")
        await question_up(pilot, app, DeleteDraftScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: form.wait is None)
        await app.run_action("screen.delete_draft")
        await question_up(pilot, app, DeleteDraftScreen)
        await pilot.press("Y")
        await reach(pilot, app, MailScreen)
        assert "The draft was deleted." in app.screen.note_words

    assert 13 not in held(scene)


# ----------------------------------------------------------------------------
async def test_quitting_can_save(scene):
    """DR22. Break: quit without waiting for the answer."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        shown = flat(app)
        assert "Stay Esc" in shown
        assert "Save as a draft and quit s" in shown
        assert "Quit without saving d" in shown
        await pilot.press("s")
        await ends(pilot, app)

    assert app.last_words == SAVED
    assert held(scene)[21]["body"] == "Hello Ann"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("since", [False, True])
async def test_quitting_after_a_save(scene, since):
    """DR22's end. Break: ask though nothing would be lost."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await saved(pilot, app)

        if since:
            await type_more(pilot, app)

        await pilot.press("ctrl+q")

        if since:
            await question_up(pilot, app, QuitScreen)
            await pilot.press("d")

        await ends(pilot, app)

    assert app.last_words == ""
    assert held(scene)[21]["body"] == "Hello Ann"


# ----------------------------------------------------------------------------
async def test_quitting_during_a_save(scene):
    """DR24 and DR73. Break: offer ``s``, or leave the question up."""
    drafting(scene, hold=SAVE)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        shown = flat(app)
        assert "The draft is still being saved." in shown
        assert "Quit now d" in shown and "and quit s" not in shown
        await pilot.press("s", "y")
        await pilot.pause()
        assert isinstance(app.screen, QuitScreen)
        scene.release()
        await settle(pilot, lambda: app.screen is form)
        await settle(
            pilot, lambda: form.note_words == "Draft saved in Drafts."
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("comes", [False, True])
async def test_quitting_now_during_a_save(scene, monkeypatch, comes):
    """DR73. Break: say that it was not saved, or print the text of one
    that was."""
    from mailctl_tui import client

    monkeypatch.setattr(client, "CLOSE_WRITE", 2.0 if comes else 0.2)
    drafting(scene, hold=SAVE, hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        type_fast(app, "d")

        if comes:
            await asyncio.sleep(0.3)
            scene.release()

        await settle(pilot, lambda: not app.is_running, tries=400)

    if comes:
        assert app.last_words == SAVED

    else:
        assert app.last_words.startswith(
            "Your message may not have been saved as a draft."
        )
        assert "Hello Ann" in app.last_words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("unsaved", [False, True])
async def test_quitting_once_mailctl_stopped(scene, unsaved):
    """DR73's end. Break: offer a save that could reach nobody."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await saved(pilot, app)

        if unsaved:
            await type_more(pilot, app, "x")

        app.client._process.kill()
        await reach(pilot, app, StoppedScreen)
        await pilot.press("q")

        if unsaved:
            await question_up(pilot, app, QuitScreen)
            shown = flat(app)
            assert "mailctl stopped, so this can't be saved now." in shown
            assert "and quit s" not in shown
            await pilot.press("d")

        await ends(pilot, app)

    if unsaved:
        assert "Hello Annx" in app.last_words

    else:
        assert app.last_words == ""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["escape", "ctrl+q"])
async def test_a_file_is_asked_about_on_the_way_out(scene, by):
    """DR70. Break: skip the question where the form closes."""
    drafting(scene)
    app: Any = scene.app()
    question = KeepScreen if by == "escape" else QuitScreen

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 15)
        await type_more(pilot, app, "x")

        for answer in ("escape", "y"):
            await pilot.press(by)
            await question_up(pilot, app, question)
            await pilot.press("s")
            await question_up(pilot, app, WithoutScreen)
            assert "quote.pdf" in flat(app)
            assert SAVE_PLAN not in scene.seen()["methods"]
            await pilot.press(answer)

            if answer == "escape":
                await settle(pilot, lambda: app.screen is form)
                await settle(pilot, lambda: form.wait is None)

        if by == "escape":
            await reach(pilot, app, MailScreen)

        else:
            await ends(pilot, app)
            assert app.last_words == SAVED

    assert {15, 21} <= held(scene).keys()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["escape", "ctrl+q"])
@pytest.mark.parametrize("fails", [False, True])
async def test_the_form_is_shut_while_it_closes(scene, by, fails):
    """DR72. Break: take keys that are in no saved draft."""
    drafting(
        scene,
        hold=SAVE,
        failures={SAVE: [failure("append_failed")]} if fails else {},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press(by)
        await question_up(
            pilot, app, KeepScreen if by == "escape" else QuitScreen
        )
        await pilot.press("s")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("a", "b", "c", "enter")
        await pilot.pause()
        assert form.written == "Hello Ann"
        scene.release()

        if fails:
            await reach(pilot, app, ErrorScreen)
            await pilot.press("escape")
            await settle(pilot, lambda: app.screen is form)
            assert form.written == "Hello Ann"
            await type_more(pilot, app, "x")
            assert form.written == "Hello Annx"

        elif by == "escape":
            await reach(pilot, app, MailScreen)

        else:
            await ends(pilot, app)

    if not fails:
        assert held(scene)[21]["body"] == "Hello Ann"


# ----------------------------------------------------------------------------
async def test_stopping_the_save_that_closes(scene):
    """DR78's end. Break: close, or quit, after somebody pressed Escape."""
    drafting(scene, hold=SAVE, hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("s")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("escape")
        await pilot.pause()
        scene.release()
        await settle(pilot, lambda: form.saving is None)
        await pilot.pause()
        assert app.screen is form
        assert form.note_words == "Draft saved in Drafts."


# ----------------------------------------------------------------------------
async def test_a_try_is_told_of_with_the_draft(scene):
    """DR75. Break: print that it is saved, and nothing of the try."""
    drafting(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("s")
        await ends(pilot, app)

    lines = app.last_words.splitlines()
    assert lines[0].startswith("Your message may have been sent.")
    assert "may have reached ann@shop.example." in lines[1]
    assert lines[-1] == SAVED
    assert "Hello Ann" not in app.last_words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["escape", "ctrl+q"])
async def test_an_address_refused_on_the_way_out(scene, by):
    """DR76. Break: quit though nothing was saved, or say what was typed."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await put(pilot, app, "to", "bo@")
        await pilot.press(by)
        await question_up(
            pilot, app, KeepScreen if by == "escape" else QuitScreen
        )
        await pilot.press("s")
        await settle(pilot, lambda: bool(words(form, "to-says")))
        assert app.screen is form and app.is_running
        assert form.focused.id == "to"
        assert "bo@" not in form.note_words
        assert value(form, "to") == "bo@"
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    assert "bo@" not in app.last_words


# ----------------------------------------------------------------------------
QUICK = [
    ("escape", "d", KeepScreen, False),
    ("escape", "s", KeepScreen, False),
    ("ctrl+q", "d", QuitScreen, False),
    ("ctrl+q", "y", QuitScreen, True),
]


@pytest.mark.parametrize(("key", "then", "question", "review"), QUICK)
async def test_a_question_takes_no_key_at_first(
    scene, key, then, question, review
):
    """DR80. Break: ``QUESTION_REST`` of 0."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)

        if review:
            await reviewing(pilot, app)

        type_fast(app, key, then, then)
        asks = await question_up(pilot, app, question)
        await pilot.pause()
        assert app.screen is asks
        await pilot.press("d")
        await settle(
            pilot,
            lambda: (
                not app.is_running
                if question is QuitScreen
                else isinstance(app.screen, MailScreen)
            ),
        )

    assert not {SAVE_PLAN, SEND, "mail.send.execute"} & set(
        scene.seen()["methods"]
    )


# ----------------------------------------------------------------------------
async def test_the_question_on_a_file_takes_no_key_at_first(scene):
    """DR80, ``y`` on 4.11."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app, 15)
        type_fast(app, "ctrl+d", "y")
        await question_up(pilot, app, WithoutScreen)
        assert SAVE_PLAN not in scene.seen()["methods"]
        assert draftask.QUESTION_REST == 0.5


# ----------------------------------------------------------------------------
class Typist:
    """Somebody typing on, at five keys a second on a clock that only this
    moves, so that no test waits by the wall's."""

    # ------------------------------------------------------------------------
    def __init__(self, app, monkeypatch) -> None:
        from mailctl_tui import pause

        self.app = app
        self.now = pause.clock()
        monkeypatch.setattr(pause, "clock", lambda: self.now)

    # ------------------------------------------------------------------------
    async def types(self, pilot, text: str) -> None:
        for each in text:
            self.now += 0.2
            await pilot.press(each)

    # ------------------------------------------------------------------------
    async def rests(self, pilot, seconds: float) -> None:
        self.now += seconds
        await pilot.pause(0.15)


# ----------------------------------------------------------------------------
async def test_a_prompt_waits_for_a_pause(scene, monkeypatch):
    """DR74. Break: open it as it comes, where the letters typed would be
    in it and Enter would send them."""
    drafting(scene, password_sha256=digest(SECRET), password_on=[SAVE_PLAN])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: app.pause.holding)
        await typist.types(pilot, "abcd")
        await pilot.press("enter")
        await settle(pilot, lambda: form.note_words == NEEDS_YOU)
        assert app.screen is form
        assert "abcd\n" in form.written
        await typist.rests(pilot, 1.1)
        await reach(pilot, app, PasswordScreen)
        field = app.screen.query_one(Input)
        await typist.types(pilot, "xyz")
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, PasswordScreen)
        assert field.value == ""
        await settle(pilot, lambda: form.note_words == NEEDS_YOU)
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not app.pause.still_deaf())
        await pilot.press(
            *("space" if each == " " else each for each in SECRET), "enter"
        )
        await settle(pilot, lambda: form.saving is None)
        assert form.note_words == "Draft saved in Drafts."

    assert "xyz" not in form.written


# ----------------------------------------------------------------------------
async def test_a_failure_waits_for_a_pause(scene, monkeypatch):
    """DR74 and DR85. Break: open the popup under a key, which closes
    it."""
    drafting(scene, hold=SAVE, failures={SAVE: [failure("append_failed")]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await typist.types(pilot, "ab")
        scene.release()
        await settle(pilot, lambda: app.pause.holding)
        await typist.types(pilot, "cd")
        assert app.screen is form
        await settle(pilot, lambda: form.note_words == NEEDS_YOU)
        # Escape shows it at once, and is no answer to it.
        type_fast(app, "escape", "escape")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        assert isinstance(app.screen, ErrorScreen)
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not app.pause.still_deaf())
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Annabcd"
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert "Keep this message?" in flat(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["ctrl+s", "ctrl+d"])
async def test_the_forms_keys_show_what_waits(scene, monkeypatch, key):
    """DR85. Break: open a review, or save a second time."""
    drafting(scene, hold=SAVE, failures={SAVE: [failure("append_failed")]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await typist.types(pilot, "ab")
        scene.release()
        await settle(pilot, lambda: app.pause.holding)
        await pilot.press(key)
        await reach(pilot, app, ErrorScreen)

    assert len(scene.params(SAVE_PLAN)) == 1
    assert "mail.send.plan" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["ctrl+d", "escape"])
async def test_a_prompt_that_waits_can_be_shown_or_stopped(
    scene, monkeypatch, key
):
    """DR85's end. Break: let Escape open the prompt it is to stop."""
    drafting(scene, password_sha256=digest(SECRET), password_on=[SAVE_PLAN])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: app.pause.holding)
        await typist.types(pilot, "ab")
        await pilot.press(key)

        if key == "ctrl+d":
            await reach(pilot, app, PasswordScreen)

        else:
            await settle(pilot, lambda: form.saving is None)
            await pilot.pause()
            assert app.screen is form
            assert form.written == "Hello Annab"


# ----------------------------------------------------------------------------
async def test_mailctl_stopping_waits_for_a_pause(scene, monkeypatch):
    """DR74's end and DR85. Break: open the screen under a ``q`` that was
    meant for the text."""
    drafting(scene, hold=SAVE, die_on=SAVE)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: app.pause.holding)
        await typist.types(pilot, "aq")
        assert app.screen is form
        assert form.written == "Hello Annaq"
        await pilot.press("escape")
        await reach(pilot, app, StoppedScreen)


# ----------------------------------------------------------------------------
async def test_an_address_refused_while_typing(scene, monkeypatch):
    """DR74's last. Break: take the focus from under somebody typing."""
    drafting(scene, hold=SAVE_PLAN)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await put(pilot, app, "to", "bo@")
        form.query_one(ReplyText).focus()
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE_PLAN)
        await typist.types(pilot, "ab")
        scene.release()
        await settle(pilot, lambda: form.saving is None)
        assert form.focused.id == "text"
        assert words(form, "to-says")


# ----------------------------------------------------------------------------
async def test_a_draft_found_gone_can_be_let_go(scene):
    """DR83's end. Break: ask whether to delete what is not there."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        change(scene, drafts_gone=[13])
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "no longer in Drafts" in under_title(form))
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("n")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, MailScreen)

    assert DISCARD_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_by_keys_alone(scene):
    """DR58."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await pilot.press("c")
        await settle(pilot, lambda: getattr(app.screen, "filled", False))
        await pilot.press(*"ann", "at", *"shop.example", "tab", "tab")
        await pilot.press("H", "i", "tab", "o", "k")
        await saved(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        screen = app.screen
        await settle(
            pilot,
            lambda: (
                (key := screen.highlighted_key()) is not None
                and key[2] == 21
                and not screen.busy
            ),
        )
        screen.query_one("#messages").focus()
        await pilot.press("e")
        await settle(pilot, lambda: getattr(app.screen, "filled", False))
        await pilot.press("m", "ctrl+s")
        await settle(pilot, lambda: getattr(app.screen, "drawn", False))
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        assert 21 not in held(scene)
        await settle(
            pilot,
            lambda: (
                screen.highlighted_key() is not None
                and not screen.busy
                and len(screen.listing["messages"]) == 5
            ),
        )
        await pilot.press("e")
        await settle(pilot, lambda: getattr(app.screen, "filled", False))
        await pilot.press("m", "escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await question_up(pilot, app, DeleteTooScreen)
        await pilot.press("Y")
        await reach(pilot, app, MailScreen)

    assert len(scene.params(SEND)) == len(scene.params(DISCARD)) == 1
