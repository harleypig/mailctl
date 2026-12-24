"""The filter list in run order, and the filter highlighted read whole in
the pane under it (#584, the operator's fourth and fifth notes; the
designer's checks 1 to 33), against the stub at 80x24."""

import copy

import pytest
from conftest import CAPABILITIES, grab_twice, reach, settle
from mailctl_tui.filterview import FilterText
from mailctl_tui.frame import KeyMapScreen, menu_entries
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen, ListEdge
from mailctl_tui.tips import LISTS
from rich.style import Style
from test_flow import error_popup
from test_legibility import text
from textual import events
from textual.widgets import DataTable, Rule, Static

SMALL = (80, 24)

REASON = (
    "'all-lists' carries stop and its conditions cover every case "
    "'newsletters' tests for"
)


# ----------------------------------------------------------------------------
def made(
    position: int,
    name: str,
    terms: list[tuple[str, str]],
    steps: list[tuple[str, str | None]],
    *,
    stops: bool = True,
    disabled: bool = False,
    compare: str = "contains",
) -> dict:
    """A filter as ``filter.list`` sends one mailctl can read back; one
    that is off with no ``document``, as mailctl sends every one (#521)."""
    actions: dict = {"stop": stops}

    for kind, argument in steps:
        if kind == "file":
            actions["move_to"] = argument

        elif kind == "flag":
            actions["flags"] = str(argument).split()

        elif kind == "discard":
            actions["discard"] = True

    built: dict = {
        "position": position,
        "name": name,
        "disabled": disabled,
        "stops": stops,
        "combinator": "anyof",
        "tests": [
            {
                "header": header,
                "match_type": compare,
                "keys": [value],
                "comparator": "i;ascii-casemap",
            }
            for header, value in terms
        ],
        "actions": [],
        "steps": [
            {"kind": kind, "argument": argument, "creates": False}
            for kind, argument in [
                *steps,
                *([("stop", None)] if stops else []),
            ]
        ],
        "unmodelled": [],
        "document": {
            "filter": {
                "version": 1,
                "criteria": {
                    "match": "any",
                    "compare": compare,
                    "terms": [
                        {"header": header, "value": value}
                        for header, value in terms
                    ],
                },
            },
            "actions": actions,
        },
        "document_error": None,
    }

    if disabled:
        built["document"] = None
        built["document_error"] = {
            "code": "filter_not_modelled",
            "message": f"filter {name!r} cannot be opened for editing: it is "
            "switched off",
        }

    return built


FIVE = {
    "version": 2,
    "filterset": "managesieve",
    "filters": [
        made(
            1,
            "github",
            [("List-Id", "github.com")],
            [("file", "INBOX.Lists.GitHub")],
        ),
        made(2, "all-lists", [("List-Id", ".")], [("file", "INBOX.Lists")]),
        made(
            3,
            "newsletters",
            [("From", "news@"), ("Subject", "newsletter")],
            [("file", "INBOX.News")],
        ),
        made(
            4,
            "amazon",
            [("From", "amazon.com")],
            [("flag", "\\Seen")],
            stops=False,
        ),
        made(
            5,
            "old-work",
            [("To", "me@oldjob.example")],
            [("discard", None)],
            stops=False,
            disabled=True,
            compare="is",
        ),
    ],
    "findings": [
        {
            "certainty": "certain",
            "broad": "all-lists",
            "narrow": "newsletters",
            "reason": REASON,
        }
    ],
}

BIG_MAIL = {
    "position": 6,
    "name": "big-mail",
    "disabled": False,
    "stops": False,
    "combinator": "anyof",
    "tests": [],
    "actions": [],
    "steps": [{"kind": "file", "argument": "INBOX.Big", "creates": False}],
    "unmodelled": ["size"],
    "document": None,
    "document_error": {
        "code": "not_modelled",
        "message": "filter 'big-mail' cannot be opened for editing: mailctl "
        "would write it differently",
    },
}

SOURCE = (
    '# rule:[big-mail]\nif size :over 10M {\n\tfileinto "INBOX.Big";\x07\n}'
)


# ----------------------------------------------------------------------------
def five(**changes) -> dict:
    document = copy.deepcopy(FIVE)
    document.update(changes)

    return document


# ----------------------------------------------------------------------------
def with_big(source: bool = True) -> dict:
    document = five()
    big = copy.deepcopy(BIG_MAIL)

    if source:
        big["source"] = SOURCE

    document["filters"].append(big)

    return document


# ----------------------------------------------------------------------------
def rows(app) -> list[str]:
    return text(app).splitlines()


# ----------------------------------------------------------------------------
def pane(app) -> list[str]:
    """The pane's lines, whole, scrolled or not."""
    return str(app.screen.query_one("#filter-text", Static).render()).split(
        "\n"
    )


# ----------------------------------------------------------------------------
def showing(app) -> str:
    """The name of the filter the pane shows, which its lines no longer
    carry: the row does (#584)."""
    return app.screen.shown


# ----------------------------------------------------------------------------
async def on_filters(pilot, app, size=SMALL) -> FiltersScreen:
    await settle(pilot, lambda: app.filters is not None)
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)
    screen = app.screen
    assert isinstance(screen, FiltersScreen)
    table = screen.query_one("#filters", DataTable)
    await settle(pilot, lambda: table.row_count == len(screen.names))
    await pilot.pause(0.2)

    return screen


# ----------------------------------------------------------------------------
async def shown_at(pilot, app, row: int) -> FiltersScreen:
    """The filter at ``row`` highlighted, and so in the pane."""
    screen = app.screen
    assert isinstance(screen, FiltersScreen)
    screen.query_one("#filters", DataTable).move_cursor(row=row)
    await pilot.pause(0.2)

    return screen


# ----------------------------------------------------------------------------
def click(table: DataTable, row: int, column: int) -> events.Click:
    """One click on the cell at ``row`` and ``column``, as the table's own
    drawing marks it."""
    return events.Click(
        table,
        1,
        1,
        0,
        0,
        1,
        False,
        False,
        False,
        style=Style(meta={"row": row, "column": column}),
    )


# ----------------------------------------------------------------------------
def cells(table: DataTable, row: int) -> list[str]:
    return [cell.plain for cell in table.get_row_at(row)]


# ############################################################################
# The list
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_heading_counts_the_filters_and_the_broken(scene):
    """Check 1, the operator's fifth note: the set's name, every filter,
    and the broken ones, with no stop legend under it. Break: count the
    findings marked ``?`` as broken, or put the legend back, and this
    goes red."""
    document = with_big()
    document["findings"].append(
        {
            "certainty": "possible",
            "broad": "github",
            "narrow": "amazon",
            "reason": "maybe",
        }
    )
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        drawn = rows(app)

        # newsletters can never run and big-mail cannot be read: 2.
        assert drawn[1].strip() == (
            "Filter set: managesieve (6 filters, 2 broken)"
        )
        assert drawn[2].split() == [
            "#",
            "On",
            "Filter",
            "When",
            "Then",
            "Stop",
        ]
        assert not screen.query("#filters-legend")
        assert "Read 6 filters." in drawn[-2]


# ----------------------------------------------------------------------------
async def test_none_broken_and_one_filter_read_as_words(scene):
    """Check 2. Break: always show ``, 0 broken``, or say ``1 filters``."""
    scene.write(capabilities=CAPABILITIES, filters=five(findings=[]))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)

        assert rows(app)[1].strip() == "Filter set: managesieve (5 filters)"

        one = five(findings=[])
        one["filters"] = one["filters"][:1]
        app.show_filters(one)
        await pilot.pause(0.2)

        assert screen.heading == "Filter set: managesieve (1 filter)"


# ----------------------------------------------------------------------------
async def test_a_long_set_name_is_cut_and_the_counts_never(scene):
    """Check 1 at 80 columns. Break: cut the whole line, and the counts
    go."""
    scene.write(capabilities=CAPABILITIES, filters=five(filterset="s" * 120))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        line = rows(app)[1].rstrip()

        assert line.startswith(" Filter set: sss")
        assert line.endswith("… (5 filters, 1 broken)")
        assert len(line) <= 80


# ----------------------------------------------------------------------------
async def test_the_rows_come_as_sent_and_nothing_sorts(scene):
    """Check 3. Break: sort the rows by position, and this goes red."""
    document = five()
    document["filters"] = [document["filters"][i] for i in (2, 0, 1)]
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)

        assert [cells(table, row)[0] for row in range(3)] == ["3", "1", "2"]


# ----------------------------------------------------------------------------
async def test_each_row_reads_its_state_in_words(scene):
    """Checks 5, 6, 7, 8. Break: put stop back in Then, or drop the dim,
    and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        got = [cells(table, row) for row in range(5)]

        assert [row[1] for row in got] == ["on", "on", "on !", "on", "off"]
        assert [row[5] for row in got] == ["stop"] * 3 + [""] * 2
        assert not any("stop" in row[4] for row in got)
        assert got[1][4] == "Move to INBOX.Lists"
        assert got[3][4] == "Mark read"
        assert got[4][4] == "Delete for good"
        assert got[0][4].startswith("Move to INBOX.Lists.")
        assert got[0][4].endswith("…")

        for row in got:
            for cell, full in zip(
                row, screen.rows[got.index(row)], strict=True
            ):
                assert cell == full or cell.endswith("…")

        assert all(
            Style.parse(str(cell.style)).dim for cell in table.get_row_at(4)
        )
        assert not any(
            Style.parse(str(cell.style)).dim for cell in table.get_row_at(3)
        )


# ----------------------------------------------------------------------------
async def test_a_possible_finding_reads_a_question_mark(scene):
    """Check 5's second half. Break: mark every finding ``!``."""
    document = five()
    document["findings"][0]["certainty"] = "possible"
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)

        assert cells(screen.query_one("#filters", DataTable), 2)[1] == "on ?"
        assert rows(app)[1].strip() == "Filter set: managesieve (5 filters)"


# ----------------------------------------------------------------------------
async def test_below_70_columns_when_is_not_drawn(scene):
    """Check 8. Break: keep When at any width."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=(60, 24)) as pilot:
        await on_filters(pilot, app)

        heading = next(row for row in rows(app) if row.split()[:1] == ["#"])

        assert heading.split() == ["#", "On", "Filter", "Then", "Stop"]


# ----------------------------------------------------------------------------
async def test_no_filters_says_so_in_the_pane(scene):
    """Check 10, the pane saying it in words. Break: leave the pane
    blank."""
    scene.write(capabilities=CAPABILITIES, filters=five(filters=[]))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters is not None)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.2)

        assert rows(app)[1].strip() == "Filter set: managesieve (0 filters)"
        assert pane(app) == [
            "No filters yet. a adds one; or, in Mail, a makes one from a "
            "message."
        ]
        assert not app.screen.query_one("#filters").display

        await pilot.press("right")
        await pilot.pause(0.1)

        assert "there is no filter to go to." in app.screen.note_words


# ----------------------------------------------------------------------------
async def test_a_list_that_cannot_be_read_says_so(scene):
    """Check 11. A popup says so at the start, over Mail (#584); closed,
    Filters says so too. Break: leave row 2, or the pane, blank on a
    refusal."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        refuse="filter.list",
        refusal_message="the server said no",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters_failed)

        assert await error_popup(pilot, app) == (
            "Read the filters",
            ["mailctl refused: the server said no", "Ctrl+R tries again."],
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.2)

        assert app.screen.note_words == (
            "Couldn't read the filters: mailctl refused. Ctrl+R tries again."
        )

        assert rows(app)[1].strip() == (
            "The filters could not be read. Ctrl+R tries again."
        )
        assert pane(app)[0].startswith(
            "No filter to show: the filters could not be read."
        )


# ----------------------------------------------------------------------------
async def test_bang_goes_to_the_next_filter_that_cannot_run(scene):
    """Check 13. Break: stop at the end instead of wrapping."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)

        await pilot.press("exclamation_mark")
        assert table.cursor_row == 2
        await pilot.press("exclamation_mark")
        assert table.cursor_row == 2

        # From below the only one, from the top again.
        table.move_cursor(row=3)
        await pilot.press("exclamation_mark")
        assert table.cursor_row == 2


# ----------------------------------------------------------------------------
async def test_bang_with_no_finding_says_so(scene):
    """Check 13, no findings."""
    scene.write(capabilities=CAPABILITIES, filters=five(findings=[]))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await pilot.press("exclamation_mark")
        await pilot.pause(0.1)

        assert screen.query_one("#filters", DataTable).cursor_row == 0
        assert "No filter here is broken." in screen.note_words


# ############################################################################
# The list over the filter
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_line_sits_under_the_last_filter(scene):
    """The operator, 2026-12-21: the line between the list and the filter
    sits under the last filter, the filter getting the room, at 80x24;
    the pane opens on When, not on the filter's name or state, which its
    row shows. Break: share the height half and half, or put the name
    back, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        view = screen.query_one(FilterText)
        await settle(pilot, lambda: table.region.height == 6)
        drawn = rows(app)

        assert isinstance(app.screen, FiltersScreen)
        # 24 rows: the menus, the heading, 6 for the list (its heading and
        # five filters), the line, 12 for the filter, the band, the tip
        # row and the status line.
        assert view.region.height == 12
        assert view.region.y == table.region.y + 7
        assert drawn[table.region.y + 5].split()[:3] == [
            "5",
            "off",
            "old-work",
        ]
        # A blank line under the line, then When (#584).
        assert drawn[view.region.y].strip() == ""
        assert drawn[view.region.y + 1].rstrip() == " When"
        assert "github" not in pane(app)[1]
        assert not any("Number 1 of 5" in line for line in pane(app))


# ----------------------------------------------------------------------------
async def test_the_pane_follows_the_highlight(scene):
    """The operator's fifth note, the coordinator's reading: the pane
    shows the filter highlighted as the highlight moves, from the top.
    Break: draw the pane once, or only on Enter."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        view = screen.query_one(FilterText)

        assert showing(app) == "github"

        await pilot.press("down", "down")
        await pilot.pause(0.2)

        assert showing(app) == "newsletters"
        # The list's number column says which it is; the status line
        # does not say it again (#584).
        assert str(screen.where_words()) == ""

        await pilot.press("j", "j", "j")
        await pilot.pause(0.2)

        # One mailctl cannot read back shows only its code (#584).
        assert showing(app) == "big-mail"
        assert pane(app)[1].rstrip() == " # rule:[big-mail]"
        view.scroll_end(animate=False)
        await pilot.pause(0.1)
        await pilot.press("k")
        await pilot.pause(0.2)

        assert showing(app) == "old-work"
        assert not screen.raw
        assert view.scroll_y == 0


# ----------------------------------------------------------------------------
async def test_home_and_end_go_to_the_first_and_last_filter(scene):
    """As g and G do. Break: leave them to the table, whose own go to its
    first and last column."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        last = len(screen.names) - 1
        table = screen.query_one("#filters", DataTable)

        for key, row in (("end", last), ("home", 0), ("G", last), ("g", 0)):
            await pilot.press(key)
            await settle(
                pilot,
                lambda row=row: (
                    table.cursor_row == row
                    and showing(app) == screen.names[row]
                ),
            )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("failed", [True, False], ids=["unread", "none"])
async def test_what_the_empty_pane_says_breaks_between_words(scene, failed):
    """At 60 columns. Break: draw the sentence as one line, which is cut
    wherever the pane ends."""
    scene.write(
        capabilities=CAPABILITIES,
        filters={**five(), "filters": []},
        **(
            {"refuse": "filter.list", "refusal_message": "no"}
            if failed
            else {}
        ),
    )
    app = scene.app()

    async with app.run_test(size=(60, 20)) as pilot:
        await settle(
            pilot, lambda: app.filters_failed or app.filters is not None
        )

        if failed:
            await reach(pilot, app, ErrorScreen)
            await pilot.press("escape")

        await reach(pilot, app, MailScreen)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: bool(pane(app)[0].strip()))
        said = app.screen.nothing_shown()
        drawn = [line.strip() for line in pane(app) if line.strip()]

        assert " ".join(drawn) == said
        assert len(drawn) > 1


# ----------------------------------------------------------------------------
async def test_enter_tab_and_esc_move_between_list_and_filter(scene):
    """Mail's mechanics: Enter or Tab takes the focus to the filter, the
    line over it heavy, and Esc from there back to the list. Break: let
    Esc do nothing in the pane."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        view = screen.query_one(FilterText)
        line = screen.query_one("#between", Rule)

        assert table.has_focus
        assert line.line_style == "solid"

        await pilot.press("enter")
        await pilot.pause(0.1)

        assert view.has_focus
        assert line.line_style == "heavy"

        await pilot.press("escape")
        await pilot.pause(0.1)

        assert table.has_focus
        assert isinstance(app.screen, FiltersScreen)

        await pilot.press("tab")
        await pilot.pause(0.1)

        assert view.has_focus

        await pilot.press("shift+tab", "escape")
        await pilot.pause(0.1)

        assert table.has_focus
        assert (
            "nothing to go back to; 1 to 3 change section."
            in screen.note_words
        )


# ----------------------------------------------------------------------------
async def test_a_click_highlights_and_a_second_opens_nothing(scene):
    """The operator, 2026-12-21: one click on a filter puts the focus on
    the list and the filter in the pane, and opens nothing, a click on
    the filter already highlighted included. Driven by Pilot, whose click
    Textual dispatches as a terminal's is. Break: let the table's own
    click handler run after the list's, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        view = screen.query_one(FilterText)
        view.focus()
        await pilot.pause(0.1)

        # Row 4 of the list is the fourth filter: its heading is row 0.
        await pilot.click(DataTable, offset=(6, 4))
        await pilot.pause(0.2)

        assert table.cursor_row == 3
        assert showing(app) == "amazon"
        assert table.has_focus
        assert app.screen is screen

        await pilot.click(DataTable, offset=(30, 4))
        await pilot.pause(0.2)

        assert table.cursor_row == 3
        assert table.has_focus
        assert app.screen is screen


# ----------------------------------------------------------------------------
async def test_the_filter_menu_on_the_list(scene):
    """Check 15. Break: put Reload in the first group, or show Left on the
    menu while the focus is where Left does something else."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        entries = menu_entries(app, screen, "Filter")

        assert [(e.command.description, e.keys) for e in entries] == [
            ("Open filter", "Enter"),
            ("Add a filter...", "a"),
            ("Edit filter...", "e"),
            ("Filter on...", "t"),
            ("Move in the order...", "m"),
            ("Apply to mail already here...", "x"),
            ("Raw source", "u"),
            ("Next broken filter", "!"),
            ("Previous filter", "Left"),
            ("Next filter", "Right"),
            ("Remove filter...", "Delete"),
            ("Reload", "Ctrl+R"),
        ]
        assert [e.command.group for e in entries] == [
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            1,
            1,
            1,
            2,
            3,
        ]
        # The first filter: nothing before it.
        assert [e.usable for e in entries][8:10] == [False, True]


# ----------------------------------------------------------------------------
async def test_left_and_right_step_from_the_list_and_the_filter(scene):
    """Checks 16 and 17, the operator's fifth note: Left and Right step to
    the filter before and after, from the list and from the pane, the
    focus staying where it is; at either end, they say so. Break: bind
    them on the list alone, and the pane's half goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        view = screen.query_one(FilterText)
        await shown_at(pilot, app, 2)
        await pilot.press("right")
        await pilot.pause(0.1)

        assert table.cursor_row == 3
        assert showing(app) == "amazon"
        assert table.has_focus

        await pilot.press("left")
        await pilot.pause(0.1)

        assert showing(app) == "newsletters"

        await pilot.press("enter", "right", "right")
        await pilot.pause(0.1)

        assert view.has_focus
        assert showing(app) == "old-work"
        assert view.scroll_x == 0

        await pilot.press("right")
        await pilot.pause(0.1)

        assert "This is the last filter." in screen.note_words
        assert view.max_scroll_x == 0

        await pilot.press("escape")
        await shown_at(pilot, app, 0)
        await pilot.press("left")
        await pilot.pause(0.1)

        assert "This is the first filter." in screen.note_words


# ----------------------------------------------------------------------------
async def test_square_brackets_step_no_more(scene):
    """The operator's fifth note: Left and Right replace ``[`` and ``]``.
    Break: keep the old keys bound."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await pilot.press("right_square_bracket", "enter")
        await pilot.press("right_square_bracket")
        await pilot.pause(0.1)

        assert screen.query_one("#filters", DataTable).cursor_row == 0


# ############################################################################
# The filter, laid out
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_filter_is_laid_out_as_the_form(scene):
    """Checks 18 to 21; the operator, 2026-12-21: a blank line first, no
    Order, which the list shows, and what stops it running under Then,
    with the stop note. Break: start values at column 16, or put Order
    back, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        drawn = pane(app)

        assert drawn[0].strip() == ""
        assert drawn[1].rstrip() == " When"
        assert drawn[2].rstrip() == (
            "   Mail matches  when any row below matches"
        )
        assert drawn[3].rstrip() == (
            "   In every row  the value appears anywhere in it"
        )
        assert drawn[4].rstrip() == '   From          "news@"'
        assert drawn[5].rstrip() == '   Subject       "newsletter"'
        assert drawn[6].strip() == ""
        assert drawn[7].rstrip() == " Then"
        assert drawn[8].rstrip() == "   Move it to    INBOX.News"
        assert drawn[9].rstrip() == (
            "   Later filters don't see the mail it takes."
        )
        assert drawn[10].startswith('   ! Never runs. Filter 2 "all-lists"')
        joined = " ".join(line.strip() for line in drawn[10:])

        assert f"mailctl's reason: {REASON}" in joined
        assert "Order" not in joined
        assert "Mail reaches it" not in joined
        assert "As the mail server" not in joined
        assert "# rule:" not in joined


# ----------------------------------------------------------------------------
async def test_the_filter_says_what_it_keeps_from_running(scene):
    """Checks 20, 22, 23."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 1)

        assert 'It keeps filter 3 "newsletters" from ever running.' in (
            "\n".join(pane(app))
        )

        await pilot.press("right", "right")
        await pilot.pause(0.1)
        assert "Later filters see it too." in "\n".join(pane(app))
        assert "Mark it read" in "\n".join(pane(app))
        await pilot.press("right")
        await pilot.pause(0.1)

        # Off is the row's to say, not the pane's (#584).
        assert showing(app) == "old-work"
        assert "Off:" not in "\n".join(pane(app))


# ----------------------------------------------------------------------------
async def test_a_long_value_wraps_in_the_value_column(scene):
    """Checks 24 and 25. Break: let the Static wrap at column 1."""
    document = five()
    long = "x" * 120
    document["filters"][3] = made(
        4,
        "amazon",
        [("X-GitHub-Reason-Long", long)],
        [("flag", "\\Seen")],
        stops=False,
    )
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 3)
        drawn = pane(app)
        # Two past the longest label, from column 4: 3 + 20 + 2.
        at = 3 + len("X-GitHub-Reason-Long") + 2
        first = next(
            i for i, line in enumerate(drawn) if "X-GitHub-Reason-Long" in line
        )

        assert drawn[first].index('"x') == at
        assert drawn[first - 2].index("when any") == at
        value = drawn[first][at:].rstrip()
        rest = first + 1

        while drawn[rest][:at].strip() == "" and drawn[rest].strip():
            assert drawn[rest][at] == "x"
            value += drawn[rest][at:].rstrip()
            rest += 1

        assert value == f'"{long}"'
        assert screen.query_one(FilterText).max_scroll_x == 0


# ############################################################################
# Can't be read back, and the code
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_filter_mailctl_cannot_read_back(scene):
    """The operator, 2026-12-21: a filter that can't be edited shows only
    its code, even where its parts could be put in words; u has nothing
    to switch to. Break: draw When for it, or let u hide the code, and
    this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 5)
        drawn = [line.rstrip() for line in pane(app)]

        assert drawn == [
            "",
            " # rule:[big-mail]",
            " if size :over 10M {",
            '     fileinto "INBOX.Big";\\x07',
            " }",
        ]
        assert not screen.wanted("source")
        await pilot.press("u")
        await pilot.pause(0.1)

        assert [line.rstrip() for line in pane(app)] == drawn
        assert "its code is all it shows" in screen.note_words

        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)

        assert "Can't edit 'big-mail':" in popup(app)
        assert "Can't edit" not in screen.note_words


# ----------------------------------------------------------------------------
def popup(app) -> str:
    """The popup's words, its lines joined as they wrap."""
    return " ".join(
        str(widget.render()).replace("\n", " ")
        for widget in app.screen.query(Static)
        if widget.id in ("cant-edit-why", "cant-edit-code")
    )


# ----------------------------------------------------------------------------
async def test_e_on_a_filter_that_cannot_be_edited_opens_a_popup(scene):
    """The operator, 2026-12-20: a filter that can't be edited shows the
    can't-edit message in a popup, its name and why, and how to read its
    code. Break: leave Edit filter dimmed, or say it on the status line,
    and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 5)
        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)
        words = popup(app)
        drawn = text(app)

        assert words.startswith(
            "Can't edit 'big-mail': filter 'big-mail' cannot be opened for "
            "editing: mailctl would write it differently"
        )
        # Such a filter shows only its code under the list.
        assert words.endswith(
            "Its code, as the mail server stores it, is shown under the list."
        )
        assert "Edit filter" in drawn
        assert "F10 menus" in drawn.splitlines()[0]


# ----------------------------------------------------------------------------
async def test_e_on_a_filter_that_can_be_edited_opens_the_form(scene):
    """No popup where the filter can be edited. Break: open the popup
    whatever the filter, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 1)
        await pilot.press("e")
        await reach(pilot, app, AddScreen)

        assert not any(
            isinstance(each, CantEditScreen) for each in app.screen_stack
        )


# ----------------------------------------------------------------------------
async def test_the_popup_says_nothing_of_code_where_there_is_none(scene):
    """The hint is there only where the filter's code is. Break: show it
    whatever the filter, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big(source=False))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 5)
        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)

        assert "Can't edit 'big-mail':" in popup(app)
        assert " code" not in popup(app)
        assert not app.screen.query("#cant-edit-code")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["enter", "escape", "click"])
@pytest.mark.parametrize("pane_focused", [False, True])
async def test_the_popup_closes_and_gives_the_focus_back(
    scene, how, pane_focused
):
    """Enter, Escape or a click on Close closes the popup; the focus is
    back where it was, on the same filter, and nothing was asked of the
    API. Break: leave Escape unbound, or move the cursor, and this goes
    red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        await shown_at(pilot, app, 5)

        if pane_focused:
            await pilot.press("enter")
            await settle(pilot, lambda: screen.query_one(FilterText).has_focus)

        before = list(scene.seen()["methods"])
        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)

        if how == "click":
            await pilot.click("#close")

        else:
            await pilot.press(how)

        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.1)

        assert table.cursor_row == 5
        assert showing(app) == "big-mail"

        if pane_focused:
            assert screen.query_one(FilterText).has_focus

        else:
            assert table.has_focus

        assert scene.seen()["methods"] == before


# ----------------------------------------------------------------------------
async def test_the_menu_and_the_command_list_open_the_popup_too(scene):
    """Edit filter is live on such a filter, so the key, the menu and the
    command list agree. Break: dim it again, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 5)
        entry = next(
            e
            for e in menu_entries(app, screen, "Filter")
            if e.command.action == "edit"
        )

        assert entry.usable

        await app.run_action(entry.command.action, screen)
        await reach(pilot, app, CantEditScreen)

        assert "Can't edit 'big-mail':" in popup(app)


# ----------------------------------------------------------------------------
async def test_a_long_reason_wraps_whole_in_the_popup(scene):
    """At 80 columns a long reason wraps inside the popup, every word
    of it drawn. Break: give the message ``text-wrap: nowrap`` and this
    goes red."""
    long = " ".join(f"word{index}" for index in range(40))
    filters = with_big()
    filters["filters"][5]["document_error"]["message"] = long
    scene.write(capabilities=CAPABILITIES, filters=filters)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 5)
        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)
        await pilot.pause(0.1)
        lines = text(app).splitlines()
        top = next(i for i, each in enumerate(lines) if "─ Edit" in each)
        bottom = next(i for i in range(top, len(lines)) if "└" in lines[i])
        # The popup's own lines, inside its sides, read as words: the pane
        # under it says the reason too, so the screen as a whole would not
        # show a cut one.
        inside = " ".join(
            line[line.index("│") + 1 : line.rindex("│")]
            for line in lines[top + 1 : bottom]
        ).split()

        assert all(len(line) <= 80 for line in lines)
        assert [w for w in inside if w.startswith("word")] == long.split()


# ----------------------------------------------------------------------------
async def test_u_switches_between_readable_and_raw(scene):
    """Check 28, and the operator, 2026-12-21: on a filter mailctl can
    read back, readable at first; u shows its code alone, a blank line
    first, its line breaks kept and no heading over it, and u again shows
    it readable, as Mail's u does a message; v does neither. Break: send
    the code through ``one_line``, add it under When and Then, or leave
    the switch on v, and this goes red."""
    document = five()
    document["filters"][2]["source"] = SOURCE
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)
        readable = [line.rstrip() for line in pane(app)]

        assert not screen.raw
        assert "# rule:" not in "\n".join(readable)

        await pilot.press("v")
        await pilot.pause(0.2)

        assert not screen.raw
        assert [line.rstrip() for line in pane(app)] == readable

        await pilot.press("u")
        await pilot.pause(0.2)

        assert [line.rstrip() for line in pane(app)] == [
            "",
            " # rule:[big-mail]",
            " if size :over 10M {",
            '     fileinto "INBOX.Big";\\x07',
            " }",
        ]

        entry = next(
            e
            for e in menu_entries(app, screen, "Filter")
            if e.command.action == "source"
        )

        assert entry.checked is True
        assert entry.keys == "u"

        await pilot.press("u")
        await pilot.pause(0.2)

        assert [line.rstrip() for line in pane(app)] == readable


# ----------------------------------------------------------------------------
async def test_raw_stays_raw_from_one_filter_to_the_next(scene):
    """As Mail's raw source stays on from one message to the next, the
    raw view stays on from one filter to the next. Break: put the
    readable view back on each new filter, and this goes red."""
    document = five()
    document["filters"][1]["source"] = "# rule:[all-lists]\nstop;"
    document["filters"][2]["source"] = SOURCE
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 1)
        await pilot.press("u")
        await pilot.pause(0.2)
        await pilot.press("down")
        await pilot.pause(0.2)

        assert screen.raw
        assert pane(app)[1].rstrip() == " # rule:[big-mail]"


# ----------------------------------------------------------------------------
async def test_raw_code_wraps_at_a_space(scene):
    """The operator, 2026-12-21: the raw view wraps at a space, so no
    word is cut; a run with no space wider than the pane is cut at its
    edge and shown whole across the lines; a line's leading spaces stay
    on its first line; nothing is escaped any less. At 80x24. Break: cut
    each line every so many columns, and this goes red."""
    words = " ".join(f"header{n:02d}" for n in range(20))
    run = "z" * 100
    document = five()
    document["filters"][2]["source"] = f"# {words}\n    if {words}\x07\n{run}"
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)
        await pilot.press("u")
        await pilot.pause(0.2)
        drawn = [line.rstrip() for line in pane(app)]
        room = screen.pane_width()

        assert all(len(line) <= room for line in drawn)
        # No word is cut: every piece is a whole word, the escape too.
        pieces = " ".join(drawn).split()

        assert [p for p in pieces if p.startswith("header")] == [
            p
            for p in (f"{words} {words}\\x07").split()
            if p.startswith("header")
        ]
        assert "header19\\x07" in pieces
        assert len(drawn) > 6
        assert drawn[1].startswith(" # header00")
        second = next(i for i, line in enumerate(drawn) if "if " in line)

        assert drawn[second].startswith("     if header00")
        # The long run, cut at the edge and whole across the lines.
        tail = [line for line in drawn if line.strip().startswith("z")]

        assert len(tail) == 2
        assert "".join(line.strip() for line in tail) == run


# ----------------------------------------------------------------------------
async def test_without_the_code_u_is_not_now(scene):
    """Check 29. Break: offer u whatever the list sends."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)
        entry = next(
            e
            for e in menu_entries(app, screen, "Filter")
            if e.command.action == "source"
        )

        assert not entry.usable

        await pilot.press("u")
        await pilot.pause(0.1)

        assert "mailctl doesn't send a filter's code yet." in screen.note_words


# ----------------------------------------------------------------------------
async def test_the_hint_about_u_is_a_tip_not_a_line_in_the_pane(scene):
    """The operator, 2026-12-21: the line about the raw view is a tip on
    Filters, on u, as Mail's is. Break: put the hint back in the pane,
    or leave the tip on v."""
    document = five()
    document["filters"][2]["source"] = "# rule:[newsletters]\nstop;"
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)

        assert "stores it" not in "\n".join(pane(app))
        assert (
            "Tip: u shows the filter's raw source, or its text again."
        ) in [tip.text() for tip in LISTS["filters-shown"]]


# ############################################################################
# Scrolling, keys, and reading again
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_long_filter_scrolls_in_the_pane_by_every_key(scene):
    """Check 31. Break: bind no j on the pane, and this goes red."""
    document = with_big()
    document["filters"][5]["source"] = SOURCE + "\n#" * 40
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 5)
        scroll = screen.query_one(FilterText)
        await pilot.press("enter")
        await pilot.pause(0.1)

        assert scroll.max_scroll_y > 0
        assert scroll.show_vertical_scrollbar

        for key in ("j", "down", "pagedown", "end"):
            before = scroll.scroll_y
            await pilot.press(key)
            await pilot.pause(0.1)

            assert scroll.scroll_y > before or scroll.scroll_y == (
                scroll.max_scroll_y
            ), key

        for key in ("g", "home"):
            await pilot.press("end")
            await pilot.pause(0.1)
            await pilot.press(key)
            await pilot.pause(0.1)

            assert scroll.scroll_y == 0, key

        scroll.post_message(
            events.MouseScrollDown(scroll, 5, 5, 0, 1, 0, False, False, False)
        )
        await pilot.pause(0.2)

        assert scroll.scroll_y > 0


# ----------------------------------------------------------------------------
async def test_ctrl_r_shows_the_filter_as_read(scene):
    """Check 32. Break: draw the pane once and never again."""
    later = five()
    later["filters"][2]["document"]["filter"]["criteria"]["terms"][0][
        "value"
    ] = "news-"
    scene.write(
        capabilities=CAPABILITIES, filters=five(), filters_reread=later
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: '"news-"' in "\n".join(pane(app)))


# ----------------------------------------------------------------------------
async def test_ctrl_r_on_a_filter_gone_says_so(scene):
    """Check 32's second half."""
    later = five()
    del later["filters"][2]
    scene.write(
        capabilities=CAPABILITIES, filters=five(), filters_reread=later
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)
        await pilot.press("ctrl+r")
        await settle(
            pilot,
            lambda: (
                '"newsletters" is no longer in the filter set.'
                in screen.note_words
            ),
        )

        assert showing(app) == "amazon"


# ----------------------------------------------------------------------------
async def test_an_edit_comes_back_to_the_same_filter(scene):
    """Section 4.2: the form's Esc comes back to the filter, highlighted
    and shown, the focus where it was."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)
        await pilot.press("enter", "e")
        await reach(pilot, app, AddScreen)
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.1)

        assert screen.query_one("#filters", DataTable).cursor_row == 2
        assert showing(app) == "newsletters"
        assert screen.query_one(FilterText).has_focus


# ----------------------------------------------------------------------------
async def test_a_rename_keeps_the_filter_highlighted(scene):
    """The operator's fifth note: after the form closes, the same filter is
    highlighted under its new name, wherever the new list puts it. Break:
    keep the cursor on its row number alone."""
    later = five()
    renamed = later["filters"].pop(2)
    renamed["name"] = "news"
    later["filters"].append(renamed)
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        await pilot.press("e")
        await reach(pilot, app, AddScreen)
        form = app.screen
        assert isinstance(form, AddScreen)
        form.renamed("news")
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        app.show_filters(later)
        await pilot.pause(0.2)

        assert screen.query_one("#filters", DataTable).cursor_row == 4
        assert showing(app) == "news"


# ----------------------------------------------------------------------------
async def test_state_reads_without_colour(scene, monkeypatch):
    """Check 33: off, a finding and stop read by their words under
    NO_COLOR, on the list and in the pane."""
    monkeypatch.setenv("NO_COLOR", "1")
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        drawn = rows(app)
        top = next(
            i for i, row in enumerate(drawn) if row.split()[:1] == ["#"]
        )

        assert drawn[top + 3].split()[:3] == ["3", "on", "!"]
        assert drawn[top + 3].rstrip().endswith("stop")
        assert drawn[top + 5].split()[:2] == ["5", "off"]

        await shown_at(pilot, app, 2)
        view = "\n".join(pane(app))

        assert "! Never runs." in view
        assert "Later filters don't see the mail it takes." in view


# ############################################################################
# Every finding can be read, however many (#503 - findings clipped)
# ############################################################################


# ----------------------------------------------------------------------------
def shadowed(count: int) -> dict:
    """One filter that keeps the ``count`` after it from ever running, and
    a finding for each."""
    names = [f"dead-{n}" for n in range(1, count + 1)]

    return five(
        filters=[
            made(1, "all-lists", [("List-Id", ".")], [("file", "INBOX.L")]),
            *[
                made(
                    n, name, [("List-Id", f"{name}.x")], [("file", "INBOX.X")]
                )
                for n, name in enumerate(names, 2)
            ],
        ],
        findings=[
            {
                "certainty": "certain",
                "broad": "all-lists",
                "narrow": name,
                "reason": f"'all-lists' carries stop and its conditions "
                f"cover every case '{name}' tests for",
            }
            for name in names
        ],
    )


# ----------------------------------------------------------------------------
def in_sight(app) -> str:
    """What the pane has on the screen now, its lines joined: never what is
    scrolled out of it, which ``pane`` gives too."""
    region = app.screen.query_one(FilterText).region
    drawn = rows(app)[region.y : region.bottom]

    return " ".join(" ".join(drawn).split())


# ----------------------------------------------------------------------------
async def test_twelve_findings_can_all_be_read_in_a_short_terminal(scene):
    """Under the filter that causes them, by the keys and by the wheel, and
    each with its reason under the filter it is about. Break: give
    FilterText ``overflow-y: hidden`` and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=shadowed(12))
    app = scene.app()
    wanted = [
        f'It keeps filter {n + 1} "dead-{n}" from ever running.'
        for n in range(1, 13)
    ]

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        scroll = screen.query_one(FilterText)

        assert "(13 filters, 12 broken)" in rows(app)[1]
        assert scroll.max_scroll_y > 0
        assert scroll.show_vertical_scrollbar

        async def by_key() -> None:
            await pilot.press("j")

        async def by_wheel() -> None:
            scroll.post_message(
                events.MouseScrollDown(
                    scroll, 5, 5, 0, 1, 0, False, False, False
                )
            )

        await pilot.press("enter")

        for step in (by_key, by_wheel):
            await pilot.press("home")
            await settle(pilot, lambda: scroll.scroll_y == 0)
            seen = in_sight(app)

            assert wanted[-1] not in seen

            for _ in range(int(scroll.max_scroll_y)):
                await step()
                await pilot.pause(0.1)
                seen += in_sight(app)

            assert [words for words in wanted if words not in seen] == []

        await pilot.press("escape")

        for n in range(1, 13):
            await pilot.press("exclamation_mark")
            await settle(pilot, lambda n=n: showing(app) == f"dead-{n}")
            await pilot.press("enter", "end")
            await pilot.pause(0.1)

            assert f"cover every case 'dead-{n}' tests for" in in_sight(app)

            await pilot.press("escape")


# ----------------------------------------------------------------------------
async def test_a_filter_named_by_many_findings_counts_once(scene):
    """The heading counts filters, not findings. Break: count the findings
    and it says 12 broken."""
    document = five()
    document["findings"] *= 12
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)

        assert "(5 filters, 1 broken)" in rows(app)[1]


# ----------------------------------------------------------------------------
async def test_two_findings_fit_without_a_scrollbar(scene):
    scene.write(capabilities=CAPABILITIES, filters=shadowed(2))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        scroll = screen.query_one(FilterText)

        assert '3 "dead-2" from ever running.' in in_sight(app)
        assert scroll.max_scroll_y == 0
        assert not scroll.show_vertical_scrollbar


# ############################################################################
# The line between the list and the filter, and what counts as broken
# ############################################################################


# ----------------------------------------------------------------------------
def many(count: int) -> dict:
    """A filter set of ``count`` filters mailctl can read back."""
    return five(
        findings=[],
        filters=[
            made(n, f"f{n}", [("From", f"a{n}@")], [("file", "INBOX.X")])
            for n in range(1, count + 1)
        ],
    )


# ----------------------------------------------------------------------------
def list_height(app) -> int:
    return app.screen.query_one("#filters", DataTable).region.height


# ----------------------------------------------------------------------------
async def test_many_filters_take_half_the_room_and_scroll(scene):
    """The operator: the list never takes more than half the screen; with
    more filters than that, it scrolls. 18 rows shared at 80x24, so 9.
    Break: drop the cap and the list takes every row it can."""
    scene.write(capabilities=CAPABILITIES, filters=many(30))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await settle(pilot, lambda: list_height(app) == 9)

        assert screen.query_one(FilterText).region.height == 9
        await pilot.press("plus")
        await pilot.pause(0.1)

        assert list_height(app) == 9
        assert "half the room, is the most" in screen.note_words


# ----------------------------------------------------------------------------
async def test_keys_move_the_line_and_stop_at_half_and_the_last(scene):
    """- shortens the list, + lengthens it, never past the last filter,
    and = puts the line back under it; kept for the next run. Break: let
    + pass the last filter and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await settle(pilot, lambda: list_height(app) == 6)
        await pilot.press("minus", "minus")
        await settle(pilot, lambda: list_height(app) == 4)

        assert app.filter_list == 4
        assert "Filter list: 4 rows." in screen.note_words

        await pilot.press(*["minus"] * 5)
        await settle(pilot, lambda: list_height(app) == 2)

        assert "2 rows is the fewest" in screen.note_words

        await pilot.press(*["plus"] * 9)
        await settle(pilot, lambda: list_height(app) == 6)

        assert "every filter shows already" in screen.note_words
        assert app.filter_list == 0

        await pilot.press("minus", "equals_sign")
        await settle(pilot, lambda: list_height(app) == 6)

        assert app.filter_list == 0


# ----------------------------------------------------------------------------
async def test_a_drag_moves_the_line_within_half(scene):
    """The line follows the pointer, stops at half the room, a double
    click puts it back, and Escape during a drag undoes it. Break: drop
    the cap on a drag and the list passes 9 rows."""
    scene.write(capabilities=CAPABILITIES, filters=many(30))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await settle(pilot, lambda: list_height(app) == 9)
        edge = screen.query_one("#between", Rule)
        top = screen.query_one("#filters", DataTable).region.y

        await pilot.mouse_down(None, offset=(5, edge.region.y))
        await pilot.hover(None, offset=(5, top + 4))
        await settle(pilot, lambda: list_height(app) == 4)

        assert edge.line_style == "heavy"

        await pilot.hover(None, offset=(5, top + 20))
        await settle(pilot, lambda: list_height(app) == 9)
        await pilot.hover(None, offset=(5, top + 3))
        await settle(pilot, lambda: list_height(app) == 3)
        await pilot.press("escape")
        await settle(pilot, lambda: list_height(app) == 9)

        assert app.mouse_captured is None
        assert screen.drag_from is None

        await pilot.press("minus", "minus")
        await settle(pilot, lambda: list_height(app) == 7)
        await pilot.double_click(None, offset=(5, top + 7))
        await settle(pilot, lambda: list_height(app) == 9)


# ----------------------------------------------------------------------------
async def test_escape_during_a_drag_leaves_a_reload_waiting(scene):
    """As on Mail: Escape puts the line back, and the filters are still
    being read (#705). Break: offer Stop while a drag is on."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=many(30),
        hold="filter.list",
        hold_from=2,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await settle(pilot, lambda: list_height(app) == 9)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: screen.wait is not None)
        edge = screen.query_one("#between", Rule)
        top = screen.query_one("#filters", DataTable).region.y
        await pilot.mouse_down(None, offset=(5, edge.region.y))
        await pilot.hover(None, offset=(5, top + 4))
        await settle(pilot, lambda: list_height(app) == 4)
        await pilot.press("escape")
        await settle(pilot, lambda: list_height(app) == 9)

        assert screen.drag_from is None
        assert screen.wait is not None


# ----------------------------------------------------------------------------
async def test_a_popup_ends_a_drag_of_the_line(scene):
    """As on Mail: the drag is over once a popup has the mouse, and Escape
    is the reload's again (#705). Break: drop the line's
    ``on_mouse_release``."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=many(30),
        hold="filter.list",
        hold_from=2,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await settle(pilot, lambda: list_height(app) == 9)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: screen.wait is not None)
        edge = screen.query_one("#between", Rule)
        top = screen.query_one("#filters", DataTable).region.y
        await pilot.mouse_down(None, offset=(5, edge.region.y))
        await pilot.hover(None, offset=(5, top + 4))
        await settle(pilot, lambda: list_height(app) == 4)
        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)
        await pilot.mouse_up(None, offset=(5, top + 4))
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is screen)

        assert screen.drag_from is None
        assert screen.wait is not None

        await pilot.press("escape")
        await settle(pilot, lambda: screen.wait is None)

        assert list_height(app) == 4


# ----------------------------------------------------------------------------
async def test_a_quick_second_grab_drags_the_line(scene):
    """As on Mail: the first drag's release does not end the second (#705).
    Break: end the drag on a release while the line has the mouse."""
    scene.write(capabilities=CAPABILITIES, filters=many(30))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        await settle(pilot, lambda: list_height(app) == 9)
        edge = screen.query_one("#between", ListEdge)
        top = screen.query_one("#filters", DataTable).region.y
        grab_twice(app, 5, edge.region.y)
        await pilot.pause()

        assert edge.dragging

        await pilot.hover(None, offset=(5, top + 4))
        await settle(pilot, lambda: list_height(app) == 4)
        await pilot.mouse_up(None, offset=(5, top + 4))
        await settle(pilot, lambda: screen.drag_from is None)

        assert list_height(app) == 4
        assert app.mouse_captured is None


# ----------------------------------------------------------------------------
async def test_the_heading_and_bang_count_the_same_filters(scene):
    """The operator, 2026-12-21: the heading said 1 broken and ! said
    none. The heading counted a filter mailctl cannot read back, which no
    finding names; ! went only to the findings. Now both go by one test.
    Break: let ! walk the findings alone and this goes red."""
    document = with_big()
    document["findings"] = []
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)

        assert rows(app)[1].strip() == (
            "Filter set: managesieve (6 filters, 1 broken)"
        )

        await pilot.press("exclamation_mark")
        await pilot.pause(0.1)

        assert screen.query_one("#filters", DataTable).cursor_row == 5
        assert showing(app) == "big-mail"


# ----------------------------------------------------------------------------
async def test_a_filter_with_no_code_sent_says_so(scene):
    """One mailctl cannot read back, with no source: nothing to show, and
    said. Break: draw When for it."""
    scene.write(capabilities=CAPABILITIES, filters=with_big(source=False))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 5)
        drawn = " ".join(line.strip() for line in pane(app))

        assert "nothing to show" in drawn
        assert "When" not in drawn
