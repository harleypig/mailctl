"""Input that is not valid UTF-8, dropped before Textual decodes it (#666).

Textual's Linux driver decodes what the terminal sends strictly, so one bad
byte raises in its input thread and ends the app. Upstream this is
Textualize/textual#6456. Remove this module once a Textual release carries
the fix; ``test_bad_input.py`` fails if it stops taking effect before then.
"""

import codecs
import re
import sys
from collections.abc import Callable
from functools import partial

from textual.driver import Driver

__all__ = ["Decoder", "drop_bad_input"]

LINUX_DRIVER = "textual.drivers.linux_driver"

# A mouse report in the old form, a position being one raw byte each way. A
# terminal goes back to it when it is rebuilt under a running app, as when
# tmux is attached again (Textualize/textual#6668). Without its bad byte the
# rest would be read as keys, so it goes whole.
OLD_MOUSE = re.compile(rb"\x1b\[M[\x20-\xff]{3}")
OLD_MOUSE_BEGUN = re.compile(rb"\x1b\[M[\x20-\xff]{0,2}\Z")

# How ``surrogateescape`` marks a byte that is not UTF-8.
BAD = re.compile("[\udc80-\udcff]")


class Decoder:
    """Decodes as UTF-8 and leaves out what is not, calling ``dropped``
    when it does, with nothing about what or how much."""

    # ------------------------------------------------------------------------
    def __init__(self, dropped: Callable[[], object]):
        self.dropped = dropped
        self.begun = b""
        self.utf8 = codecs.getincrementaldecoder("utf-8")("surrogateescape")

    # ------------------------------------------------------------------------
    def decode(self, data: bytes, final: bool = False) -> str:
        data = OLD_MOUSE.sub(b"", self.begun + data)
        begun = None if final else OLD_MOUSE_BEGUN.search(data)
        self.begun = begun[0] if begun else b""
        text = self.utf8.decode(data.removesuffix(self.begun), final)
        kept = BAD.sub("", text)

        if kept != text:
            self.dropped()

        return kept


# ----------------------------------------------------------------------------
def drop_bad_input(
    driver_class: type[Driver], dropped: Callable[[], object]
) -> None:
    """Give Textual's Linux driver a :class:`Decoder` in place of its own;
    any other driver is left alone. ``dropped`` is called on the driver's
    input thread."""
    if driver_class.__module__ == LINUX_DRIVER:
        # Read against Textual 8.2.8: ``run_input_thread`` calls
        # ``getincrementaldecoder("utf-8")().decode``.
        vars(sys.modules[LINUX_DRIVER])["getincrementaldecoder"] = (
            lambda _encoding: partial(Decoder, dropped)
        )
