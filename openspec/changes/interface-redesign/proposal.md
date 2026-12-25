# Interface Redesign — Proposal

## Why

The main window used a custom borderless title bar with emulated maximize and
manual edge resizing, a status bar of clickable text that a keyboard user
could not reach, three side-by-side columns joined by pulsing arrows, and
Catppuccin colours stored as positional tuples. The text size control only
reached part of the window: the hardware-variant panel and every dialog
ignored it. The dark theme's port-list header was white with pale text.

## What changes

1. **Native window frame and a menu bar.** The OS draws the title bar,
   maximize and resizing. A File / View / Tools / Help menu bar with
   mnemonics and accelerators carries every action the old status bar and
   column buttons had, so all of it works from the keyboard. The status line
   becomes plain text (version, language, text size) plus the update notice
   as real focusable controls.
2. **Preferences dialog** (File > Preferences, Ctrl+,): text size
   100–200 %, font (system sans-serif, serif, or the bundled
   OpenDyslexic), appearance (follow the system, light, dark), language and
   automatic update checks. Stored in the existing state file.
3. **Three numbered steps** stacked on the left as rounded cards (Radio and
   firmware, Connect the radio, Flash), with the active step expanded and
   finished steps collapsed to a summary with a Change button. The log
   becomes a Details card on the right that can be hidden.
4. **Theme tokens.** Light and dark palettes from the approved mockups as
   named tokens; every text pair meets WCAG 2.2 AA (4.5:1) and control
   outlines 3:1, checked by a test.
5. **One dialog builder** for button order (Cancel left, primary right,
   risky choices default to Cancel), fonts and theme; sentence-case labels.

Flashing, serial and download logic do not change behaviour. Batch flashing,
version-policy dialogs, the close veto and every other function stay.

## Impact

gui_main.py, gui_columns.py, gui_statusbar.py, gui_themes.py, gui_dialogs.py,
gui_hints.py, gui_download.py (widget wiring only), firmware_manifest.py
(preference getters/setters), gui_workflow.py (pure step/menu logic), new
theme_tokens.py, gui_cards.py, gui_menus.py, gui_preferences.py,
assets/fonts (OpenDyslexic, SIL OFL 1.1), build.spec, translations (all
eight catalogs), README.md, USAGE.md, CHANGELOG.md, tests.py.
Removed: gui_titlebar.py, window_drag.py and their tests.
