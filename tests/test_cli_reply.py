"""``mailctl mail reply`` where the snapshots cannot look: the exit status
of a process whose output cannot be written, and values that may be a
password (#538).
"""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from test_providers import FakeTransport

from mailctl import cli
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE

SENTINEL = "s3ntinel-not-a-real-password"
HERE = Path(__file__).parent

needs_dev_full = pytest.mark.skipif(
    not Path("/dev/full").exists(), reason="this system has no /dev/full"
)


# ----------------------------------------------------------------------------
def reply(tmp_path, break_at: str, stdout) -> tuple[int, str, int]:
    """Send one reply in a process of its own: its exit status, what it
    said on stderr, and how many messages went."""
    sends = tmp_path / "sends"
    environment = {
        **os.environ,
        "MAILCTL_HOST": "mail.example.com",
        "MAILCTL_USER": "user@example.com",
    }
    done = subprocess.run(
        [sys.executable, str(HERE / "reply_child.py"), str(sends), break_at],
        env=environment,
        input="Yes.\n",
        stdout=stdout,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
        check=False,
    )
    sent = sends.read_text().splitlines() if sends.exists() else []

    return done.returncode, done.stderr, len(sent)


# ----------------------------------------------------------------------------
def test_a_reply_that_can_be_shown_is_sent(tmp_path):
    """What the two tests below differ from."""
    assert reply(tmp_path, "never", subprocess.DEVNULL) == (0, "", 1)


# ----------------------------------------------------------------------------
@needs_dev_full
def test_a_reply_that_cannot_be_shown_is_not_sent(tmp_path):
    """Red without the flush after the confirmation: the review is lost as
    the interpreter exits, once the message has gone."""
    with open("/dev/full", "w") as full:
        status, said, sent = reply(tmp_path, "never", full)

    assert status != 0
    assert sent == 0
    assert "Nothing was sent." in said


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize("break_at", ["accepted", "both"])
def test_output_that_fails_after_the_send_still_exits_0(tmp_path, break_at):
    """A script would otherwise send the reply again. Red without the
    handler around what is printed after the send."""
    status, said, sent = reply(tmp_path, break_at, subprocess.DEVNULL)

    assert (status, sent) == (0, 1)
    assert ("the message was sent, but" in said) is (break_at == "accepted")


# ############################################################################
# What may be a password
# ############################################################################


MODES = [["--dry-run"], ["--yes"], ["--dry-run", "--json"]]


# ----------------------------------------------------------------------------
def assert_refused(status, out: str, err: str, mode: list[str]) -> None:
    """The run was refused for the file, and showed nothing of it."""
    assert status == 1
    assert out == ""
    assert "a file this run reads the password from" in err
    assert "Nothing was sent." in err
    assert SENTINEL not in err
    assert ("credential_file" in err) is ("--json" in mode)


# ----------------------------------------------------------------------------
@pytest.fixture
def account(monkeypatch, tmp_path):
    """Settings, a password file, and an env file, each with the sentinel;
    connecting fails the test."""

    def connect(*_args, **_options):
        pytest.fail("connected")

    password = tmp_path / "password"
    password.write_text(SENTINEL)
    password.chmod(0o600)
    env_file = tmp_path / "account.env"
    env_file.write_text(f"MAILCTL_PASSWORD={SENTINEL}\n")
    env_file.chmod(0o600)
    (tmp_path / "symlink").symlink_to(password)
    (tmp_path / "hardlink").hardlink_to(env_file)

    monkeypatch.setenv("MAILCTL_HOST", "mail.example.com")
    monkeypatch.setenv("MAILCTL_USER", "user@example.com")
    monkeypatch.setenv("MAILCTL_PASSWORD_FILE", str(password))
    monkeypatch.setattr(cli, "connect", connect)

    return tmp_path


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "name", ["password", "account.env", "symlink", "hardlink"]
)
def test_a_file_the_password_is_read_from_is_never_the_text(
    account, capfd, name, mode
):
    """Red without the check: ``--dry-run`` prints it, and ``--yes`` mails
    it. ``connect`` is not reached, so nothing is sent."""
    status = cli.main(
        [
            *("--env-file", str(account / "account.env")),
            *("mail", "reply", "7", "--text", str(account / name), *mode),
        ]
    )

    out, err = capfd.readouterr()

    assert_refused(status, out, err, mode)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", MODES)
def test_the_password_file_as_standard_input_is_never_the_text(
    account, monkeypatch, mode
):
    """``--text - < password``. A process, so that the file is its standard
    input. The host is this machine, should the check ever be missing."""
    monkeypatch.setenv("MAILCTL_HOST", "127.0.0.1")

    with open(account / "password") as password:
        done = subprocess.run(
            [
                *(sys.executable, "-m", "mailctl"),
                *("mail", "reply", "7", "--text", "-", *mode),
            ],
            stdin=password,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    assert_refused(done.returncode, done.stdout, done.stderr, mode)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("extra", [[], ["--dry-run", "--json"], ["--debug"]])
def test_a_misplaced_password_is_not_quoted_as_the_address(
    account, monkeypatch, capfd, extra
):
    @contextmanager
    def connect(*_args, **_options):
        yield Session(MXROUTE, FakeTransport())

    monkeypatch.setattr(cli, "connect", connect)
    (account / "answer").write_text("Yes.\n")
    given = ["mail", "reply", "7", "--text", str(account / "answer")]

    assert cli.main([*given, "--from", SENTINEL, *extra]) == 1

    out, err = capfd.readouterr()

    assert out == ""
    assert "--from: that is not a plain e-mail address" in err
    assert SENTINEL not in err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("extra", [[], ["--dry-run", "--json"], ["--debug"]])
def test_a_misplaced_password_is_not_quoted_as_the_text_file(
    account, capfd, extra
):
    """``--debug`` too: the cause of the error names the path."""
    given = ["mail", "reply", "7", "--text", SENTINEL, *extra]

    assert cli.main(given) == 1

    out, err = capfd.readouterr()

    assert out == ""
    assert "--text: cannot read the file: No such file or directory" in err
    assert SENTINEL not in err
