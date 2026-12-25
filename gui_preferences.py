#!/usr/bin/env python3
"""
Preferences dialog: text size, font, appearance, language, automatic updates.

The dialog only collects choices; ``FlasherFrame.apply_preferences`` applies
and persists them (firmware_manifest.set_ui_pref, fm.set_language,
updater.set_auto_update), so the menu items and this dialog share one code
path. Every option is a native control with a visible label, grouped under a
bold heading, in top-to-bottom tab order. Cancel is on the left, Save
(the default button) on the right.
"""

try:
    import wx
except ImportError:
    wx = None

from gui_workflow import TEXT_SCALES, normalize_text_scale
from theme_tokens import APPEARANCES, normalize_appearance

FONT_CHOICES = ("sans", "serif", "dyslexic")


def preferences_result(text_scale, font_family, appearance, language,
                       auto_update):
    """Normalised dict of the dialog's choices (pure; used by tests)."""
    return {
        "text_scale": normalize_text_scale(text_scale),
        "font_family": font_family if font_family in FONT_CHOICES else "sans",
        "appearance": normalize_appearance(appearance),
        "language": language,
        "auto_update": bool(auto_update),
    }


if wx is not None:

    def show_preferences_dialog(frame):
        """Show the dialog; return preferences_result(...) on Save, else None."""
        import i18n
        import updater
        from i18n import t
        from gui_themes import (apply_theme_to_dialog, load_dyslexic_font,
                                prepare_dialog)
        from gui_dialogs import _apply_direction, add_dialog_buttons

        dlg = wx.Dialog(frame, title=t("prefs.title"),
                        style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        prepare_dialog(frame, dlg)
        _apply_direction(dlg)
        gap = dlg.FromDIP(6)
        pad = dlg.FromDIP(16)
        sizer = wx.BoxSizer(wx.VERTICAL)

        def heading(key):
            label = wx.StaticText(dlg, label=t(key))
            label._fw_font_role = "bold"
            sizer.Add(label, 0, wx.LEFT | wx.RIGHT | wx.TOP, pad)
            return label

        def radio_group(keys_values, current, horizontal=False):
            box = wx.BoxSizer(wx.HORIZONTAL if horizontal else wx.VERTICAL)
            buttons = {}
            for i, (value, text) in enumerate(keys_values):
                rb = wx.RadioButton(dlg, label=text,
                                    style=wx.RB_GROUP if i == 0 else 0)
                rb.SetValue(value == current)
                buttons[value] = rb
                box.Add(rb, 0, (wx.RIGHT if horizontal else wx.BOTTOM), gap * 2
                        if horizontal else gap)
            sizer.Add(box, 0, wx.LEFT | wx.RIGHT | wx.TOP, pad)
            return buttons

        heading("prefs.text_size")
        size_buttons = radio_group(
            [(s, f"{s}%") for s in TEXT_SCALES], frame.text_scale,
            horizontal=True)
        note = wx.StaticText(dlg, label=t("prefs.text_size_note"))
        note._fw_fg = "muted"
        sizer.Add(note, 0, wx.LEFT | wx.RIGHT, pad)

        heading("prefs.font")
        font_buttons = radio_group(
            [("sans", t("prefs.font.sans")), ("serif", t("prefs.font.serif")),
             ("dyslexic", t("prefs.font.dyslexic"))], frame.font_family)
        if not load_dyslexic_font():
            font_buttons["dyslexic"].Disable()
            why = wx.StaticText(dlg, label=t("prefs.font.dyslexic_unavailable"))
            why._fw_fg = "muted"
            sizer.Add(why, 0, wx.LEFT | wx.RIGHT, pad)

        heading("prefs.appearance")
        appearance_buttons = radio_group(
            [(a, t("prefs.appearance." + a)) for a in APPEARANCES],
            frame.appearance)

        heading("prefs.language")
        labels = [label for _code, label in i18n.LANGUAGES]
        language = wx.Choice(dlg, choices=labels, name=t("prefs.language"))
        language.SetSelection(max(0, i18n.index_of(i18n.current_code())))
        sizer.Add(language, 0, wx.LEFT | wx.RIGHT | wx.TOP, pad)

        auto = wx.CheckBox(dlg, label=t("prefs.auto_update"))
        auto.SetValue(updater.auto_update_enabled())
        sizer.Add(auto, 0, wx.ALL, pad)

        save = add_dialog_buttons(dlg, sizer, primary=(wx.ID_OK, t("prefs.save")),
                                  cancel_label=t("button.cancel"))
        save.SetDefault()
        dlg.SetSizer(sizer)
        apply_theme_to_dialog(frame, dlg)
        dlg.Centre()
        result = None
        if dlg.ShowModal() == wx.ID_OK:
            def picked(buttons, fallback):
                for value, rb in buttons.items():
                    if rb.GetValue():
                        return value
                return fallback
            idx = language.GetSelection()
            code = i18n.LANGUAGES[idx][0] if 0 <= idx < len(i18n.LANGUAGES) \
                else i18n.current_code()
            result = preferences_result(
                picked(size_buttons, frame.text_scale),
                picked(font_buttons, frame.font_family),
                picked(appearance_buttons, frame.appearance),
                code, auto.GetValue())
        dlg.Destroy()
        return result

else:  # pragma: no cover
    show_preferences_dialog = None
