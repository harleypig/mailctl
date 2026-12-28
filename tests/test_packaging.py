"""A built wheel holds the whole package and runs (#229).

An editable install, which the suite and CI both run under, reads the
package from the checkout, so a wheel missing a subpackage passes every
other test. This builds a wheel from a copy of the source with the declared
build backend, unpacks it, and runs it with nothing from the checkout on
the path.

What a wheel reports is checked against ``pyproject.toml``, the one place
the version is written, and not against ``mailctl.__version__``: under an
editable install that attribute is the version recorded when the install
was made, so a checkout installed before a release bump failed both wheel
tests with a correct wheel (#497). The stale install is named instead by
its own test, below, with the command that fixes it.
"""

import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

import imapclient
import pytest
import sievelib

import mailctl


# ----------------------------------------------------------------------------
def _directory(module: ModuleType) -> Path:
    assert module.__file__ is not None
    return Path(module.__file__).resolve().parent


ROOT = Path(__file__).resolve().parent.parent
PACKAGE = _directory(mailctl)

with (ROOT / "pyproject.toml").open("rb") as _pyproject:
    VERSION = tomllib.load(_pyproject)["project"]["version"]

# What both failures below tell a developer to run: the editable install
# with the dev extra, which re-records the version and brings in setuptools.
REINSTALL = "uv pip install -e '.[dev]'"


# ----------------------------------------------------------------------------
def _packages(top: Path) -> set[str]:
    return {
        ".".join(init.parent.relative_to(top.parent).parts)
        for init in top.rglob("__init__.py")
    }


# ----------------------------------------------------------------------------
def _build_wheel(tmp_path: Path) -> Path:
    # setuptools is the dev extra's, added after 0.11.0 (#229), so an
    # install older than that has none and the build below cannot start.
    # Said here, because the build's own ModuleNotFoundError is in a
    # subprocess's stderr that a bare check=True never shows.
    if importlib.util.find_spec("setuptools") is None:
        pytest.fail(
            "setuptools is not installed, and these tests build a wheel"
            f" with it. The dev extra provides it: run {REINSTALL}."
        )

    # A copy, because the backend writes build/ and *.egg-info beside the
    # source it is given.
    source = tmp_path / "source"
    source.mkdir()
    shutil.copy(ROOT / "pyproject.toml", source)
    shutil.copy(ROOT / "README.md", source)
    shutil.copytree(
        PACKAGE,
        source / "mailctl",
        ignore=shutil.ignore_patterns("__pycache__"),
    )

    dist = tmp_path / "dist"
    dist.mkdir()

    built = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from setuptools import build_meta;"
            " build_meta.build_wheel(sys.argv[1])",
            str(dist),
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
    )

    assert built.returncode == 0, built.stderr

    (wheel,) = dist.glob("mailctl-*.whl")
    return wheel


# ----------------------------------------------------------------------------
def test_wheel_holds_every_package_and_runs(tmp_path):
    wheel = _build_wheel(tmp_path)

    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(tmp_path / "installed")

    installed = tmp_path / "installed"

    assert _packages(installed / "mailctl") == _packages(PACKAGE)

    # -S skips site-packages and the .pth file the editable install left
    # there, so mailctl can come only from the wheel. The two runtime
    # dependencies are put back by hand, after it.
    dependencies = {
        str(_directory(module).parent) for module in (imapclient, sievelib)
    }
    path = os.pathsep.join([str(installed), *sorted(dependencies)])

    result = subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            "import sys, mailctl, mailctl.cli;"
            " print(mailctl.__file__);"
            " sys.exit(mailctl.cli.main(['--version']))",
        ],
        cwd=tmp_path,
        env=_environment(path, tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr

    where, version = result.stdout.splitlines()

    assert Path(where).is_relative_to(installed)
    assert version == f"mailctl {VERSION}"


# ----------------------------------------------------------------------------
def _environment(python_path: str, tmp_path: Path) -> dict[str, str]:
    """Nothing of this process but PATH, and no way to the user's config."""
    return {
        "PYTHONPATH": python_path,
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "home" / "config"),
    }


# ----------------------------------------------------------------------------
def test_wheel_declares_both_commands_and_the_api_one_runs(tmp_path):
    """``mailctl-api`` is how a client starts the API from an install, so
    a wheel without its entry point leaves a client nothing to run."""
    wheel = _build_wheel(tmp_path)

    with zipfile.ZipFile(wheel) as archive:
        (points,) = [
            name
            for name in archive.namelist()
            if name.endswith(".dist-info/entry_points.txt")
        ]
        declared = archive.read(points).decode()
        archive.extractall(tmp_path / "installed")

    assert "mailctl = mailctl.cli:main" in declared
    assert "mailctl-api = mailctl.api:main" in declared

    dependencies = {
        str(_directory(module).parent) for module in (imapclient, sievelib)
    }
    path = os.pathsep.join(
        [str(tmp_path / "installed"), *sorted(dependencies)]
    )

    result = subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            "import sys, mailctl.api;"
            " sys.exit(mailctl.api.main(['--version']))",
        ],
        cwd=tmp_path,
        env=_environment(path, tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"mailctl {VERSION}"


# ----------------------------------------------------------------------------
def test_installed_version_is_the_checkouts():
    """An editable install records the version when it is made, so after a
    release bump ``mailctl --version`` names the old one until the install
    is redone (#106). Red on a checkout installed before the last bump,
    naming the command; green on any fresh install, as CI's is."""
    installed = importlib.metadata.version("mailctl")

    assert installed == VERSION, (
        f"the installed mailctl is {installed} and pyproject.toml says"
        f" {VERSION}: the editable install predates the bump. Run"
        f" {REINSTALL}."
    )
