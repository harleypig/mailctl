"""A read whose connection to a server failed, and sending it again by
itself (#584, #599).

The rule is the operator's: where the TUI can make another attempt by
itself, the status line says so and nothing pops up; where only the user
can go on, a popup says so. A failure is told by its code, never by its
words (ADR 0008 *Errors keep their codes*).

**Nothing here may send a password again that a server has not accepted.**
So only a ``connection_failed`` whose login was not sent is tried again;
and once any login has been sent and not accepted, to either server, every
retry stops, since the two share one password. A ``tls_failed`` may have
come during the login, so it stops them too, unless it says that none was
sent (#591). Only a read is sent again: a change sent twice could be made
twice.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from .client import ApiError, Call
from .configtest import failures
from .render import APPLY_STOPPED

if TYPE_CHECKING:
    from .wait import Wait

__all__ = [
    "CONNECTION_CODES",
    "DECLINED",
    "FILTER",
    "LIMIT",
    "MAIL",
    "PAUSES",
    "REFUSED",
    "SILENT_CODES",
    "UNSENDABLE",
    "Retries",
    "connection_failed",
    "login_unaccepted",
    "may_be_silent",
    "never_connected",
    "refusal",
    "retrying_words",
    "same_password",
]

# The seconds waited before each retry, so also how many there are; and
# the seconds after a read was first sent past which a try that fails is
# the last (#599).
# TODO: #601 - retry_pauses (advanced): seconds, and how many
PAUSES: tuple[float, ...] = (2.0, 4.0, 8.0)
# TODO: #601 - retry_limit (advanced): seconds in all
LIMIT = 60.0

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

# The codes that can come before the login or during it, and say which in
# ``login_sent``.
LOGIN_CODES = frozenset({"connection_failed", "tls_failed"})

# Every code that can mean a server is not answering, or not letting mailctl
# in: a server that goes silent during a read is reported as that read's
# failure, never as the connection's (#527).
SILENT_CODES = CONNECTION_CODES | {
    "tls_failed",
    "starttls_not_offered",
    "auth_failed",
    "folder_list_failed",
    "folder_counts_failed",
    "search_failed",
    "fetch_failed",
    "filterset_list_failed",
    "filterset_read_failed",
}

# A password refused, not given, or that cannot be sent.
PASSWORD_CODES = frozenset(
    {
        "auth_failed",
        "password_declined",
        "credentials_not_ascii",
        "credentials_not_utf8",
    }
)

# Why a read was not sent again, in the words the status line has for it:
# what is known of the login that was not accepted, or that may not have
# been. A password declined has a sentence of its own.
REFUSED = "login refused"
UNSENDABLE = "password can't be sent"
BAD_USERNAME = "bad username"
DECLINED = "no password given"
UNSURE = "no connection"

# The two servers, as :meth:`Retries.may_send` names them.
MAIL = "mail"
FILTER = "filter"

# How a pause is waited out; a test puts its own here.
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


# ----------------------------------------------------------------------------
def connection_failed(exc: BaseException) -> bool:
    """Whether ``exc`` is mailctl saying the connection failed, rather
    than refusing what was asked."""
    return _code(exc) in CONNECTION_CODES


# ----------------------------------------------------------------------------
def never_connected(exc: BaseException) -> bool:
    """Whether ``exc`` is a connection that could not be made."""
    return _code(exc) == "connection_failed"


# ----------------------------------------------------------------------------
def tls_unsafe(exc: BaseException) -> bool:
    """Whether ``exc`` is TLS failing before a login was sent, which
    mailctl says not to try again by itself."""
    return _code(exc) == "tls_failed" and _login_unsent(exc)


# ----------------------------------------------------------------------------
def may_be_silent(exc: BaseException) -> bool:
    """Whether ``exc`` can mean a server is not answering, so that the
    check of the connection would say more; not where the check would send
    the password just refused (#529)."""
    return _code(exc) in SILENT_CODES and not same_password(exc)


# ----------------------------------------------------------------------------
def refusal(exc: BaseException) -> str:
    """``REFUSED`` or ``UNSENDABLE`` where ``exc`` means that the password
    cannot log in, whether it was this request's or stopped it; empty
    otherwise."""
    halted = exc.halted if isinstance(exc, ApiError) else ""
    why = halted or _password_fault(exc)

    return why if why in (REFUSED, UNSENDABLE) else ""


# ----------------------------------------------------------------------------
def same_password(exc: BaseException) -> bool:
    """Whether asking again after ``exc`` would send the password a server
    has refused: mailctl read it as it started, so no key asks for another
    (#529)."""
    return bool(refusal(exc)) and getattr(exc, "asks", None) is None


# ----------------------------------------------------------------------------
def login_unaccepted(exc: BaseException) -> bool:
    """Whether ``exc`` means that a login was, or may have been, sent and
    not accepted, or that there was no password to send. Where mailctl
    does not say whether the login was sent, it may have been; an apply
    that stopped part way never says."""
    if _code(exc) == APPLY_STOPPED:
        return _cause(exc) in PASSWORD_CODES | LOGIN_CODES

    return _code(exc) in PASSWORD_CODES or (
        _code(exc) in LOGIN_CODES and not _login_unsent(exc)
    )


# ----------------------------------------------------------------------------
def _halted_by(found: list[ApiError]) -> str:
    """Why nothing more is sent, from the errors of one answer."""
    faults = {_password_fault(exc) for exc in found}

    for why in (REFUSED, UNSENDABLE, BAD_USERNAME, DECLINED):
        if why in faults:
            return why

    return UNSURE


# ----------------------------------------------------------------------------
def _password_fault(exc: BaseException) -> str:
    """What was wrong with the login ``exc`` tells of; empty where it does
    not say. A name that cannot be sent is not the password's fault."""
    cause = _cause(exc)

    if cause not in PASSWORD_CODES:
        return ""

    if cause == "auth_failed":
        return REFUSED

    if cause == "password_declined":
        return DECLINED

    fields = _error(exc).get("fields")
    which = fields.get("which") if isinstance(fields, dict) else None

    return BAD_USERNAME if which == "username" else UNSENDABLE


# ----------------------------------------------------------------------------
def _rename_unsure(call: Call, answer: object) -> bool:
    """Whether a folder's rename may have had a login refused part way.
    It goes on past one, so its answer is a result that lists the
    subscriptions left, or an error of its own that does not say why. Any
    of its own errors counts, though some have another cause: better one
    read too few than a refused password sent again."""
    if call.method != "folder.rename.execute":
        return False

    if isinstance(answer, ApiError):
        return str(_code(answer)).startswith("rename_")

    return isinstance(answer, dict) and bool(
        answer.get("result", answer).get("subscriptions_not_attempted")
    )


# ----------------------------------------------------------------------------
def _logins_in_result(answer: object) -> list[ApiError]:
    """The logins not accepted that a result tells of: a message was sent,
    and then keeping its copy or marking the original failed, each in an
    ``error`` of its own whose ``met`` says of what (#540 - reply)."""
    result = answer.get("result") if isinstance(answer, dict) else None

    if not isinstance(result, dict) or result.get("sent") is not True:
        return []

    found = []

    for part in ("copy", "answered"):
        done = result.get(part)
        error = done.get("error") if isinstance(done, dict) else None
        fields = error.get("fields") if isinstance(error, dict) else None
        met = fields.get("met") if isinstance(fields, dict) else None

        if met in PASSWORD_CODES | LOGIN_CODES:
            found.append(ApiError(0, "", {"error": {"code": met}}))

    return found


# ----------------------------------------------------------------------------
def _error(exc: BaseException) -> dict:
    error = exc.data.get("error") if isinstance(exc, ApiError) else None

    return error if isinstance(error, dict) else {}


# ----------------------------------------------------------------------------
def _code(exc: BaseException) -> object:
    return _error(exc).get("code")


# ----------------------------------------------------------------------------
def _cause(exc: BaseException) -> object:
    """The code of what went wrong: an apply that stopped part way has a
    code of its own, and gives the folder's in its fields."""
    if _code(exc) != APPLY_STOPPED:
        return _code(exc)

    fields = _error(exc).get("fields")

    return fields.get("cause") if isinstance(fields, dict) else None


# ----------------------------------------------------------------------------
def _login_unsent(exc: BaseException) -> bool:
    fields = _error(exc).get("fields")

    return isinstance(fields, dict) and fields.get("login_sent") is False


# ----------------------------------------------------------------------------
def pause_before(retry: int, since: float) -> float | None:
    """The seconds to wait before the ``retry``th retry, the first being
    1, of a read first sent ``since`` seconds ago; None for no more."""
    if retry > len(PAUSES) or since > LIMIT:
        return None

    return PAUSES[retry - 1]


# ----------------------------------------------------------------------------
def retrying_words(retry: int) -> str:
    return f"Connection failed, retry {retry} of {len(PAUSES)}"


# ----------------------------------------------------------------------------
def _servers(method: str) -> frozenset[str]:
    """The servers a request logs in to."""
    if method.startswith("filter.apply."):
        return frozenset({MAIL, FILTER})

    if method.startswith(("filter.", "filterset.")):
        return frozenset({FILTER})

    if method.startswith(("mail.", "folder.")):
        return frozenset({MAIL})

    return frozenset()


# ----------------------------------------------------------------------------
def mail_answered(call: Call, answer: object) -> bool:
    """Whether the mail server did what ``call`` asked of it."""
    if call.method == "config.test":
        test = answer.get("test") if isinstance(answer, dict) else None
        half = test.get("mail") if isinstance(test, dict) else None

        return isinstance(half, dict) and half.get("connected") is True

    return MAIL in _servers(call.method) and not isinstance(answer, ApiError)


class Retries:
    """The reads being waited for, and what decides whether one may be
    sent again; ``cancel`` asks mailctl to stop a request."""

    # ------------------------------------------------------------------------
    def __init__(self, cancel: Callable[[Call], None]):
        self.cancel = cancel
        self.waits: list[Wait] = []
        # How many times a login was not accepted: a read sent before the
        # last of them is not tried again.
        self.refusals = 0
        # Why the last of them stopped everything else.
        self.why = ""
        # The servers that have answered since a login was last not
        # accepted, by either, and since their own connection last failed.
        self.accepted: set[str] = set()
        # The servers the last of them logged in to, and whether all of
        # those have answered since: the login works again, and a
        # connection lost later does not change that (#600).
        self.refused_by: frozenset[str] = frozenset()
        self.works_again = False
        # A popup has said the connection failed, and nothing has been
        # read since.
        self.told = False

    # ------------------------------------------------------------------------
    def may_send(self, server: str) -> bool:
        """Whether the TUI may ask ``server`` for something the user did
        not: not once a login was not accepted by either, unless this
        server has answered since."""
        return not self.refusals or server in self.accepted

    # ------------------------------------------------------------------------
    def may_repeat(self, server: str) -> bool:
        """Whether a read the TUI makes over and over may go to ``server``:
        :meth:`may_send`, and also once a login has worked again, however
        its connection has fared since (#600)."""
        return self.works_again or self.may_send(server)

    # ------------------------------------------------------------------------
    async def run(
        self,
        wait: "Wait",
        send: Callable[[], Awaitable[Any]],
        began: Callable[[], None],
    ) -> Any:
        """Do what ``wait`` is for by calling ``send``, and call it again
        after a pause each time the connection fails and another try is
        allowed. ``began`` is called as each pause begins. The last failure
        is raised, for the user to be told."""
        self.waits.append(wait)

        try:
            while True:
                try:
                    return await send()

                except ApiError as exc:
                    wait.failure = exc
                    exc.tries = wait.retry + 1
                    exc.read = not wait.write
                    exc.redo = wait.redo
                    again = never_connected(exc) and not login_unaccepted(exc)

                    if exc.halted or wait.write or not again:
                        raise

                    if wait.refusals != self.refusals:
                        exc.halted = self.why

                        raise

                    seconds = pause_before(
                        wait.retry + 1, time.monotonic() - wait.sent
                    )

                    if seconds is None:
                        raise

                wait.retry += 1
                wait.pausing = True
                began()
                await self.pause(wait, seconds)

        finally:
            self.waits.remove(wait)

    # ------------------------------------------------------------------------
    async def pause(self, wait: "Wait", seconds: float) -> None:
        """Wait ``seconds``, or raise what ended ``wait`` meanwhile."""
        timer = asyncio.ensure_future(sleep(seconds))

        try:
            await asyncio.wait(
                {timer, wait.over}, return_when=asyncio.FIRST_COMPLETED
            )

        finally:
            timer.cancel()

        wait.check()

    # ------------------------------------------------------------------------
    def end(self, wait: "Wait", how: Exception) -> None:
        """End ``wait`` now, its worker raising ``how``; a request still
        on its way is cancelled."""
        if wait.over.done():
            return

        wait.over.set_result(how)

        if wait.call is not None and not wait.call.future.done():
            self.cancel(wait.call)

    # ------------------------------------------------------------------------
    def answered(self, call: Call, answer: object) -> None:
        """``call`` has been answered, with an ``ApiError`` or a result,
        whether or not anyone still waits for it. Called before whoever
        waits can act on the answer. One that cannot be read may hold a
        login refused, so it counts as one."""
        servers = _servers(call.method)
        found = [answer] if isinstance(answer, ApiError) else []

        try:
            if call.method == "config.test" and isinstance(answer, dict):
                found = failures(answer)
                servers = frozenset({MAIL, FILTER})

            sent = _logins_in_result(answer)

            if sent:
                found = sent

            unaccepted = _rename_unsure(call, answer) or any(
                login_unaccepted(exc) for exc in found
            )

        except Exception:
            unaccepted = True

        if unaccepted:
            self.refusals += 1
            self.why = _halted_by(found)
            # Both: they share the password.
            self.accepted.clear()
            self.refused_by = servers
            self.works_again = False
            self.halt(call)

        elif found:
            if any(connection_failed(exc) for exc in found):
                self.accepted -= servers

        elif servers:
            self.accepted |= servers

            if self.refused_by and self.refused_by <= self.accepted:
                self.works_again = True

            if call.method != "config.test":
                self.told = False

    # ------------------------------------------------------------------------
    def halt(self, refused: Call) -> None:
        """Stop every retry, in its pause or sent, but the one whose own
        answer, ``refused``, this is. A first try is left alone, and is
        not tried again (:meth:`run`)."""
        for wait in list(self.waits):
            call = wait.call

            if not wait.retry or wait.failure is None or call is refused:
                continue

            if not wait.pausing and call is not None and call.succeeded:
                continue

            wait.failure.halted = self.why
            self.end(wait, wait.failure)
