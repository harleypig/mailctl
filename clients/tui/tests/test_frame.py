"""The frame (#513), against the stub API: the three sections, the header,
the notice and status lines, the key map, the command list, and the keys
that work on every screen.

Each test names the acceptance check of the agreed design (#486, section
5) it runs, as it applies to the screens this frame has.
"""

import asyncio

import pytest
from conftest import CAPABILITIES, SIZE, name_it, opened, reach, settle
from mailctl_tui.account import AccountScreen
from mailctl_tui.frame import KeyMapScreen, MenuBar, MenuScreen
from mailctl_tui.matches import MatchValue
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import AddScreen, MailScreen, PlanScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.tips import TIPS
from test_flow import (
    open_form,
    open_message,
    open_plan,
    ready,
    rows,
    search,
    shown,
)
from test_guards import listed
from test_wording import provider_words, words_on
from textual.command import CommandPalette
from textual.widgets import Checkbox, DataTable, Input

SECTIONS = ("1", "2", "3")


# ----------------------------------------------------------------------------
def bar(app) -> str:
    """The menu bar, as drawn."""
    return str(app.screen.query_one(MenuBar).render())


# ----------------------------------------------------------------------------
async def go(pilot, app, key: str, mode: str) -> None:
    await pilot.press(key)
    await settle(pilot, lambda: app.current_mode == mode)
    await settle(pilot, lambda: app.screen.is_mounted)


# ----------------------------------------------------------------------------
async def folders_refused(pilot, app) -> None:
    """The app is ready and the refusal of its first folder read is on
    the tip row. ``scene.flow()`` gives no folders, so the stub refuses
    ``folder.list``, and ``ready`` waits only for the filters: a refusal
    landing later replaces what the test looks for there (#665 - the
    dimmed-key race)."""
    await ready(pilot, app)
    await settle(
        pilot, lambda: shown(app, "Notice") == "mailctl refused: no method"
    )


# ############################################################################
# R1: every place is named on every main screen
# ############################################################################


# ----------------------------------------------------------------------------
async def test_every_section_names_all_three_and_marks_its_own(scene):
    """R1, now the Go menu (#584): on every section it lists all three,
    each with its key, and marks the one shown. Break: list one section
    fewer, or mark none, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)

        for key, mode in (
            ("1", "mail"),
            ("2", "filters"),
            ("3", "account"),
        ):
            await go(pilot, app, key, mode)
            await pilot.press("alt+g")
            await settle(pilot, lambda: isinstance(app.screen, MenuScreen))
            await settle(pilot, lambda: app.screen.is_mounted)
            lines = [line for line in go_menu(app) if "Go to" in line]

            assert [line.split()[-1] for line in lines] == list(SECTIONS)
            assert [line for line in lines if "(x)" in line] == [
                line for line in lines if mode.capitalize() in line
            ]

            await pilot.press("escape")
            await settle(pilot, lambda: not isinstance(app.screen, MenuScreen))


# ----------------------------------------------------------------------------
def go_menu(app) -> list[str]:
    from mailctl_tui.frame import MenuList

    return str(app.screen.query_one(MenuList).render()).splitlines()


# ----------------------------------------------------------------------------
async def test_a_section_is_kept_as_it_was_left(scene):
    """R1. ``2`` from Mail shows Filters; ``1`` returns to Mail with the
    same message selected. Break: rebuild a section's screen on every
    switch and the selection is lost, so this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        await pilot.press("down")
        mail = app.screen

        await go(pilot, app, "2", "filters")

        assert isinstance(app.screen, FiltersScreen)

        await go(pilot, app, "1", "mail")

        assert app.screen is mail
        assert app.screen.query_one("#messages", DataTable).cursor_row == 1


# ----------------------------------------------------------------------------
async def test_the_bar_is_the_same_with_or_without_filter_sets(scene):
    """R1. Filter sets are a screen inside Filters, never a section."""
    found = []

    for declared in (True, False):
        scene.flow(capabilities={**CAPABILITIES, "rule_sets": declared})
        app = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            await ready(pilot, app)
            found.append(bar(app))

    assert found[0] == found[1]


# ############################################################################
# R2: everything offered is reachable from a list that names it
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_key_map_lists_the_screens_keys_and_the_global_ones(scene):
    """R2. ``?`` opens a panel listing the screen's keys and the global
    ones; ``?`` or Escape closes it. Break: build the map from the global
    keys alone and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await go(pilot, app, "2", "filters")
        filters = app.screen

        for close in ("question_mark", "escape"):
            await pilot.press("question_mark")
            await reach(pilot, app, KeyMapScreen)
            lines = shown(app, "#key-map").splitlines()

            for group in ("Move around", "This screen", "Go to", "App"):
                assert group in lines

            assert any("Ctrl+R" in line and "Reload" in line for line in lines)
            assert any("Esc" in line and "Back" in line for line in lines)
            assert any(
                line.split()[:1] == ["2"] and "Go to Filters" in line
                for line in lines
            )
            assert any("Ctrl+P" in line for line in lines)
            assert any(
                line.strip().startswith("q, Ctrl+Q, Ctrl+C") for line in lines
            )

            await pilot.press(close)
            await settle(pilot, lambda: app.screen is filters)


# ----------------------------------------------------------------------------
async def test_the_command_list_finds_by_the_users_words_or_the_cli(scene):
    """R2. ``Ctrl+P`` then "reload", or the CLI's "filter list", lists
    Reload with its key; choosing it reads the filters again."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await go(pilot, app, "2", "filters")

        assert await listed(pilot, app, "reload") == ["Reload"]

        await pilot.press("escape")
        await settle(pilot, lambda: isinstance(app.screen, FiltersScreen))

        assert await listed(pilot, app, "filter list") == ["Reload"]

        await pilot.press("enter")
        await settle(
            pilot, lambda: scene.seen()["methods"].count("filter.list") == 2
        )


# ----------------------------------------------------------------------------
async def test_a_section_is_reached_from_the_command_list(scene):
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)

        assert "Go to Account" in await listed(pilot, app, "account")

        await pilot.press("enter")
        await settle(pilot, lambda: isinstance(app.screen, AccountScreen))


# ----------------------------------------------------------------------------
def enter_words(app) -> str | None:
    active = app.active_bindings.get("enter")

    if active is None or not active.binding.show:
        return None

    return active.binding.description


# ----------------------------------------------------------------------------
async def test_enter_is_in_the_footer_where_it_acts(scene):
    """R2. In a search field Enter searches, on the list it opens, in the
    add form it shows what would change. Break: bind Enter on the widgets
    unshown and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)

        assert enter_words(app) == "Open"

        await pilot.press("slash")
        await settle(pilot, lambda: isinstance(app.focused, Input))

        assert enter_words(app) == "Search"

        await pilot.press("enter")
        await settle(pilot, lambda: bool(rows(app)))
        await pilot.press("enter")
        await opened(pilot, app)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)

        assert enter_words(app) == "Save filter..."


# ############################################################################
# R4: Escape is Back on every screen
# ############################################################################


# ----------------------------------------------------------------------------
async def test_escape_is_back_on_every_screen(scene):
    """R4. Break: label one screen's Escape otherwise and this goes red."""
    scene.flow()
    app = scene.app()
    labels = {}

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)

        for screen in app.screen_stack:
            labels[type(screen).__name__] = escape_label(screen)

        for key, mode in (
            ("2", "filters"),
            ("3", "account"),
        ):
            await go(pilot, app, key, mode)
            labels[type(app.screen).__name__] = escape_label(app.screen)

        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)
        labels["KeyMapScreen"] = escape_label(app.screen)

    names = (
        "MailScreen",
        "AddScreen",
        "PlanScreen",
        "FiltersScreen",
        "AccountScreen",
        "KeyMapScreen",
    )

    assert labels == dict.fromkeys(names, "Back")


# ----------------------------------------------------------------------------
def escape_label(screen) -> str:
    """What the footer names Escape on ``screen`` as it stands."""
    return screen.active_bindings["escape"].binding.description


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refused", [False, True])
async def test_escape_leaves_the_review_after_a_save(scene, refused):
    """R4. After a save, and after a refused save, Escape leaves the
    review as Enter does."""
    if refused:
        scene.flow(refuse="filter.add.execute", refusal_message="no")

    else:
        scene.flow()

    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")

        if refused:
            # Said in a popup first, which Escape closes (#584).
            await reach(pilot, app, ErrorScreen)
            await pilot.press("escape")

        await settle(
            pilot,
            lambda: app.screen.state in (PlanScreen.SAVED, PlanScreen.FAILED),
        )
        await pilot.press("escape")

        if refused:
            await reach(pilot, app, AddScreen)
            await name_it(pilot, app)

        else:
            await reach(pilot, app, MailScreen)

            assert app.current_mode == "mail"

    assert scene.params("plan.discard") == []


# ############################################################################
# R5: dimmed for a passing reason, hidden for capability
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_key_not_usable_now_is_dimmed_and_says_why(scene):
    """R5. Before a message is shown, ``a`` "Filter mail like this
    message" is in the footer dimmed, and pressing it says why; once one
    is shown it works. Break: hide it instead (``check_action`` returning
    False) and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await folders_refused(pilot, app)
        active = app.active_bindings["a"]

        assert active.binding.show and not active.enabled

        await pilot.press("a")
        await pilot.pause()

        assert shown(app, "Notice") == (
            "a Filter mail like this message: no message is shown; choose "
            "one in the list."
        )
        assert not isinstance(app.screen, AddScreen)

        await pilot.press("slash", "enter")
        await settle(pilot, lambda: bool(rows(app)))
        await opened(pilot, app)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)


# ############################################################################
# Quit, from every screen
# ############################################################################

QUIT_KEYS = ("q", "ctrl+q", "ctrl+c")


# ----------------------------------------------------------------------------
async def on_mail(pilot, app) -> None:
    await ready(pilot, app)


# ----------------------------------------------------------------------------
async def on_filters(pilot, app) -> None:
    await ready(pilot, app)
    await go(pilot, app, "2", "filters")


# ----------------------------------------------------------------------------
async def on_account(pilot, app) -> None:
    await ready(pilot, app)
    await go(pilot, app, "3", "account")


# ----------------------------------------------------------------------------
async def on_message(pilot, app) -> None:
    await open_message(pilot, app)


# ----------------------------------------------------------------------------
async def on_form(pilot, app) -> None:
    await open_form(pilot, app)
    app.screen.query_one("#mark_read", Checkbox).focus()
    await pilot.pause()


# ----------------------------------------------------------------------------
async def on_plan(pilot, app) -> None:
    await open_plan(pilot, app)


# ----------------------------------------------------------------------------
async def on_keys(pilot, app) -> None:
    await ready(pilot, app)
    await pilot.press("question_mark")
    await reach(pilot, app, KeyMapScreen)


PLACES = {
    "mail": on_mail,
    "filters": on_filters,
    "account": on_account,
    "message": on_message,
    "form": on_form,
    "plan": on_plan,
    "keys": on_keys,
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("place", "key"),
    [
        (place, key)
        for place in sorted(PLACES)
        for key in QUIT_KEYS
        if (place, key) != ("keys", "q")
    ],
)
async def test_the_quit_keys_quit_from_every_screen(scene, place, key):
    """``q`` outside a text field, ``Ctrl+Q`` and ``Ctrl+C`` end the app on
    every screen but the key map, whose own ``q`` closes it (#584).
    Break: bind ``q`` on one screen only, or make the control keys lose
    to a modal, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await PLACES[place](pilot, app)
        await pilot.press(key)
        await settle(pilot, lambda: app.return_code is not None)

    assert app.return_code == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["ctrl+q", "ctrl+c"])
async def test_the_control_keys_quit_from_the_command_list(scene, key):
    """Its search field has the focus, so ``q`` types; the control keys
    still quit."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandPalette)
        await pilot.press("q")
        await pilot.pause()

        assert app.return_code is None

        await pilot.press(key)
        await settle(pilot, lambda: app.return_code is not None)


# ----------------------------------------------------------------------------
async def test_q_and_the_numbers_type_in_a_text_field(scene):
    """In a field, ``q`` and ``2`` are text; Escape leaves the field and
    then they act. Break: make ``q`` a priority key and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await pilot.press("slash", "q", "2")
        await pilot.pause()

        assert app.screen.query(MatchValue).first().value == "q2"
        assert app.current_mode == "mail"

        await pilot.press("escape")
        await pilot.pause()

        assert isinstance(app.focused, DataTable)

        await go(pilot, app, "2", "filters")
        await pilot.press("q")
        await settle(pilot, lambda: app.return_code is not None)


# ############################################################################
# The header, the notice line, the status line
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("account", "named"),
    [
        (
            {"user": "ann@example.com", "host": "mail.example.com"},
            "ann@example.com",
        ),
        ({"user": "ann", "host": "mail.example.com"}, "ann@mail.example.com"),
        (None, "example"),
    ],
)
async def test_the_header_names_the_account_and_where_the_keys_are(
    scene, account, named
):
    """The account ``initialize`` names, never the provider's name; an
    older API that names none, the provider, as it sent it (#584). Break:
    name the provider where an account is sent and this goes red."""
    if account is None:
        scene.flow(provider="example", account=None)

    else:
        scene.flow(provider="example", account=account)

    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await settle(pilot, lambda: named in bar(app))

        # The bar names the account and how to open the menus.
        assert bar(app).rstrip().endswith(f"{named}  F10 menus")


# ----------------------------------------------------------------------------
async def test_the_status_line_names_what_the_old_name_left(scene):
    """``initialize``'s ``old_name``, an app's message, on every section's
    status line, and no provider word in it (#584)."""
    scene.flow(
        old_name={
            "settings": [
                {
                    "old": "MXROUTE_USER",
                    "new": "MAILCTL_USER",
                    "where": "environment",
                    "path": None,
                },
                {
                    "old": "MXROUTE_HOST",
                    "new": "MAILCTL_HOST",
                    "where": "environment",
                    "path": None,
                },
            ],
            "config_dir": {
                "old": "/home/u/.config/mxfilter",
                "new": "/home/u/.config/mailctl",
                "operation": "config migrate",
            },
        }
    )
    app = scene.app()
    words = (
        "Old name: MXROUTE_USER is no longer read; rename it to "
        "MAILCTL_USER (and 1 more). The old settings directory "
        "/home/u/.config/mxfilter is still there; mailctl config migrate "
        "moves it."
    )

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await settle(pilot, lambda: bool(app.message))

        for key, mode in (("1", "mail"), ("2", "filters"), ("3", "account")):
            await go(pilot, app, key, mode)

            assert shown(app, "#status") == words

    assert provider_words([words]) == []


# ----------------------------------------------------------------------------
async def test_no_notice_leaves_the_tip_on_the_notice_line(scene):
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await folders_refused(pilot, app)

        # Always there, it holds the tip while nothing needs saying; the
        # stub's folder list refused is a note, gone at the next key.
        app.screen.user_acted()
        await pilot.pause()

        assert shown(app, "Notice") == TIPS[0].text()


# ----------------------------------------------------------------------------
async def test_the_status_line_is_one_line_cut_short(scene):
    """At 80 columns a long status stays one line, ending in an ellipsis
    rather than wrapping."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await ready(pilot, app)
        app.screen.show_status("word " * 40)
        await pilot.pause()
        status = app.screen.query_one("#status")

        assert status.size.height == 1
        assert status.styles.text_wrap == "nowrap"
        assert status.styles.text_overflow == "ellipsis"


# ############################################################################
# Leaving a section stops what it waits on
# ############################################################################


# ----------------------------------------------------------------------------
async def test_leaving_mail_while_a_message_opens_stops_it(scene):
    """The request is cancelled, and its late answer opens nothing over
    another section; back on Mail the message is read afresh (#659 - the
    re-read taken for the late answer). Break: switch without ``leave``,
    or let a stopped read's answer through to the pane, and this goes
    red."""
    scene.flow(hold="mail.view", hold_deaf=True)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        mail = app.screen
        await pilot.press("enter")
        await settle(
            pilot,
            lambda: scene.seen().get("held") == "mail.view" and mail.opening,
        )
        late = mail.wait.call.future
        await go(pilot, app, "2", "filters")
        await settle(pilot, lambda: bool(scene.params("$/cancelRequest")))

        assert not late.done()

        scene.release()
        await settle(pilot, late.done)
        await settle(pilot, lambda: mail.read_worker.is_finished)
        await pilot.pause()

        assert late.result()["message"]["uid"] == 41
        assert isinstance(app.screen, FiltersScreen)
        assert not mail.message
        assert len(scene.params("mail.view")) == 1

        await go(pilot, app, "1", "mail")
        await settle(pilot, lambda: bool(mail.message))

        assert app.screen is mail
        assert len(scene.params("mail.view")) == 2


# ############################################################################
# R21: the keyboard alone
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_frame_and_todays_work_by_keyboard_alone(scene):
    """R21. Every section, the key map, the command list, and today's
    search, reading, and adding a filter, by keys alone; then quit."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await pilot.press("slash", *"github", "enter")
        await settle(pilot, lambda: bool(rows(app)))
        await pilot.press("enter")
        await opened(pilot, app)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        # The form starts on Name, which it needs before it saves (#584).
        await pilot.press(*"github", "ctrl+s")
        await reach(pilot, app, PlanScreen)
        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        for key, screen in (
            ("2", FiltersScreen),
            ("3", AccountScreen),
        ):
            await pilot.press(key)
            await settle(
                pilot, lambda screen=screen: isinstance(app.screen, screen)
            )

        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)
        await pilot.press("escape", "ctrl+p")
        await reach(pilot, app, CommandPalette)
        await pilot.press("escape")
        await settle(pilot, lambda: isinstance(app.screen, AccountScreen))
        await pilot.press("1")
        await opened(pilot, app)
        await pilot.press("q")
        await settle(pilot, lambda: app.return_code is not None)

    assert scene.params("filter.add.plan")[0]["name"] == "github"
    assert scene.params("filter.add.execute") == [{"plan_id": "p-1"}]


# ############################################################################
# R22: no provider word on the frame's screens
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_frames_screens_use_no_providers_words(scene):
    """R22, for the sections, the key map and the command list on every
    section. ``test_wording`` walks the first scope's screens."""
    scene.flow()
    app = scene.app()
    found = {}

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)

        for key, mode in (
            ("1", "mail"),
            ("2", "filters"),
            ("3", "account"),
        ):
            await go(pilot, app, key, mode)
            found[mode] = provider_words(words_on(app.screen))
            await pilot.press("question_mark")
            await reach(pilot, app, KeyMapScreen)
            found[f"{mode} keys"] = provider_words(words_on(app.screen))
            await pilot.press("escape")
            await pilot.pause(0.1)
            found[f"{mode} commands"] = provider_words(
                await listed(pilot, app)
            )
            await pilot.press("escape")
            await asyncio.sleep(0.1)

    assert found == {name: [] for name in found}
