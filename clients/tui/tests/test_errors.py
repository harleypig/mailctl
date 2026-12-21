"""The status line says what is so now, the tips give way to what the
user must see, and a request that failed is said in a popup where only
the user can go on (#584, the operator's notes of 2026-12-21).

The operator: *"if the code can handle another attempt, don't popup a
message. If the code has to wait for user input, popup a message."* A
connection that failed is sent again as many times as
``retry.RETRIES`` says, none yet, the status line saying so; after the
last, a popup.
"""

import pytest
from conftest import SIZE, reach, settle
from mailctl_tui import retry
from mailctl_tui.apply import ApplyScreen
from mailctl_tui.frame import Framed
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.screens import AddScreen, MailScreen, PlanScreen
from mailctl_tui.sections import AccountScreen, FiltersScreen, FoldersScreen
from test_flow import (
    error_popup,
    open_form,
    open_message,
    open_plan,
    ready,
    search,
    shown,
)
from test_legibility import text
from test_save_apply import SMALL, apply_plan, drawn_inside, saved

SECTIONS = ("Mail", "Filters", "Folders", "Account")


# ----------------------------------------------------------------------------
def status_line(app) -> str:
    """The status line as drawn: the screen's bottom row."""
    return text(app).splitlines()[-1]


# ############################################################################
# The status line repeats nothing the screen shows
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_status_line_names_no_section_and_no_account(scene):
    """The screen says which section it is, and the menu bar names the
    account; the status line says neither, on any section. Break: start
    it with the section's name or the account again, and this goes
    red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        drawn = {}

        for key, screen in (
            ("2", FiltersScreen),
            ("3", FoldersScreen),
            ("4", AccountScreen),
            ("1", MailScreen),
        ):
            await pilot.press(key)
            await reach(pilot, app, screen)
            await pilot.pause(0.2)
            drawn[app.current_mode] = status_line(app)

        assert "me@example.com" in text(app).splitlines()[0]
        assert drawn["mail"].split()[:3] == ["INBOX.Lists", "1", "of"]

        for line in drawn.values():
            assert "me@example.com" not in line
            assert line.split()[:1] not in ([name] for name in SECTIONS)


# ############################################################################
# A note of what was done goes at the next key or click
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("then", ["down", "tree", "click"])
async def test_a_note_goes_at_the_next_key_or_click(scene, then):
    """The operator's case: the folder column resized, then another
    message read from the list already loaded, or the tree's cursor moved
    to another folder, and the width was still said. Break: leave a note
    until something else is said, and this goes red."""
    scene.flow()
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        mail = app.screen
        mail.query_one("#messages").focus()
        await pilot.press("greater_than_sign")
        await settle(pilot, lambda: "Folder column:" in shown(app, "#status"))

        if then == "tree":
            mail.query_one("#tree").focus()
            await pilot.press("down")

        elif then == "click":
            await pilot.click("#messages")

        else:
            await pilot.press("down")

        await pilot.pause(0.2)

        assert "Folder column" not in shown(app, "#status")
        assert mail.status_kind != Framed.NOTE


# ----------------------------------------------------------------------------
async def test_a_wait_line_goes_with_its_wait(scene):
    """What a wait said is not left once it has ended. Break: leave the
    last wait line up, and this goes red."""
    scene.flow(hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await search(pilot, app)
        await settle(pilot, lambda: "Esc stops it" in shown(app, "#status"))
        scene.release()
        await settle(pilot, lambda: "First line" in shown(app, "#body"))
        await pilot.pause(0.2)

        assert "Esc stops it" not in shown(app, "#status")


# ############################################################################
# The tips give way to what the user must see
# ############################################################################


# ----------------------------------------------------------------------------
async def test_no_tip_while_a_failure_stands(scene):
    """A failure left on the status line once its popup closes blanks
    the tip row; the next key clears both, and the tips are back. Break:
    leave the tip showing under the failure, or keep the row blank after
    it, and this goes red."""
    scene.flow(refuse="mail.search", refusal_message="no such folder")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        tip = shown(app, "Notice")

        assert tip.startswith("Tip:")

        app.screen.query_one("#folder").value = "Nowhere"
        app.screen.query_one("#folder").focus()
        await pilot.press("enter")
        await error_popup(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.pause(0.1)

        assert shown(app, "#status").startswith("Couldn't find the mail")
        assert app.notice_is_tip
        assert shown(app, "Notice") == ""

        await pilot.press("tab")
        await pilot.pause(0.1)

        assert shown(app, "#status") == app.screen.steady_words
        assert shown(app, "Notice") == app.notice
        assert shown(app, "Notice").startswith("Tip:")


# ############################################################################
# A failure only the user can go on from, in a popup
# ############################################################################


# ----------------------------------------------------------------------------
async def to_search(pilot, app, scene) -> None:
    await ready(pilot, app)
    app.screen.query_one("#folder").value = "Lists"
    app.screen.query_one("#folder").focus()
    await pilot.press("enter")


# ----------------------------------------------------------------------------
async def to_raw(pilot, app, scene) -> None:
    await open_message(pilot, app)
    await pilot.press("u")


# ----------------------------------------------------------------------------
async def to_form_plan(pilot, app, scene) -> None:
    await open_form(pilot, app)
    await pilot.press("ctrl+s")


# ----------------------------------------------------------------------------
async def to_save(pilot, app, scene) -> None:
    await open_plan(pilot, app)
    await pilot.press("y")


# ----------------------------------------------------------------------------
async def to_reload(pilot, app, scene) -> None:
    await ready(pilot, app)
    await pilot.press("2")
    await reach(pilot, app, FiltersScreen)
    await pilot.pause(0.2)
    await pilot.press("ctrl+r")


# ----------------------------------------------------------------------------
async def to_apply_plan(pilot, app, scene) -> None:
    await saved(pilot, app)
    await pilot.press("enter")
    await reach(pilot, app, ApplyScreen)
    await pilot.press("enter")


# ----------------------------------------------------------------------------
async def to_apply(pilot, app, scene) -> None:
    await to_apply_plan(pilot, app, scene)
    await settle(pilot, lambda: app.screen.state == ApplyScreen.PLANNED)
    await pilot.press("y")


# Each site: how it is reached, what is refused (and from which request),
# the popup's heading and second line, the screen under it, and the
# status line left once it closes.
SITES = {
    "search": (
        to_search,
        "mail.search",
        1,
        "Find mail",
        "Ctrl+R tries again.",
        MailScreen,
        "Couldn't find the mail: mailctl refused. Ctrl+R tries again.",
    ),
    "raw source": (
        to_raw,
        "mail.view",
        2,
        "Show the raw source",
        "u tries again.",
        MailScreen,
        "Couldn't read the raw source: mailctl refused. u tries again.",
    ),
    "form": (
        to_form_plan,
        "filter.add.plan",
        1,
        "Save filter",
        "Ctrl+S tries again.",
        AddScreen,
        "",
    ),
    "save": (
        to_save,
        "filter.add.execute",
        1,
        "Save on the server",
        "Close this, then Enter goes back to the form.",
        PlanScreen,
        "Can't save 'github': mailctl refused.",
    ),
    "reload": (
        to_reload,
        "filter.list",
        2,
        "Read the filters",
        "Ctrl+R tries again.",
        FiltersScreen,
        "Couldn't read the filters: mailctl refused. Ctrl+R tries again.",
    ),
    "apply plan": (
        to_apply_plan,
        "filter.apply.plan",
        1,
        "Apply to mail already here",
        "Enter tries again.",
        ApplyScreen,
        "Couldn't find the mail: mailctl refused. Enter tries again.",
    ),
    "apply": (
        to_apply,
        "filter.apply.execute",
        1,
        "Apply to mail already here",
        "p tries again.",
        ApplyScreen,
        "Nothing was changed: mailctl refused. p tries again.",
    ),
}

# Long enough to wrap twice in the popup at 80 columns.
REFUSAL = (
    "the server would not do it, and said so at some length so that the "
    "words run to more than one line of the popup at eighty columns"
)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["enter", "escape", "click"])
@pytest.mark.parametrize("site", list(SITES))
async def test_a_refusal_is_said_in_a_popup(scene, site, how):
    """Each request that fails where only the user can go on opens the
    error popup over its screen: mailctl's words whole at 80x24 and how
    to go on. Enter, Escape or a click on Close closes it, the focus back
    where it was, and the status line keeps it short, the tip row blank
    meanwhile. Break: say it on the status line alone, cut its words, or
    leave mailctl's words on the status line, and this goes red."""
    reach_it, method, first, heading, then, under, short = SITES[site]
    scene.flow(
        refuse=method,
        refuse_from=first,
        refusal_message=REFUSAL,
        apply_plans=[apply_plan()],
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reach_it(pilot, app, scene)

        assert await error_popup(pilot, app) == (
            heading,
            [f"mailctl refused: {REFUSAL}", then],
        )
        assert " ".join(drawn_inside(app, heading)).startswith(
            f"mailctl refused: {REFUSAL} {then}"
        )

        screen = app.screen_stack[-2]
        focused = screen.focused

        assert isinstance(screen, under)

        if how == "click":
            await pilot.click("#close")

        else:
            await pilot.press(how)

        await reach(pilot, app, under)
        await pilot.pause(0.1)

        assert app.screen is screen
        assert app.focused is focused
        assert shown(app, "#status") == short
        assert REFUSAL not in status_line(app)

        # No tip under it; a notification of what was done still shows.
        if short and app.notice_is_tip:
            assert shown(app, "Notice") == ""


# ############################################################################
# A connection that failed: sent again while it can be, then a popup
# ############################################################################

LOST = "cannot reach mail.example.com:993 -- [Errno 111] refused"


# ----------------------------------------------------------------------------
def lost(scene, method: str = "mail.search", **more) -> None:
    scene.flow(
        refuse=method,
        refusal_code="connection_failed",
        refusal_message=LOST,
        **more,
    )


# ----------------------------------------------------------------------------
async def test_a_connection_that_failed_pops_up_with_no_retries(scene):
    """With no retries, as now, the first failure is the last: a popup
    says the connection failed, in mailctl's words, and the request was
    sent once. Break: tell it by its words rather than its code, or retry
    with the count at 0, and this goes red."""
    assert retry.RETRIES == 0

    lost(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_search(pilot, app, scene)

        assert await error_popup(pilot, app) == (
            "Find mail",
            [
                f"mailctl couldn't connect to the mail server: {LOST}",
                "Check the network; Ctrl+R tries again.",
            ],
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)

        assert shown(app, "#status") == (
            "Couldn't find the mail: couldn't connect to the mail server. "
            "Ctrl+R tries again."
        )

    assert len(scene.params("mail.search")) == 1


# ----------------------------------------------------------------------------
def said_retrying(monkeypatch) -> list[str]:
    """What each screen says as it sends a request again, in order."""
    said: list[str] = []
    original = Framed.show_retrying

    def record(self, words: str) -> None:
        said.append(words)
        original(self, words)

    monkeypatch.setattr(Framed, "show_retrying", record)

    return said


# ----------------------------------------------------------------------------
async def test_a_connection_that_failed_is_tried_again_without_a_popup(
    scene, monkeypatch
):
    """With a retry to make, the status line says it failed and is being
    tried again, and no popup opens; the second answer is shown. Break:
    pop up at the first failure whatever the count, and this goes red."""
    monkeypatch.setattr(retry, "RETRIES", 1)
    said = said_retrying(monkeypatch)
    lost(scene, refuse_until=1)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_search(pilot, app, scene)
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)
        await settle(pilot, lambda: bool(app.screen.listing))
        await pilot.pause(0.2)

        assert not any(isinstance(s, ErrorScreen) for s in app.screen_stack)

    assert said == [
        "Searching 'Lists': the connection failed, retrying (1 of 1)"
    ]


# ----------------------------------------------------------------------------
async def test_after_the_last_retry_a_popup(scene, monkeypatch):
    """Failed every time: tried again once, then the popup. Break: give
    up without the popup, or retry for ever, and this goes red."""
    monkeypatch.setattr(retry, "RETRIES", 1)
    said = said_retrying(monkeypatch)
    lost(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_search(pilot, app, scene)
        await error_popup(pilot, app)

    assert len(scene.params("mail.search")) == 2
    assert len(said) == 1


# ----------------------------------------------------------------------------
async def test_a_change_is_never_sent_again(scene, monkeypatch):
    """A save whose connection failed is not sent twice, retries or not:
    a change sent again could be made again. Break: retry a write, and
    this goes red."""
    monkeypatch.setattr(retry, "RETRIES", 1)
    lost(scene, method="filter.add.execute")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await to_save(pilot, app, scene)
        await error_popup(pilot, app)

    assert len(scene.params("filter.add.execute")) == 1


# ----------------------------------------------------------------------------
async def test_a_start_refused_is_said_in_a_popup(scene):
    """mailctl refusing to start, for a reason other than missing
    settings, which has its own screen: a popup, and the status line of
    every section shown after it keeps it short. Break: say it on the
    status line alone, and this goes red."""
    scene.flow(refuse="initialize", refusal_message="the config is broken")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        assert await error_popup(pilot, app) == (
            "Start mailctl",
            ["mailctl refused: the config is broken"],
        )

        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await pilot.pause(0.1)

        assert shown(app, "#status") == (
            "Couldn't start mailctl: mailctl refused."
        )
