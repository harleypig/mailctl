"""``mailctl filter extend`` against a real Dovecot + Pigeonhole (#598).

The point of taking a match from a message is that the filter then takes
mail like it, so the same message is delivered again and has to be filed.
"""

import uuid

import pytest

pytestmark = pytest.mark.container

# "hosts" stands for the three ways a filter compares; its neighbours file
# nothing here and must come through as they are.
SCRIPT = """require ["fileinto"];
# rule:[first]
if anyof (header :contains "subject" "zzz-first") {
    discard;
    stop;
}
# rule:[hosts]
if allof (header :COMPARE "subject" "zzz-hosts") {
    fileinto "Hosts";
    stop;
}
# rule:[last]
if anyof (header :contains "subject" "zzz-last") {
    discard;
    stop;
}
"""


# ----------------------------------------------------------------------------
def message() -> bytes:
    return (
        f"From: GitHub <noreply@github.com>\r\n"
        f"List-Id: some repo <repo.github.com>\r\n"
        f"Subject: New issue\r\n"
        f"Message-ID: <{uuid.uuid4().hex}@example.test>\r\n"
        f"\r\n"
        f"Body.\r\n"
    ).encode()


# ----------------------------------------------------------------------------
def count(account, folder: str) -> int:
    with account.imap() as client:
        client.select_folder(folder, readonly=True)

        return len(client.search("ALL"))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("compare", ["contains", "is", "matches"])
def test_the_extended_filter_files_the_message_it_was_extended_from(
    account, compare
):
    """Red if the value taken is not one the server matches under the
    filter's own comparison, if a filter saved with one row as "every" is
    left needing both, or if a neighbour is lost."""
    with account.imap() as client:
        client.create_folder("Hosts")

    account.seed_script("managesieve", SCRIPT.replace("COMPARE", compare))
    uid = account.append("INBOX", message())

    result = account.run("filter", "extend", "hosts", "--like", str(uid))

    assert result.code == 0, result.err + result.out

    stored = account.script("managesieve")
    names = [
        line for line in stored.splitlines() if line.startswith("# rule:")
    ]

    assert names == ["# rule:[first]", "# rule:[hosts]", "# rule:[last]"]
    assert "zzz-first" in stored and "zzz-last" in stored

    account.deliver(message(), "noreply@github.com")

    assert count(account, "Hosts") == 1
    assert count(account, "INBOX") == 1
