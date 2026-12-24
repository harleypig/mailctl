"""A folder that holds only other folders, so no mail can go there until
it is created (#711), against the stub. The checks are the design's, by
number. In the scenes ``Finances`` is one, and ``Finances.Amazon`` in it
is an ordinary folder."""

import pytest
from conftest import CAPABILITIES, PLAN, name_it, reach, settle
from mailctl_tui import render, screens
from mailctl_tui.apply import ApplyScreen
from mailctl_tui.find import FindScreen
from mailctl_tui.folders import (
    FolderChangeScreen,
    FolderNameScreen,
)
from mailctl_tui.matches import ONLY_FOLDERS, FolderSelect
from mailctl_tui.remove import (
    MoveFolder,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScopeScreen,
    MoveScreen,
)
from mailctl_tui.screens import AddScreen, FormField, PlanScreen
from mailctl_tui.subfolder import SubfolderScreen, parents
from mailctl_tui.tree import NARROWEST, folders_of
from test_delete import SMALL, at_rest, idle, sent, start, uids
from test_delete_all import NARROW, held, words
from test_flow import error_popup
from test_folder_actions import (
    asked,
    cursor,
    fields,
    note,
    on_folder,
    says,
    tree_of,
)
from test_folder_choice import chooser, filled
from test_follow import MESSAGES, listing, message
from test_form import open_scratch
from test_save_apply import apply_plan, planned
from test_tree import tree_rows
from textual.widgets import Button, Input, Static
from textual.widgets._select import SelectOverlay

SIZES = pytest.mark.parametrize(
    "size", [SMALL, NARROW], ids=["80x24", "60x20"]
)

QUESTION = (
    '"Finances" holds only folders, so mail can\'t go there.\n'
    "Create it? The folders inside it stay as they are."
)
HOLDS = "Finances holds folders, not mail."
MADE = "The folder was created. Nothing was moved."
NOT_MADE = "Couldn't create the folder. Nothing was moved."


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def quick(monkeypatch) -> None:
    monkeypatch.setattr(screens, "FOLLOW_AFTER", 0.05)


# ----------------------------------------------------------------------------
def account(*more: str, mark: bool | None = True, inside: bool = True) -> dict:
    """The folders, ``more`` ordinary ones among them; ``mark`` None leaves
    ``parent_only`` out of what is sent, as an older API does."""
    names = ["INBOX", "INBOX.Lists", "Old", *more]
    names += ["Finances.Amazon"] if inside else []

    return {
        "version": 2,
        "delimiter": ".",
        "prefix": "",
        "folders": [
            *({"name": name, "subscribed": True} for name in names),
            {"name": "Finances", "subscribed": False, "parent_only": mark},
        ],
    }


# ----------------------------------------------------------------------------
def scenery(scene, **changes) -> None:
    scene.flow(
        **{
            "folders": account(),
            "listing": listing(),
            "messages": MESSAGES,
            **changes,
        }
    )


# ----------------------------------------------------------------------------
async def to_finances(pilot, app, key: str) -> FolderChangeScreen:
    """``key``, then Finances from the list, then the question."""
    await start(pilot, app)
    await at_rest(pilot, app)
    await pilot.press(key)
    await reach(pilot, app, MoveScreen if key == "m" else MoveListedToScreen)
    await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
    await pilot.press(*"fin", "enter")
    await reach(pilot, app, FolderChangeScreen)
    await pilot.pause()

    return app.screen


# ----------------------------------------------------------------------------
async def ordinary(pilot, app) -> None:
    """The folders read again: Finances takes mail now."""
    await settle(pilot, lambda: tree_of(app).folders["Finances"].listed)
    await idle(pilot, app)


# ----------------------------------------------------------------------------
def moves(scene) -> tuple[int, int, int]:
    """How many creates, moves planned, and moves made were sent."""
    return (
        sent(scene, "folder.create.execute"),
        sent(scene, "mail.move.plan"),
        sent(scene, "mail.move.execute"),
    )


# ############################################################################
# The folder tree
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_the_tree_marks_it_with_a_slash(scene, size, monkeypatch):
    """1. With colours off, as characters alone. Break: draw no slash, or
    give one to every folder with folders in it."""
    monkeypatch.setenv("NO_COLOR", "1")
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "Finances.Amazon")
        await settle(pilot, lambda: "-Finances/" in tree_rows(app))

        assert "  Amazon" in tree_rows(app)
        assert " Old" in tree_rows(app)


# ----------------------------------------------------------------------------
async def test_a_name_too_long_still_ends_in_the_slash(scene):
    """1. Break: cut the name and its slash together."""
    document = account()
    document["folders"][-1]["name"] = "Correspondence"
    scenery(scene, folders=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Correspondence")
        app.mail_screen().set_width(NARROWEST)
        await settle(pilot, lambda: tree_of(app).room() == NARROWEST)

        assert " Cor…/" in tree_rows(app)


# ----------------------------------------------------------------------------
async def test_a_parent_not_listed_at_all_has_the_slash_too(scene):
    """1. Break: mark only what ``parent_only`` says."""
    document = account()
    del document["folders"][-1]
    scenery(scene, folders=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Finances")

        assert "+Finances/" in tree_rows(app)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("how", ["enter", "click"])
async def test_it_opens_and_closes_and_sends_nothing(scene, size, how):
    """2. Break: search the folder, as an ordinary one is."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        tree = await on_folder(pilot, app, "Finances")
        await at_rest(pilot, app)
        before = uids(app), scene.seen()["methods"]

        if how == "click":
            row = tree.rows().index("Finances")
            await pilot.click(tree, offset=(3, row))

        else:
            await pilot.press("enter")

        await settle(pilot, lambda: "Finances" in tree.open)
        await settle(pilot, lambda: note(app) == HOLDS)

        if how == "enter":
            await pilot.press("enter")
            await settle(pilot, lambda: "Finances" not in tree.open)

        assert (uids(app), scene.seen()["methods"]) == before


# ----------------------------------------------------------------------------
async def test_with_no_folders_inside_only_the_words_show(scene):
    """3. Break: open it all the same."""
    scenery(scene, folders=account(inside=False))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        tree = await on_folder(pilot, app, "Finances")
        methods = scene.seen()["methods"]
        await pilot.press("enter")
        await settle(pilot, lambda: note(app) == HOLDS)

        assert " Finances/" in tree_rows(app)
        assert "Finances" not in tree.open
        assert scene.seen()["methods"] == methods


# ----------------------------------------------------------------------------
async def test_it_cannot_be_renamed_or_hidden(scene):
    """The design's section 1, and no ``~`` for a folder that is not
    hidden, only never made. Break: call it hidden, or let ``w`` ask to
    show it."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Finances")

        for action in ("rename_folder", "toggle_webmail"):
            assert app.screen.folder_refusal(action) == (
                "it holds folders, not mail."
            )

        assert app.screen.folder_refusal("new_folder") is None
        assert not any("~" in row for row in tree_rows(app))


# ############################################################################
# The lists of folders
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("key", ["m", "M"])
async def test_the_move_lists_say_so_beside_it(scene, size, key):
    """4. The note is drawn, an ordinary long name has the row to itself,
    and typing finds the name but never the note. Break: give every row the
    note's room, or search the note."""
    long = "Customers." + "Northern-Region." * 4 + "Mail"
    scenery(scene, folders=account(long))
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await start(pilot, app)
        await at_rest(pilot, app)
        await pilot.press(key)
        await reach(
            pilot, app, MoveScreen if key == "m" else MoveListedToScreen
        )
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        select = app.screen.query_one(MoveFolder)
        overlay = select.query_one(SelectOverlay)
        rows = {
            entry[0]: overlay.get_option_at_index(index).prompt
            for index, entry in enumerate(select.entries)
        }

        assert rows["Finances"].plain.split("  ")[0] == "Finances"
        assert rows["Finances"].plain.endswith(f" {ONLY_FOLDERS}")
        assert rows["Finances"].cell_len < MoveFolder.NAME_WIDTH
        assert rows[long].cell_len == MoveFolder.NAME_WIDTH - 1
        assert ONLY_FOLDERS in words(app)

        await pilot.press(*"fin")

        assert select.entries[overlay.highlighted][0] == "Finances"

        await pilot.press(*["backspace"] * 3, *"only")

        assert overlay.missed


# ----------------------------------------------------------------------------
async def test_find_leaves_it_out(scene):
    """5. Break: give Find every folder listed."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await pilot.press("slash")
        await reach(pilot, app, FindScreen)
        names = [
            key for key, _, _ in app.screen.query_one("#find-folder").entries
        ]

        assert "Finances" not in names
        assert "Finances.Amazon" in names


# ----------------------------------------------------------------------------
def test_put_it_under_has_it_once():
    """Section 2: offered as before, no note. Break: add it again as one
    the server does not list."""
    groups = parents(account())

    assert [*groups[0], *groups[1]].count("Finances") == 1
    assert not folders_of(account())[0]["Finances"].listed


# ############################################################################
# Moving mail to it
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
async def test_m_asks_before_it_creates(scene, size):
    """6. The words, whole and on screen, and Close with the focus. Break:
    create it at once, or start on the button that does."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        popup = await to_finances(pilot, app, "m")

        assert popup.heading == "Move to folder"
        assert QUESTION in asked(app)
        assert (
            "Press y to create it and move, or Close to move nothing."
            in asked(app)
        )
        assert [str(each.label) for each in popup.query(Button)] == [
            "Close  Esc",
            "Create it and move  y",
        ]
        assert app.focused is popup.query_one("#close", Button)
        assert "Close to move nothing." in words(app)
        assert "Create it and move y" in words(app)
        assert scene.params("folder.create.plan") == [{"folder": "Finances"}]
        assert moves(scene) == (0, 1, 0)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("key", ["m", "M"])
async def test_each_line_of_the_question_is_on_a_row_of_its_own(
    scene, size, key
):
    """Section 4: the popup as drawn wraps none of its words. Break: word
    one longer, as "can't go there yet."."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        popup = await to_finances(pilot, app, key)
        lines = popup.query("TextPane > Static, #folder-last").results(Static)

        assert [each.size.height for each in lines] == [2, 1]


# ----------------------------------------------------------------------------
async def test_the_question_says_what_else_it_makes(scene):
    """Section 3: New folder's paragraphs, above the last line. Break:
    leave either out."""
    alias = {
        "name": "Spam",
        "role": "junk",
        "reference": "https://docs.example.com/folders.html",
        "notice": True,
    }
    scenery(scene, folder_plan={"missing_parents": ["Money"], "alias": alias})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_finances(pilot, app, "m")
        said = asked(app)
        order = [
            said.index(words)
            for words in (
                "Create it?",
                'This also makes "Money"',
                alias["reference"],
                "Press y",
            )
        ]

        assert order == sorted(order)


# ----------------------------------------------------------------------------
async def test_y_creates_it_and_moves_the_message(scene):
    """7. Break: ask again, move first, or leave the tree as it was."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_finances(pilot, app, "m")
        await pilot.press("y")
        await settle(pilot, lambda: sent(scene, "mail.move.execute") == 1)
        await ordinary(pilot, app)
        await settle(pilot, lambda: note(app) == "Moved to Finances.")

        assert moves(scene) == (1, 2, 1)
        methods = scene.seen()["methods"]
        assert methods.index("folder.create.execute") < methods.index(
            "mail.move.execute"
        )
        assert 41 not in uids(app)
        assert "+Finances" in tree_rows(app)


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("key", ["m", "M"])
async def test_a_folder_webmail_does_not_show_is_said(scene, size, key):
    """Created and moved to, but not shown in webmail. Break: say only
    where the mail went."""
    scenery(
        scene, folder_result={"subscribed": False, "subscribe_error": "no"}
    )
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await to_finances(pilot, app, key)
        await pilot.press("y")

        if key == "M":
            await reach(pilot, app, MoveListedScreen)
            await pilot.press("y")

        said = {
            "m": "Moved to Finances. Webmail doesn't show the folder.",
            "M": "Moved 4 messages to Finances. Webmail doesn't show it.",
        }[key]
        await ordinary(pilot, app)
        await settle(pilot, lambda: note(app) == said)

        assert moves(scene) == (1, 2, 1)
        assert said in words(app)


# ----------------------------------------------------------------------------
async def test_webmail_is_said_instead_of_how_many_are_left(scene):
    """The tip row does not hold both. Break: say both, which leaves the
    folder's name no room."""
    scenery(
        scene,
        listing=held(45),
        page=20,
        messages={},
        message=message(45),
        folder_result={"subscribed": False, "subscribe_error": "no"},
    )
    app = scene.app()

    async with app.run_test(size=NARROW) as pilot:
        await settle(pilot, lambda: tree_of(app) and len(uids(app)) == 20)
        await at_rest(pilot, app)
        await pilot.press("M")
        await reach(pilot, app, MoveListedToScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press(*"fin", "enter")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await reach(pilot, app, MoveScopeScreen)
        await pilot.press("y")
        await settle(
            pilot,
            lambda: (
                note(app)
                == "Moved 20 messages to Finances. Webmail doesn't show it."
            ),
        )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["m", "M"])
@pytest.mark.parametrize("how", ["escape", "enter"])
async def test_closing_the_question_changes_nothing(scene, key, how):
    """8. Break: take Enter for a yes, or keep the plan."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_finances(pilot, app, key)
        await pilot.press(how)
        await idle(pilot, app)
        await settle(pilot, lambda: note(app) == "Nothing was moved.")
        await settle(pilot, lambda: sent(scene, "plan.discard") == 1)

        assert moves(scene) == (0, 1, 0)


# ----------------------------------------------------------------------------
@SIZES
async def test_capital_m_creates_it_then_asks_about_the_messages(scene, size):
    """9. Break: move on the first yes, or say only that nothing moved."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        popup = await to_finances(pilot, app, "M")

        assert popup.heading == "Move all listed"
        assert QUESTION in asked(app)
        assert "Press y to create it, or Close to move nothing." in asked(app)
        assert str(popup.query(Button).last().label) == "Create it  y"

        await pilot.press("y")
        await reach(pilot, app, MoveListedScreen)

        assert moves(scene) == (1, 2, 0)

        await pilot.press("escape")
        await ordinary(pilot, app)
        await settle(pilot, lambda: note(app) == MADE)

        assert moves(scene) == (1, 2, 0)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["y", "escape"])
async def test_more_matches_are_counted_and_asked_about_after(scene, answer):
    """9, where more match than are listed: that question follows. Break:
    let the first plan's refusal end the move."""
    scenery(scene, listing=held(45), page=20, messages={}, message=message(45))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: tree_of(app) and len(uids(app)) == 20)
        await at_rest(pilot, app)
        await pilot.press("M")
        await reach(pilot, app, MoveListedToScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press(*"fin", "enter")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await reach(pilot, app, MoveScopeScreen)
        await pilot.press(answer)
        await ordinary(pilot, app)

        assert moves(scene)[::2] == (1, int(answer == "y"))

        if answer == "escape":
            assert note(app) == MADE


# ----------------------------------------------------------------------------
async def test_the_limit_is_raised_once(scene):
    """Raised before the folder was found wanting, the limit is not asked
    about again after. Break: plan afresh without it."""
    scenery(
        scene, listing=held(501), page=None, messages={}, message=message(501)
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await settle(pilot, lambda: len(uids(app)) == 501)
        await at_rest(pilot, app)
        await pilot.press("M")
        await reach(pilot, app, MoveListedToScreen)
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press(*"fin", "enter")
        await settle(pilot, lambda: "at most 500" in words(app))
        await pilot.press("l")
        await reach(pilot, app, FolderChangeScreen)
        await pilot.press("y")
        await reach(pilot, app, MoveListedScreen)

        assert [
            each.get("max_messages") for each in scene.params("mail.move.plan")
        ] == [None, 501, 501]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("typed", [False, True], ids=["listed", "typed"])
async def test_the_refusal_asks_whatever_the_list_says(scene, typed):
    """10. The listing has no mark, or there is no listing and the name is
    typed. Break: ask by the mark."""
    scenery(scene, folders=account(mark=None))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await at_rest(pilot, app)

        assert tree_of(app).folders["Finances"].listed

        if typed:
            app.folders = None

        await pilot.press("m")
        await reach(pilot, app, MoveScreen)

        if not typed:
            await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))

        await pilot.press(*("Finances" if typed else "fin"), "enter")
        await reach(pilot, app, FolderChangeScreen)

        assert QUESTION in asked(app)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["m", "M"])
@pytest.mark.parametrize("step", ["plan", "execute"])
async def test_a_refused_create_sends_no_move(scene, key, step):
    """11. Break: go on to the move, or try the create again."""
    refusal = {"code": "folder_create_failed", "message": "no room"}
    scenery(scene, failures={f"folder.create.{step}": [refusal]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        if step == "execute":
            await to_finances(pilot, app, key)
            await pilot.press("y")

        else:
            await start(pilot, app)
            await at_rest(pilot, app)
            await pilot.press(key)
            await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
            await pilot.press(*"fin", "enter")

        _heading, said = await error_popup(pilot, app)

        assert said[0] == "mailctl refused: no room"

        await pilot.press("escape")
        await idle(pilot, app)
        await settle(pilot, lambda: note(app) == NOT_MADE)

        assert sent(scene, f"folder.create.{step}") == 1
        assert moves(scene)[1:] == (1, 0)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "code"),
    [
        ("mail.move.plan", "folder_parent_only"),
        ("mail.move.execute", "move_failed"),
        ("mail.move.execute", "connection_failed"),
    ],
)
async def test_a_move_that_fails_after_says_it_was_created(
    scene, method, code
):
    """11. A second refusal of the folder is an error and asks nothing.
    Break: ask again, or leave out that the folder is there now."""
    again = {
        "code": code,
        "message": "still no",
        "from": 2 if method.endswith("plan") else 1,
        "fields": {"folder": "Finances", "login_sent": False},
    }
    scenery(scene, failures={method: [again]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_finances(pilot, app, "m")
        await pilot.press("y")
        _heading, said = await error_popup(pilot, app)

        assert "still no" in said[0]
        assert said[1].endswith("The folder was created.")

        await pilot.press("escape")
        await ordinary(pilot, app)

        assert moves(scene) == (1, 2, int(method.endswith("execute")))


# ----------------------------------------------------------------------------
async def test_after_a_login_not_accepted_nothing_more_is_sent(scene):
    """The rule on retries: the create's login is refused, so neither the
    move nor a read of the folders follows by itself. Break: read the
    folders without asking ``may_send``."""
    refusal = {"code": "auth_failed", "message": "login refused"}
    scenery(scene, failures={"folder.create.execute": [refusal]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_finances(pilot, app, "m")
        before = len(scene.seen()["methods"])
        await pilot.press("y")
        await error_popup(pilot, app)
        await pilot.press("escape")
        await idle(pilot, app)

        assert scene.seen()["methods"][before:] == ["folder.create.execute"]


# ----------------------------------------------------------------------------
async def test_one_made_elsewhere_meanwhile_is_moved_to(scene):
    """Nothing to create by the time it is planned: the move goes on.
    Break: ask about a folder that is there."""
    refusal = {
        "code": "folder_parent_only",
        "message": "only folders",
        "until": 1,
        "fields": {"folder": "Old"},
    }
    scenery(scene, failures={"mail.move.plan": [refusal]})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        await at_rest(pilot, app)
        await pilot.press("m")
        await settle(pilot, lambda: isinstance(app.focused, SelectOverlay))
        await pilot.press(*"old", "enter")
        await settle(pilot, lambda: note(app) == "Moved to Old.")

        assert moves(scene) == (0, 2, 1)


# ############################################################################
# The filter form, its plan, and applying it
# ############################################################################


# ----------------------------------------------------------------------------
def planned_folder(status: str, **changes) -> dict:
    return {
        "requested": "Finances",
        "folder": "Finances",
        "status": status,
        "parent_only": True,
        "subscribe": False,
        "case_variants": [],
        **changes,
    }


# ----------------------------------------------------------------------------
def create(app) -> bool:
    return app.screen.query_one("#create_folder").value


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("ticked", [True, False], ids=["ticked", "unticked"])
async def test_the_form_ticks_create_and_the_plan_says_so(scene, size, ticked):
    """12. Break: tick only for a name typed, or let Enter save a filter
    whose folder takes no mail."""
    plan = {
        **PLAN["plan"],
        "folder": planned_folder("create" if ticked else "missing"),
        "placement": {"dead_on_arrival": [], "starves": []},
    }
    scenery(scene, plan={"version": 2, "plan": plan})
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await open_scratch(pilot, app)
        await filled(pilot, app)
        select = await chooser(pilot, app)
        beside = {key: note for key, _, note in select.entries}

        assert beside["Finances"] == ONLY_FOLDERS
        assert beside["Finances.Amazon"] == ""
        assert not create(app)

        select.value = "Finances"
        await settle(pilot, lambda: create(app))

        if not ticked:
            app.screen.query_one("#create_folder").value = False
            await pilot.pause()

        await pilot.press("ctrl+s")
        await reach(pilot, app, PlanScreen)
        sent_params = scene.params("filter.add.plan")[-1]

        assert sent_params["actions"]["move_to"] == "Finances"
        assert sent_params.get("create_folder", False) is ticked
        assert (
            "'Finances' holds only folders. It will take mail too."
            if ticked
            else "'Finances' holds only folders, so mail can't go there."
        ) in words(app)

        if not ticked:
            await pilot.press("enter")
            await pilot.pause(0.1)

            assert sent(scene, "filter.add.execute") == 0


# ----------------------------------------------------------------------------
async def test_an_edit_opened_on_it_ticks_nothing(scene):
    """Section 2: choosing it ticks, not finding it chosen. Break: tick as
    the form opens."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        app.push_screen(
            AddScreen(editing="x", actions={"move_to": "Finances"})
        )
        await reach(pilot, app, AddScreen)
        select = await chooser(pilot, app)
        await pilot.pause(0.1)

        assert select.value == "Finances"
        assert not create(app)


# ----------------------------------------------------------------------------
async def test_named_as_a_new_subfolder_it_is_a_new_one(scene):
    """Section 2. Break: call it one the filter will use."""
    document = account("Money")
    document["folders"][-1]["name"] = "Money.Finances"
    scenery(scene, folders=document)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_scratch(pilot, app)
        await name_it(pilot, app)
        select = await chooser(pilot, app)
        select.post_message(FolderSelect.SubfolderAsked())
        await reach(pilot, app, SubfolderScreen)
        app.screen.parent_folder = "Money"
        app.screen.query_one(Input).value = "Finances"
        await settle(
            pilot,
            lambda: (
                says(app)
                == '"Money.Finances": created when the filter is saved.'
            ),
        )
        app.screen.use()
        await reach(pilot, app, AddScreen)
        await settle(pilot, lambda: create(app))

        field = app.screen.query_one("#move_to")

        assert isinstance(field, FormField)
        assert field.value == "Money.Finances"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("changes", "said"),
    [
        (
            {"status": "missing"},
            ["'Finances' holds only folders, so mail can't go there."],
        ),
        (
            {"status": "create", "subscribe": True},
            [
                "'Finances' holds only folders. It will take mail too.",
                "It will show in webmail.",
            ],
        ),
        (
            {"status": "create-and-on-delivery"},
            ["'Finances' holds only folders. It will take mail too."],
        ),
        (
            {"status": "created-on-delivery", "subscribe": True},
            ["'Finances' holds only folders until mail is moved there."],
        ),
        (
            {"status": "uncreatable"},
            ["'Finances' holds only folders and can't be created here."],
        ),
        (
            {"status": "create", "case_variants": ["finances"]},
            [
                "'Finances' holds only folders. It will take mail too.",
                "'finances' is another folder: capitals count.",
            ],
        ),
        (
            {"status": "create", "case_variants": ["finances", "FINANCES"]},
            [
                "'Finances' holds only folders. It will take mail too.",
                "'finances', 'FINANCES' are other folders: capitals count.",
            ],
        ),
    ],
)
def test_the_plan_s_words(changes, said):
    """12 and 13, each status, at most 58 columns. Break: fall through to
    an ordinary folder's lines, which say that none is named so."""
    assert render.folder_lines(planned_folder(**changes)) == said
    assert max(map(len, said)) <= 58


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("step", ["plan", "execute"])
async def test_applying_says_how_to_create_it(scene, step):
    """Section 4. Break: leave the usual error alone."""
    scenery(
        scene,
        apply_plans=[apply_plan()],
        failures={
            f"filter.apply.{step}": [
                {"code": "folder_parent_only", "message": "only folders"}
            ]
        },
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await start(pilot, app)
        app.push_screen(ApplyScreen("github"))
        await reach(pilot, app, ApplyScreen)

        if step == "execute":
            await planned(pilot, app, scene)
            await pilot.press("y")

        else:
            await pilot.press("enter")

        _heading, said = await error_popup(pilot, app)

        assert said[0] == "mailctl refused: only folders"
        assert said[1].endswith(
            "To create it, go to the folders in Mail, press N, and give its "
            "own place and name."
        )


# ############################################################################
# New folder
# ############################################################################


# ----------------------------------------------------------------------------
@SIZES
@pytest.mark.parametrize("beside", [(), ("finances",)], ids=["", "variant"])
async def test_n_takes_its_own_name(scene, size, beside):
    """14, with an ordinary folder of the same letters beside it too.
    Break: refuse every name the listing has."""
    scenery(scene, folders=account(*beside), capabilities=CAPABILITIES)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        await on_folder(pilot, app, "INBOX")
        await pilot.press("N")
        await reach(pilot, app, FolderNameScreen)

        assert fields(app) == ("", "")

        await pilot.press(*"Finances")
        await settle(
            pilot,
            lambda: says(app) == '"Finances" will be its full name.',
        )
        await pilot.press("enter")
        await reach(pilot, app, FolderChangeScreen)

        assert 'Create "Finances"?' in asked(app)

        await pilot.press("y")
        await ordinary(pilot, app)

        assert cursor(app) == "Finances"
        assert "+Finances" in tree_rows(app)


# ----------------------------------------------------------------------------
async def test_a_rename_may_not_take_its_name(scene):
    """The server refuses that one. Break: let a rename through too."""
    scenery(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await on_folder(pilot, app, "Old")
        await pilot.press("e")
        await reach(pilot, app, FolderNameScreen)
        app.screen.query_one(Input).value = "Finances"
        await settle(pilot, lambda: "is already there." in says(app))
