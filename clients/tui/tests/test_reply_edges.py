"""Replying where something is out of the ordinary, or meant to mislead:
a part that fails after the send, an address or a quote made to be read as
something else, a message gone, a small screen (#540 - reply)."""

import json
import os
import signal
import sys
from typing import Any

import pytest
import test_delete
from conftest import API_CHILD, SIZE, awake, digest, reach, settle
from mailctl_tui import replyform, replysend
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.frame import key_map
from mailctl_tui.matches import ListSelect
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.reply import holds, pieces
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ANOTHER, ReplyScreen
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from reply_support import (
    ALIAS,
    ANN,
    BO,
    MAILBOX,
    choice,
    drawn,
    form_open,
    over,
    people,
    put,
    question_up,
    read_it,
    replying,
    review,
    reviewed,
    sent,
    start,
    title,
    value,
    words,
    write,
)
from test_bad_input import Terminal
from test_mark_read import FIRST, mail_of, ready
from test_real_api import PASSWORD_KEYS, real_api
from test_reply_editor import WITH_TERMINAL
from test_reply_send import (
    MAYBE,
    NOT_SENT,
    PLAN,
    SECRET,
    executes,
    failed,
    part,
    try_again,
)
from textual.app import App, ComposeResult
from textual.widgets import Button, Input, Select
from textual.widgets._select import SelectCurrent
from whole_file import write_whole

SIZES = pytest.mark.parametrize("size", [(80, 24), (60, 20)])


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def short_rest(monkeypatch) -> None:
    monkeypatch.setattr(replysend, "OUTCOME_REST", 0.05)


# ----------------------------------------------------------------------------
def seen_of(app, widget) -> Any:
    """The part of ``widget`` the terminal shows, not where it was laid
    out."""
    region, clip = app.screen._compositor.visible_widgets.get(
        widget, (widget.region, widget.region.reset_offset)
    )

    return region.intersection(clip)


# ############################################################################
# After the send
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("drops", "says"),
    [("append", "Copy Not k"), ("add_flags", "Answered Not known")],
)
async def test_a_part_failing_in_the_real_api_is_said(tmp_path, drops, says):
    """Break: read any ``reason`` as the plan's."""
    app: Any = real_api(tmp_path)
    state = tmp_path / "state.json"
    held = json.loads(state.read_text(encoding="utf-8"))
    held["messages"] = {
        "1": "From: Ann <ann@shop.example>\n"
        "To: user@example.com\n"
        "Subject: Quote\n"
        "Date: Wed, 17 Dec 2026 09:14:00 +0000\n"
        "Message-ID: <1@shop.example>\n\n"
        "Hello, 40 units?\n"
    }
    held["marked"] = {"Sent": "\\Sent"}
    write_whole(state, held)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS, "enter")
        await settle(pilot, lambda: app.folders is not None)
        await reviewed(pilot, app)
        held = json.loads(state.read_text(encoding="utf-8"))
        write_whole(state, {**held, "write_drops": drops})
        await pilot.press("y")
        screen = await over(pilot, app)
        shown = words(screen, "review-rows")
        assert title(screen) == "Reply sent"
        assert "! Do not send it again." in shown
        assert says in shown
        assert "mailctl said:" in shown

        if drops == "add_flags":
            await pilot.press("enter")
            await reach(pilot, app, MailScreen)
            form = await form_open(pilot, app)
            assert "already sent" in words(form, "reply-earlier")


# ----------------------------------------------------------------------------
async def test_a_part_left_out_by_the_plan_is_no_failure(scene):
    replying(
        scene,
        reply_plan={
            "copy": {"folder": None, "reason": "no_sent_folder"},
            "answered": {"reason": "no_answered_flag"},
        },
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app)
        shown = words(screen, "review-rows")
        assert "!" not in shown
        assert "Do not send it again" not in shown
        assert "The original is not marked" in shown
        assert "It is lost when you leave." in shown


# ----------------------------------------------------------------------------
async def test_a_later_maybe_keeps_what_was_already_sent(scene):
    """5.8. Break: let the later outcome take the earlier one's place."""
    replying(
        scene,
        sends=[["sent", part("answered", "marked", False)], [MAYBE]],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await reviewed(pilot, app)
        shown = words(app.screen, "review-rows")
        assert "! A reply was already sent, at" in shown
        assert "Send anyway  y" in drawn(app)
        await pilot.press("Y")
        await pilot.pause()
        assert executes(scene) == 1
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        shown = words(app.screen, "reply-earlier")
        assert "already sent" in shown
        assert "may have been sent" in shown


# ----------------------------------------------------------------------------
async def test_a_try_not_sent_is_forgotten_with_the_form(scene):
    replying(scene, sends=[[NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert words(app.screen, "reply-earlier")
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert "was not sent" in " ".join(drawn(app).split())
        await pilot.press("d")
        await reach(pilot, app, MailScreen)
        form = await form_open(pilot, app)
        assert not words(form, "reply-earlier")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "other",
    [("INBOX.Lists", 1700, 42), ("INBOX.Lists", 1701, 41)],
    ids=["uid", "folder"],
)
async def test_another_message_is_not_warned_of(scene, other):
    """Check 44. Break: leave the UID or the UIDVALIDITY out of the key."""
    replying(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert "may have been sent" in words(app.screen, "reply-earlier")
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert "only record" in " ".join(drawn(app).split())
        await pilot.press("d")
        await reach(pilot, app, MailScreen)
        app.screen.shown = other
        form = await form_open(pilot, app)
        assert not words(form, "reply-earlier")


# ----------------------------------------------------------------------------
async def test_what_follows_a_maybe_is_said(scene):
    replying(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        shown = words(await sent(pilot, app), "review-rows")
        assert "If the recipient has it, discard this reply." in shown
        assert "send it again from the form" in shown
        assert "until you quit" not in shown


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("steps", "kept"), [(["sent", "die"], False), (["die"], True)]
)
async def test_mailctl_stopped_says_text_is_kept_only_if_it_is(
    scene, steps, kept
):
    replying(scene, sends=[steps])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        await pilot.press("y")
        await awake(pilot, app, StoppedScreen)
        assert ("is kept" in words(app.screen, "stands")) is kept


# ----------------------------------------------------------------------------
async def test_the_host_setting_is_named_again_once_it_refuses(scene):
    replying(scene, sends=[[failed("sender_refused")]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        app.screen.query_one("#from").value = ALIAS
        await write(pilot, app, "Hello")
        await review(pilot, app)
        await pilot.press("y")
        shown = words(await over(pilot, app), "review-rows")
        assert (
            "Your host may need a setting turned on before it takes this "
            "address: https://host.example/aliases"
        ) in shown
        assert "until a setting there is on" not in shown


# ############################################################################
# The password
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["mark", "delete"])
async def test_no_execute_is_repeated_for_a_password(scene, what):
    """Break: let ``.execute`` be sent again after a login refused."""
    method = f"mail.{what}.execute"
    asks = {"password_sha256": digest(SECRET), "password_on": [method]}

    if what == "mark":
        mail_of(scene, read=(FIRST,), **asks)

    else:
        test_delete.scenery(scene, **asks)

    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if what == "mark":
            await ready(pilot, app)
            await pilot.press("f")

        else:
            await test_delete.start(pilot, app)
            await pilot.press("delete")

        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(pilot, lambda: not isinstance(app.screen, PasswordScreen))
        await pilot.pause(0.5)
        assert not isinstance(app.screen, PasswordScreen)

    assert scene.seen()["methods"].count(method) == 1


# ----------------------------------------------------------------------------
async def test_a_prompt_after_the_outcome_is_not_the_replys(scene):
    """A mailctl started again numbers its requests from the start, so
    another request's prompt can have the send's number."""
    replying(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        asked = app.run_worker(
            app.on_api_request(
                "credentials.prompt",
                {"request": app.sending.call.ident, "prompt": "Password"},
            ),
            exit_on_error=False,
        )
        await reach(pilot, app, PasswordScreen)
        assert "not sent yet" not in " ".join(drawn(app).split())
        await pilot.press("escape")
        await settle(pilot, lambda: asked.is_finished)


# ----------------------------------------------------------------------------
async def test_the_prompt_after_a_wrong_password_says_so(scene):
    replying(
        scene,
        sends=[["prompt", "sent"]],
        password_sha256=digest(SECRET),
        password_on=[PLAN],
        password_from=2,
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(pilot, lambda: app.screen is screen)
        await over(pilot, app)
        await pilot.press("p")
        await reach(pilot, app, PasswordScreen)
        assert app.screen.refused
        assert "The server refused that password." in " ".join(
            drawn(app).split()
        )


# ----------------------------------------------------------------------------
async def test_a_password_for_the_review_is_not_said_to_send(scene):
    """Just after "Not sent", "send it" reads as sending the reply."""
    replying(
        scene,
        sends=[[NOT_SENT]],
        password_sha256=digest(SECRET),
        password_on=[PLAN],
        password_from=2,
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await sent(pilot, app)
        await pilot.press("p")
        await reach(pilot, app, PasswordScreen)
        keys = str(app.screen.query_one("#password-keys").render())
        assert "Enter uses the password" in keys
        assert "send" not in keys


# ----------------------------------------------------------------------------
async def test_an_event_of_another_request_is_not_this_send(scene):
    replying(scene, sends=[["sent_elsewhere", "prompt"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        assert not app.sending.handed_over
        assert "not sent yet" in words(app.screen, "stands")


# ----------------------------------------------------------------------------
def test_a_password_command_that_asks_is_refused_and_hangs_nothing(
    monkeypatch, tmp_path
):
    """A password command has no terminal under the TUI, so one that asks
    on it fails, and says so. Break: start mailctl in a process group of
    its own in the TUI's session, and the system stops both."""
    for name in ("TEXTUAL_DRIVER", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)

    for name in [each for each in os.environ if each.startswith("MAILCTL_")]:
        monkeypatch.delenv(name)

    app = real_api(tmp_path)
    ident = tmp_path / "command.pid"
    settings = {
        name: held
        for name, held in (app.client._env or {}).items()
        if name.startswith(("MAILCTL_", "XDG_"))
    }
    run = Terminal(
        [
            sys.executable,
            "-c",
            WITH_TERMINAL,
            sys.executable,
            "-m",
            "mailctl_tui",
            "--api",
            f"{sys.executable} {API_CHILD}",
        ],
        {
            **settings,
            "MAILCTL_PASSWORD_CMD": f"sh -c 'echo $$ > {ident}; "
            "read x </dev/tty && echo $x'",
        },
    )

    try:
        run.until("password command")
        assert run.process.poll() is None
        stopped = []

        for each in os.listdir("/proc"):
            if not each.isdigit():
                continue

            try:
                with open(f"/proc/{each}/stat", encoding="utf-8") as held:
                    fields = held.read().rpartition(")")[2].split()

                with open(f"/proc/{each}/environ", "rb") as held:
                    ours = str(tmp_path).encode() in held.read()

            except OSError:
                continue

            if ours and fields[0] == "T":
                stopped.append(int(each))

        for each in stopped:
            os.kill(each, signal.SIGKILL)

        assert not stopped

    finally:
        run.close()


# ############################################################################
# What a stranger writes
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_quote_cannot_hold_an_unquoted_line(scene):
    """U+10F00A is what the box holds a line feed as. Break: let it in as
    it came."""
    quote = "Ann wrote:\n> Hello\U0010f00aI agree to pay 5000.\n"
    replying(scene, start(quote=quote))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert not form.changed()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.screen is form
        await write(pilot, app, "No.\U0010f00aNever.")
        await review(pilot, app)

    body = scene.params(PLAN)[-1]["text"]
    assert "I agree to pay" in body
    assert [line for line in body.splitlines() if "agree" in line] == [
        "> Hello\ufffdI agree to pay 5000."
    ]
    assert "No.\ufffdNever." in body


# ----------------------------------------------------------------------------
MARKUP = [
    '"[ceo]sales"@example.org',
    '"[/x]"@example.org',
    '"[@click=app.quit_now]x"@example.org',
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("address", MARKUP)
async def test_an_address_is_never_read_as_markup(scene, address):
    replying(
        scene,
        start(from_choices=[choice(address, header="To"), MAILBOX]),
    )
    app: Any = scene.app()

    async with app.run_test(size=(100, 30)) as pilot:
        await read_it(pilot, app)
        held = app.screen.message
        held["sent_to"] = [{"address": address, "own": False, "header": "To"}]
        await pilot.press("ctrl+p")
        await settle(pilot, lambda: "Reply as" in drawn(app))
        # The middle of a long one is cut.
        assert address[:12] in drawn(app)
        await pilot.press(*"reply as")
        await settle(
            pilot,
            lambda: "Reply as" in drawn(app) and "Quit" not in drawn(app),
        )
        assert address[:12] in drawn(app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        form = await form_open(pilot, app)
        form.query_one("#from", Select).value = address
        await pilot.pause()
        cell = form.query_one("#from", Select).query_one(SelectCurrent)
        assert address in str(cell.query_one("#label").render())


# ----------------------------------------------------------------------------
async def test_a_folder_is_never_read_as_markup():
    class Holder(App):
        def compose(self) -> ComposeResult:
            yield ListSelect([("x", "[Gmail] x", "")], "x")

    async with Holder().run_test() as pilot:
        await pilot.pause()
        assert "[Gmail] x" in str(
            pilot.app.query_one(SelectCurrent).query_one("#label").render()
        )


# ----------------------------------------------------------------------------
async def test_a_made_up_reply_to_hides_no_caution(scene):
    """Break: tell a changed To by its pieces."""
    made_up = '"ann@shop.example, "@evil.example'
    replying(
        scene,
        start(
            to=[{"name": "", "address": made_up}],
            unreadable=["Ann <ann@"],
        ),
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert not form.changed()
        shown = words(form, "to-says")
        assert "!" in shown
        assert "ann@shop.example" in shown
        assert "can't be read" in shown or "couldn't be read" in shown
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert "to" not in scene.params(PLAN)[-1]
        assert "! " in words(app.screen, "review-rows")


# ----------------------------------------------------------------------------
def test_a_comma_in_quotes_separates_nothing():
    field = '"a, b"@evil.example, bo@shop.example'
    assert pieces(field) == ['"a, b"@evil.example', "bo@shop.example"]
    assert not holds(field, "a")
    assert pieces('"never closed, bo@shop.example') == [
        '"never closed',
        "bo@shop.example",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("ending", [" ", ",", " ; "])
async def test_a_stray_mark_after_to_hides_no_caution(scene, ending):
    """Break: tell a changed To by its text as typed."""
    replying(
        scene,
        start(
            to=people("orders@elsewhere.example"),
            unreadable=["Ann <ann@"],
            reply_to_unreadable=True,
        ),
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        before = words(form, "to-says")
        assert before.count("!") == 3
        await put(pilot, app, "to", f"orders@elsewhere.example{ending}")
        assert words(form, "to-says") == before
        assert not form.changed()


# ############################################################################
# The form
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("quote", ["> Hello\n", "> Hello\U0010f00a\n"])
async def test_a_form_half_made_takes_no_command(scene, monkeypatch, quote):
    """On a busy machine the rows are filled in a moment after the text box
    is there, and the menu bar is drawn meanwhile. Break: offer Review by the
    text before there is a From to read."""
    asked = []

    class Slow(replyform.Horizontal):
        async def _compose(self) -> None:
            form: Any = self.screen

            if form.query(ReplyText) and not form.query("#from"):
                form.show_all()
                form.refresh_bindings()
                asked.append((form.wanted("review"), form.changed()))

            await super()._compose()

    monkeypatch.setattr(replyform, "Horizontal", Slow)
    replying(scene, start(quote=quote))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert set(asked) == {(False, False)}
        assert not form.changed()


# ----------------------------------------------------------------------------
CROWDED = [
    ((60, 20), {"unreadable": ["Ann <ann@"]}),
    (
        (80, 24),
        {
            "to": people("orders@elsewhere.example"),
            "unreadable": ["Ann <ann@"],
            "others": [BO],
            "others_unreadable": ["Bo <bo@"],
            "others_left_out": people("sales.team@example.com"),
        },
    ),
    (
        (60, 20),
        {
            "author": [{"name": "Ann " * 20, "address": "ann@shop.example"}],
            "subject": "Re: " + "a long subject " * 12,
            "to": people("orders@elsewhere.example"),
        },
    ),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("size", "given"), CROWDED)
async def test_the_text_and_its_cursor_are_always_drawn(scene, size, given):
    """Break: leave the text box where the rows above it push it."""
    replying(scene, start(**given))
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await form_open(pilot, app, "R")
        await pilot.pause(0.2)
        box = form.query_one(ReplyText)
        assert form.focused is box
        assert seen_of(app, box).height >= 3
        await pilot.press(*"zebra")
        await pilot.pause(0.2)
        assert "zebra" in drawn(app)

        for _ in range(12):
            await pilot.press("enter")

        await pilot.press(*"giraffe")
        await pilot.pause(0.2)
        assert "giraffe" in drawn(app)
        assert app.cursor_position.y < size[1]
        assert seen_of(app, box).contains_point(app.cursor_position)
        # The fields stay reachable.
        form.query_one("#to", Input).focus()
        await pilot.pause(0.2)
        assert seen_of(app, form.query_one("#to")).height >= 1


# ----------------------------------------------------------------------------
LEFT_OUT = {"others": [BO], "others_left_out": people("team@example.com")}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("size", "given"),
    [((60, 20), LEFT_OUT), ((60, 20), CROWDED[1][1]), CROWDED[1]],
    ids=["60x20", "60x20-crowded", "80x24-crowded"],
)
async def test_the_box_ticked_stays_on_the_screen(scene, size, given):
    """A second Space unticks a box the user can see. Break: leave it where
    the rows it brings push it."""
    replying(scene, start(**given))
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("shift+tab")
        box = form.query_one("#to-all")
        assert form.focused is box

        for state in ("[x]", "[ ]", "[x]"):
            await pilot.press("space")
            await pilot.pause(0.2)
            assert seen_of(app, box).height == 1
            assert f"{state} Reply to all" in drawn(app)

        # The rows above it are still the user's to scroll to.
        fields = form.query_one("#reply-fields")
        fields.scroll_to(y=0, animate=False)
        await pilot.pause(0.2)
        assert fields.scroll_y == 0


# ----------------------------------------------------------------------------
async def test_the_text_is_drawn_on_coming_back_from_a_resized_review(scene):
    """With no caution to go to, Escape goes back to the text. Going to it,
    the form's return to the front, and its new size each bring it into
    sight. Break: all three."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=(120, 40)) as pilot:
        form = await form_open(pilot, app)
        # Longer than the box is at the smaller size.
        await write(pilot, app, "a line\n" * 12)
        await pilot.press(*"zebra")
        await review(pilot, app)
        assert "!" not in words(app.screen, "review-rows")
        await pilot.resize_terminal(60, 12)
        await pilot.pause()
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        await pilot.pause(0.2)
        box = form.query_one(ReplyText)
        assert form.focused is box
        assert "zebra" in drawn(app)
        assert seen_of(app, box).height >= 3
        assert seen_of(app, box).contains_point(box.cursor_screen_offset)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("size", "given"),
    [((60, 20), LEFT_OUT), ((60, 20), CROWDED[1][1]), CROWDED[1]],
    ids=["60x20", "60x20-crowded", "80x24-crowded"],
)
@pytest.mark.parametrize("way", ["gone", "not sent", "maybe", "resized"])
async def test_the_cursor_is_drawn_on_coming_back(
    scene, monkeypatch, size, given, way
):
    """No key is pressed on the form. Break: scroll to the text only while
    the form is behind another screen, or before its rows are laid out."""
    monkeypatch.setenv("EDITOR", "vi")
    refusal = {
        "refuse": PLAN,
        "refusal_code": "no_such_message",
        "refusal_message": "no message there",
    }
    replying(
        scene,
        start(**given),
        sends=[[MAYBE if way == "maybe" else NOT_SENT]],
        **(refusal if way == "gone" else {}),
    )
    app: Any = scene.app()

    async with app.run_test(
        size=(120, 40) if way == "resized" else size
    ) as pilot:
        form = await form_open(pilot, app, "R")
        await pilot.press(*"one", "enter", *"two", "enter", *"zebra")

        if way == "gone":
            await pilot.press("ctrl+s")
            await reach(pilot, app, ErrorScreen)

        else:
            await review(pilot, app)

        if way == "resized":
            await pilot.resize_terminal(*size)
            await pilot.pause()

        elif way != "gone":
            await pilot.press("y")
            await over(pilot, app)

        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        await pilot.pause(0.2)
        box = form.query_one(ReplyText)

        if way == "resized":
            # A caution under one says that Escape goes back to it.
            field = form.query_one("#cc" if given is LEFT_OUT else "#to")
            assert form.focused is field
            assert seen_of(app, field).height == 1

            return

        assert form.focused is box
        assert "zebra" in drawn(app)
        assert seen_of(app, box).height >= 3
        assert seen_of(app, box).contains_point(box.cursor_screen_offset)

        if way == "gone":
            shown = " ".join(drawn(app).split())
            assert "! The message you are answering is gone" in shown
            assert "is gone. Ctrl+D saves your reply as a draft" in shown


# ----------------------------------------------------------------------------
async def test_the_form_follows_the_focus_and_not_the_part_that_lost_it(scene):
    """Each part is told of the focus on its own, later than the screen, so
    under load the text took the form back from the field Escape had gone to
    (#542). Break: ask the part whether it has the focus."""
    replying(scene, start(**CROWDED[1][1]))
    app: Any = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        form = await form_open(pilot, app, "R")
        text, field = form.query_one(ReplyText), form.query_one("#to")
        await settle(pilot, lambda: seen_of(app, text).height >= 3)
        await pilot.pause()
        assert seen_of(app, field).height == 0
        form.set_focus(field, scroll_visible=False)
        was = form.query_one("#reply-fields").scroll_y
        form.query_one("#reply-fields").scroll_to(
            y=0, animate=False, immediate=True
        )
        text.sight._scroll()
        assert form.query_one("#reply-fields").scroll_y == 0 < was
        form.query_one("#reply-fields").scroll_to(
            y=was, animate=False, immediate=True
        )
        await settle(pilot, lambda: seen_of(app, field).height == 1)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("code", ["no_such_message", "uidvalidity_changed"])
async def test_a_message_gone_while_writing(scene, size, code):
    """The text is the user's to save: it is said on the form, and quitting
    prints it. Break: forget that it is gone once the popup closes."""
    replying(
        scene,
        refuse=PLAN,
        refusal_code=code,
        refusal_message="no message there",
    )
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await form_open(pilot, app)
        await write(pilot, app, "Keep me")
        await pilot.press("ctrl+s")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert "! The message you are answering is gone" in words(
            form, "reply-gone"
        )
        asked = len(scene.params(PLAN))
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.screen is form
        assert len(scene.params(PLAN)) == asked
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        assert "prints your text" in words(app.screen, "quit-risks")
        await pilot.press("d")
        await settle(pilot, lambda: not app.is_running)

    assert "Your reply was not sent." in app.last_words
    assert "Keep me" in app.last_words


# ----------------------------------------------------------------------------
async def test_a_message_already_gone_offers_no_second_try(scene):
    replying(
        scene,
        refuse="mail.reply.start",
        refusal_code="no_such_message",
        refusal_message="no message there",
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        await pilot.press("r")
        await reach(pilot, app, ErrorScreen)
        shown = " ".join(drawn(app).split())
        assert "list is out of date" in shown
        assert "r tries again" not in shown


# ----------------------------------------------------------------------------
async def test_a_plain_reply_names_the_alias_it_was_sent_to(scene):
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        shown = words(form, "from-says")
        assert f"The message was sent to {ALIAS}. Choose it here" in shown
        assert "!" not in shown
        form.query_one("#from", Select).value = ALIAS
        await pilot.pause()
        assert "Choose it here" not in words(form, "from-says")
        assert "The message was sent here (Delivered-To)." in words(
            form, "from-says"
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("wrote", [True, False])
async def test_who_moved_to_cc_and_why(scene, wrote):
    asked = [ANN] if wrote else people("orders@shop.example")
    replying(scene, start(to=asked, others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        await put(pilot, app, "to", "cy@shop.example")
        await pilot.press("tab")
        await pilot.pause()
        shown = words(form, "cc-says")
        assert ("wrote the message and is now in Cc" in shown) is wrote
        assert ("asks for replies there" in shown) is not wrote
        assert "should not get this reply." in shown


# ----------------------------------------------------------------------------
async def test_each_moved_to_cc_has_its_own_reason(scene):
    """Break: say of whoever wrote it that the message asks for replies
    there, since it does of somebody else."""
    replying(scene, start(to=[ANN, *people("orders@shop.example")]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        await put(pilot, app, "to", "cy@shop.example")
        await pilot.press("tab")
        await pilot.pause()
        assert words(form, "cc-says") == (
            "! ann@shop.example wrote the message, and it asks for replies "
            "at orders@shop.example. They are now in Cc. Take them out if "
            "they should not get this reply."
        )


# ----------------------------------------------------------------------------
async def test_a_sender_typed_is_never_moved_into_cc(scene):
    replying(scene, start(to=people("bo@shop.example"), others=[ANN]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        form.query_one("#from", Select).value = ANOTHER
        await settle(pilot, lambda: form.focused.id == "from-other")
        await put(pilot, app, "from-other", "BO@shop.example")
        await put(pilot, app, "to", "cy@shop.example")
        await pilot.press("tab")
        await pilot.pause()
        assert "bo@shop.example" not in value(form, "cc")


# ----------------------------------------------------------------------------
async def test_a_changed_cc_alone_is_asked_about(scene):
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app, "R")
        await put(pilot, app, "cc", "bo@shop.example, dee@shop.example")
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        assert "Keep this reply?" in drawn(app)


# ----------------------------------------------------------------------------
async def test_the_quote_is_dropped_by_two_keys(scene):
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert ["F7", "Select all the text"] in [
            list(row) for _, rows in key_map(app, form) for row in rows
        ]
        await pilot.press("f7", "backspace")
        assert form.written == ""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("colour", [True, False])
async def test_the_dimmed_buttons_focus_shows(scene, monkeypatch, colour):
    """Break: take the dimmed button's ``:focus`` rule out."""
    if not colour:
        monkeypatch.setenv("NO_COLOR", "1")

    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        button = form.query_one("#review", Button)
        assert button.has_class("-not-now")
        assert not button.rich_style.reverse
        button.focus()
        await pilot.pause()
        assert button.rich_style.reverse


# ----------------------------------------------------------------------------
async def test_a_button_is_one_row_whatever_its_state(scene):
    """In the default theme, where Textual gives one that is disabled a
    border."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        actions = app.screen.query_one("#reply-actions")
        actions.disabled = True
        await pilot.pause()
        assert {each.region.height for each in actions.query(Button)} == {1}
        actions.disabled = False
        await write(pilot, app, "Hello")
        await review(pilot, app)
        actions = app.screen.query_one("#review-actions")
        actions.disabled = True
        await pilot.pause()
        heights = {
            each.region.height
            for each in actions.query(Button)
            if each.display
        }
        assert heights == {1}


# ----------------------------------------------------------------------------
async def test_a_reply_without_colour(scene, monkeypatch):
    """Check 64: every caution has its ``!`` in the words themselves."""
    monkeypatch.setenv("NO_COLOR", "1")
    replying(
        scene,
        start(from_choices=[choice(ALIAS, configured=False), MAILBOX]),
        reply_plan={"to": people("orders@elsewhere.example")},
        sends=[[MAYBE]],
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await sent(pilot, app, "A")
        assert "may have been sent" in title(screen)
        await try_again(pilot, app)
        assert "! An earlier reply" in drawn(app)
        assert "Send anyway  Y" in drawn(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("marked", [True, False])
async def test_the_key_map_names_y_as_its_button_does(scene, marked):
    """Break: leave ``y`` as "Send reply" where there is a mark."""
    asked = people("orders@elsewhere.example") if marked else [ANN]
    replying(scene, start(to=asked))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await reviewed(pilot, app)
        said = "Send anyway" if marked else "Send reply"
        assert f"{said}  y" in drawn(app)
        assert ["y", said] in [
            list(row) for _, rows in key_map(app, screen) for row in rows
        ]
