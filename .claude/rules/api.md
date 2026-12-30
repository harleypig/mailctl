---
paths:
  - "mailctl/api/**"
  - "mailctl/json_output.py"
  - "clients/**"
---

# mailctl Conventions — the API

Path-scoped detail moved out of `.claude/CONVENTIONS.md`, which stays always
loaded as the short core; read the core's *Where the detail lives* for
the whole map. Claude Code loads this file only when a file matching
the `paths:` above is read or edited.

## The API as an interface

These paragraphs were part of *The core returns data; only the interfaces
print*, which the core keeps.

**The API is the second interface, and a UI is its client.** A TUI, GUI,
or web UI is presentation only, may be written in any language, and lives
outside the package, calling the API rather than the utilities
([ADR 0008][adr8]). Over stdio its one peer is the process that started
it, so the client is not authenticated: it already runs as the same user.
**The first client is the TUI** in `clients/tui/`, in Python on Textual
([ADR 0009][adr9]): it starts `mailctl-api`, imports nothing from
`mailctl`, offers only what `initialize`'s capabilities allow, and
renders the API's documents rather than re-deriving them.

**Across the API the plan stays in the API process.** A `.plan` method
keeps the plan record in the session's plan table under a fresh id and
returns the id beside the plan's document; the `.execute` method takes the
id and nothing the plan already holds, so what was shown is what runs. An
id is used once: executed, failed, or discarded (`plan.discard`), it is
gone, and using it again is refused, coded `plan_unknown`. Only the
newest `PLANS_KEPT`, 32, plans wait: making another drops the oldest,
whose id is refused the same way ([#346][i346]). That is the
session's *a write is never sent again* held across a lost response. An
execute checks its parameters before it takes the plan, so a request
refused as malformed leaves the plan to run. And an execute of a plan that
changes nothing is refused, coded `nothing_to_change`, as the CLI stops
after showing one; `filter.add.execute` is the exception and carries it
out, as `filter add` does. The refusal is the utilities'
(`events.require_changes`, [#331][i331]), so both interfaces give the one
code.

**An API method is named by its command path, dotted** — `filter.list`,
`mail.search`, and a write command as a pair, `filter.add.plan` and
`filter.add.execute` — so the API and the help name an operation alike;
`initialize`, `shutdown`, `plan.discard`, and `$/cancelRequest` are the
protocol's own. Where a client needs a read before a command's plan, the
read's name is that command's path and a word of its own: `mail.reply.start`.
The CLI needs no such command, because its dry run shows the same facts.
**The API offers every command but `help`** ([#258][i258],
[#279][i279]). `help` is the CLI's help for its own command line; a client
learns what it can call from `initialize`'s capabilities and the method
set. `tests/test_api.py` holds this in both directions: every other method
is a command of the CLI, or a read that `READ_BEFORE_A_PLAN` names with its
plan; and every command has a method unless `NOT_IN_THE_API` names it with
its reason, so a command added later fails until it has one or the other. A
command that changes something is a pair, without the CLI's `--dry-run`,
`--yes`, and `--json`, since the plan is the dry run and calling execute is
the confirmation. `filterset.backup` is one method, with `dry_run`: nothing
on the server changes and the CLI asks nothing, so there is no decision for a
plan to wait on. Each method opens the halves its CLI command opens.
`mail.search` takes `like` and `build_filter`, the CLI's `--like` and
`--build-filter`, and each filter in `filter.list` carries its neutral `steps`
beside its `actions` ([#259][i259]), so a client fills a filter in from a
message and words what a filter does without deriving either itself. `like`'s
UID is refused as `mail.view`'s is: below 1, coded `uid_below_one`, and one
the folder does not hold, `no_such_message` with the folder and the UIDs
([#341][i341]).

## Sending over the API

**`mail.reply.plan` builds a reply and `mail.reply.execute` sends it, once**
([#539 - API reply][i539]); **`mail.send.plan` and `mail.send.execute` do the
same for a new message** ([#541 - the send command][i541]). `initialize`'s
capabilities carry `send`, and a client offers either only where it is true.
`text` is the message's text, a string and never a path: nothing on the API's
host is opened for it. Both plans take the lists `to`, `cc`, and `bcc`, and
each item in them is read the way the CLI reads a value of `--to`
([command-surface.md](command-surface.md)). Both also take `headers`, a list
of strings, each read as a value of `--header` is and refused the same way,
`added_header_invalid`. `mail.send.plan` requires `to`. An empty `to` is
refused, `no_recipients`, unless `bcc` names someone. It also takes `subject`,
which is required and may be empty. A reply's plan is refused by
`mail.send.execute`, and a new message's by `mail.reply.execute`,
`plan_unknown`. `mail.view` carries `sent_to`, the addresses the message may
have been sent to, so that a client can offer `as_recipient` where it would
work; only a reply takes it.

- **`mail.reply.start` says how a reply would begin**, so that a client can
  fill in a form ([#540 - TUI reply][i540]). It keeps no plan, changes
  nothing, and never connects to the sending server. It is refused where
  `mail.view` would be, where the provider cannot send, and where `send_as` is
  invalid. It is never refused as `no_sender` or `no_recipients`, because the
  user can still give the address in the form.
- **In `mail.reply.plan`, `to` and `cc` each replace the people the original
  would fill in.** An empty `cc` means nobody. An empty `to` is refused,
  `no_recipients`, unless `bcc` names someone; the reply then goes to `bcc`
  and to anyone in Cc, so it may go only to people in `bcc`. `bcc` takes
  nobody's place: where `to` is not given and nobody would be in To or Cc, the
  plan is refused, `no_recipients`, whoever is in `bcc`. `cc` with `to_all` is
  refused, `-32602`. With `to` and `to_all`, Cc is everyone in the original's
  To and Cc, less the user's own addresses, the one the reply is from, and
  whoever is in the new To.
- **`quote` false makes `text` the whole reply.** A `text` that is only the
  quote `mail.reply.start` gave is then refused, `text_empty`.
- **A reply's plan holds what the user should be told before it is sent**:
  - `author`: who the original's From names, since `to` may be somebody else.
  - `unreadable_in`: for each entry of `unreadable`, whether it would have
    been in `to` or `cc`.
  - `left_out`: whom `to_all` left out only because a header of the original
    says it was sent to them. That header can be forged. An address the
    user's settings name, or the one the reply is from, is not listed.
  - `configured`, on `from` and each of `from_choices`: whether the user's
    settings name the address. A header that names it does not count.
- **`initialize`'s `account.sending` lists the addresses the settings name to
  send from.** Listing them contacts no server and asks for no password. An
  invalid `send_as` is reported in `account.sending`'s `error`, and
  `initialize` still succeeds.
- **An error from the execute says whether the message was sent**, in
  `data.sent`, beside `data.error`:
  - `false`: nothing was sent.
  - `null`: it may have been sent.
  - `true`: it was sent, and what followed is not reported.
  - absent: this request stopped before the send began. For `plan_unknown`,
    an earlier execute of the plan may still have sent it.
- **A method that sends sets `server._sending`**, and from it
  `Server._say_sent` adds `data.sent` and the matching words to the error,
  through `json_output.send_failure`. Set it to `MAYBE_SENT` just before
  `execute_send`, in `on_accepted` to `SENT_REST_UNKNOWN` for a reply or
  `SENT_COPY_UNKNOWN` for a new message, and to `SENT` once `execute_send`
  returns. `_send_planned` does this for both executes. A method that leaves
  `server._sending` unset answers a lost send as a plain error, which a client
  may take for *not sent* and send again.
- **A copy or a mark that fails after the send is in the result, never an
  error answer**: `copy.error` and, for a reply, `answered.error`. To have a
  result is to know that the message was sent.
- **The `message_sent` event goes out as soon as the server takes the
  message**, before the copy and the mark, so a client whose API process then
  dies knows that it went. A client that has gone does not stop the copy: a
  failure to write the event is ignored.
- **A prompted password that is refused is forgotten here too**
  (`config.password_refused`). An error answer is handled as any method's is.
  A login refused after the send raises nothing, so the execute looks for it
  in the result's two errors, whose `fields.met` is then `auth_failed`, and
  forgets the password itself.

[adr8]: ../../adr/0008-json-rpc-api-interface-for-out-of-process-clients.md
[adr9]: ../../adr/0009-python-textual-tui-as-a-separate-package.md
[i346]: https://github.com/harleypig/mailctl/issues/346
[i331]: https://github.com/harleypig/mailctl/issues/331
[i258]: https://github.com/harleypig/mailctl/issues/258
[i279]: https://github.com/harleypig/mailctl/issues/279
[i259]: https://github.com/harleypig/mailctl/issues/259
[i341]: https://github.com/harleypig/mailctl/issues/341
[i539]: https://github.com/harleypig/mailctl/issues/539
[i540]: https://github.com/harleypig/mailctl/issues/540
[i541]: https://github.com/harleypig/mailctl/issues/541
