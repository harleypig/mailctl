"""The ``mxroute`` provider: what MXroute can do, and the halves that do it.

ManageSieve for rules, IMAP for mail, and SMTP submission to send. The
dialect (``dialect.py``) speaks Sieve in Roundcube's rule-name form,
offline; the transport (``transport.py``) talks to the three servers.

Selection -- which delivered messages a rule matches -- is the transport's
IMAP ``SEARCH``, re-checked by the utilities against the real Sieve
semantics. It moves to the Sieve interpreter of ADR 0004 once that exists.
"""

from ...config import (
    DEFAULT_IMAP_PORT,
    DEFAULT_SIEVE_PORT,
    DEFAULT_SIEVE_TLS,
    DEFAULT_SMTP_PORT,
)
from ..base import (
    ALLOWED,
    COPY,
    DELETE,
    DISCARD,
    FILEINTO,
    FLAG,
    KEEP,
    LEAVE,
    MOVE,
    NEEDS_HOST_SETTING,
    NOT_ALLOWED,
    OTHER_DOMAIN,
    OWN_ADDRESS,
    SAME_DOMAIN,
    Provider,
    ProviderCapabilities,
    SendAsTerms,
)
from .dialect import MxrouteDialect
from .imap import STARTTLS_PORT
from .smtp import STARTTLS_PORTS
from .transport import MxrouteTransport

__all__ = ["MXROUTE"]

SEND_AS_ALIAS = "https://docs.mxroute.com/docs/send-as-alias.html"
SMTP_REJECTIONS = (
    "https://docs.mxroute.com/docs/troubleshooting/smtp-rejections.html"
)

MXROUTE = Provider(
    name="mxroute",
    capabilities=ProviderCapabilities(
        ordering=True,
        stop=True,
        rule_sets=True,
        # Roundcube's form, `if false # <test>` (RECORD.md).
        disable=True,
        # The name in Roundcube's `# rule:[NAME]` marker (RECORD.md).
        rename=True,
        actions=frozenset((FILEINTO, DISCARD, FLAG, KEEP)),
        extensions=True,
        # The query is IMAP SEARCH syntax (RFC 3501 section 6.4.4).
        raw_query=True,
        # IMAP STORE +FLAGS / -FLAGS (RFC 3501 section 6.4.6).
        mark=True,
        # IMAP LIST-STATUS (RFC 5819), where the server advertises it.
        folder_counts=True,
        # IMAP's UIDVALIDITY, reported by SELECT and EXAMINE (RFC 9051
        # section 2.3.1.1).
        uidvalidity=True,
        # Roundcube draws its folder tree from LSUB (RECORD.md).
        folder_visibility=True,
        # SMTP submission (RECORD.md, *Sending mail*).
        send=True,
        settings={
            "host": "MXroute server hostname, for mail and filters alike",
            "imap_host": "the IMAP server's hostname, where it differs "
            "from host; default host",
            "imap_port": f"the IMAP port: {STARTTLS_PORT} is STARTTLS, any "
            f"other implicit TLS; default {DEFAULT_IMAP_PORT}",
            "sieve_port": "the ManageSieve port; default "
            f"{DEFAULT_SIEVE_PORT}",
            "sieve_tls": "how the ManageSieve connection is secured: "
            "STARTTLS, implicit TLS (ssl), or none; default "
            f"{DEFAULT_SIEVE_TLS}",
            "smtp_host": "the hostname of the server that sends mail, where "
            "it differs from host; default host. No command sends mail yet",
            "smtp_port": "the port for sending mail: "
            f"{' and '.join(map(str, sorted(STARTTLS_PORTS)))} are STARTTLS, "
            f"any other implicit TLS; default {DEFAULT_SMTP_PORT}. No command "
            "sends mail yet",
        },
        # Sieve runs every rule unless one stops (RFC 5228 section 3.3):
        # two moves file two copies, and a deleted message is still filed
        # by a later move, so those stop; a rule that only marks or flags
        # and stops keeps the rule that files the message from seeing it.
        usual_stop={MOVE: True, COPY: True, LEAVE: False, DELETE: True},
    ),
    dialect=MxrouteDialect,
    transport=MxrouteTransport,
    # "Recognized Folder Aliases" on the page below, read 2026-12-22. How the
    # server marks such a folder is not documented (RECORD.md).
    folder_aliases={
        "spam": "junk",
        "Spam": "junk",
        "Sent Messages": "sent",
        "Sent Items": "sent",
        "Archive": "archive",
        "Archives": "archive",
    },
    folder_aliases_reference=(
        "https://docs.mxroute.com/docs/default-folders.html"
    ),
    # As documented (RECORD.md, *Sending mail*). One account's server took a
    # send as an alias with the setting off, and one as an address on another
    # domain (#531 - send as an alias), so the last two are a caution, never
    # a reason to refuse a send.
    send_as={
        OWN_ADDRESS: SendAsTerms(ALLOWED, SMTP_REJECTIONS),
        SAME_DOMAIN: SendAsTerms(NEEDS_HOST_SETTING, SEND_AS_ALIAS),
        OTHER_DOMAIN: SendAsTerms(NOT_ALLOWED, SEND_AS_ALIAS),
    },
)
