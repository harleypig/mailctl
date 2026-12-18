# CI

What runs on GitHub Actions, when, and which of it stands between a pull
request and `master`, or between a tag and a published image. Read it to
tell, from a check on a pull request, which workflow and job it is, why
it ran, and whether it blocks anything. The workflows themselves are in
[`.github/workflows/`][workflows], and the comments in them say why each
setting is what it is.

## What blocks a merge

**Two checks, `Lint` and `Test`.** The *Protect Master Branch* ruleset
requires both before a pull request can merge, and nothing else is
required. Both come from the *Tests* workflow:

- **`Lint`** is the lint job itself.
- **`Test`** is a job that runs after every other job in *Tests* and
  passes only when each of them passed: `Lint`, every `Test (3.x)` and
  every `TUI (3.x)`. A matrix job reports one check per Python version,
  under its own name, so this one job is what the ruleset can require.
  It runs even when a job before it failed, because a skipped required
  check would count as passed.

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
- **The unit tier** (`Test (3.x)`, one job per Python version in the
  matrix, from `requires-python` up): `make test`, then the same suite
  again with `sievelib==1.5.0`, the floor of its allowed range, since
  the install alone would only ever pick the newest.
- **The TUI** (`TUI (3.x)`, on the oldest and newest Python the package
  supports): `make testtui`, its pyright and its own tests, with mailctl
  installed beside it because one test drives the real API.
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

The one set close to its measurement is `Test (3.x)`: 7 minutes, against
a worst case of 4.82 minutes over the 40 *Tests* runs read on
2026-12-17. Its time is the whole suite run twice per job, not one slow
test ([#489]).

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

[#489]: https://github.com/harleypig/mailctl/issues/489
[dependabot]: ../.github/dependabot.yml
[gate]: ../scripts/publish_gate.py
[publish]: ../RELEASING.md#what-a-tag-publishes
[tests]: ../.claude/TESTS.md
[workflows]: ../.github/workflows/
