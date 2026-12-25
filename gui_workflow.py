#!/usr/bin/env python3
"""
Pure workflow-state logic for the flasher GUI.

The three-column BalenaEtcher-style workflow (Firmware → Handset → Flash) has
two decision points that used to live as methods on the 2,300-line
``FlasherFrame`` god-class, tangled together with wxWidgets calls:

  * which *hint* to show the user (the instructions panel copy), and
  * which column controls should be *enabled* (workflow gating).

Both are pure functions of a handful of booleans/counts — no wx involved — so
they live here where they can be unit-tested without a display or wxPython.
``gui_main`` imports these and keeps only the widget wiring (reading values off
controls, calling ``.Enable()`` / rendering text).
"""

import os
from collections import namedtuple

# Terminal states are sticky: once a flash/dry-run/diagnostics run finishes, the
# hint stays on the outcome until the user changes something.
TERMINAL_STATES = ("complete", "failed", "dryrun_complete", "diag_complete")

# Every hint key the instructions panel knows how to render (matches the
# hint.<state>.title / hint.<state>.body entries in the i18n catalogs).
HINT_STATES = frozenset({
    "no_firmware", "no_handset", "batch_ready", "ready_dryrun",
    "ready_flash", "downloading", "flashing", "dryrun", "diagnostics",
    "complete", "dryrun_complete", "diag_complete", "failed",
})

# States during which it's useful to also show the per-radio info (bootloader
# keys, connector type, notes from radios.json) beneath the hint body.
RADIO_INFO_STATES = frozenset({
    "no_firmware", "no_handset", "ready_flash", "ready_dryrun", "batch_ready",
})

# Which column controls should be enabled at a given moment. The frame maps
# these booleans onto the actual widgets.
WorkflowGates = namedtuple("WorkflowGates", ["download", "handset", "flash"])


def compute_hint_state(terminal_state, busy, firmware_ready, handset_count,
                       busy_state="flashing"):
    """Return the hint-state key for the current workflow situation.

    Priority order (highest first):
      1. A sticky terminal outcome (complete/failed/…) — show it until cleared.
      2. An in-progress operation — show ``busy_state`` (downloading/flashing/…).
      3. No firmware chosen yet — ``no_firmware``.
      4. No handset checked — ``no_handset``.
      5. More than one handset checked — ``batch_ready``.
      6. Otherwise ready for a single flash — ``ready_flash``.
    """
    if terminal_state in TERMINAL_STATES:
        return terminal_state
    if busy:
        return busy_state
    if not firmware_ready:
        return "no_firmware"
    if handset_count == 0:
        return "no_handset"
    if handset_count > 1:
        return "batch_ready"
    return "ready_flash"


def compute_gates(radio_chosen, firmware_ready, handset_ready):
    """Return which column controls should be enabled.

    Workflow tiers:
      * Download needs a real radio selected (Browse is always available).
      * The Handset column unlocks once a firmware file exists.
      * The Flash column unlocks once firmware exists AND a handset is checked.
    """
    return WorkflowGates(
        download=bool(radio_chosen),
        handset=bool(firmware_ready),
        flash=bool(firmware_ready) and bool(handset_ready),
    )


# Reasons check_firmware_file can return (i18n keys under safety.*).
FILE_OK = None
FILE_WRONG_EXTENSION = "safety.file_wrong_extension"
FILE_WRONG_PATTERN = "safety.file_wrong_pattern"


def check_firmware_file(path, radio):
    """Does the chosen firmware file fit the selected radio?

    Returns FILE_OK, FILE_WRONG_EXTENSION (.kdhx vs .BTF against the radio's
    protocol) or FILE_WRONG_PATTERN (basename does not match the radio's
    ``firmware_filename_pattern``). Case-insensitive. No radio: FILE_OK
    (nothing to compare against).
    """
    import fnmatch
    if not radio or not path:
        return FILE_OK
    name = os.path.basename(path).lower()
    want_ext = ".btf" if radio.get("protocol") == "btf" else ".kdhx"
    if not name.endswith(want_ext):
        return FILE_WRONG_EXTENSION
    pattern = (radio.get("firmware_filename_pattern") or "*" + want_ext).lower()
    if not fnmatch.fnmatchcase(name, pattern):
        return FILE_WRONG_PATTERN
    return FILE_OK


# Reasons flash_selection_problem can return (i18n keys under safety.*).
SELECTION_NO_RADIO = "safety.no_radio_body"
SELECTION_VARIANT_UNRESOLVED = "safety.variant_unresolved_body"


def flash_selection_problem(radio, variant_unresolved):
    """Why Flash must refuse the current radio selection, or None.

    A flash needs a resolved radio: without one there is nothing to check the
    file against and the KDH driver would run by default. "Other KDH Radio"
    (id ``generic``) is the explicit choice for a radio that is not listed.
    """
    if radio:
        return None
    if variant_unresolved:
        return SELECTION_VARIANT_UNRESOLVED
    return SELECTION_NO_RADIO


def should_veto_close(busy, busy_state, can_veto):
    """True when a window close must be refused: a flash is writing to a radio
    and the close event can be vetoed (a forced close, e.g. logout, cannot)."""
    return bool(can_veto) and bool(busy) and busy_state == "flashing"
