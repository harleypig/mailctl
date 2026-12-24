"""Backups: where they land, what they contain, and who can read them.

One property carries this file: **a backup is the server's exact bytes**.
Anything else -- a banner line, a re-render, a newline translated on the way
out -- produces a file that looks like a backup, is kept like a backup, and
cannot be put back. ``mailctl filterset show`` decorates its output for a
reader; ``mailctl filterset backup`` must not, and the byte-for-byte
assertion below is the test that says so.

The rest is the handling around it: the file is the owner's to read
(``0600``, in a ``0700`` directory), it lands in the config directory beside
``config.toml`` where somebody can find it, and ``--dry-run`` writes nothing.
"""

import datetime
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from utilities_support import mxroute

from mailctl import MailctlError, cli, utilities
from mailctl.components.managesieve import backup as backup_module
from mailctl.components.managesieve import backup_path, resolve_backup_target
from mailctl.components.managesieve import client as sieve_client
from mailctl.config import Config, default_backup_dir, load_config
from mailctl.utilities.backup_files import write_backup, write_private

# A script whose bytes are awkward on purpose: CRLF endings, as the CRLF
# protocol that fetched it produces, and no trailing newline. A text-mode
# write with the default newline handling, or any pass through the parser,
# would change both.
CRLF_SCRIPT = (
    'require ["fileinto"];\r\n'
    "# rule:[keep-boss]\r\n"
    'if header :contains "from" "boss@example.com"\r\n'
    "{\r\n"
    '\tfileinto "INBOX.Boss";\r\n'
    "\tstop;\r\n"
    "}"
)


# ############################################################################
# The ManageSieve double
# ############################################################################


class FakeSieveClient:
    """A stand-in for ``SieveClient``, mailctl's wrapper of sievelib's.

    Patched in at mailctl's import boundary, the same way ``fake_imap``
    stands in for ``IMAPClient`` -- so ``SieveSession`` and everything above
    it is the real code under test.
    """

    # ------------------------------------------------------------------------
    def __init__(self, script: str = CRLF_SCRIPT, active: str = "managesieve"):
        """Start out as an account with one active script."""
        self.script = script
        self.active = active
        self.calls: list[tuple] = []

    # ------------------------------------------------------------------------
    def connect(self, user, password, starttls=False, ssl=False) -> bool:
        self.calls.append(("connect", user))

        return True

    # ------------------------------------------------------------------------
    def logout(self) -> None:
        self.calls.append(("logout",))

    # ------------------------------------------------------------------------
    def listscripts(self):
        self.calls.append(("listscripts",))

        return (self.active, [])

    # ------------------------------------------------------------------------
    def getscript_bytes(self, name: str):
        self.calls.append(("getscript", name))

        return self.script.encode("utf-8")

    # ------------------------------------------------------------------------
    @property
    def capability_response(self) -> bytes:
        return b'"SIEVE" "fileinto imap4flags"\r\n'


# ----------------------------------------------------------------------------
@pytest.fixture
def fake_sieve(monkeypatch) -> FakeSieveClient:
    """Patch the ManageSieve client and hand the double back."""
    client = FakeSieveClient()

    def factory(host, port, **_limits):
        return client

    monkeypatch.setattr(sieve_client, "SieveClient", factory)

    return client


# ----------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def account_settings(monkeypatch, isolated_environment):
    """Give the CLI an account so nothing prompts for a credential.

    It depends on ``isolated_environment`` explicitly so that it runs
    *after* the fixture that clears every ``MAILCTL_*`` variable, rather
    than relying on autouse ordering to put them in that order.
    """
    monkeypatch.setenv("MAILCTL_HOST", "mail.example.com")
    monkeypatch.setenv("MAILCTL_USER", "user@example.com")
    monkeypatch.setenv("MAILCTL_PASSWORD", "not-a-real-password")


# ----------------------------------------------------------------------------
def mode_of(path: Path) -> int:
    """Return the permission bits of ``path``."""
    return stat.S_IMODE(path.stat().st_mode)


# ############################################################################
# Where the default lands
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_default_backup_dir_is_under_xdg_config_home(
    monkeypatch, tmp_path
):
    """Config, not state: the directory the user already knows.

    XDG would call a backup state. Co-locating it with ``config.toml`` is a
    deliberate departure, because a backup nobody can find is not a backup.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    assert default_backup_dir() == tmp_path / "cfg" / "mailctl" / "backups"


# ----------------------------------------------------------------------------
def test_the_default_backup_dir_falls_back_to_dot_config(
    monkeypatch, tmp_path
):
    """An unset ``XDG_CONFIG_HOME`` means ``~/.config``, as XDG specifies."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    assert default_backup_dir() == tmp_path / ".config" / "mailctl" / "backups"


# ----------------------------------------------------------------------------
def test_the_backup_dir_sits_beside_the_config_file(monkeypatch, tmp_path):
    """The whole point of the move: one directory, both files."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    from mailctl.config import config_path

    assert default_backup_dir().parent == config_path().parent


# ----------------------------------------------------------------------------
def test_a_config_with_no_backup_dir_takes_the_default(monkeypatch, tmp_path):
    """The dataclass default and ``load_config`` must not disagree."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    expected = tmp_path / "cfg" / "mailctl" / "backups"

    assert Config().backup_dir == expected
    assert load_config(SimpleNamespace()).backup_dir == expected


# ----------------------------------------------------------------------------
def test_mxroute_backup_dir_still_overrides_the_default(monkeypatch, tmp_path):
    """The override is unchanged by the move; only the default shifted."""
    monkeypatch.setenv("MAILCTL_BACKUP_DIR", str(tmp_path / "elsewhere"))

    assert load_config(SimpleNamespace()).backup_dir == tmp_path / "elsewhere"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("source", ["file", "env", "flag"])
@pytest.mark.parametrize(
    "spelled", ["~/bk", "$MAILCTL_TEST_DIR/bk", "${MAILCTL_TEST_DIR}/bk"]
)
def test_backup_dir_expands_home_and_variables(
    source, spelled, monkeypatch, tmp_path
):
    """#50: a literal ``~`` would otherwise create a directory named ``~``."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("MAILCTL_TEST_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("MAILCTL_BACKUP_DIR", raising=False)
    args = SimpleNamespace()

    if source == "file":
        config_dir = tmp_path / "cfg" / "mailctl"
        config_dir.mkdir(parents=True)
        (config_dir / "config.toml").write_text(f'backup_dir = "{spelled}"\n')

    elif source == "env":
        monkeypatch.setenv("MAILCTL_BACKUP_DIR", spelled)

    else:
        args.backup_dir = spelled

    assert load_config(args).backup_dir == tmp_path / "bk"


# ----------------------------------------------------------------------------
def test_the_pre_upload_backup_lands_in_the_config_dir(monkeypatch, tmp_path):
    """The automatic backup and ``mailctl filterset backup`` agree on one
    place.

    Two defaults for one kind of file is how a user ends up looking in the
    directory that does not have their backup in it.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    uploaded = []

    session = SimpleNamespace(
        list_scripts=lambda: ("managesieve", []),
        get_script=lambda name: CRLF_SCRIPT,
        check_script=lambda content: uploaded.append(("check", content)),
        put_script=lambda name, content: uploaded.append(("put", name)),
        set_active=lambda name: uploaded.append(("active", name)),
    )

    utilities.scripts.upload_script(
        mxroute(sieve=session),
        load_config(SimpleNamespace()),
        "managesieve",
        CRLF_SCRIPT,
        'require ["fileinto"];\r\n',
        active="managesieve",
        activate=True,
    )

    written = sorted((tmp_path / "cfg" / "mailctl" / "backups").iterdir())

    assert len(written) == 1
    assert written[0].read_bytes() == CRLF_SCRIPT.encode("utf-8")
    assert [call[0] for call in uploaded] == ["check", "put", "active"]


# ############################################################################
# --output semantics
# ############################################################################


# ----------------------------------------------------------------------------
def test_no_output_uses_the_default_directory_and_name(tmp_path):
    target = resolve_backup_target(None, "managesieve", tmp_path / "backups")

    assert target.parent == tmp_path / "backups"
    assert target.name.startswith("managesieve-")
    assert target.suffix == ".sieve"


# ----------------------------------------------------------------------------
def test_an_existing_directory_gets_the_default_filename(tmp_path):
    """A path that is already a directory can only mean 'in here'."""
    somewhere = tmp_path / "somewhere"
    somewhere.mkdir()

    target = resolve_backup_target(
        str(somewhere), "managesieve", tmp_path / "unused"
    )

    assert target.parent == somewhere
    assert target.name.startswith("managesieve-")


# ----------------------------------------------------------------------------
def test_a_trailing_separator_means_a_directory_that_need_not_exist(tmp_path):
    """The one case the two rules disagree about, settled by the slash.

    Without it, a directory mailctl is being asked to create would be
    indistinguishable from a filename, and the backup would land in a file
    named after the directory the user meant.
    """
    target = resolve_backup_target(
        f"{tmp_path / 'not-yet'}/", "managesieve", tmp_path / "unused"
    )

    assert target.parent == tmp_path / "not-yet"
    assert target.name.startswith("managesieve-")


# ----------------------------------------------------------------------------
def test_a_plain_path_is_written_exactly_as_given(tmp_path):
    target = resolve_backup_target(
        str(tmp_path / "keep.sieve"), "managesieve", tmp_path / "unused"
    )

    assert target == tmp_path / "keep.sieve"


# ############################################################################
# The bytes, the mode, and the directory
# ############################################################################


# ----------------------------------------------------------------------------
def test_write_backup_writes_the_bytes_it_was_handed(tmp_path):
    """CRLF endings and a missing final newline both survive.

    A text-mode write with default newline handling would rewrite the line
    endings on a platform whose separator is not ``\\n``, which is the kind
    of corruption nobody notices until the restore.
    """
    target = write_backup(CRLF_SCRIPT, tmp_path / "out" / "copy.sieve")

    assert target.read_bytes() == CRLF_SCRIPT.encode("utf-8")


# ----------------------------------------------------------------------------
def test_the_backup_file_is_readable_only_by_its_owner(tmp_path):
    """A Sieve script says who the user writes to and how they sort it."""
    target = write_backup(CRLF_SCRIPT, tmp_path / "out" / "copy.sieve")

    assert mode_of(target) == 0o600


# ----------------------------------------------------------------------------
def test_a_directory_mxfilter_creates_is_private(tmp_path):
    """Including the parents, which ``mkdir(parents=True)`` would not set."""
    write_backup(CRLF_SCRIPT, tmp_path / "outer" / "inner" / "copy.sieve")

    assert mode_of(tmp_path / "outer") == 0o700
    assert mode_of(tmp_path / "outer" / "inner") == 0o700


# ----------------------------------------------------------------------------
def test_an_existing_directory_keeps_the_mode_the_user_gave_it(tmp_path):
    """mailctl decides the mode of what it creates, and nothing else."""
    existing = tmp_path / "existing"
    existing.mkdir(mode=0o755)

    write_backup(CRLF_SCRIPT, existing / "copy.sieve")

    assert mode_of(existing) == 0o755


# ----------------------------------------------------------------------------
def test_replacing_a_world_readable_file_closes_it(tmp_path):
    """``O_CREAT``'s mode is ignored for a file that already exists.

    A backup never replaces a file, but a saved baseline does, through the
    same writer.
    """
    target = tmp_path / "host.json"
    target.write_text("stale")
    target.chmod(0o644)

    write_private("{}\n", target, "baseline")

    assert mode_of(target) == 0o600
    assert target.read_text() == "{}\n"


# ############################################################################
# A backup never replaces a file (#330)
# ############################################################################


# ----------------------------------------------------------------------------
def freeze_clock(monkeypatch, *instants):
    """Make ``backup_path`` read the clock as ``instants``, one per call;
    the last repeats."""
    times = list(instants)

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return times.pop(0) if len(times) > 1 else times[0]

    monkeypatch.setattr(
        backup_module,
        "datetime",
        SimpleNamespace(datetime=Clock, UTC=datetime.UTC),
    )


NOON = datetime.datetime(2026, 10, 31, 12, 0, 0, 250000, tzinfo=datetime.UTC)


# ----------------------------------------------------------------------------
def changing_server(scripts: list[str]) -> SimpleNamespace:
    """A ManageSieve session whose one script is whatever was put last."""
    state = {"script": scripts[0]}

    def put_script(name, content):
        state["script"] = content

    return SimpleNamespace(
        list_scripts=lambda: ("managesieve", []),
        get_script=lambda name: state["script"],
        check_script=lambda content: None,
        put_script=put_script,
        set_active=lambda name: None,
    )


# ----------------------------------------------------------------------------
def test_two_backups_in_one_second_leave_two_files(monkeypatch, tmp_path):
    """Two uploads at one instant each keep the set as it was before them.

    Red when a backup's name is reused and the file truncated: the second
    upload's backup replaces the first, and the original script is gone.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    freeze_clock(monkeypatch, NOON)

    first, second, third = "# one\r\n", "# two\r\n", "# three\r\n"
    session = mxroute(sieve=changing_server([first]))
    config = load_config(SimpleNamespace())

    for before, after in ((first, second), (second, third)):
        utilities.scripts.upload_script(
            session,
            config,
            "managesieve",
            before,
            after,
            active="managesieve",
            activate=False,
        )

    written = sorted(
        (tmp_path / "cfg" / "mailctl" / "backups").iterdir(),
        key=lambda path: path.stat().st_mtime_ns,
    )

    assert [path.name for path in written] == [
        "managesieve-20261031T120000.250Z.sieve",
        "managesieve-20261031T120000.250Z-2.sieve",
    ]
    assert [path.read_bytes() for path in written] == [
        first.encode(),
        second.encode(),
    ]
    assert {mode_of(path) for path in written} == {0o600}


# ----------------------------------------------------------------------------
def test_backups_in_one_second_are_named_apart_by_the_millisecond(
    monkeypatch, tmp_path
):
    """Red when the stamp stops at the second: the names are equal."""
    later = NOON.replace(microsecond=999000)
    freeze_clock(monkeypatch, NOON, later)

    names = [backup_path("managesieve", tmp_path).name for _ in range(2)]

    assert names == [
        "managesieve-20261031T120000.250Z.sieve",
        "managesieve-20261031T120000.999Z.sieve",
    ]
    assert names == sorted(names)


# ----------------------------------------------------------------------------
def test_a_backup_keeps_a_file_planted_at_its_name(monkeypatch, tmp_path):
    """A file already at the default name is kept, byte for byte.

    Red when the write truncates: the planted file holds the backup.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    freeze_clock(monkeypatch, NOON)

    backups = tmp_path / "cfg" / "mailctl" / "backups"
    backups.mkdir(parents=True)
    planted = backups / "managesieve-20261031T120000.250Z.sieve"
    planted.write_bytes(b"planted\n")

    path = utilities.scripts.upload_script(
        mxroute(sieve=changing_server([CRLF_SCRIPT])),
        load_config(SimpleNamespace()),
        "managesieve",
        CRLF_SCRIPT,
        "# new\r\n",
        active="managesieve",
        activate=False,
    )

    assert planted.read_bytes() == b"planted\n"
    assert path == backups / "managesieve-20261031T120000.250Z-2.sieve"
    assert path.read_bytes() == CRLF_SCRIPT.encode("utf-8")


# ----------------------------------------------------------------------------
def test_a_named_backup_file_that_exists_is_refused(tmp_path):
    """A name the user gave is never renumbered: the write is refused.

    Red when the write truncates: the planted file holds the backup.
    """
    target = tmp_path / "copy.sieve"
    target.write_bytes(b"planted\n")

    with pytest.raises(MailctlError, match="already exists"):
        write_backup(CRLF_SCRIPT, target)

    assert target.read_bytes() == b"planted\n"
    assert sorted(tmp_path.iterdir()) == [target]


# ----------------------------------------------------------------------------
def test_a_numbered_backup_under_a_file_still_fails(tmp_path):
    """A parent that is a file is a failed write, not a taken name.

    Red (it never ends) if the directory step's ``FileExistsError`` were
    read as the name being taken and renumbered.
    """
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")

    with pytest.raises(MailctlError, match="could not write backup"):
        write_backup(CRLF_SCRIPT, blocker / "copy.sieve", numbered=True)


# ----------------------------------------------------------------------------
def test_backup_path_sanitizes_a_name_that_would_escape_the_directory(
    tmp_path,
):
    """The script name comes from the server, so it is not trusted."""
    target = backup_path("../../etc/passwd", tmp_path / "backups")

    assert target.parent == tmp_path / "backups"
    assert "/" not in target.name


# ############################################################################
# The subcommand
# ############################################################################


# ----------------------------------------------------------------------------
def test_backup_writes_the_script_verbatim_and_says_where(
    fake_sieve, tmp_path, capsys
):
    """The assertion this whole feature exists for.

    ``mailctl filterset show`` prints the same script wrapped in
    ``# ---- name ----`` and ``# ---- N rule(s): ...``. Those lines are why
    redirecting ``show`` to a file is not a backup, and why this one has to
    be compared as bytes rather than eyeballed.
    """
    target = tmp_path / "copy.sieve"

    assert cli.main(["filterset", "backup", "--output", str(target)]) == 0

    assert target.read_bytes() == CRLF_SCRIPT.encode("utf-8")

    output = capsys.readouterr().out

    assert output == f"wrote 1 filter(s) to {target}\n"
    assert "# ----" not in output


# ----------------------------------------------------------------------------
def test_backup_defaults_to_the_config_directory(
    fake_sieve, monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    assert cli.main(["filterset", "backup"]) == 0

    backups = tmp_path / "cfg" / "mailctl" / "backups"
    written = sorted(backups.iterdir())

    assert len(written) == 1
    assert written[0].name.startswith("managesieve-")
    assert written[0].read_bytes() == CRLF_SCRIPT.encode("utf-8")
    assert str(written[0]) in capsys.readouterr().out


# ----------------------------------------------------------------------------
def test_backup_into_a_directory_uses_the_default_filename(
    fake_sieve, tmp_path, capsys
):
    somewhere = tmp_path / "somewhere"
    somewhere.mkdir()

    assert cli.main(["filterset", "backup", "--output", str(somewhere)]) == 0

    written = sorted(somewhere.iterdir())

    assert len(written) == 1
    assert written[0].name.startswith("managesieve-")
    assert written[0].suffix == ".sieve"
    assert str(written[0]) in capsys.readouterr().out


# ----------------------------------------------------------------------------
def test_backup_dry_run_writes_nothing(fake_sieve, tmp_path, capsys):
    """It reports the file it would have written, and leaves no file."""
    target = tmp_path / "out" / "copy.sieve"

    assert (
        cli.main(["filterset", "backup", "--output", str(target), "--dry-run"])
        == 0
    )

    assert not target.exists()
    assert not target.parent.exists()

    output = capsys.readouterr().out

    assert output == f"[dry-run] would write 1 filter(s) to {target}\n"


# ----------------------------------------------------------------------------
def test_backup_honours_the_backup_dir_flag(fake_sieve, tmp_path, capsys):
    """``--backup-dir`` and ``MAILCTL_BACKUP_DIR`` steer it as before."""
    assert (
        cli.main(
            ["filterset", "backup", "--backup-dir", str(tmp_path / "chosen")]
        )
        == 0
    )

    written = sorted((tmp_path / "chosen").iterdir())

    assert len(written) == 1
    assert written[0].read_bytes() == CRLF_SCRIPT.encode("utf-8")


# ----------------------------------------------------------------------------
def test_backup_of_a_script_that_will_not_parse_still_writes_the_file(
    fake_sieve, tmp_path, capsys
):
    """The case a copy matters most is the one the parser cannot read.

    Counting the rules is a nicety printed afterwards; refusing to save a
    broken script because it is broken would be exactly backwards.
    """
    fake_sieve.script = "if header :contains {\n"

    target = tmp_path / "copy.sieve"

    assert cli.main(["filterset", "backup", "--output", str(target)]) == 0

    assert target.read_bytes() == fake_sieve.script.encode("utf-8")
    assert "could not parse" in capsys.readouterr().out


# ----------------------------------------------------------------------------
def test_backup_with_no_active_script_says_so(fake_sieve, capsys):
    """Failure path: nothing to copy is an explained error, not a traceback."""
    fake_sieve.active = None

    assert cli.main(["filterset", "backup"]) == 1

    assert "nothing to back up" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_backup_reports_an_unwritable_target(fake_sieve, tmp_path, capsys):
    """The other failure path: the file cannot be written."""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")

    assert (
        cli.main(
            ["filterset", "backup", "--output", str(blocker / "copy.sieve")]
        )
        == 1
    )

    assert "could not write backup" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_backup_output_to_an_existing_file_is_refused(
    fake_sieve, tmp_path, capsys
):
    """``--output`` naming a file that exists keeps it and writes nothing.

    Red when the write truncates, as it did before #330: exit 0 and the
    file replaced by the backup.
    """
    target = tmp_path / "copy.sieve"
    target.write_bytes(b"planted\n")

    assert cli.main(["filterset", "backup", "--output", str(target)]) == 1

    assert target.read_bytes() == b"planted\n"
    assert sorted(tmp_path.iterdir()) == [target]
    assert "already exists" in capsys.readouterr().err


# ----------------------------------------------------------------------------
def test_backup_into_a_directory_twice_at_one_instant_keeps_both(
    fake_sieve, monkeypatch, tmp_path, capsys
):
    """A directory given to ``--output`` gets mailctl's names, renumbered."""
    freeze_clock(monkeypatch, NOON)

    for _ in range(2):
        assert (
            cli.main(["filterset", "backup", "--output", f"{tmp_path}/"]) == 0
        )

    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "managesieve-20261031T120000.250Z-2.sieve",
        "managesieve-20261031T120000.250Z.sieve",
    ]


# ----------------------------------------------------------------------------
def test_backup_leaves_the_server_alone(fake_sieve, tmp_path):
    """Read-only: it lists, downloads, and logs out. Nothing else."""
    cli.main(["filterset", "backup", "--output", str(tmp_path / "copy.sieve")])

    verbs = {call[0] for call in fake_sieve.calls}

    assert verbs == {"connect", "listscripts", "getscript", "logout"}


# ----------------------------------------------------------------------------
def test_backup_help_names_the_restore_command(capsys):
    """A backup is only as useful as the way back, so help names it."""
    with pytest.raises(SystemExit):
        cli.main(["filterset", "backup", "--help"])

    # argparse re-wraps the description to the terminal width, so the
    # phrase is matched against the text with its line breaks collapsed.
    helped = " ".join(capsys.readouterr().out.split())

    assert "mailctl filterset restore FILE" in helped


# ----------------------------------------------------------------------------
def test_the_backup_directory_is_reachable_without_an_environment(tmp_path):
    """``os.sep`` handling is exercised, not assumed, on this platform."""
    target = resolve_backup_target(
        f"{tmp_path}{os.sep}", "managesieve", tmp_path / "unused"
    )

    assert target.parent == tmp_path


# ----------------------------------------------------------------------------
def test_backup_dry_run_to_an_existing_file_is_refused(
    fake_sieve, tmp_path, capsys
):
    """Red if the plan says it would write a file the real run refuses
    (#331): a dry run that promises what the run will not do."""
    target = tmp_path / "copy.sieve"
    target.write_bytes(b"planted\n")

    assert (
        cli.main(["filterset", "backup", "--dry-run", "--output", str(target)])
        == 1
    )

    out, err = capsys.readouterr()

    assert target.read_bytes() == b"planted\n"
    assert out == ""
    assert err == (
        f"mailctl: {target} already exists, and a backup never replaces a "
        f"file.\n"
    )


# ############################################################################
# Listing the backups
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_backup_name_reads_back_as_its_filter_set_and_time():
    """Red if a name ``backup_path`` gives, numbered or not, is not read
    back, or a file it never names is."""
    taken = datetime.datetime(2026, 10, 31, 12, 0, 0, 250000, datetime.UTC)

    assert backup_module.backup_taken(
        Path("x/managesieve-20261031T120000.250Z.sieve")
    ) == ("managesieve", taken)
    assert backup_module.backup_taken(
        Path("my-set-20261031T120000.250Z-2.sieve")
    ) == ("my-set", taken)
    assert backup_module.backup_taken(Path("notes.sieve")) is None
    assert backup_module.backup_taken(Path("a-20261031T120000Z.sieve")) is None


# ----------------------------------------------------------------------------
def test_the_backups_are_listed_newest_first_with_their_filters(tmp_path):
    """Red if a backup is missed or out of order, a numbered one sorts
    before the one it was kept from, a file that is not a backup is
    listed, or a count is wrong; an unparseable backup counts null."""
    directory = tmp_path / "backups"
    directory.mkdir()
    oldest = directory / "managesieve-20261030T090000.000Z.sieve"
    kept = directory / "managesieve-20261031T120000.250Z.sieve"
    renumbered = directory / "managesieve-20261031T120000.250Z-2.sieve"
    broken = directory / "other-20261101T080000.000Z.sieve"
    oldest.write_text(CRLF_SCRIPT, encoding="utf-8")
    kept.write_text("", encoding="utf-8")
    renumbered.write_text(CRLF_SCRIPT, encoding="utf-8")
    broken.write_text("if {", encoding="utf-8")
    (directory / "notes.txt").write_text("not a backup", encoding="utf-8")
    (directory / "x-20261101T080000.000Z.sieve").mkdir()

    entries = utilities.backup.list_backups(
        Config(environ={}, backup_dir=directory)
    )

    assert [entry.path for entry in entries] == [
        broken,
        renumbered,
        kept,
        oldest,
    ]
    assert [entry.filterset for entry in entries] == [
        "other",
        "managesieve",
        "managesieve",
        "managesieve",
    ]
    assert [entry.filters for entry in entries] == [None, 1, 0, 1]
    assert entries[-1].taken == datetime.datetime(
        2026, 10, 30, 9, 0, tzinfo=datetime.UTC
    )


# ----------------------------------------------------------------------------
def test_no_backup_directory_lists_no_backups(tmp_path):
    """Red if a directory not made yet is refused rather than empty."""
    config = Config(environ={}, backup_dir=tmp_path / "never-made")

    assert utilities.backup.list_backups(config) == []


# ----------------------------------------------------------------------------
def test_the_cli_lists_the_backups_and_their_json(
    monkeypatch, tmp_path, capsys
):
    """``filterset backups`` lists what the utility finds, in text and as
    ``--json``; with none it says so and exits 0."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    directory = tmp_path / "cfg" / "mailctl" / "backups"

    assert cli.main(["filterset", "backups"]) == 0
    assert capsys.readouterr().out == f"No backups in {directory}.\n"

    directory.mkdir(parents=True)
    backup = directory / "managesieve-20261031T120000.250Z.sieve"
    backup.write_text(CRLF_SCRIPT, encoding="utf-8")

    assert cli.main(["filterset", "backups"]) == 0
    assert capsys.readouterr().out == (
        f"Backups in {directory}, newest first:\n"
        f"  2026-10-31 12:00:00 UTC  managesieve  1 filter  {backup}\n"
    )

    assert cli.main(["filterset", "backups", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["backups"] == [
        {
            "path": str(backup),
            "taken": "2026-10-31T12:00:00.250Z",
            "filterset": "managesieve",
            "filters": 1,
        }
    ]
