"""The folder tree read again by itself (#600), against the stub API.

The numbered checks are the design's, 3 to 36. ``folder_lists`` gives the
stub's answer to each ``folder.list`` in turn: the first is the start's,
and the second the refresh that opening the first folder makes due, after
which a test is at rest (:func:`at_rest`). From there a test makes one
refresh due itself (:func:`again`), so nothing waits on the clock; those
about the timer shorten the interval instead (:func:`every`), and one that
says nothing is sent lets three intervals pass.
"""

import copy
import tomllib
from datetime import datetime

import pytest
from conftest import digest, keep_settings, reach, settle
from mailctl_tui import prefs, refresh, screens
from mailctl_tui.app import PasswordScreen
from mailctl_tui.frame import MenuScreen
from mailctl_tui.remove import MoveFolder, MoveScreen
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.settings import SaveSettingsScreen
from mailctl_tui.tree import FolderTree, short_count
from test_delete import idle, scenery
from test_flow import search
from test_follow import MESSAGES, listing
from test_mark_read import mail_of
from test_real_api import PASSWORD_KEYS
from test_retry import (
    REFUSED,
    SIZES,
    UNACCEPTED,
    bottom,
    fails,
    on_mail,
    popups,
    quiet,
    sent,
    tip,
)
from test_tree import status, tree_rows
from textual.events import MouseDown, MouseUp
from textual.widgets import DataTable

LISTS = "INBOX.Lists"
INSIDE = "INBOX.Lists.Announce"
BEHIND = "Folder changed; Ctrl+R lists it."

# The clock's time while a test runs, and as the status line has it.
NOON = datetime(2026, 12, 22, 14, 5)
STALE = "Counts from 14:05; retrying."

SMALL = (80, 24)


# ----------------------------------------------------------------------------
def tree(names: dict[str, int | None]) -> dict:
    """``folder.list``'s document: each folder and its messages."""
    return {
        "version": 2,
        "delimiter": ".",
        "prefix": "",
        "folders": [
            {
                "name": name,
                "subscribed": True,
                "messages": count,
                "role": "trash" if name == "Deleted Items" else None,
            }
            for name, count in names.items()
        ],
    }


USUAL: dict[str, int | None] = {
    "INBOX": 1000,
    LISTS: 45,
    INSIDE: 128,
    "Archive": 12345,
    "Deleted Items": 7,
}


# ----------------------------------------------------------------------------
def changed(**counts: int | None) -> dict:
    """The usual folders with other counts, ``Lists`` for INBOX.Lists."""
    named = {"Lists": LISTS, "Inside": INSIDE, "Deleted": "Deleted Items"}

    return tree(
        {**USUAL, **{named.get(key, key): n for key, n in counts.items()}}
    )


# ----------------------------------------------------------------------------
def without(*names: str) -> dict:
    return tree({k: v for k, v in USUAL.items() if k not in names})


# ----------------------------------------------------------------------------
def many(count: int = 45, folder: str = LISTS) -> dict:
    """A folder's list of ``count`` messages, UIDs from 41 up."""
    base = listing()
    first = base["messages"][0]

    return {
        **base,
        "folder": folder,
        "messages": [
            {**copy.deepcopy(first), "uid": 41 + n, "subject": f"Subject {n}"}
            for n in range(count)
        ],
    }


# ----------------------------------------------------------------------------
def mail(scene, *later: dict, **changes) -> None:
    """INBOX.Lists open, 20 of its 45 messages listed. The usual folders
    are read twice, then as each of ``later`` in turn."""
    usual = tree(USUAL)
    listed = changes.get("listing") or many()
    scenery(
        scene,
        **{
            "folders": usual,
            "folder_lists": [usual, usual, *later],
            "listing": listed,
            "page": 20,
            "messages": {
                str(each["uid"]): MESSAGES["41"] for each in listed["messages"]
            },
            **changes,
        },
    )


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def soon(no_refresh, monkeypatch) -> None:
    """The user counts as still at once, mailctl is looked at often, and
    the clock stands."""
    monkeypatch.setattr(refresh, "QUIET", 0.1)
    monkeypatch.setattr(refresh, "POLL", 0.05)
    monkeypatch.setattr(refresh, "now", lambda: NOON)
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def reads(scene) -> int:
    return sent(scene, "folder.list")


# ----------------------------------------------------------------------------
async def at_rest(pilot, app, scene, number: int = 2) -> MailScreen:
    """The folder open, its message read, and ``number`` reads of the
    folders answered, the next a whole interval off."""
    await on_mail(pilot, app)
    await settle(pilot, lambda: reads(scene) == number)
    await quiet(pilot, app)
    await settle(pilot, lambda: app.refresher.wait is None)

    return app.mail_screen()


# ----------------------------------------------------------------------------
def due(app) -> None:
    """A refresh is due now, and the user has been still."""
    app.refresher.due = refresh.monotonic()
    app.refresher.acted_at = float("-inf")
    app.refresher.arm()


# ----------------------------------------------------------------------------
async def again(pilot, app, scene) -> None:
    """One refresh, sent, answered and drawn."""
    before = reads(scene)
    due(app)
    await settle(pilot, lambda: reads(scene) > before)
    await settle(pilot, lambda: app.refresher.wait is None)
    await quiet(pilot, app)


# ----------------------------------------------------------------------------
def every(app, seconds: float) -> None:
    app.refresher.every = seconds
    app.refresher.put_off()


# ----------------------------------------------------------------------------
async def held(pilot, app, scene) -> None:
    """A refresh sent, which the stub holds."""
    due(app)
    await settle(
        pilot, lambda: scene.seen().get("held") == "folder.list", tries=400
    )


# ----------------------------------------------------------------------------
def rows(app) -> list[str]:
    return tree_rows(app)


# ----------------------------------------------------------------------------
def the_tree(app) -> FolderTree:
    return app.mail_screen().query_one(FolderTree)


# ----------------------------------------------------------------------------
def cursor(app) -> str:
    folder = the_tree(app).at_cursor()

    return folder.name if folder else ""


# ----------------------------------------------------------------------------
def highlighted(app) -> int:
    return app.mail_screen().query_one(DataTable).cursor_row


# ############################################################################
# It refreshes
# ############################################################################


# ----------------------------------------------------------------------------
async def test_03_a_count_goes_up_with_no_key_pressed(scene):
    """Break: never set the timer again after a read, ask without
    ``counts``, or read the list as well, and this goes red."""
    mail(scene, changed(Lists=48))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)

        assert " +Lists 45" in rows(app)

        searches = sent(scene, "mail.search")
        every(app, 0.5)
        await settle(pilot, lambda: " +Lists 48" in rows(app))
        app.refresher.stop()

        assert scene.params("folder.list") == [{"counts": True}] * 3
        assert sent(scene, "mail.search") == searches


# ----------------------------------------------------------------------------
async def test_03_the_interval_is_a_minute_and_the_quiet_three_seconds(
    scene, monkeypatch
):
    """The values used where no test shortens them. Break: any other."""
    monkeypatch.undo()

    assert refresh.QUIET == 3.0
    assert prefs.Prefs().refresh_folders_every == 60


# ----------------------------------------------------------------------------
async def test_04_an_empty_folder_gains_a_number_and_loses_it(scene):
    """Break: change only the rows that had a number."""
    mail(scene, changed(Deleted=0), changed(Deleted=2), changed(Deleted=0))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await again(pilot, app, scene)

        assert rows(app)[-1] == " Deleted …"

        await again(pilot, app, scene)

        assert rows(app)[-1] == " Delete… 2"

        await again(pilot, app, scene)

        assert rows(app)[-1] == " Deleted …"


# ----------------------------------------------------------------------------
async def test_05_with_the_tree_hidden_the_status_row_changes(scene):
    """Break: refresh only while the tree is shown."""
    mail(scene, changed(Lists=48))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await pilot.press("t")
        await settle(pilot, lambda: "45 messages in the" in status(app))
        await again(pilot, app, scene)

        assert "48 messages in the folder." in status(app)


# ----------------------------------------------------------------------------
async def test_06_a_reload_starts_the_interval_again(scene):
    """Break: keep the time the timer was set for."""
    mail(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        app.refresher.due = refresh.monotonic() + 30
        before = refresh.monotonic()
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: reads(scene) == 3)
        await quiet(pilot, app)

        assert app.refresher.due >= before + 60


# ----------------------------------------------------------------------------
async def test_07_never_two_waiting_however_slow_the_server(scene):
    """Break: set the timer as the refresh is sent, not once it is
    answered, and this goes red."""
    mail(scene, hold="folder.list", hold_from=3)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        every(app, 0.3)
        await settle(pilot, lambda: scene.seen().get("held") == "folder.list")
        await pilot.pause(1.0)

        assert reads(scene) == 3
        assert len(app.client.outstanding) == 1

        scene.release()
        await settle(pilot, lambda: reads(scene) == 4)


# ############################################################################
# The counts show
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_08_one_large_folder_hides_no_other_count(scene, size):
    """Break: drop every count where one has no room."""
    mail(scene, changed(Lists=46))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_rest(pilot, app, scene)
        await again(pilot, app, scene)

        assert rows(app)[:2] == ["-INBOX  1k", " +Lists 46"]


# ----------------------------------------------------------------------------
@SIZES
async def test_09_the_tree_reads_as_the_drawing(scene, size):
    """Break: keep five columns of every name, and Announce has none."""
    mail(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_rest(pilot, app, scene)
        the_tree(app).reveal(INSIDE)
        await pilot.pause()

        assert rows(app) == [
            "-INBOX  1k",
            " -Lists 45",
            "   An… 128",
            " Arch… 12k",
            " Delete… 7",
        ]


# ----------------------------------------------------------------------------
@SIZES
async def test_10_a_count_is_shortened_only_where_it_must_be(scene, size):
    """Break: shorten from 100 up, or for every row at once."""
    mail(scene, changed(INBOX=999), changed(INBOX=1000))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_rest(pilot, app, scene)
        await again(pilot, app, scene)
        others = rows(app)[1:]

        assert rows(app)[0] == "-INBOX 999"

        await again(pilot, app, scene)

        assert rows(app)[0] == "-INBOX  1k"
        assert rows(app)[1:] == others

        await pilot.press(">")
        await settle(pilot, lambda: rows(app)[0] == "-INBOX 1000")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("count", "words"),
    [
        (999, "999"),
        (1000, "1k"),
        (1999, "1k"),
        (12345, "12k"),
        (999999, "999k"),
        (2100000, "2m"),
    ],
)
def test_10_a_shortened_count_is_rounded_down(count, words):
    """Break: round to the nearest."""
    assert short_count(count) == words


# ----------------------------------------------------------------------------
async def test_11_the_status_row_has_the_count_the_tree_shortens(scene):
    """Break: say it only where the tree is hidden."""
    mail(scene, listing=many(folder="INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)

        assert rows(app)[0] == "+INBOX  1k"
        assert "1000 messages in the folder." in bottom(app)


# ############################################################################
# The open folder
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_12_a_list_behind_its_folder_is_said_until_reloaded(scene, size):
    """Break: read the list again, or never say it."""
    mail(scene, changed(Lists=48))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await at_rest(pilot, app, scene)
        await pilot.press("j")
        await quiet(pilot, app)
        before, on = screen.listing, highlighted(app)

        assert BEHIND not in bottom(app)

        await again(pilot, app, scene)

        assert BEHIND in bottom(app)
        assert (screen.listing, highlighted(app)) == (before, on)

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: BEHIND not in bottom(app))
        await quiet(pilot, app)

        assert BEHIND not in bottom(app)


# ----------------------------------------------------------------------------
async def test_13_the_same_with_every_message_listed(scene):
    """The number listed is the total, whatever count is read next.
    Break: take the first count read after the list."""
    mail(scene, changed(Lists=48), listing=many(45), page=None)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await at_rest(pilot, app, scene)

        assert screen.total_then == 45
        assert BEHIND not in status(app)

        await again(pilot, app, scene)

        assert BEHIND in status(app)


# ----------------------------------------------------------------------------
async def test_13_the_same_in_a_folder_just_opened(scene):
    """Opening it makes a refresh due, whose count the next is compared
    with. Break: compare with the count read before it was opened."""
    mail(scene, changed(Lists=46), changed(Lists=48))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        the_tree(app).focus()
        await pilot.press("enter")
        await at_rest(pilot, app, scene, 3)

        assert " +Lists 46" in rows(app)
        assert BEHIND not in status(app)

        await again(pilot, app, scene)

        assert BEHIND in status(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["delete", "m"])
async def test_14_a_message_taken_out_here_is_no_news(scene, key):
    """Break: leave the total the list goes with as it was."""
    after = (
        changed(Lists=44, Deleted=8)
        if key == "delete"
        else changed(Lists=44, Archive=12346)
    )
    mail(scene, after)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await pilot.press(key)

        if key == "m":
            await reach(pilot, app, MoveScreen)
            select = app.screen.query_one(MoveFolder)
            await settle(pilot, lambda: select.expanded)
            await pilot.press("a", "r", "c", "enter")

        await settle(pilot, lambda: " +Lists 44" in rows(app))
        await idle(pilot, app)
        await quiet(pilot, app)

        assert BEHIND not in status(app)

        await again(pilot, app, scene)

        assert BEHIND not in status(app)


# ----------------------------------------------------------------------------
async def test_14_nor_is_another_folder_or_a_search(scene):
    """Break: compare any folder's count, or say it in a search."""
    mail(scene, changed(Archive=12400), changed(Archive=12400, Lists=50))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await at_rest(pilot, app, scene)
        await again(pilot, app, scene)

        assert BEHIND not in status(app)

        await search(pilot, app, LISTS, "github")
        await quiet(pilot, app)
        await again(pilot, app, scene)

        assert screen.in_search
        assert BEHIND not in status(app)


# ############################################################################
# It keeps out of the way
# ############################################################################


# ----------------------------------------------------------------------------
def crowd(count: int, *more: str) -> dict:
    """Many folders, more than the tree has rows for, one with others in
    it, each holding ``count``."""
    names = [f"Box {n:02}" for n in range(30)]

    return tree(
        dict.fromkeys(
            ["INBOX", LISTS, INSIDE, *names, "Box 03.In", *more], count
        )
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("focus", ["tree", "messages"])
@pytest.mark.parametrize("added", [False, True], ids=["counts", "folders"])
async def test_15_the_users_place_stays(scene, focus, added):
    """The highlight, both scrolls, what is closed, and the focus. Break:
    draw the tree as a reload does, and it scrolls to the highlight."""
    first = crowd(1)
    later = crowd(2, *(["Aaa"] if added else []))
    mail(scene, later, folders=first, folder_lists=[first, first, later])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await at_rest(pilot, app, scene)
        folder_tree = the_tree(app)
        folder_tree.focus()
        folder_tree.point_at("Box 01")
        app.screen.query_one(f"#{focus}").focus()
        await pilot.pause()
        folder_tree.scroll_to(y=9, animate=False, immediate=True, force=True)
        reader = screen.query_one("#reader")
        reader.scroll_to(y=1, animate=False, immediate=True, force=True)
        await pilot.pause()

        def place() -> tuple:
            top = folder_tree.rows()[round(folder_tree.scroll_y)]

            return (
                cursor(app),
                top,
                set(app.open_folders),
                app.focused,
                reader.scroll_offset,
                highlighted(app),
                screen.message,
            )

        before = place()
        shown = rows(app)[0]
        await again(pilot, app, scene)
        await pilot.pause()

        assert before[0] == "Box 01"
        assert place() == before
        assert rows(app)[0] != shown
        assert ("Aaa" in folder_tree.folders) is added


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("added", [False, True], ids=["counts", "folders"])
async def test_16_a_parent_the_user_closed_stays_closed(scene, added):
    """Break: open the open folder's parents, as a listing does."""
    later = tree({**USUAL, "INBOX": 2000, **({"Bills": 1} if added else {})})
    mail(scene, later)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        the_tree(app).set_open("INBOX", False)
        await pilot.pause()

        assert rows(app)[0] == "+INBOX  1k"

        await again(pilot, app, scene)

        assert rows(app)[0] == "+INBOX  2k"
        assert LISTS not in the_tree(app).rows()


# ----------------------------------------------------------------------------
async def test_17_nothing_says_a_refresh_is_running(scene):
    """Break: send it as the user's own wait."""
    mail(scene, hold="folder.list", hold_from=3)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        before = bottom(app), tip(app)
        await held(pilot, app, scene)
        await pilot.pause(0.2)

        assert (bottom(app), tip(app)) == before
        assert not app.screen.busy

        scene.release()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["cancelled", "result"])
async def test_18_opening_a_message_cancels_it(scene, answer):
    """Break: let the message wait behind it, or draw an answer that
    comes after the cancel."""
    mail(
        scene,
        changed(Lists=99),
        hold="folder.list",
        hold_from=3,
        cancel_answer=answer,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await at_rest(pilot, app, scene)
        await held(pilot, app, scene)
        call = app.refresher.call
        # No later refresh, whose answer would be drawn.
        app.refresher.every = None
        views = sent(scene, "mail.view")
        await pilot.press("j")
        await settle(pilot, lambda: sent(scene, "mail.view") > views)
        await settle(pilot, lambda: bool(screen.message))
        await quiet(pilot, app)

        assert scene.params("$/cancelRequest") == [{"id": call.ident}]
        assert " +Lists 45" in rows(app)
        assert reads(scene) == 3


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("over", ["menu", "popup", "form", "Filters"])
async def test_19_none_is_sent_with_anything_over_mail(scene, over):
    """Break: leave out the look at what the screen up is, or do not set
    the timer again once Mail is back."""
    mail(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        key, screen_class = {
            "menu": ("f10", MenuScreen),
            "popup": ("m", MoveScreen),
            "form": ("a", AddScreen),
            "Filters": ("2", FiltersScreen),
        }[over]
        await pilot.press(key)
        await reach(pilot, app, screen_class)
        await quiet(pilot, app)
        every(app, 0.2)
        await pilot.pause(0.8)

        assert reads(scene) == 2

        if over == "Filters":
            await pilot.press("1")

        else:
            while app.screen is not app.mail_screen():
                await pilot.press("escape")
                await pilot.pause()

        await settle(pilot, lambda: reads(scene) > 2)


# ----------------------------------------------------------------------------
async def test_19_a_menu_opened_over_it_cancels_it(scene):
    """A menu asks nothing of mailctl. Break: cancel only for a request."""
    mail(scene, changed(Lists=99), hold="folder.list", hold_from=3)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await held(pilot, app, scene)
        call = app.refresher.call
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        await settle(pilot, lambda: bool(scene.params("$/cancelRequest")))

        assert scene.params("$/cancelRequest") == [{"id": call.ident}]
        assert app.refresher.wait is None


# ----------------------------------------------------------------------------
async def test_20_none_is_sent_while_keys_are_pressed(scene, monkeypatch):
    """Break: leave the quiet time out."""
    monkeypatch.setattr(refresh, "QUIET", 1.0)
    mail(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        app.refresher.acted()
        every(app, 0.1)

        for _ in range(8):
            await pilot.press("shift")
            await pilot.pause(0.2)

        assert reads(scene) == 2

        await settle(pilot, lambda: reads(scene) > 2)


# ----------------------------------------------------------------------------
def button(event: type[MouseDown | MouseUp]) -> MouseDown | MouseUp:
    """The left button pressed, or let go, on the divider."""
    return event(None, 10, 5, 0, 0, 1, False, False, False)


# ----------------------------------------------------------------------------
async def test_20_none_is_sent_while_the_mouse_button_is_held(scene):
    """On the divider, as in a drag. Break: count only the press."""
    mail(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        # As a terminal sends it: Pilot's own press goes past the app.
        app.post_message(button(MouseDown))
        every(app, 0.2)
        await pilot.pause(0.8)

        assert reads(scene) == 2

        app.post_message(button(MouseUp))
        await settle(pilot, lambda: reads(scene) > 2)


# ----------------------------------------------------------------------------
async def test_21_marking_a_message_read_comes_first(scene, monkeypatch):
    """The countdown ends while a refresh is held. Break: let the mark
    wait behind it."""
    monkeypatch.setattr(screens, "COUNT_EVERY", 3600)
    keep_settings(mark_read_after=2)
    usual = tree(USUAL)
    mail_of(scene, folders=usual, hold="folder.list", hold_from=3)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await at_rest(pilot, app, scene)
        await pilot.press("enter")
        await settle(pilot, lambda: screen.counting == 2)
        await held(pilot, app, scene)
        call = app.refresher.call

        assert not sent(scene, "mail.mark.plan")

        screen.count()
        screen.count()
        await settle(pilot, lambda: sent(scene, "mail.mark.execute") == 1)

        assert {"id": call.ident} in scene.params("$/cancelRequest")


# ############################################################################
# Folders changed elsewhere
# ############################################################################


# ----------------------------------------------------------------------------
async def test_22_a_new_folder_appears_closed(scene):
    """Break: change the counts only."""
    mail(scene, tree({**USUAL, "Bills": 3, "Bills.Paid": 1}))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        the_tree(app).point_at("Deleted Items")
        await pilot.pause()
        await again(pilot, app, scene)

        assert rows(app)[-3:] == [" Arch… 12k", "+Bills   3", " Delete… 7"]
        assert cursor(app) == "Deleted Items"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("on", "gone", "then"),
    [
        (INSIDE, [INSIDE], LISTS),
        ("Archive", ["Archive"], "Deleted Items"),
        ("Deleted Items", ["Deleted Items"], "Archive"),
        # With the first row gone as well, the rows move up under it.
        ("Archive", ["INBOX", LISTS, INSIDE, "Archive"], "Deleted Items"),
    ],
    ids=["parent", "next", "last", "moved up"],
)
async def test_23_the_highlighted_folder_removed(scene, on, gone, then):
    """Break: leave the highlight on the line it was on, or at the top."""
    mail(scene, without(*gone))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        the_tree(app).reveal(on)
        await pilot.pause()
        searches = sent(scene, "mail.search")
        await again(pilot, app, scene)

        assert cursor(app) == then
        assert sent(scene, "mail.search") == searches


# ----------------------------------------------------------------------------
async def test_24_the_open_folder_removed_is_said_once(scene):
    """Break: say it at every refresh, or empty the list."""
    gone = "The open folder is gone; choose another in the tree."
    mail(scene, without(LISTS, INSIDE))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await at_rest(pilot, app, scene)
        before = screen.listing
        await again(pilot, app, scene)

        assert tip(app) == gone
        assert screen.listing == before

        await pilot.press("shift")
        await settle(pilot, lambda: tip(app) != gone)
        await again(pilot, app, scene)

        assert tip(app) != gone


# ----------------------------------------------------------------------------
async def test_25_a_new_folder_is_offered_to_move_to(scene):
    """Break: keep the drop-downs' folders as the start read them."""
    mail(scene, tree({**USUAL, "Bills": 3}))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await again(pilot, app, scene)
        await pilot.press("m")
        await reach(pilot, app, MoveScreen)
        select = app.screen.query_one(MoveFolder)
        await settle(pilot, lambda: select.expanded)

        assert "Bills" in [key for key, _, _ in select.entries]


# ----------------------------------------------------------------------------
async def test_26_a_reload_shows_a_folder_added_elsewhere(scene):
    """Break: have Ctrl+R read the list alone."""
    mail(scene, tree({**USUAL, "Bills": 3}))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: " Bills   3" in rows(app))


# ############################################################################
# When things go wrong
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_27_a_failure_is_said_on_the_status_row_only(
    scene, size, monkeypatch
):
    """Every try of one refresh fails, then the next works. Break: open a
    popup, clear the counts, or leave the words once one has worked."""
    monkeypatch.setattr("mailctl_tui.retry.PAUSES", (0.01, 0.01, 0.01))
    mail(scene, failures={"folder.list": [fails(3, 6)]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_rest(pilot, app, scene)
        words = tip(app)
        due(app)
        await settle(pilot, lambda: STALE in bottom(app))

        assert reads(scene) == 6
        assert not popups(app)
        assert tip(app) == words
        assert " +Lists 45" in rows(app)

        await again(pilot, app, scene)

        assert "retrying" not in bottom(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "code", ["folder_counts_failed", "folder_list_failed"]
)
async def test_27_any_refusal_but_a_logins_is_said_so(scene, code):
    """Break: say it of a failed connection only."""
    mail(scene, failures={"folder.list": [fails(3, 3, code=code, fields={})]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await again(pilot, app, scene)

        assert STALE in bottom(app)
        assert not popups(app)
        assert app.refresher.timer is not None


# ----------------------------------------------------------------------------
async def test_28_the_time_is_of_the_last_read_that_worked(scene, monkeypatch):
    """Break: take the time of the failure, or never say the day."""
    failed = fails(3, 5, code="folder_counts_failed", fields={})
    mail(scene, failures={"folder.list": [failed]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)

        for minute in (6, 7):
            monkeypatch.setattr(
                refresh, "now", lambda m=minute: NOON.replace(minute=m)
            )
            await again(pilot, app, scene)

            assert STALE in bottom(app)

        monkeypatch.setattr(refresh, "now", lambda: NOON.replace(day=23))
        await again(pilot, app, scene)

        assert "Counts from Dec 22; retrying." in bottom(app)


# ----------------------------------------------------------------------------
async def typed(pilot, app) -> None:
    """The password mailctl asked for at the start, typed."""
    await reach(pilot, app, PasswordScreen)
    await pilot.press(*PASSWORD_KEYS, "enter")
    await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
@SIZES
async def test_29_a_refused_login_stops_it(scene, size):
    """A typed password, which Ctrl+R asks for again. Break: treat it as
    any other failure, and it is sent every interval."""
    mail(
        scene,
        failures={"folder.list": [{**REFUSED, "from": 3, "until": 3}]},
        password_sha256=digest("".join(PASSWORD_KEYS)),
        password_on=["folder.list"],
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await typed(pilot, app)
        await at_rest(pilot, app, scene)
        every(app, 0.2)
        await settle(pilot, lambda: "Login refused" in bottom(app))

        assert "Login refused; Ctrl+R tries again." in bottom(app)
        assert tip(app) == (
            "Login refused; counts are from 14:05. Ctrl+R retries."
        )
        assert not popups(app)

        await pilot.pause(0.8)

        assert reads(scene) == 3

        await pilot.press("ctrl+r")
        await typed(pilot, app)
        await settle(pilot, lambda: "Login" not in bottom(app))
        await settle(pilot, lambda: reads(scene) >= 6)


# ----------------------------------------------------------------------------
@SIZES
async def test_29_a_password_nobody_typed_names_no_key(scene, size):
    """mailctl read it as it started, so Ctrl+R would send the same one
    again (#529). Pressed all the same, and taken, the refreshes go on.
    Break: say that Ctrl+R tries again."""
    mail(scene, failures={"folder.list": [{**REFUSED, "from": 3, "until": 3}]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_rest(pilot, app, scene)
        every(app, 0.2)
        await settle(pilot, lambda: "Login refused" in bottom(app))

        assert "Login refused; counts from 14:05." in bottom(app)
        assert tip(app) == (
            "Login refused. Correct the password, then restart the TUI."
        )
        assert "Ctrl+R" not in bottom(app)

        await pilot.pause(0.8)

        assert reads(scene) == 3

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: reads(scene) >= 5)

        assert "Login" not in bottom(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["connection_failed", "tls_failed"])
@pytest.mark.parametrize("fields", [{"login_sent": True}, {}], ids=str)
async def test_29_a_login_that_may_have_been_refused_stops_it(
    scene, code, fields
):
    """A connection lost once the login was sent: the server may have
    refused the password without saying so. Break: keep refreshing, and
    the password is sent again every interval."""
    failed = fails(3, 3, code=code, fields=fields)
    mail(scene, failures={"folder.list": [failed]})
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await at_rest(pilot, app, scene)
        every(app, 0.2)
        await settle(pilot, lambda: "Login failed" in bottom(app))

        assert "Login failed; Ctrl+R tries again." in bottom(app)
        assert tip(app) == (
            "Login failed; counts are from 14:05. Ctrl+R retries."
        )
        assert not popups(app)

        await pilot.pause(0.8)

        assert reads(scene) == 3

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: reads(scene) >= 5)

        assert "Login" not in bottom(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("why", UNACCEPTED)
async def test_30_a_login_refused_on_any_request_stops_it(scene, why):
    """The message's own read, whatever its login's fault. Break: look at
    the refresh's own answers only."""
    failed = {**fails(2), **UNACCEPTED[why], "from": 2, "until": 2}
    mail(scene, failures={"mail.view": [failed]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await pilot.press("j")
        await settle(pilot, lambda: bool(app.refresher.login))
        await quiet(pilot, app)

        while app.screen is not app.mail_screen():
            await pilot.press("escape")
            await pilot.pause()

        every(app, 0.2)
        await pilot.pause(0.8)

        assert reads(scene) == 2
        assert bottom(app).split("  ")[-1].startswith("Login ")
        assert "counts are from" not in tip(app)


# ----------------------------------------------------------------------------
async def test_31_a_refresh_never_opens_the_password_box(scene, monkeypatch):
    """Break: ask for the password as for any request."""
    opened = []
    push = PasswordScreen.on_mount
    monkeypatch.setattr(
        PasswordScreen,
        "on_mount",
        lambda self: (opened.append(self), push(self))[1],
    )
    mail(
        scene,
        password_sha256=digest("stand-in"),
        password_on=["folder.list"],
        password_from=3,
    )
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await at_rest(pilot, app, scene)
        every(app, 0.2)
        await settle(pilot, lambda: "Login needed" in bottom(app))

        assert "Login needed; Ctrl+R tries again." in bottom(app)
        assert tip(app) == (
            "Login needed; counts are from 14:05. Ctrl+R retries."
        )
        assert scene.seen()["password"] == "declined"

        await pilot.pause(0.8)

        assert reads(scene) == 3
        assert not opened

        # The user's own reload still asks.
        await pilot.press("ctrl+r")
        await reach(pilot, app, PasswordScreen)


# ----------------------------------------------------------------------------
async def test_32_counts_refused_are_asked_for_once(scene):
    """Break: ask for them at each refresh, or say "Counts" of a tree with
    none."""
    failed = fails(4, 4, code="folder_list_failed", fields={})
    mail(
        scene,
        refuse="folder.list",
        refusal_code="server_capability_missing",
        refusal_message="the mail server does not advertise LIST-STATUS",
        refuse_until=1,
        failures={"folder.list": [failed]},
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene, 3)
        await again(pilot, app, scene)

        assert "Folders from 14:05; retrying." in bottom(app)

        await again(pilot, app, scene)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: reads(scene) == 6)

        asked = [each.get("counts") for each in scene.params("folder.list")]

        assert asked == [True, *[None] * 5]


# ----------------------------------------------------------------------------
async def test_33_a_search_is_said_before_a_failure(scene):
    """Break: put the failure first."""
    failed = fails(3, 3, code="folder_counts_failed", fields={})
    mail(scene, failures={"folder.list": [failed]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        await search(pilot, app, LISTS, "github")
        await quiet(pilot, app)
        await again(pilot, app, scene)

        assert f"Search; Esc leaves it. {STALE}" in status(app)


# ----------------------------------------------------------------------------
async def test_a_failure_is_said_beside_another_folders_name(scene):
    """The tree has the focus, its highlight off the open folder: its
    counts are out of date there too. Break: say only what Enter does."""
    failed = fails(3, 3, code="folder_counts_failed", fields={})
    mail(scene, failures={"folder.list": [failed]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_rest(pilot, app, scene)
        the_tree(app).focus()
        the_tree(app).point_at("Archive")
        await pilot.pause()
        await again(pilot, app, scene)

        assert status(app) == f"Enter opens it. {STALE}"


# ############################################################################
# The setting
# ############################################################################


# ----------------------------------------------------------------------------
async def test_34_never_turns_it_off(scene):
    """Break: take "never" for the usual minute."""
    keep_settings(refresh_folders_every="never")
    mail(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_mail(pilot, app)
        due(app)
        await pilot.pause(0.5)

        assert reads(scene) == 1

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: reads(scene) == 2)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "used"),
    [
        (30, True),
        (3600, True),
        ("never", True),
        (5, False),
        (29, False),
        (3601, False),
        (45.0, False),
        (True, False),
        ("often", False),
    ],
)
def test_35_a_value_out_of_range_is_not_used(value, used):
    """Break: take any whole number."""
    where = keep_settings(refresh_folders_every=value)
    found = prefs.load(where, prefs.state_path())

    assert found.refresh_folders_every == (value if used else 60)
    assert (
        'it may be a whole number of seconds from 30 to 3600, or "never"'
        in found.note
    ) is not used


# ----------------------------------------------------------------------------
async def test_35_the_tui_says_so_and_refreshes_every_minute(scene):
    """Break: drop the note."""
    keep_settings(refresh_folders_every=5)
    mail(scene)
    app = scene.app()

    async with app.run_test(size=(200, 24)) as pilot:
        await settle(pilot, lambda: "refresh_folders_every" in tip(app))
        await at_rest(pilot, app, scene)

        assert app.refresher.every == 60


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("given", [None, 90])
async def test_36_saving_the_settings_leaves_it_as_it_is(scene, given):
    """Break: save it as the theme is."""
    where = keep_settings(
        theme="light", **({"refresh_folders_every": given} if given else {})
    )
    mail(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_mail(pilot, app)
        await app.run_action("theme('dark')")
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)
        await pilot.press("y")
        await settle(pilot, lambda: app.screen is app.mail_screen())

    saved = tomllib.loads(where.read_text(encoding="utf-8"))

    assert saved["theme"] == "dark"
    assert saved.get("refresh_folders_every") == given
