"""One filter, read whole: the list's cells, and a screen of its own laid
out the way the form lays a filter out (#584, the operator's fourth note).

Every word here is built from what ``filter.list`` sends: a filter's
``document`` where mailctl can read it back, its ``tests`` and ``steps``
where it cannot, and the set's ``findings``. Nothing about a finding is
worked out here but the position of each filter it names.
"""

import textwrap
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import VerticalScroll
from textual.widgets import Static

from .apply import FiltersApplyScreen
from .client import ApiError, ApiGone
from .frame import Framed
from .offer import VIEW, VIEW_KEYS, bindings, widget_bindings
from .render import failure, quoted
from .screens import FiltersAddScreen
from .text import block, one_line
from .wait import Stopped

if TYPE_CHECKING:
    from .sections import FiltersScreen

__all__ = [
    "FilterText",
    "FilterView",
    "cant_edit",
    "edit_form",
    "finding_marks",
    "on_cell",
    "then_cell",
    "view_lines",
    "when_cell",
]

# The comparison, shortened for a cell (D8), and in the form's words for
# the view.
SHORT = {"contains": "has", "is": "is", "matches": "like"}
IN_EVERY_ROW = {
    "contains": "the value appears anywhere in it",
    "is": "the value is the whole of it",
    "matches": "the value is a pattern (* and ?) for all of it",
}
TEST_WORDS = {
    "contains": "appears in it:",
    "is": "is all of it:",
    "matches": "is a pattern for it:",
}

SEEN = "\\seen"

# The view's grid, as the form's: a section's heading at column 2, labels
# at column 4, values two past the longest label, column 18 at least.
HEADING = 1
LABEL = 3
LABEL_WIDTH = 13


# ############################################################################
# The list's cells
# ############################################################################


# ----------------------------------------------------------------------------
def finding_marks(document: dict) -> dict[str, str]:
    """Each filter a finding names as the one that cannot run, by name:
    ``!`` where it never runs, ``?`` where it may not; ``!`` wins."""
    marks: dict[str, str] = {}

    for item in document.get("findings", []) or []:
        if not isinstance(item, dict):
            continue

        name = str(item.get("narrow", ""))
        mark = "!" if item.get("certainty") == "certain" else "?"

        if marks.get(name) != "!":
            marks[name] = mark

    return marks


# ----------------------------------------------------------------------------
def on_cell(item: dict, mark: str) -> str:
    """``on`` or ``off``, then the finding's mark, where it has one."""
    words = "off" if item.get("disabled") else "on"

    return f"{words} {mark}" if mark else words


# ----------------------------------------------------------------------------
def criteria_of(item: dict) -> dict | None:
    """The filter's criteria from its document; None where mailctl cannot
    read it back."""
    document = item.get("document")

    if not isinstance(document, dict):
        return None

    found = (document.get("filter") or {}).get("criteria")

    return found if isinstance(found, dict) else {}


# ----------------------------------------------------------------------------
def when_cell(item: dict) -> str:
    """When the filter acts, short: from its document where there is one
    (D9), else from its tests, ``+ more`` for what mailctl cannot put in
    words."""
    criteria = criteria_of(item)

    if criteria is not None:
        compare = str(criteria.get("compare") or "contains")
        word = SHORT.get(compare, one_line(compare))
        parts = [
            f"{one_line(str(term.get('header', '')))} {word} "
            f"{one_line(str(term.get('value', '')))}"
            for term in criteria.get("terms", []) or []
            if isinstance(term, dict)
        ]
        parts += [
            f"body has {one_line(str(value))}"
            for value in criteria.get("body", []) or []
        ]
        joiner = " and " if criteria.get("match") == "all" else " or "

        return joiner.join(parts)

    parts = []

    for test in item.get("tests", []) or []:
        kind = str(test.get("match_type", ""))
        keys = " or ".join(one_line(str(key)) for key in test.get("keys", []))
        parts.append(
            f"{one_line(str(test.get('header', '')))} "
            f"{SHORT.get(kind, one_line(kind))} {keys}"
        )

    joiner = " and " if item.get("combinator") == "allof" else " or "
    line = joiner.join(parts)

    if item.get("unmodelled"):
        line = f"{line} + more".strip()

    return line


# ----------------------------------------------------------------------------
def flags_of(argument: object) -> list[str]:
    return [one_line(flag) for flag in str(argument or "").split()]


# ----------------------------------------------------------------------------
def then_cell(item: dict) -> str:
    """What the filter does, short, each step joined by ``, ``; a stop is
    never here, since it has a column of its own (D5)."""
    words = []

    for step in item.get("steps", []) or []:
        kind = step.get("kind")
        argument = step.get("argument")

        if kind == "file":
            words.append(
                f"Move to {one_line(str(argument))}"
                if argument
                else "Move to a folder"
            )

        elif kind == "flag":
            flags = flags_of(argument)

            if any(flag.lower() == SEEN for flag in flags):
                words.append("Mark read")

            if rest := [flag for flag in flags if flag.lower() != SEEN]:
                words.append(f"Flag {' '.join(rest)}")

        elif kind == "unflag":
            words.append(f"Unflag {' '.join(flags_of(argument))}".strip())

        elif kind == "keep":
            words.append("Keep in inbox")

        elif kind == "discard":
            words.append("Delete")

        elif kind != "stop":
            words.append(f"Does {one_line(str(argument))}")

    return ", ".join(words)


# ############################################################################
# Editing, from the list or the view
# ############################################################################


# ----------------------------------------------------------------------------
def edit_form(item: dict) -> FiltersAddScreen | None:
    """The form, filled in from the filter's own document, to change it
    (#523); None where mailctl cannot read it back (D25)."""
    document = item.get("document")

    if not isinstance(document, dict):
        return None

    actions = document.get("actions")

    return FiltersAddScreen(
        document=document.get("filter"),
        note="Saving changes this filter. It stays where it is in the order.",
        editing=str(item.get("name", "")),
        actions=actions if isinstance(actions, dict) else {},
    )


# ----------------------------------------------------------------------------
def cant_edit(item: dict) -> str:
    """Why the filter cannot be edited."""
    if not item:
        return "there is no filter to edit."

    error = item.get("document_error")
    reason = (
        error.get("message") if isinstance(error, dict) else None
    ) or "mailctl cannot read it back."

    return (
        f"Can't edit {quoted(item.get('name', ''))}: {one_line(str(reason))}"
    )


# ############################################################################
# The view's lines
# ############################################################################


class Lines:
    """The view's lines at a width: each a ``Text``, wrapped, never cut."""

    # ------------------------------------------------------------------------
    def __init__(self, width: int, value_at: int):
        self.width = max(width, value_at + 10)
        self.value_at = value_at
        self.lines: list[Text] = []

    # ------------------------------------------------------------------------
    def blank(self) -> None:
        self.lines.append(Text(""))

    # ------------------------------------------------------------------------
    def words(
        self, words: str, at: int, hang: int | None = None, style: str = ""
    ) -> None:
        """``words`` from column ``at``, wrapped, the lines after the first
        starting at ``hang``."""
        hang = at if hang is None else hang
        wrapped = textwrap.wrap(
            words,
            width=self.width,
            initial_indent=" " * at,
            subsequent_indent=" " * hang,
        ) or [" " * at]

        for line in wrapped:
            self.lines.append(Text(line, style=style))

    # ------------------------------------------------------------------------
    def field(self, label: str, value: str = "") -> None:
        """A label at column 4 and its value in the value column."""
        if not value:
            self.words(label, LABEL)

            return

        room = self.width - self.value_at
        wrapped = textwrap.wrap(value, width=room) or [""]
        first = " " * LABEL + label.ljust(self.value_at - LABEL)
        self.lines.append(Text(first + wrapped[0]))

        for line in wrapped[1:]:
            self.lines.append(Text(" " * self.value_at + line))

    # ------------------------------------------------------------------------
    def code(self, source: str) -> None:
        """The filter's text from column 4, its own lines kept, each one
        too long broken where the room ends."""
        room = self.width - LABEL

        for line in block(source).expandtabs(4).split("\n"):
            for start in range(0, max(len(line), 1), room):
                self.lines.append(
                    Text(" " * LABEL + line[start : start + room])
                )


# ----------------------------------------------------------------------------
def in_quotes(value: object) -> str:
    """A value in double quotes, so a space at either end shows (D10)."""
    return f'"{one_line(str(value))}"'


# ----------------------------------------------------------------------------
def when_fields(item: dict) -> list[tuple[str, str]]:
    """The When section's labels and values, in the form's words."""
    criteria = criteria_of(item)

    if criteria is None:
        found = [
            (
                "Mail matches",
                "when every row below matches"
                if item.get("combinator") == "allof"
                else "when any row below matches",
            )
        ]

        for test in item.get("tests", []) or []:
            kind = str(test.get("match_type", ""))
            keys = " or ".join(in_quotes(key) for key in test.get("keys", []))
            found.append(
                (
                    one_line(str(test.get("header", ""))),
                    f"{TEST_WORDS.get(kind, one_line(kind))} {keys}",
                )
            )

        if names := item.get("unmodelled"):
            found.append(
                (
                    "Not in words",
                    "mailctl can't put these parts in words: "
                    + ", ".join(one_line(str(name)) for name in names),
                )
            )

        return found

    compare = str(criteria.get("compare") or "contains")
    found = [
        (
            "Mail matches",
            "when every row below matches"
            if criteria.get("match") == "all"
            else "when any row below matches",
        ),
        ("In every row", IN_EVERY_ROW.get(compare, one_line(compare))),
    ]
    found += [
        (one_line(str(term.get("header", ""))), in_quotes(term.get("value")))
        for term in criteria.get("terms", []) or []
        if isinstance(term, dict)
    ]
    found += [
        ("Message body", in_quotes(value))
        for value in criteria.get("body", []) or []
    ]

    also = {
        "since": "received since {}",
        "before": "received before {}",
        "older_than_days": "older than {} days",
    }

    for key, words in also.items():
        if criteria.get(key) not in (None, ""):
            found.append(("Also", words.format(one_line(str(criteria[key])))))

    if criteria.get("unread"):
        found.append(("Also", "unread only"))

    if criteria.get("flagged"):
        found.append(("Also", "flagged only"))

    return found


# ----------------------------------------------------------------------------
def then_fields(item: dict) -> list[tuple[str, str]]:
    """The Then section's labels and values, in the form's words; a stop
    is told on the section's last line instead."""
    found = []

    for step in item.get("steps", []) or []:
        kind = step.get("kind")
        argument = step.get("argument")

        if kind == "file":
            creating = (
                ", creating it if it is missing" if step.get("creates") else ""
            )
            found.append(
                ("Move it to", f"{one_line(str(argument or ''))}{creating}")
            )

        elif kind == "flag":
            flags = flags_of(argument)

            if any(flag.lower() == SEEN for flag in flags):
                found.append(("Mark it read", ""))

            if rest := [flag for flag in flags if flag.lower() != SEEN]:
                found.append(("Flag it", " ".join(rest)))

        elif kind == "unflag":
            found.append(("Unflag it", " ".join(flags_of(argument))))

        elif kind == "keep":
            found.append(("Keep it in the inbox too", ""))

        elif kind == "discard":
            found.append(("Delete it", ""))

        elif kind != "stop":
            found.append(("Also does", one_line(str(argument))))

    return found


# ----------------------------------------------------------------------------
def order_lines(item: dict, document: dict) -> list[tuple[str, str]]:
    """The Order section: where mail reaches the filter, then each finding
    about it, as ``(words, reason)``; the reason empty but for a finding
    that names this filter as the one that cannot run."""
    filters = list(document.get("filters", []) or [])
    names = [str(each.get("name", "")) for each in filters]
    name = str(item.get("name", ""))
    index = names.index(name) if name in names else -1
    position = {
        str(each.get("name", "")): one_line(str(each.get("position", "")))
        for each in filters
    }

    def named(other: str) -> str:
        return f'{position.get(other, "?")} "{one_line(other)}"'

    before = named(names[index - 1]) if index > 0 else ""
    after = named(names[index + 1]) if 0 <= index < len(names) - 1 else ""

    if before and after:
        where = f"Mail reaches it after {before} and before {after}."

    elif after:
        where = f"Mail reaches it first, before {after}."

    elif before:
        where = f"Mail reaches it last, after {before}."

    else:
        where = "It is the only filter."

    found = [(where, "")]

    for finding in document.get("findings", []) or []:
        certain = finding.get("certainty") == "certain"
        broad = str(finding.get("broad", ""))
        narrow = str(finding.get("narrow", ""))

        if narrow == name:
            words = (
                f"! Never runs. Filter {named(broad)} takes all the mail "
                "this one would, first."
                if certain
                else f"? May never run. Filter {named(broad)} may take all "
                "the mail this one would, first."
            )
            found.append(
                (
                    words,
                    "mailctl's reason: "
                    + one_line(str(finding.get("reason", ""))),
                )
            )

        elif broad == name:
            found.append(
                (
                    f"It keeps filter {named(narrow)} from ever running."
                    if certain
                    else f"It may keep filter {named(narrow)} from ever "
                    "running.",
                    "",
                )
            )

    return found


# ----------------------------------------------------------------------------
def state_line(item: dict, document: dict) -> str:
    count = len(document.get("filters", []) or [])
    where = (
        f"Number {one_line(str(item.get('position', '')))} of {count} in "
        f'filter set "{one_line(str(document.get("filterset") or ""))}".'
    )

    if item.get("disabled"):
        return f"Off: it does nothing until it is turned on. {where}"

    return f"On. {where}"


# ----------------------------------------------------------------------------
def has_source(item: dict) -> bool:
    return isinstance(item.get("source"), str)


# ----------------------------------------------------------------------------
def view_lines(
    item: dict, document: dict, width: int, code: bool
) -> tuple[list[Text], int | None]:
    """The view of ``item``, the filter set ``document`` it came in, at
    ``width``: its lines, and the line the code's heading is on, where the
    code is shown."""
    when = when_fields(item)
    then = then_fields(item)
    longest = max(
        (len(label) for label, value in when + then if value), default=0
    )
    lines = Lines(width, max(LABEL + LABEL_WIDTH + 1, LABEL + longest + 2))
    lines.words(one_line(str(item.get("name", ""))), HEADING, style="bold")
    lines.words(state_line(item, document), HEADING)

    if not isinstance(item.get("document"), dict):
        error = item.get("document_error")
        message = error.get("message") if isinstance(error, dict) else ""
        lines.blank()
        lines.words(
            "mailctl can't read this filter back in full, so it can't be "
            "edited here. mailctl says:",
            HEADING,
        )
        lines.words(one_line(str(message or "")), LABEL)

    lines.blank()
    lines.words("When", HEADING, style="bold")

    for label, value in when:
        lines.field(label, value)

    lines.blank()
    lines.words("Then", HEADING, style="bold")

    for label, value in then:
        lines.field(label, value)

    lines.words(
        "Later filters don't see the mail it takes."
        if item.get("stops")
        else "Later filters see it too.",
        LABEL,
    )
    lines.blank()
    lines.words("Order", HEADING, style="bold")

    for words, reason in order_lines(item, document):
        lines.words(words, LABEL, LABEL + 2)

        if reason:
            lines.words(reason, LABEL + 2)

    heading = None

    if code and has_source(item):
        lines.blank()
        heading = len(lines.lines)
        lines.words("As the mail server stores it", HEADING, style="bold")
        lines.code(str(item["source"]))

    elif has_source(item):
        lines.blank()
        lines.words("v shows the filter as the mail server stores it.", LABEL)

    return lines.lines, heading


# ############################################################################
# The screen
# ############################################################################


class FilterText(VerticalScroll):
    """The filter's lines: j and k scroll a line, g and G go to its top
    and bottom, as the arrows, PgUp, PgDn, Home and End do."""

    OWN_KEYS = VIEW_KEYS
    BINDINGS: ClassVar[list[BindingType]] = [*widget_bindings(VIEW_KEYS)]


class FilterView(Framed):
    """One filter, read whole, over the list it came from (#584 D1): Esc
    goes back to it, ``]`` and ``[`` step to the filters on either side."""

    SCREEN = VIEW
    SECTION = "filters"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(VIEW)]

    DEFAULT_CSS = """
    FilterView #filter-view {
        height: 1fr;
        scrollbar-gutter: stable;
        overflow-x: hidden;
    }
    FilterView #filter-text {
        width: 100%;
        text-wrap: nowrap;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, name: str) -> None:
        super().__init__()
        # The filter shown, by its name as the server has it.
        self.filter_name = name
        self.code_shown = False
        # The form opened from here: an edit may rename the filter.
        self.form: FiltersAddScreen | None = None
        self.gone = False

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with FilterText(id="filter-view"):
            yield Static("", id="filter-text", markup=False)

    # ------------------------------------------------------------------------
    @property
    def filters_screen(self) -> "FiltersScreen | None":
        return self.mailctl.filters_screen

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:

        if (listing := self.filters_screen) is not None:
            listing.view = self

        self.query_one(FilterText).focus()
        self.opened()

    # ------------------------------------------------------------------------
    def on_unmount(self) -> None:
        if (
            listing := self.filters_screen
        ) is not None and listing.view is self:
            listing.view = None

    # ------------------------------------------------------------------------
    def on_screen_resume(self) -> None:
        if self.gone:
            self.call_later(self.went)

    # ------------------------------------------------------------------------
    def document(self) -> dict:
        return self.mailctl.filters or {}

    # ------------------------------------------------------------------------
    def names(self) -> list[str]:
        return [
            str(item.get("name", ""))
            for item in self.document().get("filters", []) or []
        ]

    # ------------------------------------------------------------------------
    def index(self) -> int:
        names = self.names()

        return (
            names.index(self.filter_name) if self.filter_name in names else -1
        )

    # ------------------------------------------------------------------------
    def item(self) -> dict:
        index = self.index()

        return self.document()["filters"][index] if index >= 0 else {}

    # ------------------------------------------------------------------------
    def opened(self) -> None:
        """A filter shown afresh: at its top, its code hidden but where
        mailctl cannot read it back (D13)."""
        item = self.item()
        self.code_shown = has_source(item) and not isinstance(
            item.get("document"), dict
        )
        self.draw()
        self.query_one(FilterText).scroll_home(animate=False)
        self.say_where()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def say_where(self) -> None:
        self.show_status(f"Filter {self.index() + 1} of {len(self.names())}.")

    # ------------------------------------------------------------------------
    def width(self) -> int:
        region = self.query_one(FilterText).scrollable_content_region

        return (region.width or self.app.size.width - 2) - 1

    # ------------------------------------------------------------------------
    def draw(self) -> int | None:
        """Lay the filter out at the width there is; the line the code's
        heading is on, where it is shown."""
        lines, heading = view_lines(
            self.item(), self.document(), self.width(), self.code_shown
        )
        self.query_one("#filter-text", Static).update(Text("\n").join(lines))

        return heading

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(self.draw)

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        index = self.index()

        if action == "next":
            return 0 <= index < len(self.names()) - 1

        if action == "previous":
            return index > 0

        if action == "code":
            return has_source(self.item())

        if action == "edit":
            return isinstance(self.item().get("document"), dict)

        if action == "apply":
            return index >= 0

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if action == "next":
            return "This is the last filter."

        if action == "previous":
            return "This is the first filter."

        if action == "code":
            return "mailctl doesn't send a filter's code yet."

        if action == "edit":
            return cant_edit(self.item())

        if action == "apply":
            return "there is no filter to apply."

        return None

    # ------------------------------------------------------------------------
    def step(self, by: int) -> None:
        names = self.names()
        index = self.index() + by

        if 0 <= index < len(names):
            self.filter_name = names[index]
            self.opened()

    # ------------------------------------------------------------------------
    def action_next(self) -> None:
        self.step(1)

    # ------------------------------------------------------------------------
    def action_previous(self) -> None:
        self.step(-1)

    # ------------------------------------------------------------------------
    def action_code(self) -> None:
        """Show the code, its heading scrolled into view; or hide it, the
        scroll left where it was."""
        self.code_shown = not self.code_shown
        heading = self.draw()
        self.refresh_bindings()

        if heading is not None:
            scroll = self.query_one(FilterText)
            self.call_after_refresh(scroll.scroll_to, y=heading, animate=False)

    # ------------------------------------------------------------------------
    def action_edit(self) -> None:
        if (form := edit_form(self.item())) is not None:
            self.form = form
            self.app.push_screen(form)

    # ------------------------------------------------------------------------
    def action_apply(self) -> None:
        if self.index() >= 0:
            self.app.push_screen(FiltersApplyScreen(self.filter_name))

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """Back to the list, its cursor on the filter shown."""
        if (listing := self.filters_screen) is not None:
            listing.move_to(self.filter_name)

        self.dismiss()

    # ------------------------------------------------------------------------
    def action_reload(self) -> None:
        self.read_again()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="reload")
    async def read_again(self) -> None:
        """Read the filters again, and show this one as read."""
        try:
            document = await self.ask(
                "filter.list", doing="Reading the filters"
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(failure(exc))

            return

        self.mailctl.show_filters(document)

    # ------------------------------------------------------------------------
    def read(self) -> None:
        """The filters were read again: this one shown as read, under its
        new name where an edit from here renamed it; where it is gone,
        back to the list, saying so."""
        names = self.names()

        if (
            self.filter_name not in names
            and self.form is not None
            and self.form.editing in names
        ):
            self.filter_name = str(self.form.editing)

        if self.filter_name not in names:
            self.gone = True

            if self.is_current:
                self.call_later(self.went)

            return

        self.draw()
        self.say_where()
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def went(self) -> None:
        listing = self.filters_screen
        self.dismiss()

        if listing is not None:
            listing.show_status(
                f'"{one_line(self.filter_name)}" is no longer in the filter '
                "set."
            )
