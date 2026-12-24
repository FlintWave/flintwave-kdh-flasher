# Verified Updates: Design

## Threat model

Trusted: the owner, the signing key, the code at a release tag. Not trusted on
their own: the GitHub release (anyone with write access or a stolen token can
replace assets), the network path, the GitHub API response, and the user's
temp folder. An update installs only if a signature made with the owner's key
vouches for the exact bytes.

Out of scope: a compromised owner machine or a leaked signing key (the backup
key and rotation below limit the damage), and a compromised build runner (it
produces the bytes that get signed; mitigated by the required reviewer on the
signing job and by pinned actions).

## Check schedule, off switch, privacy

- Automatic check: 2 s after startup, only if `auto_update` is on and the last
  check was at least 24 h ago (or the clock went back more than 5 min, or a
  staged update is pending, see below). The attempt time is stored before the
  request, so a failing network does not cause a check on every start.
- "Check for updates now" in the About dialog ignores the throttle and the
  switch. A manual check never restarts the app by itself; it shows the
  "Restart to Update" button.
- The switch "Update automatically (checks once a day)" sits in the About
  dialog next to the version. The app has no settings dialog; its other
  preferences (font size, theme, language) are status-bar toggles, and a
  fourth toggle there would crowd the main window.
- Settings live in the existing `~/.flintwave-flash/state.json` under
  `"updater"`: `auto_update` (default true), `last_check`, `highest_seen`,
  `pending`.
- Requests: `GET https://api.github.com/repos/FlintWave/flintwave-kdh-flasher/releases/latest`
  and the release's asset URLs. Headers are only `User-Agent:
  flintwave-kdh-flasher-updater` (no version) and `Accept`. No query string,
  cookies, IDs or telemetry.
- HTTPS only: redirects are followed by hand (at most 5) and any non-`https://`
  hop is refused. Asset URLs from the API must start with
  `https://github.com/FlintWave/flintwave-kdh-flasher/releases/download/`.

## Version policy

- Tags must match `^v(\d{2})\.(\d{2})\.(\d{1,4})$` with month 01 to 12; they
  are compared as integer tuples, so `26.12.10 > 26.12.9`. Suffixed tags,
  drafts and prereleases are ignored (the `/releases/latest` endpoint already
  skips the last two; the client checks again).
- Accept a candidate only if it is strictly newer than the running version and
  not older than `highest_seen`.
- `highest_seen` is raised (never lowered) by the running version at startup
  and by a version whose manifest verified. An unverified response cannot
  raise it, so a forged API answer cannot block future updates.
- Equal to `highest_seen` is accepted on purpose. Read literally, "newer than
  the highest version seen" would block a release that verified but did not
  install yet (download failed, app closed before restart) forever. Strict
  newness is enforced against the running version, which is what stops
  downgrades; `highest_seen` stops a replayed older signed release from being
  offered to a machine that has already seen a newer one.

## Release manifest

`update-manifest.json`, written by `tools/make_update_manifest.py` in CI:

```json
{
  "app": "flintwave-kdh-flasher",
  "assets": {
    "FlintWave-Flash-x86_64.AppImage": {"sha256": "<64 hex>", "size": 123},
    "FlintWave-Flash.exe": {"sha256": "<64 hex>", "size": 456}
  },
  "commit": "<40 hex, the commit the tag points to>",
  "schema": 1,
  "tag": "v26.12.4",
  "version": "26.12.4"
}
```

The client requires: `schema == 1`, `app` as above, `tag` equal to the release
tag, `version` equal to the tag without `v`, a full lowercase commit SHA,
asset names matching `^[A-Za-z0-9][A-Za-z0-9._+-]{0,200}$`, integer sizes in
1..512 MiB, lowercase hex SHA-256. Manifest download is capped at 64 KiB,
signature at 4 KiB, the API response at 1 MiB.

`SHA256SUMS` carries the same hashes in `sha256sum -c` format for people.

## Signature

- Format: minisign, Ed25519, prehashed (`ED`: Ed25519 over BLAKE2b-512 of the
  file), which is minisign's default. The legacy `Ed` mode and minisign's new
  post-quantum `SL` keys are rejected.
- The client checks both the file signature and minisign's global signature
  over the trusted comment, matching `minisign -V`.
- The signature names a key ID; the client looks it up among the compiled-in
  keys (`updater.UPDATE_PUBLIC_KEYS`, main then backup). Unknown key ID, wrong
  key, bad signature, malformed file: rejected.
- Verification uses `cryptography` (`Ed25519PublicKey.verify`, backed by
  OpenSSL) plus `hashlib.blake2b`; the minisign file parsing is about 40 lines
  in updater.py. Chosen over PyNaCl (needs libsodium bundled) and over a
  pure-Python Ed25519 (no vetted, maintained implementation to depend on).
  `cryptography` is Apache-2.0 OR BSD-3-Clause, both GPL-3.0 compatible, and
  PyInstaller ships a hook for it (`pyinstaller-hooks-contrib`); build.spec
  also lists the Ed25519 module as a hidden import. If it is missing (a git
  install that skipped it) verification fails closed and the user gets the
  link.
- Why minisign rather than a home-made format: the owner and users can check a
  release by hand with a standard tool (`minisign -Vm update-manifest.json -P
  <key>`), and signing in CI uses Ubuntu's packaged `minisign` instead of
  repository code.

## Keys and rotation

- `tools/make_update_keys.sh <folder>` (run by the owner) refuses a folder
  inside the repository and existing key files, then makes:
  - `main.key` without a password (`-W`), uploaded as the `release`
    environment secret `UPDATE_SIGNING_KEY`. CI cannot type a password and
    piping one into minisign is not reliably supported; the secret store, the
    environment's required reviewer and the job isolation are the protection.
  - `backup.key` with a password, kept offline.
  It prints only the public keys and the `gh secret set` command. With newer
  minisign it passes `-E` to get Ed25519 keys, and it aborts if the public key
  is not Ed25519.
- Rotation when the main key is lost or leaked: remove the old main key from
  `UPDATE_PUBLIC_KEYS`, add a new backup, sign that release with the backup
  key (upload it, with its password removed via `minisign -C`, as the secret).
  Clients trust the backup key already, so they accept that release and from
  then on only the new keys.
- No real key is generated by this change. Tests make throwaway keys at run
  time with `cryptography`.

## Binary installs

- Target: on Linux only an AppImage, found through `$APPIMAGE` (set by the
  AppImage runtime; `sys.executable` is inside the read-only mount). deb/rpm
  installs have no `$APPIMAGE` and get the link. On Windows only a
  `FlintWave-Flash.exe` whose folder accepts a test file (`os.access` ignores
  ACLs on Windows), so the installer copy in Program Files gets the link.
  macOS: link (unchanged behaviour in practice).
- The release asset size from the API must equal the manifest size before
  anything is downloaded.
- Download: `tempfile.mkdtemp(prefix="flintwave-update-")` (mode 0700, random
  name), file opened with `O_CREAT|O_EXCL` and mode 0600, streamed with a
  running SHA-256, aborted as soon as more bytes than the manifest size arrive,
  then size and hash compared. The temp folder is always removed.
- Stage: copy to a `mkstemp` file in the binary's folder, fsync, chmod 0755,
  hash again, `os.replace` to `<binary>.update`. The staged file's hash is
  checked once more right before the swap.
- Swap: Linux hard-links (or copies) the binary to `<binary>.old`, then
  `os.replace`s the staged file in. Windows renames the running exe to `.old`
  (allowed) and the staged file into place, undoing the first rename if the
  second fails.
- Start and rollback: the old process hides its window, starts the new binary
  with `FLINTWAVE_UPDATE_HEALTH=<private temp folder>/started` (and the
  original `LD_LIBRARY_PATH` restored from PyInstaller's
  `LD_LIBRARY_PATH_ORIG`) and waits up to 45 s. The new process creates that
  file once its main loop runs (`updater.note_started`, which only accepts a
  path named `started` inside a `flintwave-update-*` folder). If the new
  process exits without it, the old process moves `.old` back and keeps
  running, showing the link. If the new process is still running after 45 s
  it is left alone. `.old` stays for a manual rollback and is replaced at the
  next update.
- Pending: when an update is staged the version is stored as `pending`. If the
  app is closed before restarting, the next start checks despite the throttle,
  finds the staged file with the right hash, skips the download and installs
  (this is what "The update will install when you restart the app" promises).
- Kept from the old design: automatic restart only on an automatic check and
  only if the user has not started work (no firmware chosen, not busy); the
  "Restart to Update" button refuses while flashing.

## Git installs

Only when the checkout's `origin` is one of the known GitHub URLs, `HEAD` is
the default branch (`origin/HEAD`, else `master`), and `git status --porcelain
--untracked-files=no` is empty. Then:

1. `git fetch --no-tags origin +refs/tags/<tag>:refs/flintwave-updater/candidate`
   (private ref: the user's tags and remote branches are untouched;
   `GIT_TERMINAL_PROMPT=0`). The tag name has already passed the strict regex.
2. `rev-parse refs/flintwave-updater/candidate^{commit}` must equal the
   manifest's `commit`.
3. Already there or already contains it: nothing to do. `HEAD` not an ancestor
   of the commit (diverged): link.
4. `git merge --ff-only <commit SHA>` (the SHA, not the tag, so the ref cannot
   move between check and merge), then restart as before (`execv`).

Never the branch head. Any failure: the checkout is left as it was and the
user gets the link.

## Release workflow

`build-release.yml` on `v*` tags:

1. `build-linux`, `build-flatpak`, `build-windows`, `build-macos`: as before,
   plus `cryptography` in the PyInstaller environment.
2. `update-manifest` (contents: read): collects the same files as before into
   `release-assets/`, runs `tools/make_update_manifest.py` with the tag and
   `github.sha`, uploads `release-assets` and a small `update-manifest`
   artifact.
3. `sign-manifest`: `environment: release` (waits for the required reviewer),
   `permissions: {}`, only `actions/download-artifact` and
   `actions/upload-artifact` (GitHub's own) and Ubuntu's `minisign` package; no
   repository code runs. The secret is mapped into the signing step's `env`
   only, written to `$RUNNER_TEMP` under `umask 077`, unset from the
   environment, removed by an `EXIT` trap, and never echoed. Fails with a
   clear error if the secret is missing.
4. `release` (contents: write): downloads assets and signature, runs
   `tools/verify_update_release.py` (the app's own verifier and compiled-in
   keys: signature, tag match, every file's size and hash) and only then
   creates or updates the GitHub release with all files, including
   `update-manifest.json`, `update-manifest.json.minisig` and `SHA256SUMS`.

All actions are pinned by full commit SHA with the version in a comment
(checkout v7.0.1, setup-python v6.3.0, upload-artifact v7.0.2,
download-artifact v8.0.2). Checkouts use `persist-credentials: false`.

## Transition

- Old clients (26.12.3 and earlier) install the newest release without checks.
  Nothing can fix them except installing a new release, so new releases keep
  the asset names they look up (`FlintWave-Flash-x86_64.AppImage`,
  `FlintWave-Flash.exe`); the manifest, signature and SHA256SUMS are extra
  assets they ignore. The first signed release reaches them through their old
  path and from then on they are new clients.
- New clients and a release without a manifest (any release before the first
  signed one, or one published by hand): no install, the "Update Available"
  link. They never lock a user out and never install unsigned files.
- Until the owner replaces the placeholder keys, the release workflow fails at
  the verification step and publishes nothing, so a release can never ship
  with keys the app does not trust.

## Owner steps

Do these before merging (or at least before the next tag):

1. Install minisign locally and create the keys outside the repository:
   `tools/make_update_keys.sh ~/secure/flintwave-update-keys`. Choose a strong
   password for the backup key when asked.
2. Create the environment: repository Settings > Environments > New
   environment `release`; under "Deployment protection rules" add yourself as
   a required reviewer; optionally limit deployment branches and tags to `v*`
   tags.
3. Add the secret to that environment (command printed by the script):
   `gh secret set UPDATE_SIGNING_KEY --env release -R FlintWave/flintwave-kdh-flasher < ~/secure/flintwave-update-keys/main.key`
4. Paste the two printed public keys into `UPDATE_PUBLIC_KEYS` in
   `updater.py` (main first, backup second), replacing the placeholders, and
   commit that.
5. Move `backup.key` (and its password) offline. Optionally delete `main.key`
   from the computer; GitHub holds the copy CI uses.
6. On the next tag, approve the `sign-manifest` job when GitHub asks.

## Tests

`tests.py` (unittest, no network): version parsing and ordering, downgrade and
highest-seen refusal, throttle, off switch, corrupt settings, drafts and
prereleases, network failure, no-manifest release, placeholder keys, good
signature with main and backup key, bad signature, wrong key (and wrong key
with a copied key ID), signed trusted comment, legacy and malformed
signatures, manifest/tag/version/app/schema/commit/asset mismatches, size cap
on the manifest, foreign asset URLs, Flatpak and manual installs, HTTPS-only
redirects and fixed headers, download size and hash mismatch with no partial
file left, `O_EXCL` download path, private 0700 temp folder removed after use,
staging, API/manifest size mismatch, swap with `.old`, rollback when the new
version exits, tampered staged file, reuse of a verified staged file,
health-file path checks, AppImage and macOS targets, git tag-commit match and
mismatch, dirty tree, other branch and detached HEAD, foreign origin, the
manifest tool round trip with the release check, translations, and the
controller's mapping of results to restart, button and link. On Linux CI
`minisign` is installed and a test signs with the real tool and verifies with
the app's code.
