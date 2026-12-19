# Flatpak Release Target — Design

## Decision: wrap the PyInstaller binary (approach A)

Approach A packages the existing `dist/FlintWave-Flash` one-file binary,
the same artifact the AppImage, .deb and .rpm already ship. Approach B
(build wxPython as a Flatpak module) was rejected for now: wxPython compiles
for 30+ minutes on a CI runner, and a from-source build buys nothing until the
app is submitted to Flathub. Research did not show A breaking: the binary is
built on ubuntu-24.04 (glibc 2.39) and the GNOME 50 runtime has a newer glibc
and GTK3; a local build ran the GUI under XWayland.

Known cosmetic issue: the bundled (older) glib makes the runtime's gvfs module
fail to load ("undefined symbol g_variant_builder_init_static"). It is a
warning only; file dialogs use the portal inside Flatpak.

## Runtime

`org.gnome.Platform//50` (GTK3 is not in org.freedesktop.Platform). Must be
bumped when GNOME 50 reaches end of life.

## Permissions

| Permission | Why |
|---|---|
| `--socket=x11`, `--share=ipc` | wxGTK needs X11 (XWayland on Wayland) |
| `--share=network` | firmware download, manifest, translations, update check |
| `--device=all` | USB serial ports; no narrower flag exists |
| `--persist=.flintwave-flash` | app state/cache in `~/.flintwave-flash` kept under `~/.var/app/<id>/`, no home access |

No `--filesystem` access: GTK file choosers use the FileChooser portal inside
Flatpak, so the user grants access per file. Browser launches use the OpenURI
portal via `wx.LaunchDefaultBrowser`.

## unrar

Built from rarlab's unrarsrc (pinned sha256) into `/app/bin/unrar`, with the
license text installed. `rarfile` finds it on PATH; no code change.

## Updater

`updater.is_flatpak()` (env `FLATPAK_ID` or `/.flatpak-info`).
`can_auto_install()` returns False, so the existing flow falls through to the
"Update available" link; `install_update` and `apply_staged_update` are
guarded as well. Users update by installing the newer bundle.

## CI

`build-linux` uploads the PyInstaller binary (1-day retention);
`build-flatpak` runs in `ghcr.io/flathub-infra/flatpak-github-actions:gnome-50`
(privileged), builds with flatpak-builder and `build-bundle`, uploads the
artifact; `release` needs it and attaches the `.flatpak`.

## Future work

Flathub submission (source build, offline sources, screenshots in metainfo),
aarch64, `--socket=wayland` once wxGTK supports it, and removing the bundled
glib mismatch.
