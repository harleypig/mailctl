"""The settings file and the state file of #584's second layer.

The settings file is the user's and the TUI writes it only through View,
Save settings to file, changing the value on each line it lists and
nothing else; the state file is the TUI's, written whole whenever
something it remembers changes. At the start the settings file wins, key
by key. The acceptance checks are the design input's, numbered as there.
"""

import os
import tomllib

import pytest
from conftest import digest, keep_settings, reach, settle
from mailctl_tui import prefs, tips
from mailctl_tui.app import PasswordScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.settings import SaveSettingsScreen, home_words
from mailctl_tui.themes import THEMES
from test_tree import folders, note, on_tree, ready, tree_rows
from textual.events import MouseMove
from textual.widgets import Static

SMALL = (80, 24)
WIDE = (120, 40)

FOLDERS = folders("INBOX", "Archive", "Work", "Work.Clients")

# A settings file as a person writes one: comments, a blank line, a key
# the TUI does not know, a comment after a value, and a table.
HAND_WRITTEN = """\
# My mailctl TUI settings.

theme = "light"  # mine
layout = 'stacked'
headers = ["From", "Subject"]
mine = "kept"

[later]
note = "a table the TUI does not read"
"""


# ----------------------------------------------------------------------------
def state() -> dict:
    return tomllib.loads(prefs.state_path().read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------
def write(text: str) -> None:
    where = prefs.path()
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(text, encoding="utf-8")


# ----------------------------------------------------------------------------
def overlay_text(app) -> str:
    return str(app.screen.query_one("#save-plan", Static).render())


# ############################################################################
# Which file wins
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_settings_file_wins_over_the_state_key_by_key(tmp_path):
    """Check 43, by key: a value the settings file has wins; one it has
    not comes from the state; one neither has is the default. Break: let
    the state win, and editing the file would do nothing."""
    settings = tmp_path / "tui.toml"
    kept = tmp_path / "tui-state.toml"
    settings.write_text('theme = "light"\n', encoding="utf-8")
    kept.write_text(
        'theme = "dark"\nlayout = "side"\nfolder_width = 14\n',
        encoding="utf-8",
    )
    loaded = prefs.load(settings, kept)

    assert loaded.theme == "light"
    assert loaded.layout == "side"
    assert loaded.folder_width == 14
    assert loaded.folder_tree == "shown"
    assert loaded.settings == {"theme": "light"}


# ----------------------------------------------------------------------------
async def test_the_app_starts_with_the_settings_files_theme(scene):
    """Check 43, end to end."""
    keep_settings(theme="light")
    kept = prefs.state_path()
    kept.parent.mkdir(parents=True)
    kept.write_text('theme = "dark"\n', encoding="utf-8")
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)

        assert app.theme == THEMES["light"].name


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", prefs.KEYS, ids=lambda key: key.name)
def test_a_note_says_which_setting_before_the_path(tmp_path, key):
    """The tip row holds 58 columns at 60, and a path can be any length.
    Break: name the file before what is wrong with it."""
    where = tmp_path / ("long" * 20) / "tui.toml"
    where.parent.mkdir()
    where.write_text(f"{key.name} = -1.5\n", encoding="utf-8")
    note = (
        prefs.load(where).note
        if key.settings
        else prefs.load(tmp_path / "none", where).note
    )

    assert note.startswith(f"Not used: {key.name} is -1.5")
    assert note.index("-1.5") + len("-1.5") <= 58
    assert note.index(key.allowed) < note.index(str(where))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("held", "why"),
    [
        (b'theme = "dark"\nlayout\n', "Not used: not TOML at line 2, column "),
        (b'theme = "dark', "Not used: not TOML at "),
        (b"\xff", "Not used: it is not UTF-8: "),
    ],
    ids=["a line", "the end", "bytes"],
)
def test_a_note_says_why_a_file_is_not_read_before_its_path(
    tmp_path, held, why
):
    """Break: name the file before the reason."""
    where = tmp_path / "tui.toml"
    where.write_bytes(held)
    note = prefs.load(where).note

    assert note.startswith(why)
    assert len(why) <= 58
    assert str(where) in note


# ----------------------------------------------------------------------------
def test_a_folder_in_the_files_place_is_said(tmp_path):
    note = prefs.load(tmp_path).note

    assert note == f"Not used: Is a directory: {tmp_path}."


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("line", "named"),
    [
        ("folder_width = 99", "a whole number from 6 to 40"),
        ("folder_width = true", "a whole number from 6 to 40"),
        ('folder_tree = "maybe"', '"shown", "hidden"'),
        ('layout = "sideways"', '"stacked", "side"'),
    ],
)
def test_a_bad_value_is_named_with_what_it_may_be(tmp_path, line, named):
    """A bad value in the settings file falls back to the state's, is
    named with the file, the key and what it may be, and the file is left
    as it was. Break: overwrite or skip it silently and this goes red."""
    settings = tmp_path / "tui.toml"
    kept = tmp_path / "tui-state.toml"
    settings.write_text(line + "\n", encoding="utf-8")
    kept.write_text("folder_width = 12\n", encoding="utf-8")
    loaded = prefs.load(settings, kept)
    key = line.split()[0]

    assert loaded.note.startswith(f"Not used: {key} is ")
    assert str(settings) in loaded.note
    assert named in loaded.note
    assert key not in loaded.settings
    assert settings.read_text(encoding="utf-8") == line + "\n"

    if key == "folder_width":
        assert loaded.folder_width == 12


# ############################################################################
# The state file
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_theme_picked_goes_to_the_state_file(scene, own_config):
    """Check 42: no settings file and no state file; a theme picked is
    written to the state file, never to the settings file, and the next
    start uses it. Break: write the settings file and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await app.run_action("theme('dark')")

        assert note(app) == "Theme: dark. Kept for next time."

    assert state()["theme"] == "dark"
    header = prefs.state_path().read_text(encoding="utf-8").splitlines()[0]

    assert header == (
        f"# Written by the mailctl TUI. Your settings are in {prefs.path()}."
    )
    assert not prefs.path().exists()

    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await ready(pilot, again)

        assert again.theme == THEMES["dark"].name


# ----------------------------------------------------------------------------
async def test_a_change_the_settings_file_overrides_says_so(scene):
    """7.2: picking a theme the settings file says otherwise about lasts
    the run, and the status line says how to keep it."""
    keep_settings(theme="light")
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await app.run_action("theme('dark')")

        assert note(app) == (
            'Theme: dark, for this run. Your settings file says "light"; '
            'View, Save settings to file keeps "dark".'
        )

    assert state()["theme"] == "dark"


# ----------------------------------------------------------------------------
async def test_the_folders_open_come_back_after_a_restart(scene):
    """Check 10's second half. Break: keep the folders open for the run
    alone and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        assert "+Work" in tree_rows(app)

        await on_tree(pilot, app, "Work")
        await pilot.press("space")
        await pilot.pause()

        assert "-Work" in tree_rows(app)

    assert "Work" in state()["open_folders"]

    again = scene.app()

    async with again.run_test(size=WIDE) as pilot:
        await ready(pilot, again)

        assert "-Work" in tree_rows(again)
        assert any(row.strip() == "Clients" for row in tree_rows(again))


# ----------------------------------------------------------------------------
async def test_a_drag_keeps_the_width_in_the_state_file(scene):
    """Check 14's state half: a drag to 16 is in the state file once let
    go, and a new run draws 16. Break: keep the width for the run alone
    and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.mouse_down(None, offset=(10, 5))
        await pilot._post_mouse_events([MouseMove], offset=(16, 5), button=1)
        await pilot.pause()
        await pilot.mouse_up(None, offset=(16, 5))
        await pilot.pause()

        assert app.folder_width == 16

    assert state()["folder_width"] == 16

    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await ready(pilot, again)

        assert again.screen.query_one("#folder-pane").region.width == 16


# ----------------------------------------------------------------------------
async def test_the_next_run_carries_on_from_the_next_tip(scene):
    """Check 28's second half: quit, start again, and the general tip
    after the last one shown is the first. Break: start each run from tip 1
    and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        shown_last = app.notice
        after = 1

    assert state()["next_tip"] == after

    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await ready(pilot, again)

        assert again.notice == tips.TIPS[after].text()
        assert again.notice != shown_last


# ----------------------------------------------------------------------------
async def test_the_tree_hidden_stays_hidden(scene):
    """``folder_tree``: ``t`` is remembered, and a new run starts so."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("t")
        await settle(pilot, lambda: app.screen.has_class("-tree-hidden"))

    assert state()["folder_tree"] == "hidden"

    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await ready(pilot, again)

        assert again.screen.has_class("-tree-hidden")


# ############################################################################
# Saving into the settings file
# ############################################################################


# ----------------------------------------------------------------------------
async def test_saving_changes_the_value_and_nothing_else(scene):
    """Check 44: ``theme = "light"  # mine``; dark picked; Save settings
    to file and ``y``; the line reads ``theme = "dark"  # mine`` and every
    other line is byte for byte as it was. Break: write the file whole and
    this goes red."""
    write(HAND_WRITTEN)
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await app.run_action("theme('dark')")
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)

        assert '"light"' in overlay_text(app)
        assert "becomes" in overlay_text(app)
        assert "Only this line changes." in overlay_text(app)
        assert app.focused is app.screen.query_one("#save")

        await pilot.press("y")
        await reach(pilot, app, MailScreen)

        assert app.notice.endswith(
            f"Saved theme to {home_words(prefs.path())}."
        )

    after = prefs.path().read_text(encoding="utf-8").splitlines()
    before = HAND_WRITTEN.splitlines()

    assert after[2] == 'theme = "dark"  # mine'
    assert after[:2] + after[3:] == before[:2] + before[3:]


# ----------------------------------------------------------------------------
async def test_the_overlay_lists_only_what_differs(scene):
    """Check 45: nothing differing, it says so, offers no Save, and Escape
    leaves the file alone."""
    write(HAND_WRITTEN)
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)

        assert "Nothing to save." in overlay_text(app)
        assert not app.screen.query("#save")

        await pilot.press("y", "escape")
        await reach(pilot, app, MailScreen)

    assert prefs.path().read_text(encoding="utf-8") == HAND_WRITTEN


# ----------------------------------------------------------------------------
def test_only_keys_the_file_has_are_listed(tmp_path):
    """Check 45 by key: a key the file does not have is not added, and
    one it has with the same value is not listed."""
    where = tmp_path / "tui.toml"
    where.write_text('theme = "dark"\nlayout = "stacked"\n', encoding="utf-8")
    plan = prefs.plan_save(
        where, prefs.Prefs(theme="dark", layout="side", folder_width=20)
    )

    assert [change.key for change in plan.changes] == ["layout"]
    assert plan.changes[0].old == '"stacked"'
    assert plan.changes[0].new == '"side"'


# ----------------------------------------------------------------------------
async def test_with_no_settings_file_saving_makes_one(scene):
    """Check 46: the settings in force, under a comment naming each
    key. Break: save only what differs from the defaults and this goes
    red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await pilot.press("greater_than_sign", "v")
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)

        assert "There is no settings file yet." in overlay_text(app)

        await pilot.press("y")
        await reach(pilot, app, MailScreen)

    text = prefs.path().read_text(encoding="utf-8")
    written = tomllib.loads(text)

    assert written == {
        "theme": "terminal",
        "layout": "side",
        "folder_width": 11,
        "folder_tree": "shown",
        "filter_list": 0,
        "mark_read_after": 0,
    }
    assert text.startswith("# The mailctl TUI's settings. You own this file")
    assert (
        len([line for line in text.splitlines() if line.startswith("#")]) <= 16
    )


# ----------------------------------------------------------------------------
def test_a_key_inside_a_table_is_not_rewritten(tmp_path):
    """Check 47: ``folder_width`` in a table gets a ``!`` line and is left
    alone; the others are written. Break: rewrite the first line naming
    the key wherever it is and this goes red."""
    where = tmp_path / "tui.toml"
    text = 'theme = "light"\n\n[mine]\nfolder_width = 12\n'
    where.write_text(text, encoding="utf-8")
    plan = prefs.plan_save(where, prefs.Prefs(theme="dark", folder_width=20))

    assert plan.refused == ["folder_width"]
    assert [change.key for change in plan.changes] == ["theme"]

    prefs.execute_save(plan)

    assert where.read_text(encoding="utf-8") == text.replace("light", "dark")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "line",
    [
        'theme = """\nlight"""',
        "theme = '''light'''",
        "theme = { x = 1 }",
    ],
)
def test_a_value_written_another_way_is_left_for_the_hand(tmp_path, line):
    """A value spread over lines or not plain is refused, never guessed
    at."""
    where = tmp_path / "tui.toml"
    where.write_text(line + "\n", encoding="utf-8")
    plan = prefs.plan_save(where, prefs.Prefs(theme="dark"))

    assert plan.refused == ["theme"]
    assert not plan.can_save


# ----------------------------------------------------------------------------
def test_the_old_header_line_alone_is_replaced(tmp_path):
    """Check 48. Break: leave it, or replace any first comment, and this
    goes red."""
    where = tmp_path / "tui.toml"
    where.write_text(
        f'{prefs.OLD_HEADER}\ntheme = "light"\nlayout = "side"\n',
        encoding="utf-8",
    )
    prefs.execute_save(prefs.plan_save(where, prefs.Prefs(layout="side")))

    assert where.read_text(encoding="utf-8").splitlines() == [
        prefs.NEW_HEADER,
        'theme = "terminal"',
        'layout = "side"',
    ]

    where.write_text('# my own\ntheme = "light"\n', encoding="utf-8")
    prefs.execute_save(prefs.plan_save(where, prefs.Prefs()))

    assert where.read_text(encoding="utf-8").splitlines()[0] == "# my own"


# ----------------------------------------------------------------------------
def test_a_file_changed_since_the_plan_is_not_saved(tmp_path):
    where = tmp_path / "tui.toml"
    where.write_text('theme = "light"\n', encoding="utf-8")
    plan = prefs.plan_save(where, prefs.Prefs(theme="dark"))
    where.write_text('theme = "light"\n# edited\n', encoding="utf-8")

    with pytest.raises(prefs.SaveRefused):
        prefs.execute_save(plan)

    assert where.read_text(encoding="utf-8") == 'theme = "light"\n# edited\n'


# ----------------------------------------------------------------------------
async def test_a_save_that_fails_says_why_and_changes_nothing(scene):
    """7.3: a write that fails says why on the overlay."""
    write('theme = "light"\n')
    folder = prefs.path().parent
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await ready(pilot, app)
        await app.run_action("theme('dark')")
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)
        os.chmod(folder, 0o500)

        try:
            await pilot.press("y")
            await pilot.pause(0.2)
            refusal = str(app.screen.query_one("#save-refusal").render())

        finally:
            os.chmod(folder, 0o700)

        assert refusal.startswith("Not saved: ")
        assert isinstance(app.screen, SaveSettingsScreen)

    assert prefs.path().read_text(encoding="utf-8") == 'theme = "light"\n'


# ----------------------------------------------------------------------------
async def test_neither_file_holds_the_password(scene):
    """Check 49: after a session that prompted for the password, neither
    file holds it."""
    secret = "not-in-any-file-7"
    scene.flow(folders=FOLDERS, password_sha256=digest(secret))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*secret, "enter")
        await ready(pilot, app)
        await app.run_action("theme('dark')")
        await app.run_action("save_settings")
        await reach(pilot, app, SaveSettingsScreen)
        await pilot.press("y")
        await reach(pilot, app, MailScreen)

    for where in (prefs.path(), prefs.state_path()):
        text = where.read_text(encoding="utf-8")

        assert secret not in text
        assert "password" not in text.lower()
