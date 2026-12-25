# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for FlintWave Flash
# Build with: pyinstaller build.spec

import sys
import os

# On Linux, find system wxPython if not in pip
extra_paths = []
if sys.platform.startswith('linux'):
    for p in ['/usr/lib/python3/dist-packages', '/usr/lib/python3.12/dist-packages']:
        if os.path.isdir(p):
            extra_paths.append(p)

# Bundle unrar binary if available (built by CI for Windows/macOS)
bundled_binaries = []
if sys.platform == 'win32' and os.path.exists('bundled_unrar.exe'):
    bundled_binaries.append(('bundled_unrar.exe', '.'))
elif os.path.exists('bundled_unrar'):
    bundled_binaries.append(('bundled_unrar', '.'))

a = Analysis(
    ['flash_firmware_gui.py'],
    pathex=extra_paths,
    binaries=bundled_binaries,
    datas=[
        ('radios.json', '.'),
        # Fallback hash pins for downloads when no manifest can be fetched
        # or is cached (first launch offline); see firmware_manifest.py.
        ('firmware_manifest.json', '.'),
        ('icon_128.png', '.'),
        ('USAGE.md', '.'),
        ('LICENSE', '.'),
        # Bundle the canonical English catalog. Other locales are fetched on
        # demand from the GitHub repo and cached under ~/.flintwave-flash/.
        ('translations/en.json', 'translations'),
        # Dyslexia-friendly font (OpenDyslexic, SIL OFL 1.1) for the
        # Preferences font option, loaded with wx.Font.AddPrivateFont.
        ('assets/fonts/OpenDyslexic-Regular.otf', 'assets/fonts'),
        ('assets/fonts/OpenDyslexic-Bold.otf', 'assets/fonts'),
        ('assets/fonts/OFL.txt', 'assets/fonts'),
    ],
    hiddenimports=[
        'version',
        'flash_firmware',
        'firmware_download',
        'firmware_manifest',
        'firmware_version',
        'i18n',
        'rarfile',
        'updater',
        # Ed25519 check of the signed update manifest (updater.verify_minisign)
        'cryptography.hazmat.primitives.asymmetric.ed25519',
        'gui_main',
        'gui_dialogs',
        'gui_themes',
        'theme_tokens',
        'gui_cards',
        'gui_menus',
        'gui_preferences',
        'gui_ports',
        'serial',
        'serial.tools',
        'serial.tools.list_ports',
        'requests',
        'wx',
        'wx.adv',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='FlintWave-Flash',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=(sys.platform != 'win32'),  # UPX causes AV false positives on Windows
    console=False,
    icon='icon.ico' if sys.platform == 'win32' else ('icon_128.png' if sys.platform != 'darwin' else None),
)

if sys.platform == 'darwin':
    app = BUNDLE(
        exe,
        name='FlintWave Flash.app',
        icon=None,
        bundle_identifier='com.flintwave.flash',
    )
