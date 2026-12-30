"""Leaving a new message, on purpose or not: the questions, what quitting
prints, mailctl ending, the user's own editor, Mail's own errors, and the
words and the room it all has (#542 - a new message). The numbers are the
acceptance checks of ``clients/tui/design/new-message.md``."""

import asyncio
import json
import re
from typing import Any

import pytest
import test_delete
from conftest import SIZE, awake, digest, reach, settle
from mailctl_tui import client, editor, reply, replysend
from mailctl_tui import newmessage as new
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.client import ApiError
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.editor import EmptyTextScreen
from mailctl_tui.frame import MenuScreen
from mailctl_tui.newmessage import MessageScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ANOTHER, ReplyScreen
from mailctl_tui.replysend import QuitScreen, ReviewScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from message_support import (
    ANN,
    BO,
    EXECUTE,
    PLAN,
    SALES,
    account,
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
    form_open,
    over,
    put,
    question_up,
    replying,
    review,
    sent,
    start,
    title,
    value,
    words,
    write,
)
from test_delete import idle
from test_mark_read import mail_of, ready
from test_real_api import PASSWORD_KEYS, real_api
from test_reply_edges import seen_of
from test_reply_editor import scripted
from test_reply_send import MAYBE, NOT_SENT, failed, part, type_fast
from textual.widgets import Button, Select

SECRET = "stub-Pa55-542"
NO_COPY = part("copy", "kept", False)
SIZES = pytest.mark.parametrize("size", [(80, 24), (60, 20)])

# The scripted editor's fixture, for this module too.
__all__ = ["scripted"]


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def short_rest(monkeypatch) -> None:
    monkeypatch.setattr(replysend, "OUTCOME_REST", 0.05)


# ----------------------------------------------------------------------------
def unframed(app) -> str:
    """The screen's words on one line, less what frames them."""
    return " ".join(re.sub("[\u2500-\u259f]", " ", drawn(app)).split())


# ----------------------------------------------------------------------------
async def ends(pilot, app) -> None:
    await settle(pilot, lambda: not app.is_running, tries=400)


# ############################################################################
# Backing out, and quitting
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["opened", "another From", "blanks"])
@pytest.mark.parametrize("key", ["escape", "ctrl+q"])
async def test_nothing_written_is_left_at_once(scene, what, key):
    """N44 and N45."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)

        if what == "another From":
            form.query_one("#from", Select).value = SALES
            await pilot.pause()

        elif what == "blanks":
            await fill_in(pilot, app, " ", " ", "  ", "\n \n")

        await pilot.press(key)

        if key == "escape":
            await reach(pilot, app, MailScreen)

        else:
            await ends(pilot, app)

    assert app.last_words == ""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["to", "cc", "subject", "text", "from-other"])
async def test_one_letter_is_asked_about(scene, name):
    """N44. Break: leave a field out of what counts as written."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)

        if name == "from-other":
            form.query_one("#from", Select).value = ANOTHER
            await pilot.pause()

        form.query_one(f"#{name}").focus()
        await pilot.press("x")

        for keeps in ("escape", "n", "enter"):
            await pilot.press("escape")
            await question_up(pilot, app, KeepScreen)
            await pilot.pause()
            shown = " ".join(drawn(app).split())
            assert "Keep this message?" in shown
            assert "What you wrote is not kept anywhere." in shown
            await pilot.press(keeps)
            await reach(pilot, app, MessageScreen)

        held = (
            form.written
            if name == "text"
            else form.query_one(f"#{name}").value
        )
        assert held == "x"
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, MailScreen)

    assert executes(scene) == 0


# ----------------------------------------------------------------------------
async def test_quitting_asks_from_everywhere(scene):
    """N45. Break: look for a reply's form alone."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app)

        async def asked(key: str, back) -> None:
            await pilot.press(key)
            await question_up(pilot, app, QuitScreen)
            assert "Quit?" in drawn(app)
            await pilot.press("n")
            await settle(pilot, lambda: app.screen is back)

        await asked("ctrl+q", form)
        await review(pilot, app)
        await asked("ctrl+c", app.screen)
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        await asked("q", app.screen)
        app.client._process.kill()
        await awake(pilot, app, StoppedScreen)
        await asked("q", app.screen)
        await pilot.press("q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    # Nothing could be saved once mailctl had stopped (#544).
    assert app.last_words == (
        "Your message was not saved as a draft.\n\n"
        f"To: {ANN}\nSubject: Quote for 40 units\n\nHello Ann"
    )


# ----------------------------------------------------------------------------
async def test_letters_that_are_commands_elsewhere_are_typed(scene):
    """N45, its end."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)

        for name in ("to", "cc", "subject", "text"):
            form.query_one(f"#{name}").focus()
            await pilot.press("q", "c", "1", "question_mark")
            await pilot.pause()
            assert app.screen is form
            held = form.written if name == "text" else value(form, name)
            assert held == "qc1?"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("from_form", [False, True])
@pytest.mark.parametrize("since", ["", "hunter2", "corrected"])
async def test_quitting_prints_a_message_not_sent(scene, from_form, since):
    """N46. Break: print To as it stands in its field."""
    if since and not from_form:
        pytest.skip("the outcome has no field to change")

    messaging(scene, sends=[[NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(
            pilot, app, to=f"Ann Buyer <{ANN}>", cc=BO, text="Hello\n\nyou"
        )

        if from_form:
            await back_to_form(pilot, app)

        if since:
            await put(
                pilot,
                app,
                "to",
                "dee@example.test" if since == "corrected" else since,
            )
            await put(pilot, app, "subject", "Later")

        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        assert words(app.screen, "quit-risks") == (
            "Your message was not sent. Quitting without saving prints it in "
            "the terminal."
        )
        await pilot.press("d")
        await ends(pilot, app)

    later = (
        "To and Cc as mailctl last checked them. Later changes are not "
        "shown.\n"
        if since
        else ""
    )
    assert app.last_words == (
        "Your message was not sent.\n"
        "\n"
        f"{later}"
        f'To: {ANN} "Ann Buyer"\n'
        f"Cc: {BO}\n"
        f"Subject: {'Later' if since else 'Quote for 40 units'}\n"
        "\n"
        "Hello\n\nyou"
    )


# ----------------------------------------------------------------------------
async def test_quitting_prints_who_may_have_it(scene):
    """N46, after a try that may have gone; no line stands for an empty Cc
    or Subject."""
    messaging(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app, subject="")
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    assert re.fullmatch(
        "Your message may have been sent. Ask the recipient before you send "
        "it again.\n"
        rf"The try at \d\d:\d\d may have reached {ANN}\.\n"
        "\n"
        f"To: {ANN}\n"
        "\n"
        "Hello Ann",
        app.last_words,
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kept", [True, False])
async def test_quitting_prints_a_message_sent(scene, kept):
    """N46."""
    messaging(scene, sends=[["sent" if kept else NO_COPY]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app)
        await pilot.press("ctrl+q")
        await ends(pilot, app)

    if kept:
        assert app.last_words == "Your message was sent."

    else:
        first, _, rest = app.last_words.partition("\n")
        assert first == (
            "Your message was sent. A copy may not have been kept, so here "
            "it is:"
        )
        assert rest == (
            f"\nTo: {ANN}\nSubject: Quote for 40 units\n\nHello Ann"
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("which", ["message", "reply"])
async def test_one_sent_is_never_printed_as_not_sent(scene, which):
    """The outcome left with a popup just come over the form, which then
    waits to close. Break: go by the send alone, which the app has let go
    of by then."""
    if which == "message":
        messaging(scene)

    else:
        replying(scene)

    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await (message_sent if which == "message" else sent)(pilot, app)
        form = app.open_form()
        app.screen.action_back()
        app.push_screen(ErrorScreen("Read the filters", "it failed"))
        await settle(pilot, lambda: form.closing is not None)
        assert app.sending is None
        await pilot.press("ctrl+q")
        await ends(pilot, app)

    assert app.last_words == f"Your {which} was sent."


# ----------------------------------------------------------------------------
async def test_what_is_printed_is_safe_for_a_terminal(scene):
    """N65."""
    odd = "a\x1b[31mb\u202ec\x9bd"
    messaging(scene, sends=[[NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, text=odd)
        form.query_one("#subject").put(odd)
        form.query_one("#to").put(f'"{odd}" <{ANN}>')
        await pilot.pause()
        await review(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    assert app.last_words.count("a\\x1b[31mb\\u202ec\\x9bd") == 3
    assert not set("\x1b\u202e\x9b") & set(app.last_words)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("which", ["message", "reply"])
async def test_a_try_that_may_have_gone_is_told_of_first(scene, which):
    """N61, on both. Break: go by the last try alone."""
    if which == "message":
        messaging(scene, sends=[[MAYBE], [NOT_SENT]])

    else:
        replying(scene, sends=[[MAYBE], [NOT_SENT]])

    form_class = MessageScreen if which == "message" else ReplyScreen
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if which == "message":
            await message_sent(pilot, app)

        else:
            await sent(pilot, app)

        await pilot.press("escape")
        await reach(pilot, app, form_class)
        await review(pilot, app)
        await pilot.press("Y")
        assert title(await over(pilot, app)) == "Not sent"

        for back in (ReviewScreen, form_class):
            await reach(pilot, app, back)
            await pilot.press("ctrl+q")
            await question_up(pilot, app, QuitScreen)
            asked = words(app.screen, "quit-risks")
            assert asked.startswith(f"Your {which} may have been sent.")
            assert "was not sent" not in asked
            await pilot.press("n")
            await reach(pilot, app, back)
            await pilot.press("escape")

        await question_up(pilot, app, KeepScreen)
        await pilot.pause()
        shown = unframed(app)
        assert "may have been sent." in shown
        assert "the only record of it." in shown
        assert "was not sent" not in shown.partition("Keep this")[2]
        await pilot.press("n")
        await reach(pilot, app, form_class)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    assert app.last_words.startswith(f"Your {which} may have been sent.")
    assert "was not sent" not in app.last_words

    if which == "message":
        assert f"may have reached {ANN}." in app.last_words

    else:
        assert "An earlier reply, at " in app.last_words


# ----------------------------------------------------------------------------
async def test_an_emptied_form_that_was_tried_is_asked_about(scene):
    """5.6: the last thing known of a try is not lost at one key."""
    messaging(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_sent(pilot, app)
        form = await back_to_form(pilot, app)

        for name in ("to", "subject"):
            await put(pilot, app, name, "")

        form.query_one(ReplyText).text = ""
        await pilot.pause()
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)


# ----------------------------------------------------------------------------
async def test_the_question_closes_once_it_is_known(scene):
    """N63."""
    messaging(scene, sends=[["hold", "sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        assert "Your message is being sent." in words(app.screen, "quit-risks")
        await pilot.press("ctrl+q", "ctrl+q")
        await question_up(pilot, app, QuitScreen)
        scene.release()
        await settle(pilot, lambda: app.screen is screen)
        assert title(await over(pilot, app)) == "Message sent"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("released", [True, False])
async def test_quitting_during_the_send(scene, monkeypatch, released):
    """N63, its end."""
    if not released:
        monkeypatch.setattr(client, "CLOSE_WRITE", 0.2)

    messaging(scene, sends=[["hold", "sent"]], hold_deaf=True)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        type_fast(app, "y")

        if released:
            await asyncio.sleep(0.3)
            scene.release()

        await ends(pilot, app)

    if released:
        assert app.last_words == "Your message was sent."

    else:
        assert app.last_words.startswith("Your message may have been sent.")
        assert f"To: {ANN}" in app.last_words


# ----------------------------------------------------------------------------
async def test_quitting_from_the_review_sends_nothing(scene):
    """N64."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_reviewed(pilot, app)
        type_fast(app, "ctrl+q", "y")
        await question_up(pilot, app, QuitScreen)
        assert executes(scene) == 0
        await pilot.press("d")
        await ends(pilot, app)

    assert executes(scene) == 0


# ############################################################################
# mailctl ending, another section, and Mail's own errors
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_form_outlives_mailctl(scene):
    """N47."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, cc=BO)
        form.query_one("#from", Select).value = SALES
        await pilot.pause()
        app.client._process.kill()
        await awake(pilot, app, StoppedScreen)
        assert words(app.screen, "stands") == (
            "Your message is still open, and what you wrote is kept until "
            "you quit."
        )
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is form and app.started)
        assert form.sender == SALES
        assert [value(form, each) for each in ("to", "cc", "subject")] == [
            ANN,
            BO,
            "Quote for 40 units",
        ]
        assert form.written == "Hello Ann"
        await review(pilot, app)
        assert scene.params(PLAN)[-1]["from"] == SALES


# ----------------------------------------------------------------------------
async def test_another_section_and_back(scene):
    """N72."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, cc=BO)
        form.query_one("#cc").focus()
        await pilot.pause()
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        await pilot.press("1")
        await settle(pilot, lambda: app.screen is form)
        assert form.focused.id == "cc"
        assert value(form, "to") == ANN and value(form, "cc") == BO
        assert form.written == "Hello Ann"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("where", "key"),
    [("form", "U"), ("form", "f"), ("review", ""), ("reply", "")],
)
async def test_an_error_of_mails_waits_for_the_form(scene, key, where):
    """N62. Break: open it over the form, where the keys typed would go to
    it.

    The stub answers one request at a time, as mailctl does, so where the
    form asks for something of its own the refusal comes by the method that
    a mark's comes by."""
    method = "mail.mark.execute"
    holds: Any = {} if where != "form" else {"hold": method, "refuse": method}
    mail_of(
        scene,
        refusal_message="the flag could not be kept",
        account=account(),
        **holds,
    )
    held = json.loads(scene.path.read_text(encoding="utf-8"))
    held["capabilities"] = {**held["capabilities"], "send": True}

    if where == "reply":
        held["reply"] = start()

    scene.write(**held)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        mail = await ready(pilot, app)

        if holds:
            await pilot.press(key)
            await settle(pilot, lambda: scene.seen().get("held") == method)

        if where == "reply":
            form = await form_open(pilot, app)

        else:
            form = await message_open(pilot, app)
            await fill_in(pilot, app, to="ann")

        if where == "review":
            await put(pilot, app, "to", ANN)
            await review(pilot, app)

        else:
            form.query_one("#to").focus()

        front = app.screen

        if holds:
            scene.release()

        else:
            refusal = {"message": "the flag could not be kept", "code": "x"}
            mail.failed(
                ApiError(1, refusal["message"], {"error": refusal}),
                "Mark",
                "Couldn't mark it",
            )

        await settle(pilot, lambda: bool(app.owed))
        await pilot.pause(0.1)
        assert app.screen is front

        if where != "review":
            before = form.value("to")
            await pilot.press("end", "x", "y")
            await pilot.pause()
            assert form.value("to") == f"{before}xy"

        if where == "review":
            await pilot.press("escape")
            await settle(pilot, lambda: app.screen is form)
            await pilot.pause(0.1)
            assert app.screen is form

        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        assert "the flag could not be kept" in " ".join(drawn(app).split())
        await pilot.press("escape")
        await idle(pilot, app)


# ----------------------------------------------------------------------------
def deleted_in_part(app) -> None:
    """Mail told that a delete stopped part way."""
    said = {"message": "3 of 9 were deleted", "code": "x"}
    app.mail_screen().remove_failed(
        ApiError(1, said["message"], {"error": said}), "delete_listed", False
    )


# ----------------------------------------------------------------------------
def mark_refused(app) -> None:
    said = {"message": "the flag could not be kept", "code": "x"}
    app.mail_screen().failed(
        ApiError(1, said["message"], {"error": said}),
        "Mark",
        "Couldn't mark it",
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("tried", [False, True])
async def test_quitting_prints_a_change_that_failed(scene, tried):
    """N75. Break: print of the message alone; or a mark's error too."""
    messaging(scene, sends=[[NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if tried:
            await message_sent(pilot, app)

        else:
            await message_open(pilot, app)
            await fill_in(pilot, app)

        front = app.screen
        mark_refused(app)
        deleted_in_part(app)
        await pilot.pause(0.1)
        assert app.screen is front
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.press("d")
        await ends(pilot, app)

    first, _, rest = app.last_words.partition("\n\n")
    assert first == (
        "Couldn't delete them: mailctl refused: 3 of 9 were deleted"
    )
    assert rest.startswith("Your message was not sent.") is tried
    assert "flag" not in app.last_words


# ----------------------------------------------------------------------------
async def test_a_change_that_failed_as_a_mark_did_is_kept(scene):
    """N75: two errors with the same words are one popup, but only the
    change's is printed."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        mail = app.mail_screen()
        said = {"message": "the server said no", "code": "x"}
        exc = ApiError(1, said["message"], {"error": said})
        mail.failed(exc, "Mark", "Couldn't mark it")
        mail.remove_failed(exc, "delete", False)
        assert len(app.owed) == 1
        await pilot.press("ctrl+q")
        await ends(pilot, app)

    assert app.last_words == (
        "Couldn't delete it: mailctl refused: the server said no"
    )


# ----------------------------------------------------------------------------
async def test_quitting_over_a_menu_prints_a_delete_that_failed(scene):
    """N75, by keys: the popup waits for the menu, and quitting comes
    first."""
    method = "mail.delete.execute"
    test_delete.scenery(
        scene,
        hold=method,
        refuse=method,
        refusal_message="the folder is locked",
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await test_delete.start(pilot, app)
        await pilot.press("delete")
        await settle(pilot, lambda: scene.seen().get("held") == method)
        await reach(pilot, app, MailScreen)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        scene.release()
        await settle(pilot, lambda: bool(app.owed))
        await pilot.press("ctrl+q")
        await ends(pilot, app)

    assert app.last_words == (
        "Couldn't delete it: mailctl refused: the folder is locked"
    )


# ----------------------------------------------------------------------------
async def test_a_change_that_failed_outlives_mailctl(scene):
    """N75. Break: drop every error held as mailctl stops."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        mark_refused(app)
        deleted_in_part(app)
        app.client._process.kill()
        await awake(pilot, app, StoppedScreen)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: app.screen is form and app.started)
        await pilot.press("escape")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        assert "3 of 9 were deleted" in unframed(app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause()
        assert app.owed == []


# ----------------------------------------------------------------------------
async def test_a_password_for_a_mark_comes_over_the_form(scene):
    """N62, its end."""
    mail_of(
        scene,
        account=account(),
        password_sha256=digest(SECRET),
        password_on=["mail.mark.execute"],
    )
    held = json.loads(scene.path.read_text(encoding="utf-8"))
    held["capabilities"] = {**held["capabilities"], "send": True}
    scene.write(**held)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        type_fast(app, "U", "c")
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*SECRET, "enter")
        await reach(pilot, app, MessageScreen)
        await settle(pilot, lambda: app.screen.filled)
        assert app.screen.focused.id == "to"
        assert value(app.screen, "to") == ""


# ############################################################################
# The user's own editor
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("which", "name"),
    [
        *(("message", x) for x in ("to", "cc", "subject", "from-other")),
        *(("reply", x) for x in ("to", "cc", "from-other")),
    ],
)
async def test_ctrl_e_opens_the_editor_from_a_field(
    scene, monkeypatch, which, name
):
    """On both forms. Break: leave the field its own Ctrl+E, which goes to
    the end of the line."""
    asked = []
    monkeypatch.setenv("VISUAL", "vi")
    monkeypatch.setattr(editor, "edit", asked.append)

    if which == "message":
        messaging(scene)

    else:
        replying(scene)

    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await (message_open if which == "message" else form_open)(
            pilot, app
        )

        if name == "from-other":
            form.query_one("#from", Select).value = ANOTHER
            await pilot.pause()

        await put(pilot, app, name, "ann")
        field = form.query_one(f"#{name}")
        await pilot.press("home", "ctrl+e")
        await pilot.pause()
        assert asked == [form]
        assert field.cursor_position == 0
        await pilot.press("end")
        assert field.cursor_position == 3


# ----------------------------------------------------------------------------
async def test_the_editor_from_an_empty_box(scene, scripted, tmp_path):
    """N21."""
    files = scripted(
        f'cp "$1" {tmp_path}/was\n'
        f'echo "$1" > {tmp_path}/name\n'
        f'stat -c %a "$1" "$(dirname "$1")" > {tmp_path}/modes\n'
        f'[ -e {tmp_path}/then ] && cat {tmp_path}/then > "$1"\n'
        "exit 0"
    )
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, cc=BO, text="")
        await pilot.press("ctrl+e")
        await settle(pilot, lambda: (tmp_path / "modes").exists())
        await pilot.pause(0.2)
        assert app.screen is form
        assert form.note_words == ""
        assert (tmp_path / "was").read_bytes() == b""
        assert (tmp_path / "modes").read_text().split() == ["600", "700"]
        named = (tmp_path / "name").read_text().strip().split("/")
        assert named[-1] == "message.txt"
        assert named[-2].startswith("mailctl-message-")

        (tmp_path / "then").write_text("Hello\n", encoding="utf-8")
        await pilot.press("ctrl+e")
        await settle(pilot, lambda: form.written.strip() == "Hello")
        assert [value(form, each) for each in ("to", "cc", "subject")] == [
            ANN,
            BO,
            "Quote for 40 units",
        ]

        (tmp_path / "then").write_text("", encoding="utf-8")
        await pilot.press("ctrl+e")
        await reach(pilot, app, EmptyTextScreen)

    assert list(files.iterdir()) == []


# ----------------------------------------------------------------------------
async def test_a_blank_box_left_blank_is_not_asked_about(scene, scripted):
    """Break: ask wherever the editor leaves nothing but blanks."""
    files = scripted('printf "\\n \\n\\n" > "$1"')
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, text="  \n")
        form.query_one("#to").focus()
        await pilot.pause()
        await pilot.press("ctrl+e")
        # Back from the editor, the text has the focus.
        await settle(pilot, lambda: form.focused.id == "text")
        await pilot.pause(0.2)
        assert app.screen is form
        assert form.written == "  \n"
        assert form.note_words == ""

    assert list(files.iterdir()) == []


# ############################################################################
# Room, keys and words
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_whole_way_by_keys(scene):
    """N49."""
    messaging(scene, sends=[[NOT_SENT], [MAYBE], ["sent"]])
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None and app.started)
        tree = app.screen.query_one("#tree")

        for _ in range(6):
            if app.focused is tree:
                break

            await pilot.press("tab")

        assert app.focused is tree
        form = await message_open(pilot, app)
        await pilot.press(*ANN, "tab", *BO, "tab", *"Hi", "tab", *"text")
        seen = []

        for _ in range(8):
            seen.append(form.focused.id)
            await pilot.press("tab")
            await pilot.pause()

        assert seen == [
            "text",
            "review",
            "save",
            "cancel",
            "from",
            "to",
            "cc",
            "subject",
        ]

        for yes, ending in (
            ("y", "Not sent"),
            ("y", "Your message may have been sent"),
            ("Y", "Message sent"),
        ):
            await review(pilot, app)
            await pilot.press(yes)
            assert title(await over(pilot, app)) == ending
            await pilot.press("enter")

            if ending != "Message sent":
                await reach(pilot, app, MessageScreen)

        await reach(pilot, app, MailScreen)
        assert app.focused is tree

    assert scene.params(PLAN)[-1] == {
        "from": "you@example.org",
        "to": [ANN],
        "cc": [BO],
        "subject": "Hi",
        "text": "text",
    }


# ----------------------------------------------------------------------------
@SIZES
async def test_everything_said_at_once_leaves_room(scene, size):
    """N50. Break: let the rows push the part with the focus away."""
    messaging(scene, sends=[[MAYBE], [NOT_SENT]])
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        await message_sent(pilot, app, to=f"{ANN}, {BO}")
        await back_to_form(pilot, app)
        await review(pilot, app)
        await pilot.press("Y")
        await over(pilot, app)
        form = await back_to_form(pilot, app)
        form.query_one("#from", Select).value = SALES
        await put(pilot, app, "to", f"{ANN}, bo")
        await put(pilot, app, "cc", "dee")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "cc" in form.refused)
        await pilot.pause(0.2)
        assert "can't be read" in words(form, "to-says")
        assert "can't be read" in words(form, "cc-says")
        assert "last try was not sent" in words(form, "reply-earlier")
        assert form.query_one(ReplyText).size.height >= 3

        for name in ("to", "cc", "subject", "text", "from"):
            part_of = form.query_one(f"#{name}")
            part_of.focus()
            await pilot.pause(0.2)
            assert seen_of(app, part_of).height == (
                part_of.size.height if name != "from" else 1
            ), name

        assert seen_of(app, form.query_one("#reply-actions")).height


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("name", ["to", "cc", "subject", "text", "from"])
@pytest.mark.parametrize("over_it", ["menu", "resized"])
async def test_the_focus_stays_in_sight_on_coming_back(
    scene, size, name, over_it
):
    """The form back in front, or its rows laid out again."""
    messaging(scene, sends=[[MAYBE]])
    app: Any = scene.app()

    async with app.run_test(
        size=(120, 40) if over_it == "resized" else size
    ) as pilot:
        await message_sent(pilot, app, to=f"{ANN}, {BO}")
        form = await back_to_form(pilot, app)
        await put(pilot, app, "to", "bad")
        await put(pilot, app, "cc", "bad")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "cc" in form.refused)
        widget = form.query_one(f"#{name}")
        widget.focus()
        await pilot.pause()

        if over_it == "resized":
            await pilot.resize_terminal(*size)

        else:
            await pilot.press("f10")
            await settle(pilot, lambda: app.screen is not form)
            await pilot.press("escape")
            await settle(pilot, lambda: app.screen is form)

        await pilot.pause(0.2)
        assert form.focused is widget
        assert seen_of(app, widget).height >= (3 if name == "text" else 1)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("which", "name"), [("message", "subject"), ("reply", "to-all")]
)
async def test_the_focus_stays_in_sight_as_the_screen_gets_lower(
    scene, which, name
):
    """The form is taller than the screen at both sizes, so nothing of it is
    laid out anew. Break: go by the part's place in the form alone."""
    sends: Any = [[MAYBE], [NOT_SENT]]

    if which == "message":
        messaging(scene, sends=sends)

    else:
        replying(scene, sends=sends)

    app: Any = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        if which == "message":
            await message_sent(pilot, app, to=f"{ANN}, {BO}")
            form = await back_to_form(pilot, app)

        else:
            await sent(pilot, app)
            await pilot.press("escape")
            await reach(pilot, app, ReplyScreen)
            form = app.screen

        await write(pilot, app, "a line\n" * 30)
        await put(pilot, app, "to", "bad")
        await put(pilot, app, "cc", "bad")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "cc" in form.refused)
        widget = form.query_one(f"#{name}")
        widget.focus()
        await pilot.pause(0.2)
        assert seen_of(app, widget).height == 1
        await pilot.resize_terminal(60, 13)
        await pilot.pause(0.2)
        assert form.focused is widget
        assert seen_of(app, widget).height == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("which", ["message", "reply"])
@pytest.mark.parametrize(
    "step",
    [
        "sent",
        MAYBE,
        failed("sender_refused"),
        failed("connection_failed", fields={"login_sent": True}),
    ],
)
async def test_every_button_is_whole(scene, which, step):
    """N51, on both. Break: give each button its usual least width."""
    given: dict[str, Any] = {"sends": [[step]]}

    if which == "message":
        messaging(scene, **given)

    else:
        replying(scene, **given)

    app: Any = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        if which == "message":
            await message_reviewed(pilot, app)

        else:
            await form_open(pilot, app)
            await write(pilot, app, "Hello")
            await review(pilot, app)

        for _ in range(2):
            await pilot.pause()
            shown = drawn(app)
            buttons = [
                each
                for each in app.screen.query(Button)
                if each.display and each.parent.id == "review-actions"
            ]
            assert buttons

            for each in buttons:
                assert str(each.label) in shown
                assert seen_of(app, each) == each.region

            if app.screen.state == ReviewScreen.REVIEW:
                await pilot.press("y")
                await over(pilot, app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", [new.MESSAGE, reply.REPLY])
def test_what_the_status_line_says_fits_60_columns(kind):
    """Its row has 58. Break: a longer line for any outcome."""
    said = [f"y: {kind.needs_shift}", f"Esc: {kind.cannot_stop}"]

    for outcome in reply.Outcome:
        for maybe in (False, True):
            past = new.Tries() if kind is new.MESSAGE else reply.Past()
            sending = replysend.Sending("p-1", {}, past, kind)
            past.note(
                reply.Outcome.MAYBE if maybe else reply.Outcome.SENT,
                False,
                "14:02",
                [ANN],
            )
            sending.earlier = ["an earlier one"]
            sending.outcome = outcome
            said += [sending.afterwards(), f"{sending.in_a_line()}; Mail "]

    assert [each for each in said if len(each) > 58] == []
    assert any(each.startswith("May have been sent") for each in said)


# ----------------------------------------------------------------------------
async def test_the_small_screens_questions(scene):
    """N52."""
    messaging(
        scene,
        sends=[
            ["prompt"],
            [MAYBE],
            ["hold", "sent", "prompt"],
        ],
        password_sha256=digest(SECRET),
        password_on=[],
    )
    app: Any = scene.app()

    def whole(*each_of: str) -> None:
        shown = unframed(app)

        for each in each_of:
            assert each in shown, shown

    async def both_questions(discard: str, ask: str) -> None:
        for key, screen, says in (
            ("escape", KeepScreen, (discard, "Discard d")),
            ("ctrl+q", QuitScreen, (ask, "Quit without saving d")),
        ):
            await pilot.press(key)
            await question_up(pilot, app, screen)
            await pilot.pause()
            whole(*says)
            await pilot.press("n")
            await reach(pilot, app, MessageScreen)

    async with app.run_test(size=(40, 15)) as pilot:
        await message_open(pilot, app)
        await fill_in(pilot, app)
        kept = "What you wrote is not kept anywhere."
        await both_questions(kept, kept)
        await review(pilot, app)
        await pilot.press("y")
        await reach(pilot, app, PasswordScreen)
        await pilot.pause()
        whole(
            "The message is not sent yet. Sending it needs the password.",
        )
        assert app.screen.query_one("#password-keys").region.bottom <= 15
        await pilot.press("escape")
        await reach(pilot, app, ReviewScreen)
        await over(pilot, app)
        await back_to_form(pilot, app)
        await both_questions(
            "Your message was not sent. It is lost if you discard it.",
            "Your message was not sent. Quitting without saving prints it in "
            "the terminal.",
        )
        await review(pilot, app)
        await pilot.press("y")
        await over(pilot, app)
        await back_to_form(pilot, app)
        await both_questions(
            "This message may have been sent. What is here may be the only "
            "record of it.",
            "Your message may have been sent. Quitting without saving "
            "prints it in the "
            "terminal.",
        )
        await review(pilot, app)
        await pilot.press("Y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.pause()
        whole(
            "Your message is being sent. If you quit now, you may never "
            "know whether it was sent."
        )
        await pilot.press("n")
        await reach(pilot, app, ReviewScreen)
        scene.release()
        await reach(pilot, app, PasswordScreen)
        await pilot.pause()
        whole("Message sent. The password is only to keep a copy.")
        await pilot.press("ctrl+q")
        await question_up(pilot, app, QuitScreen)
        await pilot.pause()
        whole(
            "The message was sent, but its copy may not be kept if you "
            "quit now."
        )


# ----------------------------------------------------------------------------
async def test_a_message_through_the_real_api(tmp_path):
    """N55."""
    app: Any = real_api(tmp_path)
    state = tmp_path / "state.json"

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS, "enter")
        await settle(pilot, lambda: app.folders is not None)
        await message_open(pilot, app)
        await fill_in(
            pilot,
            app,
            to=f"Ann Buyer <{ANN}>, dee@example.test",
            cc=f"{BO}, {ANN}",
            text="Could you quote 40 units?",
        )
        await review(pilot, app)
        shown = words(app.screen, "review-rows")
        assert f"Cc {BO} Subject Quote for 40 units" in shown
        await pilot.press("y")
        screen = await over(pilot, app)
        assert title(screen) == "Message sent"
        assert "!" not in words(screen, "review-rows")
        assert "again" not in words(screen, "review-rows")

    message = json.loads(state.read_text(encoding="utf-8"))["smtp_sent"]
    assert len(message) == 1
    text = json.dumps(message[0])
    assert f"To: Ann Buyer <{ANN}>, dee@example.test" in text
    assert f"Cc: {BO}" in text
    assert "Subject: Quote for 40 units" in text
    assert text.count("Could you quote 40 units?") == 1


# ----------------------------------------------------------------------------
async def test_the_real_api_refuses_as_the_stub_does(tmp_path):
    """The places of what cannot be read, and an empty subject."""
    app: Any = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS, "enter")
        await settle(pilot, lambda: app.folders is not None)
        form = await message_open(pilot, app)
        await fill_in(pilot, app, to=f"{ANN}, nobody", cc="b@d@d", subject="")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "cc" in form.refused)
        assert "2nd address in To" in words(form, "to-says")
        assert "Cc" in words(form, "cc-says")
        await put(pilot, app, "to", ANN)
        await put(pilot, app, "cc", "")
        await review(pilot, app)
        assert "Subject None ! This message has no subject" in words(
            app.screen, "review-rows"
        )
