"""The API's session, its methods, and the plan table between them.

One process holds one configuration, one account, and one session
(ADR 0008). ``initialize`` resolves the configuration from the process's
own arguments as the CLI does and opens the session, which connects
nothing until a method needs a half; ``shutdown``, or the end of input,
closes it. Requests are handled one at a time, in order.

A request in hand can be cancelled with the ``$/cancelRequest``
notification, naming its id. It stops before the next exchange with the
server, or before it starts, and is answered with ``REQUEST_CANCELLED``.
No write was sent, so nothing on the server changed: its data's
``written`` is false, meaning exactly that, though a read may have sent
the server text to check. Where the request wrote a backup first, the
data's ``backup`` is its path. A request that has sent a write is never
stopped -- a write may have landed, and is never sent again -- so it runs
to its end and is answered as it would have been: a result means it ran.
A cancel names only a request sent before it, so one for an id that is
not in hand or waiting its turn ahead of it is ignored.

A change is plan, decide, execute across the boundary. A ``.plan`` method
keeps the plan record here under a fresh id and returns the id beside the
plan's document; the ``.execute`` method takes the id and nothing the plan
already holds, so what was shown is what runs. An id is used once:
executed, failed, or discarded, it is gone. Only the newest
``PLANS_KEPT`` plans wait; making another drops the oldest, whose id is
then refused as any used one is.

A request that sends mail says whether the message went. A result means it
did, whatever became of its copy; an error met once the send has begun
carries ``sent`` in its data, and says the same in words
(:meth:`Server._say_sent`).
"""

import argparse
import json
import secrets
import sys
import traceback
from collections.abc import Callable, Collection
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, TextIO, TypeGuard

from .. import MailctlError, __version__, engine, json_output, utilities
from ..config import (
    SIEVE_TLS_MODES,
    Config,
    Secret,
    load_config,
    password_refused,
)
from ..criteria import FILTER_VERSION, Criteria, dump_filter, load_filter
from ..json_output import PROTOCOL_VERSION
from ..utilities.events import ScriptBackedUp, ServerAlert
from ..utilities.extend import ExtendRequest, LikeMessage
from ..utilities.folders import FolderPlan
from ..utilities.mail import (
    DEFAULT_MAX_MESSAGES,
    MailActionPlan,
    MailPassPlan,
)
from ..utilities.messages import DEFAULT_LIST_LIMIT, SortOrder
from ..utilities.optimize import KINDS as OPTIMIZE_KINDS
from ..utilities.rules import (
    PLACE_AFTER,
    PLACE_BEFORE,
    PLACE_FIRST,
    PLACE_LAST,
    ActionSpec,
    Placement,
    RuleRequest,
)
from ..utilities.senders import DEFAULT_MAX_MESSAGES as SENDERS_MAX_MESSAGES
from ..utilities.senders import DEFAULT_TOP as SENDERS_TOP
from .protocol import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    REFUSED,
    REQUEST_CANCELLED,
    Channel,
    ClientGone,
    InputFull,
    RequestCancelled,
    RpcError,
    is_response,
)

__all__ = ["METHODS", "PROTOCOL_METHODS", "PROTOCOL_VERSION", "Server"]

# What a client cannot have asked for: an action the CLI refuses by name,
# refused here the same way, by the provider.
REFUSED_ACTIONS = ("redirect", "notify", "vacation")

PLACEMENTS = (PLACE_FIRST, PLACE_LAST, PLACE_BEFORE, PLACE_AFTER)

# A parameter's type, as an error names it.
KINDS = {
    str: "a string",
    int: "a whole number",
    bool: "true or false",
    dict: "an object",
    list: "a list of strings",
}

# A list's type, as an error names it, by the type of its items.
LIST_KINDS = {
    str: "a list of strings",
    int: "a list of whole numbers",
    dict: "a list of objects",
}

_ABSENT = object()

# The notification that cancels a request, named as the Language Server
# Protocol names it, so a client that speaks LSP already knows it.
CANCEL_METHOD = "$/cancelRequest"

# Plans waiting at most; each holds its record, a filter set's text among
# them, so a client that abandons plans without discarding them cannot
# grow the table without bound. Far more than a client deciding one plan
# at a time needs.
PLANS_KEPT = 32


# ############################################################################
# Parameters
# ############################################################################


class Params:
    """A request's named parameters, taken one at a time and checked.

    Every refusal names the parameter and the type it needs, never the
    value given, which may be anything a client chose to send.
    """

    # ------------------------------------------------------------------------
    def __init__(self, values: dict):
        if "password" in values:
            raise RpcError(
                INVALID_PARAMS,
                "no method takes a password: the API reads it from its "
                "configuration, or asks for it with credentials.prompt",
            )

        self._values = dict(values)

    # ------------------------------------------------------------------------
    def take(
        self,
        name: str,
        kind: type,
        default: Any = _ABSENT,
        *,
        null: Any = _ABSENT,
        items: type = str,
    ) -> Any:
        """``name``'s value, of ``kind``; absent is ``default``, and refused
        where there is none. An explicit null is ``null`` where one is
        given, and otherwise the same as absent. A list's members are of
        ``items``."""
        value = self._values.pop(name, _ABSENT)

        if value is None and null is not _ABSENT:
            return null

        if value is None or value is _ABSENT:
            if default is _ABSENT:
                raise RpcError(INVALID_PARAMS, f"{name!r} is required")

            return default

        # bool is an int in Python, and true is not a number.
        wrong = not isinstance(value, kind) or (
            kind is int and isinstance(value, bool)
        )

        if kind is list and isinstance(value, list) and not wrong:
            wrong = not all(
                isinstance(item, items) and not isinstance(item, bool)
                for item in value
            )

        if wrong:
            named = LIST_KINDS[items] if kind is list else KINDS[kind]

            raise RpcError(INVALID_PARAMS, f"{name!r} must be {named}")

        return value

    # ------------------------------------------------------------------------
    def done(self) -> None:
        """Refuse whatever was given and not taken."""
        if self._values:
            raise RpcError(
                INVALID_PARAMS,
                f"unknown parameter(s) {', '.join(sorted(self._values))}",
            )


# ############################################################################
# The server
# ############################################################################


@dataclass(frozen=True)
class _Plan:
    """A plan waiting in the table: the command that made it, and it."""

    command: str
    record: Any


@dataclass(frozen=True)
class _MailPass:
    """A ``filter.apply.plan``: the existing-mail plan (None where the
    actions leave matching mail as it is), or the plan over several
    folders, the target folder's plan, and the ceiling the execute holds
    it to."""

    mail: MailActionPlan | MailPassPlan | None
    folder: FolderPlan
    max_messages: int

    # ------------------------------------------------------------------------
    @property
    def changes(self) -> bool:
        return bool(self.mail and self.mail.changes)


class Server:
    """One client's session, served from its requests in order."""

    # ------------------------------------------------------------------------
    def __init__(
        self,
        args: argparse.Namespace,
        channel: Channel,
        *,
        stderr: TextIO | None = None,
        rejected: MailctlError | None = None,
    ):
        self.args = args
        self.rejected = rejected
        self.channel = channel
        self.stderr = stderr or sys.stderr
        self.config: Config | None = None
        self.session: engine.Session | None = None
        self._stack = ExitStack()
        self._plans: dict[str, _Plan] = {}
        self._alerts_sent: set[tuple[str, str, str]] = set()
        self._log = False
        self._current: object = None

        # The request in hand: whether the client has cancelled it, and
        # whether it has sent a write, after which a cancel is too late.
        self._cancel_asked = False
        self._committed = False

        # Ids of requests cancelled while they waited their turn.
        self._cancelled_waiting: set[str | int] = set()

        # A backup the request in hand wrote before anything was stored.
        self._backup: str | None = None

        # How far the request in hand has got with a message it sends, as
        # ``json_output.send_failure`` takes it; None where it sends none.
        self._sending: str | None = None

    # ------------------------------------------------------------------------
    def run(self) -> None:
        """Serve requests until ``shutdown`` or the end of input, then
        close the session and stop reading the input."""
        try:
            while True:
                try:
                    message = self.channel.receive()

                except RpcError as error:
                    self.channel.fail(None, error)

                    continue

                if message is None or self.handle(message):
                    return

        finally:
            try:
                self._close()

            finally:
                self.channel.close()

    # ------------------------------------------------------------------------
    def handle(self, message: object) -> bool:
        """Answer one message; True once it was a ``shutdown``."""
        if is_response(message):
            # An answer to nothing this server is waiting on.
            return False

        ident = message.get("id") if isinstance(message, dict) else None
        valid_id = ident is None or (
            isinstance(ident, str | int) and not isinstance(ident, bool)
        )

        if (
            not isinstance(message, dict)
            or message.get("jsonrpc") != "2.0"
            or not isinstance(message.get("method"), str)
            or not valid_id
        ):
            self.channel.fail(
                ident if valid_id else None,
                RpcError(
                    INVALID_REQUEST,
                    'a request is an object with jsonrpc "2.0", a method '
                    "name, and a string or number id; batches are not "
                    "taken",
                ),
            )

            return False

        name = message["method"]
        notification = "id" not in message
        method = METHODS.get(name)
        waited_cancelled = ident in self._cancelled_waiting
        self._cancelled_waiting.discard(ident)

        if method is None:
            if not notification:
                self.channel.fail(
                    ident,
                    RpcError(METHOD_NOT_FOUND, f"no method {name!r}"),
                )

            return False

        self._current = ident
        self._cancel_asked = self._committed = False
        self._backup = None
        self._sending = None

        try:
            if waited_cancelled:
                raise RequestCancelled(name)

            # A cancel that came while the request waited its turn.
            self._checkpoint(False)

            params = message.get("params", {})

            if not isinstance(params, dict):
                raise RpcError(
                    INVALID_PARAMS, "params must be an object, by name"
                )

            result = method(self, Params(params), ident)

        except RequestCancelled:
            data: dict = {"written": False}

            if self._backup is not None:
                data["backup"] = self._backup

            return self._answer(
                notification,
                ident,
                RpcError(
                    REQUEST_CANCELLED,
                    "the request was cancelled; nothing on the server was "
                    "changed",
                    data,
                ),
            )

        except RpcError as error:
            self._diagnose(ident, name)

            return self._answer(notification, ident, error)

        except MailctlError as exc:
            self._diagnose(ident, name)

            # A prompted password that was refused, or could not be sent,
            # fails every retry, so the next connection asks again.
            if self.config is not None and password_refused(exc):
                self.config.forget_prompted_password()

            data = json_output.error(str(exc), exc.code, exc.fields)

            try:
                return self._answer(
                    notification, ident, RpcError(REFUSED, str(exc), data)
                )

            except (TypeError, ValueError):
                # A field no document maps -- a credential above all -- is
                # refused before anything is written. The client branches
                # on the code, so it keeps the code and loses the fields.
                self._diagnose(ident, name)
                data = json_output.error(str(exc), exc.code, {})

                return self._answer(
                    notification, ident, RpcError(REFUSED, str(exc), data)
                )

        except Exception as exc:
            self._diagnose(ident, name)

            return self._answer(notification, ident, unexpected(exc))

        finally:
            self._current = None
            self._cancel_asked = self._committed = False
            self._backup = None

        if not notification:
            try:
                self.channel.respond(ident, result)

            except (TypeError, ValueError) as exc:
                # Nothing was written: the line is built whole before it
                # is sent, and a value no document maps is refused first.
                self._diagnose(ident, name)
                self._answer(False, ident, unexpected(exc))

        return name == "shutdown"

    # ------------------------------------------------------------------------
    def _answer(
        self, notification: bool, ident: object, error: RpcError
    ) -> bool:
        if not notification:
            self.channel.fail(ident, self._say_sent(error))

        return False

    # ------------------------------------------------------------------------
    def _say_sent(self, error: RpcError) -> RpcError:
        """``error`` saying whether the message was sent, where the request
        had begun to send one: a client that took a plain error for *not
        sent* would send the message again. ``sent`` in its data is false,
        true, or null where the message may have gone. A cancelled request
        stopped before the send, and its answer says that already."""
        if self._sending is None or error.code == REQUEST_CANCELLED:
            return error

        data = dict(error.data or {})
        refusal = data.get("error", {})
        message, sent = json_output.send_failure(
            error.message, refusal.get("code"), self._sending
        )

        if refusal:
            data["error"] = {**refusal, "message": message}

        return RpcError(error.code, message, {**data, "sent": sent})

    # ------------------------------------------------------------------------
    def _checkpoint(self, write: bool) -> None:
        """The session's ``checkpoint``: raise :class:`RequestCancelled`
        where the client has cancelled the request in hand and nothing it
        asked to be written has been sent; once ``write`` is True it never
        raises again for this request."""
        if self._committed:
            return

        for cancel, ahead in self.channel.take(is_cancel):
            self._cancel(cancel["params"]["id"], ahead)

        if self._cancel_asked:
            raise RequestCancelled(self._current)

        self._committed = write

    # ------------------------------------------------------------------------
    def _cancel(self, target: str | int, ahead: tuple[object, ...]) -> None:
        """Mark ``target`` cancelled: the request in hand, or one waiting
        its turn among ``ahead``, the messages sent before the cancel. A
        request sent after it may reuse an answered id, so it is never the
        one meant; any other id is not in hand, and is ignored."""
        if self._current is not None and target == self._current:
            self._cancel_asked = True

            return

        waiting = {
            message.get("id")
            for message in ahead
            if isinstance(message, dict)
            and "method" in message
            and is_id(message.get("id"))
        }

        if target in waiting:
            self._cancelled_waiting.add(target)

    # ------------------------------------------------------------------------
    def _cancels_current(self, message: object) -> bool:
        """Whether ``message`` cancels the request in hand."""
        return (
            is_cancel(message)
            and self._current is not None
            and message["params"]["id"] == self._current
        )

    # ------------------------------------------------------------------------
    def _diagnose(self, ident: object, name: str) -> None:
        """Under ``--debug``, the failure's traceback on stderr, naming the
        request by its id and method, never its parameters."""
        if not self.args.debug:
            return

        print(
            f"mailctl api: request {ident!r} ({name}) failed:",
            file=self.stderr,
        )
        traceback.print_exc(file=self.stderr)

    # ------------------------------------------------------------------------
    def _close(self) -> None:
        self._stack.close()
        self._plans.clear()
        self.session = None

    # ------------------------------------------------------------------------
    def _open(self) -> tuple[engine.Session, Config]:
        """The session and its configuration, once ``initialize`` has
        opened them."""
        if self.session is None or self.config is None:
            raise MailctlError(
                "the session is not initialized; call initialize first",
                code="not_initialized",
            )

        return self.session, self.config

    # ------------------------------------------------------------------------
    def _progress(self, half: str, message: str | ServerAlert) -> None:
        """The session's ``progress``: a server's alert always, once per
        session, and protocol chatter only where ``initialize`` asked."""
        if isinstance(message, ServerAlert):
            key = (half, message.kind, message.text)

            if key in self._alerts_sent:
                return

            self._alerts_sent.add(key)
            self.channel.notify(
                "server.alert",
                {
                    "request": self._current,
                    "document": json_output.alert(half, message),
                },
            )

        elif self._log:
            self.channel.notify(
                "log",
                {
                    "request": self._current,
                    "channel": json_output.CHANNELS.get(half, half),
                    "message": message,
                },
            )

    # ------------------------------------------------------------------------
    def _events(self, ident: object) -> Callable[[object], None]:
        """An ``on_event`` sink sending each step as it lands."""

        def sink(record: object) -> None:
            if isinstance(record, ScriptBackedUp):
                self._backup = str(record.path)

            self.channel.notify(
                "event",
                {"request": ident, "document": json_output.event(record)},
            )

        return sink

    # ------------------------------------------------------------------------
    def _prompt(self, text: str) -> Secret:
        """``Config.prompter``: ask the client, and take its answer as the
        ``Secret`` the line was parsed into."""
        # A cancel ends the wait, since the client may not answer once it
        # has cancelled; nothing is sent before the login this asks for.
        try:
            answer = self.channel.request(
                "credentials.prompt",
                {"request": self._current, "prompt": text},
                interrupt=None if self._committed else self._cancels_current,
            )

        except ClientGone as exc:
            raise MailctlError(
                "the client's input ended before it gave a password",
                code="password_declined",
            ) from exc

        except InputFull as exc:
            raise MailctlError(
                f"the client sent {exc.limit} messages not yet served, "
                f"so its answer to the password prompt could not be read",
                code="prompt_input_full",
                fields={"limit": exc.limit},
            ) from exc

        except RpcError as exc:
            # The client's error may stand for a person who closed the
            # prompt or a program with no password to give; neither is
            # told it refused anything.
            raise MailctlError(
                "no password was supplied for this request",
                code="password_declined",
            ) from exc

        secret = answer.get("password") if isinstance(answer, dict) else None

        if not isinstance(secret, Secret):
            raise MailctlError(
                "the client's answer held no password",
                code="password_declined",
            )

        return secret

    # ------------------------------------------------------------------------
    def _keep(self, command: str, record: Any) -> str:
        """Keep a plan under a fresh id, dropping the oldest waiting one
        where ``PLANS_KEPT`` are already waiting."""
        while len(self._plans) >= PLANS_KEPT:
            del self._plans[next(iter(self._plans))]

        plan_id = secrets.token_hex(8)
        self._plans[plan_id] = _Plan(command, record)

        return plan_id

    # ------------------------------------------------------------------------
    def _take_plan(self, plan_id: str, command: str | None) -> _Plan:
        """Remove a waiting plan from the table and return it.

        Refused, coded ``plan_unknown``, where no plan has the id -- it was
        never made, or was executed, failed, discarded, or dropped as the
        oldest already -- or where ``command`` is given and the plan is
        another command's.
        """
        entry = self._plans.get(plan_id)

        if entry is None or (command is not None and entry.command != command):
            raise MailctlError(
                "no plan with that id is waiting: a plan is used once, "
                "whether it was carried out, failed, or was discarded, "
                f"and only the newest {PLANS_KEPT} wait",
                code="plan_unknown",
                fields={"plan_id": plan_id},
            )

        del self._plans[plan_id]

        return entry


# ############################################################################
# Methods
# ############################################################################


# ----------------------------------------------------------------------------
def initialize(server: Server, params: Params, _ident: object) -> dict:
    """Resolve the configuration and open the session; connect nothing.

    ``log`` asks for the protocol chatter as ``log`` notifications.
    ``old_name`` is what the rename from ``mxfilter`` left behind, by name
    and place, as the CLI warns of it before every command. ``account``
    names the login, the host it is made on, and the addresses it is set to
    send from; no credential is in it.
    """
    log = params.take("log", bool, False)
    params.done()

    if server.session is not None:
        raise MailctlError(
            "the session is already initialized",
            code="already_initialized",
        )

    if server.rejected is not None:
        raise server.rejected

    config = load_config(server.args)
    config.prompter = server._prompt
    offer = engine.capabilities_for(config)

    session = server._stack.enter_context(
        engine.connect(
            config, progress=server._progress, checkpoint=server._checkpoint
        )
    )
    server.config, server.session, server._log = config, session, log

    account: tuple[utilities.identities.SendAs, ...] = ()
    refused = None

    # A bad ``send_as`` stops sending, never the client's start.
    try:
        account = utilities.identities.send_as_addresses(session, config)

    except MailctlError as exc:
        refused = exc

    return {
        "protocol": PROTOCOL_VERSION,
        "json_version": json_output.JSON_VERSION,
        "mailctl": __version__,
        "provider": session.name,
        "capabilities": json_output.capabilities(offer),
        "old_name": json_output.old_name(
            utilities.migration.check_legacy_settings(config),
            utilities.migration.check_config_dir(),
        ),
        "account": {
            "user": config.user,
            "host": config.host,
            "sending": json_output.sending(account, refused),
        },
    }


# ----------------------------------------------------------------------------
def version(server: Server, params: Params, _ident: object) -> dict:
    """``version``: which mailctl this is and what it is built on, as
    ``--json`` prints it. Answered before ``initialize`` too, since it
    reads no settings: a client whose settings are refused can still say
    what it is running."""
    params.done()

    return json_output.about(utilities.about.describe())


# ----------------------------------------------------------------------------
def shutdown(server: Server, params: Params, _ident: object) -> None:
    """Close the session; the process ends once this is answered."""
    params.done()
    server._close()


# ----------------------------------------------------------------------------
def filter_list(server: Server, params: Params, _ident: object) -> dict:
    """``filter list``: the filters in a filter set, the active one unless
    ``filterset`` names another, and which cannot fire."""
    session, _config = server._open()
    filterset = params.take("filterset", str, None)
    params.done()

    report = utilities.rules.read_rules(session, filterset)

    return json_output.rules_report(
        report,
        utilities.rules.describe_rules(session, report.rules),
        utilities.rules.filter_documents(session, report),
        utilities.rules.filter_sources(session, report),
    )


# ----------------------------------------------------------------------------
def mail_search(server: Server, params: Params, _ident: object) -> dict:
    """``mail search``: the newest messages in ``folder`` that ``filter``
    (a filter document) or ``raw`` (the host's own query) selects, at most
    ``limit`` of them (null for all), or in the order ``sort`` names.

    ``like`` (``uid``, ``uidvalidity`` where the UID was listed under
    one, and ``derive``, the headers to derive from as ``--derive`` takes
    them) adds criteria derived from that message in ``folder``, merged
    with ``filter`` as ``mail search --like`` merges them. With
    ``build_filter`` true the result is the filter document the criteria
    make, as ``filter.add.plan`` takes it, and nothing is listed or saved.

    ``previews`` false reads no listed message's text, so every
    ``preview`` is empty: for counting or naming every match.
    """
    session, config = server._open()
    folder = params.take("folder", str, config.source_folder)
    document = params.take("filter", dict, None)
    raw = params.take("raw", str, None)
    limit = params.take("limit", int, DEFAULT_LIST_LIMIT, null=None)
    sort = params.take("sort", dict, None)
    like = params.take("like", dict, None)
    build_filter = params.take("build_filter", bool, False)
    previews = params.take("previews", bool, True)
    params.done()

    if raw is not None and (build_filter or like is not None):
        raise RpcError(
            INVALID_PARAMS,
            "'raw' is a query, not criteria; it cannot be combined with "
            "'like' or 'build_filter'",
        )

    if sort is not None and build_filter:
        raise RpcError(
            INVALID_PARAMS,
            "'sort' orders a listing; 'build_filter' returns a filter, "
            "which has no order",
        )

    order = None

    if sort is not None:
        given = Params(sort)
        order = SortOrder(
            given.take("key", str), given.take("reverse", bool, False)
        )
        given.done()

    criteria = None if document is None else filter_criteria(document)

    if like is not None:
        named = like_message(like, folder)
        derived = utilities.mail.criteria_like(
            session,
            named.folder,
            named.uid,
            criteria,
            named.derive,
            named.uidvalidity,
        )
        derived.criteria.require_terms()
        folder, criteria = derived.message.folder, derived.criteria

    if build_filter:
        # dump_filter refuses an empty set, coded, as the CLI's does.
        return json.loads(dump_filter(criteria or Criteria()))

    listing = utilities.messages.list_messages(
        session,
        folder,
        criteria=criteria,
        raw=raw,
        limit=limit,
        order=order,
        previews=previews,
    )

    return json_output.message_listing(listing)


# ----------------------------------------------------------------------------
def mail_view(server: Server, params: Params, _ident: object) -> dict:
    """``mail view``: one message's headers, text, and attachments, read
    without marking it read; refused where ``uidvalidity`` is given and
    the folder's is now another.

    With ``raw`` true, the message's source as text instead, as ``mail
    view --raw`` shows it, its first ``max_bytes`` at most."""
    session, config = server._open()
    uid = params.take("uid", int)
    folder = params.take("folder", str, config.source_folder)
    uidvalidity = params.take("uidvalidity", int, None)
    raw = params.take("raw", bool, False)
    max_bytes = params.take("max_bytes", int, None)
    params.done()

    if max_bytes is not None and not raw:
        raise RpcError(INVALID_PARAMS, "'max_bytes' cuts 'raw'; give 'raw'")

    if max_bytes is not None and max_bytes < 1:
        raise RpcError(INVALID_PARAMS, "'max_bytes' must be at least 1")

    content = utilities.messages.read_message(
        session, folder, uid, uidvalidity
    )

    if raw:
        return json_output.message_source(
            utilities.messages.raw_source(
                content, max_bytes or utilities.messages.RAW_LIMIT
            )
        )

    return json_output.message(
        content, utilities.identities.sent_to(session, config, content)
    )


# ----------------------------------------------------------------------------
def mail_reply_start(server: Server, params: Params, _ident: object) -> dict:
    """How a reply to message ``uid`` in ``folder`` begins, before the user
    has written anything: whom it could be from and would go to, its subject,
    and the quoted original. A read: no plan is kept, and the message is not
    marked read. ``uidvalidity`` as for ``mail.view``."""
    session, config = server._open()
    uid = params.take("uid", int)
    folder = params.take("folder", str, config.source_folder)
    uidvalidity = params.take("uidvalidity", int, None)
    params.done()

    return json_output.reply_start(
        utilities.reply.start_reply(
            session, config, folder, uid, uidvalidity=uidvalidity
        )
    )


# ----------------------------------------------------------------------------
def mail_reply_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``mail reply``: a reply saying ``text`` to message ``uid`` in
    ``folder``, read without marking it read, and nothing sent.

    ``text`` is the text itself and never a path, so nothing on this host
    is read for it. ``from`` is the address to reply from; ``as_recipient``
    true takes the one the message was sent to. ``to_all`` adds its other
    recipients. ``to`` and ``cc``, lists as for ``mail.send.plan``, take the
    place of whom the original would fill in; ``bcc`` and ``headers`` are as
    for ``mail.send.plan``; and ``quote`` false makes ``text`` the whole
    body. ``uidvalidity`` as for ``mail.move.plan``."""
    session, config = server._open()
    uid = params.take("uid", int)
    text = params.take("text", str)
    folder = params.take("folder", str, config.source_folder)
    uidvalidity = params.take("uidvalidity", int, None)
    sender = params.take("from", str, None)
    as_recipient = params.take("as_recipient", bool, False)
    to_all = params.take("to_all", bool, False)
    to = params.take("to", list, None)
    cc = params.take("cc", list, None)
    bcc = params.take("bcc", list, [])
    headers = params.take("headers", list, [])
    quote = params.take("quote", bool, True)
    params.done()

    if sender is not None and as_recipient:
        raise RpcError(
            INVALID_PARAMS, "give either 'from' or 'as_recipient', not both"
        )

    if cc is not None and to_all:
        raise RpcError(
            INVALID_PARAMS, "give either 'cc' or 'to_all', not both"
        )

    plan = utilities.reply.plan_reply(
        session,
        config,
        folder,
        uid,
        text,
        uidvalidity=uidvalidity,
        sender=sender,
        as_recipient=as_recipient,
        to_all=to_all,
        to=to,
        cc=cc,
        bcc=bcc,
        headers=headers,
        quote=quote,
    )

    return {
        "plan_id": server._keep("mail reply", plan),
        "document": json_output.reply_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_reply_execute(server: Server, params: Params, ident: object) -> dict:
    """Carry out a ``mail.reply.plan``: send the reply once, then keep its
    copy and mark the original as answered. A result means it was sent; a
    copy or a mark that failed is in it, never an error."""
    record, (result, _) = _send_planned(
        server, params, ident, "mail reply", json_output.SENT_REST_UNKNOWN
    )

    return json_output.reply_result(record, result)


# ----------------------------------------------------------------------------
def mail_send_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``mail send``: a new message saying ``text``, with ``subject``,
    and nothing sent.

    ``to``, ``cc`` and ``bcc`` are lists whose every item is one address or
    several separated by commas. ``headers`` is a list of headers to add,
    each ``NAME=VALUE``. ``text`` and ``from`` are as for
    ``mail.reply.plan``."""
    session, config = server._open()
    to = params.take("to", list)
    subject = params.take("subject", str)
    text = params.take("text", str)
    cc = params.take("cc", list, [])
    bcc = params.take("bcc", list, [])
    headers = params.take("headers", list, [])
    sender = params.take("from", str, None)
    params.done()

    plan = utilities.new_message.plan_new_message(
        session,
        config,
        text,
        to=to,
        cc=cc,
        bcc=bcc,
        headers=headers,
        subject=subject,
        sender=sender,
    )

    return {
        "plan_id": server._keep("mail send", plan),
        "document": json_output.new_message_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_send_execute(server: Server, params: Params, ident: object) -> dict:
    """Carry out a ``mail.send.plan``: send the message once, then keep its
    copy. A result means it was sent; a copy that failed is in it, never an
    error."""
    record, (result, _) = _send_planned(
        server, params, ident, "mail send", json_output.SENT_COPY_UNKNOWN
    )

    return json_output.message_result(record, result)


# ----------------------------------------------------------------------------
def mail_draft_show(server: Server, params: Params, _ident: object) -> dict:
    """``mail draft show``: draft ``uid`` read back into the fields it was
    written in, without marking it read. ``uidvalidity`` as for
    ``mail.view``."""
    session, config = server._open()
    uid = params.take("uid", int)
    uidvalidity = params.take("uidvalidity", int, None)
    params.done()

    return json_output.draft(
        utilities.drafts.read_draft(session, config, uid, uidvalidity)
    )


# ----------------------------------------------------------------------------
def mail_draft_save_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``mail draft save``: a draft put in the folder for drafts.

    Each field is as for ``mail.send.plan``, and may be left out.
    ``replaces`` is the UID of an earlier copy to save over, which gives each
    field left out, and ``answers`` the UID in ``folder`` of the message this
    is a reply to. ``uidvalidity`` is for whichever is given."""
    session, config = server._open()
    text = params.take("text", str, None)
    to = params.take("to", list, None)
    cc = params.take("cc", list, None)
    bcc = params.take("bcc", list, None)
    subject = params.take("subject", str, None)
    headers = params.take("headers", list, None)
    sender = params.take("from", str, None)
    replaces = params.take("replaces", int, None)
    answers = params.take("answers", int, None)
    folder = params.take("folder", str, None)
    uidvalidity = params.take("uidvalidity", int, None)
    params.done()

    if replaces is not None and answers is not None:
        raise RpcError(
            INVALID_PARAMS, "give either 'replaces' or 'answers', not both"
        )

    if folder is not None and answers is None:
        raise RpcError(INVALID_PARAMS, "give 'folder' only with 'answers'")

    if uidvalidity is not None and replaces is None and answers is None:
        raise RpcError(
            INVALID_PARAMS,
            "give 'uidvalidity' only with 'replaces' or 'answers'",
        )

    plan = utilities.drafts.plan_save(
        session,
        config,
        text=text,
        to=to,
        cc=cc,
        bcc=bcc,
        subject=subject,
        headers=headers,
        sender=sender,
        replaces=replaces,
        answers=answers,
        folder=folder or config.source_folder,
        uidvalidity=uidvalidity,
    )

    return {
        "plan_id": server._keep("mail draft save", plan),
        "document": json_output.draft_save_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_draft_save_execute(
    server: Server, params: Params, _ident: object
) -> dict:
    """Carry out a ``mail.draft.save.plan``. A result means the draft was
    saved; an earlier copy that could not be removed is in it, never an
    error."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    record = server._take_plan(plan_id, "mail draft save").record

    return json_output.draft_save_result(
        utilities.drafts.execute_save(session, record)
    )


# ----------------------------------------------------------------------------
def mail_draft_send_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``mail draft send``: draft ``uid`` sent as it is stored, and
    nothing sent yet. To send one that was edited, save it first."""
    session, config = server._open()
    uid = params.take("uid", int)
    uidvalidity = params.take("uidvalidity", int, None)
    params.done()

    plan = utilities.drafts.plan_draft_send(session, config, uid, uidvalidity)

    return {
        "plan_id": server._keep("mail draft send", plan),
        "document": json_output.draft_send_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_draft_send_execute(
    server: Server, params: Params, ident: object
) -> dict:
    """Carry out a ``mail.draft.send.plan``: send the message once, keep its
    copy, mark the message it answers, and remove the draft if the copy was
    kept. A result means it was sent; whatever failed after that is in it,
    never an error."""
    record, (result, removal) = _send_planned(
        server,
        params,
        ident,
        "mail draft send",
        json_output.SENT_DRAFT_UNKNOWN,
        utilities.drafts.execute_draft_send,
    )

    return json_output.draft_send_result(record, result, removal)


# ----------------------------------------------------------------------------
def mail_draft_discard_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``mail draft discard``: draft ``uid`` deleted for good."""
    session, config = server._open()
    uid = params.take("uid", int)
    uidvalidity = params.take("uidvalidity", int, None)
    params.done()

    plan = utilities.drafts.plan_discard(session, config, uid, uidvalidity)

    return {
        "plan_id": server._keep("mail draft discard", plan),
        "document": json_output.draft_discard_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_draft_discard_execute(
    server: Server, params: Params, _ident: object
) -> dict:
    """Carry out a ``mail.draft.discard.plan``."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    record = server._take_plan(plan_id, "mail draft discard").record

    utilities.drafts.execute_discard(session, record)

    return json_output.draft_discard_result(record)


# ----------------------------------------------------------------------------
def _execute_send(
    session: engine.Session,
    record: Any,
    on_sending: Callable[[], None],
    on_accepted: Callable[[], None],
) -> tuple[utilities.send.SendResult, None]:
    """``execute_send`` in the shape of ``execute_draft_send``."""
    on_sending()

    return utilities.send.execute_send(session, record.send, on_accepted), None


# ----------------------------------------------------------------------------
def _send_planned(
    server: Server,
    params: Params,
    ident: object,
    command: str,
    taken: str,
    execute: Callable[..., tuple[utilities.send.SendResult, Any]] = (
        _execute_send
    ),
) -> tuple[
    Any,
    tuple[utilities.send.SendResult, utilities.drafts.RemovalResult | None],
]:
    """Send the message ``command`` planned, once: its plan, what became of
    it, and of the draft it was stored as, if any. ``taken`` is what an error
    says from when the server has the message until the rest is done."""
    session, config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    record = server._take_plan(plan_id, command).record

    def accepted() -> None:
        server._sending = taken

        # A client that has gone must not cost the user the copy.
        with suppress(OSError):
            server._events(ident)(
                utilities.events.MessageSent(record.send.recipients)
            )

    def begun() -> None:
        server._sending = json_output.MAYBE_SENT

    server._sending = json_output.NOTHING_SENT
    result, removal = execute(session, record, begun, accepted)
    server._sending = json_output.SENT

    # A login refused after the send raises nothing, so ``handle`` never
    # sees it; its password would fail every later request.
    errors = [result.copy.error, result.answered.error]

    if removal is not None:
        errors.append(removal.error)

    for error in errors:
        met = None if error is None else error.__cause__

        if isinstance(met, MailctlError) and password_refused(met):
            config.forget_prompted_password()

    return record, (result, removal)


# ----------------------------------------------------------------------------
def filter_add_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``filter add``: the rule ``filter`` (a filter document) and
    ``actions`` make, merged into the filter set and not uploaded.

    Returns ``plan_id``, for ``filter.add.execute`` or ``plan.discard``,
    and ``document``, the plan as ``filter add --dry-run --json`` prints
    it.
    """
    session, config = server._open()
    criteria = filter_criteria(params.take("filter", dict))
    spec, refused = action_spec(params.take("actions", dict))

    request = RuleRequest(
        criteria=criteria,
        actions=spec,
        name=params.take("name", str, None),
        script=params.take("filterset", str, None),
        replace=params.take("replace", bool, False),
        placement=placement(params.take("placement", dict, None)),
        activate=params.take("activate", bool, False),
    )
    create = params.take("create_folder", bool, False)
    subscribe = params.take("subscribe", bool, True)
    params.done()

    utilities.rules.reject_actions(config, refused)
    utilities.rules.check_rule(config, request)

    folder = utilities.folders.plan_folder(
        session, config, spec.fileinto, create=create, subscribe=subscribe
    )
    utilities.folders.check_folder(session, folder)
    plan = utilities.rules.plan_rule(session, config, request, folder)
    missing = utilities.rules.missing_extensions(session, spec, plan.folder)

    return {
        "plan_id": server._keep("filter add", plan),
        "document": json_output.add_plan(
            plan, spec, missing, config.folder_alias_notice
        ),
    }


# ----------------------------------------------------------------------------
def filter_add_execute(server: Server, params: Params, ident: object) -> dict:
    """Carry out a ``filter.add.plan``: the backup, the upload, and any
    folder it creates, each sent as an ``event`` as it lands.

    A plan that changes nothing is carried out all the same, as ``filter
    add`` does on the CLI: a filter replaced by itself is still uploaded,
    with its backup."""
    session, config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "filter add")

    backup = utilities.rules.execute_script_change(
        session, config, entry.record, server._events(ident)
    )

    return json_output.script_change_result(
        "filter add", entry.record.name, entry.record, backup
    )


# ----------------------------------------------------------------------------
def filter_apply_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``filter apply``: the messages in ``folder`` that ``filter`` (a
    filter document) selects, and what ``actions`` would do to them; or,
    for ``name``, what the saved filter of that name selects and does, as
    it stands. No filter is saved, and nothing is moved, flagged, or
    created.

    ``max_messages`` is the ceiling: a plan over it is returned, with
    ``over_limit`` true, and its execute is refused whole. Returns
    ``plan_id`` and ``document``, the plan as ``filter apply --dry-run
    --json`` prints it.
    """
    session, config = server._open()
    name = params.take("name", str, None)
    document = params.take("filter", dict, None)
    given = params.take("actions", dict, None)
    folder_name = params.take("folder", str, None)
    folders = params.take("folders", list, None)
    all_folders = params.take("all_folders", bool, False)
    max_messages = params.take("max_messages", int, DEFAULT_MAX_MESSAGES)
    create = params.take("create_folder", bool, False)
    subscribe = params.take("subscribe", bool, True)
    params.done()

    if name is not None and (document is not None or given is not None):
        raise RpcError(
            INVALID_PARAMS, "give 'name', or 'filter' and 'actions', not both"
        )

    if max_messages < 0:
        raise RpcError(INVALID_PARAMS, "'max_messages' cannot be negative")

    if folders == []:
        raise RpcError(INVALID_PARAMS, "'folders' cannot be empty")

    if sum((folder_name is not None, folders is not None, all_folders)) > 1:
        raise RpcError(
            INVALID_PARAMS,
            "give one of 'folder', 'folders', and 'all_folders'",
        )

    if name is not None:
        criteria, spec = utilities.mail.saved_filter(session, name)
        refused = []

    elif document is None or given is None:
        missing = "filter" if document is None else "actions"

        raise RpcError(INVALID_PARAMS, f"{missing!r} is required")

    else:
        criteria = filter_criteria(document)
        spec, refused = action_spec(given, stop=False)

    utilities.rules.reject_actions(config, refused)

    folder = utilities.folders.plan_folder(
        session,
        config,
        spec.fileinto,
        create=create,
        subscribe=subscribe,
        delivery_route=False,
    )
    utilities.mail.require_mail_action(folder, spec)
    utilities.mail.require_target_folder(folder)

    if folders is not None or all_folders:
        mail = _plan_mail_folders(
            session, config, criteria, spec, folder.folder, folders
        )

        return {
            "plan_id": server._keep(
                "filter apply", _MailPass(mail, folder, max_messages)
            ),
            "document": json_output.apply_folders_plan(
                criteria,
                spec,
                folder,
                max_messages,
                mail,
                config.folder_alias_notice,
            ),
        }

    source = utilities.mail.source_folder(
        session, folder_name or config.source_folder
    )
    mail = (
        None
        if utilities.mail.mail_pass_is_noop(spec, source, folder.folder)
        else utilities.mail.plan_mail(
            session, criteria, spec, source, folder.folder
        )
    )

    return {
        "plan_id": server._keep(
            "filter apply", _MailPass(mail, folder, max_messages)
        ),
        "document": json_output.apply_plan(
            criteria,
            spec,
            folder,
            max_messages,
            mail,
            config.folder_alias_notice,
        ),
    }


# ----------------------------------------------------------------------------
def _plan_mail_folders(
    session: engine.Session,
    config: Config,
    criteria: Criteria,
    spec: ActionSpec,
    destination: str,
    folders: list[str] | None,
) -> MailPassPlan:
    """``filter.apply.plan``'s mail plan over ``folders``, or over every
    folder where None."""
    if folders is None:
        sources, left_out = utilities.mail.every_folder(
            session, config, destination
        )

    else:
        sources = utilities.mail.source_folders(session, folders)
        left_out = []

    if utilities.mail.mail_pass_does_nothing(spec, destination):
        sources = []

    return utilities.mail.plan_mail_folders(
        session, criteria, spec, sources, destination, left_out
    )


# ----------------------------------------------------------------------------
def filter_apply_execute(
    server: Server, params: Params, ident: object
) -> dict:
    """Carry out a ``filter.apply.plan``: any folder it creates, sent as an
    ``event``, then the messages it moves, flags, copies, or deletes.
    Refused, touching nothing, over the plan's ceiling or once the
    folder's UIDs have been renumbered since the plan. A folder renumbered
    while a pass of several writes is under way stops it there."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "filter apply")

    record = entry.record
    utilities.events.require_changes(record.changes, "filter apply")

    # changes is only true where a mail plan was made.
    assert record.mail is not None

    if isinstance(record.mail, MailPassPlan):
        done = utilities.mail.execute_mail_folders(
            session,
            record.mail,
            record.max_messages,
            record.folder,
            server._events(ident),
        )

        return json_output.mail_folders_result(done, record.mail)

    result = utilities.mail.execute_mail(
        session,
        record.mail,
        record.max_messages,
        record.folder,
        server._events(ident),
    )

    return json_output.mail_result(result, record.mail)


# ----------------------------------------------------------------------------
def filter_remove_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``filter remove``: the filter ``name`` taken out of the filter
    set, the active one unless ``filterset`` names another; ``activate``
    makes that one active too."""
    session, _config = server._open()
    name = params.take("name", str)
    filterset = params.take("filterset", str, None)
    activate = params.take("activate", bool, False)
    params.done()

    plan = utilities.rules.plan_removal(session, name, filterset, activate)

    return {
        "plan_id": server._keep("filter remove", plan),
        "document": json_output.removal_plan(plan),
    }


# ----------------------------------------------------------------------------
def filter_move_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``filter move``: the filter ``name`` put where ``placement``
    says (as ``filter.add.plan`` takes it), otherwise unchanged."""
    session, config = server._open()
    name = params.take("name", str)
    where = placement(params.take("placement", dict))
    filterset = params.take("filterset", str, None)
    activate = params.take("activate", bool, False)
    params.done()

    # A placement is required, so there is one.
    assert where is not None

    utilities.rules.check_move(config)
    plan = utilities.rules.plan_move(session, name, where, filterset, activate)

    return {
        "plan_id": server._keep("filter move", plan),
        "document": json_output.move_plan(plan),
    }


# ----------------------------------------------------------------------------
def filter_rename_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``filter rename``: the filter ``name`` called ``new_name``, its
    every other byte kept."""
    session, config = server._open()
    name = params.take("name", str)
    new_name = params.take("new_name", str)
    filterset = params.take("filterset", str, None)
    activate = params.take("activate", bool, False)
    params.done()

    utilities.rules.check_rename(config, new_name)
    plan = utilities.rules.plan_rename(
        session, name, new_name, filterset, activate
    )

    return {
        "plan_id": server._keep("filter rename", plan),
        "document": json_output.rename_plan(plan),
    }


# ----------------------------------------------------------------------------
def filter_extend_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``filter extend``: the matches ``like`` (as ``mail.search``
    takes it), ``terms``, and ``body`` (as a filter document holds them)
    make, added to the saved filter ``name``."""
    session, config = server._open()
    name = params.take("name", str)
    like = params.take("like", dict, None)
    folder = params.take("folder", str, None)
    given = {
        key: value
        for key, items in (("terms", dict), ("body", str))
        if (value := params.take(key, list, None, items=items)) is not None
    }
    filterset = params.take("filterset", str, None)
    activate = params.take("activate", bool, False)
    params.done()

    if folder is not None and like is None:
        raise RpcError(
            INVALID_PARAMS, "'folder' is the 'like' message's; give 'like'"
        )

    request = ExtendRequest(
        name=name,
        matches=filter_criteria({"version": FILTER_VERSION, "criteria": given})
        if given
        else Criteria(),
        like=None
        if like is None
        else like_message(like, folder or config.source_folder),
        script=filterset,
        activate=activate,
    )
    utilities.extend.check_extend(config, request)
    plan = utilities.extend.plan_extend(session, config, request)

    return {
        "plan_id": server._keep("filter extend", plan),
        "document": json_output.extend_plan(plan),
    }


# ----------------------------------------------------------------------------
def switch_plan(enable: bool) -> Callable[[Server, Params, object], dict]:
    """Plan ``filter enable`` or ``filter disable``: the filter ``name``
    switched on or off, kept in the filter set."""
    command = "filter enable" if enable else "filter disable"

    def method(server: Server, params: Params, _ident: object) -> dict:
        session, config = server._open()
        name = params.take("name", str)
        filterset = params.take("filterset", str, None)
        activate = params.take("activate", bool, False)
        params.done()

        utilities.rules.check_switch(config)
        plan = utilities.rules.plan_switch(
            session, name, enable, filterset, activate
        )

        return {
            "plan_id": server._keep(command, plan),
            "document": json_output.switch_plan(plan),
        }

    method.__doc__ = switch_plan.__doc__

    return method


# ----------------------------------------------------------------------------
def filter_optimize_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``filter optimize``: a better arrangement of the filter set's
    filters, proposing every kind of change but those ``skip`` names
    (redundant, reorder, merge)."""
    session, config = server._open()
    filterset = params.take("filterset", str, None)
    activate = params.take("activate", bool, False)
    skip = params.take("skip", list, [])
    params.done()

    utilities.optimize.check_kinds(skip)
    utilities.optimize.check_optimize(config)
    kinds = [kind for kind in OPTIMIZE_KINDS if kind not in skip]
    plan = utilities.optimize.plan_optimize(
        session, filterset, kinds, activate
    )

    return {
        "plan_id": server._keep("filter optimize", plan),
        "document": json_output.optimize_plan(plan),
    }


# ----------------------------------------------------------------------------
def script_execute(
    command: str,
    name: Callable[[Any], str | None],
    execute: Callable[..., Path | None] = (
        utilities.rules.execute_script_change
    ),
) -> Callable[[Server, Params, object], dict]:
    """Carry out a plan of ``command``, one that uploads the filter set:
    the backup, then the upload, each sent as an ``event`` as it lands.
    ``name`` is the filter's name once it is done, from the plan, and
    ``execute`` the utility that carries the plan out.

    Refused, sending nothing, where the plan changes nothing, or the
    filter set changed since the plan was made."""

    def method(server: Server, params: Params, ident: object) -> dict:
        session, config = server._open()
        plan_id = params.take("plan_id", str)
        params.done()
        entry = server._take_plan(plan_id, command)

        record = entry.record
        utilities.events.require_changes(record.changes, command)
        backup = execute(session, config, record, server._events(ident))

        # A plan that changes something is uploaded, and every upload is
        # backed up first.
        assert backup is not None

        return json_output.script_change_result(
            command, name(record), record, backup
        )

    method.__doc__ = script_execute.__doc__

    return method


# ----------------------------------------------------------------------------
def filterset_list(server: Server, params: Params, _ident: object) -> dict:
    """``filterset list``: every stored filter set, the active one
    first."""
    session, _config = server._open()
    params.done()

    return json_output.scripts(*utilities.scripts.list_scripts(session))


# ----------------------------------------------------------------------------
def filterset_show(server: Server, params: Params, _ident: object) -> dict:
    """``filterset show``: the filter set ``name``, the active one unless
    named, exactly as the server holds it, and its filters' names."""
    session, _config = server._open()
    name = params.take("name", str, None)
    params.done()

    script = utilities.scripts.read_script(session, name)

    try:
        filters = script.rule_names()

    except MailctlError:
        # The text is what was asked for, and a filter set too broken to
        # parse is the one most worth reading; null says so.
        filters = None

    return json_output.filterset_source(script.name, script.source, filters)


# ----------------------------------------------------------------------------
def filterset_backup(server: Server, params: Params, _ident: object) -> dict:
    """``filterset backup``: the active filter set written, byte for byte,
    to ``output`` or the backup directory, mode 0600. With ``dry_run``
    true the file is named and not written.

    One method rather than a plan and an execute: nothing on the server
    changes and the CLI asks nothing, so there is no decision between the
    two, and a plan would write bytes read some time before."""
    session, config = server._open()
    output = params.take("output", str, None)
    dry_run = params.take("dry_run", bool, False)
    params.done()

    plan = utilities.backup.plan_backup(session, config, output)
    path = plan.target if dry_run else utilities.backup.execute_backup(plan)

    return json_output.backup_result(
        plan,
        path,
        utilities.backup.count_rules(session, plan.source),
        not dry_run,
    )


# ----------------------------------------------------------------------------
def filterset_backups(server: Server, params: Params, _ident: object) -> dict:
    """``filterset backups``: every backup in the backup directory on the
    API's host, newest first; each path is one ``filterset.restore.plan``
    takes as ``file``. Connects nothing."""
    _session, config = server._open()
    params.done()

    return json_output.backups(utilities.backup.list_backups(config))


# ----------------------------------------------------------------------------
def filterset_restore_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``filterset restore``: the backup ``file`` on the API's host
    put whole over the filter set, the active one unless ``filterset``
    names another. An empty file is refused unless ``allow_empty``.

    The file is read here, so the execute uploads what this plan showed,
    whatever happens to the file in between."""
    session, config = server._open()
    path = params.take("file", str)
    filterset = params.take("filterset", str, None)
    activate = params.take("activate", bool, False)
    allow_empty = params.take("allow_empty", bool, False)
    params.done()

    # The client has no shell here, so nothing in the path is expanded.
    backup = utilities.backup.read_backup_file(
        path, config, allow_empty, expand=False
    )
    plan = utilities.backup.plan_restore(session, backup, filterset, activate)
    count = utilities.backup.count_rules

    return {
        "plan_id": server._keep("filterset restore", plan),
        "document": json_output.restore_plan(
            plan, count(session, plan.before), count(session, plan.after)
        ),
    }


# ----------------------------------------------------------------------------
def filterset_activate_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``filterset activate``: the stored filter set ``name`` made
    the one that runs, in place of the one active now."""
    session, _config = server._open()
    name = params.take("name", str)
    params.done()

    plan = utilities.scripts.plan_activate(session, name)

    return {
        "plan_id": server._keep("filterset activate", plan),
        "document": json_output.activation_plan(plan),
    }


# ----------------------------------------------------------------------------
def filterset_deactivate_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``filterset deactivate``: no filter set left active, so no
    filter runs on new mail."""
    session, _config = server._open()
    params.done()

    plan = utilities.scripts.plan_deactivate(session)

    return {
        "plan_id": server._keep("filterset deactivate", plan),
        "document": json_output.activation_plan(plan),
    }


# ----------------------------------------------------------------------------
def switch_execute(command: str) -> Callable[[Server, Params, object], dict]:
    """Carry out a ``filterset.activate.plan`` or
    ``filterset.deactivate.plan``: the filter set active now backed up,
    then the switch, each sent as an ``event``. Refused, changing nothing,
    where the plan changes nothing or another filter set was made active
    since it was made."""

    def method(server: Server, params: Params, ident: object) -> dict:
        session, config = server._open()
        plan_id = params.take("plan_id", str)
        params.done()
        entry = server._take_plan(plan_id, command)

        record = entry.record
        utilities.events.require_changes(record.changes, command)
        backup = utilities.scripts.execute_activation(
            session, config, record, server._events(ident)
        )

        return json_output.activation_result(record, backup)

    method.__doc__ = switch_execute.__doc__

    return method


# ----------------------------------------------------------------------------
def folder_list(server: Server, params: Params, _ident: object) -> dict:
    """``folder list``: every folder and whether it is subscribed; with
    ``counts`` true, each folder's messages, unread, and size too."""
    session, config = server._open()
    counts = params.take("counts", bool, False)
    params.done()

    if counts:
        counted = utilities.folders.list_folder_counts(session)
        listing, statuses = counted.listing, counted.statuses

    else:
        listing, statuses = utilities.folders.list_folders(session), None

    return json_output.folder_listing(
        listing,
        utilities.mail.folder_roles(session, config, listing),
        statuses,
    )


# ----------------------------------------------------------------------------
def folder_create_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``folder create``: the folder ``folder``, subscribed unless
    ``subscribe`` is false. One already there is planned as no change."""
    session, config = server._open()
    folder = params.take("folder", str)
    subscribe = params.take("subscribe", bool, True)
    params.done()

    plan = utilities.folders.plan_folder_creation(session, folder, subscribe)

    return {
        "plan_id": server._keep("folder create", plan),
        "document": json_output.folder_creation_plan(
            plan, config.folder_alias_notice
        ),
    }


# ----------------------------------------------------------------------------
def folder_create_execute(
    server: Server, params: Params, _ident: object
) -> dict:
    """Carry out a ``folder.create.plan``: the folder created, then
    subscribed where the plan says. A subscription that fails is in the
    result; the folder exists either way."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "folder create")

    record = entry.record
    utilities.events.require_changes(record.changes, "folder create")
    created = utilities.folders.execute_folder_creation(session, record)

    # changes is only true where the folder is not there yet.
    assert created is not None

    return json_output.folder_creation_result(created)


# ----------------------------------------------------------------------------
def subscription_plan(
    subscribe: bool,
) -> Callable[[Server, Params, object], dict]:
    """Plan ``folder subscribe`` or ``folder unsubscribe``: the folder
    ``folder`` shown in webmail, or hidden from it."""
    command = "folder subscribe" if subscribe else "folder unsubscribe"

    def method(server: Server, params: Params, _ident: object) -> dict:
        session, _config = server._open()
        folder = params.take("folder", str)
        params.done()

        plan = utilities.folders.plan_subscription(session, folder, subscribe)

        return {
            "plan_id": server._keep(command, plan),
            "document": json_output.subscription_plan(command, plan),
        }

    method.__doc__ = subscription_plan.__doc__

    return method


# ----------------------------------------------------------------------------
def subscription_execute(
    subscribe: bool,
) -> Callable[[Server, Params, object], dict]:
    """Carry out a ``folder.subscribe.plan`` or ``folder.unsubscribe.plan``;
    the server's subscription list is read again to confirm it."""
    command = "folder subscribe" if subscribe else "folder unsubscribe"

    def method(server: Server, params: Params, _ident: object) -> dict:
        session, _config = server._open()
        plan_id = params.take("plan_id", str)
        params.done()
        entry = server._take_plan(plan_id, command)

        record = entry.record
        utilities.events.require_changes(record.changes, command)
        utilities.folders.execute_subscription(session, record)

        return json_output.subscription_result(command, record)

    method.__doc__ = subscription_execute.__doc__

    return method


# ----------------------------------------------------------------------------
def folder_rename_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``folder rename``: the folder ``old``, and every folder under
    it, called ``new``; their subscriptions carried; and every filter in
    the active filter set that files into one of them repointed."""
    session, config = server._open()
    old = params.take("old", str)
    new = params.take("new", str)
    params.done()

    plan = utilities.folder_rename.plan_folder_rename(session, old, new)

    return {
        "plan_id": server._keep("folder rename", plan),
        "document": json_output.folder_rename_plan(
            plan, config.folder_alias_notice
        ),
    }


# ----------------------------------------------------------------------------
def folder_rename_execute(
    server: Server, params: Params, ident: object
) -> dict:
    """Carry out a ``folder.rename.plan``: where a filter is repointed,
    the filter set backed up and checked first, then the folders renamed
    and their subscriptions carried, then the filter set stored; each
    step sent as an ``event``. The account is then read back, and the
    result says what that found.

    Refused, touching nothing, where a filter is repointed and the filter
    set changed since the plan was made."""
    session, config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "folder rename")

    result = utilities.folder_rename.execute_folder_rename(
        session, config, entry.record, server._events(ident)
    )

    return json_output.folder_rename_result(result)


# ----------------------------------------------------------------------------
def mail_mark_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``mail mark``: what setting and clearing flags on ``uids`` in
    ``folder`` would change, each message's flags read and none marked.

    ``read`` and ``flagged`` are true to set, false to clear, and absent
    to leave alone; ``keywords`` are set and ``no_keywords`` cleared.
    ``uidvalidity`` refuses the plan where the folder's is now another;
    the execute checks the folder's again either way."""
    session, config = server._open()
    uids = params.take("uids", list, items=int)
    folder = params.take("folder", str, config.source_folder)
    uidvalidity = params.take("uidvalidity", int, None)
    read = params.take("read", bool, None)
    flagged = params.take("flagged", bool, None)
    keywords = params.take("keywords", list, [])
    no_keywords = params.take("no_keywords", list, [])
    params.done()

    add, remove = utilities.flags.mark_flags(
        read=read,
        flagged=flagged,
        add_keywords=keywords,
        remove_keywords=no_keywords,
    )
    plan = utilities.flags.plan_mark(
        session, folder, uids, add, remove, uidvalidity
    )

    return {
        "plan_id": server._keep("mail mark", plan),
        "document": json_output.mark_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_mark_execute(server: Server, params: Params, _ident: object) -> dict:
    """Carry out a ``mail.mark.plan``: at most one write adding flags and
    one removing them. Refused, writing nothing, once the folder's UIDs
    have been renumbered since the plan. If they are renumbered between
    the two writes, the second is refused."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "mail mark")

    record = entry.record
    utilities.events.require_changes(not record.is_empty, "mail mark")
    result = utilities.flags.execute_mark(session, record)

    return json_output.mark_result(record, result)


# ----------------------------------------------------------------------------
def mail_move_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``mail move``: message ``uid``, or the messages ``uids``, in
    ``folder`` moved into ``destination``, which must exist; each listing
    read and nothing marked read. ``uids`` gets the document of a group,
    whatever its length. ``max_messages`` is the ceiling, checked again at
    execute. ``uidvalidity`` refuses the plan where the folder's is now
    another; the execute checks the folder's again either way."""
    session, config = server._open()
    uid = params.take("uid", int, None)
    uids = params.take("uids", list, None, items=int)
    destination = params.take("destination", str)
    folder = params.take("folder", str, config.source_folder)
    uidvalidity = params.take("uidvalidity", int, None)
    max_messages = params.take("max_messages", int, DEFAULT_MAX_MESSAGES)
    params.done()

    if (uid is None) == (uids is None):
        raise RpcError(INVALID_PARAMS, "give either 'uid' or 'uids'")

    if max_messages < 0:
        raise RpcError(INVALID_PARAMS, "'max_messages' cannot be negative")

    if uids is None:
        plan = utilities.move_delete.plan_move(
            session, folder, uid, destination, uidvalidity, max_messages
        )
        document = json_output.message_move_plan(plan)

    else:
        plan = utilities.move_delete.plan_move_group(
            session, folder, uids, destination, uidvalidity, max_messages
        )
        document = json_output.group_move_plan(plan)

    return {"plan_id": server._keep("mail move", plan), "document": document}


# ----------------------------------------------------------------------------
def mail_move_execute(server: Server, params: Params, _ident: object) -> dict:
    """Carry out a ``mail.move.plan``. Refused, moving nothing, once the
    folder's UIDs have been renumbered since the plan. A group that fails
    partway says in its ``fields`` which UIDs were ``done``."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    record = server._take_plan(plan_id, "mail move").record

    if isinstance(record, utilities.move_delete.GroupMovePlan):
        moved = utilities.move_delete.execute_move_group(session, record)

        return json_output.group_move_result(record, moved)

    result = utilities.move_delete.execute_message(session, record)

    return json_output.message_move_result(record, result)


# ----------------------------------------------------------------------------
def mail_delete_plan(server: Server, params: Params, _ident: object) -> dict:
    """Plan ``mail delete``: messages ``uids`` in ``folder`` moved to the
    folder holding deleted mail, or deleted for good; their listings read
    and nothing marked read. ``discard`` is true for good, false to move
    them, and absent for what ``delete_mode`` says. ``max_messages`` is
    the ceiling, checked again at execute; ``uidvalidity`` as for
    ``mail.move.plan``."""
    session, config = server._open()
    uids = params.take("uids", list, items=int)
    folder = params.take("folder", str, config.source_folder)
    uidvalidity = params.take("uidvalidity", int, None)
    discard = params.take("discard", bool, None)
    max_messages = params.take("max_messages", int, DEFAULT_MAX_MESSAGES)
    params.done()

    if max_messages < 0:
        raise RpcError(INVALID_PARAMS, "'max_messages' cannot be negative")

    plan = utilities.move_delete.plan_delete(
        session, config, folder, uids, uidvalidity, discard, max_messages
    )

    return {
        "plan_id": server._keep("mail delete", plan),
        "document": json_output.message_delete_plan(plan),
    }


# ----------------------------------------------------------------------------
def mail_delete_execute(
    server: Server, params: Params, _ident: object
) -> dict:
    """Carry out a ``mail.delete.plan``. Refused, deleting nothing, once
    the folder's UIDs have been renumbered since the plan."""
    session, _config = server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    record = server._take_plan(plan_id, "mail delete").record

    result = utilities.move_delete.execute_delete(session, record)

    return json_output.message_delete_result(record, result)


# ----------------------------------------------------------------------------
def mail_senders(server: Server, params: Params, _ident: object) -> dict:
    """``mail senders``: the mail in ``folder`` that ``filter`` (a filter
    document; absent for all of it) selects, counted by ``by`` (address,
    domain, or list-id), busiest first. ``top`` keeps that many rows,
    null for all; ``minimum`` leaves out the smaller ones. Refused whole,
    reading no header, where more than ``max_messages`` match."""
    session, config = server._open()
    folder = params.take("folder", str, config.source_folder)
    document = params.take("filter", dict, None)
    by = params.take("by", str, "address")
    top = params.take("top", int, SENDERS_TOP, null=None)
    minimum = params.take("minimum", int, 1)
    max_messages = params.take("max_messages", int, SENDERS_MAX_MESSAGES)
    params.done()

    report = utilities.senders.count_senders(
        session,
        folder,
        criteria=None if document is None else filter_criteria(document),
        by=by,
        top=top,
        minimum=minimum,
        max_messages=max_messages,
    )

    return json_output.sender_report(report)


# ----------------------------------------------------------------------------
def server_test(server: Server, params: Params, _ident: object) -> dict:
    """``server test``: the settings and where each came from, what both
    servers support, the account's shape, and drift since a saved
    baseline. The CLI lays this out for a person and offers no document;
    this one is built from the same probes."""
    session, config = server._open()
    params.done()

    return json_output.server_test(
        utilities.server_test.examine_servers(session, config)
    )


# ----------------------------------------------------------------------------
def config_test(server: Server, params: Params, _ident: object) -> dict:
    """``config test``: the settings and where each came from, the mail
    half's report, and that the rule half connected -- ``server.test``'s
    probes, and its record cut to what tells a setup works.

    With ``partial`` true, a server that fails, or a password that cannot
    be read, is reported in the document rather than refusing the request:
    the settings come back whatever happened, and both servers are tried."""
    session, config = server._open()
    partial = params.take("partial", bool, False)
    params.done()

    if partial:
        return json_output.config_check(
            utilities.server_test.check_config(session, config)
        )

    return json_output.config_test(
        utilities.server_test.examine_servers(session, config)
    )


# ----------------------------------------------------------------------------
def server_probe(server: Server, params: Params, _ident: object) -> dict:
    """``server probe``: what each server says about itself, as the
    versioned document ``server probe --json`` prints. With ``report``
    true, the redacted issue body for the servers mailctl does not
    recognise instead, as ``--report`` prints it; nothing is sent."""
    session, config = server._open()
    report = params.take("report", bool, False)
    params.done()

    if report:
        found = utilities.server_report.build_server_report(session, config)
        body = (
            None
            if found is None
            else utilities.server_report.render_server_report(found)
        )

        return json_output.server_report(found, body)

    return utilities.reports.probe_document(
        utilities.reports.probe_servers(session, config)
    )


# ----------------------------------------------------------------------------
def server_baseline_save_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``server baseline save``: both servers probed, and the
    baseline file for the configured host that would result, with what
    changed since the one saved already. Only that file, on the API's
    host, is ever written; nothing on the server changes."""
    session, config = server._open()
    params.done()

    plan = utilities.baseline.plan_save_baseline(session, config)

    return {
        "plan_id": server._keep("server baseline save", plan),
        "document": json_output.baseline_save_plan(plan, config.user),
    }


# ----------------------------------------------------------------------------
def server_baseline_save_execute(
    server: Server, params: Params, _ident: object
) -> dict:
    """Carry out a ``server.baseline.save.plan``: the file written, mode
    0600. Refused, writing nothing, where the file changed after the plan
    was made."""
    server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "server baseline save")

    path = utilities.baseline.execute_save_baseline(entry.record)

    return json_output.baseline_save_result(entry.record, path)


# ----------------------------------------------------------------------------
def server_baseline_show(
    server: Server, params: Params, _ident: object
) -> dict:
    """``server baseline show``: the baseline saved for the configured
    host, as ``--json`` prints it -- the file as stored. Connects
    nothing."""
    _session, config = server._open()
    params.done()

    return json.loads(utilities.baseline.load_baseline(config).text)


# ----------------------------------------------------------------------------
def server_baseline_check(
    server: Server, params: Params, _ident: object
) -> dict:
    """``server baseline check``: both servers probed and compared with
    the saved baseline, as ``--json`` prints it. Refuses nothing over
    drift; ``serious`` and ``informational`` count it."""
    session, config = server._open()
    params.done()

    return json_output.drift_check(
        utilities.baseline.check_baseline(session, config)
    )


# ----------------------------------------------------------------------------
def config_migrate_plan(
    server: Server, params: Params, _ident: object
) -> dict:
    """Plan ``config migrate``: what would move from the config directory
    of the tool's old name to the one it reads now, on the API's host.
    Refused where anything at the destination would be overwritten.

    This process resolved its configuration when it was initialized, so
    what moves is read by the next process started, not by this one."""
    server._open()
    params.done()

    plan = utilities.migration.plan_config_migration()

    if plan is not None:
        utilities.migration.check_conflicts(plan)

    return {
        "plan_id": server._keep("config migrate", plan),
        "document": json_output.migration_plan(plan),
    }


# ----------------------------------------------------------------------------
def config_migrate_execute(
    server: Server, params: Params, ident: object
) -> dict:
    """Carry out a ``config.migrate.plan``: each file moved, keeping its
    mode, each config.toml path pointed at the new directory, and the old
    directory removed once empty, each sent as an ``event``. Refused,
    coded ``migration_changed``, before anything is made or moved where
    either directory no longer matches the plan. The result's ``restart``
    says what moved is read by a process started after it, not this one."""
    server._open()
    plan_id = params.take("plan_id", str)
    params.done()
    entry = server._take_plan(plan_id, "config migrate")

    record = entry.record
    utilities.events.require_changes(record is not None, "config migrate")
    utilities.migration.execute_config_migration(record, server._events(ident))

    return json_output.migration_result(record)


# ----------------------------------------------------------------------------
def plan_discard(server: Server, params: Params, _ident: object) -> None:
    """Drop a waiting plan, whichever command made it."""
    plan_id = params.take("plan_id", str)
    params.done()
    server._take_plan(plan_id, None)


# ----------------------------------------------------------------------------
def cancel_request(server: Server, params: Params, _ident: object) -> None:
    """``$/cancelRequest``, met in its turn rather than while a request
    runs, and ignored. Every request sent before it has had its turn, and
    a request sent after it may reuse an answered id, so it names none
    still in hand. Sent as a request, it is answered with null."""
    params.take("id", object)
    params.done()


# ----------------------------------------------------------------------------
def is_id(value: object) -> TypeGuard[str | int]:
    """Whether ``value`` is a request id: a string or a whole number."""
    return isinstance(value, str | int) and not isinstance(value, bool)


# ----------------------------------------------------------------------------
def is_cancel(message: object) -> TypeGuard[dict]:
    """Whether ``message`` is a ``$/cancelRequest`` notification naming an
    id; one sent as a request waits its turn like any other."""
    return (
        isinstance(message, dict)
        and message.get("method") == CANCEL_METHOD
        and "id" not in message
        and isinstance(message.get("params"), dict)
        and is_id(message["params"].get("id"))
    )


# ----------------------------------------------------------------------------
def filter_criteria(document: dict) -> Criteria:
    """A filter document's criteria, as ``filter add --filter`` reads one.

    Re-serialised for the one reader there is, so the API and a filter
    file are refused for the same things in the same words. A ``password``
    member was wrapped as the line was parsed, and no filter has one.
    """
    try:
        text = json.dumps(document)

    except TypeError as exc:
        raise RpcError(
            INVALID_PARAMS, "'filter' holds a password, which no filter has"
        ) from exc

    return load_filter(text)


# ----------------------------------------------------------------------------
def like_message(given: dict, folder: str) -> LikeMessage:
    """The message ``like`` names in ``folder``, and what to take from it."""
    values = Params(given)
    message = LikeMessage(
        uid=values.take("uid", int),
        folder=folder,
        derive=values.take("derive", str, "auto"),
        uidvalidity=values.take("uidvalidity", int, None),
    )
    values.done()

    return message


# ----------------------------------------------------------------------------
def action_spec(given: dict, *, stop: bool = True) -> tuple[ActionSpec, list]:
    """What a filter does, from ``actions``, and the actions named that
    the CLI refuses by name, for the provider to refuse.

    ``stop`` is whether ``stop`` is taken: it means something to a saved
    filter and nothing to mail already delivered.
    """
    values = Params(given)
    # Each takes an address on the CLI, so a string here too; given one, it
    # is the provider that refuses it, with its pointer.
    refused = [name for name in REFUSED_ACTIONS if values.take(name, str, "")]
    flags = ["\\Seen"] if values.take("mark_read", bool, False) else []

    for flag in values.take("flags", list, []):
        if flag not in flags:
            flags.append(flag)

    spec = ActionSpec(
        fileinto=values.take("move_to", str, None),
        discard=values.take("discard", bool, False),
        flags=tuple(flags),
        keep=values.take("keep", bool, False),
        stop=values.take("stop", bool, None) if stop else None,
    )
    values.done()

    return spec, refused


# ----------------------------------------------------------------------------
def placement(given: dict | None) -> Placement | None:
    """Where the rule goes: ``where`` is first, last, before, or after,
    and ``filter`` names the filter the last two are relative to."""
    if given is None:
        return None

    values = Params(given)
    where = values.take("where", str)
    anchor = values.take("filter", str, None)
    values.done()

    if where not in PLACEMENTS:
        raise RpcError(
            INVALID_PARAMS,
            f"placement 'where' must be one of {', '.join(PLACEMENTS)}",
        )

    if where in (PLACE_BEFORE, PLACE_AFTER) and not anchor:
        raise RpcError(
            INVALID_PARAMS, f"placement {where!r} needs a 'filter' to name"
        )

    if where in (PLACE_FIRST, PLACE_LAST) and anchor is not None:
        raise RpcError(
            INVALID_PARAMS, f"placement {where!r} takes no 'filter'"
        )

    return Placement(where, anchor)


# ----------------------------------------------------------------------------
def unexpected(exc: Exception) -> RpcError:
    """A failure nothing expected, named by its type alone: its text may
    carry anything, a credential included. ``--debug`` shows the rest."""
    return RpcError(INTERNAL_ERROR, f"unexpected {type(exc).__name__}")


# Every method, by name. A command's name is its path in the CLI's tree,
# dotted; a write command is a ``.plan`` and an ``.execute``. The rest are
# the protocol's own (``PROTOCOL_METHODS``).
METHODS: dict[str, Callable[[Server, Params, object], Any]] = {
    "initialize": initialize,
    "shutdown": shutdown,
    "plan.discard": plan_discard,
    "filter.list": filter_list,
    "mail.search": mail_search,
    "mail.view": mail_view,
    "filter.add.plan": filter_add_plan,
    "filter.add.execute": filter_add_execute,
    "filter.apply.plan": filter_apply_plan,
    "filter.apply.execute": filter_apply_execute,
    "filter.remove.plan": filter_remove_plan,
    "filter.remove.execute": script_execute(
        "filter remove", lambda plan: plan.rule
    ),
    "filter.move.plan": filter_move_plan,
    "filter.move.execute": script_execute(
        "filter move", lambda plan: plan.rule
    ),
    "filter.extend.plan": filter_extend_plan,
    "filter.extend.execute": script_execute(
        "filter extend",
        lambda plan: plan.name,
        utilities.extend.execute_extend,
    ),
    "filter.rename.plan": filter_rename_plan,
    "filter.rename.execute": script_execute(
        "filter rename", lambda plan: plan.new_name
    ),
    "filter.enable.plan": switch_plan(True),
    "filter.enable.execute": script_execute(
        "filter enable", lambda plan: plan.rule
    ),
    "filter.disable.plan": switch_plan(False),
    "filter.disable.execute": script_execute(
        "filter disable", lambda plan: plan.rule
    ),
    "filter.optimize.plan": filter_optimize_plan,
    "filter.optimize.execute": script_execute(
        "filter optimize",
        lambda plan: None,
        utilities.optimize.execute_optimize,
    ),
    "filterset.list": filterset_list,
    "filterset.show": filterset_show,
    "filterset.backup": filterset_backup,
    "filterset.backups": filterset_backups,
    "filterset.restore.plan": filterset_restore_plan,
    "filterset.restore.execute": script_execute(
        "filterset restore",
        lambda plan: None,
        utilities.backup.execute_restore,
    ),
    "filterset.activate.plan": filterset_activate_plan,
    "filterset.activate.execute": switch_execute("filterset activate"),
    "filterset.deactivate.plan": filterset_deactivate_plan,
    "filterset.deactivate.execute": switch_execute("filterset deactivate"),
    "folder.list": folder_list,
    "folder.create.plan": folder_create_plan,
    "folder.create.execute": folder_create_execute,
    "folder.rename.plan": folder_rename_plan,
    "folder.rename.execute": folder_rename_execute,
    "folder.subscribe.plan": subscription_plan(True),
    "folder.subscribe.execute": subscription_execute(True),
    "folder.unsubscribe.plan": subscription_plan(False),
    "folder.unsubscribe.execute": subscription_execute(False),
    "mail.reply.start": mail_reply_start,
    "mail.reply.plan": mail_reply_plan,
    "mail.reply.execute": mail_reply_execute,
    "mail.send.plan": mail_send_plan,
    "mail.send.execute": mail_send_execute,
    "mail.draft.show": mail_draft_show,
    "mail.draft.save.plan": mail_draft_save_plan,
    "mail.draft.save.execute": mail_draft_save_execute,
    "mail.draft.send.plan": mail_draft_send_plan,
    "mail.draft.send.execute": mail_draft_send_execute,
    "mail.draft.discard.plan": mail_draft_discard_plan,
    "mail.draft.discard.execute": mail_draft_discard_execute,
    "mail.mark.plan": mail_mark_plan,
    "mail.mark.execute": mail_mark_execute,
    "mail.move.plan": mail_move_plan,
    "mail.move.execute": mail_move_execute,
    "mail.delete.plan": mail_delete_plan,
    "mail.delete.execute": mail_delete_execute,
    "mail.senders": mail_senders,
    "server.test": server_test,
    "server.probe": server_probe,
    "server.baseline.save.plan": server_baseline_save_plan,
    "server.baseline.save.execute": server_baseline_save_execute,
    "server.baseline.show": server_baseline_show,
    "server.baseline.check": server_baseline_check,
    "config.test": config_test,
    "config.migrate.plan": config_migrate_plan,
    "config.migrate.execute": config_migrate_execute,
    "version": version,
    CANCEL_METHOD: cancel_request,
}

PROTOCOL_METHODS = frozenset(
    {"initialize", "shutdown", "plan.discard", CANCEL_METHOD}
)


# ############################################################################
# Starting it
# ############################################################################


# ----------------------------------------------------------------------------
class ArgumentsRejected(Exception):
    """The process's own arguments were refused. ``message`` is
    ``json_output.rejection``'s words for argparse's, so it quotes no
    value given, and ``error`` the refusal ``initialize`` answers with.

    A bad setting is coded ``setting_invalid`` whether an option or the
    environment gave it. Here ``fields`` also names the ``option``, which
    is how a client tells a command line to fix from a setting to fix."""

    # ------------------------------------------------------------------------
    def __init__(self, argparse_message: str, known: Collection[str]):
        said, code, fields = json_output.rejection(
            argparse_message, known=known
        )

        if fields is not None and "setting" in fields:
            option = "--" + str(fields["setting"]).replace("_", "-")
            fields = {**fields, "option": option}

        super().__init__(said)
        self.message = said
        self.error = MailctlError(said, code=code, fields=fields)


# ----------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    """argparse's parser, raising its refusal rather than exiting.

    A process that exits on a bad argument reaches its client as the end
    of its output and nothing more, so the refusal is kept to answer the
    client's ``initialize`` with. No option is taken by a prefix of its
    name, as on the command line.
    """

    # ------------------------------------------------------------------------
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    # ------------------------------------------------------------------------
    def error(self, message: str) -> NoReturn:
        raise ArgumentsRejected(message, json_output.option_names(self))


# ----------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The process's arguments: the CLI's connection settings, so a
    client starts the API with what a user would give ``mailctl``.

    The one left out is ``--password``: an argument is readable in the
    process list, and the API has its own way to ask (credentials.prompt).
    """
    parser = Parser(
        prog="mailctl-api",
        description="Serve mailctl's operations as JSON-RPC 2.0 over "
        "standard input and output, one message per line.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=json_output.version_line(utilities.about.describe()),
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="a failed request's traceback on stderr (never credentials)",
    )
    parser.add_argument(
        "--folder",
        help="the folder mail methods read when a request names none; "
        "default source_folder from the config, else INBOX",
    )

    group = parser.add_argument_group("connection")
    group.add_argument(
        "--provider", help="the mail host, by provider name; default mxroute"
    )
    group.add_argument("--host", help="the mail server")
    group.add_argument("--user", help="full email address (the username)")

    credential = group.add_mutually_exclusive_group()
    credential.add_argument(
        "--password-file",
        dest="password_file",
        metavar="PATH",
        help="file whose contents are the password; must be mode 0600 "
        "(or 0400)",
    )
    credential.add_argument(
        "--password-cmd",
        dest="password_cmd",
        help="command whose stdout is the password",
    )
    group.add_argument(
        "--env-file",
        dest="env_file",
        nargs="?",
        const=".env",
        metavar="PATH",
        help="read MAILCTL_* settings from a dotenv-style file (default "
        ".env in the current directory)",
    )
    group.add_argument("--imap-host", dest="imap_host")
    group.add_argument("--imap-port", dest="imap_port", type=int)
    group.add_argument("--sieve-port", dest="sieve_port", type=int)
    group.add_argument(
        "--sieve-tls", dest="sieve_tls", choices=SIEVE_TLS_MODES
    )
    group.add_argument("--smtp-host", dest="smtp_host")
    group.add_argument("--smtp-port", dest="smtp_port", type=int)
    group.add_argument(
        "--backup-dir",
        dest="backup_dir",
        help="where filter set backups are written",
    )
    group.add_argument(
        "--disable-extension",
        dest="disable_extension",
        action="append",
        metavar="NAME",
        help="never emit this extension; repeatable",
    )

    return parser
