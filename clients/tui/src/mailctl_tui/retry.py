"""A request whose connection to the mail server failed, and sending it
again (#584).

The rule is the operator's: where the TUI can make another attempt by
itself, the status line says so and nothing pops up; where only the user
can go on, a popup says so. A connection failure is told by its code,
never by its words (ADR 0008 *Errors keep their codes*). Only a read is
sent again: a change sent twice could be made twice.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from .client import ApiError

__all__ = [
    "CONNECTION_CODES",
    "RETRIES",
    "connection_failed",
    "doing_words",
    "retrying",
    "retrying_words",
]

# How many times a read whose connection failed is sent again before the
# user is told. None yet: how often, and how long to wait between, is
# still to come (#584).
RETRIES = 0

# The codes mailctl gives a server it cannot reach, or a connection lost
# while it was being used (docs/ERROR-CODES.md *Talking to the servers*).
CONNECTION_CODES = frozenset(
    {
        "connection_failed",
        "noop_failed",
        "server_identity_failed",
        "folder_select_failed",
        "filterset_check_failed",
    }
)


# ----------------------------------------------------------------------------
def connection_failed(exc: BaseException) -> bool:
    """Whether ``exc`` is mailctl saying the connection failed, rather
    than refusing what was asked."""
    if not isinstance(exc, ApiError):
        return False

    error = exc.data.get("error")
    code = error.get("code") if isinstance(error, dict) else None

    return code in CONNECTION_CODES


# ----------------------------------------------------------------------------
def retrying_words(doing: str, attempt: int) -> str:
    """The status line as ``doing`` is sent again, the ``attempt``th time:
    ``Reading the folders: the connection failed, retrying (1 of 3)``."""
    return f"{doing}: the connection failed, retrying ({attempt} of {RETRIES})"


# ----------------------------------------------------------------------------
def doing_words(doing: str, attempt: int) -> str:
    """What the wait says it is doing, on the ``attempt``th time it is
    sent again; as it was, the first time."""
    return retrying_words(doing, attempt) if attempt else doing


# ----------------------------------------------------------------------------
async def retrying(
    send: Callable[[int], Awaitable[Any]],
    doing: str,
    say: Callable[[str], None],
    write: bool = False,
) -> Any:
    """``send`` the request, by its attempt, 0 the first time; a read
    whose connection failed is sent again up to ``RETRIES`` times, ``say``
    told each time. The last failure is raised, for the user to be told."""
    attempt = 0

    while True:
        try:
            return await send(attempt)

        except ApiError as exc:
            if write or not connection_failed(exc) or attempt >= RETRIES:
                raise

            attempt += 1
            say(retrying_words(doing, attempt))
