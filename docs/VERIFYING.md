# Verifying mailctl against a real mailbox

**Reads, dry runs, and five ways of changing something have been run
against a live MXroute account, on test mail and test filters only;
flagging and discarding mail have not.** The probes, listings, and
`--dry-run` plans have run against one real account, and a read-only check
(`make livecheck`) repeats them without changing anything. The changes ran
through the live write tests, which touch only folders, messages, and
filters they made themselves, and which put the account back as it was by
their own means, not with mailctl:

* **Saving a filter** (step 5), on 2026-10-31 and again on 2026-11-01:
  `mailctl filter add` backed up the active filter set, merged a new filter
  into it, and uploaded it. That filter matched nothing and only kept mail,
  so it never filed a message.
* **Moving mail** with `filter apply` (step 6), on 2026-11-01: one message
  the test put in its own scratch folder, moved into a new folder under it.
* **Creating a folder** with `folder create`, on 2026-11-01: the folder was
  made and subscribed to.
* **Removing a filter** with `filter remove`, on 2026-11-01: it took out the
  filter `filter add` had just put in and left every other filter in place,
  in the same order.
* **Putting a backup back** with `filterset restore`, on 2026-11-01: the
  filter set on the server was byte for byte the backup `filterset backup`
  had saved.

Each passed. Afterwards the account held none of the test's folders, and the
same filter set was still the active one.

Flagging or discarding mail with `filter apply` has been tested only offline
and against a throwaway local mail server, never against a real mailbox. And
everything above ran once, on one account, on mail nobody needed. So step 6
and the recovery steps at the end are still close to a **first-run
procedure**, not a regression checklist: they have worked on test mail, and
you are finding out whether they work on yours. Step 5 has worked twice, on
one account, and is worth checking as carefully as if it had not.

Work through the steps **in order**. They are arranged from *touches nothing*
to *cannot be undone*, so you can stop at any point and have changed nothing
you did not mean to.

Two things to hold on to the whole way down:

* **Moving mail is recoverable. Expunging is not.** A move leaves the message
  intact in another folder, and you can move it back. `--discard` expunges it
  from the server, and there is nothing to undo.
* **Use a scratch folder for first runs.** Not Trash — a client or the server
  may empty Trash on a schedule, which turns a reversible move into a
  permanent deletion without asking you.

## Before you start

Set `host`, `user`, and a password source, per [Configure][config]. Have
your webmail open in a browser tab; several steps ask you to confirm
something there.

**Coming from `mxfilter`?** Run `mailctl config migrate --dry-run`, then
`mailctl config migrate`, and rename any `MXROUTE_*` variable to
`MAILCTL_*` first. The old names are not read, and every command below warns
until the move is done.

Any one source will do for a first run: `MAILCTL_PASSWORD_CMD`, a
`--password-file` whose mode is `0600` (on the Linux filesystem — a Windows
mount reports `0777` and is refused), `MAILCTL_PASSWORD`, or nothing at all,
which prompts.

## 1. `mailctl config test`, then `mailctl server test` — touches nothing

```bash
mailctl config test
```

This answers one question: does your configuration work? It connects to
both services, logs in, and exits. It writes nothing anywhere, and exits
non-zero if either service cannot be reached.

**You should see**, in this order:

* The settings, `Sources:` through `Folder:`: where settings were read from,
  the provider, `Host`, `User`, `Password`, the two endpoints, and the folder
  mail commands read. Each says where its value came from. `Password:` reads
  `set` or `unset` and names the source, never the value. `unset` is fine —
  it means you will be prompted.
* `IMAP: connected`, then the delimiter, the folder count, any folders that
  exist but are not subscribed, `MOVE`, `UIDPLUS`, and `FILTER=SIEVE`.
* `ManageSieve: connected`, one line. Where the filter server cannot be
  reached it reads `ManageSieve: failed -- see the error below`, and the
  error is the last thing on the screen.

When both say `connected`, run the full report:

```bash
mailctl server test
```

It prints the same settings and IMAP section, and then:

* `Baseline:`, one line, only if you have saved a baseline for this host.
  If the password is refused during this check, the test ends here, before
  the filter server's own section, and exits 1.
* `ManageSieve: connected`, then `Sieve extensions`, one table in
  alphabetical order: every extension the server lists plus every one
  mailctl knows, each `available` or `unavailable` — read from the server,
  not assumed. An available one also says `enabled`, or `disabled (...)`
  naming where `disabled_extensions` came from; an unavailable one says
  nothing more. A `*` marks the extensions mailctl's own filters can need.
  **`fileinto` and `imap4flags` must say `available` and `enabled`** — those
  are what an ordinary filter needs. `mailbox` saying `available enabled`
  means Sieve can create the target folder itself. If one says `disabled`
  and you did not mean it to, the source in brackets is where to look.
* `active script:` followed by a name, or `(none)`. Write the name down; that
  is the script mailctl will edit.
* `Servers:`, only if mailctl does not recognise a server's software.
* One `Note:` heading, with each note under it as a `-` item: the first is
  about `redirect`, the second about a panel filter that may run before
  Sieve.

**Expect `FILTER=SIEVE: no`.** That is the Dovecot plugin that would let the
server apply a Sieve script to old mail itself. It is experimental and off by
default, so its absence is normal and nothing is wrong. mailctl does its own
client-side pass either way and has no code path that uses it.

**Note what `MOVE` says.** `MOVE: yes` means moves are atomic. `MOVE: no
(COPY+EXPUNGE)` means mailctl copies, marks deleted, and expunges as three
steps; if that sequence breaks partway you get duplicates, not lost mail, but
it is worth knowing before step 6.

**Stop if:**

* You never reach `IMAP: connected`. IMAP is tried first, so a failure there
  means ManageSieve was never tried at all. Check `Host`, `User`, and the
  IMAP endpoint in the settings above it.
* You reach `IMAP: connected` but never `ManageSieve: connected`. The error
  names the port and TLS mode it used and says plainly that MXroute
  documents neither. Try `mailctl config test --sieve-tls ssl`, then
  `--sieve-port` with something else, then ask MXroute support.
* Authentication fails on either service. The username must be the **full
  email address**, not the part before the `@`.
* `fileinto` says `unavailable`. Do not continue; a filter that files
  mail is the whole point, and the server would reject the script.

## 2. `mailctl folder list` — read-only

```bash
mailctl folder list
```

**You should see** `Hierarchy delimiter: '<char>'`, a folder count, and every
folder name, one per line, exactly as the server spells them.

**This is the step that settles the guesses.** [MXroute specifics][observed]
lists two things as observed on one server but not promised, and this output
is what makes them facts for your account. Check both:

* **Is the delimiter `.`?** If the listing looks like `INBOX.Lists.News`, yes.
  If it looks like `Lists/News`, your server is not Maildir++ and the folder
  examples in [USAGE.md][usage] need reading with that substitution.
* **Is there an `INBOX.spam`, and is it lowercase?** It may be `INBOX.Spam`,
  `INBOX.Junk`, or absent entirely. MXroute [removed the panel
  option][blog-spam] that delivered spam to `INBOX.spam`, so a newer account
  may never have had one; [MXroute specifics][spam-option] summarizes why.
  **Whatever appears here is the truth for your account.** Copy the spelling
  exactly if you ever file into it.

**Stop if** the folder count is 1 or the list is missing folders you can see
in webmail. Something is wrong with the account or the connection, and every
later step depends on this list being complete.

## 3. `mailctl filterset list` and `mailctl filterset backup` — read-only, and save a copy

**Do this before anything that writes.** Save the current active script:

```bash
mailctl filterset list
mailctl filterset backup
```

**You should see** `mailctl filterset list` print one line per script, with
`*` and `(active)` marking the active one, and then one line from `backup`:

```text
wrote 3 filter(s) to /home/you/.config/mailctl/backups/managesieve-20260814T095659.412Z.sieve
```

That file is the script **exactly as the server has it** — no banner lines,
nothing reformatted, mode `0600`. It goes in `~/.config/mailctl/backups`
beside your `config.toml`; `--output PATH` puts it somewhere else, and a
PATH ending in `/` (or naming a directory that exists) means "in here" while
anything else is the exact file to write. A backup never replaces a file:
an exact file that already exists is refused, and a name mailctl chose that
is taken gets `-2`, `-3`, and so on. Then read it:

```bash
cat "$(ls -t ~/.config/mailctl/backups/*.sieve | head -1)"
```

**You should see** your existing filters as Sieve source and nothing else.

**Use `backup`, not `mailctl filterset show > file`.** `show` wraps its output
in two banner lines — `--- filter set '<name>' ---` and `--- N filter(s): ...
---` — so a
redirected `show` is a file that looks like a backup and is not one. `backup`
exists for exactly this.

**If you have filters in Roundcube, this file is them.** Roundcube's filter UI
writes the same active script mailctl is about to edit. This copy is what
protects them.

**Stop if:**

* `mailctl filterset list` prints `No Sieve scripts on the server.` That is
  not a failure — it means you have no filters yet, there is nothing to lose,
  and mailctl will create a script called `mailctl` on first upload. `backup`
  will say there is nothing to back up; carry on.
* The saved file is empty but `list` showed an active script. Do not continue;
  something is wrong with the download and you have no backup.

## 4. `--dry-run` on a real filter — changes nothing

Pick a real sender you actually get mail from, and a folder that already
exists (use the exact spelling from step 2).

```bash
mailctl filter add --from newsletter@example.com --move-to Lists/News \
    --dry-run
```

**You should see**, in this order: a folder-resolution line if the name you
typed had to be respelled, a plain-English summary of the filter (`when:` /
`then:`), a unified diff of the filter set, and the line `[dry-run] the
filter set was NOT uploaded.` `filter add` never touches mail already
delivered — that is step 6's `filter apply` — so there is no message list
here.

**Scrutinize the diff, line by line. This is the important part.**

* **Every filter you recognise must still be there.** A `-` line removing a
  `# rule:[<name>]` for a filter you did not name is a **stop**. The merge
  should only ever add.
* **Reformatting is expected, and the diff hides it.** mailctl parses the
  filter set and re-renders it, so indentation, quoting, and line breaks may
  all change on upload. The diff renders both sides the same way so only the
  filter change shows, and a `Note:` line above it says when the upload will
  re-indent the whole file. That is normal.
* **An existing rule with no name is given one**: `Unnamed rule N`, written
  as `# rule:[Unnamed rule N]`, for any rule that had no `# rule:[...]` (or
  `# Filter:`) marker. The diff does not show this, since both sides carry
  the invented name. The filter itself is unchanged; only its label is new.
* **The `require` line may gain entries** such as `fileinto` or `imap4flags`.
  That is mailctl keeping the header correct for the union of all filters.
  Removing a filter later can leave an entry no filter uses, such as
  `"mailbox"`. It is harmless.

**Stop if:**

* The diff says `(no change)`. `filter add` prints that only with
  `--replace`, when the filter you named is already stored exactly as you
  asked: there is nothing to upload, so do not re-run it without
  `--dry-run`. Without `--replace` a taken name is refused (next bullet),
  and no criteria at all is refused before anything connects. The same
  filter under a new name is not `(no change)` either: the diff adds it,
  and if the existing one stops, a `Before this filter is reached:` line
  says the copy `never runs`.
* You get `a filter named '<name>' already exists in the active filter set`.
  Pick a different `--name`, or pass `--replace` if you genuinely mean to
  overwrite it.
* A warning says the target folder does not exist. `filter add` will still
  write the filter, and mail the server files there later may be lost. Add
  `--create-folder`, or fix the folder name against step 2.

## 5. First real `filter add` — Sieve only, no mail moved

Same command as step 4, without `--dry-run`:

```bash
mailctl filter add --from newsletter@example.com --move-to Lists/News
```

This uploads the filter and touches **no existing mail**. Sieve applies only
to messages that arrive from now on.

**You should see** the same summary and diff as step 4, then three new lines:

* `Backed up the current filter set to <path>` — note the path.
* `Uploaded and activated filter set '<name>'`.
* `Mail already delivered was not touched; to act on it, run 'mailctl
  filter apply' with the same criteria and actions.`

**Verify, in three places:**

1. The backup file exists and is not empty:

   ```bash
   ls -l <the path it printed>
   ```

   By default backups land in `~/.config/mailctl/backups` — the same place
   `mailctl filterset backup` writes to in step 3 — one file per upload, named
   `<script>-<UTC timestamp>.sieve`.

2. The server has your filter, and still has the others:

   ```bash
   mailctl filterset show
   ```

   The last line reads `--- N filter(s): <names> ---`. **Your new filter
   name must appear there, and so must every name that was in the file you
   saved in step 3.**

3. **Open Roundcube's filter UI.** Your old filters and the new one should
   both be listed. This is the check that matters most — it is where a lost
   filter would actually show up, and it is what step 3's backup exists to
   fix.

Then wait for a matching message to arrive and confirm it lands in the target
folder rather than INBOX.

**Stop if:**

* `the server rejected the filter set when checking it; nothing was
  uploaded`. Nothing on the server changed — the check runs before the
  upload, though the backup line before it still wrote a file. If a warning
  that the server does not advertise an extension this filter needs preceded
  it, that is your cause.
* `mailctl filterset show` is missing a filter that was in your step 3 file,
  or Roundcube shows fewer filters than before. Do not run anything else.
  Go to [If something looks wrong](#if-something-looks-wrong).

## 6. Retroactive apply, deliberately narrow, into a scratch folder

Now the existing-mail pass — the only part that moves real messages.

**Make the criteria match a handful of messages, not a category.** Pick a
subject string so specific you can name the messages it will hit before you
run it. Send them to a scratch folder, never Trash, and never with
`--discard`.

```bash
mailctl filter apply --subject 'Your invoice for March' --move-to Scratch \
    --create-folder --max-messages 5 --dry-run
```

Run it with `--dry-run` first and **scrutinize the message list**:

* It prints `N message(s) match:` and up to 20 of them, with uid, date,
  sender, and subject.
* **Is this the mail you expected?** Read the senders and subjects. One
  message in that list you would be unhappy to see moved means the criteria
  are wrong, not that the tool is.
* The last line says what a real run would do — `[dry-run] would move N
  message(s) to '<folder>'`.
* If the match count is far larger than you expected, fix the criteria. If
  you used `--compare is` or `--compare matches`, read [the whole-header
  section][compare] in USAGE.md — those two compare against the entire
  header value, which is almost never just the address.

Then run it for real by dropping that flag:

```bash
mailctl filter apply --subject 'Your invoice for March' --move-to Scratch \
    --create-folder --max-messages 5
```

`--max-messages 5` is a deliberate safety belt: if more than five messages
match, mailctl refuses the **whole** batch and touches nothing, rather than
processing part of it. Being stopped here is a success, not a failure — it
means the criteria were broader than you thought.

**You should see:**

* `Created folder 'INBOX.Scratch' and subscribed to it` (spelled per
  your server's delimiter). Subscribing is the half that makes the folder
  appear in webmail: a folder that was created but not subscribed to
  receives mail and stays invisible. If instead you see a warning that
  subscribing failed, the folder is still real and mail will still arrive
  there — run `mailctl folder subscribe Scratch` to make it visible.
* `Criteria: Subject contains 'Your invoice for March'`.
* `Searching 'INBOX' for existing matches...` then `N message(s) match:` and
  the preview.
* A prompt: `Move N message(s) from 'INBOX' to 'INBOX.Scratch'? [y/N]`.
  Answer `y`.
* `Moved N message(s) from 'INBOX' to 'INBOX.Scratch'`.

**Verify in your mail client:** the scratch folder is *listed at all* — a
folder you cannot see is the failure this step is really checking for — it
holds exactly those N messages, your INBOX is down by exactly N, and the
messages themselves are intact: open one and check the body is there, not
just the headers.

**To reverse it**, move them back from your mail client, or:

```bash
mailctl filter apply --folder INBOX.Scratch \
    --subject 'Your invoice for March' --move-to INBOX
```

`--folder` names the *source* and, unlike `--move-to`, is passed to the
server exactly as you type it. Use the spelling mailctl printed when it
created the folder, not `Scratch`.

**Stop if:**

* The count moved does not match the count previewed.
* Any message is missing from both folders. Say so before running anything
  else.

**Do not use `--discard` to try any of this.** It permanently deletes, the
prompt says so in as many words, and there is no undo.

## 7. Real use

Only now. Two habits worth keeping:

* Run `--dry-run` first on anything whose match count you cannot predict.
* Set `--max-messages` to roughly what you expect, rather than leaving it at
  the 500 default. Being refused costs you one re-run; not being refused can
  cost you a mis-sorted mailbox.

## If something looks wrong

**If you just added a filter you did not want**, remove it by name:

```bash
mailctl filter remove <rule-name> --dry-run
mailctl filter remove <rule-name>
```

Read the diff before confirming; the same merge round-trip applies.

**If the whole script looks wrong** — filters missing, or mangled — the backup
mailctl printed in step 5 is the server's exact previous bytes, before that
upload. So is the copy you saved in step 3.

**To put a backup back**, run `mailctl filterset restore FILE --dry-run` and
read the diff — it is the raw difference between the file and what the server
has now, so anything added since the backup shows as removed. Then run it
without `--dry-run` and confirm. The current script is backed up first, so a
restore is itself reversible the same way. Once it is restored, run `mailctl
filterset backup --output ./after-restore.sieve` (a file that does not exist
yet, since one that does is refused) and `diff` it against the file you were
putting back; `mailctl filterset show` is fine for reading, but its banner
lines make it the wrong thing to compare.

If the backup and the current script differ in ways you did not expect, that
is worth reporting with both files in hand — they are the whole evidence of
what happened.

[blog-spam]: https://blog.mxroute.com/why-we-removed-the-deliver-spam-to-spam-folder-option-in-panel-mxroute-com
[compare]: USAGE.md#--compare-tests-the-whole-header-value
[config]: CONFIGURATION.md
[observed]: MXROUTE.md#observed-on-one-server-not-promised
[spam-option]: MXROUTE.md#inboxspam-and-the-option-mxroute-removed
[usage]: USAGE.md
