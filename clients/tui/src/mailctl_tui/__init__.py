"""mailctl-tui: a terminal UI that drives mailctl through its API.

It imports nothing from mailctl. It starts the ``mailctl-api`` process and
speaks JSON-RPC 2.0 to it over the process's stdin and stdout, as a client
in any language would (ADR 0008, ADR 0009).
"""

import os

# Textual writes every key and paste, a password among them, to
# ``keys.log`` under TEXTUAL_DEBUG=1, to the file TEXTUAL_LOG names, and to
# another program under TEXTUAL=devtools (#725). It reads the first two as it
# is imported, so they go here, which runs before any module of the package
# can import it.
for _name in ("TEXTUAL", "TEXTUAL_DEBUG", "TEXTUAL_LOG"):
    os.environ.pop(_name, None)
