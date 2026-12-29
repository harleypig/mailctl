"""The API process, with its two servers replaced by doubles.

Not a test module: ``test_api.py`` starts this as the subprocess its
line-reading client talks to, so the API is driven across a real process
boundary while the mail it reads and the filter set it writes stay on
this machine. Everything above the two protocol clients -- the sessions,
the provider, the utilities, the API -- is the real code.

The doubles keep their state in a JSON file the test named in
``MAILCTL_TEST_STATE``, read afresh on every call, so the test can change
the filter set between a plan and its execute as another client would,
and read back what the API stored. The password is never in that file:
only its SHA-256, which a login is checked against, so a password that
reached the connection is known to have done so without being written
anywhere.

Each ManageSieve connection is counted in the file's ``sieve_connects``,
and each IMAP login in its ``imap_connects``, so a test can see that a
method never touched the half its command does not open. Each IMAP
connection made is counted in ``imap_opened`` and each one closed, by
``logout`` or ``shutdown`` as the real client closes its socket, in
``imap_closed``, so a test sees how many are still open. CHECKSCRIPT
refuses every script where the file's ``checkscript`` is false, the
ManageSieve double lists the file's ``sieve_caps`` as its extensions
where it is set, and the IMAP double advertises the file's ``imap_caps``
beside its own. A MOVE of
the file's ``move_fails``, a UID, is refused by the server. Where the
file has ``mail``, each folder's messages by UID, the IMAP double holds
those in place of ``messages`` and a MOVE takes them from one folder to
the other in the file, under new UIDs, as a server does. Where the
file's ``unreachable`` is set, neither server can be reached: each
connection fails as a refused socket does, before any login, or, where it
is ``"tls"``, fails its TLS handshake. ``only``, ``"mail"`` or
``"rules"``, keeps that to one of them. ``refuses`` names the halves whose
server refuses every login. A mail connection already open is reset at its
next NOOP once that server is unreachable. ``mail_connections`` says how
each of the next mail connections goes: ``drops`` logs in and is reset at
its first FETCH, ``refuses`` refuses the login, ``repeats`` refuses it
quoting the login line, ``repeats-in-alert`` quotes it in an alert
instead, ``silent`` never answers it, and ``unreachable`` is refused
before any login. ``write_drops`` names a mail write whose next call
resets the connection.

A message sent is appended to ``smtp_sent``, as its sender, recipients, and
text. ``smtp_fails`` is what the submission server does instead: a code of
``SMTP_FAILS``, before it has the message, or ``"unconfirmed"`` or
``"crash"``, once it has. Where ``client_leaves`` is set, nobody reads this
process's stdout from the moment that server has the message. Where
``result_breaks`` is set, what a reply did is a document that cannot be
written.

The items each IMAP FETCH asks for are appended to the file's
``imap_fetches``, so a test can see what was never read.

What the IMAP double is asked to write is appended to the file's
``imap_writes``, and its UIDVALIDITY is read from the file on every
SELECT, so a test can see what an execute did to the mail and renumber a
folder between a plan and its execute. ``MAILCTL_TEST_DECLINE`` names
capabilities, comma separated, the provider is to declare false, so a
test reaches the refusal a provider without them meets.

The file's ``hold`` slows a request down so a test can cancel it in
flight: it maps a double's method (``fetch``, ``append``, ``create_folder``,
``getscript_bytes``, ``checkscript``, ``putscript``) to how many of its
next calls wait.
Each such call appends the method's name to ``held``, then waits until
the client has sent the API another line, unread, before it runs. A test
waits for ``held`` to grow, sends the line, and so knows the request was
mid-way when the line arrived.

Nothing here prints. Whatever this process writes to stdout is the API's.
"""

import dataclasses
import hashlib
import json
import os
import socket
import sys
import time
from pathlib import Path
from ssl import SSLError
from typing import Any

from api_support import TIMEOUT
from conftest import FakeIMAPClient
from imapclient.exceptions import IMAPClientError, LoginError
from shared.whole_file import write_whole

from mailctl import api, json_output
from mailctl.components.imap import client as imap_client
from mailctl.components.managesieve import client as sieve_client
from mailctl.components.smtp.client import (
    SmtpAuthenticationError,
    SmtpConnectionError,
    SmtpRefusedError,
)
from mailctl.providers import registry
from mailctl.providers.mxroute import smtp as mxroute_smtp

# Every IMAP command the double takes that changes the mailbox.
IMAP_WRITES = (
    "add_flags",
    "remove_flags",
    "append",
    "move",
    "copy",
    "uid_expunge",
    "expunge",
    "create_folder",
    "subscribe_folder",
    "unsubscribe_folder",
    "rename_folder",
)

STATE = Path(os.environ["MAILCTL_TEST_STATE"])

# The API's channel, once main has made it.
CHANNELS: list[api.Channel] = []

# The IMAP double's own methods, by name, while ``scripted`` replaces them.
OWN: dict[str, Any] = {}


# ----------------------------------------------------------------------------
def load() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------
def save(state: dict) -> None:
    write_whole(STATE, state)


# ----------------------------------------------------------------------------
def unreachable(half: str) -> object:
    """How ``half``'s server fails to be reached, or None."""
    state = load()

    return (
        state.get("unreachable") if state.get("only", half) == half else None
    )


# ----------------------------------------------------------------------------
def scripted(client: Any) -> None:
    """Have ``client``'s next connection go as ``mail_connections`` says."""
    state = load()
    how = (state.get("mail_connections") or [None]).pop(0)
    save(state)

    if how == "unreachable":
        raise ConnectionRefusedError("connection refused")

    def login(user, password):
        accepted(password, "mail")

        if how == "silent":
            raise TimeoutError("timed out")

        if how == "repeats":
            raise LoginError(f'LOGIN {user} "{password}"')

        if how == "repeats-in-alert":
            client.responses["login"] = [
                f'a1 NO [ALERT] LOGIN {user} "{password}"'.encode()
            ]
            client._maybe_fail("login")

        raise LoginError("[AUTHENTICATIONFAILED] Authentication failed.")

    def fetch(*_args):
        raise ConnectionResetError("connection reset by peer")

    # What an earlier connection replaced is the double's own again.
    for name in ("login", "fetch"):
        setattr(client, name, OWN.setdefault(name, getattr(client, name)))

    if how == "drops":
        client.fetch = fetch

    elif how is not None:
        client.login = login


# ----------------------------------------------------------------------------
def accepted(password: str, half: str) -> bool:
    """Whether ``half`` takes ``password``, counting the attempt."""
    state = load()
    state["logins"] = state.get("logins", 0) + 1
    save(state)

    digest = hashlib.sha256(password.encode("utf-8")).hexdigest()

    return digest == state["password_sha256"] and half not in state.get(
        "refuses", []
    )


# ----------------------------------------------------------------------------
def hold(name: str) -> None:
    """Where ``hold`` still counts ``name``, say so in ``held`` and wait
    for a line from the client the API has not yet read."""
    state = load()
    left = state.get("hold", {}).get(name, 0)

    if not left:
        return

    state["hold"][name] = left - 1
    state.setdefault("held", []).append(name)
    save(state)

    # The channel's own queue: read lines no checkpoint has taken yet.
    inbox = CHANNELS[0]._inbox
    deadline = time.monotonic() + TIMEOUT

    while inbox.empty():
        if time.monotonic() > deadline:
            raise TimeoutError(f"no line from the client while {name} held")

        time.sleep(0.01)


# ----------------------------------------------------------------------------
def holding(name: str, call):
    """``call``, held first where ``hold`` says so."""

    def held(*args, **kwargs):
        hold(name)

        return call(*args, **kwargs)

    return held


class FileSieveClient:
    """``SieveClient`` over the state file: scripts, and which is active."""

    warning = None
    login_sent = False

    # ------------------------------------------------------------------------
    def __init__(self, *_args, **_kwargs):
        pass

    # ------------------------------------------------------------------------
    def connect(self, user, password, starttls=False, ssl=False) -> bool:
        state = load()

        if unreachable("rules") == "tls":
            raise SSLError("handshake failed")

        if unreachable("rules"):
            raise ConnectionRefusedError("connection refused")

        state["sieve_connects"] = state.get("sieve_connects", 0) + 1
        save(state)
        self.login_sent = True

        return accepted(password, "rules")

    # ------------------------------------------------------------------------
    def logout(self) -> None:
        pass

    # ------------------------------------------------------------------------
    def listscripts(self):
        state = load()
        active = state["active"]

        return active, [name for name in state["scripts"] if name != active]

    # ------------------------------------------------------------------------
    def getscript_bytes(self, name: str):
        hold("getscript_bytes")
        text = load()["scripts"].get(name)

        return None if text is None else text.encode("utf-8")

    # ------------------------------------------------------------------------
    def checkscript(self, content: str) -> bool:
        hold("checkscript")

        return load().get("checkscript", True)

    # ------------------------------------------------------------------------
    def putscript(self, name: str, content: str) -> bool:
        hold("putscript")
        state = load()
        state["scripts"][name] = content
        state.setdefault("stored", []).append(name)
        save(state)

        return True

    # ------------------------------------------------------------------------
    def setactive(self, name: str) -> bool:
        state = load()
        state["active"] = name
        save(state)

        return True

    # ------------------------------------------------------------------------
    @property
    def capability_response(self) -> bytes:
        listed = load().get("sieve_caps", "fileinto imap4flags mailbox")

        return f'"SIEVE" "{listed}"\r\n'.encode()


# How the submission server refuses, by the ``smtp_fails`` that asks for it.
SMTP_FAILS = {
    "sender_refused": SmtpRefusedError(
        "sender",
        550,
        "From header is not permitted for your login",
        sender_barred=True,
        code="send_refused",
    ),
    "send_refused": SmtpRefusedError(
        "content", 451, "Try again later", code="send_refused"
    ),
}


class FileSmtpSession:
    """``SmtpSession`` over the state file: what it takes is kept there."""

    # ------------------------------------------------------------------------
    def __init__(self, *, username, password, **_kwargs):
        self.username = username
        self.password = password

    # ------------------------------------------------------------------------
    def open(self) -> None:
        if not accepted(self.password().reveal(), "send"):
            raise SmtpAuthenticationError(
                self.username, "SMTP 535", code="auth_failed"
            )

    # ------------------------------------------------------------------------
    def noop(self) -> None:
        pass

    # ------------------------------------------------------------------------
    def close(self) -> None:
        pass

    # ------------------------------------------------------------------------
    def send(self, sender, recipients, source) -> str:
        state = load()
        how = state.get("smtp_fails")

        if how in SMTP_FAILS:
            raise SMTP_FAILS[how]

        state.setdefault("smtp_sent", []).append(
            [sender, list(recipients), source.decode("ascii")]
        )
        save(state)

        if state.get("client_leaves"):
            unread, stdout = os.pipe()
            os.close(unread)
            # The API has sent sys.stdout to stderr by now.
            os.dup2(stdout, 1)

        if how == "unconfirmed":
            raise SmtpConnectionError(
                "no usable answer came back. It may have been sent: check "
                "with the recipient before sending it again.",
                code="send_unconfirmed",
            )

        if how == "crash":
            raise ValueError("unforeseen")

        return "taken"


# ----------------------------------------------------------------------------
def imap_double() -> FakeIMAPClient:
    """The suite's IMAP double, holding the state file's messages, with
    its login checked like the ManageSieve one's."""
    state = load()
    client = FakeIMAPClient()
    client.messages = {
        int(uid): raw.encode("utf-8") for uid, raw in state["messages"].items()
    }
    client.uidvalidity.update(state.get("uidvalidity", {}))

    for folder, mark in state.get("marked", {}).items():
        client.listing.append(((mark.encode(),), b".", folder.encode()))

    client.caps.update(state.get("imap_caps", []))

    def login(user, password):
        # As imaplib's _command sends LOGIN's arguments, so a password it
        # cannot send fails here as it does there, naming the character.
        bytes(user, "ascii")
        bytes(password, "ascii")

        counted = load()
        counted["imap_connects"] = counted.get("imap_connects", 0) + 1
        save(counted)

        if not accepted(password, "mail"):
            raise LoginError("[AUTHENTICATIONFAILED] Authentication failed.")

        client.calls.append(("login", user))

    client.login = login

    def noop():
        if unreachable("mail"):
            raise ConnectionResetError("connection reset by peer")

        return b"NOOP completed", []

    client.noop = noop

    logout = client.logout

    def logging_out():
        closing()
        logout()

    client.logout = logging_out
    client.shutdown = closing

    keep_flags(client)

    move = client.move

    def moving(uids, destination):
        if load().get("move_fails") in uids:
            raise IMAPClientError("over quota")

        move(uids, destination)
        carry(client.selected, uids, destination)
        hold_mail(client)

    client.move = moving

    for name in IMAP_WRITES:
        setattr(client, name, recorded(name, getattr(client, name)))

    fetch = client.fetch

    def fetching(uids, parts):
        state = load()
        state.setdefault("imap_fetches", []).append(list(parts))
        save(state)

        return fetch(uids, parts)

    client.fetch = holding("fetch", fetching)
    client.create_folder = holding("create_folder", client.create_folder)
    client.append = holding("append", client.append)

    select = client.select_folder

    def selecting(folder, readonly=True):
        client.uidvalidity.update(load().get("uidvalidity", {}))
        hold_mail(client)

        return select(folder, readonly)

    client.select_folder = selecting
    listed = client.list_folders

    def listing():
        hold_mail(client)

        # The folders the file names now, so a test can change them as
        # another mail client would.
        folders = load().get("folders")

        if folders is not None:
            client.listing = [((), b".", name.encode()) for name in folders]

        return listed()

    client.list_folders = listing
    hold_mail(client)

    alert = state.get("alert")

    # Sent during every SEARCH, so a second search meets it again: a
    # search reads no folder list after the one at login.
    if alert:
        search = client.search

        def alerting(*args, **kwargs):
            client.responses["search"] = [
                f"* OK [ALERT] {alert}".encode(),
                b"a2 OK Search completed",
            ]

            return search(*args, **kwargs)

        client.search = alerting

    return client


# ----------------------------------------------------------------------------
def hold_mail(client: FakeIMAPClient) -> None:
    """Give the double the mail the file's ``mail`` holds now, and count
    it."""
    for folder, held in load().get("mail", {}).items():
        client.folder_messages[folder] = {
            int(uid): raw.encode("utf-8") for uid, raw in held.items()
        }
        client.counts[folder] = (len(held), 0, 0)


# ----------------------------------------------------------------------------
def carry(folder: str | None, uids, destination: str) -> None:
    """Move ``uids`` in the file's ``mail``, where it has any."""
    state = load()
    mail = state.get("mail")

    if mail is None:
        return

    there = mail.setdefault(destination, {})

    for uid in uids:
        new = max(map(int, there), default=0) + 1
        there[str(new)] = mail[folder].pop(str(uid))

    save(state)


# ----------------------------------------------------------------------------
def keep_flags(client: FakeIMAPClient) -> None:
    """Have the double hold the flags it is asked to set and clear, which
    the suite's own only notes, so a mark can be read back and undone."""

    def add_flags(uids, flags):
        for uid in uids:
            held = client.flags.get(uid, ())
            new = [flag for flag in flags if flag not in held]
            client.flags[uid] = (*held, *new)

    def remove_flags(uids, flags):
        for uid in uids:
            client.flags[uid] = tuple(
                flag for flag in client.flags.get(uid, ()) if flag not in flags
            )

    client.add_flags = add_flags
    client.remove_flags = remove_flags


# ----------------------------------------------------------------------------
def count(key: str) -> None:
    """Add one to the state file's ``key``."""
    state = load()
    state[key] = state.get(key, 0) + 1
    save(state)


# ----------------------------------------------------------------------------
def closing() -> None:
    """Count a connection closed, as ``logout`` and ``shutdown`` close the
    real client's socket."""
    count("imap_closed")


# ----------------------------------------------------------------------------
def recorded(name: str, write):
    """``write``, appending its name and arguments to the file's
    ``imap_writes`` before it runs."""

    def call(*args, **kwargs):
        state = load()
        state.setdefault("imap_writes", []).append(
            json.loads(json.dumps([name, *args], default=str))
        )
        dropped = state.get("write_drops") == name
        state["write_drops"] = None if dropped else state.get("write_drops")
        save(state)

        if dropped:
            raise ConnectionResetError("connection reset by peer")

        return write(*args, **kwargs)

    return call


# ----------------------------------------------------------------------------
def decline(names: str) -> None:
    """Register mxroute again, declaring each capability ``names`` lists
    false."""
    provider = registry.PROVIDERS["mxroute"]
    declined = {name: False for name in names.split(",") if name}
    registry.PROVIDERS["mxroute"] = dataclasses.replace(
        provider,
        capabilities=dataclasses.replace(provider.capabilities, **declined),
    )


# ----------------------------------------------------------------------------
def refuse_network(*_args, **_kwargs):
    raise OSError("the API test double opens no socket")


class RecordedChannel(api.Channel):
    """The API's channel, kept where ``hold`` can see what it has read."""

    # ------------------------------------------------------------------------
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        CHANNELS.append(self)


if __name__ == "__main__":
    api.Channel = RecordedChannel  # type: ignore[misc]
    socket.socket.connect = refuse_network  # type: ignore[method-assign]
    decline(os.environ.get("MAILCTL_TEST_DECLINE", ""))

    double = imap_double()

    def opening(*_args, **_kwargs) -> FakeIMAPClient:
        if unreachable("mail") == "tls":
            raise SSLError("handshake failed")

        if unreachable("mail"):
            raise ConnectionRefusedError("connection refused")

        scripted(double)

        # The real constructor connects, so a connection counts from here.
        count("imap_opened")

        return double

    imap_client.IMAPClient = opening  # type: ignore[assignment]
    sieve_client.SieveClient = FileSieveClient  # type: ignore[assignment,misc]
    mxroute_smtp.SmtpSession = FileSmtpSession  # type: ignore[assignment,misc]

    if load().get("result_breaks"):
        json_output.reply_result = lambda *_: {"result": object()}

    sys.exit(api.main(sys.argv[1:]))
