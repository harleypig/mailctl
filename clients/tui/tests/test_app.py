"""The filter list, the password, alerts and starting, driven with
Textual's Pilot against the stub API.

Each test starts the stub as a real child process, so the TUI's framing,
its reader, and its answers to the API's requests are the ones a user
runs.
"""

import fcntl
import gc
import os
import pty
import select
import shlex
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest
from conftest import FILTERS, SIZE, STUB, digest, reach, settle
from mailctl_tui.app import MailctlApp, PasswordScreen, StoppedScreen
from mailctl_tui.sections import FiltersScreen
from rich.text import Text
from textual.containers import VerticalScroll
from textual.widgets import DataTable, Input, RichLog, Static

# The account ``initialize`` names, which the header shows once answered.
ACCOUNT = "pty-account"

ALERT = {
    "version": 2,
    "alert": {
        "channel": "mail",
        "kind": "alert",
        "text": "Maintenance tonight at 22:00 UTC",
    },
}


# ----------------------------------------------------------------------------
async def to_filters(pilot, app) -> None:
    """Go to the Filters section; the TUI opens on Mail."""
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)


# ----------------------------------------------------------------------------
# Wide enough that no cell of these lists is cut, so a cell reads as the
# document has it; cutting is tested in test_legibility.py.
WIDE = (240, 40)


# ----------------------------------------------------------------------------
def cells(app) -> list[list[str]]:
    """Each row's cells as the characters shown. A cell must be plain
    ``Text``: a str would be read as markup, and a span is a style the
    server's text put there."""
    table = app.screen.query_one("#filters", DataTable)
    rows = [table.get_row_at(row) for row in range(table.row_count)]

    for row in rows:
        for cell in row:
            assert isinstance(cell, Text) and not cell.spans, repr(cell)

    return [[cell.plain for cell in row] for row in rows]


# ----------------------------------------------------------------------------
def shown(app, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


# ----------------------------------------------------------------------------
async def test_lists_the_filters_as_the_document_has_them(scene):
    scene.write(capabilities={}, filters=FILTERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

        assert cells(app) == [
            [
                "1",
                "all-lists",
                "To contains '@lists.example.com'",
                "files the message into a folder; stops",
                "stop",
            ],
            [
                "2",
                "announce",
                "To contains 'announce@lists.example.com' AND "
                "Subject is 'news' | 'update'",
                "files the message into a folder",
                "disabled",
            ],
        ]
        assert "Filter set 'managesieve': 2 filter(s)" in shown(app, "#status")
        assert "! 'announce' never runs -- 'all-lists' carries stop" in (
            shown(app, "#findings")
        )

    assert scene.seen()["methods"][:2] == ["initialize", "filter.list"]


# ----------------------------------------------------------------------------
async def test_all_findings_can_be_read_in_a_short_terminal(scene):
    items = [
        {"certainty": "certain", "narrow": f"filter-{i}", "reason": "test"}
        for i in range(1, 13)
    ]
    scene.write(capabilities={}, filters={**FILTERS, "findings": items})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: "filter-12" in shown(app, "#findings"))
        box = app.screen.query_one("#findings-pane", VerticalScroll)
        assert box.max_scroll_y > 0
        assert box.show_vertical_scrollbar
        assert "12 filters can never fire" in shown(app, "#findings")

        await pilot.press("tab")
        assert box.has_focus
        await pilot.press("end")
        await settle(pilot, lambda: box.scroll_y == box.max_scroll_y)


# ----------------------------------------------------------------------------
async def test_repeated_findings_are_not_counted_as_distinct_filters(scene):
    items = [{"certainty": "certain", "narrow": "repeated"}] * 12
    scene.write(capabilities={}, filters={**FILTERS, "findings": items})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: "repeated" in shown(app, "#findings"))
        assert "12 filter findings:" in shown(app, "#findings")


# ----------------------------------------------------------------------------
async def test_two_findings_fit_without_a_scrollbar(scene):
    items = [
        {"certainty": "certain", "narrow": f"filter-{i}", "reason": "test"}
        for i in range(1, 3)
    ]
    scene.write(capabilities={}, filters={**FILTERS, "findings": items})
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: "filter-2" in shown(app, "#findings"))
        box = app.screen.query_one("#findings-pane", VerticalScroll)
        assert box.max_scroll_y == 0
        assert not box.show_vertical_scrollbar
        assert shown(app, "#findings").startswith(
            "Filters that cannot fire where they are:"
        )


# ----------------------------------------------------------------------------
async def test_what_a_filter_does_is_its_steps_never_its_actions(scene):
    """``actions`` are the host's own words and never shown; ``steps`` are
    worded here, an unknown action's own name escaped. A document from an
    API without ``steps`` shows the column empty. Break: word the column
    from ``actions`` and this goes red."""
    item = {
        **FILTERS["filters"][0],
        "actions": ["fileinto", "addflag", "vnd.x\x1b"],
        "steps": [
            {"kind": "file", "argument": "INBOX.Lists", "creates": True},
            {"kind": "flag", "argument": "\\Seen", "creates": False},
            {"kind": "other", "argument": "vnd.x\x1b", "creates": False},
        ],
    }
    older = {key: value for key, value in item.items() if key != "steps"}
    scene.write(
        capabilities={},
        filters={**FILTERS, "filters": [item, older], "findings": []},
    )
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

        assert [row[3] for row in cells(app)] == [
            "files the message into 'INBOX.Lists', creating it if it is "
            "missing; adds the flag \\Seen; does 'vnd.x\\x1b'",
            "",
        ]


# ----------------------------------------------------------------------------
async def test_an_empty_filter_set_says_so(scene):
    scene.write(
        capabilities={},
        filters={**FILTERS, "filters": [], "findings": []},
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: "No filters" in shown(app, "#status"))

        assert cells(app) == []
        assert shown(app, "#status") == (
            "No filters yet in filter set 'managesieve'. 1 finds a message "
            "to make one from."
        )
        assert shown(app, "#findings") == ""


# ----------------------------------------------------------------------------
async def test_server_text_is_neither_markup_nor_control(scene):
    """A filter named like markup, or holding an escape sequence, is shown
    as the characters it is: neither styles nor reaches the terminal.

    Break: hand the name to the table as a str (markup) or drop
    ``one_line`` (the escape survives) and this goes red."""
    hostile = {**FILTERS["filters"][0], "name": "[bold red]x[/]\x1b[2Jy"}
    scene.write(
        capabilities={},
        filters={**FILTERS, "filters": [hostile], "findings": []},
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 1)

        assert cells(app)[0][1] == "[bold red]x[/]\\x1b[2Jy"


# ----------------------------------------------------------------------------
async def test_a_server_alert_is_shown_as_it_arrives(scene):
    scene.write(capabilities={}, filters=FILTERS, alerts=[ALERT])
    app = scene.app()

    words = "Alert from the mail server: Maintenance tonight at 22:00 UTC"

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: bool(app.alerts))

        assert shown(app, "Notice") == words

        await to_filters(pilot, app)
        log = app.screen.query_one("#alerts", RichLog)

        assert log.has_class("shown")
        assert [line.text for line in log.lines] == [words]


# ----------------------------------------------------------------------------
async def test_no_alert_keeps_the_alert_panel_hidden(scene):
    scene.write(capabilities={}, filters=FILTERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

        assert not app.screen.query_one("#alerts", RichLog).has_class("shown")
        assert not app.screen.query_one("Notice").has_class("shown")


# ----------------------------------------------------------------------------
async def test_the_password_is_asked_masked_and_kept_nowhere(scene):
    """The prompt is a masked field; the answer reaches the API, and
    afterwards no object the app holds has it.

    The password is typed one key at a time and never held whole by this
    test, so a string found whole afterwards is one the app kept. Break:
    keep it on the app (``self.last = password``) and this goes red."""
    keys = list("tui-Pa55-9f2c")
    scene.write(
        capabilities={},
        filters=FILTERS,
        password_sha256=digest("".join(keys)),
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)

        field = app.screen.query_one(Input)

        assert field.password is True

        await pilot.press(*keys)
        await pilot.press("enter")
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

        gc.collect()
        whole = "".join(keys)
        holders = [
            type(obj).__name__
            for obj in gc.get_objects()
            if isinstance(obj, dict | list | tuple | set)
            and obj is not keys
            and _holds(obj, whole)
        ]
        del whole

        assert holders == []

    assert scene.seen()["password"] == "matched"


# ----------------------------------------------------------------------------
def _holds(container, value: str) -> bool:
    items = container.values() if isinstance(container, dict) else container

    try:
        return any(isinstance(item, str) and item == value for item in items)

    except RuntimeError:
        # A container another thread resized mid-scan; not ours.
        return False


# ----------------------------------------------------------------------------
async def test_a_declined_prompt_is_answered_as_declined(scene):
    """A declined prompt is worded by its code, naming the key that asks
    again, and that key does (D17). Break: word it from the message and
    this goes red."""
    scene.write(capabilities={}, filters=FILTERS, password_sha256=digest("x"))
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press("escape")
        await to_filters(pilot, app)
        await settle(pilot, lambda: "No password" in shown(app, "#status"))

        assert cells(app) == []
        assert shown(app, "#status") == "No password given. Ctrl+R asks again."
        assert scene.seen()["password"] == "declined"

        await pilot.press("ctrl+r")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"x", "enter")
        await settle(pilot, lambda: len(cells(app)) == 2)

    assert scene.seen()["password"] == "matched"


# ----------------------------------------------------------------------------
async def test_an_api_that_will_not_start_is_reported(tmp_path):
    """On the "mailctl stopped" screen, with its cause (section 3.10)."""
    app = MailctlApp([str(tmp_path / "no-such-api")])

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, StoppedScreen)

        assert "could not start" in shown(app, "#cause")


# ----------------------------------------------------------------------------
async def test_settle_on_an_api_that_has_ended_fails_fast_saying_why(scene):
    """A stub that dies fails the wait at once, with its exit status and
    its stderr, not as ``settle``'s timeout (#497): a scene that does not
    parse kills the stub as it starts."""
    scene.path.write_text("{not json", encoding="utf-8")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        started = time.monotonic()

        with pytest.raises(AssertionError) as failed:
            await settle(pilot, lambda: bool(app.capabilities))

        took = time.monotonic() - started

    assert "exit 1" in str(failed.value)
    assert "JSONDecodeError" in str(failed.value)
    # The timeout is 200 tries of 0.05 s; the grace after an exit is one
    # second of them.
    assert took < 5, took


# ----------------------------------------------------------------------------
def drain(terminal: int, until: bytes, seconds: float) -> bytes:
    """What the app wrote to the terminal, read until ``until`` has been
    seen, the app has closed the terminal, or ``seconds`` have passed."""
    seen = b""
    deadline = time.monotonic() + seconds

    while (left := deadline - time.monotonic()) > 0:
        if until and until in seen:
            break

        ready, _, _ = select.select([terminal], [], [], left)

        if not ready:
            break

        try:
            chunk = os.read(terminal, 65536)

        except OSError:  # EIO: every process holding the terminal ended
            break

        if not chunk:
            break

        seen += chunk

    return seen


# ----------------------------------------------------------------------------
def test_starts_in_a_real_terminal_and_quits(scene):
    """``mailctl-tui`` as a user starts it: its own entry point, in a
    terminal, not under Pilot. Pilot never hit the startup crash a real
    terminal did (#569), a first screen mounting before it was on the
    stack, so this is the one test of that path: the first screen is
    drawn and shows the API's answer, Ctrl+Q quits, and the exit status
    is 0."""
    scene.flow(provider=ACCOUNT)

    terminal, attached = pty.openpty()
    columns, rows = SIZE
    fcntl.ioctl(
        attached, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0)
    )

    # The entry point installed beside this Python, as a user runs it.
    entry = Path(sys.executable).with_name("mailctl-tui")
    api = shlex.join([sys.executable, str(STUB)])
    env = {**os.environ, "STUB_SCENE": str(scene.path), "TERM": "xterm"}

    process = subprocess.Popen(
        [str(entry), "--api", api],
        stdin=attached,
        stdout=attached,
        stderr=attached,
        env=env,
        start_new_session=True,
    )

    os.close(attached)

    try:
        # The section bar is drawn as the screen mounts, before the API
        # has answered; the account in the header only once it has.
        shown = drain(terminal, ACCOUNT.encode(), 30)
        os.write(terminal, b"\x11")  # Ctrl+Q
        shown += drain(terminal, b"", 10)
        status = process.wait(timeout=10)

    finally:
        if process.poll() is None:
            process.kill()
            process.wait()

        os.close(terminal)

    said = shown.decode("utf-8", "replace")[-2000:]

    assert ACCOUNT.encode() in shown, said
    assert status == 0, said
