"""scripts/publish_gate.py, the check before an image is published.

The decision is tested as a pure function over what the gate reads, so
each refusal is pinned without GitHub. The two git reads run against a
throwaway repository, so ``version_at`` and ``on_branch`` are exercised as
the workflow calls them, and so is ``main``, whose exit status is what the
workflow acts on. Reading check runs needs GitHub: here only the path it
asks for is pinned, and the PR's dry run calls it in advisory mode.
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


# Right after a merge the aggregate Test check has no run yet, so a missing
# check is the likeliest first refusal. It must read as "not finished,
# re-run", never as "never ran": goes red if the message loses either half.
MISSING_TEST = (
    "checks: no Test check on this commit yet, so it may not have "
    "finished; when it has passed on this commit, re-run this workflow"
)


def test_a_missing_check_is_refused_as_maybe_not_finished():
    [message] = _refusals(runs={"Lint": [_run("Lint")]})
    assert message == MISSING_TEST


def test_a_check_from_another_app_does_not_count():
    runs = {"Lint": [_run("Lint")], "Test": [_run("Test", app="other")]}
    [message] = _refusals(runs=runs)
    assert message == MISSING_TEST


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


# ----------------------------------------------------------------------------
# main() is what the workflow runs, and its exit status is the whole gate:
# a refusal that exits 0 lets Push, Run and Promote publish. Each test below
# names the break it goes red on. The check-run read is faked; the git reads
# are real, against the ``repo`` fixture.
def _green(monkeypatch):
    monkeypatch.setattr(
        gate, "check_runs", lambda _repo, _sha, name: GREEN[name]
    )


def _main(sha, tag="v1.0.1", advisory=False):
    argv = ["--tag", tag, "--sha", sha, "--repo", "o/r"]
    argv += ["--branch-ref", "master"]
    return gate.main([*argv, "--advisory"] if advisory else argv)


# Red if a pass stops exiting 0, or stops printing its line to stdout.
def test_main_passes_a_good_commit_and_says_so(repo, monkeypatch, capsys):
    _green(monkeypatch)
    assert _main(repo["on"]) == 0
    out = capsys.readouterr()
    assert out.out.startswith("publish gate: pass: v1.0.1 at ")
    assert out.err == ""


# Red if a refusal exits anything but 1 outside --advisory, or if the pass
# line is printed while refusals were found.
def test_main_exits_1_on_a_refused_tag(repo, monkeypatch, capsys):
    _green(monkeypatch)
    assert _main(repo["off"], tag="v1.1.0") == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "publish gate: refused: v1.1.0 at " in out.err
    assert "branch: the tagged commit is not on master" in out.err


# Red if --advisory stops reporting the refusal, stops exiting 0 on one, or
# prints the pass line over it.
def test_main_advisory_reports_a_refusal_and_exits_0(
    repo, monkeypatch, capsys
):
    _green(monkeypatch)
    assert _main(repo["off"], tag="v1.1.0", advisory=True) == 0
    out = capsys.readouterr()
    assert out.out == ""
    assert "branch: the tagged commit is not on master" in out.err


# Red if "cannot evaluate" exits anything but 2, including under --advisory:
# a dry run that cannot read the check runs must still fail, or the token
# problem it exists to catch passes unseen until the release.
@pytest.mark.parametrize("advisory", [False, True])
def test_main_exits_2_when_it_cannot_evaluate(
    repo, monkeypatch, capsys, advisory
):
    def fail(*_):
        raise gate.GateError("gh api failed: HTTP 403")

    monkeypatch.setattr(gate, "check_runs", fail)
    assert _main(repo["on"], advisory=advisory) == 2
    out = capsys.readouterr()
    assert out.out == ""
    assert "cannot evaluate: gh api failed: HTTP 403" in out.err


# ``--sha`` may name an annotated tag object rather than its commit. Red if
# the ``^{commit}`` peel is dropped: the check runs would then be asked for
# under the tag object's id, where none exist.
def test_main_peels_an_annotated_tag_to_its_commit(repo, monkeypatch):
    subprocess.run(
        ["git", "tag", "-a", "v1.0.1", "-m", "v1.0.1", repo["on"]],
        check=True,
        capture_output=True,
    )
    tag_object = subprocess.run(
        ["git", "rev-parse", "v1.0.1"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert tag_object != repo["on"]

    asked = []

    def runs(_repo, sha, name):
        asked.append(sha)
        return GREEN[name]

    monkeypatch.setattr(gate, "check_runs", runs)
    assert _main(tag_object) == 0
    assert set(asked) == {repo["on"]}


# Red if the request stops asking for only the latest run of each check:
# with ``filter=all`` an old failed run that a re-run superseded would be
# read too, and refuse a commit whose check has since passed.
def test_check_runs_asks_for_the_latest_run_of_the_named_check(
    monkeypatch,
):
    called = []

    def fake_run(args):
        called.append(args)
        return '{"check_runs": []}'

    monkeypatch.setattr(gate, "run", fake_run)
    assert gate.check_runs("o/r", "abc123", "Test") == []

    [[gh, api, path]] = called
    assert (gh, api) == ("gh", "api")
    assert path.startswith("repos/o/r/commits/abc123/check-runs?")
    query = path.split("?", 1)[1].split("&")
    assert "check_name=Test" in query
    assert "filter=latest" in query
