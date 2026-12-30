"""The utilities: every piece of work mailctl does, for any front-end.

A front-end -- the CLI today -- turns what a person asked for into plain
values, calls a utility against the session ``mailctl.engine`` opened,
and decides what to show and whether to go on. A
utility never learns how it was called: it takes no parsed arguments,
never prints or prompts, and reports through return values, exceptions
(``MailctlError``), and two optional callbacks -- ``progress`` for protocol
chatter and ``on_event`` for the steps of a change as they happen.

Every change is split the same way. A ``plan_*`` function is read-only and
returns what would change; the front-end renders it and decides; an
``execute``-style function carries out the plan it was handed. A dry run is
a plan that is never executed.

The utilities are host-independent. They work in the provider-neutral
model -- criteria, an ``ActionSpec``, folders, messages -- and read what a
host can do from its declared capabilities, never asking which provider
they have. Building and checking are done here: a session's dialect
supplies the host-specific parts, offline, and its transport reads and
stores (ADR 0007). One module per subject:

``about``      which mailctl this is, and what it is built on
``rules``      checking, reading, planning, and uploading rules
``scripts``    rule sets as stored: read, chosen, and uploaded
``send``       sending a finished message, once
``senders``    who sends the mail in a folder, and how much is unread
``backup``     backing up the active script, and restoring one
``baseline``   a saved probe per host, and drift from it
``backup_files`` writing a backup's exact bytes to disk
``compose``    building a new message or a reply, as it will be sent
``drafts``     saving, reading back, sending, and discarding drafts
``extend``     adding matches to a filter already saved
``flags``      marking messages read, flagged, or with keywords
``folders``    listing, subscribing, and planning a rule's target folder
``folder_rename`` renaming a folder and repointing the rules filing into it
``identities`` the addresses mail may be sent from, and was sent to
``mail``       the existing-mail pass, and criteria from a message
``move_delete`` moving one message to another folder, or deleting some
``messages``   finding and reading messages
``new_message`` planning a message that answers no other
``optimize``   proposing a better arrangement of the rules, and applying it
``migration``  what the rename from ``mxfilter`` left behind
``reports``    probes, provider wording, and extension state
``server_report`` a redacted report of a server mailctl does not recognise
``server_test`` everything ``server test`` reports, as one record
``uids``       message UIDs kept between runs, checked against UIDVALIDITY
``events``     the steps of a change, as a front-end is told of them
"""

from . import (
    about,
    backup,
    backup_files,
    baseline,
    compose,
    drafts,
    events,
    extend,
    flags,
    folder_rename,
    folders,
    identities,
    mail,
    messages,
    migration,
    move_delete,
    new_message,
    optimize,
    reply,
    reports,
    rules,
    scripts,
    send,
    senders,
    server_report,
    server_test,
    uids,
)

__all__ = [
    "about",
    "backup",
    "backup_files",
    "baseline",
    "compose",
    "drafts",
    "events",
    "extend",
    "flags",
    "folder_rename",
    "folders",
    "identities",
    "mail",
    "messages",
    "migration",
    "move_delete",
    "new_message",
    "optimize",
    "reply",
    "reports",
    "rules",
    "scripts",
    "send",
    "senders",
    "server_report",
    "server_test",
    "uids",
]
