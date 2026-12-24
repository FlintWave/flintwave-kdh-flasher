"""Linux serial-port permission check (pure logic, no wx import).

Decides whether the current user can open the USB serial devices the radios
use, and if not, which group fixes it and the exact commands to show.

All system access goes through an ``Env`` of injectable hooks so every
distro layout can be tested without touching the real system.

States (``PermResult.state``):
  ok            the user can open a serial device (or this is not Linux)
  needs_group   the user is not in the device's group
  needs_relogin the user was added to the group but the session predates it
  unknown       no device present, or the cause is not group membership
"""

import glob as _glob
import os
import sys

OK = "ok"
NEEDS_GROUP = "needs_group"
NEEDS_RELOGIN = "needs_relogin"
UNKNOWN = "unknown"

DEVICE_GLOBS = ("/dev/ttyUSB*", "/dev/ttyACM*")
ETC_GROUP = "/etc/group"
USR_GROUP = "/usr/lib/group"
HOST_USR_GROUP = "/run/host/usr/lib/group"   # visible in some Flatpak setups
OSTREE_MARKERS = ("/run/ostree-booted", "/run/host/ostree-booted")
DEFAULT_GROUP = "dialout"
ALT_GROUP = "uucp"


class Env:
    """Injectable system hooks. Defaults talk to the real system."""

    def __init__(self, **overrides):
        self.platform = sys.platform
        self.environ = os.environ
        self.glob = _glob.glob
        self.exists = os.path.exists
        self.access = os.access
        self.stat_gid = lambda p: os.stat(p).st_gid
        # Linux-only os functions: absent on Windows, so default safely.
        self.getgroups = getattr(os, "getgroups", lambda: [])
        self.getgid = getattr(os, "getgid", lambda: -1)
        self.group_name = self._real_group_name
        self.username = self._real_username
        self.read_text = self._real_read_text
        for k, v in overrides.items():
            if not hasattr(self, k):
                raise AttributeError(k)
            setattr(self, k, v)

    @staticmethod
    def _real_group_name(gid):
        import grp
        return grp.getgrgid(gid).gr_name

    @staticmethod
    def _real_username():
        import getpass
        return getpass.getuser()

    @staticmethod
    def _real_read_text(path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError:
            return None


class PermResult:
    def __init__(self, state, group=DEFAULT_GROUP, device=None,
                 image_based=False, needs_copy=False, flatpak=False,
                 commands=None):
        self.state = state
        self.group = group
        self.device = device
        self.image_based = image_based
        self.needs_copy = needs_copy      # group only in /usr/lib/group
        self.flatpak = flatpak            # run commands on the host
        self.commands = commands or []

    @property
    def needs_action(self):
        return self.state in (NEEDS_GROUP, NEEDS_RELOGIN)

    def commands_text(self):
        return "\n".join(self.commands)

    def __repr__(self):
        return ("PermResult(state=%r, group=%r, device=%r, image_based=%r, "
                "needs_copy=%r, flatpak=%r, commands=%r)" % (
                    self.state, self.group, self.device, self.image_based,
                    self.needs_copy, self.flatpak, self.commands))


def is_flatpak(env=None):
    env = env or Env()
    return bool(env.environ.get("FLATPAK_ID")) or env.exists("/.flatpak-info")


def parse_group_file(text):
    """Return {name: (gid_str, [members])} from group-file text."""
    groups = {}
    for line in (text or "").splitlines():
        parts = line.strip().split(":")
        if len(parts) < 4 or not parts[0] or line.startswith("#"):
            continue
        members = [m for m in parts[3].split(",") if m]
        groups[parts[0]] = (parts[2], members)
    return groups


def _load_groups(env):
    etc = parse_group_file(env.read_text(ETC_GROUP))
    usr = parse_group_file(env.read_text(USR_GROUP))
    if not usr:
        usr = parse_group_file(env.read_text(HOST_USR_GROUP))
    return etc, usr


def _candidate_devices(env, candidates):
    seen, out = [], []
    paths = list(candidates or [])
    for pattern in DEVICE_GLOBS:
        paths.extend(sorted(env.glob(pattern)))
    for p in paths:
        if p and p.startswith("/dev/") and p not in seen and env.exists(p):
            seen.append(p)
            out.append(p)
    return out


def build_commands(group, needs_copy):
    cmds = []
    if needs_copy:
        cmds.append("grep -E '^%s:' /usr/lib/group | sudo tee -a /etc/group"
                    % group)
    cmds.append("sudo usermod -aG %s $USER" % group)
    return cmds


def _fallback_group(etc, usr):
    if DEFAULT_GROUP in etc or DEFAULT_GROUP in usr:
        return DEFAULT_GROUP
    if ALT_GROUP in etc or ALT_GROUP in usr:
        return ALT_GROUP
    return DEFAULT_GROUP


def check(candidates=None, env=None):
    """Check whether the user can open the serial devices.

    ``candidates`` are extra device paths (ports the app already enumerated).
    Never raises: any unexpected failure yields an ``unknown`` result.
    """
    try:
        env = env or Env()
        return _check(candidates, env)
    except Exception:
        return PermResult(UNKNOWN)


def _check(candidates, env):
    if not env.platform.startswith("linux"):
        return PermResult(OK)

    flatpak = is_flatpak(env)
    etc, usr = _load_groups(env)
    devices = _candidate_devices(env, candidates)

    def finish(state, group, device, **kw):
        needs_copy = group in usr and group not in etc
        ostree = any(env.exists(m) for m in OSTREE_MARKERS)
        image = needs_copy or ostree
        cmds = build_commands(group, needs_copy) if state in (
            NEEDS_GROUP, UNKNOWN) else []
        return PermResult(state, group, device, image_based=image,
                          needs_copy=needs_copy, flatpak=flatpak,
                          commands=cmds)

    if not devices:
        return finish(UNKNOWN, _fallback_group(etc, usr), None)

    blocked = None
    for dev in devices:
        if env.access(dev, os.R_OK | os.W_OK):
            return finish(OK, DEFAULT_GROUP, dev)
        if blocked is None:
            blocked = dev

    try:
        gid = env.stat_gid(blocked)
        group = env.group_name(gid)
    except Exception:
        return finish(UNKNOWN, _fallback_group(etc, usr), blocked)
    if group == "root":
        # Adding the user to root is never the fix; leave it to the user.
        return finish(UNKNOWN, _fallback_group(etc, usr), blocked)

    active = gid in env.getgroups() or gid == env.getgid()
    if active:
        # In the group already, yet access fails: not a membership problem.
        return finish(UNKNOWN, group, blocked)

    entry = etc.get(group) or usr.get(group)
    members = entry[1] if entry else []
    try:
        user = env.username()
    except Exception:
        user = None
    if user and user in members:
        return finish(NEEDS_RELOGIN, group, blocked)
    return finish(NEEDS_GROUP, group, blocked)
