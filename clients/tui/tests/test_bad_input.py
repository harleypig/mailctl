"""Input that is not valid UTF-8, and a fatal error, on a real terminal
(#666): the TUI as a process of its own on a pseudo-terminal, since Pilot
never runs Textual's input thread or prints what a crash prints.

A failure here never prints what the terminal showed, only its length: it
may hold what was typed.
"""

import contextlib
import fcntl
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

import pytest
from conftest import STUB, digest
from mailctl_tui.badinput import Decoder, drop_bad_input
from textual.drivers import linux_driver
from textual.drivers.headless_driver import HeadlessDriver

SECRET = "stub-Pa55-666"
DROPPED = "Dropped input that was not valid text."
STOPPED = "mailctl-tui stopped on an unexpected error"
STUB_API = shlex.join([sys.executable, str(STUB)])
START = [sys.executable, "-m", "mailctl_tui", "--api", STUB_API]

# The TUI, its password screen failing as it is sent, with the password in
# a local variable of the frame that failed.
FAILING = f"""
import sys
from mailctl_tui import app

def failing(self, event):
    typed = event.value
    {{raising}}

app.PasswordScreen.on_input_submitted = failing
sys.exit(app.main(["--api", {STUB_API!r}]))
"""

# Escape sequences: what the terminal is told, not what it shows.
CONTROL = re.compile(rb"\x1b(\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")


class Terminal:
    """``command`` running on a pseudo-terminal of a given size."""

    # ------------------------------------------------------------------------
    def __init__(self, command: list[str], env: dict, size=(80, 24)):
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
            stdin=side,
            stdout=side,
            stderr=side,
            start_new_session=True,
        )
        os.close(side)

    # ------------------------------------------------------------------------
    def read(self, seconds: float) -> bool:
        """Read what is there, waiting ``seconds`` for some; whether the
        process may still write."""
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
    def until(self, words: str) -> None:
        end = time.monotonic() + 20

        while words not in self.text():
            if not self.read(0.1) or time.monotonic() > end:
                pytest.fail(f"no {words!r} in {len(self.shown)} bytes shown")

    # ------------------------------------------------------------------------
    def type(self, keys: bytes) -> None:
        os.write(self.fd, keys)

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
        # The TUI and the stub it started, which outlives a TUI killed.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)

        self.process.wait()
        os.close(self.fd)


# ----------------------------------------------------------------------------
@pytest.fixture
def terminal(scene, monkeypatch):
    """Start a TUI at the stub's password prompt."""
    monkeypatch.delenv("TEXTUAL_DRIVER", raising=False)
    # The folders are given so that no refusal's note holds the tip row.
    scene.flow(
        folders={"version": 2, "delimiter": ".", "folders": []},
        password_sha256=digest(SECRET),
    )
    started = []

    def start(command: list[str] = START, **options) -> Terminal:
        run = Terminal(command, {"STUB_SCENE": str(scene.path)}, **options)
        started.append(run)
        run.until("Enter to send it")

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
    """Whether the password the stub was sent is ``SECRET``, in its word."""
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
    ("before", "after"),
    [(b"", b""), (b"\x1b[200~", b"\x1b[201~")],
    ids=["typed", "pasted"],
)
def test_a_bad_byte_is_dropped_and_the_rest_arrives(
    terminal, scene, before, after, size
):
    """Red, with the crash's own status, if a Textual release no longer
    takes the decoder ``drop_bad_input`` gives it."""
    run = terminal(size=size)
    good = SECRET.encode()
    run.type(before + good[:4] + b"\xff" + good[4:] + after)
    run.until(DROPPED)
    run.type(b"\r")

    assert sent(run, scene) == "matched"
    run.type(b"\x11")
    assert run.ended() == 0
    assert leaked(run) == []


# ----------------------------------------------------------------------------
def test_it_is_said_once_a_run(scene, monkeypatch):
    app = scene.app()
    said = []
    monkeypatch.setattr(app, "notification", said.append)
    app.input_dropped()
    app.input_dropped()

    assert said == [DROPPED]
    assert len(DROPPED) <= 58


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reads", "text", "dropped"),
    [
        ([b"plain"], "plain", 0),
        (["é€😀".encode()], "é€😀", 0),
        ([b"\xe2\x82", b"\xac"], "€", 0),
        ([b"ab\xffcd"], "abcd", 1),
        ([b"a\xff\xfeb"], "ab", 1),
        ([b"\xe9", b"a"], "a", 1),
        ([b"\x1b"], "\x1b", 0),
        ([b"\x1b[<0;200;5M"], "\x1b[<0;200;5M", 0),
        ([b"a\x1b[MC\xc8*b"], "ab", 0),
        ([b"\x1b[MC\xc3\xa9b"], "b", 0),
        ([b"\x1b[MC", b"\xc8*b"], "b", 0),
        ([b"\x1b[MC\xc8*\x1b[MC\xc9*"], "", 0),
    ],
    ids=[
        "ascii",
        "utf-8",
        "utf-8-in-two-reads",
        "bad",
        "bad-twice",
        "bad-known-late",
        "escape-at-once",
        "mouse-now",
        "old-mouse",
        "old-mouse-like-utf-8",
        "old-mouse-in-two-reads",
        "old-mouse-moving",
    ],
)
def test_what_the_decoder_keeps(reads, text, dropped):
    calls = []
    decoder = Decoder(lambda: calls.append(1))

    assert "".join(decoder.decode(read) for read in reads) == text
    assert len(calls) == dropped


# ----------------------------------------------------------------------------
def test_the_end_of_input_holds_nothing_back():
    decoder = Decoder(lambda: None)

    assert decoder.decode(b"a\x1b[M", final=True) == "a\x1b[M"


# ----------------------------------------------------------------------------
def test_only_the_linux_driver_is_changed(monkeypatch):
    names = vars(linux_driver)
    # Put back afterwards, whatever this test does to it.
    kept = names["getincrementaldecoder"]
    monkeypatch.setitem(names, "getincrementaldecoder", kept)

    drop_bad_input(HeadlessDriver, lambda: None)
    assert names["getincrementaldecoder"] is kept

    drop_bad_input(linux_driver.LinuxDriver, lambda: None)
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
    assert DROPPED not in run.text()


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
    ],
    ids=["raised", "panic", "drawn-by-itself"],
)
def test_a_fatal_error_shows_nothing_typed_and_exits_1(
    terminal, raising, kind
):
    """Red if Textual stops ending on a raised error through the methods
    ``MailctlApp`` overrides: its own print every local variable."""
    run = terminal(
        [sys.executable, "-c", FAILING.replace("{raising}", raising)]
    )
    run.type(SECRET.encode() + b"\r")

    assert run.ended() == 1
    assert STOPPED + kind in run.text()
    assert leaked(run) == []
