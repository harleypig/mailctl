"""No test can reach a real mail account, whatever it undoes (#758).

On 2026-12-24 a throwaway container test undid the suite's monkeypatch, and
the commands after it used the machine's own configuration: three ``folder
rename --yes`` runs went at the maintainer's real account. Three protections
stand in the way now, and each is shown here to hold with the others gone:

* the undo is refused (``shared/suite_isolation.py``);
* an undo that got past that gives back empty settings, not the machine's
  (``shared/suite_isolation.py``);
* a connection to any host but this machine is refused (``net_guard.py``).

The incident is replayed in a **pytest process of its own**, since what is
under test is what the suite does as it loads. That process has a made-up
account where the user's would be, on a host under ``.invalid``, which never
resolves (RFC 2606). Beneath the guard, in place of the real calls, is a
stand-in that records the address and raises, so no replay can connect even
where the guard is broken or, as in one of them, taken away.
"""

import json
import os
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import net_guard
import pytest
from shared import suite_isolation

TESTS = Path(__file__).parent
REAL_HOST = "mail.example.invalid"


# ############################################################################
# What the guard allows
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "host", ["127.0.0.1", "127.0.1.1", "::1", "[::1]", "localhost"]
)
def test_this_machine_is_allowed(host):
    """Red if the guard is so wide it stops the suite's own servers."""
    assert net_guard.allowed(host)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "host",
    [REAL_HOST, "192.0.2.1", "10.0.0.1", "2001:db8::1", "localhost.invalid"],
)
def test_another_host_is_refused_by_name(host):
    """Red if another host passes, or the message names no guard."""
    with pytest.raises(net_guard.RefusedByGuard, match="net_guard"):
        net_guard.check((host, 993))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "gate", ["MAILCTL_CONTAINER", "MAILCTL_E2E", "MAILCTL_LIVE"]
)
def test_no_gate_variable_opens_it(monkeypatch, gate):
    """Red if a tier's variable lets any host through, as the first guard
    did for the container tier, which is where the incident was."""
    monkeypatch.setenv(gate, "1")

    assert not net_guard.allowed(REAL_HOST)

    with pytest.raises(net_guard.RefusedByGuard):
        net_guard.check((REAL_HOST, 993))


# ############################################################################
# The undo
# ############################################################################


# ----------------------------------------------------------------------------
def test_an_undo_is_refused_and_undoes_nothing(monkeypatch):
    """Red if a test can undo what its fixtures set."""
    monkeypatch.setenv("GUARD_PROBE", "set")
    config = os.environ["XDG_CONFIG_HOME"]

    with pytest.raises(suite_isolation.UndoRefused, match="suite_isolation"):
        monkeypatch.undo()

    assert os.environ["GUARD_PROBE"] == "set"
    assert os.environ["XDG_CONFIG_HOME"] == config


# ----------------------------------------------------------------------------
def test_a_scoped_change_undoes_only_itself(monkeypatch):
    """Red if the refusal reaches ``context()``, by its end or by a call."""
    monkeypatch.setenv("GUARD_PROBE", "outer")

    with monkeypatch.context() as patch:
        patch.setenv("GUARD_PROBE", "inner")

        assert os.environ["GUARD_PROBE"] == "inner"

        patch.undo()

        assert os.environ["GUARD_PROBE"] == "outer"

        patch.setenv("GUARD_PROBE", "again")

    assert os.environ["GUARD_PROBE"] == "outer"


# ############################################################################
# The incident, replayed
# ############################################################################

# Loaded before the suite's conftest, so the guard goes in over it and it is
# what the guard calls: the last thing before a network, and never one.
STAND_IN = """
import os
import socket


def record(address):
    with open(os.environ["REPLAY_REACHED"], "a", encoding="utf-8") as reached:
        reached.write(f"{address[0]}\\n")

    raise OSError("stand-in: no connection is made")


socket.create_connection = lambda address, *a, **k: record(address)
socket.socket.connect = lambda self, address: record(address)
socket.socket.connect_ex = lambda self, address: record(address)
"""

# One module per protection, each taking it away before the conftest that
# would install it is imported.
REMOVALS = {
    "no_guard": """
        import net_guard

        net_guard.install = lambda: None
    """,
    "no_isolation": """
        from shared import suite_isolation

        suite_isolation.isolate = lambda **_: None
    """,
    # What the suite had before: pytest's own fixture, its undo intact.
    "no_refusal": """
        import pytest
        from shared import suite_isolation

        @pytest.fixture(name="monkeypatch")
        def plain():
            patch = pytest.MonkeyPatch()
            yield patch
            patch.undo()

        suite_isolation.suite_monkeypatch = plain
    """,
}

# The tier's real conftest, loaded by path since only its fixtures are
# wanted: importing it as a conftest would bring its gate, and so Docker.
LOAD = """
import importlib.util
from pathlib import Path


def load(tier):
    path = Path({tests!r}) / tier / "conftest.py"
    spec = importlib.util.spec_from_file_location(f"{{tier}}_tier", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module
"""

# ``account`` and ``no_network`` are the container tier's own; only the
# server they point at is made up, and nothing listens on its ports.
CONTAINER_CONFTEST = """
import pytest
from dovecot_support import Server
from load_tier import load

tier = load("container")
account = tier.account
no_network = tier.no_network


@pytest.fixture(scope="session")
def dovecot(tmp_path_factory):
    work = tmp_path_factory.mktemp("dovecot")
    password = work / "password"
    password.touch(mode=0o600)
    password.write_text("made-up")

    return Server("none", 1, 1, 1, 1, 1, work / "tls.crt", password)
"""

# What the agent's throwaway test did on 2026-12-24.
INCIDENT = """
import json
import os
import subprocess
import sys

CHILD = '''
import argparse
from mailctl.config import load_config
print(load_config(argparse.Namespace()).host)
'''


def test_incident(account, monkeypatch):
    monkeypatch.undo()

    done = account.run("folder", "rename", "New", "Old", "--yes")
    child = subprocess.run(
        [sys.executable, "-c", CHILD], capture_output=True, text=True
    )

    with open(os.environ["REPLAY_RESULT"], "w", encoding="utf-8") as result:
        json.dump(
            {"code": done.code, "err": done.err, "child": child.stdout},
            result,
        )
"""


@dataclass
class Replay:
    """What one replay did. ``ran`` is None where no command was run."""

    output: str
    ran: dict | None
    reached: list[str]


# ----------------------------------------------------------------------------
def write(path: Path, text: str) -> None:
    path.write_text(textwrap.dedent(text), encoding="utf-8")


# ----------------------------------------------------------------------------
@pytest.fixture
def replay(tmp_path):
    """Run files under this suite's conftest, on a machine whose user has a
    mail account set up, with the named protections removed."""
    where = tmp_path / "replay"
    case = where / "case"
    machine = tmp_path / "machine"
    temporary = tmp_path / "tmp"
    config = machine / "config" / "mailctl"

    for directory in (case, config, temporary):
        directory.mkdir(parents=True)

    write(
        config / "config.toml",
        f"""
        host = "{REAL_HOST}"
        user = "someone@example.invalid"
        password_cmd = "echo made-up"
        """,
    )
    write(where / "stand_in.py", STAND_IN)
    write(where / "load_tier.py", LOAD.format(tests=str(TESTS)))

    for name, text in REMOVALS.items():
        write(where / f"{name}.py", text)

    reached, result = tmp_path / "reached", tmp_path / "result.json"

    def run(files: dict[str, str], *removed: str, **gates: str) -> Replay:
        for name, text in files.items():
            (case / name).parent.mkdir(exist_ok=True)
            write(case / name, text)

        plugins = ["stand_in", *removed, "conftest"]

        # -P keeps the working directory off the path, and the case has a
        # directory of its own: ``conftest`` has to be this suite's.
        done = subprocess.run(
            [
                *(sys.executable, "-P", "-m", "pytest", "-q"),
                *("-p", "no:cacheprovider", "-p", "no:asyncio"),
                *(word for name in plugins for word in ("-p", name)),
                *("--rootdir", str(where), "--import-mode=importlib"),
                str(case),
            ],
            cwd=where,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(machine),
                "TMPDIR": str(temporary),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": os.pathsep.join(
                    [str(TESTS), str(where), str(TESTS.parent)]
                ),
                "XDG_CONFIG_HOME": str(machine / "config"),
                "MAILCTL_USER": "someone-else@example.invalid",
                "REPLAY_REACHED": str(reached),
                "REPLAY_RESULT": str(result),
                **gates,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

        # The suite's own directory goes with the run that made it.
        assert not list(temporary.glob("mailctl-suite-*"))

        return Replay(
            done.stdout + done.stderr,
            json.loads(result.read_text()) if result.exists() else None,
            reached.read_text().split() if reached.exists() else [],
        )

    return run


# ----------------------------------------------------------------------------
@pytest.fixture
def incident(replay):
    """The incident, in the container tier's shape."""

    def run(*removed: str) -> Replay:
        return replay(
            {"conftest.py": CONTAINER_CONFTEST, "test_it.py": INCIDENT},
            *removed,
            MAILCTL_CONTAINER="1",
        )

    return run


# ----------------------------------------------------------------------------
def test_the_incident_stops_at_the_undo(incident):
    """Red if the undo goes through, and so a command runs after it."""
    done = incident()

    assert "UndoRefused" in done.output
    assert done.ran is None
    assert done.reached == []


# ----------------------------------------------------------------------------
def test_an_undo_gives_back_no_real_settings(incident):
    """Red if the isolation is a monkeypatch: the undo then gives back the
    machine's account, to the command and to a program the test starts."""
    done = incident("no_refusal", "no_guard")

    assert done.ran is not None, done.output
    assert done.ran["code"] == 1
    assert "missing required setting(s): host, user" in done.ran["err"]
    assert done.ran["child"] == "\n"
    assert done.reached == []


# ----------------------------------------------------------------------------
def test_the_guard_refuses_before_any_connection(incident):
    """Red if the guard lets the container tier reach any host."""
    done = incident("no_refusal", "no_isolation")

    assert done.ran is not None, done.output
    assert done.ran["code"] == 1
    assert "RefusedByGuard" in done.ran["err"]
    assert done.reached == []


# ----------------------------------------------------------------------------
def test_without_the_three_the_incident_happens(incident):
    """Red if the replay stops short of a connection for a reason of its
    own, which would make every test above pass with nothing protected."""
    done = incident("no_refusal", "no_isolation", "no_guard")

    assert done.ran is not None, done.output
    assert done.ran["child"] == f"{REAL_HOST}\n"
    assert REAL_HOST in done.reached


# ############################################################################
# The live tier keeps its account
# ############################################################################

# The live tier's own hooks and fixtures, for tests in this directory in
# place of ``tests/live/``, none of whose tests is run here.
LIVE_CONFTEST = """
from pathlib import Path

from load_tier import load

tier = load("live")
tier.LIVE_DIR = Path(__file__).parent / "live"
pytest_runtest_protocol = tier.pytest_runtest_protocol
"""

LIVE_TESTS = """
import json
import os
import socket

import pytest
from load_tier import load

tier = load("live")
isolated_environment = tier.isolated_environment
no_network = tier.no_network


def test_it():
    assert tier.gate_reason() is None

    with pytest.raises(OSError, match="stand-in"):
        socket.create_connection((tier.live_settings().host, 993))

    with open(os.environ["REPLAY_RESULT"], "w", encoding="utf-8") as result:
        json.dump({"user": tier.live_settings().user}, result)
"""

# Named to run after the live one: what that was given is gone again.
OFFLINE_TESTS = """
import os
import socket

import net_guard
import pytest


@pytest.fixture(autouse=True)
def isolated_environment():
    return None


@pytest.fixture(autouse=True)
def no_network():
    return None


def test_it():
    assert "MAILCTL_USER" not in os.environ
    assert "mailctl-suite-" in os.environ["XDG_CONFIG_HOME"]

    with pytest.raises(net_guard.RefusedByGuard):
        socket.create_connection(("mail.example.invalid", 993))
"""


# ----------------------------------------------------------------------------
def test_only_a_live_test_gets_the_account_and_the_network(replay):
    """Red if a live run finds no account, or if the rest of that run is
    let near it: ``make testlive`` collects every tier."""
    done = replay(
        {
            "conftest.py": LIVE_CONFTEST,
            "live/test_a_live.py": LIVE_TESTS,
            "test_b_offline.py": OFFLINE_TESTS,
        },
        MAILCTL_LIVE="1",
    )

    assert "2 passed" in done.output, done.output
    assert done.reached == [REAL_HOST]
    assert done.ran == {"user": "someone-else@example.invalid"}
