"""The TUI against the real API, through mailctl's own ``api_child.py``.

That child is the real ``mailctl-api`` with the two protocol clients
replaced by doubles holding their state in a file. So this is the stub's
contract checked against the thing it stands in for: the real
``initialize``, the real ``filter.list`` document, and the real
``credentials.prompt``. The TUI still imports nothing from mailctl; only
the child process does.
"""

import gc
import json
import os
import sys

import pytest
from conftest import (
    API_CHILD,
    SIZE,
    digest,
    name_it,
    open_find,
    opened,
    pick,
    put_folder,
    reach,
    settle,
)
from mailctl_tui.app import MailctlApp, PasswordScreen
from mailctl_tui.change import ChangeScreen, PlaceScreen
from mailctl_tui.folders import FolderChangeScreen, FolderNameScreen
from mailctl_tui.frame import menu_entries
from mailctl_tui.matches import MatchRow
from mailctl_tui.offer import COMMANDS
from mailctl_tui.parts import PartOverlay, PartSelect
from mailctl_tui.screens import (
    AddScreen,
    FolderTree,
    MailScreen,
    PlanScreen,
)
from mailctl_tui.sections import FiltersScreen
from test_app import _holds, cells, to_filters
from test_filter_view import pane
from test_flow import rows, search, shown, steps
from whole_file import write_whole

PASSWORD_KEYS = list("real-api-Pa55-41d0")

ROUNDCUBE = """require ["fileinto","imap4flags"];
# rule:[keep-boss]
if header :contains "from" "boss@example.com"
{
\tfileinto "INBOX.Boss";
\tstop;
}
"""


# A second filter, which would never run under the first.
TWO = f"""{ROUNDCUBE}# rule:[boss-lunch]
if header :contains "from" "boss@example.com"
{{
\tfileinto "INBOX.Lunch";
\tstop;
}}
"""


GITHUB_MAIL = (
    "From: GitHub <noreply@github.com>\r\n"
    "To: user@example.com\r\n"
    "Subject: Build passed\r\n"
    "Date: Mon, 01 Sep 2025 10:00:00 +0000\r\n"
    "\r\n"
    "All green.\r\n"
)

# The same, from a list and to two people.
LIST_MAIL = GITHUB_MAIL.replace(
    "To: user@example.com\r\n",
    "To: Amy Example <amy@example.com>, Ben <ben@example.com>\r\n"
    "List-Id: repo <repo.github.com>\r\n",
)
BOTH = "Amy Example <amy@example.com>, Ben <ben@example.com>"


# ----------------------------------------------------------------------------
def real_api(tmp_path, **settings: str) -> MailctlApp:
    """The TUI over a fresh account with no password configured, so the
    API must ask for it, unless ``settings``, variables, give one."""
    state = tmp_path / "state.json"
    write_whole(
        state,
        {
            "password_sha256": digest("".join(PASSWORD_KEYS)),
            "scripts": {"managesieve": ROUNDCUBE},
            "active": "managesieve",
            "messages": {"1": GITHUB_MAIL},
        },
    )

    # Nothing of the developer's own mailctl settings may reach the child.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("MAILCTL_")
    }
    env |= {
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "MAILCTL_TEST_STATE": str(state),
        "MAILCTL_HOST": "mail.example.com",
        "MAILCTL_USER": "user@example.com",
        "MAILCTL_BACKUP_DIR": str(tmp_path / "backups"),
        **settings,
    }

    return MailctlApp([sys.executable, str(API_CHILD)], env=env)


# ----------------------------------------------------------------------------
async def test_the_filters_come_from_the_real_api(tmp_path):
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        # Leaving Mail stops its read of the folders, so one not yet done
        # would never log in.
        await settle(pilot, lambda: app.folders is not None)
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 1)

        assert cells(app) == [
            [
                "1",
                "on",
                "keep-boss",
                "From has boss@example.com",
                "Move to INBOX.Boss",
                "stop",
            ]
        ]

    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))

    # One for the filters, one for the folders Mail reads at the start
    # (#584).
    assert state["logins"] == 2


# ----------------------------------------------------------------------------
async def test_the_real_api_sends_a_filters_code_so_u_is_live(tmp_path):
    """``filter.list`` gives each filter its ``source``, its block as the
    server holds it, so "Raw source" is usable rather than
    "(not now)". Break: take ``source`` out of the listing and the entry
    is not usable."""
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 1)

        assert app.filters is not None

        (listed,) = app.filters["filters"]
        entry = next(
            e
            for e in menu_entries(app, app.screen, "Filter")
            if e.command.action == "source"
        )

        assert entry.usable
        assert listed["source"] == ROUNDCUBE.split("\n", 1)[1].rstrip("\n")


# ----------------------------------------------------------------------------
async def test_every_gated_command_names_a_real_capability(tmp_path):
    """A ``requires`` naming no capability would hide its command under
    every provider, silently. Break: give a command ``requires="marks"``
    and this goes red."""
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: bool(app.capabilities))

        required = {c.requires for c in COMMANDS if c.requires is not None}
        actions = {c.needs_action for c in COMMANDS if c.needs_action}

        assert required <= set(app.capabilities)
        assert actions <= set(app.capabilities["actions"])
        assert {"ordering", "mark", "rule_sets"} <= set(app.capabilities)


# ----------------------------------------------------------------------------
async def test_the_first_scope_against_the_real_api(tmp_path):
    """Search, read, and add a filter through plan and execute: the real
    documents, the real events, a backup on disk, and the filter stored
    beside the one the webmail wrote. The password is asked once, and
    afterwards no container the app holds has it.

    The form is filled in by the API's ``like``, never from the
    message's headers here.
    """
    app = real_api(tmp_path)
    state_file = tmp_path / "state.json"

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await search(pilot, app, folder="INBOX")

        # The double gives every message one arrival time of its own.
        state, _date, sender, subject = rows(app)[0]

        assert (state, sender, subject) == ("u", "GitHub", "Build passed")

        await pilot.press("enter")
        await opened(pilot, app)

        assert "All green." in shown(app, "#body")

        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)

        # The message has no List-Id, so the API matches on its sender.
        assert shown(app, ".note") == (
            "Filled in with mailctl's best guess from that message. Check "
            "every field."
        )
        assert [
            (row.chosen()[1], row.text())
            for row in app.screen.query(MatchRow).results(MatchRow)
        ] == [("From", "noreply@github.com")]

        await put_folder(pilot, app, "Lists")
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert "Then    move it to 'Lists'" in shown(app, "#summary")
        assert '+if anyof (header :contains "From" "noreply@github.com")' in (
            shown(app, "#diff")
        )

        await pilot.press("y")
        await settle(
            pilot,
            lambda: getattr(app.screen, "state", None) == PlanScreen.SAVED,
        )

        backups = list((tmp_path / "backups").rglob("*"))
        backup = [path for path in backups if path.is_file()]

        assert len(backup) == 1
        assert backup[0].read_text(encoding="utf-8") == ROUNDCUBE
        assert steps(app)[0] == (
            f"  Backed up the current filter set to {backup[0]}"
        )
        assert f"not on the server: {backup[0]}" in shown(app, "#summary")

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)

        gc.collect()
        whole = "".join(PASSWORD_KEYS)
        holders = [
            type(obj).__name__
            for obj in gc.get_objects()
            if isinstance(obj, dict | list | tuple | set)
            and obj is not PASSWORD_KEYS
            and _holds(obj, whole)
        ]
        del whole

        assert holders == []

    state = json.loads(state_file.read_text(encoding="utf-8"))
    stored = state["scripts"]["managesieve"]

    assert "# rule:[keep-boss]" in stored
    assert '"noreply@github.com"' in stored
    assert state["logins"] == 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("compare", "value"),
    [
        ("is", "GitHub <noreply@github.com>"),
        ("matches", "*noreply@github.com*"),
    ],
)
async def test_a_changed_comparison_still_finds_its_message(
    tmp_path, compare, value
):
    """#689's check 10: the filter saved after the comparison changed
    matches the message it came from, as the real API's search says.
    Break: leave the value as the form opened."""
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await search(pilot, app, folder="INBOX")
        await pilot.press("enter")
        await opened(pilot, app)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)
        pick(app.screen, "#compare", compare)
        form = app.screen
        assert isinstance(form, AddScreen)
        row = form.query_one(MatchRow)
        await settle(pilot, lambda: row.text() == value)

        found = await app.client.request(
            "mail.search",
            {
                "folder": "INBOX",
                "filter": form.params()["filter"],
            },
        )

        assert [each["subject"] for each in found["messages"]] == [
            "Build passed"
        ]

        await put_folder(pilot, app, "Lists")
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert f'header :{compare} "From" "{value}"' in shown(app, "#diff")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("action", ["switch", "remove", "move"])
async def test_a_filter_changed_through_the_real_api(tmp_path, action):
    """Off and on, removed, and moved (#521): the filter set the server
    holds is what the list then shows, and each change left a backup of the
    one before it. An off filter comes with no ``document``, and is still
    shown in words and not counted as broken. Break: count one with no
    ``document`` as broken, or send ``before`` for ``after``."""
    app = real_api(tmp_path)
    state_file = tmp_path / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["scripts"]["managesieve"] = TWO
    write_whole(state_file, state)

    def stored() -> str:
        state = json.loads(state_file.read_text(encoding="utf-8"))

        return state["scripts"]["managesieve"]

    def backups() -> list[str]:
        return [
            path.read_text(encoding="utf-8")
            for path in (tmp_path / "backups").rglob("*")
            if path.is_file()
        ]

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await settle(pilot, lambda: app.folders is not None)
        await to_filters(pilot, app)
        await settle(pilot, lambda: len(cells(app)) == 2)
        screen = app.screen
        assert isinstance(screen, FiltersScreen)

        async def says(words: str) -> None:
            await settle(pilot, lambda: screen.note_words == words)
            await settle(pilot, lambda: not screen.busy)

        # boss-lunch can never run under keep-boss.
        assert "(2 filters, 1 broken)" in screen.heading

        if action == "switch":
            await pilot.press("t")
            await reach(pilot, app, ChangeScreen)
            await pilot.press("y")
            await says("Turned off. t turns it on again.")

            assert app.filters is not None

            off = app.filters["filters"][0]

            assert off["disabled"] and off["document"] is None
            assert [row[1] for row in cells(app)] == ["off", "on"]
            assert screen.heading.endswith("(2 filters)")
            assert any("When" in line for line in pane(app))
            assert "if false" in stored()
            assert backups() == [TWO]

            await pilot.press("t")
            await reach(pilot, app, ChangeScreen)
            await pilot.press("y")
            await says("Turned on. t turns it off again.")

            assert [row[1] for row in cells(app)] == ["on", "on !"]
            assert "if false" not in stored()
            assert len(backups()) == 2

        elif action == "remove":
            for name, left in (("keep-boss", 1), ("boss-lunch", 0)):
                await pilot.press("delete")
                await reach(pilot, app, ChangeScreen)
                await pilot.press("y")
                await says(f'Removed "{name}". A backup was kept.')

                assert len(screen.names) == left
                assert f"# rule:[{name}]" not in stored()

            assert len(backups()) == 2
            assert TWO in backups()

        else:
            await pilot.press("m")
            await reach(pilot, app, PlaceScreen)
            await pilot.press("down", "enter")
            await reach(pilot, app, ChangeScreen)

            assert isinstance(app.screen, ChangeScreen)
            assert (
                "change-1",
                '! It would never run there: "boss-lunch" takes all its '
                "mail first.",
            ) in app.screen.lines

            await pilot.press("y")
            await says("Moved to 2 of 2.")

            assert [row[2] for row in cells(app)] == [
                "boss-lunch",
                "keep-boss",
            ]
            assert stored().index("[boss-lunch]") < stored().index(
                "[keep-boss]"
            )
            assert backups() == [TWO]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("action", ["create", "rename", "webmail"])
async def test_a_folder_changed_through_the_real_api(tmp_path, action):
    """Created, renamed, and hidden then shown (#526): what the mailbox is
    asked to do, and what it holds when the folders are read again. A
    rename changes the filter that puts mail there, a backup kept first.
    Break: send the rename the name without its parent, or carry a plan
    out before it is agreed."""
    app = real_api(tmp_path)
    state_file = tmp_path / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["marked"] = {"INBOX.Boss": "\\HasNoChildren"}
    state["imap_caps"] = ["NAMESPACE"]
    write_whole(state_file, state)

    def held() -> dict:
        return json.loads(state_file.read_text(encoding="utf-8"))

    def writes() -> list[list]:
        return held().get("imap_writes", [])

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        screen = app.mail_screen()
        assert screen is not None
        tree = screen.query_one("#tree", FolderTree)
        await settle(pilot, lambda: "INBOX.Boss" in tree.folders)
        await settle(pilot, lambda: bool(screen.listing) and not screen.busy)
        tree.focus()
        tree.reveal("INBOX.Boss")
        await settle(pilot, lambda: screen.focused is tree)
        await pilot.pause()

        async def says(words: str) -> None:
            await settle(pilot, lambda: screen.note_words == words)
            await settle(pilot, lambda: not screen.busy)

        if action == "webmail":
            assert tree.folders["INBOX.Boss"].hidden

            await pilot.press("w")
            await says("Shown in webmail. w hides it again.")

            assert not tree.folders["INBOX.Boss"].hidden
            assert writes() == [["subscribe_folder", "INBOX.Boss"]]

            await pilot.press("w")
            await says(
                "Hidden in webmail; mail still arrives. w shows it again."
            )

            assert tree.folders["INBOX.Boss"].hidden
            assert writes()[1:] == [["unsubscribe_folder", "INBOX.Boss"]]

            return

        await pilot.press("N" if action == "create" else "e")
        await reach(pilot, app, FolderNameScreen)
        await pilot.press("ctrl+u", *"Work", "enter")
        await reach(pilot, app, FolderChangeScreen)

        assert writes() == []

        await pilot.press("y")
        await reach(pilot, app, MailScreen)

        if action == "create":
            await says('Created "INBOX.Boss.Work".')

            assert "INBOX.Boss.Work" in tree.folders
            assert writes()[0] == ["create_folder", "INBOX.Boss.Work"]

            return

        await says("Renamed; 1 filter changed. A backup was kept.")

        assert "INBOX.Work" in tree.folders
        assert "INBOX.Boss" not in tree.folders
        assert ["rename_folder", "INBOX.Boss", "INBOX.Work"] in writes()

        stored = held()["scripts"]["managesieve"]

        assert 'fileinto "INBOX.Work"' in stored
        assert "INBOX.Boss" not in stored
        assert [
            path.read_text(encoding="utf-8")
            for path in (tmp_path / "backups").rglob("*")
            if path.is_file()
        ] == [ROUNDCUBE]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "compare", "value"),
    [
        ("From", "contains", "noreply@github.com"),
        ("From", "is", "GitHub <noreply@github.com>"),
        ("From", "matches", "*noreply@github.com*"),
        ("List-Id", "contains", "repo.github.com"),
        ("List-Id", "is", "repo <repo.github.com>"),
        ("List-Id", "matches", "*repo.github.com*"),
        ("To", "contains", BOTH),
        ("To", "is", BOTH),
        ("To", "matches", f"*{BOTH}*"),
    ],
)
async def test_a_value_picked_in_find_finds_its_message(
    tmp_path, header, compare, value
):
    """#639's check 44: what mailctl gives for a header, put in the row,
    finds the message it came from, and no other. Break: put in the header
    as the list shows it, and a pattern finds nothing."""
    app = real_api(tmp_path)
    state = tmp_path / "state.json"
    other = GITHUB_MAIL.replace("noreply@github.com", "boss@example.com")
    write_whole(
        state,
        {
            **json.loads(state.read_text(encoding="utf-8")),
            "messages": {"1": other, "2": LIST_MAIL},
        },
    )

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: len(rows(app)) == 2)
        mail = app.screen
        assert isinstance(mail, MailScreen)
        await settle(pilot, lambda: mail.message.get("uid") == 2)
        form = await open_find(pilot, app)
        pick(form, "#compare", compare)
        await pilot.pause()

        match = next(iter(form.query(MatchRow).results(MatchRow)))
        overlay = match.query_one(PartOverlay)
        match.query_one(PartSelect).focus()
        await pilot.press("enter")
        await settle(pilot, lambda: overlay.has_focus)
        overlay.highlighted = [each[0] for each in overlay.entries].index(
            header
        )
        await pilot.press("right", "enter")
        await settle(pilot, lambda: match.text() == value)

        assert match.chosen() == ("header", header)

        await pilot.press("ctrl+s")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: not mail.busy and len(rows(app)) == 1)
        await settle(pilot, lambda: mail.message.get("uid") == 2)
