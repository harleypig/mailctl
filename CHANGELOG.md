## Unreleased

Entries accumulate here under the usual headings — `BREAKING CHANGES:`,
`SECURITY:`, `FEATURES:`, `ENHANCEMENTS:`, `BUG FIXES:`, `NOTES:` — and move
under a `## X.Y.Z` heading when a tag is cut.

SECURITY:

* **A refused login no longer shows part of a password in a malformed server
  answer** ([#762]). It needed a mail server that repeats the password with
  no status before it, glued to the status or to an alert, or split by a
  literal as it hung up. Except for the last, on IMAP it also needed a
  password that starts with a space or with capital letters and then a
  space.

FEATURES:

* **Reply to a message: `mailctl mail reply`** ([#538]). It takes your text
  from a file or standard input, quotes the original under it, and shows the
  whole reply before you confirm. It can reply from your mailbox's own
  address, from the address the message was sent to (`--as-recipient`), or
  from one you name (`--from`), and to everyone on the message (`--all`) or to
  those you name (`--to` and `--cc`, [#540]). `--no-quote` leaves the original
  out ([#540]). If keeping the copy or marking the original fails, the reply
  has still been sent: mailctl says so, says what went wrong, and exits 0.
  With it come:
  * **a copy of what you send**, in your sent folder and marked as read
    ([#536]). The `sent_folder` setting (`MAILCTL_SENT_FOLDER` in the
    environment) names that folder where your mail server marks none, and
    `folder list --json` then shows its role as `sent`, unless it has another
    role.
  * **the message you replied to, marked as answered**, so your other mail
    programs show that it was ([#537]).
  * a new exit status, 5: the reply was sent, or may have been, and the
    command could not finish. Statuses 1 and 2 mean that nothing was sent.
  * two refusals, with nothing sent: `--as-recipient` where no header says
    which address the message was sent to, and `--text` naming a file mailctl
    reads your password from.
  * two settings, `smtp_host` and `smtp_port`, with the flags `--smtp-host`
    and `--smtp-port` ([#533]). The defaults suit MXroute.
  * a setting, `send_as`, for other addresses you want to send from besides
    your mailbox's own ([#535]).
  * new error codes for all of these, listed in
    [docs/ERROR-CODES.md][codes].
* **The API can reply too: `mail.reply.plan` and `mail.reply.execute`**
  ([#539]), offered where `initialize`'s `capabilities` has `send` true. Once
  sending has begun, the answer says whether the reply was sent, so a program
  need not guess before trying again: see *Sending a reply* in
  [docs/API.md][api].
* **Reply from the terminal UI** ([#540]): `r` replies to a message, `R` to
  everyone on it, and `A` from the address it was sent to. Write above the
  quoted original in the form or in your own editor (`Ctrl+E`), see the whole
  reply and what to check in it, then send it with `y`. It says whether the
  reply was sent, was not, or may have been, and keeps your text unless it was
  sent. The message shows the address it was sent to, and Account lists the
  addresses you can send from. See *Replying* in [docs/TUI.md][tui].
* **Write a new message in the terminal UI** ([#542]): `c`, from anywhere in
  Mail. It is the same form, review and send as for a reply, with a Subject to
  fill in, and the review points out an empty one. After a try that may have
  been sent, the form and the review name whom that try was to. The reply's
  form changed with it:
  * addresses pasted on several lines are all taken, where only the first was;
  * Escape on the review goes to the field that a `!` line is about;
  * `Ctrl+E` opens your editor from To and Cc too, not from the text alone;
  * after a try that may have been sent, the questions before you discard or
    quit say so, and so does what quitting prints, even if a later try was not
    sent.

  See *Writing a new message* in [docs/TUI.md][tui].
* **Drafts in the terminal UI** ([#544]). `Ctrl+D` saves a new message or a
  reply in your drafts folder, and saving again replaces it. In that folder a
  draft is marked `d`, `e` opens it to go on writing, `Ctrl+S` shows it to
  check before `y` sends it, and `D` deletes it for good. With it come these,
  which change replies and new messages too:
  * Escape on something you wrote asks "Keep this message?", and quitting
    asks too. `s` saves it as a draft, and `d` throws it away; `y` does
    neither now;
  * these questions take no key for their first half second, so a letter
    typed too soon answers nothing;
  * the form says what a draft from another program holds that mailctl can't
    keep, and asks before it saves without a file;
  * the form and the review warn where another copy may still be in the
    folder, and where the draft may have been sent already;
  * a review takes `y` only once nothing was typed for a second, so the end of
    a word you were typing sends nothing;
  * the question that a plain `q` opens takes no key but Escape until the
    same second has passed. After `Ctrl+Q` it is the half second;
  * a reply whose original is gone can be saved as a draft and sent, as a
    message that answers none;
  * `Ctrl+D` no longer deletes the next character in the form of a message or
    a reply. `Delete` does.

  See *Drafts* in [docs/TUI.md][tui].
* **The API says how a reply would begin, for a form to start from:
  `mail.reply.start`** ([#540]). It gives the addresses to reply from, whom
  the reply would go to, its subject, and the quoted original, and sends
  nothing. `initialize`'s `account` now lists the addresses you can send from,
  in `sending`.
* **Send a new message: `mailctl mail send`** ([#541]). Give it the
  addresses (`--to`, `--cc`), the subject, and your text from a file or
  standard input. It shows the whole message before you confirm, sends it
  once, and keeps a copy, on the same terms as `mail reply`: the same exit
  statuses, the same `--from`, and the same refusals. An address mailctl
  cannot read stops the message, with the new error code
  `recipient_unreadable`, rather than being left out of it.
* **`--bcc` and `--header` on `mail send` and `mail reply`** ([#785]).
  `--bcc ADDRESS` sends the message to someone it does not name; only the copy
  kept for you does. A new message can go to `--bcc` alone, without `--to`.
  `--header 'NAME=VALUE'` adds a header, such as `Reply-To`; one that mailctl
  or a mail server writes, or a value with a line break, is refused with exit
  status 2 and the new error code `added_header_invalid`. What you confirm
  shows both. On a reply, `--bcc` adds people and never stands in for whom it
  answers. In the API they are `bcc` and `headers`, for `mail.send.plan` and
  `mail.reply.plan`, and every plan from those two now has both.
* **The API can send a new message too: `mail.send.plan` and
  `mail.send.execute`** ([#541]). See *Sending a new message* in
  [docs/API.md][api].
* **Save a message and finish it later: `mailctl mail draft`** ([#543]).
  `save` puts it in your drafts folder, where your other mail programs see it;
  `show` reads a draft back, whichever program wrote it; `send` sends one,
  once; and `discard` deletes one for good. Saving again with `--replace`
  leaves one copy, and `--answers` saves a reply. An earlier copy is removed
  only once the new one is seen in the folder, and a draft after a send only
  once its copy is known to be in your sent folder: it stays where putting the
  copy there failed, and where there is no sent folder. One that holds
  something mailctl cannot keep, such as an attached file, or that is not
  marked as a draft, is never removed by a save or a send. Whenever a draft is
  still there after it was sent, mailctl says so, says not to send it again,
  and exits 0. The `drafts_folder` setting names the folder where your mail
  server marks none. In the API these are `mail.draft.show`,
  `mail.draft.save`, `mail.draft.send`, and `mail.draft.discard`: see *Drafts*
  in [docs/API.md][api]. The new error codes are in
  [docs/ERROR-CODES.md][codes].
* **`--header` refuses a name that starts with `X-Mailctl-`** ([#543]), which
  mailctl keeps for its own notes in a draft.
* **`mail view --json`, and the API's `mail.view`, say which address a
  message was sent to** ([#539]), in `sent_to`, so a program can offer to
  reply from it.

BUG FIXES:

* **Opening Find in the terminal UI no longer ends it now and then**
  ([#544]). It did where the message shown finished loading at the moment
  the search form opened.
* **In the API, cancelling a request while it waits for the password now
  always stops it** ([#539]). Where the login was for the request's first
  change, such as making a folder, the cancel was ignored, and the change was
  still made if a password was then given. Now the request is refused as
  cancelled, and nothing is changed.
  * **Affected:** mailctl 1.2.1 or older, with a program that uses the API
    and gives the password when asked. After the change was shown, the
    connection had to be lost and the password refused, so that mailctl asked
    for it again.
* **If a folder is deleted and made again before you confirm a change,
  mailctl no longer changes the wrong message in it** ([#773]). A new
  folder numbers its messages from 1 again, so the number of the message you
  chose could now name another one. mailctl checked for this, but from what
  it already had open, so it missed it, changed the other message, and
  reported success. **Where the change was a permanent delete, the other
  message was lost for good**: `mail delete --discard`, `filter apply
  --discard`, or `mail delete` in the trash folder.
  * **Affected:** mailctl 1.2.1 or older, with `mail mark`, `mail move`,
    `mail delete`, and `filter apply`. Another mail program had to delete the
    folder, make it again, and put mail in it while mailctl waited at its
    `[y/N]` question. In the API and the terminal UI, this had to happen
    between showing you the change and making it.
  * **Now** mailctl asks the mail server again before it changes anything,
    and checks again as it makes each change. The command is refused with
    `uidvalidity_changed`, the error it was already meant to give, and,
    except as below, the new message is left alone.
  * **What remains:** one very small gap. If the folder is made again in the
    instant between mailctl's last check and a move, the server may still
    move the new message. This can happen with `mail move`, `mail delete` to
    the trash, and `filter apply --move-to`. The message is moved, not
    deleted. Permanent deletes, flag changes and copies sent in that gap were
    refused by our test server. Our test server does apply the move;
    MXroute's has not been tested.
* **A folder name with square brackets in it, such as `[/x]y`, no longer
  stops the terminal UI** ([#540]). The name was read as styling instructions
  as the folder list was drawn.

## 1.2.1

SECURITY:

* **A refused login no longer shows the password if the mail server repeats
  it** ([#747]). When a login fails, mailctl shows the mail server's own
  words. If the server repeated the login line in its answer, the password
  appeared in that error: on the terminal, under `--json`, in the API's
  answer, and in a `--debug` traceback. The same happened if the server
  repeated the line as it hung up, or in an alert message it sent.
  * **Affected:** mailctl 1.2.0 or older, with a mail server that answers
    this way. Whether MXroute's does is not known. When a login to the
    filter server failed, that server's words were never shown.
  * **What to do:** upgrade to mailctl 1.2.1. If a failed login ever showed
    your password, change the password, and delete any log that kept the
    error.
  * **To upgrade with Docker:** `docker pull ghcr.io/harleypig/mailctl`. If
    the command you run names a tag, pull that tag instead when it is `1.2`,
    or change it to `1.2.1` when it is an older version. The image holds the
    terminal UI too.
  * **To upgrade a pipx or uv install,** update your copy of this repository,
    then run these from the top of it. The second of each pair
    is the terminal UI; skip it if you do not use it.
    * pipx: `pipx install --force .`
      and `pipx install --force ./clients/tui`
    * uv: `uv tool install --reinstall .`
      and `uv tool install --reinstall ./clients/tui`
  * **The terminal UI is still version 0.2.0.** If you installed it before
    mailctl 1.2.0, upgrade it as well: with `TEXTUAL_DEBUG` or `TEXTUAL_LOG`
    set, 0.1.0 writes what you type, your password included, to a file
    ([#725]).
  * **mailctl now leaves out the server's answer to a login if it holds the
    password, or the first four characters of it,** and says so. It also
    leaves out every `BAD` answer, which a server sends when it cannot read
    the login line and which may show any part of it. Any other answer is
    still shown.
  * **For scripts**, only the message changed; the error codes and exit
    statuses are the same.

BUG FIXES:

* **`folder rename` no longer reports failure on an account with no
  filters** ([#723]). The folder was renamed correctly, but mailctl then
  tried to read a filter set that did not exist, printed `FAIL`, and exited
  with status 1. It now exits with status 0. In the API,
  `folder.rename.execute` now answers with `ok` set to `true`. A filter set
  that exists and cannot be read is still a failed check.
* **`folder rename` no longer says "Nothing was renamed" when the folder was,
  or may have been, renamed** ([#724]). This happened when the connection
  failed during the rename.
  * **For scripts that use the API**, the error code is corrected in these
    cases, both reported as `rename_not_started` before:
    * The server accepted the rename, and reading the folder list afterwards
      failed: now `rename_interrupted`. The error says the folder was
      renamed, what state the filters are in, and how to undo it.
    * The server never answered the rename: now `rename_unconfirmed` (new).
      The error says the folder may have been renamed and how to check.
  * A rename the server refused is still `rename_not_started`.
  * `folder_list_failed` now has `fields.accepted`, which is `true` where the
    server had already accepted a folder change.
* **`filter apply --name` no longer deletes mail that the filter files into
  a folder** ([#731]). A filter made outside mailctl can both file a message
  into a folder and discard it. The mail server files such a message, but
  `filter apply --name` permanently deleted the matching mail already in the
  mailbox. It now moves that mail to the folder, and the preview says so.
  In the `--json` plan for such a filter, `discard` is now `false` and
  `mail.moves` is `true`. The API's `filter.apply` with `name` had the same
  fault. mailctl itself never writes such a filter.

## 1.2.0

SECURITY:

* **Security fix: upgrade mailctl if it uses sievelib 1.6.0 or older**
  ([#693], [GHSA-m36c-mjgf-j579]). sievelib is the library mailctl uses to
  talk to the filter server.
  * **Affected:** sievelib 1.6.0 or older, with the default connection
    setting (`--sieve-tls starttls`). Any pipx, uv or pip install made
    before 2026-12-16, and not upgraded since, has one of those versions. A
    connection with `--sieve-tls ssl` was never affected.
  * **What could happen:** someone able to alter the traffic between mailctl
    and the filter server could forge the server's answers. During a
    `filter add`, that could replace your filters with the attacker's. The
    password was not exposed.
  * **To upgrade,** run the line for the way you installed mailctl. Each is
    safe to run if you are not sure which sievelib you have:
    * pipx: `pipx runpip mailctl install -U 'sievelib>=1.7'`
    * uv: `uv tool upgrade mailctl`
    * pip, inside its virtual environment:
      `pip install -U 'sievelib>=1.7'`

    Installing again from an updated copy of this repository also works:
    `pipx install --force .` or `uv tool install --reinstall .`.
  * **Docker:** the published image `1.1.0` is not affected. Build again any
    image you built yourself before 2026-12-16.
  * **If you used an older install on a network you do not trust,** check
    your filters with `mailctl filter list`. A backup made by such a run may
    hold the forged filters.
  * **mailctl now requires sievelib 1.7.0**, which has the fix.
  * **mailctl now also refuses such text itself.** The run ends as
    `tls_failed`, and no login is sent.
* **Security fix: upgrade mailctl if it connects to your mail server on port
  143** ([#694], [CVE-2026-115559]). The fault is in Python's own mail
  library.
  * **Affected:** mailctl 1.1.0 or older, when the mail server's port is set
    to 143 (`--imap-port`, `MAILCTL_IMAP_PORT`, or `imap_port` in the config
    file). On that port, TLS starts partway through the connection
    (STARTTLS). Port 993, the default, was never affected.
  * **Docker:** the published image `1.1.0` is affected if you use port 143.
    It runs Python 3.12.16, so the second case below applies.
  * **What could happen:** it depends on the Python version mailctl runs on,
    and on someone able to alter the traffic between mailctl and the mail
    server. The password was not exposed.
    * **3.14.0 to 3.14.10, and 3.15.0 to 3.15.2:** they could forge any
      answer, including the one to the login, so mailctl could show a
      mailbox that is entirely made up.
    * **3.11, 3.12 up to 3.12.16, and 3.13 up to 3.13.18:** they could forge
      only answers sent before TLS started, for example to add folders to
      your folder list.
    * **3.14.11, 3.15.3 and later releases of each:** not affected; Python
      itself has the fix. The fixes for 3.12 and 3.13 are not released yet,
      and 3.11 has none.
  * **What to do:** upgrade to mailctl 1.2.0, which has this fix; the image
    `1.1.0` does not. Update your copy of this repository and install it
    again, as above, or pull the image `1.2.0`. Until you can, use port 993,
    the default: remove `imap_port = 143`, or pass `--imap-port 993`. The
    `pipx runpip` and `pip install` commands above upgrade only sievelib, so
    they do not fix this.
  * **mailctl now refuses text that arrives after the server agrees to start
    TLS and before TLS starts,** on every Python version. The run ends as
    `tls_failed`, and no login is sent. Anything sent before the server
    agreed is ignored.
* **A TLS failure says whether the login had been sent** ([#591]). Every
  `tls_failed` error, in the API and under `--json`, now has
  `fields.login_sent`, as `connection_failed` does. With `true`, the
  password may already have reached the server, so a client must not send it
  again without asking the user. Before, nothing said so.
* **A refused command line no longer shows an unknown word that starts with
  `--`** ([#591]). A password that starts with `--`, typed without its
  option, was taken for an option's name and shown in the error, the
  `--json` line, and `mailctl-api`'s answer. Now only options mailctl has
  are named, and any other word is counted. So a misspelt option is counted
  too: `--pasword` alone reads `unrecognized arguments: 1 word`.
  * **For scripts**, only the message changed; the code is still
    `invalid_arguments` and the exit status 2.
* **The TUI no longer lets Textual, the library it is built on, log what you
  type** ([#725]). With `TEXTUAL_DEBUG=1` set, every key and paste, the
  mailbox password included, was added to `keys.log` in the directory
  `mailctl-tui` was started from. With `TEXTUAL_LOG` set, they went to the
  file it named. The TUI now ignores both, and `TEXTUAL`, which could send
  them to Textual's debugging console.
  * **If you ran `mailctl-tui` with any of these set** and typed your
    password, delete `keys.log` and the file `TEXTUAL_LOG` named, and change
    the password.

FEATURES:

* **`mailctl filter extend NAME --like UID` adds a message's match to a filter
  you already have** ([#598]). The match is the message's List-Id, else its
  sender, or one given outright (`--from`, `--list-id`, and the rest). The
  filter keeps its name, its place, and what it does. The plan says whether
  the filter then takes more mail or less. A match the filter already has is
  not added again. It takes `--dry-run` and `--json`, and asks nothing, as
  `filter add` does. The API gains the pair `filter.extend`.
* **`mailctl mail move UID [UID ...] FOLDER` moves one message or several,
  and `mailctl mail delete UID [UID ...]` deletes one or several** ([#547],
  [#548], [#647]). `move` puts the messages in another folder, which must
  exist. `delete` moves the messages to the trash folder: the one the server
  marks as holding deleted mail, or the one `trash_folder` names where it
  marks none. `--discard`, or deleting from the trash folder itself, removes
  them from the server for good instead, as a filter's discard does; the
  question then says `PERMANENTLY DELETE`. The new setting
  `delete_mode` (`trash`, the default, or `discard`) chooses what a plain
  `mail delete` does, and `--trash` overrides it for one run. With no
  trash folder the delete is refused as `no_trash_folder` (new), and
  none is created. More UIDs than `--max-messages` (500 unless given)
  refuse the whole command. Both commands show the messages first, then
  `--dry-run`, `--yes` and `--json` work as on every change. Both take
  `--folder` and `--uidvalidity`, and check the folder's UIDVALIDITY
  again just before the write, so a stale UID is refused and nothing
  moves. One missing UID refuses the whole command as `no_such_message`, a
  missing folder is refused as `no_such_folder`, and a move into the folder
  the messages are in as `move_same_folder` (new). The API gains the pairs
  `mail.move` and `mail.delete`. `mail.move.plan` takes one `uid`, or a list,
  `uids`; the plan for `uids`, and the `--json` plan for several UIDs, hold
  `count` and `messages` in place of the one `message`. When a `mail move`,
  `mail delete`, or `filter apply` of several messages fails partway, the
  error's `fields` now list the UIDs `done`, those `failed` (being sent when
  it failed), and those `left`.
* **`mailctl folder list --json` and the API's `folder.list` say what each
  folder is for** ([#584]). Each folder gains `role`: `trash`, `junk`,
  `drafts`, `sent`, `archive`, `all`, or `flagged`, as the server marks
  it, or as `trash_folder`, `junk_folder`, or `drafts_folder` names it
  where the server marks none; `null` for every other folder, the inbox
  included.
* **mailctl knows the folder names MXroute documents as standing for its
  special folders** ([#616]): `spam` and `Spam` for Junk, `Sent Messages`
  and `Sent Items` for Sent, `Archive` and `Archives` for Archive. A folder
  with one of these names, at the top level or directly under the inbox, has
  that role in `folder list --json` and the API's `folder.list`, unless the
  server or a setting gives it another, so `filter apply --all-folders`
  leaves out `Spam` as well as `INBOX.spam`; `--folder` still reads one. A
  folder nested anywhere else, such as `Work.Archive`, is an ordinary folder.
  `folder create` and `folder rename` warn when the new folder is one of
  them, name MXroute's page, and go on; so do `filter add` and `filter
  apply` when `--create-folder` makes the folder. The new setting
  `folder_alias_notice` (`MAILCTL_FOLDER_ALIAS_NOTICE`), set to `false`,
  stops the warning. The four commands' `--json` plans, and the API's, gain
  `alias`, which is there whatever the setting says.
* **`mailctl filterset backups` lists the backups, newest first**
  ([#507]). Each line says when the backup was taken, the filter set it
  was taken of, how many filters it holds, and its file, which `filterset
  restore` takes; `--json` prints them as a document, and the API's
  `filterset.backups` returns the same. With none it says so. It reads
  the backup directory only and connects to nothing.
* **`mailctl filterset activate NAME` and `mailctl filterset deactivate`
  choose which filter set runs** ([#551]). `activate` makes a stored
  filter set the active one in place of the one running now;
  `deactivate` leaves none active, and its plan and prompt say that no
  filter will then run on new mail. Neither uploads anything or changes a
  filter set's text. Each shows the switch, asks, and backs up the filter
  set it stands down first; `--dry-run`, `--yes` and `--json` work as on
  every change. An unknown name is refused, coded `no_such_filterset`, and
  a switch another client made after the plan is refused as
  `filterset_changed`. The API gains the pairs `filterset.activate` and
  `filterset.deactivate`, and the event `filterset_activated`. Both are
  hidden where the provider has no filter sets.
* **`filter add --stop`, and the plan says whether later filters see the
  message** ([#510]). A filter that moves, copies or deletes mail usually
  stops the filters after it on this server, and one that only marks or
  flags usually does not, since stopping there keeps a later filter from
  filing the message. The plan's new `later:` line says which applies and
  whether it is the usual, and names `--stop` or `--no-stop` for the
  other; `--stop` with `--no-stop` is refused, exit 2. Without either
  flag, `filter add` writes exactly what it wrote before. `filter add
  --json` and the API's `filter.add.plan` gain `stops` and `usual_stop`,
  and `initialize`'s `capabilities` gains `usual_stop`, by what a filter
  does with the message.

* **`filter apply` acts on several folders, or all of them** ([#511]).
  Give `--folder` once for each folder, or `--all-folders` for every
  folder but the destination and those holding deleted mail, junk mail,
  or drafts, as the server marks them; `trash_folder`, `junk_folder`, and
  `drafts_folder` name them where it does not. On MXroute, a folder
  named `spam` or `Spam`, at the top level or directly under the inbox
  (`INBOX.spam`), counts as a junk folder too, even where the server or
  `junk_folder` names another. The preview counts each folder and the total,
  and says which folders were left out.
  `--max-messages` holds over the total, so thirty matches in each of two
  folders under a ceiling of 50 refuse the whole pass; the folders are
  then done one at a time, and one that fails stops the pass, naming
  what was done and what was not started (`apply_stopped`). The API's
  `filter.apply.plan` takes the same, as `folders` and `all_folders`. A
  run naming one folder prints what it printed before, `--json` included.
* **`filter apply --name FILTER` applies a saved filter as it stands**
  ([#512]). The criteria and actions are read from the active filter set
  when the command runs, so a cron line or a systemd timer applies the
  filter as it is today rather than a copy taken when the schedule was
  written; docs/SCRIPTING.md shows a crontab line. It works with several
  folders and `--all-folders`. A name no filter has is refused as
  `no_such_filter`; a filter mailctl cannot act as on delivered mail
  (switched off, or using a test or action beyond header and body tests,
  moving, copying, flagging, deleting and keeping) is refused as
  `filter_not_modelled`, saying why. A webmail filter's `setflag` is
  read as adding its flags. The API's `filter.apply.plan` takes `name`.
* **`mailctl version` says which mailctl this is and what it is built on**
  ([#612]): its version, the version of Python, and that of each library
  it depends on. Run from a source checkout, it names the commit too, as
  `mailctl 1.1.0 (193c1ca)`; an installed release and the image have none
  to name. `--json` prints the same as a document, with the whole hash,
  and the API's new `version` method returns it, before `initialize` as
  well as after. `mailctl --version` and `mailctl-api --version` stay,
  and gain the commit. `--provider` and `--env-file` before `version` are
  ignored, and the env file is not opened.
* **The TUI has a new frame: a menu bar across the top and two lines
  across the bottom** ([#584]). Every command is in a menu, with its key
  beside it. `F10`, `Alt` and a letter, or a click opens one, and a menu
  shows only where the screen can use it. `?` still lists the screen's
  keys and `Ctrl+P` still finds a command by name. At the bottom, the
  upper line says what needs your attention, or else shows a tip, and the
  line under it says what the TUI and the mail server are doing. A
  request that fails and needs you opens a popup with mailctl's own words
  and what to do next.
* **The TUI's Mail shows the folders, the message list and the message
  together** ([#584]). The folder tree opens and closes, and shows how
  many messages each folder holds where the server gives the count; its
  column can be dragged wider, or hidden with `t`. The message under the
  list is the one highlighted, and follows as you move; `v` puts it
  beside the list instead. `u` switches between the readable message and
  its raw source. The readable one shows Cc, and a List line for mail
  from a mailing list.
* **Opening a message in the TUI marks it read** ([#519]). Enter, a
  double click, or moving into the message opens it; moving through the
  list does not. `U` switches a message between read and unread. Set
  `mark_read_after` in `tui.toml` to wait up to 60 seconds first, with
  the seconds left shown, or to `"never"` to leave marking to `U`.
* **`f` flags a message in the TUI** ([#520]), from the list or the
  message, and pressing it again unflags it. A flagged message has an `f`
  after its `u` or `r` in the list, and a "Flagged" line under its
  headers.
* **Search in the TUI is a popup form** ([#584]), opened with `/`. It
  finds mail by any header or by the message's text, with as many rows as
  you want, in the folder you choose. `n` runs the same search again.
  Escape in the results leaves the search and lists the folder's newest
  messages ([#636]).
* **The TUI moves and deletes messages** ([#548]). `m` moves the highlighted
  message to a folder you choose; the list of folders opens with none
  highlighted, and a name no folder has chooses nothing ([#683]). `Delete`
  does what `mailctl mail delete` does: it moves the message to the trash
  folder at once, or asks first where the message would be gone for good. `D`
  deletes for good and `X` deletes every message listed; both always ask.
  Deleting for good takes a capital `Y`; a lower-case `y` does nothing.
* **Deleting all listed in the TUI can take every match** ([#635]). When
  more messages match than the list shows, `X` counts them and asks once:
  only the ones listed, or all of them. A folder's own list offers the
  same, for every message in the folder. The question starts on the ones
  listed. Choosing more than mailctl deletes in one run raises the limit
  for that run. To delete all of them for good, type their count, then a
  capital `Y`.
* **The TUI moves every message listed to a folder** ([#647]). `M` asks
  for the folder, then asks once before anything moves. When more messages
  match than the list shows, `M` counts them and asks which you mean: only
  the ones listed, which it starts on, or all of them. A folder's own list
  offers every message in the folder. Moving more than mailctl moves in one
  run raises the limit for that run, and the question says so. `m` still
  moves one message, and asks only for the folder. Its list of folders
  shows both ends of a long name.
* **The TUI shows every header of a message** ([#624]). `h` in the message
  list or the message puts every header, whole and as sent, in place of the
  short list, and `h` again goes back to the line you were reading. It stays
  on from message to message. Above the headers are the message's folder, UID
  and UIDVALIDITY, which you give to `mailctl` to name that message. "Every
  header" in the Message menu does the same.
* **The TUI lists more messages when you go past the end of the list**
  ([#623]). Down on the last message, or any other key that goes further
  down, lists the next ones below, as many as the search lists at a time,
  and you stay on the message you were on. Right on the last message does
  the same, and so does "List more messages" in the Search menu. The tip row
  says how many came, and whether any mail arrived at the top meanwhile.
  Reload and "Search again" then keep the longer list, and the message you
  were on ([#646]). If that message is gone, the highlight goes to the
  nearest one, and the first Delete, `D`, `m`, `U` or `f` after that does
  nothing but say so ([#591]).
* **When moving or deleting many messages fails part way, the TUI says so**
  ([#647]). It says that some mail may have been changed, even if you had
  just pressed Escape to stop it, and reads the folders and the list again.
* **The TUI's Filters shows each filter whole, and adds and edits them**
  ([#584], [#521], [#523]). The list says whether each filter is on, what it
  looks for, what it does, and whether it stops the ones after it; the
  highlighted filter is shown in full below, readable or as the server stores
  it (`u`). `a` adds a filter and `e` edits one, which keeps its place in the
  order; a filter mailctl cannot edit says why. In the form, how matches
  combine and how each value is compared are radio buttons, and the folder is
  chosen from a list, which you can swap for a typed name and back again. In a
  form made from a message, changing how a value is compared changes the value
  to fit, unless you typed it ([#689]). `Ctrl+O` puts the form back as it was
  last saved. A filter that would create a folder under a name the mail server
  treats as one of its own, such as `Spam`, asks first ([#616]), unless
  `folder_alias_notice` is `false`.
* **The TUI turns a filter on or off, moves it in the order, and removes
  it** ([#521]). On Filters, `t` switches the highlighted filter, `m`
  carries it to another place in the list, and `Delete` removes it. Each
  asks first and changes nothing until you press `y`; the question before
  a move says which filters would, or might, stop running. mailctl backs
  the filters up before each change, and `mailctl filterset restore` puts
  a backup back. Reading the filters again keeps your place in the list.
* **The TUI creates, renames, and shows or hides folders** ([#526]). In
  Mail's folder tree, `N` makes a folder and `e` renames one or moves it
  under another; the Folder menu has both too. Each shows the folder's
  full name on the mail server and changes nothing until you press `y`. A
  rename names every filter it will change, and mailctl backs the filters
  up first. `w` hides a folder in webmail, or shows it again, at once; a
  hidden folder stays in the tree, marked `~`. The TUI refuses to rename
  the inbox, a folder the server uses, or a folder that holds one of them.
* **The TUI's filter form can name a new folder inside one you have**
  ([#634]). "New subfolder..." in the folder list asks for the new
  folder's name and which folder to put it under, and joins the two with
  the mail server's own separator. It shows the whole name as you type,
  and says when a folder of that name is already there. The folder is
  created when the filter is saved.
* **The TUI says when a filter is saved on the mail server, and applies
  it to mail already there** ([#584], [#524]). After a save, or with `x`
  on Filters, choose the open folder, the default one, or every folder.
  It shows how many messages match and what would happen to them, and
  changes nothing until you confirm. Where it would delete mail for
  good, you type the number of messages first, and the final key is a
  capital `Y`; a lower-case `y` does nothing ([#632]). If it fails partway,
  it says which folders were done, which one failed and why, and which were
  not started ([#625]).
* **The TUI has a settings file of your own, and remembers the rest**
  ([#584]). It reads `~/.config/mailctl/tui.toml` and changes it only
  when you choose View, Save settings to file, which shows the change
  first and keeps your comments. The settings cover the theme, the
  layout, the headers a message shows, and what a double click does. What
  it remembers between runs, such as the layout and the open folders, is
  in `~/.local/state/mailctl/tui-state.toml`. In the published image
  that file cannot be written, so there only what you save to the
  settings file is kept.
* **The TUI says which version it is** ([#612]). Help, About shows the
  TUI's version and the mailctl it talks to, each with its libraries, and
  the licence and project address. `mailctl-tui version` prints the
  versions in the terminal, and `mailctl-tui --version` the TUI's alone.
* **`mailctl-tui config test` checks the configuration without opening
  the interface** ([#608]). It prints the settings, where each came from,
  and whether the mail server and the filter server connected, and exits
  as `mailctl config test` does. Where a server fails it still prints the
  settings and each server's own result, with the error on standard error.
* **The TUI's Account section is built** ([#527], [#608]). "Check the
  connection" says whether each server answered and shows every setting in
  use with where it came from; "Test the servers" shows what each one
  offers. Both are in the Help menu everywhere, and an error popup for a
  server that did not answer offers the check. On Account you also choose
  whether opening a message marks it read at once, after a delay or never.

ENHANCEMENTS:

* **The TUI keeps the numbers beside your folders up to date** ([#600]).
  Every minute while you are on Mail, it reads the folders again, so new mail
  shows without a key. It waits until you have been still for three seconds
  and stops for anything you do. When the open folder has changed, the
  status line says "Folder changed; Ctrl+R lists it."; when the folders
  cannot be read, it says how old the numbers are, and no popup opens. After
  a login that was refused, or may have been, the TUI does not read the
  folders again by itself until a login works; after a secure connection
  fails, not until the mail server answers. `refresh_folders_every` in
  `tui.toml` sets how often, in seconds from 30 to 3600, or `"never"`.
* **The TUI's folder tree fits long names and large numbers** ([#600]). Each
  row shows its own number where it fits, shortened from 1000 up where it
  must be: `1k`, `12k`, `2m`. There is no scroll bar: with more folders than
  fit, the line beside the tree shows which are in view, and the wheel over
  it scrolls them.
* **The API's `config.test` can show the settings when a server fails**
  ([#608]). With the new `partial: true` it goes on to the second server
  where the first one fails, and answers with the settings in use, where
  each server is, and each server's own result: connected, not tried, or the
  error it gave. Without it, the answer is unchanged. The API's
  `setting_invalid` refusal of an option it was started with gains
  `fields.option`, naming the option.
* **`mail view` shows HTML-only mail as text that is easier to read**
  ([#584]). A table row stays on one line, list items are marked, an
  image shows its description, and each link is numbered, with the
  addresses listed at the end. Text the sender hid is left out. A script
  that reads this text sees the change; no `--json` field is added or
  removed.
* **Each filter in `filter list --json` and the API's `filter.list`
  carries `source`** ([#584]), its own text exactly as the server stores
  it, comments included. A filter with no `document` has one too.
* **Each filter in `filter list --json` and the API's `filter.list`
  carries its own filter document** ([#506]). `document` holds the
  filter's criteria and actions in the shape `filter.add.plan` takes, so
  a client opens a filter for editing and sends it back with `replace`
  to write the same filter. mailctl writes each one back before giving
  it; a filter it cannot write the same way has none, and
  `document_error` says why, coded `filter_not_modelled`.
* **The API names the account, shows a message's raw source, and gives
  each listed message its opening line** ([#508]). `initialize` carries
  `account`, the user and host, and no credential. `mail.view` with
  `raw: true` returns the message's source as text, up to `max_bytes`
  (1 MiB unless given), saying how much was left out past it.
  `mail.search` gives each message a `preview`, its first line of text,
  and so does `mail search --json`; it is read from the start of each
  listed message only, and nothing is marked read.
* **`mail view --raw` on a terminal shows a byte that is not UTF-8 as its
  escape** ([#508]), such as `\xe9`, where it showed a replacement
  character; the API's raw source shows it the same way. Into a pipe or
  a file it is still the exact bytes.
* **The API's `like` takes `derive`** ([#509]). `mail.search`'s `like`
  names the headers a filter like a message is built from, as `mail
  search --derive` does, comma separated; unless given it is `auto`, the
  message's List-Id, else its From, as before.
* **`filter list` names the folder each filter files into and the flag
  it sets** ([#504]). Read back from the server, a filter's steps said
  only *files the message into a folder* and *adds a flag*, and the
  steps' `argument` in `filter list --json` and the API's `filter.list`
  was always `null`. Each step now carries what it acts with, for a
  filter another client such as Roundcube wrote as much as for one
  mailctl added, and `creates` says whether a `file` step also creates
  its folder. Several flags in one step are separated by spaces. The
  fields are the ones there already; only their values are filled in.

* **A refused login names no protocol or provider, and advises the full
  email address only where the user setting is not one** ([#505]). It
  reads *the mail server refused the login* or *the filter server refused
  the login*, with the user and whether a password was set; the advice to
  use the full address is given only when the user setting has no `@`.
  The error code stays `auth_failed`.

* **The image's `latest` tag moves only to the highest release** ([#497]).
  A release published after a higher one, such as a fix to an older minor
  line, gets its `X.Y.Z` and `X.Y` tags and leaves `latest` on the higher
  release. Before this, every release moved `latest`.
* **The TUI has three sections, a key map and a command list** ([#513]). `1`
  Mail, `2` Filters and `3` Account are in the Go menu, and each keeps its
  place when you go to another. It opens on Mail; the filter list is under
  Filters. `?` lists the keys of the screen you are on, `Ctrl+P` lists what
  you can do there, by name or by the `mailctl` command that does the same,
  and a key you cannot use yet is shown dimmed and says why when pressed. The
  menu bar names the account; a server's alert, or a setting still under the
  old name, shows on the status line on every screen. Reload is now `Ctrl+R`,
  Escape is Back everywhere and leaves a text field, and `q` quits from any
  screen outside a text field. `Ctrl+C` now quits from a text field too, where
  it used to copy.
* **The TUI fits an 80x24 terminal, reads without colour, and has a theme it
  keeps** ([#515]). Its lists no longer scroll sideways: each column gets a
  share of the width and a cut cell ends in `…`, with the filter under the
  cursor shown whole below the Filters list. Fields are boxed, the focused
  one with doubled sides; toggles read `[x]` and `[ ]`; the search fields
  keep their labels; the add form opens on its title, with its labels above
  the fields under 70 columns; and a save's outcome is scrolled into view.
  The theme follows the terminal by default; the View menu and `Ctrl+P`
  offer the TUI's own dark and light themes, each with text at 4.5:1 or
  better. The choice is kept from one run to the next; under `NO_COLOR` no
  colour is drawn and every state still reads.
* **The TUI shows every wait, and Escape stops any of them** ([#514]). Past
  a quarter of a second a request shows on the status line what it is doing,
  a moving indicator and the seconds so far, and that Escape stops it.
  Stopping asks mailctl to stop the request and gives the screen back at
  once, then says what came of it: "Stopped; nothing was changed", or, for a
  save that had already started writing, that it finished, with what it did.
  Going to another section stops the screen's reads. Quitting no longer
  waits out a request that never answers: it took about seven seconds, and
  now takes about one. A refused login asks for the password again, saying
  the server refused it; a declined prompt says which key asks again, and a
  later login reads again whatever the refusal left unread. The prompt fits
  a terminal 40 columns wide. A burst of server alerts raises one toast, the
  status line counts the rest, and Account lists every alert this session.
  With no settings to connect with, the TUI opens on Account naming the
  missing ones and where to give them. If mailctl ends, one screen says so,
  with what it last wrote, and `Ctrl+R` starts it again. An empty folder, a
  search matching nothing and an empty filter set each say what to do next.
* **The API's `mail.search` takes `previews`** ([#635]). With `false`, no
  listed message's text is read and each `preview` is `""`, so a client that
  sends `limit: null` can count or name every match without the cost of
  reading each one's text. It is `true` unless given, so nothing changes for
  a client that does not send it. The API's guide now says what `more`
  means: the limit cut the listing short, which does not always mean that
  more match.
* **A failed connection says whether the login had been sent** ([#599]).
  Every `connection_failed` error, in the API and under `--json`, now has
  `fields.login_sent`. With `false`, the connection failed before its login
  was sent, and any earlier login to the same server in the same request had
  been accepted, so a client can try again automatically. With `true`, the
  login was sent or may have been, so a client should ask the user before
  trying again. No code or message changed, nor what mailctl itself retries.
* **The TUI's tips fit where you are** ([#597]). The tips on the upper of the
  two bottom lines are about the screen and the pane you are in, with a
  general one every third turn. What is highlighted can choose the tip: on a
  filter that is off, it is the one about turning it on. The first time in a
  run that you go to another pane or screen, the tip changes to one about it.
  Every tip fits a terminal 60 columns wide. A tip waits while a menu or a
  popup is open, and the next run carries on where each list of tips stopped.
* **The TUI tries a failed connection again by itself, where no login was
  sent** ([#599]). A read that could not connect is sent again after 2, 4
  and 8 seconds, and the status line says "Connection failed, retry 1 of 3",
  shows the seconds so far, and says that Escape stops it. When the tries
  run out, one popup says how many there were. Once a server has refused a
  login, or may have, nothing is sent again to either server until you ask,
  since the two share one password. A change, such as a save or a
  move, is never sent twice, and the command line does not try again.
* **`mailctl folder list` and the API's `folder.list` say which folders only
  hold other folders** ([#711]). Creating `Finances/Shops` alone leaves
  `Finances` in the list, but no mail can be put in it. Each folder in
  `folder list --json` and `folder.list` gains `parent_only`, `true` for
  such a folder and `false` for every other. Without `--json`, the line of
  such a folder ends with `(only a parent of other folders)`.
* **The TUI shows which folders only hold other folders, and offers to
  create one when you move mail to it** ([#711]).
  * The folder tree shows a `/` after its name. Enter, or a click on the
    name, opens or closes it.
  * `m` and `M` list it with `only folders` beside it, and choosing it asks
    whether to create it. `y` creates it, and after `m` moves the message
    too; after `M` the usual question follows. Close moves nothing.
  * The filter form lists it the same way, and choosing it ticks "Create the
    folder if it is missing". What a filter would change says that the
    folder holds only folders, and whether it will take mail.
  * Find leaves it out, since it has no mail to find.
  * `N` takes its name, and makes it a folder that can hold mail.
  * When applying a filter is refused because of such a folder, the error
    says how to create it.
* **Find in the TUI can use the headers of the message shown** ([#639]). Open
  Find with `/`, then the list of headers in any row: each header has the
  message's value beside it. Enter picks the header alone; Right, then
  Enter, picks its value too. Nothing is filled in until you pick it. In the
  filter form's list, a long value now stays on one line.

BUG FIXES:

* **A mail server that hangs up during the login is no longer reported as
  refusing the password** ([#621]). The error is now `connection_failed`,
  not `auth_failed`, and says the connection was lost. After such a hang-up,
  `mailctl-api` now keeps a password typed at its prompt; before, it asked
  for the password again. A hang-up by the filter server was already
  reported correctly. Thanks to Vaibhav Lalwani, whose branch gave us the
  idea for this fix.
* **`--like` with `--compare is` or `matches` makes a filter that matches
  the message** ([#680]). It took the bare address or list id, which those
  comparisons never find in a header that also holds a name or angle
  brackets, so `filter add` saved a filter that never fired and `filter
  apply` and `mail search` found nothing. `is` now takes the whole header,
  and `matches` the address or list id between `*` wildcards; `contains`,
  the default, is unchanged. The API's `like` does the same.
  Two related faults are fixed. A header folded over two lines is read as
  one line, so a value taken from it matches. A header holding raw 8-bit
  text no longer stops `mail search` or `filter apply` with an unexpected
  error.
* **Editing a filter that creates its folder no longer stops it doing so**
  ([#679]). `filter add --replace`, the API's `filter.add` with `replace`,
  and the TUI's edit dropped the part that creates the folder
  (`fileinto :create`) without saying so, so mail for a folder that did not
  exist yet was not filed. The filter now goes on creating its folder, and
  the plan says so. If the edit names a different folder, the filter creates
  that one. Where `disabled_extensions` holds `mailbox`, the filter cannot
  create its folder: `filter add` says so if the folder exists, and warns
  that the folder is missing if it does not.
* **The TUI no longer crashes on input that is not valid UTF-8** ([#666]),
  typed or pasted. It drops a byte that is not valid and, outside a paste,
  any keys that arrived with it. It says so once a run, on the row above the
  status line. At the password prompt it clears the field and asks for the
  password again. Attaching tmux again can make the terminal send mouse
  positions in an older format. The TUI now ignores those: they no longer
  crash it, and are not taken as key presses.
* **A TUI that ends on an unexpected error exits 1 and shows nothing you
  typed** ([#666]). It used to exit 0, with a traceback that could show a
  password. It now prints one line naming the kind of error.
* **The TUI needs Textual 8.2.5 or a later 8.2 release** ([#666]). It used
  to allow 8.2.0 to 8.2.4, on which it does not start, and releases after
  8.2, on which the two fixes above might not hold.
* **Connecting to the filter server no longer waits for minutes, blames the
  password for a TLS failure, or gives up on a slow login** ([#690]).
  * mailctl gives up on a filter server address that does not answer after 15
    seconds, as it does for the mail server. It used to wait as long as the
    operating system did, over two minutes on Linux, and the API answered
    nothing else meanwhile.
  * A server that refuses STARTTLS is reported as `tls_failed`, and a
    password typed at the prompt is kept. It was reported as `auth_failed`,
    though no login had been sent, and the password was asked for again. A
    failed TLS handshake with the filter server is now `tls_failed` too, as
    documented; it was `connection_failed`.
  * The filter server now has 30 seconds to answer the login. It had 5, and
    after a wrong password a server may hold back its next answer for longer
    than 5 seconds, so a refused login, and even a correct one, was reported
    as `connection_failed`.
  * A refusal whose text is not UTF-8 is reported as `connection_failed`,
    without the text. It was an unexpected `UnicodeDecodeError`.
* **A folder made, renamed or removed in another mail client shows the next
  time the folders are listed** ([#681]). The API's `folder.list` read the
  folder names once, as it connected, and repeated them until the process
  ended.
  Each `folder.list` now reads the names, the subscriptions and the roles
  from the server, and so does `server.test`. The parameters and the result
  are unchanged. The CLI connects anew for each command, so it was never
  affected.
* **An empty or unreadable password, or one given in the wrong place, is
  handled safely** ([#663]). One of the faults below could show a whole
  password: one given as the name of a password file, an env file or a
  password command.
  * An empty answer to the password prompt was kept, so through the API
    the next request did not ask again and sent an empty login. It is
    still refused as `no_password`, and the next request asks again.
  * A password that cannot be sent as UTF-8, a password command whose first
    line is not UTF-8, and one with an unclosed quote were unexpected
    errors. They are now refused as `credentials_not_utf8`,
    `password_command_not_utf8` and `password_command_invalid` (all new).
    Under `--debug`, a traceback no longer shows any character or byte of a
    password, or of a password file or env file that is not UTF-8.
  * The error no longer names a password file that does not exist or a
    password command that cannot be run, since what was given may be the
    password in the wrong place. Under `--debug`, a missing env file is no
    longer named either. A password file that exists is still named, and
    the codes are unchanged.
  * A prompted password that could not be sent (`credentials_not_ascii`,
    `credentials_not_utf8`) is forgotten, so the API asks again on the next
    request rather than failing every retry.
* **`config test` and `server test` with no terminal no longer name the
  prompt as the password's source** ([#489]). Since [#485] a run with no
  terminal is never asked for a password, yet the two reports still said
  the password would be asked for, from an interactive prompt. With no
  terminal and no password setting they now say `unset`, followed by the
  same `no_password` refusal the run gives; where the account is not
  named yet, the missing setting is still refused first.

* **The TUI's keys work while a message or a filter like it opens, quitting
  included** ([#502]). While mailctl was reading a message, or working out a
  filter like one, every key on that screen did nothing, Escape and quitting
  too, so a mail server that never answered left only killing the terminal.
  Now the status line says what is being waited on, Escape stops waiting and
  asks mailctl to stop the request, and `Ctrl+Q` or `Ctrl+C` quits from any
  screen. Other keys still do nothing until the answer comes.
* **The API no longer words a missing password as the person's refusal**
  ([#497]). Where `credentials.prompt` got no password back, the refusal
  read *the client declined to give a password*, which a person reads as
  something they did. It now reads *no password was supplied for this
  request*. The code is still `password_declined`.
* **A mail server that stops answering no longer leaves a command waiting
  for ever** ([#609]). The mail connection had no timeout. Now mailctl
  gives up when the server sends nothing for 15 seconds while connecting,
  for 60 seconds during a read, or for 300 seconds during a change. A read
  is sent once more on a fresh connection, and fails with its usual code if
  the server goes silent again. A change is never sent again, and its error
  says the change may have reached the server. After a minute without use,
  the connection is checked before a read as well as before a change. That
  check waits 10 seconds at most, so an open TUI or API client recovers
  quickly.
* **The TUI no longer cuts off the list of filters that cannot run**
  ([#503]). It showed eight lines, with no sign that there were more. Now
  Filters marks each such filter in its list, `!` where it can never run and
  `?` where it may not, and the filter shown below the list gives the reason.
  The heading counts the broken filters, and the `!` key goes to the next one.
* **Home and End work in the TUI's message and filter lists** ([#623],
  [#591]). They go to the first and the last one listed, as `g` and `G` do;
  before, they did nothing.
* **Pressing Enter twice quickly in the TUI's password prompt no longer
  closes the TUI with an error** ([#645]). The first Enter closed the
  prompt, and the second tried to close the screen under it too.
* **Each quick key press now scrolls the TUI's screens** ([#652], [#655]).
  Up, Down, PgUp and PgDn pressed faster than the screen was redrawn counted
  as one press, so tapping Down five times could move a message one line.
  Each press now counts, in a message, in the form that adds a filter, and
  on the screen that shows what a filter would change.
* **Closing the TUI while it is still starting no longer ends in an error**
  ([#696]). It could stop with one if mailctl's first reply came after the
  screen had closed. This was seen in the TUI's own tests; quitting with a
  key did not reproduce it.
* **The TUI leaves its full screen when an error stops it while closing**
  ([#696]). Before, the terminal could stay in full-screen mode after the TUI
  had ended.
* **A login the mail server refuses while it reads one message is reported as
  refused, and is sent once** ([#599]). This was wrong only where the
  message's `uidvalidity` was given and the connection was lost as the
  message was read. mailctl logged in again, and where that failed it
  connected once more to check the `uidvalidity`. That sent a refused
  password again, and the last failure hid the first, so a refused login
  could be reported as a server that cannot be reached.
* **`folder rename` no longer sends a refused password once per folder**
  ([#704]). It could happen when the connection dropped just after the rename
  and the server then refused the password. mailctl then logged
  in again for every subscription left to change, and once or twice more to
  read the account back, which could be enough for a server to lock the
  account. Now it stops at the first change that fails because mailctl
  cannot connect or log in. It lists each subscription still to change, with
  the command for it. The filters are updated as before, and any other
  failure still lets the next change go ahead. In the API's result, the new
  `subscriptions_not_attempted` lists the changes that were not tried. The
  errors `rename_interrupted` and `rename_not_activated` now list the
  subscription changes not made, in the message and in
  `fields.subscriptions_not_made`.
* **A command mailctl suggests can be pasted when a name in it needs
  quoting** ([#704]). For a folder named `My Lists`, `folder rename`
  suggested `mailctl folder subscribe INBOX.My Lists`, which fails. The name
  is now quoted, there and in every other suggested command.
* **`server test` stops when the password is refused while it checks the
  saved baseline** ([#704]). It used to go on to the filter server with the
  same password. It now exits 1, where before it exited 0 if the filter
  server took the password.
* **mailctl now says when a folder cannot hold mail because it exists only as
  the parent of others** ([#711]). Creating `Finances/Shops` alone leaves
  `Finances` in the folder list, but no mail can be put in it.
  * `mail move` and `filter apply` into such a folder are refused before
    anything is sent, with the new code `folder_parent_only`, and name the
    command that fixes it. Before, the server refused `filter apply`'s move
    with `[TRYCREATE] Mailbox doesn't exist`.
  * `folder create Finances` now makes it a folder that can hold mail, and
    keeps the folders under it. Before, it said the folder already existed
    and changed nothing.
  * `--create-folder` does the same for `filter add` and `filter apply`.
    Before, `filter apply --create-folder --yes` failed when mail matched.
  * `filter add` without `--create-folder` still saves the filter, and now
    warns that mail it sends there may be lost.
  * `folder subscribe` refuses such a folder with the same code. A command
    asked to read one says it only holds other folders, where before it
    passed on the server's error.
  * **For scripts**, where the folder is one of these:
    * `filter apply` without `--create-folder` exits 1 even when no mail
      matches. Before, it exited 0 until some did.
    * The dry runs of `filter apply` and `folder subscribe` exit 1. Before,
      they exited 0 and showed a plan that could not work.
    * `folder create` makes a change, so it needs `--yes` where there is no
      terminal. Before, it exited 0.
    * `filter apply --keep` is refused as `folder_parent_only`. Before, the
      code was `folder_unopenable`.
    * A plan's `folder`, in `--json` and in the API, has a new
      `parent_only`, which is `true`. The folder's `status` is then the one
      a folder that does not exist would have; before, it was `exists`.
* **A typed folder name finds the folder that can hold mail** ([#591]). With
  a real `INBOX.Finances`, and a top-level `Finances` listed only as the
  parent of `Finances.2026`, `Finances` named the second: a move there was
  refused, and a search failed. Now it names `INBOX.Finances`. `folder
  create`, `folder rename`, `folder unsubscribe`, and `--create-folder` can
  act on either, so they still take the name as listed; all but `folder
  unsubscribe` warn that the other folder is there.
* **A new folder goes under the parent you name, wherever that parent is**
  ([#591]). `Lists/New` made a second, top-level `Lists` where the real one
  is `INBOX.Lists`. On a server that puts new folders under `INBOX`, a new
  folder under a top-level parent went under `INBOX` instead.
* **`folder rename` renames a folder that only holds other folders**
  ([#591]). It failed with the mail server's error, because mailctl asked
  for the folder's message count and such a folder has none.
* **A path that cannot be one is refused with a code** ([#591]). A path that
  names the home directory of a user who does not exist, such as
  `~nobody-here/pw`, or that holds a NUL character, ended as `unexpected
  RuntimeError` or `unexpected ValueError` with no code, and stopped
  `mailctl config test` from reporting anything. The message now says what is
  wrong with it.
  * **For scripts**, the code is the one the same setting already had:
    `password_file_unreadable`, `env_file_unreadable`, `backup_unreadable`,
    `file_unwritable`, or, for `backup_dir` and `MAILCTL_BACKUP_ROOT`,
    `setting_invalid`. A password command that holds a NUL character is
    `password_command_invalid`. The exit status is still 1.
* **The TUI says when a filter deletes mail for good** ([#529]). A filter
  with "Delete it" ticked destroys each new message it matches, with no copy
  in Trash, and nothing said so. The form, the review, the list and the
  filter itself now say "for good", and saving one takes a capital `Y`. One
  that also keeps the mail in the inbox loses none, so `y` saves it, as it
  does any other filter. Enter now saves too, when there is nothing to check
  first.

NOTES:

* **For scripts: some failures have a different error code**, because the
  old one did not name the real failure. Check any script or API client that
  acts on one of the old codes.
  * The mail server hangs up during the login ([#621]): `connection_failed`,
    was `auth_failed`.
  * The filter server refuses STARTTLS ([#690]): `tls_failed`, was
    `auth_failed`.
  * The TLS handshake with the filter server fails ([#690]): `tls_failed`,
    was `connection_failed`.
  * The filter server takes between 5 and 30 seconds to refuse the login
    ([#690]): `auth_failed`, was `connection_failed`.
  * The folder named exists only as the parent of others ([#711]):
    `folder_parent_only`. It was `folder_unopenable` from `filter apply
    --keep`, `move_failed` from `filter apply` without `--keep`, and
    `subscription_failed` from `folder subscribe`.
* **The terminal UI in this release is version 0.2.0** ([#742]). Help, About
  and `mailctl-tui --version` now say so.
* **mailctl no longer logs in to a filter server with DIGEST-MD5** ([#693]).
  sievelib dropped it in 1.6.0. A filter server that offers nothing else is
  reported as `auth_failed`. MXroute is not affected: it offers PLAIN, which
  mailctl uses.
* **Documentation only; no change to the tool. The README and
  docs/MAIL-READER-REQUIREMENTS.md say what mailctl is for now** ([#499]).
  Replying, from the mailbox's own address or from the one a message was
  sent to, is planned, with writing a new message, saving a draft, and
  adding a signature; forwarding one message, attaching a file to a
  message you send, an address book, and saving or opening an attachment
  come later. None of it is built: mailctl sends no mail yet, and an
  attachment is named, never saved or opened. The requirements list marks
  these `[planned]`, a new mark, where they were `[out]`. Read receipts
  and syncing the address book with a server stay `[out]`.
* **The image's name and its three tags join the v1 promise** ([#498]).
  RELEASING.md's *What v1 promises* now holds `ghcr.io/harleypig/mailctl`,
  and what each tag names: `X.Y.Z` never moves, `X.Y` is the newest
  release of its minor line, and `latest` the highest release.
* **docs/CI.md says what CI runs** ([#489]): each workflow, its jobs and
  what starts them, the two checks a merge needs, how each time limit was
  set, and what gates a published image.
* **docs/CI.md ends with a generated description of the workflows**
  ([#579]): what starts each one, the checks it reports, and its jobs'
  order, conditions and matrices, generated from the workflow files
  beside the hand-written sections, which are unchanged.
* **The container tier has a mail submission server** ([#530]). Tests
  only; no change to the tool. Postfix runs beside the tier's Dovecot,
  taking mail on 587 (STARTTLS) and 465 (TLS) from a login checked by
  that Dovecot and delivering into it, so the send code still to come
  is tested against a real server first. A login sends only as itself,
  except on a domain whose Alias Sending setting is on, where it may send
  as any address on its own domain; that imitates the switch MXroute
  documents, not yet checked against MXroute itself. Nothing is sent off
  the container: any other recipient is refused.

## 1.1.0

FEATURES:

* **The Docker image is published, as `ghcr.io/harleypig/mailctl`**
  ([#472], [ADR 0010][adr10]). `docker pull ghcr.io/harleypig/mailctl`
  gets the command line, the API, and the terminal UI in one image, for
  `linux/amd64` and `linux/arm64`; the first word after the image name
  picks which one runs. 1.1.0 is the first release published. Each
  release is tagged with its version (`1.1.0`), its minor line (`1.1`),
  and `latest`, and only once it is built from a commit on `master` whose
  tests passed and has run and printed that version on both platforms
  ([#489]). [RELEASING.md](RELEASING.md) says what a tag publishes and
  how to check it.
* **`mailctl config test` checks that a configuration works** ([#440]).
  It runs the same checks as `server test` and prints only the settings
  and where each came from, the mail server's section, and one line
  saying whether the filter server connected or failed. It prints no
  notes, and exits as `server test` does, so a script can rely on it. The
  API offers it as `config.test`: `server.test`'s settings and mail
  parts, and `rules` with `connected` true. A filter server that cannot
  connect is an error there, coded as `server.test`'s is.

ENHANCEMENTS:

* **A password prompt that gets no input says so** ([#466]). Ctrl-D at
  the prompt is refused as "the password prompt got no input (end of
  input)" rather than as if no password source were set; the code
  stays `no_password`, and its `fields` carry `prompt_ended` true. A
  refused command line's usage block now leaves out the connection
  options, as each command's `--help` already does; they still parse.

* **`server test` prints the mail server first and the filter server
  last** ([#439]). The settings come first, then the mail server's
  section, the baseline line, and the filter server's section. The
  closing notes sit under one `Note:` heading, one item each, and they
  and the long line on `FILTER=SIEVE` wrap to the terminal's width. The
  layout is for a person; the exit status is unchanged.
* **`server test` wraps its two last long lines, and words its notes
  more cleanly** ([#455]). The `Servers:` line and the line on the
  active filter set wrap to the terminal's width as the notes do. Each
  note now starts with a capital. mailctl now spells the provider
  "MXroute" everywhere it prints the name -- the notes, the refusals of
  `redirect` and `vacation`, the login and connection advice, and the
  `--host` help -- and in its comments, `.env.example`, and ICEBOX.md,
  as docs/ already does.
* **Each command's help leads with its own options** ([#458]). The
  connection options -- the server, the account, and its password -- are
  one line on each command's page, pointing at `mailctl help connection`,
  which lists them all; every one is still taken where it was. The
  `--imap-host`, `--imap-port`, `--sieve-port`, and `--sieve-tls` options
  are described there for the first time. `config` and `folder list` say
  what they do, `mail search` leads with what it finds, `mail senders`
  drops a line about how it reads, and `--since` and `filter add
  --filter` name `filter add` and `mail search` in full. The `Folder:`
  line of `config test` and `server test` no longer names commands by
  their old names.

BUG FIXES:

* **A first run with nothing set asks for `host`, not `imap_host`**
  ([#457]). With neither set, the refusal names `host`, the setting the
  README asks for; `imap_host` only overrides it for mail. The code is
  still `missing_settings`. `config test` and `server test` now name the
  missing settings before asking for a password, rather than after, and
  a password prompt whose input ends is refused as `no_password` rather
  than failing with an unexpected `EOFError`.
* **With no terminal, mailctl no longer asks for the password** ([#485]).
  A run under cron, a systemd timer, or a plain `docker run`, with no
  password setting, used to fall back to a prompt on stderr: Python's
  warning that the input may be echoed, then `Password for …:`. The
  error, or under `--json` its JSON line, then started on the prompt's
  line. It is now refused as `no_password` at once, the error alone on
  stderr, and its `fields` carry no `prompt_ended`, since nothing was
  asked. With a terminal, mailctl asks as before, even with a
  `--filter -` document on stdin. The exit status is unchanged.

NOTES:

* **The README is short, and the rest of it is under `docs/`.** The README
  keeps what mailctl is, how to install it, a first example, and pointers;
  [docs/README.md][docs-index] is the index. Each former README section is
  a page of its own, unchanged but for its links: configuration, usage,
  safety, output for scripts, the API, the terminal UI, Docker, MXroute
  specifics, and known limits. No change to the tool.
* **The README reads for someone deciding whether to use mailctl**
  ([#456]). It says MXroute works today and other providers can be
  added, keeps *Why this exists* to what mailctl is for, checks the
  install with `mailctl --version`, says where to find `host`, and starts
  the quick start with `mailctl config test`. The filter examples sit
  under their own heading, after the pointer to docs/VERIFYING.md.
* **docs/CONFIGURATION.md leads with `config.toml`** ([#445]), as the
  README does, with the env file after it, and names commands as `filter
  add` and `filter apply`. It, docs/USAGE.md, and config.toml.example
  point at `config test` to check where settings came from, and
  docs/API.md lists `config.test`.
* **The repository carries the MIT license text** ([#432]). `LICENSE` at
  the root holds it, and the README links to it.
* **docs/VERIFYING.md starts with `mailctl config test`** ([#463]), then
  `server test` as the full report. It and docs/SAFETY.md name commands
  by their groups (`filter add`, `mail search`), as `mailctl help` lists
  them. The MXroute record names `server test` where it said `test`
  ([#433]).
* **docs/CONFIGURATION.md lists the connection options** ([#465]) and
  points at `mailctl help connection`, the page each command's help
  folds them into.
* **The README, docs/TUI.md, and docs/DOCKER.md say how to uninstall**
  ([#482]): `pipx uninstall mailctl` or `uv tool uninstall mailctl` for
  mailctl, `uv tool uninstall mailctl-tui` for the TUI, and `docker image
  rm ghcr.io/harleypig/mailctl` for the image. The README says what stays
  behind: the config directory with its backups and baselines, and any
  password or env file.
* **The README installs mailctl from the published image** ([#442]). Its
  *Installation* pulls the image, and gives a `mailctl` shell function
  that runs it with the config directory and a password file, so the
  quick start's commands, `mailctl tui`, and the API all start from the
  image. *Configuration* puts the password in a file the image can read.
  Installing from a copy of the repository with `pipx` or `uv`, and
  uninstalling it, moved to *Contributing*.
* **docs/DOCKER.md starts from pulling the image** ([#473]), and says
  what its tags are. Every example runs `ghcr.io/harleypig/mailctl`;
  building it with `make image`, as `mailctl:dev`, is a section of its
  own, for development.
* **The README's opening is a short list** ([#436], [#453]). It names
  the command line, the terminal UI, and the API, and says the API is
  there so other programs, such as a desktop or web app, can be built on
  it. It no longer says a filter mailctl writes shows in webmail, since one
  need not.

## 1.0.1

BUG FIXES:

* **A connection lost in the middle of a command now fails with a code**
  ([#402]). A socket reset during any IMAP or ManageSieve command after
  login printed `unexpected ConnectionResetError` with no code, and the
  API answered `-32603`. Each command now fails with its own code, as
  `search_failed` for a search. A read is still sent once more on a
  fresh connection and a write is never sent again. Three
  codes are new, for where an existing one would name the wrong
  condition: `folder_select_failed` (opening a folder),
  `filterset_check_failed` (the server checking a filter set; nothing was
  uploaded), and `server_identity_failed` (reading the mail server's
  identity). See [docs/ERROR-CODES.md][codes].
* **The API keeps serving when an error's fields cannot be sent**
  ([#407]). An error whose `fields` held a value the API never writes, a
  credential above all, stopped it answering that request and every one
  after it. Such an error is now answered with its code and message and
  `fields` empty, and serving goes on. No error mailctl raises today
  reaches this.
* **The terminal UI ignores the search screen's keys while a message
  opens** ([#401]). After Enter on a message, Escape went back to the
  filter list before the message opened, and Enter on the list or in a
  search field sent a second request. Both now do nothing, and Escape
  leaves the footer, until the message arrives or is refused.

NOTES:

* **docs/VERIFYING.md says when `filter add` prints `(no change)`**
  ([#404]). Step 4 said it meant the filter already existed or the
  criteria matched nothing; neither prints it. It is printed only with
  `--replace`, onto a filter already stored exactly as asked. No change
  to the tool.
* **The live gate's docstring says which errors it turns into a skip**
  ([#403]). It catches mailctl's own errors and nothing else; any other
  error fails the test in setup. Two offline tests pin this. No change to
  the tool.
* **Four more write paths have run on a real MXroute account** ([#388]).
  New live write tests cover `filter apply` moving mail, `folder create`,
  `filter remove`, and `filterset restore`. On 2026-11-01 each passed
  against the maintainer's account, as did the `filter add` smoke test,
  and their guards left the account as it was. The smoke test now reads
  its account from `MAILCTL_LIVE_ENV_FILE` too, which it used to ignore.
  Flagging and discarding mail have still not run on a real account;
  [docs/VERIFYING.md](docs/VERIFYING.md) says which steps are still close
  to a first run. No change to the tool.

## 1.0.0

BREAKING CHANGES:

* **No option is taken by a prefix of its name** ([#352]). An
  unambiguous prefix used to be accepted, so `--jso` was taken as
  `--json`. Now an option must be given whole, on `mailctl` and
  `mailctl-api`, and a prefix is refused with exit status 2. So a command
  line that works today keeps its meaning when an option sharing its
  prefix is added.
* **`try_setting` and `check_settings` are no longer error codes**
  ([#352]). A connection failure is `connection_failed`, and a TLS failure
  `tls_failed`, on both servers; a ManageSieve TLS failure used to be
  `try_setting`. The provider's advice is now `fields.advice` on the API,
  under the same two names. What the command line prints is unchanged.

FEATURES:

* **An API, for a program in any language to drive mailctl** ([#258]).
  `mailctl-api` (or `python -m mailctl.api`), started with the settings
  `mailctl` takes, speaks JSON-RPC 2.0 over its standard input and output,
  one message per line, so a terminal or web front-end need not be written
  in Python. This first slice offers listing filters, searching and
  viewing mail, and adding a filter: a plan is returned with an id and
  carried out only when that id is sent back, once, after a fresh read
  confirms the filter set has not changed. Results are the documents
  `--json` prints. The steps of a change and any server alert arrive as
  notifications, and where no password is configured the API asks the
  program for it rather than taking one in a request. `--password` is not
  among its settings. `mail.search` lists every match where `limit` is
  null, and 20 where it is not given ([#303]).
* **A terminal UI, `mailctl-tui`, the API's first client** ([#259]).
  A package of its own, in `clients/tui/`, installed beside mailctl with
  `uv tool install ./clients/tui`. It starts `mailctl-api` and shows the
  filters in the active filter set, in the order they run, with the ones
  that cannot fire where they are; `r` reads them again. An alert from the
  mail server is shown as it arrives, and where no password is configured
  the TUI asks for it in a masked field and keeps no copy. It takes
  mailctl's settings, passing any argument it does not know to
  `mailctl-api`, and `--api COMMAND` starts another command in its place.
  Each filter is listed with what it does, and from the list `s` searches
  a folder, Enter reads a message without marking it read, and `a` makes
  a filter for mail like it: the criteria are filled in from the message
  by mailctl, the form offers only what the provider declares, `Ctrl+S`
  shows the plan and its diff, and `y` saves it, backing the filter set up
  first and saying where, while Escape discards the plan. The mail
  already delivered is left alone.
* **The API offers every command** ([#279]). Each command of the
  command line is now a method named by its path, `filter.apply` for
  `filter apply`, and each that changes something is a `.plan` and an
  `.execute`: the rest of the `filter` group, the `filterset` and
  `folder` groups, `mail.mark` and `mail.senders`, `server.test`,
  `server.probe`, the three `server.baseline` commands, and
  `config.migrate`. `help` is left out, since it describes the command
  line's own options. A plan's document is what `--dry-run --json`
  prints; `server.test`, which the command line lays out for a person,
  gets a document of its own, and the `server baseline save` and `config
  migrate` plans are the API's own. `filterset.backup` is one method,
  since nothing on the server changes. An execute refused for its
  parameters keeps its plan, and one whose plan changes nothing is
  refused with `nothing_to_change`, sending nothing, except
  `filter.add.execute`, which carries it out as `filter add` does. The
  API expands nothing in a path a client sends. `config.migrate`'s
  result carries `restart: true`, since what moves is read only by a
  process started afterwards. The README's *API* section lists every
  method, its parameters, and its result.
* **The API can cancel a request** ([#280]). A client sends
  `$/cancelRequest` with the request's id, as in the Language Server
  Protocol, and the request stops before its next exchange with the
  server, answered with `-32800` and `data.written: false`, plus the
  path of any backup it had written. A request that has sent a write is
  never stopped, since the write may have landed, and is answered as
  usual. A cancel names only a request sent before it, in hand or still
  waiting its turn, and any other id is ignored. Cancelling a request
  that waits for the password ends the wait, and the next request asks
  again.

* **The Docker image runs the API and the terminal UI too** ([#347]).
  The first word picks what runs: `api` starts `mailctl-api`, `tui`
  starts `mailctl-tui`, and anything else goes to `mailctl` as before;
  neither word is a mailctl command. Every guard holds for all three: the
  config directory must be a mount, root is refused, and a backup outside
  the mount is refused. The terminal UI needs `docker run -it`, and is
  refused without a terminal; it starts the API inside the same container,
  and its `--api` option is refused there. README › Install › *In Docker*
  gives the commands.

ENHANCEMENTS:

* **`--env-file` and `--provider` may come before the command** ([#243]).
  `mailctl --env-file .env filterset backup` was refused, because only the
  command took either option; now both places do. Given on both sides, the
  later one wins. Before the command, `--env-file` needs its PATH, since a
  bare `--env-file` there would read the command's name as the file; that
  is refused with exit status 2, naming the word as a command, not a file.
  `config migrate` reads no settings, so it refuses either option rather
  than ignore it.
* **`--env-file` and `--provider` may come between a group and its
  action** ([#265]). `mailctl filter --provider mxroute list` was refused,
  though `--verbose` was taken there; now these two are as well, at every
  level of a group, as in `mailctl server baseline --env-file .env save`.
  The rules are those before the command: the later one wins, and a bare
  `--env-file` just before the action is refused with exit status 2,
  naming the action as a command, not a file.
* **The API names what the rename from `mxfilter` left behind**
  ([#307]). `initialize`'s result gains `old_name`, telling a client what
  the command line warns about on stderr: each old `MXROUTE_*` setting
  set without its `MAILCTL_*` name, with the new name and where it was
  found, and the old config directory while it exists and the new one
  does not, pointing at `config migrate`. It sends names and places only;
  no old value is read, so none is sent. With nothing left behind,
  `settings` is `[]` and `config_dir` is `null`.
* **`filter list --json` says what each filter does in the same words
  for every provider** ([#259]). Each filter gains `steps`, one per
  action, as `{"kind", "argument", "creates"}`, with `kind` one of
  `file`, `discard`, `flag`, `unflag`, `keep`, `stop`, and `other`; the
  API's `filter.list` returns the same. `actions`, the host's own names,
  is unchanged. In a listing `argument` is `null` except for `other`,
  where it is the action's name, and `creates` is `false`, since a
  filter is read back by its action names alone.
* **The API's `mail.search` can take its criteria from a message**
  ([#259]). `like: {"uid", "uidvalidity"?}` does what `mail search
  --like` does, merged with `filter` the same way, and `build_filter:
  true` returns the filter document `filter.add.plan` takes instead of
  a listing, saving nothing. A renumbered folder is refused with
  `uidvalidity_changed`, nothing to build a filter from with
  `no_criteria`, and the combinations `mail search` refuses with
  `-32602`.
* **Every refusal from the work a command does carries a `code`**
  ([#331]), with the fields a client needs, so a script or an API client
  can tell each one apart without reading the message; the README's
  *API* section lists the main ones. What the command line prints is
  unchanged, but `mail mark`'s and `server baseline show`'s `--json`
  failure lines now carry theirs, `no_such_message` and `no_baseline`.
  The API's `nothing_to_change` and `subscribe_needs_create` are now the
  command line's too, and an unknown kind in `filter.optimize.plan`'s
  `skip` is refused with `unknown_kind`.
* **`folder rename`'s read-back names the command that fixes a failed
  check** ([#331], [#332]), as `'<command>' fixes it`: `folder rename
  OLD NEW` where the old folder is still there and the new one is not,
  `folder subscribe NEW` or `folder unsubscribe OLD` for a subscription
  left wrong, and `folder rename NEW OLD` where a filter still files into
  the old name.
* **`folder rename`'s read-back covers every check it can fail**
  ([#350]). Each folder under the renamed one that was subscribed and is
  not now is a failed check of its own, naming `folder subscribe` with
  that folder, as the folder itself already was; the read-back used to
  report them together, naming none. Where the rename never happened,
  every folder and subscription check offers the rename again, since that
  carries the subscriptions, rather than a subscribe of a folder that does
  not exist. Where mailctl has no fix, such as an old name still there
  beside the new one or messages lost, the check says so.
* **`mail view` and `mail search --like` code a UID the folder does not
  hold** ([#341]). Their `--json` failure lines now carry
  `no_such_message`, with the folder and the UID, as `mail mark`'s do, and
  the API's `mail.view` and `mail.search` `like` refuse it the same way.
  The API's `like` refuses a UID below 1 with `uid_below_one`, as
  `mail.view` does, where it answered `-32602`.
* **Every refusal carries a `code`, the command line's own included**
  ([#352]). A bad setting, password file, env file, or `config.toml`, a
  criterion or filter document that cannot be read, and a failure talking
  to a server had none; each now has one. New codes include
  `server_capability_missing`, with the capability in `fields`, for a
  server that does not advertise what a request needs, and
  `setting_not_read` for a setting the provider has no use for. A file
  that is not UTF-8 is `password_file_not_utf8`, `env_file_not_utf8`,
  `filter_file_not_utf8`, or `filterset_not_utf8`. A bad `--imap-port`,
  `--sieve-port`, or `--sieve-tls` is `setting_invalid`, as the same value
  from a file is. Only an interrupted run and an unexpected failure carry
  no code. [docs/ERROR-CODES.md][codes] lists every code.
* **Under `--json`, a rejected command line ends with a coded JSON line**
  ([#352]). Exit status 2 printed the usage and the reason as text and
  nothing a script could read. The text is unchanged, and one line
  follows it, the last on stderr, as for exit status 1: mostly
  `invalid_arguments`, or `gone_command` and `gone_option` for an old
  name. `--json` counts on either side of the bad word, as long as it
  comes before any `--`.
* **`mailctl-api` answers `initialize` when its own arguments are bad**
  ([#352]). It exited with status 2, and the client saw only the end of
  its output. Now it says why on stderr and keeps serving: `initialize`
  is refused with the coded refusal, and every other method with
  `not_initialized`, until `shutdown`.
* **The CLI's `--json` failure line carries the error's `fields`**
  ([#374]). The line was `{"version", "error": {"message", "code"}}`,
  and the values a refusal carries reached only an API client. Now it
  holds `fields` too, built as the API's error `data` is, so
  `MAILCTL_IMAP_PORT=many mailctl folder list --json` ends with
  `"fields": {"setting": "imap_port"}`. A refusal with no fields prints
  the line as before. This holds for a command line rejected with exit
  status 2 as well.
* **Three failures carry a code of their own** ([#376], [#377],
  [#378]). A socket error while IMAP lists the folders after login is
  `folder_list_failed`; it escaped with no code. A ManageSieve server
  that does not offer STARTTLS, under the `starttls` TLS mode, is
  `starttls_not_offered`, refused before anything is sent and with the
  advice to try `--sieve-tls ssl`; it was `connection_failed`. And a
  password prompt that ends because the API holds 64 messages not yet
  served is `prompt_input_full`, with `fields.limit`; it was
  `password_declined`.

BUG FIXES:

* **A mistyped password option no longer prints the password** ([#364]).
  A password after a misspelt option, as in `--pasword VALUE`, or given
  to a command that does not take one, as in `config migrate --password
  VALUE`, was quoted back in the error, on stderr. So was the value of an
  invalid choice or of an option that takes none. The error now names a
  long option up to its `=`, and a short one only when it stands alone,
  and counts the other words: `unrecognized arguments: --pasword and 1
  other word`. A word straight after an option, or after `--`, is never
  named, since it may be that option's value. An error of a shape mailctl
  does not know reads `the command line was refused`. This holds for the
  error line, the `--json` line, and `mailctl-api`'s stderr and its answer
  to `initialize`. The exit status is still 2.
* **A connection that fails to open is closed at once** ([#349],
  [#362]). A refused login, a cancelled password prompt, a refused
  STARTTLS, or a failure reading the folders after login left the
  connection open until the process ended, which in a long-running API
  client could be hours. An IMAP connection that never logged in is now
  shut down; one that did is logged out first, and its socket is shut
  down even when the logout fails. A ManageSieve connection is closed on
  any failure before login, and after the logout on an ordinary close.
  The error raised is the original one, with its code.

* **Two backups of one filter set taken in the same second no longer
  overwrite each other** ([#330]). A backup was named to the second, so a
  second backup in that second replaced the first, and the copy taken
  before the first change was lost. Backups are now named to the
  millisecond, `<name>-<YYYYmmddTHHMMSS.mmmZ>.sieve`, and a backup never
  replaces a file: where the name mailctl chose is taken, the next free
  one, `-2`, `-3`, and so on, is used. **`filterset backup --output
  FILE` naming a file that exists is now refused**, exit status 1, and
  the file is left as it was; it was replaced without a word.
* **`filterset restore` no longer reads the password back as a backup**
  ([#279]). Given a password file, or the env file in use, as its FILE,
  `filterset restore` read it and showed its contents as the diff. Such a
  file is now refused before it is opened, links followed, coded
  `credential_file`, on the command line and the API alike.
* **`config migrate` keeps a `config.toml` path as it was written**
  ([#279]). A `password_file` or `backup_dir` naming the old directory as
  `~/...` or through a variable was rewritten as the expanded path, which
  could write a variable's value into the file. Now only the old
  directory's own name is changed, and a path that reaches the old
  directory through a variable, which cannot be rewritten without
  expanding it, is refused with `migration_reference_unrewritable` before
  anything moves. A plan the two directories no longer match is refused
  with `migration_changed`, also before anything moves.
* **`server baseline save` no longer writes over a save made after it
  planned** ([#279]). The file carries every account's part, so writing
  over a save made in between lost that one. It is now refused with
  `baseline_changed`, writing nothing.
* **`filterset backup --dry-run` no longer promises a file the real run
  refuses** ([#331]). With `--output FILE` naming a file that exists,
  the dry run showed it as the file it would write; it is now refused
  with `backup_exists`, as the real run is.
* **`folder rename` no longer moves a folder after the filter set
  changed, when no filter needed repointing** ([#332]). With no filter
  filing into the folder, it renamed without reading the filter set
  again, so a filter added in between that files into the old name was
  left pointing at a folder that no longer existed. It now reads the
  filter set and which one is active again before renaming, and on any
  difference refuses with `filterset_changed`, touching nothing.
* **A password command no longer reads mailctl's standard input**
  ([#280]). It inherited it, so under the API, where standard input is
  the client's pipe, a command that read it could take the client's
  requests. It now runs with nothing on its input, on the command line
  and the API alike.

* **A password with a character outside ASCII no longer shows part of
  itself** ([#258]). IMAP's login sends ASCII only, and the error it
  raised named the character it could not send, which mailctl printed as
  an unexpected failure. It is now refused before anything is sent,
  saying the password holds such a character and quoting none of it. An
  unexpected failure is now reported by its type alone; `--debug` still
  shows the traceback.

* **`mail mark` reads a long list of messages a page at a time** ([#261]).
  Given many UIDs, `mail mark` read all their flags in one request, which
  could make a command longer than an IMAP server is asked to accept.
  It now reads them 250 at a time, as listing and `mail senders` already
  did. What it marks, and what it prints, are unchanged.

* **A filter matching any of several values now keeps one ending in `\"`
  whole under sievelib 1.5** ([#242]). With sievelib 1.5 installed,
  mailctl dropped that value's closing quote whenever it wrote the filter
  set, so what it wrote no longer parsed. A merge by `filter optimize`
  could build such a filter, and any change to a filter set already
  holding one wrote it again, `filter disable` included. Under sievelib 1.6
  nothing was wrong, and nothing changes.
* **A filter set changed after a change was planned is no longer
  overwritten** ([#257]). Every command that changes a filter set
  (`filter add`, `filter remove`, `filter move`, `filter enable`, `filter
  disable`, `filter rename`, `filter optimize`, `folder rename`, and
  `filterset restore`) read it once, showed
  what it would change, and then uploaded its result. Anything changed in
  between -- in the webmail's filter page, by another mailctl run, or by
  another client -- was overwritten, and the backup held the earlier copy,
  not what was lost. Each now reads the filter set again just before
  uploading and stops if it differs at all, sending nothing and naming
  `mailctl filterset show` to see it; run the command again to plan
  against what is there now.
* **A switch of the active filter set after a change was planned is no
  longer undone** ([#308]). The check above compared only the filter
  set being changed. A change planned against the filter set that was
  active made it active again on upload, so a switch made in between by
  another client was silently reversed; and a change planned for a filter
  set that was not active went live if another client had activated it
  meanwhile. Every command that changes a filter set now also stops when
  the active filter set differs from the one the plan was made against,
  sending nothing, backing nothing up, and keeping the switch, and names
  `mailctl filterset list` to see which is active. The refusal is the
  same `filterset_changed` as above.
* **The API no longer keeps every plan, or reads without limit, for the
  life of the process** ([#346]). Only the newest 32 plans wait; making
  another drops the oldest, whose id is then refused with `plan_unknown`,
  as a used one is. A client that made plans and never executed or
  discarded them grew the table for as long as the API ran. The API reads
  at most 64 messages ahead of the one it is serving, so a cancel sent
  behind 64 others is seen only once some are answered, and a password
  prompt with 64 messages waiting and no answer among them is refused
  with `prompt_input_full` ([#378]). The reader stops when the API does.
* **A refused `--provider` or `--env-file` value is no longer quoted**
  ([#373]). An unknown provider was refused as `provider: 'VALUE' is not
  a known provider`, and an env file that could not be read named its
  path, so a password typed there by mistake reached stderr and the
  `--json` line. Neither names the value now, on the command line or in
  `mailctl-api`'s answer to `initialize`. The codes are unchanged.
* **The terminal UI ignores the message screen's keys while it fills in
  a filter** ([#381]). After `a` on a message, a second `a` cancelled
  the request and sent another, and Escape went back to the search
  screen just before the form opened over it. Both keys now do nothing,
  and leave the footer, until the answer arrives.
* **The Docker image's user can write nothing on the image's own
  filesystem** ([#383]). Debian leaves `/run/lock` (and `/var/lock`)
  writable by anyone, so it was a second place a backup could be written
  and then lost with the container. It is now `0755`, as `/tmp` and
  `/var/tmp` already were. `MAILCTL_BACKUP_ROOT` is still the guard.

NOTES:

* **What v1.0.0 promises is written down** ([#282]). RELEASING.md ›
  *What v1 promises* lists what stays as it is for every 1.x release (the
  command paths and options, exit statuses, the `--json` and versioned
  documents, error codes, settings, backups, the safety behaviour, the
  API at protocol version 1, and how the Docker image is run), what may
  be added, and what is free to change. A break after v1 waits for 2.0.0
  and is a clean break, with no aliases. The promise holds from this
  release on.
* **The root test suite no longer warns about pytest-asyncio** ([#351]).
  With the TUI's test tools installed into the same `.venv`, every
  `pytest` run warned that pytest-asyncio's loop scope was unset. The root
  suite has no async test, so it now blocks that plugin; the TUI's own
  suite still uses it.
* **A filter has been saved on a real MXroute account** ([#283]). The
  live write smoke test ran `mailctl filter add` against the maintainer's
  account on 2026-10-31 and passed, and its guards put the filter set back
  as it was. Nothing that moves, flags, or discards mail has run on a real
  account yet; [docs/VERIFYING.md](docs/VERIFYING.md) says which steps are
  still a first run.
* **The README's Docker commands add `--security-opt
  no-new-privileges`** ([#384]), so nothing in the container can gain
  privileges it did not start with. docs/VERIFYING.md's steps 4 and 5
  now quote what mailctl prints today ([#379]).
* **The live tests can read their account from an env file** ([#380]).
  `make testlive MAILCTL_LIVE_ENV_FILE=PATH` reads it as `--env-file`
  would, mode check included, and exports nothing; the account no longer
  has to be in the environment first. No change to the tool.
* **A test keeps docs/ERROR-CODES.md in step with the codes raised**
  ([#375]). It fails if the package raises a code the catalogue does not
  list, or the catalogue lists one nothing raises. No change to the tool.

## 0.12.0

FEATURES:

* **mailctl can run from a Docker image you build yourself** ([#27]). A
  `Dockerfile` at the top of the checkout builds it: `make image`, or
  `docker build -t mailctl:dev .`. Nothing is published to a registry.
  Run it with `--user "$(id -u):$(id -g)"`, your config directory mounted
  at `/config/mailctl`, and your password in a read-only file named by
  `MAILCTL_PASSWORD_FILE`; README › Install › *In Docker* gives the whole
  command. Because every change to a filter set writes a backup first, the
  image refuses with exit status 2 any command other than `--help`,
  `--version`, and `help` when `/config/mailctl` is not a mount or when it
  is run as root, so a backup is never lost with the container. A checkout
  installs and runs exactly as before.

ENHANCEMENTS:

* **sievelib 1.6 is supported, and the bound is back to `sievelib>=1.5.0,<2`**
  ([#232]). sievelib 1.6.0 rewrote every line ending of a script it sent to
  CRLF, which would have broken `filterset restore` putting back the server's
  exact bytes and `filter rename` changing no byte but the name, so for a
  while mailctl held sievelib below 1.6. mailctl now sends a script exactly as
  it is under either version. A filter set's name is escaped the same way by
  every command, so a name holding `"` or `\` means the same filter set to all
  of them, and a name with a line break or a NUL in it is refused before
  anything is sent. A `--body` filter is now written as `body :contains :text
  "merged"` rather than with the value in brackets, the same form header tests
  already take; it matches the same mail, so the first upload after this
  release shows that line changed.

BUG FIXES:

* **A non-editable install now includes the whole package** ([#229]).
  `uv pip install .`, `uv tool install .` and `pipx install .` installed
  only the top-level `mailctl` package, so `mailctl` failed at once with
  `No module named 'mailctl.providers'`; every subpackage is now found
  and installed. The Docker image installs mailctl normally rather than
  editable.
* **The Docker image's guard on where backups go now holds for every
  source** ([#230]). It checked only `--backup-dir` and
  `MAILCTL_BACKUP_DIR`, so a `backup_dir` in `config.toml` or an env file
  could point at `/dev/shm`, and the backup was lost with the container.
  mailctl now refuses itself, before it connects, any backup outside the
  directory named by the new `MAILCTL_BACKUP_ROOT`, whether the location
  comes from a flag, an env file, the environment, `config.toml`, or
  `filterset backup --output`. The path is resolved first, so `..` and
  symlinks cannot lead out. The root is read from the environment only,
  so none of those sources can lift it. The image sets it to
  `/config/mailctl`, and its entrypoint no longer parses the command line.
  Outside the image nothing changes unless you set it.
* **An attachment named twice, in two different ways, shows no name on
  every Python version** ([#231]). Some messages give an attachment's name
  both whole and split into numbered parts, and no standard says which
  one wins. `mail view` showed no name for these on Python 3.11 and 3.12
  but one of the two names on 3.13 and later, and guessed a name for some
  of these messages even on 3.11. It now shows such an attachment with no
  name, whichever Python runs it.

NOTES:

* **mailctl is tested on Python 3.11, 3.12, 3.13, and 3.14** ([#231]).
  Every pull request now runs the test suite on all four, where only 3.12
  was tested before.
* **Whether subscribing to a folder shows it is now something a provider
  declares** ([#39]). `mxroute` declares it, so nothing changes for
  MXroute: `folder subscribe`, `folder unsubscribe`, and `--no-subscribe`
  work as before, and `folder list` and `server test` still mark a folder
  that webmail will not show. A provider whose own client shows every
  folder regardless would offer none of these, and would not subscribe
  the folders mailctl creates.

## 0.11.0

BREAKING CHANGES:

* **The commands are grouped by what they act on, noun first: `mailctl
  <group> <action>`** ([#219]). `mailctl filter add` replaces `mailctl
  add`, `mailctl mail search` replaces `mailctl search`, and so on for
  every command; each takes the same flags and does the same thing as
  before under its new name. The top-level help lists the groups — `mail`,
  `folder`, `filter`, `filterset`, `server`, `config` — and each group's
  help lists its commands; `mailctl help GROUP [ACTION]` prints the same as
  `--help` there. `filterset` is offered only where the provider stores
  several sets of filters, as `mxroute` does. The old names are a clean
  break, with no aliases: each is refused with exit status 2 and a message
  naming the command it is now, such as `'rules' is now 'mailctl filter
  list'`; `from-message` and `messages`, gone since 0.9.0, now point at
  `filter add --like` and `mail search` the same way. A `--dry-run --json`
  plan's `command` is the new path, such as `"filter add"`, so every
  `--json` document's `version` is now `2`; the filter document, the probe,
  a saved baseline, and the drift report keep their own versions, which
  are unchanged. A message that points at another command names the new
  one. A script calling mailctl needs the new names:

  | Old | New |
  |-----|-----|
  | `search` | `mail search` |
  | `view` | `mail view` |
  | `mark` | `mail mark` |
  | `senders` | `mail senders` |
  | `folders` | `folder list` |
  | `create-folder` | `folder create` |
  | `rename-folder` | `folder rename` |
  | `subscribe` | `folder subscribe` |
  | `unsubscribe` | `folder unsubscribe` |
  | `rules` | `filter list` |
  | `add` | `filter add` |
  | `apply` | `filter apply` |
  | `remove-rule` | `filter remove` |
  | `move-rule` | `filter move` |
  | `rename-rule` | `filter rename` |
  | `enable-rule` | `filter enable` |
  | `disable-rule` | `filter disable` |
  | `optimize-rules` | `filter optimize` |
  | `list` | `filterset list` |
  | `show` | `filterset show` |
  | `backup` | `filterset backup` |
  | `restore` | `filterset restore` |
  | `test` | `server test` |
  | `probe` | `server probe` |
  | `save-baseline` | `server baseline save` |
  | `show-baseline` | `server baseline show` |
  | `check-baseline` | `server baseline check` |
  | `migrate-config` | `config migrate` |

* **What mailctl prints is worded the same for every provider** ([#219]).
  Every command's help and output but the server reports now speaks of
  filters and filter sets, not rules, Sieve scripts, ManageSieve, or IMAP:
  `Filter 'x' in filter set 'y'`, `2 filter(s), in evaluation order`, and
  `no filter named 'x' in the active filter set`; the diff's heading is
  `--- diff ---` rather than `--- sieve diff ---`; a filter's actions read
  `files the message into 'INBOX.Lists'; stops` rather than `fileinto
  INBOX.Lists; stop`, in a plan and in `filter list`; `filterset show`
  frames the source as `--- filter set 'NAME' ---` and `--- N filter(s):
  ... ---` rather than `# ---- NAME ----`; and
  `Rule 'x' on script 'y'`, `Backed up current script`, `Created IMAP
  folder`, and the rest now say `filter set` and `folder`. A server's
  alert or warning is introduced as `mailctl: alert from the mail server:`
  or `mailctl: warning from the filter server:` rather than naming `imap`
  or `sieve`, and `--verbose` lines are tagged `[mail]` and `[filter]`.
  The server's own words stay where they belong: `server test`, `server
  probe`, and the baselines, the help of `--disable-extension` and of the
  connection settings (`--host`, `--imap-*`, `--sieve-*`, which keep their
  names), a refusal about an extension or an action MXRoute does not
  allow, and the filter set's own text in a diff or `filterset show`.
  A script that matches on a line of mailctl's output needs the new text,
  and a JSON error's `message` carries it too.

* **Three options are renamed, with no aliases** ([#219]). Each old name
  is refused with exit status 2 and a message naming the new one, such as
  `--fileinto is now --move-to`:

  | Old | New |
  |-----|-----|
  | `--fileinto FOLDER` | `--move-to FOLDER` (with `--keep` it copies) |
  | `--script NAME` | `--filterset NAME` |
  | `--no-imap` | `--no-mail` |

  None had a `MAILCTL_*` variable or a `config.toml` key. The connection
  settings (`--host`, `--imap-*`, `--sieve-*`), `--disable-extension`, and
  `--raw` keep their names.

* **`--json` documents name a filter set `filterset`** ([#219]), within
  the version 2 this release already brings. `filterset list` prints
  `"filtersets": [{"name", "active"}]` where it printed `"scripts"`; `filter
  list` and every plan that uploads print `"filterset"` where they printed
  `"script"`. A plan's folder `status` is `create`, `created-on-delivery`,
  or `create-and-on-delivery` where it was `imap-create`, `sieve-creates`,
  or `imap-and-sieve-create`; `none`, `exists`, `missing`, and
  `uncreatable` are unchanged. `diff.label` stays, naming the language of
  the diff's text (`sieve`). A filter is `filter` too: `rules`,
  `rule`, `rules_before`, and `rules_after` are now `filters`, `filter`,
  `filters_before`, and `filters_after`, in `filter list`, every plan for
  one filter, `filterset restore`, `folder rename`, and `filter optimize`.
  The probe, a saved baseline, and the drift report keep their `rules`
  half, being the server's own report.

BUG FIXES:

* **A `filterset` command is refused by a provider that keeps one filter
  set, whichever front-end asks** ([#219]). Hiding the group from help was
  the CLI's; listing, showing, backing up, or restoring a filter set is
  now refused below it too, naming the provider, before anything is read.

## 0.10.0

FEATURES:

* **`mailctl rename-rule OLD NEW` changes a rule's name, and nothing else**
  ([#216]). Only the rule's name line in the script is rewritten: its
  conditions, actions, position, and disabled state, every other rule, and
  every comment stay byte for byte as they were, and the diff shown first
  is the whole change. It works like the other rule commands: the diff,
  then a confirmation (`--yes` skips it, `--dry-run` stops before it, and
  `--dry-run --json` prints the plan), and a backup of the script before
  the upload. It is refused before anything is uploaded when OLD is not a
  rule, when NEW is empty or already another rule's name (under `--json`
  the error's `code` is `rule_name_taken`), and when NEW cannot be written
  as a rule name — a line break or other control character, spaces at the
  end, or a name marker inside it. A rule with no name written in the
  script cannot be renamed. It is offered only where the provider can
  rename a rule; `mxroute` can.

## 0.9.1

BUG FIXES:

* **A warning the ManageSieve server gives about a stored script is now
  shown** ([#208]). A server can accept a script while warning that part
  of it may not do what was meant — an IMAP flag it will ignore, say —
  and the ManageSieve standard says a client should show that warning.
  mailctl dropped it. It now prints each line of it on standard error, as
  `mailctl: warning from the sieve server: <text>`, whether or not
  `--verbose` is given, once per run; the text is the server's, so
  control characters in it are shown escaped. The same warnings from the
  check made just before the upload, which name a temporary file rather
  than the script, are shown only under `--verbose`.

* **A warning the IMAP server marks as an alert is now shown** ([#205]).
  An IMAP server can flag a message for the user's attention — a mailbox
  nearly full, maintenance tonight — and the IMAP standard says a client
  must show it. mailctl dropped every one. It now prints each on standard
  error, as `mailctl: alert from the imap server: <text>`, whether or not
  `--verbose` is given, and once per run however often the server repeats
  it; under `--json` standard output still holds the document alone. The
  text is the server's, so control characters in it are shown escaped,
  as in mail. An alert the server sends before the connection is
  encrypted is ignored, as the standard advises, since anyone on the
  network could have written it. ManageSieve has no alerts to show: its
  standard defines no such response code.

* **A UID from an earlier run can be checked against the folder's
  UIDVALIDITY, and a stale one is refused before anything is used or
  changed** ([#204]). A UID names one message only while the folder keeps
  its UIDVALIDITY (RFC 9051 section 2.3.1.1); a server that renumbers a
  folder, as Dovecot does when one is deleted and made again under the
  same name, gives it a new one, and a UID kept from before may then name
  other mail. `search` now shows the value in its listing heading and as
  `uidvalidity` in `--json`, and `view` and the `mark` and `apply`
  `--dry-run --json` plans carry it too. `view`, `mark`, and `--like` on
  `search`, `add`, and `apply` take `--uidvalidity N`: if the folder's is
  now another, the command exits 1 naming both values, using none of the
  UIDs and changing nothing; under `--json` the error's `code` is
  `uidvalidity_changed`. A bare UID works as before, unchecked.
  `--uidvalidity` without `--like` on `search`, `add`, or `apply`, and a
  value outside 1 to 4294967295, are refused before connecting. Within one
  run, `mark` and `apply` also check the value again just before writing,
  so a folder renumbered while the confirmation was open is refused too.
  Reading the value costs no request of its own: the `SELECT` or `EXAMINE`
  each command already sends reports it. A provider that has no such
  value does not offer `--uidvalidity` and refuses it by name.

* **References left stale by 0.9.0 are corrected** ([#212]). The
  `source_folder` notes in `config.toml.example` and `.env.example` named
  `from-message` and `messages`, which 0.9.0 replaced; they now name the
  commands that read that folder. `mailctl test`'s Folder line now lists
  `mark`, `senders`, and `--like` on every command that takes it, not only
  `add`. `mark --uidvalidity`'s help reads "the UIDs were listed under".
  `apply --help` and `search --help` now open with a paragraph saying
  what the command does, as the other commands' do. `docs/VERIFYING.md`
  no longer says nothing has run against a live MXroute server: reads and
  dry runs have, and no write has.

## 0.9.0

BREAKING CHANGES:

* **`mailctl add` saves the rule and nothing else; `mailctl apply` is the
  only command that touches mail already delivered, and `from-message` is
  gone** ([#149]). `add` no longer searches for, previews, or moves
  existing mail after uploading: it ends by saying that mail was left
  alone and pointing at `apply`. Its `--no-apply`, `--max-messages`,
  `--move-threshold`, and `--yes` are removed — `add` asks no question, so
  `--yes` had nothing left to answer — and giving any of them is an error.
  To get what `add` used to do, run `add` and then `apply` with the same
  criteria and actions. Both now take their criteria three ways: criteria
  flags; `--filter FILE`, the document `search --build-filter --json`
  prints (`--filter -` reads standard input); or `--like UID [--folder
  FOLDER] [--derive HEADERS]`, which takes them from a message, shown
  first, as `search --like` does. A criteria flag given with `--like`
  replaces what was derived for its header. `--filter` with criteria flags
  (`--match` and `--compare` included) or with `--like` is refused before
  connecting. `mailctl from-message --uid N` becomes `mailctl add --like N`
  (or `apply --like N` for the mail already there); its `--search` has no
  replacement — find the UID with `mailctl search` first. On `add`,
  `--folder` now only says where the `--like` message is, and is refused
  without `--like`.

* **`mailctl messages` is now `mailctl search`, and its `--search` is now
  `--raw`** ([#147]). No alias is kept for either name: `mailctl messages`
  and `mailctl search --search` are rejected as unknown. Everything else is
  unchanged — the same criteria flags, `--folder`, `--limit`, the same
  listing, and it still never writes. `--raw QUERY` takes a query in the
  host's own search language, which for MXroute is IMAP `SEARCH` syntax
  (`--raw 'UNSEEN SINCE 1-Sep-2026'`). Offering it is now up to the
  provider: one that does not declare raw queries leaves `--raw` out of
  `search --help`, and refuses it by name, before connecting, if it is
  given anyway.

FEATURES:

* **`mailctl probe --report` prints an issue body for a server mailctl does
  not recognise** ([#39]). Each connection picks a server module from the
  IMAP `ID` and ManageSieve `IMPLEMENTATION` answers; where one matches
  none, mailctl works with the plain protocol, and now says so: `probe`
  ends with a line naming the unrecognised server, and `test` adds one
  `Servers:` line. `probe --report` prints a Markdown issue body with each
  server's identity and capabilities, the extensions, the delimiter and
  namespaces, the number of folders and scripts, and the mailctl version.
  The address, its domain and local part, the configured hosts, folder and
  script names, and anything shaped like an address or IPv4 address are
  replaced wherever they appear, and `OWNER`'s value is redacted; the
  password, script text, and messages are never read. Nothing is sent:
  the body goes to stdout, and stderr says where and how to file it. On a
  recognised server it prints nothing and says there is nothing to
  report.

* **`mailctl senders` shows who sends the most mail, and how much of it is
  left unread** ([#160]) — the list to make filters from. It counts a
  folder's mail by sender address (lower-cased), by `--by domain`, or by
  `--by list-id` (the bracketed List-Id; mail with none is one row),
  busiest first, with the unread count and share; ties go to the most
  unread. It takes `search`'s criteria flags, so `--since 2026-09-01` or
  `--unread` narrows what is counted. `--top N` (default 20, `0` for all)
  and `--min N` trim the rows, never the totals. It is one search and then
  the headers of what it found, a page of 250 per request, and nothing is
  marked read. Above `--max-messages` (default 5000) it refuses before
  reading a header, rather than counting part of the mailbox. The table
  ends with the `search --build-filter` line that makes a filter from the
  top row; `--json` prints the report as a versioned document instead.

* **`mailctl folders --counts` shows each folder's total and unread
  messages** ([#157]), for a morning digest or a cron job. The counts come
  from one IMAP `LIST ... RETURN (STATUS ...)` (`LIST-STATUS`, RFC 5819) —
  one request however many folders there are — and nothing is read or
  marked. Where the server also advertises `STATUS=SIZE` a Size column is
  added. `--counts --json` gives each folder `messages`, `unseen`, and
  `size` (bytes, or `null` where the server does not report sizes); a
  folder the server gives no counts for, one that cannot hold mail, shows
  `-` and `null`. A server that does not advertise `LIST-STATUS` is
  refused, naming it, rather than asked once per folder. A provider that
  cannot count folders leaves `--counts` out of `folders --help`, and
  refuses it by name, before connecting, if it is given anyway. MXroute
  advertises both capabilities.

* **`mailctl search --sort size|sent|received [--reverse]`** ([#159]).
  Lists matches by size, by their `Date:` header (`sent`), or by when the
  server received them (`received`, the Received column), instead of
  newest first; `--reverse` puts the largest or newest first. `--limit` is
  taken after sorting, so `search --sort size --reverse --limit 10` is the
  ten largest messages in the folder. A server advertising IMAP `SORT`
  sorts in one command and only the messages shown are fetched; otherwise
  mailctl fetches every candidate a page at a time and sorts them itself.
  `--json` and `--uids-only` keep the order, and the `search` document
  gains a `sort` key: `null` for newest first, else `{"key", "reverse"}`.
  `--reverse` without `--sort`, and `--sort` with `--build-filter`, are
  refused.

* **`mailctl save-baseline` and `mailctl show-baseline` record what the
  servers say, per host** ([#18]). `save-baseline` probes both servers, as
  `mailctl probe` does, and saves the result to
  `$XDG_CONFIG_HOME/mailctl/baselines/<host>.json`, mode 0600: what
  describes the server once, and the active script per account. The first
  save just writes it; replacing one shows what changed and the file's
  diff, then asks (`--yes`, `--dry-run`). Only the local file is written,
  and it holds no credential. `show-baseline` prints it; `--json` prints the
  file as stored. A file that is damaged or from another version is refused
  by name and left alone.

* **`mailctl check-baseline` reports drift from the baseline, in terms of
  what it means for this account** ([#19]). Serious: an extension the active
  script requires is gone, the folder delimiter or personal namespace
  changed, an IMAP capability mailctl relies on came or went, or the active
  script is another one. Informational: everything else, an identity change
  (the clearest migration signal) and a new extension among it. It refuses
  nothing. It exits 0 with no drift, 3 with informational drift only, and 4
  with serious drift; `--json` prints the report as a versioned document.
  `mailctl test` adds one line saying whether there is drift, and never
  fails over it.

* **`mailctl rename-folder OLD NEW` renames a folder and repoints the
  rules that file into it** ([#5]). The folders under it move with it. A
  rename is three changes, and mailctl makes all three: IMAP `RENAME`;
  the subscription, which `RENAME` leaves behind (RFC 3501 section 6.3.5),
  so each moved folder that was subscribed is subscribed under its new
  name and its old name dropped — without it the folder vanishes from
  webmail; and every rule in the active script filing into an old name.
  Only those folder names change in the script: every other byte,
  comments and layout included, is kept, rather than the whole script
  being re-rendered. The plan — the folders, their message count, the
  rules, and the diff — is shown first, then `--dry-run` stops (`--json`
  prints it as a document) or you are asked to confirm. The new script is
  backed up and validated (`CHECKSCRIPT`) before the folder is touched,
  and stored straight after the rename, so the time a rule points at a
  missing folder is as short as it can be. Afterwards the account is read
  back: the old name gone, the new one there, subscribed where the old one
  was, holding at least the messages it did, the folders under it moved,
  and no rule still filing into an old name. Any of those failing is a
  non-zero exit that names it. A failure part-way is never retried; the
  error says what state the account is in and how to undo it. `INBOX`
  cannot be renamed, and a `NEW` that exists — or differs from an existing
  folder only in case — is refused.

* **`mailctl optimize-rules` proposes a better arrangement of the rule
  set, and applies it when asked** ([#21]). Three kinds of change, each
  made only where the rules' own conditions decide it — one header, one
  comparator, one key set containing the other: a rule that can never run
  because an earlier rule with `stop` catches all of its mail and does the
  same thing is removed; a specific rule starved by a broader one ahead of
  it is moved to just before that rule, so its mail gets its own actions;
  and consecutive rules testing the same header the same way, with the
  same actions and `stop`, become one rule with a key list, keeping the
  first rule's name. A rule it cannot fully read, or a doubt it cannot
  settle — a glob, rules that test the same mail and do different things,
  a live rule between two that would merge — is reported and left alone.
  Disabled rules are never moved, merged, or removed. The script stays a
  flat list of `# rule:[NAME]` blocks. The proposals and the diff are
  shown first, then `--dry-run` stops (`--json` prints them as a document)
  or you are asked to confirm; the upload is backed up first. `--skip
  redundant|reorder|merge` leaves a kind out. It needs a provider that
  orders its rules, and is not offered otherwise.

* **`mailctl probe` prints what a provider record needs** ([#101]). It
  reads both servers and changes nothing: the date and time in UTC, where
  each half connects, each server's identity (IMAP `ID`, ManageSieve
  `IMPLEMENTATION`), its whole capability list and whether that list was
  read before or after login, the Sieve extensions, the active script, the
  folder delimiter, and the IMAP namespaces. `--json` prints it as a
  versioned document (`"version": 1`) with every list sorted, so two probes
  of an unchanged server differ only in the time. No part of the password
  is printed; with `--json`, `--verbose` output goes to stderr so stdout
  stays one document.

* **`--json` on the commands whose output is data, and `search --uids-only`**
  ([#151]). `search`, `view`, `folders`, `rules`, and `list` print their
  result as one JSON document, and every write command that changes the server
  — `add`, `apply`, `remove-rule`, `move-rule`, `disable-rule`, `enable-rule`,
  `create-folder`, `subscribe`, `unsubscribe`, `restore`, `mark` — prints its
  `--dry-run` plan as one. On a write command `--json` needs `--dry-run`, and
  is refused without it before connecting: a document on stdout leaves no room
  for a confirmation prompt. Each document carries `"version": 1` and is built
  from the values themselves, not the table a person reads — whole subjects,
  raw IMAP flags, dates in ISO 8601 — and the README lists the shape each
  command prints. Only the document goes to stdout; anything said on the way,
  `--verbose` progress included, goes to stderr, and a failure is one line of
  JSON, the last on stderr, with the usual non-zero exit. `search --uids-only`
  prints the matching UIDs, one per line, and nothing else. `search --json`
  was refused without `--build-filter` and now prints the listing;
  `--build-filter --json` still prints the filter document. `test` offers no
  `--json`: it is a report for a person.

* **Search by body, date, and read or flagged state** ([#152]). `search`,
  `apply`, and `add` take `--body TEXT` (the body contains it; repeatable),
  `--since DATE` and `--before DATE` (received on or after, or before, as
  `YYYY-MM-DD`), `--older-than AGE` (`30d` or `3w`: `--before` a date
  counted back from today), `--unread`, and `--flagged`. `--body` is
  combined with the header criteria under `--match` and is always a
  substring test, so it is refused with `--compare is` or `matches`; the
  dates and states are always ANDed with the rest. `add` refuses the dates
  and states, saying why — a message being delivered is new, unread, and
  unflagged — and pointing at `search` and `apply`; so does `add --filter`
  with a document carrying one, and `add` keeps `--before` for placing the
  rule. `add --body` writes the Sieve `body` test and is refused, naming
  the extension, on a server that does not advertise `body` or when
  `disabled_extensions` turns it off; `mailctl test` now marks `body` as
  one mailctl's rules can need. The filter document gains optional
  `body`, `since`, `before`, `older_than_days`, `unread`, and `flagged`
  keys, still under `version: 1` — an older mailctl refuses a document
  using them rather than misreading it — and `search --build-filter` shows
  them. A bad date or age is refused naming the flag, before connecting.
  The README's *Body, dates, and state* says how the Sieve and IMAP sides
  read a body differently.

* **`mailctl help [COMMAND]`** ([#153]). `mailctl help` prints what
  `mailctl --help` prints, and `mailctl help add` what `mailctl add --help`
  prints, with the same exit code. It follows the provider as a command's
  own `--help` does: `mailctl help add --provider NAME`, or a provider set
  in the environment, the env file, or the config file, shows what that
  provider offers. An unknown command is refused as `mailctl nosuch` is,
  naming the valid ones. It never connects or asks for the password.

* **`mailctl create-folder NAME` makes a folder on its own** ([#155]).
  Until now a folder was only created as a side effect of
  `--create-folder` on `add` or `apply`. The name is normalized like every
  other (`Lists/News` and `INBOX.Lists.News` are the same folder), a new
  one goes where the server says new folders belong, and it is subscribed
  so webmail shows it unless `--no-subscribe` is given. The plan is shown
  first — including any parent folders that do not exist yet, which the
  server is expected to create along with it — then `--dry-run` stops, or
  you are asked to confirm (`--yes` skips the question). A folder that
  already exists is left exactly as it is, and if it is not subscribed
  mailctl says so and points at `mailctl subscribe`. A name that differs
  from an existing folder only in case is refused, naming that folder.

* **`mailctl search --like UID` finds mail like a message you have, and
  `--build-filter` prints the filter** ([#148]). `--like` reads the
  message in `--folder`, shows its identifying headers, and takes criteria
  from it — its List-Id, else its From; `--derive` names the headers
  instead, as for `from-message`. Criteria flags given as well are merged
  in: a flag replaces what was derived for its own header, any other
  header is added, and `--match` and `--compare` govern the whole set as
  always. `--build-filter` prints the filter the criteria make — flags,
  `--like`, or both — and saves nothing; without `--like` it needs no
  server at all. `--build-filter --json` prints it as a versioned filter
  document (`{"version": 1, "criteria": {…}}`, criteria only, no actions)
  with nothing else on stdout; the README describes the format, and `add
  --filter` and `apply --filter` read it ([#149]). `--build-filter` with no
  criteria is refused, and so is a `--like` UID the folder does not hold,
  naming both.

* **Switch a rule off without deleting it: `mailctl disable-rule NAME` and
  `mailctl enable-rule NAME`** ([#158]). A disabled rule stays in the
  script, written the way Roundcube's filter screen writes one -- `if
  false # <its test>`, with the rule's actions kept -- so a rule switched
  off in mailctl shows as off in webmail, and one switched off in webmail
  can be switched back on with `enable-rule`. Like every change, each
  shows the diff first, backs up the script, and asks before uploading;
  `--dry-run` stops after the diff and `--yes` skips the question. A rule
  already in the state asked for is left alone, with a message saying
  so. `enable-rule` refuses a rule whose kept test it cannot read back,
  rather than guessing one. `mailctl rules` marks a disabled rule
  `[disabled]` and shows the test it would have, and a disabled rule is
  never reported as blocking, or blocked by, another.

* **`mailctl mark UID...` sets and clears read, flagged, and keywords**
  ([#150]). `--read` / `--unread`, `--flag` / `--unflag`, and
  `--keyword K` / `--no-keyword K` (each repeatable) may be combined, as in
  `mailctl mark 4127 4128 --read --flag`; `--folder` names the folder as
  for `view`. The messages' flags are read first, without marking anything
  read, and what each has and what would change is shown; then `--dry-run`
  stops, or you are asked to confirm (`--yes` skips the question). A
  message already as asked is left alone, and if none would change mailctl
  says so and exits 0. A UID the folder does not hold stops the command,
  naming it, before anything is marked. `--read` with `--unread`, `--flag`
  with `--unflag`, one keyword both set and cleared, and a keyword that is
  not one plain word (or starts with `\`) are refused before connecting.
  Setting and clearing are separate writes to the server, and `view` stays
  read-only. A provider that cannot set flags does not offer `mark`, and
  refuses it by name, before connecting, if it is given anyway.

ENHANCEMENTS:

* **A command given bad input fails before logging in** ([#137]). The CLI
  now connects to each server the first time a command needs it, rather
  than to every server it might need before starting, and `mailctl add`
  refuses a rule with no action before connecting. So `mailctl messages`
  given both criteria and `--search`, or `mailctl apply` or `mailctl add`
  with no action, stops with its error before logging in to either server
  or asking for the password. What each command prints is unchanged.

* **Errors from below the command line no longer name its flags, and
  another host's help and messages no longer name MXroute's** ([#51],
  [#109]). A refusal from the work itself -- no criteria, no action, a
  message ceiling, a rule name already taken -- now states the condition
  in words any front-end can show, and carries a code; the command line
  adds its own flags (`--max-messages`, `--replace`, ...) when it prints
  it, so what `mailctl` says is unchanged. One sentence goes: `apply`'s
  `--max-messages` refusal no longer ends by saying a rule in the command
  was already uploaded, which since [#149] `apply` never does. Under
  `--json` the error document carries that code beside the message, as
  `{"version", "error": {"message", "code"}}`, so a script can tell one
  refusal from another without reading the text. `move-rule --before
  NAME` naming the rule being moved now says "the rule being moved"
  rather than "the rule being added". The words that describe the host
  -- its name, its rule language, how it validates and disables a rule,
  what a backup file is called -- are the provider's own, so a provider
  other than `mxroute` gets help and messages in its terms; `mxroute`'s
  are unchanged, and `mailctl test` shows its `Host:` row only for a
  provider that reads a host setting.

* **Errors from below the command line no longer name its commands**
  ([#183]). A refusal that points somewhere else -- no active script, no
  such folder, a missing or unreadable baseline, a date filter in a saved
  rule, an interrupted folder rename -- now names the operation to use as
  data, and the command line adds `'mailctl list'`, `'mailctl folders'`,
  `'mailctl save-baseline'`, ... when it prints it, so what `mailctl` says
  is unchanged. Under `--json` each of these errors now carries a `code`
  like the refusals of [#51].

BUG FIXES:

* **`mailctl add --before ""` and `--after ""` are refused instead of
  appending the rule** ([#196]). An empty rule name was read as no
  placement at all, so the rule quietly went to the end. `add` now refuses
  it before connecting, with the same message `move-rule` gives:
  `--before and --after need a rule name`.
  Also fixed alongside it: `mailctl help optimize-rules` printed
  `{rule_language}` literally in its `--activate` help; it now names the
  provider's rule language, as every other `--activate` does.

* **Running `apply --keep` again no longer copies the same mail twice**
  ([#192]). `apply --fileinto X --keep` leaves the originals where they
  are, so they still match next time, and every re-run -- from cron, or
  after a failure part-way -- put another copy of each into X. Before
  copying, `apply` now looks in X, reading only, and leaves out every
  match X already holds with the same Message-ID, including copies the
  saved rule filed there itself. The preview says how many are left out,
  a run with nothing left to copy says so and changes nothing, and the
  `--json` mail plan gains `"held"` and `"unidentified"`, the UIDs of
  each. A message with no Message-ID cannot be looked for, so it is still
  copied every time, and the preview counts those too. Any flag asked
  for is still set on every match.

* **`apply --keep` with a folder copies the mail there, as the rule
  does** ([#188]). The rule `add` saves for `--fileinto X --keep` files a
  copy into X and leaves the message in the inbox, but `apply` with the
  same actions moved the mail already there into X. It now copies: each
  message stays where it is, a copy lands in X, and both carry any flag
  asked for. The dry run says "would copy ... leaving them in", the
  prompt asks to copy, and `--json` marks the plan `"copies": true` (a
  new key, false for every other plan). `apply --discard --keep`
  permanently deleted the matching mail, while the rule keeps it, since an
  explicit keep outlasts a discard. It now deletes nothing and files
  nothing, and with no flag to add it skips the existing-mail pass.

* **Your own comments in the filter script are kept** ([#7]). A comment
  you wrote in the script -- `# this one is for the accountant` -- was
  dropped the first time mailctl added, moved, or removed a rule, while
  the command reported success. Each comment now stays with the rule
  that follows it and is written directly above that rule: it moves when
  the rule moves, stays when the rule is replaced, and goes when that
  rule is removed. A comment above the `require` line stays at the top,
  and one after the last rule stays at the end. A comment inside a rule
  is kept too, but moves up to sit above the rule. A rule switched off in
  Roundcube keeps its `if false # ...` line as Roundcube wrote it, so it
  still shows as disabled in webmail; before, that comment was dropped
  and the rule no longer did. `/* ... */` comments are still dropped.

* **Replacing a disabled rule keeps it disabled, the way webmail shows
  it** ([#168]). `mailctl add --replace` on a rule switched off in
  Roundcube wrote the new rule inside an `if false { ... }` block, which
  never runs but which webmail shows as enabled. The replacement is now
  written as Roundcube writes a disabled rule -- `if false # <the new
  test>` -- so it stays switched off, shows as disabled in webmail and in
  `mailctl rules`, and `mailctl enable-rule` turns on the new test. The
  old rule's test goes with it. A rule left in the `if false { ... }`
  form by an earlier replace is rewritten the same way the next time it
  is replaced. A new test that cannot fit on one line is refused while
  the rule is disabled: enable it first, then replace it.

* **A header's name is only ever a header name** ([#175]). A `--header`
  (or a filter document's header, or one derived by `--like`) whose name
  looked like a Sieve test was written as that test. `--header notes=x`,
  and any name starting with `not`, became `not header ...`, which the
  server accepted and which filed exactly the mail it should have left;
  `true` matched every message and `false` none; `exists` and `address`
  wrote the wrong test; `body`, `size`, `envelope`, and `currentdate`
  failed. Each is now a `header` test on that name. Two smaller faults in
  the same step are fixed with it: a header name containing `"` is
  escaped rather than ending the string early, and a value or folder
  starting with `'` is quoted rather than written bare. Rules on any other
  header are written exactly as before.

* **`mailctl move-rule` refuses an empty `--before` or `--after` name**
  ([#10]). `--before ""` counted as a position given, so the command
  connected and went on to plan a move that left the rule where it was.
  It now stops before connecting and says the flag needs a rule name.

NOTES:

* **Type checking now gates every pull request; no change to the tool**
  ([#10]). `pyright`, in its standard mode, checks the package and the
  tests in CI's Lint job, and locally with `make typecheck`. Its version
  is pinned in the dev dependencies, so a new pyright release cannot turn
  CI red on its own.

* **The engine is split into the session and the utilities; no behaviour
  change** ([#133]). `mailctl.engine` now holds only the session: choosing
  the configured provider, checking its settings, and opening and closing
  it. The work itself moved, unchanged, into `mailctl.utilities`, one
  module per subject (rules, scripts, backup, folders, mail, messages,
  migration, reports), and the CLI calls the utilities. Every command's
  output is byte-for-byte what it was.

* **Each provider is split into a dialect and a transport; no behaviour
  change** ([#134]). The dialect is the offline half: it turns a rule into
  the host's language and back, edits the stored rule set, and holds the
  host's refusals and wording. The transport is the communication half:
  it reads and stores what it is handed and reports whether the server
  accepted it, without building or checking anything. The utilities now
  do the building, using the dialect for the host-specific parts, and
  write backup files themselves. The check that keeps the existing-mail
  pass to exactly what the Sieve rule matches -- IMAP's search is only a
  rough first cut -- moved from the IMAP code into the mail utility. Every
  command's output is byte-for-byte what it was.

* **The session can stay open, and survives the server dropping it**
  ([#135]). A session now connects each server the first time it is
  needed rather than all at once, so a front-end that keeps running can
  hold one open. If the server has closed an idle connection, a read
  reconnects and tries once more on its own. A write that fails is
  reported and never sent again, because it may already have taken
  effect. Calls on one connection take turns, and fetching messages
  always selects the folder it names instead of relying on the last one
  selected. The CLI's output is byte-for-byte what it was.

* **A test now guarantees that looking never changes anything** ([#154]).
  Every step that only reads -- planning a change, listing rules or
  folders, searching and viewing messages, the probes behind `mailctl
  test` -- is checked on every run never to store a rule, create or
  subscribe a folder, or move mail. Only the steps that carry out a plan
  already shown may. No behaviour change.

* **A test tier that runs every write against a local mail server; no
  change to the tool** ([#49]). `make testcontainer` starts a throwaway
  Dovecot with Sieve support in Docker, built from Debian's own packages,
  and runs mailctl's changes against it: adding a rule beside one
  Roundcube wrote, removing and moving rules, backing up and restoring a
  script byte for byte, creating and subscribing folders, and moving,
  flagging and deleting existing mail. It also delivers new mail through
  the server so the uploaded rule is seen filing it. It never touches a
  real account, runs only when `MAILCTL_CONTAINER=1` is set, and is not
  part of the default `pytest` run or of CI.

* **Live tests can now write to a real account safely; no change to the
  tool** ([#9]). A test that writes first saves every Sieve script exactly
  as the server holds it, and afterwards puts back whatever it changed,
  removes any script it added, and checks the result, failing loudly --
  and naming the saved copy -- if it cannot confirm it. This happens
  whether the test passes, fails, or is interrupted with Ctrl-C. Mail is
  only ever handled in a new folder the test makes and deletes afterwards;
  INBOX and any folder that already exists are refused. Writing needs
  `MAILCTL_LIVE_WRITE=1` on top of `MAILCTL_LIVE=1`, so `make testlive`
  on its own still only reads. All of it was proved against the local
  test server first; nothing has yet been run against a real account.

## 0.8.4

NOTES:

* **Documentation only; no change to the tool.** The icebox records the
  open question of one Sieve evaluator per provider (Dovecot's own
  `sieve-test` for MXroute, and what Gmail would even need) ([#129]). The
  CLI-first convention now names per-folder retention as the kind of
  automation the CLI exists for, run by cron or a timer rather than a
  daemon ([#130]).

## 0.8.3

FEATURES:

* **Read-only live checks as one script** — `scripts/live-readonly.sh`
  (or `make livecheck`) runs read-only checks against the account mailctl
  is configured for and reports them as TAP: both services connect, the
  script and rule counts agree, the folder list is consistent, viewing a
  message leaves it unread, and every change command previews without
  changing anything. Name checks to run just those; `--list` names them.
  Only read-only subcommands and `--dry-run` are ever sent, `--yes` never
  is, and the script refuses any change command that lacks `--dry-run`.

## 0.8.2

BUG FIXES:

* **A new folder goes where the server keeps folders** ([#116]). On a
  server using `.` between folder names, mailctl guessed that a folder
  that does not exist yet belonged under `INBOX`, so `--create-folder`
  planned `INBOX.Receipts` on an account whose folders all sit at the top
  level. It now asks the server where personal folders live (IMAP
  `NAMESPACE`) and puts a new folder there. The guess is kept only for a
  server that does not answer. Folders that already exist are found
  exactly as before.

* **The "may never run" warning no longer fires on every rule that shares
  a header with an earlier `allof`** ([#117]). An earlier rule that needs
  several conditions at once was reported against any new rule testing
  one of its headers, whatever the values. It is now reported only when
  every one of its conditions could hold on the same message: a new rule
  on a different From address than the earlier rule's is no longer
  flagged. The definite "never runs" finding is unchanged.
* **A default rule name keeps its accented and non-Latin letters**
  ([#118]). `mailctl add --subject "Café"` named the rule `subject-caf`;
  it is now `subject-café`, and a CJK subject keeps its characters too.
  The name reads back unchanged from the script's `# rule:[...]` marker.
* **`mailctl list` no longer prints a blank line under the only script**
  ([#119]). The ManageSieve library read a stray line break in the
  server's script listing as a script with an empty name; `list` showed
  it as a line of two spaces while `mailctl test` said there were no
  other scripts. An empty name is now dropped where the listing is read,
  so both commands agree.

## 0.8.1

ENHANCEMENTS:

* **`none` clears `disabled_extensions` for one run** ([#85]). An empty
  value falls through to the next source, so a config-file list could not
  be overridden with nothing. `--disable-extension none`, or
  `MAILCTL_DISABLED_EXTENSIONS=none` in the env file or the environment,
  now means disable nothing, and `mailctl test` names where it came from.
  `none` beside an extension name is refused.

BUG FIXES:

* **The `redirect` refusal and `mailctl test`'s note date MXroute's
  announcement correctly** ([#102]). MXroute's post *"Why we disabled
  redirect sieve filters on MXroute"* is dated 2024-03-22; mailctl said a
  day earlier.

* **A connection that drops mid-response no longer hangs `mailctl`**
  ([#95]). If the ManageSieve server closed the connection partway
  through an answer, every command except fetching a script waited
  forever with no output. It now stops with an error saying the server
  closed the connection.
* **A sender or subject written in raw UTF-8 is shown as sent** ([#97]).
  `mailctl messages`, `mailctl view`, and the message preview before a
  filter is derived showed a non-ASCII address such as `zoë@exemple.fr`
  as replacement characters. They now show the text, still escaping any
  control character in it. A header that is not valid UTF-8 reads as
  before.

## 0.8.0

NOTES:

* **The provider layer no longer assumes Sieve on MXroute** ([#99]). The
  records the engine speaks are the provider layer's own rather than the
  Sieve and IMAP libraries'. What `mailctl test`, a diff heading, and a
  rule summary say about the host now comes from the provider. A rule's
  `stop` default follows what the provider can do. Help offers only the
  options the selected provider supports, and `disabled_extensions` is
  accepted only by a provider that has extensions. For MXroute nothing
  changes: every command prints, accepts, and helps exactly as before.

## 0.7.1

NOTES:

* **The version is written only in `pyproject.toml`** ([#106]).
  `mailctl --version` now reads it from the installed package instead of
  a second copy in the source, so the two can no longer disagree. A
  release bumps one file. After a bump, an editable install shows the new
  version only once it is reinstalled (`uv pip install -e .`). Run from a
  source tree with nothing installed, the version reads `0+unknown`.

## 0.7.0

FEATURES:

* **A `provider` setting names the mail host** ([#92], [ADR 0006]). It is
  `--provider`, `MAILCTL_PROVIDER` (env file or environment), or `provider`
  in `config.toml`, and resolves like every other setting. It defaults to
  `mxroute`, the only provider today, so nothing needs setting. An unknown
  name is refused before anything connects, naming the known ones.
  `mailctl test` now shows the provider and where it came from, as a
  `Provider:` line at the top of its settings.

BUG FIXES:

* **A non-ASCII search value no longer crashes the existing-mail pass**
  ([#89]). `--subject café`, a non-ASCII `--from` address, or a non-ASCII
  `--list-id` stopped the IMAP half with a Python traceback. They now
  search in UTF-8, whether alone or combined with `--match any`. A
  message whose header carries raw UTF-8, which is how a non-ASCII address
  arrives, is now also recognised when mailctl double-checks the server's
  matches. A value that is not valid text, or a non-ASCII raw `--search`
  expression, is refused with a message saying what to do instead. A
  search that is plain ASCII is sent exactly as before.
* **A backup is the server's exact bytes again** ([#90]). sievelib's
  GETSCRIPT reader turned CRLF line endings into LF and dropped the final
  line ending, so `mailctl backup`, the backup taken before every upload,
  and `mailctl restore`'s source were not byte-identical to the script on
  the server. mailctl now reads the script by its declared length. As a
  side effect, the note that the server's script "is not in mailctl's
  formatting" stops appearing once mailctl has uploaded the script: the
  dropped final newline had made mailctl's own output look reformatted on
  every later run.

NOTES:

* **ManageSieve is now a layer-1 component** ([#92], [ADR 0006]). The
  ManageSieve session and the Sieve script handling moved from
  `mailctl/sieve.py` into `mailctl/components/managesieve/`, which knows
  the protocol and nothing about MXroute; MXroute's refusal of `redirect`,
  the Roundcube rule-name dialect, and its connection advice sit in
  `mailctl/providers/mxroute/` until the provider interface lands. The
  wrapper also keeps the whole CAPABILITY response (`MAXREDIRECTS`,
  `OWNER`, `UNAUTHENTICATE`, which sievelib drops), makes the read timeout
  a parameter, and makes sievelib's password-printing debug mode
  impossible to enable. No command's behaviour changes.
* **IMAP is now a layer-1 component** ([#92], [ADR 0006]). The IMAP
  session and the folder and message handling moved from `mailctl/imap.py`
  into `mailctl/components/imap/`, which knows the protocol and nothing
  about MXroute. MXroute's login advice and the mapping from mailctl's
  settings to a session are in `mailctl/providers/mxroute/` until the
  provider interface lands. The component can tell which server software
  it is talking to from the IMAP `ID` response; nothing depends on the
  answer yet. No command's behaviour changes.
* **The engine now talks to a provider, not to the protocols** ([#92],
  [ADR 0006]). A provider translates both ways. mailctl's own model (a
  rule's criteria and actions, folders, messages) goes out in the host's
  terms, Sieve over ManageSieve for MXroute, and the host's answers come
  back in that model. What a host can do is declared as data, and a rule
  it cannot express is refused before anything connects. MXroute's
  policies (the `redirect` refusal, the Roundcube rule names, the login
  and TLS advice) live in the `mxroute` provider, which replaces the
  transitional modules. A test drives a second, fake provider through the
  engine to show that adding a host needs no engine change. No command's
  behaviour changes, apart from the new `Provider:` line in `mailctl
  test`.
* **The runtime dependencies are bounded on their next major** ([#91]).
  `IMAPClient>=4.1,<5` (the suite passes on 4.1) and `sievelib>=1.5.0,<2`,
  so a new major of either no longer lands on a fresh install unreviewed;
  raising a bound is a deliberate, tested change.
* **Each provider keeps a dated record of its host** ([#92],
  [ADR 0006]). What MXroute documents, what a probe saw on one server,
  and what is still unknown now live in
  `mailctl/providers/mxroute/RECORD.md`, along with the capabilities
  mailctl does not use yet and the changes MXroute has announced (the
  in-house webmail replacing Roundcube, Dovecot 2.4). The record says when
  it was last refreshed. A record is refreshed when a provider is built,
  when its host announces a change, before an old observation is relied
  on for a new feature, and at least quarterly. A new provider starts with
  its record. No command's behaviour changes.

## 0.6.0

FEATURES:

* **`disabled_extensions`: tell mailctl not to use a Sieve extension**
  ([#82]). Set it in `config.toml` (a list), as
  `MAILCTL_DISABLED_EXTENSIONS` (comma-separated, env file or environment),
  or per run with `--disable-extension NAME` (repeatable); the highest source
  replaces the lower ones, as every setting does. A disabled extension counts
  as not advertised, whatever the server says: with `mailbox` off the rule
  says plain `fileinto` and the folder is created over IMAP; a rule needing
  `fileinto` or `imap4flags` while it is off is refused, naming the setting.
  Disabling one the server lacks anyway changes nothing, and an unknown name
  is an error naming it.
* **`mailctl test` shows one table of Sieve extensions** ([#82]), replacing
  the raw capability line and the checklist below it. A row per extension
  the server lists or mailctl knows, in alphabetical order: `available` or
  `unavailable`, then — only for an available one — `enabled` or `disabled
  (<source>)`. A `*` marks the extensions mailctl's own rules can need,
  derived from what mailctl actually writes rather than a hand-kept list.

## 0.5.0

BREAKING CHANGES:

* **`mxfilter` is now `mailctl`** ([#45]). The command is `mailctl`
  (`python -m mailctl`), the distribution and the Python package are
  `mailctl`, and the exception every actionable failure raises is
  `MailctlError` rather than `MxFilterError`. Reinstall to get the new
  command. An existing `mxfilter` install is a different distribution and
  stays until removed (`uv tool uninstall mxfilter`, `pipx uninstall
  mxfilter`, or `uv pip uninstall mxfilter` in a venv).

  **The config directory and every setting name moved with it, as a clean
  break: the old names are not read.** Every command warns loudly while the
  old directory exists and the new one does not, and names any old variable
  still set without its new one — by name only, never its value. Every old
  name and its replacement:

  | Old | New |
  |-----|-----|
  | `$XDG_CONFIG_HOME/mxfilter/` (`config.toml`, `backups/`) | `$XDG_CONFIG_HOME/mailctl/` |
  | `MXROUTE_HOST` | `MAILCTL_HOST` |
  | `MXROUTE_USER` | `MAILCTL_USER` |
  | `MXROUTE_PASSWORD` | `MAILCTL_PASSWORD` |
  | `MXROUTE_PASSWORD_FILE` | `MAILCTL_PASSWORD_FILE` |
  | `MXROUTE_PASSWORD_CMD` | `MAILCTL_PASSWORD_CMD` |
  | `MXROUTE_IMAP_HOST` | `MAILCTL_IMAP_HOST` |
  | `MXROUTE_IMAP_PORT` | `MAILCTL_IMAP_PORT` |
  | `MXROUTE_SIEVE_PORT` | `MAILCTL_SIEVE_PORT` |
  | `MXROUTE_SIEVE_TLS` | `MAILCTL_SIEVE_TLS` |
  | `MXROUTE_BACKUP_DIR` | `MAILCTL_BACKUP_DIR` |
  | `MXROUTE_SOURCE_FOLDER` | `MAILCTL_SOURCE_FOLDER` |
  | `MXFILTER_LIVE` (live test gate) | `MAILCTL_LIVE` |
  | `MXFILTER_UPDATE_SNAPSHOTS` (snapshot regeneration) | `MAILCTL_UPDATE_SNAPSHOTS` |
  | default Sieve script `mxfilter` | `mailctl`, for an account with no script of ours |

  The same `MXROUTE_*` → `MAILCTL_*` renames apply to the keys of an
  `--env-file` file. An existing `mxfilter` script is still recognised as
  mailctl's own: with nothing active it is reused, never duplicated, and an
  active one stays the one edited. `sieve.MXROUTE_FORBIDDEN_ACTIONS` keeps
  its name; it is a fact about MXroute, not a setting.

  **To upgrade:** run `mailctl migrate-config` (new — `--dry-run` to preview)
  to move the old directory's contents across, then rename each `MXROUTE_*`
  variable in your shell config and env files to `MAILCTL_*`, including any
  that hold a path inside the old directory.

FEATURES:

* **`mailctl migrate-config`** moves everything in
  `$XDG_CONFIG_HOME/mxfilter/` into `$XDG_CONFIG_HOME/mailctl/` ([#45]). It
  lists what would move with each file's mode, honours `--dry-run` and
  `--yes`, and moves by rename, so a `0600` backup stays `0600` and a
  directory keeps `0700`. A new directory
  that already exists is merged into; anything that would be overwritten
  stops the whole move before any file is touched. A `password_file` or
  `backup_dir` in `config.toml` that named the old directory is pointed at
  the new one, and the old directory is removed once empty.

## 0.4.0

Released 2026-09-27.

ENHANCEMENTS:

* **`view --raw` into a file or a pipe is byte-exact.** `mxfilter view N
  --raw > msg.eml` now saves the message exactly as the server holds it,
  8-bit and non-UTF-8 mail included; it used to be decoded as UTF-8, with
  anything undecodable replaced, and escaped. On a terminal, `--raw` is
  escaped as before.

* **`mxfilter restore --script NAME` restores over a named script** rather
  than always the active one ([#52]). It follows the same activation rule
  as every other change, and takes `--activate` too.
* **`mxfilter restore` refuses an empty FILE** unless `--allow-empty` is
  given ([#52]). Uploading one removes every rule, and an empty file is more
  often a truncated copy or the wrong path than a deliberate wipe.
* **mxfilter says it sees the Sieve stage only** ([#30]). Mail may first
  pass a DirectAdmin panel filter — an Exim filter that runs before Sieve
  and can drop a message before any Sieve rule sees it. mxfilter logs in as
  a mailbox and cannot read or change that filter. `mxfilter test` now says
  so, and the README's *A filtering stage mxfilter cannot see* explains
  what is known and what is not: whether accounts set up since MXRoute
  began phasing out DirectAdmin still have one is unconfirmed.

BUG FIXES:

* **Unicode direction overrides no longer disguise what a message says.**
  A sender could put an override or isolate (U+202A–U+202E,
  U+2066–U+2069) in a Subject, a From, or an attachment name to make
  `invoice_fdp.exe` display as `invoice_exe.pdf`. `messages`, `view`, and
  every other place that escapes control characters now print these as a
  visible `\u202e`-style escape too. The direction marks U+200E, U+200F,
  and U+061C still pass, since they cannot reorder text and right-to-left
  mail uses them.

* **`--script NAME` no longer switches the active script as a side
  effect** ([#53]). `add`, `from-message`, `remove-rule`, and `move-rule`
  used to activate whatever script they edited, so editing a spare script
  silently changed the one Sieve runs. Now a script is activated only when
  it already was the active one, when the account has no active script, or
  when `--activate` (new on those commands) asks for it. When a change goes
  to a script that stays inactive, mxfilter says so before uploading.
* **`mxfilter restore` on an account with no active script** now names
  `--script` as the way out instead of dead-ending ([#54]). With
  `--script NAME` the backup is restored and NAME activated — the recovery
  case.
* **`mxfilter restore` reads and checks FILE before connecting** ([#54]), so
  a mistyped path or an empty file is reported without a login first.
* **`mxfilter restore` expands `$VAR` / `${VAR}` in FILE** as well as `~`
  ([#54]), the same as the password-file path.
* **`backup_dir` expands `~` and `$VAR` / `${VAR}`** ([#50]) — in
  `config.toml`, in `MXROUTE_BACKUP_DIR`, and in `--backup-dir`. It was taken
  literally, so `backup_dir = "~/backups"` created a directory named `~`.
* **`source_folder` in `config.toml` takes effect** ([#63]). `--folder`
  carried a built-in `INBOX` default that outranked the config file, so the
  key was read and never used. `--folder` on `add`, `apply`,
  `from-message`, `messages`, and `view` now falls back to
  `MXROUTE_SOURCE_FOLDER` (new), then `source_folder`, then `INBOX`, and
  `mxfilter test` shows which one is in play.
* **`mxfilter test` reports the password as it turned out** ([#61]). It
  printed `set (via file)` before reading the password, so a file then
  refused for its mode was shown as set directly above the refusal. The
  password is now read first: an unusable one shows as `not usable`, with
  the reason below the settings, and an answered prompt shows as `set`
  rather than the `unset` it was before asking.
* **Folder names match exactly, except `INBOX`** ([#56]). Checking whether
  a folder exists, resolving the name you typed, and checking subscriptions
  all ignored case, so on a case-sensitive server `INBOX.lists` counted as
  the existing `INBOX.Lists`. They now follow RFC 3501: `INBOX` in any
  case, every other name exactly. When the folder you name is missing but
  one differing only in case exists, mxfilter warns and names both — so
  `--create-folder` no longer makes a second, differently cased folder
  without saying so — and a subscribe or folder-open error names it too.
* **`--create-folder` subscribes to the folder on the usual path too**
  ([#40]). When the server advertises the Sieve `mailbox` extension — as
  MXroute does — the rule used `fileinto :create` and nothing else, so the
  folder appeared only when the first message arrived, and nothing
  subscribed to it. Now mxfilter also creates the folder over IMAP and
  subscribes to it when the change is applied (`--no-subscribe` still
  skips the subscription), and keeps `:create` in the rule so Sieve
  recreates the folder if it is deleted later. With `--no-imap`, nothing
  changes. The plan now also says whether a folder it will create is to be
  subscribed to.

## 0.3.0

Released 2026-09-27.

FEATURES:

* **`mxfilter messages` lists the mail in a folder.** The newest first,
  20 by default (`--limit N`), with the UID first on each line, then when it
  arrived, its size, whether it is unread, flagged, replied to, deleted, or
  has an attachment, the sender, and the subject. `--folder` picks the
  folder; the criteria flags `add` and `apply` take (`--from`, `--subject`,
  `--match`, `--compare`, …) filter it the same way, or `--search` takes a
  raw IMAP search instead.

* **`mxfilter view UID` reads one message.** Its identifying headers, the
  plain-text body, and its attachments by name, type, and size.
  `--headers-only` prints every header; `--raw` prints the full source. A
  message with only HTML is shown as a rough text conversion, flagged as
  one. Viewing never marks a message read and never saves an attachment.
  Both commands, and the engine calls behind them, are available to any
  front-end, not just the command line.

* **Mail content cannot drive the terminal.** Control characters and escape
  sequences in headers, bodies, and attachment names print as visible
  `\xNN` escapes in `messages` and `view`, `--raw` included.

BUG FIXES:

* **`from-message` and `apply` escape control characters in the message
  headers they show**, as `messages` and `view` do. They used to print them
  raw, so a sender could put escape sequences on your terminal.

* **The Sieve diff, `show`, and `rules` escape control characters too.**
  A rule derived from a message carries that message's text into the
  diff, and a stored script can hold the same bytes, so both were a way
  for escape sequences to reach the terminal.

* **One message with a malformed encoded-word header no longer stops the
  whole command.** A Subject such as `=?utf-8?b?G=?=` made `apply` and
  `messages` fail outright; the header is now shown as its raw text.

NOTES:

* **`config.toml.example` documents the config file.** The TOML
  counterpart of `.env.example`: every key that takes effect, its
  default, and the same caveats — the password is never read from it, only
  `password_file` or `password_cmd`, and `backup_dir` does not expand `~`
  (#50).

## 0.2.0

Released 2026-09-27.

FEATURES:

* **`--env-file [PATH]` reads settings from a `.env` file.** Bare, it means
  `.env` in the current directory. Only `MXROUTE_*` lines are read, in the
  plain dotenv form — `KEY=VALUE`, optional `export`, `#` comments, one pair
  of quotes stripped, nothing interpolated. The file ranks between the
  flags and the environment, for the password as well as everything else,
  and the process environment is never modified. A file that sets
  `MXROUTE_PASSWORD` is refused unless it is mode `0600` or `0400`, and a
  line mxfilter cannot read is reported by number, never quoted.

* **`mxfilter test` says where each setting came from.** Host, user,
  password, IMAP, and Sieve each name their source — a flag, the env file,
  the environment, the config file, or the default — and a `Sources:` line
  lists what was read. The password line names its source and nothing
  else. The same record is on the resolved config for any other front-end.

* **`mxfilter move-rule NAME` reorders a rule without restating it** (#36).
  `--first`, `--last`, `--before OTHER`, or `--after OTHER`; only the
  position changes. The move is judged where the rule lands — what would
  stop it running, and what it would now stop — before the diff is shown,
  and the script is backed up and the move confirmed (`--yes`, `--dry-run`)
  like any other change. A move to where the rule already is sends nothing.

* **`mxfilter restore FILE` puts a backup back** (#13). It uploads the file
  byte for byte over the active script, and only that script. It shows the
  raw diff against what the server has now, backs the current script up
  first, has the server validate the file, and asks before replacing
  anything (`--yes`, `--dry-run`). It works over a script mxfilter cannot
  parse — the one deliberate exception to the merge-only rule, recorded in
  [ADR 0005][adr5].

* **Folder subscription is a setting you can see and change** (#42).
  `mxfilter subscribe FOLDER` and `mxfilter unsubscribe FOLDER` show or hide
  an existing folder in webmail, with the usual folder-name normalization
  and `--dry-run`. `folders` marks the folders that exist but are not
  subscribed, and `test` reports how many are subscribed and names the
  rest. Nothing is judged: an unsubscribed folder may be exactly what you
  wanted. Warnings that used to end "subscribe to it in your mail client"
  now name the `mxfilter subscribe` command instead.

ENHANCEMENTS:

* **A password-file path expands `~` and environment variables** (#8).
  `password_file = "~/pw"` used to fail naming the literal `~/pw`, which
  read as a missing file. `~`, `$VAR`, and `${VAR}` now expand in every
  place a password file can be named — the flag, `MXROUTE_PASSWORD_FILE`,
  and the config file. An unset variable is left as written, so the error
  names it.

* **`from-message` shows the message before it derives anything.** Date,
  From, To, Subject, and List-Id when present, decoded. The UID is dug out
  of webmail by hand, so a mistyped digit used to build a filter from the
  wrong message and then move mail on it — with nothing on screen to
  contradict you, since the only output was the derived criteria.

  It earns its place when the UID is right, too: seeing `To:` reveals that
  a message arrived at an alias, which is often the criterion you actually
  wanted rather than the `From:` derived by default.

* **The diff shows the change, not the reformatting.** Merging re-renders
  the whole script through `sievelib`, so the first change against a
  Roundcube-authored script moved almost every line — 29 of them on a
  25-line script, with the one new rule buried inside. The diff is now taken
  against a normalised copy of the original, so only the real change shows.

  Reformatting still happens on upload, so it is **reported rather than
  hidden**: a one-line note appears above the diff the first time, and stops
  once the script is already in this formatting. Rule bodies are unchanged
  either way ([ADR 0002](adr/0002-non-destructive-script-merge.md)), and
  neither the backup nor what is uploaded is affected — normalisation is a
  display concern only.

BUG FIXES:

* **A failed ManageSieve connection no longer calls typed values the
  default** (#55). With `--sieve-port 1 --sieve-tls none` the hint said
  "1 + none is the RFC 5804 / Dovecot default". It now says so only when
  both came from the default, and otherwise names where each came from.
  The snapshot suite also refuses `MXFILTER_UPDATE_SNAPSHOTS=1` under CI,
  where it would have rewritten every snapshot and passed unconditionally.

* **Bulk IMAP operations are chunked** (#24). Every matched UID used to go
  into a single MOVE, COPY, STORE, EXPUNGE, or header FETCH, so a large
  pass was one command line tens of kilobytes long — which servers may
  reject. Only the `--max-messages` default of 500 kept that from
  happening, by accident, so raising the cap for a big cleanup removed a
  protection nobody knew about. Work now goes out 250 UIDs at a time,
  independent of the cap. A failure part-way reports how many messages
  were fully processed, and whether re-running is safe: it is, except on a
  server without `MOVE`, where the failed batch may already have been
  copied and would be copied again.

* **`--no-subscribe` without `--create-folder` is refused** (#43). It only
  ever affected a folder the run created, so on its own it was accepted and
  did nothing. It is now a usage error that points at `mxfilter
  unsubscribe` for hiding a folder that already exists.

* **`--create-folder` no longer creates the folder before showing the
  change.** The folder was made over IMAP while the change was still being
  worked out — before the diff, before any confirmation — so an abort, a
  rejected script, or a failed merge left a stray folder behind. It is now
  announced with the plan and created on execute: for `add` and
  `from-message`, after CHECKSCRIPT accepts the script; for `apply`, after
  you confirm. An `apply` with no
  matching mail no longer creates the folder at all, and says so.

* **A rule that leaves mail where it is no longer offers to change it.**
  `add --keep` alone, or `--fileinto` naming the folder the mail is already
  in, used to search existing mail and then ask "Flag N message(s)?" about a
  pass that flagged nothing. The existing-mail pass is now skipped, with a
  line saying why.

* **The missing-extension warning covers a `default_folder` too.** A rule
  filing into the config file's `default_folder` needs Sieve `fileinto`
  exactly as one given `--fileinto` does, but only the flag was checked, so
  a server without it gave no warning before the upload.

NOTES:

* **The work now lives in an engine, not the CLI.** Everything mxfilter
  does moved out of `cli.py` into `mxfilter/engine.py`, which takes plain
  values, never prints or prompts, and splits every change into a read-only
  plan and a separate execute step. The CLI is now only argument parsing and
  rendering, so a terminal UI or other front-end can drive the same engine.
  No command, flag, message, or exit code changed.

## 0.1.0

Released 2026-08-14. The first tagged version; everything below is the work
up to that point rather than a set of changes against a predecessor.

**`v0.y.z` means alpha.** Per the global `git.md`, a zero major says breakage
is expected and the `y.z` split is deliberately loose. This tag is a marker
on history, not a stability promise, and it **publishes nothing** — there is
no registry and no release pipeline (see [RELEASING.md](RELEASING.md)).

Two names in here are already known to be wrong and are expected to change:
the distribution is called `mxfilter` and the repo `mxroute-email-filters`,
while the tool now manages settings as well as filters and is being pointed
at providers other than MXroute. Tracked as
[#45](https://github.com/harleypig/mailctl/issues/45). Nothing
being published is what keeps that cheap.

FEATURES:

* **Sieve rules over ManageSieve.** Build a rule from criteria flags
  (`--from`, `--to`, `--cc`, `--subject`, `--list-id`, `--header NAME=VALUE`,
  with `--match any|all` and `--compare contains|is|matches`), merge it into
  the account's **active** script, validate it server-side with `CHECKSCRIPT`,
  and activate it. Subcommands: `add`, `from-message`, `apply`, `remove-rule`,
  `list`, `show`, `folders`, `test`.
* **The retroactive pass over mail already delivered.** Sieve only ever runs
  on new incoming mail, so the same criteria are translated to IMAP `SEARCH`
  and applied to messages already in the mailbox — `MOVE` where the server
  advertises it, `COPY` + `\Deleted` + `EXPUNGE` where it does not. One
  criteria model drives both outputs, which is what keeps the Sieve rule and
  the retroactive pass in agreement.
* **Non-destructive merging.** The existing active script is parsed and merged
  into, never overwritten, so filters written in webmail survive. A parse
  failure is a hard stop, never a fall-back to overwrite
  ([ADR 0002](adr/0002-non-destructive-script-merge.md)).
* **Roundcube rule names are preserved.** Both `# rule:[NAME]` (Roundcube's
  managesieve plugin) and `# Filter: NAME` (`sievelib`) are read, and
  Roundcube's dialect is written — so the webmail and this tool co-edit one
  script instead of mangling each other's names.
* **Runtime discovery.** Sieve capabilities, the active script name, and the
  folder hierarchy delimiter are read from the server rather than hardcoded,
  so `Lists/News` and `INBOX.Lists.News` resolve to whichever spelling the
  account actually uses.

ENHANCEMENTS:

* **Placement control on `add` and `from-message` — `--first`, `--last`,
  `--before NAME`, `--after NAME`.** A rule used to be appended and nothing
  else, which is the wrong default once order matters: the first matching
  rule that carries `stop` wins, so where a rule goes decides whether it
  ever fires. The flags are mutually exclusive; `--last` remains the default.

  Two things worth knowing. With `--replace`, a placement flag **moves** the
  rule and no flag leaves it where it was — an explicit placement is an
  instruction, and quietly ignoring it would be the same silent success
  these warnings exist to remove. And `--before` / `--after` match a rule
  name **exactly**: no case folding, no whitespace forgiveness, and an error
  listing the known names if nothing matches. Note that Roundcube's
  `# rule:[Name ]` marker parses with the trailing space stripped, so a name
  copied verbatim out of a script is not always the name the script holds.

* **`mxfilter rules` — see what is already there, in evaluation order.**
  Lists the active script's rules in the order the server runs them, marks
  which carry `stop`, and reports any rule an earlier one makes unreachable.
  Sieve is order-dependent and `stop` ends evaluation, so a rule appended to
  the end can be dead the moment it is written — and `add` reported success
  either way. `add` now warns before the diff, since a diff can show what
  changes but not that the change lands after a rule that stops.

  Findings come in two tiers and the split is deliberate: `!` is decided, `?`
  is worth checking. Only substring containment on one header, with
  comparable match types and Sieve's default comparator, decides anything —
  a glob, a multi-condition `allof`, an explicit `:comparator`, a non-ASCII
  key, or a condition outside the model can never be more than a suspicion.
  Asserting that a live rule is dead is worse than staying quiet.

* **`mxfilter backup` — save the active script on demand.** Fetches the active
  script and writes it to a file, changing nothing on the server. The file is
  the server's **exact bytes**: no banner lines, nothing reformatted, no
  newline translated. That distinction is the point of the command —
  `mxfilter show` decorates its output with `# ---- name ----` and
  `# ---- N rule(s): ...` for a reader, so redirecting `show` to a file
  produces something that looks like a backup and cannot be restored, which is
  what [docs/VERIFYING.md](docs/VERIFYING.md) step 3 used to tell people to
  do. `--output PATH` overrides the location: a PATH ending in `/`, or naming
  a directory that already exists, means "write the default filename in here";
  anything else is the exact file to write. Written mode `0600` in a directory
  created `0700` — a Sieve script is not a credential, but it does say who the
  user corresponds with and how they sort it. `--dry-run` reports the file it
  would write and writes nothing.
* **Backups now default to the config directory** — usually
  `~/.config/mxfilter/backups`, or `$XDG_CONFIG_HOME/mxfilter/backups` — in
  place of `$XDG_STATE_HOME/mxfilter/backups`. XDG would call a backup *state*
  rather than config, and this is a deliberate departure from that rather than
  an XDG-endorsed reading: a backup the user cannot find is not a backup, and
  the config directory is the one mxfilter path they already know, having put
  `config.toml` in it. The automatic pre-upload backup and `mxfilter backup`
  share the one location, so there is no second directory to look in.
  `--backup-dir` and `MXROUTE_BACKUP_DIR` override it exactly as before. **Any
  backups already under `~/.local/state/mxfilter/backups` stay there** —
  nothing moves them.
* **Still no restore command.** The file is the server's exact bytes, and
  putting one back needs another ManageSieve client (`sieve-connect`, or a
  panel filter UI that exposes a raw import). `backup --help` says so, and a
  `restore` subcommand is tracked in
  [#13](https://github.com/harleypig/mailctl/issues/13): it is a write path
  against a live account and deserves its own confirmation flow and tests.
* **A password file source.** `--password-file PATH`,
  `MXROUTE_PASSWORD_FILE`, and `password_file` in the config file read the
  credential from a file, which — unlike an environment variable — can be
  closed to everyone but its owner. mxfilter **refuses** to read a file any
  group or other bit is set on (so `0600` and `0400` pass, `0644` does not),
  naming the path, the mode, and the `chmod` that fixes it, and never opening
  the file — the rule `libpq` applies to `~/.pgpass`, but said out loud
  rather than by silently ignoring the file. On WSL the file must live on
  the Linux filesystem, since a Windows mount reports `0777` whatever it is
  set to. Exactly one trailing newline is stripped and nothing else is — a
  trailing space can be part of a password. `mxfilter test` reports
  `set (via file)`.
* **`--password VALUE` (`-p`), the least safe source.** Added by request, and
  warned about on stderr the way `mysql` does: an argument is visible in the
  process list to every user on the machine, and the shell has already
  written it to history. Prefer `--password-file` or `MXROUTE_PASSWORD_FILE`.
  This supersedes the earlier note that there is deliberately no
  `--password` flag.
* **The three credential flags are mutually exclusive.** `--password-file`,
  `--password-cmd`, and `--password` are three equally explicit instructions
  with no natural ranking, so argparse rejects a second one rather than
  picking a winner the user would have to have memorised.

BUG FIXES:

* **A folder mxfilter created was not subscribed, so webmail could not see
  it.** IMAP subscription is a separate operation from `CREATE`, and
  Roundcube renders `LSUB` rather than `LIST` — so `--create-folder` made a
  folder that existed, received mail, and was invisible in the client the
  user actually opens. Nothing was lost, which is worse than an error: the
  command printed success and the mail was simply somewhere nobody looks.

  `--create-folder` now subscribes, and verifies it by re-reading the
  subscription list rather than trusting the server's OK. **`--no-subscribe`
  declines**, for the real case of a folder that should take mail out of the
  inbox without appearing in the sidebar — and it says so at the time, since
  a silent opt-out would reproduce the original bug for whoever finds the
  flag in a saved command line later.

  A subscribe that fails is a warning, not a failure: the folder exists and
  mail will arrive there, so aborting would leave an invisible folder with
  no rule and nothing filed, which is strictly worse.

  **Note this does not cover the `fileinto :create` path**, which is what
  `add --create-folder` uses whenever the server advertises the `mailbox`
  extension — there the folder is made by the server at delivery time, and
  whether it is subscribed is unknown. mxfilter now says so; issue #40 is
  where it gets settled.

* **The password resolution order was inverted for flags.**
  `MXROUTE_PASSWORD` beat an explicit `--password-cmd`, contradicting the
  `CLI flag > environment > config file > default` rule the rest of the
  settings follow. The hazard was concrete: with `MXROUTE_PASSWORD` exported
  for one account, running `--password-cmd` against a **different** account
  authenticated as the first one — the wrong mailbox, silently, with no error
  anywhere. The order is now, highest first: an explicit flag →
  `MXROUTE_PASSWORD_FILE` → `MXROUTE_PASSWORD_CMD` → `MXROUTE_PASSWORD` →
  `password_file` → `password_cmd` (config file) → the interactive prompt. A
  flag typed for this run beats an ambient variable, and a literal value
  never beats an instruction about where to fetch one.

NOTES:

* **Nothing here has run against a live MXroute account.** The 347-test suite
  is entirely offline, and the live tier (`tests/live/`) is gated behind
  `MXFILTER_LIVE` and has never been exercised.
  [docs/VERIFYING.md](docs/VERIFYING.md) is the ordered first-run procedure,
  from commands that touch nothing up to ones that move mail.
* **Safety defaults.** `--dry-run` on every mutating command; the active
  script is backed up before every upload; the retroactive pass always
  previews and confirms; `--max-messages` (default 500) refuses an
  over-cap batch outright rather than processing a partial set that would
  read as complete.
* **Credentials never reach output.** The password is wrapped in a `Secret`
  that renders `<redacted>` from both `__str__` and `__repr__`, so no
  `print`, f-string, `%s`, or traceback frame can disclose it; `reveal()` is
  the only way out and its call sites are pinned by a test. `--password`
  exists but is the least safe source and warns for the reason above —
  prefer `--password-file`, `MXROUTE_PASSWORD_FILE`, or
  `MXROUTE_PASSWORD_CMD`.
* **MXroute refusals are tiered by confidence.** `redirect` is refused
  because MXroute documents disabling it; `notify` and `vacation` are refused
  as a conservative choice of ours, and say so rather than implying a
  documented restriction.
* CI runs `ruff check`, `ruff format --check`, and `pytest` on every pull
  request and on pushes to `master`; both checks are required by the branch
  ruleset.

[adr5]: adr/0005-restore-may-replace-an-unparseable-script.md
[#5]: https://github.com/harleypig/mailctl/issues/5
[#158]: https://github.com/harleypig/mailctl/issues/158
[#159]: https://github.com/harleypig/mailctl/issues/159
[#53]: https://github.com/harleypig/mailctl/issues/53
[#52]: https://github.com/harleypig/mailctl/issues/52
[#54]: https://github.com/harleypig/mailctl/issues/54
[#50]: https://github.com/harleypig/mailctl/issues/50
[#63]: https://github.com/harleypig/mailctl/issues/63
[#61]: https://github.com/harleypig/mailctl/issues/61
[#30]: https://github.com/harleypig/mailctl/issues/30
[#56]: https://github.com/harleypig/mailctl/issues/56
[#40]: https://github.com/harleypig/mailctl/issues/40
[#45]: https://github.com/harleypig/mailctl/issues/45
[#82]: https://github.com/harleypig/mailctl/issues/82
[#89]: https://github.com/harleypig/mailctl/issues/89
[#90]: https://github.com/harleypig/mailctl/issues/90
[#91]: https://github.com/harleypig/mailctl/issues/91
[#92]: https://github.com/harleypig/mailctl/issues/92
[#106]: https://github.com/harleypig/mailctl/issues/106
[#99]: https://github.com/harleypig/mailctl/issues/99
[#85]: https://github.com/harleypig/mailctl/issues/85
[#102]: https://github.com/harleypig/mailctl/issues/102
[ADR 0006]: adr/0006-two-layer-component-and-provider-architecture.md
[#95]: https://github.com/harleypig/mailctl/issues/95
[#97]: https://github.com/harleypig/mailctl/issues/97
[#116]: https://github.com/harleypig/mailctl/issues/116

[#117]: https://github.com/harleypig/mailctl/issues/117
[#118]: https://github.com/harleypig/mailctl/issues/118
[#119]: https://github.com/harleypig/mailctl/issues/119
[#129]: https://github.com/harleypig/mailctl/pull/129
[#130]: https://github.com/harleypig/mailctl/pull/130
[#133]: https://github.com/harleypig/mailctl/issues/133
[#134]: https://github.com/harleypig/mailctl/issues/134
[#135]: https://github.com/harleypig/mailctl/issues/135
[#137]: https://github.com/harleypig/mailctl/issues/137
[#154]: https://github.com/harleypig/mailctl/issues/154
[#150]: https://github.com/harleypig/mailctl/issues/150
[#101]: https://github.com/harleypig/mailctl/issues/101
[#152]: https://github.com/harleypig/mailctl/issues/152
[#18]: https://github.com/harleypig/mailctl/issues/18
[#19]: https://github.com/harleypig/mailctl/issues/19
[#153]: https://github.com/harleypig/mailctl/issues/153
[#155]: https://github.com/harleypig/mailctl/issues/155
[#147]: https://github.com/harleypig/mailctl/issues/147
[#7]: https://github.com/harleypig/mailctl/issues/7
[#49]: https://github.com/harleypig/mailctl/issues/49
[#9]: https://github.com/harleypig/mailctl/issues/9
[#148]: https://github.com/harleypig/mailctl/issues/148
[#149]: https://github.com/harleypig/mailctl/issues/149
[#151]: https://github.com/harleypig/mailctl/issues/151
[#168]: https://github.com/harleypig/mailctl/issues/168
[#175]: https://github.com/harleypig/mailctl/issues/175
[#157]: https://github.com/harleypig/mailctl/issues/157
[#160]: https://github.com/harleypig/mailctl/issues/160
[#51]: https://github.com/harleypig/mailctl/issues/51
[#109]: https://github.com/harleypig/mailctl/issues/109
[#183]: https://github.com/harleypig/mailctl/issues/183
[#21]: https://github.com/harleypig/mailctl/issues/21
[#39]: https://github.com/harleypig/mailctl/issues/39
[#188]: https://github.com/harleypig/mailctl/issues/188
[#192]: https://github.com/harleypig/mailctl/issues/192
[#196]: https://github.com/harleypig/mailctl/issues/196
[#10]: https://github.com/harleypig/mailctl/issues/10
[#230]: https://github.com/harleypig/mailctl/issues/230
[#229]: https://github.com/harleypig/mailctl/issues/229
[#27]: https://github.com/harleypig/mailctl/issues/27
[#231]: https://github.com/harleypig/mailctl/issues/231
[#232]: https://github.com/harleypig/mailctl/issues/232
[#219]: https://github.com/harleypig/mailctl/issues/219
[#216]: https://github.com/harleypig/mailctl/issues/216
[#205]: https://github.com/harleypig/mailctl/issues/205
[#208]: https://github.com/harleypig/mailctl/issues/208
[#212]: https://github.com/harleypig/mailctl/issues/212
[#204]: https://github.com/harleypig/mailctl/issues/204
[#258]: https://github.com/harleypig/mailctl/issues/258
[#259]: https://github.com/harleypig/mailctl/issues/259
[#303]: https://github.com/harleypig/mailctl/issues/303
[#257]: https://github.com/harleypig/mailctl/issues/257
[#261]: https://github.com/harleypig/mailctl/issues/261
[#265]: https://github.com/harleypig/mailctl/issues/265
[#243]: https://github.com/harleypig/mailctl/issues/243
[#242]: https://github.com/harleypig/mailctl/issues/242
[#307]: https://github.com/harleypig/mailctl/issues/307
[#308]: https://github.com/harleypig/mailctl/issues/308
[#279]: https://github.com/harleypig/mailctl/issues/279
[#330]: https://github.com/harleypig/mailctl/issues/330
[#331]: https://github.com/harleypig/mailctl/issues/331
[#332]: https://github.com/harleypig/mailctl/issues/332
[#280]: https://github.com/harleypig/mailctl/issues/280
[#341]: https://github.com/harleypig/mailctl/issues/341
[#282]: https://github.com/harleypig/mailctl/issues/282
[#283]: https://github.com/harleypig/mailctl/issues/283
[#346]: https://github.com/harleypig/mailctl/issues/346
[#347]: https://github.com/harleypig/mailctl/issues/347
[#350]: https://github.com/harleypig/mailctl/issues/350
[#351]: https://github.com/harleypig/mailctl/issues/351
[#349]: https://github.com/harleypig/mailctl/issues/349
[#352]: https://github.com/harleypig/mailctl/issues/352
[#362]: https://github.com/harleypig/mailctl/issues/362
[#364]: https://github.com/harleypig/mailctl/issues/364
[#373]: https://github.com/harleypig/mailctl/issues/373
[#374]: https://github.com/harleypig/mailctl/issues/374
[#375]: https://github.com/harleypig/mailctl/issues/375
[#376]: https://github.com/harleypig/mailctl/issues/376
[#377]: https://github.com/harleypig/mailctl/issues/377
[#378]: https://github.com/harleypig/mailctl/issues/378
[#379]: https://github.com/harleypig/mailctl/issues/379
[#380]: https://github.com/harleypig/mailctl/issues/380
[#381]: https://github.com/harleypig/mailctl/issues/381
[#383]: https://github.com/harleypig/mailctl/issues/383
[#384]: https://github.com/harleypig/mailctl/issues/384
[#401]: https://github.com/harleypig/mailctl/issues/401
[#402]: https://github.com/harleypig/mailctl/issues/402
[#403]: https://github.com/harleypig/mailctl/issues/403
[#404]: https://github.com/harleypig/mailctl/issues/404
[#407]: https://github.com/harleypig/mailctl/issues/407
[#439]: https://github.com/harleypig/mailctl/issues/439
[#440]: https://github.com/harleypig/mailctl/issues/440
[#466]: https://github.com/harleypig/mailctl/issues/466
[#485]: https://github.com/harleypig/mailctl/issues/485
[#455]: https://github.com/harleypig/mailctl/issues/455
[#445]: https://github.com/harleypig/mailctl/issues/445
[#456]: https://github.com/harleypig/mailctl/issues/456
[#457]: https://github.com/harleypig/mailctl/issues/457
[#458]: https://github.com/harleypig/mailctl/issues/458
[#432]: https://github.com/harleypig/mailctl/issues/432
[#433]: https://github.com/harleypig/mailctl/issues/433
[#463]: https://github.com/harleypig/mailctl/issues/463
[#465]: https://github.com/harleypig/mailctl/issues/465
[#482]: https://github.com/harleypig/mailctl/issues/482
[#472]: https://github.com/harleypig/mailctl/issues/472
[#489]: https://github.com/harleypig/mailctl/issues/489
[#442]: https://github.com/harleypig/mailctl/issues/442
[#473]: https://github.com/harleypig/mailctl/issues/473
[#436]: https://github.com/harleypig/mailctl/issues/436
[#453]: https://github.com/harleypig/mailctl/issues/453
[adr10]: adr/0010-one-published-image-for-every-interface.md
[#388]: https://github.com/harleypig/mailctl/issues/388
[api]: docs/API.md
[tui]: docs/TUI.md
[codes]: docs/ERROR-CODES.md
[docs-index]: docs/README.md
[#499]: https://github.com/harleypig/mailctl/issues/499
[#742]: https://github.com/harleypig/mailctl/issues/742
[#533]: https://github.com/harleypig/mailctl/issues/533
[#762]: https://github.com/harleypig/mailctl/issues/762
[#773]: https://github.com/harleypig/mailctl/issues/773
[#535]: https://github.com/harleypig/mailctl/issues/535
[#536]: https://github.com/harleypig/mailctl/issues/536
[#537]: https://github.com/harleypig/mailctl/issues/537
[#538]: https://github.com/harleypig/mailctl/issues/538
[#539]: https://github.com/harleypig/mailctl/issues/539
[#540]: https://github.com/harleypig/mailctl/issues/540
[#541]: https://github.com/harleypig/mailctl/issues/541
[#542]: https://github.com/harleypig/mailctl/issues/542
[#543]: https://github.com/harleypig/mailctl/issues/543
[#785]: https://github.com/harleypig/mailctl/issues/785
[#747]: https://github.com/harleypig/mailctl/issues/747
[#503]: https://github.com/harleypig/mailctl/issues/503
[#502]: https://github.com/harleypig/mailctl/issues/502
[#497]: https://github.com/harleypig/mailctl/issues/497
[#509]: https://github.com/harleypig/mailctl/issues/509
[#527]: https://github.com/harleypig/mailctl/issues/527
[#544]: https://github.com/harleypig/mailctl/issues/544
[#547]: https://github.com/harleypig/mailctl/issues/547
[#548]: https://github.com/harleypig/mailctl/issues/548
[#584]: https://github.com/harleypig/mailctl/issues/584
[#623]: https://github.com/harleypig/mailctl/issues/623
[#634]: https://github.com/harleypig/mailctl/issues/634
[#624]: https://github.com/harleypig/mailctl/issues/624
[#616]: https://github.com/harleypig/mailctl/issues/616
[#625]: https://github.com/harleypig/mailctl/issues/625
[#632]: https://github.com/harleypig/mailctl/issues/632
[#636]: https://github.com/harleypig/mailctl/issues/636
[#612]: https://github.com/harleypig/mailctl/issues/612
[#597]: https://github.com/harleypig/mailctl/issues/597
[#609]: https://github.com/harleypig/mailctl/issues/609
[#551]: https://github.com/harleypig/mailctl/issues/551
[#507]: https://github.com/harleypig/mailctl/issues/507
[#508]: https://github.com/harleypig/mailctl/issues/508
[#506]: https://github.com/harleypig/mailctl/issues/506
[#505]: https://github.com/harleypig/mailctl/issues/505
[#504]: https://github.com/harleypig/mailctl/issues/504
[#510]: https://github.com/harleypig/mailctl/issues/510
[#498]: https://github.com/harleypig/mailctl/issues/498
[#511]: https://github.com/harleypig/mailctl/issues/511
[#512]: https://github.com/harleypig/mailctl/issues/512
[#513]: https://github.com/harleypig/mailctl/issues/513
[#514]: https://github.com/harleypig/mailctl/issues/514
[#515]: https://github.com/harleypig/mailctl/issues/515
[#519]: https://github.com/harleypig/mailctl/issues/519
[#520]: https://github.com/harleypig/mailctl/issues/520
[#530]: https://github.com/harleypig/mailctl/issues/530
[#579]: https://github.com/harleypig/mailctl/issues/579
[#521]: https://github.com/harleypig/mailctl/issues/521
[#523]: https://github.com/harleypig/mailctl/issues/523
[#524]: https://github.com/harleypig/mailctl/issues/524
[#526]: https://github.com/harleypig/mailctl/issues/526
[#608]: https://github.com/harleypig/mailctl/issues/608
[#635]: https://github.com/harleypig/mailctl/issues/635
[#646]: https://github.com/harleypig/mailctl/issues/646
[#645]: https://github.com/harleypig/mailctl/issues/645
[#652]: https://github.com/harleypig/mailctl/issues/652
[#655]: https://github.com/harleypig/mailctl/issues/655
[#663]: https://github.com/harleypig/mailctl/issues/663
[#680]: https://github.com/harleypig/mailctl/issues/680
[#679]: https://github.com/harleypig/mailctl/issues/679
[#666]: https://github.com/harleypig/mailctl/issues/666
[#690]: https://github.com/harleypig/mailctl/issues/690
[#696]: https://github.com/harleypig/mailctl/issues/696
[#681]: https://github.com/harleypig/mailctl/issues/681
[#683]: https://github.com/harleypig/mailctl/issues/683
[#647]: https://github.com/harleypig/mailctl/issues/647
[#693]: https://github.com/harleypig/mailctl/issues/693
[#694]: https://github.com/harleypig/mailctl/issues/694
[CVE-2026-115559]: https://www.cve.org/CVERecord?id=CVE-2026-115559
[GHSA-m36c-mjgf-j579]: https://github.com/tonioo/sievelib/security/advisories/GHSA-m36c-mjgf-j579
[#599]: https://github.com/harleypig/mailctl/issues/599
[#600]: https://github.com/harleypig/mailctl/issues/600
[#704]: https://github.com/harleypig/mailctl/issues/704
[#711]: https://github.com/harleypig/mailctl/issues/711
[#591]: https://github.com/harleypig/mailctl/issues/591
[#639]: https://github.com/harleypig/mailctl/issues/639
[#598]: https://github.com/harleypig/mailctl/issues/598
[#529]: https://github.com/harleypig/mailctl/issues/529
[#689]: https://github.com/harleypig/mailctl/issues/689
[#725]: https://github.com/harleypig/mailctl/issues/725
[#731]: https://github.com/harleypig/mailctl/issues/731
[#621]: https://github.com/harleypig/mailctl/issues/621
[#723]: https://github.com/harleypig/mailctl/issues/723
[#724]: https://github.com/harleypig/mailctl/issues/724
