"""Adding matches to a saved filter (#598), driven as a front-end would.

The Sieve side is ``FakeSieveSession``; the message a match is taken from
comes from the conftest IMAP double.
"""

import re
from pathlib import Path

import pytest
from utilities_support import FakeSieveSession, mxroute

from mailctl import MailctlError, utilities
from mailctl.criteria import Criteria, Term
from mailctl.providers.mxroute import MxrouteDialect
from mailctl.utilities.extend import (
    NARROWS,
    UNCHANGED,
    WIDENS,
    ExtendRequest,
    LikeMessage,
)
from mailctl.utilities.mail import header_values

# Written as mailctl writes it, so another filter's text changing shows.
# "first" and "last" are neighbours nothing may touch.
SCRIPT = """require ["fileinto", "mailbox", "body"];
# rule:[first]
if anyof (header :contains "To" "me@example.com") {
    fileinto "INBOX.First";
    stop;
}
# rule:[target]
if TESTS {
    fileinto :create "INBOX.Lists";
    stop;
}
# rule:[last]
if anyof (header :contains "To" "you@example.com") {
    discard;
    stop;
}
"""

ANY_TWO = (
    'anyof (header :contains "List-Id" "cli.github.com", '
    'header :contains "From" "notifications@gitlab.com")'
)

LISTED = (
    b"From: GitHub <noreply@github.com>\r\n"
    b"List-Id: repo* <repo.github.com>\r\n"
    b"Subject: [repo] New issue\r\n\r\n"
)
SENT = b"From: A Person <person@example.org>\r\nSubject: Hello\r\n\r\n"
NOBODY = b"Subject: no sender\r\n\r\n"


# ----------------------------------------------------------------------------
def script(tests: str) -> str:
    return SCRIPT.replace("TESTS", tests)


# ----------------------------------------------------------------------------
@pytest.fixture
def extend(fake_imap, imap_session, imap_config, tmp_path):
    """Plan matches added to "target", whose tests are the first argument;
    returns the plan and the Sieve double."""
    fake_imap.messages = {41: LISTED, 42: SENT, 43: NOBODY}
    imap_config.backup_dir = tmp_path / "backups"

    def plan(tests: str, *, like: int | None = None, **given):
        sieve = FakeSieveSession(
            script=script(tests), caps=["fileinto", "mailbox", "body"]
        )
        session = mxroute(sieve, imap_session)
        matches = Criteria(
            terms=[Term(*pair) for pair in given.pop("terms", ())],
            body=given.pop("body", []),
        )
        request = ExtendRequest(
            given.pop("name", "target"),
            matches,
            LikeMessage(like, "INBOX", **given) if like else None,
        )

        return (
            utilities.extend.plan_extend(session, imap_config, request),
            session,
            sieve,
        )

    return plan


# ----------------------------------------------------------------------------
def refused(call, *args, **kwargs) -> MailctlError:
    with pytest.raises(MailctlError) as caught:
        call(*args, **kwargs)

    return caught.value


# ----------------------------------------------------------------------------
def sources(text: str) -> list[str]:
    return MxrouteDialect.rule_sources(text)


# ----------------------------------------------------------------------------
def test_a_match_goes_after_its_header_matches_and_nothing_else_moves(extend):
    """Red if the filter moves, loses its name, its folder's ``:create``
    or its stop, if a neighbour's text changes, or if the new match lands
    behind a body test."""
    tests = ANY_TWO[:-1] + ', body :text :contains "word")'
    plan, _, _ = extend(tests, like=41)
    before, after = sources(plan.before), sources(plan.after)

    assert plan.extended.criteria.terms[-1] == Term(
        "List-Id", "repo.github.com"
    )
    assert plan.extended.criteria.body == ["word"]
    assert re.search(
        r'"notifications@gitlab.com".*"repo.github.com".*"word"',
        after[1],
        re.DOTALL,
    )
    assert 'fileinto :create "INBOX.Lists";' in after[1]
    assert MxrouteDialect.rule_names(plan.after) == ["first", "target", "last"]
    assert (after[0], after[2]) == (before[0], before[2])

    rules = MxrouteDialect.read_rules
    assert rules(plan.after)[1].actions == rules(plan.before)[1].actions
    assert plan.effect == WIDENS
    assert not plan.match_changed


# ----------------------------------------------------------------------------
def test_a_filter_needing_every_match_still_does_and_takes_less(extend):
    plan, _, _ = extend(ANY_TWO.replace("anyof", "allof"), like=41)

    assert plan.extended.criteria.match == "all"
    assert plan.effect == NARROWS
    assert not plan.match_changed
    assert "allof" in sources(plan.after)[1]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tests",
    [
        'allof (header :contains "From" "boss@example.com")',
        'allof (body :text :contains "boss")',
    ],
    ids=["header", "body"],
)
def test_one_row_saved_as_every_becomes_any(extend, tests):
    """Red if the filter is left needing both, taking almost nothing."""
    plan, _, _ = extend(tests, like=41)

    assert plan.extended.criteria.match == "any"
    assert plan.match_changed
    assert plan.effect == WIDENS
    assert "anyof" in sources(plan.after)[1]


# ----------------------------------------------------------------------------
def test_one_row_saved_as_every_stays_so_when_nothing_is_added(extend):
    plan, _, _ = extend(
        'allof (header :contains "From" "boss@example.com")',
        terms=[("from", "BOSS@example.com")],
    )

    assert plan.extended.criteria.match == "all"
    assert not plan.match_changed


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("uid", "header", "values"),
    [
        (
            41,
            "List-Id",
            {
                "contains": "repo.github.com",
                "is": "repo* <repo.github.com>",
                "matches": "*repo.github.com*",
            },
        ),
        (
            42,
            "From",
            {
                "contains": "person@example.org",
                "is": "A Person <person@example.org>",
                "matches": "*person@example.org*",
            },
        ),
    ],
    ids=["list", "sender"],
)
@pytest.mark.parametrize("compare", ["contains", "is", "matches"])
def test_the_filter_then_takes_the_message_it_was_extended_from(
    extend, compare, uid, header, values
):
    """Read back from the script that would be stored, not off the plan.
    Red if the value is not one that works under the filter's comparison."""
    plan, _, _ = extend(f'anyof (header :{compare} "Subject" "zzz")', like=uid)
    stored, _ = MxrouteDialect.read_filter(plan.after, "target")

    assert stored.compare == compare
    assert stored.terms[-1] == Term(header, values[compare])
    assert stored.matches(header_values(plan.message.headers))


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tests", "row"),
    [
        (
            'anyof (header :contains "List-Id" "github.com")',
            Term("List-Id", "github.com"),
        ),
        (
            'anyof (header :matches "list-id" "*<repo.*")',
            Term("List-Id", "*<repo.*"),
        ),
    ],
    ids=["contains", "matches"],
)
def test_a_row_that_already_matches_the_message_is_named_and_kept(
    extend, imap_config, tests, row
):
    plan, session, sieve = extend(tests, like=41)

    assert not plan.changes
    assert plan.present.terms == [row]
    assert plan.effect == UNCHANGED
    assert plan.after == plan.before

    error = refused(
        utilities.extend.execute_extend, session, imap_config, plan
    )

    assert error.code == "nothing_to_change"
    assert "put_script" not in sieve.names()


# ----------------------------------------------------------------------------
def test_a_given_match_is_there_only_as_the_same_header_and_value(extend):
    """Case aside. ``github.com`` in the filter does not stand for a longer
    value given outright, as it does for one taken from a message."""
    plan, _, _ = extend(
        'anyof (header :contains "List-Id" "github.com")',
        terms=[
            ("List-Id", "repo.github.com"),
            ("list-id", "GitHub.com"),
            ("From", "github.com"),
            ("From", "GITHUB.com"),
        ],
        body=["word", "WORD"],
    )

    assert plan.added.terms == [
        Term("List-Id", "repo.github.com"),
        Term("From", "github.com"),
    ]
    assert plan.added.body == ["word"]
    assert plan.present.terms == [Term("List-Id", "github.com")]


# ----------------------------------------------------------------------------
def test_a_match_given_for_the_header_like_picks_replaces_it(extend):
    plan, _, _ = extend(
        'anyof (header :contains "Subject" "zzz")',
        like=41,
        terms=[("List-Id", "other.example.com")],
    )

    assert plan.added.terms == [Term("List-Id", "other.example.com")]


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tests", "name", "code", "why"),
    [
        (ANY_TWO, "phantom", "no_such_filter", "first, target, last"),
        (f"false # {ANY_TWO}\n", "target", "filter_not_modelled", "off"),
        (
            'anyof (address :is "From" "a@b.c")',
            "target",
            "filter_not_modelled",
            "'address' test",
        ),
    ],
    ids=["missing", "off", "not-readable"],
)
def test_a_filter_that_cannot_be_extended_is_refused(
    extend, tests, name, code, why
):
    error = refused(extend, tests, name=name, terms=[("From", "x@y.z")])

    assert error.code == code
    assert why in str(error)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("derive", ["auto", "cc,reply-to"])
def test_a_message_with_nothing_to_take_is_refused(extend, derive):
    error = refused(extend, ANY_TWO, like=43, derive=derive)

    assert error.code == "no_criteria"
    assert error.fields["uid"] == 43


# ----------------------------------------------------------------------------
def test_a_body_match_is_refused_where_the_filter_compares_whole_values(
    extend,
):
    error = refused(
        extend, 'anyof (header :is "Subject" "zzz")', body=["word"]
    )

    assert error.code == "body_compare"
    assert "target" in str(error)


# ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("request_", "code"),
    [
        (ExtendRequest("target"), "no_criteria"),
        (
            ExtendRequest(
                "target", Criteria(terms=[Term("From", "a")], unread=True)
            ),
            "state_in_rule",
        ),
    ],
    ids=["nothing", "state"],
)
def test_a_request_no_server_could_carry_out_reads_nothing(
    imap_config, request_, code
):
    sieve = FakeSieveSession(script=script(ANY_TWO))

    assert (
        refused(
            utilities.extend.plan_extend,
            mxroute(sieve),
            imap_config,
            request_,
        ).code
        == code
    )
    assert sieve.names() == []


# ----------------------------------------------------------------------------
def test_an_extension_is_backed_up_then_uploaded(extend, imap_config):
    plan, session, sieve = extend(ANY_TWO, like=41)

    assert "put_script" not in sieve.names()

    path = utilities.extend.execute_extend(session, imap_config, plan)

    assert Path(path).read_bytes() == plan.before.encode()
    assert ("put_script", "managesieve", plan.after) in sieve.calls


# ----------------------------------------------------------------------------
def test_an_extension_is_refused_once_the_filter_set_changed(
    extend, imap_config
):
    plan, session, sieve = extend(ANY_TWO, like=41)
    sieve.script += "# changed elsewhere\n"

    error = refused(
        utilities.extend.execute_extend, session, imap_config, plan
    )

    assert error.code == "filterset_changed"
    assert "put_script" not in sieve.names()


# ----------------------------------------------------------------------------
def test_a_disabled_extension_refuses_what_is_added_not_what_was_there(
    extend, imap_config
):
    """The filter creates its folder and tests a body already: neither is
    mailctl's to refuse. A body match added now is."""
    imap_config.disabled_extensions = frozenset({"mailbox", "body"})
    tests = 'anyof (body :text :contains "old")'

    plan, _, _ = extend(tests, like=41)

    assert 'fileinto :create "INBOX.Lists";' in plan.after

    error = refused(extend, tests, body=["new"])

    assert error.code == "extension_disabled"
