"""Searching, reading a message, and adding a filter like it, against the
stub API: plan, decide, execute, and a cancel that discards.

Each test drives the real app with Pilot over the stub as a child
process, and checks both what the screen shows and what the stub was
sent, since "re-derives nothing" is a claim about both: what is shown is
the document's, and what is sent back is what the API handed over.
"""

import asyncio
import copy
import re
from datetime import datetime

import pytest
from conftest import (
    CAPABILITIES,
    EVENTS,
    LIKE,
    LISTING,
    PLAN,
    RESULT,
    SIZE,
    find,
    name_it,
    opened,
    reach,
    settle,
)
from mailctl_tui import render
from mailctl_tui.matches import MatchRow, RadioChoice
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import (
    AddScreen,
    MailScreen,
    PlanScreen,
)
from rich.text import Text
from textual.widgets import Checkbox, DataTable, Input, RichLog, Select, Static

ALERT = {
    "version": 2,
    "alert": {"channel": "mail", "kind": "alert", "text": "Quota at 95%"},
}


# ----------------------------------------------------------------------------
def shown(app, selector: str) -> str:
    """A Static's characters, as drawn: markup read as markup would be
    missing from them."""
    return str(app.screen.query_one(selector, Static).render())


# ----------------------------------------------------------------------------
async def error_popup(pilot, app) -> tuple[str, list[str]]:
    """The error popup, once it is up: its heading and each line of its
    words, as it wraps, joined (#584)."""
    await reach(pilot, app, ErrorScreen)
    await pilot.pause(0.1)
    box = app.screen.query_one("Vertical")

    return str(box.border_title), [
        " ".join(str(widget.render()).split())
        for widget in app.screen.query(Static)
        if widget.id
    ]


# ----------------------------------------------------------------------------
def rows(app, screen=None) -> list[list[str]]:
    table = (screen or app.screen).query_one("#messages", DataTable)
    found = [table.get_row_at(row) for row in range(table.row_count)]

    for row in found:
        for cell in row:
            assert isinstance(cell, Text) and not cell.spans, repr(cell)

    return [[cell.plain for cell in row] for row in found]


# ----------------------------------------------------------------------------
def steps(app) -> list[str]:
    return shown(app, "#steps").splitlines()


# ----------------------------------------------------------------------------
def table_columns(app) -> list:
    return list(app.screen.query_one("#messages", DataTable).columns.values())


# ----------------------------------------------------------------------------
async def ready(pilot, app) -> None:
    """The app has started on Mail and read the filters."""
    await settle(pilot, lambda: app.filters is not None)
    await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def search(pilot, app, folder: str = "Lists", sender: str = "") -> None:
    """Search from the form, and let the app work until that search's own
    messages are listed. Mail lists a folder by itself as it starts, so
    rows alone may be that listing's, about to be replaced (#641). The
    first message is read by itself, and a refusal of that opens a popup
    over Mail, so its rows are asked of it."""
    await ready(pilot, app)
    mail = app.screen
    form = await find(pilot, app, folder, sender)
    # The very object the form sent, so an equal search does not pass.
    await settle(
        pilot,
        lambda: (
            mail.searched is form.asked
            and not mail.listing_doing
            and bool(rows(app, mail))
        ),
    )


# ----------------------------------------------------------------------------
async def open_message(pilot, app) -> None:
    await search(pilot, app)
    await pilot.press("enter")
    await opened(pilot, app)


# ----------------------------------------------------------------------------
async def open_form(pilot, app) -> None:
    await open_message(pilot, app)
    await pilot.press("a")
    await reach(pilot, app, AddScreen)
    await name_it(pilot, app)


# ----------------------------------------------------------------------------
async def open_plan(pilot, app) -> None:
    await open_form(pilot, app)
    app.screen.query_one("#move_to", Input).value = "GitHub"
    app.screen.query_one("#mark_read", Checkbox).value = True
    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)


# ----------------------------------------------------------------------------
def footer_keys(app) -> set[str]:
    return {
        key
        for key, active in app.active_bindings.items()
        if active.enabled and active.binding.show
    }


# ############################################################################
# Searching and reading
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_search_sends_what_was_typed_and_shows_the_document(scene):
    """The folder named is the one the API searched, spelt as it spells
    it; each row its state in one letter, the date, the sender's name and
    the subject, and no UID (#584). The status line's start names it and
    the place in the list, and nothing repeats the count (#584). Break:
    word it from the typed folder, or show the UID, and this goes red."""
    scene.flow()
    app = scene.app()
    now = datetime.now()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app, folder="Lists", sender="github")

        assert rows(app) == [
            [
                "u",
                render.short_date("2026-10-29T08:15:02", now),
                "GitHub",
                "[repo] New issue",
            ],
            [
                "rf",
                render.short_date("2026-10-28T19:01:44", now),
                "Boss",
                "Lunch",
            ],
        ]
        assert [str(column.label) for column in table_columns(app)] == [
            "  ",
            "Date",
            "From",
            "Subject",
        ]
        assert shown(app, "#place") == "INBOX.Lists  1 of 2"
        assert shown(app, "#status") == "Search; Esc leaves it."

    assert scene.params("mail.search") == [
        {
            "folder": "Lists",
            "filter": {
                "version": 1,
                "criteria": {
                    "match": "all",
                    "compare": "contains",
                    "terms": [{"header": "From", "value": "github"}],
                },
            },
        }
    ]


# ----------------------------------------------------------------------------
async def test_an_empty_search_leaves_the_folder_to_the_api(scene):
    """An empty folder is said in the pane, where the messages would be,
    and not again on the status line (#584)."""
    scene.flow(listing={**LISTING, "messages": [], "folder": "INBOX"})
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        await find(pilot, app)
        await settle(pilot, lambda: "empty" in shown(app, "#empty-words"))

        assert shown(app, "#empty-words") == (
            "'INBOX' is empty. Choose another folder in the tree."
        )
        assert shown(app, "#status") == ""

    assert scene.params("mail.search") == [{}]


# ----------------------------------------------------------------------------
async def test_a_message_is_read_pinned_to_the_listing(scene):
    """The UID is read in the folder and under the UIDVALIDITY the
    listing reported, never the folder as typed. Break: send the typed
    folder, or drop the pin, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_message(pilot, app)

    assert scene.params("mail.view") == [
        {"uid": 41, "folder": "INBOX.Lists", "uidvalidity": 1700}
    ]


# ----------------------------------------------------------------------------
async def test_keys_while_the_message_is_read_still_work(scene):
    """The read of the message the pane follows holds nothing up: while it
    is on its way the pane says so, Enter goes into the pane and asks for
    nothing more, and Escape stops the read, the pane saying so; back in
    the list, Enter reads it again (#401, #514, #584). Break: dim the
    list's keys during the read, as for a message Enter opened, or leave
    the pane blank while it waits, and this goes red."""
    scene.flow(hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        mail = app.screen
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")

        assert shown(app, "#body") == "Opening the message ..."
        assert "enter" in footer_keys(app)

        await pilot.press("enter")
        await settle(pilot, lambda: mail.pane_with_focus() == "reader-pane")
        await pilot.pause(0.3)

        assert len(scene.params("mail.view")) == 1

        await pilot.press("escape")
        await settle(pilot, lambda: "not read" in shown(app, "#body"))

        assert shown(app, "#body") == (
            "This message was not read. Enter reads it."
        )

        await pilot.press("escape")
        await settle(pilot, lambda: mail.pane_with_focus() == "list-pane")
        await pilot.press("enter")
        await opened(pilot, app)

        assert mail.pane_with_focus() == "reader-pane"
        assert "First line" in shown(app, "#body")

    assert (
        scene.params("mail.view")
        == [{"uid": 41, "folder": "INBOX.Lists", "uidvalidity": 1700}] * 2
    )
    assert len(scene.params("mail.search")) == 1


# ----------------------------------------------------------------------------
async def test_a_refused_message_says_so_and_gives_the_keys_back(scene):
    """A refused ``mail.view`` is worded in the pane, where the message
    would be, and the list works on: it moves, the pane following, and
    Enter reads the message again (#401, #584). No popup: the pane says
    it, and nothing waits on the user. Break: word it on the status line
    alone, or leave the keys dimmed, and this goes red."""
    scene.flow(refuse="mail.view", refusal_message="no such message")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        mail = app.screen
        await settle(pilot, lambda: "no such message" in shown(app, "#body"))

        assert shown(app, "#body") == (
            "mailctl refused: no such message\n\n"
            "Enter reads it again; the list works as before."
        )
        assert shown(app, "#status") == ""
        assert not isinstance(app.screen, ErrorScreen)
        assert {"enter", "slash", "ctrl+r"} <= footer_keys(app)
        assert "a" not in footer_keys(app)

        await pilot.press("down")
        await settle(pilot, lambda: len(scene.params("mail.view")) == 2)
        await settle(pilot, lambda: "no such message" in shown(app, "#body"))

        assert mail.query_one("#messages", DataTable).cursor_row == 1

        await pilot.press("enter")
        await settle(pilot, lambda: len(scene.params("mail.view")) == 3)

        assert mail.pane_with_focus() == "reader-pane"
        assert scene.params("mail.view")[-1]["uid"] == 40

        await pilot.press("slash")
        await settle(pilot, lambda: isinstance(app.focused, Input))


# ----------------------------------------------------------------------------
async def test_a_message_body_keeps_its_lines_and_loses_its_controls(scene):
    """Markup in the text is characters; an escape sequence is shown as
    its escape; lines and tabs stay. Break: hand the body over as a str
    (markup) or drop ``block`` and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_message(pilot, app)

        assert shown(app, "#body") == (
            "First line\nSecond [bold]line[/]\\x1b[2J\n\tindented"
        )
        # The headers the preferences name, To, Cc, From, Subject and Date
        # by default, the ones it lacks left out; the mailing list it came
        # through; then its attachments and a blank line before the body
        # (#584).
        assert shown(app, "#headers").splitlines() == [
            "From:    GitHub <noreply@github.com>",
            "Subject: [repo] New issue",
            "List:    repo.github.com",
            "Attached: 'log.txt' (12 bytes)",
        ]
        assert shown(app, "#place") == "INBOX.Lists  1 of 2"


# ----------------------------------------------------------------------------
async def test_an_alert_over_another_screen_is_shown(scene):
    """An alert arriving during a search reaches the status line over the
    search, a toast, and the alert panel on Filters. Break: drop the toast
    and this goes red."""
    scene.flow(alerts=[ALERT], alerts_on="mail.search")
    app = scene.app()
    words = "Alert from the mail server: Quota at 95%"

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)

        assert app.message == words
        assert [str(n.message) for n in app._notifications] == [words]

        await pilot.press("2")
        await settle(pilot, lambda: app.current_mode == "filters")
        await pilot.pause()
        log = app.screen.query_one("#alerts", RichLog)

        assert [line.text for line in log.lines] == [words]


# ############################################################################
# Adding a filter like a message
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_form_is_filled_in_from_what_the_api_derived(scene):
    """The like request names the message as listed; the form shows what
    came back, a row a term, and carries what no row can hold. Break:
    fill the form from the message's own headers and this goes red."""
    scene.flow(
        like={
            **LIKE,
            "criteria": {**LIKE["criteria"], "unread": True},
        }
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_form(pilot, app)
        form = app.screen

        assert [
            (row.chosen()[1], row.text())
            for row in form.query(MatchRow).results(MatchRow)
        ] == [
            ("List-Id", "repo.github.com"),
            ("X-GitHub-Reason", "subscribed"),
        ]
        assert form.query_one("#match", RadioChoice).value == "any"
        assert shown(app, "#carried") == "unread: 'True'"

    assert scene.params("mail.search")[-1] == {
        "folder": "INBOX.Lists",
        "like": {"uid": 41, "uidvalidity": 1700},
        "build_filter": True,
    }


# ----------------------------------------------------------------------------
async def test_keys_while_the_like_request_waits_reach_nothing(scene):
    """A key other than Escape pressed while ``like`` is on its way sends
    no second request and leaves the message screen where it is, and the
    form still opens once the answer comes (#381). Break: let the message
    screen's keys run during the wait and a second ``a`` asks again, and
    this goes red."""
    scene.flow(hold="mail.search", hold_with="like")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_message(pilot, app)
        message = app.screen
        await pilot.press("a")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")

        await pilot.press("a", "slash", "r")
        await pilot.pause(0.3)

        assert app.screen is message
        # Enter on the list is refused while the view waits
        # (``on_data_table_row_selected``); every key here is, but the
        # two that only change the view.
        assert footer_keys(app) - {"enter"} == {"escape", "t", "v"}

        scene.release()
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)
        await pilot.pause(0.3)
        assert isinstance(app.screen, AddScreen)

    assert [p for p in scene.params("mail.search") if "like" in p] == [
        {
            "folder": "INBOX.Lists",
            "like": {"uid": 41, "uidvalidity": 1700},
            "build_filter": True,
        }
    ]


# ############################################################################
# Escape and quit while a request waits (#502)
# ############################################################################


# ----------------------------------------------------------------------------
async def held_message(pilot, app, scene) -> None:
    """The search screen, ``mail.view`` held unanswered."""
    await search(pilot, app)
    await pilot.press("enter")
    await settle(pilot, lambda: scene.seen().get("held") == "mail.view")


# ----------------------------------------------------------------------------
async def held_like(pilot, app, scene) -> None:
    """The message screen, ``like`` held unanswered."""
    await open_message(pilot, app)
    await pilot.press("a")
    await settle(pilot, lambda: scene.seen().get("held") == "mail.search")


# ----------------------------------------------------------------------------
def cancelled(scene) -> list[dict]:
    return scene.params("$/cancelRequest")


# ----------------------------------------------------------------------------
async def test_escape_while_a_message_opens_stops_waiting(scene):
    """Escape while ``mail.view`` is held gives the search screen back:
    the request is cancelled, and its late answer opens nothing. The
    status line says what is being waited on. Break: gate Back through
    the wait again and Escape does nothing, so this goes red."""
    scene.flow(hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_message(pilot, app, scene)
        searching = app.screen

        await settle(
            pilot, lambda: "Opening the message" in shown(app, "#status")
        )

        assert shown(app, "#status").endswith("Esc stops it")

        await pilot.press("escape")
        await settle(pilot, lambda: not searching.opening)

        assert app.screen is searching

        await settle(pilot, lambda: bool(cancelled(scene)))
        await settle(
            pilot, lambda: shown(app, "Notice").startswith("Stopped;")
        )
        await pilot.pause(0.3)

        assert shown(app, "Notice") == "Stopped; nothing was changed."

        assert app.screen is searching
        assert not getattr(app.screen, "message", None)

        await pilot.press("2")
        await settle(pilot, lambda: app.screen is not searching)

    assert len(scene.params("mail.view")) == 1
    assert [type(p.get("id")) for p in cancelled(scene)] == [int]


# ----------------------------------------------------------------------------
async def test_escape_while_the_like_request_waits_stops_waiting(scene):
    """Escape while ``like`` is held gives the message screen back: the
    request is cancelled, and its late answer opens no form. Break: gate
    Back through the wait again and this goes red."""
    scene.flow(hold="mail.search", hold_with="like")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_like(pilot, app, scene)
        message = app.screen

        await settle(
            pilot, lambda: "Working out what to match" in shown(app, "#status")
        )

        await pilot.press("escape")
        await settle(pilot, lambda: message.wait is None)

        assert app.screen is message
        assert shown(app, "#place") == "INBOX.Lists  1 of 2"

        await settle(pilot, lambda: bool(cancelled(scene)))
        await settle(
            pilot, lambda: shown(app, "Notice").startswith("Stopped;")
        )
        await pilot.pause(0.3)

        assert app.screen is message

        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)
        # The end of the app cancels, again, one not yet answered.
        await settle(pilot, lambda: not app.client.outstanding)

    assert [type(p.get("id")) for p in cancelled(scene)] == [int]


# ----------------------------------------------------------------------------
async def test_ctrl_q_quits_while_an_answer_never_comes(scene):
    """``mail.view`` held and never released: Ctrl+Q still ends the app.
    Break: gate the app-wide quit to the filter list, as ``q`` is, and
    this goes red."""
    scene.flow(hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_message(pilot, app, scene)
        await pilot.press("ctrl+q")
        await settle(pilot, lambda: app.return_code is not None, tries=400)


# ----------------------------------------------------------------------------
async def test_the_quit_keys_work_while_either_request_waits(scene):
    """Ctrl+Q and Ctrl+C quit with ``mail.view`` or ``like`` held. The
    answer is let go just after the key is pressed, so quitting need not
    wait out the API, and a key that did nothing lets the next screen open
    instead and the app never ends. The release is timed on the loop, as
    the press returns only once quitting has. Break: bind Ctrl+C to
    anything but quitting, or gate either key, and this goes red."""
    for hold, hold_with, reach_hold in (
        ("mail.view", None, held_message),
        ("mail.search", "like", held_like),
    ):
        for key in ("ctrl+q", "ctrl+c"):
            if hold_with is None:
                scene.flow(hold=hold)

            else:
                scene.flow(hold=hold, hold_with=hold_with)

            app = scene.app()

            async with app.run_test(size=SIZE) as pilot:
                await reach_hold(pilot, app, scene)
                asyncio.get_running_loop().call_later(0.3, scene.release)
                await pilot.press(key)
                await settle(
                    pilot, lambda app=app: app.return_code is not None
                )

            assert app.return_code == 0, (hold, key)


# ----------------------------------------------------------------------------
async def test_an_api_without_like_opens_an_empty_form_and_says_so(scene):
    """Nothing is derived here in the API's place. Break: fill the form
    from the viewed message's headers and this goes red."""
    scene.flow(like=None)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_form(pilot, app)
        form = app.screen

        assert all(
            not row.text() and row.chosen() == ("none", "")
            for row in form.query(MatchRow).results(MatchRow)
        )
        assert "cannot fill a filter in from a message yet" in shown(
            app, ".note"
        )


# ----------------------------------------------------------------------------
async def test_any_other_invalid_parameter_is_shown_as_the_api_said(scene):
    """A -32602 from a current API is a refusal of what was sent, shown in
    its own words in a popup over the message, never an empty form passed
    off as "not yet" (#584). Break: take every -32602 for an older API
    and this goes red."""
    scene.flow(like_refusal="'uid' must be at least 1")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_message(pilot, app)
        await pilot.press("a")

        assert await error_popup(pilot, app) == (
            "Filter mail like this message",
            ["mailctl refused: 'uid' must be at least 1", "a tries again."],
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert shown(app, "Notice") == (
            "Couldn't fill in a filter: mailctl refused. a tries again."
        )
        assert not any(
            isinstance(each, AddScreen) for each in app.screen_stack
        )


# ----------------------------------------------------------------------------
async def test_an_unknown_parameter_other_than_like_is_a_refusal(scene):
    """Only an unknown ``like`` or ``build_filter`` means an older API.
    Break: test the message's prefix alone and this goes red."""
    scene.flow(like_refusal="unknown parameter(s) colour")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_message(pilot, app)
        await pilot.press("a")
        _heading, words = await error_popup(pilot, app)

        assert words[0] == "mailctl refused: unknown parameter(s) colour"


# ----------------------------------------------------------------------------
async def test_plan_decide_execute(scene):
    """The plan is asked about in words, the Sieve change behind ``v``;
    a plan whose filter never runs is not saved by Enter alone; saving
    sends the plan's id and nothing else; the result names the mail
    server, the local backup, and that delivered mail is untouched; the
    notice line keeps it; the filters are read again; Escape is Done,
    back on Mail on the same message (#584 D6). Break: let Enter save a
    plan with a ! line, or go to Filters when done, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        mail = app.mail_screen()
        uid = mail.message.get("uid")

        assert shown(app, "#plan-title") == (
            "Save this filter on the mail server?"
        )
        assert shown(app, "#summary").splitlines() == [
            "Name    github",
            "When    List-Id contains 'repo.github.com' OR "
            "X-GitHub-Reason contains 'subscribed'",
            "Then    move it to 'INBOX.GitHub', then mark it read",
            "        'GitHub' is the folder 'INBOX.GitHub'.",
            "        The folder 'INBOX.GitHub' will be created and shown "
            "in webmail.",
            "Runs    in 'managesieve', the filter set the server runs",
        ]
        assert shown(app, "#warnings").splitlines() == [
            "! 'github' never runs -- 'all-lists' carries stop",
        ]
        assert "rule:[" not in words_shown(app)
        assert not app.screen.query_one("#diff").display

        await pilot.press("v")
        await pilot.pause()

        assert app.screen.query_one("#diff").display
        assert shown(app, "#diff") == (
            "+# rule:[github]\n+if header :contains ...\\x1b[31m"
        )

        await pilot.press("v", "enter")
        await pilot.pause()

        assert not app.screen.query_one("#diff").display
        assert app.screen.state == PlanScreen.WAITING
        assert "filter.add.execute" not in scene.seen()["methods"]

        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)

        assert shown(app, "#plan-title") == "Saved on the mail server"
        assert shown(app, "#summary").splitlines() == [
            "Saved. Filter 'github' is on the mail server "
            "(mail.example.com), in 'managesieve'.",
            "It is in the filter set the server runs, so from now on each "
            "new message that matches is dealt with as it arrives: move it "
            "to 'INBOX.GitHub', then mark it read.",
            "",
            "A local backup of the filters as they were, kept by mailctl, "
            "not on the server: /backups/managesieve-1.sieve",
            "",
            "Mail already in the mailbox has not been touched.",
        ]
        assert steps(app) == [
            "  Backed up the current filter set to "
            "/backups/managesieve-1.sieve",
            "  Created folder 'INBOX.GitHub'; webmail shows it",
            "  Saved filter set 'managesieve'; it was not activated",
        ]
        assert re.fullmatch(
            r"\d\d:\d\d Saved on the mail server: filter 'github'\.",
            app.notice,
        )
        await settle(
            pilot, lambda: scene.seen()["methods"].count("filter.list") == 2
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert app.current_mode == "mail"
        assert app.screen.message.get("uid") == uid
        assert "Saved on the mail server" in app.notice

    assert scene.params("filter.add.plan") == [
        {
            "filter": {
                "version": 1,
                "criteria": {
                    "match": "any",
                    "compare": "contains",
                    "terms": [
                        {"header": "List-Id", "value": "repo.github.com"},
                        {"header": "X-GitHub-Reason", "value": "subscribed"},
                    ],
                },
            },
            "actions": {"move_to": "GitHub", "mark_read": True},
            "name": "github",
        }
    ]
    assert scene.params("filter.add.execute") == [{"plan_id": "p-1"}]
    assert scene.params("plan.discard") == []


# ----------------------------------------------------------------------------
def words_shown(app) -> str:
    """Every Static's characters on the screen shown, hidden ones too."""
    return "\n".join(
        str(widget.render())
        for widget in app.screen.query(Static)
        if widget.display
    )


# ----------------------------------------------------------------------------
async def test_enter_saves_a_plan_with_nothing_to_check(scene):
    """A plan whose filter runs and whose folder is there saves on Enter,
    as its prompt says. Break: never let Enter save and this goes red."""
    plan = copy.deepcopy(PLAN)
    plan["plan"]["placement"] = {"dead_on_arrival": [], "starves": []}
    scene.flow(plan=plan)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)

        assert shown(app, "#plan-status").startswith(
            "Enter or y saves on the server."
        )

        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)

    assert scene.params("filter.add.execute") == [{"plan_id": "p-1"}]


# ----------------------------------------------------------------------------
async def test_a_filter_saved_where_the_server_does_not_run_it_says_so(
    scene,
):
    """Saved into a set the server does not run: the title says not
    running, and the text names the set the server runs. Break: say only
    Saved and this goes red."""
    plan = copy.deepcopy(PLAN)
    plan["plan"] |= {"filterset": "work", "active": "roundcube"}
    plan["plan"]["activate"] = False
    result = copy.deepcopy(RESULT)
    result["result"] |= {"filterset": "work", "activated": False}
    scene.flow(plan=plan, result=result)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)

        assert '! Filter set "work" is not the active one' in shown(
            app, "#warnings"
        )

        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)

        assert shown(app, "#plan-title") == (
            "Saved on the mail server, not running"
        )
        assert (
            "The server runs 'roundcube', not 'work', so this filter sorts "
            "no new mail until 'work' is made the running set."
        ) in shown(app, "#summary")


# ----------------------------------------------------------------------------
async def test_cancelling_the_plan_discards_it(scene):
    """Escape on the plan sends ``plan.discard`` with its id and goes back
    to the form. Break: dismiss without discarding and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)

    assert scene.params("plan.discard") == [{"plan_id": "p-1"}]
    assert scene.params("filter.add.execute") == []


# ----------------------------------------------------------------------------
async def test_a_plan_that_changes_nothing_offers_no_save(scene):
    plan = copy.deepcopy(PLAN)
    plan["plan"] |= {"changes": False, "diff": None}
    scene.flow(plan=plan)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)

        assert shown(app, "#plan-title") == "Nothing to save"
        assert "The server already has this filter." in shown(
            app, "#plan-note"
        )
        assert "y" not in footer_keys(app)

        await pilot.press("y")
        await pilot.pause()

        assert isinstance(app.screen, PlanScreen)

    assert scene.params("filter.add.execute") == []


# ----------------------------------------------------------------------------
async def test_a_refused_plan_is_worded_as_the_api_sent_it(scene):
    """In a popup, whole; the form's own row keeps it short, until a field
    changes (R16, #584)."""
    scene.flow(
        refuse="filter.add.plan",
        refusal_message="a filter named 'github' already exists",
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_form(pilot, app)
        await pilot.press("ctrl+s")

        assert await error_popup(pilot, app) == (
            "Save filter",
            [
                "mailctl refused: a filter named 'github' already exists",
                "Ctrl+S tries again.",
            ],
        )

        await pilot.press("escape")
        await reach(pilot, app, AddScreen)

        assert shown(app, "#add-status") == (
            "Not saved: mailctl refused. Ctrl+S tries again."
        )
        assert shown(app, "#status") == ""


# ----------------------------------------------------------------------------
async def test_a_failed_save_says_so_and_goes_back(scene):
    scene.flow(
        refuse="filter.add.execute", refusal_message="the filter set changed"
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")

        assert await error_popup(pilot, app) == (
            "Save on the server",
            [
                "mailctl refused: the filter set changed",
                "Close this, then Enter goes back to the form.",
            ],
        )

        await pilot.press("escape")
        await reach(pilot, app, PlanScreen)

        # Short under the popup, not mailctl's words again (#584).
        assert shown(app, "#plan-status") == (
            "Not saved.  Enter goes back to the form."
        )
        assert shown(app, "Notice") == (
            "Can't save 'github': mailctl refused."
        )

        await pilot.press("enter")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)


# ############################################################################
# Only what the capabilities allow
# ############################################################################

OPTIONS = (
    "#move_to",
    "#create_folder",
    "#subscribe",
    "#mark_read",
    "#keep",
    "#discard",
    "#no_stop",
    "#where",
    "#anchor",
)


# ----------------------------------------------------------------------------
async def test_the_form_offers_only_what_the_provider_declares(scene):
    """Under a provider declaring nothing, no gated option is on the form;
    under one declaring all, each is. Break: compose an option without
    asking ``offers`` and the first half goes red."""
    for capabilities, expected in (({}, set()), (CAPABILITIES, set(OPTIONS))):
        scene.flow(capabilities=capabilities)
        app = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            await open_form(pilot, app)
            present = {
                option for option in OPTIONS if app.screen.query(option)
            }

            assert present == expected, capabilities


# ----------------------------------------------------------------------------
async def test_each_option_follows_its_own_capability(scene):
    """One capability withheld at a time removes exactly its options."""
    withheld = {
        "ordering": {"#where", "#anchor"},
        "stop": {"#no_stop"},
        "folder_visibility": {"#subscribe"},
    }

    for name, gone in withheld.items():
        scene.flow(capabilities={**CAPABILITIES, name: False})
        app = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            await open_form(pilot, app)
            present = {
                option for option in OPTIONS if app.screen.query(option)
            }

            assert present == set(OPTIONS) - gone, name

    for action, gone in (
        ("fileinto", {"#move_to", "#create_folder", "#subscribe"}),
        ("flag", {"#mark_read"}),
        ("keep", {"#keep"}),
        ("discard", {"#discard"}),
    ):
        actions = [a for a in CAPABILITIES["actions"] if a != action]
        scene.flow(capabilities={**CAPABILITIES, "actions": actions})
        app = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            await open_form(pilot, app)
            present = {
                option for option in OPTIONS if app.screen.query(option)
            }

            assert present == set(OPTIONS) - gone, action


# ----------------------------------------------------------------------------
async def test_webmail_visibility_is_sent_only_beside_creating(scene):
    """The API refuses ``subscribe`` without ``create_folder``, so it is not
    sent alone. Break: send it whatever ``create_folder`` says and this
    goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_form(pilot, app)
        app.screen.query_one("#subscribe", Checkbox).value = False
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

    sent = scene.params("filter.add.plan")[0]

    assert "subscribe" not in sent
    assert "create_folder" not in sent


# ----------------------------------------------------------------------------
async def test_options_given_are_sent_and_defaults_left_to_the_api(scene):
    """Placement, stop, and folder creation reach the API by the names it
    takes; what the user left alone is not sent at all."""
    scene.flow(events=EVENTS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_form(pilot, app)
        form = app.screen
        form.query_one("#name", Input).value = "github"
        form.query_one("#move_to", Input).value = "GitHub"
        form.query_one("#create_folder", Checkbox).value = True
        form.query_one("#subscribe", Checkbox).value = False
        form.query_one("#no_stop", Checkbox).value = True
        form.query_one("#where", Select).value = "before"
        form.query_one("#anchor", Select).value = "announce"
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

    sent = scene.params("filter.add.plan")[0]

    assert {key: value for key, value in sent.items() if key != "filter"} == {
        "name": "github",
        "actions": {"move_to": "GitHub", "stop": False},
        "create_folder": True,
        "subscribe": False,
        "placement": {"where": "before", "filter": "announce"},
    }


# ----------------------------------------------------------------------------
async def test_the_form_starts_where_there_is_something_to_give(scene):
    """Either way the form starts on Name, the one field always empty
    (#584 D16); typing lands there. Break: drop ``AddScreen.on_mount``
    and nothing has focus, so this goes red."""
    for like, field in ((None, "#name"), (LIKE, "#name")):
        scene.flow(like=like)
        app = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            await open_form(pilot, app)
            app.screen.query_one(field, Input).value = ""
            await pilot.press("x")

            assert app.screen.query_one(field, Input).value == "x"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["question_mark", "alt+m"])
async def test_a_filter_from_a_message_opens_over_nothing_else(scene, key):
    """Item 55 of #591: a menu or the key map opened while ``like`` waits
    keeps the keys. Break: open the form over it."""
    scene.flow(hold="mail.search", hold_with="like")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_like(pilot, app, scene)
        mail = app.screen
        await pilot.press(key)
        await settle(pilot, lambda: app.screen is not mail)
        over = app.screen
        scene.release()
        await settle(pilot, lambda: mail.wait is None)
        await pilot.pause(0.1)

        assert app.screen is over
        assert mail.note_words == "Stopped; nothing was changed."


# ----------------------------------------------------------------------------
async def test_a_lost_connection_is_not_called_a_refusal_in_the_pane(scene):
    """Item 146 of #591. Break: word every failure as a refusal."""
    scene.flow(
        refuse="mail.view",
        refusal_code="connection_failed",
        refusal_message="cannot reach the server",
        refusal_fields={"login_sent": True},
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        mail = app.mail_screen()
        await settle(pilot, lambda: "cannot reach" in mail.pane_words)

        assert mail.pane_words.startswith(
            "The connection failed: cannot reach the server"
        )
