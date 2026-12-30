"""Sending a stored draft: the review, what became of the draft, and what
warns of a second send (#544 - drafts in the TUI). DR numbers are those of
``design/drafts.md`` section 8."""

from typing import Any

import pytest
from conftest import digest, reach, settle
from draft_support import (
    DISCARD_PLAN,
    PLAIN,
    SAVE_PLAN,
    SEND,
    SEND_PLAN,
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
from mailctl_tui.draftask import SentAlreadyScreen
from mailctl_tui.drafts import LeftOut
from mailctl_tui.frame import KeyMapScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from reply_support import over, title, words
from test_message_leaving import ends
from test_reply_send import MAYBE, NOT_SENT, failed

SIZE = (80, 24)
SMALL = (60, 20)
SECRET = "correct horse"


# ----------------------------------------------------------------------------
def rows(app) -> str:
    return " ".join(words(app.screen, "review-rows").split())


# ----------------------------------------------------------------------------
def part(removed, reason, notice="") -> dict:
    """An execute's result with ``draft`` as given, in the stub's form."""
    return {
        "result": {
            "draft": {
                "removed": removed,
                "reason": reason,
                "notice": notice or None,
            }
        }
    }


# ----------------------------------------------------------------------------
async def test_a_draft_is_sent_as_it_is_stored(scene):
    """DR35. Break: send the form's fields by ``mail.send``, which leaves
    the draft there."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        assert "Will be removed from Drafts" in rows(app)
        assert "Send message y" in flat(app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        assert "Removed from Drafts" in rows(app)
        assert "!" not in rows(app)

    methods = scene.seen()["methods"]
    assert SAVE_PLAN not in methods
    assert scene.params(SEND_PLAN) == [{"uid": 13, "uidvalidity": 900}]
    assert len(scene.params(SEND)) == 1
    assert not [each for each in methods if each.startswith("mail.send")]
    assert 13 not in held(scene)


# ----------------------------------------------------------------------------
async def test_a_changed_draft_is_saved_first(scene):
    """DR36. Break: plan the stored one, without the last words."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await type_more(pilot, app, "xyz")
        await reviewing(pilot, app)
        assert "Hello Annxyz" in flat(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert "Saved as a draft" in words(form, "reply-title")

    assert scene.params(SEND_PLAN) == [{"uid": 21, "uidvalidity": 900}]


# ----------------------------------------------------------------------------
async def test_no_review_where_the_save_failed(scene):
    """DR36's end."""
    drafting(
        scene,
        failures={"mail.draft.save.execute": [failure("append_failed")]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        await pilot.press("ctrl+s")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Annx"

    assert SEND_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("stored", [False, True])
async def test_a_message_never_saved_is_sent_as_built(scene, stored):
    """DR37. Break: draw a Draft row for every message."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await written(pilot, app)

        if stored:
            await saved(pilot, app)

        await reviewing(pilot, app)
        assert ("from Drafts" in rows(app)) is stored
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        assert ("Removed from Drafts" in rows(app)) is stored

    methods = scene.seen()["methods"]
    assert (SEND in methods) is stored
    assert ("mail.send.execute" in methods) is not stored


# ----------------------------------------------------------------------------
async def test_a_draft_that_answers(scene):
    """DR38. Break: leave out who gets a blind copy."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app, 14)
        await reviewing(pilot, app)
        assert "Bcc bo@shop.example" in rows(app)
        assert "X-Order: 40 units" in rows(app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        assert "bo@shop.example" in rows(app)
        assert "Answered" in rows(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("bcc", [True, False])
async def test_who_it_goes_to(scene, bcc):
    """DR39. Break: ask for somebody in To."""
    people = [{"name": "", "address": "bo@shop.example"}] if bcc else []
    drafting(scene, drafts=[{**PLAIN, "to": [], "bcc": people}])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)

        if bcc:
            await reviewing(pilot, app)

        else:
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert form.note_words == "Ctrl+S: nobody is in To, Cc or Bcc."


# ----------------------------------------------------------------------------
REASONS = [
    ("holds_more", "It is sent as plain text."),
    ("not_marked_as_draft", "it may be a message you received."),
    ("no_copy_planned", "No copy of what is sent is kept"),
    ("remove_unsupported", "can't delete one message alone."),
    ("never_heard_of", "mailctl gave no reason this TUI knows."),
]


@pytest.mark.parametrize(("reason", "says"), REASONS)
async def test_a_draft_that_will_stay(scene, reason, says):
    """DR40. Break: leave a reason without words."""
    drafting(scene, draft_send_plan={"draft": {"reason": reason}})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        assert "Will stay in Drafts" in rows(app)
        assert says in rows(app)
        assert "Send anyway y" in flat(app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        assert "Still in Drafts" in rows(app)


# ----------------------------------------------------------------------------
async def test_an_address_that_is_the_drafts(scene):
    """DR41. Break: send the focus to the text."""
    drafting(
        scene,
        draft_shown={"from": {"name": "", "address": "me@example.net"}},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await reviewing(pilot, app)
        assert "This address is the draft's" in rows(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: form.focused.id in ("from", "from-other"))


# ----------------------------------------------------------------------------
LEFT = [
    (False, "no_copy_kept", "Sent; the draft is still there."),
    (False, "draft_not_removed", "Sent; the draft is still there."),
    (None, None, "Sent; the draft may still be there."),
    (False, "already_gone", ""),
]


@pytest.mark.parametrize(("removed", "reason", "line"), LEFT)
async def test_a_draft_left_after_a_send(scene, removed, reason, line):
    """DR42 and DR84. Break: open it again without a word."""
    drafting(
        scene,
        sends=[[part(removed, reason, "it is still in Drafts" * bool(line))]],
    )
    app: Any = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        shown = flat(app)
        assert "only copy" not in rows(app)

        if not line:
            assert "Was gone from Drafts already" in rows(app)
            assert "!" not in rows(app)

            return

        assert "Do not send it again." in shown
        assert "mailctl said: it is still in Drafts" in shown
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: line in flat(app))
        form = await draft_open(pilot, app)
        assert "This draft was sent at" in under_title(form)
        await reviewing(pilot, app)
        assert "This draft was sent already, at" in rows(app)
        await pilot.press("y")
        await pilot.pause()
        assert len(scene.params(SEND)) == 1
        await pilot.press("Y")
        await over(pilot, app)
        assert len(scene.params(SEND)) == 2


# ----------------------------------------------------------------------------
async def test_a_failure_after_it_went(scene):
    """DR43. Break: offer to send it again."""
    drafting(scene, sends=[[failed("append_failed", sent=True)]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        assert "Draft Not known" in rows(app)
        await pilot.press("y", "Y", "p")
        await pilot.pause()

    assert len(scene.params(SEND)) == 1


ALREADY = failure("draft_already_sent", sent_folder="INBOX.Sent", sent_uid=77)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("at", [SEND_PLAN, SEND])
async def test_a_draft_sent_already(scene, at):
    """DR44. Break: count it among the tries."""
    drafting(scene, failures={at: [ALREADY]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)

        if at == SEND_PLAN:
            await pilot.press("ctrl+s")

        else:
            await reviewing(pilot, app)
            await pilot.press("y")

        await reach(pilot, app, SentAlreadyScreen)
        await pilot.pause()
        shown = flat(app)
        assert "INBOX.Sent" in shown and "77" in shown
        await pilot.press("y", "Y")
        await pilot.pause()
        assert isinstance(app.screen, SentAlreadyScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Ann"
        assert "not sent" not in under_title(form)
        assert "may have been sent" not in under_title(form)


# ----------------------------------------------------------------------------
async def cover(pilot, app, by: str) -> None:
    """Something else in front of Mail's screen, as a user or an error
    would put it there."""
    if by == "filters":
        await pilot.press("2")
        await settle(pilot, lambda: app.current_mode == "filters")

    elif by == "popup":
        app.push_screen(ErrorScreen("Couldn't read the filters", "it failed"))
        await reach(pilot, app, ErrorScreen)

    else:
        await app.run_action("keys")
        await reach(pilot, app, KeyMapScreen)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["filters", "popup", "keys"])
async def test_sent_already_said_under_another_screen(scene, by):
    """DR44. Break: close the review only as the answer comes, which leaves
    it at "Sending", with no key that does anything but Ctrl+Q."""
    drafting(scene, hold=SEND, failures={SEND: [ALREADY]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        review = await reviewing(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == SEND)
        await cover(pilot, app, by)
        scene.release()
        await settle(pilot, lambda: app.sending is None)
        assert app.screen is not review
        await pilot.press("1" if by == "filters" else "escape")
        await reach(pilot, app, SentAlreadyScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: not review.is_attached)
        assert "not sent" not in under_title(form)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["popup", "keys"])
async def test_a_second_review_refused_under_another_screen(scene, by):
    """Break: close the outcome only as the refusal comes: it is never told,
    and the outcome stays as though ``p`` had done nothing."""
    drafting(scene, sends=[[NOT_SENT]], hold=SEND_PLAN, hold_from=2)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        review = await reviewing(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        change(scene, failures={SEND_PLAN: [ALREADY]})
        await pilot.press("p")
        await settle(pilot, lambda: scene.seen().get("held") == SEND_PLAN)
        await cover(pilot, app, by)
        scene.release()
        await settle(pilot, lambda: review.wait is None)
        await pilot.press("escape")
        await reach(pilot, app, SentAlreadyScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.tried is not None


# ----------------------------------------------------------------------------
async def test_a_first_review_refused_under_another_screen(scene):
    """Break: say nothing of "sent already" where its popup may not open."""
    drafting(scene, hold=SEND_PLAN, failures={SEND_PLAN: [ALREADY]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: scene.seen().get("held") == SEND_PLAN)
        assert form.why("delete_draft") == "the review is being prepared."
        await cover(pilot, app, "keys")
        scene.release()
        await settle(pilot, lambda: not form.planning)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await settle(
            pilot,
            lambda: form.note_words == "Not reviewed yet: press Ctrl+S again.",
        )


# ----------------------------------------------------------------------------
async def test_a_draft_that_may_have_gone(scene):
    """DR45. Break: remember the try by the form, or by the UID it had."""
    drafting(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        assert "saved as a draft in Drafts." in rows(app)
        await pilot.press("escape")
        await settle(pilot, lambda: hasattr(app.screen, "stored"))
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        form = await draft_open(pilot, app)
        assert "An earlier try, at" in under_title(form)
        await reviewing(pilot, app)
        assert "Send anyway Y" in flat(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await type_more(pilot, app, "x")
        await saved(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot,
            lambda: 21 in [e["uid"] for e in app.screen.listing["messages"]],
        )
        form = await draft_open(pilot, app, 21)
        assert "An earlier try, at" in under_title(form)
        await reviewing(pilot, app)
        await pilot.press("y")
        await pilot.pause()
        assert len(scene.params(SEND)) == 1


# ----------------------------------------------------------------------------
async def test_a_draft_not_sent(scene):
    """DR46."""
    drafting(scene, sends=[[NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Not sent"
        assert "only copy" not in rows(app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == "Hello Ann"
        assert "was not sent" in under_title(form)
        await type_more(pilot, app, "x")
        await saved(pilot, app)
        assert held(scene)[21]["body"] == "Hello Annx"


# ----------------------------------------------------------------------------
async def test_a_message_that_may_have_gone_then_saved(scene):
    """DR47. Break: start its tries anew with the draft."""
    drafting(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await written(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await saved(pilot, app)
        await reviewing(pilot, app)
        assert "may have" in rows(app)
        assert "Send anyway Y" in flat(app)
        await pilot.press("y")
        await pilot.pause()

    assert SEND not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_the_login_refused_once_it_went(scene):
    """DR48. Break: try the removal again by itself."""
    drafting(
        scene,
        sends=[["sent", "prompt"]],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        await settle(
            pilot, lambda: bool(app.screen.query("#password")), tries=400
        )
        await pilot.press("w", "r", "o", "n", "g", "enter")
        assert title(await over(pilot, app)) == "Message sent"
        assert "Still in Drafts" in rows(app)
        # The list, read once the outcome was left: a try would precede it.
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: len(scene.params("mail.search")) == 3)

    assert len(scene.params(SEND)) == 1
    assert DISCARD_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_formatting_is_sent_as_plain_text(scene):
    """DR32. Break: ask before saving, as for a file."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 16)
        await reviewing(pilot, app)
        assert "It is sent as plain text." in rows(app)
        assert SAVE_PLAN not in scene.seen()["methods"]
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await type_more(pilot, app, "x")
        await reviewing(pilot, app)
        assert "Not in this message: formatting." in rows(app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        assert "Don't send that one." in rows(app)

    assert 16 in held(scene) and 21 not in held(scene)


# ----------------------------------------------------------------------------
async def test_the_password_from_a_setting(scene):
    """DR86. Break: say that quitting prints it, where the draft has it."""
    refused = failure("auth_failed", "the login was refused")
    drafting(scene, failures={SEND: [refused]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app)
        await reviewing(pilot, app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Not sent"
        assert "prints" not in rows(app)
        assert "e on the draft opens it again" in rows(app)
        await pilot.press("ctrl+q")
        await pilot.pause()
        assert not isinstance(app.screen, QuitScreen)
        await ends(pilot, app)

    assert app.last_words.splitlines()[-1] == (
        "Your message is saved as a draft in Drafts."
    )
    assert "Hello Ann" not in app.last_words


# ----------------------------------------------------------------------------
async def test_every_line_at_once_leaves_room(scene):
    """DR60. Break: put a caution of the draft after the rows."""
    drafting(
        scene,
        drafts=[
            {
                **PLAIN,
                "marked_as_draft": False,
                "lost": lost(formatting=True),
                "bcc": [{"name": "", "address": "bo@shop.example"}],
            }
        ],
        draft_replaced={"removed": None, "reason": None},
    )
    app: Any = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        form = await draft_open(pilot, app)
        await type_more(pilot, app, "x")
        change(scene, drafts_gone=[13])
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: "no longer in Drafts" in under_title(form))
        await settle(pilot, lambda: form.saving is None)
        await pilot.press("ctrl+d")
        await settle(pilot, lambda: form.saving is None and form.in_store)
        await type_more(pilot, app, "y")
        change(scene, drafts_gone=[])
        await pilot.press("ctrl+d")
        await settle(
            pilot, lambda: "may still be in Drafts" in under_title(form)
        )
        await settle(pilot, lambda: form.saving is None)

        for name in ("text", "to", "subject"):
            form.query_one(f"#{name}").focus()
            await pilot.pause(0.05)
            region = form.focused.region
            assert region.height and region.bottom <= 20
            assert form.query_one(ReplyText).region.height >= 3

        for each in ("Review Ctrl+S", "Save Ctrl+D", "Cancel Esc"):
            assert each in flat(app)

        # Something left out as well, as a save without a file remembers it.
        form.memory.left_out.append(LeftOut(("1 file (a.pdf)",), None))
        await reviewing(pilot, app)
        shown = flat(app)
        assert "4 to check (!), 0 further down." in shown
        assert "Capital Y sends it." in shown
        assert "To ann@shop.example" in shown or "To Ann" in shown
        assert "Y" in shown.partition("Send anyway")[2]
