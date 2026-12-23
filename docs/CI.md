# CI

What runs on GitHub Actions, when, and which of it stands between a pull
request and `master`, or between a tag and a published image. Read it to
tell, from a check on a pull request, which workflow and job it is, why
it ran, and whether it blocks anything. The workflows themselves are in
[`.github/workflows/`][workflows], and the comments in them say why each
setting is what it is. The last section, *The generated description*, is
generated from those files rather than written by hand.

## What blocks a merge

**Two checks, `Lint` and `Test`.** The *Protect Master Branch* ruleset
requires both before a pull request can merge, and nothing else is
required. Both come from the *Tests* workflow:

- **`Lint`** is the lint job itself.
- **`Test`** is a job that runs after every other job in *Tests* and
  passes only when each of them passed: `Lint`, every
  `Test (3.x, sievelib V)` and every `TUI (3.x, K/4)`. A matrix job
  reports one check per entry, under its own name, so this one job is
  what the ruleset can require. An entry that failed, or was cancelled at
  its time limit, fails `Test`. `Test` runs even when a job before it
  failed, because a skipped required check would count as passed.

The other workflows report on a pull request without blocking it. The
container tier, the e2e tier and the image build all download a base
image, Debian packages or Python packages, so an outage upstream could
turn them red with nothing wrong in the code.

## The workflows

| Workflow | File | Runs on |
|---|---|---|
| *Tests* | `test.yml` | every pull request; every push to `master` |
| *Container tests* | `container-tests.yml` | a pull request touching what the tier runs; weekly; by hand |
| *E2E tests* | `e2e.yml` | a pull request touching what an install takes in or the tier runs; weekly; by hand |
| *Image scan* | `image-scan.yml` | a pull request or a push to `master` touching the image's inputs; weekly; by hand |
| *Publish image* | `publish-image.yml` | a `vX.Y.Z` tag; a pull request touching the image's inputs; by hand |

Each path-filtered workflow lists the paths it watches under `on:`, with
a comment saying why each is there. The weekly runs catch what no path
filter can see: a new Debian Dovecot, base image, pipx, uv or
dependency release, or a CVE published against an unchanged image.
"By hand" is `workflow_dispatch`, which works only once the workflow is
on `master`.

### Tests

- **Lint** (`Lint`): `ruff check`, `ruff format --check`, `pyright`,
  then the two workflow linters, actionlint for syntax, expressions and
  `run:` scripts, and zizmor for security findings. Both linters run
  through `.pre-commit-config.yaml`, so their versions are pinned in one
  place; zizmor runs offline.
- **The unit tier** (`Test (3.x, sievelib V)`, two jobs per Python
  version in the matrix, from `requires-python` up): `make test`, once
  with the newest sievelib allowed and once with `sievelib==1.5.0`, the
  floor of its allowed range, since the install alone would only ever
  pick the newest.
- **The TUI** (`TUI (3.x, K/4)`, on the oldest and newest Python the
  package supports): `make testtui`, its pyright and its own tests, with
  mailctl installed beside it because one test drives the real API. Its
  tests take too long for one job, so each version's tests are split over
  four jobs that run at once. `--shard K/4` runs every fourth test,
  starting at the Kth. Within a job, `-n 4` (pytest-xdist) runs that
  share in four processes, one per CPU of the runner, because a TUI test
  spends most of its time waiting rather than computing ([#674]). Each job
  lists its ten slowest tests at the end of its log.
- **`Test`**: the gate job above.

### Container tests

**Container tier**: `make testcontainer` against a throwaway Dovecot and
Pigeonhole, with Postfix for submission, built in Docker, plus mailctl's
own image built and run as a user would ([TESTS.md][tests] *Four tiers*). The job fails at once if the
runner has no Docker daemon, so the tier cannot pass by skipping.

### E2E tests

- **E2E (pipx, uv, docker)**: mailctl installed from the checkout by
  each route, its installed commands run against the container tier's
  Dovecot, then uninstalled. One route failing does not stop the others.
  `uv` is installed at a pinned version, which Dependabot does not bump.
- **Report a failed weekly run**: only after a scheduled run fails. It
  comments on the open issue titled *E2E weekly run failed*, or opens it
  when there is none.

### Image scan

**Trivy (report only)**: builds the image and scans it with trivy for
HIGH and CRITICAL findings, writing them to the run's summary. It never
fails on a finding: the base image carries HIGH findings with no fix
released, so a failing scan would always be red.

### Publish image

On a tag, four jobs run in order and no tag is attached to the image
until all four pass: **Gate**, **Push by digest**, **Run** on each
platform, and **Promote**. Gate refuses the tag unless it is `v` and the
`version` in `pyproject.toml` at that commit, the commit is on `master`,
and its `Lint` and `Test` checks from the *Tests* workflow succeeded. It
also decides whether `latest` moves. Run checks that the pushed digest
prints the tag's version and scans it with trivy, report only. What each
job does, and how to re-run a refused release, is
[RELEASING.md][publish] *What a tag publishes*; the gate is
[`scripts/publish_gate.py`][gate].

On a pull request or by hand, **Gate** runs `master`'s tip through the
same checks as if it were tagged with its own version and only reports,
and **Build (dry run)** builds both platforms and runs each with
`--version`, pushing nothing.

## Time limits

Every job has a `timeout-minutes`, and the comment above it says what it
was set from. Where a job has run, that is the slowest time measured,
the date, and how many runs it covers; a job that has never needed to run
says so instead. A limit is raised only from a new measurement, once no
single test explains the slowdown. To list every limit with its comment:

```sh
grep -n -B4 'timeout-minutes' .github/workflows/*.yml
```

How long a job takes depends on the runner it lands on: the same unit
tests took between 1.8 and 3.3 minutes in the 40 *Tests* runs read on
2026-12-23, and every Python version had both fast and slow runs
([#671]). So compare a slow job
with its other runs before blaming the version it names.

## How every workflow is set up

- **One runner image, `ubuntu-24.04`, in every job**, so the image
  changes only by an edit to all of them at once.
  `tests/test_workflows.py` holds every job to one name, and to a time
  limit.
- **Read-only by default.** Each workflow grants `contents: read`, and a
  job that needs more asks for it alone: *Publish image*'s Push and
  Promote get `packages: write`, and only on a tag.
- **No checkout keeps its credential** (`persist-credentials: false`); no
  job pushes to the repository.
- **Every action is pinned to a full commit SHA**, which the repository's
  settings require. [Dependabot][dependabot] proposes bumps to them
  monthly, minor and patch bumps grouped in one pull request and a major
  alone, each release left a week before it is proposed.
- **A pull request reads caches and never writes them.** Every run
  restores pip's cache (and trivy's database in *Image scan*); only a run
  that is not a pull request saves one, so a pull request cannot write
  what `master` reads. *Publish image* restores nothing.
- **A newer push to a pull request cancels its older run.** In *Tests*
  and *Image scan* a run on `master` is keyed on its commit, and in
  *Publish image* a tag or a dispatch is never cancelled, so each of
  those finishes. *Container tests* and *E2E tests* key on the branch
  alone, so a later run on `master`, weekly or by hand, cancels an
  earlier one still going there.

## Before you push

`pre-commit run --all-files` runs the same ruff, actionlint and zizmor
checks locally, with yamllint, markdownlint, hadolint and gitleaks
besides; `make` runs format, lint, type-check and the unit tier.

## The generated description

Everything from here to the end marker is generated from the workflow
files, not written by hand: the occasions that start each workflow, the
checks each one reports, and, per workflow, its triggers, the jobs'
order, conditions and matrices, and a digest of the file. The sections
above are written by hand and say why; this one only says what. Where
the two disagree, the workflow files are right.

Nobody edits it here. Whenever a workflow changes, the maintainer
regenerates it with a CI-description tool of their own, which this
repository does not hold, and the regenerated section lands beside the
workflow change. A pull request that changes a workflow and not this
section is fine: the tool's check reports the section stale, and the
next regeneration brings it up to date. Its long lines are the tool's,
so markdownlint's line-length rule is switched off around it.

<!-- markdownlint-disable MD013 -->
<!-- BEGIN GENERATED CI DESCRIPTION -->

This section is generated from the workflow files in `.github/workflows/`. Do not edit between the two marker lines: a change here is refused the next time it is regenerated. Anything outside the markers is kept as written. Each workflow's file digest below goes out of date with any change to that file, including a change to a step this section does not describe.

## What CI does

- When a pull request is opened, updated with new commits or reopened, and it changes files matching `mailctl/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, `Dockerfile`, `.dockerignore`, `docker/**`, `tests/container/**`, `tests/live/**`, `tests/live_write.py`, `tests/dovecot_support.py`, `tests/conftest.py`, `tests/utilities_support.py`, `tests/api_support.py`, `Makefile` or `.github/workflows/container-tests.yml` →
  - the "Container tests / Container tier" check runs
- On a schedule, every Tuesday, at 06:43 UTC (`43 6 * * 2`) →
  - the "Container tests / Container tier" check runs
- When someone starts the `Container tests` workflow by hand →
  - the "Container tests / Container tier" check runs
- When a pull request is opened, updated with new commits or reopened, and it changes files matching `pyproject.toml`, `mailctl/**`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, `Dockerfile`, `.dockerignore`, `docker/**`, `tests/e2e/**`, `tests/container/image/**`, `tests/dovecot_support.py`, `tests/conftest.py`, `tests/utilities_support.py`, `Makefile` or `.github/workflows/e2e.yml` →
  - the "E2E tests / E2E (<route>)" check runs (once per matrix entry)
  - the "E2E tests / Report a failed weekly run" check runs (after "E2E (<route>)" finishes; only when its condition holds)
- On a schedule, every Tuesday, at 07:17 UTC (`17 7 * * 2`) →
  - the "E2E tests / E2E (<route>)" check runs (once per matrix entry)
  - the "E2E tests / Report a failed weekly run" check runs (after "E2E (<route>)" finishes; only when its condition holds)
- When someone starts the `E2E tests` workflow by hand →
  - the "E2E tests / E2E (<route>)" check runs (once per matrix entry)
  - the "E2E tests / Report a failed weekly run" check runs (after "E2E (<route>)" finishes; only when its condition holds)
- On a schedule, every Monday, at 06:17 UTC (`17 6 * * 1`) →
  - the "Image scan / Trivy (report only)" check runs
- When someone starts the `Image scan` workflow by hand →
  - the "Image scan / Trivy (report only)" check runs
- When a pull request is opened, updated with new commits or reopened, and it changes files matching `Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**` or `.github/workflows/image-scan.yml` →
  - the "Image scan / Trivy (report only)" check runs
- When commits that change files matching `Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**` or `.github/workflows/image-scan.yml` are pushed to `master` →
  - the "Image scan / Trivy (report only)" check runs
- When a tag matching `v[0-9]+.[0-9]+.[0-9]+` is pushed →
  - the "Publish image / Gate" check runs
  - the "Publish image / Build (dry run)" check runs (only when its condition holds)
  - the "Publish image / Push by digest" check runs (after "Gate" finishes; only when its condition holds)
  - the "Publish image / Run (<platform>)" check runs (after "Push by digest" finishes; once per matrix entry)
  - the "Publish image / Promote" check runs (after "Gate", "Push by digest" and "Run (<platform>)" finish)
- When someone starts the `Publish image` workflow by hand →
  - the "Publish image / Gate" check runs
  - the "Publish image / Build (dry run)" check runs (only when its condition holds)
  - the "Publish image / Push by digest" check runs (after "Gate" finishes; only when its condition holds)
  - the "Publish image / Run (<platform>)" check runs (after "Push by digest" finishes; once per matrix entry)
  - the "Publish image / Promote" check runs (after "Gate", "Push by digest" and "Run (<platform>)" finish)
- When a pull request is opened, updated with new commits or reopened, and it changes files matching `Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, `scripts/publish_gate.py` or `.github/workflows/publish-image.yml` →
  - the "Publish image / Gate" check runs
  - the "Publish image / Build (dry run)" check runs (only when its condition holds)
  - the "Publish image / Push by digest" check runs (after "Gate" finishes; only when its condition holds)
  - the "Publish image / Run (<platform>)" check runs (after "Push by digest" finishes; once per matrix entry)
  - the "Publish image / Promote" check runs (after "Gate", "Push by digest" and "Run (<platform>)" finish)
- When a pull request is opened, updated with new commits or reopened →
  - the "Tests / Lint" check runs
  - the "Tests / Test (<python>, sievelib <sievelib>)" check runs (once per matrix entry)
  - the "Tests / TUI (<python>, <shard>)" check runs (once per matrix entry)
  - the "Tests / Test" check runs (after "Lint", "Test (<python>, sievelib <sievelib>)" and "TUI (<python>, <shard>)" finish; only when its condition holds)
- When commits are pushed to `master` →
  - the "Tests / Lint" check runs
  - the "Tests / Test (<python>, sievelib <sievelib>)" check runs (once per matrix entry)
  - the "Tests / TUI (<python>, <shard>)" check runs (once per matrix entry)
  - the "Tests / Test" check runs (after "Lint", "Test (<python>, sievelib <sievelib>)" and "TUI (<python>, <shard>)" finish; only when its condition holds)

## Details

### Container tests (`container-tests.yml`)

File digest: `sha256:da6413429b5a85ae`

Runs on:

- `pull_request`
  - Paths: `mailctl/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, `Dockerfile`, `.dockerignore`, `docker/**`, `tests/container/**`, `tests/live/**`, `tests/live_write.py`, `tests/dovecot_support.py`, `tests/conftest.py`, `tests/utilities_support.py`, `tests/api_support.py`, `Makefile` and `.github/workflows/container-tests.yml`
- `schedule`
  - every Tuesday, at 06:43 UTC (`43 6 * * 2`)
- `workflow_dispatch` — started by hand

#### Container tier (`container`)

### E2E tests (`e2e.yml`)

File digest: `sha256:d5b71c8447a32f23`

Runs on:

- `pull_request`
  - Paths: `pyproject.toml`, `mailctl/**`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, `Dockerfile`, `.dockerignore`, `docker/**`, `tests/e2e/**`, `tests/container/image/**`, `tests/dovecot_support.py`, `tests/conftest.py`, `tests/utilities_support.py`, `Makefile` and `.github/workflows/e2e.yml`
- `schedule`
  - every Tuesday, at 07:17 UTC (`17 7 * * 2`)
- `workflow_dispatch` — started by hand

#### E2E (<route>) (`e2e`)

- Matrix:
  - `route`: `pipx`, `uv` and `docker`

#### Report a failed weekly run (`report`)

- Waits on: `e2e`
- Runs only when: `failure() && github.event_name == 'schedule'`

### Image scan (`image-scan.yml`)

File digest: `sha256:9331b6e5f9cf2564`

Runs on:

- `schedule`
  - every Monday, at 06:17 UTC (`17 6 * * 1`)
- `workflow_dispatch` — started by hand
- `pull_request`
  - Paths: `Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**` and `.github/workflows/image-scan.yml`
- `push`
  - Branches: `master`
  - Paths: `Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**` and `.github/workflows/image-scan.yml`

#### Trivy (report only) (`trivy`)

### Publish image (`publish-image.yml`)

File digest: `sha256:298bce72e7144b9a`

Runs on:

- `push`
  - Tags: `v[0-9]+.[0-9]+.[0-9]+`
- `workflow_dispatch` — started by hand
- `pull_request`
  - Paths: `Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, `scripts/publish_gate.py` and `.github/workflows/publish-image.yml`

#### Gate (`gate`)

#### Build (dry run) (`dry-run`)

- Runs only when: `github.event_name != 'push'`

#### Push by digest (`push`)

- Waits on: `gate`
- Runs only when: `github.event_name == 'push'`

#### Run (<platform>) (`run-digest`)

- Waits on: `push`
- Matrix:
  - `platform`: `linux/amd64` and `linux/arm64`

#### Promote (`promote`)

- Waits on: `gate`, `push` and `run-digest`

### Tests (`test.yml`)

File digest: `sha256:1b11bd00387c163f`

Runs on:

- `pull_request`
- `push`
  - Branches: `master`

#### Lint (`lint`)

#### Test (<python>, sievelib <sievelib>) (`tests`)

- Matrix:
  - `python`: `3.11`, `3.12`, `3.13` and `3.14`
  - `sievelib`: `newest` and `1.5.0`

#### TUI (<python>, <shard>) (`tui`)

- Matrix:
  - `python`: `3.11` and `3.14`
  - `shard`: `1/4`, `2/4`, `3/4` and `4/4`

#### Test (`test`)

- Waits on: `lint`, `tests` and `tui`
- Runs only when: `always()`

<!-- END GENERATED CI DESCRIPTION sha256:44b89781cf72335b -->
<!-- markdownlint-enable MD013 -->

[#671]: https://github.com/harleypig/mailctl/issues/671
[#674]: https://github.com/harleypig/mailctl/issues/674
[dependabot]: ../.github/dependabot.yml
[gate]: ../scripts/publish_gate.py
[publish]: ../RELEASING.md#what-a-tag-publishes
[tests]: ../.claude/TESTS.md
[workflows]: ../.github/workflows/
