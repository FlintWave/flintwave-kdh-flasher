# Flash Safety Fixes — Tasks

- [x] Research (esptool, avrdude, update verification conventions)
- [x] OpenSpec proposal, design, spec delta
- [x] 1. Stale firmware file: clear on radio change, file/radio match check with override
- [x] 2. Immutable FlashJob passed to workers
- [x] 3. Veto close while flashing
- [x] 4. Updater: busy check, mkstemp, SHA256SUMS verification, git consent, workflow
- [x] 5. Radtel scrape: notice only, background, cached failures
- [x] 6. Shared serial-port guard; poll signature fix
- [x] 7. KDH corrupted reply retried (non-data commands); data chunk stops the flash
- [x] 7b. Review fixes: job built before the port guard; no flash with an unanswered variant question; Download before manifest fetch keeps the hash pin
- [x] 8. BTF missing reply error
- [x] 9. Translations, CHANGELOG, VERSION 26.12.4, metainfo
- [ ] 10. Hardware check: KDH resend after a timeout (same chunk twice); close veto and dialogs on a display
