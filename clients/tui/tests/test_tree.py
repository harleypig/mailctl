"""Mail's folder tree of #584's second layer, against the stub API: the
inbox first, folders opened and closed by their ``+`` and ``-`` marks in
the one-column gutter, and the folder column widened and narrowed by key
and by dragging the line right of it.

The tree is read as it is drawn: the screen's characters, row by row.
"""

import pytest
from conftest import CAPABILITIES, LISTING, grab_twice, reach, settle
from mailctl_tui.frame import KeyMapScreen
from mailctl_tui.screens import MailScreen
from mailctl_tui.tree import FOLDER_WIDTH, Divider, FolderTree
from textual.events import MouseMove
from textual.widgets import Static

SMALL = (80, 24)
WIDE = (120, 40)


# ----------------------------------------------------------------------------
def folders(*names: str, prefix: str = "") -> dict:
    return {
        "version": 2,
        "delimiter": ".",
        "prefix": prefix,
        "folders": [{"name": name, "subscribed": True} for name in names],
    }


# ----------------------------------------------------------------------------
def drawn(app) -> list[str]:
    """The screen up now as characters, one line a row."""
    return [
        "".join(segment.text for segment in strip)
        for strip in app.screen._compositor.render_strips()
    ]


# ----------------------------------------------------------------------------
def tree_rows(app) -> list[str]:
    """The folder tree's rows as drawn, each to the end of its name."""
    tree = app.screen.query_one(FolderTree)
    region = tree.region
    lines = drawn(app)[region.y : region.y + len(tree.rows())]

    return [line[region.x : region.right].rstrip() for line in lines]


# ----------------------------------------------------------------------------
def place(app) -> str:
    return str(app.screen.query_one("#place", Static).render())


# ----------------------------------------------------------------------------
def status(app) -> str:
    return str(app.screen.query_one("#status", Static).render())


# ----------------------------------------------------------------------------
def note(app) -> str:
    """The tip row: what the user must see, as a key's answer (#584)."""
    return str(app.screen.query_one("Notice", Static).render())


# ----------------------------------------------------------------------------
async def ready(pilot, app) -> MailScreen:
    """Mail, its folders read and the default folder listed."""
    await reach(pilot, app, MailScreen)
    await settle(
        pilot,
        lambda: app.screen.folders_read and bool(app.screen.listing),
    )

    return app.screen


# ----------------------------------------------------------------------------
async def on_tree(pilot, app, name: str) -> FolderTree:
    """The tree focused, its cursor on ``name``."""
    tree = app.screen.query_one(FolderTree)
    tree.focus()
    tree.point_at(name)
    await pilot.pause()

    assert tree.cursor_node is not None and tree.cursor_node.data == name

    return tree


# ############################################################################
# Order and marks
# ############################################################################


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("no_color", [False, True])
async def test_the_inbox_is_first_and_the_rest_sorted_in_any_case(
    scene, monkeypatch, no_color
):
    """Checks 1, 3, 4. Break: sort the names as they are spelt, which put
    INBOX third and aardvark last, or open Lists at the start, and this
    goes red. Under NO_COLOR the marks are the same characters."""
    if no_color:
        monkeypatch.setenv("NO_COLOR", "1")

    scene.flow(
        folders=folders(
            "Archive",
            "Drafts",
            "INBOX",
            "Junk",
            "Lists",
            "Lists.GitHub",
            "aardvark",
        )
    )
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        assert tree_rows(app) == [
            " INBOX",
            " aardvark",
            " Archive",
            " Drafts",
            " Junk",
            "+Lists",
        ]

        await on_tree(pilot, app, "Lists")
        await pilot.press("space")
        await pilot.pause()

        # A level-1 folder's mark is in the second column, its name from
        # the third.
        assert tree_rows(app)[-2:] == ["-Lists", "  GitHub"]


# ----------------------------------------------------------------------------
async def test_a_folder_name_is_never_read_as_markup(scene):
    """Break: give the name to Textual's tree as a plain string."""
    scene.flow(folders=folders("INBOX", "[/x]y", "[Gmail] x"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)
        assert tree_rows(app) == [" INBOX", " [/x]y", " [Gmail] x"]


# ----------------------------------------------------------------------------
async def test_an_inbox_spelt_in_lower_case_is_still_first(scene):
    """Check 2. Break: match INBOX by its capitals and this goes red."""
    scene.flow(folders=folders("Archive", "inbox", "Zed"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        assert tree_rows(app) == [" inbox", " Archive", " Zed"]


# ----------------------------------------------------------------------------
async def test_folders_kept_inside_the_inbox_are_shown_at_the_top(scene):
    """Check 9: on a server whose prefix is ``INBOX.``, the inbox has no
    mark and its folders are drawn beside it without the prefix; the
    status line names the full folder. Break: nest them under the inbox
    and this goes red."""
    scene.flow(
        folders=folders(
            "INBOX",
            "INBOX.Sent",
            "INBOX.Lists",
            "INBOX.Lists.GitHub",
            prefix="INBOX.",
        )
    )
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        assert tree_rows(app) == [" INBOX", "+Lists", " Sent"]

        await on_tree(pilot, app, "INBOX.Lists")

        assert place(app).startswith("INBOX.Lists")

        await pilot.press("space")
        await pilot.pause()

        assert tree_rows(app) == [" INBOX", "-Lists", "  GitHub", " Sent"]


# ############################################################################
# Opening and closing
# ############################################################################


# ----------------------------------------------------------------------------
async def test_the_keys_open_and_close_a_folder_and_move_in_and_out(scene):
    """Check 5 (Space, +, -, Right, Left). Break: leave the tree's rows as
    Textual's leaves, which Space does nothing to, and this goes red."""
    scene.flow(folders=folders("INBOX", "Work", "Work.Clients", "Work.Old"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, "Work")

        assert "+Work" in tree_rows(app)

        await pilot.press("space")
        await pilot.pause()

        assert "-Work" in tree_rows(app)

        await pilot.press("space")
        await pilot.pause()

        assert "+Work" in tree_rows(app)

        await pilot.press("plus")
        await pilot.pause()

        assert "-Work" in tree_rows(app)

        await pilot.press("minus")
        await pilot.pause()

        assert "+Work" in tree_rows(app)

        await pilot.press("right")
        await pilot.pause()

        assert "-Work" in tree_rows(app)

        await pilot.press("right")
        await pilot.pause()

        assert tree.cursor_node is not None
        assert tree.cursor_node.data == "Work.Clients"

        await pilot.press("left")
        await pilot.pause()

        assert tree.cursor_node.data == "Work"

        await pilot.press("left")
        await pilot.pause()

        assert "+Work" in tree_rows(app)

        # Space on a folder with none inside it says so.
        tree.point_at("INBOX")
        await pilot.press("space")
        await pilot.pause()

        assert note(app) == "INBOX has no folders inside it."


# ----------------------------------------------------------------------------
async def test_enter_on_a_parent_lists_it_and_leaves_it_as_it_was(scene):
    """Check 6. Break: open or close the folder as Enter lists it, as
    Textual's auto_expand would on a node it can expand, and this goes
    red."""
    scene.flow(folders=folders("INBOX", "Work", "Work.Clients"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)
        await on_tree(pilot, app, "Work")
        await pilot.press("enter")
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)

        assert scene.params("mail.search")[-1] == {"folder": "Work"}
        assert "+Work" in tree_rows(app)


# ----------------------------------------------------------------------------
async def test_a_click_on_a_mark_toggles_and_on_a_name_opens(scene):
    """Check 7. Break: hand the click on the mark to Textual's own
    handler, which moves the cursor and lists the folder, and this goes
    red."""
    scene.flow(folders=folders("INBOX", "Work", "Work.Clients"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, "INBOX")
        row = tree_rows(app).index("+Work")
        await pilot.click(tree, offset=(0, row))
        await pilot.pause()

        assert "-Work" in tree_rows(app)
        assert tree.cursor_node is not None
        assert tree.cursor_node.data == "INBOX"
        assert len(scene.params("mail.search")) == 1

        await pilot.click(tree, offset=(3, row))
        await settle(pilot, lambda: len(scene.params("mail.search")) == 2)

        assert scene.params("mail.search")[-1] == {"folder": "Work"}
        assert "-Work" in tree_rows(app)


# ----------------------------------------------------------------------------
async def test_a_parent_the_server_does_not_list_holds_folders(scene):
    """Check 8. Break: send its name to mail.search and this goes red."""
    scene.flow(folders=folders("INBOX", "Lists.GitHub"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        assert tree_rows(app) == [" INBOX", "+Lists/"]

        await on_tree(pilot, app, "Lists")
        await pilot.press("enter")
        await pilot.pause(0.2)

        assert tree_rows(app) == [" INBOX", "-Lists/", "  GitHub"]
        assert len(scene.params("mail.search")) == 1
        assert note(app) == "Lists holds folders, not mail."


# ----------------------------------------------------------------------------
async def test_the_folder_listed_shows_through_a_closed_parent(scene):
    """Checks 10 and 11: at the start only the folder listed has its
    parents open; closed, the parent is drawn bold in its place, and the
    cursor on the folder moves to it. Break: open every parent at the
    start, or forget the cursor's folder as it is hidden, and this goes
    red."""
    scene.flow(folders=folders("INBOX", "INBOX.Lists", "Work", "Work.Clients"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        # The stub lists INBOX.Lists.
        assert tree_rows(app) == ["-INBOX", "  Lists", "+Work"]

        tree = await on_tree(pilot, app, "INBOX.Lists")
        await pilot.press("left", "left")
        await pilot.pause()

        assert tree_rows(app) == ["+INBOX", "+Work"]
        assert tree.cursor_node is not None
        assert tree.cursor_node.data == "INBOX"

        # The cursor off it, so its own style is not what is read.
        tree.point_at("Work")
        await pilot.pause()
        strip = app.screen._compositor.render_strips()[tree.region.y]
        bold = {
            segment.text.strip()
            for segment in strip
            if segment.style and segment.style.bold and segment.text.strip()
        }

        assert any("INBOX" in words for words in bold), bold

        # Open for the run: another section and back leaves it as it was.
        tree.point_at("Work")
        await pilot.press("space", "2", "1")
        await reach(pilot, app, MailScreen)
        await pilot.pause()

        assert "Work" in app.open_folders
        assert tree_rows(app) == ["+INBOX", "-Work", "  Clients"]


# ############################################################################
# The folder column's width
# ############################################################################


# ----------------------------------------------------------------------------
async def shown_small(pilot, app) -> MailScreen:
    """Mail at 80x24, the tree shown as it starts, the list focused."""
    mail = await ready(pilot, app)
    mail.query_one("#messages").focus()
    await pilot.pause()

    return mail


# ----------------------------------------------------------------------------
async def test_the_tree_starts_shown_at_80_columns(scene):
    """The operator's answer to the designer's Q4: shown at the start at
    every width. Break: hide it below 100 columns, as before, and this
    goes red."""
    scene.flow(folders=folders("INBOX", "Archive"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)

        assert not mail.has_class("-tree-hidden")
        assert width(app) == FOLDER_WIDTH
        assert tree_rows(app) == [" INBOX", " Archive"]
        assert drawn(app)[1][FOLDER_WIDTH] == "│"


# ----------------------------------------------------------------------------
def width(app) -> int:
    return app.screen.query_one("#folder-pane").region.width


# ----------------------------------------------------------------------------
async def test_keys_widen_narrow_and_reset_the_folder_column(scene):
    """Checks 12 and 13. Break: let ``>`` pass the panes' 40 columns, or
    ``<`` below 6, and this goes red."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)

        assert width(app) == FOLDER_WIDTH

        await pilot.press(">", ">", ">", ">")
        await settle(pilot, lambda: width(app) == 14)

        assert note(app) == "Folder column: 14 wide."
        # The divider is right of the tree.
        assert app.screen.query_one(Divider).region.x == 14

        await pilot.press("=")
        await settle(pilot, lambda: width(app) == 10)

        assert note(app) == "Folder column: back to 10."

        await pilot.press(*["<"] * 6)
        await settle(pilot, lambda: width(app) == 6)

        assert note(app) == "Folder column: 6 is the narrowest."

        await pilot.press(*[">"] * 40)
        await settle(pilot, lambda: width(app) == 39)

        assert note(app) == "Folder column: 39 is the widest at this size."


# ----------------------------------------------------------------------------
async def test_a_wide_column_shows_a_long_name_whole(scene):
    """Break: cut the names when they are added, not when they are drawn,
    and the name stays cut however wide the column is."""
    scene.flow(folders=folders("INBOX", "A very long folder name"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)

        assert tree_rows(app)[1] == " A very l…"

        await pilot.press(*[">"] * 20)
        await settle(pilot, lambda: width(app) == 30)
        await pilot.pause()

        assert tree_rows(app)[1] == " A very long folder name"


# ----------------------------------------------------------------------------
async def test_a_drag_on_the_divider_sets_the_width(scene):
    """Check 14, but for its state file, which is not built: a press on
    the divider, a move six columns right and a release make the tree 16
    wide, and no text is selected on the way. Break: let a press on the
    divider start a selection, or resize on a move without a press, and
    this goes red."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await shown_small(pilot, app)
        await pilot.hover(None, offset=(16, 5))
        await pilot.pause()

        assert width(app) == 10

        await pilot.mouse_down(None, offset=(10, 5))
        # A terminal reports the button held on a move; Pilot's hover
        # reports none, which the divider must not care about.
        await pilot._post_mouse_events([MouseMove], offset=(16, 5), button=1)
        await pilot.pause()

        assert width(app) == 16
        assert note(app) == "Folder column: 16 wide."
        assert not mail.selections

        await pilot.mouse_up(None, offset=(16, 5))
        await pilot.pause()

        assert width(app) == 16
        assert app.folder_width == 16
        assert app.mouse_captured is None


# ----------------------------------------------------------------------------
async def test_escape_during_a_drag_puts_the_width_back(scene):
    """Check 15. Break: let Escape go to Back alone and this goes red."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await pilot.mouse_down(None, offset=(10, 5))
        await pilot.hover(None, offset=(20, 5))
        await settle(pilot, lambda: width(app) == 20)
        await pilot.press("escape")
        await settle(pilot, lambda: width(app) == 10)

        assert app.mouse_captured is None
        assert app.screen.drag_from is None


# ----------------------------------------------------------------------------
async def test_escape_during_a_drag_leaves_a_message_opening(scene):
    """Escape calls off the drag, not the message on its way; once the
    drag is over it stops that (#705). Break: offer Stop while a drag is
    on, and the column stays where it was dragged."""
    scene.flow(folders=folders("INBOX"), hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await shown_small(pilot, app)
        await settle(pilot, lambda: mail.opening)
        await pilot.mouse_down(None, offset=(10, 5))
        await pilot.hover(None, offset=(20, 5))
        await settle(pilot, lambda: width(app) == 20)
        await settle(
            pilot, lambda: status(app).endswith("Esc undoes the drag")
        )
        await pilot.press("escape")
        await settle(pilot, lambda: width(app) == 10)
        await settle(pilot, lambda: status(app).endswith("Esc stops it"))

        assert app.mouse_captured is None
        assert mail.drag_from is None
        assert mail.opening

        await pilot.press("escape")
        await settle(pilot, lambda: not mail.opening)


# ----------------------------------------------------------------------------
async def test_a_popup_ends_a_drag(scene):
    """A popup takes the mouse, so the drag is over where it stood, and the
    next Escape stops the message opening (#705). Break: drop the divider's
    ``on_mouse_release``, and Escape puts the width back instead."""
    scene.flow(folders=folders("INBOX"), hold="mail.view")
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await shown_small(pilot, app)
        await settle(pilot, lambda: mail.opening)
        await pilot.mouse_down(None, offset=(10, 5))
        await pilot.hover(None, offset=(20, 5))
        await settle(pilot, lambda: width(app) == 20)
        await pilot.press("question_mark")
        await reach(pilot, app, KeyMapScreen)
        await pilot.mouse_up(None, offset=(20, 5))
        await pilot.press("escape")
        await settle(pilot, lambda: app.screen is mail)

        assert mail.drag_from is None
        assert not mail.query_one(Divider).dragging
        assert mail.opening

        await pilot.press("escape")
        await settle(pilot, lambda: not mail.opening)

        assert width(app) == 20


# ----------------------------------------------------------------------------
async def test_a_quick_second_grab_drags_the_divider(scene):
    """Letting go sends the line a release of the mouse that comes after a
    press already queued; it is the first drag's, and does not end the
    second (#705). Break: end the drag on a release while the line has the
    mouse."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await shown_small(pilot, app)
        grab_twice(app, 10, 5)
        await pilot.pause()

        assert mail.query_one(Divider).dragging

        await pilot.hover(None, offset=(20, 5))
        await settle(pilot, lambda: width(app) == 20)
        await pilot.mouse_up(None, offset=(20, 5))
        await settle(pilot, lambda: mail.drag_from is None)

        assert width(app) == 20
        assert app.mouse_captured is None


# ----------------------------------------------------------------------------
async def test_a_double_click_on_the_divider_resets_the_width(scene):
    """Check 16. Break: drop the divider's chained click and this goes
    red."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await pilot.press(">", ">")
        await settle(pilot, lambda: width(app) == 12)
        await pilot.double_click(Divider, offset=(0, 3))
        await settle(pilot, lambda: width(app) == 10)

        assert note(app) == "Folder column: back to 10."


# ----------------------------------------------------------------------------
async def test_the_divider_is_heavy_under_the_pointer(scene):
    """Check 17. Break: draw it one way only and this goes red."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)

        assert drawn(app)[5][10] == "│"

        await pilot.hover(Divider, offset=(0, 4))
        await pilot.pause()

        assert drawn(app)[5][10] == "┃"

        await pilot.hover(None, offset=(40, 5))
        await pilot.pause()

        assert drawn(app)[5][10] == "│"


# ----------------------------------------------------------------------------
async def test_the_width_chosen_comes_back_as_the_terminal_grows(scene):
    """Check 18. Break: keep the clamped width as the one chosen and the
    column stays 19 once the terminal is wide again."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=WIDE) as pilot:
        await ready(pilot, app)
        await pilot.press(*[">"] * 20)
        await settle(pilot, lambda: width(app) == 30)
        await pilot.resize_terminal(60, 24)
        await settle(pilot, lambda: width(app) == 19)
        await pilot.resize_terminal(*WIDE)
        await settle(pilot, lambda: width(app) == 30)


# ----------------------------------------------------------------------------
async def test_with_the_tree_hidden_the_strip_shows_no_plus(scene):
    """Check 19. Break: keep the strip's ``+``, which now marks a closed
    folder, and this goes red."""
    scene.flow(folders=folders("INBOX"))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await ready(pilot, app)
        await pilot.press("t")
        await settle(pilot, lambda: mail.has_class("-tree-hidden"))

        assert drawn(app)[1][0] == "›"  # noqa: RUF001
        assert "+" not in drawn(app)[1]

        await pilot.press(">")
        await pilot.pause()

        assert width(app) == 0
        assert note(app).endswith("the folder tree is hidden; t shows it.")


# ############################################################################
# How many messages each folder holds
# ############################################################################


# ----------------------------------------------------------------------------
def counted_folders() -> dict:
    """Lists holds 40 messages of its own, and its folders far more, so
    a sum over them would read 951; Archive is empty, and Junk has no
    count."""
    document = folders(
        "INBOX",
        "INBOX.Archive",
        "INBOX.Junk",
        "INBOX.Lists",
        "INBOX.Lists.GitHub",
        "INBOX.Lists.Python",
        prefix="INBOX.",
    )
    counts = {
        "INBOX": (120, 3),
        "INBOX.Archive": (0, 0),
        "INBOX.Lists": (40, 5),
        "INBOX.Lists.GitHub": (900, 7),
        "INBOX.Lists.Python": (11, 2),
    }

    for item in document["folders"]:
        messages, unseen = counts.get(item["name"], (None, None))
        item.update(messages=messages, unseen=unseen, size=None)

    return document


# ----------------------------------------------------------------------------
async def at_width(pilot, app, wanted: int) -> None:
    """The folder column ``wanted`` wide, by key."""
    key = ">" if wanted > width(app) else "<"
    await pilot.press(*[key] * abs(wanted - width(app)))
    await settle(pilot, lambda: width(app) == wanted)


# ----------------------------------------------------------------------------
async def test_a_wide_column_shows_how_many_each_folder_holds(scene):
    """The operator: the total only, none where it is 0. Lined up; Junk,
    given none, shows none. Asked of the API with ``counts``. Break: read
    the folders without ``counts``, show the unread, or show a 0, and
    this goes red."""
    scene.flow(folders=counted_folders())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await at_width(pilot, app, 20)

        assert scene.params("folder.list")[0] == {"counts": True}
        assert tree_rows(app) == [
            " INBOX" + " " * 11 + "120",
            " Archive",
            " Junk",
            "+Lists" + " " * 12 + "40",
        ]
        assert "in the folder" not in status(app)


# ----------------------------------------------------------------------------
async def test_a_parent_shows_its_own_count_never_its_folders(scene):
    """The operator: folder1 shows the mail in folder1 only, open or
    closed. Break: add the folders' counts into their parent's and
    Lists reads 951."""
    scene.flow(folders=counted_folders())
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await at_width(pilot, app, 20)
        await on_tree(pilot, app, "INBOX.Lists")
        await pilot.press("space")
        await pilot.pause()

        assert tree_rows(app) == [
            " INBOX" + " " * 11 + "120",
            " Archive",
            " Junk",
            "-Lists" + " " * 12 + "40",
            "  GitHub" + " " * 9 + "900",
            "  Python" + " " * 10 + "11",
        ]


# ----------------------------------------------------------------------------
async def test_too_narrow_for_the_count_the_status_line_has_it(scene):
    """At 6 columns, no count beside Lists, and the status line says how
    many the open folder holds, since the line's start counts only the 2
    listed. Break: drop the status line's count and this goes red."""
    scene.flow(folders=counted_folders(), listing={**LISTING, "more": True})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await at_width(pilot, app, 6)

        assert tree_rows(app) == [" INBOX", " Arch…", " Junk", "+Lists"]
        # The width's note stands until the next key.
        assert app.screen.steady_words.startswith("40 messages in the folder.")
        await pilot.press("escape")
        await settle(pilot, lambda: "40 messages" in status(app))
        assert status(app).startswith("40 messages in the folder.")

        await at_width(pilot, app, 20)
        await pilot.press("k")
        await settle(pilot, lambda: "in the folder" not in status(app))


# ----------------------------------------------------------------------------
async def test_with_the_tree_hidden_the_status_line_has_it(scene):
    """The column collapsed: the open folder's count on the status line,
    gone again once the tree is back. Break: say the count only for a
    narrow column, never a hidden one, and this goes red."""
    scene.flow(folders=counted_folders(), listing={**LISTING, "more": True})
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await pilot.press("t")
        await pilot.press("escape")
        await settle(pilot, lambda: "40 messages" in status(app))

        assert status(app).startswith("40 messages in the folder.")

        await pilot.press("t")
        await pilot.press("escape")
        await settle(pilot, lambda: "in the folder" not in status(app))


# ----------------------------------------------------------------------------
async def test_a_folder_with_no_count_says_none_on_the_status_line(scene):
    """No counts given anywhere: the tree shows names only and the status
    line says nothing of counts, never zeros. Break: say 0 messages."""
    scene.flow(folders=folders("INBOX", "INBOX.Lists", prefix="INBOX."))
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await pilot.press("t")
        await pilot.press("j")
        await pilot.pause(0.2)

        assert "message" not in status(app)


# ----------------------------------------------------------------------------
async def test_counts_refused_the_folders_are_read_without(scene):
    """A server that cannot count every folder in one request refuses
    ``counts``: the folders are read again without, and the tree shows
    names. Break: show the refusal instead, and the tree stays empty."""
    scene.flow(
        folders=counted_folders(),
        refuse="folder.list",
        refusal_code="server_capability_missing",
        refusal_message="the mail server does not advertise LIST-STATUS",
        refuse_until=1,
    )
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)

        assert [p.get("counts") for p in scene.params("folder.list")] == [
            True,
            None,
        ]
        assert tree_rows(app) == [" INBOX", " Archive", " Junk", "+Lists"]


# ----------------------------------------------------------------------------
async def test_a_dimmed_key_in_a_drag_says_what_escape_does_then(scene):
    """Item 147 of #591: Delete while a reload waits, during a drag and
    after it. Break: name Stop whatever Escape would do."""
    scene.flow(folders=folders("INBOX"), hold="mail.search", hold_from=2)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        await shown_small(pilot, app)
        await pilot.press("ctrl+r")
        await settle(pilot, lambda: scene.seen().get("held") == "mail.search")
        await pilot.mouse_down(None, offset=(10, 5))
        await pilot.hover(None, offset=(20, 5))
        await settle(pilot, lambda: width(app) == 20)
        await pilot.press("delete")
        await settle(
            pilot,
            lambda: (
                note(app)
                == "Delete: waiting for mailctl; Esc undoes the drag."
            ),
        )
        await pilot.press("escape")
        await settle(pilot, lambda: width(app) == 10)
        await pilot.press("delete")
        await settle(
            pilot,
            lambda: note(app) == "Delete: waiting for mailctl; Esc stops it.",
        )


# ############################################################################
# With the focus in the tree, the line is about the highlighted folder (#529)
# ############################################################################

NEWEST = "The newest messages only; there may be more."


# ----------------------------------------------------------------------------
def two_folders(scene, **changes) -> None:
    """INBOX.Lists open, with more than is listed, beside Trash and a
    folder that holds only folders."""
    document = folders("INBOX", "INBOX.Lists", "Trash", "Work.Old")
    document["folders"][2]["role"] = "trash"
    scene.flow(
        folders=document,
        listing={**LISTING, "more": True},
        capabilities={**CAPABILITIES, "mark": True},
        **changes,
    )


# ----------------------------------------------------------------------------
def bottom(app) -> str:
    """The status line, as drawn."""
    return drawn(app)[-1].strip()


# ----------------------------------------------------------------------------
async def on_open_folder(pilot, app) -> MailScreen:
    """Mail at rest, the tree shown whatever the size."""
    mail = await ready(pilot, app)
    await settle(pilot, lambda: bool(mail.message) and not mail.busy)

    if not mail.tree_shown:
        await pilot.press("t")
        await settle(pilot, lambda: mail.tree_shown)

    return mail


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(60, 20), SMALL])
async def test_529_3_1_the_line_is_about_the_highlighted_folder(scene, size):
    """Ruling 3, check 1. Break: leave the list's words beside another
    folder's name, or change them only as the focus moves."""
    two_folders(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_open_folder(pilot, app)

        await on_tree(pilot, app, "Trash")
        await settle(pilot, lambda: bottom(app) == "Trash  Enter opens it.")

        await on_tree(pilot, app, "Work")
        await settle(pilot, lambda: bottom(app) == "Work  Holds only folders.")

        mail.query_one(FolderTree).reveal("INBOX.Lists")
        await settle(pilot, lambda: NEWEST[:20] in bottom(app))

        assert bottom(app).startswith("INBOX.Lists  (open)")

        await on_tree(pilot, app, "Trash")
        await settle(pilot, lambda: bottom(app) == "Trash  Enter opens it.")
        await pilot.press("tab")
        await settle(pilot, lambda: mail.pane_with_focus() == "list-pane")
        await settle(pilot, lambda: NEWEST[:20] in bottom(app))

        assert bottom(app).startswith("INBOX.Lists  1 of 2")


# ----------------------------------------------------------------------------
async def test_529_3_1_a_note_is_left_standing(scene):
    """Ruling 3. Break: let the highlight's words take the tip row."""
    two_folders(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await on_open_folder(pilot, app)
        await on_tree(pilot, app, "Trash")
        mail.show_status("Something happened.")
        mail.query_one(FolderTree).point_at("Work")
        await settle(pilot, lambda: "Holds only folders." in bottom(app))

        assert note(app) == "Something happened."


ON_A_MESSAGE = "it acts on a message; Tab goes to the list."
ON_THE_LIST = "it acts on the list; Tab goes there."


# ----------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(60, 20), SMALL])
@pytest.mark.parametrize("folder", ["Trash", "INBOX.Lists"])
async def test_529_3_2_the_message_keys_wait_for_the_list(scene, folder, size):
    """Ruling 3, check 2. Break: let one of them act on the list from the
    tree, on the open folder or on another."""
    two_folders(scene)
    app = scene.app()

    async with app.run_test(size=size) as pilot:
        mail = await on_open_folder(pilot, app)
        mail.query_one(FolderTree).reveal(folder)
        await on_tree(pilot, app, folder)
        asked = list(scene.seen()["methods"])

        for key, name, reason in (
            ("X", "X", ON_THE_LIST),
            ("M", "M", ON_THE_LIST),
            ("D", "D", ON_A_MESSAGE),
            ("m", "m", ON_A_MESSAGE),
            ("delete", "Delete", ON_A_MESSAGE),
            ("U", "U", ON_A_MESSAGE),
            ("f", "f", ON_A_MESSAGE),
        ):
            await pilot.press(key)
            await settle(
                pilot,
                lambda n=name, r=reason: (
                    note(app).startswith(n) and note(app).endswith(r)
                ),
            )

            assert app.screen is mail
            assert len(note(app)) <= size[0] - 2
            assert len(f"{name}: {reason}") <= 58

        assert scene.seen()["methods"] == asked


# ----------------------------------------------------------------------------
async def test_529_3_3_from_the_list_the_question_names_the_open_folder(scene):
    """Ruling 3, check 3. Break: hold the keys back from the list too."""
    two_folders(scene)
    app = scene.app()

    async with app.run_test(size=SMALL) as pilot:
        mail = await on_open_folder(pilot, app)
        await on_tree(pilot, app, "Trash")
        await pilot.press("tab")
        await settle(pilot, lambda: mail.pane_with_focus() == "list-pane")
        await pilot.press("X")
        await settle(pilot, lambda: app.screen is not mail)
        await settle(
            pilot, lambda: "INBOX.Lists" in " ".join(drawn(app)[4:-2])
        )
