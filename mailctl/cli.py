"""Command-line interface.

This module is the CLI front-end and nothing else: it parses arguments,
turns them into the utilities' plain inputs, calls ``mailctl.utilities``
against the provider ``mailctl.engine`` opens, and renders what comes
back. Every decision a person makes -- confirming, ``--dry-run``,
``--yes`` -- is taken here, between a utility's plan and its execution.

Every mutating subcommand follows the same shape: work out what would
change, show it, and only then -- after a backup and the server's own
validation -- change it. ``--dry-run`` stops after the "show it" step.
"""

import argparse
import contextlib
import os
import re
import shlex
import shutil
import sys
import textwrap
import traceback
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NoReturn

from . import MailctlError, engine, json_output, utilities
from .config import (
    CONFIG_FILE,
    DEFAULT,
    ENV_FILE,
    ENVIRONMENT,
    PROMPT_ENDED,
    SIEVE_TLS_MODES,
    Config,
    load_config,
    password_refused,
)
from .criteria import (
    COMPARE_OPS,
    MATCH_MODES,
    Criteria,
    dump_filter,
    load_filter,
    parse_age,
    parse_date,
)
from .json_output import (
    MAYBE_SENT,
    NOTHING_SENT,
    SENT,
    SENT_COPY_UNKNOWN,
    SENT_DRAFT_UNKNOWN,
    SENT_REST_UNKNOWN,
)
from .rules import CERTAIN
from .utilities.extend import ExtendRequest, LikeMessage
from .utilities.folders import FolderCreation
from .utilities.identities import NEEDS_HOST_SETTING, NOT_ALLOWED
from .utilities.mail import DEFAULT_MAX_MESSAGES
from .utilities.messages import (
    DEFAULT_LIST_LIMIT,
    SORT_KEYS,
    SortOrder,
    decode_header_value,
)
from .utilities.reports import Wording
from .utilities.rules import (
    PLACE_AFTER,
    PLACE_BEFORE,
    PLACE_FIRST,
    PLACE_LAST,
    ActionSpec,
    DisplayDiff,
    Placement,
    RuleRequest,
)

__all__ = ["build_parser", "main"]

DEFAULT_MOVE_THRESHOLD = 25

# What 'check-baseline' exits with when it finds drift, so a scheduled run
# can tell "something changed" from "something that matters changed", and
# both from a failure (1) and a usage error (2).
DRIFT_INFO_EXIT = 3
DRIFT_SERIOUS_EXIT = 4

# The version of the document 'check-baseline --json' prints.
DRIFT_VERSION = json_output.DRIFT_VERSION
PREVIEW_LIMIT = 20

# Where 'probe --report' tells the user to file what it printed. mailctl
# only ever prints the body; the user reads it and files it themselves.
ISSUES = "harleypig/mailctl"
NEW_ISSUE_URL = f"https://github.com/{ISSUES}/issues/new"

ACTIVATE_HELP = (
    "make the filter set the active one, the one the server runs. Without "
    "it, a --filterset other than the active one is stored but left inactive"
)

# --folder has no argparse default: one there would outrank
# MAILCTL_SOURCE_FOLDER and source_folder in the config file (#63).
FOLDER_DEFAULT_HELP = "default: source_folder from the config, else INBOX"

# --json's help: a reading command prints its result, a write command its
# --dry-run plan. The shapes are listed in docs/SCRIPTING.md > Output for
# scripts.
JSON_HELP = "print the result as a JSON document, and nothing else on stdout"

# The connection options are the same on every command that reads the
# settings, so a command's own page names them in a line and leaves the
# list to one page, 'mailctl help connection' (#458).
CONNECTION = "connection"
CONNECTION_POINTER = (
    "the options naming the server, the account, and its password are "
    "taken here too; 'mailctl help connection' lists them"
)
JSON_PLAN_HELP = (
    "with --dry-run, print the plan as a JSON document, and nothing else on "
    "stdout; refused without --dry-run"
)

# The action flags refused with an explanation rather than an argparse
# "unrecognized arguments" error; see action_parser.
REFUSED_ACTION_FLAGS = ("redirect", "notify", "vacation")

NO_CRITERIA = (
    "no criteria given -- use --from/--to/--cc/--subject/--list-id/"
    "--header/--body, --filter FILE, or --like UID"
)

# 'filter extend' takes no --filter: a document says how a filter's rows are
# combined and compared, which is the saved filter's own.
NO_MATCH = (
    "no match to add was given -- use --from/--to/--cc/--subject/--list-id/"
    "--header/--body, or --like UID"
)

# Said after every save: the rule filters only new mail, and a user who
# expected the mail already there to move needs pointing at apply (#149).
ADD_LEAVES_MAIL = (
    "\nMail already delivered was not touched; to act on it, run "
    "'mailctl filter apply' with the same criteria and actions."
)

# The headers a person recognises one of their own emails by, shown by
# '--like' before it derives anything. List-Id earns its place
# beside the obvious four because '--derive auto' prefers it, so a rule
# derived from a mailing list has to show the header it came from.
IDENTIFYING_HEADERS = ("Date", "From", "To", "Subject", "List-Id")

# Wide enough that a real Subject or List-Id survives whole, capped so a
# pathological header cannot flood the screen. Deliberately wider than the
# preview table's columns: this is the step where the operator confirms
# they picked the right message, and clipping the value being verified
# defeats the purpose.
HEADER_WIDTH = 100

# The headers 'view' shows above a message body.
VIEW_HEADERS = ("Date", "From", "To", "Cc", "Subject", "List-Id")

# What a terminal may act on rather than draw: C0 controls other than tab
# and newline, DEL, and the C1 range. ESC, which opens every ANSI and OSC
# sequence, is among them, so escaping it leaves the rest of a sequence as
# inert visible text. A carriage return passes only as half of a CRLF --
# alone it rewinds the line so later text can overprint it.
#
# Also the bidi embeddings, overrides, and isolates (U+202A-U+202E,
# U+2066-U+2069): not terminal controls, but they reorder what is drawn,
# so 'invoice_<RLO>fdp.exe' displays as 'invoice_exe.pdf'. The marks
# U+200E, U+200F, and U+061C pass: they cannot reorder strong characters,
# and RTL mail uses them legitimately.
UNSAFE_CHARACTERS = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]"
    r"|\r(?!\n)"
)

# IMAP flag -> the mark the listing shows for it. Unread is the absence of
# \Seen, so it is handled apart.
FLAG_MARKS = (("\\flagged", "F"), ("\\answered", "R"), ("\\deleted", "D"))
MARK_LEGEND = "N unread, F flagged, R replied, D deleted, @ attachment"


# ############################################################################
# Small output helpers
# ############################################################################


# ----------------------------------------------------------------------------
def warn(message: str) -> None:
    """Print a warning to stderr so it survives a piped stdout."""
    print(f"warning: {message}", file=sys.stderr)


# ----------------------------------------------------------------------------
def emit_json(args, document: dict) -> int:
    """Write a --json document to the real stdout; see ``main``."""
    args.stdout.write(json_output.dumps(document))

    return 0


# ----------------------------------------------------------------------------
def confirm(prompt: str, assume_yes: bool) -> bool:
    """Ask for confirmation, failing closed on a non-interactive stdin.

    A prompt that cannot be answered must not silently proceed, and must not
    hang either -- so a non-tty without ``--yes`` is an error naming the
    flag that would have allowed it.
    """
    if assume_yes:
        return True

    if sys.stdin is None or not sys.stdin.isatty():
        raise MailctlError(
            f"{prompt} -- refusing to continue without a terminal to ask. "
            f"Re-run with --yes to confirm, or --dry-run to preview.",
            code="confirmation_needed",
        )

    answer = input(f"{prompt} [y/N] ").strip().lower()

    return answer in ("y", "yes")


# ----------------------------------------------------------------------------
def print_preview(messages: list, limit: int = PREVIEW_LIMIT) -> None:
    """Print a capped preview table of the messages that matched."""
    for message in messages[:limit]:
        print(format_summary(message))

    if len(messages) > limit:
        print(f"  ... and {len(messages) - limit} more")


# ----------------------------------------------------------------------------
def format_summary(message) -> str:
    """Render one message record as a fixed-width preview line.

    Rendering lives here rather than on the record: a MessageSummary is
    data, and a second front-end would want to lay it out differently.
    """
    return (
        f"  uid {message.uid:<8} {message.date:<20} "
        f"{clip(message.sender, 30):<30} {clip(message.subject, 50)}"
    )


# ----------------------------------------------------------------------------
def clip(value: str, width: int) -> str:
    """Make a display string safe, then truncate it to ``width``."""
    value = safe_line(value)

    if len(value) <= width:
        return value

    return value[: width - 1] + "…"


# ----------------------------------------------------------------------------
def safe_text(value: str) -> str:
    """Neutralize untrusted text -- mail content -- for a terminal.

    Every control character is replaced by its visible ``\\xNN`` escape,
    and every bidi override or isolate by its ``\\uNNNN`` escape, so a
    message cannot recolour, retitle, hyperlink, overprint, or reorder
    the terminal it is shown in. Printable text, tabs, and newlines pass
    as they are. Lone surrogates become U+FFFD, since no stream can
    encode them.
    """
    value = utilities.messages.LONE_SURROGATES.sub("\ufffd", value)

    return UNSAFE_CHARACTERS.sub(_escape_character, value)


# ----------------------------------------------------------------------------
def _escape_character(match: re.Match) -> str:
    code = ord(match.group())

    return f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}"


# ----------------------------------------------------------------------------
def safe_line(value: str) -> str:
    """``safe_text`` for a one-line field: whitespace runs, newlines
    included, collapse to one space so a header cannot forge a line."""
    return safe_text(" ".join(value.split()))


# ----------------------------------------------------------------------------
def human_size(size: int) -> str:
    """Render a byte count compactly: 812B, 4.2K, 1.3M."""
    if size < 1024:
        return f"{size}B"

    if size < 1024 * 1024:
        return f"{size / 1024:.1f}K"

    return f"{size / (1024 * 1024):.1f}M"


# ----------------------------------------------------------------------------
# What each half's progress is tagged with, the same for every provider.
PROGRESS_CHANNELS = {
    utilities.events.RULES: "filter",
    utilities.events.MAIL: "mail",
    utilities.events.SEND: "send",
}


# ----------------------------------------------------------------------------
def progress_from_args(args, stream=None):
    """Return the engine's progress callback.

    The engine reports protocol progress by calling back rather than
    printing, so the decision to show it -- and the decoration around it --
    is made once, here. Progress is shown under --verbose, on ``stream``;
    stdout by default.

    A server's alert or warning is shown with or without --verbose, since
    RFC 9051 and RFC 5804 have a client present one, and always on stderr,
    so --json's stdout stays the document alone -- a line each, as a
    warning's text may hold several. It is shown once per run: the same
    alert again, as on a reconnection's greeting, says nothing new.
    """
    shown = vars(args).setdefault("server_alerts_shown", set())

    def emit(half: str, message: str | utilities.events.ServerAlert):
        channel = PROGRESS_CHANNELS.get(half, half)

        if isinstance(message, utilities.events.ServerAlert):
            key = (channel, message.kind, message.text)

            if key not in shown:
                shown.add(key)

                for line in message.text.splitlines():
                    if line.strip():
                        print(
                            f"mailctl: {message.kind} from the {channel} "
                            f"server: {safe_line(line)}",
                            file=sys.stderr,
                        )

        elif args.verbose:
            print(f"[{channel}] {message}", file=stream or sys.stdout)

    return emit


# ----------------------------------------------------------------------------
def connect(config, args, *, rules: bool = True, mail: bool = False):
    """Open the provider with this invocation's progress reporting.

    Each half connects the first time the command uses it, so a command
    that fails on its own input fails before any login or password prompt.
    """
    return engine.connect(
        config,
        rules=rules,
        mail=mail,
        progress=progress_from_args(args),
    )


# ----------------------------------------------------------------------------
def render_event(event) -> None:
    """Print one step of a change as the engine reports it."""
    if isinstance(event, utilities.events.ScriptBackedUp):
        print(f"Backed up the current filter set to {event.path}")

    elif (
        isinstance(event, utilities.events.ScriptUploaded) and event.activated
    ):
        print(f"Uploaded and activated filter set {event.script!r}")

    elif isinstance(event, utilities.events.ScriptUploaded):
        print(f"Uploaded filter set {event.script!r}; it was not activated")

    elif isinstance(event, utilities.events.ScriptActivated):
        if event.script is None:
            print(NOTHING_RUNS_NOW)

        else:
            print(f"Filter set {event.script!r} is now the active one")

    elif isinstance(event, utilities.events.FolderCreated):
        report_folder_creation(event.result)

    elif isinstance(event, utilities.events.FolderRenamed):
        under = (
            f", with the {event.children} folder"
            f"{'s' if event.children != 1 else ''} under it"
            if event.children
            else ""
        )
        print(f"Renamed folder {event.old!r} to {event.new!r}{under}")

    elif isinstance(event, utilities.events.SubscriptionChanged):
        if event.subscribed:
            print(f"Subscribed to {event.folder!r}")

        else:
            print(f"Removed {event.folder!r} from the subscription list")


# ----------------------------------------------------------------------------
def print_activation(plan) -> None:
    """Say when an upload changes, or leaves alone, which filter set runs.

    The server runs one filter set. Editing another is legitimate, but a
    user who expects the edit to take effect needs telling that it will not
    -- and switching the running one is a change of its own, so it is shown
    before it happens rather than reported after.
    """
    if not plan.activate:
        print(
            f"\nFilter set {plan.script!r} is not the active one "
            f"({plan.active!r} is), so it is stored but not run. Pass "
            f"--activate to make it the active filter set."
        )

    elif plan.active is None:
        print(
            f"\nThe account has no active filter set; {plan.script!r} "
            f"will become the active filter set."
        )

    elif plan.active != plan.script:
        print(
            f"\nFilter set {plan.script!r} will become the active one, in "
            f"place of {plan.active!r}."
        )


# ----------------------------------------------------------------------------
def terminal_available() -> bool:
    """Whether getpass has a terminal to prompt on.

    getpass prompts on ``/dev/tty``, and failing that on stdin if stdin is
    a terminal. With neither it falls back to stdin and stderr, warns that
    the input may be echoed, and leaves its prompt on the line an error is
    written to. That last case is the one with nobody to ask (#485).
    """
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)

    except OSError:
        # If fd 0 was closed at startup, sys.stdin is None.
        return sys.stdin is not None and sys.stdin.isatty()

    try:
        return os.isatty(fd)

    finally:
        os.close(fd)


# ----------------------------------------------------------------------------
def ask_password(prompt: str) -> str | None:
    """``Config.prompter``: ask on the terminal, or say there is none.

    None tells the core nobody could be asked, so the run is refused as
    no password rather than prompting where no one will answer.
    """
    if not terminal_available():
        return None

    from getpass import getpass

    return getpass(prompt)


# ----------------------------------------------------------------------------
def configure(args):
    """Load the config and give it a way to ask for a password.

    ``config.py`` deliberately cannot prompt -- a core module owning a
    terminal interaction is what stops a non-terminal front-end reusing it
    -- so the front-end supplies the prompt. With no terminal there is
    nobody to ask, so none is supplied, and the reports name no prompt as
    the password's source (#489).
    """
    config = load_config(args)
    config.prompter = ask_password if terminal_available() else None

    warn_about_legacy_settings(
        utilities.migration.check_legacy_settings(config)
    )
    warn_about_inline_password(args)

    return config


# ----------------------------------------------------------------------------
def warn_about_legacy_settings(found) -> None:
    """Name each old setting this run ignored, and the name to use.

    Names and places only. The old variable's value is never read, so it
    cannot be shown -- one of them is a password.
    """
    for setting in found:
        warn(
            f"{setting.old} ({setting.where.describe()}) is no longer read; "
            f"rename it to {setting.new}"
        )


# ----------------------------------------------------------------------------
def warn_about_inline_password(args) -> None:
    """Say what ``--password`` costs, the way ``mysql`` does.

    The flag exists because it was asked for, and the warning exists
    because what it gives away is not obvious: an argument is readable in
    the process list by every user on the machine for as long as the
    command runs, and the shell has already written it to history by the
    time mailctl starts.

    The message names no part of the value.
    """
    if not getattr(args, "password", None):
        return

    warn(
        "a password given on the command line is visible in the process "
        "list to every user on this machine, and your shell has already "
        "saved it to history. Prefer --password-file or "
        "MAILCTL_PASSWORD_FILE."
    )


# ############################################################################
# Engine inputs from parsed args
# ############################################################################


# ----------------------------------------------------------------------------
def criteria_from_args(args) -> Criteria:
    """Build the Criteria model from the shared criteria flags.

    ``--match`` and ``--compare`` default to None so that giving one can be
    told apart from not; the model's own defaults stand in for them.
    """
    given = {
        name: getattr(args, name)
        for name in ("match", "compare")
        if getattr(args, name) is not None
    }

    if args.since is not None:
        given["since"] = parse_date(args.since, "--since")

    # add has no date --before: its --before places the rule (see
    # criteria_parser).
    if getattr(args, "received_before", None) is not None:
        given["before"] = parse_date(args.received_before, "--before")

    if args.older_than is not None:
        given["older_than"] = parse_age(args.older_than, "--older-than")

    criteria = Criteria(**given, unread=args.unread, flagged=args.flagged)

    for header, values in (
        ("From", getattr(args, "from_addr", None)),
        ("To", args.to),
        ("Cc", args.cc),
        ("Subject", args.subject),
        ("List-Id", args.list_id),
    ):
        for value in values or []:
            criteria.add(header, value)

    for item in args.header or []:
        if "=" not in item:
            raise MailctlError(
                f"--header expects NAME=VALUE, got {item!r}",
                code=ARGUMENTS,
            )

        name, value = item.split("=", 1)
        criteria.add(name, value)

    for value in args.body or []:
        criteria.add_body(value)

    return criteria


# ----------------------------------------------------------------------------
def criteria_given(args, missing: str = NO_CRITERIA) -> Criteria:
    """The criteria ``add`` and ``apply`` were given, checked before
    connecting: the criteria flags, or the ``--filter`` document.
    ``missing`` is what is said where there are none.

    With ``--like`` the result may be empty; the message supplies the rest
    once it has been read (:func:`message_like`).
    """
    flags = criteria_from_args(args)

    if args.derive is not None and args.like is None:
        raise MailctlError("--derive needs --like UID", code=ARGUMENTS)

    require_like_for_uidvalidity(args)

    if args.filter_file is None:
        if not flags and args.like is None:
            raise Refusal(missing, code="no_criteria")

        return flags

    if flags or args.match is not None or args.compare is not None:
        raise MailctlError(
            "--filter carries its own criteria; give criteria flags or "
            "--filter, not both",
            code=ARGUMENTS,
        )

    if args.like is not None:
        raise MailctlError(
            "--like and --filter both supply the criteria; give one of them",
            code=ARGUMENTS,
        )

    return read_filter(args.filter_file)


# ----------------------------------------------------------------------------
def read_filter(path: str) -> Criteria:
    """Read a filter document from ``path``, or standard input for '-'."""
    if path == "-":
        source, text = "standard input", sys.stdin.read()

    else:
        source = path

        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()

        except OSError as exc:
            raise MailctlError(
                f"cannot read filter file {path!r}: {exc.strerror}",
                code="filter_file_unreadable",
            ) from exc

        except UnicodeDecodeError as exc:
            raise MailctlError(
                f"filter file {path!r} is not UTF-8 text",
                code="filter_file_not_utf8",
            ) from exc

    try:
        return load_filter(text)

    except MailctlError as exc:
        raise MailctlError(
            f"{source}: {exc}", code=exc.code, fields=exc.fields
        ) from exc


# ----------------------------------------------------------------------------
def message_like(sessions, config, args, explicit: Criteria, file=None):
    """Read the ``--like`` message, show it, and return what it makes.

    The message is shown before anything else: it is the answer to "is
    this the message I meant?", which the criteria cannot give. ``file``
    is where that goes, for a caller keeping stdout for data.
    """
    like = utilities.mail.criteria_like(
        sessions,
        config.source_folder,
        args.like,
        explicit,
        args.derive or "auto",
        args.uidvalidity,
    )

    print_message(
        like.message.headers, like.message.uid, like.message.folder, file
    )

    for header in like.skipped:
        warn(f"message has no {header!r} header; skipping it")

    if not like.criteria:
        raise MailctlError(
            f"nothing to derive from uid {like.message.uid}: it has none of "
            f"the headers asked for ({', '.join(like.skipped)})",
            code="nothing_to_derive",
        )

    return like


# ----------------------------------------------------------------------------
def actions_from_args(args) -> ActionSpec:
    """Fold the action flags into the engine's ActionSpec.

    ``--mark-read`` is ``\\Seen`` and comes first; ``--flag`` values follow
    in the order given, without duplicates.
    """
    flags = ["\\Seen"] if args.mark_read else []

    for flag in args.flag or []:
        if flag not in flags:
            flags.append(flag)

    return ActionSpec(
        fileinto=args.fileinto,
        discard=args.discard,
        flags=tuple(flags),
        keep=args.keep,
        # Neither leaves it to the provider: its rules stop where it can.
        stop=True if args.stop else False if args.no_stop else None,
    )


# ----------------------------------------------------------------------------
def placement_from_args(args) -> Placement | None:
    """Fold the four placement flags into one value, or None if none given.

    argparse has already refused more than one of them, so the order of the
    branches only decides which attribute is read first, never which flag
    wins. None means no flag was given, which ``resolve_position`` reads as
    "append a new rule, leave an existing one alone".

    Raises ``MailctlError`` for ``--before ""`` or ``--after ""``: argparse
    accepts an empty name, and reading it as no flag would quietly append.
    """
    before = getattr(args, "place_before", None)
    after = getattr(args, "place_after", None)

    if before == "" or after == "":
        raise MailctlError(
            "--before and --after need a filter name", code=ARGUMENTS
        )

    if getattr(args, "place_first", False):
        return Placement(PLACE_FIRST)

    elif getattr(args, "place_last", False):
        return Placement(PLACE_LAST)

    elif before is not None:
        return Placement(PLACE_BEFORE, before)

    elif after is not None:
        return Placement(PLACE_AFTER, after)

    return None


# ----------------------------------------------------------------------------
def reject_forbidden(config, args) -> None:
    """Hand every refused action flag that was given to the engine."""
    utilities.rules.reject_actions(
        config,
        (name for name in REFUSED_ACTION_FLAGS if getattr(args, name, None)),
    )


# ############################################################################
# Rendering plans and results
# ############################################################################


# ----------------------------------------------------------------------------
def show_folder_plan(plan: utilities.folders.FolderPlan) -> None:
    """Say where filed mail goes, before anything is created."""
    if plan.status == utilities.folders.FOLDER_NONE:
        return

    if plan.delimiter_assumed:
        # Without a folder list the Maildir++ heuristic is the best that
        # can be done; --no-mail is opt-in precisely for this trade.
        warn(
            f"no mail connection: assuming delimiter {plan.delimiter!r}, "
            f"target folder {plan.folder!r}"
        )

    elif plan.requested != plan.folder:
        print(
            f"Folder {plan.requested!r} resolves to {plan.folder!r} "
            f"(delimiter {plan.delimiter!r})"
        )

    warn_about_case_variants(plan)
    warn_about_mail_folder(plan.folder, plan.mail_folder)


# ----------------------------------------------------------------------------
def warn_about_mail_folder(folder: str, other: str) -> None:
    """Say that the name given also fits a folder that can hold mail, where
    the one acted on only holds other folders."""
    if other:
        warn(
            f"{folder!r} only holds other folders, and {other!r} can hold "
            f"mail; this acts on {folder!r}. If you meant the other, give "
            f"its full name."
        )


# ----------------------------------------------------------------------------
def warn_about_case_variants(plan: utilities.folders.FolderPlan) -> None:
    """Say that a folder beside the target differs from it only in case."""
    if plan.case_variants:
        # Exact matching is right (#56), but a folder beside the target
        # that differs only in case is almost always the one meant, and a
        # create would otherwise make a second one without a word.
        variants = ", ".join(repr(name) for name in plan.case_variants)

        if plan.parent_only:
            warn(
                f"{variants} differs from {plan.folder!r} only in case; "
                f"folder names are case-sensitive, so it is another folder"
            )

            return

        effect = (
            "a second folder will be created beside it"
            if plan.status != utilities.folders.FOLDER_MISSING
            else "it does not count"
        )

        warn(
            f"no folder {plan.folder!r}, but {variants} differs only in "
            f"case; folder names are case-sensitive, so {effect}"
        )


# ----------------------------------------------------------------------------
def prepare_folder(
    sessions, config, args, request: RuleRequest
) -> utilities.folders.FolderPlan:
    """Plan the rule's target folder, say what it is, and settle it."""
    plan = utilities.folders.plan_folder(
        sessions,
        config,
        args.fileinto,
        create=args.create_folder,
        subscribe=not args.no_subscribe,
        delimiter=args.delimiter,
    )
    plan = utilities.rules.keep_delivery_create(
        sessions, config, request, plan
    )

    show_folder_plan(plan)

    if not args.json:
        warn_about_folder_alias(config, plan.folder, plan.alias)

    settle_folder(sessions, plan, args)

    return plan


# ----------------------------------------------------------------------------
def settle_folder(sessions, plan: utilities.folders.FolderPlan, args) -> None:
    """Report how the target folder comes to exist, creating it if due.

    Nothing is created here. A folder due for creation is announced
    now and created by the engine's execute step, after the change has
    been shown and decided on -- so a dry run, an abort, or a rejected
    plan leaves no stray folder behind.
    """
    utilities.folders.check_folder(sessions, plan)

    if plan.status == utilities.folders.FOLDER_MISSING:
        if plan.parent_only:
            warn(
                f"target folder {plan.folder!r} exists only as a parent of "
                f"other folders, so it cannot hold mail. Mail this filter "
                f"sends there may be lost; pass --create-folder to make it a "
                f"folder that can hold mail."
            )

        else:
            warn(
                f"target folder {plan.folder!r} does not exist. Mail filed "
                f"there may be lost; pass --create-folder to create it."
            )

    elif plan.status == utilities.folders.FOLDER_EXISTS:
        if plan.mailbox_disabled_by is not None:
            print(
                f"The filter being replaced creates its folder as mail "
                f"arrives, but the new one will not: "
                f"{utilities.folders.DELIVERY_CREATE} is disabled by mailctl "
                f"({plan.mailbox_disabled_by.describe()})."
            )

    elif plan.status == utilities.folders.FOLDER_SIEVE_CREATES:
        print(
            f"Folder {plan.folder!r} will be created by the filter, when "
            f"the first message is filed into it"
        )

        if plan.subscribe:
            # Reached under --no-mail, and where a replaced filter's
            # :create is kept for a folder that does not exist (#679 - edit
            # drops :create). Not reached for --create-folder with a mail
            # connection, which also makes and subscribes the folder over
            # IMAP (#40). Here Sieve
            # creates it at delivery time, when mailctl is not running and
            # cannot subscribe to it. Whether the server does so itself is
            # genuinely unknown -- RFC 5490 says :create creates the mailbox
            # and says nothing about subscription, and this account has
            # never been observed doing it either way.
            #
            # So the wording claims only the absence of a promise, not that
            # it will not happen. Asserting the stronger version would be
            # inventing a fact about the server, which is the failure
            # CONVENTIONS.md 'Confidence' exists to prevent.
            print(
                "  Nothing promises the server will subscribe to a folder a "
                "filter creates, so it may not appear in webmail until "
                "you subscribe to it: once the first message has created "
                f"it, run 'mailctl folder subscribe {plan.folder}'."
            )

    elif plan.status == utilities.folders.FOLDER_IMAP_CREATE:
        announce_folder_creation(plan, args.dry_run)

        if plan.mailbox_disabled_by is not None:
            print(
                f"  The filter files into the folder without creating it: "
                f"{utilities.folders.DELIVERY_CREATE} is disabled by mailctl "
                f"({plan.mailbox_disabled_by.describe()})."
            )

    elif plan.status == utilities.folders.FOLDER_BOTH_CREATE:
        announce_folder_creation(plan, args.dry_run)

        print(
            "  The filter also creates the folder as mail arrives, so it is "
            "made again if it is ever deleted."
        )


# ----------------------------------------------------------------------------
def subscription_words(
    plan: utilities.folders.FolderPlan, subscribed: str, declined: str
) -> str:
    """What creating the folder does about subscribing, as a clause.

    Nothing on a host that does not show folders by subscription: nothing
    is subscribed there, and nothing is hidden.
    """
    if not plan.by_subscription:
        return ""

    return subscribed if plan.subscribe else declined


# ----------------------------------------------------------------------------
def announce_folder_creation(
    plan: utilities.folders.FolderPlan, dry_run: bool
) -> None:
    """Say that the target folder will be made, before it is."""
    if dry_run:
        then = subscription_words(
            plan, " and subscribe to it", ", not subscribed (--no-subscribe)"
        )
        print(f"[dry-run] would create folder {plan.folder!r}{then}")

    elif plan.parent_only:
        then = subscription_words(
            plan, ", and subscribed to,", ", not subscribed (--no-subscribe),"
        )
        print(
            f"Folder {plan.folder!r} exists only as a parent of other "
            f"folders; it will be made able to hold mail{then} when the "
            f"change is applied"
        )

    else:
        then = subscription_words(
            plan, " and subscribed to", ", not subscribed (--no-subscribe),"
        )
        print(
            f"Folder {plan.folder!r} does not exist; it will be created"
            f"{then} when the change is applied"
        )


# ----------------------------------------------------------------------------
def report_folder_creation(result: FolderCreation) -> None:
    """Say what creating the folder achieved, including what it did not.

    Every branch here says something. An unsubscribed folder is invisible
    in webmail whether that was asked for or not, and the whole failure
    being fixed is that the invisibility arrived silently -- so an opt-out
    that printed nothing would reproduce the bug for whoever passes the
    flag without knowing what it costs.
    """
    folder = result.folder

    if not result.by_subscription:
        print(f"Created folder {folder!r}")

        return

    if result.subscribed:
        print(f"Created folder {folder!r} and subscribed to it")

        return

    if result.subscribe_error:
        warn(
            f"created folder {folder!r}, but subscribing to it failed: "
            f"{result.subscribe_error}. The folder exists and mail filed "
            f"there will arrive, but it will not appear in webmail until "
            f"you subscribe to it: run 'mailctl folder subscribe {folder}'."
        )

        return

    print(
        f"Created folder {folder!r}; not subscribed (--no-subscribe), "
        f"so it will not appear in webmail ('mailctl folder subscribe "
        f"{folder}' shows it later)."
    )


# ----------------------------------------------------------------------------
def print_script_diff(report: DisplayDiff) -> None:
    """Show the diff, and say what the diff itself is not showing.

    Both sides are rendered in mailctl's own formatting so the rule
    change is legible rather than buried under the renderer's layout. The
    cost of that is a reformat the reader can no longer see in the diff,
    and hiding it silently would be a worse trade than the noise it
    removes -- so it is reported instead.

    The note only appears while the server's copy is in some other
    formatting, which stops being true from the first upload on. A note
    that never went away would be read as boilerplate and stop being read
    at all.
    """
    if report.reformats:
        print(
            "\nNote: the filter set on the server is not in mailctl's "
            "formatting, so uploading re-indents the whole file. The diff "
            "below shows only the filter change; no filter body is altered."
        )

    print("\n--- diff ---")
    # A rule built from a message carries that message's text, and a stored
    # filter set can hold any bytes: both are untrusted by the time they
    # print.
    print(safe_text(report.text) if report.text.strip() else "(no change)")
    print("--- end diff ---")


# ----------------------------------------------------------------------------
def warn_missing_extensions(missing: list[str]) -> None:
    """Warn about extensions the rule needs but the server does not list."""
    if missing:
        warn(
            f"the server does not advertise the extension(s) this filter "
            f"needs: {', '.join(missing)}. The server checks the filter set "
            f"before storing it, and may reject it."
        )


# ----------------------------------------------------------------------------
def print_placement(analysis) -> None:
    """Warn when a rule about to be added would be dead, or would starve.

    The engine judges the rule at the position it will actually occupy,
    so inserting ahead of rules that already work -- the case that starves
    them -- is reported rather than missed.
    """
    print_findings(
        analysis.dead_on_arrival, "\nBefore this filter is reached:"
    )
    print_findings(analysis.starves, "\nThis filter would come before:")


# ############################################################################
# The existing-mail pass
# ############################################################################


# ----------------------------------------------------------------------------
def apply_to_existing(
    sessions, config, criteria: Criteria, args, spec: ActionSpec, folder
) -> int:
    """Plan the existing-mail pass, show it, and run it if allowed.

    Planning is read-only, so the plan is always built first and shown
    whatever the flags say. ``--dry-run`` is simply the path that stops
    after showing it -- the decision to execute lives here, in the
    front-end, and never inside the engine.
    """
    source = utilities.mail.source_folder(sessions, config.source_folder)

    if args.json:
        return emit_mail_plan(
            sessions, config, criteria, args, spec, folder, source
        )

    if utilities.mail.mail_pass_is_noop(spec, source, folder.folder):
        print(
            f"\nSkipping the existing-mail pass: the filter leaves matching "
            f"mail in {source!r} as it is, so there is nothing to do."
        )

        return 0

    print(f"\nSearching {source!r} for existing matches...")

    plan = utilities.mail.plan_mail(
        sessions, criteria, spec, source, folder.folder
    )

    if plan.is_empty:
        print("No existing messages match.")

        if not args.dry_run and utilities.folders.folder_pending(
            sessions, folder
        ):
            print(
                f"Folder {folder.folder!r} was not created: there is "
                f"nothing to move into it."
            )

        return 0

    print(f"{plan.count} message(s) match:")
    print_preview(plan.messages)
    describe_copy_check(plan)

    if not plan.changes:
        print(
            f"Nothing to do: {plan.destination!r} already holds every match."
        )

        return 0

    if args.dry_run:
        describe_plan(plan, prefix="[dry-run] would ")

        if plan.count > args.max_messages:
            print(
                f"[dry-run] note: {plan.count} matches exceed "
                f"--max-messages {args.max_messages}; a real run would stop "
                f"and ask."
            )

        return 0

    utilities.mail.check_message_cap(plan, args.max_messages)

    if not confirm(action_prompt(plan, args.move_threshold), args.yes):
        print("Aborted; no messages were touched.")

        return 0

    result = utilities.mail.execute_mail(
        sessions, plan, args.max_messages, folder, render_event
    )

    report_result(result, plan)

    return result.moved or result.deleted or result.flagged or result.copied


# ----------------------------------------------------------------------------
def apply_to_folders(
    sessions, config, criteria: Criteria, args, spec: ActionSpec, folder
) -> int:
    """The existing-mail pass over several folders, or all of them: planned
    in each, shown per folder with the total, and run folder by folder if
    allowed. The ceiling holds over the total."""
    destination = folder.folder

    if args.all_folders:
        sources, left_out = utilities.mail.every_folder(
            sessions, config, destination
        )

    else:
        sources = utilities.mail.source_folders(sessions, args.folders)
        left_out = []

    noop = utilities.mail.mail_pass_does_nothing(spec, destination)

    if noop and not args.json:
        print(
            "\nSkipping the existing-mail pass: the filter leaves matching "
            "mail where it is, so there is nothing to do."
        )

        return 0

    if not args.json:
        print(
            f"\nSearching {len(sources)} folder(s) for existing matches: "
            f"{', '.join(map(repr, sources))}"
        )

    mail = utilities.mail.plan_mail_folders(
        sessions,
        criteria,
        spec,
        [] if noop else sources,
        destination,
        left_out,
    )

    if args.json:
        return emit_json(
            args,
            json_output.apply_folders_plan(
                criteria,
                spec,
                folder,
                args.max_messages,
                mail,
                config.folder_alias_notice,
            ),
        )

    for item in mail.left_out:
        print(f"Left out: {item.folder!r} ({LEFT_OUT_TEXT[item.reason]})")

    print(
        f"{mail.count} message(s) match in {len(mail.plans)} folder(s)"
        f"{':' if mail.count else '.'}"
    )

    for each in mail.plans:
        if each.count:
            print(f"\n{each.source!r}: {each.count} message(s)")
            print_preview(each.messages)
            describe_copy_check(each)

    if mail.is_empty:
        if not args.dry_run and utilities.folders.folder_pending(
            sessions, folder
        ):
            print(
                f"Folder {destination!r} was not created: there is nothing "
                f"to move into it."
            )

        return 0

    if not mail.changes:
        print(f"Nothing to do: {destination!r} already holds every match.")

        return 0

    if args.dry_run:
        for each in mail.plans:
            describe_plan(each, prefix=f"[dry-run] {each.source!r}: would ")

        if mail.count > args.max_messages:
            print(
                f"[dry-run] note: {mail.count} matches exceed "
                f"--max-messages {args.max_messages}; a real run would stop "
                f"and ask."
            )

        return 0

    utilities.mail.check_message_cap(mail, args.max_messages)

    if not confirm(folders_prompt(mail, args.move_threshold), args.yes):
        print("Aborted; no messages were touched.")

        return 0

    result = utilities.mail.execute_mail_folders(
        sessions, mail, args.max_messages, folder, render_event
    )

    for (_source, done), each in zip(result.results, mail.plans, strict=True):
        report_result(done, each)

    return result.total("moved") or result.total("flagged")


# What a pass over several folders leaves out, by the reason it gives.
LEFT_OUT_TEXT = {
    utilities.mail.DESTINATION: "the destination",
    "trash": "deleted mail",
    "junk": "junk mail",
    "drafts": "drafts",
}


# ----------------------------------------------------------------------------
def folders_prompt(mail, move_threshold: int) -> str:
    """:func:`action_prompt` for a pass over several folders: the total,
    and how many folders it comes from."""
    first = next(each for each in mail.plans if each.changes)
    where = f"{len(mail.plans)} folder(s)"

    if first.discard:
        return (
            f"PERMANENTLY DELETE {mail.count} message(s) from {where}? This "
            f"cannot be undone"
        )

    if first.copies:
        copies = sum(len(each.copy_uids) for each in mail.plans)

        return (
            f"Copy {copies} message(s) from {where} to "
            f"{first.destination!r}, leaving them where they are?"
        )

    if not first.moves:
        return f"Flag {mail.count} message(s) in {where}?"

    if mail.count > move_threshold:
        return (
            f"Move {mail.count} message(s) -- more than --move-threshold "
            f"{move_threshold} -- from {where} to {first.destination!r}? "
            f"(reversible: they can be moved back)"
        )

    return (
        f"Move {mail.count} message(s) from {where} to {first.destination!r}?"
    )


# ----------------------------------------------------------------------------
def emit_mail_plan(
    sessions, config, criteria, args, spec, folder, source
) -> int:
    """``apply --dry-run --json``: the existing-mail plan as a document.

    A pass the actions make pointless plans nothing, and says so as
    ``changes`` false with no messages, rather than searching.
    """
    noop = utilities.mail.mail_pass_is_noop(spec, source, folder.folder)
    mail = (
        None
        if noop
        else utilities.mail.plan_mail(
            sessions, criteria, spec, source, folder.folder
        )
    )

    return emit_json(
        args,
        json_output.apply_plan(
            criteria,
            spec,
            folder,
            args.max_messages,
            mail,
            config.folder_alias_notice,
        ),
    )


# ----------------------------------------------------------------------------
def describe_plan(plan, prefix: str = "") -> None:
    """Print what a plan does, in the caller's tense."""
    if plan.flags:
        print(f"{prefix}flag {plan.count} message(s): {', '.join(plan.flags)}")

    if plan.discard:
        print(
            f"{prefix}PERMANENTLY DELETE {plan.count} message(s) from "
            f"{plan.source!r}"
        )

    elif plan.moves:
        print(f"{prefix}move {plan.count} message(s) to {plan.destination!r}")

    elif plan.copies and plan.copy_uids:
        print(
            f"{prefix}copy {len(plan.copy_uids)} message(s) to "
            f"{plan.destination!r}, leaving them in {plan.source!r}"
        )


# ----------------------------------------------------------------------------
def describe_copy_check(plan) -> None:
    """Say which matches a copy leaves out, and which it could not check."""
    if plan.held:
        print(
            f"{len(plan.held)} message(s) already in {plan.destination!r} "
            f"(same Message-ID) will not be copied again."
        )

    if plan.unidentified:
        print(
            f"{len(plan.unidentified)} message(s) with no Message-ID cannot "
            f"be looked for in {plan.destination!r}, so they will be copied."
        )


# ----------------------------------------------------------------------------
def report_result(result, plan) -> None:
    """Print what actually happened."""
    if result.flagged:
        print(
            f"Flagged {result.flagged} message(s) with {', '.join(plan.flags)}"
        )

    if result.deleted:
        print(f"Deleted {result.deleted} message(s) from {plan.source!r}")

    if result.moved:
        print(
            f"Moved {result.moved} message(s) from {plan.source!r} to "
            f"{plan.destination!r}"
        )

    if result.copied:
        print(
            f"Copied {result.copied} message(s) from {plan.source!r} to "
            f"{plan.destination!r}; the originals stay in {plan.source!r}"
        )


# ----------------------------------------------------------------------------
def action_prompt(plan, move_threshold: int) -> str:
    """Word the confirmation according to how reversible the action is.

    A MOVE is recoverable: the mail still exists, in another folder, and can
    be moved back. An EXPUNGE is not -- once the server drops it there is
    nothing to undo -- so deletion says so in as many words, and a large
    move says how large.
    """
    if plan.discard:
        return (
            f"PERMANENTLY DELETE {plan.count} message(s) from "
            f"{plan.source!r}? This cannot be undone"
        )

    if plan.copies and plan.copy_uids:
        return (
            f"Copy {len(plan.copy_uids)} message(s) from {plan.source!r} to "
            f"{plan.destination!r}, leaving them in {plan.source!r}?"
        )

    if not plan.moves:
        return f"Flag {plan.count} message(s) in {plan.source!r}?"

    if plan.count > move_threshold:
        return (
            f"Move {plan.count} message(s) -- more than --move-threshold "
            f"{move_threshold} -- from {plan.source!r} to "
            f"{plan.destination!r}? (reversible: they can be moved back)"
        )

    return (
        f"Move {plan.count} message(s) from {plan.source!r} to "
        f"{plan.destination!r}?"
    )


# ############################################################################
# Subcommands
# ############################################################################


# ----------------------------------------------------------------------------
def cmd_list(args) -> int:
    """List the account's filter sets."""
    config = configure(args)

    with connect(config, args) as sessions:
        active, others = utilities.scripts.list_scripts(sessions)

        if args.json:
            return emit_json(args, json_output.scripts(active, others))

        if not active and not others:
            print("No filter sets on the server.")

            return 0

        if active:
            print(f"* {active}   (active)")

        for name in others:
            print(f"  {name}")

    return 0


# ----------------------------------------------------------------------------
def cmd_show(args) -> int:
    """Print a filter set's source, between two lines saying what it is."""
    config = configure(args)

    with connect(config, args) as sessions:
        script = utilities.scripts.read_script(sessions, args.name)
        source = safe_text(script.source)

        print(f"--- filter set {safe_line(script.name)!r} ---")
        print(source, end="" if source.endswith("\n") else "\n")

        names = [safe_line(name) for name in script.rule_names()]

        print(
            f"--- {len(names)} filter(s): {', '.join(names) or '(none)'} ---"
        )

    return 0


# ----------------------------------------------------------------------------
def describe_rule_condition(rule) -> str:
    """Render a rule's tests as one line, in evaluation terms."""
    if not rule.tests and rule.unmodelled:
        return f"({', '.join(rule.unmodelled)} -- not modelled)"

    joiner = " OR " if rule.combinator == "anyof" else " AND "

    parts = [
        f"{test.header} {test.match_type} "
        f"{' | '.join(repr(key) for key in test.keys)}"
        for test in rule.tests
    ]

    line = joiner.join(parts) or "(no condition)"

    if rule.unmodelled:
        line += f"  [+ {', '.join(rule.unmodelled)}: not modelled]"

    return line


# ----------------------------------------------------------------------------
def describe_steps(steps) -> str:
    """What a rule does, as one line of words the same for every provider."""
    words = []

    for step in steps:
        argument = step.argument

        if step.kind == utilities.rules.FILEINTO:
            where = repr(argument) if argument else "a folder"
            creating = ", creating it if it is missing" if step.creates else ""
            words.append(f"files the message into {where}{creating}")

        elif step.kind in (utilities.rules.FLAG, utilities.rules.UNFLAG):
            verb = "adds" if step.kind == utilities.rules.FLAG else "removes"
            if not argument:
                flag = "a flag"

            elif " " in argument:
                flag = f"the flags {argument}"

            else:
                flag = f"the flag {argument}"
            words.append(f"{verb} {flag}")

        elif step.kind == utilities.rules.DISCARD:
            words.append("discards the message")

        elif step.kind == utilities.rules.KEEP:
            words.append("keeps the message in the inbox")

        elif step.kind == utilities.rules.STOP:
            words.append("stops")

        else:
            # No neutral word exists for it, so it is named as the host
            # names it: that is the rule's content, like the diff.
            words.append(f"does {argument!r}")

    return safe_line("; ".join(words)) or "(nothing)"


# ----------------------------------------------------------------------------
def print_rules(sessions, rules) -> None:
    """Print the rules in the order the server evaluates them.

    Order and ``stop`` are the two facts a diff cannot show, so both are
    given their own column rather than left to be read out of the source.
    """
    if not rules:
        print("The filter set has no filters.")

        return

    print(f"{len(rules)} filter(s), in evaluation order:\n")

    for rule in rules:
        marker = "  [disabled]" if rule.disabled else ""
        marker += "  [stop]" if rule.stops else ""

        steps = utilities.rules.describe_rule(sessions, rule)

        print(f"  {rule.index + 1}. {safe_line(rule.name)}{marker}")
        print(f"       when:  {describe_rule_condition(rule)}")
        print(f"       then:  {describe_steps(steps)}")
        print()


# ----------------------------------------------------------------------------
def print_findings(findings, heading: str) -> None:
    """Print shadow findings, keeping decided ones apart from suspected.

    The marker is the whole point: ``!`` is a fact the reader should act
    on, ``?`` is something to look at. Rendering them the same way would
    throw away the distinction the analysis works to preserve.
    """
    if not findings:
        return

    print(heading)

    for finding in findings:
        mark = "!" if finding.certainty == CERTAIN else "?"
        verb = (
            "never runs" if finding.certainty == CERTAIN else "may never run"
        )

        print(f"  {mark} {finding.narrow!r} {verb} -- {finding.reason}")

    print()


# ----------------------------------------------------------------------------
def cmd_rules(args) -> int:
    """Show the rules already in the active script, and audit their order."""
    config = configure(args)

    with connect(config, args) as sessions:
        report = utilities.rules.read_rules(sessions, args.script)

        if args.json:
            steps = utilities.rules.describe_rules(sessions, report.rules)
            documents = utilities.rules.filter_documents(sessions, report)
            sources = utilities.rules.filter_sources(sessions, report)

            return emit_json(
                args,
                json_output.rules_report(report, steps, documents, sources),
            )

        print(f"Filter set {report.script!r}:\n")
        print_rules(sessions, report.rules)

        if report.findings:
            print_findings(
                report.findings, "Filters that cannot fire where they are:"
            )

        elif report.rules:
            print("No filter is shadowed by an earlier one.")

    # Reading is the whole command, so a finding is information rather than
    # a failure. Exiting non-zero here would make the audit unusable in any
    # pipeline that treats a non-zero exit as an error.
    return 0


# ----------------------------------------------------------------------------
def cmd_backup(args) -> int:
    """Save the active script to a file, exactly as the server has it."""
    config = configure(args)

    with connect(config, args) as sessions:
        plan = utilities.backup.plan_backup(sessions, config, args.output)

        if args.dry_run:
            count = rule_count_phrase(sessions, plan.source)
            print(f"[dry-run] would write {count} to {plan.target}")

            return 0

        # Written before the script is parsed: counting its rules is a
        # nicety, and a script too broken to parse is exactly the one worth
        # having a copy of.
        target = utilities.backup.execute_backup(plan)

    print(f"wrote {rule_count_phrase(sessions, plan.source)} to {target}")

    return 0


# ----------------------------------------------------------------------------
def cmd_backups(args) -> int:
    """List the backups in the backup directory, newest first."""
    config = configure(args)
    entries = utilities.backup.list_backups(config)

    if args.json:
        return emit_json(args, json_output.backups(entries))

    if not entries:
        print(f"No backups in {config.backup_dir}.")

        return 0

    print(f"Backups in {config.backup_dir}, newest first:")

    for entry in entries:
        filters = (
            "unreadable"
            if entry.filters is None
            else f"{entry.filters} filter{'s' * (entry.filters != 1)}"
        )
        taken = entry.taken.strftime("%Y-%m-%d %H:%M:%S UTC")

        print(
            f"  {taken}  {safe_line(entry.filterset)}  {filters}  "
            f"{safe_line(str(entry.path))}"
        )

    return 0


# ----------------------------------------------------------------------------
def cmd_restore(args) -> int:
    """Replace a script with a backup file, after showing it."""
    config = configure(args)
    backup = utilities.backup.read_backup_file(
        args.file, config, args.allow_empty
    )

    with connect(config, args) as sessions:
        plan = utilities.backup.plan_restore(
            sessions, backup, args.script, args.activate
        )

        if args.json:
            count = utilities.backup.count_rules

            return emit_json(
                args,
                json_output.restore_plan(
                    plan,
                    count(sessions, plan.before),
                    count(sessions, plan.after),
                ),
            )

        after = rule_count_phrase(sessions, plan.after)
        before = rule_count_phrase(sessions, plan.before)

        print(
            f"Restore {plan.source} ({after}) over filter set {plan.script!r} "
            f"({before}):"
        )

        if not plan.changes:
            print(
                "\nThe file is identical to the filter set on the server; "
                "nothing to restore."
            )

            return 0

        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        if not confirm(
            f"Replace filter set {plan.script!r} with "
            f"{str(plan.source)!r}? The current one is backed up first",
            args.yes,
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.backup.execute_restore(sessions, config, plan, render_event)

    return 0


# What a deactivate leaves, said in its plan, its prompt, and once done.
NO_FILTER_RUNS = (
    "no filter will run on new mail until a filter set is activated"
)
NOTHING_RUNS_NOW = (
    "No filter set is active now; no filter runs on new mail until one is "
    "activated"
)


# ----------------------------------------------------------------------------
def cmd_activate(args) -> int:
    """Make a stored filter set the one the server runs, after showing it."""
    config = configure(args)

    with connect(config, args) as sessions:
        plan = utilities.scripts.plan_activate(sessions, args.name)

        if args.json:
            return emit_json(args, json_output.activation_plan(plan))

        if not plan.changes:
            print(
                f"Filter set {plan.script!r} is already the active one; "
                f"nothing to change."
            )

            return 0

        if plan.active is None:
            print(
                f"The account has no active filter set; {plan.script!r} "
                f"will become the active filter set."
            )

        else:
            print(
                f"Filter set {plan.script!r} will become the active one, in "
                f"place of {plan.active!r}, which is kept as it is but no "
                f"longer runs."
            )

        if args.dry_run:
            print("\n[dry-run] the active filter set was NOT changed.")

            return 0

        backed_up = (
            ""
            if plan.active is None
            else " The current one is backed up first"
        )

        if not confirm(
            f"Make filter set {plan.script!r} the active one?{backed_up}",
            args.yes,
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.scripts.execute_activation(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def cmd_deactivate(args) -> int:
    """Leave the account with no active filter set, after saying what that
    means."""
    config = configure(args)

    with connect(config, args) as sessions:
        plan = utilities.scripts.plan_deactivate(sessions)

        if args.json:
            return emit_json(args, json_output.activation_plan(plan))

        if not plan.changes:
            print("The account has no active filter set; nothing to change.")

            return 0

        print(
            f"Filter set {plan.active!r} will stop being the active one. It "
            f"is kept as it is, but the account will have no active filter "
            f"set: {NO_FILTER_RUNS}."
        )

        if args.dry_run:
            print("\n[dry-run] the active filter set was NOT changed.")

            return 0

        if not confirm(
            f"Deactivate filter set {plan.active!r}, so that "
            f"{NO_FILTER_RUNS}? It is backed up first",
            args.yes,
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.scripts.execute_activation(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def warn_about_config_dir(pending) -> None:
    """Say, loudly, that the config and backups were left behind."""
    if pending is None:
        return

    lines = (
        "*" * 72,
        "mailctl's config directory moved when the tool was renamed.",
        f"  old: {pending.old}  (still there, and NOT read)",
        f"  new: {pending.new}  (does not exist yet)",
        "Your config.toml and filter set backups are still in the old one.",
        "Run 'mailctl config migrate' to move them; --dry-run shows what",
        "would move.",
        "*" * 72,
    )

    for line in lines:
        warn(line)


# ----------------------------------------------------------------------------
def render_migration_event(event) -> None:
    """Print one step of a config migration as the engine reports it."""
    if isinstance(event, utilities.migration.FileMoved):
        print(f"Moved {event.source} -> {event.destination}")

    elif (
        isinstance(event, utilities.migration.ReferenceRewritten)
        and event.rewritten
    ):
        print(
            f"Pointed {event.reference.key} in config.toml at "
            f"{event.reference.replacement}"
        )

    elif isinstance(event, utilities.migration.ReferenceRewritten):
        warn(
            f"config.toml's {event.reference.key} still points inside the "
            f"old directory and could not be changed as written; set it to "
            f"{event.reference.replacement}"
        )

    elif isinstance(event, utilities.migration.OldDirRemoved):
        print(f"Removed the now-empty {event.path}")


# ----------------------------------------------------------------------------
def cmd_version(args) -> int:
    """Show which mailctl this is, and what it is built on."""
    record = utilities.about.describe()

    if args.json:
        return emit_json(args, json_output.about(record))

    print(json_output.version_line(record))
    print(f"Python {record.python}")

    for library in record.libraries:
        print(f"{library.name} {library.version}")

    return 0


# ----------------------------------------------------------------------------
def cmd_migrate_config(args) -> int:
    """Move the old-name config directory's contents to the new one."""
    plan = utilities.migration.plan_config_migration()

    if plan is None:
        print("Nothing to migrate: there is no old config directory.")

        return 0

    print(f"Move the contents of {plan.old}\n  into {plan.new}:")

    for entry in plan.entries:
        suffix = "/" if entry.directory else ""
        print(f"  {entry.mode:04o}  {entry.relative}{suffix}")

    if not plan.entries:
        print("  (nothing inside it; the empty directory is removed)")

    for reference in plan.references:
        print(
            f"config.toml's {reference.key} points inside the old "
            f"directory and becomes {reference.replacement}"
        )

    for path in plan.conflicts:
        warn(f"already exists, and would be overwritten: {path}")

    utilities.migration.check_conflicts(plan)

    if args.dry_run:
        print("\n[dry-run] nothing was moved.")

        return 0

    count = len(plan.files)

    if not confirm(f"Move {count} file(s) into {plan.new}?", args.yes):
        print("Aborted; nothing was moved.")

        return 0

    utilities.migration.execute_config_migration(plan, render_migration_event)

    return 0


# ----------------------------------------------------------------------------
def rule_count_phrase(provider, source: str) -> str:
    """Describe how many rules a filter set holds, for the summary line."""
    count = utilities.backup.count_rules(provider, source)

    if count is None:
        return "a filter set mailctl could not parse"

    return f"{count} filter(s)"


# ----------------------------------------------------------------------------
def cmd_folders(args) -> int:
    """List the folders and the detected hierarchy delimiter."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        counts = None

        if args.counts:
            counts = utilities.folders.list_folder_counts(sessions)
            listing = counts.listing

        else:
            listing = utilities.folders.list_folders(sessions)

        if args.json:
            return emit_json(
                args,
                json_output.folder_listing(
                    listing,
                    utilities.mail.folder_roles(sessions, config, listing),
                    counts.statuses if counts else None,
                ),
            )

        shown = sessions.capabilities.folder_visibility

        print(f"Hierarchy delimiter: {listing.delimiter!r}")

        if shown:
            print(
                f"{len(listing.folders)} folder(s), "
                f"{len(listing.folders) - len(listing.unsubscribed)} "
                f"subscribed (webmail shows only subscribed folders):"
            )

        else:
            print(f"{len(listing.folders)} folder(s):")

        if counts is not None:
            show_folder_counts(counts, shown)

            return 0

        width = max((len(name) for name in listing.folders), default=0)

        for folder in listing.folders:
            marks = folder_marks(listing, folder, shown)

            print(f"  {folder:<{width}}{marks}" if marks else f"  {folder}")

    return 0


# ----------------------------------------------------------------------------
def folder_marks(listing, folder: str, shown: bool) -> str:
    """What the folder list says after a folder's name; "" for nothing.

    An unsubscribed folder is marked only where ``shown``, the host showing
    folders by subscription.
    """
    marks = ""

    if shown and not listing.is_subscribed(folder):
        marks += "  (not subscribed)"

    if listing.parent_only(folder):
        marks += "  (only a parent of other folders)"

    return marks


# ----------------------------------------------------------------------------
def show_folder_counts(
    counts: utilities.folders.FolderCounts, shown: bool
) -> None:
    """The folder list as a table of counts; "-" where the host gave none.

    The size column appears only when the host reports sizes; ``shown`` is
    as :func:`folder_marks` takes it.
    """
    listing = counts.listing
    columns = [("Messages", "messages"), ("Unread", "unseen")]

    if counts.sizes:
        columns.append(("Size", "size"))

    rows = [
        [count_cell(getattr(status, field), field) for _, field in columns]
        for status in counts.statuses
    ]
    widths = [
        max([len(title), *(len(row[index]) for row in rows)])
        for index, (title, _) in enumerate(columns)
    ]
    name_width = max([len("Folder"), *map(len, listing.folders)])

    def line(name: str, cells: list[str]) -> str:
        figures = "  ".join(
            f"{cell:>{width}}"
            for cell, width in zip(cells, widths, strict=True)
        )

        return f"  {name:<{name_width}}  {figures}"

    print(line("Folder", [title for title, _ in columns]))

    for folder, row in zip(listing.folders, rows, strict=True):
        print(f"{line(folder, row)}{folder_marks(listing, folder, shown)}")


# ----------------------------------------------------------------------------
def count_cell(value: int | None, field: str) -> str:
    """One count as its table cell."""
    if value is None:
        return "-"

    if field == "size":
        return human_size(value)

    return str(value)


# ----------------------------------------------------------------------------
def cmd_subscribe(args) -> int:
    """Subscribe to, or unsubscribe from, an existing folder."""
    config = configure(args)
    subscribe = args.command == "folder subscribe"

    with connect(config, args, rules=False, mail=True) as sessions:
        try:
            plan = utilities.folders.plan_subscription(
                sessions, args.folder, subscribe
            )

        except MailctlError as exc:
            if exc.code != "folder_parent_only":
                raise

            # Creating the folder subscribes to it, so there is nothing to
            # run again, as ERROR_TEXT says for the other refusals.
            create = command_for("folder create", (str(exc.fields["folder"]),))

            raise Refusal(
                f"{exc} '{create}' makes it a folder that can hold mail, "
                f"keeps the folders under it, and subscribes to it.",
                code=exc.code,
                fields=exc.fields,
            ) from exc

        if args.json:
            return emit_json(
                args, json_output.subscription_plan(args.command, plan)
            )

        if plan.requested != plan.folder:
            print(
                f"Folder {plan.requested!r} resolves to {plan.folder!r} "
                f"(delimiter {plan.delimiter!r})"
            )

        if not plan.changes:
            state = "subscribed" if subscribe else "not subscribed"
            print(f"{plan.folder!r} is already {state}; nothing to change.")

            return 0

        verb = "subscribe to" if subscribe else "unsubscribe from"

        if args.dry_run:
            print(f"[dry-run] would {verb} {plan.folder!r}")

            return 0

        utilities.folders.execute_subscription(sessions, plan)

    if subscribe:
        print(f"Subscribed to {plan.folder!r}; webmail will show it.")

    else:
        print(
            f"Unsubscribed from {plan.folder!r}. It still exists, keeps its "
            f"mail, and still receives anything filed there, but webmail "
            f"will not show it."
        )

    return 0


# ----------------------------------------------------------------------------
def cmd_create_folder(args) -> int:
    """Create a folder on its own, subscribed unless declined."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        plan = utilities.folders.plan_folder_creation(
            sessions, args.folder, args.subscribe
        )
        target = plan.target

        if args.json:
            return emit_json(
                args,
                json_output.folder_creation_plan(
                    plan, config.folder_alias_notice
                ),
            )

        if target.requested != target.folder:
            print(
                f"Folder {target.requested!r} resolves to {target.folder!r} "
                f"(delimiter {target.delimiter!r})"
            )

        if plan.exists:
            report_existing_folder(plan)

            return 0

        warn_about_case_variants(target)
        warn_about_mail_folder(target.folder, target.mail_folder)
        warn_about_folder_alias(config, target.folder, plan.alias)

        if plan.missing_parents:
            count = len(plan.missing_parents)
            parents = ", ".join(repr(name) for name in plan.missing_parents)
            print(
                f"Parent folder{'s' if count > 1 else ''} {parents} "
                f"{'do' if count > 1 else 'does'} not exist either; the "
                f"server is expected to create "
                f"{'them' if count > 1 else 'it'} along with "
                f"{target.folder!r}"
                + (
                    f", and only {target.folder!r} is subscribed."
                    if target.subscribe
                    else "."
                )
            )

        if target.parent_only:
            print(
                f"{target.folder!r} exists only as a parent of other folders, "
                f"so no mail can go there; creating it makes it able to hold "
                f"mail, and keeps the folders under it."
            )

        then = subscription_words(
            target, " and subscribe to it", ", not subscribed (--no-subscribe)"
        )
        lead = "[dry-run] would create" if args.dry_run else "Will create"
        print(f"{lead} folder {target.folder!r}{then}")

        if args.dry_run:
            return 0

        if not confirm(f"Create folder {target.folder!r}?", args.yes):
            print("Aborted; nothing was created.")

            return 0

        result = utilities.folders.execute_folder_creation(sessions, plan)

    if result is not None:
        report_folder_creation(result)

    return 0


# ----------------------------------------------------------------------------
def warn_about_folder_alias(config, folder: str, alias) -> None:
    """Say that a folder is being given a name the host documents for one
    of its special folders, unless ``folder_alias_notice`` is false."""
    if alias is None or not config.folder_alias_notice:
        return

    warn(
        f"{alias.name!r} is a name the mail server's documentation gives its "
        f"{alias.role} folder, so the server may treat {folder!r} as one. "
        f"See {alias.reference}. Set folder_alias_notice to false to stop "
        f"this warning."
    )


# ----------------------------------------------------------------------------
def report_existing_folder(plan: utilities.folders.FolderCreationPlan) -> None:
    """Say that a folder asked for already exists, and how it is shown.

    Nothing is created or subscribed: an existing folder's subscription is
    a setting of its own, changed with 'subscribe' / 'unsubscribe', so it
    is pointed at rather than changed as a side effect of asking to create.
    """
    folder = plan.target.folder

    if not plan.target.by_subscription:
        print(f"{folder!r} already exists; nothing to change.")

        return

    if plan.subscribed_now:
        print(
            f"{folder!r} already exists and is subscribed; nothing to change."
        )

        if not plan.target.subscribe:
            print(
                f"  --no-subscribe only shapes a folder this command "
                f"creates; 'mailctl folder unsubscribe {folder}' hides it."
            )

        return

    if not plan.target.subscribe:
        print(
            f"{folder!r} already exists and is not subscribed; nothing to "
            f"change."
        )

        return

    print(
        f"{folder!r} already exists but is not subscribed, so webmail does "
        f"not show it; nothing was changed. 'mailctl folder subscribe "
        f"{folder}' shows it."
    )


# ----------------------------------------------------------------------------
def cmd_rename_folder(args) -> int:
    """Rename a folder, carry its subscription, and repoint its rules."""
    config = configure(args)

    with connect(config, args, rules=True, mail=True) as sessions:
        plan = utilities.folder_rename.plan_folder_rename(
            sessions, args.old, args.new
        )

        if args.json:
            return emit_json(
                args,
                json_output.folder_rename_plan(
                    plan, config.folder_alias_notice
                ),
            )

        warn_about_folder_alias(config, plan.new, plan.alias)
        warn_about_mail_folder(plan.old, plan.mail_folder)
        print_folder_rename(plan)

        if args.dry_run:
            print(
                "\n[dry-run] nothing was renamed, and the filter set was NOT "
                "uploaded."
            )

            return 0

        count = len(plan.retargets)
        rules = (
            f" and repoint {count} filing action{'s' if count != 1 else ''}"
            if count
            else ""
        )

        if not confirm(
            f"Rename folder {plan.old!r} to {plan.new!r}{rules}?", args.yes
        ):
            print("Aborted; nothing was changed.")

            return 0

        result = utilities.folder_rename.execute_folder_rename(
            sessions, config, plan, render_event
        )

    return report_folder_rename(result)


# ----------------------------------------------------------------------------
def print_folder_rename(plan) -> None:
    """Show what a rename would move, subscribe, and rewrite."""
    for requested, folder in (
        (plan.requested_old, plan.old),
        (plan.requested_new, plan.new),
    ):
        if requested != folder:
            print(
                f"Folder {requested!r} resolves to {folder!r} "
                f"(delimiter {plan.delimiter!r})"
            )

    count = plan.messages
    print(
        f"Rename folder {plan.old!r} to {plan.new!r} ({count} "
        f"message{'s' if count != 1 else ''})"
    )

    if plan.children:
        count = len(plan.children)
        print(
            f"  The {count} folder{'s' if count != 1 else ''} under it "
            f"move{'' if count != 1 else 's'} with it:"
        )

        for move in plan.children:
            print(f"    {move.old!r} -> {move.new!r}")

    carried = plan.moves if plan.by_subscription else ()
    shown = [move.new for move in carried if move.subscribed]
    hidden = [move.new for move in carried if not move.subscribed]

    if shown:
        print(
            f"  Subscribed after the rename, as before: "
            f"{', '.join(repr(name) for name in shown)}"
        )

    if hidden:
        print(
            f"  Left unsubscribed, as before: "
            f"{', '.join(repr(name) for name in hidden)}"
        )

    if plan.missing_parents:
        count = len(plan.missing_parents)
        parents = ", ".join(repr(name) for name in plan.missing_parents)
        print(
            f"  Parent folder{'s' if count > 1 else ''} {parents} "
            f"{'do' if count > 1 else 'does'} not exist; the "
            f"server is expected to create "
            f"{'them' if count > 1 else 'it'}."
        )

    if not plan.retargets:
        print(
            f"\nNo filter in {plan.script!r} files into {plan.old!r} or a "
            f"folder under it; the filter set is left alone."
        )

        return

    print(f"\nFilters in {plan.script!r} that file into it:")

    for item in plan.retargets:
        print(f"  {item.rule}: {item.old!r} -> {item.new!r}")

    print_script_diff(plan.diff)
    print_activation(plan)


# ----------------------------------------------------------------------------
def report_folder_rename(result) -> int:
    """Say what a rename changed, then what reading the account back found.

    A check that failed is a non-zero exit: a rename that lands the folder
    and not its subscription looks like success to every other test.
    """
    for error in result.subscription_errors:
        warn(error)

    done = "Checked" if result.read_back else "Not checked"

    print(f"\n{done} after the rename:")

    for check in result.checks:
        mark = "ok  " if check.ok else "FAIL"
        detail = f" -- {check.detail}" if check.detail else ""

        if check.operation:
            fix = command_for(check.operation, check.arguments)
            detail = f"{detail}; '{fix}' fixes it"

        print(f"  {mark}  {check.label}{detail}")

    if not result.read_back:
        print(
            f"\nFirst make sure that '{command_for('server test')}' can log "
            f"in. Then run each command above; until then, each "
            f"one fails and may send the refused password again."
        )

    if result.ok:
        return 0

    print(
        "mailctl: the rename did not fully land; the checks marked FAIL "
        "above say what is wrong",
        file=sys.stderr,
    )

    return 1


# ----------------------------------------------------------------------------
def cmd_test(args) -> int:
    """Connect to both services and report what they support."""
    config = configure(args)

    print_settings(config)

    words = utilities.reports.wording(config)

    # The sections print in the order a reader checking their account
    # wants them -- mail first, the Sieve detail last -- and each half is
    # probed as its section prints, so a failure stops at its own section.
    unrecognised_mail = print_mail_section(config, args, words)

    print_baseline_summary(config, args)

    with connect(config, args) as sessions:
        rules = utilities.reports.probe_rules(sessions)
        extensions = utilities.reports.report_extensions(
            sessions, rules, config
        )

        print(f"\n{words.rules_service}: connected")

        # Every row is read from the server's own capability listing, not
        # assumed; a host's policies are not capabilities, so they come
        # from the provider's notes at the end instead.
        if extensions:
            print(
                f"  {words.extensions} (* = mailctl's own filters can need "
                "it):"
            )
            print_extension_table(extensions)

            cleared = config.sources.get("disabled_extensions")

            # A set-but-empty list overrode a lower rung (#85); with no
            # row disabled, this line is the only place its source shows.
            if (
                not config.disabled_extensions
                and cleared
                and (cleared.kind != DEFAULT)
            ):
                print(f"  (none disabled: {cleared.describe()})")

        print(f"\n  active script: {rules.active or '(none)'}")
        print(f"  other scripts: {', '.join(rules.others) or '(none)'}")
        print(
            wrapped(
                "(mailctl always edits the ACTIVE script under its own "
                "name; it never guesses one.)",
                "  ",
                "   ",
            )
        )
        unrecognised = utilities.server_report.unrecognised_servers(sessions)

    unrecognised += unrecognised_mail

    if unrecognised:
        services = " or the ".join(
            service_word(words, half) for half in unrecognised
        )
        print()
        print(
            wrapped(
                f"mailctl does not recognise the {services} server -- "
                f"'mailctl server probe --report' prints a redacted issue "
                f"body",
                "Servers:   ",
                " " * 11,
            )
        )

    if words.notes:
        print("\nNote:")

        for index, note in enumerate(words.notes):
            if index:
                print()

            print(wrapped(note, "  - ", "    "))

    return 0


# ----------------------------------------------------------------------------
def cmd_config_test(args) -> int:
    """``server test``'s settings and mail sections, and one line on
    whether the rule half connected: enough to tell a setup works."""
    config = configure(args)

    print_settings(config)

    words = utilities.reports.wording(config)

    print_mail_section(config, args, words)

    # Without this line a rule half that cannot connect would read as a
    # pass, since nothing above touches it.
    try:
        with connect(config, args) as sessions:
            utilities.reports.probe_rules(sessions)

    except MailctlError:
        print(f"\n{words.rules_service}: failed -- see the error below")

        raise

    print(f"\n{words.rules_service}: connected")

    return 0


# ----------------------------------------------------------------------------
def print_settings(config) -> None:
    """The settings block both tests open with, each with where it came
    from; then the password's failure, if reading it failed."""
    state, failure = utilities.reports.resolve_password(config)

    print(f"Sources:   {', '.join(s.describe() for s in config.consulted)}")
    print(f"Provider:  {config.provider}  ({origin_of(config, 'provider')})")

    # The host setting is the provider's own, so a provider that does not
    # read it gets no row for it.
    if "host" in engine.capabilities_for(config).settings:
        print(f"Host:      {config.host}  ({origin_of(config, 'host')})")

    print(f"User:      {config.user}  ({origin_of(config, 'user')})")
    print(
        f"Password:  {state}{password_origin_suffix(config)}"
        f"{'  -- see the error below' if failure else ''}"
    )

    for fact in utilities.reports.connection_facts(config):
        origin = origin_of(config, **dict(fact.settings))
        print(f"{fact.label + ':':<10} {fact.text}  ({origin})")

    print(
        f"Folder:    {config.source_folder}  "
        f"({origin_of(config, 'source_folder')})  "
        f"-- the folder read when no --folder is given"
    )

    if failure is not None:
        raise failure


# ----------------------------------------------------------------------------
def print_mail_section(config, args, words) -> list[str]:
    """Probe the mail half and print what it reports; return which of its
    servers mailctl does not recognise."""
    with connect(config, args, rules=False, mail=True) as sessions:
        mail = utilities.reports.probe_mail(sessions)

        shown = sessions.capabilities.folder_visibility

        print(f"\n{words.mail_service}: connected")
        print(f"  delimiter: {mail.delimiter!r}")

        if shown:
            print(
                f"  folders:   {mail.folder_count} "
                f"({mail.folder_count - len(mail.unsubscribed)} subscribed)"
            )

        else:
            print(f"  folders:   {mail.folder_count}")

        if shown and mail.unsubscribed:
            print(
                f"  not subscribed (exist, but webmail will not show them): "
                f"{', '.join(mail.unsubscribed)}"
            )

        print_facts(mail.facts)

        return utilities.server_report.unrecognised_servers(sessions)


# ----------------------------------------------------------------------------
def print_baseline_summary(config, args) -> None:
    """One line on drift since the saved baseline, where there is one.

    Warn-only: 'test' neither fails nor stops over drift, or over a
    baseline it cannot check; the line says which it was. A refused
    password is reported here and then raised, since going on would send it
    again.
    """
    try:
        if utilities.baseline.find_baseline(config) is None:
            return

        with connect(config, args, mail=True) as sessions:
            check = utilities.baseline.check_baseline(sessions, config)

    except MailctlError as exc:
        reason = error_text(exc).split("\n")[0]

        print(f"\nBaseline:  not checked -- {reason}")

        if password_refused(exc):
            print("The filter server's own test was not run.")

            raise

        return

    taken = check.stored.taken.strftime(utilities.reports.TIME_FORMAT)

    if not check.drift:
        print(f"\nBaseline:  no drift since {taken}")

        return

    print(
        f"\nBaseline:  {drift_counts(check.drift)} since {taken} -- "
        f"'mailctl server baseline check' lists them"
    )


# ----------------------------------------------------------------------------
def cmd_probe(args) -> int:
    """Print what the servers say about themselves; change nothing."""
    config = configure(args)
    words = utilities.reports.wording(config)

    # With --json or --report only the document goes to stdout, so it can
    # be read or saved whole; --verbose's chatter goes to stderr instead.
    document = args.json or args.report
    progress = progress_from_args(args, sys.stderr if document else None)

    if args.report:
        with engine.connect(config, mail=True, progress=progress) as sessions:
            report = utilities.server_report.build_server_report(
                sessions, config
            )

        return print_server_report(report, words)

    with engine.connect(config, mail=True, progress=progress) as sessions:
        record = utilities.reports.probe_servers(sessions, config)

    if args.json:
        args.stdout.write(utilities.reports.dump_probe(record))

        return 0

    print_probe(record, words)
    print("\n--json prints it as a versioned document.")

    unrecognised = utilities.server_report.unrecognised_halves(
        record.rules, record.mail
    )

    if unrecognised:
        services = " or the ".join(
            service_word(words, half) for half in unrecognised
        )
        print(
            f"\nmailctl does not recognise the {services} server, so it "
            f"works with the plain protocol there. --report prints a "
            f"redacted issue body to tell us about it."
        )

    return 0


# ----------------------------------------------------------------------------
def service_word(words, half: str) -> str:
    """The provider's name for one half."""
    if half == utilities.server_report.RULES:
        return words.rules_service

    return words.mail_service


# ----------------------------------------------------------------------------
def print_server_report(report, words) -> int:
    """The redacted issue body on stdout; how to file it on stderr."""
    if report is None:
        print(
            f"mailctl recognises the {words.rules_service} and "
            f"{words.mail_service} servers here; there is nothing to "
            f"report.",
            file=sys.stderr,
        )

        return 0

    body = utilities.server_report.render_server_report(report)

    # The body holds what the servers sent; safe_text keeps it from acting
    # on the terminal it is printed to.
    sys.stdout.write(safe_text(body))
    print(
        f"\nNothing was sent. Read the report above, remove anything you "
        f"would rather not share, then file it at {NEW_ISSUE_URL} titled "
        f"{safe_line(report.title)!r}; with the GitHub CLI and the body "
        f"saved to FILE:\n  gh issue create -R {ISSUES} --title "
        f"{shlex.quote(safe_line(report.title))} --body-file FILE",
        file=sys.stderr,
    )

    return 0


# ----------------------------------------------------------------------------
def print_probe(record, words, *, account_recorded: bool = True) -> None:
    """A probe, one value per line: when, where, and each half."""
    taken = record.taken.strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"Probe of {record.provider}, taken {taken}")

    for fact in record.endpoints:
        print(f"{fact.label + ':':<10} {fact.text}")

    if record.rules is not None:
        print_server(words.rules_service, record.rules)

        if record.extensions:
            print(f"  {words.extensions}: {len(record.extensions)}")

            for name in record.extensions:
                print(f"    {safe_line(name)}")

        if account_recorded:
            active = safe_line(record.active_rule_set or "")

        else:
            active = "(not recorded for this account)"

        print(f"  active script: {active}")

    if record.mail is not None:
        print_server(words.mail_service, record.mail)
        print(f"  delimiter: {safe_line(record.delimiter or '')!r}")
        print("  namespaces:")

        for space in record.namespaces:
            print(
                f"    {space.kind:<8}  prefix {safe_line(space.prefix)!r}  "
                f"delimiter {safe_line(space.delimiter or '')!r}"
            )

        if not record.namespaces:
            print("    (none reported)")


# ----------------------------------------------------------------------------
def cmd_save_baseline(args) -> int:
    """Save what the servers say now as this host's baseline file."""
    config = configure(args)

    with connect(config, args, mail=True) as sessions:
        plan = utilities.baseline.plan_save_baseline(sessions, config)
        words = sessions.wording

    taken = plan.record.taken.strftime(utilities.reports.TIME_FORMAT)

    if plan.previous is None:
        if args.dry_run:
            print(
                f"[dry-run] would save the baseline for {plan.host}, taken "
                f"{taken}, to {plan.path}; nothing was written."
            )

            return 0

        utilities.baseline.execute_save_baseline(plan)
        print(
            f"Saved the baseline for {plan.host}, taken {taken}, to "
            f"{plan.path}."
        )

        return 0

    before = saved_on(plan.previous, config.user)

    print(f"The baseline for {plan.host} ({plan.path}) was taken {before}.")

    if plan.drift:
        print("\nSince then:")
        print_drift(plan.drift, words)
        print_unknown_requires(plan.requires_known)

    else:
        print(
            "\nThe servers say what they said then; saving only moves its "
            "date."
        )

    print("\n--- baseline diff ---")
    print(safe_text("\n".join(plan.diff)))
    print("--- end diff ---")

    if args.dry_run:
        print("\n[dry-run] the baseline was NOT replaced.")

        return 0

    if not confirm(
        f"Replace the baseline for {plan.host} taken {before}?", args.yes
    ):
        print("Aborted; the baseline was left as it was.")

        return 0

    utilities.baseline.execute_save_baseline(plan)
    print(
        f"Saved the baseline for {plan.host}, taken {taken}, to {plan.path}."
    )

    return 0


# ----------------------------------------------------------------------------
def cmd_show_baseline(args) -> int:
    """Print the saved baseline for the configured host; connect to nothing."""
    config = configure(args)
    baseline = utilities.baseline.load_baseline(config)

    # Written as stored: the file is already one versioned document.
    if args.json:
        args.stdout.write(baseline.text)

        return 0

    recorded = config.user in baseline.accounts

    print(f"Baseline for {baseline.host}: {baseline.path}")
    users = ", ".join(safe_line(user) for user in baseline.accounts)

    print(f"Accounts:  {users}")

    if not recorded:
        print(f"  ({config.user} has no part in it; the server's part only)")

    print()
    print_probe(
        baseline.record_for(config.user),
        utilities.reports.wording(config),
        account_recorded=recorded,
    )
    print("\n--json prints the file as it is stored.")

    return 0


# ----------------------------------------------------------------------------
def cmd_check_baseline(args) -> int:
    """Compare what the servers say now with the saved baseline."""
    config = configure(args)
    progress = progress_from_args(args, sys.stderr if args.json else None)

    with engine.connect(config, mail=True, progress=progress) as sessions:
        check = utilities.baseline.check_baseline(sessions, config)
        words = sessions.wording

    code = drift_exit(check.drift)

    # The exit status still says whether there was drift under --json.
    if args.json:
        emit_json(args, json_output.drift_check(check))

        return code

    before = check.stored.taken.strftime(utilities.reports.TIME_FORMAT)

    print(
        f"Baseline for {check.baseline.host}, taken {before}: "
        f"{check.baseline.path}"
    )

    if not check.account_recorded:
        print(
            f"  ({config.user} has no part in it, so the active script was "
            f"not compared)"
        )

    if not check.drift:
        print("\nNo drift: the servers say what they said then.")

        return code

    print(f"\n{drift_counts(check.drift)}:")
    print_drift(check.drift, words)

    print_unknown_requires(check.requires_known)

    print(
        "\nNothing was refused: the baseline records, it does not decide. "
        "'mailctl server baseline save' replaces it, after showing what "
        "changed."
    )

    return code


# ----------------------------------------------------------------------------
def print_unknown_requires(known: bool) -> None:
    """Say so where a lost extension was counted serious unread."""
    if not known:
        print(
            "\nThe active script could not be parsed, so every extension "
            "that is gone is counted as one it requires."
        )


# ----------------------------------------------------------------------------
def drift_exit(drift) -> int:
    """The exit status a drift report ends with, for a script to test."""
    if any(item.severity == utilities.baseline.SERIOUS for item in drift):
        return DRIFT_SERIOUS_EXIT

    return DRIFT_INFO_EXIT if drift else 0


# ----------------------------------------------------------------------------
def drift_counts(drift) -> str:
    """``N serious, M informational change(s)``."""
    serious = sum(
        item.severity == utilities.baseline.SERIOUS for item in drift
    )

    return f"{serious} serious, {len(drift) - serious} informational change(s)"


# ----------------------------------------------------------------------------
def saved_on(baseline, user: str) -> str:
    """When ``user``'s part of a baseline was taken, else the server's."""
    record = baseline.record_for(user)

    return record.taken.strftime(utilities.reports.TIME_FORMAT)


# ----------------------------------------------------------------------------
def print_drift(drift, words) -> None:
    """One line per difference, serious ones marked ``!``."""
    for item in drift:
        marker = "!" if item.severity == utilities.baseline.SERIOUS else "-"

        print(f"  {marker} {describe_drift(item, words)}")


# ----------------------------------------------------------------------------
def describe_drift(item, words) -> str:
    """One difference as a sentence: what changed, and what it means."""
    kinds = utilities.baseline
    serious = item.severity == kinds.SERIOUS
    service = {
        kinds.RULES: words.rules_service,
        kinds.MAIL: words.mail_service,
    }.get(item.half, "")
    name = shown(item.name)
    before, after = shown(item.before), shown(item.after)

    if item.kind == kinds.ACTIVE_RULE_SET:
        return (
            f"the active script is now {after}, not {before} -- mailctl "
            f"edits the active script, so it may no longer be the one "
            f"your filters are in"
        )

    if item.kind == kinds.DELIMITER:
        return (
            f"the folder delimiter is now {after}, not {before} -- every "
            f"folder a filter files into is suspect"
        )

    if item.kind == kinds.EXTENSION_REMOVED:
        why = (
            "the active script requires it, so its filters may now fail"
            if serious
            else "the active script does not require it"
        )

        return f"{words.extensions}: {name} is gone -- {why}"

    if item.kind == kinds.EXTENSION_ADDED:
        return (
            f"{words.extensions}: {name} is new -- possibly something "
            f"mailctl could use"
        )

    if item.kind == kinds.NAMESPACE:
        why = " -- a new folder is placed under it" if serious else ""

        return (
            f"{service} {item.name} namespace is now {after}, not "
            f"{before}{why}"
        )

    relied = " -- mailctl behaves differently without it" if serious else ""

    if item.kind == kinds.CAPABILITY_REMOVED:
        return f"{service} capability {name} is gone{relied}"

    if item.kind == kinds.CAPABILITY_ADDED:
        uses = " -- mailctl uses it where it is offered" if serious else ""

        return f"{service} capability {name} is new{uses}"

    if item.kind == kinds.CAPABILITY_CHANGED:
        return (
            f"{service} capability {name} is now {after}, not {before}{relied}"
        )

    if item.kind == kinds.IDENTITY:
        return (
            f"{service} identity {name} is now {after}, not {before} -- the "
            f"clearest sign of a migration"
        )

    if item.kind == kinds.STAGE:
        then = "after" if item.before else "before"
        now = "after" if item.after else "before"

        return (
            f"{service} capabilities were read {then} login then and "
            f"{now} login now, so they were not compared"
        )

    if item.kind == kinds.HALF:
        then = "probed" if item.before else "not probed"
        now = "probed" if item.after else "not probed"

        return f"{service} was {then} then and is {now} now"

    return (
        f"{item.name} endpoint is now {after}, not {before} -- the "
        f"baseline may describe another server"
    )


# ----------------------------------------------------------------------------
def shown(value) -> str:
    """A drift value for a sentence: quoted, escaped, or ``(none)``."""
    if value is None:
        return "(none)"

    if isinstance(value, list):
        spaces = [
            f"prefix {safe_line(prefix)!r} delimiter "
            f"{safe_line(delimiter or '')!r}"
            for prefix, delimiter in value
        ]

        return "; ".join(spaces) or "(none)"

    return f"'{safe_line(str(value))}'"


# ----------------------------------------------------------------------------
def print_server(service: str, server) -> None:
    """One half's identity and capabilities, one value per line."""
    stage = "after" if server.after_login else "before"

    print(f"\n{service} (capabilities read {stage} login):")
    print("  identity:")

    for name, value in server.identity:
        print(f"    {safe_line(name)}: {safe_line(value)}")

    if not server.identity:
        print("    (none reported)")

    print(f"  capabilities: {len(server.capabilities)}")

    for item in server.capabilities:
        value = "" if item.value is None else f" {safe_line(item.value)}"

        print(f"    {safe_line(item.name)}{value}")


# ----------------------------------------------------------------------------
def print_facts(facts) -> None:
    """One labelled fact per line, a long one's lines under its first."""
    for fact in facts:
        label = f"{fact.label}:"
        first, *rest = fact.text.split("\n")
        indent = " " * (3 + max(len(label), 10))

        print(wrapped(first, f"  {label:<10} ", indent))

        for line in rest:
            print(wrapped(line, indent, indent))


# ----------------------------------------------------------------------------
def wrapped(text: str, first: str, rest: str) -> str:
    """``text`` filled to the terminal's width, 80 columns where there is none.

    A word is never split, so a long path or a quoted command stays whole
    and copyable even where it overruns the line.
    """
    return textwrap.fill(
        text,
        width=shutil.get_terminal_size((80, 24)).columns,
        initial_indent=first,
        subsequent_indent=rest,
        break_long_words=False,
        break_on_hyphens=False,
    )


# ----------------------------------------------------------------------------
def print_extension_table(states) -> None:
    """Name, available or not, and enabled or disabled where available."""
    width = max(len(state.name) for state in states)

    for state in states:
        marker = "*" if state.required else " "
        available = "available" if state.advertised else "unavailable"

        if state.enabled is None:
            shown = ""

        elif state.enabled:
            shown = "enabled"

        else:
            shown = f"disabled ({state.disabled_by.describe()})"

        line = f"    {marker} {state.name:<{width}}  {available:<11}  {shown}"

        print(line.rstrip())


# ----------------------------------------------------------------------------
def origin_of(config, *names: str, **labelled: str) -> str:
    """Say where one or more settings came from.

    One source for all of them is said once; differing sources are said
    per setting, under the label given (``port=`` / ``tls=``).
    """
    pairs = [(name, name) for name in names] + list(labelled.items())
    described = [
        (label, source.describe() if source else "unknown")
        for label, name in pairs
        for source in [config.sources.get(name)]
    ]

    if len({text for _label, text in described}) == 1:
        return described[0][1]

    return ", ".join(f"{label}: {text}" for label, text in described)


# ----------------------------------------------------------------------------
def password_origin_suffix(config) -> str:
    """Where the password comes from, with no part of the password.

    The variable or key is named alongside the file it was in, since
    three of them can supply a password from one env file or environment.
    """
    origin = config.password_origin()

    if origin is None:
        return ""

    if origin.kind in (ENV_FILE, ENVIRONMENT, CONFIG_FILE):
        return f"  ({origin.name}, {origin.describe()})"

    return f"  ({origin.describe()})"


# ----------------------------------------------------------------------------
def cmd_add(args) -> int:
    """Save a rule into the active filter set; mail already delivered is left
    alone -- that is ``apply``'s."""
    config = configure(args)
    reject_forbidden(config, args)
    explicit = criteria_given(args)

    if args.folder is not None and args.like is None:
        raise MailctlError("--folder needs --like UID", code=ARGUMENTS)

    if args.like is not None and args.no_imap:
        raise MailctlError(
            "--like reads the message over the mail connection, so it cannot "
            "be combined with --no-mail",
            code=ARGUMENTS,
        )

    spec = actions_from_args(args)

    # Before connecting: a rule the provider cannot express costs no login.
    utilities.rules.check_rule(config, rule_request(args, explicit, spec))

    with connect(config, args, mail=not args.no_imap) as sessions:
        criteria = explicit

        if args.like is not None:
            criteria = message_like(sessions, config, args, explicit).criteria

            print()

        request = rule_request(args, criteria, spec)
        folder = prepare_folder(sessions, config, args, request)

        missing = utilities.rules.missing_extensions(sessions, spec, folder)

        warn_missing_extensions(missing)

        plan = utilities.rules.plan_rule(sessions, config, request, folder)

        if args.json:
            return emit_json(
                args,
                json_output.add_plan(
                    plan, spec, missing, config.folder_alias_notice
                ),
            )

        print(f"\nFilter {plan.name!r} in filter set {plan.script!r}:")
        print(f"  when:  {criteria.describe()}")
        print(f"  then:  {describe_steps(plan.steps)}")
        print(f"  later: {describe_later_filters(plan)}")

        # The placement findings come before the diff. A diff shows what
        # changes; it cannot show that the change lands after a rule whose
        # stop means it will never be reached.
        print_placement(plan.placement)
        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        utilities.rules.execute_script_change(
            sessions, config, plan, render_event
        )

    print(ADD_LEAVES_MAIL)

    return 0


# ----------------------------------------------------------------------------
def describe_later_filters(plan) -> str:
    """Whether filters after this one see the message, and whether that is
    what the server usually does after a filter doing what this one does,
    with the flag that gives the other (#510)."""
    if plan.stop:
        line = "filters after it do not see the message"
        other = "--no-stop lets them"

    else:
        line = "filters after it still see the message"
        other = "--stop keeps them from it"

    if plan.usual_stop is None:
        return line

    after = LATER_FILTERS_AFTER[plan.disposition]

    if plan.usual_stop == plan.stop:
        return f"{line} -- usual for this server {after}"

    return f"{line} -- not usual for this server {after}; {other}"


# What a filter does with the message, as the later-filters line says it.
LATER_FILTERS_AFTER = {
    utilities.rules.MOVE: "after a move",
    utilities.rules.COPY: "after a copy",
    utilities.rules.LEAVE: "after a filter that only marks or flags",
    utilities.rules.DELETE: "after a delete",
}


# ----------------------------------------------------------------------------
def rule_request(args, criteria: Criteria, spec: ActionSpec) -> RuleRequest:
    """The rule ``add`` asks for, from its flags and resolved criteria."""
    return RuleRequest(
        criteria=criteria,
        actions=spec,
        name=args.name,
        script=args.script,
        replace=args.replace,
        placement=placement_from_args(args),
        activate=args.activate,
    )


# ----------------------------------------------------------------------------
def cmd_extend(args) -> int:
    """Add matches to a saved filter, leaving the rest of it as it is."""
    config = configure(args)
    explicit = criteria_given(args, NO_MATCH)

    if args.folder is not None and args.like is None:
        raise MailctlError("--folder needs --like UID", code=ARGUMENTS)

    like = None

    if args.like is not None:
        like = LikeMessage(
            args.like,
            config.source_folder,
            args.derive or "auto",
            args.uidvalidity,
        )

    request = ExtendRequest(
        args.rule_name, explicit, like, args.script, args.activate
    )

    # Before connecting: a request no server could carry out costs no login.
    utilities.extend.check_extend(config, request)

    with connect(config, args, mail=like is not None) as sessions:
        plan = utilities.extend.plan_extend(sessions, config, request)

        if plan.message is not None:
            print_message(
                plan.message.headers, plan.message.uid, plan.message.folder
            )
            print()

        for header in plan.skipped:
            warn(f"message has no {header!r} header; skipping it")

        if plan.changes:
            warn_missing_extensions(list(plan.missing_extensions))

        if plan.effect == utilities.extend.NARROWS:
            warn(
                f"with this match added, {plan.name!r} takes LESS mail, "
                f"since every match is needed"
            )

        if args.json:
            return emit_json(args, json_output.extend_plan(plan))

        if not plan.changes:
            print(
                f"Filter {plan.name!r} already looks for this: "
                f"{safe_line(plan.present.describe())}; nothing to change."
            )

            return 0

        print_extension(plan)
        print_placement(plan.placement)
        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        utilities.extend.execute_extend(sessions, config, plan, render_event)

    line = "\nMail already delivered was not touched"

    # 'filter apply --name' reads the active filter set, so it finds the
    # filter as extended only there.
    if plan.activate:
        apply = command_for("filter apply", ("--name", plan.name))
        print(f"{line}; to act on it, run:\n  {apply}")

    else:
        print(f"{line}.")

    return 0


# ----------------------------------------------------------------------------
def print_extension(plan) -> None:
    """Say what a filter gains, and what that does to the mail it takes."""
    print(f"Filter {plan.name!r} in filter set {plan.script!r}:")
    print(f"  added:  {safe_line(plan.added.describe())}")

    if plan.present:
        print(f"  had:    {safe_line(plan.present.describe())}")

    if plan.match_changed:
        print(
            "  match:  any one match is now enough; the filter was saved as "
            "needing every match"
        )

    print(f"  when:   {safe_line(plan.extended.criteria.describe())}")
    print(f"  then:   {describe_steps(plan.steps)}")
    print(f"  effect: {EXTEND_EFFECTS[plan.effect]}")


# What a match added to a filter does to the mail it takes, in words.
EXTEND_EFFECTS = {
    utilities.extend.WIDENS: "takes more mail than before: any one match is "
    "enough",
    utilities.extend.NARROWS: "takes LESS mail than before: every match is "
    "needed",
}


# ----------------------------------------------------------------------------
def cmd_apply(args) -> int:
    """Act on mail already delivered; touch no filter set."""
    folders = args.folders
    several = len(folders) > 1 or args.all_folders

    if folders and args.all_folders:
        raise MailctlError(
            "--all-folders reads every folder; give it or --folder, not both",
            code=ARGUMENTS,
        )

    if several and args.like is not None:
        raise MailctlError(
            "--like reads one message in one --folder, so it cannot be "
            "combined with several folders or --all-folders",
            code=ARGUMENTS,
        )

    config = configure(args)
    reject_forbidden(config, args)
    by_name = args.name is not None

    if by_name:
        refuse_beside_name(args)

    explicit = None if by_name else criteria_given(args)
    spec = None if by_name else actions_from_args(args)

    with connect(config, args, rules=by_name, mail=True) as sessions:
        if explicit is None or spec is None:
            explicit, spec = utilities.mail.saved_filter(sessions, args.name)

            print(f"Filter: {args.name!r}, as saved")

        folder = utilities.folders.plan_folder(
            sessions,
            config,
            spec.fileinto,
            create=args.create_folder,
            subscribe=not args.no_subscribe,
            delivery_route=False,
        )

        show_folder_plan(folder)
        utilities.mail.require_mail_action(folder, spec)
        utilities.mail.require_target_folder(folder)

        if not args.json:
            warn_about_folder_alias(config, folder.folder, folder.alias)

        if folder.status == utilities.folders.FOLDER_IMAP_CREATE:
            announce_folder_creation(folder, args.dry_run)

        criteria = explicit

        if args.like is not None:
            print()

            criteria = message_like(sessions, config, args, explicit).criteria

            print()

        print(f"Criteria: {criteria.describe()}")

        if several:
            apply_to_folders(sessions, config, criteria, args, spec, folder)

        else:
            apply_to_existing(sessions, config, criteria, args, spec, folder)

    return 0


# ----------------------------------------------------------------------------
def refuse_beside_name(args) -> None:
    """Refuse criteria or actions given beside ``apply --name``, which
    takes both from the saved filter."""
    given = (
        criteria_from_args(args)
        or args.filter_file is not None
        or args.like is not None
        or args.match is not None
        or args.compare is not None
        or args.fileinto is not None
        or args.discard
        or args.mark_read
        or args.flag
        or args.keep
        or args.stop
        or args.no_stop
    )

    if given:
        raise MailctlError(
            "--name takes the filter's criteria and actions as saved; give "
            "no criteria or action flags with it",
            code=ARGUMENTS,
        )


# ----------------------------------------------------------------------------
def cmd_remove_rule(args) -> int:
    """Remove a named rule from the active script and re-upload."""
    config = configure(args)

    with connect(config, args) as sessions:
        plan = utilities.rules.plan_removal(
            sessions, args.rule_name, args.script, args.activate
        )

        if args.json:
            return emit_json(args, json_output.removal_plan(plan))

        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        if not confirm(
            f"Remove filter {plan.rule!r} from {plan.script!r}?", args.yes
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.rules.execute_script_change(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def cmd_move_rule(args) -> int:
    """Move a named rule to a new position, leaving it otherwise unchanged."""
    config = configure(args)
    utilities.rules.check_move(config)

    # argparse requires one position flag, and an empty --before or --after
    # name is refused, so there is always a placement.
    placement = placement_from_args(args)

    assert placement is not None

    with connect(config, args) as sessions:
        plan = utilities.rules.plan_move(
            sessions,
            args.rule_name,
            placement,
            args.script,
            args.activate,
        )

        if args.json:
            return emit_json(args, json_output.move_plan(plan))

        if not plan.changes:
            print(
                f"Filter {plan.rule!r} is already at position "
                f"{plan.to_index + 1} of {plan.count} in {plan.script!r}; "
                f"nothing to change."
            )

            return 0

        print(
            f"Move filter {plan.rule!r} in filter set {plan.script!r}: "
            f"position {plan.from_index + 1} -> {plan.to_index + 1} of "
            f"{plan.count}"
        )

        print_placement(plan.placement)
        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        if not confirm(
            f"Move filter {plan.rule!r} to position {plan.to_index + 1} in "
            f"{plan.script!r}?",
            args.yes,
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.rules.execute_script_change(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def cmd_optimize_rules(args) -> int:
    """Propose a better arrangement of the rules, and apply it if asked."""
    config = configure(args)
    utilities.optimize.check_optimize(config)
    kinds = [
        kind for kind in utilities.optimize.KINDS if kind not in args.skip
    ]

    with connect(config, args) as sessions:
        plan = utilities.optimize.plan_optimize(
            sessions, args.script, kinds, args.activate
        )

        if args.json:
            return emit_json(args, json_output.optimize_plan(plan))

        print_optimize(plan)

        if not plan.changes:
            return 0

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        proposals = plan.proposals
        count = (
            len(proposals.removals)
            + len(proposals.reorders)
            + len(proposals.merges)
        )

        if not confirm(
            f"Apply {count} change{'s' if count != 1 else ''} to "
            f"{plan.script!r}?",
            args.yes,
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.optimize.execute_optimize(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def print_optimize(plan) -> None:
    """Show what would be removed, moved, and merged, what is left alone
    for want of certainty, and the diff."""
    proposals = plan.proposals
    count = len(plan.rules)
    skipped = [
        kind for kind in utilities.optimize.KINDS if kind not in plan.kinds
    ]

    print(
        f"Filter set {plan.script!r}: {count} "
        f"filter{'s' if count != 1 else ''} "
        f"read."
    )

    if skipped:
        print(f"Not considered: {', '.join(skipped)}.")

    if proposals.removals:
        print(
            "\nRemove -- it can never run, and an earlier filter that stops "
            "does exactly the same to all of its mail:"
        )

        for item in proposals.removals:
            print(
                f"  {safe_line(item.rule)!r}  (covered by "
                f"{safe_line(item.covered_by)!r})"
            )

    if proposals.reorders:
        print(
            "\nMove -- a broader filter ahead of it stops all of its mail, so "
            "it never runs. Moved, its mail gets its own actions instead:"
        )

        for item in proposals.reorders:
            print(
                f"  {safe_line(item.rule)!r} to just before "
                f"{safe_line(item.before)!r}"
            )

    if proposals.merges:
        print(
            "\nMerge -- the same test on the same header, with the same "
            "actions; one filter with a key list files exactly the same mail:"
        )

        for item in proposals.merges:
            absorbed = ", ".join(
                repr(safe_line(name)) for name in item.absorbed
            )
            print(
                f"  {absorbed} into {safe_line(item.into)!r}, which keeps its "
                f"name: {safe_line(item.header)} {item.match_type}"
            )

            for key in item.keys:
                print(f"      {safe_line(key)!r}")

    if proposals.uncertain:
        print("\nLeft alone -- mailctl will not change these on a guess:")

        for item in proposals.uncertain:
            print(f"  ? {safe_line(item.reason)}")

    if not plan.changes:
        print(f"\nNothing to change in {plan.script!r}.")

        return

    print_script_diff(plan.diff)
    print_activation(plan)


# ----------------------------------------------------------------------------
def cmd_switch_rule(args) -> int:
    """Switch a named rule off or on, keeping it in the script."""
    config = configure(args)
    utilities.rules.check_switch(config)
    verb = "Enable" if args.enable else "Disable"
    state = "enabled" if args.enable else "disabled"

    with connect(config, args) as sessions:
        plan = utilities.rules.plan_switch(
            sessions, args.rule_name, args.enable, args.script, args.activate
        )

        if args.json:
            return emit_json(args, json_output.switch_plan(plan))

        if not plan.changes:
            print(
                f"Filter {plan.rule!r} is already {state} in "
                f"{plan.script!r}; nothing to change."
            )

            return 0

        print(f"{verb} filter {plan.rule!r} in filter set {plan.script!r}:")
        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        if not confirm(
            f"{verb} filter {plan.rule!r} in {plan.script!r}?", args.yes
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.rules.execute_script_change(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def cmd_rename_rule(args) -> int:
    """Give a named rule a new name, leaving the rule otherwise unchanged."""
    config = configure(args)
    utilities.rules.check_rename(config, args.new_name)

    with connect(config, args) as sessions:
        plan = utilities.rules.plan_rename(
            sessions, args.rule_name, args.new_name, args.script, args.activate
        )

        if args.json:
            return emit_json(args, json_output.rename_plan(plan))

        if not plan.changes:
            print(
                f"Filter {plan.rule!r} already has that name in "
                f"{plan.script!r}; nothing to change."
            )

            return 0

        print(
            f"Rename filter {plan.rule!r} to {plan.new_name!r} in filter set "
            f"{plan.script!r}:"
        )
        print_script_diff(plan.diff)
        print_activation(plan)

        if args.dry_run:
            print("\n[dry-run] the filter set was NOT uploaded.")

            return 0

        if not confirm(
            f"Rename filter {plan.rule!r} to {plan.new_name!r} in "
            f"{plan.script!r}?",
            args.yes,
        ):
            print("Aborted; nothing was changed.")

            return 0

        utilities.rules.execute_script_change(
            sessions, config, plan, render_event
        )

    return 0


# ----------------------------------------------------------------------------
def print_message(message, uid: int, folder: str, file=None) -> None:
    """Show the message a rule is about to be derived from.

    The UID is dug out of webmail by hand, so a mistyped digit otherwise
    derives a filter from the wrong message -- and then moves mail on it.
    Printing the derived criteria alone cannot catch that: criteria read as
    perfectly plausible whichever message they came from, so the only
    check is showing the message itself.

    A header that is not there is not printed. An absent To or List-Id is
    ordinary, and a row reading "(none)" would add noise to the block whose
    whole job is to be scanned quickly.
    """
    print(f"Message uid {uid} in {folder!r}:", file=file)

    for header in IDENTIFYING_HEADERS:
        raw = message.get(header)

        if not raw:
            continue

        value = clip(decode_header_value(raw), HEADER_WIDTH)

        print(f"  {header + ':':<9}{value}", file=file)


# ----------------------------------------------------------------------------
def status_marks(message) -> str:
    """The listing's one-letter marks for a message; see MARK_LEGEND."""
    flags = {flag.lower() for flag in message.flags}

    marks = "" if "\\seen" in flags else "N"
    marks += "".join(mark for flag, mark in FLAG_MARKS if flag in flags)

    return marks + ("@" if message.has_attachments else "")


# ----------------------------------------------------------------------------
def cmd_search(args) -> int:
    """List the newest messages in a folder, optionally filtered; or, with
    --build-filter, print the filter the criteria make."""
    config = configure(args)
    criteria = criteria_from_args(args)

    if args.derive is not None and args.like is None:
        raise MailctlError("--derive needs --like UID", code=ARGUMENTS)

    require_like_for_uidvalidity(args)

    if args.uids_only and (args.json or args.build_filter):
        raise MailctlError(
            "--uids-only prints a listing's UIDs; it cannot be combined with "
            "--json or --build-filter",
            code=ARGUMENTS,
        )

    if args.raw and (args.build_filter or args.like is not None):
        raise MailctlError(
            "--raw is a query, not criteria; it cannot be combined with "
            "--like or --build-filter",
            code=ARGUMENTS,
        )

    if args.reverse and args.sort is None:
        raise MailctlError(
            "--reverse reverses --sort; give --sort too",
            code=ARGUMENTS,
        )

    if args.sort is not None and args.build_filter:
        raise MailctlError(
            "--sort orders a listing; --build-filter prints a filter, which "
            "has no order",
            code=ARGUMENTS,
        )

    order = None if args.sort is None else SortOrder(args.sort, args.reverse)

    if args.like is None:
        if args.build_filter:
            return print_filter(args, criteria)

        with connect(config, args, rules=False, mail=True) as sessions:
            listing = utilities.messages.list_messages(
                sessions,
                config.source_folder,
                criteria=criteria,
                raw=args.raw,
                limit=args.limit,
                order=order,
                previews=args.json,
            )

        return show_listing(args, listing)

    # With --json only the document goes to stdout, so what identifies the
    # message goes to stderr, where a person still sees it.
    shown = sys.stderr if args.json else None

    with connect(config, args, rules=False, mail=True) as sessions:
        like = message_like(sessions, config, args, criteria, shown)

        if args.build_filter:
            if not args.json:
                print()

            return print_filter(args, like.criteria)

        print(f"\nCriteria: {like.criteria.describe()}\n")

        listing = utilities.messages.list_messages(
            sessions,
            like.message.folder,
            criteria=like.criteria,
            raw=args.raw,
            limit=args.limit,
            order=order,
            previews=args.json,
        )

    return show_listing(args, listing)


# ----------------------------------------------------------------------------
def print_filter(args, criteria: Criteria) -> int:
    """Print the filter criteria make, and save nothing."""
    if not criteria:
        raise Refusal(
            "--build-filter needs criteria: give --like UID, or criteria "
            "flags (--from/--to/--cc/--subject/--list-id/--header/--body/"
            "--since/--before/--older-than/--unread/--flagged)",
            code="no_criteria",
        )

    if args.json:
        args.stdout.write(dump_filter(criteria))

        return 0

    print("Filter (criteria only; nothing was saved):")
    print(f"  when:  {criteria.describe()}")
    print("\n--json prints it as a filter document.")

    return 0


# ----------------------------------------------------------------------------
def show_listing(args, listing) -> int:
    """Hand a search's listing over in the form asked for."""
    if args.json:
        return emit_json(args, json_output.message_listing(listing))

    if args.uids_only:
        args.stdout.writelines(f"{item.uid}\n" for item in listing.messages)

        return 0

    return print_listing(listing)


# ----------------------------------------------------------------------------
def print_listing(listing) -> int:
    """Print a search's listing, newest first or in the order asked for."""
    if not listing.messages:
        print(f"No messages found in {safe_line(listing.folder)!r}.")

        return 0

    validity = (
        ""
        if listing.uidvalidity is None
        else f" (UIDVALIDITY {listing.uidvalidity})"
    )

    print(
        f"{len(listing.messages)} message(s) in "
        f"{safe_line(listing.folder)!r}{validity}, "
        f"{order_words(listing.order)}:"
    )
    print(
        f"{'UID':>8}  {'Received':<19}  {'Size':>6}  {'Mark':<4}  "
        f"{'From':<28}  Subject"
    )

    rows = [(message, status_marks(message)) for message in listing.messages]

    for message, marks in rows:
        print(
            f"{message.uid:>8}  {message.date:<19}  "
            f"{human_size(message.size):>6}  {marks:<4}  "
            f"{clip(message.sender, 28):<28}  {clip(message.subject, 60)}"
        )

    if any(marks for _, marks in rows):
        print(f"Marks: {MARK_LEGEND}")

    if listing.more and listing.order is None:
        print(
            f"Showing the {len(listing.messages)} newest; there may be "
            f"more -- raise --limit to see them."
        )

    elif listing.more:
        print(
            f"Showing the first {len(listing.messages)} in that order; there "
            f"may be more -- raise --limit to see them."
        )

    return 0


# How a listing's order reads, ascending and reversed, by sort key.
ORDER_WORDS = {
    "size": ("by size, smallest first", "by size, largest first"),
    "sent": (
        "by sent date (Date header), oldest first",
        "by sent date (Date header), newest first",
    ),
    "received": (
        "by date received, oldest first",
        "by date received, newest first",
    ),
}


# ----------------------------------------------------------------------------
def order_words(order: SortOrder | None) -> str:
    """How a listing in ``order`` is ordered, for its heading."""
    if order is None:
        return "newest first"

    return ORDER_WORDS[order.key][order.reverse]


# ----------------------------------------------------------------------------
def cmd_view(args) -> int:
    """Show one message: headers, text body, and what is attached."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        content = utilities.messages.read_message(
            sessions, config.source_folder, args.uid, args.uidvalidity
        )
        sent_to = utilities.identities.sent_to(sessions, config, content)

    if args.json:
        return emit_json(args, json_output.message(content, sent_to))

    if args.raw and not sys.stdout.isatty():
        # Nothing draws a pipe or a file, so hand over the exact bytes:
        # 'view N --raw > msg.eml' is the message, 8-bit parts included.
        sys.stdout.flush()
        sys.stdout.buffer.write(content.source)
        sys.stdout.buffer.flush()

        return 0

    if args.raw:
        source = safe_text(utilities.messages.source_text(content.source))

        print(source, end="" if source.endswith("\n") else "\n")

        return 0

    if args.headers_only:
        for name, value in content.headers:
            print(f"{safe_line(name)}: {safe_line(value)}")

        return 0

    flags = " ".join(content.flags) or "no flags"

    print(
        f"Message uid {content.uid} in {safe_line(content.folder)!r} "
        f"({human_size(content.size)}; {safe_line(flags)}):"
    )

    for header in VIEW_HEADERS:
        value = content.header(header)

        if value:
            print(f"  {header + ':':<9}{safe_line(value)}")

    print()

    if content.body_from_html:
        print(
            "[No plain-text part; this is a rough conversion of the HTML. "
            "--raw shows the original.]\n"
        )

    body = content.body.rstrip()

    print(safe_text(body) if body else "(no text body)")

    if content.attachments:
        print(f"\nAttachments ({len(content.attachments)}):")

        for item in content.attachments:
            print(
                f"  {safe_line(item.name) or '(unnamed)'}  "
                f"{safe_line(item.content_type)}  {human_size(item.size)}"
            )

    return 0


# ----------------------------------------------------------------------------
def cmd_mark(args) -> int:
    """Set or clear read, flagged, and keywords on messages by UID."""
    config = configure(args)

    add, remove = utilities.flags.mark_flags(
        read=args.read,
        flagged=args.flagged,
        add_keywords=args.keywords,
        remove_keywords=args.no_keywords,
    )

    with connect(config, args, rules=False, mail=True) as sessions:
        plan = utilities.flags.plan_mark(
            sessions,
            config.source_folder,
            args.uids,
            add,
            remove,
            args.uidvalidity,
        )

        if args.json:
            return emit_json(args, json_output.mark_plan(plan))

        print_mark_plan(plan)

        if plan.is_empty:
            print("Nothing to change: every message already looks as asked.")

            return 0

        count = len(plan.changing)

        if args.dry_run:
            print(f"[dry-run] would mark {count} message(s); none was marked.")

            return 0

        if not confirm(
            f"Mark {count} message(s) in {plan.folder!r}?", args.yes
        ):
            print("Aborted; no messages were marked.")

            return 0

        utilities.flags.execute_mark(sessions, plan)

    print(f"Marked {count} message(s) in {plan.folder!r}.")

    return 0


# ----------------------------------------------------------------------------
def print_mark_plan(plan) -> None:
    """Print what marking asks for, and what it changes on each message."""
    asked = describe_marks(plan.add, plan.remove)

    print(f"Marking in {safe_line(plan.folder)!r}: {asked}")

    for message in plan.messages:
        change = describe_marks(message.add, message.remove) or "no change"
        now = " ".join(message.flags) or "no flags"

        print(f"  uid {message.uid:<8} {change}  (now: {safe_line(now)})")


# ----------------------------------------------------------------------------
def describe_marks(add, remove) -> str:
    """``set A, B; clear C`` -- the flags a mark adds and removes."""
    parts = []

    if add:
        parts.append(f"set {', '.join(add)}")

    if remove:
        parts.append(f"clear {', '.join(remove)}")

    return "; ".join(parts)


# ----------------------------------------------------------------------------
def cmd_move(args) -> int:
    """Move messages, by UID, into another folder."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        # One UID keeps the --json plan, with its one 'message', that
        # scripts already read; several get the group's.
        if len(args.uids) == 1:
            mail = utilities.move_delete.plan_move(
                sessions,
                config.source_folder,
                args.uids[0],
                args.destination,
                args.uidvalidity,
                args.max_messages,
            )
            group = None
            document = json_output.message_move_plan(mail)

        else:
            group = utilities.move_delete.plan_move_group(
                sessions,
                config.source_folder,
                args.uids,
                args.destination,
                args.uidvalidity,
                args.max_messages,
            )
            mail = group.mail
            document = json_output.group_move_plan(group)

        if args.json:
            return emit_json(args, document)

        source, destination = (
            safe_line(mail.source),
            safe_line(mail.destination),
        )
        what, counted = (
            (f"message {mail.uids[0]}", "1 message")
            if mail.count == 1
            else (f"{mail.count} messages",) * 2
        )

        print(f"Moving from {source!r} to {destination!r}:")
        print_preview(mail.messages)

        if args.dry_run:
            print(f"[dry-run] would move {counted}; nothing was moved.")

            return 0

        if not confirm(
            f"Move {what} from {source!r} to {destination!r}?", args.yes
        ):
            print("Aborted; nothing was moved.")

            return 0

        if group is None:
            utilities.move_delete.execute_message(sessions, mail)

        else:
            utilities.move_delete.execute_move_group(sessions, group)

    print(f"Moved {what} from {source!r} to {destination!r}.")

    return 0


# ----------------------------------------------------------------------------
def cmd_delete(args) -> int:
    """Delete messages, by UID: to the trash folder, or for good."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        plan = utilities.move_delete.plan_delete(
            sessions,
            config,
            config.source_folder,
            args.uids,
            args.uidvalidity,
            args.discard,
            args.max_messages,
        )

        if args.json:
            return emit_json(args, json_output.message_delete_plan(plan))

        mail = plan.mail
        source, trash = safe_line(mail.source), safe_line(mail.destination)
        what = (
            f"message {mail.uids[0]}"
            if mail.count == 1
            else f"{mail.count} messages"
        )

        if mail.discard:
            print(f"Deleting from {source!r}, for good:")

        else:
            print(f"Moving from {source!r} to the trash folder {trash!r}:")

        print_preview(mail.messages)

        if plan.in_trash and args.discard is None:
            print(
                f"{source!r} is the trash folder, so deleting from it is for "
                f"good."
            )

        if args.dry_run:
            action = (
                f"PERMANENTLY DELETE {what} from {source!r}"
                if mail.discard
                else f"move {what} to {trash!r}"
            )
            print(f"[dry-run] would {action}; nothing was changed.")

            return 0

        question = (
            f"PERMANENTLY DELETE {what} from {source!r}? This cannot be undone"
            if mail.discard
            else f"Move {what} from {source!r} to the trash folder {trash!r}?"
        )

        if not confirm(question, args.yes):
            print("Aborted; nothing was changed.")

            return 0

        utilities.move_delete.execute_delete(sessions, plan)

    if mail.discard:
        print(f"Deleted {what} from {source!r}, for good.")

    else:
        print(f"Moved {what} from {source!r} to {trash!r}.")

    return 0


# The exit status where a message has been, or may have been, sent and the
# command could not finish. Not 1, which says that nothing was sent; 3 and 4
# are the baseline check's.
SEND_UNKNOWN = 5


# ----------------------------------------------------------------------------
def cmd_send(args) -> int:
    """Send a new message, once, after showing the whole of it."""

    def plan(sessions, config: Config, text: str):
        return utilities.new_message.plan_new_message(
            sessions,
            config,
            text,
            to=args.to or (),
            cc=args.cc or (),
            bcc=args.bcc or (),
            headers=args.headers or (),
            subject=args.subject,
            sender=args.sender,
        )

    return send_once(
        args,
        "message",
        plan,
        json_output.new_message_plan,
        print_new_message,
        SENT_COPY_UNKNOWN,
    )


# ----------------------------------------------------------------------------
def cmd_reply(args) -> int:
    """Reply to one message, once, after showing the whole reply."""

    def plan(sessions, config: Config, text: str):
        return utilities.reply.plan_reply(
            sessions,
            config,
            config.source_folder,
            args.uid,
            text,
            uidvalidity=args.uidvalidity,
            sender=args.sender,
            as_recipient=args.as_recipient,
            to_all=args.to_all,
            to=args.to,
            cc=args.cc,
            bcc=args.bcc or (),
            headers=args.headers or (),
            quote=args.quote,
        )

    return send_once(
        args,
        "reply",
        plan,
        json_output.reply_plan,
        print_reply,
        SENT_REST_UNKNOWN,
    )


# ----------------------------------------------------------------------------
def cmd_draft_show(args) -> int:
    """Show one draft as the fields it was written in."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        draft = utilities.drafts.read_draft(
            sessions, config, args.uid, args.uidvalidity
        )

    if args.json:
        return emit_json(args, json_output.draft(draft))

    print(f"Draft {draft.uid} in {safe_line(draft.folder)!r}:")
    print_draft(draft)

    return 0


# ----------------------------------------------------------------------------
def cmd_draft_save(args) -> int:
    """Save a draft: a new one, or an earlier one over again."""
    if args.folder is not None and args.answers is None:
        raise MailctlError("--folder needs --answers UID", code=ARGUMENTS)

    if (
        args.uidvalidity is not None
        and args.answers is None
        and args.replaces is None
    ):
        raise MailctlError(
            "--uidvalidity needs --replace UID or --answers UID",
            code=ARGUMENTS,
        )

    config = configure(args)
    text = None

    if args.text_file is not None:
        text = read_text(args.text_file, config)

    with connect(config, args, rules=False, mail=True) as sessions:
        plan = utilities.drafts.plan_save(
            sessions,
            config,
            text=text,
            to=args.to,
            cc=args.cc,
            bcc=args.bcc,
            subject=args.subject,
            headers=args.headers,
            sender=args.sender,
            replaces=args.replaces,
            answers=args.answers,
            folder=config.source_folder,
            uidvalidity=args.uidvalidity,
        )

        if args.json:
            return emit_json(args, json_output.draft_save_plan(plan))

        folder = safe_line(plan.folder)
        earlier = plan.replaces

        print("Draft:")
        print_outgoing(plan.message)
        print_answers(plan.message)

        if earlier is not None:
            print_earlier_losses(plan.losses)
            print(
                f"Draft {earlier.uid}, the earlier copy, "
                f"{describe_removal(earlier)}."
            )

        if args.dry_run:
            print(
                f"[dry-run] would save this draft in {folder!r}; nothing was "
                f"changed."
            )

            return 0

        args.interrupted = f"The draft may have been saved in {folder!r}."

        if earlier is not None:
            args.interrupted += (
                f" The earlier copy, draft {earlier.uid}, was left as it was."
            )

        def saved(uid: int) -> None:
            args.interrupted = f"The draft was saved, as draft {uid}."

            if earlier is not None:
                args.interrupted += (
                    f" The earlier copy, draft {earlier.uid}, may still be "
                    f"in {folder!r}."
                )

        result = utilities.drafts.execute_save(sessions, plan, saved)

    print(f"Saved as draft {result.uid} in {folder!r}.")

    if earlier is not None and result.replaced is not None:
        report_removal(result.replaced, earlier)

    return 0


# ----------------------------------------------------------------------------
def cmd_draft_send(args) -> int:
    """Send a draft as it is stored, once, after showing the whole of it,
    then remove it if its copy was kept."""

    def plan(sessions, config: Config, _text):
        return utilities.drafts.plan_draft_send(
            sessions, config, args.uid, args.uidvalidity
        )

    return send_once(
        args,
        "draft",
        plan,
        json_output.draft_send_plan,
        print_draft_send,
        SENT_DRAFT_UNKNOWN,
        utilities.drafts.execute_draft_send,
    )


# ----------------------------------------------------------------------------
def cmd_draft_discard(args) -> int:
    """Delete one draft for good."""
    config = configure(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        plan = utilities.drafts.plan_discard(
            sessions, config, args.uid, args.uidvalidity
        )

        if args.json:
            return emit_json(args, json_output.draft_discard_plan(plan))

        draft = plan.draft
        where = f"draft {draft.uid} from {safe_line(draft.folder)!r}"

        print(f"Draft {draft.uid} in {safe_line(draft.folder)!r}:")
        print_draft(draft)

        if args.dry_run:
            print(
                f"[dry-run] would PERMANENTLY DELETE {where}; nothing was "
                f"changed."
            )

            return 0

        doubt = "" if draft.marked else " It is not marked as a draft."
        question = f"PERMANENTLY DELETE {where}?{doubt} This cannot be undone"

        if not confirm(question, args.yes):
            print("Aborted; nothing was changed.")

            return 0

        args.interrupted = (
            f"Draft {draft.uid} may have been deleted from "
            f"{safe_line(draft.folder)!r}."
        )
        utilities.drafts.execute_discard(sessions, plan)

    print(f"Deleted {where}, for good.")

    return 0


# ----------------------------------------------------------------------------
def print_draft(draft) -> None:
    """Print a stored draft in full, and what its fields leave out."""
    print_outgoing(draft)
    print_answers(draft)
    print_losses(
        draft.losses,
        "It has formatting, such as bold text, which mailctl cannot save or "
        "send.",
    )
    print_unmarked(draft)


# ----------------------------------------------------------------------------
def print_unmarked(draft) -> None:
    """Say where a message in the drafts folder is not marked as a draft."""
    if not draft.marked:
        print(
            "It is not marked as a draft, so it may be a message you received."
        )


# ----------------------------------------------------------------------------
def print_answers(message) -> None:
    """Say which message a draft replies to, if any."""
    original = message.answers

    if original is not None:
        print(
            f"It is a reply to message {original.uid} in "
            f"{safe_line(original.folder)!r}."
        )

    elif message.in_reply_to:
        print(
            f"It is a reply to {safe_line(message.in_reply_to)}, a message "
            f"mailctl cannot find."
        )


# ----------------------------------------------------------------------------
def file_name(item) -> str:
    """An attached file's name, or its kind where it has none."""
    return safe_line(item.name or f"(no name, {item.content_type})")


# ----------------------------------------------------------------------------
def print_losses(losses, formatting: str) -> None:
    """Say what a stored draft holds that mailctl cannot carry over;
    ``formatting`` is what to say of that."""
    if losses.too_deep:
        print(
            "Its text and any attached files cannot be read: its parts are "
            "inside one another too many times."
        )

    for item in losses.attachments:
        print(
            f"It holds an attached file mailctl cannot keep: {file_name(item)}"
        )

    for field, text in losses.unreadable:
        print(
            f"It holds an address mailctl cannot read, in "
            f"{field.title()}: {safe_line(text)}"
        )

    if losses.characters:
        print("Some of its characters cannot be read.")

    if losses.formatting:
        print(formatting)

    if losses.headers:
        print(
            f"Headers another program wrote, not carried over: "
            f"{safe_line(', '.join(losses.headers))}"
        )


# ----------------------------------------------------------------------------
def print_earlier_losses(losses) -> None:
    """Say what the earlier copy of a draft holds that the new one, just
    shown, does not."""
    for item in losses.attachments:
        print(
            f"The earlier copy holds an attached file, which is not in this "
            f"draft: {file_name(item)}"
        )

    for field, text in losses.unreadable:
        print(
            f"The earlier copy holds an address mailctl cannot read, in "
            f"{field.title()}: {safe_line(text)}"
        )

    if losses.characters:
        print("Some characters in the earlier copy cannot be read.")

    if losses.formatting:
        print(
            "The earlier copy has formatting, such as bold text, which is "
            "not in this draft."
        )

    if losses.headers:
        print(
            f"The earlier copy has headers another program wrote, which are "
            f"not in this draft: {safe_line(', '.join(losses.headers))}"
        )


# ----------------------------------------------------------------------------
def print_draft_send(plan) -> None:
    """Print a draft in full, then what sending it will do."""
    print(f"Draft {plan.draft.uid} in {safe_line(plan.draft.folder)!r}:")
    print_outgoing(plan.message)
    print_answers(plan.message)
    print_losses(
        plan.draft.losses,
        "It has formatting, such as bold text, which will not be sent: only "
        "the plain text goes.",
    )
    print_unmarked(plan.draft)

    if not plan.message.subject:
        print("The message has no subject.")

    print_from_and_copy(plan, choose=False)

    if plan.send.copy.reason:
        print(
            "With no sent folder to look in, mailctl cannot tell whether "
            "this draft was sent before, or keep it from being sent again."
        )

    original, reason = plan.send.answered.original, plan.send.answered.reason

    if original is not None and not reason:
        print(f"Message {original.uid} will be marked as answered.")

    elif reason in NO_MARK:
        print(
            f"The message it answers will not be marked as answered: "
            f"{NO_MARK[reason]}."
        )

    print(f"The draft {describe_removal(plan.removal)}.")
    print_caution(plan.sender.send_as)
    print_recipients("message", plan.message)

    # Last, since anybody who can put a message in the folder can write it.
    if not plan.sender.send_as.configured:
        warn(
            f"the From address, {safe_line(str(plan.message.sender))}, comes "
            f"from the draft, not from your settings. Check that it is one "
            f"you mean to send from."
        )


# ----------------------------------------------------------------------------
def describe_removal(removal) -> str:
    """What will become of a stored draft, after its name."""
    if not removal.reason:
        return f"will be removed from {safe_line(removal.folder)!r}"

    return (
        f"will stay in {safe_line(removal.folder)!r}: "
        f"{json_output.DRAFT_KEPT[removal.reason]}"
    )


# ----------------------------------------------------------------------------
def report_removal(removal, plan) -> None:
    """Say what became of an earlier copy, by its ``plan``, once the new one
    is saved. One that is still there is a warning: the draft was saved."""
    if removal.error is not None:
        warn(error_text(removal.error))

    elif removal.removed:
        print(f"Removed draft {plan.uid}, the earlier copy.")

    elif removal.reason == utilities.drafts.ALREADY_GONE:
        warn(
            f"the draft was saved, but draft {plan.uid}, the earlier copy, "
            f"was already gone. Another mail program may have saved the "
            f"draft again, so look for another copy of it."
        )

    else:
        warn(
            f"the draft was saved, and draft {plan.uid}, the earlier copy, "
            f"is still in {safe_line(plan.folder)!r}: "
            f"{json_output.DRAFT_KEPT[removal.reason]}"
        )


# ----------------------------------------------------------------------------
def execute_plain(sessions, plan, on_sending, on_accepted):
    """``execute_send`` in the shape of ``execute_draft_send``."""
    on_sending()

    return utilities.send.execute_send(sessions, plan.send, on_accepted), None


# ----------------------------------------------------------------------------
def send_once(
    args,
    noun: str,
    make_plan,
    document,
    show,
    rest_unknown: str,
    execute=execute_plain,
) -> int:
    """Plan a message, a ``noun`` to its user, show it, ask, and send it
    once. ``make_plan`` is given the session, the settings, and the text;
    ``document`` and ``show`` are given its plan. ``rest_unknown`` is what an
    interrupt says from when the server has the message until the rest is
    done. ``execute`` carries the plan out, calling what it is given just
    before the message goes and as soon as the server has it.

    Once the server has the message the exit is 0 whatever became of the
    copy and the mark, or of what is printed about them: a script that
    tried a failure again would send the message twice.
    """
    # Python has no stream for one closed at startup, and printing to none
    # says nothing: the message would go unseen.
    if args.stdout is None:
        raise Refusal(
            f"standard output is closed, so the {noun} cannot be shown",
            code="output_closed",
        )

    config = configure(args)

    # A draft has its text already.
    path = getattr(args, "text_file", None)
    text = None if path is None else read_text(path, config)

    with connect(config, args, rules=False, mail=True) as sessions:
        plan = make_plan(sessions, config, text)

        if args.json:
            return emit_json(args, document(plan))

        show(plan)

        sender = safe_line(plan.send.sender)
        recipients = plan.send.recipients
        whom = (
            safe_line(recipients[0])
            if len(recipients) == 1
            else f"{len(recipients)} recipients"
        )

        if args.dry_run:
            print(
                f"[dry-run] would send this {noun} from {sender} to {whom}; "
                f"nothing was sent."
            )

            return 0

        question = f"Send this {noun} from {sender} to {whom}?"

        if not confirm(question, args.yes):
            print("Aborted; nothing was sent.")

            return 0

        # Output that cannot be written fails here, while nothing has gone.
        # Unflushed, it would fail as the interpreter exits, after the send.
        sys.stdout.flush()

        def begun() -> None:
            args.sending = MAYBE_SENT

        def accepted() -> None:
            args.sending = rest_unknown

        result, removal = execute(sessions, plan, begun, accepted)
        args.sending = SENT
        report_sent(
            f"Sent from {sender} to {whom}.",
            result,
            plan.send.answered.original,
            None if removal is None else (plan.removal, removal),
        )

    return 0


# ----------------------------------------------------------------------------
def settle_output() -> None:
    """Flush both streams, and give up on one that cannot be written, so
    that the interpreter, which exits 120 where its own flush fails, leaves
    the exit status as it is. One closed at startup is None."""
    for stream in filter(None, (sys.stdout, sys.stderr)):
        try:
            stream.flush()

        except OSError:
            discard_output(stream)


# ----------------------------------------------------------------------------
def discard_output(stream) -> None:
    """Send the rest of a stream that cannot be written to nowhere, so that
    flushing it as the interpreter exits does not change the exit status.
    One closed at startup is None, and holds nothing to send."""
    if stream is None:
        return

    with contextlib.suppress(OSError):
        target = stream.fileno()
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, target)
        os.close(nowhere)


# ----------------------------------------------------------------------------
def read_text(path: str, config: Config) -> str:
    """Read a message's text from ``path``, or standard input for '-'.

    A file the run reads its password from is refused, since the text is
    shown and sent: by its path before it is opened, and again once open, as
    the path may have come to name another file. No error quotes ``path``:
    it may be a password given to the wrong option.
    """
    given = path == "-"

    def check(file: Path | int) -> None:
        if utilities.backup.is_credential_file(file, config):
            raise Refusal(
                "--text: that is a file this run reads the password from, so "
                "it was not read. Name the file holding your text.",
                code="credential_file",
            )

    if given and sys.stdin is None:
        raise MailctlError(
            "--text: cannot read standard input: it is closed",
            code="text_file_unreadable",
        )

    check(0 if given else Path(path))

    source = "standard input" if given else "the file"

    # ``from None``: the cause names the path, which --debug would show.
    try:
        if given:
            text = sys.stdin.read()

        else:
            with open(path, encoding="utf-8") as handle:
                check(handle.fileno())
                text = handle.read()

        # Some locales let bytes that are no text through standard input.
        text.encode()

    except OSError as exc:
        raise MailctlError(
            f"--text: cannot read {source}: "
            f"{exc.strerror or type(exc).__name__}",
            code="text_file_unreadable",
        ) from None

    except UnicodeError:
        raise MailctlError(
            f"--text: {source} is not UTF-8 text", code="text_file_not_utf8"
        ) from None

    # A byte order mark would be sent as an invisible first character.
    return text.removeprefix("\ufeff")


# ----------------------------------------------------------------------------
def print_reply(plan) -> None:
    """Print a reply in full, then what sending it will do."""
    original, message = plan.original, plan.message

    print(
        f"Replying to message {original.uid} in "
        f"{safe_line(original.folder)!r}:"
    )
    print_outgoing(message)

    if message.unreadable:
        print(
            "The reply will not go to these, which mailctl cannot read as "
            "addresses:"
        )

        for entry in message.unreadable:
            print(f"  {safe_line(entry)}")

    if plan.left_out:
        headers = {
            choice.send_as.address.key: choice.header
            for choice in plan.choices
        }
        print(
            "The reply will not go to these, because a header says the "
            "message was sent to them, so they look like addresses of yours:"
        )

        for person in plan.left_out:
            print(
                f"  {safe_line(str(person))} (by its {headers[person.key]} "
                f"header)"
            )

        print(
            "That header can be forged. To include them, use --cc instead of "
            "--all, and give it every Cc address, these too. If an address "
            "is yours, add it to your send_as setting, and mailctl will not "
            "list it here again."
        )

    if plan.reply_to_unreadable:
        print(
            "The original asks for replies at a Reply-To address mailctl "
            "cannot read, so this reply goes to its From address instead."
        )

    print_from_and_copy(plan)

    answered = plan.send.answered

    print(
        f"Message {original.uid} will not be marked as answered: "
        f"{NO_MARK[answered.reason]}."
        if answered.reason
        else f"Message {original.uid} will be marked as answered."
    )

    print_caution(plan.sender.send_as)

    if plan.only_to_self:
        several = len(plan.send.recipients) > 1
        print(f"This reply goes only to your own address{'es' * several}.")

    print_recipients("reply", message)


# ----------------------------------------------------------------------------
def print_new_message(plan) -> None:
    """Print a new message in full, then what sending it will do."""
    print("New message:")
    print_outgoing(plan.message)

    if not plan.message.subject:
        print("The message has no subject.")

    print_from_and_copy(plan)
    print_caution(plan.sender.send_as)
    print_recipients("message", plan.message)


# ----------------------------------------------------------------------------
def print_fields(*fields: tuple[str, str]) -> None:
    """Print headers, except any that is empty."""
    for name, value in fields:
        if value:
            print(f"  {name + ':':<8} {safe_line(value)}")


# ----------------------------------------------------------------------------
def recipient_fields(message) -> tuple[tuple[str, str], ...]:
    """The To, Cc and Bcc of a message to be sent, each as one line."""
    return (
        ("To", ", ".join(map(str, message.to))),
        ("Cc", ", ".join(map(str, message.cc))),
        ("Bcc", ", ".join(map(str, message.bcc))),
    )


# ----------------------------------------------------------------------------
def print_outgoing(message) -> None:
    """Print the headers and the whole text of a message to be sent."""
    print_fields(
        ("From", str(message.sender or "")),
        *recipient_fields(message),
        ("Subject", message.subject),
        *((header.name, header.value) for header in message.headers),
    )

    print(f"\n{safe_text(message.body.rstrip())}\n")


# ----------------------------------------------------------------------------
def print_from_and_copy(plan, choose: bool = True) -> None:
    """Print what there is to know of the address a message is from, and
    where its copy will go. ``choose`` is whether the command takes --from."""
    if choose and len(plan.choices) > 1:
        print(
            "Addresses to choose from, with --from (your mail host may "
            "refuse some):"
        )

        for choice in plan.choices:
            print(f"  {describe_from_choice(choice)}")

    if not plan.sender.send_as.own:
        print(
            "Your mailbox's own address is still in the message: the mail "
            "host adds it to every message you send, in a header the "
            "recipient can read."
        )

    copy = plan.send.copy

    print(
        NO_COPY[copy.reason].format(folder=repr(safe_line(copy.folder)))
        if copy.reason
        else f"A copy will be kept in {safe_line(copy.folder)!r}."
    )

    if plan.message.bcc:
        print(
            "The message is sent without its Bcc line"
            + ("." if copy.reason else ", which only your copy has.")
        )

    if not plan.message.to and not plan.message.cc:
        print("The message has no To or Cc.")


# ----------------------------------------------------------------------------
def print_caution(sender) -> None:
    """Warn where the host's documentation speaks against sending as
    ``sender``. Never a refusal."""
    caution = SEND_AS_CAUTIONS.get(sender.says)

    if caution is not None:
        warn(
            f"your mail host may refuse {safe_line(str(sender.address))}: "
            f"its documentation says {caution}. You can still try; if it is "
            f"refused, nothing is sent. See {sender.reference}"
        )


# ----------------------------------------------------------------------------
def print_recipients(noun: str, message) -> None:
    """Print who a message goes to again, where there are several, and where
    answers go, where a header says: a long text has scrolled them away by
    the time of the question."""
    if len(message.recipients) > 1:
        print(f"The {noun} goes to:")
        print_fields(*recipient_fields(message))

    for header in message.headers:
        if header.name.lower() == "reply-to":
            print(f"Answers to the {noun} go to {safe_line(header.value)}.")


# ----------------------------------------------------------------------------
def describe_from_choice(choice) -> str:
    """An address, and why it is one to send from."""
    reasons = []

    if choice.header:
        reasons.append(
            f"the message was sent to it, by its {choice.header} header"
        )

    if choice.send_as.own:
        reasons.append("your mailbox's own")

    return (
        f"{safe_line(str(choice.send_as.address))} "
        f"({'; '.join(reasons) or 'in your send_as setting'})"
    )


# ----------------------------------------------------------------------------
def report_sent(sent: str, result, original, draft=None) -> None:
    """Say ``sent``, that the message was, then what became of its copy, of
    the mark on ``original``, the message it answers, if any, and of the
    ``draft`` it was, as the plan to remove it and the result. A failure of
    any is a warning, not a failure of the command, and its text opens by
    saying the message was sent. So is a draft that is still there, whatever
    the reason: it could be sent again.

    Neither stream's failing raises, or keeps the other from being written.
    """
    copy, answered = result.copy, result.answered
    done = [sent]
    failed = [
        error_text(part.error)
        for part in (copy, answered)
        if part.error is not None
    ]

    if copy.kept:
        done.append(f"Kept a copy in {safe_line(copy.folder)!r}.")

    if answered.marked:
        done.append(f"Marked message {original.uid} as answered.")

    if draft is not None:
        plan, removal = draft

        if removal.removed:
            done.append("Removed the draft.")

        elif left := json_output.draft_left(plan, removal):
            failed.append(left)

        else:
            done.append("The draft was already gone.")

    try:
        print("\n".join(done), flush=True)

    except OSError as exc:
        discard_output(sys.stdout)
        failed.append(
            f"the message was sent, but mailctl could not print what "
            f"followed: {exc.strerror or type(exc).__name__}. Do not send it "
            f"again."
        )

    try:
        for text in failed:
            warn(text)

    except OSError:
        discard_output(sys.stderr)


# ----------------------------------------------------------------------------
def send_failure(args, message: str, code: str | None) -> tuple[str, int]:
    """An error of a command that sends, with whether anything was sent,
    and the exit status that says the same."""
    text, sent = json_output.send_failure(message, code, args.sending)

    return text, 1 if sent is False else SEND_UNKNOWN


# What a plan says where no copy will be kept, by the plan's reason. The
# other two reasons cannot be met: the command always has a mail connection
# and always plans the copy.
NO_COPY = {
    utilities.send.NO_SENT_FOLDER: "No copy will be kept: the account has no "
    "folder for sent mail that mailctl knows of. Name one with the "
    "sent_folder setting.",
    utilities.send.SENT_FOLDER_MISSING: "No copy will be kept: the sent "
    "folder, {folder}, does not exist.",
    utilities.send.SENT_FOLDER_PARENT_ONLY: "No copy will be kept: the sent "
    "folder, {folder}, only holds other folders.",
}

# Why the original will not be marked, by the plan's reason; as above.
NO_MARK = {
    utilities.send.MARK_UNSUPPORTED: "the mail host cannot mark messages",
    utilities.send.ORIGINAL_UNKNOWN: "mailctl does not know where it is",
}

# What a host's documentation can say against sending as an address. It is
# never a reason to refuse: a server was seen to take what its host's
# documentation says it does not (#531 - send as an alias).
SEND_AS_CAUTIONS = {
    NEEDS_HOST_SETTING: "sending as another address on your domain needs a "
    "setting turned on at the host",
    NOT_ALLOWED: "a login may not send as an address on another domain",
}


# Rows 'senders' shows unless --top says otherwise; --top 0 shows every one.
DEFAULT_SENDERS_TOP = utilities.senders.DEFAULT_TOP

# How 'senders' names a row with no key, and the search flag, per grouping,
# that builds a filter for a row -- the domain one prefixed with '@'.
NO_SENDER_KEY = {
    "address": "(no address)",
    "domain": "(no domain)",
    "list-id": "(no list-id)",
}
SENDER_FILTER_FLAG = {
    "address": ("--from", ""),
    "domain": ("--from", "@"),
    "list-id": ("--list-id", ""),
}


# ----------------------------------------------------------------------------
def cmd_senders(args) -> int:
    """Count a folder's mail by sender, busiest first, with unread."""
    config = configure(args)
    criteria = criteria_from_args(args)

    with connect(config, args, rules=False, mail=True) as sessions:
        report = utilities.senders.count_senders(
            sessions,
            config.source_folder,
            criteria=criteria,
            by=args.by,
            top=args.top or None,
            minimum=args.minimum,
            max_messages=args.max_messages,
        )

    if args.json:
        return emit_json(args, json_output.sender_report(report))

    return print_senders(report)


# ----------------------------------------------------------------------------
def print_senders(report) -> int:
    """Print a sender report as a table, and how to filter one row."""
    folder = safe_line(report.folder)

    if not report.messages:
        print(f"No messages found in {folder!r}.")

        return 0

    print(
        f"{report.messages} message(s) in {folder!r}, {report.unread} "
        f"unread; {report.groups} group(s) by {report.by}, busiest first:"
    )
    print(f"{'Total':>7}  {'Unread':>7}  {'Unread%':>7}  Sender")

    for row in report.senders:
        label = row.key if row.key is not None else NO_SENDER_KEY[report.by]

        if row.name:
            label = f"{label} ({row.name})"

        print(
            f"{row.total:>7}  {row.unread:>7}  "
            f"{row.unread_percent:>6.0f}%  {clip(label, 70)}"
        )

    if len(report.senders) < report.groups:
        print(
            f"Showing {len(report.senders)} of {report.groups}; --top N "
            f"shows more (0 for every one), --min N hides the small ones."
        )

    example = next((row.key for row in report.senders if row.key), None)

    if example is not None:
        flag, prefix = SENDER_FILTER_FLAG[report.by]
        value = shlex.quote(safe_line(prefix + example))

        print(
            f"To build a filter for a row: mailctl mail search {flag} {value} "
            f"--build-filter"
        )

    return 0


# ############################################################################
# Argument parsing
# ############################################################################


# ----------------------------------------------------------------------------
def global_parser() -> "Parser":
    """Flags accepted both before and after the subcommand.

    ``--verbose mailctl filter add`` and ``mailctl filter add --verbose``
    should both work; people type the second. ``SUPPRESS`` is what makes
    that safe -- without it the subparser's default would overwrite a value
    already set by the top-level parser, so passing the flag first would
    silently do nothing.
    """
    parser = Parser(add_help=False)

    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=argparse.SUPPRESS,
        help="step-by-step progress",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=argparse.SUPPRESS,
        help="show a full traceback on failure (never prints credentials)",
    )

    return parser


# ----------------------------------------------------------------------------
def connection_parser(
    offer: engine.ProviderCapabilities, words: Wording
) -> "Parser":
    """Flags shared by every subcommand that connects to the server.

    The provider's own connection settings are offered only when ``offer``
    -- its declared capabilities -- names them, with the help it gives.
    """
    parser = Parser(add_help=False)

    def setting(name: str) -> dict:
        if name not in offer.settings:
            return {"help": argparse.SUPPRESS}

        return {"help": offer.settings[name]} if offer.settings[name] else {}

    group = parser.add_argument_group(CONNECTION)
    group.add_argument(
        "--provider",
        default=argparse.SUPPRESS,
        help="the mail host, by provider name; default mxroute",
    )
    group.add_argument("--host", **setting("host"))
    group.add_argument("--user", help="full email address (the username)")

    # One credential, given one way. Three equally explicit instructions
    # about where the password comes from have no natural ranking, so
    # argparse rejects a second one instead of the tool silently picking a
    # winner the user would have to know the order to predict.
    credential = group.add_mutually_exclusive_group()
    credential.add_argument(
        "--password-file",
        dest="password_file",
        metavar="PATH",
        help="file whose contents are the password; must be mode 0600 "
        "(or 0400) and on a Linux filesystem",
    )
    credential.add_argument(
        "--password-cmd",
        dest="password_cmd",
        help="command whose stdout is the password (e.g. 'pass show mail')",
    )
    credential.add_argument(
        "-p",
        "--password",
        help="the password itself; least safe -- visible in the process "
        "list and saved to shell history",
    )
    group.add_argument(
        "--env-file",
        dest="env_file",
        nargs="?",
        const=".env",
        default=argparse.SUPPRESS,
        metavar="PATH",
        help="read MAILCTL_* settings from a dotenv-style file (default "
        ".env in the current directory); they beat the environment and "
        "the config file, and lose to a flag. A file setting "
        "MAILCTL_PASSWORD must be mode 0600 (or 0400)",
    )
    group.add_argument("--imap-host", dest="imap_host", **setting("imap_host"))
    group.add_argument(
        "--imap-port", dest="imap_port", type=int, **setting("imap_port")
    )
    group.add_argument(
        "--sieve-port", dest="sieve_port", type=int, **setting("sieve_port")
    )
    group.add_argument(
        "--sieve-tls",
        dest="sieve_tls",
        choices=SIEVE_TLS_MODES,
        **setting("sieve_tls"),
    )
    group.add_argument("--smtp-host", dest="smtp_host", **setting("smtp_host"))
    group.add_argument(
        "--smtp-port", dest="smtp_port", type=int, **setting("smtp_port")
    )
    group.add_argument(
        "--backup-dir",
        dest="backup_dir",
        help="where filter set backups are written, both the automatic "
        "pre-upload one and 'mailctl filterset backup'; default "
        "$XDG_CONFIG_HOME/mailctl/backups",
    )
    group.add_argument(
        "--disable-extension",
        dest="disable_extension",
        action="append",
        metavar="NAME",
        help=f"never emit this {words.extension}, even if the server "
        "advertises it; repeatable, and replaces "
        "MAILCTL_DISABLED_EXTENSIONS / disabled_extensions for this run; "
        "'none' disables nothing. 'mailctl server test' lists the names"
        if offer.extensions
        else argparse.SUPPRESS,
    )

    return parser


# ----------------------------------------------------------------------------
def criteria_parser(
    dated_before: bool = True, combining: bool = True
) -> "Parser":
    """The criteria flags shared by add / apply / search / extend.

    ``dated_before`` False leaves out ``--before DATE``, for ``add``, whose
    ``--before RULE`` places the rule. A date filter is refused on ``add``
    anyway, so nothing is lost but the spelling. ``combining`` False leaves
    out ``--match`` and ``--compare``, for ``extend``: the saved filter has
    its own.
    """
    parser = Parser(add_help=False)

    group = parser.add_argument_group("criteria")
    group.add_argument(
        "--from", dest="from_addr", action="append", metavar="VALUE"
    )
    group.add_argument("--to", action="append", metavar="VALUE")
    group.add_argument("--cc", action="append", metavar="VALUE")
    group.add_argument("--subject", action="append", metavar="VALUE")
    group.add_argument(
        "--list-id", dest="list_id", action="append", metavar="VALUE"
    )
    group.add_argument(
        "--header",
        action="append",
        metavar="NAME=VALUE",
        help="match an arbitrary header; repeatable",
    )
    group.add_argument(
        "--body",
        action="append",
        metavar="TEXT",
        help="match text in the message body, always as a substring; "
        "repeatable",
    )
    group.add_argument(
        "--since",
        metavar="DATE",
        help="only mail received on or after DATE (YYYY-MM-DD). Like "
        "every date and state filter, ANDed with the other criteria, and "
        "for mail already delivered only: refused by 'filter add'",
    )

    if dated_before:
        group.add_argument(
            "--before",
            dest="received_before",
            metavar="DATE",
            help="only mail received before DATE (YYYY-MM-DD)",
        )

    group.add_argument(
        "--older-than",
        dest="older_than",
        metavar="AGE",
        help="only mail received more than AGE ago: days or weeks, as "
        "30d or 3w",
    )
    group.add_argument(
        "--unread", action="store_true", help="only unread mail"
    )
    group.add_argument(
        "--flagged", action="store_true", help="only flagged mail"
    )

    if not combining:
        parser.set_defaults(match=None, compare=None)

        return parser

    group.add_argument(
        "--match",
        choices=MATCH_MODES,
        help="combine criteria with OR (any) or AND (all); default any",
    )
    group.add_argument(
        "--compare",
        choices=COMPARE_OPS,
        help="comparison used for every criterion; default contains. "
        "Note that 'is' and 'matches' test the WHOLE header value, as a "
        "filter does -- so --compare matches --from "
        "'*@list.org' will not match 'Name <a@list.org>'; write "
        "'*@list.org*'",
    )

    return parser


# ----------------------------------------------------------------------------
def criteria_source_parser(
    offer: engine.ProviderCapabilities, document: bool = True
) -> "Parser":
    """The other two ways add and apply take criteria: a filter document,
    or a message to take them from. ``document`` False leaves out the
    first, for extend."""
    parser = Parser(add_help=False)

    if document:
        group = parser.add_argument_group(
            "criteria from a filter or a message"
        )
        group.add_argument(
            "--filter",
            dest="filter_file",
            metavar="FILE",
            help="read the criteria from a filter document, as 'mail search "
            "--build-filter --json' prints it; '-' reads standard input. "
            "Not with criteria flags or --like",
        )

    else:
        group = parser.add_argument_group("criteria from a message")
        parser.set_defaults(filter_file=None)

    group.add_argument(
        "--like",
        type=int,
        metavar="UID",
        help="pre-fill the criteria from this message in --folder; a "
        "criteria flag replaces what was derived for its header",
    )
    group.add_argument(
        "--derive",
        help="with --like, headers to derive from, comma separated "
        "(default: auto -- List-Id if present, else From)",
    )
    add_uidvalidity(group, offer, "the --like UID")

    return parser


# ----------------------------------------------------------------------------
def add_uidvalidity(
    parser, offer: engine.ProviderCapabilities, what: str, verb: str = "was"
):
    """Attach --uidvalidity, offered where the provider declares it."""
    parser.add_argument(
        "--uidvalidity",
        type=int,
        metavar="N",
        help=f"the UIDVALIDITY {what} {verb} listed under, as 'mail search' "
        f"shows it; if the folder's is now another, its UIDs have been "
        f"renumbered and the command is refused, using none of them"
        if offer.uidvalidity
        else argparse.SUPPRESS,
    )


# ----------------------------------------------------------------------------
def add_hidden_and_headers(parser, noun: str) -> None:
    """Attach --bcc and --header to a command that sends a ``noun``."""
    parser.add_argument(
        "--bcc",
        action="append",
        metavar="ADDRESS",
        help=f"who gets the {noun} without being named in it, given as for "
        "--to; the copy kept for you does name them",
    )
    parser.add_argument(
        "--header",
        dest="headers",
        action="append",
        metavar="NAME=VALUE",
        help=f"a header to add to the {noun}, such as "
        "'Organization=Example Ltd'; repeatable. A header that mailctl or a "
        "mail server writes, such as Date, is refused",
    )


# ----------------------------------------------------------------------------
def add_draft_uid(parser, offer: engine.ProviderCapabilities) -> None:
    """Attach the UID of a draft, and --uidvalidity for it."""
    parser.add_argument(
        "uid", type=int, help="the draft's UID in your drafts folder"
    )
    add_uidvalidity(parser, offer, "the UID")


# ----------------------------------------------------------------------------
def add_text_file(parser) -> None:
    """Attach --text, the text of a message to send."""
    parser.add_argument(
        "--text",
        dest="text_file",
        required=True,
        metavar="FILE|-",
        help="the file holding your text, or '-' to read it from standard "
        "input; if that is a pipe or a file, you cannot be asked to confirm, "
        "so add --yes or --dry-run",
    )


# ----------------------------------------------------------------------------
def require_like_for_uidvalidity(args) -> None:
    """Refuse --uidvalidity where there is no --like UID for it to check."""
    if getattr(args, "uidvalidity", None) is not None and args.like is None:
        raise MailctlError("--uidvalidity needs --like UID", code=ARGUMENTS)


# ----------------------------------------------------------------------------
def action_parser(
    offer: engine.ProviderCapabilities,
) -> "Parser":
    """The action flags shared by add / apply."""
    parser = Parser(add_help=False)

    group = parser.add_argument_group("actions")
    group.add_argument(
        "--move-to",
        dest="fileinto",
        metavar="FOLDER",
        help="move the message into FOLDER; with --keep, copy it there "
        "instead",
    )
    group.add_argument("--discard", action="store_true")
    group.add_argument(
        "--mark-read",
        dest="mark_read",
        action="store_true",
        help="add the \\Seen flag",
    )
    group.add_argument(
        "--flag",
        action="append",
        metavar="NAME",
        help="add a flag, e.g. '\\Flagged' or a custom keyword",
    )
    group.add_argument("--keep", action="store_true")
    # One or the other, never both: argparse refuses the pair, exit 2.
    stops = group.add_mutually_exclusive_group()
    stops.add_argument(
        "--stop",
        dest="stop",
        action="store_true",
        help="keep later filters from seeing the message (add the 'stop' "
        "action)"
        if offer.stop
        else argparse.SUPPRESS,
    )
    stops.add_argument(
        "--no-stop",
        dest="no_stop",
        action="store_true",
        help="let later filters run too (omit the 'stop' action)"
        if offer.stop
        else argparse.SUPPRESS,
    )
    group.add_argument(
        "--create-folder",
        dest="create_folder",
        action="store_true",
        help="create the target folder if it does not exist, and subscribe "
        "to it so mail clients show it"
        if offer.folder_visibility
        else "create the target folder if it does not exist",
    )
    group.add_argument(
        "--no-subscribe",
        dest="no_subscribe",
        action="store_true",
        help="with --create-folder, create the folder without subscribing "
        "to it. Webmail draws its folder tree from the subscription list, "
        "so the folder will receive mail and stay hidden -- which is the "
        "point for a high-volume list you want out of the inbox and out of "
        "the sidebar"
        if offer.folder_visibility
        else argparse.SUPPRESS,
    )

    # Accepted only so the failure is a clear explanation rather than an
    # argparse "unrecognized arguments" message.
    group.add_argument("--redirect", metavar="ADDRESS", help=argparse.SUPPRESS)
    group.add_argument("--notify", metavar="TARGET", help=argparse.SUPPRESS)
    group.add_argument("--vacation", metavar="TEXT", help=argparse.SUPPRESS)

    return parser


class FolderList(argparse.Action):
    """``filter apply --folder``, given once per folder: ``folders`` holds
    them all, and ``folder`` the first, the setting one ``--folder`` has
    always been."""

    # ------------------------------------------------------------------------
    def __call__(self, parser, namespace, values, option_string=None):
        namespace.folders = [*namespace.folders, values]
        namespace.folder = namespace.folders[0]


# ----------------------------------------------------------------------------
def safety_parser(
    dry_run: str = "show the diff and the affected messages; change nothing",
) -> "Parser":
    """Flags shared by every mutating subcommand; ``dry_run`` is what that
    flag's help says."""
    parser = Parser(add_help=False)

    group = parser.add_argument_group("safety")
    group.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help=dry_run,
    )
    group.add_argument(
        "--yes", action="store_true", help="skip confirmation prompts"
    )
    group.add_argument("--json", action="store_true", help=JSON_PLAN_HELP)

    return parser


# ----------------------------------------------------------------------------
def mail_safety_parser() -> "Parser":
    """Safety flags that only mean something for the existing-mail pass.

    Kept apart from ``safety_parser`` so a command that never touches mail
    -- ``add``, ``remove-rule`` -- does not advertise flags that would do
    nothing.
    """
    parser = Parser(add_help=False)

    group = parser.add_argument_group("existing mail")
    group.add_argument(
        "--move-threshold",
        dest="move_threshold",
        type=int,
        default=DEFAULT_MOVE_THRESHOLD,
        help=f"treat a move of more than N messages as a large operation "
        f"in the confirmation prompt (default {DEFAULT_MOVE_THRESHOLD})",
    )
    group.add_argument(
        "--max-messages",
        dest="max_messages",
        type=int,
        default=DEFAULT_MAX_MESSAGES,
        help=f"refuse the existing-mail pass if more than N messages match, "
        f"rather than processing a partial batch "
        f"(default {DEFAULT_MAX_MESSAGES})",
    )

    return parser


# ----------------------------------------------------------------------------
def build_parser(
    offer: engine.ProviderCapabilities | None = None,
    words: Wording | None = None,
) -> "Parser":
    """Construct the full argument parser.

    ``offer`` is the selected provider's declared capabilities
    (:func:`provider_offer`); what it does not declare is not offered --
    left out of help and usage, though still parsed, so that giving it
    anyway reaches the engine's refusal naming the provider rather than
    argparse's "unrecognized arguments". ``words`` is the same provider's
    wording, which only the help of its own options is written in. None is
    the default provider.
    """
    offer = offer or engine.capabilities_for(Config())
    words = words or utilities.reports.wording(Config())
    common = global_parser()
    connection = connection_parser(offer, words)
    criteria = criteria_parser()
    rule_criteria = criteria_parser(dated_before=False)
    sources = criteria_source_parser(offer)
    actions = action_parser(offer)
    safety = safety_parser()
    mail_safety = mail_safety_parser()

    parser = Parser(
        prog="mailctl",
        description="Read, sort, and filter the mail on your account.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=json_output.version_line(utilities.about.describe()),
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="step-by-step progress"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="show a full traceback on failure (never prints credentials)",
    )

    # Both are read ahead of the real parse (provider_offer), so they are
    # global and may come before the command (#243) or between its group
    # and its action (#265). A copy further in defaults to SUPPRESS, so it
    # does not overwrite a value given further out; given twice, the later
    # one wins, as for any option.
    settings_options(parser, lambda: levels[""].choices, default=None)

    # Commands are grouped, noun first: 'mailctl filter add' (#219). Each
    # level of the tree is a subparsers action, keyed by the path above it.
    levels = {"": parser.add_subparsers(dest="group", required=True)}
    offered_at: dict[str, list[tuple[str, bool | None]]] = {"": []}

    def branch(path: str, summary: str):
        """Add a group of commands under ``path``'s last word.

        Whether it is listed is decided once its commands are known: a
        group with none offered is hidden like an unoffered command.
        """
        above, _, name = path.rpartition(" ")
        group = levels[above].add_parser(
            name,
            parents=[common],
            help=summary,
            description=f"{summary[0].upper()}{summary[1:]}.",
        )
        offered_at[above].append((name, None))
        settings_options(group, lambda: levels[path].choices)
        levels[path] = group.add_subparsers(dest="action", required=True)
        offered_at[path] = []

    def command(path: str, offered: bool = True, **kwargs):
        """Add the command ``path``, listed in help only when offered.

        argparse lists a subcommand in help only when it is given
        ``help``, so an unoffered one is added without it and left out of
        the choices shown in usage.
        """
        above, _, name = path.rpartition(" ")

        if not offered:
            kwargs.pop("help", None)

        offered_at[above].append((name, offered))
        sub = levels[above].add_parser(name, **kwargs)
        reads_settings = connection in kwargs.get("parents", ())
        sub.set_defaults(command=path, reads_settings=reads_settings)

        # The actions, not the group: before 3.13 an exclusive group copied
        # from a parent lands outside its titled group.
        if reads_settings:
            sub.collapsed = connection._actions
            titled = next(
                group
                for group in sub._action_groups
                if group.title == CONNECTION
            )
            titled.description = CONNECTION_POINTER

        return sub

    branch(
        "mail", "find, read, send, reply to, mark, move, and delete messages"
    )

    search = command(
        "mail search",
        parents=[common, connection, criteria],
        help="list the newest messages in a folder",
        description="Find the messages in a folder that match the criteria, "
        "and list them newest first. With --like the criteria are built "
        "from a message, and --build-filter prints the filter they make "
        "instead of a listing. Each message is listed with its UID, which "
        "'mail view', 'mail reply', 'mail mark', 'mail move', 'mail delete', "
        "and --like take. Nothing is marked read, and nothing is changed.",
    )
    search.add_argument(
        "--folder", help=f"folder to list; {FOLDER_DEFAULT_HELP}"
    )
    search.add_argument(
        "--raw",
        metavar="QUERY",
        help="a query in the host's own search language instead of "
        "criteria flags, e.g. 'UNSEEN' or 'SINCE 1-Sep-2026'"
        if offer.raw_query
        else argparse.SUPPRESS,
    )
    search.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIST_LIMIT,
        help=f"show at most N messages; default {DEFAULT_LIST_LIMIT}",
    )
    search.add_argument(
        "--sort",
        choices=SORT_KEYS,
        help="list in this order instead of newest first: size (in bytes), "
        "sent (the Date header), or received (when the server took it in, "
        "the Received column); smallest or oldest first. --limit is taken "
        "after sorting",
    )
    search.add_argument(
        "--reverse",
        action="store_true",
        help="with --sort, largest or newest first",
    )
    search.add_argument(
        "--like",
        type=int,
        metavar="UID",
        help="pre-fill the criteria from this message in --folder; a "
        "criteria flag replaces what was derived for its header",
    )
    search.add_argument(
        "--derive",
        help="with --like, headers to derive from, comma separated "
        "(default: auto -- List-Id if present, else From)",
    )
    add_uidvalidity(search, offer, "the --like UID")
    search.add_argument(
        "--build-filter",
        action="store_true",
        help="print the filter the criteria make instead of searching; "
        "saves nothing",
    )
    search.add_argument(
        "--json",
        action="store_true",
        help="print the listing as a JSON document; with --build-filter, "
        "the filter document",
    )
    search.add_argument(
        "--uids-only",
        dest="uids_only",
        action="store_true",
        help="print only the listed messages' UIDs, one per line",
    )
    search.set_defaults(handler=cmd_search)

    view = command(
        "mail view",
        parents=[common, connection],
        help="show one message, without marking it read",
    )
    view.add_argument("uid", type=int, help="the message UID ('mail search')")
    view.add_argument(
        "--folder", help=f"folder holding it; {FOLDER_DEFAULT_HELP}"
    )
    add_uidvalidity(view, offer, "the UID")
    shape = view.add_mutually_exclusive_group()
    shape.add_argument(
        "--headers-only",
        dest="headers_only",
        action="store_true",
        help="print every header, and no body",
    )
    shape.add_argument(
        "--raw",
        action="store_true",
        help="print the full RFC 822 source: escaped on a terminal, the "
        "exact bytes into a pipe or file ('--raw > msg.eml')",
    )
    shape.add_argument("--json", action="store_true", help=JSON_HELP)
    view.set_defaults(handler=cmd_view)

    send = command(
        "mail send",
        offer.send,
        parents=[
            common,
            connection,
            safety_parser(
                "show the whole message and what sending it would do; send "
                "nothing"
            ),
        ],
        help="write a new message and send it",
        description="Send a new plain-text message, one that is not a reply "
        "('mail reply' sends those). The whole message is shown first, with "
        "the folder a copy will be kept in. Then --dry-run stops, or "
        "you are asked to confirm (--yes skips the question). The message is "
        "sent once and never tried again. Exit status 0 means it was sent, "
        "that you answered no, or that this was a dry run. After any other "
        "status, read the error before running it again: the message may "
        "have been sent.",
    )
    send.add_argument(
        "--to",
        action="append",
        metavar="ADDRESS",
        help="who it goes to: an address, with or without a name ('Ann Buyer "
        "<ann@example.com>'), or several separated by commas; repeatable; "
        "required unless --bcc is given",
    )
    send.add_argument(
        "--cc",
        action="append",
        metavar="ADDRESS",
        help="who gets a copy, given as for --to; everyone who gets the "
        "message sees these addresses",
    )
    add_hidden_and_headers(send, "message")
    send.add_argument(
        "--subject",
        required=True,
        help="the subject; '' sends the message without one",
    )
    add_text_file(send)
    send.add_argument(
        "--from",
        dest="sender",
        metavar="ADDRESS",
        help="the address to send from, without a display name; default: "
        "your mailbox's own",
    )
    send.set_defaults(handler=cmd_send, sending=NOTHING_SENT)

    reply = command(
        "mail reply",
        offer.send,
        parents=[
            common,
            connection,
            safety_parser(
                "show the whole reply and what sending it would do; send "
                "nothing"
            ),
        ],
        help="reply to a message",
        description="Send a reply to one message, by UID ('mail search' "
        "lists them), with the original quoted under your text. It goes to "
        "the original's Reply-To address, or else its From, unless --to "
        "names someone. The whole reply "
        "is shown first, with what else sending it will do: a copy is kept "
        "in the sent folder, and the original is marked as answered. Then "
        "--dry-run stops, or you are asked to confirm (--yes skips the "
        "question). The message is sent once and never tried again. Exit "
        "status 0 means it was sent, that you answered no, or that this was "
        "a dry run. After any other status, read the error before running it "
        "again: the reply may have been sent.",
    )
    reply.add_argument("uid", type=int, help="the message UID")
    reply.add_argument(
        "--folder", help=f"folder holding it; {FOLDER_DEFAULT_HELP}"
    )
    add_uidvalidity(reply, offer, "the UID")
    add_text_file(reply)
    sender = reply.add_mutually_exclusive_group()
    sender.add_argument(
        "--from",
        dest="sender",
        metavar="ADDRESS",
        help="the address to reply from, without a display name; default: "
        "your mailbox's own",
    )
    sender.add_argument(
        "--as-recipient",
        dest="as_recipient",
        action="store_true",
        help="reply from the address the message was sent to; refused where "
        "no header says which that was",
    )
    reply.add_argument(
        "--to",
        action="append",
        metavar="ADDRESS",
        help="who it goes to, instead of the original's Reply-To or From "
        "address: an address, with or without a name ('Ann Buyer "
        "<ann@example.com>'), or several separated by commas; repeatable",
    )
    copied = reply.add_mutually_exclusive_group()
    copied.add_argument(
        "--cc",
        action="append",
        metavar="ADDRESS",
        help="who gets a copy, given as for --to; everyone who gets the "
        "reply sees these addresses",
    )
    copied.add_argument(
        "--all",
        dest="to_all",
        action="store_true",
        help="send it to everyone else in the original's To and Cc too, in "
        "Cc, with or without --to, leaving out the addresses of yours "
        "mailctl knows of: your mailbox's own, those in send_as, and the one "
        "the message was sent to",
    )
    add_hidden_and_headers(reply, "reply")
    reply.add_argument(
        "--no-quote",
        dest="quote",
        action="store_false",
        help="do not add the quoted original: your text is the whole reply",
    )
    reply.set_defaults(handler=cmd_reply, sending=NOTHING_SENT)

    branch("mail draft", "save, show, send, and discard drafts")

    show = command(
        "mail draft show",
        offer.send,
        parents=[common, connection],
        help="show a draft, whichever mail program wrote it",
        description="Show one draft from your drafts folder: who it is from "
        "and to, its subject, its headers, its text, and which message it "
        "answers. It also names whatever the draft holds that mailctl cannot "
        "keep, such as attached files. Nothing is changed. 'mail search "
        "--folder' with your drafts folder lists the drafts; 'folder list' "
        "shows which folder that is.",
    )
    add_draft_uid(show, offer)
    show.add_argument("--json", action="store_true", help=JSON_HELP)
    show.set_defaults(handler=cmd_draft_show)

    save = command(
        "mail draft save",
        offer.send,
        parents=[common, connection],
        help="save a message to finish later, or save a draft again",
        description="Save a message in your drafts folder, where your other "
        "mail programs see it, without sending it. Every option may be left "
        "out, but a draft needs a text, a subject, or somebody to go to. "
        "With --replace the draft takes the place of an earlier one: each "
        "option you leave out keeps what the earlier one has, and that one "
        "is removed once the new one is safely saved. An earlier draft that "
        "holds something mailctl cannot keep, such as an attached file, or "
        "that is not marked as a draft, is not removed. This command does not "
        "ask to confirm.",
    )
    save.add_argument(
        "--to",
        action="append",
        metavar="ADDRESS",
        help="who it goes to: an address, with or without a name ('Ann Buyer "
        "<ann@example.com>'), or several separated by commas; repeatable",
    )
    save.add_argument(
        "--cc",
        action="append",
        metavar="ADDRESS",
        help="who gets a copy, given as for --to",
    )
    save.add_argument(
        "--bcc",
        action="append",
        metavar="ADDRESS",
        help="who gets it without being named in it, given as for --to; the "
        "draft does name them",
    )
    save.add_argument(
        "--header",
        dest="headers",
        action="append",
        metavar="NAME=VALUE",
        help="a header to add, as for 'mail send'; repeatable",
    )
    save.add_argument("--subject", help="the subject")
    save.add_argument(
        "--text",
        dest="text_file",
        metavar="FILE|-",
        help="the file holding your text, or '-' to read it from standard "
        "input",
    )
    save.add_argument(
        "--from",
        dest="sender",
        metavar="ADDRESS",
        help="the address to send from, without a display name; default: "
        "your mailbox's own",
    )
    about = save.add_mutually_exclusive_group()
    about.add_argument(
        "--replace",
        dest="replaces",
        type=int,
        metavar="UID",
        help="the earlier draft this one takes the place of",
    )
    about.add_argument(
        "--answers",
        type=int,
        metavar="UID",
        help="the message in --folder this is a reply to: it goes to that "
        "message's sender and has its subject unless --to and --subject say "
        "otherwise; the original is not quoted",
    )
    save.add_argument(
        "--folder",
        help=f"folder holding the --answers message; {FOLDER_DEFAULT_HELP}",
    )
    add_uidvalidity(save, offer, "the --replace or --answers UID")
    save.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="show the whole draft and what saving it would do; change "
        "nothing",
    )
    save.add_argument("--json", action="store_true", help=JSON_PLAN_HELP)
    save.set_defaults(handler=cmd_draft_save)

    send_draft = command(
        "mail draft send",
        offer.send,
        parents=[
            common,
            connection,
            safety_parser(
                "show the whole message and what sending it would do; send "
                "nothing"
            ),
        ],
        help="send a draft, and remove it once a copy is kept",
        description="Send a draft as it is stored; 'mail draft save "
        "--replace' changes it first. The whole message is shown first, with "
        "what else sending it will do: a copy is kept in the sent folder, "
        "the message it answers, if any, is marked as answered, and the "
        "draft is removed once its copy is in the sent folder. If the draft "
        "will stay, you are told why. Then --dry-run stops, or you are "
        "asked to confirm (--yes skips the question). A draft with attached "
        "files, or with an address or a character mailctl cannot read, is "
        "refused, and so is one that is in the sent folder already. The "
        "message is sent once and never tried again. Exit status 0 means it "
        "was sent, that you answered no, or that this was a dry run. After "
        "any other status, read the error before running it again: the "
        "message may have been sent.",
    )
    add_draft_uid(send_draft, offer)
    send_draft.set_defaults(handler=cmd_draft_send, sending=NOTHING_SENT)

    discard = command(
        "mail draft discard",
        offer.send,
        parents=[
            common,
            connection,
            safety_parser("show the draft; change nothing"),
        ],
        help="delete a draft for good",
        description="Delete one draft from your drafts folder for good, "
        "whatever it holds. The draft is shown first, then --dry-run stops, "
        "or you are asked to confirm (--yes skips the question). To move it "
        "to the trash folder instead, use 'mail delete' with --folder.",
    )
    add_draft_uid(discard, offer)
    discard.set_defaults(handler=cmd_draft_discard)

    mark = command(
        "mail mark",
        offer.mark,
        parents=[common, connection, safety],
        help="mark messages read or unread, flagged, or with keywords",
        description="Set or clear the read flag, the flagged flag, and named "
        "keywords on messages, by UID ('mail search' lists them). Several may "
        "be given at once, such as --read --flag. What each message has now "
        "and what would change is shown first, then --dry-run stops, or you "
        "are asked to confirm (--yes skips the question). A UID the folder "
        "does not hold refuses the whole command, naming it; nothing is "
        "marked. 'mail view' never marks anything read; this is how to.",
    )
    mark.add_argument(
        "uids", nargs="+", type=int, metavar="UID", help="the message UIDs"
    )
    mark.add_argument(
        "--folder", help=f"folder holding them; {FOLDER_DEFAULT_HELP}"
    )
    add_uidvalidity(mark, offer, "the UIDs", verb="were")
    seen = mark.add_mutually_exclusive_group()
    seen.add_argument(
        "--read",
        dest="read",
        action="store_const",
        const=True,
        help="mark them read (set \\Seen)",
    )
    seen.add_argument(
        "--unread",
        dest="read",
        action="store_const",
        const=False,
        help="mark them unread (clear \\Seen)",
    )
    flagged = mark.add_mutually_exclusive_group()
    flagged.add_argument(
        "--flag",
        dest="flagged",
        action="store_const",
        const=True,
        help="flag them (set \\Flagged)",
    )
    flagged.add_argument(
        "--unflag",
        dest="flagged",
        action="store_const",
        const=False,
        help="unflag them (clear \\Flagged)",
    )
    mark.add_argument(
        "--keyword",
        dest="keywords",
        action="append",
        default=[],
        metavar="K",
        help="set keyword K, one word such as $Important; repeatable",
    )
    mark.add_argument(
        "--no-keyword",
        dest="no_keywords",
        action="append",
        default=[],
        metavar="K",
        help="clear keyword K; repeatable",
    )
    mark.set_defaults(handler=cmd_mark)

    move = command(
        "mail move",
        parents=[common, connection, safety],
        help="move messages into another folder",
        description="Move messages, by UID ('mail search' lists them), "
        "from --folder into FOLDER, which must exist and comes right after "
        "the UIDs. The messages are shown first, then --dry-run stops, or "
        "you are asked to confirm (--yes skips the question). A UID the "
        "folder does not hold refuses the whole command, naming it; nothing "
        "is moved. A move can be undone by moving the messages back; each "
        "has a new UID in FOLDER.",
    )
    move.add_argument(
        "uids", nargs="+", type=int, metavar="UID", help="the message UIDs"
    )
    move.add_argument("destination", metavar="FOLDER", help="where they go")
    move.add_argument(
        "--folder", help=f"folder holding them; {FOLDER_DEFAULT_HELP}"
    )
    add_uidvalidity(move, offer, "the UIDs", verb="were")
    move.add_argument(
        "--max-messages",
        dest="max_messages",
        type=int,
        default=DEFAULT_MAX_MESSAGES,
        help=f"refuse to move more than N messages at once "
        f"(default {DEFAULT_MAX_MESSAGES})",
    )
    move.set_defaults(handler=cmd_move)

    delete = command(
        "mail delete",
        parents=[common, connection, safety],
        help="delete messages: to the trash folder, or for good",
        description="Delete messages, by UID ('mail search' lists them), "
        "from --folder. They are moved to the trash folder: the one the "
        "server marks as holding deleted mail, else the one trash_folder "
        "names. --discard, or deleting from the trash folder itself, "
        "removes them from the server instead, which cannot be undone. "
        "The messages are shown first, then --dry-run stops, or "
        "you are asked to confirm (--yes skips the question). A UID the "
        "folder does not hold refuses the whole command, naming it; "
        "nothing is deleted.",
    )
    delete.add_argument(
        "uids", nargs="+", type=int, metavar="UID", help="the message UIDs"
    )
    delete.add_argument(
        "--folder", help=f"folder holding them; {FOLDER_DEFAULT_HELP}"
    )
    add_uidvalidity(delete, offer, "the UIDs", verb="were")
    how = delete.add_mutually_exclusive_group()
    how.add_argument(
        "--discard",
        dest="discard",
        action="store_const",
        const=True,
        help="delete them for good, not to the trash folder",
    )
    how.add_argument(
        "--trash",
        dest="discard",
        action="store_const",
        const=False,
        help="move them to the trash folder, the default unless "
        "delete_mode is discard",
    )
    delete.add_argument(
        "--max-messages",
        dest="max_messages",
        type=int,
        default=DEFAULT_MAX_MESSAGES,
        help=f"refuse to delete more than N messages at once "
        f"(default {DEFAULT_MAX_MESSAGES})",
    )
    delete.set_defaults(handler=cmd_delete)

    senders = command(
        "mail senders",
        parents=[common, connection, criteria],
        help="count a folder's mail by sender, with how much is unread",
        description="Count the mail in a folder by sender -- the address, "
        "its domain, or the mailing list -- busiest first, with how many "
        "are unread: the mail worth a filter. Takes the same criteria "
        "flags as 'mail search', such as --since or --unread. Nothing is "
        "marked read, and nothing is changed.",
    )
    senders.add_argument(
        "--folder", help=f"folder to count; {FOLDER_DEFAULT_HELP}"
    )
    senders.add_argument(
        "--by",
        choices=utilities.senders.GROUPINGS,
        default="address",
        help="count by sender address, its domain, or the List-Id header; "
        "default address",
    )
    senders.add_argument(
        "--top",
        type=int,
        default=DEFAULT_SENDERS_TOP,
        metavar="N",
        help=f"show the N busiest; 0 shows every one. Default "
        f"{DEFAULT_SENDERS_TOP}",
    )
    senders.add_argument(
        "--min",
        dest="minimum",
        type=int,
        default=1,
        metavar="N",
        help="leave out any that sent fewer than N messages; default 1",
    )
    senders.add_argument(
        "--max-messages",
        dest="max_messages",
        type=int,
        default=utilities.senders.DEFAULT_MAX_MESSAGES,
        metavar="N",
        help=f"refuse, reading no header, if the search finds more than "
        f"N messages, rather than counting some of them (default "
        f"{utilities.senders.DEFAULT_MAX_MESSAGES})",
    )
    senders.add_argument("--json", action="store_true", help=JSON_HELP)
    senders.set_defaults(handler=cmd_senders)

    branch(
        "folder",
        "list, create, rename, and subscribe to folders"
        if offer.folder_visibility
        else "list, create, and rename folders",
    )

    counted = (
        ", and with --counts how many messages each holds"
        if offer.folder_counts
        else ""
    )
    folders = command(
        "folder list",
        parents=[common, connection],
        help="list the folders",
        description=f"List the folders on the account{counted}. Nothing is "
        "changed.",
    )
    folders.add_argument(
        "--counts",
        action="store_true",
        help="show each folder's total and unread messages, and its size "
        "where the server reports it, from one request"
        if offer.folder_counts
        else argparse.SUPPRESS,
    )
    folders.add_argument("--json", action="store_true", help=JSON_HELP)
    folders.set_defaults(handler=cmd_folders)

    create_folder = command(
        "folder create",
        parents=[common, connection, safety],
        help="create a folder, and subscribe to it"
        if offer.folder_visibility
        else "create a folder",
        description=(
            "Create a folder and subscribe to it, so webmail shows it."
            if offer.folder_visibility
            else "Create a folder."
        )
        + " The folder name is normalized like every other: "
        "'Lists/GitHub' and 'INBOX.Lists.GitHub' name the same folder, and "
        "a new one goes where the server says new folders belong. What "
        "would be created is shown first, and you are asked to confirm. A "
        "folder that already exists is left as it is; one that differs "
        "from an existing folder only in case is refused.",
    )
    create_folder.add_argument("folder", metavar="NAME")
    create_folder.add_argument(
        "--no-subscribe",
        dest="subscribe",
        action="store_false",
        help="create the folder without subscribing to it; webmail will not "
        "show it until 'mailctl folder subscribe NAME'"
        if offer.folder_visibility
        else argparse.SUPPRESS,
    )
    create_folder.set_defaults(handler=cmd_create_folder)

    rename_folder = command(
        "folder rename",
        parents=[common, connection, safety],
        help="rename a folder, and repoint the filters that file into it",
        description="Rename a folder, together with every folder under it, "
        "and repoint every filter in the active filter set that files into "
        "any of them. "
        + (
            "A rename on the server leaves subscriptions behind, so each "
            "moved folder that was subscribed is subscribed under its new "
            "name, and the old name is dropped from the list. "
            if offer.folder_visibility
            else ""
        )
        + "Only the folder "
        "names in the filters change; every other byte of the filter set is "
        "kept. What would change is shown first and you are asked to "
        "confirm; the new filter set is backed up and checked by the server "
        "before the folder is touched, and afterwards the account is read "
        "back to check that everything landed. INBOX cannot be renamed, and "
        "NEW must not exist yet.",
    )
    rename_folder.add_argument("old", metavar="OLD")
    rename_folder.add_argument("new", metavar="NEW")
    rename_folder.set_defaults(handler=cmd_rename_folder)

    for name, summary in (
        ("folder subscribe", "show a folder in webmail"),
        (
            "folder unsubscribe",
            "hide a folder from webmail; it keeps its mail",
        ),
    ):
        toggle = command(
            name,
            offer.folder_visibility,
            parents=[common, connection],
            help=summary,
            description=f"{summary[0].upper()}{summary[1:]}. Webmail draws "
            "its folder tree from the subscription list, so this is "
            "what decides whether a folder is visible there. The folder "
            "name is normalized like every other: 'Lists/GitHub' and "
            "'INBOX.Lists.GitHub' name the same folder.",
        )
        toggle.add_argument("folder", metavar="FOLDER")
        toggle.add_argument(
            "--dry-run",
            dest="dry_run",
            action="store_true",
            help="say what would change; change nothing",
        )
        toggle.add_argument("--json", action="store_true", help=JSON_PLAN_HELP)
        toggle.set_defaults(handler=cmd_subscribe)

    branch(
        "filter",
        "save filters, and apply them to mail already delivered",
    )

    rules = command(
        "filter list",
        parents=[common, connection],
        help="show the filters in order, and which cannot fire",
        description="List the active filter set's filters in the order the "
        "server evaluates them, marking which carry 'stop' and which are "
        "disabled, then report any filter an earlier one makes unreachable. "
        "A '!' finding is decided; a '?' is a suspicion worth checking. "
        "Nothing is changed.",
    )
    rules.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one",
    )
    rules.add_argument("--json", action="store_true", help=JSON_HELP)
    rules.set_defaults(handler=cmd_rules)

    add = command(
        "filter add",
        parents=[common, connection, rule_criteria, sources, actions],
        help="save a filter; mail already delivered is left alone",
        description="Save a filter into the active filter set, merged with "
        "the filters already there. The diff is shown, the filter set is "
        "backed up, and the new one uploaded. Only new mail is filtered by "
        "it; 'mailctl filter apply' with the same criteria acts on mail "
        "already delivered.",
    )
    add.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="show the diff; upload nothing",
    )
    add.add_argument("--json", action="store_true", help=JSON_PLAN_HELP)
    _add_rule_flags(add, offer)
    add.set_defaults(handler=cmd_add)

    apply_cmd = command(
        "filter apply",
        parents=[
            common,
            connection,
            criteria,
            sources,
            actions,
            safety,
            mail_safety,
        ],
        help="act on mail already delivered",
        description="Act on the mail already in a folder as a filter would: "
        "the messages that match the criteria are found and shown, then "
        "--dry-run stops, or you are asked to confirm (--yes skips the "
        "question). No filter is saved; 'mailctl filter add' with the same "
        "criteria saves one for new mail. More matches than --max-messages "
        "refuse the whole pass, and nothing is changed.",
    )
    apply_cmd.add_argument(
        "--folder",
        action=FolderList,
        metavar="FOLDER",
        help=f"source folder, given again for each one more; "
        f"{FOLDER_DEFAULT_HELP}",
    )
    apply_cmd.add_argument(
        "--name",
        metavar="FILTER",
        help="apply the saved filter FILTER: its criteria and actions as "
        "they stand on the server when this runs. Not with criteria or "
        "action flags",
    )
    apply_cmd.add_argument(
        "--all-folders",
        dest="all_folders",
        action="store_true",
        help="read every folder but the destination and those holding "
        "deleted, junk, or draft mail, as the server marks them or "
        "trash_folder, junk_folder, and drafts_folder name them",
    )
    apply_cmd.add_argument("--delimiter", help=argparse.SUPPRESS)
    apply_cmd.set_defaults(handler=cmd_apply, no_imap=False, folders=[])

    remove = command(
        "filter remove",
        parents=[common, connection, safety],
        help="remove a named filter from the active filter set",
    )
    remove.add_argument("rule_name", metavar="NAME")
    remove.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one",
    )
    remove.add_argument("--activate", action="store_true", help=ACTIVATE_HELP)
    remove.set_defaults(handler=cmd_remove_rule)

    move = command(
        "filter move",
        offer.ordering,
        parents=[common, connection, safety],
        help="move a named filter to a new position, unchanged",
        description="Reorder one filter without restating it: only its "
        "position changes. The server runs filters in order and "
        "'stop' ends the run, so the move is judged where the filter lands "
        "-- what would stop it running, and what it would now stop -- "
        "before the diff is shown. The filter set is backed up first and you "
        "are asked to confirm.",
    )
    move.add_argument("rule_name", metavar="NAME")
    move.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one",
    )
    move.add_argument("--activate", action="store_true", help=ACTIVATE_HELP)

    where = move.add_argument_group("position").add_mutually_exclusive_group(
        required=True
    )
    where.add_argument(
        "--first",
        dest="place_first",
        action="store_true",
        help="before every other filter",
    )
    where.add_argument(
        "--last",
        dest="place_last",
        action="store_true",
        help="after every other filter",
    )
    where.add_argument(
        "--before",
        dest="place_before",
        metavar="OTHER",
        help="immediately before the filter named OTHER",
    )
    where.add_argument(
        "--after",
        dest="place_after",
        metavar="OTHER",
        help="immediately after the filter named OTHER",
    )
    move.set_defaults(handler=cmd_move_rule)

    extend = command(
        "filter extend",
        parents=[
            common,
            connection,
            criteria_parser(dated_before=False, combining=False),
            criteria_source_parser(offer, document=False),
        ],
        help="add a match to a saved filter, unchanged otherwise",
        description="Add matches to one saved filter, from a message with "
        "--like or given outright. Its name, its position, and what it does "
        "stay as they are, and so does every other filter. How its matches "
        "are combined and compared is the filter's own, so there is no "
        "--match or --compare here; 'mailctl filter add --replace' changes "
        "those. A filter that has a single match and is saved as needing "
        "every match is changed to need any one. The diff is shown, the "
        "filter set is backed up, and the new one uploaded; you are not "
        "asked to confirm. Mail already delivered is left alone.",
    )
    extend.add_argument("rule_name", metavar="NAME")
    extend.add_argument(
        "--folder",
        help=f"with --like, the folder holding the message; "
        f"{FOLDER_DEFAULT_HELP}",
    )
    extend.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one"
        if offer.rule_sets
        else argparse.SUPPRESS,
    )
    extend.add_argument(
        "--activate",
        action="store_true",
        help=ACTIVATE_HELP if offer.rule_sets else argparse.SUPPRESS,
    )
    extend.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="show the diff; upload nothing",
    )
    extend.add_argument("--json", action="store_true", help=JSON_PLAN_HELP)
    extend.set_defaults(handler=cmd_extend)

    rename = command(
        "filter rename",
        offer.rename,
        parents=[common, connection, safety],
        help="give a named filter a new name, unchanged otherwise",
        description="Change one filter's name and nothing else: its "
        "conditions, its actions, its position, and whether it is "
        "disabled stay as they are, and so does every other filter. NEW "
        "must not be empty or already another filter's name. The filter set "
        "is backed up first and you are asked to confirm.",
    )
    rename.add_argument("rule_name", metavar="OLD")
    rename.add_argument("new_name", metavar="NEW")
    rename.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one",
    )
    rename.add_argument("--activate", action="store_true", help=ACTIVATE_HELP)
    rename.set_defaults(handler=cmd_rename_rule)

    for enable, name in ((True, "filter enable"), (False, "filter disable")):
        verb = "enable" if enable else "disable"
        switch = command(
            name,
            offer.disable,
            parents=[common, connection, safety],
            help=f"{verb} a named filter, keeping it in the filter set",
            description=f"Switch one filter {'on' if enable else 'off'} "
            "without removing it. A disabled filter stays in the filter set, "
            "marked as disabled, and does nothing until it is enabled. The "
            "filter set is backed up first and you "
            "are asked to confirm.",
        )
        switch.add_argument("rule_name", metavar="NAME")
        switch.add_argument(
            "--filterset",
            dest="script",
            metavar="NAME",
            help="filter set name; default the active one",
        )
        switch.add_argument(
            "--activate", action="store_true", help=ACTIVATE_HELP
        )
        switch.set_defaults(handler=cmd_switch_rule, enable=enable)

    optimize = command(
        "filter optimize",
        offer.ordering,
        parents=[common, connection, safety],
        help="propose a better order for the filters, and merge duplicates",
        description="Read the active filter set's filters and propose a "
        "better arrangement: remove a filter that can never run and would "
        "only repeat an earlier filter, move a specific filter ahead of a "
        "broader one that starves it, and merge consecutive filters that "
        "test the same header the same way with the same actions into one "
        "filter with a key list. Only what the filters' own conditions "
        "decide is changed; anything less certain is reported and left "
        "alone, and disabled filters are never moved, merged, or removed. "
        "The filter set stays a flat list of filters. It is backed up first "
        "and you are asked to confirm.",
    )
    optimize.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one",
    )
    optimize.add_argument(
        "--activate", action="store_true", help=ACTIVATE_HELP
    )
    optimize.add_argument(
        "--skip",
        action="append",
        default=[],
        choices=utilities.optimize.KINDS,
        metavar="KIND",
        help="do not propose this kind of change: redundant, reorder, or "
        "merge; repeatable",
    )
    optimize.set_defaults(handler=cmd_optimize_rules)

    # Offered only where the host stores several rule sets, as decided on
    # #219; hidden, each still parses and runs.
    branch(
        "filterset",
        "list, show, back up, restore, and activate sets of filters",
    )

    listing = command(
        "filterset list",
        offer.rule_sets,
        parents=[common, connection],
        help="list the filter sets",
    )
    listing.add_argument("--json", action="store_true", help=JSON_HELP)
    listing.set_defaults(handler=cmd_list)

    show = command(
        "filterset show",
        offer.rule_sets,
        parents=[common, connection],
        help="print a filter set",
    )
    show.add_argument(
        "name", nargs="?", help="filter set name; default the active one"
    )
    show.set_defaults(handler=cmd_show)

    backup = command(
        "filterset backup",
        offer.rule_sets,
        parents=[common, connection],
        help="save the active filter set to a file",
        description="Save the active filter set to a file, byte for "
        "byte as the server has it -- no banner lines, nothing reformatted "
        "(which is what 'mailctl filterset show' adds, and why it is not a "
        "backup). The file is written mode 0600, in a directory created 0700 "
        "if it was not there. Nothing on the server is touched. 'mailctl "
        "filterset restore FILE' puts a backup back.",
    )
    backup.add_argument(
        "--output",
        "-o",
        metavar="PATH",
        help="where to write it. A PATH ending in '/', or naming a "
        "directory that already exists, means 'put the default filename "
        "in here'; anything else is the exact file to write. Default: "
        "the backup directory (--backup-dir), named after the filter set "
        "and the UTC time",
    )
    backup.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="report the file that would be written; write nothing",
    )
    backup.set_defaults(handler=cmd_backup)

    backups = command(
        "filterset backups",
        offer.rule_sets,
        parents=[common, connection],
        help="list the backups in the backup directory, newest first",
        description="List the filter set backups in the backup directory "
        "(--backup-dir), newest first: when each was taken, the filter set "
        "it was taken of, how many filters it holds, and its file, which "
        "'mailctl filterset restore FILE' takes. Connects to nothing.",
    )
    backups.add_argument("--json", action="store_true", help=JSON_HELP)
    backups.set_defaults(handler=cmd_backups)

    restore = command(
        "filterset restore",
        offer.rule_sets,
        parents=[common, connection, safety],
        help="upload a backup file over the active filter set, or --filterset",
        description="Replace the active filter set -- or the one "
        "--filterset names -- with a backup file, "
        "byte for byte. The difference between the file and what the "
        "server has now is shown first, the current filter set is backed up "
        "before anything is sent, the server checks the file, and you are "
        "asked to confirm. No other stored filter set is touched. Unlike "
        "every other change mailctl makes, this REPLACES the filter set "
        "rather than merging into it -- any filter "
        "added since the backup was taken is removed, which the diff "
        "shows.",
    )
    restore.add_argument(
        "file",
        metavar="FILE",
        help="a file written by 'mailctl filterset backup'",
    )
    restore.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help="filter set name; default the active one",
    )
    restore.add_argument("--activate", action="store_true", help=ACTIVATE_HELP)
    restore.add_argument(
        "--allow-empty",
        dest="allow_empty",
        action="store_true",
        help="restore a FILE that is empty, which removes every filter; "
        "refused without this",
    )
    restore.set_defaults(handler=cmd_restore)

    activate = command(
        "filterset activate",
        offer.rule_sets,
        parents=[common, connection, safety],
        help="make a filter set the active one",
        description="Make the stored filter set NAME the one the server "
        "runs on new mail. Only one runs at a time, so the one active now "
        "stops running; it is kept as it is, and backed up before the "
        "switch. Nothing is uploaded and no filter set's text changes. "
        "You are asked to confirm.",
    )
    activate.add_argument(
        "name",
        metavar="NAME",
        help="the filter set to run; 'mailctl filterset list' lists them",
    )
    activate.set_defaults(handler=cmd_activate)

    deactivate = command(
        "filterset deactivate",
        offer.rule_sets,
        parents=[common, connection, safety],
        help="leave no filter set active, so no filter runs on new mail",
        description="Stop the active filter set running, leaving the "
        "account with none active: no filter runs on new mail until "
        "'mailctl filterset activate NAME' makes one active again. The "
        "filter set is kept as it is, and backed up first. You are asked "
        "to confirm.",
    )
    deactivate.set_defaults(handler=cmd_deactivate)

    branch(
        "server",
        "check the servers, and what they report",
    )

    test = command(
        "server test",
        parents=[common, connection],
        help="check reachability, change nothing",
    )
    test.set_defaults(handler=cmd_test)

    probe = command(
        "server probe",
        parents=[common, connection],
        help="print what the servers say about themselves, change nothing",
        description="Print, dated, everything a provider record's Observed "
        "tier needs: where each half connects, each server's identity and "
        "its full capability list (and whether that list was read before "
        "or after login), the active script, the folder delimiter, and "
        "the namespaces. Lists are sorted, so two probes of an unchanged "
        "server differ only in the time. Nothing is changed, and no "
        "credential is printed.",
    )
    shape = probe.add_mutually_exclusive_group()
    shape.add_argument(
        "--json",
        action="store_true",
        help="print it as a versioned JSON document, for storing and "
        "comparing",
    )
    shape.add_argument(
        "--report",
        action="store_true",
        help="where a server is one mailctl does not recognise, print a "
        "redacted issue body to report it: no address, host, folder or "
        "script name, or credential. Nothing is sent",
    )
    probe.set_defaults(handler=cmd_probe)

    branch(
        "server baseline",
        "save, show, or check a record of what the servers say",
    )

    save_baseline = command(
        "server baseline save",
        parents=[common, connection],
        help="record what the servers say now, to compare against later",
        description="Probe both servers, as 'mailctl server probe' does, and "
        "save the result as this host's baseline: "
        "$XDG_CONFIG_HOME/mailctl/baselines/<host>.json, written mode 0600 "
        "in a directory created 0700. What describes the server is kept "
        "once per host; the active script is kept per account. The first "
        "save just writes it. Replacing one shows what changed and the "
        "file's diff, then asks. Only this local file is written; nothing "
        "on the server is changed, and no credential is stored.",
    )
    save_baseline.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="show what would be saved; write nothing",
    )
    save_baseline.add_argument(
        "--yes", action="store_true", help="skip the confirmation prompt"
    )
    save_baseline.set_defaults(handler=cmd_save_baseline)

    show_baseline = command(
        "server baseline show",
        parents=[common, connection],
        help="print the saved baseline for this host",
        description="Print the baseline 'mailctl server baseline save' saved "
        "for the configured host, as 'mailctl server probe' lays out a probe. "
        "The server is not contacted.",
    )
    show_baseline.add_argument(
        "--json", action="store_true", help="print the file as it is stored"
    )
    show_baseline.set_defaults(handler=cmd_show_baseline)

    check_baseline = command(
        "server baseline check",
        parents=[common, connection],
        help="report what has changed on the servers since the baseline",
        description="Probe both servers and compare what they say with the "
        "saved baseline, saying what each difference means for this "
        "account. Serious (!): an extension the active script requires is "
        "gone; the folder delimiter or the personal namespace changed; an "
        "IMAP capability mailctl behaves differently without came or went; "
        "the active script is another one. Everything else is "
        "informational. Nothing is refused and nothing is changed.",
        epilog=f"Exit status: 0 no drift, {DRIFT_INFO_EXIT} informational "
        f"drift only, {DRIFT_SERIOUS_EXIT} serious drift, 1 on a failure "
        f"(no baseline saved, one that cannot be read, no connection).",
    )
    check_baseline.add_argument(
        "--json",
        action="store_true",
        help="print the report as a versioned JSON document",
    )
    check_baseline.set_defaults(handler=cmd_check_baseline)

    branch("config", "check the settings, and move them from the old name")

    config_test = command(
        "config test",
        parents=[common, connection],
        help="check the settings work, change nothing",
        description="Show the settings and where each came from, connect "
        "to the mail server and show what it reports, and say whether the "
        "filter server connected. The same checks as 'mailctl server "
        "test', without its detail on filters and the servers. Nothing is "
        "changed.",
    )
    config_test.set_defaults(handler=cmd_config_test)

    migrate = command(
        "config migrate",
        parents=[common],
        help="move config and backups from the old mxfilter directory",
        description="Move everything in the config directory the tool used "
        "under its old name ($XDG_CONFIG_HOME/mxfilter) into the one it "
        "reads now ($XDG_CONFIG_HOME/mailctl): config.toml, the filter set "
        "backups, and anything else there. Files are moved, not copied, so "
        "each keeps its mode. Nothing already at the destination is "
        "overwritten -- any clash and nothing moves. A password_file or "
        "backup_dir in config.toml that points inside the old directory is "
        "pointed at the new one. The server is not contacted.",
    )
    migrate.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="list what would move; move nothing",
    )
    migrate.add_argument(
        "--yes", action="store_true", help="skip the confirmation prompt"
    )
    migrate.set_defaults(handler=cmd_migrate_config)

    version = command(
        "version",
        parents=[common],
        help="show mailctl's version and what it is built on",
        description="Show mailctl's version, with the commit when it runs "
        "from a source checkout, then the version of Python and of each "
        "library mailctl is built on. 'mailctl --version' prints the first "
        "line alone. No settings are read and no server is contacted.",
    )
    version.add_argument("--json", action="store_true", help=JSON_HELP)
    version.set_defaults(handler=cmd_version)

    # Carried out in main(), which holds the parser this run built.
    helping = command(
        "help",
        parents=[common],
        help="show help for mailctl, a group, or a command",
        description="Print what 'mailctl --help' prints, or with a GROUP "
        "and an ACTION what 'mailctl GROUP ACTION --help' prints -- 'mailctl "
        "help filter add' -- for the provider --provider names or the "
        "configuration selects. 'mailctl help connection' lists the "
        "options naming the server, the account, and its password, which "
        "every command that connects takes. The server is not contacted.",
    )
    helping.add_argument(
        "topic",
        nargs="*",
        metavar="GROUP [ACTION]",
        help="the group, or the group and the command, to explain; or "
        "'connection'",
    )
    helping.add_argument(
        "--provider",
        default=argparse.SUPPRESS,
        help="show what this provider offers; default the configured one",
    )
    helping.add_argument(
        "--env-file",
        dest="env_file",
        nargs="?",
        const=".env",
        default=argparse.SUPPRESS,
        metavar="PATH",
        help="read MAILCTL_* settings, the provider among them, from a "
        "dotenv-style file (default .env in the current directory)",
    )
    helping.set_defaults(reads_settings=True)

    # Deepest first, so a group knows whether any command under it is
    # offered before the level above it is drawn.
    for path in sorted(levels, key=lambda p: len(p.split()), reverse=True):
        children = offered_at[path]
        listed = [name for name, offered in children if offered]

        if path:
            above, _, name = path.rpartition(" ")
            offered_at[above] = [
                (child, bool(listed) if child == name else offered)
                for child, offered in offered_at[above]
            ]

            # argparse keeps the one-line help of each subcommand here;
            # dropping the group's entry is what hides it.
            if not listed:
                levels[above]._choices_actions = [
                    action
                    for action in levels[above]._choices_actions
                    if action.dest != name
                ]

        shown = listed or [name for name, _ in children]
        levels[path].metavar = "{" + ",".join(shown) + "}"

    # The parent parser itself, not a copy of it: before 3.13 a copy files
    # the password options under "options", outside their group.
    connection.prog = "mailctl"
    connection.usage = "mailctl GROUP ACTION [connection options]"
    connection.description = (
        "The options every command that connects takes, after its ACTION. "
        "Given as a flag, a setting beats the env file, the environment, "
        "and config.toml."
    )
    parser.connection_page = connection

    return parser


# ----------------------------------------------------------------------------
def _add_rule_flags(
    parser: argparse.ArgumentParser,
    offer: engine.ProviderCapabilities,
) -> None:
    """Attach add's rule-authoring flags.

    Placement needs a provider declaring ``ordering``, and naming or
    activating a script one declaring ``rule_sets``; unoffered, each is
    hidden from help and still refused by name if given.
    """

    def offered(capability: str, text: str) -> str:
        return text if getattr(offer, capability) else argparse.SUPPRESS

    group = parser.add_argument_group("filter")
    group.add_argument(
        "--name", help="filter name; derived from criteria if omitted"
    )
    group.add_argument(
        "--filterset",
        dest="script",
        metavar="NAME",
        help=offered("rule_sets", "filter set name; default the active one"),
    )
    group.add_argument(
        "--activate",
        action="store_true",
        help=offered(
            "rule_sets",
            ACTIVATE_HELP,
        ),
    )
    group.add_argument(
        "--replace",
        action="store_true",
        help="overwrite an existing filter of the same name",
    )
    group.add_argument(
        "--no-mail",
        dest="no_imap",
        action="store_true",
        help="skip the mail connection entirely: the target folder is not "
        "checked, and the folder delimiter is guessed",
    )
    group.add_argument(
        "--folder",
        help=f"with --like, the folder holding the message; "
        f"{FOLDER_DEFAULT_HELP}",
    )
    group.add_argument(
        "--delimiter",
        help="folder delimiter to assume when --no-mail is used",
    )

    # Sieve runs rules in order and 'stop' ends the run, so where a rule
    # goes decides whether it fires at all. Mutually exclusive because the
    # four are four answers to one question; giving none of them keeps the
    # behaviour every earlier version had.
    where = group.add_mutually_exclusive_group()
    where.add_argument(
        "--first",
        dest="place_first",
        action="store_true",
        help=offered(
            "ordering", "put the filter before every existing filter"
        ),
    )
    where.add_argument(
        "--last",
        dest="place_last",
        action="store_true",
        help=offered(
            "ordering",
            "put the filter after every existing filter (the default). With "
            "--replace this MOVES an existing filter to the end; without it, "
            "the filter is simply appended as always",
        ),
    )
    where.add_argument(
        "--before",
        dest="place_before",
        metavar="NAME",
        help=offered(
            "ordering",
            "put the filter immediately before the filter named NAME",
        ),
    )
    where.add_argument(
        "--after",
        dest="place_after",
        metavar="NAME",
        help=offered(
            "ordering",
            "put the filter immediately after the filter named NAME",
        ),
    )


# ############################################################################
# Entry point
# ############################################################################

# Every command's name before they were grouped (#219), and the command it
# is now. A clean break: the old name is refused, never run.
GONE_COMMANDS = {
    "search": "mail search",
    "view": "mail view",
    "mark": "mail mark",
    "senders": "mail senders",
    "folders": "folder list",
    "create-folder": "folder create",
    "rename-folder": "folder rename",
    "subscribe": "folder subscribe",
    "unsubscribe": "folder unsubscribe",
    "rules": "filter list",
    "add": "filter add",
    "apply": "filter apply",
    "remove-rule": "filter remove",
    "move-rule": "filter move",
    "rename-rule": "filter rename",
    "enable-rule": "filter enable",
    "disable-rule": "filter disable",
    "optimize-rules": "filter optimize",
    "list": "filterset list",
    "show": "filterset show",
    "backup": "filterset backup",
    "restore": "filterset restore",
    "test": "server test",
    "probe": "server probe",
    "save-baseline": "server baseline save",
    "show-baseline": "server baseline show",
    "check-baseline": "server baseline check",
    "migrate-config": "config migrate",
    # Gone before the grouping (#149, #147), and named here so they point
    # at what replaced them.
    "from-message": "filter add --like",
    "messages": "mail search",
}


# Every option renamed for the same reason (#219), and its name now. A
# clean break too: the old name is refused naming the new one, rather than
# left to argparse's "unrecognized arguments", which names neither.
GONE_OPTIONS = {
    "--fileinto": "--move-to",
    "--script": "--filterset",
    "--no-imap": "--no-mail",
}


# ----------------------------------------------------------------------------
def provider_offer(
    argv: list[str] | None,
) -> tuple[engine.ProviderCapabilities, Wording] | None:
    """The selected provider's capabilities and wording, read ahead of the
    real parse.

    The subcommand parsers are built from what the provider declares, so
    the provider has to be known first: a first pass reads only
    ``--provider`` and ``--env-file`` and resolves the provider through the
    same ladder as every other setting. Anything that stops it -- an
    unknown provider, an unreadable env file -- is the run's to report,
    not help's, so this falls back to None and the default provider's
    offer, and the real parse and run say what went wrong. 'version' takes
    the same fallback with nothing read, since it reads no settings.
    """
    first = argparse.ArgumentParser(
        add_help=False, allow_abbrev=False, exit_on_error=False
    )
    first.add_argument("--provider")
    first.add_argument("--env-file", dest="env_file", nargs="?", const=".env")

    try:
        known, rest = first.parse_known_args(argv)

        # No other option before the command takes a value, so the first
        # word left is the command.
        if next((w for w in rest if not w.startswith("-")), "") == "version":
            return None

        config = load_config(known)

        return (
            engine.capabilities_for(config),
            utilities.reports.wording(config),
        )

    except (argparse.ArgumentError, SystemExit, MailctlError):
        return None


# ----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """Parse arguments, dispatch, and turn failures into diagnostics."""
    parser = build_parser(*(provider_offer(argv) or (None, None)))
    given = sys.argv[1:] if argv is None else argv

    try:
        args = parse_command_line(parser, given, argv)

    except CommandLineRejected as exc:
        if json_requested(given) and sys.stderr is not None:
            sys.stderr.write(
                failure_line(exc.message, exc.refusal, exc.fields)
            )

        raise

    # --json and --uids-only keep stdout for the data alone: the data goes
    # to args.stdout, the stdout this run started with, and everything said
    # on the way -- progress, a folder's resolution, the message --like read
    # -- is sent to stderr, where a person still sees it.
    args.stdout = sys.stdout
    machine = getattr(args, "json", False) or getattr(args, "uids_only", False)

    try:
        if args.handler is not cmd_migrate_config:
            warn_about_config_dir(utilities.migration.check_config_dir())

        # A document on stdout leaves no room for a confirmation prompt, so
        # a write command prints its plan and stops.
        if (
            getattr(args, "json", False)
            and getattr(args, "dry_run", None) is False
        ):
            raise MailctlError(
                "--json prints a write command's plan, so it needs --dry-run",
                code=ARGUMENTS,
            )

        if not machine:
            return args.handler(args)

        with contextlib.redirect_stdout(sys.stderr):
            return args.handler(args)

    except MailctlError as exc:
        show_traceback(args)

        text, status = error_text(exc), 1

        if hasattr(args, "sending"):
            text, status = send_failure(args, text, exc.code)

        report_failure(args, text, exc.code, exc.fields)

        return status

    except KeyboardInterrupt:
        if getattr(args, "json", False):
            report_failure(args, "interrupted")

        else:
            # A bare "Interrupted." would invite sending a message again.
            said = getattr(args, "sending", "") or getattr(
                args, "interrupted", ""
            )

            with contextlib.suppress(OSError):
                print(f"\nInterrupted. {said}".rstrip(), file=sys.stderr)

        return 130

    except Exception as exc:
        show_traceback(args)

        # The type and not the text: an exception nothing expected may
        # carry anything, a credential included -- imaplib's encoding error
        # quoted the character it could not send. --debug shows the rest.
        said = f"unexpected {type(exc).__name__}"
        sending = getattr(args, "sending", "")

        # Running it again would send the message again.
        if sending not in ("", NOTHING_SENT):
            report_failure(args, f"{said}. {sending}")

            return SEND_UNKNOWN

        report_failure(
            args,
            f"{said} (re-run with --debug for a traceback)"
            f"{'. ' * bool(sending)}{sending}",
        )

        return 1

    finally:
        # Before anything has gone, 120 for lost output is true enough.
        if getattr(args, "sending", NOTHING_SENT) != NOTHING_SENT:
            settle_output()


# ----------------------------------------------------------------------------
def show_traceback(args) -> None:
    """Print the exception being handled, under --debug. A stderr that
    cannot be written does not raise, which would lose the exit status."""
    if args.debug:
        with contextlib.suppress(OSError):
            traceback.print_exc()


# ----------------------------------------------------------------------------
def parse_command_line(
    parser: "Parser", given: list[str], argv: list[str] | None
) -> argparse.Namespace:
    """Parse the command line, and refuse what the parse alone lets by.

    Every refusal here exits 2, through ``parser.refuse``, as a rejected
    command line does.
    """
    refuse_gone_command(parser, given)
    refuse_gone_option(parser, given)
    args = parser.parse_args(argv)

    # Only a value given before the command's last word can reach one that
    # has no use for it; after it, argparse refuses it as unrecognized.
    # 'version' ignores one instead, as --version does (#612 - version
    # ignores them): what it prints is the same whatever they say.
    if (
        not args.reads_settings
        and args.command != "version"
        and (args.provider is not None or args.env_file is not None)
    ):
        parser.refuse(
            f"'{args.command}' reads no settings, so it takes neither "
            f"--provider nor --env-file"
        )

    # The same parse as 'mailctl [GROUP [ACTION]] --help', on the parser
    # built for this run's provider, so the two cannot drift; argparse exits
    # from it, 0 with the help or 2 naming the valid commands.
    if args.command == "help":
        if args.topic == [CONNECTION] and parser.connection_page:
            parser.connection_page.print_help()
            parser.exit()

        refuse_gone_command(parser, args.topic)
        parser.parse_args([*args.topic, "--help"])

    # --no-subscribe only shapes a folder this run creates. Accepting it
    # alone would be a flag that looks like it took effect and did not.
    if getattr(args, "no_subscribe", False) and not args.create_folder:
        parser.refuse(
            "--no-subscribe only applies with --create-folder; to hide a "
            "folder that already exists, use 'mailctl folder unsubscribe "
            "FOLDER'",
            code="subscribe_needs_create",
        )

    if args.command == "mail send" and not (args.to or args.bcc):
        parser.refuse("--to is required unless --bcc is given")

    try:
        utilities.compose.read_headers(getattr(args, "headers", None) or ())

    except MailctlError as exc:
        parser.refuse(error_text(exc), exc.code or ARGUMENTS, exc.fields)

    return args


# ----------------------------------------------------------------------------
def json_requested(argv: list[str]) -> bool:
    """Whether ``argv`` asks for --json: read from the words, since a
    command line argparse refused has no namespace to read it from.
    Nothing after ``--`` is an option."""
    words = argv[: argv.index("--")] if "--" in argv else argv

    return "--json" in words


# ----------------------------------------------------------------------------
def settings_options(
    parser: "Parser",
    commands,
    default: object = argparse.SUPPRESS,
) -> None:
    """Add --provider and --env-file to a level of the command tree above
    the command itself. ``commands`` returns the words that may follow at
    that level, which a bare --env-file there must not take as its PATH.
    """
    parser.add_argument(
        "--provider",
        default=default,
        help="the mail host, by provider name; default mxroute",
    )
    parser.add_argument(
        "--env-file",
        dest="env_file",
        nargs="?",
        const=".env",
        default=default,
        type=lambda path: env_file_before_command(path, commands(), parser),
        metavar="PATH",
        help="read MAILCTL_* settings from a dotenv-style file (default "
        ".env in the current directory); before the command, give the PATH",
    )


# ----------------------------------------------------------------------------
def env_file_before_command(path: str, commands, parser: "Parser") -> str:
    """``path`` as the env file named before the command, unless it is one
    of ``commands``: a bare --env-file there takes the next word as its
    PATH, and that word is far likelier the command than a file.

    Refused through ``parser`` rather than argparse's type error, which
    would reach ``Parser.error`` as a message of no shape it knows.
    """
    if path in commands:
        parser.refuse(
            f"argument --env-file: {path!r} is a command, not a file; "
            f"before the command, give --env-file its PATH (--env-file "
            f".env {path} ...)"
        )

    return path


# ----------------------------------------------------------------------------
def refuse_gone_command(parser: "Parser", argv) -> None:
    """Stop a command line that starts with a command's old name, naming
    the command it is now; there are no aliases (#219).

    The command is the first word that is neither an option nor
    --provider's value. --env-file's value is optional, so the word after
    it is read as the command: the parse then refuses it as a file if it
    is one (env_file_before_command).
    """
    first = None
    valued = False

    for word in argv:
        if valued and not word.startswith("-"):
            valued = False
            continue

        valued = word == "--provider"

        if not word.startswith("-"):
            first = word
            break

    if first in GONE_COMMANDS:
        parser.refuse(
            f"'{first}' is now 'mailctl {GONE_COMMANDS[first]}'; the "
            f"commands are grouped (see 'mailctl help')",
            code="gone_command",
        )


# ----------------------------------------------------------------------------
def refuse_gone_option(parser: "Parser", argv) -> None:
    """Stop a command line that gives an option by its old name, naming
    the option it is now. Nothing after ``--`` is an option."""
    for word in argv:
        if word == "--":
            return

        old = word.split("=", 1)[0]

        if old in GONE_OPTIONS:
            parser.refuse(
                f"{old} is now {GONE_OPTIONS[old]}; the options are named "
                f"the same for every provider",
                code="gone_option",
            )


# ----------------------------------------------------------------------------
def report_failure(
    args,
    message: str,
    code: str | None = None,
    fields: Mapping[str, object] | None = None,
) -> None:
    """Say on stderr why the run failed: as one line of JSON under --json,
    the last line stderr holds. A stderr that cannot be written does not
    raise, which would lose the exit status."""
    if getattr(args, "json", False):
        if sys.stderr is not None:
            with contextlib.suppress(OSError):
                sys.stderr.write(failure_line(message, code, fields))

        return

    # The core breaks a long message into lines with bare newlines and
    # leaves the layout here; indent them under the prefix.
    message = message.replace("\n", "\n  ")

    with contextlib.suppress(OSError):
        print(f"mailctl: {message}", file=sys.stderr)


# ----------------------------------------------------------------------------
def failure_line(
    message: str,
    code: str | None,
    fields: Mapping[str, object] | None,
) -> str:
    """The --json failure line: the error document the API answers with,
    ``fields`` included where the error has any (#374).

    A field ``dumps`` refuses -- a credential above all -- drops the
    fields rather than the line, so a script still reads the code.
    """
    try:
        return json_output.dumps(
            json_output.error(message, code, fields or None), indent=None
        )

    except TypeError:
        return json_output.dumps(json_output.error(message, code), indent=None)


# ############################################################################
# Errors -- the core's condition, with the flags and commands that act on it
# ############################################################################

# The code of a command line refused for its arguments alone: an option
# argparse does not know, two that cannot be combined, one that needs
# another. A script that meets it has a command line to fix, which no
# finer code would change; a name gone since #219 has codes of its own,
# since what fixes it is the new name.
ARGUMENTS = "invalid_arguments"


# ----------------------------------------------------------------------------
class Refusal(MailctlError):
    """A refusal the CLI makes itself, already in this front-end's words.

    Its code may be a core one, so a script meets one code for one
    condition whichever layer refused; ``error_text`` adds nothing to it.
    """


# ----------------------------------------------------------------------------
class CommandLineRejected(SystemExit):
    """argparse's exit for a rejected command line, with the --json
    failure line's ``message``, ``refusal`` code, and ``fields``, which
    argparse knows nothing of."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        status: object,
        message: str,
        refusal: str,
        fields: dict[str, object] | None = None,
    ):
        super().__init__(status)
        self.message = message
        self.refusal = refusal
        self.fields = fields


# ----------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    """argparse's parser, its refusals carrying a code.

    The subcommand parsers are made in the root's class, so a refusal at
    any level comes here. The usage and the exit status are argparse's
    own; its message is printed as ``json_output.rejection`` words it,
    since argparse quotes what it could not use, and that may be a
    password that lost its option. A refusal in mailctl's own words goes
    through ``refuse`` instead, and is printed as written.

    An option is never taken by a prefix of its name: a script's ``--jso``
    working today would stop the day an option sharing the prefix is
    added, and the command line is a contract (RELEASING, v1).

    ``collapsed`` is the options a ``--help`` page and a refusal's usage
    leave out, their group showing only its description; they still
    parse. ``connection_page`` is the root's page listing
    the connection options in full.
    """

    collapsed: "list[argparse.Action] | None" = None
    connection_page: "Parser | None" = None

    # ------------------------------------------------------------------------
    def __init__(self, *args, allow_abbrev: bool = False, **kwargs):
        super().__init__(*args, allow_abbrev=allow_abbrev, **kwargs)

    # ------------------------------------------------------------------------
    def format_help(self) -> str:
        with self._collapsing():
            return super().format_help()

    # ------------------------------------------------------------------------
    def format_usage(self) -> str:
        # A refusal's usage block leaves them out as the help page does
        # (#466).
        with self._collapsing():
            return super().format_usage()

    # ------------------------------------------------------------------------
    @contextlib.contextmanager
    def _collapsing(self) -> Iterator[None]:
        """Leave the ``collapsed`` options out of what is drawn inside."""
        if self.collapsed is None:
            yield
            return

        # The actions are shared with every command made from the same
        # parent parser, so each one's help is put back once the page is
        # drawn. SUPPRESS, rather than a formatter of our own, is argparse's
        # supported way to leave an option out of the help and its usage.
        actions = self.collapsed
        kept = [action.help for action in actions]
        groups = self._mutually_exclusive_groups

        for action in actions:
            action.help = argparse.SUPPRESS

        # Before 3.13 a usage line draws an exclusive group's members
        # whether or not they are suppressed, so the group is set aside.
        self._mutually_exclusive_groups = [
            group
            for group in groups
            if not set(group._group_actions) <= set(actions)
        ]

        try:
            yield

        finally:
            self._mutually_exclusive_groups = groups

            for action, text in zip(actions, kept, strict=True):
                action.help = text

    # ------------------------------------------------------------------------
    def error(self, message: str) -> NoReturn:
        # Built again because a command's own parser knows only its options,
        # and one of another command is a mistake worth naming.
        known = json_output.option_names(build_parser())
        self._reject(*json_output.rejection(message, known=known))

    # ------------------------------------------------------------------------
    def refuse(
        self,
        message: str,
        code: str = ARGUMENTS,
        fields: Mapping[str, object] | None = None,
    ) -> NoReturn:
        """Refuse the command line in mailctl's own words, which quote
        nothing a user typed but the name of a command, an option, or a mail
        header mailctl knows."""
        self._reject(message, code, None if fields is None else dict(fields))

    # ------------------------------------------------------------------------
    def _reject(
        self, message: str, code: str, fields: dict[str, object] | None
    ) -> NoReturn:
        try:
            super().error(message)

        except SystemExit as exc:
            raise CommandLineRejected(
                exc.code, message, code, fields
            ) from None


# ----------------------------------------------------------------------------
def flag_for(setting: str) -> str:
    """The flag that sets ``setting``: its name, spelt as a flag."""
    return f"--{setting.replace('_', '-')}"


# ----------------------------------------------------------------------------
def command_for(operation: str, arguments: tuple[str, ...] = ()) -> str:
    """The command line that runs ``operation`` with ``arguments``; the
    core names the operation, never the command (#183). Each argument is
    quoted where a shell needs it, so the command can be pasted."""
    return " ".join(("mailctl", operation, *map(shlex.quote, arguments)))


# The flag that sets each of 'senders' settings; --min is not its name.
SENDERS_FLAGS = {
    "top": "--top",
    "minimum": "--min",
    "max_messages": "--max-messages",
}


# ----------------------------------------------------------------------------
def with_advice(message: str, fields) -> str:
    """A connection failure's message, with the flags its ``advice`` field
    names: the settings to check, or the other value of one to try."""
    advice = fields.get("advice")

    if advice == "check_settings":
        return (
            f"{fields['reason']} Check "
            f"{' and '.join(flag_for(name) for name in fields['settings'])}."
        )

    if advice == "try_setting":
        return (
            f"{fields['before']} Try {flag_for(fields['setting'])} "
            f"{fields['value']}{fields['note']} as the alternative. "
            f"{fields['after']}"
        )

    return message


# What the CLI says for each coded error (MailctlError.code). The core's
# message states the condition in words any front-end can show; each entry
# here adds this front-end's flags and commands, from the message and the
# error's fields ("operation", "operations", and "arguments" name a command
# and what it is given). Most append to the message. The rest rebuild it
# around a flag or command the core could not name, keeping the wording the
# CLI has always printed.
NO_PASSWORD = "no password available"

ERROR_TEXT = {
    "no_criteria": lambda message, fields: (
        message
        if "uid" in fields
        else f"{message} -- use --from/--to/--cc/--subject/--list-id/"
        f"--header/--body, or --since/--before/--older-than/--unread/"
        f"--flagged"
    ),
    "body_compare": lambda message, fields: (
        message
        if "filter" in fields
        else f"a body criterion is always a substring test, so it cannot be "
        f"combined with --compare {fields['compare']}; use --compare "
        f"contains (the default)"
    ),
    "no_action": lambda message, _: (
        f"{message} -- use --move-to, --discard, --mark-read, --flag, or "
        f"--keep"
    ),
    "no_mail_action": lambda message, _: (
        f"{message} -- use --move-to, --discard, --mark-read, or --flag"
    ),
    "folder_missing": lambda message, _: (
        f"{message}; pass --create-folder to create it"
    ),
    "no_marks": lambda message, _: (
        f"{message} -- use --read, --unread, --flag, --unflag, --keyword, "
        f"or --no-keyword"
    ),
    "subscribe_needs_create": lambda message, _: (
        f"{message}; --no-subscribe only applies with --create-folder"
    ),
    "added_header_invalid": lambda message, fields: (
        f"{message}. Use --{fields['name'].lower()}."
        if fields.get("name", "").lower() in ("from", "to", "cc", "bcc")
        else message
    ),
    # The message says all there is: no flag of this front-end acts on it.
    "address_invalid": lambda message, _: f"--from: {message}",
    "age_invalid": lambda message, _: message,
    "answered_failed": lambda message, _: message,
    "answered_not_kept": lambda message, _: message,
    "answered_unconfirmed": lambda message, _: message,
    "answered_unexpected": lambda message, _: message,
    "append_failed": lambda message, _: message,
    "append_unconfirmed": lambda message, _: message,
    "apply_stopped": lambda message, _: message,
    "auth_failed": lambda message, _: message,
    "backup_exists": lambda message, _: message,
    "backup_dir_unreadable": lambda message, _: message,
    "backup_unreadable": lambda message, _: message,
    "baseline_host_invalid": lambda message, _: message,
    "baseline_read_failed": lambda message, _: message,
    "compare_invalid": lambda message, _: message,
    "config_invalid": lambda message, _: message,
    "config_unreadable": lambda message, _: message,
    "copy_failed": lambda message, _: message,
    "copy_not_kept": lambda message, _: message,
    "copy_unexpected": lambda message, _: message,
    "credentials_not_ascii": lambda message, _: message,
    "credentials_not_utf8": lambda message, _: message,
    "criteria_and_raw": lambda message, _: message,
    "criterion_empty": lambda message, _: message,
    "date_invalid": lambda message, _: message,
    "date_range_empty": lambda message, _: message,
    "delete_failed": lambda message, _: message,
    "env_file_invalid": lambda message, _: message,
    "env_file_mode": lambda message, _: message,
    "env_file_not_utf8": lambda message, _: f"--env-file: {message}",
    "env_file_unreadable": lambda message, _: f"--env-file: {message}",
    "extension_disabled": lambda message, _: message,
    "fetch_failed": lambda message, _: message,
    "file_unwritable": lambda message, _: message,
    "filter_cannot_disable": lambda message, _: message,
    "filter_cannot_enable": lambda message, _: message,
    "filter_invalid": lambda message, _: message,
    "filter_name_empty": lambda message, _: message,
    "filter_name_invalid": lambda message, _: message,
    "filter_not_modelled": lambda message, _: message,
    "filter_unnamed": lambda message, _: message,
    "filter_version_unsupported": lambda message, _: message,
    "filters_not_mergeable": lambda message, _: message,
    "filterset_activate_failed": lambda message, _: message,
    "filterset_check_failed": lambda message, _: message,
    "filterset_empty": lambda message, _: message,
    "filterset_list_failed": lambda message, _: message,
    "filterset_not_utf8": lambda message, _: message,
    "filterset_read_failed": lambda message, _: message,
    "filterset_rejected": lambda message, _: message,
    "filterset_unnamed": lambda message, _: message,
    "filterset_unparseable": lambda message, _: message,
    "filterset_upload_failed": lambda message, _: message,
    "flag_set_and_cleared": lambda message, _: message,
    "flags_failed": lambda message, _: message,
    "folder_case_variant": lambda message, _: message,
    "folder_counts_failed": lambda message, _: message,
    "folder_counts_unreadable": lambda message, _: message,
    "folder_create_failed": lambda message, _: message,
    "folder_exists": lambda message, _: message,
    "folder_list_failed": lambda message, _: message,
    "folder_select_failed": lambda message, _: message,
    "folder_name_empty": lambda message, _: message,
    "folder_not_planned": lambda message, _: message,
    "folder_rename_failed": lambda message, _: message,
    "folder_rewrite_failed": lambda message, _: message,
    "forbidden_action": lambda message, _: message,
    "header_name_empty": lambda message, _: message,
    "internal_error": lambda message, _: message,
    "kept_test_unreadable": lambda message, _: message,
    "keyword_invalid": lambda message, _: message,
    "keyword_system_flag": lambda message, _: message,
    "limit_below_one": lambda message, _: message,
    "match_invalid": lambda message, _: message,
    "message_count_failed": lambda message, _: message,
    "migration_appeared": lambda message, _: message,
    "migration_failed": lambda message, _: message,
    "move_failed": lambda message, _: message,
    "move_same_folder": lambda message, _: message,
    "no_sender": lambda message, fields: (
        f"{message}. Leave out --as-recipient to reply from your mailbox's "
        f"own address, or name one with --from."
        if fields["as_recipient"]
        else f"{message}. Name one with --from."
    ),
    "no_such_filter": lambda message, _: message,
    "no_such_message": lambda message, _: message,
    "no_uids": lambda message, _: message,
    "no_uidvalidity": lambda message, _: message,
    "noop_failed": lambda message, _: message,
    "nothing_to_change": lambda message, _: message,
    "draft_already_sent": lambda message, fields: (
        f"{message}. Compare the two, with '"
        + command_for(
            "mail view",
            (
                str(fields["sent_uid"]),
                "--folder",
                safe_line(fields["sent_folder"]),
            ),
        )
        + "' and '"
        + command_for("mail draft show", (str(fields["uid"]),))
        + "', before you discard the draft."
    ),
    "draft_characters": lambda message, _: message,
    "draft_empty": lambda message, _: (
        f"{message} -- use --text, --subject, or --to"
    ),
    "draft_incomplete": lambda message, _: message,
    "draft_not_removed": lambda message, _: message,
    "draft_removal_unconfirmed": lambda message, _: message,
    "draft_too_deep": lambda message, fields: (
        f"{message} '"
        + command_for("mail draft discard", (str(fields["uid"]),))
        + "' can still delete it."
    ),
    "draft_unconfirmed": lambda message, _: message,
    "remove_failed": lambda message, _: message,
    "remove_not_kept": lambda message, _: message,
    "remove_unconfirmed": lambda message, _: message,
    "remove_unsupported": lambda message, _: message,
    "no_drafts_folder": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' lists the folders."
    ),
    "optimize_defect": lambda message, _: message,
    "parser_mismatch": lambda message, _: message,
    "partial_execution": lambda message, _: message,
    "password_command_empty": lambda message, _: message,
    "password_command_failed": lambda message, _: message,
    "password_command_invalid": lambda message, _: message,
    "password_command_no_output": lambda message, _: message,
    "password_command_not_utf8": lambda message, _: message,
    "password_file_empty": lambda message, _: message,
    "password_file_mode": lambda message, _: message,
    "password_file_not_utf8": lambda message, _: message,
    "password_file_unreadable": lambda message, _: message,
    "probe_invalid": lambda message, _: message,
    "raw_query_failed": lambda message, _: message,
    "rearrangement_repeats": lambda message, _: message,
    "recipient_unreadable": lambda message, _: (
        f"{message}. Give --to, --cc, and --bcc addresses such as "
        f"ann@example.com or 'Ann Buyer <ann@example.com>', with commas "
        f"between them."
    ),
    "rename_into_itself": lambda message, _: message,
    "rename_not_started": lambda message, _: message,
    "rename_same_name": lambda message, _: message,
    "rename_subfolder_clash": lambda message, _: message,
    "search_failed": lambda message, _: message,
    "search_value_invalid": lambda message, _: message,
    "server_capability_missing": lambda message, _: message,
    "server_identity_failed": lambda message, _: message,
    "setting_invalid": lambda message, _: message,
    "setting_not_read": lambda message, _: message,
    "subscribe_unconfirmed": lambda message, _: message,
    "subscription_failed": lambda message, _: message,
    "uid_below_one": lambda message, _: message,
    "uidvalidity_out_of_range": lambda message, _: message,
    "unknown_grouping": lambda message, _: message,
    "unknown_kind": lambda message, _: message,
    "unknown_provider": lambda message, _: message,
    "unknown_sort_key": lambda message, _: message,
    # What the original gives instead of an address is a sender's to write.
    "no_recipients": lambda message, fields: (
        message
        if "uid" in fields
        else f"the reply has nobody to go to, since mailctl cannot read these "
        f"as addresses: {', '.join(map(safe_line, fields['unreadable']))}"
        if fields["unreadable"]
        else "the reply has nobody to go to"
    ),
    "recipients_refused": lambda message, _: message,
    "login_method_missing": lambda message, _: message,
    "message_unsafe": lambda message, _: message,
    "send_refused": lambda message, _: message,
    "send_unconfirmed": lambda message, _: message,
    "sender_refused": lambda message, _: message,
    "text_empty": lambda message, _: message,
    "unsupported": lambda message, _: message,
    "no_password": lambda _, fields: (
        f"{PROMPT_ENDED if fields.get('prompt_ended') else NO_PASSWORD}"
        f" -- pass --password-file, --password-cmd, or --password, "
        f"{fields['settings']}"
    ),
    "missing_settings": lambda _, fields: (
        f"missing required setting(s): {', '.join(fields['settings'])}. "
        f"Set {', '.join(flag_for(name) for name in fields['settings'])}, "
        f"the matching MAILCTL_* variable, or add it to {fields['config']}"
    ),
    "connection_failed": lambda message, fields: with_advice(message, fields),
    "tls_failed": lambda message, fields: with_advice(message, fields),
    "starttls_not_offered": lambda message, fields: with_advice(
        message, fields
    ),
    "needs_mail": lambda _, fields: (
        f"{fields['reason']} and --no-mail was given, so "
        f"{fields['folder']!r} cannot be created"
    ),
    "max_messages": lambda _, fields: (
        f"{fields['count']} message(s) selected but --max-messages is "
        f"{fields['limit']}. {fields['why']} Re-run with --max-messages "
        f"{fields['count']} (or higher) to process them all. Note that "
        f"--yes does NOT lift this cap: it skips the confirmation prompt, "
        f"whereas the cap is a ceiling you set deliberately."
    ),
    "credential_file": lambda message, _: (
        f"{message} Name the backup file to restore."
    ),
    "empty_backup": lambda message, _: (
        f"{message} Pass --allow-empty if that is what you want."
    ),
    "restore_needs_script": lambda _, __: (
        "no active filter set on the server to restore over. Name the "
        "filter set to restore with --filterset NAME; with nothing active it "
        "is activated. 'mailctl filterset list' shows what the account has."
    ),
    "no_host": lambda message, _: f"{message}; set --host or MAILCTL_HOST",
    "rule_name_taken": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' lists the names in "
        f"use."
    ),
    "rule_exists": lambda message, _: (
        f"{message} Use --replace to overwrite it, or --name to pick another."
    ),
    "self_anchor": lambda _, fields: (
        f"--{fields['where']} {fields['anchor']!r} names the filter being "
        f"{fields['verb']}, which has no position to be relative to. Name "
        f"another filter, or use --first / --last."
    ),
    "unknown_anchor": lambda _, fields: (
        f"no filter named {fields['anchor']!r} in the active filter set, so "
        f"--{fields['where']} has nothing to place this filter against. "
        f"Known filters: {fields['known']}"
    ),
    "at_least_one": lambda _, fields: (
        f"{SENDERS_FLAGS[fields['setting']]} must be at least 1, not "
        f"{fields['value']}"
    ),
    "senders_ceiling": lambda _, fields: (
        f"the search found {fields['count']} message(s) in "
        f"{fields['folder']!r} but --max-messages is {fields['limit']}, so "
        f"no header was read. {fields['why']} Narrow it (--since, "
        f"--older-than, --unread, --from, ...) or re-run with "
        f"--max-messages {fields['count']} or higher."
    ),
    "raw_non_ascii": lambda _, fields: (
        f"{fields['refused']}; use the criteria flags (e.g. --subject) for "
        f"it, which search in {fields['charset']}."
    ),
    "no_active_script": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' shows what the "
        f"account has."
    ),
    "no_such_folder": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' lists what exists."
    ),
    "folder_parent_only": lambda message, fields: (
        f"{message} '{command_for(fields['operation'], fields['arguments'])}'"
        f" makes it a folder that can hold mail, and keeps the folders "
        f"under it; then run this again."
    ),
    "no_trash_folder": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' lists the folders, "
        f"and --discard deletes for good instead."
    ),
    "no_such_filterset": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' lists what the "
        f"account has."
    ),
    # Where the folder only holds others its name is right, so listing the
    # names would not help.
    "folder_unopenable": lambda message, fields: (
        message
        if fields.get("parent_only")
        else f"{message} Run '{command_for(fields['operation'])}' to see the "
        f"exact names this server uses."
    ),
    "state_in_rule": lambda _, fields: (
        f"{fields['before']}: use them with "
        f"'{command_for(fields['operations'][0])}' to list it, or "
        f"'{command_for(fields['operations'][1])}' to act on it."
    ),
    "replace_disabled": lambda _, fields: (
        f"{fields['before']} "
        f"({command_for(fields['operation'], fields['arguments'])}), "
        f"then replace it"
    ),
    "unimplemented_action": lambda message, fields: (
        f"{message} To see whether the server advertises the extension at "
        f"all, run '{command_for(fields['operation'])}'."
    ),
    "extension_missing": lambda message, fields: (
        f"{message} '{command_for(fields['operations'][0])}' lists what the "
        f"server advertises; '{command_for(fields['operations'][1])}' and "
        f"'{command_for(fields['operations'][2])}' take the same criteria "
        f"for mail already delivered."
    ),
    "rename_inbox": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' moves mail out of "
        f"INBOX by criteria."
    ),
    "filterset_changed": lambda message, fields: (
        f"{message} "
        f"'{command_for(fields['operation'], fields['arguments'])}' shows "
        f"it."
    ),
    "rename_not_activated": lambda _, fields: (
        f"{fields['before']} '{command_for(fields['operation'])}' shows which "
        f"filter set is active.{fields['saved']}"
    ),
    "rename_interrupted": lambda _, fields: (
        f"{fields['before']} To undo the rename, run "
        f"'{command_for(fields['operation'], fields['arguments'])}'; then it "
        f"can be tried again."
    ),
    "rename_unconfirmed": lambda _, fields: (
        f"{fields['before']} '{command_for(fields['operations'][0])}' shows "
        f"which name is there. If it is {fields['new']!r}, "
        f"'{command_for(fields['operations'][1], fields['arguments'])}' "
        f"undoes the rename. Either way, the rename can then be tried again."
    ),
    "baseline_unreadable": lambda _, fields: (
        f"{fields['before']} run '{command_for(fields['operation'])}' to take "
        f"a new one."
    ),
    "no_baseline": lambda message, fields: (
        f"{message}; '{command_for(fields['operation'])}' records one"
    ),
    "baseline_changed": lambda message, fields: (
        f"{message}; run '{command_for(fields['operation'])}' again to see "
        f"what it would replace now"
    ),
    # The CLI has warned of each conflicting path already, by name.
    "migration_conflict": lambda _, __: (
        "refusing to migrate: nothing at the destination is overwritten. "
        "Move or remove what is listed above, then re-run."
    ),
    "migration_changed": lambda message, fields: (
        f"{message}; run '{command_for(fields['operation'])}' again to see "
        f"what it would move now"
    ),
    "migration_reference_unrewritable": lambda message, fields: (
        f"{message}. Write {fields['key']} out without the variable, then "
        f"run '{command_for(fields['operation'])}' again."
    ),
    "uidvalidity_changed": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' lists the folder's "
        f"UIDs as they are now, with the UIDVALIDITY to pass as "
        f"--uidvalidity."
    ),
    "baseline_other_provider": lambda message, fields: (
        f"{message} '{command_for(fields['operation'])}' replaces it."
    ),
    "backup_outside_root": lambda message, fields: (
        f"{message}. Point --output inside {fields['root']}, or leave it "
        f"out to use the backup directory."
        if fields["setting"] == "output"
        else f"{message}. Leave --backup-dir, MAILCTL_BACKUP_DIR, and "
        f"backup_dir unset, or point them inside {fields['root']}."
    ),
}


# ----------------------------------------------------------------------------
def error_text(exc: MailctlError) -> str:
    """What the CLI says for ``exc``: its message, with this front-end's
    flags added where the error's code has any."""
    if isinstance(exc, Refusal):
        return str(exc)

    render = ERROR_TEXT.get(exc.code or "")

    return str(exc) if render is None else render(str(exc), exc.fields)
