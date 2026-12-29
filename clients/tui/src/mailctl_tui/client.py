"""A JSON-RPC 2.0 client of the mailctl API, over a child's stdio.

The API is a process this client starts: one JSON message per line on its
stdin and stdout, and diagnostics on its stderr (ADR 0008). Every request
gets an integer id; the API's own requests to us carry string ids, so the
two never meet.

The API may ask us something while one of our requests is waiting
(``credentials.prompt``), so the reader never blocks on an answer: each
request from the API is answered in a task of its own.
"""

import asyncio
import contextlib
import json
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

__all__ = [
    "BAD_PARAMS",
    "CANCELLED",
    "NO_METHOD",
    "ApiClient",
    "ApiError",
    "ApiGone",
    "Call",
    "Declined",
]

# A filter set or a message can make a document far longer than asyncio's
# 64 KiB default line limit, and a line cut short does not parse.
# TODO: #601 - api_line_limit (advanced): longest answer, bytes
LINE_LIMIT = 64 * 1024 * 1024

# The stderr lines kept to explain an API that ended unexpectedly.
# TODO: #601 - api_stderr_lines (advanced): error lines kept
STDERR_KEPT = 20

# The notification that asks the API to stop a request it has in hand, and
# the code it refuses one with that it stopped in time, nothing written.
CANCEL_METHOD = "$/cancelRequest"
CANCELLED = -32800

# JSON-RPC's code for a method the API does not have: an older mailctl.
NO_METHOD = -32601

# And for a parameter it does not know: older too, where the method is there.
BAD_PARAMS = -32602

# How long quitting waits for the API to end before ending it: a moment
# for a read, which writes nothing, and longer for a change, so one already
# under way can finish rather than be cut off (#514).
# TODO: #601 - quit_read_wait (advanced): wait on quitting, a read
CLOSE_READ = 1.0
# TODO: #601 - quit_change_wait (advanced): the same, a change
CLOSE_WRITE = 5.0

Notification = Callable[[str, dict], None]
ServerRequest = Callable[[str, dict], Awaitable[dict]]
Gone = Callable[[str], None]
Answered = Callable[["Call", object], None]
Sending = Callable[["Call"], None]


class ApiError(Exception):
    """The API answered a request with an error.

    ``code`` is the JSON-RPC code and ``data`` the error document, whose
    own ``code`` is what to branch on (ADR 0008 *Errors keep their codes*).

    What the TUI's retries add (:mod:`.retry`): ``tries``, how many times
    the request was sent; ``read``, that it was a read a screen waited for,
    so that it changed nothing; ``halted``, why it was not sent again,
    where that is a login not accepted meanwhile; ``redo``, which starts
    the read again as the user first asked for it, where that can be done;
    and ``asks``, None where the TUI was not asked for the password in this
    run, else the key that asks for it again on the screen that sent the
    request, empty where only the key that sent it does (#529).
    """

    # ------------------------------------------------------------------------
    def __init__(self, code: int, message: str, data: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data or {}
        self.tries = 1
        self.read = False
        self.halted = ""
        self.redo: Callable[[], object] | None = None
        self.asks: str | None = None


class ApiGone(Exception):
    """The API process ended, or could not be started."""


class Declined(Exception):
    """Raised by a server-request handler to answer with a refusal."""


class Call:
    """One request sent: its id, its method, and the answer to come;
    ``doing``, what it does in the user's words, where the sender gave
    them; and whether it has been asked to stop.

    A call that is cancelled keeps waiting for its answer, since the API
    answers every request, and the answer says whether it ran."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        ident: int,
        method: str,
        future: asyncio.Future,
        doing: str = "",
    ):
        self.ident = ident
        self.method = method
        self.future = future
        self.doing = doing
        self.stopped = False

    # ------------------------------------------------------------------------
    @property
    def succeeded(self) -> bool:
        """Whether it has been answered, and not with an error."""
        return (
            self.future.done()
            and not self.future.cancelled()
            and self.future.exception() is None
        )


class ApiClient:
    """One API process and the conversation with it."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        command: list[str],
        *,
        on_notification: Notification,
        on_request: ServerRequest,
        on_gone: Gone | None = None,
        on_answer: Answered | None = None,
        on_send: Sending | None = None,
        env: dict[str, str] | None = None,
    ):
        self.command = command
        self.stderr: deque[str] = deque(maxlen=STDERR_KEPT)
        self._env = env
        self._on_notification = on_notification
        self._on_request = on_request
        self._on_gone = on_gone
        self._on_answer = on_answer
        self._on_send = on_send
        self._closing = False
        self._calls: dict[int, Call] = {}
        self._process: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future] = {}
        # Every request the API has not answered, oldest first, one nobody
        # waits for any more included: the API may still be on it.
        self.outstanding: dict[int, Call] = {}
        self._next = 0
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------------
    async def start(self) -> None:
        try:
            self._process = await asyncio.create_subprocess_exec(
                *self.command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._env,
                limit=LINE_LIMIT,
                # Ctrl+C in the user's editor ends what is in the TUI's own
                # group (#540 - reply). A session, not a group alone: a
                # password command that reads the terminal from a group in
                # the background is stopped by the system, and mailctl with
                # it; one with no terminal is refused at once.
                start_new_session=True,
            )

        except OSError as exc:
            raise ApiGone(
                f"could not start {self.command[0]!r}: {exc.strerror}"
            ) from exc

        self._spawn(self._read_stdout())
        self._spawn(self._read_stderr())

    # ------------------------------------------------------------------------
    def _spawn(self, coroutine: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------------
    async def send(
        self, method: str, params: dict | None = None, doing: str = ""
    ) -> Call:
        """Send a request and return its call, whose future holds the
        result, or ``ApiError`` for an error answer and ``ApiGone`` once the
        process has ended."""
        self._next += 1
        ident = self._next
        future = asyncio.get_running_loop().create_future()
        call = Call(ident, method, future, doing)
        self._pending[ident] = future
        self._calls[ident] = call
        self.outstanding[ident] = call
        future.add_done_callback(lambda done: self._settled(ident, done))

        # Told first, so that a cancel it asks for goes ahead of this one.
        if self._on_send is not None:
            self._on_send(call)

        message: dict = {"jsonrpc": "2.0", "id": ident, "method": method}

        if params is not None:
            message["params"] = params

        try:
            await self._send(message)

        except ApiGone:
            self._pending.pop(ident, None)
            self._calls.pop(ident, None)
            self.outstanding.pop(ident, None)

            raise

        return call

    # ------------------------------------------------------------------------
    def _settled(self, ident: int, future: asyncio.Future) -> None:
        """Forget an answered call. Its error is taken here, so an answer
        nobody waits for any more is not reported as never read."""
        self._calls.pop(ident, None)

        if not future.cancelled():
            future.exception()

    # ------------------------------------------------------------------------
    async def request(
        self, method: str, params: dict | None = None, doing: str = ""
    ) -> Any:
        """Send a request and return its result; raise ``ApiError`` for
        an error answer and ``ApiGone`` once the process has ended.

        Cancelling the task that waits asks the API to stop the request,
        and its answer, should one still come, is dropped."""
        call = await self.send(method, params, doing)

        try:
            return await call.future

        except asyncio.CancelledError:
            self._pending.pop(call.ident, None)
            self._calls.pop(call.ident, None)
            self.cancel(call)

            raise

    # ------------------------------------------------------------------------
    def cancel(self, call: Call) -> None:
        """Ask the API to stop ``call``, at once and without waiting; its
        answer still comes to the call's future, should anyone want it."""
        call.stopped = True
        self._cancel(call.ident)

    # ------------------------------------------------------------------------
    async def close(self) -> None:
        """Shut the API down if it is still there, and wait for it.

        With nothing waiting, ``shutdown`` ends it. With a request still
        in hand, a ``shutdown`` would queue behind it, so each is asked to
        stop and the API's input is ended instead, which ends it as well;
        it is ended outright after a moment, or after longer where a
        change may be under way (#514)."""
        process = self._process
        self._closing = True

        if process is None or process.returncode is not None:
            return

        waiting = list(self._calls.values())

        if not waiting:
            with contextlib.suppress(ApiError, ApiGone, TimeoutError):
                # TODO: #601 - quit_ask_wait (advanced): seconds
                await asyncio.wait_for(self.request("shutdown"), timeout=2)

        for call in waiting:
            self._cancel(call.ident)

        writing = any(call.method.endswith(".execute") for call in waiting)

        if process.stdin is not None:
            process.stdin.close()

        try:
            await asyncio.wait_for(
                process.wait(), timeout=CLOSE_WRITE if writing else CLOSE_READ
            )

        except TimeoutError:
            process.kill()
            await process.wait()

    # ------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        """Whether the API process is there to answer."""
        process = self._process

        return process is not None and process.returncode is None

    # ------------------------------------------------------------------------
    async def _send(self, message: dict) -> None:
        process = self._process

        if process is None or process.stdin is None:
            raise ApiGone("the API is not running")

        try:
            process.stdin.write(json.dumps(message).encode("ascii") + b"\n")
            await process.stdin.drain()

        except (BrokenPipeError, ConnectionResetError) as exc:
            raise ApiGone(self._ended()) from exc

    # ------------------------------------------------------------------------
    def _cancel(self, ident: int) -> None:
        """Ask the API to stop request ``ident``, without waiting: the
        task asking is being cancelled, and an API gone has nothing to
        stop."""
        process = self._process
        message = {
            "jsonrpc": "2.0",
            "method": CANCEL_METHOD,
            "params": {"id": ident},
        }

        if process is None or process.stdin is None:
            return

        with contextlib.suppress(OSError, RuntimeError):
            process.stdin.write(json.dumps(message).encode("ascii") + b"\n")

    # ------------------------------------------------------------------------
    async def _read_stdout(self) -> None:
        assert self._process is not None and self._process.stdout is not None

        while line := await self._process.stdout.readline():
            try:
                message = json.loads(line)

            except ValueError:
                continue

            if isinstance(message, dict):
                self._dispatch(message)

        await self._process.wait()
        gone = ApiGone(self._ended())

        for future in self._pending.values():
            if not future.done():
                future.set_exception(gone)

        self._pending.clear()
        self.outstanding.clear()

        if self._on_gone is not None and not self._closing:
            self._on_gone(str(gone))

    # ------------------------------------------------------------------------
    async def _read_stderr(self) -> None:
        assert self._process is not None and self._process.stderr is not None

        while line := await self._process.stderr.readline():
            self.stderr.append(line.decode("utf-8", "replace").rstrip("\n"))

    # ------------------------------------------------------------------------
    def _dispatch(self, message: dict) -> None:
        method = message.get("method")

        if isinstance(method, str) and "id" in message:
            self._spawn(self._answer(message["id"], method, message))

        elif isinstance(method, str):
            params = message.get("params")
            self._on_notification(
                method, params if isinstance(params, dict) else {}
            )

        else:
            ident = message.get("id")

            if not isinstance(ident, int):
                return

            call = self.outstanding.pop(ident, None)
            future = self._pending.pop(ident, None)
            error = message.get("error")
            answer = (
                ApiError(
                    int(error.get("code", 0)),
                    str(error.get("message", "")),
                    error.get("data"),
                )
                if isinstance(error, dict)
                else message.get("result")
            )

            # Told first, and of an answer nobody waits for too.
            # Whatever it raises, the answers after this one are still to
            # be read, and this one goes to whoever waits (#599).
            if call is not None and self._on_answer is not None:
                with contextlib.suppress(Exception):
                    self._on_answer(call, answer)

            if future is None or future.done():
                return

            if isinstance(answer, ApiError):
                future.set_exception(answer)

            else:
                future.set_result(answer)

    # ------------------------------------------------------------------------
    async def _answer(self, ident: object, method: str, message: dict) -> None:
        """Answer one request from the API, with what the handler gives.

        The reply is built and written here and nowhere else, and nothing
        holds it afterwards: for ``credentials.prompt`` it is the password.
        """
        params = message.get("params")

        try:
            result = await self._on_request(
                method, params if isinstance(params, dict) else {}
            )
            reply: dict = {"jsonrpc": "2.0", "id": ident, "result": result}

        except Declined:
            reply = {
                "jsonrpc": "2.0",
                "id": ident,
                "error": {"code": 1, "message": "declined"},
            }

        except Exception as exc:
            # Let through, asyncio would print it, and it may hold what was
            # typed; and the API would wait for a reply that never comes.
            reply = {
                "jsonrpc": "2.0",
                "id": ident,
                "error": {
                    "code": 1,
                    "message": f"unexpected {type(exc).__name__}",
                },
            }

        with contextlib.suppress(ApiGone):
            await self._send(reply)

    # ------------------------------------------------------------------------
    def _ended(self) -> str:
        code = self._process.returncode if self._process else None
        said = "; ".join(line for line in self.stderr if line.strip())
        ended = f"the API ended (exit {code})"

        return f"{ended}: {said}" if said else ended
