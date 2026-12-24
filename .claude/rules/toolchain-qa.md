---
paths:
  - "pyproject.toml"
  - "clients/tui/pyproject.toml"
  - "Makefile"
  - "Dockerfile"
  - ".dockerignore"
  - "docker/**"
  - ".hadolint.yaml"
  - ".github/**"
  - ".pre-commit-config*.yaml"
  - ".markdownlint.json"
  - ".yamllint"
---

# mailctl Conventions — toolchain and QA

Path-scoped detail moved out of `.claude/CONVENTIONS.md`, which stays always
loaded as the short core; read the core's *Where the detail lives* for
the whole map. Claude Code loads this file only when a file matching
the `paths:` above is read or edited.

## Toolchain & reproducibility

- **Python ≥ 3.11** (`requires-python` in `pyproject.toml`), tested on 3.11
  through 3.14 ([#231][i231]), and developed inside a **`.venv`** at the
  repo root — never against the system Python.
- **`uv` makes and fills the `.venv`** that the global `python.md`
  *Environments* requires:

  ```sh
  make install    # create .venv if it is missing, then install into it
  ```

  That runs `uv venv` only where no `.venv` exists, since `uv` refuses to
  create one over an existing one, and then one
  `uv pip install -e '.[dev]' -e './clients/tui[dev]'`: the package, the
  TUI, and both dev extras, the pair CI's *TUI* job installs
  ([#262][i262], [#497][i497]). Typed by hand, the bare `uv venv` is right
  on a fresh checkout only.

- **Runtime dependencies are `sievelib` and `IMAPClient`, and that is
  deliberate.** Both are pinned by lower bound in `pyproject.toml`, and
  both now carry an upper bound on the next major, so raising a bound is a
  deliberate, tested change rather than something a fresh install does
  unreviewed. Adding a third runtime dependency to a tool whose whole job is
  two protocol conversations deserves an argument first.
- Dev tooling (`ruff`, `pytest`, `pyright`; `setuptools`, so
  `tests/test_packaging.py` can build a wheel offline; `PyYAML`, so
  `tests/test_workflows.py` can read the workflows; and `pre-commit`, which
  runs the hooks for `make fmt`, `make lint`, and CI's workflow linters) is
  an **optional dependency group**, so a user installing the CLI never
  pulls the linter in.
- **Every subpackage is found, not listed**
  (`[tool.setuptools.packages.find]`, `include = ["mailctl*"]`), so a
  non-editable install — a wheel, `uv tool install .`, `pipx install .` —
  carries the whole package ([#229][i229]).
- **The TUI is installed for development into the same `.venv`**, beside
  mailctl, by `make install` (above). Its dependencies — `textual` and
  `rich`, and in its dev extra `pytest`, `pytest-asyncio` and
  `pytest-xdist` — are in `clients/tui/pyproject.toml`, so mailctl's own
  runtime dependencies stay the two above ([ADR 0009][adr9]). For use rather than development,
  `uv tool install ./clients/tui` gives it an environment of its own; it
  needs `mailctl-api` on `PATH`, not mailctl in that environment.
- **The Docker image** is built from the top-level `Dockerfile`, locally
  with `make image`. A version tag publishes it to
  `ghcr.io/harleypig/mailctl` for amd64 and arm64 (*Publish image*,
  dimension 15 below; the core's *Versioning & tagging*);
  [docs/DOCKER.md][docker] says how to run it. It sets
  `MAILCTL_BACKUP_ROOT` (*Rule conventions*).
  It carries the CLI, the API, and the TUI in one venv, so the TUI finds
  `mailctl-api` on `PATH`: `api` runs the API, `tui` the TUI, and
  anything else is the CLI's arguments ([#347][i347]). Its guards — the
  config directory a mount, the user not root, and a terminal for the
  TUI — hold whichever runs, and the TUI's `--api` is refused, since the
  command it names need not keep them.

## The TUI's version

`version` in `clients/tui/pyproject.toml` is the TUI's own. The rule in
full is [RELEASING.md][tui-version] › *The TUI's version*; in short:

- **Never bump it in a feature or fix pull request.** It changes only in a
  release's version-bump pull request (operator, 2026-12-24,
  [#744][i744]).
- **At a release, bump it only if what the TUI ships changed** since the
  last tag: `clients/tui/src/` or its runtime dependencies.
- **Choose major, minor or patch as for mailctl's own version**, judged
  against the TUI's screens, keys, options and settings file. The largest
  change decides, and there is at most one bump per release.
- **At `0.y.z` a break bumps the minor.** `1.0.0` is the operator's
  explicit decision; never propose it as the result of a break.
- **It gets no tag**, and a break in the TUI never raises mailctl's major.

## QA

The global `qa.md` owns the pipeline and its ordering; this section is the
concrete toolchain and the **status of every dimension** for this repo.

- **Format + lint:** `ruff` — `ruff format` and `ruff check`, configured under
  `[tool.ruff]` in `pyproject.toml`. Pre-commit gates both, in the two-file
  fix-then-check split (`.pre-commit-config-fix.yaml` runs the auto-fixers
  once as a prep step; `.pre-commit-config.yaml` is the non-modifying gate).
  Do **not** wire black/isort/flake8 alongside ruff (`python.md`).
  `clients/tui/` has no `[tool.ruff]` of its own, deliberately, so the
  root's configuration covers it and the two packages share one bar.
- **Code smell / complexity:** ruff's `B` (bugbear), `C4`, `SIM`, `UP`, and
  `RUF` rule sets, inside the same `ruff check`.
- **Type-check:** `pyright` in `standard` mode over `mailctl`, `tests`, and
  `scripts` (the publish gate among them),
  configured under `[tool.pyright]` in `pyproject.toml`; `make typecheck`
  runs it. It resolves imports from `.venv`, so it runs where the package
  is installed, and the target runs `.venv/bin/pyright`, never `PATH`'s,
  refusing with the reason where it is missing: without the venv, pyright
  checks against whatever Python is on `PATH` and can pass there
  ([#244][i244]). That is also why it is in CI's Lint job and **not** in
  pre-commit: a pre-commit hook's own environment lacks `sievelib`,
  `IMAPClient`, and `pytest`, and supplying them would mean a second copy
  of the dependency list. Its version is pinned exactly in the dev extra,
  because each pyright release adds checks. **The TUI is type-checked
  separately**: the root run covers `mailctl`, `tests`, and `scripts`
  only, and `clients/tui/pyproject.toml` has its own `[tool.pyright]` over
  the TUI's `src` and `tests`, standard mode, resolving from the same root
  `.venv`. `make testtui` and CI's *TUI* job run it from `clients/tui/`.
- **Security:** `gitleaks` + `detect-private-key` in pre-commit (secrets).
  The built image is scanned by `trivy` for HIGH and CRITICAL findings in
  the *Image scan* workflow, and the digest a release publishes is scanned
  the same way in *Publish image*'s *Run* jobs, both **report only**: they
  never fail and neither is a required check, because the base image
  carries HIGH findings with no fix released, so a failing scan would be
  red for good ([#238][i238]).
  Note that the *most* important security property of this repo — the password
  never being emitted — is a code-structure guarantee (`Secret`), not
  something a scanner checks; review it by reading `Secret.reveal()` call
  sites.
- **Prose:** `markdownlint` and `yamllint` in pre-commit.
- **Workflows:** `actionlint` (syntax, expressions, and `run:` scripts,
  through the shellcheck its image carries) and `zizmor --offline`
  (security findings), both pre-commit hooks pinned in
  `.pre-commit-config.yaml` (actionlint by digest, as hadolint is), and both
  run by CI's Lint job. `tests/test_workflows.py` pins what neither can
  see: the order *Publish image*'s jobs run in, the one required `Test`
  check covering every job, and the settings every job shares.
  `.github/dependabot.yml` proposes monthly bumps of the SHA-pinned
  actions, a release left 7 days first; uv's version in `e2e.yml` is not a
  `uses:` line, so it is bumped by hand.
- **Dockerfile:** `hadolint` in pre-commit, a local hook pinned by tag and
  digest, in the check config only since it has no fixer. `.hadolint.yaml`
  fails on warnings and errors and trusts base images from `docker.io` and
  `ghcr.io` only ([#238][i238]).

Full dimension status:

| Dimension | Status |
|-----------|--------|
| 1. Format | **Active** — `ruff format` |
| 2. Lint | **Active** — `ruff check` |
| 3. Type-check | **Active** — `pyright` (standard mode) over the package, the tests, and `scripts/`, in CI's Lint job and `make typecheck` ([#10][i10]); over the TUI by its own configuration, in CI's *TUI* job and `make testtui` ([ADR 0009][adr9]) |
| 4. Code smell / complexity | **Active** — ruff `B`/`C4`/`SIM`/`UP`/`RUF` |
| 5. Security | **Active (secrets, Dockerfile, workflows, image report-only)** — `gitleaks`, `detect-private-key`; `hadolint` on the Dockerfile; `zizmor` on the workflows; `trivy` on the built image and on the digest a release publishes, report only and not a required check, since the base image carries HIGH findings with no fix ([#238][i238]). SAST is **Off**: the attack surface is two outbound TLS client sessions and no untrusted input parsing beyond the user's own Sieve script |
| 6. Tests | **Active** — the offline tier is green (`make test` / `pytest`, with `--strict-markers`, so a misspelt marker is an error rather than an ungated test), and the TUI's suite (`make testtui`) beside it; see [TESTS.md](../TESTS.md) |
| 7. UI/UX & accessibility | **Active (TUI behaviour); accessibility Missing** — the TUI's screen is driven headless with Textual's Pilot (`clients/tui/tests/`): the masked password field, server text shown as plain characters, an alert shown as it arrives, and a command hidden without its capability. Nothing checks accessibility (contrast, colour-only meaning, screen-reader output), and no decision to build that check has been taken. The CLI's terminal output is covered by the *show, then change* convention |
| 8. End-to-end | **Active (manual, gated)** — `tests/live/` skips unless `MAILCTL_LIVE=1`, and writes only with `MAILCTL_LIVE_WRITE=1` as well; run by hand, never in CI. Its write guards were proved on the container tier ([#9][i9]), and every live test that writes has passed against the real account, the guards restoring everything: the smoke test on 2026-10-31 ([#283][i283]), and on 2026-11-01 it again and the tests for `filter apply`, `folder create`, `filter remove`, and `filterset restore` ([#388][i388]) |
| 9. Compatibility | **Active** — CPython 3.11 through 3.14, every one tested in CI, and sievelib at both ends of its bound (1.7.0 and the newest below 2); the TUI on 3.11 and 3.14 only, the oldest and newest; no external contract we publish ([#231][i231], [#232][i232]) |
| 10. Performance & load | **N/A** — interactive, single-mailbox, human-scale. Revisit only if a retroactive pass over a very large folder proves slow |
| 11. Reliability & observability | **N/A** — a one-shot CLI, not a service. Its reliability property is the backup-before-upload convention |
| 12. Build | **Active** — pure Python, no compile step. `tests/test_packaging.py` builds a wheel with the declared backend and runs it with nothing from the checkout on the path ([#229][i229]); the Docker image (`make image`), which installs the TUI beside mailctl ([#347][i347]), is built by `tests/container/test_image.py`, and in CI by the *Image scan* workflow on a PR or push touching its inputs (`Dockerfile`, `.dockerignore`, `docker/**`, `pyproject.toml`, `clients/tui/pyproject.toml`, `clients/tui/src/**`, and the workflow file itself), weekly on a schedule until 60 quiet days turn it off ([ICEBOX.md][icebox-scan]), and on manual dispatch; `test_image.py` runs in the container tier's own workflow; and *Publish image*'s dry run (`Build (dry run)`) builds both platforms and runs each one's `--version`, on a pull request touching the image's inputs or the gate and on manual dispatch (dimension 15) |
| 13. Documentation | **Active** — this file, `README.md`, `docs/`, and `adr/`; markdownlint gates the prose |
| 14. Code review | **Informal** — solo repo; `master` is PR-only, 0 required reviewers |
| 15. CI | **Active** — `.github/workflows/test.yml`, on every PR and on pushes to `master`. A superseded run is cancelled on a pull request only; a run on `master` is grouped by its commit, so a later merge neither cancels nor replaces it and every merged commit gets a finished result, which the publish gate needs ([#489][i489]). Every job in every workflow runs on `ubuntu-24.04`, never `ubuntu-latest`, has a timeout whose comment says what it was set from, the worst measured run where there is one, and checks out with `persist-credentials: false`, and `tests/test_workflows.py` holds all three. A pull request restores a cache but never saves one. `Lint` runs `ruff check`, `ruff format --check`, `pyright`, `actionlint`, and `zizmor` once, on 3.12. `make test` runs on 3.11 through 3.14, each in two jobs, `Test (3.x, sievelib newest)` and `Test (3.x, sievelib 1.7.0)` ([#671][i671]). `TUI (3.x, K/4)` runs `make testtui` on 3.11 and 3.14, each version's tests split over four jobs with `--shard K/4` ([#641][i641]) and each job's share run in four processes with `-n 4` ([#674][i674]), with mailctl installed beside the TUI so its real-API test runs: the TUI's `pyright`, then its `pytest`, both from `clients/tui/` ([ADR 0009][adr9]). One job named `Test` waits on `Lint` and both matrices and passes only if each did, every entry of each matrix, since that is the check the ruleset requires, so a red TUI or Lint blocks a merge ([#231][i231], [#232][i232]). The live tier is deliberately excluded, since it needs real credentials. The container tier runs in its own workflow, `.github/workflows/container-tests.yml` (*Container tests*), on a pull request touching its paths, weekly, and on manual dispatch, and is not a required check, since its image build depends on a Debian mirror ([#452][i452]). The e2e tier runs in `.github/workflows/e2e.yml` (*E2E tests*), one job per install route (`E2E (pipx)`, `E2E (uv)`, `E2E (docker)`), on a pull request touching what an install takes in or what the tier runs, weekly, and on manual dispatch; it is not a required check, for the same reason, and a failed weekly run opens an issue or comments on the open one ([tests-e2e.md](tests-e2e.md)). `.github/workflows/image-scan.yml` (*Image scan*, job `Trivy (report only)`) runs when the image's inputs change, weekly on a schedule (Monday 06:17 UTC) so a CVE published against the unchanged base image is still reported, and on manual dispatch. GitHub turns that schedule off after 60 days with no activity in the repository, and nothing here warns when it does ([ICEBOX.md][icebox-scan]). The scan never fails on a finding and is not a required check ([#238][i238], [#264][i264]); its runs are cancelled as `test.yml`'s are. `.github/workflows/publish-image.yml` (*Publish image*) publishes the image on a `vX.Y.Z` tag in four jobs: *Gate* (`scripts/publish_gate.py`: the tag is `pyproject.toml`'s version at that commit, the commit is on `master`, and its `Lint` and `Test` checks, counted only from a run of the *Tests* workflow, succeeded; on a pass it decides whether `latest` moves, true only for the highest `vX.Y.Z` tagged), *Push* both platforms by digest with no tag, *Run* each platform's `--version` and a report-only `trivy` scan of that digest, then *Promote* `X.Y.Z`, `X.Y`, and `latest` where Gate decided it moves, onto that digest ([#497][i497]). A refusal or failure leaves no tag on the image. A pull request touching the image's inputs or the gate, and a manual dispatch, trigger the dry run instead: both platforms built and run, the gate advisory on `master`'s tip, nothing pushed; a dispatch runs in a concurrency group of its own ([#472][i472], [#489][i489]) |

[i231]: https://github.com/harleypig/mailctl/issues/231
[i262]: https://github.com/harleypig/mailctl/issues/262
[tui-version]: ../../RELEASING.md#the-tuis-version
[i744]: https://github.com/harleypig/mailctl/issues/744
[i229]: https://github.com/harleypig/mailctl/issues/229
[adr9]: ../../adr/0009-python-textual-tui-as-a-separate-package.md
[docker]: ../../docs/DOCKER.md
[i347]: https://github.com/harleypig/mailctl/issues/347
[i244]: https://github.com/harleypig/mailctl/issues/244
[i238]: https://github.com/harleypig/mailctl/issues/238
[i10]: https://github.com/harleypig/mailctl/issues/10
[i9]: https://github.com/harleypig/mailctl/issues/9
[i283]: https://github.com/harleypig/mailctl/issues/283
[i388]: https://github.com/harleypig/mailctl/issues/388
[i232]: https://github.com/harleypig/mailctl/issues/232
[icebox-scan]: ../../ICEBOX.md#the-weekly-image-scan-stopping-after-60-quiet-days
[i264]: https://github.com/harleypig/mailctl/issues/264
[i452]: https://github.com/harleypig/mailctl/issues/452
[i472]: https://github.com/harleypig/mailctl/issues/472
[i489]: https://github.com/harleypig/mailctl/issues/489
[i497]: https://github.com/harleypig/mailctl/issues/497
[i641]: https://github.com/harleypig/mailctl/issues/641
[i671]: https://github.com/harleypig/mailctl/issues/671
[i674]: https://github.com/harleypig/mailctl/issues/674
