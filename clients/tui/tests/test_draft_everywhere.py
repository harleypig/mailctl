"""What holds on every screen drafts add: small terminals, no colour, no
provider's word, and the real API (#544 - drafts in the TUI). DR numbers are
those of ``design/drafts.md`` section 8."""

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import awake, reach, settle
from draft_support import (
    PLAIN,
    SAVE,
    draft_open,
    drafting,
    failure,
    flat,
    listed,
    lost,
    reviewing,
    type_more,
    under_title,
)
from mailctl_tui import draftask
from mailctl_tui.app import (
    BEING_SAVED,
    CANNOT_SAVE,
    MailctlApp,
    StoppedScreen,
)
from mailctl_tui.draftask import (
    DeleteDraftScreen,
    DeleteTooScreen,
    KeepScreen,
    SentAlreadyScreen,
    WithoutScreen,
)
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.scroll import ScrollPane
from message_support import ANN, fill_in, message_open
from reply_support import drawn, over, question_up, title, words
from test_wording import provider_words, words_on
from textual.command import CommandList, CommandPalette
from textual.widgets import Button, DataTable

SIZE = (80, 24)
DRAFT_CHILD = Path(__file__).with_name("draft_child.py")
PDF = {"name": "quote.pdf", "content_type": "application/pdf", "size": 9}
MANY = {
    **PDF,
    "name": "the-longest-name-anybody-gave-a-file-" * 6 + ".pdf",
}

# Every question, in each wording it has.
QUESTIONS = {
    "keep": lambda: KeepScreen(
        "Keep this message?",
        "What you wrote since you opened it is not saved.",
    ),
    "keep, tried": lambda: KeepScreen(
        "Keep this reply?",
        "This reply may have been sent. What is here may be the only record "
        "of it.",
    ),
    "keep, too old": lambda: KeepScreen(
        "Keep this message?", "What you wrote is not kept anywhere.", False
    ),
    "delete too": lambda: DeleteTooScreen("10:02", "Drafts"),
    "delete too, unmarked": lambda: DeleteTooScreen("", "Drafts", False),
    "delete": lambda: DeleteDraftScreen({**PLAIN, "folder": "Drafts"}),
    "without": lambda: WithoutScreen(lost(attachments=[PDF]), "Drafts"),
    "without, long": lambda: WithoutScreen(
        lost(attachments=[MANY, MANY, MANY]), "Drafts"
    ),
    "sent already": lambda: SentAlreadyScreen("INBOX.Sent", 77),
    "quit": lambda: QuitScreen("What you wrote is not kept anywhere."),
    "quit, saving": lambda: QuitScreen(BEING_SAVED, QuitScreen.SAVE),
    "quit, stopped": lambda: QuitScreen(CANNOT_SAVE, QuitScreen.STOPPED),
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", QUESTIONS)
async def test_each_question_is_whole_at_40_by_15(scene, name):
    """DR59. Break: lay the buttons side by side, or leave the words no
    pane to scroll in."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=(40, 15)) as pilot:
        await settle(pilot, lambda: app.started)
        popup = QUESTIONS[name]()
        app.push_screen(popup)
        await question_up(pilot, app, type(popup))
        await pilot.pause(0.1)
        shown = flat(app)

        for button in popup.query(Button):
            label = " ".join(str(button.label).split())
            assert label in shown, shown
            assert button.region.bottom <= 15 and button.region.right <= 40

        if name in ("without, long", "sent already"):
            pane = popup.query_one(ScrollPane)
            await pilot.press("pagedown")
            await pilot.pause()
            assert pane.scroll_y > 0

        else:
            for each in popup.query("Static"):
                said = " ".join(str(each.render()).split())
                assert said in shown, shown

        assert app.focused is popup.query(Button).first()


# ----------------------------------------------------------------------------
async def test_without_colour(scene, monkeypatch):
    """DR61. Break: tell a caution by its colour alone."""
    monkeypatch.setenv("NO_COLOR", "1")
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await listed(pilot, app)
        table = screen.query_one("#messages", DataTable)
        assert str(table.get_row_at(0)[0]).strip() == "d"
        form = await draft_open(pilot, app, 16)
        await type_more(pilot, app)
        assert "Changed since it was saved" in drawn(app)
        await saved_or_kept(pilot, form)
        assert "Saved as a draft at" in drawn(app)
        assert "! " in str(form.query_one("#reply-earlier").render())
        review = await reviewing(pilot, app)
        assert words(review, "review-rows").count("!") >= 1
        assert "Will be removed from Drafts" in flat(app)
        await pilot.press("y")
        await over(pilot, app)
        assert "Removed from Drafts" in flat(app)
        assert "Still in Drafts" not in flat(app)


# ----------------------------------------------------------------------------
async def saved_or_kept(pilot, form) -> None:
    """Ctrl+D, whatever became of the earlier copy."""
    await pilot.press("ctrl+d")
    await settle(
        pilot, lambda: form.saving is None and "saved" in form.note_words
    )


# ----------------------------------------------------------------------------
async def collect(scene) -> dict[str, list[str]]:
    """The words on each screen, question and popup of drafts."""
    seen: dict[str, list[str]] = {}
    drafting(scene, failures={SAVE: [{**failure("append_failed"), "from": 2}]})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        seen["list"] = [*words_on(app.screen), drawn(app)]

        for uid in (14, 15, 17):
            form = await draft_open(pilot, app, uid)
            seen[f"form {uid}"] = [*words_on(form), drawn(app)]
            await pilot.press("escape")
            await reach(pilot, app, MailScreen)

        form = await draft_open(pilot, app, 16)
        await type_more(pilot, app)
        await saved_or_kept(pilot, form)
        seen["saved"] = [*words_on(form), under_title(form)]
        await reviewing(pilot, app)
        seen["review"] = words_on(app.screen)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)
        await type_more(pilot, app)
        await pilot.press("ctrl+d")
        await reach(pilot, app, ErrorScreen)
        seen["failed"] = words_on(app.screen)
        await settle(pilot, lambda: app.screen.rest.over, tries=400)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)

        for name, make in QUESTIONS.items():
            popup = make()
            app.push_screen(popup)
            await reach(pilot, app, type(popup))
            await pilot.pause()
            seen[name] = words_on(popup)
            popup.dismiss(None)
            await settle(pilot, lambda: app.screen is form)

        app.client._process.kill()
        await awake(pilot, app, StoppedScreen)
        seen["stopped"] = words_on(app.screen)

    drafting(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await draft_open(pilot, app, 13)
        await reviewing(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        seen["outcome"] = words_on(app.screen)

    return seen


# ----------------------------------------------------------------------------
async def test_no_providers_word_is_shown(scene, monkeypatch):
    """DR62, and R22. Break: the second walk plants one."""
    seen = await collect(scene)
    wrong = {name: provider_words(texts) for name, texts in seen.items()}
    assert {name: each for name, each in wrong.items() if each} == {}

    monkeypatch.setattr(draftask, "UNMARKED", "As Roundcube has it.")
    seen = await collect(scene)
    assert provider_words(seen["delete too, unmarked"])


# ----------------------------------------------------------------------------
def test_the_readme_lists_every_key_of_a_draft():
    """Check 81 of ``design/reply.md``, for the keys of 5.13. Break: take a
    row out of its tables."""
    readme = Path(__file__).parents[1] / "README.md"
    text = readme.read_text(encoding="utf-8")
    form = text.partition("### The form of a new message or a reply")[2]
    folder = text.partition("### Mail, in the drafts folder")[2]

    assert "| `Ctrl+D` |" in form.partition("### ")[0]

    for key in ("e", "D", "Shift+Delete"):
        assert f"`{key}`" in folder.partition("### ")[0], key

    for popup, key in (
        ("Keep this message, Keep this reply", "s"),
        ("Keep this message, Keep this reply", "d"),
        ("Delete the draft too", "k"),
        ("Delete the draft too, Delete this draft", "Y"),
        ("Save without this", "y"),
        ("Quitting with something written", "s"),
        ("Quitting with something written", "d"),
    ):
        assert f"| {popup} | `{key}` |" in text, (popup, key)


# ----------------------------------------------------------------------------
async def test_a_draft_through_the_real_api(tmp_path):
    """DR65. The API is mailctl's own; its mailbox is held in memory."""
    state = tmp_path / "state.json"
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("MAILCTL_")
    }
    env |= {
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "DRAFT_CHILD_STATE": str(state),
        "MAILCTL_HOST": "mail.example.com",
        "MAILCTL_USER": "me@example.com",
        "MAILCTL_BACKUP_DIR": str(tmp_path / "backups"),
    }
    app: Any = MailctlApp([sys.executable, str(DRAFT_CHILD)], env=env)

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None, tries=400)
        assert app.drafts_folder() == "Drafts"
        form = await message_open(pilot, app)
        await fill_in(pilot, app, text="The first text")
        await saved_or_kept(pilot, form)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        screen = app.screen
        screen.search({"folder": "Drafts"})
        await settle(
            pilot, lambda: len(screen.listing.get("messages", [])) == 1
        )
        await settle(pilot, lambda: not screen.busy)
        table = screen.query_one("#messages", DataTable)
        assert str(table.get_row_at(0)[0]).strip() == "d"
        table.focus()
        await pilot.press("e")
        await settle(pilot, lambda: getattr(app.screen, "filled", False))
        form = app.screen
        assert form.written.rstrip("\n") == "The first text"
        assert ANN in form.value("to")
        await type_more(pilot, app, ", and more")
        await saved_or_kept(pilot, form)
        await reviewing(pilot, app)
        await pilot.press("y")
        outcome = await over(pilot, app)
        assert title(outcome) == "Message sent"
        assert "!" not in words(outcome, "review-rows")
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: app.screen.listing.get("messages") == [])
        await app.leave()

    held = json.loads(state.read_text(encoding="utf-8"))
    assert held["drafts"] == 0
    (message,) = held["sent"]
    assert message.count(", and more") == 1
    assert message.count("The first text") == 1


# ----------------------------------------------------------------------------
async def found_by(pilot, app, asked: str) -> str:
    """What the command palette shows for ``asked``."""
    await pilot.press("ctrl+p")
    await reach(pilot, app, CommandPalette)
    await pilot.press(*("space" if each == " " else each for each in asked))
    await settle(pilot, lambda: app.screen.query_one(CommandList).option_count)
    await pilot.pause()

    return flat(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("at", "asked", "named"),
    [
        ("form", "mail draft save", "Save as a draft"),
        ("form", "mail draft discard", "Delete this draft..."),
        ("form", "Delete this draft", "Delete this draft..."),
        ("list", "mail draft show", "Edit draft..."),
        ("list", "mail draft discard", "Delete this draft for good..."),
        ("old", "mail delete --discard", "Delete for good..."),
    ],
)
async def test_a_draft_in_the_palette(scene, at, asked, named):
    """DR99. Break: show the command another folder's delete runs."""
    drafting(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)

        if at == "form":
            await draft_open(pilot, app)
            # Ctrl+D has nothing to do, and is not listed, before that.
            await type_more(pilot, app, "x")

        elif at == "old":
            app.old_drafts = True

        shown = await found_by(pilot, app, asked)
        assert named in shown

        if at == "old":
            assert "mail delete --discard" in shown

        else:
            assert "--discard" not in shown.replace(asked, "")

        if asked == "Delete this draft":
            await pilot.press("enter")
            await question_up(pilot, app, DeleteDraftScreen)
