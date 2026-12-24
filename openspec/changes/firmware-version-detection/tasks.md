# Firmware Version Detection and Rollback — Tasks

- [x] Research (CHIRP drivers, vendor posts, repo protocol code)
- [x] OpenSpec proposal, design, spec delta
- [ ] 1. Capture real traffic: log handshake reply data field in bootloader mode (radios.json `tested` owners) and clone-mode `F`/`M`/block `0x1EC0` replies from BF-F8HP Pro, RT-470, A36plus
- [ ] 2. `radios.json`: add `version_read`, `clone`, `version_read_verified`, `version_screen_hint`; schema test
- [ ] 3. `radio_version.py`: allow-listed read-only IO, `InstalledVersion`, `read_installed_version`
- [ ] 4. `FakeCloneRadio` in `mock_bootloader.py` per family; unit and safety tests
- [ ] 5. Comparison policy module and table-driven tests (equal, newer, older, incomparable, unknown)
- [ ] 6. GUI: read step, fallback prompt with hints, default-Cancel equal and older dialogs
- [ ] 7. Replace last-flashed same/older dialogs with the policy (no change when only the record exists)
- [ ] 8. `firmware_manifest.py`: parse and validate `older_versions`; old-accessor compatibility test
- [ ] 9. Collect and hash older bundles (BF-F8HP Pro V0.33, V0.44, V0.52; others as found); confirm URLs stay live; publish in `firmware_manifest.json`
- [ ] 10. Rollback chooser and confirmation dialog; accessibility pass (keyboard, focus, text-only state)
- [ ] 11. Translation keys in all eight catalogs
- [ ] 12. README, USAGE, CHANGELOG, VERSION
- [ ] 13. Flip `version_read_verified` per radio after hardware capture
- [ ] 14. `openspec validate firmware-version-detection --strict`; archive when done
