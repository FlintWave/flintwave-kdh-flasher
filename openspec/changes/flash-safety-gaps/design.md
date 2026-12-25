# Flash Safety Gaps — Design

## Research

- TUF specification, client workflow: a client starts from trusted metadata
  shipped with it, so it is never without a trust anchor
  (https://theupdateframework.github.io/specification/latest/#detailed-client-workflow).
  The bundled firmware manifest plays that role for firmware pins: it is the
  starting point, and newer fetched data replaces it.
- pip hash-checking mode refuses to install anything without a hash once
  hashes are in use, rather than falling back to unverified downloads
  (https://pip.pypa.io/en/stable/topics/secure-installs/). Same rule here: no
  pin, no download.
- Python `try`/`finally`: only statements inside the `try` suite are covered
  by its `finally` clause
  (https://docs.python.org/3/reference/compound_stmts.html#the-try-statement),
  so setup that can raise belongs inside it.

## Decisions

1. `gui_workflow.flash_selection_problem(radio, variant_unresolved)` is a pure
   function returning an i18n key (`safety.no_radio_body`,
   `safety.variant_unresolved_body`) or None; `on_flash` shows it and stops
   before any dialog, job or port guard.
2. `firmware_manifest.load_bundled_manifest()` reads `firmware_manifest.json`
   next to the module (inside `_MEIPASS` for frozen builds; the Flatpak wraps
   the same binary). `fetch_manifest()` returns fetched, else cached, else
   bundled. `download_thread` refuses when `expected_sha256` is still empty
   after the manifest lookup, logging `safety.download_no_pin` with the
   radio's firmware page.
3. `flash_thread`: the job unpack and the BTF hand-off check sit in a small
   guarded block that calls `_end_worker_early` (logs, sets failed, clears
   `_busy`, releases the guard, re-enables buttons). The derivations
   (radio name, id, file version, row status) moved into the main `try`, with
   defaults set before it for the failure path. `flash_thread_btf` likewise.
4. `send_command` gains optional `log` and `chunk_index` arguments; on a
   timeout retry of `CMD_UPDATE` it logs "Chunk N resent after a timeout".
   `flash_to_port` passes its log callback. Retry count and timing unchanged.

## Not verified

- On-hardware behaviour of a resent chunk (rewrite in place vs append). Task 5
  stays open.
