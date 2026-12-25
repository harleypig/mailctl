"""Mail's search form, in a popup (#584, the operator: "Make it a popup,
but it should be the same basic kind of form as the filter form, but
geared towards searching"), against the stub."""

import pytest
from conftest import SIZE, open_find, opened, pick, reach, settle
from mailctl_tui.find import ALL, FindField, FindRow, FindScreen
from mailctl_tui.matches import (
    BODY,
    OTHER,
    OTHER_FOLDER,
    HeaderName,
    HeaderSelect,
    MatchRow,
    MatchValue,
    RadioChoice,
    SearchFolder,
)
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import MailScreen
from test_flow import ready, rows, shown
from textual.widgets import Button, Select
from textual.widgets._select import SelectOverlay

SMALL = (80, 24)

FOLDERS = {
    "version": 2,
    "delimiter": ".",
    "prefix": "",
    "folders": [
        {"name": name, "subscribed": True}
        for name in ("INBOX", "INBOX.Lists", "Archive")
    ],
}


# ----------------------------------------------------------------------------
async def started(pilot, app) -> MailScreen:
    """Mail with its first listing read."""
    await ready(pilot, app)
    await settle(pilot, lambda: bool(rows(app)))

    return app.screen


# ----------------------------------------------------------------------------
def held(form) -> tuple:
    """What the form holds: any or all, and each row."""
    return (
        form.query_one("#match", RadioChoice).value,
        [
            (match.chosen()[1], match.text())
            for match in form.query(MatchRow).results(MatchRow)
        ],
    )


# ----------------------------------------------------------------------------
async def searched(pilot, scene, count: int) -> dict:
    """The ``count``th ``mail.search``'s parameters, once it is sent."""
    await settle(pilot, lambda: len(scene.params("mail.search")) == count)

    return scene.params("mail.search")[-1]


# ----------------------------------------------------------------------------
async def two_match_any(pilot, form) -> None:
    pick(form, "#match", "any")
    first, second = form.query(MatchRow).results(MatchRow)
    first.query_one(MatchValue).value = "github"
    second.query_one(HeaderSelect).value = "List-Id"
    second.query_one(MatchValue).value = "repo"
    await pilot.pause()


# ----------------------------------------------------------------------------
async def test_a_search_is_made_reopened_and_cleared(scene):
    """The whole path: a two-match "any" search lists what it finds; the
    form opens again on the same criteria; clearing lists the folder.
    Break: build the form afresh each time, or keep the filter on Clear,
    and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        await two_match_any(pilot, form)
        await pilot.press("ctrl+s")

        assert await searched(pilot, scene, 2) == {
            "folder": "INBOX.Lists",
            "filter": {
                "version": 1,
                "criteria": {
                    "match": "any",
                    "compare": "contains",
                    "terms": [
                        {"header": "From", "value": "github"},
                        {"header": "List-Id", "value": "repo"},
                    ],
                },
            },
        }

        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: not app.screen.busy)

        assert [row[2] for row in rows(app)] == ["GitHub", "Boss"]

        form = await open_find(pilot, app)

        assert held(form) == (
            "any",
            [("From", "github"), ("List-Id", "repo")],
        )

        await pilot.press("ctrl+l")

        assert await searched(pilot, scene, 3) == {"folder": "INBOX.Lists"}

        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: not app.screen.busy)

        assert len(rows(app)) == 2
        assert app.screen.check_action("search_again", ()) is False

        form = await open_find(pilot, app)

        assert held(form) == ("all", [("From", ""), ("Subject", "")])


# ----------------------------------------------------------------------------
async def test_a_refused_search_keeps_what_the_form_held(scene):
    """The refusal is said in the error popup, and Find opens on what was
    asked. Break: remember a search only once it is answered, and this
    goes red."""
    scene.flow(
        folders=FOLDERS,
        refuse="mail.search",
        refuse_from=2,
        refusal_message="no such header",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        await two_match_any(pilot, form)
        form.query_one("#find-folder", Select).value = "Archive"
        form.query_one("#find-limit", Select).value = 100
        await pilot.press("ctrl+s")
        await reach(pilot, app, ErrorScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        form = await open_find(pilot, app)

        assert held(form) == (
            "any",
            [("From", "github"), ("List-Id", "repo")],
        )
        assert form.query_one("#find-folder", Select).value == "Archive"
        assert form.query_one("#find-limit", Select).value == 100


# ----------------------------------------------------------------------------
async def test_escape_changes_nothing_and_gives_the_focus_back(scene):
    """Break: search on closing, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await started(pilot, app)
        had, before = app.focused, mail.searched
        await open_find(pilot, app)
        await pilot.press(*"boss", "escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.2)

        assert app.focused is had
        assert mail.searched == before

    assert len(scene.params("mail.search")) == 1


# ----------------------------------------------------------------------------
async def test_the_whole_form_by_keyboard(scene):
    """Typing starts in From's value; Tab goes on; Ctrl+N adds a row and
    goes to its header, Ctrl+Y removes the one with the focus; Enter in a
    field searches. Break: start on a button, or let Enter save a filter,
    and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        words = form.active_bindings["enter"].binding.description

        assert words == "Search"

        await pilot.press("ctrl+n")
        await settle(pilot, lambda: len(form.when.rows()) == 3)
        await settle(pilot, lambda: isinstance(app.focused, HeaderSelect))
        await pilot.press("ctrl+y")
        await settle(pilot, lambda: len(form.when.rows()) == 2)
        form.query(MatchValue).first().focus()
        await pilot.press(*"boss", "tab", "tab", "tab", *"lunch", "enter")
        asked = await searched(pilot, scene, 2)

    assert asked["filter"]["criteria"]["terms"] == [
        {"header": "From", "value": "boss"},
        {"header": "Subject", "value": "lunch"},
    ]
    assert asked["filter"]["criteria"]["match"] == "all"


# ----------------------------------------------------------------------------
async def test_a_value_with_no_header_is_asked_for_not_sent(scene):
    """A row with a value needs a header, or a header name that can be
    one; one with neither is left out. Break: send the row as it is, or
    hold up on the blank one, and this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        await pilot.press("ctrl+n")
        await settle(pilot, lambda: len(form.when.rows()) == 3)
        match = form.when.rows()[-1]
        match.query_one(MatchValue).value = "x"
        await pilot.pause()

        assert shown(app, "#find-hint") == "Needs a header on row 3."

        await pilot.press("ctrl+s")
        await pilot.pause(0.1)

        assert app.screen is form
        assert app.focused is match.query_one(HeaderSelect)

        match.query_one(HeaderSelect).value = OTHER
        await settle(pilot, lambda: isinstance(app.focused, HeaderName))
        await pilot.press(*"X-List", "enter")
        asked = await searched(pilot, scene, 2)

    assert asked["filter"]["criteria"]["terms"] == [
        {"header": "X-List", "value": "x"}
    ]


# ----------------------------------------------------------------------------
async def test_the_body_the_folder_and_how_many(scene):
    """The message's text, a folder not in the list, typed, and every
    match. Break: drop the null limit, which the API reads as all, and
    this goes red."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        match = form.when.rows()[0]
        match.query_one(HeaderSelect).value = BODY
        match.query_one(MatchValue).value = "invoice"
        form.query_one("#find-limit", Select).value = ALL
        folder = form.query_one("#find-folder")

        assert isinstance(folder, SearchFolder)
        assert folder.value == "INBOX.Lists"
        # The filter form's order: the server's own, then the user's.
        assert [words for _, words, _ in folder.entries] == [
            "INBOX",
            "─" * 52,
            "Archive",
            "INBOX.Lists",
            "Other folder...",
        ]

        folder.value = OTHER_FOLDER
        await settle(pilot, lambda: isinstance(app.focused, FindField))
        await pilot.press(*"Shared", "enter")

        assert await searched(pilot, scene, 2) == {
            "folder": "Shared",
            "filter": {
                "version": 1,
                "criteria": {
                    "match": "all",
                    "compare": "contains",
                    "body": ["invoice"],
                },
            },
            "limit": None,
        }

        await reach(pilot, app, MailScreen)
        form = await open_find(pilot, app)

        # Not one of the account's, so it is shown as it was typed.
        assert form.query_one("#find-folder", FindField).value == "Shared"
        assert form.query_one("#find-limit", Select).value == ALL


# ----------------------------------------------------------------------------
async def test_the_folder_goes_from_the_list_to_a_typed_name_and_back(scene):
    """As the filter form's does, being the same field (#584). Break: give
    the search form a field of its own again."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        form.query_one("#find-folder", Select).value = "Archive"
        await pilot.pause(0.1)
        form.query_one("#find-folder", Select).value = OTHER_FOLDER
        await settle(pilot, lambda: isinstance(app.focused, FindField))
        await pilot.press(*"Shared", "tab", "enter")
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))

        assert form.query_one("#find-folder", Select).value == "Archive"
        assert form.folder() == "Archive"

        await pilot.press("escape")
        form.query_one("#find-folder", Select).value = OTHER_FOLDER
        await settle(pilot, lambda: isinstance(app.focused, FindField))

        assert form.folder() == "Shared"
        assert app.screen is form


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [SMALL, (60, 20)])
async def test_many_rows_scroll_and_the_buttons_stay(scene, size):
    """Break: let the form grow past the screen, and the buttons go."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)

        for count in range(3, 13):
            await pilot.press("ctrl+n")
            await settle(
                pilot, lambda count=count: len(form.when.rows()) == count
            )

        await pilot.pause(0.2)
        screen = form.region

        for ident in ("close", "search", "clear"):
            button = form.query_one(f"#{ident}", Button)

            assert screen.contains_region(button.region), ident

        assert app.focused is form.when.rows()[-1].query_one(HeaderSelect)
        assert screen.contains_region(app.focused.region)


# ----------------------------------------------------------------------------
async def test_a_row_whose_fields_are_not_made_yet_is_not_read(scene):
    """A row is on the form a moment before its fields are, and with keys
    pressed fast the form is read in between. Break: count the row at
    once, and it fails on a field that is not there."""
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await started(pilot, app)
        form = await open_find(pilot, app)
        made = form.query_one("#matches").mount(FindRow(form.when.entries))
        form.changed()

        assert len(form.when.rows()) == 2

        await made

        assert len(form.when.rows()) == 3


# ----------------------------------------------------------------------------
async def test_the_buttons_search_and_clear_by_click(scene):
    scene.flow(folders=FOLDERS)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await open_find(pilot, app)
        await pilot.press(*"boss")
        await pilot.click("#search")

        assert "filter" in await searched(pilot, scene, 2)

        await reach(pilot, app, MailScreen)
        await opened(pilot, app)
        await open_find(pilot, app)
        await pilot.click("#clear")

        assert "filter" not in await searched(pilot, scene, 3)


# ----------------------------------------------------------------------------
async def test_a_search_asked_while_the_folders_are_read(scene):
    """Find works before the folders are in, its folder typed, and the
    search asked then is the one listed. Break: drop a search asked during
    a wait, or leave the first wait's ticker running, and this goes red."""
    scene.flow(folders=FOLDERS, hold="folder.list")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: scene.seen().get("held") == "folder.list")
        form = await open_find(pilot, app)

        assert isinstance(form, FindScreen)
        assert isinstance(form.query_one("#find-folder"), FindField)

        mail = app.mail_screen()
        ticker = mail.ticker
        await pilot.press(*"boss", "enter")
        await reach(pilot, app, MailScreen)
        scene.release()
        # Until the message highlighted shows: its read has a ticker of its
        # own, and is not ``busy`` (#753 - the reading pane's ticker).
        await settle(
            pilot,
            lambda: (
                mail.folders_read
                and bool(mail.message)
                and not mail.reading
                and not mail.busy
            ),
        )

        assert rows(app)

        # The folders' wait no longer ticks under the search's.
        assert ticker._task is None
        assert mail.ticker is None
        assert "filter" in mail.searched

    assert len(scene.params("mail.search")) == 1
