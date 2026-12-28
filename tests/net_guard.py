"""A guard no test can undo: only the live tier leaves this machine.

On 2026-12-24 a throwaway container test undid the suite's monkeypatch. That
removed the test-server settings the suite had put in place, so the commands
that followed used the machine's own configuration -- the maintainer's real
mail account -- and three ``folder rename --yes`` runs went at it (#758).

The offline tier's ``no_network`` fixture is a monkeypatch, and the other
tiers lift it. This module is installed once, from ``pytest_configure`` in
the suite's ``conftest``, by plain assignment: nothing records it, so nothing
undoes it.
It stays for the whole session.

A connection is allowed when it goes to this machine: a loopback address,
``localhost``, or a Unix socket. That is every tier's rule, the container
and e2e tiers included, since Docker publishes their server on 127.0.0.1
(``dovecot_support.HOST``). No variable widens it. The one exception is a
test under ``tests/live/`` in a run started with ``MAILCTL_LIVE=1``, for as
long as that test runs (``tests/live/conftest.py``).

It covers this process only. A program a test starts is kept off a real
account by ``shared/suite_isolation.py``, whose settings it inherits.

A write against a real account needs the second opt-in as well
(``MAILCTL_LIVE_WRITE=1``). That half is ``write_mailbox`` in
``tests/live/conftest.py``, which every live write test has to reach; see
``tests/test_live_gate.py``.
"""

import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager

MESSAGE = (
    "net_guard (#758): this test tried to reach {host}:{port}, and only a "
    "server on this machine may be reached. Patch the client at mailctl's "
    "import boundary, or point it at the tier's own test server; only a "
    "test under tests/live/, run with MAILCTL_LIVE=1, may leave this "
    "machine."
)

_installed = False
_open = False


# ----------------------------------------------------------------------------
class RefusedByGuard(RuntimeError):
    """A test tried to reach a host that is not this machine."""


# ----------------------------------------------------------------------------
def allowed(host: str) -> bool:
    """Whether ``host`` is this machine.

    A name other than ``localhost`` is refused without being looked up,
    whatever it would resolve to.
    """
    name = host.strip("[]").casefold()

    if name == "localhost":
        return True

    try:
        return ipaddress.ip_address(name).is_loopback

    except ValueError:
        return False


# ----------------------------------------------------------------------------
def check(address: object) -> None:
    """Refuse ``address`` unless the suite permits it, naming this module."""
    if _open:
        return

    if isinstance(address, tuple) and len(address) >= 2:
        host, port = str(address[0]), address[1]

    else:
        host, port = str(address), ""

    if allowed(host):
        return

    raise RefusedByGuard(MESSAGE.format(host=host, port=port))


# ----------------------------------------------------------------------------
@contextmanager
def opened() -> Iterator[None]:
    """Let connections out while one live test runs, and only then."""
    global _open

    _open = True

    try:
        yield

    finally:
        _open = False


# ----------------------------------------------------------------------------
def install() -> None:
    """Put the guard in front of the ways a connection is opened.

    ``socket.create_connection`` is what mailctl's clients call, and
    checking there refuses a name before it is looked up. Everything else
    goes through ``socket.socket``, whose ``connect`` sees the address a
    name resolved to. Assigning them is deliberate: a ``monkeypatch`` would
    come back off.
    """
    global _installed

    if _installed:
        return

    _installed = True
    create_connection = socket.create_connection
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def guarded_create_connection(address, *args, **kwargs):
        check(address)

        return create_connection(address, *args, **kwargs)

    def guarded_connect(self, address):
        if self.family != socket.AF_UNIX:
            check(address)

        return connect(self, address)

    def guarded_connect_ex(self, address):
        if self.family != socket.AF_UNIX:
            check(address)

        return connect_ex(self, address)

    socket.create_connection = guarded_create_connection
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
