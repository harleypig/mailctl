"""The API's documents, worded for the screen.

Each function takes a document, or one of its records, as the API sent it
and returns the words to show. None works anything out the core decides:
what a filter matches, which filters cannot fire, what a plan changes and
where a backup went all arrive in the document, and are only laid out
here. Every value from the server goes through :mod:`.text` first.

The words follow CONVENTIONS *What the user sees is the same for every
provider*: a filter and a filter set, never the host's own terms.
"""

import re
from datetime import datetime
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from urllib.parse import unquote

from rich.cells import cell_len

from .client import ApiError, ApiGone
from .fit import cut, cut_middle
from .text import in_quotes, one_line

__all__ = [
    "APPLY_STOPPED",
    "LAST_MESSAGE",
    "actions",
    "activation",
    "alert_line",
    "applied_words",
    "apply_button",
    "apply_count",
    "apply_discards",
    "apply_doing",
    "apply_effect",
    "apply_lines",
    "apply_prompt",
    "apply_sources",
    "apply_where",
    "condition",
    "criteria",
    "error_code",
    "event_line",
    "every_header",
    "failure",
    "findings",
    "folder_lines",
    "folder_warned",
    "header_block",
    "is_draft",
    "marks",
    "message_marks",
    "messages_words",
    "missing_extensions",
    "needs_care",
    "needs_settings",
    "no_password",
    "old_name_line",
    "part_way",
    "placement",
    "plan_warnings",
    "quoted",
    "read_mark",
    "received",
    "runs_line",
    "saved_lines",
    "sender",
    "short_date",
    "state_mark",
    "steps",
]

# A message's flags as the listing and the message screen word them.
SEEN = "\\seen"
FLAGGED = "\\flagged"
ANSWERED = "\\answered"
DRAFT = "\\draft"

# The code of an apply over several folders that stopped at one that
# failed, the folders before it done.
APPLY_STOPPED = "apply_stopped"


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
    """A message's state in words: a draft, unread, flagged, answered, and
    whether it has attachments, from the flags the document lists."""
    flags = {str(flag).lower() for flag in item.get("flags", [])}
    words = []

    if DRAFT in flags:
        words.append("draft")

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
    return "u" if is_unread(item) else "r"


# ----------------------------------------------------------------------------
def is_unread(item: dict) -> bool:
    return SEEN not in {str(flag).lower() for flag in item.get("flags", [])}


# ----------------------------------------------------------------------------
def is_draft(item: dict) -> bool:
    """Whether a message is marked as a draft."""
    return DRAFT in {str(flag).lower() for flag in item.get("flags", [])}


# ----------------------------------------------------------------------------
def is_flagged(item: dict) -> bool:
    return FLAGGED in {str(flag).lower() for flag in item.get("flags", [])}


# ----------------------------------------------------------------------------
def state_mark(item: dict) -> str:
    """The list's state column: ``d`` for a draft, else read or unread,
    then ``f`` if flagged."""
    first = "d" if is_draft(item) else read_mark(item)

    return first + ("f" if is_flagged(item) else "")


# ----------------------------------------------------------------------------
def flags_marked(item: dict, mark: str, on: bool) -> list:
    """A message's flags once ``mark``, ``read`` or ``flagged`` as
    ``mail.mark.plan`` names them, or ``answered``, is set or cleared."""
    name = {
        "read": "\\Seen",
        "flagged": "\\Flagged",
        "answered": "\\Answered",
    }[mark]
    kept = [
        flag
        for flag in item.get("flags", [])
        if str(flag).lower() != name.lower()
    ]

    return [*kept, name] if on else kept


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
        # TODO: #601 - list_time_format (advanced): mail of today
        return when.strftime("%H:%M")

    if when.year == now.year:
        # TODO: #601 - list_day_format (advanced): mail of this year
        return when.strftime("%b %d")

    # TODO: #601 - list_date_format (advanced): older mail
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
# TODO: #601 - header_lines (advanced): most lines of one header
HEADER_LINES = 3


# ----------------------------------------------------------------------------
def header_block(message: dict, names: list[str], width: int) -> str:
    """The readable view's headers: those ``names`` gives, in its order,
    each as often as the message has it and not at all where it has
    none; the label as written, padded to the longest, and a value of
    more than three lines cut. Then the mailing list it came through,
    its other marks and its attachments, where it has any (#584)."""
    found = [
        (label, one_line(str(item.get("value", ""))))
        for label in names
        for item in message.get("headers", [])
        if str(item.get("name", "")).lower() == label.lower()
    ]

    if words := list_words(message, names):
        found.append(("List", words))

    pad = max((len(one_line(label)) + 1 for label, _ in found), default=0)
    room = max(10, width - pad - 1)
    lines = []

    for label, value in found:
        if label.lower() == "date":
            value = local_date(value)

        shown = value_lines(label, value, room)
        lines.append(f"{one_line(label) + ':':<{pad}} {shown[0]}")
        lines += [f"{'':<{pad}} {line}" for line in shown[1:]]

    return "\n".join(lines + other_lines(message, width))


# ----------------------------------------------------------------------------
def every_header(message: dict, width: int) -> str:
    """Every header of ``message``, whole, under what names the message.

    That comes first and apart, as mailctl's own words: a message may
    carry a header called UID (#624). No line is wider than ``width``
    columns, and a header's later lines are indented."""
    validity = message.get("uidvalidity")
    names = [
        f"UID: {one_line(str(message.get('uid')))}",
        "UIDVALIDITY: "
        + ("the server gives none" if validity is None else str(validity)),
    ]

    if cell_len(both := "  ".join(names)) <= width:
        named = [both]

    else:
        named = [line for name in names for line in fold(name, width)]

    lines = [
        *fold("Every header; h brings back the short list.", width, ""),
        *fold(f"Folder: {one_line(str(message.get('folder', '')))}", width),
        *named,
        "",
    ]
    headers = message.get("headers", [])

    for item in headers:
        name, value = (
            one_line(str(item.get(part, ""))) for part in ("name", "value")
        )
        lines += fold(f"{name}: {value}" if value else f"{name}:", width)

    if not headers:
        lines.append("This message has no headers.")

    if others := other_lines(message, width):
        lines += ["", *others]

    return "\n".join(lines)


# ----------------------------------------------------------------------------
def fold(words: str, width: int, indent: str = "  ") -> list[str]:
    """``words`` in lines of at most ``width`` columns, each after the
    first behind ``indent``; a word too long for a line is broken."""
    lines = []
    line = ""
    empty = True

    for word in words.split(" "):
        if not empty and cell_len(f"{line} {word}") <= width:
            line += f" {word}"

            continue

        if not empty:
            lines.append(line)
            line = indent

        while word and cell_len(line + word) > width:
            fits = 1

            while cell_len(line + word[: fits + 1]) <= width:
                fits += 1

            lines.append(line + word[:fits])
            line, word = indent, word[fits:]

        line += word
        empty = False

    return [*lines, line]


# ----------------------------------------------------------------------------
def other_lines(message: dict, width: int) -> list[str]:
    """What the headers do not say, a line each: the message's other
    marks, its attachments, and that its text was made from HTML. One wider
    than ``width`` goes on, indented."""
    lines = []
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

    return [part for line in lines for part in fold(line, width)]


# A List-Id's description, if any, and its identifier (RFC 2919); and the
# address in a List-Post, which may also hold web links, or NO (RFC 2369).
LIST_ID = re.compile(r"^(?P<phrase>.*)<(?P<id>[^<>]*)>")
LIST_POST = re.compile(r"<\s*mailto:([^<>?]+)", re.IGNORECASE)


# ----------------------------------------------------------------------------
def list_words(message: dict, names: list[str]) -> str:
    """The mailing list a message came through: its description and
    identifier from List-Id, or else the address List-Post gives. Empty
    where neither names one, and where ``names`` already shows the header
    it would come from."""
    values: dict[str, str] = {}

    for item in message.get("headers", []):
        name = str(item.get("name", "")).lower()
        values.setdefault(name, one_line(str(item.get("value", ""))))

    named = {name.lower() for name in names}

    if value := values.get("list-id"):
        if "list-id" in named:
            return ""

        parts = LIST_ID.match(value)

        if parts is None:
            return value

        phrase = parts["phrase"].strip().strip('"').strip()
        identifier = parts["id"].strip()

        if phrase and identifier:
            return f"{phrase} <{identifier}>"

        return phrase or identifier

    posting = LIST_POST.search(values.get("list-post", ""))

    if posting is None or "list-post" in named:
        return ""

    return one_line(unquote(posting[1]))


# ----------------------------------------------------------------------------
def value_lines(label: str, value: str, room: int) -> list[str]:
    """``value`` wrapped to ``room`` columns, at most three lines: an
    address list ending in how many addresses are left out, any other
    value in ``…``."""
    lines = fold(value, room, "")

    if len(lines) <= HEADER_LINES:
        return lines

    if label.lower() in ADDRESS_HEADERS:
        addresses = [
            one_line(f"{name} <{address}>" if name else address)
            for name, address in getaddresses([value])
        ]

        for kept in range(len(addresses) - 1, 0, -1):
            rest = f"… and {len(addresses) - kept} more"
            shown = fold(", ".join(addresses[:kept]) + ", " + rest, room, "")

            if len(shown) <= HEADER_LINES:
                return shown

    return [
        *lines[: HEADER_LINES - 1],
        cut_line(lines[HEADER_LINES - 1], room),
    ]


# ----------------------------------------------------------------------------
def cut_line(line: str, room: int) -> str:
    while cell_len(line) >= room:
        line = line[:-1]

    return f"{line}…"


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

    # TODO: #601 - message_date_format (advanced): Date header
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
def deletes(document: dict) -> bool:
    """Whether a filter's ``actions`` lose the mail: one that also keeps it
    in the inbox deletes nothing (#529)."""
    return bool(document.get("discard")) and not document.get("keep")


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

    if deletes(document):
        words.append("delete it for good")

    if document.get("stop") is False:
        words.append("let later filters see it too")

    elif document.get("stop") is True:
        words.append("stop there")

    return ", then ".join(words) or "(nothing)"


# What a plan says of a folder that holds only folders, by its status.
HOLDS_ONLY_FOLDERS = {
    "missing": "holds only folders, so mail can't go there.",
    "create": "holds only folders. It will take mail too.",
    "create-and-on-delivery": "holds only folders. It will take mail too.",
    "created-on-delivery": "holds only folders until mail is moved there.",
    "uncreatable": "holds only folders and can't be created here.",
}


# ----------------------------------------------------------------------------
def only_folders_lines(document: dict) -> list[str]:
    """What the plan says of a folder that holds only folders (#711)."""
    status = document.get("status")
    lines = []

    if words := HOLDS_ONLY_FOLDERS.get(str(status)):
        lines.append(f"{quoted(document.get('folder', ''))} {words}")

    if document.get("subscribe") and status in (
        "create",
        "create-and-on-delivery",
    ):
        lines.append("It will show in webmail.")

    variants = [quoted(name) for name in document.get("case_variants", [])]

    if variants:
        others = (
            "is another folder" if len(variants) == 1 else "are other folders"
        )
        lines.append(f"{', '.join(variants)} {others}: capitals count.")

    return lines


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

    if document.get("parent_only"):
        return lines + only_folders_lines(document)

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
    filterset = in_quotes(plan.get("filterset", ""))
    active = plan.get("active")

    if not plan.get("activate"):
        return (
            f"Filter set {filterset} is not the active one "
            f"({in_quotes(active)} is), so it is stored but not run."
        )

    if active is None:
        return (
            f"The account has no active filter set; {filterset} will "
            "become the active filter set."
        )

    if active != plan.get("filterset"):
        return (
            f"Filter set {filterset} will become the active one, in place "
            f"of {in_quotes(active)}."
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
    """What to check before saving, one ``!`` line per finding: the mail
    deleted for good, the filter never running, the folder, the
    extensions, the re-indent."""
    lines = (
        [
            "! Each new message that matches is deleted for good.\n"
            "  It doesn't go to Trash and can't be brought back."
        ]
        if deletes(plan.get("actions") or {})
        else []
    )
    lines += [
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

# The code of a refusal to put mail in a folder that holds only folders.
PARENT_ONLY = "folder_parent_only"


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
# filter.apply
# ############################################################################


# ----------------------------------------------------------------------------
def apply_sources(plan: dict) -> list[dict]:
    """The plan's per-folder mail plans: ``sources`` over several folders,
    else its one ``mail``, none where nothing was searched."""
    if isinstance(plan.get("sources"), list):
        return [item for item in plan["sources"] if isinstance(item, dict)]

    mail = plan.get("mail")

    return [mail] if isinstance(mail, dict) else []


# ----------------------------------------------------------------------------
def apply_count(plan: dict) -> int:
    """How many messages the plan acts on."""
    if isinstance(plan.get("count"), int):
        return plan["count"]

    return sum(int(item.get("count") or 0) for item in apply_sources(plan))


# ----------------------------------------------------------------------------
def apply_discards(plan: dict) -> bool:
    """Whether the plan deletes at least one message for good. Its mail
    says so, not its actions, since one that also keeps deletes nothing;
    anything but a plain False there is read as deleting."""
    return any(
        item.get("count") and item.get("discard") is not False
        for item in apply_sources(plan)
    )


# ----------------------------------------------------------------------------
def _them(plan: dict) -> str:
    return "it" if apply_count(plan) == 1 else "them"


# ----------------------------------------------------------------------------
def apply_effect(plan: dict) -> tuple[str, str]:
    """What applying does to each message, in the actions' own verbs: the
    phrase for the plan (``moves them to 'Orders'``, or ``moves it`` of
    one) and the button's verb (``Move``)."""
    actions = plan.get("actions") or {}
    folder = quoted(actions.get("fileinto") or "")
    seen = any(str(flag).lower() == SEEN for flag in actions.get("flags", []))
    them = _them(plan)
    marks = f"marks {them} read" if seen else f"flags {them}"

    if apply_discards(plan):
        return f"deletes {them}", "Delete"

    if actions.get("fileinto") and actions.get("keep"):
        phrase, verb = f"copies {them} to {folder}", "Copy"

    elif actions.get("fileinto"):
        phrase, verb = f"moves {them} to {folder}", "Move"

    else:
        return marks, "Mark"

    if actions.get("flags"):
        phrase += f" and {marks}"

    return phrase, verb


# ----------------------------------------------------------------------------
def messages_words(count: int) -> str:
    return f"{count} message{'' if count == 1 else 's'}"


# ----------------------------------------------------------------------------
def apply_where(plan: dict) -> str:
    """Where the plan looked: ``in 'INBOX'``, or each folder's count."""
    sources = apply_sources(plan)

    if len(sources) == 1 and "sources" not in plan:
        return f"in {quoted(sources[0].get('source', ''))}"

    counted = [
        f"{int(item.get('count') or 0)} in {quoted(item.get('source', ''))}"
        for item in sources
        if item.get("count")
    ]

    return f"over {len(sources)} folders" + (
        f": {', '.join(counted)}" if counted else ""
    )


# How many of the matching messages the plan lists by name.
# TODO: #601 - plan_sample (advanced): messages an apply names
SAMPLE = 4


# ----------------------------------------------------------------------------
def padded(words: str, width: int) -> str:
    """``words`` in exactly ``width`` columns: cut, or filled with
    spaces."""
    words = cut(words, width)

    return words + " " * (width - cell_len(words))


# ----------------------------------------------------------------------------
def apply_lines(plan: dict, now: datetime) -> list[str]:
    """``filter.apply.plan``'s plan for the user to decide on: the count
    and what applying does first, then the first messages by name."""
    count = apply_count(plan)
    sources = apply_sources(plan)
    where = apply_where(plan)
    phrase, _verb = apply_effect(plan)
    found = (
        f"{messages_words(count)} {'matches' if count == 1 else 'match'} "
        f"{where}"
    )
    lines: list[str] = []

    if not plan.get("changes") and not sources:
        return [
            "This filter leaves mail where it is, so it changes nothing in "
            "mail already delivered."
        ]

    if plan.get("over_limit"):
        lines += [
            f"{found}. mailctl changes at most "
            f"{plan.get('max_messages')} in one run, so as it stands this "
            "run would change none of them."
        ]

    elif not count:
        lines.append(f"No message matches {where}. Nothing to do.")

    elif not plan.get("changes"):
        none = "it would not" if count == 1 else "none would"
        lines.append(f"{found}, and {none} change.")

    else:
        lines.append(f"{found}. Applying {phrase}.")

        if apply_discards(plan):
            lines += [
                "mailctl cannot bring a deleted message back.",
                "",
                f"Type {count} below, then press capital Y to delete this "
                "mail for good, or Esc to keep it. A lower-case y does "
                "nothing.",
            ]

    messages = [
        item
        for source in sources
        for item in source.get("messages", [])
        if isinstance(item, dict)
    ]

    if messages and count:
        shown = messages[:SAMPLE]
        lines.append("")
        lines += [
            f"  {short_date(item.get('received'), now):<10}  "
            # TODO: #601 - plan_from_width (advanced): From in a plan
            f"{padded(sender(item.get('from')), 18)}  "
            f"{one_line(str(item.get('subject') or ''))}"
            for item in shown
        ]

        if count > len(shown):
            lines.append(f"  ... and {count - len(shown)} more.")

    skipped = sum(
        len(source.get("held") or []) + len(source.get("unidentified") or [])
        for source in sources
    )

    if skipped:
        lines += [
            "",
            f"{messages_words(skipped)} could not be read and "
            f"{'is' if skipped == 1 else 'are'} left alone.",
        ]

    left_out = [
        item for item in plan.get("left_out") or [] if isinstance(item, dict)
    ]

    if left_out:
        lines += ["", "Not looked in:"]
        lines += [
            f"  {quoted(item.get('folder', ''))}: "
            f"{one_line(str(item.get('reason', '')))}"
            for item in left_out
        ]

    return lines


# ----------------------------------------------------------------------------
def apply_button(plan: dict) -> str:
    """The button that carries the plan out: its count and its verb."""
    _phrase, verb = apply_effect(plan)

    return f"{verb} {messages_words(apply_count(plan))}  y"


# ----------------------------------------------------------------------------
def apply_prompt(plan: dict, typed: bool = False) -> str:
    """The status line under a plan: what each key does; ``typed``, the
    count a delete asks for is in."""
    if plan.get("over_limit"):
        return (
            f"l raises the limit to {apply_count(plan)} for this run; Esc "
            "looks somewhere else."
        )

    if not plan.get("changes"):
        return "Enter or Esc looks somewhere else."

    if apply_discards(plan):
        if typed:
            return "Capital Y deletes this mail for good; Esc keeps it."

        return (
            f"Type {apply_count(plan)}, then press capital Y; Esc goes back."
        )

    return "y carries it out; Enter or Esc goes back and changes nothing."


# ----------------------------------------------------------------------------
def apply_doing(plan: dict) -> str:
    """The wait's words while the plan is carried out."""
    phrase, _verb = apply_effect(plan)
    doing = phrase.replace(f" {_them(plan)}", "", 1)

    return f"Applying: {messages_words(apply_count(plan))}, {doing}"


# ----------------------------------------------------------------------------
def applied_words(document: dict) -> str:
    """What ``filter.apply.execute`` did, from its result:
    ``14 messages moved from 'INBOX' to 'Orders'``."""
    result = document.get("result", {})
    sources = result.get("sources")
    origin = (
        f"from {len(sources)} folders"
        if isinstance(sources, list)
        else f"from {quoted(result.get('source', ''))}"
    )
    destination = result.get("destination")
    to = f" to {quoted(destination)}" if destination else ""
    parts = []

    for key, verb, place in (
        ("moved", "moved", f"{origin}{to}"),
        ("copied", "copied", f"{origin}{to}"),
        ("deleted", "deleted", origin),
        ("flagged", "marked", origin),
    ):
        number = int(result.get(key) or 0)

        if number:
            parts.append(f"{messages_words(number)} {verb} {place}")

    return "; ".join(parts) or "nothing needed changing"


# ############################################################################
# Notifications and failures
# ############################################################################


# ----------------------------------------------------------------------------
def removed_words(result: dict, room: int) -> str:
    """What ``mail.delete.execute`` or ``mail.move.execute`` did: ``Moved
    to Trash.``, by the folder's own name; ``Deleted 37 messages for
    good.``. A folder's name too long for ``room`` columns loses its
    middle."""
    deleted = int(result.get("deleted") or 0)
    count = deleted or int(result.get("moved") or 0)

    if not count:
        return "Nothing was moved or deleted."

    many = "" if count == 1 else f" {messages_words(count)}"

    if deleted:
        return f"Deleted{many} for good."

    said = f"Moved{many} to "
    folder = one_line(str(result.get("destination") or ""))

    # The full stop takes a column too.
    room = max(1, room - cell_len(said) - 1)

    return f"{said}{cut_middle(folder, room)}."


# ----------------------------------------------------------------------------
def left_words(left: int, search: bool) -> str:
    """How many a delete or a move of those listed left: ``430 more
    match.``, or, for a folder's own list, ``430 are left.``"""
    if search:
        return f"{left} more {'matches' if left == 1 else 'match'}."

    return f"{left} {'is' if left == 1 else 'are'} left."


# What going further down says on the last message of them all (#623).
LAST_MESSAGE = "This is the last message; there are no more."


# ----------------------------------------------------------------------------
def loaded_words(
    more: int, top: int, may_be_more: bool, kept: bool, last: bool
) -> str:
    """What listing more messages brought, short enough for the tip row at
    60 columns (#623): how many ``more`` below the first one listed before,
    how many new above it, at the ``top``, whether there ``may_be_more``
    still, whether the message highlighted is ``kept``, and whether it was
    the ``last``."""
    listed = f"{more} more message{'' if more == 1 else 's'} listed"

    if not kept:
        start = f"{listed}." if more else "There are no more messages."

        return f"{start} The one you were on is gone."

    if more and top:
        ones = "one" if top == 1 else "ones"

        return f"{listed}, and {top} new {ones} at the top."

    if more:
        return f"{listed}{'.' if may_be_more else '; there are no more.'}"

    if top:
        ends = (
            "Down looks for more" if may_be_more else "there are no more below"
        )

        return (
            f"{top} new message{'' if top == 1 else 's'} at the top; {ends}."
        )

    return LAST_MESSAGE if last else "There are no more messages."


# ----------------------------------------------------------------------------
def alert_line(alert: dict) -> str:
    kind = one_line(str(alert.get("kind", "alert")))

    return f"{kind.capitalize()} from the {alert_row(alert)}"


# ----------------------------------------------------------------------------
def alert_row(alert: dict) -> str:
    """The same in a list whose heading says what it lists."""
    channel = one_line(str(alert.get("channel", "mail")))
    text = one_line(str(alert.get("text", "")))

    return f"{channel} server: {text}"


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
    the key that asks again on the screen showing it (D17); a change that
    stopped part way is not called a refusal, since it did some of what was
    asked, and mailctl's words say what was done (#625, #647)."""
    if isinstance(exc, ApiError):
        if error_code(exc) == "password_declined":
            return no_password(again)

        if error_code(exc) == APPLY_STOPPED:
            return (
                "Some mail may have been changed. mailctl "
                f"{error_message(exc)}"
            )

        if part_way(exc):
            return (
                "Some mail may have been changed. mailctl said: "
                f"{error_message(exc)}"
            )

        return f"mailctl refused: {error_message(exc)}"

    return one_line(str(exc))


# ----------------------------------------------------------------------------
def no_password(again: str) -> str:
    return f"No password given. {again} asks again."


# ----------------------------------------------------------------------------
def error_message(exc: ApiError) -> str:
    """A refusal's own words, on one line, as mailctl wrote them."""
    error = exc.data.get("error")
    message = (
        (error.get("message") if isinstance(error, dict) else None)
        or exc.data.get("message")
        or exc.message
    )

    return one_line(str(message))


# ----------------------------------------------------------------------------
def part_way(exc: ApiError | ApiGone) -> bool:
    """Whether a move or a delete of several messages failed once it had
    begun: its ``fields`` then name those ``done``, if only none of them,
    whatever its code. An apply says for itself what it did."""
    return error_code(exc) != APPLY_STOPPED and "done" in error_fields(exc)


# ----------------------------------------------------------------------------
def error_fields(exc: ApiError | ApiGone) -> dict:
    """A refusal's ``fields``; empty where it has none."""
    if not isinstance(exc, ApiError):
        return {}

    error = exc.data.get("error")
    fields = error.get("fields") if isinstance(error, dict) else None

    return fields if isinstance(fields, dict) else {}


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
