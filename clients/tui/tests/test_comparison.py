"""In a filter form from a message, the values the user has not touched
follow the comparison (#689), against the stub.

The checks are the design's, by number; 10 is in ``test_real_api.py``."""

import copy
import json
from typing import Any

import pytest
from conftest import (
    LIKE,
    MESSAGE,
    pick,
    reach,
    settle,
)
from mailctl_tui.find import FindScreen
from mailctl_tui.matches import MatchRow, RadioChoice
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import AddScreen
from rich.cells import cell_len
from test_flow import error_popup, open_form, ready, shown
from test_form import EDITABLE, choose_header, open_edit
from test_menus import screen_text
from textual.widgets import Button, Input

ANYWHERE = [("List-Id", "repo.github.com"), ("X-Reason", "subscribed")]
WHOLE = {
    "list-id": "<repo.github.com>",
    "x-reason": "subscribed (whole)",
    "from": "GitHub <noreply@github.com>",
}
PATTERN = {"list-id": "*repo.github.com*", "x-reason": "sub*", "from": "*n*"}

CHANGED = "The values were changed to fit; check them."
CANT_SHOW = "A value can't be shown here; type one yourself."
STOPPED = "Stopped; nothing was changed."
BACK = (
    "The comparison is back as it was. To change it anyway, type the "
    "values yourself, then choose it again."
)
COULDNT = "Couldn't change the comparison"
LOST = {
    "code": "connection_failed",
    "message": "the mail server did not answer",
    "fields": {"login_sent": True},
}
REFUSED = {"code": "search_failed", "message": "the search failed"}

# The tip row's columns at 60x20, inside its padding.
ROW = 58


# ----------------------------------------------------------------------------
@pytest.fixture(params=[(80, 24), (60, 20)], ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
def from_message(scene, **changes) -> None:
    """A message whose two rows' headers it holds, and what the API gives
    for each under the other comparisons."""
    message = copy.deepcopy(MESSAGE)
    message["message"]["headers"].append(
        {"name": "X-Reason", "value": "subscribed"}
    )
    like = copy.deepcopy(LIKE)
    like["criteria"]["terms"][1]["header"] = "X-Reason"
    scene.flow(
        **{
            "message": message,
            "like": like,
            "like_values": {"is": WHOLE, "matches": PATTERN},
            **changes,
        }
    )


# ----------------------------------------------------------------------------
def refusing(scene, failure: dict) -> None:
    """Every ``mail.search`` from now on is refused."""
    document = json.loads(scene.path.read_text(encoding="utf-8"))
    scene.write(**document, failures={"mail.search": [failure]})


# ----------------------------------------------------------------------------
def rows(app) -> list[MatchRow]:
    return list(app.screen.query(MatchRow).results(MatchRow))


# ----------------------------------------------------------------------------
def values(app) -> list[tuple[str, str]]:
    return [(row.chosen()[1], row.text()) for row in rows(app)]


# ----------------------------------------------------------------------------
def compare(app) -> str:
    return app.screen.query_one("#compare", RadioChoice).value


# ----------------------------------------------------------------------------
def asked(scene) -> list[dict[str, Any]]:
    """The requests for values, the one that opened the form left out."""
    return [
        params
        for params in scene.params("mail.search")
        if "derive" in params.get("like", {})
    ]


# ----------------------------------------------------------------------------
def tip(app) -> str:
    return shown(app, "Notice")


# ----------------------------------------------------------------------------
async def choose(pilot, app, *keys: str) -> None:
    """Choose a comparison by its keys, from the one that is on."""
    app.screen.query_one("#compare", RadioChoice).focus()
    await pilot.press(*keys, "space")


# ----------------------------------------------------------------------------
async def fitted(pilot, app) -> None:
    form = app.screen
    await settle(pilot, lambda: not form.fitting and form.wait is None)


# ----------------------------------------------------------------------------
async def held(pilot, scene) -> None:
    await settle(pilot, lambda: scene.seen().get("held") == "mail.search")


# ############################################################################
# The values follow
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("keys", "word", "given"),
    [(("down",), "is", WHOLE), (("down", "down"), "matches", PATTERN)],
)
async def test_the_values_follow_the_comparison(
    scene, size, keys, word, given
):
    """Check 1. Break: leave the values, or work one out here."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)

        assert values(app) == ANYWHERE

        await choose(pilot, app, *keys)
        await settle(pilot, lambda: tip(app) == CHANGED)

        assert values(app) == [
            ("List-Id", given["list-id"]),
            ("X-Reason", given["x-reason"]),
        ]
        assert compare(app) == word
        assert CHANGED in screen_text(app)
        assert not app.screen.query_one("#add-save", Button).disabled
        assert app.screen.when.criteria()["compare"] == word

    assert asked(scene) == [
        {
            "folder": "INBOX.Lists",
            "like": {
                "uid": 41,
                "uidvalidity": 1700,
                "derive": "List-Id,X-Reason",
            },
            "build_filter": True,
            "filter": {
                "version": 1,
                "criteria": {"compare": word, "unread": True},
            },
        }
    ]


# ----------------------------------------------------------------------------
async def test_an_edited_row_is_kept(scene, size):
    """Check 2. Break: change every row, or name every header."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        rows(app)[0].query_one(".value", Input).value = "mine"
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CHANGED)

        assert values(app) == [
            ("List-Id", "mine"),
            ("X-Reason", WHOLE["x-reason"]),
        ]

    assert [each["like"]["derive"] for each in asked(scene)] == ["X-Reason"]


# ----------------------------------------------------------------------------
async def test_with_every_row_edited_nothing_is_sent(scene):
    """Check 3, with a body row and an empty one, which are the user's
    too. Break: ask whatever the rows hold."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await open_form(pilot, app)

        for row in rows(app):
            row.query_one(".value", Input).value = "mine"

        for _ in range(2):
            await pilot.press("ctrl+n")
            await pilot.pause()

        await settle(pilot, lambda: len(rows(app)) == 4)
        await choose_header(pilot, rows(app)[2], " body")
        rows(app)[2].query_one(".value", Input).value = "text"
        before = values(app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: compare(app) == "is")
        await fitted(pilot, app)

        assert values(app) == before
        assert not tip(app).startswith("The values")

    assert asked(scene) == []


# ----------------------------------------------------------------------------
async def test_a_value_typed_while_it_waits_is_kept(scene):
    """Break: judge the rows only as the request is sent."""
    from_message(scene, hold="mail.search", hold_with="filter")
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await held(pilot, scene)
        rows(app)[0].query_one(".value", Input).value = "mine"
        scene.release()
        await settle(pilot, lambda: tip(app) == CHANGED)

        assert values(app) == [
            ("List-Id", "mine"),
            ("X-Reason", WHOLE["x-reason"]),
        ]


# ----------------------------------------------------------------------------
async def test_back_to_anywhere_puts_the_first_values_back(scene, size):
    """Check 4. Break: ask again, or keep the whole values."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CHANGED)
        await pilot.press("up", "space")
        await settle(pilot, lambda: compare(app) == "contains")
        await fitted(pilot, app)

        assert values(app) == ANYWHERE

    assert len(asked(scene)) == 1


# ----------------------------------------------------------------------------
async def test_a_header_the_answer_lacks_keeps_its_value(scene):
    """Point 2. Break: empty a row the answer says nothing of."""
    from_message(scene, like_values={"is": {"x-reason": "all"}})
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CHANGED)

        assert values(app) == [ANYWHERE[0], ("X-Reason", "all")]


# ----------------------------------------------------------------------------
async def test_a_value_no_field_can_show_is_left_to_be_typed(scene):
    """The spaces of a value are kept as they are; one with a control
    character leaves its row empty, so it cannot be saved as it is.
    Break: put it in, or tidy the spaces."""
    whole = {"list-id": "two  spaces\xa0here", "x-reason": "bad\x1b[2J"}
    from_message(scene, like_values={"is": whole})
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CANT_SHOW)

        assert len(CANT_SHOW) <= ROW
        assert values(app) == [
            ("List-Id", whole["list-id"]),
            ("X-Reason", ""),
        ]
        assert shown(app, "#add-status") == "Needs a value for X-Reason."


# ############################################################################
# They cannot be fetched
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("failure", "why"),
    [(REFUSED, "mailctl refused."), (LOST, "no connection.")],
    ids=["refused", "lost"],
)
async def test_a_failure_puts_the_comparison_back(scene, size, failure, why):
    """Check 5. Break: keep the comparison chosen, or say nothing."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        refusing(scene, failure)
        await choose(pilot, app, "down")
        heading, lines = await error_popup(pilot, app)

        assert heading == "Change the comparison"
        assert lines[-1].endswith(BACK)

        await pilot.press("escape")
        await reach(pilot, app, AddScreen)

        assert compare(app) == "contains"
        assert values(app) == ANYWHERE
        assert not app.screen.query_one("#add-save", Button).disabled
        assert tip(app) == f"{COULDNT}: {why}"
        assert cell_len(tip(app)) <= ROW
        assert tip(app) in screen_text(app)

        # Space again tries again.
        scene.write(
            **{
                **json.loads(scene.path.read_text(encoding="utf-8")),
                "failures": {},
            }
        )
        await choose(pilot, app)
        await settle(pilot, lambda: tip(app) == CHANGED)

        assert compare(app) == "is"

    assert len(asked(scene)) == 2


# ----------------------------------------------------------------------------
async def test_a_failure_goes_back_to_the_one_before(scene):
    """From "the whole of it" to the pattern: back to the whole. Break:
    always go back to "appears anywhere in it"."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CHANGED)
        whole = values(app)
        refusing(scene, REFUSED)
        await pilot.press("down", "space")
        await error_popup(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, AddScreen)

        assert (compare(app), values(app)) == ("is", whole)


# ----------------------------------------------------------------------------
async def test_a_password_declined_puts_it_back(scene):
    """No key asks again here, so none is named. Break: say the usual
    words, which name Ctrl+R."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await open_form(pilot, app)
        refusing(scene, {"code": "password_declined", "message": "none"})
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app).startswith("No password"))

        assert compare(app) == "contains"
        assert tip(app) == (
            "No password given; the comparison is back as it was."
        )
        assert tip(app) in screen_text(app)


# ----------------------------------------------------------------------------
async def test_escape_puts_the_comparison_back(scene, size):
    """Checks 6 and 7, and the wait of point 3. Break: keep the
    comparison, open a popup, or let it be saved meanwhile."""
    from_message(scene, hold="mail.search", hold_with="filter")
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        form = app.screen
        await choose(pilot, app, "down")
        await held(pilot, scene)
        await settle(
            pilot,
            lambda: "Reading values from the message" in shown(app, "#status"),
        )

        assert compare(app) == "is"
        assert "Esc stops it" in screen_text(app)
        assert form.query_one("#add-save", Button).disabled

        await pilot.press("ctrl+s")
        await pilot.pause()

        assert tip(app).endswith("the values are still being read.")
        assert cell_len(tip(app)) <= ROW

        # Enter in a field saves too.
        form.query_one("#name", Input).focus()
        await pilot.press("enter")
        await pilot.pause()

        assert app.screen is form

        await pilot.press("escape")
        await settle(pilot, lambda: tip(app) == STOPPED)

        assert app.screen is form
        assert (compare(app), values(app)) == ("contains", ANYWHERE)
        assert not form.query_one("#add-save", Button).disabled

    assert scene.params("filter.add.plan") == []


# ----------------------------------------------------------------------------
async def test_going_back_while_it_waits_stops_the_request(scene):
    """The first comparison chosen again before the answer: the request
    is cancelled and nothing changes. Break: let its answer in."""
    from_message(scene, hold="mail.search", hold_with="filter")
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await held(pilot, scene)
        await pilot.press("up", "space")
        await settle(
            pilot, lambda: "$/cancelRequest" in scene.seen()["methods"]
        )
        await fitted(pilot, app)

        assert (compare(app), values(app)) == ("contains", ANYWHERE)
        assert not app.screen.query_one("#add-save", Button).disabled


# ############################################################################
# A header chosen from the list
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_header_chosen_later_gets_its_value(scene, size):
    """Check 8, and back to "appears anywhere in it". Break: put in the
    form's own value for the header."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CHANGED)
        await choose_header(pilot, rows(app)[1], "From")
        await settle(pilot, lambda: bool(rows(app)[1].text()))
        await fitted(pilot, app)

        assert values(app)[1] == ("From", WHOLE["from"])

        await choose(pilot, app, "up")
        await settle(pilot, lambda: compare(app) == "contains")
        await fitted(pilot, app)

        assert values(app) == [
            ANYWHERE[0],
            ("From", "GitHub <noreply@github.com>"),
        ]

    assert [each["like"]["derive"] for each in asked(scene)] == [
        "List-Id,X-Reason",
        "From",
    ]


# ----------------------------------------------------------------------------
async def test_a_header_whose_value_cannot_be_read_is_empty(scene, size):
    """Point 6. Break: put the header's text in, or change the
    comparison back."""
    from_message(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        await settle(pilot, lambda: tip(app) == CHANGED)
        refusing(scene, REFUSED)
        await choose_header(pilot, rows(app)[1], "From")
        heading, lines = await error_popup(pilot, app)

        assert heading == "Read the header's value"
        assert lines[-1] == (
            "The header is chosen, and its value is empty. Type the value "
            "yourself."
        )

        await pilot.press("escape")
        await reach(pilot, app, AddScreen)

        assert compare(app) == "is"
        assert values(app) == [
            ("List-Id", WHOLE["list-id"]),
            ("From", ""),
        ]
        assert shown(app, "#add-status") == "Needs a value for From."
        assert tip(app) == "Couldn't read its value: mailctl refused."


# ############################################################################
# Where the values are the user's
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_filter_being_edited_asks_nothing(scene):
    """Check 9. Break: ask for every form's values."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        before = values(app)
        sent = list(scene.seen()["methods"])
        await choose(pilot, app, "down")
        await settle(pilot, lambda: compare(app) == "is")
        await pilot.pause()

        assert values(app) == before
        assert not app.screen.query_one("#add-save", Button).disabled

    assert "mail.search" not in scene.seen()["methods"][len(sent) :]


# ----------------------------------------------------------------------------
async def test_find_mail_asks_nothing(scene):
    """Check 9, in Find mail. Break: as above."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await ready(pilot, app)
        await pilot.press("slash")
        await reach(pilot, app, FindScreen)
        before = values(app)
        sent = len(scene.params("mail.search"))
        pick(app.screen, "#compare", "is")
        await settle(pilot, lambda: compare(app) == "is")
        await pilot.pause()

        assert values(app) == before
        assert not isinstance(app.screen, ErrorScreen)

    assert len(scene.params("mail.search")) == sent


# ----------------------------------------------------------------------------
async def test_the_action_row_says_the_values_are_being_read(scene, size):
    """Item 149 of #591: Save is dimmed meanwhile, so a click on it says
    nothing. Break: leave the row at "Not saved yet."."""
    from_message(scene, hold="mail.search", hold_from=3)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        await choose(pilot, app, "down")
        words = "Reading values."
        await settle(pilot, lambda: shown(app, "#add-status") == words)

        assert words in screen_text(app)

        scene.release()
        await fitted(pilot, app)

        assert shown(app, "#add-status") == "Not saved yet."
