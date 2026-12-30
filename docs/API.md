# API

`mailctl-api` offers mailctl's operations to a program written in any
language. The program starts it as a child process and talks JSON-RPC 2.0
to it over its standard input and output. It is meant for a client such as
a TUI: the client shows things and asks the user, and mailctl does the work
through the same code, and the same safety checks, as the command line. Why
it is built this way is [ADR 0008][adr8].

## Starting it

```bash
mailctl-api --host mail.example.com --user you@example.com
python -m mailctl.api --env-file      # the same program
```

It takes the settings `mailctl` takes, resolved the same way (see
[*Configure*][configure]): `--provider`, `--env-file`, `--host`, `--user`,
`--password-file` or `--password-cmd`, `--imap-host`, `--imap-port`,
`--sieve-port`, `--sieve-tls`, `--smtp-host`, `--smtp-port`,
`--backup-dir`, and `--disable-extension`.
`--password` is left out, since an argument can be read from the process
list. Two settings are its own:

* `--folder` is the folder the mail methods read when a request names
  none. It defaults to `source_folder` from the config, else `INBOX`.
* `--debug` writes a failed request's traceback to stderr. It names the
  request by its id and method, never by its parameters.

`mailctl-api --help` lists them all. The Docker image starts it with `api`
as its first word (see [*In Docker*][docker]).

A bad argument does not end the process, since the client would see only
the end of its output. mailctl says it on stderr, quoting no value given,
and answers `initialize` with the refusal, such as `invalid_arguments`, or
`setting_invalid` with `fields.setting` naming the setting. A bad setting
from the environment or a file is `setting_invalid` too. `fields.option`
tells the two apart: it names the option, such as `--imap-port`, where the
argument could not be read, and is absent otherwise. Every other method is
then refused with `not_initialized`. As on the command line, an option is
matched by its whole name, never by a prefix.

## The stream

* Each message is one JSON object on one line, ended by a newline, in both
  directions. mailctl's lines are ASCII; a client's must be UTF-8.
* stdout carries the protocol and nothing else. stderr is diagnostics, for
  the client to show or log.
* Requests are answered one at a time, in the order they came. A batch (a
  JSON array) is refused. A request can be cancelled while it runs or
  waits its turn (see *Cancelling a request*).
* Send `initialize` first. It reads the settings and connects nothing: each
  server is connected the first time a method needs it, so a bad setting is
  reported before any login. `version` needs no `initialize`.
* The process exits 0 once it has answered `shutdown`, or when its input
  ends.

## Methods

Every command of the command line is a method, named by its path with
dots: `filter list` is `filter.list`. A command that changes something is
a pair, `.plan` and `.execute` (see *Plan, decide, execute* below). The one
command left out is `help`, which describes the command line's own
options; a client learns what it can call from `initialize`'s
`capabilities` and from this list. `initialize`, `shutdown`,
`plan.discard`, and `$/cancelRequest` are the protocol's own.

Parameters are passed by name, and one the method does not know is
refused. A `?` marks one that may be left out or sent as `null`. A method
the provider does not offer, by its `capabilities`, is refused before
anything connects, as the command line refuses the option it hides.

| Method | Parameters | Result |
|--------|------------|--------|
| `initialize` | `log?` | `{"protocol", "json_version", "mailctl", "provider", "capabilities", "old_name", "account"}` |
| `shutdown` | | `null` |
| `plan.discard` | `plan_id` | `null` |
| `$/cancelRequest` | `id` | none: a notification (see *Cancelling a request*) |
| `filter.list` | `filterset?` | the `filter list --json` document |
| `filterset.list` | | the `filterset list --json` document |
| `filterset.show` | `name?` | `{"version", "filterset": {"name", "source", "filters"}}` |
| `filterset.backup` | `output?`, `dry_run?` | `{"version", "result": {"command", "filterset", "path", "filters", "written"}}` |
| `filterset.backups` | | the `filterset backups --json` document |
| `folder.list` | `counts?` | the `folder list --json` document, each folder's `role` and `parent_only` included, with `counts` as `--counts` gives it |
| `mail.search` | `folder?`, `filter?`, `raw?`, `limit?`, `sort?`, `like?`, `build_filter?`, `previews?` | the `mail search --json` document, each message with its `preview`, or with `build_filter` a filter document |
| `mail.view` | `uid`, `folder?`, `uidvalidity?`, `raw?`, `max_bytes?` | the `mail view --json` document, `sent_to` included, or with `raw` `{"version", "source"}` (both below) |
| `mail.draft.show` | `uid`, `uidvalidity?` | the `mail draft show --json` document (see *Drafts*) |
| `mail.reply.start` | `uid`, `folder?`, `uidvalidity?` | `{"version", "reply"}`: how a reply would begin (see *Starting a reply*) |
| `mail.senders` | `folder?`, `filter?`, `by?`, `top?`, `minimum?`, `max_messages?` | the `mail senders --json` document |
| `server.test` | | `{"version", "test": {…}}` (below) |
| `config.test` | `partial?` | `{"version", "test": {…}}`, `server.test`'s cut short (below) |
| `version` | | the `version --json` document (below) |
| `server.probe` | `report?` | the `server probe --json` document, or with `report` `{"version", "report"}` |
| `server.baseline.show` | | the saved baseline, as `server baseline show --json` prints it |
| `server.baseline.check` | | the `server baseline check --json` document |

The pairs. Every `.plan` returns `{"plan_id", "document"}`, and every
`.execute` takes `plan_id` and nothing else.

| Command | `.plan` takes | `.execute` returns, inside `{"version", "result": …}` |
|---------|---------------|--------------------------------------------------------|
| `filter.add` | `filter`, `actions`, `name?`, `filterset?`, `replace?`, `placement?`, `activate?`, `create_folder?`, `subscribe?` | a filter set change |
| `filter.apply` | `filter` and `actions`, or `name`; `folder?`, `folders?`, `all_folders?`, `max_messages?`, `create_folder?`, `subscribe?` | `{"command", "source", "destination", "flagged", "moved", "deleted", "copied"}`; over several folders `source` gives way to `sources` |
| `filter.remove` | `name`, `filterset?`, `activate?` | a filter set change |
| `filter.move` | `name`, `placement`, `filterset?`, `activate?` | a filter set change |
| `filter.extend` | `name`, `like?`, `folder?`, `terms?`, `body?`, `filterset?`, `activate?` | a filter set change |
| `filter.rename` | `name`, `new_name`, `filterset?`, `activate?` | a filter set change; `filter` is the new name |
| `filter.enable`, `filter.disable` | `name`, `filterset?`, `activate?` | a filter set change |
| `filter.optimize` | `filterset?`, `activate?`, `skip?` | a filter set change; `filter` is `null` |
| `filterset.restore` | `file`, `filterset?`, `activate?`, `allow_empty?` | a filter set change; `filter` is `null` |
| `filterset.activate` | `name` | `{"command", "filterset", "backup"}`: the filter set that runs now, and the copy of the one it stood down, `null` where none ran |
| `filterset.deactivate` | | the same, `filterset` `null`: none runs, so no filter runs on new mail |
| `folder.create` | `folder`, `subscribe?` | `{"command", "folder", "subscribed", "subscribe_error", "by_subscription"}` |
| `folder.rename` | `old`, `new` | `{"command", "old", "new", "filterset", "backup", "subscribed", "unsubscribed", "subscription_errors", "subscriptions_not_attempted", "ok", "checks"}` |
| `folder.subscribe`, `folder.unsubscribe` | `folder` | `{"command", "folder", "subscribed"}` |
| `mail.reply` | `uid`, `text`, `folder?`, `uidvalidity?`, `from?`, `as_recipient?`, `to_all?`, `to?`, `cc?`, `bcc?`, `headers?`, `quote?` | `{"command", "folder", "uid", "from", "recipients", "sent", "copy", "answered"}` (see *Sending a reply*) |
| `mail.send` | `to`, `subject`, `text`, `cc?`, `bcc?`, `headers?`, `from?` | `{"command", "from", "recipients", "sent", "copy"}` (see *Sending a new message*) |
| `mail.draft.save` | `text?`, `to?`, `cc?`, `bcc?`, `subject?`, `headers?`, `from?`, `replaces?` or `answers?`, `folder?`, `uidvalidity?` | `{"command", "folder", "uid", "uidvalidity", "replaced"}` (see *Drafts*) |
| `mail.draft.send` | `uid`, `uidvalidity?` | `{"command", "folder", "uid", "from", "recipients", "sent", "copy", "answered", "draft"}` (see *Drafts*) |
| `mail.draft.discard` | `uid`, `uidvalidity?` | `{"command", "folder", "uid", "removed"}` |
| `mail.mark` | `uids`, `folder?`, `uidvalidity?`, `read?`, `flagged?`, `keywords?`, `no_keywords?` | `{"command", "folder", "added", "removed"}` |
| `mail.move` | `uid` or `uids`, `destination`, `folder?`, `uidvalidity?`, `max_messages?` | `{"command", "folder", "destination", "uid", "moved"}`; for `uids`, `uid` gives way to `uids` |
| `mail.delete` | `uids`, `folder?`, `uidvalidity?`, `discard?`, `max_messages?` | `{"command", "folder", "destination", "uids", "moved", "deleted"}` |
| `server.baseline.save` | | `{"command", "host", "path", "taken"}` |
| `config.migrate` | | `{"command", "old", "new", "restart"}` |

A filter set change is `{"command", "filter", "filterset", "activated",
"backup"}`: the filter by the name it has once the change is made, the
filter set, whether it is now the active one, and the copy taken before
the upload.

A plan's `document` is the plan `--dry-run --json` prints for the same command
(see [*Output for scripts*][scripting]), with the same options given. `server
baseline save` and `config migrate` print no plan document on the command
line, so theirs are the API's own:

* `server baseline save`: `host`, `path`, `taken`, `previous_taken`,
  `requires_known`, `drift` (as in `server baseline check`), and `diff`,
  the file's diff, `null` where none was saved before. `changes` is
  always `true`, since a save at least moves the date.
* `config migrate`: `old`, `new`, `entries` (`{"path", "mode",
  "directory"}`), and `references` (`{"key", "old", "new"}`, each
  `config.toml` path pointed at the new directory). With no old
  directory, `changes` is `false` and `old` and `new` are `null`.

A `folder.create`, `folder.rename`, `filter.add`, or `filter.apply` plan's
`alias` says that the new folder, at the top level or directly under the
inbox, has a name the mail host documents as standing for a special folder
(see [*Output for scripts*][scripting]). The two filter plans have one only
where `create_folder` is `true` and the folder is not there yet. It is for the
client to show before it sends the `.execute`, which nothing refuses. Where
its `notice` is `false`, the user has set `folder_alias_notice` to `false`, so
show nothing.

### The reads

* **`initialize`.** `protocol` versions the methods and the envelope;
  `json_version` versions the documents inside, as in [*Output for
  scripts*][scripting]. `capabilities` is what the provider declares, so a
  client offers only what it lists, as the command line does. Its
  `usual_stop` says, by what a filter does with the message (`move`,
  `copy`, `leave` when it only marks or flags it, `delete`), whether a
  filter usually stops later filters on this server, and is `{}` where the
  provider cannot stop one. `filter.add.plan` sends `stop` as given, and
  its result's `stops` and `usual_stop` say what will be written and
  whether that is the usual. `log: true` asks for `log` notifications.
* **`initialize`'s `account`** is `{"user", "host", "sending"}`: the login and
  the server mailctl was started with, as the settings give them, and the
  addresses to send from. It holds no password or other credential.
  * `sending` is `{"addresses", "error"}`. `addresses` lists the mailbox's
    own address, then those in the `send_as` setting, each once, as
    `{"address", "own", "documented", "reference"}`, whose meanings are those
    of a plan's `from` (see [*Output for scripts*][scripting]). It is empty
    where the settings name none.
  * Where `send_as` holds something that is not an address, `initialize`
    still succeeds: `addresses` is empty and `error` is the refusal,
    `{"message", "code", "fields"}`. `error` is `null` otherwise.
* **`initialize`'s `old_name`** is what the rename from `mxfilter` left
  behind, which the command line warns about on stderr (see [*Coming from
  mxfilter*][mxfilter]): `{"settings", "config_dir"}`. `settings` lists each
  old `MXROUTE_*` name set without its `MAILCTL_*` name, as `{"old", "new",
  "where", "path"}`. `where` is `env file` or `environment`, and `path` is the
  env file as given (it may be relative), or `null`. mailctl reads no old
  name, so its setting comes from somewhere else or is unset. `config_dir` is
  `null`, or `{"old", "new", "operation"}` while the old config directory
  exists and the new one does not; `operation` is `config migrate`, the
  command that moves it, which is `config.migrate.plan` here. Names and places
  only: no old value is read, so none is sent. With nothing left behind,
  `settings` is `[]` and `config_dir` is `null`. It describes the settings the
  session started with, so it holds until `shutdown`.
* **`mail.search`.** `filter` is a filter document (see [*Filter
  documents*][filterdoc]), and `raw` a query in the host's own search
  language. `limit` is the most messages to list: 20 unless given, and every
  match where it is null. `sort` is `{"key", "reverse"?}`, with the keys `mail
  search --sort` takes.
* **Each message `mail.search` lists carries `preview`**, its opening
  line of text: the first line that is not blank, of its plain text, or
  of its HTML as text where it has only HTML, at most 200 characters.
  It is read from the start of the message only, and is `""` where
  there is none. Nothing is marked read.
* **`previews: false`** lists without reading any listed message's text,
  which is one request fewer to the mail server. The document keeps its
  shape: every `preview` is there and is `""`, so an empty one no longer
  tells you that the message has no text. `previews` is `true` unless given,
  and anything but `true` or `false` is refused with `-32602`.
* **`mail.search`'s `more`** is `true` when `limit` cut the listing short. It
  is not a count, and with a `filter` or `like` it does not mean that
  another message matches: the server's search can return messages that
  those criteria then rule out, and the ones past the limit have not been
  checked. The exception is a `sort` the server cannot do itself: every
  message the search returned is checked first, so there `true` does mean
  that more match.
  `false` is certain: every match is listed. To count the matches, send the
  same search with `limit: null` and `previews: false`; `more` is then
  `false`, and the number of `messages` is the count.
* **`mail.search`'s `like`** is `{"uid", "uidvalidity"?, "derive"?}`, and
  does what `mail search --like UID --uidvalidity N --derive HEADERS`
  does: it adds criteria taken from that message in `folder` and merges
  them with `filter` (a header `filter` gives replaces the one taken, and
  `filter`'s `match` and `compare` apply). `derive` names the headers to
  take them from, comma separated, as `--derive` takes them; unless
  given it is `auto`, the message's List-Id, else its From. The value
  taken depends on `compare`, so that it matches that message: the address
  or list id for `contains`, the same between `*` wildcards for `matches`,
  and the whole header for `is`. In a filter document made this
  way (`build_filter`, below), changing `compare` does not change the
  value; send the search again with the new `compare` instead. A `filter`
  whose criteria hold only `match` or `compare` is refused with
  `filter_invalid`, since a filter must test something. Add a test, such as
  `"unread": true`, and take it out of the document you get back. The
  listing is of the message's folder, as the server spells it. With
  `uidvalidity` given and the folder renumbered since, it is refused
  with `uidvalidity_changed` before the UID is used.
* **`build_filter: true`** returns the filter document the criteria make,
  `{"version": 1, "criteria": {…}}`, in place of the listing: the
  document `filter.add.plan` and `filter.apply.plan` take as `filter`, so
  `like` and `build_filter` together fill a filter in from a message.
  Nothing is listed or saved. With no criteria, or a message with none
  of the headers `derive` names, it is refused with `no_criteria`.
* `mail.search` refuses with `-32602`: a `like` with no `uid` or with a
  key it does not know; `raw` with `like` or `build_filter`; and `sort`
  with `build_filter`. These are the combinations `mail search` refuses.
  A `uid` below 1 is refused with `uid_below_one`, and one the folder does
  not hold with `no_such_message`, as `mail.view` refuses both.
* **`mail.view`'s `sent_to`** is the addresses the message may have been
  sent to, the likeliest first, each `{"address", "own", "header"}`. `own` is
  whether it is the mailbox's own address, and `header` the header that names
  it, or `null` where none does and mailctl falls back to the mailbox's own.
  Offer to reply as the recipient where the first has a `header` and its
  `own` is `false`: that is the address `mail.reply.plan` takes with
  `as_recipient`. The list holds more than one only where two headers
  disagree. It is empty where no header says which address it was and the
  `user` setting is not a whole address.
* **`mail.view` with `raw: true`** returns the message's source as text,
  `{"version", "source": {"uid", "folder", "uidvalidity", "size",
  "truncated", "omitted", "text"}}`, as `mail view --raw` shows it on a
  terminal: byte for byte, with a byte that is not UTF-8 shown as its
  escape, such as `\xe9`. `text` is the first `max_bytes` of the source,
  1048576 (1 MiB) unless given; `size` is the whole source in bytes, and
  where it is longer, `truncated` is `true` and `omitted` is how many
  bytes were left out. `max_bytes` without `raw`, or below 1, is refused
  with `-32602`. Nothing is marked read.
* **`mail.senders`.** `by` is `address` (unless given), `domain`, or
  `list-id`. `top` is the rows kept, 20 unless given and every row where
  it is null; `minimum` leaves out a row counting fewer messages, 1
  unless given; `max_messages` is the ceiling, 5000 unless given, above
  which it is refused whole with `senders_ceiling`. A `top`, `minimum`,
  or `max_messages` below 1 is refused with `at_least_one`.
* **Each filter `filter.list` returns carries `source`**, that filter's own
  text in the filter set.
* **Each filter `filter.list` returns carries `document`**: the filter
  as `filter.add.plan` takes it, `{"filter", "actions"}`, a filter
  document and `actions` in that method's shape, with `stop` always
  given. Sent back with the filter's `name` and `replace: true`, it
  writes the same filter: mailctl writes each document back before
  giving it, and gives none it cannot. A filter it cannot write, one
  with a test or an action it does not write, one switched off, or one
  with no name of its own, has `document: null` and `document_error`,
  `{"code": "filter_not_modelled", "message"}`, saying why; never part of
  one. `document_error` is `null` otherwise. Two notes: the first write
  re-lays the whole filter set as mailctl writes it, as every change
  does; and a filter filing with `:create` gets a document without it,
  since `filter.add.plan` writes `:create` only for a folder it creates.
* **`filterset.backups`** lists the backups in the backup directory on
  the API's host, newest first, and connects nothing. Each `path` is one
  `filterset.restore.plan` takes as `file` as it is; with none, `backups`
  is `[]`. `filters` is `null` where a backup will not parse.
* **`filterset.show`** returns the filter set's text exactly as the server
  holds it, and its filters' names in order. `filters` is `null` where the
  text does not parse; the command line prints the text and then fails.
* **`server.test`** has a document of its own; the command line lays the
  same probes out for a person and offers none. `test` holds `provider`;
  `sources`, the files and places consulted; `settings`, as `{"name",
  "value", "source"}`; `password`, `{"state", "source"}`, where `state` is
  a fixed word and never the password; `connection`; `rules`, the
  extensions as `{"name", "advertised", "required", "enabled",
  "disabled_by"}` beside the `active` and `others` filter sets; `mail`,
  the `delimiter`, the number of `folders`, the `unsubscribed` ones, and
  the server's `facts`; `unrecognised`, as `filter` or `mail`; `baseline`;
  and `notes`. A `source` is `{"kind", "name", "path"}`, never a value.
  `baseline` is `null` where none is saved, `{"checked": true, "taken",
  "serious", "informational"}` where one is, and `{"checked": false,
  "error"}` where one is and cannot be compared.
* **`config.test`** is `config test`'s check, from the same probes as
  `server.test`. Its `test` holds `server.test`'s `provider`, `sources`,
  `settings`, `password`, `connection`, and `mail`, and `rules` is
  `{"connected": true}`. Where either server cannot be reached or refuses
  the login, the answer is an error, coded as `server.test`'s is, never a
  document with `connected: false`, unless `partial` is `true`.
* **`config.test` with `partial: true`** answers with the document whatever
  the servers do. It tries both of them, even where the first one fails,
  except that it tries neither where the password is missing, and not a
  server that is missing a setting it needs. Both need `user`. The filter
  server needs `host`, and so does the mail server unless `imap_host` is
  set. So a client can show the settings in use beside the server that
  failed. An older mailctl does not know the parameter and refuses it with
  `-32602`.
  * `provider`, `sources`, `settings`, and `connection` are as without it.
  * `password` gains `error`: why no password could be read, such as
    `password_declined`, or `null`. Where it is set, neither server was
    tried. The password is asked for at most once, before either server is
    connected.
  * `mail` and `rules` (the filter server) each hold `address`, `connected`,
    `tried`, and `error`, whether the server failed or not. `address` is
    `{"host", "port"}` as the settings give it, `host` being `null` where
    none does.
  * `connected` is `true` only where that server answered this request. The
    answer may have come over a connection already open, so it does not
    prove that a new connection or login would succeed now.
  * `tried` is `false` where nothing was sent to that server. Where a
    setting is missing, the server's own `error` says which; where the
    password could not be read, `error` is `null` here and `password.error`
    says why. For a server that was tried, `error` is the `{"message",
    "code", "fields"}` the request would have been refused with, or `null`
    where it connected.
  * The filter server is tried first. A server that has just refused a login
    may hold back its answer to the next one, so a second check made straight
    after a wrong password can take many seconds longer than the first.
  * A wrong password costs two refused logins per check, one on each server.
    Run the check only when a person asks for it, never on a timer or as an
    automatic retry.
  * `mail` holds `delimiter`, `folders`, `unsubscribed`, and `facts` too,
    but only where `connected` is `true`.
* **`version`** is which mailctl is serving the client, for an About box or
  a problem report: `mailctl` is its version, `commit` the whole hash where
  it runs from a source checkout and `null` for an installed release,
  `python` and `libraries` what it runs on, and `protocol` and
  `json_version` as `initialize` gives them. It reads no settings and
  connects nothing, so it is answered before `initialize`, and after
  `initialize` was refused.
* **`server.probe` with `report: true`** returns the redacted issue body
  `server probe --report` prints, as `{"title", "unrecognised", "body"}`,
  or `null` where mailctl recognises every server. Nothing is sent.
* **`server.baseline.show`** connects nothing. Its `version` is the
  baseline file's own, as stored.

### Plan, decide, execute

**A change is plan, decide, execute.** A `.plan` changes nothing. Show its
`document`, let the user decide, then send the `.execute` with the
`plan_id` and nothing else. The plan's content is never sent back, so what
was shown is what runs.

* A plan id is used once. Once an execute has taken it, whether it then
  worked or was refused, or once `plan.discard` has, the id is refused
  with `plan_unknown`. Plans live in the process and end with it.
* **Only the newest 32 plans wait.** Making another drops the oldest, and
  its id is then refused with `plan_unknown`, as a used one is. Execute or
  discard a plan before making 32 more.
* **An execute refused for its parameters keeps its plan.** The parameters
  are checked before the plan is taken, so an unknown or missing one is
  answered `-32602` and the same id still works. A `plan_id` that belongs
  to another command is refused with `plan_unknown` and left waiting.
* **A plan that changes nothing is refused at execute** with
  `nothing_to_change`, sending nothing: the command line stops after
  showing such a plan. `filter.add.execute` is the exception and carries
  it out, as `filter add` does: a filter replaced by itself is still
  uploaded, with its backup. `folder.rename` and `server.baseline.save`
  always change something.
* If the filter set changed on the server after the plan was made (in
  webmail, say), or another filter set was made active, an execute that
  uploads is refused with `filterset_changed` and nothing is uploaded.
  `folder.rename.execute` with no filter to repoint uploads nothing and is
  refused the same way, before the folder is touched.
  Make a new plan.
* **A `folder.rename.execute` that cannot log in again stops changing
  subscriptions.** After the folder is renamed, a subscription change that
  fails is listed in `subscription_errors` and the next one is tried. If a
  change fails with `auth_failed`, `connection_failed`, or `tls_failed`, no
  other change is tried, so a refused password is not sent once per folder.
  `subscriptions_not_attempted`, otherwise empty, then lists the changes
  left, each `{"folder", "subscribe"}`. `subscribe` is `false` for a folder
  still to be unsubscribed. The account is not read back, so `ok` is
  `false`. `checks` holds one failed check saying so, with no command, then
  one for each change that failed or was not tried, with the command that
  makes it. Those commands fail until mailctl can log in again.
* **A `folder.rename.execute` that fails after the folder is renamed**, as
  `rename_interrupted` or `rename_not_activated`, lists the subscription
  changes that failed or were not tried in the error's
  `fields.subscriptions_not_made`, in the same form. It is empty where every
  change was made.
* **A rename the server never answered** fails as `rename_unconfirmed`
  instead: the folder may have been renamed, so read `folder.list` before
  trying again.
* `filter.apply.execute`, `mail.move.execute`, and `mail.delete.execute`
  hold the plan to its own ceiling again. Those three and
  `mail.mark.execute` also ask the server for the folder's UIDVALIDITY
  again, and hold each change to it as it is made. So a plan is refused if
  its folder was deleted and made again since, however long the session has
  had it open. A refusal is `max_messages`, `uidvalidity_changed`, or, where
  the server no longer reports a UIDVALIDITY, `no_uidvalidity`, and touches
  nothing. There are two exceptions:
  * **A folder remade between two writes of one plan.** The writes already
    made stay, and the rest are not sent. A change to more than 250
    messages stopped between its batches this way is `partial_execution`,
    whose `fields` list the UIDs `done` and `left`, with `failed` empty; for
    a mark that both adds and removes flags, or an apply that flags and then
    copies, they are those of the write that was stopped. A
    `filter.apply` over several folders is `apply_stopped`, with the
    failure's own code as its `cause`.
  * **A folder remade in the instant between mailctl's last check and a
    move.** The server may still apply that move to the new folder, as
    Dovecot does. Whether MXroute's server does is not tested.
* **`filter.add.plan`** takes `filter`, a filter document, and `actions`,
  both required; then `name?`, `filterset?`, `replace?`, `activate?`,
  `create_folder?`, and `subscribe?` (true unless given, and false only
  with `create_folder`). `placement?` is `{"where", "filter"?}`: `where` is
  `first`, `last`, `before`, or `after`, and `filter` names the filter the
  last two are relative to. `actions` is `{"move_to"?, "discard"?,
  "flags"?, "mark_read"?, "keep"?, "stop"?}`, meaning what the same
  actions mean to `filter add`. With `replace`, a filter that creates its
  folder as mail arrives goes on doing so: no parameter controls this, and
  the plan's `diff` shows it. `redirect`, `notify`, and `vacation` are
  taken as strings and refused, with the same pointer the command line
  gives.
* **`filter.extend.plan`** adds matches to the saved filter `name` and changes
  nothing else in it. `like` is `mail.search`'s, a message in `folder`;
  `terms` and `body` are matches given outright, as a filter document's
  `criteria` holds them. At least one of the three is needed. With none, or
  where the message has none of the headers `derive` names, the plan is
  refused with `no_criteria`. Where `terms` has one on the same header `like`
  would use, that term is used instead of the message's. The filter's own
  `match` and `compare` apply, so neither is taken, and the value `like` adds
  is one that works under that `compare`. The plan's `added`, `present`,
  `match_changed`, `effect`, and `extended` are in [*Output for
  scripts*][scripting]; `extended` is what `filter.add.plan` takes, as
  `filter` and `actions`, so a client can open the filter for editing with the
  match filled in. A name no filter has is refused with `no_such_filter`, and
  a filter that is off, or that mailctl cannot write back as it is, with
  `filter_not_modelled`. `folder` without `like` is refused with `-32602`.
* **`filter.apply.plan`** acts on mail already delivered and saves no
  filter. Its `actions` are `filter.add.plan`'s without `stop`, which
  means nothing to a message already in a folder. `folder` is the folder
  to search, `--folder`'s default unless given, and `max_messages` the
  ceiling, 500 unless given: a plan over it is returned with `over_limit`
  true, and its execute is refused whole with `max_messages`. Unless
  `create_folder` is true, a folder `move_to` names is refused with
  `folder_missing` where it does not exist, and with `folder_parent_only`
  where it exists only as the parent of other folders. A folder it creates
  is sent as a `folder_created` event before any message is touched. `--like` has no
  counterpart: `mail.search` with `like` and `build_filter` makes the
  filter document. Nor has `--move-threshold`: it changes only how the
  command line words its question before a large move, and the API asks
  none, since calling `.execute` is the confirmation. A client words its
  own review from the plan's `count` and `moves`.
* **`filter.apply.plan` by `name`** takes the saved filter of that name in
  the active filter set, as `filter apply --name` does, in place of
  `filter` and `actions`; giving either beside it is refused. A name no
  filter has is refused with `no_such_filter`, and a filter the pass
  cannot act as with `filter_not_modelled`.
* **`filter.apply.plan` over several folders** takes `folders`, a list of
  folder names, or `all_folders` true, as `--folder` given more than once
  and `--all-folders` are; give one of `folder`, `folders`, and
  `all_folders`. The plan is the several-folder document (*Output for
  scripts*): `sources`, one plan per folder, `count`, their total, which
  `max_messages` holds over, and `left_out`. Its execute goes folder by
  folder, after checking every folder's UIDVALIDITY, and returns the
  totals with `sources`, each `{"source", "flagged", "moved", "deleted",
  "copied"}`, in place of `source`. A folder that fails stops it, refused
  with `apply_stopped`, whose `fields` name the folders `done`, the one
  `failed`, the ones `left`, and the failure's own code as `cause`.
* **`filter.move.plan`**'s `placement` is required, in
  `filter.add.plan`'s shape. **`filter.optimize.plan`**'s `skip` lists
  the kinds of change not to propose: `redundant`, `reorder`, or
  `merge`; any other is refused with `unknown_kind`.
* **`filterset.restore.plan`**'s `file` is a path on the API's host. The
  API expands nothing in it, neither `~` nor `$VAR`, and every message
  names the path as given; a relative one is taken from the API's working
  directory. The file is read when the plan is made, so the execute
  uploads what the plan showed. A file the session reads the password
  from, a password file or the env file, is refused unopened with
  `credential_file`.
* **`filterset.activate.plan`** takes `name`, a filter set the server
  holds; one it does not is refused with `no_such_filterset`.
  **`filterset.deactivate.plan`** takes nothing. Each plan's `document`
  holds `active`, the filter set that runs now, and `filterset`, the one
  that runs once it is carried out; a deactivate's is `null`. Neither
  execute uploads anything, and each is refused with `filterset_changed`
  where another client switched the active filter set after the plan.
* **`filterset.backup` is one method, not a pair**: nothing on the server
  changes. `output` is a file or a directory, as `filterset backup
  --output` takes it, and the backup directory unless given; a file that
  exists is refused, since a backup never replaces one. With `dry_run`
  true the file is named and not written, and `written` is `false`.
* **`folder.rename.execute`**'s `checks` are what reading the account back
  found, each `{"label", "ok", "detail", "operation", "arguments"}`;
  `ok` is `false` where any failed, and a failed one's `operation` names
  the command that would set it right. `filterset` and `backup` are
  `null` where no filter files into the folder.
* **`mail.mark.plan`**'s `read` and `flagged` are `true` to set, `false`
  to clear, and absent to leave alone; `keywords` are set and
  `no_keywords` cleared. With none of them it is refused with `no_marks`,
  and a `uid` the folder does not hold with `no_such_message`, marking
  nothing.
* **`mail.move.plan`** takes one `uid`, or a list, `uids`; both or neither
  is refused with `-32602`. The plan for `uid` holds the one `message`.
  The plan for `uids` holds `count` and `messages` instead, even for a list
  of one, and its result holds `uids`, with `moved` counting them. A UID
  listed twice counts once. The whole plan is refused, before anything is
  sent, with:
  * `no_such_message` for a UID the folder does not hold; `fields` name the
    missing `uids`.
  * `no_such_folder` for a `destination` that does not exist.
  * `folder_parent_only` for a `destination` that exists only as the parent
    of other folders, so it cannot hold mail; `folder.create` changes that.
  * `move_same_folder` for the folder the messages are already in.
  * `no_uids` for an empty list.
  * `max_messages` for more messages than the `max_messages` parameter
    allows, 500 unless given; `fields` hold the `count` and the `limit`.
* **A move of `uids` that fails once it has started** says which messages
  it reached. mailctl sends them 250 at a time and stops at the first
  failure. The error's `fields` then hold three lists of UIDs, which
  together are the plan's: `done`, the ones moved; `failed`, the ones being
  moved when it failed, which may be in either folder or in both; and
  `left`, the ones never sent. The code is `partial_execution` where any
  were moved, and otherwise the failure's own, such as `move_failed`. An
  error without `done` moved nothing. List the folder again before moving
  the rest.
* **`mail.delete.plan`** takes `uids`, a list. `discard` is `true` to
  delete for good, `false` to move to the trash folder, and absent for
  what `delete_mode` says. When `discard` is absent, messages already in
  the trash folder are deleted for good. The plan's `in_trash` says
  whether `folder` is the trash folder, and its `discard` whether the
  delete is for good; `destination` names the trash folder, or is `""`
  when it is for good. A client should ask before executing a plan that is
  for good. The plan is refused whole with `no_such_message`, its `fields`
  naming the missing `uids`; with `no_uids` for an empty list; with the
  code `max_messages` for more `uids` than the `max_messages` parameter
  allows, 500 unless given; with `no_trash_folder` where there is no
  folder to move to; and with `move_same_folder` where `discard` is
  `false` in the trash folder itself. The result counts the messages
  `moved` or `deleted`. A delete that fails once it has started says which
  messages it reached in the same `fields` as a move: `done`, `failed`, and
  `left`. A message in `failed` may be gone, or still there and marked
  deleted; when it was going to the trash folder, it may be in either folder
  or in both. The code is `partial_execution` where any were done, and
  otherwise the failure's own, `delete_failed` or `move_failed`.
* **`server.baseline.save.execute`** writes the configured host's file
  under the config directory, never a path the client gave. It is refused
  with `baseline_changed`, writing nothing, where the file changed after
  the plan was made, since writing over it would lose another save.
* **`config.migrate`** moves files on the API's host only. A plan that
  would overwrite anything is refused with `migration_conflict`. Its
  execute is refused with `migration_changed`, before anything moves,
  where either directory no longer matches the plan, and the plan with
  `migration_reference_unrewritable` where a `config.toml` path reaches
  the old directory through a variable it cannot be rewritten without.
  The result's `restart` is always `true`: the API read its settings
  when it started, so only a process started afterwards reads what
  moved.

### Starting a reply

`mail.reply.start` says how a reply to a message would begin, so a client can
fill in a form before the user has written anything. It is a read: it makes no
plan, sends nothing, and does not mark the message read. It is refused
wherever `mail.view` would be. It is also refused with `unsupported` where
`capabilities` has `send` false, and with `setting_invalid` where the
`send_as` setting holds something that is not an address. Having no address to
send from, or nobody to send to, does not refuse it: `from_choices` or `to` is
then empty, and the user has to supply the address.

Its `reply` holds:

| Key | Holds |
|-----|-------|
| `folder`, `uid`, `uidvalidity` | the message it answers |
| `author` | who the message says it is from |
| `from_choices` | the addresses the reply could be from, as in a plan |
| `to` | whom the reply goes to unless told otherwise |
| `others` | whom `to_all` would add in Cc; the plan leaves out the address the reply is from, if it is among them |
| `others_left_out` | whom `to_all` would leave out only because a delivery header, such as `Envelope-to`, says the message was sent to them (see `left_out`, below); the plan leaves out the address the reply is from here too |
| `unreadable`, `others_unreadable` | the entries that could not be read as addresses: in the headers `to` came from, and in those `others` came from |
| `reply_to_unreadable` | as in a plan |
| `subject` | the subject the reply will have |
| `quote` | the line saying who wrote the message and when, and the message quoted under it, ending in a line break; `null` where it has no text |

`author`, `to`, `others`, and `others_left_out` are lists of `{"name",
"address"}`.

Once the user has chosen an address to reply from, take it out of both
`others` and `others_left_out`. Both lists also assume that the reply goes to
`to`. Where the user changes that, plan with `to_all: true`, not with `others`
as `cc`, which could lose somebody the message asked for replies to.

**`quote`, `subject`, `author`, `unreadable`, and the rest of what the message
says come from whoever wrote it.** They can hold characters that change the
direction of text, characters of no width, control characters from U+0080 to
U+009F, and U+2028, which some programs take for a line break. Remove or
escape them before showing any of it, as for the names under [*Sending a
reply*](#sending-a-reply).

To let the user write in and around the quoted text, put `quote` in the text
box under an empty line, and plan the reply with the whole text and `quote`
`false`. If you changed `quote` before showing it, compare the box with what
you put in it to tell whether the user wrote anything: mailctl recognizes only
the `quote` it gave.

### Sending a reply

`mail.reply.plan` builds the whole reply and sends nothing;
`mail.reply.execute` sends it, once. Offer replying only where
`capabilities` has `send` true.

* **`text` is the reply's text itself**, never a path: mailctl opens no file
  for it and expands nothing in it. A client that reads the text from a file
  is the one to check that the file is the right one. A `text` that is blank
  is refused with `text_empty`.
* `from` is the address to reply from, with no display name, and the
  mailbox's own unless given. `as_recipient: true` replies from the address
  the message was sent to, and is refused with `no_sender` where no header
  says which that was. Both together are refused with `-32602`. `to_all: true`
  adds the original's other recipients in Cc, as `mail reply --all` does.
* **`to` and `cc` take the place of whom the reply would go to.** They are
  lists of strings, read as [*Sending a new message*](#sending-a-new-message)
  says, and refused the same way, with `recipient_unreadable`, before anything
  is read from the server. Everyone given is kept, even the user's own
  address. An empty `cc` means nobody. An empty `to` is refused with
  `no_recipients`, unless `bcc` names someone. So for a field the user left
  blank send `[]`, never `[""]`, which is an address that cannot be read. `cc`
  with `to_all: true` is refused with `-32602`. With `to` and `to_all: true`,
  Cc is everyone in the original's To and Cc, less the user's own addresses
  and whoever is in the new To. That includes someone the message asked for
  replies to, but not somebody who is only in its Reply-To or From.
* `bcc` and `headers` are as for a new message. `bcc` adds people to those the
  reply goes to, and takes nobody's place. So where `to` is not given and
  nobody would be in To or Cc, the plan is refused with `no_recipients`,
  whoever is in `bcc`. To send the reply to `bcc` alone, give `to` as `[]`;
  the original is then marked as answered all the same.
* **`quote: false` makes `text` the whole reply**: the original is not added
  under it. A `text` that is only the quoted original, as `mail.reply.start`
  gives it, is then refused with `text_empty`, whatever blank lines are around
  it and however a text box ended its lines.
* **The plan's `document`** is described in [*Output for
  scripts*][scripting]. Show all of it before sending: who the reply is from
  and to, the whole `body`, and what else will happen.
* **Show every `address`, never a `name` alone.** The names come from the
  message being answered, so whoever wrote it chose them. Before showing
  one, remove or escape its control characters, and the Unicode characters
  that change the direction of text, which can make an address read as
  another.
* **`to` may have nothing to do with who wrote the message**: unless you gave
  `to`, it is the original's Reply-To where there is one. Point out an address
  there that is not in `author`, the original's From.
* These things in the plan are for the user to be told, and none of them
  stops the reply:
  * `from.header` is not `null` and `from.configured` is `false`: only that
    header of the message names the address to reply from, and a header can be
    forged. `configured` is `true` where the address is the mailbox's own or
    in the `send_as` setting, whatever the message says.
  * `left_out` is not empty: `to_all` left these people out of Cc because a
    delivery header, such as `Envelope-to`, says that the message was sent to
    them, which makes each look like an address of the user's. For which
    header, see the same address in `from_choices`. It usually is the user's,
    an alias that `send_as` does not list, and listing it there keeps it out
    of `left_out`. But whoever wrote the message could have forged the header
    to drop somebody from the reply. To include them, plan again with `cc`
    naming everyone who should be in Cc.
  * `from.documented` is `needs_host_setting` or `not_allowed`: the mail host
    may refuse that address, and `from.reference` is the page saying so.
  * `from.own` is `false`: the mail host may still put the mailbox's own
    address in a header the recipient can read, as MXroute does.
  * `unreadable` lists recipients the reply will not go to, and
    `unreadable_in` says, in the same order, whether each would have been in
    `to` or `cc`; and `reply_to_unreadable` is `true` where it goes to the
    original's From because its Reply-To cannot be read.
  * `only_to_self` is `true`: every recipient is one of the user's own
    addresses.

**Read `sent` to learn whether the reply was sent**, never the answer being
an error. An error without it stopped before the send began.

| Answer to `mail.reply.execute` | The reply | Do |
|--------------------------------|-----------|----|
| a result; its `sent` is always `true` | was sent | never send it again; show what `copy` and `answered` say |
| an error whose `data.sent` is `false` | was not sent | show the error; a new plan may be made and sent |
| an error whose `data.sent` is `null` | may have been sent | tell the user to check with the recipient before sending again |
| an error whose `data.sent` is `true` | was sent, and mailctl could not say what followed | never send it again |
| an error with no `data.sent` | this request sent nothing | show the error; for `plan_unknown`, first check what an earlier execute of the plan answered |

* `data.sent` is beside `data.error`, not in it. An unexpected failure
  (`-32603`) carries it too, and its `data` holds nothing else. The error's
  message says the same in words, so showing it is enough.
* An error with no `data.sent` stopped before the send began: a parameter
  refused (`-32602`), a request cancelled (`-32800`), or `plan_unknown`.
  **`plan_unknown` says nothing about an earlier execute of the same plan**,
  which may have sent the reply.
* **A copy or a mark that fails after the send is never an error.** The
  result's `copy` is `{"kept", "folder", "reason", "error"}` and `answered`
  is `{"marked", "reason", "error"}`. `kept` and `marked` are `true`,
  `false`, or `null` where the server's answer was lost and nobody knows.
  `error` is `{"message", "code", "fields"}` where the step failed, and
  `null` otherwise. `reason` is `null` where the step was done, the code of
  `error` where it failed, and the plan's `reason` where the plan had already
  left it out. Where the copy failed because mailctl could not connect to
  the mail server, securely where it must, or the server refused the login,
  the mark is not tried, and counts as failed. The error's `message` opens by
  saying that the reply was sent; the codes are in
  [docs/ERROR-CODES.md][codes].
* **A `message_sent` event comes the moment the server takes the reply**,
  before the copy and the mark. If mailctl's process ends before it answers,
  the reply was sent if that event came, and may have been if it did not.
* A cancel stops the request until mailctl starts to hand the reply over, so
  also while the login before it waits for a password. Later it is ignored,
  and the answer comes as usual.

### Sending a new message

`mail.send.plan` builds a message that answers no other and sends nothing;
`mail.send.execute` sends it, once. Offer it only where `capabilities` has
`send` true, and show all of the plan's `document` before sending. **All that
*Sending a reply* says of `text`, `from` and the cautions about it, reading
`sent`, a copy that fails, the `message_sent` event, and cancelling holds here
too.** What differs:

* `to`, `cc`, and `bcc` are lists of strings. Each string is one address, with
  or without a name (`Ann Buyer <ann@example.com>`), or several separated by
  commas. So what a user typed into one field can be sent as it is, as a list
  of one string. `to` or `bcc` must name someone, or the plan is refused with
  `no_recipients`; `to` is required, and is `[]` for a message to `bcc` alone.
  Someone named twice is in the plan once, in the first of `to`, `cc`, and
  `bcc` that names them; addresses that differ only in capital letters count
  as one.
* **The message sent does not name whom `bcc` does.** The copy kept does, and
  so does the plan: show them to the user with the other recipients. The
  result's `recipients`, and the `message_sent` event's, hold them too.
* **`headers` is a list of strings, each a header to add, as `NAME=VALUE`**,
  such as `"Reply-To=sales@example.com"`. The first `=` ends the name. Which
  are refused is in [docs/USAGE.md][usage-send]; the code is
  `added_header_invalid`, with `fields.place`, counted from 1, and
  `fields.name` where the whole name is one mailctl knows. The plan's
  `headers` is each one as it will be read, `{"name", "value"}`: show them
  all, since one such as `Reply-To` changes where an answer goes.
* **An address that cannot be read refuses the plan**, with
  `recipient_unreadable`. Its `fields` are `{"to", "cc", "bcc"}`, each a list
  of places counted from 1 across all of that parameter's addresses, so
  `{"to": [2], "cc": [], "bcc": []}` is the second To address. An empty string
  counts as one that cannot be read, and so does nothing before or after a
  comma; for no Cc or Bcc, give an empty list or leave it out.
* `subject` is required, and may be `""`. A line break or another control
  character in it becomes a space.
* The plan has no `answered`, no `unreadable`, and nothing else about an
  original, and the result has no `answered`: nothing is marked. `header` in
  `from` and `from_choices` is always `null`.

### Drafts

`mail.draft.save` puts an unfinished message in the account's drafts folder,
`mail.draft.show` reads one back, whichever program wrote it, and
`mail.draft.send` and `mail.draft.discard` end it. Offer them only where
`capabilities` has `send` true. The documents are those of the commands, in
[*Output for scripts*][scripting].

* **To save**, give whichever of a new message's parameters you have; each is
  as in *Sending a new message*, and at least one of `text`, `subject`, and
  the recipients must hold something (`draft_empty`). None may hold U+FFFD,
  since such a draft is never sent (`draft_characters`). Saving is not
  something to ask the user about: execute the plan at once.
* **To save it again, give the earlier copy's `uid` as `replaces`**, with its
  `uidvalidity`. A parameter you leave out keeps what that copy has, and an
  empty list or string clears it. The result's `uid` is the draft's from then
  on. `replaced` is `null` for a new draft, and otherwise `{"removed",
  "reason", "error"}`. `removed` is `true` only where this save removed the
  earlier copy. Where it is `null`, that copy may still be there. Where it is
  `false`, that copy is still there, unless `reason` is `already_gone`: then
  something else removed it since the plan was made, and may have saved a
  draft of its own. The draft was saved all the same.
* **For a reply, give the message's UID as `answers`**, and its `folder`, on
  the first save only. `to` and `subject` then default to what a reply would
  have, and nothing is quoted: `mail.reply.start` gives the quoted text.
* **An error from `mail.draft.save.execute` means the earlier copy was not
  touched.** With `draft_unconfirmed` or `append_unconfirmed` the new one may
  be in the folder too.
* **To resume**, fill a form from `mail.draft.show`. Show the user what is in
  `lost`: a draft where `any` is true is not removed by a save or a send, and
  one where `sendable` is false is refused by `mail.draft.send.plan`
  (`draft_incomplete`). Say too where `marked_as_draft` is false: the message
  may be one the user received, so a save over it or a send leaves it there.
* **`mail.draft.send` sends what is stored.** Save an edited draft first. All
  that *Sending a reply* says of the plan, `sent`, the `message_sent` event,
  and cancelling holds here too. Where the plan's `from` has `configured`
  false, the address comes from the draft and not from the settings: say so
  before you ask. Where `copy` has a `reason`, no copy will be kept, so the
  draft will stay, and a second send of it could not be caught: say that too.
* **A draft is removed only once its copy is known to be in the sent
  folder.** Where the plan knows that it will stay, `draft` has a `reason`:
  `holds_more`, `not_marked_as_draft`, `no_copy_planned`, or
  `remove_unsupported` (see [*Output for scripts*][scripting]).
* **After the send**, the result's `draft` is `{"removed", "reason", "error",
  "notice"}`, the first three as in `replaced`. **Whatever they say, the
  message was sent.** Where the draft is still there, or may be, `notice` is
  the text to show the user, which says not to send it again; otherwise it is
  `null`. A `reason` of `no_copy_kept` means that the copy in the sent folder
  failed or is not known to be there, so the draft was left, since it may be
  the only copy.
* **`mail.draft.discard` deletes a draft for good**, so ask the user first.

## The password

No method takes a password, and a request with a `password` parameter is
refused with `-32602`. The password comes from the settings, as for `mailctl`
(see [*The password*][password]); started with `--password-cmd`, the API never
shows the client the password at all. Where no setting gives one, mailctl asks
the client, with a request of its own, the first time a server needs it:

```text
< {"jsonrpc": "2.0", "id": "mailctl-1", "method": "credentials.prompt", "params": {"request": 2, "prompt": "Password for you@example.com: "}}
> {"jsonrpc":"2.0","id":"mailctl-1","result":{"password":"..."}}
```

* mailctl's request ids are the strings `mailctl-1`, `mailctl-2`, and so
  on, so they cannot be mistaken for the client's. `request` is the id of
  the client's request that needed the password.
* To decline, answer with an error. The request that needed the password
  is then refused with `password_declined`. An answer that does not parse
  is answered `-32700` and counts as declining, and so does input ending.
  64 messages sent while the prompt waits with no answer among them end
  the wait too, refused with `prompt_input_full`, since mailctl reads no
  further until some are served.
* When a server refuses a prompted password (`auth_failed`), mailctl
  forgets it and asks again on the next request. It does the same when it
  could not send the password because of a character the login cannot carry
  (`credentials_not_ascii`, `credentials_not_utf8`). Both hold too where
  `config.test` with `partial` reports the failure in its document, and
  where the result of `mail.send.execute`, `mail.reply.execute`, or
  `mail.draft.send.execute` does, in its `copy`, `answered`, or `draft`.
* An empty password in the answer is refused as `no_password`, and the next
  request asks again.
* Cancelling the request that needed the password ends the wait (see
  *Cancelling a request*), unless a write has already been sent: then the
  cancel is ignored, and the client ends the wait by declining the prompt.
  An answer sent after the wait has ended answers nothing, and the next
  request that needs the password asks again.
* A prompt can come after a message was sent, to keep its copy or to mark the
  original of a reply. Declining it still gives the `.execute` request a
  result, never an error: that step's `error` has `password_declined` as its
  `fields.met`. Declining the copy's prompt can bring another, for the mark.
* The client is holding the user's password. Never log it.

## Cancelling a request

Send the `$/cancelRequest` notification, the Language Server Protocol's
name for it, with the id of the request to stop:

```text
> {"jsonrpc":"2.0","method":"$/cancelRequest","params":{"id":7}}
```

* **A request stops between exchanges with the server, never after its
  first write.** A write may have landed, and is never sent again, so a
  request that has sent one runs to its end and is answered as usual: a
  result means it ran. One stopped in time is refused with `-32800` (see
  *Errors*). The login before the first write is not part of it, so a
  request can still be stopped there.
* **A cancel names only a request sent before it**: the one in hand, or
  one still waiting its turn ahead of it, which is then refused when its
  turn comes, without running. A cancel for any other id is ignored: one
  that is unknown, one already answered, and one met in its own turn,
  once every request before it has been answered. So a request that
  reuses an answered id is never stopped by a cancel sent before it.
* A cancel is answered with nothing. Sent as a request, with an id, it
  waits its turn like any other and is answered `null`.
* **mailctl reads at most 64 messages ahead of the one it is serving.**
  A cancel sent behind 64 others not yet served is not read, and so not
  seen, until some of them have been answered.
* `filter.apply.execute` is not stopped between batches of messages: it
  hands the whole plan to the server as one write, and its
  `max_messages` ceiling bounds how long that runs.

## Notifications

mailctl sends three notifications, which take no reply. `request` is the
id of the client's request each belongs to, and `channel` says which server
it came from: `filter` or `mail`.

| Method | Parameters | Sent |
|--------|------------|------|
| `event` | `{"request", "document": {"version", "event": {"kind", ...}}}` | for each step of a change as it lands; `kind` and the keys beside it are in the table below |
| `server.alert` | `{"request", "document": {"version", "alert": {"channel", "kind", "text"}}}` | always, for an alert or warning a server sent; the same one once per session |
| `log` | `{"request", "channel", "message"}` | for the protocol exchange `--verbose` shows, only after `initialize` with `log: true` |

| Event `kind` | Keys beside it | Sent by |
|--------------|----------------|---------|
| `filterset_backed_up` | `filterset`, `path` | every execute that uploads a filter set, before it uploads, and `filterset.activate` and `filterset.deactivate` before they switch |
| `filterset_uploaded` | `filterset`, `activated` | the same, once it has uploaded |
| `filterset_activated` | `filterset` | `filterset.activate` and `filterset.deactivate`, once the switch is made; `filterset` is `null` where none runs |
| `folder_created` | `folder`, `subscribed`, `subscribe_error`, `by_subscription` | `filter.add`, and `filter.apply` before it touches a message |
| `message_sent` | `recipients` | `mail.send`, `mail.reply`, and `mail.draft.send`, once the server has taken the message |
| `folder_renamed` | `old`, `new`, `children` | `folder.rename` |
| `subscription_changed` | `folder`, `subscribed` | `folder.rename` |
| `file_moved` | `source`, `destination` | `config.migrate` |
| `reference_rewritten` | `key`, `new`, `rewritten` | `config.migrate` |
| `old_dir_removed` | `path` | `config.migrate` |

## Errors

| Code | Means |
|------|-------|
| `-32700` | a line that is not UTF-8 JSON; answered with id `null` |
| `-32600` | not a request: not an object, no `"jsonrpc": "2.0"`, no method name, an id that is not a string or a number, or a batch |
| `-32601` | no such method |
| `-32602` | a parameter missing, unknown, or of the wrong type, or a `password` |
| `-32603` | an unexpected failure; the message names its type only, and `--debug` shows the rest on stderr |
| `-32800` | the request was cancelled, and nothing on the server was changed |
| `1` | mailctl refused the request |

A cancelled request's message is `the request was cancelled; nothing on
the server was changed`, and its `data` is `{"written": false}`: no write
was sent, though a read, such as the server's check of a filter set, may
already have sent it text. Where the request wrote a backup before it
stopped, `data` also carries `backup`, the backup's path.

An error from `mail.send.execute`, `mail.reply.execute`, or
`mail.draft.send.execute` can carry `sent` in its `data`, beside `error`:
whether the message was sent (see *Sending a reply*).

A refusal's `data` is the error document from [*Output for
scripts*][scripting], `{"version", "error": {"message", "code", "fields"}}`,
where `code` names the condition. Branch on it, never on the message. The
API's own are `not_initialized`, `already_initialized`, `plan_unknown`, and
`password_declined`. The rest come from the work both interfaces share, so the
command line's `--json` carries the same ones. [docs/ERROR-CODES.md][codes]
lists every code, what it means, and the `fields` that come with it. A
connection failure can carry the provider's advice in `fields.advice`:
`check_settings` or `try_setting`. A `connection_failed` also carries
`fields.login_sent`, which says whether the login was sent, or may have been.
Retry automatically only when it is `false`; when it is `true`, ask the user
first. A `tls_failed` carries the same field, but do not retry it
automatically whatever the field says.

## An exchange

Adding a filter, with the password left out of the settings so that
mailctl asks for it. Lines the client sends start `>`, lines mailctl sends
start `<`, and `…` marks what is left out.

```text
> {"jsonrpc":"2.0","id":1,"method":"initialize"}
< {"jsonrpc": "2.0", "id": 1, "result": {"protocol": 1, "json_version": 2, "mailctl": "…", "provider": "mxroute", "capabilities": {…}, "old_name": {"settings": [], "config_dir": null}, "account": {"user": "you@example.com", "host": "mail.example.com", "sending": {…}}}}
> {"jsonrpc":"2.0","id":2,"method":"filter.add.plan","params":{"filter":{"version":1,"criteria":{"match":"all","compare":"contains","terms":[{"header":"From","value":"noreply@github.com"}]}},"actions":{"move_to":"Lists/GitHub"},"name":"github","create_folder":true}}
< {"jsonrpc": "2.0", "id": "mailctl-1", "method": "credentials.prompt", "params": {"request": 2, "prompt": "Password for you@example.com: "}}
> {"jsonrpc":"2.0","id":"mailctl-1","result":{"password":"…"}}
< {"jsonrpc": "2.0", "id": 2, "result": {"plan_id": "1cf4f027f29155b8", "document": {"version": 2, "plan": {"command": "filter add", …}}}}
> {"jsonrpc":"2.0","id":3,"method":"filter.add.execute","params":{"plan_id":"1cf4f027f29155b8"}}
< {"jsonrpc": "2.0", "method": "event", "params": {"request": 3, "document": {"version": 2, "event": {"kind": "filterset_backed_up", …}}}}
< {"jsonrpc": "2.0", "method": "event", "params": {"request": 3, "document": {"version": 2, "event": {"kind": "folder_created", …}}}}
< {"jsonrpc": "2.0", "method": "event", "params": {"request": 3, "document": {"version": 2, "event": {"kind": "filterset_uploaded", …}}}}
< {"jsonrpc": "2.0", "id": 3, "result": {"version": 2, "result": {"command": "filter add", "filter": "github", …}}}
> {"jsonrpc":"2.0","id":4,"method":"filter.add.execute","params":{"plan_id":"1cf4f027f29155b8"}}
< {"jsonrpc": "2.0", "id": 4, "error": {"code": 1, "message": "no plan with that id is waiting: …", "data": {"version": 2, "error": {"message": "no plan with that id is waiting: …", "code": "plan_unknown", "fields": {"plan_id": "1cf4f027f29155b8"}}}}}
> {"jsonrpc":"2.0","id":5,"method":"shutdown"}
< {"jsonrpc": "2.0", "id": 5, "result": null}
```

[codes]: ERROR-CODES.md
[adr8]: ../adr/0008-json-rpc-api-interface-for-out-of-process-clients.md
[configure]: CONFIGURATION.md
[docker]: DOCKER.md
[filterdoc]: USAGE.md#filter-documents
[mxfilter]: CONFIGURATION.md#coming-from-mxfilter
[password]: CONFIGURATION.md#the-password
[scripting]: SCRIPTING.md
[usage-send]: USAGE.md#send-a-new-message
