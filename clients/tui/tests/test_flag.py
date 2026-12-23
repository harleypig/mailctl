"""``f`` flags a message and unflags it (#520), against the stub, which
works each mark out as the API does.

The checks are the design's, by number, each at both sizes it names. The
helpers are ``test_mark_read``'s, whose marks these share a queue with."""

import json
from typing import Any

import pytest
from conftest import CAPABILITIES, SIZE, keep_settings, opened, reach, settle
from mailctl_tui import screens
from mailctl_tui.app import PasswordScreen
from mailctl_tui.frame import KeyMapScreen, menu_entries
from mailctl_tui.screens import MailScreen, MessageList, Reader
from test_delete import sent, uids
from test_flow import error_popup, find, rows, search
from test_frame import listed
from test_mark_read import (
    MARKED_READ,
    MARKED_UNREAD,
    answered,
    mail_of,
    ready,
    says,
    state,
    tip,
)
from test_menus import closed, entries, open_menu, screen_text
from test_real_api import PASSWORD_KEYS, real_api
from test_reload import UIDS, highlighted, on_message, reload
from test_wording import provider_words, words_on

FIRST, SECOND, THIRD = UIDS[:3]

FLAGGED = "Flagged. f undoes."
UNFLAGGED = "Unflagged. f undoes."
REFUSED = "Couldn't flag it: mailctl refused. f tries again."
STALE = "Couldn't flag it: list out of date. Ctrl+R reloads."
LOST = "Couldn't flag it: couldn't connect to the mail server. f tries again."

REFUSE_MARKS: dict[str, Any] = {
    "refuse": "mail.mark.execute",
    "refusal_message": "the folder is read-only",
}

# A row's state, and whether it is bold.
U, UF, R, RF = ("u", True), ("uf", True), ("r", False), ("rf", False)


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
@pytest.fixture(params=[(80, 24), (60, 20)], ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
def flagged_of(scene, *flagged: int, **changes) -> None:
    """``mail_of``, those ``flagged`` so, in the list and when read."""
    mail_of(scene, **changes)
    document = json.loads(scene.path.read_text(encoding="utf-8"))

    for each in [
        *document["listing"]["messages"],
        *(view["message"] for view in document["messages"].values()),
    ]:
        if each["uid"] in flagged:
            each["flags"] = [*each["flags"], "\\Flagged"]

    scene.write(**document)


# ----------------------------------------------------------------------------
def marks(scene) -> list[tuple[int, str, bool]]:
    """Each mark planned: its UID, and what it sets or clears."""
    return [
        (*params["uids"], name, params[name])
        for params in scene.params("mail.mark.plan")
        for name in ("read", "flagged")
        if name in params
    ]


# ----------------------------------------------------------------------------
def pane(app) -> list[str]:
    """The message pane's lines as drawn, its scroll bar aside."""
    region = app.mail_screen().query_one(Reader).region

    return [
        line[region.x : region.right - 3].rstrip()
        for line in screen_text(app).splitlines()[region.y : region.bottom]
    ]


# ############################################################################
# Flagging
# ############################################################################


# ----------------------------------------------------------------------------
async def test_f_flags_and_f_again_unflags(scene, size):
    """Checks 1 and 2. One plan and one execute each way, pinned to the
    listing and saying nothing of read; only that row changes, and the
    list is not read again. Break: send ``read`` too, or always flag."""
    mail_of(scene, read=(FIRST,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        searches = sent(scene, "mail.search")

        for on, shown, words in (
            (True, RF, FLAGGED),
            (False, R, UNFLAGGED),
        ):
            await pilot.press("f")
            await says(pilot, app, words)
            await answered(pilot, app)

            assert scene.params("mail.mark.plan")[-1] == {
                "folder": "INBOX.Lists",
                "uids": [FIRST],
                "flagged": on,
                "uidvalidity": 1700,
            }
            assert state(app, FIRST) == shown
            assert state(app, SECOND) == U

        assert sent(scene, "mail.mark.plan") == 2
        assert sent(scene, "mail.mark.execute") == 2
        assert sent(scene, "mail.search") == searches
        assert highlighted(app) == FIRST


# ----------------------------------------------------------------------------
async def test_read_and_flagged_are_apart(scene, size):
    """Check 3, and rules 5 and 7: every state, bold where unread. Break:
    have either mark drop the other's flag, or draw a flagged row bold."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)

        assert state(app, FIRST) == U

        for key, words, shown in (
            ("f", FLAGGED, UF),
            ("U", MARKED_READ, RF),
            ("U", MARKED_UNREAD, UF),
            ("f", UNFLAGGED, U),
        ):
            await pilot.press(key)
            await says(pilot, app, words)

            assert state(app, FIRST) == shown

        assert marks(scene) == [
            (FIRST, "flagged", True),
            (FIRST, "read", True),
            (FIRST, "read", False),
            (FIRST, "flagged", False),
        ]


# ----------------------------------------------------------------------------
async def test_flagging_does_not_open_the_message(scene, size):
    """Check 4, and rule 4 in the pane too: the message that took a
    deleted one's place there is flagged and stays unread. Break: count
    ``f`` as opening the message."""
    mail_of(scene, read=(FIRST,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("j")
        await on_message(pilot, app, SECOND)
        await pilot.press("f")
        await says(pilot, app, FLAGGED)
        await answered(pilot, app)

        assert isinstance(app.focused, MessageList)
        assert marks(scene) == [(SECOND, "flagged", True)]

        await pilot.press("k")
        await on_message(pilot, app, FIRST)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.in_pane)
        await pilot.press("delete")
        await settle(pilot, lambda: FIRST not in uids(app))
        await on_message(pilot, app, SECOND)
        await pilot.press("f")
        await says(pilot, app, UNFLAGGED)
        await answered(pilot, app)

        assert app.focused is mail.query_one(Reader)
        assert state(app, SECOND) == U
        assert marks(scene)[1:] == [(SECOND, "flagged", False)]


# ----------------------------------------------------------------------------
async def test_the_flag_is_in_the_background_and_in_turn(scene):
    """Rule 3, and rule 9. While mailctl works on it the row stays as it
    was, no wait shows and no key is dimmed; keys pressed meanwhile are
    carried out in their order; and moving on cancels nothing, and has the
    tip row offer no undo. Break: let marks overtake each other, or draw
    the row at the key."""
    mail_of(scene, hold="mail.mark.execute")
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("f", "U", "f", "f")
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.mark.execute"
        )

        assert mail.wait is None
        assert not mail.busy
        assert state(app, FIRST) == U

        await pilot.press("j")
        await settle(pilot, lambda: highlighted(app) == SECOND)
        scene.release()
        await settle(pilot, lambda: sent(scene, "mail.mark.execute") == 4)
        await settle(pilot, lambda: state(app, FIRST) == RF)
        await on_message(pilot, app, SECOND)

        assert marks(scene) == [
            (FIRST, "flagged", True),
            (FIRST, "read", True),
            (FIRST, "flagged", False),
            (FIRST, "flagged", True),
        ]
        assert "$/cancelRequest" not in scene.seen()["methods"]
        assert mail.note_words == ""


# ----------------------------------------------------------------------------
async def test_the_countdown_carries_on(scene, size, monkeypatch):
    """Check 7. The tip row keeps counting, both marks are sent, and the
    row ends flagged and read. Break: end the countdown on ``f``."""
    monkeypatch.setattr(screens, "COUNT_EVERY", 0.6)
    keep_settings(mark_read_after=3)
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting == 2)
        timer = mail.count_timer
        await pilot.press("f")
        await settle(pilot, lambda: state(app, FIRST) == UF)

        assert mail.count_timer is timer
        assert tip(app).startswith("Marks read in")

        await says(pilot, app, MARKED_READ)

        assert state(app, FIRST) == RF
        assert marks(scene) == [
            (FIRST, "flagged", True),
            (FIRST, "read", True),
        ]


# ----------------------------------------------------------------------------
async def test_one_flagged_elsewhere_is_corrected_without_a_write(scene, size):
    """Check 8. The row decides which way, and the plan changes nothing,
    so it is dropped. Break: execute every plan."""
    mail_of(scene, read=(FIRST,), flagged_elsewhere=[FIRST])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)

        assert state(app, FIRST) == R

        await pilot.press("f")
        await says(pilot, app, FLAGGED)
        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)

        assert marks(scene) == [(FIRST, "flagged", True)]
        assert sent(scene, "mail.mark.execute") == 0
        assert state(app, FIRST) == RF


# ############################################################################
# What the list and the message show
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_columns_stay_put(scene, size):
    """Check 5. Date starts at the same place with no message flagged,
    with one, and once the list is laid out again. Break: make the column
    as wide as what it holds."""
    mail_of(scene)
    app = scene.app()

    def date_at() -> int:
        return next(
            line.index("Date")
            for line in screen_text(app).splitlines()
            if "Date" in line and "Subject" in line
        )

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        place = date_at()
        await pilot.press("f")
        await says(pilot, app, FLAGGED)

        assert date_at() == place
        assert any(
            line[:place].rstrip().endswith("uf")
            for line in screen_text(app).splitlines()
        )

        await reload(pilot, app, scene)
        await on_message(pilot, app, FIRST)

        assert state(app, FIRST) == UF
        assert date_at() == place


# ----------------------------------------------------------------------------
async def test_the_flagged_line_comes_and_goes(scene, size):
    """Check 6, at the top: the line under the headers is there with the
    flag, and only then. Break: leave the headers until the message is
    next read, or scroll at the top too."""
    mail_of(scene, read=(FIRST,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await pilot.press("enter")
        before = pane(app)

        assert not [line for line in before if "Flagged" in line]

        await pilot.press("f")
        await settle(
            pilot, lambda: " Flagged" in pane(app) and tip(app) == FLAGGED
        )

        assert pane(app)[0] == before[0]

        await pilot.press("f")
        await settle(pilot, lambda: pane(app) == before)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("keys", ["jjjjj", "G"], ids=["down five", "end"])
async def test_the_text_being_read_stays(scene, size, keys):
    """Check 6, scrolled down, and at the text's end, where the line that
    comes has yet to make room. Break: leave the scrolling as it was."""
    mail_of(scene, read=(FIRST,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        reader = mail.query_one(Reader)
        headers = mail.query_one("#headers")
        await pilot.press("enter", *keys)
        await pilot.wait_for_scheduled_animations()
        await settle(
            pilot, lambda: reader.scroll_offset.y == reader.scroll_target_y > 0
        )
        before, height = pane(app), headers.size.height

        for words, more in ((FLAGGED, 1), (UNFLAGGED, 0)):
            await pilot.press("f")
            await says(pilot, app, words)
            await settle(
                pilot, lambda n=more: headers.size.height - n == height
            )
            await settle(pilot, lambda: pane(app) == before)


# ----------------------------------------------------------------------------
async def test_the_raw_source_does_not_change(scene):
    """Rule 11. Flagged with the source showing, it stays as scrolled; the
    readable message has the line. Break: scroll whatever shows."""
    mail_of(scene, read=(FIRST,))
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("enter", "u")
        await settle(pilot, lambda: mail.source is not None)
        await pilot.press("j", "j")
        await pilot.wait_for_scheduled_animations()
        await settle(
            pilot, lambda: mail.query_one(Reader).scroll_offset.y == 2
        )
        before = pane(app)
        await pilot.press("f")
        await says(pilot, app, FLAGGED)
        await answered(pilot, app)

        assert pane(app) == before

        await pilot.press("u")
        await settle(pilot, lambda: " Flagged" in pane(app))


# ----------------------------------------------------------------------------
async def test_a_search_for_flagged_mail_keeps_the_message(scene, size):
    """Check 11. Unflagged, it stays listed and highlighted until the list
    is read again. Break: drop the row, or read the list."""
    found = UIDS[:5]
    flagged_of(scene, *found, find_flagged=True)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await find(pilot, app, sender="GitHub")
        await settle(pilot, lambda: uids(app) == found)
        await on_message(pilot, app, FIRST)
        await pilot.press("j")
        await on_message(pilot, app, SECOND)
        searches = sent(scene, "mail.search")
        await pilot.press("f")
        await says(pilot, app, UNFLAGGED)
        await answered(pilot, app)

        assert uids(app) == found
        assert state(app, SECOND) == U
        assert highlighted(app) == SECOND
        assert sent(scene, "mail.search") == searches

        await reload(pilot, app, scene)

        assert uids(app) == [FIRST, *found[2:]]


# ----------------------------------------------------------------------------
async def test_without_colour_the_four_states_differ(scene, size, monkeypatch):
    """Check 14. Break: leave the flag out of the column."""
    monkeypatch.setenv("NO_COLOR", "1")
    flagged_of(scene, SECOND, UIDS[3], read=(THIRD, UIDS[3]))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)

        assert [row[0] for row in rows(app)[:4]] == ["u", "uf", "r", "rf"]


# ############################################################################
# A flag that fails
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_refusal_does_not_stop_marking_read(scene, size):
    """Check 9, and rule 13. Break: treat a refused flag as a refused
    ``U``, or turn the row anyway."""
    mail_of(scene, refuse_until=1, **REFUSE_MARKS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await pilot.press("f")
        heading, words = await error_popup(pilot, app)

        assert heading == "Flag message"
        assert "the folder is read-only" in words[0]
        assert state(app, FIRST) == U

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert tip(app) == REFUSED
        assert REFUSED in screen_text(app)

        await pilot.press("j")
        await on_message(pilot, app, SECOND)
        await pilot.press("enter")
        await says(pilot, app, MARKED_READ)

        assert state(app, SECOND) == R


# ----------------------------------------------------------------------------
async def test_a_failed_unflag_says_unflag(scene):
    """Break: word every failure as one to flag."""
    flagged_of(scene, FIRST, **REFUSE_MARKS)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("f")
        heading, _words = await error_popup(pilot, app)

        assert heading == "Unflag message"
        assert mail.note_words == REFUSED.replace("flag", "unflag")
        assert state(app, FIRST) == UF
        assert "Flagged" in str(mail.query_one("#headers").render())


# ----------------------------------------------------------------------------
async def test_a_message_gone_says_the_list_is_out_of_date(scene, size):
    """Check 10. Break: word it as a refusal."""
    mail_of(scene, gone=[FIRST])
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await pilot.press("f")
        heading, words = await error_popup(pilot, app)

        assert heading == "Flag message"
        assert words[1] == "The list is out of date; Ctrl+R reloads it."

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert tip(app) == STALE
        assert STALE in screen_text(app)


# ----------------------------------------------------------------------------
async def test_a_lost_connection_says_so(scene, size):
    """The words for it, their reason begun where 60 columns cut them.
    Break: name ``U`` as the key that tries again."""
    mail_of(
        scene,
        refuse="mail.mark.plan",
        refusal_code="connection_failed",
        refusal_message="timed out",
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("f")
        heading, _words = await error_popup(pilot, app)

        assert heading == "Flag message"

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert mail.note_words == LOST
        assert (
            LOST if size[0] == 80 else "Couldn't flag it: couldn't connect"
        ) in screen_text(app)


# ############################################################################
# Where it is offered
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_tree_and_an_empty_list_say_why_not(scene, size):
    """Check 12, and the other dimmed case. Break: offer it there."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)

        if not mail.tree_shown:
            await pilot.press("t")
            await settle(pilot, lambda: mail.tree_shown)

        mail.query_one("#tree").focus()
        await pilot.press("f")
        await settle(pilot, lambda: tip(app).startswith("f Flagged: "))

        assert mail.note_words == (
            "f Flagged: it marks a message, not a folder; "
            "Tab goes to the list."
        )

        await answered(pilot, app)

        assert marks(scene) == []

    document = json.loads(scene.path.read_text(encoding="utf-8"))
    document["listing"]["messages"] = []
    scene.write(**document)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await settle(
            pilot,
            lambda: (
                app.folders
                and bool(app.mail_screen().listing)
                and not app.mail_screen().busy
            ),
        )
        await pilot.press("f")
        await says(
            pilot,
            app,
            "f Flagged: the list is empty; choose a folder first.",
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("offered", [True, False], ids=["mark", "withheld"])
async def test_only_a_provider_that_marks_offers_it(scene, size, offered):
    """Check 13, and that with ``mark`` it is in all three. Break: ask for
    no capability."""
    mail_of(scene, capabilities={**CAPABILITIES, "mark": offered})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await open_menu(pilot, app, "f10", "Message")

        assert any("Flagged" in line for line in entries(app)) is offered

        await pilot.press("escape")
        await closed(pilot, app)
        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)

        assert ("Flagged" in str(app.screen.lines())) is offered

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert (
            any("Flagged" in line for line in await listed(pilot, app))
            is offered
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        if not offered:
            await pilot.press("f")
            await answered(pilot, app)

            assert marks(scene) == []
            assert mail.note_words == mail.prompt_words == ""


# ----------------------------------------------------------------------------
async def test_the_menu_has_it_as_a_switch(scene, size):
    """Checks 15 and 16. By keys alone: the Message menu shows its every
    entry, "Flagged" under "Unread" with its state, and choosing it does
    what ``f`` does. No word is a provider's. Break: leave the switch's
    state out, or put it elsewhere in the menu."""
    mail_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await open_menu(pilot, app, "f10", "Message")
        lines, drawn = entries(app), screen_text(app)
        place = next(i for i, line in enumerate(lines) if "Flagged" in line)

        assert "Unread" in lines[place - 1]
        assert lines[place].split() == ["[", "]", "Flagged", "f"]

        for entry in menu_entries(app, mail, "Message"):
            assert entry.command.description in drawn

        await pilot.press(*["down"] * place, "enter")
        await closed(pilot, app)
        await says(pilot, app, FLAGGED)

        assert "Flagged" in words_on(app.screen)
        assert provider_words(words_on(app.screen)) == []

        await open_menu(pilot, app, "f10", "Message")

        assert entries(app)[place].split() == ["[x]", "Flagged", "f"]


# ############################################################################
# The real API
# ############################################################################


# ----------------------------------------------------------------------------
async def test_against_the_real_api(tmp_path):
    """``f`` flags the message on the server, leaving it unread, and
    unflags it. Break: misspell a parameter."""
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS)
        await pilot.press("enter")
        await search(pilot, app, folder="INBOX")
        await opened(pilot, app)

        for words, shown in ((FLAGGED, "uf"), (UNFLAGGED, "u")):
            await pilot.press("f")
            await says(pilot, app, words)

            assert [row[0] for row in rows(app)] == [shown]

    found = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))

    assert [
        (write[0], "\\Flagged" in str(write).replace("\\\\", "\\"))
        for write in found["imap_writes"]
    ] == [("add_flags", True), ("remove_flags", True)]
