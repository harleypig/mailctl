"""A command that sends, in a process of its own, for the tests that need
the interpreter's exit status: a double takes the message, and the network
is never used.

Run as ``reply_child.py SENDS BREAKS HAPPENS COMMAND ...``. ``SENDS`` is a
file that gets a line per message sent. ``BREAKS`` names the streams, "out",
"err", or "out,err", that stop taking anything as the server takes the
message. ``HAPPENS`` is a key of ``ERRORS``, or "nothing". ``COMMAND`` is
the command line, less where the text is and the consent to send it.
"""

import os
import sys
from contextlib import contextmanager

from test_providers import FakeTransport

from mailctl import MailctlError, cli
from mailctl.engine import Session
from mailctl.providers.mxroute import MXROUTE

STREAMS = {"out": 1, "err": 2}

# What is raised once the message is recorded, by the step it is raised at.
# "coded" is an error nothing is known to raise there.
ERRORS = {
    "unconfirmed": ("send", MailctlError("lost", code="send_unconfirmed")),
    "coded": ("send", MailctlError("no", code="internal_error")),
    "interrupt": ("copy", KeyboardInterrupt()),
    "quota": ("copy", MailctlError("no", code="append_failed")),
    "closing": ("close", MailctlError("no", code="connection_failed")),
}


# ----------------------------------------------------------------------------
def main() -> int:
    sends, breaks, happens, *command = sys.argv[1:]
    stops_at, error = ERRORS.get(happens, ("", None))

    def reach(step: str) -> None:
        if step == stops_at and error is not None:
            raise error

    class Breaking(FakeTransport):
        """Takes the message, and breaks the output as it does."""

        def __init__(self, args):
            super().__init__()
            self.progress = cli.progress_from_args(args)

        def send_message(self, sender, recipients, source):
            with open(sends, "a", encoding="utf-8") as record:
                record.write("sent\n")

            full = os.open("/dev/full", os.O_WRONLY)

            for name in breaks.split(","):
                if name in STREAMS:
                    os.dup2(full, STREAMS[name])

            self.progress("smtp", "the server has the message")
            reach("send")

            return "taken"

        def append_message(self, folder, source, flags):
            reach("copy")

    @contextmanager
    def connect(_config, args, **_options):
        yield Session(MXROUTE, Breaking(args))

        reach("close")

    cli.connect = connect

    return cli.main([*command, "--text", "-", "--yes"])


if __name__ == "__main__":
    sys.exit(main())
