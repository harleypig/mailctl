---
paths:
  - "clients/tui/**"
---

# mailctl Tests — the TUI

Path-scoped detail moved out of `.claude/TESTS.md`, which stays always
loaded as the short core; read the core's *Where the detail lives* for
the whole map. Claude Code loads this file only when a file matching
the `paths:` above is read or edited.

## The TUI

The TUI (`clients/tui/`, [ADR 0009][adr9]) is a distribution of its own,
and its tests are a suite of their own: `clients/tui/tests/`, under
`clients/tui/pyproject.toml`'s pytest configuration (`asyncio_mode =
auto`, for `pytest-asyncio`). **The root `pytest` does not collect
them** — its `testpaths` is `tests` — so `make test` needs nothing of
Textual's, and it blocks pytest-asyncio by name (`-p no:asyncio`): no
root test is async, and the plugin, there when the TUI shares `.venv`,
would warn on every run ([#351][i351]). Run them with **`make
testtui`**, which type-checks the TUI with its own `pyright` and then
runs its `pytest`, both from `clients/tui/`; `TESTARGS` passes through
as for the other targets. It needs the TUI installed into `.venv` beside
mailctl, which `make install` does (CONVENTIONS.md › *Toolchain &
reproducibility*). CI runs the
same two steps on 3.11 and 3.14, each version's tests split over four
jobs, `TUI (3.11, 1/4)` and so on, and the required `Test` check waits on
all eight ([#641][i641]). The split is `--shard K/N` (`conftest.py`): every
Nth test, starting at the Kth. `test_shard.py` checks that the parts
together run each test exactly once. `make testtui TESTARGS='--shard 1/4'`
runs one part by hand.
**CI runs each part in four processes** (`-n 4`, pytest-xdist,
[#674][i674]), and `make testtui TESTARGS='-n 4'` does the same here;
without it the run is one process. So a test must not depend on another
having run before it, nor on having the machine to itself.
A test waits for a pushed screen to mount (`conftest.reach`) before it
presses a key or queries the screen: one on the stack but not yet
mounted has no children and no focus, and a key pressed then is lost
([#348][i348]).
**Query the screen up now, `app.screen.query_one`, never
`app.query_one`.** Textual's app-level query searches the *default*
screen (`App._get_dom_base`), not the one showing, and each section is a
mode with a stack of its own ([#513][i513]), so `app.query_one` can find
a widget that is not on screen, and an assertion on it can pass while
checking nothing.

- **Against a stub API** (`test_app.py`) — `stub_api.py` stands in for
  `mailctl-api` as a real child process, so the TUI's framing, its reader,
  and its answers to the API's requests are the ones a user runs. Each
  test writes a scene file (`STUB_SCENE`) saying what `initialize`,
  `filter.list`, `mail.search` (with and without `like`), `mail.view`,
  `filter.add.plan` and `.execute`, and any `server.alert` return, which
  method to refuse, and whether the stub asks for the password; the stub
  writes back the methods called and their parameters, never the
  password itself, only whether one was given and matched. Driven
  headless with Textual's Pilot: the filters listed as the document has
  them, what each does worded from its neutral `steps` and never its
  host-word `actions` ([#259][i259]), an empty
  filter set said so, server text shown as plain characters and never as
  markup or control, an alert shown as it arrives and the panel hidden
  without one, the password asked in a masked field and afterwards held by
  no container the app keeps, a declined prompt answered as declined, and
  an API that will not start reported.
- **The first scope, against the stub** (`test_flow.py`, [#259][i259]) —
  search, read, and add a filter like a message, through plan, decide,
  execute. A search sends what was typed, leaves an empty folder to the API,
  and names the folder as the API spelt it; a message is read in the listing's
  folder under its UIDVALIDITY, its text keeping its lines with markup shown
  as characters and control characters escaped. A read held unanswered holds
  nothing up: Enter asks for nothing more, Escape stops the read, and a
  refused one is worded in the pane ([#401 - keys while a message
  opens][i401]). An alert reaches the status line over another screen, and the
  panel on Filters. The form is filled in by `mail.search`'s `like`, never
  from the message's headers, with criteria it has no field for carried as
  sent; an API refusing `like` or `build_filter` as unknown opens an empty
  form that says so, and any other -32602 is shown in the API's own words. A
  key pressed while `like` is held unanswered, by the stub's `hold`, sends
  nothing and leaves the message screen ([#381 - keys while like
  waits][i381]). The plan is shown as the document has it, saving sends
  `filter.add.execute` the plan's id alone and shows each `event` and where
  the backup went, Escape sends `plan.discard`, a plan that changes nothing
  offers no save, and a refused plan or a failed save says so. The form offers
  only what the provider declares, one capability withheld at a time removing
  exactly its options; `subscribe` is sent only beside `create_folder`, and
  what the user left alone is not sent; and the form opens focused on Name.
- **Against the real API** (`test_real_api.py`) — the TUI started on
  mailctl's own `tests/api_child.py`, the real API with its two protocol
  clients replaced by doubles, so this is the stub's contract checked
  against what it stands in for: the real `initialize`, the real
  `filter.list` document, and the real `credentials.prompt`. It also
  checks that every capability a command is gated on is one `initialize`
  returns, since a misspelt one would hide its command under every
  provider. And it runs the first scope end to end ([#259][i259]):
  search, read, a form filled in by the real `like`, plan and execute,
  a backup on disk holding the filter set as it was, the new filter
  stored beside the webmail's, the password asked once, and afterwards
  no container the app holds it (a `gc` scan). Each change to a filter and
  to a folder made from the lists runs here too. Only the child process
  imports mailctl.
- **The guards** (`test_guards.py`) — the two lines ADR 0009 holds the TUI
  to. **It imports nothing from mailctl**: every module of the package is
  walked, not listed, and an `import` of `mailctl` or anything under it,
  static or by name at run time (`import_module`, `__import__`), fails;
  `mailctl_tui` is not `mailctl`. **It offers only what the capabilities
  allow**: every key binding is a command from `offer.COMMANDS` on its
  own screen, a field's Enter is the one `offer.ENTER` gives its screen,
  every screen is gated and named there, the password screen binds only
  its own cancel, `offered` fails closed on a capability or an action not
  declared, and a command whose capability `initialize` did not declare
  true is hidden and will not run. **The command list (`Ctrl+P`) lists
  only gated commands**: its one provider is the gated commands, no
  screen adds one, and what it lists on Mail and on Filters, with nothing
  typed or searched, is a command offered there ([#513][i513]). Each
  guard carries a planted case it is seen to catch — each kind of import,
  a stray binding, a field's stray Enter, another screen's command, a
  quit key on a screen, Textual's system commands let into the list, and
  a withheld command listed — so none passes for reading nothing, and
  the walk is checked to reach every module.
- **The isolation** (`test_isolation.py`, [#758][i758]) — the API a test
  starts inherits the test's environment, so the suite takes the user's
  account settings out of it for the whole session
  (`tests/shared/suite_isolation.py`, shared with the root suite), and
  `own_config` gives each test directories of its own on top.
  `monkeypatch.undo()` is refused; `with monkeypatch.context() as patch:` is
  the scoped form. There is no connection guard here, because the TUI opens
  no connection and the only APIs its tests run are the stub, and
  `api_child.py` and `draft_child.py`, whose protocol clients are doubles.
  **So never start the installed `mailctl-api` from a test**, never call the
  undo, and never work round its refusal: the test is wrong, not the suite.
- **The frame** (`test_frame.py`, [#513][i513]) — the acceptance checks
  of the agreed design for the screens the frame has, against the stub:
  the sections (`offer.SECTIONS`) named in every section's Go menu, with the
  current section marked and each kept as it was left; the key map (`?`)
  listing the screen's keys and the global ones; the command list found by the
  user's words or the CLI's command path, and reaching a section; Enter in the
  footer where it acts; Escape back on every screen; a key not usable now
  dimmed and saying why; the quit keys quitting from every screen and `q` and
  the numbers typing in a text field; the header, and the status line cut to
  one line; leaving Mail while a message opens stopping it; the whole frame by
  keyboard alone; and no provider word on its screens.
- **The wording guard** (`test_wording.py`, [#259][i259]) — no provider
  word, and no *rule* outside a quoted name, in anything the TUI writes
  on any screen of the first scope: labels, statuses, table cells, form
  options, the footer, notices, and what saving did. What the server
  wrote (the diff, a message's headers and body) is left out, and the
  pattern is the CLI's (*Neutral wording* above), so a backup's `.sieve`
  suffix is content. The walk is seen to reach every kind of text on
  every screen, a planted "script" line turns it red, and the pattern is
  checked against each word and against the user's words and content.
- **User paths** (`test_user_paths.py`, [#630 - user paths][i630]) — each
  thing a person comes to the TUI to do, walked from the start to the
  finished task against the stub, so a step that no longer leads to the
  next fails here: the first look, on Pilot and on a real terminal; a look
  round that changes nothing; what do my filters do; find a message and
  read it; file a mailing list into its own folder; quiet a noisy sender;
  and change my mind, which is backing out of a new filter, saving after
  the filters changed elsewhere, turning a filter off and on and removing
  it, and editing and renaming one. The stub's plan is the scene's, not
  worked out from the form, so a path that saves checks what the form sent
  as well as what the screen says.
- **Replying** ([#540 - TUI reply][i540]). A check number in one of these
  files is an acceptance check of the design spec,
  `clients/tui/design/reply.md`, and a number such as 5.8 is a section of it.
  - `test_reply_form.py` — the form: replying named only where it is offered,
    From and its hints, who moves between To and Cc, what the plan is asked,
    a refused plan leaving the text, and backing out.
  - `test_reply_opening.py` — the moment while the form's rows are being put
    in: Escape, quitting, `Ctrl+S`, mailctl ending, and a field that speaks
    early.
  - `test_reply_editor.py` — the user's own editor, a small script standing
    in for it: the text coming back, an emptied file asked about, a file the
    form did not take kept and named, and which command is run.
  - `test_reply_send.py` — the review and its cautions, the send, and
    quitting: the reply sent once, each outcome told as sent, not sent, or
    maybe sent, only `Y` sending after a maybe, and the password asked for
    before and after it has gone.
  - `test_reply_edges.py` — what is out of the ordinary or made to mislead:
    a part that failed after the send, an address or a quote written to be
    read as something else, a message gone, and a small screen.
  - `test_reply_parts.py` — what replying rests on: `reply.py`'s functions
    with no screen, no execute sent again after a refused password, a reply
    through the real API, and the README listing every key of a reply and
    of a new message.

  `reply_support.py` holds the messages answered and the steps to the form,
  the review, and the outcome. `stub_reply.py` is the stub API's part for
  replies and new messages; `stub_api.py`'s docstring says what a scene
  holds for it.
- **Writing a new message** ([#542 - TUI new message][i542]). A check
  number such as N62 is an acceptance check of
  `clients/tui/design/new-message.md`. The form, the review, and the outcome
  are code a reply shares, so some of these tests run on both.
  - `test_message_form.py` — the form: where `c` opens it and where it does
    not, From and its hints, what is missing named, pasting, what the plan is
    asked, and a refused plan leaving the form.
  - `test_message_send.py` — the review and its cautions, the message sent
    once, each outcome, who an earlier try was addressed to, stopping, and
    the password.
  - `test_message_leaving.py` — the questions on leaving, what quitting
    prints, mailctl ending, the editor, an error of Mail's own while a form
    is open, the focus kept in sight, small screens, and a message through
    the real API.
  - `test_message_wording.py` — no provider word, and no word that belongs
    to a reply or to the message a reply answers, on any screen of a new
    message.

  `message_support.py` holds the account a new message is sent from
  (`messaging` writes the scene) and the steps to the form, the review, and
  the outcome; it builds on `reply_support.py`. The stub works out the answer
  to `mail.send.plan` from the scene's `account.sending` and what was asked,
  and the scene's `send_plan` overrides any part of it. `sends` says what
  each `mail.send.execute` does, as for a reply.
- **Drafts** ([#544 - TUI drafts][i544]). A check number such as DR12 is an
  acceptance check of `clients/tui/design/drafts.md`, section 8.
  - `test_draft_save.py` — `Ctrl+D`: only what changed sent, typing on during
    a save, what became of the earlier copy, what a save would leave out asked
    about first, a draft or an answered message found gone, and each way a
    save fails.
  - `test_draft_leave.py` — Escape and quitting: kept, discarded, or deleted;
    a save that fails on the way out keeping the form; what quitting prints,
    which never gives To and Cc as typed; and the prompts and popups that wait
    for a pause in the typing.
  - `test_draft_rest.py` — what the next keys do on a screen that opened under
    somebody typing: the review, the stopped screen, the quit question, and
    the question about a file left out.
  - `test_draft_list.py` — drafts in Mail: the commands the folder for drafts
    offers, a draft opened and deleted, the highlight after the form closes,
    and a mailctl too old to know drafts.
  - `test_draft_send.py` — a stored draft reviewed and sent: a changed one
    saved first, what became of the draft, and what warns of a second send.
  - `test_draft_everywhere.py` — what holds on every screen of drafts: small
    terminals, no colour, no provider word, the command list, the README
    listing every key of a draft, and a draft through the real API.

  `draft_support.py` holds the folder for drafts and the steps to a form, a
  save, and a question. `stub_draft.py` is the stub API's part: a scene
  supports drafts when it sets `drafts`; without that, the stub refuses the
  draft methods, as an older mailctl does. `draft_child.py` is the real API
  over a mailbox held in memory whose folder for drafts changes as it is saved
  to.

**Every other file is one subject, most against the stub.** Its docstring says
what it holds and which design's checks its tests number; read it before
adding to it. Some checks cover every place through a list kept by hand, so
add each new place to its list: a screen or popup to what `test_wording.py`
visits, or, if it belongs to drafts, to `collect` in
`test_draft_everywhere.py`; anything that scrolls to `PLACES` in
`test_quick_places.py`; and a list searched by typing to `LISTS` in
`test_no_match.py`.

Add a new file to its row.

| Subject | Files, `test_` and `.py` left off |
|---|---|
| Menus, keys, and the bottom rows | `menus`, `keys_menus`, `band`, `tips`, `errors`, `waits`, `about` |
| Drawing, themes, and what is kept between runs | `legibility`, `settings` |
| Keys faster than the screen is drawn | `quick_scroll`, `quick_places`, `double_dismiss`, `typed_over` |
| The folder tree, and choosing or changing a folder | `tree`, `refresh_folders`, `folder_actions`, `folder_alias`, `folder_choice`, `subfolder`, `no_match` |
| Finding, listing, and reading mail | `find`, `find_message`, `leave_search`, `load_more`, `reload`, `follow`, `every_header`, `double_click` |
| A read whose connection failed tried again by itself, and every retry stopped once a login is not accepted | `retry` |
| Changing mail | `mark_read`, `flag`, `delete`, `delete_all`, `move_all` |
| Replying | `reply_form`, `reply_opening`, `reply_editor`, `reply_send`, `reply_edges`, `reply_parts` |
| Writing a new message | `message_form`, `message_send`, `message_leaving`, `message_wording` |
| Drafts | `draft_save`, `draft_leave`, `draft_rest`, `draft_list`, `draft_send`, `draft_everywhere` |
| Filters | `filter_view`, `filter_change`, `form`, `radio`, `save_apply` |
| Account and the connection checks | `account`, `checks`, `config_test`; the first two take their documents from `check_documents.py` |
| A real terminal | `bad_input` |
| The helpers in `conftest.py` the other tests stand on | `helpers` |

**What some tests need:**

- **Move the clock; do not wait for it.** The tips run on `test_tips.py`'s
  `Clock` and the mark-read countdown on `test_mark_read.py`'s `by_hand`;
  each file sets its own, since Textual has no clock to fake
  ([#597 - tips][i597], [#670 - countdown by hand][i670]).
  `test_retry.py`'s `pauses` holds each pause before a retry until the test
  ends it, and what was sent is counted from the stub's own record
  ([#599 - retries][i599]). `test_draft_leave.py`'s `Typist` moves the clock
  of `pause.py`, for a test of somebody typing on.
- **Only `test_refresh_folders.py` lets the TUI refresh the folders by
  itself.** Everywhere else `conftest.py`'s `no_refresh` stops the refresh,
  so a test that counts requests has only its own. `test_refresh_folders.py`
  turns the refresh back on, and makes one due with `again`
  ([#600 - folder refresh][i600]).
- **Post quick keys together.** Pilot's `press` lets the app settle after
  each key, so it never shows a press lost between two redraws
  ([#652 - quick key presses][i652]). `conftest.grab_twice` does the same
  for the mouse: press, let go, and press again.
- **To test a screen while its rows are still mounting, post the key and wait
  by the clock.** Use `app.post_message(events.Key(…))` and `asyncio.sleep`,
  as `test_reply_opening.py` does, with its `Held` keeping the rows back and
  its `until` in place of `settle`. `pilot.press` and `pilot.pause` wait for
  the mount to finish, so a test using them there runs too late and passes
  whatever the code does ([#540 - TUI reply][i540]).
- **Wait with `conftest.settle`.** It draws the screen once before it
  returns, so a widget put up as the wait ends has its place and can be
  clicked or reached by Tab ([#705 - a wait draws the screen][i705]).
- **Before pressing a key on a screen that rests, wait until it takes one.**
  A review, the stopped screen, and the questions on leaving drop the keys
  that come too early, so `reach` alone is not enough: use `conftest.awake`
  for a review or the stopped screen, and `reply_support.question_up` for a
  question ([#544 - TUI drafts][i544]).
- **Look for a timing fault with more processes than cores.** Run the file
  over and over with, say, `-n 24` on eight cores: a wait that is too short
  can pass every time on a machine with room to spare. Long loops can use up
  the temporary directory's inodes, and then tests fail for that alone, so
  check `df -i` before believing a failure ([#544 - TUI drafts][i544]).
- **Wait for the state, not for a pause.** Mail reads the highlighted
  message by itself soon after the list is up, so a test that needs no
  read in flight waits for the message to show
  ([#676 - first read in flight][i676]). `at_rest`, in `test_delete.py`,
  waits until the list is idle and no read is in flight.
- **Count requests from a named point, never over the whole log.** Take
  the length of `scene.seen()["methods"]` once what came before has settled
  (after the review is up, say), and count from there. Mail sends requests of
  its own: opening a form stops Mail's read with a `$/cancelRequest`, and
  opening a message sends the mark that it was read, which can come late on a
  slow machine ([#542 - TUI new message][i542]).
- **The stub's `hold` holds one request, the first that matches.**
  `hold_with` names a parameter, and only a request carrying it is held;
  `hold_from` is a number N, and holding starts at the Nth request of that
  method. Mail's own first read matches too, so wait for
  `scene.seen()["held"]` before going on. The stub, like mailctl, answers one
  request at a time, so everything sent after a held request waits as well, a
  form's plan included.
- **An error of Mail's own waits while a form is open.** Its popup opens
  once the form closes, so a test looks for it in `app.owed`, not on the
  screen. If the user quits before then, the error is printed when a delete,
  move, or folder change failed, and never when a read or mark did. The tests
  are in `test_message_leaving.py`.
- **Write a file the stub or the API child also reads with `write_whole`**
  (`tests/shared/whole_file.py`), so neither reads it half written. The
  root suite uses it too, and tests it there (`tests/test_whole_file.py`).
- **Test Escape during a drag with a read in flight.** It calls off the drag,
  not the read: `test_tree.py` and `test_filter_view.py` hold the read with
  the stub's `hold` and check both ([#705 - drag and Escape][i705]).
- **What a crash or bad input prints needs a real terminal**, which Pilot
  is not: `test_bad_input.py` runs the TUI on a pseudo-terminal, and a
  failure there gives the output's length, never its text, since it may hold
  a password ([#666 - input not UTF-8][i666]). Its `Terminal` also runs the
  editor's `Ctrl+C` and resize (`test_reply_editor.py`) and a password command
  that asks on the terminal (`test_reply_edges.py`).

[adr9]: ../../adr/0009-python-textual-tui-as-a-separate-package.md
[i351]: https://github.com/harleypig/mailctl/issues/351
[i348]: https://github.com/harleypig/mailctl/issues/348
[i259]: https://github.com/harleypig/mailctl/issues/259
[i401]: https://github.com/harleypig/mailctl/issues/401
[i381]: https://github.com/harleypig/mailctl/issues/381
[i513]: https://github.com/harleypig/mailctl/issues/513
[i630]: https://github.com/harleypig/mailctl/issues/630
[i641]: https://github.com/harleypig/mailctl/issues/641
[i674]: https://github.com/harleypig/mailctl/issues/674
[i540]: https://github.com/harleypig/mailctl/issues/540
[i542]: https://github.com/harleypig/mailctl/issues/542
[i544]: https://github.com/harleypig/mailctl/issues/544
[i597]: https://github.com/harleypig/mailctl/issues/597
[i599]: https://github.com/harleypig/mailctl/issues/599
[i600]: https://github.com/harleypig/mailctl/issues/600
[i652]: https://github.com/harleypig/mailctl/issues/652
[i666]: https://github.com/harleypig/mailctl/issues/666
[i670]: https://github.com/harleypig/mailctl/issues/670
[i676]: https://github.com/harleypig/mailctl/issues/676
[i705]: https://github.com/harleypig/mailctl/issues/705
[i758]: https://github.com/harleypig/mailctl/issues/758
