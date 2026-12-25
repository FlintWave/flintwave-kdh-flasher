# Flash Safety Gaps: Tasks

- [x] 1. Research (TUF trusted-root bootstrap, pip hash-checking, try/finally) and this change
- [x] 2. Flash refuses with no radio selected (`flash_selection_problem`), translated message; test
- [x] 3. Bundle `firmware_manifest.json` (build.spec datas), fallback in `fetch_manifest`, refuse unpinned downloads; tests
- [x] 4. `flash_thread` / `flash_thread_btf`: pre-try code moved into the guarded region; test
- [ ] 5. On hardware, settle whether a KDH bootloader rewrites or appends a chunk resent after a timeout; then decide whether the timeout resend stays
- [x] 6. Log line when a chunk is resent after a timeout (behaviour unchanged); test
- [x] 7. Translations for the three new strings in all eight catalogs (machine-translated, unreviewed)
- [x] 8. `openspec validate flash-safety-gaps --strict`
