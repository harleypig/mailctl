"""The review of a reply, the send, what became of it, and quitting,
against the stub (#540 - reply). The numbers are the acceptance checks of
``clients/tui/design/reply.md``."""

import asyncio
import re
from typing import Any

import pytest
from conftest import SIZE, digest, reach, settle
from mailctl_tui import replysend, retry
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.checks import ConnectionCheck
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.frame import MenuScreen, menu_entries
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ReplyScreen
from mailctl_tui.replysend import QuitScreen, ReviewScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from reply_support import (
    ALIAS,
    ANN,
    BO,
    MAILBOX,
    OWN,
    choice,
    drawn,
    filled,
    form_open,
    over,
    people,
    put,
    question_up,
    read_it,
    replying,
    review,
    reviewed,
    rows,
    sent,
    start,
    title,
    value,
    words,
    write,
)
from textual import events

PLAN = "mail.reply.plan"
EXECUTE = "mail.reply.execute"
SECRET = "stub-Pa55-540"


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def short_rest(monkeypatch) -> None:
    """An outcome takes keys sooner; one test puts its second back."""
    monkeypatch.setattr(replysend, "OUTCOME_REST", 0.05)


# ----------------------------------------------------------------------------
def failed(code: str, message: str = "no, sorry", **changes) -> dict:
    """An execute's error, ``sent`` false unless given."""
    fields = changes.pop("fields", {})

    return {
        "error": {"message": message, "code": code, "fields": fields},
        "sent": False,
        **changes,
    }


MAYBE = failed("send_unconfirmed", sent=None)
NOT_SENT = failed("send_refused")
BROKEN = {"error": {"message": "broke"}, "code": -32603, "sent": None}


# ----------------------------------------------------------------------------
def part(name: str, done: str, state: bool | None, **changes) -> dict:
    """A result whose ``copy`` or ``answered`` went wrong: ``reason`` is
    then the error's code, as the API has it."""
    error = {
        "message": "that folder is full",
        "code": f"{name}_failed",
        "fields": {},
        **changes,
    }

    return {
        "result": {
            name: {done: state, "reason": error["code"], "error": error}
        }
    }


# ----------------------------------------------------------------------------
def type_fast(app, *keys: str) -> None:
    """Every key at once, none waiting for the one before it to be done."""
    for key in keys:
        app.post_message(events.Key(key, key if len(key) == 1 else None))


# ----------------------------------------------------------------------------
def executes(scene) -> int:
    return scene.seen()["methods"].count(EXECUTE)


# ----------------------------------------------------------------------------
async def held(pilot, app, scene, **changes) -> Any:
    """A send the stub holds."""
    await reviewed(pilot, app)
    await pilot.press("y")
    await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)

    return app.screen


# ----------------------------------------------------------------------------
async def try_again(pilot, app) -> Any:
    """From an outcome through the form to the review."""
    await pilot.press("escape")
    await reach(pilot, app, ReplyScreen)
    await review(pilot, app)

    return app.screen


# ############################################################################
# The review
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_review_shows_the_plan(scene):
    """Check 26."""
    replying(scene, reply_plan={"subject": "Re: from the plan"})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        shown = rows(screen, "review-rows")
        assert f"From     {OWN}" in shown
        assert 'To       ann@shop.example "Ann Buyer"' in shown
        assert "Cc       Nobody" in shown
        assert "Subject  Re: from the plan" in shown
        assert "Copy     Will be kept in INBOX.Sent" in shown
        assert "Answered The original will be marked answered" in shown
        body = rows(screen, "review-body")
        assert body.startswith("Hello\n\nOn Wed 17 Dec")
        assert "> Hello, 40 units?" in body


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("field", ["to", "cc"])
async def test_twelve_people_are_folded_and_all_listed(scene, field):
    """Check 27."""
    twelve = [f"person{number:02}@shop.example" for number in range(12)]
    replying(scene, reply_plan={field: people(*twelve)})
    app: Any = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await reviewed(pilot, app)
        assert "and 9 more" in drawn(app)
        assert "Subject" in drawn(app)
        shown = rows(screen, "review-rows")
        head, everyone = shown.split("Everyone in")
        assert [each in head for each in twelve] == [True] * 3 + [False] * 9
        assert all(each in everyone for each in twelve)


# ----------------------------------------------------------------------------
async def test_the_address_comes_before_the_name(scene):
    """Check 28."""
    trick = {"name": "boss@bank.example", "address": "x@evil.example"}
    replying(scene, start(to=[trick], author=[trick]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        both = 'x@evil.example "boss@bank.example"'
        assert both in rows(form, "reply-title")
        assert value(form, "to") == "x@evil.example"
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert both in rows(app.screen, "review-rows")


# ----------------------------------------------------------------------------
async def test_no_mark_reaches_the_terminal(scene):
    """Check 29."""
    marks = "\u202e\u200f\u200b\u061c\ufeff\x1b\u2028\n"
    family = "\U0001f468\u200d\U0001f469"
    replying(
        scene,
        start(
            to=[{"name": f"n{marks}n", "address": "ann@shop.example"}],
            subject=f"Re: {marks}{family}",
            unreadable=[f"u{marks}u\u200du"],
        ),
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        shown = drawn(app)
        assert not set(marks.strip("\n")) & set(shown)
        text = rows(screen, "review-rows")

        for escaped in ("\\u202e", "\\u200f", "\\u200b", "\\u061c", "\\ufeff"):
            assert text.count(escaped) >= 3

        subject = next(
            line for line in text.splitlines() if line.startswith("Subject")
        )
        assert "\\u200d" not in subject
        assert "u\\u200du" in text


ALL_BUT_THREE_AND_FOUR = {
    "only_to_self": True,
    "unreadable": ["b@d@d"],
    "unreadable_in": ["to"],
    "from": choice(ALIAS, documented="not_allowed", configured=False),
    "copy": {"folder": None, "reason": "no_sent_folder"},
    "left_out": people("bcc@example.com"),
}
THREE = {**ALL_BUT_THREE_AND_FOUR, "to": people("orders@elsewhere.example")}
FOUR = {**ALL_BUT_THREE_AND_FOUR, "reply_to_unreadable": True}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("plan", [THREE, FOUR])
async def test_every_caution_shows_and_y_still_sends(scene, plan):
    """Checks 30, 32 and 87."""
    replying(
        scene,
        start(
            others=[BO],
            others_left_out=people("bcc@example.com"),
            unreadable=["b@d@d"],
            reply_to_unreadable="reply_to_unreadable" in plan,
        ),
        reply_plan=plan,
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app, "R")
        shown = words(screen, "review-rows")

        for each in (
            "says it refuses",
            "Not ann@" if plan is THREE else "can't be read",
            "b@d@d",
            "bcc@example.com won't get",
        ):
            assert each in shown

        assert shown.count("! ") >= 6
        assert "Send anyway y" in " ".join(drawn(app).split())
        await pilot.press("y")
        await over(pilot, app)

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
async def test_an_alias_listed_has_no_mark(scene):
    """Checks 30, 87 and 90."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app, "A")
        shown = words(screen, "review-rows")
        assert "!" not in shown
        assert "Your host may refuse" in shown
        assert f"The recipient may still see {OWN}." in shown
        assert "https://host.example/aliases" in shown
        assert "Send reply" in drawn(app)

    unlisted = choice(ALIAS, header="Delivered-To", configured=False)
    replying(scene, start(from_choices=[unlisted, MAILBOX]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app, "A")
        shown = words(screen, "review-rows")
        assert shown.count("!") == 1
        order = ["(Delivered-To)", "looks like yours", "send_as"]
        places = [shown.index(each) for each in order]
        assert places == sorted(places)
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        app.screen.query_one("#from").value = OWN
        await pilot.pause()
        await review(pilot, app)
        shown = words(app.screen, "review-rows")
        assert "may still see" not in shown
        assert "may refuse" not in shown


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("size", "caution_rows", "from_rows"),
    [((80, 24), 3, 5), ((60, 20), 5, 8)],
)
async def test_an_alias_not_listed_takes_few_rows(
    scene, size, caution_rows, from_rows
):
    """The caution and how to be rid of it, and all that stands under
    From."""
    unlisted = choice(ALIAS, header="Delivered-To", configured=False)
    replying(scene, start(from_choices=[unlisted, MAILBOX]))
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await reviewed(pilot, app, "A")
        _, *under = rows(screen, "review-rows").splitlines()
        end = next(i for i, row in enumerate(under) if row.startswith("To "))
        del under[end:]
        assert len(under) <= from_rows
        host = next(i for i, x in enumerate(under) if "Your host" in x)
        assert host <= caution_rows
        caution = " ".join(" ".join(under[:host]).split())
        assert caution.endswith(
            "To stop this warning from the next start, add the address to "
            "the send_as setting in config.toml."
        )


# ----------------------------------------------------------------------------
async def test_the_tip_counts_the_marks_below(scene):
    """Check 31."""
    twelve = people(*(f"p{number}@shop.example" for number in range(12)))
    replying(
        scene,
        reply_plan={
            "cc": twelve,
            "copy": {"folder": None, "reason": "no_sent_folder"},
        },
    )
    app: Any = scene.app()

    async with app.run_test(size=(60, 16)) as pilot:
        screen = await reviewed(pilot, app)
        await settle(pilot, lambda: "1 to check" in screen.prompt_words)
        assert "1 further down" in screen.prompt_words
        screen.query_one("#review-pane").scroll_end(animate=False)
        await settle(pilot, lambda: "0 further down" in screen.prompt_words)


# ----------------------------------------------------------------------------
async def test_the_first_cautions_need_no_scrolling(scene):
    """Check 31, cautions 1, 2, 3 and 7 at 80x24."""
    replying(
        scene,
        start(
            from_choices=[
                choice(ALIAS, configured=False, header="Delivered-To"),
                MAILBOX,
            ]
        ),
        reply_plan={
            "only_to_self": True,
            "to": people("orders@elsewhere.example"),
        },
        sends=[[MAYBE]],
    )
    app: Any = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await sent(pilot, app, "A")
        screen = await try_again(pilot, app)
        shown = " ".join(drawn(app).split())
        text = words(screen, "review-rows")
        assert "may have been sent" in shown
        assert "it looks like yours" in shown
        places = [
            text.index(each)
            for each in ("may have been sent", "like yours", "Not ann@")
        ]
        assert places == sorted(places)


# ----------------------------------------------------------------------------
async def test_send_as_is_named_once(scene):
    """Check 89."""
    gone = people("sales.team.one@example.com", "sales.team.two@example.com")
    replying(
        scene,
        start(
            others=[BO],
            others_left_out=gone,
            from_choices=[choice(ALIAS, configured=False), MAILBOX],
        ),
    )
    app: Any = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        screen = await reviewed(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        app.screen.query_one("#to-all").value = True
        app.screen.query_one("#from").value = ALIAS
        await pilot.pause()
        await review(pilot, app)
        screen = app.screen
        shown = words(screen, "review-rows")
        assert shown.count("send_as") == 1

        for each in gone:
            assert each["address"] in shown

        assert "They won't get this reply" in shown
        assert "To stop these warnings from the next start, add the" in shown


# ----------------------------------------------------------------------------
async def test_leaving_the_review_sends_nothing(scene):
    """Check 33. Break: let Tab reach the send button."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        reached = set()

        for _ in range(4):
            await pilot.press("tab")
            reached.add(app.screen.focused.id)

        assert "do-back" in reached
        assert "do-send" not in reached

        # From each place Tab reaches.
        for tabs in range(len(reached)):
            await pilot.press(*["tab"] * tabs, "enter")
            await pilot.pause()

            if isinstance(app.screen, ReplyScreen):
                await review(pilot, app)

        for menu in ("Message", "Go", "View", "Help"):
            for entry in menu_entries(app, app.screen, menu):
                assert "Send" not in entry.command.description

        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        form: Any = app.screen
        assert form.written.startswith("Hello")
        await settle(pilot, lambda: "plan.discard" in scene.seen()["methods"])

    assert executes(scene) == 0


# ----------------------------------------------------------------------------
async def test_keys_posted_together(scene):
    """Check 34."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        await write(pilot, app, "Hello")
        type_fast(app, "ctrl+s", "y")
        await reach(pilot, app, ReviewScreen)
        await settle(pilot, lambda: app.screen.drawn)
        await pilot.pause(0.1)
        assert executes(scene) == 0
        type_fast(app, "y", "y")
        await over(pilot, app)

    assert executes(scene) == 1

    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        type_fast(app, "ctrl+q", "y")
        await question_up(pilot, app, QuitScreen)
        assert executes(scene) == 0
        await pilot.press("d")
        await settle(pilot, lambda: not app.is_running)

    assert executes(scene) == 0


# ############################################################################
# What became of it
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_reply_sent(scene):
    """Checks 36 and 64."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        assert title(screen) == "Reply sent"
        assert "Kept in INBOX.Sent" in words(screen, "review-rows")
        assert "!" not in words(screen, "review-rows")
        before = len(scene.seen()["methods"])
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: "Answered" in rows(app.screen, "headers"))
        assert app.screen.shown[2] == 41
        assert app.last_words == ""

    after = scene.seen()["methods"][before:]
    assert not {"mail.search", "mail.view"} & set(after)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "done", "state", "says"),
    [
        ("copy", "kept", False, "Not kept"),
        ("copy", "kept", None, "may or may not be in"),
        ("answered", "marked", False, "is not marked answered"),
        ("answered", "marked", None, "Answered Not known"),
    ],
)
async def test_sent_and_something_failed_after(scene, name, done, state, says):
    """Check 37."""
    replying(scene, sends=[["sent", part(name, done, state)]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        shown = words(screen, "review-rows")
        assert title(screen) == "Reply sent"
        assert says in shown
        assert shown.index("Do not send it again") < shown.index("full")
        await pilot.press("y", "Y", "p")
        await pilot.pause()
        assert app.screen is screen
        assert executes(scene) == 1
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        assert "don't send it again" in app.screen.note_words


# ----------------------------------------------------------------------------
async def test_a_reason_not_known_is_said_without_its_code(scene):
    """5.6: a planned reason has no mark, and an unknown one no code."""
    replying(
        scene,
        reply_plan={
            "copy": {"folder": None, "reason": "of_tomorrow"},
            "answered": {"reason": "of_tomorrow"},
        },
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        shown = words(screen, "review-rows")
        assert "of_tomorrow" not in shown
        assert "!" not in shown
        assert "only copy" in shown


# ----------------------------------------------------------------------------
async def test_the_outcome_takes_no_key_at_first(scene, monkeypatch):
    """Check 38."""
    monkeypatch.setattr(replysend, "OUTCOME_REST", 1.0)
    replying(scene, sends=[["hold", NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await held(pilot, app, scene)
        scene.release()
        await pilot.press("enter", "p")
        await settle(pilot, lambda: screen.state == ReviewScreen.OVER)
        await pilot.press("enter", "escape", "p", "f")
        assert app.screen is screen
        assert screen.fresh
        assert len(scene.params(PLAN)) == 1
        await over(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, ReplyScreen)


# ----------------------------------------------------------------------------
async def test_a_reply_not_sent(scene):
    """Checks 39 and 64."""
    replying(scene, sends=[[NOT_SENT], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        shown = words(screen, "review-rows")
        assert title(screen) == "Not sent"
        places = [
            shown.index(each)
            for each in ("Nothing went", "kept while", "no, sorry")
        ]
        assert places == sorted(places)
        assert "p opens the review; you send from there." in shown
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert app.screen.written.startswith("Hello")
        assert "not sent" in words(app.screen, "reply-earlier")
        await review(pilot, app)
        assert executes(scene) == 1
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Reply sent"


# ----------------------------------------------------------------------------
async def test_p_plans_again_and_sends_nothing(scene):
    """Check 39, ``p``."""
    replying(scene, sends=[[NOT_SENT], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        await pilot.press("p")
        await settle(
            pilot,
            lambda: screen.state == ReviewScreen.REVIEW and screen.drawn,
        )
        first, second = scene.params(PLAN)
        assert first == second
        assert executes(scene) == 1
        await pilot.press("y")
        await over(pilot, app)
        assert executes(scene) == 2


# ----------------------------------------------------------------------------
async def test_f_goes_to_the_address_refused(scene):
    """Check 40."""
    replying(scene, sends=[[failed("sender_refused")]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("f")
        await reach(pilot, app, ReplyScreen)
        await settle(pilot, lambda: app.screen.query_one("#from").expanded)

    refused = failed(
        "recipients_refused", fields={"recipients": ["cy@shop.example"]}
    )
    replying(scene, sends=[[refused]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        three = "bo@shop.example, cy@shop.example, dee@shop.example"
        await put(pilot, app, "cc", three)
        await write(pilot, app, "Hello")
        await review(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("f")
        await reach(pilot, app, ReplyScreen)
        await settle(pilot, lambda: app.screen.focused.id == "cc")
        assert "cy@shop.example" in words(app.screen, "cc-says")
        await put(pilot, app, "cc", "bo@shop.example, dee@shop.example")
        await review(pilot, app)
        assert scene.params(PLAN)[-1]["cc"] == [
            "bo@shop.example, dee@shop.example"
        ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["connection_failed", "tls_failed"])
async def test_the_check_is_offered_and_its_limit_said(scene, code):
    """Checks 41 and 76."""
    refused = failed(code, fields={"login_sent": False})
    replying(scene, sends=[[refused]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        said = words(screen, "review-rows")
        assert "does not try the server that sends" in said
        assert "sending can still fail" in said
        await pilot.press("c")
        await reach(pilot, app, ConnectionCheck)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is screen)
        assert title(screen) == "Not sent"

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
async def test_a_password_from_a_setting_refused(scene):
    """Check 41."""
    replying(scene, sends=[[failed("auth_failed")]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        shown = words(screen, "review-rows")

        for each in ("Correct the password", "quit", "prints your text"):
            assert each in shown

        assert "asks for the password again" not in shown

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("step", "expected"),
    [
        (MAYBE, "may have been sent"),
        (
            BROKEN,
            "may have been sent",
        ),
        (failed("of_tomorrow", sent="yes"), "may have been sent"),
        ({"error": {"message": "broke"}, "code": -32603}, "Not sent"),
        (
            {"error": {"message": "no plan", "code": "plan_unknown"}},
            "Not sent",
        ),
        (failed("message_changed", sent=True), "Reply sent"),
    ],
)
async def test_what_an_error_says_of_the_send(scene, step, expected):
    """Checks 42, 46 and 64."""
    replying(scene, sends=[[step]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        assert expected in title(screen)

        if expected == "Not sent":
            return

        before = len(scene.params(PLAN))
        await pilot.press("y", "Y", "p")
        await pilot.pause()
        assert app.screen is screen
        assert executes(scene) == 1
        assert len(scene.params(PLAN)) == before
        shown = words(screen, "review-rows")

        if expected == "Reply sent":
            assert "Do not send it again" in shown

            return

        assert "Ask the recipient" in shown
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert app.screen.written.startswith("Hello")


# ----------------------------------------------------------------------------
async def test_an_error_after_the_event_is_sent(scene):
    """Check 46."""
    replying(scene, sends=[["sent", MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        assert title(await sent(pilot, app)) == "Reply sent"


# ----------------------------------------------------------------------------
async def test_after_a_maybe_only_capital_y_sends(scene):
    """Checks 43, 44 and 85."""
    replying(scene, sends=[[MAYBE], [NOT_SENT], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        screen = await try_again(pilot, app)
        assert "! An earlier reply" in words(screen, "review-rows")
        assert "Send anyway Y" in " ".join(drawn(app).split())
        assert "Y sends" in screen.prompt_words
        await pilot.press("y")
        await pilot.pause()
        assert executes(scene) == 1
        assert "Y sends anyway" in screen.note_words
        await pilot.press("Y")
        await over(pilot, app)
        assert executes(scene) == 2
        assert title(app.screen) == "Not sent"
        shown = words(app.screen, "review-rows")
        assert "This try sent nothing" in shown
        assert "may have been sent" in shown
        assert "Nothing went to anybody" not in shown

        await pilot.press("p")
        await settle(
            pilot,
            lambda: screen.state == ReviewScreen.REVIEW and screen.drawn,
        )
        await pilot.press("y")
        await pilot.pause()
        assert executes(scene) == 2

        # Left, and opened again.
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, MailScreen)
        form = await form_open(pilot, app)
        assert "may have been sent" in words(form, "reply-earlier")
        await write(pilot, app, "Hello")
        await review(pilot, app)
        await pilot.press("Y")
        await over(pilot, app)
        assert title(app.screen) == "Reply sent"
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        form = await form_open(pilot, app)
        assert words(form, "reply-earlier") == ""


# ----------------------------------------------------------------------------
async def test_what_is_remembered_is_of_that_message_alone(scene):
    """Check 44, another message or folder numbering."""
    replying(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        assert list(app.replies) == [("INBOX.Lists", 1700, 41)]


# ----------------------------------------------------------------------------
async def test_a_reply_sent_and_not_marked_is_remembered(scene):
    """Checks 45 and 86."""
    replying(
        scene,
        sends=[["sent", part("answered", "marked", None)], [NOT_SENT]],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        form = await form_open(pilot, app)
        assert "! A reply was already sent, at" in words(form, "reply-earlier")
        await write(pilot, app, "Again")
        await review(pilot, app)
        await pilot.press("y")
        screen = await over(pilot, app)
        assert executes(scene) == 2
        assert "already sent, at" in words(screen, "review-rows")
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert "already sent, at" in words(app.screen, "reply-earlier")


# ############################################################################
# While it is sent
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answered", ["cancelled", "result"])
async def test_escape_tries_to_stop(scene, answered):
    """Check 47, before the event."""
    replying(scene, sends=[["hold", "sent"]], hold_deaf=answered == "result")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await held(pilot, app, scene)
        assert title(screen) == "Sending"
        assert "Esc tries to stop" in screen.prompt_words
        assert "Try to stop" in [
            entry.command.description
            for entry in menu_entries(app, screen, "Message")
        ]
        button = screen.query_one("#do-try_to_stop")
        assert not button.rich_style.dim
        type_fast(app, "escape", "escape")
        await settle(
            pilot, lambda: "$/cancelRequest" in scene.seen()["methods"]
        )

        if answered == "result":
            assert button.rich_style.dim
            assert "Trying to stop" in words(screen, "review-rows")
            assert "ot sent" not in title(screen)
            scene.release()
            await over(pilot, app)
            assert "sent before it could be stopped" in words(
                screen, "review-rows"
            )

        else:
            await over(pilot, app)
            assert title(screen) == "Not sent"
            assert "You stopped it" in words(screen, "review-rows")

    assert scene.seen()["methods"].count("$/cancelRequest") == 1


# ----------------------------------------------------------------------------
async def test_what_has_gone_is_not_stopped(scene, monkeypatch):
    """Checks 47, after the event, and 48."""
    now = [1000.0]
    monkeypatch.setattr(replysend, "clock", lambda: now[0])
    replying(scene, sends=[["sent", "hold"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await held(pilot, app, scene)
        await settle(pilot, lambda: title(screen) == "Reply sent")
        await pilot.press("escape")
        await pilot.pause()
        assert "the reply was sent" in screen.note_words
        assert "$/cancelRequest" not in scene.seen()["methods"]
        now[0] += 7
        await settle(pilot, lambda: "7 s" in words(screen, "review-rows"))
        assert "normal" not in words(screen, "review-rows")
        now[0] += 60
        await settle(pilot, lambda: "67 s" in words(screen, "review-rows"))
        shown = words(screen, "review-rows")
        assert "normal" in shown
        assert "wait" in shown
        scene.release()
        await over(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_password_asked_for_before_it_goes(scene, monkeypatch):
    """Checks 49 and 76."""
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(retry, "sleep", sleep, raising=False)
    replying(
        scene,
        sends=[["prompt", "sent"]],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        assert "not sent yet" in words(app.screen, "stands")
        assert "sends it" not in " ".join(drawn(app).split())
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        assert title(screen) == "Not sent"
        assert "asks for the password again" in words(screen, "review-rows")

        await pilot.press("p")
        await settle(
            pilot,
            lambda: screen.state == ReviewScreen.REVIEW and screen.drawn,
        )
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        assert executes(scene) == 2
        shown = words(screen, "review-rows")
        assert "refused the login" in shown
        assert "no plan" not in shown
        before = len(scene.params(PLAN))
        await pilot.press("p")
        await settle(pilot, lambda: len(scene.params(PLAN)) == before + 1)

    assert executes(scene) == 2
    assert not slept


# ----------------------------------------------------------------------------
async def test_the_password_asked_for_after_it_has_gone(scene):
    """Check 49, and check 52's typed password."""
    replying(
        scene,
        sends=[["sent", "prompt"]],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        assert "Reply sent" in words(app.screen, "stands")
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        assert title(screen) == "Reply sent"
        assert "!" in words(screen, "review-rows")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("met", ["auth_failed", "connection_failed"])
@pytest.mark.parametrize(
    ("name", "done"), [("copy", "kept"), ("answered", "marked")]
)
async def test_a_login_refused_inside_a_result_stops_the_reads(
    scene, name, done, met
):
    """Check 52."""
    step = part(name, done, False, fields={"met": met, "login_sent": True})
    replying(scene, sends=[["sent", step]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        assert title(await sent(pilot, app)) == "Reply sent"
        assert not app.retries.may_send(retry.MAIL)
        before = scene.seen()["methods"]
        app.refresh_due = True
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.2)
        assert scene.seen()["methods"] == before


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["copy", "answered"])
async def test_a_password_refused_after_the_send_is_said_at_the_next_prompt(
    scene, name
):
    """Break: look for a refused login in the send's own error alone."""
    other, done = {
        "copy": ("answered", "marked"),
        "answered": ("copy", "kept"),
    }[name]
    well = {"result": {other: {done: True, "reason": None, "error": None}}}
    replying(
        scene,
        sends=[["sent", "prompt", well]],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        assert title(await over(pilot, app)) == "Reply sent"
        assert app.login_refused == "the server refused the login"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("steps", "says"),
    [
        (["die"], "may have been sent"),
        (["sent", "die"], "Reply sent"),
        (["sent_elsewhere", "die"], "may have been sent"),
    ],
)
async def test_mailctl_ending_during_a_send(scene, steps, says):
    """Checks 50 and 77."""
    replying(scene, sends=[steps])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, StoppedScreen)
        stands = words(app.screen, "stands")
        assert says in stands
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        assert says in title(screen)

        if says != "Reply sent":
            await pilot.press("escape")
            await reach(pilot, app, ReplyScreen)
            assert app.screen.written.startswith("Hello")


# ----------------------------------------------------------------------------
async def test_mailctl_ending_with_the_form_up(scene):
    """Check 51."""
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await put(pilot, app, "to", "cy@shop.example")
        await put(pilot, app, "cc", "dee@shop.example")
        form.query_one("#from").value = ALIAS
        await write(pilot, app, "Hello")
        before = form.written
        app.client._process.kill()
        await reach(pilot, app, StoppedScreen)
        assert "kept" in words(app.screen, "stands")
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is form)
        assert form.written == before
        assert value(form, "to") == "cy@shop.example"
        assert value(form, "cc") == "dee@shop.example"
        assert form.sender == ALIAS
        await settle(pilot, lambda: app.started)
        await review(pilot, app)
        app.client._process.kill()
        await reach(pilot, app, StoppedScreen)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is form)
        await settle(pilot, lambda: app.started)
        await pilot.press("y")
        await pilot.pause()

    assert executes(scene) == 0


# ----------------------------------------------------------------------------
async def test_the_send_goes_on_in_another_section(scene):
    """Checks 60 and 78."""
    replying(scene, sends=[["hold", "sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await held(pilot, app, scene)
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        assert "$/cancelRequest" not in scene.seen()["methods"]
        scene.release()
        await settle(pilot, lambda: app.message.startswith("Reply sent"))
        assert "Mail has the rest" in app.message
        await app.run_action("section('mail')")
        await settle(pilot, lambda: app.screen is screen)
        assert title(await over(pilot, app)) == "Reply sent"


# ############################################################################
# Quitting
# ############################################################################


# ----------------------------------------------------------------------------
async def test_quitting_asks_wherever_text_would_be_lost(scene):
    """Check 56."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await write(pilot, app, "Hello")

        async def asked(key: str, back) -> None:
            await pilot.press(key)
            await question_up(pilot, app, QuitScreen)
            await pilot.press(*["ctrl+q"] * 5, *["ctrl+c"] * 5, *"qqqqq")
            assert isinstance(app.screen, QuitScreen)
            await pilot.press("n")
            await settle(pilot, lambda: app.screen is back)

        await asked("ctrl+q", form)
        form.query_one("#to-all").focus()
        await pilot.pause()
        await asked("q", form)
        await review(pilot, app)
        await asked("ctrl+c", app.screen)
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        await asked("q", app.screen)
        app.client._process.kill()
        await reach(pilot, app, StoppedScreen)
        await asked("q", app.screen)
        await pilot.press("q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await settle(pilot, lambda: not app.is_running)

    # Nothing could be saved once mailctl had stopped (#544).
    assert app.last_words.startswith(
        "Your reply was not saved as a draft.\n\nHello\n"
    )


# ----------------------------------------------------------------------------
async def test_quitting_with_nothing_changed_asks_nothing(scene):
    """Check 56."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        await pilot.press("ctrl+q")
        await settle(pilot, lambda: not app.is_running)


# ----------------------------------------------------------------------------
async def test_the_question_closes_once_it_is_known(scene):
    """Check 58."""
    replying(scene, sends=[["hold", "sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await held(pilot, app, scene)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("ctrl+q", "enter", "ctrl+q")
        await question_up(pilot, app, QuitScreen)
        scene.release()
        await settle(pilot, lambda: app.screen is screen)
        assert title(await over(pilot, app)) == "Reply sent"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("steps", "says", "text"),
    [
        # Deaf to the cancel and to the input's end, so quitting ends it.
        (["hold"], "Your reply may have been sent.", True),
        (["sent", "hold"], "Your reply was sent.", True),
    ],
)
async def test_quitting_during_a_send(scene, monkeypatch, steps, says, text):
    """Checks 58 and 79."""
    from mailctl_tui import client

    monkeypatch.setattr(client, "CLOSE_WRITE", 0.2)
    replying(scene, sends=[steps], hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held(pilot, app, scene)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("y")
        await settle(pilot, lambda: not app.is_running, tries=400)

    assert app.last_words.startswith(says)
    assert ("Hello" in app.last_words) is text


# ----------------------------------------------------------------------------
async def test_an_event_as_it_closes_counts(scene):
    """Check 79: the stub goes on once the TUI is closing."""
    replying(scene, sends=[["hold", "sent"]], hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held(pilot, app, scene)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        type_fast(app, "y")
        await asyncio.sleep(0.3)
        scene.release()
        await settle(pilot, lambda: not app.is_running, tries=400)

    assert app.last_words.startswith("Your reply was sent.")
    assert "Hello" not in app.last_words


NO_COPY = part("copy", "kept", False)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("from_form", [False, True])
@pytest.mark.parametrize(
    ("step", "line"),
    [
        (NOT_SENT, "Your reply was not sent."),
        (MAYBE, "Your reply may have been sent."),
        (NO_COPY, "Your reply was sent."),
    ],
)
async def test_what_quitting_prints(scene, step, line, from_form):
    """Check 59."""
    if step is NO_COPY and from_form:
        pytest.skip("a reply sent has no way back to the form")

    replying(scene, sends=[[step]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app, text="Hel\x1blo")

        if from_form:
            await pilot.press("escape")
            await reach(pilot, app, ReplyScreen)

        await pilot.press("ctrl+q")

        if step is not NO_COPY:
            await question_up(pilot, app, QuitScreen)
            assert "prints its text" in words(app.screen, "quit-risks")
            await pilot.press("d")

        await settle(pilot, lambda: not app.is_running)
        assert screen is not None

    assert app.last_words.startswith(line)
    assert "Hel\\x1blo" in app.last_words
    assert "> Hello, 40 units?" in app.last_words


# ----------------------------------------------------------------------------
async def test_quitting_tells_of_the_earlier_try(scene):
    """Checks 59 and 85."""
    replying(scene, sends=[[MAYBE], [NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await try_again(pilot, app)
        await pilot.press("Y")
        await over(pilot, app)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await settle(pilot, lambda: not app.is_running)

    first, second, blank, *_ = app.last_words.splitlines()
    assert first == (
        "Your reply may have been sent. Ask the recipient before you send it "
        "again."
    )
    assert re.fullmatch(
        r"An earlier reply, at \d\d:\d\d, may have been sent\.", second
    )
    assert blank == ""


# ############################################################################
# Everywhere
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(80, 24), (60, 20)])
@pytest.mark.parametrize(
    ("step", "says", "then"),
    [
        ("sent", "Reply sent", "Enter goes back"),
        (NO_COPY, "Reply sent", "Do not send it again"),
        (NOT_SENT, "Not sent", "p opens the review"),
        (MAYBE, "may have been sent", "Ask the recipient"),
    ],
)
async def test_each_outcome_fits(scene, size, step, says, then):
    """Check 62."""
    replying(scene, sends=[[step]])
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await sent(pilot, app)
        shown = " ".join(drawn(app).split())
        assert says in shown
        assert then in shown
        assert screen.query_one("#review-pane").max_scroll_x == 0


# ----------------------------------------------------------------------------
async def test_the_small_screens_questions(scene):
    """Check 63, quitting and the password."""
    replying(
        scene,
        sends=[["prompt"], ["sent", "prompt"]],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=(40, 15)) as pilot:
        await form_open(pilot, app)
        await write(pilot, app, "Hello")
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.pause()
        shown = " ".join(drawn(app).split())
        assert "Quit without saving d" in shown and "Stay Esc" in shown
        assert app.screen.query_one("#quit-risks").region.bottom <= 15
        await pilot.press("n")
        await reach(pilot, app, ReplyScreen)

        for says in ("not sent yet", "Reply sent"):
            await review(pilot, app)
            await pilot.press("y")
            await reach(pilot, app, PasswordScreen)
            await pilot.pause()
            assert says in " ".join(drawn(app).split())
            last = app.screen.query_one("#password-keys")
            assert last.region.bottom <= 15
            await pilot.press("escape")
            await reach(pilot, app, ReviewScreen)
            await over(pilot, app)

            if says == "not sent yet":
                await pilot.press("escape")
                await reach(pilot, app, ReplyScreen)


# ----------------------------------------------------------------------------
async def test_a_menu_opened_over_a_review_keeps_y_from_it(scene):
    """5.5: a key reaches what is on screen."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        await pilot.press("y")
        await pilot.pause()

    assert executes(scene) == 0


# ############################################################################
# Account
# ############################################################################


# ----------------------------------------------------------------------------
async def account(pilot, app) -> Any:
    await read_it(pilot, app)
    await app.run_action("section('account')")
    await reach(pilot, app, AccountScreen)

    return app.screen


# ----------------------------------------------------------------------------
async def test_account_lists_the_addresses(scene):
    """Check 53."""
    who = {"user": OWN, "host": "mail.example.com"}
    listed = {"addresses": [MAILBOX, choice(ALIAS)], "error": None}
    replying(scene, account={**who, "sending": listed})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await account(pilot, app)
        shown = rows(screen, "send-from").splitlines()
        assert OWN in shown[0] and "your mailbox's own" in shown[0]
        assert ALIAS in shown[1] and "until a setting is on" in shown[1]
        assert "send_as" in shown[-1]
        assert screen.query_one("#account-sending").display

    wrong = {"message": "send_as holds no address", "code": "setting_invalid"}
    replying(
        scene, account={**who, "sending": {"addresses": [], "error": wrong}}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await account(pilot, app)
        assert "send_as holds no address" in words(screen, "send-from")
        assert "started again" in words(screen, "send-from")

    for changes in (
        {"account": who},
        {
            "account": {**who, "sending": listed},
            "capabilities": {"send": False},
        },
    ):
        replying(scene, **changes)
        app: Any = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            screen = await account(pilot, app)
            assert not screen.query_one("#account-sending").display


# ----------------------------------------------------------------------------
async def test_the_form_can_be_opened_again_after_a_reply(scene):
    """What one reply held is not on the next."""
    replying(scene, start(author=[ANN]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await pilot.press("r")
        await filled(pilot, app)
        assert app.screen.query_one(ReplyText).written.startswith("\n\nOn")
