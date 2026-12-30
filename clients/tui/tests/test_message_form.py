"""The form of a new message, against the stub: where it is found, what its
fields do, and what it asks mailctl to plan (#542 - a new message). The
numbers are the acceptance checks of ``clients/tui/design/new-message.md``."""

import asyncio
import json
import re
from typing import Any

import pytest
import test_delete
import test_folder_actions
from conftest import SIZE, find, opened, reach, settle
from mailctl_tui import screens, tips
from mailctl_tui.account import AccountScreen
from mailctl_tui.checks import ConnectionCheck
from mailctl_tui.folders import FolderChangeScreen
from mailctl_tui.frame import GatedCommands, MenuScreen, key_map, menu_entries
from mailctl_tui.newmessage import MessageScreen
from mailctl_tui.offer import MAIL
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ANOTHER
from mailctl_tui.replysend import ReviewScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from message_support import (
    ADDRESSES,
    ANN,
    BO,
    HELP,
    PLAN,
    SALES,
    YOU,
    account,
    fill_in,
    message_open,
    messaging,
    paste,
)
from reply_support import (
    choice,
    drawn,
    form_open,
    put,
    read_it,
    replying,
    review,
    value,
    words,
    write,
)
from textual import events
from textual.widgets import Select


# ----------------------------------------------------------------------------
def named(app) -> list[list[str]]:
    """What names a new message in the Message menu, the key map and the
    command list."""
    mail = app.screen

    return [
        [
            entry.command.description
            for entry in menu_entries(app, mail, "Message")
            if "New message" in entry.command.description
        ],
        [
            said
            for _title, found in key_map(app, mail)
            for _keys, said in found
            if "New message" in said
        ],
        [
            item.description
            for item, _target in GatedCommands(mail).entries()
            if item.path == "mail send"
        ],
    ]


# ############################################################################
# Finding it
# ############################################################################


# ----------------------------------------------------------------------------
async def test_it_is_named_everywhere_only_where_offered(scene):
    """N1. Break: offer it whatever ``send`` says."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        assert named(app) == [["New message..."]] * 3

    messaging(scene, capabilities={"mark": True, "send": False})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        assert named(app) == [[], [], []]
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, MailScreen)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "place", ["#tree", "#messages", "#reader", "empty", "none"]
)
async def test_c_opens_it_from_anywhere_in_mail(scene, place):
    """N2."""
    messaging(
        scene,
        **(
            {"listing": {**test_delete.listing(), "messages": []}}
            if place in ("empty", "none")
            else {}
        ),
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if place.startswith("#"):
            await read_it(pilot, app)
            app.screen.query_one(place).focus()
            await pilot.pause()

        elif place == "none":
            await settle(pilot, lambda: app.folders is not None)
            await find(pilot, app, sender="nobody@example.test")

        await message_open(pilot, app)


# ----------------------------------------------------------------------------
async def test_the_other_sections_have_no_such_key(scene):
    """N3."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        assert "New message" not in str(key_map(app, app.screen))
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, FiltersScreen)
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        assert "New message" not in str(key_map(app, app.screen))
        await pilot.press("c")
        await reach(pilot, app, ConnectionCheck)


# ----------------------------------------------------------------------------
async def test_a_message_being_read_is_read_on_the_way_back(scene):
    """N4. Break: leave the read to run, or forget it."""
    messaging(scene, hold="mail.view")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        # The first list's own read: a search here could come before it or
        # after, and only the first read of all is held.
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")
        await message_open(pilot, app)
        await settle(
            pilot, lambda: "$/cancelRequest" in scene.seen()["methods"]
        )
        asked = len(scene.params("mail.view"))
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: len(scene.params("mail.view")) > asked)
        await opened(pilot, app)


# ----------------------------------------------------------------------------
async def test_a_read_about_to_begin_is_dropped(scene, monkeypatch):
    """N4, a moment earlier. Break: stop only a read that has begun, and
    this one runs under the form."""
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 60)
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, MailScreen)
                and app.screen.follow_timer is not None
            ),
        )
        mail = app.screen
        await message_open(pilot, app)
        assert mail.follow_timer is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["delete", "create", "rename"])
async def test_not_while_mail_changes_something(scene, what):
    """N5."""
    can = {"send": True, "mark": True, "folders": True, "delete": True}

    if what == "delete":
        test_delete.scenery(
            scene, hold="mail.delete.execute", account=account()
        )

    else:
        test_folder_actions.scenery(
            scene,
            *(["Lists.GitHub"] if what == "rename" else []),
            hold=f"folder.{what}.execute",
            account=account(),
        )

    held = json.loads(scene.path.read_text(encoding="utf-8"))
    held["capabilities"] = {**held["capabilities"], **can}
    scene.write(**held)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if what == "delete":
            await test_delete.start(pilot, app)
            await pilot.press("delete")

        else:
            await test_folder_actions.on_folder(
                pilot, app, "Lists.GitHub" if what == "rename" else "Lists"
            )
            await test_folder_actions.name_it(
                pilot, app, "e" if what == "rename" else "N", "Code"
            )
            await reach(pilot, app, FolderChangeScreen)
            await pilot.press("y")

        await settle(pilot, lambda: "held" in scene.seen())
        await reach(pilot, app, MailScreen)
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, MailScreen)
        assert (
            "mail or a folder is changing; try again when it's done."
            in app.screen.note_words
        )


# ----------------------------------------------------------------------------
async def test_not_while_the_filter_form_is_about_to_open(scene):
    """N5, its last part."""
    messaging(scene, hold="mail.search", hold_with="like")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        await pilot.press("a")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, MailScreen)
        assert "waiting for mailctl; Esc stops it." in app.screen.note_words


# ----------------------------------------------------------------------------
async def test_a_setting_that_cannot_be_read_is_said_first(scene):
    """N6. Break: open the form, and have the plan refused once the text is
    written."""
    wrong = {
        "message": "send_as holds something that is no address",
        "code": "setting_invalid",
        "fields": {},
    }
    messaging(scene, account=account([], wrong))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        await pilot.press("c")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        shown = " ".join(drawn(app).split())
        assert "New message" in shown
        assert "Couldn't start the message" in shown
        assert "something that is no address" in shown
        assert "send_as" in shown
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        await pilot.pause()
        assert "No mail can be written" in words(app.screen, "send-from")

    assert PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_an_older_mailctl_is_said_on_the_status_line(scene):
    """N7."""
    who = account()
    del who["sending"]
    messaging(scene, account=who)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, MailScreen)
        assert app.screen.note_words == (
            "This mailctl is too old to write mail. Update mailctl."
        )


# ----------------------------------------------------------------------------
async def test_the_message_menu_needs_no_scrolling(scene):
    """N8."""
    replying(scene, account=account())
    app: Any = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await read_it(pilot, app)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        await pilot.pause()
        shown = drawn(app)
        entries = [each.command.description for each in app.screen.entries()]
        assert "New message..." in entries
        assert "Reply as sales@example.com" in entries

        for each in entries:
            assert each in shown


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("wait", [0, 0.005, 0.01, 0.02, 0.03])
@pytest.mark.parametrize("quitting", ["ctrl+q", "ctrl+c"])
async def test_quitting_just_after_c_ends_well(scene, wait, quitting):
    """Break: look for the form's parts before they are there."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        app.post_message(events.Key("c", "c"))
        await asyncio.sleep(wait)
        app.post_message(events.Key(quitting, None))

        for _ in range(1000):
            if not app.is_running:
                break

            await asyncio.sleep(0.01)

    assert app.return_code == 0
    assert app.last_words == ""


# ############################################################################
# The form
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(80, 24), (60, 20)])
async def test_the_form_as_it_opens(scene, size):
    """N9."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        # Once the list's own message is read, Mail asks for nothing more.
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, MailScreen) and bool(app.screen.message)
            ),
        )
        before = scene.seen()["methods"]
        form = await message_open(pilot, app)
        await pilot.pause(0.2)
        assert scene.seen()["methods"] == before
        assert words(form, "reply-title") == "New message"
        assert form.sender == YOU
        assert YOU in drawn(app).split("\n", 1)[1]
        assert [value(form, name) for name in ("to", "cc", "subject")] == [
            "",
            "",
            "",
        ]
        assert form.written == ""
        assert not form.query("#to-all")
        assert form.focused.id == "to"
        assert "addresses, separated by commas" in drawn(app)
        assert form.query_one("#reply-fields").max_scroll_y == 0


# ----------------------------------------------------------------------------
async def test_keys_right_after_c_never_reach_mail(scene):
    """N10. Break: leave the focus on nothing until the form is laid out."""
    replying(scene, account=account())
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        before = scene.seen()["methods"]

        for key in "cdmu":
            app.post_message(events.Key(key, key))

        await reach(pilot, app, MessageScreen)
        await pilot.pause(0.2)
        assert value(app.screen, "to") in ("dmu", "")
        after = scene.seen()["methods"][len(before) :]
        assert not [
            each
            for each in after
            if each.startswith(("mail.delete", "mail.move", "mail.mark"))
        ]


# ----------------------------------------------------------------------------
async def test_from_lists_every_address_with_its_hint(scene):
    """N11."""
    every = [
        *ADDRESSES,
        choice("quiet@example.org", documented="undocumented"),
    ]
    messaging(scene, account=account(every))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        chosen = form.query_one("#from", Select)
        listed = [each[1] for each in chosen._options if each[1]]
        assert [each for each in listed if isinstance(each, str)] == [
            YOU,
            SALES,
            HELP,
            "quiet@example.org",
            ANOTHER,
        ]
        hints = []

        for address in listed[:4]:
            chosen.value = address
            await pilot.pause()
            hints.append(words(form, "from-says"))

        assert len(set(hints)) == 4
        assert "own address" in hints[0]
        assert "may refuse" in hints[1]
        assert "refuses" in hints[2]
        assert not re.search("message|original|reply", " ".join(hints))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("address", [YOU, SALES, HELP, "me@example.test"])
async def test_the_address_chosen_is_the_one_it_goes_from(scene, address):
    """N12."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app)
        chosen = form.query_one("#from", Select)

        if address.startswith("me@"):
            chosen.value = ANOTHER
            await pilot.pause()
            await put(pilot, app, "from-other", address)

        else:
            chosen.value = address
            await pilot.pause()

        await review(pilot, app)
        assert f"From {address}" in words(app.screen, "review-rows")

    assert scene.params(PLAN)[-1]["from"] == address


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("listed", [ADDRESSES[1:], []])
async def test_no_own_address_has_one_chosen_first(scene, listed):
    """N13, and N14 of the field under From."""
    messaging(scene, account=account(listed))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        assert form.sender == ""
        assert form.focused.id == "from"
        await fill_in(pilot, app)
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "choose the address to send from first." in form.note_words
        assert form.focused.id == "from"
        form.query_one("#from", Select).value = ANOTHER
        await pilot.pause()
        form.query_one(ReplyText).focus()
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert form.focused.id == "from-other"

    assert PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("to", "text", "says", "goes_to"),
    [
        ("", "", "nobody is in To.", "to"),
        (ANN, "", "nothing is written yet.", "text"),
        ("", "Hello", "nobody is in To.", "to"),
        (", ", "Hello", "nobody is in To.", "to"),
        (ANN, "\n \n", "nothing is written yet.", "text"),
    ],
)
async def test_what_is_missing_is_named(scene, to, text, says, goes_to):
    """N14."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await put(pilot, app, "to", to)
        await write(pilot, app, text)
        form.query_one("#subject").focus()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.screen is form
        assert says in form.note_words
        assert form.focused.id == goes_to

    assert PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("to", "cc", "asked"),
    [
        (f"Ann <{ANN}>", f"{BO}, cy@example.test", None),
        (f"{ANN},", "", [ANN]),
        (ANN, " ; ", None),
    ],
)
@pytest.mark.parametrize("subject", ["Quote", ""])
async def test_what_the_plan_is_asked(scene, to, cc, asked, subject):
    """N15 and N16."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        await fill_in(pilot, app, to, cc, subject, "Hello\n\nyou")
        await review(pilot, app)

    assert scene.params(PLAN) == [
        {
            "from": YOU,
            "to": asked or [to],
            "cc": [cc] if "@" in cc else [],
            "subject": subject,
            "text": "Hello\n\nyou",
        }
    ]


# ----------------------------------------------------------------------------
async def test_addresses_that_cannot_be_read_are_named_by_place(scene):
    """N17."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, f"{ANN}, hunter2", "hunter3")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "to" in form.refused)
        await pilot.pause()
        assert "2nd address in To" in words(form, "to-says")
        assert "Cc" in words(form, "cc-says")
        assert form.focused.id == "to"
        assert form.query_one("#to").selected_text.strip() == "hunter2"
        said = " ".join(
            [words(form, "to-says"), words(form, "cc-says"), form.note_words]
        )
        assert "hunter" not in said
        assert app.screen is form
        await pilot.press("end", "x")
        await pilot.pause()
        assert "can't be read" not in words(form, "to-says")
        assert "can't be read" in words(form, "cc-says")
        await put(pilot, app, "to", f'"Ann, of sales" <{ANN}>, hunter2')
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "to" in form.refused)
        await pilot.pause()
        assert form.query_one("#to").selected_text == ""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "row", "focus"),
    [
        ("no_recipients", "to-says", "to"),
        ("no_sender", "from-says", "from"),
        ("address_invalid", "from-says", "from"),
        ("text_empty", None, "text"),
        ("setting_invalid", "popup", None),
    ],
)
async def test_a_refused_plan_leaves_the_form(scene, code, row, focus):
    """N18."""
    messaging(
        scene, refuse=PLAN, refusal_code=code, refusal_message="it won't do"
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app, cc=BO)
        await pilot.press("ctrl+s")

        if row == "popup":
            await reach(pilot, app, ErrorScreen)
            await pilot.pause()
            assert "Review the message" in drawn(app)
            assert "Couldn't prepare the review" in drawn(app)
            await pilot.press("escape")
            await reach(pilot, app, MessageScreen)

        else:
            await settle(
                pilot,
                lambda: form.wait is None and form.focused.id == focus,
            )
            await pilot.pause()
            assert (words(form, row) if row else form.note_words) != ""

            if row and code != "no_recipients":
                assert "!" in words(form, row)

            if code == "no_recipients":
                assert "Nobody is in To. Type an address." in words(form, row)

        assert [value(form, name) for name in ("to", "cc", "subject")] == [
            ANN,
            BO,
            "Quote for 40 units",
        ]
        assert form.written == "Hello Ann"


# ----------------------------------------------------------------------------
async def test_the_form_is_held_while_the_plan_is_made(scene):
    """N19, by keys and by the mouse. Break: leave the fields as they are
    while the plan is made."""
    messaging(scene, hold=PLAN)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await fill_in(pilot, app)
        await pilot.press("ctrl+s", *"abc")
        await settle(pilot, lambda: scene.seen().get("held") == PLAN)
        await pilot.press(*"def", "tab", "enter")

        for place in ("#to", "#text", "#review"):
            await pilot.click(place)
            await pilot.press(*"ghi")

        await pilot.press("escape")
        await settle(
            pilot,
            lambda: form.focused is not None and form.focused.id == "text",
        )
        assert app.screen is form
        assert form.written == "Hello Ann"
        assert value(form, "to") == ANN
        assert len(scene.params(PLAN)) == 1


# ----------------------------------------------------------------------------
async def test_no_review_opens_over_a_menu(scene):
    """N19, its second half."""
    messaging(scene, hold=PLAN)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        await fill_in(pilot, app)
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: scene.seen().get("held") == PLAN)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        scene.release()
        await settle(pilot, lambda: "plan.discard" in scene.seen()["methods"])
        assert isinstance(app.screen, MenuScreen)
        await pilot.press("escape")
        await reach(pilot, app, MessageScreen)

    assert not any(isinstance(each, ReviewScreen) for each in app.screen_stack)


ODD = "\x1b[31mred\u202eb\x9bc\u061cd\ufeffe"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("which", ["message", "reply"])
async def test_no_mark_pasted_reaches_the_terminal(scene, which):
    """N20. Break: hold a field's text as it was pasted."""
    if which == "message":
        messaging(scene)

    else:
        replying(scene)

    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if which == "message":
            form = await message_open(pilot, app)
            await fill_in(pilot, app, subject="")
            form.query_one("#subject").focus()
            await pilot.pause()
            await paste(pilot, app, ODD)
            assert form.value("subject") == ODD
            shown = drawn(app)
            assert "\ufffd[31mred\ufffdb\ufffdc\ufffdd\ufffde" in shown
            assert not set("\x1b\u202e\x9b\u061c\ufeff") & set(shown)
            await review(pilot, app)
            assert not set("\x1b\u202e\x9b") & set(drawn(app))
            assert scene.params(PLAN)[-1]["subject"] == ODD

        else:
            form = await form_open(pilot, app)
            await put(pilot, app, "to", "")
            await paste(pilot, app, ODD)
            assert form.value("to") == ODD
            assert "\ufffd[31mred\ufffdb" in drawn(app)
            assert not set("\x1b\u202e\x9b") & set(drawn(app))


# ----------------------------------------------------------------------------
async def test_a_copy_from_a_field_is_what_was_written(scene):
    """Break: copy the stand-ins."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        field = form.query_one("#subject")
        field.focus()
        await paste(pilot, app, ODD)
        field.select_all()
        assert field.selected_text == ODD
        await pilot.press("ctrl+x")
        await pilot.pause()
        assert field.written == ""
        assert app.clipboard == ODD
        await pilot.press("ctrl+v")
        await pilot.pause()
        assert field.written == ODD


# ############################################################################
# Pasting
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("which", ["message", "reply"])
@pytest.mark.parametrize("name", ["to", "cc"])
@pytest.mark.parametrize(
    "between", ["\n", "\r\n", "\r", "\n\n", ",\n", " ;\r\n , "]
)
async def test_every_line_pasted_is_taken(scene, which, name, between):
    """N57, on both forms. Break: take the first line alone."""
    if which == "message":
        messaging(scene)

    else:
        replying(scene, account=account())

    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        if which == "message":
            form = await message_open(pilot, app)
            await fill_in(pilot, app)

        else:
            form = await form_open(pilot, app)
            await write(pilot, app, "Hello")

        await put(pilot, app, name, "")
        await paste(pilot, app, f"{ANN}{between}{BO}")
        assert value(form, name) == f"{ANN}, {BO}"
        await review(pilot, app)

    asked = scene.params(PLAN if which == "message" else "mail.reply.plan")
    assert asked[-1][name] == [f"{ANN}, {BO}"]


# ----------------------------------------------------------------------------
async def test_a_subject_pasted_on_two_lines_is_one(scene):
    """N58."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        await put(pilot, app, "subject", "")
        await paste(pilot, app, "Quote for \n  40 units; soon,\r\nplease")
        assert value(form, "subject") == "Quote for 40 units; soon, please"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["to", "cc", "subject", "from-other"])
async def test_a_paste_goes_where_the_cursor_is(scene, name):
    """N59. Break: drop what follows a line break at the start."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)

        if name == "from-other":
            form.query_one("#from", Select).value = ANOTHER
            await pilot.pause()

        await put(pilot, app, name, "")
        field = form.query_one(f"#{name}")
        await paste(pilot, app, "\n")
        assert field.written == ""
        await paste(pilot, app, "\r\nabcd\n")
        assert field.written == "abcd"
        field.cursor_position = 2
        await paste(pilot, app, "\nXY\n")
        assert field.written == "abXYcd"
        assert field.cursor_position == 4
        field.selection = type(field.selection)(1, 5)
        await paste(pilot, app, "Z")
        assert field.written == "aZd"


# ----------------------------------------------------------------------------
async def test_the_first_letter_typed_is_in_to(scene):
    """2.1: the focus is in To at once, and Enter goes from field to
    field, from Subject to the text."""
    messaging(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)
        seen = []

        for _ in range(3):
            await pilot.press("q", "enter")
            await pilot.pause()
            seen.append(form.focused.id)

        assert seen == ["cc", "subject", "text"]
        assert [value(form, each) for each in ("to", "cc", "subject")] == [
            "q",
            "q",
            "q",
        ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "pane", [tips.TREE_PANE, tips.LIST_PANE, tips.READER_PANE]
)
def test_the_tip_comes_round_in_every_pane(pane):
    """N73, and N1's. Break: put the tip in one pane's list."""
    for send in (True, False):
        here = tips.Here(MAIL, pane, capabilities={"send": send})
        said = [
            tip.text()
            for name in here.lists()[:2]
            for tip in tips.LISTS[name or ""]
            if here.allows(tip)
        ]
        assert ("Tip: c writes a new message." in said) is send
