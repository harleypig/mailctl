"""``--shard K/N``, which CI runs this suite through (#641): a test that no
shard ran would be a test CI had silently stopped running."""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
FILES = ("test_radio.py", "test_real_api.py", "test_wording.py")


def collect(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "--collect-only", "-q"),
            *("-p", "no:cacheprovider", *args),
            *(str(HERE / name) for name in FILES),
        ],
        cwd=HERE.parent,
        capture_output=True,
        text=True,
        check=False,
    )


def collected(*args: str) -> list[str]:
    done = collect(*args)
    assert done.returncode == 0, done.stdout + done.stderr

    return [line for line in done.stdout.splitlines() if "::" in line]


def test_the_shards_together_are_the_whole_suite_once():
    # Red if a shard drops a test or two shards run the same one.
    whole = collected()
    shards = [collected("--shard", f"{k}/3") for k in (1, 2, 3)]

    assert len(whole) > 3
    assert sorted(t for part in shards for t in part) == sorted(whole)
    assert max(map(len, shards)) - min(map(len, shards)) <= 1


@pytest.mark.parametrize("shard", ["0/4", "5/4", "1/0", "1", "one/4"])
def test_a_shard_that_does_not_exist_is_refused(shard):
    # Red if it ran some other part, or nothing, and passed.
    done = collect("--shard", shard)

    assert done.returncode == pytest.ExitCode.USAGE_ERROR
    assert "--shard takes K/N" in done.stderr
