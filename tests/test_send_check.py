"""scripts/send_check.py, the operator's by-hand send from a chosen address
(#531), run whole against the loopback server of ``test_smtp``."""

import getpass
import importlib.util
import io
import sys
from pathlib import Path

import pytest
import test_smtp
from test_smtp import ECHO, FRIEND, LOOPBACK, PASSWORD, USER, leaks

from mailctl import cli
from mailctl.components.smtp.client import WITHHELD, SmtpSession

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "send_check.py"
ALIAS = "alias@example.com"
SEND = ["--from", ALIAS, "--to", FRIEND, "--label", "send 2"]
NOT_YOURS = "Sender alias@example.com is not permitted for your login"

server = test_smtp.server
no_network = test_smtp.no_network
no_hang = test_smtp.no_hang


# ----------------------------------------------------------------------------
def _load():
    spec = importlib.util.spec_from_file_location("send_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


send_check = _load()


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class Interrupted(Terminal):
    def readline(self, *_) -> str:
        raise KeyboardInterrupt


# ----------------------------------------------------------------------------
def interrupt(*_args, **_kwargs):
    raise KeyboardInterrupt


# ----------------------------------------------------------------------------
@pytest.fixture
def account(server, monkeypatch):
    """Start a server, and make it the account mailctl is configured for."""

    def start(**answers):
        here = server(**answers)

        for name, value in {
            "HOST": LOOPBACK,
            "SMTP_PORT": str(here.port),
            "USER": USER,
            "PASSWORD": PASSWORD,
        }.items():
            monkeypatch.setenv(f"MAILCTL_{name}", value)

        return here

    return start


# ----------------------------------------------------------------------------
def test_an_accepted_send_prints_the_answer(account, capsys):
    here = account()

    assert send_check.main([*SEND, "--yes"]) == 0

    out = capsys.readouterr().out
    result = out[out.index("Result of send 2:") :]

    assert f"Login:  {USER}\n" in result
    assert f"From:   {ALIAS}\n" in result
    assert "Server: accepted: 2.0.0 queued as ABC123" in result

    # The alias is the sender in the envelope and in the header.
    assert any(c.startswith(f"MAIL FROM:<{ALIAS}>") for c in here.commands)
    assert f"RCPT TO:<{FRIEND}>" in here.commands

    [text] = here.texts

    assert f"From: {ALIAS}\r\n".encode() in text
    assert f"To: {FRIEND}\r\n".encode() in text
    assert b"Subject: mailctl send check: send 2\r\n" in text
    assert b"\r\nDate: " in text
    assert b"\r\nMessage-ID: <" in text


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("step", "said", "shown"),
    [
        ("MAIL", NOT_YOURS, "sender step [sender_refused]"),
        ("RCPT", NOT_YOURS, "recipient step [sender_refused]"),
        ("RCPT", f"no user {FRIEND}", "recipient step [recipients_refused]"),
        # One reply at two steps, told apart by the step alone.
        ("RCPT", "not wanted", "recipient step [send_refused]"),
        ("text", "not wanted", "text step [send_refused]"),
    ],
)
def test_a_refusal_is_a_result(account, capsys, step, said, shown):
    account(**{step: f"550 {said}\r\n".encode()})

    assert send_check.main([*SEND, "--yes"]) == 0

    out = capsys.readouterr().out

    assert f"Server: refused at the {shown}: 550 {said}" in out


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answers", "status"),
    [
        ({"AUTH": f"535 bad login: {ECHO}\r\n".encode()}, 1),
        ({"MAIL": f"550 {ECHO}\r\n".encode()}, 0),
        ({"text": f"250 {ECHO}\r\n".encode()}, 0),
    ],
    ids=["login refused", "send refused", "accepted"],
)
def test_a_password_the_server_repeats_is_not_printed(
    account, capsys, answers, status
):
    account(**answers)

    assert send_check.main([*SEND, "--yes"]) == status

    said = capsys.readouterr()

    assert not leaks(said.out + said.err)
    assert (WITHHELD in said.out) == (status == 0)
    assert ("refused the login" in said.err) == (status == 1)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "answers",
    [{"greeting": test_smtp.HANG_UP}, {"text": test_smtp.HANG_UP}],
    ids=["no connection", "answer lost"],
)
def test_no_answer_is_not_a_result(account, capsys, answers):
    account(**answers)

    assert send_check.main([*SEND, "--yes"]) == 1

    said = capsys.readouterr()

    assert "Result of" not in said.out
    assert said.err.startswith("send_check: ")


# ----------------------------------------------------------------------------
def test_an_env_file_names_the_account(server, tmp_path, capsys):
    here = server()
    settings = tmp_path / "account.env"
    settings.touch(mode=0o600)
    settings.write_text(
        f"MAILCTL_HOST={LOOPBACK}\nMAILCTL_SMTP_PORT={here.port}\n"
        f"MAILCTL_USER={USER}\nMAILCTL_PASSWORD={PASSWORD}\n"
    )

    assert send_check.main([*SEND, "--yes", "--env-file", str(settings)]) == 0
    assert len(here.texts) == 1


# ----------------------------------------------------------------------------
def test_no_config_is_not_a_result(capsys):
    assert send_check.main([*SEND, "--yes"]) == 1

    said = capsys.readouterr()

    assert "missing required setting(s): host, user" in said.err
    assert "About to send" not in said.out


# ----------------------------------------------------------------------------
def test_only_the_sending_half_may_connect(account, monkeypatch):
    account()
    planned = []
    plan_send = send_check.plan_send

    def plan(session, message):
        planned.append((session.has_send, session.has_rules, session.has_mail))

        return plan_send(session, message)

    monkeypatch.setattr(send_check, "plan_send", plan)

    assert send_check.main([*SEND, "--yes"]) == 0
    assert planned == [(True, False, False)]


# ----------------------------------------------------------------------------
@pytest.fixture
def typed(account, monkeypatch):
    """An account with no password set, and a terminal to type one on."""

    def start(answer):
        here = account()
        monkeypatch.delenv("MAILCTL_PASSWORD")
        monkeypatch.setattr(cli, "terminal_available", lambda: True)
        monkeypatch.setattr(getpass, "getpass", answer)

        return here

    return start


# ----------------------------------------------------------------------------
def test_a_password_can_be_typed(typed, capsys):
    asked = []

    def answer(prompt):
        asked.append(prompt)

        return PASSWORD

    here = typed(answer)

    assert send_check.main([*SEND, "--yes"]) == 0
    assert len(asked) == len(here.texts) == 1

    said = capsys.readouterr()

    assert not leaks(said.out + said.err)


# ----------------------------------------------------------------------------
def test_an_interrupt_at_the_password_sent_nothing(typed, capsys):
    here = typed(interrupt)

    assert send_check.main([*SEND, "--yes"]) == 1
    assert here.texts == []

    out = capsys.readouterr().out

    assert "Nothing was sent." in out
    assert "Sending..." not in out


# ----------------------------------------------------------------------------
def test_an_interrupt_while_sending_may_have_sent_it(
    account, capsys, monkeypatch
):
    here = account()
    execute_send = send_check.execute_send

    def cut_short(session, plan):
        execute_send(session, plan)

        raise KeyboardInterrupt

    monkeypatch.setattr(send_check, "execute_send", cut_short)

    assert send_check.main([*SEND, "--yes"]) == 1
    assert len(here.texts) == 1

    out = capsys.readouterr().out

    assert out.index("Sending...") < out.index("may have been sent")
    assert "Nothing was sent." not in out
    assert "Result of" not in out


# ----------------------------------------------------------------------------
def test_a_goodbye_cut_short_keeps_the_answer(account, capsys, monkeypatch):
    """Red with the result printed after the connection closes."""
    account()
    monkeypatch.setattr(SmtpSession, "close", interrupt)

    assert send_check.main([*SEND, "--yes"]) == 0

    out = capsys.readouterr().out

    assert "Server: accepted: 2.0.0 queued as ABC123" in out
    assert "Nothing was sent." not in out


# ----------------------------------------------------------------------------
def test_words_the_terminal_cannot_show_are_kept(account, monkeypatch):
    account(text="250 reçu ABC123\r\n".encode())
    shown = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(shown, "ascii"))

    assert send_check.main([*SEND, "--yes"]) == 0

    assert rb"Server: accepted: re\xe7u ABC123" in shown.getvalue()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("answer", "sent"), [("y\n", 1), ("\n", 0), ("no\n", 0)]
)
def test_it_asks_before_it_connects(
    account, capsys, monkeypatch, answer, sent
):
    here = account()
    monkeypatch.setattr("sys.stdin", Terminal(answer))

    assert send_check.main(SEND) == 1 - sent
    assert len(here.texts) == here.connections == sent

    out = capsys.readouterr().out
    shown = out[: out.index("Send it?")]

    assert all(address in shown for address in (USER, ALIAS, FRIEND))
    assert ("Nothing was sent." in out) == (not sent)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "stdin", [Terminal(""), Interrupted()], ids=["Ctrl-D", "Ctrl-C"]
)
def test_leaving_the_question_sends_nothing(
    account, capsys, monkeypatch, stdin
):
    here = account()
    monkeypatch.setattr("sys.stdin", stdin)

    assert send_check.main(SEND) == 1
    assert here.connections == 0
    assert capsys.readouterr().out.endswith("\nNothing was sent.\n")


# ----------------------------------------------------------------------------
def test_the_question_shows_the_whole_from(account, capsys):
    account()

    argv = ["--from", f"Zoë Q <{ALIAS}>", *SEND[2:], "--yes"]

    assert send_check.main(argv) == 0
    assert f"  From:    Zoë Q <{ALIAS}>\n" in capsys.readouterr().out


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "names"),
    [
        (SEND[2:], "--from"),
        (["--from", PASSWORD, *SEND[2:], "--yes"], "--from"),
        ([*SEND[:2], "--to", f"{FRIEND}, {USER}", *SEND[4:], "--yes"], "--to"),
        (["--from", f"{ALIAS}, {PASSWORD}", *SEND[2:], "--yes"], "--from"),
        ([*SEND[:4], "--label", " ", "--yes"], "--label"),
        ([*SEND[:4], "--lab", "send 2", "--yes"], "--label"),
        ([*SEND, "--password", PASSWORD, "--yes"], "unrecognized"),
        (SEND, "--yes"),
    ],
    ids=[
        "no from",
        "not an address",
        "two",
        "one of two",
        "no label",
        "abbreviated",
        "unknown",
        "no tty",
    ],
)
def test_a_bad_command_line_sends_nothing(
    account, capsys, monkeypatch, argv, names
):
    """And repeats no word of it, since one may be a password."""
    here = account()
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))

    with pytest.raises(SystemExit) as refused:
        send_check.main(argv)

    said = capsys.readouterr()

    assert refused.value.code == 2
    assert names in said.err
    assert not leaks(said.out + said.err)
    assert here.connections == 0
