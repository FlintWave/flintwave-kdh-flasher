# Flash Safety Gaps — Proposal

## Why

After flash-safety-fixes (v26.12.4), four gaps remain where the app can flash
a file nobody checked, download firmware with no hash pin, get stuck "busy",
or resend a firmware chunk without leaving a trace in the Log.

## What changes

1. **Flash needs a radio.** With no radio selected, Browse + Flash used to run
   the KDH driver with no file check. Flash now refuses with a translated
   message; "Other KDH Radio" stays the explicit choice for an unlisted radio.
2. **Downloads always have a pin.** The repository's `firmware_manifest.json`
   ships inside the app (PyInstaller datas; source and git installs read the
   checkout) and is the fallback when neither a fetched nor a cached manifest
   is available. A fetched manifest still wins. A Download with no SHA-256 pin
   is refused with a message instead of downloading unverified firmware. The
   scraped-notice and Browse paths are unchanged.
3. **No stuck busy state.** Code that ran in `flash_thread` and
   `flash_thread_btf` before their `try` block now runs inside the guarded
   region, so an exception there still releases the port guard and `_busy`.
4. **KDH chunk resend after a timeout is logged.** Behaviour is unchanged (it
   works on real radios); the Log now says when a chunk was resent. Whether
   the bootloader rewrites or appends a resent chunk is left as an open task.

## Impact

gui_flash.py, gui_workflow.py, gui_download.py, firmware_manifest.py,
flash_firmware.py, build.spec, translations (3 new keys, all 8 catalogs,
machine-translated), tests.py.
