# mailctl documentation

The [top-level README][readme] says what mailctl is, how to install it, and
gives a first example. Everything else is here.

**Before the first run against a real mailbox, work through
[VERIFYING.md][verify].** It is an ordered ladder from commands that touch
nothing to ones that move mail, and it is where the unconfirmed assumptions
in [MXroute specifics][mxroute] get settled for your account.

## Using mailctl

* [CONFIGURATION.md][configuration] — where settings come from and how they
  rank: the env file, folder and provider, the password, turning off a Sieve
  extension, and coming from `mxfilter`.
* [USAGE.md][usage] — every command, by task: checking the servers, finding
  mail, saving and applying a filter, marking messages, folders, the filter
  set, backups, and watching the servers for change.
* [SAFETY.md][safety] — what mailctl does before and instead of changing
  anything, and what it refuses.
* [LIMITS.md][limits] — what mailctl cannot do, and why.
* [DOCKER.md][docker] — the published image: pulling it, running the
  command line, the API or the terminal UI in it, and building it
  yourself.

## Programs and scripts

* [SCRIPTING.md][scripting] — `--json`, its documents, errors, and exit
  status.
* [API.md][api] — the JSON-RPC API for a program in any language.
* [ERROR-CODES.md][codes] — every error code, what it means, and the fields
  it carries.
* [TUI.md][tui] — the terminal UI: what you can do in it, and its settings
  file. Every key, screen by screen, and installing it for development are
  in [clients/tui/README.md][tui-readme].

## The provider and the scope

* [MXROUTE.md][mxroute] — what is documented, observed, and unknown about
  MXroute, which script mailctl edits, and a filtering stage it cannot see.
* [MAIL-READER-REQUIREMENTS.md][reader] — what a mail reader must, should,
  and may do, and where mailctl stands on each.

## Working on mailctl

* [CI.md][ci] — what GitHub Actions runs and when, the two checks a pull
  request needs to merge, the time limits, and what gates a release.

[api]: API.md
[ci]: CI.md
[codes]: ERROR-CODES.md
[configuration]: CONFIGURATION.md
[docker]: DOCKER.md
[limits]: LIMITS.md
[mxroute]: MXROUTE.md
[readme]: ../README.md
[reader]: MAIL-READER-REQUIREMENTS.md
[safety]: SAFETY.md
[scripting]: SCRIPTING.md
[tui]: TUI.md
[tui-readme]: ../clients/tui/README.md
[usage]: USAGE.md
[verify]: VERIFYING.md
