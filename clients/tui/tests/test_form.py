"""The filter form, the operator's third layer (#584): its two ways in,
its layout at 80x24, the match rows and their header drop-down, the save
rule, and editing a filter from Filters (#523).

Driven against the stub at 80x24, as the design's checks are written.
"""

import asyncio
import copy
from typing import Any

import pytest
from conftest import FILTERS, LIKE, MESSAGE, PLAN, pick, reach, settle
from mailctl_tui.matches import (
    BODY,
    DIVIDER,
    HeaderName,
    HeaderSelect,
    MatchRow,
    RadioChoice,
)
from mailctl_tui.popup import ErrorScreen, ResetScreen, SetChangedScreen
from mailctl_tui.screens import AddScreen, MailScreen, PlanScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen
from test_flow import error_popup, open_form, open_message, ready, shown
from test_menus import entries, open_menu, screen_text
from textual.containers import VerticalScroll
from textual.widgets import Button, Input, Select, Static
from textual.widgets._select import SelectOverlay

SMALL = (80, 24)

# A message with headers beyond the common ones: one twice, one in
# lower case, one too long to show whole.
LONG = "a-very-long-value-" * 5
MANY = {
    "version": 2,
    "message": {
        **MESSAGE["message"],
        "headers": [
            {"name": "From", "value": "GitHub <noreply@github.com>"},
            {"name": "To", "value": "me/repo <repo@noreply.github.com>"},
            {"name": "Subject", "value": "[repo] New issue"},
            {"name": "List-Id", "value": "<repo.github.com>"},
            {"name": "Received", "value": "from one"},
            {"name": "Received", "value": "from two"},
            {"name": "X-Long", "value": LONG},
            {"name": "delivered-to", "value": "me@example.com"},
            {"name": "Date", "value": "Wed, 17 Dec 2026 08:02:11 +0000"},
        ],
    },
}

# The common group, as the drop-down lists it from a message.
GROUP = [
    "From",
    "To",
    "Cc",
    "Subject",
    "List-Id",
    "Message body",
    "Other header...",
]

# The filters with their documents, as ``filter.list`` gives them: one
# mailctl reads back, and one it cannot.
DOCUMENT = {
    "filter": {
        "version": 1,
        "criteria": {
            "match": "any",
            "compare": "contains",
            "terms": [{"header": "To", "value": "@lists.example.com"}],
        },
    },
    "actions": {
        "move_to": "Lists",
        "flags": ["\\Seen", "\\Flagged"],
        "stop": True,
    },
}
EDITABLE = copy.deepcopy(FILTERS)
EDITABLE["filters"][0].update(document=DOCUMENT, document_error=None)
EDITABLE["filters"][1].update(
    document=None,
    document_error={
        "code": "unmodelled",
        "message": "it tests something mailctl does not read",
    },
)
RENAMED = copy.deepcopy(EDITABLE)
RENAMED["filters"][0]["name"] = "b"
EDIT_PLAN = {**PLAN, "plan": {**PLAN["plan"], "filter": "all-lists"}}
SAME_PLAN = {**PLAN, "plan": {**EDIT_PLAN["plan"], "changes": False}}
RENAME_PLAN = {
    "version": 2,
    "plan": {
        "command": "filter rename",
        "changes": True,
        "diff": {"text": "-# rule:[all-lists]\n+# rule:[b]"},
        "filter": "all-lists",
        "new_name": "b",
    },
}
RENAME_RESULT = {"version": 2, "result": {"command": "filter rename"}}


# ----------------------------------------------------------------------------
def lines(app) -> list[str]:
    return screen_text(app).splitlines()


# ----------------------------------------------------------------------------
def matches(app) -> list[MatchRow]:
    return list(app.screen.query(MatchRow).results(MatchRow))


# ----------------------------------------------------------------------------
def status(app) -> str:
    return shown(app, "#add-status")


# ----------------------------------------------------------------------------
def overlay(row: MatchRow) -> SelectOverlay:
    return row.query_one(SelectOverlay)


# ----------------------------------------------------------------------------
def listed(row: MatchRow) -> list[str]:
    """The drop-down's entries, each as its first column reads."""
    found = overlay(row)

    return [
        str(found.get_option_at_index(index).prompt)[:17].strip()
        for index in range(found.option_count)
    ]


# ----------------------------------------------------------------------------
async def open_scratch(pilot, app) -> None:
    await ready(pilot, app)
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)
    await pilot.press("a")
    await reach(pilot, app, AddScreen)


# ----------------------------------------------------------------------------
async def open_edit(pilot, app, down: int = 0) -> None:
    await ready(pilot, app)
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)
    await settle(pilot, lambda: bool(app.screen.names))
    await pilot.press(*["down"] * down, "e")


# ----------------------------------------------------------------------------
async def named(pilot, app, name: str = "github") -> None:
    app.screen.query_one("#name", Input).value = name
    await pilot.pause()


# ----------------------------------------------------------------------------
async def choose_header(pilot, row: MatchRow, header: str) -> None:
    row.query_one(Select).value = header
    await pilot.pause(0.1)


# ############################################################################
# The two ways in
# ############################################################################


# ----------------------------------------------------------------------------
async def test_from_a_message_the_title_and_note_say_so(scene):
    """Checks 1 and 29. Break: drop the note's blank rows, or start on
    Move it to, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        shot = lines(app)

        assert shot[1].strip() == "Add a filter from the selected message"
        assert shot[2].strip() == ""
        assert shot[3].strip().startswith("Filled in with mailctl's best")
        assert shot[4].strip() == ""
        assert shot[5].lstrip().startswith("Name")
        assert app.focused is app.screen.query_one("#name", Input)


# ----------------------------------------------------------------------------
async def test_from_scratch_there_is_no_note_and_one_empty_row(scene):
    """Checks 2, 10 and 29: title, blank, Name; one row with no header
    and no Remove. Break: open Filters' form with a guessed row and this
    goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        shot = lines(app)

        assert shot[1].strip() == "Add a filter"
        assert shot[2].strip() == ""
        assert shot[3].lstrip().startswith("Name")
        assert not app.screen.query("#add-note")
        assert [row.chosen() for row in matches(app)] == [("none", "")]
        assert "Remove" not in screen_text(app)
        assert app.focused is app.screen.query_one("#name", Input)


# ----------------------------------------------------------------------------
async def test_filters_offers_add_and_edit_first_in_its_menu(scene):
    """Checks 3 and 34. Break: leave the entries out of offer.COMMANDS
    and this goes red."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: bool(app.screen.names))
        await open_menu(pilot, app, "alt+f", "Filter")
        menu = [line.lstrip("> ").strip() for line in entries(app)]

        # Open filter is first (#584 D16); then the two of #523.
        assert menu[0].startswith("Open filter")
        assert menu[1].startswith("Add a filter...")
        assert menu[1].endswith("a")
        assert menu[2].startswith("Edit filter...")
        assert "(not now)" not in menu[2]

    scene.flow(filters={**FILTERS, "filters": []})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await open_menu(pilot, app, "alt+f", "Filter")

        assert "(not now)" in entries(app)[2]

        await pilot.press("escape")
        await pilot.press("ctrl+p")
        await pilot.pause(0.2)
        await pilot.press(*"Add a filter")
        await settle(pilot, lambda: "filter add" in screen_text(app))


# ----------------------------------------------------------------------------
async def test_the_scratch_form_is_in_filters_and_goes_back_there(scene):
    """Check 4. The status line names no section: the screen says where
    it is (#584). Break: open it as Mail's AddScreen, so this goes red."""
    scene.flow(filters_after=RENAMED)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)

        assert not lines(app)[-1].strip().startswith("Filters")
        assert app.current_mode == "filters"

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await named(pilot, app)
        row = matches(app)[0]
        await choose_header(pilot, row, "From")
        row.query_one(".value", Input).value = "billing@acme.example"
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)
        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == "saved")

        assert "back to Filters" in shown(app, "#plan-status")

        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: "b" in app.screen.names)


# ----------------------------------------------------------------------------
async def test_an_older_api_keeps_the_title_and_gives_one_row(scene):
    """Check 5. Break: title the form by whether a guess came back and
    this goes red."""
    scene.flow(like=None)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)

        assert lines(app)[1].strip() == (
            "Add a filter from the selected message"
        )
        assert "cannot fill a filter in" in shown(app, "#add-note")
        assert [row.chosen() for row in matches(app)] == [("none", "")]


# ############################################################################
# Layout
# ############################################################################


# ----------------------------------------------------------------------------
async def test_sections_fields_and_the_action_row_line_up(scene):
    """Checks 6, 7 and 8: a blank row before When, Then and Where;
    sections in column 2, labels in 4, every field and toggle in 18; the
    action row on row 21, scrolled or not. Break: drop the row's indent
    and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        shot = lines(app)
        index = {line.strip(): number for number, line in enumerate(shot)}

        for part in ("When", "Then"):
            assert shot[index[part]].index(part) == 1
            assert shot[index[part] - 1].strip() == ""

        assert shot[index["When"] - 2].lstrip().startswith("Name")

        for label in ("Mail matches", "Move it to"):
            line = next(line for line in shot if label in line)

            assert line.index(label) == 3
            assert line[17] in "│║▏▕▊▎"

        assert (
            next(line for line in shot if line.startswith(" Name"))[17]
            in "│║▏▕▊▎"
        )
        assert next(line for line in shot if "Mark it read" in line)[17] == "["
        assert "Save filter" in shot[20]

        where_field = app.screen.query_one("#where", Select)
        form = next(
            node
            for node in where_field.ancestors
            if isinstance(node, VerticalScroll)
        )
        where_field.focus()
        # Shown, and the scroll at rest: on its way, the scrollbar's end can
        # be drawn in the row above the heading.
        await settle(
            pilot,
            lambda: (
                form.scroll_y == form.scroll_target_y
                and "Where" in [line.strip() for line in lines(app)]
            ),
        )
        shot = lines(app)

        assert "Save filter" in shot[20]
        where = next(
            n for n, line in enumerate(shot) if line.strip() == "Where"
        )

        assert shot[where].index("Where") == 1
        assert shot[where - 1].strip() == ""

    scene.flow(capabilities={"actions": ["fileinto"]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)

        assert "Where" not in [line.strip() for line in lines(app)]


# ############################################################################
# Match rows
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_message_s_guess_is_rows_and_nothing_carried(scene):
    """Check 9. Break: keep the old fixed header fields and the second
    term lands in Also, as sent, so this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)

        assert [(row.chosen()[1], row.text()) for row in matches(app)] == [
            ("List-Id", "repo.github.com"),
            ("X-GitHub-Reason", "subscribed"),
        ]
        assert not app.screen.query("#carried")


# ----------------------------------------------------------------------------
async def test_ctrl_n_adds_rows_that_push_then_down(scene):
    """Check 11. Break: append rows below Then and it stays put."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        then = next(
            widget
            for widget in app.screen.query(".part")
            if str(widget.render()) == "Then"
        )
        before = then.virtual_region.y
        await pilot.press("ctrl+n", "ctrl+n", "ctrl+n")
        await pilot.pause(0.2)

        assert len(matches(app)) == 4
        assert then.virtual_region.y == before + 3
        assert app.focused is matches(app)[-1].query_one(Select)


# ----------------------------------------------------------------------------
async def test_rows_are_added_and_removed_by_click_and_key(scene):
    """Checks 12 and 13. Break: send Ctrl+Y's focus to the first row and
    the second half goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await pilot.press("ctrl+y")
        await pilot.pause()

        assert len(matches(app)) == 1
        assert "A filter needs at least one match." in shown(app, "Notice")

        await pilot.click(app.screen.query_one("#add-match", Button))
        await pilot.pause(0.2)

        assert len(matches(app)) == 2

        await pilot.click(matches(app)[1].query_one(".remove", Button))
        await settle(pilot, lambda: len(matches(app)) == 1)

        await pilot.press("ctrl+n", "ctrl+n")
        await pilot.pause(0.2)
        first, second, third = matches(app)
        await choose_header(pilot, second, "Subject")
        second.query_one(".value", Input).focus()
        await pilot.press("ctrl+y")
        await settle(pilot, lambda: matches(app) == [first, third])

        assert app.focused is third.query_one(Select)

        await settle(
            pilot,
            lambda: "Removed the Subject match." in shown(app, "Notice"),
        )


# ----------------------------------------------------------------------------
async def test_a_row_on_its_way_out_is_not_a_match(scene, monkeypatch):
    """A removed row's fields leave one by one, so a repaint can find its
    header with no value (#641). The checks run from the header's own exit,
    held until the value is gone. Break: drop ``match.display`` from
    ``When.rows`` and ``gaps`` raises NoMatches; count every MatchRow in
    ``mark_single`` and the row left still offers Remove; drop it from
    ``on_select_changed`` and a header chosen as the row goes raises."""
    seen = {}

    async def leaving(self) -> None:
        # Every list leaves when the app closes; only the removed one counts.
        if seen or self.parent is not second:
            return

        async with asyncio.timeout(10):
            while second.query(".value"):
                await asyncio.sleep(0)

        # The state under test: without it, the rest proves nothing.
        seen["half gone"] = bool(second.query(".header"))
        seen["rows"] = when.rows()
        seen["gaps"] = [words for words, _field in when.gaps()]
        when.mark_single()
        seen["single"] = when.has_class("-single")
        # A header chosen just before, its word arriving only now.
        # Any: the message's types are its Select's, which cannot be named.
        changed: Any = Select.Changed
        when.on_select_changed(changed(self, "Subject"))
        # A second Remove in the same moment: the only match left stays.
        when.remove_row(first)
        seen["rows after"] = when.rows()

    monkeypatch.setattr(HeaderSelect, "on_unmount", leaving, raising=False)
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        when = app.screen.when
        await pilot.press("ctrl+n")
        await settle(pilot, lambda: len(when.rows()) == 2)
        first, second = matches(app)
        await pilot.press("ctrl+y")
        await settle(pilot, lambda: matches(app) == [first])

        assert seen == {
            "half gone": True,
            "rows": [first],
            "gaps": ["Needs a header on row 1.", "Needs a value on row 1."],
            "single": True,
            "rows after": [first],
        }


# ----------------------------------------------------------------------------
async def test_two_rows_on_one_header_send_both_in_order(scene):
    """Check 14. Break: key the terms by header and one is lost."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await named(pilot, app)
        await pilot.press("ctrl+n")
        await pilot.pause(0.2)
        pick(app.screen, "#match", "all")

        for row, value in zip(matches(app), "ab", strict=True):
            await choose_header(pilot, row, "From")
            row.query_one(".value", Input).value = value

        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

    criteria = scene.params("filter.add.plan")[0]["filter"]["criteria"]

    assert criteria["match"] == "all"
    assert criteria["terms"] == [
        {"header": "From", "value": "a"},
        {"header": "From", "value": "b"},
    ]


# ############################################################################
# The header drop-down
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_message_s_headers_follow_a_divider_a_to_z(scene):
    """Checks 15, 16 and 17. Break: list the message's headers as they
    came, or let the cursor rest on the divider, and this goes red."""
    scene.flow(message=MANY)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        row = matches(app)[0]

        assert listed(row) == [
            *GROUP,
            "─" * 17,
            "Date",
            "delivered-to",
            "Received",
            "X-Long",
        ]

        found = overlay(row)
        divider = len(GROUP)

        assert found.get_option_at_index(divider).disabled
        assert "noreply@github.com" in str(found.get_option_at_index(0).prompt)
        assert "from one" in str(found.get_option_at_index(10).prompt)
        assert str(found.get_option_at_index(11).prompt).endswith("…")

        row.query_one(Select).focus()
        await pilot.press("enter")
        await pilot.pause(0.2)
        seen = set()

        for _ in range(12):
            seen.add(found.highlighted)
            await pilot.press("down")

        assert divider not in seen
        assert len(seen) > divider

        await pilot.click(found, offset=(5, 1 + divider))
        await pilot.pause(0.2)

        assert row.chosen() == ("header", "List-Id")


# ----------------------------------------------------------------------------
async def test_from_scratch_the_list_is_the_common_group(scene):
    """Check 18, as the operator ruled, Message body among them (his
    fifth note): from scratch the common headers, Message body and Other
    header..., no divider and no values. Break: build the list from a
    message regardless, or leave Message body out, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        row = matches(app)[0]

        assert listed(row) == GROUP
        assert all(
            str(overlay(row).get_option_at_index(index).prompt).strip()
            in GROUP
            for index in range(overlay(row).option_count)
        )


# ----------------------------------------------------------------------------
async def test_choosing_a_header_fills_its_value_unless_typed(scene):
    """Check 19. Break: always fill, and the typed x is lost."""
    scene.flow(message=MANY)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        await pilot.press("ctrl+n")
        await pilot.pause(0.2)
        row = matches(app)[-1]
        await choose_header(pilot, row, "Subject")

        assert row.text() == "[repo] New issue"

        row.query_one(".value", Input).value = "x"
        await choose_header(pilot, row, "From")

        assert row.text() == "x"


# ----------------------------------------------------------------------------
async def test_escape_closes_the_list_and_not_the_form(scene):
    """Check 20. Break: make the form's Back a priority key."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        select = matches(app)[0].query_one(Select)
        select.focus()
        await pilot.press("enter")
        await pilot.pause(0.2)

        assert select.expanded

        await pilot.press("escape")
        await pilot.pause(0.2)

        assert not select.expanded
        assert isinstance(app.screen, AddScreen)


# ############################################################################
# Other header, and the message body
# ############################################################################


# ----------------------------------------------------------------------------
async def test_other_header_is_typed_and_checked(scene):
    """Check 21. Break: accept any name and Save is enabled for X Spam."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await named(pilot, app)
        row = matches(app)[0]
        row.query_one(".value", Input).value = "YES"
        await choose_header(pilot, row, " other")
        await pilot.pause(0.2)
        field = row.query_one(HeaderName)

        assert app.focused is field

        for bad in ("X Spam", "X:Spam"):
            field.value = bad
            await pilot.pause()

            assert status(app) == (
                "Row 1's header name can't hold spaces or ':'."
            )
            assert app.screen.query_one("#add-save", Button).disabled
            assert field.has_class("-invalid")

        field.value = "X-Spam-Flag"
        await pilot.pause()

        assert status(app) == "Not saved yet."

        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

    assert scene.params("filter.add.plan")[0]["filter"]["criteria"][
        "terms"
    ] == [{"header": "X-Spam-Flag", "value": "YES"}]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("start", ["message", "scratch"])
async def test_a_body_row_is_sent_as_body_and_needs_contains(scene, start):
    """Checks 22 and 23, from a message and from scratch. Break: send the
    body row as a term named Message body and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        if start == "message":
            await open_form(pilot, app)
            await named(pilot, app)
            await pilot.press("ctrl+n")
            await pilot.pause(0.2)

        else:
            # From scratch, the one empty row.
            await open_scratch(pilot, app)
            await named(pilot, app)

        row = matches(app)[-1]
        await choose_header(pilot, row, BODY)
        row.query_one(".value", Input).value = "invoice"
        pick(app.screen, "#compare", "is")
        await pilot.pause()

        assert status(app) == "A body row needs 'appears anywhere in it'."
        assert app.screen.query_one("#add-save", Button).disabled

        pick(app.screen, "#compare", "contains")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

    criteria = scene.params("filter.add.plan")[0]["filter"]["criteria"]

    assert criteria["body"] == ["invoice"]
    assert all(
        term["header"] != "Message body" for term in criteria.get("terms", [])
    )


# ############################################################################
# What is required, and the save rule
# ############################################################################


# ----------------------------------------------------------------------------
async def test_nothing_is_sent_while_something_is_needed(scene):
    """Checks 24, 26 and 27: the first gap named, Ctrl+S going to it and
    sending nothing, until nothing is needed. Break: let Ctrl+S plan
    regardless and filter.add.plan is sent with no name."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)

        assert status(app) == "Needs a name. (+2 more)"
        assert app.screen.query_one("#add-save", Button).disabled

        app.screen.query_one("#move_to", Input).focus()
        await pilot.press("ctrl+s")
        await pilot.pause(0.2)

        assert app.focused is app.screen.query_one("#name", Input)

        await named(pilot, app)
        row = matches(app)[0]
        await choose_header(pilot, row, "From")

        assert status(app) == "Needs a value for From."

        await pilot.press("ctrl+s")
        await pilot.pause(0.2)

        assert app.focused is row.query_one(".value", Input)
        assert scene.params("filter.add.plan") == []

        await pilot.press(*"acme")
        await pilot.pause()

        assert status(app) == "Not saved yet."
        assert not app.screen.query_one("#add-save", Button).disabled

        await pilot.press("enter")
        await reach(pilot, app, PlanScreen)

    assert scene.params("filter.add.plan")[0]["name"] == "github"


# ----------------------------------------------------------------------------
async def test_a_taken_name_and_a_missing_anchor_are_needed(scene):
    """Checks 25 and 28. Break: check only that Name is not blank."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        await named(pilot, app, "announce")

        assert status(app) == "Another filter has that name."

        await named(pilot, app, "github")
        app.screen.query_one("#where", Select).value = "before"
        await pilot.pause()

        assert status(app) == "Needs the filter to go before."


# ----------------------------------------------------------------------------
async def test_the_match_settings_offer_every_value(scene):
    """Check 30: two and three options, sent unchanged."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        match = app.screen.query_one("#match", RadioChoice)
        compare = app.screen.query_one("#compare", RadioChoice)

        assert list(match.options) == ["any", "all"]
        assert list(compare.options) == ["contains", "is", "matches"]
        assert str(compare.options["matches"].label).startswith(
            "the value is a pattern"
        )


# ----------------------------------------------------------------------------
async def test_no_colour_still_names_what_is_needed(scene, monkeypatch):
    """Check 31: the words say it, colour or none."""
    monkeypatch.setenv("NO_COLOR", "1")
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)

        assert "Needs a name." in screen_text(app)


# ############################################################################
# Editing a filter (#523)
# ############################################################################


# ----------------------------------------------------------------------------
async def test_edit_opens_the_filter_from_its_document(scene):
    """Checks 33, 37 and 38. Break: open an empty form and this goes
    red."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        form = app.screen

        assert lines(app)[1].strip() == "Edit the filter 'all-lists'"
        assert form.query_one("#name", Input).value == "all-lists"
        assert [(row.chosen()[1], row.text()) for row in matches(app)] == [
            ("To", "@lists.example.com")
        ]
        assert form.query_one("#move_to", Input).value == "Lists"
        assert form.query_one("#mark_read").value
        assert "\\Flagged" in shown(app, "#also-set")
        assert not form.query("#where")
        assert "Where" not in [line.strip() for line in lines(app)]
        assert app.focused is matches(app)[0].query_one(".value", Input)


# ----------------------------------------------------------------------------
async def test_a_filter_mailctl_cannot_read_back_is_not_opened(scene):
    """Check 35. Break: open the form with an empty document."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app, down=1)
        await reach(pilot, app, CantEditScreen)

        assert (
            "Can't edit 'announce': it tests something mailctl does not read"
            in shown(app, "#cant-edit-why")
        )
        assert not any(
            isinstance(each, AddScreen) for each in app.screen_stack
        )


# ----------------------------------------------------------------------------
async def test_an_untouched_edit_sends_the_document_back(scene):
    """Check 36. Break: send a placement, or drop a flag the form has no
    toggle for, and this goes red."""
    scene.flow(filters=EDITABLE, plan=SAME_PLAN)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert "Nothing changed in 'all-lists'." in shown(app, "#plan-note")

    assert scene.params("filter.add.plan") == [
        {**DOCUMENT, "name": "all-lists", "replace": True}
    ]


# ----------------------------------------------------------------------------
async def test_an_edit_says_changes_and_changed(scene):
    """Check 39. Break: keep the add's words and this goes red."""
    scene.flow(filters=EDITABLE, plan=EDIT_PLAN)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        matches(app)[0].query_one(".value", Input).value = "@other.example"
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert shown(app, "#plan-title") == "Save the changes to 'all-lists'?"

        await pilot.press("y")
        await settle(
            pilot,
            lambda: (
                "Changed on the mail server: filter 'all-lists'."
                in screen_text(app)
            ),
        )
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)

        assert app.screen.names[0] == "all-lists"


# ----------------------------------------------------------------------------
async def test_a_rename_is_a_rename_then_a_replace(scene):
    """Check 40. Break: save under the new name with replace alone, and
    no rename is sent, so the old filter is left behind."""
    scene.flow(
        filters=EDITABLE,
        plan=EDIT_PLAN,
        rename_plan=RENAME_PLAN,
        rename_result=RENAME_RESULT,
        filters_after=RENAMED,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        await named(pilot, app, "b")
        matches(app)[0].query_one(".value", Input).value = "@other.example"
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert shown(app, "#plan-title") == (
            "Rename 'all-lists' to 'b' and save the changes?"
        )

        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == "saved")
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: app.screen.names[0] == "b")

        assert "all-lists" not in app.screen.names

    methods = [
        method
        for method in scene.seen()["methods"]
        if method.startswith("filter.") and method != "filter.list"
    ]

    assert methods == [
        "filter.add.plan",
        "filter.rename.plan",
        "filter.rename.execute",
        "filter.add.plan",
        "filter.add.execute",
    ]
    assert scene.params("filter.rename.plan") == [
        {"name": "all-lists", "new_name": "b"}
    ]
    last = scene.params("filter.add.plan")[-1]

    assert (last["name"], last["replace"]) == ("b", True)
    assert "placement" not in last


# ----------------------------------------------------------------------------
async def test_a_taken_name_counts_only_when_another_filter_has_it(scene):
    """Check 41. Break: count the filter's own name as taken."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)

        assert status(app) == "Not saved yet."

        await named(pilot, app, "announce")

        assert status(app) == "Another filter has that name."


# ----------------------------------------------------------------------------
async def test_a_change_refused_after_the_rename_says_so(scene):
    """Check 42. Break: report the refusal as nothing saved, or leave the
    form under the old name, and this goes red."""
    scene.flow(
        filters=EDITABLE,
        plan=EDIT_PLAN,
        rename_plan=RENAME_PLAN,
        rename_result=RENAME_RESULT,
        refuse="filter.add.plan",
        refuse_from=2,
        refusal_message="the folder name is not allowed",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        await named(pilot, app, "b")
        matches(app)[0].query_one(".value", Input).value = "@other.example"
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)
        await pilot.press("y")
        _heading, words = await error_popup(pilot, app)

        assert words[0] == "mailctl refused: the folder name is not allowed"

        await pilot.press("escape")
        await settle(pilot, lambda: app.screen.state == "failed")
        await pilot.press("enter")
        await reach(pilot, app, AddScreen)

        assert status(app).startswith(
            "Renamed to 'b'; the other changes were not saved: mailctl "
            "refused: the folder name is not allowed"
        )
        assert lines(app)[1].strip() == "Edit the filter 'b'"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("refused", "first"),
    [
        ("filter.rename.execute", "Can't save 'all-lists'"),
        (
            "filter.add.execute",
            "Renamed to 'b', but the other changes were not saved",
        ),
    ],
)
async def test_a_rename_refused_as_the_filter_set_changed_says_so(
    scene, refused, first
):
    """Refused, coded ``filterset_changed``, at the rename or at the
    change after it, the save says so in a popup, as one without a
    rename does (#584). Break: open it on the plain save alone, and this
    goes red."""
    scene.flow(
        filters=EDITABLE,
        plan=EDIT_PLAN,
        rename_plan=RENAME_PLAN,
        rename_result=RENAME_RESULT,
        refuse=refused,
        refusal_code="filterset_changed",
        refusal_message="the filter set changed",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        await named(pilot, app, "b")
        matches(app)[0].query_one(".value", Input).value = "@other.example"
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)
        await pilot.press("y")
        await reach(pilot, app, SetChangedScreen)

        assert str(
            app.screen.query_one("#set-changed-why", Static).render()
        ) == (f"{first}: the filter set changed")
        assert not any(
            isinstance(each, ErrorScreen) for each in app.screen_stack
        )


# ----------------------------------------------------------------------------
async def test_mail_s_form_is_never_an_edit(scene):
    """A filter started from a message adds, never replaces."""
    scene.flow(like=LIKE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        await named(pilot, app)
        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)

        assert isinstance(app.screen.app.mail_screen(), MailScreen)

    assert "replace" not in scene.params("filter.add.plan")[0]


# ----------------------------------------------------------------------------
def test_the_divider_is_a_value_no_header_can_have():
    """A header's name holds no space, so a reserved value never meets
    one."""
    assert " " in DIVIDER


# ############################################################################
# Reset
# ############################################################################


# ----------------------------------------------------------------------------
async def reset_asked(pilot, app) -> None:
    await pilot.press("ctrl+o")
    await reach(pilot, app, ResetScreen)


# ----------------------------------------------------------------------------
async def test_reset_with_nothing_changed_does_nothing(scene):
    """Reset is dimmed while the form is as it opened, and pressed then,
    says so and asks nothing. Break: ask anyway, or offer it, and this
    goes red."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        form = app.screen
        await settle(pilot, lambda: form.opened_state is not None)

        assert not form.changed_since_opened()
        assert form.check_action("reset", ()) is None

        await pilot.press("ctrl+o")
        await pilot.pause(0.1)

        assert app.screen is form
        assert shown(app, "Notice").endswith(
            "nothing has changed since it was last saved."
        )


# ----------------------------------------------------------------------------
async def test_reset_puts_an_edit_back_as_last_saved(scene):
    """A filter edited, then reset: asked first, Close keeps the changes,
    and Reset puts every field back as the filter was saved. Break: reset
    without asking, keep a field, or keep the added row, and this goes
    red."""
    scene.flow(filters=EDITABLE)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        form = app.screen
        await settle(pilot, lambda: form.opened_state is not None)
        await named(pilot, app, "renamed")
        matches(app)[0].query_one(".value", Input).value = "@other.example"
        form.query_one("#mark_read").value = False
        await pilot.press("ctrl+n")
        await pilot.pause(0.1)

        assert form.check_action("reset", ()) is True

        await reset_asked(pilot, app)

        assert shown(app, "#reset-what") == (
            "Put every field back to the filter 'all-lists' as it was last "
            "saved? What you changed here since then is lost; nothing on "
            "the mail server changes."
        )

        await pilot.press("escape")
        await reach(pilot, app, AddScreen)

        assert app.screen is form
        assert form.query_one("#name", Input).value == "renamed"

        await reset_asked(pilot, app)
        await pilot.press("y")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, AddScreen) and app.screen is not form
            ),
        )
        again = app.screen
        await pilot.pause(0.1)

        assert again.query_one("#name", Input).value == "all-lists"
        assert [(row.chosen()[1], row.text()) for row in matches(app)] == [
            ("To", "@lists.example.com")
        ]
        assert again.query_one("#mark_read").value
        assert again.query_one("#move_to", Input).value == "Lists"
        assert shown(app, "Notice") == (
            "Reset: the filter as it was last saved."
        )
        assert not again.changed_since_opened()

        # Escape still goes back to Filters, as from the form it replaced.
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)


# ----------------------------------------------------------------------------
async def test_reset_puts_a_form_from_a_message_back_as_it_opened(scene):
    """A new filter from a message, changed, then reset by the button:
    the form filled in from the message again, nothing planned. Break: reset
    to an empty form, or send a request, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_message(pilot, app)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        form = app.screen
        await settle(pilot, lambda: form.opened_state is not None)
        guessed = [(row.chosen()[1], row.text()) for row in matches(app)]
        sent = list(scene.seen()["methods"])
        await named(pilot, app, "github")
        matches(app)[0].query_one(".value", Input).value = "changed"
        await pilot.pause()
        await reset_asked(pilot, app)

        assert shown(app, "#reset-what") == (
            "Put every field back to how the form was when it opened? What "
            "you changed here since then is lost; nothing on the mail "
            "server changes."
        )

        await pilot.click("#reset")
        await settle(
            pilot,
            lambda: (
                isinstance(app.screen, AddScreen) and app.screen is not form
            ),
        )
        await pilot.pause(0.1)

        assert app.screen.query_one("#name", Input).value == ""
        assert [(row.chosen()[1], row.text()) for row in matches(app)] == (
            guessed
        )
        assert shown(app, "#add-title") == (
            "Add a filter from the selected message"
        )
        assert shown(app, "Notice") == "Reset: the form as it opened."
        # Nothing planned or saved; the folders read again, as on opening.
        assert [
            method
            for method in scene.seen()["methods"][len(sent) :]
            if method != "folder.list"
        ] == []
