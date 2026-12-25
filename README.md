# FlintWave Flash

[![Tests](https://github.com/FlintWave/flintwave-kdh-flasher/actions/workflows/tests.yml/badge.svg)](https://github.com/FlintWave/flintwave-kdh-flasher/actions/workflows/tests.yml)

A cross-platform tool for flashing `.kdhx` firmware to radios that use the KDH bootloader — BTECH, Baofeng, Radtel, and others. Works on Linux, macOS, and Windows.

Maintained by [FlintWave Radio Tools](https://github.com/FlintWave). Contact: flintwave@tuta.com

![FlintWave Flash in the dark appearance: steps 1 and 2 done, step 3 sending firmware (block 46 of 85) under a DO NOT INTERRUPT notice, Details log on the right](screenshots/screenshot-dark.png)
![FlintWave Flash in the light appearance: step 2, Connect the radio, with numbered bootloader steps, the Check for radio button and the port list](screenshots/screenshot-light.png)

## Status

**Tested** — confirmed flashes on the BF-F8HP Pro (NRF and NRFB, V0.53), Radtel RT-470 (V2.13C), and Talkpod A36plus (V1.26) across Linux and macOS. Community testing reports for other radios welcome — please open an issue.

## Download

### Installers (recommended)

Download from [GitHub Releases](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest):

| OS | Download | Install |
|----|----------|---------|
| Linux (Debian/Ubuntu/Pop!_OS/Mint) | [flintwave-flash_amd64.deb](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/flintwave-flash_26.05.6_amd64.deb) | `sudo dpkg -i *.deb` |
| Linux (Fedora/RHEL/openSUSE) | [flintwave-flash.x86_64.rpm](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/flintwave-flash-v26.05.6-1.x86_64.rpm) | `sudo rpm -i *.rpm` |
| Windows | [FlintWave-Flash-Setup.exe](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/FlintWave-Flash-Setup.exe) | Run the installer |
| macOS | [FlintWave-Flash.dmg](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/FlintWave-Flash.dmg) | Drag to Applications |

### Portable (no install)

| OS | Download | How to run |
|----|----------|-----------|
| Linux | [FlintWave-Flash.AppImage](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/FlintWave-Flash-x86_64.AppImage) | `chmod +x` and double-click |
| Windows | [FlintWave-Flash.exe](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/FlintWave-Flash.exe) | Double-click to run |

### Flatpak (Bazzite, Silverblue, SteamOS and other distros)

Download [FlintWave-Flash-x86_64.flatpak](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest/download/FlintWave-Flash-x86_64.flatpak) and install it:

```
flatpak install --user FlintWave-Flash-x86_64.flatpak
flatpak run io.github.flintwave.FlintWaveFlash
```

The GNOME runtime is fetched from Flathub on first install. The app has access to serial devices (`--device=all`), but your user must still be allowed to open them: add yourself to the `dialout` group (Debian/Ubuntu/Fedora/Bazzite) or `uucp` (Arch), then log out and back in. The app checks this at startup and shows the commands to run in a terminal on your computer (not inside the sandbox). The app does not self-update inside Flatpak; install the newer `.flatpak` from the releases page.

### Install from source

#### Linux (one-liner)

```
curl -sL https://raw.githubusercontent.com/FlintWave/flintwave-kdh-flasher/master/install.sh | bash
```

This installs dependencies, clones the repo, adds a desktop launcher, and sets up serial port access.

#### Linux (manual)

```bash
sudo apt install python3-wxgtk4.0 python3-serial python3-requests python3-rarfile python3-cryptography unrar git
git clone https://github.com/FlintWave/flintwave-kdh-flasher.git
cd flintwave-kdh-flasher
python3 flash_firmware_gui.py
```

Add yourself to the serial group for port access (the app checks this at startup and shows the exact commands if it is missing):
```
sudo usermod -aG dialout $USER
```
Arch and SteamOS use `uucp` instead of `dialout`. On image-based Fedora (Bazzite, Silverblue, Kinoite) the group exists only in `/usr/lib/group`, so copy it first: `grep -E '^dialout:' /usr/lib/group | sudo tee -a /etc/group`. Log out and back in for the group change to take effect.

#### macOS

```bash
brew install python wxpython unrar
pip3 install pyserial requests rarfile cryptography
git clone https://github.com/FlintWave/flintwave-kdh-flasher.git
cd flintwave-kdh-flasher
python3 flash_firmware_gui.py
```

#### Windows

1. Install [Python 3.10+](https://python.org) — **check "Add Python to PATH" during install**
2. Open Command Prompt and run:
```
py -m pip install pyserial wxPython requests rarfile cryptography
```
3. Download and extract the [ZIP](https://github.com/FlintWave/flintwave-kdh-flasher/archive/refs/heads/master.zip)
4. Run:
```
py flash_firmware_gui.py
```

Or download and run `install.bat` for an automated setup.

## Supported Radios

| Radio | Manufacturer | Firmware Download | Tested |
|-------|-------------|-------------------|--------|
| BF-F8HP Pro | BTECH | Automatic | Yes |
| UV-25 Plus / UV-25 Pro | Baofeng | Automatic | No |
| RT-470 | Radtel | Automatic (live) | Yes |
| RT-490 | Radtel | Automatic (live) | No |
| A36plus (5W/SE) | Talkpod | Manual (browse) | Yes |
| Other KDH Radio | Generic | Manual (browse) | — |

The "Other KDH Radio" option works with any radio that uses the KDH bootloader — browse for a `.kdhx` file and flash it. Many radios from Abbree, Hamgeek, Socotran, JJCC, and other manufacturers use this bootloader.

Radio definitions live in `radios.json`. Firmware URLs are also tracked in `firmware_manifest.json`, which is fetched at runtime from GitHub — new firmware URLs can be published via PR without an app update. Radtel radios additionally get live firmware discovery by scraping the manufacturer's download page.

## Features

- **GUI and CLI** interfaces
- **Multilingual UI** — English, 中文 (Simplified Chinese), Français, Deutsch, Italiano, Español, العربية (with RTL layout), Русский. English ships bundled in the binary; other languages download on demand from this repo and are cached locally
- **Three numbered steps** — Radio and firmware → Connect the radio → Flash, stacked as cards; the current step is open, finished steps fold to a summary with a Change button, and the log sits in a Details panel you can hide
- **Radio selector** with per-model bootloader instructions, connector type, tested status, and freeform notes from `radios.json`
- **Firmware download** from manufacturer websites with version tracking
- **Remote firmware manifest** — new firmware URLs published without app updates
- **Version comparison** — blocks same-version flashes by default and asks for explicit confirmation before a rollback; optional experimental read of the installed version on some radios (see USAGE)
- **Inline handset list** — multi-select USB serial ports with `CMD_HANDSHAKE` probing; PC03 / FTDI / CH340 / Prolific / CP2102 cables auto-detected, hot-plug auto-refresh
- **Batch flash** — check multiple handsets and flash them sequentially with per-port status and progress
- **Dry run mode** — verify firmware files without touching the radio
- **Serial diagnostics** — test cable and radio communication
- **Light and dark appearance** — follows the OS by default; both meet WCAG 2.2 AA contrast
- **Accessibility** — native window and menu bar, everything reachable by keyboard, text size 100–200 % in every window and dialog, a choice of sans-serif, serif or the dyslexia-friendly OpenDyslexic font (File > Preferences)
- **Verified automatic updates:** at most one check a day (off switch and Check Now in About). The AppImage, the portable Windows .exe and git checkouts install a newer release themselves, but only after its signed manifest (Ed25519, minisign format) and the file's size and SHA-256 check out; everything else gets an "Update Available" link to the releases page. Every release also carries `SHA256SUMS` and `update-manifest.json.minisig` for checking downloads by hand
- **Test report submission** after flashing
- Cross-platform: Linux, macOS, Windows

## Languages

Pick a language with **View > Language…** or in **File > Preferences**. Available locales:

| Code  | Native name |
|-------|------------|
| en    | English (bundled) |
| zh-CN | 中文 |
| fr    | Français |
| de    | Deutsch |
| it    | Italiano |
| es    | Español |
| ar    | العربية (RTL layout) |
| ru    | Русский |

Translation files live in `translations/<code>.json`. When you pick a non-English language for the first time the app downloads that file from the GitHub repo and caches it under `~/.flintwave-flash/translations/`; subsequent runs load the cached copy.

The non-English catalogs are initially machine-translated (`_meta.reviewed: false`) and are marked "machine translated, help review" in the language picker until a native speaker has checked them — safety-critical strings first. See [CONTRIBUTING.md → Translations](CONTRIBUTING.md#translations) for the review process and the per-language tracking issues.

## CLI Usage

### Flash firmware

```
python3 flash_firmware.py /dev/ttyUSB0 firmware.kdhx
```

### Dry run

```
python3 flash_firmware.py --dry-run none firmware.kdhx
```

### Diagnostics

```
python3 flash_firmware.py --diag /dev/ttyUSB0
```

## Protocol

The KDH bootloader uses a packetized serial protocol at 115200 baud (8N1).

### Packet format

```
[0xAA][cmd][seed][lenH][lenL][data...][crcH][crcL][0xEF]
```

CRC-16/CCITT (poly 0x1021, init 0x0000) over cmd+seed+len+data.

### Manual download sequence

| Step | Command | Byte | Payload |
|------|---------|------|---------|
| 1 | Handshake | 0x01 | `"BOOTLOADER"` (10 bytes) |
| 2 | Announce chunks | 0x04 | 1 byte: total 1024-byte chunks |
| 3 | Send data (repeat) | 0x03 | 1024 bytes per chunk |
| 4 | End | 0x45 | (none) |

### Error codes

| Code | Meaning |
|------|---------|
| 0xE1 | Handshake code error (fatal) |
| 0xE2 | Data verification error (retryable) |
| 0xE3 | Incorrect address error (fatal) |
| 0xE4 | Flash write error (fatal) |
| 0xE5 | Command error (fatal) |

## Contributing

- **Test reports** — flash your radio and submit a report (the app offers this after flashing)
- **New radios** — add your radio to `radios.json` and submit a PR
- **Firmware URLs** — found a new firmware version? Update `firmware_manifest.json` and submit a PR. The app fetches this file at runtime, so users get the new URL immediately
- **Bug fixes** — always welcome

## License

GNU General Public License v3.0 — see [LICENSE](LICENSE) for the full text.

This is a copyleft license: you are free to use, modify, and redistribute this software, but any derivative work you distribute must also be released under the GPL v3.0 (or a later compatible version) and must include source code.
