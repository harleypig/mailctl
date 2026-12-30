"""``mailctl mail reply`` and ``mail send`` where the snapshots cannot look:
the exit status of a process whose output cannot be written, and values that
may be a password (#538, #541). Both keep the same promises.
"""

import base64
import os
import subprocess
import sys
from argparse import Namespace
from contextlib import contextmanager
from pathlib import Path
from typing import IO

import pytest
from test_providers import FakeTransport

from mailctl import MailctlError, cli, utilities
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE

SENTINEL = "s3ntinel-not-a-real-password"
HERE = Path(__file__).parent

needs_dev_full = pytest.mark.skipif(
    not Path("/dev/full").exists(), reason="this system has no /dev/full"
)


COMMANDS = {
    "reply": ["mail", "reply", "7"],
    "send": ["mail", "send", "--to", "ann@shop.example", "--subject", "Hi"],
}


# ----------------------------------------------------------------------------
@pytest.fixture(params=COMMANDS)
def command(request) -> list[str]:
    """Each command that sends, less where its text is."""
    return COMMANDS[request.param]


# ----------------------------------------------------------------------------
def run(
    command: list[str],
    tmp_path,
    breaks: str = "none",
    happens: str = "nothing",
    *options: str,
    stdout: IO[str] | int = subprocess.DEVNULL,
    unbuffered: bool = False,
    closed: str = "",
) -> tuple[int, str, int]:
    """Send one message in a process of its own (see ``reply_child``): its
    exit status, what it said on stderr, and how many messages went. It
    starts with the descriptor ``closed`` closed, so Python has no stream
    for it."""
    sends = tmp_path / "sends"
    environment = {
        **os.environ,
        "MAILCTL_HOST": "mail.example.com",
        "MAILCTL_USER": "user@example.com",
        # A folder the double has, so that a copy is kept.
        "MAILCTL_SENT_FOLDER": "Lists",
        "PYTHONUNBUFFERED": "1" if unbuffered else "",
    }
    child = str(HERE / "reply_child.py")
    close = f"{closed}>&-" if closed else ""
    done = subprocess.run(
        [
            *("sh", "-c", f'exec "$0" "$@" {close}'),
            *(sys.executable, child, str(sends), breaks, happens),
            *(*command, *options),
        ],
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
@needs_dev_full
def test_a_reply_that_can_be_shown_is_sent(command, tmp_path):
    """What the tests below differ from."""
    assert run(command, tmp_path) == (0, "", 1)


# ----------------------------------------------------------------------------
@needs_dev_full
def test_a_reply_that_cannot_be_shown_is_not_sent(command, tmp_path):
    """Red without the flush after the confirmation: the review is lost as
    the interpreter exits, once the message has gone."""
    with open("/dev/full", "w") as full:
        status, said, sent = run(command, tmp_path, stdout=full)

    assert status != 0
    assert sent == 0
    assert "Nothing was sent." in said


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize("breaks", ["out", "err", "out,err"])
@pytest.mark.parametrize("unbuffered", [False, True])
@pytest.mark.parametrize(
    ("happens", "status"),
    [
        ("nothing", 0),
        ("quota", 0),
        ("unconfirmed", 5),
        ("coded", 5),
        ("closing", 5),
        ("interrupt", 130),
    ],
)
def test_lost_output_leaves_the_exit_status_of_a_sent_reply(
    command, tmp_path, happens, status, breaks, unbuffered
):
    """Not the interpreter's 120, which says that nothing was sent."""
    ended, said, sent = run(
        command, tmp_path, breaks, happens, unbuffered=unbuffered
    )

    assert (ended, sent) == (status, 1)
    assert "Nothing was sent" not in said


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize("breaks", ["none", "out"])
@pytest.mark.parametrize(
    ("happens", "status"),
    [
        ("nothing", 0),
        ("quota", 0),
        ("unconfirmed", 5),
        ("coded", 5),
        ("closing", 5),
        ("interrupt", 130),
    ],
)
def test_a_closed_stderr_leaves_the_exit_status_of_a_sent_reply(
    command, tmp_path, happens, status, breaks
):
    """``2>&-``, where ``sys.stderr`` is None. Red, each exiting 1, without
    the guard in ``settle_output``."""
    ended, _, sent = run(command, tmp_path, breaks, happens, closed="2")

    assert (ended, sent) == (status, 1)


# ----------------------------------------------------------------------------
def test_a_stream_that_is_not_there_can_be_given_up_on():
    """Reached only where stdout breaks between the two reports of a sent
    reply, with stderr closed."""
    cli.discard_output(None)


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize("options", [[], ["--dry-run", "--json"]])
def test_a_closed_stdout_is_refused_before_anything_is_sent(
    command, tmp_path, options
):
    status, said, sent = run(
        command, tmp_path, "none", "nothing", *options, closed="1"
    )

    assert (status, sent) == (1, 0)
    assert "standard output is closed" in said
    assert "Nothing was sent." in said


# ----------------------------------------------------------------------------
def test_a_closed_stdin_is_no_text_and_no_answer(
    command, account, capfd, monkeypatch
):
    monkeypatch.setattr(sys, "stdin", None)

    assert cli.main([*command, "--text", "-", "--yes"]) == 1
    assert "standard input: it is closed. Nothing" in capfd.readouterr().err

    with pytest.raises(MailctlError) as refused:
        cli.confirm("Send?", False)

    assert refused.value.code == "confirmation_needed"


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize(
    ("happens", "status"),
    [("nothing", 0), ("unconfirmed", 5), ("interrupt", 130)],
)
def test_progress_that_cannot_be_written_leaves_it_too(
    command, tmp_path, happens, status
):
    """It goes to stdout, after the flush that comes before the send."""
    ended, _, sent = run(command, tmp_path, "out", happens, "-v")

    assert (ended, sent) == (status, 1)


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize(
    ("happens", "said"),
    [
        ("coded", "mailctl: no. The message may have been sent:"),
        ("closing", "mailctl: no. The message was sent: do not"),
    ],
)
def test_an_error_that_does_not_prove_it_unsent_exits_5(
    command, tmp_path, happens, said
):
    status, told, sent = run(command, tmp_path, "none", happens)

    assert (status, sent) == (5, 1)
    assert told.startswith(said)
    assert "Nothing was sent" not in told


# ----------------------------------------------------------------------------
@needs_dev_full
@pytest.mark.parametrize("unbuffered", [False, True])
def test_a_lost_stdout_does_not_hide_a_copy_not_kept(
    command, tmp_path, unbuffered
):
    status, said, _ = run(
        command, tmp_path, "out", "quota", unbuffered=unbuffered
    )

    assert status == 0
    assert "no copy was kept in 'INBOX.Lists'" in said
    assert "could not print what followed" in said


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("message", "told"),
    [
        ("no usable login, so the login was not sent", True),
        ("LOGIN sends ASCII only, so nothing was sent", False),
        ("the server hung up. It was not sent.", False),
        ("the message was not sent: its To cannot be written", False),
        ("LIST failed", True),
    ],
)
def test_nothing_was_sent_is_said_once(message, told):
    args = Namespace(sending=cli.NOTHING_SENT)
    text, status = cli.send_failure(args, message, "login_method_missing")

    assert status == 1
    assert text.endswith(". Nothing was sent.") is told
    assert (text == message) is not told


# ############################################################################
# What may be a password
# ############################################################################


MODES = [["--dry-run"], ["--yes"], ["--dry-run", "--json"]]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "given",
    [
        SENTINEL,
        f"{SENTINEL}=",
        f"content-{SENTINEL}=x",
        f"X {SENTINEL}=a",
        f"X-Tag={SENTINEL}\nBcc: eve@hidden.example",
        f"X-Tag={SENTINEL}\rx",
        f"Date={SENTINEL}",
        f"Reply-To={SENTINEL}",
    ],
)
def test_a_header_refused_exits_2_unquoted_before_anything_runs(
    command, account, capfd, given, mode
):
    """Red if it is refused once the text is read or a server asked, which
    exits 1, or if what was typed is repeated."""
    with pytest.raises(SystemExit) as ended:
        cli.main([*command, "--text", "-", "--header", given, *mode])

    out, err = capfd.readouterr()

    assert (ended.value.code, out) == (2, "")
    assert "added header 1 " in err
    assert SENTINEL not in err
    assert ('"code": "added_header_invalid"' in err) is ("--json" in mode)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("ending", ["=", "==", "==="])
def test_a_base64_password_given_as_a_header_is_refused_unquoted(
    command, account, capfd, ending, mode
):
    """Red if it is taken as a header's name with ``=`` for its value, and
    so mailed."""
    secret = base64.b64encode(b"made up for this test").decode().rstrip("=")

    with pytest.raises(SystemExit) as ended:
        cli.main([*command, "--text", "-", "--header", secret + ending, *mode])

    out, err = capfd.readouterr()
    # Compared first, so that no failure prints it.
    repeated = secret in out + err

    assert not repeated
    assert (ended.value.code, out) == (2, "")
    assert "added header 1 has no value" in err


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
    command, account, capfd, name, mode
):
    """Red without the check: ``--dry-run`` prints it, and ``--yes`` mails
    it. ``connect`` is not reached, so nothing is sent."""
    status = cli.main(
        [
            *("--env-file", str(account / "account.env")),
            *(*command, "--text", str(account / name), *mode),
        ]
    )

    out, err = capfd.readouterr()

    assert_refused(status, out, err, mode)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", MODES)
def test_the_password_file_as_standard_input_is_never_the_text(
    command, account, monkeypatch, mode
):
    """``--text - < password``. A process, so that the file is its standard
    input. The host is this machine, should the check ever be missing."""
    monkeypatch.setenv("MAILCTL_HOST", "127.0.0.1")

    with open(account / "password") as password:
        done = subprocess.run(
            [
                *(sys.executable, "-m", "mailctl"),
                *(*command, "--text", "-", *mode),
            ],
            stdin=password,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    assert_refused(done.returncode, done.stdout, done.stderr, mode)


# ----------------------------------------------------------------------------
def test_a_text_file_swapped_for_the_password_file_is_not_read(
    command, account, monkeypatch, capfd
):
    """The path is checked, then comes to name the password file. Red
    without the check of the file once it is open."""
    path = account / "answer"
    path.write_text("Yes.\n")
    check = utilities.backup.is_credential_file

    def then_swapped(source, config):
        found = check(source, config)

        if isinstance(source, Path):
            path.unlink()
            path.symlink_to(account / "password")

        return found

    monkeypatch.setattr(utilities.backup, "is_credential_file", then_swapped)
    status = cli.main([*command, "--text", str(path), "--dry-run"])
    out, err = capfd.readouterr()

    assert_refused(status, out, err, [])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("extra", [[], ["--dry-run", "--json"], ["--debug"]])
def test_a_misplaced_password_is_not_quoted_as_the_address(
    command, account, monkeypatch, capfd, extra
):
    @contextmanager
    def connect(*_args, **_options):
        yield Session(MXROUTE, FakeTransport())

    monkeypatch.setattr(cli, "connect", connect)
    (account / "answer").write_text("Yes.\n")
    given = [*command, "--text", str(account / "answer")]

    assert cli.main([*given, "--from", SENTINEL, *extra]) == 1

    out, err = capfd.readouterr()

    assert out == ""
    assert "--from: that is not a plain e-mail address" in err
    assert SENTINEL not in err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("option", ["--to", "--cc"])
@pytest.mark.parametrize("extra", [[], ["--dry-run", "--json"], ["--debug"]])
def test_a_misplaced_password_is_not_quoted_as_a_recipient(
    account, monkeypatch, capfd, option, extra
):
    @contextmanager
    def connect(*_args, **_options):
        yield Session(MXROUTE, FakeTransport())

    monkeypatch.setattr(cli, "connect", connect)
    (account / "answer").write_text("Yes.\n")
    given = [*COMMANDS["send"], "--text", str(account / "answer")]

    assert cli.main([*given, option, f"b@x.example,{SENTINEL}", *extra]) == 1

    out, err = capfd.readouterr()

    assert out == ""
    assert "no e-mail address could be read at" in err
    assert "Nothing was sent." in err
    assert SENTINEL not in err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("extra", [[], ["--dry-run", "--json"], ["--debug"]])
def test_a_misplaced_password_is_not_quoted_as_the_text_file(
    command, account, capfd, extra
):
    """``--debug`` too: the cause of the error names the path."""
    given = [*command, "--text", SENTINEL, *extra]

    assert cli.main(given) == 1

    out, err = capfd.readouterr()

    assert out == ""
    assert "--text: cannot read the file: No such file or directory" in err
    assert SENTINEL not in err
