"""Which address a delivered message came in for, as MXroute writes it.

Offline, for the dialect. Exim takes a message in and hands it to Dovecot
over LMTP. Exim names the address the sender's server gave it; everything
Dovecot adds, ``Delivered-To`` included, names the mailbox, whichever of its
addresses that was. Observed on one account (#532 - the sent-to headers).
"""

import re
from collections.abc import Mapping, Sequence

__all__ = ["delivery_headers"]

# Read in a Received line without its date. ``for`` counts only as the last
# clause, where Exim writes it: the text before it quotes what the sending
# server said, so it may hold a ``for`` a stranger wrote.
LMTP = re.compile(r"\swith\s+lmtp", re.IGNORECASE)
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

    if received and LMTP.search(received[0]):
        del received[0]

    if received and (match := FOR.search(received[0])):
        found.append(("Received", match[1]))

    return tuple(found)
