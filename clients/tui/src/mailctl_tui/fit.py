"""Fitting a list to the terminal's width: every column on screen, and a
cell too long for its column cut with ``…`` (R19).

A list never scrolls sideways. Each column is given a share of the width
(:func:`budget`); one that carries state, or what a thing is, keeps its
own width, and those that hold free text share the rest.
"""

from collections.abc import Sequence

from rich.cells import cell_len
from rich.text import Text
from textual.widgets import DataTable

__all__ = [
    "ELLIPSIS",
    "budget",
    "cut",
    "cut_middle",
    "fill",
    "kept_top",
    "scroll_to_top",
]

ELLIPSIS = "…"

# No column is narrower than this, so a cut one still shows a letter or
# two beside its ellipsis.
MINIMUM = 3

# What a list keeps aside from its columns: the vertical scroll bar.
SCROLL_BAR = 2


# ----------------------------------------------------------------------------
def cut(words: str, width: int) -> str:
    """``words`` in ``width`` columns, ending in ``…`` where cut; a wide
    character counts as the two columns it takes."""
    text = Text(words)
    text.truncate(width, overflow="ellipsis")

    return text.plain


# ----------------------------------------------------------------------------
def cut_middle(words: str, width: int) -> str:
    """``words`` in ``width`` columns, ``…`` where its middle is cut: both
    ends of a folder's full name tell it from another (#526)."""
    if cell_len(words) <= width:
        return words

    after = (width - 1) // 2
    start = Text(words)
    start.truncate(width - 1 - after, overflow="crop")
    end = len(words)

    while end and cell_len(words[end - 1 :]) <= after:
        end -= 1

    return f"{start.plain}{ELLIPSIS}{words[end:]}"


# ----------------------------------------------------------------------------
def budget(
    room: int, natural: Sequence[int], weights: Sequence[int]
) -> list[int]:
    """Each column's width within ``room``. A column of weight 0 keeps its
    ``natural`` width; the others share what is left by their weights,
    none given more than its natural width, so what one does not need
    goes to the rest."""
    widths = [
        width if weight == 0 else 0
        for width, weight in zip(natural, weights, strict=True)
    ]
    left = room - sum(widths)
    sharing = [index for index, weight in enumerate(weights) if weight]

    while sharing:
        total = sum(weights[index] for index in sharing)
        share = {
            index: max(MINIMUM, left * weights[index] // total)
            for index in sharing
        }
        content = [
            index for index in sharing if natural[index] <= share[index]
        ]

        if not content:
            for index in sharing:
                widths[index] = share[index]

            break

        for index in content:
            widths[index] = natural[index]
            left -= natural[index]
            sharing.remove(index)

    return widths


# ----------------------------------------------------------------------------
def fill(
    table: DataTable,
    headings: Sequence[str],
    rows: Sequence[tuple[str | None, Sequence[str]]],
    weights: Sequence[int],
    caps: Sequence[int | None] | None = None,
    styles: Sequence[str] | None = None,
) -> None:
    """Lay ``rows`` out in ``table``, each a ``(key, cells)``, at the
    table's width: the columns budgeted, the cells cut to them, each row
    in its style from ``styles`` where given, and the cursor left on the
    row it was on."""
    caps = caps or [None] * len(headings)
    natural = []

    for index, heading in enumerate(headings):
        width = max(
            [cell_len(heading), *(cell_len(cells[index]) for _, cells in rows)]
        )
        cap = caps[index]
        natural.append(min(width, cap) if cap else width)

    padding = 2 * table.cell_padding * len(headings)
    room = max(
        table.size.width - padding - SCROLL_BAR, MINIMUM * len(headings)
    )
    widths = budget(room, natural, weights)
    cursor = table.cursor_row
    table.clear(columns=True)

    for heading, width in zip(headings, widths, strict=True):
        table.add_column(Text(cut(heading, width)), width=width)

    for index, (key, cells) in enumerate(rows):
        style = styles[index] if styles else ""
        table.add_row(
            *(
                Text(cut(cell, width), style=style)
                for cell, width in zip(cells, widths, strict=True)
            ),
            key=key,
        )

    if rows:
        table.move_cursor(row=min(cursor, len(rows) - 1))


# ----------------------------------------------------------------------------
def kept_top(table: DataTable, row: int) -> int:
    """The first row to show, so the highlight, going to ``row``, stays on
    its line of the screen. A list at its top stays there while the
    highlight still fits, so a row new above it shows."""
    top = table.scroll_offset.y
    fits = table.scrollable_content_region.height - table.header_height

    if top == 0 and row < fits:
        return 0

    return max(0, row - (table.cursor_row - top))


# ----------------------------------------------------------------------------
def scroll_to_top(table: DataTable, top: int) -> None:
    """Show the list from row ``top``, and the highlight whatever it has
    moved to since."""
    table.scroll_to(y=top, animate=False, immediate=True, force=True)
    table.move_cursor(row=table.cursor_row)
