# Error codes

Every refusal mailctl makes carries a `code`: a short name for the
condition, so a script or an API client can tell one refusal from another
without reading the message. This page lists every code. From v1.0.0 the
codes are part of the promise in [RELEASING.md][promise]: a code is never
renamed, removed, or reused, and new ones may be added. Treat a code you
do not know as an ordinary failure.

## Where a code appears

* **The command line, under `--json`.** A failure ends with one JSON line,
  the last on stderr: `{"version", "error": {"message", "code",
  "fields"}}`. `fields` holds the values the refusal carries, as the API's
  does, and is left out where it carries none. Exit status 1 is a failure
  or refusal, and 5 a `mail send`, `mail reply`, or `mail draft send` whose
  message was sent or may have been, and which could not finish. Exit status 2
  is a command line rejected before anything ran: the usage and the error come
  first, as text, and the coded line follows them. See [Output for
  scripts][out].
* **The API.** A refusal is answered with JSON-RPC error `1`, and its
  `data` is the same document, `fields` always present: the values a
  client needs, such as a setting's name. See [Errors][api-errors] in
  API.md.

Two failures carry no code: an interrupted run (exit status 130, and
`interrupted` under `--json`), and an unexpected failure, which is named
by its type alone (exit status 1, or 5 where a message was sent or may have
been, or `-32603` on the API). A cancelled API
request is `-32800`, with no code.

## The command line's own

Exit status 2 where the command line is rejected before anything runs,
and 1 where one of the command's own checks refuses it after parsing.

| Code | Means |
|------|-------|
| `invalid_arguments` | the arguments alone are wrong: an unknown command or option, two that cannot be combined, one that needs another, or a value that cannot be read. Also `mailctl-api`'s own arguments |
| `gone_command` | a command named by its name from before the commands were grouped |
| `gone_option` | an option named by its old name, such as `--fileinto` |
| `confirmation_needed` | a write needs confirming and there is no terminal to ask; give `--yes` or `--dry-run` |
| `filter_file_unreadable` | the `--filter` file cannot be read |
| `filter_file_not_utf8` | the `--filter` file is not UTF-8 |
| `text_file_unreadable` | the `--text` file, or standard input, cannot be read |
| `text_file_not_utf8` | the `--text` file, or standard input, is not UTF-8 |
| `output_closed` | `mail send`, `mail reply`, or `mail draft send` was run with standard output closed, so the message could not be shown; nothing was sent |
| `nothing_to_derive` | the `--like` message has none of the headers asked for |

A bad `--imap-port`, `--sieve-port`, `--sieve-tls`, or `--smtp-port` is
`setting_invalid`, and `--no-subscribe` without `--create-folder` is
`subscribe_needs_create`, both at exit status 2.

## The API's own

| Code | Means |
|------|-------|
| `not_initialized` | a method was called before `initialize` succeeded |
| `already_initialized` | `initialize` was called a second time |
| `plan_unknown` | no plan with that id is waiting: it was used, discarded, or dropped as one of more than 32 waiting; `fields.plan_id` names it |
| `password_declined` | the client declined `credentials.prompt`, its answer held no password, or its input ended |
| `prompt_input_full` | the client sent 64 messages not yet served while `credentials.prompt` waited, so its answer could not be read; `fields.limit` names the limit |

## Settings and credentials

| Code | Means |
|------|-------|
| `missing_settings` | a required setting, such as the host or the user, is not set |
| `setting_invalid` | a setting's value is not one it takes, or a provider specific is malformed; `fields.setting` names it. On the API, where an argument to `mailctl-api` held a value that could not be read, `fields.option` also names the option |
| `setting_not_read` | a setting the provider has no use for was given; `fields.setting` names it |
| `unknown_provider` | the `provider` setting names no provider |
| `config_invalid` | `config.toml` is not valid TOML |
| `config_unreadable` | `config.toml` cannot be read |
| `env_file_invalid` | the env file has a line that is not `KEY=VALUE`; the line is named by number only |
| `env_file_not_utf8` | the env file is not UTF-8 |
| `env_file_unreadable` | the env file cannot be read |
| `env_file_mode` | the env file sets `MAILCTL_PASSWORD` and others can read it |
| `password_file_mode` | the password file is readable by group or other |
| `password_file_unreadable` | the password file cannot be read; `mailctl config test` shows which setting gave it |
| `password_file_not_utf8` | the password file is not UTF-8 |
| `password_file_empty` | the password file is empty |
| `password_command_empty` | the password command is empty |
| `password_command_failed` | the password command could not run, or exited non-zero; `mailctl config test` shows which setting gave it |
| `password_command_invalid` | the password command cannot be split into words: a quote is never closed, or it ends in a backslash; or it holds a NUL character |
| `password_command_no_output` | the password command printed nothing |
| `password_command_not_utf8` | the first line the password command printed is not UTF-8 |
| `no_password` | no source gives a password and nothing can ask for one (with no terminal, mailctl never prompts), the password is empty, or the password prompt's input ended (Ctrl-D at the prompt), when `fields.prompt_ended` is `true` |
| `credentials_not_ascii` | the user or password holds a character IMAP's login cannot send; nothing was sent |
| `credentials_not_utf8` | the user or password holds a character that cannot be sent as UTF-8, or the password typed was not UTF-8; the login was not sent, and `fields.which` says which, `username` or `password` |
| `backup_outside_root` | a backup would go outside `MAILCTL_BACKUP_ROOT` |

## Criteria and the filter document

| Code | Means |
|------|-------|
| `no_criteria` | no criteria were given; or `filter extend --like` was given a message with none of the headers asked for; `fields` then names the `filter`, the `folder`, and the `uid` |
| `header_name_empty` | a criterion has no header name |
| `criterion_empty` | a criterion has an empty value |
| `match_invalid` | the match mode is not one there is |
| `compare_invalid` | the comparison is not one there is |
| `body_compare` | a body criterion was combined with a comparison other than a substring test; where the comparison is a saved filter's own, `fields.filter` names that filter |
| `date_invalid` | a date is not a real `YYYY-MM-DD` |
| `age_invalid` | an age is not a whole number of days or weeks, at least one day |
| `date_range_empty` | the since date is not before the before date |
| `state_in_rule` | a saved filter was asked to test a date, or read or flagged state |
| `criteria_and_raw` | both criteria and a raw query were given |
| `raw_non_ascii` | a raw query holds a character outside ASCII |
| `search_value_invalid` | a search value is not valid text |
| `filter_invalid` | a filter document is not valid JSON, or not the right shape |
| `filter_version_unsupported` | a filter document's version is one this mailctl does not read |
| `limit_below_one` | the message limit is below 1 |
| `unknown_sort_key` | the sort key is not one there is |

## Messages and UIDs

| Code | Means |
|------|-------|
| `uid_below_one` | a UID is below 1 |
| `no_such_message` | the folder holds no message with that UID; `fields` name the folder and the UIDs |
| `no_uids` | `mail mark`, `mail move`, or `mail delete` was given no UID |
| `move_same_folder` | `mail move` was asked to move one or more messages into the folder they are already in, or `mail delete --trash` was given messages already in the trash folder |
| `no_trash_folder` | `mail delete` has no trash folder to move messages to: the server marks none, and `trash_folder` is unset, or names a folder that is missing or cannot hold mail; or the one the server marks cannot hold mail. Nothing was deleted |
| `uidvalidity_out_of_range` | a UIDVALIDITY is not a number the server could give |
| `uidvalidity_changed` | the folder has been renumbered since the UIDs were read |
| `no_uidvalidity` | the server reports no UIDVALIDITY, so a pinned UID cannot be checked |
| `no_marks` | `mail mark` has no flag to set or clear |
| `flag_set_and_cleared` | the same flag was asked to be set and cleared |
| `keyword_invalid` | a keyword is not one word of printable ASCII |
| `keyword_system_flag` | a system flag was given as a keyword |
| `no_mail_action` | the actions leave delivered mail as it is, so there is nothing to apply |
| `max_messages` | more messages match, or were named, than the `--max-messages` ceiling; nothing was changed |
| `apply_stopped` | a pass over several folders stopped at one that failed; `fields` name the folders `done`, the one `failed`, the ones `left`, and the failure's own code as `cause` |
| `senders_ceiling` | `mail senders` found more messages than its ceiling; no header was read |
| `at_least_one` | `mail senders`' `--top`, `--min`, or `--max-messages` is below 1 |
| `unknown_grouping` | `mail senders` cannot group by that |

## Folders

| Code | Means |
|------|-------|
| `no_such_folder` | no folder by that name on the server |
| `folder_missing` | the target folder does not exist and was not asked to be created |
| `folder_parent_only` | the folder to move mail to, or to subscribe to, exists only as the parent of other folders, so no mail can go there; nothing was changed. `fields.folder` names it. `fields.operation` and `fields.arguments` give the command that makes it able to hold mail: `folder create` |
| `folder_exists` | the new name of a rename already exists |
| `folder_case_variant` | the name differs only in case from a folder that exists |
| `folder_name_empty` | a folder name is empty |
| `folder_not_planned` | a folder was asked to be created that the plan does not create |
| `needs_mail` | the folder can be created only over the mail connection, which the command was not given |
| `subscribe_needs_create` | leaving a folder unsubscribed applies only to a folder the change creates |
| `rename_inbox` | INBOX cannot be renamed |
| `rename_same_name` | the folder already has that name |
| `rename_into_itself` | a folder cannot be moved inside itself |
| `rename_subfolder_clash` | a subfolder would be moved onto a folder that exists |
| `rename_not_started` | the rename failed before anything changed |
| `rename_unconfirmed` | the connection failed before the server answered the rename, so the folder may have been renamed; the filter set was not changed. `folder list` shows which name is there: `fields.folder` is the old one and `fields.new` the new one |
| `rename_not_activated` | the folder was renamed and the filter set stored, but it could not be activated |
| `rename_interrupted` | the folder was renamed, but a later step failed: any filters for it still use the old name, or its subscriptions were not all carried over |

## Filters and filter sets

| Code | Means |
|------|-------|
| `no_action` | no action was given |
| `no_such_filter` | no filter by that name in the filter set |
| `unknown_anchor` | the filter named for `--before` or `--after` is not in the filter set |
| `self_anchor` | a filter was placed relative to itself |
| `rule_exists` | a filter by that name already exists |
| `rule_name_taken` | a rename's new name is already a filter's |
| `filter_name_empty` | a filter's new name is empty |
| `filter_name_invalid` | a name that cannot be written as a filter name and read back the same |
| `filter_not_modelled` | `filter apply --name` cannot act as the saved filter does: it is switched off, or uses a test or action mailctl's criteria and actions cannot say; `fields.why` says which; and `filter list --json` gives such a filter, or one with no name of its own or that mailctl would write another way, no `document`, carrying this code in `document_error` rather than refusing. `filter extend` refuses with this code any filter that `filter list --json` gives no `document` |
| `filter_unnamed` | the filter has no name written in the filter set to change |
| `filter_cannot_disable` | the filter's shape does not let it be switched off |
| `filter_cannot_enable` | the filter's shape does not let it be switched back on |
| `replace_disabled` | a disabled filter cannot be replaced with a test of more than one line |
| `filters_not_mergeable` | filters asked to be merged do not test and act alike |
| `rearrangement_repeats` | a rearrangement names a filter more than once |
| `kept_test_unreadable` | a disabled filter's kept test is not one mailctl can read |
| `folder_rewrite_failed` | a folder in a filter could not be rewritten in place |
| `parser_mismatch` | mailctl and its Sieve library disagree on the filter set's layout |
| `optimize_defect` | the proposed arrangement does not read back as proposed, so nothing is offered |
| `unknown_kind` | `filter optimize` was asked to skip a kind of change there is not |
| `filterset_unparseable` | the filter set cannot be parsed, so nothing is merged into it |
| `filterset_unnamed` | no filter set is active, and none was named |
| `filterset_empty` | the filter set is empty |
| `no_active_script` | no filter set is active on the server |
| `no_such_filterset` | no filter set by that name on the server, so it cannot be activated; `fields.filterset` names it |
| `restore_needs_script` | no filter set is active to restore over, and none was named |
| `filterset_changed` | the filter set changed, or another was made active, since the plan |
| `nothing_to_change` | the plan changes nothing, so there is nothing to carry out |
| `extension_disabled` | the filter needs an extension `disabled_extensions` turns off |
| `extension_missing` | the filter needs an extension the server does not advertise |
| `forbidden_action` | the host forbids the action, as MXroute does `redirect` |
| `unimplemented_action` | mailctl does not write the action (`notify`, `vacation`) |
| `unsupported` | the provider declares it cannot do or express this |
| `server_capability_missing` | the server does not advertise what the request needs; `fields.capability` names it |

## Sending a message

`mail send`, `mail reply`, and `mail draft send` can meet these, and so can
the API's `.plan` and `.execute` methods for each. Once sending has begun, an
error from one of those `.execute` methods also says whether the message was
sent, in `data.sent` (see [docs/API.md][api-reply]). `mail draft save` refuses
the same addresses and headers.

| Code | Means |
|------|-------|
| `text_empty` | the new message or the draft has no text, or the reply has no text of its own: it is blank or, with `--no-quote` (`quote` false in the API), only the quoted original; nothing was sent |
| `address_invalid` | the address to send from is not a plain e-mail address, such as `sales@example.com`; nothing was sent |
| `added_header_invalid` | a header given for a new message or a reply cannot be added: it is not `NAME=VALUE`, it has a name no header can have or one only mailctl or a mail server may write, its value is empty, is only `=`, or holds a line break or another control character, or it is a second Reply-To or one with an address that cannot be read. Nothing was sent. `fields.place` says which, counted from 1, and `fields.name` is its name where mailctl knows the whole of it. The error does not repeat anything else, since it may be a misplaced password. On the command line the exit status is 2; the API answers the `.plan` request with this error, as with any other |
| `recipient_unreadable` | a To, Cc, or Bcc address given for a new message or a reply cannot be read as an e-mail address, is empty, or is two addresses with no comma between them; nothing was sent to anyone. `fields.to`, `fields.cc`, and `fields.bcc` list which, by their places counted from 1. The error does not repeat the address, since it may be a misplaced password |
| `no_sender` | nothing says which address to send from: the `user` setting is not a whole e-mail address or, for `mail reply --as-recipient`, no header says which address the message was sent to; nothing was sent. Name one with `--from`, or `from` in the API |
| `no_recipients` | the message goes to nobody, or a reply given no `--to` (`to` in the API) would go only to those in Bcc; `fields.unreadable` holds any recipient left out because its address could not be read; nothing was sent |
| `message_unsafe` | an address, or the text, could be read by a mail server as more than it is, or holds a character that cannot be sent: a line break, a misplaced space or bracket, or a character that is not ASCII in an address; or, in the text, a line break that is not CRLF, a NUL, or a character that is not ASCII. Nothing was sent; `fields.parts` names which of `sender`, `recipients`, and `content` are at fault |
| `sender_refused` | the login may not send as the message's From address; the error's own text says what would allow it. `fields.sender` and `fields.login` name the two |
| `recipients_refused` | the server refused one or more recipients, so the message went to nobody; `fields.recipients` names those refused. Where its answers do not show that they are about the recipients, the code is `send_refused` |
| `send_refused` | the server refused the message for any other reason; it went to nobody |
| `send_unconfirmed` | the message was handed over, and then the connection was lost before the server answered, or its answer had an unexpected status; so the message may have been sent. Check with the recipient before sending it again. Exit status 5 |

The three `_refused` codes carry the server's answer in `fields.status` and
`fields.reply`. A `status` from 400 to 499 is a refusal the server calls
temporary. mailctl never sends a message a second time by itself, whatever
the code.

A server's answer that repeats part of the login is not shown:
`fields.reply` then says that it was withheld.

`connection_failed`, `tls_failed`, `auth_failed`, and `login_method_missing`
all come before the message is handed over, so it was not sent. So do
`password_declined`, `no_password`, and `prompt_input_full`, which mean that
the API asked its client for a password and did not get one.

## Drafts

| Code | Means |
|------|-------|
| `no_drafts_folder` | no folder that can hold mail is known to be for drafts; nothing was saved, and none was made. `fields.setting` names the setting that says which it is |
| `draft_empty` | the draft to save has no text, no subject, and nobody to go to; nothing was saved |
| `draft_characters` | the draft to save would hold U+FFFD, the mark left where a character could not be read, and one that does is never sent; nothing was saved. `fields.part` names what holds it: `subject`, `text`, `names`, or `added headers` |
| `draft_unconfirmed` | the server took the draft, but it could not be found in the folder afterwards, so it may not be there. An earlier copy was left as it was |
| `draft_incomplete` | the draft holds attached files, a second text beside the one mailctl reads, or an address or characters that cannot be read, so sending it would leave something out; nothing was sent |
| `draft_too_deep` | the draft's parts are inside one another too many times to be read, so it cannot be shown, saved over, or sent; `mail draft discard` can still delete it |
| `draft_already_sent` | the sent folder holds a message with this draft's Message-ID, so it seems to have been sent already; it was not sent again. `fields` names that message, in `sent_folder` and `sent_uid`: compare the two before you discard the draft |
| `draft_not_removed` | **the message was sent**, or the draft was saved, and the stored draft (after a save, the earlier copy) could not be removed, so it is still there. Never a failure of the command: a warning on stderr, or in the API the `error` in `draft` or `replaced` |
| `draft_removal_unconfirmed` | **the message was sent**, or the draft was saved, and it is not known whether the stored draft (after a save, the earlier copy) was removed, so it may still be there. Reported as `draft_not_removed` is |
| `remove_unsupported` | the mail server cannot remove one message without also removing any other marked as deleted; nothing was removed |
| `remove_failed` | the server refused to remove the message; it is still there, and may now be marked as deleted |
| `remove_unconfirmed` | the connection was lost, or the folder could not be read, before it was known whether the message was removed |
| `remove_not_kept` | the server accepted the removal, and the message is still there |

## Backups, baselines, and the migration

| Code | Means |
|------|-------|
| `backup_exists` | the backup file named already exists, and a backup never replaces a file |
| `backup_dir_unreadable` | the backup directory cannot be listed; `fields.path` names it |
| `backup_unreadable` | the backup to restore cannot be read, or is not UTF-8 |
| `empty_backup` | the backup to restore is empty |
| `credential_file` | the file to restore, or the `--text` file of `mail send` or `mail reply`, is one this run reads the password from; it was not read |
| `file_unwritable` | a backup or baseline could not be written |
| `no_baseline` | no baseline has been saved for this host |
| `no_host` | no host is configured, so there is no baseline to name |
| `baseline_host_invalid` | the host cannot name a baseline file |
| `baseline_other_provider` | the baseline was taken through another provider |
| `baseline_read_failed` | the baseline file could not be read |
| `baseline_unreadable` | the baseline file is not one mailctl can read; save a new one |
| `baseline_changed` | the baseline file changed after the plan; nothing was written |
| `probe_invalid` | a document given as a probe is not one |
| `migration_conflict` | moving the old config directory would overwrite something |
| `migration_changed` | a directory changed after the migration was planned; nothing was moved |
| `migration_appeared` | a destination appeared during the move; it was left alone |
| `migration_failed` | the filesystem refused the move |
| `migration_reference_unrewritable` | a `config.toml` path reaches the old directory only through a variable |

## Talking to the servers

| Code | Means |
|------|-------|
| `connection_failed` | the server cannot be reached, the connection was lost before the server answered the login, or the protocol failed while connecting; `fields.login_sent` says whether the login had been sent |
| `tls_failed` | the TLS handshake failed, or TLS failed later on the connection; or, with no login sent, the ManageSieve server refused STARTTLS or unexpected text arrived before TLS started. `fields.login_sent` says whether the login had been sent. Do not retry it automatically |
| `starttls_not_offered` | the ManageSieve server does not offer STARTTLS, which the TLS mode asked for; nothing was sent |
| `auth_failed` | the server refused the login, or the filter server offers no login method mailctl has |
| `login_method_missing` | the sending server offers no login method mailctl has; no login was sent, so this does not mean the password is wrong |
| `noop_failed` | the mail connection's liveness check failed |
| `server_identity_failed` | the connection was lost reading the mail server's identity |
| `folder_list_failed` | listing folders failed |
| `folder_counts_failed` | counting the folders' messages failed |
| `folder_counts_unreadable` | the counts the server sent could not be read |
| `folder_create_failed` | a folder could not be created |
| `folder_rename_failed` | a folder could not be renamed |
| `folder_unopenable` | a folder could not be opened; `fields.parent_only` is `true` where that is because it exists only as the parent of other folders |
| `folder_select_failed` | the connection was lost opening a folder |
| `subscription_failed` | subscribing or unsubscribing failed |
| `subscribe_unconfirmed` | the server accepted a subscribe but does not list the folder as subscribed |
| `message_count_failed` | a folder's message count could not be read |
| `search_failed` | a search or sort failed |
| `raw_query_failed` | a raw query failed |
| `fetch_failed` | reading messages failed |
| `flags_failed` | setting or clearing flags failed |
| `move_failed` | moving messages failed |
| `copy_failed` | copying messages failed |
| `append_failed` | the message was sent, but the server refused to put a copy of it in the sent folder. Do not send the message again. From `mail draft save`: the server refused the draft, so it was not saved, and nothing was sent |
| `append_unconfirmed` | the message was sent, but the connection was lost before the server said whether it put a copy in the sent folder, so the copy may be there. Do not send the message again. From `mail draft save`: the draft may have been saved, and nothing was sent |
| `copy_not_kept` | the message was sent, but no copy of it was kept in the sent folder, for a reason other than the server refusing the copy; `fields.met` is the code of what went wrong. Do not send the message again |
| `copy_unexpected` | the message was sent, but mailctl met an error it did not expect while putting a copy in the sent folder, so the copy may be there. Do not send the message again |
| `answered_failed` | the message was sent, but the message it answers could not be marked as answered; `fields.met` is the code of what went wrong. Do not send the message again |
| `answered_not_kept` | the message was sent, but the message it answers was not marked as answered: the server accepted the mark and did not keep it. Do not send the message again |
| `answered_unconfirmed` | the message was sent, but mailctl could not tell whether the message it answers was marked as answered, because the connection was lost or the check failed, so the mark may be there. Do not send the message again |
| `answered_unexpected` | the message was sent, but mailctl met an error it did not expect while marking the message it answers, so the mark may be there. Do not send the message again |
| `delete_failed` | deleting messages failed |
| `partial_execution` | a pass over existing mail, or a mark, move, or delete of several messages, stopped part-way |
| `filterset_list_failed` | listing the filter sets failed |
| `filterset_read_failed` | reading a filter set failed |
| `filterset_not_utf8` | the filter set is not UTF-8 |
| `filterset_rejected` | the server's check refused the filter set; nothing was uploaded |
| `filterset_check_failed` | the connection was lost while the server checked the filter set; nothing was uploaded |
| `filterset_upload_failed` | storing a filter set failed |
| `filterset_activate_failed` | activating a filter set, or leaving none active, failed |
| `internal_error` | a guard on mailctl's own use of itself; only a bug reaches it |

**A failure after a message has gone always has a code that begins with
`append_` or `answered_`, or is `copy_not_kept` or `copy_unexpected`.** `mail
send` and `mail reply` print the error's text as a warning and still exit 0,
since the message was sent. Keeping the copy, or marking the message that a
reply answers, can meet an error listed elsewhere on this page, such as
`connection_failed` or `uidvalidity_changed`. That code is then in
`fields.met`, and the error's text starts with "the message was sent, but".
Whatever `fields.met` says, do not send the message again.

**A `mail move`, `mail delete`, or `filter apply` of several messages that
fails once started says which it reached.** The error's `fields` then hold
three lists of UIDs: `done`, the ones finished; `failed`, the ones being
sent when it failed, which may or may not have been changed; and `left`, the
ones never sent. The code is `partial_execution` where any were done, and
otherwise the failure's own: `move_failed`, `delete_failed`, or
`flags_failed`. A `mail mark`, or a `filter apply` that copies, with
`--keep`, names them only where the folder could not be opened again for a
later batch, as when it was renumbered: `partial_execution`, with `failed`
empty.

**A mail server that stops answering ends in one of these codes, not in a
wait with no end.** mailctl gives up when the server sends nothing for 15
seconds while connecting, for 60 seconds during a read, or for 300 seconds
during a change. That is silence, not the time a command takes: a long
answer that keeps arriving is never cut off.

* **A read** is sent once more on a fresh connection. If the server goes
  silent again, the read fails with its own code, such as `search_failed`,
  and the message says it is safe to try again.
* **A change** is never sent again. It fails with its own code, such as
  `move_failed`, and the message says the change may have reached the
  server: check whether it was made before running it again.
* **After a folder change**, `folder_list_failed` can mean that the server
  accepted the change and only reading the folder list back failed; the
  message then says so, and `fields.accepted` is `true`.

**The filter server (ManageSieve) has time limits of its own.** Each of its
addresses has 15 seconds to accept the connection. The server then has 30
seconds to answer the login, because it may hold its answer back for many
seconds after a wrong password. Past either limit the run fails as
`connection_failed`.

**Unexpected text before TLS starts** means that somebody between mailctl
and the filter server or the mail server may be altering the connection. Try
again from a network you trust. This `tls_failed` carries no advice in
`fields`, because no setting puts it right; its `fields.login_sent` is
`false`.

**For the mail server, mailctl checks for this on port 143 only,** the one
port where the connection starts without TLS. mailctl makes the check
itself, so port 143 is protected from this fault on every Python version it
supports, including those with the fault [CVE-2026-115559][imaplib-cve].
mailctl 1.1.0 and older do not check: with those, use port 993, the default.

**A mail server that refuses STARTTLS** (answers `NO`) is reported as
`connection_failed`, not `tls_failed`. No login is sent, so
`fields.login_sent` is `false`.

**A filter server that offers only DIGEST-MD5 cannot be used.** mailctl does
not have that login method, so it reports `auth_failed` without sending a
login. MXroute is not affected: it offers PLAIN, which mailctl uses.

`connection_failed` and the ManageSieve half's `starttls_not_offered` and
every other `tls_failed` carry the provider's advice in `fields.advice`:
`check_settings`, with the settings to check in `fields.settings`, or
`try_setting`, with the other value of `fields.setting` to try in
`fields.value`. The command line also turns the advice into the flags to
check, in its message.

**Before you retry a `connection_failed` automatically, read
`fields.login_sent`.** Every `connection_failed` has it, whether from the
mail server, the filter server, or the sending server.

* `false`: this connection failed before its login was sent. Any earlier
  login to the same server in the same request had been accepted. You can try
  again automatically.
* `true`: the login had been sent, or may have been. The server may have
  refused the password without saying so, and trying again would send the same
  password again. Ask the user first. `mailctl-api` keeps a password typed at
  its prompt in this case, so its next request sends that password again
  without prompting.

Where the field is missing, as from an older mailctl, treat it as `true`.

**Every `tls_failed` has `fields.login_sent` too**, with the same two
meanings, so you can tell whether the password may already have reached the
server. Neither value makes the failure one to retry automatically: find out
why TLS failed first.

[promise]: ../RELEASING.md#what-v1-promises
[out]: SCRIPTING.md
[api-errors]: API.md#errors
[api-reply]: API.md#sending-a-reply
[imaplib-cve]: https://www.cve.org/CVERecord?id=CVE-2026-115559
