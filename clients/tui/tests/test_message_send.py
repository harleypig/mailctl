"""The review of a new message, its send, and what became of it, against
the stub (#542 - a new message). The numbers are the acceptance checks of
``clients/tui/design/new-message.md``."""

import re
from datetime import datetime
from typing import Any

import pytest
from conftest import SIZE, awake, digest, reach, rested, settle
from mailctl_tui import replysend, retry
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.checks import ConnectionCheck
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.frame import GatedCommands, MenuScreen, menu_entries
from mailctl_tui.newmessage import MessageScreen
from mailctl_tui.replyform import ANOTHER
from mailctl_tui.replysend import ReviewScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from message_support import (
    ANN,
    BO,
    EXECUTE,
    HELP,
    PLAN,
    SALES,
    YOU,
    back_to_form,
    executes,
    fill_in,
    message_open,
    message_reviewed,
    message_sent,
    messaging,
)
from reply_support import (
    drawn,
    over,
    people,
    put,
    question_up,
    read_it,
    review,
    rows,
    title,
    value,
    words,
)
from test_reply_send import BROKEN, MAYBE, NOT_SENT, failed, part, type_fast
from textual.widgets import Select

SECRET = "stub-Pa55-542"
NO_COPY = part("copy", "kept", False)
# Counted from the review on: opening the form stops a read of Mail's, where
# one is still under way.
STOP = "$/cancelRequest"
SIZES = pytest.mark.parametrize("size", [(80, 24), (60, 20)])


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def short_rest(monkeypatch) -> None:
    monkeypatch.setattr(replysend, "OUTCOME_REST", 0.05)


# ----------------------------------------------------------------------------
def said(app) -> str:
    """The rows of the review or the outcome, on one line."""
    return words(app.screen, "review-rows")


# ----------------------------------------------------------------------------
def buttons(app) -> list[str]:
    return [
        str(each.label)
        for each in app.screen.query("#review-actions Button")
        if each.display
    ]


# ----------------------------------------------------------------------------
async def try_again(pilot, app, **changes: str) -> Any:
    """From an outcome through the form, ``changes`` typed there, to the
    review."""
    await back_to_form(pilot, app)

    for name, to in changes.items():
        await put(pilot, app, name, to)

    await review(pilot, app)

    return app.screen


# ############################################################################
# The review
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_review_shows_the_plan(scene):
    """N22 and N23. Break: draw a row from the form."""
    messaging(scene, send_plan={"to": people("cy@example.test")})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(
            pilot, app, cc=BO, text="One\n\n  two\n"
        )
        assert title(screen) == "Send this message?"
        assert said(app) == (
            f"From {YOU} To cy@example.test Cc {BO} "
            "Subject Quote for 40 units Copy Will be kept in INBOX.Sent"
        )
        assert rows(screen, "review-body") == "One\n\n  two\n"
        assert buttons(app) == ["Back  Esc", "Send message  y"]
        assert not re.search("nswered|original|reply", drawn(app))


# ----------------------------------------------------------------------------
async def test_somebody_named_twice_is_there_once(scene):
    """N24."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(
            pilot, app, to=f"{ANN}, {ANN.upper()}", cc=f"{ANN}, {BO}"
        )
        assert f"To {ANN} Cc {BO} Subject" in said(app)


# ----------------------------------------------------------------------------
async def test_the_address_stands_before_the_name(scene):
    """N25. Break: draw a name as markup."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app, to=f'"[bold]Ann[/]" <{ANN}>')
        assert f'{ANN} "[bold]Ann[/]"' in said(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("last", ["text", "cc"])
@pytest.mark.parametrize("sender", [YOU, HELP])
async def test_an_empty_subject_is_asked_about(scene, last, sender):
    """N26. Break: leave the focus where it was."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, subject="")
        form.query_one("#from", Select).value = sender
        form.query_one(f"#{last}").focus()
        await pilot.pause()
        await review(pilot, app)
        assert "Subject None ! This message has no subject." in said(app)
        assert "Send anyway  y" in buttons(app)
        await back_to_form(pilot, app)
        await pilot.pause()
        assert form.focused.id == "subject"
        await review(pilot, app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"
        assert "Subject None" in said(app)

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("typed", [False, True])
async def test_escape_goes_to_what_the_caution_is_about(scene, typed):
    """N27."""
    refused = {
        "address": HELP,
        "own": False,
        "configured": True,
        "header": None,
        "documented": "not_allowed",
        "reference": "https://host.example/aliases",
    }
    messaging(scene, **({"send_plan": {"from": refused}} if typed else {}))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app)
        form.query_one("#from", Select).value = ANOTHER if typed else HELP
        await pilot.pause()

        if typed:
            await put(pilot, app, "from-other", HELP)
            form.query_one("#text").focus()

        await review(pilot, app)
        assert "! Your host's documentation says it refuses" in said(app)
        assert "https://host.example/aliases" in said(app)
        assert "Send anyway  y" in buttons(app)
        await back_to_form(pilot, app)
        await pilot.pause()
        assert form.focused.id == ("from-other" if typed else "from")
        assert not form.query_one("#from", Select).expanded


# ----------------------------------------------------------------------------
async def test_escape_goes_to_the_last_part_with_no_caution(scene):
    """N27, its end; and an address that only may be refused."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app)
        form.query_one("#from", Select).value = SALES
        form.query_one("#cc").focus()
        await pilot.pause()
        await review(pilot, app)
        assert "!" not in said(app)
        assert "Send message  y" in buttons(app)
        await back_to_form(pilot, app)
        await pilot.pause()
        assert form.focused.id == "cc"
        # The button is no part to come back to.
        form.query_one("#review").focus()
        await pilot.pause()
        await pilot.press("enter")
        await awake(pilot, app, ReviewScreen)
        await back_to_form(pilot, app)
        await pilot.pause()
        assert form.focused.id == "cc"


# ----------------------------------------------------------------------------
async def test_a_copy_left_out_is_cautioned(scene):
    """N27, caution 8."""
    messaging(
        scene, send_plan={"copy": {"folder": None, "reason": "no_sent_folder"}}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app)
        assert (
            "! There will be no copy of this message once it is sent."
            in said(app)
        )


# ----------------------------------------------------------------------------
async def test_only_y_sends_and_only_once(scene):
    """N28. Break: let Enter reach the button."""
    messaging(scene, sends=[["hold", "sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app)

        for _ in range(4):
            assert app.screen.focused.id != "do-send"
            await pilot.press("tab")

        named = [
            entry.command.description
            for menu in ("Message", "Go", "View", "Help")
            for entry in menu_entries(app, app.screen, menu)
        ] + [
            item.description for item, _ in GatedCommands(app.screen).entries()
        ]
        assert not [each for each in named if each.startswith("Send")]
        app.screen.query_one("#review-pane").focus()
        await pilot.press("enter")
        await pilot.pause()
        assert executes(scene) == 0

        if isinstance(app.screen, MessageScreen):
            await review(pilot, app)

        await awake(pilot, app, ReviewScreen)
        type_fast(app, "y", "y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        scene.release()
        await over(pilot, app)

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
async def test_a_y_typed_ahead_of_the_review_sends_nothing(scene):
    """N28."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        await fill_in(pilot, app)
        type_fast(app, "ctrl+s", "y")
        await reach(pilot, app, ReviewScreen)
        await pilot.pause(0.2)

    assert executes(scene) == 0


# ----------------------------------------------------------------------------
async def test_a_y_before_the_review_is_drawn_sends_nothing(
    scene, monkeypatch
):
    """N28. Break: offer the send before the review has been on the
    screen."""
    monkeypatch.setattr(ReviewScreen, "now_drawn", lambda _self: None)
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        await fill_in(pilot, app)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        await pilot.press("y")
        await pilot.pause(0.2)
        assert app.screen.state == ReviewScreen.REVIEW

    assert executes(scene) == 0


# ----------------------------------------------------------------------------
async def test_escape_discards_the_plan(scene):
    """N29."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app, cc=BO)
        form = await back_to_form(pilot, app)
        await settle(pilot, lambda: "plan.discard" in scene.seen()["methods"])
        assert [value(form, each) for each in ("to", "cc", "subject")] == [
            ANN,
            BO,
            "Quote for 40 units",
        ]
        assert form.written == "Hello Ann"

    assert executes(scene) == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("field", ["to", "cc"])
async def test_twelve_people_are_folded_and_all_listed(scene, field):
    """N70."""
    twelve = [f"person{number}@example.test" for number in range(1, 13)]
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        screen = await message_reviewed(
            pilot, app, **{field: ", ".join(twelve)}
        )
        shown = drawn(app)
        assert "and 9 more" in shown
        assert "Subject  Quote for 40 units" in shown
        lower = rows(screen, "review-rows").partition("and 9 more")[2]
        assert [each for each in twelve if each in lower] == twelve


# ############################################################################
# Sent
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("place", ["#tree", "#messages", "#reader"])
async def test_sent_with_its_copy(scene, place):
    """N30. Break: read a result with no ``answered`` as one that failed."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        # Opening it marks it read, the last thing Mail asks for.
        await settle(
            pilot, lambda: "mail.mark.execute" in scene.seen()["methods"]
        )
        app.screen.query_one(place).focus()
        await pilot.pause()
        before = scene.seen()["methods"]
        screen = await message_sent(pilot, app)
        assert title(screen) == "Message sent"
        assert said(app).startswith(
            f"Copy Kept in INBOX.Sent From {YOU} To {ANN}"
        )
        assert "!" not in said(app)
        assert "again" not in drawn(app)
        assert "Enter goes back to Mail." in drawn(app)
        assert buttons(app) == ["Done  Esc"]
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.2)
        assert app.focused is app.screen.query_one(place)
        assert "ent" not in app.screen.note_words
        after = scene.seen()["methods"][len(before) :]
        assert set(after) == {PLAN, EXECUTE}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kept", [False, None])
async def test_sent_and_its_copy_not_kept(scene, kept):
    """N31."""
    messaging(scene, sends=[["sent", part("copy", "kept", kept)]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_sent(pilot, app)
        assert title(screen) == "Message sent"
        shown = said(app)
        assert shown.startswith("! Do not send it again. Copy ")
        assert ("Copy Not known" in shown) is (kept is None)
        assert ("Copy Not kept" in shown) is (kept is False)
        assert "that folder is full" in shown
        assert "Answered" not in shown
        await pilot.press("y", "Y", "p")
        await pilot.pause()
        assert app.screen is screen
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        assert app.screen.note_words == (
            "Sent; a copy may not have been kept. Don't send it again."
        )

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
async def test_a_copy_left_out_as_planned_is_no_failure(scene):
    """N31."""
    messaging(
        scene, send_plan={"copy": {"folder": None, "reason": "no_sent_folder"}}
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app)
        assert "!" not in said(app)
        assert "only copy" in said(app)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        assert "Sent;" not in app.screen.note_words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "steps",
    [
        [failed("connection_failed", sent=True)],
        ["sent", failed("connection_failed", sent=None)],
        ["sent", BROKEN],
    ],
)
async def test_an_error_after_it_was_sent(scene, steps):
    """N37."""
    messaging(scene, sends=[steps])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_sent(pilot, app)
        assert title(screen) == "Message sent"
        assert "! Do not send it again. Copy Not known" in said(app)
        assert "Answered" not in said(app)
        await pilot.press("y", "Y", "p")
        await pilot.pause()
        assert app.screen is screen

    assert executes(scene) == 1


# ############################################################################
# Not sent, or nobody can say
# ############################################################################


# ----------------------------------------------------------------------------
async def test_not_sent(scene):
    """N32."""
    messaging(scene, sends=[[NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_sent(pilot, app, cc=BO)
        assert title(screen) == "Not sent"
        assert "What you wrote is kept while this message is open." in said(
            app
        )
        assert "Nothing went to anybody" in said(app)
        assert "Review  p" in buttons(app)
        await pilot.press("p")
        await settle(
            pilot,
            lambda: screen.state == ReviewScreen.REVIEW and rested(screen),
        )
        assert len(scene.params(PLAN)) == 2
        assert scene.params(PLAN)[0] == scene.params(PLAN)[1]
        assert executes(scene) == 1
        form = await back_to_form(pilot, app)
        assert value(form, "to") == ANN and value(form, "cc") == BO
        assert value(form, "subject") == "Quote for 40 units"
        assert form.written == "Hello Ann"
        assert "The last try was not sent." in words(form, "reply-earlier")
        assert "!" not in words(form, "reply-earlier")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("steps", [[MAYBE], ["die"]])
async def test_it_may_have_been_sent(scene, steps):
    """N33."""
    messaging(scene, sends=[steps])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app, cc=BO)
        await pilot.press("y")

        if steps == ["die"]:
            await awake(pilot, app, StoppedScreen)
            await pilot.press("ctrl+r")

        screen = await over(pilot, app)
        assert title(screen) == "Your message may have been sent"
        assert "If the recipient has it, discard this message." in said(app)
        assert buttons(app) == ["Back  Esc"]
        await pilot.press("p", "y")
        await pilot.pause()
        assert app.screen is screen
        form = await back_to_form(pilot, app)
        assert value(form, "to") == ANN and value(form, "cc") == BO
        assert form.written == "Hello Ann"
        assert re.fullmatch(
            rf"! An earlier try, at \d\d:\d\d, may have reached {ANN}\.",
            words(form, "reply-earlier"),
        )
        # A stub started again has seen nothing yet.
        assert executes(scene) == (steps != ["die"])


# ----------------------------------------------------------------------------
async def test_an_earlier_try_names_whom_it_was_to(scene):
    """N34. Break: name the To of the plan now shown."""
    messaging(scene, sends=[[MAYBE], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app, to=f"{ANN}, Dee <dee@example.test>")
        screen = await try_again(pilot, app, to=BO)
        caution = said(app).partition("From ")[0]
        assert f"may have reached {ANN}, dee@example.test." in caution
        assert "Ask them first." in caution
        assert BO not in caution
        assert "Send anyway  Y" in buttons(app)
        await pilot.press("y")
        await pilot.pause()
        assert app.screen is screen
        assert executes(scene) == 1
        assert "it may have been sent already; Y sends anyway." in (
            screen.note_words
        )
        await pilot.press("Y")
        assert title(await over(pilot, app)) == "Message sent"

    assert executes(scene) == 2


# ----------------------------------------------------------------------------
async def test_what_follows_a_try_that_may_have_gone(scene, monkeypatch):
    """N35. Break: let "not sent" clear what stood before it."""
    now = [datetime(2026, 12, 19, 14, 2)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    monkeypatch.setattr(replysend, "datetime", Clock)
    messaging(scene, sends=[[MAYBE], [NOT_SENT], [MAYBE], [MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app)
        await try_again(pilot, app)
        await pilot.press("Y")
        await over(pilot, app)
        assert "This try sent nothing." in said(app)
        assert "Nothing went to anybody" not in said(app)
        assert (
            f"An earlier try, at 14:02, may have reached {ANN}. "
            "Ask them before you send again." in said(app)
        )
        await try_again(pilot, app, to=BO)
        assert "Send anyway  Y" in buttons(app)
        now[0] = datetime(2026, 12, 19, 14, 9)
        await pilot.press("Y")
        await over(pilot, app)
        form = await back_to_form(pilot, app)
        assert re.findall(
            r"at (\S+), may have reached (\S+)\.",
            words(form, "reply-earlier"),
        ) == [("14:02", ANN), ("14:09", BO)]
        await put(pilot, app, "to", ANN.upper())
        await review(pilot, app)
        now[0] = datetime(2026, 12, 19, 14, 30)
        await pilot.press("Y")
        await over(pilot, app)
        form = await back_to_form(pilot, app)
        assert re.findall(
            r"at (\S+), may have reached (\S+)\.",
            words(form, "reply-earlier"),
        ) == [("14:09", BO), ("14:30", ANN.upper())]


# ----------------------------------------------------------------------------
async def test_another_message_remembers_nothing(scene):
    """N36. Break: keep the tries by section, as a reply's are by
    message."""
    messaging(scene, sends=[[MAYBE], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app)
        await back_to_form(pilot, app)
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, MailScreen)
        form = await message_open(pilot, app)
        assert words(form, "reply-earlier") == ""
        await fill_in(pilot, app)
        await review(pilot, app)
        assert "Send message  y" in buttons(app)
        await pilot.press("y")
        assert title(await over(pilot, app)) == "Message sent"


# ----------------------------------------------------------------------------
@SIZES
async def test_five_people_of_an_earlier_try(scene, size):
    """N60."""
    five = [f"person{number}@example.test" for number in range(1, 6)]
    folded = f"may have reached {', '.join(five[:3])} and 2 more."
    messaging(scene, sends=[[MAYBE], [NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        await message_sent(pilot, app, to=", ".join(five))
        form = await back_to_form(pilot, app)
        assert folded in words(form, "reply-earlier")
        await put(pilot, app, "to", ANN)
        screen = await review(pilot, app) or app.screen
        assert folded in said(app)
        lower = rows(screen, "review-rows").partition("Copy ")[2]
        assert re.search(r"The try at \d\d:\d\d may have reached \(5\)", lower)
        assert [
            each for each in five if re.search(rf"^ *{each}$", lower, re.M)
        ] == five
        await pilot.press("Y")
        await over(pilot, app)
        assert folded in said(app)
        assert "The try at" not in said(app)


# ----------------------------------------------------------------------------
async def test_three_people_of_an_earlier_try_need_no_list(scene):
    """N60, its end."""
    messaging(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app, to=f"{ANN}, {BO}, cy@example.test")
        await try_again(pilot, app)
        assert f"{ANN}, {BO}, cy@example.test. Ask" in said(app)
        assert "The try at" not in said(app)


# ----------------------------------------------------------------------------
async def test_f_goes_to_the_address_refused(scene):
    """N38."""
    refused = {"recipients": [BO]}
    messaging(
        scene,
        sends=[
            [failed("sender_refused")],
            [failed("recipients_refused", fields=refused)],
        ],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app, cc=f"cy@example.test, {BO}")
        await pilot.press("f")
        await reach(pilot, app, MessageScreen)
        form = app.screen
        await settle(pilot, lambda: form.query_one("#from", Select).expanded)
        await pilot.press("escape")
        await review(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("f")
        await reach(pilot, app, MessageScreen)
        await pilot.pause()
        assert form.focused.id == "cc"
        assert BO in words(form, "cc-says")
        assert "cy@" not in words(form, "cc-says")


# ----------------------------------------------------------------------------
async def test_the_password_refused_is_not_tried_again(scene):
    """N39. Break: repeat the execute with the new password."""
    messaging(
        scene,
        sends=[["prompt", "sent"]],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await over(pilot, app)
        assert "refused the login" in said(app)
        assert "no plan" not in said(app)
        await pilot.pause(0.2)

    assert executes(scene) == 1


# ----------------------------------------------------------------------------
async def test_a_connection_that_failed_is_not_tried_again(scene, monkeypatch):
    """N39, and N69's check."""
    slept: list[float] = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(retry, "sleep", sleep, raising=False)
    messaging(
        scene,
        sends=[[failed("connection_failed", fields={"login_sent": False})]],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_sent(pilot, app)
        assert title(screen) == "Not sent"
        assert "does not try the server that sends" in said(app)
        await pilot.press("c")
        await reach(pilot, app, ConnectionCheck)
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is screen)
        assert title(screen) == "Not sent"

    assert executes(scene) == 1
    assert not slept


# ----------------------------------------------------------------------------
async def test_a_password_from_a_setting_refused(scene):
    """N69."""
    messaging(scene, sends=[[failed("auth_failed")]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app)
        assert (
            "Correct the password setting, quit, and start the TUI again. "
            "Quitting prints your message in the terminal." in said(app)
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("step", "expected"),
    [
        ({"error": {"message": "broke"}, "code": -32603}, "Not sent"),
        (
            {
                "error": {
                    "message": "no plan",
                    "code": "plan_unknown",
                    "fields": {},
                }
            },
            "Not sent",
        ),
        (failed("odd", sent="yes"), "Your message may have been sent"),
    ],
)
async def test_what_an_error_says_of_the_send(scene, step, expected):
    """N66."""
    messaging(scene, sends=[[step]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        assert title(await message_sent(pilot, app)) == expected
        assert ("Review  p" in buttons(app)) is (expected == "Not sent")


# ############################################################################
# While it goes
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answered", ["cancelled", "result"])
async def test_escape_tries_to_stop(scene, answered):
    """N40."""
    messaging(
        scene,
        sends=[["hold", "sent"]],
        hold_deaf=answered == "result",
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        before = len(scene.seen()["methods"])
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        assert title(screen) == "Sending"
        assert "Sending your message" in said(app)
        type_fast(app, "escape", "escape")
        await settle(pilot, lambda: STOP in scene.seen()["methods"][before:])

        if answered == "result":
            assert "Trying to stop the message" in said(app)
            scene.release()

        await over(pilot, app)
        assert scene.seen()["methods"][before:].count(STOP) == 1
        assert title(screen) == (
            "Not sent" if answered == "cancelled" else "Message sent"
        )
        assert ("before it could be stopped" in said(app)) is (
            answered == "result"
        )


# ----------------------------------------------------------------------------
async def test_what_was_sent_is_not_stopped(scene, monkeypatch):
    """N40, after the event, and N71."""
    now = [1000.0]
    monkeypatch.setattr(replysend, "clock", lambda: now[0])
    messaging(scene, sends=[["sent", "hold"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        before = len(scene.seen()["methods"])
        await pilot.press("y")
        await settle(pilot, lambda: title(screen) == "Message sent")
        await pilot.press("escape")
        await pilot.pause()
        assert "the message was sent; it can't be stopped." in (
            screen.note_words
        )
        assert STOP not in scene.seen()["methods"][before:]
        now[0] += 7
        await settle(pilot, lambda: "7 s" in said(app))
        assert "normal" not in said(app)
        now[0] += 60
        await settle(pilot, lambda: "67 s" in said(app))
        assert "This can be normal" in said(app)
        assert "The other sections open meanwhile" in said(app)
        scene.release()
        await over(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("steps", "asks", "ends"),
    [
        (["prompt"], "The message is not sent yet.", "Not sent"),
        (["sent", "prompt"], "Message sent.", "Message sent"),
    ],
)
async def test_the_password_asked_for_during_the_send(
    scene, steps, asks, ends
):
    """N41."""
    messaging(
        scene,
        sends=[steps],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        assert words(app.screen, "stands").startswith(asks)
        assert not re.search("eply|original|mark", drawn(app))
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        assert title(screen) == ends
        assert ("! Do not send it again" in said(app)) is (
            ends == "Message sent"
        )


# ----------------------------------------------------------------------------
async def test_the_outcome_takes_no_key_at_first(scene, monkeypatch):
    """N42."""
    monkeypatch.setattr(replysend, "OUTCOME_REST", 0.6)
    messaging(scene, sends=[["hold", NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        type_fast(app, "enter", "p")
        scene.release()
        await settle(pilot, lambda: screen.state == ReviewScreen.OVER)
        type_fast(app, "enter", "escape", "p")
        await pilot.pause(0.1)
        assert app.screen is screen
        assert title(screen) == "Not sent"
        await over(pilot, app)

    assert len(scene.params(PLAN)) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("steps", "says"),
    [
        (["hold", "sent"], "Message sent"),
        (["hold", NOT_SENT], "Message not sent"),
        (["hold", MAYBE], "Your message may have been sent"),
    ],
)
async def test_the_send_goes_on_in_another_section(scene, steps, says):
    """N43."""
    messaging(scene, sends=[steps])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        before = len(scene.seen()["methods"])
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        scene.release()
        await settle(
            pilot,
            lambda: (
                f"{says}; Mail has the rest." in drawn(app).split("\n")[-1]
            ),
        )
        assert STOP not in scene.seen()["methods"][before:]
        await app.run_action("section('mail')")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("steps", "stands", "ends"),
    [
        (
            ["die"],
            "Your message may have been sent.",
            "Your message may have been sent",
        ),
        (["sent", "die"], "Message sent.", "Message sent"),
        (
            ["sent_elsewhere", "die"],
            "Your message may have been sent.",
            "Your message may have been sent",
        ),
    ],
)
async def test_mailctl_ending_during_the_send(scene, steps, stands, ends):
    """N48 and N67."""
    messaging(scene, sends=[steps])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await awake(pilot, app, StoppedScreen)
        assert words(app.screen, "stands").startswith(stands)
        assert ("still open" in words(app.screen, "stands")) is (
            ends != "Message sent"
        )
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        assert title(screen) == ends


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("met", ["auth_failed", "connection_failed"])
async def test_a_login_refused_inside_the_result_stops_the_reads(scene, met):
    """N68."""
    step = part("copy", "kept", False, fields={"met": met, "login_sent": True})
    messaging(scene, sends=[["sent", step]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        assert title(await message_sent(pilot, app)) == "Message sent"
        assert not app.retries.may_send(retry.MAIL)
        before = scene.seen()["methods"]
        app.refresh_due = True
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.2)
        assert scene.seen()["methods"] == before


# ############################################################################
# On the screen
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize(
    ("step", "ends", "then"),
    [
        ("sent", "Message sent", "Enter goes back to Mail."),
        (NO_COPY, "Message sent", "Do not send it again"),
        (NOT_SENT, "Not sent", "p opens the review"),
        (MAYBE, "Your message may have been sent", "Ask the recipient"),
    ],
)
async def test_each_outcome_fits(scene, size, step, ends, then):
    """N50's outcomes, and N53: each title is on one outcome alone."""
    messaging(scene, sends=[[step]])
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        screen = await message_sent(pilot, app)
        shown = " ".join(drawn(app).split())
        assert ends in shown
        assert then in shown
        assert screen.query_one("#review-pane").max_scroll_x == 0


# ----------------------------------------------------------------------------
async def test_without_colour(scene, monkeypatch):
    """N53."""
    monkeypatch.setenv("NO_COLOR", "1")
    messaging(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, subject="")
        form.query_one("#from", Select).value = HELP
        await review(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await try_again(pilot, app)
        assert len(re.findall(r"^ *! ", drawn(app), re.M)) == 3


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("menu", [True, False])
async def test_a_menu_over_a_review_keeps_y_from_it(scene, menu):
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app)
        await pilot.press("f10" if menu else "question_mark")
        await settle(pilot, lambda: not isinstance(app.screen, ReviewScreen))
        assert isinstance(app.screen, MenuScreen) is menu
        await pilot.press("y")
        await pilot.pause()

    assert executes(scene) == 0
