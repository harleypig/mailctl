# Releasing

How a version of `mailctl` is cut — and, first, what "released" does and does
not mean here.

## What is published

**A version tag publishes the Docker image, and nothing else.** Pushing a
tag `vX.Y.Z` runs the *Publish image* workflow, which pushes
`ghcr.io/harleypig/mailctl` for `linux/amd64` and `linux/arm64`
([ADR 0010][adr10]). [docs/DOCKER.md][docker] is how a user pulls and runs
it; *What a tag publishes*, below, is what the workflow does.

`mailctl` is **not on PyPI**, and the Python package is in no registry.
Whether to publish it there is an open question nobody has needed
answered, and it is **deliberately left unanswered here** rather than
pre-documented: writing down a release path that does not exist produces
instructions nobody has run, which age into something worse than an
honest gap. If it is ever adopted it is a decision in its own right —
record it as an ADR and add the concrete steps to this file at that point.

## Installing

The published image needs no checkout; [docs/DOCKER.md][docker] says how
to pull and run it. From a checkout:

```sh
uv pip install -e .          # editable, into the repo's .venv (development)
uv tool install .            # isolated, on PATH (the uv equivalent of pipx)
pipx install .               # same, via pipx
```

The console entry point is `mailctl` (`mailctl.cli:main`), and
`python -m mailctl` works from a checkout without installing anything.

## What v1 promises

From `v1.0.0` on, everything under *Frozen* below stays as it is for every
1.x release. A change that breaks any of it ships only in a new major
version, 2.0.0, and is listed under `BREAKING CHANGES:` in the
[changelog](CHANGELOG.md). Everything under *Free to change* can change in
any release. The operator settled the two open questions on [#282]: the
API is frozen as well as the command line, and a break after v1 is clean,
with no deprecation period.

### Frozen

**The command line (`mailctl`):**

1. **Command paths and their options.** Every `mailctl <group> <action>`
   path, and every option each takes, keeps its name and meaning. An
   option may gain new accepted values. It never loses one. An option is
   matched by its whole name, never by a prefix, so a new option cannot
   change what an old command line means.
2. **Exit status.** `0` done, including "nothing to change". `1` a
   failure or refusal. `2` the command line was rejected. `3` and `4`
   `server baseline check` drift, informational and serious. `5`
   `mail send` or `mail reply` sent its message, or may have, and could not
   finish. `130` interrupted.
3. **`--json` documents.** Every document listed in
   [docs/SCRIPTING.md][scripting], at `"version": 2`. stdout holds
   the document alone. A failure or refusal, exit status 1, is one JSON
   line, the last one on stderr. A command line rejected with exit status
   2 ends the same way: its usage and reason come first, as text, and one
   coded JSON line follows them.
4. **Documents with their own version.** The filter document
   (`--build-filter --json`, read by `--filter`), version 1; the `server
   probe --json` document, version 1; a saved baseline, version 1; and
   the drift report, version 1. Each keeps its own version number.
   mailctl 1.x reads every filter document and baseline that any 1.x
   release wrote.
5. **`mail search --uids-only`**: one UID per line, nothing else.
6. **Error codes.** A refusal that carries a `code` keeps that code. A
   code is never renamed or removed, and never reused for a different
   condition. New codes may be added, and a refusal with no code may gain
   one. **The one exception is a correction**: a refusal whose code
   reports the wrong kind of failure may be given the right code in a
   minor or patch release. That release's section of the changelog lists
   each correction, in an entry marked *For scripts* (operator,
   2026-12-24, [#746]). For any other reason, a refusal's code changes
   only in a new major version. A script should treat an unknown code as
   an ordinary failure.
7. **Settings.** Every `MAILCTL_*` variable, every `config.toml` key, the
   config directory (`$XDG_CONFIG_HOME/mailctl/`), the order settings are
   resolved in (flag, env file, environment, config file, default), and
   the password ladder.
8. **Backups.** Where they go by default
   (`$XDG_CONFIG_HOME/mailctl/backups`), that each holds the server's
   exact bytes, that one never replaces another file, and the file name
   `<filterset>-<YYYYmmddTHHMMSS.mmmZ>.sieve`.
9. **Safety behaviour.** Merge, never overwrite. A backup before every
   upload. *Show, then change*. The `--max-messages` ceiling. The refusal
   when the filter set changed, or another was made active, since the
   plan was shown. No 1.x release removes or weakens any of these.

**The API (`mailctl-api`):**

1. **The carrier and framing.** JSON-RPC 2.0 over stdin and stdout, one
   message per line. stderr is diagnostics only.
2. **The protocol, at version 1** (`initialize`'s `protocol`). Method
   names, their parameters, and their results. The plan, decide and
   execute pairing, with single-use plan ids, and at least the newest
   32 plans kept waiting. `credentials.prompt`. `$/cancelRequest` and
   `-32800`. The notifications `event`, `server.alert` and `log`, and
   every event `kind`. The JSON-RPC error codes in the table in
   [docs/API.md › *Errors*][api-errors], and a refusal's `data.code`,
   held to the same rule as the command line's error codes.
3. **Results are the `--json` documents**, at the same version.

**The Docker image:**

1. **How it is run.** The `/config/mailctl` mount it requires, the
   refusal to run as root, `MAILCTL_BACKUP_ROOT` fixed to the mount, and
   the first word that picks what runs: `api` for the API, `tui` for the
   terminal UI, and anything else passed to `mailctl`. This holds alike
   for the published image and for one built from a checkout.
2. **Its name.** A release is published as `ghcr.io/harleypig/mailctl`.
3. **Its tags, and what each one names.** There are three, and a
   release `vX.Y.Z` sets each as follows:
   - `X.Y.Z`, such as `1.1.0`: that release. It never moves once
     published.
   - `X.Y`, such as `1.1`: the newest release of that minor line. Each
     release of the line moves it on.
   - `latest`: the highest version released. It moves to a release only
     when no higher version has been tagged, so a fix to an older minor
     line, released after a newer one, leaves `latest` where it is.

### Additive, so allowed in any 1.x release

- A new command, group, or API method.
- A new optional option or parameter, whose absence means what it meant
  before.
- A new key in a JSON document, or a new event `kind`. Consumers must
  ignore keys they do not know.
- A new error code, or a code on a refusal that had none.
- A new provider, or a new capability a provider declares.
- A refusal of something that was always unsafe or wrong, where accepting
  it was a bug.

### Free to change

- Every message meant for a person: stderr text, prompts, progress and
  event lines, the wording of an error's `message`. Scripts branch on
  exit status and `code`, never on text.
- The layout of `server test`, the `server probe` text report, and
  `server baseline show`'s text output. Their exit status is frozen and
  their text is not.
- Help text and its layout.
- What `--verbose` and the API's `log` notification carry.
- The order of entries where a document does not say it is ordered.
- Everything inside the Python package. mailctl offers no Python library:
  `import mailctl` is not supported, whatever it exposes.
- The TUI (`mailctl-tui`). It is a separate package with its own version
  number (*The TUI's version*, below), and its screens, keys and options
  are not covered by mailctl's v1. It reaches mailctl only through the
  API, which is frozen.
- The provider record's observations about MXroute, which describe the
  host rather than mailctl.

### How a break is made after v1

A break waits for the next major version. When it lands, it is a **clean
break, with no aliases**. The old command, option, or setting name is
refused with a message naming its replacement, as `mxfilter` was in the
rename and the flat command names were in 0.11.0. A retired command or
option fails with exit status 2. A retired setting name is reported by
name and never read. A document key that changes raises that document's
`version`. An API change that breaks raises `protocol`.

## Cutting a tag

Versioning is `repo`-scope semver — the full policy is in
[.claude/CONVENTIONS.md](.claude/CONVENTIONS.md) › *Versioning & tagging*. In
short:

- **`v1.y.z` from 1.0.0 on.** `y` for an addition, `z` for a fix, and a
  break only in a new major version, as *What v1 promises* says.
- **No API-major alignment.** The sibling provider ties its MAJOR to the
  MXroute REST API's major; this tool speaks ManageSieve and IMAP, which have
  no vendor version to track. Do not import that policy.
- **`v1.0.0` is the tag that makes the promise in *What v1 promises*,
  above.** From it on, a break waits for a new major version. Two gates
  on it are recorded. The rename (`mxfilter` → `mailctl`, and
  `MXROUTE_*` → `MAILCTL_*`) had to land first, because a name is part of
  the promise and renaming afterwards costs a major version; it has
  landed (#45). And every refusal, the command line's own checks on its
  arguments included, had to carry a `code` before the promise freezes
  the codes; that has landed too (#352). [docs/ERROR-CODES.md][codes] lists
  them.

Steps:

1. **In a pull request**, bump `version` in `pyproject.toml`, and move the
   accumulated [CHANGELOG.md](CHANGELOG.md) entries from `## Unreleased`
   under a `## X.Y.Z` heading. `pyproject.toml` is the only file
   mailctl's version is written in: `mailctl.__version__`, and so
   `mailctl --version`, is read from the installed package's metadata
   (#106). An editable install records the version when it is installed,
   so after a bump run `uv pip install -e .` again before `mailctl
   --version` shows it.

   In the same pull request, bump the TUI's version too if *The TUI's
   version*, below, says it is due.
2. **Merge it to `master`.**
3. **Wait for `master`'s *Tests* run on the merge commit to finish
   green.** Its `Lint` and `Test` checks are what the publish gate reads,
   and the gate refuses a tag while either is still running. Take the
   merge commit from the pull request, `NUMBER` below, so this step and
   the next name that one commit even if another merge lands after it:

   ```sh
   merge=$(gh pr view NUMBER --json mergeCommit -q .mergeCommit.oid)
   gh run list --workflow test.yml --commit "$merge"
   ```

4. **Cut an annotated tag at that merge commit and push it.** The
   `release-tag` skill automates this:

   ```sh
   git fetch origin master
   git tag -a v1.1.0 -m "v1.1.0" "$merge"
   git push origin v1.1.0
   ```

5. **Watch the *Publish image* run, then check the image**, as *What a
   tag publishes* says.

## The TUI's version

The TUI (`mailctl-tui`) has a version of its own, `version` in
`clients/tui/pyproject.toml`. **It changes only in a release's
version-bump pull request**, step 1 of *Cutting a tag*, and never in the
pull request that changes the TUI (operator, 2026-12-24, [#744]).

**A release changes it only if what the TUI ships has changed since the
last release**: its code, or the dependencies it installs with. A change
to its tests, its documentation or its `dev` extra ships nothing. This
command, run on the release branch, shows what changed since the last tag:

```sh
git diff --stat "$(git describe --tags --abbrev=0)" -- \
  clients/tui/src clients/tui/pyproject.toml
```

Where `clients/tui/pyproject.toml` is listed, read its diff: only a change
to its runtime dependencies (`dependencies`), the Python it needs
(`requires-python`) or its entry points (`[project.scripts]`) ships.

**Major, minor and patch (`vMajor.Minor.Patch`) mean what they mean for
mailctl's version**, applied to what the TUI offers its user: its screens,
its keys, its command-line options, and its settings file.

- **Major**: a break, once the TUI is past `0.y.z` (below). Something the
  user relied on is gone or means something else, such as an option
  removed, a key given another action, or a setting no longer read.
- **Minor**: an addition, such as a new screen, key, option or setting.
- **Patch**: a fix, or any other shipped change that neither adds nor
  breaks anything for the user.

The largest change since the last release decides, and the version moves
once, however many changes there were: two additions and a fix are one
minor bump.

**While the TUI is at `0.y.z`, a break moves the minor**, as
[semver][semver-zero] allows before 1.0.0. Moving it to `1.0.0` is the
maintainer's explicit decision, never the result of a break, because it
starts a promise the TUI does not make today (*Free to change*).

**The two versions move separately.** A break in the TUI does not raise
mailctl's major version, since *What v1 promises* does not cover the TUI.
The TUI gets no tag of its own: it ships in mailctl's image, under
mailctl's tag.

## What a tag publishes

A pushed tag matching `vX.Y.Z` runs the *Publish image* workflow. A
pre-release tag such as `v1.2.3-rc1` does not match, and runs nothing. The
workflow's four jobs run in order, each starting only once the one before
it has passed:

1. **Gate** refuses the tag unless all three of these hold, and names
   each one that does not: the tag is `v` followed by the `version` in
   `pyproject.toml` at the tagged commit; the commit is on `master`; and
   that commit's `Lint` and `Test` checks, from a run of the *Tests*
   workflow, concluded success. A check that was cancelled, skipped,
   still running, or never ran is a refusal, and so is a check of either
   name from any other workflow. On a pass it also decides whether
   `latest` moves: only when the tag is the highest `vX.Y.Z` tagged.
2. **Push** builds the image once, for `linux/amd64` and `linux/arm64`,
   and pushes it to `ghcr.io/harleypig/mailctl` by digest, with no tag on
   it.
3. **Run** pulls that digest on each platform, and requires `--version`
   to print `mailctl X.Y.Z`. It also scans that digest with trivy and
   reports what it finds, which never holds the release back.
4. **Promote** attaches `X.Y.Z` and `X.Y` to that same digest, and
   `latest` too where Gate decided it moves, then reads each tag back to
   check it points there.

**A refused or failed run attaches no tag**, so no user is offered what it
pushed. Where the commit can still earn the release, make the failing
condition true, then re-run the publish run from its page or with
`gh run rerun`: wait for a `Test` that had not finished, and re-run, on
that same commit, one that failed for a reason outside the commit. A
tag on the wrong version, on a commit off `master`, or on a commit whose
tests fail cannot be made right on that commit: the fix is a new commit,
and so the release becomes the next version, cut by the steps above.

To find the run, and to check what it published once it is green:

```sh
gh run list --workflow publish-image.yml --limit 1
docker buildx imagetools inspect ghcr.io/harleypig/mailctl:1.1.0
docker run --rm ghcr.io/harleypig/mailctl:1.1.0 --version
```

`imagetools inspect` lists a manifest for `linux/amd64` and one for
`linux/arm64`, and the run prints `mailctl 1.1.0`.

**A tag is not free to cut early.** In the sibling provider, a pushed tag
triggers a Registry release that **cannot be unpublished**. Here it is
much the same: once Promote has passed, the image is out under its tags,
and whoever pulled it keeps it. So tag only a merged commit whose
*Tests* run is green. A tag is immutable once pushed (`git.md`): a
mistake gets a **new** tag, never a moved one.

[#282]: https://github.com/harleypig/mailctl/issues/282
[#744]: https://github.com/harleypig/mailctl/issues/744
[#746]: https://github.com/harleypig/mailctl/issues/746
[semver-zero]: https://semver.org/
[adr10]: adr/0010-one-published-image-for-every-interface.md
[codes]: docs/ERROR-CODES.md
[docker]: docs/DOCKER.md
[api-errors]: docs/API.md#errors
[scripting]: docs/SCRIPTING.md
