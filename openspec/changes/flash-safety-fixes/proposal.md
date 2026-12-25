# Flash Safety Fixes — Proposal

## Why

A review found eight ways the app can flash the wrong file, interrupt a flash,
or install an unverified binary. A wrong or interrupted flash can leave a radio
unbootable, so each one is fixed with a test.

## What changes

1. Clear the chosen firmware file when the resolved radio changes, and check the
   file's extension and name pattern against the radio before flashing (override
   dialog, Cancel default).
2. Resolve radio, driver, ports and file once on the GUI thread and pass an
   immutable job to the worker threads.
3. Veto window close while a flash runs, with a translated warning.
4. Updater: no restart while busy, `mkstemp` download path, SHA-256 check
   against a `SHA256SUMS` release asset (published by the release workflow),
   and a Yes/No consent (No default) before `git pull` on git installs.
5. Radtel scraped URLs are never downloaded; the pinned manifest entry is used
   and a newer scraped version is shown as a notice only. The scrape runs in
   the background manifest fetch and failures are cached.
6. One shared serial-port guard so probe, flash, diagnostics, dry run and
   version read never open ports at once; poll signature committed only when
   a refresh ran.
7. KDH: a corrupted reply (CRC, length, trailer) to a non-data command is
   retried like a timeout; a corrupted reply to a data chunk stops the flash,
   because the protocol does not show whether a resent chunk is rewritten in
   place or appended.
8. BTF: a missing reply raises a clear "no response at step X" error instead
   of a formatting crash.

## Research (2026-12-24)

- esptool documents corrupted serial frames ("Invalid head of packet") as a
  normal link fault and recommends retrying; its per-packet checksum is weak, so
  it verifies flash with MD5 afterwards. A user report shows two processes
  opening the same COM port corrupts SLIP traffic, which is the failure fix 6
  prevents. https://docs.espressif.com/projects/esptool/en/latest/troubleshooting.html ,
  https://docs.espressif.com/projects/esptool/en/latest/advanced-topics/serial-protocol.html ,
  https://github.com/espressif/esptool/issues/182 ,
  https://forum.arduino.cc/t/programming-of-esp8266-mini-with-arduino-2-3-does-not-work/1452130
- avrdude verifies after every write by default (`-V` disables it): verifying
  what is installed is the default for flashing tools.
  https://man.archlinux.org/man/avrdude.1.en
- Update installers (electron-updater `latest.yml` sha512, GitHub release
  checksum files) verify a downloaded binary against a published digest before
  installing; we follow the `SHA256SUMS` convention, and fall back to a link
  when it is missing.

## Impact

gui_main, gui_flash, gui_download, gui_handset, gui_workflow, updater,
firmware_manifest, flash_firmware, flash_btf, mock_bootloader, tests,
translations, release workflow. Asset names are unchanged.
