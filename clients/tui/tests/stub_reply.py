"""The stub API's replies: ``mail.reply.start``, ``.plan`` and
``.execute``, for ``stub_api.py``, whose docstring says what a scene
holds. Not a test module."""

import re
from collections.abc import Callable

START = "mail.reply.start"
PLAN = "mail.reply.plan"
EXECUTE = "mail.reply.execute"

INVALID_PARAMS = -32602


# ----------------------------------------------------------------------------
def error(
    ident: object, said: dict, json_code: int = 1, **data: object
) -> dict:
    """A refusal; ``data`` is what stands beside ``error``, as ``sent``."""
    return {
        "jsonrpc": "2.0",
        "id": ident,
        "error": {
            "code": json_code,
            "message": said["message"],
            "data": {"version": 2, "error": said, **data},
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
def person(piece: str) -> dict:
    match = re.fullmatch(r'"?(.*?)"?\s*<([^>]*)>', piece)

    return (
        {"name": match[1], "address": match[2]}
        if match
        else {"name": "", "address": piece}
    )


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

    bad = {
        name: [
            place
            for place, piece in enumerate(split(params.get(name) or []), 1)
            if not re.fullmatch(r"[^\s@]+@[^\s@]+", person(piece)["address"])
        ]
        for name in ("to", "cc")
    }

    if any(bad.values()):
        return coded(
            ident,
            "recipient_unreadable",
            "an address given can't be read",
            **bad,
        )

    if not params["text"].strip():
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
    source = choices.get(sender.casefold()) or {
        "address": sender,
        "own": False,
        "configured": False,
        "header": None,
        "documented": "undocumented",
        "reference": None,
    }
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
            "cc": [
                each
                for each in given
                if each["address"].casefold() not in taken
            ],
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
            "only_to_self": False,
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
    result = {
        "command": "mail reply",
        "folder": planned["folder"],
        "uid": planned["uid"],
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
        "answered": {
            "marked": planned["answered"]["reason"] is None,
            "reason": planned["answered"]["reason"],
            "error": None,
        },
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
                        sent=False,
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
                result["copy"] |= {
                    "kept": False,
                    "error": {
                        "message": met["message"],
                        "code": "copy_failed",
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

    send(
        {
            "jsonrpc": "2.0",
            "id": ident,
            "result": {"version": 2, "result": result},
        }
    )

    return ""
