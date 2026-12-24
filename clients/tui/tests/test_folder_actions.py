"""Creating, renaming, and showing or hiding a folder from Mail's folder
tree (#526), against the stub, which works each plan out from the scene's
folders and shows a change in every later ``folder.list``.

``FOLLOW_AFTER`` is patched short, since Textual has no clock to fake."""

import copy

import pytest
from conftest import CAPABILITIES, FILTERS, reach, settle
from mailctl_tui import folders, screens
from mailctl_tui.account import AccountScreen
from mailctl_tui.fit import cut_middle
from mailctl_tui.folders import FolderChangeScreen, FolderNameScreen
from mailctl_tui.frame import CommandScreen, KeyMapScreen, menu_entries
from mailctl_tui.matches import ListSelect
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import FolderTree, MailScreen
from mailctl_tui.scroll import TextPane
from mailctl_tui.sections import FiltersScreen
from mailctl_tui.tips import LISTS
from test_delete import SMALL, idle, sent
from test_flow import shown
from test_follow import MESSAGES, listing
from test_menus import listed, screen_text
from textual.widgets import Button, Input, Static

NARROW = (60, 20)
SIZES = pytest.mark.parametrize("size", [SMALL, NARROW], ids=["80", "60"])

ALIAS = {
    "name": "Spam",
    "role": "junk",
    "reference": "https://docs.example.com/folders.html",
    "notice": True,
}


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def account(prefix: str | None = "") -> dict:
    """An inbox, Junk with its role and hidden, Lists holding Lists.GitHub,
    a folder holding the archive one, and Old, which only holds a folder."""
    start = prefix or ""

    return {
        "version": 2,
        "delimiter": ".",
        "prefix": prefix,
        "folders": [
            {
                "name": name if name == "INBOX" else start + name,
                "role": role,
                "subscribed": role != "junk",
            }
            for name, role in (
                ("INBOX", None),
                ("Junk", "junk"),
                ("Lists", None),
                ("Lists.GitHub", None),
                ("Old.Mail", None),
                ("Store", None),
                ("Store.Kept", "archive"),
            )
        ],
    }


# ----------------------------------------------------------------------------
def filing(folder: str = "Lists.GitHub") -> dict:
    """Two filters that put mail in ``folder``."""
    filters = copy.deepcopy(FILTERS)

    for item in filters["filters"]:
        item["steps"][0]["argument"] = folder

    return filters


# ----------------------------------------------------------------------------
def scenery(scene, open_folder: str = "INBOX", **changes) -> None:
    scene.flow(
        **{
            "folders": account(),
            "filters": filing(),
            "listing": {**listing(), "folder": open_folder},
            "messages": MESSAGES,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
def tree_of(app) -> FolderTree:
    return app.mail_screen().query_one("#tree", FolderTree)


# ----------------------------------------------------------------------------
async def on_folder(pilot, app, name: str) -> FolderTree:
    """Mail with nothing on its way, and the tree's cursor on ``name``."""
    await listed(pilot, app)
    await settle(pilot, lambda: bool(app.screen.message))
    await idle(pilot, app)
    tree = tree_of(app)
    tree.focus()
    tree.reveal(name)
    await settle(pilot, lambda: cursor(app) == name and app.focused is tree)
    await pilot.pause()

    return tree


# ----------------------------------------------------------------------------
def cursor(app) -> str:
    folder = tree_of(app).at_cursor()

    return folder.name if folder else ""


# ----------------------------------------------------------------------------
def note(app) -> str:
    return app.mail_screen().note_words


# ----------------------------------------------------------------------------
def says(app) -> str:
    return shown(app, "#subfolder-says")


# ----------------------------------------------------------------------------
def asked(app) -> str:
    """The question's words, whole."""
    return "\n".join(
        str(each.render()) for each in app.screen.query(Static).results()
    )


# ----------------------------------------------------------------------------
def fields(app) -> tuple[str, str]:
    """What the naming popup's two fields hold."""
    form = app.screen
    chosen = form.query_one("#subfolder-parent", ListSelect).value

    return (
        "" if chosen == folders.TOP else str(chosen),
        form.query_one("#subfolder-name", Input).value,
    )


# ----------------------------------------------------------------------------
async def name_it(pilot, app, key: str, name: str) -> None:
    """From the tree to the question, the name typed over any there."""
    await pilot.press(key)
    await reach(pilot, app, FolderNameScreen)
    await pilot.press("ctrl+u", *name, "enter")


# ----------------------------------------------------------------------------
async def answered(pilot, app, *keys: str) -> None:
    """The question answered with ``keys``, and Mail idle again."""
    await reach(pilot, app, FolderChangeScreen)
    await pilot.press(*keys)
    await reach(pilot, app, MailScreen)
    await idle(pilot, app)


# ############################################################################
# Naming
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_a_new_folder_is_named_under_the_one_the_cursor_is_on(
    scene, size
):
    """Check 1. Break: start "Put it under" on the top level, or the focus
    anywhere else."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Lists")
        await pilot.press("N")
        await reach(pilot, app, FolderNameScreen)

        assert app.screen.heading == "New folder"
        assert fields(app) == ("Lists", "")
        assert app.focused is app.screen.query_one("#subfolder-name")
        assert says(app) == "Give the folder a name."

        await pilot.press(*"New")

        assert says(app) == '"Lists.New" will be its full name.'


# ----------------------------------------------------------------------------
@SIZES
async def test_enter_never_creates_a_folder(scene, size):
    """Check 2. Break: carry the plan out on Enter, or open the naming
    popup empty again."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, "N", "New")
        await reach(pilot, app, FolderChangeScreen)

        assert scene.params("folder.create.plan") == [{"folder": "Lists.New"}]
        assert app.focused is app.screen.query_one("#close", Button)

        await pilot.press("enter")
        await reach(pilot, app, FolderNameScreen)

        assert fields(app) == ("Lists", "New")

        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)
        await pilot.press("escape")
        await idle(pilot, app)

        assert sent(scene, "folder.create.execute") == 0


# ----------------------------------------------------------------------------
@SIZES
async def test_y_creates_the_folder_and_the_cursor_goes_to_it(scene, size):
    """Check 3. Break: leave the cursor where it was, or list the new
    folder's messages."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, "N", "New")
        await reach(pilot, app, FolderChangeScreen)

        assert 'Create "Lists.New"? It will show in webmail too.' in asked(app)

        await answered(pilot, app, "y")

        assert sent(scene, "folder.create.execute") == 1
        assert cursor(app) == "Lists.New"
        assert "Lists" in tree_of(app).open
        assert note(app) == 'Created "Lists.New".'
        assert app.screen.listing["folder"] == "INBOX"
        assert sent(scene, "mail.search") == 1


# ----------------------------------------------------------------------------
async def test_the_inbox_and_the_servers_folders_start_at_the_top_level(
    scene,
):
    """Check 4, with the folders kept inside the inbox. Break: offer the
    inbox as a place, or leave the prefix off the name."""
    scenery(scene, folders=account("INBOX."))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        for name in ("INBOX", "INBOX.Junk"):
            await on_folder(pilot, app, name)
            await pilot.press("N")
            await reach(pilot, app, FolderNameScreen)
            entries = app.screen.query_one("#subfolder-parent").entries

            assert fields(app)[0] == ""
            assert entries[0][1] == "Top level"
            assert "INBOX" not in [key for key, _, _ in entries]

            await pilot.press(*"Work")

            assert says(app) == '"INBOX.Work" will be its full name.'

            await pilot.press("escape")
            await reach(pilot, app, MailScreen)


# ----------------------------------------------------------------------------
async def test_with_no_prefix_given_the_question_shows_the_full_name(scene):
    """Rule 7: nothing was shown to differ from, so the question does not
    say it differs. Break: compare the plan's name with the one typed."""
    plan = {"folder": {"folder": "INBOX.Work"}}
    scenery(scene, folders=account(None), folder_plan=plan)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "INBOX")
        await pilot.press("N")
        await reach(pilot, app, FolderNameScreen)
        await pilot.press(*"Work")

        assert says(app) == "The next step shows its full name."

        await pilot.press("enter")
        await reach(pilot, app, FolderChangeScreen)

        assert 'Create "INBOX.Work"?' in asked(app)
        assert "you asked for" not in asked(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("a/b", "can't contain"),
        ("a.b", "can't contain"),
        (
            "github",
            '"Lists.GitHub" is already there. A name that differs only in '
            "capitals can't be used.",
        ),
        ("GitHub", '"Lists.GitHub" is already there. Choose another name.'),
        ("", "Give the folder a name."),
    ],
)
async def test_a_name_that_cannot_be_used_sends_nothing(scene, name, why):
    """Checks 5 and 6. Break: let the popup close with one."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, "N", name)

        assert isinstance(app.screen, FolderNameScreen)
        assert why in says(app)
        assert app.screen.query_one("#subfolder-says").has_class("-warning")
        assert sent(scene, "folder.create.plan") == 0


# ----------------------------------------------------------------------------
async def test_a_rename_starts_from_the_name_it_has(scene):
    """The popup for a rename: its first line, both fields, and the names
    it takes and refuses. Break: refuse the folder's own name in other
    capitals, or start its name empty."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await pilot.press("e")
        await reach(pilot, app, FolderNameScreen)
        field = app.screen.query_one("#subfolder-name", Input)

        assert app.screen.heading == "Rename folder"
        assert shown(app, "#folder-renaming") == 'Renaming "Lists.GitHub".'
        assert fields(app) == ("Lists", "GitHub")
        assert field.cursor_position == len("GitHub")
        assert says(app) == '"Lists.GitHub" is its name now.'

        await pilot.press("enter")

        assert isinstance(app.screen, FolderNameScreen)

        await pilot.press("ctrl+u", *"github")

        assert says(app) == '"Lists.github" will be its full name.'


# ----------------------------------------------------------------------------
async def test_a_rename_can_move_the_folder_but_not_into_itself(scene):
    """Check 12. Break: leave the folder, or one inside it, in the list."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        await pilot.press("e")
        await reach(pilot, app, FolderNameScreen)
        entries = app.screen.query_one("#subfolder-parent").entries

        assert not [key for key, _, _ in entries if key.startswith("Lists")]

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await on_folder(pilot, app, "Lists.GitHub")
        await pilot.press("e")
        await reach(pilot, app, FolderNameScreen)
        # The list, opened, its first entry chosen.
        await pilot.press("shift+tab", "enter", "home", "enter")
        await settle(pilot, lambda: fields(app)[0] == "")
        await pilot.press("enter")
        await reach(pilot, app, FolderChangeScreen)

        assert scene.params("folder.rename.plan") == [
            {"old": "Lists.GitHub", "new": "GitHub"}
        ]


# ############################################################################
# The question
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["N", "e"])
@pytest.mark.parametrize("notice", [True, False])
async def test_a_name_the_server_gives_a_folder_is_said_once(
    scene, key, notice
):
    """Check 7. Break: say it whatever ``notice`` is."""
    scenery(scene, folder_plan={"alias": {**ALIAS, "notice": notice}})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, key, "Spam")
        await reach(pilot, app, FolderChangeScreen)
        label = str(app.screen.query_one("#carry_out", Button).label)

        assert ("gives its junk folder" in asked(app)) is notice
        assert (ALIAS["reference"] in asked(app)) is notice
        assert ("anyway" in label) is notice


# ----------------------------------------------------------------------------
async def test_the_question_says_what_else_the_plan_makes(scene):
    """Rule 12 and ``missing_parents``. Break: leave either out."""
    scenery(
        scene,
        folder_plan={
            "folder": {"folder": "INBOX.Lists.New"},
            "missing_parents": ["INBOX.Lists"],
        },
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, "N", "New")
        await reach(pilot, app, FolderChangeScreen)

        assert (
            'The mail server uses that name; you asked for "Lists.New".'
        ) in asked(app)
        assert (
            'This also makes "INBOX.Lists", which is not a folder of its '
            "own yet."
        ) in asked(app)


# ----------------------------------------------------------------------------
@SIZES
async def test_a_rename_names_every_filter_and_follows(scene, size):
    """Checks 8 and 9: the folder renamed is the one open. Break: leave
    the listing under the old name."""
    scenery(scene, "Lists.GitHub")
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await name_it(pilot, app, "e", "Code")
        await reach(pilot, app, FolderChangeScreen)

        assert (
            'Rename "Lists.GitHub" to "Lists.Code"? Its mail stays in it.'
        ) in asked(app)
        assert (
            "2 filters put mail in this folder and will use its new name:\n"
            "  all-lists\n  announce"
        ) in asked(app)
        assert "A backup of all the filters is kept first." in asked(app)

        await answered(pilot, app, "y")
        await settle(pilot, lambda: sent(scene, "mail.search") == 2)
        await idle(pilot, app)

        assert cursor(app) == "Lists.Code"
        assert "Lists.GitHub" not in tree_of(app).folders
        assert note(app) == "Renamed; 2 filters changed. A backup was kept."
        assert app.screen.listing["folder"] == "Lists.Code"
        assert len(app.screen.listing["messages"]) == 4
        assert scene.params("mail.search")[-1]["folder"] == "Lists.Code"

        # Filters is read again when it is next shown.
        reads = sent(scene, "filter.list")
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: sent(scene, "filter.list") == reads + 1)


# ----------------------------------------------------------------------------
async def test_a_renamed_folder_stays_open_here_and_next_time(scene):
    """Check 10. Break: leave the folders open under their old names."""
    scenery(scene, filters=FILTERS)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await on_folder(pilot, app, "Lists")

        assert "Lists" in tree_of(app).open

        await name_it(pilot, app, "e", "Groups")
        await reach(pilot, app, FolderChangeScreen)

        assert (
            "Its mail stays in it, and the folder inside it moves with it."
        ) in asked(app)
        assert "No filter in use puts mail in these folders." in asked(app)

        await answered(pilot, app, "y")

        assert note(app) == 'Renamed to "Groups".'
        assert "Groups" in tree_of(app).open
        assert "Groups.GitHub" in tree_of(app).rows()

    after = account()

    for item in after["folders"]:
        item["name"] = item["name"].replace("Lists", "Groups")

    scenery(scene, folders=after)
    again = scene.app()

    async with again.run_test(size=SMALL) as pilot:
        await listed(pilot, again)

        assert "Groups.GitHub" in tree_of(again).rows()


# ----------------------------------------------------------------------------
@SIZES
async def test_a_long_question_scrolls_over_its_buttons(scene, size):
    """Check 11. Break: let the paragraphs take the height they want, or
    say that they scroll where they do not."""
    many = [{"filter": f"filter-{n:02}"} for n in range(1, 13)]
    scenery(scene, folder_plan={"filters": many, "alias": ALIAS})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await name_it(pilot, app, "e", "Spam")
        await reach(pilot, app, FolderChangeScreen)
        pane = app.screen.query_one(TextPane)
        close = app.screen.query_one("#close", Button)
        await settle(
            pilot, lambda: "Up and Down scroll." in shown(app, "#folder-last")
        )
        await pilot.pause()

        assert close.region.bottom < size[1]
        assert "Close  Esc" in screen_text(app)
        assert "Press y to rename it" in screen_text(app)
        assert "filter-12" not in screen_text(app)

        await pilot.press(*["down"] * 20)
        await settle(pilot, lambda: pane.scroll_offset.y == pane.max_scroll_y)
        await pilot.pause()

        assert "filter-12" in screen_text(app)
        assert app.focused is close

        await pilot.press("up")
        await settle(pilot, lambda: pane.scroll_offset.y < pane.max_scroll_y)


# ----------------------------------------------------------------------------
async def test_a_short_question_does_not_say_it_scrolls(scene):
    """Break: say so always."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await name_it(pilot, app, "e", "Code")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.pause(0.2)

        assert shown(app, "#folder-last") == (
            "Press y to rename it, or Close to change the name."
        )


# ----------------------------------------------------------------------------
async def test_a_refused_plan_goes_back_to_the_name(scene):
    """Rule 16, for a refusal and for a folder there since. Break: end at
    the error."""
    scenery(
        scene,
        refuse="folder.create.plan",
        refuse_until=1,
        refusal_message="that name is not allowed",
        folder_plan={"changes": False},
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, "N", "New")

        for words in (
            "that name is not allowed",
            '"Lists.New" is already there. Choose another name.',
        ):
            await reach(pilot, app, ErrorScreen)

            assert app.screen.heading == "New folder"
            assert words in asked(app)

            await pilot.press("escape")
            await reach(pilot, app, FolderNameScreen)

            assert fields(app) == ("Lists", "New")

            await pilot.press("enter")


# ############################################################################
# What cannot be done, and what went wrong
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize(
    ("key", "folder", "why"),
    [
        ("e", "INBOX", "the inbox can't be renamed."),
        ("e", "Junk", "it is used as the junk folder."),
        ("e", "Store", "it holds the archive folder."),
        ("e", "Old", "it holds folders, not mail."),
        ("w", "INBOX", "the inbox always shows there."),
        ("w", "Old", "it holds folders, not mail."),
    ],
)
async def test_a_folder_it_cannot_be_done_to_says_why(
    scene, size, key, folder, why
):
    """Checks 13 and 15. Break: allow it, or work it out only once."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        # Allowed on this one, so it is worked out as the cursor moves.
        await on_folder(pilot, app, "Lists.GitHub")

        assert app.active_bindings[key].enabled

        await on_folder(pilot, app, folder)
        before = scene.seen()["methods"]

        assert not app.active_bindings[key].enabled

        await pilot.press(key)
        await pilot.pause(0.1)

        assert isinstance(app.screen, MailScreen)
        assert note(app).endswith(why)
        assert len(note(app)) <= folders.NOTE_WIDTH
        assert note(app) in screen_text(app)
        assert scene.seen()["methods"] == before


# ----------------------------------------------------------------------------
async def test_the_menu_acts_on_the_trees_folder_from_the_list(scene):
    """Rule 1, and why not with the tree hidden. Break: bind the keys on
    the screen, or allow it with the tree hidden."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Junk")
        await pilot.press("tab")
        await settle(pilot, lambda: app.focused is not tree_of(app))

        assert "N" not in app.active_bindings
        assert "w" not in app.active_bindings

        await app.screen.run_action("toggle_webmail")
        await settle(pilot, lambda: note(app) == '"Junk" is shown in webmail.')
        await idle(pilot, app)

        assert cursor(app) == "Junk"

        await pilot.press("t")
        await pilot.pause()

        assert app.screen.why("new_folder") == (
            "the tree is hidden; t shows it."
        )
        assert app.screen.check_action("new_folder", ()) is None


# ----------------------------------------------------------------------------
async def test_a_refused_rename_is_said_and_the_folders_read_again(scene):
    """Check 18. Break: leave the folders as they were read."""
    scenery(
        scene,
        refuse="folder.rename.execute",
        refusal_message="the filter set changed on the server",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        reads = sent(scene, "folder.list")
        await name_it(pilot, app, "e", "Code")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)

        assert "the filter set changed on the server" in asked(app)

        await settle(pilot, lambda: sent(scene, "folder.list") == reads + 1)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await idle(pilot, app)

        assert cursor(app) == "Lists.GitHub"
        assert app.screen.listing["folder"] == "INBOX"


# ----------------------------------------------------------------------------
async def test_a_rename_that_did_not_fully_land_says_what_is_wrong(scene):
    """Rule 21. Break: call it renamed and no more."""
    checks = [
        {"label": "'Lists.Code' exists", "ok": True, "detail": ""},
        {
            "label": "'Lists.Code' is subscribed, as 'Lists.GitHub' was",
            "ok": False,
            "detail": "webmail will not show it",
        },
    ]
    scenery(scene, folder_result={"ok": False, "checks": checks})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await name_it(pilot, app, "e", "Code")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await reach(pilot, app, ErrorScreen)

        assert (
            "This should be true but is not: 'Lists.Code' is subscribed, as "
            "'Lists.GitHub' was (webmail will not show it)"
        ) in asked(app)
        assert "exists" not in asked(app)

        await settle(pilot, lambda: cursor(app) == "Lists.Code")
        await settle(
            pilot,
            lambda: note(app) == "Renamed; check the folder and your filters.",
        )


# ----------------------------------------------------------------------------
async def test_a_folder_created_but_not_shown_says_so(scene):
    """Break: say only that it was created."""
    scenery(
        scene,
        folder_result={"subscribed": False, "subscribe_error": "no"},
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        await name_it(pilot, app, "N", "New")
        await answered(pilot, app, "y")

        assert note(app) == (
            "Created, but not shown in webmail. w tries that again."
        )
        assert "~New" in screen_text(app)


# ----------------------------------------------------------------------------
async def test_a_rename_stopped_too_late_is_still_followed(scene):
    """Break: leave the folders unread once the stopped rename answers."""
    scenery(
        scene,
        "Lists.GitHub",
        hold="folder.rename.execute",
        cancel_answer="result",
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists.GitHub")
        await name_it(pilot, app, "e", "Code")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await settle(pilot, lambda: "held" in scene.seen())
        await reach(pilot, app, MailScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: cursor(app) == "Lists.Code")
        await idle(pilot, app)

        assert app.screen.listing["folder"] == "Lists.Code"
        assert note(app) == ("It had already started writing, so it finished.")


# ############################################################################
# Shown or hidden in webmail
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("colour", [True, False], ids=["", "no colour"])
async def test_w_shows_a_folder_and_hides_it_again(
    scene, size, colour, monkeypatch
):
    """Check 14. Break: ask first, or draw no mark."""
    if not colour:
        monkeypatch.setenv("NO_COLOR", "1")

    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Junk")

        assert " ~Junk" in screen_text(app)
        assert shown(app, "#place") == "Junk  (hidden in webmail)"

        await pilot.press("w")
        await settle(
            pilot,
            lambda: note(app) == "Shown in webmail. w hides it again.",
        )
        await idle(pilot, app)
        await pilot.pause()

        assert scene.seen()["methods"][-3:] == [
            "folder.subscribe.plan",
            "folder.subscribe.execute",
            "folder.list",
        ]
        assert "~" not in screen_text(app)
        assert shown(app, "#place") == "Junk"
        assert app.screen.webmail_shown

        await pilot.press("w")
        await settle(
            pilot,
            lambda: (
                note(app)
                == "Hidden in webmail; mail still arrives. w shows it again."
            ),
        )
        await idle(pilot, app)
        await pilot.pause()

        assert " ~Junk" in screen_text(app)
        assert cursor(app) == "Junk"
        assert sent(scene, "mail.search") == 1


# ----------------------------------------------------------------------------
async def test_a_folder_changed_elsewhere_is_said_and_read_again(scene):
    """Rule 17. Break: carry out a plan that changes nothing, which the
    API refuses."""
    scenery(scene, folder_plan={"changes": False})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Lists")
        reads = sent(scene, "folder.list")
        await pilot.press("w")
        await settle(
            pilot,
            lambda: note(app) == "It was already hidden in webmail.",
        )

        assert sent(scene, "folder.list") == reads + 1
        assert sent(scene, "folder.unsubscribe.execute") == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("visible", [True, False])
async def test_webmail_is_named_only_where_a_folder_can_be_hidden(
    scene, visible
):
    """Check 16. Break: offer ``w``, or draw the mark, whatever the
    provider declares."""
    scenery(scene, capabilities={**CAPABILITIES, "folder_visibility": visible})
    app = scene.app()

    async with app.run_test(size=(80, 60)) as pilot:
        await on_folder(pilot, app, "Junk")

        assert ("~Junk" in screen_text(app)) is visible
        assert ("hidden" in shown(app, "#place")) is visible

        entries = [
            entry.command.description
            for entry in menu_entries(app, app.screen, "Folder")
        ]

        assert ("Shown in webmail" in entries) is visible
        assert "New folder..." in entries

        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)

        assert (
            any(
                "Shown in webmail" in str(each.render())
                for each in app.screen.query(Static).results()
            )
            is visible
        )

        await pilot.press("escape")
        await pilot.press("ctrl+p")
        await reach(pilot, app, CommandScreen)
        await pilot.press(*"webmail")
        await pilot.pause(0.3)

        assert ("Shown in webmail" in screen_text(app)) is visible


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("folder", "method", "heading"),
    [
        ("Junk", "folder.subscribe", "Show in webmail"),
        ("Lists", "folder.unsubscribe", "Hide in webmail"),
    ],
)
async def test_a_refused_w_is_headed_by_what_it_would_do(
    scene, folder, method, heading
):
    """Break: head it with the menu's checkbox, "Shown in webmail"."""
    scenery(scene, refuse=f"{method}.execute", refusal_message="no")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, folder)
        await pilot.press("w")
        await reach(pilot, app, ErrorScreen)

        assert app.screen.heading == heading


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name", ["GitHub", "a-folder-with-a-name-far-too-long-for-one-line"]
)
async def test_the_status_line_cuts_the_name_and_not_the_notes(scene, name):
    """At 60 columns, for the open folder, hidden in webmail. Break: leave
    the line to cut its end, or give a wait no room."""
    folder = f"Lists.{name}"
    notes = "  (open, hidden in webmail)"
    document = account()

    for item in document["folders"]:
        if item["name"] == "Lists.GitHub":
            item |= {"name": folder, "subscribed": False}

    scenery(scene, folder, folders=document)
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await on_folder(pilot, app, folder)
        steady = shown(app, "#place")

        assert steady.endswith(notes)
        assert steady.startswith("Lists.")
        assert (folder in steady) is (name == "GitHub")
        assert steady in screen_text(app)

        waiting = "Reading the folders ... 3s"
        app.screen.put_status(waiting, app.screen.WAITING)
        await pilot.pause()

        assert shown(app, "#place").endswith(notes)
        assert shown(app, "#place") in screen_text(app)
        assert waiting[:20] in screen_text(app)

        app.screen.put_status("", app.screen.STEADY)
        await pilot.pause()

        assert shown(app, "#place") == steady


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("missing", "words"),
    [
        (["A"], 'makes "A", which is not a folder'),
        (["A", "A.B"], 'makes "A" and "A.B", which are not folders'),
        (["A", "A.B", "A.B.C"], 'makes "A", "A.B" and "A.B.C", which are not'),
    ],
)
def test_missing_parents_are_listed_as_a_sentence(missing, words):
    """Break: put "and" between each."""
    plan = {"folder": {"folder": "A.B.C.D"}, "missing_parents": missing}
    screen = folders.creation(plan, "", False)

    assert words in "\n".join(text for _id, text in screen.lines)


# ############################################################################
# The Folders section, gone
# ############################################################################


# ----------------------------------------------------------------------------
async def test_account_is_3_and_4_is_no_key(scene):
    """Check 19, but for ``4``, which no release had. Break: bind ``4``, or
    name a Folders section."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await listed(pilot, app)

        for key, screen in (
            ("1", MailScreen),
            ("2", FiltersScreen),
            ("3", AccountScreen),
        ):
            await pilot.press(key)
            await reach(pilot, app, screen)
            assert "4" not in app.active_bindings

            await pilot.press("4")

            assert app.screen.note_words == ""
            assert isinstance(app.screen, screen)

        entries = [
            entry.command.description
            for entry in menu_entries(app, app.screen, "Go")
        ]

        assert "Go to Account" in entries
        assert not [words for words in entries if "Folders" in words]
        assert not [
            tip
            for tips in LISTS.values()
            for tip in tips
            if "Folders" in tip.text()
        ]


# ############################################################################
# Fitting
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("width", [2, 9, 10, 48])
def test_a_long_name_keeps_both_its_ends(width):
    """Break: cut the end."""
    name = "INBOX.Lists.日本語." + "Projects" * 8
    cut = cut_middle(name, width)
    before, after = cut.split("…")

    assert name.startswith(before) and name.endswith(after)
    assert width - 2 <= folders.Text(cut).cell_len <= width
    assert cut_middle("Lists", 5) == "Lists"


# ----------------------------------------------------------------------------
def test_every_result_fits_the_tip_row():
    """Break: leave a name whole."""
    name = "INBOX." + "Projects." * 9
    words = [
        folders.created_words(name, {}, True),
        folders.created_words(name, {"subscribe_error": "no"}, True),
        folders.renamed_words({"new": name}),
        folders.renamed_words({"filters": [{"filter": "a"}]}),
        *(
            folders.webmail_words(name, shown, in_tree)
            for shown in (True, False)
            for in_tree in (True, False)
        ),
        screens.CHECK_RENAMED,
    ]

    assert [each for each in words if len(each) > folders.NOTE_WIDTH] == []
