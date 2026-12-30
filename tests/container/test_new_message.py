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
            "no e-mail address could be read at Cc address 1",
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


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("to_someone", [True, False])
def test_bcc_is_delivered_and_only_the_senders_copy_says_so(
    account, text, subject, to_someone
):
    """Also with nobody in To (#785 - Bcc and added headers). Red if the
    Bcc address is not delivered to, or is anywhere in what the To address
    gets."""
    ann, eve = new_user(), new_user()
    hidden = eve.encode()

    result = account.run(
        *("mail", "send", *(["--to", ann] if to_someone else [])),
        *("--bcc", f"Eve Hidden <{eve}>", "--subject", subject),
        *("--text", text, "--yes"),
    )

    assert (result.code, result.err) == (0, "")
    assert f"Bcc:     Eve Hidden <{eve}>" in result.out

    (hers,) = received(account, eve, subject)

    assert message_from_bytes(hers)["Bcc"] is None

    if to_someone:
        (source,) = received(account, ann, subject)
        arrived = message_from_bytes(source)

        assert arrived["To"] == ann
        assert arrived["Bcc"] is None
        assert hidden not in source
        assert b"Eve Hidden" not in source

    else:
        assert message_from_bytes(hers)["To"] is None

    ((copy, _),) = held(account, SENT)

    assert message_from_bytes(copy)["Bcc"] == f"Eve Hidden <{eve}>"


# ----------------------------------------------------------------------------
def test_added_headers_arrive_whole(account, text, subject):
    """Red if the server or the folding changes a value (#785 - Bcc and
    added headers)."""
    ann = new_user()
    link = f"<https://shop.example.test/{'x' * 300}?a=b>"
    given = {
        "X-Campaign": "für alle, " + "sehr lang " * 20 + "ende",
        "List-Unsubscribe": link,
        "Reply-To": "Zoë <zoe@example.test>",
    }

    result = account.run(
        *("mail", "send", "--to", ann, "--subject", subject),
        *("--text", text, "--yes"),
        *(
            word
            for name, value in given.items()
            for word in ("--header", f"{name}={value}")
        ),
    )

    assert (result.code, result.err) == (0, "")

    (source,) = received(account, ann, subject)
    arrived = message_from_bytes(source, policy=email.policy.default)

    assert {name: str(arrived[name]) for name in given} == given


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "header", ["X-Tag=a\r\nX-Evil: b", "X-Tag=a\rb", "Bcc=eve@example.test"]
)
def test_a_header_refused_sends_nothing(account, text, subject, header):
    ann = new_user()
    given = [
        *("mail", "send", "--to", ann, "--subject", subject),
        *("--text", text, "--yes"),
    ]

    with pytest.raises(SystemExit) as ended:
        account.run(*given, "--header", header)

    assert ended.value.code == 2
    assert held(account, SENT) == []

    # One that is taken shows the first had its time to arrive.
    assert account.run(*given).code == 0
    assert len(received(account, ann, subject)) == 1


# ----------------------------------------------------------------------------
def test_the_api_sends_to_bcc_with_headers(account, api, subject):
    ann, eve = new_user(), new_user()

    assert "result" in api.request("initialize")

    plan = api.request(
        "mail.send.plan",
        {
            **{"to": [ann], "bcc": [eve], "subject": subject, "text": TEXT},
            "headers": ["X-Tag=a=b"],
        },
    )["result"]
    result = api.request("mail.send.execute", {"plan_id": plan["plan_id"]})[
        "result"
    ]["result"]

    assert result["recipients"] == [ann, eve]

    (source,) = received(account, ann, subject)

    assert message_from_bytes(source)["X-Tag"] == "a=b"
    assert eve.encode() not in source
    assert len(received(account, eve, subject)) == 1

    ((copy, _),) = held(account, SENT)

    assert message_from_bytes(copy)["Bcc"] == eve
