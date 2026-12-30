"""The TUI's own words name no provider's terms (CONVENTIONS *What the
user sees is the same for every provider*).

Every screen of the first scope and of the frame is visited (the four
sections, the key map and the command list), and every word on it that
the TUI wrote is collected: labels, statuses, table cells, form options,
the menu bar and every entry of its menus, notices, and what the key
map and the command list name. What the server wrote is left out because it
is shown as it is: the filter set's own text in the diff, and a message's
headers and body. The test data is chosen so that nothing else from the
server holds one of the words, so a hit is the TUI's own.
"""

import copy
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from check_documents import CHECKED, LOST, TESTED, document
from conftest import CAPABILITIES, FILTERS, SIZE, awake, digest, reach, settle
from mailctl_tui import render
from mailctl_tui.about import AboutScreen
from mailctl_tui.account import AccountScreen
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.change import (
    PlaceScreen,
    movement,
    moving,
    removal,
    removing,
    switched,
    switching,
)
from mailctl_tui.checks import (
    CheckScreen,
    ConnectionCheck,
    Report,
    ServersTest,
    connection_rows,
)
from mailctl_tui.client import NO_METHOD, ApiError
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.editor import EmptyTextScreen, KeptFileScreen
from mailctl_tui.find import FindScreen
from mailctl_tui.folders import (
    FolderNameScreen,
    creation,
    creation_for_mail,
    renaming,
)
from mailctl_tui.frame import KeyMapScreen, MenuBar, menu_entries, menus_shown
from mailctl_tui.popup import (
    CeilingScreen,
    ErrorScreen,
    FolderAliasScreen,
    ResetScreen,
    SetChangedScreen,
    error_words,
)
from mailctl_tui.remove import (
    DeleteLimitScreen,
    DeleteScopeScreen,
    DeleteScreen,
    MoveLimitScreen,
    MoveListedScreen,
    MoveListedToScreen,
    MoveScopeScreen,
    MoveScreen,
    Scope,
)
from mailctl_tui.reply import REPLY
from mailctl_tui.replyform import ReplyScreen
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen, PlanScreen
from mailctl_tui.sections import CantEditScreen, FiltersScreen
from mailctl_tui.subfolder import ParentFolder, SubfolderScreen
from reply_support import (
    BO,
    MAILBOX,
    choice,
    form_open,
    over,
    people,
    put,
    question_up,
    replying,
    review,
    reviewed,
    start,
    write,
)
from test_flow import held_message, open_plan, ready, shown
from test_guards import listed
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Input,
    Label,
    RadioButton,
    RichLog,
    Select,
    Static,
)

# The pattern tests/test_neutral_wording.py holds the CLI to: case and
# word edges matter, so a backup's ``.sieve`` suffix, the filter set named
# ``managesieve``, and an extension such as ``imap4flags`` are content, not
# words the TUI chose. CONVENTIONS also keeps *rule* out of the user's
# view, outside a quoted name.
PROVIDER_WORDS = re.compile(
    r"Sieve|IMAP|MXroute|MXRoute|Roundcube|CHECKSCRIPT|fileinto|Exim"
    r"|DirectAdmin|\bscripts?\b|(?<![.\w])(?:sieve|imap)\b|\b[Rr]ules?\b"
)

# Shown as the server wrote them, or as the API's process wrote them.
SERVERS_OWN = {"diff", "headers", "body", "stderr"}

ALERT = {
    "version": 2,
    "alert": {"channel": "mail", "kind": "alert", "text": "Quota at 95%"},
}


# ----------------------------------------------------------------------------
def words_on(screen) -> list[str]:
    """Every piece of text the TUI put on ``screen``, and its keys."""
    found = []

    for widget in screen.walk_children(with_self=False):
        if widget.id in SERVERS_OWN:
            continue

        if isinstance(widget, Report):
            # The rows mailctl's API wrote, or that name its settings, are
            # left out (#527, D6).
            found += [row.words for row in widget.rows if not row.api]

        elif isinstance(widget, Button | Checkbox | RadioButton):
            found.append(str(widget.label))

        elif isinstance(widget, Static | Label):
            found.append(str(widget.render()))

        elif isinstance(widget, Input):
            found += [widget.placeholder, widget.value]

        elif isinstance(widget, Select):
            found += [str(prompt) for prompt, _value in widget._options]

        elif isinstance(widget, DataTable):
            found += [str(column.label) for column in widget.columns.values()]
            found += [
                str(cell)
                for row in range(widget.row_count)
                for cell in widget.get_row_at(row)
            ]

        elif isinstance(widget, RichLog):
            found += [line.text for line in widget.lines]

        elif isinstance(widget, MenuBar):
            # The bar, and every entry of every menu on it (#584).
            found.append(str(widget.render()))
            found += [
                entry.command.description
                for name in menus_shown(screen.app, screen)
                for entry in menu_entries(screen.app, screen, name)
            ]

    return found + [
        binding.description
        for binding in [*screen.BINDINGS, *screen.app.BINDINGS]
    ]


# ----------------------------------------------------------------------------
def delete_plan(**changes) -> dict:
    """A ``mail.delete.plan``'s plan, moving two messages to the trash."""
    return {
        "folder": "INBOX",
        "destination": "Trash",
        "discard": False,
        "in_trash": False,
        "count": 2,
        "messages": [{"from": "Boss <boss@example.com>", "subject": "Lunch"}],
        **changes,
    }


# ----------------------------------------------------------------------------
async def about_answer() -> dict:
    """An API's ``version`` document, its library's name made up."""
    return {
        "version": 2,
        "mailctl": "9.8.7",
        "commit": None,
        "python": "3.99.1",
        "libraries": [{"name": "stublib", "version": "1.2.3"}],
        "protocol": 1,
        "json_version": 2,
    }


# ----------------------------------------------------------------------------
async def about_too_old() -> dict:
    raise ApiError(NO_METHOD, "no method")


# ----------------------------------------------------------------------------
def filter_changes() -> dict:
    """Every question asked before a filter is changed, and the place to
    move one to, with all a plan may add to them (#521)."""
    on = FILTERS["filters"][0]
    off = FILTERS["filters"][1]
    also = {
        "diff": {"reformats": True},
        "filterset": "managesieve",
        "active": "other",
        "activate": True,
    }
    named = {"broad": "all-lists", "narrow": "all-lists"}
    move = {
        "filter": "all-lists",
        "from_position": 2,
        "to_position": 1,
        "count": 2,
    }

    return {
        "turn off": switched(
            switching(on), {"filter": "all-lists", "enable": False}, on
        ),
        "turn on": switched(
            switching(off), {"filter": "announce", "enable": True, **also}, off
        ),
        "remove a filter": removal(removing(on), {"filter": "all-lists"}, on),
        "place": PlaceScreen([("all-lists", False), ("announce", True)], 0, 0),
        "move a filter, nothing found": movement(moving(on), move, on),
        **{
            f"move a filter, {certainty}": movement(
                moving(on),
                {
                    **move,
                    "placement": {
                        each: [{**named, "certainty": certainty}]
                        for each in ("dead_on_arrival", "starves")
                    },
                },
                on,
            )
            for certainty in ("certain", "possible")
        },
    }


# ----------------------------------------------------------------------------
def folder_changes() -> dict:
    """The naming popup and the question for a folder's create and rename
    (#526), as mailctl plans each."""
    document = {
        "delimiter": ".",
        "prefix": "",
        "folders": [{"name": "Lists"}, {"name": "Lists.GitHub"}],
    }
    alias = {
        "name": "Spam",
        "role": "junk",
        "reference": "https://docs.example.com/folders.html",
        "notice": True,
    }
    create = {"folder": {"folder": "Lists.New"}, "alias": alias}
    rename = {
        "old": "Lists",
        "new": "Spam",
        "folders": [{}, {}, {}],
        "filters": [{"filter": "github"}],
        "diff": None,
        "filterset": "managesieve",
        "active": None,
        "activate": True,
    }

    return {
        **{
            f"name a folder, {state}": FolderNameScreen(
                {**document, "prefix": prefix}, parent, name, old
            )
            for state, prefix, parent, name, old in (
                ("new", "", "Lists", "New", ""),
                ("no name", "", "", "", ""),
                ("no prefix", None, "", "New", ""),
                ("there", "", "Lists", "GitHub", ""),
                ("capitals", "", "Lists", "github", ""),
                ("separator", "", "Lists", "a.b", ""),
                ("rename", "", "Lists", "GitHub", "Lists.GitHub"),
            )
        },
        "create a folder": creation(
            {**create, "missing_parents": ["Lists"]}, "New", True
        ),
        "create a folder to move mail to": creation_for_mail(
            create, "Move to folder", moves=True
        ),
        "rename a folder": renaming(rename, "Junk"),
        "rename a folder, re-indented": renaming(
            {**rename, "diff": {"reformats": True}}, ""
        ),
        "rename a folder, the server's name": renaming(
            {**rename, "filters": [], "folders": [{}], "alias": alias}, ""
        ),
    }


# ----------------------------------------------------------------------------
def popups() -> dict:
    """Each popup but can't-edit's, built as the code that opens it
    builds it, a refusal and a failed connection for the error popup's
    two wordings (#584)."""
    refused = ApiError(1, "no", {"error": {"message": "no", "code": "x"}})
    lost = ApiError(
        1,
        "cannot reach mail.example.com:993",
        {
            "error": {
                "message": "cannot reach mail.example.com:993",
                "code": "connection_failed",
            }
        },
    )

    return {
        "over the limit": CeilingScreen("github", 612, 500, "in 'INBOX'"),
        "set changed": SetChangedScreen("Can't save 'github': it changed"),
        "reset an edit": ResetScreen("github"),
        "reset a new filter": ResetScreen(None),
        "folder name": FolderAliasScreen(
            "INBOX.Spam",
            {
                "name": "Spam",
                "role": "junk",
                "reference": "https://docs.example.com/folders.html",
                "notice": True,
            },
        ),
        "delete for good": DeleteScreen(delete_plan(discard=True)),
        "delete in the trash": DeleteScreen(
            delete_plan(discard=True, in_trash=True, folder="Trash")
        ),
        "delete all": DeleteScreen(delete_plan(), listed=True),
        "delete all for good": DeleteScreen(
            delete_plan(discard=True), listed=True
        ),
        **{
            f"delete listed or all, {name}": DeleteScopeScreen(
                Scope("d-1", delete_plan(discard=discard), 430, limit),
                Scope("d-2", delete_plan(discard=discard), 0, 500),
                search,
            )
            for name, discard, limit, search in (
                ("a search", False, None, True),
                ("a folder", False, None, False),
                ("for good", True, None, True),
                ("both over the limit", False, 500, True),
            )
        },
        "delete over the limit": DeleteLimitScreen(612, 500),
        "move": MoveScreen(
            {"from": "Boss", "subject": "Lunch"},
            "INBOX",
            (["INBOX", "Trash"], ["Lists"]),
        ),
        "about": AboutScreen(about_answer),
        "about, too old": AboutScreen(about_too_old),
        "move, typed": MoveScreen({}, "INBOX", None),
        "move all to": MoveListedToScreen(20, "INBOX", (["Trash"], [])),
        "move all to, typed": MoveListedToScreen(20, "INBOX", None),
        "move all": MoveListedScreen(delete_plan()),
        "move over the limit": MoveLimitScreen(612, 500),
        **{
            f"move listed or all, {name}": MoveScopeScreen(
                Scope("d-1", delete_plan(), 430, limit),
                Scope("d-2", delete_plan(), 0, 500),
                search,
            )
            for name, limit, search in (
                ("a search", None, True),
                ("a folder", None, False),
                ("both over the limit", 500, True),
            )
        },
        **{
            f"subfolder, {state}": SubfolderScreen(
                {"delimiter": ".", "folders": [{"name": "Lists.GitHub"}]},
                parent,
                name,
            )
            for state, parent, name in (
                ("no parent", "", ""),
                ("no name", "Lists", ""),
                ("separator", "Lists", "a.b"),
                ("new", "Lists", "a"),
                ("there", "Lists", "GitHub"),
                ("capitals", "Lists", "github"),
            )
        },
        **folder_changes(),
        "check, just opened": ConnectionCheck(),
        "test, just opened": ServersTest(),
        "refused": ErrorScreen("Read the folders", *error_words(refused)),
        **filter_changes(),
        "find": FindScreen({}, (["INBOX"], ["Lists"])),
        "no connection": ErrorScreen(
            "Read the folders", *error_words(lost, "Ctrl+R")
        ),
    }


# ----------------------------------------------------------------------------
async def close_popup(pilot, popup) -> None:
    """Escape out of ``popup``: twice where New subfolder opened its list,
    since the first closes only the list (#634)."""
    if isinstance(popup, SubfolderScreen) and popup.chosen() is None:
        parent = popup.query_one(ParentFolder)
        await settle(pilot, lambda: parent.expanded)
        await pilot.press("escape")
        await settle(pilot, lambda: not parent.expanded)

    await pilot.press("escape")


# ----------------------------------------------------------------------------
def provider_words(texts: list[str]) -> list[str]:
    return [text for text in texts if PROVIDER_WORDS.search(text)]


# ----------------------------------------------------------------------------
async def collect(scene) -> dict[str, list[str]]:
    """The words on each screen of the first scope, by screen, and the
    notices shown on the way. The first filter is one mailctl can read
    back, so the pane's own words are read too; the second is not, so
    the can't-edit popup is (#584)."""
    filters = copy.deepcopy(FILTERS)
    filters["filters"][0]["document"] = {
        "filter": {
            "version": 1,
            "criteria": {
                "match": "any",
                "compare": "contains",
                "terms": [{"header": "To", "value": "@lists.example.com"}],
            },
        },
        "actions": {"stop": True},
    }
    scene.flow(
        filters=filters,
        capabilities={**CAPABILITIES, "mark": True},
        config_test=CHECKED,
        server_test=TESTED,
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await open_plan(pilot, app)
        names = ("search", "add", "plan")
        seen = {
            name: words_on(screen)
            for name, screen in zip(names, app.screen_stack, strict=True)
        }

        await pilot.press("y")
        await settle(pilot, lambda: app.screen.state == PlanScreen.SAVED)
        seen["saved"] = words_on(app.screen)
        seen["notices"] = [
            str(notice.message) for notice in app._notifications
        ]

        for key, name in (
            ("2", "filters"),
            ("3", "account"),
        ):
            await pilot.press(key)
            await settle(pilot, lambda name=name: app.current_mode == name)
            await pilot.pause(0.2)
            seen[name] = words_on(app.screen)

        # One filter read whole under the list (#584): every filter of the
        # scene, stepped through with Right from the pane.
        await pilot.press("2", "enter")
        await pilot.pause(0.2)
        seen["filter view"] = words_on(app.screen)
        await pilot.press("right")
        await pilot.pause(0.2)
        seen["filter view"] += words_on(app.screen)
        # Why it cannot be edited, in its popup (#584).
        await pilot.press("e")
        await reach(pilot, app, CantEditScreen)
        seen["can't edit"] = words_on(app.screen)
        await pilot.press("escape")
        await reach(pilot, app, FiltersScreen)

        # The other popups (#584), each as its own code words it.
        for name, popup in popups().items():
            app.push_screen(popup)
            await reach(pilot, app, type(popup))
            seen[name] = words_on(app.screen)
            await close_popup(pilot, popup)
            await reach(pilot, app, FiltersScreen)

        # Both checks (#527), and a check that failed.
        for action, name in (
            ("check_connection", "check"),
            ("test_servers", "test"),
        ):
            app.open_check(action)
            await reach(pilot, app, CheckScreen)
            await settle(pilot, lambda: not app.screen.running)
            seen[name] = words_on(app.screen)

            if name == "check":
                failed = connection_rows(document(mail=LOST))
                app.screen.answered(failed, True)
                seen["check, failed"] = words_on(app.screen)

            await pilot.press("escape")
            await reach(pilot, app, FiltersScreen)

        await pilot.press("escape")

        await pilot.press("2", "?")
        await reach(pilot, app, KeyMapScreen)
        seen["keys"] = words_on(app.screen)
        await pilot.press("escape")
        await pilot.pause(0.2)
        seen["commands"] = await listed(pilot, app)

    return seen


# ----------------------------------------------------------------------------
async def collect_replies(scene) -> dict[str, list[str]]:
    """The words of a reply (#540): the form with each hint and refusal,
    the review with every caution, each outcome, each question, the prompt
    during a send, and Account's addresses."""
    seen: dict[str, list[str]] = {}
    documented = ("allowed", "needs_host_setting", "not_allowed", "")
    choices = [
        choice(
            f"a{number}@example.org",
            documented=each or "undocumented",
            configured=False,
            header="Delivered-To",
        )
        for number, each in enumerate(documented)
    ]
    gone = people("gone@example.org")
    given = start(
        from_choices=[*choices, MAILBOX],
        to=people("orders@elsewhere.example"),
        others=[BO],
        others_left_out=gone,
        unreadable=["b@d@d"],
        others_unreadable=["w@r@se"],
        reply_to_unreadable=True,
    )
    error = {"message": "no, sorry", "code": "send_refused"}
    part = {"error": error}
    sends = [
        [{"error": error, "sent": None}],
        [{"error": error | {"code": "connection_failed"}, "sent": False}],
        [{"error": error | {"code": "auth_failed"}, "sent": False}],
        [{"error": error | {"code": "sender_refused"}, "sent": False}],
        [{"error": error, "sent": True}],
    ]
    replying(
        scene,
        given,
        sends=sends,
        account={
            "user": "you@example.com",
            "host": "mail.example.com",
            "sending": {"addresses": [*choices, MAILBOX], "error": None},
        },
        reply_plan={
            "only_to_self": True,
            "copy": {"folder": None, "reason": "no_sent_folder"},
            "answered": {"reason": "mark_unsupported"},
            "left_out": gone,
        },
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await form_open(pilot, app, "R")

        for each in choices:
            form.query_one("#from").value = each["address"]
            await pilot.pause()
            seen[f"reply form, {each['documented']}"] = words_on(form)

        await write(pilot, app, "Hello")
        await put(pilot, app, "to", "broken")
        await put(pilot, app, "cc", "broken")
        await pilot.press("ctrl+s")
        await settle(pilot, lambda: "cc" in form.refused)
        seen["reply form, refused"] = words_on(form)
        await put(pilot, app, "to", "orders@elsewhere.example")
        await put(pilot, app, "cc", "bo@shop.example")
        await review(pilot, app)
        seen["reply review"] = words_on(app.screen)

        for number, _steps in enumerate(sends):
            await pilot.press("Y" if number else "y")
            await over(pilot, app)
            seen[f"reply outcome {number}"] = words_on(app.screen)
            await pilot.press("escape")

            if number < len(sends) - 1:
                await reach(pilot, app, ReplyScreen)
                await review(pilot, app)

        await reach(pilot, app, MailScreen)
        await pilot.press("3")
        await settle(pilot, lambda: app.current_mode == "account")
        await pilot.pause(0.2)
        seen["account, addresses"] = words_on(app.screen)

        for name, popup in {
            "discard a reply": KeepScreen("Keep this reply?", "It is lost."),
            "empty text": EmptyTextScreen(),
            "kept file": KeptFileScreen("Not text.", Path("/a/b.txt")),
        }.items():
            app.push_screen(popup)
            await reach(pilot, app, type(popup))
            seen[name] = words_on(app.screen)
            await close_popup(pilot, popup)

    nothing_kept = {
        "copy": {"kept": None, **part},
        "answered": {"marked": None, **part},
    }

    for name, steps in (
        ("before", ["prompt"]),
        ("after", ["sent", "prompt", {"result": nothing_kept}]),
    ):
        replying(
            scene,
            sends=[steps],
            password_sha256=digest("x"),
            password_on=[],
        )
        app: Any = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            screen = await reviewed(pilot, app)
            await pilot.press("y")
            await reach(pilot, app, PasswordScreen)
            seen[f"password {name}"] = words_on(app.screen)
            seen[f"sending {name}"] = words_on(screen)
            await app.action_quit_now()
            await question_up(pilot, app, QuitScreen)
            seen[f"quit {name}"] = words_on(app.screen)
            await pilot.press("n")
            await reach(pilot, app, PasswordScreen)
            await pilot.press("escape")
            await over(pilot, app)
            seen[f"outcome {name}"] = words_on(app.screen)

    return seen


# ----------------------------------------------------------------------------
async def collect_waits(scene) -> dict[str, list[str]]:
    """The words of section 3.10's screens (#514): a wait and its stop, an
    alert on the notice line and Account, the password asked again after a
    refusal, a first run, and "mailctl stopped"."""
    seen: dict[str, list[str]] = {}
    scene.flow(hold="mail.view", alerts=[ALERT], alerts_on="mail.search")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await held_message(pilot, app, scene)
        await settle(pilot, lambda: "Esc stops it" in shown(app, "#status"))
        seen["waiting"] = words_on(app.screen)
        await pilot.press("escape")
        await settle(pilot, lambda: "Stopped;" in shown(app, "Notice"))
        seen["stopped"] = words_on(app.screen)
        await pilot.press("3")
        await reach(pilot, app, AccountScreen)
        await pilot.pause(0.2)
        seen["alerts"] = words_on(app.screen)

    scene.write(
        capabilities={}, filters=FILTERS, password_sha256=digest("right")
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, PasswordScreen)
        await pilot.press(*"wrong", "enter")
        await settle(pilot, lambda: bool(app.screen.query("#refused")))
        seen["password"] = words_on(app.screen)

    scene.flow(
        refuse="filter.list",
        refusal_code="missing_settings",
        refusal_message="missing required setting(s): host",
        refusal_fields={"settings": ["host"], "config": "/c/config.toml"},
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await reach(pilot, app, AccountScreen)
        seen["first run"] = words_on(app.screen)

    scene.flow(die_on="mail.search", die_said="it broke")
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await ready(pilot, app)
        app.screen.search({})
        await awake(pilot, app, StoppedScreen)
        seen["mailctl stopped"] = words_on(app.screen)

    return seen


# ----------------------------------------------------------------------------
async def test_no_screen_uses_a_providers_words(scene):
    seen = await collect(scene)

    assert {name: provider_words(texts) for name, texts in seen.items()} == {
        name: [] for name in seen
    }


# ----------------------------------------------------------------------------
async def test_no_word_of_a_reply_is_a_providers(scene, monkeypatch):
    """Break: put a provider's word in any text of the reply's screens; the
    second walk plants one."""
    seen = await collect_replies(scene)
    said = {name: provider_words(texts) for name, texts in seen.items()}
    assert {name: each for name, each in said.items() if each} == {}
    monkeypatch.setattr(
        ReplyScreen,
        "KIND",
        replace(REPLY, kept="Kept, as Roundcube does."),
    )
    seen = await collect_replies(scene)
    assert provider_words(seen["reply outcome 0"])


# ----------------------------------------------------------------------------
async def test_no_wait_alert_or_stop_uses_a_providers_words(scene):
    """R22 on section 3.10's screens (#514)."""
    seen = await collect_waits(scene)

    assert {name: provider_words(texts) for name, texts in seen.items()} == {
        name: [] for name in seen
    }


# ----------------------------------------------------------------------------
async def test_the_walk_reaches_the_words_of_section_3_10(scene):
    """Each of those screens' walks finds its own words, so a clean result
    means they were read."""
    seen = await collect_waits(scene)
    joined = {name: "\n".join(texts) for name, texts in seen.items()}

    assert "Esc stops it" in joined["waiting"]
    assert "Stop" in seen["waiting"]
    assert "Stopped; nothing was changed." in joined["stopped"]
    assert "Server alerts this session:" in joined["alerts"]
    assert "Quota at 95%" in joined["alerts"]
    assert "The server refused that password." in joined["password"]
    assert "needs settings before it can connect" in joined["first run"]
    assert "mailctl stopped" in joined["mailctl stopped"]
    assert "Start it again" in joined["mailctl stopped"]


# ----------------------------------------------------------------------------
async def test_the_walk_reaches_every_kind_of_text(scene):
    """Each screen's walk finds words of every kind it holds, so a clean
    result means the words were read: a status, a table's headings, a
    form's labels and options, the footer, the plan, and what saving did."""
    seen = await collect(scene)
    joined = {name: "\n".join(texts) for name, texts in seen.items()}

    assert "Filter set: managesieve" in joined["filters"]
    assert "Later filters" in joined["filter view"]
    assert "Can't edit 'announce':" in joined["can't edit"]
    assert "Go to Mail" in joined["filters"]
    assert "Reload" in joined["filters"]
    assert "me@example.com  F10 menus" in joined["filters"]
    assert "Can't apply 'github'" in joined["over the limit"]
    assert "gives its junk folder" in joined["folder name"]
    assert "plans it again" in joined["set changed"]
    assert "This interface" in joined["about"]
    assert "mailctl       9.8.7" in joined["about"]
    assert "too old to say its version" in joined["about, too old"]
    assert "mailctl refused: no" in joined["refused"]
    assert "The connection failed: cannot reach" in joined["no connection"]
    assert "Do both servers answer?" in joined["account"]
    assert "Check the connection  c" in joined["account"]
    assert "After a delay" in joined["account"]
    assert "At once." in joined["account"]
    assert "Both servers answered." in joined["check"]
    assert "Settings in use" in joined["check"]
    assert "Check again  Ctrl+R" in joined["check"]
    assert "One server did not answer." in joined["check, failed"]
    assert "If the network is fine" in joined["check, failed"]
    assert "Folder separator:  ." in joined["test"]
    assert "Details, for reporting a problem" in joined["test"]
    assert "This screen" in joined["keys"]
    assert "will be its full name" in joined["name a folder, new"]
    assert "you asked for" in joined["create a folder"]
    assert "1 filter puts mail in these folders" in joined["rename a folder"]
    assert "Reload" in joined["commands"]
    assert "Theme: dark" in joined["commands"]
    assert "Subject" in joined["search"]
    assert "Find..." in joined["search"]
    assert "Folder" in joined["find"]
    assert "Other folder..." in joined["find"]
    assert "every one that matches" in joined["find"]
    assert "Clear the search" in joined["find"]
    assert "Empty rows are left out" in joined["find"]
    assert "Filter mail like this message" in joined["search"]
    assert "F10 menus" in joined["search"]
    assert "Mark it read" in joined["add"]
    assert "Move it to" in joined["add"]
    assert "Add a filter" in joined["add"]
    assert "before the filter" in joined["add"]
    assert "never runs" in joined["plan"]
    assert "Save this filter on the mail server?" in joined["plan"]
    assert "Saved on the mail server" in joined["saved"]
    assert "A local backup of the filters" in joined["saved"]


# ----------------------------------------------------------------------------
async def test_a_planted_provider_word_is_caught(scene, monkeypatch):
    """Break the wording of what saving did, and the guard goes red."""
    original = render.saved_lines

    def planted(document, plan, host):
        title, lines = original(document, plan, host)

        return title, [*lines, "The script was uploaded."]

    monkeypatch.setattr(render, "saved_lines", planted)
    seen = await collect(scene)

    # One item per widget, so the planted line arrives inside the result.
    hits = provider_words(seen["saved"])

    assert len(hits) == 1
    assert hits[0].endswith("The script was uploaded.")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    ["the Sieve script", "IMAP", "a rule", "fileinto", "MXroute's"],
)
def test_the_pattern_catches_each_word(text):
    assert provider_words([text]) == [text]


# ----------------------------------------------------------------------------
def test_the_pattern_leaves_the_users_words_and_content_alone():
    allowed = [
        "a filter in filter set 'managesieve'",
        "webmail",
        "Backed up the current filter set to /backups/x-1.sieve",
    ]

    assert provider_words(allowed) == []
