"""What a screen that opens under somebody typing does with the next keys: a
review, the stopped screen, the quit question and "Save without this?" (#544 -
drafts in the TUI). DR numbers are those of ``design/drafts.md`` section 8."""

from typing import Any

import pytest
from conftest import awake, digest, reach, settle
from draft_support import (
    SAVE,
    SAVE_PLAN,
    SEND,
    draft_open,
    drafting,
    flat,
    reviewing,
    type_more,
    written,
)
from mailctl_tui import draftask
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.draftask import KeepScreen, WithoutScreen
from mailctl_tui.newmessage import MessageScreen
from mailctl_tui.pause import NEEDS_YOU
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replysend import QuitScreen, ReviewScreen
from reply_support import form_open, over, question_up, title, words
from test_draft_leave import SECRET, Typist
from test_message_leaving import ends
from test_reply_send import MAYBE, NOT_SENT
from textual import events

SIZE = (80, 24)
SENDS = {
    "reply": "mail.reply.execute",
    "message": "mail.send.execute",
    "draft": SEND,
}


# ----------------------------------------------------------------------------
async def changed_form(pilot, app, kind: str) -> Any:
    if kind == "message":
        return await written(pilot, app)

    form = (
        await form_open(pilot, app)
        if kind == "reply"
        else await draft_open(pilot, app)
    )
    await type_more(pilot, app, "x")

    return form


# ----------------------------------------------------------------------------
def prompt(app) -> str:
    """The line that says what the review's keys do."""
    return app.screen.prompt_words


# ----------------------------------------------------------------------------
def dimmed(app) -> bool:
    return app.screen.query_one("#do-send").has_class("-not-now")


# ----------------------------------------------------------------------------
def executes(scene) -> list[str]:
    """What was sent, or tried."""
    return [
        each
        for each in scene.seen()["methods"]
        if each.endswith("execute") and each not in (SAVE, "mail.mark.execute")
    ]


# ############################################################################
# The review
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", SENDS)
async def test_a_review_sends_nothing_at_first(scene, monkeypatch, kind):
    """DR88. Break: take ``y`` as the review opens, which is the y of a word
    typed on."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await changed_form(pilot, app, kind)
        typist = Typist(app, monkeypatch)
        await typist.rests(pilot, 2)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: "y works in a second" in prompt(app))
        assert dimmed(app)
        await pilot.press("y")
        await settle(
            pilot,
            lambda: (
                "Not sent yet. Wait a second, then press y." in prompt(app)
            ),
        )
        typist.now += 0.9
        await pilot.press("y")
        await typist.rests(pilot, 0.9)
        assert dimmed(app)
        await typist.rests(pilot, 0.2)
        await settle(pilot, lambda: not dimmed(app))
        said = "Not sent yet. y sends, Esc goes back."
        await settle(pilot, lambda: said in prompt(app))
        await typist.rests(pilot, 10)
        assert said in prompt(app)
        assert executes(scene) == []
        await pilot.press("y")
        assert title(await over(pilot, app)) in ("Message sent", "Reply sent")

    assert executes(scene) == [SENDS[kind]]


# ----------------------------------------------------------------------------
async def test_a_review_left_alone_says_what_y_does(scene, monkeypatch):
    """DR88. Break: say that it is not sent yet to somebody who pressed
    nothing."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: "works in a second" in prompt(app))
        await typist.rests(pilot, 1.1)
        await settle(
            pilot, lambda: prompt(app).startswith("y sends, Esc goes back.")
        )


# ----------------------------------------------------------------------------
async def test_a_review_begun_again_waits_too(scene, monkeypatch):
    """DR88, by ``p``. Break: leave the first review's second behind it."""
    drafting(scene, sends=[[NOT_SENT], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+s")
        await awake(pilot, app, ReviewScreen)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Not sent"
        typist = Typist(app, monkeypatch)
        await pilot.press("p")
        await settle(pilot, lambda: "works in a second" in prompt(app))
        await pilot.press("y")
        await settle(pilot, lambda: "Wait a second" in prompt(app))
        assert len(executes(scene)) == 1
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not dimmed(app))
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"


# ----------------------------------------------------------------------------
async def test_a_review_with_a_caution_waits_for_its_capital(
    scene, monkeypatch
):
    """DR88. Break: name ``y``, or let the words run off 60 columns."""
    drafting(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+s")
        await awake(pilot, app, ReviewScreen)
        await pilot.press("y")
        await over(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("escape")
        await reach(pilot, app, MessageScreen)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: "Y works in a second." in flat(app))
        await pilot.press("Y")
        await settle(
            pilot,
            lambda: "Not sent yet. Wait a second, then press Y." in flat(app),
        )
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: "Not sent yet: Y sends." in flat(app))
        assert "to check" in prompt(app)
        assert len(executes(scene)) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pasted", [False, True])
@pytest.mark.parametrize("kind", SENDS)
async def test_words_typed_on_send_nothing(scene, monkeypatch, kind, pasted):
    """DR89. Break: count the second from when the review opened, or take a
    key after a pause to think as one meant for it."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await changed_form(pilot, app, kind)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        typed = "thank you very much, quite so"

        if pasted:
            app.post_message(events.Paste(typed))
            await pilot.pause()

        else:
            await typist.types(pilot, typed)

        await pilot.press("enter")
        assert isinstance(app.screen, ReviewScreen)
        assert executes(scene) == []
        await typist.rests(pilot, 1.2)
        await settle(pilot, lambda: not dimmed(app))
        await typist.types(pilot, "thank you")
        assert isinstance(app.screen, ReviewScreen)
        assert executes(scene) == []
        await settle(pilot, lambda: dimmed(app))
        assert "Not sent yet." in prompt(app)
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not dimmed(app))
        await pilot.press("y")
        await over(pilot, app)

    assert executes(scene) == [SENDS[kind]]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["pagedown", "tab"])
async def test_what_a_review_takes_at_once(scene, monkeypatch, key):
    """DR90. Break: drop every key, or begin the second again at each."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app, "a line\n" * 60)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        review = app.screen
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is review)
        await pilot.click("#do-send")
        await pilot.pause()
        assert executes(scene) == []
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not dimmed(app))
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        typist.now += 0.9
        await pilot.press(key)

        if key == "pagedown":
            pane = app.screen.query_one("#review-pane")
            await settle(pilot, lambda: pane.scroll_y > 0)

        typist.now += 0.2
        await pilot.press("y")
        await over(pilot, app)

    assert len(executes(scene)) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["enter", "backspace", "delete"])
async def test_keys_of_writing_begin_the_second_again(scene, monkeypatch, key):
    """DR88 and DR89. Break: count letters alone as typing, and "so", Enter,
    "y" sends."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: "works in a second" in prompt(app))
        typist.now += 0.9
        await pilot.press(key)
        await settle(pilot, lambda: "Not sent yet. Wait" in prompt(app))
        typist.now += 0.2
        await pilot.press("y")
        await pilot.pause()
        assert app.screen.state == ReviewScreen.REVIEW
        assert "Not sent yet. Wait" in prompt(app)

    assert executes(scene) == []


# ----------------------------------------------------------------------------
async def test_a_review_first_drawn_under_another_screen(scene, monkeypatch):
    """DR88. Break: begin the second only where the review is in front as it
    is drawn, and it never ends."""
    drafting(scene)
    app: Any = scene.app()
    real = ReviewScreen.show_review

    def covered(self) -> None:
        real(self)
        self.app.push_screen(ErrorScreen("In front", "Of the review."))

    monkeypatch.setattr(ReviewScreen, "show_review", covered)

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ErrorScreen)
        review = app.screen_stack[-2]
        assert isinstance(review, ReviewScreen)
        await settle(pilot, lambda: review.drawn)
        await typist.rests(pilot, 5)
        assert review.rests
        await pilot.press("escape")
        await settle(pilot, lambda: "works in a second" in prompt(app))
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not dimmed(app))
        await pilot.press("y")
        await over(pilot, app)

    assert executes(scene) == [SENDS["message"]]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "late", ["count_marks", "draw", "now_drawn", "look", "rested"]
)
async def test_what_comes_late_to_a_closed_review(scene, late):
    """Textual runs what waits for a refresh on whichever screen is up by
    then. Break: look for the review's widgets once they are gone, which ends
    the TUI and loses the text."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        # Not marked as a draft, so its review has a caution to count.
        form = await draft_open(pilot, app, 17)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        review = app.screen
        await settle(pilot, lambda: review.drawn)
        assert review.marks
        await pilot.press("escape")
        await settle(
            pilot, lambda: app.screen is form and not review.is_attached
        )
        review.rest.ended = True
        app.call_later(getattr(review, late))
        await pilot.pause()
        await type_more(pilot, app, "x")
        assert form.written.endswith("x")


# ----------------------------------------------------------------------------
async def test_a_send_that_ends_under_another_section(scene):
    """Break: take a review that is not on the stack of the section shown for
    a closed one, and leave it saying that Esc tries to stop the send."""
    drafting(scene, sends=[["hold", "sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+s")
        await awake(pilot, app, ReviewScreen)
        review = app.screen
        await pilot.press("y")
        await settle(pilot, lambda: "tries to stop" in review.prompt_words)
        await app.run_action("section('filters')")
        await settle(pilot, lambda: app.current_mode == "filters")
        scene.release()
        await settle(
            pilot,
            lambda: review.prompt_words == "Enter goes back to Mail.",
        )
        assert title(review) == "Message sent"


# ----------------------------------------------------------------------------
async def test_mailctl_stopping_under_a_review(scene, monkeypatch):
    """DR109. Break: let ``y`` through while the stopped screen waits."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: not dimmed(app))
        await pilot.press("pagedown")
        app.client._process.kill()
        await settle(pilot, lambda: app.pause.holding, tries=400)
        await pilot.press("y")
        await reach(pilot, app, StoppedScreen)

    assert executes(scene) == []


# ############################################################################
# mailctl stopping
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("state", ["saving", "changed", "unchanged"])
async def test_the_stopped_screen_opens_under_no_key(
    scene, monkeypatch, state
):
    """DR91. Break: open it at once, where a q of what is typed quits."""
    drafting(scene, hold=SAVE)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        typist = Typist(app, monkeypatch)

        if state != "unchanged":
            await type_more(pilot, app, "x")

        if state == "saving":
            await pilot.press("ctrl+d")
            await settle(pilot, lambda: scene.seen().get("held") == SAVE)

        # A key that writes nothing, where there is to be nothing unsaved.
        await pilot.press("left")
        app.client._process.kill()
        await settle(pilot, lambda: app.pause.holding, tries=400)

        if state != "unchanged":
            before = form.written
            await typist.types(pilot, "quite")
            assert len(form.written) == len(before) + 5

        assert app.screen is form
        await settle(pilot, lambda: form.note_words == NEEDS_YOU)
        await typist.rests(pilot, 1.1)
        await reach(pilot, app, StoppedScreen)
        stopped = app.screen
        await pilot.press("q", "d", "ctrl+r")
        await pilot.pause()
        assert app.is_running and app.screen is stopped
        assert app.stopped is stopped
        await settle(pilot, lambda: NEEDS_YOU in flat(app))

        if state != "unchanged":
            await pilot.press("ctrl+q")
            await question_up(pilot, app, QuitScreen)
            await pilot.press("escape")
            await settle(pilot, lambda: app.screen is stopped)

        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: stopped.rest.over)
        await pilot.press("q")

        if state == "unchanged":
            await ends(pilot, app)

        else:
            await reach(pilot, app, QuitScreen)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("at", ["save", "listing"])
async def test_mailctl_stopping_at_the_password_prompt(scene, monkeypatch, at):
    """DR92. Break: take the rest of the password, a q among it, for the
    stopped screen's keys. No assertion here prints what was typed."""
    secret = "aqd"
    asks = SAVE_PLAN if at == "save" else "mail.search"
    drafting(
        scene,
        password_sha256=digest(SECRET),
        password_on=[asks],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        typist = Typist(app, monkeypatch)

        if at == "save":
            await written(pilot, app)
            await pilot.press("ctrl+d")
            await settle(pilot, lambda: app.pause.holding)
            await typist.rests(pilot, 1.1)

        await reach(pilot, app, PasswordScreen)
        await typist.rests(pilot, 2)
        await settle(
            pilot, lambda: app.screen.rest is None or app.screen.rest.over
        )
        await pilot.press("b")
        app.client._process.kill()

        for _ in range(400):
            if isinstance(app.screen, StoppedScreen) or not app.is_running:
                break

            typist.now += 0.1
            await pilot.press("b")

        for each in secret * 2:
            typist.now += 0.1
            await pilot.press(each)

        await pilot.pause()
        up = isinstance(app.screen, StoppedScreen)
        assert app.is_running and up
        leaked = secret in flat(app)
        assert not leaked

    leaked = secret in (app.last_words or "")
    assert not leaked


# ----------------------------------------------------------------------------
async def test_the_stopped_screen_counts_what_was_typed_last(
    scene, monkeypatch
):
    """DR91 and 5.12. Break: say that what is typed while that screen waits is
    saved as a draft."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("left")
        app.client._process.kill()
        await settle(pilot, lambda: app.pause.holding, tries=400)
        await typist.types(pilot, "more")
        await typist.rests(pilot, 1.1)
        await reach(pilot, app, StoppedScreen)
        assert words(app.screen, "stands") == (
            "Your message is still open, and what you wrote is kept until "
            "you quit."
        )


# ----------------------------------------------------------------------------
async def test_a_change_undone_during_the_save_it_was_in(scene, monkeypatch):
    """5.12. Break: say that the message is saved as a draft, when the save
    cut off may have put the text undone since in its place."""
    drafting(scene, hold=SAVE)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        typist = Typist(app, monkeypatch)
        before = form.written
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("backspace")
        assert form.written == before
        app.client._process.kill()
        await settle(pilot, lambda: app.pause.holding, tries=400)
        await typist.rests(pilot, 1.1)
        await reach(pilot, app, StoppedScreen)
        said = " ".join(words(app.screen, "stands").split())
        assert said == (
            "The draft may not have been saved. Your message is still open, "
            "and what you wrote is kept until you quit."
        )


# ############################################################################
# The questions
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["review", "stopped"])
async def test_a_plain_q_asks_and_then_waits(scene, monkeypatch, where):
    """DR107. Break: let the d of ``quite good`` throw the mail away."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await typist.rests(pilot, 2)

        if where == "review":
            await pilot.press("ctrl+s")
            await reach(pilot, app, ReviewScreen)
            await settle(pilot, lambda: app.screen.drawn)
            await typist.rests(pilot, 1.2)
            await settle(pilot, lambda: not dimmed(app))

        else:
            app.client._process.kill()
            await reach(pilot, app, StoppedScreen)
            await typist.rests(pilot, 1.2)
            await settle(pilot, lambda: app.screen.rest.over)

        await typist.types(pilot, "quite good")
        await pilot.pause()
        assert app.is_running and isinstance(app.screen, QuitScreen)
        assert executes(scene) == []
        await settle(pilot, lambda: NEEDS_YOU in flat(app))
        await pilot.press("escape")
        await settle(pilot, lambda: not isinstance(app.screen, QuitScreen))
        await typist.rests(pilot, 1.2)
        await settle(pilot, lambda: app.screen.rest.over)
        await pilot.press("q")
        await reach(pilot, app, QuitScreen)
        await typist.rests(pilot, 1.2)
        await settle(pilot, lambda: app.screen.rest.over)
        await pilot.press("d")
        await ends(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("before", ["asked by q", "q typed"])
async def test_ctrl_q_after_a_q_waits_its_own_time(scene, monkeypatch, before):
    """DR107's end. Break: go on from the ``q`` before, and hold back the
    keys of a question that Ctrl+Q opened for a second."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        asked = before == "asked by q"

        if asked:
            await reviewing(pilot, app)

        # The clock stands still, so a question that waits a second for no
        # key never takes one; and the half second is over at once.
        Typist(app, monkeypatch)
        monkeypatch.setattr(draftask, "QUESTION_REST", 0)
        await pilot.press("q")

        if asked:
            await reach(pilot, app, QuitScreen)
            assert app.screen.resting
            await pilot.press("escape")
            await reach(pilot, app, ReviewScreen)

        await pilot.press("ctrl+q")
        await reach(pilot, app, QuitScreen)
        assert not app.screen.resting
        await pilot.press("d")
        await ends(pilot, app)


# ----------------------------------------------------------------------------
async def test_asked_again_over_the_stopped_screen(scene, monkeypatch):
    """4.4. Break: ask with the half second of a question that Ctrl+Q opened,
    under somebody whose q was a letter."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)
        await pilot.press("ctrl+s")
        await awake(pilot, app, ReviewScreen)
        typist = Typist(app, monkeypatch)
        # Not by the half second, which would hide it.
        monkeypatch.setattr(draftask, "QUESTION_REST", 0)
        await pilot.press("q")
        await reach(pilot, app, QuitScreen)
        first = app.screen
        app.client._process.kill()
        await settle(pilot, lambda: app.pause.holding, tries=400)
        await typist.rests(pilot, 1.1)
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, QuitScreen) and app.screen is not first
            ),
        )
        asked = app.screen
        assert app.screen_stack[-2] is app.stopped
        await pilot.press("d")
        await pilot.pause()
        assert app.is_running and app.screen is asked
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: asked.rest.over)
        await pilot.press("d")
        await ends(pilot, app)

    assert "Hello Ann" in app.last_words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["key", "close"])
async def test_saving_without_a_file_takes_no_y_of_a_word(
    scene, monkeypatch, by
):
    """DR100. Break: open it with the half second of a question the user
    asked for."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 15)
        await type_more(pilot, app, "x")
        typist = Typist(app, monkeypatch)

        async def asks() -> None:
            if by == "key":
                await pilot.press("ctrl+d")

            else:
                await pilot.press("escape")
                await question_up(pilot, app, KeepScreen)
                await pilot.press("s")

            await reach(pilot, app, WithoutScreen)

        await asks()
        typist.now += 0.3
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: form.wait is None and not form.saving)
        await asks()
        typist.now += 0.6
        await pilot.press("y")
        await typist.types(pilot, "yes, by May")
        await pilot.pause()
        assert isinstance(app.screen, WithoutScreen)
        assert SAVE_PLAN not in scene.seen()["methods"]
        await settle(pilot, lambda: NEEDS_YOU in flat(app))
        await typist.rests(pilot, 1.1)
        await settle(pilot, lambda: app.screen.rest.over)
        await pilot.press("y")
        await settle(pilot, lambda: SAVE in scene.seen()["methods"])


# ----------------------------------------------------------------------------
async def test_a_paste_is_typing_too(scene, monkeypatch):
    """5.1. Break: count keys alone, and open the popup under somebody
    pasting."""
    from draft_support import failure

    drafting(scene, hold=SAVE, failures={SAVE: [failure("append_failed")]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        typist = Typist(app, monkeypatch)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        typist.now += 5
        app.post_message(events.Paste("pasted"))
        await settle(pilot, lambda: "pasted" in form.written)
        scene.release()
        await settle(pilot, lambda: form.note_words == NEEDS_YOU)
        assert app.screen is form
