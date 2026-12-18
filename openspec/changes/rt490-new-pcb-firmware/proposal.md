# RT-490 New PCB Official Firmware — Proposal

## Why

The `rt-490-new` radio entry (Radtel RT-490, new PCB, channel-name editing)
has no download URL, no pinned hash, and "Unknown — check manual" for its
bootloader keys. Radtel's official download page now lists a package for it.

Research (2026-12-18):

- https://www.radtels.com/pages/software-download lists "Radtel RT-490 New PCB
  update firmware for manually adding channel name editing" at
  https://cdn.shopify.com/s/files/1/0564/8855/8800/files/rt-490gps_update_with_channel_name_edit_by_manual.rar
  and notes it is "Not consistent for old PCBs". The same page lists "Radtel
  RT-490 Old PCB Firmware V1.03" (already our `rt-490` entry).
- The .rar (SHA-256 `1a86a1ce0ae64a5e52bc37d2ad3e5185b1ad20fd26d8c3fd548eebea10efff45`,
  143212 bytes) contains `rt-490gps_AT_20230616_2_v1.0.7.kdhx`,
  `Radtel RT-490 Bootloader Pro.exe`, and `read ME.png`. The readme says: hold
  P1+OK while powering on until the green LED shows, then click upgrade; "if
  radio can't power on after upgrade, please try with another upgrade file No.2".
- Nothing establishes whether v1.0.7 is older or newer than the v1.23a /
  v1.24a / v1.25a builds our notes currently recommend. The two numbering
  schemes (three-part vs two-part with letter) are not known to be comparable.
- The bootloader keys come from Radtel's readme only; not confirmed on hardware.

A second problem: `firmware_version.py` only parses `major.minor[letter]`, so
`1.0.7` does not parse, and the filename `..._20230616_2_v1.0.7.kdhx` would
mis-extract. A naive three-part parser would also make the app claim v1.0.7 is
"older" than a flashed 1.25a, which is unsubstantiated.

## What Changes

1. `firmware_manifest.json` `rt-490-new`: URL, pinned SHA-256, version `1.0.7`,
   release notes that state the package is for new PCBs only and that its
   relation to v1.23a-v1.25a is unconfirmed.
2. `radios.json` `rt-490-new`: bootloader keys (from Radtel's instructions) and
   notes mentioning the official package, without saying "only" or implying
   it is the latest. The old-PCB / V2.11A brick warning stays. `tested` stays false.
3. Seven translation catalogs updated to the new English meaning.
4. `firmware_version.py`: parse three-part versions, letter suffix sorts
   between a patch and the next patch, extract `1.0.7` from the filename (not
   the date), and report `None` ("not comparable") when comparing a two-part
   version to a three-part one so the UI never claims newer/older across schemes.
5. Tests, CHANGELOG, VERSION bump to 26.12.1.

## Impact

- RT-490 new-PCB users get a one-click, hash-verified download of Radtel's
  official package. The app does not claim it is the newest firmware.
- `parse_version` now returns a 4-tuple; the only consumers are in-repo.
