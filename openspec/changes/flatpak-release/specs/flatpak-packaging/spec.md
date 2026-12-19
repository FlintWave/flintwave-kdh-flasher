# flatpak-packaging — Spec Delta

## ADDED Requirements

### Requirement: Releases SHALL include a Flatpak single-file bundle

Each tagged release SHALL attach `FlintWave-Flash-x86_64.flatpak`, app ID
`io.github.flintwave.FlintWaveFlash`, installable with
`flatpak install --user FlintWave-Flash-x86_64.flatpak`.

#### Scenario: Release assets

- **WHEN** a `v*` tag build completes
- **THEN** the GitHub Release SHALL list the `.flatpak` file

### Requirement: The updater SHALL NOT replace the binary inside a Flatpak

When `FLATPAK_ID` is set or `/.flatpak-info` exists, `can_auto_install()` SHALL
return False and `install_update` / `apply_staged_update` SHALL not modify any
file, so the user sees the "Update available" link to the releases page.

#### Scenario: Update check in the sandbox

- **GIVEN** the app runs under Flatpak and a newer release exists
- **THEN** no download or staging occurs and the update link is shown

### Requirement: The Flatpak SHALL grant only the permissions the app needs

Permissions SHALL be limited to X11, IPC, network, all devices (serial) and
persistence of `~/.flintwave-flash`. No `--filesystem` access SHALL be granted.

#### Scenario: Manifest review

- **WHEN** the manifest's `finish-args` are inspected
- **THEN** they SHALL contain no `--filesystem` entry
