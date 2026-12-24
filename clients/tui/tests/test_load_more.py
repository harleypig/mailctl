"""Listing more messages at the end of the list (#623), against the stub:
a folder, or a search, of 45 messages listed 20 at a time. The checks are
the design's, by number, by keyboard alone unless one says otherwise."""

import copy
import re

import pytest
from conftest import CAPABILITIES, MESSAGE, keep_settings, reach, settle
from mailctl_tui import render, screens
from mailctl_tui.find import FindScreen
from mailctl_tui.frame import CommandScreen
from mailctl_tui.offer import MAIL, command
from mailctl_tui.remove import DeleteScopeScreen, MoveScopeScreen
from mailctl_tui.screens import AFTER_LOADING, MailScreen, Reader
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.tree import FolderTree
from rich.cells import cell_len
from test_delete import FOLDERS, SMALL, idle, sent, uids
from test_delete_all import LONG, NARROW, held, ready
from test_delete_all import scene_of as scene_with
from test_flow import error_popup, shown
from test_follow import viewed
from test_menus import entries, line_of, open_menu, screen_text
from test_move_all import COUNTED, to_archive
from test_reload import highlighted, screen_line
from textual.widgets import DataTable, Select

SIZES = pytest.mark.parametrize(
    "size", [SMALL, NARROW], ids=["80x24", "60x20"]
)
SEARCH = pytest.mark.parametrize(
    "search", [True, False], ids=["search", "folder"]
)

LAST = "This is the last message; there are no more."
NO_MORE = "this is the last; there are no more."
HINT = "Down looks for more."
WARNING = "The messages are listed; Esc again leaves the search."

# The keys that go down the list from where the highlight is.
FURTHER = ("down", "j", "pagedown", "end", "G", "ctrl+end")


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def view(uid: int, lines: int = 60) -> dict:
    document = copy.deepcopy(MESSAGE)
    rest = "\n".join(f"line {line}" for line in range(lines))
    document["message"] |= {"uid": uid, "body": f"Body of {uid}\n{rest}"}

    return document


# ----------------------------------------------------------------------------
def scene_of(scene, total: int = 45, page: int | None = 20, **changes) -> None:
    scene_with(
        scene,
        total,
        **{
            "folders": COUNTED,
            "page": page,
            "capabilities": {**CAPABILITIES, "mark": True},
            "messages": {str(uid): view(uid) for uid in range(1, total + 1)},
            **changes,
        },
    )


# ----------------------------------------------------------------------------
async def rests(pilot, app) -> None:
    """Let the app work until nothing is on its way and the message
    highlighted shows."""
    await idle(pilot, app)
    mail = app.mail_screen()
    await settle(
        pilot,
        lambda: (
            not mail.reading
            and not mail.more_owed
            and not mail.busy
            and mail.message.get("uid") == highlighted(app)
        ),
    )
    await pilot.wait_for_scheduled_animations()


# ----------------------------------------------------------------------------
async def at_end(pilot, app, scene, search: bool = False, **how) -> MailScreen:
    """Mail, on the last message listed, which shows."""
    await ready(pilot, app, scene, search=search, **how)
    await rests(pilot, app)
    await pilot.press("end")
    await rests(pilot, app)

    return app.mail_screen()


# ----------------------------------------------------------------------------
async def loads(pilot, app, scene, key: str = "down") -> None:
    """Press ``key``, and let the load it asks for end."""
    before = sent(scene, "mail.search")
    await pilot.press(key)
    await settle(pilot, lambda: sent(scene, "mail.search") > before)
    await settle(pilot, lambda: not app.mail_screen().loading_more)
    await rests(pilot, app)


# ----------------------------------------------------------------------------
async def holding(pilot, scene, method: str = "mail.search") -> None:
    await settle(pilot, lambda: scene.seen().get("held") == method)


# ----------------------------------------------------------------------------
def hold_load(search: bool = False) -> dict:
    """The scene's words to hold the first load unanswered."""
    return {"hold": "mail.search", "hold_from": 3 if search else 2}


# ----------------------------------------------------------------------------
def note(app) -> str:
    return shown(app, "Notice")


# ----------------------------------------------------------------------------
def status(app) -> str:
    return shown(app, "#status")


# ----------------------------------------------------------------------------
def last_line(app) -> str:
    return screen_text(app).splitlines()[-1]


# ############################################################################
# Loading
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@SEARCH
async def test_down_on_the_last_message_lists_more(scene, search, size):
    """Checks 1 to 6. Break: load on reaching the last row; send no
    ``limit``, or the listed count alone; start the longer list at its top;
    or go on asking once everything is listed."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app, scene, search=search)
        await rests(pilot, app)
        mail = app.mail_screen()
        searches = sent(scene, "mail.search")

        for key in ("end", "home", "G"):
            await pilot.press(key)

        await rests(pilot, app)

        assert highlighted(app) == 26
        assert sent(scene, "mail.search") == searches
        assert status(app).startswith(HINT)
        assert HINT in last_line(app)

        line, views = screen_line(app), viewed(scene)
        await loads(pilot, app, scene)
        first = scene.params("mail.search")[searches - 1]
        load = scene.params("mail.search")[-1]

        assert load == {
            **first,
            "folder": "INBOX.Lists",
            "limit": 40,
            "previews": False,
        }
        assert ("filter" in load) is search
        assert uids(app) == list(range(45, 5, -1))
        assert highlighted(app) == 26
        assert screen_line(app) == line
        assert viewed(scene) == views
        assert note(app) == "20 more messages listed."
        assert "20 of 40" in last_line(app)
        assert HINT not in status(app)
        assert mail.focused is mail.query_one(DataTable)

        await pilot.press("down")
        await rests(pilot, app)

        assert highlighted(app) == 25

        await pilot.press("end")
        await rests(pilot, app)
        await loads(pilot, app, scene)

        assert scene.params("mail.search")[-1]["limit"] == 60
        assert uids(app) == list(range(45, 0, -1))
        assert note(app) == "5 more messages listed; there are no more."

        await pilot.press("end")
        await rests(pilot, app)
        searches = sent(scene, "mail.search")

        assert "looks for more" not in status(app)

        for key in FURTHER:
            await pilot.press("home", "end", key)
            await pilot.pause()

            assert note(app) == LAST, key

        await pilot.press("right")
        await pilot.pause()

        assert note(app) == f"Right Next message: {NO_MORE}"
        assert sent(scene, "mail.search") == searches


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", FURTHER)
async def test_every_key_that_goes_down_loads_from_the_last_row(scene, key):
    """Check 7. Break: leave one of the table's own actions as it was."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene, key)

        assert len(uids(app)) == 40


# ----------------------------------------------------------------------------
async def test_the_same_keys_from_higher_up_load_nothing(scene):
    """Check 7: they stop at the last row; and Home is ``g``. Break: load
    whenever the highlight ends on the last row."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=False)
        table = app.mail_screen().query_one(DataTable)

        for key in ("pagedown", "end", "G", "ctrl+end"):
            await pilot.press("home")
            await pilot.pause()

            assert table.cursor_row == 0

            await pilot.press(*["j"] * 4, key)
            await pilot.pause()

            assert table.cursor_row > 4

        await rests(pilot, app)

        assert table.cursor_row == 19
        assert sent(scene, "mail.search") == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("reader", [False, True], ids=["list", "message"])
async def test_right_loads_from_the_list_and_from_the_message(scene, reader):
    """Check 8. Break: leave Right dimmed on the last message, or give the
    list the focus once it has loaded."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)

        if reader:
            await pilot.press("enter")
            await settle(pilot, lambda: mail.in_pane)
            await pilot.pause()

            assert status(app).startswith("Right looks for more.")

        focused = mail.focused
        await loads(pilot, app, scene, "right")

        assert len(uids(app)) == 40
        assert highlighted(app) == 26
        assert mail.focused is focused

        await pilot.press("right")
        await rests(pilot, app)

        assert highlighted(app) == 25


# ----------------------------------------------------------------------------
async def test_quick_presses_send_one_load_and_up_still_moves(scene):
    """Checks 9 and 10. Break: load at every press; take the user's place
    when the load is asked; or leave the scrolling to the table."""
    scene_of(scene, **hold_load())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await pilot.press(*["down"] * 5)
        await holding(pilot, scene)
        await pilot.press("down", "up", "up")
        await pilot.pause()

        assert highlighted(app) == 28

        line = screen_line(app)
        scene.release()
        await settle(pilot, lambda: len(uids(app)) == 40)
        await rests(pilot, app)

        assert highlighted(app) == 28
        assert screen_line(app) == line
        assert sent(scene, "mail.search") == 2


# ----------------------------------------------------------------------------
async def test_a_number_chosen_is_what_each_load_adds(scene):
    """Checks 11 and 30: 100 more, and the search form still shows the
    number chosen. Break: add 20 always, or keep the grown number with the
    search, which the form then has no choice for."""
    scene_of(scene, total=250, message=view(1), messages={})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=False)
        await pilot.press("/")
        await reach(pilot, app, FindScreen)
        app.screen.query_one("#find-limit", Select).value = 100
        await pilot.pause()
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: len(uids(app)) == 100)
        await idle(pilot, app)
        await pilot.press("end")
        await pilot.pause()
        await pilot.press("down")
        await settle(pilot, lambda: len(uids(app)) == 200)

        assert scene.params("mail.search")[-1]["limit"] == 200

        await idle(pilot, app)
        await pilot.press("/")
        await reach(pilot, app, FindScreen)

        assert app.screen.query_one("#find-limit", Select).value == 100


# ----------------------------------------------------------------------------
async def test_more_that_brings_nothing_says_there_are_no_more(scene):
    """Check 12: ``more`` says only that there may be. Break: count the
    rows asked for, not those that came."""
    scene_of(scene, total=20, page=None, listing={**held(20), "more": True})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)

        assert status(app).startswith(HINT)

        await loads(pilot, app, scene)

        assert note(app) == LAST

        await pilot.press("down")
        await pilot.pause()

        assert note(app) == LAST
        assert sent(scene, "mail.search") == 2


# ----------------------------------------------------------------------------
async def test_a_held_j_runs_to_the_end_in_two_loads(scene):
    """Check 13. Break: send a second load while one is on its way.

    A cancel is no fault here: keys further apart than ``FOLLOW_AFTER``, as
    on a slow machine, begin to read a message, and the next key stops that
    read (#682 - the held j). A load stopped would be asked for again, which
    ``limits`` shows."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)

        for _ in range(400):
            await pilot.press("j")

            if note(app) == LAST:
                break

        assert highlighted(app) == 1

        await rests(pilot, app)

        limits = [each.get("limit") for each in scene.params("mail.search")]

        assert limits == [None, 40, 60]


# ############################################################################
# The message pane during a load
# ############################################################################


# ----------------------------------------------------------------------------
@SEARCH
@pytest.mark.parametrize("stop", [False, True], ids=["let-run", "stopped"])
async def test_a_message_still_opening_is_let_finish_first(
    scene, search, stop
):
    """Checks 14 and 15. Break: ask for the list at once, which stops the
    read; or let Escape stop the read alone."""
    scene_of(scene, hold="mail.view", hold_from=2)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=search)
        mail = app.mail_screen()
        await settle(pilot, lambda: bool(mail.message))
        before = sent(scene, "mail.search")
        await pilot.press("end")
        await holding(pilot, scene, "mail.view")
        await pilot.press("down", "down")
        await pilot.pause(0.1)

        assert sent(scene, "mail.search") == before

        if stop:
            await pilot.press("escape")
            await settle(pilot, lambda: not mail.reading)
            await pilot.pause(0.2)

            assert sent(scene, "mail.search") == before
            assert not mail.more_owed
            assert len(uids(app)) == 20

            return

        scene.release()
        await settle(pilot, lambda: len(uids(app)) == 40)
        methods = scene.seen()["methods"]

        assert mail.message["uid"] == 26
        assert "$/cancelRequest" not in methods
        assert methods[-2:] == ["mail.view", "mail.search"]


# ----------------------------------------------------------------------------
async def test_escape_before_the_message_is_asked_for_stops_the_load_too(
    scene, monkeypatch
):
    """Check 15, in the moment before the highlight has rested: Escape is
    Back then, and would leave the search. Break: leave it."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=True)
        await rests(pilot, app)
        mail = app.mail_screen()
        # So Escape comes while the highlight still rests.
        monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.5)
        await pilot.press("end", "down", "escape")
        await rests(pilot, app)

        assert mail.in_search
        assert sent(scene, "mail.search") == 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "listed"),
    [
        ("no_such_message", 40),
        ("connection_failed", 20),
        ("password_declined", 20),
        ("auth_failed", 20),
    ],
)
async def test_a_message_that_will_not_open(scene, code, listed):
    """Check 14's other end: a refusal of the message says nothing of the
    list, which loads; a lost connection, or a password refused or
    declined, would fail the list too. Break: load only once a message
    shows, or always."""
    scene_of(
        scene,
        hold="mail.view",
        hold_from=2,
        refuse="mail.view",
        refuse_from=2,
        refusal_message="not this one",
        refusal_code=code,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=False)
        mail = app.mail_screen()
        await settle(pilot, lambda: bool(mail.message))
        await pilot.press("end")
        await holding(pilot, scene, "mail.view")
        await pilot.press("down")
        scene.release()
        await settle(
            pilot,
            lambda: (
                not mail.reading
                and not mail.more_owed
                and not mail.busy
                and len(uids(app)) == listed
            ),
        )

        assert sent(scene, "mail.search") == (2 if listed == 40 else 1)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("stop", [False, True], ids=["ends", "stopped"])
async def test_a_message_moved_to_meanwhile_opens_after_the_load(
    scene, stop, size
):
    """Check 16. Break: say it is opening, or never read it."""
    scene_of(scene, **hold_load())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await at_end(pilot, app, scene)
        await pilot.press("down")
        await holding(pilot, scene)
        await pilot.press("up")
        await settle(pilot, lambda: shown(app, "#body") == AFTER_LOADING)
        # Longer than the highlight rests before its message is read.
        await pilot.pause(0.2)

        assert shown(app, "#body") == AFTER_LOADING
        assert "Esc stops the loading." in " ".join(screen_text(app).split())
        assert 27 not in viewed(scene)

        if stop:
            await pilot.press("escape")

        else:
            scene.release()

        await settle(pilot, lambda: mail.message.get("uid") == 27)

        assert len(uids(app)) == (20 if stop else 40)


# ############################################################################
# Finding it
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@SEARCH
async def test_the_search_menu_has_it_and_the_mouse_can_choose_it(
    scene, search, size
):
    """Checks 17 and 18: from row 1, which stays highlighted; then dimmed,
    saying why. Break: gate it on the last row."""
    scene_of(scene, total=30)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app, scene, search=search)
        await rests(pilot, app)
        await open_menu(pilot, app, "alt+s", "Search")
        offered = [line.strip("> ").split("  ")[0] for line in entries(app)]

        assert offered == (
            [
                "Find...",
                "Search again",
                "List more messages",
                "Leave the search",
            ]
            if search
            else ["Find...", "List more messages"]
        )
        assert "not now" not in "".join(entries(app))

        x, y = line_of(app, "List more messages")
        await pilot.click(offset=(x, y))
        await settle(pilot, lambda: len(uids(app)) == 30)
        await rests(pilot, app)

        assert highlighted(app) == 30
        assert note(app) == "10 more messages listed; there are no more."

        await open_menu(pilot, app, "alt+s", "Search")
        at = next(
            place
            for place, line in enumerate(entries(app))
            if "List more messages" in line
        )

        assert "(not now)" in entries(app)[at]

        await pilot.press(*["down"] * at, "enter")
        await reach(pilot, app, MailScreen)
        await pilot.pause()

        assert note(app) == "List more messages: there are no more messages."


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("typed", ["more", "mail search"])
async def test_the_command_list_finds_it(scene, typed):
    """Check 17. Break: leave it unlisted, or without its command path."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app, scene, search=False)
        await rests(pilot, app)
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandScreen)
        await pilot.press(*(("space" if c == " " else c) for c in typed))
        await settle(pilot, lambda: "List more messages" in screen_text(app))


# ----------------------------------------------------------------------------
async def test_next_message_in_the_menu_loads_too(scene):
    """Check 19. Break: dim it on the last message whatever may follow."""
    scene_of(scene, total=30)
    app = scene.app()

    async def next_message() -> str:
        await open_menu(pilot, app, "alt+m", "Message")
        lines = entries(app)
        at = next(n for n, line in enumerate(lines) if "Next message" in line)
        x, y = line_of(app, "Next message")
        line = lines[at]

        if "(not now)" not in line:
            await pilot.click(offset=(x, y))

        else:
            # Dimmed, a click does nothing: Enter says why. The lines
            # between groups are no entries.
            steps = sum("──" not in each for each in lines[:at])
            await pilot.press(*["down"] * steps, "enter")

        await reach(pilot, app, MailScreen)

        return line

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)

        assert "(not now)" not in await next_message()

        await settle(pilot, lambda: len(uids(app)) == 30)
        await rests(pilot, app)
        await pilot.press("end")
        await rests(pilot, app)

        assert "(not now)" in await next_message()

        await pilot.pause()

        assert note(app) == f"Next message: {NO_MORE}"
        assert sent(scene, "mail.search") == 2


# ----------------------------------------------------------------------------
async def test_the_wheel_never_loads(scene):
    """Check 20. Break: load wherever the list is scrolled past its end."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        table = mail.query_one(DataTable)

        for _ in range(5):
            await pilot._post_mouse_events(
                [screens.events.MouseScrollDown], widget=table
            )

        await pilot.pause(0.1)

        assert table.scroll_offset.y == table.max_scroll_y
        assert sent(scene, "mail.search") == 1


# ----------------------------------------------------------------------------
async def test_an_empty_list_says_why_it_cannot(scene):
    """Section 6. Break: say there are no more of nothing."""
    scene_of(scene, listing={**held(1), "messages": []})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: bool(app.mail_screen().listing))
        await idle(pilot, app)
        mail = app.mail_screen()

        assert mail.check_action("list_more", ()) is None
        assert mail.why("list_more") == "the list is empty."


# ############################################################################
# When things go wrong
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_a_load_refused_keeps_the_list_and_can_be_tried_again(
    scene, size
):
    """Check 21. Break: keep the grown number, or empty the list."""
    scene_of(
        scene,
        refuse="mail.search",
        refuse_from=2,
        refuse_until=2,
        refusal_message="the server hung up",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await at_end(pilot, app, scene)
        await pilot.press("down")
        heading, words = await error_popup(pilot, app)

        assert heading == "List more messages"
        assert words[-1].endswith(
            "The messages already listed are still here. To try again, press "
            'Down on the last one, or choose "List more messages" in the '
            "Search menu."
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause()

        assert "Couldn't list more messages" in screen_text(app)
        assert len(uids(app)) == 20
        assert highlighted(app) == 26
        assert mail.message["uid"] == 26
        assert sent(scene, "mail.search") == 2

        await loads(pilot, app, scene)

        assert scene.params("mail.search")[-1]["limit"] == 40
        assert len(uids(app)) == 40


# ----------------------------------------------------------------------------
async def test_a_load_stopped_keeps_the_list_and_can_be_tried_again(scene):
    """Check 22. Break: hold the list's rows until the load is answered."""
    scene_of(scene, **hold_load())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await pilot.press("down")
        await holding(pilot, scene)
        await settle(
            pilot,
            lambda: "Listing more messages ... " in status(app),
        )

        assert "Esc stops it" in status(app)

        await pilot.press("escape")
        await settle(pilot, lambda: note(app).startswith("Stopped"))
        await rests(pilot, app)

        assert len(uids(app)) == 20
        assert status(app).startswith(HINT)

        await loads(pilot, app, scene)

        assert len(uids(app)) == 40


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pane", ["messages", "tree"])
async def test_escape_just_after_a_load_only_warns(scene, monkeypatch, pane):
    """Check 23. Break: leave the search at once, or warn for ever."""
    monkeypatch.setattr(screens, "ESCAPE_GRACE", 60)
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene, search=True)
        await loads(pilot, app, scene)
        mail.query_one(f"#{pane}").focus()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()

        assert note(app) == WARNING
        assert len(uids(app)) == 40
        assert mail.in_search

        await pilot.press("escape")
        await settle(pilot, lambda: not mail.in_search)


# ----------------------------------------------------------------------------
async def test_escape_later_leaves_the_search_at_once(scene, monkeypatch):
    """Check 23's end. Break: warn whenever more have been listed."""
    monkeypatch.setattr(screens, "ESCAPE_GRACE", 0)
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene, search=True)
        await loads(pilot, app, scene)
        await pilot.press("escape")
        await settle(pilot, lambda: not mail.in_search)
        await idle(pilot, app)

        # A folder's own number again.
        assert len(uids(app)) == 20


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("moved", [False, True], ids=["stayed", "moved"])
async def test_going_to_filters_stops_a_load(scene, moved):
    """Check 24, with the highlight moved meanwhile too. Break: stop only
    the message waiting to be read."""
    scene_of(scene, **hold_load())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await pilot.press("down")
        await holding(pilot, scene)

        if moved:
            await pilot.press("up")

        await pilot.press("2")
        await settle(pilot, lambda: isinstance(app.screen, FiltersScreen))
        await settle(
            pilot, lambda: "$/cancelRequest" in scene.seen()["methods"]
        )
        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await rests(pilot, app)

        assert len(uids(app)) == 20
        assert highlighted(app) == (27 if moved else 26)


# ----------------------------------------------------------------------------
def with_new(count: int, total: int = 45) -> dict:
    """The scene's words for ``count`` messages new since the first
    search; the stub's own ``arrives`` is of one."""
    first = held(1)["messages"][0]

    return {
        "arrives": {
            "from": 2,
            "messages": [
                {**first, "uid": uid}
                for uid in range(total + count, total, -1)
            ],
        }
    }


# ----------------------------------------------------------------------------
@SIZES
async def test_new_mail_is_said_and_the_message_keeps_its_place(scene, size):
    """Check 25. Break: count every message that was not listed as more."""
    scene_of(scene, **with_new(2))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_end(pilot, app, scene)
        line = screen_line(app)
        await loads(pilot, app, scene)

        assert note(app) == (
            "18 more messages listed, and 2 new ones at the top."
        )
        assert highlighted(app) == 26
        assert screen_line(app) == line
        assert uids(app)[0] == 47


# ----------------------------------------------------------------------------
async def test_only_new_mail_says_down_looks_for_more(scene):
    """Check 26: as many new as a load lists. Break: say there are no
    more, or ask again though the message is still listed."""
    scene_of(scene, **with_new(20))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)

        assert note(app) == "20 new messages at the top; Down looks for more."
        assert highlighted(app) == 26
        assert sent(scene, "mail.search") == 2
        assert status(app).startswith(HINT)

        await loads(pilot, app, scene)

        assert note(app) == "20 more messages listed."


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("new", "limits", "said"),
    [
        (
            25,
            [40, 65],
            "20 more messages listed, and 25 new ones at the top.",
        ),
        (
            100,
            [40, 80, 120],
            "100 new messages at the top; Down looks for more.",
        ),
    ],
)
async def test_more_new_mail_than_a_load_lists_is_asked_for(
    scene, new, limits, said
):
    """Checks 26 and 38: enough is asked for that the message highlighted
    stays, and only that list is laid out. Break: ask once, or lay out
    each answer."""
    scene_of(scene, **with_new(new))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        views, laid = viewed(scene), []
        lay_out = mail.lay_out
        mail.lay_out = lambda: laid.append(1) or lay_out()
        await loads(pilot, app, scene)

        asked = [each.get("limit") for each in scene.params("mail.search")]

        assert asked[1:] == limits
        assert len(laid) == 1
        assert highlighted(app) == 26
        assert mail.message["uid"] == 26
        assert viewed(scene) == views
        assert note(app) == said


# ----------------------------------------------------------------------------
async def test_a_message_still_listed_needs_no_second_request(scene):
    """The rulings' 2: from the menu on the first message, which stays
    however much of the old list is pushed off. Break: ask again whenever
    much new mail came in."""
    scene_of(scene, **with_new(25))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app, scene, search=False)
        await rests(pilot, app)
        app.mail_screen().action_list_more()
        await settle(pilot, lambda: len(uids(app)) == 40)
        await rests(pilot, app)

        assert highlighted(app) == 45
        assert sent(scene, "mail.search") == 2
        assert note(app) == "25 new messages at the top; Down looks for more."


# ----------------------------------------------------------------------------
async def test_new_mail_past_three_requests_moves_the_highlight(scene):
    """Check 38. Break: ask until the message is found, or call it gone."""
    scene_of(
        scene,
        **with_new(110),
        messages={str(uid): view(uid) for uid in range(1, 46)},
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)

        asked = [each.get("limit") for each in scene.params("mail.search")]

        assert asked[1:] == [40, 80, 120]
        assert note(app) == screens.MUCH_NEW_MAIL
        assert note(app) == (
            "A lot of new mail came in; the highlight has moved."
        )
        # The nearest one still listed.
        assert highlighted(app) == uids(app)[-1] == 36


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("nth", [1, 2, 3])
async def test_escape_during_any_request_of_a_load_keeps_the_list(scene, nth):
    """Check 38. Break: lay out what the requests before it brought."""
    scene_of(scene, **with_new(110), hold="mail.search", hold_from=1 + nth)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        listed, views = uids(app), viewed(scene)
        await pilot.press("down")
        await holding(pilot, scene)
        await settle(pilot, lambda: mail.wait is not None)
        await pilot.press("escape")
        await settle(pilot, lambda: note(app).startswith("Stopped"))
        await rests(pilot, app)

        assert uids(app) == listed
        assert highlighted(app) == 26
        assert mail.message["uid"] == 26
        assert viewed(scene) == views
        assert sent(scene, "mail.search") == 1 + nth


# ----------------------------------------------------------------------------
async def test_gone_and_new_mail_too_says_only_that_it_is_gone(scene):
    """The rulings' section 6: two requests, since the first cannot tell;
    then the message is not there though there is room for it. Break: call
    it pushed off."""
    scene_of(
        scene,
        **with_new(25),
        gone=[26],
        messages={str(uid): view(uid) for uid in range(1, 46)},
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)

        assert sent(scene, "mail.search") == 3
        assert note(app) == (
            "21 more messages listed. The one you were on is gone."
        )


# ----------------------------------------------------------------------------
@SIZES
async def test_the_wait_line_does_not_name_the_folder_again(scene, size):
    """Check 37. Break: name the folder, which cuts the seconds at 60x20."""
    scene_of(scene, **hold_load())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await at_end(pilot, app, scene)
        await pilot.press("down")
        await holding(pilot, scene)
        await settle(pilot, lambda: "Listing more" in last_line(app))
        whole = re.search(
            r"Listing more messages \.\.\. \d+ s  (.*)", last_line(app)
        )

        assert whole is not None

        if size == SMALL:
            assert whole[1].rstrip() == "Esc stops it"

        else:
            assert whole[1].rstrip().startswith("E")
            assert whole[1].rstrip().endswith("…")


# ----------------------------------------------------------------------------
async def test_the_message_gone_meanwhile_is_said(scene):
    """Check 27. Break: leave the words as they are."""
    scene_of(scene, gone=[26])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)

        assert highlighted(app) == 27
        assert note(app) == (
            "21 more messages listed. The one you were on is gone."
        )


# ----------------------------------------------------------------------------
async def test_a_folder_renumbered_starts_again(scene):
    """Check 28. Break: match the messages by UID alone."""
    scene_of(scene, renumbered=1800)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)

        assert highlighted(app) == 45
        assert note(app) == (
            "The folder changed on the server; the list starts again."
        )


# ############################################################################
# Afterwards
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["ctrl+r", "n"])
async def test_reading_it_again_keeps_the_longer_list(scene, key):
    """Check 29; and check 33, the folder opened again starts from its own
    number. Break: read it again by the search's own number."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene, search=key == "n")
        await loads(pilot, app, scene)
        await pilot.press(*["j"] * 15)
        await rests(pilot, app)

        assert highlighted(app) == 11

        await loads(pilot, app, scene, key)

        assert len(uids(app)) == 40
        assert highlighted(app) == 11
        assert note(app) == "Reloaded."

        tree = mail.query_one(FolderTree)
        tree.focus()
        tree.point_at("INBOX.Lists")
        await loads(pilot, app, scene, "enter")

        assert "limit" not in scene.params("mail.search")[-1]
        assert len(uids(app)) == 20
        assert highlighted(app) == 45


# ----------------------------------------------------------------------------
async def test_all_those_listed_deleted_the_next_list_is_the_usual_one(scene):
    """Check 31. Break: read the list again as long as it was."""
    scene_of(scene, total=65)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)
        await pilot.press("X")
        await reach(pilot, app, DeleteScopeScreen)
        await pilot.pause()

        assert "The 40 listed" in screen_text(app)

        await pilot.press("y")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: uids(app) == list(range(25, 5, -1)))


# ----------------------------------------------------------------------------
async def test_all_those_listed_moved_the_next_list_is_the_usual_one(scene):
    """Check 32: 100 messages, 40 listed and moved, and then 20 listed.
    Break: read the list again as long as it was."""
    scene_of(scene, total=100)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await at_end(pilot, app, scene)
        await loads(pilot, app, scene)
        await to_archive(pilot, app, MoveScopeScreen)

        assert "The 40 listed" in screen_text(app)

        await pilot.press("y")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: uids(app) == list(range(60, 40, -1)))


# ----------------------------------------------------------------------------
async def test_a_load_leaves_the_open_message_as_it_is(scene):
    """Check 34: the countdown goes on, and the text stays where it was
    read to. Break: open the message again once the list has loaded."""
    keep_settings(mark_read_after=10)
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        reader = mail.query_one(Reader)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        await pilot.press("j", "j")
        await settle(pilot, lambda: reader.scroll_offset.y == 2)
        timer, views = mail.count_timer, viewed(scene)
        await loads(pilot, app, scene, "right")

        assert mail.count_timer is timer
        assert reader.scroll_offset.y == 2

        assert viewed(scene) == views
        assert sent(scene, "mail.mark.plan") == 0


# ----------------------------------------------------------------------------
async def test_a_message_left_unread_stays_so_through_a_load(scene):
    """Check 34's other half. Break: forget what ``U`` left unread."""
    keep_settings(mark_read_after=10)
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        await pilot.press("U")
        await loads(pilot, app, scene, "right")

        assert mail.kept_unread == mail.highlighted_key()
        assert not mail.counting

        await pilot.press("escape", "enter")
        await pilot.pause()

        assert not mail.counting
        assert sent(scene, "mail.mark.plan") == 0


# ----------------------------------------------------------------------------
async def test_a_folder_that_refused_a_mark_is_still_remembered(scene):
    """Section 7: loading more is not listing the folder again. Break:
    forget it with every listing."""
    scene_of(scene, refuse="mail.mark.plan", refusal_message="read-only")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.marks_refused == "INBOX.Lists")
        await loads(pilot, app, scene, "right")

        assert mail.marks_refused == "INBOX.Lists"

        await pilot.press("right")
        await rests(pilot, app)

        assert sent(scene, "mail.mark.plan") == 1


# ----------------------------------------------------------------------------
async def test_the_trees_cursor_stays_where_it_is(scene):
    """Section 7. Break: put it on the folder listed, as a reload does."""
    scene_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await at_end(pilot, app, scene)
        tree = mail.query_one(FolderTree)
        tree.point_at("Archive")
        await loads(pilot, app, scene)
        at = tree.at_cursor()

        assert at is not None
        assert at.name == "Archive"


# ############################################################################
# Every size
# ############################################################################


# ----------------------------------------------------------------------------
def test_every_note_fits_the_tip_row():
    """Check 35: 58 columns at 60x20, up to a thousand at a time. Break:
    add the words that a message is gone to any other."""
    found = {
        render.loaded_words(more, top, may, kept, last)
        for more in (0, 1, 5, 20, 1000)
        for top in (0, 1, 2, 1000)
        for may in (True, False)
        for kept in (True, False)
        for last in (True, False)
    }

    assert "1 more message listed." in found
    assert "1 new message at the top; there are no more below." in found
    assert "1 more message listed, and 1 new one at the top." in found
    assert "2 new messages at the top; there are no more below." in found

    named = command(MAIL, "list_more").description
    others = {
        LAST,
        WARNING,
        screens.MUCH_NEW_MAIL,
        "The folder changed on the server; the list starts again.",
        f"Right Next message: {NO_MORE}",
        f"{named}: there are no more messages.",
        f"{named}: the list is empty.",
        f"{named}: waiting for mailctl; Esc stops it.",
        "Couldn't list more messages: mailctl refused.",
    }

    assert [words for words in found | others if cell_len(words) > 58] == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("colour", [True, False], ids=["colour", "no-color"])
@pytest.mark.parametrize("tree", [True, False], ids=["tree", "no-tree"])
async def test_the_hint_is_whole_beside_a_long_folder_name(
    scene, monkeypatch, tree, colour
):
    """Checks 35 and 36, at 60x20. Break: say it after the other words."""
    if not colour:
        monkeypatch.setenv("NO_COLOR", "1")

    first = FOLDERS["folders"][0]
    folders = {**FOLDERS, "folders": [first, {**first, "name": LONG}]}
    scene_of(scene, listing=held(45, LONG), folders=folders)
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await settle(pilot, lambda: len(uids(app)) == 20)

        if not tree:
            await pilot.press("t")

        mail = app.mail_screen()
        mail.query_one(DataTable).focus()
        await pilot.press("end")
        await rests(pilot, app)

        assert HINT in last_line(app)

        await pilot.press("enter")
        await settle(pilot, lambda: mail.in_pane)
        await pilot.pause()

        assert "Right looks for more." in last_line(app)

        # The tree's own folder is what the line is about there.
        if tree:
            mail.query_one(FolderTree).focus()
            await pilot.pause()

            assert "looks for more" not in last_line(app)
