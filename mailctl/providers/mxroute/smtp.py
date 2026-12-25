"""MXroute's side of sending: its ports, its login, and its refusals.

The layer-1 ``smtp`` library speaks the protocol. What lives here is the
mapping from ``Config`` to a session (ports 587 and 2525 are STARTTLS,
anything else implicit TLS), the advice a failed connection gains, and what
a refused message means on this host: which refusals are about the sender's
address, and what would allow it (RECORD.md, *Sending mail*).

It is the transport's side of the provider: nothing here builds or checks a
message.
"""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from ... import MailctlError
from ...components.smtp.client import (
    RECIPIENTS,
    SmtpAuthenticationError,
    SmtpConnectionError,
    SmtpRefusedError,
    SmtpSession,
    SmtpTLSError,
)
from ...config import Config
from .login import login_refused

__all__ = ["send_message", "smtp_session"]

# The ports MXroute documents as STARTTLS; every other is implicit TLS.
STARTTLS_PORTS = frozenset((587, 2525))

# How a server says a login may not send as an address. SMTP has no status
# of its own for it, and servers differ on the step they say it at, so the
# words are what tells it apart. One not recognised here is still reported,
# as a refusal of the message with the server's words.
SENDER_REFUSALS = (
    # MXroute's, for the envelope sender and the From header (RECORD.md).
    "is not permitted for your login",
    # Postfix's, which the container tier's server gives.
    "sender address rejected: not owned by user",
)


# ----------------------------------------------------------------------------
@contextmanager
def smtp_session(
    config: Config, progress: Callable[[str], None] | None = None
) -> Iterator[SmtpSession]:
    """Open a submission session for ``config`` and close it afterwards.

    A failure to connect or log in gains the advice that fits it, and keeps
    its own code and ``login_sent``.
    """
    # smtp_host falls back to host, so with neither set the one to give is
    # host, as for mail (#457).
    config.require("smtp_host" if config.smtp_host else "host", "user")

    session = SmtpSession(
        host=config.smtp_host,
        port=config.smtp_port,
        username=config.user,
        password=config.password,
        tls="starttls" if config.smtp_port in STARTTLS_PORTS else "ssl",
        progress=progress,
        sender_refusals=SENDER_REFUSALS,
    )

    try:
        session.open()

    except SmtpAuthenticationError as exc:
        raise login_refused(config, "sending", exc.reason) from exc

    except SmtpTLSError as exc:
        advice = (
            ""
            if exc.fields["login_sent"]
            else " Port 465 is implicit TLS; ports 587 and 2525 use STARTTLS."
        )

        raise MailctlError(
            f"{exc}{advice}",
            code="tls_failed",
            fields=exc.fields,
        ) from exc

    except SmtpConnectionError as exc:
        raise MailctlError(
            f"{exc} Check the host and port settings for sending.",
            code="connection_failed",
            fields={
                **exc.fields,
                "advice": "check_settings",
                "reason": str(exc),
                "settings": ("smtp_host", "smtp_port"),
            },
        ) from exc

    try:
        yield session

    finally:
        session.close()


# ----------------------------------------------------------------------------
def send_message(
    session: SmtpSession,
    config: Config,
    sender: str,
    recipients: Sequence[str],
    source: bytes,
) -> str:
    """Send one message, wording a refusal as this host means it."""
    try:
        return session.send(sender, recipients, source)

    except SmtpRefusedError as exc:
        raise _refusal(config, sender, exc) from exc


# ----------------------------------------------------------------------------
def _refusal(
    config: Config, sender: str, refused: SmtpRefusedError
) -> MailctlError:
    """What the server's refusal of a message from ``sender`` means."""
    answer = f"({refused.status} {refused.reply})"
    fields = {"status": refused.status, "reply": refused.reply}

    if refused.sender_barred:
        return MailctlError(
            f"the login {config.user!r} may not send as {sender!r} {answer}. "
            f"Nothing was sent. {_what_would_allow(config.user, sender)}",
            code="sender_refused",
            fields={**fields, "sender": sender, "login": config.user},
        )

    if refused.refused:
        return MailctlError(
            f"the server refused {', '.join(refused.refused)} {answer}. "
            f"Nothing was sent, to them or to anyone else.",
            code="recipients_refused",
            fields={**fields, "recipients": refused.refused},
        )

    # Which of the two it is, #531 is to learn from a real server.
    unclear = (
        " Its answer does not say whether that is about the sender or the "
        "recipients."
        if refused.step == RECIPIENTS
        else ""
    )

    return MailctlError(
        f"the server refused the message {answer}. Nothing was sent.{unclear}",
        code="send_refused",
        fields=fields,
    )


# ----------------------------------------------------------------------------
def _what_would_allow(login: str, sender: str) -> str:
    """What would let ``login`` send as ``sender``, as MXroute documents
    it."""
    home = login.rpartition("@")[2].lower()

    if sender.rpartition("@")[2].lower() != home:
        return (
            f"MXroute lets a login send only as an address on its own "
            f"domain, whatever the settings: send from an address at {home}, "
            f"or log in as a mailbox on the other domain."
        )

    return (
        f"Send from {login}, or turn on Alias Sending for {home} in the "
        f"MXroute control panel, under the domain's settings."
    )
