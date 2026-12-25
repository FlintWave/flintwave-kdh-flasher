"""
Remote firmware manifest fetcher and local flash state tracker.

Fetches firmware_manifest.json from the GitHub repo to discover new
firmware versions without requiring an app update. Caches the manifest
locally and tracks which firmware versions have been flashed to each radio.
"""

import json
import logging
import os
import re
import tempfile
import time
from datetime import datetime, timezone

import requests

MANIFEST_URL = (
    "https://raw.githubusercontent.com/FlintWave/flintwave-kdh-flasher"
    "/master/firmware_manifest.json"
)
USER_AGENT = "flintwave-flash/1.0 (https://github.com/FlintWave/flintwave-kdh-flasher)"

STATE_DIR = os.path.join(os.path.expanduser("~"), ".flintwave-flash")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
_LEGACY_STATE_DIR = os.path.join(os.path.expanduser("~"), ".flintwave-kdh-flasher")

MANIFEST_CACHE_TTL = 300  # 5 minutes

# The repository's firmware_manifest.json, shipped inside the app (build.spec
# datas; source and git installs read it from the checkout). Used only when
# neither a fetched nor a cached manifest is available, so a download always
# has a SHA-256 pin, even on a first launch without network.
BUNDLED_MANIFEST_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "firmware_manifest.json")


def _migrate_state_dir():
    """One-shot rename of the pre-rebrand user-data dir.

    If the legacy ~/.flintwave-kdh-flasher exists and the new
    ~/.flintwave-flash does not, rename it so cached manifest data and
    last-flashed records survive the rebrand. Silent on failure — the rest of
    the module recreates the dir as needed via _save_state.
    """
    try:
        if os.path.isdir(_LEGACY_STATE_DIR) and not os.path.exists(STATE_DIR):
            os.rename(_LEGACY_STATE_DIR, STATE_DIR)
    except OSError:
        pass


_migrate_state_dir()


def _load_state():
    """Load state from disk. Returns empty dict on missing/corrupt file."""
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _save_state(state):
    """Write state atomically (temp file + rename)."""
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_DIR, suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp, STATE_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def fetch_manifest(force=False):
    """Fetch the remote firmware manifest, with caching.

    Returns the manifest dict (the "radios" key mapping radio IDs to info).
    If the fetch fails: the cached copy, else the copy bundled with the app,
    else None.
    """
    state = _load_state()
    cache = state.get("manifest_cache", {})

    # Use cache if fresh enough
    if not force and cache.get("data") and cache.get("last_fetched"):
        try:
            age = time.time() - cache["last_fetched"]
            if age < MANIFEST_CACHE_TTL:
                return cache["data"]
        except (TypeError, ValueError):
            pass

    # Fetch from remote
    try:
        resp = requests.get(
            MANIFEST_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=10,
        )
        resp.raise_for_status()
        manifest = resp.json()
        radios = manifest.get("radios", {})

        # Cache it
        state["manifest_cache"] = {
            "last_fetched": time.time(),
            "data": radios,
        }
        _save_state(state)
        return radios

    except Exception:
        # Return stale cache if available, else the copy shipped with the app
        if cache.get("data"):
            return cache["data"]
        return load_bundled_manifest()


def load_bundled_manifest(path=None):
    """The "radios" mapping of the manifest shipped with the app, or None."""
    try:
        with open(path or BUNDLED_MANIFEST_FILE, encoding="utf-8") as f:
            radios = json.load(f).get("radios")
    except (OSError, ValueError, AttributeError):
        return None
    return radios if isinstance(radios, dict) and radios else None


def get_radio_firmware_info(radio_id, manifest=None):
    """Look up firmware info for a radio from the manifest.

    A pure read of the manifest dict passed in (safe on the GUI thread: no
    network). Downloads only ever use these hash-pinned entries; a newer
    version scraped from radtels.com is a notice only (get_scraped_hint).

    Returns dict with keys: firmware_version, firmware_url, firmware_sha256,
    release_notes. Returns None if radio not in manifest (or no manifest).
    """
    return manifest.get(radio_id) if manifest else None


# Radtel scrape results, filled by refresh_scraped_hints() on the background
# manifest thread and only read on the GUI thread. A failed scrape is not
# retried for SCRAPE_FAILURE_TTL seconds.
SCRAPE_FAILURE_TTL = 3600
_scraped_hints = {}       # radio_id -> scraped info dict
_scrape_failed_at = {}    # radio_id -> time.time() of last failed scrape


def refresh_scraped_hints(now=None):
    """Scrape radtels.com for each Radtel radio (background thread only)."""
    now = time.time() if now is None else now
    for radio_id in _RADTEL_SCRAPE_PATTERNS:
        failed = _scrape_failed_at.get(radio_id)
        if failed is not None and now - failed < SCRAPE_FAILURE_TTL:
            continue
        scraped = _scrape_radtel_firmware(radio_id)
        if scraped:
            _scraped_hints[radio_id] = scraped
            _scrape_failed_at.pop(radio_id, None)
        else:
            _scrape_failed_at[radio_id] = now


def get_scraped_hint(radio_id, manifest=None):
    """Newer version seen on radtels.com than the pinned manifest entry, or
    None. Pure read of the cache refresh_scraped_hints() fills."""
    scraped = _scraped_hints.get(radio_id)
    if not scraped or not scraped.get("firmware_version"):
        return None
    info = get_radio_firmware_info(radio_id, manifest)
    pinned = (info or {}).get("firmware_version")
    if not pinned:
        return scraped["firmware_version"]
    from firmware_version import compare_versions
    if compare_versions(scraped["firmware_version"], pinned) == 1:
        return scraped["firmware_version"]
    return None


RADTEL_DOWNLOAD_URL = "https://www.radtels.com/pages/software-download"

# Radtel scraper: radio_id -> regex to find firmware archive URLs on the page
_RADTEL_SCRAPE_PATTERNS = {
    "rt-470": re.compile(
        r'(https://cdn\.shopify(?:cdn)?\.(?:com|net)/s/files/[^\s"?]+RT-?470[^\s"?]*\.rar)',
        re.IGNORECASE,
    ),
    "rt-490": re.compile(
        r'(https://cdn\.shopify(?:cdn)?\.(?:com|net)/s/files/[^\s"?]+(?:rt.?490|Firmware_Version)[^\s"?]*\.(?:zip|rar))',
        re.IGNORECASE,
    ),
}

# Exclude CPS/programming software and beta builds
_RADTEL_EXCLUDE = re.compile(
    r'CPS|Programming|Software|CHIRP|Driver|Setup|Installer|[Bb]eta', re.IGNORECASE
)

_radtel_page_cache = None
_radtel_page_cache_time = 0


def _fetch_radtel_page():
    """Fetch and cache the Radtel download page HTML."""
    global _radtel_page_cache, _radtel_page_cache_time

    if _radtel_page_cache and (time.time() - _radtel_page_cache_time) < MANIFEST_CACHE_TTL:
        return _radtel_page_cache

    resp = requests.get(
        RADTEL_DOWNLOAD_URL,
        headers={"User-Agent": USER_AGENT},
        timeout=10,
    )
    resp.raise_for_status()
    _radtel_page_cache = resp.text
    _radtel_page_cache_time = time.time()
    return _radtel_page_cache


def _scrape_radtel_firmware(radio_id):
    """Scrape the Radtel download page for the latest firmware.

    Returns a firmware info dict or None.
    """
    pattern = _RADTEL_SCRAPE_PATTERNS.get(radio_id)
    if not pattern:
        return None

    try:
        html = _fetch_radtel_page()
        urls = pattern.findall(html)
        if not urls:
            return None

        # Filter out CPS/software links, keep only firmware
        urls = [u for u in urls if not _RADTEL_EXCLUDE.search(u)]
        if not urls:
            return None

        # Find the highest version among the URLs
        from firmware_version import parse_version, extract_version_from_filename
        best_url = None
        best_ver = None
        best_parsed = (0, 0, 0, 0)
        for url in set(urls):
            filename = url.rsplit("/", 1)[-1]
            ver = extract_version_from_filename(filename)
            if ver:
                parsed = parse_version(ver)
                if parsed > best_parsed:
                    best_parsed = parsed
                    best_ver = ver
                    best_url = url

        if not best_url or best_parsed == (0, 0, 0, 0):
            return None

        return {
            "firmware_version": best_ver,
            "firmware_url": best_url,
            "firmware_sha256": None,
            "release_notes": f"v{best_ver} (from radtels.com)",
        }

    except Exception:
        return None


def record_flash(radio_id, version, sha256):
    """Record a successful flash to local state."""
    state = _load_state()
    if "last_flashed" not in state:
        state["last_flashed"] = {}
    state["last_flashed"][radio_id] = {
        "version": version,
        "firmware_sha256": sha256,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    # A successful flash replaces any version the user typed in earlier.
    if isinstance(state.get("installed_versions"), dict):
        state["installed_versions"].pop(radio_id, None)
    _save_state(state)


def get_last_flashed(radio_id):
    """Get the last-flashed firmware info for a radio.

    Returns dict with version, firmware_sha256, timestamp, or None.
    """
    state = _load_state()
    return state.get("last_flashed", {}).get(radio_id)


def get_user_version(radio_id):
    """Return the installed version the user typed in for a radio, or None."""
    state = _load_state()
    entry = state.get("installed_versions", {})
    entry = entry.get(radio_id) if isinstance(entry, dict) else None
    version = entry.get("version") if isinstance(entry, dict) else None
    return version if isinstance(version, str) and version.strip() else None


def set_user_version(radio_id, version):
    """Remember a user-entered installed version for a radio.

    A falsy/blank version clears the stored entry. Replaced by the flashed
    version after a successful flash (see record_flash).
    """
    state = _load_state()
    versions = state.get("installed_versions")
    if not isinstance(versions, dict):
        versions = state["installed_versions"] = {}
    version = (version or "").strip()
    if version:
        versions[radio_id] = {
            "version": version,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    else:
        versions.pop(radio_id, None)
    _save_state(state)


_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_log = logging.getLogger(__name__)


def _valid_older_entry(entry):
    """Return a cleaned older_versions entry, or None when malformed.

    Pinned exactly like the current release: https URL on an allowed
    download domain and a 64-hex SHA-256. Unknown keys are ignored.
    """
    from urllib.parse import urlparse
    from firmware_download import ALLOWED_DOMAINS
    try:
        version = entry["version"]
        url = entry["url"]
        sha = entry["sha256"]
        if not (isinstance(version, str) and version.strip()
                and isinstance(url, str) and isinstance(sha, str)):
            return None
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOMAINS:
            return None
        if ".." in parsed.path or not _SHA256_RE.match(sha):
            return None
    except (KeyError, TypeError):
        return None
    clean = {"version": version.strip(), "url": url, "sha256": sha.lower()}
    for key in ("notes", "date"):
        val = entry.get(key)
        if isinstance(val, str) and val:
            clean[key] = val
    return clean


def get_older_versions(radio_id, manifest=None):
    """Older releases listed for a radio under ``older_versions``.

    Returns validated entries, newest first when comparable. Malformed
    entries are dropped with a log line; the rest still load. Old app
    versions never read this key, so top-level fields are unaffected.
    """
    import functools
    from firmware_version import compare_versions
    # Pure read (called on the GUI thread): no manifest means no entries.
    info = manifest.get(radio_id) if manifest else None
    raw = info.get("older_versions") if isinstance(info, dict) else None
    if not isinstance(raw, list):
        return []
    entries = []
    for entry in raw:
        clean = _valid_older_entry(entry) if isinstance(entry, dict) else None
        if clean is None:
            _log.warning("dropping malformed older_versions entry for %s: %r",
                         radio_id, entry)
        else:
            entries.append(clean)

    def _cmp(a, b):
        return compare_versions(b["version"], a["version"]) or 0  # newest first
    return sorted(entries, key=functools.cmp_to_key(_cmp))


# Sentinel firmware version used when the version can't be parsed from the
# filename, so nag suppression degrades to keying on radio id alone instead of
# crashing or never suppressing.
TEST_REPORT_UNKNOWN_VERSION = "unknown"


def mark_test_report(radio_id, version, status):
    """Record that a community test report was submitted or explicitly skipped.

    Keyed by (radio id, firmware version); `status` is "submitted" or
    "skipped". A falsy version falls back to a sentinel so suppression still
    works for firmware whose version can't be parsed from the filename.
    """
    version = version or TEST_REPORT_UNKNOWN_VERSION
    state = _load_state()
    if "test_reports" not in state:
        state["test_reports"] = {}
    if radio_id not in state["test_reports"]:
        state["test_reports"][radio_id] = {}
    state["test_reports"][radio_id][version] = status
    _save_state(state)


def get_test_report_status(radio_id, version):
    """Return the stored test-report status for a radio+version, or None.

    Uses the same falsy-version fallback as mark_test_report so a lookup and a
    write for an unparseable version resolve to the same sentinel key.
    """
    version = version or TEST_REPORT_UNKNOWN_VERSION
    state = _load_state()
    return state.get("test_reports", {}).get(radio_id, {}).get(version)


def get_language(default="en"):
    """Return the persisted UI language code, or the default if none stored."""
    state = _load_state()
    code = state.get("language")
    return code if isinstance(code, str) and code else default


def set_language(code):
    """Persist the user's UI language choice."""
    state = _load_state()
    state["language"] = code
    _save_state(state)


def get_ui_sashes():
    """Return persisted splitter sash ratios ({"main": float, "bottom":
    float}) or {} if none stored / malformed."""
    state = _load_state()
    value = state.get("ui_sashes", {})
    return value if isinstance(value, dict) else {}


def set_ui_sashes(main_ratio, bottom_ratio):
    """Persist the window's splitter sash ratios (0..1 of the pane span)."""
    state = _load_state()
    state["ui_sashes"] = {"main": round(float(main_ratio), 4),
                          "bottom": round(float(bottom_ratio), 4)}
    _save_state(state)


# Interface preferences (Preferences dialog, View menu). Stored under
# "ui_prefs" in the same state file as everything above; values are
# validated by the callers (gui_workflow.normalize_text_scale,
# theme_tokens.normalize_appearance), so a corrupt file falls back safely.
UI_PREF_DEFAULTS = {
    "text_scale": 100,
    "appearance": "system",
    "font_family": "sans",
    "details_shown": True,
}


def get_ui_pref(key, default=None):
    """Return one persisted interface preference, or ``default`` (falling
    back to UI_PREF_DEFAULTS) when absent or the stored block is malformed."""
    if default is None:
        default = UI_PREF_DEFAULTS.get(key)
    prefs = _load_state().get("ui_prefs", {})
    if not isinstance(prefs, dict) or key not in prefs:
        return default
    return prefs[key]


def set_ui_pref(key, value):
    """Persist one interface preference."""
    state = _load_state()
    prefs = state.get("ui_prefs")
    if not isinstance(prefs, dict):
        prefs = {}
    prefs[key] = value
    state["ui_prefs"] = prefs
    _save_state(state)
