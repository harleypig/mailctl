# MXroute specifics

MXroute documents very little of its Sieve surface, so what mailctl knows
about it is kept in three tiers — documented, observed on one server, and
unknown — in the provider's record,
[mailctl/providers/mxroute/RECORD.md][record], which has the sources and
dates. Nothing is promoted a tier to make the documentation read better,
and nothing observed is built in: mailctl reads the capabilities, the
active script, and the folder delimiter from the server on every run.

## Documented

* The `redirect` action is **disabled server-side** — MXroute announced this
  on 2024-03-22, saying their own forwarders "are designed to properly handle
  SRS" where a Sieve redirect does not. `--redirect` fails with a pointer to
  the panel's Forwarders (or the `mxroute_forwarder` Terraform resource).
* **Every account has five folders**, `INBOX`, `Drafts`, `Sent`, `Trash`, and
  `Junk`, and one you delete is made again at the next login. `Junk` is not
  subscribed by default, so webmail may not show it until you run `mailctl
  folder subscribe Junk` ([Default Mail Account Folders][default-folders]).
* **Some other folder names stand for one of the special folders** (the same
  page, *Recognized Folder Aliases*):

  | Name | Stands for |
  |------|------------|
  | `spam`, `Spam` | Junk |
  | `Sent Messages`, `Sent Items` | Sent |
  | `Archive`, `Archives` | Archive |

  They are not made for you. mailctl gives a folder with one of these names
  that role, unless the server or a setting gives it another, and warns when
  you create a folder with one of these names or rename a folder to one; see
  [*Folder and provider*][folders]. Only a folder at the top level or directly
  under the inbox counts, in the case shown: `Spam` and `INBOX.spam` do, and
  `Lists.Spam`, `Work.Archive`, `SPAM`, and `Spammy` do not. MXroute does not
  say how closely its server matches.
* The special folders sit **at the top level**, beside the inbox, and the IMAP
  path prefix is empty ([IMAP Path Prefix][path-prefix]).
* The username is the **full email address**, on both IMAP and ManageSieve.
* The hostname is **per-account** — the same as your primary MX record, shown
  on the panel's Email Clients page. There is deliberately no default.
* IMAP is **993** (implicit TLS) or **143** (STARTTLS). mailctl picks the
  mode from the port: anything other than 143 is treated as implicit TLS.
* MXroute's REST API exposes nothing for filters or Sieve, which is why this
  tool speaks ManageSieve rather than an API.

## Observed on one server, not promised

A probe of one account's server saw these. They describe that server on
that day, not MXroute.

* **ManageSieve on port 4190 with STARTTLS worked.** That is the IANA/RFC
  5804 registered port and the Dovecot default, which is why it is
  mailctl's default; MXroute documents neither. `--sieve-port` and
  `--sieve-tls` exist because of that, and a connection failure says so
  rather than implying you mistyped.
* **The folder delimiter was `.`** (Maildir++, so `INBOX.Lists.News`), and an
  `INBOX.spam` folder existed — lowercase, not `INBOX.Junk`. mailctl assumes
  neither. An `INBOX.spam` your account does have is taken as a junk folder,
  since `spam` is one of the names above, even where the server marks another
  or `junk_folder` names one; where it probably came from is
  [below](#inboxspam-and-the-option-mxroute-removed). The delimiter is
  **detected at runtime** from the server's folder list, and folder names are
  matched against that list — type `Lists/News` or `INBOX.Lists.News` and the
  server's spelling is used for both the Sieve rule and the move. `mailctl
  folder list` is the authority for your account. The one exception is
  `--no-mail`, which has no folder list to consult and falls back to `.` (or
  `--delimiter`), and warns that it did.
* **`vacation` was advertised and `enotify` was not.** mailctl refuses both
  `vacation` and `notify` as **our own choice**, not as an MXroute
  limitation: the panel does autoresponders, and mailctl does not write
  either action. Its error says so and points at the control panel.
  `mailctl server test` prints what your server actually advertises.

Folder names are **case-sensitive**, except `INBOX` itself (RFC 3501), so
`INBOX.Lists` and `INBOX.lists` are two folders. When the folder you name
does not exist but one differing only in case does, mailctl warns and
names both — and with `--create-folder`, says a second folder will be
created beside it.

## Unknown

* **Whether any of the observations above hold for another server**, or for
  the same one after MXroute's migrations.
* **ManageSieve script-size, script-count, and rate limits.** There is no
  documented ceiling to design against.
* **Whether your account has a filter before Sieve** (below).
* **Where a message scored as spam goes**: to `Junk`, to `INBOX.spam`, to the
  inbox, or nowhere (next section).

The record lists the rest.

## `INBOX.spam`, and the option MXroute removed

MXroute's control panel, panel.mxroute.com, used to have an option to deliver
spam to the recipient's spam folder. MXroute took it out and [explained why
on 2026-02-18][blog-spam]:

* **It did not work well.** MXroute refuses much of its spam before accepting
  it. What does get through is given a spam score, and that score is often the
  same as real mail's. A cutoff low enough to fill a spam folder catches real
  mail too.
* **It could hide mail.** Some addresses only forward and have no mailbox of
  their own. Spam sent to one went to a spam folder on the hosting account,
  not to the mailbox it forwards to, so the person it was meant for never saw
  it.

The option is still in DirectAdmin, the older control panel MXroute is phasing
out, for accounts that use it. MXroute says it may come back once the old code
behind it is rewritten, and lists a spam folder you choose yourself as [in
development][cl-41].

**What this means for your account.** `INBOX.spam` is the folder that post
names, and it is not one of the five MXroute makes at every login. So if your
account has one, it is probably left over from that option. MXroute does not
say what happened to the folders people already had, or where a message scored
as spam goes now, so an empty `Junk` or `INBOX.spam` does not show whether
any spam was caught.

mailctl treats an `INBOX.spam` your account has as a junk folder alongside
`Junk`, unless the server or a setting gives it another role. `mailctl filter
apply --all-folders` leaves it out, and `--folder INBOX.spam` still reads it.

## Which script mailctl edits

The active script's name is read from `LISTSCRIPTS` and written back to, and
is never guessed — the webmail's script name is server-side config, and
MXroute is mid-migration on both its panel and Dovecot. `--filterset` overrides
it. With nothing active, a script called `mxfilter` — what the tool created
under its old name — is still recognised as its own and reused rather
than a second one made beside it; the name `mailctl` is used only when there
is neither.

The server runs one script, and editing a different one does not change
which. `--filterset NAME` on a script that is not the active one stores the
change and leaves NAME inactive, and mailctl says so before it uploads;
`--activate` makes NAME the active script as well. When the account has no
active script at all, the script mailctl writes is activated, since
otherwise nothing would run it.

## A filtering stage mailctl cannot see

mailctl sees **Sieve only**. Mail may pass through an earlier filter first,
and nothing mailctl reports covers it.

DirectAdmin's **Email Filters** panel writes an Exim filter that runs after
the mail server accepts a message and before it is delivered to the mailbox,
which is where Sieve runs. A message that filter matches is dropped (or sent
to a spam folder) there, and Sieve never sees it. DirectAdmin's filter rules
block by domain, address, word, or size; they do not file mail into folders.
MXroute has provisioned such a filter with `where=delete`, which discards
high-scoring mail before Sieve.

**What is not known** is whether your account has one. MXroute documents
neither this filter nor Sieve, and is phasing DirectAdmin out — MXroute has
said that new customers already have no interaction with DirectAdmin — so
whether accounts set up since then still carry the filter is unconfirmed.

mailctl cannot read or change that filter, and will not: DirectAdmin's
filters need domain-owner credentials, and mailctl logs in as a mailbox. So:

* `mailctl server test` reports the Sieve and IMAP side, not the whole path
  mail takes.
* `mailctl filter list` works out which rules can never fire from their order
  in the Sieve script. A message dropped before Sieve is outside that
  analysis.
* A filter set in the panel is invisible here. If a rule never seems to fire,
  the mail may never have reached Sieve: check the panel's filters, if your
  account has them.

[blog-spam]: https://blog.mxroute.com/why-we-removed-the-deliver-spam-to-spam-folder-option-in-panel-mxroute-com
[cl-41]: https://docs.mxroute.com/docs/changelog/mxroute-4.1.html
[default-folders]: https://docs.mxroute.com/docs/default-folders.html
[path-prefix]: https://docs.mxroute.com/docs/general/imap-path-prefix.html
[folders]: CONFIGURATION.md#folder-and-provider
[record]: ../mailctl/providers/mxroute/RECORD.md
