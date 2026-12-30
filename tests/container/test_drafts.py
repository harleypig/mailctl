"""``mailctl mail draft`` against a real mail server (#543 - drafts): what the
drafts folder holds after a save, a send, and a discard.

IMAPClient, not mailctl, reads the folders back and plays the other mail
program. The failure tests refuse one command the server is sent.
"""

import email.policy
import json
import uuid
from email import message_from_bytes

import pytest
from dovecot_support import new_user
from imapclient import IMAPClient
from imapclient.exceptions import IMAPClientError
from test_reply import FOLDER, SENT, ask, received, sends
from test_send import held

from mailctl import cli
from mailctl.providers.mxroute import MxrouteTransport

pytestmark = pytest.mark.container

__all__ = ["sends"]

DRAFTS = "Drafts"
SEEN_DRAFT = {b"\\Seen", b"\\Draft"}


# ----------------------------------------------------------------------------
@pytest.fixture
def drafts(account):
    with account.imap() as client:
        client.create_folder(DRAFTS)
        client.create_folder(SENT)

    return account


# ----------------------------------------------------------------------------
@pytest.fixture
def text(tmp_path):
    """Write the text of a draft to a file, and name it."""

    def write(content: str) -> str:
        path = tmp_path / f"{uuid.uuid4().hex}.txt"
        path.write_text(content)

        return str(path)

    return write


# ----------------------------------------------------------------------------
def do(account, action: str, *argv: str, code: int = 0):
    result = account.run("mail", "draft", action, *argv)

    assert result.code == code, (result.out, result.err)

    return result


# ----------------------------------------------------------------------------
def show(account, uid: int) -> dict:
    return json.loads(do(account, "show", str(uid), "--json").out)["draft"]


# ----------------------------------------------------------------------------
def uids(account, folder: str = DRAFTS) -> list[int]:
    with account.imap() as client:
        client.select_folder(folder, readonly=True)

        return client.search("ALL")


# ----------------------------------------------------------------------------
def bystander(account) -> int:
    """A message in the drafts folder another client has marked deleted, but
    has not removed."""
    return account.append(
        DRAFTS, b"Subject: bystander\r\n\r\nx\r\n", [b"\\Deleted"]
    )


# ----------------------------------------------------------------------------
def test_saving_twice_leaves_one_copy_with_the_newer_text(drafts, text):
    """Red if the earlier copy stays, or if anything but it is removed: the
    bystander is what a plain EXPUNGE would take."""
    other = bystander(drafts)
    do(drafts, "save", "--subject", "One", "--text", text("first\n"))
    (first,) = [uid for uid in uids(drafts) if uid != other]
    ident = show(drafts, first)

    result = do(
        drafts, "save", "--replace", str(first), "--text", text("second\n")
    )

    (second,) = [uid for uid in uids(drafts) if uid != other]
    now = show(drafts, second)

    assert other in uids(drafts)
    assert second != first
    assert f"Saved as draft {second}" in result.out
    assert (now["subject"], now["body"]) == ("One", "second\n")
    assert ident["body"] == "first\n"
    assert set(held(drafts, DRAFTS)[-1][1]) == SEEN_DRAFT


# ----------------------------------------------------------------------------
def test_a_saved_reply_reads_back_as_it_was_written(drafts, text):
    customer, subject = ask_beside(drafts)
    alias = new_user()
    dee = new_user()

    do(
        drafts,
        "save",
        "--answers",
        "1",
        "--folder",
        FOLDER,
        "--from",
        alias,
        "--cc",
        f"Zoë Q <{customer}>, bob@example.org",
        "--bcc",
        f"Dee <{dee}>",
        "--to",
        "Ann Buyer <ann@example.org>",
        "--header",
        "X-Tag=für=b",
        "--header",
        "Reply-To=Shop <shop@example.org>",
        "--text",
        text("Ja, für 40.\n.dot\n  indented  \n"),
    )

    (uid,) = uids(drafts)
    found = show(drafts, uid)
    ((original, _),) = held(drafts, FOLDER)

    assert found["from"]["address"] == alias
    assert found["to"] == [{"name": "Ann Buyer", "address": "ann@example.org"}]
    assert found["cc"] == [
        {"name": "Zoë Q", "address": customer},
        {"name": "", "address": "bob@example.org"},
    ]
    assert found["bcc"] == [{"name": "Dee", "address": dee}]
    assert found["subject"] == subject
    assert found["body"] == "Ja, für 40.\n.dot\n  indented  \n"
    assert found["headers"] == [
        {"name": "X-Tag", "value": "für=b"},
        {"name": "Reply-To", "value": "Shop <shop@example.org>"},
    ]
    assert found["in_reply_to"] == message_from_bytes(original)["Message-ID"]
    assert found["answers"]["uid"] == 1
    assert found["answers"]["folder"] == FOLDER
    assert found["lost"]["any"] is False
    assert found["lost"]["headers"] == []

    do(drafts, "save", "--replace", str(uid), "--text", text("Nein.\n"))

    (again,) = uids(drafts)
    kept = show(drafts, again)

    for field in ("in_reply_to", "references", "answers", "headers"):
        assert kept[field] == found[field]


# ----------------------------------------------------------------------------
def ask_beside(account) -> tuple[str, str]:
    """``ask``, where the sent folder is there already."""
    with account.imap() as client:
        client.delete_folder(SENT)

    return ask(account, account.user)


# ----------------------------------------------------------------------------
def test_sending_a_resumed_draft_sends_it_and_removes_it(drafts, sends, text):
    """Red if the draft stays, a bystander goes, the message names a Bcc or
    carries a note of mailctl's, or the message it answers is not marked."""
    customer, subject = ask_beside(drafts)
    dee = new_user()
    other = bystander(drafts)
    do(
        drafts,
        "save",
        "--answers",
        "1",
        "--folder",
        FOLDER,
        "--bcc",
        dee,
        "--header",
        "X-Tag=a",
        "--text",
        text("Yes.\n"),
    )
    (uid,) = [uid for uid in uids(drafts) if uid != other]

    result = do(drafts, "send", str(uid), "--yes")

    assert f"The draft will be removed from {DRAFTS!r}." in result.out
    assert "Removed the draft." in result.out
    assert uids(drafts) == [other]
    assert sends == [drafts.user]

    (arrived,) = received(drafts, customer, subject)
    read = message_from_bytes(arrived, policy=email.policy.default)

    assert read.get_content().splitlines() == ["Yes."]
    assert read["X-Tag"] == "a"
    assert b"X-Mailctl" not in arrived
    assert dee.encode() not in arrived

    ((_, flags),) = held(drafts, FOLDER)
    ((copy, _),) = held(drafts, SENT)

    assert b"\\Answered" in flags
    assert message_from_bytes(copy)["Bcc"] == dee


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("removed", [False, None])
def test_a_draft_not_removed_after_the_send_is_said_to_be_sent(
    drafts, sends, text, monkeypatch, removed
):
    """Red if it exits 5 or 1, reads as not sent, or a second run sends the
    draft again."""
    recipient = new_user()
    subject = f"stays {uuid.uuid4().hex}"
    do(
        drafts,
        "save",
        "--to",
        recipient,
        "--subject",
        subject,
        "--text",
        text("x\n"),
    )
    (uid,) = uids(drafts)

    def refuse(*_):
        if removed is None:
            raise OSError("reset")

        raise IMAPClientError("NO [NOPERM] not allowed")

    with monkeypatch.context() as patch:
        patch.setattr(IMAPClient, "uid_expunge", refuse)
        result = do(drafts, "send", str(uid), "--yes")

    assert "the message was sent, but" in result.err
    assert (
        "may still be there" if removed is None else "is still there"
    ) in result.err
    assert f"draft {uid} in {DRAFTS!r}" in result.err
    assert "Do not send the draft again." in result.err
    assert uids(drafts) == [uid]

    again = do(drafts, "send", str(uid), "--yes", code=1)

    assert "seems to have been sent already" in again.err
    assert sends == [drafts.user]
    assert len(received(drafts, recipient, subject)) == 1


# ----------------------------------------------------------------------------
def test_a_failure_between_the_two_steps_leaves_two_copies(
    drafts, text, monkeypatch
):
    do(drafts, "save", "--subject", "One", "--text", text("first\n"))
    (first,) = uids(drafts)

    def refuse(*_):
        raise IMAPClientError("NO [NOPERM] not allowed")

    with monkeypatch.context() as patch:
        patch.setattr(IMAPClient, "uid_expunge", refuse)
        result = do(
            drafts, "save", "--replace", str(first), "--text", text("new\n")
        )

    assert "the draft was saved, but" in result.err
    assert (
        f"the earlier copy, draft {first} in {DRAFTS!r}, is still there"
    ) in result.err
    assert [show(drafts, uid)["body"] for uid in uids(drafts)] == [
        "first\n",
        "new\n",
    ]


# ----------------------------------------------------------------------------
def test_a_refused_save_leaves_the_earlier_copy(drafts, text, monkeypatch):
    do(drafts, "save", "--subject", "One", "--text", text("first\n"))
    before = held(drafts, DRAFTS)
    (first,) = uids(drafts)

    def refuse(*_, **__):
        raise IMAPClientError("NO [OVERQUOTA] full")

    with monkeypatch.context() as patch:
        patch.setattr(IMAPClient, "append", refuse)
        result = do(
            drafts,
            "save",
            "--replace",
            str(first),
            "--text",
            text("new\n"),
            code=1,
        )

    assert "the draft was not saved" in result.err
    assert "was left as it was" in result.err
    assert held(drafts, DRAFTS) == before


# ----------------------------------------------------------------------------
OTHER_CLIENT = """\
Date: Mon, 28 Dec 2026 10:00:00 +0100
From: =?utf-8?Q?Zo=C3=AB?= <{user}>
To: "Buyer, Ann" <ann@example.org>,
 bob@example.org
Bcc: dee@example.org
Reply-To: shop@example.org
Subject: =?utf-8?B?RsO8ciBkaWNo?=
X-Mozilla-Draft-Info: internal/draft; vcard=0; receipt=0
X-Identity-Key: id1
User-Agent: Another Program
MIME-Version: 1.0
Content-Type: {kind}

{body}"""

ALTERNATIVE = """\
--b
Content-Type: text/plain; charset=iso-8859-1
Content-Transfer-Encoding: quoted-printable

F=FCr dich.
--b
Content-Type: text/html

<p>F&uuml;r <b>dich</b>.</p>
--b--
"""

ATTACHED = """\
--b
Content-Type: text/plain

See the file.
--b
Content-Type: application/pdf; name=a.pdf
Content-Disposition: attachment; filename=a.pdf
Content-Transfer-Encoding: base64

AAAA
--b--
"""


# ----------------------------------------------------------------------------
def by_another_program(account, kind: str, body: str) -> int:
    source = OTHER_CLIENT.format(user=account.user, kind=kind, body=body)

    return account.append(
        DRAFTS, source.replace("\n", "\r\n").encode(), [b"\\Draft"]
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kind", "body", "read", "formatting"),
    [
        ("text/plain", "Hello.\n", "Hello.\n", False),
        ("text/html", "<p>Hello.</p>\n", "Hello.\n", True),
        ("multipart/alternative; boundary=b", ALTERNATIVE, "Für dich.", True),
    ],
)
def test_a_draft_another_program_saved_reads_back(
    drafts, kind, body, read, formatting
):
    uid = by_another_program(drafts, kind, body)
    before = held(drafts, DRAFTS)

    found = show(drafts, uid)

    assert found["from"] == {"name": "Zoë", "address": drafts.user}
    assert found["to"] == [
        {"name": "Buyer, Ann", "address": "ann@example.org"},
        {"name": "", "address": "bob@example.org"},
    ]
    assert found["bcc"][0]["address"] == "dee@example.org"
    assert found["subject"] == "Für dich"
    assert found["body"].strip() == read.strip()
    assert found["headers"] == [
        {"name": "Reply-To", "value": "shop@example.org"}
    ]
    assert found["lost"]["formatting"] is formatting
    assert found["lost"]["headers"] == [
        "X-Mozilla-Draft-Info",
        "X-Identity-Key",
        "User-Agent",
    ]
    assert held(drafts, DRAFTS) == before


# ----------------------------------------------------------------------------
def test_a_draft_mailctl_cannot_hold_whole_is_never_removed(
    drafts, sends, text
):
    uid = by_another_program(drafts, "multipart/mixed; boundary=b", ATTACHED)

    result = do(drafts, "save", "--replace", str(uid), "--text", text("y\n"))

    assert "an attached file, which is not in this draft: a.pdf" in result.out
    assert "will stay" in result.out
    assert uids(drafts) == [uid, uid + 1]

    refused = do(drafts, "send", str(uid), "--yes", code=1)

    assert "nothing was sent" in refused.err
    assert sends == []
    assert uids(drafts) == [uid, uid + 1]


# The file is beside the HTML, in the half mailctl does not read.
IN_THE_RICH_HALF = """\
--b
Content-Type: text/plain

See the contract.
--b
Content-Type: multipart/mixed; boundary=m

--m
Content-Type: text/html

<p>See the contract.</p>
--m
Content-Type: application/pdf; name=contract.pdf
Content-Disposition: attachment; filename=contract.pdf
Content-Transfer-Encoding: base64

AAAA
--m--
--b--
"""


# ----------------------------------------------------------------------------
def test_a_file_beside_the_html_stops_the_send(drafts, sends):
    """Red if the text goes without it, as if it were formatting."""
    uid = by_another_program(
        drafts, "multipart/alternative; boundary=b", IN_THE_RICH_HALF
    )

    refused = do(drafts, "send", str(uid), "--yes", code=1)

    assert "attached files" in refused.err
    assert "contract.pdf" in do(drafts, "show", str(uid)).out
    assert sends == []


# A second text, in the half mailctl does not read.
TERMS = IN_THE_RICH_HALF.replace(
    """Content-Type: application/pdf; name=contract.pdf
Content-Disposition: attachment; filename=contract.pdf
Content-Transfer-Encoding: base64

AAAA""",
    "Content-Type: text/plain\n\nTERMS",
)


# ----------------------------------------------------------------------------
def test_a_second_text_beside_the_html_stops_the_send(drafts, sends):
    """Red if the message goes without it, as if it were formatting."""
    uid = by_another_program(
        drafts, "multipart/alternative; boundary=b", TERMS
    )

    refused = do(drafts, "send", str(uid), "--yes", code=1)

    assert "attached files" in refused.err
    assert "(no name, text/plain)" in do(drafts, "show", str(uid)).out
    assert sends == []
    assert uids(drafts) == [uid]


# ----------------------------------------------------------------------------
def in_html(account, recipient: str, subject: str, ident: str) -> int:
    """Another program's draft, which stays once it is sent."""
    head = [f"From: {account.user}", f"To: {recipient}"]
    head += [f"Subject: {subject}", "Content-Type: text/html"]
    head += [f"Message-ID: {ident}"] if ident else []

    return account.append(
        DRAFTS,
        "\r\n".join([*head, "", "<p>Hi.</p>", ""]).encode(),
        [b"\\Draft"],
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "ident",
    ["", "<=?utf-8?q?a?=@x.example>", "<{1}(a)@x.example>", "<a@x.example>"],
    ids=["none", "encoded-word", "braces", "plain"],
)
def test_a_draft_that_stays_is_not_sent_twice(drafts, sends, ident):
    """Red if a Message-ID that is missing, or that a search cannot carry,
    lets a second send through."""
    recipient, subject = new_user(), f"twice {uuid.uuid4().hex}"
    uid = in_html(drafts, recipient, subject, ident)

    first = do(drafts, "send", str(uid), "--yes")

    assert "Do not send the draft again." in first.err

    second = do(drafts, "send", str(uid), "--yes", code=1)

    assert "seems to have been sent already" in second.err
    assert sends == [drafts.user]
    assert len(received(drafts, recipient, subject)) == 1


# ----------------------------------------------------------------------------
def test_with_no_sent_folder_both_warnings_are_given(account, sends):
    """Nothing can catch a second send, so it is said before and after."""
    with account.imap() as client:
        client.create_folder(DRAFTS)

    uid = in_html(account, new_user(), "no sent", "<n@x.example>")

    result = do(account, "send", str(uid), "--yes")

    assert "cannot tell whether this draft was sent before" in result.out
    assert "Do not send the draft again." in result.err
    assert uids(account) == [uid]
    assert sends == [account.user]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("named", ["", "Gone"])
def test_a_draft_stays_where_there_is_no_sent_folder(
    account, sends, text, monkeypatch, named
):
    """Red if a draft of mailctl's own, which nothing else keeps, is removed
    though no copy of it was kept: ``sent_folder`` unset, or naming a folder
    that is not there."""
    with account.imap() as client:
        client.create_folder(DRAFTS)

    monkeypatch.setenv("MAILCTL_SENT_FOLDER", named)
    options = ("--to", new_user(), "--subject", "no sent")
    do(account, "save", *options, "--text", text("x\n"))
    before = held(account, DRAFTS)
    (uid,) = uids(account)

    result = do(account, "send", str(uid), "--yes")

    assert "No copy will be kept" in result.out
    assert f"The draft will stay in {DRAFTS!r}" in result.out
    assert "Do not send the draft again." in result.err
    assert held(account, DRAFTS) == before
    assert sends == [account.user]


# ----------------------------------------------------------------------------
def test_sending_a_received_message_keeps_it(drafts, sends):
    """Red if a message filed in Drafts, and not marked as a draft, is
    destroyed by sending it, or can be sent twice."""
    recipient, subject = new_user(), f"received {uuid.uuid4().hex}"
    uid = drafts.append(
        DRAFTS,
        (
            f"Received: from shop.example\r\nFrom: {drafts.user}\r\n"
            f"To: {recipient}\r\nSubject: {subject}\r\n"
            f"Message-ID: <{uuid.uuid4().hex}@shop.example>\r\n\r\nx\r\n"
        ).encode(),
    )
    before = held(drafts, DRAFTS)

    result = do(drafts, "send", str(uid), "--yes")

    assert "will stay" in result.out
    assert "is not marked as a draft" in result.err
    assert "Do not send the draft again." in result.err

    again = do(drafts, "send", str(uid), "--yes", code=1)

    assert "seems to have been sent already" in again.err
    assert held(drafts, DRAFTS) == before
    assert sends == [drafts.user]


# ----------------------------------------------------------------------------
def test_a_draft_stays_where_the_server_refuses_the_copy(
    drafts, sends, text, monkeypatch
):
    """Red if the only copy of the text is removed."""
    options = ("--to", new_user(), "--subject", "full")
    do(drafts, "save", *options, "--text", text("x\n"))
    (uid,) = uids(drafts)

    def refuse(*_, **__):
        raise IMAPClientError("NO [OVERQUOTA] full")

    with monkeypatch.context() as patch:
        patch.setattr(IMAPClient, "append", refuse)
        result = do(drafts, "send", str(uid), "--yes")

    assert "no copy was kept" in result.err
    assert f"draft {uid} is still in {DRAFTS!r}" in result.err
    assert "Do not send the draft again." in result.err
    assert (uids(drafts), uids(drafts, SENT)) == ([uid], [])
    assert sends == [drafts.user]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("action", ["show", "send", "discard", "save"])
def test_a_uid_from_another_numbering_is_refused(drafts, text, action):
    """Red if ``--uidvalidity`` is taken and not used."""
    do(drafts, "save", "--subject", "One", "--text", text("first\n"))
    before = held(drafts, DRAFTS)
    (uid,) = uids(drafts)
    named = ("--replace", str(uid)) if action == "save" else (str(uid),)

    refused = do(drafts, action, *named, "--uidvalidity", "1", code=1)

    assert "renumbered" in refused.err
    assert held(drafts, DRAFTS) == before


# ----------------------------------------------------------------------------
def test_saving_over_a_received_message_keeps_it(drafts, text):
    uid = drafts.append(DRAFTS, b"Subject: received\r\n\r\nx\r\n")

    result = do(drafts, "save", "--replace", str(uid), "--text", text("y\n"))

    assert "is not marked as a draft" in result.err
    assert uid in uids(drafts)


# ----------------------------------------------------------------------------
def test_a_draft_nested_too_deep_can_still_be_discarded(drafts):
    body = "".join(
        f"--b{n}\nContent-Type: multipart/mixed; boundary=b{n + 1}\n\n"
        for n in range(1500)
    )
    uid = by_another_program(drafts, "multipart/mixed; boundary=b0", body)

    refused = do(drafts, "show", str(uid), code=1)

    assert "too many times" in refused.err

    do(drafts, "discard", str(uid), "--yes")

    assert uids(drafts) == []


# ----------------------------------------------------------------------------
def test_discarding_deletes_that_draft_alone(drafts, text):
    other = bystander(drafts)
    do(drafts, "save", "--subject", "One", "--text", text("first\n"))
    do(drafts, "save", "--subject", "Two", "--text", text("second\n"))
    _, one, two = uids(drafts)

    do(drafts, "discard", str(one), "--dry-run")

    assert uids(drafts) == [other, one, two]

    result = do(drafts, "discard", str(one), "--yes")

    assert f"Deleted draft {one} from {DRAFTS!r}, for good." in result.out
    assert uids(drafts) == [other, two]


# ----------------------------------------------------------------------------
def test_without_uidplus_nothing_is_removed(drafts, sends, text, monkeypatch):
    """What a host that can only empty the folder of all that is marked
    deleted would meet. Red if a plain EXPUNGE is sent."""
    other = bystander(drafts)
    recipient = new_user()
    has = IMAPClient.has_capability
    listed = MxrouteTransport.mail_capabilities
    monkeypatch.setattr(
        IMAPClient,
        "has_capability",
        lambda self, name: name != "UIDPLUS" and has(self, name),
    )
    monkeypatch.setattr(
        MxrouteTransport,
        "mail_capabilities",
        lambda self: [name for name in listed(self) if name != "UIDPLUS"],
    )
    subject = f"no uidplus {uuid.uuid4().hex}"
    do(
        drafts,
        "save",
        "--to",
        recipient,
        "--subject",
        subject,
        "--text",
        text("x\n"),
    )
    _, uid = uids(drafts)

    refused = do(drafts, "discard", str(uid), "--yes", code=1)
    sent = do(drafts, "send", str(uid), "--yes")

    assert "nothing was removed" in refused.err
    assert "The draft will stay" in sent.out
    assert f"draft {uid} is still in {DRAFTS!r}" in sent.err
    assert sends == [drafts.user]
    assert uids(drafts) == [other, uid]


# ----------------------------------------------------------------------------
def test_the_api_saves_resumes_and_sends_a_draft(drafts, api):
    recipient = new_user()
    subject = f"api draft {uuid.uuid4().hex}"
    assert "result" in api.request("initialize")

    def step(command: str, params: dict) -> dict:
        planned = api.request(f"mail.draft.{command}.plan", params)
        assert "result" in planned, planned
        done = api.request(
            f"mail.draft.{command}.execute",
            {"plan_id": planned["result"]["plan_id"]},
        )
        assert "result" in done, done

        return done["result"]["result"]

    first = step("save", {"to": [recipient], "text": "one\n"})
    second = step("save", {"replaces": first["uid"], "subject": subject})
    shown = api.request("mail.draft.show", {"uid": second["uid"]})
    sent = step("send", {"uid": second["uid"]})

    assert second["replaced"]["removed"] is True
    assert shown["result"]["draft"]["body"] == "one\n"
    assert sent["draft"] == {
        "removed": True,
        "reason": None,
        "error": None,
        "notice": None,
    }
    assert uids(drafts) == []
    assert len(received(drafts, recipient, subject)) == 1


# ----------------------------------------------------------------------------
def test_no_drafts_folder_is_refused_and_none_is_made(account, text):
    result = do(account, "save", "--text", text("x\n"), code=1)

    assert "drafts_folder" in result.err
    assert "no_drafts_folder" in cli.ERROR_TEXT

    with account.imap() as client:
        assert not client.folder_exists(DRAFTS)
