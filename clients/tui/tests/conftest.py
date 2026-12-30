"""Shared fixtures: the TUI started against the stub API, or the real one.

``REPO_TESTS`` is mailctl's own test tree. Its ``api_child.py`` is the real
API with the two servers replaced by doubles, so a test started against it
crosses the same boundary a user's TUI does.
"""

import hashlib
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from mailctl_tui import refresh
from mailctl_tui.app import MailctlApp
from textual import events

HERE = Path(__file__).parent
STUB = HERE / "stub_api.py"
REPO_TESTS = HERE.parents[2] / "tests"
API_CHILD = REPO_TESTS / "api_child.py"

# What both trees' tests use.
sys.path.append(str(REPO_TESTS / "shared"))

import suite_isolation  # noqa: E402
from suite_isolation import suite_monkeypatch  # noqa: E402, F401 -- a fixture
from whole_file import write_whole  # noqa: E402

# A terminal tall and wide enough that no row or footer key is cut off.
SIZE = (120, 40)

# The tries ``settle`` still waits once the API has ended: three seconds,
# of which the stopped screen may take one before it takes a key.
GRACE = 60

FILTERS = {
    "version": 2,
    "filterset": "managesieve",
    "filters": [
        {
            "position": 1,
            "name": "all-lists",
            "disabled": False,
            "stops": True,
            "combinator": "anyof",
            "tests": [
                {
                    "header": "To",
                    "match_type": "contains",
                    "keys": ["@lists.example.com"],
                    "comparator": "i;ascii-casemap",
                }
            ],
            "actions": ["fileinto", "stop"],
            "steps": [
                {"kind": "file", "argument": None, "creates": False},
                {"kind": "stop", "argument": None, "creates": False},
            ],
            "unmodelled": [],
        },
        {
            "position": 2,
            "name": "announce",
            "disabled": True,
            "stops": False,
            "combinator": "allof",
            "tests": [
                {
                    "header": "To",
                    "match_type": "contains",
                    "keys": ["announce@lists.example.com"],
                    "comparator": "i;ascii-casemap",
                },
                {
                    "header": "Subject",
                    "match_type": "is",
                    "keys": ["news", "update"],
                    "comparator": "i;ascii-casemap",
                },
            ],
            "actions": ["fileinto"],
            "steps": [{"kind": "file", "argument": None, "creates": False}],
            "unmodelled": [],
            # As mailctl sends every filter that is off (#521).
            "document": None,
            "document_error": {
                "code": "filter_not_modelled",
                "message": "filter 'announce' cannot be opened for editing: "
                "it is switched off",
            },
        },
    ],
    "findings": [
        {
            "certainty": "certain",
            "broad": "all-lists",
            "narrow": "announce",
            "reason": "'all-lists' carries stop and its conditions cover "
            "every case 'announce' tests for",
        }
    ],
}


# Every capability the add form gates on, declared, as mxroute does.
CAPABILITIES = {
    "ordering": True,
    "disable": True,
    "stop": True,
    "rule_sets": True,
    "folder_visibility": True,
    "actions": ["discard", "fileinto", "flag", "keep"],
}

LISTING = {
    "version": 2,
    # Typed as "Lists"; the API names the folder it searched.
    "folder": "INBOX.Lists",
    "uidvalidity": 1700,
    "more": False,
    "sort": None,
    "messages": [
        {
            "uid": 41,
            "received": "2026-10-29T08:15:02",
            "size": 2048,
            "flags": [],
            "has_attachments": True,
            "from": "GitHub <noreply@github.com>",
            "subject": "[repo] New issue",
            "folder": "INBOX.Lists",
        },
        {
            "uid": 40,
            "received": "2026-10-28T19:01:44",
            "size": 900,
            "flags": ["\\Seen", "\\Flagged"],
            "has_attachments": False,
            "from": "Boss <boss@example.com>",
            "subject": "Lunch",
            "folder": "INBOX.Lists",
        },
    ],
}

MESSAGE = {
    "version": 2,
    "message": {
        "uid": 41,
        "folder": "INBOX.Lists",
        "uidvalidity": 1700,
        "size": 2048,
        "flags": [],
        "headers": [
            {"name": "From", "value": "GitHub <noreply@github.com>"},
            {"name": "List-Id", "value": "<repo.github.com>"},
            {"name": "Subject", "value": "[repo] New issue"},
        ],
        "body": "First line\r\nSecond [bold]line[/]\x1b[2J\n\tindented",
        "body_from_html": False,
        "attachments": [
            {"name": "log.txt", "content_type": "text/plain", "size": 12}
        ],
    },
}

LIKE = {
    "version": 1,
    "criteria": {
        "match": "any",
        "compare": "contains",
        "terms": [
            {"header": "List-Id", "value": "repo.github.com"},
            {"header": "X-GitHub-Reason", "value": "subscribed"},
        ],
    },
}

PLAN = {
    "version": 2,
    "plan": {
        "command": "filter add",
        "changes": True,
        "diff": {
            "label": "sieve",
            "text": "+# rule:[github]\n+if header :contains ...\x1b[31m",
            "reformats": False,
        },
        "filter": "github",
        "criteria": LIKE["criteria"],
        "actions": {
            "fileinto": "INBOX.GitHub",
            "discard": False,
            "flags": ["\\Seen"],
            "keep": False,
            "stop": None,
        },
        "folder": {
            "requested": "GitHub",
            "folder": "INBOX.GitHub",
            "delimiter": ".",
            "delimiter_assumed": False,
            "status": "create",
            "subscribe": True,
            "case_variants": [],
            "mailbox_disabled_by": None,
        },
        "alias": None,
        "missing_extensions": [],
        "placement": {
            "dead_on_arrival": [
                {
                    "certainty": "certain",
                    "broad": "all-lists",
                    "narrow": "github",
                    "reason": "'all-lists' carries stop",
                }
            ],
            "starves": [],
        },
        "filterset": "managesieve",
        "active": "managesieve",
        "activate": True,
    },
}

EVENTS = [
    {
        "version": 2,
        "event": {
            "kind": "filterset_backed_up",
            "filterset": "managesieve",
            "path": "/backups/managesieve-1.sieve",
        },
    },
    {
        "version": 2,
        "event": {
            "kind": "folder_created",
            "folder": "INBOX.GitHub",
            "subscribed": True,
            "subscribe_error": None,
            "by_subscription": True,
        },
    },
    {
        "version": 2,
        "event": {
            "kind": "filterset_uploaded",
            "filterset": "managesieve",
            "activated": False,
        },
    },
]

RESULT = {
    "version": 2,
    "result": {
        "command": "filter add",
        "filter": "github",
        "filterset": "managesieve",
        "activated": True,
        "backup": "/backups/managesieve-1.sieve",
    },
}


class Scene:
    """A scene file for the stub API, and the app started over it."""

    # ------------------------------------------------------------------------
    def __init__(self, path: Path):
        self.path = path

    # ------------------------------------------------------------------------
    def write(self, **scene) -> None:
        """Write the scene whole, as the stub does: it reads the scene while
        the test writes it, and a read of half a file kills it, so the
        request it was holding is never answered."""
        write_whole(self.path, scene)

    # ------------------------------------------------------------------------
    def flow(self, **changes) -> None:
        """A scene for the whole first scope: every document above."""
        self.write(
            **{
                "capabilities": CAPABILITIES,
                "filters": FILTERS,
                "listing": LISTING,
                "message": MESSAGE,
                "like": LIKE,
                "plan": PLAN,
                "events": EVENTS,
                "result": RESULT,
                **changes,
            }
        )

    # ------------------------------------------------------------------------
    def params(self, method: str) -> list[dict]:
        """The parameters of every ``method`` request, in order."""
        return self.seen().get("params", {}).get(method, [])

    # ------------------------------------------------------------------------
    def release(self) -> None:
        """Let the stub answer the request its ``hold`` is holding."""
        scene = json.loads(self.path.read_text(encoding="utf-8"))
        scene["release"] = True
        self.write(**scene)

    # ------------------------------------------------------------------------
    def seen(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8")).get(
            "seen", {}
        )

    # ------------------------------------------------------------------------
    def app(self, app_class: type[MailctlApp] = MailctlApp) -> MailctlApp:
        return app_class(
            [sys.executable, str(STUB)],
            env={**os.environ, "STUB_SCENE": str(self.path)},
        )


# ----------------------------------------------------------------------------
def pytest_configure() -> None:
    """Take the user's settings away for the whole run. Not a fixture, so
    that no test can undo it (#758): the API a test starts is another
    process, and inherits what is here."""
    suite_isolation.isolate()


# ----------------------------------------------------------------------------
def pytest_addoption(parser) -> None:
    parser.addoption(
        "--shard",
        metavar="K/N",
        help="run only the Kth of N equal parts of the suite; CI runs each "
        "part in a job of its own",
    )


# ----------------------------------------------------------------------------
def pytest_collection_modifyitems(config, items) -> None:
    """Keep every Nth test for ``--shard K/N`` (#641). The slow tests sit
    together in a few files, so dealing the tests out one at a time
    balances the parts, with no list of files or times to maintain."""
    shard = config.getoption("--shard")

    if shard is None:
        return

    match = re.fullmatch(r"(\d+)/(\d+)", shard)

    if not match or not 1 <= int(match[1]) <= int(match[2]):
        raise pytest.UsageError(
            f"--shard takes K/N, with K from 1 to N, not {shard!r}"
        )

    part, parts = int(match[1]) - 1, int(match[2])
    config.hook.pytest_deselected(
        items=[t for i, t in enumerate(items) if i % parts != part]
    )
    items[:] = items[part::parts]


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch) -> Path:
    """Every test keeps the TUI's settings and state in directories of its
    own, never another test's, and starts with colour as a terminal has it.
    The user's are already out of reach (``suite_isolation``)."""
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("NO_COLOR", raising=False)

    return config


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def no_refresh(monkeypatch) -> None:
    """The folders are not read again by themselves (#600), so a test that
    counts requests has only those it makes; its own tests let them."""
    monkeypatch.setattr(refresh, "QUIET", 3600.0)


# ----------------------------------------------------------------------------
def keep_settings(**values) -> Path:
    """Write the user's settings file with ``values``, as a person would,
    one key a line; where the app will read it."""
    from mailctl_tui import prefs

    where = prefs.path()
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(
        "".join(
            f"{key} = {json.dumps(value)}\n" for key, value in values.items()
        ),
        encoding="utf-8",
    )

    return where


# ----------------------------------------------------------------------------
@pytest.fixture
def scene(tmp_path) -> Scene:
    return Scene(tmp_path / "scene.json")


# ----------------------------------------------------------------------------
def digest(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


# ----------------------------------------------------------------------------
def api_ended(app) -> str:
    """How the app's API process ended, worded as the app words it, its
    exit status and its stderr; empty while it runs or before it starts."""
    if not isinstance(app, MailctlApp):
        return ""

    # The client keeps the process and its stderr to itself; a test may
    # look, since the wording is the one the app shows the user.
    process = app.client._process

    if process is None or process.returncode is None:
        return ""

    return app.client._ended()


# ----------------------------------------------------------------------------
async def settle(pilot, until: Callable[[], bool], tries: int = 200) -> None:
    """Let the app work until ``until`` holds; the API is another process,
    so its answers arrive when they arrive. Fails rather than hangs, and
    fails at once, saying why, once the API has ended (#497): ``GRACE``
    tries are left for the app to show what an ended API leaves, as a test
    of that waits to see.

    The screen is then drawn as it stands: what ``until`` saw may have come
    ahead of the layout it asked for, where a widget has no place yet, so a
    click misses it and Tab passes it by (#701, #705)."""
    grace = GRACE

    for _ in range(tries):
        if until():
            await pilot.pause(0)

            return

        if api_ended(pilot.app):
            grace -= 1

            if grace < 0:
                break

        await pilot.pause(0.05)

    ended = api_ended(pilot.app)
    said = f"; {ended}" if ended else ""

    raise AssertionError(f"the app never reached the expected state{said}")


# ----------------------------------------------------------------------------
async def reach(pilot, app, screen_class: type) -> None:
    """Let the app work until a ``screen_class`` is the screen and has
    mounted (#348). A pushed screen is on the stack before it mounts, so
    ``isinstance`` alone can hold while it has no children and no focus:
    a query then finds nothing, and a key pressed then reaches no widget
    and is lost for good. Once it has mounted, the focus its ``on_mount``
    asked for is queued ahead of any key the test presses next."""
    await settle(
        pilot,
        lambda: isinstance(app.screen, screen_class) and app.screen.is_mounted,
    )


# ----------------------------------------------------------------------------
def rested(screen) -> bool:
    """Whether ``screen`` takes keys, and a review says so: it is drawn again
    a moment after its second, which takes away a note put there between."""
    if screen.rest is None:
        return True

    if not screen.rest.over:
        return False

    return not hasattr(screen, "looking") or (
        screen.looking is None
        and bool(screen.prompt_words)
        and "a second" not in screen.prompt_words
    )


# ----------------------------------------------------------------------------
async def awake(pilot, app, screen_class: type) -> None:
    """:func:`reach`, and then the second gone by in which it takes no key
    (#544 - drafts)."""
    await reach(pilot, app, screen_class)
    await settle(pilot, lambda: rested(app.screen))


# ----------------------------------------------------------------------------
async def name_it(pilot, app, name: str = "github") -> None:
    """Give the filter form a name, which it needs before it will plan
    (#584): a test about something else starts from a form that can be
    saved."""
    from textual.widgets import Input

    app.screen.query_one("#name", Input).value = name
    await pilot.pause()


# ----------------------------------------------------------------------------
def pick(form, selector: str, value: str) -> None:
    """Turn on the radio button for ``value`` in the set ``selector``."""
    from mailctl_tui.matches import RadioChoice

    form.query_one(selector, RadioChoice).options[value].value = True


# ----------------------------------------------------------------------------
async def put_folder(pilot, app, folder: str) -> None:
    """Give the form's Move it to ``folder``: chosen where the list has
    it, else typed as a new one (#523)."""
    from mailctl_tui.matches import NEW_FOLDER, FolderSelect

    cell = app.screen.query_one("#move_to")

    if isinstance(cell, FolderSelect) and folder in cell._legal_values:
        cell.value = folder

    else:
        if isinstance(cell, FolderSelect):
            cell.value = NEW_FOLDER
            await settle(
                pilot,
                lambda: (
                    not isinstance(
                        app.screen.query_one("#move_to"), FolderSelect
                    )
                ),
            )

        app.screen.query_one("#move_to").value = folder

    await pilot.pause()


# ----------------------------------------------------------------------------
async def open_find(pilot, app):
    """Open Mail's search form, and return it."""
    from mailctl_tui.find import FindScreen

    await pilot.press("slash")
    await reach(pilot, app, FindScreen)

    return app.screen


# ----------------------------------------------------------------------------
async def find(pilot, app, folder: str = "", sender: str = ""):
    """Search from the form, in ``folder``, typed where the list has it
    not, or the one it opens on; its first value ``sender``. Returns the
    form, whose ``asked`` is the search it sent."""
    from mailctl_tui.find import FindField
    from mailctl_tui.matches import OTHER_FOLDER, MatchValue

    form = await open_find(pilot, app)
    cell = form.query_one("#find-folder")

    if (
        folder
        and not isinstance(cell, FindField)
        and folder not in cell._legal_values
    ):
        cell.value = OTHER_FOLDER
        await settle(
            pilot,
            lambda: isinstance(form.query_one("#find-folder"), FindField),
        )
        cell = form.query_one("#find-folder")

    if folder:
        cell.value = folder

    form.query(MatchValue).first().value = sender
    await pilot.pause()
    await pilot.press("ctrl+s")
    await settle(pilot, lambda: not form.is_attached)

    return form


# ----------------------------------------------------------------------------
def grab_twice(app, x: int, y: int) -> None:
    """Press, let go and press again at ``x``, ``y``, all three queued
    before the app takes the first, as from a quick hand: ``Pilot`` waits
    between events, so with it the second press never overtakes what the
    letting go sets off."""
    for kind in (events.MouseDown, events.MouseUp, events.MouseDown):
        app.screen._forward_event(
            kind(
                widget=None,
                x=x,
                y=y,
                delta_x=0,
                delta_y=0,
                button=1,
                shift=False,
                meta=False,
                ctrl=False,
                screen_x=x,
                screen_y=y,
            )
        )


# ----------------------------------------------------------------------------
async def opened(pilot, app) -> None:
    """Let the app work until Mail shows a message in its reader."""
    from mailctl_tui.screens import MailScreen

    await settle(
        pilot,
        lambda: (
            isinstance(app.screen, MailScreen) and bool(app.screen.message)
        ),
    )
