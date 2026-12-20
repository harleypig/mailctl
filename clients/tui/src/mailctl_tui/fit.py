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

__all__ = ["ELLIPSIS", "budget", "cut", "fill"]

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
