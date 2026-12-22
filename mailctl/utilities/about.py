"""Which mailctl this is: its version, its commit, and what it runs on.

An installed release is named by its version alone. A source checkout is
between releases, so its commit is given too, read from git's own files
beside the package: no git program is needed, and what cannot be read is
no commit rather than a failure.
"""

import platform
import re
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, requires, version
from pathlib import Path

from .. import __version__

__all__ = ["About", "Library", "describe", "libraries", "source_commit"]

# The directory holding the package: a checkout's root, or site-packages.
ROOT = Path(__file__).resolve().parents[2]

# A commit's whole name, in SHA-1 or SHA-256.
COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")

# The name a requirement starts with (PEP 508).
REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Library:
    """A library mailctl is built on, at the version installed."""

    name: str
    version: str


# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class About:
    """This mailctl. ``commit`` is the whole hash a source checkout is at,
    or None for an installed copy."""

    version: str
    commit: str | None
    python: str
    libraries: tuple[Library, ...]


# ----------------------------------------------------------------------------
def describe() -> About:
    """What this process is running. Reads local files only."""
    return About(
        version=__version__,
        commit=source_commit(),
        python=platform.python_version(),
        libraries=libraries(),
    )


# ----------------------------------------------------------------------------
def libraries() -> tuple[Library, ...]:
    """mailctl's declared dependencies, in order, as installed.

    An extra's are left out, and so is one this platform did not need.
    Empty where mailctl itself is not installed, since the declaration is
    read from its metadata.
    """
    try:
        declared = requires("mailctl") or []

    except PackageNotFoundError:
        return ()

    found = []

    for requirement in declared:
        _, _, marker = requirement.partition(";")
        name = REQUIREMENT_NAME.match(requirement)

        if name is None or "extra" in marker:
            continue

        try:
            found.append(Library(name.group(), version(name.group())))

        except PackageNotFoundError:
            continue

    return tuple(found)


# ----------------------------------------------------------------------------
def source_commit(root: Path = ROOT) -> str | None:
    """The commit checked out at ``root``, or None where there is none.

    Only ``root`` itself is looked in, never the directories above it: a
    venv kept inside another project is under that project's repository,
    whose commit is not mailctl's.
    """
    try:
        found = _head(root / ".git")

    except (OSError, ValueError):
        return None

    return found if COMMIT.fullmatch(found) else None


# ----------------------------------------------------------------------------
def _head(git: Path) -> str:
    """What HEAD names, by gitrepository-layout(5); "" for a branch with
    no commit."""
    if git.is_file():
        pointer = _read(git)

        # A worktree's .git is a file naming its directory.
        if not pointer.startswith("gitdir: "):
            return ""

        git = git.parent / pointer.removeprefix("gitdir: ")

    head = _read(git / "HEAD")

    if not head.startswith("ref: "):
        return head

    ref = head.removeprefix("ref: ")

    # A worktree has its own HEAD; its branches are the main checkout's.
    shared = git / "commondir"
    common = git / _read(shared) if shared.is_file() else git

    # A loose ref is newer than the packed line it leaves behind.
    if (common / ref).is_file():
        return _read(common / ref)

    for line in _read(common / "packed-refs").splitlines():
        commit, _, name = line.partition(" ")

        if name == ref:
            return commit

    return ""


# ----------------------------------------------------------------------------
def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()
