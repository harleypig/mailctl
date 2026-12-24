"""``folder.list`` asked again on one connection to a real server (#681).

Only a server shows that a second LIST on a connection already open says
what another client changed since the first. The other client here is the
oracle, on a connection of its own.
"""

import os
import sys

import pytest
from api_support import Client

pytestmark = pytest.mark.container


# ----------------------------------------------------------------------------
def test_a_folder_changed_by_another_client_shows_in_the_next_answer(
    account, tmp_path
):
    """Red if a second answer repeats the first after a folder was made,
    renamed, or removed elsewhere."""
    client = Client(
        [sys.executable, "-m", "mailctl.api"], {**os.environ}, tmp_path
    )

    def names() -> set[str]:
        listed = client.request("folder.list", {"counts": True})["result"]

        return {item["name"] for item in listed["folders"]}

    try:
        assert "result" in client.request("initialize")

        before = names()

        with account.imap() as other:
            other.create_folder("Made")
            made = names()

            other.rename_folder("Made", "Renamed")
            renamed = names()

            other.delete_folder("Renamed")
            removed = names()

        client.close()

    finally:
        if client.process.poll() is None:
            client.process.kill()
            client.process.wait()

    assert made == before | {"Made"}
    assert renamed == before | {"Renamed"}
    assert removed == before
