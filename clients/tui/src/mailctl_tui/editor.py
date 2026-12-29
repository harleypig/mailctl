"""The user's own editor for the text of a reply or a new message (#540 -
reply in the TUI).

``$VISUAL``, else ``$EDITOR``, on a file only the user can read. What the
user wrote outlives every failure: the box keeps its text unless the editor
gives another, and a file that cannot be taken is kept and named.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from textual.app import SuspendNotSupported
from textual.binding import BindingType

from .offer import EMPTY_TEXT, KEPT_FILE, bindings
from .popup import Popup
from .replybox import ReplyText
from .text import one_line

if TYPE_CHECKING:
    from .replyform import WriteScreen

__all__ = [
    "HOW_TO_SET",
    "EmptyTextScreen",
    "KeptFileScreen",
    "command",
    "edit",
]

HOW_TO_SET = "set $VISUAL or $EDITOR to your editor first."

# One that comes back sooner and changed nothing has a window of its own.
# TODO: #601 - editor_quick (advanced): seconds
QUICK = 1.0


class EmptyTextScreen(Popup):
    """Asked before an empty file takes the place of the text."""

    SCREEN = EMPTY_TEXT
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(EMPTY_TEXT)]
    CLOSE = "Keep the text  Esc"

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__(
            "Use the empty text?",
            [
                (
                    "empty-came",
                    "Your editor left nothing in the file. Ctrl+Z would "
                    "still bring the text back.",
                )
            ],
            (("empty", "Use it  y"),),
        )

    # ------------------------------------------------------------------------
    def action_empty(self) -> None:
        self.dismiss("empty")


class KeptFileScreen(Popup):
    """Where a file the form did not take is, whole: the row at the foot of
    the screen is too short for it and goes at the next key."""

    SCREEN = KEPT_FILE
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(KEPT_FILE)]

    # ------------------------------------------------------------------------
    def __init__(self, why: str, path: Path):
        super().__init__(
            "Edit in your editor",
            [
                ("kept-why", f"{why} The text here is unchanged."),
                ("kept-file", "What your editor left is kept in this file:"),
                ("kept-path", one_line(str(path))),
            ],
        )


# ----------------------------------------------------------------------------
def command() -> str:
    """The user's editor; empty where neither variable names one."""
    for name in ("VISUAL", "EDITOR"):
        if value := os.environ.get(name, "").strip():
            return value

    return ""


# ----------------------------------------------------------------------------
def edit(form: WriteScreen) -> None:
    """Give the terminal to the user's editor on ``form``'s text, and take
    what it leaves. Nothing else runs meanwhile, mailctl included, which is
    asked for nothing."""
    box = form.query_one(ReplyText)
    before = box.written
    named = command()

    try:
        words = shlex.split(named)

    except ValueError as exc:
        form.show_status(f"Can't start {one_line(named)}: {exc}.", True)

        return

    # mkdtemp's directory is the user's alone.
    folder = Path(tempfile.mkdtemp(prefix=form.KIND.folder))
    path = folder / form.KIND.file
    kept = False

    try:
        with open(
            path,
            "w",
            encoding="utf-8",
            errors="surrogatepass",
            newline="",
            opener=lambda name, flags: os.open(name, flags, 0o600),
        ) as file:
            file.write(before)

        kept = run(form, box, before, [*words, str(path)], path)

    except OSError as exc:
        form.show_status(
            f"Can't write the file for your editor: {exc.strerror}.", True
        )

    finally:
        if not kept:
            shutil.rmtree(folder, ignore_errors=True)

    box.focus(scroll_visible=False)


# ----------------------------------------------------------------------------
def run(
    form: WriteScreen,
    box: ReplyText,
    before: str,
    words: list[str],
    path: Path,
) -> bool:
    """Run the editor and act on how it ended; True where its file is to
    be kept."""
    began = time.monotonic()
    ended: subprocess.CompletedProcess | None = None
    failure = ""

    try:
        with form.app.suspend(), ignoring_interrupt():
            try:
                ended = subprocess.run(words, check=False)

            except OSError as exc:
                failure = exc.strerror or type(exc).__name__

    except SuspendNotSupported:
        failure = "this terminal can't be given to it"

    if ended is None:
        form.show_status(f"Can't start {one_line(words[0])}: {failure}.", True)

        return False

    try:
        left = path.read_bytes()

    except FileNotFoundError:
        form.show_status(
            "Your editor left no file; the text is unchanged.", True
        )

        return False

    except OSError as exc:
        form.app.push_screen(
            KeptFileScreen(f"The file can't be read: {exc.strerror}.", path)
        )

        return True

    # Many editors add one newline at the end.
    was = before.encode("utf-8", "surrogatepass")
    same = left in (was, was + b"\n")

    if ended.returncode != 0:
        if same:
            form.show_status(
                "Your editor ended with an error; the text is unchanged.",
                True,
            )

            return False

        form.app.push_screen(
            KeptFileScreen("Your editor ended with an error.", path)
        )

        return True

    if same:
        # An empty box left empty: nothing to say.
        if before.strip() and time.monotonic() - began < QUICK:
            form.show_status(
                "Tell an editor with its own window to wait: code --wait.",
                True,
            )

        return False

    try:
        text = left.decode("utf-8")

    except UnicodeDecodeError:
        form.app.push_screen(
            KeptFileScreen("The file is not UTF-8 text.", path)
        )

        return True

    if not text.strip():
        # Blank before too: nothing to lose, and nothing to say.
        if not before.strip():
            return False

        def answered(answer: str | None) -> None:
            if answer is not None:
                box.put("")

        form.app.push_screen(EmptyTextScreen(), answered)

        return False

    box.put(text)
    form.show_status("Took the text from your editor.")

    return False


# ----------------------------------------------------------------------------
@contextlib.contextmanager
def ignoring_interrupt():
    """Ctrl+C ends nothing here while the editor has the terminal; mailctl,
    in a session of its own, does not get it. A handler, since a
    signal ignored would be ignored by the editor too."""
    before = signal.signal(signal.SIGINT, lambda *_args: None)

    try:
        yield

    finally:
        signal.signal(signal.SIGINT, before)
