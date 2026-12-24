"""Mail's message pane follows the highlight (#584), as Filters' pane
follows the filter highlighted: every way of moving the highlight shows
the message it lands on; a run of quick moves reads only the last; an
answer for a message the highlight has left is dropped; Enter and Escape
go into the pane and back; and nothing is marked read.

``FOLLOW_AFTER`` is patched short here, since Textual has no clock to
fake; a test about the settle patches it long.
"""

import asyncio
import copy
import json

import pytest
from conftest import LISTING, MESSAGE, SIZE, reach, settle
from mailctl_tui import screens
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import FilterList, FilterText
from test_flow import rows, search, shown
from test_menus import FOLDERS, SOURCE, listed
from test_real_api import GITHUB_MAIL, PASSWORD_KEYS, real_api
from textual.widgets import DataTable, Tree
from whole_file import write_whole

# The messages listed, newest first.
UIDS = (41, 40, 39, 38)

# What a mail.view may carry: never a word that would mark it read.
VIEW_PARAMS = {"uid", "folder", "uidvalidity", "raw"}


# ----------------------------------------------------------------------------
def listing() -> dict:
    messages = []

    for place, uid in enumerate(UIDS):
        item = copy.deepcopy(LISTING["messages"][0])
        item |= {
            "uid": uid,
            "subject": f"Subject {uid}",
            "received": f"2026-10-2{9 - place}T08:00:00",
        }
        messages.append(item)

    return {**LISTING, "messages": messages}


# ----------------------------------------------------------------------------
def message(uid: int) -> dict:
    document = copy.deepcopy(MESSAGE)
    document["message"] |= {"uid": uid, "body": f"Body of {uid}"}

    return document


MESSAGES = {str(uid): message(uid) for uid in UIDS}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def follow_scene(scene, **changes) -> None:
    scene.flow(
        **{
            "folders": FOLDERS,
            "listing": listing(),
            "messages": MESSAGES,
            "source": SOURCE,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
async def shows(pilot, app, uid: int) -> None:
    """Let the app work until the pane shows message ``uid``."""
    await settle(
        pilot,
        lambda: (
            isinstance(app.screen, MailScreen)
            and app.screen.message.get("uid") == uid
            and f"Body of {uid}" in shown(app, "#body")
        ),
    )


# ----------------------------------------------------------------------------
def viewed(scene) -> list[int]:
    """The UID of every readable ``mail.view`` asked, in order."""
    return [
        params["uid"]
        for params in scene.params("mail.view")
        if not params.get("raw")
    ]


# ############################################################################
# Following
# ############################################################################


# ----------------------------------------------------------------------------
async def test_every_way_of_moving_the_highlight_shows_its_message(scene):
    """A folder opening, the arrows, j and k, g and G, Left and Right from
    the list and from the message, the page keys, a click, a search
    landing and a folder chosen in the tree each show the message the
    highlight lands on, scrolled to its top. Break: draw the pane only on
    Enter, as before, and this goes red at the first key."""
    follow_scene(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        assert isinstance(mail, MailScreen)
        table = mail.query_one("#messages", DataTable)
        reader = mail.query_one("#reader")
        await shows(pilot, app, 41)

        for key, uid in (
            ("down", 40),
            ("j", 39),
            ("k", 40),
            ("up", 41),
            ("G", 38),
            ("g", 41),
            ("right", 40),
            ("left", 41),
            ("pagedown", 38),
            ("pageup", 41),
        ):
            await pilot.press(key)
            await shows(pilot, app, uid)

            assert table.has_focus, key
            assert reader.scroll_y == 0, key

        reader.focus()
        await pilot.press("right")
        await shows(pilot, app, 40)
        await pilot.press("left")
        await shows(pilot, app, 41)

        assert reader.has_focus

        # A click on a row not highlighted highlights it; the header is
        # the table's first line.
        await pilot.click("#messages", offset=(30, 3))
        await shows(pilot, app, 39)

        assert table.cursor_row == 2

        # A search lands on its first row.
        await search(pilot, app, folder="Lists", sender="GitHub")
        await shows(pilot, app, 41)

        # A folder chosen in the tree, its first row.
        await pilot.press("G")
        await shows(pilot, app, 38)
        tree = mail.query_one("#tree", Tree)
        tree.focus()
        tree.move_cursor(tree.root.children[3])
        await pilot.press("enter")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 3)
        await shows(pilot, app, 41)

    assert scene.params("mail.search")[-1] == {"folder": "Archive"}


# ----------------------------------------------------------------------------
async def test_a_run_of_quick_moves_reads_only_the_last(scene, monkeypatch):
    """Holding a key down reads nothing until it stops, then the message
    the highlight stopped on, once; meanwhile the pane says the message
    is coming and no longer shows the one it left. Break: read on every
    highlight, or keep the old body until the new one comes, and this
    goes red."""
    follow_scene(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await shows(pilot, app, 41)
        monkeypatch.setattr(screens, "FOLLOW_AFTER", 1.0)

        await pilot.press("down", "down", "down", "up", "down")

        assert viewed(scene) == [41]
        assert shown(app, "#body") == "Opening the message ..."
        assert not app.screen.message

        await shows(pilot, app, 38)
        await pilot.pause(0.5)

    assert viewed(scene) == [41, 38]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("changes", "release"),
    [
        # The API answers the cancel with the message, as one that had
        # already read it.
        ({"cancel_answer": "result"}, False),
        # The API hears no cancel, and answers once it is let go.
        ({"hold_deaf": True}, True),
    ],
    ids=["answered-the-cancel", "deaf-to-the-cancel"],
)
async def test_an_answer_for_a_message_left_behind_is_dropped(
    scene, changes, release
):
    """The highlight leaves a message while it is being read: that read
    is cancelled, and its answer, whenever it comes, never takes the
    pane, which shows the message highlighted. Break: let the answer land
    wherever the highlight is, and this goes red."""
    follow_scene(scene, hold="mail.view", **changes)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")

        assert shown(app, "#body") == "Opening the message ..."

        await pilot.press("down")
        await settle(
            pilot,
            lambda: "$/cancelRequest" in scene.seen().get("methods", []),
        )

        if release:
            scene.release()

        seen: set = set()

        def landed() -> bool:
            seen.add(mail.message.get("uid"))

            return mail.message.get("uid") == 40

        await settle(pilot, landed)
        await pilot.pause(0.5)

        assert 41 not in seen
        assert mail.message.get("uid") == 40
        assert "Body of 41" not in shown(app, "#body")

    assert viewed(scene) == [41, 40]
    cancels = scene.params("$/cancelRequest")

    assert len(cancels) == 1


# ############################################################################
# Into the pane and back, as on Filters
# ############################################################################


# ----------------------------------------------------------------------------
async def test_enter_and_escape_go_into_the_message_and_back(scene):
    """Enter, Tab, or a double click on the highlighted row go into the
    message the pane shows, reading nothing more; Escape and Shift+Tab
    come back to the list. Filters does the same with its filter. Break:
    keep Enter reading the message again, or Escape doing nothing in the
    pane, and this goes red."""
    follow_scene(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        await shows(pilot, app, 41)

        for into, out in (
            ("enter", "escape"),
            ("tab", "shift+tab"),
            ("double_click", "escape"),
        ):
            if into == "double_click":
                # On the highlighted row, away from its cursor's column.
                await pilot.double_click("#messages", offset=(60, 1))

            else:
                await pilot.press(into)

            await settle(
                pilot, lambda: mail.pane_with_focus() == "reader-pane"
            )
            await pilot.press(out)
            await settle(pilot, lambda: mail.pane_with_focus() == "list-pane")

        assert viewed(scene) == [41]
        assert "Body of 41" in shown(app, "#body")

        # Filters, the same keys.
        await pilot.press("2")
        await settle(
            pilot, lambda: isinstance(app.focused, FilterList) and app.filters
        )
        await pilot.press("enter")
        await settle(pilot, lambda: isinstance(app.focused, FilterText))
        await pilot.press("escape")
        await settle(pilot, lambda: isinstance(app.focused, FilterList))


# ############################################################################
# What already worked, with the pane following
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_raw_source_stays_chosen_from_message_to_message(scene):
    """With the raw source chosen, the next message highlighted is shown
    as its source too. Break: forget ``raw`` on moving, and this goes
    red."""
    follow_scene(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        mail = app.screen
        await shows(pilot, app, 41)
        await pilot.press("u")
        await settle(pilot, lambda: "\\x1b[2J" in shown(app, "#body"))
        await pilot.press("down")
        await settle(
            pilot,
            lambda: (
                [p for p in scene.params("mail.view") if p.get("raw")][-1][
                    "uid"
                ]
                == 40
            ),
        )
        await settle(pilot, lambda: "\\x1b[2J" in shown(app, "#body"))

        assert mail.raw
        assert mail.message.get("uid") == 40
        # The pane shows it is the source; the status line does not say
        # so again (#584).
        assert "raw source" not in shown(app, "#place")


# ----------------------------------------------------------------------------
async def test_a_filter_like_the_message_is_like_the_one_highlighted(scene):
    """``a`` builds the filter from the message the highlight is on.
    Break: keep the message Enter last opened, and this goes red."""
    follow_scene(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await shows(pilot, app, 41)
        await pilot.press("down", "down")
        await shows(pilot, app, 39)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)

    likes = [p for p in scene.params("mail.search") if "like" in p]

    assert [p["like"]["uid"] for p in likes] == [39]


# ----------------------------------------------------------------------------
async def test_the_pane_says_what_it_waits_on_and_what_is_empty(scene):
    """While the folder is being read the pane says so, and for an empty
    folder the list pane says the folder is empty, and the message's
    nothing (#636). Break: leave the list pane blank, or the message's
    asking for Enter on a message, and this goes red."""
    follow_scene(
        scene, hold="mail.search", listing={**LISTING, "messages": []}
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await settle(
            pilot,
            lambda: shown(app, "#body") == "Searching the default folder ...",
        )
        scene.release()
        await settle(pilot, lambda: "empty" in shown(app, "#empty-words"))

        assert shown(app, "#empty-words") == (
            "'INBOX.Lists' is empty. Choose another folder in the tree."
        )
        assert shown(app, "#body") == ""
        assert not rows(app)

    assert scene.params("mail.view") == []


# ############################################################################
# Nothing is marked read
# ############################################################################


# ----------------------------------------------------------------------------
async def test_following_asks_for_nothing_that_marks_a_message_read(scene):
    """Every read the pane makes is ``mail.view``, which peeks, with no
    word that could mark anything; nothing else is asked. Break: send a
    mark with each read, and this goes red."""
    follow_scene(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await shows(pilot, app, 41)

        for key, uid in (("down", 40), ("down", 39), ("G", 38)):
            await pilot.press(key)
            await shows(pilot, app, uid)

    methods = set(scene.seen().get("methods", []))

    assert methods <= {
        "initialize",
        "filter.list",
        "folder.list",
        "mail.search",
        "mail.view",
        "shutdown",
    }
    assert viewed(scene) == [41, 40, 39, 38]
    assert all(set(p) <= VIEW_PARAMS for p in scene.params("mail.view"))


# ----------------------------------------------------------------------------
async def test_a_search_is_not_taken_for_the_listing_before_it(scene):
    """``test_flow.search`` waits for its own search's messages: with the
    answer held, the listing Mail made as it started does not end the wait
    (#641). Break: wait for any rows and this goes red."""
    follow_scene(scene, hold="mail.search", hold_with="folder")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await listed(pilot, app)
        await shows(pilot, app, 41)
        searching = asyncio.create_task(search(pilot, app))
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        # Longer than ``settle`` takes to look again.
        await pilot.pause(0.2)

        assert rows(app)
        assert not searching.done()

        scene.release()
        await searching

        assert app.screen.listing_doing == ""


# ----------------------------------------------------------------------------
async def test_following_leaves_every_message_unread_on_the_real_api(
    tmp_path,
):
    """Against the real API and its IMAP double: the pane reads each
    message it follows, and the mailbox takes no write, so nothing is
    marked read. Break: send ``mail.mark`` as a message shows, and this
    goes red."""
    app = real_api(tmp_path)
    state_file = tmp_path / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["messages"]["2"] = GITHUB_MAIL.replace(
        "Build passed", "Build failed"
    )
    write_whole(state_file, state)

    async with app.run_test(size=SIZE) as pilot:
        from mailctl_tui.app import PasswordScreen

        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await search(pilot, app, folder="INBOX")
        mail = app.screen
        assert isinstance(mail, MailScreen)
        await settle(pilot, lambda: bool(mail.message))
        first = mail.message.get("uid")
        await pilot.press("down")
        await settle(
            pilot,
            lambda: bool(mail.message) and mail.message.get("uid") != first,
        )

        assert [row[0] for row in rows(app)] == ["u", "u"]

    state = json.loads(state_file.read_text(encoding="utf-8"))

    assert "imap_writes" not in state
