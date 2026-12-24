# Firmware Version Detection and Rollback — Design

## Capability flag in radios.json

New optional keys on each radio entry; absent means `none`, so older data stays
valid and older app versions ignore them.

- `version_read`: `"clone_ident"` | `"clone_block"` | `"none"`.
- `clone`: object with `magic` (ASCII), `baud`, and for `clone_block` the
  `block_addr`, `offset`, `length`; for `clone_ident` a `fingerprints` map from
  hex string to version string.
- `version_read_verified`: boolean, default `false`. The GUI only runs the
  automatic query when it is `true`; unverified entries are used only through an
  opt-in "Try reading from radio (experimental)" button and the result is labelled
  as unconfirmed.
- `version_screen_hint`: translation key naming the on-radio instructions
  (`bf-f8hp-pro`: Menu > Radio Info). Absent means the generic wording.

Initial data: RT-470 and A36plus `clone_ident`, `verified: false`; everything
else `none`. Review against current CHIRP (2026-12-24) found the UV-17Pro family
(BF-F8HP Pro, UV-25) does not use the UV-5R `0x1E80`/`0x1EC0` `S` block reads
(`baofeng_common.py`); it reads with `R` frames, needs a model-specific `SEND!`
frame, and its F8HP Pro `M` reply is 6 bytes. Those radios ship `none` until a
read is designed from that driver and captured on hardware. `clone_block` stays
in code, covered by a test fixture only. Fingerprint tables
live in `radios.json` so contributors can extend them by PR; the CHIRP comment
values from the proposal seed the first entries, with the source noted.

## Module `radio_version.py` (no wx)

- `read_installed_version(radio, port, io=None, log=None) -> InstalledVersion | None`.
  Never raises on timeout or bad reply; returns `None`. Raises only
  `PermissionError` (same contract as `probe_port`).
- `InstalledVersion`: `version` (str or None), `source` (`"clone"`, `"user"`,
  `"last_flashed"`), `confidence` (`"read"`, `"table"`, `"entered"`, `"recorded"`),
  `raw` (hex, for logs and test reports).
- Read-only guard: `SAFE_BYTES` allow-list; `_send(io, data)` raises
  `ValueError` if the first byte is not allowed for the active method. Always
  sends the family exit byte in a `finally`, then closes the port.
- Limits: 3 ident attempts, 3 s total, DTR/RTS not toggled.
- `io` is an injectable serial-like object so tests never need hardware.

## Flow

1. User picks a radio and a firmware file (or latest). Before the bootloader steps,
   if `version_read` is not `none` and verified, show "Reading installed version
   (radio must be on and in normal mode)" with Skip.
2. Result sources in priority order: read from radio, user entry, last-flashed
   record (labelled as such). Anything else is "unknown".
3. Fallback prompt when nothing was read: text field "Version shown on your radio
   (optional)" with the per-radio hint, buttons Continue and Skip. Input is
   validated through `firmware_version.parse_version`; an unparseable string is
   kept verbatim for display but compares as incomparable.
4. Compare with `firmware_version.compare_versions(selected, installed)`.

## Comparison policy

| Result of compare(selected, installed) | Default behaviour |
|---|---|
| selected newer (1) | Normal flash. |
| equal (0) | Do not flash. Dialog: "Your radio already has X. Flashing it again changes nothing." Buttons: Cancel (default), Flash anyway. |
| selected older (-1) | Do not flash by default. Dialog explains it would be a downgrade; Cancel (default) or Continue to the rollback confirmation. |
| `None` (different numbering scheme) | No claim. Say "Cannot compare 1.25a with 1.0.7"; proceed with the normal confirmation. |
| installed unknown | No check; today's behaviour, plus the existing last-flashed dialogs. |

"Flash anyway" for equal is an explicit repair path and needs no rollback
wording. The existing last-flashed comparison in `gui_flash.py` is replaced by this
policy with the same resulting dialogs when only the record is known, so users
without a readable radio see no change.

Messages state the reason in text and name both versions and their source
("read from radio" / "you entered" / "recorded by this app"). No colour-only state.

## Rollback path

A "Install a different version / roll back" control next to Download, opening a
chooser listing the manifest's `older_versions` for the selected radio (version,
notes, date if present) plus "Use a file from disk" (existing). Selecting an
older entry downloads it through the existing pinned-hash path
(`firmware_download`), then the confirmation dialog shows:

- Title "Install an older version?"; body: installed X (source), chosen Y; vendor
  does not promise downgrades; settings made on a newer version may not load or may
  reset; keep a CHIRP/CPS backup first; this will not be undone by the app.
- The user must type the chosen version string (or tick "I understand" plus a
  default-Cancel button; final wording left to the owner, see open questions).

Hardware-variant guards (`variant_group`, multi-file guard) apply unchanged. The
hash check is not skippable for manifest entries.

## Manifest schema extension (backward compatible)

`manifest_version` stays 1. Existing top-level fields per radio remain the latest
release and are the only ones old apps read. New optional key:

```
"older_versions": [
  {"version": "0.44", "url": "...", "sha256": "...", "notes": "...", "date": "2025-04"}
]
```

Rules: entries are pinned exactly like the current one (https URL, 64-hex SHA-256,
same validation in `firmware_manifest.py`); unknown keys ignored; a malformed entry
is dropped with a log line, never aborts the manifest; the list is sorted newest
first by `compare_versions` when comparable. Old apps ignore the key (verified by a
test that feeds a new manifest to the old accessor).

## Tests

- `FakeCloneRadio` (in `mock_bootloader.py`): parametrised per family (magic,
  baud, ACK byte, `F` reply, block store, exit byte); records every byte received.
- Unit: read via `clone_block` returns the 14-byte string; `clone_ident` maps
  known fingerprints and returns `None` for unknown or the ambiguous
  `00 00 00 42 00 20 F0 04` without a model hint; wrong magic, silence, partial
  reply, CRC-free garbage all return `None`.
- Safety: the fake asserts that no byte outside `SAFE_BYTES` ever arrives and that
  the exit byte is sent on every path including exceptions.
- Policy: table-driven tests of every row above including `None` scheme mismatch.
- Manifest: new schema parses; bad entry dropped; old accessor unaffected.
- GUI: policy dialogs through the existing dialog test seams; manual wx run on a
  real display (task list).
- Hardware: a captured session from each of BF-F8HP Pro, RT-470, A36plus flips
  `version_read_verified` to true.

## Translations and docs

New keys in all eight catalogs; USAGE "Firmware Version Checking" rewritten (it
currently says reading is impossible); README, CHANGELOG, VERSION bump.
