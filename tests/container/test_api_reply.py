"""``mail.reply`` over the API against a real mail server (#539): what the
client is told matches what the servers hold.

Read back with IMAPClient, as ``test_reply`` does.
"""

import email.policy
from email import message_from_bytes

import pytest
from dovecot_support import DOMAIN, new_user
from test_reply import FOLDER, SENT, ask, received
from test_send import held

pytestmark = pytest.mark.container

TEXT = "Ja, für 40.\n.a line starting with a dot\n"


# ----------------------------------------------------------------------------
def planned(api, **extra) -> dict:
    assert "result" in api.request("initialize")

    response = api.request(
        "mail.reply.plan", {"uid": 1, "folder": FOLDER, "text": TEXT, **extra}
    )

    assert "result" in response, response

    return response["result"]


# ----------------------------------------------------------------------------
def test_a_reply_is_delivered_once_as_planned(account, api):
    """Red if the execute sends twice, or other than the plan showed."""
    customer, subject = ask(account, account.user)
    plan = planned(api)
    shown = plan["document"]["plan"]

    assert held(account, SENT) == []

    done = api.request("mail.reply.execute", {"plan_id": plan["plan_id"]})
    result = done["result"]["result"]

    assert result["sent"] is True
    assert result["recipients"] == [customer]
    assert result["copy"]["kept"] is True
    assert result["answered"]["marked"] is True

    (source,) = received(account, customer, subject)
    arrived = message_from_bytes(source, policy=email.policy.default)

    assert arrived["From"] == account.user
    assert arrived["In-Reply-To"] == shown["in_reply_to"]
    assert arrived.get_content().splitlines() == shown["body"].splitlines()
    assert len(held(account, SENT)) == 1
    assert [flags for _, flags in held(account, FOLDER)] == [(b"\\Answered",)]

    # Asked for once, for reading, sending, and the copy.
    assert api.prompted == 1

    password = account._password().encode()

    assert password not in b"".join(api.lines)
    assert password not in api.close()[1]


# ----------------------------------------------------------------------------
def test_a_refused_from_is_an_error_saying_nothing_was_sent(account, api):
    alias = f"sales@{DOMAIN}"
    ask(account, alias)
    plan = planned(api, as_recipient=True)

    assert plan["document"]["plan"]["from"]["address"] == alias

    viewed = api.request("mail.view", {"uid": 1, "folder": FOLDER})["result"]

    assert [item["address"] for item in viewed["message"]["sent_to"]] == [
        alias
    ]

    error = api.request("mail.reply.execute", {"plan_id": plan["plan_id"]})[
        "error"
    ]

    assert error["data"]["error"]["code"] == "sender_refused"
    assert error["data"]["sent"] is False
    assert held(account, SENT) == []
    assert [flags for _, flags in held(account, FOLDER)] == [()]


# ----------------------------------------------------------------------------
def test_a_sent_folder_deleted_after_the_plan_loses_only_the_copy(
    account, api
):
    """Red if a client is told the reply failed."""
    customer, subject = ask(account, account.user)
    plan = planned(api)

    with account.imap() as client:
        client.delete_folder(SENT)

    result = api.request("mail.reply.execute", {"plan_id": plan["plan_id"]})[
        "result"
    ]["result"]

    assert result["sent"] is True
    assert result["copy"]["kept"] is False
    assert result["copy"]["error"]["message"].startswith(
        "the message was sent, but no copy was kept"
    )
    assert result["answered"]["marked"] is True
    assert len(received(account, customer, subject)) == 1


# ----------------------------------------------------------------------------
def test_a_reply_begun_edited_and_sent_holds_the_quote_once(account, api):
    """As a form does it. Red if the start marks or sends, if the quote is
    added again, or if the reply goes to whom the message asks for."""
    ask(account, account.user)
    other = new_user()

    assert "result" in api.request("initialize")

    begun = api.request("mail.reply.start", {"uid": 1, "folder": FOLDER})[
        "result"
    ]["reply"]

    assert [flags for _, flags in held(account, FOLDER)] == [()]
    assert held(account, SENT) == []

    planned = api.request(
        "mail.reply.plan",
        {
            "uid": 1,
            "folder": FOLDER,
            "uidvalidity": begun["uidvalidity"],
            "text": f"{TEXT}\n{begun['quote']}",
            "quote": False,
            "from": account.user,
            "to": [other],
            "cc": [],
        },
    )["result"]
    done = api.request("mail.reply.execute", {"plan_id": planned["plan_id"]})

    assert done["result"]["result"]["recipients"] == [other]

    (source,) = received(account, other, begun["subject"])
    arrived = message_from_bytes(source, policy=email.policy.default)
    text = arrived.get_content()

    assert arrived["To"] == other
    assert text.count("> How many can you send?") == 1
    assert text.splitlines()[:2] == TEXT.splitlines()
    assert [flags for _, flags in held(account, FOLDER)] == [(b"\\Answered",)]
