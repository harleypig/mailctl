"""The folder tree read again by itself while the TUI is open, so its
counts say where new mail went (#600).

It goes a while after the folders were last read, whoever read them, once
Mail is the screen up, mailctl has nothing else to do, and the user has
been still for a moment. Anything the user does that needs mailctl, or that
covers Mail, cancels it, and its answer is then never drawn. It says
nothing while it runs, and one that failed is said on the status line only.

**It never sends again a login that was not accepted** (:mod:`.retry`), and
never opens the password box: mailctl asking for a password is declined.
"""

import time
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from . import render, retry
from .client import ApiError, ApiGone, Call
from .wait import Stopped, Wait, halted_words

if TYPE_CHECKING:
    from .app import MailctlApp
    from .screens import MailScreen

__all__ = ["COUNTS_REFUSED", "QUIET", "Refresher"]

# The seconds without a key, click or wheel turn before a refresh is sent.
# TODO: #601 - refresh_quiet (advanced): seconds
QUIET = 3.0

# The seconds between looks at whether mailctl is free, while a refresh is
# due and only that holds it up.
POLL = 0.5

# The least a timer is set for.
SLACK = 0.01

# What the request does, which also tells it from every other one.
DOING = "Refreshing the folders"

# The refusals of ``folder.list``'s counts that leave the folders to read
# without them: a provider that cannot count, or a server that cannot
# count every folder in one request.
COUNTS_REFUSED = ("unsupported", "server_capability_missing")

# The clock the waits go by, and the time of day; a test puts its own here.
monotonic: Callable[[], float] = time.monotonic
now: Callable[[], datetime] = datetime.now

# How the words start for a login not accepted, by why (:mod:`.retry`). One
# lost part way, or that could not be sent, was not refused.
LOGIN = {retry.REFUSED: "Login refused", retry.DECLINED: "Login needed"}
LOGIN_FAILED = "Login failed"
NO_CONNECTION = "No connection"


class Refresher:
    """When the folders are next read by themselves, the read under way,
    and what the status line says of the last one."""

    # ------------------------------------------------------------------------
    def __init__(self, app: "MailctlApp", every: int | str):
        self.app = app
        # The seconds between two reads; None for never.
        self.every = None if isinstance(every, str) else float(every)
        # When the next is due; None until the folders have been read.
        self.due: float | None = None
        # When the user last did something, and whether a mouse button is
        # held down.
        self.acted_at = monotonic()
        self.held = False
        # The read under way, and the request last sent for one.
        self.wait: Wait | None = None
        self.call: Call | None = None
        # When the folders shown were read, whether the last read of them
        # failed, and whether the server gives no counts.
        self.read_at: datetime | None = None
        self.failed = False
        self.uncounted = False
        # TLS with the mail server failed before a login, which is not for
        # a program to try again; until that server answers something.
        self.insecure = False
        self.said = ""
        self.timer = None

    # ------------------------------------------------------------------------
    @property
    def mail(self) -> "MailScreen | None":
        return self.app.mail_screen()

    # ------------------------------------------------------------------------
    @property
    def login(self) -> str:
        """Why a login was not accepted, where none has worked since."""
        retries = self.app.retries

        return "" if retries.may_repeat(retry.MAIL) else retries.why

    # ------------------------------------------------------------------------
    @property
    def halted(self) -> bool:
        """Whether only the user may have the folders read again."""
        return bool(self.login) or self.insecure

    # ########################################################################
    # When
    # ########################################################################

    # ------------------------------------------------------------------------
    def arm(self) -> None:
        """Set the timer for when the next refresh may go."""
        self.stop()

        if self.every is None or self.due is None or self.wait is not None:
            return

        at = max(self.due, self.acted_at + QUIET)
        self.set_timer(at - monotonic())

    # ------------------------------------------------------------------------
    def set_timer(self, seconds: float) -> None:
        if self.app.is_running and not self.app.quitting:
            self.timer = self.app.set_timer(max(SLACK, seconds), self.turn)

    # ------------------------------------------------------------------------
    def stop(self) -> None:
        if self.timer is not None:
            self.timer.stop()
            self.timer = None

    # ------------------------------------------------------------------------
    def turn(self) -> None:
        """The timer is up: refresh, or wait for what holds it up. Coming
        back to Mail, letting the button go, and a login that works each
        set the timer again; for mailctl to be free, it looks again soon."""
        self.stop()

        if self.every is None or self.due is None or self.wait is not None:
            return

        if max(self.due, self.acted_at + QUIET) - monotonic() > SLACK:
            self.arm()

        elif self.held or self.halted or not self.on_mail():
            return

        elif self.others_wait():
            self.set_timer(POLL)

        else:
            self.wait = Wait("folder.list", DOING)
            self.app.run_worker(self.run(self.wait), group="refresh")

    # ------------------------------------------------------------------------
    def on_mail(self) -> bool:
        """Whether Mail is the screen up, with nothing over it."""
        return self.mail is not None and self.app.screen is self.mail

    # ------------------------------------------------------------------------
    def others_wait(self) -> bool:
        """Whether anything else has been asked of mailctl, or is about to
        be."""
        app, mail = self.app, self.mail

        return (
            not app.started
            or app.stopped is not None
            or bool(app.client.outstanding)
            or bool(app.retries.waits)
            or (mail is not None and (mail.busy or mail.reading))
        )

    # ------------------------------------------------------------------------
    def acted(self, held: bool | None = None) -> None:
        """The user pressed a key, clicked, or turned the wheel; ``held``,
        whether a mouse button is now down, where that changed."""
        self.acted_at = monotonic()

        if held is not None:
            self.held = held

        if self.timer is None:
            self.arm()

    # ------------------------------------------------------------------------
    def due_now(self) -> None:
        """A folder has been opened, whose count is wanted soon."""
        if self.due is not None:
            self.due = monotonic()
            self.arm()

    # ------------------------------------------------------------------------
    def give_way(self) -> None:
        """Something else comes first: cancel the refresh under way. It is
        due again once the user has been still for a moment."""
        if self.wait is not None:
            wait, self.wait = self.wait, None
            self.app.retries.end(wait, Stopped())
            self.acted_at = monotonic()
            self.arm()

    # ########################################################################
    # What mailctl is asked and answers
    # ########################################################################

    # ------------------------------------------------------------------------
    def sending(self, call: Call) -> None:
        """``call`` is about to be sent: the refresh's own, or one that
        comes before it."""
        if call.doing == DOING:
            self.call = call

        else:
            self.give_way()

    # ------------------------------------------------------------------------
    def answered(self, call: Call, answer: object) -> None:
        """mailctl has answered something, which may have been a login."""
        if retry.mail_answered(call, answer):
            self.insecure = False

        self.restate()

        if self.timer is None and not self.halted:
            self.arm()

    # ------------------------------------------------------------------------
    def asked_for(self, request: object) -> bool:
        """Whether the password mailctl wants is for a refresh, one since
        cancelled included."""
        return self.call is not None and request == self.call.ident

    # ------------------------------------------------------------------------
    async def run(self, wait: Wait) -> None:
        """One refresh, a failed connection's retries included."""
        try:
            document = await self.read(wait)

        except Stopped:
            return

        except ApiGone:
            # The app says so on a screen of its own.
            self.wait = None

            return

        except ApiError as exc:
            if self.wait is wait:
                self.wait = None
                self.unread(exc)
                self.say_halted(exc)

            return

        if self.wait is not wait:
            return

        if not self.on_mail() or (mail := self.mail) is None:
            self.give_way()

            return

        self.wait = None
        self.was_read()
        mail.show_refreshed(document if isinstance(document, dict) else {})

    # ------------------------------------------------------------------------
    async def read(self, wait: Wait) -> object:
        app = self.app

        while True:
            params = self.params()

            try:
                return await app.retries.run(
                    wait,
                    lambda params=params: app.send_once(wait, params, None),
                    lambda: None,
                )

            except ApiError as exc:
                if not self.no_counts(exc):
                    raise

    # ------------------------------------------------------------------------
    def params(self) -> dict | None:
        """What the folders are asked for with: their counts, unless the
        server has said that it gives none."""
        return None if self.uncounted else {"counts": True}

    # ------------------------------------------------------------------------
    def no_counts(self, exc: ApiError) -> bool:
        """Whether ``exc`` refused the counts alone, which are then not
        asked for again in this run."""
        if self.uncounted or render.error_code(exc) not in COUNTS_REFUSED:
            return False

        self.uncounted = True

        return True

    # ------------------------------------------------------------------------
    def was_read(self) -> None:
        """The folders have been read, by whoever asked: the next refresh
        is a whole interval from now."""
        self.read_at = now()
        self.failed = False
        self.put_off()

    # ------------------------------------------------------------------------
    def unread(self, exc: ApiError | ApiGone) -> None:
        """A read of the folders failed, by whoever asked."""
        if self.read_at is None or isinstance(exc, ApiGone):
            return

        self.insecure = self.insecure or retry.tls_unsafe(exc)
        # What stops the refreshes has words of its own.
        self.failed = self.failed or not (
            exc.halted or self.insecure or retry.login_unaccepted(exc)
        )
        self.put_off()

    # ------------------------------------------------------------------------
    def put_off(self) -> None:
        if self.every is not None:
            self.due = monotonic() + self.every

        self.arm()
        self.restate()

    # ########################################################################
    # What is said of it
    # ########################################################################

    # ------------------------------------------------------------------------
    def read_when(self) -> str:
        """When what the tree shows was read: the time, or the date where
        that was another day."""
        if self.read_at is None:
            return ""

        return render.short_date(self.read_at.isoformat(), now())

    # ------------------------------------------------------------------------
    def halted_by(self) -> str:
        """How the words start for what stopped the refreshes."""
        if not self.login:
            return NO_CONNECTION

        return LOGIN.get(self.login, LOGIN_FAILED)

    # ------------------------------------------------------------------------
    def what(self) -> str:
        return "folders" if self.uncounted else "counts"

    # ------------------------------------------------------------------------
    def same_password(self) -> bool:
        """Whether Ctrl+R would only send again a password that cannot log
        in, mailctl having read it as it started, so that no words may name
        it (#529)."""
        return not self.app.asked_password and self.login in (
            retry.REFUSED,
            retry.UNSENDABLE,
        )

    # ------------------------------------------------------------------------
    def words(self) -> str:
        """What the status line says of a tree that may be out of date;
        empty while it is refreshed as it should be."""
        if self.every is None or self.read_at is None:
            return ""

        if self.same_password():
            return (
                f"{self.halted_by()}; {self.what()} from {self.read_when()}."
            )

        if self.halted:
            return f"{self.halted_by()}; Ctrl+R tries again."

        if self.failed:
            what = self.what().capitalize()

            return f"{what} from {self.read_when()}; retrying."

        return ""

    # ------------------------------------------------------------------------
    def say_halted(self, exc: ApiError) -> None:
        """On the tip row, once, what stopped the refreshes, where it was
        the refresh's own; another request's has had its popup or prompt."""
        if exc.halted or not self.halted or (mail := self.mail) is None:
            return

        mail.show_status(
            halted_words("", self.login, "Ctrl+R", False)
            if self.same_password()
            else (
                f"{self.halted_by()}; {self.what()} are from "
                f"{self.read_when()}. Ctrl+R retries."
            ),
            attention=True,
        )

    # ------------------------------------------------------------------------
    def restate(self) -> None:
        """The status line again, where its words have changed."""
        words = self.words()

        if words != self.said and (mail := self.mail) is not None:
            self.said = words
            mail.restate()
