"""Applying a saved filter to the mail already delivered (#524, #584).

The filter acts by its name, as the server holds it: where to look, then
``filter.apply.plan``'s counts and the first messages, then a decision that
starts on Back and needs ``y``, then ``filter.apply.execute``. A plan that
deletes mail for good asks for the count to be typed, then a capital ``Y``
(#632). Nothing moves until the plan has been shown, and Enter alone never
carries it out (#584 D7).
"""

from datetime import datetime
from typing import ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from . import render, retry
from .client import ApiError, ApiGone
from .frame import Framed
from .offer import APPLY, FILTERS, MAIL, bindings, command, key_words
from .popup import CeilingScreen
from .scroll import ScrollPane
from .wait import Stopped, Wait

__all__ = ["ApplyScreen", "FiltersApplyScreen"]


class CountField(Input):
    """How many messages a plan deletes, typed before ``Y`` deletes them.
    ``y`` and ``Y`` are the screen's keys here too, never typed, so ``Y``
    works as soon as the count is in (#632)."""

    SCREEN_KEYS = ("y", "Y")

    # ------------------------------------------------------------------------
    def check_consume_key(self, key: str, character: str | None) -> bool:
        return key not in self.SCREEN_KEYS and super().check_consume_key(
            key, character
        )

    # ------------------------------------------------------------------------
    async def _on_key(self, event: events.Key) -> None:
        if event.key in self.SCREEN_KEYS:
            # Not typed by Input, whose own handler would run next.
            event.prevent_default()


class ApplyScreen(Framed):
    """Apply the filter ``name`` to mail already here, from Mail: where to
    look, the plan, the decision, and what was done."""

    SCREEN = APPLY
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(APPLY)]

    DEFAULT_CSS = """
    ApplyScreen VerticalScroll {
        padding: 0 1;
    }
    ApplyScreen #apply-title {
        text-style: bold;
    }
    ApplyScreen #where {
        height: auto;
        max-height: 5;
        margin-top: 1;
    }
    ApplyScreen #apply-text {
        margin-top: 1;
    }
    ApplyScreen #typed {
        width: 12;
    }
    ApplyScreen #typed-row {
        height: auto;
        padding: 0 1;
    }
    ApplyScreen #typed-row Static {
        width: auto;
        padding: 0 1 0 0;
    }
    ApplyScreen #apply-actions {
        height: auto;
        border-top: solid $primary;
        padding: 0 1;
    }
    ApplyScreen #apply-actions Button {
        margin-right: 2;
    }
    ApplyScreen .hidden {
        display: none;
    }
    """

    # States, in the order an apply goes through them.
    CHOOSE, PLANNING, PLANNED, APPLYING, DONE, FAILED = (
        "choose",
        "planning",
        "planned",
        "applying",
        "done",
        "failed",
    )

    # ------------------------------------------------------------------------
    def __init__(self, name: str):
        super().__init__()
        self.name_applied = name
        self.state = self.CHOOSE
        self.plan: dict = {}
        self.plan_id = ""
        self.asked: dict = {}
        # Once carried out, leaving closes the path, so nothing behind it
        # still says delivered mail is untouched.
        self.executed = False

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with ScrollPane():
            yield Static(
                Text(
                    f"Apply {render.quoted(self.name_applied)} to mail "
                    "already here"
                ),
                id="apply-title",
                markup=False,
            )
            yield OptionList(*self.choices(), id="where")
            yield Static(
                Text(
                    "Look where? This only looks. Nothing changes until "
                    "you confirm on the next screen."
                ),
                id="apply-text",
                markup=False,
            )

        # Outside what scrolls, so a long plan never hides it, nor has the
        # focus on it scroll the plan's first lines away.
        with Horizontal(id="typed-row", classes="hidden"):
            yield Static("", id="typed-label", markup=False)
            yield CountField(id="typed", type="integer")

        with Horizontal(id="apply-actions"):
            yield Button(
                f"Back  {key_words('escape')}", id="apply-back", compact=True
            )
            yield Button("", id="apply-go", compact=True, classes="hidden")

    # ------------------------------------------------------------------------
    def choices(self) -> list[Option]:
        """Where to look: the folder open in Mail, where there is one, the
        default folder, or every folder."""
        found = []
        mail = self.mailctl.mail_screen()
        folder = str((mail.listing if mail else {}).get("folder") or "")

        if folder:
            found.append(
                Option(
                    Text(f"{render.quoted(folder)}, the folder open now"),
                    id=f"folder:{folder}",
                )
            )

        found += [
            Option("The default folder", id="default"),
            Option("Every folder", id="all"),
        ]

        return found

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.query_one("#where", OptionList).focus()
        self.show_prompt("Enter finds the mail there; Esc goes back.")

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action in ("apply", "apply_for_good"):
            return (
                self.state == self.PLANNED
                and self.can_apply()
                and (action == "apply_for_good") is self.discards()
            )

        if action == "raise_limit":
            return self.state == self.PLANNED and bool(
                self.plan.get("over_limit")
            )

        if action == "replan":
            return self.state == self.FAILED and bool(self.asked)

        if action == "back":
            return self.state not in (self.PLANNING, self.APPLYING)

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action in ("apply", "apply_for_good"):
            if self.state != self.PLANNED:
                return "there is no plan to carry out yet."

            if not self.ready():
                return "this plan has nothing to carry out."

            if not self.can_apply():
                return f"type {self.count()} first to confirm deleting."

            if self.discards():
                return "this deletes mail for good, so it takes a capital Y."

            return "this plan deletes nothing; y carries it out."

        if action == "raise_limit":
            return "the plan is within the limit."

        if action == "replan":
            return "there is no plan to make again."

        return None

    # ------------------------------------------------------------------------
    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        event.stop()
        choice = str(event.option.id or "")
        # TODO: #601 - apply_max_messages (simple): mailctl's own
        params: dict = {"name": self.name_applied}

        if choice.startswith("folder:"):
            params["folder"] = choice.removeprefix("folder:")

        elif choice == "all":
            params["all_folders"] = True

        self.make_plan(params)

    # ------------------------------------------------------------------------
    def make_plan(self, params: dict) -> None:
        self.asked = params
        self.set_state(self.PLANNING)
        self.planning(params)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="apply")
    async def planning(self, params: dict) -> None:
        try:
            reply = await self.ask(
                "filter.apply.plan", params, doing="Finding the mail"
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.choose()
            self.failed(
                exc,
                command(FILTERS, "apply").description.rstrip("."),
                "Couldn't find the mail",
                "Enter",
                also=self.how_to_create(exc),
            )

            return

        self.show_status("")
        self.plan_id = str(reply.get("plan_id", ""))
        self.plan = (reply.get("document") or {}).get("plan") or {}
        self.show_plan()

        if self.plan.get("over_limit"):
            self.over_limit(self.count(), self.plan.get("max_messages"))

    # ------------------------------------------------------------------------
    def how_to_create(self, exc: ApiError | ApiGone) -> str:
        """How to make the folder take mail, where ``exc`` says that it
        holds only folders; empty otherwise (#711)."""
        if render.error_code(exc) != render.PARENT_ONLY:
            return ""

        key = key_words(command(MAIL, "screen.new_folder").key or "")

        return (
            f"To create it, go to the folders in Mail, press {key}, and give "
            "its own place and name."
        )

    # ------------------------------------------------------------------------
    def choose(self, words: str = "") -> None:
        """Back to where to look, saying ``words``."""
        self.plan, self.plan_id = {}, ""
        self.set_state(self.CHOOSE)
        self.query_one("#where").remove_class("hidden")
        self.query_one("#typed-row").add_class("hidden")
        self.query_one("#apply-go").add_class("hidden")
        self.say(
            "Look where? This only looks. Nothing changes until you confirm "
            "on the next screen."
        )
        self.query_one("#where", OptionList).focus()
        self.show_prompt("Enter finds the mail there; Esc goes back.")
        self.show_status(words)

    # ------------------------------------------------------------------------
    def show_plan(self) -> None:
        """The plan: the count and what applying does, the first messages,
        and the decision, on Back. One that deletes mail for good asks for
        the count, in the field the focus starts on, since a digit typed
        elsewhere goes to another section; it has no button that deletes,
        for Enter or a click to press."""
        self.set_state(self.PLANNED)
        self.query_one("#where").add_class("hidden")
        self.say("\n".join(render.apply_lines(self.plan, datetime.now())))
        go = self.query_one("#apply-go", Button)
        typed = self.query_one("#typed", Input)
        typed.value = ""

        if self.wanted("apply"):
            go.label = Text(render.apply_button(self.plan))
            go.remove_class("hidden")

        asks = self.ready() and self.discards()
        self.query_one("#typed-row").set_class(not asks, "hidden")

        if asks:
            self.query_one("#typed-label", Static).update(
                Text(f"Type {self.count()} to confirm:")
            )
            typed.focus()

        else:
            self.query_one("#apply-back", Button).focus()

        self.show_prompt(render.apply_prompt(self.plan))

    # ------------------------------------------------------------------------
    def say(self, words: str) -> None:
        self.query_one("#apply-text", Static).update(Text(words))

    # ------------------------------------------------------------------------
    def set_state(self, state: str) -> None:
        self.state = state
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def count(self) -> int:
        return render.apply_count(self.plan)

    # ------------------------------------------------------------------------
    def ready(self) -> bool:
        """Whether the plan changes something and is within the limit."""
        return bool(self.plan.get("changes")) and not self.plan.get(
            "over_limit"
        )

    # ------------------------------------------------------------------------
    def discards(self) -> bool:
        return render.apply_discards(self.plan)

    # ------------------------------------------------------------------------
    def typed_right(self) -> bool:
        return self.query_one("#typed", Input).value.strip() == str(
            self.count()
        )

    # ------------------------------------------------------------------------
    def can_apply(self) -> bool:
        """Whether the plan may be carried out now: it changes something,
        is within the limit, and a delete has had its count typed."""
        return self.ready() and (not self.discards() or self.typed_right())

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.refresh_bindings()

        if self.state == self.PLANNED and self.discards():
            self.show_prompt(
                render.apply_prompt(self.plan, typed=self.typed_right())
            )

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        # Enter alone never carries a plan out (D7).
        event.stop()

    # ------------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()

        if event.button.id == "apply-go":
            if self.wanted("apply"):
                self.action_apply()

            elif reason := self.why("apply"):
                self.show_status(f"Not yet: {reason}")

        elif self.state in (self.PLANNING, self.APPLYING):
            # An Enter typed after y lands here: it neither closes the
            # screen over the apply nor stops it (#591).
            if self.wait is not None:
                self.show_status("Not yet: waiting for mailctl; Esc stops it.")

        elif self.state in (self.DONE,):
            self.close()

        else:
            self.action_back()

    # ------------------------------------------------------------------------
    def over_limit(self, count: int, limit: object) -> None:
        """Say in a popup that ``count`` match, over ``limit``, so nothing
        was changed; its offer raises the limit to ``count`` (#584)."""

        def raised(chosen: str | None) -> None:
            if chosen == "raise":
                self.raise_to(count)

        self.app.push_screen(
            CeilingScreen(
                self.name_applied, count, limit, render.apply_where(self.plan)
            ),
            raised,
        )

    # ------------------------------------------------------------------------
    def action_raise_limit(self) -> None:
        """Plan again with the ceiling at the count; the plan still needs
        its own key."""
        self.raise_to(self.count())

    # ------------------------------------------------------------------------
    def raise_to(self, count: int) -> None:
        self.discard_plan()
        self.make_plan({**self.asked, "max_messages": count})

    # ------------------------------------------------------------------------
    def action_replan(self) -> None:
        self.make_plan(self.asked)

    # ------------------------------------------------------------------------
    def action_apply_for_good(self) -> None:
        self.action_apply()

    # ------------------------------------------------------------------------
    def action_apply(self) -> None:
        self.set_state(self.APPLYING)
        self.query_one("#apply-back").focus()
        self.query_one("#apply-go").add_class("hidden")
        self.query_one("#typed-row").add_class("hidden")
        self.say(
            f"{render.apply_doing(self.plan)} ...\n"
            "What has been changed stays changed if you stop."
        )
        self.applying()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="apply")
    async def applying(self) -> None:
        self.executed = True

        try:
            result = await self.ask(
                "filter.apply.execute",
                {"plan_id": self.plan_id},
                doing=render.apply_doing(self.plan),
                write=True,
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            partway = render.error_code(exc) == render.APPLY_STOPPED
            self.set_state(self.FAILED)
            self.say(
                render.failure(exc)
                if partway
                else f"Nothing was changed: {render.failure(exc)}"
            )
            self.show_prompt(
                "Esc goes back."
                if retry.same_password(exc)
                else "p makes a fresh plan; Esc goes back."
            )

            fields = render.error_fields(exc)

            if render.error_code(exc) == "max_messages" and isinstance(
                fields.get("count"), int
            ):
                # More match now than when it was planned (#584).
                self.over_limit(fields["count"], fields.get("limit"))

            elif partway:
                self.mailctl.show_error(
                    command(FILTERS, "apply").description.rstrip("."),
                    exc,
                    then="p makes a fresh plan, which asks again before "
                    "anything changes.",
                )
                self.show_status(
                    "Stopped part way; some mail may have been changed.",
                    attention=True,
                )

            else:
                self.failed(
                    exc,
                    command(FILTERS, "apply").description.rstrip("."),
                    "Nothing was changed",
                    "p",
                    also=self.how_to_create(exc),
                )

            return

        self.done(result)

    # ------------------------------------------------------------------------
    def done(self, result: object, first: str = "") -> None:
        """What applying did, kept on the notice line; Close goes back to
        where the path began, the folder read again."""
        words = render.applied_words(
            result if isinstance(result, dict) else {}
        )
        self.set_state(self.DONE)
        self.query_one("#apply-title", Static).update(Text("Applied"))
        self.say(f"{first}Done. {words}.")
        self.mailctl.record(f"Done: {words}.")
        back = self.query_one("#apply-back", Button)
        back.label = Text("Close  Enter")
        back.focus()
        self.show_prompt("Enter or Esc closes, and the folder is read again.")

    # ------------------------------------------------------------------------
    def stopped_answer(self, words: str) -> None:
        if self.state == self.APPLYING:
            self.set_state(self.FAILED)
            self.say(words)
            self.show_prompt("Esc goes back.")
            self.show_status(words)

        else:
            self.choose(words)

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        if wait.write:
            self.done(result, "It had already started, so it finished. ")

        elif isinstance(result, dict) and result.get("plan_id"):
            # A plan made after all, and wanted by nobody.
            self.plan_id = str(result["plan_id"])
            self.discard_plan()

    # ------------------------------------------------------------------------
    def discard_plan(self) -> None:
        if self.plan_id:
            self.discarding(self.plan_id)
            self.plan_id = ""

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """One step back: from the plan to where to look, discarding it;
        from where to look, out; once applied, close."""
        if self.state == self.DONE or self.executed:
            self.close()

        elif self.state in (self.PLANNED, self.FAILED):
            self.discard_plan()
            self.choose()

        else:
            self.dismiss()

    # ------------------------------------------------------------------------
    def close(self) -> None:
        self.app.call_later(self.mailctl.applied, self)


class FiltersApplyScreen(ApplyScreen):
    """The same, from the Filters view, for the filter highlighted there."""

    SECTION = "filters"
