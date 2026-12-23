"""The documents ``config.test`` and ``server.test`` answer, as the API
sends them, for the tests of what the TUI says of them. Not a test module.
"""

import copy
from typing import Any

DEFAULT = {"kind": "default", "name": None, "path": None}
FILED = {"kind": "config file", "name": "host", "path": "/c/config.toml"}
DERIVED = {"kind": "derived", "name": "host", "path": None}

LOST = {
    "message": "cannot reach mail.example.com:993 -- timed out. Check the "
    "IMAP host and port settings.",
    "code": "connection_failed",
    "fields": {},
}
REFUSED = {
    "message": "the server refused the login for user@example.com",
    "code": "auth_failed",
    "fields": {},
}

CHECKED: dict[str, Any] = {
    "version": 2,
    "test": {
        "provider": "stub",
        "sources": [FILED, {**DEFAULT, "kind": "environment"}],
        "settings": [
            {"name": "provider", "value": "stub", "source": DEFAULT},
            {"name": "host", "value": "mail.example.com", "source": FILED},
            {"name": "user", "value": "user@example.com", "source": FILED},
            {"name": "source_folder", "value": "INBOX", "source": DEFAULT},
        ],
        "password": {
            "state": "set (via command)",
            "source": {**FILED, "name": "password_cmd"},
            "error": None,
        },
        "connection": [
            {
                "label": "IMAP",
                "value": "mail.example.com:993",
                "sources": {"host": DERIVED, "port": DEFAULT},
            },
            {
                "label": "Sieve",
                "value": "mail.example.com:4190 (tls=starttls)",
                "sources": {"host": DEFAULT, "port": DEFAULT},
            },
        ],
        "mail": {
            "address": {"host": "mail.example.com", "port": 993},
            "connected": True,
            "tried": True,
            "error": None,
            "delimiter": ".",
            "folders": 12,
            "unsubscribed": ["Junk", "spam"],
            "facts": [],
        },
        "rules": {
            "address": {"host": "mail.example.com", "port": 4190},
            "connected": True,
            "tried": True,
            "error": None,
        },
    },
}


# ----------------------------------------------------------------------------
def extension(name: str, advertised: bool, required: bool, by=None) -> dict:
    return {
        "name": name,
        "advertised": advertised,
        "required": required,
        "enabled": advertised and by is None,
        "disabled_by": by,
    }


NO_FILTERING = (
    "no -- no server-side retroactive filtering.\n"
    "mailctl's client-side pass is the only option here."
)

TESTED: dict[str, Any] = {
    "version": 2,
    "test": {
        **{
            key: CHECKED["test"][key]
            for key in ("provider", "sources", "settings", "connection")
        },
        "password": {"state": "set", "source": None},
        "mail": {
            "delimiter": ".",
            "folders": 12,
            "unsubscribed": ["Junk", "spam"],
            "facts": [
                {"label": "MOVE", "value": "yes"},
                {"label": "FILTER=SIEVE", "value": NO_FILTERING},
            ],
        },
        "rules": {
            "extensions": [
                extension("fileinto", True, True),
                extension("body", False, True),
                extension("regex", False, False),
                extension("mailbox", True, False, FILED),
            ],
            "disabled_extensions_source": FILED,
            "active": "managesieve",
            "others": [],
        },
        "unrecognised": ["mail"],
        "baseline": None,
        "notes": ["The first note.\nIts second line.", "The second note."],
    },
}


# ----------------------------------------------------------------------------
def document(**servers) -> dict:
    """``CHECKED`` with each of ``servers`` failing with its error."""
    made = copy.deepcopy(CHECKED)

    for name, error in servers.items():
        kept = made["test"][name]["address"]
        made["test"][name] = {
            "address": kept,
            "connected": False,
            "tried": True,
            "error": error,
        }

    return made
