"""What waits for somebody typing to stop (#544 - drafts in the TUI).

Typing goes on while a draft is being saved, so whatever has to open then
would take the end of a sentence for its answer: a password, or an Enter
that closes a failure unread. It waits until no key has come for a second
(:class:`Pause`), and then takes none until it has stood for a second
without one (:class:`Rest`). A review rests too, since the ``y`` of a word
would send it.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from textual import events

__all__ = ["NEEDS_YOU", "QUIET", "Pause", "Rest"]

# TODO: #601 - typing_pause (advanced): seconds without a key
QUIET = 1.0

# Told apart from another time.monotonic so that tests can move it.
clock = time.monotonic

NEEDS_YOU = "mailctl needs you: stop typing for a second."

# How often a wait here looks again, in seconds.
LOOK = 0.05


# The keys of somebody writing that are no characters.
WRITING = ("enter", "backspace", "delete")


# ----------------------------------------------------------------------------
def key_of(event: events.Key | events.Paste) -> str:
    """The key pressed; empty for a paste."""
    return event.key if isinstance(event, events.Key) else ""


# ----------------------------------------------------------------------------
def is_typing(event: events.Key | events.Paste) -> bool:
    """Whether somebody writing would press this."""
    return (
        not isinstance(event, events.Key)
        or event.is_printable
        or event.key.rpartition("+")[2] in WRITING
    )


class Rest:
    """The second a screen has to stand without a key before it takes one.
    ``lets`` are the keys it takes at once, beside Ctrl+Q and Ctrl+C."""

    # ------------------------------------------------------------------------
    def __init__(self, *lets: str) -> None:
        self.lets = lets
        # Since when all is quiet; None until the screen was seen.
        self.since: float | None = None
        self.ended = False
        # Whether it has dropped a key.
        self.dropped = False

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        self.since = clock()
        self.ended = False

    # ------------------------------------------------------------------------
    @property
    def over(self) -> bool:
        if self.since is not None and clock() - self.since >= QUIET:
            self.ended = True

        return self.ended

    # ------------------------------------------------------------------------
    def takes(self, event: events.Key | events.Paste) -> bool:
        """Whether the screen gets it. One dropped starts the second
        again."""
        if self.over or key_of(event) in self.lets:
            return True

        self.drop()

        return False

    # ------------------------------------------------------------------------
    def drop(self) -> None:
        self.dropped = True

        if self.since is not None:
            self.begin()


class ReviewRest(Rest):
    """A review's, which drops only what somebody writing would press, and
    begins again with each such key it has no use for: whoever stopped to
    think is typing still. ``uses`` says which keys do something."""

    # ------------------------------------------------------------------------
    def __init__(self, uses: Callable[[str], bool]) -> None:
        super().__init__()
        self.uses = uses

    # ------------------------------------------------------------------------
    def takes(self, event: events.Key | events.Paste) -> bool:
        if not is_typing(event):
            return True

        if self.over and self.uses(key_of(event)):
            return True

        self.drop()

        return False


class Pause:
    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        # When the last key or paste came, and which key it was.
        self.typed = float("-inf")
        self.key = ""
        # Whether something waits to open, whether that is the password
        # prompt, and whether the user has asked to see it now.
        self.holding = False
        self.prompt = False
        self.show_now = False

    # ------------------------------------------------------------------------
    def note(self, event: events.Key | events.Paste) -> None:
        self.typed = clock()
        self.key = key_of(event)

    # ------------------------------------------------------------------------
    def quiet(self) -> bool:
        return clock() - self.typed >= QUIET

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
