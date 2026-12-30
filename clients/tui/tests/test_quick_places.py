"""The keys of :mod:`test_quick_scroll` in every other place that scrolls
(#655), against the stub: the forms, the popups, the screens and the lists.

Each place is opened as a user opens it, with more in it than fits, and
the keys are pressed with nothing drawn between them."""

import copy
from collections.abc import Callable
from typing import NamedTuple

import pytest
from conftest import PLAN, awake, find, open_find, reach, settle
from mailctl_tui.about import AboutScreen
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import StoppedScreen
from mailctl_tui.folders import FolderChangeScreen
from mailctl_tui.frame import KeyMapScreen
from mailctl_tui.matches import FolderSelect
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.tree import FolderTree
from reply_support import replying, reviewed, start
from test_app import ALERT
from test_delete import uids
from test_filter_view import many, on_filters
from test_flow import open_plan, ready
from test_folder_actions import name_it, on_folder, scenery
from test_folder_choice import chooser
from test_follow import listing
from test_form import open_scratch
from test_quick_scroll import message_pane, together
from test_reload import UIDS, folder_of, item, on_message, view
from test_save_apply import apply_plan, from_filters
from test_tree import folders
from textual.containers import ScrollableContainer, VerticalScroll
from textual.widget import Widget
from textual.widgets import DataTable, OptionList, RichLog, Static
from textual.widgets._select import SelectOverlay

LINES = "\n".join(f"line {line}" for line in range(60))


# ############################################################################
# Where each place is, and how it is opened
# ############################################################################


# ----------------------------------------------------------------------------
async def key_map(pilot, app) -> Widget:
    await ready(pilot, app)
    await pilot.press("question_mark")
    await reach(pilot, app, KeyMapScreen)

    return app.screen.query_one(VerticalScroll)


# ----------------------------------------------------------------------------
async def about(pilot, app) -> Widget:
    await ready(pilot, app)
    app.action_about()
    await reach(pilot, app, AboutScreen)

    return app.screen.query_one(ScrollableContainer)


# ----------------------------------------------------------------------------
async def folder_question(pilot, app) -> Widget:
    await on_folder(pilot, app, "Lists.GitHub")
    await name_it(pilot, app, "e", "Code")
    await reach(pilot, app, FolderChangeScreen)

    return app.screen.query_one(ScrollableContainer)


# ----------------------------------------------------------------------------
def long_failure(scene) -> None:
    scene.flow(refuse="filter.list", refusal_message="no answer " * 80)


# ----------------------------------------------------------------------------
async def error_popup(pilot, app) -> Widget:
    await reach(pilot, app, ErrorScreen)

    return app.screen.query_one(ScrollableContainer)


# ----------------------------------------------------------------------------
async def add_form(pilot, app) -> Widget:
    await open_scratch(pilot, app)

    return app.screen.query_one(VerticalScroll)


# ----------------------------------------------------------------------------
async def find_form(pilot, app) -> Widget:
    await ready(pilot, app)
    form = await open_find(pilot, app)

    for count in range(3, 9):
        await pilot.press("ctrl+n")
        await settle(pilot, lambda count=count: len(form.when.rows()) == count)

    form.start().focus()

    return form.query_one(VerticalScroll)


# ----------------------------------------------------------------------------
async def save_plan(pilot, app) -> Widget:
    await open_plan(pilot, app)
    await pilot.press("v")

    return app.screen.query_one(VerticalScroll)


# ----------------------------------------------------------------------------
async def apply_screen(pilot, app) -> Widget:
    await from_filters(pilot, app)
    await pilot.press("enter")
    await settle(pilot, lambda: app.screen.state == app.screen.PLANNED)
    app.screen.query_one("#apply-text", Static).update(LINES)
    pane = app.screen.query_one(VerticalScroll)
    pane.focus()

    return pane


# ----------------------------------------------------------------------------
def long_reply(scene) -> None:
    replying(scene, start(quote=LINES))


# ----------------------------------------------------------------------------
async def reply_review(pilot, app) -> Widget:
    screen = await reviewed(pilot, app)

    return screen.query_one("#review-pane")


# ----------------------------------------------------------------------------
async def stopped(pilot, app) -> Widget:
    await ready(pilot, app)
    await find(pilot, app)
    await awake(pilot, app, StoppedScreen)

    return app.screen.query_one(VerticalScroll)


# ----------------------------------------------------------------------------
async def alerts(pilot, app) -> Widget:
    await settle(pilot, lambda: len(app.alerts) == 60)
    await pilot.press("3")
    await reach(pilot, app, AccountScreen)
    log = app.screen.query_one("#account-alerts", RichLog)
    log.focus()

    return log


# ----------------------------------------------------------------------------
async def filters_alerts(pilot, app) -> Widget:
    await settle(pilot, lambda: len(app.alerts) == 60)
    log = (await on_filters(pilot, app)).query_one("#alerts", RichLog)
    log.focus()
    await settle(pilot, lambda: log.has_focus)

    return log


class Place(NamedTuple):
    """A place that scrolls: how it is opened, and what is in it."""

    opened: Callable
    scenery: Callable
    size: tuple[int, int] = (60, 20)


# ----------------------------------------------------------------------------
def flow(**changes) -> Callable:
    return lambda scene: scene.flow(**changes)


LONG_PLAN = copy.deepcopy(PLAN)
LONG_PLAN["plan"]["diff"]["text"] = LINES

ABOUT = {
    "mailctl": "1.1.0",
    "commit": None,
    "python": "3.13.1",
    "libraries": [
        {"name": f"library{number}", "version": "1.0"} for number in range(40)
    ],
    "protocol": 1,
}

ALERTS = [
    {**ALERT, "alert": {**ALERT["alert"], "text": f"Alert {n}"}}
    for n in range(60)
]

PLACES = {
    "key map": Place(key_map, flow(), (60, 12)),
    "about": Place(about, flow(about=ABOUT)),
    "folder question": Place(
        folder_question,
        lambda scene: scenery(
            scene,
            folder_plan={
                "filters": [{"filter": f"filter-{n:02}"} for n in range(60)]
            },
        ),
    ),
    "error popup": Place(error_popup, long_failure, (60, 12)),
    "add form": Place(add_form, flow(), (60, 14)),
    "find form": Place(find_form, flow()),
    "save plan": Place(save_plan, flow(plan=LONG_PLAN)),
    "apply": Place(apply_screen, flow(apply_plans=[apply_plan()])),
    "reply review": Place(reply_review, long_reply),
    "stopped": Place(
        stopped, flow(die_on="mail.search", die_said=LINES), (60, 12)
    ),
    "alerts": Place(alerts, flow(alerts=ALERTS)),
    "alerts on Filters": Place(filters_alerts, flow(alerts=ALERTS)),
}

# Whether it starts at its end, what is then pressed, all at once, and the
# line at the top after it, given the last there can be and a page's height.
# Not Home and End: in a form they are the field's.
MOVES: dict[str, tuple[bool, list[str], Callable[[int, int], int]]] = {
    "down": (False, ["down"] * 5, lambda last, page: min(5, last)),
    "up": (True, ["up"] * 5, lambda last, page: max(last - 5, 0)),
    "page down": (
        False,
        ["pagedown"] * 2,
        lambda last, page: min(2 * page, last),
    ),
    "page up": (
        True,
        ["pageup"] * 2,
        lambda last, page: max(0, last - 2 * page),
    ),
}


# ----------------------------------------------------------------------------
async def pressed(pilot, app, pane, at_end, keys, line) -> None:
    """Press ``keys`` on ``pane`` once it is at rest, and check that it
    ends on ``line``."""
    await settle(pilot, lambda: pane.max_scroll_y > 1)
    await pilot.wait_for_scheduled_animations()
    pane.scroll_to(
        y=pane.max_scroll_y if at_end else 0, animate=False, immediate=True
    )
    await pilot.pause(0.1)
    want = line(pane.max_scroll_y, pane.scrollable_content_region.height)

    together(app, keys)
    await settle(pilot, lambda: pane.scroll_y == want)

    # There to stay, not on its way past.
    await pilot.wait_for_scheduled_animations()
    assert pane.scroll_y == pane.scroll_target_y == want


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("place", PLACES)
async def test_quick_presses_each_move_it(scene, place, move):
    where = PLACES[place]
    where.scenery(scene)
    app = scene.app()

    async with app.run_test(size=where.size) as pilot:
        pane = await where.opened(pilot, app)
        await pressed(pilot, app, pane, *MOVES[move])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "place", ["key map", "about", "folder question", "error popup"]
)
async def test_home_and_end_move_a_popups_words(scene, place):
    where = PLACES[place]
    where.scenery(scene)
    app = scene.app()

    async with app.run_test(size=where.size) as pilot:
        pane = await where.opened(pilot, app)
        focused = app.focused

        await pressed(pilot, app, pane, False, ["end"], lambda last, _: last)
        await pressed(pilot, app, pane, True, ["home"], lambda *_: 0)
        await pressed(
            pilot,
            app,
            pane,
            False,
            ["end", "up", "up"],
            lambda last, _: last - 2,
        )

        # The key map's words have the focus; in the others it stays on
        # Close.
        close = None if place == "key map" else app.screen.query_one("#close")
        assert app.focused is focused is (close or pane)


# ############################################################################
# Lists
# ############################################################################


# ----------------------------------------------------------------------------
async def message_list(pilot, app) -> DataTable:
    await settle(pilot, lambda: bool(uids(app)))
    await on_message(pilot, app, UIDS[0])

    return app.screen.query_one("#messages", DataTable)


# ----------------------------------------------------------------------------
async def filter_list(pilot, app) -> DataTable:
    return (await on_filters(pilot, app)).query_one("#filters", DataTable)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("keys", ["down", "up", "pagedown", "pageup"])
@pytest.mark.parametrize("opened", [message_list, filter_list])
async def test_a_lists_cursor_moves_and_stays_in_sight(scene, opened, keys):
    numbers = [UIDS[0], *range(900, 959)]
    folder_of(
        scene,
        filters=many(60),
        listing={
            **listing(),
            "messages": [item(uid) for uid in numbers],
        },
        messages={str(uid): view(uid) for uid in numbers},
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        table = await opened(pilot, app)
        table.focus()
        await settle(pilot, lambda: table.has_focus and table.max_scroll_y > 0)
        page = table.scrollable_content_region.height - table.header_height
        back = keys in ("up", "pageup")
        table.move_cursor(row=59 if back else 0, animate=False)
        await pilot.pause(0.1)
        rows = 3 * (page if keys.startswith("page") else 1)

        together(app, [keys] * 3)
        await pilot.pause(0.2)
        await pilot.wait_for_scheduled_animations()

        # A page is the rows in sight, or one fewer.
        moved = abs(table.cursor_row - (59 if back else 0))
        assert rows - 3 <= moved <= rows
        assert moved == rows or keys.startswith("page")
        top = table.scroll_offset.y
        assert top <= table.cursor_row < top + page


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("keys", ["down", "pagedown"])
async def test_a_drop_downs_highlight_moves_and_stays_in_sight(scene, keys):
    scene.flow(folders=folders(*(f"Folder-{n:02}" for n in range(80))))
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await open_scratch(pilot, app)
        select = await chooser(pilot, app)
        assert isinstance(select, FolderSelect)
        select.focus()
        await pilot.press("enter")
        overlay = select.query_one(SelectOverlay)
        await settle(pilot, lambda: overlay.has_focus)
        await in_sight(pilot, app, overlay, keys)


# ----------------------------------------------------------------------------
async def in_sight(pilot, app, options: OptionList, key: str) -> None:
    await settle(pilot, lambda: options.max_scroll_y > 0)
    before = options.highlighted or 0
    page = options.scrollable_content_region.height

    together(app, [key] * 3)
    await pilot.pause(0.2)

    after = options.highlighted
    assert after is not None
    moved = after - before
    # A line between groups is passed over.
    assert moved >= 3 * (page if key == "pagedown" else 1) - 3
    top = options.scroll_offset.y
    assert top <= options._index_to_line[after] < top + page


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("keys", ["down", "pagedown"])
async def test_the_folder_trees_cursor_moves_and_stays_in_sight(scene, keys):
    folder_of(
        scene,
        folders=folders("INBOX", *(f"Folder {n:02}" for n in range(80))),
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await message_pane(pilot, app)
        tree = app.screen.query_one(FolderTree)
        tree.focus()
        await settle(pilot, lambda: tree.has_focus and tree.max_scroll_y > 0)
        page = tree.scrollable_content_region.height
        before = tree.cursor_line

        together(app, [keys] * 3)
        await pilot.pause(0.2)
        await pilot.wait_for_scheduled_animations()

        moved = tree.cursor_line - before
        rows = 3 * (page if keys == "pagedown" else 1)
        assert rows - 3 <= moved <= rows
        assert tree.scroll_y <= tree.cursor_line < tree.scroll_y + page
