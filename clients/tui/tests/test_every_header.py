"""``h`` shows every header of the message, with what names it, and ``h``
again the short list (#624), against the stub.

The checks are the design's, by number."""

import json

import pytest
from conftest import keep_settings, reach, settle
from mailctl_tui import render, screens
from mailctl_tui.frame import CommandPalette, key_map
from mailctl_tui.screens import MessageList, Reader
from mailctl_tui.tree import FolderTree
from rich.cells import cell_len
from test_delete import sent, uids
from test_flag import flagged_of, pane
from test_mark_read import FIRST, SECOND, mail_of, ready, says, state, tip
from test_menus import closed, entries, line_of, open_menu, screen_text
from test_reload import held, on_message, reload

LONG = " ".join(f"word{each:03}" for each in range(40)) + " <the-last-one>"

SENT = "Thu, 29 Oct 2026 01:15:00 -0700"

HEADERS = [
    ("Return-Path", "<bounce+4471@github.com>"),
    ("Received", "from out-21.smtp.github.com (out-21.smtp.github.com)"),
    ("Received", "from github.com (hubbernetes-node [10.56.1.9])"),
    ("UID", "999"),
    ("Date", SENT),
    ("From", "GitHub <noreply@github.com>"),
    ("Subject", "[repo] New issue"),
    ("List-ID", "repo <repo.github.com>"),
    ("X-References", LONG),
    ("X-Reason", "subscribed\x1b[2J"),
    ("X-\x1bName", "[bold]loud[/]"),
    ("X-Wide", "件名 " * 40 + "件名" * 60),
    ("X-Empty", ""),
]

TOP = "Every header; h brings back the short list."
LEAVE = "the raw source is shown; u leaves it."
EMPTY = "the list is empty; choose a folder first."
SMALL = (80, 24)


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
@pytest.fixture(params=[(80, 24), (60, 20)], ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
def headers_of(scene, headers=HEADERS, flagged=(), **changes) -> None:
    """The folder of ``test_mark_read``, its messages read but the second,
    with these headers and a body longer than any pane, each line of it
    told apart."""
    flagged_of(scene, *flagged, **{"read": (FIRST,), **changes})
    document = json.loads(scene.path.read_text(encoding="utf-8"))

    for uid, view in document["messages"].items():
        view["message"] |= {
            "headers": [
                {"name": name, "value": value} for name, value in headers
            ],
            "attachments": [
                {"name": "log.txt", "content_type": "text/plain", "size": 12}
            ],
            "body": "\n".join(
                f"{uid} line {each:02} of the text, which is long enough to "
                f"wrap at every width there is, number {each:02}"
                for each in range(40)
            ),
        }

    scene.write(**document)


# ----------------------------------------------------------------------------
def headers(app) -> list[str]:
    """The headers' lines, down to the blank one before the body."""
    words = str(app.mail_screen().query_one("#headers").render())

    return words.split("\n")


# ----------------------------------------------------------------------------
def top(app) -> int:
    return app.mail_screen().query_one(Reader).scroll_offset.y


# ----------------------------------------------------------------------------
async def still(pilot, app) -> None:
    """Let the pane be laid out and scrolled."""
    await pilot.pause()
    await pilot.wait_for_scheduled_animations()
    reader = app.mail_screen().query_one(Reader)
    await settle(
        pilot, lambda: reader.scroll_offset.y == round(reader.scroll_target_y)
    )


# ----------------------------------------------------------------------------
async def press(pilot, app, *keys: str) -> None:
    await pilot.press(*keys)
    await still(pilot, app)


# ############################################################################
# Showing it
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["list", "message"])
async def test_h_shows_every_header_and_h_again_the_short_list(
    scene, size, where
):
    """Checks 1 to 4. Break: sort the headers, show a name once, ask the
    API for them, or move the focus."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)

        if where == "message":
            await press(pilot, app, "enter")

        before, focused = headers(app), app.focused
        asked = sum(map(len, scene.seen()["params"].values()))
        await press(pilot, app, "h")
        lines = headers(app)

        blank = lines.index("")

        assert lines[:blank] == [
            TOP,
            "Folder: INBOX.Lists",
            f"UID: {FIRST}  UIDVALIDITY: 1700",
        ]
        assert pane(app)[0] == f" {TOP}"

        named = [
            line.split(":")[0] for line in lines[blank:] if line[:1].strip()
        ]
        names = [render.one_line(name) for name, _value in HEADERS]

        assert named[: len(names)] == names
        assert app.focused is focused

        await press(pilot, app, "h")

        assert headers(app) == before
        assert app.focused is focused
        assert sum(map(len, scene.seen()["params"].values())) == asked


# ----------------------------------------------------------------------------
async def test_values_are_whole_and_as_sent(scene, size):
    """Checks 5 to 7. Break: cut to three lines, turn the Date local, keep
    the ``List:`` line, or leave out what is not a header."""
    headers_of(scene, flagged=(FIRST,))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)

        assert f"Date:    {render.local_date(SENT)}" in headers(app)

        await press(pilot, app, "h")
        lines = headers(app)
        joined = " ".join(" ".join(lines).split())

        assert LONG in joined
        assert "…" not in joined
        assert f"Date: {SENT}" in lines
        assert "X-Empty:" in lines
        assert lines[-5:] == [
            "X-Empty:",
            "",
            "Flagged",
            "Attached: 'log.txt' (12 bytes)",
            "",
        ]
        assert not [line for line in lines if line.startswith("List:")]


# ----------------------------------------------------------------------------
async def test_the_body_follows_to_its_end(scene, size):
    """Check 8. Break: leave the body out."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await press(pilot, app, "enter", "h", "G")

        assert "number 39" in " ".join(" ".join(pane(app)).split())


# ----------------------------------------------------------------------------
def test_a_message_that_says_little():
    """Checks 10 and 27, and section 6: no UIDVALIDITY, no headers, and
    text from HTML. Break: print None, or leave the gap empty."""
    message = {
        "uid": 7,
        "folder": "INBOX",
        "uidvalidity": None,
        "headers": [],
        "body_from_html": True,
    }

    assert render.every_header(message, 60).split("\n") == [
        TOP,
        "Folder: INBOX",
        "UID: 7  UIDVALIDITY: the server gives none",
        "",
        "This message has no headers.",
        "",
        "Shown from the message's HTML; u shows the source.",
    ]
    assert render.every_header(message, 24).split("\n")[2:7] == [
        "Folder: INBOX",
        "UID: 7",
        "UIDVALIDITY: the server",
        "  gives none",
        "",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("width", [1, 2, 3, 10])
def test_a_width_too_small_still_ends(width):
    """A pane not laid out yet, or a terminal a few columns wide. Break:
    go on breaking a word with nothing left of it."""
    lines = render.fold("Name: 件名 a-longer-word", width)

    assert "".join("".join(lines).split()) == "Name:件名a-longer-word"


# ############################################################################
# Safety
# ############################################################################


# ----------------------------------------------------------------------------
async def test_no_header_acts_on_the_screen_or_passes_for_ours(scene):
    """Checks 9 to 11. Break: print a name or a value as it came, or put
    what names the message among the headers."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await press(pilot, app, "h")
        lines = headers(app)

        assert r"X-Reason: subscribed\x1b[2J" in lines
        assert r"X-\x1bName: [bold]loud[/]" in lines
        assert lines.index("UID: 999") > lines.index("")
        assert lines.index(f"UID: {FIRST}  UIDVALIDITY: 1700") < 3

        await press(pilot, app, "enter", *"jjjjjjjjj")

        assert "\x1b" not in screen_text(app)
        assert "-INBOX" in screen_text(app)


# ############################################################################
# Finding it
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_menu_has_it_whole_and_by_mouse(scene, size):
    """Checks 12, 14 and 29. Break: no menu entry, or no switch on it."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)

        for mark in ("[ ]", "[x]"):
            await open_menu(pilot, app, "alt+m", "Message")
            await pilot.pause()
            lines = entries(app)
            entry = lines[3].strip(" >")

            assert entry.split("  ")[0] == f"{mark} Every header"
            assert entry.split()[-1] == "h"
            assert "Raw source" in lines[2]

            for words in lines:
                if words.strip("─ >"):
                    line_of(app, words.strip(" >").split("  ")[0])

            await pilot.click(offset=line_of(app, "Every header"))
            await closed(pilot, app)
            await still(pilot, app)

            assert mail.every_header is (mark == "[ ]")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("words", ["header", "mail view"])
async def test_the_command_list_finds_it(scene, words):
    """Check 12. Break: leave it off the list, or without its path."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandPalette)
        await pilot.press(*("space" if key == " " else key for key in words))
        await settle(pilot, lambda: "Every header" in screen_text(app))


# ----------------------------------------------------------------------------
async def test_the_trees_h_stays_the_trees(scene):
    """Checks 12 and 13: the key map lists it by the list, not the tree;
    there ``h`` goes up a folder, and the menu entry has no key and works.
    Break: make ``h`` the screen's."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)

        assert ("h", "Every header") in dict(key_map(app, mail))["This screen"]

        tree = mail.query_one(FolderTree)
        tree.focus()
        await pilot.pause()

        assert ("h", "Every header") not in dict(key_map(app, mail))[
            "This screen"
        ]

        cursor = tree.at_cursor()
        await press(pilot, app, "h")

        assert tree.at_cursor() is not cursor
        assert not mail.every_header

        await open_menu(pilot, app, "alt+m", "Message")

        assert entries(app)[3].split("  ")[-1].strip() != "h"

        await pilot.click(offset=line_of(app, "Every header"))
        await closed(pilot, app)
        await still(pilot, app)

        assert headers(app)[0].startswith("Every header;")
        assert app.focused is tree


# ############################################################################
# Staying put
# ############################################################################


# ----------------------------------------------------------------------------
async def test_it_stays_on_from_message_to_message(scene, size):
    """Checks 16, 18 and 19. Break: turn it off at every move, or go back
    to a line another message was read at."""
    headers_of(scene, read=())
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await press(pilot, app, "h")

        for key, uid in (("down", SECOND), ("up", FIRST), ("right", SECOND)):
            await pilot.press(key)
            await on_message(pilot, app, uid)
            await still(pilot, app)

            assert f"UID: {uid}  UIDVALIDITY: 1700" in headers(app)
            assert top(app) == 0

        assert state(app, SECOND) == ("u", True)
        assert not sent(scene, "mail.mark.plan")

        await press(pilot, app, "h")
        await press(pilot, app, "enter", *"jjjjjjj", "h", "right")
        await on_message(pilot, app, uids(app)[2])
        await press(pilot, app, "h")

        assert not headers(app)[0].startswith("Every header;")
        assert top(app) == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("downs", [2, 14])
async def test_h_again_goes_back_to_the_line_being_read(scene, size, downs):
    """Check 17, from the body and from among the short headers. Break: go
    to the top, or leave the scrolling alone."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await ready(pilot, app)
        await press(pilot, app, "enter", *"j" * downs)
        before = pane(app)

        assert top(app) == downs

        await press(pilot, app, "h")

        assert top(app) == 0

        await press(pilot, app, "j", "j", "h")
        await settle(pilot, lambda: pane(app) == before)


# ----------------------------------------------------------------------------
async def test_after_a_resize_it_is_the_same_text(scene):
    """Section 7: the width changes between the two. Break: remember the
    line's number."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await ready(pilot, app)
        await press(pilot, app, "enter", *"j" * 25)
        read = pane(app)[0].split()
        await press(pilot, app, "h")
        await pilot.resize_terminal(60, 20)
        await still(pilot, app)
        await press(pilot, app, "h")
        await settle(
            pilot, lambda: read[0] in pane(app)[0] or read[0] in pane(app)[1]
        )

        assert read[1] in " ".join(pane(app)[:2]).split()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("downs", [9, 60])
async def test_another_width_keeps_the_text(scene, downs):
    """Section 7: a resize, and the panes put side by side, keep the text
    being read, in the headers and in the body. Break: go to the top, or
    keep the line's number."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=(80, 24)) as pilot:
        await ready(pilot, app)
        await press(pilot, app, "h", "enter", *"j" * downs)
        read = " ".join(pane(app)[0].split()[:2])

        for change in ("resize", "v", "t"):
            if change == "resize":
                await pilot.resize_terminal(100, 30)

            else:
                await pilot.press(change)

            await still(pilot, app)
            await settle(
                pilot,
                lambda: read in " ".join(" ".join(pane(app)[:2]).split()),
            )
            assert app.mail_screen().drawn_width == (
                app.mail_screen().query_one(Reader).size.width
            )


# ----------------------------------------------------------------------------
async def test_flagging_and_reloading_keep_the_text(scene, size):
    """Check 22. Among the headers the line that comes is below, and in
    the body it is above. Break: move by a line whatever is on top."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await press(pilot, app, "h", "enter")

        for keys in ("j" * 6, "j" * 60):
            await press(pilot, app, *keys)
            before = pane(app)
            await pilot.press("f")
            await settle(pilot, lambda: tip(app).startswith(("Fl", "Unfl")))
            await still(pilot, app)
            await settle(pilot, lambda now=before: pane(app) == now)
            await reload(pilot, app, scene)
            await still(pilot, app)

            assert pane(app) == before
            assert mail.every_header

            mail.show_status("")


# ----------------------------------------------------------------------------
async def test_the_countdown_goes_on(scene, monkeypatch):
    """Check 20. Break: count ``h`` as opening the message."""
    monkeypatch.setattr(screens, "COUNT_EVERY", 3600)
    headers_of(scene, read=())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        app.prefs.mark_read_after = 10
        await pilot.press("enter")
        await settle(pilot, lambda: mail.counting == 10)
        mail.count()
        timer = mail.count_timer
        await press(pilot, app, "h", "h")

        assert mail.counting == 9
        assert mail.count_timer is timer


# ----------------------------------------------------------------------------
async def test_the_source_over_it(scene, size):
    """Checks 15, 21 and 28. Break: let ``h`` switch under the source."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await press(pilot, app, "h", "u")
        await settle(pilot, lambda: pane(app)[0] == " Raw 0")
        await pilot.press("h")
        await says(pilot, app, f"h Every header: {LEAVE}")

        assert mail.every_header
        assert LEAVE in screen_text(app)

        await open_menu(pilot, app, "alt+m", "Message")

        assert entries(app)[2].strip(" >").startswith("[x] Raw source")
        assert entries(app)[3].strip().startswith("[x] Every header")
        assert "(not now)" in entries(app)[3]

        await pilot.press("escape")
        await closed(pilot, app)
        await press(pilot, app, "u")

        assert pane(app)[0].startswith(" Every header;")


# ----------------------------------------------------------------------------
async def test_the_next_run_starts_with_the_short_list(scene):
    """Check 23. Break: keep it with the layout."""
    headers_of(scene)

    for _run in range(2):
        app = scene.app()

        async with app.run_test(size=SMALL) as pilot:
            await ready(pilot, app)

            assert not headers(app)[0].startswith("Every header;")

            await press(pilot, app, "h")


# ############################################################################
# While something is under way
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "nth", "key"),
    [
        ("mail.search", 2, "ctrl+r"),
        ("folder.list", 2, "ctrl+r"),
        ("mail.delete.plan", 1, "X"),
    ],
)
async def test_it_waits_for_nothing(scene, method, nth, key):
    """Check 24. Break: dim it with the keys that send a request."""
    headers_of(scene, hold=method, hold_from=nth)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        await pilot.press(key)
        await held(pilot, scene, method)
        await settle(pilot, lambda: mail.busy)

        for on in (True, False):
            await press(pilot, app, "h")

            assert headers(app)[0].startswith("Every header;") is on
            assert mail.busy
            assert mail.wait is not None

        assert scene.seen().get("held") == method
        scene.release()


# ----------------------------------------------------------------------------
async def test_a_message_on_its_way_arrives_with_it(scene):
    """Check 25. Break: wait for the message."""
    headers_of(scene, hold="mail.view", hold_from=2)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("down")
        await held(pilot, scene, "mail.view")
        await press(pilot, app, "h")

        assert mail.every_header
        assert "Opening the message ..." in pane(app)[0]

        scene.release()
        await on_message(pilot, app, SECOND)

        assert f"UID: {SECOND}  UIDVALIDITY: 1700" in headers(app)


# ############################################################################
# States and sizes
# ############################################################################


# ----------------------------------------------------------------------------
async def test_an_empty_list_has_no_headers(scene, size):
    """Checks 26 and 28. Break: switch it all the same."""
    mail_of(scene)
    document = json.loads(scene.path.read_text(encoding="utf-8"))
    document["listing"]["messages"] = []
    scene.write(**document)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await settle(
            pilot,
            lambda: (
                bool(app.mail_screen().listing)
                and app.mail_screen().folders_read
                and not app.mail_screen().busy
            ),
        )
        mail = app.mail_screen()
        mail.query_one(MessageList).focus()
        await pilot.press("h")
        await says(pilot, app, f"h Every header: {EMPTY}")

        assert EMPTY in screen_text(app)
        assert not mail.every_header


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("side", [False, True], ids=["stacked", "side"])
async def test_every_line_fits_beside_the_scroll_bar(scene, size, side):
    """Check 28. Break: wrap to the pane's whole width, count characters
    and not columns, or leave a header's later lines unindented."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        await press(pilot, app, "h")

        if side:
            await press(pilot, app, "v")
            await settle(
                pilot,
                lambda: mail.drawn_width == mail.query_one(Reader).size.width,
            )

        lines = headers(app)
        widget = mail.query_one("#headers")
        room = widget.content_size.width
        blank = lines.index("")
        section = lines[blank + 1 : lines.index("", blank + 1)]
        starts = [line for line in section if not line.startswith("  ")]

        assert mail.query_one(Reader).show_vertical_scrollbar
        assert max(map(cell_len, lines)) <= room
        assert widget.size.height == len(lines)
        assert len(starts) == len(HEADERS)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("side", [False, True], ids=["stacked", "side"])
async def test_the_short_headers_wrap_beside_the_scroll_bar(scene, size, side):
    """Check 30, on the first message and after a resize. Break: wrap to
    the pane's whole width, or break a word that fits a line."""
    keep_settings(layout="side" if side else "stacked")
    subject = "a-hyphenated-word of 件名 text " * 3 + "x" * 50
    headers_of(
        scene, [("From", "GitHub <noreply@github.com>"), ("Subject", subject)]
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await ready(pilot, app)
        widget, reader = mail.query_one("#headers"), mail.query_one(Reader)

        for width, height in (size, (size[0] + 7, size[1])):
            await pilot.resize_terminal(width, height)
            await still(pilot, app)
            await settle(pilot, lambda: mail.drawn_width == reader.size.width)
            await settle(pilot, lambda: reader.show_vertical_scrollbar)

            lines = headers(app)
            value = widget.content_size.width - len("Subject: ")

            assert mail.side is side
            assert widget.size.height == len(lines)
            assert max(map(cell_len, lines)) <= widget.content_size.width

            start = lines.index(
                next(each for each in lines if each.startswith("Subject:"))
            )
            shown = [each[9:] for each in lines[start : start + 3]]

            later = lines[start + 1 : start + 3]

            assert not [each for each in later if each[:9].strip()]
            assert not [each for each in shown if each.startswith(" ")]

            # A piece of a word is only of one too long for a line.
            words = subject.split()
            long = [each for each in words if cell_len(each) > value]

            for word in " ".join(shown).rstrip("…").split()[:-1]:
                assert word in words or [each for each in long if word in each]


# ----------------------------------------------------------------------------
async def test_the_settings_name_no_headers(scene):
    """Section 6. Break: have the setting decide this view too."""
    headers_of(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        app.prefs.headers = []
        await press(pilot, app, "h")

        assert "UID: 999" in headers(app)

        await press(pilot, app, "h")

        assert not [line for line in headers(app) if "From:" in line]
