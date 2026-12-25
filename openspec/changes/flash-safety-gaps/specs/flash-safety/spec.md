# flash-safety — Spec Delta

## ADDED Requirements

### Requirement: Flash SHALL require a selected radio

The app SHALL refuse to start a flash when no radio is selected, with a
message that names "Other KDH Radio" as the choice for an unlisted radio.

#### Scenario: Browse and Flash with no radio

- **WHEN** a firmware file is chosen with Browse, a handset is checked and no radio is selected
- **THEN** the flash SHALL NOT start and the message SHALL be shown

### Requirement: Firmware downloads SHALL always be hash-pinned

The app SHALL ship the repository firmware manifest and use it when no
fetched or cached manifest is available, and SHALL refuse a Download for
which no SHA-256 pin is known.

#### Scenario: First launch offline

- **WHEN** the manifest cannot be fetched and none is cached
- **THEN** the bundled manifest SHALL supply the pins

#### Scenario: No pin known

- **WHEN** the Download button is used and no SHA-256 is known for the radio's firmware
- **THEN** nothing SHALL be downloaded and the Log SHALL say why

### Requirement: Flash workers SHALL always release the port guard

Every exception in a flash worker, including during its setup, SHALL clear
the busy state and release the serial-port guard.

#### Scenario: Malformed job

- **WHEN** the flash worker fails before writing to the port
- **THEN** the port guard SHALL be free and the app SHALL NOT be busy

### Requirement: A chunk resent after a timeout SHALL be logged

The KDH flasher SHALL log each firmware chunk it resends after a timeout.

#### Scenario: Timeout on a chunk

- **WHEN** the radio does not answer a firmware chunk and it is sent again
- **THEN** the Log SHALL show which chunk was resent
