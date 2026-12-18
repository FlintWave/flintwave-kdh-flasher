# firmware-versioning — Spec Delta

## ADDED Requirements

### Requirement: Versions from different numbering schemes SHALL NOT be ordered

`compare_versions` SHALL return `None` when both inputs parse but one has two
numeric components and the other three. Callers SHALL treat `None` as "no
ordering known" and SHALL NOT display "older" or "newer" messages for it.

#### Scenario: RT-490 user on 1.25a sees Radtel's 1.0.7 package

- **GIVEN** the last flashed RT-490 version is `1.25a`
- **WHEN** the user selects `rt-490gps_AT_20230616_2_v1.0.7.kdhx`
- **THEN** no "older version" warning SHALL appear
- **AND** no "newer firmware available" log line SHALL be written

### Requirement: Three-part versions with a letter suffix SHALL sort between patches

`parse_version("1.0.7a")` SHALL sort after `1.0.7` and before `1.0.8`.

#### Scenario: Existing two-part versions are unchanged

- **WHEN** versions `0.53`, `V2.13C`, `1.25a`, `2.13A` are compared among themselves
- **THEN** their relative ordering SHALL be identical to the previous release

### Requirement: Filename version extraction SHALL ignore date stamps

`extract_version_from_filename("rt-490gps_AT_20230616_2_v1.0.7.kdhx")` SHALL
return `"1.0.7"`.

#### Scenario: Date stamp in the filename

- **GIVEN** the filename `rt-490gps_AT_20230616_2_v1.0.7.kdhx`
- **WHEN** the version is extracted
- **THEN** the result SHALL be `1.0.7`, not a date fragment

### Requirement: RT-490 new-PCB firmware SHALL NOT be described as the only or latest firmware

The `rt-490-new` notes and release notes SHALL state that the official package
is for new PCBs and that its relation to v1.23a-v1.25a is unconfirmed, and
SHALL keep the warning against old-PCB and V2.11A firmware.

#### Scenario: Notes do not overstate the package

- **WHEN** a user reads the `rt-490-new` entry
- **THEN** the text SHALL NOT say "only use" or "latest" for any firmware version
- **AND** it SHALL state the v1.0.7 vs v1.23a-v1.25a relationship is unconfirmed
