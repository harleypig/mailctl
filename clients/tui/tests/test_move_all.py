"""Moving every message listed, or every one that matches, to a folder
(#647), against the stub, which works each plan out as the API does, and
against the real API over mail it really moves. The checks are the
design's, by number."""

import json
import re
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import reach, settle
from mailctl_tui import screens
from mailctl_tui.client import ApiError
from mailctl_tui.frame import CommandScreen, MenuScreen
from mailctl_tui.matches import DIVIDER, RadioChoice
from mailctl_tui.offer import MAIL
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import (
    DeleteScopeScreen,
    MoveFolder,
    MoveLimitScreen,
    MoveListedField,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScopeScreen,
    MoveScreen,
    Scope,
)
from mailctl_tui.screens import MailScreen
from mailctl_tui.tips import TIPS, fits
from mailctl_tui.tree import FolderTree
from mailctl_tui.wait import PART_WAY
from rich.cells import cell_len
from test_app import PasswordScreen
from test_delete import (
    FOLDERS,
    SMALL,
    idle,
    messages_in,
    popup_text,
    sent,
    uids,
)
from test_delete_all import LONG, NARROW, choose_all, held, words
from test_delete_all import ready as listed
from test_delete_all import scene_of as scene_with
from test_flow import cancelled, error_popup, shown
from test_legibility import text
from test_real_api import GITHUB_MAIL, PASSWORD_KEYS, real_api
from textual.widgets import Button, DataTable
from textual.widgets._select import SelectOverlay

SIZES = pytest.mark.parametrize(
    "size", [SMALL, NARROW], ids=["80x24", "60x20"]
)
SEARCH = pytest.mark.parametrize(
    "search", [True, False], ids=["search", "folder"]
)

# What a group that failed part way names.
FAILED = {"done": [45], "failed": [44], "left": [43]}

# As FOLDERS, the folder searched holding what the scenes list.
COUNTED = {
    **FOLDERS,
    "folders": [
        {**each, "messages": 45 if each["name"] == "INBOX.Lists" else 0}
        for each in FOLDERS["folders"]
    ],
}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def scene_of(
    scene, total: int = 45, page: int | None = 20, **changes: Any
) -> None:
    scene_with(scene, total, **{"folders": COUNTED, "page": page, **changes})


# ----------------------------------------------------------------------------
async def which_folder(pilot, app) -> MoveListedToScreen:
    """``M``, and the folder popup with its list open."""
    await pilot.press("M")
    await reach(pilot, app, MoveListedToScreen)
    popup = app.screen

    if popup.query(MoveFolder):
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.pause()

    return popup


# ----------------------------------------------------------------------------
async def choose_archive(pilot, app) -> None:
    await which_folder(pilot, app)
    await pilot.press(*"arc", "enter")


# ----------------------------------------------------------------------------
async def to_archive(pilot, app, popup: type) -> Any:
    """``M``, then Archive, then ``popup``, the question."""
    await choose_archive(pilot, app)
    await reach(pilot, app, popup)
    await pilot.pause()

    return app.screen


# ----------------------------------------------------------------------------
def boxed(app) -> str:
    """What is drawn inside the popup's box alone, its lines run
    together."""
    box = app.screen.query_one("Vertical").content_region
    rows = text(app).splitlines()[box.y : box.bottom]

    return " ".join(" ".join(r[box.x : box.right] for r in rows).split())


# ----------------------------------------------------------------------------
async def in_reader(pilot, app) -> None:
    await pilot.press("enter")
    await settle(pilot, lambda: app.focused.id == "reader")


# ----------------------------------------------------------------------------
def executed(scene) -> list[dict]:
    return scene.params("mail.move.execute")


# ----------------------------------------------------------------------------
async def all_dropped(pilot, scene) -> None:
    """Every plan made is discarded, and none was carried out."""
    planned = {f"d-{n + 1}" for n in range(sent(scene, "mail.move.plan"))}
    await settle(
        pilot,
        lambda: (
            {each["plan_id"] for each in scene.params("plan.discard")}
            == planned
        ),
    )

    assert executed(scene) == []


# ############################################################################
# Finding it
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pane", ["list-pane", "reader-pane", "folder-pane"])
async def test_m_opens_it_from_every_pane_and_escape_goes_back(scene, pane):
    """Checks 1 and 6: one Escape leaves the same message highlighted and
    the focus where it was, with nothing counted, planned or said. Break:
    take ``M`` from the list alone, or count first."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await pilot.press("down", "down")

        if pane == "reader-pane":
            await in_reader(pilot, app)

        elif pane == "folder-pane":
            app.screen.query_one("#tree").focus()

        await idle(pilot, app)
        await pilot.pause(0.2)
        focused, note = app.focused, app.screen.note_words
        before = scene.seen()["methods"]

        assert app.screen.pane_with_focus() == pane

        await which_folder(pilot, app)
        await pilot.press("escape")
        await idle(pilot, app)
        await pilot.pause(0.2)

        assert app.focused is focused
        assert app.screen.query_one("#messages", DataTable).cursor_row == 2
        assert scene.seen()["methods"] == before
        assert app.screen.note_words == note


# ----------------------------------------------------------------------------
@SIZES
async def test_the_message_menu_holds_it_under_move_to_folder(scene, size):
    """Check 1. Break: leave ``M`` out of the menu, or put it elsewhere."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await listed(pilot, app, scene)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        await pilot.pause(0.2)
        rows = text(app).splitlines()
        above = next(n for n, row in enumerate(rows) if "Move to fol" in row)

        assert re.search(r"Move all listed\.\.\. +M ", rows[above + 1])
        assert any("Delete all listed..." in row for row in rows)


# ----------------------------------------------------------------------------
async def test_the_command_list_finds_it(scene):
    """By its words and by the command line's. Break: give it no ``path``."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)

        for typed in ("move all", "mail move"):
            await pilot.press("ctrl+p")
            await reach(pilot, app, CommandScreen)
            await pilot.press(
                *("space" if char == " " else char for char in typed)
            )
            await settle(pilot, lambda: "Move all listed" in text(app))
            await pilot.press("escape")

            if not isinstance(app.screen, MailScreen):
                await pilot.press("escape")

            await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def test_an_empty_list_says_why_not(scene):
    """Check 2. Break: leave ``M`` live with nothing listed."""
    scene_of(scene, total=0)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, page=0, search=False)
        await pilot.press("M")
        await pilot.pause(0.1)

        assert isinstance(app.screen, MailScreen)
        assert app.screen.note_words.endswith(
            "the list is empty; choose a folder first."
        )


# ----------------------------------------------------------------------------
async def test_m_still_moves_one_and_asks_nothing_more(scene):
    """Check 3, by the plan for one message. Break: send ``uids`` for it."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await pilot.press("m")
        await reach(pilot, app, MoveScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press(*"arc", "enter")
        await settle(pilot, lambda: len(executed(scene)) == 1)

        assert scene.params("mail.move.plan")[0]["uid"] == 45
        assert "uids" not in scene.params("mail.move.plan")[0]


# ############################################################################
# The folder
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_folder_popup_says_what_goes_and_moves_nothing(scene):
    """Checks 4 and 5. Break: keep the messages' own folder in the list,
    or carry the move out on the folder."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        popup = await which_folder(pilot, app)
        select = popup.query_one(MoveFolder)

        assert select.expanded
        assert [key for key, _, _ in select.entries] == [
            "INBOX",
            "Deleted Items",
            DIVIDER,
            "Archive",
        ]
        assert popup_text(app) == (
            "20 messages are listed from 'INBOX.Lists'. Choose a folder. "
            "Nothing moves until you answer the next question."
        )
        assert "Move them to" in text(app)
        assert "┌─ Move all listed ─" in text(app)

        await pilot.press(*"arc", "enter")
        await reach(pilot, app, MoveScopeScreen)

        assert executed(scene) == []


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("folder", ["INBOX.Lists", LONG], ids=["", "long"])
async def test_a_long_folder_list_covers_neither_words_nor_field(
    scene, size, folder
):
    """Check 7, over 38 folders. Break: centre the popup, or leave its list
    as tall as ``m``'s."""
    first = FOLDERS["folders"][0]
    names = ["INBOX", folder, *(f"Folder {n:02d}" for n in range(36))]
    scene_of(
        scene,
        listing=held(45, folder),
        folders={
            **FOLDERS,
            "folders": [{**first, "name": name} for name in names],
        },
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await listed(pilot, app, scene)
        popup = await which_folder(pilot, app)
        overlay = popup.query_one(SelectOverlay)
        drawn = boxed(app)

        assert popup.query_one("Vertical").region.y == 0
        assert overlay.region.height == 10
        assert "20 messages are listed from 'INBOX." in drawn
        assert "Nothing moves until you answer the next question." in drawn
        assert "Move them to" in drawn
        assert "choose a folder" in drawn
        assert popup.region.contains_region(overlay.region)

        await pilot.press("end")
        await settle(pilot, lambda: "Folder 35" in text(app))


# ----------------------------------------------------------------------------
async def test_the_folder_is_typed_where_the_folders_are_not_known(scene):
    """Check 8. Break: go on from an empty field."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        app.folders = None
        popup = await which_folder(pilot, app)

        assert isinstance(app.focused, MoveListedField)
        assert popup_text(app) == (
            "20 messages are listed from 'INBOX.Lists'. Type another "
            "folder's name and press Enter. Nothing moves until you answer "
            "the next question."
        )

        await pilot.press("enter")
        await pilot.pause(0.1)

        assert app.screen is popup

        await pilot.press(*"Archive", "enter")
        await reach(pilot, app, MoveScopeScreen)

        assert "to 'Archive'" in popup_text(app)


# ############################################################################
# The question
# ############################################################################


# ----------------------------------------------------------------------------
async def test_with_every_match_listed_one_question_and_no_count(scene):
    """Check 9. Break: count always, or start on the Move button."""
    scene_of(scene, total=20)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        searches = sent(scene, "mail.search")
        popup = await to_archive(pilot, app, MoveListedScreen)

        assert sent(scene, "mail.search") == searches
        assert app.focused is popup.query_one("#close", Button)
        assert [line for _, line in popup.lines] == [
            "Move the 20 messages listed from 'INBOX.Lists' to 'Archive'?",
            "Only the messages in the list go. Any others in the folder stay.",
            "Press y to move them, or Close to leave them where they are.",
        ]
        assert "Move them  y" in text(app)

        await pilot.press("enter")
        await idle(pilot, app)
        await all_dropped(pilot, scene)

        await to_archive(pilot, app, MoveListedScreen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])

        assert executed(scene) == [{"plan_id": "d-2"}]
        assert "Moved 20 messages to Archive." in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_more_that_turns_out_to_be_none_asks_of_those_listed(scene):
    """Check 10: the list said there may be more, and the count found none.
    Break: ask which wherever a count was made."""
    scene_of(scene, total=20, listing={**held(20), "more": True}, page=None)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        searches = sent(scene, "mail.search")
        await to_archive(pilot, app, MoveListedScreen)

        assert sent(scene, "mail.search") == searches + 1


# ----------------------------------------------------------------------------
@SEARCH
async def test_one_popup_counts_them_and_y_moves_those_listed(scene, search):
    """Checks 11, 12, 15, 22 and 25. Break: start on All, take "match" for
    a folder, or leave the list as it was."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, search=search)
        popup = await to_archive(pilot, app, MoveScopeScreen)

        assert scene.params("mail.search")[-1] == {
            **app.mail_screen().listed,
            "folder": "INBOX.Lists",
            "limit": None,
            "previews": False,
        }
        assert popup.chosen == "listed"

        drawn = words(app)

        assert "Move messages" in drawn
        assert (
            "20 messages are listed. 45 match this search in 'INBOX.Lists'."
            if search
            else "20 messages are listed. 'INBOX.Lists' holds 45 messages."
        ) in drawn
        assert "(•) The 20 listed" in drawn
        assert (
            "( ) All 45 that match, 25 not listed"
            if search
            else "( ) All 45 in the folder, 25 not listed"
        ) in drawn
        assert (
            "Press y to move the 20 listed to 'Archive', or Close to leave "
            "them where they are." in drawn
        )
        assert "Move 20 y" in drawn
        assert "at most" not in drawn

        if not search:
            choices = " ".join(label for label, _ in popup.choices)
            assert "match" not in popup_text(app) + choices

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == list(range(25, 5, -1)))
        await idle(pilot, app)

        assert scene.params("mail.move.plan")[0] == {
            "folder": "INBOX.Lists",
            "uids": list(range(45, 25, -1)),
            "uidvalidity": 1700,
            "destination": "Archive",
        }
        assert executed(scene) == [{"plan_id": "d-1"}]
        assert scene.params("plan.discard") == [{"plan_id": "d-2"}]
        assert (
            "Moved 20 messages to Archive. "
            + ("25 more match." if search else "25 are left.")
        ) in shown(app, "Notice")
        assert ("filter" in scene.params("mail.search")[-1]) is search
        assert app.screen.query_one("#messages", DataTable).cursor_row == 0
        assert app.screen.listing["folder"] == "INBOX.Lists"
        assert messages_in(app, "INBOX.Lists") == 25
        assert messages_in(app, "Archive") == 20


# ----------------------------------------------------------------------------
@SEARCH
async def test_all_of_them_go_in_one_run(scene, search):
    """Checks 13, 23 and 24. Break: carry out the listed plan whatever is
    chosen."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, search=search)
        popup = await to_archive(pilot, app, MoveScopeScreen)
        await choose_all(pilot, popup)

        assert (
            "Press y to move all 45 to 'Archive', or Close to leave them "
            "where they are." in words(app)
        )
        assert "Move all 45 y" in words(app)

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)
        await settle(pilot, lambda: bool(shown(app, "#empty-words")), tries=40)

        assert scene.params("mail.move.plan")[1] == {
            "folder": "INBOX.Lists",
            "uids": list(range(45, 0, -1)),
            "uidvalidity": 1700,
            "destination": "Archive",
        }
        assert executed(scene) == [{"plan_id": "d-2"}]
        assert "Moved 45 messages to Archive." in shown(app, "Notice")
        assert messages_in(app, "INBOX.Lists") == 0
        assert messages_in(app, "Archive") == 45

        if not search:
            assert shown(app, "#empty-words") == (
                "'INBOX.Lists' is empty. Choose another folder in the tree."
            )

            return

        assert shown(app, "#empty-words") == (
            "Nothing in 'INBOX.Lists' matches this search."
        )
        assert app.screen.query_one("#empty-ways").display

        await pilot.press("escape")
        await settle(pilot, lambda: not app.screen.in_search)


# ----------------------------------------------------------------------------
async def test_enter_and_space_only_choose_and_a_capital_y_does_nothing(
    scene,
):
    """Checks 14 and 17, wherever Tab takes it. Break: bind ``Y`` too, or
    let the Move button take the focus."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        popup = await to_archive(pilot, app, MoveScopeScreen)
        await pilot.press("Y", "enter", "space", "down", "space", "enter", "Y")
        await pilot.pause(0.1)

        assert app.screen is popup
        assert popup.chosen == "all"
        assert not popup.query_one("#move", Button).can_focus

        await pilot.press("tab", "enter")
        await idle(pilot, app)
        await all_dropped(pilot, scene)


# ----------------------------------------------------------------------------
async def test_a_capital_y_does_nothing_with_every_match_listed(scene):
    """Check 17, popup B. Break: bind ``Y`` too."""
    scene_of(scene, total=20)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        popup = await to_archive(pilot, app, MoveListedScreen)
        await pilot.press("Y")
        await pilot.pause(0.1)

        assert app.screen is popup
        assert executed(scene) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["escape", "n", "#close"])
@pytest.mark.parametrize("pane", ["messages", "reader", "tree"])
@pytest.mark.parametrize("total", [45, 20], ids=["C", "B"])
async def test_closing_moves_nothing_and_drops_every_plan(
    scene, how, pane, total
):
    """Check 16. Break: drop only one plan, or say nothing."""
    scene_of(scene, total=total)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)

        if pane == "reader":
            await in_reader(pilot, app)

        else:
            app.screen.query_one(f"#{pane}").focus()

        await idle(pilot, app)
        await to_archive(
            pilot, app, MoveScopeScreen if total == 45 else MoveListedScreen
        )

        if how == "#close":
            await pilot.click(how)

        else:
            await pilot.press(how)

        await idle(pilot, app)
        await all_dropped(pilot, scene)

        assert app.screen.note_words == "Nothing was moved."
        assert app.focused.id == pane
        assert len(uids(app)) == 20


# ----------------------------------------------------------------------------
async def test_one_message_is_an_it_throughout(scene):
    """Check 18. Break: say "them" of one."""
    scene_of(scene, total=1)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, page=1)
        await which_folder(pilot, app)

        assert "1 message is listed from 'INBOX.Lists'." in words(app)
        assert "Move it to" in words(app)

        await pilot.press(*"arc", "enter")
        await reach(pilot, app, MoveListedScreen)
        await pilot.pause()
        drawn = words(app)

        assert (
            "Move the 1 message listed from 'INBOX.Lists' to 'Archive'?"
            in drawn
        )
        assert "Press y to move it, or Close to leave it where it is." in drawn
        assert "Move it y" in drawn

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])

        assert "Moved to Archive." in shown(app, "Notice")


# ----------------------------------------------------------------------------
def test_one_listed_of_many_is_an_it():
    """Check 18, popup C. Break: say "them" of one."""
    plan = {"folder": "INBOX", "destination": "Archive"}
    popup = MoveScopeScreen(
        Scope("d-1", {**plan, "count": 1}, 44),
        Scope("d-2", {**plan, "count": 45}, 0),
        True,
    )

    assert popup.lines[0][1].startswith("1 message is listed. 45 match")
    assert popup.lines[1][1] == (
        "Press y to move the 1 listed to 'Archive', or Close to leave it "
        "where it is."
    )


# ############################################################################
# The ceiling
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("limit", [500, 321])
async def test_the_list_over_the_limit_raises_it_and_still_asks(scene, limit):
    """Check 19, the limit the refusal's own. Break: go straight from ``l``
    to the move, or write 500 into the words."""
    changes = {}

    if limit != 500:
        changes = {
            "refuse": "mail.move.plan",
            "refuse_until": 1,
            "refusal_message": "too many",
            "refusal_code": "max_messages",
            "refusal_fields": {"count": 620, "limit": limit},
        }

    scene_of(scene, total=620, page=620, **changes)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, page=620)
        popup = await to_archive(pilot, app, MoveLimitScreen)

        assert app.focused is popup.query_one("#close", Button)
        assert [line for _, line in popup.lines] == [
            "Can't move all 620 messages listed: mailctl moves at most "
            f"{limit} in one run. Nothing has been moved.",
            "To move all 620, press l (Raise the limit for this run). It "
            "still asks before anything is moved.",
        ]
        assert "Raise the limit to 620  l" in text(app)

        await pilot.press("l")
        await reach(pilot, app, MoveListedScreen)
        await pilot.pause()

        assert executed(scene) == []
        assert scene.params("mail.move.plan")[-1]["max_messages"] == 620

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])

        assert "Moved 620 messages to Archive." in shown(app, "Notice")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["escape", "enter", "#close"])
async def test_closing_at_the_limit_moves_nothing(scene, how):
    """Check 19's end. Break: plan again whatever the answer."""
    scene_of(scene, total=620, page=620)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, page=620)
        await to_archive(pilot, app, MoveLimitScreen)

        if how == "#close":
            await pilot.click(how)

        else:
            await pilot.press(how)

        await idle(pilot, app)

        assert app.screen.note_words == "Nothing was moved."
        assert sent(scene, "mail.move.plan") == 1
        assert executed(scene) == []


# ----------------------------------------------------------------------------
async def test_all_over_the_limit_is_said_only_while_it_is_chosen(scene):
    """Check 20. Break: say it for the listed."""
    scene_of(scene, total=620)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        popup = await to_archive(pilot, app, MoveScopeScreen)

        assert "at most" not in words(app)

        await choose_all(pilot, popup)

        assert (
            "mailctl moves at most 500 in one run; this choice raises that "
            "for this run. Press y to move all 620 to 'Archive'" in words(app)
        )

        await pilot.press("up", "space")
        await settle(pilot, lambda: popup.chosen == "listed")
        await pilot.pause()

        assert "at most" not in words(app)

        await pilot.press("y")
        await settle(pilot, lambda: len(executed(scene)) == 1)

        assert "max_messages" not in scene.params("mail.move.plan")[0]


# ----------------------------------------------------------------------------
async def test_with_both_over_the_limit_neither_is_chosen(scene):
    """Check 21. Break: start on the listed."""
    scene_of(scene, total=620, page=510)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene, page=510)
        popup = await to_archive(pilot, app, MoveScopeScreen)

        assert "(•)" not in text(app)
        assert (
            "Choose which to move. mailctl moves at most 500 in one run; "
            "either choice raises that for this run." in words(app)
        )
        assert not popup.query_one("#move", Button).display

        await pilot.press("y")
        await pilot.pause(0.1)

        assert app.screen is popup
        assert executed(scene) == []

        await pilot.press("enter")
        await settle(pilot, lambda: popup.chosen == "listed")
        await pilot.press("y")
        await settle(pilot, lambda: len(uids(app)) == 110)

        assert executed(scene) == [{"plan_id": "d-1"}]


# ############################################################################
# Afterwards
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("total", "every", "after"),
    [(45, True, "messages"), (20, True, "messages"), (45, False, "reader")],
    ids=["all that match", "all listed", "some left"],
)
async def test_the_focus_from_the_message(scene, total, every, after):
    """Check 26, and it stays in the message while the list still has
    some. Break: leave it in a message that is gone, or take it to the list
    each time."""
    scene_of(scene, total=total)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await in_reader(pilot, app)
        await idle(pilot, app)
        popup = await to_archive(
            pilot, app, MoveScopeScreen if total == 45 else MoveListedScreen
        )

        if every and total == 45:
            await choose_all(pilot, popup)

        await pilot.press("y")
        await settle(pilot, lambda: len(uids(app)) == (0 if every else 20))
        await settle(pilot, lambda: total not in uids(app))
        await idle(pilot, app)
        await pilot.pause(0.2)

        assert app.focused.id == after


# ############################################################################
# When things go wrong
# ############################################################################


# ----------------------------------------------------------------------------
async def test_mail_that_arrives_after_the_count_is_kept(scene):
    """Check 27. Break: plan the folder rather than its messages."""
    new = {**held(1)["messages"][0], "uid": 99}
    scene_of(scene, arrives={"from": 4, "message": new})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        popup = await to_archive(pilot, app, MoveScopeScreen)

        assert sent(scene, "mail.search") == 3

        await choose_all(pilot, popup)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [99])


# ----------------------------------------------------------------------------
async def test_one_gone_after_the_count_is_counted_again_once(scene):
    """Check 28. Break: give up at once, or leave the first plan."""
    scene_of(
        scene,
        refuse="mail.move.plan",
        refuse_from=2,
        refuse_until=2,
        refusal_message="no message with uid 7",
        refusal_code="no_such_message",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await to_archive(pilot, app, MoveScopeScreen)
        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)

        assert sent(scene, "mail.search") == 4
        assert sent(scene, "mail.move.plan") == 4
        assert scene.params("plan.discard") == [{"plan_id": "d-1"}]


# ----------------------------------------------------------------------------
async def test_one_gone_twice_is_said_and_nothing_moved(scene):
    """Check 28's second half. Break: count for ever."""
    scene_of(
        scene,
        refuse="mail.move.plan",
        refusal_message="no message with uid 45",
        refusal_code="no_such_message",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await choose_archive(pilot, app)
        heading, lines = await error_popup(pilot, app)

        assert heading == "Move all listed"
        assert "no message with uid 45" in lines[0]
        assert lines[1] == (
            "Something else changed the folder since it was listed, so the "
            "list is read again."
        )

        # Two counts, then the list again.
        await settle(pilot, lambda: sent(scene, "mail.search") == 5)

        assert sent(scene, "mail.move.plan") == 2
        assert executed(scene) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("typed", "why", "then"),
    [
        ("Gone", "no folder named 'Gone'", "Ctrl+R reads the folders again."),
        ("INBOX.Lists", "already in 'INBOX.Lists'", "M tries again."),
    ],
)
async def test_a_folder_that_will_not_do_is_said(scene, typed, why, then):
    """Check 29, and the folder they are in, typed. Break: say only how to
    try again."""
    scene_of(scene, total=20)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        app.folders = None
        await which_folder(pilot, app)
        await pilot.press(*typed, "enter")
        heading, lines = await error_popup(pilot, app)

        assert heading == "Move all listed"
        assert why in lines[0]
        assert lines[1] == then

        await pilot.press("escape")
        await idle(pilot, app)

        assert app.screen.note_words.startswith("Couldn't move them")
        assert executed(scene) == []
        assert len(uids(app)) == 20


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "then"),
    [
        (
            "uidvalidity_changed",
            "Something else changed the folder since it was listed, so the "
            "list is read again.",
        ),
        (
            "partial_execution",
            "Some of the messages may already have moved, so the list is "
            "read again.",
        ),
    ],
)
async def test_a_move_that_fails_reads_the_list_again(scene, code, then):
    """Checks 30 and 31. Break: leave the list, or drop the rows before
    the answer."""
    scene_of(
        scene,
        refuse="mail.move.execute",
        refusal_message="it stopped",
        refusal_code=code,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await to_archive(pilot, app, MoveScopeScreen)
        await pilot.press("y")
        _heading, lines = await error_popup(pilot, app)

        assert "it stopped" in lines[0]
        assert lines[1] == then

        await settle(pilot, lambda: sent(scene, "mail.search") == 4)

        assert app.mail_screen().note_words.startswith("Couldn't move them")


# ----------------------------------------------------------------------------
async def test_a_count_that_fails_is_said_and_nothing_moved(scene):
    """Never those listed instead. Break: fall back to them."""
    scene_of(
        scene,
        refuse="mail.search",
        refuse_from=3,
        refuse_until=3,
        refusal_message="the search was refused",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await choose_archive(pilot, app)
        heading, lines = await error_popup(pilot, app)

        assert heading == "Move all listed"
        assert "the search was refused" in lines[0]
        assert lines[1] == "M tries again."
        assert sent(scene, "mail.move.plan") == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["", "result"], ids=["stopped", "too late"])
@pytest.mark.parametrize(
    ("hold", "says"),
    [
        ("mail.search", "Counting ..."),
        ("mail.move.plan", "Looking at what to move ..."),
    ],
)
async def test_escape_stops_the_count_and_the_plan(scene, hold, says, answer):
    """Check 32, and while planning. Break: say what any stopped wait
    says, or go on to the popup."""
    held_by: dict[str, Any] = (
        {"hold_with": "previews"} if hold == "mail.search" else {}
    )
    scene_of(scene, hold=hold, cancel_answer=answer, **held_by)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await choose_archive(pilot, app)
        await settle(pilot, lambda: says in shown(app, "#status"))
        await pilot.press("escape")
        await settle(pilot, lambda: len(cancelled(scene)) == 1)
        await settle(
            pilot, lambda: app.screen.note_words == "Nothing was moved."
        )

        assert isinstance(app.screen, MailScreen)
        assert executed(scene) == []
        assert uids(app) == list(range(45, 25, -1))

        if answer and hold == "mail.move.plan":
            await all_dropped(pilot, scene)


# ----------------------------------------------------------------------------
async def test_a_move_stopped_once_sent_finishes(scene):
    """The rows leave the list, and it is not called stopped. Break: ignore
    the answer to a stopped move."""
    scene_of(scene, hold="mail.move.execute", cancel_answer="result")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await stop_moving(pilot, app)
        await settle(pilot, lambda: sent(scene, "mail.search") == 4)
        await idle(pilot, app)

        assert uids(app) == list(range(25, 5, -1))
        assert app.screen.note_words == (
            "It had already started writing, so it finished."
        )


# ----------------------------------------------------------------------------
async def stop_moving(pilot, app) -> None:
    await to_archive(pilot, app, MoveScopeScreen)
    await pilot.press("y")
    await settle(
        pilot, lambda: "Moving 20 messages ..." in shown(app, "#status")
    )
    await pilot.press("escape")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "method", "short", "then"),
    [
        (
            "M",
            "mail.move.execute",
            "Couldn't move them all: it stopped part way.",
            "Some of the messages may already have moved, so the list is "
            "read again.",
        ),
        (
            "X",
            "mail.delete.execute",
            "Couldn't delete them all: it stopped part way.",
            "Some of the messages may already be gone, so the list is read "
            "again.",
        ),
    ],
)
@pytest.mark.parametrize("stopped", [False, True], ids=["alone", "stopped"])
async def test_a_group_that_fails_part_way_is_not_called_refused(
    scene, key, method, short, then, stopped
):
    """In a popup, whether or not it was being stopped; the folders are
    read again, then the list. Break: call it refused; say it on the tip
    row alone; or read only the list."""
    held_by: dict[str, Any] = {"hold": method, "cancel_answer": "result"}
    scene_of(
        scene,
        refuse=method,
        refusal_message="over quota -- stopped part-way",
        refusal_code="mail_failed",
        refusal_fields=FAILED,
        **(held_by if stopped else {}),
    )
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await listed(pilot, app, scene)
        folders = sent(scene, "folder.list")

        if key == "M":
            await to_archive(pilot, app, MoveScopeScreen)

        else:
            await pilot.press("X")
            await reach(pilot, app, DeleteScopeScreen)

        await pilot.press("y")

        if stopped:
            await settle(pilot, lambda: scene.seen().get("held") == method)
            await pilot.press("escape")

        heading, lines = await error_popup(pilot, app)

        assert heading.startswith("Move" if key == "M" else "Delete")
        assert lines == [
            "Some mail may have been changed. mailctl said: over quota -- "
            "stopped part-way",
            then,
        ]

        await settle(pilot, lambda: sent(scene, "mail.search") == 4)

        assert sent(scene, "folder.list") == folders + 1

        note = app.mail_screen().note_words

        assert note == (PART_WAY if stopped else short)
        assert cell_len(note) <= 58

        await pilot.press("escape")
        await idle(pilot, app)

        assert uids(app) == list(range(45, 25, -1))


# ----------------------------------------------------------------------------
async def test_a_late_failure_leaves_the_folder_opened_since(scene):
    """The list being read meanwhile is the one that stays. Break: read the
    old list again whatever was asked for since."""
    scene_of(scene, hold="mail.search", hold_from=3)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        mail = app.mail_screen()
        mail.search({"folder": "Archive"})
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        folders = sent(scene, "folder.list")
        mail.carrying_out = "move_listed"
        mail.failed_anyway(
            SimpleNamespace(write=False),
            ApiError(1, "no", {"error": {"code": "no", "fields": FAILED}}),
        )
        await reach(pilot, app, ErrorScreen)
        searches = scene.params("mail.search")
        scene.release()
        await settle(pilot, lambda: sent(scene, "folder.list") > folders)
        await pilot.press("escape")
        await idle(pilot, app)
        await pilot.pause(0.3)

        assert scene.params("mail.search") == searches
        assert mail.listed == {"folder": "Archive"}


# ############################################################################
# Every popup
# ############################################################################


# ----------------------------------------------------------------------------
async def test_m_from_the_tree_names_the_folder_listed(scene):
    """The tree's cursor is on another folder than the one listed. Break:
    name the folder the tree's cursor is on."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        tree = app.screen.query_one("#tree", FolderTree)
        tree.focus()
        await pilot.press("home")
        await settle(pilot, lambda: tree.cursor_node.data == "INBOX")
        await which_folder(pilot, app)

        assert "listed from 'INBOX.Lists'" in words(app)

        await pilot.press(*"arc", "enter")
        await reach(pilot, app, MoveScopeScreen)
        await pilot.pause()

        assert "45 match this search in 'INBOX.Lists'." in boxed(app)
        assert scene.params("mail.move.plan")[0]["folder"] == "INBOX.Lists"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW], ids=["80x24", "60x20"])
async def test_folders_that_differ_at_the_end_read_differently(scene, size):
    """Two destinations alike for more than the 48 columns shown, in both
    questions. Break: cut the end off a folder's name."""
    ends = ("Invoices", "Receipts")
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await listed(pilot, app, scene)

        for end in ends:
            plan = {
                "folder": "INBOX.Lists",
                "destination": f"{LONG}.{end}",
                "count": 45,
            }

            for popup in (
                MoveListedScreen(plan),
                MoveScopeScreen(
                    Scope("d-1", {**plan, "count": 20}, 25, None),
                    Scope("d-2", plan, 0, None),
                    True,
                ),
            ):
                app.push_screen(popup)
                await reach(pilot, app, type(popup))
                await pilot.pause()
                drawn = boxed(app)

                assert f"{end}'" in drawn
                assert "…" in drawn

                await pilot.press("escape")
                await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["M", "m"])
@SIZES
async def test_the_list_shows_both_ends_of_a_long_folder_name(
    scene, size, key
):
    """Two folders alike but for their ends; ``m`` moves to the one chosen
    at once. One of 50 columns shows whole. Break: cut the end off, or cut
    at 40."""
    whole = "INBOX." + "w" * 44
    first = FOLDERS["folders"][0]
    names = [whole, f"{LONG}.Invoices", f"{LONG}.Receipts"]
    more = [{**first, "name": name} for name in names]
    folders = {**COUNTED, "folders": [*COUNTED["folders"], *more]}
    scene_of(scene, folders=folders)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await listed(pilot, app, scene)
        await pilot.press(key)
        await reach(
            pilot, app, MoveListedToScreen if key == "M" else MoveScreen
        )
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press("end")
        await settle(pilot, lambda: ".Receipts" in text(app))

        drawn = text(app)

        assert "Invoices" in drawn
        assert whole in drawn
        assert len([r for r in drawn.splitlines() if "INBOX.Cust" in r]) == 2


# ----------------------------------------------------------------------------
async def test_a_long_folder_name_leaves_room_for_how_many_are_left(scene):
    """At 60 columns the row still says what was left, and both ends of
    the name. Break: put the name in the row whole."""
    name = "INBOX.Customers.Northern-Region.Correspondence"
    first = COUNTED["folders"][0]
    scene_of(
        scene,
        folders={
            **COUNTED,
            "folders": [*COUNTED["folders"], {**first, "name": name}],
        },
    )
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await listed(pilot, app, scene)
        await which_folder(pilot, app)
        await pilot.press(*"cust", "enter")
        await reach(pilot, app, MoveScopeScreen)
        await pilot.press("y")
        await settle(pilot, lambda: "25 more match." in text(app))

        row = next(r for r in text(app).splitlines() if "25 more match." in r)

        assert row.strip().startswith("Moved 20 messages to INBOX.")
        assert "…" in row
        assert "ence. 25 more match." in row
        assert cell_len(row.strip()) == 58


# ----------------------------------------------------------------------------
async def test_a_long_folder_name_keeps_its_end_when_all_are_moved(scene):
    """Break: cut the row's end, and the folder's with it."""
    name = "INBOX.Customers.Northern-Region.Correspondence"
    first = FOLDERS["folders"][0]
    folders = {
        **COUNTED,
        "folders": [*COUNTED["folders"], {**first, "name": name}],
    }
    scene_of(scene, total=20, folders=folders)
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await listed(pilot, app, scene)
        await which_folder(pilot, app)
        await pilot.press(*"cust", "enter")
        await reach(pilot, app, MoveListedScreen)
        await pilot.press("y")
        await settle(pilot, lambda: "Moved 20 messages to " in text(app))

        row = next(r for r in text(app).splitlines() if "Moved 20" in r)

        assert "…" in row
        assert row.strip().endswith("ondence.")
        assert cell_len(row.strip()) == 58


# ----------------------------------------------------------------------------
def test_the_tip_shows_at_60_columns():
    """Break: put back a word."""
    tip = next(each for each in TIPS if (MAIL, "move_listed") in each.keys)

    assert fits(tip.text(), 60)


# ----------------------------------------------------------------------------
@SIZES
@SEARCH
async def test_each_question_fits_with_long_names_and_big_counts(
    scene, size, search
):
    """Check 34, for B, C and D. Break: show a folder's name whole."""
    plan = {"folder": LONG, "destination": f"{LONG}.Moved"}
    many = {**plan, "count": 12345}
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await listed(pilot, app, scene)

        for popup, buttons in (
            (MoveListedScreen(many), ["Close Esc", "Move them y"]),
            (
                MoveScopeScreen(
                    Scope("d-1", {**plan, "count": 10000}, 2345, 500),
                    Scope("d-2", many, 0, 500),
                    search,
                ),
                ["Close Esc", "Move all 12345 y"],
            ),
            (
                MoveLimitScreen(12345, 500),
                ["Close Esc", "Raise the limit to 12345 l"],
            ),
        ):
            app.push_screen(popup)
            await reach(pilot, app, type(popup))
            await pilot.pause()

            if isinstance(popup, MoveScopeScreen):
                drawn = boxed(app)

                for _, line in popup.lines:
                    assert line in drawn

                await choose_all(pilot, popup)

                assert f"(•) {popup.choices[1][0]}" in boxed(app)
                assert f"( ) {popup.choices[0][0]}" in boxed(app)

            drawn = boxed(app)

            for wanted in (
                *(line for _, line in popup.lines),
                *buttons,
            ):
                assert wanted in drawn, wanted

            assert f" {popup.heading} ─" in text(app)

            await pilot.press("escape")
            await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def test_by_mouse_alone(scene):
    """Check 35, from the menu to the Move button. Break: leave the button
    unclickable."""
    scene_of(scene)
    app = scene.app()

    async def click_words(wanted: str) -> None:
        await settle(pilot, lambda: wanted in text(app))
        rows = text(app).splitlines()
        row = next(n for n, line in enumerate(rows) if wanted in line)
        await pilot.click(offset=(rows[row].index(wanted) + 1, row))

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await click_words("Message ")
        await reach(pilot, app, MenuScreen)
        await click_words("Move all listed...")
        await reach(pilot, app, MoveListedToScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.pause()
        overlay = app.screen.query_one(SelectOverlay)
        # Its border, the server's two folders, the divider, then Archive.
        await pilot.click(overlay, offset=(4, 4))
        await reach(pilot, app, MoveScopeScreen)
        popup = app.screen
        await pilot.pause()
        await pilot.click(
            popup.query_one("#scope", RadioChoice).options["all"]
        )
        await settle(pilot, lambda: popup.chosen == "all")
        await pilot.pause()
        await pilot.click("#move")
        await settle(pilot, lambda: uids(app) == [])

        assert scene.params("mail.move.plan")[1]["destination"] == "Archive"
        assert executed(scene) == [{"plan_id": "d-2"}]


# ----------------------------------------------------------------------------
async def test_the_choice_and_the_focus_read_without_colour(
    scene, monkeypatch
):
    """Check 36. Break: mark either by colour alone."""
    monkeypatch.setenv("NO_COLOR", "1")
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app, scene)
        await to_archive(pilot, app, MoveScopeScreen)

        assert re.search(r"║ \(•\) The 20 listed +║", text(app))
        assert re.search(r"║ \( \) All 45 that match", text(app))

        await pilot.press("tab")
        await pilot.pause()

        assert "║" not in text(app)


# ############################################################################
# The real API, over mail it really moves
# ############################################################################


# ----------------------------------------------------------------------------
async def on_real_mail(pilot, app) -> None:
    await reach(pilot, app, PasswordScreen)
    await pilot.press(*PASSWORD_KEYS, "enter")
    await reach(pilot, app, MailScreen)
    await settle(pilot, lambda: bool(uids(app)), tries=400)
    await settle(pilot, lambda: bool(app.mail_screen().message), tries=400)
    await idle(pilot, app)
    app.screen.query_one("#messages").focus()


# ----------------------------------------------------------------------------
def real_mail(
    tmp_path, count: int, **state
) -> tuple[Any, Callable[[str], set[int]]]:
    """The TUI on mailctl's own API, ``count`` messages in the inbox and
    two in INBOX.Lists; and what reads each folder's UIDs back."""
    app = real_api(tmp_path)
    path = tmp_path / "state.json"
    given = json.loads(path.read_text(encoding="utf-8"))
    given["mail"] = {
        "INBOX": {
            str(uid): GITHUB_MAIL.replace("Build", f"Build {uid}")
            for uid in range(1, count + 1)
        },
        "INBOX.Lists": {"1": GITHUB_MAIL, "2": GITHUB_MAIL},
    }
    path.write_text(json.dumps({**given, **state}), encoding="utf-8")

    def builds(folder: str) -> set[int]:
        """The inbox's own messages ``folder`` holds, by their subjects."""
        mail = json.loads(path.read_text(encoding="utf-8"))["mail"]

        return {
            int(found.group(1))
            for raw in mail[folder].values()
            if (found := re.search(r"Build (\d+)", raw))
        }

    return app, builds


# ----------------------------------------------------------------------------
async def to_lists(pilot, app, popup) -> None:
    await which_folder(pilot, app)
    await pilot.press(*"lists", "enter")
    await reach(pilot, app, popup)
    await pilot.pause()


# ----------------------------------------------------------------------------
async def test_the_real_api_moves_those_listed_and_then_the_rest(tmp_path):
    """50 messages, 20 listed: those go first, then all that are left. The
    mailbox is what is read. Break: send the count's UIDs for the listed
    ones."""
    app, builds = real_mail(tmp_path, 50, imap_caps=["LIST-STATUS"])

    async with app.run_test(size=SMALL) as pilot:
        await on_real_mail(pilot, app)
        first = set(uids(app))

        assert len(first) == 20

        await to_lists(pilot, app, MoveScopeScreen)

        assert "'INBOX' holds 50 messages." in popup_text(app)

        await pilot.press("y")
        await settle(pilot, lambda: not first & set(uids(app)), tries=400)
        await idle(pilot, app)

        assert builds("INBOX.Lists") == first
        assert builds("INBOX") == set(range(1, 51)) - first
        assert messages_in(app, "INBOX") == 30
        assert messages_in(app, "INBOX.Lists") == 22
        assert app.screen.note_words == (
            "Moved 20 messages to INBOX.Lists. 30 are left."
        )

        await to_lists(pilot, app, MoveScopeScreen)
        await choose_all(pilot, app.screen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [], tries=400)
        await idle(pilot, app)

    assert builds("INBOX") == set()
    assert builds("INBOX.Lists") == set(range(1, 51))


# ----------------------------------------------------------------------------
async def test_the_real_ceiling_moves_nothing_until_it_is_raised(tmp_path):
    """501 messages: mailctl's own refusal gives the limit its words, a no
    leaves every message where it was, and a yes moves them all. Break:
    leave ``max_messages`` out of the second plan."""
    app, builds = real_mail(tmp_path, 501)
    every = set(range(1, 502))

    async with app.run_test(size=SMALL) as pilot:
        await on_real_mail(pilot, app)
        await to_lists(pilot, app, MoveScopeScreen)
        popup = app.screen
        await choose_all(pilot, popup)

        assert "mailctl moves at most 500 in one run" in words(app)

        await pilot.press("n")
        await idle(pilot, app)

        assert builds("INBOX") == every

        await to_lists(pilot, app, MoveScopeScreen)
        await choose_all(pilot, app.screen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [], tries=400)
        await idle(pilot, app)

    assert builds("INBOX") == set()
    assert builds("INBOX.Lists") == every


# ----------------------------------------------------------------------------
async def test_a_real_list_over_the_ceiling_asks_to_raise_it(tmp_path):
    """Every one of 501 listed: the refusal's own popup, and closing it
    leaves the mailbox alone. Break: plan with the limit raised at once."""
    app, builds = real_mail(tmp_path, 501)

    async with app.run_test(size=SMALL) as pilot:
        await on_real_mail(pilot, app)
        app.mail_screen().search({"folder": "INBOX", "limit": 600})
        await settle(pilot, lambda: len(uids(app)) == 501, tries=400)
        await idle(pilot, app)
        await to_lists(pilot, app, MoveLimitScreen)

        assert (
            "Can't move all 501 messages listed: mailctl moves at most 500"
            in popup_text(app)
        )

        await pilot.press("enter")
        await idle(pilot, app)

    assert builds("INBOX") == set(range(1, 502))
    assert builds("INBOX.Lists") == set()


# ----------------------------------------------------------------------------
async def test_a_real_move_that_fails_part_way_shows_what_is_left(tmp_path):
    """Checks 31 and 30's reading of the list: mailctl moves 250 at a time,
    and the second lot is refused. Break: leave the list, or the counts
    in the folder tree, as they were."""
    app, builds = real_mail(
        tmp_path, 300, move_fails=1, imap_caps=["LIST-STATUS"]
    )

    async with app.run_test(size=SMALL) as pilot:
        await on_real_mail(pilot, app)
        await to_lists(pilot, app, MoveScopeScreen)
        await choose_all(pilot, app.screen)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)

        assert "Some mail may have been changed." in popup_text(app)
        assert "Some of the messages may already have moved" in popup_text(app)

        await pilot.press("escape")
        await settle(
            pilot, lambda: set(uids(app)) <= builds("INBOX"), tries=400
        )
        await idle(pilot, app)

        assert messages_in(app, "INBOX") == 50
        assert messages_in(app, "INBOX.Lists") == 252

    assert len(builds("INBOX")) == 50
    assert len(builds("INBOX.Lists")) == 250


# ----------------------------------------------------------------------------
async def test_a_real_move_that_fails_in_its_first_lot_is_not_refused(
    tmp_path,
):
    """mailctl gives it the failure's own code, not one of its own. Break:
    tell a group that failed part way by its code."""
    app, builds = real_mail(tmp_path, 5, move_fails=1)

    async with app.run_test(size=SMALL) as pilot:
        await on_real_mail(pilot, app)
        await to_lists(pilot, app, MoveListedScreen)
        await pilot.press("y")
        _heading, lines = await error_popup(pilot, app)

        assert lines[0].startswith("Some mail may have been changed. ")
        assert "0 of 5" in lines[0]

        await pilot.press("escape")
        await idle(pilot, app)

    assert builds("INBOX") == {1, 2, 3, 4, 5}


# ----------------------------------------------------------------------------
async def test_a_real_folder_renumbered_meanwhile_moves_nothing(tmp_path):
    """Check 30: the folder's numbering changes with the question open.
    Break: leave the listing's UIDVALIDITY out of the plan."""
    app, builds = real_mail(tmp_path, 5)
    path = tmp_path / "state.json"

    async with app.run_test(size=SMALL) as pilot:
        await on_real_mail(pilot, app)
        await to_lists(pilot, app, MoveListedScreen)
        state = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(
            json.dumps({**state, "uidvalidity": {"INBOX": 99}}),
            encoding="utf-8",
        )
        # A server renumbers only a folder no connection holds selected.
        await app.client.request("mail.search", {"folder": "INBOX.Lists"})
        await pilot.press("y")
        _heading, lines = await error_popup(pilot, app)

        assert "Something else changed the folder" in lines[1]

        await pilot.press("escape")
        await idle(pilot, app)

    assert builds("INBOX") == {1, 2, 3, 4, 5}
    assert builds("INBOX.Lists") == set()
