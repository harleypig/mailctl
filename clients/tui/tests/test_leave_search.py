"""Leaving a search (#636), against the stub. The operator: "After deleting
the results of a search, I'm left with a blank email list and no way to
cancel the search." The checks are the design's, by number."""

import pytest
from conftest import find, open_find, reach, settle
from mailctl_tui import screens
from mailctl_tui.find import FindScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import DeleteScreen, MoveFolder, MoveScreen
from mailctl_tui.screens import MailScreen
from test_delete import SMALL, idle, scenery, sent, start, uids
from test_flow import error_popup, shown
from test_follow import listing, shows
from test_guards import listed
from test_keys_menus import entries, entry
from test_menus import closed, line_of, open_menu, screen_text
from textual.widgets import DataTable

NARROW = (60, 20)

NOTHING = "Nothing in 'INBOX.Lists' matches this search."
EMPTY = "'INBOX.Lists' is empty. Choose another folder in the tree."
SHOW = "Show the whole folder  Esc"
CHANGE = "Change the search  /"
RESULTS = "Search; Esc leaves it."
LONG = "INBOX.Customers.Northern-Region.Correspondence.20"
FOLDER_ONLY = {"folder": "INBOX.Lists"}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
async def results(pilot, app, scene, found: list[int]) -> MailScreen:
    """Mail listing what a search in the open folder found."""
    mail = await start(pilot, app)
    await find(pilot, app, sender="github")
    await settle(pilot, lambda: sent(scene, "mail.search") == 2)
    await settle(pilot, lambda: uids(app) == found and not mail.busy)
    await idle(pilot, app)

    assert "filter" in scene.params("mail.search")[-1]

    return mail


# ----------------------------------------------------------------------------
def says_nothing_matches(app) -> bool:
    """Whether the list pane, and only it, says the search has no
    results, and offers both ways on."""
    drawn = " ".join(screen_text(app).split())

    return (
        app.screen.query_one("#empty").display
        and shown(app, "#empty-words") == NOTHING
        and shown(app, "#body") == ""
        and SHOW.replace("  ", " ") in drawn
        and CHANGE.replace("  ", " ") in drawn
    )


# ----------------------------------------------------------------------------
async def leaves(pilot, app, scene, left: list[int]) -> None:
    """The search is left: one search, of the folder alone, whose mail is
    listed, the list having the focus."""
    await settle(pilot, lambda: sent(scene, "mail.search") == 3)
    await settle(pilot, lambda: uids(app) == left)
    await idle(pilot, app)

    assert scene.params("mail.search")[-1] == FOLDER_ONLY
    assert app.focused is app.screen.query_one(DataTable)
    assert not app.screen.query_one("#empty").display
    assert RESULTS not in shown(app, "#status")

    await pilot.press("escape")
    await pilot.pause(0.2)

    assert sent(scene, "mail.search") == 3


# ----------------------------------------------------------------------------
async def test_deleting_every_result_leaves_a_way_out_of_the_search(scene):
    """Checks 1 and 2, the operator's steps. Break: say nothing in the
    list pane, or give Escape no use in the list, and this goes red."""
    scenery(scene, found=[41, 40])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await results(pilot, app, scene, [41, 40])
        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)
        await pilot.pause(0.1)

        assert says_nothing_matches(app)
        assert sent(scene, "mail.search") == 2

        await pilot.press("escape")
        await leaves(pilot, app, scene, [39, 38])


# ----------------------------------------------------------------------------
async def test_a_search_that_finds_nothing_says_so_and_is_left(scene):
    """Check 3. Break: show the words only after a delete, and this goes
    red."""
    scenery(scene, found=[])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await results(pilot, app, scene, [])
        await pilot.pause(0.1)

        assert says_nothing_matches(app)
        assert shown(app, "#status") == ""

        await pilot.press("escape")
        await leaves(pilot, app, scene, [41, 40, 39, 38])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["delete", "move"])
async def test_the_last_result_gone_singly_says_the_same(scene, how):
    """Check 4. Break: show the words for ``X`` alone, and this goes
    red."""
    scenery(scene, found=[41])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await results(pilot, app, scene, [41])

        if how == "delete":
            await pilot.press("delete")

        else:
            await pilot.press("m")
            await reach(pilot, app, MoveScreen)
            select = app.screen.query_one(MoveFolder)
            await settle(pilot, lambda: select.expanded)
            await pilot.press("a", "r", "c", "enter")

        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)
        await pilot.pause(0.1)

        assert says_nothing_matches(app)

        await pilot.press("escape")
        await leaves(pilot, app, scene, [40, 39, 38])


# ----------------------------------------------------------------------------
async def test_escape_goes_from_the_message_to_the_list_then_leaves(scene):
    """Check 5. Break: leave the search from the message, and this goes
    red."""
    scenery(scene, found=[41, 40])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await results(pilot, app, scene, [41, 40])
        await shows(pilot, app, 41)
        await pilot.press("enter")
        await settle(pilot, lambda: app.focused.id == "reader")
        await pilot.press("escape")
        await settle(pilot, lambda: app.focused is mail.query_one(DataTable))
        await pilot.pause(0.1)

        assert sent(scene, "mail.search") == 2

        await pilot.press("escape")
        await leaves(pilot, app, scene, [41, 40, 39, 38])


# ----------------------------------------------------------------------------
async def test_escape_in_the_tree_leaves_the_search_for_the_list(scene):
    """Break: leave only from the list, and this goes red."""
    scenery(scene, found=[41])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await results(pilot, app, scene, [41])
        await shows(pilot, app, 41)
        mail.query_one("#tree").focus()
        await pilot.pause()
        await pilot.press("escape")
        await leaves(pilot, app, scene, [41, 40, 39, 38])


# ----------------------------------------------------------------------------
async def test_leaving_for_an_empty_folder_goes_to_the_list_too(scene):
    """The results were all the folder held. Break: move the focus only
    where there is mail to list, and this goes red."""
    scenery(scene, found=[41, 40, 39, 38])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await results(pilot, app, scene, [41, 40, 39, 38])
        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)
        mail.query_one("#tree").focus()
        await pilot.pause()
        await pilot.press("escape")
        await settle(pilot, lambda: shown(app, "#empty-words") == EMPTY)
        await idle(pilot, app)

        assert scene.params("mail.search")[-1] == FOLDER_ONLY
        assert app.focused is mail.query_one(DataTable)


# ----------------------------------------------------------------------------
async def test_escape_with_no_search_sends_nothing(scene):
    """Check 6, and an empty plain folder's words are the list pane's.
    Break: list the folder again on every Escape, and this goes red."""
    scenery(scene, listing={**listing(), "messages": []})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: sent(scene, "mail.search") == 1)
        await settle(pilot, lambda: shown(app, "#empty-words") == EMPTY)
        await idle(pilot, app)

        assert shown(app, "#body") == ""
        assert not app.screen.query_one("#empty-ways").display

        await pilot.press("escape")
        await pilot.pause(0.2)

        assert sent(scene, "mail.search") == 1
        assert "nothing to go back to" in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_each_button_does_what_its_key_does(scene):
    """Check 7. Break: leave a button's press unanswered, and this goes
    red."""
    scenery(scene, found=[])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await results(pilot, app, scene, [])
        await pilot.pause(0.1)
        await pilot.click(offset=line_of(app, "Change the search"))
        await reach(pilot, app, FindScreen)

        assert app.screen.asked["filter"]

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert sent(scene, "mail.search") == 2

        await pilot.click(offset=line_of(app, "Show the whole folder"))
        await leaves(pilot, app, scene, [41, 40, 39, 38])


# ----------------------------------------------------------------------------
async def test_the_menu_leaves_a_search_only_while_results_are_listed(scene):
    """Check 8. Break: list the entry over a plain folder, and this goes
    red."""
    scenery(scene, found=[41])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await start(pilot, app)
        await open_menu(pilot, app, "alt+s", "Search")

        assert not any("Leave the search" in line for line in entries(app))
        assert mail.check_action("leave_search", ()) is False

        await pilot.press("escape")
        await closed(pilot, app)
        await find(pilot, app, sender="github")
        await settle(pilot, lambda: uids(app) == [41] and not mail.busy)
        await shows(pilot, app, 41)

        assert mail.check_action("leave_search", ()) is True

        await open_menu(pilot, app, "alt+s", "Search")

        assert entry(app, "Leave the search").rstrip().endswith("Esc")

        while not entry(app, "Leave the search").startswith(">"):
            await pilot.press("down")

        await pilot.press("enter")
        await closed(pilot, app)
        await leaves(pilot, app, scene, [41, 40, 39, 38])

        assert mail.check_action("leave_search", ()) is False


# ----------------------------------------------------------------------------
async def test_the_command_list_leaves_a_search_only_while_in_one(scene):
    """Check 8's other half: ``Ctrl+P`` lists it with its key while
    results are listed, and not over a plain folder; no other command
    without a key joins it. Break: leave the entry to the commands with a
    key, or let every one without into the list, and this goes red."""
    scenery(scene, found=[41])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)

        assert "Leave the search" not in await listed(pilot, app)

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await find(pilot, app, sender="github")
        await settle(pilot, lambda: uids(app) == [41])
        await idle(pilot, app)
        await shows(pilot, app, 41)
        offered = await listed(pilot, app)

        assert "Leave the search" in offered
        assert "Open folder" not in offered
        assert "Previous message" not in offered

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await listed(pilot, app, "leave the search")

        assert "Key: Esc" in screen_text(app)

        await pilot.press("enter")
        await leaves(pilot, app, scene, [41, 40, 39, 38])


# ----------------------------------------------------------------------------
async def test_the_status_line_says_results_are_listed(scene):
    """Before the words that there may be more. Break: say it after them,
    or not at all, and this goes red."""
    scenery(scene, found=[41, 40], listing={**listing(), "more": True})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await start(pilot, app)

        assert RESULTS not in shown(app, "#status")

        await find(pilot, app, sender="github")
        await settle(pilot, lambda: uids(app) == [41, 40] and not mail.busy)

        assert shown(app, "#status").startswith(RESULTS)
        assert "there may be more" in shown(app, "#status")
        assert f"INBOX.Lists  1 of 2  {RESULTS}" in screen_text(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("found", [[41, 40], []], ids=["results", "none"])
async def test_a_search_not_left_is_still_there(scene, found):
    """Check 9: refused, the usual popup, and then everything as it was;
    Escape tries again. Break: forget the search as soon as leaving it is
    asked, and this goes red."""
    scenery(
        scene,
        found=found,
        refuse="mail.search",
        refuse_from=3,
        refuse_until=3,
        refusal_message="the folder is gone",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await results(pilot, app, scene, found)
        asked = mail.searched
        await pilot.press("escape")
        _heading, lines = await error_popup(pilot, app)

        assert "the folder is gone" in " ".join(lines)
        assert lines[-1] == "Close this, then Esc tries again."

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await idle(pilot, app)
        await pilot.pause(0.1)

        assert uids(app) == found
        assert mail.searched == asked
        assert mail.check_action("search_again", ()) is True
        assert found or says_nothing_matches(app)

        await pilot.press("escape")
        await settle(pilot, lambda: uids(app) == [41, 40, 39, 38])

        assert scene.params("mail.search")[-1] == FOLDER_ONLY


# ----------------------------------------------------------------------------
async def test_leaving_stopped_keeps_the_search(scene):
    """Escape again while the folder is on its way. Break: put the search
    back only where leaving is refused, and this goes red."""
    scenery(scene, found=[41], hold="mail.search", hold_from=3)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await results(pilot, app, scene, [41])
        await shows(pilot, app, 41)
        asked = mail.searched
        await pilot.press("escape")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await settle(
            pilot,
            lambda: "Listing 'INBOX.Lists' ..." in shown(app, "#status"),
        )
        await pilot.press("escape")
        await settle(pilot, lambda: not mail.busy)
        await pilot.pause(0.1)

        assert uids(app) == [41]
        assert mail.searched == asked
        assert mail.check_action("leave_search", ()) is True


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("ending", ["refused", "stopped"])
async def test_a_search_not_made_is_not_one_to_leave(scene, ending):
    """Check 10: over a plain folder's list, a search refused or stopped
    leaves nothing to leave. Break: tell a search by what was last asked,
    and this goes red."""
    changes = (
        {
            "refuse": "mail.search",
            "refuse_from": 2,
            "refusal_message": "no such header",
        }
        if ending == "refused"
        else {"hold": "mail.search", "hold_with": "filter"}
    )
    scenery(scene, **changes)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await start(pilot, app)
        await find(pilot, app, sender="github")
        await settle(pilot, lambda: sent(scene, "mail.search") == 2)

        if ending == "refused":
            await reach(pilot, app, ErrorScreen)

        else:
            await settle(
                pilot, lambda: scene.seen().get("held") == "mail.search"
            )

        await pilot.press("escape")
        await idle(pilot, app)
        await pilot.pause(0.1)

        assert uids(app) == [41, 40, 39, 38]
        assert "filter" in (mail.searched or {})
        assert mail.check_action("leave_search", ()) is False
        assert RESULTS not in shown(app, "#status")

        await pilot.press("escape")
        await pilot.pause(0.2)

        assert sent(scene, "mail.search") == 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW], ids=["80x24", "60x20"])
@pytest.mark.parametrize("tree", ["shown", "hidden"])
@pytest.mark.parametrize("side", [False, True], ids=["stacked", "side"])
@pytest.mark.parametrize("folder", ["INBOX.Lists", LONG], ids=["", "long"])
async def test_the_empty_results_are_readable(scene, size, tree, side, folder):
    """Check 11: every word and both buttons whole, in the list pane,
    at each size, the tree shown and hidden. Break: keep the buttons on
    one line at 60 columns, or the blank line over them in a short pane,
    and this goes red."""
    scenery(scene, found=[], listing={**listing(), "folder": folder})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await results(pilot, app, scene, [])

        if tree == "hidden":
            await pilot.press("t")

        if side:
            await pilot.press("v")

        await pilot.pause(0.2)
        mail = app.screen
        pane = mail.query_one("#list-pane").region
        drawn = [
            line[pane.x : pane.right]
            for line in screen_text(app).splitlines()[pane.y : pane.bottom]
        ]
        said = " ".join(" ".join(drawn).split())

        # A long name is broken across lines, so read without spaces.
        nothing = NOTHING.replace("INBOX.Lists", folder).replace(" ", "")

        assert nothing in said.replace(" ", ""), "\n".join(drawn)
        assert SHOW.replace("  ", " ") in said, "\n".join(drawn)
        assert CHANGE.replace("  ", " ") in said, "\n".join(drawn)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW], ids=["80x24", "60x20"])
@pytest.mark.parametrize("tree", ["shown", "hidden"])
@pytest.mark.parametrize("folder", ["INBOX.Lists", LONG], ids=["", "long"])
async def test_the_status_line_is_readable_with_results(
    scene, size, tree, folder
):
    """Check 11's other half: the words whole, however long the folder's
    name. Break: put the count of the folder's mail first, or word it
    longer, and this goes red."""
    scenery(scene, found=[41, 40], listing={**listing(), "folder": folder})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await results(pilot, app, scene, [41, 40])

        if tree == "hidden":
            await pilot.press("t")
            await pilot.pause(0.2)

        assert RESULTS in screen_text(app)


# ----------------------------------------------------------------------------
async def test_the_search_changed_from_the_empty_state_is_the_one_made(scene):
    """``/`` opens on the search that found nothing."""
    scenery(scene, found=[])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await results(pilot, app, scene, [])
        form = await open_find(pilot, app)

        assert "filter" in form.asked
