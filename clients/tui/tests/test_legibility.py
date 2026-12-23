"""Legibility at 80x24 and without colour, the theme, and the TUI's own
preferences (#515), against the stub API.

Each test names the acceptance check of the agreed design (#486, section
5) it runs, R19 and R20, as it applies to the screens the TUI has, and
R21 and R22 for what this issue added.

Contrast is measured on what is drawn: every glyph of the screen as
Textual composes it, its colour against the colour behind it, by WCAG
2's relative luminance. The app's own themes are measured. The terminal's
theme cannot be: its colours are the terminal's, so what is checked there
is that every word is drawn in the terminal's own foreground on its own
background, or the two swapped, so its contrast is the terminal's own.
"""

import pytest
from conftest import (
    FILTERS,
    LISTING,
    digest,
    keep_settings,
    name_it,
    open_find,
    opened,
    put_folder,
    reach,
    settle,
)
from mailctl_tui import prefs
from mailctl_tui.app import MailctlApp, PasswordScreen
from mailctl_tui.fit import ELLIPSIS, budget, cut
from mailctl_tui.frame import KeyMapScreen, MenuScreen
from mailctl_tui.screens import AddScreen, MailScreen, PlanScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen
from mailctl_tui.themes import THEMES, Toggle
from rich.cells import cell_len
from rich.color import Color
from test_flow import open_form, open_plan, ready, search, shown
from test_wording import close_popup, popups, provider_words
from textual.command import CommandPalette
from textual.containers import VerticalScroll
from textual.widgets import DataTable, Input, Label
from textual.widgets._footer import FooterKey

SMALL = (80, 24)
NARROW = (60, 20)
TINY = (40, 15)

# A glyph of a border or a box: a component, held to 3:1, not 4.5:1.
BOX = range(0x2500, 0x25A0)


# ############################################################################
# Measuring what is drawn
# ############################################################################


# ----------------------------------------------------------------------------
def luminance(color: Color) -> float:
    """WCAG 2's relative luminance of ``color``."""
    channels = []

    for value in color.get_truecolor():
        value /= 255
        channels.append(
            value / 12.92
            if value <= 0.03928
            else ((value + 0.055) / 1.055) ** 2.4
        )

    red, green, blue = channels

    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


# ----------------------------------------------------------------------------
def ratio(one: Color, other: Color) -> float:
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)

    return (lighter + 0.05) / (darker + 0.05)


# Folders for the tree's look: Lists closed, INBOX open on the folder
# listed.
TREE_FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [
        {"name": name, "subscribed": True}
        for name in ("INBOX", "INBOX.Lists", "Lists", "Lists.GitHub")
    ],
}


# ----------------------------------------------------------------------------
def glyphs(app):
    """Every glyph on the screen up now, but a dimmed key's (one not
    usable now, R5) and, under a modal, the faded screen behind it:
    ``(x, y, glyph, foreground, background)``, the two swapped where the
    glyph is drawn reversed."""
    screen = app.screen

    for y, strip in enumerate(screen._compositor.render_strips()):
        x = 0

        for segment in strip:
            style = segment.style
            width = cell_len(segment.text)

            if segment.text.strip() and style is not None:
                widget, _ = screen.get_widget_at(x, y)
                dimmed = isinstance(widget, FooterKey) and widget.has_class(
                    "-disabled"
                )
                behind = screen.is_modal and widget is screen

                if not (dimmed or behind):
                    fore, back = style.color, style.bgcolor

                    if style.reverse:
                        fore, back = back, fore

                    for glyph in segment.text.strip():
                        yield x, y, glyph, fore, back

            x += width


# ----------------------------------------------------------------------------
def too_faint(app) -> list[str]:
    """Each glyph below its bar: 4.5:1 for text, 3:1 for a border."""
    found = []

    for x, y, glyph, fore, back in glyphs(app):
        if fore is None or back is None or fore.is_default or back.is_default:
            found.append(f"{x},{y} {glyph!r}: a colour left to the terminal")

            continue

        bar = 3.0 if ord(glyph) in BOX else 4.5
        measured = ratio(fore, back)

        if measured < bar:
            found.append(f"{x},{y} {glyph!r}: {measured:.2f} < {bar}")

    return found


# ----------------------------------------------------------------------------
def not_the_terminals(app) -> list[str]:
    """Each glyph not drawn in the terminal's own colours. A box's sides,
    and a scroll bar, may be grey while they do not have the focus."""
    found = []

    for x, y, glyph, fore, back in glyphs(app):
        default = (fore is None or fore.is_default) and (
            back is None or back.is_default
        )
        grey_box = ord(glyph) in BOX and 8 in (
            getattr(fore, "number", None),
            getattr(back, "number", None),
        )

        if not (default or grey_box):
            found.append(f"{x},{y} {glyph!r}: {fore} on {back}")

    return found


# ----------------------------------------------------------------------------
def text(app) -> str:
    """The screen up now as characters, one line a row."""
    return "\n".join(
        "".join(segment.text for segment in strip)
        for strip in app.screen._compositor.render_strips()
    )


# ----------------------------------------------------------------------------
async def every_screen(pilot, app, scene, check) -> dict[str, list[str]]:
    """``check`` run on every screen the TUI has, with each kind of
    control focused: a listing's cursor row, a field, a toggle, a list
    of options, the review, the key map, the command list, and every
    popup."""
    found = {}

    def look(name: str) -> None:
        # The walk reads what is drawn, so a blank screen would pass it
        # unread: every screen but the key map, which covers the frame,
        # shows the menu bar (#584), or the heading of the one popup that
        # sits over it (#647).
        drawn = text(app)
        over = name.startswith("move all to")
        top = "─ Move all listed ─" if over else "F10 menus"

        assert drawn.strip(), name

        if name != "key map":
            assert top in drawn.splitlines()[0], name

        found[name] = check(app)

    await search(pilot, app)
    look("listing")
    # The folder tree, one folder closed and one open (#584).
    app.screen.show_folders(TREE_FOLDERS)
    await pilot.pause(0.1)
    look("folder tree")
    await pilot.press("f10")
    await reach(pilot, app, MenuScreen)
    look("menu")
    await pilot.press("escape")
    await reach(pilot, app, MailScreen)
    form = await open_find(pilot, app)
    await pilot.pause(0.1)
    look("search form")
    form.query_one("#match").focus()
    await pilot.pause(0.1)
    look("search form, a list")
    await pilot.press("escape")
    await reach(pilot, app, MailScreen)
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)
    look("filters")
    # One filter read whole under the list, its finding and its stop in
    # words, the focus in it (#584).
    await pilot.press("down", "enter")
    await pilot.pause(0.2)
    look("filter view")
    # Why that filter cannot be edited, in its popup over Filters (#584).
    await pilot.press("e")
    await reach(pilot, app, CantEditScreen)
    look("can't edit")
    await pilot.press("escape")
    await reach(pilot, app, FiltersScreen)

    # The other popups, over Filters (#584).
    for name, popup in popups().items():
        app.push_screen(popup)
        await reach(pilot, app, type(popup))
        await pilot.pause(0.1)
        look(name)
        await close_popup(pilot, popup)
        await reach(pilot, app, FiltersScreen)

    await pilot.press("escape")
    await pilot.pause(0.1)
    await pilot.press("?")
    await reach(pilot, app, KeyMapScreen)
    look("key map")
    await pilot.press("escape", "ctrl+p")
    await reach(pilot, app, CommandPalette)
    await pilot.pause(0.3)
    look("command list")
    await pilot.press("escape", "1", "escape")
    await open_form_from(pilot, app)
    look("form field")
    app.screen.query_one("#mark_read", Toggle).focus()
    await pilot.pause(0.1)
    look("form toggle")
    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)
    look("review")
    await pilot.press("y")
    await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)
    look("saved")

    return found


# ----------------------------------------------------------------------------
async def open_form_from(pilot, app) -> None:
    """The add form, from the listing already shown."""
    await reach(pilot, app, MailScreen)
    app.screen.query_one("#messages", DataTable).focus()
    await pilot.press("enter")
    await opened(pilot, app)
    await pilot.press("a")
    await reach(pilot, app, AddScreen)
    await name_it(pilot, app)
    # Typed, or chosen where the walk read the folders (#523).
    await put_folder(pilot, app, "GitHub")


# ############################################################################
# R20: legible, and nothing told by colour alone
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("choice", ["dark", "light"])
async def test_the_apps_themes_meet_the_contrast_bars(scene, choice):
    """R20. Text, the cursor row included, at 4.5:1 or better, and the
    focus border at 3:1 or better, on every screen. Break: draw the
    cursor row in Textual's own blue, or the status line by transparency,
    and this goes red."""
    scene.flow()
    keep_settings(theme=choice)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        assert app.theme == THEMES[choice].name

        found = await every_screen(pilot, app, scene, too_faint)

    assert {where: faint for where, faint in found.items() if faint} == {}


# ----------------------------------------------------------------------------
async def test_the_measure_catches_a_faint_cursor_row(scene, monkeypatch):
    """The measure is seen to fail: the app's dark theme with Textual's
    own cursor colours, the 3.78:1 the UI review found, goes red."""
    dark = THEMES["dark"]
    monkeypatch.setitem(dark.variables, "block-cursor-background", "#0178D4")
    monkeypatch.setitem(dark.variables, "block-cursor-foreground", "#e0e0e0")
    scene.flow()
    keep_settings(theme="dark")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await search(pilot, app)

        assert too_faint(app)


# ----------------------------------------------------------------------------
async def test_the_terminal_theme_draws_in_the_terminals_own_colours(scene):
    """R20, and D16: the default theme follows the terminal. Every word is
    the terminal's foreground on its background, or the two swapped, so
    no contrast is the app's to get wrong. Break: draw the notice line or
    a footer key in a colour, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        assert app.theme == THEMES["terminal"].name

        found = await every_screen(pilot, app, scene, not_the_terminals)

    assert {where: drawn for where, drawn in found.items() if drawn} == {}


# ----------------------------------------------------------------------------
async def test_a_toggle_reads_as_text(scene, monkeypatch):
    """R20. In a text capture of the form, a set toggle reads ``[x]``, an
    unset one ``[ ]``, also under NO_COLOR. Break: put Textual's glyph
    back and this goes red."""
    monkeypatch.setenv("NO_COLOR", "1")
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_form(pilot, app)
        toggle = app.screen.query_one("#mark_read", Toggle)
        toggle.scroll_visible(animate=False)
        await pilot.pause(0.1)
        drawn = text(app)

        assert "[x] Show a folder it creates in webmail" in drawn
        assert "[ ] Mark it read" in drawn

        toggle.value = True
        await pilot.pause(0.1)

        assert "[x] Mark it read" in text(app)


# ----------------------------------------------------------------------------
async def test_the_focus_reads_by_its_shape(scene, monkeypatch):
    """R20. Under NO_COLOR the focused field's sides are doubled and the
    others single, so the focus needs no colour; the cursor row is
    reversed. Break: give the focus only a colour, and this goes red."""
    monkeypatch.setenv("NO_COLOR", "1")
    scene.flow()
    keep_settings(theme="dark")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        # Textual strips every colour; the terminal's theme is in force,
        # whatever was chosen, since its states survive that.
        assert app.no_color and app.native_ansi_color
        assert app.theme == THEMES["terminal"].name

        await search(pilot, app)
        # The menu bar and the list's headings, then the row.
        cursor_row = app.screen._compositor.render_strips()[2]

        assert all(
            segment.style is not None and segment.style.reverse
            for segment in cursor_row
            if segment.text.strip() and "GitHub" in segment.text
        )
        assert any("GitHub" in segment.text for segment in cursor_row)

        await open_find(pilot, app)
        await pilot.pause(0.1)
        line = next(
            line for line in text(app).splitlines() if "text to" in line
        )

        # The value has the focus; the header beside it has not.
        assert line.count("║") == 2, line
        assert line.index("From") < line.index("║"), line


# ----------------------------------------------------------------------------
def underlined(strip, word: str) -> bool:
    return any(
        segment.style is not None and bool(segment.style.underline)
        for segment in strip
        if word in segment.text
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("choice", ["terminal", "dark", "light", "no colour"])
async def test_the_pane_with_the_focus_reads_without_colour(
    scene, monkeypatch, choice
):
    """#584, the title row gone. The list's cursor row is underlined only
    while the list has not the focus, and the line over the message is
    heavy only while the message has it: shapes, so the focus needs no
    colour, in every theme. Break: draw the blurred cursor by colour
    alone, or keep the line light, and this goes red."""
    if choice == "no colour":
        monkeypatch.setenv("NO_COLOR", "1")

    else:
        keep_settings(theme=choice)

    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await search(pilot, app)
        await settle(pilot, lambda: bool(app.screen.message))
        strips = app.screen._compositor.render_strips()

        assert not underlined(strips[2], "GitHub")
        assert set(text(app).splitlines()[9][11:].strip()) == {"─"}

        await pilot.press("enter")
        await settle(
            pilot, lambda: app.screen.pane_with_focus() == "reader-pane"
        )
        await pilot.pause(0.1)
        strips = app.screen._compositor.render_strips()

        assert underlined(strips[2], "GitHub")
        assert set(text(app).splitlines()[9][11:].strip()) == {"━"}


# ----------------------------------------------------------------------------
async def test_every_search_field_keeps_its_label(scene):
    """R20. Every search field's label stays on screen after typing.
    Break: label a field by its placeholder alone, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await search(pilot, app, folder="Lists", sender="GitHub")
        await open_find(pilot, app)
        await pilot.pause(0.1)
        drawn = text(app)

        for label in ("Mail matches", "In every row", "Folder", "List"):
            assert label in drawn, drawn

        assert "GitHub" in drawn


# ############################################################################
# R19: every main screen at 80x24, and at 60x20 without losing an action
# ############################################################################


# ----------------------------------------------------------------------------
def many_filters(count: int) -> dict:
    """``count`` filters with long names and long conditions."""
    item = FILTERS["filters"][0]

    return {
        **FILTERS,
        "filters": [
            {
                **item,
                "position": number,
                "name": f"a-filter-with-a-long-name-for-the-lists-{number}",
                # Shown whole in the pane, as mailctl cannot read it back.
                "source": (
                    f"# rule:[a-filter-with-a-long-name-for-the-lists-"
                    f"{number}]\n"
                    + f"# someone-{number}@lists.example.com\n"
                    * 3
                ),
                "tests": [
                    {
                        **item["tests"][0],
                        "keys": [f"someone-{number}@lists.example.com"] * 3,
                    }
                ],
            }
            for number in range(1, count + 1)
        ],
    }


# ----------------------------------------------------------------------------
def headings(table: DataTable) -> list[str]:
    return [str(column.label) for column in table.columns.values()]


# ----------------------------------------------------------------------------
async def test_the_filter_list_fits_and_cuts_with_an_ellipsis(scene):
    """R19. At 80x24 with long names and 300 filters, every column is on
    screen, nothing scrolls sideways, every cut cell ends in ``…``, and
    the filter under the cursor is shown whole below the list. Break:
    give the columns their natural width, and this goes red."""
    scene.write(capabilities={}, filters=many_filters(300))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: app.filters is not None)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        table = app.screen.query_one("#filters", DataTable)
        await settle(pilot, lambda: table.row_count == 300)
        await pilot.pause(0.2)

        assert headings(table) == ["#", "On", "Filter", "When", "Then", "Stop"]
        assert table.virtual_size.width <= table.size.width
        assert table.max_scroll_x == 0

        row = [cell.plain for cell in table.get_row_at(0)]

        assert row[2].endswith(ELLIPSIS) and row[3].endswith(ELLIPSIS)

        first = text(app).splitlines()[4]

        # The last column, left of the scroll bar.
        assert "stop" in first.split()[-2:], first

        # The filter under the cursor is read whole in the pane under the
        # list (#584, the operator's fifth note).
        await pilot.press("down")
        await pilot.pause(0.2)
        detail = shown(app, "#filter-text")

        assert "a-filter-with-a-long-name-for-the-lists-2" in detail
        assert detail.count("someone-2@lists.example.com") == 3


# ----------------------------------------------------------------------------
async def test_the_listing_keeps_the_state_on_screen(scene):
    """R19. At 80x24 with long From values, the state, a letter or two
    under no heading (#584, #520), is on screen for every message row, and
    nothing scrolls sideways. Break: let From take its natural width, and
    this goes red."""
    long = (
        "Someone With A Very Long Display Name Indeed, Truly "
        "<someone@example.com>"
    )
    listing = {
        **LISTING,
        "messages": [
            {**item, "from": long, "flags": []} for item in LISTING["messages"]
        ],
    }
    scene.flow(listing=listing)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await search(pilot, app)
        table = app.screen.query_one("#messages", DataTable)

        assert headings(table)[0].strip() == ""
        assert table.max_scroll_x == 0

        lines = text(app).splitlines()

        for number in range(len(listing["messages"])):
            # Right of the folder tree and its divider.
            row = lines[2 + number][11:]

            assert row.split()[0] == "u", row


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW])
async def test_the_form_shows_its_title_and_first_field(scene, size):
    """R19. The add form shows its title and first field without
    scrolling, the focus on what to give; at 60x20 its labels go above
    their fields, so nothing scrolls sideways and no label is cut. Break:
    focus the destination with scrolling, or keep the labels beside their
    fields at 60, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_form(pilot, app)
        await pilot.pause(0.1)
        form = app.screen.query_one(VerticalScroll)

        assert form.scroll_y == 0
        assert form.max_scroll_x == 0
        assert "Add a filter" in text(app)
        assert app.screen.query_one("#name", Input).region.y < size[1] - 2
        assert app.focused is app.screen.query_one("#name", Input)

        for label in app.screen.query(Label):
            assert label.region.width >= cell_len(str(label.render())), str(
                label.render()
            )

        assert app.screen.has_class("-narrow") is (size == NARROW)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, NARROW])
async def test_after_a_save_the_outcome_is_on_screen(scene, size):
    """R19. After a save, that it is saved on the mail server and the
    local backup's path are on screen without scrolling by hand. Break:
    leave the review scrolled where it was, and this goes red at 60x20."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_plan(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)
        await pilot.pause(0.3)
        drawn = text(app)

        assert "Saved on the mail server" in drawn
        assert "/backups/managesieve-1.sieve" in drawn


# ----------------------------------------------------------------------------
async def test_the_password_prompt_is_whole_at_40_columns(scene):
    """R19. At 40x15 the password prompt is whole: what it asks, its
    field, and its keys. Break: fix its width at 60, and this goes red."""
    scene.write(capabilities={}, filters=FILTERS, password_sha256=digest("x"))
    app = scene.app()

    async with app.run_test(size=TINY) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.pause(0.2)
        drawn = text(app)

        assert "Enter to send it, Escape to" in drawn
        assert "cancel." in drawn
        assert app.screen.query_one(Input).region.width > 4


# ----------------------------------------------------------------------------
def test_a_cell_is_cut_with_an_ellipsis_by_the_columns_it_takes():
    assert cut("short", 9) == "short"
    assert cut("a long value", 6) == "a lon…"
    assert cell_len(cut("日本語テキスト", 6)) <= 6
    assert cut("日本語テキスト", 6).rstrip().endswith(ELLIPSIS)


# ----------------------------------------------------------------------------
def test_the_budget_keeps_fixed_columns_and_shares_the_rest():
    """A weight-0 column keeps its width; what a sharing column does not
    need goes to the others; none is narrower than three."""
    assert budget(68, [3, 16, 30, 50, 20], [0, 0, 2, 3, 0]) == [
        3,
        16,
        11,
        17,
        20,
    ]
    assert budget(60, [3, 5, 40], [0, 1, 1]) == [3, 5, 40]
    assert min(budget(10, [3, 16, 30, 50], [0, 0, 1, 1])) >= 3


# ############################################################################
# The theme, kept between runs
# ############################################################################


# ----------------------------------------------------------------------------
async def choose(pilot, app, words: str) -> None:
    """Choose a theme from the command list, by the keyboard alone."""
    await pilot.press("ctrl+p")
    await reach(pilot, app, CommandPalette)
    await pilot.press(*words)
    await pilot.pause(0.5)
    await pilot.press("enter")
    await settle(pilot, lambda: not isinstance(app.screen, CommandPalette))
    await pilot.pause(0.2)


# ----------------------------------------------------------------------------
async def test_a_theme_chosen_is_in_force_after_a_restart(scene, own_config):
    """D16, R21, #584 check 42. The theme is chosen from Ctrl+P by the
    keyboard alone, is in force at once, is remembered in the state file
    and not the settings file, and is in force when the TUI is started
    again. Break: forget to keep it, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await choose(pilot, app, "theme light")

        assert app.theme == THEMES["light"].name
        assert "Theme: light. Kept for next time." in shown(app, "Notice")

    kept = prefs.state_path().read_text(encoding="utf-8").splitlines()

    assert kept[0].startswith("# Written by the mailctl TUI.")
    assert 'theme = "light"' in kept
    assert not (own_config / "mailctl" / "tui.toml").exists()

    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await ready(pilot, again)

        assert again.theme == THEMES["light"].name
        assert "could not" not in shown(again, "Notice")


# ----------------------------------------------------------------------------
async def test_deleting_the_preferences_brings_back_the_default(
    scene, own_config
):
    """A deleted settings file is the default theme, and no error."""
    keep_settings(theme="dark")
    (own_config / "mailctl" / "tui.toml").unlink()
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)

        assert app.theme == THEMES["terminal"].name
        assert "could not" not in shown(app, "Notice")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("content", "said"),
    [
        (b"theme = \n", "could not be read"),
        (b"\xff\xfe", "could not be read"),
        (b'theme = "purple"\n', "not one the TUI offers"),
        (b"theme = [1]\n", "not one the TUI offers"),
    ],
)
async def test_an_unreadable_preference_falls_back_and_says_so(
    scene, own_config, content, said
):
    kept = own_config / "mailctl" / "tui.toml"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(content)
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)

        assert app.theme == THEMES["terminal"].name
        assert said in shown(app, "Notice")

        # Choosing a theme leaves the settings file as it was (#584).
        await ready(pilot, app)
        await choose(pilot, app, "theme dark")

    assert kept.read_bytes() == content


# ----------------------------------------------------------------------------
async def test_a_theme_that_cannot_be_kept_is_used_and_says_so(
    scene, own_config
):
    """A state directory that cannot be written: the theme is in force
    for this run, and the status line says it was not kept."""
    state = prefs.state_path().parent
    state.parent.mkdir(parents=True)
    state.write_text("a file, not a directory")
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await choose(pilot, app, "theme dark")

        assert app.theme == THEMES["dark"].name
        assert "for this run only" in shown(app, "Notice")


# ----------------------------------------------------------------------------
async def test_what_this_issue_writes_uses_no_provider_word(scene):
    """R22, extended to what #515 added: the theme commands, the notes on
    the preferences, the form's title, and the filter shown whole."""
    scene.flow()
    app = scene.app()
    said = [
        prefs.load(prefs.path()).note,
        "Add a filter",
        "Also, as sent",
        "Move it to",
    ]

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandPalette)
        await pilot.press(*"theme")
        await pilot.pause(0.5)
        said.append(text(app))
        await pilot.press("escape")
        await choose(pilot, app, "theme dark")
        said.append(shown(app, "Notice"))
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.2)
        said.append(shown(app, "#filter-text"))

    assert "Theme: dark" in said[4]
    assert provider_words(said) == []


# ----------------------------------------------------------------------------
def test_a_planted_provider_word_in_a_note_is_caught():
    """The guard above is seen to catch a provider word in a note."""
    assert provider_words(["No preferences for the Sieve script"])


# ----------------------------------------------------------------------------
def test_the_preferences_are_kept_where_the_user_keeps_mailctls(
    own_config, monkeypatch
):
    """``$XDG_CONFIG_HOME/mailctl/tui.toml``; ``~/.config`` where it is
    unset."""
    assert prefs.path() == own_config / "mailctl" / "tui.toml"

    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(own_config))

    assert prefs.path() == own_config / ".config" / "mailctl" / "tui.toml"


# ----------------------------------------------------------------------------
def test_the_state_is_kept_where_the_user_keeps_state(tmp_path, monkeypatch):
    """``$XDG_STATE_HOME/mailctl/tui-state.toml``; ``~/.local/state``
    where it is unset (#584)."""
    assert prefs.state_path() == tmp_path / "state" / "mailctl" / (
        "tui-state.toml"
    )

    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))

    assert prefs.state_path() == (
        tmp_path / ".local" / "state" / "mailctl" / "tui-state.toml"
    )


# ----------------------------------------------------------------------------
def test_the_app_reads_its_preferences_from_there(scene, own_config):
    keep_settings(theme="light")

    assert MailctlApp(["true"]).theme == THEMES["light"].name
