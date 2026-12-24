"""The writer the doubles' state files go through."""

import json
from pathlib import Path

from shared.whole_file import write_whole


# ----------------------------------------------------------------------------
def test_a_reader_never_sees_a_file_half_written(tmp_path, monkeypatch):
    """Read at every step of the write, the file holds the old document or
    the new one. Break: write ``path`` in place, and a read during it finds
    the file empty."""
    path = tmp_path / "state.json"
    write_whole(path, {"n": 1})
    seen = []

    def by_steps(self, text, encoding=None):
        """``write_text``, the file read as soon as it is opened."""
        with self.open("w", encoding=encoding) as out:
            seen.append(path.read_text(encoding="utf-8"))
            out.write(text)

    monkeypatch.setattr(Path, "write_text", by_steps)
    write_whole(path, {"n": 2})

    assert [json.loads(text) for text in seen] == [{"n": 1}]
    assert json.loads(path.read_text(encoding="utf-8")) == {"n": 2}
    assert list(tmp_path.iterdir()) == [path]
