"""Checking, planning, and uploading rules, driven as a front-end would.

No argparse and no stdout here: every test builds plain inputs, calls
the utility, and asserts on what comes back and on what the fakes were
asked to do.

The Sieve side is a session-level fake (``FakeSieveSession``); the IMAP
side is the real ``ImapSession`` over the ``FakeIMAPClient`` double from
conftest, so folder normalization and planning run for real.
"""

from dataclasses import replace
from datetime import date

import pytest
from utilities_support import (
    NO_MAILBOX,
    FakeSieveSession,
    criteria,
    mxroute,
)

from mailctl import MailctlError, utilities
from mailctl.cli import error_text
from mailctl.components.managesieve import rule_names
from mailctl.config import Config
from mailctl.criteria import Criteria
from mailctl.providers.mxroute import MxrouteDialect
from mailctl.providers.mxroute.sieve import (
    merge_rule,
    parse_script,
    render_script,
)
from mailctl.utilities.folders import (
    FOLDER_EXISTS,
    FOLDER_MISSING,
    FOLDER_SIEVE_CREATES,
)
from mailctl.utilities.rules import (
    COPY,
    DELETE,
    DISCARD,
    FILEINTO,
    FLAG,
    KEEP,
    LEAVE,
    MOVE,
    PLACE_AFTER,
    PLACE_BEFORE,
    PLACE_FIRST,
    STOP,
    UNFLAG,
    ActionSpec,
    ActionStep,
    Placement,
    RuleRequest,
)

# ############################################################################
# Reading the account
# ############################################################################


# ----------------------------------------------------------------------------
def test_read_rules_returns_rules_in_order_with_findings(sessions):
    report = utilities.rules.read_rules(sessions)

    assert report.script == "managesieve"
    assert [rule.name for rule in report.rules] == [
        "keep-boss",
        "bin-the-noise",
    ]
    assert report.findings == []


# ----------------------------------------------------------------------------
def test_describe_rules_says_what_each_rule_does_in_neutral_steps(sessions):
    """One entry per read rule, in its order, from the dialect (#259)."""
    report = utilities.rules.read_rules(sessions)
    described = utilities.rules.describe_rules(sessions, report.rules)

    assert [[step.kind for step in steps] for steps in described] == [
        [FILEINTO, FLAG, STOP],
        [FILEINTO, STOP],
    ]


# ----------------------------------------------------------------------------
def test_a_filter_another_client_wrote_names_its_folder_and_flag(sessions):
    """The fixture is Roundcube's own script: a filter read back names the
    folder it files into and the flag it sets, and the steps keep one per
    action (#504). Red if an argument is dropped on the way, as it was."""
    report = utilities.rules.read_rules(sessions)
    described = utilities.rules.describe_rules(sessions, report.rules)

    assert described == [
        (
            ActionStep(FILEINTO, "INBOX.Boss"),
            ActionStep(FLAG, "\\Flagged"),
            ActionStep(STOP),
        ),
        (ActionStep(FILEINTO, "INBOX.Noise"), ActionStep(STOP)),
    ]
    assert [len(steps) for steps in described] == [
        len(rule.actions) for rule in report.rules
    ]


# Every kind of step a filter read back can take, each with what it acts
# with: a folder created as mail arrives, flags set and removed (one and
# several), a discard, a keep, a stop, and a folder whose name needs
# escaping in the filter set's own language.
EVERY_STEP = """require ["fileinto","imap4flags","mailbox"];
# rule:[file]
if header :contains "from" "a" { fileinto :create "Lists.Git\\"Hub"; stop; }
# rule:[flag]
if header :contains "from" "b" {
  addflag ["\\\\Seen", "$Work"];
  removeflag "\\\\Flagged";
}
# rule:[discard]
if header :contains "from" "c" { discard; stop; }
# rule:[keep]
if header :contains "from" "d" { keep; }
"""


# ----------------------------------------------------------------------------
def test_every_step_names_what_it_acts_with():
    """File, flag, unflag, discard, keep and stop, each read back from the
    server with its argument, escaping undone once (#504)."""
    session = mxroute(sieve=FakeSieveSession(script=EVERY_STEP))
    report = utilities.rules.read_rules(session)

    assert utilities.rules.describe_rules(session, report.rules) == [
        (
            ActionStep(FILEINTO, 'Lists.Git"Hub', creates=True),
            ActionStep(STOP),
        ),
        (ActionStep(FLAG, "\\Seen $Work"), ActionStep(UNFLAG, "\\Flagged")),
        (ActionStep(DISCARD), ActionStep(STOP)),
        (ActionStep(KEEP),),
    ]


# ############################################################################
# Actions
# ############################################################################


# ----------------------------------------------------------------------------
def test_redirect_is_refused_with_the_forwarder_pointer():
    with pytest.raises(MailctlError, match=r"(?i)forward"):
        utilities.rules.reject_actions(Config(), ["redirect"])


# ----------------------------------------------------------------------------
def test_an_unimplemented_action_is_refused_as_our_choice():
    with pytest.raises(MailctlError, match="conservative choice of ours"):
        utilities.rules.reject_actions(Config(), ["vacation"])


# ----------------------------------------------------------------------------
def test_nothing_refused_when_nothing_refused_was_asked_for():
    assert utilities.rules.reject_actions(Config(), []) is None


# ----------------------------------------------------------------------------
def test_required_extensions_follow_the_actions():
    spec = ActionSpec(fileinto="Lists", flags=("\\Seen",))

    assert MxrouteDialect.required_features(spec, "INBOX.Lists", True) == {
        "fileinto",
        "imap4flags",
        "mailbox",
    }
    assert (
        MxrouteDialect.required_features(ActionSpec(discard=True), "", False)
        == set()
    )


# ----------------------------------------------------------------------------
def test_a_default_folder_needs_fileinto_like_an_explicit_one(imap_config):
    """The folder can come from config; the rule still files into it."""
    imap_config.default_folder = "Lists"
    live = mxroute(sieve=FakeSieveSession(caps=["imap4flags"]))

    folder = utilities.folders.plan_folder(live, imap_config, None)

    assert utilities.rules.missing_extensions(live, ActionSpec(), folder) == [
        "fileinto"
    ]


# ----------------------------------------------------------------------------
def test_the_default_rule_name_is_derived_from_the_first_criterion():
    assert (
        utilities.rules.default_rule_name(criteria())
        == "from-noreply-github-com"
    )


# ----------------------------------------------------------------------------
def test_a_body_only_rule_is_named_after_its_body():
    terms = Criteria()
    terms.add_body("Build Failed!")

    assert utilities.rules.default_rule_name(terms) == "body-build-failed"


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "given",
    [
        {"since": date(2026, 9, 1)},
        {"older_than": 30},
        {"unread": True},
        {"flagged": True},
    ],
    ids=lambda given: next(iter(given)),
)
def test_a_rule_testing_date_or_state_is_refused_before_connecting(given):
    """#152: checked by check_rule, which needs no session, so a front-end
    refuses it before any login -- and plan_rule refuses it again for a
    caller that skipped the check."""
    built = Criteria(**given)
    built.add("From", "noreply@github.com")
    request = RuleRequest(built, ActionSpec("Lists"))

    with pytest.raises(MailctlError, match="cannot test") as caught:
        utilities.rules.check_rule(Config(), request)

    assert "'mailctl filter apply'" not in str(caught.value)
    assert "'mailctl filter apply'" in error_text(caught.value)


# ----------------------------------------------------------------------------
def test_plan_rule_refuses_date_or_state_too(sessions, imap_config):
    built = Criteria(unread=True)
    built.add("From", "noreply@github.com")
    request = RuleRequest(built, ActionSpec("Lists"))
    folder = utilities.folders.plan_folder(sessions, imap_config, "Lists")

    with pytest.raises(MailctlError, match="given: unread"):
        utilities.rules.plan_rule(sessions, imap_config, request, folder)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("Café", "subject-café", id="accented"),
        pytest.param("Cafe\u0301 Menu", "subject-café-menu", id="combining"),
        pytest.param("Ünïcödé_Test", "subject-ünïcödé-test", id="underscore"),
        pytest.param("会議 のお知らせ", "subject-会議-のお知らせ", id="cjk"),
    ],
)
def test_the_default_rule_name_keeps_non_ascii_letters(value, expected):
    """``Café`` used to become ``subject-caf`` (#118)."""
    name = utilities.rules.default_rule_name(criteria("Subject", value))

    assert name == expected


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["Café", "会議のお知らせ"])
def test_a_non_ascii_default_name_round_trips_through_the_script(value):
    """The name written into ``# rule:[...]`` is the name read back."""
    terms = criteria("Subject", value)
    name = utilities.rules.default_rule_name(terms)

    merged = merge_rule(
        "",
        name,
        terms.sieve_conditions(),
        [("fileinto", "INBOX.Archive"), ("stop",)],
        terms.sieve_matchtype(),
    )

    assert f"# rule:[{name}]" in merged
    rendered = render_script(parse_script(merged))

    assert rule_names(parse_script(merged)) == [name]
    assert f"# rule:[{name}]" in rendered
    assert rule_names(parse_script(rendered)) == [name]


# ############################################################################
# Adding and removing rules
# ############################################################################


# ----------------------------------------------------------------------------
def folder_for(sessions, config, name: str | None = "Lists"):
    return utilities.folders.plan_folder(sessions, config, name)


# ----------------------------------------------------------------------------
def test_plan_rule_merges_without_touching_the_server(
    sessions, imap_config, fake_sieve, reparse
):
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))

    plan = utilities.rules.plan_rule(
        sessions, imap_config, request, folder_for(sessions, imap_config)
    )

    assert plan.script == "managesieve"
    assert plan.name == "from-noreply-github-com"
    assert rule_names(parse_script(plan.after)) == [
        "keep-boss",
        "bin-the-noise",
        "from-noreply-github-com",
    ]
    assert "noreply@github.com" in plan.diff.text
    assert fake_sieve.names() == ["get_script"]

    reparse(plan.after)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("spec", "stop", "disposition", "usual"),
    [
        (ActionSpec(fileinto="Lists"), True, MOVE, True),
        (ActionSpec(fileinto="Lists", stop=False), False, MOVE, True),
        (ActionSpec(fileinto="Lists", keep=True), True, COPY, True),
        (ActionSpec(flags=("\\Seen",)), True, LEAVE, False),
        (ActionSpec(flags=("\\Seen",), stop=False), False, LEAVE, False),
        (ActionSpec(discard=True), True, DELETE, True),
    ],
)
def test_the_plan_says_whether_it_stops_and_whether_that_is_usual(
    sessions, imap_config, spec, stop, disposition, usual
):
    """The default stays the ``stop`` capability's (the CLI's promise);
    beside it the plan carries what the filter does and the provider's
    usual for that (#510). Red if the default moves to the usual, or the
    usual is read for the wrong kind of filter."""
    folder = folder_for(sessions, imap_config, spec.fileinto)
    plan = utilities.rules.plan_rule(
        sessions, imap_config, RuleRequest(criteria(), spec), folder
    )

    assert (plan.stop, plan.disposition, plan.usual_stop) == (
        stop,
        disposition,
        usual,
    )
    assert ("stop",) in plan.actions if stop else ("stop",) not in plan.actions


# ----------------------------------------------------------------------------
def test_a_provider_declaring_no_usual_gives_none(sessions):
    """No declaration is no usual, never a guess (#510)."""
    stopless = replace(
        sessions.provider,
        capabilities=replace(sessions.capabilities, usual_stop={}),
    )

    assert (
        utilities.rules.usual_stop(stopless, ActionSpec(fileinto="x"), "x")
        is None
    )


# ----------------------------------------------------------------------------
def test_on_an_empty_account_the_default_script_name_is_used(
    imap_session, imap_config
):
    live = mxroute(FakeSieveSession(active=None), imap_session)
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))

    plan = utilities.rules.plan_rule(
        live, imap_config, request, folder_for(live, imap_config)
    )

    assert plan.script == utilities.scripts.DEFAULT_SCRIPT_NAME
    assert plan.before == ""
    assert plan.script == "mailctl"


# ----------------------------------------------------------------------------
def test_an_inactive_old_name_script_is_reused_not_duplicated(
    imap_session, imap_config
):
    """A script mailctl wrote as 'mxfilter' is still ours: with nothing
    active it is picked up again rather than a 'mailctl' made beside it."""
    sieve = FakeSieveSession(
        script="# rule:[old]\n", active=None, others=["mxfilter"]
    )
    live = mxroute(sieve, imap_session)
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))

    plan = utilities.rules.plan_rule(
        live, imap_config, request, folder_for(live, imap_config)
    )

    assert plan.script == "mxfilter"
    assert plan.before == "# rule:[old]\n"
    assert ("get_script", "mxfilter") in sieve.calls


# ----------------------------------------------------------------------------
def test_an_active_old_name_script_stays_the_one_edited(
    imap_session, imap_config
):
    live = mxroute(FakeSieveSession(active="mxfilter"), imap_session)
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))

    plan = utilities.rules.plan_rule(
        live, imap_config, request, folder_for(live, imap_config)
    )

    assert plan.script == "mxfilter"


# ----------------------------------------------------------------------------
def test_a_rule_that_does_nothing_is_refused(sessions, imap_config):
    request = RuleRequest(criteria(), ActionSpec())

    with pytest.raises(MailctlError, match="no action requested"):
        utilities.rules.plan_rule(
            sessions,
            imap_config,
            request,
            folder_for(sessions, imap_config, None),
        )


# ----------------------------------------------------------------------------
def test_a_duplicate_name_is_refused_without_replace(sessions, imap_config):
    request = RuleRequest(
        criteria(), ActionSpec(fileinto="Lists"), name="keep-boss"
    )

    with pytest.raises(MailctlError, match="already exists"):
        utilities.rules.plan_rule(
            sessions, imap_config, request, folder_for(sessions, imap_config)
        )


# ----------------------------------------------------------------------------
def test_the_plan_judges_the_rule_where_it_will_land(sessions, imap_config):
    """First, a rule matching everything keep-boss matches starves it."""
    request = RuleRequest(
        criteria("from", "boss@example.com"),
        ActionSpec(fileinto="Lists"),
        name="grab-boss",
        placement=Placement(PLACE_FIRST),
    )

    plan = utilities.rules.plan_rule(
        sessions, imap_config, request, folder_for(sessions, imap_config)
    )

    assert "keep-boss" in {
        finding.narrow for finding in plan.placement.starves
    }


# ----------------------------------------------------------------------------
def test_missing_extensions_are_read_from_the_server(imap_config):
    live = mxroute(sieve=FakeSieveSession(caps=["fileinto"]))
    spec = ActionSpec(fileinto="Lists", flags=("\\Seen",))

    folder = utilities.folders.plan_folder(live, imap_config, "Lists")

    assert utilities.rules.missing_extensions(live, spec, folder) == [
        "imap4flags"
    ]


# ----------------------------------------------------------------------------
def test_an_upload_backs_up_first_and_reports_each_step(
    sessions, imap_config, fake_sieve, tmp_path
):
    imap_config.backup_dir = tmp_path / "backups"
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))
    plan = utilities.rules.plan_rule(
        sessions, imap_config, request, folder_for(sessions, imap_config)
    )

    events = []

    path = utilities.rules.execute_script_change(
        sessions, imap_config, plan, events.append
    )

    assert path.read_bytes() == plan.before.encode()
    assert [type(event) for event in events] == [
        utilities.events.ScriptBackedUp,
        utilities.events.ScriptUploaded,
    ]
    assert events[0].path == path
    assert fake_sieve.names()[-3:] == [
        "check_script",
        "put_script",
        "set_active",
    ]


# ----------------------------------------------------------------------------
def test_a_rejected_upload_still_leaves_and_announces_the_backup(
    sessions, imap_config, fake_sieve, tmp_path
):
    imap_config.backup_dir = tmp_path / "backups"
    fake_sieve.reject = True
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))
    plan = utilities.rules.plan_rule(
        sessions, imap_config, request, folder_for(sessions, imap_config)
    )

    events = []

    with pytest.raises(MailctlError, match="rejected"):
        utilities.rules.execute_script_change(
            sessions, imap_config, plan, events.append
        )

    assert [type(event) for event in events] == [
        utilities.events.ScriptBackedUp
    ]
    assert events[0].path.exists()
    assert "put_script" not in fake_sieve.names()


# ----------------------------------------------------------------------------
def test_a_removal_is_planned_without_touching_the_server(
    sessions, fake_sieve
):
    plan = utilities.rules.plan_removal(sessions, "keep-boss")

    assert rule_names(parse_script(plan.after)) == ["bin-the-noise"]
    assert "put_script" not in fake_sieve.names()


# ----------------------------------------------------------------------------
def test_removing_from_an_empty_script_or_an_unknown_rule_is_refused(
    sessions,
):
    with pytest.raises(MailctlError, match="no filter named"):
        utilities.rules.plan_removal(sessions, "phantom")

    empty = mxroute(sieve=FakeSieveSession(script=""))

    with pytest.raises(MailctlError, match="is empty"):
        utilities.rules.plan_removal(empty, "keep-boss")


# ############################################################################
# Which script ends up active (#53)
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "active", "requested", "expected"),
    [
        ("managesieve", "managesieve", False, True),
        ("spare", "managesieve", False, False),
        ("spare", "managesieve", True, True),
        ("spare", None, False, True),
    ],
)
def test_only_the_active_script_or_an_explicit_ask_activates(
    name, active, requested, expected
):
    assert utilities.scripts.activates(name, active, requested) is expected


# ----------------------------------------------------------------------------
def test_editing_another_script_leaves_the_active_one_running(
    imap_config, tmp_path, roundcube_script
):
    imap_config.backup_dir = tmp_path
    fake = FakeSieveSession(script=roundcube_script, others=["spare"])
    live = mxroute(sieve=fake)

    plan = utilities.rules.plan_removal(live, "keep-boss", script="spare")

    assert (plan.script, plan.active, plan.activate) == (
        "spare",
        "managesieve",
        False,
    )

    events = []
    utilities.rules.execute_script_change(
        live, imap_config, plan, events.append
    )

    assert "set_active" not in fake.names()
    assert fake.calls[-1][:2] == ("put_script", "spare")
    assert events[-1] == utilities.events.ScriptUploaded(
        "spare", activated=False
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["rule", "removal", "move"])
def test_activate_switches_the_running_script_when_asked(
    kind, imap_config, imap_session, tmp_path, roundcube_script
):
    imap_config.backup_dir = tmp_path
    fake = FakeSieveSession(script=roundcube_script, others=["spare"])
    live = mxroute(sieve=fake, imap=imap_session)

    if kind == "rule":
        request = RuleRequest(
            criteria(),
            ActionSpec(fileinto="Lists"),
            script="spare",
            activate=True,
        )
        plan = utilities.rules.plan_rule(
            live, imap_config, request, folder_for(live, imap_config)
        )

    elif kind == "removal":
        plan = utilities.rules.plan_removal(
            live, "keep-boss", "spare", activate=True
        )

    else:
        plan = utilities.rules.plan_move(
            live, "bin-the-noise", Placement(PLACE_FIRST), "spare", True
        )

    events = []
    utilities.rules.execute_script_change(
        live, imap_config, plan, events.append
    )

    assert fake.calls[-1] == ("set_active", "spare")
    assert events[-1] == utilities.events.ScriptUploaded(
        "spare", activated=True
    )


# ----------------------------------------------------------------------------
def test_with_no_active_script_the_edited_one_is_activated(
    sessions, imap_config, tmp_path
):
    imap_config.backup_dir = tmp_path
    sessions.transport.sieve.active = None
    request = RuleRequest(criteria(), ActionSpec(fileinto="Lists"))

    plan = utilities.rules.plan_rule(
        sessions, imap_config, request, folder_for(sessions, imap_config)
    )

    assert plan.activate
    utilities.rules.execute_script_change(sessions, imap_config, plan)
    assert sessions.transport.sieve.calls[-1] == ("set_active", plan.script)


# ############################################################################
# Moving a rule
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_move_changes_the_order_and_nothing_else(
    sessions, fake_sieve, reparse
):
    plan = utilities.rules.plan_move(
        sessions, "bin-the-noise", Placement(PLACE_FIRST)
    )

    assert (plan.from_index, plan.to_index, plan.count) == (1, 0, 2)
    assert plan.changes
    assert rule_names(parse_script(plan.after)) == [
        "bin-the-noise",
        "keep-boss",
    ]
    assert "put_script" not in fake_sieve.names()

    before = {
        r.name: (r.tests, r.actions)
        for r in MxrouteDialect.read_rules(plan.before)
    }
    after = {
        r.name: (r.tests, r.actions)
        for r in MxrouteDialect.read_rules(plan.after)
    }

    assert before == after
    reparse(plan.after)


# ----------------------------------------------------------------------------
def test_moving_a_broad_rule_first_reports_what_it_starves(imap_config):
    script = (
        'require ["fileinto"];\n'
        "# rule:[announce]\n"
        'if header :contains "to" "announce@lists.example.com" '
        '{ fileinto "A"; stop; }\n'
        "# rule:[all-lists]\n"
        'if header :contains "to" "@lists.example.com" '
        '{ fileinto "L"; stop; }\n'
    )
    live = mxroute(sieve=FakeSieveSession(script=script))

    plan = utilities.rules.plan_move(live, "all-lists", Placement(PLACE_FIRST))

    assert {f.narrow for f in plan.placement.starves} == {"announce"}
    assert plan.placement.dead_on_arrival == []


# ----------------------------------------------------------------------------
def test_a_move_to_where_the_rule_already_is_changes_nothing(sessions):
    plan = utilities.rules.plan_move(
        sessions, "keep-boss", Placement(PLACE_FIRST)
    )

    assert not plan.changes


# ----------------------------------------------------------------------------
def test_moving_an_unknown_rule_or_against_an_unknown_anchor_is_refused(
    sessions,
):
    with pytest.raises(MailctlError, match="no filter named 'phantom'"):
        utilities.rules.plan_move(sessions, "phantom", Placement(PLACE_FIRST))

    with pytest.raises(MailctlError, match="Known filters"):
        utilities.rules.plan_move(
            sessions, "keep-boss", Placement(PLACE_AFTER, "phantom")
        )

    with pytest.raises(MailctlError, match="has no position"):
        utilities.rules.plan_move(
            sessions, "keep-boss", Placement(PLACE_BEFORE, "keep-boss")
        )


# ----------------------------------------------------------------------------
def test_an_executed_move_is_backed_up_and_uploaded(
    sessions, imap_config, fake_sieve, tmp_path
):
    imap_config.backup_dir = tmp_path
    plan = utilities.rules.plan_move(
        sessions, "bin-the-noise", Placement(PLACE_FIRST)
    )

    utilities.rules.execute_script_change(sessions, imap_config, plan)

    assert fake_sieve.names()[-3:] == [
        "check_script",
        "put_script",
        "set_active",
    ]
    assert len(list(tmp_path.iterdir())) == 1


# ############################################################################
# Switching a rule off and on (#158)
# ############################################################################


# ----------------------------------------------------------------------------
def test_disabling_is_planned_without_touching_the_server(
    sessions, fake_sieve, reparse
):
    plan = utilities.rules.plan_switch(sessions, "keep-boss", enable=False)

    assert plan.changes
    assert 'if false # header :contains "from"' in plan.after
    assert rule_names(parse_script(plan.after)) == [
        "keep-boss",
        "bin-the-noise",
    ]
    assert [
        rule.disabled for rule in MxrouteDialect.read_rules(plan.after)
    ] == [
        True,
        False,
    ]
    assert "put_script" not in fake_sieve.names()
    reparse(plan.after)


# ----------------------------------------------------------------------------
def test_a_switch_backs_up_before_it_uploads(
    sessions, imap_config, fake_sieve, tmp_path
):
    imap_config.backup_dir = tmp_path / "backups"
    plan = utilities.rules.plan_switch(sessions, "keep-boss", enable=False)

    path = utilities.rules.execute_script_change(sessions, imap_config, plan)

    assert path.read_bytes() == plan.before.encode()
    assert fake_sieve.calls[-2][:3] == (
        "put_script",
        "managesieve",
        plan.after,
    )


# ----------------------------------------------------------------------------
def test_enabling_restores_what_disabling_took_away(sessions):
    off = utilities.rules.plan_switch(sessions, "keep-boss", enable=False)
    again = mxroute(sieve=FakeSieveSession(script=off.after))

    on = utilities.rules.plan_switch(again, "keep-boss", enable=True)

    assert render_script(parse_script(on.after)) == render_script(
        parse_script(off.before)
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("enable", [False, True], ids=["disable", "enable"])
def test_a_rule_already_in_that_state_changes_nothing(sessions, enable):
    source = sessions.transport.read_rule_set("managesieve")

    if not enable:
        source = MxrouteDialect.disable_rule(source, "keep-boss")

    live = mxroute(sieve=FakeSieveSession(script=source))
    plan = utilities.rules.plan_switch(live, "keep-boss", enable=enable)

    assert not plan.changes
    assert plan.after == plan.before


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("enable", [False, True], ids=["disable", "enable"])
def test_switching_an_unknown_rule_or_an_empty_script_is_refused(
    sessions, enable
):
    with pytest.raises(MailctlError, match="no filter named 'phantom'"):
        utilities.rules.plan_switch(sessions, "phantom", enable=enable)

    empty = mxroute(sieve=FakeSieveSession(script=""))

    with pytest.raises(MailctlError, match="is empty"):
        utilities.rules.plan_switch(empty, "keep-boss", enable=enable)


# ############################################################################
# Renaming a rule (#216)
# ############################################################################


# ----------------------------------------------------------------------------
def test_a_rename_changes_the_name_line_and_nothing_else(sessions, fake_sieve):
    plan = utilities.rules.plan_rename(sessions, "keep-boss", "The boss")

    assert plan.changes
    assert plan.after == plan.before.replace(
        "# rule:[keep-boss]", "# rule:[The boss]"
    )
    assert rule_names(parse_script(plan.after)) == [
        "The boss",
        "bin-the-noise",
    ]
    assert plan.diff.reformats is False
    assert "-# rule:[keep-boss]" in plan.diff.text
    assert "put_script" not in fake_sieve.names()


# ----------------------------------------------------------------------------
def test_a_renamed_disabled_rule_stays_disabled(sessions):
    source = sessions.transport.read_rule_set("managesieve")
    off = MxrouteDialect.disable_rule(source, "keep-boss")
    live = mxroute(sieve=FakeSieveSession(script=off))

    plan = utilities.rules.plan_rename(live, "keep-boss", "The boss")

    assert [
        (rule.name, rule.disabled)
        for rule in MxrouteDialect.read_rules(plan.after)
    ] == [("The boss", True), ("bin-the-noise", False)]
    assert plan.after == off.replace("# rule:[keep-boss]", "# rule:[The boss]")


# ----------------------------------------------------------------------------
def test_an_executed_rename_is_backed_up_then_uploaded(
    sessions, imap_config, fake_sieve, tmp_path
):
    imap_config.backup_dir = tmp_path / "backups"
    plan = utilities.rules.plan_rename(sessions, "keep-boss", "The boss")

    path = utilities.rules.execute_script_change(sessions, imap_config, plan)

    assert path.read_bytes() == plan.before.encode()
    assert fake_sieve.calls[-2][:3] == (
        "put_script",
        "managesieve",
        plan.after,
    )


# ----------------------------------------------------------------------------
def test_renaming_a_rule_to_its_own_name_changes_nothing(sessions):
    plan = utilities.rules.plan_rename(sessions, "keep-boss", "keep-boss")

    assert not plan.changes
    assert plan.after == plan.before


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("old", "new", "refusal"),
    [
        ("phantom", "The boss", "no filter named 'phantom'"),
        ("keep-boss", "bin-the-noise", "already exists"),
        ("keep-boss", "two\nlines", "cannot be written as a filter name"),
        ("keep-boss", "trailing ", "cannot be written as a filter name"),
    ],
    ids=["unknown", "taken", "line-break", "trailing-space"],
)
def test_a_rename_the_script_cannot_take_is_refused(
    sessions, fake_sieve, old, new, refusal
):
    with pytest.raises(MailctlError, match=refusal):
        utilities.rules.plan_rename(sessions, old, new)

    assert "put_script" not in fake_sieve.names()


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("new", ["", "   "])
def test_an_empty_new_name_is_refused_before_the_script_is_read(
    sessions, fake_sieve, new
):
    with pytest.raises(MailctlError, match="cannot be empty"):
        utilities.rules.plan_rename(sessions, "keep-boss", new)

    with pytest.raises(MailctlError, match="cannot be empty"):
        utilities.rules.check_rename(Config(), new)

    assert fake_sieve.names() == []


# ----------------------------------------------------------------------------
def test_a_taken_name_points_at_the_rules_listing():
    with pytest.raises(MailctlError) as refused:
        MxrouteDialect.rename_rule(
            'require ["fileinto"];\n# rule:[a]\nkeep;\n# rule:[b]\nkeep;\n',
            "a",
            "b",
        )

    assert refused.value.code == "rule_name_taken"
    assert error_text(refused.value).endswith(
        "'mailctl filter list' lists the names in use."
    )


# ----------------------------------------------------------------------------
def test_renaming_in_an_empty_script_is_refused():
    empty = mxroute(sieve=FakeSieveSession(script=""))

    with pytest.raises(MailctlError, match="is empty"):
        utilities.rules.plan_rename(empty, "keep-boss", "The boss")


# ############################################################################
# A filter that creates its folder keeps doing so (#679)
# ############################################################################


# "made" creates its folder as mail arrives; "plain" does not.
CREATING = """require ["fileinto","mailbox"];
# rule:[made]
if anyof (header :contains "From" "a@example.com")
{
\tfileinto :create "INBOX.Lists";
\tstop;
}
# rule:[plain]
if anyof (header :contains "From" "b@example.com")
{
\tfileinto "INBOX.Lists";
\tstop;
}
"""


# ----------------------------------------------------------------------------
def replacing(session, config, name: str, folder: str, **plan_options):
    """Filter ``name`` planned again, filing into ``folder``, as an edit
    that says nothing of creating it sends it."""
    request = RuleRequest(
        criteria(), ActionSpec(fileinto=folder), name=name, replace=True
    )
    planned = utilities.folders.plan_folder(
        session, config, folder, **plan_options
    )

    return utilities.rules.plan_rule(session, config, request, planned)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("folder", "status"),
    [
        pytest.param("INBOX.Lists", FOLDER_EXISTS, id="there"),
        pytest.param("INBOX.Gone", FOLDER_SIEVE_CREATES, id="not-there"),
    ],
)
def test_a_replaced_filter_goes_on_creating_its_folder(
    imap_session, imap_config, folder, status
):
    """Red if a replace drops ``:create`` or its ``require``, or says a
    folder the filter creates is missing."""
    script = CREATING.replace("INBOX.Lists", folder)
    session = mxroute(FakeSieveSession(script=script), imap_session)

    plan = replacing(session, imap_config, "made", folder)

    assert f'fileinto :create "{folder}";' in plan.after
    assert '"mailbox"' in plan.after
    assert plan.folder.status == status
    assert plan.steps[0] == ActionStep(FILEINTO, folder, creates=True)


# ----------------------------------------------------------------------------
def test_a_replaced_filter_creates_the_new_folder_it_is_pointed_at(
    imap_session, imap_config
):
    """The filter goes on creating whichever folder it files into, and the
    plan says so. Red if a change of folder drops ``:create``."""
    session = mxroute(FakeSieveSession(script=CREATING), imap_session)

    plan = replacing(session, imap_config, "made", "INBOX.Elsewhere")

    assert 'fileinto :create "INBOX.Elsewhere";' in plan.after
    assert plan.folder.status == FOLDER_SIEVE_CREATES


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["plain", "new"])
def test_a_replace_adds_create_to_no_filter_that_lacked_it(
    imap_session, imap_config, name
):
    """Red if ``:create`` is taken from another filter, or given to every
    replaced one."""
    session = mxroute(FakeSieveSession(script=CREATING), imap_session)

    plan = replacing(session, imap_config, name, "INBOX.Elsewhere")

    assert 'fileinto "INBOX.Elsewhere";' in plan.after
    assert plan.folder.status == FOLDER_MISSING


# ----------------------------------------------------------------------------
def test_a_replaced_filter_drops_create_only_where_a_setting_says(
    imap_session, imap_config
):
    """With ``mailbox`` disabled the rule is plain, and the plan names the
    setting; a server without it gives a plain rule too. Red if a rule the
    setting forbids is written, or the drop names nothing."""
    imap_config.disabled_extensions = frozenset({"mailbox"})
    session = mxroute(FakeSieveSession(script=CREATING), imap_session)

    plan = replacing(session, imap_config, "made", "INBOX.Lists")

    assert ":create" not in plan.after
    assert plan.folder.mailbox_disabled_by is not None

    imap_config.disabled_extensions = frozenset()
    session = mxroute(
        FakeSieveSession(script=CREATING, caps=NO_MAILBOX), imap_session
    )

    assert (
        ":create"
        not in replacing(session, imap_config, "made", "INBOX.Lists").after
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "rewrite",
    [
        pytest.param(
            lambda script: MxrouteDialect.rename_rule(script, "made", "new"),
            id="rename",
        ),
        pytest.param(
            lambda script: MxrouteDialect.move_rule(
                script, "plain", Placement(PLACE_FIRST)
            ),
            id="move",
        ),
        pytest.param(
            lambda script: MxrouteDialect.disable_rule(script, "made"),
            id="disable",
        ),
        pytest.param(
            lambda script: MxrouteDialect.enable_rule(
                MxrouteDialect.disable_rule(script, "made"), "made"
            ),
            id="enable",
        ),
        pytest.param(
            lambda script: MxrouteDialect.remove_rule(script, "plain"),
            id="remove-another",
        ),
    ],
)
def test_every_other_rewrite_keeps_create(rewrite):
    """Red if a change to one filter, or to its neighbour, drops
    ``:create`` or the ``require`` it needs."""
    after = rewrite(CREATING)

    assert after != CREATING
    assert 'fileinto :create "INBOX.Lists";' in after
    assert '"mailbox"' in after


# ----------------------------------------------------------------------------
def test_a_disabled_filter_replaced_keeps_create_and_stays_off(
    imap_session, imap_config
):
    script = MxrouteDialect.disable_rule(CREATING, "made")
    session = mxroute(FakeSieveSession(script=script), imap_session)

    after = replacing(session, imap_config, "made", "INBOX.Lists").after

    assert 'fileinto :create "INBOX.Lists";' in after
    assert MxrouteDialect.read_rules(after)[0].disabled
