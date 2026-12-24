"""Opening a message marks it read, and ``U`` switches it back (#519),
against the stub, which works each mark out as the API does.

The checks are the design's, by number, each at both sizes it names. A
countdown's seconds pass as a test says, through ``by_hand``, since Textual
has no clock to fake; one test counts real ones. That nothing is sent is
checked once a later request has been answered, so a mark sent before it
has been seen."""

import json
import time
from typing import Any

import pytest
from conftest import (
    CAPABILITIES,
    SIZE,
    keep_settings,
    opened,
    reach,
    settle,
)
from mailctl_tui import prefs, screens
from mailctl_tui.app import PasswordScreen
from mailctl_tui.frame import KeyMapScreen, Notice
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import MailScreen, MessageList, Reader
from test_delete import idle, sent, uids
from test_flow import error_popup, find, rows, search
from test_follow import message
from test_menus import closed, entries, open_menu, screen_text
from test_real_api import PASSWORD_KEYS, real_api
from test_reload import UIDS, folder_of, highlighted, on_message
from textual import events
from textual.widgets import DataTable

FIRST, SECOND, THIRD = UIDS[:3]

# Each message a line long, so no size has anything to scroll.
SHORT = {str(uid): message(uid) for uid in UIDS}

for each in SHORT.values():
    each["message"]["headers"] = []

MARKED_READ = "Marked read. U undoes."
MARKED_UNREAD = "Marked unread. U undoes."
LEFT = "Left unread. U marks it read."
REFUSED = "Couldn't mark it read: mailctl refused. U tries again."
STALE = "Couldn't mark it read: list out of date. Ctrl+R reloads."
LOST = "Couldn't mark it read: no connection. U retries."

REFUSE_MARKS: dict[str, Any] = {
    "refuse": "mail.mark.execute",
    "refusal_message": "the folder is read-only",
}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
@pytest.fixture
def by_hand(monkeypatch) -> None:
    """A countdown's seconds pass only as the test calls ``mail.count()``,
    what its timer calls: a second that passed by itself could be over
    before a slow machine looked for it (#670 - the missed countdown).
    ``test_the_seconds_are_seconds`` has the timer make the calls."""
    monkeypatch.setattr(screens, "COUNT_EVERY", 3600)


# ----------------------------------------------------------------------------
@pytest.fixture(params=[(80, 24), (60, 20)], ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
def mail_of(scene, read: tuple[int, ...] = (), **changes) -> None:
    """A folder of long messages, unread but for those ``read``."""
    folder_of(
        scene, **{"capabilities": {**CAPABILITIES, "mark": True}, **changes}
    )

    if read:
        document = json.loads(scene.path.read_text(encoding="utf-8"))

        for each in document["listing"]["messages"]:
            if each["uid"] in read:
                each["flags"] = ["\\Seen"]

        scene.write(**document)


# ----------------------------------------------------------------------------
async def ready(pilot, app) -> MailScreen:
    """Mail, the first message highlighted and shown, the list focused."""
    await settle(pilot, lambda: bool(uids(app)))
    await on_message(pilot, app, FIRST)

    return app.mail_screen()


# ----------------------------------------------------------------------------
def tip(app) -> str:
    return str(app.mail_screen().query_one(Notice).render())


# ----------------------------------------------------------------------------
async def says(pilot, app, words: str) -> None:
    await settle(pilot, lambda: tip(app) == words)


# ----------------------------------------------------------------------------
def marks(scene) -> list[tuple[int, bool]]:
    """Each mark planned: its UID, and whether as read."""
    return [
        (*params["uids"], params["read"])
        for params in scene.params("mail.mark.plan")
    ]


# ----------------------------------------------------------------------------
async def answered(pilot, app) -> None:
    """Let what the app has begun reach the stub: a request sent now is
    answered after every one before it."""
    await pilot.pause()
    await app.client.request("version")
    await pilot.pause()


# ----------------------------------------------------------------------------
def state(app, uid: int) -> tuple[str, bool]:
    """A row's letter, and whether the whole of it is bold."""
    row = uids(app).index(uid)
    cells = app.mail_screen().query_one(DataTable).get_row_at(row)
    styles = {str(cell.style) for cell in cells}

    assert len(styles) == 1

    return cells[0].plain, styles == {"bold"}


UNREAD = ("u", True)
READ = ("r", False)


# ############################################################################
# Opening
# ############################################################################


# ----------------------------------------------------------------------------
async def test_looking_down_the_list_marks_nothing(scene, size):
    """Check 1. The list focused, each message is read into the pane and
    rested on, and none is marked. Break: open the message as its text
    shows, whatever has the focus."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)

        for uid in UIDS[1:6]:
            await pilot.press("j")
            await on_message(pilot, app, uid)
            await answered(pilot, app)

        assert marks(scene) == []
        assert {state(app, uid) for uid in UIDS[:6]} == {UNREAD}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("way", ["enter", "double_click", "tab", "click"])
async def test_opening_a_message_marks_it_read(scene, size, way):
    """Checks 2 and 3. Enter, a double click, Tab, or a click in the pane:
    one plan and one execute for that message, pinned to the listing; its
    row, and no other, turns ``r`` and plain. The list is not read again
    and keeps its place. Break: do not open on the focus coming in."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await pilot.press("j")
        await on_message(pilot, app, SECOND)
        searches = sent(scene, "mail.search")

        if way == "double_click":
            await pilot.double_click(MessageList, offset=(8, 2))

        elif way == "click":
            await pilot.click(Reader, offset=(4, 2))

        else:
            await pilot.press(way)

        await says(pilot, app, MARKED_READ)
        await answered(pilot, app)

        assert scene.params("mail.mark.plan") == [
            {
                "folder": "INBOX.Lists",
                "uids": [SECOND],
                "read": True,
                "uidvalidity": 1700,
            }
        ]
        assert sent(scene, "mail.mark.execute") == 1
        assert state(app, SECOND) == READ
        assert state(app, FIRST) == state(app, THIRD) == UNREAD
        assert highlighted(app) == SECOND
        assert sent(scene, "mail.search") == searches


# ----------------------------------------------------------------------------
async def test_a_message_already_read_is_not_marked(scene, size):
    """Check 4. Break: mark whatever is opened."""
    mail_of(scene, read=(FIRST,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.open_seen)
        await answered(pilot, app)

        assert marks(scene) == []
        assert state(app, FIRST) == READ


# ----------------------------------------------------------------------------
async def test_one_read_elsewhere_turns_read_without_a_write(scene):
    """Rule 8. The plan changes nothing, so it is dropped, not carried
    out, and the row turns ``r``. Break: execute every plan."""
    mail_of(scene, read_elsewhere=[FIRST])
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: state(app, FIRST) == READ)
        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)

        assert marks(scene) == [(FIRST, True)]
        assert sent(scene, "mail.mark.execute") == 0
        assert not isinstance(app.screen, ErrorScreen)


# ----------------------------------------------------------------------------
async def test_right_in_the_message_opens_the_next(scene, size):
    """Check 6. Right with the pane focused marks the next message, and
    only once its text shows; with the list focused it marks nothing.
    Break: open on Right wherever the focus is, or before the text."""
    mail_of(scene, read=(FIRST,), hold="mail.view", hold_from=2)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.in_pane)
        await pilot.press("right")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")
        await pilot.pause()

        assert not [w for w in mail.workers if w.group == "mark"]

        scene.release()
        await says(pilot, app, MARKED_READ)

        assert marks(scene) == [(SECOND, True)]

        await pilot.press("escape", "right")
        await on_message(pilot, app, THIRD)
        await answered(pilot, app)

        assert marks(scene) == [(SECOND, True)]


# ----------------------------------------------------------------------------
async def test_the_raw_source_counts_as_the_text(scene):
    """Rule 5. With the raw source chosen, the message is open once its
    source shows. Break: never open one shown as its source, or do so
    before the source has come."""
    mail_of(scene, hold="mail.view", hold_with="raw")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("u")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")
        await pilot.press("enter")
        await settle(pilot, lambda: mail.in_pane)

        assert not mail.open_seen

        scene.release()
        await says(pilot, app, MARKED_READ)

        assert marks(scene) == [(FIRST, True)]


# ############################################################################
# A message that comes into the pane by itself
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("act", ["j", "wheel", "click", "back"])
async def test_the_next_after_a_delete_is_opened_by_an_act(scene, size, act):
    """Check 11, and rule 3's other acts. The pane focused, the message
    that takes a deleted one's place is not marked until the user does
    something there, though its text is too short to scroll. Break: open
    whatever comes into a focused pane, or have no act open it."""
    mail_of(scene, read=(FIRST,), messages=SHORT)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.in_pane)
        await pilot.press("delete")
        await settle(pilot, lambda: FIRST not in uids(app))
        await on_message(pilot, app, SECOND)
        await answered(pilot, app)

        assert app.focused is mail.query_one(Reader)
        assert mail.query_one(Reader).max_scroll_y == 0
        assert marks(scene) == []

        if act == "wheel":
            await pilot._post_mouse_events(
                [events.MouseScrollDown], Reader, offset=(4, 2)
            )

        elif act == "click":
            await pilot.click(Reader, offset=(4, 2))

        elif act == "back":
            await pilot.press("escape", "enter")

        else:
            await pilot.press(act)

        await says(pilot, app, MARKED_READ)

        assert marks(scene) == [(SECOND, True)]


# ----------------------------------------------------------------------------
async def test_a_reload_opens_no_message(scene, size):
    """#646's check 15. The pane focused, a reload finds the message
    highlighted gone and an unread one takes its place: nothing is
    marked. Break: open whatever comes into a focused pane."""
    mail_of(scene, read=(FIRST,), gone=[FIRST])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.in_pane)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: FIRST not in uids(app))
        await on_message(pilot, app, SECOND)
        await answered(pilot, app)

        assert app.focused is mail.query_one(Reader)
        assert marks(scene) == []
        assert state(app, SECOND) == UNREAD


# ----------------------------------------------------------------------------
async def test_the_terminal_losing_the_focus_opens_nothing(scene, by_hand):
    """Going to another window and back is no act on the message that
    came into the pane by itself, and does not end a countdown. Break:
    take every focus the pane is given as the user's."""
    keep_settings(mark_read_after=3)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        timer = mail.count_timer
        app.app_focus = False
        await settle(pilot, lambda: mail.focused is None)
        app.app_focus = True
        await settle(pilot, lambda: mail.focused is not None)
        await pilot.pause()

        assert mail.count_timer is timer

        await pilot.press("delete")
        await settle(pilot, lambda: FIRST not in uids(app))
        await on_message(pilot, app, SECOND)
        app.app_focus = False
        await settle(pilot, lambda: mail.focused is None)
        app.app_focus = True
        await settle(pilot, lambda: mail.focused is not None)
        await pilot.pause()

        assert mail.open_key is None
        assert mail.counting == 0


# ############################################################################
# U
# ############################################################################


# ----------------------------------------------------------------------------
async def test_u_undoes_and_the_undo_holds(scene, size):
    """Check 5. ``U`` marks the message unread again, and opening it does
    not undo that until the highlight has been on another. Break: forget
    what ``U`` left unread, or never forget it."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await says(pilot, app, MARKED_READ)
        await pilot.press("U")
        await says(pilot, app, MARKED_UNREAD)

        assert state(app, FIRST) == UNREAD
        assert marks(scene) == [(FIRST, True), (FIRST, False)]

        await pilot.press("escape", "enter")
        await settle(pilot, lambda: mail.open_seen)
        await answered(pilot, app)

        assert len(marks(scene)) == 2

        await pilot.press("escape", "j")
        await on_message(pilot, app, SECOND)
        await pilot.press("k")
        await on_message(pilot, app, FIRST)
        await pilot.press("enter")
        await says(pilot, app, MARKED_READ)

        assert marks(scene)[2:] == [(FIRST, True)]


# ----------------------------------------------------------------------------
async def test_u_from_the_list_and_not_from_the_tree(scene):
    """Rule 10. ``U`` switches the message highlighted from the list, each
    press the other way though mailctl has yet to answer the last; the
    tree has no use for it. Break: send each without waiting its turn."""
    mail_of(scene, hold="mail.mark.execute")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("U", "U", "U")
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.mark.execute"
        )
        scene.release()
        await settle(pilot, lambda: sent(scene, "mail.mark.execute") == 3)
        await says(pilot, app, MARKED_READ)

        assert [read for _uid, read in marks(scene)] == [True, False, True]

        mail.query_one("#tree").focus()
        await pilot.press("U")
        await settle(pilot, lambda: "acts on a message" in tip(app))
        await answered(pilot, app)

        assert len(marks(scene)) == 3


# ----------------------------------------------------------------------------
async def test_the_menu_has_u_as_a_switch(scene, size):
    """The Message menu says whether the message is unread, and choosing
    the entry does what ``U`` does. Break: leave the switch's state out."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await open_menu(pilot, app, "f10", "Message")
        lines = entries(app)
        place = next(i for i, line in enumerate(lines) if "Unread" in line)

        assert "Every header" in lines[place - 1]
        assert lines[place].split() == ["[x]", "Unread", "U"]

        await pilot.press(*["down"] * place, "enter")
        await closed(pilot, app)
        await says(pilot, app, MARKED_READ)
        await open_menu(pilot, app, "f10", "Message")

        assert entries(app)[place].split() == ["[", "]", "Unread", "U"]


# ----------------------------------------------------------------------------
async def test_u_with_no_message_says_why(scene):
    """Dimmed with the list empty. Break: offer it all the same."""
    mail_of(scene)
    document = json.loads(scene.path.read_text(encoding="utf-8"))
    document["listing"]["messages"] = []
    scene.write(**document)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await settle(
            pilot, lambda: app.folders and bool(app.mail_screen().listing)
        )
        await idle(pilot, app)
        await pilot.press("U")
        await says(
            pilot,
            app,
            "U Unread: the list is empty; choose a folder first.",
        )


# ############################################################################
# The delay
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "used", "refused"),
    [
        (0, 0, False),
        (60, 60, False),
        ("never", "never", False),
        (61, 0, True),
        (-1, 0, True),
        (True, 0, True),
        ("soon", 0, True),
    ],
)
def test_the_setting(value, used, refused):
    """0 to 60, or "never"; anything else is said and the default used.
    Break: widen or narrow what is taken."""
    where = keep_settings(mark_read_after=value)
    found = prefs.load(where)

    assert found.mark_read_after == used
    assert type(found.mark_read_after) is type(used)
    assert ("mark_read_after" in found.note) is refused


# ----------------------------------------------------------------------------
async def test_the_countdown_shows_and_survives_scrolling(
    scene, size, by_hand
):
    """Check 7. The tip row counts down each second, ``j`` scrolls and
    leaves it counting, and the mark goes at its end; so it does on the
    next run. Break: say it as a note, which a key ends, or start again
    on a key."""
    keep_settings(mark_read_after=3)
    mail_of(scene)

    for _run in (1, 2):
        app = scene.app()

        async with app.run_test(size=size) as pilot:
            mail = await ready(pilot, app)
            await pilot.press("enter")

            for left in (3, 2, 1):
                await says(
                    pilot, app, f"Marks read in {left} s. U keeps it unread."
                )
                timer = mail.count_timer
                await pilot.press("j")

                assert mail.count_timer is timer
                assert tip(app).startswith("Marks read in")

                mail.count()

            assert mail.query_one(Reader).scroll_target_y > 0

            await says(pilot, app, MARKED_READ)

            assert sent(scene, "mail.mark.execute") == 1
            assert state(app, FIRST) == READ


# ----------------------------------------------------------------------------
async def test_the_seconds_are_seconds(scene):
    """The mark goes 2 seconds after the message opens with the setting at
    2. Break: change ``COUNT_EVERY``."""
    keep_settings(mark_read_after=2)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        # Before the countdown starts: a clock started once it is seen
        # running reads short where the machine is slow.
        began = time.monotonic()
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        await says(pilot, app, MARKED_READ)

        assert 1.8 < time.monotonic() - began < 4


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("way", ["escape", "right", "2"])
async def test_leaving_before_the_end_marks_nothing(
    scene, size, monkeypatch, way
):
    """Check 8. Escape, Right and another section each end the countdown;
    coming back starts it from the beginning. Break: leave the timer
    running, or go on from the second it was left at.

    The timer runs but only notes that it did, and the seconds pass by
    ``count``, so no wait is for a second that ends by itself (#670 - the
    missed countdown) and a timer left running is still seen."""
    ran: list[bool] = []
    count = MailScreen.count
    monkeypatch.setattr(MailScreen, "count", lambda _mail: ran.append(True))
    monkeypatch.setattr(screens, "COUNT_EVERY", 0.05)
    keep_settings(mark_read_after=3)
    mail_of(scene, read=(SECOND,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting == 3)
        await settle(pilot, lambda: bool(ran))
        count(mail)
        count(mail)

        assert mail.counting == 1

        await pilot.press(way)
        await settle(pilot, lambda: mail.count_timer is None)
        await answered(pilot, app)
        ran.clear()
        await pilot.pause(4 * screens.COUNT_EVERY)

        assert not ran
        assert marks(scene) == []
        assert "Marks read" not in tip(app)

        await pilot.press({"escape": "enter", "right": "left", "2": "1"}[way])
        await settle(pilot, lambda: mail.counting == 3)

        for _second in range(3):
            count(mail)

        await says(pilot, app, MARKED_READ)

        assert marks(scene) == [(FIRST, True)]


# ----------------------------------------------------------------------------
async def test_a_menu_does_not_stop_the_countdown(scene, by_hand):
    """Rule 6. Break: end the countdown as a screen opens over Mail."""
    keep_settings(mark_read_after=3)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        timer = mail.count_timer
        await open_menu(pilot, app, "f10", "Message")

        # A countdown ended has none, and ``count`` would mark all the same.
        assert mail.count_timer is timer

        for _second in range(3):
            mail.count()

        await settle(pilot, lambda: sent(scene, "mail.mark.execute") == 1)
        await pilot.press("escape")
        await closed(pilot, app)
        await settle(pilot, lambda: state(app, FIRST) == READ)

        assert marks(scene) == [(FIRST, True)]


# ----------------------------------------------------------------------------
async def test_a_reload_leaves_the_countdown_going(scene, by_hand):
    """#646's rule 17. A reload that keeps the message neither ends its
    countdown nor starts it again. Break: close the message as the list
    is read."""
    keep_settings(mark_read_after=3)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        timer = mail.count_timer
        searches = sent(scene, "mail.search")
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: sent(scene, "mail.search") > searches)
        await settle(pilot, lambda: not mail.listing_doing)

        assert mail.count_timer is timer

        for _second in range(3):
            mail.count()

        await settle(pilot, lambda: state(app, FIRST) == READ)

        assert marks(scene) == [(FIRST, True)]


# ----------------------------------------------------------------------------
async def test_the_countdown_shows_over_a_note(scene, size, by_hand):
    """A reload during the countdown says so only under it, so the message
    is never marked without warning, and the note does not turn up late at
    its end. Break: show the note first, as over any other prompt, or
    leave it there when the countdown stops."""
    keep_settings(mark_read_after=3)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: mail.note_words == "Reloaded.")

        assert tip(app) == "Marks read in 3 s. U keeps it unread."

        mail.count()

        assert tip(app) == "Marks read in 2 s. U keeps it unread."

        mail.stop_counting()

        assert "Reloaded" not in tip(app)


# ----------------------------------------------------------------------------
async def test_u_during_the_countdown_leaves_it_unread(scene, size, by_hand):
    """Check 9. Break: have ``U`` mark the message instead."""
    keep_settings(mark_read_after=3)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting > 0)
        await pilot.press("U")
        await says(pilot, app, LEFT)
        await pilot.press("escape", "enter")
        await settle(pilot, lambda: mail.open_seen)
        await answered(pilot, app)

        assert mail.count_timer is None
        assert marks(scene) == []


# ----------------------------------------------------------------------------
async def test_never_marks_nothing_but_by_u(scene, size):
    """Check 10. Break: read "never" as no delay."""
    keep_settings(mark_read_after="never")
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.open_seen)
        await answered(pilot, app)

        assert marks(scene) == []
        assert mail.note_words == mail.prompt_words == ""

        await pilot.press("U")
        await says(pilot, app, MARKED_READ)

        assert state(app, FIRST) == READ


# ############################################################################
# A mark that fails
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_refusal_is_said_once_and_u_says_it_whole(scene, size):
    """Check 12, and rule 15: refused, the folder's messages are no more
    marked by opening, until it is listed again. Break: go on after a
    refusal, open a popup for it, or never start again."""
    mail_of(scene, **REFUSE_MARKS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await says(pilot, app, REFUSED)

        assert app.screen is mail

        await pilot.press("right")
        await on_message(pilot, app, SECOND)
        await settle(pilot, lambda: mail.open_seen)
        await answered(pilot, app)

        assert app.screen is mail
        assert mail.note_words == ""
        assert marks(scene) == [(FIRST, True)]
        assert state(app, FIRST) == state(app, SECOND) == UNREAD

        await pilot.press("U")
        heading, words = await error_popup(pilot, app)

        assert heading == "Mark read"
        assert "the folder is read-only" in words[0]

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert mail.note_words == REFUSED

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: mail.note_words == "Reloaded.")
        await pilot.press("escape", "enter")
        await says(pilot, app, REFUSED)

        assert len(marks(scene)) == 3


# ----------------------------------------------------------------------------
async def test_a_failed_mark_unread_says_unread(scene):
    """Rule 16. Break: word every failure as one to mark read."""
    mail_of(scene, (FIRST,), **REFUSE_MARKS)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("U")
        heading, _words = await error_popup(pilot, app)

        assert heading == "Mark unread"
        assert mail.note_words == REFUSED.replace("it read", "it unread")
        assert state(app, FIRST) == READ


# ----------------------------------------------------------------------------
async def test_a_lost_connection_leaves_the_message_readable(scene, size):
    """Check 13. No popup, and the next message opened is tried again.
    Break: stop marking in the folder, or open the popup."""
    mail_of(
        scene,
        refuse="mail.mark.plan",
        refusal_code="connection_failed",
        refusal_message="timed out",
        refusal_fields={"login_sent": False},
        refuse_until=1,
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.note_words == LOST)

        assert app.screen is mail
        assert LOST in screen_text(app)
        assert state(app, FIRST) == UNREAD
        assert f"Body of {FIRST}" in str(mail.query_one("#body").render())

        await pilot.press("right")
        await says(pilot, app, MARKED_READ)

        assert marks(scene) == [(FIRST, True), (SECOND, True)]


# ----------------------------------------------------------------------------
async def test_a_message_gone_says_the_list_is_out_of_date(scene):
    """The words for a list out of date, by opening and by ``U``. Break:
    word it as a refusal, or stop marking in the folder."""
    mail_of(scene, gone=[FIRST])
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await says(pilot, app, STALE)

        assert app.screen is mail
        assert mail.marks_refused is None

        await pilot.press("U")
        heading, words = await error_popup(pilot, app)

        assert heading == "Mark read"
        assert words[1] == "The list is out of date; Ctrl+R reloads it."
        assert mail.note_words == STALE


# ----------------------------------------------------------------------------
async def test_where_the_provider_cannot_mark_nothing_offers_it(scene, size):
    """Check 14. Break: ask for no capability."""
    mail_of(scene, capabilities=CAPABILITIES)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.open_seen)
        await pilot.press("U")
        await answered(pilot, app)

        assert marks(scene) == []
        assert mail.note_words == mail.prompt_words == ""

        await open_menu(pilot, app, "f10", "Message")

        assert not [line for line in entries(app) if "Unread" in line]

        await pilot.press("escape")
        await closed(pilot, app)
        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)

        assert "Unread" not in str(app.screen.lines())


# ############################################################################
# What the list shows
# ############################################################################


# ----------------------------------------------------------------------------
async def test_without_colour_the_letter_tells_them_apart(
    scene, size, monkeypatch
):
    """Check 15. Break: leave the letter as it was once marked."""
    monkeypatch.setenv("NO_COLOR", "1")
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await pilot.press("enter")
        await says(pilot, app, MARKED_READ)

        assert [row[0] for row in rows(app)[:3]] == ["r", "u", "u"]


# ----------------------------------------------------------------------------
async def test_a_search_for_unread_mail_keeps_the_message(scene, size):
    """Check 16. The message read stays listed and highlighted, and the
    search is not run again. Break: drop the row, or read the list."""
    mail_of(scene, found=UIDS[:5])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await find(pilot, app, sender="GitHub")
        await settle(pilot, lambda: uids(app) == UIDS[:5])
        await on_message(pilot, app, FIRST)
        await pilot.press("j")
        await on_message(pilot, app, SECOND)
        searches = sent(scene, "mail.search")
        await pilot.press("enter")
        await says(pilot, app, MARKED_READ)
        await answered(pilot, app)

        assert uids(app) == UIDS[:5]
        assert state(app, SECOND) == READ
        assert highlighted(app) == SECOND
        assert sent(scene, "mail.search") == searches


# ----------------------------------------------------------------------------
async def test_the_mark_is_in_the_background(scene):
    """Rule 9. While mailctl works on a mark, no wait shows, no key is
    dimmed, and moving on does not cancel it; its row still turns, and
    the tip row does not offer to undo it from another message. Break:
    send it as the screen's own request."""
    mail_of(scene, hold="mail.mark.execute")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.mark.execute"
        )

        assert mail.wait is None
        assert not mail.busy
        assert state(app, FIRST) == UNREAD

        await pilot.press("escape", "j")
        await settle(pilot, lambda: highlighted(app) == SECOND)
        scene.release()
        await settle(pilot, lambda: state(app, FIRST) == READ)
        await on_message(pilot, app, SECOND)

        assert "$/cancelRequest" not in scene.seen()["methods"]
        assert mail.note_words == ""


# ############################################################################
# The real API
# ############################################################################


# ----------------------------------------------------------------------------
async def test_against_the_real_api(tmp_path):
    """Enter marks the message read on the server, and ``U`` marks it
    unread again. Break: misspell a parameter."""
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await search(pilot, app, folder="INBOX")
        await opened(pilot, app)
        await pilot.press("enter")
        await says(pilot, app, MARKED_READ)

        assert [row[0] for row in rows(app)] == ["r"]

        await pilot.press("U")
        await says(pilot, app, MARKED_UNREAD)

        assert [row[0] for row in rows(app)] == ["u"]

    found = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    writes = [write[0] for write in found["imap_writes"]]

    assert writes == ["add_flags", "remove_flags"]


# ----------------------------------------------------------------------------
async def test_a_tick_after_the_countdown_ended_marks_nothing(scene, by_hand):
    """Item 116 of #591: ``count`` called with no countdown on, as a tick
    already on its way calls it. Break: go on to mark the message."""
    keep_settings(mark_read_after=2)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("tab")
        await settle(pilot, lambda: mail.counting == 2)
        mail.stop_counting()
        mail.count()
        await answered(pilot, app)

        assert marks(scene) == []
