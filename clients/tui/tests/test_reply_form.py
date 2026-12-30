"""The reply form, against the stub: how it opens, what its fields do,
and what it asks mailctl to plan (#540 - reply). The numbers are the
acceptance checks of ``clients/tui/design/reply.md``."""

from typing import Any

import pytest
from conftest import SIZE, find, keep_settings, reach, settle
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.frame import GatedCommands, MenuScreen, key_map, menu_entries
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replybox import ReplyText
from mailctl_tui.replyform import ANOTHER, ReplyScreen
from mailctl_tui.replysend import ReviewScreen
from mailctl_tui.screens import MailScreen
from reply_support import (
    ALIAS,
    ANN,
    BO,
    MAILBOX,
    OWN,
    QUOTE,
    SENT_TO,
    choice,
    drawn,
    filled,
    form_open,
    message,
    people,
    put,
    question_up,
    read_it,
    replying,
    review,
    reviewed,
    rows,
    start,
    value,
    words,
    write,
)
from textual.widgets import Select, Static

PLAN = "mail.reply.plan"


# ----------------------------------------------------------------------------
def replies_named(app) -> list[list[str]]:
    """What names replying in the Message menu, the key map, the command
    list, and the tips."""
    mail = app.screen
    provider = GatedCommands(mail)

    return [
        [
            entry.command.description
            for entry in menu_entries(app, mail, "Message")
            if "eply" in entry.command.description
        ],
        [
            words
            for _title, rows in key_map(app, mail)
            for _keys, words in rows
            if "eply" in words
        ],
        [
            item.description
            for item, _target in provider.entries()
            if (item.path or "").startswith("mail reply")
        ],
    ]


# ----------------------------------------------------------------------------
async def test_replying_is_named_everywhere_only_where_offered(scene):
    """Check 1."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)

        for named in replies_named(app):
            assert named == [
                "Reply...",
                "Reply to all...",
                f"Reply as {ALIAS}",
            ]

    replying(scene, capabilities={"mark": True, "send": False})
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        assert replies_named(app) == [[], [], []]
        assert "Sent to:" in rows(app.screen, "headers")
        assert "replies from it" not in rows(app.screen, "headers")
        await pilot.press("r", "R", "A")
        await pilot.pause()
        assert isinstance(app.screen, MailScreen)

    assert "mail.reply.start" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sent_to", "why"),
    [
        (
            [{"address": OWN, "own": True, "header": "Delivered-To"}],
            "own address",
        ),
        ([], "no header"),
        ([{"address": OWN, "own": True, "header": None}], "no header"),
    ],
)
async def test_a_says_why_it_is_not_offered(scene, sent_to, why):
    """Check 2; and check 3, that such a message has no "Sent to"."""
    # The note that it was marked read would come over what is said here.
    keep_settings(mark_read_after="never")
    replying(scene, message=message(sent_to))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)

        for named in replies_named(app):
            assert named == ["Reply...", "Reply to all..."]

        await pilot.press("A")
        await pilot.pause()
        assert isinstance(app.screen, MailScreen)
        assert why in app.screen.note_words
        assert "r replies" in app.screen.note_words
        assert "Sent to:" not in rows(app.screen, "headers")


# ----------------------------------------------------------------------------
async def test_the_message_says_where_it_was_sent(scene):
    """Check 3."""
    other = {"address": "x@example.org", "own": False, "header": "X-To"}
    first = {"address": ALIAS, "own": False, "header": "Delivered-To"}
    replying(scene, message=message([first, other]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        lines = [
            line
            for line in rows(app.screen, "headers").splitlines()
            if line.startswith("Sent to:")
        ]
        assert ALIAS in lines[0] and "(Delivered-To)" in lines[0]
        assert "A replies from it" in lines[0]
        assert "x@example.org (X-To)" in lines[1]
        assert "A replies" not in lines[1]


# ----------------------------------------------------------------------------
async def test_the_folder_tree_answers_no_message(scene):
    """Check 4, the tree."""
    # The note that it was marked read would come over what is said here.
    keep_settings(mark_read_after="never")
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        app.screen.query_one("#tree").focus()
        await pilot.pause()

        for key in ("r", "R", "A"):
            await pilot.press(key)
            await pilot.pause()
            assert isinstance(app.screen, MailScreen)
            assert "Tab goes to the list" in app.screen.note_words


# ----------------------------------------------------------------------------
async def test_a_message_being_read_is_not_answered(scene):
    """Check 4, the message on its way."""
    replying(scene, hold="mail.view")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await find(pilot, app)
        await pilot.press("enter")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")
        app.screen.query_one("#messages").focus()
        await pilot.pause()

        for key in ("r", "A"):
            await pilot.press(key)
            await pilot.pause()
            assert isinstance(app.screen, MailScreen)
            assert "still being read" in app.screen.note_words

        scene.release()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "sender", "ticked", "cc"),
    [
        ("r", OWN, False, ""),
        ("R", OWN, True, "bo@shop.example"),
        ("A", ALIAS, False, ""),
    ],
)
async def test_the_three_ways_to_start(scene, key, sender, ticked, cc):
    """Check 5."""
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, key)
        box = form.query_one(ReplyText)
        assert form.sender == sender
        assert form.ticked is ticked
        assert value(form, "cc") == cc
        assert box.written == "\n\n" + QUOTE
        assert box.cursor_location == (0, 0)
        assert form.focused is box
        assert "F10" in form.prompt_words


# ----------------------------------------------------------------------------
async def test_keys_typed_as_it_opens_reach_nothing(scene):
    """Check 6."""
    replying(scene, hold="mail.reply.start")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        # Opening the message marks it read, which no key here did.
        await settle(
            pilot, lambda: "mail.mark.execute" in scene.seen()["methods"]
        )
        await pilot.press("r")
        await reach(pilot, app, ReplyScreen)
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.reply.start"
        )
        before = len(scene.seen()["methods"])
        await pilot.press(*"dmuq?1", "delete", "tab", "enter")
        assert isinstance(app.screen, ReplyScreen)
        scene.release()
        await filled(pilot, app)
        assert app.screen.query_one(ReplyText).written == "\n\n" + QUOTE

    changed = ("mail.move", "mail.delete", "mail.mark")
    assert not [
        each
        for each in scene.seen()["methods"][before:]
        if each.startswith(changed)
    ]


# ----------------------------------------------------------------------------
async def test_escape_stops_the_opening(scene):
    """Check 6, Escape."""
    replying(scene, hold="mail.reply.start")
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        await pilot.press("r")
        await reach(pilot, app, ReplyScreen)
        await settle(
            pilot, lambda: scene.seen().get("held") == "mail.reply.start"
        )
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await settle(
            pilot,
            lambda: scene.seen()["methods"].count("$/cancelRequest") == 1,
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("folder_gone", "that folder is gone"),
        ("setting_invalid", "send_as"),
    ],
)
async def test_a_start_refused_is_said_over_the_message(scene, code, expected):
    """Checks 6 and 75."""
    replying(
        scene,
        refuse="mail.reply.start",
        refusal_code=code,
        refusal_message="that folder is gone",
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        await pilot.press("r")
        await reach(pilot, app, ErrorScreen)
        said = " ".join(rows(app.screen, "error-why").split())
        said += " ".join(rows(app.screen, "error-then").split())
        assert "that folder is gone" in said
        assert expected in said

        if code == "setting_invalid":
            assert "start the TUI again" in said

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def test_an_older_mailctl_is_said_on_the_status_line(scene):
    """Check 75, a method not known."""
    replying(scene)
    changed = {"capabilities": {"send": True}, "message": message()}
    scene.flow(**changed)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await read_it(pilot, app)
        await pilot.press("r")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, MailScreen)
                and "too old" in app.screen.note_words
            ),
        )


# ----------------------------------------------------------------------------
async def test_from_lists_every_address_and_hints(scene):
    """Check 7."""
    documented = ("allowed", "needs_host_setting", "not_allowed", "")
    choices = [
        choice(f"a{number}@example.org", documented=each or "undocumented")
        for number, each in enumerate(documented)
    ]
    replying(scene, start(from_choices=[*choices, SENT_TO, MAILBOX]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        select = form.query_one("#from", Select)
        assert [key for key, _, _ in select.entries] == [
            *(each["address"] for each in choices),
            ALIAS,
            OWN,
            ANOTHER,
        ]
        assert "Delivered-To" in select.entries[4][2]
        hints = set()

        for each in choices:
            select.value = each["address"]
            await pilot.pause()
            hints.add(words(form, "from-says"))

        assert len(hints) == 4
        select.value = choices[2]["address"]
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert app.screen.source()["documented"] == "not_allowed"


# ----------------------------------------------------------------------------
async def test_an_address_typed_is_the_one_it_goes_from(scene):
    """Check 8; and check 70, that it leaves Cc while it is the sender."""
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        form.query_one("#from", Select).value = ANOTHER
        await settle(pilot, lambda: form.focused.id == "from-other")
        await put(pilot, app, "from-other", "BO@shop.example")
        assert value(form, "cc") == "bo@shop.example"
        await pilot.press("tab")
        await pilot.pause()
        assert value(form, "cc") == ""
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert scene.params(PLAN)[-1]["from"] == "BO@shop.example"
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        form.query_one("#from", Select).value = OWN
        await settle(pilot, lambda: value(form, "cc") == "bo@shop.example")
        await put(pilot, app, "cc", "bo@shop.example, cy@shop.example")
        form.query_one("#from", Select).value = ANOTHER
        await settle(pilot, lambda: value(form, "cc") == "cy@shop.example")


# ----------------------------------------------------------------------------
async def test_nothing_written_is_not_planned(scene):
    """Check 9."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        box = form.query_one(ReplyText)

        for text in ("\n\n" + QUOTE, "\n \n\n" + QUOTE + "\n\n", "", " \n "):
            box.put(text)
            await pilot.pause()
            form.query_one("#to").focus()
            await pilot.pause()
            await pilot.press("ctrl+s")
            await settle(pilot, lambda: form.focused is box)
            assert "nothing is written" in form.note_words

    assert PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_what_the_plan_is_asked(scene):
    """Check 10."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        await pilot.press(*"Hello")
        await review(pilot, app)

    assert scene.params(PLAN) == [
        {
            "uid": 41,
            "folder": "INBOX.Lists",
            "uidvalidity": 1700,
            "text": "Hello\n\n" + QUOTE,
            "quote": False,
            "from": OWN,
            "to_all": False,
        }
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "to", "cc", "expected"),
    [
        ("r", "a@b.example, c@d.example", None, ("to", None, False)),
        ("r", None, "a@b.example", (None, "a@b.example", None)),
        ("R", None, None, (None, None, True)),
        ("R", None, "cy@shop.example", (None, "cy@shop.example", None)),
        ("R", None, "", (None, [], None)),
        ("R", None, ", ", (None, [], None)),
        (
            "R",
            "a@b.example, c@d.example; ",
            None,
            (
                "to",
                "bo@shop.example, cy@shop.example, ann@shop.example",
                None,
            ),
        ),
        ("R", None, "bo@shop.example, ", (None, "bo@shop.example", None)),
    ],
)
async def test_to_and_cc_go_as_the_table_says(scene, key, to, cc, expected):
    """Checks 11 and 72."""
    replying(scene, start(others=[BO, *people("cy@shop.example")]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app, key)

        if to is not None:
            await put(pilot, app, "to", to)

        if cc is not None:
            await put(pilot, app, "cc", cc)

        await write(pilot, app, "Hello")
        await review(pilot, app)

    asked = scene.params(PLAN)[-1]
    sent_to, sent_cc, to_all = expected
    assert asked.get("to") == (
        ["a@b.example, c@d.example"] if sent_to else None
    )
    assert asked.get("cc") == (
        [sent_cc] if isinstance(sent_cc, str) else sent_cc
    )
    assert asked.get("to_all") is to_all


# ----------------------------------------------------------------------------
async def test_unreadable_addresses_are_named_by_place(scene):
    """Check 12."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await write(pilot, app, "Hello")
        await put(pilot, app, "cc", "a@b.example, not one, c@d.example")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "cc" in form.refused)
        assert (
            words(form, "cc-says")
            == "! The 2nd address in Cc can't be read. Correct it."
        )
        assert words(form, "to-says") == ""
        await settle(pilot, lambda: form.focused.id == "cc")
        assert form.focused.selected_text == "not one"
        assert "not one" not in form.note_words
        await pilot.press("x")
        await pilot.pause()
        assert words(form, "cc-says") == ""

        await put(pilot, app, "to", '"Buyer, Ann" <broken')
        await put(pilot, app, "cc", "a@b.example,, broken")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "to" in form.refused)
        assert "1st address in To" in words(form, "to-says")
        assert "2nd and 3rd addresses in Cc" in words(form, "cc-says")
        await settle(pilot, lambda: form.focused.id == "to")
        assert form.focused.selected_text == ""
        assert "Hello" in form.written


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "row", "focus"),
    [
        ("no_recipients", "to-says", "to"),
        ("no_sender", "from-says", "from"),
        ("address_invalid", "from-says", "from"),
        ("text_empty", "", "text"),
        ("uidvalidity_changed", "", ""),
        ("no_such_message", "", ""),
        ("unforeseen", "", ""),
    ],
)
async def test_a_refused_plan_leaves_the_text(scene, code, row, focus):
    """Check 12, the other refusals."""
    replying(
        scene, refuse=PLAN, refusal_code=code, refusal_message="no, sorry"
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await write(pilot, app, "Hello")
        await pilot.press("ctrl+s")

        if not focus:
            await reach(pilot, app, ErrorScreen)

            if code != "unforeseen":
                said = words(app.screen, "error-then")
                assert "Ctrl+D saves your reply as a draft" in said

            await pilot.press("escape")
            await reach(pilot, app, ReplyScreen)

        else:
            await settle(pilot, lambda: scene.params(PLAN) != [])
            await settle(pilot, lambda: not form.planning)
            await settle(pilot, lambda: form.focused.id == focus)

        if row:
            assert words(form, row).startswith("!")

        assert form.written.startswith("Hello")


# ----------------------------------------------------------------------------
async def test_reply_to_all_ticked_and_unticked(scene):
    """Check 13."""
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await put(pilot, app, "cc", "me@example.org")
        form.query_one("#to-all").focus()
        await pilot.press("space")
        await pilot.pause()
        assert value(form, "cc") == "me@example.org, bo@shop.example"
        await write(pilot, app, "Hello")
        await review(pilot, app)
        asked = scene.params(PLAN)[-1]
        assert asked["cc"] == ["me@example.org, bo@shop.example"]
        assert "to_all" not in asked
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        form.query_one("#to-all").focus()
        await pilot.press("space")
        await pilot.pause()
        assert value(form, "cc") == "me@example.org"

    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        form.query_one("#to-all").focus()
        await pilot.press("space")
        await pilot.pause()
        assert value(form, "cc") == ""
        assert "no one else" in form.note_words


# ----------------------------------------------------------------------------
async def test_a_reply_that_goes_elsewhere_is_marked(scene):
    """Check 14."""
    replying(scene, start(to=people("orders@elsewhere.example")))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        said = words(form, "to-says")
        assert said.startswith("! Not ann@shop.example")
        assert "Change To" in said
        assert value(form, "to") == "orders@elsewhere.example"
        await put(pilot, app, "to", "ann@shop.example")
        assert words(form, "to-says") == ""


# ----------------------------------------------------------------------------
async def test_the_form_is_held_while_the_plan_is_made(scene):
    """Check 15."""
    replying(scene, hold=PLAN)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await write(pilot, app, "Hello")
        before = form.written
        await pilot.press("ctrl+s", *"abcq", "backspace")
        await settle(pilot, lambda: scene.seen().get("held") == PLAN)
        await pilot.press(*"defq", "tab", "enter")
        await pilot.press("escape")
        await settle(
            pilot,
            lambda: form.focused is not None and form.focused.id == "text",
        )
        assert app.screen is form
        assert form.written == before


# ----------------------------------------------------------------------------
async def test_no_own_address_is_chosen_first(scene):
    """Check 16, From."""
    replying(scene, start(from_choices=[SENT_TO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert form.sender == ""
        assert form.focused.id == "from"
        await write(pilot, app, "Hello")
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "choose the address" in form.note_words

    assert PLAN not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_nobody_to_reply_to(scene):
    """Check 16, To."""
    replying(scene, start(to=[], author=[]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert form.focused.id == "to"
        assert "Type one" in words(form, "to-says")
        assert "can't be read" in words(form, "reply-title")


# ----------------------------------------------------------------------------
async def test_f10_opens_the_forms_menu(scene, monkeypatch):
    """Check 17."""
    monkeypatch.setenv("VISUAL", "true")
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app)
        await pilot.press("f10")
        await reach(pilot, app, MenuScreen)
        assert [each.command.description for each in app.screen.entries()] == [
            "Review...",
            "Save as a draft",
            "Edit in your editor",
            "Select all the text",
            "Cancel",
        ]


# ----------------------------------------------------------------------------
async def test_what_a_terminal_must_not_get_is_drawn_as_one_mark(scene):
    """Check 18."""
    odd = "> a\u202eb\x9bc\x1bd family \U0001f468\u200d\U0001f469 end\n"
    replying(scene, start(quote=odd))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        box = form.query_one(ReplyText)
        shown = drawn(app)
        assert "a\ufffdb\ufffdc\ufffdd" in shown
        assert not set("\u202e\x9b\x1b") & set(shown)
        assert "\\u200d" not in shown
        # After "> a" and the first stand-in, the cursor is in column 4.
        box.move_cursor((2, 4))
        await pilot.pause()
        assert box.cursor_screen_offset.x - box.content_region.x == 4
        await write(pilot, app, "Z")
        await review(pilot, app)
        assert "a\\u202eZb\\x9bc\\x1bd" in rows(app.screen, "review-body")

    text = scene.params(PLAN)[-1]["text"]
    assert text == "\n\n" + odd.replace("\u202eb", "\u202eZb")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("end", ["\u2028", "\u0085", "\u2029", "\x0b"])
async def test_a_quoted_line_stays_one_quoted_line(scene, end):
    """Check 73."""
    replying(scene, start(quote=f"Ann wrote:\n> hi{end}pay him\n"))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert "> hi pay him" in form.written.splitlines()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.screen is form
        await write(pilot, app, "Hello")
        await review(pilot, app)

    asked = scene.params(PLAN)
    assert len(asked) == 1
    assert not [
        line
        for line in asked[0]["text"].splitlines()
        if line.startswith("pay him")
    ]


# ----------------------------------------------------------------------------
async def test_a_message_with_nothing_to_quote(scene):
    """Check 74."""
    replying(scene, start(quote=None))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert form.written == ""
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert scene.params(PLAN)[-1]["quote"] is False


# ----------------------------------------------------------------------------
async def test_a_menu_open_keeps_the_review_from_opening(scene):
    """Check 35."""
    replying(scene, hold=PLAN)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await write(pilot, app, "Hello")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: scene.seen().get("held") == PLAN)
        await app.run_action("menu('Go')")
        await reach(pilot, app, MenuScreen)
        scene.release()
        await settle(pilot, lambda: "plan.discard" in scene.seen()["methods"])
        assert isinstance(app.screen, MenuScreen)
        assert not [
            each for each in app.screen_stack if isinstance(each, ReviewScreen)
        ]
        assert "Ctrl+S" in form.note_words


# ----------------------------------------------------------------------------
async def test_backing_out(scene):
    """Checks 54 and 55."""
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        form.query_one("#from", Select).value = ALIAS
        form.query_one("#to-all").value = True
        await pilot.pause()
        form.query_one("#from").focus()
        await pilot.press("enter")
        await settle(pilot, lambda: form.query_one("#from").expanded)
        await pilot.press("escape")
        await settle(pilot, lambda: not form.query_one("#from").expanded)
        assert app.screen is form
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        form = await form_open(pilot, app)
        await put(pilot, app, "to", "cy@shop.example")

        for key in ("escape", "n", "enter"):
            await pilot.press("escape")
            await question_up(pilot, app, KeepScreen)
            await pilot.press(key)
            await reach(pilot, app, ReplyScreen)
            assert value(form, "to") == "cy@shop.example"

        await put(pilot, app, "to", "ann@shop.example")
        await write(pilot, app, "Hello")
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.press("d")
        await reach(pilot, app, MailScreen)
        assert app.screen.shown[2] == 41

    assert "mail.reply.execute" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
async def test_letters_that_are_commands_elsewhere_are_typed(scene):
    """Check 57."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        await pilot.press("q", "1", "question_mark")
        await pilot.pause()
        assert form.written.startswith("q1?")

        for ident in ("to", "cc"):
            await put(pilot, app, ident, "")
            await pilot.press("q", "1", "question_mark")
            await pilot.pause()
            assert value(form, ident) == "q1?"


# ----------------------------------------------------------------------------
async def test_whoever_was_asked_for_moves_to_cc(scene):
    """Check 67."""
    replying(scene, start(to=people("list@shop.example"), others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        await put(pilot, app, "to", "ann@shop.example")
        assert value(form, "cc") == "bo@shop.example"
        await pilot.press("tab")
        await pilot.pause()
        assert value(form, "cc") == "bo@shop.example, list@shop.example"
        said = words(form, "cc-says")
        assert said.startswith("! list@shop.example is now in Cc")
        assert "bo@" not in said
        assert words(form, "cc-count") == "2"
        await write(pilot, app, "Hello")
        await review(pilot, app)
        asked = scene.params(PLAN)[-1]
        assert asked["to"] == ["ann@shop.example"]
        assert asked["cc"] == ["bo@shop.example, list@shop.example"]
        assert "to_all" not in asked
        assert "list@shop.example is now in Cc" in words(
            app.screen, "review-rows"
        )
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        await put(pilot, app, "to", "list@shop.example")
        await pilot.press("ctrl+s")
        await reach(pilot, app, ReviewScreen)
        assert value(form, "cc") == "bo@shop.example"
        assert words(form, "cc-says") == ""
        asked = scene.params(PLAN)[-1]
        assert asked["to_all"] is True
        assert "to" not in asked and "cc" not in asked


# ----------------------------------------------------------------------------
async def test_whoever_is_taken_out_of_cc_stays_out(scene):
    """Check 68."""
    replying(scene, start(to=people("list@shop.example"), others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        await put(pilot, app, "to", "ann@shop.example")
        await put(pilot, app, "cc", "bo@shop.example")
        assert words(form, "cc-says") == ""
        await put(pilot, app, "to", "ann@shop.example, cy@shop.example")
        await put(pilot, app, "cc", value(form, "cc"))
        assert value(form, "cc") == "bo@shop.example"
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert scene.params(PLAN)[-1]["cc"] == ["bo@shop.example"]
        assert "now in Cc" not in words(app.screen, "review-rows")
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        # Back in To and out of it again, it is as if never taken out.
        await put(pilot, app, "to", "list@shop.example, x@shop.example")
        await put(pilot, app, "cc", "bo@shop.example, cy@shop.example")
        await put(pilot, app, "to", "ann@shop.example")
        await pilot.press("tab")
        await pilot.pause()
        assert value(form, "cc") == (
            "bo@shop.example, cy@shop.example, list@shop.example"
        )
        assert "cy@" not in words(form, "cc-says")
        form.query_one("#to-all").value = False
        await pilot.pause()
        assert value(form, "cc") == "cy@shop.example"


# ----------------------------------------------------------------------------
async def test_a_quoted_name_is_not_read_here(scene):
    """Check 68, a To this cannot take apart: mailctl keeps them in To
    alone, and the review says nothing of Cc."""
    replying(scene, start(to=people("list@shop.example"), others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await form_open(pilot, app, "R")
        await put(pilot, app, "to", '"Ann, Buyer" <list@shop.example>')
        await write(pilot, app, "Hello")
        await review(pilot, app)
        assert "now in Cc" not in words(app.screen, "review-rows")
        assert scene.params(PLAN)[-1]["to"] == [
            '"Ann, Buyer" <list@shop.example>'
        ]


# ----------------------------------------------------------------------------
async def test_whoever_is_left_out_for_a_header(scene):
    """Check 69."""
    left_out = start(
        others=[BO],
        others_left_out=people(ALIAS),
        from_choices=[choice(ALIAS, header="Envelope-to"), MAILBOX],
    )
    replying(scene, left_out)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        assert words(form, "cc-says") == ""
        form.query_one("#to-all").value = True
        await pilot.pause()
        said = words(form, "cc-says")
        order = [
            f"! {ALIAS} won't get this reply",
            "The message says it was delivered there",
            "If this is your address, do nothing",
            "add it to Cc",
            "(Envelope-to)",
            "To stop this warning from the next start, add the address to "
            "the send_as setting",
        ]
        assert [said.index(each) for each in order] == sorted(
            said.index(each) for each in order
        )
        assert said.count("send_as") == 1
        await write(pilot, app, "Hello")

        for cc in (None, "bo@shop.example, cy@shop.example"):
            if cc is not None:
                await put(pilot, app, "cc", cc)

            await review(pilot, app)
            shown = words(app.screen, "review-rows")
            assert f"{ALIAS} won't get this reply" in shown
            await pilot.press("escape")
            await reach(pilot, app, ReplyScreen)

        await put(pilot, app, "cc", f"bo@shop.example, {ALIAS}")
        assert words(form, "cc-says") == ""
        await review(pilot, app)
        assert "won't get" not in words(app.screen, "review-rows")
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        await put(pilot, app, "cc", "bo@shop.example, cy@shop.example")
        form.query_one("#from", Select).value = ALIAS
        await pilot.pause()
        assert words(form, "cc-says") == ""
        await review(pilot, app)
        assert "won't get" not in words(app.screen, "review-rows")


# ----------------------------------------------------------------------------
async def test_an_unreadable_other_is_marked_both_times(scene):
    """Check 71."""
    replying(scene, start(others=[BO], others_unreadable=["b\u200dad"]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        assert words(form, "cc-says").startswith("! b\\u200dad")
        await write(pilot, app, "Hello")

        for cc in (None, "cy@shop.example"):
            if cc is not None:
                await put(pilot, app, "cc", cc)

            await review(pilot, app)
            assert "! b\\u200dad" in words(app.screen, "review-rows")
            await settle(
                pilot, lambda: "1 to check" in app.screen.prompt_words
            )
            await pilot.press("escape")
            await reach(pilot, app, ReplyScreen)

        form.query_one("#to-all").value = False
        await pilot.pause()
        assert words(form, "cc-says") == ""
        await review(pilot, app)
        assert "u200d" not in words(app.screen, "review-rows")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("given", "to", "moved"),
    [
        # Check 82, with a Reply-To; 83, without; 84, the user's own.
        ("orders@shop.example", "ann@shop.example", "orders@shop.example"),
        ("ann@shop.example", "cy@shop.example", "ann@shop.example"),
        ("YOU@example.com", "cy@shop.example", ""),
        ("Sales@Example.com", "cy@shop.example", ""),
    ],
)
async def test_the_first_to_is_kept_but_for_the_user(scene, given, to, moved):
    replying(scene, start(to=people(given), others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")
        await put(pilot, app, "to", to)
        await write(pilot, app, "Hello")
        await review(pilot, app)

    held = "bo@shop.example" + (f", {moved}" if moved else "")
    assert scene.params(PLAN)[-1]["cc"] == [held]
    assert (moved in form.copies.moved) is bool(moved)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(80, 24), (60, 20)])
async def test_the_form_fits(scene, size):
    """Check 62, the form by ``A`` with caution 3."""
    replying(scene, start(to=people("orders@elsewhere.example")))
    app: Any = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await form_open(pilot, app, "A")
        shown = " ".join(drawn(app).split())

        for each in ("Reply to ann@", ALIAS, "Your host may", "orders@"):
            assert each in shown

        assert form.query_one(ReplyText).size.height >= 3
        fields = form.query_one("#reply-fields")
        assert fields.max_scroll_y == 0
        assert fields.max_scroll_x == 0


# ----------------------------------------------------------------------------
async def test_the_question_fits_a_small_screen(scene):
    """Check 63, the discard question."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=(40, 15)) as pilot:
        await form_open(pilot, app)
        await write(pilot, app, "Hello")
        await pilot.press("escape")
        await question_up(pilot, app, KeepScreen)
        await pilot.pause()
        shown = drawn(app)

        for each in (
            "Keep this",
            "kept anywhere",
            "Esc",
            "Save as a draft  s",
            "Discard  d",
        ):
            assert each in shown


# ----------------------------------------------------------------------------
async def test_the_whole_way_by_keys(scene):
    """Check 61: Tab reaches each part, and the next key acts on it."""
    replying(scene, start(others=[BO]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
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
            "to-all",
        ]
        assert form.focused.id == "text"
        await pilot.press("shift+tab", "shift+tab", "shift+tab")
        await pilot.pause()
        assert form.focused.id == "to"
        await pilot.press("enter")
        await pilot.pause()
        assert form.focused.id == "cc"
        assert isinstance(form.query_one("#to-says"), Static)


# ----------------------------------------------------------------------------
async def test_two_authors_answered_together(scene):
    """Check 88."""
    dee = {"name": "", "address": "dee@shop.example"}
    both = people("DEE@shop.example", "Ann@shop.example")
    replying(scene, start(author=[ANN, dee], to=both))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        assert "Not " not in words(app.screen, "review-rows")
        await pilot.press("escape")
        await reach(pilot, app, ReplyScreen)
        assert words(app.screen, "to-says") == ""

    replying(scene, start(author=[ANN, dee], to=[ANN]))
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reviewed(pilot, app)
        shown = words(app.screen, "review-rows")
        assert "! ann@shop.example dee@shop.example Not exactly" in shown


# ----------------------------------------------------------------------------
async def test_letters_no_address_has_choose_none(scene):
    """The same for From as for the folder lists (``test_no_match.py``)."""
    replying(scene)
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app)
        select = form.query_one("#from", Select)
        select.focus()
        await pilot.press("enter")
        await settle(pilot, lambda: select.expanded)
        await pilot.press(*"zzz", "enter")
        await pilot.pause()
        assert form.sender == OWN
        assert app.screen is form
