# Output for scripts

`--json` prints a command's result as one JSON document on stdout, and nothing
else there: whatever the command says on the way — progress, a server's alert,
the message `--like` read — goes to stderr. It is offered where the output is
data — `mail search`, `mail view`, `mail senders`, `folder list`, `filter
list`, `filterset list`, `filterset backups`, `server baseline check`,
`server baseline show`, `version` — and
on every write command's plan, where it needs `--dry-run`, since a document
on stdout leaves no room for a prompt. `filterset backup`, `server baseline
save`, and `config migrate`, which write only local files, have none.
`server test` is a report for a person and has none; its contract is its
exit status. `server probe --json` prints its own versioned document (see
[*Check the servers*][check]), with the same stdout and error handling. `mail search
--uids-only` prints the matching UIDs, one per line, and nothing else.

| Command | Document |
|---------|----------|
| `filterset list` | `{"version", "filtersets": [{"name", "active"}]}` |
| `filterset backups` | `{"version", "backups": [{"path", "taken", "filterset", "filters"}]}` — newest first; `taken` is UTC, as `2026-12-17T09:40:00.250Z`; `filters` is `null` where the file will not parse |
| `folder list` | `{"version", "delimiter", "prefix", "folders": [{"name", "subscribed", "role", "parent_only"}]}`; `role` is what the folder is for, and `parent_only` whether it only holds other folders (both below); with `--counts`, each folder also has `"messages", "unseen", "size"` (`null` where the server gave none) |
| `mail search` | `{"version", "folder", "uidvalidity", "more", "sort", "messages": [{"uid", "received", "size", "flags", "has_attachments", "from", "subject", "folder", "preview"}]}`; `preview` is the message's opening line of text, `""` where it has none |
| `mail senders` | `{"version", "folder", "by", "messages", "unread", "groups", "senders": [{"key", "name", "total", "unread", "unread_percent"}]}` — busiest first; `messages`, `unread`, and `groups` count everything matched, rows `--top` and `--min` left out included; `key` is `null` for mail with no address or no List-Id |
| `mail view` | `{"version", "message": {"uid", "folder", "uidvalidity", "size", "flags", "headers": [{"name", "value"}], "body", "body_from_html", "attachments": [{"name", "content_type", "size"}], "sent_to": [{"address", "own", "header"}]}}`; `sent_to` is the addresses the message may have been sent to, the likeliest first: `own` is whether it is the mailbox's own, and `header` the header that names it, `null` where none does |
| `filter list` | `{"version", "filterset", "filters": [{"position", "name", "disabled", "stops", "combinator", "tests", "actions", "steps": [{"kind", "argument", "creates"}], "unmodelled", "document", "document_error", "source"}], "findings": [{"certainty", "broad", "narrow", "reason"}]}`; `document` is the filter as `filter add` takes it, `{"filter", "actions"}` (see [*API*][api]'s `filter.list`), or `null` with `document_error` saying why; `source` is the filter's own text in the filter set |
| a write, `--dry-run` | `{"version", "plan": {"command", "changes", ...}}` — `command` is the command's path, such as `"filter add"`; what else a plan holds depends on the command |
| `server baseline check` | `{"version", "host", "baseline", "baseline_taken", "taken", "account_recorded", "requires_known", "serious", "informational", "drift": [{"severity", "kind", "half", "name", "before", "after"}]}` |
| `server baseline show` | the saved file as stored (see [*Watch the servers for change*][watch]) |
| `version` | `{"version", "mailctl", "commit", "python", "libraries": [{"name", "version"}], "protocol", "json_version"}`; `version` is the document's, as in every other, and `mailctl` is mailctl's own; `commit` is the whole hash a source checkout is at, `null` for an installed release; `protocol` is the [API][api]'s |
| any, failing | `{"version", "error": {"message", "code", "fields"}}`, one line, the last on stderr; `code` names the refusal, and is absent only for an interrupted run or an unexpected failure; `fields` holds the values the refusal carries, such as the `setting` a `setting_invalid` names, and is absent where it carries none |

* `version` is `2`. A key may be added without changing it; one renamed,
  removed, or given a new meaning changes it.
* Values are whole: nothing is clipped, flags are IMAP's own (`\Seen`),
  and text outside printable ASCII is escaped as `\uXXXX`.
* `received` is ISO 8601 in local time, with no offset, because the
  server's date reaches mailctl without one.
* A folder's `role` is `trash`, `junk`, `drafts`, `sent`, `archive`, `all`, or
  `flagged`, as the server marks it. Where the server marks no folder with one
  of the roles `trash`, `junk`, or `drafts`, the folder named by that role's
  setting (`trash_folder`, `junk_folder`, or `drafts_folder`) has it.
  `sent_folder` does the same for `sent`, but only for a folder that has no
  other role. A folder with no role by then has a special folder's role where
  it sits at the top level or directly under the inbox and is named as the
  mail host documents that folder may be: on MXroute `INBOX.spam` is `junk`,
  `Sent Items` is `sent`, and `Archives` is `archive` (see [*MXroute
  specifics*][mxroute]). So more than one folder can have the same role. Every
  other folder's `role` is `null`, the inbox's included: know it by its name,
  `INBOX`.
* A folder's `parent_only` is `true` where the server lists it only as the
  parent of other folders, so it cannot hold mail, and `false` for every
  other folder. With `--counts` its counts are `null`, but `null` counts
  alone do not mean this. `folder create` makes it a folder that can hold
  mail.
* A plan's `changes` is `false` where the command would do nothing; its
  `diff`, on a filter set change, is then `null`. A `folder rename` plan
  always changes something; its `diff` is `null` when no filter files into
  the folder, and the filter set is then left alone.
* A `folder create`, `folder rename`, `filter add`, or `filter apply` plan's
  `alias` is `{"name", "role", "reference", "notice"}` where the new folder
  sits at the top level or directly under the inbox and its name is one the
  mail host documents as standing for a special folder. It is `null`
  otherwise, and for a folder that already exists. In a `filter add` or
  `filter apply` plan the new folder is the one `--create-folder` makes; with
  none to make, `alias` is `null`. Under `--no-mail` mailctl cannot see
  whether the folder exists, so it takes it as new. `name` is that name,
  without the inbox's, `role` the role it stands for, `reference` the host's
  page saying so, and `notice` the `folder_alias_notice` setting. The command
  does its work either way.
* A plan that uploads a filter set names it as `filterset`, beside `active`
  and `activate`, and a plan for one filter names it as `filter`. A
  `filterset activate` or `filterset deactivate` plan uploads nothing: it
  holds `active`, the filter set that runs now, and `filterset`, the one
  that runs once the change is made, each `null` where none does, so a
  deactivate's `filterset` is `null` and no filter runs on new mail. A
  `filterset restore` plan counts `filters_before` and `filters_after`; a
  `folder rename` plan lists the filters it repoints as `filters`
  (`{"filter", "old", "new"}`). A plan's folder `status` is `none`,
  `exists`, `missing`, `create` (mailctl creates it), `created-on-delivery`
  (the filter creates it as mail arrives), `create-and-on-delivery` (both), or
  `uncreatable`. Its `parent_only` is `true` where the folder is listed only
  as the parent of others, so it cannot hold mail; its `status` is then the
  one a folder that does not exist would have. `diff.label` names the
  language the diff's text is in (`sieve` on MXroute).
* A `mail reply` plan holds these:
  * `folder`, `uid`, and `uidvalidity` are the message it answers, and
    `author` the addresses in its From. `subject`, `in_reply_to`, and
    `references` are the reply's, and `body` is the whole text, with the
    quoted original unless `--no-quote` was given.
  * `from`, and each of `from_choices`, is `{"address", "own", "configured",
    "header", "documented", "reference"}`: `own` is whether it is the
    mailbox's own; `configured` is whether it is that or in the `send_as`
    setting, rather than known only from the message; `header` is the header
    of the original that says the original was sent to this address, or
    `null`; `documented` what the mail host's documentation says of sending as
    it, `allowed`, `needs_host_setting`, `not_allowed`, or `undocumented`; and
    `reference` the page saying so.
  * `to` and `cc` are whom it goes to. `bcc` is who else gets the reply,
    without being named in the message sent. `unreadable` is the recipients
    left out because their address cannot be read, with `unreadable_in`, a
    list in the same order saying whether each would have been in `to` or
    `cc`. `left_out` is whom `--all` left out of `cc` only because a delivery
    header, such as `Envelope-to`, says that the original was sent to them; an
    address in `send_as`, or the one the reply is from, is not listed.
    `reply_to_unreadable` is `true` where the original asks for replies at an
    address mailctl cannot read, so that the reply goes to its From instead,
    and `only_to_self` where every recipient is one of your own addresses.
    `author`, `to`, `cc`, `bcc`, and `left_out` are lists of
    `{"name", "address"}`.
  * `headers` is the headers added with `--header`, in order, each
    `{"name", "value"}`.
  * `copy` is `{"folder", "reason"}` and `answered` `{"reason"}`: a `reason`
    of `null` means the copy will be kept, or the original marked; any other
    value says why not.
  * `changes` is always `true`, since a reply always has something to send.
    The dry run itself sends nothing.
* A `mail send` plan holds `from`, `from_choices`, `to`, `cc`, `bcc`,
  `subject`, `headers`, `body`, and `copy`, each as in a `mail reply` plan.
  `header` in `from` and `from_choices` is always `null`. `to` is empty only
  where `bcc` is not, `subject` is `""` where there is none, and `changes` is
  always `true`.
* `mail draft show` prints `draft`: `folder`, `uid`, and `uidvalidity`;
  `marked_as_draft`, whether the server has the message marked as a draft;
  `from`, `{"name", "address"}`, or `null` where the draft names nobody, or
  more than one; `to`, `cc`, `bcc`, `subject`, `headers`, and `body`, as in a
  `mail reply` plan; and these:
  * `in_reply_to` and `references` are the Message-IDs of what it answers,
    `null` and `[]` where it answers nothing. `answers` is where that message
    is, `{"folder", "uid", "uidvalidity"}`, or `null` where mailctl does not
    know.
  * `lost` is what the draft holds that the fields above do not:
    `attachments`, each `{"name", "content_type", "size"}`, with any plain
    text beside the one in `body`; `unreadable`, each
    address that cannot be read, `{"field", "text"}`; `formatting`, whether it
    has more than plain text; `characters`, whether some cannot be read;
    `too_deep`, whether its parts are too deep inside one another to be read,
    which only a `mail draft discard` plan can have; and `headers`, the names
    of headers another program wrote. `any` is whether there is something in
    it other than `headers`: such a draft is not removed by a save or a send.
    `sendable` is whether it can be sent all the same.
* A `mail draft save` plan holds the draft's fields as `mail draft show` does,
  and `folder`, where it will go. `replaces` is `{"uid", "uidvalidity",
  "reason"}`, the earlier copy, or `null` for a new draft; its `reason` is
  `null` where that copy will be removed, and otherwise `holds_more` (it holds
  something this draft does not, listed in `lost`), `not_marked_as_draft` (it
  may be a message you received), or `remove_unsupported` (the server cannot
  remove one message alone).
* A `mail draft send` plan holds `folder`, `uid`, `uidvalidity`, and
  `marked_as_draft`; the message's fields, with `from` as in a `mail reply`
  plan, where `configured` false means that the address comes from the draft
  and not from your settings; `copy` and `answered`, as there, with
  `original_unknown` for a message mailctl cannot find; `draft`, whose
  `reason` is as in `replaces`, or `no_copy_planned` (there is no sent folder
  to keep a copy in, and a draft is removed only once its copy is known to be
  there); and `lost`. Where `copy` has a `reason`, mailctl cannot tell whether
  the draft was sent before. A `mail draft discard` plan holds `draft`, as
  `mail draft show` prints it.
* A `mail move` plan holds `folder`, `uidvalidity`, `destination`, and
  `message`, the one message, as in `search`; with several UIDs, `count`
  and `messages` take the place of `message`. A `mail delete` plan holds
  `folder`, `uidvalidity`, `count`, and `messages`, each as in `search`;
  `discard`, whether they are deleted for good; `destination`, the trash
  folder they are moved to, `""` where `discard` is `true`; and
  `in_trash`, whether `folder` is the trash folder, where a plain delete
  is for good. Both plans always change something.
* A `filter extend` plan is a `filter add` plan for the filter as it would be,
  with `folder` and `alias` always `null`: the folder it files into is neither
  checked nor created. It also holds `added`, the matches the filter gains,
  and `present`, the filter's own matches that already do what was asked. Each
  is a list of `{"header", "value"}`, with `header` `null` for a body match.
  `match_changed` is `true` where the filter's one match was saved as needing
  every match and any one is now enough. `effect` is `widens`, `narrows`, or
  `none`. `extended` is the whole filter, in the form `filter list --json`
  gives as `document`. `changes` is `false` where `added` is empty.
* A `filter optimize` plan lists `removals` (`{"filter", "covered_by"}`),
  `reorders` (`{"filter", "before"}`), `merges` (`{"into", "absorbed",
  "header", "match_type", "keys"}`), and `uncertain` (`{"kind", "filters",
  "reason"}`), what was left alone for want of certainty; `considered`
  names the kinds of change looked for.
* An `apply` plan's `mail` is `null` where the actions leave delivered mail
  as it is. Otherwise it holds `source`, `uidvalidity`, `destination`,
  `flags`, `discard`, `moves`, `copies`, `count`, `held`, `unidentified`,
  and `messages` (each as in `search`). `copies` is `true` for `--keep` with a
  folder; `held` is the UIDs the folder already has by Message-ID, which
  are not copied again, and `unidentified` the UIDs with no Message-ID,
  which are copied regardless.
* An `apply` plan over several folders (`--folder` given more than once,
  or `--all-folders`) holds `sources` in place of `mail`: one plan per
  folder, in `mail`'s shape, in the order they are done. `count` is their
  total, which `over_limit` and `--max-messages` hold over, and
  `left_out` lists the folders not read (`{"folder", "reason"}`), `reason`
  being `destination`, `trash`, `junk`, or `drafts`. A run naming one
  folder prints the document above, unchanged.
* A `search` listing's `sort` is `null` for newest first, else
  `{"key", "reverse"}` as `--sort` and `--reverse` gave them, and
  `messages` are in that order. `more` is `true` when there may be
  matches past `--limit`.
* `uidvalidity` is what the UIDs are valid under in that folder, `null`
  where the server reports none; `search`, `view`, and the `mark`,
  `move`, `delete`, and `apply` plans carry it. Pass it back as `--uidvalidity` to have a UID
  checked before it is used.
* `search --build-filter --json` prints a filter document instead (see
  [*Filter documents*][filterdoc]).
* A `filter list` filter's `actions` are the host's own names for what it
  does (`fileinto`, `setflag` on MXroute); its `steps` say the same in
  words that are the same for every provider, one step per action, in
  order. `kind` is `file`, `discard`, `flag`, `unflag`, `keep`, `stop`, or
  `other`, an action with no such word, whose `argument` is then its name
  as the filter set writes it. Otherwise `argument` is the folder a
  `file` step files into, or the flag a `flag` or `unflag` step adds or
  removes, several flags separated by spaces, and `null` for a step that
  acts with neither. `creates` is whether a `file` step also creates its
  folder.

**An error's `code`** is a short name for the condition, so a script can
tell one refusal from another without reading the message. Every refusal
carries one, the command line's own included; an interrupted run and an
unexpected failure do not. [docs/ERROR-CODES.md][codes] lists every code,
what it means, and the `fields` that come with it.

**A saved filter can be applied by its name.** `filter apply --name
FILTER` reads the filter from the active filter set as it stands when it
runs, so a scheduled run applies the filter you have today, not a copy of
its criteria taken when the schedule was written. This crontab line
applies it to the mail already in every folder at 06:00 each day, with
the password read from a file:

```crontab
0 6 * * * mailctl --env-file ~/.config/mailctl/cron.env filter apply --name newsletters --all-folders --yes
```

A filter the existing-mail pass cannot act as is refused, coded
`filter_not_modelled`, with `fields.why` saying why: one that is switched
off, or that uses a test or an action besides header and body tests,
moving, copying, flagging, deleting and keeping.

**With no terminal, mailctl never asks for the password.** Under cron, a
systemd timer, or a plain `docker run`, a run with no password setting is
refused as `no_password`, and no prompt or warning shares stderr with
the error line.

**Exit status**, on every command:

| Status | Means |
|--------|-------|
| 0 | done, including "nothing to change"; for `mail send`, `mail reply`, and `mail draft send`, the message was sent, or it was a dry run, or you answered no; if the copy or the mark failed after sending, or the draft is, or may be, still there, stderr says so |
| 1 | a failure or a refusal, with the reason on stderr (one JSON line under `--json`) |
| 2 | the command line was rejected before anything ran — an unknown command or option, a value that cannot be read, `--no-subscribe` without `--create-folder`, a `--header` that cannot be added to a message; the usage and the reason are text, and under `--json` one coded JSON line follows them |
| 3, 4 | `server baseline check` only: informational, or serious, drift |
| 5 | `mail send`, `mail reply`, and `mail draft send` only: the message may have been sent, and the command could not finish; stderr says what is known |
| 130 | interrupted |

**Before you repeat a `mail send`, `mail reply`, or `mail draft send` that
exited non-zero, read its stderr.** Status 1 or 2 means that nothing was sent;
so does 120, which Python gives where the output cannot be written. Status 5
means that it may have been sent: the connection was lost before the server
answered, or mailctl itself failed while sending or after the server took the
message. A copy not kept, an original not marked, or a draft that is, or may
be, still there, whether or not the plan said that it would be, is status 0
with a warning. Status 130 can mean either, and stderr says `Nothing was
sent.`, that the message may have been sent, or that it was sent.

Any other status, such as one from `timeout` or a signal, says nothing about
the message: treat it as status 5. **A script may repeat the command by itself
only after 1, 2, or 120.** Under `--json`, these commands only ever make a dry
run.

`mail draft save` exits 0 once the draft is saved. If the earlier copy is,
or may be, still there, or something else had already removed it, a warning on
stderr says so.

A folder that exists only as the parent of others cannot hold mail, so `mail
move` and `filter apply` into it, and `folder subscribe` on it, exit 1 with
the code `folder_parent_only`. Their dry runs do too, and so does a `filter
apply` that matches no mail. `filter apply --create-folder` makes the folder
able to hold mail when there is mail to put in it. `folder create` on such a
folder makes a change, so it needs `--yes` where there is no terminal.

An option is matched by its whole name, never by a prefix: `--jso` is
refused rather than taken as `--json`. A rejected command line never
quotes a word mailctl could not use (see [*The password*][password]).

**From v1.0.0 these are a promise.** The documents, the error codes, and
the exit statuses above, with the API below, are kept for every 1.x
release; what is kept, and what may still change, is in
[RELEASING.md › *What v1 promises*][promise].

[codes]: ERROR-CODES.md
[promise]: ../RELEASING.md#what-v1-promises
[check]: USAGE.md#check-the-servers
[filterdoc]: USAGE.md#filter-documents
[password]: CONFIGURATION.md#the-password
[watch]: USAGE.md#watch-the-servers-for-change
[api]: API.md
[mxroute]: MXROUTE.md#documented
