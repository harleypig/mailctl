"""``mailctl mail send`` and the API's ``mail.send`` through a real mail
server (#541): a new message reaches everyone named, once, and its copy is
kept. What it shares with a reply is ``test_reply``'s.
"""

import email.policy
import uuid
from email import message_from_bytes

import pytest
from dovecot_support import ALIAS_SENDING_DOMAIN, DOMAIN, new_user
from test_reply import SENT, received
from test_send import held

pytestmark = pytest.mark.container

TEXT = "Ja, für 40.\n.a line starting with a dot\n"


# ----------------------------------------------------------------------------
@pytest.fixture
def text(tmp_path) -> str:
    path = tmp_path / "note.txt"
    path.write_text(TEXT)

    return str(path)


# ----------------------------------------------------------------------------
@pytest.fixture
def subject(account) -> str:
    """A subject no other message has, for an account with a sent folder."""
    with account.imap() as client:
        client.create_folder(SENT)

    return f"a note {uuid.uuid4().hex}"


# ----------------------------------------------------------------------------
def test_a_new_message_reaches_everyone_once_and_is_copied(
    account, text, subject
):
    """Red if a recipient is left out, or the message is sent twice."""
    ann, bob, carl = new_user(), new_user(), new_user()

    result = account.run(
        *("mail", "send", "--to", f"Ann Zoë <{ann}>, {bob}"),
        *("--cc", carl, "--subject", subject, "--text", text, "--yes"),
    )

    assert (result.code, result.err) == (0, "")
    assert f"Sent from {account.user} to 3 recipients." in result.out

    ids = set()

    for user in (ann, bob, carl):
        (source,) = received(account, user, subject)
        arrived = message_from_bytes(source, policy=email.policy.default)
        ids.add(arrived["Message-ID"])

        assert arrived["From"] == account.user
        assert arrived["To"] == f"Ann Zoë <{ann}>, {bob}"
        assert arrived["Cc"] == carl
        assert arrived["In-Reply-To"] is None
        assert arrived.get_content().splitlines() == TEXT.splitlines()

    ((copy, flags),) = held(account, SENT)

    assert flags == (b"\\Seen",)
    assert {message_from_bytes(copy)["Message-ID"]} == ids


# ----------------------------------------------------------------------------
def test_a_new_message_from_an_alias(account, monkeypatch, text):
    """On a domain with Alias Sending on, the caution does not stop it. Red
    if ``--from`` is ignored."""
    account.user = new_user(ALIAS_SENDING_DOMAIN)
    monkeypatch.setenv("MAILCTL_USER", account.user)
    alias = f"sales@{ALIAS_SENDING_DOMAIN}"
    ann = new_user()
    subject = f"from an alias {uuid.uuid4().hex}"

    result = account.run(
        *("mail", "send", "--to", ann, "--from", alias),
        *("--subject", subject, "--text", text, "--yes"),
    )

    assert result.code == 0
    assert "needs a setting turned on" in result.err

    (source,) = received(account, ann, subject)

    assert message_from_bytes(source)["From"] == alias


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("options", "code", "said"),
    [
        (["--from", f"sales@{DOMAIN}"], 1, "turn on Alias Sending"),
        (
            ["--cc", "ann at shop"],
            1,
            "cannot be read as an e-mail address: Cc address 1",
        ),
        (["--dry-run"], 0, ""),
    ],
    ids=["sender-refused", "unreadable", "dry-run"],
)
def test_what_is_not_sent_reaches_nobody_and_leaves_no_copy(
    account, text, subject, options, code, said
):
    """The first is refused by the server, the second before it is asked.
    Red if any of the three is sent to the To address."""
    ann = new_user()
    given = [
        *("mail", "send", "--to", ann, "--subject", subject),
        *("--text", text, "--yes"),
    ]

    result = account.run(*given, *options)

    assert result.code == code
    assert said in result.err
    assert held(account, SENT) == []

    # One that is taken shows the first had its time to arrive.
    assert account.run(*given).code == 0
    assert len(received(account, ann, subject)) == 1


# ----------------------------------------------------------------------------
def test_the_api_sends_a_new_message_as_planned(account, api, subject):
    """Red if the execute sends twice, or other than the plan showed."""
    ann, bob = new_user(), new_user()

    assert "result" in api.request("initialize")

    plan = api.request(
        "mail.send.plan",
        {"to": [ann], "cc": [bob], "subject": subject, "text": TEXT},
    )["result"]

    assert held(account, SENT) == []

    result = api.request("mail.send.execute", {"plan_id": plan["plan_id"]})[
        "result"
    ]["result"]

    assert result["sent"] is True
    assert result["recipients"] == [ann, bob]
    assert result["copy"]["kept"] is True

    shown = plan["document"]["plan"]

    for user in (ann, bob):
        (source,) = received(account, user, subject)
        arrived = message_from_bytes(source, policy=email.policy.default)

        assert arrived["Subject"] == shown["subject"]
        assert arrived.get_content().splitlines() == (
            shown["body"].splitlines()
        )

    assert len(held(account, SENT)) == 1

    password = account._password().encode()

    assert password not in b"".join(api.lines)
    assert password not in api.close()[1]
