"""The documents the interfaces hand over, one explicit mapping per record.

The interface layer's shared module: what the CLI's ``--json`` prints and
what the API returns are built here by the same functions, so the two are
one contract and cannot drift. A document is built from the neutral
records the utilities return, never from the text a front-end renders, so
values are whole, flags are raw, and nothing is clipped or rewritten for a
terminal. Every document is an object carrying ``version`` beside what its
command reports; docs/SCRIPTING.md > *Output for scripts* lists the
shapes.

The mappings are a contract a script depends on (CONVENTIONS.md > The
core returns data). Adding a document or a key is compatible; renaming or
removing one, or changing what a value means, raises ``JSON_VERSION``.
"""

import argparse
import json
import re
from collections.abc import Collection, Mapping
from datetime import datetime
from pathlib import Path

from . import MailctlError
from .config import CONNECTION_SETTINGS, Secret
from .criteria import dump_filter
from .utilities import drafts, events, migration, rules, send
from .utilities.about import About
from .utilities.reports import TIME_FORMAT

__all__ = [
    "CHANNELS",
    "DRIFT_VERSION",
    "JSON_VERSION",
    "PROTOCOL_VERSION",
    "STEP_KINDS",
    "about",
    "actions",
    "activation",
    "add_plan",
    "alert",
    "apply_plan",
    "backup_result",
    "baseline_save_plan",
    "baseline_save_result",
    "capabilities",
    "change",
    "config_check",
    "config_test",
    "draft",
    "draft_discard_plan",
    "draft_discard_result",
    "draft_save_plan",
    "draft_save_result",
    "draft_send_plan",
    "draft_send_result",
    "drift_check",
    "dumps",
    "error",
    "event",
    "filterset_source",
    "folder_creation_plan",
    "folder_creation_result",
    "folder_listing",
    "folder_plan",
    "folder_rename_result",
    "mail_plan",
    "mail_result",
    "mark_plan",
    "mark_result",
    "message",
    "message_listing",
    "message_result",
    "migration_plan",
    "migration_result",
    "move_plan",
    "new_message_plan",
    "old_name",
    "optimize_plan",
    "placement",
    "plan",
    "removal_plan",
    "rename_plan",
    "reply_plan",
    "reply_result",
    "reply_start",
    "restore_plan",
    "rules_report",
    "script_change_result",
    "scripts",
    "send_failure",
    "sender_report",
    "sending",
    "server_report",
    "server_test",
    "source",
    "step",
    "subscription_plan",
    "subscription_result",
    "switch_plan",
    "version_line",
]

JSON_VERSION = 2

# The API's method set and envelope. Adding a method or a parameter is
# compatible; renaming or removing one, or changing what it means, raises
# this. Here rather than in the API because ``about`` reports it on either
# interface.
PROTOCOL_VERSION = 1

# How much of a commit's hash a person is shown; a document has it whole.
SHORT_COMMIT = 7

# The version of ``server baseline check``'s document, which predates the
# shared ``version`` and keeps its own.
DRIFT_VERSION = 1

# How the IMAP component writes a message's INTERNALDATE: local time, the
# zone already dropped, so the ISO form carries no offset either.
RECEIVED_FORMAT = "%Y-%m-%d %H:%M:%S"

# What a message from each half is tagged with, the same for every
# provider: a user-facing noun, as the CLI's progress lines tag them.
CHANNELS = {events.RULES: "filter", events.MAIL: "mail"}

# What each neutral step is called in a document, the same for every
# provider: a filter's ``steps`` say what it does in these words, never in
# the host's own, so a client words them without knowing the host.
STEP_KINDS = {
    rules.FILEINTO: "file",
    rules.DISCARD: "discard",
    rules.FLAG: "flag",
    rules.UNFLAG: "unflag",
    rules.KEEP: "keep",
    rules.STOP: "stop",
    rules.OTHER: "other",
}


# ############################################################################
# Serialising
# ############################################################################


# ----------------------------------------------------------------------------
def dumps(document: dict, *, indent: int | None = 2) -> str:
    """Serialise a document, refusing anything no mapping here produced.

    A value comes from mail or a stored script, so it may hold anything;
    ``ensure_ascii`` escapes all of it outside printable ASCII, which
    leaves nothing a terminal would act on (as ``criteria.dump_filter``
    does). Do not turn it off.
    """
    text = json.dumps(
        document, indent=indent, ensure_ascii=True, default=_unmapped
    )

    return text + "\n"


# ----------------------------------------------------------------------------
def _unmapped(value):
    """Refuse a value no mapping converted -- a credential above all.

    ``json`` calls this only for a type it cannot write itself, so a
    ``Secret`` reaching a document is refused here whatever its wrapper
    renders; the message names the type and never the value.
    """
    if isinstance(value, Secret):
        raise TypeError("a credential is never serialised")

    raise TypeError(f"no JSON mapping for {type(value).__name__}")


# ----------------------------------------------------------------------------
def _document(**body) -> dict:
    return {"version": JSON_VERSION, **body}


# What a refused command line is called when argparse's message is not one
# of the shapes below. A template argparse rewords in a later Python lands
# here rather than being shown, since it may quote what the user typed.
REFUSED = "the command line was refused"

# An action's name as argparse writes it into a message: its option strings
# joined by '/', its metavar or dest, or its choices in braces. Never a
# quote, so no value fits.
_NAME = r"[\w{},/-]+"

# A choice as argparse lists it, quoted before 3.14 and bare from it.
_CHOICE = r"(?:'[\w.-]+'|[\w.-]+)"

# A value argparse could not take, up to the value itself: "argument
# --imap-port: invalid int value", "argument group: invalid choice", and
# the choices it lists last. The value it quotes between them may be a
# password typed into the wrong place. The choices are read only from the
# message's end and only as words, so no part of a value can pass as one.
_INVALID = re.compile(
    rf"(argument ({_NAME}): invalid (?:choice|[\w<>]+ value))(?:[:,].*?)?"
    rf"(?: \(choose from ({_CHOICE}(?:, {_CHOICE})*)\))?",
    re.DOTALL,
)

# A flag that takes no value, given one with '=': the value is quoted.
_IGNORED = re.compile(
    rf"(argument {_NAME}: ignored explicit argument)(?: .*)?", re.DOTALL
)

_AMBIGUOUS = re.compile(
    rf"ambiguous option: --\S+ could match ({_NAME}(?:, {_NAME})*)"
)

# argparse's messages with no room for anything the user typed: every slot
# is an action's name.
_NAMES_ONLY = re.compile(
    rf"(?:argument {_NAME}: )?(?:"
    r"expected (?:one|at most one|at least one|\d+) arguments?"
    rf"|not allowed with argument {_NAME}"
    rf"|the following arguments are required: {_NAME}(?:, {_NAME})*"
    rf"|one of the arguments {_NAME}(?: {_NAME})* is required"
    r")"
)

_UNRECOGNIZED = "unrecognized arguments: "


# ----------------------------------------------------------------------------
def option_names(parser: argparse.ArgumentParser) -> frozenset[str]:
    """Every option ``parser`` takes, the ones its help leaves out and those
    of the commands under it included."""
    names = set()

    for action in parser._actions:
        names.update(action.option_strings)

        if isinstance(action, argparse._SubParsersAction):
            for command in action.choices.values():
                names |= option_names(command)

    return frozenset(names)


# ----------------------------------------------------------------------------
def _option_name(word: str, known: Collection[str]) -> str | None:
    """The option of ``known`` that ``word`` names, or None where it may be
    a value: a long option up to its '=', a short one only alone, since
    anything after ``-x`` is a value attached to it."""
    name = word.split("=", 1)[0] if word.startswith("--") else word

    return name if name in known else None


# ----------------------------------------------------------------------------
def _may_be_a_value(before: str) -> bool:
    """Whether the word after ``before`` may be its value, and so is never
    named however it is spelt: ``before`` is an option, or ``--``, with no
    '=' to have taken one already. A password may start with '-'."""
    return before.startswith("-") and "=" not in before


# ----------------------------------------------------------------------------
def rejection(
    message: str,
    code: str = "invalid_arguments",
    *,
    known: Collection[str],
) -> tuple[str, str, dict[str, object] | None]:
    """The words, code, and fields for a command line argparse refused
    with ``message``: the CLI's error line and its --json line, and the
    API's on stderr and in its answer to ``initialize``.

    Built from the kind of refusal rather than copied, since argparse
    quotes what it could not use, and a word it did not recognise may be
    a password that lost its option. What is kept is what names the
    mistake: the name of one of the ``known`` options, never a value. Any
    other word is counted, one that starts with ``--`` included, and so is
    one that may be the value of the word before it. A message of no known
    shape is ``REFUSED``, never argparse's text.
    """
    if message.startswith(_UNRECOGNIZED):
        words = message[len(_UNRECOGNIZED) :].split()
        options = [
            name
            for before, word in zip(["", *words[:-1]], words, strict=True)
            if not _may_be_a_value(before)
            and (name := _option_name(word, known)) is not None
        ]
        others = len(words) - len(options)
        said = ", ".join(options)

        if others:
            noun = "word" if others == 1 else "words"
            said = (
                f"{said} and {others} other {noun}"
                if said
                else (f"{others} {noun}")
            )

        return f"{_UNRECOGNIZED}{said}", code, None

    invalid = _INVALID.fullmatch(message)

    if invalid is not None:
        said = invalid.group(1)

        if invalid.group(3) is not None:
            choices = invalid.group(3).replace("'", "")
            said += f" (choose from {choices})"

        flag = invalid.group(2).split("/")[-1]
        setting = flag.removeprefix("--").replace("-", "_")

        if flag.startswith("--") and setting in CONNECTION_SETTINGS:
            return said, "setting_invalid", {"setting": setting}

        return said, code, None

    ignored = _IGNORED.fullmatch(message)

    if ignored is not None:
        return ignored.group(1), code, None

    ambiguous = _AMBIGUOUS.fullmatch(message)

    if ambiguous is not None:
        return (
            f"ambiguous option: 1 word could match {ambiguous.group(1)}",
            code,
            None,
        )

    if _NAMES_ONLY.fullmatch(message):
        return message, code, None

    return REFUSED, code, None


# ----------------------------------------------------------------------------
def error(
    message: str,
    code: str | None = None,
    fields: Mapping[str, object] | None = None,
) -> dict:
    """A failure, as ``main`` reports it on stderr under ``--json``, and
    as the API's error ``data``.

    ``code`` names the condition, where the failure has one, so a script
    can tell one refusal from another without reading the message.
    ``fields`` are the values a coded error carries (``MailctlError``):
    the API passes them always, the CLI's line where there are any.
    """
    body: dict = {"message": message}

    if code is not None:
        body["code"] = code

    if fields is not None:
        body["fields"] = {key: _plain(value) for key, value in fields.items()}

    return _document(error=body)


# How far a send has got, as a front-end tells the user where it is cut
# short. Before ``execute_send`` it is ``NOTHING_SENT``, from there on
# ``MAYBE_SENT``, once the server has the message ``SENT_REST_UNKNOWN`` for a
# reply, ``SENT_DRAFT_UNKNOWN`` for a draft, and ``SENT_COPY_UNKNOWN`` for any
# other, and ``SENT`` once ``execute_send`` has returned.
NOTHING_SENT = "Nothing was sent."
MAYBE_SENT = (
    "The message may have been sent: check with the recipient before "
    "sending it again."
)
SENT_REST_UNKNOWN = (
    "The message was sent: do not send it again. Whether a copy was kept, "
    "and the original marked as answered, is not known."
)
SENT_COPY_UNKNOWN = (
    "The message was sent: do not send it again. Whether a copy was kept is "
    "not known."
)
SENT_DRAFT_UNKNOWN = (
    "The message was sent: do not send it again. Whether a copy was kept, "
    "the message it answers marked as answered, and the draft removed, is "
    "not known."
)
SENT = "The message was sent: do not send it again."

# Why a stored draft is left where it is, by the reason in its removal's plan
# or result.
DRAFT_KEPT = {
    drafts.HOLDS_MORE: "it holds something mailctl cannot keep",
    drafts.NOT_MARKED: "it is not marked as a draft, so it may be a message "
    "you received",
    drafts.REMOVE_UNSUPPORTED: "the mail server cannot remove one message "
    "alone",
    drafts.NO_COPY_PLANNED: "there is no sent folder to keep a copy in, so "
    "the draft may be all you have of the text",
    drafts.NO_COPY_KEPT: "no copy of the message is known to have been kept, "
    "so mailctl left the draft there",
}

# An error that already says so of the message. One that says it of a login
# does not.
_SAYS_NOTHING_SENT = re.compile(
    r"nothing was sent|\b(?:it|the message) was not sent", re.IGNORECASE
)


# ----------------------------------------------------------------------------
def send_failure(
    message: str, code: str | None, sending: str
) -> tuple[str, bool | None]:
    """An error of a request that sends mail, saying whether the message
    was sent, and the same as a value: None where it may have been.

    ``sending`` is how far the send had got. Once it has begun, only a code
    in ``send.NOT_TAKEN`` shows that nothing was sent.
    """
    if code == "send_unconfirmed":
        return message, None

    stop = "" if message.endswith((".", "?", "!")) else "."

    if sending == MAYBE_SENT and code not in send.NOT_TAKEN:
        return f"{message}{stop} {sending}", None

    if sending not in (NOTHING_SENT, MAYBE_SENT):
        return f"{message}{stop} {sending}", True

    if _SAYS_NOTHING_SENT.search(message):
        return message, False

    return f"{message}{stop} {NOTHING_SENT}", False


# ----------------------------------------------------------------------------
def draft_left(plan, removal) -> str | None:
    """What to tell a user whose draft was sent and may still be in its
    folder, or None where it is not. ``removal`` is what became of ``plan``,
    a ``RemovalPlan``."""
    if removal.removed or removal.reason == drafts.ALREADY_GONE:
        return None

    text = (
        str(removal.error).rstrip(".")
        if removal.error is not None
        else f"the message was sent, and draft {plan.uid} is still in "
        f"{plan.folder!r}: {DRAFT_KEPT[removal.reason]}"
    )

    return f"{text}. Do not send the draft again."


# ----------------------------------------------------------------------------
def _plain(value):
    """A field's value as JSON holds it: a sequence as a list, a path as
    its text. Anything else is left for ``dumps`` to write or refuse."""
    if isinstance(value, tuple | list | frozenset | set):
        items = [_plain(item) for item in value]

        return items if isinstance(value, tuple | list) else sorted(items)

    if isinstance(value, Path):
        return str(value)

    return value


# ############################################################################
# What a provider offers
# ############################################################################


# ----------------------------------------------------------------------------
def capabilities(offer) -> dict:
    """``ProviderCapabilities``, by the names the provider declares them
    under, so a front-end offers only what the provider can do.

    ``settings`` names the connection settings it reads; ``specifics``
    gives each provider-only parameter's type name and description;
    ``usual_stop`` says, by what a filter does with the message (``move``,
    ``copy``, ``leave``, ``delete``), whether one usually stops later
    filters here, empty where the provider cannot stop.
    """
    return {
        "ordering": offer.ordering,
        "stop": offer.stop,
        "rule_sets": offer.rule_sets,
        "disable": offer.disable,
        "rename": offer.rename,
        "actions": sorted(offer.actions),
        "extensions": offer.extensions,
        "raw_query": offer.raw_query,
        "mark": offer.mark,
        "send": offer.send,
        "folder_counts": offer.folder_counts,
        "uidvalidity": offer.uidvalidity,
        "folder_visibility": offer.folder_visibility,
        "specifics": {
            key: {"type": item.kind.__name__, "description": item.description}
            for key, item in sorted(offer.specifics.items())
        },
        "settings": sorted(offer.settings),
        "declined": sorted(offer.declined),
        "usual_stop": dict(sorted(offer.usual_stop.items())),
    }


# ----------------------------------------------------------------------------
def old_name(settings, pending) -> dict:
    """What the rename from ``mxfilter`` left behind: each old setting name
    present without its new one, and the old config directory where the new
    one does not exist (null where it does, or neither is there).

    Names and places only. An old setting's value is never read, so it
    cannot be here; one of them is the password's.
    """
    return {
        "settings": [
            {
                "old": item.old,
                "new": item.new,
                "where": item.where.kind,
                "path": None
                if item.where.path is None
                else str(item.where.path),
            }
            for item in settings
        ],
        "config_dir": None
        if pending is None
        else {
            "old": str(pending.old),
            "new": str(pending.new),
            "operation": "config migrate",
        },
    }


# ----------------------------------------------------------------------------
def about(record: About) -> dict:
    """``version``: this mailctl and what it is built on. ``version`` is
    this document's own, as everywhere, so mailctl's is ``mailctl``, as in
    the API's ``initialize``."""
    return _document(
        mailctl=record.version,
        commit=record.commit,
        python=record.python,
        libraries=[
            {"name": library.name, "version": library.version}
            for library in record.libraries
        ],
        protocol=PROTOCOL_VERSION,
        json_version=JSON_VERSION,
    )


# ----------------------------------------------------------------------------
def version_line(record: About) -> str:
    """The line ``--version`` prints on either interface: the version, and
    the commit in short where there is one."""
    commit = f" ({record.commit[:SHORT_COMMIT]})" if record.commit else ""

    return f"mailctl {record.version}{commit}"


# ############################################################################
# Reading commands
# ############################################################################


# ----------------------------------------------------------------------------
def scripts(active: str | None, others: list[str]) -> dict:
    """``filterset list``: every stored filter set, the active one first."""
    names = [*([active] if active else []), *others]

    return _document(
        filtersets=[{"name": name, "active": name == active} for name in names]
    )


# ----------------------------------------------------------------------------
def filterset_source(
    name: str, source: str, filters: list[str] | None
) -> dict:
    """``filterset show``: a filter set's text exactly as the server holds
    it, and its filters' names in order; ``filters`` is null where the
    text will not parse, which is the filter set most worth seeing."""
    return _document(
        filterset={"name": name, "source": source, "filters": filters}
    )


# ----------------------------------------------------------------------------
def folder_listing(listing, roles, statuses=None) -> dict:
    """``folders``: every folder, whether webmail shows it, its role in
    ``roles`` (``utilities.mail.folder_roles``), null for none, and as
    ``parent_only`` whether it is listed only as the parent of other
    folders, so that no mail can go in it.

    With ``--counts``, ``statuses`` holds one record per folder, in the
    listing's order, and each folder gains ``messages``, ``unseen``, and
    ``size`` (bytes); a count the host did not report is null.
    """
    folders = [
        {
            "name": name,
            "subscribed": listing.is_subscribed(name),
            "role": roles.get(name),
            "parent_only": listing.parent_only(name),
        }
        for name in listing.folders
    ]

    for entry, status in zip(folders, statuses or (), strict=False):
        entry.update(
            messages=status.messages, unseen=status.unseen, size=status.size
        )

    return _document(
        delimiter=listing.delimiter, prefix=listing.prefix, folders=folders
    )


# ----------------------------------------------------------------------------
def message_listing(listing) -> dict:
    """``search``: the matched messages, newest first, or in the order
    ``sort`` names; ``sort`` is null for newest first. ``uidvalidity`` is
    what the UIDs are valid under, null where the host reports none.
    Each message's ``preview`` is its opening line, where the listing
    read one, and otherwise empty."""
    order = listing.order

    return _document(
        folder=listing.folder,
        uidvalidity=listing.uidvalidity,
        more=listing.more,
        sort=None
        if order is None
        else {"key": order.key, "reverse": order.reverse},
        messages=[
            {**_summary(item), "preview": item.preview}
            for item in listing.messages
        ],
    )


# ----------------------------------------------------------------------------
def message_source(raw) -> dict:
    """``view --raw``: a message's source as text, cut at a limit.

    ``size`` is the whole source in bytes and ``omitted`` how many were
    left out past the limit; a byte that is not UTF-8 is its escape."""
    return _document(
        source={
            "uid": raw.uid,
            "folder": raw.folder,
            "uidvalidity": raw.uidvalidity,
            "size": raw.size,
            "truncated": raw.truncated,
            "omitted": raw.omitted,
            "text": raw.text,
        }
    )


# ----------------------------------------------------------------------------
def sender_report(report) -> dict:
    """``senders``: the mail counted by ``by``, busiest first.

    ``messages`` and ``unread`` cover every message that matched, and
    ``groups`` every distinct key, including rows ``--top`` and ``--min``
    left out of ``senders``. A row's ``key`` is null for mail with none.
    """
    return _document(
        folder=report.folder,
        by=report.by,
        messages=report.messages,
        unread=report.unread,
        groups=report.groups,
        senders=[
            {
                "key": row.key,
                "name": row.name,
                "total": row.total,
                "unread": row.unread,
                "unread_percent": row.unread_percent,
            }
            for row in report.senders
        ],
    )


# ----------------------------------------------------------------------------
def source(record) -> dict | None:
    """Where a setting's value came from: ``kind`` is flag, env file,
    environment, config file, default, derived, or prompt; ``name`` the
    flag, variable, or key, and ``path`` the file, where there is one.
    Null where nothing is recorded. Never a value."""
    if record is None:
        return None

    return {
        "kind": record.kind,
        "name": record.name or None,
        "path": None if record.path is None else str(record.path),
    }


# ----------------------------------------------------------------------------
def config_test(test) -> dict:
    """``config test``: the settings and where each came from, what the
    mail server says of the account, and that the rule half connected.

    Built from ``server test``'s record, so the shared parts are the same
    document; ``rules`` says only ``connected``, true, since a rule half
    that cannot connect is answered as an error, as ``server.test`` is.
    """
    return _document(
        test={**_setup_and_mail(test), "rules": {"connected": True}}
    )


# ----------------------------------------------------------------------------
def config_check(check) -> dict:
    """``config test`` where a failure is reported in place: the same
    settings, whatever the servers did, and each server's own answer.

    ``connected`` is true only of a server that answered this check,
    perhaps on a connection already open; the mail half's report is there
    only then. ``tried`` is false where nothing was sent to it, and
    ``address`` is where it is, its host null where no setting gives one.
    An ``error`` is the document a refusal carries, null where there is
    none; the password's says why neither server was tried.
    """
    setup = _setup(check)
    setup["password"]["error"] = _failure(check.password_error)
    mail = {} if check.mail_probe is None else _mail(check, check.mail_probe)

    return _document(
        test={
            **setup,
            "mail": {**_half(check.mail), **mail},
            "rules": _half(check.rules),
        }
    )


# ----------------------------------------------------------------------------
def _half(half) -> dict:
    return {
        "address": {
            "host": half.address.host or None,
            "port": half.address.port,
        },
        "connected": half.connected,
        "tried": half.tried,
        "error": _failure(half.error),
    }


# ----------------------------------------------------------------------------
def _failure(exc) -> dict | None:
    """A failure reported inside a document: the error document's own
    ``error``, or null for none."""
    if exc is None:
        return None

    return error(str(exc), exc.code, exc.fields)["error"]


# ----------------------------------------------------------------------------
def _setup_and_mail(test) -> dict:
    """What ``server test`` and ``config test`` both report: the settings,
    the password's state, the connection, and the mail half."""
    return {**_setup(test), "mail": _mail(test, test.mail)}


# ----------------------------------------------------------------------------
def _setup(test) -> dict:
    """The part of a test's report that needs no connection."""
    config = test.config

    return {
        "provider": config.provider,
        "sources": [source(item) for item in config.consulted],
        "settings": [
            {
                "name": name,
                "value": getattr(config, name),
                "source": source(config.sources.get(name)),
            }
            for name in test.settings
        ],
        "password": {
            "state": test.password_state,
            "source": source(config.password_origin()),
        },
        "connection": [
            {
                "label": fact.label,
                "value": fact.text,
                "sources": {
                    label: source(config.sources.get(setting))
                    for label, setting in fact.settings
                },
            }
            for fact in test.endpoints
        ],
    }


# ----------------------------------------------------------------------------
def _mail(test, probe) -> dict:
    """What the mail server says of the account."""
    return {
        "delimiter": probe.delimiter,
        "folders": probe.folder_count,
        "unsubscribed": list(probe.unsubscribed)
        if test.folder_visibility
        else None,
        "facts": [
            {"label": fact.label, "value": fact.text} for fact in probe.facts
        ],
    }


# ----------------------------------------------------------------------------
def server_test(test) -> dict:
    """``server test``: the settings and where each came from, then what
    each server says it supports and the account's shape, the servers
    mailctl does not recognise, and drift since a saved baseline.

    ``baseline`` is null where none is saved; ``checked`` is false where
    one is and could not be compared, and ``error`` says why. The
    password's ``state`` is a fixed word, never derived from it.
    """
    config, rules_probe = test.config, test.rules
    baseline = None

    if test.baseline_error is not None:
        baseline = {
            "checked": False,
            "error": _failure(test.baseline_error),
        }

    elif test.baseline is not None:
        check = test.baseline
        baseline = {
            "checked": True,
            "taken": check.stored.taken.strftime(TIME_FORMAT),
            "serious": len(check.serious),
            "informational": len(check.drift) - len(check.serious),
        }

    return _document(
        test={
            **_setup_and_mail(test),
            "rules": {
                "extensions": [
                    {
                        "name": state.name,
                        "advertised": state.advertised,
                        "required": state.required,
                        "enabled": state.enabled,
                        "disabled_by": source(state.disabled_by),
                    }
                    for state in test.extensions
                ],
                "disabled_extensions_source": source(
                    config.sources.get("disabled_extensions")
                ),
                "active": rules_probe.active,
                "others": list(rules_probe.others),
            },
            "unrecognised": [
                CHANNELS.get(half, half) for half in test.unrecognised
            ],
            "baseline": baseline,
            "notes": list(test.notes),
        }
    )


# ----------------------------------------------------------------------------
def server_report(report, body: str | None) -> dict:
    """``server probe --report``: the redacted issue body for the servers
    mailctl does not recognise, and its title; null where it recognises
    them all. Nothing is sent anywhere."""
    return _document(
        report=None
        if report is None
        else {
            "title": report.title,
            "unrecognised": list(report.unrecognised),
            "body": body,
        }
    )


# ----------------------------------------------------------------------------
def drift_check(check) -> dict:
    """``server baseline check``: what changed since the baseline, each
    difference ``serious`` or ``info``."""
    return {
        "version": DRIFT_VERSION,
        "host": check.baseline.host,
        "baseline": str(check.baseline.path),
        "baseline_taken": check.stored.taken.strftime(TIME_FORMAT),
        "taken": check.record.taken.strftime(TIME_FORMAT),
        "account_recorded": check.account_recorded,
        "requires_known": check.requires_known,
        "serious": len(check.serious),
        "informational": len(check.drift) - len(check.serious),
        "drift": [_drift(item) for item in check.drift],
    }


# ----------------------------------------------------------------------------
def message(content, sent_to) -> dict:
    """``view``: one message's headers, text, and attachments.

    ``sent_to`` is the addresses it may have been sent to
    (``identities.sent_to``), the likeliest first, each with the
    ``header`` that names it, null for the mailbox's own where none does.

    The source bytes are not carried; ``view --raw`` is the way to them.
    """
    return _document(
        message={
            "uid": content.uid,
            "folder": content.folder,
            "uidvalidity": content.uidvalidity,
            "size": content.size,
            "flags": list(content.flags),
            "headers": [
                {"name": name, "value": value}
                for name, value in content.headers
            ],
            "body": content.body,
            "body_from_html": content.body_from_html,
            "attachments": [
                {
                    "name": item.name,
                    "content_type": item.content_type,
                    "size": item.size,
                }
                for item in content.attachments
            ],
            "sent_to": [
                {
                    "address": item.address.address,
                    "own": item.own,
                    "header": item.header or None,
                }
                for item in sent_to
            ],
        }
    )


# ----------------------------------------------------------------------------
def rules_report(report, steps, documents, sources) -> dict:
    """``rules``: the rules in evaluation order, and which cannot fire.
    ``steps`` is what each rule does, ``documents`` each rule's filter
    document or why it has none, and ``sources`` each rule's own text in
    the filter set, ``source``, one entry per rule in the same order, as
    ``utilities.rules`` returns them."""
    return _document(
        filterset=report.script,
        filters=[
            {**_rule(rule, steps), **_rule_document(document), "source": text}
            for rule, steps, document, text in zip(
                report.rules, steps, documents, sources, strict=True
            )
        ],
        findings=[_shadow(finding) for finding in report.findings],
    )


# ----------------------------------------------------------------------------
def _rule_document(document) -> dict:
    """``document``: the filter as ``filter.add.plan`` takes it, its
    ``filter`` and ``actions``, which with ``replace`` write it again;
    null with ``document_error`` saying why where mailctl cannot."""
    if isinstance(document, MailctlError):
        return {
            "document": None,
            "document_error": {
                "code": document.code,
                "message": str(document),
            },
        }

    spec = document.actions
    actions: dict = {}

    if spec.fileinto:
        actions["move_to"] = spec.fileinto

    if spec.discard:
        actions["discard"] = True

    if spec.flags:
        actions["flags"] = list(spec.flags)

    if spec.keep:
        actions["keep"] = True

    actions["stop"] = bool(spec.stop)

    return {
        "document": {
            "filter": json.loads(dump_filter(document.criteria)),
            "actions": actions,
        },
        "document_error": None,
    }


# ############################################################################
# Plans
# ############################################################################


# ----------------------------------------------------------------------------
def plan(command: str, **body) -> dict:
    """A write command's ``--dry-run`` plan: what would change.

    ``changes`` is false where the command would find nothing to do.
    The helpers below map the records a plan is built from.
    """
    return _document(plan={"command": command, **body})


# ----------------------------------------------------------------------------
def change(changes: bool, report) -> dict:
    """Whether a script would change, and its diff; null where it would
    not, as the CLI then shows none. ``reformats`` means the upload
    re-indents more than ``text`` shows."""
    return {
        "changes": changes,
        "diff": {
            "label": report.label,
            "text": report.text,
            "reformats": report.reformats,
        }
        if changes
        else None,
    }


# ----------------------------------------------------------------------------
def activation(record) -> dict:
    """Which script runs. ``activate`` is whether this script is the active
    one once the change is made -- true where it already is."""
    return {
        "filterset": record.script,
        "active": record.active,
        "activate": record.activate,
    }


# ----------------------------------------------------------------------------
def placement(analysis) -> dict:
    """What would stop the rule running, and what it would stop."""
    return {
        "dead_on_arrival": [
            _shadow(item) for item in analysis.dead_on_arrival
        ],
        "starves": [_shadow(item) for item in analysis.starves],
    }


# ----------------------------------------------------------------------------
def actions(spec) -> dict:
    """An ``ActionSpec``; ``stop`` null is the provider's default."""
    return {
        "fileinto": spec.fileinto,
        "discard": spec.discard,
        "flags": list(spec.flags),
        "keep": spec.keep,
        "stop": spec.stop,
    }


# ----------------------------------------------------------------------------
def folder_plan(record) -> dict:
    """Where filed mail goes and how that folder comes to exist.
    ``parent_only`` is true where it is listed only as the parent of other
    folders, so it cannot hold mail as it is."""
    source = record.mailbox_disabled_by

    return {
        "requested": record.requested,
        "folder": record.folder,
        "delimiter": record.delimiter,
        "delimiter_assumed": record.delimiter_assumed,
        "status": record.status,
        "parent_only": record.parent_only,
        "subscribe": record.subscribe,
        "case_variants": list(record.case_variants),
        "mailbox_disabled_by": None if source is None else source.describe(),
    }


# ----------------------------------------------------------------------------
def mail_plan(record) -> dict:
    """What the existing-mail pass would do to which messages."""
    return {
        "source": record.source,
        "uidvalidity": record.uidvalidity,
        "destination": record.destination,
        "flags": list(record.flags),
        "discard": record.discard,
        "moves": record.moves,
        "copies": record.copies,
        "count": record.count,
        "held": list(record.held),
        "unidentified": list(record.unidentified),
        "messages": [_summary(item) for item in record.messages],
    }


# ----------------------------------------------------------------------------
def add_plan(record, spec, missing, alias_notice: bool) -> dict:
    """``filter add``: the rule merged into the filter set, not yet
    uploaded. ``actions`` is ``spec``, the actions as asked for;
    ``alias`` is the host's alias a folder it creates is named as
    (:func:`folder_alias`); ``missing_extensions`` is what the rule needs
    that the server does not list. ``stops`` is whether the filter stops
    later filters, as it will be written, and ``usual_stop`` whether that
    is what the provider usually does for what the filter does, null where
    it declares nothing."""
    return plan(
        "filter add",
        **change(record.before != record.after, record.diff),
        filter=record.name,
        criteria=record.criteria.to_dict(),
        actions=actions(spec),
        folder=folder_plan(record.folder),
        alias=folder_alias(record.folder.alias, alias_notice),
        missing_extensions=list(missing),
        placement=placement(record.placement),
        **activation(record),
        stops=record.stop,
        usual_stop=record.usual_stop,
    )


# ----------------------------------------------------------------------------
def apply_plan(
    criteria, spec, folder, max_messages: int, mail, alias_notice: bool
) -> dict:
    """``filter apply``: what the existing-mail pass would do. ``mail`` is
    null, and ``changes`` false, where the actions leave matching mail as
    it is, so nothing was searched; ``over_limit`` is whether more match
    than ``max_messages``, which refuses the whole pass. ``alias`` is the
    host's alias a folder it creates is named as (:func:`folder_alias`)."""
    return plan(
        "filter apply",
        changes=bool(mail and mail.changes),
        criteria=criteria.to_dict(),
        actions=actions(spec),
        folder=folder_plan(folder),
        alias=folder_alias(folder.alias, alias_notice),
        max_messages=max_messages,
        over_limit=bool(mail and mail.count > max_messages),
        mail=None if mail is None else mail_plan(mail),
    )


# ----------------------------------------------------------------------------
def apply_folders_plan(
    criteria, spec, folder, max_messages: int, mail, alias_notice: bool
) -> dict:
    """``filter apply`` over several folders: one ``mail`` plan per folder
    in ``sources``, ``count`` their total, which the ceiling holds over,
    and ``left_out`` the folders not read, each with its ``reason``."""
    return plan(
        "filter apply",
        changes=mail.changes,
        criteria=criteria.to_dict(),
        actions=actions(spec),
        folder=folder_plan(folder),
        alias=folder_alias(folder.alias, alias_notice),
        max_messages=max_messages,
        over_limit=mail.count > max_messages,
        count=mail.count,
        sources=[mail_plan(each) for each in mail.plans],
        left_out=[
            {"folder": item.folder, "reason": item.reason}
            for item in mail.left_out
        ],
    )


# ----------------------------------------------------------------------------
def removal_plan(record) -> dict:
    """``filter remove``: the filter taken out, not yet uploaded."""
    return plan(
        "filter remove",
        **change(record.changes, record.diff),
        filter=record.rule,
        **activation(record),
    )


# ----------------------------------------------------------------------------
def move_plan(record) -> dict:
    """``filter move``: where the filter is and where it would be, both
    counting from 1 over ``count`` filters, and what the new place would
    stop or be stopped by."""
    return plan(
        "filter move",
        **change(record.changes, record.diff),
        filter=record.rule,
        from_position=record.from_index + 1,
        to_position=record.to_index + 1,
        count=record.count,
        placement=placement(record.placement),
        **activation(record),
    )


# ----------------------------------------------------------------------------
def switch_plan(record) -> dict:
    """``filter enable`` or ``filter disable``, as ``enable`` says."""
    return plan(
        "filter enable" if record.enable else "filter disable",
        **change(record.changes, record.diff),
        filter=record.rule,
        enable=record.enable,
        **activation(record),
    )


# ----------------------------------------------------------------------------
def rename_plan(record) -> dict:
    """``filter rename``: the filter's name now, and the one asked for."""
    return plan(
        "filter rename",
        **change(record.changes, record.diff),
        filter=record.rule,
        new_name=record.new_name,
        **activation(record),
    )


# ----------------------------------------------------------------------------
def extend_plan(record) -> dict:
    """``filter extend``: ``filter add``'s plan, the filter as it would be,
    and what was added to it. ``folder`` and ``alias`` are null, since the
    folder it files into is neither checked nor created. ``added`` and
    ``present`` are lists of rows (:func:`_rows`), and ``extended`` the
    whole filter, as ``document`` in ``filter list``."""
    criteria, spec = record.extended.criteria, record.extended.actions

    return plan(
        "filter extend",
        **change(record.changes, record.diff),
        filter=record.name,
        criteria=criteria.to_dict(),
        actions=actions(spec),
        folder=None,
        alias=None,
        missing_extensions=list(record.missing_extensions),
        placement=placement(record.placement),
        **activation(record),
        stops=bool(spec.stop),
        usual_stop=record.usual_stop,
        added=_rows(record.added),
        present=_rows(record.present),
        match_changed=record.match_changed,
        effect=record.effect,
        extended=_rule_document(record.extended)["document"],
    )


# ----------------------------------------------------------------------------
def _rows(criteria) -> list[dict]:
    """A filter's tests, one row each; ``header`` null for a body test."""
    return [
        *(
            {"header": term.header, "value": term.value}
            for term in criteria.terms
        ),
        *({"header": None, "value": value} for value in criteria.body),
    ]


# ----------------------------------------------------------------------------
def mark_plan(record) -> dict:
    """``mark``: the flags asked for, and what each message would gain and
    lose -- only what would really change, so both are empty for a message
    that already looks as asked."""
    return plan(
        "mail mark",
        changes=not record.is_empty,
        folder=record.folder,
        uidvalidity=record.uidvalidity,
        set=list(record.add),
        clear=list(record.remove),
        messages=[
            {
                "uid": item.uid,
                "flags": list(item.flags),
                "set": list(item.add),
                "clear": list(item.remove),
            }
            for item in record.messages
        ],
    )


# ----------------------------------------------------------------------------
def message_move_plan(record) -> dict:
    """``mail move``: the one message, and the folders it leaves and goes
    to; ``uidvalidity`` is what its UID is valid under in ``folder``."""
    return plan(
        "mail move",
        changes=True,
        folder=record.source,
        uidvalidity=record.uidvalidity,
        destination=record.destination,
        message=_summary(record.messages[0]),
    )


# ----------------------------------------------------------------------------
def group_move_plan(record) -> dict:
    """``mail move`` of several: ``count`` of them and their ``messages``,
    in place of :func:`message_move_plan`'s one ``message``."""
    mail = record.mail

    return plan(
        "mail move",
        changes=True,
        folder=mail.source,
        uidvalidity=mail.uidvalidity,
        destination=mail.destination,
        count=mail.count,
        messages=[_summary(message) for message in mail.messages],
    )


# ----------------------------------------------------------------------------
def message_delete_plan(record) -> dict:
    """``mail delete``: the messages leaving ``folder``, for
    ``destination``, the folder holding deleted mail, or for good where
    ``discard``, which leaves ``destination`` empty. ``in_trash`` is
    whether ``folder`` is that folder."""
    mail = record.mail

    return plan(
        "mail delete",
        changes=True,
        folder=mail.source,
        uidvalidity=mail.uidvalidity,
        destination=mail.destination,
        discard=mail.discard,
        in_trash=record.in_trash,
        count=mail.count,
        messages=[_summary(message) for message in mail.messages],
    )


# ----------------------------------------------------------------------------
def reply_start(record) -> dict:
    """``mail.reply.start``: how a reply to a message begins, before anything
    is written. ``quote`` is null where the original has no text to quote.

    ``others_left_out`` is each other recipient that is not among ``others``
    only because the original says it was sent to them.
    """
    parts = record.parts

    return _document(
        reply={
            "folder": parts.original.folder,
            "uid": parts.original.uid,
            "uidvalidity": parts.original.uidvalidity,
            "author": _people(parts.author),
            "from_choices": [_from_choice(item) for item in record.choices],
            "to": _people(parts.to),
            "others": _people(parts.others),
            "others_left_out": _people(record.left_out),
            "unreadable": list(parts.unreadable),
            "others_unreadable": list(parts.others_unreadable),
            "reply_to_unreadable": parts.reply_to_unreadable,
            "subject": parts.subject,
            "quote": parts.quote or None,
        }
    )


# ----------------------------------------------------------------------------
def reply_plan(record) -> dict:
    """``mail reply``: the whole message, and what sending it will do.

    ``from_choices`` is every address the reply could be from. In ``copy``
    and ``answered``, ``reason`` is null where a copy will be kept and the
    original marked as answered, and otherwise says why not.
    ``reply_to_unreadable``, ``only_to_self`` and ``left_out`` are
    ``ReplyPlan``'s. ``unreadable_in`` says, for each of ``unreadable``,
    whether it would have been in ``to`` or ``cc``.
    """
    original, message = record.original, record.message

    return plan(
        "mail reply",
        changes=True,
        folder=original.folder,
        uid=original.uid,
        uidvalidity=original.uidvalidity,
        author=_people(record.author),
        **{"from": _from_choice(record.sender)},
        from_choices=[_from_choice(choice) for choice in record.choices],
        to=_people(message.to),
        cc=_people(message.cc),
        bcc=_people(message.bcc),
        unreadable=list(message.unreadable),
        unreadable_in=list(message.unreadable_in),
        left_out=_people(record.left_out),
        reply_to_unreadable=record.reply_to_unreadable,
        only_to_self=record.only_to_self,
        subject=message.subject,
        in_reply_to=message.in_reply_to or None,
        references=list(message.references),
        headers=_headers(message.headers),
        body=message.body,
        copy=_copy_plan(record.send.copy),
        answered={"reason": record.send.answered.reason or None},
    )


# ----------------------------------------------------------------------------
def new_message_plan(record) -> dict:
    """``mail send``: the whole message, and what sending it will do. Each
    key is as in ``mail reply``'s plan."""
    message = record.message

    return plan(
        "mail send",
        changes=True,
        **{"from": _from_choice(record.sender)},
        from_choices=[_from_choice(choice) for choice in record.choices],
        to=_people(message.to),
        cc=_people(message.cc),
        bcc=_people(message.bcc),
        subject=message.subject,
        headers=_headers(message.headers),
        body=message.body,
        copy=_copy_plan(record.send.copy),
    )


# ----------------------------------------------------------------------------
def draft(record) -> dict:
    """``mail draft show``: a stored draft read back into its fields.

    ``from`` is null where its From names nobody, or more than one.
    ``answers`` is the message it replies to, null where there is none or it
    cannot be found, though ``in_reply_to`` may still name it. ``lost`` is
    what the draft holds that the fields do not (:func:`_lost`).
    """
    return _document(draft=_draft(record))


# ----------------------------------------------------------------------------
def _draft(record) -> dict:
    sender = None if record.sender is None else _people([record.sender])[0]

    return {
        "folder": record.folder,
        "uid": record.uid,
        "uidvalidity": record.uidvalidity,
        "marked_as_draft": record.marked,
        "from": sender,
        **_draft_fields(record),
        "lost": _lost(record.losses),
    }


# ----------------------------------------------------------------------------
def _draft_fields(message) -> dict:
    """What a draft and the message built from one both hold."""
    original = message.answers

    return {
        "to": _people(message.to),
        "cc": _people(message.cc),
        "bcc": _people(message.bcc),
        "subject": message.subject,
        "headers": _headers(message.headers),
        "body": message.body,
        "in_reply_to": message.in_reply_to or None,
        "references": list(message.references),
        "answers": None
        if original is None
        else {
            "folder": original.folder,
            "uid": original.uid,
            "uidvalidity": original.uidvalidity,
        },
    }


# ----------------------------------------------------------------------------
def _lost(losses) -> dict:
    """``Losses``: ``any`` says something its writer put in the draft is
    lost, so that it is not removed by a save or a send, and ``sendable``
    that it can be sent all the same."""
    return {
        "any": losses.any,
        "sendable": not losses.unsendable,
        "attachments": [
            {
                "name": item.name,
                "content_type": item.content_type,
                "size": item.size,
            }
            for item in losses.attachments
        ],
        "unreadable": [
            {"field": field, "text": text} for field, text in losses.unreadable
        ],
        "formatting": losses.formatting,
        "characters": losses.characters,
        "too_deep": losses.too_deep,
        "headers": list(losses.headers),
    }


# ----------------------------------------------------------------------------
def draft_save_plan(record) -> dict:
    """``mail draft save``: the whole draft. ``replaces`` is the earlier copy
    of it, null for a new draft; its ``reason`` is null where that copy will
    be removed, and otherwise says why not. ``lost`` is what the earlier copy
    holds that this one does not."""
    earlier = record.replaces

    return plan(
        "mail draft save",
        changes=True,
        folder=record.folder,
        **{"from": _people([record.message.sender])[0]},
        **_draft_fields(record.message),
        replaces=None
        if earlier is None
        else {
            "uid": earlier.uid,
            "uidvalidity": earlier.uidvalidity,
            "reason": earlier.reason or None,
        },
        lost=_lost(record.losses),
    )


# ----------------------------------------------------------------------------
def draft_send_plan(record) -> dict:
    """``mail draft send``: the whole message, and what sending it will do.
    ``draft``'s ``reason`` is null where the stored draft will be removed,
    and otherwise says why not. ``from``'s ``configured`` is false where the
    address is the draft's alone and not in the settings. The rest is as in
    ``mail reply``'s plan and ``mail draft show``."""
    return plan(
        "mail draft send",
        changes=True,
        folder=record.draft.folder,
        uid=record.draft.uid,
        uidvalidity=record.draft.uidvalidity,
        marked_as_draft=record.draft.marked,
        **{"from": _from_choice(record.sender)},
        **_draft_fields(record.message),
        copy=_copy_plan(record.send.copy),
        answered={"reason": record.send.answered.reason or None},
        draft={"reason": record.removal.reason or None},
        lost=_lost(record.draft.losses),
    )


# ----------------------------------------------------------------------------
def draft_discard_plan(record) -> dict:
    """``mail draft discard``: the draft that will be deleted for good."""
    return plan("mail draft discard", changes=True, draft=_draft(record.draft))


# ----------------------------------------------------------------------------
def _people(addresses) -> list[dict]:
    return [{"name": item.name, "address": item.address} for item in addresses]


# ----------------------------------------------------------------------------
def _headers(added) -> list[dict]:
    """The headers a user added to a message."""
    return [{"name": item.name, "value": item.value} for item in added]


# ----------------------------------------------------------------------------
def _copy_plan(copy) -> dict:
    return {"folder": copy.folder or None, "reason": copy.reason or None}


# ----------------------------------------------------------------------------
def _from_choice(choice) -> dict:
    """An address a message could be from: the ``header`` that says a reply's
    original was sent to it, whether the user's own settings name it
    (``configured``), and what the host's documentation, at ``reference``,
    says of sending as it."""
    return {
        "address": choice.send_as.address.address,
        "own": choice.send_as.own,
        "configured": choice.send_as.configured,
        "header": choice.header or None,
        "documented": choice.send_as.says,
        "reference": choice.send_as.reference or None,
    }


# ----------------------------------------------------------------------------
def sending(account, error) -> dict:
    """The addresses the settings name to send from (``send_as_addresses``),
    or the ``error`` that refused the setting."""
    return {
        "addresses": [
            {
                "address": item.address.address,
                "own": item.own,
                "documented": item.says,
                "reference": item.reference or None,
            }
            for item in account
        ],
        "error": _failure(error),
    }


# ----------------------------------------------------------------------------
def baseline_save_plan(record, user: str) -> dict:
    """``server baseline save``: the file that would be written, and,
    where one is saved already, when ``user``'s part of it was taken,
    what has changed since, and the file's diff. A save always writes:
    with nothing else changed it moves the date."""
    previous = record.previous

    return plan(
        "server baseline save",
        changes=True,
        host=record.host,
        path=str(record.path),
        taken=record.record.taken.strftime(TIME_FORMAT),
        previous_taken=None
        if previous is None
        else previous.record_for(user).taken.strftime(TIME_FORMAT),
        requires_known=record.requires_known,
        drift=[_drift(item) for item in record.drift],
        diff=None if previous is None else "\n".join(record.diff),
    )


# ----------------------------------------------------------------------------
def migration_plan(record) -> dict:
    """``config migrate``: what would move from the old directory to the
    new one, with each entry's mode, and each config.toml path pointed
    at the new directory. ``changes`` is false, and ``old`` null, where
    there is no old directory."""
    if record is None:
        return plan(
            "config migrate",
            changes=False,
            old=None,
            new=None,
            entries=[],
            references=[],
        )

    return plan(
        "config migrate",
        changes=True,
        old=str(record.old),
        new=str(record.new),
        entries=[
            {
                "path": str(entry.relative),
                "mode": entry.mode,
                "directory": entry.directory,
            }
            for entry in record.entries
        ],
        references=[
            {"key": item.key, "old": item.written, "new": item.replacement}
            for item in record.references
        ],
    )


# ----------------------------------------------------------------------------
def folder_rename_plan(record, alias_notice: bool) -> dict:
    """``rename-folder``: every folder that moves, whether each is
    subscribed now, the messages the folder holds, each rule's filing
    action that would be repointed, and the host's alias the new name is
    (:func:`folder_alias`). A rename always changes something;
    ``diff`` is null where no rule does, and the script is left alone."""
    return plan(
        "folder rename",
        changes=True,
        diff=change(record.rules_change, record.diff)["diff"],
        requested={"old": record.requested_old, "new": record.requested_new},
        old=record.old,
        new=record.new,
        delimiter=record.delimiter,
        messages=record.messages,
        folders=[
            {"old": move.old, "new": move.new, "subscribed": move.subscribed}
            for move in record.moves
        ],
        missing_parents=list(record.missing_parents),
        filters=[
            {"filter": item.rule, "old": item.old, "new": item.new}
            for item in record.retargets
        ],
        alias=folder_alias(record.alias, alias_notice),
        **activation(record),
    )


# ----------------------------------------------------------------------------
def restore_plan(
    record, filters_before: int | None, filters_after: int | None
) -> dict:
    """``filterset restore``: a backup file put whole over a filter set,
    the raw diff, and how many filters each side holds (null where one
    will not parse)."""
    return plan(
        "filterset restore",
        **change(record.changes, record.diff),
        source=str(record.source),
        filters_before=filters_before,
        filters_after=filters_after,
        **activation(record),
    )


# ----------------------------------------------------------------------------
def activation_plan(record) -> dict:
    """``filterset activate`` or ``filterset deactivate``: the filter set
    that runs now, and the one that runs once the change is made. Either
    is null where none does, and after a deactivate no filter runs on new
    mail."""
    return plan(
        record.command,
        changes=record.changes,
        active=record.active,
        filterset=record.script,
    )


# ----------------------------------------------------------------------------
def activation_result(record, backup: Path | None) -> dict:
    """What ``filterset activate`` or ``filterset deactivate`` did: the
    filter set that runs now, null where none does, and where the copy of
    the one stood down was written, null where none ran."""
    return _document(
        result={
            "command": record.command,
            "filterset": record.script,
            "backup": None if backup is None else str(backup),
        }
    )


# ----------------------------------------------------------------------------
def subscription_plan(command: str, record) -> dict:
    """``folder subscribe`` or ``folder unsubscribe``: the folder as asked
    for and as the server names it, and its subscription now."""
    return plan(
        command,
        changes=record.changes,
        requested=record.requested,
        folder=record.folder,
        delimiter=record.delimiter,
        subscribe=record.subscribe,
        subscribed_now=record.subscribed_now,
    )


# ----------------------------------------------------------------------------
def folder_alias(alias, notice: bool) -> dict | None:
    """The host's alias a folder is being named as, or null. ``notice`` is
    the ``folder_alias_notice`` setting: whether the user wants telling."""
    if alias is None:
        return None

    return {
        "name": alias.name,
        "role": alias.role,
        "reference": alias.reference,
        "notice": notice,
    }


# ----------------------------------------------------------------------------
def folder_creation_plan(record, alias_notice: bool) -> dict:
    """``folder create``: the folder, how it comes to exist, the levels
    above it the server is expected to make with it, and the host's alias
    it is named as (:func:`folder_alias`)."""
    return plan(
        "folder create",
        changes=record.changes,
        folder=folder_plan(record.target),
        subscribed_now=record.subscribed_now,
        missing_parents=list(record.missing_parents),
        alias=folder_alias(record.alias, alias_notice),
    )


# ----------------------------------------------------------------------------
def optimize_plan(record) -> dict:
    """``optimize-rules``: each rule to remove, move, or merge, and what
    was left alone for want of certainty. ``considered`` names the kinds
    of change looked for."""
    proposals = record.proposals

    return plan(
        "filter optimize",
        **change(record.changes, record.diff),
        considered=list(record.kinds),
        removals=[
            {"filter": item.rule, "covered_by": item.covered_by}
            for item in proposals.removals
        ],
        reorders=[
            {"filter": item.rule, "before": item.before}
            for item in proposals.reorders
        ],
        merges=[
            {
                "into": item.into,
                "absorbed": list(item.absorbed),
                "header": item.header,
                "match_type": item.match_type,
                "keys": list(item.keys),
            }
            for item in proposals.merges
        ],
        uncertain=[
            {
                "kind": item.kind,
                "filters": list(item.rules),
                "reason": item.reason,
            }
            for item in proposals.uncertain
        ],
        **activation(record),
    )


# ############################################################################
# Carrying a plan out
# ############################################################################


# ----------------------------------------------------------------------------
def script_change_result(
    command: str, name: str | None, record, backup: Path
) -> dict:
    """What a filter-set change did once carried out: the filter it
    changed, by the name it has once the change is made (null for a
    change to the whole set), the filter set, whether it is now the
    active one, and where the copy taken before the upload was
    written."""
    return _document(
        result={
            "command": command,
            "filter": name,
            "filterset": record.script,
            "activated": record.activate,
            "backup": str(backup),
        }
    )


# ----------------------------------------------------------------------------
def mail_result(record, mail) -> dict:
    """What ``filter apply`` did once carried out: how many messages were
    flagged, moved, deleted, and copied, from ``source`` to
    ``destination`` (empty where nothing is filed)."""
    return _document(
        result={
            "command": "filter apply",
            "source": mail.source,
            "destination": mail.destination,
            "flagged": record.flagged,
            "moved": record.moved,
            "deleted": record.deleted,
            "copied": record.copied,
        }
    )


# ----------------------------------------------------------------------------
def mail_folders_result(record, mail) -> dict:
    """What ``filter apply`` over several folders did: the totals, and
    each folder's counts in ``sources``, in the order carried out."""
    counts = ("flagged", "moved", "deleted", "copied")

    return _document(
        result={
            "command": "filter apply",
            "destination": mail.plans[0].destination if mail.plans else "",
            **{name: record.total(name) for name in counts},
            "sources": [
                {
                    "source": source,
                    **{name: getattr(result, name) for name in counts},
                }
                for source, result in record.results
            ],
        }
    )


# ----------------------------------------------------------------------------
def mark_result(record, result) -> dict:
    """What ``mail mark`` did once carried out: how many messages gained
    a flag and how many lost one, in ``folder``."""
    return _document(
        result={
            "command": "mail mark",
            "folder": record.folder,
            "added": result.added,
            "removed": result.removed,
        }
    )


# ----------------------------------------------------------------------------
def message_move_result(record, result) -> dict:
    """What ``mail move`` did: ``moved`` is 1 once the message is in
    ``destination``."""
    return _document(
        result={
            "command": "mail move",
            "folder": record.source,
            "destination": record.destination,
            "uid": record.uids[0],
            "moved": result.moved,
        }
    )


# ----------------------------------------------------------------------------
def group_move_result(record, result) -> dict:
    """What ``mail move`` of several did: how many of ``uids`` were
    ``moved`` to ``destination``."""
    return _document(
        result={
            "command": "mail move",
            "folder": record.mail.source,
            "destination": record.mail.destination,
            "uids": record.mail.uids,
            "moved": result.moved,
        }
    )


# ----------------------------------------------------------------------------
def message_delete_result(record, result) -> dict:
    """What ``mail delete`` did: how many messages were ``moved`` to
    ``destination``, or ``deleted`` for good."""
    return _document(
        result={
            "command": "mail delete",
            "folder": record.mail.source,
            "destination": record.mail.destination,
            "uids": record.mail.uids,
            "moved": result.moved,
            "deleted": result.deleted,
        }
    )


# ----------------------------------------------------------------------------
def reply_result(record, result) -> dict:
    """What ``mail reply`` did. To have one is to know the reply was sent.

    ``copy``'s ``kept`` and ``answered``'s ``marked`` are null where nobody
    knows. ``reason`` is null where it was done, and otherwise the plan's
    reason, or the code of ``error``, whose message says first that the
    reply was sent.
    """
    return _document(
        result={
            "command": "mail reply",
            "folder": record.original.folder,
            "uid": record.original.uid,
            "from": record.send.sender,
            "recipients": list(result.recipients),
            "sent": True,
            "copy": _copy_result(result.copy),
            "answered": _answered_result(result.answered),
        }
    )


# ----------------------------------------------------------------------------
def message_result(record, result) -> dict:
    """What ``mail send`` did. To have one is to know the message was sent.
    ``copy`` is as in :func:`reply_result`."""
    return _document(
        result={
            "command": "mail send",
            "from": record.send.sender,
            "recipients": list(result.recipients),
            "sent": True,
            "copy": _copy_result(result.copy),
        }
    )


# ----------------------------------------------------------------------------
def draft_save_result(record) -> dict:
    """What ``mail draft save`` did: ``uid`` is the draft's now. ``replaced``
    is null for a new draft, and otherwise what became of the earlier copy
    (:func:`_removal_result`)."""
    return _document(
        result={
            "command": "mail draft save",
            "folder": record.folder,
            "uid": record.uid,
            "uidvalidity": record.uidvalidity,
            "replaced": None
            if record.replaced is None
            else _removal_result(record.replaced),
        }
    )


# ----------------------------------------------------------------------------
def draft_send_result(record, result, removal) -> dict:
    """What ``mail draft send`` did. To have one is to know the message was
    sent. ``copy`` and ``answered`` are as in :func:`reply_result`, and
    ``draft`` is what became of the stored draft, with in ``notice`` what to
    tell the user where it may still be there (:func:`draft_left`)."""
    return _document(
        result={
            "command": "mail draft send",
            "folder": record.draft.folder,
            "uid": record.draft.uid,
            "from": record.send.sender,
            "recipients": list(result.recipients),
            "sent": True,
            "copy": _copy_result(result.copy),
            "answered": _answered_result(result.answered),
            "draft": {
                **_removal_result(removal),
                "notice": draft_left(record.removal, removal),
            },
        }
    )


# ----------------------------------------------------------------------------
def draft_discard_result(record) -> dict:
    """What ``mail draft discard`` did: the draft is gone."""
    return _document(
        result={
            "command": "mail draft discard",
            "folder": record.draft.folder,
            "uid": record.draft.uid,
            "removed": True,
        }
    )


# ----------------------------------------------------------------------------
def _removal_result(removal) -> dict:
    """``removed`` is true only where this removed the draft, and null where
    nobody knows. ``reason`` is null where it was removed, and otherwise as in
    ``RemovalResult``."""
    return {
        "removed": removal.removed,
        "reason": removal.reason or None,
        "error": _failure(removal.error),
    }


# ----------------------------------------------------------------------------
def _answered_result(answered) -> dict:
    return {
        "marked": answered.marked,
        "reason": answered.reason or None,
        "error": _failure(answered.error),
    }


# ----------------------------------------------------------------------------
def _copy_result(copy) -> dict:
    return {
        "kept": copy.kept,
        "folder": copy.folder or None,
        "reason": copy.reason or None,
        "error": _failure(copy.error),
    }


# ----------------------------------------------------------------------------
def baseline_save_result(record, path: Path) -> dict:
    """What ``server baseline save`` wrote: the host and the file."""
    return _document(
        result={
            "command": "server baseline save",
            "host": record.host,
            "path": str(path),
            "taken": record.record.taken.strftime(TIME_FORMAT),
        }
    )


# ----------------------------------------------------------------------------
def migration_result(record) -> dict:
    """What ``config migrate`` did: the two directories; each step was
    sent as it landed. ``restart`` is always true: a process reads its
    settings once, so only one started after the move reads what moved."""
    return _document(
        result={
            "command": "config migrate",
            "old": str(record.old),
            "new": str(record.new),
            "restart": True,
        }
    )


# ----------------------------------------------------------------------------
def backup_result(
    record, path: Path, filters: int | None, written: bool
) -> dict:
    """What ``filterset backup`` wrote, or would write where ``written``
    is false: the filter set, the file, and how many filters it holds
    (null where it will not parse)."""
    return _document(
        result={
            "command": "filterset backup",
            "filterset": record.script,
            "path": str(path),
            "filters": filters,
            "written": written,
        }
    )


# ----------------------------------------------------------------------------
def backups(entries) -> dict:
    """``filterset backups``: every backup in the backup directory, newest
    first; ``taken`` is UTC, and ``filters`` null where the file will not
    parse."""
    return _document(
        backups=[
            {
                "path": str(entry.path),
                "taken": entry.taken.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
                + "Z",
                "filterset": entry.filterset,
                "filters": entry.filters,
            }
            for entry in entries
        ]
    )


# ----------------------------------------------------------------------------
def folder_creation_result(record) -> dict:
    """What ``folder create`` achieved: the folder exists either way, and
    ``subscribe_error`` is why subscribing to it failed, where it did."""
    return _document(
        result={
            "command": "folder create",
            "folder": record.folder,
            "subscribed": record.subscribed,
            "subscribe_error": record.subscribe_error or None,
            "by_subscription": record.by_subscription,
        }
    )


# ----------------------------------------------------------------------------
def subscription_result(command: str, record) -> dict:
    """What ``folder subscribe`` or ``folder unsubscribe`` left: the
    folder, and whether it is subscribed now."""
    return _document(
        result={
            "command": command,
            "folder": record.folder,
            "subscribed": record.subscribe,
        }
    )


# ----------------------------------------------------------------------------
def folder_rename_result(record) -> dict:
    """What ``folder rename`` did, then what reading the account back
    found. ``ok`` is false where any check failed; a failed check's
    ``operation`` names the command that would set it right, given
    ``arguments``. ``backup`` is null where no filter changed.
    ``subscriptions_not_attempted`` are the subscription changes left once
    mailctl could not log in again."""
    plan_record = record.plan

    return _document(
        result={
            "command": "folder rename",
            "old": plan_record.old,
            "new": plan_record.new,
            "filterset": plan_record.script
            if plan_record.rules_change
            else None,
            "backup": None if record.backup is None else str(record.backup),
            "subscribed": list(record.subscribed),
            "unsubscribed": list(record.unsubscribed),
            "subscription_errors": list(record.subscription_errors),
            "subscriptions_not_attempted": [
                {"folder": change.folder, "subscribe": change.subscribe}
                for change in record.not_attempted
            ],
            "ok": record.ok,
            "checks": [
                {
                    "label": check.label,
                    "ok": check.ok,
                    "detail": check.detail or None,
                    "operation": check.operation or None,
                    "arguments": list(check.arguments),
                }
                for check in record.checks
            ],
        }
    )


# ----------------------------------------------------------------------------
def event(record) -> dict:
    """One step of a change, as it lands; ``kind`` says which, and the
    rest of the keys are that kind's."""
    if isinstance(record, events.ScriptBackedUp):
        body = {
            "kind": "filterset_backed_up",
            "filterset": record.script,
            "path": str(record.path),
        }

    elif isinstance(record, events.ScriptUploaded):
        body = {
            "kind": "filterset_uploaded",
            "filterset": record.script,
            "activated": record.activated,
        }

    elif isinstance(record, events.ScriptActivated):
        body = {"kind": "filterset_activated", "filterset": record.script}

    elif isinstance(record, events.FolderCreated):
        result = record.result
        body = {
            "kind": "folder_created",
            "folder": result.folder,
            "subscribed": result.subscribed,
            "subscribe_error": result.subscribe_error or None,
            "by_subscription": result.by_subscription,
        }

    elif isinstance(record, events.FolderRenamed):
        body = {
            "kind": "folder_renamed",
            "old": record.old,
            "new": record.new,
            "children": record.children,
        }

    elif isinstance(record, events.SubscriptionChanged):
        body = {
            "kind": "subscription_changed",
            "folder": record.folder,
            "subscribed": record.subscribed,
        }

    elif isinstance(record, events.MessageSent):
        body = {
            "kind": "message_sent",
            "recipients": record.recipients,
        }

    elif isinstance(record, migration.FileMoved):
        body = {
            "kind": "file_moved",
            "source": str(record.source),
            "destination": str(record.destination),
        }

    elif isinstance(record, migration.ReferenceRewritten):
        body = {
            "kind": "reference_rewritten",
            "key": record.reference.key,
            "new": record.reference.replacement,
            "rewritten": record.rewritten,
        }

    elif isinstance(record, migration.OldDirRemoved):
        body = {"kind": "old_dir_removed", "path": str(record.path)}

    else:
        raise TypeError(f"no JSON mapping for {type(record).__name__}")

    return _document(event=body)


# ----------------------------------------------------------------------------
def alert(half: str, record: events.ServerAlert) -> dict:
    """An alert or a warning a server sent; ``channel`` is the half it
    came from, and ``text`` the server's own words."""
    return _document(
        alert={
            "channel": CHANNELS.get(half, half),
            "kind": record.kind,
            "text": record.text,
        }
    )


# ############################################################################
# Shared records
# ############################################################################


# ----------------------------------------------------------------------------
def _drift(item) -> dict:
    return {
        "severity": item.severity,
        "kind": item.kind,
        "half": item.half,
        "name": item.name,
        "before": item.before,
        "after": item.after,
    }


# ----------------------------------------------------------------------------
def _summary(item) -> dict:
    return {
        "uid": item.uid,
        "received": _received(item.date),
        "size": item.size,
        "flags": list(item.flags),
        "has_attachments": item.has_attachments,
        "from": item.sender,
        "subject": item.subject,
        "folder": item.folder,
    }


# ----------------------------------------------------------------------------
def _received(value: str) -> str | None:
    """ISO 8601, local time; null where the server gave no date.

    A provider writing some other form has it passed through unchanged
    rather than dropped.
    """
    if not value:
        return None

    try:
        return datetime.strptime(value, RECEIVED_FORMAT).isoformat()

    except ValueError:
        return value


# ----------------------------------------------------------------------------
def _rule(rule, steps) -> dict:
    """A rule; ``position`` counts from 1, as ``rules`` and ``move-rule``
    show it. ``actions`` are the host's own names for what it does, and
    ``steps`` the same in neutral terms (``step``)."""
    return {
        "position": rule.index + 1,
        "name": rule.name,
        "disabled": rule.disabled,
        "stops": rule.stops,
        "combinator": rule.combinator,
        "tests": [
            {
                "header": test.header,
                "match_type": test.match_type,
                "keys": list(test.keys),
                "comparator": test.comparator,
            }
            for test in rule.tests
        ],
        "actions": list(rule.actions),
        "steps": [step(item) for item in steps],
        "unmodelled": list(rule.unmodelled),
    }


# ----------------------------------------------------------------------------
def step(record) -> dict:
    """One thing a filter does: ``kind`` is a ``STEP_KINDS`` value.
    ``argument`` is the folder filed into or the flags added or removed,
    space-separated, null for a step that acts with neither; for ``other``
    it is the action's name as the host writes it, the filter's own text,
    since no neutral word exists for it. ``creates`` is whether a ``file`` step
    also creates its folder as mail arrives."""
    return {
        "kind": STEP_KINDS[record.kind],
        "argument": record.argument,
        "creates": record.creates,
    }


# ----------------------------------------------------------------------------
def _shadow(finding) -> dict:
    """``certainty`` is ``certain`` (decided) or ``possible`` (suspected)."""
    return {
        "certainty": finding.certainty,
        "broad": finding.broad,
        "narrow": finding.narrow,
        "reason": finding.reason,
    }
