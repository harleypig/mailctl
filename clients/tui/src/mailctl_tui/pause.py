"""What waits for somebody typing to stop (#544 - drafts in the TUI).

Typing goes on while a draft is being saved, so whatever has to open then
would take the end of a sentence for its answer: a password, or an Enter
that closes a failure unread. It waits until no key has come for a second,
and then takes none until it has stood for a second without one.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

__all__ = ["NEEDS_YOU", "QUIET", "Pause"]

# TODO: #601 - typing_pause (advanced): seconds without a key
QUIET = 1.0

# Told apart from another time.monotonic so that tests can move it.
clock = time.monotonic

NEEDS_YOU = "mailctl needs you: stop typing for a second."

# How often a wait here looks again, in seconds.
LOOK = 0.05


class Pause:
    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        # When the last key or paste came.
        self.typed = float("-inf")
        # Whether something waits to open, whether that is the password
        # prompt, and whether the user has asked to see it now.
        self.holding = False
        self.prompt = False
        self.show_now = False
        # The screen that takes no key yet, since when, and whether it has
        # dropped one.
        self.deaf: Any = None
        self.since = 0.0
        self.dropped = False

    # ------------------------------------------------------------------------
    def note(self) -> None:
        self.typed = clock()

    # ------------------------------------------------------------------------
    def quiet(self, since: float = float("-inf")) -> bool:
        return clock() - max(self.typed, since) >= QUIET

    # ------------------------------------------------------------------------
    async def wait(
        self,
        tell: Callable[[], None],
        over: Callable[[], bool] = lambda: False,
        prompt: bool = False,
    ) -> None:
        """Return once nobody is typing, or once what waits is to be shown
        now, or is ``over``. ``tell`` says meanwhile that it waits."""
        self.holding = True
        self.prompt = prompt
        self.show_now = False

        try:
            while not (self.quiet() or self.show_now or over()):
                tell()
                await asyncio.sleep(LOOK)

        finally:
            self.holding = False

    # ------------------------------------------------------------------------
    def guard(self, screen: object) -> None:
        """``screen`` has just opened: it is deaf until all is quiet."""
        self.deaf = screen
        self.since = clock()
        self.dropped = False

    # ------------------------------------------------------------------------
    def still_deaf(self) -> bool:
        return self.deaf is not None and not self.quiet(self.since)
