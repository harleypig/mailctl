"""mailctl sending through a real submission server (#533), keeping a copy
in the sent folder (#536), and marking the message a reply answers (#537).

The command is tested in ``test_reply``; these tests call the utility under
it, on a session opened from the settings as a front-end opens one.
Postfix takes the message and delivers it into the tier's Dovecot, where
IMAPClient, not mailctl, reads it back.
"""

import argparse
import base64
import email.policy
import logging
import smtplib
import subprocess
import uuid
from email import message_from_bytes

import pytest
from dovecot_support import DOMAIN, HOST, new_user
from imapclient import IMAPClient
from outgoing import From, Outgoing
from test_submission import ELSEWHERE, delivered, tls

from mailctl import MailctlError, engine
from mailctl.config import load_config
from mailctl.providers.base import SEND
from mailctl.providers.mxroute import MxrouteTransport
from mailctl.utilities import send
from mailctl.utilities.compose import (
    Address,
    build_reply,
    read_reply_parts,
)
from mailctl.utilities.messages import read_message

pytestmark = pytest.mark.container

TEXT = "Sent by mailctl.\n.a line starting with a dot\n"


# ----------------------------------------------------------------------------
def message(sender: str, *recipients: str) -> Outgoing:
    """A plain-text message whose subject is unique."""
    return Outgoing(
        From(sender), recipients, f"sending core {uuid.uuid4().hex}", TEXT
    )


# ----------------------------------------------------------------------------
def attempt(made: Outgoing) -> tuple[object, list[str]]:
    """Plan and send ``made`` as the account the settings name; the result
    or the error, and what the session said as it went."""
    said: list[str] = []

    with engine.connect(
        load_config(argparse.Namespace()),
        progress=lambda _, line: said.append(str(line)),
    ) as session:
        plan = send.plan_send(session, made)
        assert session.opened == ()

        try:
            outcome = send.execute_send(session, plan)

        except MailctlError as error:
            return error, said

        assert session.opened == (SEND,)

    return outcome, said


# ----------------------------------------------------------------------------
def use_starttls(account, monkeypatch) -> None:
    """mailctl uses STARTTLS on 587, and Docker publishes that port under
    another number, so make mailctl treat that number as 587."""
    published = account.server.submission_port
    monkeypatch.setenv("MAILCTL_SMTP_PORT", str(published))
    monkeypatch.setattr(
        "mailctl.providers.mxroute.smtp.STARTTLS_PORTS",
        frozenset((published,)),
    )


# ----------------------------------------------------------------------------
def login_forms(user: str, password: str) -> tuple[str, ...]:
    """The password as each login method sends it, and as it is. The wrong
    password of the test below starts with it, so its raw form is covered;
    base64 differs near the end, so the last group is left off."""
    whole = (password, f"\0{user}\0{password}")

    return (
        password,
        *(base64.b64encode(form.encode()).decode()[:-4] for form in whole),
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("port", [465, 587])
def test_a_plain_text_message_is_delivered(account, monkeypatch, port):
    if port == 587:
        use_starttls(account, monkeypatch)

    recipient = new_user()
    made = message(account.user, recipient)

    outcome, _ = attempt(made)

    assert isinstance(outcome, send.SendResult), outcome
    assert outcome.recipients == (recipient,)
    assert delivered(account.server, recipient, made.subject)


# ----------------------------------------------------------------------------
def test_the_text_arrives_as_it_was_written(account):
    made = message(account.user, account.user)

    outcome, _ = attempt(made)

    assert isinstance(outcome, send.SendResult), outcome
    assert delivered(account.server, account.user, made.subject)

    with account.imap() as client:
        client.select_folder("INBOX", readonly=True)
        (uid,) = client.search(f'SUBJECT "{made.subject}"')
        source = client.fetch([uid], ["BODY[]"])[uid][b"BODY[]"]

    arrived = message_from_bytes(source, policy=email.policy.default)

    # Compared by line: SMTP ends each with CRLF.
    assert arrived.get_content().splitlines() == TEXT.splitlines()


# ############################################################################
# The copy in the sent folder
# ############################################################################

SENT = "Sent"


# ----------------------------------------------------------------------------
def send_and_copy(made: Outgoing, before_send=lambda: None):
    """Plan ``made`` and its copy as a front-end does, call ``before_send``,
    and send it."""
    config = load_config(argparse.Namespace())

    with engine.connect(config) as session:
        plan = send.plan_send(session, made, send.plan_copy(session, config))
        before_send()

        return send.execute_send(session, plan)


# ----------------------------------------------------------------------------
def held(account, folder: str) -> list[tuple[bytes, tuple[bytes, ...]]]:
    """Every message in ``folder``: its bytes, and its flags but for
    ``\\Recent``, which the server sets itself."""
    with account.imap() as client:
        client.select_folder(folder, readonly=True)
        fetched = client.fetch(client.search("ALL"), ["BODY.PEEK[]", "FLAGS"])

    return [
        (
            data[b"BODY[]"],
            tuple(flag for flag in data[b"FLAGS"] if flag != b"\\Recent"),
        )
        for data in fetched.values()
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("folder", "setting"), [(SENT, ""), ("Outbox", "Outbox")]
)
def test_a_send_leaves_one_read_copy_in_the_sent_folder(
    account, monkeypatch, folder, setting
):
    """In the folder the server marks, or where it marks none, the one the
    setting names."""
    monkeypatch.setenv("MAILCTL_SENT_FOLDER", setting)

    with account.imap() as client:
        client.create_folder(folder)

    recipient = new_user()
    made = message(account.user, recipient)

    result = send_and_copy(made)

    assert result.copy == send.CopyResult(True, folder, "")
    assert held(account, folder) == [(made.copy_bytes(), (b"\\Seen",))]
    assert held(account, "INBOX") == []
    assert delivered(account.server, recipient, made.subject)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("setting", "reason"),
    [("", "no_sent_folder"), ("Gone", "sent_folder_missing")],
)
def test_with_no_sent_folder_the_message_goes_and_no_folder_is_made(
    account, monkeypatch, setting, reason
):
    monkeypatch.setenv("MAILCTL_SENT_FOLDER", setting)
    recipient = new_user()
    made = message(account.user, recipient)

    result = send_and_copy(made)

    assert (result.copy.kept, result.copy.reason) == (False, reason)
    assert delivered(account.server, recipient, made.subject)

    with account.imap() as client:
        assert [name for _, _, name in client.list_folders()] == ["INBOX"]


# ----------------------------------------------------------------------------
def test_a_refused_copy_is_reported_and_the_message_goes_once(account):
    """The folder is deleted by another client between the plan and the
    send, so the server refuses the copy."""
    with account.imap() as client:
        client.create_folder(SENT)

    def delete():
        with account.imap() as client:
            client.delete_folder(SENT)

    recipient = new_user()
    made = message(account.user, recipient)

    result = send_and_copy(made, delete)

    assert (result.copy.kept, result.copy.reason) == (False, "append_failed")
    assert str(result.copy.error).startswith("the message was sent, but no")
    assert delivered(account.server, recipient, made.subject)

    # A second message arriving shows a repeat of the first had its time to.
    later = message(account.user, recipient)
    attempt(later)

    assert delivered(account.server, recipient, later.subject)

    with IMAPClient(
        HOST,
        port=account.server.imap_port,
        ssl=True,
        ssl_context=tls(account.server),
    ) as client:
        client.login(recipient, account.server.password_file.read_text())
        client.select_folder("INBOX", readonly=True)

        assert len(client.search(f'SUBJECT "{made.subject}"')) == 1


# ############################################################################
# Marking the message a reply answers
# ############################################################################

FOLDER = "Shop"


# ----------------------------------------------------------------------------
def question(sender: str) -> bytes:
    """A message to answer."""
    return message(sender, "you@example.test").as_bytes()


# ----------------------------------------------------------------------------
def reply_to(account, uid: int, before_send=lambda: None):
    """Read ``uid``, answer it as a front-end does, call ``before_send``,
    and send the reply, all in one session; the reply and the result."""
    config = load_config(argparse.Namespace())

    with engine.connect(config) as session:
        original = read_message(session, FOLDER, uid)
        made = build_reply(
            read_reply_parts(original), Address(account.user), text="Yes.\n"
        )
        plan = send.plan_send(session, made, send.plan_copy(session, config))

        # A front-end may show the original while the reply is written,
        # which leaves its folder selected.
        read_message(session, FOLDER, uid)
        before_send()

        return made, send.execute_send(session, plan)


# ----------------------------------------------------------------------------
@pytest.fixture
def asked(account):
    """A folder holding two messages from a customer: the first, which a
    reply answers, and another, which it must leave alone."""
    customer = new_user()

    with account.imap() as client:
        client.create_folder(SENT)
        client.create_folder(FOLDER)

    assert account.append(FOLDER, question(customer), [b"\\Flagged"]) == 1
    assert account.append(FOLDER, question(customer)) == 2

    return customer


# ----------------------------------------------------------------------------
def marks(account) -> list[set[bytes]]:
    """The flags of each message in the folder."""
    return [set(flags) for _, flags in held(account, FOLDER)]


# ----------------------------------------------------------------------------
def test_a_reply_leaves_the_original_answered(account, asked):
    made, result = reply_to(account, 1)

    assert result.answered == send.AnsweredResult(True, "")
    assert result.copy.kept is True
    assert marks(account) == [{b"\\Flagged", b"\\Answered"}, set()]
    assert delivered(account.server, asked, made.subject)


# ----------------------------------------------------------------------------
def test_a_folder_renumbered_before_the_send_marks_nothing(account, asked):
    """Another client deletes the folder and makes it again, so UID 1 is
    another message. Red if the numbering is not checked. Taking it from the
    folder as this session last opened it is mostly red here too, but not
    every time; ``test_one_message_s_flags_are_read_on_a_fresh_selection`` is
    what holds that."""

    def remake():
        with account.imap() as client:
            client.delete_folder(FOLDER)
            client.create_folder(FOLDER)

        assert account.append(FOLDER, question(asked)) == 1

    made, result = reply_to(account, 1, remake)

    assert (result.answered.marked, result.answered.reason) == (
        False,
        "answered_failed",
    )
    assert str(result.answered.error).startswith("the message was sent, but")
    assert result.answered.error is not None
    assert result.answered.error.fields == {"met": "uidvalidity_changed"}
    assert marks(account) == [set()]
    assert delivered(account.server, asked, made.subject)


# ----------------------------------------------------------------------------
def test_a_folder_remade_as_the_mark_is_made_marks_nothing(
    account, asked, monkeypatch
):
    """The folder is remade once the look at it has passed and the store is
    next (#773). Red if the store is not held to the numbering the original
    was read under: the new UID 1 is then marked as answered."""
    store = MxrouteTransport.add_flags
    sending = MxrouteTransport.send_message
    remade, sent = [], []

    def remake_then_store(self, *args, **kwargs):
        with account.imap() as client:
            client.delete_folder(FOLDER)
            client.create_folder(FOLDER)

        remade.append(account.append(FOLDER, question(asked)))

        return store(self, *args, **kwargs)

    def counted(self, *args):
        sent.append(args)

        return sending(self, *args)

    monkeypatch.setattr(MxrouteTransport, "add_flags", remake_then_store)
    monkeypatch.setattr(MxrouteTransport, "send_message", counted)

    made, result = reply_to(account, 1)

    assert remade == [1], "the new folder did not reuse UID 1"
    assert marks(account) == [set()]
    assert (result.answered.marked, result.answered.reason) == (
        False,
        "answered_failed",
    )
    assert result.answered.error is not None
    assert result.answered.error.fields == {"met": "uidvalidity_changed"}
    assert len(sent) == 1
    assert delivered(account.server, asked, made.subject)


# ----------------------------------------------------------------------------
def test_an_original_deleted_before_the_send_is_reported(account, asked):
    def delete():
        with account.imap() as client:
            client.select_folder(FOLDER)
            client.delete_messages([1])
            client.uid_expunge([1])

    made, result = reply_to(account, 1, delete)

    assert (result.answered.marked, result.answered.reason) == (
        False,
        "answered_failed",
    )
    assert result.answered.error is not None
    assert result.answered.error.fields == {"met": "no_such_message"}
    assert marks(account) == [set()]
    assert delivered(account.server, asked, made.subject)


# ----------------------------------------------------------------------------
def test_a_folder_that_became_read_only_is_reported(account, asked):
    """The folder's directories lose their write permission between the
    plan and the send."""

    def lock():
        path = f"/srv/vmail/{account.user}/Maildir/.{FOLDER}"
        subprocess.run(
            [
                "docker",
                "exec",
                account.server.container,
                *("chmod", "-R", "a-w", path),
            ],
            check=True,
            capture_output=True,
        )

    made, result = reply_to(account, 1, lock)

    assert (result.answered.marked, result.answered.reason) == (
        False,
        "answered_failed",
    )
    assert str(result.answered.error).startswith("the message was sent, but")
    assert result.answered.error is not None
    assert result.answered.error.fields == {"met": "folder_unopenable"}
    assert marks(account) == [{b"\\Flagged"}, set()]
    assert delivered(account.server, asked, made.subject)


# ----------------------------------------------------------------------------
def test_a_refused_sender_is_coded_and_nothing_is_sent(account, monkeypatch):
    offered = []
    docmd = smtplib.SMTP.docmd

    def counted(self, command, args=""):
        # Only this one: another holds the login.
        if command == "MAIL":
            offered.append(command)

        return docmd(self, command, args)

    monkeypatch.setattr(smtplib.SMTP, "docmd", counted)
    recipient = new_user()
    made = message(f"someone-else@{DOMAIN}", recipient)

    outcome, said = attempt(made)

    assert isinstance(outcome, MailctlError)
    assert outcome.code == "sender_refused"
    assert "Alias Sending" in str(outcome)
    assert outcome.fields["status"] == 553

    # One login and one attempt: nothing was tried again.
    assert sum("logged in" in line for line in said) == 1
    assert offered == ["MAIL"]


# ----------------------------------------------------------------------------
def test_one_refused_recipient_keeps_it_from_the_others(account, monkeypatch):
    """A message the good recipient got would leave the user no way to
    correct the bad one without sending it twice."""
    good, bad = new_user(), f"someone@{ELSEWHERE}"
    made = message(account.user, good, bad)

    outcome, _ = attempt(made)

    assert isinstance(outcome, MailctlError)
    assert outcome.code == "recipients_refused"
    assert outcome.fields["recipients"] == (bad,)

    # A later message arriving shows the first had its time to.
    later = message(account.user, good)
    attempt(later)

    assert delivered(account.server, good, later.subject)

    monkeypatch.setattr("test_submission.DELIVERY_TIMEOUT", 0)

    assert not delivered(account.server, good, made.subject)


# ----------------------------------------------------------------------------
def test_the_password_is_in_no_output(account, monkeypatch, caplog, tmp_path):
    """A login accepted, and one refused, at the most talkative logging
    there is."""
    caplog.set_level(logging.DEBUG)
    password = account.server.password_file.read_text()
    outcome, said = attempt(message(account.user, new_user()))

    wrong = tmp_path / "wrong"
    wrong.write_text(password + "-wrong")
    wrong.chmod(0o600)
    monkeypatch.setenv("MAILCTL_PASSWORD_FILE", str(wrong))
    refused, more = attempt(message(account.user, new_user()))

    assert isinstance(refused, MailctlError)
    assert refused.code == "auth_failed"

    captured = account.capsys.readouterr()
    everything = "\n".join(
        [
            *said,
            *more,
            repr(outcome),
            str(refused),
            repr(refused.fields),
            captured.out,
            captured.err,
            caplog.text,
        ]
    )

    # Compared outside the assert, so a failure prints no password.
    leaked = any(
        form in everything for form in login_forms(account.user, password)
    )

    assert not leaked


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("port", [465, 587])
def test_an_untrusted_certificate_stops_the_login(account, monkeypatch, port):
    """The server's certificate is its own, and nothing vouches for it once
    the setting that trusts it is gone."""
    if port == 587:
        use_starttls(account, monkeypatch)

    monkeypatch.delenv("SSL_CERT_FILE")

    refused, said = attempt(message(account.user, new_user()))

    assert isinstance(refused, MailctlError)
    assert refused.code == "tls_failed"
    assert refused.fields["login_sent"] is False
    assert not any("logged in" in line for line in said)
