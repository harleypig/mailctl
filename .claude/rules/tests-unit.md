---
paths:
  - "tests/**"
---

# mailctl Tests — the unit tier

Path-scoped detail moved out of `.claude/TESTS.md`, which stays always
loaded as the short core; read the core's *Where the detail lives* for
the whole map. Claude Code loads this file only when a file matching
the `paths:` above is read or edited.

## The unit tier, file by file

The tier itself is described in the core's *Four tiers*; *The API* and
*The API's framing* are [tests-api.md](tests-api.md).

This is a map: what each file is for and the property it must hold. What
each test pins, and the issue it came from, is in the test's own name and
docstring. Read the file before adding to it.

- `criteria` — a criteria set translated to Sieve **and** to IMAP `SEARCH`,
  including the cases where the two differ and the client-side re-check
  closes the gap; criteria from a message merged with flags; and the
  filter document round-tripping and refusing each malformed shape by
  name.
- `sieve` (`test_sieve.py`, through the MXroute dialect) — parse, merge,
  render, and rename in place, and confirm rules the tool did not write
  survive. The overwrite-would-have-destroyed-it case is the one that
  matters ([ADR 0002](../../adr/0002-non-destructive-script-merge.md)),
  with a hand-written Roundcube-shaped script as its fixture. A refused
  action (`redirect`, `notify`, `vacation`) raises with the pointer
  message rather than emitting the action.
- `imap` (`test_imap.py`) — folder-name normalization across both
  separators (`Lists/GitHub` ≡ `INBOX.Lists.GitHub`), and the session over
  the `fake_imap` double: how a connection is opened, shut down, and how a
  socket error is raised coded. What MXroute and `Config` add is
  `test_mxroute_imap.py`; server-module selection by `ID` is
  `test_imap_servers.py`.
- **Non-ASCII search** (`test_imap_search.py`) — run through IMAPClient's
  **real** serializer over a recording transport, because the double
  records a key without ever encoding it.
- **Folder counts** (`test_imap_status.py`) — `LIST-STATUS` lines read into
  counts, run again through imaplib's **real** reader, since only it turns a
  literal name into the shape the parser must handle.
- **Server alerts** (`test_imap_alerts.py`) — an `ALERT` read out of every
  status response and handed to `progress`, run again over IMAPClient and
  imaplib reading a scripted server's bytes, since the session wraps a
  private of imaplib. The CLI's half is the `folders-alert*` snapshots.
- **A silent mail server** (`test_imap_timeouts.py`) — a real loopback
  socket that stops answering: a read recovered on a fresh connection, a
  second silence coded, a write never resent, the idle probe's short wait.
- **Connecting, on a real loopback socket** — what a double cannot show,
  since the library runs for real and a wait has to end. Each file replaces
  the suite's `no_network` guard with its own fixture, and `net_guard` still
  holds it to loopback. A server that speaks TLS uses a context with no
  certificate on either side.
  - `test_managesieve_connect.py` — the filter server: the wait for each
    address, for the login, and for any other answer; a refused STARTTLS
    and a failed handshake coded `tls_failed`, never `auth_failed`; and
    text sent before TLS refused, with no settings advice from the CLI,
    `--json`, or the API ([#693 - text before filter TLS][i693]). mailctl
    sends STARTTLS itself, so a fix in sievelib's own method would not
    reach it: in CI only, a hash of that method goes red when a release
    changes it. Compare it with `_start_tls` before updating the hash.
  - `test_imap_starttls.py` — the mail server on port 143: text behind the
    OK to STARTTLS refused with no login sent, and a folder or capability
    named before the OK not believed ([#694 - text before mail TLS][i694]).
    imaplib runs for real because what it keeps across the handshake
    differs between Python versions. Look for the advice by its words,
    never by `993`: the message holds a random port that may contain it.
  - `test_login_sent.py` — `fields.login_sent` on either half, for a server
    that hangs up, goes silent, or breaks TLS at each step: `false` only where
    no login went out ([#599 - login_sent][i599]). It also pins that a login's
    answer repeating the password, whether a refusal, an alert, or a malformed
    line, shows none of it, `--debug` included, while a refusal that repeats
    nothing is still quoted ([#762 - malformed answers][i762]).
- `config` — the settings ladder, `Secret` rendering `<redacted>`, and
  `MAILCTL_BACKUP_ROOT` taken from the environment only. The utilities'
  half of the backup root is `test_utilities_backup.py`.
- **The utilities** (`test_utilities_<module>.py`, one per module under
  `mailctl/utilities/`; a backup's bytes on disk are `test_backup.py`,
  the migration utility `test_migration.py`) — every plan and execute
  step driven with plain inputs over a session, as any front-end would
  call it. The safety policy is pinned here, since it lives here: backup
  before upload, merge never overwrite, the `--max-messages` ceiling, the
  UIDVALIDITY check, a stale plan refused, a backup never replacing a
  file, the checkpoint stopping work between exchanges, and every refusal
  carrying its code. A login that failed is not sent again: the folder
  rename's tests count the logins after a dropped connection
  ([#704 - refused login repeated][i704]). `test_utilities_server_test.py`
  holds only what needs a session in hand, a missing setting and a stop
  between the two servers; *The API* covers the rest. The fakes they share
  are `tests/utilities_support.py`.
- **The session** (`test_engine.py`) — only what is about the connection:
  lazy open per half, a read sent once more and a write never, the lock,
  sessions sharing nothing, the idle probe, and every transport operation's
  kind pinned so a change of kind is a deliberate diff. When the
  checkpoint is called is pinned too: before anything connects, and again for
  a write only after the login and the idle probe, with nothing between that
  call and the write.
- **Sending** (`test_smtp.py`, `test_utilities_send.py`) — the SMTP session
  and its MXroute side against a server on the loopback address that records
  what it was sent: a login sent once and its answer never quoted; a later
  answer that repeats the password, malformed or not, withheld; a refusal at
  each step; nothing sent twice; and a lost answer told apart. The utility's
  tests are that a plan sends nothing, an execute sends once, and a message to
  nobody, or a provider without `send`, is refused; and that the copy goes to
  the sent folder once, and one that fails is in the result, never raised and
  never a second send. The tests of the `\Answered` mark are that each way it
  can fail is reported after a single send: a renumbered folder, an original
  that is gone, a refusal, a mark the server accepts and drops, and a lost
  connection. Where the copy's login was refused, the mark does not log in
  again. No error reported after the send suggests another send, in its own
  text, in the CLI's output, or in the `--json` document; a server's words
  that suggest one are quoted as the server's. `tests/outgoing.py` is the
  finished message they and the container tier send.
- **Building a reply** (`test_utilities_compose.py`) — mostly the bytes
  that would be sent, read back with the stdlib's strict parser: nothing
  the original holds adds a header or a recipient, and no recipient is lost
  without being named in `unreadable`, and the reply says whether it would
  have been in To or Cc. The people the user names replace those the original
  names, and are never left out. The cases of a reply to all whose `to` was
  changed hold that nobody in the original's To or Cc but the user is lost,
  and that nobody who was in neither is added.
- **Bcc and added headers** ([#785 - Bcc and added headers][i785]), in
  `test_utilities_compose.py` too. Whom Bcc names is in the copy and nowhere
  in the bytes sent. An added header reads back whole, and one that is refused
  is never quoted. The reserved names are written out in the test on purpose:
  if the test read them from `RESERVED_HEADERS`, a name deleted there would go
  unnoticed. Another test holds that every header mailctl writes is reserved.
  `test_cli_reply.py` holds that a refused header exits 2 before anything
  runs.
- **Replying** (`test_utilities_reply.py`, `test_cli_reply.py`, and the
  `mail-reply-*` snapshots) — the plan: who the reply is from, what is
  refused, and nothing sent. A start agrees with the plan made after it, and
  is not refused for want of a sender or a recipient. The plan names whom a
  reply to all leaves out because of a header, and does not name an address
  the settings hold. The quote alone is refused as no text of the user's own,
  even where a text box broke it into more lines. The snapshots hold what the
  command shows, says, and exits with, an interrupt at each step included.
  `test_cli_reply.py` holds what they cannot, for `mail send` as well as
  `mail reply`. One part is the exit status of a real process whose stdout or
  stderr breaks or is closed; it runs through `tests/reply_child.py`, whose
  double of the transport takes the message and then fails as told. The other
  is that a password file, or a password typed into the wrong option, is never
  shown.
- **A new message** (`test_utilities_new_message.py` and the `mail-send-*`
  snapshots) — the plan: the whole message, nothing sent, and what is refused
  before a connection opens. Recipients are read as a user writes them, and
  each that cannot be read is given by its place, never quoted. One test
  bounds the processor time spent reading a quote that is never closed. The
  snapshots hold what the command shows, says, and exits with.
  `test_providers.py` holds that the help lists neither `mail send` nor `mail
  reply` where the provider cannot send.
- **Drafts** (`test_utilities_drafts.py` and the `mail-draft-*` snapshots,
  [#543 - drafts][i543]) — the utility, the `mail draft` commands, and the
  API's methods, over one double that keeps folders of messages and logs each
  write in order. What it holds is [package.md](package.md) *Drafts*: the
  earlier copy untouched by any save that fails; the draft left in place for
  each reason it can stay, the CLI saying that it stayed, and the API too
  where the removal failed; one send from two plans of one draft; nothing sent
  that lacks a part of the draft; and a hostile draft adding no header and
  shown escaped. `test_imap.py` holds that `remove_message` never sends a
  plain `EXPUNGE`.
- **Who mail is from, and was sent to** (`test_utilities_identities.py`) — the
  address a message was sent to, read from headers shaped as MXroute's are,
  and an address the sender planted in the host's own `Received` line, through
  its HELO or envelope sender, not believed; and each address the account may
  send as listed with what the host documents of it, cautions included. Only
  the settings make an address `configured`, never a header.
- **The send check** (`test_send_check.py`) — `scripts/send_check.py` run
  whole, through its `main`, against `test_smtp.py`'s loopback server. The
  server refusing the sender, the recipient, or the text is a result, exit
  0; a refused login, no connection, or a lost answer is not, exit 1. It
  asks before it connects, and prints no password, whether the server
  repeats it or it is mistyped into the command line. What the script is
  for is [tests-live.md](tests-live.md) *The send check*.
- **Sieve extensions** (`test_extensions.py`) — the emit table checked
  against sievelib's `require` line over every rule shape, and
  `disabled_extensions`. Its ladder is in `test_config.py`.
- **The old name** (`test_migration.py`) — `config migrate` and the
  old-name warnings, checked against a sentinel value that must never
  appear in any output. The `mxfilter` script's reuse is in
  `test_utilities_rules.py`.
- **CLI snapshots** (`test_cli_snapshots.py`) — each subcommand run end to
  end through `cli.main`, recording exit code, stdout, stderr, and every
  server call into `tests/snapshots/cli/<name>.txt`. A behaviour change
  shows up as a snapshot diff; regenerate with
  `MAILCTL_UPDATE_SNAPSHOTS=1` and read the diff before committing. Both
  sides are compared after `argparse_neutral()`, since argparse's wrapping
  and quoting vary with the Python version. `tests/conftest.py` sets
  `NO_COLOR`, clears `PYTHON_COLORS` and `FORCE_COLOR`, and pins `COLUMNS`
  to 80 for every test.
- **The command tree** (`test_cli_help.py`, over `tests/cli_support.py`,
  which reads the groups and commands off the parser) — `mailctl help`
  matching `--help` everywhere, the groups' order, and every old flat name
  refused naming its new one.
- **`--json`** (`test_json_output.py`) — the documents the CLI prints and
  the API shares, one mapping per neutral record; a `Secret` refused
  rather than serialised; failures as one coded JSON line; and no refused
  command line quoting a word argparse could not use. The test
  writes out the codes in `send.NOT_TAKEN` as well, so that adding or dropping
  one is a deliberate change, and checks that an unknown code, or none, reads
  as a message that may have been sent.
- **Packaging** (`test_packaging.py`) — a wheel built from a copy of the
  source and run with nothing from the checkout on the path, so a
  subpackage left out fails here rather than in a user's install. What
  the wheel reports is checked against `pyproject.toml`'s version, never
  `mailctl.__version__`, which an editable install records when it is
  made; a stale install has a test of its own, red naming the reinstall
  command, and a missing `setuptools` fails naming it too
  ([#497][i497]).
- **The publish gate** (`test_publish_gate.py`) — `scripts/publish_gate.py`'s
  decision, made as a pure function over what it reads, so each refusal
  is pinned without GitHub: a version that is not `pyproject.toml`'s, a
  tag that is not `vX.Y.Z`, a commit off `master`, and a `Lint` or `Test`
  check that did not succeed, is missing, or came from another app or
  from a workflow other than *Tests*. Every failing condition is named,
  and whether `latest` moves is decided only on a pass, true only for the
  highest `vX.Y.Z` tagged. Its two git reads run against a throwaway
  repository; the `gh` calls are checked for what they ask, and reading
  real check runs is left to the pull request's advisory dry run.
- **The workflows** (`test_workflows.py`, reading `.github/workflows/`
  with PyYAML) — what actionlint and zizmor cannot see: *Publish image*'s
  jobs in order (Push needs Gate, Run needs Push, Promote needs Run), the
  release's gate step able to refuse, only a tag push publishing, `latest`
  the gate's decision, a dispatch in its own concurrency group, `Lint` and
  `Test` present with `Test` needing every other job in `test.yml` and
  accepting nothing but success from each, the TUI's shards numbered 1/N
  through N/N ([#641][i641]), and every job on one runner image, with a
  timeout, keeping no checkout credential ([#497][i497]). The set of
  workflows is globbed, and checked to be read.
- **The Makefile targets** (`test_make_typecheck.py`,
  `test_make_install.py`, `test_make_pytest.py`) — each target run from a
  copy of the Makefile alone with a stand-in tool on `PATH`: refused
  without the venv's own tool, running the venv's rather than `PATH`'s, and
  failing when the tool fails; `make install` is held to one `uv` call
  installing mailctl and the TUI, each with its dev extra.
- The **presentation guard** (`test_core_no_presentation.py`) — no core
  module prints, prompts, or exits, and neither the session nor any
  utility imports a front-end or reads the terminal or the environment.
  No string a core module builds names a CLI flag or command; every error
  code has a rendering in `cli.ERROR_TEXT` and every rendering a raiser;
  and every `MailctlError` built anywhere passes a `code`. It reads names
  in the source, so a code passed through `**` or a variable is taken on
  trust.
- **The error-code catalogue** (`test_error_codes_catalogue.py`) —
  `docs/ERROR-CODES.md` lists every code the package raises, and no other,
  and none twice. A code the walk cannot find fails rather than passes.
- The **layer-purity guard** (`test_layer_purity.py`) — the four layers
  of [ADR 0007][adr7] over the components of [ADR 0006][adr6], held line
  by line:
  - a module under `components/` imports only the stdlib, the library
    its own component wraps, other components, and `MailctlError`;
  - `engine.py`, every module under `utilities/`, and `cli.py` import no
    component, and the session and the utilities reach a provider only
    through `providers.base` and `providers.registry`, never by name;
  - `providers/base.py` and `providers/model.py` import no component, and
    every model type is the neutral model's own class;
  - each provider's two halves are derived by following their imports: no
    module is on both sides, a dialect opens no connection, and a
    transport imports no building helper and no utility;
  - the **interface guard**: a front-end imports only the utilities, the
    session's opening calls, and the neutral model;
  - a utility reaches the transport only through the session it was
    handed;
  - the **read/write guard**: a read-only utility never reaches a
    transport operation classified write. Read-only is derived, not
    listed, and reach is followed through other utilities to a fixed
    point.

  The interfaces are derived as every module outside the core, so the API
  is under the interface guard unlisted.
- **Neutral wording** (`test_neutral_wording.py`) — under `mxroute`, no
  provider word, and no *rule* outside a quoted name, in any help page or
  snapshot output outside the places
  [providers.md](providers.md) *What the user sees* allows. A filter's
  step `kind` is held to it too.
- **Providers** (`test_providers.py`) — each half of every registered
  provider implements or explicitly declines every operation, and the two
  decline exactly what the capabilities say. A fake second provider is
  driven through the utilities and must receive the same calls as
  `mxroute`'s; fakes without each capability pin what that removes from
  the help and what is refused.
- **No real account in reach** (`test_net_guard.py`, [#758][i758]) — over
  three protections, installed for the whole session. `tests/net_guard.py`
  refuses a connection from the test process to any host but this machine.
  `tests/shared/suite_isolation.py`, which the TUI's suite uses too, takes
  the account variables out of the environment and points mailctl at an
  empty config directory, and refuses `monkeypatch.undo()`. The incident is
  replayed in a pytest process of its own with each protection taken away.
  - **Never call `monkeypatch.undo()`**, and never work round a refusal from
    either module: a refusal means the test is wrong, not the guard. A
    change that must end before the test does goes in
    `with monkeypatch.context() as patch:`.
  - Both go up in `pytest_configure`, never as `conftest.py` is imported:
    `api_child.py` imports it in a process whose settings a test chose.
- **The doubles' state files** (`test_whole_file.py`) —
  `tests/shared/whole_file.py`'s `write_whole`, which both this suite and
  the TUI's use for a JSON file another process may be reading: a reader
  finds the old document or the new one, never part of one.

**Each guard — presentation, error codes, layer purity, neutral wording —
carries a planted case it is seen to catch**, so none passes for reading
nothing. A new guard needs one too.

[i497]: https://github.com/harleypig/mailctl/issues/497
[adr7]: ../../adr/0007-interfaces-utilities-session-provider-layering.md
[adr6]: ../../adr/0006-two-layer-component-and-provider-architecture.md
[i641]: https://github.com/harleypig/mailctl/issues/641
[i543]: https://github.com/harleypig/mailctl/issues/543
[i599]: https://github.com/harleypig/mailctl/issues/599
[i693]: https://github.com/harleypig/mailctl/issues/693
[i694]: https://github.com/harleypig/mailctl/issues/694
[i704]: https://github.com/harleypig/mailctl/issues/704
[i758]: https://github.com/harleypig/mailctl/issues/758
[i762]: https://github.com/harleypig/mailctl/issues/762
[i785]: https://github.com/harleypig/mailctl/issues/785
