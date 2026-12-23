"""The GitHub Actions workflows, read as data.

actionlint checks that a workflow is valid and zizmor that it is not
unsafe; neither knows what this repository needs a workflow to do. These
tests pin the parts whose loss would still parse and still pass both: the
order *Publish image*'s jobs run in and what gates them (#497), the one
required check covering everything, and the settings every job shares
(#489, #497). Each names the break it goes red on.
"""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
FILES = sorted(WORKFLOWS.glob("*.yml"))
CHECKOUT = "actions/checkout@"


def _load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


def _needs(job):
    needs = job.get("needs", [])
    return {needs} if isinstance(needs, str) else set(needs)


def _jobs():
    for path in FILES:
        for job_id, job in _load(path.name)["jobs"].items():
            yield path.name, job_id, job


PUBLISH = _load("publish-image.yml")["jobs"]


def test_every_workflow_is_read():
    # Red if the glob matches nothing, which would pass every test below
    # that loops over the files.
    assert {p.name for p in FILES} >= {"test.yml", "publish-image.yml"}


# ----------------------------------------------------------------------------
# Publish image: nothing is pushed before the gate passes, and nothing is
# tagged before the pushed digest has run on each platform.


def test_push_needs_the_gate():
    # Red if Push stops waiting for Gate: an unearned tag would publish.
    assert "gate" in _needs(PUBLISH["push"])


def test_promote_needs_the_digest_to_have_run():
    # Red if Promote stops waiting for Run: a digest that does not start
    # would be tagged.
    assert {"push", "run-digest"} <= _needs(PUBLISH["promote"])


def test_run_needs_push():
    assert "push" in _needs(PUBLISH["run-digest"])


def _release_gate_step():
    [step] = [s for s in PUBLISH["gate"]["steps"] if s.get("id") == "gate"]
    return step


def test_the_release_gate_step_can_refuse():
    # Red if the release's gate step becomes advisory or may fail without
    # failing the job: a refused tag would publish.
    step = _release_gate_step()
    assert "--advisory" not in step["run"]
    assert "continue-on-error" not in step
    assert "continue-on-error" not in PUBLISH["gate"]
    assert step["if"] == "github.event_name == 'push'"


def test_only_a_tag_push_publishes():
    for job_id in ("push", "run-digest", "promote"):
        job = PUBLISH[job_id]
        # run-digest and promote inherit it through needs.
        gated = job.get("if") == "github.event_name == 'push'"
        assert gated or "push" in _needs(job), job_id


def test_latest_is_the_gates_decision():
    # Red if Promote goes back to latest=auto, which moves latest on every
    # release, or stops reading the gate's decision (#497).
    assert "gate" in _needs(PUBLISH["promote"])
    assert (
        PUBLISH["gate"]["outputs"]["latest"]
        == "${{ steps.gate.outputs.latest }}"
    )
    assert "--outputs" in _release_gate_step()["run"]
    [meta] = [s for s in PUBLISH["promote"]["steps"] if s.get("id") == "meta"]
    flavor = meta["with"]["flavor"].splitlines()
    assert flavor == ["latest=${{ needs.gate.outputs.latest }}"]


def test_a_dispatch_does_not_share_a_concurrency_group():
    # Red if a dispatched run on master groups on the ref again, where a
    # second dispatch would replace one still waiting.
    group = _load("publish-image.yml")["concurrency"]["group"]
    assert "workflow_dispatch' && github.run_id" in group


# ----------------------------------------------------------------------------
# Tests: the ruleset requires Lint and Test by name, and Test speaks for
# every job.


def test_the_required_checks_exist():
    names = {job["name"] for job in _load("test.yml")["jobs"].values()}
    assert {"Lint", "Test"} <= names


def test_the_test_gate_needs_every_other_job():
    # Red if a job is added to test.yml, or lint dropped, without the Test
    # gate waiting on it: a red job would then not block a merge.
    jobs = _load("test.yml")["jobs"]
    assert _needs(jobs["test"]) == set(jobs) - {"test"}
    assert jobs["test"]["if"] == "always()"


def test_the_test_gate_accepts_only_success():
    # Red if a needed job's result goes unread, or anything but success
    # passes: a matrix with a failed or cancelled version or shard reports
    # failure or cancelled, never success (#641).
    gate = _load("test.yml")["jobs"]["test"]
    read = {
        step["env"]["RESULT"]
        for step in gate["steps"]
        if step["run"] == 'test "$RESULT" = success'
    }
    assert read == {f"${{{{ needs.{job}.result }}}}" for job in _needs(gate)}


def test_the_tui_shards_cover_the_suite():
    # Red if a shard is dropped, or the count changes in some shards and
    # not others: part of the TUI's suite would stop running (#641).
    tui = _load("test.yml")["jobs"]["tui"]
    shards = tui["strategy"]["matrix"]["shard"]
    assert shards == [f"{k}/{len(shards)}" for k in range(1, len(shards) + 1)]
    [step] = [s for s in tui["steps"] if "make testtui" in s.get("run", "")]
    assert step["env"]["SHARD"] == "${{ matrix.shard }}"
    assert "--shard $SHARD" in step["run"]


# ----------------------------------------------------------------------------
# Every job, every workflow.


def test_every_job_names_one_runner_image():
    # Red if a job names ubuntu-latest, which moves under the workflow with
    # no change here, or names an image the others do not (#497).
    images = {job["runs-on"] for _, _, job in _jobs()}
    assert len(images) == 1, images
    assert not next(iter(images)).endswith("-latest")


@pytest.mark.parametrize(
    ("workflow", "job_id", "job"),
    list(_jobs()),
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_every_job_has_a_timeout(workflow, job_id, job):
    assert "timeout-minutes" in job


@pytest.mark.parametrize(
    ("workflow", "job_id", "job"),
    list(_jobs()),
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_no_checkout_keeps_its_credential(workflow, job_id, job):
    # Red if a checkout leaves the token in .git/config (#489).
    for step in job.get("steps", []):
        if step.get("uses", "").startswith(CHECKOUT):
            assert step["with"]["persist-credentials"] is False
