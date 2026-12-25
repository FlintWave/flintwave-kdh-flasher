#!/usr/bin/env python3
"""
GUI frontend for the KDH bootloader firmware flasher.
Supports BTECH, Baofeng, Radtel, and other KDH-based radios.
Cross-platform: works on Linux, macOS, and Windows.

This is a thin launcher. The implementation lives in:
  gui_main.py    — FlasherFrame class and main() entry point
  gui_dialogs.py — PortFinderDialog, About dialog, Test report dialog
  gui_themes.py  — Theme and font application (tokens in theme_tokens.py)
  gui_ports.py   — Cable detection and serial port enumeration
"""

from gui_main import main, FlasherFrame  # noqa: F401

# The version lives in version.py (the only place to bump it); re-exported
# here for older tooling that imports it from this module.
from version import VERSION  # noqa: F401,E402

# Themes: "light" and "dark" (theme_tokens.py). View > Appearance and
# Preferences choose one or follow the OS colour scheme (the default).

if __name__ == "__main__":
    main()
