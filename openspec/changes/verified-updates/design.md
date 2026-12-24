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
  `pending`, `failed_version`.
- Requests: `GET https://api.github.com/repos/FlintWave/flintwave-kdh-flasher/releases/latest`
  and the release's asset URLs. Headers are only `User-Agent:
  flintwave-kdh-flasher-updater` (no version) and `Accept`. No query string,
  cookies, IDs or telemetry. The requests session has `trust_env` off, so
  `~/.netrc` credentials for github.com are never attached (requests would
  otherwise send them as `Authorization`); proxy variables are still honoured,
  passed per request from `requests.utils.get_environ_proxies`.
- Time limits: the socket timeout per read, plus a whole-transfer deadline
  (60 s for the API answer, manifest and signature; 30 min for a binary), so
  a server that trickles bytes cannot keep a check open.
- HTTPS only: redirects are followed by hand (at most 5) and any non-`https://`
  hop is refused. Asset URLs from the API must start with
  `https://github.com/FlintWave/flintwave-kdh-flasher/releases/download/`.

## Version policy

- Tags must fully match `v([0-9]{2})\.([0-9]{2})\.(0|[1-9][0-9]{0,3})`
  (`re.fullmatch` with `re.ASCII`: no trailing newline, no non-ASCII digits,
  no leading zeros in the patch number) with month 01 to 12; they are
  compared as integer tuples, so `26.12.10 > 26.12.9`. Suffixed tags,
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
- A version that was swapped in and did not start (rolled back), or whose
  swap failed, is stored as `failed_version`. Any release not newer than it
  gets the link, on automatic and manual checks, so a broken release cannot
  cause a download-swap-rollback loop on every start. The next newer release
  installs normally.
- Because a wrong tag becomes a high-water mark on users' machines, the
  release workflow refuses a tag that is not `v` + `VERSION` from
  `version.py`, or whose YY.MM is more than a month from the build date, or
  whose commit is not on master (see "Release workflow").
- `version.py` is the only place the version is written. `gui_main`,
  `gui_dialogs` and `flash_firmware_gui` import it (before, three copies had
  to be bumped by hand).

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
  It also refuses a folder inside any git work tree and folders that look
  cloud-synced (Dropbox, OneDrive, Google Drive, iCloud, Nextcloud, ownCloud,
  pCloud, MEGA, Box, Syncthing and similar, by path name or marker file). It
  prints only the public keys and the `gh secret set` command.
- minisign versions: 0.11 (Ubuntu 24.04, used by CI) and 0.12 make only
  Ed25519 keys and prehashed `ED` signatures. Minisign 2 makes post-quantum
  (SLH-DSA) keys by default and needs `-E` for Ed25519. The script passes
  `-E` when the installed minisign offers it, stops with a clear message if a
  version 2 or later has no `-E`, decodes both public keys to check they are
  Ed25519, and signs and verifies a test file with the main key to check the
  signature is `ED`. On any failure it removes the keys it made. The CI
  signing step names the output file with `-x` and fails if the signature is
  not a 74-byte `ED` signature.
- Rotation when the main key is lost or leaked: remove the old main key from
  `UPDATE_PUBLIC_KEYS`, add a new backup, sign that release with the backup
  key (upload it, with its password removed via `minisign -C`, as the secret).
  Clients trust the backup key already, so they accept that release and from
  then on only the new keys.
- No real key is generated by this change. Tests make throwaway keys at run
  time with `cryptography`.

## Binary installs

- Target: on Linux only an AppImage, found through `$APPIMAGE` (set by the
  AppImage runtime; `sys.executable` is inside the read-only mount).
  `$APPIMAGE` and `$APPDIR` are inherited by child processes, so a deb/rpm
  copy started from another AppImage (a terminal or launcher) would see that
  other app's file. They are trusted only if `$APPDIR` is set, the real path
  of `sys.executable` is inside the real path of `$APPDIR`, and the
  AppImage's file name starts with `FlintWave-Flash` and ends with
  `.AppImage`. Otherwise (deb/rpm) the user gets the link. On Windows only a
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
  with `FLINTWAVE_UPDATE_HEALTH=<private temp folder>/started`, the original
  `LD_LIBRARY_PATH` restored from PyInstaller's `LD_LIBRARY_PATH_ORIG`, and
  `PYINSTALLER_RESET_ENVIRONMENT=1` with `_MEIPASS2` and every `_PYI_*`
  variable removed. Without the reset, PyInstaller 6.9 and later treats a
  child started from the same executable path with the parent's environment
  as its own worker and reuses the parent's unpacked `_MEI` folder, which
  the parent deletes when it exits (reproduced on Windows in review). The old
  process waits up to 45 s. The new process creates that
  file once its main loop runs (`updater.note_started`, which only accepts a
  path named `started` inside a `flintwave-update-*` folder). If the new
  process exits without it, the old process moves `.old` back and keeps
  running, showing the link, and stores the version as `failed_version`. If
  the new process is still running after 45 s it is left alone.
- Cleanup: once the new version has written its health file it removes
  `<binary>.old` (retrying for a minute, since on Windows the old process
  holds it until it exits). Every start also removes `<binary>.old`, a
  `<binary>.update` when no update is pending, and `.flintwave-update-*`
  staging files and `flintwave-update-*` temp folders older than a day (own
  user only, never following symlinks).
- Pending: when an update is staged the version is stored as `pending`. If the
  app is closed before restarting, the next start checks despite the throttle,
  finds the staged file with the right hash, skips the download, sets
  `pending` again and installs (this is what "The update will install when
  you restart the app" promises). `pending` is not cleared before the
  request, so a network failure keeps it; it is cleared (and the staged file
  removed) only when the check shows that file is no longer the one to
  install. A staged file is reused only if `lstat` shows a regular file (not
  a symlink) with the right hash, and this is checked again before the swap.
  Anything else at that path is removed before a new download.
- Kept from the old design: automatic restart only on an automatic check and
  only if the user has not started work (no firmware chosen, not busy); the
  "Restart to Update" button refuses while flashing. The "has the user started
  work" check runs on the GUI thread right before the restart (not on the
  check thread when the download finished), so firmware chosen or a flash
  started in between turns it into the "Restart to Update" button.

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
   of the commit (diverged): link. Otherwise the check reports "ready"; the
   checkout has not changed yet.
4. At restart (automatic, or the "Restart to Update" button):
   `apply_git_update()` repeats the origin, branch and clean-tree checks and
   that the private ref still points at the manifest commit, then runs `git
   merge --ff-only <commit SHA>` (the SHA, not the tag) and re-launches
   (`execv`). If any check fails the checkout stays as it is and the user gets
   the link.

Never the branch head. Any failure: the checkout is left as it was and the
user gets the link.

## Release workflow

`build-release.yml` on `v*` tags:

1. `build-linux`, `build-flatpak`, `build-windows`, `build-macos`: as before,
   with pinned inputs, since what they build is signed and installed
   automatically:
   - Python packages from `packaging/requirements-build.txt`, a universal
     lock with hashes (`pip install --require-hashes --only-binary=:all:`),
     made with `uv pip compile` from `packaging/requirements-build.in`. The
     versions are the ones the v26.12.3 build used, plus `cryptography`. The
     Windows and macOS test legs install the same lock, so a broken lock
     fails on a pull request rather than on a tag.
   - appimagetool 1.9.1 and the type2 runtime 20251108, each checked with
     `sha256sum -c`; the runtime is passed with `--runtime-file`, since
     appimagetool otherwise downloads it from a moving "continuous" release.
   - UnRAR for Windows (bundled into `FlintWave-Flash.exe`): RARLAB serves it
     at an unversioned URL, so the workflow pins its SHA-256
     (`UNRAR_W64_SHA256`) and fails the Windows build on any other file. The
     value starts empty: the owner fills it in (Owner steps), and updates it
     after checking a new UnRAR release.
   - fpm is pinned to 1.15.1 (as before). Homebrew (`create-dmg`, `unar`) and
     apt packages cannot be pinned by hash; the .dmg is never installed
     automatically, and apt packages come from Ubuntu's signed archive.
2. `update-manifest` (contents: read): checks out with full history and
   refuses the tag unless `tools/check_release_tag.py` passes (tag is `v` +
   `version.py`'s VERSION, no module carries its own VERSION, YY.MM within a
   month of the build date) and `git merge-base --is-ancestor $GITHUB_SHA
   origin/master` holds. Then it collects the same files as before into
   `release-assets/`, runs `tools/make_update_manifest.py` with the tag and
   `github.sha`, writes the commit, the manifest's SHA-256 and `SHA256SUMS`
   to the run's summary page (what the reviewer sees before approving the
   signing job), and uploads `release-assets` and a small `update-manifest`
   artifact.
3. `sign-manifest`: `environment: release` (waits for the required reviewer),
   `permissions: {}`, only `actions/download-artifact` and
   `actions/upload-artifact` (GitHub's own) and Ubuntu's `minisign` package; no
   repository code runs. The secret is mapped into the signing step's `env`
   only, written to `$RUNNER_TEMP` under `umask 077`, unset from the
   environment, removed by an `EXIT` trap, and never echoed. Fails with a
   clear error if the secret is missing or the signature is not `ED`.
   `UPDATE_SIGNING_KEY` must be an environment secret of `release`, never a
   repository secret (which every workflow could read, without the
   reviewer). GitHub gives a job no way to tell which kind it received, so
   this is enforced by the owner steps, not by a check.
4. `release` (contents: write): downloads assets and signature, runs
   `tools/verify_update_release.py` (the app's own verifier and compiled-in
   keys: signature, tag match, every file's size and hash) and only then
   creates or updates the GitHub release with all files, including
   `update-manifest.json`, `update-manifest.json.minisig` and `SHA256SUMS`.

All actions in every workflow (release, tests, manifest drift, actionlint)
are pinned by full commit SHA with the version in a comment (checkout
v7.0.1, setup-python v6.3.0, upload-artifact v7.0.2, download-artifact
v8.0.2), and checkouts use `persist-credentials: false`. The actionlint
workflow's Docker image stays on its version tag (`rhysd/actionlint:1.7.7`);
it only lints and has no secrets.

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

All of these are required before the next tag; the release workflow fails
without them (placeholder keys, missing secret, empty UnRAR hash).

1. Install minisign locally and create the keys in a local folder outside
   any repository and any synced folder:
   `tools/make_update_keys.sh ~/secure/flintwave-update-keys`. Choose a
   strong password for the backup key when asked.
2. Create the environment: Settings > Environments > New environment
   `release`. Under "Deployment protection rules" add yourself as the
   required reviewer. Under "Deployment branches and tags" choose "Selected
   branches and tags" and add the single tag rule `v*`, so no branch can
   deploy to it.
3. Create a tag ruleset: Settings > Rules > Rulesets > New tag ruleset,
   target `v*`, enforcement active, restrict creations, updates and
   deletions, with only yourself in the bypass list. Without it anyone with
   write access could push a `v*` tag that reaches the signing job (the
   reviewer step still stops it, but the ruleset keeps such runs from
   existing).
4. Add the secret to the environment, never as a repository secret (command
   printed by the script):
   `gh secret set UPDATE_SIGNING_KEY --env release -R FlintWave/flintwave-kdh-flasher < ~/secure/flintwave-update-keys/main.key`
   Check that Settings > Secrets and variables > Actions shows no repository
   secret of that name.
5. Paste the two printed public keys into `UPDATE_PUBLIC_KEYS` in
   `updater.py` (main first, backup second), replacing the placeholders, and
   commit that.
6. Pin UnRAR for Windows: download `https://www.rarlab.com/rar/unrarw64.exe`
   on your own machine, check it (Windows: Properties > Digital Signatures
   shows RARLAB / win.rar GmbH), run `sha256sum unrarw64.exe` (or
   `Get-FileHash`), and put the value in `UNRAR_W64_SHA256` at the top of
   `build-release.yml`. Repeat when RARLAB ships a new UnRAR and the Windows
   build fails on the hash.
7. Move `backup.key` (and its password) offline. You may delete `main.key`
   from the computer; GitHub holds the copy CI uses.
8. Release as before, but bump only `version.py`. On the tag, read the
   `update-manifest` job's summary (commit and hashes), then approve the
   `sign-manifest` job.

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
controller's mapping of results to restart, button and link. Review round
one added: the PyInstaller reset in the new process's environment, an
inherited `$APPIMAGE` of another app, `failed_version` after a rollback (no
retry, newer release installs), `pending` kept over a network failure and
set again on reuse, a symlinked staged file, cleanup of `.old`, stale
`.update` and temp files, no `Authorization` header with a `~/.netrc` present
(temp HOME), whole-transfer deadlines, strict tag patterns (trailing
newline, non-ASCII digits, leading zeros), the git fast-forward at restart
and its re-check, the GUI-thread work check, the single version source, the
release tag gate, and `make_update_keys.sh` against a minisign stand-in in
0.11, 2 and legacy modes plus its git-tree and synced-folder refusals.

On Linux CI `minisign` is installed and a test signs with the real tool
(same flags as the signing step) and verifies with the app's code. The Linux
test step sets `FLINTWAVE_REQUIRE_MINISIGN=1`, which turns that test's skip
into a failure, so it cannot silently stop running.
