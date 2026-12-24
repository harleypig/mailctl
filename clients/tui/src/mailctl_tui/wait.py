"""A request a screen waits on, and how the wait and its stopping read.

A wait never takes the keyboard (R15, D14): the screen that sent the
request shows what it is doing, a moving indicator and the seconds so far,
and Escape stops it at once. Stopping sends ``$/cancelRequest`` and gives
the screen back; the API still answers, and its answer decides the words,
since a request that had already written ran to its end (section 3.10).
"""

import asyncio
import re
import time
from collections.abc import Callable

from rich.cells import cell_len

from . import retry
from .client import CANCELLED, ApiError, Call
from .fit import cut_middle
from .render import (
    APPLY_STOPPED,
    error_code,
    failure,
    no_password,
    part_way,
)
from .text import one_line

__all__ = [
    "FAILED_FIRST",
    "INDICATOR",
    "NOTHING_CHANGED",
    "PART_WAY",
    "RESTART",
    "SHOW_AFTER",
    "Stopped",
    "Wait",
    "halted_words",
    "login_words",
    "stopped_words",
    "wait_line",
]

# Under about a quarter of a second a wait shows nothing, so a quick answer
# does not flicker the status line.
# TODO: #601 - wait_show_after (advanced): seconds
SHOW_AFTER = 0.25

# The moving indicator, one frame a tick; the seconds beside it change on
# their own, so the wait reads as alive without colour too.
# TODO: #601 - wait_indicator (advanced): its frames
INDICATOR = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


# What a change that was stopped, or never asked about, comes to.
NOTHING_CHANGED = "Stopped; nothing was changed."

# What a group's delete or move, stopped, comes to where it then failed; a
# popup says the rest.
PART_WAY = "Some mail may have been changed; the list is read again."


# What a change comes to that was stopped, but had failed by then, where
# nothing says how far it went (#591).
FAILED_FIRST = "It failed before it stopped; something may have changed."

# How to go on after a refused login where no key asks for the password
# again (#529).
RESTART = "Correct the password, then restart the TUI."
RESTART_SHORT = "Correct it, then restart the TUI."

# The fewest columns a name on the status line is cut to.
NAME_LEAST = 5


class Stopped(Exception):
    """The user stopped the wait: the screen is theirs again."""


class Wait:
    """One request a screen waits on, its retries and the pauses before
    them included: what it is doing, in the user's words, and whether it
    changes anything. ``if_stopped`` says what stopping it comes to, where
    the usual words would mislead. ``since`` is when the wait began, where
    it carries on from an earlier one. ``redo`` starts the read again, and
    is given where coming back to the section should do that."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        method: str,
        doing: str,
        write: bool = False,
        if_stopped: str = "",
        since: float | None = None,
        redo: Callable[[], object] | None = None,
    ):
        self.method = method
        self.doing = doing
        self.write = write
        self.if_stopped = if_stopped
        self.redo = redo
        self.sent = time.monotonic()
        self.started = self.sent if since is None else since
        # The screen that waits, if one does.
        self.screen: object = None
        # The request last sent, and the failure last answered.
        self.call: Call | None = None
        self.failure: ApiError | None = None
        # Which retry it is on, 0 for the first try, and whether that one
        # is still to be sent.
        self.retry = 0
        self.pausing = False
        # The logins not accepted when it was last sent (``Retries``).
        self.refusals = 0
        # Whether the user has left its section, so what stopping it came
        # to is not said.
        self.quiet = False
        # What ended it before its answer, for its worker to raise.
        self.over: asyncio.Future[Exception] = (
            asyncio.get_running_loop().create_future()
        )

    # ------------------------------------------------------------------------
    def check(self) -> None:
        """Raise what ended the wait, if anything has."""
        if self.over.done():
            raise self.over.result()

    # ------------------------------------------------------------------------
    def elapsed(self) -> float:
        return time.monotonic() - self.started


# ----------------------------------------------------------------------------
def wait_line(
    wait: Wait, tick: int, dragging: bool = False, room: int | None = None
) -> str:
    """The status line while ``wait`` goes on, e.g. ``⠋ Opening the message
    in 'INBOX' ... 4 s  Esc stops it``, or which retry it is on;
    ``dragging``, Escape calls off the drag instead (#705). Where that is
    more than ``room``, the name quoted in it is cut, not what Escape does
    (#591)."""
    frame = INDICATOR[tick % len(INDICATOR)]
    escape = "Esc undoes the drag" if dragging else "Esc stops it"
    doing = retry.retrying_words(wait.retry) if wait.retry else wait.doing

    end = f" ... {int(wait.elapsed())} s  {escape}"

    if room is not None:
        doing = cut_name(doing, room - cell_len(f"{frame} {end}"))

    return f"{frame} {doing}{end}"


# ----------------------------------------------------------------------------
def cut_name(doing: str, room: int) -> str:
    """``doing`` in ``room`` columns where cutting the middle of the name
    quoted in it is enough, a few letters of it kept."""
    over = cell_len(doing) - room
    named = re.search("'(.+)'", doing)

    if over <= 0 or named is None:
        return doing

    name = cut_middle(named[1], max(NAME_LEAST, cell_len(named[1]) - over))

    return f"{doing[: named.start(1)]}{name}{doing[named.end(1) :]}"


# ----------------------------------------------------------------------------
def stopped_words(wait: Wait, answer: object) -> str:
    """What a stopped request did, from the API's answer to it: refused as
    cancelled, nothing changed; or a result, so it ran. A read that never
    connected is not called finished (#599). A request that ran
    is never called stopped, and an apply, or a move or a delete of a
    group, that failed part way is never called finished (#625, #647), nor
    is any other change that was refused (#591)."""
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

    if (
        not wait.write
        and isinstance(answer, ApiError)
        and retry.connection_failed(answer)
    ):
        return NOTHING_CHANGED

    if wait.write and isinstance(answer, ApiError):
        return FAILED_FIRST

    if wait.write:
        return "It had already started writing, so it finished."

    return "It had already finished; nothing was changed."


# ----------------------------------------------------------------------------
def login_words(why: str, again: str, asked: bool) -> str:
    """What the tip row says after a refused login, ``why`` as
    :func:`.retry.refusal` has it: ``again``, the key that asks for the
    password again, where the TUI ``asked`` for it in this run; else no
    key, since each would send the same one (#529)."""
    refused = why == retry.REFUSED
    start = "Login refused." if refused else "Password can't be sent."

    if not asked:
        return f"{start} {RESTART if refused else RESTART_SHORT}"

    what = "the password" if refused else "it"

    return f"{start} {again} asks for {what} again."


# ----------------------------------------------------------------------------
def halted_words(short: str, why: str, again: str, asked: bool) -> str:
    """What the status line says of a read not sent again, ``short``,
    because of a login not accepted; ``why``, as :mod:`.retry` words it,
    and ``asked`` as :func:`login_words` has it."""
    if why == retry.DECLINED:
        return no_password(again)

    if why in (retry.REFUSED, retry.UNSENDABLE) and (again or not asked):
        return login_words(why, again, asked)

    return f"{short}: {why}." + (f" {again} retries." if again else "")
