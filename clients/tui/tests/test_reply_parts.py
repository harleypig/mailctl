"""What replying rests on, one part at a time (#540 - reply)."""

from pathlib import Path
from typing import Any

import pytest
from conftest import SIZE, digest, reach, settle
from mailctl_tui.app import PasswordScreen
from mailctl_tui.client import ApiError, ApiGone
from mailctl_tui.reply import Outcome, Past, judge
from mailctl_tui.text import block, every_mark, one_line
from reply_support import (
    ANN,
    drawn,
    form_open,
    put,
    replying,
    review,
    start,
    title,
    write,
)
from test_flow import open_plan
from test_real_api import PASSWORD_KEYS, real_api
from whole_file import write_whole

UNSEEN = "\u061c\u200b\u200e\u200f\u2060\ufeff\u2028\u2029"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mark", UNSEEN)
def test_a_mark_that_does_not_show_is_escaped(mark):
    escaped = f"\\u{ord(mark):04x}"
    assert one_line(f"a{mark}b") in (f"a{escaped}b", "a b")
    assert mark not in one_line(f"a{mark}b")

    if mark in "\u2028\u2029":
        assert block(f"a{mark}b") == f"a{escaped}b"


# ----------------------------------------------------------------------------
def test_a_joiner_is_left_in_text_and_shown_in_an_address():
    family = "\U0001f468\u200d\U0001f469"
    assert one_line(family) == family
    assert block(family) == family
    assert "\\u200d" in every_mark(family)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answer", "handed_over", "outcome"),
    [
        ({"result": {}}, False, Outcome.SENT),
        (ApiError(1, "", {"sent": True}), False, Outcome.SENT_REST_UNKNOWN),
        (ApiError(1, "", {"sent": None}), True, Outcome.SENT_REST_UNKNOWN),
        (ApiGone("ended"), True, Outcome.SENT_REST_UNKNOWN),
        (ApiError(1, "", {"sent": False}), False, Outcome.NOT_SENT),
        (ApiError(-32603, "", {}), False, Outcome.NOT_SENT),
        (ApiError(1, "", {"sent": None}), False, Outcome.MAYBE),
        (ApiError(1, "", {"sent": 0}), False, Outcome.MAYBE),
        (ApiGone("ended"), False, Outcome.MAYBE),
    ],
)
def test_the_outcomes_in_their_order(answer, handed_over, outcome):
    """5.6, row by row."""
    assert judge(answer, handed_over) is outcome


# ----------------------------------------------------------------------------
def test_a_try_not_sent_clears_nothing_before_it():
    """5.8. Break: let any outcome replace what is remembered."""
    past = Past()
    past.note(Outcome.MAYBE, False, "09:00", [])
    past.note(Outcome.NOT_SENT, False, "09:05", [])
    assert past.unsent
    assert "09:00" in past.earlier()[0]
    past.note(Outcome.SENT, True, "09:10", [])
    assert past.earlier() == []
    assert not past.unsent
    past.note(Outcome.SENT, False, "09:15", [])
    assert "09:15" in past.earlier()[0]


# ----------------------------------------------------------------------------
async def test_no_execute_is_sent_twice_for_a_password(scene):
    """The plan is used up by the first, so a second would be refused for
    that, and its reason shown in place of the login's."""
    scene.flow(
        password_sha256=digest("right"), password_on=["filter.add.execute"]
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(pilot, lambda: not isinstance(app.screen, PasswordScreen))
        await settle(pilot, lambda: "refused the login" in drawn(app))

    assert scene.seen()["methods"].count("filter.add.execute") == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reply_to", "to", "asked"),
    [
        ("Reply-To: orders@shop.example\n", "user@example.com", "orders@"),
        ("", "user@example.com", "ann@"),
        (
            "Reply-To: bo@shop.example\n",
            "user@example.com, bo@shop.example",
            "bo@",
        ),
    ],
)
async def test_a_reply_through_the_real_api(tmp_path, reply_to, to, asked):
    """Checks 66 and 80."""
    app: Any = real_api(tmp_path)
    state = tmp_path / "state.json"
    import json

    held = json.loads(state.read_text(encoding="utf-8"))
    held["messages"] = {
        "1": "From: Ann <ann@shop.example>\n"
        f"To: {to}\n"
        "Cc: dee@shop.example\n"
        f"{reply_to}"
        "Subject: Quote\n"
        "Date: Wed, 17 Dec 2026 09:14:00 +0000\n"
        "Message-ID: <1@shop.example>\n\n"
        "Hello, 40 units?\n"
    }
    write_whole(state, held)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS, "enter")
        await settle(pilot, lambda: app.folders is not None)
        await form_open(pilot, app, "R")
        await put(pilot, app, "to", "cy@shop.example")
        await write(pilot, app, "Above the quote.")
        await review(pilot, app)
        await pilot.press("y")
        from reply_support import over

        assert title(await over(pilot, app)) == "Reply sent"

    message = json.loads(state.read_text(encoding="utf-8"))["smtp_sent"][0]
    text = json.dumps(message)
    everyone = {"cy@", asked, "dee@"} | ({"bo@"} if "bo@" in to else set())

    for each in everyone:
        assert f"{each}shop.example" in text

    assert text.count("Hello, 40 units?") == 1
    assert text.index("Above the quote.") < text.index("Hello, 40 units?")


# ----------------------------------------------------------------------------
async def test_the_senders_name_is_not_in_to(scene):
    """5.1: names are shown, never typed for the user."""
    replying(scene, start(to=[ANN]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert form.value("to") == "ann@shop.example"


# ----------------------------------------------------------------------------
def test_the_readme_lists_every_key_of_a_reply():
    """Check 81, and the key of a new message (#542). Break: take a row out
    of its tables."""
    readme = Path(__file__).parents[1] / "README.md"
    text = readme.read_text(encoding="utf-8")
    assert "sends no mail" not in " ".join(text.split())
    _, _, rest = text.partition("### The form of a new message or a reply")
    form, _, rest = rest.partition("### Checking a message or a reply")
    reviewed, _, _ = rest.partition("### Filters")
    mail = text.partition("### Mail\n")[2].partition("### ")[0]

    for place, keys in (
        (mail, ("c", "r", "R", "A")),
        (form, ("Ctrl+S", "Ctrl+E", "Tab", "Shift+Tab", "Enter", "Escape")),
        (reviewed, ("y", "Y", "Escape", "p", "f", "c", "Enter")),
    ):
        for key in keys:
            assert f"`{key}`" in place, key
