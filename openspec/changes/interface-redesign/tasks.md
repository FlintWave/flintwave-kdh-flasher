# Interface Redesign: Tasks

## Stage 1
- [x] 1.1 Research (wx GraphicsContext, AddPrivateFont, GTK dark variant, WCAG 2.2, HIG menus/dialogs, OpenDyslexic OFL) and this change
- [x] 1.2 Theme tokens (theme_tokens.py), contrast table and AA test
- [x] 1.3 Native frame; remove gui_titlebar.py, window_drag.py and their tests
- [x] 1.4 Menu bar (gui_menus.py) with accelerators, mnemonics and gating (compute_menu_gates)
- [x] 1.5 Plain status line with focusable update link / restart button
- [x] 1.6 Persisted text size, font, appearance, details (firmware_manifest ui_prefs)
- [x] 1.7 Preferences dialog with OpenDyslexic (vendored, build.spec datas), disabled when unavailable
- [x] 1.8 Fonts apply to dialogs and later-built panels (prepare_dialog / apply_theme_to_dialog)
- [x] 1.9 Screenshots checked (light, dark, 200 %, Preferences, About)

## Stage 2
- [ ] 2.1 RoundedCard + NumberBadge (gui_cards.py) with cached shadow; geometry tests
- [ ] 2.2 Three-step layout in a scrolled column; step state machine (compute_step_state) and tests
- [ ] 2.3 Details card (Hide, Copy; View menu toggle persisted)
- [ ] 2.4 Hint text re-homed per step (hint_step); bootloader instructions as a numbered list
- [ ] 2.5 Probe when step 2 opens, with the bootloader-mode notice; re-probe on Check for radio
- [ ] 2.6 Progress label (block N of M, percent as text) and DO NOT INTERRUPT notice
- [ ] 2.7 Screenshots checked (start, RT-470, BF-F8HP family, step 2 with port, step 3 flashing, dark, 200 %, Arabic, small window)

## Stage 3
- [ ] 3.1 Shared dialog builder used by every custom dialog (button order, font, wrap, theme)
- [ ] 3.2 Sentence-case labels
- [ ] 3.3 Translations for every new or changed string in all eight catalogs (machine-translated, unreviewed); key-parity test
- [ ] 3.4 README / USAGE text and CHANGELOG "Unreleased" entry
- [ ] 3.5 `openspec validate interface-redesign --strict`
