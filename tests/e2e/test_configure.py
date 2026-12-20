"""#422: configure, on each route, as the README's *Configuration* says.

A use case in #421's shape: one test, run once per route by the
``installed`` fixture, that walks #422's table in order and stops at the
first step that does not match. The check is ``mailctl config test``,
the command the README's *Quick start* tells a person to run first.

1. A ``config.toml`` naming the server, the user, and a password file
   (``mail_config``'s ``good`` variant, the tier's own writer).
2. The password file is ``-rw-------``.
3. ``config test`` exits 0, reports both servers connected, and every row
   the config file sets names that file as where it came from.
4. ``chmod 644`` on the same file and the same check is refused, naming
   the file, the mode ``0644``, and ``chmod 600 <file>``; then ``chmod
   600`` it back and the check passes again.

Step 4 changes the mode of step 1's file rather than taking the
``password_readable`` variant, because the table does: one file, made
readable, then put back. The variant is a fresh file written at ``0644``
and is ``test_config_writer.py``'s.

What each route sees differs in one place, by design: the Docker route
passes the password as docs/DOCKER.md says, ``MAILCTL_PASSWORD_FILE``
naming a mount, which outranks ``password_file`` in ``config.toml``. So
there the password row names the environment, and the refusal names the
file at the path mailctl was given, the mount, not the host's path.

The oracle for step 3 is mailctl's own report: ``config test`` changes
nothing on the server, so there is nothing for a second reader to read
back. A login the server refused fails the command, so exit 0 with both
services reported connected is the server's own answer.

Red under: a config the server refuses or cannot reach (step 3 exits
non-zero, or a service is not reported connected); a setting whose
origin is reported as anything other than the config file (step 3); a
password file accepted at ``0644`` (step 4 exits 0); a refusal that drops
the file's path, its mode, or the ``chmod`` (step 4's message); a refusal
that still connects (step 4 reports a service connected); a refusal that
outlives the fix (step 4's re-run fails); and the password reaching either
stream at any step.
"""

import re
import stat

import pytest

pytestmark = pytest.mark.e2e

# Where the Docker route mounts the config directory and the password file:
# the conftest's ``CONFIG_MOUNT`` and ``PASSWORD_MOUNT``, docs/DOCKER.md's
# pattern. Repeated rather than imported, since ``conftest`` names two
# modules in this tree. A drift turns step 3 red on Docker, not green.
CONFIG_MOUNT = "/config/mailctl"
PASSWORD_MOUNT = "/run/secrets/mailctl-password"

# The rows of config test's settings block the test config sets, each of
# which must say it came from the config file. ``Folder`` is left out on
# purpose: the config sets no folder, so its row rightly says ``default``.
CONFIG_ROWS = ("Provider", "Host", "User", "IMAP", "Sieve")

# What config test prints for each half once it has logged in, for the
# mxroute provider the test config names.
CONNECTED = ("IMAP: connected", "ManageSieve: connected")


# ----------------------------------------------------------------------------
def settings_rows(out: str) -> dict[str, str]:
    """The settings block, ``label -> rest of the line``.

    The block is everything before the first blank line; past it the same
    labels (``IMAP:``) start the service sections, so they are not read.
    """
    block = out.split("\n\n", 1)[0]
    rows = {}

    for line in block.splitlines():
        label, sep, rest = line.partition(":")

        if sep:
            rows[label] = rest.strip()

    return rows


# ----------------------------------------------------------------------------
def test_configure(installed, mail_config, dovecot):
    docker = installed.image is not None

    # A bool, never the value: an assertion would print what it compares.
    secret = dovecot.password_file.read_text()

    def check():
        done = installed.run("mailctl", "config", "test", config=config)

        leaked = secret in done.out or secret in done.err

        assert not leaked, "the password reached mailctl's output"

        return done

    # Step 1: the config file, naming the server, the user, and the file.
    config = mail_config()
    config_file = config.directory / "config.toml"

    assert config_file.is_file(), config_file

    keys = {
        line.split("=", 1)[0].strip()
        for line in config_file.read_text().splitlines()
    }

    assert {"host", "user", "password_file"} <= keys, keys

    # Step 2: the password file is the owner's alone.
    password = config.password_file
    assert password is not None

    mode = stat.filemode(password.stat().st_mode)

    assert mode == "-rw-------", mode

    # Step 3: the check passes, and says where each setting came from.
    # On Docker mailctl reads the config through the mount.
    seen_config = f"{CONFIG_MOUNT}/config.toml" if docker else str(config_file)
    from_config = f"(config file {seen_config})"

    passed = check()

    assert passed.code == 0, passed.err

    for line in CONNECTED:
        assert line in passed.out.splitlines(), passed.out

    rows = settings_rows(passed.out)

    for label in CONFIG_ROWS:
        assert rows.get(label, "").endswith(from_config), (label, rows)

    # The password's row names the key it was read under as well.
    if docker:
        assert rows.get("Password", "").endswith(
            "(MAILCTL_PASSWORD_FILE, environment)"
        ), rows

    else:
        assert rows.get("Password", "").endswith(
            f"(password_file, config file {seen_config})"
        ), rows

    # Step 4: readable by others, the same check is refused, and says how
    # to fix it. On Docker the file mailctl was given is the mount.
    password.chmod(0o644)

    refused = check()

    assert refused.code != 0, refused.out

    # Not one half connected: the refusal comes before any login.
    assert not re.search(r"^\S+: connected$", refused.out, re.M), refused.out

    seen_password = PASSWORD_MOUNT if docker else str(password)

    # The message may wrap; compare it with its whitespace collapsed.
    said = " ".join(refused.err.split())

    assert f"password file {seen_password} " in said, said
    assert "(mode 0644)" in said, said
    assert f"chmod 600 {seen_password}" in said, said

    # ...and once fixed, the check passes again.
    password.chmod(0o600)

    fixed = check()

    assert fixed.code == 0, fixed.err

    for line in CONNECTED:
        assert line in fixed.out.splitlines(), fixed.out
