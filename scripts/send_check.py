"""Send one test message from an address you choose, and print the server's
answer (#531 - may a login send as an alias).

mailctl logs in as the mailbox in its own config and sends one short message
whose sender, in the envelope and in the From header, is the address given.
A refusal is an answer, so it exits 0.

Run it from the repository with the Python mailctl is installed in:

    .venv/bin/python scripts/send_check.py \\
      --from alias@example.com --to you@example.net --label "send 2"

Exit status: 0 the server answered, accepted or refused; 1 no answer (not
confirmed, no config, no connection, login refused, interrupted, or the
answer was lost); 2 a bad command line.
"""

import argparse
import io
import sys
from datetime import datetime
from email.utils import make_msgid
from typing import NoReturn

from mailctl import MailctlError, engine
from mailctl.cli import configure
from mailctl.components.smtp.client import (
    CONTENT,
    RECIPIENTS,
    SENDER,
    SmtpRefusedError,
)
from mailctl.config import Config
from mailctl.engine import Session
from mailctl.json_output import option_names, rejection
from mailctl.utilities.compose import (
    Address,
    OutgoingMessage,
    one_line,
    read_addresses,
)
from mailctl.utilities.send import SendPlan, execute_send, plan_send

# What the core raises when the server took the login and then said no.
REFUSALS = {"sender_refused", "recipients_refused", "send_refused"}

STEPS = {SENDER: "sender", RECIPIENTS: "recipient", CONTENT: "text"}


class Parser(argparse.ArgumentParser):
    """argparse quotes a word it cannot use, which may be a password."""

    def error(self, message: str) -> NoReturn:
        super().error(rejection(message, known=option_names(self))[0])


# ----------------------------------------------------------------------------
def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = Parser(
        description="Send one test message from an address you choose, and "
        "print the server's answer. The login is the mailbox in mailctl's "
        "own config.",
        epilog="A refusal by the server is a result, and exits 0. The result "
        "names your addresses, and the server's words may hold your IP "
        "address: read the Server line, and shorten or remove them, before "
        "posting it in public.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--from",
        dest="sender",
        metavar="ADDRESS",
        required=True,
        help="the address to send from",
    )
    parser.add_argument(
        "--to",
        metavar="ADDRESS",
        required=True,
        help="an address at another provider, whose mail you can read",
    )
    parser.add_argument(
        "--label",
        metavar="TEXT",
        required=True,
        help='what to call this send in its subject, such as "send 2"',
    )
    parser.add_argument(
        "--env-file",
        metavar="PATH",
        help="read mailctl's settings from this env file, as mailctl does",
    )
    parser.add_argument(
        "--yes", action="store_true", help="send without asking first"
    )
    args = parser.parse_args(argv)

    for flag, name in (("--from", "sender"), ("--to", "to")):
        address = one_address(getattr(args, name))

        if address is None:
            parser.exit(2, f"send_check: {flag} takes one mail address\n")

        setattr(args, name, address)

    args.label = one_line(args.label)

    if not args.label:
        parser.exit(2, "send_check: --label is empty\n")

    if not args.yes and not sys.stdin.isatty():
        parser.exit(2, "send_check: no terminal to ask on; pass --yes\n")

    return args


# ----------------------------------------------------------------------------
def one_address(text: str) -> Address | None:
    readable, unreadable = read_addresses(text)

    return readable[0] if len(readable) == 1 and not unreadable else None


# ----------------------------------------------------------------------------
def build(args: argparse.Namespace) -> OutgoingMessage:
    return OutgoingMessage(
        sender=args.sender,
        to=(args.to,),
        subject=f"mailctl send check: {args.label}",
        body=f"A test message from mailctl's send check: {args.label}.\n",
        message_id=make_msgid(domain=args.sender.address.rpartition("@")[2]),
        date=datetime.now().astimezone(),
    )


# ----------------------------------------------------------------------------
def confirmed() -> bool:
    try:
        return input("Send it? [y/N] ").strip().lower() in ("y", "yes")

    except EOFError:
        print()

        return False


# ----------------------------------------------------------------------------
def refusal(exc: MailctlError) -> str:
    """The server's refusal, and where in the send it came: an answer about
    the sender may be held back until the recipient is named."""
    cause = exc.__cause__
    step = (
        f" at the {STEPS[cause.step]} step"
        if isinstance(cause, SmtpRefusedError)
        else ""
    )

    return (
        f"refused{step} [{exc.code}]: "
        f"{exc.fields['status']} {exc.fields['reply']}"
    )


# ----------------------------------------------------------------------------
def send(session: Session, config: Config, plan: SendPlan, label: str) -> int:
    """Send ``plan`` and print the result, before the connection closes."""
    try:
        print("Sending...", flush=True)
        answer = f"accepted: {execute_send(session, plan).answer}"

    except KeyboardInterrupt:
        print(
            "\nInterrupted. The message may have been sent: look for it "
            "before sending it again.",
            flush=True,
        )

        return 1

    except MailctlError as exc:
        if exc.code not in REFUSALS:
            return failed(exc)

        answer = refusal(exc)

    print(
        f"\nResult of {label}:\n"
        f"  Login:  {config.user}\n"
        f"  From:   {plan.sender}\n"
        f"  Server: {answer}",
        flush=True,
    )

    return 0


# ----------------------------------------------------------------------------
def failed(exc: MailctlError) -> int:
    print(f"send_check: {exc}", file=sys.stderr)

    return 1


# ----------------------------------------------------------------------------
def check(args: argparse.Namespace) -> int:
    status = None

    try:
        config = configure(args)
        config.require("smtp_host" if config.smtp_host else "host", "user")
        message = build(args)

        # Neither half that reads or changes the mailbox may connect.
        with engine.connect(config, rules=False, mail=False) as session:
            plan = plan_send(session, message)

            print(
                f"About to send one message:\n"
                f"  Login:   {config.user}\n"
                f"  From:    {message.sender}\n"
                f"  To:      {', '.join(plan.recipients)}\n"
                f"  Subject: {message.subject}"
            )

            if not args.yes and not confirmed():
                print("Nothing was sent.")

                return 1

            # Log in first, so an interruption until then, at the password
            # prompt above all, is known to have sent nothing.
            session.transport.send_noop()

            # Set before the send: from here on, only ``send`` may say
            # whether anything went.
            status = 1
            status = send(session, config, plan, args.label)

    except KeyboardInterrupt:
        if status is None:
            print("\nNothing was sent.")

    return 1 if status is None else status


# ----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    # A server's words may hold what the terminal cannot show, and failing
    # to print them would lose the answer to a message already sent.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")

    args = parse(argv)

    try:
        return check(args)

    except MailctlError as exc:
        return failed(exc)


if __name__ == "__main__":
    sys.exit(main())
