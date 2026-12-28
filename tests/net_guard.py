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

# On what the guard put in place, so that it can tell.
MARK = "_net_guard"

# Each method of a socket that takes an address, and where in its arguments
# that is. ``sendmsg`` has one only on a socket that is not connected.
ADDRESSED = {
    "connect": lambda args: args[0],
    "connect_ex": lambda args: args[0],
    "sendto": lambda args: args[-1],
    "sendmsg": lambda args: args[3] if len(args) > 3 else None,
}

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
    goes through the methods of ``socket.socket`` that take an address.
    Assigning them is deliberate: a ``monkeypatch`` would come back off.

    Each is replaced only where it is not already the guard's, so a second
    call adds nothing, and one after ``socket`` was reloaded puts back what
    the reload took away.
    """
    if not hasattr(socket.create_connection, MARK):
        socket.create_connection = _guarded_function(socket.create_connection)

    for name, address_in in ADDRESSED.items():
        method = getattr(socket.socket, name)

        if not hasattr(method, MARK):
            guarded = _guarded_method(method, address_in)
            setattr(socket.socket, name, guarded)


# ----------------------------------------------------------------------------
def _guarded_function(create_connection):
    def guarded(address, *args, **kwargs):
        check(address)

        return create_connection(address, *args, **kwargs)

    setattr(guarded, MARK, True)

    return guarded


# ----------------------------------------------------------------------------
def _guarded_method(method, address_in):
    def guarded(self, *args):
        address = address_in(args)

        if address is not None and self.family != socket.AF_UNIX:
            check(address)

        return method(self, *args)

    setattr(guarded, MARK, True)

    return guarded
