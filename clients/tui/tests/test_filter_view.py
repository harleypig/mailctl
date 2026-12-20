"""The filter list in run order and one filter read whole (#584, the
operator's fourth note; the designer's checks 1 to 33), against the stub
at 80x24."""

import copy

from conftest import CAPABILITIES, reach, settle
from mailctl_tui.filterview import FilterText, FilterView
from mailctl_tui.frame import menu_entries
from mailctl_tui.screens import AddScreen
from mailctl_tui.sections import FiltersScreen
from rich.style import Style
from test_legibility import text
from textual import events
from textual.widgets import DataTable, Static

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
async def view_of(pilot, app, row: int) -> FilterView:
    screen = app.screen
    screen.query_one("#filters", DataTable).move_cursor(row=row)
    await pilot.press("enter")
    await reach(pilot, app, FilterView)
    await pilot.pause(0.2)
    view = app.screen
    assert isinstance(view, FilterView)

    return view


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
async def test_the_list_says_its_order_and_what_stop_means(scene):
    """Checks 1, 4, 9, 12. Break: leave the run order on the status band,
    and row 2 goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        screen = await on_filters(pilot, app)
        drawn = rows(app)

        assert drawn[1].strip() == (
            'Filter set "managesieve": 5 filters, tried from the top down. '
            "1 can never run."
        )
        assert drawn[2].strip() == (
            "A filter marked stop keeps the mail it takes from the filters "
            "below it."
        )
        assert drawn[3].split() == [
            "#",
            "On",
            "Filter",
            "When",
            "Then",
            "Stop",
        ]
        assert not screen.query("#filter-detail")
        assert not screen.query("#findings")
        assert "Read 5 filters." in drawn[-1]


# ----------------------------------------------------------------------------
async def test_no_stop_no_legend_and_no_finding_no_count(scene):
    """Check 2. Break: always show the legend, and this goes red."""
    document = five(findings=[])

    for item in document["filters"]:
        item["stops"] = False
        item["steps"] = [s for s in item["steps"] if s["kind"] != "stop"]

    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        drawn = rows(app)

        assert drawn[1].strip().endswith("top down.")
        assert drawn[2].split()[:2] == ["#", "On"]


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
async def test_no_filters_says_so_and_draws_no_table(scene):
    """Check 10."""
    scene.write(capabilities=CAPABILITIES, filters=five(filters=[]))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters is not None)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.2)
        drawn = " ".join(line.strip() for line in rows(app)[1:3])

        assert drawn.startswith('No filters yet in filter set "managesieve".')
        assert "a adds one" in drawn
        assert not app.screen.query_one("#filters").display


# ----------------------------------------------------------------------------
async def test_a_list_that_cannot_be_read_says_so(scene):
    """Check 11. Break: leave row 2 blank on a refusal."""
    scene.write(
        capabilities=CAPABILITIES,
        filters=five(),
        refuse="filter.list",
        refusal_message="the server said no",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters_failed)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.2)

        assert rows(app)[1].strip() == (
            "The filters could not be read. Ctrl+R tries again."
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
# Opening and closing
# ############################################################################


# ----------------------------------------------------------------------------
async def test_enter_or_a_click_on_the_row_opens_it(scene):
    """Check 14. Break: open on RowHighlighted, or not at all."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await view_of(pilot, app, 2)

        assert rows(app)[1].strip() == "newsletters"

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        table = app.screen.query_one("#filters", DataTable)
        table.move_cursor(row=3)
        await pilot.pause(0.1)

        # One click, as a terminal's press and release make one; Pilot's
        # own click arrives twice over, so it cannot show the difference.
        # On a row not highlighted, it highlights it and opens nothing.
        await table._on_click(click(table, 4, 2))
        await pilot.pause(0.2)

        assert isinstance(app.screen, FiltersScreen)
        assert table.cursor_row == 4

        # On the highlighted row, in a column the cursor was not in, it
        # opens it.
        table.move_cursor(row=3, column=0)
        await pilot.pause(0.1)
        await table._on_click(click(table, 3, 2))
        await reach(pilot, app, FilterView)

        assert rows(app)[1].strip() == "amazon"


# ----------------------------------------------------------------------------
async def test_the_filter_menu_on_the_list(scene):
    """Check 15. Break: put Reload in the first group."""
    scene.write(capabilities=CAPABILITIES, filters=five())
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
            ("Reload", "Ctrl+R"),
        ]
        assert [e.command.group for e in entries] == [0, 0, 0, 0, 1, 2]


# ----------------------------------------------------------------------------
async def test_esc_returns_to_the_filter_shown_and_brackets_step(scene):
    """Checks 16 and 17. Break: leave the cursor where Enter was pressed,
    and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        view = await view_of(pilot, app, 2)
        await pilot.press("right_square_bracket")
        await pilot.pause(0.1)

        assert rows(app)[1].strip() == "amazon"
        assert "Filter 4 of 5." in view.status_words

        await pilot.press("left_square_bracket")
        await pilot.pause(0.1)
        assert rows(app)[1].strip() == "newsletters"
        await pilot.press("right_square_bracket", "right_square_bracket")
        await pilot.pause(0.1)
        await pilot.press("right_square_bracket")
        await pilot.pause(0.1)

        assert rows(app)[1].strip() == "old-work"
        assert "This is the last filter." in view.status_words

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)

        assert app.screen.query_one("#filters", DataTable).cursor_row == 4

        await view_of(pilot, app, 0)
        await pilot.press("left_square_bracket")
        await pilot.pause(0.1)

        assert "This is the first filter." in app.screen.status_words


# ############################################################################
# The view, laid out
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_view_of_a_filter_is_laid_out_as_the_form(scene):
    """Checks 18 to 21. Break: start values at column 16, and this goes
    red."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await view_of(pilot, app, 2)
        drawn = rows(app)

        assert drawn[1].rstrip() == " newsletters"
        assert drawn[2].strip() == (
            'On. Number 3 of 5 in filter set "managesieve".'
        )
        assert drawn[3].strip() == ""
        assert drawn[4].rstrip() == " When"
        assert drawn[5].rstrip() == (
            "   Mail matches  when any row below matches"
        )
        assert drawn[6].rstrip() == (
            "   In every row  the value appears anywhere in it"
        )
        assert drawn[7].rstrip() == '   From          "news@"'
        assert drawn[8].rstrip() == '   Subject       "newsletter"'
        assert drawn[9].strip() == ""
        assert drawn[10].rstrip() == " Then"
        assert drawn[11].rstrip() == "   Move it to    INBOX.News"
        assert drawn[12].rstrip() == (
            "   Later filters don't see the mail it takes."
        )
        assert drawn[13].strip() == ""
        assert drawn[14].rstrip() == " Order"
        assert drawn[15].rstrip() == (
            '   Mail reaches it after 2 "all-lists" and before 4 "amazon".'
        )
        assert drawn[16].startswith('   ! Never runs. Filter 2 "all-lists"')
        joined = " ".join(line.strip() for line in drawn[16:21])

        assert f"mailctl's reason: {REASON}" in joined


# ----------------------------------------------------------------------------
async def test_the_view_says_what_a_filter_keeps_from_running(scene):
    """Checks 20, 22, 23."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await view_of(pilot, app, 1)
        drawn = "\n".join(rows(app))

        assert 'It keeps filter 3 "newsletters" from ever running.' in drawn

        await pilot.press("right_square_bracket", "right_square_bracket")
        await pilot.pause(0.1)
        assert "Later filters see it too." in "\n".join(rows(app))
        assert "Mark it read" in "\n".join(rows(app))
        await pilot.press("right_square_bracket")
        await pilot.pause(0.1)

        assert (
            rows(app)[2]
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
        await on_filters(pilot, app)
        view = await view_of(pilot, app, 3)
        drawn = rows(app)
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
        scroll = view.query_one(FilterText)

        assert scroll.max_scroll_x == 0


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
        view = await view_of(pilot, app, 5)
        drawn = " ".join(line.strip() for line in rows(app))

        assert (
            "mailctl can't read this filter back in full, so it can't be "
            "edited here. mailctl says: filter 'big-mail' cannot be opened "
            "for editing: mailctl would write it differently"
        ) in drawn
        assert (
            "Not in words  mailctl can't put these parts in words: size"
            in drawn
        )
        assert view.code_shown

        await pilot.press("e")
        await pilot.pause(0.1)

        assert isinstance(app.screen, FilterView)
        assert "Can't edit 'big-mail':" in view.status_words


# ----------------------------------------------------------------------------
async def test_v_shows_and_hides_the_code(scene):
    """Check 28. Break: send the code through ``one_line``, and the line
    breaks go red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        view = await view_of(pilot, app, 5)
        scroll = view.query_one(FilterText)
        await pilot.press("end")
        await pilot.pause(0.2)
        drawn = rows(app)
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
            for e in menu_entries(app, view, "Filter")
            if e.command.action == "code"
        )

        assert entry.checked is True
        assert scroll.max_scroll_y > 0

        await pilot.press("v")
        await pilot.pause(0.2)

        assert "As the mail server" not in "\n".join(rows(app))

        await pilot.press("v")
        await pilot.pause(0.2)

        assert "As the mail server" in "\n".join(rows(app))


# ----------------------------------------------------------------------------
async def test_without_the_code_v_is_not_now(scene):
    """Check 29. Break: offer v whatever the list sends."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        view = await view_of(pilot, app, 2)
        entry = next(
            e
            for e in menu_entries(app, view, "Filter")
            if e.command.action == "code"
        )

        assert not entry.usable
        assert "v shows the filter" not in "\n".join(rows(app))

        await pilot.press("v")
        await pilot.pause(0.1)

        assert "mailctl doesn't send a filter's code yet." in view.status_words


# ----------------------------------------------------------------------------
async def test_with_the_code_the_hint_says_v(scene):
    """Check 28's first half: the hint, and v from a readable filter."""
    document = five()
    document["filters"][2]["source"] = "# rule:[newsletters]\nstop;"
    scene.write(capabilities=CAPABILITIES, filters=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        view = await view_of(pilot, app, 2)

        assert not view.code_shown
        assert "v shows the filter as the mail server stores it." in str(
            view.query_one("#filter-text", Static).render()
        )

        await pilot.press("v")
        await pilot.pause(0.2)

        assert "   # rule:[newsletters]" in [row.rstrip() for row in rows(app)]


# ############################################################################
# Scrolling, keys, and reading again
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_long_view_scrolls_by_every_key_and_the_wheel(scene):
    """Check 31. Break: bind no j on the view, and this goes red."""
    scene.write(capabilities=CAPABILITIES, filters=with_big())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        view = await view_of(pilot, app, 5)
        scroll = view.query_one(FilterText)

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
async def test_ctrl_r_in_the_view_shows_it_as_read(scene):
    """Check 32. Break: draw the view once and never again."""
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
        await view_of(pilot, app, 2)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: '"news-"' in "\n".join(rows(app)))


# ----------------------------------------------------------------------------
async def test_ctrl_r_on_a_filter_gone_goes_back_and_says_so(scene):
    """Check 32's second half."""
    later = five()
    del later["filters"][2]
    scene.write(
        capabilities=CAPABILITIES, filters=five(), filters_reread=later
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await view_of(pilot, app, 2)
        await pilot.press("ctrl+r")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.1)

        assert (
            '"newsletters" is no longer in the filter set.'
            in app.screen.status_words
        )


# ----------------------------------------------------------------------------
async def test_an_edit_from_the_view_comes_back_to_it(scene):
    """Section 4.2: the form's Esc comes back to the view."""
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await view_of(pilot, app, 2)
        await pilot.press("e")
        await reach(pilot, app, AddScreen)
        await pilot.press("escape")
        await reach(pilot, app, FilterView)

        assert rows(app)[1].strip() == "newsletters"


# ----------------------------------------------------------------------------
async def test_state_reads_without_colour(scene, monkeypatch):
    """Check 33: off, a finding and stop read by their words under
    NO_COLOR, on the list and in the view."""
    monkeypatch.setenv("NO_COLOR", "1")
    scene.write(capabilities=CAPABILITIES, filters=five())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        drawn = rows(app)

        assert drawn[6].split()[:3] == ["3", "on", "!"]
        assert drawn[6].rstrip().endswith("stop")
        assert drawn[8].split()[:2] == ["5", "off"]

        await view_of(pilot, app, 2)
        view = "\n".join(rows(app))

        assert "! Never runs." in view
        assert "Later filters don't see the mail it takes." in view

        await pilot.press("right_square_bracket", "right_square_bracket")
        await pilot.pause(0.1)

        assert rows(app)[2].strip().startswith("Off:")
