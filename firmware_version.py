"""
Firmware version parsing and comparison.

Handles version strings found in KDH radio firmware filenames:
  - "0.53", "V0.53"           → (0, 53, 0, 0)
  - "1.27a", "V2.13A"        → (1, 27, 0, 1) / (2, 13, 0, 1)
  - "1.0.7", "1.0.7a"        → (1, 0, 7, 0) / (1, 0, 7, 1)
  - None / unparseable       → (0, 0, 0, 0)

Radtel uses two numbering schemes for the RT-490 (two-part "1.25a" and
three-part "1.0.7") with no established ordering between them, so
compare_versions() returns None when asked to order one against the other.
"""

import re


_VERSION_RE = re.compile(r'^(\d+)\.(\d+)(?:\.(\d+))?([a-zA-Z])?$')


def parse_version(version_str):
    """Parse a version string into a comparable tuple.

    Returns (major, minor, patch, alpha_ordinal). patch is 0 for two-part
    versions; alpha_ordinal is 0 for no suffix, 1 for 'a', 2 for 'b', etc.
    The letter is last so "1.0.7" < "1.0.7a" < "1.0.8".
    """
    if not version_str:
        return (0, 0, 0, 0)

    s = version_str.strip().lstrip("Vv")
    m = _VERSION_RE.match(s)
    if not m:
        return (0, 0, 0, 0)

    major = int(m.group(1))
    minor = int(m.group(2))
    patch = int(m.group(3)) if m.group(3) else 0
    alpha = ord(m.group(4).lower()) - ord('a') + 1 if m.group(4) else 0
    return (major, minor, patch, alpha)


def _part_count(version_str):
    """Number of numeric components (2 or 3), or None if unparseable."""
    if not version_str:
        return None
    m = _VERSION_RE.match(version_str.strip().lstrip("Vv"))
    if not m:
        return None
    return 3 if m.group(3) else 2


def extract_version_from_filename(filename):
    """Extract a version string from a firmware filename.

    Examples:
        "BTECH_V0.53_260116.kdhx"         → "0.53"
        "UV25Pro_NRF_401+_V0.20_250217.kdhx" → "0.20"
        "RT-470_2.13A.rar"                 → "2.13A"
        "1.27a_firmware_240523.rar"        → "1.27a"
        "Firmware_Version_1.03.zip"        → "1.03"
        "rt-490gps_AT_20230616_2_v1.0.7.kdhx" → "1.0.7"
        "random.kdhx"                      → None
    """
    if not filename:
        return None

    # Pattern 1: V/v prefix followed by version (e.g., V0.53, V0.20)
    m = re.search(r'[Vv](\d+\.\d+(?:\.\d+)?[a-zA-Z]?)', filename)
    if m:
        return m.group(1)

    # Pattern 2: _version_ or -version. (e.g., _2.13A.rar, _1.03.zip)
    m = re.search(r'[_\-](\d+\.\d+(?:\.\d+)?[a-zA-Z]?)(?:[_.\-]|$)', filename)
    if m:
        return m.group(1)

    # Pattern 3: starts with version (e.g., 1.27a_firmware)
    m = re.match(r'^(\d+\.\d+(?:\.\d+)?[a-zA-Z]?)[_\-]', filename)
    if m:
        return m.group(1)

    return None


def compare_versions(v1, v2):
    """Compare two version strings.

    Returns -1 if v1 < v2, 0 if equal, 1 if v1 > v2, or None when the two
    use different numbering schemes (two-part vs three-part) and so have no
    established order. Callers must treat None as "no statement" and not
    claim older/newer. Unparseable input sorts as oldest (unchanged).
    """
    c1, c2 = _part_count(v1), _part_count(v2)
    if c1 and c2 and c1 != c2:
        return None
    t1 = parse_version(v1)
    t2 = parse_version(v2)
    if t1 < t2:
        return -1
    if t1 > t2:
        return 1
    return 0


def is_newer(candidate, baseline):
    """Return True if candidate is strictly newer than baseline.

    False when the versions are not comparable (different schemes).
    """
    return compare_versions(candidate, baseline) == 1
