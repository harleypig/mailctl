"""``mailctl mail reply`` through a real mail server (#538): the reply is
delivered once, its copy kept, and the original marked, and what fails after
the send is reported with the message still sent.

Read back with IMAPClient, as ``test_send`` does.
"""

import email.policy
import io
import sys
import uuid
from email import message_from_bytes
from typing import cast

import pytest
from dovecot_support import ALIAS_SENDING_DOMAIN, DOMAIN, HOST, new_user
from imapclient import IMAPClient
from test_send import held
from test_submission import delivered, tls

from mailctl.providers.mxroute import MxrouteTransport

pytestmark = pytest.mark.container

SENT = "Sent"
FOLDER = "Shop"


# ----------------------------------------------------------------------------
@pytest.fixture
def sends(monkeypatch):
    """Each message handed to the server, by its sender."""
    seen = []
    send = MxrouteTransport.send_message

    def counted(self, sender, *rest):
        seen.append(sender)

        return send(self, sender, *rest)

    monkeypatch.setattr(MxrouteTransport, "send_message", counted)

    return seen


# ----------------------------------------------------------------------------
@pytest.fixture
def text(tmp_path) -> str:
    """A file holding the reply's text, with a line SMTP must escape."""
    path = tmp_path / "reply.txt"
    path.write_text("Ja, für 40.\n.a line starting with a dot\n")

    return str(path)


# ----------------------------------------------------------------------------
def question(customer: str, sent_to: str) -> tuple[bytes, str]:
    """A message to answer, as it arrives at ``sent_to``; its subject."""
    subject = f"a question {uuid.uuid4().hex}"
    lines = [
        f"Envelope-to: {sent_to}",
        f"From: Ann Buyer <{customer}>",
        f"To: {sent_to}",
        f"Subject: {subject}",
        f"Message-ID: <{uuid.uuid4().hex}@example.test>",
        "",
        "How many can you send?",
        "",
    ]

    return "\r\n".join(lines).encode(), subject


# ----------------------------------------------------------------------------
def ask(account, sent_to: str) -> tuple[str, str]:
    """Put a customer's message in the folder as UID 1, beside a sent
    folder; the customer, and the subject of a reply."""
    customer = new_user()
    source, subject = question(customer, sent_to)

    with account.imap() as client:
        client.create_folder(SENT)
        client.create_folder(FOLDER)

    assert account.append(FOLDER, source) == 1

    return customer, f"Re: {subject}"


# ----------------------------------------------------------------------------
def received(account, user: str, subject: str) -> list[bytes]:
    """Every copy ``user`` got of the message, once one has had its time."""
    assert delivered(account.server, user, subject)

    with IMAPClient(
        HOST,
        port=account.server.imap_port,
        ssl=True,
        ssl_context=tls(account.server),
    ) as client:
        client.login(user, account.server.password_file.read_text())
        client.select_folder("INBOX", readonly=True)
        found = client.search(f'SUBJECT "{subject}"')

        return [
            cast(bytes, data[b"BODY[]"])
            for data in client.fetch(found, ["BODY.PEEK[]"]).values()
        ]


# ----------------------------------------------------------------------------
def at_the_question(monkeypatch, act) -> None:
    """Sit a person at a terminal who does ``act`` in another client, then
    answers the question with y."""
    terminal = io.StringIO()
    monkeypatch.setattr(terminal, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys, "stdin", terminal)

    def answer(_prompt):
        act()

        return "y"

    monkeypatch.setattr("builtins.input", answer)


# ----------------------------------------------------------------------------
def reply(account, text: str, *options: str):
    return account.run(
        "mail", "reply", "1", "--folder", FOLDER, "--text", text, *options
    )


# ----------------------------------------------------------------------------
def test_a_reply_from_the_mailboxs_own_address(account, sends, text):
    """Red if the command sends the plan twice."""
    customer, subject = ask(account, account.user)

    result = reply(account, text, "--yes")

    assert (result.code, result.err) == (0, "")
    assert f"Sent from {account.user} to {customer}." in result.out
    assert sends == [account.user]

    (source,) = received(account, customer, subject)
    arrived = message_from_bytes(source, policy=email.policy.default)

    assert arrived["From"] == account.user
    assert arrived["In-Reply-To"]
    assert arrived.get_content().splitlines()[:2] == [
        "Ja, für 40.",
        ".a line starting with a dot",
    ]

    ((copy, flags),) = held(account, SENT)

    assert flags == (b"\\Seen",)
    assert (
        message_from_bytes(copy)["Message-ID"]
        == message_from_bytes(source)["Message-ID"]
    )
    assert [flags for _, flags in held(account, FOLDER)] == [(b"\\Answered",)]


# ----------------------------------------------------------------------------
def test_a_reply_as_the_alias_the_message_was_sent_to(
    account, monkeypatch, sends, text
):
    """On a domain with Alias Sending on. The host's caution is shown, and
    does not stop it. Red if ``--as-recipient`` is ignored."""
    account.user = new_user(ALIAS_SENDING_DOMAIN)
    monkeypatch.setenv("MAILCTL_USER", account.user)
    alias = f"sales@{ALIAS_SENDING_DOMAIN}"
    customer, subject = ask(account, alias)

    result = reply(account, text, "--as-recipient", "--yes")

    assert result.code == 0
    assert "needs a setting turned on" in result.err
    assert sends == [alias]

    (source,) = received(account, customer, subject)

    assert message_from_bytes(source)["From"] == alias
    assert len(held(account, SENT)) == 1
    assert [flags for _, flags in held(account, FOLDER)] == [(b"\\Answered",)]


# ----------------------------------------------------------------------------
def test_a_refused_from_says_why_and_nothing_is_sent_or_changed(
    account, sends, text
):
    """The same reply on a domain with Alias Sending off. Red if
    ``--as-recipient`` is ignored."""
    alias = f"sales@{DOMAIN}"
    customer, subject = ask(account, alias)

    result = reply(account, text, "--as-recipient", "--yes")

    assert result.code == 1
    assert "may not send as" in result.err
    assert "Nothing was sent." in result.err
    assert "turn on Alias Sending" in result.err
    assert sends == [alias]
    assert held(account, SENT) == []
    assert [flags for _, flags in held(account, FOLDER)] == [()]

    # One that is taken shows the first had its time to arrive.
    assert reply(account, text, "--yes").code == 0

    (source,) = received(account, customer, subject)

    assert message_from_bytes(source)["From"] == account.user


# ----------------------------------------------------------------------------
def test_a_dry_run_sends_and_changes_nothing(account, sends, text):
    """Red if ``--dry-run`` goes on to the question."""
    ask(account, account.user)

    result = reply(account, text, "--dry-run")

    assert (result.code, result.err) == (0, "")
    assert "nothing was sent." in result.out
    assert sends == []
    assert held(account, SENT) == []
    assert [flags for _, flags in held(account, FOLDER)] == [()]


# ----------------------------------------------------------------------------
def test_a_sent_folder_deleted_at_the_question_loses_only_the_copy(
    account, monkeypatch, sends, text
):
    """Red if the copy's failure is not reported."""
    customer, subject = ask(account, account.user)

    def delete():
        with account.imap() as client:
            client.delete_folder(SENT)

    at_the_question(monkeypatch, delete)

    result = reply(account, text)

    assert result.code == 0
    assert "the message was sent, but no copy was kept" in result.err
    assert "Kept a copy" not in result.out
    assert sends == [account.user]
    assert len(received(account, customer, subject)) == 1
    assert [flags for _, flags in held(account, FOLDER)] == [(b"\\Answered",)]


# ----------------------------------------------------------------------------
def test_a_folder_remade_at_the_question_marks_nothing(
    account, monkeypatch, sends, text
):
    """UID 1 is another message by then, and must not be marked. Red if the
    mark's failure is not reported."""
    customer, subject = ask(account, account.user)

    def remake():
        with account.imap() as client:
            client.delete_folder(FOLDER)
            client.create_folder(FOLDER)

        assert account.append(FOLDER, question(customer, account.user)[0]) == 1

    at_the_question(monkeypatch, remake)

    result = reply(account, text)

    assert result.code == 0
    assert "the message was sent, but the message it answers" in result.err
    assert "Marked message" not in result.out
    assert sends == [account.user]
    assert len(received(account, customer, subject)) == 1
    assert len(held(account, SENT)) == 1
    assert [flags for _, flags in held(account, FOLDER)] == [()]


# ----------------------------------------------------------------------------
def test_a_reply_goes_to_whom_the_user_names_without_the_original(
    account, sends, text
):
    """Red if ``--to`` is added to the original's sender, ``--cc`` is lost,
    or ``--no-quote`` still quotes."""
    _, subject = ask(account, account.user)
    first, second = new_user(), new_user()

    result = reply(
        account, text, "--to", first, "--cc", second, "--no-quote", "--yes"
    )

    assert (result.code, result.err) == (0, "")
    assert sends == [account.user]

    for user in (first, second):
        (source,) = received(account, user, subject)
        arrived = message_from_bytes(source, policy=email.policy.default)

        assert (arrived["To"], arrived["Cc"]) == (first, second)
        assert arrived.get_content().splitlines() == [
            "Ja, für 40.",
            ".a line starting with a dot",
        ]


# ----------------------------------------------------------------------------
def test_a_reply_with_bcc_and_a_header(account, text):
    """Red if the customer's copy names whom Bcc does, or Bcc takes the
    customer's place (#785 - Bcc and added headers)."""
    customer, subject = ask(account, account.user)
    eve = new_user()

    result = reply(
        account, text, "--bcc", eve, "--header", "X-Tag=a=b", "--yes"
    )

    assert (result.code, result.err) == (0, "")

    (source,) = received(account, customer, subject)

    assert message_from_bytes(source)["X-Tag"] == "a=b"
    assert eve.encode() not in source
    assert len(received(account, eve, subject)) == 1

    ((copy, _),) = held(account, SENT)

    assert message_from_bytes(copy)["Bcc"] == eve


# ----------------------------------------------------------------------------
def test_bcc_does_not_stand_in_for_an_author_that_cannot_be_read(
    account, sends, text
):
    """Red if the reply goes to Bcc alone and the original is marked as
    answered (#785 - Bcc and added headers)."""
    ask(account, account.user)
    source, asked = question("ann at broken", account.user)
    subject, eve = f"Re: {asked}", new_user()

    assert account.append(FOLDER, source) == 2

    given = ("mail", "reply", "2", "--folder", FOLDER, "--text", text)
    result = account.run(*given, "--bcc", eve, "--yes")

    assert result.code == 1
    assert "the reply has nobody to go to" in result.err
    assert "Nothing was sent." in result.err
    assert sends == []
    assert held(account, SENT) == []
    assert [flags for _, flags in held(account, FOLDER)] == [(), ()]

    # Named with --to, somebody answers for the author. One that is taken
    # shows the first had its time to arrive.
    ann = new_user()

    assert account.run(*given, "--to", ann, "--bcc", eve, "--yes").code == 0
    assert len(received(account, eve, subject)) == 1
    assert sends == [account.user]
