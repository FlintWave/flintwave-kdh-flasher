# Serial Permission Check — Design

## Module

`serial_perms.check(candidates=None, env=None) -> PermResult`. `Env` holds every
system hook (platform, environ, glob, exists, access, stat_gid, getgroups,
getgid, group_name, username, read_text) so tests inject any distro layout.
`check` never raises; an internal error returns `unknown`.

## Detection

1. Not Linux: `ok`, no commands.
2. Devices: `/dev/ttyUSB*`, `/dev/ttyACM*` plus ports the app enumerated.
3. Any device passing `os.access(R_OK|W_OK)`: `ok`.
4. None present: `unknown`, group falls back to `dialout`, or `uucp` when only
   that group exists (used by the reactive hint, never shown proactively).
5. First blocked device: group from `st_gid` via `grp`. `root` owner: `unknown`.
6. Group already active (in `getgroups()` or the primary gid) but access still
   fails: `unknown` (not a membership problem).
7. User listed in the group's member list (`/etc/group`, else `/usr/lib/group`)
   but group not active: `needs_relogin`. Otherwise `needs_group`.

Image-based: group present in `/usr/lib/group` and absent from `/etc/group`
sets `needs_copy` and prefixes the copy command. `/run/ostree-booted` sets
`image_based` for display only.

## Flatpak

`FLATPAK_ID` or `/.flatpak-info`. Device nodes are visible through
`--device=all`; commands must run on the host, so the wording says so.
`/run/host/usr/lib/group` is tried when `/usr/lib/group` is empty.

## GUI

`FlasherFrame._check_serial_permissions(devices=None)` runs from
`wx.CallAfter` after `frame.Show()` and from `HandsetController.refresh_ports`
when ports exist. One dialog per session (`_perm_dialog_shown`), shown only for
`needs_group` / `needs_relogin`. Dialog: read-only multi-line `TextCtrl` for the
commands, "Copy commands" button, re-login note, default Close button; meaning
is text, not colour.
