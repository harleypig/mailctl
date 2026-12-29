"""The user's own editor for a reply's text (#540 - reply), with small
scripts as the editor. The numbers are the acceptance checks of
``clients/tui/design/reply.md``. The last test gives a real one a real
terminal; the others run theirs without, since Pilot has none to give."""

import contextlib
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import SIZE, reach, settle
from mailctl_tui import editor
from mailctl_tui.app import MailctlApp
from mailctl_tui.editor import EmptyTextScreen, KeptFileScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ReplyScreen
from reply_support import QUOTE, drawn, form_open, replying, rows
from test_bad_input import START, Terminal

BEFORE = "\n\n" + QUOTE


# ----------------------------------------------------------------------------
@pytest.fixture
def scripted(scene, monkeypatch, tmp_path):
    """The editor is a script whose body is given; what it was handed is
    under ``tmp_path``, and so is each file it is given."""
    monkeypatch.setattr(
        MailctlApp, "suspend", lambda _self: contextlib.nullcontext()
    )
    files = tmp_path / "files"
    files.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(files))
    monkeypatch.delenv("EDITOR", raising=False)
    replying(scene)

    def write(body: str) -> Path:
        script = tmp_path / "editor.sh"
        script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        script.chmod(0o700)
        monkeypatch.setenv("VISUAL", str(script))

        return files

    return write


# ----------------------------------------------------------------------------
async def test_the_text_comes_back(scene, scripted, tmp_path):
    """Check 19."""
    files = scripted(
        f'cp "$1" {tmp_path}/was\n'
        f'stat -c %a "$1" "$(dirname "$1")" > {tmp_path}/modes\n'
        'printf "new text\\n" > "$1"'
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("ctrl+e")
        await settle(pilot, lambda: form.written != BEFORE)
        assert form.written.rstrip("\n") == "new text"
        assert form.focused.id == "text"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert form.written == BEFORE

    assert (tmp_path / "was").read_text(encoding="utf-8") == BEFORE
    assert (tmp_path / "modes").read_text().split() == ["600", "700"]
    assert list(files.iterdir()) == []


# ----------------------------------------------------------------------------
async def test_an_emptied_file_is_asked_about(scene, scripted):
    """Checks 20 and 63."""
    files = scripted(': > "$1"')
    app: Any = scene.app()

    async with app.run_test(size=(40, 15)) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("ctrl+e")
        await reach(pilot, app, EmptyTextScreen)
        await pilot.pause()
        shown = drawn(app)
        assert "Use the empty text?" in shown
        assert "Use it  y" in shown
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert form.written == BEFORE
        await pilot.press("ctrl+e")
        await reach(pilot, app, EmptyTextScreen)
        await pilot.press("y")
        await reach(pilot, app, ReplyScreen)
        assert form.written == ""
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.screen is form
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert form.written == BEFORE

    assert "mail.reply.plan" not in scene.seen()["methods"]
    assert list(files.iterdir()) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("body", "says", "kept"),
    [
        ("exit 1", "ended with an error", None),
        ('printf changed > "$1"\nexit 1', "ended with an error", b"changed"),
        ("printf 'caf\\351' > \"$1\"", "not UTF-8", b"caf\xe9"),
        ('rm "$1"', "left no file", None),
        ("exit 0", "to wait: code --wait", None),
        ('printf "\\n" >> "$1"', "to wait: code --wait", None),
    ],
)
async def test_what_the_form_did_not_take(scene, scripted, body, says, kept):
    """Checks 21, 22 and 23."""
    files = scripted(body)
    app: Any = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("ctrl+e")

        if kept is None:
            await settle(pilot, lambda: says in form.note_words)
            assert list(files.iterdir()) == []

        else:
            await reach(pilot, app, KeptFileScreen)
            assert says in rows(app.screen, "kept-why")
            path = next(files.glob("*/reply.txt"))
            assert path.read_bytes() == kept
            await pilot.pause()
            shown = "".join(
                line.strip(" │") for line in drawn(app).splitlines()
            )
            assert str(path) in shown
            await pilot.press("enter")
            await reach(pilot, app, ReplyScreen)

        assert form.written == BEFORE


# ----------------------------------------------------------------------------
async def test_a_command_that_does_not_exist(scene, scripted, monkeypatch):
    """Check 22."""
    files = scripted("")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)

        for named, says in (
            ("no-such-editor --wait", "Can't start no-such-editor"),
            ("vi 'unclosed", "Can't start vi 'unclosed"),
        ):
            monkeypatch.setenv("VISUAL", named)
            await pilot.press("ctrl+e")
            await settle(pilot, lambda says=says: says in form.note_words)
            assert form.written == BEFORE

    assert list(files.iterdir()) == []


# ----------------------------------------------------------------------------
async def test_which_command_is_run(scene, scripted, monkeypatch, tmp_path):
    """Check 24."""
    scripted(f'printf "%s\\n" "$@" > {tmp_path}/given')
    script = os.environ["VISUAL"]
    monkeypatch.delenv("VISUAL")
    monkeypatch.setenv("EDITOR", f"{script} --wait")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("ctrl+e")
        await settle(pilot, (tmp_path / "given").exists)
        first, second = (tmp_path / "given").read_text().split()
        assert first == "--wait"
        assert second.endswith("reply.txt")
        monkeypatch.setenv("VISUAL", "other")
        assert editor.command() == "other"
        monkeypatch.delenv("VISUAL")
        monkeypatch.delenv("EDITOR")
        await pilot.press("ctrl+e")
        await settle(pilot, lambda: "$VISUAL or $EDITOR" in form.note_words)
        assert form.query_one(ReplyText).written == BEFORE


WITH_TERMINAL = (
    "import fcntl, os, sys, termios; "
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
    "os.execvp(sys.argv[1], sys.argv[1:])"
)


# ----------------------------------------------------------------------------
def drawn_rows(shown: bytes) -> str:
    """The furthest row and column the cursor was sent to, for a failure."""
    places = re.findall(rb"\x1b\[(\d+);(\d+)H", shown)
    rows = max((int(row) for row, _ in places), default=0)
    columns = max((int(column) for _, column in places), default=0)

    return f"row {rows}, column {columns}, in {len(shown)} bytes"


# ----------------------------------------------------------------------------
def test_ctrl_c_and_a_resize_while_it_is_open(scene, monkeypatch, tmp_path):
    """Check 25: the editor has the terminal, and Ctrl+C is its own."""
    import fcntl
    import struct
    import termios

    # Some builds of readline put the width and height in the environment
    # the test workers are started with, and there they outrank the
    # terminal's own, so no resize is ever seen.
    for name in ("TEXTUAL_DRIVER", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)

    script = tmp_path / "editor.sh"
    script.write_text(
        "#!/bin/sh\ntrap 'echo interrupted' INT\necho EDITING\n"
        f"while [ ! -e {tmp_path}/go ]; do sleep 0.1; done\n"
        'printf "from outside\\n" > "$1"\n',
        encoding="utf-8",
    )
    script.chmod(stat.S_IRWXU)
    monkeypatch.setenv("VISUAL", str(script))
    settings = tmp_path / "refresh.toml"
    settings.write_text("", encoding="utf-8")
    replying(scene)
    run = Terminal(
        [sys.executable, "-c", WITH_TERMINAL, *START],
        {"STUB_SCENE": str(scene.path)},
    )

    try:
        run.until("F10 menus")
        run.pause(2)
        run.type(b"/")
        run.pause()
        run.type(b"\x13")
        run.pause(2)
        run.type(b"\r")
        run.pause()
        run.type(b"r")
        run.until("Reply to ann@")
        run.pause()
        run.type(b"\x05")
        run.until("EDITING")
        before = scene.seen()["methods"]
        run.type(b"\x03")
        run.until("interrupted")
        fcntl.ioctl(
            run.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0)
        )
        time.sleep(0.5)
        assert run.process.poll() is None
        assert scene.seen()["methods"] == before
        run.shown = b""
        (tmp_path / "go").touch()
        run.until("from outside")
        # A row that the terminal did not have before. Not a line as wide as
        # it now is: one can be drawn in two parts.
        end = time.monotonic() + 20

        while b"\x1b[30;" not in run.shown:
            assert time.monotonic() < end, drawn_rows(run.shown)
            run.read(0.1)

        assert "stopped" not in run.text()

    finally:
        run.close()
