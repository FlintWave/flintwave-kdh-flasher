# Verified Updates: Proposal

## Why

The in-app updater (updater.py and gui_download.check_update at 2bd608b) installs
whatever GitHub calls the latest release, with no proof that the file came from
this project:

1. It calls the GitHub API on every launch, with no throttle and no way to turn
   it off.
2. Any tag that differs from the running version counts as an update, so an
   older release (a downgrade) installs too.
3. The AppImage and the portable .exe are downloaded to a predictable path in
   `/tmp` (`flintwave-flash-update-<asset>`) with no hash, no signature and no
   size limit, then swapped in at restart. Anyone who can change the release,
   the download in transit, or that file in `/tmp` can run code as the user.
4. Git installs check the origin URL and then `git pull --ff-only` the default
   branch, i.e. they run unreleased commits.
5. The release workflow publishes no checksums or signatures, and its actions
   are pinned by tag only.

There are also two dead paths: on Linux the frozen binary is
`sys.executable`, which inside an AppImage is the read-only mount, so the swap
silently fails; and macOS never reaches its "open the .dmg" branch because
`can_auto_install()` is false there.

The owner wants updates to stay automatic and to ask the user only when the
system cannot update itself. This change keeps that and makes it safe.

## What changes

- Checks run at most once a day, plus a manual "Check for updates now"; an
  "Update automatically" switch in the About dialog turns automatic checks off.
  The request stays a plain HTTPS GET with a fixed, generic User-Agent.
- Release tags are parsed as `vYY.MM.N` and compared numerically. Only a
  version strictly newer than the running one, and not older than the highest
  version seen before (stored in the app's `state.json`), is installed.
  Drafts, prereleases and suffixed tags are ignored.
- Every release carries `update-manifest.json` (tag, version, commit, and size
  and SHA-256 of every asset) and `update-manifest.json.minisig`, an Ed25519
  minisign signature. Two public keys (main and backup) are compiled into the
  app. Nothing installs unless the signature, the manifest/tag match, the size
  and the SHA-256 all check out.
- Binary installs (AppImage via `$APPIMAGE`, portable `FlintWave-Flash.exe` in a
  writable folder) download into a private `mkdtemp` folder, stage atomically
  next to the binary, keep the old binary as `<name>.old` until the new one
  has started, and roll back if the new one exits before it reports a
  successful start; a rolled-back version is never retried automatically.
- Git installs fetch only the release tag into a private ref, check its commit
  against the signed manifest, and fast-forward the default branch to that
  commit when the app restarts. Local changes, another branch or a detached
  HEAD: hands off, link.
- Flatpak, deb/rpm, the installer copy in Program Files, macOS, and any failed
  check get the existing "Update Available" link.
- The release workflow builds, writes the manifest and `SHA256SUMS`, signs in
  a separate job in the `release` environment with the `UPDATE_SIGNING_KEY`
  secret, verifies the result with the app's own code and keys, then
  publishes. All actions are pinned by full commit SHA. The tag must match
  `version.py` (the single version source), the build date and master, and
  the build inputs (Python packages, appimagetool and its runtime, UnRAR for
  Windows) are pinned by hash.
- `tools/make_update_keys.sh` lets the owner make the keys locally. No real key
  is generated or committed by this change; the public keys in `updater.py`
  are clearly marked placeholders.

## Impact

- New dependency: `cryptography` (Apache-2.0 OR BSD-3-Clause, compatible with
  GPL-3.0) for Ed25519 verification. Bundled into the PyInstaller builds; git
  installs without it fail closed to the link. Install scripts, README and CI
  install it.
- Old clients in the field keep working: asset names are unchanged and the new
  files are extra assets they ignore. They keep installing unverified, which
  only a new release of the app fixes.
- New clients never lock users out: a release without a manifest (every
  release before the first signed one) gets the link, not an install.
- The release workflow fails before publishing if the secret is missing or the
  app's public keys are still placeholders, so the owner steps in design.md
  must be done before the next tag.

## Non-goals

- Self-updating Flatpak (would need a Flatpak repo; link only for now).
- Opening the .dmg automatically on macOS (unchanged: link).
- Changing install.sh / install.bat beyond adding the new dependency.
- Code signing of the binaries themselves (Authenticode, Apple notarization).
