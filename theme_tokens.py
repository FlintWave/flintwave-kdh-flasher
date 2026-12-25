#!/usr/bin/env python3
"""
Colour tokens for the two themes, plus the WCAG contrast maths.

Pure (no wx) so the palette and its contrast ratios are unit-tested on any
machine. ``gui_themes`` turns these hex strings into wx colours.

Colours come from the approved mockups (openspec/changes/interface-redesign).
Each theme is one dict of named tokens; nothing is looked up by position.
"""

LIGHT = {
    "ground_top": "#f5f6f9",
    "ground_bottom": "#e3e6ee",
    "ground": "#eceef3",          # flat fill where a gradient is not painted
    "card": "#ffffff",
    "card_band": "#f3f4f7",       # header/footer band inside a card
    "ink": "#1f2430",
    "muted": "#3d4354",
    "control_outline": "#767d90",
    "card_outline": "#d5d8e0",
    "accent": "#1d4ed8",
    "on_accent": "#ffffff",
    "success": "#166534",
    "warning_outline": "#8a6a00",
    "warning_bg": "#fff7db",
    "warning_ink": "#1f2430",
    "warning_label": "#6b4e00",
    "list_header_bg": "#eef0f4",
    "list_header_ink": "#1f2430",
    "log_bg": "#ffffff",
    "log_ink": "#1f2430",
    "shadow": (30, 35, 60),
    "status_bg": "#ffffff",
}

DARK = {
    "ground_top": "#20212f",
    "ground_bottom": "#15161f",
    "ground": "#1a1b27",
    "card": "#2b2d40",
    "card_band": "#25273a",
    "ink": "#eceef7",
    "muted": "#c3c8dc",
    "control_outline": "#8a90ab",
    "card_outline": "#454964",
    "accent": "#9db8ff",
    "on_accent": "#11162a",
    "success": "#8fe0a4",
    "warning_outline": "#f0c674",
    "warning_bg": "#33301f",
    "warning_ink": "#eceef7",
    "warning_label": "#f0c674",
    "list_header_bg": "#33354b",
    "list_header_ink": "#eceef7",
    "log_bg": "#25273a",
    "log_ink": "#eceef7",
    "shadow": (0, 0, 0),
    "status_bg": "#25273a",
}

THEMES = {"light": LIGHT, "dark": DARK}

# Appearance preference values. "system" follows the OS colour scheme.
APPEARANCES = ("system", "light", "dark")

# Older builds stored Catppuccin names; map them so a stale value still works.
_LEGACY = {"latte": "light", "mocha": "dark"}


def normalize_appearance(value):
    """Return one of APPEARANCES for any stored value (unknown -> system)."""
    value = _LEGACY.get(value, value)
    return value if value in APPEARANCES else "system"


def resolve_theme(appearance, os_is_dark):
    """Concrete theme name ("light"/"dark") for a preference."""
    appearance = normalize_appearance(appearance)
    if appearance == "system":
        return "dark" if os_is_dark else "light"
    return appearance


def hex_to_rgb(value):
    """"#rrggbb" -> (r, g, b); tuples pass through."""
    if isinstance(value, tuple):
        return value
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def relative_luminance(colour):
    """WCAG 2.x relative luminance of an sRGB colour."""
    def channel(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(colour)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(fg, bg):
    """WCAG contrast ratio between two colours (1.0 .. 21.0)."""
    a, b = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


# (foreground token, background token, minimum ratio, what it is).
# Text needs 4.5:1 (WCAG 1.4.3); control outlines, focus/active outlines and
# state graphics need 3:1 (WCAG 1.4.11). The card outline is decorative: a
# card is not a control and its edge is also carried by the fill and shadow,
# so it is listed for information only (minimum 1.0).
CONTRAST_PAIRS = (
    ("ink", "card", 4.5, "body text on a card"),
    ("muted", "card", 4.5, "secondary text on a card"),
    ("ink", "card_band", 4.5, "text in a card header band"),
    ("ink", "ground_bottom", 4.5, "text on the window ground"),
    ("muted", "status_bg", 4.5, "status line text"),
    ("success", "card", 4.5, "success text"),
    ("on_accent", "accent", 4.5, "text on the accent (step number)"),
    ("accent", "card", 3.0, "active step outline / accent text"),
    ("accent", "ground_bottom", 3.0, "active step outline against ground"),
    ("control_outline", "card", 3.0, "control outline on a card"),
    ("warning_outline", "warning_bg", 3.0, "warning notice outline"),
    ("warning_ink", "warning_bg", 4.5, "warning notice text"),
    ("warning_label", "warning_bg", 4.5, "warning notice label"),
    ("list_header_ink", "list_header_bg", 4.5, "port list header"),
    ("log_ink", "log_bg", 4.5, "details log text"),
    ("card_outline", "card", 1.0, "card outline (decorative)"),
)


def contrast_table():
    """[(theme, fg, bg, ratio, minimum, label)] for every pair in both themes."""
    rows = []
    for name, tokens in THEMES.items():
        for fg, bg, minimum, label in CONTRAST_PAIRS:
            rows.append((name, fg, bg,
                         round(contrast_ratio(tokens[fg], tokens[bg]), 2),
                         minimum, label))
    return rows


if __name__ == "__main__":  # pragma: no cover - prints the design.md table
    for row in contrast_table():
        print("| {} | {} on {} | {:.2f}:1 | {} | {} |".format(
            row[0], row[1], row[2], row[3], row[4], row[5]))
