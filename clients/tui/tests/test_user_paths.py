"""Each thing a person comes to the TUI to do, walked from the start to the
finished task, against the stub API (#630 - user paths). The other files
test a screen or a widget each; these go red when one step no longer leads
to the next.

The paths: the first look, the casual look round, what do my filters do,
find a message and read it, file a mailing list into its own folder, quiet a
noisy sender, and change my mind.

What this cannot see: the stub's plan for a new filter, and its refusal of
one, are the scene's, not worked out from the form. So a path that saves
checks what the form *sent*, beside what the screen then says.
"""

import copy
import fcntl
import json
import os
import re
import signal
import struct
import termios

from conftest import (
    CAPABILITIES,
    EVENTS,
    LIKE,
    LISTING,
    MESSAGE,
    PLAN,
    RESULT,
    find,
    put_folder,
    reach,
    settle,
)
from mailctl_tui.apply import ApplyScreen
from mailctl_tui.change import ChangeScreen
from mailctl_tui.find import FindScreen
from mailctl_tui.popup import SetChangedScreen
from mailctl_tui.screens import AddScreen, MailScreen, PlanScreen
from mailctl_tui.sections import FiltersScreen
from test_bad_input import START, Terminal
from test_delete import FOLDERS, idle, uids
from test_filter_change import states
from test_filter_view import made, on_filters, pane, showing, with_big
from test_flow import error_popup, shown
from test_form import (
    EDIT_PLAN,
    EDITABLE,
    RENAME_PLAN,
    RENAME_RESULT,
    RENAMED,
)
from test_legibility import text
from test_mark_read import state
from test_save_apply import APPLIED, SET_CHANGED, apply_plan
from textual.widgets import Checkbox, DataTable

SMALL = (80, 24)

SHOP, LIST, BOSS = 42, 41, 40

# The mailbox every path starts on, newest first, all unread: each
# message's sender and subject.
MAIL = {
    SHOP: ("Shop <deals@shop.example>", "Sale ends today"),
    LIST: ("GitHub <noreply@github.com>", "[repo] New issue"),
    BOSS: ("Boss <boss@example.com>", "Lunch"),
}

# Every request that only looks. A path that changes nothing sends no
# other, not even a plan.
LOOKS = {
    "initialize",
    "filter.list",
    "folder.list",
    "mail.search",
    "mail.view",
    "version",
    "shutdown",
}

UNREAD, READ = ("u", True), ("r", False)

# What the form sends for a message whose criteria are LIKE's.
LIKE_SENT = {"version": 1, "criteria": LIKE["criteria"]}


# ----------------------------------------------------------------------------
def view(uid: int) -> dict:
    """The message ``uid``, only the list's with an attachment."""
    sender, subject = MAIL[uid]
    document = copy.deepcopy(MESSAGE)
    document["message"] |= {
        "uid": uid,
        "folder": "INBOX",
        "headers": [
            {"name": "From", "value": sender},
            {"name": "Subject", "value": subject},
        ],
        "body": f"Body of {uid}\r\nand its second line",
    }

    if uid != LIST:
        document["message"]["attachments"] = []

    return document


# ----------------------------------------------------------------------------
def mailbox(scene, **changes) -> None:
    """INBOX with the three messages of ``MAIL``, on a server that can mark
    mail, and six filters, one of them webmail's."""
    messages = [
        {
            **LISTING["messages"][0],
            "uid": uid,
            "from": sender,
            "subject": subject,
            "folder": "INBOX",
            "has_attachments": uid == LIST,
        }
        for uid, (sender, subject) in MAIL.items()
    ]
    scene.flow(
        **{
            "capabilities": {**CAPABILITIES, "mark": True},
            "folders": {
                **FOLDERS,
                "folders": [
                    {**each, "messages": len(MAIL)}
                    if each["name"] == "INBOX"
                    else each
                    for each in FOLDERS["folders"]
                ],
            },
            "filters": with_big(),
            "listing": {**LISTING, "folder": "INBOX", "messages": messages},
            "messages": {str(uid): view(uid) for uid in MAIL},
            **changes,
        }
    )


# ----------------------------------------------------------------------------
def requests(scene) -> list[str]:
    return scene.seen()["methods"]


# ----------------------------------------------------------------------------
def only_looked(scene) -> bool:
    """Whether nothing but looking was asked of the API. Every message a
    path reads is a request, so a record that is not kept fails too."""
    return "mail.view" in requests(scene) and set(requests(scene)) <= LOOKS


# ----------------------------------------------------------------------------
def carried_out(scene) -> list[str]:
    """Every change carried out, in order: each is some ``execute``."""
    return [each for each in requests(scene) if each.endswith(".execute")]


# ----------------------------------------------------------------------------
def terms(scene) -> list[tuple[str, str]]:
    """What the last search looked for."""
    criteria = scene.params("mail.search")[-1]["filter"]["criteria"]

    return [(term["header"], term["value"]) for term in criteria["terms"]]


# ----------------------------------------------------------------------------
def words(app) -> str:
    """The screen's words as drawn, one space between them."""
    return " ".join(text(app).split())


# ----------------------------------------------------------------------------
async def reads(pilot, app, uid: int) -> None:
    """Let the app work until Mail shows ``uid`` and waits for nothing."""
    await idle(pilot, app)
    await settle(
        pilot,
        lambda: (
            app.screen.message.get("uid") == uid
            and not app.screen.reading
            and f"Body of {uid}" in shown(app, "#body")
        ),
    )


# ----------------------------------------------------------------------------
async def look_for(pilot, app, scene, *keys: str) -> None:
    """Open the search form, press ``keys`` in it, then Enter, and let the
    search be answered."""
    before = len(scene.params("mail.search"))
    await pilot.press("slash")
    await reach(pilot, app, FindScreen)
    await pilot.press(*keys, "enter")
    await reach(pilot, app, MailScreen)
    await settle(pilot, lambda: len(scene.params("mail.search")) == before + 1)
    await idle(pilot, app)


# ----------------------------------------------------------------------------
async def filter_like(pilot, app, name: str) -> None:
    """A filter started from the message Mail is on, and named."""
    await pilot.press("a")
    await reach(pilot, app, AddScreen)
    await pilot.press(*name)


# ----------------------------------------------------------------------------
async def plan_shown(pilot, app) -> None:
    await pilot.press("ctrl+s")
    await reach(pilot, app, PlanScreen)
    await settle(pilot, lambda: app.screen.state == PlanScreen.WAITING)


# ----------------------------------------------------------------------------
async def save(pilot, app) -> None:
    await pilot.press("y")
    await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)


# ----------------------------------------------------------------------------
async def tick(pilot, app, selector: str) -> None:
    box = app.screen.query_one(selector, Checkbox)
    box.focus()
    await settle(pilot, lambda: app.focused is box)
    await pilot.press("space")
    await settle(pilot, lambda: box.value)


# ----------------------------------------------------------------------------
def plan_of(name: str, criteria: dict, **changes) -> dict:
    """The ``filter.add.plan`` document for a filter that runs."""
    document = copy.deepcopy(PLAN)
    document["plan"] |= {
        "filter": name,
        "criteria": criteria,
        "placement": {"dead_on_arrival": [], "starves": []},
        **changes,
    }

    return document


# ----------------------------------------------------------------------------
def refuse_next(scene, method: str, message: str, code: str) -> None:
    """Have the server refuse the next ``method``, and that one alone."""
    asked = len(scene.params(method)) + 1
    document = json.loads(scene.path.read_text(encoding="utf-8"))
    document["failures"] = {
        method: [
            {"from": asked, "until": asked, "message": message, "code": code}
        ]
    }
    scene.write(**document)


# ----------------------------------------------------------------------------
def saved_as(name: str) -> dict:
    return {**RESULT, "result": {**RESULT["result"], "filter": name}}


# ----------------------------------------------------------------------------
def and_one_more(filter_: dict) -> dict:
    """The filters as they read once ``filter_`` is saved at the end."""
    document = with_big()
    document["filters"].append(filter_)

    return document


# ############################################################################
# The first look
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_first_look(scene):
    """It opens on Mail with no error, follows the terminal narrower and
    wider, reads again on Ctrl+R, and opens and closes the search form
    with nothing searched for. The terminal itself is the next test's."""
    mailbox(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)

        assert not shown(app, "#status")
        assert not any(
            word in text(app).lower() for word in ("error", "refused", "can't")
        )

        for width, height in ((60, 20), (120, 40)):
            await pilot.resize_terminal(width, height)
            await settle(pilot, lambda w=width: app.screen.size.width == w)
            drawn = text(app).splitlines()

            assert (len(drawn), {len(line) for line in drawn}) == (
                height,
                {width},
            )
            # The place, at the very bottom, and the message, whole.
            assert drawn[-1].startswith(" INBOX  1 of 3")
            assert "Sale ends today" in words(app)
            assert "and its second line" in words(app)

        await pilot.press("ctrl+r")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)
        await settle(pilot, lambda: "Reloaded." in shown(app, "Notice"))
        await reads(pilot, app, SHOP)

        assert uids(app) == list(MAIL)

        await pilot.press("slash")
        await reach(pilot, app, FindScreen)
        await pilot.press("escape")
        await reach(pilot, app, MailScreen)
        await reads(pilot, app, SHOP)

        assert uids(app) == list(MAIL)
        assert len(scene.params("mail.search")) == 2

    assert only_looked(scene)


# ----------------------------------------------------------------------------
def test_the_first_look_leaves_the_terminal_as_it_was(scene, monkeypatch):
    """The same look on a real terminal, which Pilot is not: it takes the
    terminal, follows it wider, and ``q`` gives it back: the same modes,
    the shell's own screen, and its cursor."""
    # Some builds of readline put the width and height in the environment
    # the test workers are started with, and there they outrank the
    # terminal's own, so no resize is ever seen.
    for name in ("TEXTUAL_DRIVER", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)

    mailbox(scene)
    untouched = os.openpty()
    before = termios.tcgetattr(untouched[0])

    for end in untouched:
        os.close(end)

    run = Terminal(START, {"STUB_SCENE": str(scene.path)}, size=SMALL)

    try:
        run.until("Body of 42")

        # The modes read below are the terminal's own: the TUI has changed
        # them by now.
        assert termios.tcgetattr(run.fd)[3] != before[3]
        assert "─" * 100 not in run.text()

        fcntl.ioctl(
            run.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0)
        )
        # The test's terminal controls no session, so no signal comes by
        # itself, as it does from a user's.
        os.kill(run.process.pid, signal.SIGWINCH)
        run.until("─" * 100)
        run.type(b"q")

        assert run.ended() == 0
        assert termios.tcgetattr(run.fd) == before
        # The last word on each: the shell's screen, the cursor shown.
        assert run.shown.rfind(b"\x1b[?1049l") > run.shown.rfind(
            b"\x1b[?1049h"
        )
        assert run.shown.rfind(b"\x1b[?25h") > run.shown.rfind(b"\x1b[?25l")

    finally:
        run.close()

    assert only_looked(scene)


# ############################################################################
# The casual look round
# ############################################################################


# ----------------------------------------------------------------------------
async def test_a_casual_look_round_changes_nothing(scene):
    """Start, look at the filters, search the mail, and read what is found
    in the pane beside the list. Not one request but looks. Opening the
    message would mark it read (#519), which the next section walks."""
    mailbox(scene, found=[LIST, BOSS])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await pilot.press("2")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: "newsletters" in text(app))
        await pilot.press("1")
        await reads(pilot, app, SHOP)
        await look_for(pilot, app, scene, *"e")
        await reads(pilot, app, LIST)

        assert terms(scene) == [("From", "e")]
        assert uids(app) == [LIST, BOSS]

        await pilot.press("down")
        await reads(pilot, app, BOSS)

        assert "Lunch" in words(app)
        assert {state(app, uid) for uid in uids(app)} == {UNREAD}

        await pilot.press("escape")
        await settle(pilot, lambda: uids(app) == list(MAIL))
        await idle(pilot, app)

    assert only_looked(scene)


# ############################################################################
# What do my filters do?
# ############################################################################


# ----------------------------------------------------------------------------
async def test_what_do_my_filters_do(scene):
    """Every filter ``filter.list`` gave, in its order, webmail's among
    them; walking down them, one that files names its folder and one that
    stops says so; ``!`` finds the one that never runs and names the one in
    its way; and webmail's own code can be read."""
    mailbox(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await on_filters(pilot, app)
        # Each row's number and name: "3  on !  newsletters  From has ...".
        listed = re.findall(
            r"^ (\d+) +(?:on|off)(?: !)? +(\S+)", text(app), re.MULTILINE
        )

        assert listed == [
            (str(number), item["name"])
            for number, item in enumerate(with_big()["filters"], 1)
        ]

        said = {}

        for name in app.screen.names:
            await settle(pilot, lambda n=name: showing(app) == n)
            said[name] = " ".join(" ".join(pane(app)).split())
            await pilot.press("down")

        assert "Move it to INBOX.Lists.GitHub" in said["github"]
        assert "Later filters don't see the mail" in said["github"]
        assert "Later filters don't see" not in said["amazon"]
        assert [name for name in said if "Never runs" in said[name]] == [
            "newsletters"
        ]
        # Webmail's, which mailctl has no words for, is shown as its code.
        assert "if size :over 10M" in said["big-mail"]

        await pilot.press("g", "exclamation_mark")
        await settle(pilot, lambda: showing(app) == "newsletters")

        assert 'Never runs. Filter 2 "all-lists" takes all' in words(app)

    assert only_looked(scene)


# ############################################################################
# Find a message and read it
# ############################################################################


# ----------------------------------------------------------------------------
async def test_find_a_message_and_read_it(scene):
    """The folder listed whole, then searched by sender, then by subject;
    a folder that is not there said so, the results kept; the message
    opened and read, its attachment named; and put back to unread, the
    one trace that reading leaves."""
    mailbox(scene, found=[LIST])
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await look_for(pilot, app, scene)

        assert "filter" not in scene.params("mail.search")[-1]
        assert uids(app) == list(MAIL)

        await look_for(pilot, app, scene, *"github")

        assert terms(scene) == [("From", "github")]
        assert uids(app) == [LIST]

        await pilot.press("escape")
        await settle(pilot, lambda: uids(app) == list(MAIL))
        await reads(pilot, app, SHOP)
        # Past From's Remove and the next row's header, to its text.
        await look_for(pilot, app, scene, "tab", "tab", "tab", *"issue")

        assert terms(scene) == [("Subject", "issue")]
        assert uids(app) == [LIST]

        refuse_next(
            scene,
            "mail.search",
            "no folder named 'INBOX.Lits'",
            "no_such_folder",
        )
        await find(pilot, app, folder="INBOX.Lits")
        _heading, said = await error_popup(pilot, app)

        assert said[0] == "mailctl refused: no folder named 'INBOX.Lits'"

        await pilot.press("escape")
        await reads(pilot, app, LIST)

        assert uids(app) == [LIST]
        assert state(app, LIST) == UNREAD

        await pilot.press("enter")
        await settle(pilot, lambda: state(app, LIST) == READ)

        assert "From: GitHub <noreply@github.com>" in words(app)
        assert "Attached: 'log.txt' (12 bytes)" in words(app)
        assert shown(app, "#body").splitlines()[-2:] == [
            "Body of 41",
            "and its second line",
        ]

        await pilot.press("U")
        await settle(pilot, lambda: state(app, LIST) == UNREAD)
        await idle(pilot, app)
        await pilot.press("escape")
        await settle(
            pilot, lambda: app.focused is app.screen.query_one(DataTable)
        )

    assert [
        (each["uids"], each["read"]) for each in scene.params("mail.mark.plan")
    ] == [([LIST], True), ([LIST], False)]
    assert carried_out(scene) == ["mail.mark.execute"] * 2


# ############################################################################
# File a mailing list into its own folder
# ############################################################################


# ----------------------------------------------------------------------------
async def test_file_a_mailing_list_into_its_own_folder(scene):
    """From the list's own message: a filter filled in from it, a folder
    that is not there yet, what would change, the save with its backup; then
    applied to the mail already here, which leaves the inbox; and the new
    filter in the list, after the others."""
    folder = "INBOX.Repo"
    moves = {**PLAN["plan"]["actions"], "fileinto": folder, "flags": []}
    created = {
        **PLAN["plan"]["folder"],
        "requested": folder,
        "folder": folder,
    }
    events = copy.deepcopy(EVENTS)
    events[1]["event"]["folder"] = folder
    applying = apply_plan(1, actions=moves)
    applying["plan"]["mail"]["destination"] = folder
    applied = copy.deepcopy(APPLIED)
    applied["result"] |= {"destination": folder, "moved": 1}
    mailbox(
        scene,
        like=LIKE,
        plan=plan_of("repo", LIKE["criteria"], actions=moves, folder=created),
        events=events,
        result=saved_as("repo"),
        filters_after=and_one_more(
            made(
                7,
                "repo",
                [("List-Id", "repo.github.com")],
                [("file", folder)],
            )
        ),
        apply_plans=[applying],
        apply_result=applied,
        apply_takes=[LIST],
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await pilot.press("down")
        await reads(pilot, app, LIST)
        await pilot.press("enter")
        await settle(pilot, lambda: state(app, LIST) == READ)
        await idle(pilot, app)
        await filter_like(pilot, app, "repo")
        await put_folder(pilot, app, folder)
        await plan_shown(pilot, app)

        assert f"The folder '{folder}' will be created" in words(app)

        await save(pilot, app)

        assert "Saved. Filter 'repo' is on the mail server" in words(app)
        assert "/backups/managesieve-1.sieve" in words(app)
        assert "Mail already in the mailbox has not been touched." in words(
            app
        )

        await pilot.press("enter")
        await reach(pilot, app, ApplyScreen)
        await pilot.press("enter")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.PLANNED)

        assert f"Applying moves it to '{folder}'." in words(app)

        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == ApplyScreen.DONE)

        assert f"moved from 'INBOX' to '{folder}'" in words(app)

        await pilot.press("enter")
        await reach(pilot, app, MailScreen)
        await settle(pilot, lambda: uids(app) == [SHOP, BOSS])
        await idle(pilot, app)
        await on_filters(pilot, app)

        assert app.screen.names == [
            *(item["name"] for item in with_big()["filters"]),
            "repo",
        ]

    assert scene.params("mail.search")[1]["like"]["uid"] == LIST
    assert scene.params("filter.add.plan") == [
        {
            "name": "repo",
            "filter": LIKE_SENT,
            "actions": {"move_to": folder},
            "create_folder": True,
        }
    ]
    assert scene.params("filter.apply.plan") == [
        {"name": "repo", "folder": "INBOX"}
    ]
    assert carried_out(scene) == [
        "mail.mark.execute",
        "filter.add.execute",
        "filter.apply.execute",
    ]


# ############################################################################
# Quiet a noisy sender
# ############################################################################


# ----------------------------------------------------------------------------
async def test_quiet_a_noisy_sender(scene):
    """Found by its sender, a message starts a filter on that sender which
    marks its mail read as it arrives and moves nothing: the plan and the
    save say so, and the filter is in the list."""
    criteria = {
        "match": "any",
        "compare": "contains",
        "terms": [{"header": "From", "value": "deals@shop.example"}],
    }
    mailbox(
        scene,
        found=[SHOP],
        like={"version": 1, "criteria": criteria},
        plan=plan_of(
            "quiet",
            criteria,
            actions={**PLAN["plan"]["actions"], "fileinto": None},
            folder=None,
        ),
        events=[EVENTS[0], EVENTS[2]],
        result=saved_as("quiet"),
        filters_after=and_one_more(
            made(
                7,
                "quiet",
                [("From", "deals@shop.example")],
                [("flag", "\\Seen")],
                stops=False,
            )
        ),
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await look_for(pilot, app, scene, *"shop")
        await reads(pilot, app, SHOP)
        await filter_like(pilot, app, "quiet")
        await tick(pilot, app, "#mark_read")
        await plan_shown(pilot, app)

        assert "When From contains 'deals@shop.example'" in words(app)
        assert "Then mark it read" in words(app)
        assert "move it" not in words(app)

        await save(pilot, app)

        assert "dealt with as it arrives: mark it read." in words(app)

        await pilot.press("escape")
        await reads(pilot, app, SHOP)
        await on_filters(pilot, app)
        await pilot.press("G")
        await settle(pilot, lambda: showing(app) == "quiet")

        assert "Mark it read" in " ".join(" ".join(pane(app)).split())

    assert scene.params("filter.add.plan") == [
        {
            "name": "quiet",
            "filter": {"version": 1, "criteria": criteria},
            "actions": {"mark_read": True},
        }
    ]
    assert carried_out(scene) == ["filter.add.execute"]


# ############################################################################
# Change my mind
# ############################################################################


# ----------------------------------------------------------------------------
async def test_backing_out_of_a_new_filter_saves_nothing(scene):
    """Escape on the form filled in, then on what would change: back on the
    message, the filters as they were, and nothing carried out."""
    mailbox(scene, plan=plan_of("repo", LIKE["criteria"]))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await pilot.press("down")
        await reads(pilot, app, LIST)
        await filter_like(pilot, app, "repo")
        await tick(pilot, app, "#mark_read")
        await pilot.press("escape")
        await reads(pilot, app, LIST)

        assert scene.params("filter.add.plan") == []

        await filter_like(pilot, app, "repo")
        await tick(pilot, app, "#mark_read")
        await plan_shown(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, AddScreen)
        await pilot.press("escape")
        await reads(pilot, app, LIST)
        await on_filters(pilot, app)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: len(scene.params("filter.list")) == 2)
        await settle(pilot, lambda: not app.screen.busy)

        assert app.screen.names == [
            item["name"] for item in with_big()["filters"]
        ]

    assert scene.params("plan.discard") == [{"plan_id": "p-1"}]
    assert carried_out(scene) == []


# ----------------------------------------------------------------------------
async def test_a_save_after_the_filters_changed_elsewhere_is_planned_again(
    scene,
):
    """The filters changed in webmail while the plan was up: the save is
    refused in mailctl's words, and the way it names, Enter and then
    Ctrl+S, saves against what is there now."""
    mailbox(
        scene,
        plan=plan_of("repo", LIKE["criteria"]),
        result=saved_as("repo"),
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await reads(pilot, app, SHOP)
        await filter_like(pilot, app, "repo")
        await tick(pilot, app, "#mark_read")
        await plan_shown(pilot, app)
        refuse_next(
            scene, "filter.add.execute", SET_CHANGED, "filterset_changed"
        )
        await pilot.press("y")
        await reach(pilot, app, SetChangedScreen)

        assert "nothing was sent" in words(app)

        await pilot.press("escape")
        await reach(pilot, app, PlanScreen)

        assert "Saved" not in shown(app, "#plan-title")

        await pilot.press("enter")
        await reach(pilot, app, AddScreen)
        await plan_shown(pilot, app)
        await save(pilot, app)

        assert "Saved. Filter 'repo' is on the mail server" in words(app)

    first, second = scene.params("filter.add.plan")

    assert first == second
    assert carried_out(scene) == ["filter.add.execute"] * 2


# ----------------------------------------------------------------------------
async def test_a_filter_is_turned_off_and_on_and_removed(scene):
    """Each asks first, and Escape there leaves the filter be; ``y`` then
    turns it off, turns it on again, and removes it."""
    mailbox(scene)
    app = scene.app()

    async def ask(key: str, answer: str) -> None:
        await pilot.press(key)
        await reach(pilot, app, ChangeScreen)
        await pilot.press(answer)
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: not app.screen.busy)

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        names = list(app.screen.names)

        for key in ("t", "delete"):
            await ask(key, "escape")

        assert states(app)["github"] == "on"
        assert app.screen.names == names
        assert carried_out(scene) == []

        await ask("t", "y")
        await settle(pilot, lambda: states(app)["github"] == "off")
        await ask("t", "y")
        await settle(pilot, lambda: states(app)["github"] == "on")
        await ask("delete", "y")
        await settle(pilot, lambda: app.screen.names == names[1:])

    assert carried_out(scene) == [
        "filter.disable.execute",
        "filter.enable.execute",
        "filter.remove.execute",
    ]


# ----------------------------------------------------------------------------
async def test_a_filter_is_edited_and_renamed(scene):
    """The form opens on the filter as it is; Escape there changes nothing;
    then what it looks for and its name are changed, asked about as the
    two changes they are, and saved, and the list has the new name in the
    old one's place."""
    mailbox(
        scene,
        filters=EDITABLE,
        plan=EDIT_PLAN,
        rename_plan=RENAME_PLAN,
        rename_result=RENAME_RESULT,
        filters_after=RENAMED,
    )
    app = scene.app()

    async def edit(looks_for: str) -> None:
        await pilot.press("e")
        await reach(pilot, app, AddScreen)
        # The form opens on the text it looks for, selected.
        await pilot.press(*looks_for)

    async with app.run_test(size=SMALL) as pilot:
        await on_filters(pilot, app)
        await edit("@wrong.example")
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)

        assert scene.params("filter.add.plan") == []

        await edit("@other.example")
        app.screen.query_one("#name").focus()
        await pilot.press("b")
        await plan_shown(pilot, app)

        assert "Rename 'all-lists' to 'b' and save the changes?" in words(app)

        await save(pilot, app)
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)
        await settle(pilot, lambda: app.screen.names == ["b", "announce"])

    last = scene.params("filter.add.plan")[-1]

    assert last["filter"]["criteria"]["terms"] == [
        {"header": "To", "value": "@other.example"}
    ]
    assert (last["name"], last["replace"]) == ("b", True)
    assert scene.params("filter.rename.plan") == [
        {"name": "all-lists", "new_name": "b"}
    ]
    assert carried_out(scene) == [
        "filter.rename.execute",
        "filter.add.execute",
    ]
