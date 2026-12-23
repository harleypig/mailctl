"""Turning a filter on or off, removing it, and moving it in the order
(#521): the popups over Filters that ask first, and what the tip row says
after.

What a change does is mailctl's to say, never worked out here:
:class:`ChangeScreen` words the plan mailctl made. :class:`PlaceScreen` is
where the place to move a filter to is chosen, before there is a plan.
"""

from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

from .filterview import in_quotes, then_cell
from .fit import ELLIPSIS, cut
from .offer import CHANGE, FILTERS, PLACE, bindings, command, key_words
from .popup import Popup
from .render import activation
from .text import one_line

__all__ = [
    "GONE",
    "Change",
    "ChangeScreen",
    "PlaceList",
    "PlaceScreen",
    "movement",
    "moving",
    "removal",
    "removing",
    "reordered",
    "switched",
    "switching",
]

# How much of a filter's name a popup shows, and of what the filter does:
# each popup then fits 60 columns by 20 rows.
NAME_WIDTH = 30
THEN_WIDTH = 120

# The refusals that say the filter to change is no longer there: by its
# name, or with every other.
GONE = frozenset(("no_such_filter", "filterset_empty", "filterset_unnamed"))


# ############################################################################
# The three changes, in words
# ############################################################################


@dataclass(frozen=True)
class Change:
    """One change to the filter ``name``: the command it began with, the
    API's method, and its words: the popup's ``heading``, what the status
    line says it is ``doing``, what it is once ``done`` and ``undone``,
    what could not be done, and ``already``, where there was nothing to
    change."""

    action: str
    method: str
    name: str
    heading: str
    doing: str
    done: str
    undone: str
    couldnt: str
    already: str

    # ------------------------------------------------------------------------
    @property
    def key(self) -> str:
        return key_words(str(command(FILTERS, self.action).key))

    # ------------------------------------------------------------------------
    def done_words(self, plan: dict, result: object, stayed: bool) -> str:
        """What the tip row says it did, as ``plan`` and the ``result``
        have it; ``stayed``, whether the highlight is still on it."""
        if self.action == "move_filter":
            return (
                f"{self.done} to {plan.get('to_position')} of "
                f"{plan.get('count')}."
            )

        if self.action == "remove":
            document = result if isinstance(result, dict) else {}
            kept = (document.get("result") or {}).get("backup")

            return f"{self.done} {short(self.name, 28)}." + (
                " A backup was kept." if kept else ""
            )

        if not stayed:
            return f"{self.done} {short(self.name, 40)}."

        other = "off" if self.method == "filter.enable" else "on"

        return f"{self.done}. {self.key} turns it {other} again."


# ----------------------------------------------------------------------------
def switching(item: dict) -> Change:
    """The filter ``item`` turned on where it is off, else off."""
    on = bool(item.get("disabled"))
    word = "on" if on else "off"

    return Change(
        "switch",
        "filter.enable" if on else "filter.disable",
        str(item.get("name", "")),
        f"Turn filter {word}",
        f"Turning the filter {word}",
        f"Turned {word}",
        f"Not turned {word}",
        f"Couldn't turn it {word}",
        f"It was already {word}.",
    )


# ----------------------------------------------------------------------------
def removing(item: dict) -> Change:
    return Change(
        "remove",
        "filter.remove",
        str(item.get("name", "")),
        "Remove filter",
        "Removing the filter",
        "Removed",
        "Not removed",
        "Couldn't remove it",
        # A filter already gone is refused, never planned as no change.
        "",
    )


# ----------------------------------------------------------------------------
def moving(item: dict) -> Change:
    return Change(
        "move_filter",
        "filter.move",
        str(item.get("name", "")),
        "Move filter",
        "Moving the filter",
        "Moved",
        "Not moved",
        "Couldn't move it",
        "It was already there.",
    )


# ----------------------------------------------------------------------------
def short(name: object, width: int = NAME_WIDTH) -> str:
    """A filter's name, cut to ``width``, in double quotes."""
    return in_quotes(cut(one_line(str(name or "")), width))


# ----------------------------------------------------------------------------
def also(plan: dict) -> list[str]:
    """What ``plan`` changes beside the filter, a sentence each: how the
    whole set is laid out, and which filter set runs."""
    diff = plan.get("diff")
    found = []

    if isinstance(diff, dict) and diff.get("reformats"):
        found.append(
            "This also re-indents the whole filter set. No other filter "
            "changes."
        )

    # No active filter set is None, and stays so.
    names = {
        key: cut(one_line(str(plan[key])), NAME_WIDTH)
        for key in ("filterset", "active")
        if plan.get(key) is not None
    }

    if "activate" in plan and (words := activation({**plan, **names})):
        found.append(words)

    return found


# ----------------------------------------------------------------------------
def affected(plan: dict) -> list[str]:
    """The filters a move stops from running, or might, a line each, those
    it surely stops first: two at most, one where which filter set runs
    changes too, then how many more; or that mailctl found none."""
    found = plan.get("placement") or {}
    lines = []

    for item in found.get("dead_on_arrival") or []:
        broad = short(item.get("broad"))
        lines.append(
            f"! It would never run there: {broad} takes all its mail first."
            if item.get("certainty") == "certain"
            else f"? It may never run there: {broad} may take all its mail "
            "first."
        )

    for item in found.get("starves") or []:
        narrow = short(item.get("narrow"))
        lines.append(
            f"! {narrow} would never run: this one would take all its mail "
            "first."
            if item.get("certainty") == "certain"
            else f"? {narrow} may never run: this one may take all its mail "
            "first."
        )

    if not lines:
        return ["mailctl found no filter that this would stop from running."]

    lines.sort(key=lambda line: line.startswith("?"))
    room = 1 if plan.get("active") != plan.get("filterset") else 2

    if more := len(lines[room:]):
        lines[room:] = [
            f"{more} more filter{'' if more == 1 else 's'} would be affected."
        ]

    return lines


# ############################################################################
# Asking
# ############################################################################


class ChangeScreen(Popup):
    """Asked before a filter's plan is carried out: ``what`` it does and
    what else the ``plan`` changes. Close, the button the focus starts on,
    changes nothing; ``y`` or the button, ``label``, carries it out.
    Dismissed with ``carry_out`` or None."""

    SCREEN = CHANGE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(CHANGE)]

    # ------------------------------------------------------------------------
    def __init__(
        self, heading: str, what: list[str], plan: dict, label: str, keep: str
    ):
        key = key_words(str(command(CHANGE, "carry_out").key))
        lines = [*what, "\n".join(also(plan))]
        do_it = label[0].lower() + label[1:]
        lines.append(f"Press {key} to {do_it}, or Close to {keep}.")
        super().__init__(
            heading,
            [
                (f"change-{index}", words)
                for index, words in enumerate(lines)
                if words
            ],
            (("carry_out", f"{label}  {key}"),),
        )

    # ------------------------------------------------------------------------
    def action_carry_out(self) -> None:
        self.dismiss("carry_out")


# ----------------------------------------------------------------------------
def switched(change: Change, plan: dict, item: dict) -> ChangeScreen:
    """The question for a ``filter enable`` or ``filter disable`` plan of
    the filter ``item``."""
    name = short(plan.get("filter"))
    key = change.key

    if plan.get("enable"):
        then = cut(then_cell(item), THEN_WIDTH)
        end = "" if then.endswith(ELLIPSIS) else "."
        does = (
            f" It then does this to new mail that matches: {then}{end}"
            if then
            else ""
        )

        return ChangeScreen(
            change.heading,
            [f"Turn on {name}?{does} Mail already here is not touched."],
            plan,
            "Turn it on",
            "leave it off",
        )

    return ChangeScreen(
        change.heading,
        [
            f"Turn off {name}? New mail then goes past it to the filters "
            f"below. It stays in the list, and {key} turns it on again."
        ],
        plan,
        "Turn it off",
        "leave it on",
    )


# ----------------------------------------------------------------------------
def removal(change: Change, plan: dict, _item: dict) -> ChangeScreen:
    return ChangeScreen(
        change.heading,
        [
            f"Remove {short(plan.get('filter'))}? New mail is no longer "
            "checked against it. Mail it has already dealt with stays where "
            "it is.",
            "A backup of all the filters is kept first. Only the command "
            "line can restore it, and that puts every filter back as it "
            "was.",
        ],
        plan,
        "Remove it",
        "keep it",
    )


# ----------------------------------------------------------------------------
def movement(change: Change, plan: dict, _item: dict) -> ChangeScreen:
    return ChangeScreen(
        change.heading,
        [
            f"Move {short(plan.get('filter'))} from "
            f"{plan.get('from_position')} to {plan.get('to_position')} of "
            f"{plan.get('count')}?",
            "\n".join(affected(plan)),
        ],
        plan,
        "Move it",
        "choose another place",
    )


# ############################################################################
# Choosing the place
# ############################################################################


# ----------------------------------------------------------------------------
def reordered(names: list[str], start: int, place: int) -> list[str]:
    """``names`` with the one at ``start`` moved to ``place``."""
    others = [*names[:start], *names[start + 1 :]]

    return [*others[:place], names[start], *others[place:]]


class PlaceList(Widget, can_focus=True):
    """The filters in the order they would run, the one carried marked
    ``>`` and reversed, so it reads without colour. Eight rows at most; the
    wheel scrolls it, and carrying the filter keeps it in sight, with
    the ones it is between."""

    ROWS = 8

    DEFAULT_CSS = """
    PlaceList {
        width: 100%;
        height: auto;
        margin: 1 0 0 0;
    }
    """

    class Chosen(Message):
        """A click on the row of ``place``."""

        def __init__(self, place: int) -> None:
            super().__init__()
            self.place = place

    # ------------------------------------------------------------------------
    def __init__(self, filters: list[tuple[str, bool]], start: int):
        """``filters``, each a name and whether it is off."""
        super().__init__()
        self.filters = filters
        self.start = start
        self.place = start
        self.top = 0
        self.keep_in_sight()

    # ------------------------------------------------------------------------
    def keep_in_sight(self) -> None:
        """The filter carried, and its neighbour either side, so the first
        row or the last is only ever its place in the whole order."""
        above = max(self.place - 1, 0)
        below = min(self.place + 1, len(self.filters) - 1)
        self.top = min(max(self.top, below - self.ROWS + 1), above)

    # ------------------------------------------------------------------------
    def carry_to(self, place: int) -> None:
        """The filter carried to ``place``, or as near as the list goes."""
        self.place = max(0, min(place, len(self.filters) - 1))
        self.keep_in_sight()
        self.refresh()

    # ------------------------------------------------------------------------
    def get_content_height(self, container, viewport, width: int) -> int:
        return min(len(self.filters), self.ROWS)

    # ------------------------------------------------------------------------
    def lines(self) -> list[str]:
        """Every filter's line, in the order as it now stands."""
        places = reordered(
            [str(index) for index in range(len(self.filters))],
            self.start,
            self.place,
        )
        digits = len(str(len(places)))
        found = []

        for number, index in enumerate(places, 1):
            name, off = self.filters[int(index)]
            mark = ">" if number - 1 == self.place else " "
            words = cut(one_line(name), NAME_WIDTH)
            found.append(
                f"{mark} {number:>{digits}}  {words}{' (off)' if off else ''}"
            )

        return found

    # ------------------------------------------------------------------------
    def render(self) -> Text:
        lines = self.lines()[self.top : self.top + self.ROWS]

        return Text("\n").join(
            Text(line, style="bold reverse" if line[0] == ">" else "")
            for line in lines
        )

    # ------------------------------------------------------------------------
    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.post_message(self.Chosen(self.top + event.y))

    # ------------------------------------------------------------------------
    def scroll_by(self, rows: int) -> None:
        most = max(0, len(self.filters) - self.ROWS)
        self.top = max(0, min(self.top + rows, most))
        self.refresh()

    # ------------------------------------------------------------------------
    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        event.stop()
        self.scroll_by(1)

    # ------------------------------------------------------------------------
    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        event.stop()
        self.scroll_by(-1)


class PlaceScreen(Popup):
    """Where to move the filter at ``start`` of ``filters`` to: it is
    carried through the list, which starts with it at ``place``. Nothing is
    asked of mailctl here. Dismissed with the place chosen, counted from 0,
    as text, or None."""

    SCREEN = PLACE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(PLACE)]

    DEFAULT_CSS = """
    PlaceScreen > Vertical > #place-said {
        /* The blank row over the buttons, so saying it moves nothing. */
        margin: 0;
        height: 1;
    }
    PlaceScreen > Vertical > Horizontal {
        margin: 0;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(
        self, filters: list[tuple[str, bool]], start: int, place: int
    ):
        key = key_words(str(command(PLACE, "show").key))
        super().__init__(
            "Move filter",
            [
                (
                    "place-keys",
                    f"Up and Down move {short(filters[start][0])}. {key} "
                    "shows what that would change.",
                )
            ],
            (("show", f"Show the change  {key}"),),
        )
        self.start_at = start
        self.listing = PlaceList(filters, start)
        self.listing.carry_to(place)

    # ------------------------------------------------------------------------
    def compose_lines(self) -> ComposeResult:
        yield from super().compose_lines()
        yield self.listing
        yield Static("", id="place-said", markup=False)

    # ------------------------------------------------------------------------
    def start(self) -> Widget:
        return self.listing

    # ------------------------------------------------------------------------
    def carry_to(self, place: int) -> None:
        self.query_one("#place-said", Static).update("")
        self.listing.carry_to(place)

    # ------------------------------------------------------------------------
    def action_carry(self, rows: int) -> None:
        self.carry_to(self.listing.place + rows)

    # ------------------------------------------------------------------------
    def action_first(self) -> None:
        self.carry_to(0)

    # ------------------------------------------------------------------------
    def action_last(self) -> None:
        self.carry_to(len(self.listing.filters) - 1)

    # ------------------------------------------------------------------------
    def on_place_list_chosen(self, event: PlaceList.Chosen) -> None:
        event.stop()
        self.carry_to(event.place)

    # ------------------------------------------------------------------------
    def action_show(self) -> None:
        if self.listing.place == self.start_at:
            self.query_one("#place-said", Static).update(
                "It is already there."
            )

            return

        self.dismiss(str(self.listing.place))

    # ------------------------------------------------------------------------
    def pressed(self, ident: str | None) -> None:
        if ident == "show":
            self.action_show()

        else:
            self.dismiss(None)
