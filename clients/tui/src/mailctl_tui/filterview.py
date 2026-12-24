"""One filter, read whole: the list's cells, and the pane under the list
that shows the filter highlighted, laid out the way the form lays a filter
out (#584, the operator's fourth and fifth notes).

Every word here is built from what ``filter.list`` sends: a filter's
``document`` where mailctl can read it back, its ``tests`` and ``steps``
where it cannot, and the set's ``findings``. Nothing about a finding is
worked out here but the position of each filter it names.
"""

import re
import textwrap
from typing import ClassVar

from rich.text import Text
from textual.binding import BindingType
from textual.containers import VerticalScroll

from .offer import FILTER_KEYS, widget_bindings
from .render import quoted
from .screens import FiltersAddScreen
from .scroll import TextPane
from .text import block, in_quotes, one_line

__all__ = [
    "FilterText",
    "broken",
    "cant_edit",
    "edit_form",
    "finding_marks",
    "has_source",
    "in_quotes",
    "in_words",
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

# The steps ``then_cell`` and ``then_fields`` have words for.
STEPS_IN_WORDS = frozenset(
    ("file", "flag", "unflag", "keep", "discard", "stop")
)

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
def broken(item: dict, marks: dict[str, str]) -> bool:
    """Whether the filter is broken: one that can never run, as a finding
    says for certain, or one mailctl cannot read back. The heading counts
    these and ``!`` goes to them, so the two always agree; a filter that
    only may not run is marked ``?`` and is neither (#584). One that is off
    is never broken: mailctl sends no document for any filter that is off
    (#521)."""
    if item.get("disabled"):
        return False

    return marks.get(str(item.get("name", ""))) == "!" or not readable(item)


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
def tests_of(item: dict) -> list[tuple[str, str, list[str]]]:
    """Each of the filter's tests, for one with no document: its header,
    its match type and its values. A test of several values is one for each
    where any test will do, as a document has them (#521)."""
    found = []

    for test in item.get("tests", []) or []:
        header = one_line(str(test.get("header", "")))
        kind = str(test.get("match_type", ""))
        keys = [str(key) for key in test.get("keys", []) or []]
        each = [[key] for key in keys]
        split = item.get("combinator") == "anyof"
        found += [(header, kind, some) for some in (each if split else [keys])]

    return found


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

    parts = [
        f"{header} {SHORT.get(kind, one_line(kind))} "
        f"{' or '.join(one_line(key) for key in keys)}"
        for header, kind, keys in tests_of(item)
    ]
    joiner = " and " if item.get("combinator") == "allof" else " or "
    line = joiner.join(parts)

    if item.get("unmodelled"):
        line = f"{line} + more".strip()

    return line


# ----------------------------------------------------------------------------
def flags_of(argument: object) -> list[str]:
    return [one_line(flag) for flag in str(argument or "").split()]


# ----------------------------------------------------------------------------
def lasting_steps(item: dict) -> list[dict]:
    """The filter's steps, without a delete where it also keeps the mail,
    which then loses none (#529)."""
    steps = item.get("steps", []) or []

    if any(step.get("kind") == "keep" for step in steps):
        return [step for step in steps if step.get("kind") != "discard"]

    return steps


# ----------------------------------------------------------------------------
def then_cell(item: dict) -> str:
    """What the filter does, short, each step joined by ``, ``; a stop is
    never here, since it has a column of its own (D5)."""
    words = []

    for step in lasting_steps(item):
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
            words.append("Delete for good")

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
        """The filter's text from column 2, its own lines kept, each one
        too long wrapped at a space (#584)."""
        # TODO: #601 - tab_width (advanced): a tab in a filter's text
        for line in block(source).expandtabs(4).split("\n"):
            for part in at_spaces(line, self.width - HEADING):
                self.lines.append(Text(" " * HEADING + part))


# ----------------------------------------------------------------------------
def at_spaces(line: str, room: int) -> list[str]:
    """``line`` in pieces of at most ``room`` columns, each broken at a
    space, the space it breaks at dropped; its leading spaces kept on the
    first, and a run with no space wider than ``room`` cut at the edge,
    nothing else left out or moved (#584)."""
    rows: list[str] = []
    row = ""

    for piece in re.findall(r" +|[^ ]+", line):
        if piece[0] != " " and row.strip() and len(row + piece) > room:
            rows.append(row.rstrip(" "))
            row = ""

        row += piece

        while len(row.rstrip(" ")) > room:
            rows.append(row[:room])
            row = row[room:]

    rows.append(row.rstrip(" "))

    return rows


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

        tests = tests_of(item)
        kinds = {kind for _, kind, _ in tests}
        every = IN_EVERY_ROW.get(min(kinds)) if len(kinds) == 1 else None

        if every:
            found.append(("In every row", every))

        for header, kind, keys in tests:
            values = " or ".join(in_quotes(key) for key in keys)
            words = f"{TEST_WORDS.get(kind, one_line(kind))} "
            found.append((header, values if every else words + values))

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

    for step in lasting_steps(item):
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
            found.append(("Delete it for good", ""))

        elif kind != "stop":
            found.append(("Also does", one_line(str(argument))))

    return found


# ----------------------------------------------------------------------------
def finding_lines(item: dict, document: dict) -> list[tuple[str, str]]:
    """Each finding about the filter, as ``(words, reason)``; the reason
    empty but for a finding that names this filter as the one that cannot
    run. Where it runs is the list's to say, not these (#584)."""
    name = str(item.get("name", ""))
    position = {
        str(each.get("name", "")): one_line(str(each.get("position", "")))
        for each in document.get("filters", []) or []
    }

    def named(other: str) -> str:
        return f'{position.get(other, "?")} "{one_line(other)}"'

    found = []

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
def has_source(item: dict) -> bool:
    return isinstance(item.get("source"), str)


# ----------------------------------------------------------------------------
def readable(item: dict) -> bool:
    """Whether mailctl can read the filter back, to show and edit it."""
    return isinstance(item.get("document"), dict)


# ----------------------------------------------------------------------------
def in_words(item: dict) -> bool:
    """Whether the filter can be shown as When and Then: one mailctl reads
    back, or one that is off, which it never does, where it sends every
    part of it in words (#521)."""
    if readable(item):
        return True

    return bool(
        item.get("disabled")
        and item.get("tests")
        and not item.get("unmodelled")
        and all(
            step.get("kind") in STEPS_IN_WORDS
            for step in item.get("steps", []) or []
        )
    )


# ----------------------------------------------------------------------------
def view_lines(
    item: dict, document: dict, width: int, raw: bool
) -> list[Text]:
    """The view of ``item``, the filter set ``document`` it came in, at
    ``width``, a blank line under the line over it: When and Then, or,
    ``raw``, its code alone, as a message is readable or its raw source.
    Not its name, state or place, which its row shows (#584). One that is
    on and mailctl cannot read back is shown only raw, even where its parts
    could be put in words."""
    if not in_words(item) or (raw and has_source(item)):
        return raw_lines(item, width)

    when = when_fields(item)
    then = then_fields(item)
    longest = max(
        (len(label) for label, value in when + then if value), default=0
    )
    lines = Lines(width, max(LABEL + LABEL_WIDTH + 1, LABEL + longest + 2))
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

    for words, reason in finding_lines(item, document):
        lines.words(words, LABEL, LABEL + 2)

        if reason:
            lines.words(reason, LABEL + 2)

    return lines.lines


# ----------------------------------------------------------------------------
def raw_lines(item: dict, width: int) -> list[Text]:
    """The filter's code, as the server sent it, under a blank line; or,
    where none was sent, that there is nothing to show."""
    lines = Lines(width, LABEL + LABEL_WIDTH + 1)
    lines.blank()

    if not has_source(item):
        lines.words(
            "mailctl can't read this filter back, and the mail server's "
            "text of it was not sent, so there is nothing to show.",
            HEADING,
        )

        return lines.lines

    lines.code(str(item["source"]))

    return lines.lines


# ############################################################################
# The pane
# ############################################################################


class FilterText(TextPane, VerticalScroll):
    """The filter highlighted, under the list: j and k scroll a line, g and
    G go to its top and bottom, as the arrows, PgUp, PgDn, Home and End
    do; Left and Right step to the filter before or after, as on the list,
    so it never scrolls sideways (#584)."""

    OWN_KEYS = FILTER_KEYS
    BINDINGS: ClassVar[list[BindingType]] = [*widget_bindings(FILTER_KEYS)]
