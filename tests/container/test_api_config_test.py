"""``config.test`` with ``partial`` against a real server (#608).

A double refuses a login the way it was written to; only a server shows
that both halves really are asked, and that what it says of a refused
password holds none of it. The filter server is made unreachable by naming
a port nothing listens on, so the mail server beside it still answers.
"""

import json
import os
import sys

import pytest
from api_support import Client

pytestmark = pytest.mark.container

MISTYPED = "mistyped-Pa55word-51d0"


# ----------------------------------------------------------------------------
def checked(tmp_path, *argv: str, typed: str | None = None) -> dict:
    """What one API process answers; ``typed`` is the password its client
    gives when asked, with none configured."""
    env = {**os.environ}

    if typed is not None:
        del env["MAILCTL_PASSWORD_FILE"]

    client = Client(
        [sys.executable, "-m", "mailctl.api", *argv], env, tmp_path
    )
    client.answer = {"result": {"password": typed}}

    try:
        assert "result" in client.request("initialize")

        response = client.request("config.test", {"partial": True})
        client.close()

    finally:
        if client.process.poll() is None:
            client.process.kill()
            client.process.wait()

    return response["result"]["test"]


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("account")
def test_each_server_answers_for_itself(tmp_path):
    """Red if a filter server that cannot be reached keeps the mail server
    from being asked, or is said to have connected."""
    up = checked(tmp_path)
    down = checked(tmp_path, "--sieve-port", "1")

    assert up["mail"]["connected"] is up["rules"]["connected"] is True
    assert up["mail"]["error"] is up["rules"]["error"] is None

    assert down["mail"] == up["mail"]
    assert down["rules"]["connected"] is False
    assert down["rules"]["error"]["code"] == "connection_failed"
    assert down["rules"]["address"]["port"] == 1


# ----------------------------------------------------------------------------
@pytest.mark.usefixtures("account")
def test_both_servers_refuse_a_mistyped_password_without_repeating_it(
    tmp_path,
):
    """Red if the mail server is asked first: Dovecot holds back the login
    after a refused one for longer than the filter server is waited for, so
    its refusal would read ``connection_failed``."""
    report = checked(tmp_path, typed=MISTYPED)

    assert report["mail"]["error"]["code"] == "auth_failed"
    assert report["rules"]["error"]["code"] == "auth_failed"
    assert MISTYPED not in json.dumps(report)
