"""Input that is not valid UTF-8, dropped before Textual decodes it (#666).

Textual's Linux driver strictly decodes what the terminal sends, so one bad
byte raises in its input thread and ends the app. Upstream this is
Textualize/textual#6456. Remove this module once a Textual release carries
the fix; ``test_bad_input.py`` fails if it stops taking effect before then.
"""

import codecs
import re
import sys
import time
from collections.abc import Callable
from functools import partial

from textual import constants
from textual.driver import Driver

__all__ = ["Decoder", "drop_bad_input"]

LINUX_DRIVER = "textual.drivers.linux_driver"

PASTE_BEGINS = b"\x1b[200~"
PASTE_MARKS = re.compile(rb"(\x1b\[20[01]~)")

# A mouse report in the old form, which gives the column and the row as one
# raw byte each. A terminal goes back to it when it is rebuilt under a
# running app, as when tmux is attached again (Textualize/textual#6668).
OLD_MOUSE = re.compile(rb"\x1b\[M[\x20-\xff]{3}")
# The same, or as much of one as a read ends with.
OLD_MOUSE_SO_FAR = re.compile(
    rb"(?<=\x1b\[M)(?:[\x20-\xff]{3}|[\x20-\xff]{1,2}\Z)"
)

# Matches a read that ends partway through a paste's mark or a mouse
# report, the report's bytes having been made safe.
BEGUN = re.compile(rb"\x1b(?:\[(?:M!{0,2}|2(?:0[01]?)?)?)?\Z")

# How ``surrogateescape`` marks a byte that is not UTF-8.
BAD = re.compile("[\udc80-\udcff]")


# ----------------------------------------------------------------------------
def begun_in(part: bytes, ends: bool) -> bytes:
    """The sequence ``part`` stops partway through, unless it ``ends``
    there, a mark or the end of the input being next."""
    found = None if ends else BEGUN.search(part)

    return found[0] if found else b""


class Decoder:
    """Decodes as UTF-8 and leaves out what is not. It then calls
    ``dropped`` with the number of the paste it was in, counted from 1, or
    0 for none, and says nothing of what was left out or how much.

    In a paste only the bad bytes go. Outside one the whole read does,
    since a bad byte may be part of a character in another encoding or of
    a control code, whose other bytes would be read as keys."""

    # ------------------------------------------------------------------------
    def __init__(self, dropped: Callable[[int], object]):
        self.dropped = dropped
        self.utf8 = codecs.getincrementaldecoder("utf-8")("surrogateescape")
        self.pasting = False
        self.pastes = 0
        # The sequence the last read ended partway through, already given
        # to Textual, and when; Textual waits ESCAPE_DELAY for the rest.
        self.begun = b""
        self.read_at = 0.0

    # ------------------------------------------------------------------------
    def decode(self, data: bytes, final: bool = False) -> str:
        now = time.monotonic()
        late = now - self.read_at > constants.ESCAPE_DELAY
        begun = b"" if late else self.begun
        self.read_at = now
        self.begun = b""
        parts = PASTE_MARKS.split(begun + data)
        kept = []

        for index, part in enumerate(parts):
            if PASTE_MARKS.fullmatch(part):
                starts = part == PASTE_BEGINS
                self.pastes += starts and not self.pasting
                self.pasting = starts
                kept.append(part.decode())

                continue

            ends = final or index < len(parts) - 1
            given = begun if index == 0 and part.startswith(begun) else b""
            kept.append(self.keep(part, given, ends))

        return "".join(kept)[len(begun) :]

    # ------------------------------------------------------------------------
    def keep(self, part: bytes, given: bytes, ends: bool) -> str:
        """What is kept of ``part``, all in a paste or all outside one,
        which starts with what was ``given`` to Textual already."""
        if self.pasting:
            whole = part
            part = given + OLD_MOUSE.sub(b"", part[len(given) :])
            text = self.utf8.decode(part, ends)
            good = BAD.sub("", text)

            if good != text or part != whole:
                self.dropped(self.pastes)

        else:
            # Once Textual can decode a report's bytes, it reads the report
            # whole and ignores it.
            part = OLD_MOUSE_SO_FAR.sub(lambda m: b"!" * len(m[0]), part)
            good = self.utf8.decode(part, ends)

            if BAD.search(good):
                self.utf8.reset()
                self.dropped(0)
                # A sequence the read ends partway through is kept: without
                # its start, the rest would be read as keys.
                good = given.decode() + begun_in(part, ends).decode()

        self.begun = begun_in(part, ends)

        return good


# ----------------------------------------------------------------------------
def drop_bad_input(
    driver_class: type[Driver], dropped: Callable[[int], object]
) -> None:
    """Give Textual's Linux driver a :class:`Decoder` in place of its own;
    any other driver is left alone. ``dropped`` is called on the driver's
    input thread, before Textual is given the rest of the read."""
    if driver_class.__module__ == LINUX_DRIVER:
        # Read against Textual 8.2.8: ``run_input_thread`` calls
        # ``getincrementaldecoder("utf-8")().decode``.
        vars(sys.modules[LINUX_DRIVER])["getincrementaldecoder"] = (
            lambda _encoding: partial(Decoder, dropped)
        )
