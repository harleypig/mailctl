"""The suite's own settings, which no test can undo (#758).

Not a test module; both trees' ``conftest.py`` use it. On 2026-12-24 a test
undid the suite's monkeypatch, which gave back the machine's own mailctl
settings, and the commands it then ran went to a real mail account. Two of
the three protections against that are here; the third, which refuses the
connection itself, is ``tests/net_guard.py``.

* :func:`isolate` takes the account settings out of ``os.environ`` as the
  run starts and points mailctl at an empty config directory. It assigns
  them plainly, so nothing recorded what was there and nothing can put it
  back, and a program a test starts inherits the same. A fixture may still
  set values of its own on top; undoing those comes back to here.
* :func:`suite_monkeypatch` is the ``monkeypatch`` every test gets. Its
  ``undo`` refuses: pytest gives one ``monkeypatch`` to a test and to all
  the fixtures it uses, so an undo drops what the fixtures set as well.
  ``monkeypatch.context()`` undoes only its own changes and still works.

A program started with an environment built by hand inherits none of that,
and one with no ``XDG_CONFIG_HOME`` finds the user's ``~/.config``, by
``HOME`` or, without that, the password database. So :func:`isolate` also has
``subprocess.Popen``, which ``subprocess.run`` and asyncio go through, refuse
to start one. It cannot see ``os.exec*`` or ``os.spawn*``.

The one way back to the real settings is :func:`real_settings`, which only
the live tier calls, and which has something to give back only where
``MAILCTL_LIVE=1`` was set as the run started.
"""

import atexit
import inspect
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

import pytest

# mailctl's prefix, and the one it had before (mailctl/config.py).
PREFIXES = ("MAILCTL_", "MXROUTE_")

# Variables that steer the test run rather than configure the tool. They
# share the tool's prefix, so the scrubbing has to step round them.
TEST_CONTROLS = frozenset(
    {
        "MAILCTL_CONTAINER",
        "MAILCTL_E2E",
        "MAILCTL_E2E_PULL",
        "MAILCTL_E2E_ROUTE",
        "MAILCTL_LIVE",
        "MAILCTL_UPDATE_SNAPSHOTS",
    }
)

UNDO_REFUSED = (
    "suite_isolation (#758): a test may not call monkeypatch.undo(). It "
    "would undo what the suite's fixtures set for this test as well as the "
    "test's own changes. For a change to be undone before the test ends, "
    "make it inside `with monkeypatch.context() as patch:`."
)

# What the real settings were, by name, None where one was unset. Filled
# only for a live run: in any other, nothing keeps them.
_held: dict[str, str | None] = {}

NOT_ISOLATED = (
    "suite_isolation (#758): this test tried to start {program!r} with "
    "{problem}, so mailctl in it would read the user's own configuration. "
    "Set XDG_CONFIG_HOME in its environment to a directory under tmp_path."
)

# Where the user's configuration is: the only thing kept of it in any run.
_users_config: set[str] = set()
_lent = False


# ############################################################################
# The settings
# ############################################################################


# ----------------------------------------------------------------------------
def account_settings() -> list[str]:
    """The variables now set that could name or open an account."""
    return [
        name
        for name in os.environ
        if name.startswith(PREFIXES) and name not in TEST_CONTROLS
    ]


# ----------------------------------------------------------------------------
def isolate(*, live: bool = False) -> None:
    """Detach this process, and all it starts, from the user's settings.

    Called once, from a suite's ``pytest_configure``. ``live`` keeps the
    real settings for :func:`real_settings`. Under pytest-xdist each
    worker does this again, over the environment the first process already
    cleared, so a live run spread over workers finds no account and skips.
    """
    _users_config.add(str(Path.home() / ".config"))

    if os.environ.get("XDG_CONFIG_HOME"):
        _users_config.add(os.path.normpath(os.environ["XDG_CONFIG_HOME"]))

    home = Path(tempfile.mkdtemp(prefix="mailctl-suite-"))
    owner = os.getpid()

    # A forked child runs this too as it exits, and must not take the
    # directory from the run it came from.
    def remove() -> None:
        if os.getpid() == owner:
            shutil.rmtree(home, ignore_errors=True)

    atexit.register(remove)

    ours: dict[str, str | None] = dict.fromkeys(account_settings())
    ours["XDG_CONFIG_HOME"] = str(home / "config")
    ours["XDG_STATE_HOME"] = str(home / "state")

    if live:
        _held.update({name: os.environ.get(name) for name in ours})

    _assign(ours)
    _check_programs()


# ----------------------------------------------------------------------------
@contextmanager
def real_settings() -> Iterator[None]:
    """Give the live tier the user's settings, for one test of its own."""
    global _lent

    ours = {name: os.environ.get(name) for name in _held}
    _assign(_held)
    _lent = True

    try:
        yield

    finally:
        _lent = False
        _assign(ours)


# ----------------------------------------------------------------------------
def _assign(values: dict[str, str | None]) -> None:
    """Set each variable, or remove it where its value is None."""
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)

        else:
            os.environ[name] = value


# ############################################################################
# The programs a test starts
# ############################################################################


# ----------------------------------------------------------------------------
class NotIsolated(RuntimeError):
    """A test tried to start a program that could find the user's account."""


# ----------------------------------------------------------------------------
def check_environment(program: object, environ: Mapping[str, str]) -> None:
    """Refuse an environment whose config directory is the user's."""
    config = environ.get("XDG_CONFIG_HOME")

    if not config:
        problem = "no XDG_CONFIG_HOME"

    elif os.path.normpath(config) in _users_config:
        problem = "the user's XDG_CONFIG_HOME"

    else:
        return

    raise NotIsolated(NOT_ISOLATED.format(program=program, problem=problem))


# ----------------------------------------------------------------------------
def _check_programs() -> None:
    """Have every ``Popen`` check the environment it is given, or, given
    none, the one it inherits. Assigned plainly, as the settings are."""
    start = subprocess.Popen.__init__
    signature = inspect.signature(start)

    def checked(self, *args, **kwargs):
        given = signature.bind(self, *args, **kwargs).arguments
        environ = given.get("env")

        if not _lent:
            command = given["args"]
            program = command if isinstance(command, str) else command[0]
            check_environment(
                program, os.environ if environ is None else environ
            )

        start(self, *args, **kwargs)

    subprocess.Popen.__init__ = checked


# ############################################################################
# The undo
# ############################################################################


# ----------------------------------------------------------------------------
class UndoRefused(RuntimeError):
    """A test tried to undo what the suite's fixtures set."""


# ----------------------------------------------------------------------------
def refuse_undo() -> NoReturn:
    raise UndoRefused(UNDO_REFUSED)


# ----------------------------------------------------------------------------
@pytest.fixture(name="monkeypatch")
def suite_monkeypatch() -> Iterator[pytest.MonkeyPatch]:
    """pytest's ``monkeypatch``, with an ``undo`` that a test cannot call.

    Only this object's ``undo`` is replaced. ``context()`` makes a new
    ``MonkeyPatch``, whose own undo is pytest's, and the teardown below
    calls pytest's through the class.
    """
    patch = pytest.MonkeyPatch()
    patch.undo = refuse_undo

    try:
        yield patch

    finally:
        pytest.MonkeyPatch.undo(patch)
