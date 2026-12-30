"""The IMAP session, over IMAPClient.

:class:`ImapSession` wraps IMAPClient with what mailctl needs: the folder
list plus its hierarchy delimiter, a search and the header fetch a caller
re-checks its candidates against, and a move that degrades gracefully when
the server has no MOVE capability (ADR 0006, I3). The re-check itself --
the real comparison semantics -- is the caller's (ADR 0007). It takes plain
connection parameters, so nothing here knows which host, which
configuration, or which front-end is calling.

Existing and visible are two different questions, which is why both
folder views are cached. ``LIST`` reports what the account has; ``LSUB``
reports what the user subscribed to, and a webmail client -- Roundcube
included -- draws its folder tree from ``LSUB``. A folder that was created
but never subscribed therefore exists, receives mail, and is invisible in
webmail: the same failure as filing into the wrong folder, arrived at from
the other direction.
"""

import contextlib
import email
import socket
import ssl
from collections.abc import Callable, Iterator, Sequence
from typing import Any, Protocol

from imapclient import IMAPClient, SocketTimeout
from imapclient.exceptions import (
    IMAPClientAbortError,
    IMAPClientError,
    LoginError,
)

from ... import MailctlError
from .alerts import ServerAlert, alert_in_line, alert_in_text
from .folders import case_variant_hint, same_folder, selectable
from .messages import (
    BULK_CHUNK,
    FetchedMessage,
    MailActionPlan,
    MailActionResult,
    PartialExecution,
    chunked,
    flag_names,
    summarize,
)
from .search import SEARCH_CHARSET, SearchCriteria, encode_search_key
from .servers import ServerProfile, select_server
from .status import FolderStatus, list_status_arguments, parse_status

__all__ = [
    "WITHHELD",
    "ImapAuthenticationError",
    "ImapConnectionError",
    "ImapSession",
    "ImapTLSError",
    "ImapTextBeforeTLSError",
    "Revealable",
    "connection_lost",
]

# How a write refused by its own SELECT ends. A command may make several.
UNSENT = "This change was not sent; any the command made before it stays made."

# Every FETCH item here leaves \Seen alone. BODY[...] and RFC822 /
# RFC822.TEXT set it (RFC 3501 6.4.5); the .PEEK forms and the metadata
# items do not. Folders are also selected read-only (EXAMINE), which
# forbids the change outright -- two independent guards, because reading a
# message is not a reason to mark it read.
SUMMARY_ITEMS = [
    "BODY.PEEK[HEADER]",
    "INTERNALDATE",
    "RFC822.SIZE",
    "FLAGS",
    "BODYSTRUCTURE",
]
SOURCE_ITEMS = ["BODY.PEEK[]", "FLAGS"]

# How much of a message's text a preview reads: enough for its opening
# line past a MIME preamble and a part's own headers, not the message.
OPENING_BYTES = 2048
OPENING_ITEMS = ["BODY.PEEK[HEADER]", f"BODY.PEEK[TEXT]<0.{OPENING_BYTES}>"]

# How long, in seconds, the server may send nothing before the connection
# is given up as lost. Each bounds one wait on the socket, not a command: a
# long answer that keeps arriving is never cut off (#609 - silent server).
# Connecting covers the TCP connection, implicit TLS, and the greeting.
CONNECT_TIMEOUT = 15.0

# Long, because a server may say nothing while it searches a large folder.
READ_TIMEOUT = 60.0

# Longer still, because a server may be silent while it moves or expunges a
# whole batch on slow storage, and a write given up on is never sent again.
WRITE_TIMEOUT = 300.0

# For NOOP and LOGOUT, which a live server answers at once.
PROBE_TIMEOUT = 10.0

# What a write that timed out adds to its error: no answer is not a refusal.
MAY_HAVE_LANDED = (
    ". The server stopped answering, so the change may have reached it: "
    "check whether it was made before trying again"
)

# What a read that timed out adds. It speaks of the one step, since a
# change may have been made by another.
ONLY_READ = (
    ". The server stopped answering; this step only read, so it is safe to "
    "try again"
)

# What the error gains when the folder list is read back after a change.
CHANGE_ACCEPTED = (
    ". The server had already accepted the change; only reading the folder "
    "list back failed"
)

# What stands in for the server's answer to a login when that answer may
# repeat the password (#747 - password in a refusal).
WITHHELD = "the server's words are left out, as they may repeat the password"


class Revealable(Protocol):
    """A credential that hands its value over only when asked directly, and
    says whether a text may repeat it without handing it over."""

    def reveal(self) -> str: ...

    def repeated_in(self, text: str) -> bool: ...


class ImapConnectionError(MailctlError):
    """The server could not be reached."""


class ImapTLSError(MailctlError):
    """The server was reached and TLS failed."""


class ImapTextBeforeTLSError(ImapTLSError):
    """Somebody may be altering the connection, so advice to change a
    setting would be wrong."""


class NoSuchMessage(MailctlError):
    """The selected folder holds no message with the UID asked for."""


class ImapAuthenticationError(MailctlError):
    """The server was reached and refused the credentials.

    ``reason`` is the server's own refusal, or :data:`WITHHELD` where that
    may repeat the password.
    """

    def __init__(self, username: str, reason: str, *, code: str):
        super().__init__(
            f"IMAP authentication failed for {username!r} [{reason}]",
            code=code,
        )
        self.username = username
        self.reason = reason


# ----------------------------------------------------------------------------
def connection_lost(error: BaseException) -> bool:
    """Whether ``error``, or anything that caused it, is the connection
    going away -- a BYE such as an autologout, an EOF, a reset -- rather
    than the server refusing a command.

    imaplib reports all of those as its ``abort``, a socket failure it did
    not catch arrives as an ``OSError``, and this session wraps either in
    ``MailctlError`` with the original as its cause.
    """
    seen: set[int] = set()
    current: BaseException | None = error

    while current is not None and id(current) not in seen:
        if isinstance(current, IMAPClientAbortError | OSError):
            return True

        seen.add(id(current))
        current = current.__cause__ or current.__context__

    return False


# ----------------------------------------------------------------------------
def _timed_out(error: BaseException) -> bool:
    """Whether ``error`` is the server going silent rather than answering.

    A timeout met while reading arrives as ``TimeoutError`` itself; imaplib
    wraps one met while sending in its own ``abort`` error, keeping the
    timeout as the context.
    """
    return isinstance(error, TimeoutError) or isinstance(
        error.__context__, TimeoutError
    )


# ----------------------------------------------------------------------------
def _write_outcome(error: BaseException) -> str:
    """What a failed write's message adds: that it may have landed, where
    the server went silent."""
    return MAY_HAVE_LANDED if _timed_out(error) else ""


# ----------------------------------------------------------------------------
def _read_outcome(error: BaseException) -> str:
    """What a failed read's message adds: that it may be tried again, where
    the server went silent."""
    return ONLY_READ if _timed_out(error) else ""


class ImapSession:
    """A connected IMAP client scoped to one account."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: Callable[[], Revealable],
        tls: str = "ssl",
        progress: Callable[[str | ServerAlert], None] | None = None,
        connect_timeout: float = CONNECT_TIMEOUT,
        read_timeout: float = READ_TIMEOUT,
        write_timeout: float = WRITE_TIMEOUT,
        probe_timeout: float = PROBE_TIMEOUT,
    ):
        """Record the settings; no connection is made until ``open()``.

        ``tls`` is ``ssl`` (implicit TLS) or ``starttls``.

        ``password`` is called only as the connection is made, so a prompt
        or a credential command runs when it is needed and never merely
        because a session was constructed.

        ``progress`` receives step-by-step messages, as a callback rather
        than a print so this module carries no presentation of its own. A
        :class:`ServerAlert` the server sends goes to it too, whatever the
        caller does with the rest: RFC 9051 says an alert is shown.

        The timeouts are how long, in seconds, one wait on the server may
        last: while connecting, for a command that reads, for one that
        changes something, and for the ``noop()`` and LOGOUT a live server
        answers at once.
        """
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.tls = tls
        self.progress = progress
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self.write_timeout = write_timeout
        self.probe_timeout = probe_timeout
        self.client: IMAPClient | None = None

        # What LIST and LSUB last said: read at open, after each folder
        # change made here, and by ``read_folders``. Kept in between because
        # almost every command turns a folder name into the server's own by
        # them, and reading them each time would add two exchanges to it. So
        # they can miss a change another client made; the server still
        # refuses a name that is wrong by then. The namespace prefix is read
        # once: it is how the server lays folders out, not which there are.
        self._delimiter = "."
        self._folders: list[str] = []
        self._subscribed: list[str] = []
        self._attributes: dict[str, tuple[str, ...]] = {}
        self._prefix: str | None = None
        self._server: ServerProfile | None = None
        # The folder the server has selected on this connection, if any,
        # and the UIDVALIDITY its SELECT or EXAMINE reported.
        self._selected: str | None = None
        self._selected_validity: int | None = None
        # Whether a wait for this connection's server timed out.
        self._silent = False
        # The password, redacted, only while the server is answering the
        # login: an alert sent then is checked against it.
        self._logging_in_with: Revealable | None = None

    # ------------------------------------------------------------------------
    def __enter__(self) -> "ImapSession":
        self.open()

        return self

    # ------------------------------------------------------------------------
    def __exit__(self, exc_type, exc, traceback) -> bool:
        self.close()

        return False

    # ------------------------------------------------------------------------
    def _log(self, message: str | ServerAlert) -> None:
        """Hand a progress message to the caller's callback, if any."""
        if self.progress is not None:
            self.progress(message)

    # ------------------------------------------------------------------------
    def open(self) -> None:
        """Connect, authenticate, and read the folder list.

        Raises :class:`ImapAuthenticationError` when the server refuses the
        login, :class:`ImapTLSError` when TLS fails,
        :class:`ImapConnectionError` when the server cannot be reached, and
        ``MailctlError``, coded ``connection_failed``, when it was reached
        and then hung up.
        """
        use_ssl = self.tls == "ssl"
        where = f"{self.host}:{self.port}"

        self._log(f"connecting to {where} (ssl={use_ssl}) as {self.username}")
        self._silent = False

        try:
            with contextlib.ExitStack() as unopened:
                client = IMAPClient(
                    self.host,
                    port=self.port,
                    ssl=use_ssl,
                    # Documented to take a SocketTimeout; annotated float.
                    timeout=SocketTimeout(  # pyright: ignore[reportArgumentType]
                        connect=self.connect_timeout, read=self.read_timeout
                    ),
                )

                # The socket is open from here, and the password is asked
                # for below: a refused login, or a prompt stopped while it
                # waits, must not leave it open with nothing holding it.
                unopened.callback(_shut_down, client)

                if not use_ssl:
                    self._start_tls(client)

                self._watch_responses(client, greeting=use_ssl)

                self._log_in(client, where)

                unopened.pop_all()

        except UnicodeEncodeError:
            # imaplib sends LOGIN's arguments as ASCII, and its error names
            # the character it could not encode and where -- one of the
            # password's, unless the username is the one. So the error is
            # neither quoted nor chained, or a traceback would show it.
            which = "username" if not self.username.isascii() else "password"

            raise MailctlError(
                f"the {which} holds a character outside ASCII, and IMAP's "
                f"LOGIN sends ASCII only, so nothing was sent",
                code="credentials_not_ascii",
                fields={"which": which},
            ) from None

        except ssl.SSLError as exc:
            raise ImapTLSError(
                f"TLS failure against {where} -- {exc}.", code="tls_failed"
            ) from exc

        except (socket.gaierror, OSError) as exc:
            raise ImapConnectionError(
                f"cannot reach {where} -- {exc}.", code="connection_failed"
            ) from exc

        except IMAPClientError as exc:
            raise MailctlError(
                f"mail server error -- {exc}", code="connection_failed"
            ) from exc

        self.client = client
        self._selected = None

        # Logged in, but the caller has no session to close until this
        # returns: a failed read must not leave the connection open.
        with contextlib.ExitStack() as unread:
            unread.callback(self.close)
            self._read_folders()
            self._read_namespace()
            unread.pop_all()

        self._log(
            f"connected; delimiter {self._delimiter!r}, "
            f"{len(self._folders)} folders, "
            f"{len(self._subscribed)} subscribed"
        )

    # ------------------------------------------------------------------------
    def _log_in(self, client: IMAPClient, where: str) -> None:
        """Send the login, telling a refusal from a lost connection.

        IMAPClient raises ``LoginError`` for both, from inside its handler
        for imaplib's own error, so that error is the ``LoginError``'s
        context. Only that one is looked at: :func:`connection_lost` would
        follow the chain on to an earlier loss the caller was handling, and
        take a real refusal for a hang-up.

        An answer that may repeat the password is neither quoted nor
        chained, or a traceback would show it. No ``BAD`` is, whatever it
        says: a server that cannot parse the line may answer with what is
        left of it. The answer is checked as it came too, because imaplib
        takes any capitals before its first space for a status and drops
        them, and a password may start with some. One with a literal in it
        is not quoted either, since imaplib leaves the literal out, and the
        start of the password may be there.

        Two limits are accepted for a ``NO``, a ``BYE``, or an alert. One
        that shows only the middle or the end of the password, or an encoded
        form of it, is not caught. And leaving an answer out tells someone
        who knows the server's usual words that the password may start like
        them.
        """
        password = self.password()
        self._logging_in_with = password
        imap: Any = client._imap
        read = imap._get_response
        came = b""

        def read_keeping():
            nonlocal came
            line = read()
            came = line or b""

            return line

        imap._get_response = read_keeping

        try:
            client.login(self.username, password.reveal())

        except (LoginError, ConnectionResetError) as exc:
            withheld = (
                str(exc).startswith("LOGIN command error: BAD")
                or came.endswith(b"}")
                or password.repeated_in(
                    f"{exc}\n{came.decode('utf-8', 'replace')}"
                )
            )
            reason = WITHHELD if withheld else str(exc)
            cause = None if withheld else exc

            if isinstance(exc, LoginError) and not isinstance(
                exc.__context__, IMAPClientAbortError
            ):
                raise ImapAuthenticationError(
                    self.username, reason, code="auth_failed"
                ) from cause

            # imaplib's abort also covers an answer it cannot parse, told
            # apart only by its words. That answer may repeat what the
            # server was sent, so it is not quoted.
            if str(exc).startswith("command: LOGIN => unexpected response"):
                raise MailctlError(
                    f"the answer from {where} to the login could not be read.",
                    code="connection_failed",
                ) from None

            raise MailctlError(
                f"lost the connection to {where} during the login -- "
                f"{reason}.",
                code="connection_failed",
            ) from cause

        finally:
            imap._get_response = read
            self._logging_in_with = None

    # ------------------------------------------------------------------------
    def _start_tls(self, client: IMAPClient) -> None:
        """Start TLS, believing nothing that was sent before it.

        A server says nothing between its OK to STARTTLS and the handshake,
        so text there came from somebody else on the network, and is
        refused. Left alone, some Python versions read it as the server's
        answer over TLS (CVE-2026-115559). A server may speak before its OK,
        so what came then is dropped instead (RFC 9051 section 6.2.1); most
        Python versions keep it, and add it to a later answer.

        The check runs as the OK is read, through the private reader that
        :meth:`_watch_responses` wraps. It cannot wait: a fixed Python makes
        its own check straight after, and reports a failure as a lost
        connection.
        """
        imap: Any = client._imap
        read = imap._get_response

        def read_checking():
            line = read()

            if not _accepts(line):
                return line

            # Only the OK to STARTTLS is checked: after a later one, more
            # text may be the server's own.
            imap._get_response = read

            if _text_waiting(imap):
                raise ImapTextBeforeTLSError(
                    f"TLS failure against {self.host}:{self.port} -- "
                    f"unexpected text arrived before TLS started, so "
                    f"somebody may be altering the connection; no login was "
                    f"sent. Try again from a network you trust.",
                    code="tls_failed",
                    fields={"login_sent": False},
                )

            # Now, because imaplib reads the capabilities over TLS before
            # starttls() returns, and would take an old list for the answer.
            imap.untagged_responses.clear()

            return line

        imap._get_response = read_checking
        client.starttls()
        imap._get_response = read

    # ------------------------------------------------------------------------
    def _watch_responses(self, client: IMAPClient, greeting: bool) -> None:
        """Hand every ALERT the server sends from now on to ``progress``,
        and note a wait for a response that timed out, for ``close()``.

        IMAPClient drops a status response's text once it has the status,
        so imaplib's own response reader is wrapped on this connection:
        every response's first line passes through it, untagged or tagged,
        whichever command it answers. That reader is a private of imaplib,
        which ``tests/test_imap_alerts.py`` runs for real, so a rename
        fails a test rather than silently hiding alerts.

        What imaplib read inside its constructor -- the greeting, and the
        CAPABILITY it asks for -- is past the reader, so ``greeting`` says
        whether to look at it: only on implicit TLS, since RFC 9051 has a
        client ignore an alert sent before TLS (section 7.1), which on
        STARTTLS all of it was. imaplib keeps that exchange's untagged
        lines, which are read here, but not the CAPABILITY command's tagged
        completion: an alert there is the one this cannot see.
        """
        # A private, reached as such: the checker's view of imaplib has no
        # room for a reader replaced on one connection.
        imap: Any = client._imap

        if greeting:
            self._alert(alert_in_line(client.welcome or b""))

            for kind in ("OK", "NO", "BAD"):
                for text in imap.untagged_responses.get(kind, ()):
                    if isinstance(text, bytes):
                        self._alert(alert_in_text(text))

        read = imap._get_response

        def read_watching():
            try:
                line = read()

            except TimeoutError:
                self._silent = True

                raise

            # None is a continuation request, which carries no status.
            if line is not None:
                self._alert(alert_in_line(line), line)

            return line

        imap._get_response = read_watching

    # ------------------------------------------------------------------------
    def _alert(self, alert: ServerAlert | None, line: bytes = b"") -> None:
        """Hand over an alert, without its text where that answers the login
        and may repeat the password.

        ``line`` is the response it came in, checked as well: the password
        may start with what was taken off to leave the text.
        """
        if alert is None:
            return

        password = self._logging_in_with

        if password is not None and password.repeated_in(
            f"{alert.text}\n{line.decode('utf-8', 'replace')}"
        ):
            alert = ServerAlert(WITHHELD)

        self._log(alert)

    # ------------------------------------------------------------------------
    def close(self) -> None:
        """Log out, ignoring a connection that has already gone away.

        A server that has stopped answering is sent no LOGOUT: from Python
        3.14 imaplib reads on after a timeout, so a LOGOUT would wait for
        the silent server all over again.
        """
        if self.client is None:
            return

        if self._silent:
            _shut_down(self.client)

        else:
            try:
                self.client.socket().settimeout(self.probe_timeout)
                self.client.logout()

            except (IMAPClientError, OSError):
                # imaplib closes the socket only after a LOGOUT that went
                # through, so one that failed leaves it open.
                _shut_down(self.client)

        self.client = None
        self._selected = None

    # ------------------------------------------------------------------------
    def _require_client(self) -> IMAPClient:
        """Return the live client or fail loudly."""
        if self.client is None:
            raise MailctlError(
                "IMAP session is not open", code="internal_error"
            )

        return self.client

    # ------------------------------------------------------------------------
    @contextlib.contextmanager
    def _waiting(self, seconds: float) -> Iterator[None]:
        """Let one wait on the server last ``seconds`` within the block,
        and ``read_timeout`` again after it."""
        client = self._require_client()
        client.socket().settimeout(seconds)

        try:
            yield

        finally:
            # A refused command leaves the connection in use. A lost one
            # may have no socket left to set.
            with contextlib.suppress(OSError):
                client.socket().settimeout(self.read_timeout)

    # ------------------------------------------------------------------------
    def read_folders(self) -> None:
        """Read the folder list and the subscriptions from the server
        again: one LIST and one LSUB, however many folders there are."""
        self._read_folders()

    # ------------------------------------------------------------------------
    def _read_folders(self, note: str = "") -> None:
        """Cache both folder views, plus the hierarchy delimiter.

        LIST and LSUB answer different questions -- what exists, and what a
        client will draw -- and the second one is not derivable from the
        first. Reading only LIST is what let a created-but-unsubscribed
        folder look present to this tool while being invisible in webmail.

        An LSUB failure is raised rather than shrugged off, because an
        empty subscription list is indistinguishable from "nothing is
        subscribed": the tool would then report the very condition it is
        supposed to detect, confidently and wrongly.

        ``note`` ends either error, for a caller whose change came first;
        ``fields.accepted`` then says so too, since a failure while
        connecting has the same code.
        """
        client = self._require_client()

        try:
            listing = client.list_folders()

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"LIST failed -- {exc}{note or _read_outcome(exc)}",
                code="folder_list_failed",
                fields={"accepted": True} if note else None,
            ) from exc

        try:
            subscribed = client.list_sub_folders()

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"LSUB failed -- {exc}{note or _read_outcome(exc)}",
                code="folder_list_failed",
                fields={"accepted": True} if note else None,
            ) from exc

        self._folders, delimiter, self._attributes = self._decode_listing(
            listing
        )
        self._subscribed, _, _ = self._decode_listing(subscribed)

        if delimiter:
            self._delimiter = delimiter

    # ------------------------------------------------------------------------
    def _read_namespace(self) -> None:
        """Cache the personal namespace prefix (RFC 2342), if reported.

        The prefix is where a new top-level folder belongs, which the
        delimiter alone does not say: a ``.``-delimited Dovecot may keep
        folders at the root or under ``INBOX.``. A server that does not
        advertise ``NAMESPACE``, refuses it, or reports no personal namespace
        leaves the prefix unknown, and ``normalize_folder`` falls back to
        guessing from the delimiter.
        """
        client = self._require_client()

        if not client.has_capability("NAMESPACE"):
            return

        try:
            personal = client.namespace()[0]

        except OSError as exc:
            # Unlike a refusal, a socket error leaves no connection to go
            # on with; the cause is kept so it still reads as one lost.
            raise MailctlError(
                f"NAMESPACE failed -- {exc}{_read_outcome(exc)}",
                code="folder_list_failed",
            ) from exc

        except IMAPClientError:
            return

        if not personal:
            return

        prefix = personal[0][0]

        self._prefix = (
            prefix.decode() if isinstance(prefix, bytes) else str(prefix)
        )

    # ------------------------------------------------------------------------
    @staticmethod
    def _decode_listing(
        listing,
    ) -> tuple[list[str], str, dict[str, tuple[str, ...]]]:
        """Turn a LIST/LSUB response into names, the delimiter it used, and
        each name's attributes."""
        folders = []
        delimiter = ""
        attributes = {}

        for flags, separator, name in listing:
            if separator:
                delimiter = (
                    separator.decode()
                    if isinstance(separator, bytes)
                    else str(separator)
                )

            text = name.decode() if isinstance(name, bytes) else str(name)

            folders.append(text)
            attributes[text] = tuple(
                flag.decode() if isinstance(flag, bytes) else str(flag)
                for flag in flags or ()
            )

        return folders, delimiter, attributes

    # ------------------------------------------------------------------------
    @property
    def delimiter(self) -> str:
        """The server's folder hierarchy delimiter."""
        return self._delimiter

    # ------------------------------------------------------------------------
    @property
    def namespace_prefix(self) -> str | None:
        """The personal namespace prefix, or None when the server gave none.

        ``""`` is a real answer -- folders live at the root -- and is not
        the same as None, which means the layout is unknown.
        """
        return self._prefix

    # ------------------------------------------------------------------------
    @property
    def folders(self) -> list[str]:
        """Every folder the account can see."""
        return list(self._folders)

    # ------------------------------------------------------------------------
    @property
    def subscribed_folders(self) -> list[str]:
        """Every folder the account is subscribed to (LSUB)."""
        return list(self._subscribed)

    # ------------------------------------------------------------------------
    @property
    def folder_attributes(self) -> dict[str, tuple[str, ...]]:
        """Each folder's attributes as LIST reported them, such as
        ``\\Noselect`` or a special-use role (RFC 6154)."""
        return dict(self._attributes)

    # ------------------------------------------------------------------------
    def capabilities(self) -> list[str]:
        """Return the advertised IMAP capabilities as strings."""
        client = self._require_client()

        return [
            item.decode() if isinstance(item, bytes) else str(item)
            for item in client.capabilities()
        ]

    # ------------------------------------------------------------------------
    def identity(self) -> dict[str, str]:
        """Return the server's ``ID`` response (RFC 2971) as a mapping.

        Field names are lower-cased. A server that does not advertise ``ID``,
        answers ``NIL``, or fails the command yields an empty mapping: the
        response is advisory, and its absence is ordinary.
        """
        client = self._require_client()

        if not client.has_capability("ID"):
            return {}

        try:
            response = client.id_()

        except OSError as exc:
            # A refusal is advisory; a socket error leaves no connection.
            raise MailctlError(
                f"ID failed -- {exc}{_read_outcome(exc)}",
                code="server_identity_failed",
            ) from exc

        except IMAPClientError:
            return {}

        fields = response[0] if response else None

        if not isinstance(fields, tuple):
            return {}

        text = [
            item.decode("utf-8", "replace")
            if isinstance(item, bytes)
            else item
            for item in fields
        ]

        return {
            str(name).lower(): value
            for name, value in zip(text[::2], text[1::2], strict=False)
            if isinstance(value, str)
        }

    # ------------------------------------------------------------------------
    def namespaces(
        self,
    ) -> tuple[tuple[tuple[str, str | None], ...], ...]:
        """Return the whole ``NAMESPACE`` response (RFC 2342).

        Three tuples -- personal, other users', shared -- each of
        ``(prefix, delimiter)`` pairs in the server's order. A kind the
        server reports none of is empty, and so is every kind when it does
        not advertise ``NAMESPACE`` or fails the command: like ``ID``, the
        response is advisory.
        """
        client = self._require_client()

        if not client.has_capability("NAMESPACE"):
            return ((), (), ())

        try:
            response = client.namespace()

        except OSError as exc:
            # A refusal is advisory; a socket error leaves no connection.
            raise MailctlError(
                f"NAMESPACE failed -- {exc}{_read_outcome(exc)}",
                code="folder_list_failed",
            ) from exc

        except IMAPClientError:
            return ((), (), ())

        def text(value) -> str | None:
            if value is None or isinstance(value, str):
                return value

            return value.decode("utf-8", "replace")

        kinds = []

        for part in tuple(response)[:3]:
            pairs = [
                (text(prefix) or "", text(delimiter))
                for prefix, delimiter in part or ()
            ]
            kinds.append(tuple(pairs))

        return tuple(kinds)

    # ------------------------------------------------------------------------
    def list_status(self, sizes: bool = False) -> list[FolderStatus]:
        """Every selectable folder's counts, in one ``LIST`` (RFC 5819).

        The caller has checked that ``LIST-STATUS`` is advertised, and
        ``STATUS=SIZE`` too when ``sizes`` is set; this sends what it is
        asked to. A folder the server gives no ``STATUS`` line for -- one
        that cannot hold mail -- is absent from the result.
        """
        client = self._require_client()
        arguments = list_status_arguments(sizes)

        self._log(f"LIST {' '.join(arguments)}")

        # IMAPClient has no LIST-STATUS, so the command goes through its
        # imaplib connection (the private ``_imap``, which imapclient<5
        # bounds). Both kinds of untagged line are taken off it, so none is
        # left for a later command to read as its own.
        imap = client._imap

        try:
            typ, data = imap._simple_command("LIST", *arguments)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"LIST-STATUS failed -- {exc}{_read_outcome(exc)}",
                code="folder_counts_failed",
            ) from exc

        finally:
            imap.untagged_responses.pop("LIST", None)
            status = imap.untagged_responses.pop("STATUS", [])

        if typ != "OK":
            reason = data[0] if data else b""
            text = (
                reason.decode("utf-8", "replace")
                if isinstance(reason, bytes)
                else str(reason)
            )

            raise MailctlError(
                f"LIST-STATUS failed -- {typ} {text}",
                code="folder_counts_failed",
            )

        return parse_status(status)

    # ------------------------------------------------------------------------
    def server(self) -> ServerProfile:
        """Return the profile of the server software this session is on.

        Probed on first use and kept, so a session that never asks sends no
        ``ID`` at all.
        """
        if self._server is None:
            self._server = select_server(self.identity())

        return self._server

    # ------------------------------------------------------------------------
    def is_subscribed(self, folder: str) -> bool:
        """Whether a (already normalized) folder is subscribed to.

        Answered from LSUB, never from LIST: existing is what LIST reports,
        and being drawn in a mail client is what this reports.
        """
        return any(
            same_folder(candidate, folder) for candidate in self._subscribed
        )

    # ------------------------------------------------------------------------
    def subscribe(self, folder: str) -> None:
        """Subscribe to a folder, and confirm the server agrees it took.

        The confirmation is not ceremony. No server advertises whether its
        CREATE subscribes on its own, and a SUBSCRIBE that returns OK is
        still only the server's word for it -- so the only way to know is
        to re-read LSUB and look. Assuming the write took is precisely the
        mistake that shipped the invisible folder.
        """
        client = self._require_client()
        self._log(f"subscribing to folder {folder!r}")

        try:
            with self._waiting(self.write_timeout):
                client.subscribe_folder(folder)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not subscribe to folder {folder!r} -- {exc}"
                f"{_write_outcome(exc)}",
                code="subscription_failed",
            ) from exc

        self._read_folders(CHANGE_ACCEPTED)

        if not self.is_subscribed(folder):
            raise MailctlError(
                f"the server accepted SUBSCRIBE for {folder!r} but still "
                f"does not list it as subscribed (LSUB), so mail clients "
                f"will not show it",
                code="subscribe_unconfirmed",
            )

    # ------------------------------------------------------------------------
    def unsubscribe(self, folder: str) -> None:
        """Unsubscribe from a folder, hiding it from mail clients."""
        client = self._require_client()
        self._log(f"unsubscribing from folder {folder!r}")

        try:
            with self._waiting(self.write_timeout):
                client.unsubscribe_folder(folder)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not unsubscribe from folder {folder!r} -- {exc}"
                f"{_write_outcome(exc)}",
                code="subscription_failed",
            ) from exc

        self._read_folders(CHANGE_ACCEPTED)

    # ------------------------------------------------------------------------
    def create_folder(self, folder: str) -> None:
        """Create a folder, as named; subscribing to it is a second step."""
        client = self._require_client()
        self._log(f"creating folder {folder!r}")

        try:
            with self._waiting(self.write_timeout):
                client.create_folder(folder)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not create folder {folder!r} -- {exc}"
                f"{_write_outcome(exc)}",
                code="folder_create_failed",
            ) from exc

        self._read_folders(CHANGE_ACCEPTED)

    # ------------------------------------------------------------------------
    def rename_folder(self, old: str, new: str) -> None:
        """Rename a folder; the server moves the folders under it too.

        Subscriptions are left as they were (RFC 3501 section 6.3.5), and
        the cached lists are re-read so a caller sees what RENAME did.
        """
        client = self._require_client()
        self._log(f"renaming folder {old!r} to {new!r}")

        try:
            with self._waiting(self.write_timeout):
                client.rename_folder(old, new)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not rename folder {old!r} to {new!r} -- {exc}"
                f"{_write_outcome(exc)}",
                code="folder_rename_failed",
            ) from exc

        # The selected folder may have been the one renamed; select afresh
        # rather than trust a name that no longer exists.
        self._selected = None
        self._read_folders(CHANGE_ACCEPTED)

    # ------------------------------------------------------------------------
    def message_count(self, folder: str) -> int:
        """How many messages ``folder`` holds (STATUS MESSAGES)."""
        client = self._require_client()

        try:
            status = client.folder_status(folder, ["MESSAGES"])

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not read the message count of {folder!r} -- {exc}"
                f"{_read_outcome(exc)}",
                code="message_count_failed",
            ) from exc

        return int(status[b"MESSAGES"])

    # ------------------------------------------------------------------------
    def noop(self) -> None:
        """Send NOOP, which changes nothing, to learn the connection still
        answers: a server that has logged an idle client out says BYE.

        Nothing cached will do instead -- IMAPClient keeps the capability
        list it read at login -- so this is one real exchange. It waits
        ``probe_timeout`` only, so a dead connection is found quickly.
        """
        client = self._require_client()

        try:
            with self._waiting(self.probe_timeout):
                client.noop()

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"NOOP failed -- {exc}{_read_outcome(exc)}", code="noop_failed"
            ) from exc

    # ------------------------------------------------------------------------
    def search_uids(self, criteria: SearchCriteria, folder: str) -> list[int]:
        """Return the UIDs the server matches for ``criteria`` in ``folder``.

        The folder is selected read-only first. These are candidates: IMAP
        can only substring-match, so a caller holding the real comparison
        semantics narrows them against the headers ``fetch_headers``
        returns.
        """
        self._select(folder, readonly=True)

        return self._criteria_candidates(criteria, folder)

    # ------------------------------------------------------------------------
    def _criteria_candidates(
        self, criteria: SearchCriteria, folder: str
    ) -> list[int]:
        """Run the criteria's IMAP SEARCH in the selected folder."""
        client = self._require_client()

        key = criteria.imap_search_key()
        self._log(f"searching {folder!r} with {key}")
        wire_key, charset = encode_search_key(key)

        try:
            # IMAPClient is unannotated, so pyright takes ``criteria``'s
            # type from its "ALL" default; it documents a sequence too.
            return list(
                client.search(
                    wire_key,  # pyright: ignore[reportArgumentType]
                    charset=charset,
                )
            )

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"search in {folder!r} failed -- {exc}{_read_outcome(exc)}",
                code="search_failed",
            ) from exc

    # ------------------------------------------------------------------------
    def fetch_headers(
        self, uids: list[int], folder: str
    ) -> list[FetchedMessage]:
        """Fetch the headers and date of ``uids`` in ``folder``.

        Returned in UID order, one per message the server still has. A
        broad search can return far more candidates than --max-messages
        (the cap applies once the caller has narrowed them), so the FETCH
        is chunked for the same line-length reason as the bulk writes.
        """
        client = self._require_client()
        self._ensure_selected(folder)
        fetched = {}

        # Announces the caller's narrowing, which follows this fetch; the
        # wording is what --verbose has always printed here.
        self._log(f"{len(uids)} candidate message(s); re-checking headers")

        try:
            for chunk in chunked(uids):
                fetched.update(
                    client.fetch(chunk, ["BODY.PEEK[HEADER]", "INTERNALDATE"])
                )

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"fetch failed -- {exc}{_read_outcome(exc)}",
                code="fetch_failed",
            ) from exc

        return [
            _fetched(uid, data, folder)
            for uid, data in sorted(fetched.items())
        ]

    # ------------------------------------------------------------------------
    def fetch_summaries(
        self, uids: list[int], folder: str
    ) -> list[FetchedMessage]:
        """Fetch what a listing shows of ``uids`` in ``folder``.

        One FETCH of headers, date, size, flags, and structure; returned in
        the order asked for, one per message the server still has -- a UID
        a search returned and the fetch did not was expunged in between.
        """
        client = self._require_client()
        self._ensure_selected(folder)

        try:
            fetched = client.fetch(uids, SUMMARY_ITEMS)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"fetch failed -- {exc}{_read_outcome(exc)}",
                code="fetch_failed",
            ) from exc

        return [
            _fetched(uid, fetched[uid], folder)
            for uid in uids
            if fetched.get(uid)
        ]

    # ------------------------------------------------------------------------
    def fetch_openings(self, uids: list[int], folder: str) -> dict[int, bytes]:
        """The start of each of ``uids`` in ``folder``, by UID: its header
        and the first ``OPENING_BYTES`` of its text, for a preview. One
        FETCH; a message the server no longer has is left out."""
        client = self._require_client()
        self._ensure_selected(folder)

        try:
            fetched = client.fetch(uids, OPENING_ITEMS)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"fetch failed -- {exc}{_read_outcome(exc)}",
                code="fetch_failed",
            ) from exc

        return {
            uid: _bytes(data.get(b"BODY[HEADER]")) + _partial_text(data)
            for uid, data in fetched.items()
            if data
        }

    # ------------------------------------------------------------------------
    def execute(self, plan: MailActionPlan) -> MailActionResult:
        """Carry out a plan and report what was done.

        Work goes to the server in chunks of ``BULK_CHUNK`` UIDs, and each
        chunk is finished -- flagged, then moved or deleted -- before the
        next starts, so a failure leaves whole chunks done and later ones
        untouched. Flags go first within a chunk because a move invalidates
        the UIDs the flag call would otherwise use. A failure after the
        first chunk raises :class:`PartialExecution` with the counts. Of
        several messages, the error's ``fields`` name the UIDs ``done``,
        those of the chunk that ``failed``, and those ``left`` unsent.
        Where opening the folder for a chunk fails, none of that chunk was
        sent, so it is ``left``. Where that is the first chunk, the error
        is raised as it is, naming no UIDs.

        Nothing here asks the user anything: whether a plan should run at
        all is the caller's decision, already made by the time this is
        called. A chunk is refused where the source no longer has the
        plan's UIDVALIDITY (:meth:`_select_for_write`).
        """
        if plan.is_empty:
            return MailActionResult()

        flags = [flag.encode() for flag in plan.flags]
        done = MailActionResult()

        sent = 0

        for chunk in chunked(plan.uids):
            failed: list[int] = []

            try:
                self._select_for_write(plan.source, plan.uidvalidity)
                failed = chunk
                step = self._execute_chunk(plan, chunk, flags)

            except MailctlError as exc:
                if plan.count == 1 or not (sent or failed):
                    raise

                reached = {
                    **exc.fields,
                    "done": plan.uids[:sent],
                    "failed": failed,
                    "left": plan.uids[sent + len(failed) :],
                }

                if not sent:
                    raise MailctlError(
                        str(exc), code=exc.code, fields=reached
                    ) from exc

                fallback = (
                    plan.moves
                    and not self._require_client().has_capability("MOVE")
                )

                raise PartialExecution(
                    exc,
                    done,
                    plan.count,
                    fallback,
                    plan.destination,
                    code="partial_execution",
                    fields=reached,
                ) from exc

            sent += len(chunk)
            done = MailActionResult(
                flagged=done.flagged + step.flagged,
                moved=done.moved + step.moved,
                deleted=done.deleted + step.deleted,
            )

        return done

    # ------------------------------------------------------------------------
    def _execute_chunk(
        self, plan: MailActionPlan, uids: list[int], flags: list[bytes]
    ) -> MailActionResult:
        """Apply the whole plan to one chunk of its UIDs."""
        flagged = 0

        if flags:
            self.add_flags(uids, flags)
            flagged = len(uids)

        if plan.discard:
            return MailActionResult(flagged=flagged, deleted=self.delete(uids))

        if plan.moves:
            return MailActionResult(
                flagged=flagged, moved=self.move(uids, plan.destination)
            )

        return MailActionResult(flagged=flagged)

    # ------------------------------------------------------------------------
    def _select(self, folder: str, readonly: bool = True) -> None:
        """Select a folder, naming it in the error if it is missing."""
        client = self._require_client()

        # A failed SELECT leaves nothing selected (RFC 3501 6.3.1).
        self._selected = None
        self._selected_validity = None

        try:
            response = client.select_folder(folder, readonly=readonly)

        except OSError as exc:
            # Not a folder that cannot be opened: the connection went.
            raise MailctlError(
                f"SELECT {folder!r} failed -- {exc}{_read_outcome(exc)}",
                code="folder_select_failed",
            ) from exc

        except IMAPClientError as exc:
            # Said only once the server has refused, since the list may
            # be older than the folder.
            if not selectable(self._attributes.get(folder, ())):
                raise MailctlError(
                    f"cannot open folder {folder!r}: it exists only as a "
                    f"parent of other folders, so it holds no mail.",
                    code="folder_unopenable",
                    fields={"operation": "folder list", "parent_only": True},
                ) from exc

            raise MailctlError(
                (
                    f"cannot open folder {folder!r} -- "
                    f"{str(exc).rstrip('.')}. "
                    f"{case_variant_hint(folder, self._folders)}"
                ).rstrip(),
                code="folder_unopenable",
                fields={"operation": "folder list"},
            ) from exc

        self._selected = folder
        self._selected_validity = _validity(response)

    # ------------------------------------------------------------------------
    def _select_for_write(
        self, folder: str, expected: int | None, readonly: bool = False
    ) -> None:
        """Select ``folder`` afresh for a write by UID, refusing it unless
        the UIDVALIDITY this selection reports is ``expected``.

        A folder selected before now may have been deleted and made again
        since, and goes on answering as it was. Checking the selection the
        write goes out on leaves only the time between this SELECT and the
        write's commands. A server may still apply one to a folder made
        again in that time: Dovecot does for MOVE, though not for STORE or
        COPY. None checks nothing.
        """
        self._select(folder, readonly=readonly)

        current = self._selected_validity

        if expected is None or current == expected:
            return

        if current is None:
            raise MailctlError(
                f"the server reports no UIDVALIDITY for {folder!r}, so UIDs "
                f"valid under {expected} cannot be checked. {UNSENT}",
                code="no_uidvalidity",
                fields={"folder": folder},
            )

        raise MailctlError(
            f"the UIDs for {folder!r} were valid under UIDVALIDITY "
            f"{expected}, but the folder's is now {current}: the server has "
            f"renumbered it, so they may name other messages. {UNSENT}",
            code="uidvalidity_changed",
            fields={
                "folder": folder,
                "given": expected,
                "current": current,
                "operation": "mail search",
            },
        )

    # ------------------------------------------------------------------------
    def _checked_chunks(
        self,
        folder: str,
        uids: list[int],
        uidvalidity: int | None,
        readonly: bool = False,
    ) -> Iterator[list[int]]:
        """``uids`` in chunks, ``folder`` selected and checked for each
        (:meth:`_select_for_write`) just before it is given. A refusal after
        the first is ``partial_execution``, with the UIDs as
        :meth:`execute` names them."""
        sent = 0

        for chunk in chunked(uids):
            try:
                self._select_for_write(folder, uidvalidity, readonly)

            except MailctlError as exc:
                if not sent:
                    raise

                why = str(exc).rstrip(".")

                raise MailctlError(
                    f"{why} -- stopped part-way: {sent} of {len(uids)} "
                    f"message(s) were fully processed, in batches of "
                    f"{BULK_CHUNK}; later batches were not touched.",
                    code="partial_execution",
                    fields={
                        **exc.fields,
                        "done": uids[:sent],
                        "failed": [],
                        "left": uids[sent:],
                    },
                ) from exc

            yield chunk
            sent += len(chunk)

    # ------------------------------------------------------------------------
    def uidvalidity(self, folder: str, fresh: bool = False) -> int | None:
        """The UIDVALIDITY of ``folder``: what its UIDs are valid under.

        A UID names one message only together with this value (RFC 9051
        section 2.3.1.1), and a change means every UID remembered from
        before it may name another message. SELECT and EXAMINE report it,
        so the folder's own selection is where it is read: the one this
        connection holds already, or an EXAMINE made now, which a read that
        follows keeps using. None when the server reported none.

        The selection this connection already holds gives the value that
        UIDs read from it are valid under, even once another client has
        deleted the folder and made it again. ``fresh`` makes an EXAMINE
        now, which shows that.
        """
        if fresh:
            self._select(folder, readonly=True)

        else:
            self._ensure_selected(folder)

        return self._selected_validity

    # ------------------------------------------------------------------------
    def _ensure_selected(self, folder: str) -> None:
        """Select ``folder`` read-only unless this connection has it
        selected already.

        A fetch names its folder rather than trusting whatever the last
        call left selected: another caller, or a reconnect, may have
        changed it. Skipping the SELECT only when the folder is already
        the selected one keeps the wire what it was for the search and
        fetch that run back to back.
        """
        if self._selected != folder:
            self._select(folder, readonly=True)

    # ------------------------------------------------------------------------
    def add_flags(self, uids: list[int], flags: Sequence[str | bytes]) -> None:
        """Set flags on messages in the currently selected folder."""
        client = self._require_client()
        self._log(f"flagging {len(uids)} message(s) with {flags}")

        try:
            with self._waiting(self.write_timeout):
                client.add_flags(uids, flags)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not set flags -- {exc}{_write_outcome(exc)}",
                code="flags_failed",
            ) from exc

    # ------------------------------------------------------------------------
    def add_folder_flags(
        self,
        folder: str,
        uids: list[int],
        flags: list[str],
        uidvalidity: int | None = None,
    ) -> None:
        """STORE +FLAGS on ``uids`` in ``folder``, selected read-write, and
        refused where that selection's UIDVALIDITY is not ``uidvalidity``.
        ``uidvalidity`` None checks nothing."""
        client = self._require_client()
        self._store_flags(
            folder, uids, flags, uidvalidity, client.add_flags, "set"
        )

    # ------------------------------------------------------------------------
    def remove_folder_flags(
        self,
        folder: str,
        uids: list[int],
        flags: list[str],
        uidvalidity: int | None = None,
    ) -> None:
        """STORE -FLAGS, otherwise as :meth:`add_folder_flags`."""
        client = self._require_client()
        self._store_flags(
            folder, uids, flags, uidvalidity, client.remove_flags, "clear"
        )

    # ------------------------------------------------------------------------
    def _store_flags(
        self,
        folder: str,
        uids: list[int],
        flags: list[str],
        uidvalidity: int | None,
        store: Callable,
        verb: str,
    ) -> None:
        """Send one STORE per chunk of ``uids``; ``store`` is the
        IMAPClient method whose sign it carries."""
        if not uids or not flags:
            return

        self._log(f"{verb} {flags} on {len(uids)} message(s) in {folder!r}")

        encoded = [flag.encode() for flag in flags]

        for chunk in self._checked_chunks(folder, uids, uidvalidity):
            try:
                with self._waiting(self.write_timeout):
                    store(chunk, encoded)

            except (IMAPClientError, OSError) as exc:
                raise MailctlError(
                    f"could not {verb} flags in {folder!r} -- {exc}"
                    f"{_write_outcome(exc)}",
                    code="flags_failed",
                ) from exc

    # ------------------------------------------------------------------------
    def move(self, uids: list[int], destination: str) -> int:
        """Move messages out of the selected folder into ``destination``.

        Prefers RFC 6851 MOVE, which is atomic. The fallback is the classic
        COPY + \\Deleted + EXPUNGE dance; UID EXPUNGE is used when UIDPLUS
        is advertised so that only the copied messages are expunged, never
        someone else's concurrently-deleted mail.
        """
        client = self._require_client()

        if not uids:
            return 0

        try:
            with self._waiting(self.write_timeout):
                if client.has_capability("MOVE"):
                    self._log(
                        f"MOVE {len(uids)} message(s) to {destination!r}"
                    )
                    client.move(uids, destination)

                    return len(uids)

                self._log(
                    f"server has no MOVE; COPY+EXPUNGE {len(uids)} message(s) "
                    f"to {destination!r}"
                )

                client.copy(uids, destination)
                client.add_flags(uids, [b"\\Deleted"])

                if client.has_capability("UIDPLUS"):
                    client.uid_expunge(uids)

                else:
                    client.expunge()

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not move messages to {destination!r} -- {exc}"
                f"{_write_outcome(exc)}",
                code="move_failed",
            ) from exc

        return len(uids)

    # ------------------------------------------------------------------------
    def copy_messages(
        self,
        folder: str,
        uids: list[int],
        destination: str,
        uidvalidity: int | None = None,
    ) -> int:
        """COPY ``uids`` from ``folder`` into ``destination``, refused where
        the folder's UIDVALIDITY is not ``uidvalidity``. ``uidvalidity``
        None checks nothing.

        The originals are left as they were: nothing is flagged
        ``\\Deleted`` and nothing is expunged. The copies carry the
        originals' flags (RFC 3501 section 6.4.7). Sent in chunks, and a
        failure after the first says how many were copied, because a
        second run copies those again.
        """
        client = self._require_client()

        if not uids:
            return 0

        self._log(f"COPY {len(uids)} message(s) to {destination!r}")

        copied = 0

        for chunk in self._checked_chunks(
            folder, uids, uidvalidity, readonly=True
        ):
            try:
                with self._waiting(self.write_timeout):
                    client.copy(chunk, destination)

            except (IMAPClientError, OSError) as exc:
                done = (
                    f" {copied} of {len(uids)} were copied before it failed, "
                    f"and copying again would copy them a second time."
                    if copied
                    else ""
                )

                raise MailctlError(
                    f"could not copy messages to {destination!r} -- {exc}"
                    f"{_write_outcome(exc)}.{done}",
                    code="copy_failed",
                ) from exc

            copied += len(chunk)

        return copied

    # ------------------------------------------------------------------------
    def append_message(
        self, folder: str, source: bytes, flags: Sequence[str]
    ) -> None:
        """APPEND ``source``, a whole message with CRLF line ends, to
        ``folder`` with ``flags`` set.

        Coded ``append_failed`` where the server refused it, and
        ``append_unconfirmed`` where the connection was lost before it
        answered, since the message may then be in the folder. A server
        without ``LITERAL+`` that refuses before it is sent the message is
        reported as ``append_unconfirmed`` too, though nothing was put there.
        """
        client = self._require_client()
        self._log(f"APPEND a {len(source)}-byte message to {folder!r}")

        try:
            with self._waiting(self.write_timeout):
                client.append(
                    folder, source, flags=[flag.encode() for flag in flags]
                )

        except (IMAPClientError, OSError) as exc:
            if connection_lost(exc):
                raise MailctlError(
                    f"the connection was lost before the server said whether "
                    f"it put a copy of the message in {folder!r}, so the "
                    f"copy may be there -- {exc}",
                    code="append_unconfirmed",
                ) from exc

            raise MailctlError(
                f"could not put a copy of the message in {folder!r} -- {exc}",
                code="append_failed",
            ) from exc

    # ------------------------------------------------------------------------
    def delete(self, uids: list[int]) -> int:
        """Delete messages from the selected folder, permanently."""
        client = self._require_client()

        if not uids:
            return 0

        self._log(f"deleting {len(uids)} message(s)")

        try:
            with self._waiting(self.write_timeout):
                client.add_flags(uids, [b"\\Deleted"])

                if client.has_capability("UIDPLUS"):
                    client.uid_expunge(uids)

                else:
                    client.expunge()

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"could not delete messages -- {exc}{_write_outcome(exc)}",
                code="delete_failed",
            ) from exc

        return len(uids)

    # ------------------------------------------------------------------------
    def remove_message(
        self, folder: str, uid: int, uidvalidity: int | None
    ) -> None:
        """Remove message ``uid`` from ``folder`` for good, and no other,
        refused where the folder's UIDVALIDITY is not ``uidvalidity``. None
        checks nothing.

        Unlike :meth:`delete`, never a plain EXPUNGE, which removes every
        message another client has marked ``\\Deleted`` too. A server
        without ``UIDPLUS`` offers nothing else, so there it is refused,
        coded ``remove_unsupported``, before the message is marked.

        Coded ``remove_unconfirmed`` where the connection was lost, since
        the message may be gone, and ``remove_failed`` where the server
        refused, which may leave the message there marked ``\\Deleted``.
        """
        client = self._require_client()
        self._select_for_write(folder, uidvalidity)

        if not client.has_capability("UIDPLUS"):
            raise MailctlError(
                "the mail server cannot remove one message without also "
                "removing any other that is marked as deleted, so nothing "
                "was removed",
                code="remove_unsupported",
                fields={"folder": folder, "uid": uid},
            )

        self._log(f"removing message {uid} from {folder!r}")

        try:
            with self._waiting(self.write_timeout):
                client.add_flags([uid], [b"\\Deleted"])
                client.uid_expunge([uid])

        except (IMAPClientError, OSError) as exc:
            if connection_lost(exc):
                raise MailctlError(
                    f"the connection was lost before the server said whether "
                    f"it removed message {uid} from {folder!r}, so it may be "
                    f"gone -- {exc}",
                    code="remove_unconfirmed",
                    fields={"folder": folder, "uid": uid},
                ) from exc

            raise MailctlError(
                f"could not remove message {uid} from {folder!r}. It is "
                f"still there, and may now be marked as deleted -- {exc}",
                code="remove_failed",
                fields={"folder": folder, "uid": uid},
            ) from exc

    # ------------------------------------------------------------------------
    def fetch_message_headers(self, folder: str, uid: int):
        """Return one message's headers, for ``--like``."""
        data = self._fetch_one(folder, uid, ["BODY.PEEK[HEADER]"])

        return email.message_from_bytes(data.get(b"BODY[HEADER]") or b"")

    # ------------------------------------------------------------------------
    def fetch_message_source(
        self, folder: str, uid: int
    ) -> tuple[bytes, tuple[str, ...]]:
        """Return one message's full RFC 822 source and its flags, without
        marking it read."""
        data = self._fetch_one(folder, uid, SOURCE_ITEMS)

        return data.get(b"BODY[]") or b"", flag_names(data.get(b"FLAGS"))

    # ------------------------------------------------------------------------
    def fetch_message_flags(self, folder: str, uid: int) -> tuple[str, ...]:
        """Return one message's flags as the server keeps them.

        ``folder`` is selected again, even where it is already. The value
        ``uidvalidity`` then gives is the folder's as it is now, and a flag
        the server took only until the folder was next selected (RFC 9051
        section 7.1, PERMANENTFLAGS) is not among the flags.
        """
        data = self._fetch_one(folder, uid, ["FLAGS"])

        return flag_names(data.get(b"FLAGS"))

    # ------------------------------------------------------------------------
    def _fetch_one(self, folder: str, uid: int, items: list[str]) -> dict:
        """FETCH ``items`` for one UID from ``folder``, selected read-only."""
        client = self._require_client()
        self._select(folder, readonly=True)

        try:
            fetched = client.fetch([uid], items)

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"fetch failed -- {exc}{_read_outcome(exc)}",
                code="fetch_failed",
            ) from exc

        data = fetched.get(uid)

        if not data:
            raise NoSuchMessage(
                f"no message with uid {uid} in {folder!r}",
                code="no_such_message",
            )

        return data

    # ------------------------------------------------------------------------
    def raw_search(self, folder: str, expression: str) -> list[int]:
        """Run a raw IMAP SEARCH expression, for ``search --raw``."""
        client = self._require_client()
        self._select(folder, readonly=True)

        self._log(f"raw search in {folder!r}: {expression}")
        _refuse_non_ascii(expression)

        try:
            return list(client.search(expression))

        except (IMAPClientError, OSError) as exc:
            advice = _read_outcome(exc) or (
                ". Use IMAP syntax, e.g. 'FROM boss@example.com' or 'UNSEEN'"
            )

            raise MailctlError(
                f"IMAP search {expression!r} failed -- {exc}{advice}.",
                code="raw_query_failed",
            ) from exc

    # ------------------------------------------------------------------------
    def sort_uids(
        self,
        folder: str,
        order: list[str],
        criteria: SearchCriteria | None = None,
        expression: str | None = None,
    ) -> list[int]:
        """Return the UIDs a search matches, in the server's sort order.

        One ``UID SORT`` (RFC 5256) in ``folder``, selected read-only:
        ``order`` is its sort criteria (``["REVERSE", "SIZE"]``), and the
        search is ``criteria``, else the raw ``expression``, else ``ALL``.
        The charset is always UTF-8, which RFC 5256 requires every server
        to take. The server must advertise ``SORT``.
        """
        client = self._require_client()
        self._select(folder, readonly=True)

        if criteria is not None:
            key, _charset = encode_search_key(criteria.imap_search_key())

        else:
            key = expression or "ALL"
            _refuse_non_ascii(key)

        self._log(f"sorting {folder!r} by {' '.join(order)} with {key}")

        try:
            # As in search(): pyright infers ``criteria: str`` from
            # IMAPClient's default, where a sequence is documented.
            return list(
                client.sort(
                    order,
                    key,  # pyright: ignore[reportArgumentType]
                    charset=SEARCH_CHARSET,
                )
            )

        except (IMAPClientError, OSError) as exc:
            raise MailctlError(
                f"sort in {folder!r} failed -- {exc}{_read_outcome(exc)}",
                code="search_failed",
            ) from exc


# ----------------------------------------------------------------------------
def _accepts(line: bytes | None) -> bool:
    """Whether a response line is a command's own OK, not an untagged one."""
    tag, _, answer = (line or b"").partition(b" ")

    return tag != b"*" and answer.startswith(b"OK ")


# ----------------------------------------------------------------------------
def _text_waiting(imap: Any) -> bool:
    """Whether the server has sent more than has been used, whether imaplib
    has read it yet or not.

    A byte found is used up, so the connection is good only for closing.
    """
    sock = imap.socket()
    limit = sock.gettimeout()
    sock.settimeout(0)

    # With nothing to read, Python 3.14 and later raise, and earlier ones
    # return None.
    try:
        return bool(imap.read(1))

    except BlockingIOError:
        return False

    finally:
        sock.settimeout(limit)


# ----------------------------------------------------------------------------
def _shut_down(client: IMAPClient) -> None:
    """Close a connection without a LOGOUT: it never logged in, so there
    is no session to end, or its LOGOUT failed. The socket may already be
    gone."""
    with contextlib.suppress(IMAPClientError, OSError):
        client.shutdown()


# ----------------------------------------------------------------------------
def _refuse_non_ascii(expression: str) -> None:
    """Refuse a raw search expression IMAPClient cannot send.

    IMAPClient sends a whole-string expression unquoted, so a non-ASCII
    one would go out as a single literal the server cannot parse as search
    keys. Only structured criteria can carry it.
    """
    if not expression.isascii():
        refused = (
            f"IMAP search {expression!r} has non-ASCII text, which a raw "
            f"expression cannot carry"
        )

        raise MailctlError(
            f"{refused}; criteria can, searching in {SEARCH_CHARSET}.",
            code="raw_non_ascii",
            fields={"refused": refused, "charset": SEARCH_CHARSET},
        )


# ----------------------------------------------------------------------------
def _validity(response) -> int | None:
    """The UIDVALIDITY in IMAPClient's SELECT response, if it has one."""
    value = (response or {}).get(b"UIDVALIDITY")

    return None if value is None else int(value)


# ----------------------------------------------------------------------------
def _partial_text(data: dict) -> bytes:
    """The text a partial ``BODY.PEEK[TEXT]<0.N>`` returned, which the
    server names by its origin alone, ``BODY[TEXT]<0>``."""
    return next(
        (
            _bytes(value)
            for key, value in data.items()
            if isinstance(key, bytes) and key.startswith(b"BODY[TEXT]")
        ),
        b"",
    )


# ----------------------------------------------------------------------------
def _bytes(value) -> bytes:
    """A fetched section's bytes; nothing, where the server sent NIL."""
    return value if isinstance(value, bytes) else b""


# ----------------------------------------------------------------------------
def _fetched(uid: int, data: dict, folder: str) -> FetchedMessage:
    """One FETCH response as its parsed headers and its summary."""
    headers = email.message_from_bytes(data.get(b"BODY[HEADER]") or b"")

    return FetchedMessage(headers, summarize(uid, data, headers, folder))
