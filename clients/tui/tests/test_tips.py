"""The tips on the row over the status line (#597), against the stub API:
which tip shows where, when it changes, and what comes before it. The
checks are the design's, by number.

The times are the real ones, on a clock the test moves (:class:`Clock`), so
nothing here waits for a tip or depends on how fast the machine is.
"""

import tomllib
from itertools import pairwise
from types import SimpleNamespace

import pytest
from conftest import (
    CAPABILITIES,
    LISTING,
    Scene,
    find,
    keep_settings,
    name_it,
    put_folder,
    reach,
    settle,
)
from mailctl_tui import app as app_module
from mailctl_tui import prefs, tips
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import MailctlApp
from mailctl_tui.frame import Framed, KeyMapScreen, MenuScreen, action_name
from mailctl_tui.offer import (
    FILTER_LIST,
    FILTER_PANE,
    LIST_PANE,
    MAIL,
    READER_PANE,
    TREE_PANE,
    command,
)
from mailctl_tui.screens import MailScreen, PlanScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.tips import DRAFTS, TIPS, Here, Turns, fits
from mailctl_tui.tree import FolderTree
from reply_support import message
from test_filter_view import five
from test_flow import open_form
from textual.keys import _character_to_key
from textual.widgets import DataTable, RadioSet

SMALL = (80, 24)
NARROW = (60, 20)
SIZES = pytest.mark.parametrize("size", [NARROW, SMALL], ids=["60", "80"])

EVERYTHING = {**CAPABILITIES, "mark": True, "send": True}

FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [
        {"name": "INBOX", "subscribed": True},
        {"name": "INBOX.Lists", "subscribed": True},
        {"name": "Old", "subscribed": False},
        {"name": "Work", "subscribed": True},
        {"name": "Work.A", "subscribed": True},
    ],
}

ALERT = {"kind": "alert", "channel": "mail", "text": "Quota at 90%"}
REMINDER = "1 server alert this session; 3 shows them under Account."

# A key bound to nothing: it takes a note off the row.
NO_KEY = "ctrl+underscore"

# The tip of a draft shows in the folder for drafts alone, which none of these
# opens; test_draft_list.py has it (#544 - drafts).
LISTS = {
    name: tuple(tip for tip in each if tip.only != DRAFTS)
    for name, each in tips.LISTS.items()
}
GENERAL = [tip.text() for tip in TIPS]


# ----------------------------------------------------------------------------
def words(*names: str) -> list[str]:
    """The tips of the lists ``names``, in order."""
    return [tip.text() for name in names for tip in LISTS[name]]


MAILS = words("mail", "mail-tree", "mail-list", "mail-message")
FILTERS_ = words("filters", "filters-list", "filters-shown")


class Clock:
    """The time the tip row runs by, which only a test moves. It keeps the
    row's timers, and rings each when its time comes."""

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        self.now = 1000.0
        self.timers: list[SimpleNamespace] = []

    # ------------------------------------------------------------------------
    def set(self, delay: float, callback) -> SimpleNamespace:
        timer = SimpleNamespace(at=self.now + delay, callback=callback)
        timer.stop = lambda: timer in self.timers and self.timers.remove(timer)
        self.timers.append(timer)

        return timer

    # ------------------------------------------------------------------------
    async def passes(self, pilot, seconds: float) -> None:
        # What was pressed before is dealt with at the time it was pressed.
        await pilot.pause()
        end = self.now + seconds

        while due := [each for each in self.timers if each.at <= end]:
            timer = min(due, key=lambda each: each.at)
            self.timers.remove(timer)
            self.now = max(self.now, timer.at)
            timer.callback()
            await pilot.pause()

        self.now = end


# ----------------------------------------------------------------------------
@pytest.fixture
def clock(monkeypatch) -> Clock:
    clock = Clock()
    set_timer = MailctlApp.set_timer

    def timer(self, delay, callback=None, **kwargs):
        if getattr(callback, "__name__", "") in ("row_turn", "end_message"):
            return clock.set(delay, callback)

        return set_timer(self, delay, callback, **kwargs)

    monkeypatch.setattr(MailctlApp, "set_timer", timer)
    monkeypatch.setattr(
        app_module, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )

    return clock


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def unmarked() -> None:
    """Opening a message marks nothing, so no note of it takes the row."""
    keep_settings(mark_read_after="never")


# ----------------------------------------------------------------------------
@pytest.fixture
def mail(scene) -> Scene:
    filters = five()

    for each in filters["filters"]:
        each["source"] = "stop;"

    scene.flow(
        capabilities=EVERYTHING,
        folders=FOLDERS,
        filters=filters,
        message=message(),
    )

    return scene


# ----------------------------------------------------------------------------
def row(app) -> str:
    """The tip row, as drawn."""
    strips = app.screen._compositor.render_strips()

    return "".join(segment.text for segment in strips[-2]).strip()


# ----------------------------------------------------------------------------
async def ready(pilot, app) -> MailScreen:
    """Mail, its list focused, and all it reads at the start read."""
    await reach(pilot, app, MailScreen)
    screen = app.screen
    await settle(
        pilot,
        lambda: (
            screen.folders_read
            and bool(screen.listing)
            and app.filters is not None
            and not screen.busy
        ),
    )
    await pilot.press(NO_KEY)
    await pilot.pause()

    return screen


# ----------------------------------------------------------------------------
async def into(pilot, app, pane: str) -> None:
    """Put the focus in ``pane`` of the screen up now."""
    widget = {
        TREE_PANE: "#tree",
        LIST_PANE: "#messages",
        READER_PANE: "#reader",
        FILTER_LIST: "#filters",
        FILTER_PANE: "#filter-view",
    }[pane]
    app.screen.query_one(widget).focus()
    await settle(pilot, lambda: app.screen.pane_with_focus() == pane)
    await pilot.pause()


# ----------------------------------------------------------------------------
async def section(pilot, app, key: str, screen: type) -> None:
    await pilot.press(key)
    await reach(pilot, app, screen)
    await pilot.pause()


# ----------------------------------------------------------------------------
async def turns(pilot, app, clock: Clock, count: int) -> list[str]:
    """The next ``count`` things the row shows, a turn each."""
    seen = []

    for _ in range(count):
        await clock.passes(pilot, tips.TIP_SECONDS)
        seen.append(app.notice)

    return seen


# ############################################################################
# The words
# ############################################################################


# ----------------------------------------------------------------------------
def test_every_tip_is_58_columns_at_most_and_the_times_are_the_designs():
    """Check 1. Break: add a word to the longest tip."""
    every = [tip for each in LISTS.values() for tip in each]

    # Section 6's tables: every list, and how many tips it has.
    assert {name: len(each) for name, each in LISTS.items()} == {
        "general": 8,
        "mail": 8,
        "mail-tree": 3,
        "mail-list": 12,
        "mail-message": 5,
        "filters": 4,
        "filters-list": 3,
        "filters-shown": 2,
        "account": 3,
        "form": 3,
        "change": 1,
    }

    for tip in every:
        assert fits(tip.text(), 60), tip.text()
        assert tip.text().startswith("Tip: ")
        assert "None" not in tip.text() and "  " not in tip.text()

    assert max(len(tip.text()) for tip in every) == 58
    assert (tips.TIP_SECONDS, tips.LEAST_SECONDS, tips.REST_SECONDS) == (
        15.0,
        5.0,
        2.0,
    )
    assert tips.SHOW_TIPS


# ----------------------------------------------------------------------------
# Each place, how to get to it from Mail's list, and the lists it shows.
async def _tree(pilot, app):
    await into(pilot, app, TREE_PANE)


async def _list(pilot, app):
    await into(pilot, app, LIST_PANE)


async def _message(pilot, app):
    await into(pilot, app, READER_PANE)


async def _filters(pilot, app):
    await section(pilot, app, "2", FiltersScreen)
    # Take off the note that says the filters were read.
    await pilot.press(NO_KEY)
    await pilot.pause()


async def _filter(pilot, app):
    await _filters(pilot, app)
    await into(pilot, app, FILTER_PANE)


async def _account(pilot, app):
    await section(pilot, app, "3", AccountScreen)


async def _form(pilot, app):
    await open_form(pilot, app)
    await pilot.pause()


async def _change(pilot, app):
    await open_form(pilot, app)
    await name_it(pilot, app, "repo")
    await put_folder(pilot, app, "INBOX.Lists")
    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)


PLACES = {
    "tree": (_tree, ("mail-tree", "mail")),
    "list": (_list, ("mail-list", "mail")),
    "message": (_message, ("mail-message", "mail")),
    "filters": (_filters, ("filters-list", "filters")),
    "filter": (_filter, ("filters-shown", "filters")),
    "account": (_account, ("account",)),
    "form": (_form, ("form",)),
    "change": (_change, ("change",)),
}


# ----------------------------------------------------------------------------
def test_every_list_has_a_place_it_shows_in():
    """The tests over PLACES reach every list but the general one."""
    shown = {name for _, names in PLACES.values() for name in names}

    assert shown == set(LISTS) - {"general"}


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("where", PLACES)
async def test_show_a_tip_reaches_every_tip_of_its_place_whole(
    mail, clock, size, where
):
    """Checks 2, 7, 14 and 16. Break: leave a list out of the rounds, show
    a tip that does not fit, one of another screen's, one the form's fields
    would take as text, or the same tip twice."""
    go, lists = PLACES[where]
    app = mail.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await go(pilot, app)
        await pilot.press(NO_KEY)
        seen = []

        # Every third is the pane's, whose longest list has 12.
        for _ in range(3 * 12 + 3):
            app.action_show_tip()
            await pilot.pause()
            seen.append(app.notice)

            assert row(app) == app.notice

        general = GENERAL if where != "form" else (GENERAL[:2] + GENERAL[4:])

        assert set(seen) == {*words(*lists), *general}
        assert all(a != b for a, b in pairwise(seen))


# ----------------------------------------------------------------------------
# The words by which a tip says which pane its key is for.
NAMED = ("In the list,", "In the tree,", "In the folder tree,", "In a message")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", PLACES)
async def test_a_key_a_tip_names_is_its_commands_wherever_it_shows(
    mail, clock, where
):
    """Checks 3 and 4. In the pane a tip is for, the key it names runs the
    command it says. In the screen's other panes it does too, or is dimmed
    and says why, or the tip names its pane. What each command does is its
    own tests' to hold. Break: say "N makes a folder" without the pane, or
    give a tip a key its screen does not bind."""
    go, lists = PLACES[where]
    app = mail.app()
    checked = 0

    def reached(tip: tips.Tip) -> list[bool | None]:
        """For each key: enabled, dimmed (None), or not its command's."""
        found: list[bool | None] = []

        for each in tip.keys:
            item = command(*each)
            key = item.key or item.menu_key or ""
            key = _character_to_key(key) if len(key) == 1 else key
            active = app.active_bindings.get(key)

            if active is None or action_name(
                active.binding.action
            ) != action_name(item.action):
                found.append(False)

            elif active.enabled:
                found.append(True)

            else:
                assert app.screen.why(action_name(item.action)), tip.text()

                found.append(None)

        return found

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)
        await settle(pilot, lambda: bool(screen.message))
        await go(pilot, app)
        own, *_ = lists

        for tip in LISTS[own]:
            # The first and last rows dim one of the two that step.
            assert False not in reached(tip), tip.text()
            assert not tip.keys or True in reached(tip) or own == "form"
            checked += 1

        # In this pane, the tips of the screen's others.
        screen_lists = {
            *tips.PANES.get(app.screen.SCREEN, {}).values(),
            tips.SCREENS[app.screen.SCREEN],
        }

        for name in screen_lists:
            for tip in LISTS[name]:
                if not tip.text().startswith(
                    tuple(f"Tip: {said}" for said in NAMED)
                ):
                    assert False not in reached(tip), tip.text()
                    checked += 1

        if where not in ("form",):
            assert all(reached(tip) == [True] * len(tip.keys) for tip in TIPS)

    assert checked


# ----------------------------------------------------------------------------
async def test_tab_goes_round_the_three_panes(mail, clock):
    """Check 3, for the one tip whose key is no command's."""
    app = mail.app()
    seen = set()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)

        for _ in range(3):
            await pilot.press("tab")
            await pilot.pause()
            seen.add(screen.pane_with_focus())

    assert seen == {TREE_PANE, LIST_PANE, READER_PANE}


# ############################################################################
# Which one shows
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_first_is_f10_and_then_list_mail_general(mail, clock):
    """Checks 5 and 6. Break: start with the pane's tip, or take the
    starting tip off early as an arrival."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)

        assert app.notice == GENERAL[0]
        assert app.notice.startswith("Tip: F10 ")

        await clock.passes(pilot, 14.9)

        assert app.notice == GENERAL[0]

        await clock.passes(pilot, 0.1)

        assert app.notice == words("mail-list")[0]
        assert await turns(pilot, app, clock, 5) == [
            words("mail")[0],
            GENERAL[1],
            words("mail-list")[1],
            words("mail")[1],
            GENERAL[2],
        ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["list", "filters", "account", "form"])
async def test_three_dozen_turns_show_only_the_screens_tips_and_general_ones(
    mail, clock, where
):
    """Checks 7, 14 and 16. Break: keep one shared list."""
    go, lists = PLACES[where]
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await go(pilot, app)
        await pilot.press(NO_KEY)
        seen = await turns(pilot, app, clock, 36)
        own = words(*lists)

        assert set(seen) <= {*own, *GENERAL}
        assert set(own) <= set(seen)
        assert sum(each in GENERAL for each in seen) == 12
        assert all(a != b for a, b in pairwise(seen))

        if where == "form":
            assert not set(GENERAL[2:4]) & set(seen)


# ----------------------------------------------------------------------------
async def test_arriving_in_a_pane_changes_the_tip_once_a_run(mail, clock):
    """Check 8. Break: change it at every visit, or not until its time is
    up."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await clock.passes(pilot, 6)
        await pilot.press("shift+tab")
        await clock.passes(pilot, 1.9)

        assert app.screen.pane_with_focus() == TREE_PANE
        assert app.notice == GENERAL[0]

        await clock.passes(pilot, 0.1)

        assert app.notice in words("mail-tree")

        shown = app.notice
        await pilot.press("tab")
        await clock.passes(pilot, 6)
        await pilot.press("shift+tab")
        await clock.passes(pilot, 8.9)

        assert app.notice == shown

        await clock.passes(pilot, 0.1)

        # The round goes on from there: the screen's, then general.
        assert app.notice in words("mail")
        assert await turns(pilot, app, clock, 1) == [GENERAL[1]]


# ----------------------------------------------------------------------------
async def test_an_arrival_waits_until_the_tip_has_had_five_seconds(
    mail, clock
):
    """Check 9. Break: change it once the focus has rested, whatever the
    tip has had."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await clock.passes(pilot, 1)
        await pilot.press("shift+tab")
        await clock.passes(pilot, 3.9)

        assert app.notice == GENERAL[0]

        await clock.passes(pilot, 0.1)

        assert app.notice in words("mail-tree")


# ----------------------------------------------------------------------------
async def test_a_change_due_is_dropped_once_the_focus_moves_on(mail, clock):
    """Section 4: at 5 seconds the focus is back in the list, so nothing
    changes. Break: remember the tree rather than look where it is."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("shift+tab")
        await clock.passes(pilot, 3)
        await pilot.press("tab")
        await clock.passes(pilot, 11.9)

        assert app.notice == GENERAL[0]


# ----------------------------------------------------------------------------
async def test_tabbing_through_the_panes_changes_nothing(mail, clock):
    """Check 10. Break: count the rest from the first Tab."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await clock.passes(pilot, 6)

        for _ in range(3):
            await pilot.press("tab")
            await clock.passes(pilot, 0.6)

        assert app.screen.pane_with_focus() == LIST_PANE
        assert app.notice == GENERAL[0]

        await clock.passes(pilot, 7)

        assert app.notice == GENERAL[0]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("over", ["notification", "popup", "note", "prompt"])
async def test_an_arrival_under_something_else_is_kept(mail, clock, over):
    """Check 11, and section 4's note and prompt. Break: use the arrival up
    as the focus rests, whatever the row shows."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)
        # Past the list's own turn, so that the next is not the pane's.
        await clock.passes(pilot, 21)
        before = app.notice

        assert before in words("mail-list")

        if over == "notification":
            app.record("Saved.")

        await into(pilot, app, TREE_PANE)

        if over == "popup":
            await section(pilot, app, "question_mark", KeyMapScreen)

        elif over == "note":
            screen.show_status("Not now.")

        elif over == "prompt":
            screen.show_prompt("Which?")

        await clock.passes(pilot, 14)

        assert app.notice not in words("mail-tree")

        if over == "popup":
            await pilot.press("escape")
            await reach(pilot, app, MailScreen)

        elif over in ("note", "prompt"):
            screen.show_prompt("")
            screen.show_status("")

        seen = [app.notice]

        while app.notice in ("", before) or app.notice.endswith("Saved."):
            await clock.passes(pilot, 1)
            seen.append(app.notice)

            assert len(seen) < 60

        assert app.notice in words("mail-tree")


# ----------------------------------------------------------------------------
async def test_another_section_takes_mails_tip_off_at_once(mail, clock):
    """Check 12. Break: leave it until its time is up."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await clock.passes(pilot, 15)

        assert app.notice in words("mail-list")

        await section(pilot, app, "2", FiltersScreen)

        assert app.notice in {*FILTERS_, *GENERAL}

        # Take off the note that says the filters were read.
        await pilot.press(NO_KEY)
        await pilot.pause()

        assert row(app) == app.notice


# ----------------------------------------------------------------------------
async def test_a_general_tip_stays_until_the_focus_has_rested(mail, clock):
    """Check 13. Break: take every tip off with its screen."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await clock.passes(pilot, 6)
        await section(pilot, app, "2", FiltersScreen)
        # Take off the note that says the filters were read.
        await pilot.press(NO_KEY)
        await clock.passes(pilot, 1.9)

        assert app.notice == GENERAL[0]

        await clock.passes(pilot, 0.1)

        assert app.notice in words("filters-list")


# ----------------------------------------------------------------------------
async def test_the_form_takes_off_a_tip_its_fields_would_make_untrue(
    mail, clock
):
    """Check 14, for one on the row as the form opens. Break: leave it, as
    a general tip is left elsewhere."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)

        for _ in range(9):
            if app.notice != GENERAL[2]:
                app.action_show_tip()

        assert app.notice == GENERAL[2]

        await open_form(pilot, app)

        assert app.notice in words("form")

        # So for the form's choices, too, which are no text field.
        choices = app.screen.query(RadioSet).first()
        choices.focus()
        await settle(pilot, lambda: app.screen.focused is choices)

        for _ in range(30):
            app.action_show_tip()

            assert app.notice not in GENERAL[2:4]


# ----------------------------------------------------------------------------
@SIZES
async def test_a_text_field_has_no_tip_of_a_key_it_takes_as_text(
    mail, clock, size
):
    """In Account's seconds field ``1`` is typed, not Mail's key. Break:
    pass such tips over on the form alone, by its name, or leave one that
    was on the row as the field took the focus."""
    keep_settings(mark_read_after=3)
    app = mail.app()
    typed = {
        *words("account")[:2],
        *(each for each in GENERAL if each[5:7] in ("? ", "1,")),
    }

    assert len(typed) == 4

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await _account(pilot, app)
        checks = app.screen.focused
        field = app.screen.query_one("#mark-delay")
        seen = set()

        for gone in sorted(typed):
            for _ in range(30):
                if app.notice != gone:
                    app.action_show_tip()

            assert app.notice == gone

            field.focus()
            await settle(pilot, lambda: app.screen.focused is field)
            await pilot.pause()

            assert app.notice not in typed
            assert row(app) == app.notice

            for _ in range(12):
                app.action_show_tip()
                seen.add(app.notice)

            checks.focus()
            await settle(pilot, lambda: app.screen.focused is checks)

        assert seen == {
            words("account")[2],
            *(each for each in GENERAL if each not in typed),
        }


# ----------------------------------------------------------------------------
async def test_with_the_tree_hidden_no_tip_is_about_it(mail, clock):
    """Check 15. Break: show the tips about it all the same, or leave out
    the one that brings it back."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)
        await pilot.press("t", NO_KEY)

        assert not screen.tree_shown

        seen = set(await turns(pilot, app, clock, 30))
        hidden = {
            *words("mail-tree"),
            words("mail")[0],
            *words("mail")[6:],
        }

        assert len(hidden) == 6
        assert not seen & hidden
        assert "Tip: t hides the folder tree and shows it again." in seen


# ############################################################################
# States
# ############################################################################


# ----------------------------------------------------------------------------
async def _empty(pilot, app, scene):
    pass


async def _searched(pilot, app, scene):
    await find(pilot, app, sender="github")
    await settle(pilot, lambda: app.screen.in_search and not app.screen.busy)


async def _unread(pilot, app, scene):
    assert app.screen.message_unread


async def _read(pilot, app, scene):
    app.screen.query_one("#messages", DataTable).move_cursor(row=1)
    await into(pilot, app, READER_PANE)

    assert not app.screen.message_unread


async def _hidden(pilot, app, scene):
    await into(pilot, app, TREE_PANE)
    app.screen.query_one(FolderTree).point_at("Old")


async def _closed(pilot, app, scene):
    await into(pilot, app, TREE_PANE)
    app.screen.query_one(FolderTree).point_at("Work")


async def _broken(pilot, app, scene):
    await _filters(pilot, app)

    assert any(app.screen.broken_rows())


async def _off(pilot, app, scene):
    await _filters(pilot, app)
    app.screen.query_one("#filters", DataTable).move_cursor(row=4)


# The state, how to make it, what differs in the scene, its tip, and the
# list that tip is in.
READ_ONLY = {**LISTING, "messages": LISTING["messages"][1:]}
CASES = {
    "empty": (_empty, {"listing": {**LISTING, "messages": []}}, "/", "mail"),
    "search": (_searched, {"listing": READ_ONLY}, "M", "mail-list"),
    "unread": (_unread, {}, "Moving", "mail-list"),
    "read": (_read, {}, "U", "mail-message"),
    "hidden": (_hidden, {}, "In the tree, ~", "mail-tree"),
    "closed": (_closed, {}, "In the folder tree, Space", "mail-tree"),
    "broken": (_broken, {}, "!", "filters-list"),
    "off": (_off, {"filters": five(findings=[])}, "t", "filters-list"),
}


# ----------------------------------------------------------------------------
def test_the_states_are_the_designs_in_its_order():
    """Section 5's table. Break: put unread before a search's results."""
    assert [
        next(
            name
            for name, (_, _, start, named) in CASES.items()
            if named == state.named
            and state.tip.text().startswith(f"Tip: {start} ")
        )
        for state in tips.STATES
        if state.tip.only != DRAFTS
    ] == list(CASES)
    # On a draft, before any other tip of the pane's own.
    assert [state.named for state in tips.STATES[1:3]] == [
        "mail-list",
        "mail-message",
    ]
    assert {state.tip for state in tips.STATES[1:3]} == {tips.EDIT}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", CASES)
async def test_a_state_brings_its_tip_forward_once(scene, clock, name):
    """Check 17. Break: bring it at every turn, never, or again in the next
    run."""
    make, changes, start, named = CASES[name]
    scene.flow(
        **{
            "capabilities": EVERYTHING,
            "folders": FOLDERS,
            "filters": five(),
            **changes,
        }
    )
    tip = next(
        each for each in words(named) if each.startswith(f"Tip: {start} ")
    )
    others = [
        each
        for each in words(named)
        if each != tip
        and not (name == "off" and "!" in each)
        # The message here was sent to no other address, so the tip is
        # offered neither before the message is read nor after.
        and "Tip: A " not in each
    ]

    async def pane_turns(app, pilot, count: int) -> list[str]:
        """What the next ``count`` turns of the pane show."""
        found = []

        for _ in range(count):
            app.turns.turn = Turns.PANE
            app.action_show_tip()
            await pilot.pause()
            found.append(app.notice)

        return found

    first = scene.app()

    async with first.run_test(size=SMALL) as pilot:
        await ready(pilot, first)
        await make(pilot, first, scene)

        assert await pane_turns(first, pilot, 1) == [tip]

        shown = await pane_turns(first, pilot, 1)

        assert tip not in shown

    second = scene.app()

    async with second.run_test(size=SMALL) as pilot:
        await ready(pilot, second)
        await make(pilot, second, scene)

        if named == "mail":
            # Mail's own turns begin that list again; the next test has it.
            assert tip not in await pane_turns(second, pilot, 5)

            return

        # The list goes on with the rest, and begins again with the tip.
        rest = [each for each in others if each not in shown]
        after = await pane_turns(second, pilot, len(rest) + 2)

        assert after[: len(rest)] == rest
        assert tip in after[len(rest) :]


# ----------------------------------------------------------------------------
def test_a_state_whose_tip_is_the_screens_waits_for_the_screens_list():
    """Check 17 for the empty folder, whose tip is in Mail's list. Break:
    keep what was brought forward with the pane's list."""
    here = Here(
        MAIL,
        LIST_PANE,
        frozenset({tips.EMPTY, tips.TREE_SHOWN}),
        EVERYTHING,
    )
    taken = Turns({})
    taken.turn = Turns.PANE
    seen, last = [], None

    for _ in range(3 * 9):
        last = taken.take(here, last)
        assert last is not None
        seen.append(last.text())

    mails = words("mail")

    assert seen[0] == mails[1]
    # Mail's own turns pass over it, and then begin again.
    assert seen[1::3][:7] == [mails[0], *mails[2:]]
    assert mails[1] not in seen[1 : 1 + 3 * 6 + 1]
    assert mails[1] in seen[1 + 3 * 6 + 1 :]


# ----------------------------------------------------------------------------
def test_the_first_state_whose_tip_may_still_come_wins():
    """Section 5: hidden, then closed, then the list's own order. Break:
    give up where the first state's tip has been shown."""
    here = Here(
        MAIL,
        TREE_PANE,
        frozenset({tips.HIDDEN, tips.CLOSED, tips.TREE_SHOWN}),
        EVERYTHING,
    )
    taken = Turns({"mail-tree": [1]})
    seen, last = [], None

    for _ in range(2):
        taken.turn = Turns.PANE
        last = taken.take(here, last)
        assert last is not None
        seen.append(last.text())

    # Space's was shown already, so the list's next follows.
    assert seen == [words("mail-tree")[2], words("mail-tree")[1]]

    taken = Turns({"mail-tree": [0, 2]})
    taken.turn = Turns.PANE

    assert taken.take(here, None) == LISTS["mail-tree"][0]


# ----------------------------------------------------------------------------
async def test_two_runs_with_unread_mail_open_on_different_tips(mail, clock):
    """Check 18. Break: forget at the end of a run what was shown."""
    seen = []

    for _ in range(2):
        app = mail.app()

        async with app.run_test(size=SMALL) as pilot:
            screen = await ready(pilot, app)

            assert screen.message_unread

            seen += await turns(pilot, app, clock, 1)

    assert seen[0] == "Tip: Moving through the list never marks mail read."
    assert seen[1] in words("mail-list") and seen[1] != seen[0]


# ----------------------------------------------------------------------------
async def test_a_states_tip_stays_when_the_state_ends(mail, clock):
    """Check 19. Break: take it off with the highlight."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)
        shown = await turns(pilot, app, clock, 1)
        await pilot.press("down", NO_KEY)
        await clock.passes(pilot, 6)

        assert not screen.message_unread
        assert [app.notice] == shown == words("mail-list")[:1]


# ----------------------------------------------------------------------------
async def test_the_tip_about_broken_filters_needs_one(scene, clock):
    """Check 20. Break: show it whatever the filters."""
    scene.flow(
        capabilities=EVERYTHING, folders=FOLDERS, filters=five(findings=[])
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await _filters(pilot, app)
        seen = await turns(pilot, app, clock, 30)

        assert not any(app.screen.broken_rows())
        assert not [each for each in seen if "!" in each]
        assert set(words("filters-list")[:2]) <= set(seen)


# ############################################################################
# What comes before a tip
# ############################################################################


# ----------------------------------------------------------------------------
async def test_what_the_user_must_see_takes_the_row_at_once(mail, clock):
    """Check 21, and that the tip's time does not run under a note or a
    prompt. Break: let it run there."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)
        await clock.passes(pilot, 10)
        tip = row(app)

        for show, hide, said in (
            (
                lambda: screen.show_status("Done."),
                lambda: screen.show_status(""),
                "Done.",
            ),
            (
                lambda: screen.show_status("Not saved.", attention=True),
                lambda: screen.show_status(""),
                "Not saved.",
            ),
            (
                lambda: screen.show_prompt("Which folder?"),
                lambda: screen.show_prompt(""),
                "Which folder?",
            ),
        ):
            show()
            await clock.passes(pilot, 40)

            assert row(app) == said

            hide()
            await clock.passes(pilot, 1)

            assert row(app) == tip == GENERAL[0]

        app.record("Saved.")
        await pilot.pause()

        assert row(app).endswith("Saved.")


# ----------------------------------------------------------------------------
async def test_a_reminder_takes_one_turn_and_cuts_no_tip_short(mail, clock):
    """Check 22. Break: show it as the message ends, or in a tip's place on
    an arrival."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        app.on_api_notification("server.alert", {"document": {"alert": ALERT}})
        await clock.passes(pilot, 14)

        assert app.message and app.notice == GENERAL[0]

        # The message ends with the turn, or just after it.
        await clock.passes(pilot, 2)
        shown = app.notice

        assert not app.message

        if shown != REMINDER:
            await clock.passes(pilot, 13.9)

            assert app.notice == shown

            await clock.passes(pilot, 0.1)

        assert app.notice == REMINDER

        after = await turns(pilot, app, clock, 3 * len(TIPS) + 3)

        # Once more, when the general list has gone round.
        assert after.count(REMINDER) == 1
        assert after[after.index(REMINDER) - 1] == GENERAL[-1]


# ----------------------------------------------------------------------------
async def test_an_arrival_does_not_bring_a_reminder_early(mail, clock):
    """Check 22 on an arrival. Break: let the reminder take its place."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        app.alerts.append(ALERT)
        app.reminders = app.reminders_now()
        await into(pilot, app, TREE_PANE)
        await clock.passes(pilot, 6)

        assert app.notice in words("mail-tree")
        assert await turns(pilot, app, clock, 1) == [REMINDER]


# ----------------------------------------------------------------------------
async def test_a_notification_then_blank_then_reminder_then_tip(mail, clock):
    """Check 23. Break: skip the blank turn, or the reminder."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        app.alerts.append(ALERT)
        app.record("Saved.")
        await clock.passes(pilot, 14.9)

        assert row(app).endswith("Saved.")

        await clock.passes(pilot, 0.1)

        assert row(app) == ""

        await clock.passes(pilot, 14.9)

        assert row(app) == ""
        assert await turns(pilot, app, clock, 2) == [
            REMINDER,
            words("mail-list")[0],
        ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "key, over", [("question_mark", KeyMapScreen), ("f10", MenuScreen)]
)
async def test_a_tip_waits_under_a_popup_and_a_menu(mail, clock, key, over):
    """Check 24. Break: let its time run there."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await clock.passes(pilot, 10)
        await section(pilot, app, key, over)
        await clock.passes(pilot, 40)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await clock.passes(pilot, 4.9)

        assert row(app) == GENERAL[0]

        await clock.passes(pilot, 0.1)

        assert row(app) == words("mail-list")[0]


# ############################################################################
# From run to run
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_trees_list_carries_on_in_the_next_run(mail, clock):
    """Check 25. Break: keep the general list's place alone."""
    seen = []

    for count in (2, 1):
        app = mail.app()

        async with app.run_test(size=SMALL) as pilot:
            await ready(pilot, app)
            await into(pilot, app, TREE_PANE)

            assert not {tips.HIDDEN, tips.CLOSED} & app.screen.tip_states()

            for _ in range(count):
                app.turns.turn = Turns.PANE
                app.action_show_tip()
                seen.append(app.notice)

    assert seen == words("mail-tree")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("named", LISTS)
def test_every_list_keeps_its_place_in_the_state_file(tmp_path, named):
    """Check 25, for each list: its place, and what was brought forward.
    Break: leave a list out of what is saved."""
    place = len(LISTS[named]) - 1
    kept = prefs.Prefs()

    if named == tips.GENERAL:
        kept.next_tip = place

    else:
        kept.tip_lists = {**Turns({}).places, named: [place]}
        kept.tip_lists.pop(tips.GENERAL)

    where = tmp_path / "state.toml"
    prefs.save_state(where, kept, tmp_path / "settings.toml")
    again = prefs.load(tmp_path / "settings.toml", where)

    assert not again.note
    assert Turns(
        {tips.GENERAL: [again.next_tip], **again.tip_lists}
    ).places == {name: [place if name == named else 0] for name in LISTS}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kept, first", [(3, 3), (7, 7), (8, 0), (27, 0)])
async def test_a_state_file_from_before_is_read(mail, clock, kept, first):
    """Check 26. Break: count round past the end, as before, or complain."""
    where = prefs.state_path()
    where.parent.mkdir(parents=True)
    where.write_text(f'theme = "terminal"\nnext_tip = {kept}\n')
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)

        assert not app.screen.note_words
        assert app.notice == GENERAL[first]

        await ready(pilot, app)

    now = tomllib.loads(where.read_text())

    assert now["next_tip"] == (first + 1) % len(TIPS)
    assert set(now["tip_lists"]) == set(LISTS) - {tips.GENERAL}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value", ["3", "{ mail = [] }", "{ mail = [-1] }", '{ mail = ["a"] }']
)
def test_places_the_tui_cannot_use_are_set_aside(tmp_path, value):
    where = tmp_path / "state.toml"
    where.write_text(f"tip_lists = {value}\n")
    found = prefs.load(tmp_path / "settings.toml", where)

    assert found.tip_lists == {}
    assert "tip_lists" in found.note


# ----------------------------------------------------------------------------
def test_a_place_past_the_end_or_of_no_list_is_dropped():
    """Break: index a list with a number from a longer one."""
    found = Turns({"mail": [99, 1], "mail-tree": [1, 0, 2, 9], "gone": [1]})

    assert found.places["mail"] == [0]
    assert found.places["mail-tree"] == [1, 2]
    assert "gone" not in found.places


# ----------------------------------------------------------------------------
async def test_a_state_file_that_cannot_be_written_changes_nothing(
    mail, clock
):
    """Check 27. Break: say so, or stop turning."""
    where = prefs.state_path().parent
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text("a file where the directory would be")
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)

        assert app.keep_state()
        assert await turns(pilot, app, clock, 2) == [
            words("mail-list")[0],
            words("mail")[0],
        ]
        assert not screen.note_words and row(app) == app.notice


# ############################################################################
# The provider and the setting
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_provider_that_cannot_mark_mail_has_no_tips_of_it(
    scene, clock
):
    """Check 28. Break: show Account's tip, which names no key, whatever
    the provider."""
    scene.flow(capabilities=CAPABILITIES, folders=FOLDERS, filters=five())
    app = scene.app()
    flags = "Tip: f flags the message, to find it again; f unflags it."
    unread = "Tip: U marks the message unread, or read again."
    account = "Tip: Choose here when opening a message marks it read."

    assert {flags, unread, account} <= set(MAILS + words("account"))

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        seen = set()

        for go, count in ((_list, 30), (_message, 12), (_account, 12)):
            await go(pilot, app)

            for _ in range(count):
                app.action_show_tip()
                seen.add(app.notice)

        assert not seen & {flags, unread, account}
        assert set(words("account")) - seen == {account}


# ----------------------------------------------------------------------------
async def test_with_the_tips_off_only_what_matters_shows(
    mail, clock, monkeypatch
):
    """Check 29. Break: leave the reminder out too, or let Show a tip go
    on to another."""
    monkeypatch.setattr(tips, "SHOW_TIPS", False)
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)

        assert row(app) == ""

        await into(pilot, app, TREE_PANE)

        assert set(await turns(pilot, app, clock, 4)) == {""}

        for show, hide in (
            (screen.show_status, screen.show_status),
            (screen.show_prompt, screen.show_prompt),
        ):
            show("Look.")
            await pilot.pause()

            assert row(app) == "Look."

            hide("")

        app.alerts.append(ALERT)
        app.record("Saved.")
        await pilot.pause()

        assert row(app).endswith("Saved.")
        assert await turns(pilot, app, clock, 4) == ["", REMINDER, "", ""]

        app.action_show_tip()

        assert app.notice.startswith("Tip: ")

        await clock.passes(pilot, 14.9)

        assert app.notice.startswith("Tip: ")

        await clock.passes(pilot, 0.1)

        assert row(app) == ""


# ----------------------------------------------------------------------------
async def test_a_tip_says_it_is_one_without_colour(mail, clock, monkeypatch):
    """Check 30."""
    monkeypatch.setenv("NO_COLOR", "1")
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)

        assert row(app).startswith("Tip: ")


# ----------------------------------------------------------------------------
async def test_applying_a_filter_leaves_the_row_to_its_prompt(mail, clock):
    """Section 6: it has no tips, and needs none. Break: take the prompt
    off while a filter is being applied."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await _filters(pilot, app)
        await pilot.press("x")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, Framed) and app.screen.SCREEN == "apply"
            ),
        )
        await clock.passes(pilot, 60)

        assert row(app) == "Enter finds the mail there; Esc goes back."


# ----------------------------------------------------------------------------
async def test_no_timer_starts_again_once_the_app_is_quitting(mail, clock):
    """Taking a note off the row restarts the row's timer. It must not do
    so while the app is closing (#696). Break: time it all the same."""
    app = mail.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await ready(pilot, app)
        app.stop_timers()
        screen.show_status("x")
        screen.show_status("")
        app.record("Saved.")
        await pilot.pause()

        assert app.row_timer is None and not clock.timers
