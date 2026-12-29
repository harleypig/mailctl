"""``mailctl mail reply`` in a process of its own, for the tests that need
the interpreter's exit status: a double takes the message, and the network
is never used.

Run as ``reply_child.py SENDS BREAK_AT``. ``SENDS`` is a file that gets a
line per message sent. With ``BREAK_AT`` "accepted", standard output stops
taking anything as the server takes the message; with "both", standard
error does too.
"""

import os
import sys
from contextlib import contextmanager

from test_providers import FakeTransport

from mailctl import cli
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE


# ----------------------------------------------------------------------------
def main() -> int:
    sends, break_at = sys.argv[1:]

    class Breaking(FakeTransport):
        """Takes the message, and breaks the output as it does."""

        def send_message(self, sender, recipients, source):
            with open(sends, "a", encoding="utf-8") as record:
                record.write("sent\n")

            full = os.open("/dev/full", os.O_WRONLY)

            if break_at in ("accepted", "both"):
                os.dup2(full, 1)

            if break_at == "both":
                os.dup2(full, 2)

            return "taken"

    @contextmanager
    def connect(*_args, **_options):
        yield Session(MXROUTE, Breaking())

    cli.connect = connect

    return cli.main(["mail", "reply", "7", "--text", "-", "--yes"])


if __name__ == "__main__":
    sys.exit(main())
