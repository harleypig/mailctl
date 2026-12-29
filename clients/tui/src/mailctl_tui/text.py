"""Text from the server, made safe to put on a terminal.

A filter's name, a header value, and a server's alert are the server's
words, or whoever wrote the mail's. Textual draws them through Rich, so
they are handed over as ``Text`` and never as markup, and every control
character and bidi override is shown as its escape rather than sent to the
terminal, as the CLI does.
"""

import re

__all__ = [
    "UNSAFE_IN_BLOCK",
    "block",
    "every_mark",
    "in_quotes",
    "one_line",
]

# Beside the control characters: what changes the order text is read in,
# and what has no width, so that two values could look alike. U+200C and
# U+200D stay, since they shape letters and join emoji (``every_mark``).
UNSAFE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u202a-\u202e\u2060"
    r"\u2066-\u2069\ufeff\ud800-\udfff]"
)
JOINERS = re.compile(r"[\u200c\u200d]")

# A block keeps its lines and tabs; a lone carriage return would let a
# line overprint the one before it, so it is escaped like the rest. The
# marks ``one_line`` escapes are ordinary in a body, and stay.
UNSAFE_IN_BLOCK = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069"
    r"\ud800-\udfff]|\r(?!\n)"
)


# ----------------------------------------------------------------------------
def _escape(match: re.Match) -> str:
    code = ord(match.group())

    return f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}"


# ----------------------------------------------------------------------------
def one_line(value: str) -> str:
    """``value`` on one line: whitespace runs, newlines included, become
    one space, so it cannot forge a row; the rest is escaped."""
    return UNSAFE.sub(_escape, " ".join(value.split()))


# ----------------------------------------------------------------------------
def every_mark(value: str) -> str:
    """``one_line`` of text that could not be read as an address, its
    joiners escaped too, since one may be why."""
    return JOINERS.sub(_escape, one_line(value))


# ----------------------------------------------------------------------------
def block(value: str) -> str:
    """``value`` with its lines kept, as a message body is shown: newlines
    and tabs pass, every other control character is escaped, and a line
    break written as CRLF becomes a newline."""
    return UNSAFE_IN_BLOCK.sub(_escape, value).replace("\r\n", "\n")


# ----------------------------------------------------------------------------
def in_quotes(value: object) -> str:
    """A value in double quotes, so a space at either end shows (D10)."""
    return f'"{one_line(str(value))}"'
