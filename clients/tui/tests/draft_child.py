"""The real API over a mailbox held in memory, whose folder for drafts
changes as it is saved to, for the one test that needs it (#544 - drafts in
the TUI). Run as a program, as ``api_child.py`` is, with the file to write
what is held at the end in ``DRAFT_CHILD_STATE``. No network is used.
"""

import json
import os
import socket
import sys
from contextlib import contextmanager
from pathlib import Path

REPO_TESTS = Path(__file__).resolve().parents[3] / "tests"


# ----------------------------------------------------------------------------
def refuse_network(*_args, **_kwargs):
    raise AssertionError("a test reached for the network")


# ----------------------------------------------------------------------------
def main() -> int:
    sys.path.insert(0, str(REPO_TESTS))
    socket.socket.connect = refuse_network  # type: ignore[method-assign]

    # Of the repository's own suite, which only this process may import.
    from test_utilities_drafts import (  # pyright: ignore[reportMissingImports]
        Mailbox,
    )

    from mailctl import (  # pyright: ignore[reportMissingImports]
        api,
        engine,
    )
    from mailctl.providers.mxroute import (  # pyright: ignore[reportMissingImports]
        MXROUTE,
    )

    class Listed(Mailbox):
        """Lists each folder as it stands, with its flags; the double
        under it searches the messages it last fetched."""

        def search_messages(self, folder, expression):
            return sorted(self.mail[folder])

        def fetch_summaries(self, uids, folder):
            self.flags = {uid: self.mail[folder][uid][1] for uid in uids}

            return self.fetch_headers(uids, folder)

    box = Listed()
    # Its own rules are in the form of the doubles' host, not of this one.
    box.scripts = {"main": ""}

    @contextmanager
    def connect(_config, **_options):
        yield engine.Session(MXROUTE, box)

    engine.connect = connect
    ended = api.main(sys.argv[1:])
    held = {
        "drafts": len(box.mail["Drafts"]),
        "sent": [
            source.decode("latin-1") for source, _ in box.mail["Sent"].values()
        ],
    }
    Path(os.environ["DRAFT_CHILD_STATE"]).write_text(
        json.dumps(held), encoding="utf-8"
    )

    return ended


if __name__ == "__main__":
    sys.exit(main())
