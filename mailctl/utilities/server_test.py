"""Everything ``server test`` reports, gathered as one record, and what
``config test`` can still tell where a server fails.

Read-only. The rule half is asked what it supports and which rule sets it
holds, the mail half for its folder shape and what its capabilities mean
for mailctl, and a saved baseline, where there is one, is compared with
both. A front-end that lays the report out as it goes can call the same
probes one by one; this is for one that wants the whole of it at once.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TypeVar

from .. import MailctlError
from ..config import Config, password_refused
from ..engine import Session
from ..providers.base import MAIL, RULES, Address, ExtensionState, Fact
from . import baseline as baselines
from .reports import (
    MailProbe,
    RulesProbe,
    connection_facts,
    probe_mail,
    probe_rules,
    report_extensions,
    resolve_password,
    wording,
)
from .server_report import unrecognised_servers

__all__ = [
    "ConfigCheck",
    "HalfCheck",
    "ServerTest",
    "check_config",
    "examine_servers",
]

_T = TypeVar("_T")


@dataclass(frozen=True)
class ServerTest:
    """What ``server test`` found.

    ``settings`` names the settings the report shows, in order: the host
    only where the provider reads one. ``password_state`` is a fixed word
    (``Config.password_state``), taken once the password was used.
    ``baseline`` is None where none is saved, and ``baseline_error`` is
    why one that is saved could not be compared.
    """

    config: Config
    settings: tuple[str, ...]
    password_state: str
    endpoints: list[Fact]
    rules: RulesProbe
    extensions: list[ExtensionState]
    mail: MailProbe
    folder_visibility: bool
    unrecognised: list[str]
    baseline: baselines.BaselineCheck | None
    baseline_error: MailctlError | None
    notes: tuple[str, ...]


# ----------------------------------------------------------------------------
def examine_servers(session: Session, config: Config) -> ServerTest:
    """Probe both halves, and compare with a saved baseline if there is
    one. A baseline that cannot be compared is reported, never raised:
    the test neither fails nor stops over drift."""
    rules = probe_rules(session)
    extensions = report_extensions(session, rules, config)
    mail = probe_mail(session)
    unrecognised = unrecognised_servers(session)
    check = failure = None

    try:
        if baselines.find_baseline(config) is not None:
            check = baselines.check_baseline(session, config)

    except MailctlError as exc:
        failure = exc

    return ServerTest(
        config=config,
        settings=_shown_settings(session),
        password_state=config.password_state(),
        endpoints=connection_facts(config),
        rules=rules,
        extensions=extensions,
        mail=mail,
        folder_visibility=session.capabilities.folder_visibility,
        unrecognised=unrecognised,
        baseline=check,
        baseline_error=failure,
        notes=tuple(wording(config).notes),
    )


# ----------------------------------------------------------------------------
def _shown_settings(session: Session) -> tuple[str, ...]:
    """The settings a report shows, in order: the host only where the
    provider reads one."""
    settings = ("provider", "host", "user", "source_folder")

    if "host" not in session.capabilities.settings:
        settings = tuple(name for name in settings if name != "host")

    return settings


# ############################################################################
# The configuration check that goes on past a server that fails
# ############################################################################


@dataclass(frozen=True)
class HalfCheck:
    """How one server answered. ``tried`` is false where nothing was sent
    to it, for want of a setting (``error`` says which) or of a password
    (``ConfigCheck.password_error`` says why)."""

    address: Address
    tried: bool = False
    error: MailctlError | None = None

    # ------------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.tried and self.error is None


@dataclass(frozen=True)
class ConfigCheck:
    """What ``check_config`` found.

    ``mail_probe`` is None unless the mail server answered.
    ``password_error`` is why no password could be read, and then neither
    server was tried. The rest is as in :class:`ServerTest`.
    """

    config: Config
    settings: tuple[str, ...]
    password_state: str
    password_error: MailctlError | None
    endpoints: list[Fact]
    mail: HalfCheck
    mail_probe: MailProbe | None
    folder_visibility: bool
    rules: HalfCheck


# ----------------------------------------------------------------------------
def check_config(session: Session, config: Config) -> ConfigCheck:
    """Try both halves, whatever the first one answers, and report each
    one's failure rather than raise it.

    The password is read once, before either half: one that cannot be
    read, or that whoever was asked declined to give, is not asked for
    again by the second half. One typed at a prompt that either server
    refused, or that could not be sent to it, is forgotten, so the next
    connection asks again.
    """
    addresses = session.dialect.addresses(config)

    # One server may have a host where the other has none, and it alone is
    # reason enough to ask now rather than once it is connected.
    named = bool(config.user) and any(at.host for at in addresses.values())
    state, failure = resolve_password(config, named=named)
    mail, rules = HalfCheck(addresses[MAIL]), HalfCheck(addresses[RULES])
    probe = None

    if failure is None:
        # The rule half goes first because the mail half waits longer for a
        # login, and the second login is the one held back after a refused
        # one. Both now wait longer than Dovecot was measured to hold one,
        # so this is a margin, not a need (#608 - partial check).
        #
        # In a finally: a cancel between the halves must not keep a
        # password the first one refused.
        try:
            rules, _ = _check(rules, lambda: probe_rules(session))
            mail, probe = _check(mail, lambda: _ask_mail(session))
            state = config.password_state()

        finally:
            if any(
                half.error is not None and password_refused(half.error)
                for half in (mail, rules)
            ):
                config.forget_prompted_password()

    return ConfigCheck(
        config=config,
        settings=_shown_settings(session),
        password_state=state,
        password_error=failure,
        endpoints=connection_facts(config),
        mail=mail,
        mail_probe=probe,
        folder_visibility=session.capabilities.folder_visibility,
        rules=rules,
    )


# ----------------------------------------------------------------------------
def _ask_mail(session: Session) -> MailProbe:
    """The mail half's report, from a server that answered just now: on a
    connection already open the report is made of what the login read, so
    a NOOP goes first."""
    session.transport.mail_noop()

    return probe_mail(session)


# ----------------------------------------------------------------------------
def _check(
    half: HalfCheck, probe: Callable[[], _T]
) -> tuple[HalfCheck, _T | None]:
    """Run one half's probe, and say how that server answered."""
    try:
        found = probe()

    except MailctlError as exc:
        # A missing setting is refused before anything is connected.
        tried = exc.code != "missing_settings"

        return replace(half, tried=tried, error=exc), None

    return replace(half, tried=True), found
