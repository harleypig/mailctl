"""The words of a new message's screens: none is a provider's (N54), and
none speaks of a reply or an original (N74) (#542 - a new message)."""

import re
from dataclasses import replace
from typing import Any

import pytest
from conftest import SIZE, awake, digest, reach, settle
from mailctl_tui import replysend
from mailctl_tui.app import PasswordScreen, StoppedScreen
from mailctl_tui.draftask import KeepScreen
from mailctl_tui.newmessage import MESSAGE, MessageScreen
from mailctl_tui.popup import ErrorScreen
from mailctl_tui.replysend import QuitScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.sections import FiltersScreen
from message_support import (
    ADDRESSES,
    ANN,
    EXECUTE,
    PLAN,
    account,
    back_to_form,
    fill_in,
    message_open,
    message_reviewed,
    message_sent,
    messaging,
)
from reply_support import choice, drawn, over, put, question_up, review, title
from test_message_leaving import ends
from test_reply_send import MAYBE, NOT_SENT, failed, part
from test_wording import provider_words, words_on
from textual.widgets import Select

OF_A_REPLY = re.compile(r"repl(?:y|ies)|original|answered", re.I)

NO_COPY = part("copy", "kept", False)
SENDS = [
    [MAYBE],
    [NOT_SENT],
    [failed("connection_failed", fields={"login_sent": True})],
    [failed("auth_failed")],
    [failed("sender_refused")],
    [failed("recipients_refused", fields={"recipients": [ANN]})],
    [NO_COPY],
]


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def short_rest(monkeypatch) -> None:
    monkeypatch.setattr(replysend, "OUTCOME_REST", 0.05)


# ----------------------------------------------------------------------------
async def collect(scene) -> dict[str, list[str]]:
    """The words of every screen and state a new message has."""
    seen: dict[str, list[str]] = {}
    await collect_form(scene, seen)
    await collect_sending(scene, seen)
    await collect_ends(scene, seen)

    return seen


# ----------------------------------------------------------------------------
async def collect_form(scene, seen: dict[str, list[str]]) -> None:
    """The form, the review with every caution, and each outcome."""
    every = [*ADDRESSES, choice("quiet@example.org", documented="")]
    messaging(
        scene,
        account=account(every),
        sends=SENDS,
        send_plan={"copy": {"folder": None, "reason": "no_sent_folder"}},
    )
    app: Any = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        form = await message_open(pilot, app)

        for each in every:
            form.query_one("#from", Select).value = each["address"]
            await pilot.pause()
            seen[f"form, {each['documented']}"] = words_on(form)

        form.query_one("#from", Select).value = ADDRESSES[2]["address"]

        for name, to, text in (
            ("nobody", "", ""),
            ("no text", ANN, ""),
            ("refused", "broken", "Hello"),
        ):
            await fill_in(pilot, app, to, "broken", "", text)
            await pilot.press("ctrl+s")

            if name == "refused":
                await settle(pilot, lambda: "cc" in form.refused)

            await pilot.pause()
            seen[f"form, {name}"] = [*words_on(form), form.note_words]

        await put(pilot, app, "to", ANN)
        await put(pilot, app, "cc", "")

        for number, _steps in enumerate(SENDS):
            await review(pilot, app)
            seen[f"review {number}"] = words_on(app.screen)

            if number == 1:
                await pilot.press("y")
                await pilot.pause()
                seen["y refused"] = [app.screen.note_words]

            await pilot.press("Y" if number else "y")
            await over(pilot, app)
            seen[f"outcome {number}"] = words_on(app.screen)
            await pilot.press("escape")

            if number < len(SENDS) - 1:
                await reach(pilot, app, MessageScreen)
                await pilot.pause()
                seen[f"form after {number}"] = [
                    *words_on(form),
                    form.note_words,
                ]

        await reach(pilot, app, MailScreen)
        seen["Mail's status line"] = [app.screen.note_words]

    messaging(
        scene,
        account=account(
            [], {"message": "it holds no address", "code": "setting_invalid"}
        ),
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot, lambda: app.folders is not None)
        await pilot.press("c")
        await reach(pilot, app, ErrorScreen)
        seen["the setting"] = words_on(app.screen)

    messaging(
        scene,
        refuse=PLAN,
        refusal_code="setting_invalid",
        refusal_message="it holds no address",
    )
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        await message_open(pilot, app)
        await fill_in(pilot, app)
        await pilot.press("ctrl+s")
        await reach(pilot, app, ErrorScreen)
        await pilot.pause()
        seen["no review"] = [*words_on(app.screen), drawn(app)]


# ----------------------------------------------------------------------------
async def collect_sending(scene, seen: dict[str, list[str]]) -> None:
    """Both prompts, quitting then, and the stopped screen."""
    for name, steps in (
        ("before", ["prompt"]),
        ("after", ["sent", "prompt"]),
    ):
        messaging(
            scene,
            sends=[steps],
            password_sha256=digest("x"),
            password_on=[],
        )
        app: Any = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            screen = await message_reviewed(pilot, app)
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

    messaging(scene, sends=[["hold", NOT_SENT]])
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        await app.run_action("section('filters')")
        await reach(pilot, app, FiltersScreen)
        scene.release()
        await settle(pilot, lambda: "Mail has the rest" in drawn(app))
        seen["another section"] = [drawn(app)]

    messaging(scene, sends=[["hold", "sent", "hold"]], hold_deaf=True)
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: scene.seen().get("held") == EXECUTE)
        await pilot.press("escape")
        await pilot.pause()
        seen["stopping"] = words_on(screen)

    messaging(scene, sends=[["sent", "hold"]])
    app = scene.app()

    async with app.run_test(size=SIZE) as pilot:
        screen = await message_reviewed(pilot, app)
        await pilot.press("y")
        await settle(pilot, lambda: title(screen) != "Sending")
        await pilot.press("escape")
        await pilot.pause()
        seen["can't be stopped"] = [screen.note_words]
        scene.release()
        await over(pilot, app)


# ----------------------------------------------------------------------------
async def collect_ends(scene, seen: dict[str, list[str]]) -> None:
    """The questions, the stopped screen, and what quitting prints."""
    for name, step in (
        ("untried", None),
        ("unsent", NOT_SENT),
        ("maybe", MAYBE),
        ("no copy", NO_COPY),
    ):
        messaging(scene, sends=[[step or "sent"]])
        app: Any = scene.app()

        async with app.run_test(size=SIZE) as pilot:
            if step is None:
                await message_open(pilot, app)
                await fill_in(pilot, app)

            else:
                await message_sent(pilot, app)

            if step is not NO_COPY:
                if step is not None:
                    await back_to_form(pilot, app)

                await pilot.press("escape")
                await question_up(pilot, app, KeepScreen)
                await pilot.pause()
                seen[f"discard, {name}"] = [*words_on(app.screen), drawn(app)]
                await pilot.press("n")
                await reach(pilot, app, MessageScreen)
                await pilot.press("ctrl+q")
                await question_up(pilot, app, QuitScreen)
                seen[f"quit first, {name}"] = words_on(app.screen)
                await pilot.press("n")
                await reach(pilot, app, MessageScreen)
                app.client._process.kill()
                await awake(pilot, app, StoppedScreen)
                seen[f"stopped, {name}"] = words_on(app.screen)

            await pilot.press("ctrl+q")

            if step is not NO_COPY:
                await question_up(pilot, app, QuitScreen)
                seen[f"quit, {name}"] = words_on(app.screen)
                await pilot.press("d")

            await ends(pilot, app)

        seen[f"printed, {name}"] = [app.last_words]


# ----------------------------------------------------------------------------
def of_a_reply(texts: list[str]) -> list[str]:
    return [text for text in texts if OF_A_REPLY.search(text)]


# ----------------------------------------------------------------------------
async def test_the_words_are_a_messages_and_no_providers(scene, monkeypatch):
    """N54 and N74. Break: leave any of the reply's words on a screen; the
    second walk plants one of each on every text a message has of its
    own."""
    seen = await collect(scene)
    wrong = {
        name: [*of_a_reply(texts), *provider_words(texts)]
        for name, texts in seen.items()
    }
    assert {name: each for name, each in wrong.items() if each} == {}

    planted = {
        name: f"{value} (reply {name} Roundcube)"
        for name, value in vars(MESSAGE).items()
        if isinstance(value, str)
        and name
        not in ("plan", "execute", "file", "folder", "ask_first", "draft")
    }
    monkeypatch.setattr(MessageScreen, "KIND", replace(MESSAGE, **planted))
    seen = await collect(scene)
    joined = "\n".join(text for texts in seen.values() for text in texts)
    found = set(re.findall(r"\(reply\s+(\w+)", joined))
    # What quitting prints is worded from the module's own MESSAGE.
    assert set(planted) - found == {"printed_maybe", "printed_no_copy"}
    assert of_a_reply(seen["outcome 0"])
    assert provider_words(seen["password before"])
