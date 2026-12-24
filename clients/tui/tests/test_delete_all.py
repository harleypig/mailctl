"""Deleting every listed message where more match than are listed (#635),
against the stub, and the count once against the real API. The operator:
delete all "should" offer the matches the list does not hold too. The
checks are the design's, by number."""

import json

import pytest
from conftest import find, reach, settle
from mailctl_tui import render, screens
from mailctl_tui.matches import RadioChoice
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import (
    DeleteScopeScreen,
    DeleteScreen,
    Scope,
)
from mailctl_tui.screens import MailScreen
from test_app import PasswordScreen
from test_delete import (
    FOLDERS,
    SMALL,
    at_rest,
    idle,
    popup_text,
    scenery,
    sent,
    uids,
)
from test_flow import cancelled, error_popup, shown
from test_follow import listing, message
from test_legibility import text
from test_real_api import GITHUB_MAIL, PASSWORD_KEYS, real_api
from textual.widgets import Button, DataTable, Input
from whole_file import write_whole

NARROW = (60, 20)
LONG = "INBOX." + "Customers.Northern-Region." * 4 + "Correspondence"


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def held(total: int, folder: str = "INBOX.Lists") -> dict:
    """A folder of ``total`` messages, their UIDs from ``total`` down."""
    first = listing()["messages"][0]

    return {
        **listing(),
        "folder": folder,
        "messages": [{**first, "uid": uid} for uid in range(total, 0, -1)],
    }


# ----------------------------------------------------------------------------
def scene_of(scene, total: int = 45, page: int = 20, **changes) -> None:
    scenery(
        scene,
        **{
            "listing": held(total),
            "page": page,
            "messages": {},
            "message": message(total),
            **changes,
        },
    )


# ----------------------------------------------------------------------------
async def ready(pilot, app, scene, page: int = 20, search=True) -> None:
    """Mail with ``page`` messages listed: a search's, or the folder's."""
    await settle(
        pilot,
        lambda: (
            isinstance(app.screen, MailScreen)
            and app.screen.is_mounted
            # An empty list looks the same before it is read.
            and bool(app.screen.listing)
            and len(uids(app)) == page
        ),
    )
    await at_rest(pilot, app)

    if search:
        form = await find(pilot, app, sender="github")
        mail = app.mail_screen()
        await settle(pilot, lambda: mail.listed is form.asked)
        await at_rest(pilot, app)

    app.screen.query_one(DataTable).focus()


# ----------------------------------------------------------------------------
async def asked(pilot, app) -> DeleteScopeScreen:
    await pilot.press("X")
    await reach(pilot, app, DeleteScopeScreen)
    await pilot.pause()

    return app.screen


# ----------------------------------------------------------------------------
async def choose_all(pilot, popup) -> None:
    await pilot.press("down", "enter")
    await settle(pilot, lambda: popup.chosen == "all")
    await pilot.pause()


# ----------------------------------------------------------------------------
def words(app) -> str:
    """What is drawn, its lines run together and the boxes left out."""
    return " ".join(text(app).replace("│", " ").split())


# ----------------------------------------------------------------------------
def executed(scene) -> list[dict]:
    return scene.params("mail.delete.execute")


# ----------------------------------------------------------------------------
async def nothing_sent(pilot, scene) -> None:
    """Both plans dropped and neither carried out."""
    await settle(pilot, lambda: sent(scene, "plan.discard") >= 2)

    planned = sent(scene, "mail.delete.plan")
    dropped = {each["plan_id"] for each in scene.params("plan.discard")}

    assert dropped == {f"d-{n + 1}" for n in range(planned)}
    assert executed(scene) == []


# ############################################################################
# To the trash folder
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("search", [True, False], ids=["search", "folder"])
async def test_one_popup_counts_them_and_y_takes_those_listed(scene, search):
    """Checks 1 and 2, and the folder's own words: the count is a search
    with no limit and no message text; ``y`` alone deletes only those
    listed; the note says how many are left, and the next are listed.
    Break: start on All, or leave the list as it was, and this goes
    red."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=search)
        popup = await asked(pilot, app)

        assert scene.params("mail.search")[-1] == {
            **app.mail_screen().listed,
            "folder": "INBOX.Lists",
            "limit": None,
            "previews": False,
        }
        assert popup.chosen == "listed"

        drawn = words(app)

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
        assert search or "match" not in popup_text(app)
        assert (
            "Press y to move the 20 listed to 'Deleted Items', or Close to "
            "keep them." in drawn
        )
        assert "Move 20 y" in drawn
        assert "limit" not in drawn

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == list(range(25, 5, -1)))
        await idle(pilot, app)

        assert scene.params("mail.delete.plan")[0]["uids"] == list(
            range(45, 25, -1)
        )
        assert executed(scene) == [{"plan_id": "d-1"}]
        assert scene.params("plan.discard") == [{"plan_id": "d-2"}]
        assert (
            "Moved 20 messages to Deleted Items. "
            + ("25 more match." if search else "25 are left.")
        ) in shown(app, "Notice")
        assert ("filter" in scene.params("mail.search")[-1]) is search


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("search", [True, False], ids=["search", "folder"])
async def test_all_of_them_go_in_one_run(scene, search):
    """Check 3. Break: carry out the listed plan whatever is chosen, and
    this goes red."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=search)
        popup = await asked(pilot, app)
        await choose_all(pilot, popup)

        assert "Press y to move all 45 to 'Deleted Items'" in words(app)
        assert "Move all 45 y" in words(app)
        assert executed(scene) == []

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)
        await settle(pilot, lambda: bool(shown(app, "#empty-words")), tries=40)

        assert scene.params("mail.delete.plan")[1] == {
            "folder": "INBOX.Lists",
            "uids": list(range(45, 0, -1)),
            "uidvalidity": 1700,
        }
        assert executed(scene) == [{"plan_id": "d-2"}]
        assert "Moved 45 messages to Deleted Items." in shown(app, "Notice")
        assert shown(app, "#empty-words").startswith(
            "Nothing in 'INBOX.Lists' matches"
            if search
            else "'INBOX.Lists' is empty."
        )


# ----------------------------------------------------------------------------
async def test_with_every_match_listed_nothing_is_counted(scene):
    """Check 4: ``more`` is false. Break: count always, and this goes
    red."""
    scene_of(scene, total=20)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        searches = sent(scene, "mail.search")
        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)

        assert sent(scene, "mail.search") == searches
        assert sent(scene, "mail.delete.plan") == 1


# ----------------------------------------------------------------------------
async def test_all_over_the_limit_is_said_only_while_it_is_chosen(scene):
    """Check 6: no popup of the limit's own, and nothing carried out
    before ``y``. Break: say it for the listed, or ask in a popup first,
    and this goes red."""
    scene_of(scene, total=620)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)

        assert "at most" not in words(app)

        await choose_all(pilot, popup)

        assert (
            "mailctl deletes at most 500 in one run; this choice raises "
            "that for this run. Press y to move all 620" in words(app)
        )
        assert scene.params("mail.delete.plan")[-1]["max_messages"] == 620

        await pilot.press("up", "space")
        await settle(pilot, lambda: popup.chosen == "listed")
        await pilot.pause()

        assert "at most" not in words(app)
        assert executed(scene) == []


# ----------------------------------------------------------------------------
async def test_with_both_over_the_limit_neither_is_chosen(scene):
    """Check 7. Break: start on the listed, and this goes red."""
    scene_of(scene, total=620, page=510)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, page=510)
        popup = await asked(pilot, app)

        assert "(•)" not in text(app)
        assert (
            "Choose which to delete. mailctl deletes at most 500 in one run; "
            "either choice raises that for this run." in words(app)
        )
        assert "Move" not in words(app).split("Choose which")[1]

        await pilot.press("y", "Y")
        await pilot.pause(0.1)

        assert app.screen is popup
        assert executed(scene) == []

        # The first is where the keys start, never the last.
        await pilot.press("enter")
        await settle(pilot, lambda: popup.chosen == "listed")
        await pilot.press("y")
        await settle(pilot, lambda: len(uids(app)) == 110)

        assert executed(scene) == [{"plan_id": "d-1"}]


# ############################################################################
# For good
# ############################################################################


# ----------------------------------------------------------------------------
async def test_those_listed_go_for_good_on_a_capital_y(scene):
    """Check 8. Break: take ``y`` for it, and this goes red."""
    scene_of(scene, delete_mode="discard")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)

        assert (
            "Press capital Y to delete the 20 listed for good, or Close to "
            "keep them. They cannot be brought back. A lower-case y does "
            "nothing." in words(app)
        )
        assert not popup.query_one("#delete", Button).display
        assert not popup.query_one("#scope-typed-row").display

        await pilot.press("y", "enter")
        await pilot.pause(0.1)

        assert app.screen is popup
        assert executed(scene) == []

        await pilot.press("Y")
        await settle(pilot, lambda: uids(app) == list(range(25, 5, -1)))

        assert executed(scene) == [{"plan_id": "d-1"}]
        assert "Deleted 20 messages for good. 25 more match." in shown(
            app, "Notice"
        )


# ----------------------------------------------------------------------------
async def test_all_for_good_takes_the_count_and_then_a_capital_y(scene):
    """Check 9. Break: take ``Y`` without the count, or a wrong one, and
    this goes red."""
    scene_of(scene, listing={**held(45), "folder": "Deleted Items"})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)
        await choose_all(pilot, popup)
        field = popup.query_one("#scope-typed", Input)
        await settle(pilot, lambda: app.focused is field)

        assert "Type 45, then press capital Y to delete them all" in words(app)
        assert "Type 45 to confirm:" in words(app)
        assert not popup.query_one("#delete", Button).display

        for typed in ("", "44", "4"):
            field.value = typed
            await pilot.pause()
            await pilot.press("enter", "y")
            await pilot.pause(0.1)

            assert "Type 45 first." not in words(app)

            await pilot.press("Y")
            await pilot.pause(0.1)

            assert app.screen is popup, typed
            assert "Type 45 first." in words(app), typed
            assert executed(scene) == [], typed

        await pilot.press("5")
        await settle(pilot, lambda: "Type 45 first." not in words(app))
        await pilot.press("enter", "y")
        await pilot.pause(0.1)

        assert field.value == "45"
        assert executed(scene) == []

        await pilot.press("Y")
        await settle(pilot, lambda: uids(app) == [])

        assert executed(scene) == [{"plan_id": "d-2"}]


# ############################################################################
# Closing, stopping and the mouse
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["escape", "n", "#close"])
@pytest.mark.parametrize("place", ["listed", "all", "field"])
async def test_closing_deletes_nothing_and_drops_both_plans(scene, how, place):
    """Check 10, from each choice and from the count's field. Break: drop
    only one plan, or type the ``n``, and this goes red."""
    scene_of(scene, delete_mode="discard" if place == "field" else "trash")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)

        if place != "listed":
            await choose_all(pilot, popup)

        if place == "field":
            await settle(pilot, lambda: isinstance(app.focused, Input))
            await pilot.press("4", "5")

        if how == "#close":
            await pilot.click(how)

        else:
            await pilot.press(how)

        await idle(pilot, app)
        await nothing_sent(pilot, scene)

        assert "Nothing was deleted." in shown(app, "Notice")
        assert uids(app) == list(range(45, 25, -1))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["", "result"], ids=["stopped", "too late"])
async def test_escape_stops_the_count(scene, answer):
    """Check 11: the wait is seen, Escape ends it, and the note says
    nothing was deleted, even where the count had been made. Break: go on
    to the popup, and this goes red."""
    scene_of(
        scene, hold="mail.search", hold_with="previews", cancel_answer=answer
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await pilot.press("X")
        await settle(
            pilot,
            lambda: "Counting ..." in shown(app, "#status"),
        )
        await pilot.press("escape")
        await settle(pilot, lambda: len(cancelled(scene)) == 1)
        await settle(
            pilot, lambda: shown(app, "Notice") == "Nothing was deleted."
        )

        assert isinstance(app.screen, MailScreen)
        assert sent(scene, "mail.delete.plan") == 0
        assert uids(app) == list(range(45, 25, -1))


# ----------------------------------------------------------------------------
async def test_escape_while_planning_drops_the_plan_already_made(scene):
    """The first plan waits while the second is made. Break: leave it, and
    this goes red."""
    scene_of(scene, hold="mail.delete.plan", hold_from=2)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await pilot.press("X")
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.delete.plan"
        )
        await pilot.press("escape")
        await settle(
            pilot,
            lambda: scene.params("plan.discard") == [{"plan_id": "d-1"}],
        )
        await idle(pilot, app)

        assert executed(scene) == []


# ----------------------------------------------------------------------------
async def test_by_mouse_alone(scene):
    """Check 15. Break: leave the button unclickable, and this goes
    red."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)
        every = popup.query_one("#scope", RadioChoice).options["all"]
        await pilot.click(every)
        await settle(pilot, lambda: popup.chosen == "all")
        await pilot.pause()
        await pilot.click("#delete")
        await settle(pilot, lambda: uids(app) == [])

        assert executed(scene) == [{"plan_id": "d-2"}]


# ----------------------------------------------------------------------------
async def test_enter_never_deletes(scene):
    """Wherever Tab takes it. Break: let the button take the focus, and
    this goes red."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)

        for tabs in range(4):
            popup = await asked(pilot, app)
            await pilot.press(*["tab"] * tabs, "enter")
            await pilot.pause(0.1)

            assert executed(scene) == [], tabs

            if app.screen is popup:
                await pilot.press("escape")

            await idle(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("total", [45, 20], ids=["the choice", "as ever"])
async def test_quitting_over_the_popup_ends_quietly(scene, total):
    """Break: have the ended wait lay the list out again, and the worker
    fails on a screen already taken down: this goes red."""
    scene_of(scene, total=total)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await pilot.press("X")
        await settle(
            pilot,
            lambda: isinstance(app.screen, DeleteScopeScreen | DeleteScreen),
        )
        await pilot.pause()
        # Leaving the run ends the app as quitting does, the popup up.

    assert executed(scene) == []


# ############################################################################
# What changes in between, and what fails
# ############################################################################


# ----------------------------------------------------------------------------
async def test_mail_that_arrives_after_the_count_is_kept(scene):
    """Check 12. Break: plan the folder rather than its messages, and this
    goes red."""
    new = {**held(1)["messages"][0], "uid": 99}
    scene_of(scene, arrives={"from": 4, "message": new})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)

        assert sent(scene, "mail.search") == 3

        await choose_all(pilot, popup)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [99])


# ----------------------------------------------------------------------------
async def test_one_gone_after_the_count_is_counted_again_once(scene):
    """Check 13, the plan of all refused once. Break: give up at once, or
    leave the first plan, and this goes red."""
    scene_of(
        scene,
        refuse="mail.delete.plan",
        refuse_from=2,
        refuse_until=2,
        refusal_message="no message with uid 7",
        refusal_code="no_such_message",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await asked(pilot, app)
        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)

        assert sent(scene, "mail.search") == 4
        assert sent(scene, "mail.delete.plan") == 4
        assert scene.params("plan.discard") == [{"plan_id": "d-1"}]


# ----------------------------------------------------------------------------
async def test_one_gone_twice_is_said_and_nothing_deleted(scene):
    """Check 13's second half. Break: count for ever, and this goes
    red."""
    scene_of(
        scene,
        refuse="mail.delete.plan",
        refusal_message="no message with uid 45",
        refusal_code="no_such_message",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await pilot.press("X")
        _heading, lines = await error_popup(pilot, app)

        assert "no message with uid 45" in lines[0]
        assert "the list is read again" in lines[1]

        # Two counts, then the list again.
        await settle(pilot, lambda: sent(scene, "mail.search") == 5)

        assert sent(scene, "mail.delete.plan") == 2
        assert executed(scene) == []


# ----------------------------------------------------------------------------
async def test_a_count_that_fails_is_said_and_nothing_deleted(scene):
    """Never those listed instead. Break: fall back to them, and this goes
    red."""
    scene_of(
        scene,
        refuse="mail.search",
        refuse_from=3,
        refuse_until=3,
        refusal_message="the search was refused",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await pilot.press("X")
        heading, lines = await error_popup(pilot, app)

        assert heading == "Delete all listed"
        assert "the search was refused" in lines[0]

        await pilot.press("escape")
        await idle(pilot, app)

        assert sent(scene, "mail.delete.plan") == 0
        assert len(uids(app)) == 20


# ----------------------------------------------------------------------------
async def test_a_failure_part_way_says_some_may_be_gone(scene):
    """Break: say nothing of it, or leave the list, and this goes red."""
    scene_of(scene, refuse="mail.delete.execute", refusal_message="it stopped")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await asked(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)

        assert "Some of the messages may already be gone" in popup_text(app)

        await settle(pilot, lambda: sent(scene, "mail.search") == 4)


# ----------------------------------------------------------------------------
async def test_a_refused_search_is_never_what_is_deleted(scene):
    """Check 14: the list is still the folder's, so the count and the list
    read after it are too. Break: count by the last search asked for, and
    this goes red."""
    scene_of(
        scene,
        refuse="mail.search",
        refuse_from=2,
        refuse_until=2,
        refusal_message="the search was refused",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=False)
        await find(pilot, app, sender="github")
        await error_popup(pilot, app)
        await pilot.press("escape")
        await idle(pilot, app)

        assert "filter" in scene.params("mail.search")[-1]

        await asked(pilot, app)

        assert "'INBOX.Lists' holds 45 messages." in words(app)
        assert "filter" not in scene.params("mail.search")[-1]

        await pilot.press("y")
        await settle(pilot, lambda: sent(scene, "mail.search") == 4)

        assert "filter" not in scene.params("mail.search")[-1]


# ############################################################################
# The size, and the real API
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW])
@pytest.mark.parametrize("mode", ["trash", "discard"])
@pytest.mark.parametrize("search", [True, False], ids=["search", "folder"])
async def test_it_all_fits_over_the_limit_in_a_long_folder(
    scene, size, mode, search
):
    """Check 16, at its tallest. Break: show the folder's name whole, and
    this goes red."""
    folders = [
        {**FOLDERS["folders"][0], "name": LONG},
        {**FOLDERS["folders"][1], "name": f"{LONG}.Deleted"},
    ]
    scene_of(
        scene,
        listing=held(1374, LONG),
        page=1000,
        delete_mode=mode,
        folders={**FOLDERS, "folders": folders},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app, scene, page=1000, search=search)
        popup = await asked(pilot, app)

        for keys, chosen in (
            ((), ""),
            (("enter",), "listed"),
            (("down",), ""),
        ):
            await pilot.press(*keys)
            await settle(pilot, lambda c=chosen: not c or popup.chosen == c)
            await pilot.pause()
            drawn = words(app)

            assert "Delete messages" in drawn
            assert "1000 messages are listed." in drawn
            assert "The 1000 listed" in drawn
            assert "All 1374" in drawn
            assert "374 not listed" in drawn
            assert "Close Esc" in drawn

        await pilot.press("enter")
        await settle(pilot, lambda: popup.chosen == "all")
        await pilot.pause(0.1)
        drawn = words(app)

        assert "1000 messages are listed." in drawn
        assert "Close Esc" in drawn

        if mode == "discard":
            await pilot.press("Y")
            await pilot.pause(0.1)

            assert "They cannot be brought back." in words(app)
            assert "Type 1374 to confirm:" in words(app)
            assert "Type 1374 first." in words(app)

        else:
            assert "or Close to keep them." in drawn
            await settle(pilot, lambda: "Move all 1374 y" in words(app))


# ----------------------------------------------------------------------------
def scopes(listed: int, total: int, limit=None, **plan) -> tuple[Scope, Scope]:
    """The two choices as mailctl would plan them, for good unless the
    ``plan`` says otherwise."""
    plan = {"folder": LONG, "discard": True, **plan}

    return (
        Scope("d-1", {**plan, "count": listed}, total - listed),
        Scope("d-2", {**plan, "count": total}, 0, limit),
    )


# ----------------------------------------------------------------------------
async def put_up(pilot, app, popup) -> None:
    await settle(pilot, lambda: isinstance(app.screen, MailScreen))
    await idle(pilot, app)
    app.push_screen(popup)
    await reach(pilot, app, DeleteScopeScreen)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("search", [True, False], ids=["search", "folder"])
async def test_the_tallest_popup_fits_at_60_columns(scene, search):
    """Checks 17, 18 and 23: five digits, for good, all chosen, over the
    limit. Break: give the count's row its line above again and lengthen
    the choice, and this goes red."""
    scene_of(scene)
    app = scene.app()
    popup = DeleteScopeScreen(*scopes(20, 12345, 500), search)
    every = (
        "All 12345 that match, 12325 not listed"
        if search
        else "All 12345 in the folder, 12325 not listed"
    )

    async with app.run_test(size=NARROW) as pilot:
        await put_up(pilot, app, popup)
        await settle(pilot, lambda: f"( ) {every} " in text(app))

        assert "Delete messages" in text(app)

        await choose_all(pilot, popup)
        await pilot.press("Y")
        await settle(pilot, lambda: "Type 12345 first." in text(app))
        await settle(pilot, lambda: "Close  Esc" in text(app))
        drawn = words(app)

        assert f"(•) {every} " in text(app)
        assert "( ) The 20 listed" in drawn
        assert (
            "mailctl deletes at most 500 in one run; this choice raises that "
            "for this run. Type 12345, then press capital Y to delete them "
            "all for good, or Close to keep them. They cannot be brought "
            "back." in drawn
        )
        assert "Type 12345 to confirm: ║" in text(app)
        assert "Delete messages" in text(app)
        assert popup.query_one("#scope-typed-row").styles.margin.top == 0


# ----------------------------------------------------------------------------
async def test_a_count_typed_never_outlives_its_choice(scene):
    """Check 19, a wrong count and then the right one. Break: keep the
    field as it was, and this goes red."""
    scene_of(scene, delete_mode="discard")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        popup = await asked(pilot, app)
        field = popup.query_one("#scope-typed", Input)

        for typed in ("44", "45"):
            await choose_all(pilot, popup)
            await settle(pilot, lambda: app.focused is field)

            if typed == "44":
                await pilot.press("Y")
                await settle(pilot, lambda: "Type 45 first." in words(app))

            await pilot.press(*typed)
            await settle(pilot, lambda t=typed: field.value == t)

            if typed == "44":
                await pilot.press("Y")
                await settle(pilot, lambda: "Type 45 first." in words(app))

            await pilot.press("shift+tab", "up", "enter")
            await settle(pilot, lambda: popup.chosen == "listed")
            await choose_all(pilot, popup)
            await settle(pilot, lambda: app.focused is field)

            assert field.value == ""
            assert "Type 45 first." not in words(app)

            await pilot.press("Y")
            await settle(pilot, lambda: "Type 45 first." in words(app))

            assert app.screen is popup
            assert executed(scene) == []

            await pilot.press("shift+tab", "up", "enter")
            await settle(pilot, lambda: popup.chosen == "listed")
            # Empty all along, so no change of the field takes it away.
            await choose_all(pilot, popup)

            assert "Type 45 first." not in words(app)

            await pilot.press("shift+tab", "up", "enter")
            await settle(pilot, lambda: popup.chosen == "listed")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("size", "folder"), [(SMALL, LONG), (NARROW, "INBOX.Lists")]
)
@pytest.mark.parametrize("search", [True, False], ids=["search", "folder"])
async def test_the_count_says_how_to_stop_it_whole(
    scene, size, folder, search
):
    """Check 20, at 80 columns in a folder with a long name too. Break:
    name the folder in the wait, and this goes red."""
    scene_of(
        scene,
        listing=held(45, folder),
        hold="mail.search",
        hold_with="previews",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app, scene, search=search)
        await pilot.press("X")
        await settle(pilot, lambda: "Counting ..." in text(app))

        assert "Esc stops it" in text(app)

        await pilot.press("escape")
        await idle(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_note_of_what_is_left_is_whole_at_60_columns(scene):
    """Check 21. Break: say it at length, and this goes red."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await ready(pilot, app, scene, search=False)
        await asked(pilot, app)
        await pilot.press("y")
        await settle(
            pilot,
            lambda: (
                "Moved 20 messages to Deleted Items. 25 are left. "
                in text(app)
            ),
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "says"),
    [("X", "Couldn't delete them:"), ("delete", "Couldn't delete it:")],
)
async def test_a_failed_delete_says_how_many_it_was_of(scene, key, says):
    """Check 22. Break: say "it" of both, or "them", and this goes red."""
    scene_of(scene, refuse="mail.delete.execute", refusal_message="it stopped")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)

        if key == "X":
            await asked(pilot, app)
            await pilot.press("y")

        else:
            await pilot.press(key)

        await reach(pilot, app, ErrorScreen)

        lead = str(app.mail_screen().note_words)
        assert lead.startswith(says)
        assert (
            "Some of the messages may already be gone, so the list is read "
            "again." in popup_text(app)
        ) is (key == "X")


# ----------------------------------------------------------------------------
def test_one_listed_is_an_it():
    """Break: say "them" of one message."""
    for_good = DeleteScopeScreen(*scopes(1, 45), True)
    trash = DeleteScopeScreen(
        *scopes(1, 45, discard=False, destination="Trash"), True
    )

    assert for_good.lines[1][1] == (
        "Press capital Y to delete the 1 listed for good, or Close to keep "
        "it. It cannot be brought back. A lower-case y does nothing."
    )
    assert trash.lines[1][1] == (
        "Press y to move the 1 listed to 'Trash', or Close to keep it."
    )
    assert render.left_words(1, False) == "1 is left."


# ----------------------------------------------------------------------------
async def test_the_real_count_reads_no_message_text(tmp_path):
    """Against mailctl's own API, over 60 messages, 50 listed: the count's
    fetches ask for no message's text, where the list's did; and the one
    chosen is all that is written. Break: leave ``previews`` out of the
    count, and this goes red."""
    app = real_api(tmp_path)
    state = tmp_path / "state.json"
    given = json.loads(state.read_text(encoding="utf-8"))
    given["messages"] = {str(uid): GITHUB_MAIL for uid in range(1, 61)}
    given["marked"] = {"INBOX.Trash": "\\Trash"}
    write_whole(state, given)

    def fetched() -> list[list[str]]:
        return json.loads(state.read_text(encoding="utf-8")).get(
            "imap_fetches", []
        )

    def texts(fetches) -> list[str]:
        return [part for parts in fetches for part in parts if "TEXT" in part]

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: bool(uids(app)))
        await settle(
            pilot, lambda: bool(getattr(app.mail_screen(), "message", None))
        )
        await idle(pilot, app)
        before = fetched()
        listed = uids(app)
        await pilot.press("X")
        await reach(pilot, app, DeleteScopeScreen)
        counted = fetched()[len(before) :]

        assert counted
        assert texts(before)
        assert texts(counted) == []
        assert "holds 60 messages." in popup_text(app)

        await pilot.press("y")
        await idle(pilot, app)

    writes = json.loads(state.read_text(encoding="utf-8"))["imap_writes"]

    assert [write[0] for write in writes] == ["move"]
    assert sorted(writes[0][1]) == sorted(listed)
