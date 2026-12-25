# app-updates: Spec Delta

## ADDED Requirements

### Requirement: Update checks SHALL be throttled, switchable and private

The app SHALL check for a new release automatically at most once every 24
hours, SHALL let the user turn automatic checks off and check manually, and
SHALL send only a plain HTTPS GET with a fixed generic User-Agent and no
identifiers.

#### Scenario: Second launch on the same day
- **GIVEN** an automatic check ran less than 24 hours ago
- **WHEN** the app starts again
- **THEN** no request is sent to GitHub

#### Scenario: Automatic updates switched off
- **GIVEN** the user unticked "Update automatically" in the About dialog
- **WHEN** the app starts
- **THEN** no request is sent
- **AND** "Check for updates now" still runs a check when pressed

#### Scenario: What a check sends
- **WHEN** any check runs
- **THEN** each request is an HTTPS GET with only the `User-Agent:
  flintwave-kdh-flasher-updater` and `Accept` headers, no query string,
  cookies or identifiers
- **AND** a redirect to a non-HTTPS URL is refused
- **AND** no `Authorization` header is sent even if `~/.netrc` has
  credentials for github.com

### Requirement: Only strictly newer released versions SHALL be installed

Release tags SHALL be parsed as `vYY.MM.N` and compared numerically. The app
SHALL install a release only if its version is strictly newer than the
running version and not older than the highest version previously seen on
this machine. Drafts, prereleases and tags in any other format SHALL be
ignored.

#### Scenario: Older release published as latest
- **GIVEN** the app runs 26.12.3
- **WHEN** the latest release is v26.12.2
- **THEN** nothing is downloaded or installed

#### Scenario: Replay of an older signed release
- **GIVEN** this machine has already seen 26.12.8
- **WHEN** the latest release reported is v26.12.5, even with a valid signature
- **THEN** it is not installed

#### Scenario: Numeric ordering
- **WHEN** v26.12.10 is compared with v26.12.9
- **THEN** v26.12.10 is newer

### Requirement: Updates SHALL be verified against a signed manifest

Every release SHALL carry `update-manifest.json` (app id, tag, version,
commit, and size and SHA-256 per asset) and `update-manifest.json.minisig`, a
prehashed Ed25519 minisign signature. The app SHALL verify the signature with
public keys compiled into it (a main key and a backup key) and SHALL refuse to
install on any mismatch of signature, tag, version, size or SHA-256.

#### Scenario: Tampered asset
- **GIVEN** a release whose AppImage was replaced after signing
- **WHEN** the app downloads it
- **THEN** the SHA-256 or size check fails, the partial file is deleted, nothing
  is staged, and the user gets the releases-page link

#### Scenario: Signature by an unknown key
- **WHEN** the manifest is signed with a key that is not compiled into the app
- **THEN** the update is refused and the user gets the link

#### Scenario: Manifest for another version
- **WHEN** the manifest's tag or version differs from the release tag
- **THEN** the update is refused

#### Scenario: Release without a manifest
- **GIVEN** a release made before signing existed
- **WHEN** a new client checks
- **THEN** it installs nothing and shows the Update Available link

#### Scenario: Placeholder keys
- **GIVEN** `UPDATE_PUBLIC_KEYS` still holds the placeholders
- **WHEN** a client checks
- **THEN** no release verifies and the client shows the link

### Requirement: Binary updates SHALL be downloaded privately, swapped atomically and rolled back on failure

The AppImage and the portable Windows executable SHALL download into a new
private temporary folder (mode 0700, unpredictable name), be staged next to the
running binary with an atomic rename, keep the previous binary as
`<name>.old`, and be rolled back if the new binary exits before it reports a
successful start.

#### Scenario: New version fails to start
- **GIVEN** a verified update was swapped in
- **WHEN** the new process exits before it signals that its window is up
- **THEN** the previous binary is moved back and the running app continues

#### Scenario: Broken release is not retried
- **GIVEN** v26.12.9 was swapped in, did not start, and was rolled back
- **WHEN** later checks find v26.12.9 as the latest release
- **THEN** it is not downloaded or installed again and the user gets the link
- **AND** v26.12.10, once released, installs normally

#### Scenario: New version starts as its own PyInstaller application
- **WHEN** the old process starts the swapped-in binary
- **THEN** the child environment has `PYINSTALLER_RESET_ENVIRONMENT=1` and no
  `_MEIPASS2` or `_PYI_*` variables

#### Scenario: Inherited AppImage variables
- **GIVEN** a deb or rpm copy started from another application's AppImage,
  so `$APPIMAGE` and `$APPDIR` name that other file
- **WHEN** the app looks for a binary to replace
- **THEN** it finds none (the executable is not inside `$APPDIR`, or the
  file name does not start with `FlintWave-Flash`) and shows the link

#### Scenario: Leftovers removed
- **WHEN** the new version has started
- **THEN** `<name>.old` is removed, and at every start stale
  `<name>.update` files and update temp files older than a day are removed

#### Scenario: Installs that cannot replace themselves
- **WHEN** the app runs from Flatpak, a deb or rpm package, the Windows
  installer copy in a protected folder, or macOS
- **THEN** it does not download a binary and shows the Update Available link

#### Scenario: Automatic restart only before work starts
- **GIVEN** an automatic check staged an update
- **WHEN** the user has not chosen firmware and nothing is running
- **THEN** the app restarts into the new version
- **AND** otherwise a "Restart to Update" button appears, which refuses while
  a flash is running

### Requirement: Git installs SHALL only move to the signed release commit

A git checkout SHALL be updated only by fast-forwarding its default branch to
the commit that the signed manifest names, after checking that the fetched
release tag points at that commit. It SHALL never pull the branch head. A
checkout with local changes, on another branch, detached, or with a foreign
origin SHALL be left untouched and the user shown the link.

#### Scenario: Branch has unreleased commits
- **GIVEN** master has commits after the release tag
- **WHEN** a git install updates
- **THEN** HEAD ends at the tag's commit, not at master's head

#### Scenario: Checkout moves only at restart
- **WHEN** a check finds and verifies a release for a git install
- **THEN** the checkout is unchanged until the app restarts, and at restart
  the branch, clean-tree and tag-commit checks run again before the
  fast-forward

#### Scenario: Tag moved
- **WHEN** the fetched tag points at a commit other than the manifest's
- **THEN** the checkout is not changed

#### Scenario: Local edits
- **GIVEN** the checkout has uncommitted changes to tracked files
- **WHEN** an update is available
- **THEN** the checkout is not changed and the link is shown
