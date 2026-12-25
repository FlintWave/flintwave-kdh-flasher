#!/usr/bin/env python3
"""Check a release folder the way the app will, before it is published.

    python3 tools/verify_update_release.py --tag v26.12.4 release-assets

Verifies update-manifest.json.minisig with the public keys compiled into
updater.py, validates the manifest against the tag, and checks every listed
file's size and SHA-256. Exits non-zero on any failure, so a release that
clients would reject (wrong key, placeholder keys, tampered file) is never
published.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import updater  # noqa: E402


def verify_folder(folder, tag, keys=None):
    with open(os.path.join(folder, updater.MANIFEST_NAME), "rb") as f:
        data = f.read()
    with open(os.path.join(folder, updater.SIGNATURE_NAME), "rb") as f:
        sig = f.read()
    trusted = updater.load_trusted_keys(keys)
    if not trusted:
        raise updater.UpdateVerifyError(
            "updater.UPDATE_PUBLIC_KEYS holds no valid key (still placeholders?)")
    updater.verify_minisign(data, sig, trusted)
    manifest = updater.parse_manifest(data, tag)
    for name, entry in manifest["assets"].items():
        path = os.path.join(folder, name)
        if os.path.getsize(path) != entry["size"]:
            raise updater.UpdateVerifyError(f"{name}: size differs")
        if updater.sha256_file(path) != entry["sha256"]:
            raise updater.UpdateVerifyError(f"{name}: SHA-256 differs")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("folder")
    args = ap.parse_args(argv)
    try:
        manifest = verify_folder(args.folder, args.tag)
    except (OSError, updater.UpdateVerifyError) as e:
        print(f"::error::update manifest check failed: {e}", file=sys.stderr)
        return 1
    print(f"OK: {args.tag}, {len(manifest['assets'])} assets verified with "
          "the app's update keys")
    return 0


if __name__ == "__main__":
    sys.exit(main())
