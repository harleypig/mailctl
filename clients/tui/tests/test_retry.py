"""A read whose connection failed, tried again by itself (#599).

The numbered checks are the design's, with its amendment's. No test waits
for time to pass: ``pauses`` holds each pause before a retry until the test
ends it, so how slow the machine is changes nothing. What was sent is
counted from the stub's own record.
"""

import asyncio
import re
from functools import partial
from typing import Any

import pytest
from check_documents import CHECKED
from conftest import (
    CAPABILITIES,
    digest,
    find,
    keep_settings,
    reach,
    settle,
)
from mailctl_tui import retry, screens
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.apply import ApplyScreen
from mailctl_tui.checks import CheckScreen, ConnectionCheck
from mailctl_tui.client import ApiError, Call
from mailctl_tui.frame import CommandScreen, KeyMapScreen, MenuScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import MoveScopeScreen
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.wait import halted_words
from test_delete import idle, scenery, uids
from test_filter_change import five
from test_flow import error_popup, open_form, open_plan, search, shown
from test_folder_actions import FolderChangeScreen, name_it, on_folder
from test_folder_actions import scenery as folder_scenery
from test_follow import listing
from test_load_more import scene_of
from test_mark_read import mail_of
from test_menus import listed, screen_text
from test_move_all import FAILED, to_archive
from test_move_all import scene_of as several
from test_real_api import PASSWORD_KEYS
from test_save_apply import apply_plan, planned, saved
from textual.containers import ScrollableContainer
from textual.widgets import Button

SIZES = pytest.mark.parametrize(
    "size", [(80, 24), (60, 20)], ids=["80x24", "60x20"]
)

MAIL_WORDS = (
    "cannot reach mail.example.com:993 -- [Errno 101] Network is "
    "unreachable. Check the IMAP host and port settings."
)
FILTER_WORDS = (
    "ManageSieve error talking to {host}:4190 -- Connection to server "
    "failed: [Errno 101] Network is unreachable. MXroute does not publish "
    "its ManageSieve port or TLS mode; this attempt used port 4190 and TLS "
    "mode starttls; the RFC 5804 / Dovecot default is 4190 + starttls. The "
    "other TLS mode, ssl (implicit TLS), is the alternative. Also confirm "
    "the hostname (the panel's Email Clients page shows it; it is "
    "per-account, the same as your primary MX record), that outbound 4190 "
    "is not blocked, and if all else fails ask MXroute support which port "
    "and TLS mode to use."
)

STOPPED = "Stopped; nothing was changed."
FOLDERS_UNREAD = "The folders could not be read. Ctrl+R tries again."
FOLDERS_REFUSED = "The folders could not be read: login refused."
MESSAGE_REFUSED = "This message was not read: login refused."
RESTART_TIP = "Login refused. Correct the password, then restart the TUI."


# ----------------------------------------------------------------------------
def fails(
    first: int = 1,
    last: int | None = None,
    code: str = "connection_failed",
    message: str = MAIL_WORDS,
    fields: dict | None = None,
) -> dict:
    """The stub's refusal of a method's ``first`` to ``last`` requests: a
    connection that failed before its login, unless told otherwise."""
    made: dict[str, Any] = {
        "from": first,
        "code": code,
        "message": message,
        "fields": {"login_sent": False} if fields is None else fields,
    }

    return made if last is None else {**made, "until": last}


REFUSED = {
    "code": "auth_failed",
    "message": "the server refused the login for me@example.com",
    "fields": {},
}

# Each answer that means a login was, or may have been, sent and not
# accepted (check 44).
UNACCEPTED = {
    "auth_failed": REFUSED,
    "login sent": {"fields": {"login_sent": True}},
    "not said": {"fields": {}},
    "declined": {**REFUSED, "code": "password_declined"},
    "not ASCII": {**REFUSED, "code": "credentials_not_ascii"},
    "not UTF-8": {**REFUSED, "code": "credentials_not_utf8"},
}


# ----------------------------------------------------------------------------
class Pauses:
    """The pauses before retries, each held until the test ends it."""

    # ------------------------------------------------------------------------
    def __init__(self, monkeypatch):
        self.begun: list[tuple[str, float]] = []
        self.held: list[tuple[str, asyncio.Event]] = []
        pause = retry.Retries.pause

        async def held(retries, wait, seconds) -> None:
            each = (wait.method, asyncio.Event())
            self.begun.append((wait.method, seconds))
            self.held.append(each)
            # Read at once, before another pause can begin.
            monkeypatch.setattr(retry, "sleep", lambda _: each[1].wait())

            try:
                await pause(retries, wait, seconds)

            finally:
                self.held.remove(each)

        monkeypatch.setattr(retry.Retries, "pause", held)

    # ------------------------------------------------------------------------
    def on(self, method: str) -> bool:
        return any(name == method for name, _ in self.held)

    # ------------------------------------------------------------------------
    def go(self, method: str) -> None:
        """End the pause ``method`` is in."""
        next(event for name, event in self.held if name == method).set()

    # ------------------------------------------------------------------------
    async def reached(self, pilot, method: str, number: int = 1) -> None:
        """Wait for the pause before ``method``'s ``number``th retry."""
        await settle(
            pilot,
            lambda: (
                self.on(method)
                and sum(name == method for name, _ in self.begun) >= number
            ),
        )

    # ------------------------------------------------------------------------
    async def run_out(self, pilot, method: str) -> None:
        """Let ``method``'s three retries be made, from its first pause."""
        before = sum(name == method for name, _ in self.begun)

        for number in range(3):
            await self.reached(pilot, method, before + number or 1)
            begun = len(self.begun)
            self.go(method)

            if number < 2:
                await settle(
                    pilot,
                    lambda begun=begun: (
                        len(self.begun) > begun and self.on(method)
                    ),
                )

        await settle(pilot, lambda: not self.on(method))


# ----------------------------------------------------------------------------
@pytest.fixture
def pauses(monkeypatch) -> Pauses:
    return Pauses(monkeypatch)


# ----------------------------------------------------------------------------
def sent(scene, method: str) -> int:
    return scene.seen().get("methods", []).count(method)


# ----------------------------------------------------------------------------
def bottom(app) -> str:
    """The status row, as drawn."""
    return screen_text(app).splitlines()[-1].strip()


# ----------------------------------------------------------------------------
def tip(app) -> str:
    """The tip row, as drawn."""
    return screen_text(app).splitlines()[-2].strip()


# ----------------------------------------------------------------------------
def retrying(app) -> tuple[int, int]:
    """Which retry the status row says it is on, 0 for none, and its
    seconds, the way to stop it whole beside them."""
    found = re.fullmatch(
        r"\S Connection failed, retry (\d) of 3 \.\.\. (\d+) s  "
        r"Esc stops it",
        bottom(app),
    )

    return (int(found[1]), int(found[2])) if found else (0, 0)


# ----------------------------------------------------------------------------
def popups(app) -> list[str]:
    return [
        each.lines[0][1]
        for each in app.screen_stack
        if isinstance(each, ErrorScreen)
    ]


# ----------------------------------------------------------------------------
async def quiet(pilot, app) -> None:
    """Let everything asked be answered and everything answered be acted
    on: nothing is on its way, and the app's queue is empty."""
    await settle(pilot, lambda: not app.client.outstanding)
    await pilot.pause()
    await settle(pilot, lambda: not app.client.outstanding)
    await pilot.pause()


# ----------------------------------------------------------------------------
async def on_mail(pilot, app) -> None:
    """Mail, its list and its first message read."""
    await listed(pilot, app)
    await settle(pilot, lambda: bool(app.screen.message))
    await idle(pilot, app)
    await quiet(pilot, app)


# ----------------------------------------------------------------------------
async def on_filters(pilot, app) -> None:
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)


# ############################################################################
# Trying again
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_numbers():
    """Check 6."""
    assert retry.PAUSES == (2.0, 4.0, 8.0)
    assert retry.LIMIT == 60.0
    assert [retry.pause_before(n, 60.0) for n in (1, 2, 3, 4)] == [
        2.0,
        4.0,
        8.0,
        None,
    ]
    assert retry.pause_before(1, 60.1) is None


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("no_color", [False, True], ids=["colour", "none"])
async def test_a_search_that_fails_once_is_made_again(
    scene, pauses, size, no_color, monkeypatch
):
    """Checks 7, 8 and 40, from a folder whose name fills the row. Break:
    raise the first failure, or leave the place beside the line."""
    if no_color:
        monkeypatch.setenv("NO_COLOR", "1")

    scenery(
        scene,
        listing={**listing(), "folder": "INBOX." + "long" * 12},
        failures={"mail.search": [fails(2, 2)]},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_mail(pilot, app)
        place = shown(app, "#place")
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")
        await settle(pilot, lambda: retrying(app)[0] > 0)

        assert retrying(app)[0] == 1
        assert popups(app) == []

        pauses.go("mail.search")
        await idle(pilot, app)
        await quiet(pilot, app)

        assert sent(scene, "mail.search") == 3
        assert popups(app) == []
        assert "onnect" not in screen_text(app).splitlines()[-2]
        assert app.screen.query_one("#place").display
        assert shown(app, "#place") == place


# ----------------------------------------------------------------------------
@SIZES
async def test_a_search_that_never_connects(scene, pauses, size):
    """Checks 9 to 12 and 15. Break: send it a time more or fewer, count
    the seconds from each try, or open the popup at the first failure."""
    scenery(scene, failures={"mail.search": [fails(2)]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        rows = []

        for number in (1, 2, 3):
            await pauses.reached(pilot, "mail.search", number)
            await settle(pilot, lambda n=number: retrying(app)[0] == n)
            rows.append(retrying(app))

            assert sent(scene, "mail.search") == 1 + number
            assert popups(app) == []

            # As if it had begun half a minute sooner.
            if number == 1:
                app.screen.wait.started -= 30

            pauses.go("mail.search")

        assert [number for number, _ in rows] == [1, 2, 3]
        assert rows[0][1] < 30 <= rows[1][1] <= rows[2][1]

        heading, words = await error_popup(pilot, app)

        assert heading == "Find mail"
        assert words == [
            f"The connection failed: {MAIL_WORDS}",
            "mailctl tried 4 times. Check the network. Close this, then "
            "Ctrl+R tries again.",
        ]
        assert "Check the connection" in screen_text(app)
        assert sent(scene, "mail.search") == 5
        assert [s for _, s in pauses.begun] == [2.0, 4.0, 8.0]

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert popups(app) == []
        assert tip(app) == (
            "Couldn't find the mail: no connection. Ctrl+R retries."
        )

        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search", 4)
        await settle(pilot, lambda: retrying(app)[0] > 0)

        assert retrying(app)[0] == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("lost", [True, False], ids=["lost", "refused"])
async def test_a_reload_whose_folders_fail(scene, pauses, lost):
    """Check 13. Break: list the messages after folders that could not
    connect, or not after ones refused."""
    failure = fails(2) if lost else fails(2, code="refused", message="no")
    scenery(scene, failures={"folder.list": [failure]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")

        if lost:
            await pauses.run_out(pilot, "folder.list")

        heading, _ = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert heading == "Read the folders"
        assert len(popups(app)) == 1
        assert sent(scene, "folder.list") == (5 if lost else 2)
        assert sent(scene, "mail.search") == (1 if lost else 2)


# ----------------------------------------------------------------------------
async def test_a_first_try_past_the_limit_is_the_last(
    scene, pauses, monkeypatch
):
    """Check 14. A limit already past stands for a slow try. Break: leave
    the limit out, or say "tried 1 times"."""
    monkeypatch.setattr(retry, "LIMIT", -1.0)
    scenery(scene, failures={"mail.search": [fails(2)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert words[1] == (
            "Check the network. Close this, then Ctrl+R tries again."
        )
        assert sent(scene, "mail.search") == 2
        assert pauses.begun == []


# ----------------------------------------------------------------------------
async def to_message(pilot, app) -> None:
    await on_mail(pilot, app)
    await pilot.press("down")


# ----------------------------------------------------------------------------
async def to_raw(pilot, app) -> None:
    await on_mail(pilot, app)
    await pilot.press("u")


# ----------------------------------------------------------------------------
async def to_filters(pilot, app) -> None:
    await on_mail(pilot, app)
    await on_filters(pilot, app)
    await pilot.press("ctrl+r")


# ----------------------------------------------------------------------------
async def to_plan(pilot, app) -> None:
    await open_form(pilot, app)
    await quiet(pilot, app)
    await pilot.press("ctrl+s")


# ----------------------------------------------------------------------------
async def to_delete(pilot, app) -> None:
    await on_mail(pilot, app)
    await pilot.press("delete")


# Each read: how it is asked, its method, which of its requests fails
# first, and the popup's heading.
READS = {
    "message": (to_message, "mail.view", 2, "Open the message"),
    "raw source": (to_raw, "mail.view", 2, "Show the raw source"),
    "filters": (to_filters, "filter.list", 2, "Read the filters"),
    "a filter's plan": (to_plan, "filter.add.plan", 1, "Save filter"),
    "a delete's plan": (to_delete, "mail.delete.plan", 1, None),
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("works", [True, False], ids=["works", "never"])
@pytest.mark.parametrize("read", READS)
async def test_every_read_is_made_again(scene, pauses, read, works):
    """Check 16. Break: ask for any of them outside the one path."""
    ask, method, first, heading = READS[read]
    scenery(
        scene,
        failures={method: [fails(first, first if works else None)]},
    )

    if read == "a filter's plan":
        scene.flow(failures={method: [fails(first, first if works else None)]})

    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await ask(pilot, app)
        await pauses.reached(pilot, method)

        assert popups(app) == []

        if works:
            pauses.go(method)
            await settle(pilot, lambda: sent(scene, method) == first + 1)
            await quiet(pilot, app)

            assert popups(app) == []
            assert "no connection" not in screen_text(app)

        else:
            await pauses.run_out(pilot, method)
            said, words = await error_popup(pilot, app)
            await quiet(pilot, app)

            assert heading in (None, said)
            assert words[1].startswith("mailctl tried 4 times. ")
            assert len(popups(app)) == 1
            assert sent(scene, method) == first + 3


# ############################################################################
# What is never tried again
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize(
    "failure",
    [
        *UNACCEPTED.values(),
        {"code": "tls_failed", "message": "the certificate is not trusted"},
        {"code": "folder_select_failed", "message": "no"},
        {"code": "search_failed", "message": "no"},
    ],
    ids=[*UNACCEPTED, "tls_failed", "folder_select_failed", "search_failed"],
)
async def test_what_is_sent_once(scene, pauses, size, failure):
    """Checks 17, 19 and 20. Break: try any of them again."""
    scenery(scene, failures={"mail.search": [fails(2, **failure)]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")

        if failure.get("code") == "password_declined":
            # Its prompt has been and gone, so it opens no popup.
            words = []

        else:
            _, words = await error_popup(pilot, app)

        await settle(pilot, lambda: sent(scene, "mail.search") == 2)
        await quiet(pilot, app)

        assert "mailctl tried" not in " ".join(words)
        assert sent(scene, "mail.search") == 2
        assert pauses.begun == []

        if words:
            await pilot.press("escape")

        await reach(pilot, app, MailScreen)

        if "code" not in failure:
            await quiet(pilot, app)

            assert tip(app) == (
                "Couldn't find the mail: no connection. Ctrl+R retries."
            )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["auth_failed", "tls_failed"])
async def test_a_retry_that_fails_otherwise_is_the_last(scene, pauses, code):
    """Checks 18 and 20. Break: go on to the next retry."""
    scenery(
        scene,
        failures={
            "folder.list": [fails(2, 2), fails(3, code=code, message="no")]
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        filters = sent(scene, "filter.list")
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "folder.list")
        pauses.go("folder.list")
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert words[0].endswith(": no")
        assert len(popups(app)) == 1
        assert sent(scene, "folder.list") == 3
        assert sent(scene, "filter.list") == filters

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert sent(scene, "folder.list") == 3

        if code == "auth_failed":
            assert sent(scene, "mail.search") == 1


# ----------------------------------------------------------------------------
async def to_save(pilot, app) -> None:
    await open_plan(pilot, app)
    await pilot.press("y")


# ----------------------------------------------------------------------------
async def to_deleted(pilot, app) -> None:
    await to_delete(pilot, app)
    await settle(pilot, lambda: not isinstance(app.screen, MailScreen))
    await quiet(pilot, app)
    await pilot.press("y")


# ----------------------------------------------------------------------------
async def to_moved(pilot, app) -> None:
    await on_mail(pilot, app)
    await pilot.press("m")
    await settle(pilot, lambda: not isinstance(app.screen, MailScreen))
    await quiet(pilot, app)
    await pilot.press("down", "enter")
    await quiet(pilot, app)
    await pilot.press("y")


# ----------------------------------------------------------------------------
async def to_flag(pilot, app) -> None:
    await on_mail(pilot, app)
    await pilot.press("f")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("change", "method"),
    [
        (to_save, "filter.add.execute"),
        (to_deleted, "mail.delete.execute"),
        (to_flag, "mail.mark.execute"),
    ],
    ids=["save", "delete", "flag"],
)
async def test_a_change_is_sent_once(scene, pauses, change, method):
    """Check 21; a filter's changes are in ``test_filter_change``. Break:
    try a change again."""
    play = {to_save: scene.flow, to_flag: partial(mail_of, scene)}.get(
        change, partial(scenery, scene)
    )
    play(failures={method: [fails()]})

    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await change(pilot, app)
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert words[0] == f"The connection failed: {MAIL_WORDS}"
        assert "mailctl tried" not in words[1]
        assert sent(scene, method) == 1
        assert pauses.begun == []


# ----------------------------------------------------------------------------
async def test_the_check_is_made_once(scene, pauses):
    """Check 22. Break: ask it through the retries as a read."""
    scenery(scene, failures={"config.test": [fails()]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        app.push_screen(ConnectionCheck())
        await settle(pilot, lambda: sent(scene, "config.test") == 1)
        await quiet(pilot, app)

        assert sent(scene, "config.test") == 1
        assert pauses.begun == []


# ############################################################################
# Stopping
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_escape_in_a_pause(scene, pauses, size):
    """Checks 23, 25 and 27, in a search's results. Break: cancel nothing
    and wait for an answer, or let Escape leave the search."""
    scenery(scene, failures={"mail.search": [fails(3)]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await search(pilot, app)
        await idle(pilot, app)
        await quiet(pilot, app)
        mail = app.screen
        searched = mail.searched
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")

        # A key held during a wait says so, and the rest work.
        await pilot.press("a")
        await settle(
            pilot,
            lambda: "waiting for mailctl; Esc" in tip(app),
        )
        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert pauses.on("mail.search")

        await pilot.press("escape")
        await settle(pilot, lambda: tip(app) == STOPPED)
        await quiet(pilot, app)

        assert app.screen is mail
        assert mail.searched == searched
        assert sent(scene, "mail.search") == 3
        assert popups(app) == [] and not pauses.held
        assert retrying(app)[0] == 0


# ----------------------------------------------------------------------------
async def test_escape_in_a_try_that_then_fails(scene, pauses):
    """Check 24. The stub answers the cancelled request with its failure,
    as one already on its way. Break: word a read's failed connection as
    one that finished."""
    scenery(
        scene,
        failures={"mail.search": [fails(2)]},
        hold="mail.search",
        hold_from=3,
        hold_deaf=True,
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")
        pauses.go("mail.search")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await settle(pilot, lambda: retrying(app)[0] > 0)
        await pilot.press("escape")
        await settle(pilot, lambda: "Stopping: " in bottom(app))

        assert "retry" not in bottom(app)

        scene.release()
        await settle(pilot, lambda: tip(app) == STOPPED)
        await quiet(pilot, app)

        assert sent(scene, "mail.search") == 3
        assert popups(app) == [] and not pauses.held


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("read", ["folders", "list", "search"])
async def test_another_section_in_a_pause(scene, pauses, read):
    """Check 26. Break: leave the pause running, or read nothing on coming
    back."""
    method, first = {
        "folders": ("folder.list", 1),
        "list": ("mail.search", 1),
        "search": ("mail.search", 2),
    }[read]
    scenery(scene, failures={method: [fails(first, first)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        if read == "search":
            await on_mail(pilot, app)
            await find(pilot, app, "Archive")

        await pauses.reached(pilot, method)
        await on_filters(pilot, app)
        await quiet(pilot, app)

        assert not pauses.on(method)
        assert sent(scene, method) == first
        assert popups(app) == []

        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: bool(uids(app)))
        await settle(pilot, lambda: sent(scene, method) == first + 1)
        await idle(pilot, app)
        await quiet(pilot, app)

        assert popups(app) == []
        assert sent(scene, method) == first + 1


# ----------------------------------------------------------------------------
async def test_quitting_in_a_pause(scene, pauses):
    """Check 28. The pause is held, so quitting that waited it out would
    never end. Break: shield the pause from its worker's end."""
    scenery(scene, failures={"mail.search": [fails(2)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")
        await pilot.press("q")
        await settle(pilot, lambda: app.return_code is not None)

    assert app.return_code == 0
    assert sent(scene, "mail.search") == 2


# ############################################################################
# The popup
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "over"),
    [
        ("f10", MenuScreen),
        ("question_mark", KeyMapScreen),
        ("ctrl+p", CommandScreen),
    ],
)
async def test_the_popup_waits_for_what_is_open(scene, pauses, key, over):
    """Check 29. Break: open it over whatever is there."""
    scenery(scene, failures={"mail.search": [fails(2)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")
        await pilot.press(key)
        await reach(pilot, app, over)
        await pauses.run_out(pilot, "mail.search")
        await quiet(pilot, app)

        assert isinstance(app.screen, over)
        assert popups(app) == []

        await pilot.press("escape")
        heading, _ = await error_popup(pilot, app)

        assert heading == "Find mail"
        assert len(popups(app)) == 1


# ----------------------------------------------------------------------------
async def test_an_open_check_has_a_line_and_no_popup(scene, pauses):
    """Check 30. Break: keep the popup for when the check closes."""
    scenery(
        scene,
        config_test=CHECKED,
        failures={"mail.search": [fails(2)]},
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")
        app.push_screen(ConnectionCheck())
        await reach(pilot, app, CheckScreen)
        await quiet(pilot, app)
        await pauses.run_out(pilot, "mail.search")
        await settle(
            pilot,
            lambda: "cannot reach" in shown(app, "#check-failures"),
        )

        assert popups(app) == []

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert popups(app) == []


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize(
    ("host", "times"),
    [("mail.example.com", 1), (f"{'h' * 28}.example.com", 1), ("h", 2)],
    ids=["16", "40", "twice as long"],
)
async def test_the_longest_popup_keeps_its_buttons(
    scene, pauses, size, host, times
):
    """Checks 31 and 48. Break: let the box grow past the screen, or leave
    out the keys that scroll it."""
    words = " ".join([FILTER_WORDS.format(host=host)] * times)
    scenery(scene, failures={"filter.list": [fails(message=words)]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await pauses.run_out(pilot, "filter.list")
        _, said = await error_popup(pilot, app)

        assert said[0] == f"The connection failed: {words}"
        assert "mail server" not in " ".join(said)

        pane = app.screen.query_one(ScrollableContainer)
        box = app.screen.query_one("Vertical").region

        for button in app.screen.query(Button):
            assert button.region.height and button.region.bottom < box.bottom
            assert str(button.label) in screen_text(app)

        assert box.y >= 0 and box.bottom <= size[1]

        if times > 1:
            assert pane.max_scroll_y > 0

        await pilot.press("end")
        await settle(pilot, lambda: pane.scroll_y == pane.max_scroll_y)

        assert "tries again." in screen_text(app)
        assert app.focused is app.screen.query_one("#close")


# ############################################################################
# At the start, and side by side
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("closed", [True, False], ids=["closed", "open"])
@pytest.mark.parametrize("first", ["mail", "filters"])
async def test_both_servers_unreachable(scene, pauses, first, closed):
    """Checks 32 to 35. Break: open one for each server."""
    scenery(
        scene,
        failures={
            "folder.list": [fails()],
            "filter.list": [
                fails(message=FILTER_WORDS.format(host="mail.example.com"))
            ],
        },
    )
    app = scene.app()
    order = ["folder.list", "filter.list"]

    if first == "filters":
        order.reverse()

    async with app.run_test(size=(80, 24)) as pilot:
        for method in order:
            await pauses.reached(pilot, method)

        await pauses.run_out(pilot, order[0])
        heading, _ = await error_popup(pilot, app)

        assert heading == (
            "Read the folders" if first == "mail" else "Read the filters"
        )

        if closed:
            await pilot.press("escape")
            await reach(pilot, app, MailScreen)

        await pauses.run_out(pilot, order[1])
        await quiet(pilot, app)

        if first == "mail" and closed:
            assert popups(app) == []

        else:
            heading, _ = await error_popup(pilot, app)

            assert heading == "Read the folders"
            assert len(popups(app)) == 1

            await pilot.press("escape")
            await reach(pilot, app, MailScreen)
            await quiet(pilot, app)

            assert popups(app) == []

        await on_filters(pilot, app)
        words = " ".join(screen_text(app).split())

        assert "Couldn't read the filters" in words
        assert "Ctrl+R" in words
        assert popups(app) == []


# ----------------------------------------------------------------------------
@SIZES
async def test_the_first_read_of_the_filters(scene, pauses, size):
    """Checks 36 and 37. Break: say it on Mail, or leave the first read
    going beside the user's own."""
    scenery(scene, failures={"filter.list": [fails()]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await pauses.reached(pilot, "filter.list")
        await on_filters(pilot, app)
        await settle(
            pilot,
            lambda: (
                "Connection failed, retry 1 of 3; Ctrl+R starts again."
                in screen_text(app)
            ),
        )

        assert sent(scene, "filter.list") == 1

        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "filter.list", 2)
        await settle(pilot, lambda: retrying(app)[0] > 0)

        assert len(pauses.held) == 1
        assert sent(scene, "filter.list") == 2

        await pauses.run_out(pilot, "filter.list")
        heading, _ = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert heading == "Read the filters"
        assert len(popups(app)) == 1
        assert sent(scene, "filter.list") == 5

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await quiet(pilot, app)

        assert popups(app) == []


# ----------------------------------------------------------------------------
async def test_moving_through_messages_in_their_pauses(scene, pauses):
    """Checks 38 and 39. Break: leave a message's retries on once the
    highlight has moved, or open a popup for each that fails."""
    scenery(scene, failures={"mail.view": [fails(2)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        asked = 1

        for number in (1, 2, 3):
            await pilot.press("down" if number != 2 else "up")
            await pauses.reached(pilot, "mail.view", number)
            asked += 1

            assert len(pauses.held) == 1
            assert sent(scene, "mail.view") == asked

        await pauses.run_out(pilot, "mail.view")
        heading, _ = await error_popup(pilot, app)

        assert heading == "Open the message"
        assert sent(scene, "mail.view") == asked + 3

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("up")
        await pauses.reached(pilot, "mail.view", 6)
        await pauses.run_out(pilot, "mail.view")
        await settle(
            pilot,
            lambda: (
                tip(app)
                == "Couldn't open the message: no connection. Enter retries."
            ),
        )
        await quiet(pilot, app)

        assert popups(app) == []
        assert "cannot reach" in " ".join(screen_text(app).split())

        # A list read, the next failure opens one again.
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.view", 9)
        await pauses.run_out(pilot, "mail.view")
        heading, _ = await error_popup(pilot, app)

        assert heading == "Open the message"


# ############################################################################
# A login that was not accepted
# ############################################################################


# ----------------------------------------------------------------------------
def pair(refused: str) -> tuple[str, str]:
    """The method in a pause, and the other server's, ``refused``."""
    return (
        ("folder.list", "filter.list")
        if refused == "filter.list"
        else ("filter.list", "folder.list")
    )


# ----------------------------------------------------------------------------
def halted(answer: str, short: str) -> str:
    """What a read says that was not sent again after ``answer``."""
    if answer == "declined":
        return "No password given. Ctrl+R asks again."

    # The last two answers may not have been refusals.
    if answer in ("login sent", "not said"):
        return f"{short}: no connection. Ctrl+R retries."

    # mailctl read the password itself: no key asks for another (#529).
    if answer == "auth_failed":
        return "Login refused. Correct the password, then restart the TUI."

    return "Password can't be sent. Correct it, then restart the TUI."


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("answer", UNACCEPTED)
@pytest.mark.parametrize("refused", ["filter.list", "folder.list"])
async def test_a_login_not_accepted_stops_every_retry(
    scene, pauses, size, refused, answer
):
    """Checks 41, 42, 44 and 46: nothing more reaches either server until
    the user acts, whatever is opened and closed and wherever they go, and
    what was not read says why, then goes on saying that it was not.
    Break: stop only the server that refused, read anything by itself
    afterwards, or say "no connection" of a refusal."""
    waiting, other = pair(refused)
    scenery(
        scene,
        failures={
            waiting: [fails()],
            other: [fails(1, 1), fails(2, 2, **UNACCEPTED[answer])],
        },
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await pauses.reached(pilot, waiting)
        await pauses.reached(pilot, other)
        pauses.go(other)

        # A password declined has had its prompt, and opens no popup.
        if answer != "declined":
            await reach(pilot, app, ErrorScreen)

        await settle(pilot, lambda: not pauses.held)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])

        assert asked.count(waiting) == 1 and asked.count(other) == 2
        assert len(popups(app)) == (answer != "declined")

        if answer != "declined":
            await pilot.press("escape")

        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert popups(app) == []

        if waiting == "folder.list":
            assert tip(app) == halted(answer, "Couldn't read the folders")

            await pilot.press("tab")
            await quiet(pilot, app)

            assert "Couldn't" not in tip(app)

            refused = answer in ("auth_failed", "not ASCII", "not UTF-8")
            words = FOLDERS_REFUSED if refused else FOLDERS_UNREAD

            assert words in " ".join(shown(app, "#body").split())

        await on_filters(pilot, app)
        await quiet(pilot, app)

        if waiting == "filter.list":
            assert tip(app) == halted(answer, "Couldn't read the filters")
            assert "retry" not in bottom(app)

        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert scene.seen()["methods"] == asked

        if waiting == "folder.list":
            before = len(pauses.begun)
            await pilot.press("ctrl+r")
            await settle(pilot, lambda: len(pauses.begun) > before)
            await settle(pilot, lambda: retrying(app)[0] > 0)

            assert retrying(app)[0] == 1
            assert scene.seen()["methods"] == [*asked, waiting]


# ----------------------------------------------------------------------------
async def test_a_refusal_inside_the_check_stops_them_too(scene, pauses):
    """Check 42's last half. Break: look only at requests refused."""
    test = {
        **CHECKED["test"],
        "mail": {
            **CHECKED["test"]["mail"],
            "connected": False,
            "error": REFUSED,
        },
    }
    scenery(
        scene,
        config_test={**CHECKED, "test": test},
        failures={"folder.list": [fails(2)]},
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "folder.list")
        app.push_screen(ConnectionCheck())
        await settle(pilot, lambda: not pauses.held)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])

        assert asked.count("folder.list") == 2

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert popups(app) == []
        assert tip(app) == (
            "Login refused. Correct the password, then restart the TUI."
        )
        assert scene.seen()["methods"] == asked


# ----------------------------------------------------------------------------
async def test_a_retry_already_sent_is_cancelled(scene, pauses):
    """Check 43. The API answers one request at a time, so the retry held
    there would send the password next; here the filters' answer is handed
    to the app itself, the stub being busy with the one it holds. Break:
    end only the retries in a pause."""
    scenery(
        scene,
        failures={"folder.list": [fails()]},
        hold="folder.list",
        hold_from=2,
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot, lambda: app.filters is not None)
        await pauses.reached(pilot, "folder.list")
        pauses.go("folder.list")
        await settle(pilot, lambda: scene.seen().get("held") == "folder.list")
        held = app.screen.wait.call
        other = await app.client.send("filter.list", None, "")
        app.client._dispatch(
            {
                "id": other.ident,
                "error": {
                    "code": 1,
                    "message": "no",
                    "data": {"version": 2, "error": REFUSED},
                },
            }
        )

        with pytest.raises(retry.ApiError):
            await other.future

        await settle(pilot, lambda: bool(scene.params("$/cancelRequest")))

        assert scene.params("$/cancelRequest") == [{"id": held.ident}]

        await quiet(pilot, app)

        assert sent(scene, "folder.list") == 2
        assert popups(app) == []


# ----------------------------------------------------------------------------
async def test_a_password_accepted_reads_what_was_stopped(scene, pauses):
    """Check 45: refused once as typed, then accepted. Break: leave the
    stopped read out of what a login reads again."""
    scenery(
        scene,
        failures={
            "folder.list": [fails(1, 1)],
            "filter.list": [fails(1, 1)],
        },
        password_sha256=digest("".join(PASSWORD_KEYS)),
        password_from=2,
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await pauses.reached(pilot, "folder.list")
        await pauses.reached(pilot, "filter.list")
        pauses.go("filter.list")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, PasswordScreen)
                and bool(app.screen.refused)
            ),
        )

        assert not pauses.on("folder.list")
        assert sent(scene, "folder.list") == 1

        await pilot.press(*PASSWORD_KEYS, "enter")
        await settle(pilot, lambda: bool(uids(app)))
        await quiet(pilot, app)

        assert sent(scene, "folder.list") == 2
        assert popups(app) == []


# ----------------------------------------------------------------------------
async def test_a_tls_failure_stops_only_its_own_server(scene, pauses):
    """Check 47: one that says its login was not sent. Break: count it as a
    login not accepted."""
    scenery(
        scene,
        failures={
            "folder.list": [fails(1, 1)],
            "filter.list": [
                fails(1, 1),
                fails(2, code="tls_failed", message="not trusted"),
            ],
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await pauses.reached(pilot, "folder.list")
        await pauses.reached(pilot, "filter.list")
        pauses.go("filter.list")
        await reach(pilot, app, ErrorScreen)
        await quiet(pilot, app)

        assert pauses.on("folder.list")

        pauses.go("folder.list")
        await settle(pilot, lambda: bool(uids(app)))
        await quiet(pilot, app)

        assert sent(scene, "folder.list") == 2
        assert sent(scene, "filter.list") == 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("failed", ["filter.list", "folder.list"])
@pytest.mark.parametrize(
    "fields", [{"login_sent": True}, {}], ids=["sent", "not said"]
)
async def test_a_tls_failure_after_the_login_stops_every_retry(
    scene, pauses, failed, fields
):
    """One during the login may have sent the password, so neither server
    is asked again by itself, and it is not tried again itself (#591).
    Break: count only a connection failed so, or take a login that mailctl
    says nothing of for one not sent."""
    waiting, other = pair(failed)
    scenery(
        scene,
        failures={
            waiting: [fails()],
            other: [
                fails(1, 1),
                fails(2, code="tls_failed", message="cut", fields=fields),
            ],
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await pauses.reached(pilot, waiting)
        await pauses.reached(pilot, other)
        pauses.go(other)
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: not pauses.held)
        await quiet(pilot, app)

        assert not app.retries.may_send(retry.MAIL)
        assert not app.retries.may_send(retry.FILTER)
        assert sent(scene, waiting) == 1
        assert sent(scene, other) == 2


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("login_sent", [True, False], ids=["sent", "unsent"])
@pytest.mark.parametrize(
    ("act", "method", "tried"),
    [
        (
            to_deleted,
            "mail.delete.execute",
            "Couldn't delete it: no connection. Delete retries.",
        ),
        (
            to_moved,
            "mail.move.execute",
            "Couldn't move the message: no connection. m retries.",
        ),
    ],
    ids=["delete", "move"],
)
async def test_a_change_that_could_not_connect(
    scene, size, login_sent, act, method, tried
):
    """The list is read again by itself only where no login was sent: a
    login not accepted would be sent again. The tip row is whole at 60x20
    (#591). Break: read the list again whatever failed."""
    scenery(
        scene, failures={method: [fails(fields={"login_sent": login_sent})]}
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await act(pilot, app)
        await error_popup(pilot, app)
        await quiet(pilot, app)
        read = sent(scene, "mail.search")

        assert read == (1 if login_sent else 2)

        asked = list(scene.seen()["methods"])
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert tip(app) == tried

        if login_sent:
            assert scene.seen()["methods"] == asked


# ----------------------------------------------------------------------------
async def test_a_filter_change_whose_login_was_sent(scene):
    """Break: read the filters again after it, or say that they are."""
    scenery(
        scene,
        filters=five(),
        failures={"filter.disable.execute": [fails(fields={})]},
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await on_filters(pilot, app)
        await pilot.press("t")
        await settle(pilot, lambda: not isinstance(app.screen, FiltersScreen))
        await quiet(pilot, app)
        await pilot.press("y")
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await quiet(pilot, app)

        assert words[1] == (
            "Check the network. The change may have been made; Ctrl+R reads "
            "the filters again. Close this, then t tries again."
        )
        assert sent(scene, "filter.list") == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("open_first", [True, False], ids=["owed", "pause"])
async def test_a_popup_owed_goes_with_its_section(scene, pauses, open_first):
    """What ran out behind a menu is not told over another section, and is
    read again on coming back. Break: open it wherever the user went."""
    scenery(scene, failures={"mail.search": [fails(2, 5)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("ctrl+r")
        await pauses.reached(pilot, "mail.search")
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)

        if open_first:
            await pauses.run_out(pilot, "mail.search")
            await quiet(pilot, app)

        await app.action_section("filters")
        await reach(pilot, app, FiltersScreen)
        await quiet(pilot, app)
        before = sent(scene, "mail.search")

        assert popups(app) == [] and not pauses.held

        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: sent(scene, "mail.search") == before + 1)

        assert popups(app) == []


# ----------------------------------------------------------------------------
async def test_a_retry_gives_the_row_up_and_has_it_back(scene, pauses):
    """The folders being tried again, and a search meanwhile, which takes
    the row. Break: leave the row empty with a retry still to come."""
    scenery(scene, failures={"folder.list": [fails()]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await pauses.reached(pilot, "folder.list")
        await settle(pilot, lambda: retrying(app)[0] == 1)
        await find(pilot, app, "Lists")
        await settle(pilot, lambda: sent(scene, "mail.search") == 1)
        await settle(pilot, lambda: bool(uids(app)))
        await quiet(pilot, app)
        await settle(pilot, lambda: retrying(app)[0] == 1)

        assert pauses.on("folder.list")
        assert app.screen.wait.method == "folder.list"

        await pilot.press("escape")
        await settle(pilot, lambda: tip(app) == STOPPED)

        assert not pauses.held


# ----------------------------------------------------------------------------
async def test_an_api_that_ends_ends_the_pauses(scene, pauses):
    """What waits would be sent to the mailctl started next. Break: leave
    the pauses on once the API has ended."""
    scenery(
        scene,
        failures={"filter.list": [fails()]},
        die_on="mail.view",
        die_said="gone",
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot, lambda: isinstance(app.screen, StoppedScreen))
        await settle(pilot, lambda: not pauses.held)

        assert popups(app) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("read", ["more", "leave"])
async def test_the_key_named_after_no_connection(scene, pauses, read):
    """The tip row's key where the popup says how to go on in words of its
    own. Break: name no key, or ``Ctrl+R``."""
    first = 2 if read == "more" else 3
    failures = {"mail.search": [fails(first)]}

    if read == "more":
        scene_of(scene, failures=failures)

    else:
        scenery(scene, failures=failures)

    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await on_mail(pilot, app)

        if read == "more":
            await pilot.press("end")
            await quiet(pilot, app)
            await pilot.press("down")

        else:
            await find(pilot, app, sender="github")
            await settle(pilot, lambda: sent(scene, "mail.search") == 2)
            await idle(pilot, app)
            await quiet(pilot, app)
            await pilot.press("escape")

        await pauses.run_out(pilot, "mail.search")
        _, words = await error_popup(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert words[1].startswith("mailctl tried 4 times. Check the network.")
        assert tip(app) == (
            "Couldn't list more messages: no connection. Down retries."
            if read == "more"
            else "Couldn't leave the search: no connection. Esc retries."
        )
        assert sent(scene, "mail.search") == first + 3


# ----------------------------------------------------------------------------
async def test_a_move_of_the_list_whose_login_was_sent(scene):
    """Break: go on saying that the list is read again."""
    several(scene, failures={"mail.move.execute": [fails(fields={})]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await to_archive(pilot, app, MoveScopeScreen)
        await pilot.press("y")
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)
        read = sent(scene, "mail.search")

        assert words[1] == (
            "Check the network. Some of the messages may already have moved; "
            "Ctrl+R reads the list again. Close this, then M tries again."
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert sent(scene, "mail.search") == read


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refused", ["filter.list", "folder.list"])
async def test_a_refusal_counts_against_both_servers(refused):
    """The two share one password, so a server that answered before the
    other refused it is not read from by itself either, until it answers
    again. Break: count it against the server that refused alone."""
    retries = retry.Retries(lambda call: None)
    future = asyncio.get_running_loop().create_future()

    def answered(method: str, answer: object) -> None:
        retries.answered(Call(1, method, future, ""), answer)

    answered("folder.list", {})
    answered("filter.list", {})
    answered(refused, ApiError(1, "no", {"error": REFUSED}))

    assert not retries.may_send(retry.MAIL)
    assert not retries.may_send(retry.FILTER)

    answered("mail.search", {})

    assert retries.may_send(retry.MAIL)
    assert not retries.may_send(retry.FILTER)


# ############################################################################
# Nothing sends a refused password again but the user
# ############################################################################


# ----------------------------------------------------------------------------
async def refuse_the_filters(pilot, app) -> None:
    """On Filters, read them again, the login refused; the popup closed."""
    await on_filters(pilot, app)
    await pilot.press("ctrl+r")
    await reach(pilot, app, ErrorScreen)
    await pilot.press("escape")
    await reach(pilot, app, FiltersScreen)
    await quiet(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("form", ["result", "error"])
async def test_a_refusal_inside_a_rename(scene, form):
    """A rename goes on past a login refused part way, so its answer is no
    plain refusal. Break: count either answer as the password accepted, or
    read the folders after it, or the filters on going to them."""
    left = [{"folder": "Lists.GitHub", "subscribe": False}]
    checks = [
        {"text": "the account was read back", "passed": False, "detail": "no"}
    ]
    changes: dict = (
        {
            "folder_result": {
                "ok": False,
                "checks": checks,
                "subscriptions_not_attempted": left,
            }
        }
        if form == "result"
        else {
            "failures": {
                "folder.rename.execute": [
                    fails(
                        code="rename_interrupted",
                        message="the login was refused",
                        fields={"subscriptions_not_made": left},
                    )
                ]
            }
        }
    )
    folder_scenery(scene, **changes)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await quiet(pilot, app)
        await name_it(pilot, app, "e", "Code")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])

        assert asked[-1] == "folder.rename.execute"

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert tip(app) == (
            "Renamed, but the tree is out of date. Ctrl+R reloads."
            if form == "result"
            else "Couldn't rename it: mailctl refused."
        )

        await on_filters(pilot, app)
        await quiet(pilot, app)

        assert scene.seen()["methods"] == asked
        assert app.filters_stale

        # Read again by hand, they are out of date no more, so going to them
        # again reads nothing (#591). Break: leave the mark set.
        await pilot.press("ctrl+r")
        await settle(
            pilot,
            lambda: (
                scene.seen()["methods"] == [*asked, "filter.list"]
                and app.screen.wait is None
            ),
        )
        await quiet(pilot, app)
        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await on_filters(pilot, app)
        await quiet(pilot, app)

        assert scene.seen()["methods"] == [*asked, "filter.list"]


# ----------------------------------------------------------------------------
async def test_a_name_refused_before_a_rename_stops_nothing(scene):
    """Nothing was sent but the plan. Break: count every ``rename_`` code,
    whatever asked."""
    retries = retry.Retries(lambda call: None)
    future = asyncio.get_running_loop().create_future()
    refusal = {"code": "rename_same_name", "message": "no", "fields": {}}
    retries.answered(
        Call(1, "folder.rename.plan", future, ""),
        ApiError(1, "no", {"error": refusal}),
    )

    assert retries.may_send(retry.MAIL)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("read", ["folder.list", "mail.search"])
async def test_coming_back_to_mail_after_a_refusal(scene, pauses, size, read):
    """The read was stopped by leaving Mail, not by the refusal. Break:
    start it again on coming back."""
    scenery(
        scene,
        failures={
            read: [fails(1, 1)],
            "filter.list": [fails(1, 1), fails(2, 2, **REFUSED)],
        },
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await pauses.reached(pilot, "filter.list")
        await pauses.reached(pilot, read)
        await on_filters(pilot, app)
        await settle(pilot, lambda: not pauses.on(read))
        pauses.go("filter.list")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])
        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert scene.seen()["methods"] == asked
        assert tip(app) == RESTART_TIP

        if read == "folder.list":
            assert FOLDERS_REFUSED in " ".join(shown(app, "#body").split())

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: bool(uids(app)))


# ----------------------------------------------------------------------------
async def test_coming_back_to_filters_after_a_refusal(scene, pauses):
    """The same the other way round. Break: ask of the server that is not
    the section's, or not at all."""
    scenery(
        scene,
        failures={
            "filter.list": [fails(2, 2)],
            "folder.list": [fails(2, 2, **REFUSED)],
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await to_filters(pilot, app)
        await pauses.reached(pilot, "filter.list")
        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await pilot.press("ctrl+r")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])
        await on_filters(pilot, app)
        await quiet(pilot, app)

        assert scene.seen()["methods"] == asked
        assert tip(app) == RESTART_TIP

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: sent(scene, "filter.list") == 3)


# ----------------------------------------------------------------------------
async def test_the_pane_is_not_read_on_coming_back(scene, pauses, monkeypatch):
    """Break: read the message stopped by leaving Mail, a login refused
    since."""
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.01)
    scenery(
        scene,
        failures={
            "mail.view": [fails(2, 2)],
            "filter.list": [fails(2, 2, **REFUSED)],
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await to_message(pilot, app)
        await pauses.reached(pilot, "mail.view")
        await refuse_the_filters(pilot, app)
        await pilot.press("1")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: app.screen.follow_timer is None)
        await quiet(pilot, app)

        assert sent(scene, "mail.view") == 2
        assert MESSAGE_REFUSED in shown(app, "#body")

        await pilot.press("enter")
        await settle(pilot, lambda: bool(app.screen.message))

        assert sent(scene, "mail.view") == 3


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("into", "moves"),
    [([], ("up", "down", "up")), (["enter"], ("left", "right", "left"))],
    ids=["list", "pane"],
)
async def test_moves_after_a_refusal_read_nothing(
    scene, monkeypatch, into, moves
):
    """From the list, or going from message to message in the pane. Break:
    send the refused password with each move of the highlight."""
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.01)
    scenery(scene, failures={"mail.view": [fails(2, 2, **REFUSED)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press(*into, "right" if into else "down")
        await settle(pilot, lambda: "refused" in shown(app, "#body"))
        await quiet(pilot, app)

        for key in moves:
            await pilot.press(key)
            await settle(pilot, lambda: app.screen.follow_timer is None)
            await quiet(pilot, app)

            assert sent(scene, "mail.view") == 2
            assert MESSAGE_REFUSED in shown(app, "#body")

        await pilot.press("enter")
        await settle(pilot, lambda: bool(app.screen.message))
        await quiet(pilot, app)

        assert sent(scene, "mail.view") == 3

        # Accepted, so the pane follows the highlight again.
        await pilot.press("escape", "down")
        await settle(pilot, lambda: sent(scene, "mail.view") == 4)


# ----------------------------------------------------------------------------
async def test_an_answer_that_cannot_be_read(scene):
    """The task that reads mailctl's output outlives it, whoever waits is
    given it, and it counts as a login not accepted. Break: let what it
    raises end the task."""
    scenery(scene, config_test={"version": 2})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        given = await asyncio.wait_for(app.client.request("config.test"), 10)

        assert given == {"version": 2}
        assert not app.retries.may_send(retry.MAIL)
        assert not app.retries.may_send(retry.FILTER)

        await asyncio.wait_for(app.client.request("filter.list"), 10)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("ending", ["read", "ran out", "refused"])
async def test_the_first_read_s_line_goes_when_it_ends(
    scene, pauses, size, ending
):
    """Filters opened during the retries. Break: leave their line on the
    status row once they are over."""
    test = {
        **CHECKED["test"],
        "mail": {
            **CHECKED["test"]["mail"],
            "connected": False,
            "error": REFUSED,
        },
    }
    scenery(
        scene,
        config_test={**CHECKED, "test": test},
        failures={"filter.list": [fails(1, 1 if ending == "read" else None)]},
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await pauses.reached(pilot, "filter.list")
        await on_filters(pilot, app)
        await settle(pilot, lambda: "retry 1 of 3" in bottom(app))

        if ending == "read":
            pauses.go("filter.list")
            await settle(pilot, lambda: app.filters is not None)

        elif ending == "ran out":
            await pauses.run_out(pilot, "filter.list")
            await reach(pilot, app, ErrorScreen)
            await pilot.press("escape")

        else:
            app.push_screen(ConnectionCheck())
            await settle(pilot, lambda: not pauses.held)
            await quiet(pilot, app)
            await pilot.press("escape")

        await reach(pilot, app, FiltersScreen)
        await quiet(pilot, app)

        assert "retry" not in bottom(app)
        assert "Reading" not in bottom(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answer", UNACCEPTED)
def test_what_a_stopped_read_says_fits(answer):
    """Break: words longer than a 60-column row holds."""
    assert len(halted(answer, "Couldn't read the folders")) <= 58


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("delay", [0, 3])
async def test_an_open_message_is_not_marked_after_a_refusal(
    scene, monkeypatch, delay
):
    """Break: mark it read by itself, at once or as the countdown ends."""
    monkeypatch.setattr(screens, "COUNT_EVERY", 3600)
    keep_settings(mark_read_after=delay)
    mail_of(scene, failures={"filter.list": [fails(2, 2, **REFUSED)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        mail = app.mail_screen()

        if delay:
            await pilot.press("enter")
            await settle(pilot, lambda: mail.counting == delay)

        with pytest.raises(ApiError):
            await app.client.request("filter.list")

        if delay:
            for _ in range(delay):
                mail.count()

        else:
            await pilot.press("enter")

        await quiet(pilot, app)

        assert sent(scene, "mail.mark.plan") == 0
        assert not mail.counting

        # Asked for by its key, it is.
        await pilot.press("U")
        await settle(pilot, lambda: sent(scene, "mail.mark.execute") == 1)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "fields", "reads"),
    [
        ("auth_failed", {}, False),
        ("apply_stopped", {"cause": "auth_failed"}, False),
        ("apply_stopped", {"cause": "connection_failed"}, False),
        ("apply_stopped", {"cause": "tls_failed"}, False),
        ("apply_stopped", {"cause": "move_failed"}, True),
    ],
    ids=[
        "refused",
        "stopped by it",
        "stopped, unsure",
        "stopped at TLS",
        "stopped otherwise",
    ],
)
async def test_closing_an_apply_that_was_refused(scene, code, fields, reads):
    """An apply over several folders gives the cause in its fields. Break:
    read the folder again on closing it, or look only at the code."""
    scene.flow(
        apply_plans=[apply_plan()],
        failures={
            "filter.apply.execute": [
                fails(
                    code=code,
                    message="no",
                    fields=fields
                    and {**fields, "failed": "Lists", "done": [], "left": []},
                )
            ]
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await saved(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("end")
        await planned(pilot, app, scene)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])
        await pilot.press("escape")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        if reads:
            await settle(
                pilot, lambda: len(scene.seen()["methods"]) > len(asked)
            )

            return

        await quiet(pilot, app)

        assert scene.seen()["methods"] == asked
        refused = "auth_failed" in (code, fields and fields.get("cause"))

        if refused:
            assert tip(app) == RESTART_TIP

        else:
            assert tip(app).endswith("no connection. Ctrl+R retries.")


# ----------------------------------------------------------------------------
async def test_the_filter_form_after_a_refusal_reads_no_folders(scene):
    """Break: read them for Move it to each time the form opens."""
    scenery(scene, failures={"folder.list": [fails(**REFUSED)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await on_filters(pilot, app)
        await settle(pilot, lambda: app.filters is not None)
        await quiet(pilot, app)
        asked = list(scene.seen()["methods"])
        await pilot.press("a")
        await settle(pilot, lambda: isinstance(app.screen, AddScreen))
        await quiet(pilot, app)

        assert scene.seen()["methods"] == asked


# ----------------------------------------------------------------------------
async def test_a_refusal_between_two_reads_stops_the_second(scene):
    """A move of the list that failed part way reads the folders and then
    the list. Break: read the list whatever came of the folders."""
    several(
        scene,
        failures={
            "mail.move.execute": [
                fails(code="move_failed", message="no", fields=FAILED)
            ],
            "folder.list": [fails(2, **REFUSED)],
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await to_archive(pilot, app, MoveScopeScreen)
        read = sent(scene, "mail.search")
        await pilot.press("y")
        await settle(pilot, lambda: sent(scene, "folder.list") == 2)
        await quiet(pilot, app)

        assert sent(scene, "mail.search") == read


# ----------------------------------------------------------------------------
async def test_a_refusal_while_the_highlight_rests(scene, monkeypatch):
    """The read waits until the highlight has rested, and longer while the
    screen is busy. Break: look for a refusal only as the wait begins."""
    scenery(scene, failures={"filter.list": [fails(2, 2, **REFUSED)]})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        monkeypatch.setattr(screens, "FOLLOW_AFTER", 3600)
        mail = app.mail_screen()
        await pilot.press("down")
        await settle(pilot, lambda: mail.follow_timer is not None)

        with pytest.raises(ApiError):
            await app.client.request("filter.list")

        mail.follow_timer.stop()
        mail.read_shown()
        await quiet(pilot, app)

        assert sent(scene, "mail.view") == 1
        assert MESSAGE_REFUSED in shown(app, "#body")


# ############################################################################
# After a refused login, no key that sends the same password (#529)
# ############################################################################

RESTART = (
    "mailctl reads the password once, when it starts. Close this, correct "
    "the password, then quit with q and start the TUI again."
)
ASKS_AGAIN = "Close this, then Ctrl+R asks for the password again."
ASKS_TIP = "Login refused. Ctrl+R asks for the password again."
FILTERS_REFUSED = "The filters could not be read: login refused."
UNSENT = {
    "code": "credentials_not_ascii",
    "message": "the password holds a character outside ASCII",
    "fields": {"which": "password"},
}


# ----------------------------------------------------------------------------
def refused_always(scene, **how) -> None:
    """Every login refused, for a password mailctl did not ask for."""
    scenery(
        scene,
        failures={
            method: [fails(**(how or REFUSED))]
            for method in ("folder.list", "filter.list", "mail.search")
        },
    )


# ----------------------------------------------------------------------------
def recommends(app) -> list[str]:
    """What on the screen up now names a key that asks again."""
    return re.findall(
        r"tries again|retries|reads it|Ctrl\+R", screen_text(app)
    )


# ----------------------------------------------------------------------------
def test_529_2_the_tip_rows_fit():
    """58 columns. Break: word one longer."""
    for why in (retry.REFUSED, retry.UNSENDABLE):
        for asked in (False, True):
            assert len(halted_words("", why, "Ctrl+R", asked)) <= 58


# ----------------------------------------------------------------------------
def test_529_2_a_user_name_is_not_the_password():
    """A name that cannot be sent has the code a password has. Break: tell
    the user to correct the password."""

    def unsent(which: str) -> ApiError:
        error = {"code": "credentials_not_ascii", "fields": {"which": which}}

        return ApiError(1, "no", {"error": error})

    assert retry.refusal(unsent("password")) == retry.UNSENDABLE
    assert retry.refusal(unsent("username")) == ""


# ----------------------------------------------------------------------------
@SIZES
async def test_529_2_1_a_password_not_asked_for_names_no_key(scene, size):
    """Ruling 2, checks 1 and 2. Break: name Ctrl+R, or offer c, anywhere
    after the refusal, send anything without a key, or say otherwise the
    second time."""
    refused_always(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        for logins in (1, 2):
            _, words = await error_popup(pilot, app)
            await quiet(pilot, app)

            assert words == [f"mailctl refused: {REFUSED['message']}", RESTART]
            assert not app.screen.query("#check")
            assert sent(scene, "folder.list") == logins

            asked = list(scene.seen()["methods"])
            await pilot.press("c")
            await quiet(pilot, app)

            assert isinstance(app.screen, ErrorScreen)

            await pilot.press("escape")
            await reach(pilot, app, MailScreen)
            await quiet(pilot, app)

            assert tip(app) == RESTART_TIP
            assert FOLDERS_REFUSED in " ".join(shown(app, "#body").split())
            assert recommends(app) == []
            assert scene.seen()["methods"] == asked

            if logins == 1:
                await pilot.press("ctrl+r")

        await on_filters(pilot, app)
        await quiet(pilot, app)

        assert shown(app, "#filters-heading") == FILTERS_REFUSED
        assert FILTERS_REFUSED[12:] in " ".join(
            shown(app, "#filter-text").split()
        )
        assert recommends(app) == []
        assert scene.seen()["methods"] == asked


# ----------------------------------------------------------------------------
async def test_529_2_2_starting_again_with_it_corrected_gets_in(scene):
    """Ruling 2, check 2, and one refusal of the filters alone."""
    refused_always(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await error_popup(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("q")

    scenery(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)

        assert popups(app) == []


# ----------------------------------------------------------------------------
async def test_529_2_1_a_password_that_cannot_be_sent(scene):
    """Ruling 2. Break: say that the login was refused."""
    refused_always(scene, **UNSENT)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert words == [f"mailctl refused: {UNSENT['message']}", RESTART]

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await quiet(pilot, app)

        assert tip(app) == (
            "Password can't be sent. Correct it, then restart the TUI."
        )
        assert recommends(app) == []


# ----------------------------------------------------------------------------
async def test_529_2_1_a_message_and_a_change_name_no_key_either(scene):
    """Ruling 2: every place, whichever key it named. Break: leave Enter in
    the pane, or f on the tip row."""
    scenery(
        scene,
        capabilities={**CAPABILITIES, "mark": True},
        failures={
            "mail.view": [fails(2, **REFUSED)],
            "mail.mark.plan": [fails(**REFUSED)],
        },
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await pilot.press("down")
        await settle(pilot, lambda: "refused" in shown(app, "#body"))
        await quiet(pilot, app)

        assert "Correct the password, then restart the TUI." in " ".join(
            shown(app, "#body").split()
        )
        assert recommends(app) == []

        await pilot.press("f")
        _, words = await error_popup(pilot, app)

        assert words[1] == RESTART

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert tip(app) == RESTART_TIP

        await pilot.press("down")
        await settle(
            pilot,
            lambda: " ".join(shown(app, "#body").split()) == MESSAGE_REFUSED,
        )


# ----------------------------------------------------------------------------
async def test_529_2_1_a_change_that_may_have_been_made(scene):
    """Ruling 2. Break: say that Ctrl+R reads the filters again."""
    scenery(
        scene,
        filters=five(),
        failures={"filter.disable.execute": [fails(**REFUSED)]},
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await on_mail(pilot, app)
        await on_filters(pilot, app)
        await pilot.press("t")
        await settle(pilot, lambda: not isinstance(app.screen, FiltersScreen))
        await quiet(pilot, app)
        await pilot.press("y")
        _, words = await error_popup(pilot, app)

        assert words[1] == f"The change may have been made. {RESTART}"


# ----------------------------------------------------------------------------
async def test_529_2_3_a_password_typed_is_asked_for_again(scene):
    """Ruling 2, check 3: a wrong one brings the prompt back; one that
    worked and is refused later names Ctrl+R, which asks before any login
    is sent. Break: tell the two cases apart by the refusal alone."""
    scenery(
        scene,
        failures={"mail.view": [fails(2, 2, **REFUSED)]},
        password_sha256=digest("".join(PASSWORD_KEYS)),
        password_on=["folder.list", "mail.view"],
        source={"text": "Subject: x", "truncated": False, "omitted": 0},
        capabilities={**CAPABILITIES, "mark": True},
    )
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, PasswordScreen)
                and bool(app.screen.refused)
            ),
        )

        assert popups(app) == []

        await pilot.press(*PASSWORD_KEYS, "enter")
        await on_mail(pilot, app)
        await pilot.press("u")
        _, words = await error_popup(pilot, app)
        await quiet(pilot, app)

        assert words == [f"mailctl refused: {REFUSED['message']}", ASKS_AGAIN]
        assert app.screen.query("#check")

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert tip(app) == ASKS_TIP

        await pilot.press("ctrl+r")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS, "enter")
        await on_mail(pilot, app)


# ----------------------------------------------------------------------------
async def test_529_2_4_a_lost_connection_still_names_ctrl_r(scene):
    """Ruling 2, check 4. Break: take any failure for a refused login."""
    refused_always(scene, code="noop_failed", fields={})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        _, words = await error_popup(pilot, app)

        assert words[1].endswith("Close this, then Ctrl+R tries again.")
        assert app.screen.query("#check")

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert tip(app).endswith("no connection. Ctrl+R retries.")
        assert FOLDERS_UNREAD in " ".join(shown(app, "#body").split())
