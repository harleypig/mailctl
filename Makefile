default: fmt lint typecheck test

# There is no `build` target on purpose: mailctl is pure Python with only
# setuptools metadata, so there is nothing to compile or bundle (the Build QA
# dimension is N/A — see .claude/CONVENTIONS.md).

# uv refuses `uv venv` over an existing .venv (exit 2), and a .venv without
# the dev extra is the checkout `make typecheck` sends people here from, so
# an existing one is kept and installed into (harleypig/mailctl#262).
venv:
	@test -d .venv || uv venv

# The TUI (clients/tui/) with its own dev extra, beside mailctl, since
# `make testtui` runs both from this .venv (#497).
install: venv
	uv pip install -e '.[dev]' -e './clients/tui[dev]'

# Format and lint go through pre-commit rather than calling ruff directly, so
# the configs stay the single source of truth for tool version and flags
# (the global rules/pre-commit.md). `fmt` is the modifying prep step; run it
# once, then `lint`.
fmt:
	pre-commit run --all-files --config .pre-commit-config-fix.yaml

# NOTE: this runs the full check config, which includes no-commit-to-branch —
# so it fails on `master` by design. Branch first; that is the convention, not
# a broken target.
lint:
	pre-commit run --all-files

# pyright over the package and the tests, in the mode and scope set by
# [tool.pyright] in pyproject.toml; CI's Lint job runs the same.
#
# [tool.pyright] resolves imports from .venv. Without one, pyright says
# "venv .venv subdirectory not found", falls back to whatever Python is on
# PATH, and can report 0 errors against packages that are not mailctl's
# (#244 - typecheck passes without .venv). So the target refuses unless
# .venv holds the pinned pyright, and runs that one. Once .venv is found, a
# dependency missing from it is pyright's own reportMissingImports error.
typecheck:
	@test -x .venv/bin/pyright || { \
	  echo "make typecheck: .venv/bin/pyright not found. [tool.pyright] resolves imports from .venv at the repo root; without it pyright checks against whatever Python is on PATH. Run 'make install', or 'uv pip install -e .[dev]' where .venv already exists." >&2; \
	  exit 1; \
	}
	.venv/bin/pyright

# The test targets run .venv's pytest, never PATH's: another environment's
# pytest runs against packages that are not mailctl's (harleypig/mailctl#262,
# the shape #244 fixed for typecheck above). Each refuses, naming the fix,
# where .venv lacks it.
PYTEST := .venv/bin/pytest

pytest-venv:
	@test -x $(PYTEST) || { \
	  echo "make: $(PYTEST) not found. The test targets run the pytest in .venv at the repo root, not whichever is first on PATH. Run 'make install', or 'uv pip install -e .[dev]' where .venv already exists." >&2; \
	  exit 1; \
	}

# TESTARGS passes flags through, as for the tiers below, e.g.
#   make test TESTARGS='-k sieve'
test: pytest-venv
	$(PYTEST) $(TESTARGS)

# The TUI (clients/tui/, ADR 0009): its type check and its tests, from its
# own directory, so its pyproject.toml is the configuration both read. It
# needs the TUI installed into .venv beside mailctl, which `make install`
# does.
testtui: pytest-venv
	cd clients/tui && ../../.venv/bin/pyright && ../../$(PYTEST) $(TESTARGS)

# Live tests hit a REAL MXroute account and mutate real state. They need the
# MAILCTL_* credentials in the environment. TESTARGS passes extra flags
# through to pytest, e.g. a run filter for a scoped pass:
#   make testlive TESTARGS='-k sieve'
testlive: pytest-venv
	MAILCTL_LIVE=1 $(PYTEST) -v $(TESTARGS)

# The container tier: every write path against a throwaway local Dovecot +
# Pigeonhole, with Postfix for submission, in Docker (tests/container/).
# Never a real account, and nothing sent off the container, so it is safe
# to run any time Docker is up. TESTARGS passes flags through, e.g.
#   make testcontainer TESTARGS='-k restore'
# A file in TESTARGS is added beside tests/container, so the whole tier
# still runs. To run one file, narrow with -k or call pytest directly:
#   make testcontainer TESTARGS='-k test_image'
#   MAILCTL_CONTAINER=1 .venv/bin/pytest -v tests/container/test_image.py
testcontainer: pytest-venv
	MAILCTL_CONTAINER=1 $(PYTEST) -v tests/container $(TESTARGS)

# The use-case e2e tier (tests/e2e/): mailctl installed from the checkout by
# one route -- pipx, uv, or docker -- into a sandbox, its installed commands
# run against the container tier's Dovecot, then uninstalled. ROUTE names
# the route, and empty runs all three; TESTARGS passes flags through, e.g.
#   make teste2e ROUTE=pipx
#   make teste2e ROUTE=docker TESTARGS='-k install'
# A passing test's temporary directory is removed, since a route's sandbox
# holds whole virtualenvs; a failing one's is kept to read.
ROUTE ?=

teste2e: pytest-venv
	MAILCTL_E2E=1 MAILCTL_E2E_ROUTE=$(ROUTE) $(PYTEST) -v \
	  -o tmp_path_retention_policy=failed tests/e2e $(TESTARGS)

# Read-only checks against the configured account, as TAP: only read-only
# subcommands and --dry-run are sent. TESTARGS names the checks to run
# (default all; `scripts/live-readonly.sh --list` names them), e.g.
#   make livecheck TESTARGS='list folders'
livecheck:
	scripts/live-readonly.sh $(TESTARGS)

# The runnable image (Dockerfile; docs/DOCKER.md *In Docker*), built locally;
# this target never pushes. The released image is ghcr.io/harleypig/mailctl,
# which a version tag publishes (RELEASING.md). IMAGE names the local tag,
# e.g. `make image IMAGE=mailctl:local`.
IMAGE ?= mailctl:dev

image:
	docker build -t $(IMAGE) .

.PHONY: default venv install fmt lint typecheck pytest-venv test testtui testlive testcontainer teste2e livecheck image
