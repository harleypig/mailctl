---
paths:
  - "mailctl/**"
  - "clients/**"
---

# mailctl Conventions — the package

Path-scoped detail moved out of `.claude/CONVENTIONS.md`, which stays always
loaded as the short core; read the core's *Where the detail lives* for
the whole map. Claude Code loads this file only when a file matching
the `paths:` above is read or edited.

## Layout

The package is layered in four, top to bottom — interfaces, utilities, the
session, the provider — over the protocol components ([ADR 0007][adr7],
refining [ADR 0006][adr6]); *The core returns data* below says what each
layer may call.

- `mailctl/__init__.py` — the package docstring, `__version__`, and
  `MailctlError` (the one exception type every actionable failure raises).
- `mailctl/config.py` — endpoint and credential resolution, the `Secret`
  wrapper (see *Credentials* below), and the backup-root guard
  (`check_backup_location`, see *Rule conventions*).
- `mailctl/criteria.py` — the shared criteria model, translated **both** to
  Sieve tests and to IMAP `SEARCH`. One model, two backends — this is what
  keeps the two halves in agreement. It is the **input model** every
  front-end builds, so syntax sugar belongs here (*The core returns data*),
  and so does the filter document, the model as JSON.
- `mailctl/cli.py` — **interface**: the CLI front-end. Argument parsing,
  turning flags into utility inputs, opening a session for the command, and
  rendering and confirming what the utilities return.
- `mailctl/json_output.py` — **interface**: the interface layer's shared
  module. The documents the CLI's `--json` prints and the API returns, one
  explicit mapping per neutral record, built by the same functions so the
  two are one contract. Also `send_failure`, which tells both, in words and as
  a value, whether the message went when a command that sends fails, and
  `draft_left`, what both say of a draft still there after its send.
- `mailctl/api/` — **interface**: the API, mailctl's operations over
  JSON-RPC 2.0 for a client in any language ([ADR 0008][adr8]). A client
  starts `mailctl-api` with the settings it would give `mailctl`.
  - `__init__.py` — `main`: one client served on stdin and stdout until
    `shutdown` or the end of its input, with anything else printed sent to
    stderr.
  - `protocol.py` — the framing, one JSON message per line, and the
    envelope. A client's lines are read here and nowhere else, so this is
    where a `password` it sends is wrapped in `Secret`, as the line is
    parsed. They are read on a thread of their own, so a cancel is in
    hand while a request runs, and that thread reads ahead at most
    `INBOX_LIMIT` messages; the handling and every line written stay on
    the thread that serves the requests.
  - `server.py` — the session, the methods, and the plan table between a
    `.plan` and its `.execute`.
  - `__main__.py` — `python -m mailctl.api`.
- `mailctl/utilities/` — **utilities**: every piece of work the tool does,
  host-independent, for any front-end and against any provider, one module
  per subject. The safety policy lives here.
  - `about.py` — which mailctl this is: its version, the commit where it
    runs from a source checkout, read from git's files beside the package,
    and the libraries it is built on.
  - `rules.py` — checking a rule against what the provider declares
    (`check_rule`, `resolve_stop`), reading the rules in a script, planning
    a rule into it or a change to one (removed, moved, switched, renamed),
    and uploading it; and what each read rule does, in the dialect's
    neutral steps (`describe_rules`).
  - `scripts.py` — rule sets as the server stores them: read, chosen, and
    uploaded. `upload_script` is the one upload path, and takes the backup
    first.
  - `backup.py` — backing up the active script, and restoring one.
  - `backup_files.py` — writing a backup's exact bytes to a new file, and
    a baseline's over its old one.
  - `baseline.py` — a saved probe per host, and drift from it: the
    comparison is a pure function over two probe records and what the
    active script requires.
  - `compose.py` — offline: a new message (`build_message`), or a reply built
    from a message already read (`build_reply`), as an `OutgoingMessage` a
    front-end lets its user edit before it is sent; addresses read out of a
    header, with any unreadable one named rather than dropped; and the
    recipients a user gave (`read_recipients`), with each unreadable one given
    by its place, since it may be a misplaced password. `given_recipients`
    reads a To, a Cc, and a Bcc that way, for `reply.py` and `new_message.py`,
    and refuses them where any is unreadable. `OutgoingMessage.as_bytes` is
    what is sent, and never names the people in Bcc; `copy_bytes` is what the
    sender keeps, with the Bcc line, and must never be sent; nor must
    `draft_bytes`, which is `copy_bytes` with mailctl's own notes added.
    `read_headers` reads the headers a user adds, as `AddedHeader`s. It
    refuses any header in `RESERVED_HEADERS`, and the error names it. It also
    refuses any other header whose name begins with one of
    `RESERVED_FAMILIES`, and that error names only the family, since the rest
    of the name may be a misplaced password. When `as_bytes` starts writing a
    new header, add it to `RESERVED_HEADERS`. `read_reply_parts` reads from
    the original what any reply to it needs, as the `ReplyParts` that
    `build_reply` takes. Those hold everyone the original was sent to
    (`recipients`) and the addresses taken for the account's (`own`);
    `others_beside(to)` works out from them who is in Cc when a reply to all
    goes to `to`. What the original holds is untrusted, so none of it may add
    a header or a recipient. `answers` names the message the reply answers, by
    folder, UID, and UIDVALIDITY, so that `send.py` can mark it as answered.
  - `identities.py` — the addresses the account may send as, its own and those
    the `send_as` setting names (`send_as_addresses`), each with what the host
    documents of it, which never refuses one, and whether the user's settings
    name it (`configured`); the address a message was sent to, with the header
    that says so (`sent_to`); and what `reply.py` and `new_message.py` share
    in choosing who a message is from: an address it could be from
    (`FromChoice`), the one a user gave (`read_sender`), and the mailbox's own
    (`own_sender`); offline.
  - `reply.py` — a reply to a message in a folder, in two read-only steps.
    `start_reply` reads the original and says how a reply would begin, before
    anything is written: its parts, every address it could be from, and whom a
    reply to all would leave out only because a header names them.
    `plan_reply` starts from that, chooses who the reply is from, has
    `compose.py` build the message, and works out what sending it will do.
    There is no execute step here: `send.execute_send` carries out the plan's
    `send`.
  - `new_message.py` — planning a message that answers no other
    (`plan_new_message`, read-only): who it is from and to, the message built
    by `compose.py`, and what sending it will do. Its plan is carried out as a
    reply's is.
  - `drafts.py` — a draft saved, read back into its fields, sent, or
    discarded: `read_draft`, and a plan and an execute for each of the rest.
    `execute_draft_send` sends through `send.execute_send`. Its policy is
    *Drafts*, below.
  - `send.py` — a finished message checked (`plan_send`, offline), then handed
    to the server once (`execute_send`). Its `on_accepted` callback is called
    as soon as the server has taken the message, before the copy and the mark,
    so that a front-end interrupted later can say the message was sent; the
    callback must not raise. Which address the message is sent as is decided
    in one function, `_envelope_sender`. A `SendPlan` holds the bytes to send
    (`source`) and, separately, the bytes of the copy (`kept`), which may have
    a Bcc line. `plan_copy` finds the sent folder, by the server's mark, then
    the `sent_folder` setting, then the host's documented names, and never
    creates one. Once the message has gone, the copy is made first, and then
    the message a reply answers is marked `\Answered`. If either fails for any
    reason but an interrupt, the failure is reported in the result
    (`SendResult.copy`, `SendResult.answered`), not raised, since a raise
    would read as a send that failed. The error in the result opens with *the
    message was sent, but*, has a code of its own, and has one field, `met`:
    the code of the error the copy or the mark met, left out where that error
    had none. The met error's own text and fields are never passed on, because
    they may hold advice that would lead to a second send. Only its cause may
    be quoted, which is what the server or the connection answered, and the
    text says so: *the mail server or the connection reported:*. `after_send`
    builds that error, for `drafts.py` too. The mark
    reads the message's flags on a fresh selection, then checks the
    UIDVALIDITY that selection reported, and does both again after the flag is
    stored, because a server may accept a flag and not keep it. If the copy
    could not connect or log in, the mark is not tried. `NOT_TAKEN` lists the
    error codes that prove the server never took the message.
  - `extend.py` — matches added to a saved filter, given outright or taken
    from a message, and which of them it already has.
  - `flags.py` — marking messages read, flagged, or with keywords: a
    read-only plan of what changes per message, then separate add and
    remove writes.
  - `folders.py` — listing and subscribing folders, and planning a rule's
    target folder (created on execute only). A list of folders to show is read
    from the server (`read_folders`). Finding one folder by name uses the last
    list read (`list_folders`), which can miss another client's change
    ([#681 - stale folder list][i681]). The existing-mail pass saves
    no rule, so it plans its folder with `delivery_route=False` and never
    asks the rules half.
  - `folder_rename.py` — a folder renamed with the folders under it, their
    subscriptions carried, and the rules filing into them repointed in
    place; then the account read back. Once mailctl cannot connect or log
    in again (`LOGIN_FAILURES`), it changes no more subscriptions and reads
    nothing back over a new connection, so a refused password is not sent
    once per folder ([#704 - refused login repeated][i704]). The rules are
    still repointed.
  - `mail.py` — the existing-mail pass, with `recheck` narrowing the host's
    search to what the rule really matches and the `--max-messages`
    ceiling; and criteria derived from a message.
  - `messages.py` — finding and reading messages, read-only.
    `MessageContent.attachments`, which `mail view` shows, leaves out what is
    in a branch of a `multipart/alternative` that was not read; `every_file`
    walks every branch, and is what a draft is judged by.
  - `move_delete.py` — moving messages to another folder, or deleting
    them, by UID, one or a group: planned read-only, then written through
    the existing-mail pass's own transport write. A group that stops
    part-way names in `fields` the UIDs `done`, `failed`, and `left`.
  - `optimize.py` — a better arrangement of the rule set proposed from the
    rules' own conditions (redundant rules removed, starved rules moved,
    same-filter rules merged), then uploaded.
  - `senders.py` — a folder's mail counted by sender, read-only.
  - `migration.py` — what the rename from `mxfilter` left behind.
  - `reports.py` — the probes behind `mailctl server test` and `config
    test`, the provider's own words for its reports and its connection
    facts, and each extension's state.
  - `server_report.py` — which servers no module recognised, and the
    redacted issue body `server probe --report` prints for them.
  - `server_test.py` — everything `server test` reports, gathered as one
    record from the same probes (`examine_servers`), read-only, for a
    front-end that wants the whole of it at once; the API's `server.test`
    returns it, and `config.test` a cut of it. The CLI does not use it:
    `server test` and `config test` call `reports.py`'s probes as each
    section prints, so a failure stops at its own section.
  - `events.py` — the steps of a change, as a front-end is told of them,
    and `ServerAlert` re-exported for a front-end to recognise one.
  - `uids.py` — a UID kept between runs, pinned to the folder's
    UIDVALIDITY and refused, before it is used, once the folder has been
    renumbered; a UID the folder does not hold is refused. To carry out a
    plan, use `recheck_uidvalidity`: it asks the server afresh, before
    anything is written to the folder. `check_uidvalidity` may answer from the
    folder as the connection already has it open, so it is for making a plan,
    or for checking a read just made.
- `mailctl/engine.py` — **the session**. `connect(config)` resolves the
  provider the configuration selects, refuses a setting it has no use for,
  lets its dialect validate the rest — all before any connection — and
  yields a `Session`, closed when the block ends. `capabilities_for(config)`
  is what that provider declares, with no connection, so a front-end can
  offer only what it can do. The session never touches a protocol; it
  imports no component and never names a provider
  (`tests/test_layer_purity.py`).
- `mailctl/providers/` — **the provider**, layer 2 of [ADR 0006][adr6]: one
  package per host, each composing layer-1 components, in two halves (see
  *Providers* below).
  - `base.py` — the interface: `Dialect` (the offline half), `Transport`
    (the communication half, every operation classified, and one read per
    half marked its probe by `Operation.probe`: `list_rule_sets` on rules,
    `mail_noop`, an IMAP `NOOP`, on mail), `Provider` (the
    record naming a host's capabilities, dialect, and transport), and
    `ProviderCapabilities`; it re-exports the model so one import reaches
    both.
  - `model.py` — the provider-neutral model the utilities speak:
    `ActionSpec`, `Placement`, `DisplayDiff`, the folder and message
    records, the neutral steps a rule's actions take (`ActionStep`), the
    host's own words for its reports as data (`Wording`, `Fact`), and an
    alert or warning the server sent (`ServerAlert`, by `kind`). It and
    `base.py` import nothing from layer 1 (`tests/test_layer_purity.py`).
  - `registry.py` — `PROVIDERS`, every provider by name, and
    `provider_for(config)`.
  - `mxroute/provider.py` — `MXROUTE`, the `Provider` record: MXroute's
    capabilities, `MxrouteDialect`, `MxrouteTransport`, and what MXroute
    documents: its folder aliases, and which addresses a login may send as.
  - `mxroute/dialect.py` — `MxrouteDialect`, offline: a neutral rule into
    Sieve merged into the account's script and read back out, MXroute's
    refusals and its words for the server reports, backup paths, folder
    names normalized against the server's list, and what `MOVE`,
    `UIDPLUS`, and `FILTER=SIEVE` mean as the facts `mailctl server test`
    shows.
  - `mxroute/sieve.py` — the dialect's Sieve side, offline:
    `MXROUTE_FORBIDDEN_ACTIONS`, the Roundcube `# rule:[NAME]` name dialect
    and the script functions bound to it, the translation of an
    `ActionSpec` into Sieve actions, the `disabled_extensions` checks, and
    a placement or diff crossing to and from the component's records.
  - `mxroute/delivery.py` — the dialect's reading of a delivered message:
    which headers MXroute writes to name the address it was sent to,
    `Envelope-to` and then the `for` of Exim's own `Received` line, never
    `To`, `Cc`, or `Delivered-To`; offline.
  - `mxroute/transport.py` — `MxrouteTransport`, communication only:
    ManageSieve for rules, IMAP for mail, and SMTP to send, each half its
    own connection, each operation one exchange handed to a layer-1
    session.
  - `mxroute/managesieve.py` — the transport's ManageSieve side:
    `sieve_session()` maps `Config` onto a `SieveSession`, and a failed
    connection or login gains MXroute's advice, in its message and in its
    `fields`, while keeping its own code. On either half, the refusal of
    text sent before TLS gains no advice: no setting mends it.
  - `mxroute/imap.py` — the same for IMAP: `imap_session()` maps `Config`
    onto an `ImapSession` (port 143 is STARTTLS, any other implicit TLS),
    with the full-address login advice and the hints that name mailctl's
    settings, in its message and in its `fields`.
  - `mxroute/smtp.py` — the same for sending: `smtp_session()` maps
    `Config` onto an `SmtpSession` (587 and 2525 are STARTTLS, any other
    implicit TLS), and `send_message()` words a refusal as MXroute means
    it, `sender_refused` with what would allow the address.
  - `mxroute/login.py` — `login_refused`, the `auth_failed` refusal every
    half raises, with the full-address advice only where the user setting
    has no `@`.
  - `mxroute/records.py` — the translation between the neutral model and
    the `imap` component's own records.
- `mailctl/components/` — **layer 1** ([ADR 0006][adr6]): one library per
  protocol, knowing nothing about any host. It imports only the stdlib, the
  library it wraps, other components, and `MailctlError` — never `config`,
  the session, the utilities, the CLI, or a provider
  (`tests/test_layer_purity.py`).
  - `managesieve/client.py` — `SieveClient`, sievelib's client with ADR
    0006's gaps S1/S4/S5/S8 closed (byte-exact GETSCRIPT, the whole
    CAPABILITY response, a configurable read timeout, debug output
    impossible), an OK's text read whole, a script sent unchanged, every name
    quoted and escaped alike, and text arriving before TLS starts refused;
    and `SieveSession` on it, taking plain connection parameters. It owns
    the socket's whole life, since sievelib's LOGOUT leaves it open, and
    raises every failure, a socket error included, as a coded error.
  - `managesieve/capabilities.py` — the CAPABILITY response as data.
  - `managesieve/responses.py` — `ServerWarning`, and the `WARNINGS` a
    status response carries; offline.
  - `managesieve/script.py` — the offline script handling (parse / merge /
    move / remove / rename / rearrange / render / diff), rule names through
    a `NameDialect`, and `UNIMPLEMENTED_ACTIONS`. A rename rewrites the
    name marker in place, as a folder rename rewrites a `fileinto`.
  - `managesieve/emit.py` — `EMIT_TABLE`, every command, test, and tag
    mailctl can put in a rule and the Sieve extension each needs; offline.
  - `managesieve/backup.py` — where a backup of a script goes; writing it
    is `utilities/backup_files.py`'s.
  - `managesieve/servers/` — one module per server software, chosen by the
    `IMPLEMENTATION` capability, with a plain-protocol fallback;
    `profile.py` holds a server's quirks as data, and `pigeonhole.py`
    carries none yet.
  - `smtp/client.py` — `SmtpSession`, over smtplib: a login sent once, by
    one method, whose answer is never quoted; a later answer that may
    repeat the password withheld, each line read whole because smtplib
    drops its first four characters (`_said` lists the limits accepted); a
    message sent to every recipient or to none; and an answer lost after
    the text went out told apart (`send_unconfirmed`) from a refusal.
  - `imap/client.py` — `ImapSession`, over IMAPClient, taking plain connection
    parameters: `LIST` / `LSUB` and the delimiter, create and subscribe
    (subscription confirmed by re-reading `LSUB`), the search and the header
    fetch its caller re-checks against, flags, the move with its COPY +
    EXPUNGE fallback (ADR 0006's I3), the copy that leaves the originals where
    they are (`copy_messages`, for a rule that keeps its mail), a whole
    message put in a folder (`append_message`, which tells a lost answer,
    `append_unconfirmed`, apart from a refusal), one message removed by
    `STORE \Deleted` and `UID EXPUNGE`, never a plain `EXPUNGE`
    (`remove_message`), `BODY.PEEK` reads under
    `EXAMINE`, and the UIDVALIDITY each `SELECT` or `EXAMINE` reports, kept
    for the selected folder so reading it costs no round trip, unless the
    caller asks for it `fresh`. One message's flags are read on a new
    selection (`fetch_message_flags`, the transport's `message_flags`). Every
    write by UID goes out on a selection made by `_select_for_write`. Given
    the plan's UIDVALIDITY, it refuses the write unless that selection reports
    the same value; given `None`, it checks nothing, so pass the plan's
    UIDVALIDITY to every new write by UID. A write sent in batches is selected
    and checked again for each batch. This narrows the gap between the check
    and the write, and does not close it: if the folder is deleted and made
    again after the selection, Dovecot still applies a MOVE to the new one.
    Every `ALERT` the server sends once TLS is up goes to `progress`, read by
    wrapping imaplib's response reader. The server's words on a login that
    fails, or in any alert read while logging in, whether or not the login is
    accepted, are left out where they may repeat the password. The check reads
    the line as it came too, because the start of the password may be in what
    was taken off to leave the words (`_log_in` lists the limits accepted). On
    port 143, where STARTTLS is used, the session makes its own check as the
    OK to STARTTLS is read, on every Python version, because some versions of
    imaplib take text sent before TLS for the server's answer over it ([#694 -
    text before mail TLS][i694]). Text already waiting behind the OK is
    refused as `tls_failed`, with no login sent, and what came before the OK
    is dropped. The re-check itself is the mail utility's. A failed open shuts
    the connection down, and a socket error is raised as the command's own
    coded error with the `OSError` its cause, so the session reads it as a
    lost connection.
  - `imap/alerts.py` — `ServerAlert`, the component's record of an
    `ALERT`, and whether a response line carries one and what it says;
    offline.
  - `imap/capabilities.py` — the capabilities the session behaves
    differently without, derived from its `has_capability` checks and held
    to them by `tests/test_imap.py`; offline.
  - `imap/folders.py` — folder names normalized against a reported
    delimiter, and case variants; offline.
  - `imap/messages.py` — message summaries, the existing-mail plan and its
    result, and header reading; offline.
  - `imap/search.py` — `SearchCriteria`, what the session needs from a
    criteria object, and `encode_search_key`, which gets a non-ASCII value
    to the server intact (ADR 0006's I1).
  - `imap/status.py` — every folder's counts from one `LIST ... RETURN
    (STATUS ...)` (`LIST-STATUS`, RFC 5819): the command's arguments and a
    parser for the `STATUS` lines imaplib collects, which the session
    sends raw because IMAPClient has no such command; offline.
  - `imap/servers/` — one module per server software, chosen by the IMAP
    `ID` response, with a plain-protocol fallback; `profile.py` holds a
    server's quirks as data, and `dovecot.py` carries none yet.
- `mailctl/rules.py` — reads a parsed script into a flat rule model and
  reports which rules cannot fire where they are (shadowing, in both
  directions); offline.
- `mailctl/__main__.py` — `python -m mailctl`.
- `tests/` — pytest, mirroring the package layout ([TESTS.md](../TESTS.md)).
- `clients/tui/` — **outside the package**: the TUI, the API's first
  client, a distribution of its own (`mailctl-tui`) with its own
  `pyproject.toml` and its package under `src/mailctl_tui/`
  ([ADR 0009][adr9]). It depends on Textual, not on `mailctl`: it starts
  the `mailctl-api` command and imports nothing from the package. The
  layer guards walk `mailctl/` only, so they do not reach it; its own
  guards are `clients/tui/tests/test_guards.py`, and its wording guard
  `test_wording.py` beside it (TESTS.md › *The TUI*). Each module's
  docstring says what it holds. These hold replying, writing a new message,
  and drafts:
  - `reply.py` — what is written and the words said of it, with no screen.
    `Kind` holds as data the API methods and the words that differ between
    a reply and a new message.
  - `replyform.py` — the form. `WriteScreen` is what every form shares, and
    `ReplyScreen` is the reply's.
  - `newmessage.py` — the new message's: its `Kind` and its form
    (`MessageScreen`).
  - `draftform.py` — a stored draft's form (`DraftScreen`): a new message's,
    filled in from `mail.draft.show`, with the rows only a draft has.
  - `drafting.py` — what every form does about its draft (`Drafting`, which
    `WriteScreen` is built on): saving, and leaving the form. Once a form is
    stored, a later save sends only what changed, so that mailctl keeps the
    rest.
  - `drafts.py` — what the TUI remembers of a draft until the TUI ends,
    because the stored copy cannot hold it (`Memory`): the tries that may have
    been sent (`Tries`), what a save left out, and which other copies may be
    in the folder. The words said of these are here too.
  - `draftask.py` — the questions asked before discarding what is written or
    deleting a stored draft, and before a save leaves something out.
  - `pause.py` — keeping a key meant for the text from answering a screen
    that opens under somebody typing. `Pause` holds the screen back until no
    key has come for a second. `Rest` then makes the open screen ignore keys
    until a second has passed with none pressed; only `Ctrl+Q`, `Ctrl+C`, and
    any key named to `rest_on` get through. A review rests too
    (`ReviewRest`), ignoring only the keys somebody writing would press,
    since the `y` of a word would send the message. A new screen that can
    open by itself over a form needs both: the code that opens it calls the
    app's `wait_for_pause` first, and `rest_on` with the new screen.
  - `replybox.py` — the text box and the one-line fields, what drops the
    keys pressed while a screen waits, and `InSight`, which keeps the part
    with the focus on the screen.
  - `editor.py` — the user's own editor.
  - `replysend.py` — the review, the send, and its outcome, for all three,
    and the question asked before quitting.

  So a change to a shared part changes all three; put what differs in `Kind`
  or in the subclass. The design specs are `clients/tui/design/reply.md` and,
  beside it, `new-message.md` and `drafts.md`. For a new message,
  `new-message.md` wins over `reply.md`. Where `drafts.md` differs from
  either, it wins, and `docs/API.md` wins over all three.

The split is deliberate: the **offline** logic (criteria translation, Sieve
generation, folder-name normalization, script merging) is exercisable with no
server at all. Keep new logic on the offline side of that line wherever it can
live there.

## The layering in detail

The core keeps *The core returns data; only the interfaces print* and the
four layers; these paragraphs were part of that section.

**Three kinds of operation, and each has one home.**

- **Atomic** — one exchange with the server, or a composite the host does
  natively (`MOVE`, with the transport's `COPY` + `EXPUNGE` fallback where
  the server lacks it). It lives in the provider's transport, and a utility
  passes it straight through.
- **Syntax sugar** — another spelling of an operation that already exists
  (`--unread` as `UNSEEN`, `--older-than 30d` as `BEFORE`). It lives in the
  input model, `criteria.py`, so every front-end gets it at once.
- **Utilities** — host-independent logic that composes atomic operations
  and keeps state on the client: the re-check, the existing-mail pass,
  reading one message after another. It lives in `utilities/`, one module
  per subject.

**The provider side only talks to the server.** The operator, 2026-09-28:
*"any activity on the provider side ... only handles communication with that
provider's server, it doesn't manage loops (unless the protocol supports it),
it doesn't manage the building or validation of a filter, it just tries to
save it and reports success or failure"*. Building, validation, and
presentation are the utilities', which ask the dialect for the host-specific
parts. Connection routines stay apart from the utilities so a failure says
which it is: a transport call that failed, or a utility that composed the
calls wrongly.

**Interfaces call only utilities.** A front-end may open a session —
`engine.connect`, or `engine.capabilities_for` to learn what to offer — and
hand it to a utility. It never reaches the session's transport, connection,
or dialect itself, and imports no provider and no component. That is what
puts every write behind the safety policy, whichever front-end asked for
it. `tests/test_layer_purity.py` holds the lines: a component imports no
layer above it; the session, the utilities, and the interfaces import no
component; the session and the utilities reach a provider only through
`providers.base` and `providers.registry` and never name one; and the
interface guard holds a front-end to utilities, the session's opening
calls, and the neutral model. An interface is whatever module is not the
core, so the API is under the guard without being listed.

**Nothing below the front-end writes to the terminal, progress included.**
`--verbose` protocol chatter leaves `SieveSession` and `ImapSession` through
a `progress` callback, and the steps of a change (backup written, script
uploaded, folder created) leave the utilities through an `on_event`
callback; the CLI decides whether and how to show either. The same
`progress` callback carries a `ServerAlert` when an IMAP server sends an
`ALERT` (`providers.base.Progress`), or a ManageSieve server a PUTSCRIPT
`WARNINGS` (RFC 5804 section 1.3; CHECKSCRIPT's are verbose progress), and
the CLI shows each one on stderr with or without `--verbose`, the same text
once per run. The API sends the same three to its client as JSON-RPC
notifications: each step of a change as `event`, a server's alert as
`server.alert`, always and the same text once per session, and the
protocol chatter as `log`, only where `initialize` asked for it. Do not add
a second output path beside them.

**A core message names no front-end's flag or command.** It states the
condition and carries a `MailctlError` code, which the front-end renders
with its own controls (`cli.ERROR_TEXT`). Where it points at
another operation, an error or a record names the operation in a field
(`operation`), never `mailctl <command>`; the CLI renders the command line
(`cli.command_for`). The API hands its client the error
document in the JSON-RPC error's `data`, and the client branches on its
`code`, never on the message. So every error in the package carries a
code, the interfaces' own included, since a refusal the CLI makes reaches
a script's `--json` line as surely as the core's; and
`tests/test_core_no_presentation.py` walks every module for one built
without.

**Every `connection_failed` and `tls_failed` says in `fields.login_sent`
whether the login was sent, or may have been** ([#599 - login_sent][i599],
[#591 - core faults][i591]). Only `false` lets a client try again without
asking the user, since otherwise it may resend a password the server refused.
So the flag is set before the login goes out, never after, and a new way to
fail while connecting carries it too: the mail half sets it in
`mxroute/imap.py`, the filter half in `managesieve/client.py`. For the same
reason, a utility never opens another connection to explain one that failed:
that can send a refused password again, and hides the first error
(`uids.read_pinned`).

## Drafts

What `drafts.py` holds to, whichever front-end calls it
([#543 - drafts][i543]). The commands are
[command-surface.md](command-surface.md)'s and the methods
[api.md](api.md)'s.

**A save or a send removes the stored draft only once what replaces it is
known to be safe; a discard removes it outright.**

- **By a save, once the new copy is seen in the folder.** IMAP cannot change a
  message, so a save appends the new copy, finds it by its Message-ID and its
  exact bytes, and only then removes the earlier one. A failure before that
  leaves the earlier one where it is, so there may be two copies, but never
  none. A draft keeps its Message-ID from save to save, and is sent under it;
  one with no usable Message-ID gets a new one at its next save.
- **By a send, once a copy of the sent message is known to be in the sent
  folder.** Until then the draft may be all there is of the text.
- **By a discard, whatever it holds.** Nothing replaces it, so there is
  nothing to wait for. Where a discard cannot be done, an error says so, and
  there is no `reason`.

**Only that one message is removed**, by its UID, with the plan's UIDVALIDITY
checked on the selection the removal goes out on. Where the host cannot remove
one message alone, a discard is refused, `remove_unsupported`, and a save or a
send leaves the draft and says so.

**Why a save or a send leaves the draft is a `reason`**, on the plan where it
is known before anything is done, and on the result otherwise:

| Reason | The draft | Known |
|---|---|---|
| `holds_more` | holds something mailctl cannot keep (`Losses.any`) | in the plan |
| `not_marked_as_draft` | has no `\Draft` flag, so it may be a received message | in the plan |
| `no_copy_planned` | is to be sent, with no usable sent folder | in the plan |
| `remove_unsupported` | is on a host that cannot remove it alone | in the plan |
| `no_copy_kept` | was sent, and its copy failed or is unconfirmed | after the send |
| `draft_not_removed` | is still there: the removal failed | after the save or the send |
| `draft_removal_unconfirmed` | may still be there | after the save or the send |

One more `reason`, `already_gone`, means that the draft is not there:
something else removed it. The last two rows are the codes of errors carried
in the result and never raised, since the draft was saved or the message sent.

**A send is refused where it would leave out anything the draft holds but its
formatting and another program's own headers.** `messages.every_file` names
every part that is not the text read or HTML: a file, a picture in the text, a
calendar entry, a second plain text that is not read. Any of them refuses the
send, `draft_incomplete`, and so does an address or a character that cannot be
read. Formatting alone does not refuse it: the plain text is sent, and the
draft stays. Nor do headers another program wrote, other than a Reply-To: the
plan names them, they are not sent, and alone they do not keep the draft. A
save refuses text holding U+FFFD, `draft_characters`, since that draft could
never be sent. A draft whose parts are nested too deep to read can only be
discarded, `draft_too_deep`.

**A second send is refused by the Message-ID**, `draft_already_sent`, where
the sent folder holds a message with the draft's; it is looked for in the plan
and again just before the send. A draft with no usable Message-ID is sent
under one made from its stored bytes, the same each time. Two limits stand:
two sends of one draft at the same moment both go, and where no copy was kept,
as with no sent folder, a second send cannot be caught.

**mailctl's notes in a draft are never sent.** `X-Mailctl-Headers` names the
headers the user added, and `X-Mailctl-Answers` names the message the draft
answers. `X-Mailctl-` is in `RESERVED_FAMILIES`, so a user cannot add one. A
stored draft is untrusted: the message sent is built from its fields, through
the checks a user's own go through, and the message a note names is marked as
answered only where its Message-ID is the draft's `In-Reply-To`.

## The old name

**The tool was `mxfilter` until #45, and the rename is a clean break.** The
old config directory (`$XDG_CONFIG_HOME/mxfilter/`) and the old `MXROUTE_*`
setting names are **not read** — no dual-reading period, no fallback. What
stops the break stranding anybody silently is detection plus a switch, not
compatibility:

- **The old directory is a finding.** While it exists and the new one does
  not, `utilities.migration.check_config_dir` returns `ConfigDirPending`
  and the CLI warns loudly on stderr before every command, naming `mailctl
  config migrate`. That command is the switch the scoping rule asks for: a
  plan/execute pair in the migration utility (`plan_config_migration` /
  `execute_config_migration`) that lists what moves, honours `--dry-run` and
  `--yes`, moves by rename so every file keeps its mode, merges into a new
  directory that already exists, refuses outright if anything at the
  destination would be overwritten, points a `config.toml`
  `password_file` / `backup_dir` that named the old directory at the new
  one, and removes the old directory once empty. A value only a variable
  reaches is refused rather than written into the file, and the execute
  refuses if either directory no longer matches the plan. The API's
  result says `restart: true`, because a process reads its settings once
  and only one started after the move reads what moved.
- **An old setting name is a finding, by name only.**
  `config.LEGACY_ENV_NAMES` is the table of every old name and its new one.
  An old name present — in the environment or the env file — without its new
  one comes back as a `LegacySetting` (old, new, where), and the CLI warns
  with exactly that. **No value is read, compared, printed, or kept:**
  presence is tested with `in`, and the env-file parser records the old key
  and drops its value, because one of these is the password. An old
  `MXROUTE_PASSWORD` is therefore also never held to the env-file mode
  check — it is never used.
- **The API reports the same two findings**, as `old_name` in
  `initialize`'s result: names and places only, since no old value is
  read, so none can be sent.
- **The script created under the old name is still ours.** A new account
  gets a script called `mailctl` (`utilities.scripts.DEFAULT_SCRIPT_NAME`);
  with nothing active, an existing `mxfilter` script
  (`utilities.scripts.LEGACY_SCRIPT_NAME`) is reused rather than a second
  one created beside it.
- **`MXROUTE_FORBIDDEN_ACTIONS` keeps its vendor name.** It is a fact about
  MXroute, not a setting of this tool (*Rule conventions*).

[adr7]: ../../adr/0007-interfaces-utilities-session-provider-layering.md
[adr6]: ../../adr/0006-two-layer-component-and-provider-architecture.md
[adr8]: ../../adr/0008-json-rpc-api-interface-for-out-of-process-clients.md
[adr9]: ../../adr/0009-python-textual-tui-as-a-separate-package.md
[i543]: https://github.com/harleypig/mailctl/issues/543
[i591]: https://github.com/harleypig/mailctl/issues/591
[i599]: https://github.com/harleypig/mailctl/issues/599
[i681]: https://github.com/harleypig/mailctl/issues/681
[i694]: https://github.com/harleypig/mailctl/issues/694
[i704]: https://github.com/harleypig/mailctl/issues/704
