"""``mailctl folder rename`` against a real Dovecot + Pigeonhole (#5).

The issue's by-hand rename checked LIST and STATUS, both passed, and the
folder had still vanished from webmail: RENAME had left it unsubscribed.
So everything here is read back with the libraries' own clients -- LIST,
LSUB, STATUS, and the script file Pigeonhole wrote -- never with mailctl.
"""

import uuid

import pytest

pytestmark = pytest.mark.container

# Two rules filing into the folder and one under it, and one rule and a
# hand comment that the rename must leave byte for byte.
SCRIPT = """require ["fileinto"];
# rule:[lists]
if header :contains "subject" "list"
{
\tfileinto "Lists.Old";
\tstop;
}
# written by hand, keep me
# rule:[keep]
if header :contains "subject" "keep"
{
    fileinto   "Keep" ;
}
# rule:[kid]
if header :contains "subject" "kid"
{
\tfileinto "Lists.Old.Kid";
}
"""


# ----------------------------------------------------------------------------
def message(subject: str) -> bytes:
    return (
        f"From: someone@example.test\r\n"
        f"Subject: {subject}\r\n"
        f"Message-ID: <{uuid.uuid4().hex}@example.test>\r\n"
        f"\r\n"
        f"Body.\r\n"
    ).encode()


# ----------------------------------------------------------------------------
def test_rename_folder_moves_subscribes_and_repoints(account):
    """Red if RENAME is not sent or does not take the subfolder along, if
    either new name is left out of LSUB or an old one left in it, if the
    message count changes, if a rule still files into an old name, or if
    any byte of the script other than the two folder names moves -- the
    hand comment and the oddly spaced rule included."""
    with account.imap() as client:
        for folder in ("Lists.Old", "Lists.Old.Kid", "Keep"):
            client.create_folder(folder)
            client.subscribe_folder(folder)

    for number in range(3):
        account.append("Lists.Old", message(f"list {number}"))

    account.seed_script("managesieve", SCRIPT)
    before = account.script_bytes("managesieve")

    result = account.run("folder", "rename", "Lists/Old", "Lists/New", "--yes")

    assert result.code == 0, result.err + result.out
    assert "FAIL" not in result.out

    with account.imap() as client:
        listed = {name for _, _, name in client.list_folders()}
        subscribed = {name for _, _, name in client.list_sub_folders()}
        count = client.folder_status("Lists.New", ["MESSAGES"])[b"MESSAGES"]

    assert {"Lists.New", "Lists.New.Kid", "Keep"} <= listed
    assert not {"Lists.Old", "Lists.Old.Kid"} & listed
    assert {"Lists.New", "Lists.New.Kid", "Keep"} <= subscribed
    assert not {"Lists.Old", "Lists.Old.Kid"} & subscribed
    assert count == 3

    assert account.script_bytes("managesieve") == before.replace(
        b'"Lists.Old";', b'"Lists.New";'
    ).replace(b'"Lists.Old.Kid"', b'"Lists.New.Kid"')
    assert account.active_script() == "managesieve"


# ----------------------------------------------------------------------------
def test_rename_folder_with_no_filter_set_succeeds(account):
    """#723. Red if the read-back asks the server for a filter set it does
    not hold: the folder moved, and the command exited 1."""
    with account.imap() as client:
        client.create_folder("Lists.Old")
        client.subscribe_folder("Lists.Old")

    assert account.active_script() is None

    result = account.run("folder", "rename", "Lists/Old", "Lists/New", "--yes")

    assert result.code == 0, result.err + result.out
    assert "FAIL" not in result.out

    with account.imap() as client:
        listed = {name for _, _, name in client.list_folders()}

    assert "Lists.New" in listed
    assert "Lists.Old" not in listed


# ----------------------------------------------------------------------------
def test_rename_folder_refuses_an_existing_name_and_changes_nothing(account):
    """Red if a rename onto an existing folder is sent to the server, or
    the script is touched on the way to refusing it."""
    with account.imap() as client:
        for folder in ("Lists.Old", "Taken"):
            client.create_folder(folder)

    account.seed_script("managesieve", SCRIPT)
    before = account.script_bytes("managesieve")

    result = account.run("folder", "rename", "Lists/Old", "Taken", "--yes")

    assert result.code == 1
    assert "'Taken' already exists" in result.err

    with account.imap() as client:
        listed = {name for _, _, name in client.list_folders()}

    assert {"Lists.Old", "Taken"} <= listed
    assert account.script_bytes("managesieve") == before


# ----------------------------------------------------------------------------
def test_a_folder_that_only_holds_folders_is_renamed(account):
    """#591. Red if its messages are counted, which Dovecot refuses, or a
    folder under it is left behind."""
    with account.imap() as client:
        client.create_folder("Money.Shop")
        client.subscribe_folder("Money.Shop")

    account.seed_script("managesieve", SCRIPT)

    result = account.run("folder", "rename", "Money", "Cash", "--yes")

    assert result.code == 0, result.err + result.out
    assert "FAIL" not in result.out

    with account.imap() as client:
        listed = {name for _, _, name in client.list_folders()}
        subscribed = {name for _, _, name in client.list_sub_folders()}

    assert "Cash.Shop" in listed
    assert not {"Money", "Money.Shop"} & listed
    assert "Cash.Shop" in subscribed
    assert "Money.Shop" not in subscribed


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("beside", "name", "made"),
    [
        ("Work", "Work/2026", "Work.2026"),
        ("INBOX.Lists", "Lists/New", "INBOX.Lists.New"),
    ],
)
def test_a_new_folder_goes_under_the_parent_that_exists(
    account, beside, name, made
):
    """#591. Red if it starts a second parent of the same name."""
    with account.imap() as client:
        client.create_folder(beside)

    result = account.run("folder", "create", name, "--yes")

    assert result.code == 0, result.err

    with account.imap() as client:
        listed = {found for _, _, found in client.list_folders()}

    assert listed == {"INBOX", beside, made}


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["Old.Sub", "Old/Sub"])
def test_a_subscription_whose_folder_is_gone_can_be_removed(account, name):
    """#591. Red if the name is taken as a folder under INBOX.Old."""
    with account.imap() as client:
        client.create_folder("INBOX.Old")
        client.create_folder("Old.Sub")
        client.subscribe_folder("Old.Sub")
        client.delete_folder("Old.Sub")

        assert "Old.Sub" in {found for *_, found in client.list_sub_folders()}

    result = account.run("folder", "unsubscribe", name)

    assert result.code == 0, result.err

    with account.imap() as client:
        assert "Old.Sub" not in {
            found for *_, found in client.list_sub_folders()
        }
