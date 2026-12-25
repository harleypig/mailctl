"""The refusal a login the server turned down becomes, on either half.

MXroute expects the full email address as the username, so a user setting
with no ``@`` in it gains that advice; one that has an ``@`` does not,
since the advice would send the user looking in the wrong place (#505).
The words name neither the protocol nor the provider: what the user sees
is the same for every provider.
"""

from ... import MailctlError
from ...config import Config

__all__ = ["login_refused"]


# ----------------------------------------------------------------------------
def login_refused(
    config: Config, server: str, reason: str | None = None
) -> MailctlError:
    """The ``auth_failed`` refusal for ``config``'s login to ``server``,
    the mail or the filter server, with the server's ``reason`` where it
    gave one. It reports the password's state, never the password, so a
    ``reason`` that may repeat the password must not be passed in."""
    message = (
        f"the {server} server refused the login for {config.user!r} "
        f"(password {config.password_state()})."
    )

    if "@" not in (config.user or ""):
        message += (
            " The user has to be the full email address, e.g. "
            "you@yourdomain.com."
        )

    if reason:
        message += f" [{reason}]"

    return MailctlError(message, code="auth_failed")
