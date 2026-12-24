"""A request a screen waits on, and how the wait and its stopping read.

A wait never takes the keyboard (R15, D14): the screen that sent the
request shows what it is doing, a moving indicator and the seconds so far,
and Escape stops it at once. Stopping sends ``$/cancelRequest`` and gives
the screen back; the API still answers, and its answer decides the words,
since a request that had already written ran to its end (section 3.10).
"""

import asyncio
import time

from .client import CANCELLED, ApiError, Call
from .render import (
    APPLY_STOPPED,
    error_code,
    failure,
    part_way,
)
from .text import one_line

__all__ = [
    "INDICATOR",
    "NOTHING_CHANGED",
    "PART_WAY",
    "SHOW_AFTER",
    "Stopped",
    "Wait",
    "stopped_words",
    "wait_line",
]

# Under about a quarter of a second a wait shows nothing, so a quick answer
# does not flicker the status line.
SHOW_AFTER = 0.25

# The moving indicator, one frame a tick; the seconds beside it change on
# their own, so the wait reads as alive without colour too.
INDICATOR = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


# What a change that was stopped, or never asked about, comes to.
NOTHING_CHANGED = "Stopped; nothing was changed."

# What a group's delete or move, stopped, comes to where it then failed; a
# popup says the rest.
PART_WAY = "Some mail may have been changed; the list is read again."


class Stopped(Exception):
    """The user stopped the wait: the screen is theirs again."""


class Wait:
    """One request a screen waits on: what it is doing, in the user's
    words, since when, and whether it changes anything; ``if_stopped``,
    what stopping it comes to, where the usual words would mislead."""

    # ------------------------------------------------------------------------
    def __init__(
        self, call: Call, doing: str, write: bool, if_stopped: str = ""
    ):
        self.call = call
        self.doing = doing
        self.write = write
        self.if_stopped = if_stopped
        self.started = time.monotonic()
        self.stopped: asyncio.Future[None] = (
            asyncio.get_running_loop().create_future()
        )

    # ------------------------------------------------------------------------
    def elapsed(self) -> float:
        return time.monotonic() - self.started


# ----------------------------------------------------------------------------
def wait_line(wait: Wait, tick: int, dragging: bool = False) -> str:
    """The status line while ``wait`` goes on, e.g. ``⠋ Opening the message
    in 'INBOX' ... 4 s  Esc stops it``; ``dragging``, Escape calls off the
    drag instead (#705)."""
    frame = INDICATOR[tick % len(INDICATOR)]
    escape = "Esc undoes the drag" if dragging else "Esc stops it"

    return f"{frame} {wait.doing} ... {int(wait.elapsed())} s  {escape}"


# ----------------------------------------------------------------------------
def stopped_words(wait: Wait, answer: object) -> str:
    """What a stopped request did, from the API's answer to it: refused as
    cancelled, nothing changed; or a result, so it ran. A request that ran
    is never called stopped, and an apply, or a move or a delete of a
    group, that failed part way is never called finished (#625, #647)."""
    if wait.if_stopped:
        return wait.if_stopped

    if isinstance(answer, ApiError) and answer.code == CANCELLED:
        backup = answer.data.get("backup")
        kept = (
            f" A backup was written first: {one_line(str(backup))}."
            if backup
            else ""
        )

        return f"{NOTHING_CHANGED}{kept}"

    if isinstance(answer, ApiError) and error_code(answer) == APPLY_STOPPED:
        return failure(answer)

    if isinstance(answer, ApiError) and part_way(answer):
        return PART_WAY

    if wait.write:
        return "It had already started writing, so it finished."

    return "It had already finished; nothing was changed."
