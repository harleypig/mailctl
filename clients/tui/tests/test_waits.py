"""Waits, cancels, errors, alerts, the API stopping, and a first run,
against the stub API: the acceptance checks R14 to R16 and R18 of the
agreed design, for section 3.10 (#514).

Each wait is made real by the stub's ``hold``, which answers a cancel for
the held request as the API does: ``-32800``, nothing written, or, with
``cancel_answer`` set to ``result``, the result of a request that had
already written.
"""

import asyncio
import time

from conftest import (
    CAPABILITIES,
    FILTERS,
    LISTING,
    SIZE,
    awake,
    digest,
    find,
    reach,
    settle,
)
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import MailctlApp, PasswordScreen, StoppedScreen
from mailctl_tui.client import ApiError
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.wait import INDICATOR, Wait, stopped_words
from test_app import cells, to_filters
from test_delete import FOLDERS, idle, scenery
from test_flow import (
    error_popup,
    held_like,
    held_message,
    open_form,
    open_plan,
    ready,
    rows,
    shown,
)
from test_follow import shows
from test_menus import screen_text
from textual.containers import Vertical
from textual.widgets import Input, RichLog

ALERT = {
    "version": 2,
    "alert": {"channel": "mail", "kind": "alert", "text": "Quota at 95%"},
}


# ----------------------------------------------------------------------------
def request_id(scene, method: str) -> int:
    """The id the TUI gave the first ``method`` request: the client counts
    its requests from 1, and a notification takes none."""
    sent = [
        name for name in scene.seen()["methods"] if name != "$/cancelRequest"
    ]

    return sent.index(method) + 1


# ----------------------------------------------------------------------------
def cancel_ids(scene) -> list[int]:
    return [params.get("id") for params in scene.params("$/cancelRequest")]


# ----------------------------------------------------------------------------
def escape_does(app) -> str:
    return app.screen.active_bindings["escape"].binding.description


# ############################################################################
# R15: a request never takes the keyboard away
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_wait_moves_counts_seconds_and_escape_stops_it(scene):
    """R15 for ``mail.view``: within half a second the status line shows a
    moving indicator and what is being done, its seconds change each
    second, the footer names Escape "Stop", and Escape sends
    ``$/cancelRequest`` with the view's id and gives the list back at once.
    Break: show the wait as fixed text, or have Escape only drop the
    answer, and this goes red."""
    scene.flow(hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_message(pilot, app, scene)
        began = time.monotonic()
        await settle(
            pilot, lambda: "Opening the message" in shown(app, "#status")
        )

        assert time.monotonic() - began < 0.5
        first = shown(app, "#status")

        assert first[0] in INDICATOR
        assert first.endswith(" s  Esc stops it")
        assert escape_does(app) == "Stop"

        await pilot.pause(1.2)
        later = shown(app, "#status")

        assert later[0] != first[0] or later != first
        assert later.split(" ... ")[1] != first.split(" ... ")[1]

        searching = app.screen
        await pilot.press("escape")

        assert app.screen is searching
        assert not searching.opening
        assert escape_does(app) == "Back"

        await settle(pilot, lambda: bool(cancel_ids(scene)))
        await settle(
            pilot, lambda: shown(app, "Notice").startswith("Stopped;")
        )

        assert cancel_ids(scene) == [request_id(scene, "mail.view")]
        assert shown(app, "Notice") == "Stopped; nothing was changed."
        assert not getattr(app.screen, "message", None)


# ----------------------------------------------------------------------------
async def test_the_same_for_the_filter_like_a_message(scene):
    """R15 for ``like``: the wait shows on the status line and Escape stops
    it with ``like``'s id, leaving the message open. Break: drop the cancel
    and this goes red."""
    scene.flow(hold="mail.search", hold_with="like")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_like(pilot, app, scene)
        await settle(
            pilot, lambda: "Working out what to match" in shown(app, "#status")
        )

        assert shown(app, "#status")[0] in INDICATOR

        message = app.screen
        await pilot.press("escape")

        assert app.screen is message

        await settle(pilot, lambda: bool(cancel_ids(scene)))
        await settle(
            pilot, lambda: shown(app, "Notice").startswith("Stopped;")
        )

        methods = [
            m for m in scene.seen()["methods"] if m != "$/cancelRequest"
        ]
        like_id = len(methods)

        assert methods[-1] == "mail.search"
        assert cancel_ids(scene) == [like_id]
        assert not isinstance(app.screen, AddScreen)


# ----------------------------------------------------------------------------
async def test_q_quits_while_a_message_opens_and_quickly(scene):
    """R15's ``q``, and quitting not waiting out a request stuck on a
    server that never answers, a cancel and the input ending included: it
    took about seven seconds, a ``shutdown`` queued behind the request and
    then the wait for the process (#577). Break: send ``shutdown`` behind
    the held request again and this goes red on the time."""
    scene.flow(hold="mail.view", hold_deaf=True)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_message(pilot, app, scene)
        began = time.monotonic()
        await pilot.press("q")
        await settle(pilot, lambda: app.return_code is not None, tries=400)
        took = time.monotonic() - began

    assert app.return_code == 0
    assert took < 2.5, took


# ----------------------------------------------------------------------------
async def test_an_answer_that_comes_as_the_app_ends_is_no_ones(scene):
    """An app that ends other than by ``q`` cancels no worker first, so an
    answer can come once the screen's widgets are gone; it crashed the app
    with ``NoMatches`` (#584). Break: take the check that the app is
    running out of ``send_once`` and this goes red."""
    late: list[bool] = []

    class Ending(MailctlApp):
        async def _close_all(self) -> None:
            assert isinstance(self.screen, MailScreen)
            wait = self.screen.wait
            assert wait is not None and wait.call is not None
            await self.screen.query("*").remove()
            scene.release()
            await asyncio.wait({wait.call.future}, timeout=10)
            late.append(wait.call.future.done())
            await asyncio.sleep(0.05)
            await super()._close_all()

    scene.flow(hold="mail.view")
    app = scene.app(Ending)

    async with app.run_test(size=SIZE) as pilot:
        await held_message(pilot, app, scene)

    assert late == [True]


# ----------------------------------------------------------------------------
async def test_escape_on_a_held_search_cancels_before_the_next(scene):
    """R15: Escape on a held search, then Ctrl+R, and the stub's log has
    ``$/cancelRequest`` before the next request. Break: let the next
    search cancel the old one as it is replaced and this goes red."""
    scene.flow(hold="mail.search")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await find(pilot, app, "Lists")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await pilot.press("escape")
        await settle(pilot, lambda: bool(cancel_ids(scene)))
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: bool(rows(app)))

    methods = scene.seen()["methods"]
    cancel = methods.index("$/cancelRequest")

    assert methods.count("mail.search") == 2
    assert methods.index("mail.search") < cancel
    assert "mail.search" in methods[cancel + 1 :]
    assert cancel_ids(scene) == [request_id(scene, "mail.search")]


# ----------------------------------------------------------------------------
async def test_leaving_mail_while_it_searches_cancels_the_search(scene):
    """Leaving a screen cancels its reads, so the API's queue is not held
    by an answer nobody will see (section 3.10). Break: leave ``leave``
    to the message alone and this goes red."""
    scene.flow(hold="mail.search")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await find(pilot, app)
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await pilot.press("escape")  # out of the field: Stop, not Back
        await settle(pilot, lambda: bool(cancel_ids(scene)))
        # The end of the app cancels, again, one not yet answered.
        await settle(pilot, lambda: not app.client.outstanding)

    assert cancel_ids(scene) == [request_id(scene, "mail.search")]

    scene.flow(hold="mail.search")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        app.screen.query_one("#messages").focus()
        app.screen.search({})
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: bool(cancel_ids(scene)))
        await settle(pilot, lambda: not app.client.outstanding)

    assert cancel_ids(scene) == [request_id(scene, "mail.search")]


# ----------------------------------------------------------------------------
async def test_a_save_stopped_in_time_says_nothing_was_changed(scene):
    """R15: a cancel answered ``-32800`` reads "Stopped; nothing was
    changed", where the decision was asked. Break: word every stop alike
    and this, or the next, goes red."""
    scene.flow(hold="filter.add.execute")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")
        await settle(
            pilot, lambda: scene.seen().get("held") == "filter.add.execute"
        )
        await settle(pilot, lambda: "Saving" in shown(app, "#status"))
        await pilot.press("escape")
        await settle(pilot, lambda: "Stopped;" in shown(app, "#plan-status"))

        assert shown(app, "#plan-status") == (
            "Stopped; nothing was changed.  Enter goes back."
        )
        assert "Saved" not in shown(app, "#plan-status")

    assert cancel_ids(scene) == [request_id(scene, "filter.add.execute")]


# ----------------------------------------------------------------------------
async def test_a_save_stopped_too_late_says_it_finished(scene):
    """R15: a cancel answered with a result reads "It had already started
    writing" and shows the result; never "Stopped" for a request that
    ran."""
    scene.flow(hold="filter.add.execute", cancel_answer="result")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")
        await settle(
            pilot, lambda: scene.seen().get("held") == "filter.add.execute"
        )
        await pilot.press("escape")
        await settle(
            pilot, lambda: "already started" in shown(app, "#plan-status")
        )

        assert shown(app, "#plan-status").startswith(
            "It had already started writing, so it finished."
        )
        assert "Stopped" not in shown(app, "#plan-status")
        assert "/backups/managesieve-1.sieve" in shown(app, "#summary")


# ############################################################################
# R16: a refusal where the user is looking, cleared when it changes
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_refusal_on_the_form_clears_when_a_field_changes(scene):
    """R16: shown on the form that sent the request, short, the API's
    words in a popup over it (#584), and gone once any field changes.
    Break: leave it until the next request and this goes red."""
    scene.flow(refuse="filter.add.plan", refusal_message="no such folder")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_form(pilot, app)
        await pilot.press("ctrl+s")
        _heading, words = await error_popup(pilot, app)

        assert words[0] == "mailctl refused: no such folder"

        await pilot.press("escape")
        await reach(pilot, app, AddScreen)

        assert shown(app, "#add-status") == (
            "Not saved: mailctl refused. Ctrl+S tries again."
        )

        await pilot.press("x")
        await settle(
            pilot, lambda: shown(app, "#add-status") == "Not saved yet."
        )


# ############################################################################
# R18: server alerts
# ############################################################################


# ----------------------------------------------------------------------------
async def test_ten_alerts_show_one_notice_and_one_toast(scene):
    """R18: ten alerts at once show one status line counting the rest and
    at most one toast; Account lists all ten. Break: toast each, or keep
    only the last, and this goes red."""
    alerts = [
        {**ALERT, "alert": {**ALERT["alert"], "text": f"Alert {n}"}}
        for n in range(10)
    ]
    scene.write(capabilities={}, filters=FILTERS, alerts=alerts)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: len(app.alerts) == 10)
        await pilot.pause(0.2)

        assert app.message.endswith("and 9 more: 3 Account")
        assert shown(app, "#status") == app.message
        assert len(app._notifications) <= 1

        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        log = app.screen.query_one("#account-alerts", RichLog)
        await settle(pilot, lambda: len(log.lines) >= 10)
        listed = "\n".join(line.text for line in log.lines)

        for n in range(10):
            assert f"Alert {n}" in listed


# ############################################################################
# The password
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_refused_login_brings_the_prompt_back(scene):
    """A password the server refuses asks again, saying so, with the API's
    message, and the request goes on (section 3.10). Break: show the
    refusal on the status line instead and this goes red."""
    scene.write(
        capabilities={}, filters=FILTERS, password_sha256=digest("right")
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, PasswordScreen)
                and bool(app.screen.query("#refused"))
            ),
        )

        assert shown(app, "#refused") == (
            "The server refused that password.\nthe server refused the login"
        )

        await pilot.press(*"right", "enter")
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

    assert scene.seen()["password"] == "matched"


# ----------------------------------------------------------------------------
async def test_a_later_login_reads_again_what_a_refused_one_left(scene):
    """After a login, every section that showed a refusal reads again: the
    filters, declined at the start, are read once a search logs in.
    Break: forget the screens a refusal left and this goes red."""
    scene.flow(
        password_sha256=digest("right"),
        password_on=["filter.list", "mail.search"],
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: "No password" in app.filters_words)
        await reach(pilot, app, MailScreen)
        await find(pilot, app)
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"right", "enter")
        await settle(pilot, lambda: bool(rows(app)))
        await settle(pilot, lambda: app.filters is not None)
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

    assert scene.seen()["methods"].count("filter.list") == 2


# ----------------------------------------------------------------------------
async def test_the_password_prompt_fits_forty_columns(scene):
    """The prompt is as wide as the terminal allows, down to 40 columns
    (R19). Break: fix its width at 60 again and this goes red."""
    scene.write(capabilities={}, filters=FILTERS, password_sha256=digest("x"))
    app = scene.app()

    async with app.run_test(size=(40, 20)) as pilot:
        await reach(pilot, app, PasswordScreen)
        box = app.screen.query_one(Vertical)
        field = app.screen.query_one("#password", Input)

        assert box.outer_size.width <= 40
        assert field.region.right <= 40
        assert field.size.width >= 20


# ############################################################################
# mailctl stopped
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_api_stopping_shows_mailctl_stopped(scene):
    """The API ending shows one screen, its cause and the last of its
    stderr, offering Ctrl+R to start it again and q to quit, nothing else
    (section 3.10). Break: leave the section keys on, or restart nothing,
    and this goes red."""
    scene.flow(die_on="mail.search", die_said="Traceback: it broke")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await find(pilot, app)
        await awake(pilot, app, StoppedScreen)

        assert "exit 3" in shown(app, "#cause")
        assert "Traceback: it broke" in shown(app, "#stderr")

        stopped = app.screen

        for key in ("2", "question_mark", "ctrl+p"):
            await pilot.press(key)
            await pilot.pause(0.1)

            assert app.screen is stopped, key

        scene.flow()
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is not stopped)
        await settle(pilot, lambda: app.filters is not None)

        assert app.client.running
        assert app.stopped is None

        await pilot.press("q")
        await settle(pilot, lambda: app.return_code is not None)


# ############################################################################
# A first run, and empty states
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_first_run_opens_on_account_naming_the_settings(scene):
    """No settings: the app opens on Account saying which are missing and
    where to give them, and Mail says the same with its keys dimmed
    (section 3.10). Break: leave the refusal on Filters alone and this
    goes red."""
    scene.flow(
        refuse="filter.list",
        refusal_code="missing_settings",
        refusal_message="missing required setting(s): host, user",
        refusal_fields={
            "settings": ["host", "user"],
            "config": "/home/you/.config/mailctl/config.toml",
        },
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, AccountScreen)
        said = shown(app, "#account-who")

        assert said.startswith(
            "mailctl needs settings before it can connect. Missing: host, "
            "user. Give them in /home/you/.config/mailctl/config.toml"
        )

        await pilot.press("1")
        await reach(pilot, app, MailScreen)

        assert shown(app, "Notice") == said
        assert not app.screen.active_bindings["slash"].enabled


# ----------------------------------------------------------------------------
async def test_a_search_matching_nothing_names_the_next_step(scene):
    """Section 3.10's empty state for no matches. Break: word it as an
    empty folder and this goes red."""
    scene.flow(listing={**LISTING, "messages": [], "folder": "INBOX"})
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await find(pilot, app, sender="nobody")
        await settle(pilot, lambda: "matches" in shown(app, "#empty-words"))

        # In the list pane, where the messages would be (#636); not again
        # on the status line (#584).
        assert shown(app, "#empty-words") == (
            "Nothing in 'INBOX' matches this search."
        )
        assert shown(app, "#body") == ""
        assert shown(app, "#status") == ""


# ############################################################################
# At 60 columns, and what a stopped change came to (#591)
# ############################################################################

LONG = "INBOX.Customers.Northern Region.Invoices.Paid"
NARROW = (60, 20)
FAILED = "It failed before it stopped; something may have changed."


# ----------------------------------------------------------------------------
def test_a_write_refused_is_called_failed():
    """Item 99, any write. Break: call finished what was not cancelled."""
    refused = ApiError(-32000, "no", {"error": {"code": "refused"}})

    async def words(answer: object) -> str:
        # A wait is made with a loop running.
        wait = Wait("filter.add.execute", "Saving", write=True)

        return stopped_words(wait, answer)

    assert asyncio.run(words(refused)) == FAILED
    assert asyncio.run(words({})).endswith("so it finished.")


# ----------------------------------------------------------------------------
async def test_a_delete_refused_after_its_stop_is_not_finished(scene):
    """Item 99 on screen."""
    method = "mail.delete.execute"
    scenery(
        scene,
        hold=method,
        cancel_answer="result",
        refuse=method,
        refusal_message="the folder was renumbered",
    )
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await shows(pilot, app, 41)
        await pilot.press("delete")
        await settle(pilot, lambda: scene.seen().get("held") == method)
        await pilot.press("escape")
        await settle(pilot, lambda: shown(app, "Notice") == FAILED)

        assert len(FAILED) <= 58


# ----------------------------------------------------------------------------
def long_folder(scene, **changes) -> None:
    listing = {**LISTING, "folder": LONG}
    scene.flow(folders=FOLDERS, listing=listing, **changes)


# ----------------------------------------------------------------------------
async def test_a_long_folder_name_leaves_its_count_and_the_stop(scene):
    """Items 16, 109 and 110: the middle of the name is cut, never the
    message's place in the list, nor what Escape does. Break: cut the
    line's end."""
    long_folder(scene, hold="mail.view")
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")
        await settle(
            pilot, lambda: "Opening the message" in shown(app, "#status")
        )
        await pilot.pause()

        assert "s  Esc stops it" in screen_text(app)

        await pilot.press("escape")
        await settle(pilot, lambda: not shown(app, "#status"))
        await pilot.pause()
        line = screen_text(app).splitlines()[-1]

        assert "1 of 2" in line
        assert "INBOX." in line and "Paid" in line


# ----------------------------------------------------------------------------
async def test_the_wait_for_a_filter_like_a_message_is_whole(scene):
    """Items 142 and 143, and a dimmed key's answer meanwhile. Break: say
    more than fits, or the key's whole name where that loses the end."""
    scene.flow(hold="mail.search", hold_with="like")
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await held_like(pilot, app, scene)
        await settle(
            pilot, lambda: "Working out what to match" in screen_text(app)
        )

        assert "s  Esc stops it" in screen_text(app)

        await pilot.press("a")
        await pilot.pause()

        assert shown(app, "Notice") == "a: waiting for mailctl; Esc stops it."

        await pilot.press("delete")
        await pilot.pause()

        assert shown(app, "Notice") == (
            "Delete: waiting for mailctl; Esc stops it."
        )


# ----------------------------------------------------------------------------
async def test_a_dimmed_key_keeps_its_remedy_at_60_columns(scene):
    """Items 45 and 111, from the tree. Break: name only one of the things
    these keys do, or run past the row."""
    scenery(scene, capabilities={**CAPABILITIES, "mark": True})
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await shows(pilot, app, 41)
        app.screen.query_one("#tree").focus()

        for key in ("U", "f", "delete"):
            await pilot.press(key)
            await pilot.pause()
            words = shown(app, "Notice")

            assert words.endswith(
                ": it acts on a message; Tab goes to the list."
            )
            assert words in screen_text(app)

        for action in ("move_message", "move_listed", "delete_listed"):
            assert "delete" not in app.screen.why(action)


# ----------------------------------------------------------------------------
async def test_an_empty_search_does_not_ask_for_a_folder(scene):
    """Item 14. Break: give an empty folder's reason."""
    scenery(scene, gone=[41, 40, 39, 38])
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await shows(pilot, app, 41)
        await find(pilot, app, "Lists", "x")
        await settle(pilot, lambda: "matches this search" in screen_text(app))
        await idle(pilot, app)
        await pilot.press("delete")
        await settle(
            pilot,
            lambda: (
                shown(app, "Notice")
                == "Delete: nothing matches this search; Esc leaves it."
            ),
        )
