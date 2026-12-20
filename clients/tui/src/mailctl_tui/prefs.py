"""The TUI's own preferences: kept in the user's configuration directory,
beside mailctl's settings, and read by nothing but the TUI.

``$XDG_CONFIG_HOME/mailctl/tui.toml``, or ``~/.config/mailctl/tui.toml``
where that is unset. A preference missing, unreadable, or not one the TUI
knows falls back to its default, and :func:`load` says so in a line for
the status line; nothing about them stops the TUI starting.
"""

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .themes import DEFAULT, NAMES

__all__ = [
    "FILE_NAME",
    "HEADERS",
    "LAYOUTS",
    "Prefs",
    "load",
    "path",
    "save",
]

FILE_NAME = "tui.toml"

# How Mail lays out the message list and the message: one over the other,
# or side by side (#584).
LAYOUTS = ("stacked", "side")

# The headers the readable view shows, in this order (#584).
HEADERS = ("To", "From", "Subject", "Date")

# The keys this TUI reads; any other is kept as it was found.
KNOWN = ("theme", "layout", "headers")


@dataclass
class Prefs:
    """The preferences in force, and what the status line says of them:
    empty when they were read as kept."""

    theme: str = DEFAULT
    layout: str = LAYOUTS[0]
    headers: list[str] = field(default_factory=lambda: list(HEADERS))
    note: str = field(default="", compare=False)

    # What the file holds that this TUI does not read, written back as
    # it was: a value of a kind TOML and JSON spell alike.
    others: dict = field(default_factory=dict, compare=False)


# ----------------------------------------------------------------------------
def path() -> Path:
    """Where the preferences are kept, honouring ``XDG_CONFIG_HOME`` as
    mailctl does for its own settings."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"

    return Path(base) / "mailctl" / FILE_NAME


# ----------------------------------------------------------------------------
def load(where: Path) -> Prefs:
    """The preferences kept at ``where``, or the defaults with a note
    saying why."""
    try:
        data = tomllib.loads(where.read_text(encoding="utf-8"))

    except FileNotFoundError:
        return Prefs(
            note=f"No preferences kept yet, so the defaults are in "
            f"force; a theme chosen is kept in {where}."
        )

    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return Prefs(
            note=f"The preferences in {where} could not be read, "
            "so the defaults are in force."
        )

    # Each preference falls back on its own, so one spoilt value leaves
    # the others as they were kept.
    prefs = Prefs()
    theme = data.get("theme", DEFAULT)
    layout = data.get("layout", LAYOUTS[0])
    notes = []

    if isinstance(theme, str) and theme in NAMES:
        prefs.theme = theme

    else:
        notes.append(
            f"The theme in {where} is not one the TUI offers, "
            "so it follows the terminal."
        )

    if isinstance(layout, str) and layout in LAYOUTS:
        prefs.layout = layout

    else:
        notes.append(
            f"The layout in {where} is not one the TUI offers, "
            "so the list is over the message."
        )

    headers = data.get("headers", list(HEADERS))

    if isinstance(headers, list) and all(
        isinstance(name, str) for name in headers
    ):
        prefs.headers = headers

    else:
        notes.append(
            f"The headers in {where} are not a list of names, so the "
            f"readable view shows {', '.join(HEADERS)}."
        )

    prefs.others = {
        key: value
        for key, value in data.items()
        if key not in KNOWN and kept_as_written(value)
    }
    prefs.note = " ".join(notes)

    return prefs


# ----------------------------------------------------------------------------
def kept_as_written(value: object) -> bool:
    """Whether ``value`` is written back the way it was read: a string, a
    number, a truth value, or a list of those. A table is not."""
    if isinstance(value, list):
        return all(kept_as_written(item) for item in value)

    return isinstance(value, str | int | float | bool)


# ----------------------------------------------------------------------------
def save(where: Path, prefs: Prefs) -> None:
    """Keep ``prefs`` at ``where``, whole or not at all: written beside it
    and moved over it. Raises ``OSError`` where it cannot be written."""
    where.parent.mkdir(parents=True, exist_ok=True)
    staged = where.with_name(f"{where.name}.{os.getpid()}")

    try:
        # A JSON string, number, truth value or list is TOML as written.
        lines = [
            "# The mailctl TUI's preferences; the TUI writes this file.",
            f"theme = {json.dumps(prefs.theme)}",
            f"layout = {json.dumps(prefs.layout)}",
            f"headers = {json.dumps(prefs.headers)}",
            *(
                f"{json.dumps(key)} = {json.dumps(value)}"
                for key, value in prefs.others.items()
            ),
        ]
        staged.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(staged, where)

    except OSError:
        staged.unlink(missing_ok=True)

        raise
