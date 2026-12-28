"""Endpoint and credential resolution.

Resolution order for every setting, highest priority first:

1. a CLI flag
2. a ``MAILCTL_*`` line in the env file named by ``--env-file``
3. an environment variable (``MAILCTL_*``)
4. the TOML config file (``$XDG_CONFIG_HOME/mailctl/config.toml``)
5. a built-in default

Where each setting came from is recorded on the Config as data
(``Config.sources``), so a front-end can say so and an error message can
avoid calling a typed value "the default".

The password is handled separately -- it has more than one source and its
own ladder (``Config.password``) -- and never lands in a plain string that
could be printed by accident -- see the ``Secret`` class below.
"""

import contextlib
import os
import re
import shlex
import subprocess
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import MailctlError

__all__ = [
    "Config",
    "EnvFile",
    "LegacySetting",
    "Secret",
    "Source",
    "baseline_dir",
    "check_backup_location",
    "config_dir",
    "config_path",
    "default_backup_dir",
    "legacy_config_dir",
    "legacy_settings",
    "load_config",
    "read_env_file",
]

DEFAULT_SIEVE_PORT = 4190
DEFAULT_IMAP_PORT = 993

# Implicit TLS, which RFC 8314 section 3.3 prefers to STARTTLS on 587.
DEFAULT_SMTP_PORT = 465

DEFAULT_SIEVE_TLS = "starttls"
DEFAULT_SOURCE_FOLDER = "INBOX"

# The host a run talks to, by its registered name (mailctl.providers).
# Only the name lives here: the registry imports this module, so the lookup
# -- and the refusal of an unknown name -- happens there.
DEFAULT_PROVIDER = "mxroute"

SIEVE_TLS_MODES = ("starttls", "ssl", "none")

# What deleting a message does when a run does not say: move it to the
# folder holding deleted mail, or remove it from the server for good.
DELETE_TO_TRASH = "trash"
DELETE_FOR_GOOD = "discard"
DELETE_MODES = (DELETE_TO_TRASH, DELETE_FOR_GOOD)

# The settings that say where and how a provider connects. Which of them a
# provider reads is its own declaration (ProviderCapabilities.settings);
# the rest -- the account, the password, where backups go -- every
# provider reads.
CONNECTION_SETTINGS = (
    "host",
    "imap_host",
    "imap_port",
    "sieve_port",
    "sieve_tls",
    "smtp_host",
    "smtp_port",
)

# The one prefix an env file is read for. Anything else in the file belongs
# to some other program sharing it, and is ignored rather than refused.
ENV_PREFIX = "MAILCTL_"

# Every setting the tool read under its old names, and the name it reads
# now. Only these are detected: the old prefix is a vendor's name, and any
# other MXROUTE_* variable belongs to something else -- the sibling
# Terraform provider, say -- and is none of our business. The old names
# are not read; they are recognised so their presence can be reported.
LEGACY_ENV_NAMES = {
    "MXROUTE_HOST": "MAILCTL_HOST",
    "MXROUTE_USER": "MAILCTL_USER",
    "MXROUTE_PASSWORD": "MAILCTL_PASSWORD",
    "MXROUTE_PASSWORD_FILE": "MAILCTL_PASSWORD_FILE",
    "MXROUTE_PASSWORD_CMD": "MAILCTL_PASSWORD_CMD",
    "MXROUTE_IMAP_HOST": "MAILCTL_IMAP_HOST",
    "MXROUTE_IMAP_PORT": "MAILCTL_IMAP_PORT",
    "MXROUTE_SIEVE_PORT": "MAILCTL_SIEVE_PORT",
    "MXROUTE_SIEVE_TLS": "MAILCTL_SIEVE_TLS",
    "MXROUTE_BACKUP_DIR": "MAILCTL_BACKUP_DIR",
    "MXROUTE_SOURCE_FOLDER": "MAILCTL_SOURCE_FOLDER",
}

# The directory every backup must resolve inside, where it is set. Read
# from the process environment alone: see load_config.
BACKUP_ROOT_VAR = f"{ENV_PREFIX}BACKUP_ROOT"

# The directory the tool kept its config and backups in under its old
# name. Never read; only looked for, so its contents can be moved.
LEGACY_DIR_NAME = "mxfilter"

# The kinds of place a setting can come from; ``Source.kind`` is one of these.
FLAG = "flag"
ENV_FILE = "env file"
ENVIRONMENT = "environment"
CONFIG_FILE = "config file"
DEFAULT = "default"
DERIVED = "derived"
PROMPT = "prompt"

# Every way of supplying a password, in one message, because a user who
# sees this has just found out that none of them is in place. A front-end
# adds its own ways (the CLI's flags) ahead of these.
NO_PASSWORD_SETTINGS = (
    "set MAILCTL_PASSWORD_FILE, MAILCTL_PASSWORD_CMD, or MAILCTL_PASSWORD, "
    "or put password_file / password_cmd in the config file"
)
NO_PASSWORD_MESSAGE = f"no password available -- {NO_PASSWORD_SETTINGS}"

# The same refusal when the prompt was asked and its input ended (Ctrl-D
# at the terminal), so it does not read as no source being set.
PROMPT_ENDED = "the password prompt got no input (end of input)"
PROMPT_ENDED_MESSAGE = f"{PROMPT_ENDED} -- {NO_PASSWORD_SETTINGS}"

# What password_state() reports for each kind of source. A literal from a
# flag and one from the environment are the same kind of value and are
# resolved identically; they are labelled apart only so `mailctl server
# test` can say which one is in play. No label says anything about the
# value itself.
PASSWORD_STATE_LABELS = {
    "file": "set (via file)",
    "command": "set (via command)",
    "flag": "set (via flag)",
    "env": "set",
}


# ############################################################################
# Secret handling
# ############################################################################


class Secret:
    """A password that refuses to render itself.

    Every accidental path to disclosure -- ``print``, an f-string, ``repr``
    in a traceback frame, ``%s`` in a log line -- goes through ``__str__``
    or ``__repr__``, so overriding both turns the whole class of mistakes
    into a harmless ``<redacted>``. The real value is reachable only by
    calling ``reveal()``, which is greppable and therefore reviewable.
    """

    __slots__ = ("_value",)

    # ------------------------------------------------------------------------
    def __init__(self, value: str):
        """Wrap ``value``; it is never copied anywhere else."""
        self._value = value

    # ------------------------------------------------------------------------
    def reveal(self) -> str:
        """Return the wrapped value. Call this only when handing it to a
        connection method -- never to display, log, or format it."""
        return self._value

    # ------------------------------------------------------------------------
    def repeated_in(self, text: str) -> bool:
        """Whether ``text`` holds the value or its first four characters, in
        any case, so a server's words can be checked without ``reveal()``.

        The start is enough because a server may cut short what it repeats.
        Backslashes are ignored: a client may add them to what it sends. And
        an error may hold the ``repr`` of what a server said, which writes a
        tab, say, as a backslash and a letter, so that form counts too.
        """
        words = text.replace("\\", "").casefold()
        start = self._value.replace("\\", "").casefold()[:4]
        written = repr(start)[1:-1].replace("\\", "")

        return self._value != "" and (start in words or written in words)

    # ------------------------------------------------------------------------
    def __str__(self) -> str:
        return "<redacted>"

    # ------------------------------------------------------------------------
    def __repr__(self) -> str:
        return "<Secret redacted>"

    # ------------------------------------------------------------------------
    def __bool__(self) -> bool:
        return bool(self._value)


# ############################################################################
# Provenance and the env file
# ############################################################################


@dataclass(frozen=True)
class Source:
    """Where one setting's value came from.

    ``kind`` is one of the module's source constants (``FLAG``,
    ``ENV_FILE``, ...). ``name`` is the flag, variable, or config key that
    supplied it -- or, for ``DERIVED``, the setting it was copied from.
    ``path`` is the env file or config file, where there is one.
    """

    kind: str
    name: str = ""
    path: Path | None = None

    # ------------------------------------------------------------------------
    def describe(self) -> str:
        """A short phrase naming the source, for messages and reports.

        Carries no value, only where a value came from, so it is safe
        beside a credential.
        """
        if self.kind == FLAG:
            return f"flag {self.name}"

        if self.kind in (ENV_FILE, CONFIG_FILE):
            return f"{self.kind} {self.path}"

        if self.kind == DERIVED:
            return f"same as {self.name}"

        if self.kind == PROMPT:
            return "interactive prompt"

        return self.kind


@dataclass
class EnvFile:
    """The ``MAILCTL_*`` settings read from one env file.

    ``MAILCTL_PASSWORD`` is held apart, already wrapped, so that nothing
    holding this object -- a repr, a debug dump -- holds the credential as
    a plain string.

    ``legacy_names`` holds the old ``MXROUTE_*`` names the file sets --
    the names only. Their values are never kept, because one of them may
    be a password and none of them is read.
    """

    path: Path
    values: dict[str, str] = field(default_factory=dict)
    password: Secret | None = None
    legacy_names: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class LegacySetting:
    """An old setting name that is present while its new name is not.

    Carries names and a place, never a value: ``where`` is the environment
    or the env file that set ``old``.
    """

    old: str
    new: str
    where: Source


# ############################################################################
# Config
# ############################################################################


@dataclass
class Config:
    """Resolved connection settings for one MXroute account."""

    provider: str = DEFAULT_PROVIDER
    host: str = ""
    user: str = ""
    imap_host: str = ""
    imap_port: int = DEFAULT_IMAP_PORT
    sieve_port: int = DEFAULT_SIEVE_PORT
    sieve_tls: str = DEFAULT_SIEVE_TLS
    smtp_host: str = ""
    smtp_port: int = DEFAULT_SMTP_PORT
    default_folder: str = ""
    source_folder: str = DEFAULT_SOURCE_FOLDER

    # The folders holding deleted, junk, draft, and sent mail, for a server
    # that marks none with its role (RFC 6154); empty where not set.
    trash_folder: str = ""
    junk_folder: str = ""
    drafts_folder: str = ""
    sent_folder: str = ""

    delete_mode: str = DELETE_TO_TRASH

    # The addresses mail may be sent from besides the mailbox's own, as
    # given; ``utilities.identities`` checks them.
    send_as: tuple[str, ...] = ()

    # Whether a front-end says so when a folder is given a name the host
    # documents as an alias. The finding is in the plan either way.
    folder_alias_notice: bool = True

    backup_dir: Path = field(default_factory=lambda: default_backup_dir())

    # Where every backup must resolve, or None for anywhere
    # (check_backup_location).
    backup_root: Path | None = None

    # Rule-language extensions mailctl must not emit, lower-cased, whatever
    # the server advertises. The provider owns it: one that declares
    # 'extensions' judges which names are known, and any other refuses the
    # setting outright. This only parses the list.
    disabled_extensions: frozenset[str] = frozenset()

    # The three credential flags. argparse makes them mutually exclusive,
    # so at most one is ever populated from the command line: they are
    # three ways of saying the same explicit thing, and ranking equally
    # explicit instructions against each other would be a rule to
    # remember rather than a rule to apply.
    #
    # ``--password`` lands in ``inline_password`` rather than ``password``
    # because ``password()`` is the method that resolves the credential,
    # and a field of that name would shadow it.
    inline_password: str = field(default="", repr=False)
    password_file: str = ""
    password_cmd: str = ""

    # The same two settings as read from the TOML file, kept apart from
    # the flags because they sit at a different height in the ladder: a
    # flag beats the environment and the config file does not. Merging
    # them into one field is what inverted the order previously.
    toml_password_file: str = ""
    toml_password_cmd: str = ""

    # Supplied by the front-end (the CLI's prompter wraps getpass). Left
    # None by anything that cannot prompt, which then gets a clean error
    # instead of a process blocked on a terminal read that will never be
    # answered. One that reads the answer off a wire returns it already
    # wrapped, so the plain value never leaves the parser. One that finds,
    # when asked, that it has nobody to ask returns None: no source, not an
    # ended prompt.
    prompter: Callable[[str], str | Secret | None] | None = field(
        default=None, repr=False
    )

    # Where each setting came from, keyed by field name, and the places
    # that were read at all, highest priority first. Filled by
    # load_config(); a Config built by hand has none, and anything reading
    # these must not assume a missing entry means "default".
    sources: dict[str, Source] = field(default_factory=dict)
    consulted: list[Source] = field(default_factory=list)

    # The env file named by --env-file, and the environment it outranks.
    # ``environ`` None means os.environ, read when the password is resolved.
    env_file: EnvFile | None = field(default=None, repr=False)
    environ: Mapping[str, str] | None = field(default=None, repr=False)

    # Resolved lazily by password(); never populated from a repr-able place.
    _password: Secret | None = field(default=None, repr=False)
    _password_origin: Source | None = field(default=None, repr=False)

    # ------------------------------------------------------------------------
    def __repr__(self) -> str:
        """Render without the credential.

        The dataclass-generated repr would happily print ``_password``; a
        Config lands in tracebacks and debug dumps, so the credential state
        is reported as a literal instead of a value.
        """
        return (
            f"Config(host={self.host!r}, user={self.user!r}, "
            f"imap_host={self.imap_host!r}, imap_port={self.imap_port!r}, "
            f"sieve_port={self.sieve_port!r}, sieve_tls={self.sieve_tls!r}, "
            f"smtp_host={self.smtp_host!r}, smtp_port={self.smtp_port!r}, "
            f"default_folder={self.default_folder!r}, "
            f"source_folder={self.source_folder!r}, "
            f"password={self.password_state()})"
        )

    # ------------------------------------------------------------------------
    def password_sources(self) -> list[tuple[str, str | Secret, Source]]:
        """Return the configured password sources, highest priority first.

        Each entry is ``(kind, value, origin)``: the kind says how to turn
        the value into a credential -- read a file, run a command, or take
        it literally -- the position says which one wins, and the origin
        says where it was configured.

        The ladder, and why it is in this order:

        1. an explicit flag (``--password-file``, ``--password-cmd``,
           ``--password``; mutually exclusive, so only one can appear)
        2. ``MAILCTL_PASSWORD_FILE``, ``_CMD``, then ``MAILCTL_PASSWORD``
           from the ``--env-file`` file
        3. the same three from the environment, in the same order
        4. ``password_file`` from the config file
        5. ``password_cmd`` from the config file

        A flag outranks an ambient variable because it was typed for this
        run and the variable was not. The failure that ordering prevents
        is not an inconvenience: with ``MAILCTL_PASSWORD`` exported for one
        account, a ``--password-cmd`` naming a *second* account used to be
        ignored, and the command authenticated as the first -- the wrong
        account, with no error anywhere. The env file was named for this
        run too, so all three of its rungs sit above all three ambient
        ones for the same reason, rather than interleaving by variable.

        Within the flags the order is nominal, since argparse rejects more
        than one; it runs safest-first so a Config assembled by hand
        (a test, another front-end) still behaves sensibly.
        """
        env = os.environ if self.environ is None else self.environ
        toml = config_path()

        candidates: list[tuple[str, str | Secret, Source]] = [
            ("file", self.password_file, Source(FLAG, "--password-file")),
            ("command", self.password_cmd, Source(FLAG, "--password-cmd")),
            ("flag", self.inline_password, Source(FLAG, "--password")),
        ]

        if self.env_file is not None:
            values, path = self.env_file.values, self.env_file.path

            candidates += [
                (
                    "file",
                    values.get("MAILCTL_PASSWORD_FILE", ""),
                    Source(ENV_FILE, "MAILCTL_PASSWORD_FILE", path),
                ),
                (
                    "command",
                    values.get("MAILCTL_PASSWORD_CMD", ""),
                    Source(ENV_FILE, "MAILCTL_PASSWORD_CMD", path),
                ),
                (
                    "env",
                    self.env_file.password or "",
                    Source(ENV_FILE, "MAILCTL_PASSWORD", path),
                ),
            ]

        candidates += [
            (
                "file",
                env.get("MAILCTL_PASSWORD_FILE", ""),
                Source(ENVIRONMENT, "MAILCTL_PASSWORD_FILE"),
            ),
            (
                "command",
                env.get("MAILCTL_PASSWORD_CMD", ""),
                Source(ENVIRONMENT, "MAILCTL_PASSWORD_CMD"),
            ),
            (
                "env",
                env.get("MAILCTL_PASSWORD", ""),
                Source(ENVIRONMENT, "MAILCTL_PASSWORD"),
            ),
            (
                "file",
                self.toml_password_file,
                Source(CONFIG_FILE, "password_file", toml),
            ),
            (
                "command",
                self.toml_password_cmd,
                Source(CONFIG_FILE, "password_cmd", toml),
            ),
        ]

        return [entry for entry in candidates if entry[1]]

    # ------------------------------------------------------------------------
    def credential_files(self) -> list[Path]:
        """Return every file this run could read a password from: each
        configured password file, whichever rung would win, and the env
        file, which may hold ``MAILCTL_PASSWORD`` itself. Paths only;
        nothing is opened, and a value that cannot be a path is no file."""
        files = []

        for kind, value, _origin in self.password_sources():
            if kind == "file" and isinstance(value, str):
                with contextlib.suppress(NotAPath):
                    files.append(expand_path(value))

        if self.env_file is not None:
            files.append(self.env_file.path)

        return files

    # ------------------------------------------------------------------------
    def password_origin(self) -> Source | None:
        """Report where the password comes (or came) from, never what it is.

        The prompt counts as a source only when a prompter is set; with
        none, and nothing configured, there is no source and None says so.
        """
        if self._password_origin is not None:
            return self._password_origin

        sources = self.password_sources()

        if sources:
            return sources[0][2]

        if self.prompter is not None:
            return Source(PROMPT)

        return None

    # ------------------------------------------------------------------------
    def password_state(self) -> str:
        """Report whether a credential is available, never what it is.

        Every return value is a fixed literal chosen from
        ``PASSWORD_STATE_LABELS``; none is derived from the credential, so
        this is safe to print, log, and put in an error message.
        """
        if self._password is not None:
            return "set"

        sources = self.password_sources()

        if not sources:
            return "unset"

        kind, _value, _origin = sources[0]

        return PASSWORD_STATE_LABELS[kind]

    # ------------------------------------------------------------------------
    def password(self) -> Secret:
        """Resolve the password, asking the prompter only as a last resort.

        The order is ``password_sources()``; the prompt is the last rung
        below all of them. Resolution is deferred until a connection is
        actually opened so that ``--help`` and the offline code paths
        never trigger a prompt or run a credential command.

        The interactive prompt itself is *not* implemented here: a core
        module must not own a terminal interaction, or a non-terminal
        front-end could never reuse it. The caller supplies ``prompter``
        (the CLI's prompter asks through ``getpass`` where there is a
        terminal); with none set, or one that answers None, the absence
        of a credential is simply an error.
        """
        if self._password is not None:
            return self._password

        sources = self.password_sources()

        if sources:
            kind, value, origin = sources[0]
            password = self._resolve_source(kind, value)

        elif self.prompter is not None:
            origin = Source(PROMPT)

            # Input that ends before an answer is no password, not a crash.
            try:
                answer = self.prompter(
                    f"Password for {self.user or 'account'}: "
                )

            except EOFError:
                raise _no_password(prompt_ended=True) from None

            except UnicodeDecodeError:
                # Its text shows a byte of what was typed, and where.
                raise MailctlError(
                    "the password given is not valid UTF-8, so nothing was "
                    "sent; give it again",
                    code="credentials_not_utf8",
                    fields={"which": "password"},
                ) from None

            if answer is None:
                raise _no_password()

            password = answer if isinstance(answer, Secret) else Secret(answer)

        else:
            raise _no_password()

        # The password is kept only once it is known not to be empty: the
        # next connection would send an empty one without asking again.
        if not password:
            raise _no_password()

        self._password, self._password_origin = password, origin

        return password

    # ------------------------------------------------------------------------
    def forget_prompted_password(self) -> None:
        """Drop a password the prompt supplied, so the next connection asks
        again; one that failed (``password_refused``) would otherwise fail
        every retry.

        One from a file, a command, or a setting is kept: asking again
        cannot change it, and re-running a command could have side effects.
        """
        origin = self._password_origin

        if origin is not None and origin.kind == PROMPT:
            self._password = None
            self._password_origin = None

    # ------------------------------------------------------------------------
    def _resolve_source(self, kind: str, value: str | Secret) -> Secret:
        """Turn one ``(kind, value)`` source into a credential."""
        if isinstance(value, Secret):
            return value

        if kind == "file":
            try:
                path = expand_path(value)

            except NotAPath as exc:
                raise MailctlError(
                    f"the password file cannot be read -- {exc}",
                    code="password_file_unreadable",
                ) from None

            return read_password_file(path)

        if kind == "command":
            return run_password_command(value)

        return Secret(value)

    # ------------------------------------------------------------------------
    def legacy_settings(self) -> list[LegacySetting]:
        """Report old setting names this run would once have read."""
        env = os.environ if self.environ is None else self.environ

        return legacy_settings(env, self.env_file)

    # ------------------------------------------------------------------------
    def require(self, *names: str) -> None:
        """Fail with a single actionable message if a setting is missing."""
        missing = [name for name in names if not getattr(self, name, None)]

        if not missing:
            return

        raise MailctlError(
            f"missing required setting(s): {', '.join(missing)}. "
            f"Set the matching MAILCTL_* variable, or add it to "
            f"{config_path()}",
            code="missing_settings",
            fields={"settings": tuple(missing), "config": str(config_path())},
        )


# ############################################################################
# Loading
# ############################################################################


# ----------------------------------------------------------------------------
def _config_home() -> Path:
    """Return ``$XDG_CONFIG_HOME``, or ``~/.config`` where it is unset."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


# ----------------------------------------------------------------------------
def config_dir() -> Path:
    """Return mailctl's own directory, honouring ``XDG_CONFIG_HOME``."""
    return _config_home() / "mailctl"


# ----------------------------------------------------------------------------
def legacy_config_dir() -> Path:
    """Return the directory the tool used under its old name.

    Nothing is read from it -- the rename was a clean break. It is named
    here so that its presence can be reported and its contents moved.
    """
    return _config_home() / LEGACY_DIR_NAME


# ----------------------------------------------------------------------------
def config_path() -> Path:
    """Return the TOML config location, honouring ``XDG_CONFIG_HOME``."""
    return config_dir() / "config.toml"


# ----------------------------------------------------------------------------
def default_backup_dir() -> Path:
    """Return where script backups are written by default.

    This is the **config** directory, not the state directory. XDG would
    call a backup state -- it is machine-generated data the program can
    recreate, not something the user edits -- and putting it here is a
    deliberate departure from that, not something XDG endorses.

    The reason is that a backup the user cannot find is not a backup. The
    config directory is the one mailctl path a user already knows, having
    put ``config.toml`` there; ``~/.local/state`` is a path most people
    have never opened, and the moment it matters is the moment a script
    has just been mangled and nobody wants to go looking. Co-locating also
    keeps ``mailctl filterset backup`` and the automatic pre-upload backup
    in one place instead of two.

    ``MAILCTL_BACKUP_DIR`` / ``backup_dir`` override it either way.
    """
    return config_dir() / "backups"


# ----------------------------------------------------------------------------
def baseline_dir() -> Path:
    """Return where saved baselines live: beside the backups, for the
    reason ``default_backup_dir`` gives. One file per host."""
    return config_dir() / "baselines"


# ----------------------------------------------------------------------------
def read_config_file(path: Path) -> dict:
    """Parse the TOML config file, tolerating its absence."""
    if not path.is_file():
        return {}

    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)

    except tomllib.TOMLDecodeError as exc:
        raise MailctlError(
            f"{path}: invalid TOML -- {exc}", code="config_invalid"
        ) from exc

    except OSError as exc:
        raise MailctlError(
            f"{path}: cannot read -- {exc}", code="config_unreadable"
        ) from exc


# Anything a shell would take as a variable name.
_ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXPORT = re.compile(r"export\s+")


# ----------------------------------------------------------------------------
def read_env_file(path: Path) -> EnvFile:
    """Read the ``MAILCTL_*`` settings from a dotenv-style file.

    The accepted form is the plain one people write by hand: ``KEY=VALUE``
    lines, an optional leading ``export``, blank lines and ``#`` comment
    lines skipped, and one pair of matching single or double quotes
    stripped from a value. Nothing is interpolated or unescaped, and a
    value cannot span lines; an unquoted value has its surrounding
    whitespace removed, a quoted one keeps everything inside the quotes.

    A line that is none of those is an error naming the file and the line
    number and **never** the line, because the line may be a password.
    A file that cannot be read, or is not UTF-8, is not named at all: its
    path was typed as an option's value, and a password given in the wrong
    place would land there (#373).

    A file that sets ``MAILCTL_PASSWORD`` is held to the password-file
    bar: any group or other permission bit and it is refused. The mode is
    taken from the open handle, so it is the mode of the file just read.
    """
    try:
        with path.open(encoding="utf-8") as handle:
            mode = os.fstat(handle.fileno()).st_mode & 0o777
            lines = handle.read().splitlines()

    except OSError as exc:
        raise MailctlError(
            f"the env file cannot be read -- "
            f"{exc.strerror or type(exc).__name__}",
            code="env_file_unreadable",
        ) from None

    except UnicodeDecodeError as exc:
        raise MailctlError(
            f"the env file is not valid UTF-8 -- {exc.reason}",
            code="env_file_not_utf8",
        ) from None

    env_file = EnvFile(path=path)

    for number, raw in enumerate(lines, start=1):
        line = raw.strip()

        if not line or line.startswith("#"):
            continue

        key, value = _parse_env_line(line, path, number)

        if key in LEGACY_ENV_NAMES:
            env_file.legacy_names.add(key)

            continue

        if not key.startswith(ENV_PREFIX):
            continue

        if key == "MAILCTL_PASSWORD":
            env_file.password = Secret(value)

        else:
            env_file.values[key] = value

    if env_file.password is not None and mode & 0o077:
        raise MailctlError(
            f"env file {path} sets MAILCTL_PASSWORD and is readable by "
            f"group/other (mode {mode:04o});\n"
            "mailctl refuses to use it.\n"
            f"Fix with: chmod 600 {path}",
            code="env_file_mode",
        )

    return env_file


# ----------------------------------------------------------------------------
def legacy_settings(
    environ: Mapping[str, str], env_file: EnvFile | None = None
) -> list[LegacySetting]:
    """Find old ``MXROUTE_*`` settings whose new name is set nowhere.

    Only names are looked at: a key's presence is tested with ``in``, and
    no value is read, compared, or copied -- one of these is a password.
    An old name whose new name is set in either place is left out, since
    the new one is what the run reads and nothing was lost.
    """
    file_names: set[str] = set()
    file_current: set[str] = set()

    if env_file is not None:
        file_names = env_file.legacy_names
        file_current = set(env_file.values)

        if env_file.password is not None:
            file_current.add("MAILCTL_PASSWORD")

    found = []

    for old, new in LEGACY_ENV_NAMES.items():
        if new in environ or new in file_current:
            continue

        if env_file is not None and old in file_names:
            found.append(
                LegacySetting(old, new, Source(ENV_FILE, old, env_file.path))
            )

        if old in environ:
            found.append(LegacySetting(old, new, Source(ENVIRONMENT, old)))

    return found


# ----------------------------------------------------------------------------
def _parse_env_line(line: str, path: Path, number: int) -> tuple[str, str]:
    """Split one stripped, non-comment line into ``(key, value)``.

    Every error names the line by number only.
    """
    line = _EXPORT.sub("", line, count=1) if _EXPORT.match(line) else line

    key, sep, value = line.partition("=")
    key, value = key.strip(), value.strip()

    if not sep or not _ENV_KEY.fullmatch(key):
        raise MailctlError(
            f"env file {path}, line {number}: not a KEY=VALUE line "
            f"(the line is not shown, as it may hold a password)",
            code="env_file_invalid",
        )

    if value[:1] in ("'", '"'):
        if len(value) < 2 or value[-1] != value[0]:
            raise MailctlError(
                f"env file {path}, line {number}: unterminated quote "
                f"(values cannot span lines; the line is not shown, as it "
                f"may hold a password)",
                code="env_file_invalid",
            )

        value = value[1:-1]

    return key, value


# ----------------------------------------------------------------------------
def check_password_file_mode(path: Path) -> None:
    """Refuse a password file that group or other can reach.

    Any bit in ``0o077`` means somebody other than the owner can read the
    credential, so ``0600`` and ``0400`` pass and ``0640``, ``0604``,
    ``0644`` and the rest do not. The owner's own bits are not our
    business; only shared access is.

    The check runs before the file is opened, so a file with a bad mode is
    never read at all. ``libpq`` treats ``~/.pgpass`` the same way, except
    that it silently ignores the file; this names it and stops, because
    here the file was asked for by name and ignoring it would send the
    caller down the rest of the ladder without saying so.

    Where the path cannot be read, it is not named, and the original error
    is not chained: the path may be a password given in the wrong place.
    After that check the file exists, so its path is named.
    """
    try:
        mode = path.stat().st_mode & 0o777

    except OSError as exc:
        raise MailctlError(
            f"the password file cannot be read -- "
            f"{exc.strerror or type(exc).__name__}",
            code="password_file_unreadable",
        ) from None

    if not mode & 0o077:
        return

    raise MailctlError(
        f"password file {path} is readable by group/other "
        f"(mode {mode:04o});\n"
        "mailctl refuses to read it.\n"
        f"Fix with: chmod 600 {path}",
        code="password_file_mode",
    )


# ----------------------------------------------------------------------------
class NotAPath(ValueError):
    """Text no file can be named by. It says why and never quotes the text,
    which may be a password given in the wrong place."""


# ----------------------------------------------------------------------------
def plain_path(value: str) -> Path:
    """``value`` as a path, nothing expanded; :class:`NotAPath` if it holds
    a NUL, which every use of the path would fail on."""
    if "\0" in value:
        raise NotAPath("it holds a NUL character, which no path can")

    return Path(value)


# ----------------------------------------------------------------------------
def expand_path(value: str) -> Path:
    """Expand ``$VAR`` / ``${VAR}`` and a leading ``~`` in a path.

    Both are ordinary things to write in a config file, and neither is
    expanded by anything else there (nor by the shell in
    ``--password-file=~/pw``). An unset variable is left as written.
    Raises :class:`NotAPath` where the result cannot be a path.
    """
    path = plain_path(os.path.expandvars(value))

    try:
        return path.expanduser()

    except RuntimeError:
        raise NotAPath(
            "its ~ stands for no home directory: no such user, or one "
            "without a home"
        ) from None


# ----------------------------------------------------------------------------
def _setting_path(value: str, setting: str, origin: Source) -> Path:
    """A path setting's value, expanded, or the refusal naming the setting
    and where it was set."""
    try:
        return expand_path(value)

    except NotAPath as exc:
        raise MailctlError(
            f"{setting}: this cannot be a path -- {exc} "
            f"(from {origin.describe()})",
            code="setting_invalid",
            fields={"setting": setting},
        ) from None


# ----------------------------------------------------------------------------
def read_password_file(path: Path) -> Secret:
    """Read a password from a file, checking its mode first.

    Exactly one trailing newline is removed, the one every editor adds,
    and nothing else. Trailing spaces are left alone, because a space can
    be part of a password and eating it silently produces an
    authentication failure with no visible cause.

    A file that holds nothing but whitespace is refused rather than
    treated as a password of spaces: it is the shape an empty or
    half-written file takes, and the same unexplainable auth failure is
    the alternative.

    No error here quotes the file's contents, only the path of a file that
    exists.
    """
    check_password_file_mode(path)

    try:
        raw = path.read_text(encoding="utf-8")

    except OSError as exc:
        raise MailctlError(
            f"the password file {path} cannot be read -- "
            f"{exc.strerror or type(exc).__name__}",
            code="password_file_unreadable",
        ) from exc

    except UnicodeDecodeError as exc:
        raise MailctlError(
            f"{path}: password file is not valid UTF-8 -- {exc.reason}",
            code="password_file_not_utf8",
        ) from None

    value = strip_one_newline(raw)

    if not value.strip():
        raise MailctlError(
            f"{path}: password file is empty", code="password_file_empty"
        )

    return Secret(value)


# ----------------------------------------------------------------------------
def strip_one_newline(text: str) -> str:
    """Remove a single trailing ``\\n`` or ``\\r\\n``, and nothing else."""
    if text.endswith("\r\n"):
        return text[:-2]

    if text.endswith("\n"):
        return text[:-1]

    return text


# ----------------------------------------------------------------------------
def run_password_command(command: str) -> Secret:
    """Run a credential command and capture its first stdout line.

    Split with ``shlex`` and run without a shell so the password can never
    be re-expanded by one. On failure only the exit status and the program
    name are reported: a credential helper's stderr is not a safe thing to
    echo, since it may quote the value it was asked for. The program is
    named only once it has run: until then the command may be a password
    given in the wrong place.
    """
    if "\0" in command:
        raise MailctlError(
            "the password command holds a NUL character, which no command can",
            code="password_command_invalid",
        )

    try:
        argv = shlex.split(command)

    except ValueError:
        raise MailctlError(
            "the password command cannot be split into words: a quote is "
            "never closed, or it ends in a backslash",
            code="password_command_invalid",
        ) from None

    if not argv:
        raise MailctlError(
            "password command is empty", code="password_command_empty"
        )

    # Its stdin is never ours to lend: under the API it is the client's
    # pipe, and a helper reading it would take the client's requests.
    try:
        completed = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            # A byte that is not text is kept as a lone surrogate, and
            # refused below only where it is in the line that is read.
            errors="surrogateescape",
            check=False,
        )

    except OSError as exc:
        raise MailctlError(
            f"the password command could not be run -- "
            f"{exc.strerror or type(exc).__name__}",
            code="password_command_failed",
        ) from None

    if completed.returncode != 0:
        raise MailctlError(
            f"password command {argv[0]!r} failed with exit "
            f"{completed.returncode} (its output is not shown, as it may "
            f"contain the credential)",
            code="password_command_failed",
        )

    value = completed.stdout.split("\n", 1)[0].strip()

    if not value:
        raise MailctlError(
            f"password command {argv[0]!r} produced no output",
            code="password_command_no_output",
        )

    try:
        value.encode("utf-8")

    except UnicodeEncodeError:
        raise MailctlError(
            f"password command {argv[0]!r} printed a line that is not valid "
            f"UTF-8 (it is not shown, as it may be the credential)",
            code="password_command_not_utf8",
        ) from None

    return Secret(value)


# ----------------------------------------------------------------------------
def password_refused(error: MailctlError) -> bool:
    """Whether ``error`` says the password cannot log in, so every retry
    with it fails: the server refused it, or it could not be sent. A
    username that could not be sent says nothing of the password."""
    if error.code == "auth_failed":
        return True

    return (
        error.code in ("credentials_not_ascii", "credentials_not_utf8")
        and error.fields.get("which") == "password"
    )


# ----------------------------------------------------------------------------
def _pick(*candidates: str | None, default: str) -> str:
    """Return the first candidate that is neither None nor empty."""
    for candidate in candidates:
        if candidate not in (None, ""):
            return candidate

    return default


# ----------------------------------------------------------------------------
def _as_port(value, label: str) -> int:
    """Coerce a port to int with a message naming which port failed."""
    try:
        return int(value)

    except (TypeError, ValueError) as exc:
        raise MailctlError(
            f"{label}: {value!r} is not a port number",
            code="setting_invalid",
            fields={"setting": label},
        ) from exc


# The disabled_extensions value meaning "disable nothing". Reserved, so it
# can never be taken for an extension's name.
DISABLE_NOTHING = "none"


# ----------------------------------------------------------------------------
def _as_bool(value: object, name: str, origin: Source) -> bool:
    """Read setting ``name`` as a boolean: TOML's own, or the word, since
    a variable can only hold text."""
    word = str(value).lower()

    if word not in ("true", "false"):
        raise MailctlError(
            f"{name}: {value!r} is not true or false "
            f"(from {origin.describe()})",
            code="setting_invalid",
            fields={"setting": name},
        )

    return word == "true"


# ----------------------------------------------------------------------------
def _as_list(value, name: str, items: str, origin: Source) -> list[str]:
    """Read setting ``name``, a list of ``items``, dropping blanks.

    A flag and the config file give a list, and a variable gives one
    comma-separated string -- TOML has lists, so a string there is refused
    rather than guessed at.
    """
    if isinstance(value, str) and origin.kind != CONFIG_FILE:
        value = value.split(",")

    if not isinstance(value, list | tuple) or not all(
        isinstance(item, str) for item in value
    ):
        raise MailctlError(
            f"{name}: expected a list of {items} (from {origin.describe()})",
            code="setting_invalid",
            fields={"setting": name},
        )

    return [item.strip() for item in value if item.strip()]


# ----------------------------------------------------------------------------
def _as_extension_names(value, origin: Source) -> frozenset[str]:
    """Normalize ``disabled_extensions`` from whichever source won.

    Names are case-insensitive, as Sieve's own are, so they are kept
    lower-cased.

    ``none`` is reserved: alone it is an explicitly empty list, which --
    unlike an empty value -- stops the ladder, so one run can clear a
    config-file list. Beside another name it is refused.
    """
    names = frozenset(
        item.lower()
        for item in _as_list(
            value, "disabled_extensions", "extension names", origin
        )
    )

    if DISABLE_NOTHING not in names:
        return names

    if len(names) > 1:
        raise MailctlError(
            f"disabled_extensions: '{DISABLE_NOTHING}' means disable "
            f"nothing and cannot be combined with extension names "
            f"(from {origin.describe()})",
            code="setting_invalid",
            fields={"setting": "disabled_extensions"},
        )

    return frozenset()


# ----------------------------------------------------------------------------
def load_config(args, environ: Mapping[str, str] | None = None) -> Config:
    """Build a Config from CLI args, an env file, environment, and TOML.

    ``args`` is the parsed argparse namespace; any of the connection
    attributes may be absent or None, which simply defers to the next
    source in the resolution order. ``args.env_file``, when set, names an
    env file whose ``MAILCTL_*`` lines rank just below the flags.

    ``environ`` is the ambient environment, ``os.environ`` when None. It
    is only read, never written: the env file's values are layered over it
    here rather than exported into the process.
    """
    environ = os.environ if environ is None else environ

    env_file_arg = getattr(args, "env_file", None)

    try:
        env_file = (
            read_env_file(expand_path(env_file_arg)) if env_file_arg else None
        )

    except NotAPath as exc:
        raise MailctlError(
            f"the env file cannot be read -- {exc}",
            code="env_file_unreadable",
        ) from None

    toml = config_path()
    file_values = read_config_file(toml)

    sources: dict[str, Source] = {}

    def resolve(
        field_name: str,
        *,
        flag: str | None = None,
        var: str | None = None,
        key: str | None = None,
        default: tuple[Any, Source] | None = None,
    ) -> Any:
        """Take the first source that supplies a value, and record it."""
        candidates = []

        if flag:
            candidates.append(
                (getattr(args, flag, None), Source(FLAG, _flag_name(flag)))
            )

        if var and env_file is not None:
            candidates.append(
                (
                    env_file.values.get(var),
                    Source(ENV_FILE, var, env_file.path),
                )
            )

        if var:
            candidates.append((environ.get(var), Source(ENVIRONMENT, var)))

        if key:
            candidates.append(
                (file_values.get(key), Source(CONFIG_FILE, key, toml))
            )

        for value, origin in candidates:
            if value not in (None, ""):
                sources[field_name] = origin

                return value

        sources[field_name] = default[1] if default else Source(DEFAULT)

        return default[0] if default else None

    def setting(name: str, default: str | int | None = ""):
        """The common shape: a flag, a variable, and a key of one name."""
        return resolve(
            name,
            flag=name,
            var=f"{ENV_PREFIX}{name.upper()}",
            key=name,
            default=(default, Source(DEFAULT)),
        )

    provider = setting("provider", DEFAULT_PROVIDER)
    host = setting("host")
    user = setting("user")

    imap_host, smtp_host = (
        resolve(
            name,
            flag=name,
            var=f"{ENV_PREFIX}{name.upper()}",
            key=name,
            default=(host, Source(DERIVED, "host")) if host else None,
        )
        for name in ("imap_host", "smtp_host")
    )

    imap_port = _as_port(setting("imap_port", DEFAULT_IMAP_PORT), "imap_port")
    sieve_port = _as_port(
        setting("sieve_port", DEFAULT_SIEVE_PORT), "sieve_port"
    )
    smtp_port = _as_port(setting("smtp_port", DEFAULT_SMTP_PORT), "smtp_port")
    sieve_tls = setting("sieve_tls", DEFAULT_SIEVE_TLS)

    if sieve_tls not in SIEVE_TLS_MODES:
        raise MailctlError(
            f"sieve_tls: {sieve_tls!r} is not one of "
            f"{', '.join(SIEVE_TLS_MODES)} "
            f"(from {sources['sieve_tls'].describe()})",
            code="setting_invalid",
            fields={"setting": "sieve_tls"},
        )

    backup_dir = setting("backup_dir", None)

    # The root limits backup_dir rather than supplying a value, so no rung
    # that sets backup_dir may set it: a flag, an env file, or config.toml
    # that could would lift the very limit it is held to (#230). Only the
    # environment the process was started in is read, which is what an
    # installation such as the Docker image controls.
    root = environ.get(BACKUP_ROOT_VAR)

    if root:
        sources["backup_root"] = Source(ENVIRONMENT, BACKUP_ROOT_VAR)

    # A list, but it climbs the ladder like any scalar: the highest source
    # that sets it replaces the rest, so a one-run flag can narrow or widen
    # what the config file says without the user having to unset anything.
    disabled_raw = resolve(
        "disabled_extensions",
        flag="disable_extension",
        var="MAILCTL_DISABLED_EXTENSIONS",
        key="disabled_extensions",
        default=((), Source(DEFAULT)),
    )
    disabled_extensions = _as_extension_names(
        disabled_raw, sources["disabled_extensions"]
    )

    default_folder = resolve(
        "default_folder", key="default_folder", default=("", Source(DEFAULT))
    )
    source_folder = resolve(
        "source_folder",
        flag="folder",
        var="MAILCTL_SOURCE_FOLDER",
        key="source_folder",
        default=(DEFAULT_SOURCE_FOLDER, Source(DEFAULT)),
    )

    trash_folder, junk_folder, drafts_folder, sent_folder = (
        resolve(
            f"{role}_folder",
            var=f"MAILCTL_{role.upper()}_FOLDER",
            key=f"{role}_folder",
            default=("", Source(DEFAULT)),
        )
        for role in ("trash", "junk", "drafts", "sent")
    )

    delete_mode = resolve(
        "delete_mode",
        var="MAILCTL_DELETE_MODE",
        key="delete_mode",
        default=(DELETE_TO_TRASH, Source(DEFAULT)),
    )

    if delete_mode not in DELETE_MODES:
        raise MailctlError(
            f"delete_mode: {delete_mode!r} is not one of "
            f"{', '.join(DELETE_MODES)} "
            f"(from {sources['delete_mode'].describe()})",
            code="setting_invalid",
            fields={"setting": "delete_mode"},
        )

    send_as_raw = resolve(
        "send_as",
        var="MAILCTL_SEND_AS",
        key="send_as",
        default=((), Source(DEFAULT)),
    )
    send_as = tuple(
        _as_list(send_as_raw, "send_as", "addresses", sources["send_as"])
    )

    folder_alias_notice = _as_bool(
        resolve(
            "folder_alias_notice",
            var="MAILCTL_FOLDER_ALIAS_NOTICE",
            key="folder_alias_notice",
            default=(True, Source(DEFAULT)),
        ),
        "folder_alias_notice",
        sources["folder_alias_notice"],
    )

    consulted = [Source(ENVIRONMENT)]

    if env_file is not None:
        consulted.insert(0, Source(ENV_FILE, path=env_file.path))

    if toml.is_file():
        consulted.append(Source(CONFIG_FILE, path=toml))

    config = Config(
        provider=provider or DEFAULT_PROVIDER,
        host=host or "",
        user=user or "",
        imap_host=imap_host or "",
        imap_port=imap_port,
        sieve_port=sieve_port,
        sieve_tls=sieve_tls,
        smtp_host=smtp_host or "",
        smtp_port=smtp_port,
        default_folder=default_folder,
        source_folder=source_folder,
        trash_folder=trash_folder,
        junk_folder=junk_folder,
        drafts_folder=drafts_folder,
        sent_folder=sent_folder,
        delete_mode=delete_mode,
        send_as=send_as,
        folder_alias_notice=folder_alias_notice,
        disabled_extensions=disabled_extensions,
        # Four fields rather than two: which source a credential came from
        # is what decides the order, so collapsing a flag and a config-file
        # value into one field would throw the answer away before
        # password_sources() is ever asked the question.
        inline_password=_pick(getattr(args, "password", None), default=""),
        password_file=_pick(getattr(args, "password_file", None), default=""),
        password_cmd=_pick(getattr(args, "password_cmd", None), default=""),
        toml_password_file=_pick(file_values.get("password_file"), default=""),
        toml_password_cmd=_pick(file_values.get("password_cmd"), default=""),
        backup_dir=_setting_path(
            backup_dir, "backup_dir", sources["backup_dir"]
        )
        if backup_dir
        else default_backup_dir(),
        backup_root=_setting_path(root, "backup_root", sources["backup_root"])
        if root
        else None,
        sources=sources,
        consulted=consulted,
        env_file=env_file,
        environ=environ,
    )

    # Here, so a run is refused before it connects or writes anything; the
    # utilities check again where each backup is written.
    check_backup_location(
        config, config.backup_dir, "backup_dir", sources["backup_dir"]
    )

    return config


# ----------------------------------------------------------------------------
def check_backup_location(
    config: Config, path: Path, setting: str, origin: Source | None = None
) -> None:
    """Refuse a backup at ``path`` unless it is inside ``config.backup_root``.

    Both are resolved first, symlinks included, so neither ``..`` nor a
    link inside the root leads a backup out of it. ``setting`` names what
    chose ``path`` (``backup_dir``, or a utility's ``output``) and
    ``origin`` where that came from, both for the message. Nothing is
    checked where no root is set.
    """
    if config.backup_root is None:
        return

    root = config.backup_root.resolve()
    where = Path(path).resolve()

    if where.is_relative_to(root):
        return

    origin_text = f" (from {origin.describe()})" if origin else ""

    raise MailctlError(
        f"backups would be written to {where}{origin_text}, outside {root}, "
        f"the one directory {BACKUP_ROOT_VAR} lets them go",
        code="backup_outside_root",
        fields={"setting": setting, "where": str(where), "root": str(root)},
    )


# ----------------------------------------------------------------------------
def _flag_name(dest: str) -> str:
    """Spell an argparse ``dest`` the way the user typed it."""
    return f"--{dest.replace('_', '-')}"


# ----------------------------------------------------------------------------
def _no_password(*, prompt_ended: bool = False) -> MailctlError:
    """The refusal when no password source is in place, or when the prompt
    asked and its input ended (``prompt_ended`` set in the fields)."""
    if prompt_ended:
        return MailctlError(
            PROMPT_ENDED_MESSAGE,
            code="no_password",
            fields={"settings": NO_PASSWORD_SETTINGS, "prompt_ended": True},
        )

    return MailctlError(
        NO_PASSWORD_MESSAGE,
        code="no_password",
        fields={"settings": NO_PASSWORD_SETTINGS},
    )
