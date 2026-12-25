"""
Verified self-updater for flintwave-kdh-flasher.

Flow (see openspec/changes/verified-updates/design.md):

1. At most once a day (or when the user presses "Check for updates now"),
   and only while automatic updates are switched on, ask the GitHub API for
   the latest published release. The request is a plain HTTPS GET with a
   fixed, generic User-Agent; nothing identifying is sent.
2. Ignore drafts, prereleases, tags that are not ``vYY.MM.N``, and any
   version that is not strictly newer than the running one or that is older
   than the highest version this machine has seen before.
3. Download the release's ``update-manifest.json`` and its minisign
   signature, and verify the Ed25519 signature against the public keys
   compiled into this file. The manifest lists every asset's size and
   SHA-256 and, for git installs, the tag's commit.
4. Install only what the manifest vouches for:
   * AppImage / portable Windows .exe: download into a private temp folder,
     check size and SHA-256, stage next to the running binary, swap on
     restart, keep the old binary as ``<name>.old`` until the new one has
     started, and roll back if the new one exits before it reports a
     successful start. A version that had to be rolled back is never
     installed automatically again.
   * git checkout: fetch the signed tag and check its commit; at restart,
     fast-forward the default branch to that commit (never the branch
     head), and only on a clean checkout of that branch.
   * Flatpak, deb/rpm, the Windows installer copy in a protected folder,
     macOS, or anything that fails a check: show the releases-page link.

A release without a manifest (every release made before signing existed)
is never auto-installed by this version; the user gets the link.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urljoin

REPO_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_URL = "https://github.com/FlintWave/flintwave-kdh-flasher"
RELEASES_URL = "https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest"

EXPECTED_ORIGINS = {
    "https://github.com/FlintWave/flintwave-kdh-flasher.git",
    "https://github.com/FlintWave/flintwave-kdh-flasher",
    "git@github.com:FlintWave/flintwave-kdh-flasher.git",
}
API_URL = "https://api.github.com/repos/FlintWave/flintwave-kdh-flasher/releases/latest"
# Every asset URL taken from the API response must start with this.
DOWNLOAD_URL_PREFIX = (
    "https://github.com/FlintWave/flintwave-kdh-flasher/releases/download/")

# Fixed and generic on purpose: no version, no machine or user identifiers.
USER_AGENT = "flintwave-kdh-flasher-updater"

# Asset names. Old clients look these up by exact name, so they must not
# change (see design.md, "Transition").
ASSET_PATTERNS = {
    "linux_appimage": "FlintWave-Flash-x86_64.AppImage",
    "windows_exe":    "FlintWave-Flash.exe",
    "windows_setup":  "FlintWave-Flash-Setup.exe",
    "macos_dmg":      "FlintWave-Flash.dmg",
}

MANIFEST_NAME = "update-manifest.json"
SIGNATURE_NAME = MANIFEST_NAME + ".minisig"
MANIFEST_APP_ID = "flintwave-kdh-flasher"
MANIFEST_SCHEMA = 1

MAX_API_BYTES = 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_SIGNATURE_BYTES = 4 * 1024
MAX_ASSET_BYTES = 512 * 1024 * 1024

CHECK_INTERVAL_SECONDS = 24 * 60 * 60
HEALTH_TIMEOUT_SECONDS = 45
HEALTH_ENV = "FLINTWAVE_UPDATE_HEALTH"
_TEMP_PREFIX = "flintwave-update-"
# Whole-transfer limits on top of the per-read socket timeout, so a server
# that trickles bytes cannot hold a check open for hours.
SMALL_FETCH_DEADLINE_SECONDS = 60
DOWNLOAD_DEADLINE_SECONDS = 30 * 60
# Leftover temp files older than this are removed at startup.
_STALE_TEMP_SECONDS = 24 * 60 * 60
# The AppImage file name must start with this before it is replaced.
APPIMAGE_NAME_PREFIX = "FlintWave-Flash"

# ---------------------------------------------------------------------------
# Update signing public keys (minisign format: the second line of the .pub
# file that tools/make_update_keys.sh prints). Main key first, backup key
# second. The backup key exists so a lost or leaked main key can be replaced
# by a release signed with the backup key.
#
# PLACEHOLDERS. Until these are replaced with the owner's real public keys,
# no release verifies and every client falls back to the releases-page link.
# The release workflow refuses to publish until they are replaced.
# ---------------------------------------------------------------------------
UPDATE_PUBLIC_KEYS = (
    "REPLACE_WITH_MAIN_PUBLIC_KEY",
    "REPLACE_WITH_BACKUP_PUBLIC_KEY",
)

# All patterns are used with fullmatch() and re.ASCII: no trailing newline,
# no non-ASCII digits, no leading zeros in the patch number.
_TAG_RE = re.compile(r"v([0-9]{2})\.([0-9]{2})\.(0|[1-9][0-9]{0,3})", re.ASCII)
_VERSION_RE = re.compile(r"v?([0-9]{2})\.([0-9]{2})\.(0|[1-9][0-9]{0,3})",
                         re.ASCII)
_SHA256_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
_COMMIT_RE = re.compile(r"[0-9a-f]{40}", re.ASCII)
_ASSET_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,200}", re.ASCII)

_check_lock = threading.Lock()
# Set by a successful binary prepare; consumed by apply_staged_update().
_staged = None


class UpdateVerifyError(Exception):
    """A signature, manifest, size or hash check failed."""


class UpdateResult:
    """Outcome of check_and_prepare().

    status is one of:
      "disabled"  automatic updates are off (automatic checks only)
      "throttled" checked less than a day ago (automatic checks only)
      "busy"      another check is running
      "current"   nothing newer to install
      "link"      a newer release exists but cannot be installed here;
                  ``reason`` says why
      "ready"     the update is installed (git) or staged (binary);
                  ``kind`` is "git" or "binary"
      "error"     the check itself failed (network, unknown local version)
    """

    def __init__(self, status, version=None, reason=None, kind=None):
        self.status = status
        self.version = version
        self.reason = reason
        self.kind = kind

    def __repr__(self):
        return (f"UpdateResult({self.status!r}, version={self.version!r}, "
                f"reason={self.reason!r}, kind={self.kind!r})")


def _log(msg):
    print(f"updater: {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Environment detection
# ---------------------------------------------------------------------------

def is_git_install():
    """Check if running from a git clone (vs packaged binary)."""
    return os.path.isdir(os.path.join(REPO_DIR, ".git"))


def is_flatpak():
    """Check if running inside a Flatpak sandbox (read-only /app, no self-update)."""
    return bool(os.environ.get("FLATPAK_ID")) or os.path.exists("/.flatpak-info")


def is_frozen():
    """Check if running as a PyInstaller bundle."""
    return getattr(sys, 'frozen', False)


def get_current_executable():
    """Path to the running executable (frozen builds only)."""
    if is_frozen():
        return sys.executable
    return None


def get_local_version():
    """Get the VERSION string from the running code."""
    try:
        from version import VERSION
        return VERSION
    except Exception:
        pass
    try:
        for gui_file in ("version.py", "gui_main.py", "flash_firmware_gui.py"):
            gui_path = os.path.join(REPO_DIR, gui_file)
            if os.path.exists(gui_path):
                with open(gui_path) as f:
                    for line in f:
                        m = re.match(r'VERSION\s*=\s*"([^"]+)"', line, re.ASCII)
                        if m:
                            return m.group(1)
    except Exception:
        pass
    return None


def get_local_commit():
    """Get local git HEAD commit (git installs only)."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_DIR, capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except Exception:
        return None


def get_releases_url():
    """Return the URL to the releases page."""
    return RELEASES_URL


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

def parse_version(text, tag=False):
    """Parse ``YY.MM.N`` (or ``vYY.MM.N``) into an int tuple, else None.

    With tag=True the leading ``v`` is required, as on release tags. Anything
    with a suffix (``-rc1``, ``.post1``) is rejected, so prereleases never
    parse.
    """
    if not isinstance(text, str):
        return None
    m = (_TAG_RE if tag else _VERSION_RE).fullmatch(text)
    if not m:
        return None
    yy, mm, n = (int(g) for g in m.groups())
    if not 1 <= mm <= 12:
        return None
    return (yy, mm, n)


def version_str(parsed):
    return f"{parsed[0]:02d}.{parsed[1]:02d}.{parsed[2]}"


def is_acceptable(candidate, running, highest_seen):
    """True if ``candidate`` may be installed.

    It must be strictly newer than the running version and not older than
    the highest version seen before. Equal to the highest seen is allowed so
    that a release that was verified but not yet installed (download failed,
    app closed before restart) can be retried.
    """
    if candidate is None or running is None:
        return False
    if candidate <= running:
        return False
    if highest_seen is not None and candidate < highest_seen:
        return False
    return True


# ---------------------------------------------------------------------------
# Settings and state (stored in the app's state.json under "updater")
# ---------------------------------------------------------------------------

def _load_state():
    import firmware_manifest as fm
    return fm._load_state()


def _save_state(state):
    import firmware_manifest as fm
    fm._save_state(state)


def get_settings():
    """Return the updater settings.

    auto_update, last_check, highest_seen, pending, and failed (a version
    that was installed, failed to start and was rolled back).
    """
    try:
        raw = _load_state().get("updater", {})
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    auto = raw.get("auto_update", True)
    last = raw.get("last_check", 0)
    seen = raw.get("highest_seen")
    pending = raw.get("pending")
    failed = raw.get("failed_version")
    return {
        "auto_update": auto if isinstance(auto, bool) else True,
        "last_check": (float(last) if isinstance(last, (int, float))
                       and not isinstance(last, bool) else 0.0),
        "highest_seen": seen if parse_version(seen) else None,
        # A verified update was staged but not yet started (app closed
        # before restarting): the next start checks again even if throttled.
        "pending": pending if parse_version(pending) else None,
        # Never installed automatically again; newer versions are.
        "failed": failed if parse_version(failed) else None,
    }


def _update_settings(**changes):
    try:
        state = _load_state()
        section = state.get("updater")
        if not isinstance(section, dict):
            section = {}
        section.update(changes)
        state["updater"] = section
        _save_state(state)
    except Exception as e:
        _log(f"could not save settings: {e}")


def auto_update_enabled():
    return get_settings()["auto_update"]


def set_auto_update(enabled):
    _update_settings(auto_update=bool(enabled))


def record_seen_version(version):
    """Raise the stored highest-seen version (never lowers it)."""
    new = parse_version(version)
    if new is None:
        return
    cur = parse_version(get_settings()["highest_seen"])
    if cur is None or new > cur:
        _update_settings(highest_seen=version_str(new))


def check_due(settings, now, manual=False):
    """Whether a check should run now."""
    if manual:
        return True
    if not settings.get("auto_update", True):
        return False
    if settings.get("pending"):
        return True
    last = settings.get("last_check") or 0
    if last <= 0:
        return True
    if last > now + 300:  # clock moved backwards; don't stall until it catches up
        return True
    return now - last >= CHECK_INTERVAL_SECONDS


def note_started(cleanup=True):
    """Called by the GUI once its window is up.

    Records the running version as seen, and if this process was launched by
    an update swap, writes the health file the old process is waiting for.
    Then removes what earlier updates left behind (on a background thread).
    """
    try:
        running = get_local_version()
        record_seen_version(running)
        pending = parse_version(get_settings()["pending"])
        if pending is not None and parse_version(running) is not None \
                and parse_version(running) >= pending:
            _update_settings(pending=None)
    except Exception:
        pass
    path = os.environ.pop(HEALTH_ENV, None)
    updated = bool(path) and _write_health_file(path)
    if cleanup:
        # Right after an update the old process may still be running (and,
        # on Windows, holding <binary>.old) for a moment: retry for a while.
        threading.Thread(target=_cleanup_quietly,
                         kwargs={"retries": 30 if updated else 0},
                         daemon=True).start()


def _write_health_file(path):
    parent = os.path.dirname(path)
    if (not os.path.isabs(path) or os.path.basename(path) != "started"
            or not os.path.basename(parent).startswith(_TEMP_PREFIX)
            or not os.path.isdir(parent)):
        return False
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        return True
    except OSError:
        return False


def _cleanup_quietly(retries=0):
    try:
        cleanup_leftovers(retries=retries)
    except Exception as e:
        _log(f"cleanup failed: {e}")


# ---------------------------------------------------------------------------
# HTTPS (redirects followed by hand so a redirect can never leave HTTPS)
# ---------------------------------------------------------------------------

def _new_session():
    """A requests session that sends nothing but our two headers.

    trust_env is off so requests never reads ~/.netrc (it would otherwise
    attach an Authorization header for api.github.com or github.com) and
    ignores REQUESTS_CA_BUNDLE. Proxy variables are still honoured, passed
    per request by _proxies_for().
    """
    import requests
    session = requests.Session()
    session.trust_env = False
    return session


def _proxies_for(url):
    try:
        from requests.utils import get_environ_proxies
        return get_environ_proxies(url) or {}
    except Exception:
        return {}


def _open(url, accept, timeout, session=None):
    if session is None:
        session = _new_session()
    for _ in range(6):
        if not isinstance(url, str) or not url.startswith("https://"):
            raise UpdateVerifyError(f"refusing non-HTTPS URL: {url!r}")
        resp = session.get(url, headers={"User-Agent": USER_AGENT,
                                         "Accept": accept},
                           stream=True, timeout=timeout,
                           allow_redirects=False, auth=None,
                           proxies=_proxies_for(url))
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location", "")
            resp.close()
            url = urljoin(url, location)
            continue
        if resp.status_code != 200:
            resp.close()
            raise UpdateVerifyError(f"HTTP {resp.status_code} for {url}")
        return resp
    raise UpdateVerifyError("too many redirects")


def _fetch_bytes(url, max_bytes, accept="application/octet-stream",
                 timeout=15, session=None,
                 deadline=SMALL_FETCH_DEADLINE_SECONDS, clock=time.monotonic):
    """GET a small file over HTTPS, refusing anything over max_bytes."""
    start = clock()
    resp = _open(url, accept, timeout, session)
    try:
        chunks, total = [], 0
        for chunk in resp.iter_content(16384):
            total += len(chunk)
            if total > max_bytes:
                raise UpdateVerifyError(f"{url} is larger than {max_bytes} bytes")
            if clock() - start > deadline:
                raise UpdateVerifyError(f"{url} took longer than {deadline} s")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        resp.close()


def _download_verified(url, dest_path, size, sha256, progress=None,
                       session=None, deadline=DOWNLOAD_DEADLINE_SECONDS,
                       clock=time.monotonic):
    """Stream url to a new file at dest_path; check size and SHA-256.

    Stops as soon as more than ``size`` bytes arrive. The file is created
    with O_EXCL and mode 0600. On any failure it is removed and the error
    re-raised.
    """
    if (not isinstance(size, int) or isinstance(size, bool)
            or not 0 < size <= MAX_ASSET_BYTES):
        raise UpdateVerifyError(f"asset size {size!r} outside allowed range")
    digest = hashlib.sha256()
    received = 0
    start = clock()
    fd = os.open(dest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            resp = _open(url, "application/octet-stream", 60, session)
            try:
                for chunk in resp.iter_content(65536):
                    received += len(chunk)
                    if received > size:
                        raise UpdateVerifyError(
                            "download is larger than the manifest says")
                    if clock() - start > deadline:
                        raise UpdateVerifyError(
                            f"download took longer than {deadline} s")
                    digest.update(chunk)
                    out.write(chunk)
                    if progress:
                        progress(received, size)
            finally:
                resp.close()
        if received != size:
            raise UpdateVerifyError(
                f"size mismatch: got {received}, manifest says {size}")
        if digest.hexdigest() != sha256:
            raise UpdateVerifyError("SHA-256 mismatch")
    except BaseException:
        try:
            os.unlink(dest_path)
        except OSError:
            pass
        raise


def get_latest_release_full():
    """Query GitHub API for the latest release object, or None on error."""
    try:
        data = _fetch_bytes(API_URL, MAX_API_BYTES,
                            accept="application/vnd.github+json", timeout=10)
        release = json.loads(data)
        return release if isinstance(release, dict) else None
    except Exception as e:
        _log(f"release check failed: {e}")
        return None


def release_assets(release):
    """Map asset name -> {"url", "size"} for assets hosted on this repo."""
    out = {}
    for a in (release or {}).get("assets") or []:
        if not isinstance(a, dict):
            continue
        name, url = a.get("name"), a.get("browser_download_url")
        if (isinstance(name, str) and isinstance(url, str)
                and url.startswith(DOWNLOAD_URL_PREFIX)):
            out[name] = {"url": url, "size": a.get("size")}
    return out


def platform_asset_name():
    if sys.platform.startswith("linux"):
        return ASSET_PATTERNS["linux_appimage"]
    if sys.platform == "win32":
        return ASSET_PATTERNS["windows_exe"]
    if sys.platform == "darwin":
        return ASSET_PATTERNS["macos_dmg"]
    return None


# ---------------------------------------------------------------------------
# Signature and manifest verification
# ---------------------------------------------------------------------------

def parse_public_key(text):
    """Parse a minisign Ed25519 public key (base64 line). Returns (key_id, pk)."""
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except Exception as e:
        raise ValueError("public key is not base64") from e
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise ValueError("not a minisign Ed25519 public key")
    return raw[2:10], raw[10:]


def load_trusted_keys(keys=None):
    """Return {key_id: public_key} for every valid key; placeholders skipped."""
    trusted = {}
    for text in (UPDATE_PUBLIC_KEYS if keys is None else keys):
        try:
            key_id, pk = parse_public_key(text)
        except (ValueError, AttributeError):
            continue
        trusted[key_id] = pk
    return trusted


def verify_minisign(data, signature_text, trusted):
    """Verify a minisign signature over ``data``; return the trusted comment.

    Only prehashed Ed25519 signatures (algorithm ``ED``, minisign's default)
    are accepted. Both the file signature and the global signature over the
    trusted comment must verify with a key from ``trusted``.
    """
    if not trusted:
        raise UpdateVerifyError("no update signing keys are configured")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey)
    except ImportError as e:
        raise UpdateVerifyError("the cryptography package is not installed") from e

    if isinstance(signature_text, bytes):
        try:
            signature_text = signature_text.decode("utf-8")
        except UnicodeDecodeError as e:
            raise UpdateVerifyError("signature is not UTF-8") from e
    lines = signature_text.splitlines()
    if len(lines) < 4 or not lines[0].startswith("untrusted comment:"):
        raise UpdateVerifyError("malformed signature file")
    tc_prefix = "trusted comment: "
    if not lines[2].startswith(tc_prefix):
        raise UpdateVerifyError("malformed signature file (trusted comment)")
    try:
        sig_blob = base64.b64decode(lines[1].strip(), validate=True)
        global_sig = base64.b64decode(lines[3].strip(), validate=True)
    except Exception as e:
        raise UpdateVerifyError("malformed signature file (base64)") from e
    if len(sig_blob) != 74 or len(global_sig) != 64:
        raise UpdateVerifyError("malformed signature file (length)")
    if sig_blob[:2] != b"ED":
        raise UpdateVerifyError("unsupported signature algorithm")
    key_id, sig = sig_blob[2:10], sig_blob[10:]
    pk = trusted.get(key_id)
    if pk is None:
        raise UpdateVerifyError("signed with an unknown key")
    trusted_comment = lines[2][len(tc_prefix):]
    key = Ed25519PublicKey.from_public_bytes(pk)
    try:
        key.verify(sig, hashlib.blake2b(data, digest_size=64).digest())
        key.verify(global_sig, sig + trusted_comment.encode("utf-8"))
    except InvalidSignature as e:
        raise UpdateVerifyError("bad signature") from e
    return trusted_comment


def parse_manifest(data, tag):
    """Validate a signed manifest against the release tag; return the dict."""
    try:
        manifest = json.loads(data.decode("utf-8"))
    except Exception as e:
        raise UpdateVerifyError("manifest is not valid JSON") from e
    if not isinstance(manifest, dict):
        raise UpdateVerifyError("manifest is not an object")
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise UpdateVerifyError("unsupported manifest schema")
    if manifest.get("app") != MANIFEST_APP_ID:
        raise UpdateVerifyError("manifest is for another app")
    tag_version = parse_version(tag, tag=True)
    if tag_version is None or manifest.get("tag") != tag:
        raise UpdateVerifyError("manifest tag does not match the release tag")
    if (manifest.get("version") != tag[1:]
            or parse_version(manifest.get("version")) != tag_version):
        raise UpdateVerifyError("manifest version does not match the release tag")
    if (not isinstance(manifest.get("commit"), str)
            or not _COMMIT_RE.fullmatch(manifest["commit"])):
        raise UpdateVerifyError("manifest commit is not a full SHA-1")
    assets = manifest.get("assets")
    if not isinstance(assets, dict) or not assets:
        raise UpdateVerifyError("manifest lists no assets")
    for name, entry in assets.items():
        if not isinstance(name, str) or not _ASSET_NAME_RE.fullmatch(name):
            raise UpdateVerifyError(f"bad asset name {name!r}")
        if not isinstance(entry, dict):
            raise UpdateVerifyError(f"bad entry for {name}")
        size, sha = entry.get("size"), entry.get("sha256")
        if (not isinstance(size, int) or isinstance(size, bool)
                or not 0 < size <= MAX_ASSET_BYTES):
            raise UpdateVerifyError(f"bad size for {name}")
        if not isinstance(sha, str) or not _SHA256_RE.fullmatch(sha):
            raise UpdateVerifyError(f"bad sha256 for {name}")
    return manifest


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Install targets
# ---------------------------------------------------------------------------

def _dir_writable(directory):
    """Really try to create a file (os.access ignores Windows ACLs)."""
    try:
        fd, probe = tempfile.mkstemp(dir=directory, prefix="." + _TEMP_PREFIX)
        os.close(fd)
        os.unlink(probe)
        return True
    except OSError:
        return False


def install_target():
    """Path of the binary a verified download may replace, or None.

    Linux: only an AppImage (the AppImage runtime exports its path as
    $APPIMAGE; sys.executable points inside the read-only mount). deb/rpm
    installs live under /usr and get the link. Windows: the portable
    FlintWave-Flash.exe in a folder the user can write to (the installer copy
    in Program Files is normally not). macOS: never (the .dmg needs the user).
    """
    if is_flatpak() or not is_frozen():
        return None
    if sys.platform.startswith("linux"):
        path = _appimage_path()
        if path is None:
            return None
    elif sys.platform == "win32":
        path = os.path.abspath(sys.executable)
        if os.path.basename(path).lower() != ASSET_PATTERNS["windows_exe"].lower():
            return None
    else:
        return None
    if not os.access(path, os.W_OK) or not _dir_writable(os.path.dirname(path)):
        return None
    return path


def _appimage_path():
    """The AppImage this process runs from, or None.

    $APPIMAGE is inherited by every child process, so a deb/rpm copy started
    from another AppImage (a terminal, a launcher) would see that other
    file. Trust it only if this process really runs from the mount named in
    $APPDIR and the file is ours by name.
    """
    appimage = os.environ.get("APPIMAGE", "")
    appdir = os.environ.get("APPDIR", "")
    if not (appimage and appdir and os.path.isabs(appimage)
            and os.path.isabs(appdir)):
        return None
    mount = os.path.realpath(appdir)
    exe = os.path.realpath(sys.executable or "")
    if mount in ("/", "") or not exe.startswith(mount.rstrip(os.sep) + os.sep):
        return None
    path = os.path.realpath(appimage)
    name = os.path.basename(path)
    if (not name.startswith(APPIMAGE_NAME_PREFIX) or not name.endswith(".AppImage")
            or not os.path.isfile(path)):
        return None
    return path


def install_mode():
    """"flatpak", "git", "binary", or None (no way to self-update)."""
    if is_flatpak():
        return "flatpak"
    if is_git_install():
        return "git"
    if install_target():
        return "binary"
    return None


def can_auto_install():
    """Whether this install can update itself (git checkout or swappable binary)."""
    return install_mode() in ("git", "binary")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def check_and_prepare(manual=False, now=None, progress=None):
    """Check for an update and, when possible, install or stage it.

    Never raises; see UpdateResult for the outcomes.
    """
    if not _check_lock.acquire(blocking=False):
        return UpdateResult("busy")
    try:
        return _check_and_prepare(manual, time.time() if now is None else now,
                                  progress)
    except Exception as e:  # never break the app over an update
        _log(f"update check failed: {e}")
        return UpdateResult("error", reason="exception")
    finally:
        _check_lock.release()


def _check_and_prepare(manual, now, progress):
    settings = get_settings()
    if not manual and not settings["auto_update"]:
        return UpdateResult("disabled")
    if not check_due(settings, now, manual):
        return UpdateResult("throttled")
    # Only the attempt time is stored up front. "pending" stays as it is
    # until this check knows better, so a failed request does not lose a
    # staged update.
    _update_settings(last_check=now)
    result = _check(settings, progress)
    if (settings["pending"] and result.status in ("current", "link")
            and result.reason not in _TRANSIENT_REASONS):
        # The staged update is no longer the one to install.
        _update_settings(pending=None)
        _discard_staged_file()
    return result


# Reasons that may clear up by themselves; a staged update is kept.
_TRANSIENT_REASONS = ("download",)


def _check(settings, progress):
    running = parse_version(get_local_version())
    if running is None:
        return UpdateResult("error", reason="local_version")

    release = get_latest_release_full()
    if release is None:
        return UpdateResult("error", reason="network")
    if release.get("draft") or release.get("prerelease"):
        return UpdateResult("current")
    tag = release.get("tag_name")
    remote = parse_version(tag, tag=True)
    if remote is None:
        return UpdateResult("current")
    version = version_str(remote)
    if not is_acceptable(remote, running, parse_version(settings["highest_seen"])):
        return UpdateResult("current", version=version)
    failed = parse_version(settings["failed"])
    if failed is not None and remote <= failed:
        # Installed once, did not start, rolled back: never again
        # automatically. A newer release is tried normally.
        return UpdateResult("link", version, reason="failed_before")

    assets = release_assets(release)
    if MANIFEST_NAME not in assets or SIGNATURE_NAME not in assets:
        _log(f"{tag} has no signed update manifest; showing the link")
        return UpdateResult("link", version, reason="no_manifest")
    trusted = load_trusted_keys()
    if not trusted:
        return UpdateResult("link", version, reason="no_keys")
    try:
        manifest_bytes = _fetch_bytes(assets[MANIFEST_NAME]["url"],
                                      MAX_MANIFEST_BYTES)
        sig_bytes = _fetch_bytes(assets[SIGNATURE_NAME]["url"],
                                 MAX_SIGNATURE_BYTES)
    except Exception as e:
        _log(f"manifest download failed: {e}")
        return UpdateResult("link", version, reason="download")
    try:
        verify_minisign(manifest_bytes, sig_bytes, trusted)
        manifest = parse_manifest(manifest_bytes, tag)
    except UpdateVerifyError as e:
        _log(f"{tag} manifest rejected: {e}")
        return UpdateResult("link", version, reason="verify")

    # Only a verified manifest may raise the high-water mark; an unsigned
    # response must not be able to block future updates.
    record_seen_version(version)

    mode = install_mode()
    if mode == "git":
        return _prepare_git(manifest, tag, version)
    if mode == "binary":
        return _prepare_binary(manifest, assets, version, progress)
    return UpdateResult("link", version, reason=mode or "manual")


def _mark_failed(version):
    """Remember a version that did not start, so it is not retried."""
    _update_settings(failed_version=version, pending=None)


# ---------------------------------------------------------------------------
# Binary installs
# ---------------------------------------------------------------------------

def _is_regular_file(path):
    """True for a regular file; False for a symlink, folder or nothing."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _remove(path):
    try:
        if os.path.lexists(path):
            os.remove(path)
        return True
    except OSError:
        return False


def _discard_staged_file():
    target = install_target()
    if target:
        _remove(target + ".update")


def _prepare_binary(manifest, assets, version, progress):
    global _staged
    target = install_target()
    name = platform_asset_name()
    entry = manifest["assets"].get(name) if name else None
    asset = assets.get(name) if name else None
    if not target or not entry or not asset:
        return UpdateResult("link", version, reason="no_asset")
    if asset.get("size") != entry["size"]:
        _log("release asset size differs from the signed manifest")
        return UpdateResult("link", version, reason="verify")

    staged = target + ".update"
    try:
        reuse = (_is_regular_file(staged)
                 and sha256_file(staged) == entry["sha256"])
    except OSError:
        reuse = False
    if reuse:
        # Verified and staged on an earlier run; the app was closed before
        # it restarted. No need to download again.
        _staged = {"target": target, "staged": staged,
                   "sha256": entry["sha256"], "version": version}
        _update_settings(pending=version)
        return UpdateResult("ready", version, kind="binary")
    # Anything else there (an older staged release, a symlink, a partial
    # copy) is no longer valid.
    _remove(staged)

    tmpdir = tempfile.mkdtemp(prefix=_TEMP_PREFIX)
    try:
        os.chmod(tmpdir, 0o700)
        downloaded = os.path.join(tmpdir, name)
        try:
            _download_verified(asset["url"], downloaded, entry["size"],
                               entry["sha256"], progress)
        except UpdateVerifyError as e:
            _log(f"download rejected: {e}")
            return UpdateResult("link", version, reason="verify")
        except Exception as e:
            _log(f"download failed: {e}")
            return UpdateResult("link", version, reason="download")
        try:
            staged = _stage(downloaded, target, entry["sha256"])
        except Exception as e:
            _log(f"staging failed: {e}")
            return UpdateResult("link", version, reason="stage")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    _staged = {"target": target, "staged": staged,
               "sha256": entry["sha256"], "version": version}
    _update_settings(pending=version)
    return UpdateResult("ready", version, kind="binary")


def _stage(src, target, sha256):
    """Copy a verified file to ``<target>.update`` atomically; re-check hash."""
    directory = os.path.dirname(target)
    staged = target + ".update"
    fd, tmp = tempfile.mkstemp(dir=directory, prefix="." + _TEMP_PREFIX)
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out, 1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        if sys.platform != "win32":
            os.chmod(tmp, 0o755)
        if sha256_file(tmp) != sha256:
            raise UpdateVerifyError("staged copy does not match")
        os.replace(tmp, staged)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return staged


def staged_version():
    if _staged:
        return _staged["version"]
    if _staged_git:
        return _staged_git["version"]
    return None


def _child_env(health_file):
    env = dict(os.environ)
    env[HEALTH_ENV] = health_file
    # PyInstaller >= 6.9 treats a child started from the same executable
    # path with the parent's environment as one of its own worker
    # processes and reuses the parent's unpacked _MEI folder, which the
    # parent deletes when it exits. The new version must start as a fresh,
    # independent application.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for key in list(env):
        if key == "_MEIPASS2" or key.startswith("_PYI_"):
            del env[key]
    # PyInstaller's bootloader rewrites LD_LIBRARY_PATH for its own process;
    # give the new binary the user's original value.
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    elif is_frozen():
        env.pop("LD_LIBRARY_PATH", None)
    return env


def apply_staged_update(launcher=None, sleep=time.sleep,
                        timeout=HEALTH_TIMEOUT_SECONDS):
    """Swap the staged binary in, start it, and roll back if it fails.

    Returns True when the new version started (the caller should exit),
    False when nothing changed or the swap was rolled back (the caller keeps
    running the old version). A version that was swapped in but did not
    start is remembered and never installed automatically again.
    """
    global _staged
    if is_flatpak() or not _staged:
        return False
    info, _staged = _staged, None
    target, staged = info["target"], info["staged"]
    launcher = launcher or subprocess.Popen

    try:
        if not _is_regular_file(staged):
            raise UpdateVerifyError("staged file is missing or not a regular file")
        if sha256_file(staged) != info["sha256"]:
            raise UpdateVerifyError("staged file changed since it was verified")
    except Exception as e:
        _log(f"not applying update: {e}")
        _remove(staged)
        _update_settings(pending=None)
        return False

    backup = target + ".old"
    try:
        if os.path.lexists(backup):
            os.remove(backup)
        if sys.platform == "win32":
            # A running .exe can be renamed but not overwritten.
            os.rename(target, backup)
            try:
                os.rename(staged, target)
            except OSError:
                os.rename(backup, target)
                raise
        else:
            try:
                os.link(target, backup)
            except OSError:
                shutil.copy2(target, backup)
            os.replace(staged, target)
    except Exception as e:
        _log(f"swap failed: {e}")
        _remove(staged)
        _mark_failed(info["version"])
        return False

    health_dir = tempfile.mkdtemp(prefix=_TEMP_PREFIX)
    health_file = os.path.join(health_dir, "started")
    args = [target] + sys.argv[1:]
    try:
        try:
            proc = launcher(args, env=_child_env(health_file), close_fds=True)
        except Exception as e:
            _log(f"new version did not launch: {e}")
            proc = None
        healthy = proc is not None and _wait_healthy(proc, health_file,
                                                     sleep, timeout)
    finally:
        shutil.rmtree(health_dir, ignore_errors=True)
    if healthy:
        return True

    _log("new version failed to start; rolling back")
    try:
        os.replace(backup, target)
    except Exception as e:
        _log(f"rollback failed: {e}")
    _mark_failed(info["version"])
    # This process is still the old version; keep running it.
    return False


def _wait_healthy(proc, health_file, sleep, timeout):
    waited = 0.0
    while waited < timeout:
        if os.path.exists(health_file):
            return True
        if proc.poll() is not None:
            return os.path.exists(health_file)
        sleep(0.25)
        waited += 0.25
    # Still running but silent: it is up, just slow. Don't kill it.
    return proc.poll() is None or os.path.exists(health_file)


def cleanup_leftovers(now=None, sleep=time.sleep, retries=0, tempdir=None):
    """Remove files earlier updates left behind next to the binary.

    * ``<binary>.old`` once this (new) version has started. On Windows the
      old process may still hold it for a moment, so ``retries`` tries again
      every two seconds.
    * ``<binary>.update`` when no staged update is waiting.
    * ``.flintwave-update-*`` staging files and ``flintwave-update-*`` temp
      folders older than a day (a crash or power cut mid-download).
    """
    now = time.time() if now is None else now
    target = install_target()
    if target:
        old = target + ".old"
        for attempt in range(retries + 1):
            if _remove(old):
                break
            if attempt < retries:
                sleep(2)
        # Not while a check may be staging one right now.
        if (not get_settings()["pending"] and not _staged
                and not _check_lock.locked()):
            _remove(target + ".update")
        _remove_stale(os.path.dirname(target), "." + _TEMP_PREFIX, now,
                      folders=False)
    _remove_stale(tempdir or tempfile.gettempdir(), _TEMP_PREFIX, now,
                  folders=True)


def _remove_stale(directory, prefix, now, folders):
    try:
        names = os.listdir(directory)
    except OSError:
        return
    uid = os.getuid() if hasattr(os, "getuid") else None
    for name in names:
        if not name.startswith(prefix):
            continue
        path = os.path.join(directory, name)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if now - st.st_mtime < _STALE_TEMP_SECONDS:
            continue
        if uid is not None and st.st_uid != uid:
            continue
        if folders and stat.S_ISDIR(st.st_mode):
            shutil.rmtree(path, ignore_errors=True)
        elif not folders and stat.S_ISREG(st.st_mode):
            _remove(path)


def restart_app():
    """Re-launch a git install in place (execv) after a fast-forward."""
    python = sys.executable
    os.execv(python, [python] + sys.argv)


def exit_for_restart():
    """End this process after apply_staged_update() started the new one."""
    os._exit(0)


# ---------------------------------------------------------------------------
# Git installs
# ---------------------------------------------------------------------------

def _git(*args, timeout=30):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", *args], cwd=REPO_DIR, capture_output=True,
                          text=True, timeout=timeout, env=env)


def _verify_origin():
    """Verify git remote origin matches expected repositories."""
    try:
        result = _git("remote", "get-url", "origin", timeout=5)
        if result.returncode == 0:
            return result.stdout.strip() in EXPECTED_ORIGINS
    except Exception:
        pass
    return False


def _get_update_branch():
    """The remote's default branch (origin/HEAD), falling back to master."""
    try:
        result = _git("symbolic-ref", "refs/remotes/origin/HEAD", timeout=5)
        if result.returncode == 0:
            ref = result.stdout.strip()
            if ref.startswith("refs/remotes/origin/"):
                return ref[len("refs/remotes/origin/"):]
    except Exception:
        pass
    return "master"


_CANDIDATE_REF = "refs/flintwave-updater/candidate"
# Set by a successful git prepare; consumed by apply_git_update().
_staged_git = None


def _git_checkout_state():
    """Reason the checkout must be left alone, or None if it may move."""
    if not _verify_origin():
        return "git_origin"
    branch = _get_update_branch()
    head_ref = _git("symbolic-ref", "--short", "-q", "HEAD", timeout=5)
    if head_ref.returncode != 0 or head_ref.stdout.strip() != branch:
        return "git_branch"
    status = _git("status", "--porcelain", "--untracked-files=no", timeout=10)
    if status.returncode != 0 or status.stdout.strip():
        return "git_dirty"
    return None


def _prepare_git(manifest, tag, version):
    """Fetch the signed tag and check it; the fast-forward waits for restart."""
    global _staged_git
    if not isinstance(tag, str) or not _TAG_RE.fullmatch(tag):
        return UpdateResult("link", version, reason="git")
    reason = _git_checkout_state()
    if reason:
        return UpdateResult("link", version, reason=reason)

    # Fetch only the tag, into a private ref, so the user's own tags and
    # remote-tracking branches are left alone.
    fetch = _git("fetch", "--no-tags", "origin",
                 f"+refs/tags/{tag}:{_CANDIDATE_REF}", timeout=60)
    if fetch.returncode != 0:
        _log(f"git fetch failed: {fetch.stderr.strip()}")
        return UpdateResult("link", version, reason="git_fetch")
    rev = _git("rev-parse", "--verify", "-q", _CANDIDATE_REF + "^{commit}",
               timeout=5)
    commit = rev.stdout.strip()
    if rev.returncode != 0 or commit != manifest["commit"]:
        _log(f"tag {tag} points at {commit or '?'}, manifest says "
             f"{manifest['commit']}")
        return UpdateResult("link", version, reason="git_commit")

    head = _git("rev-parse", "HEAD", timeout=5).stdout.strip()
    if head == commit:
        return UpdateResult("current", version)
    if _git("merge-base", "--is-ancestor", commit, "HEAD").returncode == 0:
        return UpdateResult("current", version)  # already contains the release
    if _git("merge-base", "--is-ancestor", "HEAD", commit).returncode != 0:
        return UpdateResult("link", version, reason="git_diverged")
    _staged_git = {"commit": commit, "version": version}
    return UpdateResult("ready", version, kind="git")


def apply_git_update():
    """Fast-forward to the commit _prepare_git checked; True on success.

    Runs at restart time, so the checkout only changes when the app is about
    to re-launch. Every check is repeated, since the user may have edited or
    switched branches since the update was found.
    """
    global _staged_git
    info, _staged_git = _staged_git, None
    if not info:
        return False
    commit = info["commit"]
    if not _COMMIT_RE.fullmatch(commit):
        return False
    if _git_checkout_state():
        return False
    rev = _git("rev-parse", "--verify", "-q", _CANDIDATE_REF + "^{commit}",
               timeout=5)
    if rev.returncode != 0 or rev.stdout.strip() != commit:
        return False
    if _git("merge-base", "--is-ancestor", "HEAD", commit).returncode != 0:
        return False
    merge = _git("merge", "--ff-only", commit, timeout=60)
    if merge.returncode != 0:
        _log(f"git fast-forward failed: {merge.stderr.strip()}")
        return False
    return True
