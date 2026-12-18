"""The container tier's submission server (#530).

mailctl sends nothing yet (#533 builds it), so these tests send with the
standard library's ``smtplib``, not with mailctl: what they prove is the
server the send code will be tested against. Postfix takes the message on
587 (STARTTLS) or 465 (implicit TLS), checks the login against the tier's
Dovecot, and delivers into that Dovecot over LMTP; each test reads the
mailbox back with IMAPClient.

A login sends only as itself, except on a domain with Alias Sending on (the
container's ``ALIAS_SENDING_DOMAINS``), where it may send as any address on
its own domain. That setting imitates MXroute's per-domain Alias Sending
switch as MXroute documents it, unverified against the real server (#531).

The password is the run's throwaway, read from its 0600 file and handed to
``login`` only; nothing here prints it or puts it in an assertion.
"""

import smtplib
import ssl
import time
import uuid
from collections.abc import Callable
from email.message import EmailMessage

import pytest
from dovecot_support import (
    ALIAS_SENDING_DOMAIN,
    DOMAIN,
    HOST,
    Server,
    new_user,
)
from imapclient import IMAPClient

# How long delivery gets: Postfix queues the message and hands it to
# Dovecot's LMTP in well under a second here.
DELIVERY_TIMEOUT = 15.0

# A domain the server does not serve.
ELSEWHERE = "elsewhere.test"


# ----------------------------------------------------------------------------
def tls(server: Server) -> ssl.SSLContext:
    """A context that trusts the container's certificate and no other."""
    return ssl.create_default_context(cafile=str(server.cert_file))


# ----------------------------------------------------------------------------
def starttls(server: Server) -> smtplib.SMTP:
    """A session on 587, upgraded with STARTTLS."""
    client = smtplib.SMTP(HOST, server.submission_port, timeout=10)
    client.starttls(context=tls(server))

    return client


# ----------------------------------------------------------------------------
def implicit_tls(server: Server) -> smtplib.SMTP:
    """A session on 465, TLS from the first byte."""
    return smtplib.SMTP_SSL(
        HOST, server.submissions_port, context=tls(server), timeout=10
    )


# ----------------------------------------------------------------------------
def message(sender: str, recipient: str) -> EmailMessage:
    """A message whose subject is unique, so a search finds only it."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = f"submission test {uuid.uuid4().hex}"
    msg.set_content("Sent through the container tier's submission server.\n")

    return msg


# ----------------------------------------------------------------------------
def send(
    server: Server,
    login: str,
    msg: EmailMessage,
    connect: Callable[[Server], smtplib.SMTP] = starttls,
) -> None:
    """Log in as ``login`` and send ``msg`` with its own From and To."""
    with connect(server) as client:
        client.login(login, server.password_file.read_text())
        client.send_message(msg)


# ----------------------------------------------------------------------------
def delivered(server: Server, user: str, subject: str) -> bool:
    """Whether ``user``'s INBOX holds a message with ``subject``.

    Polls until delivery has had its time, since Postfix delivers after
    the send returns.
    """
    deadline = time.monotonic() + DELIVERY_TIMEOUT

    while True:
        with IMAPClient(
            HOST, port=server.imap_port, ssl=True, ssl_context=tls(server)
        ) as client:
            client.login(user, server.password_file.read_text())
            client.select_folder("INBOX", readonly=True)

            # The subject is ASCII with no quote in it (``message``).
            if client.search(f'SUBJECT "{subject}"'):
                return True

        if time.monotonic() >= deadline:
            return False

        time.sleep(0.2)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "connect", [starttls, implicit_tls], ids=["587-starttls", "465-tls"]
)
def test_send_is_delivered(dovecot, connect):
    """A message sent as the login lands in the recipient's INBOX.

    Red with Postfix not started (the server never greets on 587, so the
    run's server fixture fails), and red with Postfix's LMTP transport
    pointed anywhere but Dovecot's socket (the message is never delivered).
    """
    sender, recipient = new_user(), new_user()
    msg = message(sender, recipient)

    send(dovecot, sender, msg, connect)

    assert delivered(dovecot, recipient, msg["Subject"])


# ----------------------------------------------------------------------------
def test_send_as_another_address_refused(dovecot):
    """With Alias Sending off, a login may not send as another address.

    Red with ``reject_sender_login_mismatch`` dropped from
    ``smtpd_sender_restrictions`` (the send goes through).
    """
    login, recipient = new_user(), new_user()
    msg = message(f"someone-else@{DOMAIN}", recipient)

    with pytest.raises(smtplib.SMTPRecipientsRefused) as refused:
        send(dovecot, login, msg)

    code, reply = refused.value.recipients[recipient]

    assert code == 553
    assert b"not owned by user" in reply


# ----------------------------------------------------------------------------
def test_send_as_another_address_allowed_with_alias_sending(dovecot):
    """With Alias Sending on, a login may send as any address on its domain.

    The same send as the test above, on the domain whose setting is on.
    Red with ``ALIAS_SENDING_DOMAINS`` left empty (refused, 553).
    """
    login, recipient = new_user(ALIAS_SENDING_DOMAIN), new_user()
    msg = message(f"someone-else@{ALIAS_SENDING_DOMAIN}", recipient)

    send(dovecot, login, msg)

    assert delivered(dovecot, recipient, msg["Subject"])


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "domain", [DOMAIN, ALIAS_SENDING_DOMAIN], ids=["off", "on"]
)
def test_send_as_another_domain_refused(dovecot, domain):
    """No login may send as an address on another domain, setting or not.

    Red where the setting's class permits any sender rather than only its
    own domain (the "on" case goes through).
    """
    login, recipient = new_user(domain), new_user()
    msg = message(f"someone@{ELSEWHERE}", recipient)

    with pytest.raises(smtplib.SMTPRecipientsRefused) as refused:
        send(dovecot, login, msg)

    assert refused.value.recipients[recipient][0] == 553


# ----------------------------------------------------------------------------
def test_send_off_the_container_refused(dovecot):
    """A recipient on a domain the server does not serve is refused at RCPT.

    So nothing is ever queued for the network. Red with ``smtpd_relay_
    restrictions`` permitting an authenticated login (the message is taken).
    """
    login = new_user()
    outside = f"someone@{ELSEWHERE}"

    with pytest.raises(smtplib.SMTPRecipientsRefused) as refused:
        send(dovecot, login, message(login, outside))

    code, reply = refused.value.recipients[outside]

    assert code == 554
    assert b"Relay access denied" in reply


# ----------------------------------------------------------------------------
def test_wrong_password_refused(dovecot):
    """The login is Dovecot's: a wrong password does not authenticate.

    Red with Dovecot's passdb taking any password (``nopassword = yes``).
    """
    with (
        starttls(dovecot) as client,
        pytest.raises(smtplib.SMTPAuthenticationError),
    ):
        client.login(new_user(), "not-the-password")


# ----------------------------------------------------------------------------
def test_no_login_before_tls(dovecot):
    """587 offers no AUTH until STARTTLS, as the tier's IMAP refuses one.

    Red with ``smtpd_tls_auth_only`` off and the submission service's
    ``smtpd_tls_security_level=encrypt`` dropped; either alone keeps AUTH
    hidden until TLS.
    """
    with smtplib.SMTP(HOST, dovecot.submission_port, timeout=10) as client:
        client.ehlo()

        assert not client.has_extn("auth")
        assert client.has_extn("starttls")
