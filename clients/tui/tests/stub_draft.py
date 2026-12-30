"""The stub API's drafts: ``mail.draft.show``, ``.save``, ``.send`` and
``.discard``, over a folder that changes as they run, for ``stub_api.py``.
Not a test module.

A scene has drafts where it has ``drafts``, a list of what ``show`` says of
each, with ``flags`` where they are not ``\\Draft`` alone; else each method
is one the stub does not know, as an older mailctl's. Read afresh for each
request, so that a test can change them on the way: ``drafts_gone``, the UIDs
deleted elsewhere; ``drafts_uidvalidity``; ``draft_replaced``, what a save
says became of the earlier copy; ``draft_save_plan`` and
``draft_send_plan``, laid over a save's and a send's plan; and
``draft_shown``, laid over what ``show`` says. What a save's execute, a
send's, and a discard's come to otherwise is ``failures``, or
``sends`` as for a reply. ``seen["drafts"]`` is what the folder holds.
"""

import copy
import json
from collections.abc import Callable
from pathlib import Path

import stub_reply

FOLDER = "Drafts"
UIDVALIDITY = 900
SHOW = "mail.draft.show"
EXECUTES = tuple(
    f"mail.draft.{name}.execute" for name in ("save", "send", "discard")
)
NOTHING_LOST = {
    "any": False,
    "sendable": True,
    "attachments": [],
    "unreadable": [],
    "formatting": False,
    "characters": False,
    "too_deep": False,
    "headers": [],
}
FIELDS = ("to", "cc", "bcc")


# ----------------------------------------------------------------------------
def draft(uid: int, **changes) -> dict:
    """What ``show`` says of a draft, with nothing in it but ``changes``."""
    return {
        "uid": uid,
        "flags": ["\\Draft", "\\Seen"],
        "marked_as_draft": True,
        "from": {"name": "", "address": "you@example.org"},
        "to": [],
        "cc": [],
        "bcc": [],
        "subject": "",
        "headers": [],
        "body": "",
        "in_reply_to": None,
        "references": [],
        "answers": None,
        "lost": NOTHING_LOST,
        **changes,
    }


class Drafts:
    # ------------------------------------------------------------------------
    def __init__(self, path: Path, scene: dict, record: Callable[..., None]):
        self.path = path
        self.record = record
        self.known = "drafts" in scene
        self.held = {
            each["uid"]: draft(**each) for each in scene.get("drafts", [])
        }
        self.plans: dict[str, tuple[str, dict]] = {}
        self.made = 0
        self.next = max([20, *self.held]) + 1

    # ------------------------------------------------------------------------
    def now(self) -> dict:
        scene = json.loads(self.path.read_text(encoding="utf-8"))

        for uid in scene.get("drafts_gone", []):
            self.held.pop(uid, None)

        return scene

    # ------------------------------------------------------------------------
    def validity(self, scene: dict) -> int:
        return scene.get("drafts_uidvalidity", UIDVALIDITY)

    # ------------------------------------------------------------------------
    def listing(self, removed: set[int]) -> dict:
        """``mail.search``'s document of the folder."""
        scene = self.now()

        return {
            "version": 2,
            "folder": FOLDER,
            "uidvalidity": self.validity(scene),
            "more": False,
            "sort": None,
            "messages": [
                {
                    "uid": uid,
                    "received": "2026-10-28T19:01:44",
                    "size": 900,
                    "flags": each["flags"],
                    "has_attachments": bool(each["lost"]["attachments"]),
                    "from": "you@example.org",
                    "subject": each["subject"],
                    "folder": FOLDER,
                }
                for uid, each in sorted(self.held.items())
                if uid not in removed
            ],
        }

    # ------------------------------------------------------------------------
    def shown(self, uid: int, scene: dict) -> dict:
        each = {
            name: value
            for name, value in self.held[uid].items()
            if name != "flags"
        }

        return {
            "folder": FOLDER,
            "uidvalidity": self.validity(scene),
            **each,
            **scene.get("draft_shown", {}),
        }

    # ------------------------------------------------------------------------
    def missing(self, ident: object, params: dict, scene: dict, uid: object):
        """The refusal of a draft that is not there, if it is not."""
        if params.get("uidvalidity") not in (None, self.validity(scene)):
            return stub_reply.coded(
                ident, "uidvalidity_changed", "the folder was renumbered"
            )

        if uid not in self.held:
            return stub_reply.coded(
                ident, "no_such_message", f"no message {uid} in 'Drafts'"
            )

        return None

    # ------------------------------------------------------------------------
    def keep(self, method: str, document: dict) -> dict:
        self.made += 1
        plan_id = f"draft-{self.made}"
        self.plans[plan_id] = (method, document)

        return {"plan_id": plan_id, "document": document}

    # ------------------------------------------------------------------------
    def answer(self, ident: object, method: str, params: dict) -> dict:
        """The whole answer to any of the methods but a send's execute."""
        scene = self.now()

        def result(document: object) -> dict:
            return {"jsonrpc": "2.0", "id": ident, "result": document}

        if method == "mail.draft.save.plan":
            refused, document = self.save_plan(ident, params, scene)

            return refused or result(self.keep(method, document))

        if method in EXECUTES:
            asked, document = self.plans.pop(params["plan_id"])
            assert asked == method.replace("execute", "plan")

            return result(
                self.saved(document["plan"], scene)
                if method == EXECUTES[0]
                else self.discarded(document["plan"])
            )

        if "uid" not in params:
            return {
                "jsonrpc": "2.0",
                "id": ident,
                "error": {"code": -32602, "message": "'uid' is missing"},
            }

        uid = params["uid"]

        if refused := self.missing(ident, params, scene, uid):
            return refused

        shown = self.shown(uid, scene)

        if method == SHOW:
            return result({"version": 2, "draft": shown})

        if method == "mail.draft.discard.plan":
            plan = {"command": "mail draft discard", "draft": shown}

            return result(self.keep(method, {"version": 2, "plan": plan}))

        return self.send_plan(ident, shown, scene, result)

    # ------------------------------------------------------------------------
    def save_plan(
        self, ident: object, params: dict, scene: dict
    ) -> tuple[dict | None, dict]:
        uid = params.get("replaces")
        earlier = None

        if uid is not None:
            if refused := self.missing(ident, params, scene, uid):
                return refused, {}

            earlier = self.held[uid]

        bad = {
            name: places
            for name, places in stub_reply.unreadable_places(params).items()
            if places
        }

        if bad:
            return stub_reply.coded(
                ident,
                "recipient_unreadable",
                "an address given can't be read",
                **bad,
            ), {}

        answering = "answers" in params
        original = scene.get("reply", {}) if answering else {}
        base = earlier or draft(0)
        fields = {
            name: [
                stub_reply.person(piece)
                for piece in stub_reply.split(params[name])
            ]
            if name in params
            else original.get(name, [])
            if answering and name == "to"
            else base[name]
            for name in FIELDS
        }
        plan = {
            "command": "mail draft save",
            "changes": True,
            "folder": FOLDER,
            "from": {"name": "", "address": params["from"]}
            if "from" in params
            else base["from"],
            **fields,
            "subject": params.get(
                "subject", original.get("subject", base["subject"])
            ),
            "headers": [
                dict(zip(("name", "value"), each.split("=", 1), strict=True))
                for each in params["headers"]
            ]
            if "headers" in params
            else base["headers"],
            "body": params.get("text", base["body"]),
            "in_reply_to": "<41@shop.example>"
            if answering
            else base["in_reply_to"],
            "references": base["references"],
            "answers": {
                "folder": params.get("folder"),
                "uid": params["answers"],
                "uidvalidity": params.get("uidvalidity"),
            }
            if answering
            else base["answers"],
            "replaces": None
            if uid is None
            else {
                "uid": uid,
                "uidvalidity": self.validity(scene),
                "reason": None,
            },
            "lost": base["lost"],
            **scene.get("draft_save_plan", {}),
        }

        if not (
            plan["body"].strip()
            or plan["subject"]
            or any(plan[name] for name in FIELDS)
        ):
            return stub_reply.coded(
                ident, "draft_empty", "there is nothing to save"
            ), {}

        return None, {"version": 2, "plan": plan}

    # ------------------------------------------------------------------------
    def saved(self, plan: dict, scene: dict) -> dict:
        uid, self.next = self.next, self.next + 1
        self.held[uid] = draft(
            uid,
            **{
                name: copy.deepcopy(plan[name])
                for name in (
                    "from",
                    *FIELDS,
                    "subject",
                    "headers",
                    "body",
                    "in_reply_to",
                    "references",
                    "answers",
                )
            },
        )
        replaced = None

        if plan["replaces"] is not None:
            before = plan["replaces"]["uid"]
            reason = None
            held = self.held.get(before)

            if held is None:
                reason = "already_gone"

            elif held["lost"]["any"]:
                reason = "holds_more"

            elif not held["marked_as_draft"]:
                reason = "not_marked_as_draft"

            replaced = {
                "removed": reason is None,
                "reason": reason,
                "error": None,
                **scene.get("draft_replaced", {}),
            }

            if replaced["removed"] or replaced["reason"] == "already_gone":
                self.held.pop(before, None)

        self.note()

        return {
            "version": 2,
            "result": {
                "command": "mail draft save",
                "folder": FOLDER,
                "uid": uid,
                "uidvalidity": self.validity(scene),
                "replaced": replaced,
            },
        }

    # ------------------------------------------------------------------------
    def discarded(self, plan: dict) -> dict:
        self.held.pop(plan["draft"]["uid"], None)
        self.note()

        return {
            "version": 2,
            "result": {
                "command": "mail draft discard",
                "folder": FOLDER,
                "uid": plan["draft"]["uid"],
                "removed": True,
            },
        }

    # ------------------------------------------------------------------------
    def send_plan(
        self, ident: object, shown: dict, scene: dict, result: Callable
    ) -> dict:
        if not any(shown[name] for name in FIELDS):
            return stub_reply.coded(
                ident, "no_recipients", "the message goes to nobody"
            )

        choices = {
            each["address"].casefold(): {
                "configured": True,
                **each,
                "header": None,
            }
            for each in ((scene.get("account") or {}).get("sending") or {})[
                "addresses"
            ]
        }
        reason = None

        if shown["lost"]["any"]:
            reason = "holds_more"

        elif not shown["marked_as_draft"]:
            reason = "not_marked_as_draft"

        plan = {
            "command": "mail draft send",
            "changes": True,
            **shown,
            "from": stub_reply.sender_of(
                (shown["from"] or {}).get("address", ""), choices
            ),
            "copy": {"folder": "INBOX.Sent", "reason": None},
            "answered": {
                "reason": None if shown["answers"] else "original_unknown"
            },
            "draft": {"reason": reason},
            **scene.get("draft_send_plan", {}),
        }

        return result(
            self.keep("mail.draft.send.plan", {"version": 2, "plan": plan})
        )

    # ------------------------------------------------------------------------
    def sending(self, plan_id: str) -> dict:
        """The plan a send's execute carries out."""
        return self.plans.pop(plan_id)[1]

    # ------------------------------------------------------------------------
    def sent(self, plan: dict, answer: dict) -> None:
        """Take the draft away, where ``answer`` says that this did."""
        part = answer.get("result", {}).get("result", {}).get("draft", {})

        if part.get("removed") or part.get("reason") == "already_gone":
            self.held.pop(plan["uid"], None)

        self.note()

    # ------------------------------------------------------------------------
    def note(self) -> None:
        self.record(drafts=list(self.held.values()))
