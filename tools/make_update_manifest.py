#!/usr/bin/env python3
"""Write update-manifest.json and SHA256SUMS for a release.

Used by .github/workflows/build-release.yml (job "update-manifest"):

    python3 tools/make_update_manifest.py --tag v26.12.4 \
        --commit "$GITHUB_SHA" --out release-assets release-assets/*

The manifest is what the app's updater verifies after checking its minisign
signature (see updater.parse_manifest). SHA256SUMS is the same information in
the format `sha256sum -c` reads, for people checking downloads by hand.
"""

import argparse
import hashlib
import json
import os
import re
import sys

APP_ID = "flintwave-kdh-flasher"
SCHEMA = 1
# Same rules as updater.py: used with fullmatch() and re.ASCII.
TAG_RE = re.compile(r"v[0-9]{2}\.(0[1-9]|1[0-2])\.(0|[1-9][0-9]{0,3})", re.ASCII)
COMMIT_RE = re.compile(r"[0-9a-f]{40}", re.ASCII)
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,200}", re.ASCII)
SKIP = {"update-manifest.json", "update-manifest.json.minisig", "SHA256SUMS"}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(tag, commit, files):
    if not isinstance(tag, str) or not TAG_RE.fullmatch(tag):
        raise ValueError(f"tag {tag!r} is not vYY.MM.N")
    if not COMMIT_RE.fullmatch(commit):
        raise ValueError("commit must be a full lowercase SHA-1")
    assets = {}
    for path in files:
        name = os.path.basename(path)
        if name in SKIP:
            continue
        if not NAME_RE.fullmatch(name):
            raise ValueError(f"asset name {name!r} not allowed")
        if name in assets:
            raise ValueError(f"duplicate asset name {name!r}")
        assets[name] = {"size": os.path.getsize(path),
                        "sha256": sha256_file(path)}
    if not assets:
        raise ValueError("no assets")
    return {"schema": SCHEMA, "app": APP_ID, "tag": tag, "version": tag[1:],
            "commit": commit, "assets": dict(sorted(assets.items()))}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--out", required=True, help="output folder")
    ap.add_argument("files", nargs="+")
    args = ap.parse_args(argv)
    manifest = build_manifest(args.tag, args.commit, args.files)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "update-manifest.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    with open(os.path.join(args.out, "SHA256SUMS"), "w", encoding="utf-8",
              newline="\n") as f:
        for name, entry in manifest["assets"].items():
            f.write(f"{entry['sha256']}  {name}\n")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
