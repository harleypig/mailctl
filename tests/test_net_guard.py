"""The guard that outlives the suite's monkeypatch (#758).

On 2026-12-24 a throwaway container test undid the suite's monkeypatch, which
took the offline tier's ``no_network`` fixture and the test-server settings
with it. The commands that followed used the machine's own configuration and
three ``folder rename --yes`` runs went at the maintainer's real account.

These checks are about the guard in ``tests/net_guard.py``:

* it refuses a connection the suite has not been told to make, and says so;
* it holds in the state an undone monkeypatch leaves behind, because it is
  not itself a monkeypatch;
* it is what stops the command: with the guard off, the same command reaches
  the connection step;
* nothing in either test tree undoes the suite's settings any more.
"""

import socket
from pathlib import Path

import net_guard
import pytest

from mailctl import cli

HERE = Path(__file__).parent
TUI_TESTS = HERE.parent / "clients" / "tui" / "tests"

# Written this way so that this file, which the check below reads, does not
# itself contain what it looks for.
UNDO = "monkeypatch." + "undo()"

REAL_ACCOUNT = {
    "MAILCTL_HOST": "imap.example.com",
    "MAILCTL_USER": "someone@example.com",
    "MAILCTL_PASSWORD": "hunter2",
}


# ----------------------------------------------------------------------------
def undone(monkeypatch) -> None:
    """Put the machine back as an undone monkeypatch would leave it.

    The suite's ``no_network`` fixture is a monkeypatch, so an undo takes it
    away and puts the real ``socket`` back. This is that state, made without
    undoing anything.
    """
    monkeypatch.setattr(socket, "socket", net_guard.ORIGINAL_SOCKET)
    monkeypatch.setattr(
        socket, "create_connection", net_guard.GUARDED_CREATE_CONNECTION
    )

    for name, value in REAL_ACCOUNT.items():
        monkeypatch.setenv(name, value)


# ----------------------------------------------------------------------------
def test_a_command_is_refused_before_it_connects(monkeypatch, capsys):
    """Red if a real host is reached instead of refused.

    The guard stands in front of the real ``create_connection``, so a run
    that reaches the network at all is one where it did not fire: the DNS
    failure that follows names the host, not this module.
    """
    undone(monkeypatch)

    assert cli.main(["folder", "list"]) != 0
    assert "RefusedByGuard" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_the_refusal_names_the_guard():
    """Red if the message a person sees does not say where to look."""
    with pytest.raises(net_guard.RefusedByGuard, match="net_guard"):
        net_guard.check(("imap.example.com", 993))


# ----------------------------------------------------------------------------
def test_the_guard_is_what_stops_it(monkeypatch):
    """Red if the command never gets as far as a connection without it.

    With the guard off, the same command reaches the step that opens the
    socket. Nothing is sent: the stand-in records the address and raises.
    """
    reached = []

    def record(address, *args, **kwargs):
        reached.append(address)

        raise OSError("stand-in: no connection is made")

    undone(monkeypatch)
    monkeypatch.setattr(socket, "socket", record)
    monkeypatch.setattr(socket, "create_connection", record)
    net_guard.set_enabled(False)

    try:
        cli.main(["folder", "list"])

    finally:
        net_guard.set_enabled(True)

    assert reached, "the command never reached the connection step"
    assert reached[0][0] == "imap.example.com"


# ----------------------------------------------------------------------------
def test_a_local_host_is_still_allowed():
    """Red if the guard is so wide it stops the suite's own servers."""
    assert net_guard.allowed("127.0.0.1")
    assert net_guard.allowed("localhost")
    assert net_guard.allowed("mailctl.localhost")
    assert not net_guard.allowed("imap.example.com")


# ----------------------------------------------------------------------------
def test_no_test_undoes_the_suite_settings():
    """Red if any test tree holds an undo, which is how #758 happened."""
    offenders = sorted(
        str(path.relative_to(HERE.parent))
        for root in (HERE, TUI_TESTS)
        for path in root.rglob("*.py")
        if UNDO in path.read_text(encoding="utf-8")
    )

    assert offenders == []
