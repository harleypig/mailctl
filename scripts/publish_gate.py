#!/usr/bin/env python3
"""Refuse to publish the image from a commit that has not earned it.

Run by the *Publish image* workflow before anything is pushed (#489 -
publish only from a tested commit). A release tag passes only when all
three hold, and every one that does not is named:

1. the tag is ``vX.Y.Z`` and ``X.Y.Z`` is ``version`` in ``pyproject.toml``
   at the tagged commit;
2. the tagged commit is on the default branch;
3. that commit's ``Lint`` and ``Test`` checks, from a run of the
   ``Tests`` workflow (``.github/workflows/test.yml``), concluded
   ``success``. Cancelled, skipped, still running, or absent is a refusal,
   and so is a check of that name from any other workflow or app.

Needs ``git``, with the default branch fetched, and ``gh`` with a token
that can read check runs and workflow runs (``GH_TOKEN``; ``checks: read``
and ``actions: read`` in a workflow).
``--advisory`` reports the refusals and exits 0: the dry run's mode.

On a pass it also decides whether ``latest`` moves to this release: only
when its version is the highest ``vX.Y.Z`` tagged in the repository, so a
later patch to an older line leaves ``latest`` where it is. ``--outputs``
appends that decision to a file as ``latest=true`` or ``latest=false``
(``$GITHUB_OUTPUT`` in a workflow).

Exit status: 0 pass (or advisory), 1 refused, 2 could not be evaluated.
"""

import argparse
import json
import re
import subprocess
import sys
import tomllib

REQUIRED_CHECKS = ("Lint", "Test")
CHECKS_APP = "github-actions"
# The workflow the required checks must come from, by file: a workflow's
# name can be copied by another, its path cannot.
TESTS_WORKFLOW = "test.yml"
TAG = re.compile(r"v(\d+\.\d+\.\d+)")


class GateError(Exception):
    """The gate could not read what it needs, so it decides nothing."""


# ----------------------------------------------------------------------------
def run(args):
    """Return a command's stdout, or raise GateError naming the command."""

    result = subprocess.run(
        args, capture_output=True, text=True, stdin=subprocess.DEVNULL
    )

    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        reason = detail[-1] if detail else f"exit {result.returncode}"
        raise GateError(f"{' '.join(args[:2])} failed: {reason}")

    return result.stdout


# ----------------------------------------------------------------------------
def version_at(sha):
    """Return ``[project].version`` from pyproject.toml at ``sha``."""

    text = run(["git", "show", f"{sha}:pyproject.toml"])

    try:
        return tomllib.loads(text)["project"]["version"]

    except (tomllib.TOMLDecodeError, KeyError) as error:
        raise GateError(f"no version in pyproject.toml at {sha}") from error


# ----------------------------------------------------------------------------
def on_branch(sha, branch_ref):
    """Return whether ``sha`` is reachable from ``branch_ref``."""

    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, branch_ref],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )

    # 1 means "not an ancestor"; anything else is git failing to answer.
    if result.returncode not in (0, 1):
        raise GateError(
            f"git merge-base failed: {result.stderr.strip() or 'no output'}"
        )

    return result.returncode == 0


# ----------------------------------------------------------------------------
def check_runs(repo, sha, name):
    """Return the latest check runs named ``name`` on ``sha``."""

    path = (
        f"repos/{repo}/commits/{sha}/check-runs"
        f"?check_name={name}&filter=latest&per_page=100"
    )

    return json.loads(run(["gh", "api", path]))["check_runs"]


# ----------------------------------------------------------------------------
def release_version(tag):
    """Return ``vX.Y.Z`` as ``(X, Y, Z)``, or None for any other tag."""

    match = TAG.fullmatch(tag)

    if not match:
        return None

    major, minor, patch = (int(n) for n in match.group(1).split("."))
    return major, minor, patch


# ----------------------------------------------------------------------------
def is_highest(tag, tags):
    """Return whether ``tag`` is the highest release among ``tags``.

    Only ``vX.Y.Z`` tags count, compared as numbers, so v1.10.0 is above
    v1.9.0 and a pre-release is never compared. ``tag`` need not be among
    ``tags``; equal to the highest counts as highest.
    """

    mine = release_version(tag)

    if mine is None:
        return False

    others = (release_version(t) for t in tags)
    return all(v <= mine for v in others if v is not None)


# ----------------------------------------------------------------------------
def workflow_suites(repo, sha):
    """Return the check-suite ids of the Tests workflow's runs on ``sha``."""

    path = (
        f"repos/{repo}/actions/workflows/{TESTS_WORKFLOW}/runs"
        f"?head_sha={sha}&per_page=100"
    )
    runs = json.loads(run(["gh", "api", path]))["workflow_runs"]

    return {r["check_suite_id"] for r in runs}


# ----------------------------------------------------------------------------
def refusals(tag, version, on_default, runs_by_name, branch, suites):
    """Return one message per condition that does not hold.

    ``runs_by_name`` maps each required check's name to its check runs as
    the REST API returns them. Only runs GitHub Actions created in one of
    ``suites``, the Tests workflow's check suites on this commit, count: a
    check another app or another workflow posts under the same name proves
    nothing here.
    """

    found = []
    match = TAG.fullmatch(tag)

    if not match:
        found.append(f"tag {tag!r} is not vX.Y.Z")

    elif match.group(1) != version:
        found.append(
            f"version: tag {tag} but pyproject.toml at this commit says "
            f"{version}; bump pyproject.toml, merge, and tag that commit"
        )

    if not on_default:
        found.append(f"branch: the tagged commit is not on {branch}")

    for name in REQUIRED_CHECKS:
        runs = [
            r
            for r in runs_by_name.get(name, [])
            if (r.get("app") or {}).get("slug") == CHECKS_APP
            and (r.get("check_suite") or {}).get("id") in suites
        ]

        # Right after a merge an aggregate check such as Test has no run
        # yet: it starts only when its matrix jobs finish.
        if not runs:
            found.append(
                f"checks: no {name} check from the Tests workflow on this "
                "commit yet, so it may not have finished; when it has "
                "passed on this commit, re-run this workflow"
            )
            continue

        for r in runs:
            if r.get("conclusion") != "success":
                state = r.get("conclusion") or r.get("status")
                found.append(
                    f"checks: {name} is {state}, not success; when it "
                    "has passed on this commit, re-run this workflow"
                )

    return found


# ----------------------------------------------------------------------------
def main(argv=None):
    # __doc__ is None under python -OO, which strips docstrings.
    summary = (__doc__ or "publish gate").splitlines()[0]
    parser = argparse.ArgumentParser(description=summary)
    parser.add_argument("--tag", required=True, help="the release tag")
    parser.add_argument("--sha", required=True, help="the tagged commit")
    parser.add_argument("--repo", required=True, help="OWNER/REPO")
    parser.add_argument("--branch", default="master")
    parser.add_argument(
        "--branch-ref",
        help="the ref holding the branch (default: origin/BRANCH)",
    )
    parser.add_argument(
        "--advisory",
        action="store_true",
        help="report refusals but exit 0 (the dry run)",
    )
    parser.add_argument(
        "--outputs",
        help="on a pass, append latest=true|false to this file",
    )
    args = parser.parse_args(argv)

    branch_ref = args.branch_ref or f"origin/{args.branch}"

    try:
        sha = run(["git", "rev-parse", "--verify", f"{args.sha}^{{commit}}"])
        sha = sha.strip()
        version = version_at(sha)
        on_default = on_branch(sha, branch_ref)
        runs = {n: check_runs(args.repo, sha, n) for n in REQUIRED_CHECKS}
        suites = workflow_suites(args.repo, sha)
        tags = run(["git", "tag", "--list", "v*"]).split()

    except GateError as error:
        print(f"publish gate: cannot evaluate: {error}", file=sys.stderr)
        return 2

    found = refusals(args.tag, version, on_default, runs, args.branch, suites)
    subject = f"{args.tag} at {sha[:12]}"

    if not found:
        print(f"publish gate: pass: {subject} (version {version})")
        latest = is_highest(args.tag, tags)

        if latest:
            print(f"publish gate: latest: moves to {args.tag}")

        else:
            print("publish gate: latest: stays; a higher release is tagged")

        if args.outputs:
            with open(args.outputs, "a", encoding="utf-8") as out:
                out.write(f"latest={'true' if latest else 'false'}\n")

        return 0

    for message in found:
        print(f"publish gate: refused: {subject}: {message}", file=sys.stderr)

    return 0 if args.advisory else 1


if __name__ == "__main__":
    sys.exit(main())
