"""``mailctl-tui config test`` (#608): the check printed to the terminal,
its exit status, the password asked for there, and no interface opened.

In-process against the stub, with the terminal's part replaced; once
against the real API, so the document worded is the one it sends; and
once as a real process on a pseudo-terminal, where what the terminal
shows is all of it.
"""

import asyncio
import gc
import json
import os
import pty
import select
import shlex
import signal
import sys

import pytest
from conftest import API_CHILD, STUB, digest
from mailctl_tui import app, configtest
from mailctl_tui.client import ApiClient, ApiError
from mailctl_tui.render import error_code
from textual.drivers.headless_driver import HeadlessDriver
from whole_file import write_whole

SECRET = "stub-Pa55-608"
PROMPT = b"Password for stub:"
STUB_API = shlex.join([sys.executable, str(STUB)])
CHILD_API = shlex.join([sys.executable, str(API_CHILD)])

DEFAULT = {"kind": "default", "name": None, "path": None}
FROM_FILE = {"kind": "config file", "name": "user", "path": "/c/config.toml"}

DOCUMENT = {
    "version": 2,
    "test": {
        "provider": "stub",
        "sources": [FROM_FILE, {**DEFAULT, "kind": "environment"}],
        "settings": [
            {"name": "provider", "value": "stub", "source": DEFAULT},
            {
                "name": "user",
                "value": "me@example.com",
                "source": FROM_FILE,
            },
            {
                "name": "source_folder",
                "value": "IN\x1b[2JBOX",
                "source": {"kind": "flag", "name": "--folder", "path": None},
            },
        ],
        "password": {"state": "from a command", "source": FROM_FILE},
        "connection": [
            {
                "label": "Mail",
                "value": "mail.example.com:993",
                "sources": {
                    "host": {"kind": "derived", "name": "host", "path": None},
                    "port": DEFAULT,
                },
            }
        ],
        "mail": {
            "delimiter": ".",
            "folders": 12,
            "unsubscribed": ["Junk", "spam"],
            "facts": [{"label": "UIDPLUS", "value": "yes"}],
        },
        "rules": {"connected": True},
    },
}

PRINTED = """\
Settings, read from: config file /c/config.toml, environment
  Provider:  stub  (default)
  User:      me@example.com  (config file /c/config.toml)
  Folder:    IN\\x1b[2JBOX  (flag --folder)
  Password:  from a command  (config file /c/config.toml)
  Mail:      mail.example.com:993  (host: same as host, port: default)

Mail server: connected
  Folders:           12 (10 subscribed)
  Folder separator:  .
  Not subscribed:    Junk, spam
  UIDPLUS:           yes

Filter server: connected
"""


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def no_interface(monkeypatch):
    """No test here may open the interface."""

    def opened(*_args, **_kwargs):
        raise AssertionError("the interface was opened")

    monkeypatch.setattr(app, "MailctlApp", opened)


# ----------------------------------------------------------------------------
@pytest.fixture
def check(scene, monkeypatch):
    """Run ``mailctl-tui config test`` against the stub playing a scene."""
    monkeypatch.setenv("STUB_SCENE", str(scene.path))

    def run(*words: str, **changes) -> int:
        scene.write(**{"config_test": DOCUMENT, **changes})

        return app.main(["--api", STUB_API, *(words or ("config", "test"))])

    return run


# ----------------------------------------------------------------------------
def typed(monkeypatch, answer) -> list[str]:
    """Stand in for the terminal: getpass gives ``answer``, or raises it.
    The prompts it was given are returned."""
    prompts = []

    def getpass(prompt: str) -> str:
        prompts.append(prompt)

        if isinstance(answer, str):
            return answer

        raise answer

    monkeypatch.setattr(configtest, "_terminal", lambda: True)
    monkeypatch.setattr(configtest, "getpass", getpass)

    return prompts


# ############################################################################
# What it prints and how it exits
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_check_is_printed_and_exits_0(check, scene, capsys):
    assert check() == 0

    out, err = capsys.readouterr()

    assert out == PRINTED
    assert err == ""
    assert scene.seen()["methods"] == ["initialize", "config.test", "shutdown"]


# ----------------------------------------------------------------------------
def test_a_provider_without_subscriptions_shows_the_folders_alone(
    check, capsys
):
    test = DOCUMENT["test"]
    mail = {**test["mail"], "unsubscribed": None}

    assert check(config_test={"test": {**test, "mail": mail}}) == 0

    out = capsys.readouterr().out

    assert "Folders:           12\n" in out
    assert "ubscribed" not in out


# ----------------------------------------------------------------------------
def test_a_filter_server_that_cannot_connect_is_an_error(check, capsys):
    status = check(
        refuse="config.test",
        refusal_message="cannot connect to filters.example.com:4190",
        refusal_code="connection_failed",
    )

    assert status == 1

    out, err = capsys.readouterr()

    assert out == ""
    assert err == "mailctl-tui: cannot connect to filters.example.com:4190\n"


# ----------------------------------------------------------------------------
def test_a_command_line_the_api_rejects_exits_2(check, capsys):
    status = check(
        "config",
        "test",
        "extra",
        refuse="initialize",
        refusal_message="unrecognized arguments: 1 word",
        refusal_code="invalid_arguments",
    )

    assert status == 2
    assert "unrecognized arguments: 1 word" in capsys.readouterr().err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"setting": "imap_port", "option": "--imap-port"}, 2),
        ({"setting": "imap_port"}, 1),
    ],
)
def test_a_bad_option_value_exits_2_and_a_bad_setting_1(
    check, capsys, fields, status
):
    """The API codes both ``setting_invalid``; the ``option`` field is what
    tells them apart, as ``mailctl config test``'s exit status does."""
    said = "argument --imap-port: invalid int value"

    assert (
        check(
            refuse="initialize",
            refusal_message=said,
            refusal_code="setting_invalid",
            refusal_fields=fields,
        )
        == status
    )
    assert capsys.readouterr() == ("", f"mailctl-tui: {said}\n")


# ----------------------------------------------------------------------------
def test_an_api_that_ends_is_reported(check, capsys):
    assert check(die_on="config.test", die_said="it broke") == 1

    out, err = capsys.readouterr()

    assert out == ""
    assert "the API ended (exit 3): it broke" in err


# ----------------------------------------------------------------------------
def test_an_api_that_cannot_start_is_reported(capsys):
    assert app.main(["--api", "/no/such/api", "config", "test"]) == 1
    assert "could not start '/no/such/api'" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_a_server_alert_is_kept_off_the_result(check, capsys):
    alert = {"kind": "alert", "channel": "mail", "text": "down at 5"}

    assert check(alerts=[{"alert": alert}], alerts_on="config.test") == 0

    out, err = capsys.readouterr()

    assert out == PRINTED
    assert err == "mailctl-tui: Alert from the mail server: down at 5\n"


# ############################################################################
# The password
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_password_is_asked_for_and_never_printed(
    check, scene, monkeypatch, capsys
):
    prompts = typed(monkeypatch, SECRET)

    status = check(password_sha256=digest(SECRET), password_on=["config.test"])

    assert status == 0
    assert prompts == ["Password for stub: "]
    assert scene.seen()["password"] == "matched"

    out, err = capsys.readouterr()

    assert out == PRINTED
    assert SECRET not in out + err


# ----------------------------------------------------------------------------
def test_a_wrong_password_is_refused_and_never_printed(
    check, monkeypatch, capsys
):
    typed(monkeypatch, SECRET)

    assert check(password_sha256="0", password_on=["config.test"]) == 1

    out, err = capsys.readouterr()

    assert out == ""
    assert err == "mailctl-tui: the server refused the login\n"


# ----------------------------------------------------------------------------
def test_with_no_terminal_nothing_is_asked(check, scene, monkeypatch, capsys):
    prompts = typed(monkeypatch, SECRET)
    monkeypatch.setattr(configtest, "_terminal", lambda: False)

    assert check(password_sha256="0", password_on=["config.test"]) == 1
    assert prompts == []
    assert scene.seen()["password"] == "declined"
    assert "no terminal to ask" in capsys.readouterr().err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answer", "status", "said"),
    [
        (EOFError(), 1, "mailctl-tui: no password given\n"),
        (KeyboardInterrupt(), 130, "\nInterrupted.\n"),
    ],
)
def test_leaving_the_password_prompt(
    check, monkeypatch, capsys, answer, status, said
):
    typed(monkeypatch, answer)

    assert check(password_sha256="0", password_on=["config.test"]) == status
    assert capsys.readouterr().err == said


# ----------------------------------------------------------------------------
def on_a_terminal(
    command: list[str], env: dict[str, str], prompt: bytes, keys: bytes
) -> tuple[int, str]:
    """Run ``command`` on a pseudo-terminal, type ``keys`` once ``prompt``
    shows, and return its exit status and all the terminal showed. One
    that says nothing for 20 seconds is killed, so a hang fails."""
    pid, terminal = pty.fork()

    if pid == 0:
        os.execve(command[0], command, env)

    shown = b""
    waiting = True

    while True:
        if not select.select([terminal], [], [], 20)[0]:
            os.kill(pid, signal.SIGKILL)

            break

        # A read fails once the process has ended and its side is closed.
        try:
            read = os.read(terminal, 4096)

        except OSError:
            break

        if not read:
            break

        shown += read

        if waiting and prompt in shown:
            waiting = False
            os.write(terminal, keys)

    os.close(terminal)

    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), shown.decode()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("prompt", "keys", "status", "said"),
    [
        (PROMPT, f"{SECRET}\n".encode(), 0, "Filter server: connected"),
        (PROMPT, b"\x03", 130, "Interrupted."),
        (b"checking the mail server", b"\x03", 130, "Interrupted."),
    ],
    ids=["typed", "ctrl-c-at-the-prompt", "ctrl-c-while-waiting"],
)
def test_on_a_real_terminal(scene, prompt, keys, status, said):
    """The real getpass: nothing typed is echoed, Ctrl+C ends it there and
    while a server is not answering, and the terminal is never switched
    to the interface's screen."""
    scene.write(
        config_test=DOCUMENT,
        password_sha256=digest(SECRET),
        password_on=["config.test"],
        hold=None if prompt == PROMPT else "config.test",
    )

    ended, shown = on_a_terminal(
        [
            *(sys.executable, "-m", "mailctl_tui", "--api", STUB_API),
            *("config", "test"),
        ],
        {**os.environ, "STUB_SCENE": str(scene.path)},
        prompt,
        keys,
    )

    assert ended == status, shown
    assert said in shown
    assert SECRET not in shown
    assert "\x1b[?1049h" not in shown
    assert "Traceback" not in shown


# ----------------------------------------------------------------------------
def test_a_password_that_is_not_utf8_ends_the_check_unshown(scene):
    """#663: the real getpass raises with the bytes typed in the error. Red
    if asyncio prints it, or if the API is left waiting for an answer."""
    scene.write(
        config_test=DOCUMENT,
        password_sha256=digest(SECRET),
        password_on=["config.test"],
    )

    ended, shown = on_a_terminal(
        [
            *(sys.executable, "-m", "mailctl_tui", "--api", STUB_API),
            *("config", "test"),
        ],
        {**os.environ, "STUB_SCENE": str(scene.path), "PYTHONUTF8": "1"},
        PROMPT,
        f"{SECRET}".encode() + b"\xff\n",
    )

    assert ended == 1, shown
    assert "the password given is not valid UTF-8" in shown

    for fragment in (SECRET, "xff", "in position", "Traceback", "never"):
        assert fragment not in shown


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "error",
    [
        UnicodeDecodeError("utf-8", SECRET.encode() + b"\xff", 13, 14, "bad"),
        ValueError(SECRET),
    ],
    ids=["decoding", "any-other"],
)
async def test_a_handler_that_fails_is_answered_without_its_error(
    scene, capsys, caplog, error
):
    """#663: every request from the API is answered, whatever its handler
    raised, and the error is in neither the answer nor asyncio's report."""
    scene.write(
        config_test=DOCUMENT, password_sha256="0", password_on=["config.test"]
    )
    sent = []

    class Recorded(ApiClient):
        async def _send(self, message: dict) -> None:
            sent.append(message)
            await super()._send(message)

    async def failing(_method: str, _params: dict) -> dict:
        raise error

    client = Recorded(
        shlex.split(STUB_API),
        on_notification=lambda _method, _params: None,
        on_request=failing,
        env={**os.environ, "STUB_SCENE": str(scene.path)},
    )
    await client.start()

    try:
        async with asyncio.timeout(10):
            await client.request("initialize")

            with pytest.raises(ApiError) as caught:
                await client.request("config.test")

    finally:
        await client.close()

    gc.collect()
    await asyncio.sleep(0)

    out, err = capsys.readouterr()
    replies = [message for message in sent if "error" in message]

    assert error_code(caught.value) == "password_declined"
    assert [reply["error"]["message"] for reply in replies] == [
        f"unexpected {type(error).__name__}"
    ]

    for shown in (out, err, caplog.text, json.dumps(sent)):
        assert SECRET not in shown
        assert "xff" not in shown


# ############################################################################
# Against the real API
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def real_state(tmp_path, monkeypatch):
    """The real API over doubles, with none of the developer's settings."""
    for key in list(os.environ):
        if key.startswith("MAILCTL_"):
            monkeypatch.delenv(key)

    state = tmp_path / "state.json"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("MAILCTL_TEST_STATE", str(state))
    monkeypatch.setenv("MAILCTL_BACKUP_DIR", str(tmp_path / "backups"))
    typed(monkeypatch, SECRET)

    def write(**changes) -> None:
        write_whole(
            state,
            {
                "password_sha256": digest(SECRET),
                "scripts": {},
                "active": "",
                "messages": {},
                **changes,
            },
        )

    return write


ACCOUNT = ["--host", "mail.example.com", "--user", "user@example.com"]


# ----------------------------------------------------------------------------
def test_the_real_document_is_worded(real_state, capsys):
    """The connection options stand on either side of the words."""
    real_state()

    status = app.main(
        ["--api", CHILD_API, *ACCOUNT[:2], "config", "test", *ACCOUNT[2:]]
    )
    out, err = capsys.readouterr()

    assert status == 0, err
    assert "user@example.com  (flag --user)" in out
    assert "Mail server: connected" in out
    assert "Filter server: connected" in out
    assert SECRET not in out + err


# ----------------------------------------------------------------------------
def test_the_real_api_unreachable(real_state, capsys):
    """The settings all the same, and which server did not answer (#608).
    Break: ask without ``partial`` and this goes red."""
    real_state(unreachable=True)

    assert app.main(["--api", CHILD_API, *ACCOUNT, "config", "test"]) == 1

    out, err = capsys.readouterr()

    assert "  User:      user@example.com" in out
    assert "Mail server: not connected\n" in out
    assert "Filter server: not connected\n" in out
    assert "mail.example.com" in err


# ----------------------------------------------------------------------------
def test_a_failure_prints_the_settings_and_each_server(check, scene, capsys):
    """#608's gap. Break: print the document only where it holds no error,
    or exit 0 for one that does, and this goes red."""
    test = DOCUMENT["test"]
    failed = {
        "address": {"host": "mail.example.com", "port": 993},
        "connected": False,
        "tried": True,
        "error": {"message": "timed out", "code": "connection_failed"},
    }

    assert check(config_test={"test": {**test, "mail": failed}}) == 1

    out, err = capsys.readouterr()

    assert out == PRINTED.split("Mail server:")[0] + (
        "Mail server: not connected\n\nFilter server: connected\n"
    )
    assert err == "mailctl-tui: timed out\n"
    assert scene.params("config.test") == [{"partial": True}]


# ----------------------------------------------------------------------------
def test_a_refused_login_is_called_one(check, capsys):
    """As the popup calls it. Break: say only that it is not connected and
    this goes red."""
    test = DOCUMENT["test"]
    refused = {
        "connected": False,
        "tried": True,
        "error": {"message": "no", "code": "auth_failed"},
    }

    assert (
        check(
            config_test={"test": {**test, "mail": refused, "rules": refused}}
        )
        == 1
    )

    out, _err = capsys.readouterr()

    assert "Mail server: login refused\n" in out
    assert "Filter server: login refused\n" in out


# ----------------------------------------------------------------------------
def test_a_password_problem_is_said_once_and_no_server_is_tried(check, capsys):
    test = DOCUMENT["test"]
    error = {"message": "no such file", "code": "password_file_missing"}
    untried = {"connected": False, "tried": False, "error": None}
    password = {**test["password"], "error": error}

    assert (
        check(
            config_test={
                "test": {
                    **test,
                    "password": password,
                    "mail": untried,
                    "rules": untried,
                }
            }
        )
        == 1
    )

    out, err = capsys.readouterr()

    assert "Mail server: not tried\n" in out
    assert "Filter server: not tried\n" in out
    assert err == "mailctl-tui: no such file\n"


# ----------------------------------------------------------------------------
def test_an_answer_without_its_document_is_said(check, capsys):
    """Break: read ``test`` unasked, and it ends in a traceback."""
    assert check(config_test={"version": 2}) == 1

    out, err = capsys.readouterr()

    assert out == ""
    assert err == (
        "mailctl-tui: mailctl answered, but the TUI can't read its answer: "
        "the two may be of different versions\n"
    )


# ----------------------------------------------------------------------------
def test_a_mailctl_without_partial_is_asked_without_it(check, scene, capsys):
    """Break: send ``partial`` alone and this goes red."""
    assert check(no_partial=True) == 0
    assert capsys.readouterr().out == PRINTED
    assert scene.params("config.test") == [{"partial": True}, {}]


# ----------------------------------------------------------------------------
def test_the_real_api_rejects_a_word_after_it(real_state, capsys):
    real_state()

    assert app.main(["--api", CHILD_API, "config", "test", "extra"]) == 2
    assert "extra" not in capsys.readouterr().err


# ############################################################################
# Only these two words
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "words", [[], ["config"], ["test", "config"], ["server", "test"]]
)
def test_any_other_words_open_the_interface(monkeypatch, words):
    started = []

    class Opened:
        driver_class = HeadlessDriver
        dropped = None
        died = False
        return_code = 0
        last_words = ""

        def __init__(self, command):
            started.append(command)

        def run(self):
            pass

    monkeypatch.setattr(app, "MailctlApp", Opened)

    assert app.main(["--api", "some-api", *words]) == 0
    assert started == [["some-api", *words]]


# ----------------------------------------------------------------------------
def test_the_help_names_it(capsys):
    with pytest.raises(SystemExit):
        app.main(["--help"])

    assert "mailctl-tui config test" in capsys.readouterr().out
