#!/usr/bin/env python3
"""
Firmware acquisition + update notification: the download/updater controller.

This is the *controller* half of the Firmware column's runtime — everything
that reaches the network or the filesystem to get firmware onto the machine,
plus the "a newer app release exists" status-bar notification. It owns:

  * **Firmware discovery** — ``get_firmware_url_and_version`` (manifest-first URL
    / version resolution) and ``update_radio_info`` (Download button label /
    enabled state for the current selection, variant-walkthrough refresh, hint
    refresh), driven by the radio dropdown via ``on_radio_changed``.
  * **The download worker** — ``on_download`` (confirmation / untested gate /
    ``_busy`` interlock) and its background ``download_thread`` (network fetch +
    extract, progress scaled to 80 % for the download phase), plus ``on_browse``
    for picking a local ``.kdhx``.
  * **Background tasks** — ``fetch_manifest`` and ``check_update`` run on daemon
    threads at startup; ``notify_update`` / ``show_update_link`` surface a newer
    release as a clickable status-bar link.
  * **Auto-update:** ``check_update`` runs updater.check_and_prepare, which
    verifies the release's signed manifest before downloading or installing
    anything (see updater.py). If the user hasn't started work yet, a ready
    update installs and restarts immediately; otherwise a "Restart to Update"
    button appears in the status bar. Installs that can't update themselves
    get the Update Available link.

``DownloadController`` collaborates with the owning frame for everything only
the frame can provide: the ``download_btn`` / ``file_path`` / ``radio_combo`` /
``progress`` / ``log`` / ``update_link`` / ``status_bar_panel`` widgets (built by
gui_columns / gui_statusbar), the ``_busy`` / ``_busy_state`` / ``_terminal_state``
/ ``_closing`` flags it shares with the flash workers, the worker plumbing
(``set_buttons`` / ``set_progress`` / ``log_msg``), the hint refresh
(``_compute_hint_state`` / ``_set_hint``) and workflow gating, and the selection
model. ``self.manifest`` is owned here and exposed on the frame as a read-only
``manifest`` property shim (exactly as ``_handset_ports`` shims ``handset.ports``)
so the hint presenter and flash workers keep reading ``frame.manifest``.

Boundary note — the selection model stays on the frame. ``_get_selected_radio``
and ``_driver_for`` are shared by HandsetController, the hint presenter and the
flash workers, so they remain frame-level helpers, not owned here. The
hardware-variant **answer widgets** (``_render_variant_options`` /
``_clear_variant_panel`` / ``_on_variant_chosen`` / ``_get_selected_group``) also
stay on the frame: although firmware discovery drives them, they manipulate the
frame-owned ``_variant_panel`` and form one selection cluster with
``_get_selected_radio`` / ``_selected_row`` / ``_radio_rows``. ``update_radio_info``
reaches back through the frame for them, matching how HandsetController calls
``frame._driver_for``.

The frame keeps thin same-named delegators (``on_download`` / ``on_browse`` /
``on_radio_changed`` / ``_update_radio_info`` / ``_get_firmware_url_and_version``
and the background-task methods) so gui_columns event bindings, the hint
presenter, the flash workers and the ``__init__`` daemon-thread targets keep
calling the same names, exactly as HandsetController's delegators do.
"""

import os
import threading

try:
    import wx
except ImportError:
    wx = None

import firmware_download as dl
import firmware_manifest as fm
import updater
from i18n import t


class DownloadController:
    """Owns firmware discovery, the download worker, and update notification."""

    def __init__(self, frame):
        self.frame = frame
        # Manifest state (must be resolvable before the first update_radio_info).
        # The frame exposes this as a read-only `manifest` property shim so the
        # hint presenter and flash workers keep reading frame.manifest.
        self.manifest = None
        self._update_url = None   # set by notify_update when an update is detected
        # Resolved radio id the chosen firmware file was downloaded or picked
        # for. When the resolved radio changes, sync_file_to_radio clears the
        # file so a file meant for another radio/variant is never flashed.
        self._file_radio_id = None
        self._scrape_hint_logged = set()   # radio ids already told about

        # Auto-updater state
        self._update_remote_version = None

    # ------------------------------------------------------------------
    # Background tasks
    # ------------------------------------------------------------------

    def fetch_manifest(self):
        try:
            self.manifest = fm.fetch_manifest()
            try:
                # Radtel scrape runs here, off the GUI thread; GUI lookups
                # only read its cache.
                fm.refresh_scraped_hints()
            except Exception:
                pass
            wx.CallAfter(self.update_radio_info)
        except Exception:
            pass

    def check_update(self, manual=False, on_result=None):
        """Background update check (daemon thread); installs when it can.

        Automatic checks (manual=False) wait two seconds after startup, and
        updater.check_and_prepare skips them when automatic updates are off
        or the last check was less than a day ago. Every download is checked
        against the release's signed manifest before anything is staged.

        Outcome:
          * "ready" on an automatic check while the user hasn't started work:
            swap in the update and restart.
          * "ready" otherwise: show the "Restart to Update" button.
          * "link": a newer release exists but this install can't take it
            automatically (Flatpak, deb/rpm, macOS, unsigned release, a
            failed check): show the Update Available link.
        on_result(result), if given, is called on the GUI thread at the end
        (the About dialog uses it to show the outcome of Check Now).
        """
        if not manual:
            import time
            time.sleep(2)
        result = None
        try:
            def on_progress(downloaded, total):
                if total > 0:
                    wx.CallAfter(self._show_update_progress,
                                 int(downloaded * 100 / total))

            result = updater.check_and_prepare(manual=manual,
                                               progress=on_progress)
            self._update_remote_version = result.version
            if result.status == "ready":
                if manual:
                    wx.CallAfter(self._show_restart_button)
                else:
                    # Decided on the GUI thread, at the last moment: the user
                    # may have picked firmware or started a flash meanwhile.
                    wx.CallAfter(self._auto_restart)
            elif result.status == "link":
                wx.CallAfter(self.notify_update, updater.get_local_version(),
                             result.version)
            else:
                wx.CallAfter(self._hide_update_progress)
        except Exception:
            # Background thread: never crash the app for an update failure
            pass
        if on_result is not None:
            wx.CallAfter(on_result, result)

    def check_update_now(self, on_result=None):
        """Start a manual check (About dialog's Check Now) on a daemon thread."""
        threading.Thread(target=self.check_update,
                         kwargs={"manual": True, "on_result": on_result},
                         daemon=True).start()

    def note_started(self):
        """The window is up: tell the updater (rollback health check)."""
        try:
            updater.note_started()
        except Exception:
            pass

    def _hide_update_progress(self):
        frame = self.frame
        if frame._closing:
            return
        try:
            if frame.status_bar_panel.update_progress.IsShown():
                frame.status_bar_panel.update_progress.Hide()
                frame.status_bar_panel.Layout()
        except Exception:
            pass

    def _user_has_started_work(self):
        """True if the user has interacted with any workflow step."""
        frame = self.frame
        if frame._closing:
            return True
        if frame._busy:
            return True
        try:
            if frame.file_path.GetValue():
                return True
        except Exception:
            # Widget may be destroyed during shutdown
            return True
        return False

    def _show_update_checking(self):
        frame = self.frame
        if frame._closing:
            return
        self._show_update_progress(
            -1, t("statusbar.update_checking"))

    def _show_update_progress(self, pct, label=None):
        """Show download progress in the status bar."""
        frame = self.frame
        if frame._closing:
            return
        try:
            progress_widget = frame.status_bar_panel.update_progress
            if label:
                text = label
            elif pct >= 0:
                text = t("statusbar.update_downloading_pct").format(pct=pct)
            else:
                text = t("statusbar.update_checking")

            progress_widget.SetLabel(text)
            if not progress_widget.IsShown():
                progress_widget.Show()
                progress_widget.SetMinSize(progress_widget.GetBestSize())
            frame.status_bar_panel.Layout()
        except Exception:
            # Status bar widget may not exist yet during early startup
            pass

    def _show_restart_button(self):
        """Show the 'Restart to Update' button in the status bar."""
        frame = self.frame
        if frame._closing:
            return
        try:
            # Hide progress text
            frame.status_bar_panel.update_progress.Hide()
            # Show restart button
            restart_btn = frame.status_bar_panel.restart_btn
            if self._update_remote_version:
                restart_btn.SetToolTip(
                    t("statusbar.restart_tooltip").format(
                        version=self._update_remote_version))
            restart_btn.Show()
            restart_btn.SetMinSize(restart_btn.GetBestSize())

            # Stand out by weight, not colour alone (no default-button
            # role: Enter must never restart the app by accident).
            restart_btn._fw_font_role = "bold"
            restart_btn.SetFont(restart_btn.GetFont().Bold())

            frame.status_bar_panel.Layout()
        except Exception:
            # Best-effort UI update; don't block the restart path
            pass

    def _auto_restart(self):
        """Restart into a ready update unless the user has started work."""
        if self._user_has_started_work():
            self._show_restart_button()
        else:
            self._do_restart()

    def _do_restart(self):
        """Install the update and restart the app."""
        frame = self.frame
        if frame._closing:
            return
        if frame._busy:
            # Never restart under a running flash/download: defer to the
            # "Restart to Update" button, which itself refuses while busy.
            self._show_restart_button()
            return
        try:
            frame.status_bar_panel.update_progress.Hide()
            frame.status_bar_panel.restart_btn.Hide()
            frame.status_bar_panel.Layout()
        except Exception:
            # Cosmetic cleanup before restart; safe to ignore
            pass
        if updater.is_git_install():
            # The fast-forward happens now, not during the check, and only
            # if the checkout is still clean and on the default branch.
            if updater.apply_git_update():
                updater.restart_app()
                return
            self.notify_update(updater.get_local_version(),
                               self._update_remote_version)
            return
        # Hide the window while the new version starts; if it fails to start
        # the updater rolls back and this (old) version carries on.
        try:
            frame.Hide()
        except Exception:
            pass
        if updater.apply_staged_update():
            updater.exit_for_restart()
            return
        try:
            frame.Show()
        except Exception:
            pass
        self.notify_update(updater.get_local_version(),
                           self._update_remote_version)

    def notify_update(self, local_info, remote_info):
        """An update is available — show the Update Available link in the status bar."""
        frame = self.frame
        if frame._closing or not frame:
            return
        from version import VERSION
        url = updater.get_releases_url()
        self._update_url = url
        try:
            # Hide progress/restart widgets
            frame.status_bar_panel.update_progress.Hide()
            frame.update_link.SetURL(url)
            frame.update_link.SetToolTip(
                t("statusbar.update_tooltip").format(
                    local=VERSION, remote=remote_info)
            )
            self.show_update_link()
        except Exception:
            pass

    def show_update_link(self):
        frame = self.frame
        frame.update_link.Show()
        try:
            frame.update_link.SetMinSize(frame.update_link.GetBestSize())
        except Exception:
            pass
        frame.status_bar_panel.Layout()

    # ------------------------------------------------------------------
    # Firmware discovery
    # ------------------------------------------------------------------

    def get_firmware_url_and_version(self, radio):
        """Get the best firmware URL and version for a radio.

        Checks manifest first (may have newer URL), falls back to radios.json.
        Returns (url, version) where either may be None.
        """
        manifest_info = fm.get_radio_firmware_info(radio["id"], self.manifest)
        manifest_url = manifest_info.get("firmware_url") if manifest_info else None
        manifest_ver = manifest_info.get("firmware_version") if manifest_info else None

        url = manifest_url or radio.get("firmware_url")
        version = manifest_ver
        return url, version

    def _log_scraped_hint(self, radio):
        """Once per radio per session: mention a newer radtels.com version.
        Never downloaded automatically (no pinned SHA-256)."""
        rid = radio.get("id")
        if rid in self._scrape_hint_logged:
            return
        try:
            newer = fm.get_scraped_hint(rid, self.manifest)
        except Exception:
            newer = None
        if newer:
            self._scrape_hint_logged.add(rid)
            self.frame.log_msg(t("safety.scraped_newer").format(
                version=newer, url=fm.RADTEL_DOWNLOAD_URL))

    def update_radio_info(self):
        """Refresh the Download button label/state for the selected radio.

        Per-radio info (bootloader keys, connector, notes) is rendered inline
        in the hints panel via _set_hint(); this method owns the Download
        button, the hint refresh, and the variant walkthrough panel.
        """
        frame = self.frame
        if frame._closing or not frame:
            return
        radio = frame._get_selected_radio()
        group_sel = frame._get_selected_group()
        if group_sel:
            frame._render_variant_options(*group_sel)
        else:
            frame._clear_variant_panel()

        if radio:
            url, version = self.get_firmware_url_and_version(radio)
            self._log_scraped_hint(radio)
            has_url = bool(url)
            if not frame._busy:
                frame.download_btn.Enable(has_url)
            if not has_url:
                frame.download_btn.SetLabel(t("button.no_direct_url"))
            elif version:
                frame.download_btn.SetLabel(
                    t("button.download_versioned").format(version=version))
            else:
                frame.download_btn.SetLabel(t("button.download_latest"))
        elif group_sel:
            if not frame._busy:
                frame.download_btn.Enable(False)
            frame.download_btn.SetLabel(t("button.identify_first"))

        frame._set_hint(frame._compute_hint_state())

    def _set_file_for_radio(self, path, radio_id):
        """Set the firmware path and remember which radio it was chosen for."""
        self._file_radio_id = radio_id
        self.frame.file_path.SetValue(path)

    def sync_file_to_radio(self):
        """Clear the firmware file when the resolved radio id changed.

        A file chosen before any radio was resolved is adopted by the first
        radio resolved; after that any change (including back to an unresolved
        variant) clears it, with a log line saying why.
        """
        frame = self.frame
        radio = frame._get_selected_radio()
        current = radio["id"] if radio else None
        try:
            path = frame.file_path.GetValue()
        except Exception:
            return
        if not path:
            self._file_radio_id = current
            return
        if self._file_radio_id is None:
            self._file_radio_id = current
            return
        if current != self._file_radio_id:
            frame.log_msg(t("safety.log_file_cleared").format(
                file=os.path.basename(path)))
            self._file_radio_id = current
            frame.file_path.SetValue("")

    def on_radio_changed(self, event):
        frame = self.frame
        frame._terminal_state = None
        self.sync_file_to_radio()
        self.update_radio_info()
        frame._update_workflow_gating()

    # ------------------------------------------------------------------
    # Download worker
    # ------------------------------------------------------------------

    def on_download(self, event):
        frame = self.frame
        if frame._busy:
            return
        radio = frame._get_selected_radio()
        if not radio:
            return

        if not radio.get("tested"):
            dlg = wx.MessageDialog(frame,
                t("dialog.untested_body").format(radio=radio['name']),
                t("dialog.untested_title"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING)
            if dlg.ShowModal() != wx.ID_YES:
                dlg.Destroy()
                return
            dlg.Destroy()

        url, _ = self.get_firmware_url_and_version(radio)

        manifest_info = fm.get_radio_firmware_info(radio["id"], self.manifest)
        expected_sha256 = manifest_info.get("firmware_sha256") if manifest_info else None

        frame.log.Clear()
        frame.progress.SetValue(0)
        frame._busy = True
        frame._busy_state = "downloading"
        frame._terminal_state = None
        frame.set_buttons(False)
        frame._set_hint("downloading")
        threading.Thread(target=self.download_thread,
                         args=(radio, url, expected_sha256), daemon=True).start()

    def download_thread(self, radio, url=None, expected_sha256=None):
        frame = self.frame
        try:
            if self.manifest is None:
                # Download clicked before the startup manifest fetch finished:
                # fetch it here (worker thread) so the hash pin is not skipped.
                try:
                    self.manifest = fm.fetch_manifest()
                except Exception:
                    self.manifest = None
                info = fm.get_radio_firmware_info(radio["id"], self.manifest)
                if info:
                    url = info.get("firmware_url") or url
                    expected_sha256 = info.get("firmware_sha256") or expected_sha256
            if not expected_sha256:
                # Every Download button URL comes from the manifest (fetched,
                # cached or bundled), which pins its SHA-256. No pin means
                # something is wrong: never download unverified firmware.
                frame.log_msg(t("safety.download_no_pin").format(
                    radio=radio['name'],
                    url=radio.get("firmware_page") or url or ""))
                frame._terminal_state = "failed"
                return
            frame.log_msg(t("log.downloading_for").format(radio=radio['name']))
            frame.log_msg(t("log.url").format(url=url or radio.get('firmware_url', 'N/A')))
            frame.log_msg("")

            def on_progress(pct):
                frame.set_progress(pct * 0.8)

            url_override = url if url != radio.get("firmware_url") else None
            kdhx_path, _ = dl.download_and_extract(
                radio["id"], progress_callback=on_progress,
                url_override=url_override,
                expected_sha256=expected_sha256,
            )

            frame.set_progress(100)
            frame.log_msg(t("log.firmware_extracted").format(path=kdhx_path))
            frame.log_msg("")
            frame.log_msg(t("log.firmware_ready"))

            wx.CallAfter(self._set_file_for_radio, kdhx_path, radio["id"])
            frame._terminal_state = None

        except Exception as e:
            frame.log_msg(t("log.error_prefix").format(message=e))
            if "No direct download URL" in str(e):
                page = radio.get("firmware_page", "")
                if page:
                    frame.log_msg(t("log.visit_page").format(url=page))
            frame._terminal_state = "failed"
        finally:
            frame._busy = False
            frame.set_buttons(True)

    def on_rollback(self, event):
        """Offer older releases from the manifest, or a file from disk.

        Only selects/downloads the file; the downgrade itself is confirmed in
        the flash flow (FlashController.on_flash), which also covers an older
        file chosen with Browse. Manifest entries are always hash-verified.
        """
        from gui_dialogs import show_rollback_chooser  # wx-only, lazy
        frame = self.frame
        if frame._busy:
            return
        radio = frame._get_selected_radio()
        if not radio:
            return
        try:
            entries = fm.get_older_versions(radio["id"], self.manifest)
        except Exception:
            entries = []
        choice = show_rollback_chooser(frame, entries)
        if not choice:
            return
        kind, entry = choice
        if kind == "disk":
            self.on_browse(event)
            return
        frame.log.Clear()
        frame.progress.SetValue(0)
        frame._busy = True
        frame._busy_state = "downloading"
        frame._terminal_state = None
        frame.set_buttons(False)
        frame._set_hint("downloading")
        threading.Thread(target=self.download_thread,
                         args=(radio, entry["url"], entry["sha256"]),
                         daemon=True).start()

    def on_browse(self, event):
        frame = self.frame
        dlg = wx.FileDialog(frame, t("filedlg.select_firmware"),
                            wildcard=t("filedlg.wildcard"),
                            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        if dlg.ShowModal() == wx.ID_OK:
            radio = frame._get_selected_radio()
            self._set_file_for_radio(dlg.GetPath(), radio["id"] if radio else None)
        dlg.Destroy()
        frame._terminal_state = None
        frame._set_hint(frame._compute_hint_state())
