"""The themes the TUI offers, and how a field, a toggle and the cursor read
in each.

Three themes (D16): ``terminal``, the default, draws every word in the
terminal's own foreground on its own background, and the cursor row in
those two swapped, so its contrast is the terminal's own; ``dark`` and
``light`` are the app's, each with text at 4.5:1 or better, the cursor
row included, and the focus border at 3:1 or better (D15, R20). Under
``NO_COLOR`` the terminal theme is in force whatever was chosen: its
states are drawn by reverse, bold and underline, which survive the loss of
colour, where the app's themes draw the cursor by its colours alone.

State is never told by colour alone in any of them: a focused field's
sides are doubled, a toggle reads ``[x]`` or ``[ ]`` (:class:`Toggle`), and
one of a set of choices ``(•)`` or ``( )`` (:class:`Radio`).
"""

from textual.content import Content
from textual.theme import Theme
from textual.widgets import Checkbox, RadioButton

__all__ = [
    "CSS",
    "DEFAULT",
    "NAMES",
    "THEMES",
    "Radio",
    "Toggle",
    "theme_name",
]

# The theme a user chooses, as the preferences keep it, and in words.
NAMES = {
    "terminal": "the terminal's colours",
    "dark": "dark",
    "light": "light",
}
DEFAULT = "terminal"

# The cursor, the input cursor and the key letters, drawn by text style
# alone in the terminal's colours: a terminal that cannot be measured is
# never relied on for a contrast, so every word is its own foreground on
# its own background, or the two swapped.
TERMINAL = Theme(
    name="mailctl-terminal",
    ansi=True,
    primary="ansi_default",
    secondary="ansi_default",
    warning="ansi_default",
    error="ansi_default",
    success="ansi_default",
    accent="ansi_default",
    foreground="ansi_default",
    background="ansi_default",
    surface="ansi_default",
    panel="ansi_default",
    boost="ansi_default",
    dark=True,
    variables={
        "ansi-background": "ansi_default",
        "ansi-foreground": "ansi_default",
        "text-muted": "ansi_default",
        "text-disabled": "ansi_default",
        "foreground-muted": "ansi_default",
        "text-warning": "ansi_default",
        "text-error": "ansi_default",
        "border": "ansi_default",
        "border-blurred": "ansi_bright_black",
        "block-cursor-foreground": "ansi_default",
        "block-cursor-background": "ansi_default",
        "block-cursor-text-style": "reverse bold",
        "block-cursor-blurred-foreground": "ansi_default",
        "block-cursor-blurred-background": "ansi_default",
        "block-cursor-blurred-text-style": "underline",
        "block-hover-background": "ansi_default",
        "input-cursor-foreground": "ansi_default",
        "input-cursor-background": "ansi_default",
        "input-cursor-text-style": "reverse",
        "input-selection-foreground": "ansi_default",
        "input-selection-background": "ansi_default",
        "footer-key-foreground": "ansi_default",
        "footer-description-foreground": "ansi_default",
        "screen-selection-foreground": "ansi_default",
        "screen-selection-background": "ansi_default",
        "scrollbar": "ansi_bright_black",
        "scrollbar-background": "ansi_default",
    },
)


# ----------------------------------------------------------------------------
def _own(
    name: str,
    *,
    dark: bool,
    background: str,
    surface: str,
    panel: str,
    foreground: str,
    muted: str,
    primary: str,
    accent: str,
    warning: str,
    error: str,
    success: str,
    cursor_foreground: str,
    blurred: str,
    border_blurred: str,
) -> Theme:
    """One of the app's own themes: every colour a word is drawn in is
    named here, never left to Textual to derive by transparency, so its
    contrast is the one the test measures."""
    return Theme(
        name=name,
        dark=dark,
        primary=primary,
        secondary=primary,
        accent=accent,
        warning=warning,
        error=error,
        success=success,
        foreground=foreground,
        background=background,
        surface=surface,
        panel=panel,
        variables={
            "text-muted": muted,
            "text-disabled": muted,
            "foreground-muted": muted,
            "text-warning": warning,
            "text-error": error,
            "text-success": success,
            "text-primary": primary,
            "text-accent": accent,
            "border": primary,
            "border-blurred": border_blurred,
            "block-cursor-foreground": cursor_foreground,
            "block-cursor-background": primary,
            "block-cursor-text-style": "bold",
            "block-cursor-blurred-foreground": foreground,
            "block-cursor-blurred-background": blurred,
            # The cursor of a pane without the focus is underlined, so
            # the focus reads by style as well as colour (#584).
            "block-cursor-blurred-text-style": "underline",
            "block-hover-background": blurred,
            "input-cursor-foreground": cursor_foreground,
            "input-cursor-background": foreground,
            "input-cursor-text-style": "none",
            "input-selection-foreground": cursor_foreground,
            "input-selection-background": primary,
            "footer-key-foreground": primary,
            "footer-key-background": panel,
            "footer-description-foreground": foreground,
            "footer-description-background": panel,
            "footer-background": panel,
            "footer-item-background": panel,
            "screen-selection-foreground": cursor_foreground,
            "screen-selection-background": primary,
            "scrollbar": border_blurred,
            "scrollbar-hover": primary,
            "scrollbar-active": primary,
            "scrollbar-background": background,
            "scrollbar-background-hover": background,
            "scrollbar-background-active": background,
            "scrollbar-corner-color": background,
        },
    )


# TODO: #601 - dark_colours (advanced): the dark theme
DARK = _own(
    "mailctl-dark",
    dark=True,
    background="#1c2026",
    surface="#232830",
    panel="#2e3440",
    foreground="#e8e6e3",
    muted="#b4b9c2",
    primary="#7cb7f0",
    accent="#f0b35a",
    warning="#f0b35a",
    error="#ff8a80",
    success="#86d39a",
    cursor_foreground="#10161d",
    blurred="#3a4250",
    border_blurred="#7d8590",
)

# TODO: #601 - light_colours (advanced): the light theme
LIGHT = _own(
    "mailctl-light",
    dark=False,
    background="#f6f5f1",
    surface="#ffffff",
    panel="#e6e4dd",
    foreground="#1e2227",
    muted="#4f5661",
    primary="#1659a8",
    accent="#8b4a00",
    warning="#8a4f00",
    error="#b0261c",
    success="#1c6e36",
    cursor_foreground="#ffffff",
    # Light enough that a dimmed row, one turned off, reads at 4.5:1 under
    # the cursor of the list while the filter under it has the focus.
    blurred="#dcdfe5",
    border_blurred="#7a808a",
)

THEMES = {"terminal": TERMINAL, "dark": DARK, "light": LIGHT}


# ----------------------------------------------------------------------------
def theme_name(choice: str, no_color: bool) -> str:
    """The Textual theme for the user's ``choice``; under ``NO_COLOR``, the
    terminal's, whatever was chosen."""
    if no_color or choice not in THEMES:
        return TERMINAL.name

    return THEMES[choice].name


# Every field boxed, one line high, with sides that double when it has the
# focus, so the focus reads by its shape as well as its colour; text that
# Textual draws faint by transparency drawn in the muted colour instead,
# which each theme names (R20).
CSS = """
Input, Select > SelectCurrent {
    height: 1;
    border: none;
    border-left: solid $border-blurred;
    border-right: solid $border-blurred;
    padding: 0 1;
}
Input:focus, Select:focus > SelectCurrent {
    border: none;
    border-left: double $border;
    border-right: double $border;
}
Input > .input--placeholder, Input > .input--suggestion {
    color: $text-muted;
}
Input:ansi > .input--cursor {
    background: ansi_default;
    color: ansi_default;
    text-style: reverse;
}
SelectCurrent Static#label, SelectCurrent .arrow {
    color: $text-muted;
}
SelectCurrent.-has-value Static#label {
    color: $foreground;
}
Toggle {
    border: none;
    border-left: blank;
    border-right: blank;
    padding: 0;
    background: transparent;
}
Toggle:focus {
    border: none;
    border-left: double $border;
    border-right: double $border;
}
Toggle:focus > .toggle--label {
    color: $foreground;
    background: transparent;
    text-style: bold;
}
RadioChoice {
    border: none;
    border-left: solid $border-blurred;
    border-right: solid $border-blurred;
    background: transparent;
}
RadioChoice:focus {
    border: none;
    border-left: double $border;
    border-right: double $border;
    background-tint: transparent;
}
RadioChoice:blur > Radio.-selected > .toggle--label {
    background: transparent;
}
CommandPalette #--input {
    border: hkey $border-blurred;
}
CommandPalette #--input.--list-visible {
    border-bottom: none;
}
CommandList {
    border-bottom: hkey $border-blurred;
}
CommandPalette > .command-palette--help-text {
    color: $text-muted;
    text-style: not bold;
}
DataTable:ansi > .datatable--header {
    background: ansi_default;
    color: ansi_default;
    text-style: bold underline;
}
"""


class Toggle(Checkbox):
    """A checkbox whose state is its text, ``[x]`` or ``[ ]``, never a
    glyph told apart by its colour (D15)."""

    # ------------------------------------------------------------------------
    @property
    def _button(self) -> Content:
        return Content("[x]" if self.value else "[ ]")


class Radio(RadioButton):
    """One of a set of choices, its state its text as a toggle's is."""

    # ------------------------------------------------------------------------
    @property
    def _button(self) -> Content:
        return Content("(•)" if self.value else "( )")
