"""Rule sets as the server stores them: read, chosen, and uploaded.

The one upload path, ``upload_script``, is where the backup before every
upload is taken; every rule change and every restore goes through it. The
transport reads and stores; the backup and the order of the steps are
here.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import MailctlError
from ..config import Config, check_backup_location
from ..engine import Session
from ..providers.base import Provider
from .backup_files import write_backup
from .events import (
    EventSink,
    ScriptActivated,
    ScriptBackedUp,
    ScriptUploaded,
)

DEFAULT_SCRIPT_NAME = "mailctl"

# The script an account got under the tool's old name. It is still ours: an
# account holding it, with nothing active, has it reused rather than a
# second script created beside it.
LEGACY_SCRIPT_NAME = "mxfilter"

# What the filterset commands need, in words, when a provider cannot.
FILTER_SETS = (
    "list, show, back up, restore, or activate one of several filter sets"
)


# ############################################################################
# Reading scripts
# ############################################################################


@dataclass(frozen=True)
class ScriptText:
    """One script's source, exactly as the server holds it.

    ``provider``'s dialect reads it; it is not part of the value.
    """

    name: str
    source: str
    provider: Provider | Session = field(compare=False, repr=False)

    # ------------------------------------------------------------------------
    def rule_names(self) -> list[str]:
        """Parse on demand, so an unparseable script can still be shown."""
        return self.provider.dialect.rule_names(self.source)


# ----------------------------------------------------------------------------
def require_filter_sets(session: Session) -> None:
    """Refuse working with filter sets by name on a provider that does not
    declare ``rule_sets``: listing, showing, backing up, or restoring one.

    Held here rather than by the front-end hiding the commands, so every
    front-end meets the same refusal (#219).
    """
    # ``rules`` imports this module at its top, so the import waits until
    # both are loaded, whichever loads first.
    from .rules import require_capability

    require_capability(session, "rule_sets", FILTER_SETS)


# ----------------------------------------------------------------------------
def list_scripts(session: Session) -> tuple[str | None, list[str]]:
    """Return ``(active, others)``."""
    require_filter_sets(session)

    return session.transport.list_rule_sets()


# ----------------------------------------------------------------------------
def read_script(session: Session, name: str | None = None) -> ScriptText:
    """Return a named script, or the active one."""
    require_filter_sets(session)

    name = name or session.transport.active_rule_set()

    if not name:
        raise MailctlError(
            "no active filter set; name one explicitly",
            code="filterset_unnamed",
        )

    return ScriptText(name, session.transport.read_rule_set(name), session)


# ----------------------------------------------------------------------------
def require_not_empty(name: str, source: str) -> None:
    """Refuse to edit the filter set ``name`` where ``source`` holds
    nothing to edit."""
    if not source.strip():
        raise MailctlError(
            f"filter set {name!r} is empty",
            code="filterset_empty",
            fields={"filterset": name},
        )


# ############################################################################
# Writing a script
# ############################################################################


# ----------------------------------------------------------------------------
def fetch_active(
    session: Session, requested: str | None = None
) -> tuple[str, str, str | None]:
    """Return ``(script_name, source, active)`` for the script to edit.

    ``active`` is the name of the script the server runs now, or None.

    The name always comes from LISTSCRIPTS and is written back to. It is
    never guessed: whatever the webmail's managesieve plugin calls its
    script is a server-side config value (``managesieve_script_name``) that
    nothing about the account exposes, so a guess would create a *second*
    script and quietly leave the real one in charge. MXroute has also said
    it intends to move off DirectAdmin, Crossbox, and Roundcube, and is
    mid-migration from Dovecot 2.3 to 2.4 -- what is discovered at runtime
    survives that, and a hardcoded name would not.

    With nothing active and nothing requested, a script mailctl wrote under
    its old name (``LEGACY_SCRIPT_NAME``) is picked up again, so an account
    set up before the rename does not grow a duplicate beside it.
    ``DEFAULT_SCRIPT_NAME`` is used only when there is neither.
    """
    transport = session.transport
    active = transport.active_rule_set()
    _active, others = transport.list_rule_sets()

    fallback = (
        LEGACY_SCRIPT_NAME
        if LEGACY_SCRIPT_NAME in others
        else DEFAULT_SCRIPT_NAME
    )
    name = requested or active or fallback

    return (name, _stored_source(session, name, active, others), active)


# ----------------------------------------------------------------------------
def _stored_source(
    session: Session, name: str, active: str | None, others: list[str]
) -> str:
    """The source the server holds as ``name``; empty when it holds none,
    which is what a plan for a script not yet created was made from."""
    if name == active or name in others:
        return session.transport.read_rule_set(name)

    return ""


# ----------------------------------------------------------------------------
def require_unchanged(
    session: Session, name: str, before: str, active: str | None
) -> str:
    """Refuse unless the server still holds ``before`` as ``name``, and
    still runs ``active``.

    A plan is made from the script as it was read; anything that changed
    it since -- the webmail's filter UI, another run, a second client --
    would be overwritten by the upload and missing from the backup, which
    is ADR 0002's failure by another road. Byte-identical, so no parse is
    needed and a restore over an unparseable script is held to it too.

    ``active`` is the script the server ran when the plan was made, and
    whether the upload activates ``name`` was decided from it
    (:func:`activates`). A switch made since would be undone by that
    activation, or an edit planned as not live would go live, and neither
    plan said so (#308). Returns what was read.
    """
    now, others = session.transport.list_rule_sets()

    if now != active:
        raise MailctlError(
            f"the active filter set changed on the server after this "
            f"change was planned (it was {_named(active)} then and is "
            f"{_named(now)} now), so nothing was sent and the switch made "
            f"there is kept. Plan the change again against what it runs "
            f"now.",
            code="filterset_changed",
            fields={"operation": "filterset list", "arguments": ()},
        )

    current = _stored_source(session, name, now, others)

    if current != before:
        raise MailctlError(
            f"the filter set {name!r} changed on the server after this "
            f"change was planned, so nothing was sent and the change made "
            f"there is kept. Plan the change again against what it holds "
            f"now.",
            code="filterset_changed",
            fields={"operation": "filterset show", "arguments": (name,)},
        )

    return current


# ----------------------------------------------------------------------------
def _named(active: str | None) -> str:
    return "none" if active is None else repr(active)


# ----------------------------------------------------------------------------
def activates(name: str, active: str | None, requested: bool) -> bool:
    """Whether uploading ``name`` should also make it the active script.

    Only one script runs, so switching it is a change of its own and is
    never a side effect of editing another: ``--filterset other`` edits
    ``other`` and leaves the running script alone unless activation was
    asked for. With nothing active, activating is the only way the upload
    does anything at all.
    """
    return requested or active is None or name == active


# ----------------------------------------------------------------------------
def upload_script(
    session: Session,
    config: Config,
    name: str,
    before: str,
    after: str,
    on_event: EventSink | None = None,
    before_put: Callable[[], object] | None = None,
    *,
    active: str | None,
    activate: bool,
) -> Path:
    """Back up, validate, and upload a script; activate it if asked.

    ``activate`` has no default: whether the upload also switches which
    script the server runs is decided by the plan (``activates``), and a
    caller that forgot to pass it would otherwise switch it silently.

    ``active``, the script the server ran when the plan was made, has no
    default for the same reason: it is what the check below compares.

    The server's copy is read again first and the upload refused, coded
    ``filterset_changed``, unless it is still ``before`` byte for byte and
    the server still runs ``active`` (:func:`require_unchanged`); what was
    read is what is backed up.

    The backup is written, and announced, before the server sees anything,
    so a rejected upload still leaves the user knowing where the copy is.
    ``before_put`` runs once CHECKSCRIPT has accepted the new script and
    before it is stored -- the point where a prerequisite is worth making.
    The transport only reports each step's success or failure; a failed
    step raises and nothing after it runs.
    """
    emit = on_event or (lambda event: None)
    transport = session.transport

    target = session.dialect.backup_path(name, config.backup_dir)
    check_backup_location(config, target, "backup_dir")

    current = require_unchanged(session, name, before, active)
    path = write_backup(current, target, numbered=True)
    emit(ScriptBackedUp(name, path))

    transport.check_rule_set(after)

    if before_put:
        before_put()

    transport.store_rule_set(name, after)

    if activate:
        transport.activate_rule_set(name)

    emit(ScriptUploaded(name, activate))

    return path


# ############################################################################
# Switching the script that runs
# ############################################################################


@dataclass(frozen=True)
class ActivationPlan:
    """A switch of the script the server runs, with nothing uploaded.

    ``script`` runs once the switch is made, None where none will;
    ``active`` runs now, None where none does. ``command`` is the
    command's path, ``filterset activate`` or ``filterset deactivate``.
    """

    command: str
    script: str | None
    active: str | None

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return self.script != self.active


# ----------------------------------------------------------------------------
def plan_activate(session: Session, name: str) -> ActivationPlan:
    """Work out making the stored script ``name`` the one that runs,
    without doing it. A name the server does not hold is refused, coded
    ``no_such_filterset``: activating it would run nothing it shows."""
    require_filter_sets(session)

    active, others = session.transport.list_rule_sets()

    if name != active and name not in others:
        raise MailctlError(
            f"no filter set {name!r} on the server.",
            code="no_such_filterset",
            fields={
                "filterset": name,
                "operation": "filterset list",
                "arguments": (),
            },
        )

    return ActivationPlan("filterset activate", name, active)


# ----------------------------------------------------------------------------
def plan_deactivate(session: Session) -> ActivationPlan:
    """Work out leaving no script running, without doing it; with none
    running there is nothing to change."""
    require_filter_sets(session)

    active, _others = session.transport.list_rule_sets()

    return ActivationPlan("filterset deactivate", None, active)


# ----------------------------------------------------------------------------
def execute_activation(
    session: Session,
    config: Config,
    plan: ActivationPlan,
    on_event: EventSink | None = None,
) -> Path | None:
    """Back up the script that runs now, then switch to ``plan.script``.

    Refused, coded ``filterset_changed``, where the server runs another
    script than the plan was made against: the switch made since is kept
    (#308). Nothing is uploaded and no script's text changes; the copy is
    of the script being stood down, kept should it be lost once it no
    longer runs. Returns its path, or None where no script was running
    and there was nothing to copy.
    """
    emit = on_event or (lambda event: None)
    transport = session.transport
    now, _others = transport.list_rule_sets()

    if now != plan.active:
        raise MailctlError(
            f"the active filter set changed on the server after this "
            f"change was planned (it was {_named(plan.active)} then and is "
            f"{_named(now)} now), so nothing was changed and the switch "
            f"made there is kept. Plan the change again against what it "
            f"runs now.",
            code="filterset_changed",
            fields={"operation": "filterset list", "arguments": ()},
        )

    path = None

    if plan.active is not None:
        target = session.dialect.backup_path(plan.active, config.backup_dir)
        check_backup_location(config, target, "backup_dir")

        source = transport.read_rule_set(plan.active)
        path = write_backup(source, target, numbered=True)
        emit(ScriptBackedUp(plan.active, path))

    if plan.script is None:
        transport.deactivate_rule_sets()

    else:
        transport.activate_rule_set(plan.script)

    emit(ScriptActivated(plan.script))

    return path
