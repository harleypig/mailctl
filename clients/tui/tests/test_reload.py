"""A reload keeps your place (#646), against the stub. Before it, reading
message 4, ``Ctrl+R`` then ``Delete`` deleted message 1. The checks are the
design's, by number, each at both sizes it names."""

import copy

import pytest
from conftest import (
    CAPABILITIES,
    MESSAGE,
    find,
    keep_settings,
    reach,
    settle,
)
from mailctl_tui import screens
from mailctl_tui.frame import MenuScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.remove import DeleteScopeScreen
from mailctl_tui.screens import MailScreen, Reader
from mailctl_tui.tree import FolderTree
from test_delete import FOLDERS, idle, scenery, sent, uids
from test_flow import shown
from test_follow import listing, viewed
from test_menus import screen_text
from textual.screen import Screen
from textual.widgets import DataTable

RELOADED = "Reloaded."
HIDDEN = "'INBOX.Lists' is empty. t shows the folders, to choose another."
GONE = "Reloaded. The message you were on is no longer listed."

# Newest first, more than either size shows at once.
UIDS = list(range(130, 100, -1))
COUNT = len(UIDS)
NEW = 131


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
@pytest.fixture(params=[(80, 24), (60, 20)], ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
def item(uid: int) -> dict:
    return {**listing()["messages"][0], "uid": uid, "subject": f"Subj {uid}"}


# ----------------------------------------------------------------------------
def view(uid: int) -> dict:
    document = copy.deepcopy(MESSAGE)
    lines = "\n".join(f"line {line}" for line in range(60))
    document["message"] |= {"uid": uid, "body": f"Body of {uid}\n{lines}"}

    return document


# ----------------------------------------------------------------------------
def folder_of(scene, **changes) -> None:
    scenery(
        scene,
        **{
            "listing": {**listing(), "messages": [item(uid) for uid in UIDS]},
            "messages": {str(uid): view(uid) for uid in [NEW, *UIDS]},
            "source": {
                "version": 2,
                "source": {
                    "text": "\n".join(f"Raw {line}" for line in range(60)),
                    "truncated": False,
                    "omitted": 0,
                },
            },
            **changes,
        },
    )


# ----------------------------------------------------------------------------
def highlighted(app) -> int:
    mail = app.mail_screen()

    return mail.listing["messages"][mail.query_one(DataTable).cursor_row][
        "uid"
    ]


# ----------------------------------------------------------------------------
def screen_line(app) -> int:
    """The line of the list the highlight is on."""
    table = app.mail_screen().query_one(DataTable)

    return table.cursor_row - table.scroll_offset.y


# ----------------------------------------------------------------------------
async def on_message(pilot, app, uid: int) -> None:
    """Let the app work until ``uid`` is highlighted and in the pane, the
    list drawn and nothing on its way."""
    await idle(pilot, app)
    await settle(
        pilot,
        lambda: (
            highlighted(app) == uid
            and app.screen.message.get("uid") == uid
            and not app.screen.reading
        ),
    )
    await pilot.wait_for_scheduled_animations()


# ----------------------------------------------------------------------------
async def on_fourth(pilot, app) -> MailScreen:
    """Mail, ``j`` pressed three times: on message 4, shown."""
    await settle(pilot, lambda: bool(uids(app)))
    await on_message(pilot, app, UIDS[0])
    await pilot.press("j", "j", "j")
    await on_message(pilot, app, UIDS[3])

    return app.screen


# ----------------------------------------------------------------------------
async def answered(pilot, app, scene, searches: int) -> None:
    """Let the app work until the list's ``searches``th answer is shown."""
    await settle(
        pilot,
        lambda: (
            sent(scene, "mail.search") == searches
            and not app.mail_screen().listing_doing
            and not app.mail_screen().unshown
        ),
    )
    await idle(pilot, app)


# ----------------------------------------------------------------------------
async def reload(pilot, app, scene) -> None:
    searches = sent(scene, "mail.search")
    await pilot.press("ctrl+r")
    await answered(pilot, app, scene, searches + 1)


# ----------------------------------------------------------------------------
async def held(pilot, scene, method: str) -> None:
    await settle(pilot, lambda: scene.seen().get("held") == method)


# ############################################################################
# Reading the list again
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_reload_stays_on_the_message(scene, size):
    """Check 1. Break: start every listing at its top."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)

        assert f"4 of {COUNT}" in screen_text(app)

        await reload(pilot, app, scene)
        await on_message(pilot, app, UIDS[3])

        assert f"4 of {COUNT}" in screen_text(app)
        assert shown(app, "Notice") == RELOADED

        # Until the next key.
        await pilot.press("j")
        await pilot.pause()

        assert RELOADED not in shown(app, "Notice")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("raw", [False, True], ids=["text", "source"])
async def test_a_reload_leaves_the_message_being_read_alone(scene, size, raw):
    """Checks 2 and 3, the hazard itself: ``Delete`` after a reload takes
    the message being read. Break: give the list the focus on every
    listing, or start at the top, or read the pane again."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        reader = mail.query_one(Reader)
        await pilot.press("tab")
        await settle(pilot, lambda: app.focused is reader)

        if raw:
            await pilot.press("u")
            await settle(pilot, lambda: mail.source is not None)

        await pilot.press("j", "j")
        await settle(pilot, lambda: reader.scroll_offset.y == 2)
        body = shown(app, "#body")
        views = sent(scene, "mail.view")

        assert ("Raw 5" if raw else "line 5") in body

        await reload(pilot, app, scene)
        # Longer than the highlight rests before its message is read.
        await pilot.pause(0.2)
        await idle(pilot, app)

        assert app.focused is reader
        assert reader.scroll_offset.y == 2
        assert shown(app, "#body") == body
        assert sent(scene, "mail.view") == views

        await pilot.press("delete")
        await settle(pilot, lambda: len(uids(app)) == COUNT - 1)

        assert scene.params("mail.delete.plan")[0]["uids"] == [UIDS[3]]


# ----------------------------------------------------------------------------
async def test_moving_while_the_reload_is_on_its_way_is_kept(scene, size):
    """Check 4. Break: take the place when the reload is asked."""
    folder_of(scene, hold="mail.search", hold_from=2)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await pilot.press("ctrl+r")
        await held(pilot, scene, "mail.search")
        await pilot.press("j", "j")
        scene.release()
        await answered(pilot, app, scene, 2)
        await on_message(pilot, app, UIDS[5])

        assert shown(app, "Notice") == RELOADED


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("moves", [3, 0], ids=["fourth", "first"])
async def test_new_mail_shows_above_the_message(scene, size, moves):
    """Check 5. Break: keep the row, not the message; or keep the first
    message on its line, which scrolls the new one out of sight."""
    folder_of(scene, arrives={"from": 2, "message": item(NEW)})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await settle(pilot, lambda: bool(uids(app)))
        await pilot.press(*["j"] * moves)
        await on_message(pilot, app, UIDS[moves])
        await reload(pilot, app, scene)
        await on_message(pilot, app, UIDS[moves])

        assert f"{moves + 2} of {COUNT + 1}" in screen_text(app)
        assert uids(app)[0] == NEW
        assert app.screen.query_one(DataTable).scroll_offset.y == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "gone", "lands"),
    [
        ("", UIDS[3:4], UIDS[4]),
        ("", UIDS[3:6], UIDS[6]),
        ("G", UIDS[-1:], UIDS[-2]),
        ("", UIDS, None),
    ],
    ids=["next", "next-left", "last", "none-left"],
)
async def test_the_message_gone_the_nearest_takes_its_place(
    scene, size, key, gone, lands
):
    """Check 6. Break: look above before below, or stay at the top."""
    folder_of(scene, gone=gone)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)

        if key:
            await pilot.press(key)
            await on_message(pilot, app, gone[0])

        await reload(pilot, app, scene)

        if lands is None:
            assert uids(app) == []

        else:
            await on_message(pilot, app, lands)

            assert f"Body of {lands}" in shown(app, "#body")

        # An empty list says for itself that the message is gone (#591).
        assert shown(app, "Notice") == (RELOADED if lands is None else GONE)


# ----------------------------------------------------------------------------
async def test_the_highlight_stays_on_its_line_of_the_screen(scene, size):
    """Rule 6, in a list scrolled partway, new mail above. Break: leave
    the scrolling to the table."""
    folder_of(scene, arrives={"from": 2, "message": item(NEW)})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await pilot.press(*["j"] * 14, "k", "k")
        await on_message(pilot, app, UIDS[15])
        line = screen_line(app)

        assert app.screen.query_one(DataTable).scroll_offset.y > 0

        await reload(pilot, app, scene)
        await on_message(pilot, app, UIDS[15])
        await settle(pilot, lambda: screen_line(app) == line)


# ----------------------------------------------------------------------------
async def test_a_folder_renumbered_starts_at_its_top(scene, size):
    """Rule 2: the old numbers may name other messages, so nothing is said
    to be kept. Break: match by UID alone."""
    folder_of(scene, renumbered=1800)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await reload(pilot, app, scene)
        await on_message(pilot, app, UIDS[0])

        assert RELOADED not in shown(app, "Notice")
        assert scene.params("mail.view")[-1]["uidvalidity"] == 1800


# ----------------------------------------------------------------------------
async def test_a_message_gone_from_an_emptied_list_gives_the_list_the_focus(
    scene, size
):
    """Rule 7's one exception. Break: never move the focus."""
    folder_of(scene, gone=UIDS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        await pilot.press("tab")
        await settle(pilot, lambda: app.focused is mail.query_one(Reader))
        await reload(pilot, app, scene)

        assert app.focused is mail.query_one(DataTable)


# ----------------------------------------------------------------------------
async def test_the_message_being_read_is_read_after_the_reload(
    scene, size, monkeypatch
):
    """Rule 15. Break: count the message as shown while it is on its
    way."""
    folder_of(scene, hold="mail.search", hold_from=2)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        # So the reload is asked before the message is.
        monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.5)
        await pilot.press("j", "ctrl+r")
        await held(pilot, scene, "mail.search")
        await pilot.pause(0.2)

        assert shown(app, "#body") == "Opening the message ..."
        assert UIDS[4] not in viewed(scene)

        scene.release()
        await answered(pilot, app, scene, 2)
        await on_message(pilot, app, UIDS[4])

        assert app.focused is mail.query_one(DataTable)


# ----------------------------------------------------------------------------
async def test_a_source_being_read_is_all_that_is_read_again(scene, size):
    """Rule 14: the message is shown, so only its raw source, stopped by
    the reload, is read after it. Break: forget the message with the
    source."""
    folder_of(scene, hold="mail.view", hold_with="raw")
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        message = mail.message
        await pilot.press("u")
        await held(pilot, scene, "mail.view")
        await reload(pilot, app, scene)
        await settle(pilot, lambda: "Raw 5" in shown(app, "#body"))
        # Longer than the highlight rests before its message is read.
        await pilot.pause(0.2)
        asked = [
            bool(params.get("raw"))
            for params in scene.params("mail.view")
            if params["uid"] == UIDS[3]
        ]

        assert asked == [False, True, True]
        assert mail.message is message
        assert shown(app, "Notice") == RELOADED


# ############################################################################
# A new listing
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_folder_chosen_starts_at_its_top(scene, size):
    """Check 7: another folder, then the same one again. Break: keep the
    place wherever the messages are the same."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        tree = mail.query_one(FolderTree)

        for searches, folder in ((2, "Archive"), (3, "Archive")):
            tree.focus()
            tree.point_at(folder)
            await pilot.press("enter")
            await answered(pilot, app, scene, searches)
            await on_message(pilot, app, UIDS[0])

            assert scene.params("mail.search")[-1] == {"folder": folder}
            assert app.focused is mail.query_one(DataTable)
            assert RELOADED not in shown(app, "Notice")

            await pilot.press("j", "j", "j")
            await on_message(pilot, app, UIDS[3])


# ----------------------------------------------------------------------------
async def test_a_new_search_starts_at_its_first_result(scene, size):
    """Check 8. Break: respect a move made in the list replaced."""
    folder_of(scene, hold="mail.search", hold_from=2)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await find(pilot, app, sender="github")
        await held(pilot, scene, "mail.search")
        await pilot.press("j", "j")
        scene.release()
        await answered(pilot, app, scene, 2)
        await on_message(pilot, app, UIDS[0])

        assert f"1 of {COUNT}" in screen_text(app)


# ----------------------------------------------------------------------------
async def test_searching_again_keeps_the_place_and_asking_anew_does_not(
    scene, size
):
    """Check 9. Break: tell a new search by its terms, not by what was
    done; or keep the place on leaving."""
    folder_of(scene, found=UIDS[1:9])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await find(pilot, app, sender="github")
        await answered(pilot, app, scene, 2)
        await on_message(pilot, app, UIDS[1])
        await pilot.press("j", "j")
        await on_message(pilot, app, UIDS[3])

        await pilot.press("n")
        await answered(pilot, app, scene, 3)
        await on_message(pilot, app, UIDS[3])

        assert "3 of 8" in screen_text(app)
        assert shown(app, "Notice") == RELOADED

        await find(pilot, app, sender="github")
        await answered(pilot, app, scene, 4)
        await on_message(pilot, app, UIDS[1])

        assert (
            scene.params("mail.search")[-1] == scene.params("mail.search")[-2]
        )
        assert RELOADED not in shown(app, "Notice")

        await pilot.press("j", "j")
        await on_message(pilot, app, UIDS[3])
        await pilot.press("escape")
        await answered(pilot, app, scene, 5)
        await on_message(pilot, app, UIDS[0])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["ctrl+r", "n"])
async def test_a_failed_search_tried_again_starts_at_the_top(scene, size, key):
    """Rule 1's last row: its results were never shown. Break: keep the
    place on every ``Ctrl+R`` and ``n``."""
    folder_of(
        scene,
        refuse="mail.search",
        refuse_from=2,
        refuse_until=2,
        refusal_message="the search failed",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await find(pilot, app, sender="github")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await idle(pilot, app)
        await pilot.press(key)
        await answered(pilot, app, scene, 3)
        await on_message(pilot, app, UIDS[0])

        assert app.screen.in_search
        assert RELOADED not in shown(app, "Notice")


# ############################################################################
# After a delete
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_delete_goes_to_the_next_without_reading_the_list(scene, size):
    """Check 10. Break: read the list again after every delete."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await pilot.press("delete")
        await settle(pilot, lambda: len(uids(app)) == COUNT - 1)
        await on_message(pilot, app, UIDS[4])

        assert sent(scene, "mail.search") == 1


# ----------------------------------------------------------------------------
async def test_all_listed_deleted_the_rest_start_at_the_top(scene, size):
    """Check 11. Break: keep the row the highlight had."""
    folder_of(scene, page=10)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await pilot.press("X")
        await reach(pilot, app, DeleteScopeScreen)
        await pilot.press("y")
        await settle(pilot, lambda: uids(app) == UIDS[10:20])
        await on_message(pilot, app, UIDS[10])

        assert "Moved" in shown(app, "Notice")
        assert RELOADED not in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_a_failed_delete_stays_on_the_message(scene, size):
    """Check 12. Break: start the TUI's own reads at the top."""
    folder_of(
        scene,
        refuse="mail.delete.plan",
        refusal_code="no_such_message",
        refusal_message="no such message",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await pilot.press("delete")
        await reach(pilot, app, ErrorScreen)
        await settle(pilot, lambda: sent(scene, "mail.search") == 2)
        await settle(pilot, lambda: not app.mail_screen().listing_doing)
        note = app.mail_screen().note_words
        await pilot.press("escape")
        await on_message(pilot, app, UIDS[3])

        assert "Couldn't delete it" in note


# ----------------------------------------------------------------------------
async def test_a_delete_stopped_partway_has_the_list_read_again(scene, size):
    """Rule 13: stopped once it had begun, and then failed. Break: read
    the list again only for a failure nobody stopped."""
    folder_of(
        scene,
        hold="mail.delete.execute",
        cancel_answer="result",
        refuse="mail.delete.execute",
        refusal_message="the connection was lost",
        gone=UIDS[7:8],
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_fourth(pilot, app)
        await pilot.press("delete")
        await held(pilot, scene, "mail.delete.execute")
        await pilot.press("escape")
        await answered(pilot, app, scene, 2)
        await on_message(pilot, app, UIDS[3])

        assert UIDS[7] not in uids(app)
        assert RELOADED not in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_the_tuis_own_reload_says_nothing(scene, size):
    """After a filter is applied, or a login: the place kept, no words.
    Break: say so after every reload."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)

        await app.applied(Screen())
        await answered(pilot, app, scene, 2)
        await on_message(pilot, app, UIDS[3])

        assert RELOADED not in shown(app, "Notice")

        mail.read_again()
        await answered(pilot, app, scene, 3)
        await on_message(pilot, app, UIDS[3])

        assert RELOADED not in shown(app, "Notice")


# ############################################################################
# The folder tree, and a reload that does not come
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_reload_leaves_the_tree_cursor(scene, size):
    """Check 13. Break: put the cursor on the open folder, as the folders
    are read or as the list is."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        tree = mail.query_one(FolderTree)
        tree.focus()
        tree.point_at("Archive")
        await pilot.pause()
        await reload(pilot, app, scene)
        await pilot.pause()

        assert app.focused is tree
        assert tree.cursor_node is not None
        assert tree.cursor_node.data == "Archive"
        assert highlighted(app) == UIDS[3]


# ----------------------------------------------------------------------------
async def test_the_tree_cursor_on_a_folder_gone_goes_to_the_open_one(scene):
    """Rule 8's condition. Break: leave the cursor whatever is there."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await on_fourth(pilot, app)
        tree = mail.query_one(FolderTree)
        tree.focus()
        tree.point_at("Archive")
        await pilot.pause()
        mail.show_folders(
            {
                **FOLDERS,
                "folders": [
                    each
                    for each in FOLDERS["folders"]
                    if each["name"] != "Archive"
                ],
            }
        )

        assert tree.cursor_node is not None
        assert tree.cursor_node.data == "INBOX.Lists"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("ending", ["refused", "stopped"])
async def test_a_reload_that_does_not_come_changes_nothing(
    scene, size, ending
):
    """Check 14; and the reload tried again still keeps the place. Break:
    clear the list as the reload is asked, or take a failed reload for a
    new search."""
    changes: dict = (
        {
            "refuse": "mail.search",
            "refuse_from": 2,
            "refuse_until": 2,
            "refusal_message": "the search failed",
        }
        if ending == "refused"
        else {"hold": "mail.search", "hold_from": 2}
    )
    folder_of(scene, gone=UIDS[:1], **changes)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        reader = mail.query_one(Reader)
        await pilot.press("tab", "j", "j")
        await settle(pilot, lambda: reader.scroll_offset.y == 2)
        views = sent(scene, "mail.view")
        await pilot.press("ctrl+r")

        if ending == "refused":
            await reach(pilot, app, ErrorScreen)

        else:
            await held(pilot, scene, "mail.search")
            await settle(pilot, lambda: mail.wait is not None)

        await pilot.press("escape")
        await on_message(pilot, app, UIDS[3])

        assert uids(app) == UIDS
        assert app.focused is reader
        assert reader.scroll_offset.y == 2
        assert sent(scene, "mail.view") == views
        assert RELOADED not in shown(app, "Notice")

        await reload(pilot, app, scene)
        await on_message(pilot, app, UIDS[3])

        assert uids(app) == UIDS[1:]
        assert shown(app, "Notice") == RELOADED


# ----------------------------------------------------------------------------
async def test_a_reload_stopped_goes_on_with_the_message(
    scene, size, monkeypatch
):
    """Rule 9 for a message still being read. Break: leave the pane
    saying it is opening."""
    folder_of(scene, hold="mail.search", hold_from=2)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        # So the reload is asked before the message is.
        monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.5)
        await pilot.press("j", "ctrl+r")
        await held(pilot, scene, "mail.search")
        await settle(pilot, lambda: mail.wait is not None)
        await pilot.press("escape")
        await on_message(pilot, app, UIDS[4])


# ############################################################################
# A key pressed just as a reload moves the highlight (#591, item 33)
# ############################################################################

# Each key held, its name as the tip row says it, and what it sends.
HELD = [
    ("delete", "Delete", "mail.delete.plan"),
    ("D", "D", "mail.delete.plan"),
    ("m", "m", ""),
    ("U", "U", "mail.mark.plan"),
    ("f", "f", "mail.mark.plan"),
]


# ----------------------------------------------------------------------------
def moved(name: str) -> str:
    return f"Not done: the highlight moved. Check, then press {name}."


# ----------------------------------------------------------------------------
def marking(scene, **changes) -> None:
    folder_of(scene, capabilities={**CAPABILITIES, "mark": True}, **changes)


# ----------------------------------------------------------------------------
async def moved_by_reload(pilot, app, scene, lands: int = UIDS[4]):
    """Mail, just reloaded, the highlight moved by that to ``lands``."""
    mail = await on_fourth(pilot, app)
    await reload(pilot, app, scene)
    await on_message(pilot, app, lands)

    return mail


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("renumbered", [False, True], ids=["gone", "renum"])
@pytest.mark.parametrize("pane", ["list", "message"])
@pytest.mark.parametrize(("key", "name", "method"), HELD)
async def test_a_key_just_after_the_highlight_moved_is_held_once(
    scene, size, key, name, method, pane, renumbered
):
    """Checks 1 and 2: the first press sends nothing, opens nothing, and
    names its key; the second works. Break: act on the message the reload
    left the highlight on."""
    # Going into the message must send no mark of its own.
    keep_settings(mark_read_after="never")
    marking(
        scene, **({"renumbered": 1800} if renumbered else {"gone": UIDS[3:4]})
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        lands = UIDS[0] if renumbered else UIDS[4]
        mail = await on_fourth(pilot, app)

        if pane == "message":
            mail.query_one(Reader).focus()
            await pilot.pause()

        await reload(pilot, app, scene)
        await on_message(pilot, app, lands)
        listed = uids(app)
        await pilot.press(key)
        await settle(pilot, lambda: shown(app, "Notice") == moved(name))
        # Answered after anything the key sent.
        await app.client.request("version")

        assert app.screen is mail
        assert mail.attention
        assert len(moved(name)) <= 58
        assert uids(app) == listed
        assert sent(scene, "mail.delete.plan") == 0
        assert sent(scene, "mail.mark.plan") == 0

        await pilot.press(key)

        if method:
            await settle(pilot, lambda: sent(scene, method) == 1)

            assert scene.params(method)[0]["uids"] == [lands]

        else:
            await settle(pilot, lambda: app.screen is not mail)


# ----------------------------------------------------------------------------
async def test_the_menu_is_held_as_its_key_is(scene):
    """Break: hold the key alone."""
    marking(scene, gone=UIDS[3:4])
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await moved_by_reload(pilot, app, scene)
        await pilot.press("alt+m")
        await reach(pilot, app, MenuScreen)
        entries = app.screen.entries()
        row = next(
            at for at, each in enumerate(entries) if each.keys == "Delete"
        )
        await pilot.press(*["down"] * row, "enter")
        await settle(pilot, lambda: shown(app, "Notice") == moved("Delete"))

        assert app.screen is mail
        assert sent(scene, "mail.delete.plan") == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("keys", [("down",), ("down", "up"), ("enter",)])
async def test_a_move_or_enter_ends_the_hold(scene, size, keys):
    """Check 3. Break: end it by the held key alone."""
    marking(scene, gone=UIDS[3:4])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await moved_by_reload(pilot, app, scene)

        for key in keys:
            await pilot.press(key)
            await pilot.pause()

        on = highlighted(app)
        await pilot.press("delete")
        await settle(pilot, lambda: sent(scene, "mail.delete.plan") == 1)

        assert scene.params("mail.delete.plan")[0]["uids"] == [on]


# ----------------------------------------------------------------------------
async def test_a_reload_and_a_wait_do_not_end_the_hold(scene, size):
    """Check 3. Break: hold for a time, or until the next reload."""
    marking(scene, gone=UIDS[3:4])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await moved_by_reload(pilot, app, scene)
        await reload(pilot, app, scene)
        await on_message(pilot, app, UIDS[4])
        await pilot.pause(0.5)
        await pilot.press("delete")
        await settle(pilot, lambda: shown(app, "Notice") == moved("Delete"))

        assert sent(scene, "mail.delete.plan") == 0


# ----------------------------------------------------------------------------
async def test_another_listing_ends_the_hold(scene, size):
    """Break: keep the hold when a search is opened."""
    marking(scene, gone=UIDS[3:4])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await moved_by_reload(pilot, app, scene)
        await find(pilot, app, "Lists", "x")
        await answered(pilot, app, scene, 3)
        await pilot.press("delete")
        await settle(pilot, lambda: sent(scene, "mail.delete.plan") == 1)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("arrives", [False, True], ids=["same", "new-mail"])
async def test_delete_works_at_once_where_the_highlight_stayed(
    scene, size, arrives
):
    """Check 4, and Delete twice in a row. Break: hold after every
    reload, or after a delete of the user's own."""
    marking(
        scene,
        **({"arrives": {"from": 2, "message": item(NEW)}} if arrives else {}),
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await moved_by_reload(pilot, app, scene, lands=UIDS[3])

        for number, uid in enumerate(UIDS[3:5], 1):
            await pilot.press("delete")
            await settle(
                pilot,
                lambda number=number: (
                    sent(scene, "mail.delete.execute") == number
                ),
            )
            await idle(pilot, app)

            assert scene.params("mail.delete.plan")[-1]["uids"] == [uid]


# ############################################################################
# What a reload leaves alone, and an empty folder with no tree (#591)
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_reload_leaves_a_closed_parent_closed(scene, size):
    """Item 34. Break: open the parents of the folder listed each time it
    is read."""
    folder_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_fourth(pilot, app)
        tree = mail.query_one(FolderTree)
        parent = tree.folders["INBOX.Lists"].parent

        assert parent in tree.open

        tree.set_open(parent, False)
        await reload(pilot, app, scene)

        assert parent not in tree.open
        assert tree.at_cursor() is tree.folders[parent]


# ----------------------------------------------------------------------------
async def test_an_empty_folder_with_no_tree_says_how_to_choose(scene, size):
    """Item 96. Break: send the user to a tree that is not there."""
    folder_of(scene, listing={**listing(), "messages": []})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        words = "Choose another folder in the tree."
        await settle(pilot, lambda: words in shown(app, "#empty-words"))
        await idle(pilot, app)
        await pilot.press("t")
        await settle(
            pilot,
            lambda: shown(app, "#empty-words") == HIDDEN,
        )
        await pilot.press("t")
        await settle(pilot, lambda: words in shown(app, "#empty-words"))
