# Interface Redesign — Design

## Research (sources)

- wxPython `wx.GraphicsContext` and `wx.AutoBufferedPaintDC` for
  anti-aliased custom backgrounds with no flicker:
  https://docs.wxpython.org/wx.GraphicsContext.html,
  https://docs.wxpython.org/wx.AutoBufferedPaintDC.html
- `wx.Font.AddPrivateFont` (Unix needs Pango 1.38+; macOS needs the font in
  the bundle's Resources/Fonts and `ATSApplicationFontsPath`;
  `wx.Font.CanUsePrivateFont` reports support):
  https://docs.wxpython.org/wx.Font.html
- High-DPI sizes with `FromDIP`: https://docs.wxpython.org/wx.Window.html
- GTK dark variant without CSS (`gtk-application-prefer-dark-theme`):
  https://docs.gtk.org/gtk3/property.Settings.gtk-application-prefer-dark-theme.html
- WCAG 2.2: contrast minimum 1.4.3, non-text contrast 1.4.11, resize text
  1.4.4, focus visible 2.4.7, use of colour 1.4.1, animation 2.3.3:
  https://www.w3.org/TR/WCAG22/
- Menu bars, mnemonics and standard shortcuts: GNOME HIG
  https://developer.gnome.org/hig/patterns/controls/menus.html and
  keyboard https://developer.gnome.org/hig/reference/keyboard.html
- Dialog button placement (affirmative action at the end, Cancel before
  it): GNOME HIG https://developer.gnome.org/hig/patterns/feedback/dialogs.html,
  Apple HIG https://developer.apple.com/design/human-interface-guidelines/alerts
- OpenDyslexic, SIL Open Font License 1.1:
  https://github.com/antijingoist/opendyslexic (licence copied to
  assets/fonts/OFL.txt). Fonts are bundled and loaded privately: no CDN, no
  system install.

How others solved it: wx apps that want cards (e.g. the wxPython demo's
custom-drawn panels) paint only a panel background and keep native child
controls; owner-drawing buttons loses focus rings and accessibility names,
so it is ruled out here.

## Decisions

### Native frame, menu bar, status line
`wx.DEFAULT_FRAME_STYLE`; gui_titlebar.py and window_drag.py and their
wiring (emulated maximize, edge-resize controller, the frame-size glyph
handler) are removed. gui_menus.MenuBar builds File/View/Tools/Help from
i18n keys with `&` mnemonics; accelerators (Ctrl+O, Ctrl+,, Ctrl+Q, Ctrl++,
Ctrl+-, Ctrl+0, Ctrl+D, F1) sit outside the translated text. Stock ids
(ID_EXIT, ID_PREFERENCES, ID_ABOUT) let macOS move items to the app menu.
Menu items are enabled by `gui_workflow.compute_menu_gates` (pure): dry run
needs a file; diagnostics a ticked port; reading the version a radio and a
port; entering the version and installing an older one a radio; nothing
while busy. The status line keeps the update widgets DownloadController
drives (`update_progress`, `update_link` as a HyperlinkCtrl, `restart_btn` as
a real wx.Button, made bold rather than coloured and never the default
button so Enter cannot restart the app).

### Preferences and persistence
`firmware_manifest.get_ui_pref` / `set_ui_pref` store `text_scale`,
`appearance`, `font_family` and `details_shown` under `ui_prefs` in the
existing state file, next to `language`. Values are validated on read
(`normalize_text_scale`, `normalize_appearance`), so a corrupt file falls
back to defaults. Automatic updates use the existing
`updater.auto_update_enabled` / `set_auto_update` (the About dialog switch).
Text size maps 100/125/150/175/200 % to 11/14/16/19/22 pt body text.

### Fonts everywhere
`gui_themes.make_font` builds every font from the frame's size and family;
`apply_fonts` walks a window tree and honours per-widget roles
(`_fw_font_role`: heading/title/bold/mono/small). Every custom dialog calls
`prepare_dialog` right after creation (children inherit the font when they
are created, so GTK measures them correctly) and `apply_theme_to_dialog` at
the end (roles, colours, refit after the next idle). The variant panel
re-applies fonts when it is rebuilt. Native message boxes (wx.MessageBox)
use the system font; that is a platform limit.

### Dyslexia-friendly font
OpenDyslexic Regular and Bold are vendored under assets/fonts with OFL.txt,
added to build.spec datas, and registered once with `AddPrivateFont`. If
registration fails (no Pango 1.38, macOS bundle without the plist key), the
Preferences option is disabled with an explanatory line.

### Theme tokens
theme_tokens.py holds LIGHT and DARK dicts (no positional tuples). Native
controls are not recoloured: on GTK the dark theme sets
`gtk-application-prefer-dark-theme` (and switches to an installed
`<theme>-dark` for themes like Yaru that ship dark separately). No GTK CSS
is loaded any more, so focus rings and control outlines stay native. The
port-list header gets its own colour pair through `SetHeaderAttr`.

### Cards (stage 2)
`gui_cards.RoundedCard(wx.Panel)` paints its background only: a shadow bitmap
cached per (size, theme, active, DPI scale), a rounded fill and one outline
on all four sides (1 DIP card outline, 2 DIP accent when active), drawn
inset by half the pen so it is never clipped. Header and footer bands are
inside the outline. `NumberBadge` paints the step number (filled accent when
active, success outline when done, muted outline later) and never takes
focus. All children are native controls.

### Steps (stage 2)
`gui_workflow.compute_step_state` (pure) decides the active step and the
finished set from radio-resolved, firmware-ready, port-ticked, busy state,
terminal state and a "Change" reopen request. `hint_step` maps each hint
state to the card that shows its text. The step column is a
`wx.ScrolledWindow`, so at 200 % text the active step scrolls instead of
being clipped. Ports are probed when step 2 opens (after the user has seen
the bootloader instructions, which say the radio must be in bootloader
mode) and again on "Check for radio". The flash progress label reads
"Sending firmware: block N of M" with the percent as text: the flasher
reports `(i + 1) / total * 100`, and M is `ceil(size / 1024)`, so N is exact.
The pulsing arrows are removed; no motion carries meaning.

### Dialogs (stage 3)
`gui_dialogs.add_dialog_buttons` is the shared button row: Cancel and
secondary buttons first, primary last (mirrored for Arabic), primary is the
default unless the choice is risky, in which case Cancel is the default
and has focus.

## Contrast (WCAG 2.2 AA)

| Theme | Pair | Ratio | Minimum | Use |
|---|---|---|---|---|
| light | ink on card | 15.52:1 | 4.5 | body text on a card |
| light | muted on card | 9.86:1 | 4.5 | secondary text on a card |
| light | ink on card_band | 14.11:1 | 4.5 | text in a card header band |
| light | ink on ground_bottom | 12.43:1 | 4.5 | text on the window ground |
| light | muted on status_bg | 9.86:1 | 4.5 | status line text |
| light | success on card | 7.13:1 | 4.5 | success text |
| light | on_accent on accent | 6.70:1 | 4.5 | text on the accent (step number) |
| light | accent on card | 6.70:1 | 3.0 | active step outline / accent text |
| light | accent on ground_bottom | 5.37:1 | 3.0 | active step outline against ground |
| light | control_outline on card | 4.11:1 | 3.0 | control outline on a card |
| light | warning_outline on warning_bg | 4.73:1 | 3.0 | warning notice outline |
| light | warning_ink on warning_bg | 14.47:1 | 4.5 | warning notice text |
| light | warning_label on warning_bg | 7.21:1 | 4.5 | warning notice label |
| light | list_header_ink on list_header_bg | 13.60:1 | 4.5 | port list header |
| light | log_ink on log_bg | 15.52:1 | 4.5 | details log text |
| light | card_outline on card | 1.43:1 | 1.0 | card outline (decorative) |
| dark | ink on card | 11.69:1 | 4.5 | body text on a card |
| dark | muted on card | 8.13:1 | 4.5 | secondary text on a card |
| dark | ink on card_band | 12.69:1 | 4.5 | text in a card header band |
| dark | ink on ground_bottom | 15.55:1 | 4.5 | text on the window ground |
| dark | muted on status_bg | 8.82:1 | 4.5 | status line text |
| dark | success on card | 8.61:1 | 4.5 | success text |
| dark | on_accent on accent | 9.16:1 | 4.5 | text on the accent (step number) |
| dark | accent on card | 6.92:1 | 3.0 | active step outline / accent text |
| dark | accent on ground_bottom | 9.20:1 | 3.0 | active step outline against ground |
| dark | control_outline on card | 4.29:1 | 3.0 | control outline on a card |
| dark | warning_outline on warning_bg | 8.23:1 | 3.0 | warning notice outline |
| dark | warning_ink on warning_bg | 11.46:1 | 4.5 | warning notice text |
| dark | warning_label on warning_bg | 8.23:1 | 4.5 | warning notice label |
| dark | list_header_ink on list_header_bg | 10.36:1 | 4.5 | port list header |
| dark | log_ink on log_bg | 12.69:1 | 4.5 | details log text |
| dark | card_outline on card | 1.54:1 | 1.0 | card outline (decorative) |

Text pairs need 4.5:1 and outlines 3:1; `TestThemeTokens` asserts every row.
The card outline is decorative (1.4.11 does not apply to a non-interactive
container whose edge is also carried by fill and shadow); it is listed for
completeness. Native control outlines and focus rings come from the
platform theme and are not restyled.

## Not verified

Windows and macOS rendering of the painted cards and the private font, and
a real screen reader (Orca, NVDA, VoiceOver). Verified only on Linux GTK
under Xvfb with openbox.
