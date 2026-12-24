"""``mailctl-tui config test``: the configuration check, printed to the
terminal without opening the interface (#608).

The API runs the check, as it does everything else; this starts it, asks
for ``config.test``, and words the document. The document comes whatever
the servers answered, so a failure shows the settings in use too. The
result is on stdout and everything else on stderr, what went wrong
included, and the exit status is ``mailctl config test``'s: 0 where both
servers connected, 1 for a failure, 2 for a command line the API rejected,
130 for one interrupted.
"""

import asyncio
import os
import signal
import sys
from getpass import getpass
from typing import Any

from .client import BAD_PARAMS, ApiClient, ApiError, ApiGone, Declined
from .render import alert_line, error_code, error_fields, error_message
from .text import one_line

__all__ = [
    "SETTINGS",
    "WORDS",
    "answers",
    "failures",
    "lines",
    "run",
    "server_state",
    "without_words",
]

WORDS = ["config", "test"]

FAILED = 1
REJECTED = 2
INTERRUPTED = 130

# The document's names for the settings, as the user is told them.
SETTINGS = {
    "provider": "Provider",
    "host": "Host",
    "user": "User",
    "source_folder": "Folder",
}


# ############################################################################
# The command line
# ############################################################################


# ----------------------------------------------------------------------------
def without_words(passed: list[str]) -> list[str] | None:
    """``passed`` with ``config test`` taken out, wherever it stands among
    the connection options; None where it is not there.

    No option can have taken the two words as its own: one takes a single
    value, so the API rejects any command line holding both."""
    for index in range(len(passed) - 1):
        if passed[index : index + 2] == WORDS:
            return passed[:index] + passed[index + 2 :]

    return None


# ############################################################################
# The document, in words
# ############################################################################


# ----------------------------------------------------------------------------
def _text(value: object) -> str:
    return "" if value is None else one_line(str(value))


# ----------------------------------------------------------------------------
def _source(source: dict | None) -> str:
    """Where one value came from, as the document records it."""
    if not source:
        return "unknown"

    kind, name = _text(source.get("kind")), _text(source.get("name"))

    if kind == "derived":
        return f"same as {name}"

    if kind == "prompt":
        return "typed when asked"

    if source.get("path"):
        return f"{kind} {_text(source['path'])}"

    return f"{kind} {name}" if kind == "flag" else kind


# ----------------------------------------------------------------------------
def _sources(sources: dict[str, dict | None]) -> str:
    """One source for all the parts said once, differing ones by part."""
    said = {_text(part): _source(item) for part, item in sources.items()}

    if len(set(said.values())) == 1:
        return next(iter(said.values()))

    return ", ".join(f"{part}: {words}" for part, words in said.items())


# ----------------------------------------------------------------------------
def _rows(rows: list[tuple[str, str]]) -> list[str]:
    """Indented rows, their values in one column."""
    width = max((len(label) for label, _ in rows), default=0) + 1

    return [f"  {label + ':':<{width}}  {value}" for label, value in rows]


# ----------------------------------------------------------------------------
def lines(document: dict[str, Any]) -> list[str]:
    """The ``config.test`` document as plain lines: the settings and where
    each came from, then what each server answered, or that it did not."""
    test = document["test"]
    settings = [
        (
            SETTINGS.get(item["name"], _text(item["name"])),
            f"{_text(item['value'])}  ({_source(item['source'])})",
        )
        for item in test["settings"]
    ]
    password = test["password"]
    settings.append(
        (
            "Password",
            f"{_text(password['state'])}  ({_source(password['source'])})"
            if password["source"]
            else _text(password["state"]),
        )
    )
    settings += [
        (
            _text(item["label"]),
            f"{_text(item['value'])}  ({_sources(item['sources'])})",
        )
        for item in test["connection"]
    ]

    read = ", ".join(_source(item) for item in test["sources"])

    return [
        f"Settings, read from: {read}",
        *_rows(settings),
        "",
        *_mail(test["mail"]),
        "",
        f"Filter server: {server_state(test['rules'])}",
    ]


# ----------------------------------------------------------------------------
def server_state(server: dict[str, Any]) -> str:
    """What came of one server. A document sent only where both connected,
    by an older mailctl, does not say."""
    if server.get("connected", True):
        return "connected"

    if (server.get("error") or {}).get("code") == "auth_failed":
        return "login refused"

    return "not connected" if server.get("tried") else "not tried"


# ----------------------------------------------------------------------------
def _mail(mail: dict[str, Any]) -> list[str]:
    state = f"Mail server: {server_state(mail)}"

    if "folders" not in mail:
        return [state]

    hidden = mail["unsubscribed"]
    folders = str(mail["folders"])

    if hidden is not None:
        folders += f" ({mail['folders'] - len(hidden)} subscribed)"

    answers = [
        ("Folders", folders),
        ("Folder separator", _text(mail["delimiter"])),
    ]

    if hidden:
        answers.append(
            ("Not subscribed", ", ".join(_text(name) for name in hidden))
        )

    answers += [
        (_text(fact["label"]), _text(fact["value"])) for fact in mail["facts"]
    ]

    return [state, *_rows(answers)]


# ----------------------------------------------------------------------------
def answers(document: object) -> bool:
    """Whether ``document`` holds a check at all; another version's may
    not."""
    return isinstance(document, dict) and isinstance(
        document.get("test"), dict
    )


# ----------------------------------------------------------------------------
def failures(document: dict[str, Any]) -> list[ApiError]:
    """What went wrong, each once and in the order the check met it: the
    password first, since with none neither server is tried."""
    test = document["test"]
    found: list[ApiError] = []

    for part in (test["password"], test["mail"], test["rules"]):
        error = part.get("error")

        if error and all(error != seen.data["error"] for seen in found):
            found.append(
                ApiError(FAILED, _text(error.get("message")), {"error": error})
            )

    return found


# ############################################################################
# Running it
# ############################################################################


# ----------------------------------------------------------------------------
def _say(words: str) -> None:
    print(f"mailctl-tui: {words}", file=sys.stderr)


# ----------------------------------------------------------------------------
def _rejected(exc: ApiError | ApiGone) -> bool:
    """Whether the API refused its command line. A bad value for a
    connection option counts: it has the same code as a bad setting from
    anywhere else, and only its ``option`` field tells them apart."""
    return error_code(exc) == "invalid_arguments" or "option" in error_fields(
        exc
    )


# ----------------------------------------------------------------------------
def _terminal() -> bool:
    """Whether getpass has a terminal to ask on: ``/dev/tty``, or stdin.
    With neither it would read the password from stdin and echo it."""
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)

    except OSError:
        return sys.stdin is not None and sys.stdin.isatty()

    os.close(fd)

    return True


class _Check:
    """One run of the check: the API started, asked, and closed."""

    # ------------------------------------------------------------------------
    def __init__(self, command: list[str]):
        self.interrupted = False
        self.undecodable = False
        self.client = ApiClient(
            command,
            on_notification=self.on_notification,
            on_request=self.on_request,
        )

    # ------------------------------------------------------------------------
    def on_notification(self, method: str, params: dict) -> None:
        document = params.get("document")

        if method == "server.alert" and isinstance(document, dict):
            _say(alert_line(document.get("alert", {})))

    # ------------------------------------------------------------------------
    async def on_request(self, method: str, params: dict) -> dict:
        """Answer ``credentials.prompt`` from the terminal, unechoed; the
        password goes into the reply and nowhere else.

        getpass holds the event loop on purpose: in a thread, Ctrl+C would
        leave it reading with the echo off. asyncio's own Ctrl+C handler
        only cancels a task, which cannot run meanwhile, so Python's
        stands in for it while getpass reads."""
        if method != "credentials.prompt" or not _terminal():
            raise Declined

        kept = signal.signal(signal.SIGINT, signal.default_int_handler)

        try:
            return {
                "password": getpass(
                    f"{one_line(str(params.get('prompt', '')))} "
                )
            }

        except KeyboardInterrupt:
            self.interrupted = True

            raise Declined from None

        except EOFError:
            raise Declined from None

        except UnicodeDecodeError:
            # It holds the bytes typed, so it goes no further.
            self.undecodable = True

            raise Declined from None

        finally:
            signal.signal(signal.SIGINT, kept)

    # ------------------------------------------------------------------------
    async def run(self) -> int:
        try:
            await self.client.start()
            await self.client.request("initialize")

            # A server that does not answer can take over a minute to fail,
            # and somebody watching should know what is waited on.
            if sys.stderr.isatty():
                _say("checking the mail server and the filter server ...")

            document = await self.document()

        except (ApiError, ApiGone) as exc:
            if self.interrupted:
                raise KeyboardInterrupt from None

            return self.failed(exc)

        finally:
            await self.client.close()

        if self.interrupted:
            raise KeyboardInterrupt

        if not answers(document):
            _say(
                "mailctl answered, but the TUI can't read its answer: the "
                "two may be of different versions"
            )

            return FAILED

        found = failures(document)

        # Before what went wrong, where both go to one terminal.
        print("\n".join(lines(document)), flush=True)

        return max((self.failed(exc) for exc in found), default=0)

    # ------------------------------------------------------------------------
    async def document(self) -> dict[str, Any]:
        """The check's document, whatever the servers answered; from a
        mailctl too old to give one then, the error it gives instead."""
        try:
            return await self.client.request("config.test", {"partial": True})

        except ApiError as exc:
            if exc.code != BAD_PARAMS:
                raise

        return await self.client.request("config.test")

    # ------------------------------------------------------------------------
    def failed(self, exc: ApiError | ApiGone) -> int:
        code = error_code(exc)

        if code == "password_declined" and self.undecodable:
            _say("the password given is not valid UTF-8; give it again")

        elif code == "password_declined":
            _say(
                "no password given"
                if _terminal()
                else "no password is set, and there is no terminal to ask "
                "for one"
            )

        elif isinstance(exc, ApiError):
            _say(error_message(exc))

        else:
            _say(one_line(str(exc)))

        return REJECTED if _rejected(exc) else FAILED


# ----------------------------------------------------------------------------
def run(command: list[str]) -> int:
    """Run the check through the API ``command`` starts; its exit status."""
    try:
        return asyncio.run(_Check(command).run())

    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)

        return INTERRUPTED
