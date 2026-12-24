"""Letters typed in an open list that find nothing, then Enter (#683):
nothing is chosen, so nothing is sent, the list stays open, and it says
so. Every popup and form with such a list, against the stub."""

import pytest
from conftest import open_find, reach, settle
from mailctl_tui import screens
from mailctl_tui.folders import FolderNameScreen
from mailctl_tui.matches import FindingOverlay, HeaderSelect, ListSelect
from mailctl_tui.remove import (
    MoveFolder,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScreen,
)
from mailctl_tui.screens import FormField, MailScreen
from test_delete import FOLDERS, SMALL, idle, scenery, sent, start
from test_folder_actions import on_folder
from test_folder_choice import chooser
from test_form import open_scratch
from test_legibility import text
from test_subfolder import ask
from textual import events
from textual.widgets._select import SelectOverlay

NARROW = (60, 20)
SIZES = pytest.mark.parametrize(
    "size", [SMALL, NARROW], ids=["80x24", "60x20"]
)


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ############################################################################
# The lists, each opened
# ############################################################################


# ----------------------------------------------------------------------------
async def drop(pilot, app, select: ListSelect) -> ListSelect:
    """``select``, opened by Enter where it is not open yet."""
    if not select.expanded:
        select.scroll_visible(animate=False)
        select.focus()
        await pilot.press("enter")

    await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
    await pilot.pause()

    return select


# ----------------------------------------------------------------------------
async def move(pilot, app) -> ListSelect:
    await start(pilot, app)
    await pilot.press("m")
    await reach(pilot, app, MoveScreen)
    select = app.screen.query_one(MoveFolder)
    await settle(pilot, lambda: select.expanded)

    return await drop(pilot, app, select)


# ----------------------------------------------------------------------------
async def move_listed(pilot, app) -> ListSelect:
    await start(pilot, app)
    await pilot.press("M")
    await reach(pilot, app, MoveListedToScreen)
    select = app.screen.query_one(MoveFolder)
    await settle(pilot, lambda: select.expanded)

    return await drop(pilot, app, select)


# ----------------------------------------------------------------------------
async def form(pilot, app) -> ListSelect:
    await open_scratch(pilot, app)

    return await drop(pilot, app, await chooser(pilot, app))


# ----------------------------------------------------------------------------
async def form_header(pilot, app) -> ListSelect:
    await open_scratch(pilot, app)

    return await drop(pilot, app, app.screen.query_one(HeaderSelect))


# ----------------------------------------------------------------------------
async def search(pilot, app) -> ListSelect:
    await start(pilot, app)
    popup = await open_find(pilot, app)

    return await drop(pilot, app, popup.query_one("#find-folder", ListSelect))


# ----------------------------------------------------------------------------
async def subfolder(pilot, app) -> ListSelect:
    await open_scratch(pilot, app)
    popup = await ask(pilot, app)

    return await drop(
        pilot, app, popup.query_one("#subfolder-parent", ListSelect)
    )


# ----------------------------------------------------------------------------
async def new_folder(pilot, app) -> ListSelect:
    await on_folder(pilot, app, "Archive")
    await pilot.press("N")
    await reach(pilot, app, FolderNameScreen)

    return await drop(
        pilot, app, app.screen.query_one("#subfolder-parent", ListSelect)
    )


LISTS = [move, move_listed, form, form_header, search, subfolder, new_folder]
EVERY = pytest.mark.parametrize("opened", LISTS)


# ############################################################################
# Nothing found
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@EVERY
async def test_letters_that_find_nothing_choose_nothing(scene, opened, size):
    """Break: let Enter take the entry the highlight was left on."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        select = await opened(pilot, app)
        screen, value = app.screen, select.value
        await pilot.press(*"zzz", "enter")
        await pilot.pause(0.1)

        assert app.screen is screen
        assert select.expanded
        assert select.value == value
        assert sent(scene, "mail.move.plan") == 0
        assert sent(scene, "mail.move.execute") == 0

        what = "header" if opened is form_header else "folder"

        assert f"No {what} here has that name." in text(app)

        # Once a key moves the highlight, Enter chooses again and the words
        # go.
        await pilot.press("down")

        assert "here has that name" not in text(app)

        await pilot.press("enter")
        await settle(pilot, lambda: not select.expanded)


# ----------------------------------------------------------------------------
async def test_letters_found_then_lost_choose_nothing(scene):
    """``arx`` finds Archive at ``ar`` and loses it at ``x``. Break: go by
    whether any letter was found."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await move(pilot, app)
        await pilot.press(*"arx", "enter")
        await pilot.pause(0.1)

        assert select.expanded
        assert sent(scene, "mail.move.plan") == 0


# ----------------------------------------------------------------------------
async def test_a_pause_before_enter_chooses_nothing_either(scene):
    """Textual forgets the letters after 0.7 seconds, and the next ones
    start a new search. Break: go by the letters it still holds."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await move(pilot, app)
        overlay = select.query_one(FindingOverlay)
        await pilot.press(*"zzz")
        await settle(pilot, lambda: not overlay._search_query)
        await pilot.press("enter")
        await pilot.pause(0.1)

        assert select.expanded
        assert sent(scene, "mail.move.plan") == 0

        await pilot.press(*"arc", "enter")
        await settle(pilot, lambda: sent(scene, "mail.move.execute") == 1)
        await idle(pilot, app)

        assert scene.params("mail.move.plan")[0]["destination"] == "Archive"


# ############################################################################
# What still chooses
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["arrow", "click"])
async def test_a_folder_picked_by_arrow_or_click_after_the_letters_is_used(
    scene, how
):
    """``in`` finds INBOX first, and the click is on it, where the highlight
    already is. Break: keep saying the letters found nothing until other
    letters find a folder."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await move(pilot, app)
        await pilot.press(*"inzzz")

        if how == "arrow":
            await pilot.press("down", "enter")

        else:
            await pilot.click(select.query_one(FindingOverlay), offset=(3, 1))

        await settle(pilot, lambda: sent(scene, "mail.move.execute") == 1)
        await idle(pilot, app)

        assert scene.params("mail.move.plan")[0]["destination"] == (
            "Deleted Items" if how == "arrow" else "INBOX"
        )


# ----------------------------------------------------------------------------
async def test_the_only_folder_can_be_gone_to(scene):
    """Down leaves the highlight on the only folder. Break: go by the
    highlight having changed."""
    only = [
        each
        for each in FOLDERS["folders"]
        if each["name"] in ("INBOX.Lists", "Archive")
    ]
    scenery(scene, folders={**FOLDERS, "folders": only})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await move(pilot, app)

        assert len(select.entries) == 1

        await pilot.press(*"arx", "down", "enter")
        await settle(pilot, lambda: sent(scene, "mail.move.execute") == 1)
        await idle(pilot, app)


# ----------------------------------------------------------------------------
async def test_letters_in_the_part_cut_out_of_a_long_name_find_it(scene):
    """The list shows a long name's two ends. Break: search only what is
    shown, which would say no folder has that name."""
    long = f"Work.{'a' * 30}.middle.{'b' * 30}"
    first = FOLDERS["folders"][0]
    folders = [*FOLDERS["folders"], {**first, "name": long}]
    scenery(scene, folders={**FOLDERS, "folders": folders})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await move(pilot, app)

        assert "middle" not in text(app)

        await pilot.press(*"middle", "enter")
        await settle(pilot, lambda: sent(scene, "mail.move.plan") == 1)

        assert scene.params("mail.move.plan")[0]["destination"] == long


# ----------------------------------------------------------------------------
async def test_the_group_move_goes_on_with_a_folder_found(scene):
    """Break: keep the refusal once letters find a folder."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        overlay = (await move_listed(pilot, app)).query_one(FindingOverlay)
        await pilot.press(*"zzz", "enter")
        await settle(pilot, lambda: not overlay._search_query)
        await pilot.press(*"arc", "enter")
        await reach(pilot, app, MoveListedScreen)

        assert sent(scene, "mail.move.execute") == 0


# ----------------------------------------------------------------------------
async def test_a_new_folder_can_still_be_typed_in_the_form(scene):
    """Break: refuse Enter on ``New folder...`` as on a name not found."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await form(pilot, app)
        overlay = app.focused
        await pilot.press(*"Brand", "enter")
        await settle(pilot, lambda: not overlay._search_query)
        await pilot.press(*"new", "enter")
        await settle(pilot, lambda: isinstance(app.focused, FormField))
        await pilot.press(*"Brand")

        assert app.screen.query_one("#move_to", FormField).value == "Brand"


# ############################################################################
# Backspace, and the row the highlight is left on
# ############################################################################


# ----------------------------------------------------------------------------
@EVERY
async def test_backspaces_that_leave_no_letter_clear_the_words(scene, opened):
    """The words stay while the letters left find nothing, and with none
    left the highlight is where it was. Break: leave the letters or the
    words until Textual's 0.7 seconds are up."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        overlay = (await opened(pilot, app)).query_one(FindingOverlay)
        start_at = overlay.highlighted
        await pilot.press(*"zzz", "backspace", "backspace")

        assert "here has that name" in text(app)

        await pilot.press("backspace")

        assert "here has that name" not in text(app)
        assert overlay.highlighted == start_at

        # One more takes nothing off, and the next letter starts afresh.
        await pilot.press("backspace", "i")

        assert overlay.highlighted is not None
        assert "i" in overlay.names[overlay.highlighted].lower()
        assert "here has that name" not in text(app)


# ----------------------------------------------------------------------------
def with_receipts() -> dict:
    first = FOLDERS["folders"][0]
    names = ("Projects.Alpha", "Receipts")

    return {
        **FOLDERS,
        "folders": [
            *FOLDERS["folders"],
            *({**first, "name": name} for name in names),
        ],
    }


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pause", [False, True], ids=["", "pause"])
@pytest.mark.parametrize(("wrong", "right"), [("receiz", "p"), ("recx", "e")])
async def test_a_letter_corrected_finds_the_folder_meant(
    scene, wrong, right, pause
):
    """Before and after Textual forgets the letters. Break: clear every
    letter, so ``p`` alone finds Projects.Alpha; or keep none to correct
    once they are forgotten."""
    scenery(scene, folders=with_receipts())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        overlay = (await move(pilot, app)).query_one(FindingOverlay)
        await pilot.press(*wrong)

        assert "here has that name" in text(app)

        if pause:
            await settle(pilot, lambda: not overlay._search_query)

        await pilot.press("backspace", right, "enter")
        await settle(pilot, lambda: sent(scene, "mail.move.execute") == 1)
        await idle(pilot, app)

        assert scene.params("mail.move.plan")[0]["destination"] == "Receipts"


# ----------------------------------------------------------------------------
async def test_letters_found_then_taken_off_leave_no_folder(scene):
    """``m`` opened on no folder. Break: leave the highlight where the
    letters put it."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await move(pilot, app)
        overlay = select.query_one(FindingOverlay)
        await pilot.press(*"ar")

        assert overlay.highlighted is not None

        await pilot.press("backspace", "backspace", "enter")
        await pilot.pause(0.1)

        assert overlay.highlighted is None
        assert select.expanded
        assert sent(scene, "mail.move.plan") == 0


# ----------------------------------------------------------------------------
async def test_backspace_after_an_arrow_leaves_the_folder_gone_to(scene):
    """Break: go back to what the letters before the arrow found."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        overlay = (await move(pilot, app)).query_one(FindingOverlay)
        await pilot.press(*"arc", "home", "backspace")

        assert overlay.highlighted == 0


# ----------------------------------------------------------------------------
async def test_the_row_enter_would_not_take_is_not_drawn_as_chosen(scene):
    """The row is drawn as in a list without the focus. Break: leave it
    drawn as chosen."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        overlay = (await form(pilot, app)).query_one(FindingOverlay)

        def style():
            return overlay.get_component_rich_style(
                "option-list--option-highlighted"
            )

        chosen = style()
        await pilot.press(*"zzz")
        await pilot.pause()

        assert chosen.reverse
        assert not style().reverse
        assert style().underline

        await pilot.press("down")
        await pilot.pause()

        assert style() == chosen


# ############################################################################
# The moves open on no folder
# ############################################################################

MOVES = pytest.mark.parametrize(
    ("opened", "after"),
    [(move, MailScreen), (move_listed, MoveListedScreen)],
    ids=["m", "M"],
)


# ----------------------------------------------------------------------------
@MOVES
async def test_enter_alone_moves_nothing_and_down_goes_to_the_first(
    scene, opened, after
):
    """Break: open the list on its first folder, as Textual does."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        select = await opened(pilot, app)
        overlay = select.query_one(FindingOverlay)
        popup = app.screen

        assert overlay.highlighted is None

        await pilot.press("enter")
        await pilot.pause(0.1)

        assert app.screen is popup
        assert select.expanded
        assert sent(scene, "mail.move.plan") == 0

        await pilot.press("down")

        assert overlay.highlighted == 0

        await pilot.press("enter")
        await reach(pilot, app, after)

        if opened is move:
            await settle(pilot, lambda: sent(scene, "mail.move.execute") == 1)
            await idle(pilot, app)

            assert scene.params("mail.move.plan")[0]["destination"] == "INBOX"


# ----------------------------------------------------------------------------
def type_fast(app, *keys: str) -> None:
    """Every key at once, none waiting for the one before it to be done."""
    for key in keys:
        app.post_message(events.Key(key, None if key == "enter" else key[0]))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["m", "M"])
async def test_a_wrong_name_typed_fast_moves_nothing(scene, key):
    """``m``, ``zzz`` and Enter before the list is open. Break: open the
    list on its first folder, and lose the letters."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        type_fast(app, key, *"zzz", "enter")
        await settle(pilot, lambda: isinstance(app.focused, FindingOverlay))
        await pilot.pause(0.2)
        overlay = app.focused

        assert isinstance(overlay, FindingOverlay)
        assert overlay.highlighted is None
        assert sent(scene, "mail.move.plan") == 0


# ----------------------------------------------------------------------------
async def test_letters_typed_before_the_list_is_open_find_the_folder(scene):
    """The letters are typed when the popup is up but its list is not open
    yet. Break: drop letters typed before the list is open."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        popup = MoveScreen({}, "INBOX.Lists", (["INBOX"], ["Archive", "Car"]))
        app.push_screen(popup)
        type_fast(app, *"arch")
        await settle(pilot, lambda: isinstance(app.focused, FindingOverlay))
        await pilot.pause(0.1)
        overlay = app.focused

        assert isinstance(overlay, FindingOverlay)
        assert overlay._search_query == "arch"
        assert overlay.highlighted is not None
        assert overlay.names[overlay.highlighted] == "Archive"
