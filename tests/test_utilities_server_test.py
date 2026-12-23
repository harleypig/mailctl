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
def test_with_no_user_neither_server_is_tried_and_no_password_asked(
    fake_imap,
):
    """Both servers need the user, so each says it is missing."""
    config = Config(
        host="mail.example.com",
        imap_host="mail.example.com",
        environ={},
        prompter=never_asked,
    )

    with engine.connect(config) as session:
        check = server_test.check_config(session, config)

    for half in (check.mail, check.rules):
        assert half.tried is False
        assert half.error is not None
        assert half.error.fields["settings"] == ("user",)

    assert fake_imap.connected_to is None


# ----------------------------------------------------------------------------
def mail_host_only(prompter) -> Config:
    """The mail server's host is set by itself, the filter server's not."""
    return Config(
        imap_host="mail.example.com",
        user=USER,
        environ={},
        prompter=prompter,
    )


# ----------------------------------------------------------------------------
def test_a_setting_one_server_needs_leaves_the_other_tried(fake_imap):
    """Red if a missing ``host`` keeps the mail server, which has a host of
    its own, from being asked."""
    config = mail_host_only(lambda _prompt: "typed")

    with engine.connect(config) as session:
        check = server_test.check_config(session, config)

    assert check.mail.connected is True
    assert check.password_state == "set"
    assert check.rules.tried is False
    assert check.rules.error is not None
    assert check.rules.error.code == "missing_settings"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("prompter", "state"),
    [(lambda _prompt: None, "not usable"), (None, "unset")],
)
def test_no_password_with_one_host_missing_tries_neither_server(
    fake_imap, prompter, state
):
    """The password is asked for before either server is connected, whatever
    else is missing. Red if the mail server is connected first and is said
    to have been tried."""
    config = mail_host_only(prompter)

    with engine.connect(config) as session:
        check = server_test.check_config(session, config)

    assert check.password_state == state
    assert check.password_error is not None
    assert check.password_error.code == "no_password"

    for half in (check.mail, check.rules):
        assert (half.tried, half.error) == (False, None)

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
    monkeypatch.setattr(server_test, "_ask_mail", stopped)

    with engine.connect(config) as session, pytest.raises(KeyboardInterrupt):
        server_test.check_config(session, config)

    assert config.password_state() == "unset"
