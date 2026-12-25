"""Message submission (RFC 6409, over SMTP), wrapping ``smtplib``.

``client`` is the protocol session: it logs in over TLS and hands the
server one finished message. Everything a caller needs is re-exported
here.
"""

from .client import (
    Revealable,
    SmtpAuthenticationError,
    SmtpConnectionError,
    SmtpRefusedError,
    SmtpSession,
    SmtpTLSError,
    connection_lost,
)

__all__ = [
    "Revealable",
    "SmtpAuthenticationError",
    "SmtpConnectionError",
    "SmtpRefusedError",
    "SmtpSession",
    "SmtpTLSError",
    "connection_lost",
]
