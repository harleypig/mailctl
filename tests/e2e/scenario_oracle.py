"""The scenario twins' oracle: one mailbox on the test server, read without
mailctl.

Each ``test_scenario_*.py`` module seeds its own account and runs the
installed commands; what it checks them against is read here, through
IMAPClient and sievelib logged in as the same user, and through the
server's own disk and delivery agent -- never through mailctl, so a write
mailctl gets wrong and reads back wrong still fails.

The password is read from the server's file when a client logs in and is
never kept, printed, or formatted into a message.
"""

import ssl
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from typing import cast

import pytest
from dovecot_support import HOST
from imapclient import IMAPClient
from sievelib.managesieve import Client as SieveClient


class Oracle:
    """The test server's own view of one mailbox, through the libraries."""

    def __init__(self, server, user: str):
        self.server = server
        self.user = user

    # ------------------------------------------------------------------------
    @contextmanager
    def imap(self) -> Iterator[IMAPClient]:
        context = ssl.create_default_context(cafile=str(self.server.cert_file))
        client = IMAPClient(
            HOST, port=self.server.imap_port, ssl=True, ssl_context=context
        )

        client.login(self.user, self.server.password_file.read_text())

        try:
            yield client

        finally:
            client.logout()

    # ------------------------------------------------------------------------
    @contextmanager
    def sieve(self) -> Iterator[SieveClient]:
        client = SieveClient(HOST, self.server.sieve_port)

        if not client.connect(
            self.user, self.server.password_file.read_text(), starttls=True
        ):
            pytest.fail("the oracle's ManageSieve login failed")

        try:
            yield client

        finally:
            client.logout()

    # ------------------------------------------------------------------------
    def script_bytes(self, name: str) -> bytes:
        """A stored set's exact bytes, off the server's disk.

        sievelib's GETSCRIPT is not byte-exact (ADR 0006, gap S1), so the
        file Pigeonhole wrote is what a byte-for-byte claim reads.
        """
        path = f"/srv/vmail/{self.user}/sieve/{name}.sieve"
        done = subprocess.run(
            ["docker", "exec", self.server.container, "cat", path],
            capture_output=True,
            check=False,
        )

        assert done.returncode == 0, f"no filter set file at {path}"

        return done.stdout

    # ------------------------------------------------------------------------
    def deliver(self, message: bytes, sender: str) -> None:
        """Hand ``message`` to dovecot-lda, which runs the active set.

        This is new mail arriving, the half Sieve owns, as the container
        tier delivers it: what the stored filter does to it is what the
        filter really does. An IMAP APPEND would run no filter at all.
        """
        done = subprocess.run(
            [
                "docker",
                "exec",
                "--interactive",
                self.server.container,
                "/usr/lib/dovecot/dovecot-lda",
                "-d",
                self.user,
                "-f",
                sender,
            ],
            input=message,
            capture_output=True,
            check=False,
        )

        assert done.returncode == 0, (
            f"dovecot-lda refused the message: {done.stderr.decode()}"
        )

    # ------------------------------------------------------------------------
    def subjects(self, folder: str) -> list[str]:
        """The subjects in ``folder``, sorted, read without marking any."""
        with self.imap() as client:
            client.select_folder(folder, readonly=True)
            uids = client.search("ALL")

            if not uids:
                return []

            fetched = client.fetch(
                uids, ["BODY.PEEK[HEADER.FIELDS (SUBJECT)]"]
            )

        return sorted(
            cast(bytes, data[b"BODY[HEADER.FIELDS (SUBJECT)]"])
            .decode()
            .removeprefix("Subject: ")
            .strip()
            for data in fetched.values()
        )

    # ------------------------------------------------------------------------
    def state(self) -> dict:
        """Everything a read-only command must leave as it found it.

        ``\\Recent`` is left out: the server clears it for whichever
        session sees a message first, read-only or not, so it moves under
        any reader, the oracle included, and says nothing about a write.
        """
        folders = {}

        with self.imap() as client:
            names = sorted(name for _, _, name in client.list_folders())
            subscribed = sorted(
                name for _, _, name in client.list_sub_folders()
            )

            for name in names:
                status = client.folder_status(
                    name, [b"MESSAGES", b"UIDVALIDITY", b"UIDNEXT"]
                )
                client.select_folder(name, readonly=True)
                flags = client.get_flags(client.search("ALL"))

                folders[name] = {
                    "status": dict(status),
                    "flags": {
                        uid: sorted(
                            set(cast(tuple[bytes, ...], found)) - {b"\\Recent"}
                        )
                        for uid, found in flags.items()
                    },
                }

                client.close_folder()

        with self.sieve() as client:
            active, others = client.listscripts()

        scripts = sorted(str(name) for name in [*others, active] if name)

        return {
            "folders": folders,
            "subscribed": subscribed,
            "active": active,
            "scripts": {name: self.script_bytes(name) for name in scripts},
        }
