"""scripts/live-readonly.sh, driven against a fake mailctl.

The script is the read-only live pass, so the offline tier can check
everything about it except the account: its TAP, test selection, failure
and skip reporting, and -- the part that matters most -- that it never sends
a subcommand that could change something without ``--dry-run``.
``tests/fixtures/fake_mailctl.py`` stands in for the binary and records
every argv it is handed.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from cli_support import command_parsers

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "live-readonly.sh"
FAKE = Path(__file__).resolve().parent / "fixtures" / "fake_mailctl.py"

ALL_TESTS = [
    "test",
    "probe",
    "check-baseline",
    "list",
    "show",
    "rules",
    "folders",
    "folder-counts",
    "backup",
    "reread-bytes",
    "search",
    "search-unread",
    "search-sort",
    "senders",
    "search-like",
    "uidvalidity",
    "build-filter",
    "json",
    "view-keeps-unread",
    "mark",
    "apply",
    "apply-like",
    "add",
    "add-create-folder",
    "add-like",
    "remove-rule",
    "disable-rule",
    "subscribe",
    "create-folder",
    "rename-folder",
    "optimize-rules",
    "unchanged",
]

# Every command that changes something, by its path (#219).
MUTATING = [
    "config migrate",
    "filter add",
    "filter apply",
    "filter disable",
    "filter enable",
    "filter extend",
    "filter move",
    "filter optimize",
    "filter remove",
    "filter rename",
    "filterset activate",
    "filterset backup",
    "filterset deactivate",
    "filterset restore",
    "folder create",
    "folder rename",
    "folder subscribe",
    "folder unsubscribe",
    "mail delete",
    "mail draft discard",
    "mail draft save",
    "mail draft send",
    "mail mark",
    "mail move",
    "mail reply",
    "mail send",
    "server baseline save",
]

# Stands in for a real password; it must never reach the script's output.
SENTINEL = "s3ntinel-never-print-me"


# ----------------------------------------------------------------------------
def run(tmp_path, *args, breaks=(), binary=None):
    """Run the script; return the completed process and the recorded argvs."""
    log = tmp_path / "calls.jsonl"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "LIVECHECK_PAUSE": "0",
        "MAILCTL_BIN": str(binary or FAKE),
        "MAILCTL_PASSWORD": SENTINEL,
        "STUB_LOG": str(log),
        "STUB_BACKUP_DIR": str(tmp_path / "backups"),
        "STUB_BREAK": ",".join(breaks),
    }
    proc = subprocess.run(
        [str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    calls = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )

    return proc, calls


# ----------------------------------------------------------------------------
def guard_environment(tmp_path):
    """The guard's self-test alone, as if ``/w`` were the run's directory."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "WORK": "/w",
    }


# ----------------------------------------------------------------------------
def results(stdout):
    """The TAP result lines, as (ok, number, name, directive)."""
    pattern = re.compile(r"^(ok|not ok) (\d+) - (\S+)(?: # (.*))?$")

    return [
        (m[1] == "ok", int(m[2]), m[3], m[4])
        for m in map(pattern.match, stdout.splitlines())
        if m
    ]


# ############################################################################
# Plan, numbering, selection
# ############################################################################


# ----------------------------------------------------------------------------
def test_list_prints_every_test_name_in_order(tmp_path):
    proc, calls = run(tmp_path, "--list")

    assert proc.returncode == 0
    assert proc.stdout.split() == ALL_TESTS
    assert calls == []


# ----------------------------------------------------------------------------
def test_help_exits_zero_and_calls_nothing(tmp_path):
    proc, calls = run(tmp_path, "--help")

    assert proc.returncode == 0
    assert proc.stdout.startswith("Usage: live-readonly.sh")
    assert calls == []


# ----------------------------------------------------------------------------
def test_no_names_runs_everything_and_passes(tmp_path):
    proc, _ = run(tmp_path)

    assert proc.returncode == 0, proc.stdout
    assert proc.stdout.splitlines()[0] == f"1..{len(ALL_TESTS)}"

    got = results(proc.stdout)

    assert [(n, name) for _, n, name, _ in got] == list(
        enumerate(ALL_TESTS, start=1)
    )
    assert all(ok and directive is None for ok, _, _, directive in got)


# ----------------------------------------------------------------------------
def test_one_name_runs_only_that_test(tmp_path):
    proc, calls = run(tmp_path, "list")

    assert proc.returncode == 0
    assert proc.stdout.splitlines() == ["1..1", "ok 1 - list"]
    assert calls == [["filterset", "list"]]


# ----------------------------------------------------------------------------
def test_several_names_run_in_the_standard_order(tmp_path):
    proc, _ = run(tmp_path, "unchanged", "folders", "list")

    assert proc.returncode == 0
    assert proc.stdout.splitlines() == [
        "1..3",
        "ok 1 - list",
        "ok 2 - folders",
        "ok 3 - unchanged",
    ]


# ----------------------------------------------------------------------------
def test_an_unknown_name_is_a_usage_error_before_any_call(tmp_path):
    proc, calls = run(tmp_path, "list", "nonesuch")

    assert proc.returncode == 2
    assert proc.stdout == ""
    assert "unknown test: nonesuch" in proc.stderr
    assert calls == []


# ----------------------------------------------------------------------------
def test_a_missing_binary_bails_out(tmp_path):
    proc, _ = run(tmp_path, "list", binary=tmp_path / "no-such-mailctl")

    assert proc.returncode == 2
    assert proc.stdout.startswith("Bail out!")


# ############################################################################
# Failure and skip reporting
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fault", "name"),
    [
        ("two-active", "list"),
        ("view-marks-read", "view-keeps-unread"),
        ("drift", "unchanged"),
        ("backup-writes", "backup"),
        ("backup-writes-elsewhere", "backup"),
        ("reread-differs", "reread-bytes"),
        ("backup-writes-nothing", "reread-bytes"),
        ("like-drops-source", "search-like"),
        ("unread-lists-read", "search-unread"),
        ("sort-unordered", "search-sort"),
        ("filter-on-stdout", "build-filter"),
        ("mark-writes", "mark"),
        ("mark-reports-change", "mark"),
        ("probe-not-json", "probe"),
        ("probe-no-mail", "probe"),
        ("json-noise", "json"),
        ("counts-missing", "folder-counts"),
        ("baseline-serious", "check-baseline"),
        ("senders-unsorted", "senders"),
        ("senders-unread-over", "senders"),
        ("optimize-uploads", "optimize-rules"),
        ("optimize-no-diff", "optimize-rules"),
    ],
)
def test_a_failing_check_is_not_ok_and_the_run_exits_nonzero(
    tmp_path, fault, name
):
    proc, _ = run(tmp_path, name, breaks=[fault])

    assert proc.returncode == 1
    assert proc.stdout.splitlines()[:2] == ["1..1", f"not ok 1 - {name}"]
    assert proc.stdout.splitlines()[2].startswith("# ")


# ----------------------------------------------------------------------------
def test_a_failure_does_not_stop_the_later_tests(tmp_path):
    proc, _ = run(tmp_path, "list", "folders", breaks=["two-active"])

    assert proc.returncode == 1
    assert [ok for ok, *_ in results(proc.stdout)] == [False, True]


# ----------------------------------------------------------------------------
def test_no_unread_message_skips_view_keeps_unread(tmp_path):
    proc, calls = run(tmp_path, "view-keeps-unread", breaks=["no-unread"])

    assert proc.returncode == 0
    assert proc.stdout.splitlines() == [
        "1..1",
        "ok 1 - view-keeps-unread # SKIP no unread message among the "
        "newest 20",
    ]
    assert not any(call[0] == "view" for call in calls)


# ----------------------------------------------------------------------------
def test_the_live_password_line_passes(tmp_path):
    """``set (via file)`` is how a password file reads; only ``set`` counts."""
    proc, _ = run(tmp_path, "test")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - test"]


# ----------------------------------------------------------------------------
def test_an_unset_password_fails_test_by_name(tmp_path):
    proc, _ = run(tmp_path, "test", breaks=["password-unset"])

    assert proc.returncode == 1
    assert proc.stdout.splitlines()[1:3] == [
        "not ok 1 - test",
        "# the password is unset",
    ]


# ----------------------------------------------------------------------------
def test_probe_makes_one_call_and_passes_on_a_probe_document(tmp_path):
    proc, calls = run(tmp_path, "probe")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - probe"]
    assert calls == [["server", "probe", "--json"]]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("probe-not-json", "# server probe --json: not JSON: "),
        ("probe-no-mail", "# server probe --json: no mail section"),
    ],
)
def test_probe_names_what_is_wrong_with_the_document(tmp_path, fault, reason):
    proc, _ = run(tmp_path, "probe", breaks=[fault])

    assert proc.stdout.splitlines()[2].startswith(reason)


# ----------------------------------------------------------------------------
def test_folder_counts_makes_one_call_and_passes_on_whole_counts(tmp_path):
    """#157: one LIST-STATUS, never a count per folder."""
    proc, calls = run(tmp_path, "folder-counts")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - folder-counts"]
    assert calls == [["folder", "list", "--counts", "--json"]]


# ----------------------------------------------------------------------------
def test_folder_counts_names_the_folder_without_a_count(tmp_path):
    proc, _ = run(tmp_path, "folder-counts", breaks=["counts-missing"])

    assert proc.stdout.splitlines()[2] == (
        "# folder list --counts --json: 'INBOX.Lists' has no integer unseen"
    )


# ----------------------------------------------------------------------------
def test_senders_makes_one_call_over_thirty_days_and_passes(tmp_path):
    """#160: one search and its pages, with the top and a date bound."""
    proc, calls = run(tmp_path, "senders")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - senders"]
    assert len(calls) == 1
    assert calls[0][:3] == ["mail", "senders", "--since"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", calls[0][3])
    assert calls[0][4:] == ["--top", "5", "--json"]


# ----------------------------------------------------------------------------
def test_senders_names_the_row_out_of_order(tmp_path):
    proc, _ = run(tmp_path, "senders", breaks=["senders-unsorted"])

    assert proc.stdout.splitlines()[2] == (
        "# mail senders --json: the rows are not busiest first"
    )


# ----------------------------------------------------------------------------
def test_a_mailbox_over_the_ceiling_skips_senders(tmp_path):
    proc, calls = run(tmp_path, "senders", breaks=["senders-overcap"])

    assert proc.returncode == 0
    assert proc.stdout.splitlines()[1].startswith(
        "ok 1 - senders # SKIP more mail since "
    )
    assert len(calls) == 1


# ----------------------------------------------------------------------------
def test_a_server_without_list_status_skips_folder_counts(tmp_path):
    proc, calls = run(tmp_path, "folder-counts", breaks=["no-list-status"])

    assert proc.returncode == 0
    assert proc.stdout.splitlines() == [
        "1..1",
        "ok 1 - folder-counts # SKIP the server does not advertise "
        "LIST-STATUS",
    ]
    assert calls == [["folder", "list", "--counts", "--json"]]


# ----------------------------------------------------------------------------
def test_json_parses_three_documents_in_three_calls(tmp_path):
    """#151: one call each, no loop over the account."""
    proc, calls = run(tmp_path, "json")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - json"]
    assert calls == [
        ["mail", "search", "--json", "--limit", "3"],
        ["folder", "list", "--json"],
        ["filter", "list", "--json"],
    ]


# ----------------------------------------------------------------------------
def test_check_baseline_reads_first_then_checks_and_never_saves(tmp_path):
    proc, calls = run(tmp_path, "check-baseline")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - check-baseline"]
    assert calls == [
        ["server", "baseline", "show", "--json"],
        ["server", "baseline", "check"],
    ]


# ----------------------------------------------------------------------------
def test_check_baseline_skips_where_none_was_saved(tmp_path):
    """Red if a missing baseline fails the run, or is 'fixed' by saving."""
    proc, calls = run(tmp_path, "check-baseline", breaks=["no-baseline"])

    assert proc.returncode == 0
    assert proc.stdout.splitlines() == [
        "1..1",
        "ok 1 - check-baseline # SKIP no baseline saved ('mailctl server "
        "baseline save' records one)",
    ]
    assert calls == [["server", "baseline", "show", "--json"]]


# ----------------------------------------------------------------------------
def test_informational_drift_passes_with_its_lines_shown(tmp_path):
    proc, _ = run(tmp_path, "check-baseline", breaks=["baseline-info"])

    assert proc.returncode == 0
    assert proc.stdout.splitlines()[1] == "ok 1 - check-baseline"
    assert "#     - Sieve extensions: 'regex' is new" in proc.stdout


# ----------------------------------------------------------------------------
def test_remove_rule_reads_names_from_a_crlf_script(tmp_path):
    """The live server's script ends its lines in CRLF, and ``show`` passes
    them through; a rule name must still come out without the CR."""
    proc, calls = run(tmp_path, "remove-rule")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - remove-rule"]
    assert ["filter", "remove", "--dry-run", "keep boss"] in calls


# ----------------------------------------------------------------------------
def test_a_marker_that_does_not_parse_fails_rather_than_skips(tmp_path):
    proc, calls = run(tmp_path, "remove-rule", breaks=["bad-marker"])

    assert proc.returncode == 1
    assert proc.stdout.splitlines()[1] == "not ok 1 - remove-rule"
    assert not any(call[0] == "remove-rule" for call in calls)


# ----------------------------------------------------------------------------
def test_disable_rule_plans_both_switches_on_a_real_rule_name(tmp_path):
    proc, calls = run(tmp_path, "disable-rule")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - disable-rule"]
    assert ["filter", "disable", "--dry-run", "keep boss"] in calls
    assert ["filter", "enable", "--dry-run", "keep boss"] in calls


# ----------------------------------------------------------------------------
def test_disable_rule_fails_when_a_switch_reports_a_change(tmp_path):
    proc, _ = run(tmp_path, "disable-rule", breaks=["switch-uploads"])

    assert proc.returncode == 1
    assert proc.stdout.splitlines()[1] == "not ok 1 - disable-rule"


# ----------------------------------------------------------------------------
def test_mark_reuses_the_uid_search_found_and_only_dry_runs(tmp_path):
    proc, calls = run(tmp_path, "mark")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - mark"]
    assert calls == [
        ["mail", "search", "--limit", "1"],
        ["mail", "mark", "--dry-run", "5", "--flag"],
        ["mail", "search", "--limit", "20"],
    ]


# ############################################################################
# Safety
# ############################################################################


# ----------------------------------------------------------------------------
def test_every_mutating_call_carries_dry_run_and_none_carries_yes(tmp_path):
    proc, calls = run(tmp_path)

    assert proc.returncode == 0
    assert calls

    for call in calls:
        assert "--yes" not in call

        if is_work_backup(call):
            continue

        if " ".join(call[:2]) in MUTATING or " ".join(call[:3]) in MUTATING:
            assert "--dry-run" in call, call


# ----------------------------------------------------------------------------
def is_work_backup(call):
    """The one write the guard allows (#298): a backup into the run's own
    temp directory, which only the reread-bytes check sends."""
    return (
        call[:3] == ["filterset", "backup", "--output"]
        and len(call) == 4
        and Path(call[3]).name in ("reread-1.sieve", "reread-2.sieve")
    )


# ----------------------------------------------------------------------------
def test_the_baseline_is_taken_only_when_unchanged_is_selected(tmp_path):
    _, without = run(tmp_path, "subscribe")

    assert without == [["folder", "subscribe", "--dry-run", "INBOX"]]


# ----------------------------------------------------------------------------
def test_the_guard_list_is_every_command_that_can_change_something():
    """Derived from the parser: every write offers --dry-run, so a write
    added later and left off the guard list goes red here."""
    writes = {
        path
        for path, parser in command_parsers().items()
        if "dry_run" in {action.dest for action in parser._actions}
    }

    assert writes == set(MUTATING)


# ----------------------------------------------------------------------------
def test_the_scripts_guard_list_is_this_one():
    """The list above is what the script refuses; a copy that drifted
    would test a guard nobody runs."""
    listed = re.search(
        r"^readonly MUTATING=\(\n(.*?)^\)", SCRIPT.read_text(), re.S | re.M
    )

    assert listed
    assert re.findall(r"'([^']+)'", listed.group(1)) == MUTATING


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("line", "changed"),
    [
        ("Saved as draft 5 in 'Drafts'.", True),
        ("Removed draft 4, the earlier copy.", True),
        ("Deleted draft 5 from 'Drafts', for good.", True),
        ("Sent from me@example.com to ann@shop.example.", True),
        ("Removed 'x' from the subscription list", True),
        ("The draft will be removed from 'Drafts'.", False),
        ("[dry-run] would save this draft in 'Drafts'", False),
    ],
)
def test_the_backstop_knows_a_line_that_reports_a_change(line, changed):
    """``CHANGED_RE``, which reads the output of a dry run that was let
    through."""
    parts = re.findall(r"^CHANGED_RE\+?='(.*)'$", SCRIPT.read_text(), re.M)

    assert bool(re.search("".join(parts), line)) is changed


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", MUTATING)
def test_the_guard_refuses_a_mutating_call_without_dry_run(tmp_path, command):
    proc, calls = run(tmp_path, "--selftest-guard", *command.split(), "x")

    assert (proc.returncode, proc.stdout) == (3, "refused\n")
    assert calls == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("command", MUTATING)
def test_the_guard_allows_a_mutating_call_with_dry_run(tmp_path, command):
    proc, _ = run(
        tmp_path, "--selftest-guard", *command.split(), "--dry-run", "x"
    )

    assert (proc.returncode, proc.stdout) == (0, "allowed\n")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["filter", "add", "--dry-run", "--yes"],
        ["filterset", "list", "--yes"],
    ],
)
def test_the_guard_refuses_yes_whatever_else_is_given(tmp_path, argv):
    proc, _ = run(tmp_path, "--selftest-guard", *argv)

    assert proc.returncode == 3


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["filterset", "list"],
        ["filterset", "show"],
        ["server", "probe", "--json"],
        ["mail", "search", "--limit", "5"],
        ["mail", "view", "4"],
    ],
)
def test_the_guard_allows_read_only_calls(tmp_path, argv):
    proc, _ = run(tmp_path, "--selftest-guard", *argv)

    assert proc.returncode == 0


# ----------------------------------------------------------------------------
def test_nothing_from_the_environment_reaches_the_output(tmp_path):
    proc, _ = run(tmp_path, breaks=["two-active"])

    assert SENTINEL not in proc.stdout
    assert SENTINEL not in proc.stderr


# ----------------------------------------------------------------------------
def test_search_unread_is_one_call_with_the_state_and_date_filters(tmp_path):
    """#152: one search, asking for unread mail from the last 30 days."""
    proc, calls = run(tmp_path, "search-unread")

    assert proc.returncode == 0, proc.stdout
    assert len(calls) == 1

    (argv,) = calls

    assert argv[:3] == ["mail", "search", "--unread"]
    assert argv[3] == "--since"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", argv[4])
    assert argv[5:] == ["--limit", "5"]


# ----------------------------------------------------------------------------
def test_uidvalidity_pins_the_listed_uid_then_a_stale_one(tmp_path):
    """#204: the value and UID from one listing, a view pinned to it, and a
    view pinned to another value, which must be refused."""
    proc, calls = run(tmp_path, "uidvalidity")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - uidvalidity"]
    assert calls == [
        ["mail", "search", "--limit", "1", "--json"],
        ["mail", "view", "5", "--uidvalidity", "1727000000"],
        ["mail", "view", "5", "--uidvalidity", "1726999999"],
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("uidvalidity-null", "uidvalidity is None, not a whole number"),
        ("uidvalidity-ignored", "exited 0, not 1"),
    ],
)
def test_uidvalidity_names_what_went_wrong(tmp_path, fault, reason):
    proc, _ = run(tmp_path, "uidvalidity", breaks=[fault])

    assert proc.returncode != 0
    assert "not ok 1 - uidvalidity" in proc.stdout
    assert reason in proc.stdout


# ----------------------------------------------------------------------------
def test_search_sort_is_one_call_and_checks_the_order(tmp_path):
    """#159: one sorted search, the largest three as a document."""
    proc, calls = run(tmp_path, "search-sort")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - search-sort"]
    assert calls == [
        [
            "mail",
            "search",
            "--sort",
            "size",
            "--reverse",
            "--limit",
            "3",
            "--json",
        ]
    ]


# ----------------------------------------------------------------------------
def test_search_sort_names_sizes_out_of_order(tmp_path):
    proc, _ = run(tmp_path, "search-sort", breaks=["sort-unordered"])

    assert proc.stdout.splitlines()[2] == (
        "# mail search --sort: sizes are not largest first: [100, 5000, 800]"
    )


# ----------------------------------------------------------------------------
def test_rename_folder_plans_one_rename_of_a_real_folder(tmp_path):
    """One dry run, of the folder 'folders' listed that is neither INBOX
    nor unsubscribed, to a name nothing has."""
    proc, calls = run(tmp_path, "rename-folder")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - rename-folder"]

    (rename,) = [call for call in calls if call[:2] == ["folder", "rename"]]

    assert rename[:4] == ["folder", "rename", "--dry-run", "INBOX.Lists"]
    assert rename[4].startswith("MailctlReadonlyProbe-")


# ----------------------------------------------------------------------------
def test_rename_folder_fails_when_the_dry_run_reports_a_rename(tmp_path):
    proc, _ = run(tmp_path, "rename-folder", breaks=["rename-renames"])

    assert proc.returncode != 0
    assert "not ok 1 - rename-folder" in proc.stdout
    assert "reported a change under --dry-run" in proc.stdout


# ----------------------------------------------------------------------------
def test_optimize_rules_plans_once_and_never_applies(tmp_path):
    """#21: one dry run of the whole rule set, as a JSON plan; never
    --yes, never without --dry-run."""
    proc, calls = run(tmp_path, "optimize-rules")

    assert proc.stdout.splitlines() == ["1..1", "ok 1 - optimize-rules"]
    assert calls == [["filter", "optimize", "--dry-run", "--json"]]


# ----------------------------------------------------------------------------
def test_optimize_rules_fails_when_the_dry_run_uploads(tmp_path):
    proc, _ = run(tmp_path, "optimize-rules", breaks=["optimize-uploads"])

    assert proc.returncode != 0
    assert "reported a change under --dry-run" in proc.stdout


# ----------------------------------------------------------------------------
def test_optimize_rules_names_a_plan_without_its_diff(tmp_path):
    proc, _ = run(tmp_path, "optimize-rules", breaks=["optimize-no-diff"])

    assert proc.stdout.splitlines()[2] == (
        "# filter optimize --json: changes but no diff"
    )


# ############################################################################
# reread-bytes (#298)
# ############################################################################


# ----------------------------------------------------------------------------
def test_reread_bytes_backs_up_twice_into_its_own_dir_and_passes(tmp_path):
    """Two backups, each to a file of its own in the run's temp directory,
    and nothing else sent; the sizes are reported, and the files are gone
    once the run ends. Red if the check reads once, writes anywhere else,
    or leaves its files behind."""
    proc, calls = run(tmp_path, "reread-bytes")

    assert proc.returncode == 0, proc.stdout
    assert proc.stdout.splitlines()[:2] == ["1..1", "ok 1 - reread-bytes"]
    assert re.fullmatch(
        r"# two reads match: (\d+) and \1 bytes", proc.stdout.splitlines()[2]
    )
    assert [call[:3] for call in calls] == [
        ["filterset", "backup", "--output"]
    ] * 2

    first, second = (Path(call[3]) for call in calls)

    assert first.parent == second.parent
    assert first != second
    assert not first.parent.exists()


# ----------------------------------------------------------------------------
def test_reread_bytes_names_the_sizes_when_the_reads_differ(tmp_path):
    """CRLF then LF: the same script to a parser, not to require_unchanged."""
    proc, _ = run(tmp_path, "reread-bytes", breaks=["reread-differs"])

    assert proc.returncode == 1
    assert re.fullmatch(
        r"# two reads of the unchanged filter set differ: \d+ and \d+ bytes",
        proc.stdout.splitlines()[2],
    )


# ----------------------------------------------------------------------------
def test_reread_bytes_never_prints_the_filter_set(tmp_path):
    """Pass or fail, only sizes: the script says who the user mails."""
    for breaks in ((), ("reread-differs",)):
        proc, _ = run(tmp_path, "reread-bytes", breaks=breaks)

        assert "boss@example.com" not in proc.stdout + proc.stderr


# ----------------------------------------------------------------------------
def test_reread_bytes_skips_where_the_backup_root_refuses_it(tmp_path):
    proc, calls = run(tmp_path, "reread-bytes", breaks=["backup-root-refused"])

    assert proc.returncode == 0
    assert proc.stdout.splitlines() == [
        "1..1",
        "ok 1 - reread-bytes # SKIP MAILCTL_BACKUP_ROOT keeps the backups "
        "out of the run's temp directory",
    ]
    assert len(calls) == 1


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("output", "verdict"),
    [
        ("/w/reread-1.sieve", "allowed\n"),
        ("/elsewhere/reread-1.sieve", "refused\n"),
        ("/wx/reread-1.sieve", "refused\n"),
        ("/w/sub/reread-1.sieve", "refused\n"),
        ("/w/../reread-1.sieve", "refused\n"),
        ("/w/..", "refused\n"),
        ("/w/", "refused\n"),
    ],
)
def test_the_guard_allows_a_backup_only_into_the_runs_own_dir(
    tmp_path, output, verdict
):
    """The guard's one exception, read with WORK=/w: a file directly in the
    run's temp directory, and nowhere else, not even below it."""
    proc = subprocess.run(
        [
            str(SCRIPT),
            "--selftest-guard",
            "filterset",
            "backup",
            "--output",
            output,
        ],
        env=guard_environment(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.stdout == verdict


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["filterset", "backup", "-o", "/w/reread-1.sieve"],
        ["filterset", "backup", "--output=/w/reread-1.sieve"],
        ["filterset", "backup", "--output", "/w/a", "--backup-dir", "/x"],
        ["filterset", "restore", "--output", "/w/a"],
    ],
)
def test_the_guards_exception_is_one_argv_shape(tmp_path, argv):
    proc = subprocess.run(
        [str(SCRIPT), "--selftest-guard", *argv],
        env=guard_environment(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.stdout == "refused\n"


# ----------------------------------------------------------------------------
def test_the_guards_exception_needs_a_work_dir(tmp_path):
    """No WORK, no exception: the hidden self-test runs before one is made."""
    proc, _ = run(
        tmp_path,
        "--selftest-guard",
        "filterset",
        "backup",
        "--output",
        "/reread-1.sieve",
    )

    assert proc.stdout == "refused\n"


# ############################################################################
# --env-file (#325)
# ############################################################################

# Stands in for a password held in an env file. The fake never opens the
# file either, so this reaching the output could only be the script reading
# it.
ENV_SENTINEL = "env-s3ntinel-never-print-me"


# ----------------------------------------------------------------------------
def env_file(tmp_path, name="account.env"):
    """An env file holding the sentinel and a line that leaves a marker
    behind if anything runs the file as shell; return both paths. Mode
    0600, as mailctl requires of one holding a password."""
    path = tmp_path / name
    marker = tmp_path / f"{name}.sourced"
    path.write_text(f"MAILCTL_PASSWORD={ENV_SENTINEL}\ntouch {marker}\n")
    path.chmod(0o600)

    return path, marker


# ----------------------------------------------------------------------------
def test_env_file_reaches_every_call_before_its_command(tmp_path):
    """Red if run_mailctl drops ENV_ARGS, or puts them after the command's
    own arguments. The dry-run check on the rest of each call is the
    guard still holding with the option in front of it."""
    path, _ = env_file(tmp_path)
    proc, calls = run(tmp_path, "--env-file", str(path))

    assert proc.returncode == 0, proc.stdout
    assert calls

    for call in calls:
        assert call[:2] == ["--env-file", str(path)], call

        rest = call[2:]

        assert "--env-file" not in rest, call
        assert "--yes" not in rest

        if is_work_backup(rest):
            continue

        if " ".join(rest[:2]) in MUTATING or " ".join(rest[:3]) in MUTATING:
            assert "--dry-run" in rest, call


# ----------------------------------------------------------------------------
def test_the_equals_spelling_is_passed_as_two_words(tmp_path):
    path, _ = env_file(tmp_path)
    proc, calls = run(tmp_path, f"--env-file={path}", "list")

    assert proc.returncode == 0, proc.stdout
    assert calls == [["--env-file", str(path), "filterset", "list"]]


# ----------------------------------------------------------------------------
def test_help_names_the_env_file_option(tmp_path):
    proc, calls = run(tmp_path, "--help")

    assert proc.returncode == 0
    options = proc.stdout.split("Options:")[1].splitlines()

    assert any(line.startswith("  --env-file PATH ") for line in options)
    assert calls == []


# ----------------------------------------------------------------------------
def test_without_env_file_no_call_carries_one(tmp_path):
    """Red if ENV_ARGS is filled in when the option was not given."""
    proc, calls = run(tmp_path)

    assert proc.returncode == 0, proc.stdout
    assert calls
    assert not any(
        arg == "--env-file" or arg.startswith("--env-file=")
        for call in calls
        for arg in call
    )


# ----------------------------------------------------------------------------
def test_the_later_env_file_wins(tmp_path):
    """Red if the first is kept. The first names no file at all, so this
    also shows only the path in force is checked, as mailctl ignores an
    overridden one."""
    path, _ = env_file(tmp_path)
    proc, calls = run(
        tmp_path,
        "--env-file",
        str(tmp_path / "no-such.env"),
        "list",
        "--env-file",
        str(path),
    )

    assert proc.returncode == 0, proc.stderr
    assert calls == [["--env-file", str(path), "filterset", "list"]]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_an_env_file_that_is_not_a_file_is_refused_before_any_call(
    tmp_path, kind
):
    """Red if the check is dropped (the calls happen, and mailctl would
    refuse each test in turn) or accepts a directory."""
    path = tmp_path / "account.env"

    if kind == "directory":
        path.mkdir()

    proc, calls = run(tmp_path, "--env-file", str(path), "list")

    assert proc.returncode == 2
    assert proc.stdout == ""
    assert str(path) in proc.stderr
    assert calls == []


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("list", "--env-file"), "--env-file needs a PATH"),
        (("list", "--env-file="), "env file is not a readable file: \n"),
    ],
    ids=["no-argument", "empty-value"],
)
def test_env_file_without_a_path_is_a_usage_error(tmp_path, args, message):
    """Red if a trailing --env-file reads past the argv (set -u ends the
    script with 1, not 2) or an empty value is passed on."""
    proc, calls = run(tmp_path, *args)

    assert proc.returncode == 2
    assert proc.stdout == ""
    assert message in proc.stderr
    assert calls == []


# ----------------------------------------------------------------------------
def test_the_script_never_reads_the_env_file(tmp_path):
    """Red if the script sources the file (the marker appears) or prints
    any of it (the sentinel appears), on a passing run and on failing
    ones, whose diagnostics quote mailctl's output."""
    path, marker = env_file(tmp_path)

    for breaks in ((), ("two-active",), ("probe-not-json",)):
        proc, _ = run(tmp_path, "--env-file", str(path), breaks=breaks)

        assert ENV_SENTINEL not in proc.stdout
        assert ENV_SENTINEL not in proc.stderr

    assert not marker.exists()
