---
paths:
  - "mailctl/cli.py"
  - "mailctl/json_output.py"
  - "mailctl/criteria.py"
  - "mailctl/api/**"
  - "tests/test_cli*.py"
  - "tests/snapshots/**"
  - "tests/cli_support.py"
  - "docs/**"
---

# mailctl Conventions — the command surface

Path-scoped detail moved out of `.claude/CONVENTIONS.md`, which stays always
loaded as the short core; read the core's *Where the detail lives* for
the whole map. Claude Code loads this file only when a file matching
the `paths:` above is read or edited.

## The command surface

The decision, *Read and write are separate*, the group tree, and the
user-facing noun are in the core's own *The command surface*.

**No option is taken by a prefix of its name** (`allow_abbrev=False`, in
the CLI's parsers and the API's): a script's `--jso` working today would
stop the day an option sharing the prefix is added ([#352][i352]).

**A command line is refused through `cli.Parser`.** mailctl's own
refusals go through `Parser.refuse`, in words that quote nothing typed
but a command or an option's name; argparse's go through `Parser.error`,
which words them by `json_output.rejection` (*Credentials*). Either way
the exit is 2 after argparse's usage block, and the refusal carries a
code: `invalid_arguments` unless it has one of its own, such as
`gone_command`, `gone_option`, or `setting_invalid` for a bad value given
to a connection flag ([#352][i352], [#364][i364]).

**`--provider` and `--env-file` may come before the command, between a
group and its action, or after it** ([#243][i243], [#265][i265]); given
more than once, the later wins. Before the command or its action,
`--env-file` needs its PATH: a bare one would take the next word of the
command as its file, so that is refused, naming it. `config migrate` and
`version` read no settings: `config migrate` refuses either given anywhere
before it, and `version` ignores both, opening no env file ([#612][i612]).

**`filter add` saves a filter; `filter apply` acts on mail already
delivered.** `filter add` writes the rule into the active script and touches
no message; `filter apply` is the only command that acts on existing mail
([#149][i149]). So `--max-messages` and `--move-threshold` are `filter
apply`'s and not `filter add`'s, `filter add` asks nothing and takes no
`--yes`, and `filter add` ends by saying the mail already there was left alone
and pointing at `filter apply`. Both take their criteria as flags **or** as
`--filter FILE|-` (a filter file, or `-` for stdin), never both — `--match`
and `--compare` count as flags, since the document carries its own — and both
take `--like UID`, which pre-fills the criteria from a message in `--folder`.
`--like` merges with criteria flags exactly as `mail search --like` does, and
is refused with `--filter`, since each supplies the whole set. Every one of
these refusals is made before connecting. The value `--like` fills in depends
on the comparison, so that the criteria match the message they came from
([#680 - like under is][i680]): for `contains`, the address or List-Id; for
`matches`, the same between wildcards; for `is`, the whole header.

**`filter add --replace` keeps a filter creating its folder on delivery**
([#679 - edit drops :create][i679]). No flag or API parameter sets this, so
mailctl reads it from the filter being replaced (`rules.keep_delivery_create`)
and shows it in the plan. The folder creation is dropped only where the
`mailbox` extension is disabled or not offered.

**Dates and message state select delivered mail only** ([#152][i152]).
`--since`, `--before`, `--older-than`, `--unread`, and `--flagged` are
`mail search`, `mail senders`, and `filter apply` criteria, always ANDed with
the rest. `filter add` and `filter extend` refuse them before connecting, from
flags or, for `filter add`, a `--filter` document, because a message being
delivered is new, unread, and unflagged; and `filter add` has no date
`--before`, since its `--before NAME` places the rule. `--body` is in all of
these, and is always a substring test.

**The split was decided over a recorded objection** (operator, 2026-09-28):
it puts the tool's two halves, the rule and the existing mail, in two
commands. `filter apply` taking the same `--like` and `--filter` as `filter
add` is what keeps the two in step.

**`mail search` finds messages and never writes.**:

- `--like UID` pre-fills the criteria from a message, and `--build-filter
  [--json]` prints the filter those criteria make and saves nothing
  ([#148][i148]). A criteria flag given with `--like` replaces what was
  derived for its own header and adds any other; `--match` and
  `--compare` govern the whole set (`criteria.merge_criteria`). The
  `--json` form is the filter document `filter add --filter` and `filter
  apply --filter` read: versioned, criteria only, written and read by
  `criteria.dump_filter` / `load_filter`, which refuse a version or a key
  they do not know.
- `--raw QUERY` is the escape hatch, a query in the host's own search
  language. Each provider declares it, and it is offered only where
  declared, like every other capability-gated option (*Providers*).

**`filter rename OLD NEW` changes a rule's name and no other byte**
([#216][i216]). The dialect rewrites the name marker where it sits and
reads the result back, so the rule's body, position, and disabled state,
and every other rule and comment, are kept exactly, and the diff is of the
script's own bytes. An unknown OLD, an empty or taken NEW (coded
`rule_name_taken`), and a NEW the dialect cannot read back as itself are
refused before any upload.

**`filter extend NAME` adds matches to a saved filter** ([#598 - extend a
filter][i598]) and keeps its name, its place, what it does, and how its rows
are compared. It takes `filter add`'s match options and `--like`; `--match`,
`--compare`, `--filter`, the actions, and the placement options are not
options of it. How the rows are combined changes in one case: a filter whose
single row was saved as "every" becomes "any" when a match is added. A match
already there is not added again, and with none left to add nothing is
uploaded. A filter that is switched off, or that mailctl cannot write back as
it is, is refused. It asks nothing, as `filter add` does, so where the filter
will take less mail it also warns on stderr. Without `--like` it opens no
mail connection.

**`mail view` stays read-only; `mail mark` is its write twin.** `mail mark
UID...` takes `--read`, `--unread`, `--flag`, `--unflag`, `--keyword K`, and
`--no-keyword K`, several at once, over separate add-flag and remove-flag
transport operations ([#150][i150]).

**`mail delete UID...` moves to the trash folder unless told otherwise**
([#548][i548]). The folder is the one the server marks, else
`trash_folder`; with neither it is refused, `no_trash_folder`, and never
falls back to an expunge. `--discard`, `delete_mode = "discard"`, and
deleting from the trash folder itself are for good, and the prompt says so.
`--trash` overrides the setting and never deletes for good. A missing UID
or more than `--max-messages` refuses the whole command.

**`mail move UID... FOLDER` refuses in the same way**, and a folder that does
not exist is refused, never made ([#547 - move or delete one message][i547],
[#647 - move several][i647]). With one UID the `--json` plan has one
`message`, which scripts read; with several it has `count` and `messages`. In
the API the parameter decides, `uid` or `uids`, whatever the list's length.

**`mail reply UID --text FILE|-` sends one reply, once** ([#538 - the reply
command][i538]), **and `mail send --to ADDRESS --subject TEXT --text FILE|-`
sends one new message, once** ([#541 - the send command][i541]). Each shows
the whole message, asks, sends, and keeps a copy; a reply also marks the
original as answered. `--json` prints the plan, so it needs `--dry-run`. Both
run through `send_once` in `cli.py`, so what follows holds for both except
where it names one. `mail draft send` runs through it too: what is said here
of the exit status, `args.sending`, and the host's cautions holds for it.

- **`mail send` takes its recipients from `--to`, `--cc`, and `--bcc`**, each
  repeatable, and each value one address or several separated by commas or
  semicolons. `--to` or `--bcc` is required; with neither, the command line is
  refused, exit 2. `--subject` is required too, and may be empty. `--from`
  defaults to the mailbox's own address.
- **`mail reply` goes to whom the original names, unless `--to` or `--cc` says
  otherwise** ([#540 - TUI reply][i540]). Both are read as `mail send` reads
  them. Each takes the place of what the original would fill in, and everyone
  named is kept, even an address of the user's own. `--cc` and `--all` cannot
  go together, since both say who is in Cc. `--to` and `--all` can: Cc is then
  everyone in the original's To and Cc, less the user's own addresses, the one
  the reply is from, and whoever `--to` names.
- **`--bcc` sends the message to people whom the message itself does not
  name** ([#785 - Bcc and added headers][i785]). They are named in what the
  command shows before it asks (the review) and in the copy the sender keeps.
  Someone also in To or Cc stays there and is not in Bcc.
- **On a reply, `--bcc` adds people and never stands in for the person
  answered.** With no `--to`, a reply that would have nobody in To or Cc is
  refused, coded `no_recipients`, whoever is in Bcc: the original would be
  marked as answered with nobody answered. An API client that gives `to` as
  `[]` has chosen to have nobody in To, so the API allows that where `bcc`
  names someone, even if the reply then goes only to people in `bcc`.
- **`--header NAME=VALUE` adds a header to a reply or a new message**, and is
  repeatable. The first `=` ends the name. The review lists each one, and an
  added `Reply-To` is shown again just before the question, because it changes
  where answers go.
- **A header that cannot be added is refused with exit 2**, coded
  `added_header_invalid`, by `parse_command_line`, before the text is read or
  a server asked. That includes a `Reply-To` whose address cannot be read. The
  error gives the header's place (*added header 2*), and its name only where
  the whole name is one mailctl knows. It never repeats the value or any other
  name, because either may be a password that lost its option. A value of only
  `=` signs is refused for the same reason: a base64 password ending in `==`
  would otherwise be mailed as a header's name. An unreadable address in
  `--to`, `--cc`, or `--bcc` is refused with exit 1 instead, coded
  `recipient_unreadable`.
- **Every plan of either command has `bcc` and `headers`**, in `--json` and in
  the API, each an empty list where unused.
- **`--no-quote` makes the text the whole reply.** A text that is only the
  quoted original is then refused, coded `text_empty`.
- **Whom `--all` leaves out only because a header names them is shown, with
  that header.** The header says that the original was sent to them, so each
  looks like an address of the user's, but whoever wrote the message may have
  forged it. An address the user's settings name, or the one the reply is
  from, is left out and not shown.
- **A recipient that cannot be read refuses the whole message**, coded
  `recipient_unreadable`. The error names it by its place (*To address 2*) and
  never quotes it. An empty entry, a group, and two addresses with no
  separator between them are refused too, because the user means every word.
  So `compose.read_recipients` reads the recipients, not `read_addresses`,
  which is for a received header and skips an empty entry and a group's name.
- **The exit status says whether the message went**, because a script that
  repeats a failure would send it twice.
  - 0 is a message sent, a dry run, or a no at the question; a copy not kept,
    a mark not made, a draft still there, or a report that could not be
    printed is a warning, still 0.
  - 1 is a failure with nothing sent, and its text says so.
  - 2 is a command line refused before anything ran.
  - 5 (`SEND_UNKNOWN`) is a message that was, or may have been, sent by a
    command that then failed.
  - 130 is an interrupt at any point, and the text says whether the message
    went, or that it may have.
- **`args.sending` holds how far the send has got**, and `main` words every
  failure and interrupt from it: `NOTHING_SENT` from the parser's defaults,
  `MAYBE_SENT` just before the send, then the value `on_accepted` sets, then
  `SENT`. `on_accepted` sets `SENT_REST_UNKNOWN` for a reply,
  `SENT_COPY_UNKNOWN` for a new message, which has no original to mark, and
  `SENT_DRAFT_UNKNOWN` for a draft.
  Between `NOTHING_SENT` and `MAYBE_SENT`, stdout is flushed, so that output
  that cannot be written stops the run while nothing has gone. At `MAYBE_SENT`
  only a code in `NOT_TAKEN`, in `utilities/send.py`, exits 1. Add a code
  there only where it proves that the server never took the message.
  `send_once` sets every value after the default, so a new command that sends
  goes through it.
- **Both interfaces say in the same words whether the message went.** The
  values of `args.sending` are in `json_output.py`, with `send_failure`,
  which words an error from the one that applies. So `NOT_TAKEN` also decides
  the API's `data.sent` ([api.md](api.md) *Sending over the API*).
- **What the host's documentation says against an address is a warning, never
  a refusal** (operator, 2026-12-28: *"caution is fine, don't block"*;
  [providers.md](providers.md)). The server's own refusal is exit 1.
- **`--as-recipient` is refused where no header names the address the message
  was sent to**, coded `no_sender`. It never falls back to the mailbox's own
  address, which the user asked not to write from.
- **`--text` refuses a file the run reads its password from**, coded
  `credential_file`, on standard input too, because the text is shown and
  sent. The path is checked before the file is opened, and the open file is
  checked again. No error quotes the value of `--text`, or an invalid
  `--from`, `--to`, `--cc`, or `--bcc`, since any of them may be a misplaced
  password.

**`mail draft save`, `show`, `send`, and `discard` keep a message to finish
later** ([#543 - drafts][i543]). There is no `list`: `mail search --folder`
with the drafts folder lists them. When a stored draft is removed, and what
one may hold, is [package.md](package.md) *Drafts*.

- **`save` asks nothing, and takes no `--yes`.** `send` and `discard` show the
  whole draft and ask. `discard` deletes for good, whatever the draft holds.
- **Each option of `save` may be left out**, but a draft with no text, no
  subject, and nobody to go to is refused, `draft_empty`. So is an account
  with no folder known to be for drafts, `no_drafts_folder`; none is made.
- **`--replace UID` saves over an earlier draft**, and an option not given
  keeps what that one has. `--subject ''` and an empty `--text` clear those
  two. An empty `--to`, `--cc`, `--bcc`, or `--header` is refused, as in
  `mail send`, so the CLI cannot clear the people or the added headers; the
  API can.
- **`--answers UID` saves a reply to that message of `--folder`**, to its
  sender and with its subject unless told otherwise, and quotes nothing. It
  and `--replace` cannot go together.
- **`send` sends what is stored**, so it takes no option that changes the
  message.
- **A draft that is, or may be, still there after its send is a warning on
  stderr**, under `--yes` too, and the exit is 0. It says that the message was
  sent and not to send the draft again. The words for each reason are
  `json_output.DRAFT_KEPT`, and `json_output.draft_left` makes the warning
  from them for both interfaces. With no sent folder, the review also says
  that a second send could not be caught.
- **A From address that only the draft names is cautioned about, never
  refused**, under `--yes` too: another program, or anybody who can write to
  the folder, may have put it there.
- **`save` and `discard` say on an interrupt what may have been done**, from
  `args.interrupted`, which each sets just before it writes.

**`folder rename` reports what it could not finish, and exits non-zero.** A
subscription change that fails is reported and the next one tried. After a
refused login or a failed connection, no other change is tried and the account
is not read back. The output lists each change still to make, with its
command, then advises checking that `server test` can log in before running
them ([#704 - refused login repeated][i704]). The API's result lists the
changes not tried in `subscriptions_not_attempted`. A rename that fails after
the folder has moved lists the changes not made in the error's
`fields.subscriptions_not_made`.

**A suggested command can be pasted.** `cli.command_for` quotes each
argument a shell would split, so build every suggestion with it.

**A UID from an earlier run can carry its folder's UIDVALIDITY**
([#204][i204]). `mail search` shows the value, and `mail view`, `mail mark`,
`mail move`, `mail delete`, and `--like` take it as `--uidvalidity N`, one
per command since every UID a command takes is in its one folder. A
mismatch refuses the command, coded `uidvalidity_changed`, before any UID
is used; a bare UID is still taken unchecked.

**`config test` checks that a configuration works, and changes nothing**
([#440][i440]): `server test`'s settings block and mail section, printed
by the same code, then one line saying whether the filter server
connected. It exits as `server test` does.

**`server test` stops at a refused password**, its baseline check included:
it exits 1 there rather than send the same password to the filter server
([#704 - refused login repeated][i704]). Drift from the baseline, or any
other reason it cannot be checked, is one line and does not change the exit
code.

**`mail senders` counts a folder's mail by address, domain, or List-Id and
never writes** ([#160][i160]): one search, then headers a page per FETCH,
refused above `--max-messages` (default 5000) before any header is read.

**`--json` is offered where the output is data a script consumes**
([#151][i151]). A report for a person, such as `server test` or `config
test`, offers none, and its layout is not a contract; the contract is its
exit code. The API's `server.test` returns a document of its own instead,
built from the same probes by `utilities.server_test`, never from the CLI's
text. `config.test` returns that document's settings and mail parts, and
`rules` saying only that the filter server connected; one that cannot
connect is an error, coded as `server.test`'s is. With `partial: true` it
answers with the document whatever the servers do, each server's own error
in it. It tries both servers, but skips one that lacks a setting it needs, and
skips both where there is no password ([#608 - partial check][i608]). On a
write command `--json` prints the `--dry-run` plan and is refused without
`--dry-run`, since a document on stdout leaves no room for a prompt; stdout
holds the document alone, and a failure is one JSON line, the last on
stderr, carrying the refusal's code where it is one, and its `fields`
where it has any: the error document the API answers with, built by
`json_output.error` (`cli.failure_line`). A field that cannot be
serialised drops the fields, never the line or its code ([#374][i374]).
A command line
refused before any command runs is the same: under `--json`, wherever it
stands, exit 2's usage block and error line end with a coded JSON line
([#352][i352]).

[i352]: https://github.com/harleypig/mailctl/issues/352
[i364]: https://github.com/harleypig/mailctl/issues/364
[i243]: https://github.com/harleypig/mailctl/issues/243
[i265]: https://github.com/harleypig/mailctl/issues/265
[i149]: https://github.com/harleypig/mailctl/issues/149
[i152]: https://github.com/harleypig/mailctl/issues/152
[i148]: https://github.com/harleypig/mailctl/issues/148
[i216]: https://github.com/harleypig/mailctl/issues/216
[i150]: https://github.com/harleypig/mailctl/issues/150
[i538]: https://github.com/harleypig/mailctl/issues/538
[i540]: https://github.com/harleypig/mailctl/issues/540
[i541]: https://github.com/harleypig/mailctl/issues/541
[i543]: https://github.com/harleypig/mailctl/issues/543
[i547]: https://github.com/harleypig/mailctl/issues/547
[i548]: https://github.com/harleypig/mailctl/issues/548
[i204]: https://github.com/harleypig/mailctl/issues/204
[i440]: https://github.com/harleypig/mailctl/issues/440
[i160]: https://github.com/harleypig/mailctl/issues/160
[i151]: https://github.com/harleypig/mailctl/issues/151
[i374]: https://github.com/harleypig/mailctl/issues/374
[i598]: https://github.com/harleypig/mailctl/issues/598
[i612]: https://github.com/harleypig/mailctl/issues/612
[i608]: https://github.com/harleypig/mailctl/issues/608
[i647]: https://github.com/harleypig/mailctl/issues/647
[i679]: https://github.com/harleypig/mailctl/issues/679
[i680]: https://github.com/harleypig/mailctl/issues/680
[i704]: https://github.com/harleypig/mailctl/issues/704
[i785]: https://github.com/harleypig/mailctl/issues/785
