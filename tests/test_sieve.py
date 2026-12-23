"""Offline script editing: parse, merge, remove, render, diff, back up.

The merge tests are the reason this file exists. An MXroute account's
active script is the same file Roundcube's filter UI writes, so a merge
that loses a rule destroys work the user did by hand, and does it
silently -- PUTSCRIPT succeeds and the loss only surfaces days later
(ADR 0002). Everything below either proves that cannot happen or proves
the failure is loud.
"""

import argparse
import re
from importlib.metadata import version

import pytest

from mailctl import MailctlError
from mailctl.cli import error_text
from mailctl.components.managesieve import (
    PLACE_AFTER,
    PLACE_BEFORE,
    PLACE_FIRST,
    PLACE_LAST,
    Placement,
    backup_path,
    rule_names,
    script_diff,
)
from mailctl.components.managesieve import script as script_module
from mailctl.config import Config, load_config
from mailctl.criteria import Criteria, canonical_header, escape_sieve_string
from mailctl.providers import model
from mailctl.providers.base import ActionSpec
from mailctl.providers.mxroute import MxrouteDialect
from mailctl.providers.mxroute import managesieve as mxroute_managesieve
from mailctl.providers.mxroute import sieve as mxroute_sieve
from mailctl.providers.mxroute.sieve import (
    disable_rule,
    display_diff,
    enable_rule,
    merge_rule,
    move_rule,
    parse_script,
    remove_rule,
    render_script,
)
from mailctl.rules import read_rules
from mailctl.utilities.backup_files import write_backup

# ############################################################################
# Helpers
# ############################################################################


# ----------------------------------------------------------------------------
def simple_criteria(header: str = "from", value: str = "a@example.com"):
    """Return a one-term Criteria, for tests that only need conditions."""
    criteria = Criteria()
    criteria.add(header, value)

    return criteria


# ----------------------------------------------------------------------------
def merge_simple(existing: str, name: str, folder: str, **kwargs) -> str:
    """Merge a plain 'file it here and stop' rule into ``existing``."""
    criteria = simple_criteria()

    return merge_rule(
        existing,
        name,
        criteria.sieve_conditions(),
        [("fileinto", folder), ("stop",)],
        criteria.sieve_matchtype(),
        **kwargs,
    )


# ############################################################################
# The data-loss guard
# ############################################################################


# ----------------------------------------------------------------------------
def test_merge_keeps_every_pre_existing_rule(roundcube_script):
    """The single most important assertion in the suite.

    A merge must carry through rules mailctl did not write. The check is
    on the rule *bodies* -- the conditions and the actions -- because that
    is what actually sorts the user's mail; a rule whose fileinto target
    survived is a rule that still works.
    """
    merged = merge_simple(roundcube_script, "new-rule", "INBOX.New")

    # The hand-made rules' conditions.
    assert 'header :contains "from" "boss@example.com"' in merged
    assert 'header :contains "subject" "newsletter"' in merged

    # And their actions, unchanged -- including the flag, which is where a
    # naive re-render would drop a backslash.
    assert 'fileinto "INBOX.Boss";' in merged
    assert 'setflag "\\\\Flagged";' in merged
    assert 'fileinto "INBOX.Noise";' in merged

    # The new rule landed as well, so this is a merge and not a no-op.
    assert 'fileinto "INBOX.New";' in merged


# ----------------------------------------------------------------------------
def test_merged_script_reparses_with_sievelib(roundcube_script, reparse):
    """Emitting text that sievelib cannot read back would strand the user.

    The next run parses the active script before merging into it, so an
    unparseable emission turns every later ``mailctl filter add`` into a hard
    stop against a script only mailctl could have written.
    """
    merged = merge_simple(roundcube_script, "new-rule", "INBOX.New")

    reparse(merged)

    assert rule_names(parse_script(merged))[-1] == "new-rule"


# ----------------------------------------------------------------------------
def test_merge_does_not_reorder_the_existing_rules(roundcube_script):
    """Sieve is order-sensitive: the first matching rule with ``stop`` wins.

    Reordering would silently change which rule fires for a message that
    two rules both match, so appending at the end is part of the contract,
    not an implementation detail.
    """
    merged = merge_simple(roundcube_script, "new-rule", "INBOX.New")

    boss = merged.index("boss@example.com")
    noise = merged.index("newsletter")
    new = merged.index("INBOX.New")

    assert boss < noise < new


# ----------------------------------------------------------------------------
def test_merge_keeps_the_require_line_correct(roundcube_script):
    """The union of every rule's needs, not just the new rule's.

    ``require`` is re-derived on each render. Losing an extension another
    rule depends on makes the whole script fail to load server-side.
    """
    merged = merge_simple(roundcube_script, "new-rule", "INBOX.New")
    require_line = merged.splitlines()[0]

    assert "fileinto" in require_line
    assert "imap4flags" in require_line


# ############################################################################
# Foreign rule identity
# ############################################################################


# ----------------------------------------------------------------------------
def test_merge_preserves_a_roundcube_rule_name(roundcube_script):
    """Rule *names* are part of what has to survive, not just bodies.

    Roundcube's UI keys on ``# rule:[name]``; after one merge the user's
    filter list shows 'Unnamed rule 1'. Worse, the name is what mailctl
    itself uses for identity, so the rename also breaks --replace and
    remove-rule against that rule (see the next test).
    """
    merged = merge_simple(roundcube_script, "new-rule", "INBOX.New")

    assert "keep-boss" in rule_names(parse_script(merged))


# ----------------------------------------------------------------------------
def test_replace_updates_a_roundcube_named_rule_in_place(roundcube_script):
    """The silent half of the identity defect.

    ``--replace`` on a name Roundcube wrote used to report success and leave
    two rules matching the same mail. The earlier one carries ``stop``, so
    the replacement never fired and the user saw a command that "worked" and
    changed nothing.
    """
    merged = merge_simple(
        roundcube_script, "keep-boss", "INBOX.Elsewhere", replace=True
    )

    assert merged.count("# rule:[") == 2
    assert 'fileinto "INBOX.Boss";' not in merged
    assert 'fileinto "INBOX.Elsewhere";' in merged


# ############################################################################
# Name-marker translation
# ############################################################################


# ----------------------------------------------------------------------------
def test_render_writes_roundcube_name_markers(roundcube_script):
    """The panel is the other editor of this file, so it sets the dialect.

    Emitting sievelib's ``# Filter:`` would leave every rule mailctl writes
    nameless in the webmail UI -- the same identity loss as the parse bug,
    pointed the other way.
    """
    merged = merge_simple(roundcube_script, "new-rule", "INBOX.New")

    assert "# rule:[new-rule]" in merged
    assert "# rule:[keep-boss]" in merged
    assert "# Filter:" not in merged


# ----------------------------------------------------------------------------
def test_names_do_not_drift_over_two_render_cycles(roundcube_script):
    """Translation has to be a fixed point, not a one-way conversion.

    Every run re-parses what the previous run rendered, so a name that
    shifts by one cycle -- gaining a bracket, losing a prefix -- diverges a
    little further on each ``mailctl filter add`` until identity is lost
    anyway.
    """
    first = render_script(parse_script(roundcube_script))
    second = render_script(parse_script(first))
    third = render_script(parse_script(second))

    assert second == first
    assert third == first
    assert rule_names(parse_script(third)) == ["keep-boss", "bin-the-noise"]


# ----------------------------------------------------------------------------
def test_both_dialects_are_read_from_one_script(reparse):
    """A script mailctl and Roundcube have both edited carries both forms."""
    script = (
        'require ["fileinto"];\n'
        "# rule:[from-the-panel]\n"
        'if header :contains "from" "a@example.com" {\n'
        '    fileinto "INBOX.A";\n'
        "}\n"
        "# Filter: from-mailctl\n"
        'if header :contains "from" "b@example.com" {\n'
        '    fileinto "INBOX.B";\n'
        "}\n"
    )

    reparse(script)

    assert rule_names(parse_script(script)) == [
        "from-the-panel",
        "from-mailctl",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("marker", "expected"),
    [
        pytest.param("# rule:[plain]", "plain", id="one-space"),
        pytest.param("#rule:[tight]", "tight", id="no-space"),
        pytest.param("#   rule:[roomy]", "roomy", id="several-spaces"),
        pytest.param("#\trule:[tabbed]", "tabbed", id="tab"),
        pytest.param("# rule:[trailing]   ", "trailing", id="trailing-space"),
        pytest.param("# rule:[a]b]", "a]b", id="bracket-in-name"),
        pytest.param("# rule:[rule:[z]]", "rule:[z]", id="marker-in-name"),
        pytest.param("# rule:[Filter: x]", "Filter: x", id="other-dialect"),
        pytest.param("# rule:[naïve]", "naïve", id="non-ascii"),
    ],
)
def test_a_name_marker_variant_is_read_and_round_trips(marker, expected):
    """The name has to survive whatever Roundcube or a human wrote.

    A ``]`` inside the name is the interesting one: reading has to run to
    the *last* bracket, or the name comes back truncated and the rule
    answers to a name nobody typed. The non-ASCII case pins the byte-offset
    arithmetic the rewrite splices on.
    """
    script = (
        'require ["fileinto"];\n'
        f"{marker}\n"
        'if header :contains "from" "a@example.com" {\n'
        '    fileinto "INBOX.A";\n'
        "}\n"
    )

    assert rule_names(parse_script(script)) == [expected]

    rendered = render_script(parse_script(script))

    assert rule_names(parse_script(rendered)) == [expected]


# ----------------------------------------------------------------------------
def test_a_rule_with_no_name_marker_stays_unnamed():
    """Inventing a name for an unnamed rule would be a different bug."""
    script = (
        'require ["fileinto"];\n'
        "# just a note, not a name\n"
        'if header :contains "from" "a@example.com" {\n'
        '    fileinto "INBOX.A";\n'
        "}\n"
    )

    assert rule_names(parse_script(script)) == ["Unnamed rule 1"]


# ----------------------------------------------------------------------------
def test_a_crlf_script_keeps_its_names(roundcube_script, reparse):
    """ManageSieve is a CRLF protocol, so this is the wire form.

    The lexer hands the carriage return over as part of the comment, so a
    rewrite that forgets it either drops the line ending or reads the name
    as ``keep-boss\\r``.
    """
    script = roundcube_script.replace("\n", "\r\n")

    reparse(script)

    assert rule_names(parse_script(script)) == ["keep-boss", "bin-the-noise"]


# ----------------------------------------------------------------------------
NOT_A_MARKER = [
    pytest.param(
        'if header :contains "subject" "# rule:[in-a-string]" {\n'
        '    fileinto "INBOX.A";\n'
        "}\n",
        id="string-literal",
    ),
    pytest.param(
        "# a note about # rule:[mid-comment] and what it does\n"
        'if header :contains "from" "a@example.com" {\n'
        '    fileinto "INBOX.A";\n'
        "}\n",
        id="comment-body",
    ),
    pytest.param(
        "/* # rule:[in-a-bracket-comment] */\n"
        'if header :contains "from" "a@example.com" {\n'
        '    fileinto "INBOX.A";\n'
        "}\n",
        id="bracket-comment",
    ),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("body", NOT_A_MARKER)
def test_a_marker_that_is_not_a_marker_names_nothing(body, reparse):
    """Only a comment that *is* the marker names a rule.

    Reading the name off any line that happens to contain the text would
    rename a rule from inside its own subject test -- and, worse, rewrite
    the user's string when the script is rendered back.
    """
    script = f'require ["fileinto"];\n{body}'

    reparse(script)

    assert rule_names(parse_script(script)) == ["Unnamed rule 1"]


# ----------------------------------------------------------------------------
def test_a_marker_inside_a_multiline_block_is_left_verbatim(reparse):
    """A ``text:`` block is message content, not script structure."""
    script = (
        'require ["reject"];\n'
        "# rule:[bounce-it]\n"
        'if header :contains "subject" "x" {\n'
        "    reject text:\n"
        "# rule:[part-of-the-message]\n"
        ".\n"
        ";\n"
        "}\n"
    )

    assert rule_names(parse_script(script)) == ["bounce-it"]

    rendered = render_script(parse_script(script))

    reparse(rendered)

    assert "# rule:[part-of-the-message]\n" in rendered
    assert rule_names(parse_script(rendered)) == ["bounce-it"]


# ----------------------------------------------------------------------------
def test_a_roundcube_name_collides_without_replace(roundcube_script):
    """Collision detection is the same identity, seen from the add path.

    Before the name survived parsing this raised nothing and appended a
    second rule -- the silent failure, since the first one carries ``stop``.
    """
    with pytest.raises(MailctlError, match=r"already exists") as caught:
        merge_simple(roundcube_script, "keep-boss", "INBOX.Elsewhere")

    assert caught.value.code == "rule_exists"


# ----------------------------------------------------------------------------
def test_a_roundcube_named_rule_can_be_removed(roundcube_script, reparse):
    """``remove-rule keep-boss`` used to fail with 'Known rules: Unnamed…'."""
    after = remove_rule(roundcube_script, "keep-boss")

    reparse(after)

    assert rule_names(parse_script(after)) == ["bin-the-noise"]
    assert 'fileinto "INBOX.Boss";' not in after
    assert 'fileinto "INBOX.Noise";' in after


# ----------------------------------------------------------------------------
def test_a_misplaced_comment_offset_fails_loudly(
    monkeypatch, roundcube_script
):
    """The name rewrite splices bytes, so a wrong offset corrupts a script.

    The offsets come from sievelib's lexer. If a future version moved them,
    silently rewriting the wrong bytes would be worse than any name loss --
    so the splice is checked and the failure is named, the same posture as
    ADR 0002's parse hard stop.
    """

    class DriftingLexer:
        """A lexer that reports an offset the token is not actually at."""

        def __init__(self, definitions):
            self.pos = 0

        def scan(self, text):
            self.pos = 1

            yield ("hash_comment", b"# rule:[somewhere-else]")

    monkeypatch.setattr(script_module.parser, "Lexer", DriftingLexer)

    with pytest.raises(MailctlError, match="version mismatch"):
        parse_script(roundcube_script)


# ----------------------------------------------------------------------------
def test_a_roundcube_name_survives_repeated_merges(roundcube_script):
    """The defect only showed up on the *first* merge; prove it stays fixed."""
    script = roundcube_script

    for index in range(3):
        script = merge_simple(script, f"added-{index}", f"INBOX.Add{index}")

    assert rule_names(parse_script(script)) == [
        "keep-boss",
        "bin-the-noise",
        "added-0",
        "added-1",
        "added-2",
    ]


# ############################################################################
# Parse failure is a hard stop
# ############################################################################

UNPARSEABLE = [
    pytest.param("this is not sieve at all ;;;", id="not-sieve"),
    pytest.param(
        'if header :contains "from" "x" {\n    fileinto "A";\n',
        id="unterminated-block",
    ),
    pytest.param(
        'if header :contains "from" "x" {\n    fileinto "A";\n}\n',
        id="missing-require",
    ),
    pytest.param(
        'if header :contains "from" {\n    stop;\n}\n', id="malformed-test"
    ),
]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("script", UNPARSEABLE)
def test_merge_refuses_an_unparseable_script(script):
    """ADR 0002's load-bearing clause: never fall back to overwriting.

    The tempting recovery from "sievelib cannot parse this" is "then just
    write ours", which converts a visible error into exactly the silent
    data loss the merge exists to prevent -- and does so precisely when the
    script is unusual, hand-written, and most valuable.
    """
    with pytest.raises(MailctlError, match="could not be parsed"):
        merge_simple(script, "new-rule", "INBOX.New")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("script", UNPARSEABLE)
def test_remove_refuses_an_unparseable_script(script):
    """The same hard stop on the removal path, which also re-renders."""
    with pytest.raises(MailctlError, match="could not be parsed"):
        remove_rule(script, "anything")


# ----------------------------------------------------------------------------
def test_the_parse_failure_names_the_reason():
    """A hard stop the user cannot act on is only half a hard stop.

    The message has to carry sievelib's own diagnostic, or the user is
    told their script is unparseable with no way to find out why.
    """
    with pytest.raises(MailctlError, match=r"line 1.*unknown command"):
        parse_script("garbage garbage;")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param("   \n\n\t", id="whitespace-only"),
    ],
)
def test_parse_treats_an_absent_script_as_an_empty_set(text):
    """An account with no filters yet is a normal starting state."""
    assert rule_names(parse_script(text)) == []


# ############################################################################
# Merge and replace
# ############################################################################


# ----------------------------------------------------------------------------
def test_merge_into_an_empty_script_yields_one_rule(reparse):
    merged = merge_simple("", "first", "INBOX.First")

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["first"]


# ----------------------------------------------------------------------------
def test_merge_refuses_a_duplicate_name_without_replace():
    """Silently overwriting a rule the user named is a data loss too."""
    existing = merge_simple("", "shared", "INBOX.First")

    with pytest.raises(MailctlError, match=r"already exists") as caught:
        merge_simple(existing, "shared", "INBOX.Second")

    assert caught.value.code == "rule_exists"


# ----------------------------------------------------------------------------
def test_replace_updates_the_named_rule_and_leaves_the_others(reparse):
    existing = merge_simple("", "keeper", "INBOX.Keeper")
    existing = merge_simple(existing, "target", "INBOX.Old")

    merged = merge_simple(existing, "target", "INBOX.New", replace=True)

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["keeper", "target"]
    assert 'fileinto "INBOX.Keeper";' in merged
    assert 'fileinto "INBOX.New";' in merged
    assert 'fileinto "INBOX.Old";' not in merged


# ############################################################################
# Placement
# ############################################################################


# ----------------------------------------------------------------------------
def three_rules() -> str:
    """Return a script holding 'one', 'two', 'three', in that order."""
    script = merge_simple("", "one", "INBOX.One")
    script = merge_simple(script, "two", "INBOX.Two")

    return merge_simple(script, "three", "INBOX.Three")


# ----------------------------------------------------------------------------
def test_no_placement_flag_still_appends(reparse):
    """The default is unchanged, and that is the point of pinning it.

    Every mailctl version before the placement flags appended, and the
    flags were added to make position sayable rather than to change what
    happens when nobody says anything. A default that quietly moved would
    reorder scripts on accounts whose owner never asked for any of this.
    """
    merged = merge_simple(three_rules(), "new", "INBOX.New")

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["one", "two", "three", "new"]


# ----------------------------------------------------------------------------
def test_first_puts_the_rule_ahead_of_everything(reparse):
    """``--first`` is the flag with teeth: it can starve working rules.

    Order is read back out of the rendered script rather than off the
    filter set, because what the server runs is the text -- a reorder that
    only happened in memory would pass an internals check and change
    nothing about the mail.
    """
    merged = merge_simple(
        three_rules(), "new", "INBOX.New", placement=Placement(PLACE_FIRST)
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["new", "one", "two", "three"]


# ----------------------------------------------------------------------------
def test_last_is_spelled_out_and_appends(reparse):
    """``--last`` says explicitly what omitting every flag does implicitly.

    It earns its place by being sayable -- and, under ``--replace``, by
    being the only way to move a rule to the end (see the replace tests
    below).
    """
    merged = merge_simple(
        three_rules(), "new", "INBOX.New", placement=Placement(PLACE_LAST)
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["one", "two", "three", "new"]


# ----------------------------------------------------------------------------
def test_before_lands_immediately_ahead_of_the_named_rule(reparse):
    """Immediately before, not merely somewhere earlier.

    Sieve stops at the first rule that matches and says ``stop``, so "ahead
    of 'two'" and "ahead of 'three'" are different filings for any message
    both rules match.
    """
    merged = merge_simple(
        three_rules(),
        "new",
        "INBOX.New",
        placement=Placement(PLACE_BEFORE, "two"),
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["one", "new", "two", "three"]


# ----------------------------------------------------------------------------
def test_after_lands_immediately_behind_the_named_rule(reparse):
    """The mirror of ``--before``, including at the end of the script."""
    merged = merge_simple(
        three_rules(),
        "new",
        "INBOX.New",
        placement=Placement(PLACE_AFTER, "three"),
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["one", "two", "three", "new"]


# ----------------------------------------------------------------------------
def test_placement_into_an_empty_script_works():
    """A first rule has nothing to be relative to, and that is not an error.

    An empty script is the ordinary starting state (``parse_script`` treats
    it as one), so a user who always passes ``--first`` out of habit must
    not be stopped on the run that creates the script.
    """
    for placement in (Placement(PLACE_FIRST), Placement(PLACE_LAST)):
        merged = merge_simple("", "only", "INBOX.Only", placement=placement)

        assert rule_names(parse_script(merged)) == ["only"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", [PLACE_BEFORE, PLACE_AFTER])
def test_an_unknown_anchor_is_refused_and_the_known_names_listed(where):
    """A mistyped anchor is a typo, and appending anyway would hide it.

    The message lists what the script does contain, because the whole
    reason to name an anchor is that the user is holding a mental model of
    the script -- and a mismatch means that model is wrong somewhere.
    """
    with pytest.raises(MailctlError) as raised:
        merge_simple(
            three_rules(),
            "new",
            "INBOX.New",
            placement=Placement(where, "typo"),
        )

    message = str(raised.value)

    assert "'typo'" in message
    assert f"place this filter {where}" in message
    assert "one, two, three" in message
    assert raised.value.fields["where"] == where


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", [PLACE_BEFORE, PLACE_AFTER])
def test_a_rule_cannot_be_placed_relative_to_itself(where):
    """``--before`` naming the rule being added has no coherent meaning.

    Resolving it would need the rule's position to already exist in order
    to work out its position, and the realistic cause is a user who meant
    to name a different rule.
    """
    with pytest.raises(MailctlError, match="is the filter being added"):
        merge_simple(
            three_rules(),
            "two",
            "INBOX.New",
            replace=True,
            placement=Placement(where, "two"),
        )


# ----------------------------------------------------------------------------
def test_replace_without_a_placement_flag_leaves_the_rule_where_it_was():
    """The behaviour ``sievelib.updatefilter`` was chosen for.

    Updating a rule in place is what keeps a ``--replace`` from silently
    refiling mail that two rules both match, so no-flag replace must not
    become a remove-and-append.
    """
    merged = merge_simple(three_rules(), "two", "INBOX.Changed", replace=True)

    assert rule_names(parse_script(merged)) == ["one", "two", "three"]
    assert 'fileinto "INBOX.Changed";' in merged


# ----------------------------------------------------------------------------
def test_replace_with_a_placement_flag_moves_the_rule(reparse):
    """An explicit placement is an instruction, even on an existing rule.

    Honouring it for a new rule and ignoring it for a replacement would be
    a command that reports success and changes nothing -- the exact
    silent-success failure the placement work exists to remove, so it must
    not be reintroduced here.
    """
    merged = merge_simple(
        three_rules(),
        "three",
        "INBOX.Changed",
        replace=True,
        placement=Placement(PLACE_FIRST),
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["three", "one", "two"]
    assert 'fileinto "INBOX.Changed";' in merged


# ----------------------------------------------------------------------------
def test_replace_last_moves_the_rule_to_the_end(reparse):
    """``--last`` is a placement, not a synonym for saying nothing.

    Omitting every flag means "leave an existing rule alone"; saying
    ``--last`` means "put it at the end". They coincide for a new rule,
    which is the common case, and they must not coincide here -- otherwise
    there is no way to demote a rule at all.
    """
    merged = merge_simple(
        three_rules(),
        "one",
        "INBOX.Changed",
        replace=True,
        placement=Placement(PLACE_LAST),
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == ["two", "three", "one"]


# ----------------------------------------------------------------------------
def test_reordering_keeps_every_pre_existing_rule_verbatim(
    roundcube_script, reparse
):
    """ADR 0002's invariant, against the newest way to break it.

    A reorder rewrites the list the rules live in, which is a fresh chance
    to drop one of the hand-made rules the user wrote in Roundcube. The
    check is the same as the merge guard's -- bodies, actions, names -- plus
    the one thing only a reorder can get wrong: the *relative* order of the
    rules that were not asked to move.
    """
    merged = merge_simple(
        roundcube_script,
        "new-rule",
        "INBOX.New",
        placement=Placement(PLACE_FIRST),
    )

    reparse(merged)

    assert rule_names(parse_script(merged)) == [
        "new-rule",
        "keep-boss",
        "bin-the-noise",
    ]

    assert 'header :contains "from" "boss@example.com"' in merged
    assert 'header :contains "subject" "newsletter"' in merged
    assert 'fileinto "INBOX.Boss";' in merged
    assert 'setflag "\\\\Flagged";' in merged
    assert 'fileinto "INBOX.Noise";' in merged


# ############################################################################
# Placement against a duplicated name
# ############################################################################
#
# `resolve_position` answers with an index into the script *minus the copy
# being replaced*, and `_move_rule` pops exactly one entry. When a name
# appears more than once those two lists have to stay the same length, and
# the count of duplicates is what the arithmetic is measured in -- so two
# copies is not the general case, it is the smallest one.


# ----------------------------------------------------------------------------
def duplicated_script(copies: int) -> str:
    """Return a script whose name ``Dup`` appears ``copies`` times.

    Every marker is spelled differently and every one parses to ``Dup``:
    the marker pattern tolerates any run of whitespace after the ``#``,
    and trailing space inside the brackets is stripped off the name. So a
    user editing the panel's own output can produce these by hand -- which
    is why placement has to survive them rather than assume them away.

    ``Mid`` and ``Tail`` are the distinct rules an anchor can be named on.
    From two copies up a surviving duplicate sits between them, which is
    what makes anchoring on ``Tail`` resolve correctly only if that
    duplicate was counted.
    """
    order = ["Dup", "Mid"]

    if copies >= 2:
        order.append("Dup")

    order.append("Tail")
    order += ["Dup"] * max(0, copies - 2)

    blocks = ['require ["fileinto"];']
    seen = 0

    for position, name in enumerate(order):
        if name == "Dup":
            seen += 1
            marker = f"#{' ' * seen}rule:[Dup{' ' * (seen - 1)}]"
            folder = f"INBOX.Dup{seen}"

        else:
            marker = f"# rule:[{name}]"
            folder = f"INBOX.{name}"

        blocks.append(
            f'{marker}\nif header :contains "to" "{position}@example.com"\n'
            f'{{\n\tfileinto "{folder}";\n\tstop;\n}}'
        )

    return "\n".join(blocks) + "\n"


# ----------------------------------------------------------------------------
def filed_folders(text: str) -> list[str]:
    """Return the folders the rendered script files into, in rule order.

    ``rule_names`` cannot answer "which copy moved" when three rules read
    as one name, so the folder is what identifies them. It is also what
    the server actually acts on.
    """
    return [
        line.strip()[len('fileinto "') : -len('";')]
        for line in text.splitlines()
        if line.strip().startswith("fileinto ")
    ]


# ----------------------------------------------------------------------------
def test_three_markers_can_parse_to_one_rule_name():
    """The premise of everything below, pinned rather than assumed.

    If sievelib ever stopped folding these three spellings together the
    tests after this one would keep passing while testing nothing, because
    a script with three distinct names exercises none of the arithmetic.
    """
    assert rule_names(parse_script(duplicated_script(3))) == [
        "Dup",
        "Mid",
        "Dup",
        "Tail",
        "Dup",
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        # No flag: the replaced copy is the first one, and it stays where
        # it was -- a duplicate elsewhere in the script is not a reason to
        # shuffle a rule the user only asked to edit.
        (None, "Changed Mid Dup2 Tail Dup3"),
        (Placement(PLACE_FIRST), "Changed Mid Dup2 Tail Dup3"),
        # The regression: behind BOTH surviving duplicates, not one slot
        # short per copy.
        (Placement(PLACE_LAST), "Mid Dup2 Tail Dup3 Changed"),
        (Placement(PLACE_BEFORE, "Mid"), "Changed Mid Dup2 Tail Dup3"),
        (Placement(PLACE_AFTER, "Mid"), "Mid Changed Dup2 Tail Dup3"),
        # These two anchor across a surviving duplicate, so "immediately"
        # is only true if that duplicate was counted.
        (Placement(PLACE_BEFORE, "Tail"), "Mid Dup2 Changed Tail Dup3"),
        (Placement(PLACE_AFTER, "Tail"), "Mid Dup2 Tail Changed Dup3"),
    ],
)
def test_every_flag_places_correctly_among_three_same_named_rules(
    placement, expected, reparse
):
    """Every flag, against the shape that breaks a two-rule fix.

    The full order is asserted, not just where the moved rule ended up,
    because the two ways to be wrong here look nothing alike: a miscount
    files the rule short of where it was asked for, and a mismatch between
    the resolver's list and the reorder's list loses or duplicates a rule
    outright (ADR 0002).

    The folders identify the copies -- all three rules read as ``Dup``, so
    an order assertion on the names could not tell which one moved, or
    notice if the wrong one had been rewritten.
    """
    merged = merge_simple(
        duplicated_script(3),
        "Dup",
        "INBOX.Changed",
        replace=True,
        placement=placement,
    )

    reparse(merged)

    assert filed_folders(merged) == [
        f"INBOX.{name}" for name in expected.split()
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("copies", [1, 2, 3, 4, 5])
def test_last_stays_last_however_many_copies_of_the_name_there_are(
    copies, reparse
):
    """``--last`` means last, and the duplicate count must not enter into it.

    The defect this pins was arithmetic: the resolver measured its index
    against a list with *every* same-named rule removed while the reorder
    removed one, so the rule landed one slot short of the end per surviving
    duplicate. One copy hid it entirely and two made it look like an
    off-by-one, so the count is swept.

    It matters because these rules carry ``stop``. Demoting a broad rule so
    a narrow one can run is the whole reason to reach for ``--last``, and
    landing in front of a copy of itself leaves the narrow rule still
    starved -- with a success message.
    """
    merged = merge_simple(
        duplicated_script(copies),
        "Dup",
        "INBOX.Changed",
        replace=True,
        placement=Placement(PLACE_LAST),
    )

    reparse(merged)

    folders = filed_folders(merged)

    assert folders[-1] == "INBOX.Changed"
    assert len(folders) == copies + 2


# ############################################################################
# Removal
# ############################################################################


# ----------------------------------------------------------------------------
def test_remove_takes_out_only_the_named_rule(reparse):
    """The survivors must be identical in meaning, not merely present.

    Comparing against the same script rendered from scratch with only the
    surviving rule is a stronger check than substring assertions: it
    catches a changed comparator, a dropped action, or a mangled require
    line, all of which would leave the substrings intact.
    """
    existing = merge_simple("", "doomed", "INBOX.Doomed")
    existing = merge_simple(existing, "survivor", "INBOX.Survivor")

    after = remove_rule(existing, "doomed")
    expected = merge_simple("", "survivor", "INBOX.Survivor")

    reparse(after)

    assert after == expected


# ----------------------------------------------------------------------------
def test_remove_the_last_rule_leaves_a_parseable_script():
    existing = merge_simple("", "only", "INBOX.Only")

    after = remove_rule(existing, "only")

    assert rule_names(parse_script(after)) == []


# ----------------------------------------------------------------------------
def test_remove_an_unknown_rule_raises_and_lists_the_real_names():
    """The failure has to be actionable, since rule names are discovered."""
    existing = merge_simple("", "real-one", "INBOX.Real")

    with pytest.raises(MailctlError, match=r"no filter named 'ghost'"):
        remove_rule(existing, "ghost")

    with pytest.raises(MailctlError, match=r"Known filters: real-one"):
        remove_rule(existing, "ghost")


# ----------------------------------------------------------------------------
def test_remove_from_an_empty_script_says_none_are_known():
    with pytest.raises(MailctlError, match=r"Known filters: \(none\)"):
        remove_rule("", "ghost")


# ############################################################################
# String escaping
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        pytest.param("\\Seen", "\\\\Seen", id="imap-flag"),
        pytest.param('say "hi"', 'say \\"hi\\"', id="double-quote"),
        pytest.param("C:\\path", "C:\\\\path", id="backslash-mid-value"),
        pytest.param("plain", "plain", id="nothing-to-escape"),
    ],
)
def test_escape_sieve_string(raw, escaped):
    assert escape_sieve_string(raw) == escaped


# ----------------------------------------------------------------------------
def test_a_flag_survives_the_round_trip_as_two_backslashes(reparse):
    """``--flag '\\Seen'`` must reach the server as the flag the user typed.

    RFC 5228 quoted strings escape backslash, and sievelib quotes without
    escaping -- so an unescaped value is emitted as ``"\\Seen"``, which the
    server reads back as the flag ``Seen``. That flag does not exist, so
    the rule quietly does nothing.
    """
    criteria = Criteria()
    criteria.add("subject", "anything")

    merged = merge_rule(
        "",
        "flagger",
        criteria.sieve_conditions(),
        [("addflag", escape_sieve_string("\\Seen")), ("stop",)],
        criteria.sieve_matchtype(),
    )

    assert 'addflag "\\\\Seen";' in merged

    reparse(merged)


# ----------------------------------------------------------------------------
def test_a_quoted_value_survives_the_round_trip(reparse):
    criteria = Criteria()
    criteria.add("subject", 'the "quoted" one')

    merged = merge_rule(
        "",
        "quoted",
        criteria.sieve_conditions(),
        [("stop",)],
        criteria.sieve_matchtype(),
    )

    assert 'the \\"quoted\\" one' in merged

    reparse(merged)


# ############################################################################
# Free-standing comments (#7)
# ############################################################################

# A Roundcube-shaped script carrying the comments a person writes by hand:
# one above the require line, a two-line note above a rule, one inside a
# rule's body, and one after the last rule. Before #7 every one of them was
# dropped by the first merge.
COMMENTED_SCRIPT = """# my filters -- edit in Roundcube or mailctl
require ["fileinto","imap4flags"];
# this one is for the accountant
# (she asked for it on 2026-01-05)
# rule:[keep-boss]
if header :contains "from" "boss@example.com"
{
\t# flag it so it shows on the phone
\tfileinto "INBOX.Boss";
\tsetflag "\\\\Flagged";
\tstop;
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter"
{
\tfileinto "INBOX.Noise";
\tstop;
}
# end of hand-made rules
"""

# COMMENTED_SCRIPT as mailctl renders it: each comment a rule owns sits
# directly above that rule's name marker, the body comment hoisted with
# them, and the header and trailer kept where they were.
COMMENTED_RENDERED = """# my filters -- edit in Roundcube or mailctl
require ["fileinto", "imap4flags"];

# this one is for the accountant
# (she asked for it on 2026-01-05)
# flag it so it shows on the phone
# rule:[keep-boss]
if header :contains "from" "boss@example.com" {
    fileinto "INBOX.Boss";
    setflag "\\\\Flagged";
    stop;
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter" {
    fileinto "INBOX.Noise";
    stop;
}
# end of hand-made rules
"""


# ----------------------------------------------------------------------------
def test_a_comment_above_a_rule_survives_a_merge(reparse):
    """The fixture from #7: a person's note must outlive ``mailctl filter
    add``."""
    merged = merge_simple(COMMENTED_SCRIPT, "new-rule", "INBOX.New")

    assert "# this one is for the accountant\n" in merged
    assert "# (she asked for it on 2026-01-05)\n" in merged

    reparse(merged)


# ----------------------------------------------------------------------------
def test_a_multi_line_comment_stays_in_order_above_its_rule():
    merged = merge_simple(COMMENTED_SCRIPT, "new-rule", "INBOX.New")

    assert (
        "# this one is for the accountant\n"
        "# (she asked for it on 2026-01-05)\n"
        "# flag it so it shows on the phone\n"
        "# rule:[keep-boss]\n"
    ) in merged


# ----------------------------------------------------------------------------
def test_the_header_and_trailing_comments_survive_a_merge():
    """No rule follows the trailer, so it is kept at the end of the script.

    The new rule is appended, so it lands between the last hand-made rule
    and the trailer -- the trailer is the script's, not a rule's.
    """
    merged = merge_simple(COMMENTED_SCRIPT, "new-rule", "INBOX.New")

    assert merged.startswith("# my filters -- edit in Roundcube or mailctl\n")
    assert merged.endswith("}\n# end of hand-made rules\n")
    assert merged.count("# end of hand-made rules") == 1


# ----------------------------------------------------------------------------
def test_a_commented_script_renders_to_the_expected_form():
    assert render_script(parse_script(COMMENTED_SCRIPT)) == COMMENTED_RENDERED


# ----------------------------------------------------------------------------
def test_a_commented_script_is_a_fixed_point_of_render(reparse):
    """Nothing is duplicated or drifts on the next run's re-parse."""
    assert (
        render_script(parse_script(COMMENTED_RENDERED)) == COMMENTED_RENDERED
    )

    reparse(COMMENTED_RENDERED)


# ----------------------------------------------------------------------------
def test_a_rendered_commented_script_shows_no_reformatting():
    """The ``add --dry-run`` diff no longer shows the comments removed."""
    merged = merge_simple(COMMENTED_RENDERED, "new-rule", "INBOX.New")
    diff = display_diff(COMMENTED_RENDERED, merged)

    assert not diff.reformats
    assert "\n-#" not in diff.text


# ----------------------------------------------------------------------------
def test_a_roundcube_script_without_comments_renders_as_before(
    roundcube_script,
):
    """The comment handling adds nothing to a script that has none."""
    assert render_script(parse_script(roundcube_script)) == (
        'require ["fileinto", "imap4flags"];\n'
        "\n"
        "# rule:[keep-boss]\n"
        'if header :contains "from" "boss@example.com" {\n'
        '    fileinto "INBOX.Boss";\n'
        '    setflag "\\\\Flagged";\n'
        "    stop;\n"
        "}\n"
        "# rule:[bin-the-noise]\n"
        'if header :contains "subject" "newsletter" {\n'
        '    fileinto "INBOX.Noise";\n'
        "    stop;\n"
        "}\n"
    )


# ----------------------------------------------------------------------------
def test_a_moved_rule_carries_its_comments_with_it():
    moved = move_rule(
        COMMENTED_SCRIPT, "keep-boss", model.Placement(model.PLACE_LAST)
    )

    assert moved.index("# rule:[bin-the-noise]") < moved.index(
        "# this one is for the accountant"
    )
    assert (
        "# this one is for the accountant\n"
        "# (she asked for it on 2026-01-05)\n"
        "# flag it so it shows on the phone\n"
        "# rule:[keep-boss]\n"
    ) in moved
    assert moved.endswith("}\n# end of hand-made rules\n")


# ----------------------------------------------------------------------------
def test_a_replaced_rule_keeps_its_comments():
    """``--replace`` changes what the rule does, not what it is for."""
    merged = merge_simple(
        COMMENTED_SCRIPT, "keep-boss", "INBOX.Boss2", replace=True
    )

    assert (
        "# this one is for the accountant\n"
        "# (she asked for it on 2026-01-05)\n"
        "# flag it so it shows on the phone\n"
        "# rule:[keep-boss]\n"
    ) in merged


# ----------------------------------------------------------------------------
def test_a_removed_rule_takes_its_comments_with_it(reparse):
    """A comment above a rule is about that rule, so it goes with it.

    Every other comment -- the header, the trailer, and the notes on the
    rules that stay -- is left where it was.
    """
    removed = remove_rule(COMMENTED_SCRIPT, "keep-boss")

    assert "accountant" not in removed
    assert "on the phone" not in removed
    assert removed.startswith("# my filters -- edit in Roundcube or mailctl\n")
    assert removed.endswith("}\n# end of hand-made rules\n")

    reparse(removed)


# A Roundcube-shaped script with one rule switched off in the webmail UI.
# Roundcube disables a rule by writing ``if false # <its test>`` and reads it
# back as disabled only while that comment follows ``false`` on the same
# line; moved anywhere else the rule stops showing as disabled and its test
# is orphaned.
DISABLED_SCRIPT = """require ["fileinto"];
# rule:[paused]
if false # anyof (header :contains "subject" "invoice")
{
\tfileinto "INBOX.Bills";
\tstop;
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter"
{
\tfileinto "INBOX.Noise";
\tstop;
}
"""

DISABLED_RENDERED = """require ["fileinto"];

# rule:[paused]
if false # anyof (header :contains "subject" "invoice")
{
    fileinto "INBOX.Bills";
    stop;
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter" {
    fileinto "INBOX.Noise";
    stop;
}
"""

# What Roundcube's managesieve plugin matches, right after ``if``, to decide
# a rule is disabled (rcube_sieve_script.php).
ROUNDCUBE_DISABLED = re.compile(r"^\s*false\s+#\s*", re.IGNORECASE)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_disabled_rule_keeps_its_test_inline_through_a_merge(
    newline, reparse
):
    merged = merge_simple(
        DISABLED_SCRIPT.replace("\n", newline), "new-rule", "INBOX.New"
    )

    assert merged.startswith(DISABLED_RENDERED)
    assert merged.count("invoice") == 1

    reparse(merged)


# ----------------------------------------------------------------------------
def test_a_disabled_rule_still_reads_as_disabled_to_roundcube():
    rendered = render_script(parse_script(DISABLED_SCRIPT))
    after_if = rendered.split("# rule:[paused]\nif", 1)[1]

    assert ROUNDCUBE_DISABLED.match(after_if)


# ----------------------------------------------------------------------------
def test_a_disabled_rule_is_a_fixed_point_of_render():
    assert render_script(parse_script(DISABLED_RENDERED)) == DISABLED_RENDERED


# ----------------------------------------------------------------------------
def test_a_moved_disabled_rule_keeps_its_test_inline():
    moved = move_rule(
        DISABLED_SCRIPT, "paused", model.Placement(model.PLACE_LAST)
    )

    assert (
        "# rule:[paused]\n"
        'if false # anyof (header :contains "subject" "invoice")\n'
        "{\n"
    ) in moved
    assert moved.index("# rule:[bin-the-noise]") < moved.index(
        "# rule:[paused]"
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_replaced_disabled_rule_drops_the_stale_test(newline):
    """The comment describes the old test, so it does not outlive it."""
    merged = merge_simple(
        DISABLED_SCRIPT.replace("\n", newline),
        "paused",
        "INBOX.Other",
        replace=True,
    )

    assert "invoice" not in merged
    assert 'fileinto "INBOX.Bills"' not in merged


# The paused rule after `add --replace` gives it merge_simple's test and
# body: still disabled, in Roundcube's form, with the new test after
# `false` (#168).
REPLACED_DISABLED = (
    "# rule:[paused]\n"
    'if false # anyof (header :contains "From" "a@example.com")\n'
    "{\n"
    '    fileinto "INBOX.Other";\n'
    "    stop;\n"
    "}\n"
    "# rule:[bin-the-noise]\n"
)

# The same paused rule as sievelib's own disablefilter writes it, the
# whole rule wrapped in `if false { ... }`.
SIEVELIB_DISABLED_SCRIPT = """require ["fileinto"];
# rule:[paused]
if false {
    if anyof (header :contains "subject" "invoice") {
        fileinto "INBOX.Bills";
        stop;
    }
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter" {
    fileinto "INBOX.Noise";
    stop;
}
"""


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "script",
    [
        DISABLED_SCRIPT,
        DISABLED_SCRIPT.replace("\n", "\r\n"),
        SIEVELIB_DISABLED_SCRIPT,
    ],
    ids=["roundcube-lf", "roundcube-crlf", "sievelib"],
)
def test_a_replaced_disabled_rule_stays_disabled_in_roundcubes_form(
    script, reparse
):
    """Red while sievelib's updatefilter wraps the replacement in
    ``if false { if <test> { ... } }``, which Roundcube shows as enabled
    (#168)."""
    merged = merge_simple(script, "paused", "INBOX.Other", replace=True)

    assert REPLACED_DISABLED in merged

    after_if = merged.split("# rule:[paused]\nif", 1)[1]

    assert ROUNDCUBE_DISABLED.match(after_if)
    assert merged.count("if false") == 1
    assert [rule.disabled for rule in MxrouteDialect.read_rules(merged)] == [
        True,
        False,
    ]
    reparse(merged)


# ----------------------------------------------------------------------------
def test_a_replaced_disabled_rule_is_read_with_its_new_test():
    """What ``mailctl filter list`` lists: still disabled, with the new
    test."""
    merged = merge_simple(
        DISABLED_SCRIPT, "paused", "INBOX.Other", replace=True
    )
    fresh = merge_simple("", "paused", "INBOX.Other")

    paused = MxrouteDialect.read_rules(merged)[0]

    assert paused.disabled
    assert paused.modelled
    assert paused.tests == MxrouteDialect.read_rules(fresh)[0].tests
    assert paused.actions == ("fileinto", "stop")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_replaced_disabled_rule_enables_to_the_new_test(newline, reparse):
    merged = merge_simple(
        DISABLED_SCRIPT.replace("\n", newline),
        "paused",
        "INBOX.Other",
        replace=True,
    )

    enabled = enable_rule(merged, "paused")

    assert (
        "# rule:[paused]\n"
        'if anyof (header :contains "From" "a@example.com") {\n'
        '    fileinto "INBOX.Other";\n'
        "    stop;\n"
        "}\n"
    ) in enabled
    assert "if false" not in enabled
    reparse(enabled)


# ----------------------------------------------------------------------------
def test_a_multi_line_replacement_of_a_disabled_rule_is_refused():
    """A comment ends at the line's end, so the test cannot be kept after
    ``if false``; enabling the rule first is the way through."""
    with pytest.raises(
        MailctlError, match=r"'paused' cannot be replaced while disabled"
    ) as error:
        merge_rule(
            DISABLED_SCRIPT,
            "paused",
            [("Subject", ":contains", "two\nlines")],
            [("fileinto", "INBOX.Other")],
            replace=True,
        )

    assert "filter enable" not in str(error.value)
    assert error.value.fields["operation"] == "filter enable"
    assert error_text(error.value).endswith(
        "Enable it first (mailctl filter enable paused), then replace it"
    )


# ----------------------------------------------------------------------------
def test_a_multi_line_replacement_of_an_enabled_rule_still_goes_ahead(
    reparse,
):
    """The control: only the disabled form needs the test on one line."""
    merged = merge_rule(
        DISABLED_SCRIPT,
        "bin-the-noise",
        [("Subject", ":contains", "two\nlines")],
        [("fileinto", "INBOX.Other")],
        replace=True,
    )

    assert '"two\nlines"' in merged
    reparse(merged)


# ############################################################################
# Switching a rule off and on (#158)
# ############################################################################

# A rule of several tests. Roundcube writes it on the `if false` line as
# `allof (a, b)` -- the tests joined by ", " -- and so does sievelib.
MULTI_TEST_SCRIPT = """require ["fileinto", "body"];
# rule:[invoices]
if allof (header :contains ["from", "sender"] "billing@example.com",
          not header :is "subject" "receipt",
          body :contains "invoice")
{
\tfileinto "INBOX.Bills";
\tstop;
}
# rule:[bin-the-noise]
if header :contains "subject" "newsletter"
{
\tfileinto "INBOX.Noise";
\tstop;
}
"""

MULTI_TEST_LINE = (
    'if false # allof (header :contains ["from", "sender"] '
    '"billing@example.com", not header :is "subject" "receipt", '
    'body :contains "invoice")\n{\n'
)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_disable_writes_the_test_where_roundcube_reads_it(newline, reparse):
    disabled = disable_rule(
        MULTI_TEST_SCRIPT.replace("\n", newline), "invoices"
    )

    assert "# rule:[invoices]\n" + MULTI_TEST_LINE in disabled

    after_if = disabled.split("# rule:[invoices]\nif", 1)[1]

    assert ROUNDCUBE_DISABLED.match(after_if)
    assert 'fileinto "INBOX.Bills";' in disabled
    assert 'if header :contains "subject" "newsletter" {' in disabled
    reparse(disabled)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_disable_then_enable_is_the_rule_it_started_as(newline, reparse):
    start = MULTI_TEST_SCRIPT.replace("\n", newline)

    restored = enable_rule(disable_rule(start, "invoices"), "invoices")

    assert restored == render_script(parse_script(start))
    reparse(restored)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_rule_roundcube_disabled_is_enabled(newline, reparse):
    enabled = enable_rule(DISABLED_SCRIPT.replace("\n", newline), "paused")

    assert (
        "# rule:[paused]\n"
        'if anyof (header :contains "subject" "invoice") {\n'
        '    fileinto "INBOX.Bills";\n'
    ) in enabled
    assert "if false" not in enabled
    reparse(enabled)


# ----------------------------------------------------------------------------
def test_a_rule_sievelib_disabled_is_enabled_too(reparse):
    """sievelib's disablefilter wraps the rule in ``if false { ... }``,
    which a --replace of a disabled rule wrote before #168."""
    enabled = enable_rule(SIEVELIB_DISABLED_SCRIPT, "paused")

    assert "if false" not in enabled
    assert (
        'if anyof (header :contains "subject" "invoice") {\n'
        '    fileinto "INBOX.Bills";\n'
    ) in enabled
    reparse(enabled)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("switch", "script", "name"),
    [
        (disable_rule, DISABLED_SCRIPT, "paused"),
        (enable_rule, DISABLED_SCRIPT, "bin-the-noise"),
    ],
    ids=["disable", "enable"],
)
def test_a_rule_already_switched_returns_the_script_untouched(
    switch, script, name
):
    assert switch(script, name) is script


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("switch", [disable_rule, enable_rule])
def test_switching_an_unknown_rule_names_the_real_ones(switch):
    with pytest.raises(
        MailctlError,
        match=(
            r"no filter named 'phantom'.*Known filters: paused, "
            r"bin-the-noise"
        ),
    ):
        switch(DISABLED_SCRIPT, "phantom")


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kept", "reason"),
    [
        ("", "nothing to restore"),
        ("# was a subject test", "is not a test mailctl can read"),
        (
            '# anyof (header :contains "subject"',
            "is not a test mailctl can read",
        ),
        (
            '# header :contains "a" "b" {} if true',
            "is not a test mailctl can read",
        ),
        ('# body :contains "invoice"', "is not a test mailctl can read"),
    ],
    ids=["nothing", "prose", "truncated", "trailing-block", "not-required"],
)
def test_a_test_that_cannot_be_read_back_is_refused_naming_the_rule(
    kept, reason
):
    script = DISABLED_SCRIPT.replace(
        '# anyof (header :contains "subject" "invoice")', kept
    )

    with pytest.raises(MailctlError, match=r"'paused' cannot be enabled") as e:
        enable_rule(script, "paused")

    assert reason in str(e.value)


# ----------------------------------------------------------------------------
def test_a_test_on_several_lines_cannot_be_disabled():
    script = """require ["fileinto"];
# rule:[long]
if header :contains "subject" text:
one
.
{
    fileinto "INBOX.Long";
}
"""

    with pytest.raises(MailctlError, match="'long' cannot be disabled"):
        disable_rule(script, "long")


# ----------------------------------------------------------------------------
def test_a_rule_with_no_if_cannot_be_disabled():
    with pytest.raises(MailctlError, match="no 'if' test"):
        disable_rule(
            'require ["fileinto"];\n# rule:[all]\nfileinto "INBOX.All";\n',
            "all",
        )


# ----------------------------------------------------------------------------
def test_a_script_of_only_comments_keeps_them():
    text = "# nothing here yet\n# but soon\n"

    assert render_script(parse_script(text)) == text


# ############################################################################
# Diff, naming, backups
# ############################################################################


# ----------------------------------------------------------------------------
def test_script_diff_is_empty_when_nothing_changed():
    """The dry-run diff is the user-facing proof that a merge merged.

    An empty diff for an unchanged script is what lets the CLI say "no
    change" instead of showing a confusing zero-line patch.
    """
    script = merge_simple("", "one", "INBOX.One")

    assert script_diff(script, script) == ""


# ----------------------------------------------------------------------------
def test_script_diff_shows_the_added_rule():
    before = merge_simple("", "one", "INBOX.One")
    after = merge_simple(before, "two", "INBOX.Two")

    diff = script_diff(before, after, name="active")

    assert "active (current)" in diff
    assert "active (proposed)" in diff
    assert "+# rule:[two]" in diff


# ----------------------------------------------------------------------------
def test_rule_names_reports_the_rules_in_order():
    script = merge_simple("", "first", "INBOX.A")
    script = merge_simple(script, "second", "INBOX.B")

    assert rule_names(parse_script(script)) == ["first", "second"]


# ----------------------------------------------------------------------------
def test_render_script_round_trips_through_parse():
    script = merge_simple("", "one", "INBOX.One")

    assert render_script(parse_script(script)) == script


# ----------------------------------------------------------------------------
def test_backup_writes_the_exact_bytes_the_server_had(tmp_path):
    """Restoring must not need mailctl, so the file is a plain copy."""
    text = 'require ["fileinto"];\n# untouched\n'

    target = write_backup(text, backup_path("roundcube", tmp_path / "backups"))

    assert target.parent == tmp_path / "backups"
    assert target.name.startswith("roundcube-")
    assert target.suffix == ".sieve"
    assert target.read_text(encoding="utf-8") == text


# ----------------------------------------------------------------------------
def test_backup_sanitizes_a_script_name_with_path_separators(tmp_path):
    """A server-supplied script name must not be able to escape the dir."""
    target = write_backup(
        "x", backup_path("../../etc/passwd", tmp_path / "backups")
    )

    assert target.parent == tmp_path / "backups"
    assert "/" not in target.name


# ----------------------------------------------------------------------------
def test_backup_failure_raises_rather_than_losing_the_upload_guard(tmp_path):
    """A backup that cannot be written must stop the upload, not proceed.

    The backup is the only thing standing between a bad merge and an
    unrecoverable script, so its failure has to be fatal and named.
    """
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")

    with pytest.raises(MailctlError, match="could not write backup"):
        write_backup("x", backup_path("active", blocker / "backups"))


# ############################################################################
# The connection-failure hint
# ############################################################################


# ----------------------------------------------------------------------------
def test_the_hint_calls_the_port_the_default_only_when_it_is():
    """4190 + starttls from the built-in default is described as such."""
    hint = mxroute_managesieve._connection_hint(
        load_config(argparse.Namespace())
    )

    assert "4190 + starttls is the RFC 5804 / Dovecot default" in hint


# ----------------------------------------------------------------------------
def test_the_hint_names_where_a_typed_port_and_mode_came_from():
    """#55: typed values were reported as "the RFC 5804 / Dovecot default"."""
    config = load_config(argparse.Namespace(sieve_port=1, sieve_tls="none"))
    hint = mxroute_managesieve._connection_hint(config)

    assert "is the RFC 5804 / Dovecot default" not in hint
    assert "port 1 (flag --sieve-port)" in hint
    assert "TLS mode none (flag --sieve-tls)" in hint
    assert "the RFC 5804 / Dovecot default is 4190 + starttls" in hint


# ----------------------------------------------------------------------------
def test_the_hint_does_not_guess_for_a_config_built_by_hand():
    """No recorded source is not the same as a default one."""
    hint = mxroute_managesieve._connection_hint(
        Config(sieve_port=1, sieve_tls="none")
    )

    assert "is the RFC 5804 / Dovecot default" not in hint
    assert "port 1 and TLS mode none" in hint


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tls", "other"),
    [("starttls", "ssl (implicit TLS)"), ("ssl", "starttls")],
)
def test_the_cli_names_the_flag_for_the_other_tls_mode(tls, other):
    """#51: the provider names the mode; the CLI says how to choose it, in
    the words it always used."""
    config = load_config(argparse.Namespace(sieve_tls=tls))
    error = mxroute_managesieve._advice(config).error(
        "refused.", "connection_failed"
    )

    assert error.code == "connection_failed"
    assert error.fields["advice"] == "try_setting"
    assert "--sieve-tls " not in str(error)
    assert f"The other TLS mode, {other}, is the alternative." in str(error)
    assert f" Try --sieve-tls {other} as the alternative. Also " in (
        error_text(error)
    )
    assert error_text(error).startswith("refused. MXroute does not publish")


# ############################################################################
# A header's name is only ever a header name (#175)
# ############################################################################

# Names sievelib's own builder reads as a test before it reads them as a
# header: a "not" prefix negated the rule, and the rest became that test or
# raised. "true" matched every message. "Notes" and "anyof" were already
# right; they stay here as the controls.
TEST_WORDS = [
    "notes",
    "Notes",
    "not",
    "notify",
    "exists",
    "body",
    "size",
    "allof",
    "anyof",
    "true",
    "false",
    "address",
    "envelope",
    "currentdate",
]


# ----------------------------------------------------------------------------
def header_rule(header: str, existing: str = "", **kwargs) -> str:
    criteria = simple_criteria(header, "x")

    return merge_rule(
        existing,
        "r",
        criteria.sieve_conditions(),
        [("fileinto", "INBOX.Notes")],
        criteria.sieve_matchtype(),
        **kwargs,
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("header", TEST_WORDS)
def test_a_header_named_like_a_test_is_a_header_test(header, reparse):
    merged = header_rule(header)
    name = canonical_header(header)

    assert f'if anyof (header :contains "{name}" "x") {{' in merged
    assert "not " not in merged
    assert render_script(parse_script(merged)) == merged

    reparse(merged)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("header", TEST_WORDS)
def test_a_header_named_like_a_test_reads_back_as_that_header(header):
    (rule,) = read_rules(parse_script(header_rule(header)))

    assert [
        (test.header, test.match_type, test.keys) for test in rule.tests
    ] == [(canonical_header(header), "contains", ("x",))]
    assert rule.modelled


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("header", ["notes", "exists", "true"])
def test_replacing_a_disabled_rule_keeps_the_header(header):
    """The replace path builds the test the same way, and the disabled
    form's one-line comment carries it."""
    disabled = disable_rule(header_rule("subject"), "r")
    merged = header_rule(header, disabled, replace=True)

    assert f'if false # anyof (header :contains "{header}" "x")' in merged
    assert f'anyof (header :contains "{header}" "x") {{' in enable_rule(
        merged, "r"
    )


# ----------------------------------------------------------------------------
def test_a_quote_in_a_header_name_is_escaped_and_read_back(reparse):
    """RFC 5322 allows a quote in a field name; unescaped, it ended the
    string early and the script no longer parsed."""
    merged = header_rule('X-A"b')

    assert 'header :contains "X-A\\"b" "x"' in merged

    reparse(merged)

    (rule,) = read_rules(parse_script(merged))

    assert rule.tests[0].header == 'X-A"b'


# ----------------------------------------------------------------------------
def test_a_value_that_starts_with_an_apostrophe_is_still_quoted(reparse):
    """sievelib left a string starting with ' or " unquoted, taking it as
    already quoted; the result did not parse."""
    criteria = simple_criteria("subject", "'tis")

    merged = merge_rule(
        "",
        "r",
        criteria.sieve_conditions(),
        [("fileinto", "'Archive")],
        criteria.sieve_matchtype(),
    )

    assert 'header :contains "Subject" "\'tis"' in merged
    assert 'fileinto "\'Archive";' in merged

    reparse(merged)


# ----------------------------------------------------------------------------
def test_a_condition_that_is_neither_header_nor_body_is_refused():
    with pytest.raises(ValueError, match="not a header or body condition"):
        merge_rule("", "r", [("size", ":over", "1", "2")], [("keep",)])


# ############################################################################
# Filing targets repointed in place (#5)
# ############################################################################

# The folder named four ways that are not a filing target -- a header
# test's key, a hash comment, a bracket comment, a flag list -- beside the
# two that are. Only the last two may change.
RETARGET_SCRIPT = (
    'require ["fileinto","imap4flags"];\n'
    "# rule:[a]\n"
    'if header :is "x-folder" "Old" # Old stays here\n'
    "{\n"
    '  /* file into "Old" */ fileinto :flags ["Old"] "Old";\n'
    '\tfileinto   "Old.Kid" ;\n'
    "}\n"
)


# ----------------------------------------------------------------------------
def test_retarget_changes_the_filing_strings_and_nothing_else():
    after = script_module.retarget_fileinto(
        RETARGET_SCRIPT, {"Old": "New", "Old.Kid": "New.Kid"}
    )

    assert after == RETARGET_SCRIPT.replace(
        '["Old"] "Old";', '["Old"] "New";'
    ).replace('"Old.Kid" ;', '"New.Kid" ;')


# ----------------------------------------------------------------------------
def test_retarget_with_nothing_to_rename_returns_the_script_as_it_was():
    assert (
        script_module.retarget_fileinto(RETARGET_SCRIPT, {"Other": "X"})
        == RETARGET_SCRIPT
    )


# ----------------------------------------------------------------------------
def test_retarget_reads_and_writes_escaped_folder_names():
    text = 'require ["fileinto"];\nif true {\n  fileinto "A\\"q";\n}\n'

    after = script_module.retarget_fileinto(text, {'A"q': 'B\\z"'})

    assert (
        after
        == 'require ["fileinto"];\nif true {\n  fileinto "B\\\\z\\"";\n}\n'
    )
    assert script_module.fileinto_targets(parse_script(after)) == [
        ("Unnamed rule 1", 'B\\z"')
    ]


# ----------------------------------------------------------------------------
def test_filing_targets_include_a_disabled_rule(roundcube_script):
    disabled = disable_rule(roundcube_script, "bin-the-noise")

    assert script_module.fileinto_targets(parse_script(disabled)) == [
        ("keep-boss", "INBOX.Boss"),
        ("bin-the-noise", "INBOX.Noise"),
    ]


# ----------------------------------------------------------------------------
def test_a_rewrite_that_does_not_come_out_as_asked_is_refused(monkeypatch):
    """The parse-both check is what stands behind the splice; seen to
    fire here by making the splice write the wrong name."""
    monkeypatch.setattr(script_module, "_requote", lambda value: '"Wrong"')

    with pytest.raises(MailctlError, match="rewritten in place"):
        script_module.retarget_fileinto(RETARGET_SCRIPT, {"Old": "New"})


# ----------------------------------------------------------------------------
def test_a_script_the_lexer_cannot_scan_is_refused():
    with pytest.raises(MailctlError, match="cannot scan"):
        script_module.retarget_fileinto('fileinto "Old";\n@\n', {"Old": "N"})


# ############################################################################
# Rules rearranged: reordered, merged, removed (#21)
# ############################################################################

# Two rules the same filter apart from their keys, one sievelib-named
# (``# Filter:``) so the component's own dialect reads the names.
REARRANGE_SCRIPT = (
    'require ["fileinto"];\n'
    "# Filter: a\n"
    'if header :contains "To" "a@x.test" {\n'
    '    fileinto "Trash";\n'
    "    stop;\n"
    "}\n"
    "# Filter: b\n"
    'if anyof (header :contains "to" ["b@x.test", "a@x.test"]) {\n'
    '    fileinto "Trash";\n'
    "    stop;\n"
    "}\n"
    "# Filter: c\n"
    'if header :contains "subject" "c" {\n'
    '    fileinto "Other";\n'
    "}\n"
)


# ----------------------------------------------------------------------------
def test_rearranging_reorders_merges_and_drops(reparse):
    """The survivor keeps its own shape and spelling; a repeated key is
    kept once; a rule no slot names is dropped."""
    after = script_module.rearrange_rules(REARRANGE_SCRIPT, [(0, [1])])

    reparse(after)

    assert rule_names(parse_script(after)) == ["a"]
    assert 'header :contains "To" ["a@x.test", "b@x.test"]' in after

    moved = script_module.rearrange_rules(REARRANGE_SCRIPT, [(2, []), (0, [])])

    assert rule_names(parse_script(moved)) == ["c", "a"]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "layout",
    [[(0, []), (0, [])], [(0, [0])], [(3, [])], [(0, [1]), (1, [])]],
    ids=["twice", "itself", "missing", "absorbed-and-kept"],
)
def test_a_layout_naming_a_rule_twice_or_not_there_is_refused(layout):
    with pytest.raises(MailctlError, match="at most once"):
        script_module.rearrange_rules(REARRANGE_SCRIPT, layout)


# ----------------------------------------------------------------------------
TRASH_BODY = ' {\n    fileinto "Trash";\n    stop;\n}\n'


@pytest.mark.parametrize(
    "second",
    [
        'if header :contains "to" "b" {\n    fileinto "Junk";\n    stop;\n}\n',
        'if header :is "to" "b"' + TRASH_BODY,
        'if header :contains "cc" "b"' + TRASH_BODY,
        'if header :comparator "i;octet" :contains "to" "b"' + TRASH_BODY,
        'if header :contains ["to", "cc"] "b"' + TRASH_BODY,
        'if allof (header :contains "to" "b", header :contains "cc" "b")'
        + TRASH_BODY,
        "if false" + TRASH_BODY,
    ],
    ids=[
        "action",
        "match",
        "header",
        "comparator",
        "headers",
        "tests",
        "disabled",
    ],
)
def test_a_merge_that_would_change_what_is_filed_is_refused(second):
    """The component's own guard, whatever the caller decided."""
    source = (
        'require ["fileinto"];\n# Filter: a\n'
        'if header :contains "to" "a"' + TRASH_BODY + "# Filter: b\n" + second
    )

    with pytest.raises(MailctlError, match="cannot be merged"):
        script_module.rearrange_rules(source, [(0, [1])])


# ----------------------------------------------------------------------------
# Keys holding a quote and a backslash, each ending in an escaped quote:
# sievelib 1.5 cut the closing quote off such a key in a list, so the
# script it rendered no longer parsed (#242).
QUOTED_KEYS = '["say \\"hi\\"", "back\\\\slash \\"q\\""]'
QUOTED_BODY = ' {\n    fileinto "Trash";\n}\n'
LISTED_KEYS_SCRIPT = (
    'require ["fileinto"];\n'
    "# Filter: a\n"
    f'if header :contains "subject" {QUOTED_KEYS}{QUOTED_BODY}'
)


# ----------------------------------------------------------------------------
def test_a_merge_keeps_keys_ending_in_an_escaped_quote(reparse):
    """Red under sievelib 1.5 without the fix: ``"say \\"hi\\"`` came out
    with its closing quote gone."""
    first, second = QUOTED_KEYS[1:-1].split(", ")
    source = (
        'require ["fileinto"];\n'
        f'# Filter: a\nif header :contains "subject" {first}{QUOTED_BODY}'
        f'# Filter: b\nif header :contains "subject" {second}{QUOTED_BODY}'
    )

    after = script_module.rearrange_rules(source, [(0, [1])])

    reparse(after)
    assert f'header :contains "subject" {QUOTED_KEYS}' in after


# ----------------------------------------------------------------------------
def test_a_listed_key_ending_in_an_escaped_quote_survives_a_render(reparse):
    """A script that merely holds such a list is re-rendered by every
    change, not only a merge."""
    after = script_module.render_script(
        script_module.parse_script(LISTED_KEYS_SCRIPT)
    )

    reparse(after)
    assert after == LISTED_KEYS_SCRIPT.replace("\n#", "\n\n#", 1)


# ----------------------------------------------------------------------------
def test_disabling_keeps_a_listed_key_ending_in_an_escaped_quote(reparse):
    """The test Roundcube keeps after ``if false`` is rendered too, and
    switching the rule back on reads it from there."""
    disabled = script_module.disable_rule(LISTED_KEYS_SCRIPT, "a")

    reparse(disabled)
    assert f'# header :contains "subject" {QUOTED_KEYS}\n' in disabled

    restored = script_module.enable_rule(disabled, "a")

    assert restored == script_module.render_script(
        script_module.parse_script(LISTED_KEYS_SCRIPT)
    )


# ----------------------------------------------------------------------------
# An action holding a listed string that ends in an escaped quote: the
# renders that read a rule rather than write one (#249).
QUOTED_FLAGS = 'addflag ["\\\\Seen", "say \\"hi\\""];'


def flagged_rule(name: str, flags: str = QUOTED_FLAGS) -> str:
    """A rule filing to Trash after adding ``flags``."""
    return (
        f'# Filter: {name}\nif header :contains "subject" "{name}" {{\n'
        f'    {flags}\n    fileinto "Trash";\n}}\n'
    )


# ----------------------------------------------------------------------------
def test_a_read_rule_holds_its_actions_as_the_script_writes_them():
    """Red under sievelib 1.5 without the fix: the effect read
    ``"say \\"hi\\"]`` with its closing quote gone."""
    source = 'require ["fileinto", "imap4flags"];\n' + flagged_rule("a")

    (rule,) = read_rules(script_module.parse_script(source))

    assert rule.effects == (QUOTED_FLAGS, 'fileinto "Trash";')


# ----------------------------------------------------------------------------
def test_the_merge_compares_actions_as_the_script_writes_them():
    """Red under sievelib 1.5 without the fix, for the same reason."""
    (entry,) = script_module.parse_script(
        'require ["fileinto", "imap4flags"];\n' + flagged_rule("a")
    ).filters

    assert script_module._action_source(entry["content"]) == [
        QUOTED_FLAGS,
        'fileinto "Trash";',
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("flags", "merges"),
    [
        (QUOTED_FLAGS, True),
        ('addflag ["\\\\Seen", "say \\"hi\\\\"];', False),
    ],
    ids=["same-flags", "flag-ending-in-a-backslash"],
)
def test_actions_ending_in_an_escaped_quote_merge_only_when_equal(
    flags, merges, reparse
):
    """A flag ending ``\\"`` and one ending ``\\\\`` stay two actions."""
    source = (
        'require ["fileinto", "imap4flags"];\n'
        + flagged_rule("a")
        + flagged_rule("b", flags)
    )

    if not merges:
        with pytest.raises(MailctlError, match="cannot be merged"):
            script_module.rearrange_rules(source, [(0, [1])])

        return

    after = script_module.rearrange_rules(source, [(0, [1])])

    reparse(after)
    assert QUOTED_FLAGS in after


# ############################################################################
# Rules renamed in place (#216)
# ############################################################################


# ----------------------------------------------------------------------------
def rename(script: str, old: str, new: str) -> str:
    """``MxrouteDialect.rename_rule``, Roundcube's names and all."""
    return MxrouteDialect.rename_rule(script, old, new)


# ----------------------------------------------------------------------------
def test_a_rename_rewrites_the_name_line_and_no_other_byte():
    """The comments, the body comment, and Roundcube's layout all
    survive, which a parse and re-render would not keep."""
    after = rename(COMMENTED_SCRIPT, "keep-boss", "The boss")

    assert after == COMMENTED_SCRIPT.replace(
        "# rule:[keep-boss]", "# rule:[The boss]"
    )


# ----------------------------------------------------------------------------
def test_a_renamed_disabled_rule_stays_disabled_where_roundcube_reads_it():
    after = rename(DISABLED_SCRIPT, "paused", "Invoices, paused")

    assert after == DISABLED_SCRIPT.replace(
        "# rule:[paused]", "# rule:[Invoices, paused]"
    )
    assert [
        (rule.name, rule.disabled) for rule in MxrouteDialect.read_rules(after)
    ] == [("Invoices, paused", True), ("bin-the-noise", False)]


# ----------------------------------------------------------------------------
def test_a_rename_keeps_a_crlf_script_crlf(roundcube_script):
    crlf = roundcube_script.replace("\n", "\r\n")

    after = rename(crlf, "bin-the-noise", "Newsletters")

    assert after == crlf.replace(
        "# rule:[bin-the-noise]", "# rule:[Newsletters]"
    )


# ----------------------------------------------------------------------------
def test_a_sievelib_named_rule_is_renamed_into_roundcubes_form():
    script = 'require ["fileinto"];\n# Filter: old\nkeep;\n'

    assert rename(script, "old", "new") == (
        'require ["fileinto"];\n# rule:[new]\nkeep;\n'
    )


# ----------------------------------------------------------------------------
def test_of_two_rules_with_one_name_the_first_is_renamed():
    """The first is the one every other command names, too."""
    script = "# rule:[dup]\nkeep;\n# rule:[dup]\ndiscard;\n"

    assert rename(script, "dup", "one") == (
        "# rule:[one]\nkeep;\n# rule:[dup]\ndiscard;\n"
    )


# ----------------------------------------------------------------------------
def test_a_stale_marker_above_another_rules_name_is_left_alone():
    """sievelib names a rule by the last marker above it, so the first
    comment reading 'old' names rule 'x', not rule 'old'."""
    script = "# rule:[old]\n# rule:[x]\nkeep;\n# rule:[old]\ndiscard;\n"

    after = rename(script, "old", "new")

    assert after == "# rule:[old]\n# rule:[x]\nkeep;\n# rule:[new]\ndiscard;\n"
    assert MxrouteDialect.rule_names(after) == ["x", "new"]


# ----------------------------------------------------------------------------
def test_renaming_to_the_same_name_returns_the_script_as_it_was():
    assert rename(COMMENTED_SCRIPT, "keep-boss", "keep-boss") == (
        COMMENTED_SCRIPT
    )


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("old", "new", "refusal"),
    [
        ("phantom", "x", "no filter named 'phantom'"),
        ("keep-boss", "bin-the-noise", "already exists"),
        ("keep-boss", "", "cannot be empty"),
        ("keep-boss", "  ", "cannot be empty"),
        ("keep-boss", "a\nb", "control character"),
        ("keep-boss", "a\rb", "control character"),
        ("keep-boss", "tab\there", "control character"),
        ("keep-boss", "trailing ", "would not read back"),
        ("keep-boss", "# Filter: x", "would not read back"),
    ],
    ids=[
        "unknown",
        "taken",
        "empty",
        "blank",
        "newline",
        "carriage-return",
        "tab",
        "trailing-space",
        "marker-inside",
    ],
)
def test_a_rename_that_cannot_land_is_refused(old, new, refusal):
    with pytest.raises(MailctlError, match=refusal):
        rename(COMMENTED_SCRIPT, old, new)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("new", ["a]b", "ends]", "[boxed]", "Café", " lead"])
def test_a_name_the_marker_can_carry_is_written_and_read_back(new):
    after = rename(COMMENTED_SCRIPT, "keep-boss", new)

    assert MxrouteDialect.rule_names(after) == [new, "bin-the-noise"]
    assert after == COMMENTED_SCRIPT.replace(
        "# rule:[keep-boss]", f"# rule:[{new}]"
    )


# ----------------------------------------------------------------------------
def test_a_rule_with_no_name_marker_is_refused():
    with pytest.raises(
        MailctlError, match="no name written in the filter set"
    ):
        rename("keep;\n", "Unnamed rule 1", "named")


# ----------------------------------------------------------------------------
def test_a_rewrite_that_does_not_read_back_as_asked_is_refused(monkeypatch):
    """The read-back is what stands behind the splice; seen to fire here
    by making the splice leave the name as it was."""
    monkeypatch.setattr(
        script_module,
        "_rewrite_marker",
        lambda text, name, marker, which, dialect: text,
    )

    with pytest.raises(
        MailctlError, match="no name written in the filter set"
    ):
        rename(COMMENTED_SCRIPT, "keep-boss", "The boss")


# ############################################################################
# A saved rule read back as criteria and actions (#512)
# ############################################################################

SAVED = """require ["fileinto","imap4flags","body","copy","mailbox","reject",
           "variables"];
# rule:[gh]
if anyof (header :contains ["from","to"] "github.com",
          body :text :contains "unsubscribe")
{
\taddflag ["\\\\Seen","$Label1"];
\tfileinto :copy :create "Lists.GitHub";
\tstop;
}
# rule:[boss]
if allof (header :is "from" "boss@example.com", header :is "subject" "Q3")
{
\tsetflag "\\\\Flagged";
\tdiscard;
}
# rule:[off]
if false # header :contains "from" "a"
{
\tdiscard;
}
# rule:[octet]
if header :is :comparator "i;octet" "subject" "x" { discard; }
# rule:[size]
if size :over 100K { discard; }
# rule:[either]
if allof (header :contains ["from","to"] "x",
          header :contains "subject" "y") { discard; }
# rule:[mixed]
if anyof (header :is "from" "x", header :contains "subject" "y") { discard; }
# rule:[reject]
if header :contains "from" "x" { reject "no"; }
# rule:[held]
if header :contains "from" "x" { addflag "held" "\\\\Seen"; }
"""


# ----------------------------------------------------------------------------
def test_a_saved_rule_reads_back_as_its_criteria_and_actions():
    """#512. Red if a header, a value, the body test, a flag, the folder,
    or ``:copy`` (a kept copy) is lost on the way back."""
    criteria, spec = mxroute_sieve.read_filter(SAVED, "gh")

    assert criteria.match == "any"
    assert criteria.compare == "contains"
    assert [(term.header, term.value) for term in criteria.terms] == [
        ("From", "github.com"),
        ("To", "github.com"),
    ]
    assert criteria.body == ["unsubscribe"]
    assert spec == ActionSpec(
        fileinto="Lists.GitHub", flags=("\\Seen", "$Label1"), keep=True
    )


# ----------------------------------------------------------------------------
def test_an_allof_rule_and_setflag_read_back():
    criteria, spec = mxroute_sieve.read_filter(SAVED, "boss")

    assert (criteria.match, criteria.compare) == ("all", "is")
    assert len(criteria.terms) == 2
    assert spec == ActionSpec(discard=True, flags=("\\Flagged",))


# ----------------------------------------------------------------------------
def test_a_value_ending_in_a_quote_reads_back_whole():
    """One quote is taken off each end and no more. Red if an escaped
    quote at the end of a value is stripped as the closing one is."""
    script = (
        'require ["imap4flags"];\n# rule:[q]\n'
        'if header :is "Subject" "say \\"hi\\"" {\n    keep;\n}\n'
    )

    criteria, _ = mxroute_sieve.read_filter(script, "q")

    assert [term.value for term in criteria.terms] == ['say "hi"']


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("off", "switched off"),
        ("octet", "i;octet"),
        ("size", "'size' test"),
        ("either", "either of two"),
        ("mixed", "one match type"),
        ("reject", "'reject' action"),
        pytest.param(
            "held",
            "in a variable",
            marks=pytest.mark.skipif(
                tuple(map(int, version("sievelib").split(".")[:2])) < (1, 6),
                reason="sievelib 1.5 parses away the variable's name, so "
                "the rule reads as adding its flags",
            ),
        ),
    ],
)
def test_a_rule_the_criteria_cannot_say_is_refused_saying_why(name, why):
    with pytest.raises(MailctlError) as caught:
        mxroute_sieve.read_filter(SAVED, name)

    assert caught.value.code == "filter_not_modelled"
    assert caught.value.fields["filter"] == name
    assert why in caught.value.fields["why"]


# ----------------------------------------------------------------------------
def test_a_rule_that_is_not_there_is_refused():
    with pytest.raises(MailctlError) as caught:
        mxroute_sieve.read_filter(SAVED, "nope")

    assert caught.value.code == "no_such_filter"


# ############################################################################
# Each rule's own text (#584)
# ############################################################################

WEBMAIL = (
    "# a note before anything\r\n"
    'require ["fileinto","imap4flags"];\r\n'
    "# rule:[keep-boss]\r\n"
    'if header :contains "from" "boss@example.com"\r\n'
    "{\r\n"
    '\tfileinto "INBOX.Boss";\r\n'
    "\tstop;\r\n"
    "}\r\n"
    "\r\n"
    "  # kept for the newsletter rule\r\n"
    "# rule:[bin-the-noise]\r\n"
    'if false # anyof (header :contains "subject" "newsletter")\r\n'
    "{\r\n"
    '\tfileinto "INBOX.Noise";\r\n'
    "}\r\n"
    "# after the last rule\r\n"
)


# ----------------------------------------------------------------------------
def test_each_rule_carries_its_own_text_as_the_webmail_wrote_it():
    """The webmail's layout: each rule from its comments to its closing
    brace, line endings and indentation as stored; the note before
    ``require``, ``require`` itself, and the comment after the last rule
    are no rule's. Red if a block takes in ``require`` or the text
    around it, re-renders a rule, or loses a carriage return."""
    sources = MxrouteDialect.rule_sources(WEBMAIL)

    assert sources == [
        "# rule:[keep-boss]\r\n"
        'if header :contains "from" "boss@example.com"\r\n'
        "{\r\n"
        '\tfileinto "INBOX.Boss";\r\n'
        "\tstop;\r\n"
        "}",
        "  # kept for the newsletter rule\r\n"
        "# rule:[bin-the-noise]\r\n"
        'if false # anyof (header :contains "subject" "newsletter")\r\n'
        "{\r\n"
        '\tfileinto "INBOX.Noise";\r\n'
        "}",
    ]
    assert len(sources) == len(MxrouteDialect.read_rules(WEBMAIL))


# ----------------------------------------------------------------------------
def test_a_rule_mailctl_cannot_read_as_criteria_still_has_its_text():
    """Every rule of a set mailctl reads only in part has its text, one
    per rule ``read_rules`` gives, ``elsif`` and ``else`` each their own.
    Red if the two lists stop lining up."""
    script = SAVED + (
        "# rule:[branches]\nif true { keep; }\nelsif false { discard; }\n"
        "else { stop; }\n"
    )
    sources = MxrouteDialect.rule_sources(script)
    rules = MxrouteDialect.read_rules(script)

    assert len(sources) == len(rules)
    assert sources[-3:] == [
        "# rule:[branches]\nif true { keep; }",
        "elsif false { discard; }",
        "else { stop; }",
    ]

    for rule, text in zip(rules, sources, strict=True):
        if not rule.name.startswith("Unnamed"):
            assert f"# rule:[{rule.name}]" in text


# ----------------------------------------------------------------------------
def test_a_rule_with_non_ascii_text_is_cut_where_it_ends():
    """The lexer counts in utf-8 bytes, so a character slice would cut
    every rule after a non-ASCII one in the wrong place. Red if the
    offsets are applied to the text rather than its bytes."""
    script = (
        'require ["fileinto"];\n'
        "# rule:[café ☕]\n"
        'if header :contains "subject" "Grüße 🎉" { fileinto "INBOX.Café"; }\n'
        "# rule:[next]\n"
        'if header :contains "from" "a@example.com" { stop; }\n'
    )

    assert MxrouteDialect.rule_sources(script) == [
        "# rule:[café ☕]\n"
        'if header :contains "subject" "Grüße 🎉" { fileinto "INBOX.Café"; }',
        '# rule:[next]\nif header :contains "from" "a@example.com" { stop; }',
    ]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("script", ["", "\n", 'require ["fileinto"];\n'])
def test_a_set_with_no_rules_has_no_texts(script):
    assert MxrouteDialect.rule_sources(script) == []


# ----------------------------------------------------------------------------
def test_a_set_that_will_not_parse_has_no_texts_to_give():
    with pytest.raises(MailctlError) as caught:
        MxrouteDialect.rule_sources("if header {\n")

    assert caught.value.code == "filterset_unparseable"
