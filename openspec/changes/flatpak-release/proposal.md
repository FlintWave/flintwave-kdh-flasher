# Flatpak Release Target — Proposal

## Why

Linux users on immutable distributions (Bazzite, Silverblue, SteamOS) cannot
use the .deb/.rpm and often cannot run an AppImage without FUSE. Flatpak is
the native format there. A `.flatpak` single-file bundle attached to each
GitHub Release lets them install with one command, with no source build.

## What changes

- Add `packaging/flatpak/` (manifest, .desktop, AppStream metainfo).
- Add a `build-flatpak` job to `.github/workflows/build-release.yml`; the
  bundle `FlintWave-Flash-x86_64.flatpak` is published with the release.
- The in-app updater detects a Flatpak sandbox and never tries to replace the
  binary; it shows the "Update available" link to the releases page.
- The "Usage Guide" menu item opens the web copy inside a Flatpak (the bundled
  copy lives in the sandbox's private /tmp and the host browser cannot read it).
- README, USAGE and CHANGELOG document installation and serial permissions.

## Research (2026-12-18)

- Serial access: Flatpak has no narrow serial permission; `--device=all` is
  required for /dev/ttyUSB*/ttyACM*, and the host user still needs
  dialout/uucp membership. https://docs.flatpak.org/en/latest/sandbox-permissions.html
  and https://docs.flatpak.org/en/latest/sandbox-permissions-reference.html
- wxPython in Flatpak: no GTK3 in org.freedesktop.Platform; the GNOME runtime
  ships GTK3. wxGTK 3.2 forces the X11 GDK backend, so `--socket=x11` is
  required (`fallback-x11` withholds X11 on Wayland sessions; confirmed by
  test). https://docs.flatpak.org/en/latest/python.html
- Single-file bundles via `flatpak build-bundle`; runtime is pulled from
  Flathub at install time. https://docs.flatpak.org/en/latest/single-file-bundles.html
- CI: `flatpak/flatpak-github-actions` publishes a container image with
  flatpak-builder and GNOME runtimes (tag `gnome-50` verified to exist);
  GitHub-hosted runners are free for public repositories.
  https://github.com/flatpak/flatpak-github-actions
- unrar: the UnRAR source license allows distribution of unmodified UnRAR
  inside other packages, provided the license text ships with it.
  https://www.rarlab.com/rar/unrarsrc-7.3.3.tar.gz (license.txt inside).
- Flathub submission requires building from source with offline sources:
  https://docs.flathub.org/docs/for-app-authors/requirements

## Non-goals

- Flathub submission (needs a from-source wxPython build; future work).
- aarch64 bundle.
