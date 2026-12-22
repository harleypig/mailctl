"""``utilities.about``: which mailctl this is, and what it is built on.

The commit is read from git's own files beside the package, so each layout
a checkout can have is made here with git and compared with what git says.
"""

import importlib.metadata
import os
import platform
import subprocess
import tomllib
from pathlib import Path

import pytest

import mailctl
from mailctl.utilities import about

ROOT = Path(__file__).resolve().parent.parent


# ----------------------------------------------------------------------------
def git(where: Path, *argv: str) -> str:
    """Run git in ``where`` with no configuration but what is given here."""
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "init.defaultBranch=main",
            *argv,
        ],
        cwd=where,
        env={
            **kept,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        },
        capture_output=True,
        text=True,
        check=True,
    )

    return done.stdout.strip()


# ----------------------------------------------------------------------------
@pytest.fixture
def checkout(tmp_path) -> Path:
    """A repository on a branch with a slash in its name, one commit in."""
    path = tmp_path / "checkout"
    path.mkdir()
    git(path, "init", "--quiet")
    git(path, "checkout", "--quiet", "-b", "feature/one")
    git(path, "commit", "--quiet", "--allow-empty", "-m", "one")

    return path


# ############################################################################
# The commit
# ############################################################################


# ----------------------------------------------------------------------------
def test_this_checkouts_commit_is_the_one_git_names():
    """Run in a worktree or a clone, as the suite is; red if ``describe``
    looks anywhere but beside the package."""
    assert about.describe().commit == git(ROOT, "rev-parse", "HEAD")


# ----------------------------------------------------------------------------
def test_the_commit_does_not_depend_on_the_working_directory(
    checkout, monkeypatch
):
    before = about.describe().commit
    monkeypatch.chdir(checkout)

    assert about.describe().commit == before


# ----------------------------------------------------------------------------
def test_a_branch_a_packed_ref_and_a_detached_head_are_read(checkout):
    head = git(checkout, "rev-parse", "HEAD")

    assert about.source_commit(checkout) == head

    git(checkout, "pack-refs", "--all")

    assert not (checkout / ".git/refs/heads/feature/one").exists()
    assert about.source_commit(checkout) == head

    git(checkout, "checkout", "--quiet", "--detach")

    assert about.source_commit(checkout) == head


# ----------------------------------------------------------------------------
def test_a_moved_branch_wins_over_its_packed_ref(checkout):
    """git leaves the old packed line in place when a branch moves on."""
    git(checkout, "pack-refs", "--all")
    git(checkout, "commit", "--quiet", "--allow-empty", "-m", "two")

    assert about.source_commit(checkout) == git(checkout, "rev-parse", "HEAD")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("packed", [False, True])
def test_a_worktree_reads_its_own_head_not_the_main_checkouts(
    checkout, tmp_path, packed
):
    """There ``.git`` is a file, and the branch is in the main checkout's
    directory; red if either pointer is not followed."""
    tree = tmp_path / "tree"
    git(checkout, "worktree", "add", "--quiet", "-b", "other", str(tree))
    git(tree, "commit", "--quiet", "--allow-empty", "-m", "two")

    if packed:
        git(checkout, "pack-refs", "--all")

    assert (tree / ".git").is_file()
    assert about.source_commit(tree) == git(tree, "rev-parse", "HEAD")
    assert about.source_commit(tree) != about.source_commit(checkout)


# ----------------------------------------------------------------------------
def test_a_directory_inside_someone_elses_checkout_has_no_commit(checkout):
    """A venv kept in a project is under that project's ``.git``; its
    commit is not mailctl's, so only the directory itself is looked in."""
    inside = checkout / ".venv" / "site-packages"
    inside.mkdir(parents=True)

    assert about.source_commit(inside) is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "files",
    [
        {},
        {".git": "gitdir: /nowhere/at/all\n"},
        {".git": "not what git writes\n"},
        {".git/config": ""},
        {".git/HEAD": "ref: refs/heads/unborn\n"},
        {".git/HEAD": "ref: refs/heads/.invalid\n"},
        {".git/HEAD": "nonsense\n"},
        {".git/HEAD": "\udcff\udcfe"},
    ],
    ids=[
        "no-git",
        "gitdir-gone",
        "gitdir-malformed",
        "no-head",
        "no-commit-yet",
        "reftable",
        "head-malformed",
        "head-not-text",
    ],
)
def test_what_cannot_be_read_is_no_commit_and_no_failure(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))

    assert about.source_commit(tmp_path) is None


# ############################################################################
# The versions
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_libraries_are_the_declared_dependencies_as_installed():
    """Against pyproject.toml, so a dependency added there is reported
    without a list here; the dev extra's are not what mailctl runs on."""
    with (ROOT / "pyproject.toml").open("rb") as source:
        declared = tomllib.load(source)["project"]["dependencies"]

    record = about.describe()
    names = [library.name for library in record.libraries]

    assert names
    assert [
        line.startswith(name)
        for line, name in zip(declared, names, strict=True)
    ] == [True] * len(names)

    for library in record.libraries:
        assert library.version == importlib.metadata.version(library.name)

    assert record.version == mailctl.__version__
    assert record.python == platform.python_version()


# ----------------------------------------------------------------------------
def test_an_extra_and_a_library_not_installed_are_left_out(monkeypatch):
    monkeypatch.setattr(
        about,
        "requires",
        lambda _name: [
            "sievelib<2,>=1.5.0",
            'no-such-library; python_version < "3"',
            'pytest>=8.0; extra == "dev"',
        ],
    )

    assert [found.name for found in about.libraries()] == ["sievelib"]


# ----------------------------------------------------------------------------
def test_a_bare_source_tree_has_no_libraries_to_name(monkeypatch):
    """Nothing installed, so nothing declares what mailctl needs."""

    def not_installed(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(about, "requires", not_installed)

    assert about.libraries() == ()
