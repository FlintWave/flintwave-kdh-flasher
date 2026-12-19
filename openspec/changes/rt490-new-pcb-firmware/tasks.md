# RT-490 New PCB Official Firmware — Tasks

- [x] Research Radtel page and package contents (see proposal.md)
- [x] firmware_version.py: 4-tuple parse, 3-part versions, letter suffix, filename extraction
- [x] compare_versions returns None across schemes; update callers (gui_flash.py, firmware_manifest.py)
- [x] firmware_manifest.json rt-490-new: URL, SHA-256, version, release notes
- [x] radios.json rt-490-new: bootloader_keys and notes
- [x] Seven translation catalogs updated
- [x] Tests in tests.py (version regression, cross-scheme, manifest entry, scraper isolation, extraction)
- [x] CHANGELOG v26.12.1 and VERSION bump in three files
- [x] `openspec validate rt490-new-pcb-firmware --strict`
- [ ] Hardware confirmation of bootloader keys and firmware (needs an owner with the radio; keep tested=false)
