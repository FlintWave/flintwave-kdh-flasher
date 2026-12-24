# flash-safety — Spec Delta

## ADDED Requirements

### Requirement: Firmware file SHALL match the selected radio

The app SHALL clear the chosen firmware file when the resolved radio changes and
SHALL warn, with Cancel as default, before flashing a file whose extension or
name does not match the radio.

#### Scenario: NRF file with NRFB radio

- **WHEN** the file is `NRF_ONLY_V0.52.kdhx` and the radio pattern is `NRFB_ONLY_*.kdhx`
- **THEN** the flash SHALL NOT start unless the user explicitly overrides

### Requirement: Closing SHALL NOT interrupt a flash

The app SHALL refuse to close while a flash is in progress.

#### Scenario: Close during flash

- **WHEN** the user closes the window while a flash runs and the close can be vetoed
- **THEN** the close SHALL be vetoed and a warning shown

### Requirement: Updates SHALL be verified before install

The updater SHALL verify a downloaded update against the release's SHA256SUMS before installing it, and SHALL ask before a git pull.

#### Scenario: Missing or mismatched checksum

- **WHEN** the release has no `SHA256SUMS` or the digest differs
- **THEN** the update SHALL NOT be installed and the update link SHALL be shown

### Requirement: Only hash-pinned firmware SHALL be auto-downloaded

Firmware downloads SHALL use only hash-pinned manifest entries.

#### Scenario: Newer scraped Radtel version

- **WHEN** radtels.com lists a newer version than the manifest
- **THEN** the download SHALL use the pinned manifest entry and the newer version SHALL appear only as a notice

### Requirement: Serial operations SHALL NOT overlap

No two operations SHALL open serial ports at the same time.

#### Scenario: Flash during probe

- **WHEN** a probe holds the port guard
- **THEN** flash, diagnostics, dry run and version read SHALL refuse to start

### Requirement: Flashers SHALL fail cleanly on bad replies

Flashers SHALL retry corrupted replies to non-data commands within the retry budget, SHALL stop (never resend) when the reply to a firmware data chunk is corrupted, and SHALL raise a clear error when a reply is missing.

#### Scenario: One corrupted KDH reply

- **WHEN** one reply to a handshake, package-count or end command fails CRC
- **THEN** the command SHALL be retried and the flash SHALL succeed

#### Scenario: Corrupted KDH reply to a data chunk

- **WHEN** the reply to a firmware data chunk fails CRC
- **THEN** the flash SHALL stop with an error and the chunk SHALL NOT be resent

#### Scenario: Silent BTF radio

- **WHEN** the BTF radio stops replying
- **THEN** a TimeoutError naming the step SHALL be raised
