"""Mail, for now: searching a folder, reading a message, and adding a
filter like it, through plan, decide, execute.

Each screen sits in the frame (:class:`.frame.Framed`), and its keys come
from :data:`.offer.COMMANDS` and pass the capability test (:class:`Gated`).
Every request goes to the API through the app's one client, and every
answer is laid out by :mod:`.render`.
"""

import contextlib
from typing import ClassVar

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import (
    DataTable,
    Input,
    Label,
    Select,
    Static,
)

from . import render
from .client import ApiError, ApiGone
from .fit import fill
from .frame import Framed, Gated
from .offer import (
    ADD,
    MESSAGE,
    PLAN,
    SEARCH,
    bindings,
    command,
    enter_binding,
)
from .text import block, one_line
from .themes import Toggle
from .wait import Stopped, Wait

__all__ = [
    "FILTER_VERSION",
    "AddScreen",
    "Gated",
    "MessageScreen",
    "PlanScreen",
    "SearchScreen",
    "like_filter",
]

# The filter document's format, as the API reads ``filter`` (mailctl's
# filter document, version 1). The TUI writes one for a search or a filter
# the user fills in; one the API hands back keeps its own version.
FILTER_VERSION = 1

# The headers the search and the add form take as fields, in the CLI's
# spelling of them.
SEARCH_HEADERS = ("From", "Subject")
FORM_HEADERS = ("From", "To", "Subject", "List-Id")

# The API's code for parameters it refuses (JSON-RPC's own), and how its
# refusal of a parameter it does not know begins (mailctl/api/server.py,
# ``Params.done``). Only that refusal, naming a ``like`` parameter, means
# an API from before ``like``; any other is a refusal to show.
INVALID_PARAMS = -32602
UNKNOWN_PARAMETERS = "unknown parameter(s) "
LIKE_PARAMETERS = ("like", "build_filter")


# ----------------------------------------------------------------------------
def criteria_document(terms: list[dict], match: str, compare: str) -> dict:
    return {
        "version": FILTER_VERSION,
        "criteria": {"match": match, "compare": compare, "terms": terms},
    }


# ############################################################################
# Searching a folder
# ############################################################################


class SearchField(Input):
    """A search field, whose Enter, which searches, the footer shows."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(SEARCH, "submit")]


class MessageList(DataTable):
    """The messages listed, whose Enter, which opens one, the footer
    shows."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *enter_binding(SEARCH, "select_cursor")
    ]

    # ------------------------------------------------------------------------
    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # Dimmed while the list waits on an answer: a message about to
        # open, or a listing about to replace it (#401, #514).
        if action == "select_cursor" and getattr(self.screen, "wait", None):
            return None

        return True


class SearchScreen(Framed):
    """Mail, for now: a folder's newest messages, or those whose From or
    Subject holds what is typed; Enter on one reads it."""

    SCREEN = SEARCH
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(SEARCH)]

    # The list's columns: the state keeps its width, up to a cap, so it is
    # on screen for every message; From and Subject share the rest (R19).
    HEADINGS = ("UID", "Received", "From", "Subject", "State")
    WEIGHTS = (0, 0, 2, 3, 0)
    CAPS = (None, None, None, None, 20)

    DEFAULT_CSS = """
    SearchScreen Horizontal {
        height: auto;
        padding: 0 1;
    }
    SearchScreen Horizontal > Label {
        width: auto;
        padding: 0 1 0 0;
    }
    SearchScreen Input {
        width: 1fr;
        margin-right: 1;
    }
    SearchScreen #messages {
        height: 1fr;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self) -> None:
        super().__init__()
        self.listing: dict = {}
        self.searched: dict | None = None
        self.opening_uid: int | None = None
        self.status_words = (
            "s goes to the search fields; Enter there lists the messages."
        )

    # ------------------------------------------------------------------------
    @property
    def opening(self) -> bool:
        """Whether a message is on its way to be opened."""
        return self.wait is not None and self.wait.call.method == "mail.view"

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        # Each field's label stays beside it once it has a value (R20).
        with Horizontal():
            yield Label("Folder")
            yield SearchField(placeholder="the default one", id="folder")

            for header in SEARCH_HEADERS:
                yield Label(f"{header} has")
                yield SearchField(id=f"search-{header.lower()}")

        yield MessageList(id="messages", cursor_type="row", zebra_stripes=True)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        self.lay_out()
        self.query_one("#messages", DataTable).focus()

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(self.lay_out)

    # ------------------------------------------------------------------------
    def lay_out(self) -> None:
        """The listing at the width there is, each cell cut to its column;
        Enter on a row shows the message whole."""
        fill(
            self.query_one("#messages", DataTable),
            self.HEADINGS,
            [
                (
                    str(item.get("uid")),
                    (
                        one_line(str(item.get("uid", ""))),
                        render.received(item.get("received")),
                        one_line(str(item.get("from") or "")),
                        one_line(str(item.get("subject") or "")),
                        render.message_marks(item),
                    ),
                )
                for item in self.listing.get("messages", [])
            ],
            self.WEIGHTS,
            self.CAPS,
        )

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()

        if not self.opening:
            self.search(self.params())

    # ------------------------------------------------------------------------
    def in_field(self) -> bool:
        return isinstance(self.focused, Input)

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        # While ``mail.view`` is on its way, a key would leave the screen
        # the message is about to be pushed over (#401); Escape stops the
        # wait instead (#502).
        if self.opening:
            return False

        if action == "back":
            return self.in_field()

        if action == "reload":
            return self.searched is not None

        return True

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if self.opening:
            return f"waiting for message {self.opening_uid}; Esc stops it."

        if action == "reload":
            return "nothing has been searched yet; s goes to the fields."

        if action == "back":
            return "this is the first screen of Mail; 1 to 4 go to a section."

        return None

    # ------------------------------------------------------------------------
    def action_find(self) -> None:
        self.query_one("#folder", Input).focus()

    # ------------------------------------------------------------------------
    def action_reload(self) -> None:
        if self.searched is not None:
            self.search(self.searched)

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """Leave the search field."""
        if self.in_field():
            self.query_one("#messages", DataTable).focus()
            self.refresh_bindings()

    # ------------------------------------------------------------------------
    def read_again(self) -> object:
        self.action_reload()

        return None

    # ------------------------------------------------------------------------
    def on_descendant_focus(self) -> None:
        # Escape's use follows the focus: it leaves a field, and nothing
        # else on this screen.
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def params(self) -> dict:
        folder = self.query_one("#folder", Input).value.strip()
        terms = [
            {"header": header, "value": value}
            for header in SEARCH_HEADERS
            if (
                value := self.query_one(
                    f"#search-{header.lower()}", Input
                ).value
            )
        ]
        params: dict = {}

        if folder:
            params["folder"] = folder

        if terms:
            params["filter"] = criteria_document(terms, "all", "contains")

        return params

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="search")
    async def search(self, params: dict) -> None:
        self.searched = params
        self.refresh_bindings()
        folder = params.get("folder")
        doing = (
            f"Searching {render.quoted(folder)}"
            if folder
            else "Searching the default folder"
        )

        try:
            listing = await self.ask("mail.search", params, doing=doing)

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(render.failure(exc))

            return

        self.show_listing(listing)

    # ------------------------------------------------------------------------
    def show_listing(self, listing: dict) -> None:
        """Lay out ``mail.search``'s document; the folder named is the one
        the API searched, which may be spelt otherwise than typed."""
        self.listing = listing
        messages = listing.get("messages", [])
        table = self.query_one("#messages", DataTable)
        table.move_cursor(row=0)
        self.lay_out()
        self.show_status(self.listing_words())

        if messages:
            table.focus()

    # ------------------------------------------------------------------------
    def listing_words(self) -> str:
        """The status line for the listing shown; an empty one names the
        next step (section 3.10)."""
        messages = self.listing.get("messages", [])
        folder = render.quoted(self.listing.get("folder", ""))

        if not messages and (self.searched or {}).get("filter"):
            return (
                f"Nothing in {folder} matches. Change the criteria, or s for "
                "another folder."
            )

        if not messages:
            return f"{folder} is empty. s opens another folder."

        if self.listing.get("more"):
            return (
                f"The {len(messages)} newest message(s) in {folder}; there "
                "may be more."
            )

        return f"{len(messages)} message(s) in {folder}."

    # ------------------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()

        if event.row_key.value is not None and self.wait is None:
            self.opening_uid = int(event.row_key.value)
            self.view(self.opening_uid)

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="view")
    async def view(self, uid: int) -> None:
        """Read one message from the folder the listing came from, pinned
        to the UIDVALIDITY the listing reported, so the API refuses it
        should the folder have been renumbered since."""
        folder = self.listing.get("folder")
        params: dict = {"uid": uid, "folder": folder}

        if self.listing.get("uidvalidity") is not None:
            params["uidvalidity"] = self.listing["uidvalidity"]

        try:
            document = await self.ask(
                "mail.view",
                params,
                doing=f"Opening message {uid} in {render.quoted(folder)}",
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            self.show_status(render.failure(exc))

            return

        self.show_status(self.listing_words())
        self.app.push_screen(MessageScreen(document))


# ############################################################################
# Reading a message
# ############################################################################


class MessageScreen(Framed):
    """One message's headers, attachments, and text, as ``mail.view``'s
    document has them; ``a`` adds a filter for mail like it."""

    SCREEN = MESSAGE
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(MESSAGE)]

    DEFAULT_CSS = """
    MessageScreen #message-status {
        padding: 0 1;
        color: $text-muted;
    }
    MessageScreen #headers {
        padding: 0 1;
        border-bottom: solid $primary;
    }
    MessageScreen #body {
        padding: 1 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, document: dict):
        super().__init__()
        self.message: dict = document.get("message", {})

    # ------------------------------------------------------------------------
    @property
    def asking(self) -> bool:
        """Whether the filter like this message is on its way."""
        return self.wait is not None

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        yield Static(self.heading(), id="message-status", markup=False)

        with VerticalScroll():
            yield Static(Text(self.headers()), id="headers", markup=False)
            yield Static(Text(self.body()), id="body", markup=False)

    # ------------------------------------------------------------------------
    def heading(self) -> Text:
        message = self.message

        return Text(
            f"Message {one_line(str(message.get('uid', '')))} in "
            f"{render.quoted(message.get('folder', ''))}"
            + (
                f", {state}"
                if (state := render.message_marks(message))
                else ""
            )
        )

    # ------------------------------------------------------------------------
    def headers(self) -> str:
        lines = [
            f"{one_line(str(item.get('name', '')))}: "
            f"{one_line(str(item.get('value', '')))}"
            for item in self.message.get("headers", [])
        ]

        for item in self.message.get("attachments", []):
            name = render.quoted(item.get("name") or "(no name)")
            lines.append(
                f"Attachment: {name}, "
                f"{one_line(str(item.get('content_type', '')))}, "
                f"{one_line(str(item.get('size', '')))} bytes"
            )

        return "\n".join(lines)

    # ------------------------------------------------------------------------
    def body(self) -> str:
        body = self.message.get("body")

        if not isinstance(body, str) or not body.strip():
            return "(no text)"

        note = (
            "(The text is taken from the message's HTML.)\n\n"
            if self.message.get("body_from_html")
            else ""
        )

        return note + block(body)

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        # While ``like`` is on its way, a key would ask again or leave the
        # screen the form is about to be pushed over (#381); Escape stops
        # the wait instead (#502).
        return not self.asking

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if self.asking:
            return "waiting for mailctl; Esc stops it."

        return None

    # ------------------------------------------------------------------------
    def action_add_like(self) -> None:
        self.add_like()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="like")
    async def add_like(self) -> None:
        try:
            document, note = await like_filter(self, self.message)

        except Stopped:
            return

        self.show_status("")
        self.app.push_screen(AddScreen(document=document, note=note))


# ----------------------------------------------------------------------------
async def like_filter(screen: Gated, message: dict) -> tuple[dict | None, str]:
    """The filter document for mail like ``message``, as the API derives
    it, and a line saying where the form's criteria came from; the wait
    shows on ``screen``, and stopping it raises ``Stopped``.

    The seam for ``--like``: which headers identify a message, and what
    of each one a filter matches, is the core's decision, never this
    client's, and the API offers it as ``mail.search`` with ``like`` and
    ``build_filter``. An older API refuses those parameters; then the form
    opens empty and says so, and nothing is worked out here in its place.
    """
    params: dict = {
        "folder": message.get("folder"),
        "like": {"uid": message.get("uid")},
        "build_filter": True,
    }

    if message.get("uidvalidity") is not None:
        params["like"]["uidvalidity"] = message["uidvalidity"]

    try:
        document = await screen.ask(
            "mail.search",
            params,
            doing="Reading what makes mail like this one",
        )

    except ApiError as exc:
        if predates_like(exc):
            return None, (
                "This mailctl cannot fill a filter in from a message yet, "
                "so the criteria are empty."
            )

        return None, render.failure(exc, again="a")

    except ApiGone as exc:
        return None, render.failure(exc)

    if not isinstance(document, dict) or not isinstance(
        document.get("criteria"), dict
    ):
        return None, "mailctl sent no filter for this message."

    return document, "Filled in from the message, as mailctl reads it."


# ----------------------------------------------------------------------------
def predates_like(exc: ApiError) -> bool:
    """Whether ``exc`` is an API from before ``like`` refusing it as a
    parameter it does not know, rather than refusing what was sent."""
    if exc.code != INVALID_PARAMS or not exc.message.startswith(
        UNKNOWN_PARAMETERS
    ):
        return False

    named = exc.message.removeprefix(UNKNOWN_PARAMETERS).split(", ")

    return any(name in LIKE_PARAMETERS for name in named)


# ############################################################################
# Adding a filter
# ############################################################################


class FormField(Input):
    """A field of the add form, whose Enter, which shows what would
    change, the footer shows."""

    BINDINGS: ClassVar[list[BindingType]] = [*enter_binding(ADD, "submit")]


class AddScreen(Framed):
    """The filter to add: its criteria, filled in from a message, and what
    it does, offering only the options the provider declares.

    Criteria the form has no field for are carried as the API sent them
    and shown, never dropped or re-worded.
    """

    SCREEN = ADD
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(ADD)]

    # Below this width a label goes above its field, so nothing scrolls
    # sideways (R19).
    NARROW = 70

    DEFAULT_CSS = """
    AddScreen VerticalScroll {
        padding: 0 1;
    }
    AddScreen #add-title {
        text-style: bold;
    }
    AddScreen .row {
        height: auto;
    }
    AddScreen .row > Label {
        width: 14;
        padding: 0 1 0 0;
    }
    AddScreen .row > Input, AddScreen .row > Select, AddScreen #carried {
        width: 1fr;
    }
    AddScreen.-narrow .row {
        layout: vertical;
    }
    AddScreen.-narrow .row > Label {
        width: 100%;
    }
    AddScreen .note {
        color: $text-muted;
    }
    AddScreen .part {
        text-style: bold;
    }
    AddScreen Toggle {
        margin-left: 13;
    }
    AddScreen.-narrow Toggle {
        margin-left: 0;
    }
    AddScreen #add-status {
        color: $warning;
        padding: 0 1;
    }
    """

    # ------------------------------------------------------------------------
    def __init__(self, document: dict | None, note: str):
        super().__init__()
        self.note = note
        self.version = (document or {}).get("version", FILTER_VERSION)
        given = dict((document or {}).get("criteria", {}))
        self.match = given.pop("match", "any")
        self.compare = given.pop("compare", "contains")
        self.fields, self.carried = split_terms(given.pop("terms", []))
        # Anything else the API put in the criteria goes back as it came.
        self.carried_rest = given

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        with VerticalScroll():
            yield Static("Add a filter", id="add-title", markup=False)
            yield Static(Text(self.note), classes="note", markup=False)
            yield from row(
                "Name",
                FormField(placeholder="made from the criteria", id="name"),
            )
            yield Static("When", classes="part", markup=False)
            yield from row(
                "Match",
                Select(
                    [("any of these", "any"), ("all of these", "all")],
                    value=self.match
                    if self.match in ("any", "all")
                    else "any",
                    allow_blank=False,
                    id="match",
                ),
            )
            yield from row(
                "Each value",
                Select(
                    [
                        ("is contained in the header", "contains"),
                        ("is the whole header", "is"),
                        ("is a pattern the header matches", "matches"),
                    ],
                    value=self.compare
                    if self.compare in ("contains", "is", "matches")
                    else "contains",
                    allow_blank=False,
                    id="compare",
                ),
            )

            for header in FORM_HEADERS:
                yield from row(
                    header,
                    FormField(
                        value=self.fields.get(header, ""),
                        id=f"term-{header.lower()}",
                    ),
                )

            if self.carried or self.carried_rest:
                yield from row(
                    "Also, as sent",
                    Static(
                        Text(self.carried_words()), id="carried", markup=False
                    ),
                )

            yield Static("Then", classes="part", markup=False)
            yield from self.compose_actions()

        yield Static("", id="add-status", markup=False)

    # ------------------------------------------------------------------------
    def on_mount(self) -> None:
        """Start where the user has something to give: the first criterion
        of an empty form, or what to do with mail like the message."""
        target = "#term-from" if not self.fields else "#move_to"
        found = self.query(target) or self.query("#name")
        found.first().focus(scroll_visible=False)
        self.narrow(self.size.width)

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        self.narrow(event.size.width)

    # ------------------------------------------------------------------------
    def narrow(self, width: int) -> None:
        """Labels above their fields below ``NARROW`` columns."""
        self.set_class(width < self.NARROW, "-narrow")

    # ------------------------------------------------------------------------
    def compose_actions(self) -> ComposeResult:
        """The options the provider declares, and no others."""
        if self.offers("move_to"):
            yield from row("Move it to", FormField(id="move_to"))

        for action in ("create_folder", "subscribe"):
            if self.offers(action):
                yield Toggle(
                    command(ADD, action).description,
                    value=action == "subscribe",
                    id=action,
                )

        for action in ("mark_read", "keep", "discard", "no_stop"):
            if self.offers(action):
                yield Toggle(command(ADD, action).description, id=action)

        if self.offers("placement"):
            yield from row(
                "Where it goes",
                Select(
                    [
                        ("first", "first"),
                        ("last", "last"),
                        ("before the filter", "before"),
                        ("after the filter", "after"),
                    ],
                    prompt="where mailctl puts it",
                    id="where",
                ),
            )
            yield from row(
                "The filter",
                Select(
                    [
                        (Text(one_line(name)), name)
                        for name in self.mailctl.filter_names
                    ],
                    prompt="for before or after",
                    id="anchor",
                ),
            )

    # ------------------------------------------------------------------------
    def carried_words(self) -> str:
        return render.criteria(
            {
                **self.carried_rest,
                "match": self.match,
                "compare": self.compare,
                "terms": self.carried,
            }
        )

    # ------------------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_plan()

    # ------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        self.clear_refusal()

    # ------------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        self.clear_refusal()

    # ------------------------------------------------------------------------
    def on_checkbox_changed(self, event: Toggle.Changed) -> None:
        self.clear_refusal()

    # ------------------------------------------------------------------------
    def clear_refusal(self) -> None:
        """A refusal shown on the form goes as soon as any field changes,
        since it was about what the form held then (R16)."""
        for widget in self.query("#add-status").results(Static):
            widget.update(Text(""))

    # ------------------------------------------------------------------------
    def action_plan(self) -> None:
        self.plan()

    # ------------------------------------------------------------------------
    def value(self, selector: str) -> object:
        """A form control's value, or None where it is not on the form."""
        found = self.query(selector)

        if not found:
            return None

        widget = found.first()

        if isinstance(widget, Select):
            return None if widget.value is Select.NULL else widget.value

        return getattr(widget, "value", None)

    # ------------------------------------------------------------------------
    def params(self) -> dict:
        """``filter.add.plan``'s parameters, from the form as it stands.

        Only what the user gave is sent; the API supplies every default
        and refuses what it will not take.
        """
        terms = [
            {"header": header, "value": value}
            for header in FORM_HEADERS
            if (value := str(self.value(f"#term-{header.lower()}") or ""))
        ] + self.carried
        criteria = {
            **self.carried_rest,
            "match": self.value("#match"),
            "compare": self.value("#compare"),
            "terms": terms,
        }
        actions: dict = {}

        if move_to := str(self.value("#move_to") or "").strip():
            actions["move_to"] = move_to

        if self.value("#mark_read"):
            actions["mark_read"] = True

        if self.value("#keep"):
            actions["keep"] = True

        if self.value("#discard"):
            actions["discard"] = True

        if self.value("#no_stop"):
            actions["stop"] = False

        params: dict = {
            "filter": {"version": self.version, "criteria": criteria},
            "actions": actions,
        }

        if name := str(self.value("#name") or "").strip():
            params["name"] = name

        if self.value("#create_folder"):
            params["create_folder"] = True

            # Showing the folder in webmail only shapes a folder this
            # change creates, so it is sent only beside create_folder.
            if self.value("#subscribe") is False:
                params["subscribe"] = False

        if where := self.value("#where"):
            params["placement"] = {"where": where}

            if where in ("before", "after") and self.value("#anchor"):
                params["placement"]["filter"] = self.value("#anchor")

        return params

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="plan")
    async def plan(self) -> None:
        status = self.query_one("#add-status", Static)
        status.update(Text(""))

        try:
            reply = await self.ask(
                "filter.add.plan",
                self.params(),
                doing="Working out what would change",
            )

        except Stopped:
            return

        except (ApiError, ApiGone) as exc:
            status.update(Text(render.failure(exc, again="Ctrl+S")))
            self.show_status("")

            return

        self.show_status("")
        self.app.push_screen(
            PlanScreen(
                str(reply.get("plan_id", "")), reply.get("document", {})
            )
        )


# ----------------------------------------------------------------------------
def row(label: str, widget) -> ComposeResult:
    """A form row: the label, then the field it names."""
    with Horizontal(classes="row"):
        yield Label(label)
        yield widget


# ----------------------------------------------------------------------------
def split_terms(terms: list) -> tuple[dict[str, str], list[dict]]:
    """A filter document's terms, split into the form's fields and the
    rest: the first term for each field's header goes in the field, and
    every other term, or one whose value would not show as it is, is
    carried unchanged."""
    fields: dict[str, str] = {}
    carried: list[dict] = []
    known = {header.lower(): header for header in FORM_HEADERS}

    for term in terms:
        header = known.get(str(term.get("header", "")).lower())
        value = term.get("value")

        if (
            header is None
            or header in fields
            or not isinstance(value, str)
            or one_line(value) != value
        ):
            carried.append(term)

        else:
            fields[header] = value

    return fields, carried


# ----------------------------------------------------------------------------
def section(ident: str, words: str) -> Static:
    """A part of the plan, kept off the screen where it has nothing to
    say, so the parts that do sit together."""
    return Static(
        Text(words), id=ident, markup=False, classes="" if words else "empty"
    )


# ############################################################################
# The plan, the decision, and the change
# ############################################################################


class PlanScreen(Framed):
    """What ``filter.add.plan`` says would change, and the decision.

    ``y`` carries the plan out with ``filter.add.execute`` and shows each
    step as it lands; cancelling discards it with ``plan.discard``, so the
    API holds no plan nobody will use.
    """

    SCREEN = PLAN
    SECTION = "mail"
    BINDINGS: ClassVar[list[BindingType]] = [*bindings(PLAN)]

    DEFAULT_CSS = """
    PlanScreen VerticalScroll {
        padding: 0 1;
    }
    PlanScreen #placement, PlanScreen #missing {
        color: $warning;
        margin-top: 1;
    }
    PlanScreen #diff {
        margin-top: 1;
        border: solid $primary;
        padding: 0 1;
    }
    PlanScreen #activation, PlanScreen #folder-plan {
        margin-top: 1;
    }
    PlanScreen #steps {
        height: auto;
        margin-top: 1;
        border-top: solid $success;
        display: none;
    }
    PlanScreen #steps.shown {
        display: block;
    }
    PlanScreen .empty {
        display: none;
    }
    PlanScreen #plan-status {
        padding: 0 1;
    }
    """

    # States, in the order a plan goes through them.
    WAITING, SAVING, SAVED, FAILED = "waiting", "saving", "saved", "failed"

    # ------------------------------------------------------------------------
    def __init__(self, plan_id: str, document: dict):
        super().__init__()
        self.plan_id = plan_id
        self.plan: dict = document.get("plan", {})
        self.state = self.WAITING
        self.steps: list[str] = []

    # ------------------------------------------------------------------------
    def compose_body(self) -> ComposeResult:
        plan = self.plan

        with VerticalScroll():
            yield Static(Text(self.summary()), id="summary", markup=False)
            yield section("placement", render.placement(plan.get("placement")))
            yield section(
                "folder-plan",
                "\n".join(render.folder_lines(plan.get("folder"))),
            )
            yield section(
                "missing",
                render.missing_extensions(plan.get("missing_extensions", [])),
            )
            yield Static(Text(self.diff()), id="diff", markup=False)
            yield section("activation", render.activation(plan))
            yield Static("", id="steps", markup=False)

        yield Static(Text(self.prompt()), id="plan-status", markup=False)

    # ------------------------------------------------------------------------
    def summary(self) -> str:
        plan = self.plan
        name = render.quoted(plan.get("filter", ""))

        return "\n".join(
            [
                f"Filter {name} in filter set "
                f"{render.quoted(plan.get('filterset', ''))}:",
                f"  when:  {render.criteria(plan.get('criteria', {}))}",
                f"  then:  {render.actions(plan.get('actions', {}))}",
            ]
        )

    # ------------------------------------------------------------------------
    def diff(self) -> str:
        """The change to the filter set, in its own language and shown as
        it is, with its control characters escaped."""
        diff = self.plan.get("diff")

        if not self.plan.get("changes") or not isinstance(diff, dict):
            return (
                "Nothing would change: the filter set already has this filter."
            )

        note = (
            "The filter set on the server is laid out otherwise than "
            "mailctl lays it out, so saving re-indents all of it. Only the "
            "filter's own change is shown.\n\n"
            if diff.get("reformats")
            else ""
        )
        text = str(diff.get("text", ""))

        return note + (block(text) if text.strip() else "(no change)")

    # ------------------------------------------------------------------------
    def prompt(self) -> str:
        if self.plan.get("changes"):
            return "Save it? y saves, Escape goes back and saves nothing."

        return "Escape goes back."

    # ------------------------------------------------------------------------
    def wanted(self, action: str) -> bool:
        if action == "save":
            return self.state == self.WAITING and bool(
                self.plan.get("changes")
            )

        if action == "back":
            return self.state != self.SAVING

        if action == "done":
            return self.state in (self.SAVED, self.FAILED)

        return True

    # ------------------------------------------------------------------------
    def set_state(self, state: str, words: str) -> None:
        self.state = state
        self.query_one("#plan-status", Static).update(Text(words))
        self.refresh_bindings()

    # ------------------------------------------------------------------------
    def action_save(self) -> None:
        self.set_state(self.SAVING, "Saving ... Esc stops it.")
        self.save()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="save")
    async def save(self) -> None:
        self.mailctl.event_sink = self.show_event

        try:
            result = await self.ask(
                "filter.add.execute",
                {"plan_id": self.plan_id},
                doing="Saving",
                write=True,
            )

        except Stopped:
            self.set_state(self.FAILED, "Stopping ...")

            return

        except (ApiError, ApiGone) as exc:
            self.set_state(
                self.FAILED,
                f"{render.failure(exc, again='y')}  Enter goes back.",
            )
            self.show_status("")

            return

        finally:
            self.mailctl.event_sink = None

        self.show_status("")
        self.finished(result)

    # ------------------------------------------------------------------------
    def finished(self, result: object) -> None:
        """What saving did, under the plan, and the way on."""
        for line in render.result_lines(
            result if isinstance(result, dict) else {}
        ):
            self.add_step(line)

        self.set_state(self.SAVED, "Saved. Enter goes back to the filters.")

    # ------------------------------------------------------------------------
    def stopped_answer(self, words: str) -> None:
        """A stopped save's answer, where the decision was asked for."""
        self.show_status(words)
        self.set_state(self.FAILED, f"{words}  Enter goes back.")

    # ------------------------------------------------------------------------
    def ran_anyway(self, wait: Wait, result: object) -> None:
        """Stopped too late: it saved, so say what it did, as a save that
        was not stopped does, after the words that say it ran."""
        for line in render.result_lines(
            result if isinstance(result, dict) else {}
        ):
            self.add_step(line)

        self.set_state(
            self.SAVED,
            "It had already started writing, so it finished. Saved. Enter "
            "goes back to the filters.",
        )

    # ------------------------------------------------------------------------
    def on_resize(self, event: events.Resize) -> None:
        """What a change did stays in view at the new size."""
        if self.steps:
            widget = self.query_one("#steps", Static)
            self.call_after_refresh(
                widget.scroll_visible, animate=False, top=True
            )

    # ------------------------------------------------------------------------
    def show_event(self, document: dict) -> None:
        self.add_step(render.event_line(document))

    # ------------------------------------------------------------------------
    def add_step(self, line: str) -> None:
        """One more line under the plan: a step as it lands, or what the
        change did once it has."""
        self.steps.append(line)
        widget = self.query_one("#steps", Static)
        widget.add_class("shown")
        widget.update(Text("\n".join(self.steps)))
        # What it did, the backup included, is shown without scrolling
        # (R19), however long the change above it.
        self.call_after_refresh(widget.scroll_visible, animate=False, top=True)

    # ------------------------------------------------------------------------
    def action_cancel(self) -> None:
        self.discard()

    # ------------------------------------------------------------------------
    @work(exclusive=True, group="save")
    async def discard(self) -> None:
        self.state = self.FAILED

        # A plan the API no longer holds needs no discarding.
        with contextlib.suppress(ApiError, ApiGone):
            await self.mailctl.client.request(
                "plan.discard", {"plan_id": self.plan_id}
            )

        self.dismiss()

    # ------------------------------------------------------------------------
    def why(self, action: str) -> str | None:
        if self.state == self.SAVING:
            return "the change is being saved."

        if action == "save" and self.state == self.WAITING:
            return "nothing would change, so there is nothing to save."

        if action == "done":
            return "nothing is saved yet; y saves, Escape goes back."

        return None

    # ------------------------------------------------------------------------
    def action_back(self) -> None:
        """Before a save, discard the plan; after one, or a refused one,
        leave as Enter does (R4)."""
        if self.state == self.WAITING:
            self.action_cancel()

        else:
            self.action_done()

    # ------------------------------------------------------------------------
    def action_done(self) -> None:
        if self.state == self.SAVED:
            self.app.call_later(self.mailctl.saved)

        else:
            self.dismiss()
