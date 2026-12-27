"""A guard no test can undo: a connection only goes where the suite says.

On 2026-12-24 a throwaway container test undid the suite's monkeypatch. That
removed the test-server settings the suite had put in place, so the commands
that followed used the machine's own configuration -- the maintainer's real
mail account -- and three ``folder rename --yes`` runs went at it (#758).

The offline tier's ``no_network`` fixture is a monkeypatch, so an undo takes
it away with everything else. This module is installed once, when the suite's
``conftest`` is imported, by plain assignment: nothing records it, so nothing
undoes it. It stays for the whole session.

A connection is allowed when the host is this machine (loopback, or a name
ending in ``.localhost``), or the run owns its servers (``MAILCTL_CONTAINER=1``
or ``MAILCTL_E2E=1``), or the run carries the live gate (``MAILCTL_LIVE=1``).

A write against a real account needs the second opt-in as well
(``MAILCTL_LIVE_WRITE=1``). That half is ``write_mailbox`` in
``tests/live_write.py``, which every live write test has to reach; see
``tests/test_live_gate.py``.
"""

import os
import socket

# Names that are this machine, whatever they resolve to.
LOCAL_NAMES = frozenset({"", "0.0.0.0", "::", "::1", "127.0.0.1", "localhost"})

# Runs that bring up their own servers, so any host they name is a test one.
TEST_TIERS = ("MAILCTL_CONTAINER", "MAILCTL_E2E")

MESSAGE = (
    "net_guard (#758): this test tried to reach {host}:{port}, and only a "
    "local test server may be reached. Patch the client at mailctl's import "
    "boundary, or run the live tier with MAILCTL_LIVE=1 (and "
    "MAILCTL_LIVE_WRITE=1 to write)."
)

_installed = False
_enabled = True

# What the suite had before the guard went in. A test that wants the state an
# undone monkeypatch leaves behind puts these back, rather than undoing.
ORIGINAL_CREATE_CONNECTION = None
ORIGINAL_SOCKET = None

# What the guard put in its place: the state an undo of the suite's fixture
# restores, because that fixture patched over these.
GUARDED_CREATE_CONNECTION = None


# ----------------------------------------------------------------------------
class RefusedByGuard(RuntimeError):
    """A test tried to reach a host the suite has not been told to use."""


# ----------------------------------------------------------------------------
def allowed(host: str) -> bool:
    """Whether a connection to ``host`` is one the suite permits."""
    name = host.strip("[]").casefold()

    if name in LOCAL_NAMES or name.endswith(".localhost"):
        return True

    if any(os.environ.get(tier) == "1" for tier in TEST_TIERS):
        return True

    return os.environ.get("MAILCTL_LIVE") == "1"


# ----------------------------------------------------------------------------
def check(address: object) -> None:
    """Refuse ``address`` unless the suite permits it, naming this module."""
    if not _enabled:
        return

    if isinstance(address, tuple) and len(address) >= 2:
        host, port = str(address[0]), address[1]

    else:
        host, port = str(address), ""

    if allowed(host):
        return

    raise RefusedByGuard(MESSAGE.format(host=host, port=port))


# ----------------------------------------------------------------------------
def set_enabled(enabled: bool) -> None:
    """Turn the guard off, so a test can show what it stops.

    Only ``tests/test_net_guard.py`` uses this, and it turns it back on.
    """
    global _enabled

    _enabled = enabled


# ----------------------------------------------------------------------------
def install() -> None:
    """Put the guard in front of the two ways a socket is opened.

    ``socket.create_connection`` is what ``imaplib`` and ``IMAPClient`` call,
    and ``socket.socket.connect`` is what everything else calls. Assigning
    them here is deliberate: a ``monkeypatch`` would come back off.
    """
    global _installed, ORIGINAL_CREATE_CONNECTION, ORIGINAL_SOCKET

    if _installed:
        return

    _installed = True
    ORIGINAL_CREATE_CONNECTION = socket.create_connection
    ORIGINAL_SOCKET = socket.socket
    create_connection = ORIGINAL_CREATE_CONNECTION
    connect = socket.socket.connect

    def guarded_create_connection(address, *args, **kwargs):
        check(address)

        return create_connection(address, *args, **kwargs)

    def guarded_connect(self, address):
        check(address)

        return connect(self, address)

    socket.create_connection = guarded_create_connection
    socket.socket.connect = guarded_connect

    global GUARDED_CREATE_CONNECTION

    GUARDED_CREATE_CONNECTION = guarded_create_connection
