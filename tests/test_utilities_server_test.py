"""``check_config``: both servers tried, whatever either answers.

What a client sees of it is ``test_api.py``'s; here is what only a session
in hand can show: a setting that is missing, and a stop between the two.
"""

import pytest

from mailctl import MailctlError, engine
from mailctl.config import Config
from mailctl.utilities import server_test

USER = "user@example.com"


# ----------------------------------------------------------------------------
def never_asked(_prompt):
    raise AssertionError("asked for a password")


# ----------------------------------------------------------------------------
def test_with_no_host_neither_server_is_tried_and_no_password_asked(
    fake_imap,
):
    """Red if a server nothing was sent to is said to have been tried."""
    config = Config(user=USER, environ={}, prompter=never_asked)

    with engine.connect(config) as session:
        check = server_test.check_config(session, config)

    for half in (check.mail, check.rules):
        assert (half.tried, half.connected) == (False, False)
        assert half.error is not None
        assert half.error.code == "missing_settings"
        assert half.address.host == ""

    assert check.password_error is None
    assert fake_imap.connected_to is None


# ----------------------------------------------------------------------------
def test_a_stop_after_a_refused_login_still_forgets_the_password(monkeypatch):
    """Red if a cancel between the servers keeps a password the first one
    refused, so the next check is refused without asking."""
    config = Config(
        host="mail.example.com",
        imap_host="mail.example.com",
        user=USER,
        environ={},
        prompter=lambda _prompt: "mistyped",
    )

    def refused(_session):
        raise MailctlError("refused", code="auth_failed")

    def stopped(_session):
        raise KeyboardInterrupt

    monkeypatch.setattr(server_test, "probe_rules", refused)
    monkeypatch.setattr(server_test, "probe_mail", stopped)

    with engine.connect(config) as session, pytest.raises(KeyboardInterrupt):
        server_test.check_config(session, config)

    assert config.password_state() == "unset"
