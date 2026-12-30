"""Check the connection and Test the servers, in their popups (#527).

The numbered checks are the design's. Against the stub, which answers
whatever the test gives it, and at the end against the real API, whose own
documents both popups have to word.
"""

import copy
import gc
import json
import re

import pytest
from check_documents import CHECKED, LOST, REFUSED, TESTED, document
from conftest import (
    SIZE,
    api_ended,
    awake,
    digest,
    reach,
    settle,
)
from mailctl_tui import checks
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.checks import CheckScreen, ConnectionCheck, ServersTest
from mailctl_tui.frame import CommandScreen, Notice
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import (
    AddScreen,
    FiltersAddScreen,
    FolderTree,
    MailScreen,
    MessageList,
    Reader,
)
from mailctl_tui.sections import FiltersScreen
from test_app import _holds
from test_menus import FOLDERS, closed, listed, open_menu, screen_text
from test_real_api import PASSWORD_KEYS, real_api
from textual import events
from textual.containers import VerticalScroll
from textual.widgets import Button, Input

SMALL = [(80, 24), (60, 20)]

TLS_ADVICE = (
    "Try a network you trust first; Ctrl+R checks again. If it fails there "
    "too, check the settings. After changing one, start the TUI again: "
    "mailctl reads them once, when it starts."
)


# ----------------------------------------------------------------------------
def play(scene, **changes) -> None:
    scene.flow(
        **{
            "folders": FOLDERS,
            "config_test": CHECKED,
            "server_test": TESTED,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
def words(app) -> str:
    """What the check says, its wrapping undone."""
    report = app.screen.query_one("#check-words", checks.Report)

    return " ".join(str(report.render()).split())


# ----------------------------------------------------------------------------
def lines(app) -> list[str]:
    report = app.screen.query_one("#check-words", checks.Report)

    return str(report.render()).splitlines()


# ----------------------------------------------------------------------------
def tip(app) -> str:
    return str(app.screen.query_one(Notice).render())


# ----------------------------------------------------------------------------
def buttons(app) -> list[str]:
    return [
        str(button.label)
        for button in app.screen.query(Button)
        if button.display
    ]


# ----------------------------------------------------------------------------
async def says(pilot, app, said: str) -> None:
    await settle(
        pilot,
        lambda: isinstance(app.screen, CheckScreen) and said in words(app),
    )


# ----------------------------------------------------------------------------
async def on_account(pilot, app) -> AccountScreen:
    await listed(pilot, app)
    await settle(pilot, lambda: app.filters is not None)
    await pilot.press("3")
    await reach(pilot, app, AccountScreen)
    await settle(pilot, lambda: isinstance(app.focused, Button))

    return app.screen


# ----------------------------------------------------------------------------
async def from_menu(pilot, app, said: str) -> None:
    """Choose the Help menu's entry ``said``."""
    await open_menu(pilot, app, "alt+h", "Help")
    entries = [each.command.description for each in app.screen.entries()]
    await pilot.press(*["down"] * entries.index(said), "enter")
    await closed(pilot, app)


# ----------------------------------------------------------------------------
def keys(app, *names: str) -> None:
    """Queue every key at once, as a terminal's quick ones arrive."""
    for name in names:
        app.post_message(events.Key(name, "\r" if name == "enter" else None))


# ############################################################################
# Reaching them, and leaving
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "entry", "method", "popup"),
    [
        ("c", "Check the connection", "config.test", ConnectionCheck),
        ("t", "Test the servers", "server.test", ServersTest),
    ],
)
async def test_each_check_opens_from_every_section_and_asks_once(
    scene, key, entry, method, popup
):
    """Check 4. Break: leave the entry off a section, or send the request
    twice, and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await on_account(pilot, app)
        await pilot.press(key)
        await reach(pilot, app, popup)
        await settle(pilot, lambda: not app.screen.running)

        assert len(scene.params(method)) == 1

        await pilot.press("escape")

        for number, section in enumerate("123", 2):
            await pilot.press(section)
            await from_menu(pilot, app, entry)
            await reach(pilot, app, popup)
            await settle(pilot, lambda: not app.screen.running)

            assert len(scene.params(method)) == number

            await pilot.press("escape")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("typed", "popup"),
    [("config test", ConnectionCheck), ("server test", ServersTest)],
)
async def test_the_command_list_finds_each_by_its_command(scene, typed, popup):
    """Check 5. Break: drop the entry's ``path`` and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await settle(pilot, lambda: app.filters is not None)
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandScreen)
        await pilot.press(*typed.replace(" ", "_").split("_")[0])
        await pilot.press("space", *typed.split()[1])
        await pilot.pause(0.5)
        await pilot.press("enter")
        await reach(pilot, app, popup)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
@pytest.mark.parametrize(
    ("section", "method", "code"),
    [
        (MailScreen, "folder.list", "connection_failed"),
        (MailScreen, "folder.list", "folder_list_failed"),
        (FiltersScreen, "filter.list", "connection_failed"),
    ],
)
async def test_a_failed_read_offers_the_check(
    scene, size, section, method, code
):
    """Check 6: ``c`` closes the error and opens the check, which returns to
    the screen the read was on. Break: offer it for no code, or open the
    check over the error, and this goes red."""
    play(scene, refuse=method, refusal_code=code, refusal_message="no answer")
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await reach(pilot, app, ErrorScreen)
        await settle(
            pilot, lambda: app.filters is not None or app.filters_failed
        )

        assert "Check the connection  c" in buttons(app)
        assert app.focused.id == "close"

        if section is FiltersScreen:
            await pilot.press("escape", "2")
            await reach(pilot, app, FiltersScreen)
            await pilot.press("ctrl+r")
            await reach(pilot, app, ErrorScreen)

        await pilot.press("c")
        await says(pilot, app, "Both servers answered.")

        assert len(scene.params("config.test")) == 1
        assert not any(isinstance(s, ErrorScreen) for s in app.screen_stack)

        await pilot.press("escape")
        await reach(pilot, app, section)


# ----------------------------------------------------------------------------
async def test_a_refusal_no_server_had_a_part_in_offers_no_check(scene):
    """Nor does ``c`` do anything there. Break: offer it for every failure
    and this goes red."""
    play(
        scene,
        refuse="folder.list",
        refusal_code="setting_invalid",
        refusal_message="no",
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, ErrorScreen)

        assert buttons(app) == ["Close  Esc"]

        await pilot.press("c")
        await pilot.pause()

        assert isinstance(app.screen, ErrorScreen)


# ----------------------------------------------------------------------------
async def test_the_filter_form_is_as_it_was_after_a_check(scene):
    """Check 7. Break: leave the form as the check opens and this goes
    red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await settle(pilot, lambda: app.filters is not None)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.press("a")
        await reach(pilot, app, FiltersAddScreen)
        form = app.screen
        assert isinstance(form, AddScreen)
        form.query_one("#name", Input).focus()
        await pilot.pause()
        await pilot.press(*"half")
        await from_menu(pilot, app, "Check the connection")
        await says(pilot, app, "Both servers answered.")

        # Not over the check itself: the menus do not open there.
        await pilot.press("f10", "alt+h")
        await pilot.pause()

        assert isinstance(app.screen, ConnectionCheck)

        app.action_test_servers()

        assert isinstance(app.screen, ConnectionCheck)

        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is form)

        assert form.query_one("#name", Input).value == "half"
        assert app.focused is form.query_one("#name", Input)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pane", [FolderTree, MessageList, Reader])
async def test_closing_returns_the_focus(scene, pane):
    """Check 8."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        there = app.screen.query(pane).first()
        there.focus()
        await settle(pilot, lambda: app.focused is there)
        await from_menu(pilot, app, "Check the connection")
        await says(pilot, app, "Both servers answered.")
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause()

        assert app.focused is there


# ############################################################################
# While one runs
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("held", [True, False])
async def test_a_second_enter_does_nothing(scene, held):
    """Checks 9 and 10: held, the check goes on and its seconds count;
    answered, the answer stays. Break: put the focus on the button and this
    goes red."""
    play(scene, **({"hold": "config.test"} if held else {}))
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        keys(app, "enter", "enter")
        await reach(pilot, app, ConnectionCheck)
        keys(app, "enter")

        if held:
            await says(pilot, app, "Checking the connection ... 0 s")
            await says(pilot, app, "Checking the connection ... 1 s")

            assert buttons(app) == ["Stop  Esc"]

        else:
            await says(pilot, app, "Both servers answered.")
            keys(app, "enter", "enter")
            await pilot.pause(0.2)

            assert "Both servers answered." in words(app)

        assert len(scene.params("config.test")) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["escape", "button"])
async def test_stopping_closes_cancels_and_says_so(scene, by):
    """Check 11. Break: leave the request running, or say nothing, and
    this goes red."""
    play(scene, hold="config.test")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        there = app.focused
        await pilot.press("c")
        await says(pilot, app, "Checking the connection")
        await settle(pilot, lambda: "held" in scene.seen())

        if by == "escape":
            await pilot.press("escape")

        else:
            await pilot.click("#close")

        await reach(pilot, app, AccountScreen)

        assert tip(app) == "Check stopped."
        assert app.focused is there

        await settle(
            pilot, lambda: "$/cancelRequest" in scene.seen()["methods"]
        )


# ----------------------------------------------------------------------------
async def test_it_says_a_slow_server_takes_its_time(scene, monkeypatch):
    """The second line, and only once it has been a while."""
    monkeypatch.setattr(checks, "SLOW", 1.0)
    play(scene, hold="config.test")
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, "Checking the connection ... 0 s")

        assert checks.SILENT not in words(app)

        await says(pilot, app, checks.SILENT)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
@pytest.mark.parametrize(
    ("held", "doing"),
    [
        ("folder.list", ["Reading the folders"]),
        ("filter.list", ["Reading the filters", "Reading the folders"]),
    ],
)
async def test_it_waits_for_the_reads_before_it(scene, size, held, doing):
    """Checks 12 and 13: the older of two reads queued is named, and it is
    checking only once both are answered, neither having been stopped.
    Break: count only the oldest, or none, and this goes red."""
    play(scene, hold=held)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await settle(pilot, lambda: "held" in scene.seen())
        await settle(pilot, lambda: len(app.client.outstanding) == len(doing))
        await from_menu(pilot, app, "Check the connection")
        await says(pilot, app, f"Waiting for mailctl to finish: {doing[0]}")

        ahead = app.screen.ahead()

        assert [call.doing for call in ahead] == doing
        assert "The check starts when that ends." in words(app)
        assert (
            "Esc stops the check; Esc again, on Mail, stops the read."
            in words(app)
        )
        assert scene.params("config.test") == []

        if len(ahead) == 2:
            # As though the older were answered, and the other not yet.
            app.client.outstanding.pop(ahead[0].ident)
            await says(pilot, app, f"mailctl to finish: {doing[1]}")

        scene.release()
        await says(pilot, app, "Both servers answered.")

        assert app.folders is not None
        assert "$/cancelRequest" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_it_waits_for_a_read_that_was_stopped(scene):
    """Check 14: mailctl may still be on it. Break: forget a request once
    it is stopped and this goes red."""
    play(scene, hold="folder.list", hold_deaf=True)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot, lambda: "held" in scene.seen())
        await settle(pilot, lambda: app.screen.wait is not None)
        await pilot.press("escape")
        await from_menu(pilot, app, "Check the connection")
        await says(pilot, app, "Reading the folders (stopped) ...")

        assert "Esc again" not in words(app)

        scene.release()
        await says(pilot, app, "Both servers answered.")


# ----------------------------------------------------------------------------
async def test_it_waits_for_a_request_nobody_waits_for(scene):
    """One the client has forgotten, its task cancelled, and one whose
    words nobody gave. Break: count the client's own calls and this goes
    red."""
    play(scene, hold="version", hold_deaf=True)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await listed(pilot, app)
        await settle(pilot, lambda: app.filters is not None)
        worker = app.run_worker(app.client.request("version"))
        await settle(pilot, lambda: "held" in scene.seen())
        worker.cancel()
        await pilot.pause()
        await from_menu(pilot, app, "Check the connection")
        await says(
            pilot, app, "Waiting for mailctl to finish an earlier request ..."
        )
        scene.release()
        await says(pilot, app, "Both servers answered.")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
async def test_another_requests_failure_is_a_line_not_a_popup(scene, size):
    """Check 15. Break: open the error popup over the check and this goes
    red."""
    play(
        scene,
        hold="folder.list",
        refuse="folder.list",
        refusal_code="connection_failed",
        refusal_message=LOST["message"],
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await settle(pilot, lambda: "held" in scene.seen())
        await from_menu(pilot, app, "Check the connection")
        await says(pilot, app, "Reading the folders")
        scene.release()
        await says(pilot, app, "Both servers answered.")

        said = app.screen.query_one("#check-failures", checks.Report)

        assert " ".join(str(said.render()).split()) == (
            f"Couldn't read the folders: {LOST['message']}"
        )
        assert [type(s) for s in app.screen_stack[1:]] == [ConnectionCheck]
        assert app.screen.query_one("#again").region.bottom < size[1]

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert tip(app).startswith("Couldn't read the folders")


# ----------------------------------------------------------------------------
async def test_mailctl_stopping_and_starting_again(scene):
    """Check 16."""
    play(scene, die_on="config.test", die_said="boom")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await settle(pilot, lambda: bool(api_ended(app)))
        await awake(pilot, app, StoppedScreen)
        play(scene)
        await pilot.press("ctrl+r")
        await says(
            pilot,
            app,
            "mailctl stopped before it answered. Ctrl+R checks again.",
        )
        await pilot.press("ctrl+r")
        await says(pilot, app, "Both servers answered.")


# ############################################################################
# What the check says
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_success_as_drawn(scene):
    """Checks 17 and 25, the design's own drawing: the answer first, each
    server's address, every setting with its kind of source, and the
    password's file named nowhere. Break: print the source's path and this
    goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, "Both servers answered.")

        assert lines(app) == [
            "Both servers answered.",
            "  Mail server:    connected (mail.example.com:993), 12 folders",
            "  Filter server:  connected (mail.example.com:4190)",
            "",
            "Settings in use, read when mailctl started",
            "From: config file /c/config.toml, environment",
            "  Provider: stub (default)",
            "  Host:     mail.example.com (config file)",
            "  User:     user@example.com (config file)",
            "  Password: set (via command), from the config file",
            "  IMAP:     mail.example.com:993 (host: same as Host above, "
            "port:",
            "            default)",
            "  Sieve:    mail.example.com:4190 (tls=starttls) (default)",
            "  Folder:   INBOX (default)",
        ]
        assert buttons(app) == ["Close  Esc", "Check again  Ctrl+R"]
        assert app.focused is app.screen.query(VerticalScroll).first()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
@pytest.mark.parametrize(
    ("servers", "first", "rows", "network"),
    [
        (
            {"mail": LOST},
            "One server did not answer.",
            (
                "Mail server: not connected (mail.example.com:993) cannot "
                "reach",
                "Filter server: connected (mail.example.com:4190)",
            ),
            True,
        ),
        (
            {"rules": LOST},
            "One server did not answer.",
            (
                "Mail server: connected (mail.example.com:993), 12 folders",
                "Filter server: not connected (mail.example.com:4190) "
                "cannot reach",
            ),
            True,
        ),
        ({"mail": LOST, "rules": LOST}, "Neither server answered.", (), True),
        (
            {"mail": REFUSED, "rules": REFUSED},
            "A server refused the login.",
            ("Mail server: login refused (mail.example.com:993) the server",),
            False,
        ),
    ],
)
async def test_a_failure_says_which_server(
    scene, size, servers, first, rows, network
):
    """Check 19, each server with its own address and every setting shown.
    Break: take one server's state for both and this goes red."""
    play(scene, config_test=document(**servers))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, first)
        said = words(app)

        for row in (
            *rows,
            "Host: mail.example.com (config file)",
            "Folder: INBOX (default)",
        ):
            assert row in said

        assert ("If the network is fine" in said) is network
        assert "start the TUI again: mailctl reads them once" in said
        assert said.index("start the TUI") < said.index("Settings in use")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mail", "rules", "said"),
    [
        (None, None, "Both servers answered."),
        ("connection_failed", None, "One server did not answer."),
        ("connection_failed", "connection_failed", "Neither server answered."),
        ("tls_failed", None, "mailctl could not connect to one server."),
        (
            "connection_failed",
            "starttls_not_offered",
            "mailctl could not connect to either server.",
        ),
        ("auth_failed", "tls_failed", "A server refused the login."),
        ("", None, "One server could not be tried."),
        ("", "", "Neither server could be tried."),
    ],
)
def test_the_first_line_is_true_of_both_servers(mail, rules, said):
    """An empty code is a server never tried. Break: count a TLS failure as
    no answer, or say "not every server" of none, and this goes red."""
    made = document(
        **{
            name: {**LOST, "code": code}
            for name, code in (("mail", mail), ("rules", rules))
            if code is not None
        }
    )

    for name, code in (("mail", mail), ("rules", rules)):
        if code == "":
            made["test"][name] |= {"tried": False, "error": None}

    assert checks.connection_rows(made)[0].words == said


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL, ids=["80x24", "60x20"])
@pytest.mark.parametrize(
    ("mail", "rules"),
    [
        (None, "tls_failed"),
        ("tls_failed", None),
        ("connection_failed", "tls_failed"),
        ("tls_failed", "connection_failed"),
        ("auth_failed", "tls_failed"),
        ("tls_failed", "starttls_not_offered"),
    ],
)
async def test_a_tls_failure_names_the_network_first(scene, size, mail, rules):
    """The one advice wherever either server failed with ``tls_failed``,
    whatever the other said (#591), and there to be read by scrolling.
    Break: word it by the other server's code first, and this goes red."""
    failed = {
        name: {**LOST, "code": code}
        for name, code in (("mail", mail), ("rules", rules))
        if code is not None
    }
    play(scene, config_test=document(**failed))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, TLS_ADVICE)

        assert "After changing a setting" not in words(app)

        report = app.screen.query_one("#check-words", checks.Report)
        pane = app.screen.query_one(VerticalScroll)
        seen = ""

        while True:
            await pilot.pause()
            top = pane.scroll_y
            seen += " " + screen_text(app)
            await pilot.press("pagedown")
            await pilot.wait_for_scheduled_animations()

            if pane.scroll_y == top:
                break

        assert report.region.width <= pane.region.width
        assert "Try a network you trust first;" in " ".join(
            seen.replace("│", " ").split()
        )


# ----------------------------------------------------------------------------
async def test_a_failure_with_no_words_of_its_own_quotes_its_heading(scene):
    """Break: put "failed" straight after the heading and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, "Both servers answered.")
        app.open_error(ErrorScreen("Leave the search", "no answer"))
        await pilot.pause()
        said = app.screen.query_one("#check-failures", checks.Report)

        assert str(said.render()) == '"Leave the search" failed: no answer'


# ----------------------------------------------------------------------------
async def test_a_password_that_cannot_be_read_is_said_whole(scene):
    """Check 24, as mailctl words one, its path and ``chmod`` included."""
    message = (
        "password file /home/me/pw is readable by others (mode 0644); run "
        "chmod 600 /home/me/pw"
    )
    made = document()
    made["test"]["password"]["error"] = {
        "message": message,
        "code": "password_file_mode",
        "fields": {},
    }

    for name in ("mail", "rules"):
        made["test"][name] = {
            "address": made["test"][name]["address"],
            "connected": False,
            "tried": False,
            "error": None,
        }

    play(scene, config_test=made)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, f"Not checked: {message}")

        assert "Mail server: not tried" in words(app)
        assert "Filter server: not tried" in words(app)
        assert "Once that is put right, Ctrl+R checks again." in words(app)
        assert "start the TUI again" not in words(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL)
async def test_one_error_for_the_check_says_what_it_leaves_out(scene, size):
    """Check 18, a mailctl that has the check but not ``partial``: asked
    again without it. Break: word it with ``popup.error_words`` and this
    goes red."""
    play(
        scene,
        no_partial=True,
        refuse="config.test",
        refuse_from=2,
        refusal_code="connection_failed",
        refusal_message=LOST["message"],
        account={"user": "user@example.com", "host": "mail.example.com"},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, "The check failed. mailctl said:")
        said = words(app)

        assert LOST["message"] in said
        assert "User: user@example.com" in said
        assert "Host: mail.example.com" in said
        assert (
            "The check stops at the first problem, so one server may not "
            "have been tried."
        ) in said
        assert "The connection failed:" not in said


# ----------------------------------------------------------------------------
async def test_an_older_mailctls_success_has_no_addresses(scene):
    made = document()

    for key in ("address", "connected", "tried", "error"):
        del made["test"]["mail"][key]

    made["test"]["rules"] = {"connected": True}
    del made["test"]["password"]["error"]
    play(scene, no_partial=True, config_test=made)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, "Both servers answered.")

        assert "Mail server: connected, 12 folders Filter" in words(app)
        assert scene.params("config.test") == [{"partial": True}, {}]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("by", ["ctrl+r", "button"])
async def test_it_checks_again_in_the_same_popup(scene, by):
    """Check 20."""
    play(scene, config_test=[document(mail=LOST), CHECKED])
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press("c")
        await says(pilot, app, "One server did not answer.")
        popup = app.screen

        if by == "button":
            await pilot.click("#again")

        else:
            await pilot.press("ctrl+r")

        await says(pilot, app, "Both servers answered.")

        assert app.screen is popup
        assert len(scene.params("config.test")) == 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "method", "noun"),
    [("c", "config.test", "check"), ("t", "server.test", "test")],
)
async def test_an_older_mailctl_is_too_old(scene, key, method, noun):
    """Check 22, no way to run it again among its buttons or its keys."""
    play(scene)
    scene_now = json.loads(scene.path.read_text(encoding="utf-8"))
    del scene_now[method.replace(".", "_")]
    scene.write(**scene_now)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press(key)
        await says(
            pilot,
            app,
            f"This mailctl is too old for the {noun}. Update mailctl to use "
            "it.",
        )

        assert buttons(app) == ["Close  Esc"]

        await pilot.press("ctrl+r")
        await pilot.pause()

        assert len(scene.params(method)) == 1


# ############################################################################
# The password
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "method", "said"),
    [
        ("c", "config.test", "Not checked: no password given."),
        ("t", "server.test", "Not tested: no password given."),
    ],
)
async def test_declining_the_password_says_not_checked(
    scene, key, method, said
):
    """Check 21, and Ctrl+R asks again."""
    play(scene, password_sha256=digest("x"), password_on=[method])
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press(key)
        await reach(pilot, app, PasswordScreen)

        assert isinstance(app.screen_stack[-2], CheckScreen)

        await pilot.press("escape")
        await says(pilot, app, f"{said} Ctrl+R asks again.")
        await pilot.press("ctrl+r")
        await reach(pilot, app, PasswordScreen)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "both"),
    [
        ("connection_failed", True),
        ("credentials_not_ascii", True),
        ("credentials_not_ascii", False),
        ("credentials_not_utf8", False),
    ],
)
async def test_a_check_that_logged_in_nowhere_reads_nothing_again(
    scene, code, both
):
    """A password typed for a check neither server connected in has not
    logged in, so what a declined prompt left unread stays unread. Nor has
    one the mail server cannot be sent, though the filter server took it:
    mailctl forgets it, so a read would ask again over the answer (#591).
    Break: return the document as an answer and this goes red."""
    typed = "Pa55-again-527"
    play(
        scene,
        password_sha256=digest(typed),
        password_on=["folder.list", "filter.list", "config.test"],
        config_test=document(
            mail={**LOST, "code": code},
            **({"rules": {**LOST, "code": code}} if both else {}),
        ),
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await reach(pilot, app, PasswordScreen)

        while not isinstance(app.screen, AccountScreen):
            declining = isinstance(app.screen, PasswordScreen)
            await pilot.press("escape" if declining else "3")
            await pilot.pause(0.05)

        await settle(pilot, lambda: not app.client.outstanding)

        assert app.filters is None

        await pilot.press("c")
        await reach(pilot, app, PasswordScreen)
        app.screen.query_one(Input).value = typed
        await pilot.press("enter")
        await says(pilot, app, "Settings in use")
        await pilot.pause(0.5)

        assert scene.seen()["methods"][-1] == "config.test"
        assert app.filters is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", SMALL, ids=["80x24", "60x20"])
@pytest.mark.parametrize(
    ("key", "method"), [("c", "config.test"), ("t", "server.test")]
)
async def test_an_answer_without_its_document_is_said(
    scene, key, method, size
):
    """An answer the popup cannot word is said so in it, and it can be run
    again. Break: read ``test`` unasked, and the TUI ends with an error."""
    play(scene, **{method.replace(".", "_"): {"version": 2}})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_account(pilot, app)
        await pilot.press(key)
        await says(pilot, app, "mailctl answered, but the TUI can't read")

        assert "may be of different versions" in words(app)
        assert buttons(app)[-1].endswith("again  Ctrl+R")

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: len(scene.params(method)) == 2)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("program", "said"),
    [
        ("false", "password command 'false' failed with exit 1"),
        ("no-such-program-527", "the password command could not be run"),
    ],
)
async def test_a_password_command_that_fails_shows_no_argument(
    tmp_path, program, said
):
    """Check 24's other half, of the real API: the program that ran is
    named, and neither its arguments nor one that was not found. Break: say
    the command whole in the popup and this goes red."""
    app = real_api(tmp_path, MAILCTL_PASSWORD_CMD=f"{program} argument-527")

    async with app.run_test(size=(60, 20)) as pilot:
        while not isinstance(app.screen, AccountScreen):
            over = isinstance(app.screen, ErrorScreen)
            await pilot.press("escape" if over else "3")
            await pilot.pause(0.05)

        await settle(pilot, lambda: app.started)

        while not isinstance(app.screen, ConnectionCheck):
            over = isinstance(app.screen, ErrorScreen)
            await pilot.press("escape" if over else "c")
            await pilot.pause(0.05)

        await says(pilot, app, f"Not checked: {said}")

        assert "argument-527" not in words(app)
        assert "no-such-program" not in words(app)
        assert "Once that is put right, Ctrl+R checks again." in words(app)
        assert "After changing a setting" in words(app)


# ----------------------------------------------------------------------------
async def test_a_password_typed_for_the_check_is_kept_nowhere(scene):
    """Check 23, refused and then accepted: in no text on the screen and in
    no container. The assertions compare counts, so a failure prints no
    password."""
    wrong, right = "wr0ng-Pa55-527", "r1ght-Pa55-527"
    play(scene, password_sha256=digest(right), password_on=["config.test"])
    app = scene.app()

    def found(typed: str) -> int:
        shown = [
            str(widget.render())
            for screen in app.screen_stack
            for widget in screen.query("Static, Label, Input")
        ]

        return sum(typed in each for each in shown) + sum(
            isinstance(each, dict | list | tuple | set) and _holds(each, typed)
            for each in gc.get_objects()
        )

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        before = found(wrong), found(right)
        await pilot.press("c")
        await reach(pilot, app, PasswordScreen)
        app.screen.query_one(Input).value = wrong
        await pilot.press("enter")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, PasswordScreen)
                and bool(app.screen.refused)
            ),
        )

        # A name, not the call: a failure's report would show its argument.
        count = found(wrong)

        assert count == before[0]

        app.screen.query_one(Input).value = right
        await pilot.press("enter")
        await says(pilot, app, "Both servers answered.")

        count = found(right)

        assert count == before[1]

    assert scene.seen()["password"] == "matched"


# ############################################################################
# The server test
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_servers_as_drawn(scene):
    """Check 26. Break: drop a fact, or call an extension that is not
    advertised missing whether or not mailctl needs it, and this goes
    red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_account(pilot, app)
        await pilot.press("t")
        await says(pilot, app, "Mail server: connected")

        assert lines(app) == [
            "Mail server: connected",
            "  Folders:           12, 10 shown in webmail",
            "  Folder separator:  .",
            "  Not in webmail:    Junk, spam",
            "",
            "Filter server: connected",
            "  Filter set in use:  managesieve",
            "  Other filter sets:  none",
            "  Missing:            body (mailctl's filters can need it)",
            "  Turned off by you:  mailbox (config file)",
            "",
            "mailctl does not recognise: the mail server",
            "",
            "Notes from mailctl",
            "  The first note.",
            "  Its second line.",
            "  The second note.",
            "",
            "Details, for reporting a problem",
            "  MOVE:          yes",
            "  FILTER=SIEVE:  no -- no server-side retroactive filtering.",
            "                 mailctl's client-side pass is the only option "
            "here.",
            "  Offers:        fileinto, mailbox",
            "  Lacks:         body, regex",
        ]


# ----------------------------------------------------------------------------
def test_what_there_is_nothing_to_say_of_is_left_out():
    made = copy.deepcopy(TESTED)
    test = made["test"]
    test["mail"]["unsubscribed"] = None
    test["rules"] |= {"extensions": [], "active": None, "others": ["old"]}
    test |= {"unrecognised": [], "notes": []}
    said = "\n".join(row.words for row in checks.servers_rows(made))

    assert "Folders:           12\n" in said
    assert "Filter set in use:  none" in said
    assert "Other filter sets:  old" in said

    for absent in (
        "webmail",
        "Missing",
        "Turned off",
        "recognise",
        "Notes",
        "Offers",
        "Lacks",
        "baseline",
    ):
        assert absent not in said


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("baseline", "said"),
    [
        (
            {
                "checked": True,
                "taken": "2026-12-01T10:00:00Z",
                "serious": ["a"],
                "informational": ["b", "c"],
            },
            "Changes since the baseline of 2026-12-01: 1 serious, 2 other",
        ),
        (
            {"checked": False, "error": {"message": "unreadable"}},
            "The saved baseline could not be compared: unreadable",
        ),
    ],
)
def test_a_saved_baseline_is_one_row(baseline, said):
    made = copy.deepcopy(TESTED)
    made["test"]["baseline"] = baseline

    assert f"  {said}" in [row.words for row in checks.servers_rows(made)]


# ----------------------------------------------------------------------------
async def test_a_failed_test_points_to_the_check(scene):
    play(
        scene,
        refuse="server.test",
        refusal_code="connection_failed",
        refusal_message=LOST["message"],
    )
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await on_account(pilot, app)
        await pilot.press("t")
        await says(
            pilot, app, "The servers could not be tested. mailctl said:"
        )

        assert LOST["message"] in words(app)
        assert "one server may not have been tried." in words(app)
        assert words(app).endswith(
            "Close this; then Help, Check the connection shows the settings "
            "in use."
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("focus", ["words", "button"])
async def test_a_long_report_scrolls_under_its_buttons(scene, focus):
    """Check 27, whichever has the focus. Break: let the report push the
    buttons off, or scroll by the wheel alone, and this goes red."""
    play(scene)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await on_account(pilot, app)
        await pilot.press("t")
        await says(pilot, app, "Mail server: connected")
        pane = app.screen.query(VerticalScroll).first()

        if focus == "button":
            await pilot.press("tab")

            assert isinstance(app.focused, Button)

        for key, moved in (
            ("down", lambda: pane.scroll_y == 1),
            ("up", lambda: pane.scroll_y == 0),
            ("end", lambda: pane.scroll_y == pane.max_scroll_y > 0),
            ("home", lambda: pane.scroll_y == 0),
            ("pagedown", lambda: pane.scroll_y > 1),
            ("pageup", lambda: pane.scroll_y == 0),
        ):
            await pilot.press(key)
            await settle(pilot, moved)

            for ident in ("#close", "#again"):
                region = app.screen.query_one(ident).region

                assert region.height == 1
                assert region.bottom < 20

        await pilot._post_mouse_events(
            [events.MouseScrollDown], pane, button=0
        )
        await settle(pilot, lambda: pane.scroll_y > 0)


# ############################################################################
# The real API
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_real_documents(tmp_path):
    """Check 28, and a password refused as the real API refuses one: in
    ``config.test``'s own document, from which it is asked for again. Break:
    take a refusal only from an error and this goes red."""
    app = real_api(tmp_path)

    async with app.run_test(size=(80, 24)) as pilot:
        await reach(pilot, app, PasswordScreen)

        # Declined for each read made at the start, however many ask.
        while not isinstance(app.screen, AccountScreen):
            declining = isinstance(app.screen, PasswordScreen)
            await pilot.press("escape" if declining else "3")
            await pilot.pause(0.05)

        await pilot.press("c")
        await reach(pilot, app, PasswordScreen)

        # Declined, which the real API too says inside the document.
        await pilot.press("escape")
        await says(pilot, app, "Not checked: no password given.")

        assert "Settings in use" not in words(app)

        await pilot.press("ctrl+r")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, PasswordScreen)
                and bool(app.screen.refused)
            ),
        )
        await pilot.press(*PASSWORD_KEYS, "enter")
        await says(pilot, app, "Both servers answered.")
        said = words(app)

        assert re.search(r"Mail server: connected \(mail\.example\.com", said)
        assert "User: user@example.com (environment)" in said
        assert "Password: set, typed when asked" in said

        await pilot.press("escape", "t")
        await reach(pilot, app, ServersTest)
        await says(pilot, app, "Details, for reporting a problem")

        for part in ("Folders:", "FILTER=SIEVE:", "Offers:", "fileinto"):
            assert part in words(app)


# ----------------------------------------------------------------------------
def test_every_code_of_the_check_is_one_mailctl_has():
    """The codes the error popup offers the check for are ones mailctl's
    own list documents. Break: misspell one and this goes red."""
    from conftest import REPO_TESTS
    from mailctl_tui.retry import SILENT_CODES

    known = (REPO_TESTS.parent / "docs" / "ERROR-CODES.md").read_text()

    assert [c for c in sorted(SILENT_CODES) if f"`{c}`" not in known] == []
