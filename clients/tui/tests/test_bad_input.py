"""Input that is not valid UTF-8, a fatal error (#666), and Textual's own
logs of what is typed (#725), on a real terminal: the TUI as a process of
its own on a pseudo-terminal, since Pilot never runs Textual's input thread
or prints what a crash prints.

A failure here never prints what the terminal showed, only its length: it
may hold what was typed.
"""

import contextlib
import fcntl
import json
import os
import pty
import re
import select
import shlex
import signal
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest
from conftest import SIZE, STUB, digest, reach, settle
from mailctl_tui import app
from mailctl_tui.badinput import Decoder, drop_bad_input
from textual import constants, events
from textual._xterm_parser import XTermParser
from textual.app import App
from textual.drivers import linux_driver
from textual.drivers.headless_driver import HeadlessDriver
from textual.widgets import Input

SECRET = "stub-Pa55-666"
HALF = SECRET[:6].encode()
AGAIN = "Some of the password was not valid text. Type it again."
FOLDERS = {"version": 2, "delimiter": ".", "folders": []}
DROPPED = "Dropped input that was not valid text."
STOPPED = "mailctl-tui stopped on an unexpected error"
STUB_API = shlex.join([sys.executable, str(STUB)])
START = [sys.executable, "-m", "mailctl_tui", "--api", STUB_API]

# The TUI with a password screen that fails when the password is sent, the
# password being in a local variable of the frame that failed.
FAILING = f"""
import sys
from mailctl_tui import app

def failing(self, event):
    typed = event.value
    {{raising}}

def closing_fails(exc):
    async def fail(self):
        raise exc
    app.MailctlApp.on_unmount = fail

app.PasswordScreen.on_input_submitted = failing
sys.exit(app.main(["--api", {STUB_API!r}]))
"""

# A terminal slow to take the sequence that leaves the TUI's own screen, so
# that an exit that does not wait for it always loses it.
SLOW_TO_LEAVE = """
import time
from textual.drivers import _writer_thread

class Slow:
    def __init__(self, file):
        self.file = file

    def write(self, text):
        if "1049l" in text:
            time.sleep(0.5)

        return self.file.write(text)

    def __getattr__(self, name):
        return getattr(self.file, name)

plain = _writer_thread.WriterThread.__init__
_writer_thread.WriterThread.__init__ = lambda self, file: plain(
    self, Slow(file)
)
"""

# Escape sequences: what the terminal is told, not what it shows.
CONTROL = re.compile(rb"\x1b(\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")


class Terminal:
    """``command`` running on a pseudo-terminal of a given size."""

    # ------------------------------------------------------------------------
    def __init__(self, command: list[str], env: dict, size=(80, 24), cwd=None):
        self.shown = b""
        self.fd, side = pty.openpty()
        fcntl.ioctl(
            side,
            termios.TIOCSWINSZ,
            struct.pack("HHHH", size[1], size[0], 0, 0),
        )
        self.process = subprocess.Popen(
            command,
            env={**os.environ, **env},
            cwd=cwd,
            stdin=side,
            stdout=side,
            stderr=side,
            start_new_session=True,
        )
        os.close(side)

    # ------------------------------------------------------------------------
    def read(self, seconds: float) -> bool:
        """Read what is there, waiting up to ``seconds`` for it. Returns
        whether the process may still write."""
        if not select.select([self.fd], [], [], seconds)[0]:
            return True

        # A read fails once the process has ended and its side is closed.
        with contextlib.suppress(OSError):
            if read := os.read(self.fd, 65536):
                self.shown += read

                return True

        return False

    # ------------------------------------------------------------------------
    def text(self) -> str:
        return CONTROL.sub(b"", self.shown).decode(errors="replace")

    # ------------------------------------------------------------------------
    def says(self, words: str) -> int:
        """How many times ``words`` were shown, so that an assertion that
        fails prints a number and not the text."""
        return self.text().count(words)

    # ------------------------------------------------------------------------
    def until(self, words: str) -> None:
        end = time.monotonic() + 20

        while words not in self.text():
            if not self.read(0.1) or time.monotonic() > end:
                pytest.fail(f"no {words!r} in {len(self.shown)} bytes shown")

    # ------------------------------------------------------------------------
    def type(self, keys: bytes) -> None:
        os.write(self.fd, keys)

    # ------------------------------------------------------------------------
    def pause(self, seconds: float = 0.7) -> None:
        """Let the TUI act on what was typed, reading what it shows."""
        end = time.monotonic() + seconds

        while time.monotonic() < end:
            self.read(0.05)

    # ------------------------------------------------------------------------
    def ended(self) -> int:
        """The exit status, the process given 20 seconds to end."""
        end = time.monotonic() + 20

        while self.read(0.1):
            if time.monotonic() > end:
                pytest.fail("still running")

        return self.process.wait(10)

    # ------------------------------------------------------------------------
    def close(self) -> None:
        # Kill the TUI. The stub is in a session of its own, out of reach of
        # this, and ends as its input does.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)

        self.process.wait()
        os.close(self.fd)


# ----------------------------------------------------------------------------
def test_the_stub_ends_with_its_input_at_a_password_prompt(scene):
    """Nothing else ends it: it is in a session of its own. Break: lose
    the end of the input in the prompt."""
    scene.flow(password_sha256=digest(SECRET))
    stub = subprocess.Popen(
        [sys.executable, str(STUB)],
        env={**os.environ, "STUB_SCENE": str(scene.path)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    asks = {"jsonrpc": "2.0", "id": 1, "method": "filter.list"}

    try:
        said, _ = stub.communicate(json.dumps(asks) + "\n", timeout=20)

    finally:
        stub.kill()
        stub.wait()

    assert "credentials.prompt" in said
    assert "password_declined" in said


# ----------------------------------------------------------------------------
@pytest.fixture
def terminal(scene, monkeypatch):
    """Start a TUI at the stub's password prompt."""
    monkeypatch.delenv("TEXTUAL_DRIVER", raising=False)
    # The folders are given so that no refusal's note holds the tip row.
    scene.flow(
        folders=FOLDERS,
        password_sha256=digest(SECRET),
    )
    started = []

    def start(
        command: list[str] = START,
        prompt: str = "Enter to send it",
        **options,
    ) -> Terminal:
        run = Terminal(command, {"STUB_SCENE": str(scene.path)}, **options)
        started.append(run)
        run.until(prompt)

        return run

    yield start

    for run in started:
        run.close()


# ----------------------------------------------------------------------------
def leaked(run: Terminal) -> list[str]:
    """What the terminal showed of a traceback or of what was typed, by
    name, never the text itself."""
    shown = run.text()
    signs = {
        "the password": SECRET,
        "the byte": "xff",
        "its position": "in position",
        "a traceback": "Traceback",
    }

    return [name for name, sign in signs.items() if sign in shown]


# ----------------------------------------------------------------------------
def sent(run: Terminal, scene) -> str:
    """The stub's word for whether it was sent ``SECRET``: ``matched`` if
    so."""
    end = time.monotonic() + 20

    while "password" not in scene.seen():
        if not run.read(0.1) or time.monotonic() > end:
            pytest.fail(f"none sent; {len(run.shown)} bytes shown")

    return scene.seen()["password"]


# ############################################################################
# A byte that is not UTF-8
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(80, 24), (60, 20)], ids=["80x24", "60x20"])
@pytest.mark.parametrize(
    "reads",
    [
        (b"ab", b"\xff", b"cd"),
        (b"\x1b[200~ab\xffcd\x1b[201~",),
        (b"\x1b[200~ab\xff", b"cd\x1b[201~"),
    ],
    ids=["typed", "pasted", "pasted-in-two-reads"],
)
def test_a_bad_byte_is_dropped_and_the_rest_arrives(
    terminal, scene, reads, size
):
    """Red, with the crash's own status, if a Textual release no longer
    takes the decoder ``drop_bad_input`` gives it."""
    scene.flow(folders=FOLDERS)
    run = terminal(size=size, prompt="INBOX")
    run.type(b"/")
    run.until("Add a match")
    run.pause()

    for read in reads:
        run.type(read)
        run.pause(0.2)

    # The form covers the tip row until the search closes it.
    run.type(b"\r")
    run.until(DROPPED)
    end = time.monotonic() + 20

    while "abcd" not in str(scene.params("mail.search")[-1]):
        assert run.read(0.1) and time.monotonic() < end

    run.type(b"\x11")
    assert run.ended() == 0
    assert leaked(run) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("gap", [0, 0.2], ids=["at-once", "apart"])
@pytest.mark.parametrize("size", [(80, 24), (60, 20)], ids=["80x24", "60x20"])
@pytest.mark.parametrize(
    "reads",
    [
        (HALF, b"\xff"),
        (HALF, b"\xe9", b"\r"),
        (HALF + b"\xe9\r",),
        (HALF, b"\x83Y", b"\r"),
        (b"\x1b[200~" + HALF + b"\xff" + HALF + b"\x1b[201~", b"\r"),
        (b"\x1b[200~" + HALF + b"\xe9\x1b[201~\r",),
        (b"\x1b[200~" + HALF + b"\xff", HALF + b"\x1b[201~", b"\r"),
    ],
    ids=[
        "typed",
        "latin-1-then-enter",
        "latin-1-and-enter",
        "shift-jis",
        "pasted",
        "pasted-with-enter",
        "pasted-in-two-reads",
    ],
)
def test_a_password_altered_is_not_sent(terminal, scene, reads, size, gap):
    """The field is cleared and the popup says so, each time; nothing of
    the altered one is in the next. ``gap`` is the time between the reads:
    with none, the TUI may read several as one."""
    run = terminal(size=size)

    for _ in range(2):
        before = run.says(AGAIN)

        for read in reads:
            run.type(read)
            run.pause(gap)

        run.type(b"\r")
        run.pause()

        assert "password" not in scene.seen()
        assert run.says(AGAIN) > before

    run.type(SECRET.encode() + b"\r")

    assert sent(run, scene) == "matched"
    run.type(b"\x11")
    assert run.ended() == 0
    assert leaked(run) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "read",
    [
        HALF + b"\xff",
        b"\x1b[200~" + HALF + b"\xff\x1b[201~",
        b"\x1b[200~" + HALF + b"\x1b[MC\xc8*\x1b[201~",
    ],
    ids=["typed", "pasted", "pasted-with-a-mouse-report"],
)
def test_the_field_is_cleared_without_enter(terminal, scene, read):
    """A password typed as soon as the popup asks for it again is accepted,
    with nothing left over in front of it."""
    run = terminal()
    run.type(HALF)
    run.type(read)
    run.until(AGAIN)
    run.type(SECRET.encode() + b"\r")

    assert sent(run, scene) == "matched"


# ----------------------------------------------------------------------------
async def test_enter_sends_nothing_after_a_drop_not_yet_shown(scene):
    """The count goes up as input is dropped, on another thread; an Enter
    handled before the field is cleared sends nothing."""
    scene.flow(folders=FOLDERS, password_sha256=digest(SECRET))
    tui = scene.app()

    async with tui.run_test(size=SIZE) as pilot:
        await reach(pilot, tui, app.PasswordScreen)
        await pilot.press(*HALF.decode())
        tui.drops += 1
        await pilot.press("enter")
        await pilot.pause()

        assert isinstance(tui.screen, app.PasswordScreen)
        assert not tui.screen.query_one(Input).value
        assert tui.screen.query_one("#altered").display

        await pilot.press(*SECRET, "enter")
        await settle(pilot, lambda: "password" in scene.seen())

    assert scene.seen()["password"] == "matched"


# ----------------------------------------------------------------------------
def test_the_dropped_notice_shows_once_a_run(scene, monkeypatch):
    tui = scene.app()
    said = []
    monkeypatch.setattr(tui, "notification", said.append)
    monkeypatch.setattr(type(tui), "screen", None)
    tui.input_dropped(1)
    tui.input_dropped(2)

    assert said == [DROPPED]
    assert len(DROPPED) <= 58


# ----------------------------------------------------------------------------
def heard(reads: list[bytes], dropped) -> list[str]:
    """What Textual's own parser makes of ``reads`` once decoded: each key,
    each paste's text after ``paste:``, and any other event's name."""
    decoder = Decoder(dropped)
    parser = XTermParser()
    found = []

    # The driver, too, gives the parser nothing where a read left nothing.
    for text in filter(None, map(decoder.decode, reads)):
        for event in parser.feed(text):
            if isinstance(event, events.Key):
                found.append(event.key)

            elif isinstance(event, events.Paste):
                found.append(f"paste:{event.text}")

            else:
                found.append(type(event).__name__)

    return found


PASTE, END = b"\x1b[200~", b"\x1b[201~"
MOUSE = b"\x1b[MC\xc8*"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reads", "keys", "dropped"),
    [
        ([b"ab"], ["a", "b"], []),
        (["\u00e9\u20ac".encode()], ["\u00e9", "euro_sign"], []),
        ([b"\xe2\x82", b"\xac"], ["euro_sign"], []),
        ([b"a", b"b\xffc", b"d"], ["a", "d"], [0]),
        ([b"\xe9", b"a", b"b"], ["b"], [0]),
        ([b"\x83Y"], [], [0]),
        ([b"\x9bA", b"\x8fP"], [], [0, 0]),
        ([b"\x1b[<35;20;5M"], ["MouseMove"], []),
        (
            [b"\x1b[M", b"\x1b[A", b"a"],
            ["circumflex_accent", "left_square_bracket", "M", "up", "a"],
            [],
        ),
        ([b"a" + MOUSE + b"b"], ["a", "b"], []),
        ([b"\x1b[MC\xc3\xa9b"], ["b"], []),
        ([MOUSE + MOUSE], [], []),
        ([MOUSE[:1], MOUSE[1:] + b"b"], ["b"], []),
        ([MOUSE[:2], MOUSE[2:] + b"b"], ["b"], []),
        ([MOUSE[:3], MOUSE[3:] + b"b"], ["b"], []),
        ([MOUSE[:5], MOUSE[5:] + b"b"], ["b"], []),
        ([PASTE + b"a\xffb" + END], ["paste:ab"], [1]),
        ([PASTE + b"a\xc3", b"\xa9" + END], ["paste:a\u00e9"], []),
        ([PASTE + b"a\xe9" + END + b"c"], ["paste:a", "c"], [1]),
        ([PASTE[:3], PASTE[3:] + b"a\xff" + END], ["paste:a"], [1]),
        ([PASTE + b"a\xff" + END[:4], END[4:]], ["paste:a"], [1]),
        (
            [PASTE + b"a" + END, PASTE + b"b\xff" + END],
            ["paste:a", "paste:b"],
            [2],
        ),
        ([PASTE + b"a" + MOUSE + b"b" + END], ["paste:ab"], [1]),
        ([b"\xff" + PASTE + b"a" + END], ["paste:a"], [0]),
        (
            [b"\xff" + PASTE[:4], PASTE[4:] + b"Yes\r" + END],
            ["paste:Yes\r"],
            [0],
        ),
        (
            [b"\xff" + PASTE[:1], PASTE[1:] + b"Yes\r" + END],
            ["paste:Yes\r"],
            [0],
        ),
    ],
    ids=[
        "ascii",
        "utf-8",
        "utf-8-in-two-reads",
        "bad",
        "bad-known-late",
        "shift-jis",
        "eight-bit-controls",
        "mouse-now",
        "mouse-begun-then-a-key",
        "old-mouse",
        "old-mouse-like-utf-8",
        "old-mouse-moving",
        "old-mouse-split-after-escape",
        "old-mouse-split-after-bracket",
        "old-mouse-split-after-m",
        "old-mouse-split-in-its-position",
        "paste",
        "paste-of-utf-8-in-two-reads",
        "paste-ending-badly",
        "paste-begun-in-two-reads",
        "paste-ended-in-two-reads",
        "second-paste",
        "old-mouse-in-a-paste",
        "bad-before-a-paste",
        "bad-before-a-paste-begun",
        "bad-before-a-paste-begun-at-its-escape",
    ],
)
def test_what_textual_is_given(monkeypatch, reads, keys, dropped):
    # On a slow machine, the default delay could run out between two reads
    # and split one sequence into two.
    monkeypatch.setattr(constants, "ESCAPE_DELAY", 20)
    calls = []

    assert heard(reads, calls.append) == keys
    assert calls == dropped


# ----------------------------------------------------------------------------
def test_a_report_begun_takes_nothing_typed_later(monkeypatch):
    """What follows ``ESC [ M`` is a position only while Textual, too,
    waits for the rest of it."""
    monkeypatch.setattr(constants, "ESCAPE_DELAY", 0)
    decoder = Decoder(lambda _paste: None)

    assert decoder.decode(b"\x1b[M") == "\x1b[M"
    assert decoder.decode(b"abc") == "abc"


# ----------------------------------------------------------------------------
def test_only_the_linux_driver_is_changed(monkeypatch):
    names = vars(linux_driver)
    # Put back afterwards, whatever this test does to it.
    kept = names["getincrementaldecoder"]
    monkeypatch.setitem(names, "getincrementaldecoder", kept)

    drop_bad_input(HeadlessDriver, lambda _: None)
    assert names["getincrementaldecoder"] is kept

    drop_bad_input(linux_driver.LinuxDriver, lambda _: None)
    assert names["getincrementaldecoder"] is not kept


# ----------------------------------------------------------------------------
def test_an_old_mouse_report_presses_no_key(terminal, scene):
    """The mouse moved past the 95th column, reported in the old form
    (Textualize/textual#6668), adds nothing to the password typed."""
    run = terminal()
    run.type(b"\x1b[MC\xc8*\x1b[MC\xc9+")
    run.type(SECRET.encode() + b"\r")

    assert sent(run, scene) == "matched"
    run.type(b"\x11")
    assert run.ended() == 0
    assert run.says(DROPPED) == run.says(AGAIN) == 0


# ############################################################################
# A fatal error
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raising", "kind"),
    [
        ('raise RuntimeError("it held " + typed)', " (RuntimeError)"),
        ("self.app.panic(typed)", "."),
        (
            "error = RuntimeError(typed); "
            "error.__rich__ = lambda: typed; raise error",
            " (RuntimeError)",
        ),
        (
            "closing_fails(OSError(typed)); self.app.exit()",
            " (OSError)",
        ),
        (
            "closing_fails(OSError(typed)); raise RuntimeError(typed)",
            " (",
        ),
        ("raise KeyboardInterrupt(typed)", " (KeyboardInterrupt)"),
        ("raise SystemExit(typed)", " (SystemExit)"),
    ],
    ids=[
        "raised",
        "panic",
        "drawn-by-itself",
        "while-quitting",
        "raised-then-while-closing",
        "interrupted",
        "system-exit",
    ],
)
def test_a_fatal_error_shows_nothing_typed_and_exits_1(
    terminal, raising, kind
):
    """Red if Textual no longer handles a raised error through the methods
    ``MailctlApp`` overrides. Textual's versions print every local
    variable."""
    run = terminal(
        [sys.executable, "-c", FAILING.replace("{raising}", raising)]
    )
    run.type(SECRET.encode() + b"\r")
    status = run.ended()

    assert leaked(run) == []
    assert status == 1
    assert run.says(STOPPED + kind) == 1

    # Said on the screen the user is left with, not on the TUI's own.
    closed = run.shown.rfind(b"\x1b[?1049l")
    assert run.shown.rfind(b"\x1b[?1049h") < closed
    assert closed < run.shown.rfind(STOPPED.encode())


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "then",
    ["self.app.exit()", "raise RuntimeError(typed)"],
    ids=["quitting", "after-an-error"],
)
def test_an_error_while_closing_still_leaves_the_screen(terminal, then):
    """The terminal is back on the user's own screen before the line naming
    the error is printed (#696). Break: print it without waiting for the
    TUI's output and this goes red."""
    failing = FAILING.replace(
        "{raising}", f"closing_fails(OSError(typed)); {then}"
    )
    run = terminal([sys.executable, "-c", SLOW_TO_LEAVE + failing])
    run.type(SECRET.encode() + b"\r")

    assert run.ended() == 1
    assert leaked(run) == []

    closed = run.shown.rfind(b"\x1b[?1049l")
    assert 0 < closed < run.shown.rfind(STOPPED.encode())


# ----------------------------------------------------------------------------
def test_an_error_before_the_interface_opens_says_one_line(
    monkeypatch, capsys
):
    def failing(_command):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(app, "MailctlApp", failing)

    assert app.main([]) == 1
    said = capsys.readouterr().err == f"{STOPPED} (RuntimeError).\n"
    assert said


# ----------------------------------------------------------------------------
def test_a_textual_without_the_method_overridden_is_refused(
    monkeypatch, capsys
):
    """With such a Textual, a crash would print every local variable."""
    monkeypatch.delattr(App, "_fatal_error")
    monkeypatch.setattr(app, "MailctlApp", None)

    assert app.main([]) == 1
    assert capsys.readouterr().err == (
        "mailctl-tui: the installed version of the Textual library is "
        "not supported; reinstall mailctl-tui.\n"
    )


# ############################################################################
# Textual's own logs of what is typed
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "command",
    [
        START,
        [
            str(Path(sys.executable).with_name("mailctl-tui")),
            "--api",
            STUB_API,
        ],
    ],
    ids=["module", "installed-command"],
)
@pytest.mark.parametrize("paste", [False, True], ids=["typed", "pasted"])
@pytest.mark.parametrize(
    ("name", "value"),
    [("TEXTUAL_DEBUG", "1"), ("TEXTUAL_LOG", "events.log")],
)
def test_no_file_gets_what_is_typed(
    terminal, scene, tmp_path, monkeypatch, name, value, paste, command
):
    """#725: Textual logs each key and paste to a file where the
    environment asks it to. No file at all may be made, whatever its name:
    a log splits the password over its lines, so a search for the word
    would miss it, and a later Textual may write another file."""
    work = tmp_path / "work"
    work.mkdir()

    for place in ("HOME", "TMPDIR"):
        monkeypatch.setenv(place, str(work))

    monkeypatch.setenv(name, value)
    run = terminal(command, cwd=work)
    typed = SECRET.encode()
    run.type(b"\x1b[200~" + typed + b"\x1b[201~" if paste else typed)
    run.pause(0.2)
    run.type(b"\r")

    assert sent(run, scene) == "matched"
    run.type(b"\x11")
    assert run.ended() == 0
    assert [str(p.relative_to(work)) for p in work.rglob("*")] == []


# ----------------------------------------------------------------------------
def test_the_package_turns_the_logs_off_before_textual_is_imported():
    """Textual reads two of the three as it is imported, so the package has
    to remove them first. Break: remove them in ``app.main``."""
    script = """
import os, sys
import mailctl_tui
print("textual" in sys.modules, sorted(set(os.environ) & set(sys.argv[1:])))
from mailctl_tui import app
from textual import constants
print(constants.DEBUG, constants.LOG_FILE, sorted(app.MailctlApp([]).features))
"""
    logs = {"TEXTUAL": "devtools", "TEXTUAL_DEBUG": "1", "TEXTUAL_LOG": "log"}
    run = subprocess.run(
        [sys.executable, "-c", script, *logs],
        env={**os.environ, **logs},
        capture_output=True,
        text=True,
        check=True,
    )

    assert run.stdout.splitlines() == ["False []", "False None []"]
