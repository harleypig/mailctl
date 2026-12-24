"""Check the connection and Test the servers: ``config.test`` and
``server.test`` asked from the interface, each in a popup over whatever
screen the user is on (#527).

Each opens at once and says what it is doing, since the API serves one
request at a time and may still be on another: that is what tells a user
whose screen is stuck that it is the server, not the TUI. The answer comes
in the same popup, what the user can act on first.
"""

import asyncio
import time
from pathlib import Path
from typing import ClassVar, NamedTuple

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.widget import Widget
from textual.widgets import Button, Static
from textual.worker import Worker

from .client import BAD_PARAMS, NO_METHOD, ApiError, ApiGone, Call
from .configtest import SETTINGS, answers, failures, server_state
from .frame import Framed
from .offer import CHECK, SECTIONS, bindings, command, key_words
from .popup import Popup
from .render import error_code, error_message, fold
from .scroll import ScrollPane
from .settings import home_words
from .text import block, one_line
from .wait import INDICATOR

__all__ = [
    "CheckFailed",
    "CheckScreen",
    "ConnectionCheck",
    "Report",
    "Row",
    "ServersTest",
    "connection_rows",
    "servers_rows",
]

# The popup's rows outside what scrolls: its border, and its buttons under
# a blank row; and the columns outside it: its border and padding.
AROUND = 4
BESIDE = 4
# TODO: #601 - popup_width (advanced): a popup's width
WIDTH = 74

# How long a check runs before it says that a server may take its time,
# and the most rows another request's failure may take over the buttons.
# TODO: #601 - check_slow_after (advanced): when it says so
SLOW = 10.0
# TODO: #601 - check_failure_rows (advanced): most rows
FAILURE_ROWS = 8

SILENT = "mailctl can wait over a minute for a server that does not answer."

# What the user puts right in the password file itself, which mailctl reads
# again at the next check; and what may be that or a setting to change.
MENDED = frozenset(
    {"password_file_mode", "password_file_empty", "password_file_not_utf8"}
)
MENDED_OR_SET = frozenset(
    {
        "password_file_unreadable",
        "password_command_failed",
        "password_command_no_output",
        "password_command_not_utf8",
    }
)

# The codes after which mailctl forgets a password typed for it, whatever
# the other server made of that password.
NO_LOGIN = frozenset(
    {"auth_failed", "credentials_not_ascii", "credentials_not_utf8"}
)


class Row(NamedTuple):
    """Words on a line of their own; where they wrap, each further line
    starts at column ``hang``. ``api`` marks the ones mailctl's API wrote,
    or that name its settings."""

    words: str
    hang: int = 0
    api: bool = False


BLANK = Row("")


class Report(Static):
    """Rows of words, wrapped at the width there is, each with a hanging
    indent of its own."""

    DEFAULT_CSS = """
    Report {
        width: 100%;
        height: auto;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, **kwargs) -> None:
        super().__init__("", markup=False, **kwargs)
        self.rows: list[Row] = []

    # ------------------------------------------------------------------------
    def put(self, rows: list[Row]) -> None:
        if rows != self.rows:
            self.rows = rows
            self.refresh(layout=True)

    # ------------------------------------------------------------------------
    def laid(self, width: int) -> list[str]:
        found = []

        for row in self.rows:
            first, *rest = row.words.split("\n")
            hang = " " * row.hang
            found += fold(first, width, hang)

            for line in rest:
                found += fold(hang + line, width, hang)

        return found

    # ------------------------------------------------------------------------
    def get_content_height(self, container, viewport, width: int) -> int:
        return len(self.laid(width))

    # ------------------------------------------------------------------------
    def render(self) -> Text:
        return Text("\n".join(self.laid(self.content_size.width or WIDTH)))


# ############################################################################
# The documents, in words
# ############################################################################


# ----------------------------------------------------------------------------
def _pairs(
    pairs: list[tuple[str, str]], gap: int = 2, api: bool = False
) -> list[Row]:
    """Indented rows, their values in one column."""
    width = max((len(label) for label, _ in pairs), default=0) + 1 + gap

    return [
        Row(f"  {label + ':':<{width}}{value}", 2 + width, api)
        for label, value in pairs
    ]


# ----------------------------------------------------------------------------
def _said(message: object, indent: int, hang: int) -> Row:
    """What mailctl said, whole: it may name a file whose mode the user
    has to change, and never holds the password."""
    return Row(" " * indent + one_line(str(message)), hang, True)


# ----------------------------------------------------------------------------
def _names(names: list) -> str:
    return ", ".join(one_line(str(name)) for name in names) or "none"


# ----------------------------------------------------------------------------
def _kind(source: dict | None) -> str:
    """The kind of place a value came from, never which file: the heading
    over the settings names those (#527, 5.6)."""
    if not source:
        return "unknown"

    kind = one_line(str(source.get("kind")))

    if kind == "derived":
        name = str(source.get("name"))

        return f"same as {SETTINGS.get(name, one_line(name))} above"

    return "typed when asked" if kind == "prompt" else kind


# ----------------------------------------------------------------------------
def _kinds(sources: dict[str, dict | None]) -> str:
    """One kind for all the parts said once, differing ones by part."""
    said = {one_line(part): _kind(item) for part, item in sources.items()}

    if len(set(said.values())) == 1:
        return next(iter(said.values()))

    return ", ".join(f"{part}: {words}" for part, words in said.items())


# ----------------------------------------------------------------------------
def _consulted(source: dict) -> str:
    """A place the settings were read from, with its path."""
    kind = one_line(str(source.get("kind")))
    path = source.get("path")

    return f"{kind} {one_line(home_words(Path(path)))}" if path else kind


# ----------------------------------------------------------------------------
def _password(password: dict) -> str:
    """Whether the password is set and the kind of place it came from, and
    never which file that is."""
    state = one_line(str(password["state"]))
    kind = (password.get("source") or {}).get("kind")

    if kind == "prompt":
        return "set, typed when asked"

    if kind in ("config file", "env file", "environment"):
        return f"{state}, from the {kind}"

    return state


# ----------------------------------------------------------------------------
def _settings(test: dict) -> list[Row]:
    read = ", ".join(_consulted(item) for item in test["sources"])
    pairs = [
        (
            SETTINGS.get(item["name"], one_line(str(item["name"]))),
            f"{one_line(str(item['value'] or ''))} ({_kind(item['source'])})",
        )
        for item in test["settings"]
    ]
    folder = [pair for pair in pairs if pair[0] == SETTINGS["source_folder"]]
    pairs = [pair for pair in pairs if pair not in folder]
    pairs.append(("Password", _password(test["password"])))
    pairs += [
        (
            one_line(str(item["label"])),
            f"{one_line(str(item['value']))} ({_kinds(item['sources'])})",
        )
        for item in test["connection"]
    ]

    return [
        Row("Settings in use, read when mailctl started"),
        Row(f"From: {read}", 0, True),
        *_pairs(pairs + folder, gap=1, api=True),
    ]


# ----------------------------------------------------------------------------
def _advice(codes: set[str]) -> Row:
    """What to do about the failures ``codes`` name."""
    after = "start the TUI again: mailctl reads them once, when it starts."
    again = f"{CheckScreen.again_key()} checks again."
    mended = f"Once that is put right, {again}"

    if "tls_failed" in codes:
        # Often the network itself, as a hotel's sign-in page (#591).
        return Row(
            f"Try a network you trust first; {again} If it fails there too, "
            f"check the settings. After changing one, {after}"
        )

    if codes & MENDED:
        return Row(mended)

    if codes & MENDED_OR_SET:
        return Row(f"{mended} After changing a setting, {after}")

    if "connection_failed" in codes:
        return Row(
            "If the network is fine, check the settings. After changing "
            f"one, {after}"
        )

    return Row(f"After changing a setting, {after}")


# ----------------------------------------------------------------------------
def _code(server: dict) -> str:
    return str((server.get("error") or {}).get("code") or "")


# ----------------------------------------------------------------------------
def _verdict(servers: tuple[dict, dict]) -> str:
    states = [server_state(server) for server in servers]

    if "login refused" in states:
        return "A server refused the login."

    lost = [
        _code(server)
        for server, state in zip(servers, states, strict=True)
        if state == "not connected"
    ]
    untried = states.count("not tried")

    # One that answered may still have failed: at TLS, say.
    if any(code != "connection_failed" for code in lost):
        which = "either" if len(lost) == 2 else "one"

        return f"mailctl could not connect to {which} server."

    if len(lost) == 2:
        return "Neither server answered."

    if lost:
        return "One server did not answer."

    if untried == 2:
        return "Neither server could be tried."

    if untried:
        return "One server could not be tried."

    return "Both servers answered."


# ----------------------------------------------------------------------------
def _servers(test: dict) -> list[Row]:
    rows = []

    for label, server in (("Mail", test["mail"]), ("Filter", test["rules"])):
        words = server_state(server)

        if address := server.get("address"):
            host = one_line(str(address.get("host")))
            words += f" ({host}:{address.get('port')})"

        if (folders := server.get("folders")) is not None:
            words += f", {folders} folder{'' if folders == 1 else 's'}"

        label = f"{label} server:"
        rows.append(Row(f"  {label:<16}{words}", 18))

        if error := server.get("error"):
            rows.append(_said(error.get("message"), 4, 4))

    return rows


# ----------------------------------------------------------------------------
def connection_rows(document: dict) -> list[Row]:
    """The ``config.test`` document: the answer first, then each server,
    then, after what to do about a failure, the settings."""
    test = document["test"]
    servers = (test["mail"], test["rules"])
    codes = {_code(server) for server in servers} - {""}

    if error := test["password"].get("error"):
        first = Row(
            f"Not checked: {one_line(str(error.get('message')))}", 2, True
        )

    else:
        first = Row(_verdict(servers))

    rows = [first, *_servers(test), BLANK]

    if error:
        codes.add(str(error.get("code")))

    if codes:
        rows += [_advice(codes), BLANK]

    return rows + _settings(test)


# ----------------------------------------------------------------------------
def _failure_rows(exc: ApiError, noun: str, first: str) -> list[Row]:
    """A check that came back as one error, from which nothing says what
    the other server would have answered."""
    return [
        Row(first),
        _said(error_message(exc), 2, 4),
        BLANK,
        Row(
            f"The {noun} stops at the first problem, so one server may not "
            "have been tried."
        ),
        BLANK,
    ]


# ----------------------------------------------------------------------------
def _baseline(baseline: dict) -> Row:
    if not baseline.get("checked"):
        message = one_line(
            str((baseline.get("error") or {}).get("message") or "")
        )

        return Row(
            f"  The saved baseline could not be compared: {message}", 4, True
        )

    taken = one_line(str(baseline["taken"])).partition("T")[0]

    return Row(
        f"  Changes since the baseline of {taken}: "
        f"{len(baseline['serious'])} serious, "
        f"{len(baseline['informational'])} other",
        4,
    )


# ----------------------------------------------------------------------------
def servers_rows(document: dict) -> list[Row]:
    """The ``server.test`` document: what the user can act on first, and
    the servers' own names for what they can do last."""
    test = document["test"]
    mail, rules = test["mail"], test["rules"]
    hidden = mail["unsubscribed"]
    folders = str(mail["folders"])

    if hidden is not None:
        folders += f", {mail['folders'] - len(hidden)} shown in webmail"

    answers = [
        ("Folders", folders),
        ("Folder separator", one_line(str(mail["delimiter"] or "none"))),
    ]

    if hidden:
        answers.append(("Not in webmail", _names(hidden)))

    rows = [Row("Mail server: connected"), *_pairs(answers), BLANK]
    extensions = rules["extensions"]
    missing = [
        item["name"]
        for item in extensions
        if item["required"] and not item["advertised"]
    ]
    off = [
        f"{item['name']} ({_kind(item['disabled_by'])})"
        for item in extensions
        if item["disabled_by"]
    ]
    sets = [
        ("Filter set in use", one_line(str(rules["active"] or "none"))),
        ("Other filter sets", _names(rules["others"])),
    ]

    if missing:
        them = "it" if len(missing) == 1 else "them"
        sets.append(
            (
                "Missing",
                f"{_names(missing)} (mailctl's filters can need {them})",
            )
        )

    if off:
        sets.append(("Turned off by you", _names(off)))

    # The names of sets and extensions are the server's.
    rows += [Row("Filter server: connected"), *_pairs(sets, api=True)]

    if baseline := test["baseline"]:
        rows.append(_baseline(baseline))

    rows.append(BLANK)

    if unknown := test["unrecognised"]:
        halves = " and ".join(
            f"the {one_line(str(x))} server" for x in unknown
        )
        rows += [Row(f"mailctl does not recognise: {halves}"), BLANK]

    if notes := test["notes"]:
        rows += [
            Row("Notes from mailctl"),
            *(Row(f"  {block(str(note))}", 2, True) for note in notes),
            BLANK,
        ]

    details = [
        (one_line(str(fact["label"])), block(str(fact["value"])))
        for fact in mail["facts"]
    ]

    if extensions:
        details += [
            (
                label,
                _names(
                    [x["name"] for x in extensions if x["advertised"] is have]
                ),
            )
            for label, have in (("Offers", True), ("Lacks", False))
        ]

    return [
        *rows,
        Row("Details, for reporting a problem"),
        *_pairs(details, api=True),
    ]


# ############################################################################
# The popups
# ############################################################################


# ----------------------------------------------------------------------------
class CheckFailed(ApiError):
    """A ``config.test`` answered in full with no login made, raised as the
    failure it holds, so that ``MailctlApp.logging_in`` takes it as any
    request's: a password just typed and refused is asked for again, and
    nothing is read again for a login that never was."""

    # ------------------------------------------------------------------------
    def __init__(self, document: dict, found: ApiError):
        super().__init__(found.code, found.message, found.data)
        self.document = document


class Unreadable(Exception):
    """mailctl answered with no document of a check (#591)."""


# ----------------------------------------------------------------------------
def no_login(document: dict) -> ApiError | None:
    """The failure of a document whose login was refused, whose password
    one server could not be sent, so mailctl has forgotten it, or where
    neither server connected."""
    test = document["test"]
    servers = (test["mail"], test["rules"])
    found = failures(document)

    for exc in found:
        if error_code(exc) in NO_LOGIN:
            return exc

    if any(server_state(server) == "connected" for server in servers):
        return None

    return found[0] if found else None


class CheckScreen(Popup):
    """One request about the servers, run as the popup opens and again on
    Ctrl+R: what it waits for while it runs, then its answer.

    The focus is on the words, and goes back to them as the answer comes,
    so a second Enter neither stops the check nor closes an answer nobody
    has read."""

    SCREEN = CHECK
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CHECK)]

    DEFAULT_CSS = f"""
    CheckScreen ScrollPane {{
        height: auto;
    }}
    CheckScreen #check-words {{
        margin: 1 0 0 0;
    }}
    CheckScreen #check-others {{
        max-height: {FAILURE_ROWS};
        margin: 1 0 0 0;
        display: none;
    }}
    """

    ACTION: ClassVar[str]
    METHOD: ClassVar[str]
    # What it does, as the wait says it, and the one word for it.
    DOING: ClassVar[str]
    NOUN: ClassVar[str]
    # "Check" or "Test": what the button does again, and what was stopped.
    VERB: ClassVar[str]

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__(
            command("anywhere", self.ACTION).description,
            [],
            (("again", f"{self.VERB} again  {self.again_key()}"),),
        )
        self.running = False
        self.can_again = False
        self.call: Call | None = None
        self.worker: Worker[None] | None = None
        self.started = 0.0
        self.waiting_turn: bool | None = None
        self.tick = 0
        self.others: list[str] = []

    # ------------------------------------------------------------------------
    @staticmethod
    def again_key() -> str:
        return key_words(str(command(CHECK, "again").key))

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with ScrollPane():
            yield Report(id="check-words")

        others = ScrollPane(id="check-others")
        others.can_focus = False

        with others:
            yield Report(id="check-failures")

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.begin()
        # TODO: #601 - wait_tick (advanced): indicator's step, seconds
        self.set_interval(0.1, self.show_running)

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        return self.query(ScrollPane).first()

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.fit(event.size.width, event.size.height)

    # ------------------------------------------------------------------------
    def fit(self, width: int, height: int) -> None:
        """Give the words what the buttons and the failures leave, so the
        buttons are always in view."""
        failures = self.query_one("#check-failures", Report)
        taken = AROUND

        if self.others:
            lines = failures.laid(min(width, WIDTH) - BESIDE)
            taken += min(len(lines), FAILURE_ROWS) + 1

        self.start().styles.max_height = max(1, height - taken)

    # ------------------------------------------------------------------------
    # Running it
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def begin(self) -> None:
        self.running = True
        self.can_again = False
        self.call = None
        self.waiting_turn = None
        self.others = []
        self.show_others()
        self.query_one("#close", Button).label = "Stop  Esc"
        self.query_one("#again", Button).display = False
        self.start().focus()
        self.show_running()
        self.worker = self.run_check()

    # ------------------------------------------------------------------------
    @work(group="check")
    async def run_check(self) -> None:
        rows, again = await self.outcome()

        # As in ``Gated.ask``: the app is ending, its widgets perhaps gone.
        if self.app.is_running and self.is_attached:
            self.answered(rows, again)

    # ------------------------------------------------------------------------
    async def outcome(self) -> tuple[list[Row], bool]:
        """Run the check: what it came to, and whether it can be run
        again."""
        again = f"{self.again_key()} {self.VERB.lower()}s again."

        try:
            document = await self.mailctl.logging_in(self.send, None)

        except CheckFailed as exc:
            document = exc.document

        except ApiGone:
            return [Row(f"mailctl stopped before it answered. {again}")], True

        except Unreadable:
            unread = (
                "mailctl answered, but the TUI can't read its answer. The "
                f"two may be of different versions. {again}"
            )

            return [Row(unread)], True

        except ApiError as exc:
            if exc.code == NO_METHOD:
                too_old = (
                    f"This mailctl is too old for the {self.NOUN}. Update "
                    "mailctl to use it."
                )

                return [Row(too_old)], False

            if error_code(exc) == "password_declined":
                return [self.undone()], True

            return self.failed_rows(exc), True

        return self.rows(document), True

    # ------------------------------------------------------------------------
    def undone(self) -> Row:
        return Row(
            f"Not {self.VERB.lower()}ed: no password given. "
            f"{self.again_key()} asks again."
        )

    # ------------------------------------------------------------------------
    async def send(self) -> dict:
        return await self.put(self.METHOD)

    # ------------------------------------------------------------------------
    async def put(self, method: str, params: dict | None = None) -> dict:
        client = self.mailctl.client
        self.call = call = await client.send(method, params, self.DOING)

        try:
            # Shielded, so the call stays the client's until it is
            # answered: a check begun meanwhile has to wait for it.
            document = await asyncio.shield(call.future)

        except asyncio.CancelledError:
            client.cancel(call)

            raise

        if not answers(document):
            raise Unreadable

        return document

    # ------------------------------------------------------------------------
    def rows(self, document: dict) -> list[Row]:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def failed_rows(self, exc: ApiError) -> list[Row]:
        raise NotImplementedError

    # ------------------------------------------------------------------------
    def answered(self, rows: list[Row], again: bool) -> None:
        self.running = False
        self.can_again = again
        self.query_one("#check-words", Report).put(rows)
        self.query_one("#close", Button).label = "Close  Esc"
        self.query_one("#again", Button).display = again
        pane = self.start()
        pane.scroll_home(animate=False)
        pane.focus()

    # ------------------------------------------------------------------------
    # What it says while it runs
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def ahead(self) -> list[Call]:
        """Every request sent before this one that mailctl has not
        answered, the oldest first; one stopped included, since mailctl may
        still be busy with it."""
        return [
            call
            for call in self.mailctl.client.outstanding.values()
            if self.call is None or call.ident < self.call.ident
        ]

    # ------------------------------------------------------------------------
    def show_running(self) -> None:
        if not self.running:
            return

        ahead = self.ahead()

        if bool(ahead) is not self.waiting_turn:
            # The seconds are of what the line says, so they start again.
            self.waiting_turn = bool(ahead)
            self.started = time.monotonic()

        self.tick += 1
        seconds = time.monotonic() - self.started
        frame = INDICATOR[self.tick % len(INDICATOR)]
        rows = [Row(f"{frame} {self.doing(ahead)} ... {int(seconds)} s")]
        said = f"The {self.NOUN} starts when that ends." if ahead else ""

        if seconds >= SLOW:
            said = f"{said} {SILENT}".strip()

        if said:
            rows += [BLANK, Row(said)]

        if ahead and (stops := self.stops()):
            rows += [BLANK, Row(stops)]

        self.query_one("#check-words", Report).put(rows)

    # ------------------------------------------------------------------------
    def doing(self, ahead: list[Call]) -> str:
        if not ahead:
            return self.DOING

        oldest = ahead[0]

        if not oldest.doing:
            return "Waiting for mailctl to finish an earlier request"

        stopped = " (stopped)" if oldest.stopped else ""

        return (
            f"Waiting for mailctl to finish: {one_line(oldest.doing)}{stopped}"
        )

    # ------------------------------------------------------------------------
    def under(self) -> Framed | None:
        """The screen this one is over, where it is one of a section's."""
        stack = self.app.screen_stack
        place = stack.index(self) if self in stack else 0
        under = stack[place - 1] if place else None

        return under if isinstance(under, Framed) else None

    # ------------------------------------------------------------------------
    def stops(self) -> str:
        """What Escape stops, where the screen under this waits on a read
        that a second one would stop."""
        under = self.under()

        if under is None or under.wait is None or under.wait.write:
            return ""

        return (
            f"Esc stops the {self.NOUN}; Esc again, on "
            f"{dict(SECTIONS)[under.SECTION]}, stops the read."
        )

    # ------------------------------------------------------------------------
    # Another request's failure
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def add_failure(self, words: str) -> None:
        """Another request failed while this is up: a line over the
        buttons, not a popup over the answer the user came for."""
        if words not in self.others:
            self.others.append(words)
            self.show_others()

    # ------------------------------------------------------------------------
    def show_others(self) -> None:
        self.query_one("#check-failures", Report).put(
            [Row(words, 2, True) for words in self.others]
        )
        self.query_one("#check-others").display = bool(self.others)
        self.fit(self.app.size.width, self.app.size.height)

    # ------------------------------------------------------------------------
    # Its keys and buttons
    # ------------------------------------------------------------------------

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        return action != "again" or self.can_again

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        if ident == "again":
            self.action_again()

        else:
            self.action_back()

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        if not self.is_active:
            return

        under = self.under()
        running, self.running = self.running, False

        if running and self.worker is not None:
            self.worker.cancel()

        self.dismiss(None)

        if running and under is not None:
            under.show_status(f"{self.VERB} stopped.")

    # ------------------------------------------------------------------------
    def action_again(self) -> None:
        if self.can_again and not self.running:
            self.begin()


class ConnectionCheck(CheckScreen):
    """Whether both servers answer, and the settings in use."""

    ACTION = "check_connection"
    METHOD = "config.test"
    DOING = "Checking the connection"
    NOUN = "check"
    VERB = "Check"

    # ------------------------------------------------------------------------
    async def send(self) -> dict:
        try:
            document = await self.put(self.METHOD, {"partial": True})

        except ApiError as exc:
            if exc.code != BAD_PARAMS:
                raise

            # mailctl 1.1 has the method and not the parameter.
            document = await self.put(self.METHOD)

        if (found := no_login(document)) is not None:
            raise CheckFailed(document, found)

        return document

    # ------------------------------------------------------------------------
    def rows(self, document: dict) -> list[Row]:
        error = document["test"]["password"].get("error") or {}

        if error.get("code") == "password_declined":
            return [self.undone()]

        return connection_rows(document)

    # ------------------------------------------------------------------------
    def failed_rows(self, exc: ApiError) -> list[Row]:
        known = [
            (label, value)
            for label, value in (
                ("User", self.mailctl.account),
                ("Host", self.mailctl.host),
            )
            if value
        ]

        return [
            *_failure_rows(exc, self.NOUN, "The check failed. mailctl said:"),
            Row("Settings in use"),
            *_pairs(known, gap=1),
            Row("'mailctl config test', in a terminal, lists them all."),
            BLANK,
            _advice({error_code(exc)}),
        ]


class ServersTest(CheckScreen):
    """What each server can do, and what mailctl makes of it."""

    ACTION = "test_servers"
    METHOD = "server.test"
    DOING = "Testing the servers"
    NOUN = "test"
    VERB = "Test"

    # ------------------------------------------------------------------------
    def rows(self, document: dict) -> list[Row]:
        return servers_rows(document)

    # ------------------------------------------------------------------------
    def failed_rows(self, exc: ApiError) -> list[Row]:
        check = command("anywhere", ConnectionCheck.ACTION)

        return [
            *_failure_rows(
                exc,
                self.NOUN,
                "The servers could not be tested. mailctl said:",
            ),
            Row(
                f"Close this; then {check.menu}, {check.description} shows "
                "the settings in use."
            ),
        ]
