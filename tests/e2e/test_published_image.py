"""The published image, pulled as docs/DOCKER.md tells a user to (#497).

The tier's Docker route builds an image from the checkout (``make
image``), so it proves the Dockerfile and never the image a user gets:
the README and docs/DOCKER.md lead with ``docker pull
ghcr.io/harleypig/mailctl``. This pulls the published image for the
version in ``pyproject.toml`` and runs a user's first steps through it,
with the same ``docker run`` the Docker route uses: the ``published``
fixture in this directory's conftest.

Not a route, and why: every route runs the checkout's code, so a use
case may test behaviour added since the last release. The pulled image
is that release, so it cannot stand in for one; it runs once, whatever
``MAILCTL_E2E_ROUTE`` says, and takes ``published``, not ``installed``.

Its own opt-in, ``MAILCTL_E2E_PULL=1``, on top of the tier's gate,
because it reaches the registry, and because between a release's version
bump landing on ``master`` and its tag being published the image for
that version does not exist yet, so it would be red on every release
pull request. A plain ``pytest`` and a plain ``make teste2e`` skip it::

    MAILCTL_E2E_PULL=1 make teste2e TESTARGS='-k published'

The image is pulled only if it is not already on the host, and removed
after only if this run pulled it, so an image the developer pulled
themselves is left as it was.

Red under: no image published for this version (the pull fails, and the
test errors in setup); an image whose ``mailctl --version`` is not that
version; a published image whose TUI does not start; and one that cannot
read a config through docs/DOCKER.md's mounts and list the test server's
``INBOX``.
"""

import json
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"][
    "version"
]


# ----------------------------------------------------------------------------
def test_published_image_runs_a_first_session(published, mail_config):
    version = published.run("mailctl", "--version")

    assert (version.code, version.out) == (0, f"mailctl {VERSION}\n"), (
        version.err
    )

    tui = published.run("mailctl-tui", "--help")

    assert tui.code == 0, tui.err
    assert tui.out.startswith("usage: mailctl-tui"), tui.out

    listed = published.run(
        "mailctl", "folder", "list", "--json", config=mail_config()
    )

    assert listed.code == 0, listed.err

    names = [folder["name"] for folder in json.loads(listed.out)["folders"]]

    assert "INBOX" in names, names
