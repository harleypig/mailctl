# mailctl — Agent Guide

Auto-loaded entry point for AI agents working in `mailctl` — a
Python CLI (`mailctl`) for an MXroute mailbox: it manages email filters end
to end — server-side Sieve rules over ManageSieve, applied retroactively to
mail already in the mailbox over IMAP — and reads mail. Replying is a goal
and is not built yet: no command sends mail (see
[CONVENTIONS.md](CONVENTIONS.md) › *What this is*). Repo conventions and
the test layout are pulled in via the imports at the bottom.

## The few things to internalize first

- **The filters have two halves, and the second one is the point.** Sieve
  only ever affects **new incoming** mail. The retroactive IMAP pass over
  mail already delivered is why they exist. The halves are two commands,
  `filter add` then `filter apply`: `filter add` saves the rule, `filter
  apply` acts on the mail already there, and both take the same criteria so
  they stay in step (see
  [CONVENTIONS.md](CONVENTIONS.md) › *The command surface*).
- **Credentials are a hard boundary.** The mailbox password must **never**
  reach stdout, stderr, a log, or a transcript. `config.Secret` renders
  `<redacted>` from both `__str__` and `__repr__`; only `reveal()` returns the
  value, and it is called **only** when handing the password to a connection
  method. Never print, format, or log it — including in a throwaway debug shim
  (the global `CLAUDE.md` *Secret Handling* holds test doubles to the same
  bar).
- **The language is Python ≥ 3.11.** The global `python.md` / `ruff.md` apply;
  lint **and** format are `ruff` (never black/isort/flake8 alongside it).
- **Discover from the server; never hardcode.** Capabilities, the active
  script name, and the folder delimiter are read at runtime — see
  [rules/providers.md](rules/providers.md) › *Discover, don't hardcode*.
  MXroute is mid-migration on several of these.
- **MXroute disables the Sieve `redirect` action.** Server-side forwarding
  is the substitute, and it is **already code** in the sibling repo
  (`mxroute_forwarder` in `terraform-provider-mxroute`) — point at it rather
  than reimplementing it here.
- **The MXroute REST API has no filter/Sieve endpoints**, which is *why* this
  is a standalone CLI and not a resource in that provider (see
  [ADR 0001](../adr/0001-standalone-cli-over-provider-resource.md)).
- **The merge into the active script is non-destructive, deliberately.**
  Roundcube's own filter UI writes the same script; overwriting it would
  silently destroy hand-made filters (see
  [ADR 0002](../adr/0002-non-destructive-script-merge.md)).

## Where the rest lives

Repo conventions in [CONVENTIONS.md](CONVENTIONS.md) and test layout in
[TESTS.md](TESTS.md), both imported below as the **always-loaded core**. The
detail of each is in [rules/](rules/), one file per subject, each loaded only
when a file matching its `paths:` frontmatter is read or edited; each core's
*Where the detail lives* table maps every section to its file.
`tests/test_claude_context_budget.py` caps the bytes this file and its
imports load on every turn, and fails on a rule with no `paths:`.
Decisions already made are in [../adr/](../adr/README.md);
dev basics in the README's *Contributing* section
([../README.md](../README.md#contributing)); the user guides in
[../docs/](../docs/README.md). Generic agent behavior — git/gh
workflow, code style, the Python toolchain, the QA dimensions — comes from the
maintainer's global `~/.claude/` config, which this repo defers to except
where these files override it.

@CONVENTIONS.md
@TESTS.md
