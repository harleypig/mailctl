"""Writing a file another process may be reading.

Not a test module. The doubles that stand in for a server keep their state
in a JSON file that the test and the double's process both read and write.
Both trees' tests use this; the TUI's put this directory on their path.
"""

import json
import os
from pathlib import Path


# ----------------------------------------------------------------------------
def write_whole(path: Path, document: dict) -> None:
    """Write ``document`` to ``path`` as JSON, whole: a file rewritten in
    place is empty, then partial, while it is written, and a read of it then
    fails to parse (#701, #705). The file it is staged in is named for the
    process, so two writing at once do not share one."""
    staged = path.with_name(f"{path.name}.{os.getpid()}")
    staged.write_text(json.dumps(document), encoding="utf-8")
    os.replace(staged, path)
