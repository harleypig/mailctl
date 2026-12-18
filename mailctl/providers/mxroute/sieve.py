"""MXroute's side of ManageSieve: its policy, its webmail, its login advice.

The layer-1 ``managesieve`` library knows the protocol and Sieve. What
lives here is what MXroute has decided or ships: ``redirect`` refused in
favour of its forwarders, rule names in the dialect of Roundcube (the
webmail it runs), and ``disabled_extensions`` checked against what a rule
needs.

It is also where the provider's translation to Sieve happens: a neutral
``ActionSpec`` becomes Sieve action tuples, and a neutral placement or diff
crosses to and from the component's own records. All of it is offline: it
is the dialect's (``dialect.py``), and the ManageSieve connection is the
transport's (``managesieve.py``).
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import overload

from sievelib import factory

from ... import MailctlError
from ...components.managesieve import script as _script
from ...components.managesieve.emit import (
    KNOWN_EXTENSIONS,
    REQUIRED_EXTENSIONS,
    emitted_extensions,
)
from ...components.managesieve.script import (
    SIEVELIB_NAME_MARKER,
    UNIMPLEMENTED_ACTIONS,
    NameDialect,
    rewrite_hash_comments,
)
from ...config import DEFAULT, Config, Source
from ...criteria import Criteria, escape_sieve_string
from ...rules import Rule, Slot, rule_from_criteria
from ..base import (
    DISCARD,
    FILEINTO,
    FLAG,
    KEEP,
    OTHER,
    STOP,
    UNFLAG,
    ActionSpec,
    ActionStep,
    DisplayDiff,
    ExtensionState,
    FolderReference,
    Placement,
)

__all__ = [
    "DIFF_LABEL",
    "MXROUTE_FORBIDDEN_ACTIONS",
    "ROUNDCUBE_DIALECT",
    "ROUNDCUBE_NAME_MARKER",
    "candidate_rule",
    "check_criteria_extensions",
    "check_disabled_extensions",
    "check_rule_extensions",
    "component_placement",
    "describe_actions",
    "disable_rule",
    "display_diff",
    "enable_rule",
    "folder_references",
    "merge_rule",
    "move_rule",
    "parse_script",
    "reject_actions",
    "remove_rule",
    "rename_rule",
    "render_script",
    "report_extensions",
    "required_extensions",
    "retarget_folders",
    "sieve_actions",
]

# The language a diff of this host's rule set is written in, as a JSON
# plan labels it.
DIFF_LABEL = "sieve"

# Confirmed disabled by MXroute, from MXroute's own blog (2024-03-22):
# they "decided to disable the ability for users to create redirect sieve
# filters" because their real forwarders are designed to handle SRS
# properly. This one is a documented policy, not a capability, so it will
# not show up as a missing extension -- refusing it here is the only way to
# catch it before the server does.
#
# The message names BOTH routes deliberately. The Terraform resource is the
# as-code path and the one that will age best -- MXroute is phasing
# DirectAdmin out as a user interface, so panel-shaped instructions may go
# stale while the API-backed resource will not. But a domain that is not
# under Terraform yet has only the panel, and that reader is exactly the one
# hitting this error. Naming both costs a clause.
MXROUTE_FORBIDDEN_ACTIONS = {
    "redirect": (
        "MXroute disables the Sieve 'redirect' action server-side (their "
        "2024-03-22 announcement). Their own forwarders are built to handle "
        "SRS correctly, which a Sieve redirect does not -- so set up a "
        "forwarder in the control panel, or with the 'mxroute_forwarder' "
        "Terraform resource, instead."
    ),
}

# Two dialects name a rule in a Sieve script, and mailctl has to read both
# and write one.
#
# `# Filter: NAME` is sievelib's, and the only one its parser recognises.
# `# rule:[NAME]` is Roundcube's managesieve plugin's -- and Roundcube is the
# webmail MXroute actually ships, so it is the form already sitting in the
# account's active script.
#
# Read: both, because a name that reaches the parser under only one of them
# is a name that gets replaced by "Unnamed rule N" -- and the name is what
# --replace and remove-rule identify a rule by, so losing it turns "update
# the rule I named" into "append a second rule that never fires".
#
# Write: `# rule:[NAME]`. Interoperating with the webmail on the host beats
# matching the library's internal default: rules mailctl writes stay
# visible and editable in the panel's filter UI, and rules the user wrote
# there keep their names through a merge.
ROUNDCUBE_NAME_MARKER = re.compile(r"#\s*rule:\[(?P<name>.+)\]")


# ############################################################################
# Refusals -- the actions mailctl will not emit here
# ############################################################################


# ----------------------------------------------------------------------------
def reject_actions(requested: Iterable[str]) -> None:
    """Refuse actions this tool will not generate, and say why.

    ``redirect`` is refused because MXroute has publicly disabled it -- a
    policy, so the alternative is named. The rest are simply not
    implemented here, and mailctl has no evidence either way about whether
    this server supports them.
    """
    requested = set(requested)

    for name, explanation in MXROUTE_FORBIDDEN_ACTIONS.items():
        if name in requested:
            raise MailctlError(explanation, code="forbidden_action")

    for name, label in UNIMPLEMENTED_ACTIONS.items():
        if name in requested:
            raise MailctlError(
                f"mailctl does not generate the Sieve '{label}' action. "
                f"This is a conservative choice of ours, not a documented "
                f"MXroute restriction -- the MXroute control panel is where "
                f"this feature lives if you need it.",
                code="unimplemented_action",
                fields={"operation": "server test"},
            )


# ############################################################################
# Translation -- the neutral actions, as Sieve
# ############################################################################


# ----------------------------------------------------------------------------
def sieve_actions(spec: ActionSpec, folder: str, use_create: bool) -> list:
    """Build the sievelib action tuples for the requested actions.

    Flags are emitted before ``fileinto`` so the delivered copy carries
    them, and ``stop`` last so later rules do not also fire.
    """
    actions = _action_tuples(spec, folder, use_create)

    if not actions:
        raise MailctlError("no action requested", code="no_action")

    if spec.stop:
        actions.append(("stop",))

    return actions


# ----------------------------------------------------------------------------
def _action_tuples(spec: ActionSpec, folder: str, use_create: bool) -> list:
    """The actions ahead of ``stop``; empty when nothing was asked for."""
    actions: list[tuple] = []

    for flag in spec.flags:
        actions.append(("addflag", escape_sieve_string(flag)))

    if spec.discard:
        actions.append(("discard",))

    elif folder:
        if use_create:
            actions.append(
                ("fileinto", ":create", escape_sieve_string(folder))
            )

        else:
            actions.append(("fileinto", escape_sieve_string(folder)))

    if spec.keep:
        actions.append(("keep",))

    return actions


# ----------------------------------------------------------------------------
def describe_actions(actions: Iterable) -> tuple[ActionStep, ...]:
    """Sieve actions as the neutral steps a person is told they take.

    ``actions`` are action tuples as :func:`sieve_actions` makes them, a
    read rule's as ``Rule.commands`` holds them, or a rule's action names
    alone, as ``Rule.actions`` holds them. Sieve
    escaping is undone: the step says ``\\Seen``, the flag the user asked
    for, not the ``\\\\Seen`` the source has to hold. An action with no
    neutral kind is named in Sieve's own word.
    """
    steps = []

    for action in actions:
        name, *arguments = action if isinstance(action, tuple) else (action,)
        creates = ":create" in arguments
        values = [
            _unescape_sieve_string(str(part))
            for part in arguments
            if not str(part).startswith(":")
        ]
        kind = _ACTION_KINDS.get(name)

        # A flag action's list of flags is one argument, space-separated as
        # imap4flags reads a string of several (RFC 5232 section 3).
        if kind in (FLAG, UNFLAG):
            argument = " ".join(values) or None

        else:
            argument = values[-1] if values else None

        if kind is None:
            steps.append(ActionStep(OTHER, name))

        else:
            steps.append(ActionStep(kind, argument, creates))

    return tuple(steps)


# Each Sieve action with a neutral kind (RFC 5228 section 4, RFC 5232).
_ACTION_KINDS = {
    "fileinto": FILEINTO,
    "discard": DISCARD,
    "keep": KEEP,
    "stop": STOP,
    "addflag": FLAG,
    "setflag": FLAG,
    "removeflag": UNFLAG,
}


# ############################################################################
# Reading -- a saved rule, back into the neutral criteria and actions
# ############################################################################


# The match types a rule's tests may use, as the criteria name them.
_MATCH_TYPES = {":contains": "contains", ":is": "is", ":matches": "matches"}

# The comparator mailctl writes, by leaving it out (RFC 5228 section 2.7.3).
_DEFAULT_COMPARATOR = "i;ascii-casemap"


# ----------------------------------------------------------------------------
def read_filter(text: str, name: str) -> tuple[Criteria, ActionSpec]:
    """The criteria and actions of the rule called ``name``, as they stand.

    Refused, coded ``no_such_filter``, where no rule has the name, and
    coded ``filter_not_modelled`` where the rule is switched off or does
    something the criteria and actions cannot say; ``fields.why`` says
    what.
    """
    entry = next(
        (item for item in parse_script(text).filters if item["name"] == name),
        None,
    )

    if entry is None:
        raise MailctlError(
            f"no filter named {name!r} in the active filter set",
            code="no_such_filter",
            fields={"filter": name},
        )

    content = entry["content"]

    try:
        criteria = _read_criteria(content.arguments.get("test"))
        spec = _read_actions(content.children)

    except _NotModelled as exc:
        raise MailctlError(
            f"filter {name!r} cannot be applied to mail already delivered: "
            f"{exc}",
            code="filter_not_modelled",
            fields={"filter": name, "why": str(exc)},
        ) from exc

    return criteria, spec


class _NotModelled(Exception):
    """A part of a rule the criteria or the actions cannot say."""


# ----------------------------------------------------------------------------
def _strings(argument) -> list[str]:
    """A string or string list argument's values, unquoted and unescaped."""
    items = argument if isinstance(argument, list) else [argument]

    return [_unescape_sieve_string(_unquoted(str(item))) for item in items]


# ----------------------------------------------------------------------------
def _unquoted(text: str) -> str:
    """A quoted string's text: one quote off each end, never an escaped
    quote the value ends with."""
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return text[1:-1]

    return text


# ----------------------------------------------------------------------------
def _read_criteria(test) -> Criteria:
    """A rule's condition as criteria: a flat ``anyof`` or ``allof`` of
    ``header`` and ``body`` tests, sharing one match type."""
    name = getattr(test, "name", None)

    if name == "false":
        raise _NotModelled("it is switched off")

    tests = test.arguments["tests"] if name in ("anyof", "allof") else [test]
    criteria = Criteria(match="all" if name == "allof" else "any")
    compares = set()

    for each in tests:
        arguments = each.arguments
        keys = _strings(arguments.get("key-list"))
        compares.add(_MATCH_TYPES.get(arguments.get("match-type", ":is")))
        comparator = _strings(
            each.extra_arguments.get("comparator", _DEFAULT_COMPARATOR)
        )

        if comparator != [_DEFAULT_COMPARATOR]:
            raise _NotModelled(f"a test compares by {comparator[0]}")

        if "" in keys:
            raise _NotModelled("a test compares with an empty value")

        if each.name == "header":
            headers = _strings(arguments.get("header-names"))

            if name == "allof" and len(headers) * len(keys) > 1:
                raise _NotModelled("a test inside allof matches either of two")

            for header in headers:
                for key in keys:
                    criteria.add(header, key)

        elif each.name == "body" and arguments.get("body-transform") in (
            None,
            ":text",
        ):
            if name == "allof" and len(keys) > 1:
                raise _NotModelled("a test inside allof matches either of two")

            criteria.body.extend(keys)

        else:
            raise _NotModelled(f"it uses the {each.name!r} test")

    if None in compares or len(compares) > 1:
        raise _NotModelled("its tests do not share one match type")

    try:
        return replace(criteria, compare=compares.pop())

    except MailctlError as exc:
        raise _NotModelled(str(exc)) from exc


# ----------------------------------------------------------------------------
def _flag_list(arguments):
    """A flag action's flags. sievelib 1.5 parses a lone flag list as the
    optional variable name (RFC 5232 section 3), so that is the list where
    no other was given; given beside one, it is a variable, and refused."""
    if "list-of-flags" not in arguments:
        return arguments["variable-name"]

    if "variable-name" in arguments:
        raise _NotModelled("a flag action keeps its flags in a variable")

    return arguments["list-of-flags"]


# ----------------------------------------------------------------------------
def _read_actions(children) -> ActionSpec:
    """A rule's actions as the existing-mail pass takes them; ``stop``
    means nothing to mail already delivered, so it is dropped."""
    fileinto = None
    discard = keep = False
    flags: list[str] = []

    for action in children:
        arguments = action.arguments

        if action.name == "fileinto":
            fileinto = _strings(arguments["mailbox"])[0]
            keep = keep or "copy" in arguments

        elif action.name in ("addflag", "setflag"):
            # setflag replaces a message's flags, and on delivery a new
            # message has none, so what it means there is these flags
            # added. Replacing them on mail already read would drop \Seen.
            flags += _strings(_flag_list(arguments))

        elif action.name == "discard":
            discard = True

        elif action.name == "keep":
            keep = True

        elif action.name != "stop":
            raise _NotModelled(f"it uses the {action.name!r} action")

    return ActionSpec(
        fileinto=fileinto, discard=discard, flags=tuple(flags), keep=keep
    )


# ----------------------------------------------------------------------------
def _unescape_sieve_string(value: str) -> str:
    """Reverse ``escape_sieve_string`` for display purposes only."""
    return value.replace('\\"', '"').replace("\\\\", "\\")


# ----------------------------------------------------------------------------
def required_extensions(
    spec: ActionSpec, folder: str, use_create: bool
) -> set[str]:
    """Return the Sieve extensions the generated rule will need.

    ``folder`` is the resolved target, so a folder that came from
    ``Config.default_folder`` rather than ``spec.fileinto`` counts too.
    """
    return emitted_extensions(_action_tuples(spec, folder, use_create))


# ----------------------------------------------------------------------------
def candidate_rule(name: str, criteria: Criteria, actions: list) -> Rule:
    """Read Sieve action tuples back as the neutral rule they make."""
    stops = any(action[0] == "stop" for action in actions)
    action_names = tuple(action[0] for action in actions)

    return rule_from_criteria(name, criteria, action_names, stops=stops)


# ############################################################################
# disabled_extensions -- what the server advertises, less what is disabled
# ############################################################################


# ----------------------------------------------------------------------------
def check_disabled_extensions(config: Config) -> None:
    """Refuse a disabled_extensions entry mailctl does not know.

    A typo would otherwise disable nothing and say nothing, which is the
    one outcome a switch must not have.
    """
    unknown = sorted(config.disabled_extensions - set(KNOWN_EXTENSIONS))

    if unknown:
        raise MailctlError(
            f"disabled_extensions: unknown Sieve extension(s) "
            f"{', '.join(repr(name) for name in unknown)} "
            f"(from {disabled_source(config).describe()}). Known: "
            f"{', '.join(KNOWN_EXTENSIONS)}",
            code="setting_invalid",
            fields={"setting": "disabled_extensions"},
        )


# ----------------------------------------------------------------------------
def disabled_source(config: Config) -> Source:
    """Where disabled_extensions came from; a hand-built Config has none."""
    return config.sources.get("disabled_extensions", Source(DEFAULT))


# ----------------------------------------------------------------------------
def disabled_message(config: Config, names: Iterable[str]) -> str:
    """Name what is disabled and the setting that disabled it."""
    names = sorted(names)
    listed = ", ".join(repr(name) for name in names)
    noun = "extension" if len(names) == 1 else "extensions"
    verb = "is" if len(names) == 1 else "are"

    return (
        f"the Sieve {noun} {listed} {verb} disabled by mailctl "
        f"(disabled_extensions, from {disabled_source(config).describe()})"
    )


# ----------------------------------------------------------------------------
def check_rule_extensions(config: Config, actions: list) -> None:
    """Refuse actions needing an extension disabled_extensions turns off.

    Checked at plan and again at execute, so a plan made under one
    setting is not carried out under another.
    """
    blocked = emitted_extensions(actions) & config.disabled_extensions

    if blocked:
        it = "it" if len(blocked) == 1 else "them"

        raise MailctlError(
            f"{disabled_message(config, blocked)}, and this filter needs "
            f"{it}. Drop the action that needs {it}, or take {it} out of "
            f"disabled_extensions.",
            code="extension_disabled",
        )


# ----------------------------------------------------------------------------
def check_criteria_extensions(
    config: Config, criteria: Criteria, advertised: Iterable[str]
) -> None:
    """Refuse criteria needing an extension that is disabled or missing.

    Unlike an action, a test has no fallback: a ``body`` test the server
    cannot run would be rejected at upload, or accepted and never match.
    So a missing extension is refused here, naming it, rather than left to
    CHECKSCRIPT; the same criteria still work for ``search`` and
    ``apply``, which never write Sieve.
    """
    needed = emitted_extensions((), criteria.sieve_conditions())
    blocked = needed & config.disabled_extensions

    if blocked:
        it = "it" if len(blocked) == 1 else "them"

        raise MailctlError(
            f"{disabled_message(config, blocked)}, and this filter's criteria "
            f"need {it}. Drop the criterion that needs {it}, or take {it} "
            f"out of disabled_extensions.",
            code="extension_disabled",
        )

    listed = {name.lower() for name in advertised}
    missing = sorted(name for name in needed if name.lower() not in listed)

    if missing:
        noun = "extension" if len(missing) == 1 else "extensions"

        raise MailctlError(
            f"the server does not advertise the Sieve {noun} "
            f"{', '.join(repr(name) for name in missing)}, which this "
            f"filter's criteria need, so it cannot be saved as a filter.",
            code="extension_missing",
            fields={
                "operations": ("server test", "mail search", "filter apply")
            },
        )


# ----------------------------------------------------------------------------
def report_extensions(
    capabilities: Iterable[str], config: Config
) -> list[ExtensionState]:
    """One state per extension mailctl knows or the server lists, by name.

    A server-listed name mailctl does not know is never disabled:
    ``check_disabled_extensions`` refuses such a name before this runs.
    """
    advertised = {name.lower() for name in capabilities}
    origin = disabled_source(config)

    return [
        ExtensionState(
            name,
            name in advertised,
            name in REQUIRED_EXTENSIONS,
            origin if name in config.disabled_extensions else None,
        )
        for name in sorted(advertised | set(KNOWN_EXTENSIONS))
    ]


# ############################################################################
# The Roundcube name dialect
# ############################################################################


# ----------------------------------------------------------------------------
def _to_sievelib_names(text: str) -> str:
    """Rewrite Roundcube name markers into the form sievelib recognises."""

    def translate(comment: str) -> str | None:
        match = ROUNDCUBE_NAME_MARKER.fullmatch(comment.strip())

        if match is None:
            return None

        return f"{SIEVELIB_NAME_MARKER}{match['name']}"

    return rewrite_hash_comments(text, translate)


# ----------------------------------------------------------------------------
def _to_roundcube_names(text: str) -> str:
    """Rewrite sievelib's name markers into Roundcube's form."""

    def translate(comment: str) -> str | None:
        stripped = comment.strip()

        if not stripped.startswith(SIEVELIB_NAME_MARKER):
            return None

        name = stripped[len(SIEVELIB_NAME_MARKER) :]

        if not name:
            return None

        return f"# rule:[{name}]"

    return rewrite_hash_comments(text, translate)


ROUNDCUBE_DIALECT = NameDialect(
    read=_to_sievelib_names, write=_to_roundcube_names
)


# ############################################################################
# Script handling in MXroute's dialect
# ############################################################################


# ----------------------------------------------------------------------------
def parse_script(text: str) -> factory.FiltersSet:
    """Parse a script, reading Roundcube's rule names as well as sievelib's."""
    return _script.parse_script(text, ROUNDCUBE_DIALECT)


# ----------------------------------------------------------------------------
def render_script(filters: factory.FiltersSet) -> str:
    """Render a filter set with rule names in Roundcube's form."""
    return _script.render_script(filters, ROUNDCUBE_DIALECT)


# ----------------------------------------------------------------------------
def merge_rule(
    existing: str,
    name: str,
    conditions: list[tuple],
    actions: list[tuple],
    matchtype: str = "anyof",
    replace: bool = False,
    placement: Placement | None = None,
) -> str:
    """``managesieve.merge_rule``, with Roundcube's rule names."""
    return _script.merge_rule(
        existing,
        name,
        conditions,
        actions,
        matchtype,
        replace,
        component_placement(placement),
        ROUNDCUBE_DIALECT,
    )


# ----------------------------------------------------------------------------
def remove_rule(existing: str, name: str) -> str:
    """``managesieve.remove_rule``, with Roundcube's rule names."""
    return _script.remove_rule(existing, name, ROUNDCUBE_DIALECT)


# ----------------------------------------------------------------------------
def rename_rule(existing: str, old: str, new: str) -> str:
    """``managesieve.rename_rule``, with Roundcube's rule names."""
    return _script.rename_rule(existing, old, new, ROUNDCUBE_DIALECT)


# ----------------------------------------------------------------------------
def disable_rule(existing: str, name: str) -> str:
    """``managesieve.disable_rule``, with Roundcube's rule names."""
    return _script.disable_rule(existing, name, ROUNDCUBE_DIALECT)


# ----------------------------------------------------------------------------
def enable_rule(existing: str, name: str) -> str:
    """``managesieve.enable_rule``, with Roundcube's rule names."""
    return _script.enable_rule(existing, name, ROUNDCUBE_DIALECT)


# ----------------------------------------------------------------------------
def move_rule(existing: str, name: str, placement: Placement) -> str:
    """``managesieve.move_rule``, with Roundcube's rule names."""
    return _script.move_rule(
        existing, name, component_placement(placement), ROUNDCUBE_DIALECT
    )


# ----------------------------------------------------------------------------
def rearrange_rules(existing: str, layout: Iterable[Slot]) -> str:
    """``managesieve.rearrange_rules``, with Roundcube's rule names."""
    return _script.rearrange_rules(
        existing,
        [(slot.index, slot.absorbs) for slot in layout],
        ROUNDCUBE_DIALECT,
    )


# ----------------------------------------------------------------------------
def folder_references(existing: str) -> list[FolderReference]:
    """Every ``fileinto`` in a script, by Roundcube's rule names."""
    return [
        FolderReference(rule, folder)
        for rule, folder in _script.fileinto_targets(parse_script(existing))
    ]


# ----------------------------------------------------------------------------
def retarget_folders(existing: str, renames: Mapping[str, str]) -> str:
    """``managesieve.retarget_fileinto``: a byte-level edit, so the names
    need no translating."""
    return _script.retarget_fileinto(existing, renames)


# ----------------------------------------------------------------------------
def display_diff(before: str, after: str, name: str = "sieve") -> DisplayDiff:
    """``managesieve.display_diff``, with Roundcube's rule names."""
    diff = _script.display_diff(before, after, name, ROUNDCUBE_DIALECT)

    return DisplayDiff(diff.text, diff.reformats, DIFF_LABEL)


# ----------------------------------------------------------------------------
@overload
def component_placement(value: Placement) -> _script.Placement: ...


@overload
def component_placement(value: None) -> None: ...


def component_placement(value: Placement | None) -> _script.Placement | None:
    """A neutral placement, as the ManageSieve component takes it."""
    if value is None:
        return None

    return _script.Placement(value.where, value.anchor)
