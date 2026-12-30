"""``utilities.drafts``, and ``mail draft`` in the CLI and the API over it
(#543 - drafts), on a mailbox of folders held in memory.

What a real server keeps and removes is ``tests/container/test_drafts.py``.
"""

import io
import json
from collections.abc import Callable
from contextlib import contextmanager
from email import message_from_bytes

import pytest
from test_api_protocol import request, served
from test_providers import BARE, BareTransport, FakeTransport

from mailctl import MailctlError, cli
from mailctl.config import Config
from mailctl.engine import Session
from mailctl.providers.base import FolderListing
from mailctl.providers.mxroute import MXROUTE
from mailctl.utilities import drafts, send
from mailctl.utilities.compose import Original

ME = "me@example.com"
ALIAS = "sales@example.org"
ANN = "ann@shop.example"
BOB = "bob@shop.example"
DRAFTS = "Drafts"
SENT = "Sent"
SENTINEL = "s3ntinel-not-a-real-password"

QUESTION = (
    f"From: Ann <{ANN}>\r\nTo: {ME}\r\nSubject: Quote\r\n"
    "Message-ID: <q1@shop.example>\r\n\r\nHow many?\r\n"
).encode()


class Mailbox(FakeTransport):
    """Folders of messages, each a UID, its bytes, and its flags. ``fails``
    is what a method raises, by name; ``log`` is every write, in order;
    ``removing`` is called as a message is about to be removed."""

    # ------------------------------------------------------------------------
    def __init__(self, folders=("INBOX", DRAFTS, SENT), one=True):
        super().__init__()
        self.mail: dict[str, dict[int, tuple[bytes, tuple]]] = {
            name: {} for name in folders
        }
        self.mail_caps = ["UIDPLUS"] if one else []
        self.parents: list[str] = []
        self.fails: dict[str, BaseException] = {}
        self.ignores: set[str] = set()
        self.log: list[str] = []
        self.next = 1
        self.removing: Callable[[], object] = lambda: None

    # ------------------------------------------------------------------------
    def _reach(self, method: str) -> bool:
        """Raise what ``method`` is armed with; whether it is to work."""
        self.log.append(method)

        if method in self.fails:
            raise self.fails[method]

        return method not in self.ignores

    # ------------------------------------------------------------------------
    def put(self, folder: str, source: bytes, flags=()) -> int:
        uid, self.next = self.next, self.next + 1
        self.mail[folder][uid] = (source, tuple(flags))

        return uid

    def list_folders(self):
        return FolderListing(
            ".",
            list(self.mail),
            list(self.mail),
            roles={
                name: role
                for name, role in ((DRAFTS, "drafts"), (SENT, "sent"))
                if name in self.mail
            },
            unselectable=self.parents,
        )

    def message_source(self, folder, uid):
        return self.mail[folder].get(uid)

    def message_headers(self, folder, uid):
        found = self.mail[folder].get(uid)

        return found and message_from_bytes(found[0])

    def message_flags(self, folder, uid):
        if "message_flags" in self.fails:
            raise self.fails["message_flags"]

        found = self.mail[folder].get(uid)

        return found and found[1]

    def search(self, folder, criteria):
        return sorted(self.mail[folder])

    def fetch_headers(self, uids, folder):
        self.messages = {
            uid: self.mail[folder][uid][0].decode("latin-1") for uid in uids
        }

        return super().fetch_headers(uids, folder)

    # ------------------------------------------------------------------------
    def append_message(self, folder, source, flags):
        if self._reach("append"):
            self.put(folder, source, flags)

    def remove_message(self, folder, uid, uidvalidity=None):
        self.removing()

        if uidvalidity not in (None, self.validity.get(folder, 42)):
            raise MailctlError("renumbered", code="uidvalidity_changed")

        if self._reach("remove"):
            self.mail[folder].pop(uid, None)

    def add_flags(self, folder, uids, flags, uidvalidity=None):
        self._reach("mark")

        for uid in uids:
            source, had = self.mail[folder][uid]
            self.mail[folder][uid] = (source, (*had, *flags))

    def send_message(self, sender, recipients, source):
        self._reach("send")

        return super().send_message(sender, recipients, source)


# ----------------------------------------------------------------------------
def opened(transport) -> Session:
    return Session(MXROUTE, transport)


# ----------------------------------------------------------------------------
@pytest.fixture
def box():
    return Mailbox()


# ----------------------------------------------------------------------------
@pytest.fixture
def session(box):
    live = opened(box)

    yield live

    live.close()


CONFIG = Config(user=ME, send_as=(ALIAS,))


# ----------------------------------------------------------------------------
def save(session, **fields) -> drafts.SaveResult:
    return drafts.execute_save(
        session, drafts.plan_save(session, CONFIG, **fields)
    )


# ----------------------------------------------------------------------------
def stored(box, uid: int) -> bytes:
    return box.mail[DRAFTS][uid][0]


# ----------------------------------------------------------------------------
def code_of(call, *args, **options) -> str | None:
    with pytest.raises(MailctlError) as caught:
        call(*args, **options)

    return caught.value.code


# ----------------------------------------------------------------------------
def by_another(box, *headers: str, body: str = "Hello.\r\n") -> int:
    """A draft some other program wrote."""
    head = "".join(f"{line}\r\n" for line in headers)

    return box.put(DRAFTS, f"{head}\r\n{body}".encode(), ["\\Draft"])


# ############################################################################
# Saving
# ############################################################################


# ----------------------------------------------------------------------------
def test_every_field_reads_back(box, session):
    """Red if a field is not stored, or a stored one is read another way."""
    fields = {
        "to": [f"Buyer, Ann <{ANN}>".replace("Buyer, Ann", '"Buyer, Ann"')],
        "cc": [f"Zoë <{BOB}>"],
        "bcc": ["dee@shop.example"],
        "subject": "Für dich",
        "text": "Ja.\n  two \n",
        "headers": ["X-Tag=a=ü", "X-Tag=second", f"Reply-To={ALIAS}"],
        "sender": ALIAS,
    }
    uid = save(session, **fields).uid
    draft = drafts.read_draft(session, CONFIG, uid)

    assert draft.sender is not None
    assert draft.sender.address == ALIAS
    assert (draft.to[0].name, draft.to[0].address) == ("Buyer, Ann", ANN)
    assert (draft.cc[0].name, draft.cc[0].address) == ("Zoë", BOB)
    assert draft.bcc[0].address == "dee@shop.example"
    assert (draft.subject, draft.body) == (fields["subject"], fields["text"])
    assert [(item.name, item.value) for item in draft.headers] == [
        ("X-Tag", "a=ü"),
        ("X-Tag", "second"),
        ("Reply-To", ALIAS),
    ]
    assert draft.losses == drafts.Losses()
    assert box.mail[DRAFTS][uid][1] == ("\\Draft", "\\Seen")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("field", ["text", "subject", "to", "bcc"])
def test_a_draft_needs_only_one_thing_in_it(session, field):
    value = [ANN] if field in ("to", "bcc") else "x"

    assert save(session, **{field: value}).uid


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("fields", [{}, {"text": " \n", "subject": " "}])
def test_a_draft_with_nothing_in_it_is_refused(session, fields):
    assert code_of(save, session, **fields) == "draft_empty"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"to": [SENTINEL]}, "recipient_unreadable"),
        ({"headers": [f"Bcc={SENTINEL}"]}, "added_header_invalid"),
        (
            {"headers": [f"X-Mailctl-Answers={SENTINEL}"]},
            "added_header_invalid",
        ),
        ({"headers": [f"X-A=b\r\nBcc: {SENTINEL}"]}, "added_header_invalid"),
        ({"sender": SENTINEL}, "address_invalid"),
    ],
)
def test_a_save_refuses_what_a_send_does_quoting_nothing(
    box, session, fields, code
):
    with pytest.raises(MailctlError) as caught:
        save(session, text="x", **fields)

    assert caught.value.code == code
    assert SENTINEL not in str(caught.value)
    assert box.log == []


# ----------------------------------------------------------------------------
def test_saving_again_adds_then_removes_and_keeps_what_was_not_given(
    box, session
):
    """Red if the earlier copy is removed first, or a field not given is
    lost, or the Message-ID changes."""
    first = save(session, to=[ANN], bcc=[BOB], subject="Hi", text="one\n")
    before = drafts.read_draft(session, CONFIG, first.uid)
    box.log.clear()

    second = save(session, replaces=first.uid, text="two\n", bcc=[])
    after = drafts.read_draft(session, CONFIG, second.uid)

    assert box.log == ["append", "remove"]
    assert list(box.mail[DRAFTS]) == [second.uid]
    assert second.replaced == drafts.RemovalResult(True)
    assert (after.subject, after.body, after.bcc) == ("Hi", "two\n", ())
    assert after.to == before.to
    assert after.message_id == before.message_id != ""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "error", "code"),
    [
        (
            "append",
            MailctlError("full", code="append_failed"),
            "append_failed",
        ),
        (
            "append",
            MailctlError("lost", code="append_unconfirmed"),
            "append_unconfirmed",
        ),
    ],
)
def test_a_failed_save_leaves_the_earlier_copy(
    box, session, method, error, code
):
    first = save(session, text="one\n").uid
    box.log.clear()
    box.fails[method] = error

    with pytest.raises(MailctlError) as caught:
        save(session, replaces=first, text="two\n")

    assert caught.value.code == code
    assert f"draft {first}, was left as it was" in str(caught.value)
    assert ("the draft was not saved" in str(caught.value)) == (
        code == "append_failed"
    )
    assert box.log == ["append"]
    assert list(box.mail[DRAFTS]) == [first]


# ----------------------------------------------------------------------------
def test_a_save_the_server_did_not_keep_leaves_the_earlier_copy(box, session):
    """The server says yes and keeps nothing. Red if the earlier copy is
    taken for the new one, whose Message-ID it has."""
    first = save(session, text="one\n").uid
    box.log.clear()
    box.ignores.add("append")

    with pytest.raises(MailctlError) as caught:
        save(session, replaces=first, text="one\n")

    assert caught.value.code == "draft_unconfirmed"
    assert "was left as it was" in str(caught.value)
    assert box.log == ["append"]
    assert list(box.mail[DRAFTS]) == [first]


# ----------------------------------------------------------------------------
def test_a_new_copy_with_other_bytes_is_not_taken_for_the_saved_one(
    box, session, monkeypatch
):
    """Red if the Message-ID alone confirms it: the server cut it short."""
    first = save(session, text="one\n").uid
    put = box.put
    monkeypatch.setattr(
        box, "put", lambda folder, source, flags: put(folder, source[:-3])
    )

    assert (
        code_of(save, session, replaces=first, text="two\n")
        == "draft_unconfirmed"
    )
    assert first in box.mail[DRAFTS]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("break_it", "removed", "code", "words"),
    [
        (
            {"fails": MailctlError("no", code="remove_failed")},
            False,
            "draft_not_removed",
            "is still there",
        ),
        (
            {"fails": MailctlError("lost", code="remove_unconfirmed")},
            None,
            "draft_removal_unconfirmed",
            "may still be there",
        ),
        (
            {"fails": ValueError("unforeseen")},
            None,
            "draft_removal_unconfirmed",
            "may still be there",
        ),
        ({"ignores": True}, False, "draft_not_removed", "is still there"),
        (
            {"unchecked": True},
            None,
            "draft_removal_unconfirmed",
            "may still be there",
        ),
    ],
    ids=["refused", "lost", "unforeseen", "not-kept", "unchecked"],
)
@pytest.mark.parametrize("step", ["save", "send"])
def test_a_removal_that_fails_never_hides_what_was_done(
    box, session, step, break_it, removed, code, words
):
    first = save(session, to=[ANN], text="one\n").uid

    saving = drafts.plan_save(session, CONFIG, replaces=first, text="two")
    sending = drafts.plan_draft_send(session, CONFIG, first)

    if "fails" in break_it:
        box.fails["remove"] = break_it["fails"]

    elif "ignores" in break_it:
        box.ignores.add("remove")

    elif "unchecked" in break_it:
        box.removing = lambda: box.fails.update(
            message_flags=MailctlError("x", code="read_failed")
        )

    if step == "save":
        result = drafts.execute_save(session, saving).replaced
        done = "the draft was saved, but"

    else:
        _, result = drafts.execute_draft_send(session, sending)
        done = "the message was sent, but"

    assert result is not None
    assert (result.removed, result.reason) == (removed, code)
    assert result.error is not None
    assert result.error.code == code
    assert str(result.error).startswith(done)
    assert words in str(result.error)
    assert f"draft {first} in {DRAFTS!r}" in str(result.error)
    assert ("the earlier copy" in str(result.error)) == (step == "save")


# ----------------------------------------------------------------------------
def test_a_renumbered_folder_stops_a_save_before_it_writes(box, session):
    first = save(session, text="one\n").uid
    plan = drafts.plan_save(session, CONFIG, replaces=first, text="two\n")
    box.log.clear()
    box.validity[DRAFTS] = 43

    assert code_of(drafts.execute_save, session, plan) == "uidvalidity_changed"
    assert box.log == []


# ----------------------------------------------------------------------------
def test_a_reply_saved_keeps_the_message_it_answers(box, session):
    asked = box.put("INBOX", QUESTION)
    uid = save(session, answers=asked, folder="INBOX", text="Forty.\n").uid
    draft = drafts.read_draft(session, CONFIG, uid)

    assert [item.address for item in draft.to] == [ANN]
    assert draft.subject == "Re: Quote"
    assert draft.body == "Forty.\n"
    assert draft.in_reply_to == "<q1@shop.example>"
    assert draft.answers == Original("INBOX", asked, 42)

    again = save(session, replaces=uid, text="Fifty.\n").uid

    assert drafts.read_draft(session, CONFIG, again).answers == draft.answers


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "note",
    [
        "42 1 Nowhere",
        "41 1 INBOX",
        "42 9 INBOX",
        "42 2 INBOX",
        "42 0 INBOX",
        "42 -1 INBOX",
        "42 INBOX",
        "\u0664 1 INBOX",
        "42 " + "9" * 5000 + " INBOX",
        "",
    ],
)
def test_a_note_that_names_another_message_is_not_believed(box, session, note):
    """Red if a forged or stale note has a message marked as answered that
    the draft does not answer."""
    assert box.put("INBOX", QUESTION) == 1
    box.put("INBOX", QUESTION.replace(b"q1@", b"q2@"))
    uid = by_another(
        box,
        f"To: {ANN}",
        "In-Reply-To: <q1@shop.example>",
        f"X-Mailctl-Answers: {note}",
    )

    assert drafts.read_draft(session, CONFIG, uid).answers is None

    plan = drafts.plan_draft_send(session, CONFIG, uid)

    assert plan.send.answered.reason == send.ORIGINAL_UNKNOWN

    sent, _ = drafts.execute_draft_send(session, plan)

    assert sent.answered.marked is False
    assert "mark" not in box.log


# ----------------------------------------------------------------------------
def test_a_note_with_no_uidvalidity_is_pinned_to_the_folder_as_it_is(
    box, session
):
    """Red if a folder numbered anew before the send has another message
    marked: the note says 0, so nothing else would refuse it."""
    asked = box.put("INBOX", QUESTION)
    uid = by_another(
        box,
        f"To: {ANN}",
        "In-Reply-To: <q1@shop.example>",
        f"X-Mailctl-Answers: 0 {asked} INBOX",
    )
    plan = drafts.plan_draft_send(session, CONFIG, uid)

    assert plan.send.answered.original == Original("INBOX", asked, 42)

    box.validity["INBOX"] = 43

    assert not drafts.execute_draft_send(session, plan)[0].answered.marked
    assert "mark" not in box.log


# ############################################################################
# The folder
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_setting_names_the_folder_where_nothing_else_does():
    box = Mailbox(folders=("INBOX", "Unfinished"))
    config = Config(user=ME, drafts_folder="Unfinished")

    assert drafts.find_drafts_folder(opened(box), config) == "Unfinished"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("folders", "parents", "setting"),
    [
        (("INBOX",), (), ""),
        (("INBOX",), (), "Unfinished"),
        (("INBOX", DRAFTS), (DRAFTS,), ""),
    ],
)
def test_no_folder_for_drafts_is_refused_and_none_made(
    folders, parents, setting
):
    box = Mailbox(folders=folders)
    box.parents = list(parents)
    config = Config(user=ME, drafts_folder=setting)

    assert (
        code_of(drafts.plan_save, opened(box), config, text="x")
        == "no_drafts_folder"
    )
    assert tuple(box.mail) == folders


# ----------------------------------------------------------------------------
def test_a_provider_that_cannot_send_has_no_drafts():
    live = Session(BARE, BareTransport())

    assert code_of(drafts.plan_save, live, CONFIG, text="x") == "unsupported"
    assert code_of(drafts.read_draft, live, CONFIG, 1) == "unsupported"


# ############################################################################
# Another program's draft
# ############################################################################


# ----------------------------------------------------------------------------
def test_another_programs_own_headers_are_named_and_not_sent(box, session):
    """Red if its notes to itself reach the recipient, or are dropped with
    nothing said."""
    uid = by_another(
        box,
        f"To: {ANN}",
        f"Reply-To: {BOB}",
        "X-Mozilla-Draft-Info: internal",
        "User-Agent: Other",
    )
    draft = drafts.read_draft(session, CONFIG, uid)
    plan = drafts.plan_draft_send(session, CONFIG, uid)

    assert draft.losses.headers == ("X-Mozilla-Draft-Info", "User-Agent")
    assert not draft.losses.any
    assert b"Reply-To: bob@" in plan.send.source
    assert b"Mozilla" not in plan.send.source
    assert draft.sender is None
    assert plan.send.sender == ME
    assert plan.message.message_id.endswith("@example.com>")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("headers", "body", "loss", "sendable"),
    [
        (["Content-Type: text/html"], "<p>Hi</p>", "formatting", True),
        (["To: ann at shop"], "x", "unreadable", False),
        ([f"Reply-To: {ANN}", "Reply-To: nobody"], "x", "unreadable", False),
        ([f"From: {ANN}, {BOB}"], "x", "unreadable", False),
        (
            ["Content-Type: application/pdf; name=a.pdf"],
            "x",
            "attachments",
            False,
        ),
        (
            ["Content-Type: text/plain; charset=utf-8"],
            "\udcff",
            "characters",
            False,
        ),
    ],
)
def test_a_draft_holding_more_is_never_removed_by_a_save_or_a_send(
    box, session, headers, body, loss, sendable
):
    lines = [f"Cc: {BOB}", *headers, "", body]
    uid = box.put(
        DRAFTS, "\r\n".join(lines).encode("utf-8", "surrogateescape")
    )

    assert getattr(drafts.read_draft(session, CONFIG, uid).losses, loss)

    result = save(session, replaces=uid, text="new\n")

    assert result.replaced == drafts.RemovalResult(False, drafts.HOLDS_MORE)
    assert uid in box.mail[DRAFTS]

    if sendable:
        plan = drafts.plan_draft_send(session, CONFIG, uid)
        _, removal = drafts.execute_draft_send(session, plan)

        assert removal == drafts.RemovalResult(False, drafts.HOLDS_MORE)

    else:
        assert (
            code_of(drafts.plan_draft_send, session, CONFIG, uid)
            == "draft_incomplete"
        )
        assert box.sent == []

    assert uid in box.mail[DRAFTS]
    assert "remove" not in box.log


# ----------------------------------------------------------------------------
def in_the_rich_half(part: str, kind: str = "mixed") -> str:
    """Text, or HTML and ``part``: how some programs attach a file."""
    return (
        "Content-Type: multipart/alternative; boundary=a\r\n\r\n"
        "--a\r\nContent-Type: text/plain\r\n\r\nSee the contract.\r\n"
        f"--a\r\nContent-Type: multipart/{kind}; boundary=m\r\n\r\n"
        "--m\r\nContent-Type: text/html\r\n\r\n<p>See it.</p>\r\n"
        f"--m\r\n{part}\r\n--m--\r\n--a--\r\n"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("content", "name"),
    [
        (
            in_the_rich_half(
                "Content-Type: application/pdf; name=contract.pdf\r\n"
                "Content-Disposition: attachment; filename=contract.pdf\r\n"
                "\r\nAAAA"
            ),
            "contract.pdf",
        ),
        (
            in_the_rich_half(
                "Content-Type: image/png\r\nContent-ID: <i@x>\r\n"
                "Content-Disposition: inline\r\n\r\nAAAA",
                "related",
            ),
            "",
        ),
        (
            in_the_rich_half(
                "Content-Type: text/plain; name=notes.txt\r\n\r\nnotes"
            ),
            "notes.txt",
        ),
        (
            "Content-Type: multipart/alternative; boundary=a\r\n\r\n"
            "--a\r\nContent-Type: text/plain\r\n\r\nCome.\r\n"
            "--a\r\nContent-Type: text/calendar\r\n\r\nBEGIN\r\n--a--\r\n",
            "",
        ),
    ],
    ids=["attached", "inline-image", "named-text", "calendar"],
)
def test_a_file_in_a_part_that_is_not_read_stops_the_send(
    box, session, content, name
):
    """Red if a file beside the HTML goes unsaid, as formatting, and the
    message is sent without it."""
    uid = box.put(
        DRAFTS, f"To: {ANN}\r\nMIME-Version: 1.0\r\n{content}".encode()
    )

    assert (
        code_of(drafts.plan_draft_send, session, CONFIG, uid)
        == "draft_incomplete"
    )

    losses = drafts.read_draft(session, CONFIG, uid).losses

    assert [item.name for item in losses.attachments] == [name]
    assert box.sent == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "content",
    [
        in_the_rich_half("Content-Type: text/plain\r\n\r\nTERMS"),
        in_the_rich_half(
            "Content-Type: text/plain\r\n"
            "Content-Disposition: attachment filename=terms.txt\r\n\r\nTERMS"
        ),
        "Content-Type: multipart/alternative; boundary=a\r\n\r\n"
        "--a\r\nContent-Type: text/plain\r\n\r\nCome.\r\n"
        "--a\r\nContent-Type: text/plain\r\n\r\nTERMS\r\n--a--\r\n",
    ],
    ids=["beside-the-html", "malformed-disposition", "two-plain"],
)
def test_a_second_text_that_is_not_read_stops_the_send(
    box, session, run, content
):
    """Red if a text the message would lack is called formatting."""
    uid = box.put(
        DRAFTS,
        f"To: {ANN}\r\nMIME-Version: 1.0\r\n{content}".encode(),
        ["\\Draft"],
    )

    assert (
        code_of(drafts.plan_draft_send, session, CONFIG, uid)
        == "draft_incomplete"
    )
    assert "cannot keep: (no name, text/plain)" in run("show", uid)[1]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "content",
    [
        in_the_rich_half("Content-Type: text/html\r\n\r\n<p>More.</p>"),
        "Content-Type: multipart/mixed; boundary=a\r\n\r\n"
        "--a\r\nContent-Type: text/plain\r\n\r\nOne.\r\n"
        "--a\r\nContent-Type: text/plain\r\n\r\nTwo.\r\n--a--\r\n",
    ],
    ids=["html-only", "both-read"],
)
def test_a_draft_whose_texts_are_all_read_can_be_sent(box, session, content):
    """Red if HTML beside the text, or a second text that is read, stops
    the send."""
    uid = by_another(box, f"To: {ANN}\r\nMIME-Version: 1.0\r\n{content}")

    assert drafts.read_draft(session, CONFIG, uid).losses.attachments == ()
    assert drafts.plan_draft_send(session, CONFIG, uid)


# ----------------------------------------------------------------------------
def nested(depth: int) -> bytes:
    opening = "".join(
        f"Content-Type: multipart/mixed; boundary=b{n}\r\n\r\n--b{n}\r\n"
        for n in range(depth)
    )

    return f"To: {ANN}\r\nSubject: Deep\r\n{opening}\r\nx\r\n".encode()


# ----------------------------------------------------------------------------
def test_a_draft_nested_too_deep_is_refused_and_can_be_discarded(
    box, session, run
):
    keep = save(session, text="keep\n").uid
    uid = box.put(DRAFTS, nested(3000), ["\\Draft"])

    status, _, err = run("show", uid)

    assert status == 1
    assert "inside one another too many times" in err
    assert f"'mailctl mail draft discard {uid}' can still delete it." in err
    assert "Nothing was saved." not in err
    assert "Nothing was saved." in run("save", "--replace", uid)[2]
    assert (
        code_of(drafts.plan_draft_send, session, CONFIG, uid)
        == "draft_too_deep"
    )

    status, out, _ = run("discard", uid, "--yes")

    assert status == 0
    assert "Subject: Deep" in out
    assert "cannot be read" in out
    assert list(box.mail[DRAFTS]) == [keep]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name", ["Bcc", "Received", "Content-Type", "Resent-To", "X\x01Y"]
)
def test_a_note_cannot_add_a_header_a_user_could_not(box, session, name):
    """Red if a stored note is believed without the checks a user's own
    header goes through."""
    uid = by_another(
        box,
        f"To: {ANN}",
        "Received: by x",
        "Resent-To: eve@evil.example",
        f"X-Mailctl-Headers: {name}",
    )
    draft = drafts.read_draft(session, CONFIG, uid)

    assert draft.headers == ()

    source = drafts.plan_draft_send(session, CONFIG, uid).send.source

    assert b"evil" not in source
    assert b"Received" not in source


# ----------------------------------------------------------------------------
def test_an_encoded_line_break_adds_no_header(box, session):
    uid = by_another(
        box,
        f"To: {ANN}",
        "Subject: =?utf-8?Q?Hi=0D=0ABcc:_eve@evil.example?=",
        "X-Mailctl-Headers: X-A",
        "X-A: =?utf-8?Q?a=0D=0ABcc:_eve@evil.example?=",
    )
    plan = drafts.plan_draft_send(session, CONFIG, uid)

    assert message_from_bytes(plan.send.source)["Bcc"] is None
    assert plan.send.recipients == (ANN,)


# ############################################################################
# Sending
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_draft_is_sent_as_a_new_message_would_be_and_then_removed(
    box, session
):
    """Red if a note of mailctl's or a Bcc is sent, the draft goes before
    the message does, or its original is not marked."""
    asked = box.put("INBOX", QUESTION)
    uid = save(
        session,
        answers=asked,
        folder="INBOX",
        bcc=[BOB],
        text="Forty.\n",
        headers=["X-Tag=a"],
    ).uid
    ident = message_from_bytes(stored(box, uid))["Message-ID"]
    box.log.clear()
    seen: list[str] = []

    plan = drafts.plan_draft_send(session, CONFIG, uid)
    sent, removal = drafts.execute_draft_send(
        session,
        plan,
        lambda: seen.append(f"sending {box.log}"),
        lambda: seen.append(f"accepted {box.log}"),
    )
    ((sender, recipients, source),) = box.sent
    read = message_from_bytes(source)

    assert seen == ["sending []", "accepted ['send']"]
    assert box.log == ["send", "append", "mark", "remove"]
    assert (sender, recipients) == (ME, (ANN, BOB))
    assert read["Message-ID"] == ident
    assert (read["Bcc"], read["X-Tag"]) == (None, "a")
    assert read["In-Reply-To"] == "<q1@shop.example>"
    assert b"X-Mailctl" not in source
    assert (sent.copy.kept, sent.answered.marked) == (True, True)
    assert removal == drafts.RemovalResult(True)
    assert box.mail[DRAFTS] == {}


# ----------------------------------------------------------------------------
def test_two_plans_of_one_draft_send_it_once(box, session):
    """Red if the second execute trusts its plan."""
    uid = save(session, to=[ANN], text="x\n").uid
    first, second = (
        drafts.plan_draft_send(session, CONFIG, uid) for _ in range(2)
    )
    drafts.execute_draft_send(session, first)
    begun: list[int] = []

    code = code_of(
        drafts.execute_draft_send, session, second, lambda: begun.append(1)
    )

    assert code == "no_such_message"
    assert begun == []
    assert len(box.sent) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("planned", ["before", "after"])
def test_a_draft_that_stayed_after_its_send_is_not_sent_again(
    box, session, planned
):
    uid = save(session, to=[ANN], text="x\n").uid
    earlier = drafts.plan_draft_send(session, CONFIG, uid)
    box.fails["remove"] = MailctlError("no", code="remove_failed")
    drafts.execute_draft_send(
        session, drafts.plan_draft_send(session, CONFIG, uid)
    )

    if planned == "before":
        code = code_of(drafts.execute_draft_send, session, earlier)

    else:
        code = code_of(drafts.plan_draft_send, session, CONFIG, uid)

    assert code == "draft_already_sent"
    assert len(box.sent) == 1


HTML = "<p>See <b>it</b>.</p>\r\n"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "ident", ["", "<=?utf-8?q?a?=@x.example>", "<html1@x.example>"]
)
def test_a_draft_that_stays_by_plan_is_sent_once(box, session, ident):
    """Red if a draft with no Message-ID a search can use is sent twice."""
    uid = by_another(
        box,
        f"To: {ANN}",
        *([f"Message-ID: {ident}"] if ident else []),
        "Content-Type: text/html",
        body=HTML,
    )
    plan = drafts.plan_draft_send(session, CONFIG, uid)
    _, removal = drafts.execute_draft_send(session, plan)

    assert (plan.message.message_id == ident) == (ident == "<html1@x.example>")
    assert removal.reason == drafts.HOLDS_MORE
    assert (
        code_of(drafts.plan_draft_send, session, CONFIG, uid)
        == "draft_already_sent"
    )
    assert len(box.sent) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["append_failed", "append_unconfirmed"])
def test_a_draft_stays_where_its_copy_is_not_known_to_be_kept(
    box, session, code
):
    """Red if the only copy of the text is removed."""
    uid = save(session, to=[ANN], text="x\n").uid
    plan = drafts.plan_draft_send(session, CONFIG, uid)
    box.fails["append"] = MailctlError("full", code=code)

    _, removal = drafts.execute_draft_send(session, plan)

    assert uid in box.mail[DRAFTS]
    assert (removal.removed, removal.reason) == (False, "no_copy_kept")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "missing", [False, True], ids=["none-known", "named-and-missing"]
)
def test_a_draft_stays_where_there_is_no_sent_folder(missing):
    """Red if the draft, which may be all there is of the text, is removed
    though no copy of it was kept."""
    box = Mailbox(folders=("INBOX", DRAFTS))
    live = opened(box)
    config = Config(user=ME, sent_folder="Gone" if missing else "")
    uid = save(live, to=[ANN], text="x\n").uid
    box.log.clear()

    plan = drafts.plan_draft_send(live, config, uid)
    _, removal = drafts.execute_draft_send(live, plan)

    assert plan.send.copy.reason == (
        send.SENT_FOLDER_MISSING if missing else send.NO_SENT_FOLDER
    )
    assert plan.removal.reason == "no_copy_planned"
    assert (removal.removed, removal.reason) == (False, "no_copy_planned")
    assert box.log == ["send"]
    assert uid in box.mail[DRAFTS]


# ----------------------------------------------------------------------------
def test_sending_a_message_not_marked_as_a_draft_keeps_it(box, run):
    """Red if a message the user received is destroyed. It is said before the
    send and after, and the copy stops a second send."""
    uid = box.put(DRAFTS, QUESTION, ["\\Seen"])
    stays = "in 'Drafts': it is not marked as a draft"

    status, out, err = run("send", uid, "--yes")

    assert status == 0
    assert f"The draft will stay {stays}" in out
    assert f"the message was sent, and draft {uid} is still {stays}" in err
    assert "Do not send the draft again." in err
    assert box.mail[DRAFTS][uid] == (QUESTION, ("\\Seen",))

    (copy,) = box.mail[SENT]
    status, _, err = run("send", uid, "--yes")

    assert status == 1
    assert (
        f"'mailctl mail view {copy} --folder {SENT}' and 'mailctl mail draft "
        f"show {uid}'"
    ) in err
    assert len(box.sent) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("ident", ["<{1}@x>", "<a(b)c@x>", '<a"b%*@x>'])
def test_an_id_a_search_cannot_carry_is_searched_for_in_part(
    box, session, ident
):
    """Red if what would break the command reaches it, or the ID is lost."""
    asked: list[str] = []
    search = box.search
    box.search = lambda folder, criteria: (
        asked.extend(term.value for term in criteria.terms)
        or search(folder, criteria)
    )
    first = by_another(box, f"To: {ANN}", f"Message-ID: {ident}")
    uid = save(session, replaces=first, text="x\n").uid

    assert drafts.read_draft(session, CONFIG, uid).message_id == ident

    drafts.execute_draft_send(
        session, drafts.plan_draft_send(session, CONFIG, uid)
    )

    assert box.mail[DRAFTS] == {}
    assert len(asked) == 3
    assert not set('(){}%*"\\') & set("".join(asked))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("taken", [True, False])
@pytest.mark.parametrize("step", ["save", "send"])
def test_a_folder_numbered_anew_after_the_check_loses_nothing(
    box, session, step, taken
):
    """Red if the removal is not held to the UIDVALIDITY of the plan: the
    folder is made again after the plan is rechecked, and the UID is another
    message's, or no message's, which does not mean that the draft is
    gone."""
    uid = save(session, to=[ANN], text="x\n").uid

    def renumber():
        box.validity[DRAFTS] = 43

        if not taken:
            del box.mail[DRAFTS][uid]

    if step == "send":
        plan = drafts.plan_draft_send(session, CONFIG, uid)
        _, result = drafts.execute_draft_send(
            session, plan, on_accepted=renumber
        )

    else:
        plan = drafts.plan_save(session, CONFIG, replaces=uid, text="y\n")
        result = drafts.execute_save(
            session, plan, lambda _uid: renumber()
        ).replaced

    assert result is not None
    assert result.removed is None
    assert result.error is not None
    assert result.error.fields["met"] == "uidvalidity_changed"
    assert (uid in box.mail[DRAFTS]) == taken


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "call",
    [
        drafts.read_draft,
        drafts.plan_draft_send,
        drafts.plan_discard,
        lambda session, config, uid, validity: drafts.plan_save(
            session, config, replaces=uid, text="y\n", uidvalidity=validity
        ),
    ],
    ids=["show", "send", "discard", "save"],
)
def test_a_uid_given_with_another_uidvalidity_is_refused(box, session, call):
    """Red if ``--uidvalidity`` is taken and not used."""
    uid = save(session, to=[ANN], text="x\n").uid

    assert call(session, CONFIG, uid, 42)
    assert code_of(call, session, CONFIG, uid, 41) == "uidvalidity_changed"


# ----------------------------------------------------------------------------
def test_an_earlier_copy_already_gone_is_not_said_to_be_removed(box, session):
    """Another program saved over it after the plan was made."""
    uid = save(session, text="x\n").uid
    plan = drafts.plan_save(session, CONFIG, replaces=uid, text="y\n")
    del box.mail[DRAFTS][uid]
    box.log.clear()

    result = drafts.execute_save(session, plan).replaced

    assert result == drafts.RemovalResult(False, drafts.ALREADY_GONE)
    assert "remove" not in box.log


# ----------------------------------------------------------------------------
def test_saving_over_a_message_not_marked_as_a_draft_keeps_it(box, session):
    uid = box.put(DRAFTS, QUESTION, ["\\Seen"])

    result = save(session, replaces=uid, text="mine\n").replaced

    assert result == drafts.RemovalResult(False, drafts.NOT_MARKED)
    assert uid in box.mail[DRAFTS]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fields", "part"),
    [
        ({"text": "a \ufffd\n"}, "text"),
        ({"subject": "\ufffd"}, "subject"),
        ({"text": "x", "to": [f"\ufffd <{ANN}>"]}, "names"),
        ({"text": "x", "headers": ["X-A=\ufffd"]}, "added headers"),
    ],
)
def test_a_draft_that_could_never_be_sent_is_not_saved(
    box, session, fields, part
):
    with pytest.raises(MailctlError) as caught:
        save(session, **fields)

    assert caught.value.code == "draft_characters"
    assert caught.value.fields == {"part": part}
    assert ("a name in From, To, Cc, or Bcc" in str(caught.value)) == (
        part == "names"
    )
    assert box.log == []


# ----------------------------------------------------------------------------
def test_references_are_kept_by_a_save_over_it_and_by_the_send(box, session):
    uid = by_another(
        box,
        f"To: {ANN}",
        "In-Reply-To: <b@x.example>",
        "References: <a@x.example> <b@x.example>",
    )
    again = save(session, replaces=uid, text="x\n").uid
    drafts.execute_draft_send(
        session, drafts.plan_draft_send(session, CONFIG, again)
    )
    ((_, _, source),) = box.sent
    read = message_from_bytes(source)

    assert read["References"] == "<a@x.example> <b@x.example>"
    assert read["In-Reply-To"] == "<b@x.example>"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["send_refused", "send_unconfirmed"])
def test_a_send_that_fails_leaves_the_draft(box, session, code):
    uid = save(session, to=[ANN], text="x\n").uid
    plan = drafts.plan_draft_send(session, CONFIG, uid)
    box.fails["send"] = MailctlError("no", code=code)

    assert code_of(drafts.execute_draft_send, session, plan) == code
    assert uid in box.mail[DRAFTS]
    assert "remove" not in box.log


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("met_by", "reason", "log"),
    [
        ("append", drafts.NO_COPY_KEPT, ["send", "append"]),
        ("mark", "draft_not_removed", ["send", "append", "mark"]),
    ],
)
def test_a_login_refused_after_the_send_is_not_tried_again(
    box, session, met_by, reason, log
):
    """Red if removing the draft sends the password once more."""
    asked = box.put("INBOX", QUESTION)
    uid = save(session, answers=asked, folder="INBOX", text="x\n").uid
    plan = drafts.plan_draft_send(session, CONFIG, uid)
    box.log.clear()
    box.fails[met_by] = MailctlError("no", code="auth_failed")

    _, removal = drafts.execute_draft_send(session, plan)

    assert (removal.removed, removal.reason) == (False, reason)
    assert box.log == log


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"to": [ANN], "subject": "Hi"}, "text_empty"),
        ({"text": "x\n"}, "no_recipients"),
    ],
)
def test_an_unfinished_draft_is_not_sent(box, session, fields, code):
    uid = save(session, **fields).uid

    assert code_of(drafts.plan_draft_send, session, CONFIG, uid) == code


# ############################################################################
# Discarding, and a host that cannot remove one message
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_discard_removes_that_draft_alone(box, session):
    keep = save(session, text="keep\n").uid
    uid = by_another(box, "Content-Type: application/pdf")

    drafts.execute_discard(session, drafts.plan_discard(session, CONFIG, uid))

    assert list(box.mail[DRAFTS]) == [keep]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda box, uid: box.mail[DRAFTS].pop(uid), "no_such_message"),
        (
            lambda box, _: box.validity.update({DRAFTS: 43}),
            "uidvalidity_changed",
        ),
    ],
)
def test_a_discard_of_a_draft_that_changed_place_removes_nothing(
    box, session, change, code
):
    uid = save(session, text="x\n").uid
    plan = drafts.plan_discard(session, CONFIG, uid)
    box.log.clear()
    change(box, uid)

    assert code_of(drafts.execute_discard, session, plan) == code
    assert box.log == []


# ----------------------------------------------------------------------------
def test_a_discard_the_server_does_not_carry_out_is_an_error(box, session):
    uid = save(session, text="x\n").uid
    plan = drafts.plan_discard(session, CONFIG, uid)
    box.ignores.add("remove")

    assert code_of(drafts.execute_discard, session, plan) == "remove_not_kept"


# ----------------------------------------------------------------------------
def test_a_host_that_cannot_remove_one_message_is_asked_to_remove_none():
    box = Mailbox(one=False)
    session = opened(box)
    first = save(session, to=[ANN], text="x\n").uid
    kept = drafts.RemovalResult(False, drafts.REMOVE_UNSUPPORTED)

    assert save(session, replaces=first, text="y\n").replaced == kept
    assert (
        code_of(drafts.plan_discard, session, CONFIG, first)
        == "remove_unsupported"
    )

    plan = drafts.plan_draft_send(session, CONFIG, first)

    assert drafts.execute_draft_send(session, plan)[1] == kept
    assert "remove" not in box.log


# ############################################################################
# The CLI
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def run(box, monkeypatch, tmp_path, capsys):
    """Run ``mail draft ARGV`` on the mailbox: exit status, out, and err."""
    monkeypatch.setenv("MAILCTL_USER", ME)
    monkeypatch.setenv("MAILCTL_HOST", "mail.example.com")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    @contextmanager
    def connect(_config, _args, **_options):
        yield opened(box)

    monkeypatch.setattr(cli, "connect", connect)

    def call(*argv, stdin=""):
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        status = cli.main(["mail", "draft", *map(str, argv)])

        return status, *capsys.readouterr()

    return call


# ----------------------------------------------------------------------------
def test_the_commands_save_show_and_discard(box, run):
    status, out, _ = run(
        *("save", "--to", ANN, "--subject", "Hi", "--text", "-"), stdin="x\n"
    )
    (uid,) = box.mail[DRAFTS]

    assert status == 0
    assert out.endswith(f"Saved as draft {uid} in 'Drafts'.\n")

    _, out, _ = run("show", uid)

    assert ANN in out
    assert run("discard", uid)[0] == 1
    assert run("discard", uid, "--dry-run")[0] == 0
    assert uid in box.mail[DRAFTS]
    assert run("discard", uid, "--yes")[0] == 0
    assert box.mail[DRAFTS] == {}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("options", [(), ("--json",)])
def test_a_save_that_only_shows_writes_nothing(box, run, options):
    status, out, _ = run("save", "--subject", "Hi", "--dry-run", *options)

    assert status == 0
    assert "Hi" in out
    assert box.log == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ("--folder", "INBOX", "--subject", "x"),
        ("--uidvalidity", "42", "--subject", "x"),
        ("--replace", "1", "--answers", "1"),
    ],
)
def test_options_that_need_another_are_refused(box, run, argv):
    try:
        status = run("save", *argv)[0]

    except SystemExit as stop:
        status = stop.code

    assert status in (1, 2)
    assert box.log == []


# ----------------------------------------------------------------------------
def test_a_hostile_draft_is_shown_escaped(box, run):
    uid = by_another(
        box,
        "Subject: \x1b]0;owned\x07 h\u202ei",
        "To: \x1b[31mAnn\u202e at shop",
        "Content-Type: text/plain; charset=utf-8",
        body="\x1b[2Jgo\u202ene",
    )
    _, out, err = run("show", uid)

    assert not {"\x1b", "\u202e", "\x07"} & set(out + err)


# ----------------------------------------------------------------------------
def test_a_draft_left_after_its_send_exits_0_and_says_it_was_sent(box, run):
    """Red if a script that repeats a failed command would send it again."""
    run("save", "--to", ANN, "--subject", "Hi", "--text", "-", stdin="x\n")
    (uid,) = box.mail[DRAFTS]
    box.fails["remove"] = MailctlError("no", code="remove_failed")

    status, out, err = run("send", uid, "--yes")

    assert status == 0
    assert "Sent from" in out
    assert f"the message was sent, but draft {uid} in 'Drafts' is" in err
    assert "Do not send the draft again." in err

    status, _, err = run("send", uid, "--yes")

    assert status == 1
    assert "seems to have been sent already" in err
    assert "Nothing was sent" not in err
    assert len(box.sent) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("stop", "status", "words"),
    [
        (("send", KeyboardInterrupt()), 130, "may have been sent"),
        (("remove", KeyboardInterrupt()), 130, "and the draft removed, is"),
        (
            ("send", MailctlError("x", code="send_unconfirmed")),
            5,
            "",
        ),
        (("send", MailctlError("x", code="send_refused")), 1, ""),
    ],
)
def test_the_exit_status_says_whether_it_may_have_been_sent(
    box, run, stop, status, words
):
    run("save", "--to", ANN, "--subject", "Hi", "--text", "-", stdin="x\n")
    (uid,) = box.mail[DRAFTS]
    box.fails[stop[0]] = stop[1]

    got, _, err = run("send", uid, "--yes")

    assert got == status
    assert words in " ".join(err.split())


# ----------------------------------------------------------------------------
def test_an_error_before_the_message_goes_says_nothing_was_sent(
    box, run, monkeypatch
):
    """Red if the CLI says it may have been sent before the draft has been
    looked for again."""
    run("save", "--to", ANN, "--subject", "Hi", "--text", "-", stdin="x\n")
    (uid,) = box.mail[DRAFTS]

    def gone(*_):
        box.mail[DRAFTS].clear()

        return True

    monkeypatch.setattr(cli, "confirm", gone)
    status, _, err = run("send", uid)

    assert status == 1
    assert "Nothing was sent." in err
    assert "may have been sent" not in err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("folders", "one", "headers", "body", "fails", "why"),
    [
        (
            ("INBOX", DRAFTS),
            True,
            [],
            "x\r\n",
            {},
            "there is no sent folder to keep a copy in",
        ),
        (
            ("INBOX", DRAFTS),
            True,
            ["Message-ID: <h@x>", "Content-Type: text/html"],
            HTML,
            {},
            "it holds something",
        ),
        (("INBOX", DRAFTS, SENT), False, [], "x\r\n", {}, "cannot remove one"),
        (
            ("INBOX", DRAFTS, SENT),
            True,
            [],
            "x\r\n",
            {"append": MailctlError("full", code="append_failed")},
            "no copy of the message is known",
        ),
    ],
    ids=["no-sent-folder", "html-no-sent-folder", "no-uidplus", "no-copy"],
)
def test_a_draft_still_there_after_its_send_is_always_said_to_be(
    run, monkeypatch, folders, one, headers, body, fails, why
):
    """Red if a draft that stays, planned or not, could be sent again with
    nothing said, under ``--yes`` too."""
    box = Mailbox(folders=folders, one=one)
    box.fails.update(fails)

    @contextmanager
    def connect(_config, _args, **_options):
        yield opened(box)

    monkeypatch.setattr(cli, "connect", connect)
    uid = by_another(box, f"To: {ANN}", *headers, body=body)

    status, out, err = run("send", uid, "--yes")

    assert status == 0
    assert uid in box.mail[DRAFTS]
    assert f"the message was sent, and draft {uid} is still in 'Drafts'" in err
    assert why in err
    assert "Do not send the draft again." in err
    assert (
        "cannot tell whether this draft was sent before, or keep it from "
        "being sent again" in out
    ) == (SENT not in folders)
    assert ("The draft will stay" in out) == (not fails)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sender", "cautioned"),
    [("ceo@victim.example", True), (ME, False), (ALIAS, False)],
)
def test_a_from_only_the_draft_names_is_cautioned_about(
    box, run, monkeypatch, sender, cautioned
):
    """Never a refusal, and said under ``--yes`` too."""
    monkeypatch.setenv("MAILCTL_SEND_AS", ALIAS)
    uid = by_another(box, f"From: {sender}", f"To: {ANN}")

    plan = json.loads(run("send", uid, "--dry-run", "--json")[1])["plan"]
    status, _, err = run("send", uid, "--yes")

    assert status == 0
    assert ("not from your settings" in err) == cautioned
    assert plan["from"]["configured"] is not cautioned
    assert len(box.sent) == 1


# ----------------------------------------------------------------------------
def test_a_message_not_marked_as_a_draft_is_said_to_be(box, run, monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(
        cli, "confirm", lambda question, _yes: asked.append(question)
    )
    uid = box.put(DRAFTS, QUESTION)
    marked = by_another(box, f"To: {ANN}")
    said = "It is not marked as a draft"

    assert said in run("show", uid)[1]
    assert said in run("send", uid, "--dry-run")[1]
    assert said not in run("show", marked)[1]

    run("discard", uid)
    run("discard", marked)

    assert ["It is not marked as a draft." in item for item in asked] == [
        True,
        False,
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("stop", ["asked", "removing"])
def test_a_discard_cut_short_says_the_draft_may_be_gone(
    box, run, monkeypatch, stop
):
    """Only once the user has confirmed: until then nothing was done."""
    uid = by_another(box, f"To: {ANN}")
    box.fails["remove"] = KeyboardInterrupt()

    if stop == "asked":

        def ask(*_):
            raise KeyboardInterrupt

        monkeypatch.setattr(cli, "confirm", ask)

    status, _, err = run("discard", uid, "--yes")

    assert status == 130
    assert (f"Draft {uid} may have been deleted from 'Drafts'." in err) == (
        stop == "removing"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("stop", "words"),
    [
        ("append", "may have been saved in 'Drafts'. The earlier copy, draft"),
        ("remove", "may still be in 'Drafts'"),
    ],
)
def test_a_save_cut_short_names_the_earlier_copy(box, run, stop, words):
    run("save", "--subject", "Hi")
    (uid,) = box.mail[DRAFTS]
    box.fails[stop] = KeyboardInterrupt()

    status, _, err = run("save", "--replace", uid, "--subject", "New")

    assert status == 130
    assert words in err
    assert f"The earlier copy, draft {uid}," in err


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("flags", "gone", "words"),
    [
        ([], False, "is still in 'Drafts': it is not marked as a draft"),
        (["\\Draft"], True, "was already gone"),
    ],
)
def test_a_save_says_what_became_of_the_earlier_copy(
    box, run, flags, gone, words
):
    uid = box.put(DRAFTS, QUESTION, flags)

    if gone:
        put = box.put
        box.put = lambda *given: box.mail[DRAFTS].clear() or put(*given)

    status, _, err = run("save", "--replace", uid, "--subject", "New")

    assert status == 0
    assert f"draft {uid}, the earlier copy, {words}" in err


# ############################################################################
# The API
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.fixture
def ask(session, monkeypatch):
    """Send one request to the server's own process, on the mailbox."""
    server, out = served()
    monkeypatch.setattr(server, "_open", lambda: (session, CONFIG))

    def call(method: str, **params) -> dict:
        server.handle(request(1, method, params))

        return json.loads(out.getvalue().splitlines()[-1])

    return call


# ----------------------------------------------------------------------------
def carry_out(ask, method: str, **params) -> dict:
    plan = ask(f"{method}.plan", **params)["result"]

    return ask(f"{method}.execute", plan_id=plan["plan_id"])


# ----------------------------------------------------------------------------
def test_the_api_saves_shows_and_discards(box, ask):
    first = carry_out(ask, "mail.draft.save", to=[ANN], text="x\n")["result"]
    uid = first["result"]["uid"]
    second = carry_out(
        ask, "mail.draft.save", replaces=uid, uidvalidity=42, subject="Hi"
    )["result"]["result"]

    assert first["result"]["replaced"] is None
    assert second["replaced"] == {
        "removed": True,
        "reason": None,
        "error": None,
    }

    shown = ask("mail.draft.show", uid=second["uid"])["result"]["draft"]

    assert (shown["subject"], shown["body"]) == ("Hi", "x\n")

    gone = carry_out(ask, "mail.draft.discard", uid=second["uid"])

    assert gone["result"]["result"]["removed"] is True
    assert box.mail[DRAFTS] == {}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "params",
    [
        {"replaces": 1, "answers": 1},
        {"folder": "INBOX"},
        {"uidvalidity": 42},
        {"password": SENTINEL},
    ],
)
def test_the_api_refuses_parameters_that_do_not_go_together(box, ask, params):
    answer = ask("mail.draft.save.plan", text="x", **params)

    assert answer["error"]["code"] == -32602
    assert SENTINEL not in json.dumps(answer)


# ----------------------------------------------------------------------------
def test_the_api_reports_a_draft_left_after_its_send_as_sent(box, ask):
    done = carry_out(ask, "mail.draft.save", to=[ANN], text="x\n")
    uid = done["result"]["result"]["uid"]
    box.fails["remove"] = MailctlError("no", code="remove_failed")

    result = carry_out(ask, "mail.draft.send", uid=uid)["result"]["result"]

    assert result["sent"] is True
    assert result["draft"]["removed"] is False
    assert result["draft"]["error"]["code"] == "draft_not_removed"
    assert "Do not send the draft again" in result["draft"]["notice"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "error", "sent"),
    [
        (None, None, False),
        ("send", MailctlError("x", code="send_refused"), False),
        ("send", MailctlError("x", code="send_unconfirmed"), None),
        ("send", ValueError("unforeseen"), None),
    ],
)
def test_an_api_error_says_whether_the_draft_was_sent(
    box, ask, method, error, sent
):
    done = carry_out(ask, "mail.draft.save", to=[ANN], text="x\n")
    uid = done["result"]["result"]["uid"]
    plan = ask("mail.draft.send.plan", uid=uid)["result"]

    if method is None:
        del box.mail[DRAFTS][uid]

    else:
        box.fails[method] = error

    answer = ask("mail.draft.send.execute", plan_id=plan["plan_id"])

    assert answer["error"]["data"]["sent"] is sent


# ----------------------------------------------------------------------------
def test_a_password_refused_at_the_removal_is_forgotten(box, ask, monkeypatch):
    """Red if the next request sends the refused password again."""
    forgotten: list[int] = []
    monkeypatch.setattr(
        Config,
        "forget_prompted_password",
        lambda _self: forgotten.append(1),
    )
    done = carry_out(ask, "mail.draft.save", to=[ANN], text="x\n")
    box.fails["remove"] = MailctlError("no", code="auth_failed")

    carry_out(ask, "mail.draft.send", uid=done["result"]["result"]["uid"])

    assert forgotten == [1]
