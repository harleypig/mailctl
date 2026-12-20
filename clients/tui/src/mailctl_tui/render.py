"""The API's documents, worded for the screen.

Each function takes a document, or one of its records, as the API sent it
and returns the words to show. None works anything out the core decides:
what a filter matches, which filters cannot fire, what a plan changes and
where a backup went all arrive in the document, and are only laid out
here. Every value from the server goes through :mod:`.text` first.

The words follow CONVENTIONS *What the user sees is the same for every
provider*: a filter and a filter set, never the host's own terms.
"""

import textwrap
from datetime import datetime
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from .client import ApiError, ApiGone
from .text import one_line

__all__ = [
    "actions",
    "activation",
    "alert_line",
    "condition",
    "criteria",
    "error_code",
    "event_line",
    "failure",
    "findings",
    "folder_lines",
    "folder_warned",
    "header_block",
    "marks",
    "message_marks",
    "missing_extensions",
    "needs_care",
    "needs_settings",
    "old_name_line",
    "placement",
    "plan_warnings",
    "quoted",
    "read_mark",
    "received",
    "runs_line",
    "saved_lines",
    "sender",
    "short_date",
    "steps",
]

# A message's flags as the listing and the message screen word them.
SEEN = "\\seen"
FLAGGED = "\\flagged"
ANSWERED = "\\answered"


# ----------------------------------------------------------------------------
def quoted(value: object) -> str:
    """A server's value, quoted, on one line. ``repr`` comes first, as the
    CLI's does, so a control character shows as one escape, not as the
    escape of an escape."""
    return one_line(repr(str(value)))


# ############################################################################
# filter.list
# ############################################################################


# ----------------------------------------------------------------------------
def condition(item: dict) -> str:
    """A filter's tests on one line, as the CLI's ``filter list`` words
    them: header, match type, keys, joined by the filter's combinator."""
    tests = item.get("tests", [])
    unmodelled = [one_line(str(name)) for name in item.get("unmodelled", [])]

    if not tests and unmodelled:
        return f"({', '.join(unmodelled)} -- not modelled)"

    joiner = " OR " if item.get("combinator") == "anyof" else " AND "
    parts = [
        f"{one_line(str(test.get('header', '')))} "
        f"{one_line(str(test.get('match_type', '')))} "
        + " | ".join(quoted(key) for key in test.get("keys", []))
        for test in tests
    ]
    line = joiner.join(parts) or "(no condition)"

    if unmodelled:
        line += f"  [+ {', '.join(unmodelled)}: not modelled]"

    return line


# ----------------------------------------------------------------------------
def steps(item: dict) -> str:
    """What a filter does, from its ``steps``, as the CLI's ``filter
    list`` words them. A filter's ``actions`` are the host's own words and
    are never shown; a document without ``steps`` shows nothing here."""
    words = []

    for step in item.get("steps", []):
        kind = step.get("kind")
        argument = step.get("argument")

        if kind == "file":
            where = quoted(argument) if argument else "a folder"
            creating = (
                ", creating it if it is missing" if step.get("creates") else ""
            )
            words.append(f"files the message into {where}{creating}")

        elif kind in ("flag", "unflag"):
            verb = "adds" if kind == "flag" else "removes"
            flag = (
                f"the flag {one_line(str(argument))}" if argument else "a flag"
            )
            words.append(f"{verb} {flag}")

        elif kind == "discard":
            words.append("discards the message")

        elif kind == "keep":
            words.append("keeps the message in the inbox")

        elif kind == "stop":
            words.append("stops")

        else:
            # No neutral word exists for it, so it is named as the filter
            # set names it: the filter's own text, like the diff.
            words.append(f"does {quoted(argument)}")

    return "; ".join(words)


# ----------------------------------------------------------------------------
def marks(item: dict) -> str:
    words = []

    if item.get("disabled"):
        words.append("disabled")

    if item.get("stops"):
        words.append("stop")

    return ", ".join(words)


# ----------------------------------------------------------------------------
def findings(items: list, heading: str) -> str:
    """Filters that cannot fire, decided ones marked ``!`` and suspected
    ones ``?``, as the CLI shows them; empty where there are none."""
    if not items:
        return ""

    lines = [heading]

    for item in items:
        certain = item.get("certainty") == "certain"
        mark, verb = ("!", "never runs") if certain else ("?", "may never run")
        reason = one_line(str(item.get("reason", "")))
        lines.append(
            f"  {mark} {quoted(item.get('narrow', ''))} {verb} -- {reason}"
        )

    return "\n".join(lines)


# ############################################################################
# mail.search and mail.view
# ############################################################################


# ----------------------------------------------------------------------------
def message_marks(item: dict) -> str:
    """A message's state in words: unread, flagged, answered, and whether
    it has attachments, from the flags the document lists."""
    flags = {str(flag).lower() for flag in item.get("flags", [])}
    words = []

    if SEEN not in flags:
        words.append("unread")

    if FLAGGED in flags:
        words.append("flagged")

    if ANSWERED in flags:
        words.append("answered")

    if item.get("has_attachments"):
        words.append("attachments")

    return ", ".join(words)


# ----------------------------------------------------------------------------
def read_mark(item: dict) -> str:
    """A message's state in one letter: ``r`` read, ``u`` unread."""
    flags = {str(flag).lower() for flag in item.get("flags", [])}

    return "r" if SEEN in flags else "u"


# ----------------------------------------------------------------------------
def short_date(value: object, now: datetime) -> str:
    """The document's ISO 8601 time in ten columns at most: the time
    today, the month and day this year, the date before that."""
    if not isinstance(value, str):
        return ""

    try:
        when = datetime.fromisoformat(value)

    except ValueError:
        return one_line(value)[:10]

    if when.date() == now.date():
        return when.strftime("%H:%M")

    if when.year == now.year:
        return when.strftime("%b %d")

    return when.strftime("%Y-%m-%d")


# ----------------------------------------------------------------------------
def sender(value: object) -> str:
    """A From header as a person reads it: the name, or the address where
    it has none."""
    text = one_line(str(value or ""))
    name, address = parseaddr(text)

    return one_line(name or address or text)


# The headers whose value is a list of addresses, cut by address.
ADDRESS_HEADERS = ("to", "cc", "bcc", "reply-to")

# How many lines one header's value may take in the readable view.
HEADER_LINES = 3


# ----------------------------------------------------------------------------
def header_block(message: dict, names: list[str], width: int) -> str:
    """The readable view's headers: those ``names`` gives, in its order,
    each as often as the message has it and not at all where it has
    none; the label as written, padded to the longest, and a value of
    more than three lines cut. Then the message's other marks and its
    attachments, where it has any (#584)."""
    found = [
        (label, one_line(str(item.get("value", ""))))
        for label in names
        for item in message.get("headers", [])
        if str(item.get("name", "")).lower() == label.lower()
    ]
    pad = max((len(one_line(label)) + 1 for label, _ in found), default=0)
    room = max(10, width - pad - 1)
    lines = []

    for label, value in found:
        if label.lower() == "date":
            value = local_date(value)

        shown = value_lines(label, value, room)
        lines.append(f"{one_line(label) + ':':<{pad}} {shown[0]}")
        lines += [f"{'':<{pad}} {line}" for line in shown[1:]]

    marks = [
        word.capitalize() if index == 0 else word
        for index, word in enumerate(
            word
            for word in message_marks(message).split(", ")
            if word
            if word not in ("unread", "attachments")
        )
    ]

    if marks:
        lines.append(", ".join(marks))

    attached = [
        f"{quoted(item.get('name') or '(no name)')} "
        f"({size_words(item.get('size'))})"
        for item in message.get("attachments", [])
    ]

    if attached:
        lines.append("Attached: " + ", ".join(attached))

    if message.get("body_from_html"):
        lines.append("Shown from the message's HTML; u shows the source.")

    return "\n".join(lines)


# ----------------------------------------------------------------------------
def value_lines(label: str, value: str, room: int) -> list[str]:
    """``value`` wrapped to ``room`` columns, at most three lines: an
    address list ending in how many addresses are left out, any other
    value in ``…``."""
    lines = textwrap.wrap(value, room) or [""]

    if len(lines) <= HEADER_LINES:
        return lines

    if label.lower() in ADDRESS_HEADERS:
        addresses = [
            one_line(f"{name} <{address}>" if name else address)
            for name, address in getaddresses([value])
        ]

        for kept in range(len(addresses) - 1, 0, -1):
            rest = f"… and {len(addresses) - kept} more"
            shown = textwrap.wrap(
                ", ".join(addresses[:kept]) + ", " + rest, room
            )

            if len(shown) <= HEADER_LINES:
                return shown

    return [
        *lines[: HEADER_LINES - 1],
        cut_line(lines[HEADER_LINES - 1], room),
    ]


# ----------------------------------------------------------------------------
def cut_line(line: str, room: int) -> str:
    return (line[: room - 1] if len(line) >= room else line) + "…"


# ----------------------------------------------------------------------------
def local_date(value: str) -> str:
    """A Date header in local time, ``Wed 17 Dec 2026 08:02``; one that
    cannot be read, as it came."""
    try:
        when = parsedate_to_datetime(value)

    except (TypeError, ValueError, IndexError):
        return value

    if when.tzinfo is not None:
        when = when.astimezone()

    return when.strftime("%a %d %b %Y %H:%M")


# ----------------------------------------------------------------------------
def size_words(value: object) -> str:
    """A size in bytes, as a person reads it."""
    if not isinstance(value, int):
        return "size not known"

    if value < 1024:
        return f"{value} bytes"

    if value < 1024 * 1024:
        return f"{round(value / 1024)} KB"

    return f"{value / (1024 * 1024):.1f} MB"


# ----------------------------------------------------------------------------
def received(value: object) -> str:
    """The document's ISO 8601 time, shown to the minute; a value in some
    other form is shown as it came."""
    if not isinstance(value, str):
        return ""

    text = one_line(value)

    return text[:16].replace("T", " ") if "T" in text else text


# ############################################################################
# filter.add.plan
# ############################################################################


# ----------------------------------------------------------------------------
def criteria(document: dict) -> str:
    """A filter document's ``criteria``: each header term, joined by
    ``match``, then the body terms."""
    compare = one_line(str(document.get("compare", "contains")))
    joiner = " OR " if document.get("match") == "any" else " AND "
    parts = [
        f"{one_line(str(term.get('header', '')))} {compare} "
        f"{quoted(term.get('value', ''))}"
        for term in document.get("terms", [])
    ]
    parts += [
        f"the text contains {quoted(text)}"
        for text in document.get("body", [])
    ]

    return joiner.join(parts) or "(no condition)"


# ----------------------------------------------------------------------------
def actions(document: dict) -> str:
    """A plan's ``actions``, the actions as they were asked for. ``stop``
    null is the provider's own default, so nothing is said of it."""
    words = []
    folder = document.get("fileinto")

    if folder:
        words.append(f"move it to {quoted(folder)}")

    flags = [str(flag) for flag in document.get("flags", [])]

    for flag in flags:
        if flag.lower() == SEEN:
            words.append("mark it read")

        elif flag.lower() == FLAGGED:
            words.append("flag it")

        else:
            words.append(f"tag it {quoted(flag)}")

    if document.get("keep"):
        words.append("keep it in the inbox too")

    if document.get("discard"):
        words.append("delete it")

    if document.get("stop") is False:
        words.append("let later filters see it too")

    elif document.get("stop") is True:
        words.append("stop there")

    return ", then ".join(words) or "(nothing)"


# ----------------------------------------------------------------------------
def folder_lines(document: dict | None) -> list[str]:
    """What the plan says of the folder mail is moved to."""
    if not document or document.get("status") in (None, "none"):
        return []

    folder = quoted(document.get("folder", ""))
    lines = []

    if document.get("delimiter_assumed"):
        lines.append(
            f"The folder list could not be read, so the folder is taken "
            f"to be {folder}."
        )

    elif document.get("requested") != document.get("folder"):
        lines.append(
            f"{quoted(document.get('requested', ''))} is the folder {folder}."
        )

    status = document.get("status")
    shown = " and shown in webmail" if document.get("subscribe") else ""

    if status == "missing":
        lines.append(f"There is no folder {folder}.")

    elif status == "create":
        lines.append(f"The folder {folder} will be created{shown}.")

    elif status == "created-on-delivery":
        lines.append(
            f"The folder {folder} will be created when the first message "
            "is moved there."
        )

    elif status == "create-and-on-delivery":
        lines.append(f"The folder {folder} will be created now{shown}.")

    elif status == "uncreatable":
        lines.append(f"The folder {folder} cannot be created here.")

    variants = [quoted(name) for name in document.get("case_variants", [])]

    if variants:
        lines.append(
            f"No folder is named exactly {folder}, but {', '.join(variants)} "
            "differs only in case; folder names are case-sensitive."
        )

    return lines


# ----------------------------------------------------------------------------
def placement(document: dict | None) -> str:
    """A plan's placement findings, the dead-on-arrival ones first; empty
    where there are none."""
    document = document or {}
    parts = [
        findings(
            document.get("dead_on_arrival", []),
            "Before this filter is reached:",
        ),
        findings(
            document.get("starves", []), "This filter would come before:"
        ),
    ]

    return "\n\n".join(part for part in parts if part)


# ----------------------------------------------------------------------------
def missing_extensions(names: list) -> str:
    if not names:
        return ""

    listed = ", ".join(one_line(str(name)) for name in names)

    return (
        f"The server does not list what this filter needs: {listed}. It "
        "checks the filter set before storing it, and may refuse it."
    )


# ----------------------------------------------------------------------------
def activation(plan: dict) -> str:
    """Whether saving changes which filter set runs, as the plan says."""
    filterset = quoted(plan.get("filterset", ""))
    active = plan.get("active")

    if not plan.get("activate"):
        return (
            f"Filter set {filterset} is not the active one ({quoted(active)} "
            "is), so it is stored but not run."
        )

    if active is None:
        return (
            f"The account has no active filter set; {filterset} will "
            "become the active filter set."
        )

    if active != plan.get("filterset"):
        return (
            f"Filter set {filterset} will become the active one, in place "
            f"of {quoted(active)}."
        )

    return ""


# ############################################################################
# filter.add.execute
# ############################################################################


# ----------------------------------------------------------------------------
def event_line(document: dict) -> str:
    """One ``event`` notification's document, as the CLI words the step."""
    event = document.get("event", {})
    kind = event.get("kind")
    filterset = quoted(event.get("filterset", ""))

    if kind == "filterset_backed_up":
        path = one_line(str(event.get("path", "")))

        return f"Backed up the current filter set to {path}"

    if kind == "filterset_uploaded" and event.get("activated"):
        return f"Saved and activated filter set {filterset}"

    if kind == "filterset_uploaded":
        return f"Saved filter set {filterset}; it was not activated"

    if kind == "folder_created":
        return _folder_created(event)

    if kind == "subscription_changed":
        folder = quoted(event.get("folder", ""))

        return (
            f"Showing {folder} in webmail"
            if event.get("subscribed")
            else f"Hid {folder} from webmail"
        )

    # A kind added after this client was written: say that a step landed
    # rather than drop it.
    return f"Done: {one_line(str(kind))}"


# ----------------------------------------------------------------------------
def _folder_created(event: dict) -> str:
    folder = quoted(event.get("folder", ""))

    if not event.get("by_subscription"):
        return f"Created folder {folder}"

    if event.get("subscribed"):
        return f"Created folder {folder}; webmail shows it"

    if event.get("subscribe_error"):
        return (
            f"Created folder {folder}, but it could not be shown in "
            f"webmail: {one_line(str(event['subscribe_error']))}. Mail moved "
            "there arrives all the same."
        )

    return f"Created folder {folder}; webmail does not show it"


# ----------------------------------------------------------------------------
def runs_line(plan: dict) -> str:
    """Which filter set the filter goes in, and whether the server runs
    it once saved, as the plan says."""
    filterset = quoted(plan.get("filterset", ""))
    active = plan.get("active")

    if not plan.get("activate"):
        return (
            f"in {filterset}; the server runs {quoted(active)}, so this "
            "filter would not run"
        )

    if active is None or active != plan.get("filterset"):
        return f"in {filterset}, which saving makes the set the server runs"

    return f"in {filterset}, the filter set the server runs"


# ----------------------------------------------------------------------------
def plan_warnings(plan: dict) -> list[str]:
    """What to check before saving, one ``!`` line per finding: the
    filter never running, the folder, the extensions, the re-indent."""
    lines = [
        f"! {line.strip().removeprefix('! ')}"
        for line in placement(plan.get("placement")).splitlines()
        if line.strip().startswith("!")
    ]
    if folder_warned(plan):
        lines += [f"! {line}" for line in folder_lines(plan.get("folder"))]

    if missing := missing_extensions(plan.get("missing_extensions", [])):
        lines.append(f"! {missing}")

    if not plan.get("activate"):
        lines.append(f"! {activation(plan)}")

    diff = plan.get("diff")

    if isinstance(diff, dict) and diff.get("reformats"):
        lines.append(
            "! Saving re-indents the whole filter set; v shows the change."
        )

    return lines


# A folder the filter names that is not there, and will not be made.
CAREFUL_FOLDERS = ("missing", "uncreatable")


# ----------------------------------------------------------------------------
def folder_warned(plan: dict) -> bool:
    """Whether what the plan says of the folder is a warning: it is not
    there and will not be made, or only a folder named otherwise is."""
    folder = plan.get("folder") or {}

    return folder.get("status") in CAREFUL_FOLDERS or bool(
        folder.get("case_variants")
    )


# ----------------------------------------------------------------------------
def needs_care(plan: dict) -> bool:
    """Whether the plan says the filter would never run, or names a
    folder that is not there: then Enter alone does not save it."""
    folder = plan.get("folder") or {}

    return bool(
        (plan.get("placement") or {}).get("dead_on_arrival")
        or folder.get("status") in CAREFUL_FOLDERS
        or not plan.get("activate")
    )


# ----------------------------------------------------------------------------
def saved_lines(
    document: dict, plan: dict, host: str
) -> tuple[str, list[str]]:
    """What ``filter.add.execute`` did, from its result and the plan it
    carried out: a title naming the mail server, and the lines under it.
    Saving never touches mail already delivered, so this says so."""
    result = document.get("result", {})
    name = quoted(result.get("filter") or plan.get("filter", ""))
    filterset = result.get("filterset") or plan.get("filterset", "")
    where = (
        f"the mail server ({one_line(host)})" if host else "the mail server"
    )
    lines = [f"Saved. Filter {name} is on {where}, in {quoted(filterset)}."]

    if plan.get("activate", True):
        title = "Saved on the mail server"
        lines.append(
            "It is in the filter set the server runs, so from now on each "
            "new message that matches is dealt with as it arrives: "
            f"{actions(plan.get('actions', {}))}."
        )

    else:
        title = "Saved on the mail server, not running"
        active = plan.get("active")
        lines.append(
            f"The server runs {quoted(active)}, not {quoted(filterset)}, so "
            f"this filter sorts no new mail until {quoted(filterset)} is made "
            "the running set."
            if active
            else f"The server runs no filter set, so this filter sorts no "
            f"new mail until {quoted(filterset)} is made the running set."
        )

    if backup := result.get("backup"):
        lines += [
            "",
            "A local backup of the filters as they were, kept by mailctl, "
            f"not on the server: {one_line(str(backup))}",
        ]

    lines += ["", "Mail already in the mailbox has not been touched."]

    return title, lines


# ############################################################################
# Notifications and failures
# ############################################################################


# ----------------------------------------------------------------------------
def alert_line(alert: dict) -> str:
    kind = one_line(str(alert.get("kind", "alert")))
    channel = one_line(str(alert.get("channel", "mail")))
    text = one_line(str(alert.get("text", "")))

    return f"{kind.capitalize()} from the {channel} server: {text}"


# ----------------------------------------------------------------------------
def old_name_line(document: object) -> str:
    """What the rename from mxfilter left behind, as ``initialize``'s
    ``old_name`` names it, on one line; empty where nothing was left."""
    if not isinstance(document, dict):
        return ""

    settings = [
        item
        for item in document.get("settings") or []
        if isinstance(item, dict)
    ]
    folder = document.get("config_dir")
    parts = []

    if settings:
        first = settings[0]
        more = f" (and {len(settings) - 1} more)" if len(settings) > 1 else ""
        parts.append(
            f"{one_line(str(first.get('old', '')))} is no longer read; "
            f"rename it to {one_line(str(first.get('new', '')))}{more}"
        )

    if isinstance(folder, dict):
        parts.append(
            "The old settings directory "
            f"{one_line(str(folder.get('old', '')))} is still there; "
            "mailctl config migrate moves it"
        )

    if not parts:
        return ""

    return "Old name: " + ". ".join(parts) + "."


# ----------------------------------------------------------------------------
def error_code(exc: ApiError | ApiGone) -> str:
    """The condition a refusal names, its ``data``'s ``error.code``; empty
    where there is none (ADR 0008 *Errors keep their codes*)."""
    if not isinstance(exc, ApiError):
        return ""

    error = exc.data.get("error")

    return str(error.get("code") or "") if isinstance(error, dict) else ""


# ----------------------------------------------------------------------------
def failure(exc: ApiError | ApiGone, again: str = "Ctrl+R") -> str:
    """An error as the API worded it; its message names no front-end's
    control, so it reads right here (ADR 0008 *Errors keep their codes*).
    A declined password prompt is worded by its code, naming ``again``,
    the key that asks again on the screen showing it (D17)."""
    if isinstance(exc, ApiError):
        if error_code(exc) == "password_declined":
            return f"No password given. {again} asks again."

        error = exc.data.get("error")
        message = (
            (error.get("message") if isinstance(error, dict) else None)
            or exc.data.get("message")
            or exc.message
        )

        return f"mailctl refused: {one_line(str(message))}"

    return one_line(str(exc))


# ----------------------------------------------------------------------------
def needs_settings(exc: ApiError) -> str:
    """What a first run with no settings says on every section: that
    settings are needed, which, and where they are given, from the
    refusal's ``fields`` (section 3.10)."""
    error = exc.data.get("error")
    fields = error.get("fields") if isinstance(error, dict) else None
    fields = fields if isinstance(fields, dict) else {}
    names = [one_line(str(name)) for name in fields.get("settings") or []]
    where = one_line(str(fields.get("config") or ""))
    words = "mailctl needs settings before it can connect."

    if names:
        words += f" Missing: {', '.join(names)}."

    words += " Give them in " + (
        f"{where}, or" if where else "the settings file, or"
    )

    return (
        words + " as the matching MAILCTL_* variables, then start the TUI "
        "again."
    )
