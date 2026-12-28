"""Setting resolution, and the credential that must never render itself.

The ``Secret`` tests are the hard boundary of this repo. A password that
reaches stdout, a log, or a traceback is compromised, and the defence is
structural rather than careful: every path that could print it goes through
``__str__`` or ``__repr__``, so both are overridden. These tests exercise
each of those paths by name, because "we are careful" is not a testable
property and "``repr`` returns ``<redacted>``" is.

The literal below is not a credential; it is a marker string, and every
assertion is that it is *absent* from some rendering.
"""

import argparse
import os
import traceback
from pathlib import Path

import pytest

from mailctl import MailctlError
from mailctl import config as config_module
from mailctl.api import server as api_server
from mailctl.cli import build_parser, configure, error_text
from mailctl.config import (
    CONFIG_FILE,
    DEFAULT,
    DEFAULT_IMAP_PORT,
    DEFAULT_SIEVE_PORT,
    DEFAULT_SIEVE_TLS,
    DERIVED,
    ENV_FILE,
    ENVIRONMENT,
    FLAG,
    PASSWORD_STATE_LABELS,
    PROMPT,
    Config,
    Secret,
    Source,
    check_backup_location,
    config_path,
    load_config,
    read_config_file,
    read_env_file,
    read_password_file,
    run_password_command,
)

MARKER = "s3cret-marker-value"

# ############################################################################
# Secret
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "render",
    [
        pytest.param(str, id="str"),
        pytest.param(repr, id="repr"),
        pytest.param(lambda s: f"{s}", id="f-string"),
        pytest.param(lambda s: f"{s!r}", id="f-string-repr"),
        pytest.param("{}".format, id="format"),
        # The %-forms are the point of this test, not an oversight: an
        # old-style log line is one of the paths a credential escapes by.
        pytest.param(lambda s: "%s" % (s,), id="percent-s"),  # noqa: UP031
        pytest.param(lambda s: "%r" % (s,), id="percent-r"),  # noqa: UP031
        pytest.param(lambda s: ", ".join([str(s)]), id="join"),
        pytest.param(lambda s: repr([s]), id="inside-a-list"),
        pytest.param(lambda s: repr({"pw": s}), id="inside-a-dict"),
    ],
)
def test_a_secret_never_renders_its_value(render):
    """Every accidental disclosure path, one parameter each.

    The container cases matter as much as the direct ones: a ``Secret``
    inside a dict that lands in a traceback frame is rendered with
    ``repr``, which is exactly how a credential ends up in a bug report.
    """
    rendered = render(Secret(MARKER))

    assert MARKER not in rendered
    assert "redacted" in rendered


# ----------------------------------------------------------------------------
def test_reveal_is_the_only_way_out():
    """Greppable by design: ``reveal()`` marks every real disclosure site."""
    assert Secret(MARKER).reveal() == MARKER


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "password", "repeated"),
    [
        ("Authentication failed.", "made-up", False),
        ("Authentication failed.", "", False),
        ("wrong: ab1", "ab1", True),
        ("wrong: \\\\", "\\\\", True),
        ("wrong: ab", "ab1", False),
        (r'LOGIN u "q\"u\\o"', r'q"u\o', True),
        (repr(b"it's \"q'uo\""), "q'uo", True),
        ("wrong: a\tbcd", "a\tbcd", True),
        (repr(b"wrong: a\tbcd"), "a\tbcd", True),
        ("Password expires in 3 days", "not-a-password", False),
    ],
    ids=[
        "none",
        "empty",
        "short",
        "backslashes",
        "short-in-part",
        "quoted",
        "bytes-repr",
        "tab",
        "tab-in-a-bytes-repr",
        "end-only",
    ],
)
def test_which_words_repeat_a_password(text, password, repeated):
    """imaplib escapes a password's quotes and backslashes as it sends it.
    Asking leaves the secret as redacted as it was."""
    secret = Secret(password)

    assert secret.repeated_in(text) is repeated
    assert (str(secret), repr(secret)) == (
        "<redacted>",
        "<Secret redacted>",
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "truthy"),
    [
        pytest.param(MARKER, True, id="set"),
        pytest.param("", False, id="empty"),
    ],
)
def test_a_secret_is_falsy_when_empty(value, truthy):
    """An empty credential has to be detectable without unwrapping it."""
    assert bool(Secret(value)) is truthy


# ----------------------------------------------------------------------------
def test_a_config_repr_reports_the_credential_state_not_the_credential():
    """A Config lands in tracebacks; the dataclass repr would print it."""
    config = Config(host="mail.example.com", user="me@example.com")
    config._password = Secret(MARKER)

    rendered = repr(config)

    assert MARKER not in rendered
    assert "password=set" in rendered
    assert "mail.example.com" in rendered


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("env", "password_cmd", "expected"),
    [
        pytest.param({}, "", "unset", id="nothing-configured"),
        pytest.param({"MAILCTL_PASSWORD": MARKER}, "", "set", id="from-env"),
        pytest.param(
            {"MAILCTL_PASSWORD_CMD": "echo x"},
            "",
            "set (via command)",
            id="from-env-command",
        ),
        pytest.param({}, "echo x", "set (via command)", id="from-config-cmd"),
    ],
)
def test_password_state_is_a_literal_never_a_value(
    monkeypatch, env, password_cmd, expected
):
    """The discriminator the error messages are allowed to print."""
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    config = Config(password_cmd=password_cmd)

    assert config.password_state() == expected


# ############################################################################
# Password resolution
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_environment_supplies_the_password(monkeypatch):
    monkeypatch.setenv("MAILCTL_PASSWORD", MARKER)

    assert Config().password().reveal() == MARKER


# ----------------------------------------------------------------------------
def test_a_password_command_beats_the_prompter(monkeypatch):
    """Keeping the value out of the environment is the preferred route."""
    monkeypatch.setenv("MAILCTL_PASSWORD_CMD", f"printf {MARKER}")

    config = Config(prompter=lambda _prompt: "prompted-value")

    assert config.password().reveal() == MARKER


# ----------------------------------------------------------------------------
def test_the_prompter_is_the_last_resort():
    """The core never owns the terminal; the front-end passes getpass in."""
    prompts = []

    def prompter(prompt):
        prompts.append(prompt)

        return MARKER

    config = Config(user="me@example.com", prompter=prompter)

    assert config.password().reveal() == MARKER
    assert prompts == ["Password for me@example.com: "]


# ----------------------------------------------------------------------------
def test_a_prompter_may_answer_with_a_secret():
    """Taken as it is, not wrapped again: a Secret inside a Secret would
    hand the connection a Secret where it needs the text."""
    answer = Secret(MARKER)
    config = Config(prompter=lambda _prompt: answer)

    assert config.password() is answer
    assert config.password().reveal() == MARKER


# ----------------------------------------------------------------------------
def test_a_prompt_whose_input_ends_is_no_password():
    """getpass raises EOFError when its input ends; that is a coded
    refusal, never an unexpected error."""

    def ended(_prompt):
        raise EOFError

    config = Config(prompter=ended)

    with pytest.raises(MailctlError) as caught:
        config.password()

    assert caught.value.code == "no_password"
    assert caught.value.fields.get("prompt_ended") is True
    assert "end of input" in str(caught.value)


# ----------------------------------------------------------------------------
def test_a_missing_source_does_not_say_the_prompt_ended():
    """#466: only a prompt whose input ran out says so; no source and no
    prompter is the plain refusal."""
    with pytest.raises(MailctlError) as caught:
        Config().password()

    assert caught.value.code == "no_password"
    assert "prompt_ended" not in caught.value.fields
    assert "end of input" not in str(caught.value)


# ----------------------------------------------------------------------------
def test_a_prompter_with_nobody_to_ask_is_no_password():
    """#485: a prompter that answers None asked nobody, so the refusal is
    the plain one -- no prompt was shown, so none ended."""
    config = Config(prompter=lambda _prompt: None)

    with pytest.raises(MailctlError) as caught:
        config.password()

    assert caught.value.code == "no_password"
    assert "prompt_ended" not in caught.value.fields


# ----------------------------------------------------------------------------
def test_an_empty_secret_from_the_prompter_is_refused():
    config = Config(prompter=lambda _prompt: Secret(""))

    with pytest.raises(MailctlError, match="no password available"):
        config.password()


# ----------------------------------------------------------------------------
def test_an_empty_answer_is_not_kept():
    """#663: kept, it is reported as set and sent as an empty login."""
    answers = ["", MARKER]
    config = Config(prompter=lambda _prompt: answers.pop(0))

    with pytest.raises(MailctlError) as caught:
        config.password()

    assert caught.value.code == "no_password"
    assert config.password_state() == "unset"
    assert config.password().reveal() == MARKER


# ----------------------------------------------------------------------------
def test_a_prompt_answered_in_another_encoding_is_refused_unquoted():
    """#663: getpass decodes what was typed, and its error shows the byte
    it stopped at."""

    def typed(_prompt):
        return b"pass\xffword".decode("utf-8")

    with pytest.raises(MailctlError) as caught:
        Config(prompter=typed).password()

    shown = "".join(traceback.format_exception(caught.value))

    assert caught.value.code == "credentials_not_utf8"
    assert "0xff" not in shown
    assert "position" not in shown


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "which", "refused"),
    [
        ("auth_failed", None, True),
        ("credentials_not_ascii", "password", True),
        ("credentials_not_utf8", "password", True),
        ("credentials_not_ascii", "username", False),
        ("credentials_not_utf8", "username", False),
        ("connection_failed", None, False),
        ("tls_failed", None, False),
    ],
)
def test_which_failures_say_the_password_cannot_log_in(code, which, refused):
    fields = {"which": which} if which else {}
    error = MailctlError("failed", code=code, fields=fields)

    assert config_module.password_refused(error) is refused


# ----------------------------------------------------------------------------
def test_a_forgotten_prompted_password_is_asked_for_again():
    """What a front-end does when the server refused the answer."""
    calls = []
    config = Config(prompter=lambda _p: calls.append(1) or MARKER)

    config.password()
    config.forget_prompted_password()
    config.password()

    assert len(calls) == 2


# ----------------------------------------------------------------------------
def test_a_password_from_anywhere_but_the_prompt_is_not_forgotten(
    monkeypatch,
):
    """Asking again cannot change it, and a password command run again
    could have side effects, so it is kept as resolved."""
    runs = []

    def command(argv):
        runs.append(1)

        return Secret(MARKER)

    monkeypatch.setattr(config_module, "run_password_command", command)
    config = Config(
        password_cmd="pass show mail",
        prompter=lambda _p: pytest.fail("the prompt was reached"),
    )

    first = config.password()
    config.forget_prompted_password()

    assert config.password() is first
    assert len(runs) == 1


# ----------------------------------------------------------------------------
def test_the_resolved_password_is_cached():
    """Resolving twice would prompt twice, or run the helper twice."""
    calls = []

    config = Config(prompter=lambda _p: calls.append(1) or MARKER)

    first = config.password()

    assert config.password() is first
    assert len(calls) == 1


# ----------------------------------------------------------------------------
def test_no_password_and_no_prompter_is_an_actionable_error():
    """A core module with nowhere to ask must fail, never block on stdin."""
    with pytest.raises(MailctlError, match="MAILCTL_PASSWORD_CMD"):
        Config().password()


# ----------------------------------------------------------------------------
def test_the_cli_puts_its_password_flags_first_among_the_ways():
    """#51: the core names the settings; the CLI adds its flags ahead of
    them, as the message has always read."""
    with pytest.raises(MailctlError) as caught:
        Config().password()

    assert "--password" not in str(caught.value)
    assert error_text(caught.value) == (
        "no password available -- pass --password-file, --password-cmd, or "
        "--password, set MAILCTL_PASSWORD_FILE, MAILCTL_PASSWORD_CMD, or "
        "MAILCTL_PASSWORD, or put password_file / password_cmd in the config "
        "file"
    )


# ----------------------------------------------------------------------------
def test_an_empty_prompt_answer_is_refused():
    config = Config(prompter=lambda _prompt: "")

    with pytest.raises(MailctlError, match="no password available"):
        config.password()


# ############################################################################
# The password command
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_password_command_returns_its_first_line():
    """Helpers habitually print a trailing newline, or a second line."""
    secret = run_password_command(f"printf '{MARKER}\\nnoise\\n'")

    assert secret.reveal() == MARKER


# ----------------------------------------------------------------------------
def test_a_password_command_is_split_without_a_shell():
    """No shell means the value can never be re-expanded by one."""
    secret = run_password_command(f"printf '%s' '{MARKER} with spaces'")

    assert secret.reveal() == f"{MARKER} with spaces"


# ----------------------------------------------------------------------------
def test_an_empty_password_command_is_refused():
    with pytest.raises(MailctlError, match="password command is empty"):
        run_password_command("   ")


# ----------------------------------------------------------------------------
def test_a_missing_password_program_is_not_named():
    """#663: the command may be a password given in the wrong place."""
    with pytest.raises(MailctlError, match="could not be run") as caught:
        run_password_command("/nonexistent/credential-helper")

    assert caught.value.code == "password_command_failed"
    assert "No such file" in str(caught.value)
    assert "credential-helper" not in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", [f"'{MARKER}", f"{MARKER}\\"])
def test_a_password_command_that_cannot_be_split_is_refused(command):
    with pytest.raises(MailctlError) as caught:
        run_password_command(command)

    assert caught.value.code == "password_command_invalid"
    assert MARKER not in str(caught.value)


# ----------------------------------------------------------------------------
def test_only_the_line_a_password_command_is_read_for_must_be_utf8():
    """#663: a byte that is not text is refused in the first line alone.
    Elsewhere it is never read, and a failing command's own message in
    another encoding does not hide that it failed."""
    kept = run_password_command(rf"printf '{MARKER}\n\377'")

    assert kept.reveal() == MARKER

    with pytest.raises(MailctlError, match="exit 3"):
        run_password_command(r"sh -c 'printf \\377 >&2; exit 3'")

    with pytest.raises(MailctlError) as caught:
        run_password_command(rf"printf '{MARKER}\377'")

    assert caught.value.code == "password_command_not_utf8"


# ----------------------------------------------------------------------------
def test_a_failing_password_command_does_not_echo_its_output():
    """A helper's stderr may quote the value it was asked for.

    So the failure reports the program and the exit status only -- the one
    place where being less helpful is the correct trade.
    """
    command = f"sh -c 'printf %s {MARKER} >&2; exit 3'"

    with pytest.raises(MailctlError) as caught:
        run_password_command(command)

    assert MARKER not in str(caught.value)
    assert "exit 3" in str(caught.value)
    assert "not shown" in str(caught.value)


# ----------------------------------------------------------------------------
def test_a_silent_password_command_is_refused():
    with pytest.raises(MailctlError, match="produced no output"):
        run_password_command("true")


# ############################################################################
# Setting resolution order
# ############################################################################


# ----------------------------------------------------------------------------
def write_config_file(text: str) -> None:
    """Write a TOML config where ``config_path()`` will look for it."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ----------------------------------------------------------------------------
def test_a_flag_beats_the_environment_beats_the_file_beats_the_default(
    monkeypatch,
):
    """The documented order, asserted as one narrowing sequence.

    Four separate tests would each pass while the *order* was wrong;
    stripping one source at a time is what actually pins the precedence.
    """
    write_config_file('host = "from-file"\n')
    monkeypatch.setenv("MAILCTL_HOST", "from-env")

    args = argparse.Namespace(host="from-flag")
    assert load_config(args).host == "from-flag"

    args = argparse.Namespace(host=None)
    assert load_config(args).host == "from-env"

    monkeypatch.delenv("MAILCTL_HOST")
    assert load_config(args).host == "from-file"

    write_config_file("")
    assert load_config(args).host == ""


# ----------------------------------------------------------------------------
def test_disabled_extensions_climb_the_ladder_whole(tmp_path, monkeypatch):
    """#82: the highest source replaces the lower ones, as every other
    setting does -- it is not a union -- and the source is recorded.

    Stripped one rung at a time, like the host test above, so a wrong
    order or a union fails rather than a single rung passing alone.
    """
    write_config_file('disabled_extensions = ["copy"]\n')
    monkeypatch.setenv("MAILCTL_DISABLED_EXTENSIONS", "regex")
    env_path = write_env_file(
        tmp_path / "x.env", "MAILCTL_DISABLED_EXTENSIONS=envelope\n"
    )

    args = argparse.Namespace(
        disable_extension=["Mailbox"], env_file=str(env_path)
    )
    config = load_config(args)
    assert config.disabled_extensions == {"mailbox"}
    assert config.sources["disabled_extensions"] == Source(
        FLAG, "--disable-extension"
    )

    args = argparse.Namespace(env_file=str(env_path))
    config = load_config(args)
    assert config.disabled_extensions == {"envelope"}
    assert config.sources["disabled_extensions"] == Source(
        ENV_FILE, "MAILCTL_DISABLED_EXTENSIONS", env_path
    )

    args = argparse.Namespace()
    config = load_config(args)
    assert config.disabled_extensions == {"regex"}
    assert config.sources["disabled_extensions"] == Source(
        ENVIRONMENT, "MAILCTL_DISABLED_EXTENSIONS"
    )

    monkeypatch.delenv("MAILCTL_DISABLED_EXTENSIONS")
    config = load_config(args)
    assert config.disabled_extensions == {"copy"}
    assert config.sources["disabled_extensions"].kind == CONFIG_FILE

    write_config_file("")
    config = load_config(args)
    assert config.disabled_extensions == frozenset()
    assert config.sources["disabled_extensions"] == Source(DEFAULT)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("mailbox", {"mailbox"}, id="one"),
        pytest.param(" Mailbox , IMAP4FLAGS ", {"mailbox", "imap4flags"}),
        pytest.param("mailbox,,", {"mailbox"}, id="blanks-dropped"),
    ],
)
def test_a_comma_separated_variable_is_split_and_lower_cased(
    value, expected, monkeypatch
):
    monkeypatch.setenv("MAILCTL_DISABLED_EXTENSIONS", value)

    config = load_config(argparse.Namespace())

    assert config.disabled_extensions == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        pytest.param('disabled_extensions = "mailbox"\n', id="string"),
        pytest.param("disabled_extensions = [1]\n", id="not-names"),
    ],
)
def test_a_config_file_value_that_is_not_a_list_of_names_is_refused(text):
    write_config_file(text)

    with pytest.raises(MailctlError, match="expected a list") as caught:
        load_config(argparse.Namespace())

    assert "config file" in str(caught.value)


# ----------------------------------------------------------------------------
def test_none_clears_a_lower_list_at_every_rung(tmp_path, monkeypatch):
    """#85: ``none`` is an explicitly empty list. It beats a config-file
    list from every rung above it, and its source is recorded -- an empty
    value would fall through instead.
    """
    write_config_file('disabled_extensions = ["copy"]\n')
    env_path = write_env_file(
        tmp_path / "x.env", "MAILCTL_DISABLED_EXTENSIONS=None\n"
    )

    config = load_config(argparse.Namespace(disable_extension=["none"]))
    assert config.disabled_extensions == frozenset()
    assert config.sources["disabled_extensions"] == Source(
        FLAG, "--disable-extension"
    )

    config = load_config(argparse.Namespace(env_file=str(env_path)))
    assert config.disabled_extensions == frozenset()
    assert config.sources["disabled_extensions"] == Source(
        ENV_FILE, "MAILCTL_DISABLED_EXTENSIONS", env_path
    )

    monkeypatch.setenv("MAILCTL_DISABLED_EXTENSIONS", " NONE ")
    config = load_config(argparse.Namespace())
    assert config.disabled_extensions == frozenset()
    assert config.sources["disabled_extensions"] == Source(
        ENVIRONMENT, "MAILCTL_DISABLED_EXTENSIONS"
    )

    monkeypatch.delenv("MAILCTL_DISABLED_EXTENSIONS")
    write_config_file('disabled_extensions = ["none"]\n')
    config = load_config(argparse.Namespace())
    assert config.disabled_extensions == frozenset()
    assert config.sources["disabled_extensions"].kind == CONFIG_FILE


# ----------------------------------------------------------------------------
def test_none_through_the_real_parser_clears_the_config_file():
    write_config_file('disabled_extensions = ["copy"]\n')

    args = build_parser().parse_args(
        ["server", "test", "--disable-extension", "none"]
    )

    config = load_config(args)

    assert config.disabled_extensions == frozenset()
    assert config.sources["disabled_extensions"].kind == FLAG


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "rung",
    ["flag", "env-file", "environment", "config-file"],
)
def test_none_mixed_with_a_name_is_refused(rung, tmp_path, monkeypatch):
    """``none`` means nothing is disabled; with a name beside it the
    request contradicts itself, so it is refused rather than guessed at.
    """
    args = argparse.Namespace()

    if rung == "flag":
        args = argparse.Namespace(disable_extension=["none", "mailbox"])

    elif rung == "env-file":
        env_path = write_env_file(
            tmp_path / "x.env", "MAILCTL_DISABLED_EXTENSIONS=mailbox,none\n"
        )
        args = argparse.Namespace(env_file=str(env_path))

    elif rung == "environment":
        monkeypatch.setenv("MAILCTL_DISABLED_EXTENSIONS", "none,copy")

    else:
        write_config_file('disabled_extensions = ["None", "copy"]\n')

    with pytest.raises(MailctlError, match="'none'") as caught:
        load_config(args)

    assert "cannot be combined" in str(caught.value)


# ----------------------------------------------------------------------------
def test_the_disable_flag_is_repeatable_through_the_real_parser():
    args = build_parser().parse_args(
        [
            "server",
            "test",
            "--disable-extension",
            "mailbox",
            "--disable-extension",
            "copy",
        ]
    )

    config = load_config(args)

    assert config.disabled_extensions == {"mailbox", "copy"}


# ----------------------------------------------------------------------------
def test_the_built_in_defaults_apply_when_nothing_is_configured():
    """4190/starttls is the RFC 5804 default, not a known MXroute fact."""
    config = load_config(argparse.Namespace())

    assert config.sieve_port == DEFAULT_SIEVE_PORT
    assert config.imap_port == DEFAULT_IMAP_PORT
    assert config.sieve_tls == DEFAULT_SIEVE_TLS
    assert config.source_folder == "INBOX"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["filter", "apply", "--from", "x"], id="apply"),
        pytest.param(["filter", "add", "--from", "x"], id="add"),
        pytest.param(["filter", "add", "--like", "1"], id="add-like"),
        pytest.param(["mail", "search"], id="search"),
        pytest.param(["mail", "view", "1"], id="view"),
    ],
)
def test_the_source_folder_resolves_like_every_other_setting(
    argv, tmp_path, monkeypatch
):
    """#63: ``--folder`` defaulting to INBOX in argparse made the config
    key unreachable. Parsed through the real parser, since that default is
    exactly what a hand-built Namespace would not have caught."""
    parser = build_parser()
    env_file = tmp_path / ".env"
    env_file.write_text("MAILCTL_SOURCE_FOLDER=from-env-file\n")

    write_config_file('source_folder = "from-file"\n')
    monkeypatch.setenv("MAILCTL_SOURCE_FOLDER", "from-env")

    def resolved(*extra):
        config = load_config(parser.parse_args([*argv, *extra]))

        return config.source_folder, config.sources["source_folder"].kind

    assert resolved("--folder", "from-flag") == ("from-flag", FLAG)
    assert resolved(f"--env-file={env_file}") == ("from-env-file", ENV_FILE)
    assert resolved() == ("from-env", ENVIRONMENT)

    monkeypatch.delenv("MAILCTL_SOURCE_FOLDER")
    assert resolved() == ("from-file", CONFIG_FILE)

    write_config_file("")
    assert resolved() == ("INBOX", DEFAULT)


# ----------------------------------------------------------------------------
def test_the_imap_host_falls_back_to_the_sieve_host():
    """One hostname is the common case; two is the exception."""
    config = load_config(argparse.Namespace(host="mail.example.com"))

    assert config.imap_host == "mail.example.com"


# ----------------------------------------------------------------------------
def test_an_explicit_imap_host_wins_over_the_fallback():
    config = load_config(
        argparse.Namespace(
            host="mail.example.com", imap_host="imap.example.com"
        )
    )

    assert config.imap_host == "imap.example.com"


# ----------------------------------------------------------------------------
def test_the_password_is_never_read_from_the_config_file():
    """A file on disk is exactly where a credential must not live."""
    write_config_file(f'host = "h"\npassword = "{MARKER}"\n')

    config = load_config(argparse.Namespace())

    assert MARKER not in repr(config)
    assert config.password_state() == "unset"

    with pytest.raises(MailctlError, match="no password available"):
        config.password()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "port",
    [
        pytest.param("not-a-number", id="text"),
        pytest.param("", id="empty-falls-through-to-default"),
    ],
)
def test_a_non_numeric_port_is_named(monkeypatch, port):
    monkeypatch.setenv("MAILCTL_SIEVE_PORT", port)

    if port == "":
        assert load_config(argparse.Namespace()).sieve_port == (
            DEFAULT_SIEVE_PORT
        )

        return

    with pytest.raises(MailctlError, match="sieve_port"):
        load_config(argparse.Namespace())


# ----------------------------------------------------------------------------
def test_an_unknown_tls_mode_is_refused_with_the_valid_set(monkeypatch):
    monkeypatch.setenv("MAILCTL_SIEVE_TLS", "maybe")

    with pytest.raises(MailctlError, match="starttls, ssl, none"):
        load_config(argparse.Namespace())


# ----------------------------------------------------------------------------
def test_an_absent_config_file_is_not_an_error():
    assert read_config_file(config_path()) == {}


# ----------------------------------------------------------------------------
def test_invalid_toml_names_the_file():
    write_config_file("this is not = = toml\n")

    with pytest.raises(MailctlError, match="invalid TOML"):
        read_config_file(config_path())


# ----------------------------------------------------------------------------
def test_config_path_honours_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "elsewhere"))

    assert config_path() == tmp_path / "elsewhere/mailctl/config.toml"


# ############################################################################
# Required settings
# ############################################################################


# ----------------------------------------------------------------------------
def test_require_lists_every_missing_setting_and_its_flag():
    """One message naming all of them beats three round trips."""
    config = Config()

    with pytest.raises(MailctlError) as caught:
        config.require("host", "user", "imap_host")

    message = str(caught.value)

    assert "host, user, imap_host" in message
    assert "--imap-host" not in message
    assert str(config_path()) in message
    assert "Set --host, --user, --imap-host, the matching" in error_text(
        caught.value
    )


# ----------------------------------------------------------------------------
def test_require_passes_when_everything_is_present():
    config = Config(host="h", user="u@example.com")

    assert config.require("host", "user") is None


# ############################################################################
# The password file
# ############################################################################


# ----------------------------------------------------------------------------
def write_password_file(path: Path, contents: str, mode: int = 0o600) -> Path:
    """Write a password file with an explicit mode and return its path.

    Every file here is a marker string under ``tmp_path``; no test in this
    module reads, writes, or names a real credential.
    """
    path.write_text(contents, encoding="utf-8")
    path.chmod(mode)

    return path


# ----------------------------------------------------------------------------
@pytest.fixture
def secret_file(tmp_path):
    """Hand tests a password-file factory rooted at ``tmp_path``."""

    def make(
        contents: str = f"{MARKER}\n", mode: int = 0o600, name="password"
    ):
        return write_password_file(tmp_path / name, contents, mode)

    return make


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        pytest.param(MARKER, MARKER, id="no-trailing-newline"),
        pytest.param(f"{MARKER}\n", MARKER, id="one-newline-goes"),
        pytest.param(f"{MARKER}\r\n", MARKER, id="crlf-goes"),
        pytest.param(f"{MARKER}\n\n", f"{MARKER}\n", id="only-one-goes"),
        pytest.param(f"  {MARKER}  \n", f"  {MARKER}  ", id="spaces-kept"),
        pytest.param(f"{MARKER}\t\n", f"{MARKER}\t", id="tab-kept"),
        pytest.param(f"a {MARKER} b\n", f"a {MARKER} b", id="inner-kept"),
    ],
)
def test_a_password_file_loses_exactly_one_trailing_newline(
    secret_file, contents, expected
):
    """One newline is an editor's; anything else may be the password.

    Stripping the surrounding whitespace too would be the friendlier-
    looking choice and the wrong one: a password ending in a space is
    legal, and eating it produces an authentication failure whose cause is
    invisible from both ends.
    """
    assert read_password_file(secret_file(contents=contents)).reveal() == (
        expected
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "contents",
    [
        pytest.param("", id="empty"),
        pytest.param("\n", id="one-newline"),
        pytest.param("   \n", id="spaces-only"),
        pytest.param("\t\n\n", id="whitespace-only"),
    ],
)
def test_an_empty_password_file_is_refused_by_name(secret_file, contents):
    """A blank file is a half-written one, not a password of spaces."""
    path = secret_file(contents=contents)

    with pytest.raises(MailctlError) as caught:
        read_password_file(path)

    message = str(caught.value)

    assert str(path) in message
    assert "empty" in message


# ----------------------------------------------------------------------------
def test_a_tilde_in_a_password_file_path_is_expanded(
    secret_file, monkeypatch, tmp_path
):
    """#8: ``~/pw`` used to fail naming the literal ``~/pw``."""
    secret_file(name="pw")
    monkeypatch.setenv("HOME", str(tmp_path))

    assert Config(password_file="~/pw").password().reveal() == MARKER
    assert Config(toml_password_file="~/pw").password().reveal() == MARKER


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("spelling", ["$SECRETS_DIR/pw", "${SECRETS_DIR}/pw"])
def test_an_environment_variable_in_a_password_file_path_is_expanded(
    spelling, secret_file, monkeypatch, tmp_path
):
    secret_file(name="pw")
    monkeypatch.setenv("SECRETS_DIR", str(tmp_path))

    assert Config(password_file=spelling).password().reveal() == MARKER


# ----------------------------------------------------------------------------
def test_an_unset_variable_in_a_path_is_left_literal(monkeypatch):
    monkeypatch.delenv("MAILCTL_NO_SUCH_DIR", raising=False)

    path = config_module.expand_path("$MAILCTL_NO_SUCH_DIR/pw")

    assert str(path) == "$MAILCTL_NO_SUCH_DIR/pw"


# ----------------------------------------------------------------------------
def test_a_missing_password_file_gives_the_reason_and_not_the_path(tmp_path):
    """#663: the path may be a password given in the wrong place."""
    path = tmp_path / "no-such-file"

    with pytest.raises(MailctlError) as caught:
        read_password_file(path)

    message = str(caught.value)

    assert caught.value.code == "password_file_unreadable"
    assert "no-such-file" not in message
    assert "No such file" in message


# A path no file can have, and the reason given for it. The home directory
# is one of a user nobody has.
NOT_A_PATH = [
    pytest.param(f"~{MARKER}/pw", "no such user", id="unknown-user"),
    pytest.param(f"/tmp/{MARKER}\0", "NUL character", id="nul"),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("value", "reason"), NOT_A_PATH)
def test_a_password_file_that_cannot_be_a_path_is_unreadable(value, reason):
    """#591. Red if Python's own error escapes, which has no code. The path
    may be a password given in the wrong place, so it is not quoted."""
    config = Config(password_file=value)

    with pytest.raises(MailctlError) as caught:
        config.password()

    assert caught.value.code == "password_file_unreadable"
    assert reason in str(caught.value)
    assert MARKER not in str(caught.value)
    assert config.credential_files() == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("value", "reason"), NOT_A_PATH)
def test_an_env_file_that_cannot_be_a_path_is_unreadable(value, reason):
    with pytest.raises(MailctlError) as caught:
        load_config(argparse.Namespace(env_file=value))

    assert caught.value.code == "env_file_unreadable"
    assert reason in str(caught.value)
    assert MARKER not in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("value", "reason"), NOT_A_PATH)
@pytest.mark.parametrize("setting", ["backup_dir", "backup_root"])
def test_a_backup_place_that_cannot_be_a_path_is_an_invalid_setting(
    setting, value, reason
):
    environ = {f"MAILCTL_{setting.upper()}": value}

    with pytest.raises(MailctlError) as caught:
        load_config(argparse.Namespace(), environ)

    assert caught.value.code == "setting_invalid"
    assert caught.value.fields == {"setting": setting}
    assert reason in str(caught.value)
    assert "(from environment)" in str(caught.value)


# ----------------------------------------------------------------------------
def test_a_password_command_with_a_nul_is_refused():
    """#591. Red if Python's own error escapes, which has no code."""
    with pytest.raises(MailctlError) as caught:
        run_password_command(f"echo {MARKER}\0")

    assert caught.value.code == "password_command_invalid"
    assert MARKER not in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.skipif(
    os.geteuid() == 0, reason="root reads a 0000 file regardless of its mode"
)
def test_an_unreadable_password_file_is_named_but_never_quoted(secret_file):
    """0000 passes the mode check -- nobody but the owner can read it --
    and then fails to open, which is the OS error path this pins."""
    path = secret_file(mode=0o000)

    with pytest.raises(MailctlError) as caught:
        read_password_file(path)

    message = str(caught.value)

    assert str(path) in message
    assert "Permission denied" in message
    assert MARKER not in message


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "mode", [0o600, 0o400], ids=lambda mode: f"{mode:04o}"
)
def test_an_owner_only_password_file_is_accepted(secret_file, mode):
    """The owner's own bits are not our business; shared access is."""
    assert read_password_file(secret_file(mode=mode)).reveal() == MARKER


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "mode",
    [0o640, 0o604, 0o644, 0o660, 0o606, 0o666, 0o444],
    ids=lambda mode: f"{mode:04o}",
)
def test_a_group_or_world_readable_password_file_is_refused(secret_file, mode):
    """Any bit in 0o077 means somebody else can read the credential.

    A refusal rather than a warning, matching ``psql``'s ``~/.pgpass``:
    the message has to be actionable on its own, so it carries the path,
    the mode found, and the command that fixes it -- and never a byte of
    what the file holds.
    """
    path = secret_file(mode=mode)

    with pytest.raises(MailctlError) as caught:
        read_password_file(path)

    message = str(caught.value)

    assert str(path) in message
    assert f"{mode:04o}" in message
    assert "chmod 600" in message
    assert MARKER not in message

    assert message.splitlines() == [
        f"password file {path} is readable by group/other (mode {mode:04o});",
        "mailctl refuses to read it.",
        f"Fix with: chmod 600 {path}",
    ]


# ----------------------------------------------------------------------------
def test_a_refused_password_file_is_never_opened(secret_file, monkeypatch):
    """The check is worth little if the credential is read anyway.

    A file whose mode is wrong may be being read by something else at this
    moment; the point of refusing is to not add ourselves to that list.
    """

    def explode(*args, **kwargs):
        raise AssertionError("the file was opened despite its mode")

    monkeypatch.setattr(Path, "read_text", explode)

    with pytest.raises(MailctlError, match="refuses to read it"):
        read_password_file(secret_file(mode=0o644))


# ----------------------------------------------------------------------------
def test_a_password_file_supplies_the_credential(secret_file):
    config = Config(password_file=str(secret_file()))

    assert config.password_state() == "set (via file)"
    assert config.password().reveal() == MARKER


# ############################################################################
# Password source precedence
# ############################################################################

# The ladder, highest first. The three flags share one rung because
# argparse refuses more than one of them, so they are never in contention
# with each other -- only with everything below.
FLAG_LEVELS = ("flag-file", "flag-cmd", "flag-value")
AMBIENT_LEVELS = (
    "dotenv-file",
    "dotenv-cmd",
    "dotenv-literal",
    "env-file",
    "env-cmd",
    "env-literal",
    "toml-file",
    "toml-cmd",
)

PASSWORD_LEVELS = FLAG_LEVELS + AMBIENT_LEVELS

PASSWORD_LEVEL_STATE = {
    "flag-file": "set (via file)",
    "flag-cmd": "set (via command)",
    "flag-value": "set (via flag)",
    "dotenv-file": "set (via file)",
    "dotenv-cmd": "set (via command)",
    "dotenv-literal": "set",
    "env-file": "set (via file)",
    "env-cmd": "set (via command)",
    "env-literal": "set",
    "toml-file": "set (via file)",
    "toml-cmd": "set (via command)",
}

# Every pair a rung has to win, generated rather than written out: the
# interesting property is "each beats all of the ones below it", and 25
# hand-copied tests are 25 chances to transcribe the order wrongly.
PASSWORD_PRECEDENCE_PAIRS = [
    (winner, loser) for winner in FLAG_LEVELS for loser in AMBIENT_LEVELS
] + [
    (winner, loser)
    for index, winner in enumerate(AMBIENT_LEVELS)
    for loser in AMBIENT_LEVELS[index + 1 :]
]


# ----------------------------------------------------------------------------
def printf_command(value: str) -> str:
    """Return a credential command that prints ``value`` and nothing else."""
    return f"printf %s {value}"


# ----------------------------------------------------------------------------
def write_password_toml(values: dict) -> None:
    """Write the config file holding just the credential keys given."""
    write_config_file(
        "".join(f'{key} = "{value}"\n' for key, value in values.items())
    )


# ----------------------------------------------------------------------------
def arrange_password_source(
    level: str, value: str, tmp_path, monkeypatch, flags: dict, toml: dict
) -> None:
    """Configure one rung of the ladder to supply ``value``.

    ``flags`` becomes the argparse namespace and ``toml`` the config file,
    so a caller can arrange several rungs at once and then build the
    Config exactly the way the CLI does. A ``dotenv-*`` rung appends a
    line to one shared env file and points ``--env-file`` at it.
    """
    if level.startswith("dotenv-"):
        line = {
            "dotenv-file": "MAILCTL_PASSWORD_FILE={}".format(
                write_password_file(tmp_path / level, f"{value}\n")
            ),
            "dotenv-cmd": f"MAILCTL_PASSWORD_CMD={printf_command(value)}",
            "dotenv-literal": f"MAILCTL_PASSWORD={value}",
        }[level]

        env_file = tmp_path / "ladder.env"

        with env_file.open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")

        env_file.chmod(0o600)
        flags["env_file"] = str(env_file)

        return

    match level:
        case "flag-file":
            flags["password_file"] = str(
                write_password_file(tmp_path / level, f"{value}\n")
            )

        case "flag-cmd":
            flags["password_cmd"] = printf_command(value)

        case "flag-value":
            flags["password"] = value

        case "env-file":
            monkeypatch.setenv(
                "MAILCTL_PASSWORD_FILE",
                str(write_password_file(tmp_path / level, f"{value}\n")),
            )

        case "env-cmd":
            monkeypatch.setenv("MAILCTL_PASSWORD_CMD", printf_command(value))

        case "env-literal":
            monkeypatch.setenv("MAILCTL_PASSWORD", value)

        case "toml-file":
            toml["password_file"] = str(
                write_password_file(tmp_path / level, f"{value}\n")
            )

        case "toml-cmd":
            toml["password_cmd"] = printf_command(value)

        case _:
            raise AssertionError(f"unknown password level {level!r}")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(("winner", "loser"), PASSWORD_PRECEDENCE_PAIRS)
def test_a_higher_password_source_beats_every_lower_one(
    winner, loser, tmp_path, monkeypatch
):
    """Both rungs configured at once; only the order decides the outcome.

    Configuring one source at a time would pass against any ordering at
    all. Two at a time is what makes the assertion about precedence rather
    than about resolution.
    """
    flags: dict = {}
    toml: dict = {}

    arrange_password_source(
        loser, f"from-{loser}", tmp_path, monkeypatch, flags, toml
    )
    arrange_password_source(
        winner, f"from-{winner}", tmp_path, monkeypatch, flags, toml
    )

    write_password_toml(toml)

    config = load_config(argparse.Namespace(**flags))

    assert config.password_state() == PASSWORD_LEVEL_STATE[winner]
    assert config.password().reveal() == f"from-{winner}"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("level", PASSWORD_LEVELS)
def test_every_configured_source_beats_the_prompt(
    level, tmp_path, monkeypatch
):
    """The prompt is the last rung, below all seven of the others."""
    flags: dict = {}
    toml: dict = {}

    arrange_password_source(
        level, f"from-{level}", tmp_path, monkeypatch, flags, toml
    )
    write_password_toml(toml)

    config = load_config(argparse.Namespace(**flags))
    config.prompter = lambda _prompt: pytest.fail("the prompt was reached")

    assert config.password().reveal() == f"from-{level}"


# ----------------------------------------------------------------------------
def test_an_explicit_password_cmd_flag_beats_an_exported_password(
    monkeypatch,
):
    """The regression: a flag typed for this run beats an ambient variable.

    The failure it prevents is not cosmetic. With MAILCTL_PASSWORD
    exported for one account, a --password-cmd naming a *second* account
    used to be ignored, and the command authenticated as the first -- the
    wrong account, silently, with no error anywhere.
    """
    monkeypatch.setenv("MAILCTL_PASSWORD", "from-env")

    config = load_config(
        argparse.Namespace(password_cmd=printf_command("from-flag"))
    )

    assert config.password_state() == "set (via command)"
    assert config.password().reveal() == "from-flag"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("level", PASSWORD_LEVELS)
def test_password_state_reports_a_label_and_never_a_value(
    level, tmp_path, monkeypatch
):
    """Whichever source is in play, the state is one of four literals."""
    flags: dict = {}
    toml: dict = {}

    arrange_password_source(level, MARKER, tmp_path, monkeypatch, flags, toml)
    write_password_toml(toml)

    config = load_config(argparse.Namespace(**flags))

    assert config.password_state() in set(PASSWORD_STATE_LABELS.values())
    assert MARKER not in config.password_state()

    config.password()

    assert config.password_state() == "set"
    assert MARKER not in repr(config)


# ############################################################################
# The credential flags
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(
            ["--password", "x", "--password-file", "f"], id="value-and-file"
        ),
        pytest.param(
            ["--password", "x", "--password-cmd", "c"], id="value-and-cmd"
        ),
        pytest.param(
            ["--password-file", "f", "--password-cmd", "c"], id="file-and-cmd"
        ),
    ],
)
def test_two_credential_flags_are_refused_by_argparse(capsys, argv):
    """Three explicit instructions have no natural ranking between them.

    Saying so is better than picking one: a silent winner is a rule the
    user has to have memorised to predict what just authenticated.
    """
    with pytest.raises(SystemExit) as caught:
        build_parser().parse_args(["server", "test", *argv])

    assert caught.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "warns"),
    [
        pytest.param(["--password", MARKER], True, id="inline-warns"),
        pytest.param(["--password-cmd", "true"], False, id="cmd-silent"),
        pytest.param(["--password-file", "f"], False, id="file-silent"),
        pytest.param([], False, id="nothing-silent"),
    ],
)
def test_only_the_inline_password_flag_warns(capsys, argv, warns):
    """What it gives away is not obvious, so the tool says it once.

    The value is readable in the process list by every user on the machine
    while the command runs, and the shell wrote it to history before
    mailctl started. The warning names neither the value nor a fragment
    of it.
    """
    configure(build_parser().parse_args(["server", "test", *argv]))

    captured = capsys.readouterr().err

    assert bool(captured) is warns
    assert MARKER not in captured

    if warns:
        assert "process list" in captured
        assert "--password-file" in captured


# ----------------------------------------------------------------------------
def test_a_flag_supplied_password_is_redacted_like_any_other():
    """The least safe source is not a less protected one."""
    config = load_config(argparse.Namespace(password=MARKER))
    secret = config.password()

    assert secret.reveal() == MARKER
    assert MARKER not in f"{secret}"
    assert MARKER not in f"{secret!r}"
    assert MARKER not in "%s" % (secret,)  # noqa: UP031
    assert MARKER not in repr(config)


# ############################################################################
# The env file
# ############################################################################


# ----------------------------------------------------------------------------
def write_env_file(path: Path, text: str, mode: int = 0o600) -> Path:
    """Write an env file with an explicit mode and return its path."""
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)

    return path


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param("MAILCTL_HOST=h.example", "h.example", id="plain"),
        pytest.param(
            "export MAILCTL_HOST=h.example", "h.example", id="export"
        ),
        pytest.param("MAILCTL_HOST='h.example'", "h.example", id="single"),
        pytest.param('MAILCTL_HOST="h.example"', "h.example", id="double"),
        pytest.param("MAILCTL_HOST= h.example  ", "h.example", id="trimmed"),
        pytest.param("MAILCTL_HOST=' a b '", " a b ", id="quoted-kept"),
        pytest.param("MAILCTL_HOST=a=b", "a=b", id="equals-in-value"),
        pytest.param("MAILCTL_HOST=$HOME", "$HOME", id="no-interpolation"),
        pytest.param("MAILCTL_HOST=a # b", "a # b", id="no-inline-comment"),
        pytest.param('MAILCTL_HOST="it\'s"', "it's", id="other-quote"),
        pytest.param("MAILCTL_HOST=", "", id="empty"),
    ],
)
def test_an_env_file_line_is_read_the_plain_way(tmp_path, line, expected):
    """One pair of matching quotes goes; nothing is expanded or escaped."""
    env_file = read_env_file(write_env_file(tmp_path / ".env", f"{line}\n"))

    assert env_file.values["MAILCTL_HOST"] == expected


# ----------------------------------------------------------------------------
def test_comments_blanks_and_other_programs_keys_are_skipped(tmp_path):
    """A .env shared with another tool is read for MAILCTL_* only."""
    path = write_env_file(
        tmp_path / ".env",
        "# a comment\n"
        "\n"
        "   \n"
        "  # an indented comment\n"
        "DATABASE_URL=postgres://elsewhere\n"
        "export PATH=/nope\n"
        "MAILCTL_USER=me@example.com\n",
    )

    assert read_env_file(path).values == {"MAILCTL_USER": "me@example.com"}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("line", "reason"),
    [
        pytest.param(MARKER, "not a KEY=VALUE line", id="no-equals"),
        pytest.param(
            f"MX ROUTE={MARKER}", "not a KEY=VALUE line", id="bad-key"
        ),
        pytest.param(f"={MARKER}", "not a KEY=VALUE line", id="no-key"),
        pytest.param(
            f"MAILCTL_PASSWORD='{MARKER}",
            "unterminated quote",
            id="open-quote",
        ),
        pytest.param(
            f"MAILCTL_PASSWORD=\"{MARKER}'",
            "unterminated quote",
            id="mismatch",
        ),
    ],
)
def test_a_bad_env_line_is_named_by_number_and_never_quoted(
    tmp_path, line, reason
):
    """The line could be a password, so only its position is reported."""
    path = write_env_file(tmp_path / ".env", f"# first\n\n{line}\n")

    with pytest.raises(MailctlError) as caught:
        read_env_file(path)

    message = str(caught.value)

    assert str(path) in message
    assert "line 3" in message
    assert reason in message
    assert MARKER not in message


# ----------------------------------------------------------------------------
def test_a_missing_env_file_is_refused_without_its_path(tmp_path):
    """#373: the path was typed as --env-file's value, and may be a
    password given in the wrong place, so it is not quoted back."""
    missing = tmp_path / "nowhere.env"

    with pytest.raises(MailctlError, match="cannot be read") as caught:
        read_env_file(missing)

    assert "nowhere" not in str(caught.value)


# ----------------------------------------------------------------------------
def test_an_env_file_that_is_not_utf8_is_refused_without_its_path(tmp_path):
    path = tmp_path / ".env"
    path.write_bytes(b"MAILCTL_HOST=\xff\xfe\n")

    with pytest.raises(MailctlError, match="not valid UTF-8") as caught:
        read_env_file(path)

    assert str(path) not in str(caught.value)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660, 0o666])
def test_an_env_file_with_a_password_and_a_shared_mode_is_refused(
    tmp_path, mode
):
    """The password-file bar, applied to the file that now holds one."""
    path = write_env_file(
        tmp_path / ".env", f"MAILCTL_PASSWORD={MARKER}\n", mode
    )

    with pytest.raises(MailctlError) as caught:
        read_env_file(path)

    message = str(caught.value)

    assert str(path) in message
    assert f"{mode:04o}" in message
    assert f"chmod 600 {path}" in message
    assert MARKER not in message

    assert message.splitlines() == [
        f"env file {path} sets MAILCTL_PASSWORD and is readable by "
        f"group/other (mode {mode:04o});",
        "mailctl refuses to use it.",
        f"Fix with: chmod 600 {path}",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("mode", [0o600, 0o400])
def test_an_owner_only_env_file_may_hold_a_password(tmp_path, mode):
    path = write_env_file(
        tmp_path / ".env", f"MAILCTL_PASSWORD={MARKER}\n", mode
    )

    password = read_env_file(path).password

    assert password is not None
    assert password.reveal() == MARKER


# ----------------------------------------------------------------------------
def test_a_shared_env_file_without_a_password_is_accepted(tmp_path):
    """Only a literal password raises the bar; a pointer to one does not."""
    path = write_env_file(
        tmp_path / ".env",
        "MAILCTL_HOST=h.example\nMAILCTL_PASSWORD_FILE=/somewhere/pw\n",
        0o644,
    )

    assert read_env_file(path).values["MAILCTL_HOST"] == "h.example"


# ----------------------------------------------------------------------------
def test_an_env_file_password_never_renders(tmp_path):
    """Held as a Secret from the moment it is parsed, not a plain str."""
    path = write_env_file(tmp_path / ".env", f"MAILCTL_PASSWORD={MARKER}\n")
    env_file = read_env_file(path)

    assert isinstance(env_file.password, Secret)
    assert "MAILCTL_PASSWORD" not in env_file.values
    assert MARKER not in repr(env_file)

    config = load_config(argparse.Namespace(env_file=str(path)))

    assert MARKER not in repr(config)
    assert config.password().reveal() == MARKER


# ----------------------------------------------------------------------------
def test_an_env_file_beats_the_environment_beats_the_file(
    tmp_path, monkeypatch
):
    """The narrowing sequence again, with the env file in its rung.

    Both directions are asserted: the flag beats the env file, and the env
    file beats an exported variable -- it was named for this run, which is
    the same reason a flag beats one.
    """
    write_config_file('host = "from-toml"\n')
    monkeypatch.setenv("MAILCTL_HOST", "from-env")
    path = write_env_file(tmp_path / ".env", "MAILCTL_HOST=from-env-file\n")

    args = argparse.Namespace(host="from-flag", env_file=str(path))
    assert load_config(args).host == "from-flag"

    args = argparse.Namespace(host=None, env_file=str(path))
    assert load_config(args).host == "from-env-file"

    args = argparse.Namespace(host=None, env_file=None)
    assert load_config(args).host == "from-env"

    monkeypatch.delenv("MAILCTL_HOST")
    assert load_config(args).host == "from-toml"


# ----------------------------------------------------------------------------
def test_every_setting_can_come_from_the_env_file(tmp_path):
    path = write_env_file(
        tmp_path / ".env",
        "MAILCTL_HOST=h.example\n"
        "MAILCTL_USER=me@example.com\n"
        "MAILCTL_IMAP_HOST=imap.example\n"
        "MAILCTL_IMAP_PORT=143\n"
        "MAILCTL_SIEVE_PORT=4191\n"
        "MAILCTL_SIEVE_TLS=ssl\n"
        f"MAILCTL_BACKUP_DIR={tmp_path / 'b'}\n",
    )

    config = load_config(argparse.Namespace(env_file=str(path)))

    assert (config.host, config.user, config.imap_host) == (
        "h.example",
        "me@example.com",
        "imap.example",
    )
    assert (config.imap_port, config.sieve_port) == (143, 4191)
    assert config.sieve_tls == "ssl"
    assert config.backup_dir == tmp_path / "b"


# ----------------------------------------------------------------------------
def test_the_env_file_does_not_touch_the_process_environment(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("MAILCTL_HOST", raising=False)
    path = write_env_file(tmp_path / ".env", "MAILCTL_HOST=h.example\n")
    before = dict(os.environ)

    load_config(argparse.Namespace(env_file=str(path)))

    assert dict(os.environ) == before


# ----------------------------------------------------------------------------
def test_an_explicit_environ_mapping_replaces_os_environ(monkeypatch):
    monkeypatch.setenv("MAILCTL_HOST", "from-os")

    config = load_config(argparse.Namespace(), {"MAILCTL_HOST": "from-map"})

    assert config.host == "from-map"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        pytest.param(["server", "test"], None, id="absent"),
        pytest.param(["server", "test", "--env-file"], ".env", id="bare"),
        pytest.param(
            ["server", "test", "--env-file", "x.env"], "x.env", id="named"
        ),
        pytest.param(
            ["server", "test", "--env-file=x.env"], "x.env", id="equals"
        ),
    ],
)
def test_the_env_file_flag_defaults_to_dot_env(argv, expected):
    assert build_parser().parse_args(argv).env_file == expected


# ----------------------------------------------------------------------------
def test_a_bare_env_file_flag_reads_dot_env_in_the_current_directory(
    tmp_path, monkeypatch
):
    write_env_file(tmp_path / ".env", "MAILCTL_HOST=from-cwd\n")
    monkeypatch.chdir(tmp_path)

    config = configure(
        build_parser().parse_args(["server", "test", "--env-file"])
    )

    assert config.host == "from-cwd"


# ----------------------------------------------------------------------------
def test_a_missing_env_file_named_by_the_flag_is_an_error(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)

    with pytest.raises(MailctlError, match=r"the env file cannot be read"):
        configure(build_parser().parse_args(["server", "test", "--env-file"]))


# ----------------------------------------------------------------------------
def test_delete_mode_is_trash_unless_a_setting_says_discard(monkeypatch):
    assert load_config(argparse.Namespace()).delete_mode == "trash"

    write_config_file('delete_mode = "discard"\n')

    assert load_config(argparse.Namespace()).delete_mode == "discard"

    monkeypatch.setenv("MAILCTL_DELETE_MODE", "trash")

    assert load_config(argparse.Namespace()).delete_mode == "trash"


# ----------------------------------------------------------------------------
def test_a_delete_mode_it_does_not_know_is_refused():
    """Red if a misspelt mode falls through to one of the two."""
    write_config_file('delete_mode = "Discard"\n')

    with pytest.raises(MailctlError, match="not one of") as caught:
        load_config(argparse.Namespace())

    assert caught.value.code == "setting_invalid"
    assert caught.value.fields == {"setting": "delete_mode"}


# ----------------------------------------------------------------------------
def test_the_addresses_to_send_as_climb_the_ladder_whole(
    tmp_path, monkeypatch
):
    """Red if a variable is not split, or adds to the file's list."""
    assert load_config(argparse.Namespace()).send_as == ()

    write_config_file('send_as = ["Sales@example.com", "b@example.org"]\n')

    assert load_config(argparse.Namespace()).send_as == (
        "Sales@example.com",
        "b@example.org",
    )

    monkeypatch.setenv("MAILCTL_SEND_AS", "c@example.com, d@example.com,")

    assert load_config(argparse.Namespace()).send_as == (
        "c@example.com",
        "d@example.com",
    )

    env_path = write_env_file(
        tmp_path / ".env", "MAILCTL_SEND_AS=e@example.com\n"
    )
    config = load_config(argparse.Namespace(env_file=str(env_path)))

    assert config.send_as == ("e@example.com",)


# ----------------------------------------------------------------------------
def test_addresses_to_send_as_that_are_no_list_are_refused():
    write_config_file('send_as = "sales@example.com"\n')

    with pytest.raises(MailctlError, match="list of addresses") as caught:
        load_config(argparse.Namespace())

    assert caught.value.code == "setting_invalid"
    assert caught.value.fields == {"setting": "send_as"}


# ----------------------------------------------------------------------------
def test_the_folder_alias_notice_is_on_unless_a_setting_turns_it_off(
    tmp_path, monkeypatch
):
    """#616. Red if ``false`` is taken for unset, or as text that is true."""
    assert load_config(argparse.Namespace()).folder_alias_notice is True

    write_config_file("folder_alias_notice = false\n")

    assert load_config(argparse.Namespace()).folder_alias_notice is False

    monkeypatch.setenv("MAILCTL_FOLDER_ALIAS_NOTICE", "True")

    assert load_config(argparse.Namespace()).folder_alias_notice is True

    path = write_env_file(
        tmp_path / ".env", "MAILCTL_FOLDER_ALIAS_NOTICE=false\n"
    )
    args = argparse.Namespace(env_file=str(path))

    assert load_config(args).folder_alias_notice is False


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("value", ['"no"', "0"])
def test_a_folder_alias_notice_neither_true_nor_false_is_refused(value):
    write_config_file(f"folder_alias_notice = {value}\n")

    with pytest.raises(MailctlError, match="not true or false") as caught:
        load_config(argparse.Namespace())

    assert caught.value.code == "setting_invalid"
    assert caught.value.fields == {"setting": "folder_alias_notice"}


# ----------------------------------------------------------------------------
def test_a_bad_sieve_tls_mode_names_where_it_came_from(tmp_path):
    path = write_env_file(tmp_path / ".env", "MAILCTL_SIEVE_TLS=maybe\n")

    with pytest.raises(MailctlError, match="not one of") as caught:
        load_config(argparse.Namespace(env_file=str(path)))

    assert f"env file {path}" in str(caught.value)


# ############################################################################
# Provenance
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "rung", ["flag", "env file", "environment", "config file", "default"]
)
def test_each_rung_records_itself_as_the_source(rung, tmp_path, monkeypatch):
    """Every rung supplies ``host`` in turn; the source must name it."""
    args = argparse.Namespace()

    match rung:
        case "flag":
            args.host = "h"
        case "env file":
            args.env_file = str(
                write_env_file(tmp_path / ".env", "MAILCTL_HOST=h\n")
            )
        case "environment":
            monkeypatch.setenv("MAILCTL_HOST", "h")
        case "config file":
            write_config_file('host = "h"\n')

    source = load_config(args).sources["host"]

    assert source.kind == rung

    expected = {
        "flag": Source(FLAG, "--host"),
        "env file": Source(ENV_FILE, "MAILCTL_HOST", tmp_path / ".env"),
        "environment": Source(ENVIRONMENT, "MAILCTL_HOST"),
        "config file": Source(CONFIG_FILE, "host", config_path()),
        "default": Source(DEFAULT),
    }[rung]

    assert source == expected


# ----------------------------------------------------------------------------
def test_every_setting_records_a_source():
    config = load_config(argparse.Namespace(host="h"))

    assert set(config.sources) == {
        "provider",
        "host",
        "user",
        "imap_host",
        "imap_port",
        "sieve_port",
        "sieve_tls",
        "smtp_host",
        "smtp_port",
        "backup_dir",
        "default_folder",
        "source_folder",
        "trash_folder",
        "junk_folder",
        "drafts_folder",
        "sent_folder",
        "delete_mode",
        "send_as",
        "folder_alias_notice",
        "disabled_extensions",
    }


# ----------------------------------------------------------------------------
def test_the_imap_host_records_that_it_was_copied_from_the_host():
    config = load_config(argparse.Namespace(host="h"))

    assert config.sources["imap_host"] == Source(DERIVED, "host")
    assert config.sources["imap_host"].describe() == "same as host"


# ----------------------------------------------------------------------------
def test_the_sent_folder_is_unset_then_the_files_then_the_variables(
    monkeypatch, tmp_path
):
    assert load_config(argparse.Namespace(host="h")).sent_folder == ""

    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text('sent_folder = "file"\n')

    assert load_config(argparse.Namespace(host="h")).sent_folder == "file"

    monkeypatch.setenv("MAILCTL_SENT_FOLDER", "ambient")

    assert load_config(argparse.Namespace(host="h")).sent_folder == "ambient"

    env_file = tmp_path / "account.env"
    env_file.write_text("MAILCTL_SENT_FOLDER=named\n")
    named = argparse.Namespace(host="h", env_file=str(env_file))

    assert load_config(named).sent_folder == "named"


# ----------------------------------------------------------------------------
def test_the_sending_server_is_the_host_on_465_unless_set(monkeypatch):
    config = load_config(argparse.Namespace(host="h"))

    assert (config.smtp_host, config.smtp_port) == ("h", 465)
    assert config.sources["smtp_host"] == Source(DERIVED, "host")
    assert config.sources["smtp_port"] == Source(DEFAULT)

    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text('smtp_host = "file"\nsmtp_port = 2525\n')
    config = load_config(argparse.Namespace(host="h"))

    assert (config.smtp_host, config.smtp_port) == ("file", 2525)

    monkeypatch.setenv("MAILCTL_SMTP_HOST", "ambient")
    monkeypatch.setenv("MAILCTL_SMTP_PORT", "587")
    config = load_config(argparse.Namespace(host="h"))

    assert (config.smtp_host, config.smtp_port) == ("ambient", 587)

    config = load_config(
        argparse.Namespace(host="h", smtp_host="flag", smtp_port=1465)
    )

    assert (config.smtp_host, config.smtp_port) == ("flag", 1465)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("parser", "command"),
    [(build_parser, ["config", "test"]), (api_server.build_parser, [])],
    ids=["cli", "api"],
)
def test_each_front_end_takes_the_sending_settings(parser, command):
    """Red with either flag missing from one front-end's parser."""
    args = parser().parse_args(
        [*command, "--smtp-host", "s.example.com", "--smtp-port", "587"]
    )

    assert (args.smtp_host, args.smtp_port) == ("s.example.com", 587)


# ----------------------------------------------------------------------------
def test_a_flag_typed_with_the_default_value_is_still_a_flag():
    """#55: a typed 4190 is the user's value, not "the default"."""
    config = load_config(argparse.Namespace(sieve_port=DEFAULT_SIEVE_PORT))

    assert config.sources["sieve_port"] == Source(FLAG, "--sieve-port")
    assert config.sources["sieve_tls"] == Source(DEFAULT)


# ----------------------------------------------------------------------------
def test_the_consulted_sources_are_listed_highest_first(tmp_path):
    path = write_env_file(tmp_path / ".env", "MAILCTL_HOST=h\n")

    assert load_config(argparse.Namespace()).consulted == [Source(ENVIRONMENT)]

    write_config_file("")

    assert load_config(argparse.Namespace(env_file=str(path))).consulted == [
        Source(ENV_FILE, path=path),
        Source(ENVIRONMENT),
        Source(CONFIG_FILE, path=config_path()),
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("level", PASSWORD_LEVELS)
def test_the_password_origin_names_its_rung_and_not_its_value(
    level, tmp_path, monkeypatch
):
    flags: dict = {}
    toml: dict = {}

    arrange_password_source(level, MARKER, tmp_path, monkeypatch, flags, toml)
    write_password_toml(toml)

    config = load_config(argparse.Namespace(**flags))
    origin = config.password_origin()

    assert origin is not None

    expected_kind = {
        "flag": FLAG,
        "dotenv": ENV_FILE,
        "env": ENVIRONMENT,
        "toml": CONFIG_FILE,
    }[level.split("-")[0]]

    assert origin.kind == expected_kind
    assert MARKER not in repr(origin)
    assert MARKER not in origin.describe()

    config.password()

    assert config.password_origin() == origin


# ----------------------------------------------------------------------------
def test_the_prompt_is_the_password_origin_only_when_there_is_one():
    assert Config().password_origin() is None

    config = Config(prompter=lambda _prompt: MARKER)

    assert config.password_origin() == Source(PROMPT)

    config.password()

    assert config.password_origin() == Source(PROMPT)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (Source(FLAG, "--host"), "flag --host"),
        (Source(ENV_FILE, "MAILCTL_HOST", Path(".env")), "env file .env"),
        (Source(ENVIRONMENT, "MAILCTL_HOST"), "environment"),
        (Source(CONFIG_FILE, "host", Path("/c.toml")), "config file /c.toml"),
        (Source(DEFAULT), "default"),
        (Source(DERIVED, "host"), "same as host"),
        (Source(PROMPT), "interactive prompt"),
    ],
)
def test_a_source_describes_itself_in_a_short_phrase(source, expected):
    assert source.describe() == expected


# ############################################################################
# The backup root (#230)
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def backup_root(tmp_path, monkeypatch) -> Path:
    """A root set in the process environment, as the Docker image sets it."""
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("MAILCTL_BACKUP_ROOT", str(root))

    return root


# ----------------------------------------------------------------------------
def arrange_backup_dir(rung: str, value: str, tmp_path, monkeypatch):
    """Put ``value`` on one rung of the ladder; return the args to load."""
    args = argparse.Namespace(backup_dir=None, env_file=None)

    if rung == "flag":
        args.backup_dir = value

    elif rung == "env-file":
        path = write_env_file(
            tmp_path / ".env", f"MAILCTL_BACKUP_DIR={value}\n"
        )
        args.env_file = str(path)

    elif rung == "environment":
        monkeypatch.setenv("MAILCTL_BACKUP_DIR", value)

    else:
        write_config_file(f'backup_dir = "{value}"\n')

    return args


RUNGS = ["flag", "env-file", "environment", "config-file"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("rung", RUNGS)
def test_a_backup_dir_outside_the_root_is_refused_from_every_rung(
    rung, backup_root, tmp_path, monkeypatch
):
    outside = tmp_path / "shm"
    args = arrange_backup_dir(rung, str(outside), tmp_path, monkeypatch)

    with pytest.raises(MailctlError) as caught:
        load_config(args)

    assert caught.value.code == "backup_outside_root"
    assert caught.value.fields == {
        "setting": "backup_dir",
        "where": str(outside.resolve()),
        "root": str(backup_root.resolve()),
    }
    assert not outside.exists()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("rung", RUNGS)
def test_a_backup_dir_inside_the_root_is_accepted_from_every_rung(
    rung, backup_root, tmp_path, monkeypatch
):
    inside = backup_root / "backups"
    args = arrange_backup_dir(rung, str(inside), tmp_path, monkeypatch)

    config = load_config(args)

    assert config.backup_dir == inside
    assert config.backup_root == backup_root
    assert config.sources["backup_root"] == Source(
        ENVIRONMENT, "MAILCTL_BACKUP_ROOT"
    )


# ----------------------------------------------------------------------------
def test_dot_dot_cannot_climb_out_of_the_root(backup_root, tmp_path):
    escape = f"{backup_root}/../shm"

    with pytest.raises(MailctlError) as caught:
        load_config(argparse.Namespace(backup_dir=escape))

    assert caught.value.fields["where"] == str((tmp_path / "shm").resolve())


# ----------------------------------------------------------------------------
def test_a_link_inside_the_root_cannot_lead_out_of_it(backup_root, tmp_path):
    (tmp_path / "shm").mkdir()
    (backup_root / "link").symlink_to(tmp_path / "shm")

    with pytest.raises(MailctlError, match="outside"):
        load_config(argparse.Namespace(backup_dir=str(backup_root / "link")))


# ----------------------------------------------------------------------------
def test_the_default_backup_dir_is_inside_a_root_at_the_config_dir(
    monkeypatch,
):
    monkeypatch.setenv("MAILCTL_BACKUP_ROOT", str(config_path().parent))

    config = load_config(argparse.Namespace())

    assert config.backup_dir == config_path().parent / "backups"


# ----------------------------------------------------------------------------
def test_with_no_root_a_backup_dir_may_be_anywhere(tmp_path):
    config = load_config(argparse.Namespace(backup_dir=str(tmp_path / "x")))

    assert config.backup_root is None
    assert "backup_root" not in config.sources


# ----------------------------------------------------------------------------
def test_only_the_environment_sets_the_root(backup_root, tmp_path):
    """A rung that could set the root could lift it, so none is read.

    The env file and config.toml both name a root that would admit the
    backup directory; the environment's root still refuses it.
    """
    outside = tmp_path / "shm"
    env_file = write_env_file(
        tmp_path / ".env",
        f"MAILCTL_BACKUP_ROOT={tmp_path}\nMAILCTL_BACKUP_DIR={outside}\n",
    )
    write_config_file(f'backup_root = "{tmp_path}"\n')

    with pytest.raises(MailctlError) as caught:
        load_config(
            argparse.Namespace(
                backup_root=str(tmp_path), env_file=str(env_file)
            )
        )

    assert caught.value.fields["root"] == str(backup_root.resolve())


# ----------------------------------------------------------------------------
def test_an_env_file_root_alone_sets_no_root(tmp_path):
    env_file = write_env_file(
        tmp_path / ".env", f"MAILCTL_BACKUP_ROOT={tmp_path / 'root'}\n"
    )

    config = load_config(argparse.Namespace(env_file=str(env_file)))

    assert config.backup_root is None


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("setting", "advice"),
    [
        pytest.param("backup_dir", "Leave --backup-dir", id="backup-dir"),
        pytest.param("output", "Point --output inside", id="output"),
    ],
)
def test_the_cli_says_which_setting_to_change(setting, advice, tmp_path):
    root = tmp_path / "root"
    config = Config(backup_root=root)

    with pytest.raises(MailctlError) as caught:
        check_backup_location(config, tmp_path / "shm", setting)

    text = error_text(caught.value)

    assert text.startswith(f"backups would be written to {tmp_path / 'shm'}")
    assert advice in text
    assert str(root) in text
