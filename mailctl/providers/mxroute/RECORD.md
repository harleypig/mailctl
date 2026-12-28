# MXroute: what its documentation says and what a probe saw

This is the `mxroute` provider's record, as [ADR 0006][adr6] requires. It
says what was true of MXroute when it was taken, in the three tiers
[CONVENTIONS.md][conv] › *Confidence* defines:

- **Documented**: MXroute, or the software it runs, says so. Each entry
  gives the URL and the date it was fetched.
- **Observed**: a probe saw it. Each entry gives the probe, the date, and
  the server.
- **Unknown**: nobody has settled it.

Nothing moves up a tier without new evidence. When to refresh the record,
and what a probe is, is CONVENTIONS.md › *Providers are probed and read*.

**This record never decides anything at run time.** The provider still
discovers capabilities, the active script, and the delimiter from the server
(CONVENTIONS.md › *Discover, don't hardcode*). The record is for the people
and agents building and maintaining the provider: it says what the provider
can rely on, what it must still probe, and what it is leaving unused.

| Tier | Last refreshed |
|---|---|
| Documented | 2026-12-22 (every MXroute URL re-fetched; the panel itself is behind a login) |
| Observed | 2026-12-28 for sending and for the headers of delivered mail (one account, server name not recorded); 2026-12-22 for the rest (one account, `heracles.mxrouting.net`) |

## Documented

### Default folders and their aliases

Both pages fetched 2026-12-22 ([#616][i616]).

- **Five folders are made at every login**: `INBOX`, `Drafts`, `Sent`,
  `Trash`, and `Junk`. One that is deleted comes back at the next login.
  All but `Junk` are subscribed by default. Source: [Default Mail Account
  Folders][default-folders].
- **Six names are aliases** of a special folder, under *Recognized Folder
  Aliases* on the same page: `spam` and `Spam` for Junk, `Sent Messages`
  and `Sent Items` for Sent, `Archive` and `Archives` for Archive. *"These
  aliases are not created automatically"*; they exist so that when a client
  creates such a folder *"the server correctly identifies its purpose"*.
  `provider.py` holds them as `folder_aliases`.
- **The IMAP path prefix is empty and the separator is a dot.** Sent,
  Drafts, Trash, Junk, and Archive sit at the top level beside the inbox,
  and folders a user makes sit under `INBOX`. Source: [IMAP Path
  Prefix][path-prefix]. It lists `Archive` among the standard folders; the
  first page does not make it at login.
- **Not documented:** how the server marks a folder with an alias's name, if
  it does; whether a folder below another, such as `INBOX.spam` or
  `Work.Archive`, is matched; and whether another case, such as `SPAM`,
  counts. Neither page mentions `INBOX.spam`; the only MXroute page found that
  does is the blog post under *The removed spam-folder option*. mailctl
  matches a folder at the top level or directly under the inbox, in the case
  documented, which is its own choice. A probe that records each folder's
  `LIST` attributes would settle the first.

### The removed spam-folder option

Source: [*Why we removed the "deliver spam to spam folder" option for
panel.mxroute.com*][blog-spam] (2026-02-18), fetched 2026-12-22
([#616][i616]).

- **panel.mxroute.com no longer offers to deliver spam to the recipient's
  spam folder. DirectAdmin still does**: *"For now, the function has been
  removed from panel.mxroute.com. If you still access DirectAdmin, you will
  see the option there."*
- **The folder it delivered to is `INBOX.spam`**, written in its on-disk form:
  `/home/linuxuser/imap/mxroute.com/jarland/Maildir/.INBOX.spam`. The post
  does not mention `Junk`.
- **Two reasons are given.** *"In order to meaningfully populate a spam
  folder, the scoring threshold has to be lowered"*, and mail that reaches
  SpamAssassin *"often shares scoring ranges with legitimate mail"*, since
  MXroute rejects *"a significant amount of mail at the SMTP layer"*. And for
  a forwarder with no mailbox of its own, the spam *"defaults to the spam
  folder of the Linux user account that owns the domain"*, not the
  destination mailbox's. The logic is *"rooted in legacy Perl code that we
  did not write"*.
- **It may return**: *"Maybe it comes back one day after we fully rewrite and
  redesign the logic behind it."* The 4.1 changelog lists a
  *User-Configurable Spam Folder* (*Announced changes*).
- **Not stated:** what happens now to a message scored as spam, whether spam
  folders that already existed were left or removed, and whether SpamAssassin
  scoring is on by default.

### Spam filtering settings

All three pages fetched 2026-12-22.

- **[Expert Spam Filtering][docs-expert]** is *"enabled by default for all
  domains on MXroute"* and can be turned off per domain. What it blocks *"is
  rejected at the SMTP level"*, so it never reaches a folder.
- **Spam filtering cannot be turned off entirely** ([*Can I disable all spam
  filters*][docs-nospamfilter]). *"The current panel recommends a score of
  15; the saved delivery policy determines how scoring is applied."*
- **The panel's *Spam Filters* page sets a SpamAssassin threshold and sender
  lists** ([Spam Filters and Sender Lists][docs-spamfilters]), *"for the
  hosting account and selected domain, not per-mailbox controls"*. The page
  calls it a rejection threshold, but *"changing the threshold alone does not
  select a universal reject, delete, or Junk-folder action"*. It describes no
  setting that picks a spam folder.

### `redirect` is disabled

- **Sieve `redirect` is disabled.** MXroute's own blog says so — *"Why we
  disabled redirect sieve filters on MXroute"* (2024-03-22) — and gives the
  reason: real forwarders "are designed to properly handle SRS".
  - Source: [the blog post][blog-redirect], fetched 2026-12-22. It reads
    *"We've decided to disable the ability for users to create redirect
    sieve filters"* and *"Email forwarders on MXroute are designed to
    properly handle SRS"*.
  - **Date resolved:** on 2026-09-27 the post showed **Mar 22, 2024**, and
    its own metadata gives `2024-03-22T00:00:00.000Z`. This record,
    `mailctl server test`'s note, and the refusal message all say 2024-03-22
    ([#102][i102]).

### Connecting to IMAP

- **IMAP 993 (SSL/TLS) or 143 (STARTTLS), full-email-address username,
  per-account hostname.**
  - Source: the public [Email Clients and Webmail][docs-clients] guide,
    fetched 2026-12-22: *"Set incoming IMAP to port 993 with SSL/TLS"*, 143
    with STARTTLS among the *"Other encrypted options"*, *"the full mailbox
    address as the username"*, and *"Copy Server Hostname"* from the panel.
    The [Quick Setup Guide][docs-quick], fetched the same day, gives the same
    two ports.
  - That the hostname is "the same as your primary MX record" rests on the
    panel's own *Email Clients* page, which is behind a login. Its fetch date
    was not recorded, and it has not been re-read.
  - The [iOS Mail guide][docs-ios], fetched 2026-12-22, agrees: the incoming
    server is *"`[your-server-name].mxrouting.net`"*, port *"993"*, *"Use
    SSL"* on, and the username is *"Your full email address"*. It offers 143
    only as a port that *"might work if 993 is blocked"*.

### Sending mail

Every page here was fetched 2026-12-24. The sends of 2026-12-28 did not
match two of these entries, the ones on who a login may send as and on
Alias Sending (*Sending as another address, 2026-12-28*, below).

- **SMTP 465 (SSL/TLS), or 587 or 2525 (STARTTLS)**, on the same hostname as
  IMAP, with the mailbox's own login: *"Set outgoing SMTP to port 465 with
  SSL/TLS, with authentication enabled using the mailbox credentials"*
  ([Email Clients and Webmail][docs-clients]). mailctl's default is 465.
- **A login sends as its own address only, unless Alias Sending is on.** The
  refusals are *"550 Envelope sender [sender address] is not permitted for
  your login [login]"* and *"550 From header is not permitted for your login
  [login]"*, and the *"exact wording can vary between servers"* ([SMTP
  rejections][docs-rejections]). `smtp.py` reads `sender_refused` from the
  words the two share. **Observed otherwise on 2026-12-28**: a send as an
  alias was accepted with Alias Sending off.
- **Alias Sending is a switch on each domain**, in the control panel under
  Domains › the gear icon (Settings) › Alias Sending. It lets every mailbox
  on that exact domain send as any other address on it, and *"does not grant
  permission to send from another domain"* or a subdomain ([Send as
  alias][docs-alias]). **Observed otherwise on 2026-12-28**: a send as an
  address on the account's second domain was accepted, with the switch on.
  `provider.py` records what this entry and the one above say, in its
  `send_as` field. mailctl uses it to caution, never to refuse.
- **400 messages an hour for each address** ([Service
  Limits][docs-limits]). The limit *"is tied to the authenticated mailbox
  login"*, whatever the From address ([SMTP rejections][docs-rejections]).

### The REST API has no filter surface

- **The REST API exposes nothing for filters or Sieve.** Verified twice, two
  ways: against the published OpenAPI document (26 paths, none filter-related)
  and against MXroute's own 4.0.1 changelog, which enumerates the API's
  categories in full — Domains, Email Accounts, Forwarders, Spam Settings,
  Catch-All, DNS Information, Quota, Reseller. This is the load-bearing fact
  behind [ADR 0001][adr1].
  - **Wording trap:** that changelog describes *"Forwarders — set up and
    manage email forwarding **rules**"*. "Rules" there means **forwarders**,
    not Sieve rules. Do not read it as filter support and re-open the
    question.
  - Sources: [the OpenAPI document][api-openapi] (`info.version` 1.0.0) and
    [the 4.0.1 changelog][cl-401], both re-fetched 2026-12-22. There were
    still 26 paths, and none mentions Sieve or a mail filter. The only
    "filter" text is the spam-settings description, which is about spam
    scoring.

### Announced changes

MXroute is changing the software under the account. These are what it has
said, most recent first. They are the standing trigger for a refresh
(CONVENTIONS.md › *Providers are probed and read*).

- **MXroute 4.1, in progress** ([changelog][cl-41], fetched 2026-12-22,
  undated, *"a living preview"*). The items this record already listed have
  not changed status since 2026-09-27:
  - an in-house webmail is **deployed**: *"It's now live at
    webmail.mxroute.com"*;
  - *"Replace Roundcube with In-House Webmail"* and *"Replace Crossbox with
    In-House Webmail"* are **in development**;
  - *"Replace DirectAdmin with the New Panel"* is **in development**, for
    *"customers still using DirectAdmin"*. *"Newer customers have been using
    the new panel exclusively since late 2025"*;
  - *"Self-Service Spam Filter Settings"* and a *"User-Configurable Spam
    Folder"* are **in development**. For the second, *"You'll be able to pick
    the destination folder for filtered mail and set the score threshold that
    triggers the move"*;
  - *"Simplified Default Folders"* is **in development**: new accounts will
    start with fewer folders, which the page does not name. *"This affects
    newly created accounts only, so existing mailboxes won't be touched."*
    When it ships, re-read *Default folders and their aliases*;
  - *"AI Spam Filtering"*, on an in-house model, is **in development**;
  - a limit on the REST API's adding and removing of domains, *"one every 10
    seconds per user"*, is **deployed**. mailctl does not use that API.

  The page says nothing about IMAP, Dovecot, or Sieve.
- **Changes may come unannounced.** The [changelog index][cl-index], fetched
  2026-12-22, says backend changes *"are implemented continuously without
  specific version announcements"*. Its newest dated release is still 4.0.1,
  2026-05-07.
- **MXroute 4.0.1** ([changelog][cl-401], fetched 2026-12-22):
  *"chocobo.mxrouting.net"* is the first server without DirectAdmin access,
  and Dovecot 2.4 servers *"have seen improved IMAP performance"*.
- **Dovecot 2.3 → 2.4** ([blog, 2026-03-04][blog-dovecot24], fetched
  2026-12-22): six servers run 2.4, namely *"blizzard.mxrouting.net,
  chocobo.mxrouting.net, fusion.mxrouting.net, sunfire.mxrouting.net,
  taylor.mxrouting.net, and wednesday.mxrouting.net"*, and *"The rest of
  the fleet will be there eventually."* The post describes a quota-reporting
  change and nothing about Sieve, ManageSieve, or IMAP behaviour.
- **The migration plan** ([blog, *Ripping off bandages*,
  2026-07-19][blog-bandages], fetched 2026-12-22): MXroute plans to
  *"migrate away from DirectAdmin, Crossbox, and Roundcube"* this year. The
  post says nothing about filters, Sieve, or Dovecot. It links
  [*The Next Chapter*][blog-next] (2025-12-05, the new control panel) and
  the Dovecot 2.4 post above. The statement was first recorded here without
  a URL, and CONVENTIONS.md › *Discover, don't hardcode* cites it. This
  post and the 4.1 changelog are now its sources.
- **Custom webmail branding** ([the guide][docs-branding], fetched
  2026-12-22): the in-house webmail on a hostname of the customer's own, by a
  CNAME to `webmail-connect.mxroute.com`. The separate [custom
  hostnames][docs-hostnames] guide, fetched the same day, is for IMAP, SMTP,
  and *"the legacy Roundcube webmail"*, as the branding guide calls it.
- **The webmail links differ.** *"Do not assume the server-specific webmail,
  one-click Roundcube, and central webmail links all open the same
  application or share all features"* ([Email Clients and
  Webmail][docs-clients], fetched 2026-12-22).
- **Not this webmail:** [*Introducing the New MXroute Webmail
  Upgrade*][blog-2023] (2023-05-11, fetched 2026-12-22) calls itself
  in-house, but describes *"a unified Roundcube instance"*.

**Known condition, not news: the in-house webmail exists and Roundcube is
still in place.** As of 2026-12-22, no MXroute source found documents the
in-house webmail beyond the lines above. There is a branding guide but no user
guide, nothing on its filters, Sieve, or folders, and no date for retiring
Roundcube. The replacement is *in development*, not done. A small team
announcing a multi-phase migration and delivering it over time is the expected
state of this host, and MXroute has been reliable for years. So the webmail
being live is **not** a reason to re-raise the migration as if it had moved.
Re-check only when a new changelog entry or post says a phase finished, or
when mailctl starts relying on webmail behaviour. Operator, 2026-09-27:
*"this is a known condition--storing these details will help prevent this
from coming up again."*

**Two of mailctl's MXroute assumptions are exposed to the webmail change.**
The Roundcube `# rule:[NAME]` dialect the provider writes back is
Roundcube's. And *webmail shows only subscribed folders* is how Roundcube
behaves ([#38][i38]). Whether the in-house webmail keeps either is under
*Unknown*.

**The second is declared as a capability: `folder_visibility`**
([#39][i39]). Because MXroute declares it, mailctl offers
`folder subscribe`, `folder unsubscribe`, and `--no-subscribe`, subscribes
each folder it creates, and carries subscriptions across a rename. The basis
is Roundcube's behaviour as recorded on [#38][i38] and *Folder
subscription* below. It is not an MXroute statement, and it has not been
re-probed. If the in-house webmail shows everything `LIST` returns, this
declaration is wrong for MXroute, and it should be set to `False`.

### The filtering stage before Sieve

This is documented by DirectAdmin, the software, and not by MXroute. It was
researched on [#30][i30], and [docs/MXROUTE.md › *A filtering stage mailctl
cannot see*][stage] is the user-facing account of it.

- DirectAdmin's **Email Filters** panel writes an **Exim** filter. It runs
  after Exim has accepted the message and before delivery, which is where
  Sieve runs. A match ends address processing, so Sieve never sees the
  message. DirectAdmin's documentation calls it *"a very basic Exim filter
  that lets you drop messages which Exim has already accepted"*.
- Its rules are **block-only**. `type` is `domain`, `email`, `word`, or
  `size`, and `where` is `inbox`, `delete`, `spamfolder`, or
  `userspamfolder`.
- MXroute's own `enable_spamd.sh` writes `where=delete`, so high-scoring
  mail is discarded before Sieve.
- The filters need **User-level (domain-owner) credentials**. DirectAdmin's
  Email Level gives a mailbox user password change and a vacation message,
  and nothing else. DirectAdmin's JSON API has no filter endpoints: #30
  checked the live demo `swagger.json`.
- **MXroute documents neither this filter nor Sieve.** On 2026-12-22 the text
  of every page in the [documentation][cl-index]'s sidebar was searched, and
  none mentions Sieve. The one MXroute page found that does is the `redirect`
  post (*`redirect` is disabled*). [Expert Spam Filtering][docs-expert] is a
  different mechanism, SMTP-level rejection.
- **MXroute's own account of the spam-folder option may describe this stage.**
  It says DirectAdmin still offers delivery to the recipient's spam folder
  (*The removed spam-folder option*), and `userspamfolder` above reads like
  the same thing. That is an inference: the post names neither Exim nor the
  filter.
- #30 recorded neither the DirectAdmin URLs nor their fetch dates. That
  gap is recorded rather than filled.

### Roundcube's disabled rule

This is documented by Roundcube, the software, and not by MXroute:
**documented (upstream Roundcube source, 2026-09-28)**, not observed on
MXroute's instance. Read from the managesieve plugin's
[`rcube_sieve_script.php`][rc-script] at `master`
(`cbf2500dd8db`), fetched 2026-09-28 ([#158][i158]).

- **Writing.** A disabled rule is written as `if false # <its test>`:
  `'if ' . ($rule['disabled'] ? 'false # ' : '')`, then the test, then a
  CRLF and the body's `{`. The body is kept. The name marker stays
  `# rule:[NAME]`.
- **The test is on one line.** Several tests are joined by a comma and a
  space inside `allof (...)` or `anyof (...)`; a single test is written
  bare, or inside `allof (...)` when the rule says *all of*.
- **Reading.** Right after `if`, the parser matches
  `/^\s*false\s+#\s*/i` and then reads the rest of that line as the test.
  So the comment must stay on the `if false` line, directly after `false`.

mailctl's `disable-rule` and `enable-rule` write and read exactly this
form, so a rule switched off in either shows as off in the other. Whether
MXroute's Roundcube is a version with this code is under *Unknown*.

## Observed

### `mailctl test`, 2026-08-14, one account

The server's name was not recorded. The 2026-09-28 probe recorded it for
the same account (*Identity and the IMAP capability list, 2026-09-28*),
but nothing records that the account was on that server in August.

A live read against a single MXroute server settled several of these. It is a
**separate tier on purpose**: an observation is stronger than a guess and
weaker than documentation, and it describes *that server* rather than MXroute.

| Observed | Value |
|---|---|
| ManageSieve port + TLS | **4190 + STARTTLS works** — the protocol default was right |
| Folder delimiter | **`.`** — Maildir++, as the blog-post path suggested |
| Spam folder | **`INBOX.spam` exists** |
| Active script name | **`managesieve`** |
| `vacation` | **advertised** |
| `enotify` | **not advertised** |
| `FILTER=SIEVE` | **not advertised** — no server-side retroactive filtering |
| `spamtest`, `extlists` | **not advertised** |
| `regex`, `mailbox`, `imap4flags`, `copy`, `envelope` | **advertised** |

**This does not license hardcoding any of it**, and the reason matters: the
tool discovers these at runtime not because we were unsure what *this* account
reports, but because MXroute is mid-migration on both its panel and Dovecot
(CONVENTIONS.md › *Discover, don't hardcode*). An observation dated today says
nothing about the same server next quarter, and nothing about anyone else's
server. The script name in particular is a per-server configuration value
(`managesieve_script_name`), so it is the **least** generalizable item here.

**`vacation` being advertised changes the status of our refusal.** mailctl
still refuses both `vacation` and `notify`, but they are no longer refusals of
the same kind: `enotify` is **not advertised** on this server, while
`vacation` **is** — so declining to emit it is a **deliberate choice of ours**
(the control panel does autoresponders, and a Sieve autoresponder has real
footguns), where declining an action the server never advertised is barely a
choice at all.

The shared refusal message is still correct for both and needs no tailoring:
it says the refusal is ours rather than a documented MXroute restriction, and
points at `mailctl server test` to find out what this server actually advertises.
Distinguishing the two in the message would bake a per-server observation into
a string, which is precisely what CONVENTIONS.md › *Discover, don't hardcode*
exists to prevent.

Half the trigger on the `vacation` icebox entry has therefore fired; see
[ICEBOX.md](../../../ICEBOX.md).

### Identity and the full capability sets, 2026-08-14

Recorded on [#18][i18] and [#16][i16], the same day and the same account.
The probe was a direct read of each protocol's responses, but the command
that did it was not recorded.

| Observed | Value |
|---|---|
| ManageSieve `IMPLEMENTATION` | **`Dovecot Pigeonhole`**, no version |
| IMAP `ID` | **`name: Dovecot`**, no version |
| ManageSieve `SASL` | **`PLAIN`** only |
| IMAP `CAPABILITY` | **39 entries**; the list itself, and whether it was read before or after login, were not recorded |
| Sieve extensions | **23**, listed below |

The Sieve extensions, as the server listed them:

```text
body, comparator-i;ascii-numeric, copy, date, duplicate, encoded-character,
envelope, environment, extracttext, fileinto, foreverypart, ihave,
imap4flags, include, index, mailbox, mime, regex, reject, relational,
subaddress, vacation, variables
```

**Both identity strings are version-free**, and that is deliberate
hardening. So nothing a client can see says which Dovecot this is, and the
capability set is the only durable description of the server. That is why
quirks are keyed on behaviour and capabilities, never on a version
([ADR 0006][adr6]). The two strings are also what selects the
`components/imap/servers/dovecot.py` and
`components/managesieve/servers/pigeonhole.py` profiles.

### Identity and the IMAP capability list, 2026-09-28

Recorded on [#120][i120]. The server was **`heracles.mxrouting.net`**, and
every value below was read **after login**. The probe was one read-only IMAP
session that ran `CAPABILITY`, `ID`, and `NAMESPACE` through `ImapSession`
from a throwaway script. No mailctl command prints all three yet; that is
the gap [#101][i101] closes.

| Observed | Value |
|---|---|
| IMAP `ID` | **`name: Dovecot`**, no version, as on 2026-08-14 |
| IMAP `NAMESPACE`, personal | **`(("", "."),)`**: an empty prefix, delimiter `.` |
| IMAP `CAPABILITY` | **43 entries**, listed below |

The IMAP capabilities, as the server listed them:

```text
BINARY CATENATE CHILDREN COMPRESS=DEFLATE CONDSTORE CONTEXT=SEARCH ENABLE
ESEARCH ESORT I18NLEVEL=1 ID IDLE IMAP4REV1 INPROGRESS LIST-EXTENDED
LIST-STATUS LITERAL+ LOGIN-REFERRALS METADATA MOVE MULTIAPPEND NAMESPACE
NOTIFY PREVIEW PREVIEW=FUZZY QRESYNC QUOTA REPLACE SASL-IR SAVEDATE
SEARCHRES SNIPPET=FUZZY SORT SORT=DISPLAY SPECIAL-USE STATUS=SIZE
THREAD=ORDEREDSUBJECT THREAD=REFERENCES THREAD=REFS UIDPLUS UNSELECT
URL-PARTIAL WITHIN
```

**The 39 of 2026-08-14 and the 43 here cannot be compared.** A server may
advertise a different list before and after login, and the earlier count
does not say which it was. So the difference is **not** evidence of drift,
and it is not recorded as drift.

**The empty `NAMESPACE` prefix bears on [#116][i116].** On this server a
new top-level folder sits at the root, not under `INBOX`.

`heracles.mxrouting.net` is not one of the six servers the 2026-03-04
Dovecot post names as running 2.4 (*Announced changes*). That post is six
months older than this probe, and the server reports no version, so which
Dovecot it runs is still unknown.

### Sieve extensions and ManageSieve capabilities, 2026-09-29

Read with `mailctl probe --json` ([#101][i101]) on
**`heracles.mxrouting.net`**, one account. The ManageSieve capability list
is the one the server sends **before login**; sievelib does not read it
again after AUTHENTICATE, so `OWNER` and `MAXREDIRECTS`, which a server
sends only after login, are not in it.

| Observed | Value |
|---|---|
| ManageSieve capabilities, before login | `IMPLEMENTATION`, `SASL`, `SIEVE`, `VERSION` |
| ManageSieve `IMPLEMENTATION` | **`Dovecot Pigeonhole`**, no version |
| Sieve extensions | **24**, listed below |
| Active script | `managesieve` |
| IMAP | `name: Dovecot`, 43 capabilities after login, delimiter `.`, personal `NAMESPACE` prefix empty, as on 2026-09-28 |

```text
body, comparator-i;ascii-numeric, copy, date, duplicate, editheader,
encoded-character, envelope, environment, extracttext, fileinto,
foreverypart, ihave, imap4flags, include, index, mailbox, mime, regex,
reject, relational, subaddress, vacation, variables
```

**`editheader` is new against the 23 of 2026-08-14**; the other 23 are
unchanged. The earlier list is from a server whose name was not recorded,
so this is a difference between two readings, not established drift on
one server.

### The spam folder's role, 2026-12-21

**The account's owner reports `INBOX.spam` as provided by the server** on
their own account. What makes it, and whether anything is delivered there, is
not known (*Unknown*, below). **The server appears to mark the folder with no
role**: a client reading mailctl's folder list showed it with no role, and the
2026-12-22 listing agrees (*Probe and folder roles, 2026-12-22*). No
probe has recorded the folder's `LIST` attributes. `SPECIAL-USE` is advertised
(*Identity and the IMAP capability list, 2026-09-28*), so a server may mark a
junk folder. `INBOX.spam` sits directly under the inbox, and `spam` is one of
the documented aliases (*Default folders and their aliases*, above), so
mailctl gives it the junk role beside any folder the server marks `\Junk` or
the `junk_folder` setting names. A role the server or a setting gives
`INBOX.spam` itself is kept, and an account without the folder gets no junk
folder this way ([#584][i584], [#616][i616]).

### Probe and folder roles, 2026-12-22

`mailctl server probe --json`, run by the account's owner at 10:02 UTC on
**`heracles.mxrouting.net`**, the same server as on 2026-09-28 and 2026-09-29
([#616][i616]). **Nothing it reports has changed since then.**

| Observed | Value | Against the last reading |
|---|---|---|
| ManageSieve `IMPLEMENTATION` | **`Dovecot Pigeonhole`**, no version | no change from 2026-09-29 |
| ManageSieve capabilities, before login | `IMPLEMENTATION`, `SASL` (`PLAIN`), `SIEVE`, `VERSION` (`1.0`) | no change from 2026-09-29 |
| Sieve extensions | **24** | the same 24 as on 2026-09-29 |
| Active script | `managesieve` | no change from 2026-09-29 |
| IMAP `ID` | **`name: Dovecot`**, no version | no change from 2026-09-28 |
| IMAP `CAPABILITY`, after login | **43 entries** | the same 43 as on 2026-09-28 |
| Folder delimiter | **`.`** | no change from 2026-09-29 |
| IMAP `NAMESPACE`, personal | an empty prefix, delimiter `.` | no change from 2026-09-28 |

ManageSieve was reached on port 4190 with STARTTLS, and IMAP on 993.

**Folder roles**, from `mailctl folder list --json` earlier the same day, run
before mailctl gave roles to the documented aliases:

| Folder | Role |
|---|---|
| `Archive` | `archive` |
| `Drafts` | `drafts` |
| `Junk` | `junk` |
| `Sent` | `sent` |
| `Trash` | `trash` |
| `INBOX`, `INBOX.spam`, and the account's own folders | none |

So the server appears to mark `Junk` and not `INBOX.spam`. The listing gives
each folder's role, not the raw `LIST` attributes behind it, which are still
unrecorded. Every folder was subscribed, `Junk` included; on 2026-08-14 `Junk`
was not (*Folder subscription*, below). What subscribed it is not known.

### Folder subscription, 2026-08-14

Recorded on [#38][i38]. A read-only comparison on the same account found
`LIST` returning 8 folders and `LSUB` 6. `INBOX` and `Junk` existed and
were not subscribed. So `CREATE` did not subscribe on this server. That is
the protocol's behaviour and not a Dovecot quirk ([ADR 0006][adr6]
*Amendment*), and the `imap` component subscribes explicitly for every
server.

### Folder rename, 2026-08-14

Recorded on [#5][i5]. A rename done by hand on the same account moved the
folder and its 360 messages, and left the new name out of `LSUB`, so
webmail stopped showing it. That is the protocol's behaviour too: `RENAME`
does not carry a subscription (RFC 3501 section 6.3.5). Whether the old
name stayed in `LSUB` was not recorded. `rename-folder` does not depend on
either answer: it subscribes each new name that was subscribed before,
drops any old name still listed, and reads `LSUB` back afterwards. The
container tier's Dovecot 2.4 did the same on 2026-09-29, keeping the old
names subscribed; that is a local server, not an MXroute one.

### Sending as another address, 2026-12-28

Recorded on [#531][i531]. The account's owner sent each message with
`scripts/send_check.py` at `d2aa9a7`, logged in as `mailbox@domain`, to one
Gmail address. Each send put the address under *Sent as* in both the envelope
sender and the `From` header. The server's name was not recorded.

| Sent as | Alias Sending | Documented | Server's answer | Arrived |
|---|---|---|---|---|
| `mailbox@domain`, the login | on | accepted | **accepted** (`OK id=…`) | yes |
| `alias@domain` | on | accepted | **accepted** | yes |
| `alias@domain` | **off** | refused, 550 | **accepted** | yes |
| `someone@otherdomain`, the account's second domain | on | refused | **accepted** | yes |
| an address on `domain` with no mailbox or forwarder | on | not stated for such an address | **accepted** | yes |

**Nothing was refused, and no bounce was found** in the inbox or either spam
folder afterwards. Every message arrived with its `From` as sent. For the
send with the switch off, the panel was reopened and read *Off* first. For the
last send in the table, *on* is inferred from the order: it came straight
after the second-domain send, which the owner reports was made with the
switch on.

**So this server did not hold the login to its own address.** mailctl cannot
count on MXroute to refuse a wrong `From`. The documented refusal may still
come on another account or server, so `sender_refused` stays.

What Gmail's `Authentication-Results` said, for the three copies recorded:

| Sent as | SPF | DKIM | DMARC |
|---|---|---|---|
| `mailbox@domain` | pass | pass, signed as `domain` | pass |
| `alias@domain`, switch off | pass | pass, signed as `domain` | pass |
| `someone@otherdomain` | pass | pass, **signed as `domain`**, the login's | pass, **on SPF alone** |

- **A message from the second domain is signed by the login's domain.** That
  signature does not match the `From` domain, so DMARC rests on SPF. If a
  receiver forwards the message, SPF can be expected to fail, and DMARC with
  it. This is an inference; no forwarded copy was read.
- **MXroute adds `X-Authenticated-Id: mailbox@domain`**, the login's address
  whatever the `From`; every copy whose headers were read has it. None of
  the pages under *Sending mail* mentions it. mailctl does not work around
  it: hiding the login is the mail host's job, not mailctl's (operator,
  2026-12-28, [#531][i531]).

This is one account on one day, with one receiver. What it leaves open is
under *Unknown*.

### Which header names the address a message was sent to, 2026-12-28

Recorded on [#532][i532]. The account's owner read the headers of delivered
messages with `mailctl mail view --headers-only`: six copies of one message
sent from an outside account to several addresses at once, one message sent
to a plus address, and two from a mailing list. The server's name was not
recorded.

| Sent to | `Envelope-to` | `Delivered-To` |
|---|---|---|
| `mailbox@domain` | the same | `mailbox@domain` |
| `alias@domain`, in `To` | the same | `mailbox@domain` |
| `alias2@domain`, in `Cc` | the same | `mailbox@domain` |
| `alias3@domain`, by Bcc | the same | `mailbox@domain` |
| `nonexistent@domain`, by the catch-all | the same | `mailbox@domain` |
| `word+tag@domain`, by the catch-all | the same | `mailbox@domain` |
| `mailbox+tag@domain`, a plus address | the same, tag kept | `mailbox@domain` |
| `alias4@domain`, by a mailing list it is subscribed to | the same | `mailbox@domain` |

- **`Envelope-to` names the address the copy was sent to**, in every case.
  It was still there on the two list messages, which a filter had moved to
  another folder.
- **The `for` of the `Received` line Exim adds on taking the message in says
  the same**, in every case. Older `Received` lines are other servers'; on
  the list messages they name the list's address.
- **Exim's line is the second newest.** The newest is the local LMTP
  hand-off: in the one message whose protocol words were read, the newest
  line said `with LMTP` and the one below it `with esmtps`. On the six copies
  the newest line's `for` named the mailbox. The position was read on that
  one message and on the six copies only.
- **`Delivered-To` named the mailbox in every case**, so it cannot tell an
  alias from it.
- **`To` and `Cc` are what the sender wrote.** They were the same on all six
  copies and left out the Bcc address. On the list messages they named no
  address of the mailbox's.
- **The six copies arrived separately, one for each address, and share one
  `Message-ID`.** Showing such copies as one message is [#764][i764].
- **Absent from all six copies:** `X-Original-To`, `X-Envelope-To`,
  `X-Delivered-To`, `X-Forwarded-To`, `X-Forwarded-For`, `X-Real-To`,
  `X-Rcpt-To`, `Original-Recipient`, and `Resent-To`.

`delivery.py` holds which headers mailctl reads, and in what order. What this
leaves open is under *Unknown*.

### The 2026-09-27 library evaluation

The evaluation behind [ADR 0006][adr6] was about `sievelib` and
`IMAPClient`, and **it found nothing new about MXroute's servers**. Its one
MXroute input was the identity pair above, which it used to choose the
server modules. Neither module carries a quirk yet. Recorded so that the
evaluation is not later mistaken for a probe.

## Unknown

Say so plainly rather than filling the gap:

- **Whether any of the observations above generalize.** MXroute documents
  neither the ManageSieve port, the TLS mode, the delimiter, nor the extension
  set. Every one of those rows is one server on one day.
- **ManageSieve script-size, script-count, and rate limits.** Nothing in the
  `CAPABILITY` response speaks to these, so a live read cannot settle them.
- **Which server the 2026-08-14 observations came from.** The 2026-09-28
  ones came from `heracles.mxrouting.net`, but which Dovecot that server
  runs is not known.
- **What the in-house webmail does with the script and the folder list.**
  It might keep reading and writing the Roundcube `# rule:[NAME]` dialect,
  or it might ignore rule names. It might show only subscribed folders, or
  everything `LIST` returns. It might edit the same active script or keep
  filters somewhere else.
- **Whether Sieve subscribes a folder it creates with `fileinto :create`.**
  RFC 5490 says nothing about subscription, and this account has never been
  seen doing it either way. `mailctl`'s `--no-mail` wording depends on this
  staying unknown.
- **Whether a given account has the DirectAdmin Exim filter,** including
  accounts set up since MXroute began phasing DirectAdmin out.
- **Whether the panel's *Spam Filters* menu is DirectAdmin's
  `CMD_EMAIL_FILTER`,** and whether the customer panel is DirectAdmin's.
  These are marked UNCONFIRMED on [#30][i30], and both sit badly against
  the phase-out. MXroute's page on the menu describes a SpamAssassin
  threshold and sender lists (*Spam filtering settings*), and does not say
  what applies them.
- **Whether port 143 with STARTTLS works.** It is documented (*Connecting to
  IMAP*), and no probe has used it: the 2026-12-22 one used 993.
- **Whether MXroute's Roundcube writes a disabled rule the way upstream
  does** (*Roundcube's disabled rule*). Settle it by switching one rule
  off in the webmail and reading the script with `mailctl show`.
- **Whether `LIST-STATUS` answers as advertised here.** Both it and
  `STATUS=SIZE` are in the 2026-09-28 list, and `folders --counts` has run
  against the container tier's Dovecot 2.4 but not yet against this
  server. The read-only live check's `folder-counts` test settles it.
- **Whether this server reports `UIDVALIDITY`, and keeps it.** The
  protocol requires it, and the container tier's Dovecot 2.4 gave a folder
  deleted and made again a new one; this server has not been read. The
  read-only live check's `uidvalidity` test settles the first half.
- **Whether this server's IMAP `CAPABILITY` list changes at login.** Only
  the after-login list is recorded, so the 2026-08-14 count cannot be
  placed against it.
- **How MXroute's Pigeonhole behaves for any advertised Sieve extension
  beyond listing it** (*Not yet used › Sieve*): the `subaddress`
  separator, how long `duplicate` remembers an ID, which headers
  `editheader` may change, and the `vacation` minimum are all the
  implementation's to choose, and none has been read or probed.
- **Which recipient a Sieve `envelope` test sees here.** A stored message
  names the address it was sent to in `Envelope-to`, but the LMTP hand-off
  names the mailbox (*Which header names the address a message was sent to,
  2026-12-28*). Sieve is taken to run after that hand-off, so
  `envelope "to"` may see only the mailbox's address. Both are inferences;
  no such rule has been run. The answer decides which header the IMAP pass
  would read to reproduce an `envelope` rule.
- **Whether a stored message names the envelope sender in a header.** Not
  recorded on 2026-12-28.
- **What `Envelope-to` holds when one delivery answers several of the
  mailbox's addresses.** It was not seen on 2026-12-28, when each address
  got its own copy. When there are several, mailctl treats the header as not
  settling the address, and reads the `for` of Exim's `Received` line
  instead ([#532][i532]).
- **Whether older mail has `Envelope-to`.** This was not checked.

- **What makes `INBOX.spam`, and where mail judged spam is delivered**
  (2026-12-22, [#616][i616]): to `INBOX.spam`, to `Junk`, or to neither. The
  likely explanation for the folder is the option MXroute removed from its
  panel, which delivered to `INBOX.spam` (*The removed spam-folder option*).
  Nothing shows that this account ever had it on, and the post does not say
  what became of existing folders, or what happens to scored spam now. The
  account's owner reports the folder as the server's, but copied the two
  messages in it there by hand, and believes SpamAssassin is not working or
  not set up on the account. So nothing read so far shows the server
  delivering to either folder. MXroute's page says `Junk` *"Stores messages
  flagged as spam"*, which has not been seen to happen.

- **When MXroute refuses a send as another address.** Its pages document a
  refusal, but on 2026-12-28 one account met none (*Sending as another
  address, 2026-12-28*; [#531][i531]). Whether another account or server
  refuses, at which step, and in what words has not been seen.
- **How MXroute answers when only the `From` header names another address**
  and the envelope sender stays the login's. Every send as another address on
  2026-12-28 changed both.
- **Whether a send as an address on the second domain, or as one with no
  mailbox or forwarder, is accepted with Alias Sending off.** On 2026-12-28
  both were sent with it on.
- **How a receiver other than Gmail judges a message sent as another
  address.**

## Not yet used

This is what the service offers and mailctl does not yet take advantage of.
It is the other half of the operator's requirement (CONVENTIONS.md ›
*Providers are probed and read*). An entry here is not a commitment to build
it. It records that the capability exists, so that a feature request can
start from it.

### Sieve

mailctl emits four of the 24 extensions advertised on 2026-09-29
(*Observed*): `fileinto`, `imap4flags`, `mailbox`, and, since
[#152][i152], `body` for `add --body` (the emit table in
`components/managesieve/emit.py`). A rule using `body` has run against the
container tier's Dovecot 2.4 Pigeonhole, not yet against an MXroute
server. The two tables below cover all 24, from the reading [#16][i16]
asked for.

**Keep the tiers apart when reading them.** What an extension does is
**documented** by its defining document, an RFC for all but `regex`. That
the server lists it is **observed**, on one server on one day. How MXroute's Pigeonhole behaves for any of them beyond
listing it is **unknown**: nothing here was run against a mail server.

- **Sources.** The [IANA Sieve extensions registry][iana-sieve] (last
  updated 2024-10-15) names each extension's defining document. Each RFC
  was read from the RFC Editor, and the `regex` draft from the IETF
  archive. All were fetched 2026-09-29.
- **The parser column is measured.** Each extension's commands, tests, and
  tags were parsed in a minimal script with the repo's `sievelib` 1.5.0,
  offline, on 2026-09-29.

**None of the 24 is base language.** Each is named in `require` before
use. RFC 5228's base is `keep`, `discard`, `redirect`, `stop`, `if`, the
`header`, `address`, `exists`, and `size` tests, `allof` / `anyof` /
`not`, and the `i;octet` and `i;ascii-casemap` comparators. `fileinto`,
`envelope`, and `encoded-character` are defined inside RFC 5228, but as
optional extensions that must be `require`d. That corrects [#82][i82]'s table,
which labelled `fileinto` and `envelope` as core. The same table named the
`regex` document `draft-ietf-sieve-regex`; the registry's reference is
`draft-murchison-sieve-regex-07`, which expired in 2004 and never became
an RFC.

#### What each one is

| Extension | Defined in | What a rule could say that mailctl cannot | mailctl | sievelib 1.5.0 parses it |
|---|---|---|---|---|
| `body` | RFC 5173 | Match the whole undecoded body (`:raw`), or only parts of named content types (`:content`). `:text :contains` is already emitted | **emits** `body :text` | yes: `:raw`, `:content`, `:text` |
| `comparator-i;ascii-numeric` | RFC 4790 §9.1, under RFC 5228's `comparator-` prefix | Compare a header as a number (a spam score), with `relational` | no | **no**: the comparator is refused; a `require` line naming it is accepted |
| `copy` | RFC 3894 | `fileinto :copy`: file a copy without cancelling the implicit keep, so a later `discard` can still drop the inbox copy. mailctl's `--keep` writes an explicit `keep`, which nothing later cancels | no | yes |
| `date` | RFC 5260 | `date`: one part (year, hour, weekday, …) of a date header, in a chosen zone. `currentdate`: the same of the delivery time | no | yes: both tests, `:zone`, `:originalzone` |
| `duplicate` | RFC 7352 | True when a message with the same `Message-ID`, another header, or a given value was seen before, optionally within `:seconds` | no | **no** |
| `editheader` | RFC 5293 | `addheader` / `deleteheader`: change the header of the message as stored | no | **no** |
| `encoded-character` | RFC 5228 §2.4.2.4 | `${hex:…}` and `${unicode:…}` inside strings. mailctl writes UTF-8 directly and has no need of it | no | yes |
| `envelope` | RFC 5228 §5.4 | Match the SMTP `MAIL FROM` and this user's `RCPT TO` rather than the headers: mail sent to an alias, or Bcc'd | no | yes; not with `subaddress`'s `:detail` |
| `environment` | RFC 5183 | Facts about the interpreter: `domain`, `host`, `name`, `phase`, `remote-host`, `remote-ip`, `version`, … | no | yes |
| `extracttext` | RFC 5703 §7 | Put a MIME part's text in a variable. Useful only inside `foreverypart` and with `variables` | no | **no**: fails at `foreverypart` |
| `fileinto` | RFC 5228 §4.1 | — | **emits** | yes, with `:copy`, `:create`, `:flags` |
| `foreverypart` | RFC 5703 §3 | Loop over every MIME part, with `break` | no | **no** |
| `ihave` | RFC 5463 | Test at delivery whether an extension exists, and use it only if so. Adds `error` | no | **no**: neither `ihave` nor `error` |
| `imap4flags` | RFC 5232 | `setflag` / `removeflag`, the `hasflag` test, and `:flags` on `fileinto` / `keep` | **emits** `addflag` | yes: `addflag`, `hasflag`, `:flags` |
| `include` | RFC 6609 | Run another stored script (`:personal` or `:global`); `return` from it | no | **no** |
| `index` | RFC 5260 | `:index N` / `:last` on `header`, `address`, and `date`: test one occurrence of a repeated field, such as the first `Received` | no | **no** |
| `mailbox` | RFC 5490 | The `mailboxexists` test | **emits** `:create` | `:create` yes; `mailboxexists` **no** |
| `mime` | RFC 5703 §4 | `:mime` / `:anychild` on `header`, `address`, and `exists`, with `:type`, `:subtype`, `:contenttype`, `:param`: "any part is a PDF" | no | **no** |
| `regex` | draft-murchison-sieve-regex-07 | A `:regex` match type, POSIX extended regular expressions, on `header`, `address`, and `envelope` | no | yes |
| `reject` | RFC 5429 | Refuse delivery, with a reason sent back to the sender | no | yes |
| `relational` | RFC 5231 | `:count` (how many values: more than N recipients) and `:value` (`gt`, `ge`, `lt`, `le`, `eq`, `ne`) | no | yes with the default comparator; **no** with `i;ascii-numeric` |
| `subaddress` | RFC 5233 | The `:user` and `:detail` parts of `user+tag@` | no | **no**, on `address` or `envelope` |
| `vacation` | RFC 5230 | An autoresponder | no: refused by choice (*Observed*) and iceboxed | yes, every tag |
| `variables` | RFC 5229 | `set`, the `string` test, and `${name}` / `${1}` in strings, as in `fileinto "Lists/${1}"` from a `:matches` capture | no | partly: `set` and `${…}` yes; the `string` test and `set`'s modifiers (`:lower`, …) **no** |

#### Footguns, and each against the adoption tests

Each verdict is against the three tests in CONVENTIONS.md › *Rule
conventions* ([#17][i17]): (1) the IMAP pass can reproduce it on mail
already delivered; (2) it has an `EMIT_TABLE` entry and a decided absence
path; (3) the provider's own panel does not do it better. Test 1 decides
most of them. IMAP `SEARCH` is a case-insensitive substring match, with no
pattern, number, or MIME-part keys (RFC 3501 §6.4.4), so anything beyond
that means fetching and re-checking client-side, as mailctl already does
for `:matches`.

| Extension | Footgun | Verdict |
|---|---|---|
| `body` | A part that cannot be decoded MAY be read as US-ASCII, left out, or handled by local convention (RFC 5173 §5.2). IMAP `BODY` is substring-only, so `:matches` over a body needs the body fetched | **Adopted** ([#152][i152]) for `:text :contains`. `:raw` and `:content` would each need test 1 again |
| `comparator-i;ascii-numeric` | Input is cut at the first non-digit, so `"5.9"` equals `"5"`. A value not starting with a digit is positive infinity, so a missing or `n/a` score is larger than every number. No substring matching | Fails test 1 in practice: no numeric search, so every header in the folder is fetched and compared. Not now; only useful with `relational` |
| `copy` | Two copies count against quota. It differs from `fileinto` + `keep` only when a later rule might `discard` (RFC 3894 §1) | Passes test 1 (IMAP `COPY` without deleting). Adds little over `--keep`. Not a candidate |
| `date` | `date` reads a header the sender wrote, and is false when it is missing or unparsable (RFC 5260 §4). `currentdate` is the moment of delivery | Fails test 1. `SENTBEFORE` / `SENTSINCE` compare `Date:` to the day, ignoring time and zone; `currentdate` has no retroactive meaning |
| `duplicate` | Needs server-side state. The ID is recorded only when the script finishes; parallel deliveries can both miss (RFC 7352 §3) | Fails test 1: the server's tracking list cannot be read, so a pass cannot know what delivery counted as seen |
| `editheader` | `Received` and `Auto-Submitted` cannot be deleted, and a refused change is **silently** ignored (RFC 5293 §6). Later tests see the edited header | Fails test 1: an IMAP message is immutable; editing means appending a new message and deleting the old |
| `encoded-character` | Once required, any literal `${hex:` or `${unicode:` in a string is decoded | Nothing to adopt: mailctl writes UTF-8 |
| `envelope` | `to` is only the `RCPT TO` that delivered to this user (RFC 5228 §5.4). The envelope is not part of the stored message | Test 1 needs the envelope in a header of the stored message. MXroute writes the recipient in `Envelope-to` (*Observed*), but which recipient `envelope` sees here is *Unknown*. Not a candidate until that is settled |
| `environment` | Every value is the implementation's, and most describe the delivery moment | Fails test 1. Not a candidate |
| `extracttext` | Outside `foreverypart` it sets the variable to the empty string (RFC 5703 §7) | Fails test 1 without fetching every part. Not a candidate |
| `fileinto` | A missing folder MAY be an error, created, or delivered elsewhere (RFC 5228 §4.1). That is why mailctl uses `:create` | **Adopted** |
| `foreverypart` | Nesting depth MAY be limited by the implementation (RFC 5703 §3) | Plumbing for `mime` and `extracttext`, not a feature. Not a candidate alone |
| `ihave` | Requiring it turns off parse-time checking of extension use (RFC 5463 §4), so `CHECKSCRIPT` stops catching a misused extension; it fails at delivery | Not a feature to adopt; see *`ihave` against drift checks* below |
| `imap4flags` | `setflag` replaces any flags set before it; the flags held when the message is filed, the implicit keep included, are the ones stored (RFC 5232 §3) | **Adopted** (`addflag`). `removeflag` would pass test 1 (IMAP `STORE -FLAGS`). `hasflag` reads the script's own flag variable, empty when the script starts, not the stored message's flags, so it has no IMAP counterpart |
| `include` | A recursive include is an error at execution, never at upload; a missing script is an error unless `:optional` (RFC 6609 §3.1) | Structure, not an effect; mailctl merges into one active script. Not a candidate |
| `index` | Counts separate header fields, not addresses within one field (RFC 5260 §6) | Test 1 only by fetching the headers and picking the occurrence. Not now |
| `mailbox` | Whether `:create` subscribes the folder is *Unknown* | **Adopted** (`:create`). `mailboxexists` has no use in a filter mailctl writes |
| `mime` | Matches on part headers, not file contents; a message's own `Content-Type` is one part among the rest | Test 1 possible by fetching `BODYSTRUCTURE`, which the pass does not do yet. Blocked on the parser. Later, perhaps |
| `regex` | Not a standard. POSIX EREs, not Python's `re`: `\b`, `\w`, and back-references are unsupported, and Python reads `[[:lower:]]` as a plain character set without an error. A backslash is doubled by Sieve string escaping | Nearest to passing. Test 1 only if the re-check evaluates the same dialect; the risk is the halves disagreeing, which #17 exists to prevent |
| `reject` | Where the server cannot refuse during the SMTP transaction, it notifies the envelope sender, which spam forges: the "Joe-job" the RFC is written against (RFC 5429 §1) | Fails test 1: mail already delivered cannot be refused |
| `relational` | With the default `i;ascii-casemap` comparator `:value` compares as text, so `"10"` sorts before `"9"`; numbers need `i;ascii-numeric` | Test 1 only client-side; no count or order in IMAP `SEARCH`. Not now |
| `subaddress` | The separator is the implementation's; `+` is usual but not given (RFC 5233 §4) | Header form passes test 1 through the re-check, but `--to 'user+tag@'` already matches the same mail. The envelope form waits on `envelope`. Not a candidate |
| `vacation` | Reply loops and replies to lists are held back only by `:days` (default 7 or the site minimum) and the implementation's checks (RFC 5230 §4.1, §4.6) | Fails tests 1 and 3: replying to old mail is wrong, and the panel does autoresponders. Iceboxed |
| `variables` | Once required, every `${…}` in every string is expanded, and an unknown variable becomes the empty string, so `fileinto "Lists/${1}"` with no capture files into `Lists/` | Test 1 possible for `:matches` captures, client-side. Not a candidate alone |

**No extension passes all three tests today.** `regex` is the nearest: it
parses, its absence path is a refusal, and the re-check is already where a
pattern would be evaluated. It passes test 1 only if mailctl evaluates
POSIX EREs as Pigeonhole does, and that is not established. `mime` is the
next, once the parser and a `BODYSTRUCTURE` re-check exist.

#### The parser gaps, as measured

`sievelib` 1.5.0 refuses `duplicate`, `editheader`, `foreverypart` (and so
`extracttext`), `ihave` and `error`, `include`, `index`, `mailboxexists`,
`mime`, `subaddress`'s `:user` / `:detail`, the `i;ascii-numeric`
comparator, and `variables`' `string` test and `set` modifiers ([ADR
0006][adr6], gap S6). It accepts a `require` line naming any of the 24, so
the failure comes at the first use. **This matters before mailctl ever
emits one.** A rule written in the webmail with any of these makes the
active script unparseable, and a parse failure is a hard stop for every
command that merges into it ([ADR 0002][adr2]).

#### `ihave` against drift checks

`ihave` and `check-baseline` ([#19][i19]) answer the same question, *is
this extension still there?*, at different times and for different
readers:

- **`check-baseline` asks at command time and tells the user.** It compares
  a fresh probe with a saved one and reports what changed.
- **`ihave` asks at delivery time and tells nobody.** A rule wrapped in it
  keeps working, degraded, if the server drops the extension after
  upload. The script chooses its own fallback, or stops with `error`.

So `ihave` covers the gap between two probes, when no one runs mailctl. It
is not a replacement for drift checks. It has three costs. The script can
no longer be checked for extension misuse at upload (the footgun above).
sievelib cannot parse it. And the IMAP pass would have to choose the same
branch the server will choose at delivery, which it can only guess. Not
adopted.

### IMAP

mailctl uses `MOVE` when it is advertised, `UIDPLUS` for `UID EXPUNGE` in
the move fallback, `ID` to choose a server profile, and, since
[#159][i159], `SORT` for `search --sort`: one `UID SORT` when it is
advertised, a client-side sort when it is not. `SORT` was seen advertised
on 2026-09-28 (*Observed*); the sort has run against the container tier's
Dovecot, not yet against an MXroute server. `folders --counts`
([#157][i157]) uses `LIST-STATUS` to count every folder in one `LIST`, and
asks for each folder's size too when `STATUS=SIZE` is advertised; without
`LIST-STATUS` it is refused. Since [#204][i204] it reads the
`UIDVALIDITY` every `SELECT` and `EXAMINE` reports (base protocol, RFC 9051
section 2.3.1.1, so *Documented*), to refuse a UID from before a folder was
renumbered. It reads `FILTER=SIEVE` only to report on it. Of the 43 capabilities seen on 2026-09-28 (*Observed*), these could
serve mailctl. Each line says what it might do, not what will be built:

- **`SPECIAL-USE`**: find Trash, Junk, Sent, and Archive by their role
  rather than their name. It bears on rules that file to Trash, and on
  `INBOX.spam` versus `Junk`.
- **`NAMESPACE`**: the parent for a new folder, read from the server rather
  than guessed ([#116][i116]).
- **`PREVIEW`** / **`SNIPPET=FUZZY`**: a server-side preview line for
  `mailctl search`, without fetching bodies.
- **`ESEARCH`**, **`SEARCHRES`**, and **`WITHIN`**: cheaper searches, and
  finer age criteria. `WITHIN` and `SEARCHRES` were both advertised on
  2026-09-28 (*Observed*) and neither is used: `--older-than` ([#152][i152])
  is sent as IMAP4rev1's own `BEFORE`, with a date counted back from today,
  so it needs no extension and works to the day. `WITHIN`'s `OLDER` /
  `YOUNGER` would give it to the second.
- **`SORT=DISPLAY`**, **`ESORT`**, and **`THREAD=*`**: sorting by the
  displayed name rather than the address (`DISPLAYFROM`), sort results
  returned as ranges, and threading, for `mailctl search`. `SORT` itself
  is used (above); its `FROM`, `CC`, and `SUBJECT` keys are not.
- **`METADATA`**: per-mailbox annotations. Whether mailctl has a use for it
  is unclear; it is recorded as available.
- **`QUOTA`**: the account's quota is a setting on the account, so under
  the scoping rule `mailctl server test` could report it.
- **`NOTIFY`** / **`IDLE`**: push notification of new mail. Probably out of
  scope: mailctl is a one-shot CLI and holds no session open to be told
  anything.

### The host

- **Self-service spam settings and a user-set spam-folder threshold**,
  once MXroute 4.1 ships them. They are settings on the account, so under
  the scoping rule they are in scope if they are reachable with a mailbox
  credential. Where they will be reachable is unknown. Both were still in
  development on 2026-12-22. The threshold the panel has today is set for the
  hosting account and domain, not the mailbox (*Spam filtering settings*).
- **The REST API's spam settings, spam lists, and forwarders** exist, but
  the sibling [terraform-provider-mxroute][provider] owns them
  (CONVENTIONS.md › *The sibling repository*). They are listed here so that
  nobody reimplements them in mailctl.

### Offered, and out of reach

- **The DirectAdmin/Exim filtering stage.** mailctl can neither read it nor
  change it. It needs a domain-owner credential, which mailctl does not hold
  and should not ([#30][i30], closed). This is recorded so that nobody
  attempts it again. The mitigation is to say that the stage exists, which
  `mailctl server test` and [docs/MXROUTE.md][stage] do.

## Refresh log

| Date | What | How |
|---|---|---|
| 2026-08-14 | *Observed*: the `mailctl test` table, identity, capability sets, subscription | `mailctl test` and direct protocol reads on one account (#16, #18, #38); server name not recorded |
| 2026-09-27 | *Documented*: every public source re-fetched; announced changes added | WebFetch of the URLs above; OpenAPI paths counted; no probe run |
| 2026-09-27 | *Documented*: in-house webmail sources (migration post, branding guide, 2023 post); recorded as a known condition | Web search of docs, blog and community; no webmail documentation exists beyond these |
| 2026-09-28 | *Observed*: IMAP `CAPABILITY` (43, after login), `ID`, `NAMESPACE`; also a `mailctl test` read and the read-only CLI commands | One read-only IMAP session through `ImapSession` in a throwaway script (#101, #120); server `heracles.mxrouting.net` |
| 2026-09-28 | *Documented*: Roundcube's disabled-rule form | Upstream `rcube_sieve_script.php` read at `cbf2500dd8db` (#158); not probed on MXroute |
| 2026-09-29 | *Observed*: Sieve extensions (24, `editheader` new), ManageSieve capabilities before login, active script; IMAP unchanged | `mailctl probe --json`, read-only, server `heracles.mxrouting.net` (#101) |
| 2026-09-29 | *Not yet used › Sieve*: each of the 24 advertised extensions against its defining document, sievelib's parser, and the adoption tests | IANA registry, the RFCs, and the `regex` draft fetched; minimal scripts parsed with `sievelib` 1.5.0 offline (#16); no probe |
| 2026-12-21 | *Observed*: `INBOX.spam` exists, reported as provided by the server, and appears to have no role | The account owner's report (#584); no probe run |
| 2026-12-22 | *Documented*: the default folders, their aliases, and the empty IMAP path prefix | The two pages fetched (#616); no probe run |
| 2026-12-22 | *Unknown*: what makes `INBOX.spam`, and where spam is delivered | The account owner's report that its messages were copied there by hand (#616); no probe run |
| 2026-12-22 | *Documented*: every public MXroute source re-fetched; the removed spam-folder option, the spam settings, port 143, and the 4.1 items added; the branding guide found and the 2023 webmail post read. *Unknown*: the likely origin of `INBOX.spam` | Each URL fetched and its quotes checked; OpenAPI paths counted (still 26); the text of all 77 pages in the documentation's sidebar searched for Sieve (#616). The IANA, RFC, and Roundcube sources were not re-read |
| 2026-12-22 | *Observed*: identity, capability lists, Sieve extensions, active script, delimiter, and namespace, all unchanged; which folders have a role | `mailctl server probe --json` and `mailctl folder list --json`, read-only, run by the account's owner; server `heracles.mxrouting.net` (#616) |
| 2026-12-24 | *Documented*: the sending ports, who a login may send as, Alias Sending, and the hourly limit. *Unknown*: how a send as another address is answered | The four pages fetched (#533); no probe run and nothing sent |
| 2026-12-28 | *Observed*: sends as an alias (Alias Sending on and off), as an address on the second domain, and as an address with no mailbox or forwarder, all accepted; the alias send with it off and the second-domain send were against the documentation; the login's address added in `X-Authenticated-Id`. *Unknown*: what is left of how a send as another address is answered | `scripts/send_check.py`, run by the account's owner, and the headers of the copies Gmail received (#531); server name not recorded, and no page re-fetched |
| 2026-12-28 | *Observed*: which headers name the address a message was sent to. *Unknown*: which recipient a Sieve `envelope` test sees, whether a header names the envelope sender, `Envelope-to` with several addresses, and whether older mail has `Envelope-to` | The headers of delivered messages, read by the account's owner with `mailctl mail view --headers-only` (#532); server name not recorded, and no probe run |

**Due next:** a probe, by 2027-03-22 on the quarterly cadence. It should also
record each folder's `LIST` attributes, which no probe has. The in-house
webmail does not bring it forward; see *Known condition* above. Separately,
what the in-house webmail does with filters and folders is an *Unknown*. The
only way to settle it is to use it: create one filter there and read the
script back with `mailctl filterset show`.

[adr1]: ../../../adr/0001-standalone-cli-over-provider-resource.md
[adr2]: ../../../adr/0002-non-destructive-script-merge.md
[adr6]: ../../../adr/0006-two-layer-component-and-provider-architecture.md
[conv]: ../../../.claude/CONVENTIONS.md
[provider]: https://github.com/harleypig/terraform-provider-mxroute
[i16]: https://github.com/harleypig/mailctl/issues/16
[i17]: https://github.com/harleypig/mailctl/issues/17
[i18]: https://github.com/harleypig/mailctl/issues/18
[i19]: https://github.com/harleypig/mailctl/issues/19
[i30]: https://github.com/harleypig/mailctl/issues/30
[i5]: https://github.com/harleypig/mailctl/issues/5
[i38]: https://github.com/harleypig/mailctl/issues/38
[i39]: https://github.com/harleypig/mailctl/issues/39
[i101]: https://github.com/harleypig/mailctl/issues/101
[i102]: https://github.com/harleypig/mailctl/issues/102
[i116]: https://github.com/harleypig/mailctl/issues/116
[i120]: https://github.com/harleypig/mailctl/issues/120
[i152]: https://github.com/harleypig/mailctl/issues/152
[i157]: https://github.com/harleypig/mailctl/issues/157
[i158]: https://github.com/harleypig/mailctl/issues/158
[i159]: https://github.com/harleypig/mailctl/issues/159
[i204]: https://github.com/harleypig/mailctl/issues/204
[i82]: https://github.com/harleypig/mailctl/issues/82
[i532]: https://github.com/harleypig/mailctl/issues/532
[i584]: https://github.com/harleypig/mailctl/issues/584
[i531]: https://github.com/harleypig/mailctl/issues/531
[i764]: https://github.com/harleypig/mailctl/issues/764
[i616]: https://github.com/harleypig/mailctl/issues/616
[default-folders]: https://docs.mxroute.com/docs/default-folders.html
[path-prefix]: https://docs.mxroute.com/docs/general/imap-path-prefix.html
[iana-sieve]: https://www.iana.org/assignments/sieve-extensions
[rc-script]: https://github.com/roundcube/roundcubemail/blob/cbf2500dd8db31ada3fccf71e247c8d8c852c3d7/plugins/managesieve/lib/Roundcube/rcube_sieve_script.php
[blog-redirect]: https://blog.mxroute.com/why-we-disabled-redirect-sieve-filters-on-mxroute
[blog-spam]: https://blog.mxroute.com/why-we-removed-the-deliver-spam-to-spam-folder-option-in-panel-mxroute-com
[blog-dovecot24]: https://blog.mxroute.com/we-fixed-quota-reporting-then-dovecot-2-4-happened
[blog-bandages]: https://blog.mxroute.com/ripping-off-bandages
[blog-next]: https://blog.mxroute.com/the-next-chapter
[blog-2023]: https://blog.mxroute.com/introducing-the-new-mxroute-webmail-upgrade-all-your-email-needs-in-one-place
[docs-hostnames]: https://docs.mxroute.com/docs/branding/customhostnames.html
[docs-branding]: https://docs.mxroute.com/docs/branding/custom-webmail-branding.html
[docs-clients]: https://docs.mxroute.com/docs/panel/email-clients.html
[docs-rejections]: https://docs.mxroute.com/docs/troubleshooting/smtp-rejections.html
[docs-alias]: https://docs.mxroute.com/docs/send-as-alias.html
[docs-limits]: https://docs.mxroute.com/docs/presales/limits.html
[docs-quick]: https://docs.mxroute.com/docs/quick-setup.html
[docs-nospamfilter]: https://docs.mxroute.com/docs/presales/nospamfilter.html
[docs-spamfilters]: https://docs.mxroute.com/docs/panel/spam-filters.html
[docs-ios]: https://docs.mxroute.com/docs/general/ios-mail.html
[docs-expert]: https://docs.mxroute.com/docs/expert-spam-filtering.html
[api-openapi]: https://api.mxroute.com/openapi.yaml
[cl-index]: https://docs.mxroute.com/docs/changelog/
[cl-401]: https://docs.mxroute.com/docs/changelog/mxroute-4.0.1.html
[cl-41]: https://docs.mxroute.com/docs/changelog/mxroute-4.1.html
[stage]: ../../../docs/MXROUTE.md#a-filtering-stage-mailctl-cannot-see
