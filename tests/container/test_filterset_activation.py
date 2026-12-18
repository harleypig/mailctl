"""``filterset activate`` and ``filterset deactivate`` against a real
Dovecot + Pigeonhole (#551).

Which filter set runs is read back with sievelib's own client, and what
runs is shown by mail: a message handed to ``dovecot-lda`` is filed by the
active set's rule, and after a deactivate by no rule at all. Each set's
bytes are read off the container's disk, since a switch uploads nothing
and must change none.
"""

import uuid

import pytest

pytestmark = pytest.mark.container

# Two sets with one rule each, filing the same mail into different folders,
# so where a message lands says which set ran.
YARN = """require ["fileinto"];
# rule:[yarn]
if header :contains "subject" "yarn"
{
\tfileinto "Yarn";
\tstop;
}
"""
CRAFT = YARN.replace('"Yarn"', '"Craft"')


# ----------------------------------------------------------------------------
def message(subject: str) -> bytes:
    return (
        f"From: shop@example.test\r\n"
        f"Subject: {subject}\r\n"
        f"Message-ID: <{uuid.uuid4().hex}@example.test>\r\n"
        f"\r\n"
        f"Body.\r\n"
    ).encode()


# ----------------------------------------------------------------------------
def subjects_in(account, folder: str) -> list[str]:
    """The subjects in ``folder``, read without marking anything seen."""
    with account.imap() as client:
        client.select_folder(folder, readonly=True)
        uids = client.search("ALL")

        if not uids:
            return []

        fetched = client.fetch(uids, ["BODY.PEEK[HEADER.FIELDS (SUBJECT)]"])

    return sorted(
        data[b"BODY[HEADER.FIELDS (SUBJECT)]"]
        .decode()
        .removeprefix("Subject: ")
        .strip()
        for data in fetched.values()
    )


# ----------------------------------------------------------------------------
def seeded(account) -> dict[str, bytes]:
    """Both sets stored, ``yarn-set`` active, and both target folders made;
    returns each set's bytes as Pigeonhole wrote them."""
    with account.imap() as client:
        for folder in ("Yarn", "Craft"):
            client.create_folder(folder)

    account.seed_script("craft-set", CRAFT, activate=False)
    account.seed_script("yarn-set", YARN)

    assert account.active_script() == "yarn-set"

    return {
        name: account.script_bytes(name) for name in ("yarn-set", "craft-set")
    }


# ----------------------------------------------------------------------------
def test_activate_switches_the_set_that_files_new_mail(account):
    """Red if the switch is not made, if either set's bytes change, if the
    set stood down is not backed up byte for byte, or if new mail is still
    filed by the old set's rule."""
    stored = seeded(account)

    dry = account.run("filterset", "activate", "craft-set", "--dry-run")

    assert dry.code == 0, dry.err + dry.out
    assert account.active_script() == "yarn-set"

    result = account.run("filterset", "activate", "craft-set", "--yes")

    assert result.code == 0, result.err + result.out
    assert account.active_script() == "craft-set"
    assert {name: account.script_bytes(name) for name in stored} == stored

    backups = list(account.backup_dir.iterdir())

    assert [path.name.split("-2")[0] for path in backups] == ["yarn-set"]
    assert backups[0].read_bytes() == stored["yarn-set"]

    account.deliver(message("yarn sale"), "shop@example.test")

    assert subjects_in(account, "Craft") == ["yarn sale"]
    assert subjects_in(account, "Yarn") == []


# ----------------------------------------------------------------------------
def test_deactivate_leaves_none_active_and_new_mail_unfiltered(account):
    """Red if the dry run does not say no filter will run on new mail, if
    a set is still active afterwards, if a set is removed or changed, or
    if new mail is still filed."""
    stored = seeded(account)

    dry = account.run("filterset", "deactivate", "--dry-run")

    assert dry.code == 0, dry.err + dry.out
    assert "no filter will run on new mail" in dry.out
    assert account.active_script() == "yarn-set"

    result = account.run("filterset", "deactivate", "--yes")

    assert result.code == 0, result.err + result.out
    assert account.active_script() is None
    assert {name: account.script_bytes(name) for name in stored} == stored

    account.deliver(message("yarn sale"), "shop@example.test")

    assert subjects_in(account, "INBOX") == ["yarn sale"]
    assert subjects_in(account, "Yarn") == []
    assert subjects_in(account, "Craft") == []

    again = account.run("filterset", "activate", "yarn-set", "--yes")

    assert again.code == 0, again.err + again.out
    assert account.active_script() == "yarn-set"
