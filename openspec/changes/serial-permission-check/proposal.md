# Serial Permission Check — Proposal

## Why

Opening a USB serial port on Linux needs membership in the group that owns the
device node. Today the app finds out only when a flash or probe fails, then logs
a hard-coded `sudo usermod -aG dialout $USER`. That advice is wrong or
incomplete in common cases:

- On image-based Fedora (Bazzite, Silverblue, Kinoite) `dialout` is defined in
  `/usr/lib/group` only, so `usermod -aG dialout` fails with "group 'dialout'
  does not exist" until the line is copied into `/etc/group`.
- Arch and SteamOS-derived systems use `uucp`, not `dialout`.
- The message appears only after a failure, in the log pane.

## What changes

- New pure module `serial_perms.py` (no wx) that finds the owning group of the
  serial devices, decides ok / needs_group / needs_relogin / unknown, detects
  image-based systems and Flatpak, and returns the exact commands.
- At startup and whenever the port list finds a serial port, the GUI runs the
  check. If the user cannot open the device it shows one dialog per session with
  the explanation, copyable commands and the re-login note, and logs the same
  through `_log_dialout_hint`.
- `_log_dialout_hint` uses the detected group and system-specific commands.
  The reactive path (flash/probe PermissionError) keeps working.
- Translation keys added in all eight catalogs; README, USAGE and CHANGELOG
  updated.

## Research (2026-12-23)

- Device group differs by distro: Debian/Ubuntu/Fedora use `dialout`; Arch
  assigns `uucp` and has no `dialout`. Arch bug tracker FS#25748 and FS#72954
  (https://bugs.archlinux.org/task/25748, https://bugs.archlinux.org/task/72954).
- Fedora Atomic: group records live in `/usr/lib/group` (nss-altfiles), so
  `usermod -aG` fails until the entry is copied; the community fix is
  `grep -E '^dialout:' /usr/lib/group | sudo tee -a /etc/group`.
  https://gitlab.com/fedora/ostree/sig/-/issues/68,
  https://bugzilla.redhat.com/show_bug.cgi?id=2349572,
  https://discussion.fedoraproject.org/t/add-groups-to-get-access-to-ttys-and-loopback-devices/155084
- CHIRP's Linux wiki tells users to find the owning group with
  `stat -c %G /dev/ttyUSB0` and add themselves to that group, then log out and
  back in; this is the same detect-then-name approach used here.
  https://chirpmyradio.com/projects/chirp/wiki/ChirpOnLinux
- Flatpak has no narrow serial permission; `--device=all` exposes the nodes but
  host group membership still decides access (see `flatpak-release`).

## Non-goals

- Running `sudo` for the user or editing udev rules.
- Fixing a device node that is root-owned or has wrong mode (reported as
  `unknown`, no commands that add the user to `root`).
