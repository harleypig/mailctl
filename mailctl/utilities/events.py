"""The steps of a change, reported to a front-end as they happen.

An execute step takes an optional ``on_event`` sink and calls it with one
of these records as each step lands, so a front-end can show progress
without the utilities writing anything themselves.

``ServerAlert`` is the other thing a front-end is told as it happens: an
alert or a warning the server sent, which arrives as a message on the session's
``progress`` callback rather than here, since any command can meet one. The
callback's channel is ``RULES``, ``MAIL``, or ``SEND``, the half the message
came from.

``require_changes`` refuses to carry out a plan with no steps at all.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import MailctlError
from ..providers.base import MAIL, RULES, SEND, FolderCreation, ServerAlert

__all__ = [
    "MAIL",
    "RULES",
    "SEND",
    "EventSink",
    "FolderCreated",
    "FolderRenamed",
    "MessageSent",
    "ScriptActivated",
    "ScriptBackedUp",
    "ScriptUploaded",
    "ServerAlert",
    "SubscriptionChanged",
    "require_changes",
]

# ############################################################################
# Events -- the steps of a change, reported as they happen
# ############################################################################


@dataclass(frozen=True)
class ScriptBackedUp:
    """The server's copy was saved; sent before anything is uploaded."""

    script: str
    path: Path


@dataclass(frozen=True)
class ScriptUploaded:
    """The new script was validated and uploaded, and maybe activated."""

    script: str
    activated: bool


@dataclass(frozen=True)
class ScriptActivated:
    """The script the server runs was switched, with nothing uploaded;
    ``script`` is None where none runs now."""

    script: str | None


@dataclass(frozen=True)
class FolderCreated:
    """A planned folder was created over IMAP, on execute."""

    result: FolderCreation


@dataclass(frozen=True)
class FolderRenamed:
    """A folder was renamed over IMAP, with ``children`` folders under it;
    their subscriptions are fixed next."""

    old: str
    new: str
    children: int


@dataclass(frozen=True)
class SubscriptionChanged:
    """A folder was subscribed to, or dropped from the subscription list,
    as part of a larger change."""

    folder: str
    subscribed: bool


@dataclass(frozen=True)
class MessageSent:
    """The server took a message for ``recipients``; keeping its copy and
    marking the message it answers come next."""

    recipients: tuple[str, ...]


EventSink = Callable[[object], None]


# ----------------------------------------------------------------------------
def require_changes(changes: bool, command: str) -> None:
    """Refuse to carry out a plan of ``command`` that changes nothing, as
    a front-end stops after showing one: there are no steps to report."""
    if not changes:
        raise MailctlError(
            f"the {command} plan changes nothing, so there is nothing to "
            f"carry out",
            code="nothing_to_change",
        )
