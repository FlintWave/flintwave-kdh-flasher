# Serial Permission Check — Tasks

- [x] Research (distro groups, Fedora Atomic nss-altfiles, CHIRP wording)
- [x] OpenSpec proposal, design, spec delta
- [x] `serial_perms.py` pure module with injectable hooks
- [x] GUI: dialog, `_check_serial_permissions`, startup and port-refresh hooks
- [x] `_log_dialout_hint` uses detected group and commands
- [x] Translation keys in all eight catalogs
- [x] Tests (Debian, Arch, image-based, relogin, no device, non-Linux, Flatpak)
- [x] README, USAGE, CHANGELOG, VERSION 26.12.2
- [x] `openspec validate serial-permission-check --strict`
- [x] Fix: serial_perms Env defaulted Linux-only os.getgroups/getgid (crashed construction on Windows CI); Env built inside check()'s try
- [ ] Dialog exercised under a real wx display on a system without the group
