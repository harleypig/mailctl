"""#589: the installed TUI asks for the password, on each route.

A use case in #421's shape: one test, run once per route by the
``installed`` fixture, that walks #589's table in order and stops at the
first step that does not match. The TUI's own suite runs headless against
a stand-in; this is the installed ``mailctl-tui`` on a real terminal
(``terminal.py``), its own ``mailctl-api`` behind it, logging in to the
test server.

1. With no password configured (``mail_config``'s ``no_password``), the
   TUI starts and asks for one, naming the account. What is typed shows as
   one dot a character.
2. A wrong password is refused: the prompt closes, no folder is listed,
   and it asks again with the field empty.
3. The right one opens Mail: the folder tree lists INBOX, and the list
   shows the message the oracle put there, so it is this account's mail.
4. ``q`` quits with status 0 and the terminal is as it was: its line
   settings are the same, and every mode the TUI switched on (its own
   screen, the hidden cursor, mouse reports, pasted-text marks) is off.
   On Docker the line settings are the ``docker`` client's to put back.

Neither password may show at any point: ``terminal.py`` looks for any six
characters in a row of either, on the screen and in the raw output, after
every read. The wrong one is random too, so nothing matches by chance.

The account has an active filter set, as a real one does. Without one the
TUI opens a popup over Mail saying so, which is not this test's subject.

The waits are for what the screen shows, never for it to stop changing:
the TUI reads the folders again by itself every minute.

**Whether the second prompt says the password was refused is not checked
here**, because it does not always say so. The TUI has more than one
request waiting on the login, and the next one's prompt can open before the
refusal of the first is noted; it then opens as if nothing had been typed.
On a loaded machine that was 8 runs of 12. The TUI's own suite
checks the words where one request waits.

Also not covered: a password from a file or a command, which the TUI never
asks for, and Escape at the prompt; the TUI's own suite has both.

Red under: a server that takes any password (step 2 lists the folder); a
TUI that sends something other than what was typed (step 3 is refused); a
field that is not masked (step 1 shows no dots, and the password shows);
and a TUI that leaves a terminal mode on (step 4). Each was seen red on
each route.
"""

import secrets

import pytest
from scenario_oracle import Oracle
from terminal import FRESH_MODES, Screen

pytestmark = pytest.mark.e2e

DOT = "•"
SUBJECT = "the message in the inbox"
MESSAGE = (
    "From: alice@example.org\r\n"
    "To: someone@example.test\r\n"
    f"Subject: {SUBJECT}\r\n"
    "\r\n"
    "body\r\n"
).encode()
FILTERS = """# rule:[keep]
if header :contains "subject" "receipt"
{
\tkeep;
}
"""


# ----------------------------------------------------------------------------
def lists_inbox(screen: Screen) -> bool:
    """INBOX in the folder tree, the column left of the first line drawn
    down the screen. The status line names the open folder as well, and
    has no such line."""
    return any(
        line.partition("│")[0].split()[:1] == ["INBOX"]
        for line in screen.lines()
        if "│" in line
    )


# ----------------------------------------------------------------------------
def test_tui_password(installed, mail_config, dovecot, monkeypatch):
    # sievelib's STARTTLS trusts only the default store, so the oracle's
    # process is pointed at the test server's certificate.
    monkeypatch.setenv("SSL_CERT_FILE", str(dovecot.cert_file))

    config = mail_config("no_password")
    oracle = Oracle(dovecot, config.user)

    with oracle.imap() as client:
        client.append("INBOX", MESSAGE)

    with oracle.sieve() as client:
        assert client.putscript("mine", FILTERS), "PUTSCRIPT refused"
        assert client.setactive("mine"), "SETACTIVE refused"

    right = dovecot.password_file.read_text()
    wrong = secrets.token_urlsafe(24)

    def asks(screen: Screen) -> bool:
        return f"Password for {config.user}:" in screen.text()

    def dots(screen: Screen) -> int:
        return screen.text().count(DOT)

    with installed.on_terminal(
        "mailctl-tui", config=config, never=(right, wrong)
    ) as tui:
        before = tui.settings()

        # 1. It asks, and shows a dot for each character typed.
        tui.wait_for("the password prompt", asks)

        assert not lists_inbox(tui.screen), "INBOX before any password"
        assert dots(tui.screen) == 0

        tui.type(wrong)
        tui.wait_for(
            "a dot for each character of the wrong password",
            lambda screen: dots(screen) == len(wrong) or tui.leaked,
        )

        assert not tui.leaked, "the password field shows what is typed"

        # 2. The wrong password is refused, and it asks again. The prompt
        # just answered is seen to close first, so the one waited for next
        # is a new one, opened after the server's answer.
        # TODO: check that it says the password was refused, once the TUI
        # always does (see the docstring).
        tui.type("\r")
        tui.wait_for("the prompt closing", lambda screen: not asks(screen))
        tui.wait_for(
            "an answer to the wrong password",
            lambda screen: asks(screen) or lists_inbox(screen),
        )

        assert not lists_inbox(tui.screen), "the wrong password was accepted"
        assert dots(tui.screen) == 0, "the field still holds a password"

        # 3. The right one is accepted, and the default folder is listed.
        tui.type(right)
        tui.wait_for(
            "a dot for each character of the right password",
            lambda screen: dots(screen) == len(right) or tui.leaked,
        )
        tui.type("\r")
        tui.wait_for("the prompt closing", lambda screen: not asks(screen))
        tui.wait_for(
            "an answer to the right password",
            lambda screen: asks(screen) or lists_inbox(screen),
        )

        assert not asks(tui.screen), "the right password was refused"

        tui.wait_for(
            "the message in INBOX", lambda screen: SUBJECT in screen.text()
        )

        # 4. It quits, and the terminal is as it was.
        tui.type("q")

        assert tui.wait_for_exit() == 0
        assert tui.settings() == before, "the line settings changed"
        assert tui.screen.modes == FRESH_MODES

        # A bool, never the value: an assertion prints what it compares.
        assert not tui.leaked, "a password reached the terminal"
