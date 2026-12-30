"""A stand-in for ``mailctl-api``, scripted by a scene file.

Not a test module: the TUI's tests start it as the API process, so the TUI
is driven across a real process boundary over the real framing (one JSON
message per line on stdin and stdout) while each test decides what the
API says. ``STUB_SCENE`` names a JSON file holding:

- ``capabilities``, ``provider`` and ``old_name``: what ``initialize``
  returns, ``old_name`` empty where the scene gives none;
- ``filters``: the ``filter.list`` document;
- ``alerts``: ``server.alert`` documents sent before ``filter.list``
  answers, or before the method ``alerts_on`` names, as the real API
  sends one that arrives during a request;
- ``password_sha256``: where present, ``filter.list``, or each method
  ``password_on`` lists, from its ``password_from``th request where that is
  given, first asks for the password with ``credentials.prompt`` and
  refuses unless the answer's SHA-256 is this one; once one matches, none
  asks again until a method is refused as ``auth_failed`` (``failures``);
- ``listing``: the ``mail.search`` document, and ``like``: what
  ``mail.search`` returns for ``like`` with ``build_filter``; null or
  absent refuses those parameters, as an API without them does, and
  ``like_refusal`` refuses with that -32602 message instead;
  ``like_values``: for a request whose ``filter`` has a ``compare``, that
  comparison's value for each header in lower case, of which it is sent
  those ``derive`` names. A request's
  ``limit`` cuts the listing and says ``more``, as does ``page``, where
  the scene gives one, for a request with none; without either the
  listing's own ``more`` is sent, but to a ``limit`` of null, which lists
  every match, so nothing is left. ``previews`` false empties each
  ``preview``. ``arrives``: a ``message``, or ``messages``, there from the
  ``from``th search on; ``renumbered``: the UIDVALIDITY every search after
  the first gives;
- ``message``: the ``mail.view`` document, and ``source``: what it
  returns with ``raw``; ``messages``, where given, the ``mail.view``
  document for each UID it names, as text, ``message`` serving the rest;
- ``folders``: the ``folder.list`` document; absent, the method is
  refused as one the stub does not have. A folder is sent with its
  ``role``, null where the scene gives none, and ``parent_only``, false
  where it gives none and left out where it gives null; its ``messages``,
  ``unseen`` and ``size`` are sent only to a request asking ``counts``,
  as the API sends them. ``folder_lists``: given as well, the document
  for the first request, the second, and so on, the last for every one
  after;
- ``config_test``: the ``config.test`` document; given a list, each request
  gets the next document, and the last one repeats; ``no_partial`` true
  refuses the parameter ``partial`` as an API without it does;
- ``server_test``: the ``server.test`` document;
- ``about``: the ``version`` document, answered whatever ``initialize``
  was; null refuses it as an API without the method does. Its libraries
  are made up, so no word of theirs is a provider's;
- ``plan``: the ``filter.add.plan`` document, kept under the id ``p-1``;
- ``events`` and ``result``: the ``event`` documents
  ``filter.add.execute`` sends, in order, and its result;
- ``apply_plans``: the ``filter.apply.plan`` documents, the first for the
  first request, and so on, the last for every request after; each kept
  under the id ``a-1``, ``a-2``, and on; ``apply_result``: what
  ``filter.apply.execute`` returns, and ``apply_takes``: the UIDs gone
  from every later ``mail.search`` once it has;
- ``delete_mode``: ``discard`` for a user whose setting deletes for good;
  ``gone``: UIDs listed but no longer there. ``mail.delete.plan`` and
  ``mail.move.plan`` are worked out from these, ``folders`` and
  ``listing`` as the API works them out, refusals included, and kept
  under ``d-1``, ``d-2``, and on; what an ``execute`` takes away is gone
  from every later ``mail.search``;
- ``mail.mark.plan`` is worked out from ``listing`` too, and kept under
  ``m-1``, ``m-2``, and on; a mark carried out shows in every later
  ``mail.search`` and ``mail.view``. ``read_elsewhere`` and
  ``flagged_elsewhere``: UIDs listed as unread, or not flagged, that
  another client has read or flagged since the first search;
- ``folder.create``, ``folder.rename``, ``folder.subscribe`` and
  ``folder.unsubscribe``, each a ``.plan`` and an ``.execute``, are worked
  out from ``folders`` as they stand, refusals included, and kept under
  ``n-1``, ``n-2``, and on; one carried out shows in every later
  ``folder.list``, and a rename in the listing's folder and the filters
  too. ``folder_plan``: what each of their plans holds beside that, as an
  ``alias``, ``filters`` or ``missing_parents``; ``folder_result``: what
  each of their results does, as a rename's ``ok`` false;
- ``refuse``: a method name to answer with a refusal, as mailctl words
  one, from ``refusal_message``, coded ``refusal_code`` (``refused``
  where absent) with ``refusal_fields``; from its ``refuse_from``th
  request on, where that is given, and every one otherwise; up to its
  ``refuse_until``th, where that is given, and answered after it;
- ``failures``: more than one method to refuse, or one in more than one
  way: for each method, refusals with ``code``, ``message`` and
  ``fields``, each from the method's ``from``th request (the first, where
  absent) up to its ``until``th (every one after, where absent). It is
  read again for each request, so a test can mend a server as it goes;
- ``filter.enable``, ``filter.disable``, ``filter.remove`` and
  ``filter.move``, each a ``.plan`` and an ``.execute``, are worked out
  from the filters as they stand and kept under ``f-1``, ``f-2``, and on;
  one carried out shows in every later ``filter.list``. ``change_plan``:
  what each of their plans holds beside that, as a move's ``placement``;
- ``elsewhere``: another client's change to the filters: ``filters``, the
  document held from the ``from``th request (the first, where absent) of
  the method ``on`` names. A plan made before it is refused when carried
  out, as mailctl refuses one;
- ``rename_plan``: the ``filter.rename.plan`` document, kept under the id
  ``r-1``, and ``rename_result``: what ``filter.rename.execute`` returns;
- ``filters_after``: the ``filter.list`` document once any ``execute``
  has been answered, as the filter set reads after a change;
- ``filters_reread``: the ``filter.list`` document for every request
  after the first, as a filter set changed elsewhere reads again; a
  filter's ``source``, where a scene gives one, is sent as given;
- ``hold``: a method name whose first request carrying the parameter
  ``hold_with`` names (any, where that is absent) is held unanswered,
  noted under ``seen`` as ``held``, until the test sets ``release`` true,
  a ``$/cancelRequest`` for it arrives, or the input ends. A cancel is
  answered as the API answers one: ``-32800``, nothing written, or, where
  ``cancel_answer`` is ``"result"``, the request's result, as one that
  had already written;
- ``hold_deaf``: true holds through a cancel and the input ending too,
  as a request stuck on a server that never answers;
- ``die_on``: a method name on which the stub writes ``die_said`` to
  stderr and exits 3, as an API that crashed.

Notifications (``$/cancelRequest``) are noted under ``seen`` in the order
they came and are not answered, as the API answers none.
- ``reply``: what ``mail.reply.start`` returns under ``reply``;
  ``mail.reply.plan`` is worked out from it and from what was asked, with
  ``reply_plan`` over it; and ``sends``, what each ``mail.reply.execute``
  does, the last for every one after it (``stub_reply.execute``): a list of
  ``"sent"``, the ``message_sent`` event; ``"sent_elsewhere"``, one that
  names another request; ``"hold"``, as ``hold`` holds; ``"prompt"``, asking
  for the password; ``"die"``; ``{"error": …}``, with ``sent`` where its
  ``data`` has one and ``code`` for the JSON-RPC code; and
  ``{"result": {"copy": …, "answered": …}}``, what differs from a result with
  nothing wrong, which ends a list that nothing else has. Without
  ``reply`` the three are unknown methods, as in an older API;
- ``send_plan``: what differs in the plan ``mail.send.plan`` works out from
  ``account.sending`` and from what was asked; ``sends`` is what each
  ``mail.send.execute`` does, as a reply's. Without ``account.sending`` the
  two are unknown methods.

What happened is written back to the file under ``seen``: the methods
called, each request's parameters by method, and whether a password was
given and matched. The file is replaced whole, never rewritten in place,
since the test reads it while this process writes it, and the reverse.
The password itself is never written, printed, or kept: no method takes
one.
"""

import copy
import hashlib
import json
import os
import queue
import sys
import threading
import time
from functools import partial
from pathlib import Path

import stub_draft
import stub_reply

# What both trees' tests use.
sys.path.append(str(Path(__file__).parents[3] / "tests" / "shared"))

from whole_file import write_whole

SCENE = Path(os.environ["STUB_SCENE"])

ABOUT = {
    "version": 2,
    "mailctl": "9.8.7",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "python": "3.99.1",
    "libraries": [
        {"name": "stublib", "version": "1.2.3"},
        {"name": "wirelib", "version": "4.5.6"},
    ],
    "protocol": 1,
    "json_version": 2,
}


# The two requests of each change to a filter as it stands.
CHANGED = ("enable", "disable", "remove", "move")
CHANGE_PLANS = [f"filter.{action}.plan" for action in CHANGED]
CHANGE_EXECUTES = [f"filter.{action}.execute" for action in CHANGED]

# The two requests of each change to a folder.
FOLDER_CHANGED = ("create", "rename", "subscribe", "unsubscribe")
FOLDER_PLANS = [f"folder.{action}.plan" for action in FOLDER_CHANGED]
FOLDER_EXECUTES = [f"folder.{action}.execute" for action in FOLDER_CHANGED]


# ----------------------------------------------------------------------------
def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


# ----------------------------------------------------------------------------
def replace(scene: dict) -> None:
    write_whole(SCENE, scene)


# ----------------------------------------------------------------------------
def record(**seen) -> None:
    scene = json.loads(SCENE.read_text(encoding="utf-8"))
    scene.setdefault("seen", {}).update(seen)
    replace(scene)


# Every line of input, read on a thread of its own, so a held request
# still sees a cancel, or the input ending, while it is held. None marks
# the end.
LINES: "queue.Queue[str | None]" = queue.Queue()
AHEAD: list[str | None] = []


# ----------------------------------------------------------------------------
def read_lines() -> None:
    for line in sys.stdin:
        LINES.put(line)

    LINES.put(None)


# ----------------------------------------------------------------------------
def next_line() -> str | None:
    """The next line of input, a line looked at while holding first."""
    if AHEAD:
        return AHEAD.pop(0)

    return LINES.get()


# ----------------------------------------------------------------------------
def hold(method: str, ident: object, seen: list[str], deaf: bool) -> str:
    """Answer nothing until the test releases the request, a cancel for
    it arrives, or the input ends; bounded, so a test that never releases
    fails rather than hangs the stub. Returns which: ``released``,
    ``cancelled`` or ``ended``. Other lines read meanwhile wait their
    turn, in order."""
    record(held=method)

    for _ in range(600):
        if json.loads(SCENE.read_text(encoding="utf-8")).get("release"):
            return "released"

        try:
            line = LINES.get(timeout=0.05)

        except queue.Empty:
            continue

        if line is None:
            AHEAD.append(None)

            if deaf:
                time.sleep(0.05)

                continue

            return "ended"

        message = json.loads(line)

        if message.get("method") == "$/cancelRequest":
            seen.append("$/cancelRequest")
            noted(seen, message)

            if (message.get("params") or {}).get("id") == ident and not deaf:
                return "cancelled"

            continue

        AHEAD.append(line)

    return "released"


# ----------------------------------------------------------------------------
GIVEN: dict[str, list] = {}


# ----------------------------------------------------------------------------
def noted(called: list[str], message: dict) -> None:
    GIVEN.setdefault(str(message.get("method")), []).append(
        message.get("params", {})
    )
    record(methods=called, params=GIVEN)


# ----------------------------------------------------------------------------
def counted(document: dict, counts: bool) -> dict:
    """``folder.list``'s document as sent: each folder's role, null where
    the scene gives none; ``parent_only``, left out where the scene has it
    null, as an older API does; and its counts only where they were asked
    for."""
    return {
        **document,
        "folders": [
            {
                key: value
                for key, value in {
                    "role": None,
                    "parent_only": False,
                    **folder,
                }.items()
                if (counts or key not in ("messages", "unseen", "size"))
                and (key, value) != ("parent_only", None)
            }
            for folder in document.get("folders", [])
        ],
    }


# ----------------------------------------------------------------------------
def cancelled(ident: object) -> dict:
    """A request stopped in time, as the API refuses one."""
    return {
        "jsonrpc": "2.0",
        "id": ident,
        "error": {
            "code": -32800,
            "message": "the request was cancelled; nothing on the server "
            "was changed",
            "data": {"written": False},
        },
    }


# ----------------------------------------------------------------------------
def refusal(
    ident: object, message: str, code: str, fields: dict | None = None
) -> dict:
    error: dict = {"message": message, "code": code}

    if fields:
        error["fields"] = fields

    return {
        "jsonrpc": "2.0",
        "id": ident,
        "error": {
            "code": 1,
            "message": message,
            "data": {"version": 2, "error": error},
        },
    }


# ----------------------------------------------------------------------------
def invalid_params(ident: object, message: str) -> dict:
    """A -32602 as mailctl/api/server.py words one: no data."""
    return {
        "jsonrpc": "2.0",
        "id": ident,
        "error": {"code": -32602, "message": message},
    }


# ----------------------------------------------------------------------------
def ask_password(ident: object, digest: str) -> dict | None:
    """Ask for the password; None where it matched, else the refusal."""
    send(
        {
            "jsonrpc": "2.0",
            "id": "mailctl-1",
            "method": "credentials.prompt",
            "params": {"request": ident, "prompt": "Password for stub:"},
        }
    )
    # A request sent meanwhile waits its turn, as the API queues one.
    waiting: list[str | None] = []

    while True:
        line = next_line()

        if line is None:
            # The end is read again, by what reads the next request.
            waiting.append(None)

            break

        if "method" not in json.loads(line):
            break

        waiting.append(line)

    AHEAD[:0] = waiting
    answer = json.loads(line) if line else {}
    password = (answer.get("result") or {}).get("password")

    if not isinstance(password, str):
        record(password="declined")

        return refusal(
            ident,
            "no password was supplied for this request",
            "password_declined",
        )

    matched = hashlib.sha256(password.encode()).hexdigest() == digest
    del password
    record(password="matched" if matched else "wrong")

    if matched:
        return None

    return refusal(ident, "the server refused the login", "auth_failed")


class Refused(Exception):
    """A refusal of the stub's own: its message, code and fields."""


# ----------------------------------------------------------------------------
def search_document(
    scene: dict,
    params: dict,
    away: set[int],
    number: int,
    marked: dict[int, dict[str, bool]],
) -> dict:
    """The ``mail.search`` document, the scene's ``number``th, with those
    ``away`` left out and those ``marked`` with the flags they have."""
    listing = scene["listing"]
    arrives = scene.get("arrives")
    there = [
        *(
            arrives.get("messages", [arrives.get("message")])
            if arrives and number >= arrives["from"]
            else []
        ),
        *listing["messages"],
    ]
    matches = [
        {**item, "flags": flags_now(item, marked)}
        for item in there
        if item["uid"] not in away
        # What a search with criteria finds of the folder's.
        and (
            "filter" not in params
            or item["uid"] in scene.get("found", [item["uid"]])
        )
        and (
            "filter" not in params
            or not scene.get("find_flagged")
            or "\\Flagged" in flags_now(item, marked)
        )
    ]
    limit = params.get("limit", scene.get("page"))
    more = listing.get("more", False)

    if limit is not None:
        matches, more = matches[:limit], len(matches) > limit

    elif "limit" in params:
        more = False

    if params.get("previews") is False:
        matches = [{**item, "preview": ""} for item in matches]

    if number > 1 and "renumbered" in scene:
        listing = {**listing, "uidvalidity": scene["renumbered"]}

    return {**listing, "messages": matches, "more": more}


# ----------------------------------------------------------------------------
def flags_now(item: dict, marked: dict[int, dict[str, bool]]) -> list[str]:
    """The item's flags, each one ``marked`` set or cleared since."""
    now = marked.get(item["uid"], {})
    kept = [flag for flag in item["flags"] if flag not in now]

    return [*kept, *(flag for flag, on in now.items() if on)]


# ----------------------------------------------------------------------------
def asked_marks(params: dict) -> dict[str, bool]:
    """The flags a ``mail.mark.plan`` names, each to be set or cleared; one
    it leaves out is left alone."""
    names = {"read": "\\Seen", "flagged": "\\Flagged"}

    return {
        flag: params[name] for name, flag in names.items() if name in params
    }


# ----------------------------------------------------------------------------
def mark_plan(
    scene: dict,
    params: dict,
    away: set[int],
    marked: dict[int, dict[str, bool]],
) -> dict:
    """The document ``mail.mark.plan`` returns, or its refusal, as
    mailctl/utilities/flags.py decides them."""
    listing = scene["listing"]
    held = {
        item["uid"]: flags_now(item, marked)
        for item in listing["messages"]
        if item["uid"] not in away
    }

    if missing := [uid for uid in params["uids"] if uid not in held]:
        raise Refused(
            f"no message with uid {missing[0]} in {params['folder']!r}; "
            "nothing was marked",
            "no_such_message",
            {"folder": params["folder"], "uids": missing},
        )

    asked = asked_marks(params)

    if not asked:
        raise Refused("nothing to mark", "no_marks", {})

    sets = [flag for flag, on in asked.items() if on]
    clears = [flag for flag, on in asked.items() if not on]
    messages = [
        {
            "uid": uid,
            "flags": held[uid],
            "set": [flag for flag in sets if flag not in held[uid]],
            "clear": [flag for flag in clears if flag in held[uid]],
        }
        for uid in params["uids"]
    ]

    return {
        "version": 2,
        "plan": {
            "command": "mail mark",
            "changes": any(each["set"] or each["clear"] for each in messages),
            "folder": params["folder"],
            "uidvalidity": listing["uidvalidity"],
            "set": sets,
            "clear": clears,
            "messages": messages,
        },
    }


# ----------------------------------------------------------------------------
def holds_only_folders(known: list[dict], name: str) -> bool:
    """Whether the folder ``name`` cannot take mail; null in the scene is
    one that cannot, and that ``folder.list`` does not say so of."""
    return any(
        each["name"] == name and each.get("parent_only", False) is not False
        for each in known
    )


# ----------------------------------------------------------------------------
def removal_plan(scene: dict, method: str, params: dict) -> dict:
    """The document ``mail.delete.plan`` or ``mail.move.plan`` returns, or
    its refusal, as mailctl/utilities/move_delete.py decides them."""
    listing = scene["listing"]
    folder = params.get("folder", listing["folder"])
    known = scene.get("folders", {}).get("folders", [])
    held = {
        item["uid"]: item
        for item in listing["messages"]
        if item["uid"] not in scene.get("gone", [])
    }
    deletes = method == "mail.delete.plan"
    several = "uids" in params
    uids = params["uids"] if several else [params["uid"]]
    limit = params.get("max_messages", 500)

    if not uids:
        raise Refused("name at least one message UID", "no_uids", {})

    if several and len(uids) > limit:
        raise Refused(
            f"{len(uids)} message(s) selected but the ceiling is {limit}",
            "max_messages",
            {"count": len(uids), "limit": limit},
        )

    plan: dict = {
        "command": "mail delete" if deletes else "mail move",
        "changes": True,
        "folder": folder,
        "uidvalidity": listing["uidvalidity"],
    }

    if deletes:
        trash = [each["name"] for each in known if each.get("role") == "trash"]
        in_trash = folder in trash
        discard = params.get("discard")

        if discard is None:
            discard = in_trash or scene.get("delete_mode") == "discard"

        if not discard and not trash:
            raise Refused(
                "the server marks no folder as the one holding deleted "
                "mail, and trash_folder names none. Nothing was deleted.",
                "no_trash_folder",
                {"setting": "trash_folder"},
            )

        plan |= {
            "destination": "" if discard else trash[0],
            "discard": discard,
            "in_trash": in_trash,
            "count": len(uids),
        }

    else:
        plan["destination"] = params["destination"]

        if params["destination"] not in [each["name"] for each in known]:
            raise Refused(
                f"no folder named {params['destination']!r} on the server",
                "no_such_folder",
                {},
            )

        if params["destination"] == folder:
            raise Refused(
                f"the messages are already in {folder!r}",
                "move_same_folder",
                {},
            )

        if holds_only_folders(known, params["destination"]):
            raise Refused(
                f"{params['destination']!r} exists only as a parent of other "
                "folders, so no mail can go there; nothing was moved.",
                "folder_parent_only",
                {
                    "folder": params["destination"],
                    "operation": "folder create",
                    "arguments": [params["destination"]],
                },
            )

        if several:
            plan["count"] = len(uids)

    if missing := [uid for uid in uids if uid not in held]:
        raise Refused(
            f"no message with uid {missing[0]} in {folder!r}; nothing was "
            "changed",
            "no_such_message",
            {"folder": folder, "uids": missing},
        )

    if several:
        plan["messages"] = [held[uid] for uid in uids]

    else:
        plan["message"] = held[uids[0]]

    return {"version": 2, "plan": plan}


# ----------------------------------------------------------------------------
def removal_result(plan: dict) -> dict:
    """What an ``execute`` of ``plan`` returns."""
    kept = {key: plan[key] for key in ("command", "folder", "destination")}

    if "message" in plan:
        kept |= {"uid": plan["message"]["uid"], "moved": 1}

    else:
        kept |= {
            "uids": [item["uid"] for item in plan["messages"]],
            "moved": 0 if plan.get("discard") else plan["count"],
        }

        if "discard" in plan:
            kept["deleted"] = plan["count"] if plan["discard"] else 0

    return {"version": 2, "result": kept}


# ----------------------------------------------------------------------------
def form_of(item: dict) -> dict:
    """The ``document`` mailctl sends for a filter that is on."""
    tests, steps = item["tests"], item["steps"]
    actions: dict = {"stop": item["stops"]}

    for step in steps:
        if step["kind"] == "file":
            actions["move_to"] = step["argument"]

        elif step["kind"] == "flag":
            actions["flags"] = str(step["argument"]).split()

        elif step["kind"] == "discard":
            actions["discard"] = True

    return {
        "filter": {
            "version": 1,
            "criteria": {
                "match": "any" if item["combinator"] == "anyof" else "all",
                "compare": tests[0]["match_type"],
                "terms": [
                    {"header": test["header"], "value": value}
                    for test in tests
                    for value in test["keys"]
                ],
            },
        },
        "actions": actions,
    }


# ----------------------------------------------------------------------------
def filter_change(scene: dict, held: dict, method: str, params: dict) -> dict:
    """The document ``method`` returns for a plan to change one filter of
    ``held``, or its refusal, as mailctl/utilities words them."""
    name = params["name"]
    names = [item["name"] for item in held["filters"]]
    command = method.removesuffix(".plan").replace(".", " ")

    if not names:
        raise Refused(
            f"filter set {held['filterset']!r} is empty", "filterset_empty", {}
        )

    if name not in names:
        raise Refused(
            f"no filter named {name!r} in the active filter set. Known "
            f"filters: {', '.join(names)}",
            "no_such_filter",
            {"filter": name},
        )

    at = names.index(name)
    plan: dict = {
        "command": command,
        "filter": name,
        "changes": True,
        "diff": {"label": "stub", "text": "+a\n-b", "reformats": False},
        "filterset": held["filterset"],
        "active": held["filterset"],
        "activate": True,
    }

    if command in ("filter enable", "filter disable"):
        plan["enable"] = command == "filter enable"
        plan["changes"] = held["filters"][at]["disabled"] == plan["enable"]

    elif command == "filter move":
        others = [each for each in names if each != name]
        placement = params["placement"]
        to = {"first": 0, "last": len(others)}.get(placement["where"])

        if to is None:
            to = others.index(placement["filter"])
            to += placement["where"] == "after"

        plan |= {
            "from_position": at + 1,
            "to_position": to + 1,
            "count": len(names),
            "changes": to != at,
            "placement": {"dead_on_arrival": [], "starves": []},
        }

    if not plan["changes"]:
        plan["diff"] = None

    return {"version": 2, "plan": {**plan, **scene.get("change_plan", {})}}


# ----------------------------------------------------------------------------
def filters_changed(scene: dict, held: dict, plan: dict) -> dict:
    """``held`` once ``plan`` is carried out, as ``filter.list`` sends it:
    numbered again, and with the scene's findings that still can be."""
    held = copy.deepcopy(held)
    filters = held["filters"]
    at = [item["name"] for item in filters].index(plan["filter"])

    if plan["command"] == "filter remove":
        del filters[at]

    elif plan["command"] == "filter move":
        filters.insert(plan["to_position"] - 1, filters.pop(at))

    else:
        item = filters[at]
        item["disabled"] = not plan["enable"]
        item["document"] = form_of(item) if plan["enable"] else None
        item["document_error"] = (
            None
            if plan["enable"]
            else {
                "code": "filter_not_modelled",
                "message": f"filter {item['name']!r} cannot be opened for "
                "editing: it is switched off",
            }
        )

    for number, item in enumerate(filters, 1):
        item["position"] = number

    running = {item["name"] for item in filters if not item["disabled"]}
    held["findings"] = [
        found
        for found in scene["filters"].get("findings", [])
        if {found["broad"], found["narrow"]} <= running
    ]

    return held


# ----------------------------------------------------------------------------
def full_name(folders: dict, name: str) -> str:
    """A folder's name on the server, as mailctl works it out: under the
    account's prefix, unless it is already."""
    prefix = folders.get("prefix") or folders.get("server_prefix") or ""
    known = [item["name"] for item in folders["folders"]]

    return name if name in known or name.startswith(prefix) else prefix + name


# ----------------------------------------------------------------------------
def inside(folders: dict, folder: str, name: str) -> bool:
    return name == folder or name.startswith(folder + folders["delimiter"])


# ----------------------------------------------------------------------------
def files_into(item: dict) -> list[str]:
    """The folders the filter ``item`` puts mail in."""
    return [
        step["argument"]
        for step in item.get("steps", [])
        if step["kind"] == "file" and step["argument"]
    ]


# ----------------------------------------------------------------------------
def folder_change(scene: dict, held: dict, method: str, params: dict) -> dict:
    """The document ``method`` returns for a plan to change a folder, or
    its refusal, as mailctl/utilities words them."""
    folders = scene["folders"]
    known = {item["name"]: item for item in folders["folders"]}
    command = method.removesuffix(".plan").replace(".", " ")
    name = full_name(folders, params.get("folder") or params["new"])
    alike = [
        each
        for each in known
        if each.casefold() == name.casefold() and each != name
    ]
    plan: dict = {"command": command, "changes": True}

    if command == "folder create":
        parent_only = holds_only_folders(folders["folders"], name)
        there = name in known and not parent_only

        if alike and not parent_only:
            raise Refused(
                f"no folder {name!r}, but {alike[0]!r} is there",
                "folder_case_variant",
                {"folder": name},
            )

        plan |= {
            "changes": not there,
            "folder": {
                "requested": params["folder"],
                "folder": name,
                "status": "exists" if there else "create",
                "parent_only": parent_only,
                "subscribe": True,
            },
            "missing_parents": [],
            "alias": None,
        }

    elif command == "folder rename":
        old = params["old"]

        if old not in known or name in known:
            raise Refused(f"cannot rename {old!r}", "folder_exists", {})

        moved = [each for each in known if inside(folders, old, each)]
        plan |= {
            "old": old,
            "new": name,
            "folders": [
                {"old": each, "new": name + each[len(old) :]}
                for each in sorted(moved, key=lambda each: each != old)
            ],
            "filters": [
                {
                    "filter": item["name"],
                    "old": folder,
                    "new": name + folder[len(old) :],
                }
                for item in held["filters"]
                for folder in files_into(item)
                if inside(folders, old, folder)
            ],
            "missing_parents": [],
            "alias": None,
            "diff": None,
            "filterset": held.get("filterset"),
            "active": held.get("filterset"),
            "activate": True,
        }

    else:
        subscribe = command == "folder subscribe"

        if name not in known:
            raise Refused(f"no folder {name!r}", "no_such_folder", {})

        now = known[name].get("subscribed", True)
        plan |= {
            "changes": now != subscribe,
            "folder": name,
            "subscribe": subscribe,
            "subscribed_now": now,
        }

    return {"version": 2, "plan": {**plan, **scene.get("folder_plan", {})}}


# ----------------------------------------------------------------------------
def folder_changed(scene: dict, held: dict, plan: dict) -> tuple[dict, dict]:
    """Carry ``plan`` out on the scene's folders and listing. Returns its
    result, and ``held`` as the filters now read."""
    folders = scene["folders"]
    items = folders["folders"]
    result: dict = {"command": plan["command"]}

    if plan["command"] == "folder create":
        name = plan["folder"]["folder"]
        result |= {"folder": name, "subscribed": True, "subscribe_error": None}
        result |= scene.get("folder_result", {})
        made = {"name": name, "subscribed": result["subscribed"]}
        # One that held only folders is in the list already.
        items[:] = [each for each in items if each["name"] != name] + [made]

        return result, held

    if plan["command"] != "folder rename":
        for item in items:
            if item["name"] == plan["folder"]:
                item["subscribed"] = plan["subscribe"]

        return result | {
            "folder": plan["folder"],
            "subscribed": plan["subscribe"],
        }, held

    old, new = plan["old"], plan["new"]

    def now(name: str) -> str:
        return new + name[len(old) :] if inside(folders, old, name) else name

    for item in items:
        item["name"] = now(item["name"])

    scene["listing"]["folder"] = now(scene["listing"]["folder"])
    held = copy.deepcopy(held)

    for item in held["filters"]:
        for step in item.get("steps", []):
            if step["kind"] == "file" and step["argument"]:
                step["argument"] = now(step["argument"])

    return result | {
        "old": old,
        "new": new,
        "backup": "/backups/stub-1.sieve" if plan["filters"] else None,
        "subscription_errors": [],
        "ok": True,
        "checks": [],
        **scene.get("folder_result", {}),
    }, held


# ----------------------------------------------------------------------------
def main() -> int:
    scene = json.loads(SCENE.read_text(encoding="utf-8"))
    called: list[str] = []
    plans = set()
    removals: dict[str, dict] = {}
    removed: set[int] = set()
    marks: dict[str, dict] = {}
    marked: dict[int, dict[str, bool]] = {}
    # The filters, once a change here or elsewhere has made them other than
    # the scene's; how many changes that is; and each plan, with how many
    # there had been when it was made.
    held: dict | None = None
    changes = 0
    changes_planned: dict[str, tuple[dict, int]] = {}
    folder_plans: dict[str, dict] = {}
    reply_plans: dict[str, dict] = {}
    sending = (scene.get("account") or {}).get("sending")
    replies = 0
    drafts = stub_draft.Drafts(SCENE, scene, record)

    for name, flag in (
        ("read_elsewhere", "\\Seen"),
        ("flagged_elsewhere", "\\Flagged"),
    ):
        for uid in scene.get(name, []):
            marked.setdefault(uid, {})[flag] = True

    executed = False
    logged_in = False
    threading.Thread(target=read_lines, daemon=True).start()

    while (line := next_line()) is not None:
        message = json.loads(line)
        method, ident = message.get("method"), message.get("id")
        params = message.get("params", {})
        called.append(method)
        noted(called, message)

        if ident is None:
            continue

        if method == scene.get("die_on"):
            sys.stderr.write(scene.get("die_said", "") + "\n")
            sys.stderr.flush()

            return 3

        if (
            method == scene.get("hold")
            and scene.get("hold_with", method) in (params.keys() | {method})
            and len(GIVEN[method]) >= scene.get("hold_from", 1)
            and not scene.get("released")
        ):
            scene["released"] = True
            ended = hold(method, ident, called, bool(scene.get("hold_deaf")))

            if ended == "ended":
                return 0

            if ended == "cancelled" and scene.get("cancel_answer") != "result":
                send(cancelled(ident))

                continue

        elsewhere = scene.get("elsewhere", {})

        if method == elsewhere.get("on") and len(
            GIVEN[method]
        ) == elsewhere.get("from", 1):
            held = elsewhere["filters"]
            changes += 1

        if method == scene.get("alerts_on", "filter.list"):
            for alert in scene.get("alerts", []):
                send(
                    {
                        "jsonrpc": "2.0",
                        "method": "server.alert",
                        "params": {"request": ident, "document": alert},
                    }
                )

        # Asked until a login succeeds, then kept, as the API keeps a
        # prompted password the server took.
        digest = scene.get("password_sha256")

        if (
            digest
            and not logged_in
            and method in scene.get("password_on", ["filter.list"])
            and len(GIVEN[method]) >= scene.get("password_from", 1)
        ):
            refused = ask_password(ident, digest)

            if refused:
                send(refused)

                continue

            logged_in = True

        asked = len(GIVEN.get(method, []))

        if (
            method == scene.get("refuse")
            and asked >= scene.get("refuse_from", 1)
            and asked <= scene.get("refuse_until", asked)
        ):
            send(
                refusal(
                    ident,
                    scene["refusal_message"],
                    scene.get("refusal_code", "refused"),
                    scene.get("refusal_fields"),
                )
            )

            continue

        now = json.loads(SCENE.read_text(encoding="utf-8"))
        failing = [
            each
            for each in now.get("failures", {}).get(method, [])
            if each.get("from", 1) <= asked <= each.get("until", asked)
        ]

        if failing:
            # As the API forgets a prompted password a server refused.
            if failing[0]["code"] == "auth_failed":
                logged_in = False

            # An error that is JSON-RPC's own, as an unknown method is.
            if isinstance(failing[0]["code"], int):
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": ident,
                        "error": {
                            "code": failing[0]["code"],
                            "message": failing[0]["message"],
                        },
                    }
                )

                continue

            send(
                refusal(
                    ident,
                    failing[0]["message"],
                    failing[0]["code"],
                    failing[0].get("fields"),
                )
            )

            continue

        if method == "initialize":
            result = {
                "protocol": 1,
                "json_version": 2,
                "mailctl": "0.0.0-stub",
                "provider": scene.get("provider", "stub"),
                "capabilities": scene.get("capabilities", {}),
                "old_name": scene.get(
                    "old_name", {"settings": [], "config_dir": None}
                ),
                "account": scene.get(
                    "account",
                    {"user": "me@example.com", "host": "mail.example.com"},
                ),
            }

        elif method == "filter.list":
            result = scene["filters"]

            if called.count(method) > 1 and "filters_reread" in scene:
                result = scene["filters_reread"]

            if executed and "filters_after" in scene:
                result = scene["filters_after"]

            if held is not None:
                result = held

        elif method in CHANGE_PLANS:
            try:
                document = filter_change(
                    scene, held or scene["filters"], method, params
                )

            except Refused as exc:
                send(refusal(ident, *exc.args))

                continue

            plan_id = f"f-{len(changes_planned) + 1}"
            changes_planned[plan_id] = (document["plan"], changes)
            plans.add(plan_id)
            result = {"plan_id": plan_id, "document": document}

        elif method in CHANGE_EXECUTES:
            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            plan, seen_then = changes_planned[params["plan_id"]]
            filterset = plan["filterset"]

            if seen_then != changes:
                send(
                    refusal(
                        ident,
                        f"the filter set {filterset!r} changed on the server "
                        "after this change was planned, so nothing was sent "
                        "and the change made there is kept. Plan the change "
                        "again against what it holds now.",
                        "filterset_changed",
                    )
                )

                continue

            held = filters_changed(scene, held or scene["filters"], plan)
            changes += 1
            result = {
                "version": 2,
                "result": {
                    "command": plan["command"],
                    "filter": plan["filter"],
                    "filterset": filterset,
                    "activated": True,
                    "backup": f"/backups/{filterset}-1.sieve",
                },
            }

        elif method in FOLDER_PLANS and "folders" in scene:
            try:
                document = folder_change(
                    scene, held or scene["filters"], method, params
                )

            except Refused as exc:
                send(refusal(ident, *exc.args))

                continue

            plan_id = f"n-{len(folder_plans) + 1}"
            folder_plans[plan_id] = document["plan"]
            plans.add(plan_id)
            result = {"plan_id": plan_id, "document": document}

        elif method in FOLDER_EXECUTES:
            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            done, held = folder_changed(
                scene,
                held or scene["filters"],
                folder_plans[params["plan_id"]],
            )
            result = {"version": 2, "result": done}

        elif method == "filter.rename.plan":
            plans.add("r-1")
            result = {"plan_id": "r-1", "document": scene.get("rename_plan")}

        elif method == "filter.rename.execute":
            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            executed = True
            result = scene.get("rename_result")

        elif method == "mail.search" and "build_filter" in params:
            if scene.get("like_refusal"):
                send(invalid_params(ident, scene["like_refusal"]))

                continue

            if scene.get("like") is None:
                send(
                    invalid_params(
                        ident, "unknown parameter(s) build_filter, like"
                    )
                )

                continue

            result = scene["like"]
            criteria = params.get("filter", {}).get("criteria", {})
            compare = criteria.get("compare")

            if criteria and not any(
                value
                for key, value in criteria.items()
                if key not in ("match", "compare")
            ):
                send(
                    refusal(
                        ident,
                        "filter: criteria holds no terms, body, dates, or "
                        "state; a filter must test something",
                        "filter_invalid",
                    )
                )

                continue

            if compare in scene.get("like_values", {}):
                values = scene["like_values"][compare]
                result = {
                    "version": 1,
                    "criteria": {
                        "match": "any",
                        "compare": compare,
                        "terms": [
                            {"header": name, "value": values[name]}
                            for name in params["like"]["derive"]
                            .lower()
                            .split(",")
                            if name in values
                        ],
                    },
                }

        elif (
            method == "mail.search"
            and drafts.known
            and params.get("folder") == stub_draft.FOLDER
        ):
            result = drafts.listing(removed)

        elif method.startswith("mail.draft.") and drafts.known:
            if method != "mail.draft.send.execute":
                send(drafts.answer(ident, method, params))

                continue

            document = drafts.sending(params["plan_id"])
            steps = scene.get("sends", [])
            step = steps[replies] if replies < len(steps) else ["sent"]
            replies += 1

            def send_and_note(answer: dict, document: dict = document) -> None:
                if "result" in answer:
                    drafts.sent(document["plan"], answer)

                send(answer)

            done = stub_reply.execute(
                ident,
                document,
                step,
                send_and_note,
                lambda ident=ident: hold(
                    "mail.draft.send.execute", ident, called, False
                ),
                lambda ident=ident: ask_password(
                    ident, scene["password_sha256"]
                ),
            )

            if done:
                return 3 if done == "die" else 0

            continue

        elif method == "mail.search":
            number = called.count(method)
            away = {*removed, *scene.get("gone", [])} if number > 1 else set()
            now = marked if number > 1 else {}
            result = search_document(scene, params, away, number, now)

        elif method == "mail.view" and params.get("raw"):
            result = scene["source"]

        elif method == "mail.view":
            result = scene.get("messages", {}).get(
                str(params.get("uid")), scene.get("message")
            )

            if result and "message" in result:
                shown = result["message"]
                result = {
                    **result,
                    "message": {**shown, "flags": flags_now(shown, marked)},
                }

        elif method == "folder.list" and "folders" in scene:
            lists = scene.get("folder_lists") or [scene["folders"]]
            nth = min(len(GIVEN[method]), len(lists)) - 1
            result = counted(lists[nth], bool(params.get("counts")))

        elif method == "version" and scene.get("about", ABOUT):
            result = scene.get("about", ABOUT)

        elif method == "config.test" and "config_test" in scene:
            if params and scene.get("no_partial"):
                send(invalid_params(ident, "unknown parameter 'partial'"))

                continue

            result = scene["config_test"]

            if isinstance(result, list):
                asked = called.count("config.test")
                result = result[min(asked, len(result)) - 1]

        elif method == "server.test" and "server_test" in scene:
            result = scene["server_test"]

        elif method == "filter.add.plan":
            plans.add("p-1")
            result = {"plan_id": "p-1", "document": scene["plan"]}

        elif method == "filter.apply.plan":
            # This request's number: its parameters were noted above.
            number = len(GIVEN[method])
            given = scene.get("apply_plans", [])
            plans.add(f"a-{number}")
            result = {
                "plan_id": f"a-{number}",
                "document": given[min(number, len(given)) - 1],
            }

        elif method == "filter.apply.execute":
            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            removed.update(scene.get("apply_takes", []))
            result = scene.get("apply_result")

        elif method in ("mail.delete.plan", "mail.move.plan"):
            try:
                document = removal_plan(
                    {**scene, "listing": drafts.listing(removed)}
                    if drafts.known
                    and params.get("folder") == stub_draft.FOLDER
                    else scene,
                    method,
                    params,
                )

            except Refused as exc:
                send(refusal(ident, *exc.args))

                continue

            plan_id = f"d-{len(removals) + 1}"
            removals[plan_id] = document["plan"]
            plans.add(plan_id)
            result = {"plan_id": plan_id, "document": document}

        elif method in ("mail.delete.execute", "mail.move.execute"):
            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            result = removal_result(removals[params["plan_id"]])
            done = result["result"]
            removed.update(done.get("uids") or [done["uid"]])

        elif method == "mail.mark.plan":
            away = {*removed, *scene.get("gone", [])}

            try:
                document = mark_plan(scene, params, away, marked)

            except Refused as exc:
                send(refusal(ident, *exc.args))

                continue

            plan_id = f"m-{len(marks) + 1}"
            marks[plan_id] = {
                **document["plan"],
                "asked": asked_marks(params),
            }
            plans.add(plan_id)
            result = {"plan_id": plan_id, "document": document}

        elif method == "mail.mark.execute":
            plan = marks.get(params.get("plan_id"), {})

            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])

            if not plan["changes"]:
                send(refusal(ident, "nothing to do", "nothing_to_change"))

                continue

            for item in plan["messages"]:
                marked.setdefault(item["uid"], {}).update(plan["asked"])

            result = {
                "version": 2,
                "result": {
                    "command": "mail mark",
                    "folder": plan["folder"],
                    "added": sum(bool(m["set"]) for m in plan["messages"]),
                    "removed": sum(bool(m["clear"]) for m in plan["messages"]),
                },
            }

        elif method == stub_reply.START and "reply" in scene:
            result = {"version": 2, "reply": scene["reply"]}

        elif (method == stub_reply.PLAN and "reply" in scene) or (
            method == stub_reply.SEND_PLAN and sending is not None
        ):
            document = (
                stub_reply.plan(ident, scene["reply"], scene, params)
                if method == stub_reply.PLAN
                else stub_reply.send_plan(
                    ident, (sending or {})["addresses"], scene, params
                )
            )

            if "error" in document:
                send(document)

                continue

            replies += 1
            plan_id = f"mail-{replies}"
            plans.add(plan_id)
            reply_plans[plan_id] = document
            result = {"plan_id": plan_id, "document": document}

        elif (method == stub_reply.EXECUTE and "reply" in scene) or (
            method == stub_reply.SEND_EXECUTE and sending is not None
        ):
            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            tries = scene.get("sends") or [["sent"]]
            done = stub_reply.execute(
                ident,
                reply_plans[params["plan_id"]],
                tries[min(asked, len(tries)) - 1],
                send,
                partial(
                    hold, method, ident, called, bool(scene.get("hold_deaf"))
                ),
                partial(ask_password, ident, scene.get("password_sha256", "")),
            )

            if done:
                return 3 if done == "die" else 0

            continue

        elif method in ("filter.add.execute", "plan.discard"):
            if drafts.plans.pop(params.get("plan_id"), None):
                send({"jsonrpc": "2.0", "id": ident, "result": None})

                continue

            if params.get("plan_id") not in plans:
                send(refusal(ident, "no plan with that id", "plan_unknown"))

                continue

            plans.discard(params["plan_id"])
            executed = executed or "execute" in method

            for event in (
                scene.get("events", []) if "execute" in method else ()
            ):
                send(
                    {
                        "jsonrpc": "2.0",
                        "method": "event",
                        "params": {"request": ident, "document": event},
                    }
                )

            result = scene.get("result") if "execute" in method else None

        elif method == "shutdown":
            send({"jsonrpc": "2.0", "id": ident, "result": None})

            return 0

        else:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": ident,
                    "error": {"code": -32601, "message": "no method"},
                }
            )

            continue

        send({"jsonrpc": "2.0", "id": ident, "result": result})

    return 0


if __name__ == "__main__":
    sys.exit(main())
