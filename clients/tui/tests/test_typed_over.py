"""A question never opens over what the user has opened meanwhile (#521):
the command list, the keys and the menus stay live while a change is
planned, and a letter typed there would answer the question. Each plan is
held, one of the three opened over the screen, and the answer typed."""

import pytest
from conftest import CAPABILITIES, reach, settle
from mailctl_tui import screens
from mailctl_tui.folders import FolderNameScreen
from mailctl_tui.frame import CommandScreen, KeyMapScreen, MenuScreen
from mailctl_tui.remove import MoveListedToScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.wait import Wait
from test_delete import IN_TRASH, SMALL, idle, scenery, sent, start
from test_delete_all import ready, scene_of
from test_filter_change import KEYS, METHODS, PlaceScreen
from test_filter_view import five, on_filters, shown_at
from test_flow import open_form
from test_folder_actions import on_folder
from test_folder_actions import scenery as folder_scene
from test_folder_alias import alias_plan, plan_it
from test_follow import listing, message, shows
from textual.widgets._select import SelectOverlay

OVERLAYS = {
    "ctrl+p": CommandScreen,
    "question_mark": KeyMapScreen,
    "f10": MenuScreen,
}
STOPPED = "Stopped; nothing was changed."


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
async def typed_over(pilot, app, scene, overlay: str, *typed: str) -> None:
    """With a plan held, open ``overlay`` over the screen, let the plan be
    answered, type ``typed``, and close the overlay again."""
    screen = app.screen
    await settle(pilot, lambda: "held" in scene.seen())
    await settle(pilot, lambda: isinstance(screen.wait, Wait))
    await pilot.press(overlay)
    await reach(pilot, app, OVERLAYS[overlay])
    over = app.screen

    if overlay == "ctrl+p":
        await pilot.press("c", "o", "p")

    scene.release()
    await settle(pilot, lambda: screen.wait is None)
    await pilot.pause(0.2)
    await pilot.press(*typed)
    await pilot.pause(0.2)

    executed = [
        method
        for method in scene.seen()["methods"]
        if method.endswith(".execute")
    ]

    assert executed == []
    assert app.screen is over

    await pilot.press("escape")

    # The command list's first Escape may only empty it.
    if app.screen is over:
        await pilot.press("escape")

    await settle(pilot, lambda: app.screen is screen)
    await settle(pilot, lambda: screen.note_words == STOPPED)


# ----------------------------------------------------------------------------
def all_dropped(scene) -> bool:
    """Whether every plan the API made has been discarded."""
    methods = scene.seen()["methods"]

    return methods.count("plan.discard") == sum(
        method.endswith(".plan") for method in methods
    )


# ############################################################################
# Filters
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, (60, 20)], ids=["80x24", "60x20"])
@pytest.mark.parametrize("overlay", OVERLAYS)
@pytest.mark.parametrize("action", KEYS)
async def test_no_filter_changes_on_a_letter_typed_over_it(
    scene, size, overlay, action
):
    """Break: open the question whatever is over Filters."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        hold=f"{METHODS[action]}.plan",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await pilot.press(KEYS[action])

        if action == "move_filter":
            await reach(pilot, app, PlaceScreen)
            await pilot.press("up", "enter")
            await reach(pilot, app, FiltersScreen)

        await typed_over(pilot, app, scene, overlay, "y")
        await settle(pilot, lambda: all_dropped(scene))

        # The keys are the user's again.
        assert screen.wanted("switch")
        assert len(screen.names) == 5


# ############################################################################
# Mail
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("overlay", OVERLAYS)
@pytest.mark.parametrize(
    ("key", "typed", "changes"),
    [
        ("D", "Y", {}),
        ("delete", "Y", {"listing": IN_TRASH}),
        ("X", "y", {}),
    ],
    ids=["for good", "in the trash", "every one listed"],
)
async def test_no_message_goes_on_a_letter_typed_over_it(
    scene, overlay, key, typed, changes
):
    """Break: ask about the delete whatever is over Mail."""
    scenery(scene, hold="mail.delete.plan", **changes)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press(key)
        await typed_over(pilot, app, scene, overlay, typed)
        await settle(pilot, lambda: all_dropped(scene))
        await idle(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("overlay", OVERLAYS)
async def test_no_match_goes_on_a_letter_typed_over_it(scene, overlay):
    """Those listed, or all that match: both plans dropped. Break: ask
    which whatever is over Mail."""
    scene_of(scene, hold="mail.delete.plan", hold_from=2)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene)
        await pilot.press("X")
        await typed_over(pilot, app, scene, overlay, "y")
        await settle(pilot, lambda: all_dropped(scene))
        await idle(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("overlay", OVERLAYS)
async def test_the_limit_stays_on_a_letter_typed_over_it(scene, overlay):
    """Break: offer to raise the limit whatever is over Mail."""
    first = listing()["messages"][0]
    many = {
        **listing(),
        "messages": [{**first, "uid": 1000 - n} for n in range(501)],
    }
    scenery(
        scene,
        listing=many,
        messages={},
        message=message(1000),
        hold="mail.delete.plan",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shows(pilot, app, 1000)
        await pilot.press("X")
        await typed_over(pilot, app, scene, overlay, "l")
        await idle(pilot, app)

        assert sent(scene, "mail.delete.plan") == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("overlay", OVERLAYS)
@pytest.mark.parametrize(
    ("total", "page", "typed", "hold"),
    [
        (45, 20, "y", {"hold": "mail.search", "hold_with": "previews"}),
        (45, 20, "y", {"hold": "mail.move.plan", "hold_from": 2}),
        (20, 20, "y", {"hold": "mail.move.plan"}),
        (501, 501, "l", {"hold": "mail.move.plan"}),
    ],
    ids=["counting", "listed or all", "every one listed", "the limit"],
)
async def test_no_group_moves_on_a_letter_typed_over_it(
    scene, overlay, total, page, typed, hold
):
    """Check 33 of #647. Break: ask about the move whatever is over
    Mail."""
    scene_of(scene, total=total, page=page, **hold)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, page=page)
        await pilot.press("M")
        await reach(pilot, app, MoveListedToScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press("a", "r", "c", "enter")
        await reach(pilot, app, MailScreen)
        await typed_over(pilot, app, scene, overlay, typed)

        if typed == "y":
            await settle(pilot, lambda: all_dropped(scene))

        else:
            # Refused, so there was no plan to drop, and none is made anew.
            assert sent(scene, "mail.move.plan") == 1

        await idle(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, (60, 20)], ids=["80x24", "60x20"])
@pytest.mark.parametrize("overlay", OVERLAYS)
@pytest.mark.parametrize(
    ("key", "method"), [("N", "folder.create"), ("e", "folder.rename")]
)
async def test_no_folder_changes_on_a_letter_typed_over_it(
    scene, size, overlay, key, method
):
    """Check 17 of #526. Break: open the folder's question whatever is over
    Mail."""
    folder_scene(scene, hold=f"{method}.plan")
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Lists")
        await pilot.press(key)
        await reach(pilot, app, FolderNameScreen)
        await pilot.press("ctrl+u", *"New", "enter")
        await reach(pilot, app, MailScreen)
        await typed_over(pilot, app, scene, overlay, "y")
        await settle(pilot, lambda: all_dropped(scene))
        await idle(pilot, app)


# ############################################################################
# The filter form
# ############################################################################


# ----------------------------------------------------------------------------
# A ``?`` in the form is typed into its field.
@pytest.mark.parametrize("overlay", ["ctrl+p", "f10"])
@pytest.mark.parametrize("alias", [False, True], ids=["plan", "folder name"])
async def test_no_filter_is_saved_on_a_letter_typed_over_it(
    scene, overlay, alias
):
    """Neither the plan, whose ``y`` saves it, nor the question about the
    folder's name before it. Break: open either whatever is over the
    form."""
    scene.flow(
        hold="filter.add.plan", **({"plan": alias_plan()} if alias else {})
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        if alias:
            await plan_it(pilot, app)

        else:
            await open_form(pilot, app)
            await pilot.press("ctrl+s")

        await typed_over(pilot, app, scene, overlay, "y", "y")
        await settle(pilot, lambda: all_dropped(scene))
