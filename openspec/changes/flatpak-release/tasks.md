# Flatpak Release Target — Tasks

- [x] Research (serial, wxPython, bundles, CI, unrar license)
- [x] packaging/flatpak manifest, .desktop, metainfo (appstreamcli validates)
- [x] unrar module with pinned source and license
- [x] updater: is_flatpak(), no self-update in sandbox, tests
- [x] Usage Guide opens web copy inside Flatpak
- [x] Local end-to-end build (PyInstaller on ubuntu:24.04 via podman, flatpak-builder, build-bundle)
- [x] Local install and launch (GUI up under XWayland, unrar on PATH, state persisted); uninstalled
- [x] CI: build-flatpak job, release needs/assets, actionlint clean
- [x] README, USAGE, CHANGELOG
- [x] `openspec validate flatpak-release --strict`
- [ ] First CI run on a real tag (container job not exercisable locally)
- [ ] Serial flash through the sandbox with real hardware
