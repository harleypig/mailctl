"""IMAP STARTTLS against a real Dovecot (#694).

mailctl refuses a connection on which anything arrives between the OK to
STARTTLS and the handshake. This shows that a real server sends nothing
there, so the refusal does not stop an ordinary login.
"""

import json

import pytest

pytestmark = pytest.mark.container


# ----------------------------------------------------------------------------
def test_an_ordinary_starttls_login_is_not_refused(account, monkeypatch):
    """mailctl uses STARTTLS only on port 143, and Docker publishes the
    container's STARTTLS port under another number, so the test makes
    mailctl treat that number as 143."""
    port = account.server.starttls_port
    monkeypatch.setattr("mailctl.providers.mxroute.imap.STARTTLS_PORT", port)
    monkeypatch.setenv("MAILCTL_IMAP_PORT", str(port))

    result = account.run("folder", "list", "--json")

    assert result.code == 0, result.err
    assert "INBOX" in [
        folder["name"] for folder in json.loads(result.out)["folders"]
    ]
