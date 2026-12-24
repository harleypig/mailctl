"""The CLI's own presentation of failures, apart from any one command."""

import errno
import io
import json
import os
import shlex
import sys
import warnings

import pytest

from mailctl import MailctlError, cli
from mailctl.components.managesieve import client as sieve_client
from mailctl.config import Config
from mailctl.criteria import Criteria, load_filter
from mailctl.providers.model import FILEINTO, FLAG, UNFLAG, ActionStep
from mailctl.utilities import reports


# ----------------------------------------------------------------------------
def test_a_multi_line_error_is_indented_under_the_prefix(monkeypatch, capsys):
    """Continuation lines sit two spaces in, so the error reads as one block.

    The core separates sentences with plain newlines and leaves the layout
    to the front-end; this is the CLI's half of that split.
    """

    def fail(args):
        raise MailctlError("first line;\nsecond line.\nthird line")

    monkeypatch.setattr(cli, "cmd_test", fail)

    assert cli.main(["server", "test"]) == 1

    assert capsys.readouterr().err == (
        "mailctl: first line;\n  second line.\n  third line\n"
    )


# ----------------------------------------------------------------------------
def test_a_single_line_error_is_printed_unchanged(monkeypatch, capsys):
    def fail(args):
        raise MailctlError("one line only")

    monkeypatch.setattr(cli, "cmd_test", fail)

    assert cli.main(["server", "test"]) == 1

    assert capsys.readouterr().err == "mailctl: one line only\n"


# ----------------------------------------------------------------------------
def test_an_answered_prompt_is_reported_as_set():
    """#61: the password is read before 'test' reports it, so the prompt
    path shows the outcome ("set") rather than the pre-prompt "unset"."""
    config = Config(host="mail.example.com", user="u@example.com", environ={})
    config.prompter = lambda _prompt: "answered"

    assert reports.resolve_password(config) == ("set", None)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "named", [{"user": "u@example.com"}, {"host": "mail.example.com"}, {}]
)
def test_no_password_is_asked_for_an_account_not_yet_named(named):
    """#457: the connection refuses the missing host or user first, so
    asking here would ask for a password the run cannot use."""
    config = Config(environ={}, **named)

    def prompter(_prompt):
        raise AssertionError("asked for a password")

    config.prompter = prompter

    assert reports.resolve_password(config) == (
        "unset, asked for on connecting",
        None,
    )


# ----------------------------------------------------------------------------
def test_an_unusable_password_is_reported_and_handed_back():
    """Nothing configured and nothing to prompt with: the failure comes back
    to be raised after the settings are shown, never swallowed, and the
    state is unset, since no source failed (#489). The account is named,
    so the password is the first thing missing."""
    config = Config(host="mail.example.com", user="u@example.com", environ={})

    state, failure = reports.resolve_password(config)

    assert state == "unset"
    assert isinstance(failure, MailctlError)
    assert failure.code == "no_password"


# ----------------------------------------------------------------------------
def test_no_password_and_no_one_to_ask_leaves_an_unnamed_account_first():
    """With the account unnamed, the missing setting is refused before the
    password (#457), so nothing comes back to be raised here (#489)."""
    config = Config(user="u@example.com", environ={})

    assert reports.resolve_password(config) == ("unset", None)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("terminal", [True, False])
def test_the_prompt_is_offered_only_with_a_terminal(monkeypatch, terminal):
    """With no terminal nobody can be asked, so no prompter is set and the
    reports name no prompt as the password's source (#489). Red if the
    prompter is set with no terminal, or left off with one."""
    monkeypatch.setattr(cli, "terminal_available", lambda: terminal)

    config = cli.configure(cli.build_parser().parse_args(["config", "test"]))

    assert (config.prompter is cli.ask_password) is terminal
    assert (config.password_origin() is not None) is terminal


# ----------------------------------------------------------------------------
def no_terminal(monkeypatch):
    """Take away every terminal getpass could prompt on: ``/dev/tty`` fails
    to open, as it does in a session with no controlling terminal, and
    stdin is not a terminal."""
    real_open = os.open

    def open_without_tty(path, *args, **kwargs):
        if path == "/dev/tty":
            raise OSError(errno.ENXIO, "No such device or address", path)

        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_without_tty)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("json_flag", [["--json"], []], ids=["json", "text"])
def test_no_terminal_means_no_prompt(
    json_flag, fake_imap, monkeypatch, capsys
):
    """#485: with nobody to ask, the run never prompts. getpass would fall
    back to stdin and stderr, warn, and leave its prompt on the line the
    error is written to; instead the refusal is the only thing on stderr,
    and it is the plain no_password, since no prompt was shown."""
    no_terminal(monkeypatch)
    monkeypatch.setenv("MAILCTL_HOST", "mail.example.com")
    monkeypatch.setenv("MAILCTL_USER", "user@example.com")

    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")

        assert cli.main(["folder", "list", *json_flag]) == 1

    err = capsys.readouterr().err

    assert [str(w.message) for w in warned] == []
    assert len(err.splitlines()) == 1, err
    assert "Password for" not in err
    assert "echoed" not in err

    if json_flag:
        error = json.loads(err)["error"]

        assert error["code"] == "no_password"
        assert "prompt_ended" not in error["fields"]

    else:
        assert err.startswith("mailctl: no password available -- ")


# ----------------------------------------------------------------------------
def test_a_controlling_terminal_is_prompted_on(monkeypatch):
    """#485: with ``/dev/tty`` there, getpass prompts on it whatever stdin
    is -- so a ``--filter -`` document on stdin still gets its prompt."""
    controller, terminal = os.openpty()
    real_open = os.open

    def open_tty(path, *args, **kwargs):
        if path == "/dev/tty":
            return os.dup(terminal)

        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_tty)
    monkeypatch.setattr(sys, "stdin", io.StringIO("a filter document"))

    try:
        assert cli.terminal_available()

    finally:
        os.close(controller)
        os.close(terminal)


# ----------------------------------------------------------------------------
def test_a_terminal_on_stdin_is_prompted_on(monkeypatch):
    """Without ``/dev/tty`` getpass turns echo off on stdin, so a terminal
    there is someone to ask, and the prompt is getpass's."""
    no_terminal(monkeypatch)

    class TerminalStdin(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", TerminalStdin())
    monkeypatch.setattr("getpass.getpass", lambda prompt: f"typed at {prompt}")

    assert cli.ask_password("the prompt") == "typed at the prompt"


# ----------------------------------------------------------------------------
def test_no_stdin_at_all_is_no_terminal(monkeypatch):
    """A process started with fd 0 closed has ``sys.stdin`` None."""
    no_terminal(monkeypatch)
    monkeypatch.setattr(sys, "stdin", None)

    assert cli.ask_password("the prompt") is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(
            ["mail", "search", "--from", "a@b.c", "--raw", "ALL"],
            id="search-criteria-and-raw",
        ),
        pytest.param(
            ["filter", "apply", "--from", "a@b.c"], id="apply-no-action"
        ),
        pytest.param(["filter", "add", "--from", "a@b.c"], id="add-no-action"),
    ],
)
def test_bad_input_fails_before_any_login(argv, fake_imap, monkeypatch):
    """#137: the CLI connects each half on first use, so input refused
    before a server is needed never logs in or asks for the password."""
    import getpass

    def no_prompt(_prompt):
        pytest.fail("the password prompt was reached")

    monkeypatch.setattr(getpass, "getpass", no_prompt)

    sieve_logins = []
    monkeypatch.setattr(
        sieve_client.SieveSession,
        "open",
        lambda *args, **kwargs: sieve_logins.append(args),
    )
    monkeypatch.setenv("MAILCTL_HOST", "mail.example.com")
    monkeypatch.setenv("MAILCTL_USER", "user@example.com")

    assert cli.main(argv) == 1

    assert fake_imap.calls == []
    assert sieve_logins == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            ["messages"],
            "'messages' is now 'mailctl mail search'",
            id="messages",
        ),
        pytest.param(
            ["mail", "search", "--search", "ALL"],
            "unrecognized arguments: --search",
            id="search-flag",
        ),
    ],
)
def test_the_old_names_are_gone(argv, error, capsys):
    """#147: 'messages' became 'search' and its '--search' became '--raw',
    with no alias for either."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)

    assert stopped.value.code == 2
    assert error in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_build_filter_json_is_what_the_filter_loader_reads(capsys):
    """The document 'search --build-filter --json' prints is the one 'add
    --filter' will read (#149), and building it needs no server."""
    code = cli.main(
        [
            "mail",
            "search",
            "--build-filter",
            "--json",
            "--from",
            "a@x.org",
            "--subject",
            "Hi",
            "--match",
            "all",
            "--compare",
            "is",
        ]
    )

    out = capsys.readouterr().out
    expected = Criteria(match="all", compare="is")
    expected.add("From", "a@x.org")
    expected.add("Subject", "Hi")

    assert code == 0
    assert load_filter(out) == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(
            ["--provider", "mxroute", "--env-file", "x.env", "filter", "list"],
            id="before",
        ),
        pytest.param(
            ["filter", "list", "--provider", "mxroute", "--env-file", "x.env"],
            id="after",
        ),
        pytest.param(
            ["--provider=mxroute", "--env-file=x.env", "filter", "list"],
            id="before-with-equals",
        ),
        pytest.param(
            ["--provider", "mxroute", "help", "--env-file", "x.env"],
            id="split-around-help",
        ),
        pytest.param(
            ["filter", "--provider", "mxroute", "--env-file", "x.env", "list"],
            id="between",
        ),
        pytest.param(
            ["filter", "--provider=mxroute", "--env-file=x.env", "list"],
            id="between-with-equals",
        ),
        pytest.param(
            ["--provider", "mxroute", "filter", "--env-file", "x.env", "list"],
            id="split-before-and-between",
        ),
    ],
)
def test_provider_and_env_file_are_taken_on_either_side(argv):
    """#243: both are read before the parsers are built, so they are
    global options and are accepted before the command as well as after
    -- and, #265, between its group and its action."""
    args = cli.build_parser().parse_args(argv)

    assert (args.provider, args.env_file) == ("mxroute", "x.env")


# ----------------------------------------------------------------------------
def test_neither_given_leaves_both_unset():
    args = cli.build_parser().parse_args(["filter", "list"])

    assert (args.provider, args.env_file) == (None, None)


# ----------------------------------------------------------------------------
def test_a_bare_env_file_before_another_option_means_dot_env():
    args = cli.build_parser().parse_args(
        ["--env-file", "--verbose", "filter", "list"]
    )

    assert args.env_file == ".env"


# ----------------------------------------------------------------------------
def test_given_on_both_sides_the_one_after_the_command_wins():
    """As with any option given twice, the later one is taken -- and the
    first pass, which picks the provider's parsers, agrees with it."""
    argv = ["--provider", "nosuch", "filter", "list", "--provider", "mxroute"]

    assert cli.build_parser().parse_args(argv).provider == "mxroute"
    assert cli.provider_offer(argv) is not None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(
            [
                "--provider",
                "nosuch",
                "filter",
                "--provider",
                "mxroute",
                "list",
            ],
            id="between-beats-before",
        ),
        pytest.param(
            [
                "filter",
                "--provider",
                "nosuch",
                "list",
                "--provider",
                "mxroute",
            ],
            id="after-beats-between",
        ),
    ],
)
def test_between_group_and_action_the_later_one_wins(argv):
    """#265: the middle position orders like the other two, and the first
    pass agrees with the real parse about which value is taken."""
    assert cli.build_parser().parse_args(argv).provider == "mxroute"
    assert cli.provider_offer(argv) is not None


# ----------------------------------------------------------------------------
def test_env_file_given_between_and_after_takes_the_later():
    argv = ["filter", "--env-file", "a.env", "list", "--env-file", "b.env"]

    assert cli.build_parser().parse_args(argv).env_file == "b.env"


# ----------------------------------------------------------------------------
def test_a_bare_env_file_between_group_and_action_is_refused_naming_it(
    capsys,
):
    """Between the group and the action, a bare --env-file would take the
    action as its PATH; that is refused as it is before the command."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(["filter", "--env-file", "list"])

    assert stopped.value.code == 2
    assert "'list' is a command, not a file" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_a_bare_env_file_between_before_another_option_means_dot_env():
    args = cli.build_parser().parse_args(
        ["filter", "--env-file", "--verbose", "list"]
    )

    assert args.env_file == ".env"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["--provider", "mxroute", "config", "migrate"],
        ["--env-file", "x.env", "config", "migrate"],
        ["config", "--provider", "mxroute", "migrate"],
        ["config", "--env-file", "x.env", "migrate"],
    ],
    ids=["provider", "env-file", "provider-between", "env-file-between"],
)
def test_a_command_that_reads_no_settings_refuses_them_first(argv, capsys):
    """'config migrate' takes neither after it, so taking one before it
    would be a flag that looks like it took effect and did not."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)

    assert stopped.value.code == 2
    assert "'config migrate' reads no settings" in capsys.readouterr().err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", [["version"], ["version", "--json"]])
@pytest.mark.parametrize(
    "options",
    [
        ["--provider", "mxroute"],
        ["--provider", "nosuch"],
        ["--env-file", "/nonexistent/x.env"],
        ["--env-file=/nonexistent/x.env", "--provider=nosuch", "--verbose"],
    ],
    ids=["provider", "unknown-provider", "missing-env-file", "both"],
)
def test_version_ignores_the_settings_options_before_it(
    options, command, monkeypatch, capsys
):
    """#612 - version ignores them: the same output as without them, and
    neither value is looked at, by the pass that reads the provider ahead
    of the parse included."""

    def read(*_args, **_kwargs):
        raise AssertionError("version read the settings")

    monkeypatch.setattr(cli, "load_config", read)

    assert cli.main(command) == 0
    plain = capsys.readouterr()

    assert cli.main([*options, *command]) == 0
    assert capsys.readouterr() == plain
    assert plain.out


# ----------------------------------------------------------------------------
def test_an_old_name_after_a_provider_is_still_the_command(capsys):
    """The top level now takes options with a value; the value is not
    mistaken for the command word."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--provider", "mxroute", "rules"])

    assert stopped.value.code == 2
    assert "'rules' is now 'mailctl filter list'" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_a_bare_env_file_before_a_command_is_refused_naming_it(capsys):
    """A bare --env-file before the command would take the command as its
    PATH; that is refused, saying so, rather than read as a file."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--env-file", "filter", "list"])

    assert stopped.value.code == 2
    assert "'filter' is a command, not a file" in capsys.readouterr().err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("step", "words"),
    [
        pytest.param(
            ActionStep(FILEINTO, "INBOX.Boss", creates=True),
            "files the message into 'INBOX.Boss', creating it if it is "
            "missing",
            id="file",
        ),
        pytest.param(
            ActionStep(FLAG, "\\Seen"), "adds the flag \\Seen", id="flag"
        ),
        pytest.param(
            ActionStep(UNFLAG, "\\Seen $Work"),
            "removes the flags \\Seen $Work",
            id="flags",
        ),
        pytest.param(ActionStep(FLAG), "adds a flag", id="flag-unknown"),
    ],
)
def test_filter_list_words_what_each_step_acts_with(step, words):
    """The folder and the flag a filter read back acts with are named, and
    several flags are said as several (#504)."""
    assert cli.describe_steps([step]) == words


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name", ["INBOX.Lists", "INBOX.My Lists", "INBOX.Bob's", "a; b $HOME"]
)
def test_a_suggested_command_can_be_pasted(name):
    """#704. Red if a name with a space or a quote reaches the shell as
    anything but one word."""
    command = cli.command_for("folder rename", (name, "INBOX.New"))

    assert shlex.split(command) == [
        "mailctl",
        "folder",
        "rename",
        name,
        "INBOX.New",
    ]


# ----------------------------------------------------------------------------
def test_a_suggested_command_quotes_only_what_needs_it():
    assert cli.command_for("folder subscribe", ("INBOX.Lists",)) == (
        "mailctl folder subscribe INBOX.Lists"
    )
