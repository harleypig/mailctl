"""Saving what is written as a draft with Ctrl+D: what is asked, what is
said of it, and each way it can fail (#544 - drafts in the TUI). DR numbers
are those of ``design/drafts.md`` section 8."""

import re
from typing import Any

import pytest
from conftest import awake, digest, reach, settle
from draft_support import (
    ANSWER,
    DISCARD,
    DRAFTS,
    ORIGINAL,
    PLAIN,
    SAVE,
    SAVE_PLAN,
    SEND,
    SEND_PLAN,
    cancels,
    change,
    draft_open,
    drafting,
    failure,
    flat,
    held,
    lost,
    reviewing,
    saved,
    type_more,
    under_title,
    written,
)
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.draftask import KeepScreen, WithoutScreen
from mailctl_tui.drafts import Copy, LeftOut, Memory
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from message_support import message_open
from reply_support import (
    ANN,
    drawn,
    form_open,
    over,
    put,
    question_up,
    start,
    title,
    value,
    words,
)
from test_message_leaving import ends, type_fast
from textual.widgets import Input

SIZE = (80, 24)
SECRET = "correct horse"

# What the status line says became of the earlier copy.
STILL = "Draft saved. The earlier copy is still there too."
MAYBE_THERE = "Draft saved. The earlier copy may still be there."
NOT_THERE = "Draft saved. The earlier copy was gone already."


# ----------------------------------------------------------------------------
async def test_a_message_is_saved_and_saved_again(scene):
    """DR7 and DR8. Break: ask first, send every field each time, or save
    beside the first."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await saved(pilot, app)
        assert app.screen is form
        assert form.focused.id == "text"
        assert form.note_words == "Draft saved in Drafts."
        assert "Saved as a draft at " in words(form, "reply-title")
        await type_more(pilot, app, "x")
        assert "Changed since it was saved" in words(form, "reply-title")
        await saved(pilot, app)

    first, second = scene.params(SAVE_PLAN)
    assert first == {
        "from": "you@example.org",
        "to": [ANN["address"]],
        "cc": [],
        "subject": "Quote",
        "text": "Hello Ann",
    }
    assert second == {
        "replaces": 21,
        "uidvalidity": 900,
        "text": "Hello Annx",
    }
    assert len(scene.params(SAVE)) == 2
    assert 21 not in held(scene) and held(scene)[22]["body"] == "Hello Annx"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["from", "to", "cc", "subject", "text"])
async def test_every_part_saves_by_the_key(scene, name):
    """DR9. Break: leave Ctrl+D to a field, which deletes by it."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        part = form.query_one(f"#{name}")
        part.focus()
        await pilot.press("home")
        before = (value(form, "to"), value(form, "subject"), form.written)
        await saved(pilot, app)
        assert before == (
            value(form, "to"),
            value(form, "subject"),
            form.written,
        )

        if name in ("to", "text"):
            await pilot.press("delete")
            await pilot.pause()
            assert (value(form, "to"), form.written) != (
                before[0],
                before[2],
            )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("to", ["", "bo@shop.example"])
async def test_a_reply_is_saved_as_an_answer(scene, to):
    """DR10. Break: send To where it was not changed."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")

        if to:
            await put(pilot, app, "to", to)

        await saved(pilot, app)
        assert title_row(form).startswith("Reply to")

    params = scene.params(SAVE_PLAN)[0]
    assert {
        "answers": params["answers"],
        "folder": params["folder"],
        "uidvalidity": params["uidvalidity"],
    } == {
        "answers": ORIGINAL["uid"],
        "folder": ORIGINAL["folder"],
        "uidvalidity": ORIGINAL["uidvalidity"],
    }
    assert params["cc"] == []
    assert params.get("to") == ([to] if to else None)
    assert params["text"].count("> Hello, 40 units?") == 1


# ----------------------------------------------------------------------------
def title_row(form) -> str:
    return words(form, "reply-title")


# ----------------------------------------------------------------------------
async def test_what_there_is_not_to_save(scene):
    """DR11. Break: ask mailctl, which would refuse it, or save twice."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert form.note_words == "Ctrl+D: nothing is written yet."
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        form = await message_open(pilot, app)
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert form.note_words == "Ctrl+D: nothing is written yet."
        assert SAVE_PLAN not in scene.seen()["methods"]
        await put(pilot, app, "cc", "cy@shop.example")
        await saved(pilot, app)
        assert [e["address"] for e in held(scene)[21]["cc"]] == [
            "cy@shop.example"
        ]
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        form = await message_open(pilot, app)
        await put(pilot, app, "subject", "Quote")
        await saved(pilot, app)
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert form.note_words == (
            "Ctrl+D: nothing has changed since it was saved."
        )
        assert len(scene.params(SAVE_PLAN)) == 2


# ----------------------------------------------------------------------------
async def test_typing_during_a_save(scene):
    """DR12. Break: take what is on the form once it is saved for what was
    saved."""
    drafting(scene, hold=SAVE)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("x", "y")
        assert form.written == "Hello Annxy"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert form.note_words == "Ctrl+S: the draft is still being saved."
        scene.release()
        await settle(pilot, lambda: form.saving is None)
        assert "Changed since it was saved" in title_row(form)
        await saved(pilot, app)

    assert scene.params(SAVE_PLAN)[1]["text"] == "Hello Annxy"


# ----------------------------------------------------------------------------
async def test_escape_during_a_save(scene):
    """DR13 and DR78. Break: leave the form, or ask twice to stop."""
    drafting(scene, hold=SAVE, hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is form
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is form
        assert form.note_words == (
            "Esc: waiting to hear whether the draft was saved."
        )
        scene.release()
        await settle(pilot, lambda: form.saving is None)
        assert app.screen is form
        assert form.note_words == "Draft saved in Drafts."
        await type_more(pilot, app, "x")
        await saved(pilot, app)

    assert scene.params(SAVE_PLAN)[1]["replaces"] == 21
    assert cancels(scene) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("replaced", "line", "status", "caution"),
    [
        (
            "holds_more",
            "An earlier copy is still in Drafts",
            STILL,
            "The earlier draft is still in Drafts. Don't send that one.",
        ),
        (
            "not_marked_as_draft",
            "An earlier copy is still in Drafts",
            STILL,
            "The earlier draft is still in Drafts. Don't send that one.",
        ),
        (
            "remove_unsupported",
            "An earlier copy is still in Drafts",
            STILL,
            "2 earlier drafts are still in Drafts. Don't send those.",
        ),
        (
            "draft_not_removed",
            "An earlier copy is still in Drafts",
            STILL,
            "The earlier draft is still in Drafts. Don't send that one.",
        ),
        (
            None,
            "An earlier copy may still be in Drafts.",
            MAYBE_THERE,
            "may be in Drafts",
        ),
        (
            "already_gone",
            "The earlier copy was gone. Another program may have saved or "
            "sent it.",
            NOT_THERE,
            "was gone from Drafts",
        ),
    ],
)
async def test_what_became_of_the_earlier_copy(
    scene, replaced, line, status, caution
):
    """DR14 and DR67. Break: read every reason as removed."""
    drafting(
        scene,
        draft_replaced={
            "removed": None if replaced is None else False,
            "reason": replaced,
        },
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+d")
        await settle(
            pilot, lambda: form.saving is None and form.note_words != ""
        )
        assert line in under_title(form)
        assert form.note_words == status

        if replaced == "remove_unsupported":
            await type_more(pilot, app, "y")
            await pilot.press("ctrl+d")
            await settle(
                pilot,
                lambda: "2 earlier copies" in under_title(form),
            )

        change(scene, draft_replaced={})
        review = await reviewing(pilot, app)
        assert caution in " ".join(words(review, "review-rows").split())
        assert "Send anyway" in flat(app)
        await pilot.press("Y" if replaced == "already_gone" else "y")
        assert title(await over(pilot, app)) == "Message sent"

        if replaced != "already_gone":
            several = replaced == "remove_unsupported"
            assert (
                "Don't send those." if several else "Don't send that one."
            ) in flat(app)
            await pilot.press("enter")
            await reach(pilot, app, MailScreen)
            await settle(pilot, lambda: "may hold a copy" in flat(app))


# ----------------------------------------------------------------------------
async def test_only_what_changed_is_sent(scene):
    """DR15. Break: send To as the form shows it, which has no name."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        await saved(pilot, app)
        assert held(scene)[21]["to"] == [ANN]
        await put(pilot, app, "to", "")
        await saved(pilot, app)

    first, second = scene.params(SAVE_PLAN)
    assert "to" not in first
    assert second["to"] == []


# ----------------------------------------------------------------------------
FAILURES = [
    ("append_failed", "The draft was not saved.", ErrorScreen),
    ("no_drafts_folder", "Set drafts_folder", ErrorScreen),
    ("remove_unsupported", "The draft was not saved.", ErrorScreen),
    ("draft_unconfirmed", "The draft may have been saved.", ErrorScreen),
    ("append_unconfirmed", "The draft may have been saved.", ErrorScreen),
    (-32603, "The draft may have been saved.", ErrorScreen),
]


@pytest.mark.parametrize(("code", "says", "screen"), FAILURES)
async def test_a_save_that_failed(scene, code, says, screen):
    """DR52 and DR53. Break: say that it was not saved where nobody
    knows."""
    drafting(scene, failures={SAVE: [{"code": code, "message": "no luck"}]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await reach(pilot, app, screen)
        await pilot.pause()
        shown = flat(app)
        assert says in shown and "no luck" in shown
        unsure = "may have been" in says
        assert ("was not saved" in shown) is not unsure
        await settle(pilot, lambda: app.screen.rest.over, tries=400)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Ann"
        assert value(form, "subject") == "Quote"
        assert (
            "A copy of this may be in Drafts." in under_title(form)
        ) is unsure
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert (
            "What you wrote may not be kept anywhere."
            if unsure
            else "What you wrote is not kept anywhere."
        ) in flat(app)

    assert len(scene.params(SAVE)) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("part", "says"),
    [("text", "the text"), ("subject", "the subject")],
)
async def test_a_character_it_cant_read(scene, part, says):
    """DR52, ``draft_characters``."""
    drafting(
        scene, failures={SAVE_PLAN: [failure("draft_characters", part=part)]}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(
            pilot, lambda: form.focused.id == part and form.note_words
        )
        assert form.note_words == (
            f"Not saved: a character in {says} can't be read."
        )


# ----------------------------------------------------------------------------
async def test_an_address_it_cant_read(scene):
    """DR52 and DR76. Break: quote what was typed, which may be a
    password."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await put(pilot, app, "to", "bo@")
        form.query_one(ReplyText).focus()
        await pilot.press("ctrl+d")
        await settle(
            pilot,
            lambda: (
                form.note_words
                == "Not saved: correct the address, or clear it."
            ),
        )
        assert form.focused.id == "to"
        assert words(form, "to-says")
        assert "bo@" not in words(form, "to-says")
        assert value(form, "to") == "bo@"

    assert SAVE not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("draft", [PLAIN, ANSWER], ids=["plain", "answer"])
async def test_a_draft_gone_behind_the_form(scene, draft):
    """DR54, DR71 and DR83. Break: save it as new without a word, or drop
    what only the draft held."""
    drafting(scene, drafts=[draft])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, draft["uid"])
        await type_more(pilot, app, "x")
        change(scene, drafts_gone=[draft["uid"]])
        await pilot.press("ctrl+d")
        await settle(
            pilot,
            lambda: "This draft is no longer in Drafts" in under_title(form),
        )
        assert SAVE not in scene.seen()["methods"]
        await settle(pilot, lambda: form.saving is None)
        await saved(pilot, app)
        assert "An earlier copy of this draft was gone" in under_title(form)
        await type_more(pilot, app, "y")
        review = await reviewing(pilot, app)
        assert "Capital Y sends it." in " ".join(
            words(review, "review-rows").split()
        )
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot,
            lambda: [e["uid"] for e in app.screen.listing["messages"]] == [22],
        )
        form = await draft_open(pilot, app, 22)
        assert "An earlier copy of this draft was gone" in under_title(form)
        await reviewing(pilot, app)
        await pilot.press("y")
        await pilot.pause()
        assert SEND not in scene.seen()["methods"]
        assert "Y sends" in app.screen.note_words
        await pilot.press("Y")
        assert title(await over(pilot, app)) == "Message sent"

    params = scene.params(SAVE_PLAN)[1]
    assert "replaces" not in params
    assert params["text"] == "Hello Annx"
    assert params["subject"] == "Quote for 40 units"
    # To was not changed, so it still has the name the form can't show.
    assert params["to"] == ['"Ann Buyer" <ann@shop.example>']

    if draft is ANSWER:
        assert "bo@shop.example" in str(params["bcc"])
        assert params["headers"] == ["X-Order=40 units"]
        assert params["answers"] == 41
        assert params["folder"] == "INBOX.Lists"


# ----------------------------------------------------------------------------
async def test_a_draft_gone_as_it_is_reviewed(scene):
    """DR83. Break: take the form for unchanged, and close it."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        change(scene, drafts_gone=[13])
        await pilot.press("ctrl+s")
        await settle(
            pilot,
            lambda: "This draft is no longer in Drafts" in under_title(form),
        )
        await pilot.press("escape")
        asks = await question_up(pilot, app, KeepScreen)
        assert "Keep this message?" in flat(app)
        await pilot.press("n")
        await settle(pilot, lambda: app.screen is not asks)
        await saved(pilot, app)
        assert held(scene)[21]["body"] == "Hello Ann"

    assert "replaces" not in scene.params(SAVE_PLAN)[0]


# ----------------------------------------------------------------------------
async def test_the_folder_renumbered(scene):
    """DR81. Break: say that the draft is gone."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        change(scene, drafts_uidvalidity=901)
        await pilot.press("ctrl+d")
        await settle(
            pilot,
            lambda: "The numbers in Drafts changed" in under_title(form),
        )
        assert "no longer in" not in under_title(form)
        await settle(pilot, lambda: form.saving is None)
        await saved(pilot, app)
        review = await reviewing(pilot, app)
        shown = " ".join(words(review, "review-rows").split())
        assert "may be in Drafts" in shown
        assert "Capital Y sends it." in shown


# ----------------------------------------------------------------------------
async def test_mailctl_dying_during_a_save(scene):
    """DR55 and DR68's end. Break: save again by itself."""
    drafting(scene, die_on=SAVE)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await awake(pilot, app, StoppedScreen)
        await pilot.pause()
        assert "The draft may not have been saved." in flat(app)
        change(scene, die_on="")
        await settle(pilot, lambda: app.screen.rest.over, tries=400)
        await pilot.press("ctrl+r")
        await settle(
            pilot, lambda: app.stopped is None and app.started, tries=400
        )
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Ann"
        assert "A copy of this may be in Drafts." in under_title(form)
        review = await reviewing(pilot, app)
        assert "may be in Drafts" in " ".join(
            words(review, "review-rows").split()
        )

    # What the mailctl started since was asked.
    assert SAVE not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_the_password_asked_for_during_a_save(scene):
    """DR56. Break: say that a message is not sent."""
    drafting(scene, password_sha256=digest(SECRET), password_on=[SAVE_PLAN])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await reach(pilot, app, PasswordScreen)
        await settle(
            pilot,
            lambda: (
                "The draft is not saved yet. Saving it needs the password."
                in flat(app)
            ),
        )
        assert app.screen.query_one(Input).value == ""
        await settle(pilot, lambda: app.screen.rest.over, tries=400)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: form.saving is None)
        assert "not saved" in form.note_words
        assert form.written == "Hello Ann"


# ----------------------------------------------------------------------------
async def test_a_mailctl_too_old_to_save(scene):
    """DR57."""
    drafting(
        scene,
        failures={SAVE_PLAN: [{"code": -32601, "message": "no method"}]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await awake(pilot, app, ErrorScreen)
        assert "The draft was not saved." in flat(app)
        assert "too old to save drafts. Update mailctl." in flat(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+d")
        await settle(
            pilot,
            lambda: (
                form.note_words
                == "Ctrl+D: this mailctl is too old to save drafts."
            ),
        )
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert "Discard d" in flat(app)
        assert "Save as a draft s" not in flat(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("stage", [SAVE_PLAN, SAVE])
async def test_a_save_goes_on_in_another_section(scene, stage):
    """DR64. Break: stop it on leaving Mail, as another
    plan is."""
    drafting(scene, hold=stage)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == stage)
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        scene.release()
        await settle(pilot, lambda: form.saving is None)
        await settle(pilot, lambda: "Draft saved in Drafts." in flat(app))

    assert cancels(scene) == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("reply", [False, True])
@pytest.mark.parametrize("failed", [SAVE, SAVE_PLAN])
@pytest.mark.parametrize(
    "code", ["draft_unconfirmed", "append_unconfirmed", -32603]
)
async def test_a_copy_nobody_can_vouch_for(scene, code, failed, reply):
    """DR68. Break: forget it once a later save worked."""
    if code == -32603 and failed == SAVE_PLAN:
        pytest.skip("a plan writes nothing, so that is a plain failure")

    drafting(
        scene,
        failures={failed: [{"code": code, "message": "no luck", "until": 1}]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if reply:
            form = await form_open(pilot, app)
            await type_more(pilot, app, "Hello")

        else:
            form = await written(pilot, app)

        await pilot.press("ctrl+d")
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: app.screen.rest.over, tries=400)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        review = await reviewing(pilot, app)
        shown = " ".join(words(review, "review-rows").split())
        assert "A copy of this may be in Drafts." in shown
        assert "Will be removed" not in shown
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await saved(pilot, app)
        review = await reviewing(pilot, app)
        shown = " ".join(words(review, "review-rows").split())
        assert "A copy of this may be in Drafts." in shown
        await pilot.press("y")
        assert title(await over(pilot, app)) in ("Message sent", "Reply sent")
        assert "Don't send that one." in flat(app)

    first = "mail.reply.plan" if reply else "mail.send.plan"
    assert scene.params(SEND_PLAN) == [{"uid": 21, "uidvalidity": 900}]
    assert len(scene.params(first)) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("uid", [13, 14])
async def test_a_draft_emptied(scene, uid):
    """DR77. Break: leave the Bcc of 14 out of what it holds."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, uid)

        for name in ("to", "subject"):
            await put(pilot, app, name, "")

        form.query_one(ReplyText).text = ""
        await pilot.pause()

        if uid == 14:
            await saved(pilot, app)

            return

        emptied = "The draft is empty now. Delete it, or write something."
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert form.note_words == emptied
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("s")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: form.note_words == emptied)

    assert SAVE_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_a_file_is_asked_about_before_it_is_left_out(scene):
    """DR31 and DR69. Break: save without a word, or ask at every save."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 15)
        assert "1 file (quote.pdf)" in under_title(form)
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert form.note_words == (
            "Ctrl+S: send it with the program that wrote it."
        )

        for key in ("escape", "n", "enter"):
            await pilot.press("ctrl+d")
            await question_up(pilot, app, WithoutScreen)
            assert "quote.pdf" in flat(app)
            await pilot.press(key)
            await settle(pilot, lambda: app.screen is form)

        await settle(pilot, lambda: form.wait is None)
        assert SAVE_PLAN not in scene.seen()["methods"]
        await pilot.press("ctrl+d")
        await question_up(pilot, app, WithoutScreen)
        await pilot.press("y")
        await settle(pilot, lambda: "Not in this draft" in under_title(form))
        await settle(pilot, lambda: form.saving is None)
        assert {15, 21} <= held(scene).keys()
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+d")
        await settle(
            pilot,
            lambda: form.saving is None and len(scene.params(SAVE)) == 2,
        )
        assert app.screen is form
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot,
            lambda: 22 in [e["uid"] for e in app.screen.listing["messages"]],
        )
        form = await draft_open(pilot, app, 22)
        assert "Not in this draft: 1 file (quote.pdf)" in under_title(form)
        review = await reviewing(pilot, app)
        shown = " ".join(words(review, "review-rows").split())
        assert "Not in this message: 1 file (quote.pdf)" in shown
        await pilot.press("y")
        await over(pilot, app)
        # The file is in one copy alone, and it is that of the start.
        assert "is still in Drafts. Don't send that one." in flat(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("what", "says"),
    [
        (
            {
                "attachments": [
                    {"name": f"{n}.pdf", "content_type": "a/b", "size": 1}
                    for n in "abc"
                ]
            },
            "3 files (a.pdf, b.pdf and 1 more)",
        ),
        ({"unreadable": [{"field": "to", "text": "bo@"}]}, "can't be read"),
        ({"characters": True}, "character"),
        ({"headers": ["X-Mailer"]}, ""),
    ],
)
async def test_what_a_draft_can_lose(scene, what, says):
    """DR33. Break: name every file, or a header nobody wrote."""
    drafting(scene, drafts=[{**PLAIN, "lost": lost(**what)}])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        said = under_title(form)

        if says:
            assert says in said

        else:
            assert said == ""


# ----------------------------------------------------------------------------
async def test_a_files_name_is_drawn_safe(scene):
    """DR33's end. Break: print the name as it came."""
    odd = {"name": "[red]a\x1b[31m\u202eb.pdf", "content_type": "", "size": 1}
    drafting(scene, drafts=[{**PLAIN, "lost": lost(attachments=[odd])}])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        shown = drawn(app)
        assert "[red]a" in shown
        assert "\x1b[31m" not in shown and "\u202e" not in shown


# ----------------------------------------------------------------------------
async def test_a_message_not_marked_as_a_draft(scene):
    """DR34."""
    drafting(scene, drafts=DRAFTS)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 17)
        assert "This message is not marked as a draft." in under_title(form)
        review = await reviewing(pilot, app)
        shown = " ".join(words(review, "review-rows").split())
        assert "it may be a message you received" in shown
        assert "Will stay in Drafts" in shown


# ----------------------------------------------------------------------------
async def test_the_answered_message_gone_before_the_first_save(scene):
    """Not in the design: a first save of a reply whose original is gone.
    Break: refuse every save after it too, and lose the text."""
    drafting(
        scene,
        failures={SAVE_PLAN: [{**failure("no_such_message"), "until": 1}]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")
        await pilot.press("ctrl+d")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        assert "The message you are answering is gone. Ctrl+D saves" in flat(
            app
        )
        await settle(pilot, lambda: app.screen.rest.over, tries=400)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await saved(pilot, app)

    params = scene.params(SAVE_PLAN)[1]
    assert not {"answers", "folder", "uidvalidity"} & params.keys()
    assert params["to"] and params["subject"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("uid", [None, 13])
async def test_two_keys_together_save_once(scene, uid):
    """Ctrl+D twice before the first one's save starts, as from a held key.
    Break: let only the save itself say that one is under way."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if uid is None:
            form = await written(pilot, app)

        else:
            form = await draft_open(pilot, app, uid)
            await type_more(pilot, app, "x")

        type_fast(app, "ctrl+d", "ctrl+d", "ctrl+d")
        await settle(pilot, lambda: SAVE in scene.seen()["methods"])
        await settle(pilot, lambda: form.saving is None)
        # Another whole save, behind which any second one would have come.
        await type_more(pilot, app, "z")
        await saved(pilot, app)
        assert "gone" not in under_title(form)

    assert len(scene.params(SAVE)) == 2
    assert [each for each in held(scene) if each > 20] == [22]
    assert (13 in held(scene)) is (uid is None)


# ----------------------------------------------------------------------------
async def test_a_review_asked_for_with_the_save(scene):
    """Ctrl+D and Ctrl+S together, then ``y``. Break: review the message as
    one never saved, whose draft then stays without a word."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        type_fast(app, "ctrl+d", "ctrl+s")
        await settle(pilot, lambda: SAVE in scene.seen()["methods"])
        await settle(pilot, lambda: form.saving is None)
        assert app.screen is form
        await reviewing(pilot, app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"

    methods = scene.seen()["methods"]
    assert "mail.send.execute" not in methods
    assert not [each for each in held(scene) if each > 20]


# ----------------------------------------------------------------------------
async def test_escape_with_the_save_asks_nothing(scene):
    """Ctrl+D and Escape together. Break: open the keep question, which
    would go on saying that nothing is kept after the save has worked."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        type_fast(app, "ctrl+d", "escape")
        await settle(pilot, lambda: form.note_words != "")
        await settle(pilot, lambda: form.saving is None)
        assert app.screen is form
        assert form.written == "Hello Ann"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["ctrl+d", "s"])
async def test_a_reply_whose_original_is_gone(scene, by):
    """DR97. Break: save it as an answer to nothing without a word, or go on
    refusing it."""
    drafting(
        scene,
        failures={SAVE_PLAN: [{**failure("no_such_message"), "until": 1}]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")
        subject = value(form, "subject") if form.query("#subject") else ""

        async def save() -> None:
            if by == "s":
                await pilot.press("escape")
                await question_up(pilot, app, KeepScreen)

            await pilot.press(by)

        await save()
        await awake(pilot, app, ErrorScreen)
        assert "Ctrl+D saves your reply as a draft" in flat(app)
        assert SAVE not in scene.seen()["methods"]
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        gone = "The message you are answering is gone. Ctrl+D saves your reply"
        assert flat(app).count(gone) == 1
        await settle(pilot, lambda: form.saving is None)

        if by == "s":
            await save()
            await reach(pilot, app, MailScreen)

        else:
            await saved(pilot, app)
            assert (
                "This answers no message: the one you were answering is gone."
                in under_title(form)
            )
            assert gone not in flat(app)
            assert title_row(form).startswith("Reply to")
            await reviewing(pilot, app)
            shown = " ".join(words(app.screen, "review-rows").split())
            assert "No message: the one you were answering is gone" in shown
            assert "!" not in shown.partition("Answered")[2][:60]
            await pilot.press("y")
            await over(pilot, app)
            assert SEND in scene.seen()["methods"]
            # There is no message to go back to.
            await settle(
                pilot,
                lambda: app.screen.prompt_words == "Enter goes back to Mail.",
            )
            await pilot.press("enter")
            await reach(pilot, app, MailScreen)

    params = scene.params(SAVE_PLAN)[1]
    assert not {"answers", "folder", "uidvalidity"} & params.keys()
    assert params["to"] and params["subject"] and params["text"]
    assert not subject or params["subject"] == subject


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("old", [False, True])
async def test_an_original_found_gone_by_the_review(scene, old):
    """DR98. Break: plan the reply again, or name Ctrl+D where mailctl can't
    save."""
    plan = "mail.reply.plan"
    drafting(
        scene,
        refuse=plan,
        refusal_code="no_such_message",
        refusal_message="no message there",
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        form.query_one(ReplyText).insert("Keep me")
        await pilot.pause()

        if old:
            app.old_drafts = True

        await pilot.press("ctrl+s")
        await awake(pilot, app, ErrorScreen)
        assert ("Ctrl+D saves your reply" in flat(app)) is not old
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert ("Ctrl+D saves your reply" in flat(app)) is not old
        await pilot.press("ctrl+s")
        await pilot.pause()

        if not old:
            assert form.note_words == (
                "Ctrl+S: the original is gone. Ctrl+D first, then send."
            )

        assert len(scene.params(plan)) == 1
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        assert ("and quit s" in flat(app)) is not old

        if old:
            await pilot.press("d")
            await ends(pilot, app)

        else:
            await pilot.press("escape")
            await settle(pilot, lambda: app.screen is form)
            await saved(pilot, app)

    if old:
        assert "Keep me" in app.last_words

    else:
        assert len(scene.params(SAVE)) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["save", "send", "delete"])
async def test_a_plan_for_another_folder_does_nothing(scene, by):
    """DR101. Break: carry out a plan whose number is another message's."""
    drafting(scene)
    app: Any = scene.app()
    other = {"folder": "Old drafts"}

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        change(
            scene,
            draft_shown=other,
            draft_save_plan=other,
            draft_send_plan=other,
        )

        if by == "save":
            await type_more(pilot, app, "x")
            await pilot.press("ctrl+d")

        elif by == "send":
            await pilot.press("ctrl+s")

        else:
            await app.run_action("screen.delete_draft")

        await settle(
            pilot,
            lambda: "The numbers in Drafts changed" in under_title(form),
        )
        await settle(pilot, lambda: "plan.discard" in scene.seen()["methods"])

    assert not {SAVE, SEND, DISCARD} & set(scene.seen()["methods"])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(80, 24), (60, 20), (40, 15)])
async def test_a_long_title_leaves_room_for_the_state(scene, size):
    """DR103. Break: let the title push the time off the row."""
    sender = {"name": "Annabel " * 7 + "Buyer", "address": ANN["address"]}
    drafting(scene, reply=start(author=[sender]))
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await form_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")
        await saved(pilot, app)
        form.query_one("#reply-title").scroll_visible(animate=False)
        await settle(pilot, lambda: "Saved as a draft at" in drawn(app))
        row = next(
            each
            for each in drawn(app).splitlines()
            if "Saved as a draft at" in each
        )
        assert re.search(r"…  Saved as a draft at \d\d:\d\d", row), row


# ----------------------------------------------------------------------------
async def test_a_small_form_opens_at_its_top(scene):
    """DR104. Break: scroll to the text, past what the draft can lose."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=(40, 15)) as pilot:
        form = await draft_open(pilot, app, 15)
        await pilot.pause()
        assert "This draft holds" in flat(app)
        await pilot.press("Z")
        await settle(pilot, lambda: "Z" in form.written)
        await settle(pilot, lambda: "Hello Ann" in flat(app))


# ----------------------------------------------------------------------------
async def test_the_focus_stays_with_somebody_typing(scene):
    """``draft_characters`` while the user has gone on. Break: move the
    focus under them."""
    drafting(
        scene,
        hold=SAVE_PLAN,
        failures={SAVE_PLAN: [failure("draft_characters", part="subject")]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: scene.seen().get("held") == SAVE_PLAN)
        await pilot.press("a")
        scene.release()
        await settle(pilot, lambda: "the subject" in form.note_words)
        await settle(pilot, lambda: form.saving is None)
        await pilot.press("b")
        assert form.written == "Hello Annab"


# ----------------------------------------------------------------------------
async def test_too_old_is_not_remembered_of_the_next_mailctl(scene):
    """5.11. Break: keep it over Ctrl+R, which may start a newer one."""
    drafting(scene, failures={SAVE_PLAN: [{"code": -32601, "message": "no"}]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await pilot.press("ctrl+d")
        await awake(pilot, app, ErrorScreen)
        assert "too old to save drafts" in flat(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        assert "and quit s" not in flat(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        change(scene, failures={})
        app.client._process.kill()
        await awake(pilot, app, StoppedScreen)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is form and app.started)
        await saved(pilot, app)


# ----------------------------------------------------------------------------
async def test_an_address_left_out_is_named_to_the_end(scene):
    """DR69 with an address that can't be read. Break: remember files
    alone."""
    bad = {"unreadable": [{"field": "to", "text": "bo@"}]}
    drafting(scene, drafts=[{**PLAIN, "lost": lost(**bad)}])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+d")
        await awake(pilot, app, WithoutScreen)
        assert "To write to that address, type it on the form." in flat(app)
        await pilot.press("y")
        await settle(pilot, lambda: SAVE in scene.seen()["methods"])
        await settle(pilot, lambda: form.saving is None)
        assert "Not in this draft: an address" in under_title(form)
        await type_more(pilot, app, "y")
        await saved(pilot, app)
        assert "Not in this draft: an address" in under_title(form)
        review = await reviewing(pilot, app)
        assert "Not in this message: an address" in " ".join(
            words(review, "review-rows").split()
        )


# ----------------------------------------------------------------------------
def test_the_cautions_stand_in_order():
    """7.4. Break: put what is still in the folder before what takes a
    capital Y."""
    memory = Memory(sent="14:10", gone="gone")
    memory.left_out = [LeftOut(("a file",), key=None)]
    memory.copies = [
        Copy(("Drafts", 900, 13), "", True),
        Copy(None, sure=False),
    ]
    starts = (
        "This draft was sent already",
        "An earlier copy of this draft was gone",
        "Not in this message: a file.",
        "The earlier draft is still in",
        "A copy of this may be in",
    )
    lines = memory.review_lines("Drafts")
    assert len(lines) == len(starts)

    for line, begins in zip(lines, starts, strict=True):
        assert line.startswith(begins)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("known", [1, 2, 3])
def test_the_earlier_drafts_are_counted(known):
    """7.4, caution 16. Break: count one that only may be there."""
    copies = [Copy(("Drafts", 900, 13 + each)) for each in range(known)]
    memory = Memory(copies=[*copies, Copy(None, sure=False)])
    lines = [
        "The earlier draft is still in Drafts. Don't send that one."
        if known == 1
        else f"{known} earlier drafts are still in Drafts. Don't send those.",
        "A copy of this may be in Drafts. Don't send that one.",
    ]
    assert memory.review_lines("Drafts") == lines
    assert memory.outcome_lines("Drafts") == lines


# ----------------------------------------------------------------------------
def test_the_outcome_names_the_copy_with_the_file():
    """5.6. Break: warn of copies alone, where all that is known is which
    draft has what was left out."""
    left = ("1 file (quote.pdf)",)
    known = Memory(left_out=[LeftOut(left, ("Drafts", 900, 15))])
    assert known.outcome_lines("Drafts") == [
        "The earlier draft is still in Drafts. Don't send that one."
    ]
    assert Memory(left_out=[LeftOut(left, None)]).outcome_lines("Drafts") == []
