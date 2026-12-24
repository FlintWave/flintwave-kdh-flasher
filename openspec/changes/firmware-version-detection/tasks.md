# Firmware Version Detection and Rollback — Tasks

- [x] Research (CHIRP drivers, vendor posts, repo protocol code)
- [x] OpenSpec proposal, design, spec delta
- [ ] 1. Capture real traffic: log handshake reply data field in bootloader mode (radios.json `tested` owners) and clone-mode `F`/`M`/block `0x1EC0` replies from BF-F8HP Pro, RT-470, A36plus
- [x] 2. `radios.json`: add `version_read`, `clone`, `version_read_verified`, `version_screen_hint`; schema test
- [x] 3. `radio_version.py`: allow-listed read-only IO, `InstalledVersion`, `read_installed_version`
- [x] 4. `FakeCloneRadio` in `mock_bootloader.py` per family; unit and safety tests
- [x] 5. Comparison policy module and table-driven tests (equal, newer, older, incomparable, unknown)
- [ ] 6. GUI: read step, fallback prompt with hints, default-Cancel equal and older dialogs (implemented in gui_flash/gui_dialogs/gui_columns; wx not available in the build env, so not yet run on a display)
- [ ] 7. Replace last-flashed same/older dialogs with the policy (no change when only the record exists) (implemented in gui_flash.on_flash; policy covered by tests, dialogs not yet run on a display)
- [x] 8. `firmware_manifest.py`: parse and validate `older_versions`; old-accessor compatibility test
- [ ] 9. (schema shipped with empty `older_versions`; BTECH V0.33/V0.44 bundles download but hold a single BTECH_V0.xx .kdhx that does not match the NRF_ONLY_/NRFB_ONLY_ patterns, V0.52 URL not found; nothing published until hardware owner confirms) Collect and hash older bundles (BF-F8HP Pro V0.33, V0.44, V0.52; others as found); confirm URLs stay live; publish in `firmware_manifest.json`
- [ ] 10. (implemented: chooser, confirmation with checkbox, default Cancel; manual accessibility pass on a display pending) Rollback chooser and confirmation dialog; accessibility pass (keyboard, focus, text-only state)
- [x] 11. Translation keys in all eight catalogs
- [x] 12. README, USAGE, CHANGELOG, VERSION
- [x] 15. Adversarial safety review: Baofeng clone_block entries set to `none` (CHIRP mismatch); user-entered versions validated
- [ ] 16. Design a UV-17Pro family read from `baofeng_uv17Pro.py` (R frames, SEND! frame, encryption) and capture it on hardware before shipping any Baofeng read
- [ ] 13. Flip `version_read_verified` per radio after hardware capture
- [ ] 14. `openspec validate firmware-version-detection --strict`; archive when done
