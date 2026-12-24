"""MXroute's side of the IMAP connection: its login advice and its settings.

The layer-1 ``imap`` library knows the protocol. What lives here is what
MXroute has set up and what mailctl's configuration says: the mapping from
``Config`` to a session (port 143 is STARTTLS, anything else implicit
TLS), and the advice a failure gains -- MXroute expects the full email
address as the username.

The spam folder is a naming trap on this host: an account may have
``INBOX.spam``, in lower case, as well as ``Junk`` or without it, and which
of them the server files spam into, if either, is not known (RECORD.md).
Folder names are matched against the server's own list rather than taken on
trust (the dialect's ``normalize``). ``provider.py`` holds the names MXroute
documents as aliases, to give such a folder its role where it has no other
and to warn when one is created or renamed to.

It is the transport's side of the provider. What the server's advertised
capabilities mean for mailctl is the dialect's (``dialect.py``).
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from ... import MailctlError
from ...components.imap.alerts import ServerAlert
from ...components.imap.client import (
    ImapAuthenticationError,
    ImapConnectionError,
    ImapSession,
    ImapTextBeforeTLSError,
    ImapTLSError,
)
from ...config import Config, Secret
from .login import login_refused

__all__ = ["imap_session", "new_imap_session"]

# The one port that means STARTTLS; every other port is implicit TLS.
STARTTLS_PORT = 143


# ----------------------------------------------------------------------------
def new_imap_session(
    config: Config,
    progress: Callable[[str | ServerAlert], None] | None = None,
) -> ImapSession:
    """Build an unopened session from ``config``, naming a missing setting.

    Failing on the settings here is friendlier than failing on the socket.
    """
    # imap_host falls back to host, so with neither set the one to give is
    # host, which is what a first-time user is told to set (#457).
    config.require("imap_host" if config.imap_host else "host", "user")

    return ImapSession(
        host=config.imap_host,
        port=config.imap_port,
        username=config.user,
        password=config.password,
        tls="starttls" if config.imap_port == STARTTLS_PORT else "ssl",
        progress=progress,
    )


# ----------------------------------------------------------------------------
@contextmanager
def imap_session(
    config: Config,
    progress: Callable[[str | ServerAlert], None] | None = None,
) -> Iterator[ImapSession]:
    """Open an IMAP session for ``config`` and close it afterwards.

    A failure to connect or log in gains the advice that fits it: the
    full-address username MXroute expects, where the user setting is not
    one (:func:`login_refused`), the port-to-TLS rule, or the settings that
    name the server. One that says somebody may be altering the connection
    gains none, since no setting mends it. A ``connection_failed`` or a
    ``tls_failed`` also says in ``fields`` whether the login was sent. If it
    was not, trying again repeats no password the server may have refused.
    """
    session = new_imap_session(config, progress)
    login_sent = False

    # The session asks for the password as it sends the login, not before,
    # so once it has it the login was sent, or may have been.
    def password() -> Secret:
        nonlocal login_sent

        secret = config.password()
        login_sent = True

        return secret

    session.password = password

    try:
        session.open()

    except ImapAuthenticationError as exc:
        raise login_refused(config, "mail", exc.reason) from exc

    except ImapTextBeforeTLSError:
        raise

    except ImapTLSError as exc:
        raise MailctlError(
            f"{exc} Port 993 is implicit TLS; port 143 uses STARTTLS.",
            code="tls_failed",
            fields={"login_sent": login_sent},
        ) from exc

    except ImapConnectionError as exc:
        raise MailctlError(
            f"{exc} Check the IMAP host and port settings.",
            code="connection_failed",
            fields={
                "advice": "check_settings",
                "reason": str(exc),
                "settings": ("imap_host", "imap_port"),
                "login_sent": login_sent,
            },
        ) from exc

    except MailctlError as exc:
        # A server that was reached and then hung up is not an
        # ImapConnectionError, but has the same code.
        if exc.code != "connection_failed":
            raise

        raise MailctlError(
            str(exc),
            code=exc.code,
            fields={**exc.fields, "login_sent": login_sent},
        ) from exc

    try:
        yield session

    finally:
        session.close()
