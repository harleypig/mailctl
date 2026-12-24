"""Saving a filter where the user can see it, and applying a filter to
the mail already delivered (#584, #524), against the stub API.

Each test drives the real app with Pilot over the stub, and reads the
screen as drawn, or what the stub was sent.
"""

import copy
import re
from datetime import datetime

import pytest
from conftest import PLAN, SIZE, reach, settle
from mailctl_tui import render
from mailctl_tui.apply import ApplyScreen, FiltersApplyScreen
from mailctl_tui.frame import GatedCommands, MenuScreen, key_map
from mailctl_tui.popup import CeilingScreen, ErrorScreen, SetChangedScreen
from mailctl_tui.screens import AddScreen, MailScreen, PlanScreen
from mailctl_tui.sections import FiltersScreen
from test_filter_view import made
from test_flow import error_popup, open_form, open_plan, ready, shown
from test_form import RENAME_PLAN, RENAME_RESULT, open_edit
from test_menus import entries, open_menu, screen_text
from test_waits import cancel_ids, request_id
from test_wording import provider_words, words_on
from textual.command import CommandPalette
from textual.containers import VerticalScroll
from textual.widgets import Button, Checkbox, Input, Static

SMALL = (80, 24)

STILL_AT_WORK = "Not yet: waiting for mailctl; Esc stops it."
STOPPED_PART_WAY = "Stopped part way; some mail may have been changed."


# ############################################################################
# Saving is obvious
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_save_row_stays_on_screen_while_the_form_scrolls(scene):
    """At 80x24 the way to save is on screen with the cursor in the first
    field and with the form scrolled to its end. Break: put the row back
    inside the scrolling form and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        app.screen.query_one("#name").focus()
        await pilot.pause()
        top = screen_text(app)

        form = app.screen.query_one(VerticalScroll)
        form.scroll_end(animate=False)
        await pilot.pause()
        bottom = screen_text(app)

        assert form.max_scroll_y > 0

    # Above the band: the line, the tip row and the status line.
    for text in (top, bottom):
        row = text.splitlines()[-4]

        assert "Save filter  Ctrl+S" in row
        assert "Cancel  Esc" in row
        assert "Not saved yet." in row


# ----------------------------------------------------------------------------
async def test_the_save_command_is_named_for_what_it_does(scene):
    """The Filter menu and the command list name it Save filter...,
    with Ctrl+S, and nothing reads "Show what would change". Break: keep
    the old name in offer.COMMANDS and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        await open_menu(pilot, app, "alt+f", "Filter")
        menu = "\n".join(entries(app))

        assert "Save filter..." in menu
        assert "Ctrl+S" in menu
        assert "Show what would change" not in menu

        await pilot.press("escape")
        await settle(pilot, lambda: isinstance(app.screen, AddScreen))
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandPalette)
        await pilot.press(*"Save filter")
        await settle(pilot, lambda: "Save filter..." in screen_text(app))

        assert "Show what would change" not in screen_text(app)
        assert not isinstance(app.screen, MenuScreen)


# ############################################################################
# Applying a filter to mail already here
# ############################################################################


# ----------------------------------------------------------------------------
def apply_plan(
    count: int = 14,
    actions: dict | None = None,
    over: bool = False,
    changes: bool | None = None,
    searched: bool = True,
) -> dict:
    """A ``filter.apply.plan`` document over 'INBOX', as the API makes
    one by name: ``count`` messages, the first five listed."""
    messages = [
        {
            "uid": 100 + n,
            "received": f"2026-11-{n + 1:02d}T09:00:00",
            "size": 100,
            "flags": [],
            "has_attachments": False,
            "from": f"Shop {n} <ship@shop.example>",
            "subject": f"Order {n} has shipped",
            "folder": "INBOX",
        }
        for n in range(min(count, 5))
    ]
    mail = {
        "source": "INBOX",
        "uidvalidity": 9,
        "destination": "INBOX.GitHub",
        "flags": [],
        "discard": bool(actions and actions["discard"]),
        "moves": count,
        "copies": 0,
        "count": count,
        "held": [],
        "unidentified": [],
        "messages": messages,
    }

    return {
        "version": 2,
        "plan": {
            "command": "filter apply",
            "changes": bool(count) if changes is None else changes,
            "criteria": {},
            "actions": actions
            or {
                "fileinto": "INBOX.GitHub",
                "discard": False,
                "flags": [],
                "keep": False,
                "stop": None,
            },
            "folder": {"status": "exists", "folder": "INBOX.GitHub"},
            "max_messages": 500,
            "over_limit": over,
            "mail": mail if searched else None,
        },
    }


DELETES = {
    "fileinto": None,
    "discard": True,
    "flags": [],
    "keep": False,
    "stop": None,
}

DELETED = {
    "version": 2,
    "result": {
        "command": "filter apply",
        "source": "INBOX",
        "destination": "",
        "flagged": 0,
        "moved": 0,
        "deleted": 14,
        "copied": 0,
    },
}

APPLIED = {
    "version": 2,
    "result": {
        "command": "filter apply",
        "source": "INBOX",
        "destination": "INBOX.GitHub",
        "flagged": 0,
        "moved": 14,
        "deleted": 0,
        "copied": 0,
    },
}


# ----------------------------------------------------------------------------
async def saved(pilot, app) -> None:
    """A filter made from a message and saved on the server."""
    await open_plan(pilot, app)
    await pilot.press("y")
    await settle(
        pilot, lambda: getattr(app.screen, "state", None) == PlanScreen.SAVED
    )


# ----------------------------------------------------------------------------
async def planned(pilot, app, scene, number: int = 1) -> None:
    """Where to look chosen, and the ``number``th plan shown."""
    await pilot.press("enter")
    await settle(
        pilot,
        lambda: (
            len(scene.params("filter.apply.plan")) == number
            and app.screen.state == ApplyScreen.PLANNED
        ),
    )


# ----------------------------------------------------------------------------
async def test_apply_from_the_saved_result_plans_then_needs_y(scene):
    """Saved, Enter offers where to look; the plan is made by name, in the
    folder open in Mail; its count and effect come first, the button
    names them, and focus is on Back, so Enter goes back and sends no
    execute; y sends it once; Done is recorded on the notice line, and
    closing re-reads the folder in Mail. Break: focus the button that
    carries it out, and Enter moves mail, and this goes red."""
    scene.flow(apply_plans=[apply_plan()], apply_result=APPLIED)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await saved(pilot, app)

        assert "Enter applies it" in shown(app, "#plan-status")

        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await planned(pilot, app, scene)

        text = shown(app, "#apply-text").splitlines()

        assert text[0] == (
            "14 messages match in 'INBOX'. Applying moves them to "
            "'INBOX.GitHub'."
        )
        assert "Order 0 has shipped" in text[2]
        assert text[6] == "  ... and 10 more."
        assert str(app.screen.query_one("#apply-go", Button).label) == (
            "Move 14 messages  y"
        )
        assert app.focused is app.screen.query_one("#apply-back", Button)

        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.CHOOSE)

        assert scene.params("filter.apply.execute") == []

        await planned(pilot, app, scene, 2)
        searches = len(scene.params("mail.search"))
        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.DONE)

        assert shown(app, "#apply-text") == (
            "Done. 14 messages moved from 'INBOX' to 'INBOX.GitHub'."
        )
        assert re.fullmatch(
            r"\d\d:\d\d Done: 14 messages moved from 'INBOX' to "
            r"'INBOX.GitHub'\.",
            app.notice,
        )

        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot, lambda: len(scene.params("mail.search")) == searches + 1
        )

    assert scene.params("filter.apply.plan")[0] == {
        "name": "github",
        "folder": "INBOX.Lists",
    }
    assert scene.params("filter.apply.execute") == [{"plan_id": "a-2"}]
    assert scene.params("plan.discard") == [{"plan_id": "a-1"}]
    assert scene.params("mail.search")[-1] == {"folder": "Lists"}


# ----------------------------------------------------------------------------
async def test_apply_is_offered_on_filters_for_the_highlighted_filter(scene):
    """Filters offers it by x and in its menu; every folder is asked for
    by ``all_folders``. Break: leave x out of offer.COMMANDS and this
    goes red."""
    plan = apply_plan()
    plan["plan"] |= {
        "mail": None,
        "count": 14,
        "sources": [plan["plan"]["mail"]],
        "left_out": [{"folder": "Trash", "reason": "it is the trash"}],
    }
    scene.flow(apply_plans=[plan])
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: bool(app.screen.highlighted()))
        await open_menu(pilot, app, "alt+f", "Filter")
        menu = "\n".join(entries(app))

        assert "Apply to mail already here..." in menu

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        name = app.screen.highlighted()
        await pilot.press("x")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("end")
        await planned(pilot, app, scene)

        text = shown(app, "#apply-text")

        assert text.startswith(
            "14 messages match over 1 folders: 14 in 'INBOX'."
        )
        assert "  'Trash': it is the trash" in text

        await pilot.press("escape", "escape")
        await reach(pilot, app, FiltersScreen)

    assert scene.params("filter.apply.plan") == [
        {"name": name, "all_folders": True}
    ]
    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
async def from_the_save(pilot, app) -> None:
    """Where to look, after a filter is saved."""
    await saved(pilot, app)
    await pilot.press("enter")
    await reach(pilot, app, ApplyScreen)


# ----------------------------------------------------------------------------
async def from_filters(pilot, app) -> None:
    """Where to look, for the filter highlighted on Filters."""
    await ready(pilot, app)
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)
    await settle(pilot, lambda: bool(app.screen.highlighted()))
    await pilot.press("x")
    await reach(pilot, app, FiltersApplyScreen)


STARTS = {"after a save": from_the_save, "from Filters": from_filters}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("start", list(STARTS))
async def test_an_apply_that_discards_takes_the_count_then_y(scene, start):
    """From each place an apply is started (#632): the plan says mail is
    gone for good and what to type; the count goes in the field the focus
    starts on, and ``Y`` then carries it out from there. No button stands
    for that key. Break: refuse ``Y`` in the field, or show a button for
    it, and this goes red."""
    scene.flow(apply_plans=[apply_plan(actions=DELETES)], apply_result=DELETED)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await STARTS[start](pilot, app)
        await planned(pilot, app, scene)

        drawn = " ".join(screen_text(app).split())

        assert "Applying deletes them." in drawn
        assert "cannot bring a deleted message back" in drawn
        assert (
            "Type 14 below, then press capital Y to delete this mail for "
            "good, or Esc to keep it. A lower-case y does nothing."
        ) in drawn
        assert "Type 14 to confirm:" in drawn
        assert provider_words(words_on(app.screen)) == []
        assert app.focused is app.screen.query_one("#typed")

        await pilot.press("1", "4")
        await pilot.pause(0.1)

        assert app.screen.prompt_words == (
            "Capital Y deletes this mail for good; Esc keeps it."
        )
        assert [
            button.id for button in app.screen.query(Button) if button.display
        ] == ["apply-back"]
        assert scene.params("filter.apply.execute") == []

        await pilot.press("Y")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.DONE)

        assert "14 messages deleted" in shown(app, "#apply-text")

    assert scene.params("filter.apply.execute") == [{"plan_id": "a-1"}]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("keys", "state"),
    [
        (["y"], ApplyScreen.PLANNED),
        (["enter"], ApplyScreen.PLANNED),
        (["escape"], ApplyScreen.CHOOSE),
        (["shift+tab", "y"], ApplyScreen.PLANNED),
        (["tab", "enter"], ApplyScreen.CHOOSE),
    ],
    ids=["y", "enter", "escape", "y on Back", "enter on Back"],
)
async def test_the_right_count_without_a_capital_y_deletes_nothing(
    scene, keys, state
):
    """The count typed, ``y``, Enter and Escape still delete nothing.
    Break: take ``y`` or Enter for ``Y``, and this goes red."""
    scene.flow(apply_plans=[apply_plan(actions=DELETES)], apply_result=DELETED)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await from_the_save(pilot, app)
        await planned(pilot, app, scene)
        await pilot.press("1", "4", *keys)
        app.screen.query_one("#apply-go", Button).press()
        await pilot.pause(0.1)

        assert app.screen.state == state

        if keys[-1] == "y":
            assert shown(app, "Notice").endswith(
                "this deletes mail for good, so it takes a capital Y."
            )

    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("typed", ["", "1", "13", "140"])
@pytest.mark.parametrize("key", ["Y", "y"])
async def test_a_wrong_count_never_reaches_the_capital_y(scene, typed, key):
    """No count, or a wrong one, is refused, saying which to type, and
    ``Y`` does nothing. A plan made again asks for it afresh. Break: take
    ``Y`` with any count, or keep what was typed for the last plan, and
    this goes red."""
    scene.flow(apply_plans=[apply_plan(actions=DELETES)], apply_result=DELETED)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await from_the_save(pilot, app)
        await planned(pilot, app, scene)
        await pilot.press(*typed, key)
        await pilot.pause(0.1)

        assert app.screen.state == ApplyScreen.PLANNED
        assert shown(app, "Notice").endswith(
            "type 14 first to confirm deleting."
        )

        await pilot.press("escape")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.CHOOSE)
        await planned(pilot, app, scene, 2)

        assert app.screen.query_one("#typed", Input).value == ""

    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
async def test_no_list_of_commands_carries_a_discard_out(scene):
    """Enter on an entry of the Filter menu or of the command list would
    do without Shift what ``Y`` does, so neither offers it; the menu's own
    entry says which key does. The key map lists ``Y``. Break: give the
    command a menu, or list it with Ctrl+P, and this goes red."""
    scene.flow(apply_plans=[apply_plan(actions=DELETES)])
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await from_the_save(pilot, app)
        await planned(pilot, app, scene)
        await pilot.press("1", "4")
        await open_menu(pilot, app, "alt+f", "Filter")

        assert not any("Delete" in line for line in entries(app))

        await pilot.press("escape")
        await reach(pilot, app, ApplyScreen)

        listed = GatedCommands(app.screen).entries()
        names = {item.action for item, _target in listed}

        assert "replan" not in names
        assert "back" in names
        assert not {"apply", "apply_for_good"} & names

        rows = dict(dict(key_map(app, app.screen))["This screen"])

        assert rows["Y"] == "Delete the mail for good"

        await pilot.press("y")
        await pilot.pause(0.1)

        assert shown(app, "Notice") == (
            "y Carry out the plan: this deletes mail for good, so it takes "
            "a capital Y."
        )

    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
async def test_a_filter_that_deletes_but_discards_nothing_takes_y(scene):
    """What the plan says of the mail decides, not the filter's actions: a
    filter that deletes and keeps only marks its mail, and ``y`` carries it
    out, with ``Y`` doing nothing. Break: read ``actions`` for it, and this
    goes red."""
    plan = apply_plan(actions={**DELETES, "keep": True, "flags": ["\\Seen"]})
    plan["plan"]["mail"]["discard"] = False
    scene.flow(apply_plans=[plan], apply_result=APPLIED)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await from_the_save(pilot, app)
        await planned(pilot, app, scene)

        assert "Applying marks them read." in shown(app, "#apply-text")
        assert "capital" not in screen_text(app)

        await pilot.press("Y")
        await pilot.pause(0.1)

        assert app.screen.state == ApplyScreen.PLANNED
        assert scene.params("filter.apply.execute") == []

        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.DONE)

    assert scene.params("filter.apply.execute") == [{"plan_id": "a-1"}]


# ----------------------------------------------------------------------------
async def test_over_the_limit_raises_it_for_this_run_and_still_asks(scene):
    """Over the limit, the plan says so and offers l, which plans again
    with ``max_messages`` at the count; that plan still needs y."""
    scene.flow(
        apply_plans=[apply_plan(612, over=True), apply_plan(612)],
        apply_result=APPLIED,
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("enter")
        # The popup says it first (#584); closed, the plan still does.
        await reach(pilot, app, CeilingScreen)
        await pilot.press("escape")
        await reach(pilot, app, ApplyScreen)

        assert shown(app, "#apply-text").startswith(
            "612 messages match in 'INBOX'. mailctl changes at most 500 in "
            "one run, so as it stands this run would change none of them."
        )
        assert app.screen.query_one("#apply-go").has_class("hidden")

        await pilot.press("y")
        await pilot.pause()

        assert scene.params("filter.apply.execute") == []

        await pilot.press("l")
        await settle(
            pilot,
            lambda: (
                len(scene.params("filter.apply.plan")) == 2
                and app.screen.state == ApplyScreen.PLANNED
            ),
        )

        assert app.focused is app.screen.query_one("#apply-back", Button)

    assert scene.params("filter.apply.plan")[1] == {
        "name": "github",
        "folder": "INBOX.Lists",
        "max_messages": 612,
    }
    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
async def test_no_match_and_nothing_to_do_say_so_and_offer_no_apply(scene):
    """No match says so and looks elsewhere on Enter; a filter whose
    actions leave mail alone says it changes nothing."""
    scene.flow(
        apply_plans=[
            apply_plan(0),
            apply_plan(searched=False, changes=False),
        ]
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await planned(pilot, app, scene)

        assert shown(app, "#apply-text") == (
            "No message matches in 'INBOX'. Nothing to do."
        )
        assert app.screen.query_one("#apply-go").has_class("hidden")

        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.CHOOSE)
        await planned(pilot, app, scene, 2)

        assert shown(app, "#apply-text") == (
            "This filter leaves mail where it is, so it changes nothing in "
            "mail already delivered."
        )

    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
async def test_stopping_the_plan_says_so_and_goes_back_to_where(scene):
    """Escape while the plan is made stops it, says nothing changed, and
    goes back to where to look. Break: leave the screen waiting and this
    goes red."""
    scene.flow(apply_plans=[apply_plan()], hold="filter.apply.plan")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("enter")
        await settle(
            pilot, lambda: scene.seen().get("held") == "filter.apply.plan"
        )
        await pilot.press("escape")
        await settle(pilot, lambda: "Stopped;" in shown(app, "Notice"))

        assert shown(app, "Notice") == "Stopped; nothing was changed."
        assert app.screen.state == ApplyScreen.CHOOSE

    assert cancel_ids(scene) == [request_id(scene, "filter.apply.plan")]
    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["enter", "click"])
@pytest.mark.parametrize("size", [SMALL, (60, 20)], ids=["80x24", "60x20"])
async def test_back_during_an_apply_neither_closes_nor_stops_it(
    scene, size, by
):
    """Back has the focus while the apply runs, so an Enter typed after y
    lands on it: the screen stays, the apply goes on, and the tip row says
    what stops it; Escape then does. Break: go back from every state, and
    the screen closes over mail still being changed."""
    scene.flow(
        apply_plans=[apply_plan()],
        apply_result=APPLIED,
        hold="filter.apply.execute",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await planned(pilot, app, scene)
        await pilot.press("y")
        await settle(
            pilot, lambda: scene.seen().get("held") == "filter.apply.execute"
        )

        assert app.focused is app.screen.query_one("#apply-back", Button)

        if by == "enter":
            await pilot.press("enter")

        else:
            await pilot.click("#apply-back")

        await settle(pilot, lambda: shown(app, "Notice") == STILL_AT_WORK)

        assert isinstance(app.screen, ApplyScreen)
        assert app.screen.state == ApplyScreen.APPLYING
        assert STILL_AT_WORK in screen_text(app)
        assert cancel_ids(scene) == []

        await pilot.press("escape")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.FAILED)

        assert cancel_ids(scene) == [request_id(scene, "filter.apply.execute")]


# ----------------------------------------------------------------------------
async def test_back_while_the_plan_is_made_keeps_the_screen(scene):
    """The same while the mail is being found. Break: hold it only once the
    apply runs."""
    scene.flow(apply_plans=[apply_plan()], hold="filter.apply.plan")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("enter")
        await settle(
            pilot, lambda: scene.seen().get("held") == "filter.apply.plan"
        )
        await pilot.click("#apply-back")
        await settle(pilot, lambda: shown(app, "Notice") == STILL_AT_WORK)

        assert app.screen.state == ApplyScreen.PLANNING


# ----------------------------------------------------------------------------
def test_what_an_apply_says_on_the_tip_row_fits():
    """Break: words longer than a 60-column row holds."""
    assert max(map(len, (STILL_AT_WORK, STOPPED_PART_WAY))) <= 58


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("actions", "discard", "does", "doing"),
    [
        (
            {"fileinto": "INBOX.GitHub"},
            False,
            "moves it to 'INBOX.GitHub'",
            "moves to 'INBOX.GitHub'",
        ),
        (
            {"fileinto": "Kept", "keep": True, "flags": ["\\Seen"]},
            False,
            "copies it to 'Kept' and marks it read",
            "copies to 'Kept' and marks it read",
        ),
        ({"flags": ["\\Flagged"]}, False, "flags it", "flags"),
        ({"discard": True}, True, "deletes it", "deletes"),
    ],
    ids=["move", "copy", "flag", "delete"],
)
def test_one_message_is_not_said_as_many(actions, discard, does, doing):
    """Break: "1 message match", or "them" of one message."""
    plan = apply_plan(1)["plan"]
    plan["actions"] = actions
    plan["mail"]["discard"] = discard

    assert render.apply_lines(plan, datetime.now())[0] == (
        f"1 message matches in 'INBOX'. Applying {does}."
    )
    assert render.apply_doing(plan) == f"Applying: 1 message, {doing}"

    plan["changes"] = False

    assert render.apply_lines(plan, datetime.now())[0] == (
        "1 message matches in 'INBOX', and it would not change."
    )


# ----------------------------------------------------------------------------
async def test_a_refused_apply_says_nothing_was_changed(scene):
    """A refusal at execute says nothing was changed, in the API's
    words, in a popup and on the screen, and offers a fresh plan; the
    status line keeps it short (#584)."""
    scene.flow(
        apply_plans=[apply_plan()],
        refuse="filter.apply.execute",
        refusal_message="the folder's messages were renumbered",
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await planned(pilot, app, scene)
        await pilot.press("y")

        assert await error_popup(pilot, app) == (
            "Apply to mail already here",
            [
                "mailctl refused: the folder's messages were renumbered",
                "p tries again.",
            ],
        )

        await pilot.press("escape")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.FAILED)

        assert shown(app, "Notice") == (
            "Nothing was changed: mailctl refused. p tries again."
        )
        assert shown(app, "#apply-text") == (
            "Nothing was changed: mailctl refused: the folder's messages "
            "were renumbered"
        )

        await pilot.press("p")
        await settle(
            pilot, lambda: len(scene.params("filter.apply.plan")) == 2
        )


# ----------------------------------------------------------------------------
# The core's own words for a pass over several folders that stopped
# (``apply_stopped``), its second of three folders having failed.
STOPPED_WORDS = (
    "stopped at 'Lists': UID MOVE failed -- the server said no. Done: "
    "'INBOX'; not started: 'Old'."
)


# ----------------------------------------------------------------------------
def stops_partway(**changes) -> dict:
    """A scene's apply over three folders, refused at the second."""
    plan = apply_plan()
    mail = plan["plan"].pop("mail")
    plan["plan"] |= {
        "count": 42,
        "sources": [
            {**mail, "source": name} for name in ("INBOX", "Lists", "Old")
        ],
        "left_out": [],
    }

    return {
        "apply_plans": [plan],
        "refuse": "filter.apply.execute",
        "refusal_code": "apply_stopped",
        "refusal_message": STOPPED_WORDS,
        "refusal_fields": {
            "failed": "Lists",
            "done": ["INBOX"],
            "left": ["Old"],
            "cause": "move_failed",
        },
        **changes,
    }


# ----------------------------------------------------------------------------
async def test_an_apply_that_stops_partway_never_says_nothing_changed(scene):
    """The second of three folders fails (#625): the popup and the screen
    say which folder was done, which failed and why, and which was not
    started; neither they nor the notice line say nothing was changed; p
    plans again; closing reads the folder again. Break: word it as any
    other refusal, and this goes red."""
    scene.flow(**stops_partway())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("end")
        await planned(pilot, app, scene)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause(0.2)

        assert popup_words(app) == [
            f"Some mail may have been changed. mailctl {STOPPED_WORDS}",
            "p makes a fresh plan, which asks again before anything changes.",
        ]
        assert "nothing was changed" not in screen_text(app).lower()

        await pilot.press("escape")
        await reach(pilot, app, ApplyScreen)
        await pilot.pause(0.1)

        assert app.screen.state == ApplyScreen.FAILED
        assert shown(app, "#apply-text") == (
            f"Some mail may have been changed. mailctl {STOPPED_WORDS}"
        )
        assert shown(app, "Notice") == STOPPED_PART_WAY
        assert "nothing was changed" not in screen_text(app).lower()

        await pilot.press("p")
        await settle(
            pilot, lambda: len(scene.params("filter.apply.plan")) == 2
        )


# ----------------------------------------------------------------------------
async def test_a_stop_asked_as_an_apply_fails_partway_says_so_too(scene):
    """Escape comes too late and a folder then fails: what was done is
    said, not that the apply finished. Break: word every refusal of a
    stopped write as finished, and this goes red."""
    scene.flow(
        **stops_partway(
            hold="filter.apply.execute",
            cancel_answer="result",
        )
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("end")
        await planned(pilot, app, scene)
        await pilot.press("y")
        await settle(
            pilot, lambda: scene.seen().get("held") == "filter.apply.execute"
        )
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.FAILED)

        assert shown(app, "#apply-text") == (
            f"Some mail may have been changed. mailctl {STOPPED_WORDS}"
        )
        assert "so it finished" not in screen_text(app)


# ############################################################################
# Refusals said in a popup, as a filter that can't be edited is (#584)
# ############################################################################

CEILING_WHY = (
    "Can't apply 'github': 612 messages match in 'INBOX', and mailctl "
    "changes at most 500 in one run. It never changes only some of them, "
    "so nothing has been changed."
)
CEILING_RAISE = (
    "To apply it to all 612, press l (Raise the limit for this run). That "
    "makes a fresh plan, which still asks before anything changes."
)

# The core's own words for a save refused so (``filterset_changed``).
SET_CHANGED = (
    "the filter set 'main' changed on the server after this change was "
    "planned, so nothing was sent and the change made there is kept. Plan "
    "the change again against what it holds now."
)


# ----------------------------------------------------------------------------
def popup_words(app) -> list[str]:
    """Each line of words in the popup up now, as it wraps, joined."""
    return [
        " ".join(str(widget.render()).split())
        for widget in app.screen.query(Static)
        if widget.id
    ]


# ----------------------------------------------------------------------------
def drawn_inside(app, title: str) -> list[str]:
    """The words drawn inside the popup titled ``title``, its sides and
    its buttons left out: what the user reads, cut or whole."""
    lines = screen_text(app).splitlines()
    top = next(i for i, each in enumerate(lines) if f"─ {title}" in each)
    bottom = next(i for i in range(top, len(lines)) if "└" in lines[i])

    assert all(len(line) <= 80 for line in lines)

    return " ".join(
        line[line.index("│") + 1 : line.rindex("│")]
        for line in lines[top + 1 : bottom]
    ).split()


# ----------------------------------------------------------------------------
async def over_the_limit(pilot, app) -> None:
    """Saved, apply chosen, and the plan over the limit, its popup up."""
    await saved(pilot, app)
    await pilot.press("enter")
    await reach(pilot, app, ApplyScreen)
    await pilot.press("enter")
    await reach(pilot, app, CeilingScreen)
    await pilot.pause(0.1)


# ----------------------------------------------------------------------------
async def test_over_the_limit_says_so_in_a_popup(scene):
    """The operator, 2026-12-20: "treat those other refusals the same" as
    the filter that can't be edited. A plan over the limit opens a popup
    saying so and how to raise it, every word drawn at 80x24. Break: show
    the plan without the popup, or let the words run past its side, and
    this goes red."""
    scene.flow(apply_plans=[apply_plan(612, over=True)])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await over_the_limit(pilot, app)

        assert popup_words(app) == [CEILING_WHY, CEILING_RAISE]
        assert [str(button.label) for button in app.screen.query(Button)] == [
            "Close  Esc",
            "Raise the limit to 612  l",
        ]

        inside = drawn_inside(app, "Apply to mail already here")

        assert " ".join(inside).startswith(f"{CEILING_WHY} {CEILING_RAISE}")

    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["enter", "escape", "click"])
async def test_the_limit_popup_closes_and_gives_the_focus_back(scene, how):
    """Enter, Escape or a click on Close closes it; the focus is back on
    the plan's Back, nothing more was asked of the API, and l there still
    raises the limit. Break: leave Escape unbound, or raise on Enter, and
    this goes red."""
    scene.flow(apply_plans=[apply_plan(612, over=True)])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await over_the_limit(pilot, app)
        before = list(scene.seen()["methods"])

        if how == "click":
            await pilot.click("#close")

        else:
            await pilot.press(how)

        await reach(pilot, app, ApplyScreen)
        await pilot.pause(0.1)

        assert app.focused is app.screen.query_one("#apply-back", Button)
        assert app.screen.state == ApplyScreen.PLANNED
        assert scene.seen()["methods"] == before


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["l", "click"])
async def test_the_limit_popup_raises_the_limit(scene, how):
    """l, or a click on its button, closes the popup and plans again with
    the limit at the count; that plan still asks. Break: close without
    planning again, and this goes red."""
    scene.flow(apply_plans=[apply_plan(612, over=True), apply_plan(612)])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await over_the_limit(pilot, app)

        if how == "click":
            await pilot.click("#raise")

        else:
            await pilot.press(how)

        await settle(
            pilot,
            lambda: (
                len(scene.params("filter.apply.plan")) == 2
                and isinstance(app.screen, ApplyScreen)
                and app.screen.state == ApplyScreen.PLANNED
            ),
        )

        assert app.focused is app.screen.query_one("#apply-back", Button)

    assert scene.params("filter.apply.plan")[1]["max_messages"] == 612
    assert scene.params("filter.apply.execute") == []


# ----------------------------------------------------------------------------
async def test_an_apply_over_the_limit_by_the_time_it_runs_says_so_too(
    scene,
):
    """More mail matched by the time the plan was carried out: the
    refusal, coded ``max_messages``, opens the same popup with the count
    it gives, and l plans again with the limit there. Break: open it only
    for a plan, and this goes red."""
    scene.flow(
        apply_plans=[apply_plan(), apply_plan(640)],
        refuse="filter.apply.execute",
        refusal_code="max_messages",
        refusal_message="640 message(s) match but the ceiling is 500.",
        refusal_fields={"count": 640, "limit": 500, "why": "never part"},
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await planned(pilot, app, scene)
        await pilot.press("y")
        await reach(pilot, app, CeilingScreen)

        assert popup_words(app)[0].startswith(
            "Can't apply 'github': 640 messages match in 'INBOX', and "
            "mailctl changes at most 500 in one run."
        )

        await pilot.press("l")
        await settle(
            pilot, lambda: len(scene.params("filter.apply.plan")) == 2
        )

    assert scene.params("filter.apply.plan")[1]["max_messages"] == 640


# ----------------------------------------------------------------------------
async def set_changed(pilot, app) -> None:
    """A plan to save, y pressed, and the save refused because the
    filter set changed, its popup up."""
    await open_plan(pilot, app)
    await pilot.press("y")
    await reach(pilot, app, SetChangedScreen)
    await pilot.pause(0.1)


# ----------------------------------------------------------------------------
async def test_a_save_refused_as_the_filter_set_changed_says_so_in_a_popup(
    scene,
):
    """The save refused, coded ``filterset_changed``, opens a popup with
    mailctl's words whole at 80x24 and how to plan it again. Break: say
    it on the plan's status line alone, and this goes red."""
    scene.flow(
        refuse="filter.add.execute",
        refusal_code="filterset_changed",
        refusal_message=SET_CHANGED,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await set_changed(pilot, app)

        assert popup_words(app) == [
            f"Can't save 'github': {SET_CHANGED}",
            "Close this, then Enter goes back to the form, where Ctrl+S "
            "(Save filter) plans it again.",
        ]
        assert [str(b.label) for b in app.screen.query(Button)] == [
            "Close  Esc"
        ]
        inside = drawn_inside(app, "Save on the server")

        assert " ".join(inside).startswith(
            f"Can't save 'github': {SET_CHANGED}"
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["enter", "escape", "click"])
async def test_the_set_changed_popup_closes_and_gives_the_focus_back(
    scene, how
):
    """Enter, Escape or a click on Close closes it; the focus is back
    where it was on the plan, nothing more was asked of the API, and
    Enter there goes back to the form, as the popup said. Break: leave
    Escape unbound, and this goes red."""
    scene.flow(
        refuse="filter.add.execute",
        refusal_code="filterset_changed",
        refusal_message=SET_CHANGED,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_plan(pilot, app)
        focused = app.focused
        await pilot.press("y")
        await reach(pilot, app, SetChangedScreen)
        await pilot.pause(0.1)
        before = list(scene.seen()["methods"])

        if how == "click":
            await pilot.click("#close")

        else:
            await pilot.press(how)

        await reach(pilot, app, PlanScreen)
        await pilot.pause(0.1)

        assert app.focused is focused
        assert app.screen.state == PlanScreen.FAILED
        assert scene.seen()["methods"] == before

        await pilot.press("enter")
        await reach(pilot, app, AddScreen)


# ----------------------------------------------------------------------------
async def test_another_refused_save_opens_the_error_popup(scene):
    """Only the filter set having changed opens that popup; another
    refusal opens the error popup (#584). Break: open the set-changed
    popup for every refused save, and this goes red."""
    scene.flow(refuse="filter.add.execute", refusal_message="no")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause(0.2)

        assert not any(
            isinstance(each, SetChangedScreen) for each in app.screen_stack
        )


# ############################################################################
# A filter that deletes says for good, and saving it takes a capital Y (#529)
# ############################################################################

GONE_FOR_GOOD = (
    "! Each new message that matches is deleted for good.\n"
    "  It doesn't go to Trash and can't be brought back."
)
TAKES_Y = "it deletes mail for good; press capital Y."


# ----------------------------------------------------------------------------
def deleting(keep: bool = False, name: str = "github") -> dict:
    """A ``filter.add.plan`` document for a filter that deletes, with
    nothing else to check."""
    plan = copy.deepcopy(PLAN)
    plan["plan"] |= {
        "filter": name,
        "actions": {
            "fileinto": None,
            "discard": True,
            "flags": [],
            "keep": keep,
            "stop": True,
        },
        "folder": {"status": "none"},
        "placement": {"dead_on_arrival": [], "starves": []},
    }

    return plan


# ----------------------------------------------------------------------------
async def review(pilot, app, *ticks: str) -> None:
    """The review of a filter with ``ticks`` ticked on its form."""
    await open_form(pilot, app)

    for tick in ticks:
        app.screen.query_one(tick, Checkbox).value = True

    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)


# ----------------------------------------------------------------------------
def tip_row(app) -> str:
    return screen_text(app).splitlines()[-2].strip()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(60, 20), SMALL])
async def test_529_1_1_saving_one_that_deletes_takes_a_capital_y(scene, size):
    """Ruling 1, check 1. Break: let Enter or a lower-case y save it, or
    hide Enter so that it gives no reason."""
    scene.flow(plan=deleting())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        tick = app.screen.query_one("#discard", Checkbox)

        assert str(tick.label) == "Delete it for good"

        tick.value = True
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert scene.params("filter.add.plan")[0]["actions"]["discard"]
        assert "Then    delete it for good, then stop there" in shown(
            app, "#summary"
        )
        assert shown(app, "#warnings") == GONE_FOR_GOOD
        assert shown(app, "#plan-status") == (
            "Check the ! lines first. Capital Y saves, v shows the change, "
            "Esc goes back and saves nothing."
        )

        for key, name in (("enter", "Enter"), ("y", "y")):
            await pilot.press(key)
            await settle(pilot, lambda n=name: tip_row(app).startswith(n))

            assert tip_row(app).endswith(TAKES_Y)
            assert len(f"{name}: {TAKES_Y}") <= 58

            if size[0] == 60:
                assert tip_row(app) == f"{name}: {TAKES_Y}"

        assert app.screen.state == PlanScreen.WAITING
        assert scene.params("filter.add.execute") == []

        await pilot.press("Y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)

        assert "delete it for good, then stop there" in shown(app, "#summary")

    assert scene.params("filter.add.execute") == [{"plan_id": "p-1"}]


# ----------------------------------------------------------------------------
async def test_529_1_1_the_capital_y_is_in_no_menu(scene):
    """Ruling 1. Break: list it where Enter or a click would do it, or let
    a menu's entry save."""
    scene.flow(plan=deleting())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await review(pilot, app, "#discard")
        await open_menu(pilot, app, "alt+f", "Filter")

        assert not any("deletes mail" in entry for entry in entries(app))

        await pilot.press("escape")
        await reach(pilot, app, PlanScreen)

        for action in ("save", "save_now"):
            assert app.screen.check_action(action, ()) is None

        assert not any(
            item.action == "save_for_good"
            for item, _ in GatedCommands(app.screen).entries()
        )


# ----------------------------------------------------------------------------
def filters_that_delete() -> dict:
    """The filter set with one filter that deletes, and one that keeps the
    mail as well."""
    return {
        "version": 2,
        "filterset": "managesieve",
        "filters": [
            made(1, "spam", [("Subject", "spam")], [("discard", None)]),
            made(
                2,
                "both",
                [("Subject", "both")],
                [("keep", None), ("discard", None)],
            ),
        ],
        "findings": [],
    }


# ----------------------------------------------------------------------------
async def test_529_1_2_the_list_and_the_view_say_for_good(scene):
    """Ruling 1, check 2. Break: say Delete alone in either, or say it of
    a filter that also keeps the mail."""
    scene.flow(filters=filters_that_delete())
    app = scene.app()

    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot, lambda: app.filters is not None)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: len(app.screen.names) == 2)

        assert [row[4] for row in app.screen.rows] == [
            "Delete for good",
            "Keep in inbox",
        ]

        await settle(
            pilot, lambda: "Delete it for good" in shown(app, "#filter-text")
        )
        words = screen_text(app)

        assert words.lower().count("delete") == len(
            re.findall("delete (?:it )?for good", words.lower())
        )

        await pilot.press("down")
        await settle(
            pilot,
            lambda: "Keep it in the inbox too" in shown(app, "#filter-text"),
        )

        assert "elete" not in shown(app, "#filter-text")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("edit", ["name", "match"])
async def test_529_1_3_a_change_to_one_that_deletes_takes_it_too(scene, edit):
    """Ruling 1, check 3. Break: ask it of a new filter alone."""
    scene.flow(
        filters=filters_that_delete(),
        plan=deleting(name="spam"),
        rename_plan=RENAME_PLAN,
        rename_result=RENAME_RESULT,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)

        if edit == "name":
            app.screen.query_one("#name", Input).value = "b"

        else:
            app.screen.query(".value").first(Input).value = "other"

        await pilot.pause()
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)
        await pilot.press("enter", "y")
        await settle(pilot, lambda: tip_row(app).endswith(TAKES_Y))

        assert not any(
            method.endswith(".execute") for method in scene.seen()["methods"]
        )

        await pilot.press("Y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)

    assert len(scene.params("filter.add.execute")) == 1


# ----------------------------------------------------------------------------
async def test_529_1_3_one_that_does_not_delete_still_saves_on_enter(scene):
    """Ruling 1, check 3. Break: ask every filter for a capital Y."""
    plan = copy.deepcopy(PLAN)
    plan["plan"]["placement"] = {"dead_on_arrival": [], "starves": []}
    scene.flow(plan=plan)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_plan(pilot, app)
        await pilot.press("Y")
        await settle(pilot, lambda: "y saves it." in tip_row(app))

        assert scene.params("filter.add.execute") == []

        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)


# ----------------------------------------------------------------------------
async def test_529_1_4_one_that_also_keeps_the_mail_saves_on_enter(scene):
    """Ruling 1, check 4: no mail is lost. Break: go by the delete alone."""
    scene.flow(plan=deleting(keep=True))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await review(pilot, app, "#discard", "#keep")

        assert "for good" not in screen_text(app)
        assert "Then    keep it in the inbox too, then stop there" in shown(
            app, "#summary"
        )
        assert shown(app, "#warnings") == ""

        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)

    assert scene.params("filter.add.execute") == [{"plan_id": "p-1"}]
