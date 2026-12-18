"""scripts/publish_gate.py, the check before an image is published.

The decision is tested as a pure function over what the gate reads, so
each refusal is pinned without GitHub. The two git reads run against a
throwaway repository, so ``version_at`` and ``on_branch`` are exercised as
the workflow calls them. Reading check runs needs GitHub and is not here;
the PR's dry run calls it in advisory mode.
"""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "publish_gate.py"


def _load():
    spec = importlib.util.spec_from_file_location("publish_gate", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = _load()


def _run(
    name,
    conclusion: str | None = "success",
    status="completed",
    app="github-actions",
):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "app": {"slug": app},
    }


GREEN = {"Lint": [_run("Lint")], "Test": [_run("Test")]}


def _refusals(tag="v1.1.0", version="1.1.0", on_default=True, runs=None):
    return gate.refusals(
        tag, version, on_default, GREEN if runs is None else runs, "master"
    )


def test_pass_when_every_condition_holds():
    assert _refusals() == []


def test_version_mismatch_is_refused():
    [message] = _refusals(version="1.0.1")
    assert message.startswith("version:")
    assert "v1.1.0" in message and "1.0.1" in message


@pytest.mark.parametrize("tag", ["1.1.0", "v1.1", "v1.1.0-rc1", "v1.1.0x"])
def test_a_tag_that_is_not_vxyz_is_refused(tag):
    [message] = _refusals(tag=tag)
    assert "is not vX.Y.Z" in message


def test_a_commit_off_the_branch_is_refused():
    [message] = _refusals(on_default=False)
    assert message == "branch: the tagged commit is not on master"


@pytest.mark.parametrize(
    "run",
    [
        _run("Test", conclusion="cancelled"),
        _run("Test", conclusion="failure"),
        _run("Test", conclusion="skipped"),
        _run("Test", conclusion=None, status="in_progress"),
    ],
)
def test_a_test_check_that_did_not_succeed_is_refused(run):
    [message] = _refusals(runs={"Lint": [_run("Lint")], "Test": [run]})
    assert message.startswith("checks: Test is ")
    assert "not success" in message


def test_a_missing_check_is_refused():
    [message] = _refusals(runs={"Lint": [_run("Lint")]})
    assert message == "checks: no Test check on this commit"


def test_a_check_from_another_app_does_not_count():
    runs = {"Lint": [_run("Lint")], "Test": [_run("Test", app="other")]}
    [message] = _refusals(runs=runs)
    assert message == "checks: no Test check on this commit"


def test_every_failing_condition_is_named():
    found = _refusals(version="1.0.1", on_default=False, runs={})
    assert [m.split(":")[0] for m in found] == [
        "version",
        "branch",
        "checks",
        "checks",
    ]


# ----------------------------------------------------------------------------
@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository with master at 1.0.1 and a side branch at 1.1.0."""

    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    work = tmp_path / "repo"
    work.mkdir()
    monkeypatch.chdir(work)

    def git(*args):
        return subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(version):
        (work / "pyproject.toml").write_text(
            f'[project]\nname = "x"\nversion = "{version}"\n'
        )
        git("add", "pyproject.toml")
        git("commit", "-q", "-m", version)
        return git("rev-parse", "HEAD")

    git("init", "-q", "-b", "master")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "test")
    on_master = commit("1.0.1")
    git("checkout", "-q", "-b", "side")
    off_master = commit("1.1.0")
    return {"on": on_master, "off": off_master}


def test_version_at_reads_the_commit_not_the_tree(repo):
    assert gate.version_at(repo["on"]) == "1.0.1"
    assert gate.version_at(repo["off"]) == "1.1.0"


def test_on_branch(repo):
    assert gate.on_branch(repo["on"], "master") is True
    assert gate.on_branch(repo["off"], "master") is False


def test_on_branch_raises_when_git_cannot_answer(repo):
    with pytest.raises(gate.GateError):
        gate.on_branch(repo["on"], "no-such-ref")
