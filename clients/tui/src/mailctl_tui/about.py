"""Which TUI this is and which mailctl serves it: ``mailctl-tui version``
and Help, About (#612).

The two are separate programs, each with a version, a commit and
libraries of its own, so they are always said apart. The TUI's part is
read from its installed metadata and, in a source checkout, from git's own
files; mailctl's is the API's ``version`` document, which it answers
whatever the settings are.
"""

import asyncio
import platform
import re
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any, ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import VerticalScroll
from textual.widgets import Static

from .client import NO_METHOD, ApiClient, ApiError, ApiGone, Declined
from .offer import ABOUT, bindings
from .popup import Popup
from .render import error_message
from .text import one_line

__all__ = [
    "AboutScreen",
    "checkout",
    "own_rows",
    "run",
    "source_commit",
    "version_line",
    "without_word",
]

NAME = "mailctl-tui"
WORD = "version"
INTERRUPTED = 130

# The directory of this package, and where it stands in a checkout.
PACKAGE = Path(__file__).resolve().parent
IN_CHECKOUT = ("clients", "tui", "src", "mailctl_tui")

# A commit's whole name, in SHA-1 or SHA-256, and how much of it is shown.
COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
SHOWN = 7

# The name a requirement starts with (PEP 508).
REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# The popup's rows outside what scrolls: its border, and its button under a
# blank row.
AROUND = 4

# A thing and its version, or a fact's name and the fact.
Row = tuple[str, str]


# ############################################################################
# This TUI
# ############################################################################


# ----------------------------------------------------------------------------
def checkout(package: Path = PACKAGE) -> Path | None:
    """The root of the checkout ``package`` is in; None for an installed
    copy. Known by its place in the tree, so a venv kept inside another
    project is never taken for that project's checkout."""
    depth = len(IN_CHECKOUT)

    if package.parts[-depth:] != IN_CHECKOUT:
        return None

    return package.parents[depth - 1]


# ----------------------------------------------------------------------------
def source_commit(root: Path | None) -> str:
    """The commit checked out at ``root``; empty where there is none, or
    none that can be read. No git program is needed."""
    if root is None:
        return ""

    try:
        found = _head(root / ".git")

    except (OSError, ValueError):
        return ""

    return found if COMMIT.fullmatch(found) else ""


# ----------------------------------------------------------------------------
def _head(git: Path) -> str:
    """What HEAD names, by gitrepository-layout(5); "" for a branch with
    no commit."""
    if git.is_file():
        pointer = _read(git)

        # A worktree's .git is a file naming its directory.
        if not pointer.startswith("gitdir: "):
            return ""

        git = git.parent / pointer.removeprefix("gitdir: ")

    head = _read(git / "HEAD")

    if not head.startswith("ref: "):
        return head

    ref = head.removeprefix("ref: ")

    # A worktree has its own HEAD; its branches are the main checkout's.
    shared = git / "commondir"
    common = git / _read(shared) if shared.is_file() else git

    # A loose ref is newer than the packed line it leaves behind.
    if (common / ref).is_file():
        return _read(common / ref)

    for line in _read(common / "packed-refs").splitlines():
        commit, _, name = line.partition(" ")

        if name == ref:
            return commit

    return ""


# ----------------------------------------------------------------------------
def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


# ----------------------------------------------------------------------------
def _declared(field: str) -> list[str]:
    """Every value of ``field`` in this package's metadata; none where it
    is not installed."""
    try:
        return metadata.metadata(NAME).get_all(field) or []

    except metadata.PackageNotFoundError:
        return []


# ----------------------------------------------------------------------------
def _versioned(version: str, commit: str) -> str:
    return f"{version} ({commit[:SHOWN]})" if commit else version


# ----------------------------------------------------------------------------
def own_rows() -> list[Row]:
    """The TUI, Python, and the libraries it declares, as installed."""
    version = next(iter(_declared("Version")), "unknown")
    rows = [
        (NAME, _versioned(version, source_commit(checkout()))),
        ("Python", platform.python_version()),
    ]

    for requirement in _declared("Requires-Dist"):
        _, _, marker = requirement.partition(";")
        name = REQUIREMENT_NAME.match(requirement)

        if name is None or "extra" in marker:
            continue

        try:
            rows.append((name.group(), metadata.version(name.group())))

        except metadata.PackageNotFoundError:
            # One this platform did not need.
            continue

    return rows


# ----------------------------------------------------------------------------
def project_rows() -> list[Row]:
    """The licence and where the project lives, as the metadata has them."""
    # Newer build tools write the licence under the second name.
    licences = _declared("License") or _declared("License-Expression")
    rows = [("Licence", words) for words in licences[:1]]

    for entry in _declared("Project-URL"):
        label, _, address = entry.partition(", ")

        if label == "Repository":
            rows.append(("Project", address))

    return rows


# ----------------------------------------------------------------------------
def version_line() -> str:
    name, version = own_rows()[0]

    return f"{name} {version}"


# ############################################################################
# mailctl, through its API
# ############################################################################


# ----------------------------------------------------------------------------
def api_rows(document: dict[str, Any]) -> list[Row]:
    """The API's ``version`` document. The document's own ``version`` is
    its format's number, not mailctl's."""

    def text(value: object) -> str:
        return one_line(str(value))

    return [
        (
            "mailctl",
            _versioned(
                text(document["mailctl"]), text(document.get("commit") or "")
            ),
        ),
        ("API protocol", text(document["protocol"])),
        ("Python", text(document["python"])),
        *(
            (text(library["name"]), text(library["version"]))
            for library in document["libraries"]
        ),
    ]


# ----------------------------------------------------------------------------
def unavailable(exc: ApiError | ApiGone) -> str:
    """Why the API's part cannot be shown."""
    if isinstance(exc, ApiGone):
        return one_line(str(exc))

    if exc.code == NO_METHOD:
        return "this mailctl is too old to say its version"

    return error_message(exc)


# ############################################################################
# On the command line
# ############################################################################


# ----------------------------------------------------------------------------
def without_word(passed: list[str]) -> list[str] | None:
    """``passed`` with ``version`` taken out, wherever it stands among the
    connection options; None where it is not there. Straight after an
    option it may be that option's value, as in ``--folder version``, so
    it is left there."""
    for index, word in enumerate(passed):
        before = passed[index - 1] if index else ""

        if word == WORD and (not before.startswith("-") or "=" in before):
            return passed[:index] + passed[index + 1 :]

    return None


# ----------------------------------------------------------------------------
async def _decline(_method: str, _params: dict) -> dict:
    raise Declined


# ----------------------------------------------------------------------------
async def _ask(command: list[str]) -> dict[str, Any]:
    client = ApiClient(
        command,
        on_notification=lambda _method, _params: None,
        on_request=_decline,
    )

    try:
        await client.start()

        return await client.request("version")

    finally:
        await client.close()


# ----------------------------------------------------------------------------
def run(command: list[str]) -> int:
    """Print the TUI's versions, then those of the API ``command`` starts;
    the exit status. An API that cannot say is not a failure: the TUI's
    own part has been given."""

    def said(rows: list[Row]) -> str:
        return "\n".join(f"{name} {value}" for name, value in rows)

    # Shown before the API is started, which is the slow part.
    print(f"{said(own_rows())}\n", flush=True)

    try:
        print(said(api_rows(asyncio.run(_ask(command)))))

    except (ApiError, ApiGone) as exc:
        print(f"mailctl API not available: {unavailable(exc)}")

    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)

        return INTERRUPTED

    return 0


# ############################################################################
# Help, About
# ############################################################################


# ----------------------------------------------------------------------------
def _block(heading: str, rows: list[Row]) -> str:
    """``heading`` over its indented rows, their values in one column."""
    width = max(len(name) for name, _ in rows) + 2

    return "\n".join(
        [heading, *(f"  {name:<{width}}{value}" for name, value in rows)]
    )


class AboutScreen(Popup):
    """The TUI's versions, mailctl's as the API gives them, then the
    licence and the project's address. ``ask`` gets the API's ``version``
    document; the rest shows without waiting for it, or where it fails."""

    SCREEN = ABOUT
    NEEDS_SETTINGS = False
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ABOUT)]

    DEFAULT_CSS = """
    AboutScreen VerticalScroll {
        height: auto;
    }
    AboutScreen VerticalScroll > Static {
        margin: 1 0 0 0;
    }
    """

    API = "mailctl API"

    # ------------------------------------------------------------------------
    def __init__(self, ask: Callable[[], Any]):
        project = [f"{name}: {value}" for name, value in project_rows()]
        super().__init__(
            "About mailctl",
            [
                ("about-tui", _block("This interface", own_rows())),
                ("about-api", f"{self.API}\n  Asking mailctl ..."),
                ("about-project", "\n".join(project)),
            ],
        )
        self.ask_api = ask

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        with VerticalScroll():
            yield from super().compose_lines()

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        super().on_mount()
        self.run_worker(self.fill())

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.query_one(VerticalScroll).styles.max_height = max(
            1, event.size.height - AROUND
        )

    # ------------------------------------------------------------------------
    async def fill(self) -> None:
        try:
            words = _block(self.API, api_rows(await self.ask_api()))

        except (ApiError, ApiGone) as exc:
            words = f"{self.API}\n  Not available: {unavailable(exc)}"

        self.query_one("#about-api", Static).update(Text(words))

    # ------------------------------------------------------------------------
    def action_down(self) -> None:
        self.query_one(VerticalScroll).scroll_down()

    # ------------------------------------------------------------------------
    def action_up(self) -> None:
        self.query_one(VerticalScroll).scroll_up()
