"""Keys pressed faster than the screen is drawn each move the text (#652),
against the stub. Before it, five quick presses of ``j`` moved a message
one line.

The keys are posted together, as a terminal sends them: Pilot's own
``press`` waits for each key's scroll to end before the next, so it never
showed the fault."""

from collections.abc import Callable

import pytest
from conftest import settle
from mailctl_tui.filterview import FilterText
from mailctl_tui.screens import Reader
from mailctl_tui.scroll import TextPane
from mailctl_tui.tree import FolderTree
from test_delete import uids
from test_filter_view import on_filters, with_big
from test_reload import UIDS, folder_of, on_message
from test_tree import folders
from textual import events

SIZE = (80, 24)

# What is pressed, all at once, and the line then at the top, given the
# last line there can be and the height of a page.
MOVES: dict[str, tuple[list[str], Callable[[int, int], int]]] = {
    "j": (["j"] * 5, lambda last, page: 5),
    "down": (["down"] * 5, lambda last, page: 5),
    "j then k": (["j"] * 9 + ["k"] * 4, lambda last, page: 5),
    "k from the end": (["G"] + ["k"] * 5, lambda last, page: last - 5),
    "up from the end": (["end"] + ["up"] * 5, lambda last, page: last - 5),
    "page down": (["pagedown"] * 2, lambda last, page: 2 * page),
    "page up": (["G"] + ["pageup"] * 2, lambda last, page: last - 2 * page),
    "j past the end": (["j"] * 80 + ["k"], lambda last, page: last - 1),
    "k past the top": (["j"] + ["k"] * 3 + ["j"], lambda last, page: 1),
    "home then j": (["G", "home", "j"], lambda last, page: 1),
}


# ----------------------------------------------------------------------------
def together(app, keys: list[str]) -> None:
    """Press ``keys`` with nothing drawn between them."""
    for key in keys:
        app.post_message(events.Key(key, key if len(key) == 1 else None))


# ----------------------------------------------------------------------------
async def message_pane(pilot, app) -> TextPane:
    await settle(pilot, lambda: bool(uids(app)))
    await on_message(pilot, app, UIDS[0])

    return app.screen.query_one(Reader)


# ----------------------------------------------------------------------------
async def source_pane(pilot, app) -> TextPane:
    pane = await message_pane(pilot, app)
    await pilot.press("u")
    await settle(pilot, lambda: app.screen.source is not None)

    return pane


# ----------------------------------------------------------------------------
async def filter_pane(pilot, app) -> TextPane:
    await on_filters(pilot, app)
    await pilot.press("G", "u")

    return app.screen.query_one(FilterText)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("opened", [message_pane, source_pane, filter_pane])
async def test_quick_presses_each_move_the_text(scene, opened, move):
    document = with_big()
    big = document["filters"][-1]
    big["source"] = "\n".join(f"# line {line}" for line in range(60))
    folder_of(scene, filters=document)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        pane = await opened(pilot, app)
        page = pane.scrollable_content_region.height
        await settle(pilot, lambda: pane.max_scroll_y > 2 * page)
        pane.focus()
        await settle(pilot, lambda: pane.has_focus and pane.scroll_y == 0)
        keys, line = MOVES[move]
        want = line(pane.max_scroll_y, page)

        together(app, keys)
        await settle(pilot, lambda: pane.scroll_y == want)

        # There to stay, not on its way past.
        await pilot.wait_for_scheduled_animations()
        assert pane.scroll_y == pane.scroll_target_y == want


# ----------------------------------------------------------------------------
async def test_home_just_after_end_keeps_the_folder_in_sight(scene):
    names = [f"Folder {number:02}" for number in range(50)]
    folder_of(scene, folders=folders("INBOX", *names))
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_pane(pilot, app)
        tree = app.screen.query_one(FolderTree)
        tree.focus()
        await settle(
            pilot,
            lambda: tree.has_focus and tree.max_scroll_y > tree.size.height,
        )

        together(app, ["end", "home", "j"])
        await settle(pilot, lambda: tree.cursor_line == 1)
        await pilot.wait_for_scheduled_animations()
        assert tree.scroll_y == 0
