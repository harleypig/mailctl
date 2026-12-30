"""The stub API's replies and new messages: ``mail.reply.start``, ``.plan``
and ``.execute``, and ``mail.send.plan`` and ``.execute``, for
``stub_api.py``, whose docstring says what a scene holds. Not a test
module."""

import re
from collections.abc import Callable

START = "mail.reply.start"
PLAN = "mail.reply.plan"
EXECUTE = "mail.reply.execute"
SEND_PLAN = "mail.send.plan"
SEND_EXECUTE = "mail.send.execute"

INVALID_PARAMS = -32602
UNEXPECTED = -32603


# ----------------------------------------------------------------------------
def error(
    ident: object, said: dict, json_code: int = 1, **data: object
) -> dict:
    """A refusal; ``data`` is what stands beside ``error``, as ``sent``.
    An unexpected failure's holds nothing else."""
    held = {"version": 2, "error": said, **data}

    return {
        "jsonrpc": "2.0",
        "id": ident,
        "error": {
            "code": json_code,
            "message": said["message"],
            "data": data if json_code == UNEXPECTED else held,
        },
    }


# ----------------------------------------------------------------------------
def coded(ident: object, code: str, message: str, **fields: object) -> dict:
    return error(ident, {"message": message, "code": code, "fields": fields})


# ----------------------------------------------------------------------------
def split(field: list[str]) -> list[str]:
    """The addresses of a field, a comma inside quotes separating none."""
    found = []

    for entry in field:
        found += [
            piece.strip()
            for piece in re.findall(
                r'(?:"[^"]*"|[^,;"])+|(?<=[,;])(?=[,;]|$)|^$', entry
            )
        ]

    return found


# ----------------------------------------------------------------------------
def own_lines(text: str) -> list[str]:
    """``text``'s lines, less the blank ones around them."""
    return text.strip().splitlines()


# ----------------------------------------------------------------------------
def person(piece: str) -> dict:
    match = re.fullmatch(r'"?(.*?)"?\s*<([^>]*)>', piece)

    return (
        {"name": match[1], "address": match[2]}
        if match
        else {"name": "", "address": piece}
    )


# ----------------------------------------------------------------------------
def unreadable_places(params: dict) -> dict[str, list[int]]:
    """The places of the addresses in To and Cc that cannot be read."""
    return {
        name: [
            place
            for place, piece in enumerate(split(params.get(name) or []), 1)
            if not re.fullmatch(r"[^\s@]+@[^\s@]+", person(piece)["address"])
        ]
        for name in ("to", "cc")
    }


# ----------------------------------------------------------------------------
def sender_of(address: str, choices: dict[str, dict]) -> dict:
    return choices.get(address.casefold()) or {
        "address": address,
        "own": False,
        "configured": False,
        "header": None,
        "documented": "undocumented",
        "reference": None,
    }


# ----------------------------------------------------------------------------
def send_plan(ident: object, listed: list, scene: dict, params: dict) -> dict:
    """The plan of a new message, worked out from the addresses ``listed``
    in ``initialize`` and what was asked, with the scene's ``send_plan``
    over it; or the refusal to send."""
    unknown = set(params) - {"to", "cc", "from", "subject", "text"}
    wrong = [
        name
        for name in ("to", "cc")
        if name in params
        and not (
            isinstance(params[name], list)
            and all(isinstance(each, str) for each in params[name])
        )
    ]

    if unknown or wrong or not {"to", "subject", "text"} <= set(params):
        return {
            "jsonrpc": "2.0",
            "id": ident,
            "error": {"code": INVALID_PARAMS, "message": "wrong parameters"},
        }

    bad = unreadable_places(params)

    if any(bad.values()):
        return coded(
            ident,
            "recipient_unreadable",
            "an address given can't be read",
            **bad,
        )

    if not params["text"].strip():
        return coded(ident, "text_empty", "the message has no text")

    named: set[str] = set()
    people: dict[str, list[dict]] = {"to": [], "cc": []}

    for name, found in people.items():
        for piece in split(params.get(name) or []):
            each = person(piece)

            if each["address"].casefold() not in named:
                named.add(each["address"].casefold())
                found.append(each)

    if not people["to"]:
        return coded(ident, "no_recipients", "the message goes to nobody")

    choices = {
        each["address"].casefold(): {
            "configured": True,
            **each,
            "header": None,
        }
        for each in listed
    }

    return {
        "version": 2,
        "plan": {
            "command": "mail send",
            "from": sender_of(str(params.get("from")), choices),
            "from_choices": list(choices.values()),
            **people,
            "subject": re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", params["subject"]),
            "body": params["text"],
            "copy": {"folder": "INBOX.Sent", "reason": None},
            "changes": True,
            **scene.get("send_plan", {}),
        },
    }


# ----------------------------------------------------------------------------
def plan(ident: object, start: dict, scene: dict, params: dict) -> dict:
    """The plan's document, worked out from ``start`` and what was asked,
    with the scene's ``reply_plan`` over it; or the refusal to send."""
    if params.get("to_all") is True and params.get("cc") is not None:
        return {
            "jsonrpc": "2.0",
            "id": ident,
            "error": {"code": INVALID_PARAMS, "message": "cc with to_all"},
        }

    bad = unreadable_places(params)

    if any(bad.values()):
        return coded(
            ident,
            "recipient_unreadable",
            "an address given can't be read",
            **bad,
        )

    if not params["text"].strip() or (
        params.get("quote") is False
        and own_lines(params["text"]) == own_lines(start["quote"] or "")
    ):
        return coded(ident, "text_empty", "the reply has no text")

    to = (
        [person(piece) for piece in split(params["to"])]
        if params.get("to") is not None
        else start["to"]
    )

    if not to:
        return coded(ident, "no_recipients", "the reply goes to nobody")

    sender = str(params.get("from"))
    choices = {
        each["address"].casefold(): each for each in start["from_choices"]
    }
    source = sender_of(sender, choices)
    taken = {each["address"].casefold() for each in to} | {sender.casefold()}
    to_all = params.get("to_all") is True
    given = (
        start["others"]
        if to_all
        else [person(piece) for piece in split(params.get("cc") or [])]
    )
    unreadable = [
        *((each, "to") for each in start["unreadable"] if "to" not in params),
        *((each, "cc") for each in start["others_unreadable"] if to_all),
    ]

    copied = [
        each for each in given if each["address"].casefold() not in taken
    ]
    mine = {name for name, each in choices.items() if each["configured"]}

    return {
        "version": 2,
        "plan": {
            "command": "mail reply",
            "folder": start["folder"],
            "uid": start["uid"],
            "uidvalidity": start["uidvalidity"],
            "author": start["author"],
            "subject": start["subject"],
            "in_reply_to": "<41@shop.example>",
            "references": ["<41@shop.example>"],
            "body": params["text"],
            "from": source,
            "from_choices": start["from_choices"],
            "to": to,
            "cc": copied,
            "unreadable": [each for each, _ in unreadable],
            "unreadable_in": [field for _, field in unreadable],
            "left_out": [
                each
                for each in start["others_left_out"]
                if to_all and each["address"].casefold() not in taken
            ],
            "reply_to_unreadable": (
                start["reply_to_unreadable"] and "to" not in params
            ),
            "only_to_self": {
                each["address"].casefold() for each in (*to, *copied)
            }
            <= mine,
            "copy": {"folder": "INBOX.Sent", "reason": None},
            "answered": {"reason": None},
            "changes": True,
            **scene.get("reply_plan", {}),
        },
    }


# ----------------------------------------------------------------------------
def execute(
    ident: object,
    document: dict,
    steps: list,
    send: Callable[[dict], None],
    hold: Callable[[], str],
    ask: Callable[[], dict | None],
) -> str:
    """Carry out ``steps`` for the request ``ident``; what is left out is
    the event and a result with nothing wrong. Returns ``die`` or ``ended``
    where the stub is to end."""
    planned = document["plan"]
    marks = "answered" in planned
    result = {
        "command": planned["command"],
        **({name: planned[name] for name in ("folder", "uid") if marks}),
        "from": planned["from"]["address"],
        "recipients": [
            each["address"] for each in (*planned["to"], *planned["cc"])
        ],
        "sent": True,
        "copy": {
            "kept": planned["copy"]["reason"] is None,
            "folder": planned["copy"]["folder"],
            "reason": planned["copy"]["reason"],
            "error": None,
        },
    }

    if "draft" in planned:
        reason = planned["draft"]["reason"]
        result["recipients"] += [each["address"] for each in planned["bcc"]]
        result["draft"] = {
            "removed": reason is None,
            "reason": reason,
            "error": None,
            "notice": None
            if reason is None
            else f"the message was sent, and draft {planned['uid']} is "
            "still in 'Drafts': it was left there. Do not send the draft "
            "again.",
        }

    if marks:
        result["answered"] = {
            "marked": planned["answered"]["reason"] is None,
            "reason": planned["answered"]["reason"],
            "error": None,
        }

    sent = False

    def said_sent(request: object) -> None:
        send(
            {
                "jsonrpc": "2.0",
                "method": "event",
                "params": {
                    "request": request,
                    "document": {
                        "version": 2,
                        "event": {
                            "kind": "message_sent",
                            "recipients": result["recipients"],
                        },
                    },
                },
            }
        )

    for step in steps:
        if step == "sent":
            said_sent(ident)
            sent = True

        elif step == "sent_elsewhere":
            said_sent("another")

        elif step == "die":
            return "die"

        elif step == "hold":
            ended = hold()

            if ended == "ended":
                return "ended"

            if ended == "cancelled":
                send(
                    error(
                        ident,
                        {"message": "the request was cancelled"},
                        -32800,
                    )
                )

                return ""

        elif step == "prompt":
            refused = ask()

            if refused and not sent:
                refused["error"]["data"]["sent"] = False
                send(refused)

                return ""

            if refused:
                met = refused["error"]["data"]["error"]
                # With no login for the copy, the mark is not tried.
                for part, done, code in (
                    ("copy", "kept", "copy_not_kept"),
                    ("answered", "marked", "answered_failed"),
                    ("draft", "removed", "draft_not_removed"),
                ):
                    if part not in result:
                        continue

                    result[part] |= {
                        done: False,
                        "reason": code,
                        "error": {
                            "message": met["message"],
                            "code": code,
                            "fields": {"met": met["code"]},
                        },
                    }

        elif "error" in step:
            data = {"sent": step["sent"]} if "sent" in step else {}
            send(error(ident, step["error"], step.get("code", 1), **data))

            return ""

        else:
            for part, change in step["result"].items():
                result[part] |= change

                if change.get("error"):
                    result[part]["reason"] = change["error"]["code"]

    send(
        {
            "jsonrpc": "2.0",
            "id": ident,
            "result": {"version": 2, "result": result},
        }
    )

    return ""
