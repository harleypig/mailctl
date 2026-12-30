"""A finished message for the tests that send one.

It has the shape ``utilities.send`` asks of a message and builds nothing
clever: what the real builder writes is that module's own to test (#534).
"""

from dataclasses import dataclass

from mailctl.utilities.compose import Original


@dataclass(frozen=True)
class From:
    address: str


@dataclass(frozen=True)
class Outgoing:
    sender: From
    recipients: tuple[str, ...]
    subject: str = "hello"
    body: str = "Hi Ann.\n"
    unreadable: tuple[str, ...] = ()
    answers: Original | None = None

    def as_bytes(self) -> bytes:
        text = (
            f"From: {self.sender.address}\n"
            f"To: {', '.join(self.recipients)}\n"
            f"Subject: {self.subject}\n"
            f"\n"
            f"{self.body}"
        )

        return text.replace("\n", "\r\n").encode("ascii")

    # ------------------------------------------------------------------------
    def copy_bytes(self) -> bytes:
        """Unlike what is sent, so that a test sees which one was used."""
        return b"X-Kept: yes\r\n" + self.as_bytes()
