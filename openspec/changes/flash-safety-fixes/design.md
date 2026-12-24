# Flash Safety Fixes — Design

- **File/radio match** (`gui_workflow.check_firmware_file`): pure function of
  basename and radio dict. Extension must be `.btf` for `protocol: btf`, else
  `.kdhx`; basename must match `firmware_filename_pattern` (case-insensitive
  fnmatch). Mismatch returns a reason key; `on_flash` shows
  `show_version_decision_dialog` (Cancel default). DownloadController records
  the radio id a file was chosen for; `sync_file_to_radio` clears the path,
  with a log line, when the resolved id changes.
- **FlashJob** (`gui_flash.FlashJob`, namedtuple): radio, driver, firmware
  path, ports `((idx, device, cable), ...)`, latest version. Built by
  `make_job` on the GUI thread; workers read only the job.
- **Close veto** (`gui_workflow.should_veto_close`): veto when busy flashing and
  the event can be vetoed.
- **Updater**: `updater.fetch_expected_sha256(release, name)` reads
  `SHA256SUMS`; `verify_sha256` compares. Missing or mismatched: delete the
  download and show the "update available" link. `_do_restart` shows the
  restart button instead of restarting while busy. Git installs ask first.
- **Scrape**: `firmware_manifest.refresh_scraped_hints()` runs in the
  background fetch, caches results and failures (`SCRAPE_FAILURE_TTL`).
  `get_radio_firmware_info` and `get_scraped_hint` are pure reads.
- **PortGuard** (`gui_handset.PortGuard`): non-blocking lock owned by the
  frame (`frame.port_guard`). Probe takes it in `refresh_ports`; on_flash /
  on_diag / on_dry_run / on_read_version take it before starting a worker and
  the worker releases it. Action widgets are disabled synchronously.
- **KDH corrupted reply**: `send_command` catches `ValueError` from
  `read_response_polling`, flushes input and retries within `retries`.
- **BTF missing reply**: `_require_reply(result, step)` raises `TimeoutError`.

Review change: a corrupted reply to CMD_UPDATE (data chunk) is not resent.
The radio most likely wrote the chunk, and nothing in the code or protocol
notes shows whether the bootloader places a chunk by its seed or appends, so
the flash stops instead. Retries on timeouts (pre-existing) carry the same
unknown and need a hardware check.
