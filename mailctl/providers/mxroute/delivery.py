"""Which address a delivered message came in for, as MXroute writes it.

Offline, for the dialect. Exim takes a message in and hands it to Dovecot
over LMTP. Exim names the address the sender's server gave it; everything
Dovecot adds, ``Delivered-To`` included, names the mailbox, whichever of its
addresses the message was sent to. Observed on one account (#532 - the
sent-to headers).

``Envelope-to`` is trusted because the host writes it. Where the host wrote
none, one the sender wrote would be believed, so a front-end shows the header
beside the address (R30 of the design on #486).
"""

import re
from collections.abc import Mapping, Sequence

__all__ = ["delivery_headers"]

# Read in a Received line without its date. The line quotes what the sending
# server said, so a stranger may have written a ``for`` or a ``with LMTP`` in
# it. ``with`` therefore counts only straight after ``from`` and ``by``, less
# their comments, and ``for`` only as the last clause, where Exim writes it.
# The host's own newest line was seen to say ``with LMTP``, and the one below
# it ``with esmtps`` (verified 2026-12-28).
COMMENTS = r"(?:\s+\([^()]*\))*"
LMTP = re.compile(
    rf"\s*from\s+\S+{COMMENTS}\s+by\s+\S+{COMMENTS}\s+with\s+lmtp",
    re.IGNORECASE,
)
FOR = re.compile(r"\sfor\s+<?([^\s<>]+)>?$", re.IGNORECASE)


# ----------------------------------------------------------------------------
def delivery_headers(
    headers: Mapping[str, Sequence[str]],
) -> tuple[tuple[str, str], ...]:
    """``Envelope-to``, then the ``for`` of the Received line Exim added
    when it took the message in.

    ``To`` and ``Cc`` are not among them: they are what the sender wrote,
    and name no address of the mailbox's for a list's message or a Bcc.
    """
    found = []

    if envelope := headers.get("envelope-to"):
        found.append(("Envelope-to", ", ".join(envelope)))

    # Only the newest line can be the LMTP one, and no line older than
    # Exim's is read: those are other servers', and may name a list.
    received = [
        line.rpartition(";")[0].rstrip()
        for line in headers.get("received", ())
    ]

    if received and LMTP.match(received[0]):
        del received[0]

    if received and (match := FOR.search(received[0])):
        found.append(("Received", match[1]))

    return tuple(found)
