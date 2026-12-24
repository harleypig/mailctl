"""A login the filter server answers late (#690).

Dovecot holds back its answer to a login that follows a refused one from
the same address, on either of its servers, longer each time up to a
limit. Only a server that really holds an answer back can show that mailctl
waits for it.
"""

import json

import pytest

pytestmark = pytest.mark.container

MISTYPED = "mistyped-Pa55word-690c"


# ----------------------------------------------------------------------------
def test_a_held_login_is_reported_as_what_it_was(
    account, monkeypatch, tmp_path
):
    """Red if the filter server's late refusal, or its late acceptance of
    the right password after it, reads ``connection_failed``. The last
    login clears the server's count of refused logins, so no later test is
    held back."""
    mistyped = tmp_path / "mistyped"
    mistyped.write_text(MISTYPED)
    mistyped.chmod(0o600)

    with monkeypatch.context() as wrong:
        wrong.setenv("MAILCTL_PASSWORD_FILE", str(mistyped))

        codes = [
            json.loads(account.run(*argv, "--json").err)["error"]["code"]
            for argv in (("folder", "list"), ("filterset", "list"))
        ]

    after = account.run("filterset", "list")

    assert codes == ["auth_failed", "auth_failed"]
    assert after.code == 0, after.err
