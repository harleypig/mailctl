"""Which TUI and which mailctl this is (#612): ``mailctl-tui version`` and
``--version``, the commit read from a checkout, and Help, About.

The command lines run in-process against the stub, with the interface
barred from opening, and once against the real API; the commit reader runs
over git directories laid out here by hand, one of each shape.
"""

import json
import os
import re
import shlex
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest
from conftest import API_CHILD, HERE, STUB, reach, settle
from mailctl_tui import about, app
from mailctl_tui.about import AboutScreen
from mailctl_tui.app import StoppedScreen
from mailctl_tui.frame import MenuBar, MenuList, MenuScreen
from mailctl_tui.sections import AccountScreen
from textual.containers import VerticalScroll
from textual.widgets import Button, Static

SMALL = (80, 24)
STUB_API = shlex.join([sys.executable, str(STUB)])
CHILD_API = shlex.join([sys.executable, str(API_CHILD)])

HASH = "10c4ccbffa29e2d868e3f536629a45f83e7b3e20"
OTHER = "2d5c13f000000000000000000000000000000000"

PROJECT = tomllib.loads(
    (HERE.parent / "pyproject.toml").read_text(encoding="utf-8")
)["project"]

STUB_PRINTED = """\
mailctl 9.8.7 (0123456)
API protocol 1
Python 3.99.1
stublib 1.2.3
wirelib 4.5.6
"""


# ----------------------------------------------------------------------------
@pytest.fixture
def commit(monkeypatch):
    """Run as from a checkout at ``HASH``, wherever the tests are run."""
    monkeypatch.setattr(about, "source_commit", lambda _root: HASH)


# ----------------------------------------------------------------------------
def own_printed(shown: str) -> str:
    """The TUI's own lines, as ``version`` prints them."""
    return (
        f"mailctl-tui {shown}\n"
        f"Python {'.'.join(str(part) for part in sys.version_info[:3])}\n"
        f"textual {version('textual')}\n"
        f"rich {version('rich')}\n"
    )


# ############################################################################
# On the command line
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def printed(scene, monkeypatch, capsys):
    """Run ``mailctl-tui`` with ``words``, against the stub or ``api``;
    its exit status, stdout and stderr. The interface may not open."""

    def opened(*_args, **_kwargs):
        raise AssertionError("the interface was opened")

    monkeypatch.setattr(app, "MailctlApp", opened)
    monkeypatch.setenv("STUB_SCENE", str(scene.path))

    def run(*words: str, api: str = STUB_API, **changes):
        scene.write(**changes)

        try:
            status = app.main(["--api", api, *words])

        except SystemExit as exc:
            status = exc.code

        return (status, *capsys.readouterr())

    return run


# ----------------------------------------------------------------------------
def test_the_option_prints_one_line(printed, commit, scene):
    """Break: start the API for it and ``seen`` is not empty."""
    assert printed("--version") == (
        0,
        f"mailctl-tui {PROJECT['version']} (10c4ccb)\n",
        "",
    )
    assert scene.seen() == {}


# ----------------------------------------------------------------------------
def test_an_installed_copy_shows_the_version_alone(printed, monkeypatch):
    monkeypatch.setattr(about, "source_commit", lambda _root: "")

    assert printed("--version") == (
        0,
        f"mailctl-tui {PROJECT['version']}\n",
        "",
    )


# ----------------------------------------------------------------------------
def test_the_word_prints_both_sides(printed, commit, scene):
    own = own_printed(f"{PROJECT['version']} (10c4ccb)")

    assert printed("version") == (0, f"{own}\n{STUB_PRINTED}", "")
    # The settings are never read, so bad ones cannot stop it.
    assert scene.seen()["methods"] == ["version", "shutdown"]


# ----------------------------------------------------------------------------
def test_an_installed_mailctl_shows_its_version_alone(printed):
    document = {
        "mailctl": "1.1.0",
        "commit": None,
        "python": "3.13.1",
        "libraries": [],
        "protocol": 1,
    }
    status, out, _err = printed("version", about=document)

    assert status == 0
    assert "\nmailctl 1.1.0\n" in out


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"api": "/no/Such/api"}, "could not start '/no/Such/api'"),
        ({"about": None}, "this mailctl is too old to say its version"),
        (
            {"die_on": "version", "die_said": "it broke"},
            "the API ended (exit 3): it broke",
        ),
        (
            {"refuse": "version", "refusal_message": "not today"},
            "not today",
        ),
    ],
    ids=["not started", "too old", "ended", "refused"],
)
def test_without_the_api_the_tuis_own_part_still_prints(printed, changes, why):
    status, out, err = printed("version", **changes)
    own, _, rest = out.partition("\n\n")

    assert status == 0
    assert own.startswith("mailctl-tui ")
    assert rest.startswith(f"mailctl API not available: {why}")
    assert rest.count("\n") == 1
    assert err == ""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("passed", "left"),
    [
        (["version"], []),
        (["--host", "h", "version"], ["--host", "h"]),
        (["--host=h", "version"], ["--host=h"]),
        (["version", "--host", "h"], ["--host", "h"]),
        (["--folder", "version"], None),
        (["--folder", "version", "version"], ["--folder", "version"]),
        (["--host", "h"], None),
        ([], None),
    ],
)
def test_the_word_is_told_from_an_options_value(passed, left):
    assert about.without_word(passed) == left


# ----------------------------------------------------------------------------
def test_the_real_api_answers(printed, monkeypatch, tmp_path):
    """Its real document, with settings it refuses to start with."""
    for key in list(os.environ):
        if key.startswith("MAILCTL_"):
            monkeypatch.delenv(key)

    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"scripts": {}, "active": "", "messages": {}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("MAILCTL_TEST_STATE", str(state))
    status, out, _err = printed("version", "--no-such-option", api=CHILD_API)

    assert status == 0
    assert re.search(
        rf"\n\nmailctl {re.escape(version('mailctl'))}( \([0-9a-f]{{7}}\))?\n"
        r"API protocol \d+\nPython [\d.]+\S*\nsievelib [\d.]+\n",
        out,
    ), out


# ############################################################################
# The commit
# ############################################################################


# ----------------------------------------------------------------------------
def lay(root: Path, files: dict[str, str]) -> Path:
    for name, words in files.items():
        where = root / name
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(f"{words}\n", encoding="utf-8")

    return root


ON_WORK = "ref: refs/heads/work"
PACKED = f"# pack-refs\n{OTHER} refs/heads/a\n{HASH} refs/heads/work"
WORKTREE = {
    "tree/.git": "gitdir: ../main/.git/worktrees/tree",
    "main/.git/HEAD": "ref: refs/heads/a",
    "main/.git/refs/heads/a": OTHER,
    "main/.git/worktrees/tree/HEAD": ON_WORK,
    "main/.git/worktrees/tree/commondir": "../..",
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("files", "root"),
    [
        ({".git/HEAD": ON_WORK, ".git/refs/heads/work": HASH}, "."),
        ({".git/HEAD": ON_WORK, ".git/packed-refs": PACKED}, "."),
        (
            {
                ".git/HEAD": ON_WORK,
                ".git/refs/heads/work": HASH,
                ".git/packed-refs": f"{OTHER} refs/heads/work",
            },
            ".",
        ),
        ({".git/HEAD": HASH}, "."),
        ({**WORKTREE, "main/.git/refs/heads/work": HASH}, "tree"),
        ({**WORKTREE, "main/.git/packed-refs": PACKED}, "tree"),
    ],
    ids=[
        "a branch",
        "packed",
        "loose over packed",
        "detached",
        "a worktree",
        "a worktree, packed",
    ],
)
def test_the_commit_is_read(tmp_path, files, root):
    assert about.source_commit(lay(tmp_path, files) / root) == HASH


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "files",
    [
        {},
        {".git/HEAD": ON_WORK},
        {".git/HEAD": ON_WORK, ".git/packed-refs": f"{OTHER} refs/heads/a"},
        {".git/HEAD": "nonsense"},
        {".git": "nonsense"},
        {".git": "gitdir: ../gone"},
    ],
    ids=["no .git", "no commit", "not packed", "bad HEAD", "bad file", "gone"],
)
def test_no_commit_is_no_error(tmp_path, files):
    assert about.source_commit(lay(tmp_path, files)) == ""


# ----------------------------------------------------------------------------
def test_only_the_checkout_holding_the_package_counts(tmp_path):
    """A venv inside another project is under that project's ``.git``,
    whose commit is not the TUI's. Break: go by how deep the package is
    alone and this goes red."""
    lay(tmp_path, {".git/HEAD": HASH})
    installed = tmp_path / "lib/python3.13/site-packages/mailctl_tui"
    source = tmp_path / "clients/tui/src/mailctl_tui"

    assert about.source_commit(about.checkout(installed)) == ""
    assert about.source_commit(about.checkout(source)) == HASH


# ----------------------------------------------------------------------------
def test_this_package_is_found_in_its_checkout():
    """The layout looked for is the one the tree has."""
    package = HERE.parent / "src" / "mailctl_tui"

    assert about.checkout(package) == HERE.parents[2]


# ############################################################################
# Help, About
# ############################################################################


# ----------------------------------------------------------------------------
def words(screen: AboutScreen, ident: str) -> str:
    return str(screen.query_one(f"#{ident}", Static).render())


# ----------------------------------------------------------------------------
async def open_help(pilot, running) -> int:
    """Help opened by its key, and the row About is on."""
    await pilot.press("alt+h")
    await reach(pilot, running, MenuScreen)
    listing = str(running.screen.query_one(MenuList).render()).splitlines()

    return next(i for i, line in enumerate(listing) if "About" in line)


# ----------------------------------------------------------------------------
async def answered(pilot, running) -> AboutScreen:
    await reach(pilot, running, AboutScreen)
    screen = running.screen
    await settle(pilot, lambda: "Asking" not in words(screen, "about-api"))
    # The answer is drawn, and any scrolling it needs is known.
    await pilot.pause()

    return screen


# ----------------------------------------------------------------------------
async def test_about_opens_from_help_by_key(scene, commit):
    scene.flow()
    running = scene.app()

    async with running.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: running.filters is not None)
        under = running.screen
        row = await open_help(pilot, running)
        await pilot.press(*["down"] * row, "enter")
        screen = await answered(pilot, running)
        box = screen.query_one("Popup > Vertical")

        assert box.border_title == "About mailctl"

        own = words(screen, "about-tui").splitlines()

        assert own[0] == "This interface"
        assert [line.split(maxsplit=1) for line in own[1:]] == [
            line.split(maxsplit=1)
            for line in own_printed(
                f"{PROJECT['version']} (10c4ccb)"
            ).splitlines()
        ]
        assert words(screen, "about-api") == (
            "mailctl API\n"
            "  mailctl       9.8.7 (0123456)\n"
            "  API protocol  1\n"
            "  Python        3.99.1\n"
            "  stublib       1.2.3\n"
            "  wirelib       4.5.6"
        )
        assert words(screen, "about-project") == (
            f"Licence: {PROJECT['license']['text']}\n"
            f"Project: {PROJECT['urls']['Repository']}"
        )

        # All of it at 80x24, the button too, with nothing to scroll.
        assert screen.query_one(VerticalScroll).max_scroll_y == 0
        assert screen.region.contains_region(box.region)
        assert box.region.contains_region(
            screen.query_one("#close", Button).region
        )

        await pilot.press("escape")
        await settle(pilot, lambda: running.screen is under)


# ----------------------------------------------------------------------------
async def test_about_opens_from_help_by_mouse(scene):
    scene.flow()
    running = scene.app()

    async with running.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: running.filters is not None)
        start = running.screen.query_one(MenuBar).start_of("Help")
        await pilot.click(MenuBar, offset=(start + 1, 0))
        await reach(pilot, running, MenuScreen)
        listing = str(running.screen.query_one(MenuList).render())
        row = next(
            i for i, line in enumerate(listing.splitlines()) if "About" in line
        )
        # Under the menu's top border.
        await pilot.click(MenuList, offset=(3, row + 1))
        await answered(pilot, running)


# ----------------------------------------------------------------------------
async def test_about_opens_before_there_are_settings(scene):
    """The first run: ``initialize`` was refused, and the API still says
    which mailctl it is. A menu's keys work there too. Break: hold a
    menu's commands until there are settings and this goes red."""
    scene.flow(
        refuse="initialize",
        refusal_code="missing_settings",
        refusal_message="missing required setting(s): host",
        refusal_fields={"settings": ["host"], "config": "/c/config.toml"},
    )
    running = scene.app()

    async with running.run_test(size=SMALL) as pilot:
        await reach(pilot, running, AccountScreen)
        row = await open_help(pilot, running)
        await pilot.press(*["down"] * row, "enter")
        screen = await answered(pilot, running)

        assert "9.8.7 (0123456)" in words(screen, "about-api")


# ----------------------------------------------------------------------------
async def test_about_without_an_answer_shows_the_tuis_own(scene):
    scene.flow(about=None)
    running = scene.app()

    async with running.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: running.filters is not None)
        running.action_about()
        screen = await answered(pilot, running)

        assert "mailctl-tui" in words(screen, "about-tui")
        assert words(screen, "about-api") == (
            "mailctl API\n"
            "  Not available: this mailctl is too old to say its version"
        )


# ----------------------------------------------------------------------------
async def test_about_shows_while_the_api_is_busy(scene):
    """The TUI's part does not wait for the API's, and closing it then
    gives the question up."""
    scene.flow(hold="version")
    running = scene.app()

    async with running.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: running.filters is not None)
        running.action_about()
        await reach(pilot, running, AboutScreen)
        await settle(pilot, lambda: scene.seen().get("held") == "version")

        assert "mailctl-tui" in words(running.screen, "about-tui")
        assert "Asking mailctl ..." in words(running.screen, "about-api")

        await pilot.press("escape")
        await settle(
            pilot,
            lambda: "$/cancelRequest" in scene.seen().get("methods", []),
        )

        assert not isinstance(running.screen, AboutScreen | StoppedScreen)


# ----------------------------------------------------------------------------
async def test_about_scrolls_where_the_terminal_is_short(scene):
    """Down and Up scroll it with the focus still on Close, which stays in
    view."""
    scene.flow()
    running = scene.app()

    async with running.run_test(size=(80, 14)) as pilot:
        await settle(pilot, lambda: running.filters is not None)
        running.action_about()
        screen = await answered(pilot, running)
        held = screen.query_one(VerticalScroll)

        assert held.max_scroll_y > 0
        assert screen.region.contains_region(
            screen.query_one("#close", Button).region
        )

        await pilot.press("down", "down")
        await settle(pilot, lambda: held.scroll_y == 2)
        await pilot.press("up")
        await settle(pilot, lambda: held.scroll_y == 1)
