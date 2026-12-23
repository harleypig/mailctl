"""Creating a folder named as one of the mail server's own, asked about in
a popup before the filter is saved (#616, the operator: "If a user tries
to create a folder named as an alias, popup a message")."""

import copy

import pytest
from conftest import PLAN, SIZE, name_it, opened, put_folder, reach, settle
from mailctl_tui.app import PasswordScreen
from mailctl_tui.popup import FolderAliasScreen
from mailctl_tui.screens import AddScreen, PlanScreen
from test_flow import open_form, search, shown, steps
from test_form import (
    EDITABLE,
    RENAME_PLAN,
    named,
    open_edit,
)
from test_real_api import PASSWORD_KEYS, real_api
from test_save_apply import drawn_inside
from textual.widgets import Button, Checkbox, Input

SMALL = (80, 24)
URL = "https://docs.example.com/default-folders.html"
WORDS = (
    '"Spam" is a name the mail server\'s documentation gives its junk '
    'folder, so the server may treat "INBOX.Spam" as one. See:'
)
KEYS = (
    "Press y (Create it anyway) to go on, which still asks before anything "
    "is saved, or Close to go back to the form."
)


# ----------------------------------------------------------------------------
def alias_plan(
    notice: bool = True, changes: bool = True, found: bool = True
) -> dict:
    """A ``filter.add.plan`` document that creates 'INBOX.Spam', the name
    ``found`` among the server's own."""
    document = copy.deepcopy(PLAN)
    plan = document["plan"]
    plan["changes"] = changes
    plan["folder"] |= {"requested": "Spam", "folder": "INBOX.Spam"}
    # Nothing else to check, so Enter alone would save it.
    plan["placement"]["dead_on_arrival"] = []
    plan["alias"] = (
        {"name": "Spam", "role": "junk", "reference": URL, "notice": notice}
        if found
        else None
    )

    return document


# ----------------------------------------------------------------------------
async def plan_it(pilot, app) -> AddScreen:
    """The form filled in with a folder to create, and planned."""
    await open_form(pilot, app)
    form = app.screen
    assert isinstance(form, AddScreen)
    await put_folder(pilot, app, "Spam")
    form.query_one("#create_folder", Checkbox).value = True
    await pilot.pause()
    await pilot.press("ctrl+s")

    return form


# ----------------------------------------------------------------------------
async def answer(pilot, app, how: str) -> None:
    """Press the key ``how``, or click the button it names."""
    if how.startswith("#"):
        await pilot.click(how)

    else:
        await pilot.press(how)


# ----------------------------------------------------------------------------
async def test_the_popup_says_what_the_name_is(scene):
    """The name, whose it is, the folder in full and the page, all drawn
    at 80x24, the focus on Close. Break: leave the page out, or start on
    the other button."""
    scene.flow(plan=alias_plan())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await plan_it(pilot, app)
        await reach(pilot, app, FolderAliasScreen)
        await pilot.pause(0.1)

        assert shown(app, "#alias-what") == WORDS
        assert shown(app, "#alias-reference") == URL
        assert shown(app, "#alias-keys") == KEYS
        assert app.screen.query_one("#close", Button).has_focus
        assert " ".join(drawn_inside(app, "Folder name")).startswith(
            f"{WORDS} {URL} {KEYS}"
        )

        assert "filter.add.execute" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["y", "#create"])
async def test_create_it_anyway_goes_on_and_asks_once(scene, how):
    """On to the plan, whose save sends the execute; nothing asks about the
    name again. Break: drop the plan on any answer."""
    scene.flow(plan=alias_plan())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await plan_it(pilot, app)
        await reach(pilot, app, FolderAliasScreen)
        await answer(pilot, app, how)
        await reach(pilot, app, PlanScreen)

        assert "filter.add.execute" not in scene.seen()["methods"]

        plan = app.screen
        assert isinstance(plan, PlanScreen)
        await pilot.press("y")
        await settle(pilot, lambda: plan.state == PlanScreen.SAVED)

        assert app.screen is plan

    assert scene.params("filter.add.execute") == [{"plan_id": "p-1"}]
    assert "plan.discard" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["escape", "enter", "#close"])
async def test_close_goes_back_to_the_form_as_it_was(scene, how):
    """Nothing is sent but the plan's discard, and every field is kept, so
    saving asks again. Break: go on whatever the answer, or keep the
    plan."""
    scene.flow(plan=alias_plan())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        form = await plan_it(pilot, app)
        before = form.form_state()
        await reach(pilot, app, FolderAliasScreen)
        await answer(pilot, app, how)
        await settle(pilot, lambda: bool(scene.params("plan.discard")))

        assert app.screen is form
        assert form.form_state() == before
        assert form.query_one("#move_to", Input).value == "Spam"
        assert form.query_one("#create_folder", Checkbox).value

        await pilot.press("ctrl+s")
        await reach(pilot, app, FolderAliasScreen)

    assert scene.params("plan.discard") == [{"plan_id": "p-1"}]
    assert "filter.add.execute" not in scene.seen()["methods"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "plan",
    [
        alias_plan(found=False),
        alias_plan(notice=False),
        alias_plan(changes=False),
        {
            **PLAN,
            "plan": {k: v for k, v in PLAN["plan"].items() if k != "alias"},
        },
    ],
    ids=["no alias", "silenced", "no change", "an older mailctl"],
)
async def test_nothing_is_asked_where_there_is_nothing_to_say(scene, plan):
    """Break: drop any one of the popup's conditions."""
    scene.flow(plan=plan)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await plan_it(pilot, app)
        await settle(pilot, lambda: not isinstance(app.screen, AddScreen))

        assert isinstance(app.screen, PlanScreen)


# ----------------------------------------------------------------------------
async def test_close_on_a_rename_discards_both_plans(scene):
    """An edit that renames too has two plans. Break: discard the first
    alone."""
    scene.flow(filters=EDITABLE, plan=alias_plan(), rename_plan=RENAME_PLAN)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await open_edit(pilot, app)
        await reach(pilot, app, AddScreen)
        await named(pilot, app, "b")
        await pilot.press("ctrl+s")
        await reach(pilot, app, FolderAliasScreen)
        await pilot.press("escape")
        await settle(pilot, lambda: len(scene.params("plan.discard")) == 2)

    assert scene.params("plan.discard") == [
        {"plan_id": "p-1"},
        {"plan_id": "r-1"},
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("notice", ["true", "false"])
async def test_the_real_api_finds_the_name_and_the_setting_silences_it(
    tmp_path, notice
):
    """The finding and its ``notice`` as mailctl itself sends them, and the
    folder made once told to go on."""
    settings = tmp_path / "config" / "mailctl"
    settings.mkdir(parents=True)
    (settings / "config.toml").write_text(
        f"folder_alias_notice = {notice}\n", encoding="utf-8"
    )
    app = real_api(tmp_path)

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*PASSWORD_KEYS, "enter")
        await search(pilot, app, folder="INBOX")
        await pilot.press("enter")
        await opened(pilot, app)
        await pilot.press("a")
        await reach(pilot, app, AddScreen)
        await name_it(pilot, app)
        await put_folder(pilot, app, "Archives")
        app.screen.query_one("#create_folder", Checkbox).value = True
        await pilot.pause()
        await pilot.press("ctrl+s")

        if notice == "true":
            await reach(pilot, app, FolderAliasScreen)

            assert '"Archives" is a name' in shown(app, "#alias-what")
            assert "its archive folder" in shown(app, "#alias-what")
            assert shown(app, "#alias-reference").startswith("https://")

            await pilot.press("y")

        await settle(pilot, lambda: not isinstance(app.screen, AddScreen))
        await reach(pilot, app, PlanScreen)
        plan = app.screen
        assert isinstance(plan, PlanScreen)
        await pilot.press("y")
        await settle(pilot, lambda: plan.state == PlanScreen.SAVED)

        assert any("Archives" in line for line in steps(app))
