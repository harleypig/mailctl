"""The submission session, over smtplib.

:class:`SmtpSession` logs in to a submission server over TLS and sends it a
finished message. It takes plain connection parameters, so nothing here
knows which host, which configuration, or which front-end is calling, and
it builds no message: it sends the bytes it is given.

Four things smtplib leaves to its caller, or does otherwise, are settled
here:

* **A password goes out once.** ``smtplib.login`` tries every login method
  the server offers, so a refused password would be sent once per method.
* **The server's answer to a login is never repeated**, since it may quote
  the login line. Only its number is. A later answer that quotes it is
  withheld.
* **A message goes to every recipient or to none.** ``smtplib.sendmail``
  sends to those the server accepted and reports the rest, so correcting
  one address and sending again would reach the others twice.
* **A lost answer is told apart from a refusal.** Once the text has gone
  out, a connection lost before the server answers may have delivered it.

``smtplib.SMTPException`` is an ``OSError``, so a refusal is raised here
only outside the handler that met one: chained to it, a refusal would read
as a lost connection to anything looking for an ``OSError``.
"""

import base64
import contextlib
import re
import smtplib
import ssl
from collections.abc import Callable, Iterator, Sequence
from typing import Any, Protocol

from ... import MailctlError

__all__ = [
    "Revealable",
    "SmtpAuthenticationError",
    "SmtpConnectionError",
    "SmtpRefusedError",
    "SmtpSession",
    "SmtpTLSError",
    "connection_lost",
]

# How long, in seconds, the server may send nothing before the connection
# is given up as lost. Each bounds one wait on the socket.
CONNECT_TIMEOUT = 15.0
READ_TIMEOUT = 60.0

# RFC 5321 section 4.5.3.2.6 asks for 10 minutes after the text: a server
# may scan the message before it answers, and giving up early leaves nobody
# knowing whether it was sent.
SEND_TIMEOUT = 600.0

# For NOOP and QUIT, which a live server answers at once.
PROBE_TIMEOUT = 10.0

# What this client calls itself: an address literal, as RFC 5321 section
# 4.1.4 has a client with no public name do. smtplib's default looks the
# machine's name up, which can stall, and the server would then write that
# name into every message sent.
EHLO_NAME = "[127.0.0.1]"

# The step of a send the server refused.
SENDER = "sender"
RECIPIENTS = "recipients"
CONTENT = "content"

# What stands in for an answer that may repeat part of the login. It is
# shown in the answer's place, as in "(550 ...)".
WITHHELD = "[answer withheld: it may repeat part of the login]"

# How much of the start of a password gives it away, as Secret.repeated_in
# has it. A server may cut short what it repeats.
TELLING = 4

# What WholeLines puts before a line, so that smtplib trims no space off it.
GUARD = b">"

# The guard, and the status after it as far as there is one.
STATUS = re.compile(rb"(?m)^" + GUARD + rb"(?:\d{3}[ -]?)?")

# The guard, and what smtplib takes for a status whatever it is.
FIRST_FOUR = re.compile(rb"(?m)^" + GUARD + rb".{0,4}")

# A bare address that is safe inside the <> of a command: ASCII, and no
# space or bracket outside a quoted local part.
ADDRESS = re.compile(
    r"""(?:[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+|"(?:[ !#-\[\]-~]|\\[ -~])+")"""
    r"@[A-Za-z0-9.:_\[\]-]+"
)

# A CR or LF on its own, which some servers take for a line end, so that
# text after it could pass for commands; a NUL, which some drop, so that a
# dot after it could start a line; or a byte that is not ASCII.
UNSENDABLE = re.compile(rb"\r(?!\n)|(?<!\r)\n|[^\x01-\x7f]")


class Revealable(Protocol):
    """A credential that hands its value over only when asked directly, and
    says whether a text may repeat it without handing it over."""

    def reveal(self) -> str: ...

    def repeated_in(self, text: str) -> bool: ...


class SmtpConnectionError(MailctlError):
    """The server could not be reached, or the connection was lost."""


class SmtpTLSError(MailctlError):
    """The server was reached and TLS failed, or is not offered."""


class SmtpAuthenticationError(MailctlError):
    """The server was reached and the login was not accepted.

    ``reason`` is never the server's own words, which may repeat the
    password.
    """

    def __init__(self, username: str, reason: str, *, code: str):
        super().__init__(
            f"the login for {username!r} was refused [{reason}]", code=code
        )
        self.reason = reason


class SmtpRefusedError(MailctlError):
    """The server refused the message, and sent it to nobody.

    ``step`` is what it refused: the ``sender``, the ``recipients``, or the
    ``content``. ``status`` and ``reply`` are its answer, the first one
    where it refused several recipients. ``refused`` is each recipient the
    answers single out, and is empty where they do not: a server may hold
    back its refusal of the sender until it is given a recipient.
    ``sender_barred`` says the answer was one of the session's
    ``sender_refusals``. ``closing`` says the connection cannot be used
    again.
    """

    def __init__(
        self,
        step: str,
        status: int,
        reply: str,
        *,
        refused: Sequence[str] = (),
        sender_barred: bool = False,
        closing: bool = False,
        code: str,
    ):
        super().__init__(
            f"the server refused the message ({status} {reply})", code=code
        )
        self.step = step
        self.status = status
        self.reply = reply
        self.refused = tuple(refused)
        self.sender_barred = sender_barred
        self.closing = closing


class WholeLines:
    """What smtplib reads answers through once logged in, so that each comes
    back whole.

    smtplib drops the first four characters of every line, taking them for
    a status. A malformed answer has its words there, and what is left of a
    password without its start is not known for one. So each line is given
    its first four again, for smtplib to read and drop.
    """

    # ------------------------------------------------------------------------
    def __init__(self, file: Any):
        self._file = file

    # ------------------------------------------------------------------------
    def readline(self, size: int) -> bytes:
        line = self._file.readline(size)

        return line and line[:4].ljust(4) + GUARD + line

    # ------------------------------------------------------------------------
    def peek(self, size: int) -> bytes:
        return self._file.peek(size)

    # ------------------------------------------------------------------------
    def close(self) -> None:
        self._file.close()


# ----------------------------------------------------------------------------
def connection_lost(error: BaseException) -> bool:
    """Whether the connection ``error`` came from is gone: lost, or closed
    by the server as it refused something."""
    current: BaseException | None = error

    while current is not None:
        if isinstance(current, SmtpConnectionError):
            return True

        if isinstance(current, SmtpRefusedError):
            return current.closing

        current = current.__cause__

    return False


# ----------------------------------------------------------------------------
def _words(reply: bytes) -> str:
    """The server's words on one line, without the statuses
    :class:`WholeLines` leaves in, and with nothing a terminal would act
    on."""
    text = STATUS.sub(b"", reply).decode("utf-8", "replace")

    return " ".join(
        "".join(char if char.isprintable() else " " for char in text).split()
    )


# ----------------------------------------------------------------------------
def _singled_out(
    refused: dict[str, tuple[int, bytes]], accepted: bool
) -> tuple[str, ...]:
    """The recipients the server's answers show were refused for their own
    sake: another was ``accepted``, or answered differently, or the answer
    names the address. A 421 is about the connection."""
    answers = {
        address: answer
        for address, answer in refused.items()
        if answer[0] != 421
    }
    named = any(
        address.lower() in _words(reply).lower()
        for address, (_, reply) in answers.items()
    )

    if accepted or named or len(set(answers.values())) > 1:
        return tuple(answers)

    return ()


# ----------------------------------------------------------------------------
def _closed(source: bytes) -> bytes:
    """``source`` as DATA carries it: a dot starting a line doubled, and a
    line of one dot at the end."""
    text = re.sub(rb"(?m)^\.", b"..", source)

    return text + (b".\r\n" if text.endswith(b"\r\n") else b"\r\n.\r\n")


# ----------------------------------------------------------------------------
def _utf8(which: str, text: str) -> bytes:
    """A login's ``username`` or ``password``, as it is sent."""
    with contextlib.suppress(UnicodeEncodeError):
        return text.encode("utf-8")

    # Out here, because the encoding error holds the text it failed on, and
    # an error raised while it is handled carries it even ``from None``.
    raise MailctlError(
        f"the {which} holds a character that cannot be sent as UTF-8, so "
        f"the login was not sent",
        code="credentials_not_utf8",
        fields={"which": which},
    )


# ----------------------------------------------------------------------------
def _base64(login: bytes) -> str:
    return base64.b64encode(login).decode("ascii")


# ----------------------------------------------------------------------------
def _base64_start(login: bytes) -> str:
    """The base64 of ``login`` that stays the same whatever follows it."""
    return _base64(login)[: len(login) * 8 // 6]


# ----------------------------------------------------------------------------
def _repeats_ascii(words: str, password: bytes) -> bool:
    """Whether ``words`` hold the first four ASCII characters in a row of
    ``password``, in any case and whatever the backslashes.

    A server may escape a character that is not ASCII, in more ways than can
    be listed, but the ASCII beside it stays as it is.
    """
    run = re.search(rb"[ -~]{%d}" % TELLING, password.replace(b"\\", b""))

    return run is not None and (
        run[0].decode("ascii").casefold() in words.replace("\\", "").casefold()
    )


# ----------------------------------------------------------------------------
def _repeats_encoded(words: str, user: bytes, password: bytes) -> bool:
    """Whether ``words`` hold the start of ``password`` as either login
    method encodes it, in any case and wrapped or not."""
    unwrapped = "".join(words.casefold().split())
    telling = password[:TELLING]

    return any(
        _base64_start(login).casefold() in unwrapped
        for login in (telling, b"\0" + user + b"\0" + telling)
    )


# ----------------------------------------------------------------------------
def _check(sender: str, recipients: Sequence[str], source: bytes) -> None:
    """Refuse what could be read as more than one command or message,
    without quoting it."""
    bad = [
        step
        for step, addresses in ((SENDER, [sender]), (RECIPIENTS, recipients))
        if not all(map(ADDRESS.fullmatch, addresses))
    ]

    if UNSENDABLE.search(source):
        bad.append(CONTENT)

    if bad:
        raise MailctlError(
            f"the message was not sent: its {' and '.join(bad)} cannot be "
            f"given to a mail server as written",
            code="message_unsafe",
            fields={"parts": tuple(bad)},
        )


class SmtpSession:
    """A submission connection, logged in as one account."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: Callable[[], Revealable],
        tls: str = "ssl",
        progress: Callable[[str], None] | None = None,
        sender_refusals: Sequence[str] = (),
        connect_timeout: float = CONNECT_TIMEOUT,
        read_timeout: float = READ_TIMEOUT,
        send_timeout: float = SEND_TIMEOUT,
        probe_timeout: float = PROBE_TIMEOUT,
    ):
        """Record the settings; no connection is made until ``open()``.

        ``tls`` is ``ssl`` (implicit TLS) or ``starttls``. There is no mode
        without TLS.

        ``password`` is called only once the server is ready for the login,
        so a prompt or a credential command runs only when it is needed.
        ``progress`` receives step-by-step messages. ``sender_refusals``
        is how this server says a login may not send as an address, in
        lower case: SMTP has no status for it. It is looked for here, since
        the answer handed on may be withheld.
        """
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.tls = tls
        self.progress = progress
        self.sender_refusals = sender_refusals
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self.send_timeout = send_timeout
        self.probe_timeout = probe_timeout
        self.client: smtplib.SMTP | None = None

        # The credential last sent, kept to know it in a later answer.
        self._sent: Revealable | None = None

        # Whether the login went out, or may have: a front-end may try a
        # failed connection again by itself only where it did not.
        self._login_sent = False

    # ------------------------------------------------------------------------
    @property
    def _where(self) -> str:
        return f"{self.host}:{self.port}"

    # ------------------------------------------------------------------------
    def _log(self, message: str) -> None:
        if self.progress is not None:
            self.progress(message)

    # ------------------------------------------------------------------------
    def _lost(self, message: str) -> SmtpConnectionError:
        return SmtpConnectionError(
            message,
            code="connection_failed",
            fields={"login_sent": self._login_sent},
        )

    # ------------------------------------------------------------------------
    def _tls_failed(self, why: object) -> SmtpTLSError:
        return SmtpTLSError(
            f"TLS failure against {self._where} -- {why}.",
            code="tls_failed",
            fields={"login_sent": self._login_sent},
        )

    # ------------------------------------------------------------------------
    def open(self) -> None:
        """Connect, start TLS, and log in.

        Raises :class:`SmtpAuthenticationError` when the login is refused,
        :class:`SmtpTLSError` when TLS fails or is not offered, and
        :class:`SmtpConnectionError` for anything else. The last two say in
        ``fields.login_sent`` whether the login went out.
        """
        self._login_sent = False
        self._log(
            f"connecting to {self._where} (tls={self.tls}) as {self.username}"
        )

        try:
            with contextlib.ExitStack() as unopened:
                client = self._connect()
                unopened.callback(client.close)
                self._wait(client, self.read_timeout)

                if self.tls != "ssl":
                    self._start_tls(client)

                client.ehlo_or_helo_if_needed()
                self._log_in(client)
                unopened.pop_all()

        except ssl.SSLError as exc:
            raise self._tls_failed(exc) from exc

        except smtplib.SMTPResponseException as exc:
            # Before the login, so its words cannot repeat the password.
            raise self._lost(
                f"{self._where} would not start a session -- "
                f"{exc.smtp_code} {_words(_as_bytes(exc.smtp_error))}."
            ) from exc

        except OSError as exc:
            # Every other smtplib error too: each is an OSError.
            what = (
                f"lost the connection to {self._where} during the login"
                if self._login_sent
                else f"cannot reach {self._where}"
            )

            raise self._lost(f"{what} -- {exc}.") from exc

        client.file = WholeLines(client.file)
        self.client = client
        self._log("logged in")

    # ------------------------------------------------------------------------
    def _connect(self) -> smtplib.SMTP:
        if self.tls == "ssl":
            return smtplib.SMTP_SSL(
                self.host,
                self.port,
                local_hostname=EHLO_NAME,
                timeout=self.connect_timeout,
                context=ssl.create_default_context(),
            )

        return smtplib.SMTP(
            self.host,
            self.port,
            local_hostname=EHLO_NAME,
            timeout=self.connect_timeout,
        )

    # ------------------------------------------------------------------------
    @staticmethod
    def _wait(client: smtplib.SMTP, seconds: float) -> None:
        """Let one wait on the server last ``seconds`` from now on."""
        if client.sock is not None:
            client.sock.settimeout(seconds)

    # ------------------------------------------------------------------------
    def _start_tls(self, client: smtplib.SMTP) -> None:
        """Start TLS, and go no further where the server will not.

        smtplib drops whatever arrived before the handshake, the extension
        list included, so nothing sent in the clear is believed after it.
        """
        client.ehlo_or_helo_if_needed()

        if not client.has_extn("starttls"):
            raise self._tls_failed("the server does not offer STARTTLS")

        try:
            # The default context checks the certificate and the name on
            # it; smtplib's own default checks neither.
            client.starttls(context=ssl.create_default_context())
            refusal = None

        except smtplib.SMTPResponseException as exc:
            refusal = f"{exc.smtp_code} {_words(_as_bytes(exc.smtp_error))}"

        if refusal is not None:
            raise self._tls_failed(f"the server refused STARTTLS ({refusal})")

    # ------------------------------------------------------------------------
    def _log_in(self, client: smtplib.SMTP) -> None:
        """Send the login once, by one method, and read only the number of
        the answer."""
        offered = client.esmtp_features.get("auth", "").upper().split()
        method = next((m for m in ("PLAIN", "LOGIN") if m in offered), None)

        if method is None:
            # Not a refused login: nothing was sent, so nothing says the
            # password is wrong.
            raise MailctlError(
                f"{self._where} offers no login method mailctl has (PLAIN "
                f"or LOGIN), so the login was not sent",
                code="login_method_missing",
            )

        commands = self._login_commands(method)
        self._login_sent = True
        status = 0

        for command in commands:
            status, _ = client.docmd(command)

            if status != 334:
                break

        if status == 235:
            self._require_quiet(client)

            return

        if 500 <= status < 600:
            raise SmtpAuthenticationError(
                self.username, f"SMTP {status}", code="auth_failed"
            )

        # A 4xx says the server could not check the login, not that the
        # password is wrong; anything else is no answer to a login at all.
        raise self._lost(
            f"{self._where} could not take the login (SMTP {status})."
        )

    # ------------------------------------------------------------------------
    def _login_commands(self, method: str) -> list[str]:
        """What ``method`` sends, a line at a time. Encoded before anything
        is sent, so a name or password that cannot be is refused unsent."""
        self._sent = self.password()
        user, password = self._credentials(self._sent)

        if method == "PLAIN":
            # RFC 4616: no identity to act as, the user, the password.
            login = _base64(b"\0" + user + b"\0" + password)

            return [f"AUTH PLAIN {login}"]

        return ["AUTH LOGIN", _base64(user), _base64(password)]

    # ------------------------------------------------------------------------
    def _credentials(self, secret: Revealable) -> tuple[bytes, bytes]:
        return (
            _utf8("username", self.username),
            _utf8("password", secret.reveal()),
        )

    # ------------------------------------------------------------------------
    def _said(self, reply: bytes) -> str:
        """The server's words, unless they may repeat part of the login.

        Some limits are accepted. Not caught is an answer that:

        * shows only the middle or the end of the password;
        * writes it in a form the login methods do not send, such as in hex,
          percent-encoded, or with its letters spaced out;
        * escapes the characters of a password that are not ASCII, where it
          has no four in a row that are: no list of the ways to escape them
          would be whole;
        * folds the login, encoded or not, before the fourth character of the
          password, and either starts each line with more than a status, such
          as an enhanced status code (``550-5.5.2``), or folds it at a space
          of the password's own.

        A status is shown even so, and is the first three characters of a
        password that starts with digits and is sent as the whole answer.
        And leaving an answer out tells someone who knows the server's usual
        words that the password may start like them, or hold them where it
        is not ASCII.
        """
        words = _words(reply)

        if self._sent is None:
            return words

        # As it came as well, since a password may hold what tidying the
        # words took out, or start where a status goes.
        came = re.sub(rb"(?m)^" + GUARD, b"", reply)

        # And with its lines joined, since it may be folded over them. What
        # comes before each part is a status, or any four characters.
        unfolded = [
            start.sub(b"", reply).replace(b"\n", b"")
            for start in (STATUS, FIRST_FOUR)
        ]
        said = b"\n".join([came, words.encode(), *unfolded]).decode(
            "utf-8", "replace"
        )
        user, password = self._credentials(self._sent)

        if (
            self._sent.repeated_in(said)
            or _repeats_ascii(said, password)
            or _repeats_encoded(said, user, password)
        ):
            return WITHHELD

        return words

    # ------------------------------------------------------------------------
    def _require_quiet(self, client: smtplib.SMTP, note: str = "") -> None:
        """Refuse a connection holding text no command asked for.

        It would be read as the answer to the next command, and every later
        answer would be taken for the one before it.
        """
        # smtplib reads answers through this file, so it holds the rest of
        # whatever arrived with the last one.
        if client.sock is None or client.file is None:
            return

        waits = client.sock.gettimeout()
        client.sock.settimeout(0)

        try:
            unread = client.file.peek(1)

        except (BlockingIOError, ssl.SSLWantReadError):
            return

        finally:
            client.sock.settimeout(waits)

        why = "sent text nothing asked for" if unread else "hung up"

        raise self._lost(
            f"lost the connection to {self._where} -- it {why}.{note}"
        )

    # ------------------------------------------------------------------------
    def close(self) -> None:
        """Say goodbye, ignoring a connection that has already gone."""
        client, self.client = self.client, None

        if client is None:
            return

        with contextlib.suppress(OSError):
            self._wait(client, self.probe_timeout)
            client.quit()

        client.close()

    # ------------------------------------------------------------------------
    def _require_client(self) -> smtplib.SMTP:
        """Return the live client or fail loudly."""
        if self.client is None:
            raise MailctlError(
                "SMTP session is not open", code="internal_error"
            )

        return self.client

    # ------------------------------------------------------------------------
    @contextlib.contextmanager
    def _waiting(self, seconds: float) -> Iterator[smtplib.SMTP]:
        """The live client, each wait on the server lasting ``seconds``
        within the block."""
        client = self._require_client()
        self._wait(client, seconds)

        try:
            yield client

        finally:
            with contextlib.suppress(OSError):
                self._wait(client, self.read_timeout)

    # ------------------------------------------------------------------------
    def noop(self) -> None:
        """One exchange that changes nothing; raises
        :class:`SmtpConnectionError` unless the connection can be used."""
        try:
            with self._waiting(self.probe_timeout) as client:
                status, _ = client.noop()

        except OSError as exc:
            raise self._lost(
                f"lost the connection to {self._where} -- {exc}."
            ) from exc

        if status != 250:
            raise self._lost(
                f"{self._where} is closing the connection (SMTP {status})."
            )

    # ------------------------------------------------------------------------
    def send(
        self, sender: str, recipients: Sequence[str], source: bytes
    ) -> str:
        """Send ``source`` once, from ``sender`` to every one of
        ``recipients``, and return the server's words on accepting it.

        ``source`` is the finished message with CRLF line ends, in ASCII.
        The addresses are bare. What is not so is refused, coded
        ``message_unsafe``, before the server is told anything.

        Raises :class:`SmtpRefusedError` where the server refused it, and
        then nobody was sent it. Raises :class:`SmtpConnectionError` where
        the connection was lost first, coded ``send_unconfirmed`` where the
        text had gone out, so that it may have been sent.
        """
        _check(sender, recipients, source)

        try:
            with self._waiting(self.read_timeout) as client:
                self._require_quiet(client, note=" The message was not sent.")
                refusal = self._offer(client, sender, recipients, source)

        except OSError as exc:
            raise self._lost(
                f"lost the connection to {self._where} before the message "
                f"was sent -- {exc}. It was not sent."
            ) from exc

        if refusal is not None:
            raise refusal

        try:
            with self._waiting(self.send_timeout) as client:
                client.send(_closed(source))
                status, reply = client.getreply()

        except OSError as exc:
            raise self._unconfirmed(str(exc)) from exc

        if 200 <= status < 300:
            return self._said(reply)

        if 400 <= status < 600:
            raise self._refused(client, CONTENT, status, reply)

        raise self._unconfirmed(
            f"the server answered with an unexpected status ({status})"
        )

    # ------------------------------------------------------------------------
    def _offer(
        self,
        client: smtplib.SMTP,
        sender: str,
        recipients: Sequence[str],
        source: bytes,
    ) -> SmtpRefusedError | None:
        """Name the sender and every recipient, and ask to send the text;
        the refusal, if any."""
        # The size lets a server refuse a message too big before it is sent.
        size = f" SIZE={len(source)}" if client.has_extn("size") else ""

        # Written out, because smtplib's own mail() and rcpt() parse an
        # address again and may send another.
        status, reply = client.docmd("MAIL", f"FROM:<{sender}>{size}")

        if status != 250:
            return self._refused(client, SENDER, status, reply)

        # Every recipient is asked about, so all the bad ones are reported
        # at once.
        refused: dict[str, tuple[int, bytes]] = {}
        accepted = False

        for recipient in recipients:
            status, reply = client.docmd("RCPT", f"TO:<{recipient}>")

            if status in (250, 251):
                accepted = True

            else:
                refused[recipient] = (status, reply)

            if status == 421:
                break

        if refused:
            status, reply = next(iter(refused.values()))

            return self._refused(
                client,
                RECIPIENTS,
                status,
                reply,
                refused=_singled_out(refused, accepted),
            )

        status, reply = client.docmd("DATA")

        if status != 354:
            return self._refused(client, CONTENT, status, reply)

        return None

    # ------------------------------------------------------------------------
    def _refused(
        self,
        client: smtplib.SMTP,
        step: str,
        status: int,
        reply: bytes,
        refused: Sequence[str] = (),
    ) -> SmtpRefusedError:
        """The refusal, after telling the server to forget the message."""
        try:
            closing = status == 421 or client.rset()[0] != 250

        except OSError:
            closing = True

        return SmtpRefusedError(
            step,
            status,
            self._said(reply),
            refused=refused,
            sender_barred=any(
                phrase in _words(reply).lower()
                for phrase in self.sender_refusals
            ),
            closing=closing,
            code="send_refused",
        )

    # ------------------------------------------------------------------------
    def _unconfirmed(self, why: str) -> SmtpConnectionError:
        return SmtpConnectionError(
            f"the message was handed to {self._where}, but no usable answer "
            f"came back -- {why}. It may have been sent: check with the "
            f"recipient before sending it again.",
            code="send_unconfirmed",
        )


# ----------------------------------------------------------------------------
def _as_bytes(words: bytes | str) -> bytes:
    """smtplib gives a server's words as bytes, and its own as text."""
    return words.encode() if isinstance(words, str) else words
