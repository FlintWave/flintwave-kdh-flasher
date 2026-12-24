# Firmware Version Detection and Rollback — Proposal

## Why

The app cannot tell which firmware a radio runs. `USAGE.md` says the KDH bootloader
"does not support reading the current firmware version", so the only guard is the
app's own last-flashed record (`gui_flash.py`, same/older dialogs). A radio flashed
by CPS, a friend or another computer is invisible, and the app will happily
re-flash the version already installed or push an older file with no warning that
makes sense. The owner wants three things:

1. Detect the installed version where the hardware lets us.
2. By default, do not flash when the radio has the current or a newer version.
3. Still allow a deliberate rollback to an older release.

## What changes

- Per-radio capability field `version_read` in `radios.json` (`clone_ident`,
  `clone_block`, `bootloader`, `none`) that says how the version can be read.
- A new pure module `radio_version.py` (no wx) with read-only queries per method,
  a fingerprint-to-version table, and a result type
  `InstalledVersion(version, source, confidence)`.
- A fallback prompt: when nothing can be read, ask the user to type the version
  shown on the radio, with per-radio instructions where known, or skip.
- A comparison policy built on `firmware_version.compare_versions`.
- An explicit "Install a different version / roll back" path.
- Manifest schema extension: an optional `older_versions` list per radio, pinned
  with SHA-256 like the current entry, ignored by old app versions.
- Tests using `mock_bootloader.py` plus a new fake clone-mode responder.

## Research (2026-12-24)

### Finding 1: the KDH bootloader has no known version query

Read in this repo, not assumed:

- `flash_firmware.py`: the only commands are `CMD_HANDSHAKE` 0x01 (payload
  `BOOTLOADER`), `CMD_UPDATE` 0x03, `CMD_UPDATE_DATA_PACKAGES` 0x04, `CMD_INTO_BOOT`
  0x42, `CMD_UPDATE_END` 0x45. `probe_port` and `send_command` check only the
  args/ACK byte and discard the response data field.
- `flash_btf.py` (RT-950 Pro): `CMD_VERSION` 0x0A carries the string `BOOTLOADER_V3`
  from us to the radio. That is a protocol-version handshake, not a firmware
  version; the reply is an ACK/result byte only.
- `mock_bootloader.py` answers with an empty data field, mirroring what we have
  seen from real radios.

Open item: nobody has logged whether a real bootloader puts bytes in the
handshake reply data field. Task 1 adds a capture. Until a capture shows otherwise,
`bootloader` is not used as a method for any radio, and the bootloader version, if
present, would describe the bootloader and not the application firmware anyway.

### Finding 2: normal (clone) mode exposes version-related data on some families

The vendor CPS reads and writes settings over a "clone" serial protocol that the
radio speaks when it is powered on normally, before bootloader mode. CHIRP
(https://github.com/kk7ds/chirp) reimplements it:

- **UV-17Pro family (BF-F8HP Pro, UV-25 Plus/Pro).**
  `chirp/drivers/baofeng_uv17Pro.py`: ident magic is a 16-byte string (BF-F8HP-PRO:
  `PROGRAMBF5RTECHU`, UV-17Pro: `PROGRAMBFNORMALU`) at 115200 baud; the radio answers
  `0x06`; then magics `0x46` (16-byte reply) and `0x4D` complete the handshake
  (https://github.com/kk7ds/chirp/blob/master/chirp/drivers/baofeng_uv17Pro.py).
  The class sets `_fw_ver_start = 0x1EF0`, and the shared helper
  `chirp/drivers/baofeng_common.py` `_get_radio_firmware_version` reads the block at
  `0x1EC0` (after a dummy read at `0x1E80`) and takes bytes `[48:62]`, which is
  address `0x1EF0` for 14 bytes, as "firmware version"
  (https://github.com/kk7ds/chirp/blob/master/chirp/drivers/baofeng_common.py).
  The UV-17Pro driver does not call that helper, so the field's content on
  UV-17Pro-family radios is unverified. The comment there that new radios return
  bad data unless a block outside `0x1EC0` is read first applies to the UV-5R
  family and may or may not apply here.
- **JC-8810 family (Radtel RT-470, Talkpod A36plus).**
  `chirp/drivers/mml_jc8810.py` `_enter_programming_mode`: send `_magic`
  (`PROGRAMJC81U` for RT-470, `PROGRAMJC37U` for A36plus) at 57600 baud, expect
  `0x06`, send `F`, read 8 bytes. The 8-byte reply is a build-dependent
  fingerprint and the driver comments map values to firmware: RT-470 original PCB
  `00 00 00 3A 00 20 E8 04` = 1.25A, `... 42 00 20 EC 04` = 1.27A; PCB2
  `00 00 00 28 00 20 D4 04` = 2.00, `... 2C 00 20 D8 04` = 2.11A,
  `... 36 00 20 DC 04` = 2.13A; A36plus `... 5A 00 20 08 05` = 1.18,
  `... 9E 00 20 0C 05` = 1.22, `... FA 00 20 40 05` = 1.4, `... 9C 00 20 04 05` = 1.26
  (https://github.com/kk7ds/chirp/blob/master/chirp/drivers/mml_jc8810.py).
  This is a lookup, not a version field, and the table is incomplete: some
  entries carry no version comment and `00 00 00 42 00 20 F0 04` appears under both
  RT-470 and A36plus. The same family shows a reply of `00 00 00 28 00 20 07 00`
  also labelled 2.00. Unknown fingerprints must yield "unknown", never a guess.
- **RT-490 and the JC-8629 family (Socotran JC-8629/FB-8629, Jianpai 8800 Plus,
  Boristone 8RS, Abbree AR-869, HamGeek HG-590, MMLradio 8629).**
  `chirp/drivers/radtel_rt490.py`: magic `PROGROMJJCCU`, 9600 baud, `F` returns
  `01 36 01 80 04 00 05 20`. The driver's own comment says this is the default band
  ranges, which change when the user edits band limits, so it carries no firmware
  information (https://github.com/kk7ds/chirp/blob/master/chirp/drivers/radtel_rt490.py).
  No version field is known. Method: none.
- **RT-950 Pro (BTF).** No clone driver in CHIRP's tree for this model was found
  and the BTF protocol exposes only `CMD_MODEL`, which we send. Method: none.

Searches for a vendor-documented query command returned nothing
(CHIRP issue tracker threads such as https://chirpmyradio.com/issues/10572 and
https://chirpmyradio.com/issues/11980 discuss versions only as user reports).

### Per-radio result

| Radio (radios.json id) | Method | Confidence | Evidence |
|---|---|---|---|
| bf-f8hp-pro, bf-f8hp-pro-nrfb | clone_block: 14 bytes at `0x1EF0` after ident | Low-medium. Address matches the shared Baofeng layout; content unverified on this model | `baofeng_uv17Pro.py` `_fw_ver_start`, `baofeng_common.py` |
| uv-25-pro | clone_block as above (same class family, `UV-25` driver) | Low | same files |
| rt-470 | clone_ident: 8-byte `F` reply mapped through a table | Medium for listed builds (CHIRP comments), none for others | `mml_jc8810.py` |
| a36plus | clone_ident table as above | Medium for listed builds | `mml_jc8810.py` |
| rt-490, rt-490-new | none (reply is band ranges) | High that it carries no version | `radtel_rt490.py` comment |
| socotran-jc8629, socotran-fb8629, jianpai-8800plus, boristone-8rs, abbree-ar-869, hamgeek-hg-590, mmlradio-8629 | none (same driver base as RT-490) | High | `radtel_rt490.py` subclasses |
| rt-950-pro | none | Medium (absence of evidence) | `flash_btf.py` |
| generic | none | n/a | n/a |

Confidence reflects documentation, not a hardware test. No radio was available;
every `clone_*` entry ships disabled until a captured session confirms it
(`version_read_verified: false`, see Design).

### Finding 3: reading the version on the radio's screen

- BF-F8HP Pro: Menu > Radio Info shows the version; BTECH's own update guides use
  it to confirm a flash
  (https://baofengtech.com/btech-launches-firmware-v0-44-for-bf-f8hp-pro-packed-with-smart-enhancements-and-user-friendly-fixes/).
- Other models: searches (RT-470/RT-490 manuals, Talkpod A36plus manual at
  https://cdn.shopify.com/s/files/1/0616/4237/5414/files/A36Plus_8W_Manual_5a55f36c-47ea-4d53-9c71-0a8daf410e17.pdf)
  found no documented power-on key combination that shows the version. UV-13Pro
  users report a bottom-button hold at power-on, unverified for our radios.
  The manual-entry prompt therefore gets per-radio text only for BF-F8HP Pro;
  elsewhere it says "check your radio's manual or the version on the CPS About
  box" and offers Skip.

### Finding 4: rollback and anti-rollback

- No vendor publishes an official downgrade guide. BTECH's V0.53 post says that if
  an update has issues "performing a firmware flash with the correct V0.44
  firmware should resolve them", which treats re-flashing an older release as
  supported in practice
  (https://baofengtech.com/bf-f8hp-pro-firmware-v0-53-is-live-smarter-scanning-better-airband-more-control/).
  Older BTECH bundles (V0.33, V0.44) have their own announcement pages
  (https://baofengtech.com/announcing-the-first-public-firmware-update-for-the-bf-f8hp-pro-firmware-version-v0-33-now-available/,
  https://baofengtech.com/btech-launches-firmware-v0-44-for-bf-f8hp-pro-packed-with-smart-enhancements-and-user-friendly-fixes/);
  whether the old zip URLs stay live must be confirmed per bundle (task 8).
- Baofeng UV-25: one dated bundle (`..._20250526.zip`); no archive found.
- Radtel: the software-download page (https://www.radtels.com/pages/software-download)
  lists current bundles; the RT-470 and RT-490 old/new PCB packages are separate
  files, and the old-PCB RT-490 bundle holds four files. Older builds are known
  from the CHIRP comments (1.18a, 1.25a, 2.11a, 2.13a) but no archive URL is known.
- Talkpod A36plus: manual notes some features exist only from V1.13; no archive
  found. RT-950 Pro firmware lives in a community mirror
  (https://github.com/Hertzz58/Radtel-RT950-Pro-Firmware), which may keep history.
- Anti-rollback: no documentation of rollback counters or version fences was found
  for these bootloaders, and the MCUs in use (Artery AT32 in the RT-950 Pro and
  Cortex-M parts elsewhere) do not need one unless the vendor writes it. Treat the
  absence as "unknown", not "safe": the confirmation dialog says the vendor does not
  promise downgrades and settings may reset or the radio may need a re-flash.
  Settings compatibility is the realistic risk: a codeplug saved on a newer
  version may not load on an older one (CHIRP drivers pin a firmware version for
  this reason, e.g. `UV17Pro` comment "based upon v0.52 firmware").

### Finding 5: risk of talking to the radio in normal mode

- Entry magics are written to the radio at the clone baud (9600, 57600 or 115200
  depending on family), not the 115200 bootloader rate. A wrong baud gives no
  answer or garbage, not damage.
- Clone mode has write commands (write-block frames in the drivers). The
  read-only subset is: magic, `F`, `M`, `R`/read frames, and the exit byte `E`.
  Implementation must be an allow-list of those bytes and refuse anything else in
  code and in tests.
- A radio left in program mode shows a PROGRAM screen and will not accept keys;
  we always send exit and tell the user to power-cycle on any failure.
- Timing: CHIRP sleeps ~50 ms between blocks on UV-5R-family parts and retries
  magic up to 5 times on JC-8810. We cap at 3 tries and a 3 s total budget.
- Mutual exclusion: a radio in bootloader mode ignores clone magics, and a radio in
  normal mode ignores KDH `0xAA` frames. The flow therefore reads first in normal
  mode, then asks the user to enter bootloader mode (existing step), and the probe
  step is unchanged.
- The same cable and port are used. On Linux the existing permission check
  (`serial-permission-check`) already covers access.

## Non-goals

- Changing the flashing protocol, or sending any clone write command.
- Reading or backing up codeplug data. (A settings backup prompt before a
  rollback is a recommended follow-up, not part of this change.)
- Auto-selecting the radio model from the clone ident.
- Guessing a version for unknown fingerprints.
