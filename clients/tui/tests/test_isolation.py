"""No TUI test can give the API it starts the user's own account (#758).

The TUI opens no connection; the API it starts does, in another process,
from the settings it inherits. So what has to hold here is that those are
never the user's, even after an undo. What a test may reach directly is the
root suite's ``net_guard``, which has nothing to guard in this one.

The undo is replayed in a pytest process of its own, on a machine whose user
has a made-up account under ``.invalid``. The program that stands in for the
API only prints the settings it was given: nothing here connects.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import suite_isolation
from mailctl_tui.app import MailctlApp
from textual.worker import WorkerFailed

HERE = Path(__file__).parent

REPLAY = """
import os
import subprocess
import sys

import pytest

PRINTS = "import os; print(os.environ.get('MAILCTL_HOST'))" \\
    "; print(os.environ['XDG_CONFIG_HOME'])"


def test_it(monkeypatch):
    monkeypatch.setenv("MAILCTL_HOST", "127.0.0.1")
    {undo}

    print("STARTED", flush=True)
    subprocess.run([sys.executable, "-c", PRINTS], check=True)
"""

# The isolation taken away before the conftest that installs it loads.
NO_ISOLATION = """
import os
import sys

sys.path.append(os.environ["SHARED"])

import suite_isolation

suite_isolation.isolate = lambda **_: None
"""


# ----------------------------------------------------------------------------
@pytest.fixture
def replay(tmp_path):
    """Run one test that undoes its setup with ``undo``; its output."""
    where = tmp_path / "replay"
    case = where / "case"
    case.mkdir(parents=True)
    (where / "no_isolation.py").write_text(NO_ISOLATION, encoding="utf-8")

    def run(undo: str, *removed: str) -> str:
        (case / "test_it.py").write_text(
            textwrap.dedent(REPLAY).replace("{undo}", undo), encoding="utf-8"
        )

        # -P keeps the working directory off the path: ``conftest`` has to
        # be this suite's.
        done = subprocess.run(
            [
                *(sys.executable, "-P", "-m", "pytest", "-q", "-s"),
                *("-p", "no:cacheprovider", "-p", "no:asyncio"),
                *(word for name in removed for word in ("-p", name)),
                *("-p", "conftest", "--rootdir", str(where), str(case)),
            ],
            cwd=where,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(tmp_path / "home"),
                "TMPDIR": str(tmp_path),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": os.pathsep.join([str(HERE), str(where)]),
                "SHARED": str(Path(suite_isolation.__file__).parent),
                "XDG_CONFIG_HOME": str(tmp_path / "the-users"),
                "MAILCTL_HOST": "mail.example.invalid",
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

        # The suite's own directory goes with the run that made it.
        assert not list(tmp_path.glob("mailctl-suite-*"))

        return done.stdout + done.stderr

    return run


# pytest's own undo, reached past the one the suite refuses.
PAST_THE_REFUSAL = "pytest.MonkeyPatch.undo(monkeypatch)"


# ----------------------------------------------------------------------------
def test_an_undo_is_refused(replay):
    """Red if a test can undo its fixtures and go on to start an API."""
    said = replay("monkeypatch.undo()")

    assert "UndoRefused" in said
    assert "STARTED\n" not in said


# ----------------------------------------------------------------------------
def test_an_undo_gives_back_no_real_settings(replay, tmp_path):
    """Red if the isolation is a monkeypatch, which an undo takes away."""
    said = replay(PAST_THE_REFUSAL)

    assert "STARTED\nNone\n" in said
    assert "mailctl-suite-" in said
    assert "mail.example.invalid" not in said
    assert str(tmp_path / "the-users") not in said


# ----------------------------------------------------------------------------
def test_without_the_isolation_the_user_is_given_back(replay, tmp_path):
    """Red if the replay hides the user's settings for a reason of its own,
    which would make the test above pass with nothing protected."""
    said = replay(PAST_THE_REFUSAL, "no_isolation")

    assert f"STARTED\nmail.example.invalid\n{tmp_path / 'the-users'}\n" in said


# ----------------------------------------------------------------------------
def test_a_scoped_change_undoes_only_itself(monkeypatch):
    """Red if the refusal reaches ``context()``."""
    monkeypatch.setenv("ISOLATION_PROBE", "outer")

    with monkeypatch.context() as patch:
        patch.setenv("ISOLATION_PROBE", "inner")

    assert os.environ["ISOLATION_PROBE"] == "outer"


# ----------------------------------------------------------------------------
async def test_an_api_that_could_find_the_users_config_is_refused():
    """Red if the app can start its API with an environment that leaves the
    user's configuration in reach. The program named does nothing."""
    app = MailctlApp([sys.executable, "-c", ""], env={"PATH": ""})

    with pytest.raises(WorkerFailed, match="NotIsolated"):
        async with app.run_test():
            pass
