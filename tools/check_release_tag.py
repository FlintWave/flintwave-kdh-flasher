#!/usr/bin/env python3
"""Refuse to build a release whose tag does not match the code.

Run by the release workflow before the update manifest is written:

* the tag must be ``v`` + VERSION from version.py, the app's only version
  source (no other module may carry its own VERSION literal), and
* the tag's YY.MM must be within a month of the build date, so a typo such
  as v62.12.1 or v26.21.1 cannot become a version that blocks every later
  release on users' machines.

Usage: check_release_tag.py --tag vYY.MM.N [--today YYYY-MM-DD]
"""

import argparse
import datetime
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAG_RE = re.compile(r"v([0-9]{2})\.(0[1-9]|1[0-2])\.(0|[1-9][0-9]{0,3})", re.ASCII)
VERSION_LINE_RE = re.compile(r'\s*VERSION\s*=\s*["\']', re.ASCII)
# Modules that used to carry a copy of the version.
VERSION_SOURCES = ("gui_main.py", "gui_dialogs.py", "flash_firmware_gui.py")


def read_version(repo=REPO):
    path = os.path.join(repo, "version.py")
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r'VERSION\s*=\s*"([^"]+)"\s*$', line, re.ASCII)
            if m:
                return m.group(1)
    raise ValueError("no VERSION in version.py")


def stray_versions(repo=REPO):
    """Files other than version.py that define their own VERSION literal."""
    bad = []
    for name in VERSION_SOURCES:
        path = os.path.join(repo, name)
        try:
            with open(path, encoding="utf-8") as f:
                if any(VERSION_LINE_RE.match(line) for line in f):
                    bad.append(name)
        except FileNotFoundError:
            pass
    return bad


def months_apart(yy, mm, today):
    return abs((2000 + yy) * 12 + mm - (today.year * 12 + today.month))


def check(tag, today, repo=REPO):
    """Return a list of problems (empty when the tag may be released)."""
    problems = []
    m = TAG_RE.fullmatch(tag or "")
    if not m:
        return [f"tag {tag!r} is not vYY.MM.N"]
    try:
        version = read_version(repo)
    except (OSError, ValueError) as e:
        return [str(e)]
    if tag[1:] != version:
        problems.append(f"tag {tag} does not match VERSION {version} in version.py")
    for name in stray_versions(repo):
        problems.append(f"{name} defines its own VERSION; import it from version.py")
    if months_apart(int(m.group(1)), int(m.group(2)), today) > 1:
        problems.append(f"tag {tag} is more than a month away from the build "
                        f"date {today.isoformat()}")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--today", help="build date (default: today, UTC)")
    args = ap.parse_args(argv)
    today = (datetime.date.fromisoformat(args.today) if args.today
             else datetime.datetime.now(datetime.timezone.utc).date())
    problems = check(args.tag, today)
    for p in problems:
        print(f"::error::{p}")
    if problems:
        return 1
    print(f"{args.tag} matches version.py and the build date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
