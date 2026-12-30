# Use, by task

Commands are grouped by what they act on, noun first — `mailctl filter add`,
`mailctl mail search`:

```text
mailctl mail      search · view · send · reply · mark · move · delete · senders
mailctl folder    list · create · rename · subscribe · unsubscribe
mailctl filter    list · add · apply · remove · move · rename · enable · disable · optimize
mailctl filterset list · show · backup · backups · restore · activate · deactivate
mailctl server    test · probe · baseline save|show|check
mailctl config    test · migrate
mailctl version
mailctl help [group [action]]
```

`filterset` is offered only where the provider stores several sets of
filters, and a command the provider cannot carry out is left out of its
group's help. The names from before the grouping are refused, each naming
the command it is now (see the changelog for the table).

Every group and command has `--help`, and `mailctl help filter add` prints
the same as `mailctl filter add --help` for the provider configured, without
contacting a server. `mailctl version` prints which mailctl this is — with
its commit when it runs from a source checkout — then the versions of Python
and of the libraries it is built on; `mailctl --version` prints the first of
those lines alone. Every command that changes something shows what it
would change first, and `--dry-run` stops there (see [*Safety*][safety]).

A message the mail server marks as an **alert** — a mailbox nearly full,
maintenance tonight — is printed on stderr, on any command that connects to
it, with or without `--verbose`, and once per run however often the server
repeats it:

```text
mailctl: alert from the mail server: <text>
```

One sent before the connection is encrypted is ignored, since anyone on the
network could have written it.

## Check the servers

```bash
# The short check: your settings and where each came from, the mail
# server's answer, and one line saying whether the filter server
# connected. Changes nothing.
mailctl config test

# The full report: the same, plus what both services support, the filter
# sets, and drift since a saved baseline. Changes nothing.
mailctl server test

# The same, taking settings from ./.env rather than the environment.
mailctl server test --env-file

# Everything each server says about itself, dated: identity, every
# capability, the active script, delimiter, and namespaces. --json prints
# a versioned document, sorted so two probes can be diffed.
mailctl server probe
mailctl server probe --json > probe-$(date -u +%F).json

# A server mailctl does not recognise? probe and test say so. --report
# prints an issue body to file, with your address, hosts, folder and
# script names, and password left out. It sends nothing; read it first.
mailctl server probe --report > report.md

# Any group's or command's help, the same as --help. Contacts no server.
mailctl help filter apply
```

On servers it recognises, `probe --report` prints nothing and says there is
nothing to report. The body goes to stdout; how to file it goes to stderr.

## Find the mail a filter should catch

```bash
# What does this server call its folders, and which does webmail show?
# One marked "only a parent of other folders" cannot hold mail until
# 'mailctl folder create' makes it a folder that can.
mailctl folder list

# The same, with each folder's total and unread messages (and size, where
# the server reports it), from one request.
mailctl folder list --counts

# Who sends the most mail, and how much of it is unread: the list to make
# filters from. By address, domain, or List-Id; the same criteria flags
# narrow it. Nothing is marked read. Refused above --max-messages (5000).
mailctl mail senders --since 2026-09-01
mailctl mail senders --folder Lists --by list-id --unread --top 10
mailctl mail senders --by domain --min 5 --json

# Find a message: the newest 20 in a folder, UID first. Takes the same
# criteria flags as add and apply, or a raw IMAP search.
mailctl mail search
mailctl mail search --folder Lists/News --from newsletter@example.com
mailctl mail search --raw 'UNSEEN SINCE 1-Sep-2026' --limit 50

# By body text, arrival date, and read or flagged state (see "Body, dates,
# and state" below). Dates are YYYY-MM-DD; --older-than takes 30d or 3w.
mailctl mail search --body 'build failed' --since 2026-09-01
mailctl mail search --unread --older-than 3w

# What is biggest? (see "Sorting a listing" below)
mailctl mail search --sort size --reverse --limit 10
mailctl mail search --folder Archive --sort sent --reverse --limit 20

# Find mail like one you have: criteria taken from message 4127 (its
# List-Id, else its From; --derive picks the headers). A criteria flag
# replaces what was taken for its header, and adds any other header.
mailctl mail search --like 4127
mailctl mail search --like 4127 --subject Invoice --match all

# Print the filter those criteria make, and save nothing. --json prints it
# as a filter document (see "Filter documents" below).
mailctl mail search --like 4127 --build-filter
mailctl mail search --like 4127 --build-filter --json > news.json

# Read one by UID. It stays unread, and no attachment is saved.
mailctl mail view 4127
mailctl mail view 4127 --headers-only
mailctl mail view 4127 --raw
mailctl mail view 4127 --raw > message.eml   # the exact bytes, to keep
```

`senders` ends its table with the `search --build-filter` line that makes a
filter from the top row. `--top N` (default 20, `0` for every one) and
`--min N` trim the rows, never the totals. `folders --counts` needs a server
advertising `LIST-STATUS`, and is refused, naming it, on one that does not.

### Sorting a listing

`search --sort KEY` lists matches in another order than newest first, and
`--reverse` turns that order round. There are three keys, named so that
the two dates cannot be confused:

* `size` — the message's size in bytes, as the server counts it (the
  Size column).
* `sent` — the message's own `Date:` header, compared in UTC. A message
  with no readable `Date:` header sorts by when it was received.
* `received` — when the server took the message in (the Received
  column), which is also what `--since` and `--before` test.

Without `--reverse` the smallest or oldest come first. Messages the key
cannot tell apart keep their mailbox order either way, as IMAP's own sort
does.

**`--limit` is taken after sorting.** `--sort size --reverse --limit 10`
is the ten largest messages in the folder, not the ten newest put in size
order. Criteria still narrow the list, and do not change its order.

**Where the server can sort, it does.** A server advertising IMAP `SORT`
(MXroute's does) is asked for the order in one command, and only the
messages shown are fetched. On a server without it, mailctl fetches every
matching message's headers and size — one command per 250 messages, never
one per message — and sorts them itself, with the same result. On a large
folder that is noticeably slower.

`--sort` cannot be combined with `--build-filter`, which prints a filter
rather than a listing, and `--reverse` needs `--sort`.

## Save a filter, then apply it to the mail already there

```bash
# See exactly what would change, without changing it.
mailctl filter add --from newsletter@example.com --move-to Lists/News --dry-run

# Save the filter: merge it, back up, upload, activate. It filters new mail
# only; the mail already delivered is left alone.
mailctl filter add --from newsletter@example.com --move-to Lists/News

# Then act on the mail already there, with the same criteria and actions.
# It previews the messages and asks before it moves any.
mailctl filter apply --from newsletter@example.com --move-to Lists/News

# Take the criteria from a message you already have, for the filter and then
# for the mail: its List-Id, else its From, as with 'search --like'. A
# criteria flag replaces what was taken for its header.
mailctl filter add --like 4127 --move-to Lists/News --dry-run
mailctl filter apply --like 4127 --move-to Lists/News

# Or from a filter document (see "Filter documents" below); '-' reads it
# from standard input.
mailctl filter add --filter news.json --move-to Lists/News
mailctl filter apply --filter news.json --move-to Lists/News
mailctl mail search --like 4127 --build-filter --json \
    | mailctl filter add --filter - --move-to Lists/News

# Mail already delivered only, with no filter. --create-folder because the
# target may not exist yet.
mailctl filter apply --subject '[SPAM]' --move-to Quarantine --create-folder \
    --mark-read
mailctl filter apply --flagged --before 2026-01-01 --move-to Archive --dry-run

# Copy rather than move: --keep files a copy and leaves each message where
# it is, as the saved filter does. A re-run skips what the folder already
# holds (same Message-ID); a message with no Message-ID cannot be looked
# for, so it is copied each time, and apply says how many.
mailctl filter apply --list-id news.example.com --move-to Lists/News --keep

# A saved filter by its name, as it stands on the server now.
mailctl filter apply --name newsletters --dry-run

# Several folders: --folder once for each, or --all-folders for every folder
# but the destination and those holding deleted, junk, or draft mail. The
# preview counts each folder and the total; --max-messages holds over the
# total, and the folders are done one at a time.
mailctl filter apply --from newsletter@example.com --move-to Lists/News \
    --folder INBOX --folder Archive --dry-run
mailctl filter apply --from newsletter@example.com --move-to Lists/News \
    --all-folders --dry-run
```

The actions are `--move-to FOLDER`, `--discard`, `--keep`, `--mark-read`,
and `--flag NAME`. A new filter stops later filters unless `--no-stop`
lets them run too; `--stop` says so outright, and the two together are
refused. The plan says which applies on its `later:` line, and whether it is
what this server usually does after a filter doing the same, since the usual
differs: a filter that moves, copies or deletes mail usually stops, and one
that only marks or flags it usually does not. A filter's name is
derived from its criteria unless `--name` gives one, and `--replace`
overwrites a filter of the same name. `--first`, `--last` (the default),
`--before RULE`, and `--after RULE` place it in the filter set.

A filter that creates its folder as mail arrives goes on doing so when it is
replaced, whichever folder `--move-to` names. The plan's `then:` line says
so. To stop it, pass `--disable-extension mailbox`, or remove the filter and
add it again. It also stops if the server no longer offers the `mailbox`
extension; the `then:` line then leaves it out.

`apply` alone takes `--max-messages` (default 500; see [*Safety*][safety]) and
`--move-threshold` (default 25), above which the confirmation treats a move
as a large one. `add` asks nothing, so it takes no `--yes`.

### Body, dates, and state

`search`, `apply`, `senders`, and `add` take four more kinds of criterion
beside the header flags:

* `--body TEXT` — the message body contains `TEXT`, case-insensitively.
  Repeatable. It is combined with the header criteria under `--match`, like
  another header: `--from ci@example.org --body failed` is either one by
  default, both with `--match all`. It is always a substring test, so
  `--body` with `--compare is` or `--compare matches` is refused.
* `--since DATE` and `--before DATE` — received on or after `DATE`, or
  before it, as `YYYY-MM-DD`. `--since 2026-09-01 --before 2026-10-01` is
  September. "Received" is the date the server gave the message when it
  arrived, not its `Date:` header.
* `--older-than AGE` — received more than `AGE` ago, as days (`30d`) or
  weeks (`3w`); `0d` is refused. It is `--before` a date counted back from
  the day the command runs.
* `--unread` and `--flagged` — only messages in that state.

The dates and states are always **ANDed** with everything else, whatever
`--match` says: `--from a --from b --unread` is unread mail from either
sender, never "from a, or unread".

**`add` refuses the dates and states.** A filter runs as each message is
delivered, and every message being delivered is new: unread, unflagged,
and zero days old. A filter testing any of those would be always true or
never true, so `add` says why and points at `search` and `apply`, which is
where they mean something. So does `add --filter` given a document that
carries one. `add` has no date `--before` at all: its `--before RULE`
places the filter in the filter set.

**`--body` on `add` needs the server's Sieve `body` extension.** A filter
with a body test is refused, naming the extension, on a server that does
not advertise it or when `disabled_extensions` turns it off; there is no
fallback for a test. `search` and `apply` never write Sieve, so they take
`--body` either way.

**The two halves read slightly different text.** The Sieve `body` test
reads the message's text parts, decoded. IMAP's search, which `search` and
`apply` use, reads whatever parts the server decodes, which may include an
attachment's text. So `apply --body` can find a word the filter would not.
mailctl takes the server's answer on the body, and on the dates and states,
rather than re-checking it: re-checking a body would mean downloading every
candidate, and IMAP answers the dates and states exactly.

### `--compare` tests the whole header value

`--compare contains` (the default) is a substring test and behaves the way
you would expect. `--compare is` and `--compare matches` do not: both compare
against the **entire** header value, because that is what Sieve's `:is` and
`:matches` do.

The trap is that a `From` header is rarely just an address. Given:

```text
From: Announce <announce@lists.example.com>
```

the whole value is `Announce <announce@lists.example.com>`, so:

* `--compare matches --from '*@lists.example.com'` does **not** match. The
  pattern is anchored at both ends, and the value does not end at the
  address — there is still a `>` after it.
* `--compare matches --from '*@lists.example.com*'` **does** match. The
  trailing `*` absorbs the `>`.
* `--compare is --from 'announce@lists.example.com'` does **not** match
  either, for the same reason.
* `--from 'announce@lists.example.com'` — the default `contains` — matches,
  and is usually what you actually wanted.

`--like` allows for this: whichever `--compare` you give, the filter it
builds matches the message you built it from. For the header above,
`contains` takes `announce@lists.example.com`, `matches` takes
`*announce@lists.example.com*`, and `is` takes the whole value, name
included. With `is`, the filter therefore misses mail from the same address
under another name; use `contains` or `matches` to catch that.

The wildcards in a `matches` pattern are exactly `*` (any run of characters)
and `?` (any single character), with `\` escaping either. `[...]` is not a
character class, so a bracketed subject is safe.

### Filter documents

`mailctl mail search --build-filter --json` prints a filter's criteria as a
JSON document, for a script to keep, edit, or hand on. It holds criteria
only — what to match, never what to do with it:

```json
{
  "version": 1,
  "criteria": {
    "match": "any",
    "compare": "contains",
    "terms": [
      {"header": "List-Id", "value": "news.example.com"}
    ],
    "body": ["unsubscribe"],
    "since": "2026-09-01",
    "older_than_days": 30,
    "unread": true
  }
}
```

* `version` is `1`. A document with any other version is refused, not
  guessed at.
* `match` (`any` or `all`) and `compare` (`contains`, `is`, or `matches`)
  mean what the flags of the same name mean, and default the same way when
  left out.
* `terms` is one or more header and value pairs; neither may be empty.
* `body` is one or more texts the body must contain, as `--body`.
* `since` and `before` are dates, `YYYY-MM-DD`, as `--since` and
  `--before`. `older_than_days` is a whole number of days, as
  `--older-than` (`3w` is written `21`); it stays an age, so a document
  saved today still means "older than 30 days" when it is used next month.
* `unread` and `flagged` are `true` or `false`, as the flags; `false` is the
  same as leaving the key out.
* Every key but `version` and `criteria` is optional, and only the ones
  given are written, but at least one of `terms`, `body`, the dates, or the
  states must be there.
* Any other key is refused, so a misspelt one cannot silently fall back to
  a default. It is also why a new optional key does not need a new
  version: an older mailctl refuses a document that uses it rather than
  misreading it.

`add --filter FILE` and `apply --filter FILE` read one back as their
criteria, and `--filter -` reads it from standard input — so one document
can be saved as the filter and applied to the mail already there. It takes
the place of the criteria flags, so giving both is refused, and so is
`--filter` with `--like`; the actions still come from the command line.

## Send a new message

```bash
# Send the text in a file. The whole message is shown, then you confirm.
mailctl mail send --to ann@example.com --subject 'Tuesday' --text note.txt
mailctl mail send --to ann@example.com --subject 'Tuesday' --text note.txt \
  --dry-run

# Several people, with or without names: separate them with commas, or give
# the option again. --cc works the same way.
mailctl mail send --to 'Ann Buyer <ann@example.com>, bob@example.com' \
  --cc carl@example.com --subject 'Tuesday' --text note.txt

# --bcc sends it to someone the message does not name.
mailctl mail send --to ann@example.com --bcc dee@example.com \
  --subject 'Tuesday' --text note.txt

# Add a header, or several. Here, answers go to another address.
mailctl mail send --to ann@example.com --subject 'Tuesday' --text note.txt \
  --header 'Reply-To=sales@example.com' --header 'X-Campaign=spring'

# From another address of yours, such as an alias.
mailctl mail send --to ann@example.com --from sales@example.com \
  --subject 'Tuesday' --text note.txt

# '-' reads the text from standard input, as for a reply.
echo 'See you then.' | mailctl mail send --to ann@example.com \
  --subject 'Tuesday' --text - --yes
```

The message is plain text, and is sent from your mailbox's own address unless
`--from` names another. `--subject ''` sends it without a subject, and mailctl
says so first. Everyone who gets the message can see the addresses in To and
Cc. Someone you name twice gets it once; addresses that differ only in
capital letters count as one.

**`--bcc` takes addresses as `--to` does, and the message sent does not name
them.** The copy kept in your sent folder does, in a Bcc line, so that you can
see later who got it. What mailctl shows before you confirm names them too.
Someone who is also in To or Cc stays there, where everyone sees them, and is
not in Bcc. With `--bcc` you may leave out `--to`: the message then has no To
line. Where it has no Cc either, mailctl says so first.

**`--header 'NAME=VALUE'` adds a header**, and what mailctl shows before you
confirm lists each one. A `Reply-To` is shown again just before the question,
since it changes where answers go. Everything after the first `=` is the
value. You can give a name more than once, apart from `Reply-To`, whose value
is read as addresses. Repeated spaces in a value become one. These are
refused, with exit status 2 and nothing sent:

* a header that is mailctl's to write: `From`, `Sender`, `To`, `Cc`, `Bcc`,
  `Subject`, `Date`, `Message-ID`, `In-Reply-To`, `References`,
  `MIME-Version`, and any `Content-` header. Several have options of their
  own.
* a header only a mail server should write: `Received`, `Return-Path`,
  `Delivered-To`, `Envelope-To`, `X-Original-To`, `Received-SPF`,
  `DKIM-Signature`, `DomainKey-Signature`, `Authentication-Results`, and any
  `ARC-` or `Resent-` header.
* one that starts with `X-Mailctl-`, which mailctl keeps for its own notes in
  a draft.
* one that is not `NAME=VALUE`, or has a name no header can have.
* a value that is empty or only `=`, or holds a line break or another control
  character.
* a second `Reply-To`, or one with an address mailctl cannot read.

The error says which header by its place, such as `added header 2`. It names
the header only where mailctl knows the whole name, and never repeats a value,
in case what you typed was a password meant for another option.

**An address mailctl cannot read stops the message, and nothing is sent.** The
error says which one by its place, such as `To address 2`, counted across
every `--to`. It does not repeat what you typed, in case that was a password
meant for another option. Two addresses with no comma between them are
refused too, and so is an empty address, such as an unset variable in a script
gives. That includes a comma with nothing before or after it. An address with
characters outside ASCII cannot be used.

What mailctl shows before you confirm, and what it says when something goes
wrong, is the same as for a reply, below, with three exceptions: no message is
marked as answered, nobody is left out because of a header, and mailctl does
not point out a message that goes only to your own address. The notes there on
sending from an alias apply too.

## Reply to a message

```bash
# Reply to message 4127 with the text in a file. The whole reply is shown,
# with what else sending it will do, then you confirm.
mailctl mail reply 4127 --text answer.txt
mailctl mail reply 4127 --text answer.txt --dry-run

# Reply from the address the message was sent to, such as an alias, or from
# one you name. Without either, it is from your mailbox's own address.
mailctl mail reply 4127 --text answer.txt --as-recipient
mailctl mail reply 4127 --text answer.txt --from sales@example.com

# Send it to the original's other recipients too.
mailctl mail reply 4127 --text answer.txt --all

# Say who it goes to yourself. --to replaces the address the original asks
# for, and --cc takes the place of --all.
mailctl mail reply 4127 --text answer.txt --to bob@example.com \
  --cc 'Ann Buyer <ann@example.com>, carl@example.com'

# Leave the original out: the file holds the whole reply.
mailctl mail reply 4127 --text answer.txt --no-quote

# '-' reads the text from standard input. If that is a pipe or a file, you
# cannot be asked to confirm, so add --yes or --dry-run.
echo 'Yes, Tuesday suits me.' | mailctl mail reply 4127 --text - --yes
```

The reply goes to the original's Reply-To address, or else its From, with the
original's text quoted under yours. `--all` adds the original's other
recipients in Cc and leaves out the addresses of yours mailctl knows of:
your mailbox's own, those in `send_as`, and the one the message was sent to. A
recipient whose address mailctl cannot read is left out too, and shown.

`--to`, `--cc`, and `--bcc` take addresses, and `--header` adds a header, as
for `mail send`, above. `--bcc` adds people to those the reply goes to, and
takes nobody's place. So a reply that would have nobody in To or Cc, because
mailctl cannot read the address of the person it answers, is refused even with
`--bcc`; name someone with `--to`. An address that cannot be read stops the
reply in the same way, and nothing is sent. Everyone you name in these options
gets the reply, even an address of your own. With `--no-quote`, a text that is
only the quoted original is refused, as an empty one is.

With `--to` and `--all` together, everyone in the original's To and Cc still
gets the reply, apart from those addresses of yours. That includes someone the
original asks for replies to. Somebody who is only in its Reply-To or From,
and not in its To or Cc, does not get it unless you name them.

`--as-recipient` is refused where no header says which address the message was
sent to. Leave it out to reply from your mailbox's own address, or name one
with `--from`. A `--text` file that mailctl reads your password from is
refused without being opened.

Before you confirm, mailctl also shows:

* **The addresses to choose from**, where it knows of more than one: those
  the message was sent to, with the header that says so, then your mailbox's
  own, then those in `send_as` (see [*Sending mail*][sending]). Your mail host
  does not tell mailctl which aliases you have, so one may be missing;
  `--from` takes any address.
* **A warning, where your mail host's documentation says the address may be
  refused.** You can still send. If the server does refuse it, nothing is
  sent, and the error says what would allow it.
* **The folder a copy goes to.** It is the one the server marks for sent
  mail, else the one `sent_folder` names, whatever that folder is for. With
  neither, a folder your mail host documents for sent mail is used. Where
  there is none, the reply goes without a copy, and mailctl says so first.
* **Whether the original will be marked as answered.**
* **Anyone `--all` left out because a delivery header, such as `Envelope-to`,
  says the message was sent to them**, unless `send_as` lists the address or
  the reply is from it. It is most likely an alias of yours: list it in
  `send_as`, and it is not shown here again. But whoever wrote the message
  could have forged that header to keep someone out of your reply, so check
  that the address is yours. If it is not, use `--cc` instead of `--all`, and
  name everyone who should be in Cc.
* **That the reply goes only to your own address**, where it does, such as a
  reply to a message you sent.

If the copy or the mark fails after the reply has gone, mailctl warns you
that the message was sent and what went wrong, and exits 0. Do not send it
again.

If the connection is lost, or you press Ctrl-C, while the message is being
sent, mailctl says that it may have been sent. Check with the recipient before
sending it again. If you press Ctrl-C after the server has taken it, mailctl
says that it was sent: do not send it again.

When you send or reply from an alias:

* **Your mailbox's own address is still in the message.** The mail host adds
  it to every message you send, in a header the recipient can read.
* **From an alias on another of your domains, the mail passes DMARC only if
  that domain's SPF record covers the mail host.** The mail host signs for
  your mailbox's domain, not for the other one.

## Save a draft and finish it later

```bash
# Save a message without sending it. Every option may be left out, but a
# draft needs a text, a subject, or somebody to go to. It prints the UID the
# draft has.
mailctl mail draft save --to ann@example.com --subject 'Tuesday' \
  --text note.txt

# Save it again: this text replaces the earlier one, and the rest is kept.
# The draft has a new UID each time.
mailctl mail draft save --replace 12 --text note.txt

# A reply to message 4127 in your inbox, to finish later. It goes to that
# message's sender, with its subject, unless you say otherwise.
mailctl mail draft save --answers 4127 --text answer.txt

# List your drafts, then read one.
mailctl mail search --folder Drafts
mailctl mail draft show 13

# Send it as it is stored, or delete it for good. Both show it first, then
# you confirm; --yes and --dry-run work as they do for 'mail send'.
mailctl mail draft send 13
mailctl mail draft discard 13
```

A draft is kept in the drafts folder of your account, so your other mail
programs see it, and mailctl reads the ones they save. The folder is the one
the server marks for drafts, else the one [`drafts_folder`][folders] names,
else one your mail host documents for drafts. Without one, nothing is saved,
and mailctl does not make one.

**Saving a draft again leaves one copy.** mailctl puts the new copy in the
folder, checks that it is there, and only then removes the earlier one. If
something fails between the two, or you interrupt it, you may have both, and
mailctl says which UID the earlier one has. It also leaves the earlier one if
that one is not marked as a draft, since it may be a message you received.

`--to`, `--cc`, `--bcc`, `--header`, and `--from` are as for `mail send`,
above, and an address mailctl cannot read is refused in the same way. So is
text with the character U+FFFD, `�`, in it: that is the mark left where a
character could not be read, and mailctl would not send the draft. With
`--replace`, an option you give takes the place of what the draft has, so
`--cc` names everyone in Cc. `--cc ''` is refused, as in `mail send`; to empty
a field, save a new draft and discard the old one. Unlike `mail reply`,
`--answers` does not quote the original: put what you want to quote in your
text.

**Sending a draft sends it once, keeps a copy, and marks the message it
answers as answered. The draft is removed only once its copy is known to be in
your sent folder.** The answered message is found by a note mailctl keeps in
the draft, so for a draft another program saved, or where the message has
since been moved, it is not marked, and mailctl says so first. If the draft's
From address is not in your settings, mailctl warns you, even with `--yes`,
and sends it.

**A draft can still be there after it was sent.** mailctl leaves one:

* that holds something it cannot keep;
* that is not marked as a draft, since it may be a message you received;
* that has no copy in your sent folder, because putting it there failed or
  because you have no sent folder: the draft may be all you have of the text;
* that the server does not remove.

Where it knows before sending that the draft will stay, it says so then. After
sending, it warns you that **the message was sent** and the draft is, or may
be, still there, and exits 0. Do not send it again: discard it once you have
what you need from it.

mailctl refuses to send a draft when your sent folder already holds a message
with its Message-ID. It cannot catch a second send where no copy was kept, and
says so before sending where there is no sent folder. Nor can it catch two
sends of one draft started at the same moment: both can go.

**A draft from another program may hold more than mailctl can keep**, and
`mail draft show` says what:

* attached files, pictures in the text included, a second text beside the one
  mailctl reads, and an address or a character it cannot read. Such a draft is
  not sent, so that nobody gets a message with something missing. Send it with
  the program that wrote it.
* formatting, such as bold text. Only the text is kept and sent.
* headers that program wrote, mostly notes for itself. They are not sent.
  `Reply-To` is kept.

A draft that holds anything of the first two kinds is **never removed by
saving over it or by sending it**; only `mail draft discard` deletes it.

`mail draft discard` deletes the draft for good. To move it to the trash
folder instead, use `mailctl mail delete 13 --folder Drafts`. If your mail
server cannot delete one message without also deleting others marked as
deleted, mailctl deletes no draft: `mail draft discard` is refused, and saving
or sending a draft leaves the stored one where it is and says so.

## Mark messages

```bash
# Mark messages read or unread, flagged or not, or with a keyword. What
# each has now and what would change is shown first, then you confirm.
mailctl mail mark 4127 4128 --read --flag
mailctl mail mark 4127 --unread --dry-run
mailctl mail mark 4127 --folder Lists/News --keyword '$Todo'
mailctl mail mark 4127 --unflag --no-keyword '$Todo' --yes

# UIDs kept for a later run can carry the folder's UIDVALIDITY, which
# 'search' shows: if the server has renumbered the folder since, the
# command is refused and nothing is used or changed. Also on view and reply,
# and on search, add, and apply with --like.
mailctl mail mark 4127 4128 --read --uidvalidity 1727000000
```

A UID names one message only while its folder keeps the same UIDVALIDITY.
A server that renumbers a folder — as one may when a folder is deleted and
made again under the same name — gives it a new value, and a UID kept from
before may then name other mail. A bare UID works unchecked. Within one
run, `mark`, `move`, `delete`, and `apply` check the value again just before
writing, so a folder renumbered while the confirmation was open is refused
too. `reply` checks it again before marking the original: the reply has been
sent by then, and only the mark is given up.

## Move or delete messages

```bash
# Move messages, one or several, into another folder, which must exist.
# Name it right after the UIDs. The messages are shown first, then you
# confirm.
mailctl mail move 4127 Lists/News
mailctl mail move 4127 4128 4131 Lists/News
mailctl mail move 4127 INBOX --folder Lists/News --dry-run

# Delete messages, one or several: they are moved to the trash folder.
mailctl mail delete 4127
mailctl mail delete 4127 4128 4131 --folder Lists/Noisy --yes

# Delete for good instead. They are removed from the server, which cannot
# be undone; the question says so.
mailctl mail delete 4127 --discard

# Either takes the UIDVALIDITY 'search' showed, as 'mark' does.
mailctl mail move 4127 Archive --uidvalidity 1727000000
```

`mail move` and `mail delete` each take one UID or more, from `--folder`
(the source folder by default). A UID the folder does not hold, a folder
that is not there, and a move into the folder the messages are already in
are each refused before anything is sent, and one missing UID among
several refuses them all. A move into a folder that exists only as the
parent of others is refused too: run `mailctl folder create` on it first (see
[*Manage folders*](#manage-folders)). More than 500 messages at once are refused
unless `--max-messages` allows them. A moved message has a new UID in the
folder it moved to: list that folder again before using it.

With several UIDs, put options before the UIDs or after the folder, not
between them: `mail move 4127 4128 --yes Lists/News` is refused.

The trash folder is the one the server marks as holding deleted mail, or
the one `trash_folder` names where it marks none; with neither, `mail
delete` is refused, and only `--discard` works. Deleting from the trash
folder itself is for good. To make every plain `mail delete` for good, set
`delete_mode = "discard"` (see [*Folder and provider*][folders]);
`--trash` then moves the messages to the trash folder for that run.

## Manage folders

```bash
# Show a folder in webmail, or hide one (it keeps its mail either way).
mailctl folder subscribe Lists/News
mailctl folder unsubscribe Lists/Noisy --dry-run

# Make a folder on its own, subscribed so webmail shows it. Its missing
# parents are named; a folder that exists is left as it is, unless it only
# holds other folders.
mailctl folder create Lists/News --dry-run
mailctl folder create Lists/Archive --no-subscribe

# Rename a folder, and the folders under it. Its subscription comes with
# it, and every filter filing into it is repointed; nothing else in the
# script changes. The account is read back afterwards to check it landed.
mailctl folder rename Github.Notificaitons Github.Notifications --dry-run
mailctl folder rename Lists/Old Lists/Archive
```

Folder names are normalized against the server's own: `Lists/GitHub` and
`INBOX.Lists.GitHub` name the same folder. A new folder goes under the parent
you name wherever that parent is: with `INBOX.Lists` there, `Lists/New` makes
`INBOX.Lists.New`. `INBOX` cannot be renamed, and the
new name must not exist yet. A name that differs from an existing folder only
in case is refused by `folder create` and `folder rename`. Both warn, and go
on, when the new folder sits at the top level or directly under the inbox and
its name is one the mail host gives a special folder, such as `Sent Items`. So
do `filter add` and `filter apply` when `--create-folder` makes such a folder.
`folder_alias_notice = false` stops the warning (see [*Folder and
provider*][folders]).

A folder can be listed and still not hold mail. Creating `Finances/Shops`
alone leaves `Finances` only as its parent, and mail cannot be moved or filed
there. `mailctl folder create Finances` makes it a folder that can hold mail,
and keeps the folders under it. If another folder's name differs from it only
in case, `folder create` warns and goes on, since `Finances` is listed already.

Where `INBOX.Finances` exists too and holds mail, `Finances` means that one.
The exceptions are what can act on a folder that only holds others: `folder
create`, `folder rename`, `folder unsubscribe`, and anything given
`--create-folder`. There `Finances` is the folder listed by that name, and a
warning says that `INBOX.Finances` is there too, except from `folder
unsubscribe`.

## Manage the filters

```bash
# The filter sets on the server, and one set's text (the active one by
# default).
mailctl filterset list
mailctl filterset show

# The filters in the order the server runs them, and any an earlier filter
# makes unreachable ('!' is decided, '?' worth checking). Changes nothing.
mailctl filter list

# Removing one can leave an entry no filter uses, such as "mailbox", on the
# filter set's `require` line. It is harmless.
mailctl filter remove from-newsletter-example-com

# Reorder a filter without restating it; reports what the move would starve.
mailctl filter move from-newsletter-example-com --first --dry-run
mailctl filter move from-newsletter-example-com --after keep-boss

# Propose a better arrangement of the whole filter set: remove a filter that
# only repeats an earlier one, move a specific filter ahead of the broader
# one starving it, and merge filters doing the same thing into one filter with
# a key list. Only what the filters decide is changed; guesses are reported.
mailctl filter optimize --dry-run
mailctl filter optimize --skip merge

# Switch a filter off without deleting it, and back on. On MXroute it is
# written the way Roundcube writes one, so webmail shows it disabled too.
mailctl filter disable from-newsletter-example-com --dry-run
mailctl filter disable from-newsletter-example-com
mailctl filter enable from-newsletter-example-com

# Add a match to a filter you already have, from a message it should have
# taken (its List-Id, else its From) or given outright. It asks nothing.
mailctl filter extend newsletters --like 4127 --dry-run
mailctl filter extend newsletters --like 4127
mailctl filter extend newsletters --from other@example.com

# Give a filter a better name. Only the name changes: the filter's conditions,
# actions, position, and disabled state, and every other filter, stay as
# they were.
mailctl filter rename "Herrschners Spam" "Yarn shops" --dry-run
mailctl filter rename "Herrschners Spam" "Yarn shops"
```

`filter optimize` never moves, merges, or removes a disabled filter, and the
filter set stays a flat list of filters. `--skip` takes `redundant`, `reorder`,
or `merge`, and is repeatable.

`filter extend` adds matches to one filter. Its name, its place, and what it
does stay the same, and so does every other filter. It takes the match options
`filter add` takes, and `--like` with `--folder`, `--derive`, and
`--uidvalidity`.

* **How the matches are combined and compared is the filter's own**, so
  `--match`, `--compare`, and `--filter` are refused, as are the actions and
  the placement options. `filter add --replace` changes those. The value
  `--like` adds is one that works under the filter's comparison.
* **The `effect:` line says what the new match does to your mail.** Where any
  one match is enough, the filter takes more mail than before. Where every
  match is needed, it takes less, and a warning on stderr says so too.
* **A filter with a single match, saved as needing every match, is changed to
  need any one**, and a `match:` line says so. With one match the two mean the
  same, and some mail programs save it that way. Left as it was, the filter
  would take almost nothing.
* **A match already there is not added again**, and a `had:` line names it.
  For `--like`, a match is already there when one of the filter's own on the
  same header matches the message. For one given outright, it is the same
  header and value, ignoring case. With nothing left to add, nothing is
  uploaded and the exit is 0.
* A filter that is switched off, or that mailctl cannot write back as it is,
  is refused.

`filter rename` edits the filter's name line in place, so the diff it shows
is the whole change. It refuses, before anything is uploaded, a filter that
is not there, a new name that is empty or already another filter's, and one
the filter set cannot hold as a name: a line break or other control
character, spaces at the end, or a name marker inside it. A filter with no
name written in the filter set (`filter list` shows it as `Unnamed rule N`)
cannot be renamed. A merged filter keeps the first filter's name, so `filter
rename` after `filter optimize` gives it one that fits.

## Back up and restore

```bash
# Save the active filter set, byte for byte, before you touch anything.
# --output names a new file: one that exists is refused, never replaced.
mailctl filterset backup
mailctl filterset backup --output ~/mailctl-before-first-run.sieve

# The backups in the backup directory, newest first: when each was taken,
# its filter set, how many filters it holds, and the file restore takes.
mailctl filterset backups

# Put a backup back over the active filter set: diff, back up, confirm.
mailctl filterset restore ~/mailctl-before-first-run.sieve --dry-run
mailctl filterset restore ~/mailctl-before-first-run.sieve
```

Where backups go, and what `restore` does and refuses, are in
[*Safety*][safety].

## Choose the filter set that runs

The server runs one filter set on new mail. Making another one active
uploads nothing and changes no filter set's text: the one active now is
kept, backed up first, and simply stops running.

```bash
# Make another stored filter set the one that runs.
mailctl filterset activate spare --dry-run
mailctl filterset activate spare

# Leave no filter set active. No filter runs on new mail until one is
# activated again; every filter set is kept as it is.
mailctl filterset deactivate --dry-run
mailctl filterset deactivate
```

`activate` refuses a name the server does not hold, coded
`no_such_filterset`; `mailctl filterset list` lists what it holds. Each asks
before it switches, as every change does, and is refused, changing
nothing, where another client switched the active set after the plan was
shown.

## Watch the servers for change

MXroute is migrating its servers, and a server that changes underneath a
filter does not announce it: a filter just stops behaving as it did.

```bash
# Save what the servers say now as this host's baseline; later, ask what
# has changed since and what it means for your filters. Saving writes a
# local file only.
mailctl server baseline save
mailctl server baseline check
mailctl server baseline show
```

`mailctl server baseline save` records what both servers say about themselves
— the same things `mailctl server probe` prints — and `mailctl server baseline
check` compares a fresh probe with it, saying what each difference means for
this account:

* **Serious** (`!`): an extension the active script `require`s is gone; the
  folder delimiter or the personal namespace changed; an IMAP capability
  mailctl behaves differently without (`ID`, `LIST-STATUS`, `MOVE`,
  `NAMESPACE`, `SORT`, `STATUS=SIZE`, `UIDPLUS`) came or went; the active
  script is another one.
* **Informational** (`-`): an extension appeared, an identity string
  (ManageSieve `IMPLEMENTATION`, IMAP `ID`) changed — the clearest sign of a
  migration — or any other capability or endpoint changed.

The baseline **records and never decides**. Nothing refuses to run because
of drift; `server baseline check` reports it, and `mailctl server test` adds
one line saying whether there is any. If the server refuses the password
during that check, `server test` stops there and exits 1, so the password is
not sent again. Refreshing the baseline is `server
baseline save` again, which shows what changed and the file's diff and asks
first (`--yes` skips the question, `--dry-run` stops before it).

`server baseline check` exits **0** with no drift, **3** with informational
drift only, and **4** with serious drift, so a scheduled run can alert on
either; **1** is a failure (no baseline saved, one that cannot be read, no
connection). `--json` prints the report as a versioned document, and
`server baseline show`, which does not contact the server, prints the saved
file as it is with `--json`.

The file is `$XDG_CONFIG_HOME/mailctl/baselines/<host>.json`, one per
`host` setting, written mode 0600 in a directory created 0700. What
describes the server is kept once; the active script is kept per account.
It holds no credential. A file mailctl cannot read — damaged, or from
another version — is refused by name and never overwritten; move it aside
and save again.

[safety]: SAFETY.md
[folders]: CONFIGURATION.md#folder-and-provider
[sending]: CONFIGURATION.md#sending-mail
