# serial-permissions — Spec Delta

## ADDED Requirements

### Requirement: The app SHALL check serial permissions before a flash fails

On Linux the app SHALL test at startup and when a new serial port appears
whether the user can open the USB serial devices, and SHALL show at most one
explanatory dialog per session when the cause is group membership.

#### Scenario: User not in the device group

- **GIVEN** `/dev/ttyUSB0` is owned by group `dialout` and the user is not in it
- **THEN** the dialog SHALL show the usermod command and the re-login note

#### Scenario: Added but not yet active

- **GIVEN** the user is in the group's member list but not in the session groups
- **THEN** the result SHALL be `needs_relogin` and the text SHALL say to log out and back in

### Requirement: Commands SHALL match the system

The commands SHALL use the device's owning group. On a system where the group is
in `/usr/lib/group` but not `/etc/group`, the first command SHALL be
`grep -E '^<group>:' /usr/lib/group | sudo tee -a /etc/group`.

#### Scenario: Image-based Fedora

- **GIVEN** `dialout` exists only in `/usr/lib/group`
- **THEN** the commands SHALL be the grep/tee copy followed by `sudo usermod -aG dialout $USER`

### Requirement: The check SHALL be a no-op outside Linux

On platforms other than Linux the check SHALL report ok and show nothing.

#### Scenario: macOS or Windows

- **WHEN** the platform is not Linux
- **THEN** the result SHALL be `ok` with no commands and no dialog
