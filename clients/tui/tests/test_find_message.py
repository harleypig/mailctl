"""Find's header lists hold the values of the message Mail shows, to pick
(#639), against the stub.

The checks are the design's and its amendment's, by number; 44 is in
``test_real_api.py``, and 3's bottom edge of a list with no message and 43
are here beside the lists they compare with."""

import copy
import json
import textwrap
from typing import Any

import pytest
from conftest import (
    LISTING,
    MESSAGE,
    SIZE,
    keep_settings,
    open_find,
    opened,
    pick,
    reach,
    settle,
)
from mailctl_tui import screens
from mailctl_tui.find import FindScreen, FindValue, advice
from mailctl_tui.matches import (
    BODY,
    DIVIDER,
    OTHER,
    HeaderName,
    HeaderSelect,
    MatchRow,
    MatchValue,
    RadioChoice,
)
from mailctl_tui.parts import PartOverlay
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import MailScreen
from rich.cells import cell_len
from test_find import FOLDERS, held, started
from test_flow import error_popup, open_form, ready
from test_flow import rows as listed
from test_legibility import ratio
from test_menus import open_menu, screen_text
from textual.widgets import Button, Input, Select
from textual.widgets._select import SelectOverlay

GITHUB = "GitHub <noreply@github.com>"
THREE = (
    "Amy Example <amy@example.com>, Ben Example <ben@example.com>, "
    "Cat Example <cat@example.com>"
)
TITLE = "新しい課題" * 8
RECIPIENT = "X-GitHub-Recipient"
HEADERS = [
    ("Received", "from out-21.smtp.github.com (out-21.smtp.github.com)"),
    ("Received", "from the second hop"),
    ("Return-Path", "<bounce+41@github.com>"),
    ("Date", "Thu, 29 Oct 2026 08:15:00 +0000"),
    ("From", GITHUB),
    ("To", THREE),
    ("Subject", "[repo] New issue"),
    ("List-Id", "repo <repo.github.com>"),
    ("X-Empty", " "),
    ("X-GitHub-Reason", "subscribed"),
    (RECIPIENT, "amy"),
    (f"{RECIPIENT}-Address", "amy@example.com"),
    ("X-Odd", "a\x1b[31mb"),
    ("X-Title", TITLE),
]

# What mailctl gives for each, by comparison.
GIVEN = {
    "contains": {
        "from": "noreply@github.com",
        "to": THREE,
        "subject": "[repo] New issue",
        "list-id": "repo.github.com",
        "x-odd": "a\x1b[31mb",
        "x-title": TITLE,
    },
    "is": {"from": GITHUB, "to": THREE, "subject": "[repo] New issue"},
    "matches": {
        "from": "*noreply@github.com*",
        "to": f"*{THREE}*",
        "subject": "*[[]repo] New issue*",
    },
}

ON_HEADER = "Enter: header alone   Right: go to its value"
ON_VALUE = "Enter: header and value   Left: header alone"
NO_VALUE = "Enter: header alone   No value in this message"
NO_HEADER = "Enter: choose this"
UNFOUND = "No header here has that name."

TODAY = "Empty rows are left out. Ctrl+Y removes the row you are in."
VALUES = (
    " this message's values to pick. Empty rows are left out. Ctrl+Y "
    "removes this row."
)
IN_VALUE = f"Shift+Tab, Enter lists{VALUES}"
ELSEWHERE = f"Enter on a header lists{VALUES}"
WITHOUT = (
    "From chosen without its value. To pick the value: Shift+Tab, Enter, "
    "Right, Enter."
)
STOPPED = "Stopped. Type the value yourself, or pick it again."
NOT_READ = "Couldn't read the value. Type it, or pick it again."
CANT_SHOW = "A value can't be shown here; type one yourself."
SEVERAL = (
    "Finds only mail with exactly these 3 addresses. Keep one, without the "
    "name or < > around it."
)
SEVERAL_PATTERN = (
    "Finds only mail with exactly these 3 addresses. Keep one, without its "
    "name or < >, between the two *."
)
EDITED = "Keep one address, without the name or < > around it."
EDITED_PATTERN = (
    "Keep one address, without its name or < >, between the two *."
)
REPLIES = (
    "Finds only the replies. Delete 'Re: ' to find the first message too."
)

HOLD: dict[str, Any] = {"hold": "mail.search", "hold_with": "like"}


# ----------------------------------------------------------------------------
@pytest.fixture(params=[(80, 24), (60, 20)], ids=["80x24", "60x20"])
def size(request) -> tuple[int, int]:
    return request.param


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def letter(changes: dict[str, str] | None = None) -> dict:
    """The message, with the headers ``changes`` names given its values."""
    message = copy.deepcopy(MESSAGE)
    message["message"]["headers"] = [
        {"name": name, "value": (changes or {}).get(name, value)}
        for name, value in HEADERS
    ]

    return message


# ----------------------------------------------------------------------------
def scenery(scene, headers: dict[str, str] | None = None, **changes) -> None:
    """The message, and what mailctl gives for its headers; ``headers``
    are given in the message and as they are under every comparison."""
    lower = {name.lower(): value for name, value in (headers or {}).items()}
    scene.flow(
        **{
            "folders": FOLDERS,
            "message": letter(headers),
            "like_values": {
                compare: {**values, **lower}
                for compare, values in GIVEN.items()
            },
            **changes,
        }
    )


# ----------------------------------------------------------------------------
async def finding(pilot, app) -> FindScreen:
    """Find, opened over a message shown."""
    await started(pilot, app)
    await opened(pilot, app)

    return await open_find(pilot, app)


# ----------------------------------------------------------------------------
def matches(form) -> list[MatchRow]:
    return list(form.query(MatchRow).results(MatchRow))


# ----------------------------------------------------------------------------
def lines(form) -> list[tuple[str, str]]:
    return held(form)[1]


# ----------------------------------------------------------------------------
def hint(form) -> str:
    return " ".join(str(form.query_one("#find-hint").render()).split())


# ----------------------------------------------------------------------------
def drawn_whole(app, words: str) -> bool:
    """Whether ``words`` are on the screen as drawn, wrapped or not."""
    drawn = " ".join(screen_text(app).replace("│", " ").split())

    return words in drawn


# ----------------------------------------------------------------------------
def reads(scene) -> list[dict]:
    """The requests for a value."""
    return [each for each in scene.params("mail.search") if "like" in each]


# ----------------------------------------------------------------------------
def searches(scene) -> list[dict]:
    """The searches Find made: not Mail's first listing, nor a read."""
    return [
        each for each in scene.params("mail.search") if "like" not in each
    ][1:]


# ----------------------------------------------------------------------------
def terms(asked: dict) -> list[tuple[str, str]]:
    return [
        (term["header"], term["value"])
        for term in asked["filter"]["criteria"]["terms"]
    ]


# ----------------------------------------------------------------------------
async def drop(pilot, form, row: int = 0) -> PartOverlay:
    """The header list of ``row``, opened by the keyboard."""
    match = matches(form)[row]
    match.query_one(HeaderSelect).focus()
    await pilot.press("enter")
    overlay = match.query_one(PartOverlay)
    await settle(pilot, lambda: overlay.has_focus)

    return overlay


# ----------------------------------------------------------------------------
def at(overlay: PartOverlay, key: str) -> int:
    return [each[0] for each in overlay.entries].index(key)


# ----------------------------------------------------------------------------
async def take(
    pilot, form, header: str, value: bool = False, row: int = 0
) -> MatchRow:
    """Pick ``header`` in ``row``, with its ``value`` or alone."""
    overlay = await drop(pilot, form, row)
    overlay.highlighted = at(overlay, header)
    await pilot.press(*(["right"] if value else []), "enter")
    await pilot.pause()

    return matches(form)[row]


# ----------------------------------------------------------------------------
async def filled(pilot, form, value: str, row: int = 0) -> None:
    await settle(pilot, lambda: matches(form)[row].text() == value)


# ----------------------------------------------------------------------------
async def stuck(pilot, scene) -> None:
    """The stand-in is holding the read."""
    await settle(pilot, lambda: scene.seen().get("held") == "mail.search")


# ----------------------------------------------------------------------------
async def answered(pilot, scene, form) -> None:
    """Released, and what the answer brings has been done."""
    scene.release()
    await settle(pilot, lambda: not form.reading)
    await pilot.pause(0.1)


# ----------------------------------------------------------------------------
async def back(pilot, app) -> None:
    """Find has closed on a search, and Mail has listed it."""
    await reach(pilot, app, MailScreen)
    await settle(pilot, lambda: not app.screen.busy)
    await opened(pilot, app)


# ############################################################################
# Opening
# ############################################################################


# ----------------------------------------------------------------------------
async def test_check_1_nothing_is_filled_in_or_asked(scene, size):
    """Break: fill From in as Find opens, or ask for it then."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await pilot.pause(0.2)

        assert held(form) == ("all", [("From", ""), ("Subject", "")])
        assert form.focused is matches(form)[0].query_one(FindValue)

    assert reads(scene) == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["#messages", "#reader", "#tree"])
@pytest.mark.parametrize("way", ["slash", "menu", "commands"])
async def test_check_2_every_way_in_offers_the_values(scene, size, where, way):
    """Break: offer them only from the list, or only by the key."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await started(pilot, app)
        await opened(pilot, app)
        app.screen.query_one(where).focus()
        await pilot.pause()

        assert app.screen.focused is app.screen.query_one(where)

        if way == "slash":
            await pilot.press("slash")

        elif way == "menu":
            await open_menu(pilot, app, "alt+s", "Search")
            await pilot.press("home", "enter")

        else:
            await pilot.press("ctrl+p")
            await pilot.pause(0.2)
            await pilot.press(*"find")
            await pilot.pause(0.5)
            await pilot.press("enter")

        await reach(pilot, app, FindScreen)

        overlay = await drop(pilot, app.screen)

        assert overlay.border_subtitle == ON_HEADER


# ----------------------------------------------------------------------------
async def test_check_3_with_no_message_find_is_as_it_was(scene, size):
    """Break: show an edge, or move the focus, with no message."""
    scenery(scene, listing={**LISTING, "messages": []})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await started_empty(pilot, app)
        form = await open_find(pilot, app)

        assert hint(form) == TODAY

        overlay = await drop(pilot, form)

        assert [each[2] for each in overlay.entries] == [""] * 7
        assert not overlay.border_subtitle

        await pilot.press("right")

        assert not overlay.value_lit() and not overlay.border_subtitle

        await pilot.press("down", "enter")
        await pilot.pause()

        # As it was: the focus stays on the header.
        assert lines(form)[0] == ("To", "")
        assert form.focused is matches(form)[0].query_one(HeaderSelect)

    assert reads(scene) == []


# ----------------------------------------------------------------------------
async def started_empty(pilot, app) -> None:
    await ready(pilot, app)
    await settle(pilot, lambda: app.screen.listing is not None)
    await settle(pilot, lambda: not app.screen.busy)


# ----------------------------------------------------------------------------
async def test_check_4_a_message_still_being_read_comes_later(scene, size):
    """Break: read the message only as Find opens."""
    scenery(scene, hold="mail.view")
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await started(pilot, app)
        await settle(pilot, lambda: scene.seen().get("held") == "mail.view")
        form = await open_find(pilot, app)

        assert hint(form) == TODAY

        await pilot.press(*"boss")
        overlay = await drop(pilot, form)

        assert not overlay.border_subtitle

        scene.release()
        await settle(pilot, lambda: hint(form) == ELSEWHERE)

        # The list open then is as it was, until it is next opened.
        assert not any(each[2] for each in overlay.entries)

        await pilot.press("escape")
        overlay = await drop(pilot, form)

        assert overlay.border_subtitle == ON_HEADER
        assert overlay.entries[0] == ("From", "From", GITHUB)
        assert lines(form) == [("From", "boss"), ("Subject", "")]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("at", ["asked for", "being made"])
async def test_a_message_read_just_as_find_opens(scene, size, at, monkeypatch):
    """Break: look for the form's rows before they are there, which ends the
    TUI; or leave the message out then, and it is never offered."""
    scenery(scene)
    app = scene.app()
    made = FindScreen.compose_lines

    def make(form):
        yield from made(form)
        form.know(read)

    async with app.run_test(size=size) as pilot:
        await started(pilot, app)
        screen = app.screen
        await settle(pilot, lambda: bool(screen.message))
        read, screen.message = screen.message, {}

        if at == "being made":
            monkeypatch.setattr(FindScreen, "compose_lines", make)

        screen.action_find()
        form = screen.finding
        assert not form.is_mounted

        if at == "asked for":
            form.know(read)

        await settle(pilot, lambda: app.screen is form and form.is_mounted)
        await settle(pilot, lambda: hint(form) == IN_VALUE)
        assert form.query_one("#find-hint").has_class("-message")
        overlay = await drop(pilot, form)
        assert overlay.entries[0] == ("From", "From", GITHUB)


# ----------------------------------------------------------------------------
async def test_check_5_the_line_names_the_keys_that_open_the_list(scene, size):
    """Break: say the same words wherever the focus is, or name another
    key."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await pilot.pause()

        assert hint(form) == IN_VALUE
        assert drawn_whole(app, IN_VALUE)
        assert "Folder" in screen_text(app).splitlines()[0]
        assert form.query_one("#find-hint").size.height == 2

        await pilot.press("shift+tab")

        assert hint(form) == ELSEWHERE
        assert drawn_whole(app, ELSEWHERE)

        await pilot.press("enter")
        overlay = matches(form)[0].query_one(PartOverlay)
        await settle(pilot, lambda: overlay.has_focus)
        await pilot.press("escape")

        form.query_one("#find-folder").focus()
        await pilot.pause()

        assert hint(form) == ELSEWHERE


# ----------------------------------------------------------------------------
async def test_check_5_a_typed_header_name_has_no_list_before_it(scene, size):
    """Break: name Shift+Tab where it goes to the name's own field."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, OTHER)
        await settle(pilot, lambda: isinstance(form.focused, HeaderName))
        await pilot.press("X", "tab")
        await pilot.pause()

        assert form.focused is matches(form)[0].query_one(FindValue)
        assert hint(form) == ELSEWHERE


# ############################################################################
# The list
# ############################################################################


# ----------------------------------------------------------------------------
async def test_check_6_the_entries_and_their_order(scene, size):
    """Break: list a header twice, or the message's own first."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))

        assert [each[0] for each in overlay.entries] == [
            "From",
            "To",
            "Cc",
            "Subject",
            "List-Id",
            BODY,
            OTHER,
            DIVIDER,
            "Date",
            "Received",
            "Return-Path",
            "X-Empty",
            "X-GitHub-Reason",
            RECIPIENT,
            f"{RECIPIENT}-Address",
            "X-Odd",
            "X-Title",
        ]


# ----------------------------------------------------------------------------
async def test_check_7_left_and_right_change_the_part(scene, size):
    """Break: open the list on the value, or on the first entry."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        overlay = await drop(pilot, form, 1)

        assert overlay.highlighted == at(overlay, "Subject")
        assert overlay.border_subtitle == ON_HEADER

        await pilot.press("right")

        assert overlay.border_subtitle == ON_VALUE
        assert ON_VALUE in screen_text(app)

        await pilot.press("left")

        assert overlay.border_subtitle == ON_HEADER
        assert ON_HEADER in screen_text(app)

        # It opens on the header, whichever part it was left on.
        await pilot.press("right", "escape")
        overlay = await drop(pilot, form, 1)

        assert overlay.border_subtitle == ON_HEADER


# ----------------------------------------------------------------------------
async def test_check_8_the_part_stays_past_an_entry_without_one(scene, size):
    """Break: go back to the header for good at the first such entry."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        await pilot.press("down", "right", "down")

        assert overlay.highlighted == at(overlay, "Cc")
        assert overlay.border_subtitle == NO_VALUE
        assert not overlay.value_lit()

        await pilot.press("down")

        assert overlay.highlighted == at(overlay, "Subject")
        assert overlay.border_subtitle == ON_VALUE


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "edge"),
    [
        ("Cc", NO_VALUE),
        ("X-Empty", NO_VALUE),
        (BODY, NO_HEADER),
        (OTHER, NO_HEADER),
    ],
)
async def test_check_9_right_does_nothing_without_a_value(
    scene, size, key, edge
):
    """Break: let Right go to the dim words."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        overlay.highlighted = at(overlay, key)
        await pilot.press("right")

        assert not overlay.on_value
        assert overlay.border_subtitle == edge


# ----------------------------------------------------------------------------
async def test_check_10_every_entry_is_one_line(scene, size):
    """Break: cut a value by its characters, or without room for the
    scroll bar."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))

        assert overlay.show_vertical_scrollbar
        assert overlay.virtual_size.height == len(overlay.entries)

        await pilot.press("end")
        await pilot.pause()

        assert "新しい課題新しい課題新しい課題新し…" in screen_text(app)


# ----------------------------------------------------------------------------
async def test_check_11_an_escape_character_and_a_repeated_header(scene, size):
    """Break: send the character, or show the last value."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        await pilot.press("end")
        await pilot.pause()

        drawn = screen_text(app)

        assert "a\\x1b[31mb" in drawn and "\x1b" not in drawn
        assert "from out-21.smtp.github.com (out-2…" in drawn
        assert overlay.entries[at(overlay, "Received")][2].startswith(
            "from out-21"
        )


# ----------------------------------------------------------------------------
async def test_check_12_the_edge_tells_the_parts_apart_without_colour(
    scene, size, monkeypatch
):
    """Break: leave the edge blank with a message shown."""
    monkeypatch.setenv("NO_COLOR", "1")
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await drop(pilot, await finding(pilot, app))

        assert ON_HEADER in screen_text(app)

        await pilot.press("right")
        await pilot.pause()

        assert ON_VALUE in screen_text(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("letters", ["reply", "example"])
async def test_check_13_letters_search_the_names_alone(scene, size, letters):
    """Break: search the values as well, as the filter form's list does:
    ``reply`` is in From's value, and ``example`` in To's."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        overlay = await drop(pilot, form)
        await pilot.press("down", "down", *letters)
        await pilot.pause()

        assert overlay.border_subtitle == UNFOUND
        # Nor has the highlight gone where only a value has the letters.
        assert overlay.highlighted not in (
            at(overlay, "From"),
            at(overlay, "To"),
        )

        await pilot.press("enter")
        await pilot.pause()

        assert overlay.display and lines(form)[0] == ("From", "")


# ----------------------------------------------------------------------------
async def test_check_13_letters_find_a_name_and_keep_the_part(scene, size):
    """Break: go back to the header as an entry is found."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        await pilot.press("right", *"sub")

        assert overlay.highlighted == at(overlay, "Subject")
        assert overlay.border_subtitle == ON_VALUE


# ############################################################################
# Picking
# ############################################################################


# ----------------------------------------------------------------------------
async def test_check_14_the_header_a_row_has_picked_alone(scene, size):
    """The first trap: Textual says nothing where the entry chosen is the
    one there already. Break: act on ``Select.Changed`` alone."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await pilot.press("shift+tab", "enter", "enter")
        await settle(pilot, lambda: hint(form) == WITHOUT)

        assert lines(form)[0] == ("From", "")
        assert form.focused is matches(form)[0].query_one(FindValue)
        assert drawn_whole(app, WITHOUT)
        assert reads(scene) == []

        # The very keys the line gives.
        await pilot.press("shift+tab", "enter", "right", "enter")
        await filled(pilot, form, "noreply@github.com")

        await take(pilot, form, "From")

        assert hint(form) == WITHOUT

        await pilot.press("b")

        assert hint(form) == IN_VALUE


# ----------------------------------------------------------------------------
async def test_check_15_the_header_a_row_has_picked_with_its_value(
    scene, size
):
    """The first trap again, with the value. Break: put in the header as
    the list shows it, or ask without the UIDVALIDITY."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await pilot.press("shift+tab", "enter", "right", "enter")
        await filled(pilot, form, "noreply@github.com")

        assert reads(scene) == [
            {
                "folder": "INBOX.Lists",
                "like": {"uid": 41, "uidvalidity": 1700, "derive": "From"},
                "build_filter": True,
                "filter": {
                    "version": 1,
                    "criteria": {"compare": "contains", "unread": True},
                },
            }
        ]

        field = matches(form)[0].query_one(FindValue)

        assert form.focused is field
        assert field.cursor_position == 0 and field.selection.is_empty

        await pilot.press("enter")
        await back(pilot, app)

    assert [terms(each) for each in searches(scene)] == [
        [("From", "noreply@github.com")]
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "x", "header", "value"),
    [
        ("Subject", 3, "Subject", ""),
        # The gap after the name, then the value's first column, and the
        # end of a line whose value is short.
        ("Subject", 16, "Subject", ""),
        ("Subject", 18, "Subject", "[repo] New issue"),
        ("Subject", 51, "Subject", "[repo] New issue"),
        ("Cc", 3, "Cc", ""),
        ("Cc", 30, "Cc", ""),
    ],
)
async def test_check_16_a_click_picks_the_part_it_lands_on(
    scene, size, key, x, header, value
):
    """Break: pick by the highlight, not by where the click was."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        overlay = await drop(pilot, form)
        content = overlay.content_region
        y = at(overlay, key)

        await pilot.click(
            offset=(content.x + x, content.y + y - overlay.scroll_offset.y)
        )
        await settle(pilot, lambda: lines(form)[0][0] == header)

        if value:
            await filled(pilot, form, value)

        await pilot.pause(0.1)

        assert lines(form)[0] == (header, value)
        assert form.focused is matches(form)[0].query_one(FindValue)

    assert len(reads(scene)) == bool(value)


# ----------------------------------------------------------------------------
async def test_check_17_a_typed_value_is_kept_or_replaced(scene, size):
    """Break: empty the row at every pick."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await pilot.press(*"boss")
        await take(pilot, form, "List-Id")

        assert lines(form)[0] == ("List-Id", "boss")

        await take(pilot, form, "List-Id", value=True)
        await filled(pilot, form, "repo.github.com")

        assert lines(form)[0] == ("List-Id", "repo.github.com")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("header", ["Subject", "From", BODY, OTHER])
async def test_check_18_a_picked_value_goes_with_header_alone(
    scene, size, header
):
    """Break: keep whatever the row holds."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")
        await take(pilot, form, header)

        assert matches(form)[0].text() == ""

        if header == OTHER:
            await settle(pilot, lambda: isinstance(form.focused, HeaderName))

        else:
            assert form.focused is matches(form)[0].query_one(FindValue)


# ----------------------------------------------------------------------------
async def test_check_19_only_the_row_picked_in_changes(scene, size):
    """Break: read every row's value again at a pick."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")
        pick(form, "#match", "any")
        form.query_one("#find-limit", Select).value = 100
        form.query_one("#find-folder", Select).value = "Archive"
        await pilot.pause()
        await take(pilot, form, "List-Id", value=True, row=1)
        await filled(pilot, form, "repo.github.com", 1)

        assert form.params() == {
            "folder": "Archive",
            "limit": 100,
            "filter": {
                "version": 1,
                "criteria": {
                    "match": "any",
                    "compare": "contains",
                    "terms": [
                        {"header": "From", "value": "noreply@github.com"},
                        {"header": "List-Id", "value": "repo.github.com"},
                    ],
                },
            },
        }

    assert [each["like"]["derive"] for each in reads(scene)] == [
        "From",
        "List-Id",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("picked", [False, True], ids=["typed", "picked"])
async def test_check_20_a_value_of_the_last_search_is_left_alone(
    scene, size, picked
):
    """The second trap: it may be another message's. Break: read a value
    that came back again when the comparison changes."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)

        if picked:
            await take(pilot, form, "From", value=True)
            await filled(pilot, form, "noreply@github.com")

        else:
            await pilot.press(*"boss")

        await pilot.press("enter")
        await back(pilot, app)
        await pilot.press("down")
        await settle(pilot, lambda: bool(app.screen.message))
        before = len(reads(scene))
        form = await open_find(pilot, app)
        value = "noreply@github.com" if picked else "boss"

        assert lines(form)[0] == ("From", value)

        pick(form, "#compare", "is")
        await pilot.pause(0.3)

        assert lines(form)[0] == ("From", value)

    assert len(reads(scene)) == before


# ----------------------------------------------------------------------------
async def test_check_21_a_picked_value_follows_the_comparison(scene, size):
    """Break: leave it, or change one the user has edited."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")

        pick(form, "#compare", "is")
        await filled(pilot, form, GITHUB)

        pick(form, "#compare", "matches")
        await filled(pilot, form, "*noreply@github.com*")

        matches(form)[0].query_one(FindValue).focus()
        await pilot.press("home", "x")
        pick(form, "#compare", "contains")
        await pilot.pause(0.3)

        assert lines(form)[0] == ("From", "x*noreply@github.com*")

    assert len(reads(scene)) == 3


# ----------------------------------------------------------------------------
async def test_check_22_several_addresses(scene, size):
    """Break: drop the line at the first edit, or for an address still in
    its brackets."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "To", value=True)
        await settle(pilot, lambda: hint(form) == SEVERAL)

        assert drawn_whole(app, SEVERAL)

        field = matches(form)[0].query_one(FindValue)

        for value, said in (
            ("Amy Example <amy@example.com>", EDITED),
            ("amy@example.com", IN_VALUE),
        ):
            field.value = value
            await pilot.pause()

            assert hint(form) == said

        await pilot.press("enter")
        await back(pilot, app)

    assert [terms(each) for each in searches(scene)] == [
        [("To", "amy@example.com")]
    ]


# ----------------------------------------------------------------------------
async def test_check_22_the_advice_goes_with_the_value(scene, size):
    """Break: say it beside an empty field, or again as more is typed."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "To", value=True)
        await settle(pilot, lambda: hint(form) == SEVERAL)
        field = matches(form)[0].query_one(FindValue)

        for value in ("", "Amy B"):
            field.value = value
            await pilot.pause()

            assert hint(form) == IN_VALUE


# ----------------------------------------------------------------------------
async def test_check_22_several_addresses_by_comparison(scene, size):
    """Break: word a pattern's as the other's, or say it of a whole
    value."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        pick(form, "#compare", "matches")
        await pilot.pause()
        await take(pilot, form, "To", value=True)
        await settle(pilot, lambda: hint(form) == SEVERAL_PATTERN)

        assert drawn_whole(app, SEVERAL_PATTERN)

        pick(form, "#compare", "is")
        await filled(pilot, form, THREE)

        assert hint(form) in (IN_VALUE, ELSEWHERE)

        pick(form, "#compare", "matches")
        await settle(pilot, lambda: hint(form) == SEVERAL_PATTERN)
        field = matches(form)[0].query_one(FindValue)
        field.value = "*Amy Example <amy@example.com>*"
        await pilot.pause()

        assert hint(form) == EDITED_PATTERN

        field.value = "*amy@example.com*"
        await pilot.pause()

        assert hint(form) in (IN_VALUE, ELSEWHERE)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "value", "count"),
    [
        ("Cc", '"Example, Amy" <amy@example.com>', 0),
        ("Cc", '"a@b, c@d" <amy@example.com>', 0),
        ("Reply-To", "amy@example.com, ben@example.com", 2),
        ("X-List", "amy@example.com, ben@example.com", 0),
    ],
)
def test_check_22_what_counts_as_several(header, value, count):
    """Break: count commas or ``@`` signs."""
    said = advice(header, value, "contains", False)

    assert (f"these {count} addresses" in said) if count else said == ""


# ############################################################################
# The wait and failures
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("way", ["enter", "ctrl+s", "button", "three"])
async def test_check_23_a_search_in_the_wait_runs_once_after_it(
    scene, size, way
):
    """Break: ignore it, search without the value, or search for each
    press."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        await settle(
            pilot,
            lambda: hint(form).startswith("Reading From's value ... 1 s"),
        )

        assert hint(form) == "Reading From's value ... 1 s Esc stops it"

        if way == "button":
            form.query_one("#search", Button).press()

        elif way == "three":
            await pilot.press("enter", "enter", "enter")

        else:
            await pilot.press(way)

        await settle(
            pilot,
            lambda: hint(form).startswith("Will search with From's value"),
        )

        assert hint(form).endswith("s Esc stops it")
        assert searches(scene) == [] and app.screen is form

        scene.release()
        await back(pilot, app)
        await pilot.pause(0.2)

    assert [terms(each) for each in searches(scene)] == [
        [("From", "noreply@github.com")]
    ]


# ----------------------------------------------------------------------------
async def test_check_24_escape_stops_the_wait_then_closes_find(scene, size):
    """Break: close Find at the first Escape, or keep the search."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        before = listed(app, app.screen_stack[-2])
        await take(pilot, form, "List-Id", value=True)
        await stuck(pilot, scene)
        await pilot.press("enter", "escape")
        await settle(pilot, lambda: hint(form) == STOPPED)

        assert app.screen is form
        assert lines(form)[0] == ("List-Id", "")

        scene.release()
        await pilot.pause(0.3)

        assert app.screen is form and hint(form) == STOPPED

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert listed(app) == before

    assert searches(scene) == []


# ----------------------------------------------------------------------------
async def test_check_25_what_is_typed_in_the_wait_stays(scene, size):
    """Break: fill in whatever the row holds. With nothing to wait for, a
    search goes at once."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        await pilot.press(*"boss")
        scene.release()
        await pilot.pause(0.3)

        assert lines(form)[0] == ("From", "boss")

        await pilot.press("enter")
        await back(pilot, app)

    assert [terms(each) for each in searches(scene)] == [[("From", "boss")]]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("button", ["close", "clear"])
async def test_check_26_close_and_clear_in_the_wait(scene, size, button):
    """Break: refuse them, or leave the request with mailctl."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        form.query_one(f"#{button}", Button).press()
        await back(pilot, app)
        await settle(
            pilot,
            lambda: "$/cancelRequest" in scene.seen().get("methods", []),
        )
        before = listed(app)
        scene.release()
        await pilot.pause(0.3)

        assert isinstance(app.screen, MailScreen)
        assert listed(app) == before

    expected = [{"folder": "INBOX.Lists"}] if button == "clear" else []

    assert searches(scene) == expected


# ----------------------------------------------------------------------------
async def test_check_27_two_rows_waited_for_are_both_filled(scene, size):
    """Break: ask for the second alone once the first is dropped."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        await take(pilot, form, "Subject", value=True, row=1)
        await filled(pilot, form, "noreply@github.com")
        await filled(pilot, form, "[repo] New issue", 1)

    assert reads(scene)[-1]["like"]["derive"] == "From,Subject"


# ----------------------------------------------------------------------------
async def test_check_27_the_line_counts_two_values(scene, size):
    """Break: name the first alone. The second request is the one held."""
    scenery(scene, **HOLD, hold_from=4)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")
        await take(pilot, form, "Subject", value=True, row=1)
        await filled(pilot, form, "[repo] New issue", 1)
        pick(form, "#compare", "is")
        await stuck(pilot, scene)
        await settle(
            pilot, lambda: hint(form).startswith("Reading 2 values ...")
        )
        await pilot.press("ctrl+s")

        assert hint(form).startswith("Will search with 2 values ...")


# ----------------------------------------------------------------------------
GONE = {
    "code": "no_such_message",
    "message": "there is no message with uid 41 in 'INBOX.Lists'.",
}
LOST = {
    "code": "connection_failed",
    "message": "the mail server did not answer",
    "fields": {"login_sent": True},
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("search", [False, True], ids=["alone", "searching"])
@pytest.mark.parametrize("why", ["gone", "older", "lost"])
async def test_checks_28_and_29_a_value_that_cannot_be_read(
    scene, size, why, search
):
    """Break: show nothing over Find, or keep the search to run after the
    popup."""
    older: dict[str, Any] = {
        "like_refusal": "unknown parameter(s) build_filter, like"
    }
    scenery(scene, **HOLD, **(older if why == "older" else {}))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)

        if why != "older":
            document = json.loads(scene.path.read_text(encoding="utf-8"))
            failure = {**(GONE if why == "gone" else LOST), "from": 2}
            scene.write(
                **document,
                failures={"mail.search": [{**failure, "until": 5}]},
            )

        await take(pilot, form, "From", value=True)

        if search:
            await pilot.press("enter")

        await settle(
            pilot,
            lambda: (
                scene.seen().get("held") == "mail.search"
                or isinstance(app.screen, ErrorScreen)
            ),
        )
        scene.release()
        heading, said = await error_popup(pilot, app)

        assert heading == "Read the header's value"
        assert app.screen_stack[-2] is form

        words = {
            "gone": GONE["message"],
            "older": "build_filter",
            "lost": LOST["message"],
        }[why]

        assert words in " ".join(said)
        assert "Type the value yourself." in " ".join(said)

        await pilot.press("escape")
        await reach(pilot, app, FindScreen)
        await pilot.pause(0.2)

        assert app.screen is form
        assert lines(form)[0] == ("From", "")
        assert form.focused is matches(form)[0].query_one(FindValue)
        assert hint(form) == NOT_READ
        assert searches(scene) == []

        await pilot.press(*"boss", "enter")
        await settle(pilot, lambda: len(searches(scene)) == 1)

        assert terms(searches(scene)[0]) == [("From", "boss")]


# ----------------------------------------------------------------------------
async def test_a_declined_password_is_said_under_the_form(scene, size):
    """No popup: the user has only just answered. Break: treat it as any
    other failure."""
    declined = {"code": "password_declined", "message": "no password"}
    scenery(scene, failures={"mail.search": [{**declined, "from": 2}]})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await settle(pilot, lambda: hint(form).startswith("No password"))

        assert hint(form) == "No password given; type the value yourself."
        assert app.screen is form and lines(form)[0] == ("From", "")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("search", [False, True], ids=["alone", "searching"])
async def test_check_30_a_value_no_field_can_show(scene, size, search):
    """Break: put its escapes in the field, or search without it."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "X-Odd", value=True)
        await stuck(pilot, scene)

        if search:
            await pilot.press("enter")

        await answered(pilot, scene, form)

        assert app.screen is form
        assert lines(form)[0] == ("X-Odd", "")
        assert hint(form) == CANT_SHOW

    assert searches(scene) == []


# ############################################################################
# What must not change
# ############################################################################


# ----------------------------------------------------------------------------
async def test_checks_31_and_43_the_filter_forms_list_is_as_it_was(
    scene, size
):
    """Break: give the filter form Find's list."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        match = matches(app.screen)[0]
        select = match.query_one(HeaderSelect)
        select.focus()
        await pilot.press("enter")
        overlay = match.query_one(SelectOverlay)
        await settle(pilot, lambda: overlay.has_focus)
        before = overlay.highlighted

        assert not isinstance(overlay, PartOverlay)
        assert not overlay.border_subtitle

        await pilot.press("left", "right")

        assert overlay.highlighted == before and not overlay.border_subtitle

        # Letters find a value too, and names are cut at their end.
        await pilot.press(*"noreply")
        await pilot.pause()

        assert overlay.highlighted == 0

        names = [
            str(overlay.get_option_at_index(index).prompt)[:17].strip()
            for index in range(overlay.option_count)
        ]

        assert names.count("X-GitHub-Recipi…") == 2
        assert overlay.virtual_size.height == overlay.option_count

        await pilot.press("enter")
        await settle(pilot, lambda: match.text() == GITHUB)


# ----------------------------------------------------------------------------
async def test_check_32_a_pick_marks_nothing_read(scene, size):
    """Break: open the message to read a value of it."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        methods = len(scene.seen()["methods"])
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")

        assert scene.seen()["methods"][methods:] == ["mail.search"]


# ############################################################################
# A search remembered
# ############################################################################


# ----------------------------------------------------------------------------
async def type_there(pilot, form) -> None:
    await pilot.press("x")


async def type_elsewhere(pilot, form) -> None:
    matches(form)[1].query_one(FindValue).focus()
    await pilot.press("x")


async def pick_elsewhere(pilot, form) -> None:
    await take(pilot, form, "Subject", row=1)


async def add_a_row(pilot, form) -> None:
    await pilot.press("ctrl+n")


async def change_the_folder(pilot, form) -> None:
    form.query_one("#find-folder", Select).value = "Archive"


async def change_how_many(pilot, form) -> None:
    form.query_one("#find-limit", Select).value = 100


async def change_any_or_every(pilot, form) -> None:
    pick(form, "#match", "any")


async def change_the_comparison(pilot, form) -> None:
    pick(form, "#compare", "is")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("change", "waits"),
    [
        (type_there, False),
        (type_elsewhere, True),
        (pick_elsewhere, True),
        (add_a_row, True),
        (change_the_folder, True),
        (change_how_many, True),
        (change_any_or_every, True),
        (change_the_comparison, True),
    ],
)
async def test_check_33_a_change_drops_the_search(scene, size, change, waits):
    """Break: close Find under the user's hands."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        await settle(pilot, lambda: hint(form).startswith("Reading"))
        await pilot.press("enter")
        await settle(pilot, lambda: hint(form).startswith("Will search"))
        await change(pilot, form)
        await settle(pilot, lambda: not hint(form).startswith("Will search"))

        # The comparison's own request is not held, so it is over by now.
        if waits and change is not change_the_comparison:
            assert hint(form).startswith("Reading From's value")

        scene.release()
        await settle(pilot, lambda: not form.reading)
        await pilot.pause(0.2)

        assert app.screen is form

    assert searches(scene) == []


# ----------------------------------------------------------------------------
async def test_check_33_moving_the_focus_does_not_drop_it(scene, size):
    """Break: drop it at any key."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        await pilot.press("enter", "tab")
        scene.release()
        await back(pilot, app)

    assert [terms(each) for each in searches(scene)] == [
        [("From", "noreply@github.com")]
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "value", "said"),
    [("To", THREE, SEVERAL), ("Subject", "Re: [repo] New issue", REPLIES)],
)
async def test_check_34_advice_comes_before_the_search(
    scene, size, header, value, said
):
    """Break: search, with the advice gone before it is read."""
    scenery(scene, {header: value}, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, header, value=True)
        await stuck(pilot, scene)
        await pilot.press("enter")
        await answered(pilot, scene, form)

        assert app.screen is form
        assert hint(form) == said and drawn_whole(app, said)
        assert searches(scene) == []

        await pilot.press("enter")
        await back(pilot, app)

    assert [terms(each) for each in searches(scene)] == [[(header, value)]]


# ----------------------------------------------------------------------------
async def test_check_35_what_a_row_needs_comes_before_the_wait(scene, size):
    """Break: remember a search the form is not ready for."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await pilot.press("ctrl+n")
        await settle(pilot, lambda: len(matches(form)) == 3)
        matches(form)[2].query_one(MatchValue).value = "x"
        await pilot.pause()
        await take(pilot, form, "From", value=True)
        await stuck(pilot, scene)
        await pilot.press("enter")
        await pilot.pause()

        assert form.focused is matches(form)[2].query_one(HeaderSelect)

        await answered(pilot, scene, form)

        assert app.screen is form
        assert lines(form)[0] == ("From", "noreply@github.com")

    assert searches(scene) == []


# ############################################################################
# A reply's subject
# ############################################################################


# ----------------------------------------------------------------------------
async def test_check_36_the_subject_of_a_reply(scene, size):
    """Break: name ``Re:`` without its space, which finds nothing."""
    scenery(scene, {"Subject": "Re: [repo] New issue"})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "Subject", value=True)
        await settle(pilot, lambda: hint(form) == REPLIES)

        assert drawn_whole(app, REPLIES)

        await pilot.press(*["delete"] * 4)

        assert lines(form)[0] == ("Subject", "[repo] New issue")
        assert hint(form) == IN_VALUE


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "compare", "quoted"),
    [
        ("RE: x", "contains", "'RE: '"),
        ("Re: re:  x", "contains", "'Re: re:  '"),
        ("Re:x", "contains", "'Re:'"),
        ("Re: " * 20, "contains", "Delete every 'Re: ' at its start to"),
        ("Re: x", "is", ""),
        ("*Re: x*", "matches", ""),
        ("Regarding", "contains", ""),
        ("Fwd: x", "contains", ""),
    ],
)
def test_check_36_what_is_quoted_and_when(value, compare, quoted):
    """Break: quote ``Re:`` whatever the subject has."""
    said = advice("Subject", value, compare, False)

    assert (quoted in said) if quoted else said == ""


# ----------------------------------------------------------------------------
async def test_check_37_no_line_without_a_value_or_beside_typed_text(
    scene, size
):
    """Break: say it at every pick of a header alone."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "Cc")

        assert lines(form)[0] == ("Cc", "") and hint(form) == IN_VALUE

        await pilot.press(*"boss")
        await take(pilot, form, "From")

        assert lines(form)[0] == ("From", "boss")
        assert hint(form) == IN_VALUE


# ############################################################################
# From one search to the next
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["unedited", "edited", "refused"])
async def test_check_38_a_pick_is_remembered_with_its_search(scene, size, how):
    """The second trap: a picked address must not end up beside Subject.
    Break: take every value that comes back as typed, or as picked."""
    changes: dict[str, Any] = (
        {
            "failures": {
                "mail.search": [
                    {
                        "code": "search_failed",
                        "message": "the search failed",
                        "from": 3,
                    }
                ]
            }
        }
        if how == "refused"
        else {}
    )
    scenery(scene, **changes)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")

        if how == "edited":
            await pilot.press("end", "x")

        await pilot.press("enter")

        if how == "refused":
            await reach(pilot, app, ErrorScreen)
            await pilot.press("escape")

        await back(pilot, app)
        form = await open_find(pilot, app)
        await take(pilot, form, "Subject")

        assert lines(form)[0] == (
            "Subject",
            "noreply@github.comx" if how == "edited" else "",
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("above", ["blank", "body"])
async def test_check_38_a_row_above_the_pick_is_not_counted(
    scene, size, above
):
    """The criteria list no blank row, and the body's apart. Break: count
    either among the terms."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)

        if above == "body":
            await take(pilot, form, BODY)
            await pilot.press(*"hello")

        await take(pilot, form, "From", value=True, row=1)
        await filled(pilot, form, "noreply@github.com", 1)
        await pilot.press("enter")
        await back(pilot, app)
        form = await open_find(pilot, app)

        assert lines(form)[0] == ("From", "noreply@github.com")

        await take(pilot, form, "Subject")

        assert lines(form)[0] == ("Subject", "")


# ----------------------------------------------------------------------------
async def test_check_39_a_search_is_the_same_picked_or_typed(scene, size):
    """Break: send which values were picked."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")
        await pilot.press("enter")
        await back(pilot, app)
        form = await open_find(pilot, app)
        field = matches(form)[0].query_one(Input)
        field.value = ""
        await pilot.pause()
        field.value = "noreply@github.com"
        await pilot.pause()
        await pilot.press("ctrl+s")
        await back(pilot, app)

    picked, typed = searches(scene)

    assert picked == typed
    assert set(picked) == {"folder", "filter"}


# ############################################################################
# How it is drawn
# ############################################################################


# ----------------------------------------------------------------------------
def spans(app, y: int) -> list[tuple[str, object, object, bool]]:
    """Row ``y`` of the screen, each column's character, colours and
    whether it is reversed."""
    found = []

    for segment in list(app.screen._compositor.render_strips())[y]:
        style = segment.style
        look = (
            style and style.color,
            style and style.bgcolor,
            bool(style and style.reverse),
        )

        for char in segment.text:
            found += [(char, *look)] * max(1, cell_len(char))

    return found


# ----------------------------------------------------------------------------
async def test_check_40_only_not_found_has_the_warning_colour(scene, size):
    """Break: draw the help as the warning. In the terminal theme, which
    names no colour, the bold alone tells them apart."""
    keep_settings(theme="dark")
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        quiet = overlay.styles.border_subtitle_color
        plain = overlay.styles.border_subtitle_style

        assert not plain.bold

        await pilot.press("right")

        assert overlay.styles.border_subtitle_color == quiet

        await pilot.press(*"zzz")
        await pilot.pause()

        loud = overlay.styles.border_subtitle_color

        assert overlay.border_subtitle == UNFOUND
        assert loud != quiet
        assert loud.hex.lower() == app.theme_variables["warning"].lower()
        assert overlay.styles.border_subtitle_style.bold


# ----------------------------------------------------------------------------
async def test_check_41_two_long_names_look_different(scene, size):
    """Break: cut a name at its end, or search it as it is cut."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        await pilot.press("end")
        await pilot.pause()

        drawn = screen_text(app)

        assert "X-GitHub…cipient amy " in drawn
        assert "X-GitHub…Address amy@example.com" in drawn

        overlay.search("recipient-a")

        assert overlay.highlighted == at(overlay, f"{RECIPIENT}-Address")


# ----------------------------------------------------------------------------
async def test_two_long_names_look_different_in_their_rows(scene, size):
    """Break: cut the chosen name at its end, unlike the list and the line
    under the form."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, RECIPIENT)
        await take(pilot, form, f"{RECIPIENT}-Address", row=1)

        drawn = screen_text(app)

        assert "│ X-GitHub…cipient ▼ │" in drawn
        assert "│ X-GitHub…Address ▼ │" in drawn
        assert hint(form).startswith("X-GitHub…Address chosen")


# ----------------------------------------------------------------------------
async def test_the_form_stays_put_as_the_line_under_it_changes(scene, size):
    """Break: let the line be one row high for a short one."""
    scenery(scene, **HOLD)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        form = await finding(pilot, app)

        def places() -> list[int]:
            return [
                each.region.y
                for each in (*form.query(FindValue), *form.query(Button))
            ]

        await pilot.pause()
        first = places()

        await take(pilot, form, "To", value=True)
        await settle(pilot, lambda: hint(form).startswith("Reading"))
        await pilot.pause()

        assert places() == first

        await answered(pilot, scene, form)

        assert hint(form) == SEVERAL and places() == first

        await pilot.press("x")
        await pilot.pause()

        assert hint(form) == EDITED and places() == first


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("theme", ["terminal", "dark", "light", "no colour"])
async def test_check_42_one_part_is_lit_on_its_own_columns(
    scene, size, monkeypatch, theme
):
    """Break: light the whole line. A person looks at it too."""
    if theme == "no colour":
        monkeypatch.setenv("NO_COLOR", "1")

    else:
        keep_settings(theme=theme)

    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        await pilot.pause()
        content = overlay.content_region
        here = content.y - overlay.scroll_offset.y

        def looks(row: int) -> list[tuple]:
            line = spans(app, here + row)

            return [
                each[1:]
                for each in line[content.x : content.x + content.width - 2]
            ]

        await pilot.press("home")
        await pilot.pause()
        header = looks(0)
        other = looks(1)
        await pilot.press("right")
        await pilot.pause()
        value = looks(0)

        # Without colour the reverse is what shows it, bold being faint
        # in many terminals; with it, the words must read on the cursor.
        if theme in ("terminal", "no colour"):
            assert header[0][2] and value[18][2]
            assert not header[18][2] and not value[0][2]

        else:
            for words, paper, _ in (header[0], value[18]):
                assert ratio(words, paper) >= 4.5

        def papers(columns: list[tuple]) -> set[tuple]:
            return {each[1:] for each in columns}

        plain = papers(other)

        assert len(plain) == 1
        assert papers(header[18:]) == papers(value[:18]) == plain
        assert papers(header[:18]) == papers(value[18:]) != plain


# ----------------------------------------------------------------------------
async def test_check_42_an_entry_with_no_value_is_lit_without_colour(
    scene, size, monkeypatch
):
    """Break: leave it to bold alone."""
    monkeypatch.setenv("NO_COLOR", "1")
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        await pilot.press("down", "down")
        await pilot.pause()
        content = overlay.content_region
        place = at(overlay, "Cc")

        assert overlay.highlighted == place

        line = spans(app, content.y + place - overlay.scroll_offset.y)

        assert line[content.x + 2][3]


# ----------------------------------------------------------------------------
async def test_the_part_under_the_mouse_is_the_one_a_click_picks(scene):
    """What lights up is what a click there picks. Break: light the
    header while the mouse is on the value."""
    keep_settings(theme="dark")
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        overlay = await drop(pilot, await finding(pilot, app))
        content = overlay.content_region
        y = content.y + at(overlay, "Subject")

        await pilot.hover(offset=(content.x + 30, y))
        await pilot.pause()

        line = spans(app, y)

        assert overlay.over_value
        assert line[content.x][2] != line[content.x + 30][2]

        await pilot.hover(offset=(content.x + 3, y))
        await pilot.pause()

        assert not overlay.over_value


# ############################################################################
# The comparison, where its values cannot be read
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["stopped", "refused"])
async def test_a_comparison_whose_values_do_not_come_is_put_back(scene, how):
    """So the value and the comparison never disagree, as in the filter
    form (#689). Break: leave the new comparison on."""
    scenery(scene, **HOLD, hold_from=3)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await finding(pilot, app)
        await take(pilot, form, "From", value=True)
        await filled(pilot, form, "noreply@github.com")

        if how == "refused":
            document = json.loads(scene.path.read_text(encoding="utf-8"))
            scene.write(**document, failures={"mail.search": [GONE]})

        pick(form, "#compare", "is")
        await stuck(pilot, scene)

        if how == "stopped":
            await pilot.press("escape")
            await settle(pilot, lambda: hint(form).startswith("Stopped"))

        else:
            scene.release()
            heading, _said = await error_popup(pilot, app)

            assert heading == "Change the comparison"

            await pilot.press("escape")
            await reach(pilot, app, FindScreen)

            assert "Couldn't change the comparison" in hint(form)

        assert "back as it was" in hint(form)
        assert form.query_one("#compare", RadioChoice).value == "contains"
        assert lines(form)[0] == ("From", "noreply@github.com")


# ----------------------------------------------------------------------------
def test_every_line_fits_two_at_56():
    """At 60x20 the line under the form has 56 columns, and two rows.
    Break: add a few words to the longest."""
    for words in (
        IN_VALUE,
        ELSEWHERE,
        WITHOUT.replace("From", "X-GitHub…Address"),
        STOPPED,
        NOT_READ,
        CANT_SHOW,
        SEVERAL,
        SEVERAL_PATTERN,
        EDITED,
        EDITED_PATTERN,
        REPLIES,
        advice("Subject", "Re: " * 20, "contains", False),
    ):
        assert len(textwrap.wrap(words, 56)) <= 2, words
