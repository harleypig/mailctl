"""Mail matches and In every row as radio buttons (#584, the operator:
"few enough entries they should be radio buttons"), against the stub."""

import copy

import pytest
from conftest import open_find, pick, reach, settle
from mailctl_tui.matches import RadioChoice
from mailctl_tui.popup import ResetScreen
from mailctl_tui.screens import AddScreen, PlanScreen
from test_flow import ready
from test_folder_choice import filled
from test_form import EDIT_PLAN, EDITABLE, open_edit, open_scratch
from test_menus import screen_text

SMALL = (80, 24)

# An edit whose settings are not the ones a new filter starts with.
EVERY = copy.deepcopy(EDITABLE)
EVERY["filters"][0]["document"]["filter"]["criteria"] |= {
    "match": "all",
    "compare": "is",
}


# ----------------------------------------------------------------------------
def settings(app) -> tuple[str, str]:
    return (
        app.screen.query_one("#match", RadioChoice).value,
        app.screen.query_one("#compare", RadioChoice).value,
    )


# ----------------------------------------------------------------------------
async def sent(pilot, app, scene) -> tuple[str, str]:
    """What saving the form as it stands plans."""
    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)
    criteria = scene.params("filter.add.plan")[-1]["filter"]["criteria"]

    return criteria["match"], criteria["compare"]


# ----------------------------------------------------------------------------
async def test_a_new_filter_starts_on_any_and_anywhere(scene):
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)

        assert settings(app) == ("any", "contains")
        assert "(•) when any row below matches" in screen_text(app)
        assert "( ) when every row below matches" in screen_text(app)
        assert await sent(pilot, app, scene) == ("any", "contains")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("moves", "chooses"), [(["right"], "space"), (["down"], "enter")]
)
async def test_arrows_move_and_space_or_enter_chooses(scene, moves, chooses):
    """Tab goes from one set to the next; an arrow alone chooses nothing.
    Break: choose as the arrows move, or bind Enter to the save."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        app.screen.query_one("#match").focus()
        await pilot.pause()
        await pilot.press(*moves)

        assert settings(app) == ("any", "contains")

        await pilot.press(chooses)
        await pilot.pause()

        assert settings(app) == ("all", "contains")

        await pilot.press("tab")

        assert app.focused is app.screen.query_one("#compare")

        await pilot.press(*moves, *moves, chooses)
        await pilot.pause()

        assert await sent(pilot, app, scene) == ("all", "matches")


# ----------------------------------------------------------------------------
async def test_a_click_chooses_and_a_second_changes_nothing(scene):
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        match = app.screen.query_one("#match", RadioChoice)
        match.scroll_visible(animate=False)
        await pilot.pause(0.1)
        await pilot.click(match.options["all"])
        await pilot.pause(0.1)

        assert settings(app) == ("all", "contains")
        assert match.has_focus

        await pilot.click(match.options["all"])
        await pilot.pause(0.1)

        assert await sent(pilot, app, scene) == ("all", "contains")


# ----------------------------------------------------------------------------
async def test_an_edit_and_its_reset_show_the_filter_s_own(scene):
    """The keys start on the one that is on. Break: start every form on the
    usual values, or the keys on the first button."""
    scene.flow(filters=EVERY, plan=EDIT_PLAN)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        form = app.screen
        await settle(pilot, lambda: form.opened_state is not None)

        assert settings(app) == ("all", "is")

        app.screen.query_one("#match").focus()
        await pilot.pause()
        await pilot.press("space")
        await pilot.pause()

        assert settings(app) == ("all", "is")
        assert form.check_action("reset", ()) is None

        pick(form, "#match", "any")
        pick(form, "#compare", "matches")
        await pilot.pause()

        assert settings(app) == ("any", "matches")

        await pilot.press("ctrl+o")
        await reach(pilot, app, ResetScreen)
        await pilot.press("y")
        await settle(pilot, lambda: not form.is_attached)
        await reach(pilot, app, AddScreen)

        assert settings(app) == ("all", "is")
        assert await sent(pilot, app, scene) == ("all", "is")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("size", "lines"),
    [
        ((60, 20), (2, 3)),
        (SMALL, (2, 3)),
        ((100, 30), (1, 3)),
        ((160, 40), (1, 1)),
    ],
)
async def test_one_line_where_they_fit_else_one_under_the_other(
    scene, size, lines
):
    """Every button whole at each width. Break: lay them out on one line
    whatever the width."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_scratch(pilot, app)
        await pilot.pause(0.2)

        for ident, rows in zip(("#match", "#compare"), lines, strict=True):
            choice = app.screen.query_one(ident, RadioChoice)

            assert choice.region.height == rows
            assert all(
                choice.region.contains_region(each.region)
                and each.region.width >= each.label.cell_length + 5
                for each in choice.options.values()
            )


# ----------------------------------------------------------------------------
async def test_the_search_form_has_the_same_buttons(scene):
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        form = await open_find(pilot, app)

        assert settings(app) == ("all", "contains")

        form.query_one("#match").focus()
        await pilot.pause()
        await pilot.press("left", "enter")
        await pilot.pause()

        assert app.screen is form
        assert settings(app) == ("any", "contains")
