"""An installed command on a real pseudo-terminal, and what its screen shows.

``Installed.run`` gives a command no terminal, so the TUI cannot be used
through it. ``Installed.on_terminal`` starts the command on one and hands
back a :class:`Terminal`: type into it, wait for the screen to show
something, and read how it left the terminal.

**The screen is worked out, not searched for in the raw output.** Textual
redraws only the cells that change, so a password typed one key at a time
into an unmasked field is never one run of bytes, and a search of the raw
output for it passes while the screen shows it. :class:`Screen` applies the
output to a grid of cells as a terminal does.

It knows only the sequences Textual sends. One it does not know raises
rather than being skipped, since a skipped one would leave a wrong picture
that still reads as a screen.
"""

import codecs
import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import termios
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager

import pytest

COLUMNS = 100
ROWS = 30

# Seconds. The slowest wait is the first, for a container to start and the
# TUI to draw; the rest wait on one login each.
SHOW_TIMEOUT = 60
EXIT_TIMEOUT = 30

# How much of a secret on the screen counts as showing it. Shorter would
# match by chance; the secrets are random, so this many in a row do not.
PIECE = 6

# A control sequence, an operating system command, a two-byte escape, or
# one character: anything a program sends is one of these.
TOKEN = re.compile(
    r"\x1b\[(?P<private>[<=>?]?)(?P<params>[\d;:]*)(?P<extra>[ -/]*)"
    r"(?P<final>[@-~])"
    r"|\x1b\](?:[^\x07\x1b]*)(?:\x07|\x1b\\)"
    r"|\x1b(?P<escape>[^\[\]])"
    r"|(?P<char>[^\x1b])",
    re.DOTALL,
)

# Sequences that move nothing and draw nothing: colours, the keyboard
# protocol, and questions a terminal may leave unanswered.
SILENT = frozenset("mupqtnc")

# The private modes on in a terminal nobody has touched: the cursor shown
# (25) and long lines wrapped (7).
FRESH_MODES = frozenset({"7", "25"})


class Screen:
    """The cells a terminal would show, and the modes it would be in."""

    def __init__(self) -> None:
        self.cells = [[" "] * COLUMNS for _ in range(ROWS)]
        self.row = 0
        self.column = 0
        self.modes = set(FRESH_MODES)
        self.pending = ""

    # ------------------------------------------------------------------------
    def feed(self, text: str) -> None:
        self.pending += text

        # A sequence cut by the end of a read stays pending for the next.
        while found := TOKEN.match(self.pending):
            self.pending = self.pending[found.end() :]
            self._apply(found)

    # ------------------------------------------------------------------------
    def _apply(self, found: re.Match[str]) -> None:
        char, final = found["char"], found["final"]

        if char is not None:
            self._draw(char)

        elif final == "H" and not found["private"]:
            row, _, column = found["params"].partition(";")
            self.row = int(row or 1) - 1
            self.column = int(column or 1) - 1

        elif final in ("h", "l") and found["private"] == "?":
            change = self.modes.add if final == "h" else self.modes.discard

            for mode in found["params"].split(";"):
                change(mode)

        elif found["escape"] or (final and final not in SILENT):
            raise AssertionError(
                f"terminal.py does not know the sequence {found[0]!r}"
            )

    # ------------------------------------------------------------------------
    def _draw(self, char: str) -> None:
        if char == "\r":
            self.column = 0

        elif char == "\n":
            self.row += 1

        elif char >= " ":
            if self.row < ROWS and self.column < COLUMNS:
                self.cells[self.row][self.column] = char

            self.column += 1

    # ------------------------------------------------------------------------
    def lines(self) -> list[str]:
        return ["".join(row).rstrip() for row in self.cells]

    # ------------------------------------------------------------------------
    def text(self) -> str:
        return "\n".join(self.lines())


class Terminal:
    """A command running on a pseudo-terminal.

    ``never`` is the secrets that must not show. They are looked for on
    the screen and in the raw output after every read, so one shown for a
    moment counts, and a failure names neither the secret nor the screen
    it is on.
    """

    def __init__(
        self, process: subprocess.Popen, master: int, never: Iterable[str]
    ):
        self.process = process
        self.master = master
        self.screen = Screen()
        self.leaked = False
        self._pieces = [
            secret[start : start + PIECE]
            for secret in never
            for start in range(len(secret) - PIECE + 1)
        ]
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self._raw = ""

    # ------------------------------------------------------------------------
    def type(self, keys: str) -> None:
        os.write(self.master, keys.encode())

    # ------------------------------------------------------------------------
    def wait_for(self, what: str, shown: Callable[[Screen], bool]) -> None:
        """Read until ``shown`` is true of the screen, or fail saying that
        ``what`` never came."""
        deadline = time.monotonic() + SHOW_TIMEOUT

        while not shown(self.screen):
            if time.monotonic() > deadline:
                self._fail(f"{what}: not shown in {SHOW_TIMEOUT}s")

            if not self._read() and self.process.poll() is not None:
                self._fail(f"{what}: the command ended first")

    # ------------------------------------------------------------------------
    def wait_for_exit(self) -> int:
        """Read what is left, and return the exit status."""
        deadline = time.monotonic() + EXIT_TIMEOUT

        while self.process.poll() is None:
            if time.monotonic() > deadline:
                self._fail(f"the command did not end in {EXIT_TIMEOUT}s")

            self._read()

        while self._read():
            pass

        return self.process.returncode

    # ------------------------------------------------------------------------
    def settings(self) -> list:
        """The terminal's line settings: echo, line editing, and the rest."""
        return termios.tcgetattr(self.master)

    # ------------------------------------------------------------------------
    def _read(self) -> bool:
        """Take in what the command has written, if anything has come."""
        if not select.select([self.master], [], [], 0.2)[0]:
            return False

        text = self._decoder.decode(os.read(self.master, 65536))
        self.screen.feed(text)

        # Kept back far enough that a piece cut by a read is still whole.
        self._raw = self._raw[-PIECE:] + text
        looked_at = self._raw + "\n" + self.screen.text()

        if any(piece in looked_at for piece in self._pieces):
            self.leaked = True

        return True

    # ------------------------------------------------------------------------
    def _fail(self, why: str) -> None:
        screen = (
            "(the screen is left out: a password is on it)"
            if self.leaked
            else self.screen.text()
        )

        pytest.fail(f"{why}\n{screen}", pytrace=False)


# ----------------------------------------------------------------------------
@contextmanager
def terminal(
    argv: list[str], env: dict[str, str] | None, never: Iterable[str]
) -> Iterator[Terminal]:
    """Run ``argv`` on a new pseudo-terminal, and kill it on the way out if
    it has not ended."""
    master, slave = pty.openpty()

    # Rows, columns, and two pixel sizes nothing here reads.
    fcntl.ioctl(
        slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0)
    )

    # ------------------------------------------------------------------------
    def in_the_child() -> None:
        # The terminal becomes the new session's own, as a login's is.
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        # A shell starts a background job with SIGINT ignored, and a child
        # inherits that, so the command would differ by how pytest was run.
        signal.signal(signal.SIGINT, signal.SIG_DFL)

    try:
        process = subprocess.Popen(
            argv,
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
            preexec_fn=in_the_child,
        )

        try:
            yield Terminal(process, master, never)

        finally:
            if process.poll() is None:
                process.kill()

            process.wait()

    finally:
        # Held open until here: with no process on the terminal its last
        # output and its settings could not be read.
        os.close(slave)
        os.close(master)
