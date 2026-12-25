# Usage Guide

## Installation

### Installers (recommended)

Download the latest release from the [Releases page](https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest):

| OS | File | Install |
|----|------|---------|
| Debian/Ubuntu/Pop!_OS/Mint | `.deb` | `sudo dpkg -i flintwave-flash_*.deb` |
| Fedora/RHEL/openSUSE | `.rpm` | `sudo rpm -i flintwave-flash-*.rpm` |
| Windows | `FlintWave-Flash-Setup.exe` | Run the installer |
| macOS | `FlintWave-Flash.dmg` | Open and drag to Applications |

After installing, search for "FlintWave" in your app launcher, Start Menu, or Applications folder.

### Portable (no install needed)

| OS | File | How to run |
|----|------|-----------|
| Linux | `.AppImage` | `chmod +x *.AppImage` and double-click |
| Windows | `FlintWave-Flash.exe` | Double-click to run |

### Flatpak

Download `FlintWave-Flash-x86_64.flatpak` from the releases page, then run `flatpak install --user FlintWave-Flash-x86_64.flatpak` and start it with `flatpak run io.github.flintwave.FlintWaveFlash` (or from your app launcher). The runtime comes from Flathub. Serial ports are exposed to the sandbox, but your user must be in the `dialout` (Debian/Ubuntu/Fedora/Bazzite) or `uucp` (Arch) group; log out and in after adding yourself. The app checks this at startup and shows the commands to run in a terminal on your computer, not inside the sandbox. Update by installing the newer `.flatpak`; the in-app updater only shows a link to the releases page inside Flatpak. Settings are stored under `~/.var/app/io.github.flintwave.FlintWaveFlash/`.

### Install from source

#### Linux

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

#### Linux (one-liner)

```
curl -sL https://raw.githubusercontent.com/FlintWave/flintwave-kdh-flasher/master/install.sh | bash
```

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
2. Open Command Prompt:
```
py -m pip install pyserial wxPython requests rarfile cryptography
```
3. Download and extract the [source ZIP](https://github.com/FlintWave/flintwave-kdh-flasher/archive/refs/heads/master.zip)
4. Run: `py flash_firmware_gui.py`

## Flashing Firmware

The window shows three numbered steps on the left — **1 Radio and firmware**, **2 Connect the radio**, **3 Flash** — and a **Details** panel (the log) on the right. The step you are on is expanded and outlined; finished steps fold down to a one- or two-line summary with a **Change** button, and steps you have not reached yet show a short description. Each step shows the guidance that belongs to it. The menu bar has everything else: **File** (open a firmware file, Preferences, Quit), **View** (text size, appearance, language, show or hide Details), **Tools** (dry run, diagnostics, reading or entering the radio's version, installing an older version) and **Help** (usage guide, update check, About). Everything works from the keyboard: Alt plus the underlined letter opens a menu, Tab moves through the open step.

### Step 1: Select your radio

In step 1, open the **Radio** list (default: *— Select your radio —*) and pick your model. The step shows whether the radio is tested with this tool and the latest firmware version, and the version on your radio if it is known. Picking a radio enables the **Download** button.

If your radio isn't listed, select **"Other KDH Radio"** — it works with any radio that uses the KDH bootloader. You'll need to browse for a `.kdhx` firmware file manually.

**Hardware variants.** Some models (e.g. the BTECH BF-F8HP Pro, the Radtel RT-490) ship as a single family entry that covers several non-interchangeable hardware versions — flashing the wrong firmware can brick the radio. Selecting the family shows an identification question and steps under the radio list, with one option per variant plus **"I'm not sure."** The **Download** button stays disabled until you pick a specific variant. If you're unsure, the app stops and links you to the manufacturer's page to confirm your hardware version before you download — it never guesses for you.

### Step 2: Get the firmware file

**Option A — Automatic download:**
Choose **"Download v…"**. The tool downloads the firmware bundle from the manufacturer's website, extracts the `.kdhx` file, and fills in the path automatically. The app checks a remote manifest for the latest known firmware URLs, so this may work even if you haven't updated the app recently.

**Option B — Manual download:**
Visit your radio manufacturer's website, download the firmware bundle (usually a `.zip` or `.rar`), extract it, and click **Browse…** to pick the `.kdhx` file. For `.rar` archives, the app extracts them automatically if `unrar` or `7z` is installed.

Once a radio and a firmware file are chosen, step 1 folds down and step 2 opens.

### Step 3: Connect the radio

Step 2 lists, as numbered steps, how to put your radio into bootloader mode (the keys come from the radio's entry in `radios.json`, with its connector and notes), and says plainly that the radio must be in bootloader mode before you check. The app probes the ports when step 2 opens — never earlier — with a bootloader handshake: ports that answer are marked **Ready** and ticked, known cables (PC03) are ticked on detection. Before step 2 the port list stays passive (no serial I/O); hot-plugging a cable only updates the list.

- **One port ticked** — a single flash to that port.
- **Several ports ticked** — the app flashes them one after another in batch mode (great for OEM-style multi-radio runs). Each row's `Status` and `%` columns track per-port progress, in words.
- **Check for radio** — re-scan the ports and probe them again.
- **All / None** — tick or untick every detected port.

**Cable tips:**
- Turn the radio's volume to **maximum** before connecting.
- Push the cable connector **firmly** into the radio — it needs more force than you'd expect.
- You may need to **hold pressure on the connector during the entire flash** — the K1 2.5mm ring contact that carries return data is sensitive to movement.
- If you get "no response" errors, try pressing harder or at a slight angle.

Once at least one port is ticked, step 2 folds down and step 3 opens.

### Step 4: Verify with a dry run (optional)

Choose **Tools > Check the firmware file (dry run)** to validate the firmware file without touching the radio. This checks:
- File size is within protocol limits
- ARM vector table has valid stack pointer and reset handler
- All data packets build correctly with valid CRCs
- SHA-256 hash is displayed for verification against published hashes

### Step 5: Test serial communication (optional)

With the radio in bootloader mode (see below), choose **Tools > Run connection diagnostics** to test whether the tool can communicate with the (first ticked) radio. If you see a response in the log, you're good to flash.

### Step 6: Flash

1. Put each radio in **bootloader mode**:
   - Power off the radio completely
   - Hold the bootloader keys (listed in step 2 — e.g., SK1 + SK2 for BF-F8HP Pro)
   - While holding both keys, turn the power/volume knob to power on
   - The screen stays blank and the green Rx LED lights up
   - Do NOT release the keys until the LED is on

2. Choose **Flash firmware…** in step 3. Read and confirm the warning dialog (No is the default) — it shows your specific radio's instructions, and notes whether you're flashing one radio or running a batch.

3. Step 3 shows a **DO NOT INTERRUPT** notice and the progress as text ("Sending firmware: block 46 of 85", "54%") above the bar; the port rows update too. Closing the window is blocked while a radio is being written. **Do not disconnect any cable or power off any radio during flashing.** If a port fails mid-batch you'll be prompted to skip it or stop the run.

4. When complete, power cycle each radio and verify the firmware version via **Menu > Radio Info**.

5. After flashing, you'll be offered the option to submit a test report. This helps us track which radios have been verified.

## Firmware Version Checking

The app tracks firmware versions to help you avoid accidental same-version or downgrade flashes:

- **Latest version display:** When you select a radio, the info line shows the latest known firmware version (fetched from the remote manifest on GitHub).
- **Same-version check:** If the radio already has the version you selected, the app says so and defaults to Cancel. "Flash anyway" is there if you want to repair a misbehaving radio.
- **Downgrade check:** If the selected version is older than the installed one, the app explains the risk (the vendor does not promise downgrades, settings may not load or may reset) and only continues after you tick "I understand" and press "Install older version". Cancel is the default. Backing up your settings with CHIRP or the vendor CPS first is recommended.
- **Different numbering schemes:** Versions such as `1.25a` and `1.0.7` cannot be ordered, so the app tells you it cannot compare them and makes no older/newer claim.
- **Post-flash log:** After a successful flash, the log shows whether you're on the latest version.

Version information is parsed from firmware filenames (e.g., `BTECH_V0.53_260116.kdhx` is version 0.53).

**Where the installed version comes from** (best first): a version read from the radio, a version you typed, then the app's own record of its last flash. The KDH bootloader cannot report a version, so if nothing is known the app asks you to type the version shown on the radio (optional; Skip is fine). On the BF-F8HP Pro open Menu > Radio Info; for other radios check the menu or manual. A typed version is remembered per radio and replaced by the flashed version after a successful flash. To change it without flashing, select the radio and choose **Tools > Enter the version on my radio…**.

**Read version (experimental).** For the RT-470 and A36plus, **Tools > Read version from radio (experimental)** sends read-only queries to the radio while it is switched on normally (not in bootloader mode), then leaves programming mode. The method follows CHIRP's drivers and has not been confirmed on real hardware, so it may find nothing and results are labelled unconfirmed. If the radio shows a PROGRAM screen afterwards, power-cycle it. The app never reads the radio unless you choose this. On other radios, including the BF-F8HP Pro and UV-25 Pro, it asks you to type the version instead.

**Installing an older version.** "Install older version…" (in step 1, and in the Tools menu) lists older releases from the manifest, each downloaded and checked against a pinned SHA-256, and lets you choose a file from disk. Flashing it always goes through the downgrade confirmation. Hardware-variant checks still apply.

## Bootloader Mode Quick Reference

| Radio | Keys to Hold |
|-------|-------------|
| BTECH BF-F8HP Pro | SK1 (top) + SK2 (bottom) — not PTT. Volume to max. Hold cable firmly. |
| Baofeng UV-25 Plus/Pro | SK2 + SK3 (two buttons below PTT) |
| Radtel RT-470 / RT-490 | Check your radio's manual |
| Talkpod A36plus | SK1 + SK2 while powering on, then click Flash Firmware within a few seconds |
| Others | Check your radio's manual or `radios.json` |

**Important:** The side keys are the small buttons above and below the large PTT button. Do not hold PTT itself.

## Language

**View > Language…** (or the Language list in **File > Preferences**) lets you switch the UI between English, Simplified Chinese (中文), French (Français), German (Deutsch), Italian (Italiano), Spanish (Español), Arabic (العربية), and Russian (Русский). Arabic switches the entire layout to right-to-left automatically.

English ships bundled in the binary. The first time you pick another language the app downloads the catalog from this repo and caches it under `~/.flintwave-flash/translations/<code>.json`; subsequent launches load from the cache without a network call. Your last-used language is remembered between sessions. If the download fails (offline, etc.) the language stays as it was and a brief notice is logged.

The non-English catalogs are machine-translated starting points (`_meta.reviewed: false` in each file) and welcome community review PRs.

## Themes and Accessibility

**File > Preferences…** (Ctrl+,) holds the display settings, all remembered between sessions:

- **Text size** — 100, 125, 150, 175 or 200 %. It applies to the main window and every dialog. Also under **View > Text size** (Ctrl++ larger, Ctrl+- smaller, Ctrl+0 back to 100 %). At large sizes the step column scrolls, and in a narrow window the Details panel moves under the steps.
- **Font** — the system sans-serif font, a serif font, or the bundled dyslexia-friendly **OpenDyslexic** (SIL Open Font License; the option is disabled with a note if your system cannot load it).
- **Appearance** — follow the system (default), light or dark; also under **View > Appearance**. Both themes meet WCAG 2.2 AA contrast. Buttons, lists and other controls keep the system's own look and focus outline.
- **Language** and **Check for updates automatically**.

State is always given in words (for example "done", "Ready", "No response"), never by colour alone, and nothing animates. The status line at the bottom shows the version, language and text size.

## Command Line Interface

The CLI provides the same flash functionality without the GUI.

### Flash firmware

```
python3 flash_firmware.py /dev/ttyUSB0 firmware.kdhx
```

On Windows: `py flash_firmware.py COM3 firmware.kdhx`

### Dry run

```
python3 flash_firmware.py --dry-run none firmware.kdhx
```

### Diagnostics

```
python3 flash_firmware.py --diag /dev/ttyUSB0
```

## Auto-Updates

The app asks GitHub for the latest release at most once a day, in the background. The request is a plain HTTPS GET with a generic User-Agent; nothing that identifies you or your machine is sent (not even GitHub credentials you may have in `~/.netrc`). To turn automatic checks off, or to check right away, untick **Check for updates automatically** in **File > Preferences** (or **Update automatically** in **Help > About**), or choose **Help > Check for updates now**.

Only a release that is newer than the one you run (and not older than the newest one this computer has already seen) counts. Drafts and prereleases are ignored. Every release carries `update-manifest.json`, signed with the project's release key (`update-manifest.json.minisig`), which lists the size and SHA-256 of every file and the release's git commit. The app installs nothing unless the signature and these values match.

- **AppImage and portable Windows .exe:** the new file is downloaded into a private temporary folder, checked, and placed next to the running one. If you have not started any work yet, the app restarts into the new version right away; otherwise a **Restart to update** button appears in the status line (it refuses while a flash is running). The previous version is kept next to the new one as `<name>.old` until the new one has started; if the new version does not start, the old one is put back, and that release is not installed automatically again (a newer one is). On Linux this works for the AppImage only (the file whose name starts with `FlintWave-Flash`).
- **Git checkout:** when the app restarts, the checkout is moved to the signed release's commit (not the newest commit on the branch), and only when it is on the default branch with no local changes. Otherwise you get the link and the checkout is left alone.
- **Flatpak, .deb, .rpm, the Windows installer, macOS, and releases without a signed manifest** (all releases before signing was introduced): an **Update Available** link appears and opens the releases page.

To check a download by hand, compare it against `SHA256SUMS` from the same release (`sha256sum -c SHA256SUMS --ignore-missing`), or verify the manifest with `minisign -Vm update-manifest.json -P <public key>` using a key from `updater.py`.

## Troubleshooting

### "No response from radio"

- Make sure the radio is in bootloader mode (blank screen, green LED)
- Check that the cable is plugged in and listed in step 2 (choose **Check for radio** to look again)
- Try unplugging and replugging the cable — the polling loop picks up changes within a couple of seconds
- On Linux, ensure your user is in the `dialout` group (the app checks at startup and when a port appears, and shows a dialog with the exact commands)

### "Permission denied" opening /dev/ttyUSB*

- Your Linux user is not in the group that owns the port (`dialout` on Debian/Ubuntu/Fedora, `uucp` on Arch). The app detects the group and shows the commands in a dialog and in the Log.
- Fix it once: `sudo usermod -aG dialout $USER` (use `uucp` on Arch), then **log out and back in** (a full re-login, not just a new terminal).
- On Bazzite, Silverblue and Kinoite `usermod` fails with "group 'dialout' does not exist" until you run `grep -E '^dialout:' /usr/lib/group | sudo tee -a /etc/group` first.

### Radio powers off when sending data

- The cable's RX line may be faulty — try a different cable
- Some cables have direction control issues on certain OS/driver combinations

### "Firmware too large" or "too many chunks"

- The protocol supports up to 255 chunks (261,120 bytes). Your file may not be a valid `.kdhx` firmware file.

### Themes don't apply to all widgets

- Native controls (buttons, lists, check boxes) use the system theme. On Linux the dark appearance asks GTK for its dark variant (or Adwaita dark when your theme has none); pick the appearance again under **View > Appearance** to re-apply.
- On Windows, native controls stay light in the dark appearance; the cards and text follow it.

### Windows: "Python not found" or "pip not found"

- Use `py` instead of `python` or `python3`
- Use `py -m pip install` instead of `pip install`
- If `py` doesn't work, reinstall Python from python.org with "Add Python to PATH" checked

## Adding New Radios

Edit `radios.json` to add your radio:

```json
{
  "id": "your-radio-id",
  "name": "Radio Name",
  "manufacturer": "Brand",
  "model_type": "MODEL",
  "firmware_url": null,
  "firmware_page": "https://manufacturer.com/downloads",
  "firmware_filename_pattern": "*.kdhx",
  "bootloader_keys": "Key combination to enter bootloader",
  "connector": "K1 Kenwood 2-pin",
  "tested": false,
  "notes": "Any relevant notes"
}
```

Submit a PR to share your addition with the community. See [CONTRIBUTING.md](CONTRIBUTING.md#adding-a-radio) for the full checklist (translations, `tested` flag, tests).

## Updating Firmware URLs

Found a new firmware version for a supported radio? You can update `firmware_manifest.json` and submit a PR. The app fetches this file from GitHub at runtime, so users get the update without needing a new app version.

```json
{
  "your-radio-id": {
    "firmware_version": "1.23",
    "firmware_url": "https://manufacturer.com/firmware-v1.23.zip",
    "firmware_sha256": null,
    "release_notes": "V1.23: brief description of changes"
  }
}
```

The `firmware_url` must be HTTPS and from an allowed domain (see `ALLOWED_DOMAINS` in `firmware_download.py`). If you need a new domain added, note it in your PR.
