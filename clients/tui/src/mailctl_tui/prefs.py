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

__all__ = ["FILE_NAME", "Prefs", "load", "path", "save"]

FILE_NAME = "tui.toml"


@dataclass
class Prefs:
    """The preferences in force, and what the status line says of them:
    empty when they were read as kept."""

    theme: str = DEFAULT
    note: str = field(default="", compare=False)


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

    theme = data.get("theme", DEFAULT)

    if not isinstance(theme, str) or theme not in NAMES:
        return Prefs(
            note=f"The theme in {where} is not one the TUI offers, "
            "so it follows the terminal."
        )

    return Prefs(theme=theme)


# ----------------------------------------------------------------------------
def save(where: Path, prefs: Prefs) -> None:
    """Keep ``prefs`` at ``where``, whole or not at all: written beside it
    and moved over it. Raises ``OSError`` where it cannot be written."""
    where.parent.mkdir(parents=True, exist_ok=True)
    staged = where.with_name(f"{where.name}.{os.getpid()}")

    try:
        staged.write_text(
            "# The mailctl TUI's preferences; the TUI writes this file.\n"
            f"theme = {json.dumps(prefs.theme)}\n",
            encoding="utf-8",
        )
        os.replace(staged, where)

    except OSError:
        staged.unlink(missing_ok=True)

        raise
