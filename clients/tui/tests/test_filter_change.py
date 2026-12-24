"""Turning a filter on or off, removing it and moving it in the order
(#521): the design's 24 acceptance checks, against the stub at 80x24 and at
60x20. Check 24 is the keyboard-only and wording tests', which list these
popups; each change through the real API is in ``test_real_api.py``."""

import copy
import json

import pytest
from conftest import CAPABILITIES, reach, settle
from mailctl_tui.change import (
    ChangeScreen,
    PlaceScreen,
    movement,
    moving,
    switched,
    switching,
)
from mailctl_tui.filterview import FilterText, when_fields
from mailctl_tui.frame import KeyMapScreen, MenuScreen, menu_entries
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen
from test_filter_view import (
    FIVE,
    five,
    made,
    on_filters,
    pane,
    rows,
    showing,
    shown_at,
)
from test_guards import listed as commands_listed
from textual import events
from textual.widgets import Button, DataTable

SIZES = [(80, 24), (60, 20)]
CHANGES = ("switch", "move_filter", "remove")
KEYS = {"switch": "t", "move_filter": "m", "remove": "delete"}
METHODS = {
    "switch": "filter.disable",
    "move_filter": "filter.move",
    "remove": "filter.remove",
}


# ----------------------------------------------------------------------------
@pytest.fixture(params=SIZES, ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
def sent(scene) -> list[str]:
    """The requests about filters, in order."""
    return [
        method
        for method in scene.seen().get("methods", [])
        if method.startswith(("filter.", "plan."))
    ]


# ----------------------------------------------------------------------------
def table(screen) -> DataTable:
    return screen.query_one("#filters", DataTable)


# ----------------------------------------------------------------------------
def states(app) -> dict[str, str]:
    """Each filter's On column, by name, as the list shows them."""
    return {row[2]: row[1] for row in app.filters_screen.rows}


# ----------------------------------------------------------------------------
def words(app) -> str:
    """The popup's words, as drawn, one space between them."""
    assert isinstance(app.screen, ChangeScreen | PlaceScreen | ErrorScreen)
    box = app.screen.query_one("Vertical").region
    lines = rows(app)[box.y + 1 : box.bottom - 1]

    return " ".join(
        " ".join(line[box.x + 1 : box.right - 1] for line in lines).split()
    )


# ----------------------------------------------------------------------------
def fits(app) -> None:
    """The popup whole on the screen, each of its buttons too."""
    box = app.screen.query_one("Vertical")
    height = app.size.height

    assert box.region.y >= 0 and box.region.bottom <= height
    # Nothing in it is cut off by its lower edge.
    assert box.virtual_size.height <= box.scrollable_content_region.height

    for button in app.screen.query(Button):
        assert button.region.bottom < box.region.bottom
        assert button.region.right < box.region.right
        assert str(button.label) in "\n".join(rows(app))


# ----------------------------------------------------------------------------
async def ask(pilot, app, key: str) -> None:
    """Press ``key``, and let the question come up."""
    await pilot.press(key)
    await reach(pilot, app, PlaceScreen if key == "m" else ChangeScreen)
    await settle(pilot, lambda: app.focused is not None)


# ----------------------------------------------------------------------------
async def ask_to_move(pilot, app, *keys: str) -> None:
    await ask(pilot, app, "m")
    await pilot.press(*keys, "enter")
    await reach(pilot, app, ChangeScreen)


# ----------------------------------------------------------------------------
async def ask_any(pilot, app, action: str) -> None:
    """Get to the question of ``action``, from the filter highlighted."""
    if action == "move_filter":
        await ask_to_move(pilot, app, "up")

    else:
        await ask(pilot, app, KEYS[action])


# ----------------------------------------------------------------------------
async def says(pilot, app, note: str) -> None:
    """Wait for the tip row to say ``note``, over Filters."""
    screen = app.filters_screen
    await settle(pilot, lambda: screen.note_words == note)
    await settle(pilot, lambda: not screen.busy)


# ############################################################################
# On and off
# ############################################################################


# ----------------------------------------------------------------------------
async def test_enter_leaves_the_filter_on(scene, size):
    """Check 1. Break: give the button that turns it off the focus, or
    drop the discard."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await ask(pilot, app, "t")

        assert app.screen.query_one("Vertical").border_title == (
            "Turn filter off"
        )
        assert words(app) == (
            'Turn off "github"? New mail then goes past it to the filters '
            "below. It stays in the list, and t turns it on again. Press y "
            "to turn it off, or Close to leave it on. Close Esc Turn it off "
            "y"
        )
        fits(app)
        assert sent(scene) == ["filter.list", "filter.disable.plan"]

        await pilot.press("enter")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: sent(scene)[-1] == "plan.discard")

        assert "filter.disable.execute" not in sent(scene)
        assert states(app)["github"] == "on"


# ----------------------------------------------------------------------------
async def test_t_and_y_turn_a_filter_off_and_on(scene, size):
    """Checks 2 and 4. Break: plan ``filter.disable`` whatever the row
    says, or skip the read after."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 3)
        await ask(pilot, app, "t")
        await pilot.press("y")
        await says(pilot, app, "Turned off. t turns it on again.")

        assert sent(scene)[1:] == [
            "filter.disable.plan",
            "filter.disable.execute",
            "filter.list",
        ]
        assert states(app)["amazon"] == "off"
        assert table(screen).cursor_row == 3
        assert "Turned off. t turns it on again." in rows(app)[-2]

        await ask(pilot, app, "t")

        assert app.screen.query_one("Vertical").border_title == (
            "Turn filter on"
        )
        assert words(app).startswith(
            'Turn on "amazon"? It then does this to new mail that matches: '
            "Mark read. Mail already here is not touched. Press y to turn "
            "it on, or Close to leave it off."
        )
        fits(app)

        await pilot.press("y")
        await says(pilot, app, "Turned on. t turns it off again.")

        assert sent(scene)[4:] == [
            "filter.enable.plan",
            "filter.enable.execute",
            "filter.list",
        ]
        assert states(app)["amazon"] == "on"


# ----------------------------------------------------------------------------
async def test_an_off_filter_is_not_broken_and_reads_in_words(scene, size):
    """Check 3. Break: count a filter with no ``document`` as broken, on or
    off, or show one only as its code."""
    document = five(findings=[])

    for item in document["filters"]:
        item["source"] = f"code of {item['name']}"

    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)

        assert "broken" not in rows(app)[1]

        await shown_at(pilot, app, 0)
        await ask(pilot, app, "t")
        await pilot.press("y")
        await says(pilot, app, "Turned off. t turns it on again.")

        assert "broken" not in rows(app)[1]

        await pilot.press("exclamation_mark")
        await pilot.pause()

        assert showing(app) == "github"
        assert any("When" in line for line in pane(app))
        assert any("INBOX.Lists.GitHub" in line for line in pane(app))

        await pilot.press("u")
        await settle(pilot, lambda: "code of github" in "\n".join(pane(app)))

        assert not any("When" in line for line in pane(app))

        await pilot.press("u")
        await settle(pilot, lambda: any("When" in line for line in pane(app)))


# ----------------------------------------------------------------------------
async def test_an_off_filter_with_a_part_not_in_words_is_its_code(scene, size):
    """Rules 9 and 10. Break: show an off filter in words whatever it
    holds, or say of this one that turning it on lets it be edited."""
    document = five()
    document["filters"][4] |= {
        "unmodelled": ["size"],
        "source": "code of old-work",
    }
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 4)

        assert "code of old-work" in "\n".join(pane(app))
        assert not any("When" in line for line in pane(app))

        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)

        assert "turns it on" not in " ".join(app.screen.lines[0])
        assert not app.screen.query("#cant-edit-on")


# ----------------------------------------------------------------------------
async def test_the_menu_says_whether_the_filter_is_on(scene, size):
    """Checks 5 and 23: the switch, and every entry on the screen. Break:
    leave the command's ``checked`` out, or give the menu four more
    entries."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)

        for row, switch in ((0, "[x] Filter on..."), (4, "[ ] Filter on...")):
            await shown_at(pilot, app, row)
            screen = app.screen
            entries = menu_entries(app, screen, "Filter")
            app.push_screen(MenuScreen(screen, "Filter"))
            await reach(pilot, app, MenuScreen)
            await pilot.pause(0.1)
            drawn = "\n".join(rows(app))

            assert switch in drawn
            assert len(entries) == 12

            for entry in entries:
                assert entry.command.description in drawn

            await pilot.press("escape")
            await reach(pilot, app, FiltersScreen)


# ----------------------------------------------------------------------------
async def test_e_on_an_off_filter_says_t_turns_it_on(scene, size):
    """Check 6. Break: leave the line out."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 4)
        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)
        drawn = " ".join(" ".join(rows(app)).split())

        assert "t turns it on, and then it can be edited." in drawn
        assert "Its code" not in drawn


# ############################################################################
# Remove
# ############################################################################


# ----------------------------------------------------------------------------
async def test_delete_asks_then_removes(scene, size):
    """Check 7. Break: let the highlight go to the filter above, or leave
    the backup out of the popup."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 1)
        await ask(pilot, app, "delete")

        assert app.screen.query_one("Vertical").border_title == (
            "Remove filter"
        )
        assert words(app) == (
            'Remove "all-lists"? New mail is no longer checked against it. '
            "Mail it has already dealt with stays where it is. A backup of "
            "all the filters is kept first. Only the command line can "
            "restore it, and that puts every filter back as it was. Press y "
            "to remove it, or Close to keep it. Close Esc Remove it y"
        )
        fits(app)

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: sent(scene)[-1] == "plan.discard")

        assert len(app.screen.names) == 5

        await ask(pilot, app, "delete")
        await pilot.press("y")
        await says(pilot, app, 'Removed "all-lists". A backup was kept.')

        assert sent(scene).count("filter.remove.execute") == 1
        assert "all-lists" not in app.screen.names
        assert showing(app) == "newsletters"
        assert table(app.screen).cursor_row == 1


# ----------------------------------------------------------------------------
async def test_removing_the_last_and_then_every_filter(scene, size):
    """Check 8. Break: keep the row number past the list's end, or leave
    the pane on the filter removed."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 4)

        for left in (4, 3, 2, 1, 0):
            name = showing(app)
            await ask(pilot, app, "delete")
            await pilot.press("y")
            await says(pilot, app, f'Removed "{name}". A backup was kept.')

            assert len(screen.names) == left
            assert showing(app) == (screen.names[-1] if left else "")

        assert "No filters yet." in "\n".join(pane(app))

        # With none left, each says why it cannot be used.
        for key, does in (
            ("t", "turn on or off"),
            ("m", "move"),
            ("delete", "remove"),
        ):
            await pilot.press(key)
            await settle(
                pilot,
                lambda does=does: (
                    f"there is no filter to {does}." in screen.note_words
                ),
            )


# ############################################################################
# Move
# ############################################################################


# ----------------------------------------------------------------------------
async def test_m_carries_the_filter_and_enter_asks(scene, size):
    """Checks 9 and 10. Break: plan at each step, start the popup again at
    the filter's old place, or execute on closing."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await ask(pilot, app, "m")

        assert app.screen.query_one("Vertical").border_title == "Move filter"
        assert words(app) == (
            'Up and Down move "newsletters". Enter shows what that would '
            "change. 1 github 2 all-lists > 3 newsletters 4 amazon 5 "
            "old-work (off) Close Esc Show the change Enter"
        )
        fits(app)

        await pilot.press("up", "up")

        assert "> 1 newsletters 2 github 3 all-lists" in words(app)
        assert sent(scene) == ["filter.list"]

        await pilot.press("enter")
        await reach(pilot, app, ChangeScreen)

        assert scene.params("filter.move.plan") == [
            {"name": "newsletters", "placement": {"where": "first"}}
        ]
        assert words(app) == (
            'Move "newsletters" from 3 to 1 of 5? mailctl found no filter '
            "that this would stop from running. Press y to move it, or "
            "Close to choose another place. Close Esc Move it y"
        )
        fits(app)

        await pilot.press("escape")
        await reach(pilot, app, PlaceScreen)

        assert "> 1 newsletters 2 github" in words(app)

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: "plan.discard" in sent(scene))

        assert app.screen.names == [item["name"] for item in FIVE["filters"]]
        assert "filter.move.execute" not in sent(scene)


# ----------------------------------------------------------------------------
async def test_y_moves_the_filter_and_the_highlight(scene, size):
    """Check 11. Break: keep the highlight on its row number."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await ask_to_move(pilot, app, "up", "up")
        await pilot.press("y")
        await says(pilot, app, "Moved to 1 of 5.")

        assert screen.names[0] == "newsletters"
        assert table(screen).cursor_row == 0
        assert showing(app) == "newsletters"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("keys", "placement"),
    [
        (("end",), {"where": "last"}),
        (("G",), {"where": "last"}),
        (("j",), {"where": "after", "filter": "amazon"}),
        (("k",), {"where": "after", "filter": "github"}),
        (("home",), {"where": "first"}),
        (("g",), {"where": "first"}),
    ],
)
async def test_the_place_chosen_is_the_place_sent(scene, keys, placement):
    """Check 12. Break: send the filter below, or name the filter moved."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SIZES[0]) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await ask_to_move(pilot, app, *keys)

        assert scene.params("filter.move.plan") == [
            {"name": "newsletters", "placement": placement}
        ]


# ----------------------------------------------------------------------------
async def test_enter_on_its_old_place_sends_nothing(scene, size):
    """Check 12's last part; and a click puts the filter on a row. Break:
    plan the move whatever the place, or take a click's row from the top
    of the list, not of what it shows."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await ask(pilot, app, "m")
        await pilot.press("enter")
        await pilot.pause()

        assert "It is already there." in words(app)
        fits(app)
        assert sent(scene) == ["filter.list"]

        await pilot.click("PlaceList", offset=(4, 3))
        await pilot.pause()

        assert "> 4 newsletters" in words(app)
        assert "already there" not in words(app)


# ----------------------------------------------------------------------------
async def test_a_long_list_scrolls_with_the_filter(scene, size):
    """Rule 13's eight rows. Break: draw from the first filter always."""
    document = many(30)
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 19)
        await ask(pilot, app, "m")
        fits(app)

        assert "> 20 filter-20" in words(app)
        assert words(app).count("filter-") == 9

        await pilot.press("end")

        assert "> 30 filter-20" in words(app)

        await pilot.press("home")

        assert "> 1 filter-20 2 filter-1" in words(app)


# ----------------------------------------------------------------------------
async def test_a_move_names_two_it_stops_then_counts(scene, size):
    """Check 13. Break: name all three, or count from the first."""
    stops = [
        {"certainty": certainty, "broad": "old-work", "narrow": name}
        for certainty, name in (
            ("possible", "all-lists"),
            ("certain", "github"),
            ("certain", "amazon"),
        )
    ]
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        change_plan={"placement": {"dead_on_arrival": [], "starves": stops}},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 4)
        await ask_to_move(pilot, app, "home")

        assert (
            '! "github" would never run: this one would take all its mail '
            'first. ! "amazon" would never run: this one would take all its '
            "mail first. 1 more filter would be affected."
        ) in words(app)
        fits(app)


# ----------------------------------------------------------------------------
def test_each_finding_has_its_own_words():
    """The design's table of findings. Break: swap ``would`` and ``may``,
    or name this filter for the other."""

    def said(certainty: str, count: int, **plan) -> str:
        found = {
            "certainty": certainty,
            "broad": "all-lists",
            "narrow": "github",
        }
        screen = movement(
            moving({"name": "x"}),
            {
                "filter": "x",
                "placement": {
                    "dead_on_arrival": [found],
                    "starves": [found] * count,
                },
                **plan,
            },
            {},
        )

        return dict(screen.lines)["change-1"]

    assert said("certain", 1).split("\n") == [
        '! It would never run there: "all-lists" takes all its mail first.',
        '! "github" would never run: this one would take all its mail first.',
    ]
    assert said("possible", 1).split("\n") == [
        '? It may never run there: "all-lists" may take all its mail first.',
        '? "github" may never run: this one may take all its mail first.',
    ]
    assert said("certain", 4).endswith("\n3 more filters would be affected.")

    # One is named, not two, where which filter set runs changes too.
    both = said("certain", 1, active="a", filterset="b").split("\n")

    assert both[1:] == ["1 more filter would be affected."]


# ############################################################################
# When it fails
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("action", CHANGES)
async def test_a_set_changed_since_the_plan(scene, size, action):
    """Check 14. Break: show it as any other refusal, or leave the list as
    it was."""
    later = five()
    del later["filters"][0]
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        elsewhere={"on": f"{METHODS[action]}.execute", "filters": later},
    )
    app = scene.app()
    undone = {
        "switch": "Not turned off",
        "move_filter": "Not moved",
        "remove": "Not removed",
    }[action]
    key = {"switch": "t", "move_filter": "m", "remove": "Delete"}[action]

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await ask_any(pilot, app, action)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: len(screen.names) == 4)

        assert "changed on the server after this change was planned" in words(
            app
        )
        assert (
            "The filters are read again. Check them, then press "
            f"{key} again." in words(app)
        )
        fits(app)
        assert sent(scene)[-1] == "filter.list"

        await pilot.press("enter")
        await says(pilot, app, f"{undone}: the filter set changed.")

        assert showing(app) == "newsletters"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("action", ["switch", "remove"])
async def test_a_filter_gone_before_the_key(scene, size, action):
    """Rule 22. Break: say only that mailctl refused."""
    later = five()
    del later["filters"][2]
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        elsewhere={"on": f"{METHODS[action]}.plan", "filters": later},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await pilot.press(KEYS[action])
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: len(screen.names) == 4)

        assert "no filter named 'newsletters'" in words(app)
        assert "The filters are read again." in words(app)
        fits(app)
        assert showing_on(screen) == "amazon"
        assert "the filter set changed." in screen.note_words


# ----------------------------------------------------------------------------
async def test_a_filter_turned_off_elsewhere_first(scene, size):
    """Check 15. Break: ask whatever the plan would change."""
    later = five()
    later["filters"][0] |= {"disabled": True, "document": None}
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        elsewhere={"on": "filter.disable.plan", "filters": later},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await pilot.press("t")
        await says(pilot, app, "It was already off.")

        assert app.screen is screen
        assert states(app)["github"] == "off"
        await settle(pilot, lambda: "plan.discard" in sent(scene))
        assert "filter.disable.execute" not in sent(scene)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("action", CHANGES)
async def test_a_connection_lost_while_changing(scene, size, action):
    """Check 16. Break: leave out that it may have been made, or the read
    after."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        refuse=f"{METHODS[action]}.execute",
        refusal_code="connection_failed",
        refusal_message="cannot reach mail.example.com:4190",
        refusal_fields={"login_sent": False},
    )
    app = scene.app()
    couldnt, key = {
        "switch": ("Couldn't turn it off", "t"),
        "move_filter": ("Couldn't move it", "m"),
        "remove": ("Couldn't remove it", "Delete"),
    }[action]

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await ask_any(pilot, app, action)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: sent(scene)[-1] == "filter.list")

        assert words(app).endswith(
            f"{key} tries again. The change may have been made, so the "
            "filters are read again. Close Esc Check the connection c"
        )
        fits(app)

        await pilot.press("enter")
        await says(
            pilot,
            app,
            f"{couldnt}: no connection. {key} retries.",
        )
        assert sent(scene).count(f"{METHODS[action]}.execute") == 1


# ----------------------------------------------------------------------------
async def test_a_plan_refused_says_only_that(scene, size):
    """Rule 24 before ``y``: nothing was asked for, so nothing may have
    been changed. Break: say it may have been, whenever it fails."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        refuse="filter.remove.plan",
        refusal_message="no",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await pilot.press("delete")
        await reach(pilot, app, ErrorScreen)

        assert "may have been made" not in words(app)

        await pilot.press("enter")
        await says(
            pilot,
            app,
            "Couldn't remove it: mailctl refused. Delete tries again.",
        )
        assert sent(scene).count("filter.list") == 1


# ----------------------------------------------------------------------------
async def test_a_removal_the_list_could_not_show(scene, size):
    """Check 17. Break: say only that the filters could not be read."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        refuse="filter.list",
        refuse_from=2,
        refusal_message="no",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await ask(pilot, app, "delete")
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)

        assert app.screen.heading == "Read the filters"
        assert len(screen.names) == 5

        await pilot.press("enter")
        await says(
            pilot,
            app,
            "Removed, but the list is out of date. Ctrl+R reloads.",
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["cancelled", "result"])
async def test_esc_stops_a_change(scene, size, answer):
    """Check 18; one that had already written has the filters read again.
    Break: leave the keys live while it waits, or ignore what a stopped
    change did."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        hold="filter.disable.execute",
        cancel_answer=answer,
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await ask(pilot, app, "t")
        await pilot.press("y")
        await settle(pilot, lambda: "held" in scene.seen())
        await settle(pilot, lambda: screen.wait is not None)
        entries = {
            entry.command.action: entry.usable
            for entry in menu_entries(app, screen, "Filter")
        }

        assert [entries[action] for action in CHANGES] == [False] * 3
        assert [entries[action] for action in screen.HELD] == [False] * 4

        for key in KEYS.values():
            await pilot.press(key)
            await settle(
                pilot,
                lambda: screen.note_words.endswith(
                    "waiting for mailctl; Esc stops it."
                ),
            )
            await pilot.press("shift")

        await pilot.press("escape")

        if answer == "cancelled":
            await says(pilot, app, "Stopped; nothing was changed.")

            assert states(app)["github"] == "on"
            assert sent(scene).count("filter.list") == 1

        else:
            await settle(pilot, lambda: states(app)["github"] == "off")
            await says(
                pilot,
                app,
                "It had already started writing, so it finished.",
            )

        assert screen.wanted("switch")


# ----------------------------------------------------------------------------
async def test_nothing_opens_under_the_question(scene, size):
    """``a`` while the plan is made: the form would open, and the question
    over it would take a ``y`` typed there as a yes. Break: hold only the
    three keys."""
    scene.write(
        capabilities=CAPABILITIES, filters=five(), hold="filter.disable.plan"
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await pilot.press("t")
        await settle(pilot, lambda: "held" in scene.seen())

        for key in ("a", "e", "x", "ctrl+r"):
            await pilot.press(key)
            await pilot.pause()

            assert app.screen is screen
            assert "waiting for mailctl" in screen.note_words

        scene.release()
        await reach(pilot, app, ChangeScreen)

        assert app.screen_stack[-2] is screen


# ############################################################################
# Keeping your place
# ############################################################################


# ----------------------------------------------------------------------------
def many(count: int) -> dict:
    return five(
        findings=[],
        filters=[
            made(
                number,
                f"filter-{number}",
                [("From", f"n{number}@example.com")],
                [("file", f"INBOX.{number}")],
            )
            for number in range(1, count + 1)
        ],
    )


# ----------------------------------------------------------------------------
def showing_on(screen) -> str:
    """The filter shown, with a popup over the screen or not."""
    return screen.shown


# ----------------------------------------------------------------------------
async def test_the_focus_stays_in_the_pane(scene, size):
    """Check 19. Break: focus the list once the filters are read."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: isinstance(screen.focused, FilterText))
        await ask(pilot, app, "t")
        await pilot.press("y")
        await says(pilot, app, "Turned off. t turns it on again.")

        assert isinstance(app.focused, FilterText)


# ----------------------------------------------------------------------------
async def test_a_long_list_keeps_its_line(scene, size):
    """Check 20. Break: drop the scroll, or keep the row's number where
    the filter is gone."""
    document = many(30)
    later = copy.deepcopy(document)
    del later["filters"][0]
    later["filters"] = [
        item for item in later["filters"] if item["name"] != "filter-20"
    ]
    scene.write(
        capabilities=CAPABILITIES,
        filters=document,
        elsewhere={"on": "filter.list", "from": 3, "filters": later},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        # From below, so it is on one of the list's lines but the last,
        # where moving the highlight alone would leave it.
        await shown_at(pilot, app, 24)
        await shown_at(pilot, app, 19)
        top = table(screen).scroll_offset.y

        assert 0 < top <= 19

        await ask(pilot, app, "t")
        await pilot.press("y")
        await says(pilot, app, "Turned off. t turns it on again.")
        await pilot.pause(0.1)

        assert table(screen).cursor_row == 19
        assert table(screen).scroll_offset.y == top

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: len(screen.names) == 28)
        await pilot.pause(0.1)

        # filter-20 is gone, and one above it too: the old 21 is shown,
        # on the line the old 20 was on.
        assert showing(app) == "filter-21"
        assert table(screen).cursor_row == 18
        assert table(screen).scroll_offset.y == top - 1
        assert '"filter-20" is no longer' in screen.note_words


# ############################################################################
# What is offered, and what fits
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("capability", "action", "label"),
    [
        ("disable", "switch", "Filter on"),
        ("ordering", "move_filter", "Move in the order"),
    ],
)
async def test_a_provider_without_it_offers_no_key(
    scene, size, capability, action, label
):
    """Check 21. Break: leave ``requires`` off the command."""

    async def seen(capabilities: dict) -> list[bool]:
        scene.write(capabilities=capabilities, filters=five())
        app = scene.app()

        async with app.run_test(size=size) as pilot:
            screen = await on_filters(pilot, app)
            menu = [
                entry.command.action
                for entry in menu_entries(app, screen, "Filter")
            ]
            await pilot.press("question_mark")
            await reach(pilot, app, KeyMapScreen)
            keys = json.dumps(
                [str(widget.render()) for widget in app.screen.query("Static")]
            )
            await pilot.press("escape")
            await reach(pilot, app, FiltersScreen)
            commands = await commands_listed(pilot, app)

            return [
                action in menu,
                label in keys,
                any(label in each for each in commands),
            ]

    assert await seen(CAPABILITIES) == [True] * 3
    assert await seen({**CAPABILITIES, capability: False}) == [False] * 3


# ----------------------------------------------------------------------------
async def test_only_one_filter_cannot_be_moved(scene, size):
    """Break: open the popup for a list of one."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(filters=five()["filters"][:1], findings=[]),
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await pilot.press("m")
        await settle(
            pilot,
            lambda: "there is only one filter." in screen.note_words,
        )

        assert app.screen is screen


# ----------------------------------------------------------------------------
async def test_every_popup_fits_with_a_long_name(scene, size):
    """Check 22, each with all a plan may add. Break: show the name whole,
    or name two filters where the filter set that runs changes too."""
    document = five()
    long = "".join(f"filter-name-{letter}" for letter in "abcdefghij")[:60]

    for item in document["filters"]:
        item["name"] = item["name"][:2] + long[2:]
        item["steps"][0] = {
            "kind": "file",
            "argument": f"INBOX.{'Folder' * 30}",
            "creates": False,
        }

    names = [item["name"] for item in document["filters"]]
    finding = {"certainty": "possible", "broad": names[0], "narrow": names[1]}
    document["findings"] = []
    scene.write(
        capabilities=CAPABILITIES,
        filters=document,
        change_plan={
            "diff": {"label": "x", "text": "", "reformats": True},
            "active": "a-set-of-filters-with-a-long-name",
            "filterset": "another-set-of-filters-also-long",
            "placement": {"dead_on_arrival": [finding] * 3, "starves": []},
        },
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)

        for row, action in (
            (0, "switch"),
            (4, "switch"),
            (2, "remove"),
            (2, "move_filter"),
        ):
            await shown_at(pilot, app, row)
            await ask_any(pilot, app, action)

            assert "re-indents the whole filter set" in words(app)
            assert "will become the active one" in words(app)
            fits(app)

            while not isinstance(app.screen, FiltersScreen):
                if isinstance(app.screen, PlaceScreen):
                    fits(app)

                was = app.screen
                await pilot.press("escape")
                await settle(pilot, lambda was=was: app.screen is not was)
                await pilot.pause(0.1)


# ----------------------------------------------------------------------------
async def test_a_moved_highlight_names_the_filter(scene, size):
    """The tip row's words where another filter is highlighted by then.
    Break: say ``Turned off.`` whatever the highlight."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        hold="filter.disable.execute",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await ask(pilot, app, "t")
        await pilot.press("y")
        await settle(pilot, lambda: "held" in scene.seen())
        await pilot.press("down")
        scene.release()
        await says(pilot, app, 'Turned off "github".')


# ----------------------------------------------------------------------------
async def test_the_wheel_scrolls_the_places(scene):
    """Rule 13. Break: carry the filter with the wheel."""
    scene.write(capabilities=CAPABILITIES, filters=many(12))
    app = scene.app()

    async with app.run_test(size=SIZES[0]) as pilot:
        await on_filters(pilot, app)
        await ask(pilot, app, "m")
        listing = app.screen.query_one("PlaceList")
        listing.post_message(
            events.MouseScrollDown(listing, 1, 1, 0, 0, 0, False, False, False)
        )
        await settle(pilot, lambda: "9 filter-9" in words(app))

        assert "> 1" not in words(app)

        await pilot.click("PlaceList", offset=(4, 0))
        await pilot.pause()

        assert "> 2 filter-1 " in words(app)


# ############################################################################
# What the look review of 1de648f found
# ############################################################################


# ----------------------------------------------------------------------------
async def test_an_off_filter_reads_as_it_does_on(scene, size):
    """When, in the pane and in the list, each value on its own row. Break:
    word an off filter's tests one by one."""
    document = five()
    document["filters"][0]["tests"] = [
        {
            "header": "List-Id",
            "match_type": "contains",
            "keys": ["github.com", "example.com"],
            "comparator": "i;ascii-casemap",
        }
    ]
    criteria = document["filters"][0]["document"]["filter"]["criteria"]
    criteria["terms"] = [
        {"header": "List-Id", "value": value}
        for value in ("github.com", "example.com")
    ]
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        on, row = pane(app), screen.rows[0]

        assert any("In every row" in line for line in on)

        await ask(pilot, app, "t")
        await pilot.press("y")
        await says(pilot, app, "Turned off. t turns it on again.")

        assert states(app)["github"] == "off"
        assert document["filters"][0]["document"] is not None
        assert pane(app) == on
        assert screen.rows[0][3:] == row[3:]


# ----------------------------------------------------------------------------
def test_an_off_filter_of_two_match_types_words_each_test():
    """Rows that do not match alike each say how; and one of several
    values under ``allof`` stays one row, since any of them will do. Break:
    take the first test's match type for them all, or split the values."""

    def when(*tests: tuple[str, list[str]]) -> list[tuple[str, str]]:
        return when_fields(
            {
                "combinator": "allof",
                "tests": [
                    {"header": "To", "match_type": kind, "keys": keys}
                    for kind, keys in tests
                ],
            }
        )[1:]

    assert when(("contains", ["a"]), ("is", ["b"])) == [
        ("To", 'appears in it: "a"'),
        ("To", 'is all of it: "b"'),
    ]
    assert when(("is", ["a", "b"]), ("is", ["c"])) == [
        ("In every row", "the value is the whole of it"),
        ("To", '"a" or "b"'),
        ("To", '"c"'),
    ]


# ----------------------------------------------------------------------------
async def test_the_next_neighbour_of_the_filter_carried_shows(scene, size):
    """Going down and coming back up, but for the first place and the last.
    Break: keep only the filter carried in sight."""
    scene.write(capabilities=CAPABILITIES, filters=many(30))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 19)
        await ask(pilot, app, "m")
        screen = app.screen
        assert isinstance(screen, PlaceScreen)
        listing = screen.listing

        for key, times in (("down", 10), ("up", 29)):
            for _ in range(times + 1):
                drawn = str(listing.render()).split("\n")
                carried = [line[0] for line in drawn].index(">")

                assert len(drawn) == listing.ROWS
                assert (carried == 0) == (listing.place == 0)
                assert (carried == len(drawn) - 1) == (listing.place == 29)

                await pilot.press(key)

        assert listing.place == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("step", ["plan", "execute"])
@pytest.mark.parametrize("action", CHANGES)
async def test_a_filter_gone_is_not_offered_again(scene, size, action, step):
    """Found gone by the plan, or once the filters are read again: the key
    would now change another filter. Break: say to press it again whatever
    is still listed."""
    later = five()
    del later["filters"][2]
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        elsewhere={"on": f"{METHODS[action]}.{step}", "filters": later},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 2)

        if step == "execute":
            await ask_any(pilot, app, action)
            await pilot.press("y")

        elif action == "move_filter":
            await ask(pilot, app, "m")
            await pilot.press("up", "enter")

        else:
            await pilot.press(KEYS[action])

        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: len(screen.names) == 4)
        await settle(pilot, lambda: not screen.busy)
        await pilot.pause()

        assert "The filters are read again. Check them." in words(app)
        assert "then press" not in words(app)
        fits(app)


# ----------------------------------------------------------------------------
def test_a_cut_then_has_no_full_stop():
    """Break: end the sentence after the cut's own dots."""

    def asked(folder: str) -> str:
        item = {
            "name": "x",
            "disabled": True,
            "steps": [{"kind": "file", "argument": folder}],
        }
        screen = switched(
            switching(item), {"filter": "x", "enable": True}, item
        )

        return dict(screen.lines)["change-0"]

    assert "matches: Move to Lists. Mail already" in asked("Lists")
    assert "… Mail already" in asked("Folder" * 30)
