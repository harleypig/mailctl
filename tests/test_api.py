"""The API, driven across a process boundary by a plain line-reading client.

Each test starts ``tests/api_child.py`` -- the real API, with the two
protocol clients replaced by doubles that keep their state in a file -- and
talks to it as a client in any language would: write one JSON line to its
stdin, read JSON lines off its stdout. Nothing here imports the server, so
what is tested is what crosses the boundary.

The password is held to the bar it is held to everywhere: the sentinel a
test gives through ``credentials.prompt`` must appear in no line on stdout
and nowhere on stderr.
"""

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from api_support import TIMEOUT, Client
from cli_support import command_parsers
from shared.whole_file import write_whole
from utilities_support import DEFAULT_UIDVALIDITY

from mailctl import cli, engine, json_output
from mailctl.api import server
from mailctl.components.imap.client import WITHHELD
from mailctl.config import Config
from mailctl.utilities import about, reports

CHILD = Path(__file__).with_name("api_child.py")

USER = "user@example.com"
PASSWORD = "api-test-account-password"
SENTINEL = "sentinel-Pa55word-7c1e9f"

ROUNDCUBE = """require ["fileinto","imap4flags"];
# rule:[keep-boss]
if header :contains "from" "boss@example.com"
{
\tfileinto "INBOX.Boss";
\tstop;
}
"""

GITHUB_MAIL = (
    "From: GitHub <noreply@github.com>\r\n"
    "To: user@example.com\r\n"
    "Subject: Build passed\r\n"
    "Date: Mon, 01 Sep 2025 10:00:00 +0000\r\n"
    "\r\n"
    "All green.\r\n"
)

BOSS_MAIL = (
    "From: The Boss <boss@example.com>\r\n"
    "To: user@example.com\r\n"
    "Subject: Quarterly numbers\r\n"
    "Date: Tue, 02 Sep 2025 10:00:00 +0000\r\n"
    "\r\n"
    "See attached.\r\n"
)

# Two filters, so one can be moved, and two the optimizer merges: the same
# test on the same header with the same actions, one after the other.
TWO_FILTERS = (
    ROUNDCUBE
    + """# rule:[github]
if header :contains "from" "noreply@github.com"
{
\tfileinto "INBOX.Lists";
\tstop;
}
"""
)

# TWO_FILTERS with github disabled, as ``filter disable`` writes it.
GITHUB_DISABLED = TWO_FILTERS.replace(
    'if header :contains "from" "noreply@github.com"',
    'if false # header :contains "from" "noreply@github.com"',
)

MERGEABLE = (
    ROUNDCUBE
    + """# rule:[keep-ceo]
if header :contains "from" "ceo@example.com"
{
\tfileinto "INBOX.Boss";
\tstop;
}
"""
)

GITHUB_FILTER = {
    "version": 1,
    "criteria": {
        "match": "all",
        "compare": "contains",
        "terms": [{"header": "From", "value": "noreply@github.com"}],
    },
}


# ############################################################################
# The client
# ############################################################################


class ChildClient(Client):
    """A client of ``api_child.py``, which also reads and writes the
    doubles' state file."""

    # ------------------------------------------------------------------------
    def __init__(self, path: Path, argv: list[str], env: dict[str, str]):
        self.state = path / "state.json"

        super().__init__([sys.executable, str(CHILD), *argv], env, path)

    # ------------------------------------------------------------------------
    def read_state(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------------
    def write_state(self, state: dict) -> None:
        write_whole(self.state, state)


# ----------------------------------------------------------------------------
@pytest.fixture
def start(tmp_path):
    """Start the API process over a fresh account; each test gets its own.

    ``password`` is the one the account takes, and the one configured
    through a password file unless ``configured`` is false, which leaves a
    prompt the only way to it, or names another password for the file.
    """
    started: list[ChildClient] = []

    def launch(
        *argv: str,
        password: str = PASSWORD,
        configured: bool | str = True,
        scripts: dict | None = None,
        active: str | None = "managesieve",
        **state,
    ) -> ChildClient:
        write_whole(
            tmp_path / "state.json",
            {
                "password_sha256": hashlib.sha256(
                    password.encode()
                ).hexdigest(),
                "scripts": {"managesieve": ROUNDCUBE}
                if scripts is None
                else scripts,
                "active": active,
                "messages": {"1": GITHUB_MAIL, "2": BOSS_MAIL},
                **state,
            },
        )

        env = {
            **os.environ,
            "MAILCTL_TEST_STATE": str(tmp_path / "state.json"),
            "MAILCTL_HOST": "mail.example.com",
            "MAILCTL_USER": USER,
            "MAILCTL_BACKUP_DIR": str(tmp_path / "backups"),
        }

        if configured:
            secret = tmp_path / "password"
            secret.write_text(
                configured if isinstance(configured, str) else password,
                encoding="utf-8",
            )
            secret.chmod(0o600)
            env["MAILCTL_PASSWORD_FILE"] = str(secret)

        client = ChildClient(tmp_path, list(argv), env)
        started.append(client)

        return client

    yield launch

    for client in started:
        if client.process.poll() is None:
            client.process.kill()
            client.process.wait(timeout=TIMEOUT)


# ----------------------------------------------------------------------------
def initialized(start, *argv: str, log: bool = False, **state) -> ChildClient:
    client = start(*argv, **state)
    response = client.request("initialize", {"log": log} if log else None)

    assert "result" in response, response

    return client


# ----------------------------------------------------------------------------
def refusal(response: dict) -> dict:
    """The error document of a refused request; fails on any other."""
    error = response["error"]

    assert error["code"] == 1, error
    assert error["data"]["version"] == json_output.JSON_VERSION

    return error["data"]["error"]


# ----------------------------------------------------------------------------
def events(response: dict) -> list[dict]:
    return [
        note["params"]["document"]["event"]
        for note in response["notes"]
        if note["method"] == "event"
    ]


# ----------------------------------------------------------------------------
def add_plan(client: ChildClient, **extra) -> dict:
    return client.request(
        "filter.add.plan",
        {
            "filter": GITHUB_FILTER,
            "actions": {"move_to": "INBOX.Lists"},
            "name": "github",
            **extra,
        },
    )


# ############################################################################
# Lifecycle
# ############################################################################


# ----------------------------------------------------------------------------
def test_initialize_reports_the_versions_and_the_offer_and_connects_nothing(
    start,
):
    """Red if initialize logs in: a bad setting must be reported before
    any connection, as the CLI's lazy open has it."""
    client = start()
    result = client.request("initialize")["result"]

    assert result["protocol"] == server.PROTOCOL_VERSION
    assert result["json_version"] == json_output.JSON_VERSION
    assert result["provider"] == "mxroute"
    assert result["capabilities"] == json_output.capabilities(
        engine.capabilities_for(Config())
    )
    assert result["old_name"] == {"settings": [], "config_dir": None}
    assert client.read_state().get("logins", 0) == 0
    assert client.request("shutdown")["result"] is None
    assert client.close()[0] == 0


# ----------------------------------------------------------------------------
def test_initialize_names_the_account_and_no_credential(start, tmp_path):
    """``account`` is the user, the host, and the addresses to send from,
    and nothing else, beside every field there was before it. Red if it is
    missing, carries the password, from a file or an env file, or anything
    else, or an existing field went."""
    env_file = tmp_path / "account.env"
    env_file.write_text(f"MAILCTL_PASSWORD={SENTINEL}\n", encoding="utf-8")
    env_file.chmod(0o600)
    client = start("--env-file", str(env_file), configured=False)
    result = client.request("initialize")["result"]

    account = dict(result["account"])
    sending = account.pop("sending")

    assert account == {"user": USER, "host": "mail.example.com"}
    assert set(sending) == {"addresses", "error"}
    assert set(result) == {
        "protocol",
        "json_version",
        "mailctl",
        "provider",
        "capabilities",
        "old_name",
        "account",
    }
    assert SENTINEL not in json.dumps(result)
    assert PASSWORD not in json.dumps(result)
    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
def test_initialize_says_which_filters_usually_stop_later_ones(start):
    """An addition to ``capabilities``, so a client can start a new
    filter's "later filters" choice on what the server usually does
    (#510). Red if it is missing or keyed other than by what a filter
    does with the message."""
    client = start()
    capabilities = client.request("initialize")["result"]["capabilities"]

    assert capabilities["usual_stop"] == {
        "copy": True,
        "delete": True,
        "leave": False,
        "move": True,
    }
    assert client.request("shutdown")["result"] is None
    assert client.close()[0] == 0


# ----------------------------------------------------------------------------
def assert_sentinel_absent(client: ChildClient) -> None:
    """The sentinel is on no line of stdout and nowhere on stderr."""
    code, stderr = client.close()

    assert code == 0
    assert client.lines
    assert all(SENTINEL.encode() not in line for line in client.lines)
    assert SENTINEL.encode() not in stderr


# ----------------------------------------------------------------------------
def test_initialize_names_an_old_setting_in_the_env_file_never_its_value(
    start, tmp_path
):
    """Red if initialize does not report an old name the env file sets, or
    if the old password's value reaches any output (#307)."""
    env_file = tmp_path / "mailctl.env"
    env_file.write_text(f"MXROUTE_PASSWORD={SENTINEL}\n", encoding="utf-8")
    env_file.chmod(0o600)

    client = start("--debug", "--env-file", str(env_file))
    result = client.request("initialize")["result"]

    assert result["old_name"] == {
        "settings": [
            {
                "old": "MXROUTE_PASSWORD",
                "new": "MAILCTL_PASSWORD",
                "where": "env file",
                "path": str(env_file),
            }
        ],
        "config_dir": None,
    }

    # The old name is not read: the password still comes from the
    # configured file, and logs in.
    assert "result" in client.request("filter.list")

    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
def test_initialize_names_an_old_setting_in_the_environment(
    start, monkeypatch
):
    monkeypatch.setenv("MXROUTE_PASSWORD", SENTINEL)

    client = start("--debug")
    result = client.request("initialize")["result"]

    assert result["old_name"]["settings"] == [
        {
            "old": "MXROUTE_PASSWORD",
            "new": "MAILCTL_PASSWORD",
            "where": "environment",
            "path": None,
        }
    ]

    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
def test_initialize_names_an_old_config_dir_with_no_new_one(start, tmp_path):
    """Red if initialize does not report the old directory, or if anything
    in it reaches any output (#307)."""
    home = Path(os.environ["XDG_CONFIG_HOME"])
    old = home / "mxfilter"
    old.mkdir(parents=True)
    (old / "config.toml").write_text(
        f'password_cmd = "echo {SENTINEL}"\n', encoding="utf-8"
    )

    client = start("--debug")
    result = client.request("initialize")["result"]

    assert result["old_name"] == {
        "settings": [],
        "config_dir": {
            "old": str(old),
            "new": str(home / "mailctl"),
            "operation": "config migrate",
        },
    }
    assert "result" in client.request("filter.list")

    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
def test_initialize_refuses_a_bad_setting_and_a_second_initialize(start):
    bad = start("--provider", "nosuch")

    refused = refusal(bad.request("initialize"))

    assert refused["code"] == "unknown_provider"
    assert "nosuch" not in refused["message"]

    good = initialized(start)

    assert refusal(good.request("initialize"))["code"] == (
        "already_initialized"
    )


# ----------------------------------------------------------------------------
def test_a_setting_refused_reaches_the_client_with_a_code(
    start, tmp_path, monkeypatch
):
    """Red if a refusal of the configuration reaches the client uncoded
    (#352): a client branches on ``code``, never on the message."""
    exposed = tmp_path / "exposed-password"
    exposed.write_text("not the account's\n", encoding="utf-8")
    exposed.chmod(0o644)

    unknown = refusal(start("--provider", "nosuch").request("initialize"))

    # The API's own --imap-port takes a number, so a bad port can only
    # reach it from the environment, as one from a config file would.
    monkeypatch.setenv("MAILCTL_IMAP_PORT", "many")
    port = refusal(start().request("initialize"))
    monkeypatch.delenv("MAILCTL_IMAP_PORT")
    mode = refusal(
        initialized(start, "--password-file", str(exposed)).request(
            "filter.list"
        )
    )

    assert unknown["code"] == "unknown_provider"
    assert port["code"] == "setting_invalid"
    assert port["fields"] == {"setting": "imap_port"}
    assert mode["code"] == "password_file_mode"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "code", "fields"),
    [
        (
            ["--imap-port", "many"],
            "setting_invalid",
            {"setting": "imap_port", "option": "--imap-port"},
        ),
        (
            ["--sieve-tls", "Sentinel-7f3a"],
            "setting_invalid",
            {"setting": "sieve_tls", "option": "--sieve-tls"},
        ),
        (["--pasword", "Sentinel-7f3a"], "invalid_arguments", {}),
        (["--fol", "INBOX"], "invalid_arguments", {}),
    ],
)
def test_a_bad_argument_answers_initialize_rather_than_ending_the_input(
    start, argv, code, fields
):
    """#352: a process that exits on a bad argument reaches its client as
    the end of its output. It answers initialize with a code instead,
    quoting no value given, and takes no option by a prefix."""
    client = start(*argv)
    refused = refusal(client.request("initialize"))
    client.request("shutdown")
    status, _stderr = client.close()

    assert refused["code"] == code
    assert refused["fields"] == fields
    assert "Sentinel-7f3a" not in json.dumps(refused)
    assert status == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["--pasword", "Sentinel-7f3a"],
        ["--pasword=Sentinel-7f3a"],
        ["--password", "Sentinel-7f3a"],
        ["--Sentinel-7f3a"],
        ["--debug", "--Sentinel-7f3a=x"],
        ["--pasword", "--Sentinel-7f3a"],
        ["--password", "--Sentinel-7f3a"],
        ["--", "--Sentinel-7f3a"],
        ["-pSentinel-7f3a"],
        ["--debug=Sentinel-7f3a"],
        ["--imap-port", "Sentinel-7f3a"],
        ["--sieve-tls", "Sentinel-7f3a"],
    ],
)
def test_a_bad_argument_is_said_on_stderr_quoting_no_value(start, argv):
    """#364: the refusal printed on stderr at startup is worded as the one
    initialize answers with, so a password given to an option the API does
    not take is in neither answer nor anywhere on stderr. Red if the
    startup prints argparse's own message."""
    client = start(*argv)
    refused = refusal(client.request("initialize"))
    client.request("shutdown")
    status, raw = client.close()
    stderr = raw.decode()

    assert status == 0
    assert f"mailctl-api: error: {refused['message']}" in stderr
    assert "Sentinel-7f3a" not in stderr
    assert "Sentinel-7f3a" not in json.dumps(refused)


# ----------------------------------------------------------------------------
def test_a_connection_failure_reaches_the_client_with_a_code(start):
    """Red if a server that cannot be reached is refused uncoded (#352):
    the code names the condition, the same on either half, and the
    provider's advice rides in ``fields``."""
    client = initialized(start)
    state = client.read_state()
    state["unreachable"] = True
    client.write_state(state)

    rules = refusal(client.request("filter.list"))
    mail = refusal(client.request("mail.search", {"filter": GITHUB_FILTER}))

    state["unreachable"] = "tls"
    client.write_state(state)
    rules_tls = refusal(client.request("filter.list"))
    mail_tls = refusal(
        client.request("mail.search", {"filter": GITHUB_FILTER})
    )

    assert rules["code"] == mail["code"] == "connection_failed"
    assert "cannot reach" in rules["message"]
    assert "cannot reach" in mail["message"]
    assert rules["fields"]["advice"] == "try_setting"
    assert mail["fields"]["advice"] == "check_settings"
    assert rules["fields"]["login_sent"] is False
    assert mail["fields"]["login_sent"] is False
    assert rules_tls["code"] == mail_tls["code"] == "tls_failed"
    assert "TLS failure" in rules_tls["message"]
    assert "TLS failure" in mail_tls["message"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["mail.view", "mail.search"])
@pytest.mark.parametrize(
    ("after", "code", "login_sent"),
    [
        (["refuses", "unreachable"], "auth_failed", None),
        (["silent", "unreachable"], "connection_failed", True),
        (["refuses", "refuses"], "auth_failed", None),
        (["unreachable", "refuses"], "connection_failed", False),
    ],
    ids=lambda value: "-".join(value) if isinstance(value, list) else None,
)
def test_a_failed_reconnection_is_the_error_and_the_last_connection(
    start, method, after, code, login_sent
):
    """#599: the connection drops as a message whose UID is pinned is read,
    and the next one fails. Red if the UID is then checked on one more
    connection: its failure hides a refused login, a refused password is
    sent again, and one typed at the prompt is kept."""
    client = initialized(start, password=SENTINEL, configured=False)
    client.answer = {"result": {"password": SENTINEL}}
    pin = {"uid": 1, "uidvalidity": DEFAULT_UIDVALIDITY}
    params = pin if method == "mail.view" else {"like": pin}

    client.write_state(
        {**client.read_state(), "mail_connections": ["drops", *after]}
    )
    error = refusal(client.request(method, params))
    state = client.read_state()

    assert error["code"] == code
    assert error["fields"].get("login_sent") is login_sent
    assert state["mail_connections"] == after[1:]
    assert state["logins"] == (1 if after[0] == "unreachable" else 2)

    client.write_state({**state, "mail_connections": []})

    assert "result" in client.request(method, params)
    assert client.prompted == (2 if code == "auth_failed" else 1)

    client.request("shutdown")
    nowhere(client, client.close()[1], SENTINEL)


# ----------------------------------------------------------------------------
def test_a_method_before_initialize_is_refused(start):
    client = start()

    assert refusal(client.request("filter.list"))["code"] == "not_initialized"


# ----------------------------------------------------------------------------
def test_version_answers_whatever_state_the_session_is_in(start):
    """#612: before ``initialize``, after it, and where it was refused,
    since a client says what it runs most usefully when setup failed. Red
    if it needs a session, or drifts from ``version --json``."""
    expected = json_output.about(about.describe())
    client = start()

    assert client.request("version")["result"] == expected

    client.request("initialize")

    assert client.request("version")["result"] == expected
    assert client.request("version", {"log": True})["error"]["code"] == -32602
    assert client.read_state().get("logins", 0) == 0

    refused = start("--provider", "nosuch")

    assert refusal(refused.request("initialize"))["code"] == "unknown_provider"
    assert refused.request("version")["result"] == expected


# ----------------------------------------------------------------------------
def test_shutdown_ends_the_process_and_so_does_the_end_of_input(start):
    client = initialized(start)
    client.request("filter.list")
    client.request("shutdown")

    assert client.process.wait(timeout=TIMEOUT) == 0

    other = initialized(start)

    assert other.close()[0] == 0


# ----------------------------------------------------------------------------
def test_what_is_not_a_request_is_answered_as_the_specification_says(start):
    client = start()

    client.send_line(b"not json\n")
    assert client.receive()["error"]["code"] == -32700

    client.send_line(b"[]\n")
    assert client.receive()["error"]["code"] == -32600

    client.send({"jsonrpc": "2.0", "id": 9, "method": "no.such"})
    assert client.receive() == {
        "jsonrpc": "2.0",
        "id": 9,
        "error": {"code": -32601, "message": "no method 'no.such'"},
    }

    # A notification is never answered, even for a method that is not
    # there; the next response is to the request after it.
    client.send({"jsonrpc": "2.0", "method": "no.such"})
    assert client.request("shutdown")["result"] is None


# ############################################################################
# Reading
# ############################################################################


# ----------------------------------------------------------------------------
def test_filter_list_returns_the_filter_list_document(start):
    client = initialized(start)
    result = client.request("filter.list")["result"]

    assert result["version"] == json_output.JSON_VERSION
    assert result["filterset"] == "managesieve"
    assert [item["name"] for item in result["filters"]] == ["keep-boss"]


# ----------------------------------------------------------------------------
def test_filter_list_says_what_each_filter_does_in_neutral_steps(start):
    """Red if ``steps`` is missing, or words what the filter does in the
    host's language, or if ``actions`` is no longer the host's (#259); or
    if the step that files the mail does not name its folder (#504)."""
    client = initialized(start)
    (listed,) = client.request("filter.list")["result"]["filters"]

    assert listed["actions"] == ["fileinto", "stop"]
    assert listed["steps"] == [
        {"kind": "file", "argument": "INBOX.Boss", "creates": False},
        {"kind": "stop", "argument": None, "creates": False},
    ]


# ----------------------------------------------------------------------------
def test_filter_list_refuses_a_filter_set_with_no_active_one(start):
    client = initialized(start, active=None, scripts={})
    error = refusal(client.request("filter.list"))

    assert error["code"] == "no_active_script"
    assert error["fields"] == {"operation": "filterset list"}


# ----------------------------------------------------------------------------
def test_mail_search_finds_what_a_filter_document_selects(start):
    client = initialized(start)
    result = client.request("mail.search", {"filter": GITHUB_FILTER})["result"]

    assert result["folder"] == "INBOX"
    assert [item["uid"] for item in result["messages"]] == [1]
    assert result["messages"][0]["from"] == "GitHub <noreply@github.com>"


# ----------------------------------------------------------------------------
def test_mail_search_lists_every_match_for_a_null_limit_and_20_for_none(start):
    """Red if an explicit null ``limit`` is read as an absent one (#303)."""
    many = {str(uid): GITHUB_MAIL for uid in range(1, 26)}
    client = initialized(start, messages=many)

    every = client.request("mail.search", {"limit": None})["result"]
    default = client.request("mail.search", {})["result"]

    assert len(every["messages"]) == 25
    assert len(default["messages"]) == 20


# ----------------------------------------------------------------------------
def test_mail_search_refuses_what_the_utility_refuses_and_a_wrong_type(start):
    client = initialized(start)

    assert (
        "at least 1"
        in refusal(client.request("mail.search", {"limit": 0}))["message"]
    )

    wrong = client.request("mail.search", {"limit": "many"})["error"]

    assert wrong == {
        "code": -32602,
        "message": "'limit' must be a whole number",
    }

    bad_filter = refusal(
        client.request("mail.search", {"filter": {"version": 99}})
    )

    assert bad_filter["message"].startswith("filter:")


# ----------------------------------------------------------------------------
def criteria_document(match: str, compare: str, **given) -> dict:
    return {
        "version": 1,
        "criteria": {"match": match, "compare": compare, **given},
    }


FROM_BOSS = [{"header": "From", "value": "boss@example.com"}]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("document", "actions"),
    [
        pytest.param(
            criteria_document("any", "contains", terms=FROM_BOSS),
            {"move_to": "INBOX.Boss", "stop": True},
            id="move",
        ),
        pytest.param(
            criteria_document("any", "contains", terms=FROM_BOSS),
            {"move_to": "INBOX.Boss", "keep": True, "stop": False},
            id="copy",
        ),
        pytest.param(
            criteria_document("all", "is", terms=FROM_BOSS),
            {"discard": True, "stop": True},
            id="delete",
        ),
        pytest.param(
            criteria_document(
                "all",
                "matches",
                terms=[
                    *FROM_BOSS,
                    {"header": "Subject", "value": 'Q* "draft"'},
                ],
            ),
            {"flags": ["\\Seen", "$Work"], "stop": False},
            id="flags",
        ),
        pytest.param(
            criteria_document("any", "contains", body=["invoice"]),
            {"keep": True, "stop": False},
            id="keep-body",
        ),
        pytest.param(
            criteria_document("any", "contains", terms=FROM_BOSS),
            {"flags": ["\\Flagged"], "move_to": "INBOX.Boss", "stop": True},
            id="flag-and-move",
        ),
    ],
)
def test_a_filters_document_writes_it_again_unchanged(
    start, document, actions
):
    """Each kind of action, saved, listed, and planned again with
    ``replace`` from its own ``document``: the plan changes nothing, and
    the document is what was saved. Red if a document drops or alters a
    criterion or an action, or is not one ``filter.add.plan`` takes."""
    client = initialized(
        start,
        scripts={"managesieve": ""},
        sieve_caps="fileinto imap4flags mailbox body",
    )
    saved = client.request(
        "filter.add.plan",
        {"filter": document, "actions": actions, "name": "it"},
    )["result"]
    client.request("filter.add.execute", {"plan_id": saved["plan_id"]})

    (listed,) = client.request("filter.list")["result"]["filters"]

    assert listed["document_error"] is None
    assert listed["document"]["filter"] == document
    assert listed["document"]["actions"] == actions

    again = client.request(
        "filter.add.plan",
        {**listed["document"], "name": "it", "replace": True},
    )["result"]["document"]["plan"]

    assert again["changes"] is False, again


# ----------------------------------------------------------------------------
def test_a_filter_mailctl_cannot_write_has_no_document_and_says_why(start):
    """A test or an action mailctl does not write, and a filter switched
    off, each carry no document and a ``filter_not_modelled`` refusal
    naming the reason; a Roundcube filter it can write has one, and so
    does one that files with ``:create``. Red if a partial document is
    given."""
    script = (
        ROUNDCUBE.replace('"imap4flags"]', '"imap4flags","copy","mailbox"]')
        + """# rule:[reordered]
if header :contains "from" "late@example.com"
{
\tfileinto "INBOX.Boss";
\taddflag "\\\\Seen";
}
# rule:[made]
if header :contains "from" "new@example.com"
{
\tfileinto :create "INBOX.New";
}
# rule:[big]
if size :over 100K
{
\tfileinto "INBOX.Big";
}
# rule:[copied]
if header :contains "from" "x@example.com"
{
\tfileinto :copy "INBOX.Boss";
}
"""
    )
    client = initialized(start, scripts={"managesieve": script})
    listed = {
        item["name"]: item
        for item in client.request("filter.list")["result"]["filters"]
    }

    assert listed["keep-boss"]["document"] == {
        "filter": criteria_document("any", "contains", terms=FROM_BOSS),
        "actions": {"move_to": "INBOX.Boss", "stop": True},
    }

    # The document has no key for :create; a replace keeps it.
    assert listed["made"]["document"]["actions"] == {
        "move_to": "INBOX.New",
        "stop": False,
    }

    for name in ("big", "copied", "reordered"):
        assert listed[name]["document"] is None
        assert listed[name]["document_error"]["code"] == (
            "filter_not_modelled"
        )

    assert "size" in listed["big"]["document_error"]["message"]
    assert "differently" in listed["reordered"]["document_error"]["message"]


# ----------------------------------------------------------------------------
def test_an_edit_keeps_a_filter_creating_its_folder(start):
    """What a client's edit form sends: the listed document with a term
    changed, planned with ``replace`` and nothing said of creating the
    folder (#679). Unchanged, its diff is empty; changed, it still says
    ``:create``. Red if the edit drops it."""
    script = (
        'require ["fileinto","mailbox"];\n# rule:[made]\n'
        'if anyof (header :contains "From" "boss@example.com")\n'
        '{\n\tfileinto :create "INBOX.New";\n\tstop;\n}\n'
    )
    client = initialized(start, scripts={"managesieve": script})
    (listed,) = client.request("filter.list")["result"]["filters"]
    params = {**listed["document"], "name": "made", "replace": True}

    same = client.request("filter.add.plan", params)["result"]["document"]

    assert same["plan"]["diff"]["text"] == "", same

    params["filter"]["criteria"]["terms"][0]["value"] = "other@example.com"
    edited = client.request("filter.add.plan", params)["result"]
    client.request("filter.add.execute", {"plan_id": edited["plan_id"]})
    plan = edited["document"]["plan"]

    assert plan["folder"]["status"] == "created-on-delivery"
    assert plan["missing_extensions"] == []

    (saved,) = client.request("filter.list")["result"]["filters"]

    assert 'fileinto :create "INBOX.New";' in saved["source"]
    assert "other@example.com" in saved["source"]


# ----------------------------------------------------------------------------
def test_each_listed_filter_carries_its_own_text_in_the_filter_set(start):
    """``source`` is the filter's block as the server holds it, for a
    filter with a document and for one without, so a person can read
    the second anyway; ``require`` is in neither. Red if a filter has
    no ``source``, or its text is rendered rather than stored."""
    script = ROUNDCUBE + (
        '# rule:[big]\nif size :over 100K\n{\n\tfileinto "INBOX.Big";\n}\n'
    )
    client = initialized(start, scripts={"managesieve": script})
    listed = {
        item["name"]: item
        for item in client.request("filter.list")["result"]["filters"]
    }

    assert listed["keep-boss"]["document"] is not None
    assert listed["keep-boss"]["source"] == (
        ROUNDCUBE.split("\n", 1)[1].rstrip("\n")
    )
    assert listed["big"]["document"] is None
    assert listed["big"]["source"] == (
        '# rule:[big]\nif size :over 100K\n{\n\tfileinto "INBOX.Big";\n}'
    )


# ----------------------------------------------------------------------------
def test_an_empty_filter_set_lists_no_filters(start):
    client = initialized(start, scripts={"managesieve": ""})

    assert client.request("filter.list")["result"]["filters"] == []


# ----------------------------------------------------------------------------
def test_mail_search_like_finds_mail_like_a_message(start):
    """Red if ``like`` is not taken, or derives nothing from the message."""
    client = initialized(start)
    result = client.request("mail.search", {"like": {"uid": 1}})["result"]

    assert [item["uid"] for item in result["messages"]] == [1]


# ----------------------------------------------------------------------------
def test_mail_search_like_merges_with_a_filter_as_the_cli_does(start):
    """A header the filter gives replaces what was derived for it, and
    its ``match`` governs: red if ``like`` overrides the filter, or the
    two are not merged at all."""
    client = initialized(start)
    merged = client.request(
        "mail.search", {"like": {"uid": 2}, "filter": GITHUB_FILTER}
    )["result"]
    built = client.request(
        "mail.search",
        {"like": {"uid": 2}, "filter": GITHUB_FILTER, "build_filter": True},
    )["result"]

    assert [item["uid"] for item in merged["messages"]] == [1]
    assert built == GITHUB_FILTER


# ----------------------------------------------------------------------------
def test_mail_search_builds_the_filter_add_takes_and_saves_nothing(start):
    """Red if ``build_filter`` lists messages instead, returns anything
    but the filter document, or writes."""
    client = initialized(start)
    built = client.request(
        "mail.search", {"like": {"uid": 2}, "build_filter": True}
    )["result"]

    assert built == {
        "version": 1,
        "criteria": {
            "match": "any",
            "compare": "contains",
            "terms": [{"header": "From", "value": "boss@example.com"}],
        },
    }
    assert [
        item["name"]
        for item in client.request("filter.list")["result"]["filters"]
    ] == ["keep-boss"]

    plan = client.request(
        "filter.add.plan",
        {"filter": built, "actions": {"move_to": "INBOX.Boss"}},
    )["result"]

    assert plan["document"]["plan"]["criteria"] == built["criteria"]


# ----------------------------------------------------------------------------
def test_mail_search_like_derives_from_the_headers_derive_names(start):
    """``derive`` takes what ``--derive`` takes, and ``auto`` is its
    default: red if it is ignored, or a header it names is not used."""
    client = initialized(start)

    def built(like: dict) -> dict:
        return client.request(
            "mail.search", {"like": like, "build_filter": True}
        )["result"]["criteria"]

    assert built({"uid": 2}) == built({"uid": 2, "derive": "auto"})
    assert built({"uid": 2, "derive": "to,subject"})["terms"] == [
        {"header": "To", "value": "user@example.com"},
        {"header": "Subject", "value": "Quarterly numbers"},
    ]
    assert refusal(
        client.request(
            "mail.search",
            {"like": {"uid": 2, "derive": "list-id"}, "build_filter": True},
        )
    )["code"] == ("no_criteria")
    assert (
        client.request("mail.search", {"like": {"uid": 2, "derive": 1}})[
            "error"
        ]["code"]
        == -32602
    )


# ----------------------------------------------------------------------------
def test_mail_search_like_derive_builds_what_the_cli_builds(start):
    """The same message and ``derive`` make the same filter on both
    interfaces: the API's against the CLI's own ``mail search --like 9
    --derive subject --build-filter --json``, as its snapshot records it.
    Red if either derives differently."""
    snapshot = Path(__file__).parent / "snapshots/cli"
    record = (snapshot / "search-like-hostile-json.txt").read_text()
    cli_document = json.loads(
        record.split("--- stdout\n", 1)[1].split("\n--- stderr", 1)[0]
    )
    hostile = (
        "From: m@example.com\r\n"
        "Subject: =?utf-8?q?Inv=1B]0;pwn=07oice?=\r\n"
        "\r\n"
        "b\r\n"
    )
    client = initialized(start, messages={"9": hostile})
    api_document = client.request(
        "mail.search",
        {"like": {"uid": 9, "derive": "subject"}, "build_filter": True},
    )["result"]

    assert "--derive subject --build-filter --json" in record
    assert api_document == cli_document


# ----------------------------------------------------------------------------
def test_mail_search_like_refuses_a_uid_from_a_renumbered_folder(start):
    client = initialized(start, uidvalidity={"INBOX": 7})
    stale = {"like": {"uid": 2, "uidvalidity": 6}}

    assert refusal(client.request("mail.search", stale))["code"] == (
        "uidvalidity_changed"
    )
    assert refusal(
        client.request("mail.search", {**stale, "build_filter": True})
    )["code"] == ("uidvalidity_changed")


# ----------------------------------------------------------------------------
def test_mail_search_like_and_build_filter_refuse_what_the_cli_refuses(start):
    """A UID below 1, a UID the folder lacks, no criteria to build from,
    and the combinations ``mail search`` refuses: ``raw`` with ``like``
    or ``build_filter``, and ``sort`` with ``build_filter``."""
    client = initialized(start)

    def error(params: dict) -> dict:
        return client.request("mail.search", params)["error"]

    assert refusal(client.request("mail.search", {"like": {"uid": 0}}))[
        "code"
    ] == ("uid_below_one")
    assert error({"like": {}})["code"] == -32602
    assert error({"like": {"uid": 1, "folder": "x"}})["code"] == -32602
    assert (
        "uid 9"
        in refusal(client.request("mail.search", {"like": {"uid": 9}}))[
            "message"
        ]
    )
    assert refusal(client.request("mail.search", {"build_filter": True}))[
        "code"
    ] == ("no_criteria")
    assert error({"raw": "ALL", "like": {"uid": 1}})["code"] == -32602
    assert error({"raw": "ALL", "build_filter": True})["code"] == -32602
    assert (
        error({"sort": {"key": "size"}, "build_filter": True})["code"]
        == -32602
    )


# ----------------------------------------------------------------------------
def test_mail_view_raw_returns_the_source_byte_for_byte_as_text(start):
    """The source whole, as text, with a byte that is not UTF-8 shown as
    its escape; cut at ``max_bytes``, with ``truncated``, the whole
    ``size``, and what was ``omitted``. The view without ``raw`` is as it
    was. Red if a byte is dropped or replaced, the cut is not said, or
    ``max_bytes`` is taken without ``raw`` or below 1."""
    client = initialized(start)

    whole = client.request("mail.view", {"uid": 2, "raw": True})["result"]

    assert whole == {
        "version": json_output.JSON_VERSION,
        "source": {
            "uid": 2,
            "folder": "INBOX",
            "uidvalidity": whole["source"]["uidvalidity"],
            "size": len(BOSS_MAIL),
            "truncated": False,
            "omitted": 0,
            "text": BOSS_MAIL,
        },
    }

    cut = client.request(
        "mail.view", {"uid": 2, "raw": True, "max_bytes": 10}
    )["result"]["source"]

    assert cut["text"] == BOSS_MAIL[:10]
    assert cut["truncated"] is True
    assert cut["size"] == len(BOSS_MAIL)
    assert cut["omitted"] == len(BOSS_MAIL) - 10

    plain = client.request("mail.view", {"uid": 2})["result"]

    assert set(plain) == {"version", "message"}
    assert "source" not in plain["message"]

    def error(params: dict) -> int:
        return client.request("mail.view", params)["error"]["code"]

    assert error({"uid": 2, "max_bytes": 10}) == -32602
    assert error({"uid": 2, "raw": True, "max_bytes": 0}) == -32602


# ----------------------------------------------------------------------------
def test_mail_view_raw_escapes_a_byte_that_is_not_utf8():
    """Shown, not dropped: the API and ``mail view --raw`` on a terminal
    take the one decoding, ``source_text``."""
    from mailctl.utilities import messages

    assert messages.source_text(b"caf\xe9 \xff ok") == "caf\\xe9 \\xff ok"


# ----------------------------------------------------------------------------
def test_mail_search_lists_each_messages_opening_line(start):
    """Plain text and HTML each give their first line of text, and a
    message with none an empty one; the fields there were are as they
    were. Red if ``preview`` is missing, wrong, or reads past a blank
    first line."""
    html = (
        "From: Shop <shop@example.com>\r\n"
        "Subject: Sale\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        "\r\n"
        "<html><head><style>p {}</style></head>"
        "<body><p>Half   price</p><p>today</p></body></html>\r\n"
    )
    empty = "From: a@example.com\r\nSubject: Nothing\r\n\r\n"
    client = initialized(
        start, messages={"1": GITHUB_MAIL, "2": html, "3": empty}
    )
    listed = client.request("mail.search")["result"]["messages"]

    assert {item["uid"]: item["preview"] for item in listed} == {
        1: "All green.",
        2: "Half price",
        3: "",
    }
    assert set(listed[0]) == {
        "uid",
        "received",
        "size",
        "flags",
        "has_attachments",
        "from",
        "subject",
        "folder",
        "preview",
    }


# ----------------------------------------------------------------------------
def fetches_text(client: ChildClient) -> list[bool]:
    """Whether each FETCH so far asked for any of a message's text."""
    return [
        any("[TEXT]" in part or "[]" in part for part in parts)
        for parts in client.read_state()["imap_fetches"]
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"limit": None},
        {"filter": GITHUB_FILTER, "limit": None},
        {"like": {"uid": 1}},
        {"sort": {"key": "size"}},
    ],
    ids=["plain", "no-limit", "filter", "like", "sort"],
)
def test_mail_search_without_previews_reads_no_text(start, extra):
    """No FETCH asks for text, and the listing is otherwise the one with
    previews, field for field. Red if ``previews`` false is ignored; the
    default is sent second, so the check is seen to catch a text FETCH."""
    client = initialized(start)

    bare = client.request("mail.search", {**extra, "previews": False})
    bare_fetches = fetches_text(client)

    assert bare_fetches
    assert not any(bare_fetches)

    full = client.request("mail.search", extra)["result"]

    assert any(fetches_text(client))
    assert all(item["preview"] for item in full["messages"])
    assert bare["result"] == {
        **full,
        "messages": [{**item, "preview": ""} for item in full["messages"]],
    }


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("given", [{"previews": True}, {"previews": None}])
def test_mail_search_previews_true_or_null_is_the_default(start, given):
    client = initialized(start)

    assert (
        client.request("mail.search", given)["result"]
        == client.request("mail.search")["result"]
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("wrong", ["false", 0, 1, [], {}])
def test_mail_search_refuses_previews_that_is_not_a_boolean(start, wrong):
    """Refused before the mail server is reached."""
    client = initialized(start)
    error = client.request("mail.search", {"previews": wrong})["error"]

    assert error == {
        "code": -32602,
        "message": "'previews' must be true or false",
    }
    assert "imap_opened" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_search_more_means_unexamined_not_that_more_match(start):
    """The server's search returns both messages and only the newest
    matches the filter: ``more`` is true at a limit of 1, though nothing
    else matches, and the search with no limit gives the exact count."""
    client = initialized(start, messages={"1": BOSS_MAIL, "2": GITHUB_MAIL})
    search = {"filter": GITHUB_FILTER, "previews": False}

    first = client.request("mail.search", {**search, "limit": 1})["result"]
    every = client.request("mail.search", {**search, "limit": None})["result"]

    assert [item["uid"] for item in first["messages"]] == [2]
    assert first["more"] is True
    assert [item["uid"] for item in every["messages"]] == [2]
    assert every["more"] is False


# ----------------------------------------------------------------------------
def test_mail_view_returns_one_message(start):
    client = initialized(start)
    message = client.request("mail.view", {"uid": 2})["result"]["message"]

    assert message["uid"] == 2
    assert "See attached." in message["body"]
    assert {"name": "Subject", "value": "Quarterly numbers"} in message[
        "headers"
    ]


# ----------------------------------------------------------------------------
def test_mail_view_refuses_a_uid_from_a_renumbered_folder(start):
    client = initialized(start, uidvalidity={"INBOX": 7})
    error = refusal(client.request("mail.view", {"uid": 2, "uidvalidity": 6}))

    assert error["code"] == "uidvalidity_changed"


# ############################################################################
# Plan, decide, execute
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_plan_is_the_dry_run_document_and_writes_nothing(start):
    client = initialized(start)
    result = add_plan(client)["result"]
    plan = result["document"]["plan"]

    assert set(result) == {"plan_id", "document"}
    assert plan["command"] == "filter add"
    assert plan["filter"] == "github"
    assert plan["changes"] is True
    assert "github" in plan["diff"]["text"]
    assert client.read_state()["scripts"]["managesieve"] == ROUNDCUBE
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_plan_refuses_an_action_the_provider_will_not_emit(start):
    """The provider's own refusal, with its pointer, as the CLI's
    ``--redirect`` meets."""
    client = initialized(start)
    error = refusal(
        add_plan(client, actions={"redirect": "someone@example.com"})
    )

    assert "redirect" in error["message"]


# ----------------------------------------------------------------------------
def test_a_plan_refuses_criteria_a_delivered_message_cannot_meet(start):
    unread = {**GITHUB_FILTER, "criteria": {**GITHUB_FILTER["criteria"]}}
    unread["criteria"]["unread"] = True
    client = initialized(start)

    assert refusal(add_plan(client, filter=unread))["message"]


# ----------------------------------------------------------------------------
def test_a_plan_runs_once_and_its_events_come_before_its_answer(start):
    """The backup is announced before the upload, and both before the
    response; a second execute of the same id is refused, and stores
    nothing."""
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]
    response = client.request("filter.add.execute", {"plan_id": plan_id})
    result = response["result"]["result"]

    assert [event["kind"] for event in events(response)] == [
        "filterset_backed_up",
        "filterset_uploaded",
    ]
    assert result["filter"] == "github"
    assert result["filterset"] == "managesieve"
    assert result["backup"] == events(response)[0]["path"]
    assert Path(result["backup"]).read_text(encoding="utf-8") == ROUNDCUBE
    assert all(
        note["params"]["request"] == response["id"]
        for note in response["notes"]
    )

    state = client.read_state()

    assert "# rule:[github]" in state["scripts"]["managesieve"]
    assert state["stored"] == ["managesieve"]

    again = client.request("filter.add.execute", {"plan_id": plan_id})

    assert refusal(again)["code"] == "plan_unknown"
    assert client.read_state()["stored"] == ["managesieve"]


# ----------------------------------------------------------------------------
def test_a_discarded_plan_cannot_be_executed(start):
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]

    assert client.request("plan.discard", {"plan_id": plan_id})["result"] is (
        None
    )

    executed = client.request("filter.add.execute", {"plan_id": plan_id})
    discarded = client.request("plan.discard", {"plan_id": plan_id})

    assert refusal(executed)["code"] == "plan_unknown"
    assert refusal(discarded)["code"] == "plan_unknown"
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_plan_left_waiting_past_the_limit_is_dropped_and_refused(start):
    """A client abandoning plans without discarding them must not grow the
    table without bound (#346 - bound the plan table). Red if no plan is
    dropped, or if the newest are dropped instead of the oldest."""
    client = initialized(start)
    plan_ids = [
        add_plan(client)["result"]["plan_id"]
        for _ in range(server.PLANS_KEPT + 1)
    ]

    oldest = client.request("filter.add.execute", {"plan_id": plan_ids[0]})

    assert refusal(oldest)["code"] == "plan_unknown"
    assert "stored" not in client.read_state()

    kept = client.request("filter.add.execute", {"plan_id": plan_ids[1]})

    assert kept["result"]["result"]["filter"] == "github"
    assert client.read_state()["stored"] == ["managesieve"]


# ----------------------------------------------------------------------------
def test_a_filter_set_changed_after_the_plan_is_refused_at_execute(start):
    """Red if execute uploads the plan's merge over the other client's
    edit: ADR 0002's failure, across the decide step."""
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]

    state = client.read_state()
    edited = ROUNDCUBE + "# rule:[made-elsewhere]\nkeep;\n"
    state["scripts"]["managesieve"] = edited
    client.write_state(state)

    error = refusal(client.request("filter.add.execute", {"plan_id": plan_id}))

    assert error["code"] == "filterset_changed"
    assert error["fields"] == {
        "operation": "filterset show",
        "arguments": ["managesieve"],
    }
    assert client.read_state()["scripts"]["managesieve"] == edited

    # Failed is gone too.
    retry = client.request("filter.add.execute", {"plan_id": plan_id})

    assert refusal(retry)["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
def test_a_plan_id_is_the_only_thing_execute_takes(start):
    """The client cannot alter what runs by sending the plan back. Red if
    the refused request uses the plan up."""
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]
    response = client.request(
        "filter.add.execute", {"plan_id": plan_id, "name": "other"}
    )

    assert response["error"]["code"] == -32602
    assert "name" in response["error"]["message"]

    # Refused as a request, so the plan is not used up by it.
    assert "result" in client.request(
        "filter.add.execute", {"plan_id": plan_id}
    )


# ############################################################################
# The rest of the filter group
# ############################################################################

# Each command that changes the filter set: its method's name, what its
# plan is given, the filter set it starts from, the command its plan
# document names, the filter its result names, and a line only the
# stored result holds.
SCRIPT_WRITES = {
    "remove": (
        "filter.remove",
        {"name": "github"},
        TWO_FILTERS,
        "filter remove",
        "github",
        None,
    ),
    "move": (
        "filter.move",
        {"name": "github", "placement": {"where": "first"}},
        TWO_FILTERS,
        "filter move",
        "github",
        "github",
    ),
    "rename": (
        "filter.rename",
        {"name": "github", "new_name": "gh"},
        TWO_FILTERS,
        "filter rename",
        "gh",
        "# rule:[gh]",
    ),
    "extend": (
        "filter.extend",
        {"name": "github", "like": {"uid": 2}},
        TWO_FILTERS,
        "filter extend",
        "github",
        '"noreply@github.com", header :contains "From" "boss@example.com"',
    ),
    "disable": (
        "filter.disable",
        {"name": "github"},
        TWO_FILTERS,
        "filter disable",
        "github",
        'if false # header :contains "from" "noreply@github.com"',
    ),
    "enable": (
        "filter.enable",
        {"name": "github"},
        GITHUB_DISABLED,
        "filter enable",
        "github",
        'if header :contains "from" "noreply@github.com"',
    ),
    "optimize": (
        "filter.optimize",
        {},
        MERGEABLE,
        "filter optimize",
        None,
        '["boss@example.com", "ceo@example.com"]',
    ),
}


# ----------------------------------------------------------------------------
def script_plan(client: ChildClient, case: str, **extra) -> dict:
    method, params, *_rest = SCRIPT_WRITES[case]

    return client.request(f"{method}.plan", {**params, **extra})


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", sorted(SCRIPT_WRITES))
def test_a_filter_set_write_plans_then_stores_once_with_a_backup(start, case):
    """Red if a plan writes, if execute stores anything but the plan's
    result, if its events do not come first, backup before upload, or if
    the id can be used twice."""
    method, _params, scripts, command, name, only_after = SCRIPT_WRITES[case]
    client = initialized(start, scripts={"managesieve": scripts})
    result = script_plan(client, case)["result"]
    plan = result["document"]["plan"]

    assert plan["command"] == command
    assert plan["changes"] is True
    assert plan["filterset"] == "managesieve"
    assert "stored" not in client.read_state()

    response = client.request(
        f"{method}.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]
    stored = client.read_state()["scripts"]["managesieve"]

    assert [event["kind"] for event in events(response)] == [
        "filterset_backed_up",
        "filterset_uploaded",
    ]
    assert done["command"] == command
    assert done["filter"] == name
    assert Path(done["backup"]).read_text(encoding="utf-8") == scripts
    assert client.read_state()["stored"] == ["managesieve"]

    if case == "remove":
        assert "# rule:[github]" not in stored
        assert "# rule:[keep-boss]" in stored

    elif case == "move":
        assert stored.index("rule:[github]") < stored.index("rule:[keep-boss]")

    else:
        assert only_after in stored

    again = client.request(f"{method}.execute", {"plan_id": result["plan_id"]})

    assert refusal(again)["code"] == "plan_unknown"
    assert client.read_state()["stored"] == ["managesieve"]


# ----------------------------------------------------------------------------
def test_a_disabled_filter_is_enabled_again(start):
    """Red if ``filter.enable`` switches the filter the wrong way, or
    names another command."""
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})

    for method in ("filter.disable", "filter.enable"):
        result = client.request(f"{method}.plan", {"name": "github"})["result"]

        assert result["document"]["plan"]["enable"] is (
            method.endswith("enable")
        )
        assert "result" in client.request(
            f"{method}.execute", {"plan_id": result["plan_id"]}
        )

    stored = client.read_state()["scripts"]["managesieve"]

    assert "if false" not in stored
    assert "# rule:[github]" in stored


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", sorted(SCRIPT_WRITES))
def test_a_filter_set_write_refuses_a_set_changed_since_the_plan(start, case):
    """Red if execute uploads over another client's edit (ADR 0002)."""
    method, _params, scripts, *_rest = SCRIPT_WRITES[case]
    client = initialized(start, scripts={"managesieve": scripts})
    plan_id = script_plan(client, case)["result"]["plan_id"]

    state = client.read_state()
    edited = scripts + "# rule:[made-elsewhere]\nkeep;\n"
    state["scripts"]["managesieve"] = edited
    client.write_state(state)

    error = refusal(client.request(f"{method}.execute", {"plan_id": plan_id}))

    assert error["code"] == "filterset_changed"
    assert client.read_state()["scripts"]["managesieve"] == edited
    assert "stored" not in client.read_state()

    retry = client.request(f"{method}.execute", {"plan_id": plan_id})

    assert refusal(retry)["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", ["add", *sorted(SCRIPT_WRITES)])
def test_a_filter_set_write_refuses_an_active_set_switched_since_the_plan(
    start, case
):
    """Red if execute uploads once another client has made another filter
    set active: the plan decided from the old one whether to activate its
    own, so the switch would be undone, unseen (#308)."""
    if case == "add":
        method, scripts = "filter.add", ROUNDCUBE

    else:
        method, _params, scripts, *_rest = SCRIPT_WRITES[case]

    client = initialized(start, scripts={"managesieve": scripts})
    plan = add_plan(client) if case == "add" else script_plan(client, case)
    plan_id = plan["result"]["plan_id"]

    state = client.read_state()
    state["scripts"]["elsewhere"] = "keep;\n"
    state["active"] = "elsewhere"
    client.write_state(state)

    error = refusal(client.request(f"{method}.execute", {"plan_id": plan_id}))
    after = client.read_state()

    assert error["code"] == "filterset_changed"
    assert error["fields"] == {"operation": "filterset list", "arguments": []}
    assert after["active"] == "elsewhere"
    assert after["scripts"]["managesieve"] == scripts
    assert "stored" not in after
    assert not (client.state.parent / "backups").exists()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", sorted(SCRIPT_WRITES))
def test_a_filter_set_write_runs_only_its_own_plan_by_its_id(start, case):
    """Red if execute takes anything the plan holds, if another command's
    execute runs this plan, or if a discarded plan still runs."""
    method, _params, scripts, *_rest = SCRIPT_WRITES[case]
    client = initialized(start, scripts={"managesieve": scripts})
    plan_id = script_plan(client, case)["result"]["plan_id"]

    sent_back = client.request(
        f"{method}.execute", {"plan_id": plan_id, "name": "other"}
    )
    other = "filter.add" if case != "remove" else "filter.move"
    elsewhere = client.request(f"{other}.execute", {"plan_id": plan_id})

    assert sent_back["error"]["code"] == -32602
    assert refusal(elsewhere)["code"] == "plan_unknown"

    # Neither used the plan up: it is still there to discard.
    assert client.request("plan.discard", {"plan_id": plan_id})["result"] is (
        None
    )

    discarded = client.request(f"{method}.execute", {"plan_id": plan_id})

    assert refusal(discarded)["code"] == "plan_unknown"
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "params", "scripts"),
    [
        (
            "filter.move",
            {"name": "github", "placement": {"where": "last"}},
            TWO_FILTERS,
        ),
        ("filter.enable", {"name": "github"}, TWO_FILTERS),
        (
            "filter.rename",
            {"name": "github", "new_name": "github"},
            TWO_FILTERS,
        ),
        (
            "filter.extend",
            {"name": "github", "like": {"uid": 1}},
            TWO_FILTERS,
        ),
        ("filter.optimize", {}, TWO_FILTERS),
    ],
)
def test_a_plan_that_changes_nothing_is_refused_at_execute(
    start, method, params, scripts
):
    """Red if a plan the CLI would stop after showing is carried out: a
    backup and an upload of the same bytes, and an activation nobody saw
    asked for."""
    client = initialized(start, scripts={"managesieve": scripts})
    result = client.request(f"{method}.plan", params)["result"]

    assert result["document"]["plan"]["changes"] is False
    assert result["document"]["plan"]["diff"] is None

    error = refusal(
        client.request(f"{method}.execute", {"plan_id": result["plan_id"]})
    )

    assert error["code"] == "nothing_to_change"
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_filter_add_that_changes_nothing_is_still_carried_out(start):
    """``filter add`` on the CLI uploads a filter replaced by itself, and
    the API does the same. Red if ``filter.add.execute`` starts refusing
    a plan that changes nothing without the CLI doing so too."""
    client = initialized(start)
    first = add_plan(client)["result"]["plan_id"]

    assert "result" in client.request("filter.add.execute", {"plan_id": first})

    stored = client.read_state()["scripts"]["managesieve"]
    result = add_plan(client, replace=True)["result"]

    assert result["document"]["plan"]["changes"] is False

    response = client.request(
        "filter.add.execute", {"plan_id": result["plan_id"]}
    )

    assert [event["kind"] for event in events(response)] == [
        "filterset_backed_up",
        "filterset_uploaded",
    ]
    assert client.read_state()["stored"] == ["managesieve", "managesieve"]
    assert client.read_state()["scripts"]["managesieve"] == stored


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("capability", "method", "params"),
    [
        (
            "ordering",
            "filter.move",
            {"name": "github", "placement": {"where": "first"}},
        ),
        ("ordering", "filter.optimize", {}),
        ("disable", "filter.disable", {"name": "github"}),
        ("disable", "filter.enable", {"name": "github"}),
        ("rename", "filter.rename", {"name": "github", "new_name": "gh"}),
    ],
)
def test_a_command_the_provider_does_not_declare_is_refused_unread(
    start, monkeypatch, capability, method, params
):
    """The CLI hides these and refuses them below the front-end; the API
    meets the same refusal, before anything connects. Red if the method
    skips the check, or the check reads the filter set first."""
    monkeypatch.setenv("MAILCTL_TEST_DECLINE", capability)
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})
    error = refusal(client.request(f"{method}.plan", params))

    assert (
        f"does not declare the {capability!r} capability" in error["message"]
    )
    assert client.read_state().get("logins", 0) == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "params", "words"),
    [
        ("filter.remove", {"name": "nosuch"}, "nosuch"),
        ("filter.disable", {"name": "nosuch"}, "nosuch"),
        (
            "filter.move",
            {"name": "github", "placement": {"where": "after", "filter": "x"}},
            "x",
        ),
        ("filter.rename", {"name": "nosuch", "new_name": "gh"}, "nosuch"),
        ("filter.extend", {"name": "nosuch", "like": {"uid": 1}}, "nosuch"),
        ("filter.extend", {"name": "github"}, "no criteria"),
        ("filter.rename", {"name": "github", "new_name": " "}, "empty"),
    ],
)
def test_a_filter_set_write_refuses_what_the_utility_refuses(
    start, method, params, words
):
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})

    assert (
        words in refusal(client.request(f"{method}.plan", params))["message"]
    )
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_rename_to_a_name_already_taken_is_refused_with_its_code(start):
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})
    response = client.request(
        "filter.rename.plan", {"name": "github", "new_name": "keep-boss"}
    )

    assert refusal(response)["code"] == "rule_name_taken"


# ----------------------------------------------------------------------------
def test_filter_set_write_parameters_are_refused_as_parameters(start):
    """Red if a missing name or a missing or unknown placement reaches
    the utilities instead."""
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})
    asks = [
        ("filter.remove.plan", {}),
        ("filter.move.plan", {"name": "github"}),
        ("filter.move.plan", {"name": "github", "placement": {"where": "up"}}),
        ("filter.rename.plan", {"name": "github"}),
        ("filter.extend.plan", {"like": {"uid": 1}}),
        ("filter.extend.plan", {"name": "github", "like": {}}),
        ("filter.extend.plan", {"name": "github", "terms": ["x"]}),
        (
            "filter.extend.plan",
            {"name": "github", "body": ["x"], "folder": "INBOX"},
        ),
        (
            "filter.extend.plan",
            {"name": "github", "body": ["x"], "compare": "is"},
        ),
        ("filter.disable.plan", {"name": "github", "yes": True}),
    ]

    for method, params in asks:
        assert client.request(method, params)["error"]["code"] == -32602, (
            method,
            params,
        )


# ----------------------------------------------------------------------------
def test_filter_extend_says_what_it_adds_and_gives_the_whole_filter(start):
    """``extended`` is what ``filter.list`` gives as ``document`` once the
    plan has run. Red if the two shapes or their contents part, or if a
    match given outright, or one already there, is reported wrongly."""
    client = initialized(
        start,
        scripts={"managesieve": TWO_FILTERS},
        sieve_caps="fileinto imap4flags mailbox body",
    )
    result = client.request(
        "filter.extend.plan",
        {
            "name": "github",
            "like": {"uid": 1},
            "folder": "INBOX",
            "terms": [{"header": "subject", "value": "Release"}],
            "body": ["changelog"],
        },
    )["result"]
    plan = result["document"]["plan"]

    assert plan["changes"] is True
    assert plan["added"] == [
        {"header": "Subject", "value": "Release"},
        {"header": None, "value": "changelog"},
    ]
    assert plan["present"] == [
        {"header": "From", "value": "noreply@github.com"}
    ]
    assert plan["effect"] == "widens"
    assert plan["match_changed"] is False

    client.request("filter.extend.execute", {"plan_id": result["plan_id"]})
    listed = client.request("filter.list")["result"]["filters"]

    assert listed[-1]["name"] == "github"
    assert listed[-1]["document"] == plan["extended"]


# ----------------------------------------------------------------------------
def test_filter_extend_reads_the_folder_and_writes_the_set_it_is_given(start):
    """INBOX holds another message under the same UID, and the active set
    another filter of the same name. Red if ``folder``, ``filterset``, or
    ``activate`` is dropped, or a stale ``uidvalidity`` is planned on."""
    client = initialized(
        start,
        scripts={"managesieve": TWO_FILTERS, "spare": TWO_FILTERS},
        mail={"INBOX": {"1": GITHUB_MAIL}, "INBOX.Lists": {"1": BOSS_MAIL}},
        uidvalidity={"INBOX.Lists": 7},
    )
    given = {"name": "github", "folder": "Lists", "filterset": "spare"}
    like = {"uid": 1, "uidvalidity": 7}

    stale = client.request(
        "filter.extend.plan", {**given, "like": {"uid": 1, "uidvalidity": 6}}
    )

    assert refusal(stale)["code"] == "uidvalidity_changed"

    def stored(**extra) -> dict:
        plan = client.request(
            "filter.extend.plan", {**given, "like": like, **extra}
        )["result"]

        assert plan["document"]["plan"]["added"] == [
            {"header": "From", "value": "boss@example.com"}
        ]

        client.request("filter.extend.execute", {"plan_id": plan["plan_id"]})

        return client.read_state()

    state = stored()

    assert state["scripts"]["managesieve"] == TWO_FILTERS
    assert (
        '"boss@example.com"' in state["scripts"]["spare"].split("github]")[1]
    )
    assert state["active"] == "managesieve"

    client.write_state({**state, "scripts": {"spare": TWO_FILTERS}})

    assert stored(activate=True)["active"] == "spare"


# ----------------------------------------------------------------------------
def test_filter_extend_reads_mail_only_for_a_message(start):
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})
    given = {"terms": [{"header": "From", "value": "a@b.c"}]}

    client.request("filter.extend.plan", {"name": "github", **given})

    assert client.read_state().get("imap_connects", 0) == 0


# ----------------------------------------------------------------------------
def test_filter_optimize_skips_the_kinds_it_is_told_to(start):
    client = initialized(start, scripts={"managesieve": MERGEABLE})
    every = client.request("filter.optimize.plan", {})["result"]["document"]
    skipped = client.request("filter.optimize.plan", {"skip": ["merge"]})

    assert len(every["plan"]["merges"]) == 1
    assert skipped["result"]["document"]["plan"]["considered"] == [
        "redundant",
        "reorder",
    ]
    assert skipped["result"]["document"]["plan"]["merges"] == []


# ----------------------------------------------------------------------------
def apply_plan(client: ChildClient, **extra) -> dict:
    return client.request(
        "filter.apply.plan",
        {
            "filter": GITHUB_FILTER,
            "actions": {"move_to": "INBOX.Lists"},
            **extra,
        },
    )


# ----------------------------------------------------------------------------
def test_filter_apply_plans_the_pass_then_moves_the_mail_once(start):
    """Red if the plan touches mail, if execute does anything but the
    plan's move, or if the id can be used twice."""
    client = initialized(start)
    result = apply_plan(client)["result"]
    plan = result["document"]["plan"]

    assert plan["command"] == "filter apply"
    assert plan["changes"] is True
    assert plan["over_limit"] is False
    assert [item["uid"] for item in plan["mail"]["messages"]] == [1]
    assert plan["mail"]["destination"] == "INBOX.Lists"
    assert "imap_writes" not in client.read_state()

    response = client.request(
        "filter.apply.execute", {"plan_id": result["plan_id"]}
    )

    assert response["result"]["result"] == {
        "command": "filter apply",
        "source": "INBOX",
        "destination": "INBOX.Lists",
        "flagged": 0,
        "moved": 1,
        "deleted": 0,
        "copied": 0,
    }
    assert client.read_state()["imap_writes"] == [["move", [1], "INBOX.Lists"]]

    again = client.request(
        "filter.apply.execute", {"plan_id": result["plan_id"]}
    )

    assert refusal(again)["code"] == "plan_unknown"
    assert len(client.read_state()["imap_writes"]) == 1


# ----------------------------------------------------------------------------
def test_filter_apply_creates_its_folder_at_execute_and_says_so_first(start):
    """Red if the plan creates the folder, or execute moves mail into a
    folder it has not made; or if the plan asks the rules half how a
    filter would create it, since this pass saves no filter (the CLI's
    ``apply-create-dry-json`` snapshot is the same plan)."""
    client = initialized(start)
    result = apply_plan(
        client, actions={"move_to": "INBOX.New"}, create_folder=True
    )["result"]

    # Created over IMAP, and only so: the server advertises the mailbox
    # extension, but no filter is saved to create it on delivery.
    assert result["document"]["plan"]["folder"]["status"] == "create"
    assert result["document"]["plan"]["folder"]["mailbox_disabled_by"] is None
    assert "imap_writes" not in client.read_state()
    assert "sieve_connects" not in client.read_state()

    response = client.request(
        "filter.apply.execute", {"plan_id": result["plan_id"]}
    )
    writes = [write[0] for write in client.read_state()["imap_writes"]]

    assert [event["kind"] for event in events(response)] == ["folder_created"]
    assert writes == ["create_folder", "subscribe_folder", "move"]


# ----------------------------------------------------------------------------
def test_filter_apply_refuses_a_missing_folder_it_was_not_asked_to_make(
    start,
):
    client = initialized(start)
    error = refusal(apply_plan(client, actions={"move_to": "INBOX.New"}))

    assert error["code"] == "folder_missing"
    assert error["fields"] == {"folder": "INBOX.New"}


# ----------------------------------------------------------------------------
def test_filter_apply_over_its_ceiling_is_planned_and_refused_whole(start):
    """Red if the execute processes a partial batch, or reads the
    ceiling from anywhere but the plan."""
    every = {
        **GITHUB_FILTER,
        "criteria": {
            **GITHUB_FILTER["criteria"],
            "terms": [{"header": "To", "value": "user@example.com"}],
        },
    }
    client = initialized(start)
    result = apply_plan(client, filter=every, max_messages=1)["result"]

    assert result["document"]["plan"]["over_limit"] is True
    assert result["document"]["plan"]["mail"]["count"] == 2

    error = refusal(
        client.request("filter.apply.execute", {"plan_id": result["plan_id"]})
    )

    assert error["code"] == "max_messages"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filter_apply_refuses_a_folder_renumbered_since_the_plan(start):
    """Red if the execute moves UIDs that now name other messages."""
    client = initialized(start)
    plan_id = apply_plan(client)["result"]["plan_id"]

    state = client.read_state()
    state["uidvalidity"] = {"INBOX": 999}
    client.write_state(state)

    # A server cannot renumber the folder this connection holds selected
    # (RFC 9051 section 2.3.1.1), so another is selected in between, as a
    # long-lived client's next read would.
    assert "result" in client.request("mail.search", {"folder": "INBOX.Lists"})

    error = refusal(
        client.request("filter.apply.execute", {"plan_id": plan_id})
    )

    assert error["code"] == "uidvalidity_changed"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filter_apply_that_changes_nothing_is_planned_and_not_carried_out(
    start,
):
    """Filing mail into the folder it is in searches nothing."""
    client = initialized(start)
    result = apply_plan(client, actions={"move_to": "INBOX"})["result"]

    assert result["document"]["plan"]["changes"] is False
    assert result["document"]["plan"]["mail"] is None

    error = refusal(
        client.request("filter.apply.execute", {"plan_id": result["plan_id"]})
    )

    assert error["code"] == "nothing_to_change"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filter_apply_refuses_what_the_cli_refuses(start):
    """``stop`` means nothing to delivered mail, so it is not taken; the
    rest are the CLI's own refusals."""
    client = initialized(start)

    nothing = apply_plan(client, actions={})
    redirect = apply_plan(client, actions={"redirect": "a@example.com"})
    stop = apply_plan(
        client, actions={"move_to": "INBOX.Lists", "stop": False}
    )
    ceiling = apply_plan(client, max_messages=-1)
    unsubscribed = apply_plan(client, subscribe=False)

    assert refusal(nothing)["code"] == "no_mail_action"
    assert "redirect" in refusal(redirect)["message"]
    assert stop["error"]["code"] == -32602
    assert ceiling["error"]["code"] == -32602
    assert refusal(unsubscribed)["code"] == "subscribe_needs_create"
    assert "imap_writes" not in client.read_state()


# ############################################################################
# The filterset group
# ############################################################################


# ----------------------------------------------------------------------------
def test_filterset_list_and_show_read_the_filter_sets_and_no_mail(start):
    """Red if the active set is not listed first, if ``show`` changes a
    byte of the text or reads the wrong set, or if either opens IMAP,
    which ``filterset list`` and ``filterset show`` never do."""
    client = initialized(
        start,
        scripts={"managesieve": TWO_FILTERS, "other": "keep;\n"},
    )
    listed = client.request("filterset.list")["result"]
    shown = client.request("filterset.show")["result"]
    other = client.request("filterset.show", {"name": "other"})["result"]

    assert listed["filtersets"] == [
        {"name": "managesieve", "active": True},
        {"name": "other", "active": False},
    ]
    assert shown["filterset"] == {
        "name": "managesieve",
        "source": TWO_FILTERS,
        "filters": ["keep-boss", "github"],
    }
    assert other["filterset"]["name"] == "other"
    assert other["filterset"]["source"] == "keep;\n"
    assert "imap_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filterset_show_returns_text_that_does_not_parse(start):
    """The text is the point; red if a filter set too broken to parse is
    refused instead of shown, with null for its filters."""
    broken = "if header :contains {\n"
    client = initialized(start, scripts={"managesieve": broken})
    shown = client.request("filterset.show")["result"]["filterset"]

    assert shown == {"name": "managesieve", "source": broken, "filters": None}


# ----------------------------------------------------------------------------
def test_filterset_show_refuses_with_no_active_set_and_none_named(start):
    client = initialized(start, active=None)

    assert (
        "no active filter set"
        in (refusal(client.request("filterset.show"))["message"])
    )


# ----------------------------------------------------------------------------
def test_filterset_backup_writes_the_servers_bytes_and_dry_run_writes_none(
    start,
):
    """Red if a dry run writes, if the copy is not the server's exact
    bytes, if it is readable by anyone else, or if IMAP is opened."""
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})
    target = client.state.parent / "kept" / "copy.sieve"

    planned = client.request(
        "filterset.backup", {"output": str(target), "dry_run": True}
    )["result"]["result"]

    assert planned == {
        "command": "filterset backup",
        "filterset": "managesieve",
        "path": str(target),
        "filters": 2,
        "written": False,
    }
    assert not target.parent.exists()

    done = client.request("filterset.backup", {"output": str(target)})

    assert done["result"]["result"] == {**planned, "written": True}
    assert target.read_bytes() == TWO_FILTERS.encode()
    assert target.stat().st_mode & 0o777 == 0o600
    assert target.parent.stat().st_mode & 0o777 == 0o700
    assert "imap_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filterset_backup_goes_to_the_backup_directory_by_default(start):
    client = initialized(start)
    done = client.request("filterset.backup")["result"]["result"]
    path = Path(done["path"])

    assert path.parent == client.state.parent / "backups"
    assert path.read_text(encoding="utf-8") == ROUNDCUBE


# ----------------------------------------------------------------------------
def test_filterset_backups_lists_each_backup_for_restore_to_take(start):
    """None is an empty list; then each backup, newest first, with its
    filter set and count, and a path ``filterset.restore.plan`` takes
    unchanged. Red if a backup is missed, the order is wrong, the method
    connects, or restore refuses a path it returned."""
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})

    assert client.request("filterset.backups")["result"] == {
        "version": json_output.JSON_VERSION,
        "backups": [],
    }
    assert "sieve_connects" not in client.read_state()

    first = client.request("filterset.backup")["result"]["result"]["path"]
    time.sleep(0.01)
    second = client.request("filterset.backup")["result"]["result"]["path"]
    listed = client.request("filterset.backups")["result"]["backups"]

    assert [entry["path"] for entry in listed] == [second, first]
    assert {entry["filterset"] for entry in listed} == {"managesieve"}
    assert {entry["filters"] for entry in listed} == {2}
    assert listed[0]["taken"] > listed[1]["taken"]

    planned = client.request(
        "filterset.restore.plan", {"file": listed[1]["path"]}
    )

    assert "result" in planned, planned


# ----------------------------------------------------------------------------
def test_filterset_backup_refuses_an_output_outside_the_backup_root(
    start, monkeypatch, tmp_path
):
    """``MAILCTL_BACKUP_ROOT`` holds on the API's host as on the CLI's.
    Red if the copy is written outside it, or the server is asked for
    the filter set first."""
    monkeypatch.setenv("MAILCTL_BACKUP_ROOT", str(tmp_path))
    client = initialized(start)
    outside = tmp_path.parent / f"{tmp_path.name}-outside" / "copy.sieve"

    error = refusal(
        client.request("filterset.backup", {"output": str(outside)})
    )

    assert error["code"] == "backup_outside_root"
    assert not outside.parent.exists()
    assert client.read_state().get("logins", 0) == 0


# ----------------------------------------------------------------------------
def restore_file(client: ChildClient, text: str = TWO_FILTERS) -> str:
    """A backup file in the API process's working directory, by the
    relative name a client would give it."""
    (client.state.parent / "restore.sieve").write_text(text, encoding="utf-8")

    return "restore.sieve"


# ----------------------------------------------------------------------------
def test_filterset_restore_plans_then_replaces_the_set_backing_it_up_first(
    start,
):
    """Red if the plan writes, if execute stores anything but the file's
    bytes, if the set it replaces is not backed up before the upload, if
    IMAP is opened, or if the id can be used twice."""
    client = initialized(start)
    result = client.request(
        "filterset.restore.plan", {"file": restore_file(client)}
    )["result"]
    plan = result["document"]["plan"]

    assert plan["command"] == "filterset restore"
    assert plan["changes"] is True
    assert plan["source"] == "restore.sieve"
    assert (plan["filters_before"], plan["filters_after"]) == (1, 2)
    assert plan["filterset"] == "managesieve"
    assert "stored" not in client.read_state()

    # The file changing after the plan changes nothing: what was shown is
    # what runs.
    restore_file(client, "keep;\n")

    response = client.request(
        "filterset.restore.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]

    assert [event["kind"] for event in events(response)] == [
        "filterset_backed_up",
        "filterset_uploaded",
    ]
    assert done["command"] == "filterset restore"
    assert done["filter"] is None
    assert Path(done["backup"]).read_text(encoding="utf-8") == ROUNDCUBE
    assert client.read_state()["scripts"]["managesieve"] == TWO_FILTERS
    assert "imap_connects" not in client.read_state()

    again = client.request(
        "filterset.restore.execute", {"plan_id": result["plan_id"]}
    )

    assert refusal(again)["code"] == "plan_unknown"
    assert client.read_state()["stored"] == ["managesieve"]


# ----------------------------------------------------------------------------
def test_filterset_restore_the_server_rejects_is_backed_up_and_not_stored(
    start,
):
    """CHECKSCRIPT comes before the upload, and the backup before both.
    Red if a file the server rejects is stored, or no copy of what it
    would have replaced is left."""
    client = initialized(start, checkscript=False)
    plan_id = client.request(
        "filterset.restore.plan", {"file": restore_file(client)}
    )["result"]["plan_id"]

    error = refusal(
        client.request("filterset.restore.execute", {"plan_id": plan_id})
    )
    kept = list((client.state.parent / "backups").iterdir())

    assert "rejected" in error["message"]
    assert "stored" not in client.read_state()
    assert [path.read_text(encoding="utf-8") for path in kept] == [ROUNDCUBE]


# ----------------------------------------------------------------------------
def test_filterset_restore_refuses_what_the_cli_refuses(start):
    """An empty file, unless allowed; a file that is not there; and, with
    nothing active, a restore that names no filter set."""
    client = initialized(start)
    empty = restore_file(client, "\n")

    assert refusal(client.request("filterset.restore.plan", {"file": empty}))[
        "code"
    ] == ("empty_backup")
    assert (
        "could not read"
        in (
            refusal(
                client.request("filterset.restore.plan", {"file": "missing"})
            )["message"]
        )
    )

    allowed = client.request(
        "filterset.restore.plan", {"file": empty, "allow_empty": True}
    )

    assert allowed["result"]["document"]["plan"]["filters_after"] == 0

    nothing_active = initialized(start, active=None)
    restore_file(nothing_active)

    assert refusal(
        nothing_active.request(
            "filterset.restore.plan", {"file": "restore.sieve"}
        )
    )["code"] == ("restore_needs_script")
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filterset_restore_expands_nothing_in_the_file_it_is_given(
    start, monkeypatch
):
    """A client has no shell, so its path is taken as written. Red if
    ``$VAR``, ``${VAR}``, or ``~`` is expanded in the API's environment,
    or if a refusal quotes the expanded path: the variable here holds
    the sentinel, and it must reach no output, ``--debug`` on."""
    monkeypatch.setenv("MAILCTL_PASSWORD", SENTINEL)
    client = start("--debug")
    client.request("initialize")

    for spelled in ("$MAILCTL_PASSWORD", "${MAILCTL_PASSWORD}", "~"):
        error = refusal(
            client.request("filterset.restore.plan", {"file": spelled})
        )

        assert error["message"].startswith(
            f"could not read backup {spelled} --"
        )

    assert client.read_state().get("logins", 0) == 0

    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["password", "password-link", "mailctl.env"])
def test_filterset_restore_refuses_a_credential_file_unread(
    start, tmp_path, name
):
    """Red if the password file, a link to it, or the env file in use is
    read as a backup: its contents would come back as the diff. Each is
    unreadable once the API has started, so a read would fail as
    ``could not read`` and not with this code."""
    secret = tmp_path / "password"
    env_file = tmp_path / "mailctl.env"
    env_file.write_text(f"MAILCTL_PASSWORD={SENTINEL}\n", encoding="utf-8")
    env_file.chmod(0o600)
    (tmp_path / "password-link").symlink_to(secret)

    client = start("--debug", "--env-file", str(env_file), password=SENTINEL)
    client.request("initialize")
    secret.chmod(0)
    env_file.chmod(0)

    response = client.request(
        "filterset.restore.plan", {"file": name, "allow_empty": True}
    )

    assert "result" not in response
    assert refusal(response)["code"] == "credential_file"
    assert client.read_state().get("logins", 0) == 0

    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
def test_filterset_restore_of_what_the_server_holds_is_not_carried_out(
    start,
):
    client = initialized(start)
    result = client.request(
        "filterset.restore.plan", {"file": restore_file(client, ROUNDCUBE)}
    )["result"]

    assert result["document"]["plan"]["changes"] is False
    assert result["document"]["plan"]["diff"] is None

    error = refusal(
        client.request(
            "filterset.restore.execute", {"plan_id": result["plan_id"]}
        )
    )

    assert error["code"] == "nothing_to_change"
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filterset_activate_plans_then_switches_backing_up_the_old_one(start):
    """Red if the plan switches anything, if the set stood down is not
    copied before the switch, if anything is uploaded, or if the id can
    be used twice."""
    client = initialized(
        start, scripts={"managesieve": ROUNDCUBE, "spare": TWO_FILTERS}
    )
    result = client.request("filterset.activate.plan", {"name": "spare"})[
        "result"
    ]

    assert result["document"]["plan"] == {
        "command": "filterset activate",
        "changes": True,
        "active": "managesieve",
        "filterset": "spare",
    }
    assert client.read_state()["active"] == "managesieve"

    response = client.request(
        "filterset.activate.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]

    assert [event["kind"] for event in events(response)] == [
        "filterset_backed_up",
        "filterset_activated",
    ]
    assert events(response)[1]["filterset"] == "spare"
    assert done["command"] == "filterset activate"
    assert done["filterset"] == "spare"
    assert Path(done["backup"]).read_text(encoding="utf-8") == ROUNDCUBE
    assert client.read_state()["active"] == "spare"
    assert "stored" not in client.read_state()
    assert "imap_connects" not in client.read_state()

    again = client.request(
        "filterset.activate.execute", {"plan_id": result["plan_id"]}
    )

    assert refusal(again)["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
def test_filterset_deactivate_leaves_none_active_and_says_so(start):
    """Red if the plan does not say no filter set will run, or execute
    leaves one active."""
    client = initialized(start)
    result = client.request("filterset.deactivate.plan")["result"]

    assert result["document"]["plan"] == {
        "command": "filterset deactivate",
        "changes": True,
        "active": "managesieve",
        "filterset": None,
    }

    response = client.request(
        "filterset.deactivate.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]

    assert events(response)[-1] == {
        "kind": "filterset_activated",
        "filterset": None,
    }
    assert done["filterset"] is None
    assert Path(done["backup"]).read_text(encoding="utf-8") == ROUNDCUBE
    assert client.request("filterset.list")["result"]["filtersets"] == [
        {"name": "managesieve", "active": False}
    ]
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_filterset_switches_refuse_what_the_cli_refuses(start):
    """An unknown set, a switch that changes nothing carried out, and a
    switch another client made since the plan: each refused, the server
    as it was."""
    client = initialized(
        start, scripts={"managesieve": ROUNDCUBE, "spare": TWO_FILTERS}
    )

    unknown = refusal(
        client.request("filterset.activate.plan", {"name": "phantom"})
    )

    assert unknown["code"] == "no_such_filterset"
    assert unknown["fields"]["filterset"] == "phantom"

    same = client.request("filterset.activate.plan", {"name": "managesieve"})[
        "result"
    ]

    assert same["document"]["plan"]["changes"] is False
    assert (
        refusal(
            client.request(
                "filterset.activate.execute", {"plan_id": same["plan_id"]}
            )
        )["code"]
        == "nothing_to_change"
    )

    plan_id = client.request("filterset.deactivate.plan")["result"]["plan_id"]
    state = client.read_state()
    state["active"] = "spare"
    client.write_state(state)

    changed = refusal(
        client.request("filterset.deactivate.execute", {"plan_id": plan_id})
    )

    assert changed["code"] == "filterset_changed"
    assert client.read_state()["active"] == "spare"
    assert not (client.state.parent / "backups").exists()


# ############################################################################
# The folder group
# ############################################################################


# ----------------------------------------------------------------------------
def test_folder_list_lists_every_folder_and_opens_no_filter_set(start):
    """Red if a folder is dropped or its subscription misread, or if the
    rules half is opened, which ``folder list`` never does."""
    client = initialized(start)
    listed = client.request("folder.list")["result"]

    assert listed["delimiter"] == "."
    assert listed["folders"] == [
        {
            "name": "INBOX",
            "subscribed": True,
            "role": None,
            "parent_only": False,
        },
        {
            "name": "INBOX.Lists",
            "subscribed": True,
            "role": None,
            "parent_only": False,
        },
        {
            "name": "INBOX.spam",
            "subscribed": False,
            "role": "junk",
            "parent_only": False,
        },
    ]
    assert "sieve_connects" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("counts", [False, True])
def test_folder_list_shows_folders_changed_elsewhere(start, counts):
    """#681: red if a second answer repeats the names read at login after
    another client added, renamed, or removed a folder, or if reading them
    again takes a second login."""
    client = initialized(start, imap_caps=["LIST-STATUS"])

    def names() -> list[str]:
        listed = client.request("folder.list", {"counts": counts})["result"]

        return [item["name"] for item in listed["folders"]]

    assert names() == ["INBOX", "INBOX.Lists", "INBOX.spam"]

    for folders in (
        ["INBOX", "INBOX.Lists", "INBOX.New", "INBOX.spam"],
        ["INBOX", "INBOX.Lists", "INBOX.Renamed", "INBOX.spam"],
        ["INBOX", "INBOX.spam"],
    ):
        client.write_state({**client.read_state(), "folders": folders})

        assert names() == folders

    assert client.read_state()["imap_connects"] == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("counts", [False, True])
def test_folder_list_says_each_folders_role(start, monkeypatch, counts):
    """#584: red if a marked folder's role is dropped, with counts or
    without, if a setting's folder has none, or if a setting is read for a
    role the server marks."""
    monkeypatch.setenv("MAILCTL_JUNK_FOLDER", "Lists")
    monkeypatch.setenv("MAILCTL_TRASH_FOLDER", "spam")
    client = initialized(
        start,
        marked={"Bin": "\\Trash", "Outbox": "\\Sent"},
        imap_caps=["LIST-STATUS", "STATUS=SIZE"],
    )
    listed = client.request("folder.list", {"counts": counts})["result"]

    assert {item["name"]: item["role"] for item in listed["folders"]} == {
        "Bin": "trash",
        "INBOX": None,
        "INBOX.Lists": "junk",
        "INBOX.spam": "junk",
        "Outbox": "sent",
    }


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("counts", [False, True])
@pytest.mark.parametrize("mark", ["\\Noselect", "\\NonExistent"])
def test_folder_list_says_which_folder_only_holds_folders(start, mark, counts):
    """#711: red if a client cannot tell such a folder from one that holds
    mail, by either mark a server may give it, with counts or without."""
    client = initialized(
        start,
        marked={"INBOX.Money": mark, "Bin": "\\Trash"},
        imap_caps=["LIST-STATUS"],
    )
    listed = client.request("folder.list", {"counts": counts})["result"]

    assert {
        item["name"]: item["parent_only"] for item in listed["folders"]
    } == {
        "Bin": False,
        "INBOX": False,
        "INBOX.Lists": False,
        "INBOX.Money": True,
        "INBOX.spam": False,
    }


# ----------------------------------------------------------------------------
def test_folder_list_counts_each_folder_from_one_request(start):
    client = initialized(start, imap_caps=["LIST-STATUS", "STATUS=SIZE"])
    listed = client.request("folder.list", {"counts": True})["result"]
    spam = listed["folders"][2]

    assert spam == {
        "name": "INBOX.spam",
        "subscribed": False,
        "role": "junk",
        "parent_only": False,
        "messages": 12,
        "unseen": 12,
        "size": 30822,
    }
    assert "sieve_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_folder_list_counts_are_refused_without_one_request_for_them(start):
    """A server without LIST-STATUS would need a request per folder."""
    client = initialized(start)
    error = refusal(client.request("folder.list", {"counts": True}))

    assert "LIST-STATUS" in error["message"]


# ----------------------------------------------------------------------------
def test_folder_create_plans_then_creates_and_subscribes_once(start):
    """Red if the plan creates, if execute does more than create and
    subscribe, if the rules half is opened, or if the id runs twice."""
    client = initialized(start)
    result = client.request(
        "folder.create.plan", {"folder": "INBOX.Projects"}
    )["result"]
    plan = result["document"]["plan"]

    assert plan["command"] == "folder create"
    assert plan["changes"] is True
    assert plan["folder"]["status"] == "create"
    assert plan["folder"]["subscribe"] is True
    assert "imap_writes" not in client.read_state()

    response = client.request(
        "folder.create.execute", {"plan_id": result["plan_id"]}
    )

    assert response["result"]["result"] == {
        "command": "folder create",
        "folder": "INBOX.Projects",
        "subscribed": True,
        "subscribe_error": None,
        "by_subscription": True,
    }
    assert client.read_state()["imap_writes"] == [
        ["create_folder", "INBOX.Projects"],
        ["subscribe_folder", "INBOX.Projects"],
    ]
    assert "sieve_connects" not in client.read_state()

    again = client.request(
        "folder.create.execute", {"plan_id": result["plan_id"]}
    )

    assert refusal(again)["code"] == "plan_unknown"
    assert len(client.read_state()["imap_writes"]) == 2


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("notice", [True, False])
def test_a_plan_naming_a_folder_as_an_alias_says_so(
    start, monkeypatch, notice
):
    """#616. Red if the setting drops the finding rather than marking it, or
    a client cannot tell that the user silenced the notice."""
    monkeypatch.setenv("MAILCTL_FOLDER_ALIAS_NOTICE", str(notice).lower())
    client = initialized(start)

    for method, params, name, role in (
        ("folder.create", {"folder": "Archives"}, "Archives", "archive"),
        (
            "folder.rename",
            {"old": "INBOX.Lists", "new": "Archive"},
            "Archive",
            "archive",
        ),
    ):
        plan = client.request(f"{method}.plan", params)["result"]["document"]

        assert plan["plan"]["alias"] == {
            "name": name,
            "role": role,
            "reference": "https://docs.mxroute.com/docs/default-folders.html",
            "notice": notice,
        }


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("notice", [True, False])
@pytest.mark.parametrize(
    ("method", "extra"),
    [
        ("filter.add.plan", {"name": "github"}),
        ("filter.apply.plan", {}),
        ("filter.apply.plan", {"folders": ["INBOX", "spam"]}),
    ],
)
def test_a_filter_plan_creating_a_folder_named_as_an_alias_says_so(
    start, monkeypatch, method, extra, notice
):
    """#616. Red if the plan drops the finding, or 'notice' does not follow
    the setting, or a nested or existing folder has one."""
    monkeypatch.setenv("MAILCTL_FOLDER_ALIAS_NOTICE", str(notice).lower())
    client = initialized(start)

    found = {}

    for target in ("Archives", "Lists/Archives", "spam"):
        result = client.request(
            method,
            {
                "filter": GITHUB_FILTER,
                "actions": {"move_to": target},
                "create_folder": True,
                **extra,
            },
        )["result"]
        found[target] = result["document"]["plan"]["alias"]

    assert found == {
        "Archives": {
            "name": "Archives",
            "role": "archive",
            "reference": "https://docs.mxroute.com/docs/default-folders.html",
            "notice": notice,
        },
        "Lists/Archives": None,
        "spam": None,
    }


# ----------------------------------------------------------------------------
def test_folder_create_unsubscribed_creates_and_subscribes_nothing(start):
    client = initialized(start)
    result = client.request(
        "folder.create.plan", {"folder": "INBOX.Quiet", "subscribe": False}
    )["result"]
    response = client.request(
        "folder.create.execute", {"plan_id": result["plan_id"]}
    )

    assert response["result"]["result"]["subscribed"] is False
    assert client.read_state()["imap_writes"] == [
        ["create_folder", "INBOX.Quiet"]
    ]


# ----------------------------------------------------------------------------
def test_folder_create_of_a_folder_already_there_is_not_carried_out(start):
    client = initialized(start)
    result = client.request("folder.create.plan", {"folder": "INBOX.Lists"})[
        "result"
    ]

    assert result["document"]["plan"]["changes"] is False

    error = refusal(
        client.request("folder.create.execute", {"plan_id": result["plan_id"]})
    )

    assert error["code"] == "nothing_to_change"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_folder_create_refuses_a_case_variant_of_a_folder(start):
    client = initialized(start)
    error = refusal(
        client.request("folder.create.plan", {"folder": "INBOX.lists"})
    )

    assert "case-sensitive" in error["message"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("command", "folder", "write"),
    [
        ("subscribe", "INBOX.spam", "subscribe_folder"),
        ("unsubscribe", "INBOX.Lists", "unsubscribe_folder"),
    ],
)
def test_a_subscription_plans_then_changes_once(start, command, folder, write):
    """Red if the plan writes, if execute writes the other way, if the
    rules half is opened, or if the id runs twice."""
    client = initialized(start)
    result = client.request(f"folder.{command}.plan", {"folder": folder})[
        "result"
    ]
    plan = result["document"]["plan"]

    assert plan["command"] == f"folder {command}"
    assert plan["changes"] is True
    assert plan["subscribed_now"] is (command == "unsubscribe")
    assert "imap_writes" not in client.read_state()

    response = client.request(
        f"folder.{command}.execute", {"plan_id": result["plan_id"]}
    )

    assert response["result"]["result"] == {
        "command": f"folder {command}",
        "folder": folder,
        "subscribed": command == "subscribe",
    }
    assert client.read_state()["imap_writes"] == [[write, folder]]
    assert "sieve_connects" not in client.read_state()

    again = client.request(
        f"folder.{command}.execute", {"plan_id": result["plan_id"]}
    )

    assert refusal(again)["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("command", "folder"),
    [("subscribe", "INBOX.Lists"), ("unsubscribe", "INBOX.spam")],
)
def test_a_subscription_already_as_asked_is_not_carried_out(
    start, command, folder
):
    client = initialized(start)
    result = client.request(f"folder.{command}.plan", {"folder": folder})[
        "result"
    ]

    assert result["document"]["plan"]["changes"] is False

    error = refusal(
        client.request(
            f"folder.{command}.execute", {"plan_id": result["plan_id"]}
        )
    )

    assert error["code"] == "nothing_to_change"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", ["subscribe", "unsubscribe"])
def test_a_subscription_to_no_folder_is_refused(start, command):
    client = initialized(start)
    error = refusal(
        client.request(f"folder.{command}.plan", {"folder": "INBOX.Nope"})
    )

    assert error["code"] == "no_such_folder"


# ----------------------------------------------------------------------------
def test_folder_rename_repoints_its_filters_backing_the_set_up_first(start):
    """Red if the plan writes, if the folder is renamed before the filter
    set is backed up and checked, if a filter is left filing into the old
    name, or if the subscriptions are not carried."""
    client = initialized(start, scripts={"managesieve": TWO_FILTERS})
    result = client.request(
        "folder.rename.plan", {"old": "INBOX.Lists", "new": "INBOX.Feeds"}
    )["result"]
    plan = result["document"]["plan"]

    assert plan["command"] == "folder rename"
    assert plan["filters"] == [
        {"filter": "github", "old": "INBOX.Lists", "new": "INBOX.Feeds"}
    ]
    assert plan["diff"] is not None
    assert "imap_writes" not in client.read_state()
    assert "stored" not in client.read_state()

    response = client.request(
        "folder.rename.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]
    stored = client.read_state()["scripts"]["managesieve"]

    assert [event["kind"] for event in events(response)] == [
        "filterset_backed_up",
        "folder_renamed",
        "subscription_changed",
        "subscription_changed",
        "filterset_uploaded",
    ]
    assert done["ok"] is True
    assert done["filterset"] == "managesieve"
    assert done["subscribed"] == ["INBOX.Feeds"]
    assert done["unsubscribed"] == ["INBOX.Lists"]
    assert Path(done["backup"]).read_text(encoding="utf-8") == TWO_FILTERS
    assert 'fileinto "INBOX.Feeds"' in stored
    assert 'fileinto "INBOX.Lists"' not in stored
    assert [write[0] for write in client.read_state()["imap_writes"]] == [
        "rename_folder",
        "subscribe_folder",
        "unsubscribe_folder",
    ]

    again = client.request(
        "folder.rename.execute", {"plan_id": result["plan_id"]}
    )

    assert refusal(again)["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
def test_folder_rename_names_what_a_refused_login_left_undone(start):
    """#704: the connection drops at the first subscription change and the
    login is then refused. Red if the login is sent again to read the
    account back, or the result does not name what is left to do."""
    client = initialized(start, folders=["INBOX", "INBOX.Lists"])
    result = client.request(
        "folder.rename.plan", {"old": "INBOX.Lists", "new": "INBOX.Feeds"}
    )["result"]
    state = client.read_state()

    client.write_state(
        {
            **state,
            "write_drops": "subscribe_folder",
            "mail_connections": ["refuses"] * 5,
        }
    )
    done = client.request(
        "folder.rename.execute", {"plan_id": result["plan_id"]}
    )["result"]["result"]

    assert client.read_state()["logins"] == state["logins"] + 1
    assert done["ok"] is False
    assert len(done["subscription_errors"]) == 2
    assert done["subscriptions_not_attempted"] == []
    assert [check["operation"] for check in done["checks"]] == [
        None,
        "folder subscribe",
        "folder unsubscribe",
    ]


# ----------------------------------------------------------------------------
def test_folder_rename_with_no_answer_is_unconfirmed(start):
    """#724. Red if the error says nothing was renamed."""
    client = initialized(start)
    plan_id = client.request(
        "folder.rename.plan", {"old": "INBOX.Lists", "new": "INBOX.Feeds"}
    )["result"]["plan_id"]
    client.write_state({**client.read_state(), "write_drops": "rename_folder"})

    error = refusal(
        client.request("folder.rename.execute", {"plan_id": plan_id})
    )

    assert error["code"] == "rename_unconfirmed"
    assert error["fields"]["operations"] == ["folder list", "folder rename"]
    assert error["fields"]["arguments"] == ["INBOX.Feeds", "INBOX.Lists"]


# ----------------------------------------------------------------------------
def test_folder_rename_with_no_filter_into_it_leaves_the_set_alone(start):
    client = initialized(start)
    result = client.request(
        "folder.rename.plan", {"old": "INBOX.spam", "new": "INBOX.junk"}
    )["result"]

    assert result["document"]["plan"]["diff"] is None

    response = client.request(
        "folder.rename.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]

    assert done["backup"] is None
    assert done["filterset"] is None
    assert done["ok"] is True
    assert "stored" not in client.read_state()
    assert not (client.state.parent / "backups").exists()


# ----------------------------------------------------------------------------
def test_folder_rename_with_no_filter_set_is_ok(start):
    """#723. Red if the read-back asks for a filter set that is not there."""
    client = initialized(start, scripts={}, active=None)
    plan_id = client.request(
        "folder.rename.plan", {"old": "INBOX.spam", "new": "INBOX.junk"}
    )["result"]["plan_id"]

    done = client.request("folder.rename.execute", {"plan_id": plan_id})[
        "result"
    ]["result"]

    assert done["ok"] is True, done["checks"]


# ----------------------------------------------------------------------------
def test_folder_rename_refuses_what_the_cli_refuses(start):
    client = initialized(start)

    inbox = client.request(
        "folder.rename.plan", {"old": "INBOX", "new": "INBOX.Old"}
    )
    missing = client.request(
        "folder.rename.plan", {"old": "INBOX.Nope", "new": "INBOX.Other"}
    )

    assert refusal(inbox)["code"] == "rename_inbox"
    assert refusal(missing)["code"] == "no_such_folder"
    assert "imap_writes" not in client.read_state()


# ############################################################################
# The two new filter set writes, held to the stale-plan refusals
# ############################################################################

# A filter set mailctl cannot parse, which only a restore may replace
# (ADR 0005).
UNPARSEABLE = "if header :contains {{{ not sieve\n"

# Each command in these groups that uploads the filter set: its method,
# what its plan is given, and the filter set it starts from. The file a
# restore reads differs from each.
STALE_WRITES = {
    "filterset restore": (
        "filterset.restore",
        {"file": "restore.sieve"},
        TWO_FILTERS,
    ),
    "filterset restore over an unparseable set": (
        "filterset.restore",
        {"file": "restore.sieve"},
        UNPARSEABLE,
    ),
    "folder rename": (
        "folder.rename",
        {"old": "INBOX.Lists", "new": "INBOX.Feeds"},
        TWO_FILTERS,
    ),
    # No filter files into INBOX.spam, so nothing is uploaded; the set is
    # still read again before the folder moves (#332).
    "folder rename with no filter to repoint": (
        "folder.rename",
        {"old": "INBOX.spam", "new": "INBOX.junk"},
        TWO_FILTERS,
    ),
}


# ----------------------------------------------------------------------------
def stale_plan(start, case: str) -> tuple[ChildClient, str, str, str]:
    method, params, before = STALE_WRITES[case]
    client = initialized(start, scripts={"managesieve": before})
    restore_file(client, MERGEABLE)
    result = client.request(f"{method}.plan", params)["result"]
    plan = result["document"]["plan"]

    assert plan["changes"] is True

    if before is UNPARSEABLE:
        assert plan["filters_before"] is None

    return client, method, result["plan_id"], before


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", sorted(STALE_WRITES))
def test_a_group_write_refuses_a_filter_set_changed_since_the_plan(
    start, case
):
    """Red if execute uploads over another client's edit (#257), or a
    rename moves the folder before finding the set changed."""
    client, method, plan_id, before = stale_plan(start, case)

    state = client.read_state()
    edited = before + "# rule:[made-elsewhere]\nkeep;\n"
    state["scripts"]["managesieve"] = edited
    client.write_state(state)

    error = refusal(client.request(f"{method}.execute", {"plan_id": plan_id}))
    after = client.read_state()

    assert error["code"] == "filterset_changed"
    assert after["scripts"]["managesieve"] == edited
    assert "stored" not in after
    assert "imap_writes" not in after
    assert not (client.state.parent / "backups").exists()

    retry = client.request(f"{method}.execute", {"plan_id": plan_id})

    assert refusal(retry)["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", sorted(STALE_WRITES))
def test_a_group_write_refuses_an_active_set_switched_since_the_plan(
    start, case
):
    """Red if execute uploads once another client has made another filter
    set active (#308)."""
    client, method, plan_id, before = stale_plan(start, case)

    state = client.read_state()
    state["scripts"]["elsewhere"] = "keep;\n"
    state["active"] = "elsewhere"
    client.write_state(state)

    error = refusal(client.request(f"{method}.execute", {"plan_id": plan_id}))
    after = client.read_state()

    assert error["code"] == "filterset_changed"
    assert error["fields"] == {"operation": "filterset list", "arguments": []}
    assert after["active"] == "elsewhere"
    assert after["scripts"]["managesieve"] == before
    assert "stored" not in after
    assert "imap_writes" not in after
    assert not (client.state.parent / "backups").exists()


# ############################################################################
# What the provider does not declare, and parameters
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("capability", "method", "params"),
    [
        ("rule_sets", "filterset.list", {}),
        ("rule_sets", "filterset.show", {}),
        ("rule_sets", "filterset.backup", {}),
        ("rule_sets", "filterset.restore.plan", {"file": "restore.sieve"}),
        ("rule_sets", "filterset.activate.plan", {"name": "managesieve"}),
        ("rule_sets", "filterset.deactivate.plan", {}),
        ("folder_visibility", "folder.subscribe.plan", {"folder": "INBOX"}),
        ("folder_visibility", "folder.unsubscribe.plan", {"folder": "INBOX"}),
        (
            "folder_visibility",
            "folder.create.plan",
            {"folder": "INBOX.Quiet", "subscribe": False},
        ),
        ("folder_counts", "folder.list", {"counts": True}),
        ("mark", "mail.mark.plan", {"uids": [1], "read": True}),
        (
            "uidvalidity",
            "mail.mark.plan",
            {"uids": [1], "read": True, "uidvalidity": 1},
        ),
    ],
)
def test_a_group_method_the_provider_does_not_declare_is_refused_unread(
    start, monkeypatch, capability, method, params
):
    """The CLI hides these and refuses them below the front-end; the API
    meets the same refusal, before anything connects."""
    monkeypatch.setenv("MAILCTL_TEST_DECLINE", capability)
    client = initialized(start)
    restore_file(client)
    error = refusal(client.request(method, params))

    assert (
        f"does not declare the {capability!r} capability" in error["message"]
    )
    assert client.read_state().get("logins", 0) == 0


NEW_MESSAGE = {
    "to": ["Ann Buyer <ann@shop.example>"],
    "subject": "40 units",
    "text": "12.00 each, für dich.\n",
}


# ----------------------------------------------------------------------------
def test_group_parameters_are_refused_as_parameters(start):
    """Red if a missing name, a wrong type, or a parameter the command
    does not take reaches the utilities, or an execute takes more than
    its plan's id."""
    client = initialized(start)
    asks = [
        ("filterset.list", {"name": "x"}),
        ("filterset.show", {"name": 1}),
        ("filterset.backup", {"dry_run": "yes"}),
        ("filterset.restore.plan", {}),
        ("filterset.activate.plan", {}),
        ("filterset.activate.plan", {"name": 1}),
        ("filterset.deactivate.plan", {"name": "x"}),
        ("folder.list", {"counts": 1}),
        ("folder.create.plan", {}),
        ("folder.rename.plan", {"old": "INBOX.Lists"}),
        ("folder.subscribe.plan", {"folder": "INBOX.spam", "yes": True}),
        ("mail.mark.plan", {"read": True}),
        ("mail.mark.plan", {"uids": ["1"], "read": True}),
        ("mail.mark.plan", {"uids": [True], "read": True}),
        ("mail.mark.plan", {"uids": [1], "read": "yes"}),
        ("mail.mark.plan", {"uids": [1], "keywords": [1]}),
        ("mail.reply.plan", {"uid": 4}),
        ("mail.reply.plan", {"text": "Hi."}),
        ("mail.reply.plan", {"uid": 4, "text": ["Hi."]}),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "to_all": 1}),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "text_file": "x"}),
        (
            "mail.reply.plan",
            {
                "uid": 4,
                "text": "Hi.",
                "from": "sales@example.com",
                "as_recipient": True,
            },
        ),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "to": "a@b.example"}),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "cc": [1]}),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "quote": 0}),
        (
            "mail.reply.plan",
            {"uid": 4, "text": "Hi.", "cc": [], "to_all": True},
        ),
        ("mail.reply.start", {}),
        ("mail.reply.start", {"uid": "4"}),
        ("mail.reply.start", {"uid": 4, "text": "Hi."}),
        ("mail.reply.start", {"uid": 4, "to_all": True}),
        ("mail.send.plan", {"subject": "Hi", "text": "Hi."}),
        ("mail.send.plan", {"to": ["ann@shop.example"], "text": "Hi."}),
        ("mail.send.plan", {"to": ["ann@shop.example"], "subject": "Hi"}),
        ("mail.send.plan", {**NEW_MESSAGE, "to": "ann@shop.example"}),
        ("mail.send.plan", {**NEW_MESSAGE, "cc": [1]}),
        ("mail.send.plan", {**NEW_MESSAGE, "bcc": "bob@shop.example"}),
        ("mail.send.plan", {**NEW_MESSAGE, "headers": {"X-Tag": "a"}}),
        ("mail.send.plan", {**NEW_MESSAGE, "headers": [{"X-Tag": "a"}]}),
        ("mail.send.plan", {**NEW_MESSAGE, "header": ["X-Tag=a"]}),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "bcc": [1]}),
        ("mail.reply.plan", {"uid": 4, "text": "Hi.", "headers": "X-Tag=a"}),
        ("mail.send.plan", {**NEW_MESSAGE, "uid": 4}),
        ("mail.move.plan", {"uid": 1}),
        ("mail.move.plan", {"destination": "INBOX.Lists"}),
        (
            "mail.move.plan",
            {"uid": 1, "uids": [1], "destination": "INBOX.Lists"},
        ),
        ("mail.move.plan", {"uids": 1, "destination": "INBOX.Lists"}),
        ("mail.move.plan", {"uids": ["1"], "destination": "INBOX.Lists"}),
        (
            "mail.move.plan",
            {"uids": [1], "destination": "INBOX.Lists", "max_messages": -1},
        ),
        ("mail.move.plan", {"uid": "1", "destination": "INBOX.Lists"}),
        ("mail.move.plan", {"uid": 1, "destination": "INBOX.Lists", "yes": 1}),
        ("mail.delete.plan", {}),
        ("mail.delete.plan", {"uids": 1}),
        ("mail.delete.plan", {"uids": ["1"]}),
        ("mail.delete.plan", {"uids": [1], "discard": "yes"}),
        ("mail.delete.plan", {"uids": [1], "max_messages": -1}),
        ("mail.delete.plan", {"uids": [1], "dry_run": True}),
        ("mail.senders", {"top": "all"}),
        ("mail.senders", {"by": 1}),
        ("server.test", {"verbose": True}),
        ("config.test", {"verbose": True}),
        ("server.probe", {"report": "yes"}),
        ("server.probe", {"json": True}),
        ("server.baseline.save.plan", {"yes": True}),
        ("server.baseline.show", {"json": True}),
        ("server.baseline.check", {"host": "elsewhere"}),
        ("config.migrate.plan", {"dry_run": True}),
    ]

    for method, params in asks:
        assert client.request(method, params)["error"]["code"] == -32602, (
            method,
            params,
        )


# ----------------------------------------------------------------------------
# Each execute of these groups, and a plan for it that changes something.
GROUP_EXECUTES = {
    "folder.create": {"folder": "INBOX.New"},
    "folder.subscribe": {"folder": "INBOX.spam"},
    "folder.unsubscribe": {"folder": "INBOX.Lists"},
    "folder.rename": {"old": "INBOX.Lists", "new": "INBOX.Feeds"},
    "filterset.restore": {"file": "restore.sieve"},
    "filterset.deactivate": {},
    "mail.mark": {"uids": [1], "read": True},
    "mail.move": {"uid": 1, "destination": "INBOX.Lists"},
    "mail.reply": {"uid": 1, "text": "Thanks."},
    "mail.send": NEW_MESSAGE,
    "mail.delete": {"uids": [1], "discard": True},
    "server.baseline.save": {},
}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("method", sorted(GROUP_EXECUTES))
def test_a_bad_execute_parameter_does_not_use_up_the_plan(start, method):
    """Red if an execute takes its plan before refusing a parameter it
    does not take: refused as a request, the plan must still run."""
    client = initialized(start)
    restore_file(client)
    plan_id = client.request(f"{method}.plan", GROUP_EXECUTES[method])[
        "result"
    ]["plan_id"]

    bad = client.request(f"{method}.execute", {"plan_id": plan_id, "x": 1})

    assert bad["error"]["code"] == -32602
    assert "result" in client.request(
        f"{method}.execute", {"plan_id": plan_id}
    )


# ############################################################################
# The password
# ############################################################################


# ----------------------------------------------------------------------------
def nowhere(client: ChildClient, stderr: bytes, *texts: str) -> None:
    """None of ``texts`` in any line on stdout or anywhere on stderr: as
    written, as JSON escapes it, or as Python's repr escapes it."""
    out = b"".join(client.lines)

    for text in texts:
        for form in {
            text,
            json.dumps(text)[1:-1],
            repr(text)[1:-1],
        }:
            assert form.encode("utf-8") not in out, form
            assert form.encode("utf-8") not in stderr, form


# ----------------------------------------------------------------------------
def test_a_password_given_through_the_prompt_is_used_and_never_echoed(start):
    """The sentinel logs in on both halves -- each double logs in only on
    its hash -- and appears in no line on stdout and nothing on stderr,
    through reads on both halves with the protocol chatter on, refusals,
    and ``--debug``'s tracebacks. Red under a progress line that names the
    password after either login."""
    client = start("--debug", password=SENTINEL, configured=False)
    client.answer = {"result": {"password": SENTINEL}}
    client.request("initialize", {"log": True})

    listed = client.request("filter.list")
    found = client.request("mail.search", {"filter": GITHUB_FILTER})
    viewed = client.request("mail.view", {"uid": 1})
    refused = client.request("mail.search", {"limit": 0})
    client.request("mail.search", {"filter": {"version": 99}})
    client.request("mail.view", {"uid": 2, "password": SENTINEL})
    client.request("shutdown")
    code, stderr = client.close()

    assert "result" in listed
    assert [item["uid"] for item in found["result"]["messages"]] == [1]
    assert viewed["result"]["message"]["uid"] == 1
    assert any(note["method"] == "log" for note in found["notes"])
    assert refused["error"]["code"] == 1
    assert client.prompted == 1
    assert client.read_state()["logins"] == 2
    assert code == 0
    assert stderr, "--debug wrote no traceback, so stderr proves nothing"
    nowhere(client, stderr, SENTINEL)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["filter.list", "mail.search"])
def test_a_login_the_server_refuses_never_echoes_the_password(start, method):
    """The sentinel as the wrong password, on each half: refused, coded
    ``auth_failed`` so a client can tell it from the rest, and quoted
    nowhere, ``--debug``'s tracebacks included."""
    client = start("--debug", password=PASSWORD, configured=False)
    client.answer = {"result": {"password": SENTINEL}}
    client.request("initialize", {"log": True})

    error = refusal(client.request(method))
    client.request("shutdown")
    _code, stderr = client.close()

    assert error["code"] == "auth_failed"
    nowhere(client, stderr, SENTINEL)


# ----------------------------------------------------------------------------
def test_a_refusal_that_repeats_the_login_never_echoes_the_password(start):
    """#747. Red if the mail server's refusal is passed on as it came."""
    client = start(
        "--debug",
        password=SENTINEL,
        configured=False,
        mail_connections=["repeats"],
    )
    client.answer = {"result": {"password": SENTINEL}}
    client.request("initialize", {"log": True})

    error = refusal(client.request("mail.search"))
    client.request("shutdown")
    _code, stderr = client.close()

    assert error["code"] == "auth_failed"
    assert stderr, "--debug wrote no traceback, so stderr proves nothing"
    nowhere(client, stderr, SENTINEL)


# ----------------------------------------------------------------------------
def test_an_alert_that_repeats_the_login_never_echoes_the_password(start):
    """#747. An alert goes out as a notification of its own. Red if it is
    passed on as it came, or not sent at all."""
    client = start(
        "--debug",
        password=SENTINEL,
        configured=False,
        mail_connections=["repeats-in-alert"],
    )
    client.answer = {"result": {"password": SENTINEL}}
    client.request("initialize", {"log": True})

    response = client.request("mail.search")
    client.request("shutdown")
    _code, stderr = client.close()
    alerts = [
        note["params"]["document"]["alert"]["text"]
        for note in response["notes"]
        if note["method"] == "server.alert"
    ]

    assert refusal(response)["code"] == "auth_failed"
    assert alerts == [WITHHELD]
    nowhere(client, stderr, SENTINEL)


# ----------------------------------------------------------------------------
def test_a_password_imap_cannot_send_is_refused_without_quoting_it(start):
    """imaplib sends LOGIN as ASCII, and its encoding error names the
    character it could not send and where. ManageSieve sends UTF-8, so the
    same password logs in there. Red if the encoding error reaches any
    output, by its text or by a traceback's chained cause."""
    secret = "sentinel-p\u00e4ss-\u00f8rd-41c2"
    client = start("--debug", password=secret, configured=False)
    client.answer = {"result": {"password": secret}}
    client.request("initialize", {"log": True})

    listed = client.request("filter.list")
    error = refusal(client.request("mail.search"))
    client.request("shutdown")
    _code, stderr = client.close()

    assert "result" in listed
    assert error["code"] == "credentials_not_ascii"
    assert error["fields"] == {"which": "password"}
    nowhere(
        client,
        stderr,
        secret,
        "\u00e4",
        "\u00f8",
        "can't encode",
        "ordinal not in range",
    )


# ----------------------------------------------------------------------------
def test_an_empty_answer_to_the_prompt_is_asked_for_again(start):
    """#663: red if the empty answer is kept, which the next request would
    send as the login without asking."""
    client = start("--debug", password=SENTINEL, configured=False)
    client.answer = {"result": {"password": ""}}
    client.request("initialize")

    for asked in (1, 2):
        error = refusal(client.request("filter.list"))

        assert error["code"] == "no_password"
        assert client.prompted == asked

    assert client.read_state().get("logins", 0) == 0

    client.answer = {"result": {"password": SENTINEL}}

    assert "result" in client.request("filter.list")

    client.request("shutdown")
    nowhere(client, client.close()[1], SENTINEL)


# ----------------------------------------------------------------------------
def test_a_prompted_password_that_is_not_text_is_refused_and_forgotten(start):
    """#663: a lone surrogate cannot be sent as UTF-8, and the encoding
    error names it and where it stands."""
    client = start("--debug", password=SENTINEL, configured=False)
    client.answer = {"result": {"password": f"{SENTINEL}\ud83d"}}
    client.request("initialize", {"log": True})

    error = refusal(client.request("filter.list"))

    assert error["code"] == "credentials_not_utf8"
    assert error["fields"] == {"which": "password"}

    client.answer = {"result": {"password": SENTINEL}}

    assert "result" in client.request("filter.list")
    assert client.prompted == 2

    client.request("shutdown")
    _code, stderr = client.close()

    assert b"Traceback" in stderr
    nowhere(client, stderr, SENTINEL, "\\ud83d", "can't encode", "in position")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("command", "code"),
    [
        (rf"printf '{SENTINEL}\377'", "password_command_not_utf8"),
        (f"'{SENTINEL}", "password_command_invalid"),
        (SENTINEL, "password_command_failed"),
    ],
    ids=["not-utf8", "unclosed-quote", "no-such-program"],
)
def test_a_password_command_that_gives_none_is_refused_unquoted(
    start, command, code
):
    """#663: what the command printed, or a password given as the command,
    is in neither the answer nor ``--debug``'s traceback."""
    client = start("--debug", "--password-cmd", command, configured=False)
    client.request("initialize")

    assert refusal(client.request("filter.list"))["code"] == code

    client.request("shutdown")
    _code, stderr = client.close()

    assert b"Traceback" in stderr
    nowhere(client, stderr, SENTINEL, "0xff", "\\udcff", "can't decode")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("params", [None, {"partial": True}])
def test_a_password_imap_cannot_send_is_asked_for_again(start, params):
    """#663: with the filter server down only the mail one is reached, and
    every retry failed on the kept password without asking."""
    client = start(
        "--debug",
        password=SENTINEL,
        configured=False,
        unreachable=True,
        only="rules",
    )
    client.answer = {"result": {"password": f"{SENTINEL}\u00e9"}}
    client.request("initialize")

    method = "config.test" if params else "mail.search"

    for asked in (1, 2):
        client.request(method, params)

        assert client.prompted == asked

    client.answer = {"result": {"password": SENTINEL}}

    assert "result" in client.request("mail.search")
    assert client.prompted == 3

    client.request("shutdown")
    nowhere(client, client.close()[1], SENTINEL, "\u00e9", "can't encode")


# ----------------------------------------------------------------------------
def test_a_declined_prompt_is_refused_and_asked_again_next_time(start):
    client = start(configured=False)
    client.request("initialize")

    error = refusal(client.request("filter.list"))

    assert error["code"] == "password_declined"
    # Says no password came, never that the person refused one (#497).
    assert error["message"] == "no password was supplied for this request"

    client.answer = {"result": {"password": PASSWORD}}

    assert "result" in client.request("filter.list")
    assert client.prompted == 2


# ----------------------------------------------------------------------------
def test_a_refused_prompted_password_is_asked_for_again(start):
    """A server that refused the answer refuses it on every retry, so it
    is forgotten: wrong, refused and coded, asked again, right, done."""
    client = start(configured=False)
    client.answer = {"result": {"password": "not-this-one"}}
    client.request("initialize")

    assert refusal(client.request("filter.list"))["code"] == "auth_failed"
    assert client.prompted == 1

    client.answer = {"result": {"password": PASSWORD}}

    assert "result" in client.request("filter.list")
    assert client.prompted == 2
    assert "result" in client.request("mail.search")
    assert client.prompted == 2


# ----------------------------------------------------------------------------
def test_a_refused_password_from_a_file_is_not_asked_for(start):
    """Only a prompted password is forgotten: asking cannot change one the
    configuration names, so there is no prompt and the refusal stands."""
    client = start(configured="not-the-account-password")
    client.request("initialize")

    with_file = client.request("filter.list")
    again = client.request("filter.list")

    assert refusal(with_file)["code"] == "auth_failed"
    assert refusal(again)["code"] == "auth_failed"
    assert client.prompted == 0


# ----------------------------------------------------------------------------
def test_a_reply_to_the_prompt_that_does_not_parse_is_declined_at_once(start):
    """Held, it would leave both sides waiting on each other. It is
    answered as a bad line, the request is refused as declined, and the
    next request asks again."""
    client = start(configured=False)
    client.request("initialize")
    client.send({"jsonrpc": "2.0", "id": "list", "method": "filter.list"})
    prompt = client.receive()

    client.send_line(
        b'{"jsonrpc": "2.0", "id": "%s", "result": {"password": "x"\n'
        % prompt["id"].encode()
    )

    assert client.receive()["error"]["code"] == -32700
    assert refusal(client.until("list"))["code"] == "password_declined"

    client.answer = {"result": {"password": PASSWORD}}

    assert "result" in client.request("filter.list")


# ----------------------------------------------------------------------------
def test_an_answer_with_no_password_in_it_is_refused(start):
    client = start(configured=False)
    client.answer = {"result": {"secret": PASSWORD}}
    client.request("initialize")

    assert refusal(client.request("filter.list"))["code"] == (
        "password_declined"
    )


# ----------------------------------------------------------------------------
def test_a_request_sent_while_the_prompt_waits_is_answered_after(start):
    """The client may send before answering; that request is taken in
    turn, once the one that asked has been answered."""
    client = start(configured=False)
    client.request("initialize")
    client.send({"jsonrpc": "2.0", "id": "list", "method": "filter.list"})

    prompt = client.receive()

    assert prompt["method"] == "credentials.prompt"
    assert prompt["params"]["prompt"] == f"Password for {USER}: "

    client.send({"jsonrpc": "2.0", "id": "second", "method": "filter.list"})
    client.send(
        {
            "jsonrpc": "2.0",
            "id": prompt["id"],
            "result": {"password": PASSWORD},
        }
    )

    assert "result" in client.until("list")
    assert "result" in client.until("second")


# ############################################################################
# Notifications
# ############################################################################


# ----------------------------------------------------------------------------
def test_protocol_chatter_is_sent_only_when_initialize_asked(start):
    quiet = initialized(start)
    chatty = initialized(start, log=True)

    assert quiet.request("filter.list")["notes"] == []

    notes = chatty.request("filter.list")["notes"]

    assert notes
    assert {note["method"] for note in notes} == {"log"}
    assert {note["params"]["channel"] for note in notes} == {"filter"}


# ----------------------------------------------------------------------------
def test_a_server_alert_is_sent_always_and_once_per_session(start):
    client = initialized(start, alert="Mailbox is 95% full")

    first = client.request("mail.search")
    second = client.request("mail.search")
    alerts = [n for n in first["notes"] if n["method"] == "server.alert"]

    assert [note["params"]["document"]["alert"] for note in alerts] == [
        {"channel": "mail", "kind": "alert", "text": "Mailbox is 95% full"}
    ]
    assert alerts[0]["params"]["request"] == first["id"]
    assert second["notes"] == []


# ############################################################################
# The method set
# ############################################################################


# The CLI's commands the API offers no method for, each with its reason.
# Every other command has one: a command added to the CLI later fails the
# test below until it gets a method or a line here.
NOT_IN_THE_API = {
    "help": "the CLI's help for its own command line; a client learns what "
    "it can call from initialize's capabilities and this method set",
}


# A step of a command that comes before its plan, and that plan: a read for
# a client to fill a form from. The CLI shows the same facts in its dry run.
READ_BEFORE_A_PLAN = {"mail.reply.start": "mail.reply.plan"}


# ----------------------------------------------------------------------------
def test_every_command_method_is_a_command_of_the_cli():
    """A method's name is its CLI command path, dotted, so the API and the
    help name an operation alike (ADR 0008); a write command is a plan and
    an execute. Every command has a method unless ``NOT_IN_THE_API`` says
    why not; red for a command with neither, or one with both."""
    commands = set(command_parsers())
    named = set(server.METHODS) - server.PROTOCOL_METHODS
    paths = {
        name.removesuffix(".plan").removesuffix(".execute").replace(".", " ")
        for name in named - set(READ_BEFORE_A_PLAN)
    }

    assert named
    assert paths <= commands
    assert commands - paths == set(NOT_IN_THE_API)
    assert not paths & set(NOT_IN_THE_API)

    for name, plan in READ_BEFORE_A_PLAN.items():
        assert name in named
        assert plan in named
        assert name.rpartition(".")[0] == plan.removesuffix(".plan")

    for name in named:
        if name.endswith(".plan"):
            assert name.removesuffix(".plan") + ".execute" in named

        if name.endswith(".execute"):
            assert name.removesuffix(".execute") + ".plan" in named


# ----------------------------------------------------------------------------
def test_the_api_takes_the_cli_connection_settings_but_the_inline_password():
    """Started with what a user would give ``mailctl``; ``--password`` is
    the one left out, as visible in the process list."""

    def options(parser) -> set[str]:
        return {
            option
            for action in parser._actions
            for option in action.option_strings
        }

    cli_side = options(
        cli.connection_parser(
            engine.capabilities_for(Config()), reports.wording(Config())
        )
    )
    api_side = {
        option
        for group in server.build_parser()._action_groups
        if group.title == "connection"
        for action in group._group_actions
        for option in action.option_strings
    }

    assert api_side == cli_side - {"-p", "--password"}


# ############################################################################
# Parameters the API refuses as parameters
# ############################################################################


# ----------------------------------------------------------------------------
def test_malformed_parameters_are_refused_as_parameters(start):
    """Each was an internal error once: an action the CLI refuses by name
    given as a list, and a filter document holding a password, which the
    parser had wrapped."""
    client = initialized(start)

    as_list = add_plan(client, actions={"redirect": [1]})["error"]
    with_password = client.request(
        "mail.search", {"filter": {**GITHUB_FILTER, "password": SENTINEL}}
    )["error"]

    assert as_list == {
        "code": -32602,
        "message": "'redirect' must be a string",
    }
    assert with_password["code"] == -32602
    assert SENTINEL not in with_password["message"]


# ----------------------------------------------------------------------------
def test_every_refusal_of_a_parameter_value_carries_a_code(start):
    client = initialized(start)

    unsubscribed = add_plan(client, subscribe=False)
    unsorted = client.request("mail.search", {"sort": {"key": "colour"}})

    assert refusal(unsubscribed)["code"] == "subscribe_needs_create"
    assert refusal(unsorted)["code"] == "unknown_sort_key"


# ############################################################################
# The mail group's last two
# ############################################################################


# ----------------------------------------------------------------------------
def test_mail_mark_plans_then_marks_once_on_the_mail_half_only(start):
    """Red if the plan writes, if execute sends more than the one write
    the plan shows, if the rules half is opened, which ``mail mark``
    never does, or if the id runs twice."""
    client = initialized(start)
    planned = client.request(
        "mail.mark.plan", {"uids": [1, 2], "read": True, "flagged": False}
    )["result"]

    assert planned["document"]["plan"] == {
        "command": "mail mark",
        "changes": True,
        "folder": "INBOX",
        "uidvalidity": planned["document"]["plan"]["uidvalidity"],
        "set": ["\\Seen"],
        "clear": ["\\Flagged"],
        "messages": [
            {"uid": 1, "flags": [], "set": ["\\Seen"], "clear": []},
            {"uid": 2, "flags": [], "set": ["\\Seen"], "clear": []},
        ],
    }
    assert "imap_writes" not in client.read_state()

    done = client.request(
        "mail.mark.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]
    again = client.request(
        "mail.mark.execute", {"plan_id": planned["plan_id"]}
    )

    assert done == {
        "command": "mail mark",
        "folder": "INBOX",
        "added": 2,
        "removed": 0,
    }
    # The double records what IMAPClient is handed: the flag as bytes.
    assert client.read_state()["imap_writes"] == [
        ["add_flags", [1, 2], [repr(b"\\Seen")]]
    ]
    assert refusal(again)["code"] == "plan_unknown"
    assert "sieve_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_mark_refuses_a_folder_renumbered_since_the_plan(start):
    """#204 at execute, through the API: red if the UIDs are marked after
    the folder's UIDVALIDITY changed, whatever the plan read."""
    client = initialized(start)
    plan_id = client.request("mail.mark.plan", {"uids": [1], "read": True})[
        "result"
    ]["plan_id"]

    state = client.read_state()
    state["uidvalidity"] = {"INBOX": 7}
    client.write_state(state)

    # As in the filter.apply case: a folder is renumbered only while this
    # connection holds another selected.
    assert "result" in client.request("mail.search", {"folder": "INBOX.Lists"})

    error = refusal(client.request("mail.mark.execute", {"plan_id": plan_id}))

    assert error["code"] == "uidvalidity_changed"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_mark_refuses_a_pin_the_folder_no_longer_has(start):
    client = initialized(start)
    error = refusal(
        client.request(
            "mail.mark.plan", {"uids": [1], "read": True, "uidvalidity": 9}
        )
    )

    assert error["code"] == "uidvalidity_changed"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_move_plans_then_moves_the_one_message_once(start):
    """#547: red if the plan writes, if execute sends more than the one
    MOVE, if the rules half is opened, or if the id runs twice."""
    client = initialized(start)
    planned = client.request(
        "mail.move.plan", {"uid": 2, "destination": "Lists"}
    )["result"]
    plan = planned["document"]["plan"]

    assert plan["command"] == "mail move"
    assert plan["changes"] is True
    assert (plan["folder"], plan["destination"]) == ("INBOX", "INBOX.Lists")
    assert plan["uidvalidity"] is not None
    assert plan["message"]["uid"] == 2
    assert "imap_writes" not in client.read_state()

    done = client.request(
        "mail.move.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]
    again = client.request(
        "mail.move.execute", {"plan_id": planned["plan_id"]}
    )

    assert done == {
        "command": "mail move",
        "folder": "INBOX",
        "destination": "INBOX.Lists",
        "uid": 2,
        "moved": 1,
    }
    assert client.read_state()["imap_writes"] == [["move", [2], "INBOX.Lists"]]
    assert refusal(again)["code"] == "plan_unknown"
    assert "sieve_connects" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("uids", [[2, 1], [2]], ids=["two", "one"])
def test_mail_move_plans_then_moves_a_group_once(start, uids):
    """#647: red if the plan writes, if execute sends more than one MOVE,
    if the id runs twice, or if a group of one is answered as ``uid`` is,
    so a client would have two shapes to read."""
    client = initialized(start)
    planned = client.request(
        "mail.move.plan", {"uids": uids, "destination": "Lists"}
    )["result"]
    plan = planned["document"]["plan"]

    assert set(plan) == {
        "command",
        "changes",
        "folder",
        "uidvalidity",
        "destination",
        "count",
        "messages",
    }
    assert (plan["command"], plan["changes"]) == ("mail move", True)
    assert (plan["folder"], plan["destination"]) == ("INBOX", "INBOX.Lists")
    assert plan["count"] == len(uids)
    assert [item["uid"] for item in plan["messages"]] == uids
    assert "imap_writes" not in client.read_state()

    execute = ("mail.move.execute", {"plan_id": planned["plan_id"]})
    done = client.request(*execute)["result"]["result"]

    assert done == {
        "command": "mail move",
        "folder": "INBOX",
        "destination": "INBOX.Lists",
        "uids": uids,
        "moved": len(uids),
    }
    assert client.read_state()["imap_writes"] == [
        ["move", uids, "INBOX.Lists"]
    ]
    assert refusal(client.request(*execute))["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("params", "code", "fields"),
    [
        pytest.param({"uids": []}, "no_uids", {}, id="none"),
        pytest.param(
            {"uids": [1, 99]},
            "no_such_message",
            {"folder": "INBOX", "uids": [99]},
            id="one-missing",
        ),
        pytest.param(
            {"uids": [1, 2], "max_messages": 1},
            "max_messages",
            {"count": 2, "limit": 1},
            id="over-ceiling",
        ),
        pytest.param(
            {"uid": 1, "max_messages": 0},
            "max_messages",
            {"count": 1, "limit": 0},
            id="one-over-ceiling",
        ),
        pytest.param(
            {"uids": [1, 2], "destination": "INBOX"},
            "move_same_folder",
            {"folder": "INBOX", "uids": [1, 2]},
            id="same-folder",
        ),
        pytest.param(
            {"uids": [1, 2], "destination": "Nowhere"},
            "no_such_folder",
            {"operation": "folder list"},
            id="no-folder",
        ),
    ],
)
def test_mail_move_refuses_the_whole_group(start, params, code, fields):
    client = initialized(start)
    error = refusal(
        client.request("mail.move.plan", {"destination": "Lists", **params})
    )

    assert error["code"] == code
    assert fields.items() <= error["fields"].items()
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
PARENT_ONLY = {"INBOX.Money": "\\Noselect"}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("mail.move.plan", {"uid": 1, "destination": "Money"}),
        ("mail.move.plan", {"uids": [1, 2], "destination": "Money"}),
        ("folder.subscribe.plan", {"folder": "Money"}),
        (
            "filter.apply.plan",
            {"filter": GITHUB_FILTER, "actions": {"move_to": "Money"}},
        ),
    ],
)
def test_a_target_that_only_holds_folders_is_refused(start, method, params):
    """#711: red if it is planned, or a client cannot tell from the code
    and fields that creating the folder is the way out."""
    client = initialized(start, marked=PARENT_ONLY)
    error = refusal(client.request(method, params))

    assert error["code"] == "folder_parent_only"
    assert error["fields"] == {
        "folder": "INBOX.Money",
        "operation": "folder create",
        "arguments": ["INBOX.Money"],
    }
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_folder_create_makes_a_parent_able_to_hold_mail(start):
    """#711: red if the parent is planned as already there, or the plan
    does not say what it is now."""
    client = initialized(start, marked=PARENT_ONLY)
    result = client.request("folder.create.plan", {"folder": "Money"})[
        "result"
    ]
    plan = result["document"]["plan"]

    assert plan["changes"] is True
    assert plan["folder"]["status"] == "create"
    assert plan["folder"]["parent_only"] is True

    client.request("folder.create.execute", {"plan_id": result["plan_id"]})
    writes = [write[0] for write in client.read_state()["imap_writes"]]

    assert writes == ["create_folder", "subscribe_folder"]


# ----------------------------------------------------------------------------
def test_a_group_move_that_stops_part_way_names_each_uid(start):
    """#647: red if a client cannot tell from the error which messages
    moved, which may have, and which were never sent."""
    uids = list(range(1, 601))
    client = initialized(start, messages={str(uid): BOSS_MAIL for uid in uids})
    planned = client.request(
        "mail.move.plan",
        {"uids": uids, "destination": "Lists", "max_messages": 600},
    )["result"]

    state = client.read_state()
    state["move_fails"] = 300
    client.write_state(state)

    error = refusal(
        client.request("mail.move.execute", {"plan_id": planned["plan_id"]})
    )

    assert error["code"] == "partial_execution"
    assert error["fields"] == {
        "done": uids[:250],
        "failed": uids[250:500],
        "left": uids[500:],
    }


# A folder the server marks as holding deleted mail.
TRASH = {"Bin": "\\Trash"}


# ----------------------------------------------------------------------------
def test_mail_delete_plans_then_moves_the_messages_to_trash_once(start):
    """#548: red if the plan writes, if execute sends more than the one
    MOVE or an expunge, or if the id runs twice."""
    client = initialized(start, marked=TRASH)
    planned = client.request("mail.delete.plan", {"uids": [2, 1]})["result"]
    plan = planned["document"]["plan"]

    assert plan["command"] == "mail delete"
    assert (plan["folder"], plan["destination"]) == ("INBOX", "Bin")
    assert (plan["discard"], plan["in_trash"]) == (False, False)
    assert plan["count"] == 2
    assert [item["uid"] for item in plan["messages"]] == [2, 1]
    assert "imap_writes" not in client.read_state()

    execute = ("mail.delete.execute", {"plan_id": planned["plan_id"]})
    done = client.request(*execute)["result"]["result"]

    assert done == {
        "command": "mail delete",
        "folder": "INBOX",
        "destination": "Bin",
        "uids": [2, 1],
        "moved": 2,
        "deleted": 0,
    }
    assert client.read_state()["imap_writes"] == [["move", [2, 1], "Bin"]]
    assert refusal(client.request(*execute))["code"] == "plan_unknown"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("params", "in_trash"),
    [
        pytest.param({"discard": True}, False, id="asked"),
        pytest.param({"folder": "Bin"}, True, id="in-trash"),
    ],
)
def test_mail_delete_for_good_expunges_only_the_messages_named(
    start, params, in_trash
):
    client = initialized(start, marked=TRASH)
    planned = client.request("mail.delete.plan", {"uids": [2], **params})[
        "result"
    ]
    plan = planned["document"]["plan"]

    assert (plan["discard"], plan["destination"]) == (True, "")
    assert plan["in_trash"] is in_trash

    done = client.request(
        "mail.delete.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]

    assert (done["moved"], done["deleted"]) == (0, 1)
    assert client.read_state()["imap_writes"] == [
        ["add_flags", [2], [repr(b"\\Deleted")]],
        ["uid_expunge", [2]],
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("marked", "params", "code"),
    [
        pytest.param({}, {"uids": [1]}, "no_trash_folder", id="no-trash"),
        pytest.param(
            TRASH,
            {"uids": [1], "folder": "Bin", "discard": False},
            "move_same_folder",
            id="trash-in-trash",
        ),
        pytest.param(
            TRASH, {"uids": [1, 99]}, "no_such_message", id="one-missing"
        ),
        pytest.param(
            TRASH,
            {"uids": [1, 2], "max_messages": 1},
            "max_messages",
            id="over-ceiling",
        ),
        pytest.param(TRASH, {"uids": []}, "no_uids", id="none"),
    ],
)
def test_mail_delete_refuses_the_whole_plan(start, marked, params, code):
    client = initialized(start, marked=marked)

    assert refusal(client.request("mail.delete.plan", params))["code"] == code
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("mail.move", {"uid": 1, "destination": "INBOX.Lists"}),
        ("mail.move", {"uids": [1, 2], "destination": "INBOX.Lists"}),
        ("mail.delete", {"uids": [1]}),
        ("mail.delete", {"uids": [1], "discard": True}),
    ],
)
def test_mail_move_and_delete_refuse_a_folder_renumbered_since_the_plan(
    start, method, params
):
    """#547 at execute: red if the message is moved or deleted after the
    folder's UIDVALIDITY changed, whatever the plan read."""
    client = initialized(start, marked=TRASH)
    plan_id = client.request(f"{method}.plan", params)["result"]["plan_id"]

    state = client.read_state()
    state["uidvalidity"] = {"INBOX": 7}
    client.write_state(state)

    # A folder is renumbered only while this connection holds another
    # selected, as in the mail.mark case.
    assert "result" in client.request("mail.search", {"folder": "INBOX.Lists"})

    error = refusal(client.request(f"{method}.execute", {"plan_id": plan_id}))

    assert error["code"] == "uidvalidity_changed"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("mail.move.plan", {"uid": 1, "destination": "INBOX.Lists"}),
        ("mail.move.plan", {"uids": [1, 2], "destination": "INBOX.Lists"}),
        ("mail.delete.plan", {"uids": [1]}),
    ],
)
def test_mail_move_and_delete_refuse_a_pin_the_folder_no_longer_has(
    start, method, params
):
    client = initialized(start, marked=TRASH)
    error = refusal(client.request(method, {**params, "uidvalidity": 9}))

    assert error["code"] == "uidvalidity_changed"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_move_refuses_a_destination_that_does_not_exist(start):
    client = initialized(start)
    error = refusal(
        client.request("mail.move.plan", {"uid": 1, "destination": "Nowhere"})
    )

    assert error["code"] == "no_such_folder"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_mark_that_changes_nothing_is_planned_and_not_carried_out(start):
    client = initialized(start)
    planned = client.request("mail.mark.plan", {"uids": [1], "read": False})[
        "result"
    ]

    assert planned["document"]["plan"]["changes"] is False

    error = refusal(
        client.request("mail.mark.execute", {"plan_id": planned["plan_id"]})
    )

    assert error["code"] == "nothing_to_change"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_mark_refuses_what_the_cli_refuses(start):
    """Red if a mark with nothing to set reaches the server, if a UID the
    folder does not hold marks the rest, or if a keyword that is a system
    flag or two words is taken."""
    client = initialized(start)
    asks = [
        ({"uids": [1]}, "nothing to mark"),
        ({"uids": [1, 99], "read": True}, "no message with uid 99"),
        ({"uids": [1], "keywords": ["\\Deleted"]}, "is a system flag"),
        ({"uids": [1], "keywords": ["two words"]}, "cannot be a keyword"),
        (
            {"uids": [1], "keywords": ["$X"], "no_keywords": ["$X"]},
            "cannot both set and clear",
        ),
        ({"uids": [], "read": True}, "at least one message UID"),
        ({"uids": [0], "read": True}, "start at 1"),
    ]

    for params, words in asks:
        assert (
            words
            in refusal(client.request("mail.mark.plan", params))["message"]
        ), params

    assert refusal(client.request("mail.mark.plan", {"uids": [1]}))[
        "code"
    ] == ("no_marks")
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_senders_counts_the_mail_by_sender_on_the_mail_half_only(start):
    """Red if a sender is miscounted or its unread lost, if a filter does
    not narrow what is counted, if ``top`` keeps other than that many
    rows, or if the rules half is opened."""
    client = initialized(start)
    counted = client.request("mail.senders", {"top": None})["result"]
    busiest = client.request("mail.senders", {"top": 1})["result"]
    domains = client.request("mail.senders", {"by": "domain"})["result"]
    narrowed = client.request("mail.senders", {"filter": GITHUB_FILTER})[
        "result"
    ]

    assert {
        key: counted[key] for key in ("folder", "by", "messages", "unread")
    } == {"folder": "INBOX", "by": "address", "messages": 2, "unread": 2}
    assert counted["groups"] == len(counted["senders"]) == 2
    assert {row["key"] for row in counted["senders"]} == {
        "noreply@github.com",
        "boss@example.com",
    }
    assert all(
        row["unread"] == row["total"] == 1 for row in counted["senders"]
    )
    assert [row["key"] for row in domains["senders"]] == [
        "example.com",
        "github.com",
    ]
    assert len(busiest["senders"]) == 1
    assert busiest["groups"] == 2
    assert [row["key"] for row in narrowed["senders"]] == [
        "noreply@github.com"
    ]
    assert "sieve_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_mail_senders_refuses_what_the_cli_refuses(start):
    """Red if a count over its ceiling reads any header, if a top of 0 is
    taken (the CLI's 0 for every row is the API's null), or an unknown
    grouping."""
    client = initialized(start)

    over = refusal(client.request("mail.senders", {"max_messages": 1}))
    zero = refusal(client.request("mail.senders", {"top": 0}))
    grouping = refusal(client.request("mail.senders", {"by": "colour"}))

    assert "1" in over["message"]
    assert zero["code"] == "at_least_one"
    assert zero["fields"] == {"setting": "top", "value": 0}
    assert "cannot group senders by 'colour'" in grouping["message"]


# ############################################################################
# The server group
# ############################################################################


# ----------------------------------------------------------------------------
def test_server_test_reports_both_halves_and_where_each_setting_came_from(
    start,
):
    """Red if a half is not opened, as ``server test`` opens both, if the
    report says other than what each double holds, or if a setting's
    source is lost."""
    client = initialized(
        start, scripts={"managesieve": ROUNDCUBE, "other": "keep;\n"}
    )
    report = client.request("server.test")["result"]["test"]

    assert report["provider"] == "mxroute"
    assert [item["name"] for item in report["settings"]] == [
        "provider",
        "host",
        "user",
        "source_folder",
    ]
    assert report["settings"][2] == {
        "name": "user",
        "value": USER,
        "source": {
            "kind": "environment",
            "name": "MAILCTL_USER",
            "path": None,
        },
    }
    assert report["password"] == {
        "state": "set",
        "source": {
            "kind": "environment",
            "name": "MAILCTL_PASSWORD_FILE",
            "path": None,
        },
    }
    assert report["rules"]["active"] == "managesieve"
    assert report["rules"]["others"] == ["other"]
    assert {item["name"] for item in report["rules"]["extensions"]} >= {
        "fileinto",
        "imap4flags",
    }
    assert report["mail"]["delimiter"] == "."
    assert report["mail"]["folders"] == 3
    assert report["mail"]["unsubscribed"] == ["INBOX.spam"]
    # Neither double names its software as a server module knows it.
    assert report["unrecognised"] == ["filter", "mail"]
    assert report["baseline"] is None
    assert report["notes"]

    state = client.read_state()

    assert state["sieve_connects"] >= 1
    assert state["imap_connects"] >= 1


# ----------------------------------------------------------------------------
def test_config_test_reports_the_settings_the_mail_half_and_a_connection(
    start,
):
    """#440: ``server.test``'s settings and mail parts, unchanged, and the
    rule half as connected and nothing more. Red if a part differs from
    ``server.test``'s, if the rule half's detail, the notes, or the
    baseline leak in, or if the rule half is not opened."""
    client = initialized(start, scripts={"managesieve": ROUNDCUBE})
    report = client.request("config.test")["result"]["test"]
    state = client.read_state()
    full = client.request("server.test")["result"]["test"]
    shared = ["provider", "sources", "settings", "password", "connection"]

    assert sorted(report) == sorted([*shared, "mail", "rules"])
    assert {key: report[key] for key in shared} == {
        key: full[key] for key in shared
    }
    assert report["mail"] == full["mail"]
    assert report["rules"] == {"connected": True}
    assert state["sieve_connects"] >= 1
    assert state["imap_connects"] >= 1


# ----------------------------------------------------------------------------
def test_config_test_is_refused_as_server_test_is_when_a_half_fails(start):
    """A rule half that cannot be reached is an error, coded as
    ``server.test``'s is, never a document saying it connected."""
    client = initialized(start)
    state = client.read_state()
    state["unreachable"] = True
    client.write_state(state)

    config = refusal(client.request("config.test"))
    server = refusal(client.request("server.test"))

    assert config["code"] == server["code"] == "connection_failed"
    assert config["fields"] == server["fields"]


# ----------------------------------------------------------------------------
def partial(client: ChildClient) -> dict:
    """``config.test`` with ``partial``: its ``test``, which no failure of
    a server may turn into an error."""
    response = client.request("config.test", {"partial": True})

    assert "result" in response, response

    return response["result"]["test"]


MAIL_AT = {"host": "mail.example.com", "port": 993}
FILTER_AT = {"host": "mail.example.com", "port": 4190}
UP = {"connected": True, "tried": True, "error": None}
NOT_TRIED = {"connected": False, "tried": False, "error": None}

# The parts of the document that need no connection.
SETUP = ["provider", "sources", "settings", "password", "connection"]


# ----------------------------------------------------------------------------
def test_a_partial_check_with_both_servers_up_adds_to_the_plain_one(start):
    """#608: red if ``partial`` drops or changes a key of the document the
    check answers without it."""
    client = initialized(start)
    report = partial(client)
    plain = client.request("config.test")["result"]["test"]

    assert report == {
        **plain,
        "password": {**plain["password"], "error": None},
        "mail": {"address": MAIL_AT, **UP, **plain["mail"]},
        "rules": {"address": FILTER_AT, **UP},
    }
    assert plain["rules"] == {"connected": True}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", [True, "tls"])
@pytest.mark.parametrize("only", ["rules", "mail", None])
def test_a_partial_check_reports_each_server_on_its_own(start, only, how):
    """#608: red if a server that fails takes the settings or the other
    server's answer with it, or if one that failed reads as connected."""
    client = initialized(start)
    plain = client.request("config.test")["result"]["test"]

    down = initialized(
        start, unreachable=how, **({} if only is None else {"only": only})
    )
    report = partial(down)

    assert {key: report[key] for key in SETUP} == {
        key: plain[key] for key in SETUP
    } | {"password": {**plain["password"], "error": None}}

    for half, at in (("mail", MAIL_AT), ("rules", FILTER_AT)):
        assert report[half]["address"] == at

        if only not in (half, None):
            assert report[half]["connected"] is True
            assert report[half]["error"] is None

            continue

        assert set(report[half]) == {"address", "connected", "tried", "error"}
        assert report[half]["connected"] is False
        assert report[half]["tried"] is True

        error = report[half]["error"]

        assert error["code"] == (
            "tls_failed" if how == "tls" else "connection_failed"
        )
        assert f"{at['host']}:{at['port']}" in error["message"]

    if only == "rules":
        assert report["mail"]["folders"] == 3


# ----------------------------------------------------------------------------
def test_a_partial_check_gives_the_error_the_refusal_would(start):
    """Red if the error in the document differs from the refusal's, its
    advice in ``fields`` included."""
    client = initialized(start, unreachable=True, only="rules")
    refused = refusal(client.request("config.test"))

    assert partial(client)["rules"]["error"] == refused
    assert refused["fields"]["advice"] == "try_setting"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refuses", [["mail"], ["rules"], ["mail", "rules"]])
def test_a_partial_check_reports_a_refused_login(start, refuses):
    """#608: each server is asked, and neither the document nor stderr
    holds the password it was asked with."""
    client = initialized(
        start, "--debug", password=SENTINEL, log=True, refuses=refuses
    )
    response = client.request("config.test", {"partial": True})
    report = response["result"]["test"]

    for half in ("mail", "rules"):
        error = report[half]["error"]

        assert report[half]["connected"] is (half not in refuses)
        assert (error and error["code"]) == (
            "auth_failed" if half in refuses else None
        )

    assert client.read_state()["logins"] == 2
    assert SENTINEL not in json.dumps(response)

    client.request("shutdown")

    assert SENTINEL.encode() not in client.close()[1]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("refuses", [["mail"], ["rules"]])
def test_a_partial_check_asks_again_for_a_password_a_server_refused(
    start, refuses
):
    """A mistyped password must not be kept for the next request, though
    nothing was refused; and one request asks once for both servers."""
    client = initialized(
        start, configured=False, password=SENTINEL, refuses=refuses
    )
    client.answer = {"result": {"password": SENTINEL}}
    first = client.request("config.test", {"partial": True})
    asked = client.prompted
    second = client.request("config.test", {"partial": True})

    assert (asked, client.prompted) == (1, 2)
    assert first["result"]["test"]["password"] == {
        "state": "set",
        "source": {"kind": "prompt", "name": None, "path": None},
        "error": None,
    }
    assert SENTINEL not in json.dumps([first, second])


# ----------------------------------------------------------------------------
def test_a_partial_check_asks_once_for_a_password_declined(start):
    """Red if a declined password is asked for again for the second server,
    or either server is said to have been tried."""
    client = initialized(start, configured=False)
    response = client.request("config.test", {"partial": True})
    report = response["result"]["test"]

    assert client.prompted == 1
    assert report["password"]["state"] == "not usable"
    assert report["password"]["error"]["code"] == "password_declined"
    assert report["mail"] == {"address": MAIL_AT, **NOT_TRIED}
    assert report["rules"] == {"address": FILTER_AT, **NOT_TRIED}
    assert report["settings"]
    assert client.read_state().get("logins", 0) == 0


# ----------------------------------------------------------------------------
def test_a_partial_check_asks_a_mail_server_already_connected(start):
    """The folder list and the capabilities are kept from the login, so red
    if a second check answers from those for a server that has gone."""
    client = initialized(start)

    assert partial(client)["mail"]["connected"] is True

    client.write_state(
        {**client.read_state(), "unreachable": True, "only": "mail"}
    )
    report = partial(client)

    assert report["mail"]["connected"] is False
    assert report["mail"]["error"]["code"] == "connection_failed"


# ----------------------------------------------------------------------------
def test_a_partial_check_never_shows_a_password_it_cannot_send(start):
    """The mail login sends ASCII only, and the character it stops at is one
    of the password's."""
    secret = f"{SENTINEL}-\u00e9"
    client = initialized(start, configured=False, password=secret)
    client.answer = {"result": {"password": secret}}
    response = client.request("config.test", {"partial": True})
    report = response["result"]["test"]

    assert report["mail"]["error"]["code"] == "credentials_not_ascii"
    assert report["rules"]["connected"] is True
    assert SENTINEL not in json.dumps(response)
    assert "\\u00e9" not in json.dumps(response)


# ----------------------------------------------------------------------------
def test_a_partial_check_never_shows_a_failing_command_s_output(
    start, tmp_path
):
    """The command prints the password, then fails."""
    helper = tmp_path / "helper"
    helper.write_text(
        f"#!/bin/sh\necho {SENTINEL}\necho {SENTINEL} >&2\nexit 3\n"
    )
    helper.chmod(0o700)
    client = initialized(start, "--password-cmd", str(helper))
    response = client.request("config.test", {"partial": True})
    report = response["result"]["test"]

    assert report["password"]["error"]["code"] == "password_command_failed"
    assert report["mail"]["tried"] is report["rules"]["tried"] is False
    assert SENTINEL not in json.dumps(response)


# ----------------------------------------------------------------------------
def test_a_partial_check_reports_a_password_file_it_cannot_read(
    start, tmp_path
):
    """The source says which setting named the file; the file, which does
    not exist, is named nowhere (#663)."""
    missing = tmp_path / "no-such-password"
    client = initialized(start, "--password-file", str(missing))
    report = partial(client)

    assert report["password"]["error"]["code"] == "password_file_unreadable"
    assert "no-such-password" not in json.dumps(report)
    assert report["password"]["source"] == {
        "kind": "flag",
        "name": "--password-file",
        "path": None,
    }
    assert report["mail"]["tried"] is report["rules"]["tried"] is False


# ----------------------------------------------------------------------------
def test_a_partial_check_reports_a_password_file_of_an_unknown_user(start):
    """#591. Red if the whole check is refused, with no code."""
    client = initialized(start, "--password-file", f"~{SENTINEL}/pw")
    report = partial(client)

    assert report["password"]["error"]["code"] == "password_file_unreadable"
    assert SENTINEL not in json.dumps(report)


# ----------------------------------------------------------------------------
def test_server_test_reports_a_baseline_it_cannot_compare_and_goes_on(
    start,
):
    """The CLI's test neither fails nor stops over a baseline; red if the
    API's refuses, or says nothing of why it could not compare."""
    client = initialized(start)
    path = baseline_file()
    path.parent.mkdir(parents=True)
    path.write_text("not json\n", encoding="utf-8")

    report = client.request("server.test")["result"]["test"]

    assert report["baseline"]["checked"] is False
    assert "not JSON" in report["baseline"]["error"]["message"]


# ----------------------------------------------------------------------------
def test_server_probe_returns_the_probe_document_from_both_halves(start):
    """The document ``server probe --json`` prints. Red if a half is
    missing from it or left unopened."""
    client = initialized(start)
    probe = client.request("server.probe")["result"]

    assert probe["version"] == reports.PROBE_VERSION
    assert probe["provider"] == "mxroute"
    assert probe["rules"]["active_rule_set"] == "managesieve"
    assert probe["mail"]["delimiter"] == "."
    assert probe["mail"]["capabilities"]

    state = client.read_state()

    assert state["sieve_connects"] >= 1
    assert state["imap_connects"] >= 1


# ----------------------------------------------------------------------------
def test_server_probe_report_is_redacted_for_filing(start):
    """Neither double names software a server module knows, so mailctl
    recognises neither. Red if the report is missing, or if the address,
    its parts, the host, a folder, or a filter set's name reaches it."""
    client = initialized(start)
    report = client.request("server.probe", {"report": True})["result"][
        "report"
    ]

    assert report["unrecognised"] == ["ManageSieve", "IMAP"]
    assert report["title"].startswith("Unrecognised server:")

    for secret in (USER, "example.com", "mail.example.com", "Lists"):
        assert secret not in report["body"], secret

    assert "managesieve" not in report["body"].replace("ManageSieve", "")


# ----------------------------------------------------------------------------
def baseline_file() -> Path:
    """Where the baseline for the test's host is written."""
    home = Path(os.environ["XDG_CONFIG_HOME"])

    return home / "mailctl" / "baselines" / "mail.example.com.json"


# ----------------------------------------------------------------------------
def test_server_baseline_save_plans_then_writes_the_file_once(start):
    """Red if the plan writes the file, if execute writes other than what
    was planned or readably by anyone else, if a half is left unopened,
    or if the id runs twice. The second plan shows the first save."""
    client = initialized(start)
    path = baseline_file()
    planned = client.request("server.baseline.save.plan")["result"]
    plan = planned["document"]["plan"]

    assert plan["command"] == "server baseline save"
    assert plan["path"] == str(path)
    assert plan["previous_taken"] is None
    assert plan["diff"] is None
    assert not path.exists()

    done = client.request(
        "server.baseline.save.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]
    again = client.request(
        "server.baseline.save.execute", {"plan_id": planned["plan_id"]}
    )

    assert done == {
        "command": "server baseline save",
        "host": "mail.example.com",
        "path": str(path),
        "taken": plan["taken"],
    }
    assert path.stat().st_mode & 0o777 == 0o600
    assert refusal(again)["code"] == "plan_unknown"

    state = client.read_state()

    assert state["sieve_connects"] >= 1
    assert state["imap_connects"] >= 1

    second = client.request("server.baseline.save.plan")["result"]["document"]

    assert second["plan"]["previous_taken"] == plan["taken"]
    assert second["plan"]["drift"] == []
    assert isinstance(second["plan"]["diff"], str)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("saved_first", [False, True])
def test_server_baseline_save_refuses_a_file_changed_since_the_plan(
    start, saved_first
):
    """A plan can wait; a save made meanwhile, by another client or for
    another account, must not be overwritten by one that never saw it.
    Red if execute writes, whether the file was new or not."""
    client = initialized(start)

    if saved_first:
        first = client.request("server.baseline.save.plan")["result"]
        client.request(
            "server.baseline.save.execute", {"plan_id": first["plan_id"]}
        )

    plan_id = client.request("server.baseline.save.plan")["result"]["plan_id"]
    path = baseline_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("someone else's save\n", encoding="utf-8")

    error = refusal(
        client.request("server.baseline.save.execute", {"plan_id": plan_id})
    )

    assert error["code"] == "baseline_changed"
    assert error["fields"] == {"operation": "server baseline save"}
    assert path.read_text(encoding="utf-8") == "someone else's save\n"


# ----------------------------------------------------------------------------
def test_server_baseline_show_and_check_read_the_saved_baseline(start):
    """Red if ``show`` returns other than the file as stored or opens a
    connection, which it never does, or if ``check`` finds drift in an
    unchanged account."""
    client = initialized(start)
    plan_id = client.request("server.baseline.save.plan")["result"]["plan_id"]
    client.request("server.baseline.save.execute", {"plan_id": plan_id})

    # A second process on a fresh state file, so its logins are its own.
    other = initialized(start)
    shown = other.request("server.baseline.show")["result"]

    assert shown == json.loads(baseline_file().read_text(encoding="utf-8"))
    assert USER in shown["accounts"]
    assert other.read_state().get("logins", 0) == 0

    checked = other.request("server.baseline.check")["result"]

    assert checked["version"] == json_output.DRIFT_VERSION
    assert checked["host"] == "mail.example.com"
    assert checked["drift"] == []
    assert checked["serious"] == checked["informational"] == 0


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method", ["server.baseline.show", "server.baseline.check"]
)
def test_server_baseline_read_with_none_saved_is_refused_with_its_code(
    start, method
):
    client = initialized(start)
    error = refusal(client.request(method))

    assert error["code"] == "no_baseline"
    assert error["fields"] == {"operation": "server baseline save"}

    if method == "server.baseline.show":
        assert client.read_state().get("logins", 0) == 0


# ----------------------------------------------------------------------------
def test_the_server_group_never_sends_the_password(start):
    """Each describes the servers and the account; red if the password,
    given through the prompt, reaches any of their documents, events,
    or ``--debug``'s output."""
    client = start("--debug", password=SENTINEL, configured=False)
    client.answer = {"result": {"password": SENTINEL}}
    client.request("initialize", {"log": True})

    for method, params in [
        ("server.test", None),
        ("config.test", None),
        ("server.probe", None),
        ("server.probe", {"report": True}),
        ("server.baseline.check", None),
    ]:
        client.request(method, params)

    plan_id = client.request("server.baseline.save.plan")["result"]["plan_id"]
    client.request("server.baseline.save.execute", {"plan_id": plan_id})

    for method in ("server.baseline.show", "server.baseline.check"):
        assert "result" in client.request(method), method

    client.request("shutdown")
    code, stderr = client.close()

    assert code == 0
    assert client.prompted == 1
    assert stderr, "--debug wrote no traceback, so stderr proves nothing"
    assert SENTINEL not in baseline_file().read_text(encoding="utf-8")
    nowhere(client, stderr, SENTINEL)


# ############################################################################
# The config group
# ############################################################################


# ----------------------------------------------------------------------------
def old_config_dir() -> tuple[Path, Path]:
    """The old directory, holding a config file and a backup, and the new
    one it moves to."""
    home = Path(os.environ["XDG_CONFIG_HOME"])
    old = home / "mxfilter"
    (old / "backups").mkdir(parents=True)
    (old / "config.toml").write_text(
        f'backup_dir = "{old / "backups"}"\n'
        f'password_cmd = "echo {SENTINEL}"\n',
        encoding="utf-8",
    )
    (old / "backups" / "one.sieve").write_text("keep;\n", encoding="utf-8")
    (old / "backups" / "one.sieve").chmod(0o600)

    return old, home / "mailctl"


# ----------------------------------------------------------------------------
def test_config_migrate_plans_then_moves_the_old_directory_once(start):
    """Red if the plan moves anything, if execute loses a file's mode or
    leaves the old directory, if a step is not sent as it lands, if a
    connection is opened, which ``config migrate`` never needs, if the id
    runs twice, or if the result does not say that what moved is read by
    a process started after it. The old config.toml's password command
    holds the sentinel, and no plan, event, or result may carry it."""
    old, new = old_config_dir()
    client = initialized(start, "--debug")
    planned = client.request("config.migrate.plan")["result"]
    plan = planned["document"]["plan"]

    assert plan["changes"] is True
    assert plan["old"] == str(old)
    assert plan["new"] == str(new)
    assert {entry["path"] for entry in plan["entries"]} == {
        "backups",
        "backups/one.sieve",
        "config.toml",
    }
    assert plan["references"] == [
        {
            "key": "backup_dir",
            "old": str(old / "backups"),
            "new": str(new / "backups"),
        }
    ]
    assert old.is_dir()

    response = client.request(
        "config.migrate.execute", {"plan_id": planned["plan_id"]}
    )
    again = client.request(
        "config.migrate.execute", {"plan_id": planned["plan_id"]}
    )
    kinds = [event["kind"] for event in events(response)]

    assert response["result"]["result"] == {
        "command": "config migrate",
        "old": str(old),
        "new": str(new),
        "restart": True,
    }
    assert kinds.count("file_moved") == 2
    assert kinds[-2:] == ["reference_rewritten", "old_dir_removed"]
    assert not old.exists()
    assert (new / "backups" / "one.sieve").stat().st_mode & 0o777 == 0o600
    assert str(new / "backups") in (new / "config.toml").read_text(
        encoding="utf-8"
    )
    assert refusal(again)["code"] == "plan_unknown"
    assert client.read_state().get("logins", 0) == 0

    assert_sentinel_absent(client)


# ----------------------------------------------------------------------------
def test_config_migrate_with_no_old_directory_is_not_carried_out(start):
    client = initialized(start)
    planned = client.request("config.migrate.plan")["result"]

    assert planned["document"]["plan"]["changes"] is False
    assert planned["document"]["plan"]["old"] is None

    error = refusal(
        client.request(
            "config.migrate.execute", {"plan_id": planned["plan_id"]}
        )
    )

    assert error["code"] == "nothing_to_change"


# ----------------------------------------------------------------------------
def test_config_migrate_refuses_to_overwrite_what_is_at_the_destination(
    start,
):
    """Red if a plan that would overwrite a file is offered at all: the
    CLI refuses it before asking, and so does the API, naming each."""
    old, new = old_config_dir()
    (new / "backups").mkdir(parents=True)
    (new / "backups" / "one.sieve").write_text("mine\n", encoding="utf-8")

    client = initialized(start)
    error = refusal(client.request("config.migrate.plan"))

    assert error["code"] == "migration_conflict"
    assert error["fields"] == {
        "conflicts": [str(new / "backups" / "one.sieve")]
    }
    assert (old / "backups" / "one.sieve").exists()
    assert (new / "backups" / "one.sieve").read_text(encoding="utf-8") == (
        "mine\n"
    )


# ----------------------------------------------------------------------------
def tree(root: Path) -> list[str]:
    """Every path under ``root``, relative to it, sorted."""
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


# ----------------------------------------------------------------------------
def test_config_migrate_refuses_a_plan_a_new_file_now_clashes_with(start):
    """Red if execute starts moving before it finds that a destination
    appeared after the plan: it would make the new directory's
    subdirectories, move the files sorted before the clash, refuse
    uncoded at it, and leave the old directory half-moved."""
    home = Path(os.environ["XDG_CONFIG_HOME"])
    old, new = home / "mxfilter", home / "mailctl"
    (old / "backups").mkdir(parents=True)

    for name in ("a.txt", "backups/one.sieve", "config.toml", "z.txt"):
        (old / name).write_text(f"{name}\n", encoding="utf-8")

    before = tree(old)
    client = initialized(start)
    planned = client.request("config.migrate.plan")["result"]

    new.mkdir()
    (new / "z.txt").write_text("mine\n", encoding="utf-8")

    response = client.request(
        "config.migrate.execute", {"plan_id": planned["plan_id"]}
    )
    error = refusal(response)

    assert error["code"] == "migration_changed"
    assert error["fields"] == {"operation": "config migrate"}
    assert events(response) == []
    assert tree(old) == before
    assert tree(new) == ["z.txt"]
    assert (new / "z.txt").read_text(encoding="utf-8") == "mine\n"


# ----------------------------------------------------------------------------
def test_config_migrate_refuses_a_plan_a_baseline_saved_since_clashes_with(
    start,
):
    """Red if a baseline saved in the same session, between the plan and
    its execute, is met only by the move: it is refused uncoded, and the
    baseline has made the new directory, so the old one's config.toml is
    stranded with nothing left to report it. Refused coded, before
    anything moves, it can be planned again and the clash shown."""
    home = Path(os.environ["XDG_CONFIG_HOME"])
    old = home / "mxfilter"
    (old / "baselines").mkdir(parents=True)
    (old / "baselines" / "mail.example.com.json").write_text(
        "{}\n", encoding="utf-8"
    )
    (old / "config.toml").write_text('host = "x"\n', encoding="utf-8")

    before = tree(old)
    client = initialized(start)
    planned = client.request("config.migrate.plan")["result"]
    save = client.request("server.baseline.save.plan")["result"]
    client.request(
        "server.baseline.save.execute", {"plan_id": save["plan_id"]}
    )

    response = client.request(
        "config.migrate.execute", {"plan_id": planned["plan_id"]}
    )
    error = refusal(response)

    assert error["code"] == "migration_changed"
    assert events(response) == []
    assert tree(old) == before
    assert tree(home / "mailctl") == [
        "baselines",
        "baselines/mail.example.com.json",
    ]


# ----------------------------------------------------------------------------
def test_config_migrate_never_expands_a_variable_into_a_config_path(
    start, monkeypatch
):
    """Red if a config.toml path that reaches the old directory through a
    variable is rewritten by expanding it: the variable's value -- here
    the sentinel -- would be sent as the reference's new value and
    written into the file. It is refused, naming only the key."""
    old, _new = old_config_dir()
    monkeypatch.setenv("MAILCTL_TEST_PW", f"{old}/{SENTINEL}")
    toml = old / "config.toml"
    toml.write_text('password_file = "$MAILCTL_TEST_PW"\n', encoding="utf-8")

    client = initialized(start, "--debug")
    error = refusal(client.request("config.migrate.plan"))

    assert error["code"] == "migration_reference_unrewritable"
    assert error["fields"] == {
        "key": "password_file",
        "operation": "config migrate",
    }
    assert toml.read_text(encoding="utf-8") == (
        'password_file = "$MAILCTL_TEST_PW"\n'
    )

    assert_sentinel_absent(client)


# ############################################################################
# Every refusal is coded (#331)
# ############################################################################


# ----------------------------------------------------------------------------
def test_each_refusal_the_utilities_make_reaches_the_client_coded(
    start, tmp_path
):
    """Red if any of these comes back uncoded, under another code, or
    without the fields a client needs: a client branches on the code,
    never on the message (ADR 0008)."""
    taken = tmp_path / "taken.sieve"
    taken.write_text("kept\n", encoding="utf-8")
    not_text = tmp_path / "latin1.sieve"
    not_text.write_bytes(b"# caf\xe9\n")
    client = initialized(start, uidvalidity={"INBOX.spam": None})
    asks = [
        (
            "mail.mark.plan",
            {"uids": [1], "keywords": ["\\Deleted"]},
            "keyword_system_flag",
            {"keyword": "\\Deleted"},
        ),
        (
            "mail.mark.plan",
            {"uids": [1], "keywords": ["two words"]},
            "keyword_invalid",
            {"keyword": "two words"},
        ),
        (
            "mail.mark.plan",
            {"uids": [1], "keywords": ["$X"], "no_keywords": ["$X"]},
            "flag_set_and_cleared",
            {"flags": ["$X"]},
        ),
        ("mail.mark.plan", {"uids": [], "read": True}, "no_uids", {}),
        (
            "mail.mark.plan",
            {"uids": [0], "read": True},
            "uid_below_one",
            {"uid": 0},
        ),
        (
            "mail.mark.plan",
            {"uids": [1, 99], "read": True},
            "no_such_message",
            {"folder": "INBOX", "uids": [99]},
        ),
        (
            "mail.mark.plan",
            {"uids": [1], "read": True, "uidvalidity": 0},
            "uidvalidity_out_of_range",
            {"uidvalidity": 0},
        ),
        ("mail.view", {"uid": 0}, "uid_below_one", {"uid": 0}),
        (
            "mail.view",
            {"uid": 99},
            "no_such_message",
            {"folder": "INBOX", "uids": [99]},
        ),
        (
            "mail.search",
            {"like": {"uid": 0}},
            "uid_below_one",
            {"uid": 0},
        ),
        (
            "mail.search",
            {"like": {"uid": 99}},
            "no_such_message",
            {"folder": "INBOX", "uids": [99]},
        ),
        (
            "mail.search",
            {"like": {"uid": 99}, "build_filter": True},
            "no_such_message",
            {"folder": "INBOX", "uids": [99]},
        ),
        (
            "mail.view",
            {"uid": 1, "folder": "INBOX.spam", "uidvalidity": 7},
            "no_uidvalidity",
            {"folder": "INBOX.spam"},
        ),
        (
            "mail.search",
            {"filter": GITHUB_FILTER, "raw": "ALL"},
            "criteria_and_raw",
            {},
        ),
        ("mail.search", {"limit": 0}, "limit_below_one", {"limit": 0}),
        (
            "mail.senders",
            {"by": "colour"},
            "unknown_grouping",
            {"grouping": "colour"},
        ),
        (
            "folder.rename.plan",
            {"old": "INBOX.Lists", "new": "INBOX.Lists"},
            "rename_same_name",
            {"folder": "INBOX.Lists"},
        ),
        (
            "folder.rename.plan",
            {"old": "INBOX.Lists", "new": "INBOX.Lists.A"},
            "rename_into_itself",
            {"folder": "INBOX.Lists"},
        ),
        (
            "folder.rename.plan",
            {"old": "INBOX.Lists", "new": "INBOX.spam"},
            "folder_exists",
            {"folder": "INBOX.spam"},
        ),
        (
            "folder.rename.plan",
            {"old": "INBOX.Lists", "new": "INBOX.SPAM"},
            "folder_case_variant",
            {"variants": ["INBOX.spam"]},
        ),
        (
            "folder.create.plan",
            {"folder": "INBOX.lists"},
            "folder_case_variant",
            {"variants": ["INBOX.Lists"]},
        ),
        (
            "filter.rename.plan",
            {"name": "keep-boss", "new_name": " "},
            "filter_name_empty",
            {},
        ),
        (
            "filter.optimize.plan",
            {"skip": ["colour"]},
            "unknown_kind",
            {"unknown": ["colour"]},
        ),
        (
            "filterset.backup",
            {"output": str(taken), "dry_run": True},
            "backup_exists",
            {"path": str(taken)},
        ),
        (
            "filterset.backup",
            {"output": str(taken)},
            "backup_exists",
            {"path": str(taken)},
        ),
        (
            "filterset.backup",
            {"output": str(taken / "under-a-file.sieve")},
            "file_unwritable",
            {"path": str(taken / "under-a-file.sieve")},
        ),
        (
            "filterset.restore.plan",
            {"file": str(tmp_path / "absent")},
            "backup_unreadable",
            {"path": str(tmp_path / "absent")},
        ),
        (
            "filterset.restore.plan",
            {"file": str(not_text)},
            "backup_unreadable",
            {"path": str(not_text)},
        ),
    ]

    for method, params, code, fields in asks:
        error = refusal(client.request(method, params))

        assert error["code"] == code, (method, params, error)
        assert error.get("fields", {}).items() >= fields.items(), (
            method,
            params,
            error,
        )

    assert taken.read_text(encoding="utf-8") == "kept\n"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_an_empty_filter_set_to_edit_reaches_the_client_coded(start):
    client = initialized(start, scripts={"managesieve": ""})
    error = refusal(client.request("filter.remove.plan", {"name": "x"}))

    assert error["code"] == "filterset_empty"
    assert error["fields"] == {"filterset": "managesieve"}


# ----------------------------------------------------------------------------
def test_no_active_filter_set_to_show_reaches_the_client_coded(start):
    client = initialized(start, active=None)

    assert (
        refusal(client.request("filterset.show"))["code"]
        == "filterset_unnamed"
    )


# ----------------------------------------------------------------------------
def test_a_baseline_that_cannot_be_read_is_refused_coded(start):
    """Red if a baseline path that is not a file comes back uncoded."""
    baseline_file().mkdir(parents=True)
    unreadable = refusal(initialized(start).request("server.baseline.show"))

    assert unreadable["code"] == "baseline_read_failed"
    assert unreadable["fields"] == {"path": str(baseline_file())}


# ----------------------------------------------------------------------------
def test_a_host_that_cannot_name_a_baseline_is_refused_coded(start):
    client = initialized(start, "--host", "mail_example.com")
    error = refusal(client.request("server.baseline.show"))

    assert error["code"] == "baseline_host_invalid"
    assert error["fields"] == {"host": "mail_example.com"}


# ############################################################################
# Cancelling a request in flight (#280)
# ############################################################################

# A filter no message meets, so a search under it with a limit of one reads
# the folder a message at a time -- one exchange each -- and never stops on
# a match.
NOBODY_FILTER = {
    "version": 1,
    "criteria": {
        "match": "all",
        "compare": "contains",
        "terms": [{"header": "From", "value": "nobody@example.invalid"}],
    },
}

THREE_MESSAGES = {"1": GITHUB_MAIL, "2": BOSS_MAIL, "3": GITHUB_MAIL}

CANCELLED = {
    "code": -32800,
    "message": "the request was cancelled; nothing on the server was changed",
    "data": {"written": False},
}


# ----------------------------------------------------------------------------
def post(client: ChildClient, method: str, params: dict | None = None) -> int:
    """Send a request without waiting for its answer; return its id."""
    client._next += 1
    message: dict = {"jsonrpc": "2.0", "id": client._next, "method": method}

    if params is not None:
        message["params"] = params

    client.send(message)

    return client._next


# ----------------------------------------------------------------------------
def cancel(client: ChildClient, ident: object) -> None:
    client.send(
        {
            "jsonrpc": "2.0",
            "method": "$/cancelRequest",
            "params": {"id": ident},
        }
    )


# ----------------------------------------------------------------------------
def wait_held(client: ChildClient, count: int) -> list[str]:
    """Wait until ``count`` of the doubles' calls have held, so the request
    making them is known to be mid-way; return what held."""
    deadline = time.monotonic() + TIMEOUT

    while True:
        try:
            held = client.read_state().get("held", [])

        except json.JSONDecodeError:
            # Read while the child was writing it.
            held = []

        if len(held) >= count:
            return held

        assert time.monotonic() < deadline, "the request never held"
        time.sleep(0.01)


# ----------------------------------------------------------------------------
def unhold(client: ChildClient) -> None:
    """Clear what is left of ``hold``, between requests."""
    state = client.read_state()
    state["hold"] = {}
    client.write_state(state)


# ----------------------------------------------------------------------------
def test_a_long_search_cancelled_mid_way_stops_and_the_session_goes_on(start):
    """Held on its first page of three, the search is cancelled; the second
    page is never fetched, and the answer says nothing was sent. The next
    request on the same session works. Red if the cancel is read only once
    the request ends (the search finishes with a result), or if a page
    after the cancel is fetched (``held`` grows)."""
    client = initialized(start, messages=THREE_MESSAGES, hold={"fetch": 3})
    search = post(client, "mail.search", {"filter": NOBODY_FILTER, "limit": 1})

    wait_held(client, 1)
    cancel(client, search)
    response = client.until(search)

    assert response["error"] == CANCELLED
    assert client.read_state()["held"] == ["fetch"]

    unhold(client)
    viewed = client.request("mail.view", {"uid": 1})

    assert viewed["result"]["message"]["uid"] == 1
    assert client.request("shutdown")["result"] is None
    assert client.close()[0] == 0


# ----------------------------------------------------------------------------
def test_requests_sent_while_one_runs_are_answered_after_it_in_order(start):
    """A request read while the search runs waits its turn: the search is
    answered first, cancelled, then the request. Red if reading ahead
    answers out of order, or drops what it read."""
    client = initialized(start, messages=THREE_MESSAGES, hold={"fetch": 2})
    search = post(client, "mail.search", {"filter": NOBODY_FILTER, "limit": 1})

    wait_held(client, 1)
    listing = post(client, "filter.list")
    wait_held(client, 2)
    cancel(client, search)

    first = client.until(search)

    assert first["error"] == CANCELLED
    assert not [note for note in first["notes"] if "method" not in note]

    second = client.until(listing)

    assert [item["name"] for item in second["result"]["filters"]] == [
        "keep-boss"
    ]


# ----------------------------------------------------------------------------
def test_a_request_cancelled_while_it_waits_its_turn_never_runs(start):
    """The search it waited behind runs to its end; it is answered
    cancelled in its turn and has not touched the rules half. Red if a
    cancel for a request not yet started is ignored."""
    client = initialized(start, messages=THREE_MESSAGES, hold={"fetch": 2})
    search = post(client, "mail.search", {"filter": NOBODY_FILTER, "limit": 1})

    wait_held(client, 1)
    listing = post(client, "filter.list")
    wait_held(client, 2)
    cancel(client, listing)

    assert client.until(search)["result"]["messages"] == []
    assert client.until(listing)["error"] == CANCELLED
    assert client.read_state().get("sieve_connects", 0) == 0


# ----------------------------------------------------------------------------
def test_a_cancel_for_an_id_not_in_hand_is_ignored(start):
    """An unknown id, a finished one, and a cancel naming no id: none is
    answered, and the session goes on, a request reusing the finished id
    included. Sent as a request, a cancel waits its turn like any other
    and is answered with null. Red if any of them is answered, or is kept
    to stop a later request."""
    client = initialized(start)
    finished = client.request("filter.list")

    cancel(client, 999)
    cancel(client, "nobody")
    cancel(client, finished["id"])
    cancel(client, True)
    client.send({"jsonrpc": "2.0", "method": "$/cancelRequest"})

    listed = client.request("filter.list")

    assert "result" in listed
    assert listed["notes"] == []

    client.send(
        {"jsonrpc": "2.0", "id": finished["id"], "method": "filter.list"}
    )

    assert "result" in client.until(finished["id"])
    assert client.request("$/cancelRequest", {"id": 999})["result"] is None


# ----------------------------------------------------------------------------
def test_a_cancel_before_an_executes_first_write_sends_nothing(start):
    """Held on its re-read of the filter set, the execute is cancelled: no
    filter set is stored, the answer says nothing was sent, and the plan
    is used up, as a failed one is. A new plan then runs. Red if the
    execute stores after the cancel, or keeps the plan."""
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]
    state = client.read_state()
    state["hold"] = {"getscript_bytes": 1}
    client.write_state(state)

    execute = post(client, "filter.add.execute", {"plan_id": plan_id})

    wait_held(client, 1)
    cancel(client, execute)
    error = client.until(execute)["error"]

    # The re-read is followed by the backup before the next exchange.
    assert Path(error["data"].pop("backup")).is_file()
    assert error == CANCELLED

    state = client.read_state()

    assert "stored" not in state
    assert state["scripts"]["managesieve"] == ROUNDCUBE

    again = client.request("filter.add.execute", {"plan_id": plan_id})

    assert refusal(again)["code"] == "plan_unknown"

    fresh = add_plan(client)["result"]["plan_id"]
    done = client.request("filter.add.execute", {"plan_id": fresh})

    assert "result" in done, done
    assert client.read_state()["stored"] == ["managesieve"]


# ----------------------------------------------------------------------------
def test_a_cancel_after_the_backup_names_it_and_stores_nothing(
    start, tmp_path
):
    """Held while the server checks the new filter set -- the backup on
    disk, the text sent, nothing stored -- the execute is cancelled before
    its first write. The answer says nothing on the server changed and
    names the backup, which holds the filter set as it was. Red if the
    cancel's data leaves the backup out, or the execute stores after the
    cancel."""
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]
    state = client.read_state()
    state["hold"] = {"checkscript": 1}
    client.write_state(state)

    execute = post(client, "filter.add.execute", {"plan_id": plan_id})

    wait_held(client, 1)
    cancel(client, execute)
    response = client.until(execute)
    error = response["error"]
    backup = Path(error["data"].pop("backup"))

    assert error == CANCELLED
    assert backup.parent == tmp_path / "backups"
    assert backup.read_bytes() == ROUNDCUBE.encode()
    assert events(response)[-1] == {
        "kind": "filterset_backed_up",
        "filterset": "managesieve",
        "path": str(backup),
    }
    assert "stored" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_cancel_after_an_executes_first_write_lets_it_finish(start):
    """Held while the filter set is being stored, the execute is cancelled
    too late: it runs to its end and is answered with its result, which
    says it was sent. Red if the cancel stops it mid-way, or answers it
    as cancelled once something was sent."""
    client = initialized(start)
    plan_id = add_plan(client)["result"]["plan_id"]
    state = client.read_state()
    state["hold"] = {"putscript": 1}
    client.write_state(state)

    execute = post(client, "filter.add.execute", {"plan_id": plan_id})

    wait_held(client, 1)
    cancel(client, execute)
    response = client.until(execute)

    assert "result" in response, response
    assert response["result"]["result"]["filter"] == "github"
    assert events(response)[-1]["kind"] == "filterset_uploaded"
    assert client.read_state()["stored"] == ["managesieve"]
    assert "github" in client.read_state()["scripts"]["managesieve"]
    assert "result" in client.request("filter.list")


# ----------------------------------------------------------------------------
def test_a_cancel_after_the_passs_first_write_lets_the_whole_pass_finish(
    start,
):
    """Held while it creates its folder, its first write, the pass is
    cancelled too late: the folder is subscribed and the mail moved, and
    the reply is the whole pass's counts. The move is not stopped between
    its batches either, being one write. Red if a cancel after the first
    write stops what follows it."""
    client = initialized(start)
    plan_id = apply_plan(
        client, actions={"move_to": "INBOX.New"}, create_folder=True
    )["result"]["plan_id"]
    state = client.read_state()
    state["hold"] = {"create_folder": 1}
    client.write_state(state)

    execute = post(client, "filter.apply.execute", {"plan_id": plan_id})

    wait_held(client, 1)
    cancel(client, execute)
    response = client.until(execute)
    writes = [write[0] for write in client.read_state()["imap_writes"]]

    assert response["result"]["result"]["moved"] == 1
    assert writes == ["create_folder", "subscribe_folder", "move"]


# ----------------------------------------------------------------------------
def test_a_cancel_while_the_password_is_asked_ends_the_wait(start):
    """The client need not answer a prompt for a request it cancelled: the
    wait ends, nothing has logged in, and the answer says nothing was
    sent. An answer to the old prompt sent later answers nothing; the next
    request asks again and logs in. The password is nowhere on stdout or
    stderr. Red if the cancel waits behind the prompt (the test times
    out), or the late answer is taken as a request."""
    client = start("--debug", password=SENTINEL, configured=False)
    client.request("initialize")
    search = post(client, "mail.search", {"filter": GITHUB_FILTER})
    prompt = client.receive()

    assert prompt["method"] == "credentials.prompt"

    cancel(client, search)
    response = client.until(search)

    assert response["error"] == CANCELLED
    assert client.read_state().get("logins", 0) == 0

    client.send(
        {
            "jsonrpc": "2.0",
            "id": prompt["id"],
            "result": {"password": SENTINEL},
        }
    )
    client.answer = {"result": {"password": SENTINEL}}
    viewed = client.request("mail.view", {"uid": 1})

    assert viewed["result"]["message"]["uid"] == 1
    assert client.prompted == 1
    assert client.read_state()["logins"] == 1

    client.request("shutdown")
    code, stderr = client.close()

    assert code == 0
    nowhere(client, stderr, SENTINEL)


# ----------------------------------------------------------------------------
def open_imap(client: ChildClient) -> int:
    """How many IMAP connections the double holds open."""
    state = client.read_state()

    return state.get("imap_opened", 0) - state.get("imap_closed", 0)


# ----------------------------------------------------------------------------
def test_a_cancel_while_the_password_is_asked_closes_the_connection(start):
    """The IMAP connection is made before the password is asked for, so a
    cancel during the prompt leaves one open with nobody logged in. It is
    closed as the request stops; the next request connects afresh, asks
    again, and logs in on one connection. Red if the cancelled half's
    socket is left open until the session ends (two open after the next
    request, one after the cancel)."""
    client = start(password=SENTINEL, configured=False)
    client.request("initialize")
    search = post(client, "mail.search", {"filter": GITHUB_FILTER})

    assert client.receive()["method"] == "credentials.prompt"
    assert open_imap(client) == 1

    cancel(client, search)

    assert client.until(search)["error"] == CANCELLED
    assert client.read_state()["imap_opened"] == 1
    assert open_imap(client) == 0

    client.answer = {"result": {"password": SENTINEL}}
    viewed = client.request("mail.view", {"uid": 1})

    assert viewed["result"]["message"]["uid"] == 1
    assert client.prompted == 1
    assert client.read_state()["logins"] == 1
    assert open_imap(client) == 1

    client.request("shutdown")
    code, stderr = client.close()

    assert code == 0
    assert open_imap(client) == 0
    nowhere(client, stderr, SENTINEL)


# ----------------------------------------------------------------------------
def test_a_password_command_gets_no_input_and_the_client_is_still_heard(
    start, tmp_path, monkeypatch
):
    """The password command runs while the client's next request is on
    the way. Reading its stdin, it must meet the end at once rather than
    the client's pipe, and that request is answered after the login. Red
    if the command inherits the API's stdin: it finds a pipe that stays
    open with nothing for it, gives up, and the login is refused."""
    helper = tmp_path / "password-helper.py"
    helper.write_text(
        "import select, sys\n"
        "ready, _, _ = select.select([sys.stdin], [], [], 2)\n"
        "if not ready:\n"
        "    sys.exit(4)\n"
        "if sys.stdin.read():\n"
        "    sys.exit(3)\n"
        f"print({PASSWORD!r})\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAILCTL_PASSWORD_CMD", f"{sys.executable} {helper}")
    client = start(configured=False)
    client.request("initialize")

    viewing = post(client, "mail.view", {"uid": 1})
    listing = post(client, "filter.list")

    assert client.until(viewing)["result"]["message"]["uid"] == 1
    assert "result" in client.until(listing)
    assert client.read_state()["logins"] == 2
    assert client.prompted == 0


# ############################################################################
# filter.apply over several folders (#511)
# ############################################################################


# ----------------------------------------------------------------------------
def test_filter_apply_plans_several_folders_and_moves_from_each(start):
    """Red if a folder's plan is missing, the total is not their sum, or
    the execute moves from a folder the plan did not name."""
    client = initialized(start)
    result = apply_plan(client, folders=["INBOX", "spam"])["result"]
    plan = result["document"]["plan"]

    assert [item["source"] for item in plan["sources"]] == [
        "INBOX",
        "INBOX.spam",
    ]
    assert plan["count"] == 2
    assert plan["left_out"] == []
    assert "mail" not in plan
    assert "imap_writes" not in client.read_state()

    response = client.request(
        "filter.apply.execute", {"plan_id": result["plan_id"]}
    )
    done = response["result"]["result"]

    assert done["moved"] == 2
    assert [(item["source"], item["moved"]) for item in done["sources"]] == [
        ("INBOX", 1),
        ("INBOX.spam", 1),
    ]
    assert [write[0] for write in client.read_state()["imap_writes"]] == [
        "move",
        "move",
    ]


# ----------------------------------------------------------------------------
def test_filter_apply_over_all_folders_names_the_folders_left_out(start):
    """The destination, and the host's own spam folder (#584)."""
    client = initialized(start)
    plan = apply_plan(client, all_folders=True)["result"]["document"]["plan"]

    assert [item["source"] for item in plan["sources"]] == ["INBOX"]
    assert plan["left_out"] == [
        {"folder": "INBOX.Lists", "reason": "destination"},
        {"folder": "INBOX.spam", "reason": "junk"},
    ]


# ----------------------------------------------------------------------------
def test_filter_apply_holds_several_folders_to_one_ceiling(start):
    """One match in each of two folders, a ceiling of one: over it."""
    client = initialized(start)
    result = apply_plan(client, folders=["INBOX", "spam"], max_messages=1)[
        "result"
    ]

    assert result["document"]["plan"]["over_limit"] is True

    error = refusal(
        client.request("filter.apply.execute", {"plan_id": result["plan_id"]})
    )

    assert error["code"] == "max_messages"
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "extra",
    [
        pytest.param({"folder": "INBOX", "folders": ["spam"]}, id="both"),
        pytest.param({"folder": "INBOX", "all_folders": True}, id="all"),
        pytest.param({"folders": []}, id="empty"),
    ],
)
def test_filter_apply_takes_one_way_of_naming_its_folders(start, extra):
    client = initialized(start)

    assert apply_plan(client, **extra)["error"]["code"] == -32602


# ----------------------------------------------------------------------------
def test_filter_apply_by_name_moves_what_the_filter_files_and_discards(start):
    """#731: ``fileinto`` with ``discard`` is ``fileinto`` (RFC 5228
    section 4.4). Red if the mail is deleted."""
    script = (
        'require ["fileinto"];\n# rule:[both]\n'
        'if header :contains "from" "noreply@github.com" '
        '{ fileinto "INBOX.Lists"; discard; }\n'
    )
    client = initialized(start, scripts={"managesieve": script})
    plan = client.request("filter.apply.plan", {"name": "both"})["result"]
    done = client.request("filter.apply.execute", {"plan_id": plan["plan_id"]})

    assert "result" in done, done
    assert client.read_state()["imap_writes"] == [["move", [1], "INBOX.Lists"]]


# ----------------------------------------------------------------------------
def test_filter_apply_by_name_takes_neither_filter_nor_actions(start):
    """#512: ``name`` stands for both, so either beside it is refused, and
    a name no filter has is refused with the CLI's code."""
    client = initialized(start)

    both = client.request(
        "filter.apply.plan",
        {"name": "x", "filter": GITHUB_FILTER, "actions": {}},
    )
    unknown = client.request("filter.apply.plan", {"name": "no-such-name"})

    assert both["error"]["code"] == -32602
    assert refusal(unknown)["code"] == "no_such_filter"
    assert "imap_writes" not in client.read_state()


# ############################################################################
# mail reply (#539)
# ############################################################################


ALIAS = "sales@example.com"

QUOTE_MAIL = (
    f"Envelope-to: {ALIAS}\r\n"
    "From: Ann Buyer <ann@shop.example>\r\n"
    f"To: {ALIAS}, Bob <bob@shop.example>\r\n"
    "Subject: Quote\r\n"
    "Message-ID: <q1@shop.example>\r\n"
    "\r\n"
    "How much for 40?\r\n"
)

REPLYING: dict[str, Any] = {
    "messages": {"4": QUOTE_MAIL},
    "marked": {"Sent": "\\Sent"},
}

TEXT = "12.00 each, für dich.\n"

NOT_SENT = "Nothing was sent."
MAYBE = "The message may have been sent"


# ----------------------------------------------------------------------------
def reply_plan(client: ChildClient, **extra) -> dict:
    response = client.request(
        "mail.reply.plan", {"uid": 4, "text": TEXT, **extra}
    )

    assert "result" in response, response

    return response["result"]


# ----------------------------------------------------------------------------
def reply(client: ChildClient, **extra) -> dict:
    """The answer to executing a plan made with ``extra``."""
    return client.request(
        "mail.reply.execute",
        {"plan_id": reply_plan(client, **extra)["plan_id"]},
    )


# ----------------------------------------------------------------------------
def change(client: ChildClient, **state) -> None:
    client.write_state({**client.read_state(), **state})


# ----------------------------------------------------------------------------
def test_a_reply_plan_shows_the_whole_reply_and_sends_nothing(start):
    client = initialized(start, **REPLYING)
    plan = reply_plan(client)["document"]["plan"]

    assert plan["command"] == "mail reply"
    assert plan["changes"] is True
    assert (plan["folder"], plan["uid"]) == ("INBOX", 4)
    assert (plan["from"]["address"], plan["from"]["own"]) == (USER, True)
    assert [choice["address"] for choice in plan["from_choices"]] == [
        ALIAS,
        USER,
    ]
    assert plan["to"] == [{"name": "Ann Buyer", "address": "ann@shop.example"}]
    assert plan["cc"] == []
    assert plan["subject"] == "Re: Quote"
    assert plan["body"].startswith(TEXT)
    assert "> How much for 40?" in plan["body"]
    assert plan["copy"] == {"folder": "Sent", "reason": None}
    assert plan["answered"] == {"reason": None}
    assert plan["reply_to_unreadable"] is False
    assert plan["only_to_self"] is False

    state = client.read_state()

    assert "smtp_sent" not in state
    assert "imap_writes" not in state
    assert "sieve_connects" not in state


# ----------------------------------------------------------------------------
def test_a_reply_plan_says_what_a_client_cannot_work_out(start):
    """Red if either caution the CLI prints is missing from the plan."""
    unreadable = QUOTE_MAIL.replace(
        "Subject:", "Reply-To: not an address\r\nSubject:"
    )
    to_self = QUOTE_MAIL.replace("Ann Buyer <ann@shop.example>", USER)
    client = initialized(
        start, **{**REPLYING, "messages": {"4": unreadable, "5": to_self}}
    )

    first = reply_plan(client)["document"]["plan"]
    second = reply_plan(client, uid=5)["document"]["plan"]

    assert first["reply_to_unreadable"] is True
    assert first["only_to_self"] is False
    assert second["reply_to_unreadable"] is False
    assert second["only_to_self"] is True


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("extra", "sender", "cc"),
    [
        ({}, USER, ["bob@shop.example"]),
        ({"as_recipient": True}, ALIAS, ["bob@shop.example"]),
        ({"from": "info@elsewhere.example"}, "info@elsewhere.example", None),
    ],
    ids=["own", "as-recipient", "from"],
)
def test_a_reply_is_sent_once_as_planned(start, extra, sender, cc):
    """Red if the execute builds a message of its own, sends as another
    address, sends twice, or takes the id twice."""
    client = initialized(start, **REPLYING)
    planned = reply_plan(client, to_all=cc is not None, **extra)
    recipients = ["ann@shop.example", *(cc or [])]

    done = client.request(
        "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )
    again = client.request(
        "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )

    assert done["result"]["result"] == {
        "command": "mail reply",
        "folder": "INBOX",
        "uid": 4,
        "from": sender,
        "recipients": recipients,
        "sent": True,
        "copy": {
            "kept": True,
            "folder": "Sent",
            "reason": None,
            "error": None,
        },
        "answered": {"marked": True, "reason": None, "error": None},
    }
    assert events(done) == [{"kind": "message_sent", "recipients": recipients}]
    assert refusal(again)["code"] == "plan_unknown"
    # It would say that of the plan's first use.
    assert "sent" not in again["error"]["data"]

    state = client.read_state()
    ((envelope, to, source),) = state["smtp_sent"]

    assert (envelope, to) == (sender, recipients)
    assert f"From: {sender}\r\n" in source
    assert planned["document"]["plan"]["in_reply_to"] in source
    assert [name for name, *_ in state["imap_writes"]] == [
        "append",
        "add_flags",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({"text": " \n"}, "text_empty"),
        ({"from": SENTINEL}, "address_invalid"),
        ({"uid": 9}, "no_such_message"),
        ({"uid": 0}, "uid_below_one"),
        ({"uidvalidity": 9}, "uidvalidity_changed"),
        ({"uid": 1, "as_recipient": True}, "no_sender"),
        ({"to": [SENTINEL]}, "recipient_unreadable"),
        ({"cc": [f"bob@shop.example, {SENTINEL}"]}, "recipient_unreadable"),
        ({"bcc": [f"b@c.example\r\nX: {SENTINEL}"]}, "recipient_unreadable"),
        ({"headers": [f"X-A={SENTINEL}\r\nBcc: a"]}, "added_header_invalid"),
        ({"headers": [f"X\nBcc: {SENTINEL}=a"]}, "added_header_invalid"),
        ({"headers": [f"Bcc={SENTINEL}"]}, "added_header_invalid"),
        ({"headers": [f"{SENTINEL}=="]}, "added_header_invalid"),
        ({"headers": [f"Content-{SENTINEL}=x"]}, "added_header_invalid"),
        ({"to": []}, "no_recipients"),
        ({"text": "\n", "quote": False}, "text_empty"),
    ],
)
def test_a_reply_plan_refuses_what_the_cli_refuses(start, extra, code):
    client = initialized(
        start,
        **{**REPLYING, "messages": {"1": GITHUB_MAIL, "4": QUOTE_MAIL}},
    )
    response = client.request(
        "mail.reply.plan", {"uid": 4, "text": TEXT, **extra}
    )

    assert refusal(response)["code"] == code
    nowhere(client, b"", SENTINEL)


# ----------------------------------------------------------------------------
def test_bcc_does_not_stand_in_for_whom_a_reply_answers(start):
    """Red if a reply whose original has no author mailctl can read goes to
    Bcc alone. A client that gives an empty ``to`` has chosen that."""
    broken = QUOTE_MAIL.replace("<ann@shop.example>", "<ann at broken>")
    client = initialized(start, **{**REPLYING, "messages": {"4": broken}})
    asked = {"uid": 4, "text": TEXT, "bcc": ["eve@hidden.example"]}

    refused = refusal(client.request("mail.reply.plan", asked))

    assert refused["code"] == "no_recipients"

    planned = client.request("mail.reply.plan", {**asked, "to": []})
    plan = planned["result"]["document"]["plan"]

    assert (plan["to"], plan["cc"]) == ([], [])
    assert [person["address"] for person in plan["bcc"]] == asked["bcc"]


# ----------------------------------------------------------------------------
def test_a_reply_s_text_is_never_read_as_a_path(start, tmp_path):
    """A client gives the text itself, so nothing is opened for it. Red if
    the text names a file and the file's contents are sent."""
    client = initialized(start, **REPLYING)
    path = str(tmp_path / "password")
    plan = reply_plan(client, text=path)["document"]["plan"]

    assert plan["body"].startswith(path + "\n")
    nowhere(client, b"", PASSWORD)


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_refuses_a_reply(start, monkeypatch):
    monkeypatch.setenv("MAILCTL_TEST_DECLINE", "send")
    client = start(**REPLYING)
    offered = client.request("initialize")["result"]["capabilities"]
    response = client.request("mail.reply.plan", {"uid": 4, "text": TEXT})

    assert offered["send"] is False
    assert refusal(response)["code"] == "unsupported"
    assert "imap_connects" not in client.read_state()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("fails", ["sender_refused", "send_refused"])
def test_a_refused_reply_says_nothing_was_sent(start, fails):
    client = initialized(start, smtp_fails=fails, **REPLYING)
    response = reply(client, as_recipient=True)
    error = refusal(response)

    assert error["code"] == fails
    assert response["error"]["data"]["sent"] is False
    assert error["message"] == response["error"]["message"]
    assert NOT_SENT[:-1].lower() in error["message"].lower()
    assert events(response) == []
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_reply_with_no_answer_may_have_been_sent(start):
    client = initialized(start, smtp_fails="unconfirmed", **REPLYING)
    response = reply(client)
    error = refusal(response)

    assert error["code"] == "send_unconfirmed"
    assert response["error"]["data"]["sent"] is None
    assert "may have been sent" in error["message"]
    assert NOT_SENT not in error["message"]
    assert len(client.read_state()["smtp_sent"]) == 1


# ----------------------------------------------------------------------------
def test_an_unforeseen_failure_of_the_send_is_not_a_plain_error(start):
    """Red if a client is told only that something unexpected happened."""
    client = initialized(start, smtp_fails="crash", **REPLYING)
    error = reply(client)["error"]

    assert error["code"] == -32603
    assert error["data"] == {"sent": None}
    assert error["message"].startswith("unexpected ValueError. " + MAYBE)


# ----------------------------------------------------------------------------
def test_a_result_that_cannot_be_written_says_the_message_was_sent(start):
    """Red if a failure after the server has the message reads as one to
    try again."""
    client = initialized(start, result_breaks=True, **REPLYING)
    error = reply(client)["error"]

    assert error["code"] == -32603
    assert error["data"] == {"sent": True}
    assert "The message was sent: do not send it again." in error["message"]


# ----------------------------------------------------------------------------
def test_a_reply_whose_copy_and_mark_fail_is_still_a_result(start):
    """The copy's connection is lost, and the login the mark then needs is
    refused. Red if either makes the answer an error."""
    client = initialized(start, write_drops="append", **REPLYING)
    planned = reply_plan(client)
    change(client, refuses=["mail"])

    result = client.request(
        "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]

    assert result["sent"] is True
    assert result["copy"]["kept"] is None
    assert result["copy"]["reason"] == "append_unconfirmed"
    assert result["copy"]["error"]["code"] == "append_unconfirmed"
    assert result["answered"]["marked"] is False
    assert result["answered"]["error"]["code"] == "answered_failed"
    assert result["answered"]["error"]["fields"] == {"met": "auth_failed"}

    for part in ("copy", "answered"):
        assert result[part]["error"]["message"].startswith(
            "the message was sent, but"
        )


# ----------------------------------------------------------------------------
def test_a_reply_with_no_sent_folder_is_planned_and_done_without_a_copy(start):
    client = initialized(start, **{**REPLYING, "marked": {}})
    planned = reply_plan(client)
    copy = planned["document"]["plan"]["copy"]
    result = client.request(
        "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]

    assert copy == {"folder": None, "reason": "no_sent_folder"}
    assert result["copy"] == {
        "kept": False,
        "folder": None,
        "reason": "no_sent_folder",
        "error": None,
    }


# ----------------------------------------------------------------------------
def test_the_client_hears_of_the_send_before_the_copy_and_cannot_cancel_it(
    start,
):
    """Red if a client whose API process dies during the copy could not
    know the message went, or if a cancel then says nothing changed."""
    client = initialized(start, hold={"append": 1}, **REPLYING)
    planned = reply_plan(client)
    sending = post(
        client, "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )
    first = client.receive()

    assert first["params"]["request"] == sending
    assert first["params"]["document"]["event"]["kind"] == "message_sent"

    cancel(client, sending)
    result = client.until(sending)["result"]["result"]

    assert result["copy"]["kept"] is True
    assert result["answered"]["marked"] is True


# ----------------------------------------------------------------------------
def test_a_reply_cancelled_before_the_send_sends_nothing(start):
    """Red if the message goes, or the answer is not the one every
    cancelled request gets."""
    client = initialized(start, **REPLYING)
    planned = reply_plan(client)
    change(client, hold={"fetch": 2})
    looking = post(client, "mail.search", {"filter": NOBODY_FILTER})

    wait_held(client, 1)
    sending = post(
        client, "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )
    cancel(client, sending)

    client.until(looking)

    assert client.until(sending)["error"] == CANCELLED
    assert "smtp_sent" not in client.read_state()


# ----------------------------------------------------------------------------
def cancel_at_prompt(client: ChildClient, method: str, plan_id: str) -> dict:
    """The answer to an execute cancelled while its login waits for the
    password, which the client then gives all the same."""
    execute = post(client, method, {"plan_id": plan_id})
    prompt = client.receive()

    assert prompt["method"] == "credentials.prompt"
    assert prompt["params"]["request"] == execute

    cancel(client, execute)
    client.send(
        {
            "jsonrpc": "2.0",
            "id": prompt["id"],
            "result": {"password": PASSWORD},
        }
    )

    return client.until(execute)


# ----------------------------------------------------------------------------
def test_a_reply_cancelled_at_its_password_prompt_is_never_sent(start):
    """The sending server refused the password, so the next execute's login
    asks for it. Red if the send counts as begun before that login: the
    cancel is then ignored and the late password sends the reply."""
    client = start(configured=False, refuses=["send"], **REPLYING)
    client.answer = {"result": {"password": PASSWORD}}
    client.request("initialize")

    assert refusal(reply(client))["code"] == "auth_failed"

    change(client, refuses=[])
    planned = reply_plan(client)

    answer = cancel_at_prompt(client, "mail.reply.execute", planned["plan_id"])

    assert answer["error"] == CANCELLED

    # Answered after the late password, so that has been read by now.
    assert "result" in client.request("mail.search")

    state = client.read_state()

    assert "smtp_sent" not in state
    assert "imap_writes" not in state

    # The session still sends: the cancelled login left nothing half open.
    assert reply(client)["result"]["result"]["sent"] is True
    assert len(client.read_state()["smtp_sent"]) == 1
    nowhere(client, b"", PASSWORD)


# ----------------------------------------------------------------------------
def test_a_write_cancelled_at_its_password_prompt_is_never_sent(start):
    """Any write whose login asks, not only a reply's. A drop closes the
    connection between plan and execute, and the login after it is refused,
    so the execute's own login asks. Red as the reply's test is."""
    client = start(configured=False)
    client.answer = {"result": {"password": PASSWORD}}
    client.request("initialize")
    first, second = (
        client.request("folder.create.plan", {"folder": f"INBOX.{name}"})[
            "result"
        ]["plan_id"]
        for name in ("First", "Second")
    )

    change(client, write_drops="create_folder", refuses=["mail"])
    client.request("folder.create.execute", {"plan_id": first})

    assert refusal(client.request("mail.search"))["code"] == "auth_failed"

    change(client, refuses=[])
    before = client.read_state()["imap_writes"]

    answer = cancel_at_prompt(client, "folder.create.execute", second)

    assert answer["error"] == CANCELLED
    assert "result" in client.request("mail.search")
    assert client.read_state()["imap_writes"] == before


# ----------------------------------------------------------------------------
def test_a_client_that_leaves_during_the_send_still_gets_its_copy(start):
    """The event has nobody to read it. Red if that failure ends the
    request before the copy is kept and the original marked."""
    client = initialized(start, client_leaves=True, **REPLYING)
    planned = reply_plan(client)

    post(client, "mail.reply.execute", {"plan_id": planned["plan_id"]})
    client.close()

    state = client.read_state()

    assert len(state["smtp_sent"]) == 1
    assert [name for name, *_ in state["imap_writes"]] == [
        "append",
        "add_flags",
    ]


# ----------------------------------------------------------------------------
def test_a_prompted_password_the_sending_server_refuses_is_asked_for_again(
    start,
):
    """The server that sends refuses it, so nothing was sent; the next try
    asks, and declining then is known to have sent nothing too. Red if the
    refused password is sent again."""
    client = start(configured=False, refuses=["send"], **REPLYING)
    client.answer = {"result": {"password": PASSWORD}}
    client.request("initialize")

    refused = reply(client)

    assert refusal(refused)["code"] == "auth_failed"
    assert refused["error"]["data"]["sent"] is False
    assert client.prompted == 1

    client.answer = {"error": {"code": 1, "message": "no"}}
    declined = reply(client)

    assert client.prompted == 2
    assert refusal(declined)["code"] == "password_declined"
    assert declined["error"]["data"]["sent"] is False
    assert declined["error"]["message"].endswith(NOT_SENT)

    client.answer = {"result": {"password": PASSWORD}}
    change(client, refuses=[])

    assert reply(client)["result"]["result"]["sent"] is True
    assert client.prompted == 3
    nowhere(client, b"", PASSWORD)


# ----------------------------------------------------------------------------
def test_a_prompted_password_refused_after_the_send_is_asked_for_again(start):
    """The refusal is inside a result, so no error carries it. Red if the
    next request sends the refused password again."""
    client = start(configured=False, write_drops="append", **REPLYING)
    client.answer = {"result": {"password": PASSWORD}}
    client.request("initialize")
    planned = reply_plan(client)
    change(client, refuses=["mail"])

    done = client.request(
        "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )["result"]["result"]

    assert done["answered"]["error"]["fields"] == {"met": "auth_failed"}
    assert client.prompted == 1

    change(client, refuses=[])

    assert "result" in client.request("mail.search")
    assert client.prompted == 2


# ----------------------------------------------------------------------------
def test_a_prompt_after_the_send_is_ended_by_declining_not_by_a_cancel(start):
    """The second reply's copy has to log in again, and asks. The reply has
    gone, so the cancel is ignored; declining ends the wait. Red if the
    answer is that of a cancelled request, or any error."""
    client = start(configured=False, **REPLYING)
    client.answer = {"result": {"password": PASSWORD}}
    client.request("initialize")
    first, second = (reply_plan(client)["plan_id"] for _ in range(2))

    change(client, write_drops="append", refuses=["mail"])
    client.request("mail.reply.execute", {"plan_id": first})
    change(client, refuses=[])

    sending = post(client, "mail.reply.execute", {"plan_id": second})

    assert client.receive()["params"]["document"]["event"]["kind"] == (
        "message_sent"
    )

    prompt = client.receive()

    assert prompt["method"] == "credentials.prompt"

    cancel(client, sending)
    declined = {"error": {"code": 1, "message": "no"}}
    client.answer = declined
    client.send({"jsonrpc": "2.0", "id": prompt["id"], **declined})
    result = client.until(sending)["result"]["result"]

    assert result["sent"] is True
    assert result["copy"]["kept"] is False
    assert result["copy"]["error"]["code"] == "copy_not_kept"
    assert result["answered"]["marked"] is False
    assert result["answered"]["error"]["code"] == "answered_failed"

    for part in ("copy", "answered"):
        assert result[part]["error"]["fields"] == {"met": "password_declined"}

    assert len(client.read_state()["smtp_sent"]) == 2


# ----------------------------------------------------------------------------
def test_mail_view_says_which_address_the_message_was_sent_to(start):
    """Red if a client cannot tell an alias from the mailbox's own address,
    or a header's word from a fallback."""
    client = initialized(
        start,
        **{**REPLYING, "messages": {"1": GITHUB_MAIL, "4": QUOTE_MAIL}},
    )

    def sent_to(uid: int) -> list[dict]:
        viewed = client.request("mail.view", {"uid": uid})["result"]

        return viewed["message"]["sent_to"]

    assert sent_to(4) == [
        {"address": ALIAS, "own": False, "header": "Envelope-to"}
    ]
    assert sent_to(1) == [{"address": USER, "own": True, "header": None}]


# ----------------------------------------------------------------------------
def test_a_reply_starts_from_what_the_message_says_and_keeps_no_plan(start):
    """Red if the start makes a plan, uses one up, sends, or changes or
    marks anything."""
    client = initialized(start, **REPLYING)
    waiting = reply_plan(client)["plan_id"]
    response = client.request("mail.reply.start", {"uid": 4})
    begun = response["result"]["reply"]
    ann = [{"name": "Ann Buyer", "address": "ann@shop.example"}]
    choices = begun.pop("from_choices")

    assert set(response["result"]) == {"version", "reply"}
    assert [
        (item["address"], item["own"], item["configured"], item["header"])
        for item in choices
    ] == [(ALIAS, False, False, "Envelope-to"), (USER, True, True, None)]
    assert begun.pop("uidvalidity") is not None
    assert begun == {
        "folder": "INBOX",
        "uid": 4,
        "author": ann,
        "to": ann,
        "others": [{"name": "Bob", "address": "bob@shop.example"}],
        "others_left_out": [{"name": "", "address": ALIAS}],
        "unreadable": [],
        "others_unreadable": [],
        "reply_to_unreadable": False,
        "subject": "Re: Quote",
        "quote": "Ann Buyer wrote:\n> How much for 40?\n",
    }

    state = client.read_state()

    assert "smtp_sent" not in state
    assert "imap_writes" not in state
    assert "result" in client.request(
        "mail.reply.execute", {"plan_id": waiting}
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"uid": 9}, "no_such_message"),
        ({"uid": 0}, "uid_below_one"),
        ({"uid": 4, "uidvalidity": 9}, "uidvalidity_changed"),
    ],
)
def test_a_reply_start_refuses_what_a_view_refuses(start, params, code):
    client = initialized(start, **REPLYING)

    for method in ("mail.reply.start", "mail.view"):
        assert refusal(client.request(method, params))["code"] == code


# ----------------------------------------------------------------------------
def test_a_reply_starts_with_nobody_to_send_it_from_or_to(start):
    """Which the plan refuses; a form is where the user puts it right."""
    nobody = "To: undisclosed-recipients:;\r\n\r\n\r\n"
    client = initialized(
        start,
        *("--user", "mailbox"),
        **{**REPLYING, "messages": {"4": nobody}},
    )
    begun = client.request("mail.reply.start", {"uid": 4})["result"]["reply"]

    assert begun["from_choices"] == begun["to"] == begun["author"] == []
    assert begun["quote"] is None


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_refuses_a_reply_start(start, monkeypatch):
    monkeypatch.setenv("MAILCTL_TEST_DECLINE", "send")
    client = initialized(start, **REPLYING)
    response = client.request("mail.reply.start", {"uid": 4})

    assert refusal(response)["code"] == "unsupported"
    assert "imap_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_reply_written_over_its_quote_is_sent_as_the_client_gave_it(start):
    """What a form does: start, edit, plan, send. Red if the quote is added
    again, or someone the user took out is still written to."""
    client = initialized(start, **REPLYING)
    quote = client.request("mail.reply.start", {"uid": 4})["result"]["reply"][
        "quote"
    ]
    text = f"{TEXT}\n{quote}"
    given = {
        "text": text,
        "quote": False,
        "from": USER,
        "to": ["Cy <cy@shop.example>, dee@shop.example"],
        "cc": [USER],
    }
    planned = reply_plan(client, **given)
    plan = planned["document"]["plan"]
    untouched = client.request(
        "mail.reply.plan", {"uid": 4, **given, "text": f"\n\n{quote}"}
    )

    assert plan["body"] == text
    assert plan["to"][0] == {"name": "Cy", "address": "cy@shop.example"}
    assert [person["address"] for person in plan["cc"]] == [USER]
    assert plan["author"] == [
        {"name": "Ann Buyer", "address": "ann@shop.example"}
    ]
    assert refusal(untouched)["code"] == "text_empty"

    done = client.request(
        "mail.reply.execute", {"plan_id": planned["plan_id"]}
    )

    assert done["result"]["result"]["recipients"] == [
        "cy@shop.example",
        "dee@shop.example",
        USER,
    ]

    ((_, _, source),) = client.read_state()["smtp_sent"]

    assert source.count("> How much for 40?") == 1
    assert "In-Reply-To: <q1@shop.example>" in source


# ----------------------------------------------------------------------------
def test_a_reply_start_reads_the_folder_it_is_given(start):
    """Red if it reads the default folder, which has no message 6."""
    client = initialized(
        start, **REPLYING, mail={"INBOX.Lists": {"6": QUOTE_MAIL}}
    )
    response = client.request(
        "mail.reply.start", {"uid": 6, "folder": "INBOX.Lists"}
    )

    assert response["result"]["reply"]["folder"] == "INBOX.Lists"
    assert response["result"]["reply"]["subject"] == "Re: Quote"
    assert refusal(client.request("mail.reply.start", {"uid": 6}))["code"] == (
        "no_such_message"
    )


# ----------------------------------------------------------------------------
def test_a_reply_to_all_that_changes_to_loses_nobody(start):
    """Red if someone in the original's To or Cc is in none of the plan's
    ``to``, ``cc`` and ``left_out``."""
    source = QUOTE_MAIL.replace(
        "Subject:",
        f"Reply-To: bob@shop.example, {ALIAS}\r\n"
        "Cc: eve@shop.example\r\nSubject:",
    )
    client = initialized(start, **{**REPLYING, "messages": {"4": source}})
    plan = reply_plan(client, to=["ann@shop.example"], to_all=True)[
        "document"
    ]["plan"]

    assert {
        key: [person["address"] for person in plan[key]]
        for key in ("to", "cc", "left_out")
    } == {
        "to": ["ann@shop.example"],
        "cc": ["bob@shop.example", "eve@shop.example"],
        "left_out": [ALIAS],
    }


# ----------------------------------------------------------------------------
def test_a_reply_plan_says_where_each_address_came_from(start):
    client = initialized(
        start,
        **{
            **REPLYING,
            "messages": {
                "4": QUOTE_MAIL.replace(
                    "Subject:", "Reply-To: a b\r\nCc: c d\r\nSubject:"
                )
            },
        },
    )
    plan = reply_plan(client, to_all=True, as_recipient=True)["document"][
        "plan"
    ]
    own = reply_plan(client, to_all=True)["document"]["plan"]

    assert plan["unreadable"] == ["a b", "c d"]
    assert plan["unreadable_in"] == ["to", "cc"]
    assert plan["from"]["configured"] is False
    assert plan["left_out"] == []
    assert own["from"]["configured"] is True
    assert own["left_out"] == [{"name": "", "address": ALIAS}]


# ----------------------------------------------------------------------------
def test_initialize_lists_the_addresses_to_send_from(start, monkeypatch):
    monkeypatch.setenv("MAILCTL_SEND_AS", f"{ALIAS},{USER},me@example.org")
    client = start(**REPLYING)
    sending = client.request("initialize")["result"]["account"]["sending"]

    assert sending["error"] is None
    assert [
        (item["address"], item["own"], item["documented"])
        for item in sending["addresses"]
    ] == [
        (USER, True, "allowed"),
        (ALIAS, False, "needs_host_setting"),
        ("me@example.org", False, "not_allowed"),
    ]
    assert set(sending["addresses"][0]) == {
        "address",
        "own",
        "documented",
        "reference",
    }
    assert client.prompted == 0
    assert "imap_connects" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_bad_send_as_setting_does_not_stop_initialize(start, monkeypatch):
    monkeypatch.setenv("MAILCTL_SEND_AS", "Sales <sales@example.com>")
    client = start(**REPLYING)
    sending = client.request("initialize")["result"]["account"]["sending"]

    assert sending["addresses"] == []
    assert sending["error"]["code"] == "setting_invalid"
    assert sending["error"]["fields"] == {"setting": "send_as"}
    assert "result" in client.request("mail.view", {"uid": 4})


# ############################################################################
# mail send (#541)
# ############################################################################


# ----------------------------------------------------------------------------
def message_plan(client: ChildClient, **extra) -> dict:
    response = client.request("mail.send.plan", {**NEW_MESSAGE, **extra})

    assert "result" in response, response

    return response["result"]


# ----------------------------------------------------------------------------
def send_message(client: ChildClient, **extra) -> dict:
    """The answer to executing a plan made with ``extra``."""
    return client.request(
        "mail.send.execute",
        {"plan_id": message_plan(client, **extra)["plan_id"]},
    )


# ----------------------------------------------------------------------------
def test_a_new_message_s_plan_shows_all_of_it_and_sends_nothing(start):
    client = initialized(start, **REPLYING)
    plan = message_plan(client, cc=["bob@shop.example, eve@shop.example"])[
        "document"
    ]["plan"]

    assert plan["command"] == "mail send"
    assert plan["changes"] is True
    assert (plan["from"]["address"], plan["from"]["own"]) == (USER, True)
    assert [choice["address"] for choice in plan["from_choices"]] == [USER]
    assert plan["to"] == [{"name": "Ann Buyer", "address": "ann@shop.example"}]
    assert [item["address"] for item in plan["cc"]] == [
        "bob@shop.example",
        "eve@shop.example",
    ]
    assert plan["subject"] == "40 units"
    assert plan["body"] == TEXT
    assert plan["copy"] == {"folder": "Sent", "reason": None}

    state = client.read_state()

    assert "smtp_sent" not in state
    assert "imap_writes" not in state


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("sender", [USER, "info@elsewhere.example"])
def test_a_new_message_is_sent_once_as_planned(start, sender):
    """Red if the execute sends as another address, sends twice, or marks
    a message."""
    client = initialized(start, **REPLYING)
    extra = {} if sender == USER else {"from": sender}
    planned = message_plan(client, cc=["bob@shop.example"], **extra)
    recipients = ["ann@shop.example", "bob@shop.example"]
    plan_id = {"plan_id": planned["plan_id"]}

    done = client.request("mail.send.execute", plan_id)
    again = client.request("mail.send.execute", plan_id)

    assert done["result"]["result"] == {
        "command": "mail send",
        "from": sender,
        "recipients": recipients,
        "sent": True,
        "copy": {
            "kept": True,
            "folder": "Sent",
            "reason": None,
            "error": None,
        },
    }
    assert events(done) == [{"kind": "message_sent", "recipients": recipients}]
    assert refusal(again)["code"] == "plan_unknown"

    state = client.read_state()
    ((envelope, to, source),) = state["smtp_sent"]

    assert (envelope, to) == (sender, recipients)
    assert f"From: {sender}\r\n" in source
    assert "In-Reply-To" not in source
    assert [name for name, *_ in state["imap_writes"]] == ["append"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({"text": " \n"}, "text_empty"),
        ({"from": SENTINEL}, "address_invalid"),
        ({"to": []}, "no_recipients"),
        ({"to": [SENTINEL]}, "recipient_unreadable"),
        ({"cc": [f"bob@shop.example, {SENTINEL}"]}, "recipient_unreadable"),
        ({"bcc": [f"b@c.example\r\nX: {SENTINEL}"]}, "recipient_unreadable"),
        ({"headers": [f"X-A={SENTINEL}\r\nBcc: a"]}, "added_header_invalid"),
        ({"headers": [f"X\nBcc: {SENTINEL}=a"]}, "added_header_invalid"),
        ({"headers": [f"Bcc={SENTINEL}"]}, "added_header_invalid"),
        ({"headers": [f"{SENTINEL}=="]}, "added_header_invalid"),
        ({"headers": [f"Content-{SENTINEL}=x"]}, "added_header_invalid"),
        ({"to": ["ann@shop.example, "]}, "recipient_unreadable"),
    ],
)
def test_a_new_message_s_plan_refuses_what_the_cli_refuses(start, extra, code):
    client = initialized(start, **REPLYING)
    response = client.request("mail.send.plan", {**NEW_MESSAGE, **extra})

    assert refusal(response)["code"] == code
    nowhere(client, b"", SENTINEL)


# ----------------------------------------------------------------------------
def test_a_recipient_that_cannot_be_read_is_named_by_its_place(start):
    client = initialized(start, **REPLYING)
    response = client.request(
        "mail.send.plan",
        {
            **NEW_MESSAGE,
            "to": ["ann@shop.example, no", "bob@shop.example"],
            "cc": [""],
            "bcc": ["carl@shop.example", "no"],
        },
    )

    assert refusal(response)["fields"] == {"to": [2], "cc": [1], "bcc": [2]}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", ["mail.send", "mail.reply"])
def test_bcc_and_headers_are_planned_sent_and_kept(start, command):
    """Red if the plan does not show either, the bytes sent name whom Bcc
    does, or the copy kept does not."""
    client = initialized(start, **REPLYING)
    extra = {"bcc": ["Eve <eve@hidden.example>"], "headers": ["X-Tag=für"]}
    make = message_plan if command == "mail.send" else reply_plan
    planned = make(client, **extra)
    plan = planned["document"]["plan"]

    assert plan["bcc"] == [{"name": "Eve", "address": "eve@hidden.example"}]
    assert plan["headers"] == [{"name": "X-Tag", "value": "für"}]

    done = client.request(
        f"{command}.execute", {"plan_id": planned["plan_id"]}
    )
    recipients = ["ann@shop.example", "eve@hidden.example"]

    assert done["result"]["result"]["recipients"] == recipients

    state = client.read_state()
    ((_, to, source),) = state["smtp_sent"]
    kept = json.dumps(state["imap_writes"][0])

    assert to == recipients
    assert "X-Tag: =?utf-8?" in source
    assert "hidden" not in source
    assert "Bcc: Eve <eve@hidden.example>" in kept


# ----------------------------------------------------------------------------
def test_a_plan_without_bcc_or_headers_shows_none(start):
    client = initialized(start, **REPLYING)

    for made in (message_plan(client), reply_plan(client)):
        plan = made["document"]["plan"]

        assert (plan["bcc"], plan["headers"]) == ([], [])


# ----------------------------------------------------------------------------
def test_a_new_message_s_text_is_never_read_as_a_path(start, tmp_path):
    client = initialized(start, **REPLYING)
    path = str(tmp_path / "password")

    assert message_plan(client, text=path)["document"]["plan"]["body"] == (
        path + "\n"
    )
    nowhere(client, b"", PASSWORD)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fails", "sent"),
    [("sender_refused", False), ("unconfirmed", None), ("crash", None)],
)
def test_a_new_message_not_known_to_be_sent_is_an_error_that_says_so(
    start, fails, sent
):
    client = initialized(start, smtp_fails=fails, **REPLYING)
    error = send_message(client)["error"]

    assert error["data"]["sent"] is sent
    assert ("may have been sent" in error["message"]) is (sent is None)
    assert "imap_writes" not in client.read_state()


# ----------------------------------------------------------------------------
def test_a_new_message_whose_copy_fails_is_still_a_result(start):
    client = initialized(start, write_drops="append", **REPLYING)
    result = send_message(client)["result"]["result"]

    assert result["sent"] is True
    assert result["copy"]["kept"] is None
    assert result["copy"]["error"]["message"].startswith(
        "the message was sent, but"
    )


# ----------------------------------------------------------------------------
def test_a_new_message_cancelled_at_its_password_prompt_is_never_sent(start):
    """As a reply is not. Red if the send counts as begun before its login:
    the cancel is then ignored and the late password sends the message."""
    client = start(configured=False, refuses=["send"], **REPLYING)
    client.answer = {"result": {"password": PASSWORD}}
    client.request("initialize")

    assert refusal(send_message(client))["code"] == "auth_failed"

    change(client, refuses=[])
    plan_id = message_plan(client)["plan_id"]
    answer = cancel_at_prompt(client, "mail.send.execute", plan_id)

    assert answer["error"] == CANCELLED
    assert "result" in client.request("mail.search")
    assert "smtp_sent" not in client.read_state()

    assert send_message(client)["result"]["result"]["sent"] is True
    assert len(client.read_state()["smtp_sent"]) == 1


# ----------------------------------------------------------------------------
def test_a_new_message_cannot_be_cancelled_once_the_server_has_it(start):
    client = initialized(start, hold={"append": 1}, **REPLYING)
    plan_id = message_plan(client)["plan_id"]
    sending = post(client, "mail.send.execute", {"plan_id": plan_id})

    assert client.receive()["params"]["document"]["event"]["kind"] == (
        "message_sent"
    )

    cancel(client, sending)

    result = client.until(sending)["result"]["result"]

    assert result["copy"]["kept"] is True


# ----------------------------------------------------------------------------
def test_a_plan_to_send_is_carried_out_only_by_its_own_execute(start):
    """Red if a reply's plan can go out as a new message, its original
    never marked, or a new message's as a reply."""
    client = initialized(start, **REPLYING)
    crossed = [
        client.request(method, {"plan_id": made["plan_id"]})
        for method, made in (
            ("mail.send.execute", reply_plan(client)),
            ("mail.reply.execute", message_plan(client)),
        )
    ]

    assert [refusal(answer)["code"] for answer in crossed] == [
        "plan_unknown",
        "plan_unknown",
    ]
    assert "smtp_sent" not in client.read_state()
