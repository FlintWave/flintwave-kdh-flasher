# firmware-version-detection — Spec Delta

## ADDED Requirements

### Requirement: Version reading SHALL be read-only and opt-in per radio

The app SHALL read the installed firmware version only for radios whose
`radios.json` entry declares a `version_read` method other than `none` and marks it
verified. The query SHALL send only allow-listed read commands and SHALL send the
family's exit command on every path.

#### Scenario: Radio without a read method

- **GIVEN** the selected radio has `version_read` of `none` or no such key
- **THEN** the app SHALL not open the port for a version query and SHALL offer the manual-entry prompt

#### Scenario: Write command attempted

- **WHEN** code asks the query layer to send a byte outside the allow-list
- **THEN** it SHALL raise an error and nothing SHALL be written to the port

#### Scenario: No reply

- **WHEN** the radio does not answer within three attempts or three seconds
- **THEN** the result SHALL be unknown and the exit command SHALL still be sent

### Requirement: Unknown versions SHALL never be guessed

An unmapped fingerprint, an unparseable string or a missing field SHALL yield an
unknown version.

#### Scenario: Unmapped fingerprint

- **GIVEN** the 8-byte reply is not in the radio's fingerprint table
- **THEN** the installed version SHALL be unknown

### Requirement: Same or newer installed version SHALL block a flash by default

When the installed version is known and comparable, a selected version equal to or
older than it SHALL not be flashed unless the user explicitly overrides in a dialog
whose default button is Cancel. Different numbering schemes SHALL produce no
older/newer claim.

#### Scenario: Same version

- **GIVEN** installed 0.53 and selected 0.53
- **THEN** the app SHALL explain the radio already has 0.53 and default to Cancel

#### Scenario: Older version selected

- **GIVEN** installed 0.53 and selected 0.44
- **THEN** the app SHALL treat it as a downgrade and require the rollback confirmation

#### Scenario: Incomparable schemes

- **GIVEN** installed 1.25a and selected 1.0.7
- **THEN** the app SHALL state it cannot compare them and SHALL not call either older or newer

### Requirement: Rollback SHALL be possible and deliberate

The app SHALL offer a path to install an older release listed in the manifest or a
local file, with a confirmation naming installed and chosen versions, the settings
risk and the lack of a vendor downgrade guarantee.

#### Scenario: Roll back from the manifest

- **GIVEN** the manifest lists 0.44 under `older_versions` for the radio
- **WHEN** the user picks it and confirms
- **THEN** the file SHALL be downloaded and verified against its SHA-256 before flashing

### Requirement: The manifest SHALL stay backward compatible

`older_versions` SHALL be optional and pinned with the same URL and SHA-256
validation as the latest entry, and apps that do not know the key SHALL read the
top-level fields unchanged.

#### Scenario: Malformed older entry

- **GIVEN** one `older_versions` entry has no `sha256`
- **THEN** that entry SHALL be dropped and the rest of the manifest SHALL load

### Requirement: Manual entry SHALL be a fallback

When no version was read the app SHALL offer an optional field for the version shown
on the radio with per-radio instructions where known, and a Skip.

#### Scenario: Skip

- **WHEN** the user skips
- **THEN** no check beyond the existing last-flashed record SHALL run
