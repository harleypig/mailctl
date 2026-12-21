"""The filter list in run order, and the filter highlighted read whole in
the pane under it (#584, the operator's fourth and fifth notes; the
designer's checks 1 to 33), against the stub at 80x24."""

import copy

import pytest
from conftest import CAPABILITIES, reach, settle
from mailctl_tui.filterview import FilterText
from mailctl_tui.frame import menu_entries
from mailctl_tui.screens import AddScreen, MailScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen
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
    """A filter as ``filter.list`` sends one mailctl can read back."""
    actions: dict = {"stop": stops}

    for kind, argument in steps:
        if kind == "file":
            actions["move_to"] = argument

        elif kind == "flag":
            actions["flags"] = str(argument).split()

        elif kind == "discard":
            actions["discard"] = True

    return {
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
    }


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
        assert "Read 6 filters." in drawn[-1]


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
        assert got[4][4] == "Delete"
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

        assert "there is no filter to go to." in app.screen.status_words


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

        assert app.screen.status_words == (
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
        assert (
            "No filter here is marked as unable to run." in screen.status_words
        )


# ############################################################################
# The list over the filter
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_list_and_the_filter_share_the_screen(scene):
    """The operator's fifth note: the list on top, the highlighted filter
    in the bottom half, a line between them, at 80x24. Break: give the
    pane a screen of its own, or the list all of the height."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        view = screen.query_one(FilterText)
        drawn = rows(app)

        assert isinstance(app.screen, FiltersScreen)
        # 24 rows: the menus, the heading, 9 for the list, the line, 9 for
        # the filter, the band, the tip row and the status line.
        assert table.region.height == 9
        assert view.region.height == 9
        assert view.region.y == table.region.y + 10
        assert drawn[view.region.y].rstrip() == " github"
        assert drawn[view.region.y + 1].strip() == (
            'On. Number 1 of 5 in filter set "managesieve".'
        )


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

        assert pane(app)[0] == " github"

        await pilot.press("down", "down")
        await pilot.pause(0.2)

        assert pane(app)[0] == " newsletters"
        # The list's number column says which it is; the status line
        # does not say it again (#584).
        assert str(screen.where_words()) == ""

        await pilot.press("j", "j", "j")
        await pilot.pause(0.2)

        # One mailctl cannot read back shows its code at once (D13).
        assert pane(app)[0] == " big-mail"
        assert screen.code_shown
        view.scroll_end(animate=False)
        await pilot.pause(0.1)
        await pilot.press("k")
        await pilot.pause(0.2)

        assert pane(app)[0] == " old-work"
        assert not screen.code_shown
        assert view.scroll_y == 0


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
        assert "this is the first screen of Filters" in screen.status_words


# ----------------------------------------------------------------------------
async def test_a_click_highlights_and_a_second_opens(scene):
    """Check 14. Break: open on RowHighlighted, or not at all."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        table = screen.query_one("#filters", DataTable)
        table.move_cursor(row=3)
        await pilot.pause(0.1)

        # One click, as a terminal's press and release make one; Pilot's
        # own click arrives twice over, so it cannot show the difference.
        # On a row not highlighted, it highlights it: the pane shows it,
        # and the focus stays on the list.
        await table._on_click(click(table, 4, 2))
        await pilot.pause(0.2)

        assert table.cursor_row == 4
        assert pane(app)[0] == " old-work"
        assert table.has_focus

        # On the highlighted row, in a column the cursor was not in, it
        # opens it: the focus to the filter.
        await table._on_click(click(table, 4, 3))
        await pilot.pause(0.2)

        assert screen.query_one(FilterText).has_focus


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
            ("Apply to mail already here...", "x"),
            ("Next filter that can't run", "!"),
            ("Previous filter", "Left"),
            ("Next filter", "Right"),
            ("Show the filter code", "v"),
            ("Reload", "Ctrl+R"),
        ]
        assert [e.command.group for e in entries] == [
            0,
            0,
            0,
            0,
            1,
            1,
            1,
            1,
            2,
        ]
        # The first filter: nothing before it.
        assert [e.usable for e in entries][5:8] == [False, True, False]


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
        assert pane(app)[0] == " amazon"
        assert table.has_focus

        await pilot.press("left")
        await pilot.pause(0.1)

        assert pane(app)[0] == " newsletters"

        await pilot.press("enter", "right", "right")
        await pilot.pause(0.1)

        assert view.has_focus
        assert pane(app)[0] == " old-work"
        assert view.scroll_x == 0

        await pilot.press("right")
        await pilot.pause(0.1)

        assert "This is the last filter." in screen.status_words
        assert view.max_scroll_x == 0

        await pilot.press("escape")
        await shown_at(pilot, app, 0)
        await pilot.press("left")
        await pilot.pause(0.1)

        assert "This is the first filter." in screen.status_words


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
    """Checks 18 to 21. Break: start values at column 16, and this goes
    red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await shown_at(pilot, app, 2)
        drawn = pane(app)

        assert drawn[0].rstrip() == " newsletters"
        assert drawn[1].strip() == (
            'On. Number 3 of 5 in filter set "managesieve".'
        )
        assert drawn[2].strip() == ""
        assert drawn[3].rstrip() == " When"
        assert drawn[4].rstrip() == (
            "   Mail matches  when any row below matches"
        )
        assert drawn[5].rstrip() == (
            "   In every row  the value appears anywhere in it"
        )
        assert drawn[6].rstrip() == '   From          "news@"'
        assert drawn[7].rstrip() == '   Subject       "newsletter"'
        assert drawn[8].strip() == ""
        assert drawn[9].rstrip() == " Then"
        assert drawn[10].rstrip() == "   Move it to    INBOX.News"
        assert drawn[11].rstrip() == (
            "   Later filters don't see the mail it takes."
        )
        assert drawn[12].strip() == ""
        assert drawn[13].rstrip() == " Order"
        assert drawn[14].rstrip() == (
            '   Mail reaches it after 2 "all-lists" and before 4 "amazon".'
        )
        assert drawn[15].startswith('   ! Never runs. Filter 2 "all-lists"')
        joined = " ".join(line.strip() for line in drawn[15:20])

        assert f"mailctl's reason: {REASON}" in joined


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

        assert (
            pane(app)[1]
            .strip()
            .startswith("Off: it does nothing until it is turned on.")
        )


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
    """Checks 26, 27, 28's last half, 30. Break: build When from an empty
    document, and Not in words goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 5)
        drawn = " ".join(line.strip() for line in pane(app))

        assert (
            "mailctl can't read this filter back in full, so it can't be "
            "edited here. mailctl says: filter 'big-mail' cannot be opened "
            "for editing: mailctl would write it differently"
        ) in drawn
        assert (
            "Not in words  mailctl can't put these parts in words: size"
            in drawn
        )
        assert screen.code_shown

        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)

        assert "Can't edit 'big-mail':" in popup(app)
        assert "Can't edit" not in screen.status_words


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
        # Such a filter opens with its code shown under the list.
        assert words.endswith("Its code is shown under the list; v hides it.")
        assert "Edit filter" in drawn
        assert "F10 menus" in drawn.splitlines()[0]

        await pilot.press("escape", "v", "e")
        await reach(pilot, app, CantEditScreen)

        assert popup(app).endswith(
            "To read its code, press v (Show the filter code)."
        )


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
        assert pane(app)[0] == " big-mail"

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
async def test_v_shows_and_hides_the_code(scene):
    """Check 28. Break: send the code through ``one_line``, and the line
    breaks go red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 5)
        drawn = pane(app)
        heading = next(
            i for i, line in enumerate(drawn) if "As the mail server" in line
        )

        assert drawn[heading + 1].rstrip() == "   # rule:[big-mail]"
        assert drawn[heading + 2].rstrip() == "   if size :over 10M {"
        assert drawn[heading + 3].rstrip() == (
            '       fileinto "INBOX.Big";\\x07'
        )

        entry = next(
            e
            for e in menu_entries(app, screen, "Filter")
            if e.command.action == "code"
        )

        assert entry.checked is True
        assert screen.query_one(FilterText).max_scroll_y > 0

        await pilot.press("v")
        await pilot.pause(0.2)

        assert "As the mail server" not in "\n".join(pane(app))

        await pilot.press("v")
        await pilot.pause(0.2)

        assert "As the mail server" in "\n".join(pane(app))


# ----------------------------------------------------------------------------
async def test_without_the_code_v_is_not_now(scene):
    """Check 29. Break: offer v whatever the list sends."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)
        entry = next(
            e
            for e in menu_entries(app, screen, "Filter")
            if e.command.action == "code"
        )

        assert not entry.usable
        assert "v shows the filter" not in "\n".join(pane(app))

        await pilot.press("v")
        await pilot.pause(0.1)

        assert (
            "mailctl doesn't send a filter's code yet." in screen.status_words
        )


# ----------------------------------------------------------------------------
async def test_with_the_code_the_hint_says_v(scene):
    """Check 28's first half: the hint, and v from a readable filter."""
    document = five()
    document["filters"][2]["source"] = "# rule:[newsletters]\nstop;"
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        screen = await shown_at(pilot, app, 2)

        assert not screen.code_shown
        assert "v shows the filter as the mail server stores it." in (
            "\n".join(pane(app))
        )

        await pilot.press("v")
        await pilot.pause(0.2)

        assert "   # rule:[newsletters]" in [row.rstrip() for row in pane(app)]


# ############################################################################
# Scrolling, keys, and reading again
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_long_filter_scrolls_in_the_pane_by_every_key(scene):
    """Check 31. Break: bind no j on the pane, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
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
                in screen.status_words
            ),
        )

        assert pane(app)[0] == " amazon"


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
        assert pane(app)[0] == " newsletters"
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
        assert pane(app)[0] == " news"


# ----------------------------------------------------------------------------
async def test_the_filters_tips_are_on_the_tip_row(scene):
    """The operator's fifth note: the heading's other two explanations are
    tips, each whole, shown first while Filters is on screen. Break: drop
    the screen's own tips, and the row shows a general one."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        app.action_show_tip()
        await pilot.pause(0.1)
        first = app.notice
        app.action_show_tip()
        await pilot.pause(0.1)

        assert first == (
            "Tip: The mail server tries the filters from the top down."
        )
        assert app.notice == (
            "Tip: A filter marked stop keeps the mail it takes from the "
            "filters below it."
        )
        assert rows(app)[-2].strip() == app.notice

        app.action_show_tip()
        await pilot.pause(0.1)

        assert app.notice not in (first, "")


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
