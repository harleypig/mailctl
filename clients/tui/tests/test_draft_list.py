"""Drafts in Mail: found, opened, deleted, and what an older mailctl leaves
of them (#544 - drafts in the TUI). DR numbers are those of
``design/drafts.md`` section 8."""

from typing import Any

import pytest
from conftest import CAPABILITIES, reach, settle
from draft_support import (
    DISCARD,
    DISCARD_PLAN,
    DRAFTS,
    ORIGINAL,
    PLAIN,
    SAVE_PLAN,
    SEARCH,
    SEND_PLAN,
    SHOW,
    calls,
    draft_open,
    drafting,
    failure,
    held,
    listed,
    on_row,
    saved,
    type_more,
    under_title,
)
from mailctl_tui import tips
from mailctl_tui.draftask import DeleteDraftScreen
from mailctl_tui.draftform import DraftScreen
from mailctl_tui.folders import FolderNameScreen
from mailctl_tui.frame import MenuList, MenuScreen
from mailctl_tui.newmessage import MessageScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import DeleteScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ANOTHER, ReplyScreen
from mailctl_tui.replysend import ReviewScreen
from mailctl_tui.screens import MailScreen
from message_support import message_open
from reply_support import (
    drawn,
    over,
    question_up,
    start,
    value,
    words,
)
from textual.widgets import DataTable, Select

SIZE = (80, 24)
REPLIES = ("Reply...", "Reply to all...")


# ----------------------------------------------------------------------------
def highlighted(screen: MailScreen) -> int | None:
    key = screen.highlighted_key()

    return key[2] if key is not None else None


# ----------------------------------------------------------------------------
async def menu(pilot, app) -> list[str]:
    """What the Message menu lists, whole on the screen."""
    await pilot.press("f10")
    await reach(pilot, app, MenuScreen)
    # As it opened: a message read since then adds to a menu opened later.
    entries = app.screen.query_one(MenuList).entries
    found = [each.command.description for each in entries]
    await settle(pilot, lambda: all(each in drawn(app) for each in found))
    await pilot.press("escape")
    await reach(pilot, app, MailScreen)

    return found


# ----------------------------------------------------------------------------
async def test_the_folder_offers_its_own_commands(scene):
    """DR1, DR3 and DR5. Break: offer ``e`` in every folder, or the replies
    on a draft."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        found = await menu(pilot, app)
        assert "Edit draft..." in found
        assert "Delete this draft for good..." in found
        assert not set(REPLIES) & set(found)
        assert tips.DRAFTS in screen.tip_states()
        assert tips.EDIT in tips.LISTS["mail-list"]

        for key in ("r", "R"):
            await pilot.press(key)
            await pilot.pause()
            assert app.screen is screen
            assert screen.note_words == (
                f"{key}: this is a draft. e opens it to go on writing."
            )

        await on_row(pilot, app, 17)
        assert set(REPLIES) <= set(await menu(pilot, app))
        await pilot.press("r")
        await reach(pilot, app, ReplyScreen)
        await settle(pilot, lambda: app.screen.filled)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        screen.search({"folder": "INBOX"})
        await settle(pilot, lambda: screen.listing.get("folder") != "Drafts")
        found = await menu(pilot, app)
        assert "Edit draft..." not in found
        assert "Delete for good..." in found
        await pilot.press("e")
        await pilot.pause()
        assert app.screen is screen
        assert screen.note_words == (
            "e: only a message in the drafts folder can be edited."
        )

        screen.query_one("#tree").focus()
        await pilot.press("down", "e")
        await reach(pilot, app, FolderNameScreen)

    assert not calls(scene, SHOW)


# ----------------------------------------------------------------------------
async def test_nothing_of_it_where_mail_cant_be_sent(scene):
    """DR1's end and DR87. Break: probe before asking for ``send``."""
    drafting(scene, capabilities={**CAPABILITIES, "send": False})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        found = await menu(pilot, app)
        assert "Edit draft..." not in found
        assert "Delete for good..." in found
        await pilot.press("e", "ctrl+d")
        await pilot.pause()
        assert app.screen is screen

    assert not [each for each in scene.seen()["methods"] if "draft" in each]


# ----------------------------------------------------------------------------
async def test_no_probe_until_the_folder_is_listed(scene):
    """DR87. Break: probe as the TUI starts."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)

    assert SHOW not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["refused", -32603])
async def test_the_probe_is_silent(scene, code):
    """DR87. Break: show what it was refused for."""
    drafting(
        scene, failures={SHOW: [{"code": code, "message": "it was refused"}]}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        await settle(pilot, lambda: SHOW in scene.seen()["methods"])
        await pilot.pause(0.1)
        assert app.screen is screen
        assert "refused" not in screen.note_words
        assert not app.old_drafts
        assert "Edit draft..." in await menu(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_list_marks_drafts(scene):
    """DR4. Break: look at the unread mark first."""
    flagged = {
        **PLAIN,
        "uid": 18,
        "flags": ["\\Draft", "\\Flagged"],
    }
    drafting(scene, drafts=[*DRAFTS, flagged])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        table = screen.query_one("#messages", DataTable)
        marks = [str(table.get_row_at(row)[0]) for row in range(6)]
        assert [each.strip() for each in marks] == [
            "d",
            "d",
            "d",
            "d",
            "r",
            "df",
        ]


# ----------------------------------------------------------------------------
async def test_an_empty_folder_says_what_it_is_for(scene):
    """DR6."""
    drafting(scene, drafts=[])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app, None)
        await pilot.pause()
        shown = " ".join(drawn(app).replace("│", " ").split())
        assert "No drafts. A message you are writing can be" in shown


# ----------------------------------------------------------------------------
async def test_a_draft_opens_as_it_was_saved(scene):
    """DR25 and DR27. Break: send a field that was not changed, or leave
    the Answers row out."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 14)
        assert words(form, "reply-title") == "Draft"
        assert "ann@shop.example" in value(form, "to")
        assert value(form, "cc") == ""
        assert value(form, "subject") == "Quote for 40 units"
        assert form.written == "Hello Ann"
        assert form.query_one("#from", Select).value == "you@example.org"
        answers = " ".join(words(form, "draft-answers").split())
        assert "A message in INBOX.Lists. It will be marked" in answers
        assert "bo@shop.example" in words(form, "draft-bcc")
        assert "(can't be changed here)" in words(form, "draft-bcc")
        assert "X-Order: 40 units" in words(form, "draft-headers")
        assert "(can't be changed here)" in words(form, "draft-headers")
        assert form.prompt_words == "Ctrl+D saves this as a draft."
        seen = set()

        for _ in range(9):
            seen.add(form.focused.id)
            await pilot.press("tab")

        assert not seen & {"draft-bcc", "draft-headers", "draft-answers"}
        assert {"from", "to", "cc", "subject", "text", "save"} <= seen
        await type_more(pilot, app, "x")
        await saved(pilot, app)
        assert form.written == "Hello Annx"

    assert len(calls(scene, SHOW)) == 1
    assert not [e for e in scene.seen()["methods"] if "mail.mark" in e]
    assert scene.params(SAVE_PLAN) == [
        {"replaces": 14, "uidvalidity": 900, "text": "Hello Annx"}
    ]
    kept = held(scene)
    assert 14 not in kept
    assert kept[21]["answers"] == ORIGINAL
    assert kept[21]["bcc"] and kept[21]["headers"]


# ----------------------------------------------------------------------------
async def test_the_wait_takes_no_key(scene):
    """DR26. Break: mount the fields before the draft is there."""
    drafting(scene, hold=SHOW, hold_with="uid")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await pilot.press("e")
        await reach(pilot, app, DraftScreen)
        await settle(pilot, lambda: scene.seen().get("held") == SHOW)
        assert "Opening the draft ..." in drawn(app)
        await pilot.press("d", "D", "m")
        await pilot.pause()
        assert isinstance(app.screen, DraftScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

    assert DISCARD_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("reply_to", ["<41@shop.example>", None])
async def test_what_a_draft_answers_may_be_gone(scene, reply_to):
    """DR28."""
    drafting(scene, draft_shown={"answers": None, "in_reply_to": reply_to})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        said = " ".join(words(form, "draft-answers").split())
        assert ("The message can't be found" in said) is bool(reply_to)
        assert bool(said) is bool(reply_to)


# ----------------------------------------------------------------------------
async def test_a_draft_from_nobody(scene):
    """DR29."""
    drafting(scene, draft_shown={"from": None})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        assert not form.sender
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.screen is form
        assert "address" in form.note_words

    assert SEND_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_a_draft_from_another_address(scene):
    """DR29's end. Break: send ``from`` whatever it was."""
    drafting(
        scene,
        draft_shown={"from": {"name": "Me", "address": "me@example.net"}},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app)
        assert form.query_one("#from", Select).value == ANOTHER
        assert value(form, "from-other") == "me@example.net"
        await type_more(pilot, app, "x")
        await saved(pilot, app)

    assert scene.params(SAVE_PLAN)[0].keys() == {
        "replaces",
        "uidvalidity",
        "text",
    }


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "code", ["no_such_message", "uidvalidity_changed", "draft_too_deep"]
)
async def test_a_draft_that_wont_open(scene, code):
    """DR30. Break: leave an empty form up."""
    drafting(scene, failures={SHOW: [{**failure(code, "no luck"), "from": 2}]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await settle(pilot, lambda: SHOW in scene.seen()["methods"])
        await pilot.press("e")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        assert "no luck" in drawn(app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def test_a_draft_from_another_folder(scene):
    """DR30's end. Break: open whatever came."""
    drafting(scene, draft_shown={"folder": "INBOX.Drafts"})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await pilot.press("e")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        shown = " ".join(drawn(app).replace("│", " ").split())
        assert "'INBOX.Drafts'" in shown and "'Drafts'" in shown


# ----------------------------------------------------------------------------
async def test_deleting_one_for_good(scene):
    """DR49. Break: let Enter or ``y`` answer."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        await pilot.press("D")
        asks = await question_up(pilot, app, DeleteDraftScreen)
        assert "Close" in str(app.focused.label)
        await pilot.press("y")
        await pilot.pause()
        assert app.screen is asks
        assert "a capital Y deletes" in " ".join(drawn(app).split())
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        assert DISCARD not in scene.seen()["methods"]
        await settle(pilot, lambda: not screen.busy)

        for uid, says in ((17, "not marked as a draft"), (15, "quote.pdf")):
            await on_row(pilot, app, uid)
            await pilot.press("D")
            await question_up(pilot, app, DeleteDraftScreen)
            await pilot.pause()
            shown = " ".join(drawn(app).replace("│", " ").split())
            assert says in shown
            await pilot.press("escape")
            await reach(pilot, app, MailScreen)
            await settle(pilot, lambda: not screen.busy)

        await on_row(pilot, app, 13)
        await pilot.press("D")
        await question_up(pilot, app, DeleteDraftScreen)
        await pilot.press("Y")
        await settle(
            pilot,
            lambda: 13 not in [e["uid"] for e in screen.listing["messages"]],
        )
        assert screen.note_words == "The draft was deleted."

    assert len(scene.params(DISCARD)) == 1
    assert 13 not in held(scene)
    assert not [e for e in scene.seen()["methods"] if "mail.delete" in e]


# ----------------------------------------------------------------------------
async def test_a_key_on_the_draft_just_saved_acts_at_once(scene):
    """DR63, and step 8 of the note. The list read again puts the highlight
    on the draft the user has just left. Break: hold the key back, as on a
    message the user may not have looked at (#591 - a moved highlight)."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app, 15)
        form = await message_open(pilot, app)
        await pilot.press(
            *"ann@shop.example", "tab", "tab", *"Second", "tab", *"words"
        )
        await saved(pilot, app)
        uid = form.stored.key[2]
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot,
            lambda: (
                screen.highlighted_key() == form.stored.key
                and screen.message.get("uid") == uid
                and not screen.busy
            ),
        )
        await pilot.press("D")
        await question_up(pilot, app, DeleteDraftScreen)
        assert "Second" in drawn(app)


# ----------------------------------------------------------------------------
async def test_a_server_that_cant_delete_one(scene):
    """DR50."""
    drafting(
        scene,
        failures={DISCARD_PLAN: [failure("remove_unsupported", "no luck")]},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await pilot.press("D")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        shown = " ".join(drawn(app).replace("│", " ").split())
        assert "Delete in the list moves the draft to the trash" in shown
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        form = await draft_open(pilot, app)
        form.action_delete_draft()
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await reach(pilot, app, DraftScreen)

    assert DISCARD not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_the_other_deletes_are_as_built(scene):
    """DR51."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        await pilot.press("delete")
        await settle(
            pilot, lambda: "mail.delete.plan" in scene.seen()["methods"]
        )
        await settle(
            pilot, lambda: "mail.delete.execute" in scene.seen()["methods"]
        )
        await settle(pilot, lambda: not screen.busy)
        screen.search({"folder": "INBOX"})
        await settle(pilot, lambda: screen.listing.get("folder") != "Drafts")
        await settle(
            pilot,
            lambda: screen.message.get("uid") == 41 and not screen.busy,
        )
        screen.query_one("#messages").focus()
        await pilot.press("D")
        await settle(pilot, lambda: len(scene.params("mail.delete.plan")) == 2)

    assert DISCARD_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_an_older_mailctl(scene):
    """DR79. Break: go on asking, or offer what it does not know."""
    old = [{"code": -32601, "message": "no method"}]
    drafting(
        scene,
        failures=dict.fromkeys(
            (SHOW, SAVE_PLAN, DISCARD_PLAN, SEND_PLAN), old
        ),
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        await settle(pilot, lambda: app.old_drafts is True)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: len(scene.params(SEARCH)) >= 3)
        await on_row(pilot, app, 13)
        assert scene.params(SHOW) == [{}]
        found = await menu(pilot, app)
        assert "Edit draft..." not in found
        assert set(REPLIES) <= set(found)
        await pilot.press("e")
        await pilot.pause()
        assert screen.note_words == (
            "e: this mailctl is too old to open drafts."
        )
        await pilot.press("D")
        await reach(pilot, app, DeleteScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: not screen.busy)
        form = await message_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert form.note_words == (
            "Ctrl+D: this mailctl is too old to save drafts."
        )

    assert DISCARD_PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_d_before_the_probe_is_answered(scene):
    """DR79's end. Break: say that mailctl is too old."""
    old = [{"code": -32601, "message": "no method"}]
    drafting(
        scene,
        hold=SHOW,
        hold_deaf=True,
        failures={SHOW: old, DISCARD_PLAN: old},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app, None)
        await settle(pilot, lambda: scene.seen().get("held") == SHOW)
        screen.query_one("#messages").focus()
        await pilot.press("D")
        scene.release()
        await reach(pilot, app, DeleteScreen)
        assert "too old" not in screen.note_words


# ----------------------------------------------------------------------------
async def test_the_list_after_the_form(scene):
    """DR63. Break: read it whatever happened, or leave the highlight on
    the row's old number."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        before = len(scene.params(SEARCH))
        await draft_open(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.1)
        assert len(scene.params(SEARCH)) == before

        await draft_open(pilot, app)
        await type_more(pilot, app)
        await saved(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: highlighted(screen) == 21)
        assert len(scene.params(SEARCH)) == before + 1

        await pilot.press("e")
        await reach(pilot, app, DraftScreen)
        await settle(pilot, lambda: app.screen.filled)
        app.screen.query_one(ReplyText).focus()
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot,
            lambda: 21 not in [e["uid"] for e in screen.listing["messages"]],
        )
        assert len(scene.params(SEARCH)) == before + 2

        screen.search({"folder": "INBOX"})
        await settle(pilot, lambda: screen.listing.get("folder") != "Drafts")
        count = len(scene.params(SEARCH))
        form = await message_open(pilot, app)
        form.query_one(ReplyText).insert("Hello")
        await saved(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.1)
        assert len(scene.params(SEARCH)) == count


# ----------------------------------------------------------------------------
async def test_an_earlier_copy_deleted_in_mail(scene):
    """DR82. Break: leave the copy counted once ``D`` took it."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await draft_open(pilot, app, 16)
        await type_more(pilot, app)
        await saved(pilot, app)
        assert "The draft that has it was left" in under_title(form)
        await pilot.press("escape")
        screen = app.mail_screen()
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: highlighted(screen) == 21)
        await on_row(pilot, app, 16)
        await pilot.press("D")
        await question_up(pilot, app, DeleteDraftScreen)
        await pilot.press("Y")
        await settle(
            pilot,
            lambda: 16 not in [e["uid"] for e in screen.listing["messages"]],
        )
        form = await draft_open(pilot, app, 21)
        said = under_title(form)
        assert "Not in this draft: formatting" in said
        assert "The draft that has it" not in said
        assert "earlier cop" not in said


# ----------------------------------------------------------------------------
async def test_a_reply_and_a_message_list_the_save(scene):
    """DR2. Break: list the delete before anything is stored."""
    drafting(scene, reply=start())
    app: Any = scene.app()

    async def listed_there() -> list[str]:
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        found = [each.command.description for each in app.screen.entries()]
        await pilot.press("escape")

        return found

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        found = await listed_there()
        assert "Save as a draft" in found
        assert "Delete this draft..." not in found
        await reach(pilot, app, MessageScreen)
        app.screen.query_one(ReplyText).insert("Hello")
        await saved(pilot, app)
        found = await listed_there()
        assert found[-1] == "Delete this draft..."
