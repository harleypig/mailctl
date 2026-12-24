"""Deleting a message, or every one listed, and moving one (#548), against
the stub, which works each plan out as the API does.

The operator: "There doesn't seem to be a way to delete an individual
email", "or to delete the results of a search. Delete moves to the
trash." Whether a delete moves or destroys is the plan's to say, so these
check what was sent and what was asked, by keyboard alone at 80x24."""

import re

import pytest
from conftest import settle
from mailctl_tui import screens
from mailctl_tui.frame import MenuScreen
from mailctl_tui.matches import DIVIDER
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import (
    DeleteLimitScreen,
    DeleteScreen,
    MoveField,
    MoveFolder,
    MoveScreen,
)
from mailctl_tui.screens import MailScreen
from test_flow import cancelled, error_popup, find, reach, shown
from test_follow import MESSAGES, listing, message, shows
from test_legibility import text
from textual.widgets import Button, DataTable
from textual.widgets._select import SelectOverlay

SMALL = (80, 24)

FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [
        {
            "name": name,
            "subscribed": True,
            "role": role,
            "messages": count,
            "unseen": 0,
            "size": 0,
        }
        for name, role, count in (
            ("INBOX", None, 4),
            ("Deleted Items", "trash", 7),
            ("INBOX.Lists", None, 4),
            ("Archive", None, 0),
        )
    ],
}

NO_TRASH = {
    **FOLDERS,
    "folders": [{**each, "role": None} for each in FOLDERS["folders"]],
}

IN_TRASH = {**listing(), "folder": "Deleted Items"}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
async def start(pilot, app, uid: int = 41) -> MailScreen:
    """Mail with its list read and message ``uid`` showing."""
    await shows(pilot, app, 41)
    table = app.screen.query_one(DataTable)

    while app.screen.message.get("uid") != uid:
        await pilot.press("down")
        await settle(pilot, lambda: bool(app.screen.message))

    assert app.focused is table

    return app.screen


# ----------------------------------------------------------------------------
def scenery(scene, **changes) -> None:
    scene.flow(
        **{
            "folders": FOLDERS,
            "listing": listing(),
            "messages": MESSAGES,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
def uids(app) -> list[int]:
    """The UIDs the list holds, as laid out."""
    return [
        int(str(row.key.value))
        for row in app.mail_screen().query_one(DataTable).ordered_rows
    ]


# ----------------------------------------------------------------------------
def popup_text(app) -> str:
    return " ".join(words for _, words in app.screen.lines)


# ----------------------------------------------------------------------------
def sent(scene, method: str) -> int:
    return len(scene.params(method))


# ----------------------------------------------------------------------------
async def idle(pilot, app) -> None:
    await settle(
        pilot,
        lambda: (
            isinstance(app.screen, MailScreen)
            and app.screen.is_current
            and not app.screen.busy
        ),
    )


# ----------------------------------------------------------------------------
async def at_rest(pilot, app) -> None:
    """``idle``, and the pane has read the message it follows too. While
    that is on its way Escape stops it, and another wait's words are not on
    the status line, so a key or a look that is about something else comes
    after it (#705). Not for a scene that holds that read."""
    await idle(pilot, app)
    await settle(pilot, lambda: not app.mail_screen().reading)


# ----------------------------------------------------------------------------
async def small_y_does_nothing(pilot, app, scene) -> None:
    """Over a delete for good: ``y`` leaves the popup up with nothing
    sent, and the popup names the key it takes. No button stands for that
    key, so Tab and Enter cannot do what it does."""
    await pilot.press("y")
    await pilot.pause(0.1)

    assert isinstance(app.screen, DeleteScreen)
    assert sent(scene, "mail.delete.execute") == 0
    assert "Press capital Y" in popup_text(app)
    assert [button.id for button in app.screen.query(Button)] == ["close"]


# ----------------------------------------------------------------------------
def messages_in(app, folder: str) -> int | None:
    return app.screen.query_one("#tree").folders[folder].messages


# ############################################################################
# One message
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pane", ["list", "reader"])
async def test_delete_moves_the_message_and_asks_nothing(scene, pane):
    """Delete, from the list and from the message: the plan is asked for
    without ``discard``, pinned to the listing, and carried out; the row
    goes, the next message is highlighted and shown, the counts follow,
    and the note names the real folder. Break: send ``discard``, ask
    first, or read the listing again, and this goes red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await start(pilot, app, 40)

        if pane == "reader":
            await pilot.press("enter")
            await settle(pilot, lambda: app.focused.id == "reader")

        focused = app.focused
        searches = sent(scene, "mail.search")
        await pilot.press("delete")
        await settle(pilot, lambda: uids(app) == [41, 39, 38])
        await shows(pilot, app, 39)

        assert app.screen is screen
        assert app.focused is focused
        assert scene.params("mail.delete.plan") == [
            {"uids": [40], "folder": "INBOX.Lists", "uidvalidity": 1700}
        ]
        assert scene.params("mail.delete.execute") == [{"plan_id": "d-1"}]
        assert sent(scene, "mail.search") == searches
        assert screen.query_one(DataTable).cursor_row == 1
        assert "Moved to Deleted Items." in shown(app, "Notice")
        assert messages_in(app, "INBOX.Lists") == 3
        assert messages_in(app, "Deleted Items") == 8


# ----------------------------------------------------------------------------
async def test_deleting_the_last_goes_to_the_one_before(scene):
    """Break: leave the highlight past the end, and this goes red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app, 38)
        await pilot.press("delete")
        await shows(pilot, app, 39)

        assert uids(app) == [41, 40, 39]


# ----------------------------------------------------------------------------
async def test_deleting_the_only_one_leaves_an_empty_list_that_says_so(scene):
    """From the message, which is then gone: the list has the focus, and
    the list pane says the folder is empty (#636)."""
    one = {**listing(), "messages": listing()["messages"][:1]}
    scenery(scene, listing=one)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await start(pilot, app)
        await pilot.press("enter", "delete")
        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)

        assert "is empty" in shown(app, "#empty-words")
        assert app.focused is screen.query_one(DataTable)

        # Nothing left to act on, and each key says so.
        for key in ("delete", "D", "X", "m"):
            await pilot.press(key)
            await pilot.pause(0.1)

            assert "the list is empty" in shown(app, "Notice"), key

        assert sent(scene, "mail.delete.plan") == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"listing": IN_TRASH}, "is already in 'Deleted Items'"),
        ({"delete_mode": "discard"}, "deleted for good, not moved"),
    ],
    ids=["in the trash folder", "the user's setting"],
)
async def test_a_delete_the_plan_says_is_for_good_is_asked_first(
    scene, changes, says
):
    """The same Delete, but the plan destroys the message: the popup says
    so and which message; Enter on Close, ``n`` and Escape keep it and
    drop the plan; a lower-case ``y`` does nothing, and the popup says it
    takes a capital; ``Y`` deletes. Break: carry the plan out whatever its
    ``discard`` says, or take ``y`` for it, and this goes red."""
    scenery(scene, **changes)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app, 40)

        for count, key in enumerate(("enter", "n", "escape"), 1):
            await pilot.press("delete")
            await reach(pilot, app, DeleteScreen)

            assert says in popup_text(app)
            assert "cannot be brought back" in popup_text(app)
            assert "Subject: Subject 40" in popup_text(app)

            await small_y_does_nothing(pilot, app, scene)
            await pilot.press(key)
            await idle(pilot, app)
            await settle(
                pilot, lambda c=count: sent(scene, "plan.discard") == c
            )

            assert "Nothing was deleted." in shown(app, "Notice")

        assert uids(app) == [41, 40, 39, 38]
        assert sent(scene, "mail.delete.execute") == 0

        await pilot.press("delete")
        await reach(pilot, app, DeleteScreen)
        await pilot.press("Y")
        await settle(pilot, lambda: uids(app) == [41, 39, 38])

        assert "Deleted for good." in shown(app, "Notice")
        assert all(
            "discard" not in params
            for params in scene.params("mail.delete.plan")
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["D", "shift+delete"])
async def test_delete_for_good_always_asks(scene, key):
    """Break: send no ``discard``, or skip the question, and this goes
    red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press(key)
        await reach(pilot, app, DeleteScreen)

        assert scene.params("mail.delete.plan")[0]["discard"] is True
        assert sent(scene, "mail.delete.execute") == 0

        await small_y_does_nothing(pilot, app, scene)
        await pilot.press("Y")
        await settle(pilot, lambda: uids(app) == [40, 39, 38])

        assert messages_in(app, "INBOX.Lists") == 3
        assert messages_in(app, "Deleted Items") == 7


# ----------------------------------------------------------------------------
def test_a_plan_that_does_not_say_is_worded_as_for_good():
    """Break: read a plan with no ``discard`` as a move."""
    screen = DeleteScreen({"folder": "INBOX", "count": 1, "messages": []})

    assert "cannot be brought back" in " ".join(w for _, w in screen.lines)


# ----------------------------------------------------------------------------
async def test_delete_does_nothing_from_the_folder_tree(scene):
    """There it would read as deleting the folder. Break: let it through,
    and this goes red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await start(pilot, app)
        screen.query_one("#tree").focus()
        await pilot.press("delete")
        await pilot.pause(0.2)

        assert "it acts on a message" in shown(app, "Notice")
        assert sent(scene, "mail.delete.plan") == 0


# ############################################################################
# Every message listed
# ############################################################################


# ----------------------------------------------------------------------------
async def test_delete_all_listed_counts_them_and_runs_on_y(scene):
    """After a search: the popup has the plan's count, the folder and
    where they go; Escape changes nothing; ``y`` moves them all. Break:
    carry it out unasked, or send the folder rather than the list, and
    this goes red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await find(pilot, app, sender="github")
        await idle(pilot, app)
        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)

        assert (
            "Move the 4 messages listed from 'INBOX.Lists' to 'Deleted "
            "Items'?" in popup_text(app)
        )

        await pilot.press("escape")
        await idle(pilot, app)

        assert sent(scene, "mail.delete.execute") == 0

        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])
        await idle(pilot, app)

        assert scene.params("mail.delete.plan")[-1] == {
            "uids": [41, 40, 39, 38],
            "folder": "INBOX.Lists",
            "uidvalidity": 1700,
        }
        assert "Moved 4 messages to Deleted Items." in shown(app, "Notice")
        assert "Nothing in 'INBOX.Lists' matches" in shown(app, "#empty-words")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "changes",
    [{"listing": IN_TRASH}, {"delete_mode": "discard"}],
    ids=["in the trash folder", "the user's setting"],
)
async def test_delete_all_listed_for_good_takes_a_capital_y(scene, changes):
    """A search's results gone for good are asked about as one message
    is. Break: take ``y`` for it, and this goes red."""
    scenery(scene, **changes)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await find(pilot, app, sender="github")
        await idle(pilot, app)
        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)

        assert "Delete the 4 messages listed" in popup_text(app)

        await small_y_does_nothing(pilot, app, scene)
        await pilot.press("Y")
        await settle(pilot, lambda: uids(app) == [])


# ----------------------------------------------------------------------------
async def test_a_list_that_only_said_there_may_be_more_is_asked_as_ever(scene):
    """The count finds nothing else, so the popup offers no choice; the
    emptied list is read again. Break: take ``more`` for a fact, or leave
    the list, and this goes red."""
    scenery(scene, listing={**listing(), "more": True})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("X")
        await reach(pilot, app, DeleteScreen)
        searches = sent(scene, "mail.search")

        assert searches == 2

        await pilot.press("y")
        await settle(pilot, lambda: sent(scene, "mail.search") == searches + 1)


# ----------------------------------------------------------------------------
async def test_delete_all_over_the_limit_offers_to_raise_it(scene):
    """501 listed: the limit's popup, which Escape leaves with nothing
    sent; ``l`` plans again at the count, and that still asks. Break:
    raise the limit unasked, or delete on ``l`` alone, and this goes
    red."""
    first = listing()["messages"][0]
    many = {
        **listing(),
        "messages": [{**first, "uid": 1000 - n} for n in range(501)],
    }
    scenery(scene, listing=many, messages={}, message=message(1000))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shows(pilot, app, 1000)
        await pilot.press("X")
        await reach(pilot, app, DeleteLimitScreen)

        assert "501 messages" in popup_text(app)
        assert "at most 500" in popup_text(app)

        await pilot.press("escape")
        await idle(pilot, app)

        assert sent(scene, "mail.delete.plan") == 1

        await pilot.press("X")
        await reach(pilot, app, DeleteLimitScreen)
        await pilot.press("l")
        await reach(pilot, app, DeleteScreen)

        assert scene.params("mail.delete.plan")[-1]["max_messages"] == 501
        assert sent(scene, "mail.delete.execute") == 0

        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == [])


# ############################################################################
# Moving
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("pane", ["list", "reader"])
async def test_move_picks_a_folder_and_moves(scene, pane):
    """``m``, from the list and from the message, opens the folders,
    grouped as the filter form's, the message's own left out; typing finds
    one and Enter moves it there, with nothing more asked, and the focus
    stays where it was. Break: keep its own folder in the list, ask again,
    or take ``m`` from the list alone, and this goes red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app, 40)

        if pane == "reader":
            await pilot.press("enter")
            await settle(pilot, lambda: app.focused.id == "reader")

        focused = app.focused
        await pilot.press("m")
        await reach(pilot, app, MoveScreen)
        select = app.screen.query_one(MoveFolder)
        await settle(pilot, lambda: select.expanded)

        assert [key for key, _, _ in select.entries] == [
            "INBOX",
            "Deleted Items",
            DIVIDER,
            "Archive",
        ]
        assert "Subject 40" in popup_text(app)

        await pilot.press("a", "r", "c", "enter")
        await settle(pilot, lambda: uids(app) == [41, 39, 38])
        await shows(pilot, app, 39)

        assert scene.params("mail.move.plan") == [
            {
                "uid": 40,
                "folder": "INBOX.Lists",
                "uidvalidity": 1700,
                "destination": "Archive",
            }
        ]
        assert sent(scene, "mail.move.execute") == 1
        assert "Moved to Archive." in shown(app, "Notice")
        assert app.focused is focused
        assert messages_in(app, "Archive") == 1


# ----------------------------------------------------------------------------
async def test_escape_leaves_the_move_with_one_key(scene):
    """With the folders open. Break: close only the list, and this goes
    red."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("m")
        await reach(pilot, app, MoveScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press("escape")
        await idle(pilot, app)

        assert sent(scene, "mail.move.plan") == 0
        assert app.focused is app.screen.query_one(DataTable)


# ----------------------------------------------------------------------------
async def test_the_folder_is_typed_where_the_folders_are_not_known(scene):
    """And one that does not exist is refused in a popup, the message
    still listed."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        app.folders = None
        await pilot.press("m")
        await reach(pilot, app, MoveScreen)

        assert isinstance(app.focused, MoveField)

        await pilot.press(*"Nowhere", "enter")
        heading, lines = await error_popup(pilot, app)

        assert heading == "Move to folder"
        assert "no folder named 'Nowhere'" in lines[0]
        assert uids(app) == [41, 40, 39, 38]
        assert sent(scene, "mail.move.execute") == 0


# ############################################################################
# Refusals
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["delete", "X"])
async def test_with_no_trash_folder_the_popup_names_the_other_way(scene, key):
    """Break: say only what mailctl said, and this goes red."""
    scenery(scene, folders=NO_TRASH)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press(key)
        _heading, lines = await error_popup(pilot, app)

        assert "There is no trash folder" in lines[1]
        assert "D (Delete for good)" in lines[1]

        await pilot.press("escape")
        await idle(pilot, app)

        assert uids(app) == [41, 40, 39, 38]
        assert sent(scene, "mail.delete.execute") == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["delete", "m"])
async def test_a_message_someone_else_took_reads_the_list_again(scene, key):
    """The popup says the folder changed, and the list is read again.
    Break: leave the stale list, and this goes red."""
    scenery(scene, gone=[41])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press(key)

        if key == "m":
            await reach(pilot, app, MoveScreen)
            await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
            await pilot.press("a", "enter")

        _heading, lines = await error_popup(pilot, app)

        assert "no message with uid 41" in lines[0]
        assert "the list is read again" in lines[1]

        await settle(pilot, lambda: uids(app) == [40, 39, 38])
        await pilot.press("escape")
        await shows(pilot, app, 40)

        assert sent(scene, "mail.delete.execute") == 0
        assert sent(scene, "mail.move.execute") == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["uidvalidity_changed", "refused"])
async def test_a_refused_execute_says_so_and_reads_the_list(scene, code):
    """The plan was good and carrying it out was not, so what is left is
    read rather than guessed. Break: drop the row before the answer, and
    this goes red."""
    scenery(
        scene,
        refuse="mail.delete.execute",
        refusal_message="the folder was renumbered",
        refusal_code=code,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        searches = sent(scene, "mail.search")
        await pilot.press("delete")
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: sent(scene, "mail.search") == searches + 1)
        await pilot.press("escape")
        await idle(pilot, app)

        assert uids(app) == [41, 40, 39, 38]


# ############################################################################
# Waiting
# ############################################################################


# ----------------------------------------------------------------------------
async def test_keys_wait_for_a_delete_and_escape_stops_it(scene):
    """While the plan is awaited the status row says so, and a second
    Delete, a search and a reload send nothing; Escape stops it, nothing
    changed, and the keys are back. Break: let a key through while one is
    under way, and this goes red."""
    scenery(scene, hold="mail.delete.plan")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("delete")
        await settle(pilot, lambda: "Deleting the message" in text(app))
        before = scene.seen()["methods"]
        await pilot.press("delete", "D", "X", "m", "/", "ctrl+r", "a")
        await pilot.pause(0.2)

        assert isinstance(app.screen, MailScreen)
        assert scene.seen()["methods"] == before

        await pilot.press("escape")
        await settle(pilot, lambda: len(cancelled(scene)) == 1)
        await settle(
            pilot,
            lambda: "Stopped; nothing was changed." in shown(app, "Notice"),
        )

        assert uids(app) == [41, 40, 39, 38]

        await pilot.press("delete")
        await settle(pilot, lambda: uids(app) == [40, 39, 38])


# ----------------------------------------------------------------------------
async def test_a_delete_stopped_too_late_still_leaves_the_list(scene):
    """The move had been made, so the row goes. Break: ignore the answer
    to a stopped change, and this goes red."""
    scenery(scene, hold="mail.delete.execute", cancel_answer="result")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("delete")
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.delete.execute"
        )
        await pilot.press("escape")
        await settle(pilot, lambda: uids(app) == [40, 39, 38])

        assert "so it finished" in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_a_plan_stopped_too_late_is_dropped(scene):
    """Its answer came after Escape: discarded, and nothing deleted."""
    scenery(scene, hold="mail.delete.plan", cancel_answer="result")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("delete")
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.delete.plan"
        )
        await pilot.press("escape")
        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)

        assert sent(scene, "mail.delete.execute") == 0
        assert uids(app) == [41, 40, 39, 38]


# ############################################################################
# The menu, and the size of the popups
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_message_menu_holds_the_four_whole_at_80x24(scene):
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        await pilot.pause(0.2)
        drawn = text(app)

        for words, key in (
            ("Move to folder...", "m"),
            ("Delete", "Delete"),
            ("Delete for good...", "D"),
            ("Delete all listed...", "X"),
        ):
            assert re.search(rf"{re.escape(words)} +{key} ", drawn), words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, (60, 20)])
async def test_the_popups_fit_with_a_long_subject(scene, size):
    """The buttons stay on screen however long the subject is. Break:
    show the subject whole, and this goes red."""
    long = {
        "from": "Someone <someone@example.com>",
        "subject": "word " * 200,
    }
    plan = {
        "folder": "Deleted Items",
        "in_trash": True,
        "count": 1,
        "messages": [long],
    }
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await shows(pilot, app, 41)

        for popup, label in (
            (DeleteScreen(plan), "Press capital Y to delete it for good"),
            (MoveScreen(long, "INBOX", None), "Move it to"),
        ):
            app.push_screen(popup)
            await reach(pilot, app, type(popup))
            await pilot.pause(0.1)

            assert label in text(app)
            assert "Close  Esc" in text(app)

            await pilot.press("escape")
            await reach(pilot, app, MailScreen)
