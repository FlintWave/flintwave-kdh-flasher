# Contributing to FlintWave Flash

Contributions welcome — new radio definitions, bug fixes, test reports from
real hardware, and translation review.

## Before you open a PR

Run the test suite — it is the same gate CI runs on Linux, Windows, and macOS:

```bash
python3 tests.py              # Linux without a display: xvfb-run -a python3 tests.py
```

Keep a PR to one topic, and say in the description what you tested and on what
hardware/OS. If you flashed a radio, paste the log — it is the evidence a
maintainer uses to set `tested` flags.

## Adding a radio

Radio definitions live in `radios.json` (the field template is in
[USAGE.md](USAGE.md#adding-new-radios)). A radio PR is data-only: no Python
changes should be needed for a radio that uses the KDH bootloader.

1. **Add the entry above the `generic` ("Other KDH Radio") entry.** Pick a
   short lowercase `id` — ids are permanent; never rename or remove one.
2. **`tested` is `true` only after a real, successful flash with this tool.**
   Include the flash log in the PR. Otherwise leave it `false`; users then get
   the untested-radio warning before flashing.
3. **`bootloader_keys` must be exact.** It is safety-critical: write the key
   combination as you actually performed it, using the button names printed
   on the radio or in its manual (SK1, SK2, PTT…).
4. **Warn about hardware variants in `notes`.** If the model name is shared by
   versions with different firmware (power levels, PCB revisions, regional
   builds), say which one you flashed and that the others are unconfirmed.
   Flashing another variant's firmware can brick a radio.
5. **`firmware_page` must be the manufacturer's own page.** Leave
   `firmware_url` as `null` unless you are also adding a pinned download: a
   non-null URL needs a `firmware_manifest.json` entry with a SHA-256 and a
   host in `ALLOWED_DOMAINS` (`firmware_download.py`) — tests enforce both.
6. **Add the three translated keys to every catalog** in `translations/`:
   `radio.<id>.bootloader_keys`, `radio.<id>.connector`, `radio.<id>.notes`.
   Machine translation is fine (say so in the PR), but each must say the same
   thing as the English in `radios.json`, and must not be a copy of it. If
   you later edit the English, update the translations in the same PR.
7. **Add a row to the README "Supported Radios" table.**

Already flashed a radio that is listed as untested? No PR needed — use the
in-app test-report offer after the flash, or open an issue with the log.

## Code changes

There is no formatter or linter gate for Python; match the surrounding code.

- **Style:** PEP 8, 4-space indents, double-quoted strings, `snake_case`.
  Comments explain *why* (a hardware quirk, a platform workaround), not what.
- **Dependencies:** standard library plus `pyserial`, `requests`,
  `rarfile`, `wxPython`, and `cryptography` (only for checking the signature
  of app updates) only. Please open an issue before adding another.
- **Keep logic out of the wx frame.** Protocol code lives in the drivers
  (`flash_firmware.py`, `flash_btf.py`); GUI behaviour lives in the focused
  `gui_*.py` modules as pure functions or controllers that can be tested
  headlessly. `gui_main.py` should only wire things together.
- **Add tests with the change** in `tests.py`. Flash-path changes should be
  covered against `mock_bootloader.py` — never require real hardware in tests.
- **User-facing strings go through `i18n`.** Add the English to
  `translations/en.json` and a translation to each other catalog.
- **Firmware safety is not negotiable:** downloads stay HTTPS-only, on the
  domain allowlist, and SHA-256 pinned; the flasher never guesses between
  multiple firmware files.
- **Versions** are `YY.MM.N`; maintainers bump `VERSION` in `version.py`
  (the only place it is written) and write the `CHANGELOG.md` section at
  release time. The release workflow refuses a tag that is not `v` + that
  value. Workflow changes must pass `actionlint`.
- **Build dependencies** for the release binaries are locked with hashes in
  `packaging/requirements-build.txt`. To change one, edit
  `packaging/requirements-build.in` and regenerate the lock with the command
  at the top of that file.

## Translations

### How translation works

FlintWave Flash ships with English bundled and 7 downloadable languages:

| Language | Code | Notes |
|---|---|---|
| Chinese (Simplified) | `zh-CN` | |
| French | `fr` | |
| German | `de` | |
| Italian | `it` | |
| Spanish | `es` | |
| Arabic | `ar` | right-to-left layout |
| Russian | `ru` | |

English (`translations/en.json`) is the source of truth for UI strings;
per-radio strings (bootloader keys, connector, notes) have their English
source in `radios.json` and translated overrides keyed
`radio.<id>.<field>` in each catalog. Non-English catalogs download from
GitHub the first time you pick the language and are cached locally.

All 7 non-English catalogs started as **machine translations** and carry
`"reviewed": false` in their `_meta` block until a native speaker has checked
them. The app marks unreviewed languages in the language picker
("machine translated, help review").

### Safety-critical strings — review these first

Some strings carry real user-safety weight. Mistranslation here can make a
user fail to enter bootloader mode, or worse, flash the wrong firmware and
**permanently brick their radio**:

1. **`radio.<id>.bootloader_keys`** — the key-press sequence to enter
   bootloader mode. The intent must survive translation; keep button names
   like "SK1"/"PTT" as-is and translate the surrounding instructions.
2. **`radio.<id>.notes`** — hardware-variant warnings (e.g. the BF-F8HP Pro
   NRF/NRFB split, the RT-490 old/new PCB split). The "these firmware files
   are NOT interchangeable" warning must stay unmistakably clear.
3. **`dialog.confirm_title` / `dialog.confirm_single` /
   `dialog.confirm_batch_*`** — the final pre-flash confirmation dialogs.
   Preserve urgency and the "do not disconnect during flash" instruction.
4. **`dialog.untested_*`** — warnings shown when flashing a radio no one has
   confirmed with this tool yet. The risk must come through.

### How to review

1. **Find your language's tracking issue** — each language has one, labeled
   [`translation-review`](https://github.com/FlintWave/flintwave-kdh-flasher/issues?q=is%3Aissue+label%3Atranslation-review).
   Its checklist shows which key groups still need review. Comment to claim a
   group so work isn't duplicated.
2. **Edit locally** — clone the repo and edit `translations/<code>.json` in a
   text editor. Change only string values, never keys. For `radio.*` fields,
   the English source is in `radios.json`.
3. **Run the gate tests** (optional but recommended):
   ```bash
   python3 tests.py
   ```
   Two tests gate every translation PR: **completeness** (every per-radio
   field must have a key in every catalog) and **no-echo** (a "translation"
   identical to the English source is rejected — don't copy-paste English).
   If a technical term has no translation, keep the term and translate the
   text around it.
4. **Open a PR** — branch `translate/<code>`, link the tracking issue, and
   list the key groups you reviewed in the PR description.
5. **Maintainer closes the loop** — once a language's CRITICAL and IMPORTANT
   groups are native-speaker reviewed, a maintainer sets
   `_meta.reviewed: true`, the picker hint disappears, and the tracking issue
   is closed.

### Catalog format

```json
{
  "_meta": {
    "language": "de",
    "language_label": "Deutsch",
    "reviewed": false,
    "source": "machine"
  },
  "app.title": "FlintWave Flash",
  "radio.bf-f8hp-pro.bootloader_keys": "SK1 + SK2 …"
}
```

`_meta` is housekeeping (stripped at load time). `reviewed: true` asserts a
native speaker checked all strings, the safety-critical ones above included.
