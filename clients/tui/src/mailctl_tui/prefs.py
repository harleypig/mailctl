"""The TUI's settings and its state: two files, read by nothing but the TUI
(#584).

The settings file is the user's: ``$XDG_CONFIG_HOME/mailctl/tui.toml``, or
``~/.config/mailctl/tui.toml``. The TUI reads it at the start and writes
it only when asked to, by :func:`execute_save`, which changes the value on
each line it lists and nothing else, so his comments stay as he wrote
them. The state file is the TUI's: ``$XDG_STATE_HOME/mailctl/
tui-state.toml``, or ``~/.local/state/mailctl/tui-state.toml``, written
whole whenever something it remembers changes.

At the start each value is the settings file's, where it has one; else
the state file's; else the default. A value either file holds that the
TUI cannot use falls back the same way, and :func:`load` says which, in
which file, and what it may be; nothing about either file stops the TUI
starting, and neither is rewritten for it.
"""

import json
import os
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .themes import DEFAULT, NAMES

__all__ = [
    "FILE_NAME",
    "HEADERS",
    "LAYOUTS",
    "LONGEST_DELAY",
    "NEVER",
    "REFRESH_LIMITS",
    "SAVED",
    "STATE_NAME",
    "TREE_STATES",
    "Change",
    "Prefs",
    "SavePlan",
    "SaveRefused",
    "execute_save",
    "load",
    "path",
    "plan_save",
    "save_state",
    "shown",
    "state_path",
]

FILE_NAME = "tui.toml"
STATE_NAME = "tui-state.toml"

# How Mail lays out the message list and the message: one over the other,
# or side by side.
LAYOUTS = ("stacked", "side")

# Whether Mail starts with its folder tree.
TREE_STATES = ("shown", "hidden")

# The headers the readable view shows, in this order.
HEADERS = ("To", "Cc", "From", "Subject", "Date")

# The default before Cc joined it. The TUI once wrote its default into the
# settings file, so a file holding exactly this has the default, not a
# choice of the user's.
OLD_HEADERS = ["To", "From", "Subject", "Date"]

# The folder column's width: as it is by default, and its limits.
WIDTH = 10
# TODO: #601 - folder_width_limits (advanced): least and most
WIDTH_LIMITS = (6, 40)

# How long a message is open before it is marked read, in seconds, at most;
# or this word, for one the TUI never marks by itself (#519).
# TODO: #601 - longest_delay (advanced): most mark_read_after may be
LONGEST_DELAY = 60
NEVER = "never"

# How often the folders are read again by themselves, in seconds, at the
# least and at the most (#600).
# TODO: #601 - refresh_limits (advanced): least and most
REFRESH_LIMITS = (30, 3600)

# The settings the TUI changes as it runs, and so the ones a save writes.
SAVED = (
    "theme",
    "layout",
    "folder_width",
    "folder_tree",
    "filter_list",
    "mark_read_after",
)

# The first line the TUI wrote when it kept its settings in this file,
# and what a save puts in its place, that line alone.
OLD_HEADER = "# The mailctl TUI's preferences; the TUI writes this file."
NEW_HEADER = (
    "# The mailctl TUI's settings. You own this file; the TUI changes it "
    "only when you choose View, Save settings to file."
)

# A new settings file starts with what each setting is.
NEW_FILE = """\
{header}
# Each setting here wins over what the TUI remembers from the last run.
#
# theme         "terminal", "dark" or "light"
# layout        "stacked" (the list over the message) or "side"
# folder_width  the folder column's width: a whole number from 6 to 40
# folder_tree   "shown" or "hidden": the folder tree at the start
# filter_list   the filter list's height in rows, at most half the room;
#               0 puts the line under it just below the last filter
# headers       the headers a message shows, e.g. ["From", "Subject"]
# double_click_filter   true or false: a double click edits a filter
# double_click_message  true or false: a double click opens a message
# double_click_folder   true or false: a double click opens or closes a
#                       folder holding folders; false by default
# mark_read_after       how many seconds a message is open before it is
#                       marked read: 0 to 60, or "never"; 0 by default
# refresh_folders_every how many seconds from one read of the folders to
#                       the next: 30 to 3600, or "never"; 60 by default
"""


# ----------------------------------------------------------------------------
def is_name(choices: tuple[str, ...]) -> Callable[[object], bool]:
    return lambda value: isinstance(value, str) and value in choices


# ----------------------------------------------------------------------------
def is_width(value: object) -> bool:
    low, high = WIDTH_LIMITS

    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and low <= value <= high
    )


# ----------------------------------------------------------------------------
def is_names(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) for item in value
    )


# ----------------------------------------------------------------------------
def is_bool(value: object) -> bool:
    return isinstance(value, bool)


# ----------------------------------------------------------------------------
def is_count(value: object) -> bool:
    return (
        isinstance(value, int) and not isinstance(value, bool) and value >= 0
    )


# ----------------------------------------------------------------------------
def is_delay(value: object) -> bool:
    return value == NEVER or (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= LONGEST_DELAY
    )


# ----------------------------------------------------------------------------
def is_interval(value: object) -> bool:
    low, high = REFRESH_LIMITS

    return value == NEVER or (
        isinstance(value, int)
        and not isinstance(value, bool)
        and low <= value <= high
    )


# ----------------------------------------------------------------------------
def is_places(value: object) -> bool:
    return isinstance(value, dict) and all(
        isinstance(item, list) and item and all(map(is_count, item))
        for item in value.values()
    )


@dataclass(frozen=True)
class Key:
    """A value the TUI reads: what it may be, said as the user would write
    it, and which file may hold it."""

    name: str
    valid: Callable[[object], bool]
    allowed: str
    settings: bool
    state: bool


KEYS: tuple[Key, ...] = (
    Key(
        "theme",
        is_name(tuple(NAMES)),
        ", ".join(json.dumps(name) for name in NAMES),
        True,
        True,
    ),
    Key("layout", is_name(LAYOUTS), '"stacked", "side"', True, True),
    Key(
        "folder_width",
        is_width,
        "a whole number from {} to {}".format(*WIDTH_LIMITS),
        True,
        True,
    ),
    Key("folder_tree", is_name(TREE_STATES), '"shown", "hidden"', True, True),
    Key("filter_list", is_count, "a whole number, 0 or more", True, True),
    Key("headers", is_names, "a list of header names", True, False),
    # What a double click does, one switch each (#584): double_click_ finds
    # all three, here, in Prefs, and where each is read.
    Key("double_click_filter", is_bool, "true or false", True, False),
    Key("double_click_message", is_bool, "true or false", True, False),
    Key("double_click_folder", is_bool, "true or false", True, False),
    Key(
        "mark_read_after",
        is_delay,
        f"a whole number of seconds from 0 to {LONGEST_DELAY}, "
        f"or {json.dumps(NEVER)}",
        True,
        True,
    ),
    Key(
        "refresh_folders_every",
        is_interval,
        "a whole number of seconds from {} to {}, or {}".format(
            *REFRESH_LIMITS, json.dumps(NEVER)
        ),
        True,
        False,
    ),
    Key("open_folders", is_names, "a list of folder names", False, True),
    Key("next_tip", is_count, "a whole number", False, True),
    # Where each other list of tips has got to, as ``tips.Turns`` has it.
    Key(
        "tip_lists",
        is_places,
        "a table of lists of whole numbers",
        False,
        True,
    ),
)


@dataclass
class Prefs:
    """The settings in force; what the settings file itself sets, by key,
    which a save compares against; and what the status line says of the
    files: empty when both were read as kept."""

    # TODO: #601 - theme (simple): colours; in tui.toml
    theme: str = DEFAULT
    # TODO: #601 - layout (simple): list over or beside; in tui.toml
    layout: str = LAYOUTS[0]
    # TODO: #601 - folder_width (simple): folder column; in tui.toml
    folder_width: int = WIDTH
    # TODO: #601 - folder_tree (simple): tree at start; in tui.toml
    folder_tree: str = TREE_STATES[0]
    # TODO: #601 - filter_list (simple): list's rows; in tui.toml
    filter_list: int = 0
    # TODO: #601 - headers (simple): a message's; in tui.toml
    headers: list[str] = field(default_factory=lambda: list(HEADERS))
    # TODO: #601 - double_click_filter (simple): edits; in tui.toml
    double_click_filter: bool = True
    # TODO: #601 - double_click_message (simple): opens; in tui.toml
    double_click_message: bool = True
    # TODO: #601 - double_click_folder (simple): unfolds; in tui.toml
    double_click_folder: bool = False
    # TODO: #601 - mark_read_after (simple): seconds; in tui.toml
    mark_read_after: int | str = 0
    # TODO: #601 - refresh_folders_every (simple): seconds; in tui.toml
    refresh_folders_every: int | str = 60
    open_folders: list[str] = field(default_factory=list)
    next_tip: int = 0
    tip_lists: dict[str, list[int]] = field(default_factory=dict)
    settings: dict = field(default_factory=dict, compare=False)
    note: str = field(default="", compare=False)


# ----------------------------------------------------------------------------
def path() -> Path:
    """Where the user's settings are, honouring ``XDG_CONFIG_HOME`` as
    mailctl does for its own."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"

    return Path(base) / "mailctl" / FILE_NAME


# ----------------------------------------------------------------------------
def state_path() -> Path:
    """Where the TUI keeps what it remembers, honouring
    ``XDG_STATE_HOME``."""
    base = os.environ.get("XDG_STATE_HOME") or (
        Path.home() / ".local" / "state"
    )

    return Path(base) / "mailctl" / STATE_NAME


# ----------------------------------------------------------------------------
def shown(value: object) -> str:
    """``value`` as it is written in the file."""
    if isinstance(value, dict):
        items = (
            f"{shown(key)} = {shown(item)}" for key, item in value.items()
        )

        return f"{{{', '.join(items)}}}"

    return json.dumps(value)


# ----------------------------------------------------------------------------
def read(where: Path, notes: list[str]) -> dict:
    """The file at ``where`` as a table; an empty one, with a note saying
    why, where it cannot be read. The reason comes first, since a long path
    would push it off the tip row (#591)."""
    try:
        return tomllib.loads(where.read_text(encoding="utf-8"))

    except FileNotFoundError:
        return {}

    except tomllib.TOMLDecodeError as exc:
        reason, _, place = str(exc).removesuffix(")").rpartition(" (at ")
        notes.append(f"Not used: not TOML at {place}: {where} ({reason}).")

    except (OSError, UnicodeDecodeError) as exc:
        reason = getattr(exc, "strerror", None) or "it is not UTF-8"
        notes.append(f"Not used: {reason}: {where}.")

    return {}


# ----------------------------------------------------------------------------
def load(settings_at: Path, state_at: Path | None = None) -> Prefs:
    """The values in force: each the settings file's, or else the state
    file's, or else the default, with a note naming any value either file
    holds that the TUI cannot use."""
    notes: list[str] = []
    settings = read(settings_at, notes)
    state = read(state_at, notes) if state_at is not None else {}
    prefs = Prefs()

    for key in KEYS:
        for holds, data, where in (
            (key.settings, settings, settings_at),
            (key.state, state, state_at),
        ):
            if not holds or key.name not in data:
                continue

            value = data[key.name]

            if key.valid(value):
                setattr(prefs, key.name, value)

                if data is settings:
                    prefs.settings[key.name] = value

                break

            notes.append(
                f"Not used: {key.name} is {shown_briefly(value)}; it may be "
                f"{key.allowed}. It is in {where}."
            )

    if prefs.headers == OLD_HEADERS:
        prefs.headers = list(HEADERS)

    prefs.note = " ".join(notes)

    return prefs


# ----------------------------------------------------------------------------
def shown_briefly(value: object) -> str:
    words = json.dumps(value, default=str)

    # TODO: #601 - bad_value_shown (advanced): characters quoted
    return words if len(words) <= 30 else words[:29] + "…"


# ----------------------------------------------------------------------------
def write_whole(where: Path, text: str, mode: int | None = None) -> None:
    """``text`` at ``where``, whole or not at all: written beside it and
    moved over it. Raises ``OSError`` where it cannot be written."""
    where.parent.mkdir(parents=True, exist_ok=True)
    staged = where.with_name(f"{where.name}.{os.getpid()}")

    try:
        staged.write_text(text, encoding="utf-8", newline="")

        if mode is not None:
            os.chmod(staged, mode)

        os.replace(staged, where)

    except OSError:
        staged.unlink(missing_ok=True)

        raise


# ----------------------------------------------------------------------------
def save_state(where: Path, prefs: Prefs, settings_at: Path) -> None:
    """Keep what the TUI remembers at ``where``, whole. Raises
    ``OSError`` where it cannot be written."""
    values = {key.name: getattr(prefs, key.name) for key in KEYS if key.state}
    lines = [
        f"# Written by the mailctl TUI. Your settings are in {settings_at}.",
        *(f"{name} = {shown(value)}" for name, value in values.items()),
    ]
    write_whole(where, "\n".join(lines) + "\n")


# ############################################################################
# Saving the settings in force into the settings file
# ############################################################################


class SaveRefused(Exception):
    """The settings file cannot be changed as the plan said."""


@dataclass(frozen=True)
class Change:
    """One line a save changes: its key, the value the file has, as
    written, and the value it gets; ``line`` is its index in the file."""

    key: str
    old: str
    new: str
    line: int


@dataclass
class SavePlan:
    """What saving the settings in force would do to the settings file at
    ``where``: make it, with ``values``; change the lines of ``changes``;
    or nothing. ``refused`` names the keys written in a way the save does
    not rewrite, and ``error`` why the file cannot be read at all. ``text``
    is the file as read, so the save refuses a file changed since."""

    where: Path
    values: dict
    changes: list[Change] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    create: bool = False
    error: str = ""
    text: str = ""

    # ------------------------------------------------------------------------
    @property
    def can_save(self) -> bool:
        return not self.error and (self.create or bool(self.changes))


# One top-level key on one line, its value a plain string, a whole number
# or a truth value, and perhaps a comment after it.
LINE = re.compile(
    r"""^(?P<lead>[ \t]*)(?P<key>[A-Za-z0-9_-]+|"[A-Za-z0-9_-]+")"""
    r"""(?P<equals>[ \t]*=[ \t]*)"""
    r"""(?P<value>"(?:[^"\\]|\\.)*"|'[^']*'|[+-]?[0-9][0-9_]*|true|false)"""
    r"""(?P<rest>[ \t]*(?:\#.*)?)$"""
)

# The start of a table, after which no key is top level.
TABLE = re.compile(r"^[ \t]*\[")


# ----------------------------------------------------------------------------
def key_of(line: str) -> str | None:
    """The key a line sets, as a plain name, if it starts with one."""
    found = re.match(r"""^[ \t]*("?)([A-Za-z0-9_-]+)\1[ \t]*=""", line)

    return found.group(2) if found else None


# ----------------------------------------------------------------------------
def plan_save(where: Path, prefs: Prefs) -> SavePlan:
    """What saving ``prefs``'s values of :data:`SAVED` into the settings
    file at ``where`` would change: only a key the file has, at the top
    level, on one line of its own, and only where its value differs. No
    file, and it would be made with all of them."""
    values = {key: getattr(prefs, key) for key in SAVED}
    plan = SavePlan(where, values)

    try:
        plan.text = where.read_text(encoding="utf-8")

    except FileNotFoundError:
        plan.create = True

        return plan

    except (OSError, UnicodeDecodeError) as exc:
        plan.error = getattr(exc, "strerror", None) or "it is not UTF-8"

        return plan

    try:
        data = tomllib.loads(plan.text)

    except tomllib.TOMLDecodeError as exc:
        plan.error = str(exc)

        return plan

    lines = plan.text.splitlines()
    in_table = False
    found: dict[str, list[int]] = {}
    tabled: set[str] = set()

    for index, line in enumerate(lines):
        if TABLE.match(line):
            in_table = True

            continue

        key = key_of(line)

        if key not in SAVED:
            continue

        if in_table:
            tabled.add(key)

        else:
            found.setdefault(key, []).append(index)

    for key in SAVED:
        if key not in data:
            if key in tabled:
                plan.refused.append(key)

            continue

        places = found.get(key, [])
        matched = LINE.match(lines[places[0]]) if len(places) == 1 else None

        if matched is None:
            plan.refused.append(key)

            continue

        if data[key] == values[key]:
            continue

        plan.changes.append(
            Change(key, matched["value"], shown(values[key]), places[0])
        )

    return plan


# ----------------------------------------------------------------------------
def new_file(values: dict) -> str:
    return (
        NEW_FILE.format(header=NEW_HEADER)
        + "\n".join(f"{key} = {shown(value)}" for key, value in values.items())
        + "\n"
    )


# ----------------------------------------------------------------------------
def execute_save(plan: SavePlan) -> list[str]:
    """Carry ``plan`` out: the file made whole, or each line it lists given
    its new value and nothing else changed, but the old first line the TUI
    wrote. Returns the keys saved. Raises ``SaveRefused`` where the file
    has changed since the plan, and ``OSError`` where it cannot be
    written; either way the file is as it was."""
    if plan.create:
        if plan.where.exists():
            raise SaveRefused("a settings file has been made since")

        write_whole(plan.where, new_file(plan.values))

        return list(plan.values)

    if not plan.can_save:
        return []

    try:
        text = plan.where.read_text(encoding="utf-8")
        mode = plan.where.stat().st_mode & 0o7777

    except (OSError, UnicodeDecodeError) as exc:
        raise SaveRefused("the file can no longer be read") from exc

    if text != plan.text:
        raise SaveRefused("the file has changed since; look again")

    lines = text.splitlines(keepends=True)

    for change in plan.changes:
        body = lines[change.line].rstrip("\r\n")
        ending = lines[change.line][len(body) :]
        matched = LINE.match(body)

        if matched is None:
            raise SaveRefused(f"the line for {change.key} has changed")

        lines[change.line] = (
            body[: matched.start("value")]
            + change.new
            + body[matched.end("value") :]
            + ending
        )

    if lines and lines[0].rstrip("\r\n") == OLD_HEADER:
        lines[0] = NEW_HEADER + lines[0][len(OLD_HEADER) :]

    written = "".join(lines)
    check(text, written, plan)
    write_whole(plan.where, written, mode)

    return [change.key for change in plan.changes]


# ----------------------------------------------------------------------------
def check(before: str, after: str, plan: SavePlan) -> None:
    """That ``after`` reads as ``before`` but for the values changed."""
    try:
        old = tomllib.loads(before)
        new = tomllib.loads(after)

    except tomllib.TOMLDecodeError as exc:
        raise SaveRefused("the change would not read back") from exc

    for change in plan.changes:
        old[change.key] = plan.values[change.key]

    if old != new:
        raise SaveRefused("the change would not read back as planned")
