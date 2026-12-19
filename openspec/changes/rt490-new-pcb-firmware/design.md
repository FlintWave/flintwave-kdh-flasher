# RT-490 New PCB Official Firmware — Design

## Download path

`cdn.shopify.com` is already in `ALLOWED_DOMAINS`. The manifest entry supplies
URL and SHA-256; `download_and_extract` verifies the hash, then
`extract_kdhx(..., "*.kdhx")` picks files by basename, ignoring the .exe and
.png. The bundle holds exactly one .kdhx, so `select_firmware_file` accepts it.
`radios.json` keeps `firmware_url: null` for this entry: the URL comes only
from the pinned manifest, so offline operation never downloads unpinned data.

The scraper pattern for `rt-490` (old PCB) matches `rt.?490` URLs, which
includes this new-PCB file. Its name carries no version, so
`extract_version_from_filename` returns None and the scraper skips it. A test
pins this so the old-PCB entry can never be handed the new-PCB package.

## Version handling

`parse_version` returns `(major, minor, patch, alpha)`; two-part versions have
patch 0 (`1.27a` -> `(1, 27, 0, 1)`). The letter is the last element, so
`1.0.7 < 1.0.7a < 1.0.8`.

Callers (all in-repo): `gui_flash.py` (older-than-last-flashed warning; "is
latest / newer available" log), `firmware_manifest.py` (scraped vs manifest
choice, best-of-scrape), `is_newer`. Radtel's two schemes (`1.25a`, `1.0.7`)
have no established ordering, so `compare_versions` returns `None` when one
side is two-part and the other three-part. Callers treat `None` as "no
statement": no "older" warning, no "newer available" log, scraped result does
not displace the manifest, `is_newer` is False. Unparseable input keeps the
old behavior (sorts as oldest) so other radios are unchanged.

Filename extraction accepts an optional third numeric component; the `v`
pattern runs first, so the date `20230616` is never read as a version.

## Bootloader keys

Taken from Radtel's readme and labelled as such; not hardware-confirmed. The
entry stays `tested: false`.
