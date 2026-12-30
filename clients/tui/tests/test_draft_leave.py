"""Leaving what is written: keeping it, throwing it away, quitting, and what
a key does that comes too early (#544 - drafts in the TUI). DR numbers are
those of ``design/drafts.md`` section 8."""

from typing import Any

import pytest
from conftest import awake, digest, reach, settle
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
from mailctl_tui.replysend import QuitScreen, ReviewScreen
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
async def let_go(pilot, app, scene) -> None:
    """Release the save held while the app ends, over again until it has:
    the stub notes each cancel by writing the scene whole, which can undo a
    release written meanwhile."""

    def ended() -> bool:
        if app.is_running:
            scene.release()

        return not app.is_running

    await settle(pilot, ended, tries=400)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("comes", [False, True])
async def test_quitting_now_during_a_save(scene, monkeypatch, comes):
    """DR73. Break: say that it was not saved, or print the text of one
    that was."""
    from mailctl_tui import client

    monkeypatch.setattr(client, "CLOSE_WRITE", 20.0 if comes else 0.2)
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
            await let_go(pilot, app, scene)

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
        await awake(pilot, app, StoppedScreen)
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
async def test_the_question_on_a_send_takes_a_key_at_once(scene, monkeypatch):
    """DR80's end. Break: make it rest as the others do."""
    from mailctl_tui import client

    monkeypatch.setattr(client, "CLOSE_WRITE", 0.2)
    # So long that only a question that does not rest can take the key.
    monkeypatch.setattr(draftask, "QUESTION_REST", 3600)
    drafting(scene, sends=[["hold"]], hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == SEND)
        await pilot.press("ctrl+q")
        await reach(pilot, app, QuitScreen)
        type_fast(app, "y")
        await ends(pilot, app)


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
        await settle(pilot, lambda: app.screen.rest.over)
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
        await settle(pilot, lambda: app.screen.rest.over)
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
        await typist.rests(pilot, 1.1)
        await awake(pilot, app, StoppedScreen)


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
            lambda: len(screen.listing["messages"]) == 6 and not screen.busy,
        )
        screen.query_one("#messages").focus()

        for _ in range(5):
            await pilot.press("down")

        await settle(
            pilot,
            lambda: screen.highlighted_key()[2] == 21 and not screen.busy,
        )
        await pilot.press("e")
        await settle(pilot, lambda: getattr(app.screen, "filled", False))
        await pilot.press("m", "ctrl+s")
        await awake(pilot, app, ReviewScreen)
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


# ----------------------------------------------------------------------------
async def test_what_was_typed_during_a_save_is_printed(scene, monkeypatch):
    """7.5. Break: print the saved line alone, which would lose it."""
    from mailctl_tui import client

    monkeypatch.setattr(client, "CLOSE_WRITE", 20.0)
    drafting(scene, hold=SAVE, hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("x", "y")
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        # Not by the pilot, which waits for the key to be done with.
        type_fast(app, "d")
        await let_go(pilot, app, scene)
        await ends(pilot, app)

    assert app.last_words.startswith(
        "What you wrote last is not in the draft in Drafts."
    )
    assert "Hello Annxy" in app.last_words


# ----------------------------------------------------------------------------
CHANGED = (
    "To and Cc as mailctl last checked them. Later changes are not shown."
)
NEVER = "What you typed in To and Cc is not printed: mailctl never checked it."


@pytest.mark.parametrize(
    ("case", "note", "to"),
    [
        ("refused", NEVER, False),
        ("empty", "", False),
        ("saved, then refused", CHANGED, True),
        ("opened, then stopped", CHANGED, True),
        ("written, then failed", "", True),
    ],
)
async def test_what_is_printed_of_to_and_cc(scene, case, note, to):
    """DR96, and DR23. Break: print what stands in To, which may be a
    password typed in the wrong place."""
    typed = "hunter2"
    refusals = {"refused": (SAVE_PLAN, 1), "empty": (SAVE_PLAN, 1)}
    refusals |= {
        "saved, then refused": (SAVE_PLAN, 2),
        "written, then failed": (SAVE, 1),
    }
    method, nth = refusals.get(case, ("", 1))
    drafting(
        scene,
        failures={method: [{**failure("append_failed"), "from": nth}]}
        if method
        else {},
    )
    app: Any = scene.app()

    async def fails() -> None:
        await pilot.press("ctrl+d")
        await awake(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)

    async with app.run_test(size=SIZE) as pilot:
        if case == "opened, then stopped":
            form = await draft_open(pilot, app)

        else:
            form = await written(pilot, app)

        if case == "empty":
            await put(pilot, app, "to", "")

        elif case == "saved, then refused":
            await saved(pilot, app)

        if case not in ("empty", "written, then failed"):
            await put(pilot, app, "to", f"ann@shop.example, {typed}")

        if case == "opened, then stopped":
            app.client._process.kill()
            await awake(pilot, app, StoppedScreen)
            await pilot.press("q")

        else:
            await fails()
            await pilot.press("ctrl+q")

        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    said = app.last_words.splitlines()
    leaked = typed in app.last_words
    assert not leaked
    assert [each for each in said if each in (CHANGED, NEVER)] == (
        [note] if note else []
    )
    assert any(each.startswith("To: ") for each in said) is to
    assert not [each for each in said if each.startswith("Cc: ")]
    assert "Hello Ann" in app.last_words


# ----------------------------------------------------------------------------
async def test_a_review_of_the_draft_as_stored_is_a_check(scene):
    """DR96. Break: keep what the last save's plan read, and print a To that
    the user took back."""
    drafting(
        scene, failures={SAVE: [{**failure("append_failed"), "until": 1}]}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        before = value(form, "to")
        await put(pilot, app, "to", "bo@shop.example")
        await pilot.press("ctrl+d")
        await awake(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await put(pilot, app, "to", before)
        await reviewing(pilot, app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    assert len(scene.params(SAVE)) == 1
    assert CHANGED not in app.last_words
    assert "To: ann@shop.example" in app.last_words
    assert "bo@shop.example" not in app.last_words


# ----------------------------------------------------------------------------
async def test_a_reply_saved_and_then_changed_prints_its_text_alone(scene):
    """DR96, on a reply. Break: print To, where a password may be typed."""
    typed = "hunter2"
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await type_more(pilot, app, "Mine")
        await saved(pilot, app)
        await type_more(pilot, app, "Again")
        await put(pilot, app, "to", typed)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: form.note_words.startswith("Not saved:"))
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    said = app.last_words
    leaked = typed in said
    assert not leaked
    assert "Mine" in said and "Again" in said
    assert not [
        each
        for each in said.splitlines()
        if each.startswith(("To: ", "Cc: ")) or each in (CHANGED, NEVER)
    ]


# ----------------------------------------------------------------------------
async def test_a_draft_is_printed_whole(scene):
    """DR108. Break: leave out the Bcc and the added header, which nothing
    else has where the draft is gone."""
    drafting(scene, failures={SAVE: [failure("append_failed")]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 14)
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+d")
        await awake(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    said = app.last_words.splitlines()
    starts = ("To: ", "Bcc: ", "X-Order: 40 units", "Subject: ", "Hello Annx")
    places = [
        next(n for n, line in enumerate(said) if line.startswith(each))
        for each in starts
    ]
    assert places == sorted(places)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["k", "d"])
async def test_mail_says_what_became_of_it(scene, key):
    """DR17 and DR20. Break: go back without a word."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if key == "k":
            await draft_open(pilot, app)
            await type_more(pilot, app, "x")

        else:
            await written(pilot, app)

        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")

        if key == "k":
            await question_up(pilot, app, DeleteTooScreen)
            assert "Keep the saved draft k" in flat(app)
            await pilot.press("k")

        await reach(pilot, app, MailScreen)
        said = (
            "The saved draft was kept, without your last changes."
            if key == "k"
            else "Your message was discarded."
        )
        await settle(pilot, lambda: app.screen.note_words == said)


# ----------------------------------------------------------------------------
async def test_deleting_a_changed_draft_from_its_form(scene):
    """4.6, and 7.3's line on an earlier copy. Break: leave out that what was
    written since goes too, or that another copy stays."""
    drafting(
        scene, draft_replaced={"removed": False, "reason": "draft_not_removed"}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        await saved(pilot, app)
        await type_more(pilot, app, "y")
        await app.run_action("screen.delete_draft")
        await question_up(pilot, app, DeleteDraftScreen)
        assert "What you wrote since it was saved is lost." in flat(app)
        await pilot.press("Y")
        await reach(pilot, app, MailScreen)
        assert app.screen.note_words == (
            "Draft deleted. An earlier copy is still there."
        )


# ----------------------------------------------------------------------------
async def test_an_old_quit_question_goes_when_mailctl_does(scene):
    """5.9. Break: leave the one that offers ``s``, which could save
    nothing."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+q")
        old = await question_up(pilot, app, QuitScreen)
        assert "and quit s" in flat(app)
        app.client._process.kill()
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, QuitScreen) and app.screen is not old
            ),
        )
        assert old not in app.screen_stack
        await pilot.pause()
        assert "mailctl stopped, so this can't be saved now." in flat(app)
        assert "and quit s" not in flat(app)


# ----------------------------------------------------------------------------
async def test_a_save_to_quit_that_failed_over_the_keep_question(scene):
    """Escape, Ctrl+Q, ``s``. Break: go back to the keep question, which
    hides why nothing was saved."""
    drafting(scene, failures={SAVE: [failure("append_failed")]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("s")
        await awake(pilot, app, ErrorScreen)
        assert "The draft was not saved." in flat(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
