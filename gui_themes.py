"""
Theme and font application for the FlintWave Flash GUI.

Two themes, "light" and "dark", built from the named tokens in
``theme_tokens`` (see openspec/changes/interface-redesign). Native controls
(buttons, check boxes, combo boxes, the port list) keep their native look and
focus rings: on GTK the dark theme asks GTK for its own dark variant instead
of restyling widgets with CSS. Only panels, text and the log get colours.

Fonts follow the user's text size and font choice everywhere: the main window,
the variant panel built later, and every dialog (``apply_theme_to_dialog``
applies fonts too). A widget can carry ``_fw_font_role`` ("heading", "title",
"bold", "mono", "small") and ``_fw_bg`` / ``_fw_fg`` token names; the walk
honours them.
"""

import os
import sys
import wx
import wx.adv

from theme_tokens import THEMES, LIGHT, DARK, hex_to_rgb

# Kept as names so older imports keep working; they are token dicts now.
LIGHT_TOKENS = LIGHT
DARK_TOKENS = DARK
THEME_PALETTES = THEMES

_gtk_available = False
try:
    if sys.platform.startswith("linux"):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        _gtk_available = True
except (ImportError, ValueError):
    pass


FONT_FAMILIES = ("sans", "serif", "dyslexic")
DYSLEXIC_FACE = "OpenDyslexic"
_private_font_state = {"tried": False, "ok": False}


def fonts_dir():
    """Directory of the bundled fonts (source tree or PyInstaller bundle)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", "fonts")


def load_dyslexic_font():
    """Register the bundled OpenDyslexic files privately (once).

    Returns True when the face can be used. False when this wx build or
    platform cannot load private fonts (the Preferences option is then
    disabled with an explanation)."""
    if _private_font_state["tried"]:
        return _private_font_state["ok"]
    _private_font_state["tried"] = True
    ok = False
    try:
        can = getattr(wx.Font, "CanUsePrivateFont", None)
        if can is not None and not can():
            raise RuntimeError("private fonts unsupported")
        for name in ("OpenDyslexic-Regular.otf", "OpenDyslexic-Bold.otf"):
            path = os.path.join(fonts_dir(), name)
            if os.path.exists(path) and wx.Font.AddPrivateFont(path):
                ok = True
    except Exception:
        ok = False
    _private_font_state["ok"] = ok
    return ok


def colour(tokens, key):
    """wx.Colour for a token name."""
    return wx.Colour(*hex_to_rgb(tokens[key]))


def tokens_for(frame):
    return getattr(frame, "current_theme_palette", None) or LIGHT


def make_font(frame, delta=0, bold=False, mono=False):
    """A wx.Font at the user's text size (+delta points) and font choice."""
    size = max(6, int(getattr(frame, "font_size", 11)) + delta)
    weight = wx.FONTWEIGHT_BOLD if bold else wx.FONTWEIGHT_NORMAL
    if mono:
        return wx.Font(size, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL,
                       weight)
    family = getattr(frame, "font_family", "sans")
    if family == "dyslexic" and load_dyslexic_font():
        return wx.Font(size, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL,
                       weight, faceName=DYSLEXIC_FACE)
    if family == "serif":
        return wx.Font(size, wx.FONTFAMILY_ROMAN, wx.FONTSTYLE_NORMAL, weight)
    return wx.Font(size, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, weight)


_ROLE_FONT = {
    "heading": dict(delta=5, bold=True),
    "title": dict(delta=2, bold=True),
    "bold": dict(bold=True),
    "mono": dict(mono=True),
    # Secondary text keeps the body size: nothing goes below ~14 px.
    "small": dict(),
}


def _walk(widget):
    """Yield widget and all descendant windows."""
    yield widget
    try:
        children = widget.GetChildren()
    except Exception:
        return
    for c in children:
        yield from _walk(c)


def apply_fonts(root, frame):
    """Set every widget under ``root`` to the user's size/family by role."""
    cache = {}
    for w in _walk(root):
        if isinstance(w, wx.adv.HyperlinkCtrl) and not hasattr(w, "_fw_font_role"):
            role = None
        else:
            role = getattr(w, "_fw_font_role", None)
        if role is None and isinstance(w, wx.TextCtrl) and \
                getattr(w, "_fw_mono", False):
            role = "mono"
        key = role or "body"
        if key not in cache:
            cache[key] = make_font(frame, **_ROLE_FONT.get(role, {}))
        try:
            w.SetFont(cache[key])
        except Exception:
            pass
        invalidate = getattr(w, "InvalidateBestSize", None)
        if invalidate:
            try:
                invalidate()
            except Exception:
                pass


def _bg_role(widget):
    w = widget
    while w is not None:
        role = getattr(w, "_fw_bg", None)
        if role:
            return role
        if isinstance(w, (wx.Dialog, wx.Frame)):
            return "card" if isinstance(w, wx.Dialog) else "ground"
        w = w.GetParent()
    return "ground"


def _style_widget(widget, tokens):
    """Colour one widget. Native controls keep their native look."""
    if not isinstance(tokens, dict):
        tokens = LIGHT
    bg = colour(tokens, _bg_role(widget))
    fg = colour(tokens, getattr(widget, "_fw_fg", None) or "ink")
    if isinstance(widget, (wx.Button, wx.ComboBox, wx.Choice, wx.CheckBox,
                           wx.RadioButton, wx.Gauge, wx.ToggleButton,
                           wx.Notebook, wx.ScrollBar)):
        # Native: GTK dark variant / OS theme draws these, focus ring intact.
        return
    if isinstance(widget, wx.adv.HyperlinkCtrl):
        link = colour(tokens, "accent")
        widget.SetNormalColour(link)
        widget.SetVisitedColour(link)
        widget.SetHoverColour(link)
        widget.SetOwnBackgroundColour(bg)
        return
    if isinstance(widget, wx.ListCtrl):
        widget.SetOwnBackgroundColour(colour(tokens, "card"))
        widget.SetOwnForegroundColour(colour(tokens, "ink"))
        # Header row: its own readable pair (it used to inherit pale text on
        # a white native header in the dark theme).
        try:
            attr = wx.ItemAttr(colour(tokens, "list_header_ink"),
                               colour(tokens, "list_header_bg"),
                               widget.GetFont().Bold())
            widget.SetHeaderAttr(attr)
        except Exception:
            pass
        return
    if isinstance(widget, wx.TextCtrl):
        if getattr(widget, "_fw_mono", False):
            widget.SetOwnBackgroundColour(colour(tokens, "log_bg"))
            widget.SetOwnForegroundColour(colour(tokens, "log_ink"))
        elif widget.GetWindowStyleFlag() & wx.TE_READONLY:
            widget.SetOwnBackgroundColour(bg)
            widget.SetOwnForegroundColour(fg)
        return
    if isinstance(widget, wx.ListBox):
        return
    try:
        widget.SetOwnBackgroundColour(bg)
        widget.SetOwnForegroundColour(fg)
    except Exception:
        pass


_gtk_theme_state = {"original": None}


def _gtk_dark_variant(name):
    """Name of an installed separate dark theme for ``name`` (e.g. Ubuntu's
    "Yaru" -> "Yaru-dark"), or None. Adwaita needs none: it honours
    gtk-application-prefer-dark-theme."""
    if not name or name.lower().endswith("-dark"):
        return None
    for base in (os.path.expanduser("~/.themes"), os.path.expanduser(
            "~/.local/share/themes"), "/usr/share/themes"):
        candidate = name + "-dark"
        if os.path.isdir(os.path.join(base, candidate, "gtk-3.0")):
            return candidate
    return None


def set_gtk_dark(dark):
    """Ask GTK for its dark (or light) widget variant. No CSS, so native
    focus rings and control outlines are kept. Themes that ship the dark
    look as a separate theme (Yaru-dark) are switched by name."""
    if not _gtk_available:
        return False
    try:
        settings = Gtk.Settings.get_default()
        if settings is None:
            return False
        settings.set_property("gtk-application-prefer-dark-theme", bool(dark))
        current = settings.get_property("gtk-theme-name")
        if _gtk_theme_state["original"] is None:
            _gtk_theme_state["original"] = current
        original = _gtk_theme_state["original"]
        variant = _gtk_dark_variant(original)
        if dark and not variant and original and \
                not original.lower().startswith("adwaita"):
            # No dark build of this theme: GTK's built-in Adwaita has a dark
            # variant on every GTK 3 install.
            variant = "Adwaita"
        target = variant if (dark and variant) else original
        if target and target != current:
            settings.set_property("gtk-theme-name", target)
        return True
    except Exception:
        return False


def _restyle_rich_text(ctrl, fg, bg):
    """Re-colour text already in a TextCtrl (it caches per-range styles)."""
    try:
        ctrl.SetStyle(0, ctrl.GetLastPosition(), wx.TextAttr(fg, bg))
    except Exception:
        pass


def apply_theme(frame, theme=None):
    """Apply "light" or "dark" (legacy "latte"/"mocha" accepted) to the frame."""
    theme = {"latte": "light", "mocha": "dark"}.get(theme, theme)
    if theme not in THEMES:
        theme = "light"
    tokens = THEMES[theme]
    frame.current_theme = theme
    frame.current_theme_palette = tokens
    set_gtk_dark(theme == "dark")

    root = frame.panel
    for w in _walk(root):
        _style_widget(w, tokens)
    for w in _walk(root):
        if isinstance(w, wx.TextCtrl) and w.GetWindowStyleFlag() & wx.TE_READONLY:
            _restyle_rich_text(w, w.GetForegroundColour(), w.GetBackgroundColour())
        on_theme = getattr(w, "on_theme_changed", None)
        if callable(on_theme):
            on_theme(tokens)
    root.Refresh()
    for w in _walk(root):
        try:
            w.Refresh()
        except Exception:
            pass


def prepare_dialog(frame, dlg):
    """Give a new dialog the user's body font before its children exist.

    Children inherit the parent's font when they are created, so their best
    sizes are right from the start (on GTK a font set afterwards is only
    measured after the next style pass, which left overlapping rows at large
    text sizes). Call right after creating the wx.Dialog."""
    try:
        dlg.SetFont(make_font(frame))
    except Exception:
        pass


def apply_theme_to_dialog(frame, dlg):
    """Apply the frame's theme, text size and font choice to a dialog tree.

    Every custom dialog calls this after building its widgets, so dialogs
    follow the Preferences text size and font like the main window."""
    tokens = tokens_for(frame)
    try:
        dlg.SetOwnBackgroundColour(colour(tokens, "card"))
        dlg.SetOwnForegroundColour(colour(tokens, "ink"))
    except Exception:
        pass
    for w in _walk(dlg):
        if w is not dlg:
            _style_widget(w, tokens)
    if hasattr(frame, "font_size"):
        apply_fonts(dlg, frame)
    def refit():
        # Grow to the new best size; never shrink below what the dialog
        # asked for (explicit minimum sizes stay).
        try:
            for w in _walk(dlg):
                w.InvalidateBestSize()
            dlg.Layout()
            best = dlg.GetBestSize()
            cur = dlg.GetSize()
            mn = dlg.GetMinSize()
            width = max(best.width, cur.width if dlg.IsShown() else 0, mn.width)
            height = max(best.height, cur.height if dlg.IsShown() else 0, mn.height)
            dlg.SetSize(wx.Size(width, height))
            dlg.Layout()
        except Exception:
            pass
    refit()
    # GTK measures new fonts on its next style pass: fit again once idle.
    wx.CallAfter(refit)
    dlg.Refresh()
