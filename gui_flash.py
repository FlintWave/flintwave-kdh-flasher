#!/usr/bin/env python3
"""
Serial operation workers: the flash / dry-run / diagnostics controller.

This is the *controller* half of the Flash column's runtime — the change's
namesake and highest-risk slice, because it is where background threads, live
serial ports, and live widgets all meet. It owns:

  * **The flash worker** — ``on_flash`` (validation / same-or-older-version
    guard / single-vs-batch confirmation / ``_busy`` interlock) and the three
    background workers behind it: ``flash_thread`` (single KDH),
    ``flash_thread_btf`` (single RT-950 Pro), and ``batch_flash_thread``
    (sequential multi-port with the Continue/Stop failure prompt in
    ``prompt_continue_batch``).
  * **Dry-run + diagnostics** — ``on_dry_run`` / ``dryrun_thread`` (packet-build
    validation, no serial) and ``on_diag`` / ``diag_thread`` (a single
    protocol-appropriate handshake probe over the wire).
  * **Post-flash prompts** — ``offer_test_report`` (with per radio+version nag
    suppression) and ``offer_firmware_cleanup``.
  * **Worker plumbing** — ``log_msg`` / ``set_progress`` / ``set_buttons``, the
    ``wx.CallAfter`` marshalling helpers every worker (here and in
    DownloadController) routes log / progress / button-state writes through.

``FlashController`` collaborates with the owning frame for everything only the
frame can provide: the ``flash_btn`` (and optional ``dryrun_btn`` / ``diag_btn``) / ``log`` /
``progress`` / ``file_path`` widgets (built by gui_columns), the ``_busy`` /
``_busy_state`` / ``_terminal_state`` / ``_closing`` flags it shares with the
download worker, the selection model (``_get_selected_radio`` / ``_driver_for`` /
``_get_firmware_url_and_version`` / ``_selected_handset_indices`` /
``_handset_ports``), the handset-row updates (``_set_handset_status`` /
``_set_handset_progress`` — HandsetController delegators), the serial-error
helpers (``_is_permission_denied`` / ``_log_dialout_hint`` — shared with
HandsetController's probe, so they stay frame-level), and the hint / workflow
feedback (``_set_hint`` / ``_compute_hint_state`` / ``_update_radio_info`` /
``_update_workflow_gating``).

The frame keeps thin same-named delegators (``on_flash`` / ``on_dry_run`` /
``on_diag`` bound by gui_columns, and ``log_msg`` / ``set_progress`` /
``set_buttons`` called by DownloadController and the frame) so every existing
call site keeps calling the same names, exactly as HandsetController's and
DownloadController's delegators do. Every worker→widget update is marshalled onto
the GUI thread with ``wx.CallAfter``; no worker touches a widget directly.

``STATUS_*`` are the handset-list status i18n keys, imported from gui_handset so
the batch/single workers and the controller that renders the cells share one
definition.
"""

import os
import threading
from collections import namedtuple

try:
    import wx
except ImportError:
    wx = None

import flash_firmware as fw
import flash_btf as fw_btf
import firmware_manifest as fm
import firmware_version as fv
import radio_version as rv
from i18n import t
from gui_dialogs import (
    show_test_report_dialog, show_version_entry_dialog,
    show_version_decision_dialog,
)
from gui_workflow import (
    check_firmware_file, flash_selection_problem, SELECTION_VARIANT_UNRESOLVED,
)
from gui_handset import (
    STATUS_FLASHING, STATUS_DONE, STATUS_FAILED, STATUS_SKIPPED,
)


# Everything a worker needs, resolved once on the GUI thread before the thread
# starts. Workers read only this, never the live selection widgets, so a radio
# or handset change after the confirm dialog cannot reach a running flash.
#   ports: tuple of (handset_idx, device, cable)
FlashJob = namedtuple(
    "FlashJob", ["radio", "driver", "firmware_path", "ports", "latest_version"])


def unresolved_variant(frame):
    """True when the radio picker shows a variant family whose hardware
    question is unanswered (or answered "not sure")."""
    try:
        row = frame._selected_row()
    except Exception:
        return False
    return bool(row) and row.get("kind") != "radio"


class FlashController:
    """Owns the flash / dry-run / diagnostics workers and their plumbing."""

    def __init__(self, frame):
        self.frame = frame
        # radio id -> InstalledVersion read from the radio this session via the
        # opt-in "Read version (experimental)" button. Never persisted: a read
        # is a point-in-time fact and a flash makes it stale.
        self.installed_cache = {}

    # ------------------------------------------------------------------
    # Worker plumbing — every worker→widget write goes through these so it
    # is marshalled onto the GUI thread via wx.CallAfter.
    # ------------------------------------------------------------------

    def log_msg(self, msg):
        frame = self.frame
        wx.CallAfter(frame.log.AppendText, msg + "\n")

    def set_progress(self, pct):
        frame = self.frame
        wx.CallAfter(frame.progress.SetValue, int(pct))

    def set_buttons(self, enabled, now=False):
        # now=True (GUI thread only): apply immediately instead of queueing,
        # so a second click cannot land before the widgets are disabled.
        frame = self.frame
        call = (lambda fn, *a: fn(*a)) if now else wx.CallAfter
        call(frame.flash_btn.Enable, enabled)
        # Dry run, diagnostics and version read moved to the Tools menu in
        # the interface redesign (gated by _apply_menu_state); the buttons
        # are optional so older layouts and the tests' fake frames still work.
        for name in ("dryrun_btn", "diag_btn", "read_version_btn",
                     "rollback_btn"):
            widget = getattr(frame, name, None)
            if widget is not None:
                call(widget.Enable, enabled)
        call(frame.download_btn.Enable, enabled)
        call(frame.refresh_btn.Enable, enabled)
        call(frame.select_all_btn.Enable, enabled)
        call(frame.select_none_btn.Enable, enabled)
        # Also lock the firmware inputs so a radio switch, path edit, or
        # Browse can't fire mid-operation (which would let a second worker
        # thread start on the same serial port). Re-enabled by the gating
        # pass below on completion.
        for w in ("radio_combo", "file_path", "browse_btn"):
            widget = getattr(frame, w, None)
            if widget is not None:
                call(widget.Enable, enabled)
        if enabled:
            wx.CallAfter(frame._update_radio_info)
            # Recompute hint AFTER the thread has set _terminal_state
            wx.CallAfter(lambda: frame._set_hint(frame._compute_hint_state()))
            # Re-apply workflow gating so we don't enable buttons that
            # should still be locked (e.g. Flash without a handset selected).
            wx.CallAfter(frame._update_workflow_gating)

    def acquire_ports(self):
        """Take the shared serial-port guard (GUI thread) or refuse.

        The port probe holds the same guard, so flash / diagnostics / dry run
        / version read never open a port the probe is using."""
        guard = getattr(self.frame, "port_guard", None)
        if guard is None or guard.try_acquire("operation"):
            return True
        wx.MessageBox(t("safety.ports_busy_body"), t("safety.ports_busy_title"),
                      wx.OK | wx.ICON_INFORMATION)
        return False

    def release_ports(self):
        guard = getattr(self.frame, "port_guard", None)
        if guard is not None:
            guard.release()

    def make_job(self, firmware_path, selected=()):
        """Resolve the selection into an immutable FlashJob (GUI thread only)."""
        frame = self.frame
        radio = frame._get_selected_radio()
        ports = tuple(
            (idx, frame._handset_ports[idx]["device"],
             frame._handset_ports[idx].get("cable", ""))
            for idx in selected)
        latest = None
        if radio:
            try:
                _, latest = frame._get_firmware_url_and_version(radio)
            except Exception:
                latest = None
        return FlashJob(dict(radio) if radio else None, frame._driver_for(radio),
                        firmware_path, ports, latest)

    # ------------------------------------------------------------------
    # Installed-version knowledge
    # ------------------------------------------------------------------

    def known_installed(self, radio):
        """Best known installed version for a radio, or None."""
        try:
            return rv.resolve_installed(
                radio["id"], self.installed_cache.get(radio["id"]))
        except Exception:
            # A corrupt state file must not block a flash: treat as unknown.
            return self.installed_cache.get(radio["id"])

    def source_label(self, installed):
        label = t("version.source." + installed.source)
        if installed.unconfirmed:
            label += ", " + t("version.unconfirmed")
        return label

    def ask_installed_version(self, radio, radio_name, remembered=""):
        """Manual-entry fallback. Returns an InstalledVersion or None (skip)."""
        text = show_version_entry_dialog(
            self.frame, radio_name, t(rv.screen_hint_key(radio)), remembered)
        if not text:
            return None
        clean = rv.clean_user_version(text)
        if clean is None:
            # Unparseable entry: not stored, treated as unknown (today's flow).
            self.log_msg(t("log.version_entry_invalid").format(version=text))
            return None
        text = clean
        try:
            fm.set_user_version(radio["id"], text)
        except Exception:
            # Remembering is a convenience; the entry still applies this flash.
            pass
        return rv.InstalledVersion(text, rv.SOURCE_USER, rv.CONF_ENTERED)

    def on_read_version(self, event):
        """Opt-in "Read version (experimental)". Read-only; see radio_version."""
        frame = self.frame
        if frame._busy:
            return
        radio = frame._get_selected_radio()
        if not radio:
            return
        radio_name = radio.get("name", t("fallback.radio_name"))
        if not rv.can_read(radio):
            # No read method for this radio: let the user record the version.
            got = self.ask_installed_version(
                radio, radio_name, fm.get_user_version(radio["id"]) or "")
            if got:
                self.log_msg(t("log.version_saved").format(
                    version=got.version, radio=radio_name))
            return
        selected = frame._selected_handset_indices()
        if not selected:
            wx.MessageBox(t("dialog.error_no_handset_diag"),
                          t("dialog.error_no_handset_title"),
                          wx.OK | wx.ICON_ERROR)
            return
        port = frame._handset_ports[selected[0]]["device"]
        dlg = wx.MessageDialog(
            frame, t("dialog.read_version.body").format(radio=radio_name),
            t("dialog.read_version.title"),
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION)
        ok = dlg.ShowModal() == wx.ID_YES
        dlg.Destroy()
        if not ok:
            return
        frame.log.Clear()
        frame.progress.SetValue(0)
        if not self.acquire_ports():
            return
        frame._busy = True
        frame._busy_state = "diagnostics"
        frame._terminal_state = None
        self.set_buttons(False, now=True)
        frame._set_hint("diagnostics")
        threading.Thread(target=self.read_version_thread,
                         args=(radio, port), daemon=True).start()

    def read_version_thread(self, radio, port):
        frame = self.frame
        radio_name = radio.get("name", t("fallback.radio_name"))
        try:
            self.log_msg(t("log.version_reading").format(port=port))
            result = rv.read_installed_version(
                radio, port, log=self.log_msg, experimental=True)
            if result:
                self.installed_cache[radio["id"]] = result
                self.log_msg(t("log.version_read_result").format(
                    version=result.version, radio=radio_name))
            else:
                self.log_msg(t("log.version_read_none"))
            self.set_progress(100)
        except Exception as e:
            self.log_msg(t("log.error_prefix").format(message=e))
            if frame._is_permission_denied(e):
                frame._log_dialout_hint(port)
        finally:
            # Not a pass/fail operation: leave no terminal state behind.
            frame._terminal_state = None
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)

    # ------------------------------------------------------------------
    # Flash worker
    # ------------------------------------------------------------------

    def on_flash(self, event):
        frame = self.frame
        if frame._busy:
            return
        firmware_path = frame.file_path.GetValue()
        if not firmware_path:
            wx.MessageBox(t("dialog.error_select_firmware"),
                          t("dialog.error_title"), wx.OK | wx.ICON_ERROR)
            return

        selected = frame._selected_handset_indices()
        if not selected:
            wx.MessageBox(t("dialog.error_no_handset_flash"),
                          t("dialog.error_no_handset_title"),
                          wx.OK | wx.ICON_ERROR)
            return

        radio = frame._get_selected_radio()
        # No radio, or a variant family whose hardware question is not
        # answered: there is no radio to check the file against (and the
        # variants take different firmware). Refuse instead of guessing;
        # "Other KDH Radio" is the explicit choice for an unlisted radio.
        problem = flash_selection_problem(radio, unresolved_variant(frame))
        if problem:
            wx.MessageBox(t(problem),
                          t("safety.file_mismatch_title")
                          if problem == SELECTION_VARIANT_UNRESOLVED
                          else t("safety.no_radio_title"),
                          wx.OK | wx.ICON_WARNING)
            return
        keys = radio.get("bootloader_keys", t("fallback.bootloader_keys"))
        radio_name = radio.get("name", t("fallback.radio_name"))
        tested = radio.get("tested", False)

        # File/radio match: a file fetched or picked for another radio (or
        # variant) must not reach the port without an explicit override.
        mismatch = check_firmware_file(firmware_path, radio)
        if mismatch:
            if not show_version_decision_dialog(
                    frame, t("safety.file_mismatch_title"),
                    t(mismatch).format(
                        file=os.path.basename(firmware_path),
                        radio=radio_name,
                        pattern=radio.get("firmware_filename_pattern", "")),
                    t("safety.button_flash_this_file")):
                return

        warning = ""
        if not tested:
            warning = t("dialog.untested_warning").format(radio=radio_name)

        # Installed-version policy (single-handset path only; see
        # radio_version.decide). Replaces the old last-flashed same/older
        # dialogs: with only the app's own record the outcomes are the same,
        # and a radio read or a version the user typed takes precedence.
        file_version = fv.extract_version_from_filename(os.path.basename(firmware_path))
        if len(selected) == 1 and radio and file_version:
            installed = self.known_installed(radio)
            if installed is None:
                installed = self.ask_installed_version(radio, radio_name)
            outcome = rv.decide(file_version, installed)
            if outcome == rv.SAME:
                if not show_version_decision_dialog(
                        frame, t("dialog.version_same.title"),
                        t("dialog.version_same.body").format(
                            version=installed.version,
                            source=self.source_label(installed),
                            selected=file_version),
                        t("button.flash_anyway")):
                    return
            elif outcome == rv.OLDER:
                if not show_version_decision_dialog(
                        frame, t("dialog.rollback.title"),
                        t("dialog.rollback.body").format(
                            installed=installed.version,
                            source=self.source_label(installed),
                            chosen=file_version),
                        t("button.install_older"),
                        ack_label=t("dialog.rollback.ack")):
                    return
            elif outcome == rv.INCOMPARABLE:
                warning += t("dialog.version_incomparable").format(
                    selected=file_version, installed=installed.version)

        # Confirmation: single vs batch
        if len(selected) == 1:
            port_label = frame._handset_ports[selected[0]]["device"]
            dlg = wx.MessageDialog(frame,
                t("dialog.confirm_single").format(
                    warning=warning, radio=radio_name,
                    port=port_label, keys=keys),
                t("dialog.confirm_title"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING)
        else:
            ports_label = ", ".join(frame._handset_ports[i]["device"] for i in selected)
            dlg = wx.MessageDialog(frame,
                t("dialog.confirm_batch_body").format(
                    warning=warning, count=len(selected),
                    ports=ports_label, radio=radio_name, keys=keys),
                t("dialog.confirm_batch_title"),
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING)

        if dlg.ShowModal() != wx.ID_YES:
            dlg.Destroy()
            return
        dlg.Destroy()

        frame.log.Clear()
        frame.progress.SetValue(0)
        # Resolve the job before taking the guard so a failure here cannot
        # leave the guard held and the app stuck "busy".
        job = self.make_job(firmware_path, selected)
        if not self.acquire_ports():
            return
        frame._busy = True
        frame._busy_state = "flashing"
        frame._terminal_state = None
        self.set_buttons(False, now=True)
        frame._set_hint("flashing")

        if len(selected) == 1:
            threading.Thread(target=self.flash_thread, args=(job,),
                             daemon=True).start()
        else:
            threading.Thread(target=self.batch_flash_thread, args=(job,),
                             daemon=True).start()

    def batch_flash_thread(self, job):
        """Sequentially flash the same firmware to every checked handset.

        On per-port failure: prompt user to skip + continue or stop. Marks
        each row's Status (Flashing… → Done/Failed/Skipped) and Progress.
        """
        frame = self.frame
        firmware_path = job.firmware_path
        selected_idxs = [p[0] for p in job.ports]

        # Validate firmware once up front
        driver = job.driver
        try:
            with open(firmware_path, "rb") as f:
                firmware_bytes = f.read()
            driver.validate_firmware(firmware_bytes, firmware_path)
        except Exception as e:
            self.log_msg(t("log.error_prefix").format(message=e))
            frame._terminal_state = "failed"
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)
            return

        total = len(selected_idxs)
        succeeded = failed = skipped = 0
        try:
            for n, (idx, port, cable) in enumerate(job.ports):
                wx.CallAfter(frame._set_handset_status, idx, STATUS_FLASHING)
                wx.CallAfter(frame._set_handset_progress, idx, "0%")
                self.log_msg(t("log.batch_start").format(
                    n=n + 1, total=total, port=port, cable=cable))

                def log_cb(msg, _port=port):
                    self.log_msg(t("log.batch_per_port").format(
                        port=_port, message=msg))

                def progress_cb(pct, _idx=idx):
                    pct_int = int(pct)
                    wx.CallAfter(frame._set_handset_progress, _idx, f"{pct_int}%")

                try:
                    driver.flash_to_port(port, firmware_bytes,
                                         log_cb=log_cb, progress_cb=progress_cb)
                except Exception as e:
                    failed += 1
                    wx.CallAfter(frame._set_handset_status, idx, STATUS_FAILED)
                    wx.CallAfter(frame._set_handset_progress, idx, "—")
                    self.log_msg(t("log.batch_error").format(message=e))
                    if frame._is_permission_denied(e):
                        frame._log_dialout_hint(port)
                        self.log_msg(t("log.batch_abort_permission"))
                        for skip_idx in selected_idxs[n + 1:]:
                            wx.CallAfter(frame._set_handset_status,
                                         skip_idx, STATUS_SKIPPED)
                            skipped += 1
                        break
                    if n < total - 1:
                        if not self.prompt_continue_batch(port, str(e)):
                            self.log_msg(t("log.batch_stopped"))
                            for skip_idx in selected_idxs[n + 1:]:
                                wx.CallAfter(frame._set_handset_status,
                                             skip_idx, STATUS_SKIPPED)
                                skipped += 1
                            break
                        self.log_msg(t("log.batch_continuing"))
                else:
                    succeeded += 1
                    wx.CallAfter(frame._set_handset_status, idx, STATUS_DONE)
                    wx.CallAfter(frame._set_handset_progress, idx, "100%")
                self.set_progress(int((n + 1) * 100 / total))
        finally:
            self.log_msg(t("log.batch_summary").format(
                ok=succeeded, failed=failed, skipped=skipped))
            frame._terminal_state = "complete" if failed == 0 and skipped == 0 else "failed"
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)

    def prompt_continue_batch(self, port, err):
        """Block worker thread until user picks Continue or Stop on batch failure."""
        frame = self.frame
        ev = threading.Event()
        choice = {"continue": False}

        def show():
            dlg = wx.MessageDialog(frame,
                t("dialog.batch_failure_body").format(port=port, error=err),
                t("dialog.batch_failure_title"),
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING)
            choice["continue"] = (dlg.ShowModal() == wx.ID_YES)
            dlg.Destroy()
            ev.set()

        wx.CallAfter(show)
        ev.wait()
        return choice["continue"]

    def _end_worker_early(self, error):
        """A worker failed before its guarded region: log it and give back the
        port guard and the busy flag, so the app is never left stuck busy."""
        frame = self.frame
        try:
            self.log_msg(t("log.error_prefix").format(message=error))
        finally:
            frame._terminal_state = "failed"
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)

    def flash_thread(self, job):
        frame = self.frame
        # Everything before the main try is inside this guard: an exception
        # here (an empty port list, a malformed job) must still release the
        # port guard and clear _busy.
        try:
            radio = job.radio
            firmware_path = job.firmware_path
            handset_idx, port, _cable = job.ports[0]
            is_btf = (radio or {}).get("protocol") == "btf"
        except Exception as e:
            self._end_worker_early(e)
            return

        # BTF (RT-950 Pro) uses a different on-the-wire protocol than KDH;
        # delegate to the BTF-specific path. The KDH inline flow below stays
        # unchanged so existing translations and behavior are preserved.
        if is_btf:
            # Workers don't return values; call-then-return keeps the exits
            # uniform instead of propagating the BTF worker's None.
            self.flash_thread_btf(port, firmware_path, handset_idx, radio)
            return

        # Set inside the try (so a failure there is handled); defaults for
        # the failure path.
        radio_name = t("fallback.radio_unknown")
        radio_id = None
        file_version = None
        try:
            radio_name = radio["name"] if radio else radio_name
            # Derive once, up front, so both the success and failure paths
            # pass the same identity to record_flash and to the test-report
            # nag suppression.
            radio_id = radio["id"] if radio else None
            file_version = fv.extract_version_from_filename(
                os.path.basename(firmware_path))

            if handset_idx is not None:
                wx.CallAfter(frame._set_handset_status, handset_idx, STATUS_FLASHING)
                wx.CallAfter(frame._set_handset_progress, handset_idx, "0%")

            # `os` is the module-level import (line above uses os.path.basename
            # before this try); a function-local `import os` here would make os
            # a local for the whole function and raise UnboundLocalError on that
            # earlier reference — a latent crash in the pre-convergence inline
            # worker that had no headless coverage to catch it.
            import math
            import hashlib

            fw_size = os.path.getsize(firmware_path)
            if fw_size > fw.MAX_FIRMWARE_BYTES:
                raise ValueError(t("log.file_too_large").format(size=fw_size))
            with open(firmware_path, "rb") as f:
                firmware = f.read()

            fw.validate_firmware(firmware, firmware_path)
            total_chunks = math.ceil(len(firmware) / 1024)
            sha256 = hashlib.sha256(firmware).hexdigest()
            self.log_msg(t("log.firmware_path").format(path=firmware_path))
            self.log_msg(t("log.size_chunks").format(size=len(firmware), chunks=total_chunks))
            self.log_msg(t("log.sha256").format(hash=sha256))
            self.log_msg(t("log.port").format(port=port))
            self.log_msg("")

            def log_cb(msg):
                self.log_msg(msg)

            def progress_cb(pct):
                self.set_progress(pct)
                if handset_idx is not None:
                    wx.CallAfter(frame._set_handset_progress,
                                 handset_idx, f"{int(pct)}%")

            # Converged onto the mock_bootloader-testable driver function: the
            # handshake → announce → stream → finalize sequence was hand-rolled
            # as a serial.Serial + send_command loop inline here, so the single-
            # flash KDH path had no headless coverage. flash_to_port is the same
            # on-the-wire flow the batch path already drives; the GUI worker is
            # now a thin wrapper (validation + preamble/post logging + version
            # recording + test-report offer) around it.
            fw.flash_to_port(port, firmware, log_cb=log_cb, progress_cb=progress_cb)

            self.log_msg("")
            self.log_msg(t("log.flash_complete"))
            self.log_msg(t("log.power_cycle"))
            if handset_idx is not None:
                wx.CallAfter(frame._set_handset_status, handset_idx, STATUS_DONE)
                wx.CallAfter(frame._set_handset_progress, handset_idx, "100%")

            # Record flash version
            if radio and file_version:
                try:
                    fm.record_flash(radio["id"], file_version, sha256)
                    self.installed_cache.pop(radio["id"], None)
                    self.log_msg(t("log.recorded_flash").format(
                        version=file_version, radio=radio_name))
                except Exception:
                    # Recording flash history is bookkeeping: a corrupt or
                    # unwritable state file must not fail a flash that already
                    # succeeded on the radio.
                    pass
                # Compare against latest known
                latest_ver = job.latest_version
                if latest_ver and file_version:
                    # None = different numbering schemes: say nothing
                    cmp = fv.compare_versions(file_version, latest_ver)
                    if cmp == 0:
                        self.log_msg(t("log.fw_is_latest").format(version=file_version))
                    elif cmp == -1:
                        self.log_msg(t("log.fw_newer_available").format(
                            latest=latest_ver, current=file_version))

            frame._terminal_state = "complete"
            wx.CallAfter(self.offer_test_report, radio_name, firmware_path,
                         True, "", radio_id, file_version)

        except Exception as e:
            error_msg = str(e)
            self.log_msg(t("log.error_prefix").format(message=error_msg))
            if frame._is_permission_denied(e):
                frame._log_dialout_hint(port)
            else:
                self.log_msg(t("log.may_need_power_cycle"))
            frame._terminal_state = "failed"
            if handset_idx is not None:
                wx.CallAfter(frame._set_handset_status, handset_idx, STATUS_FAILED)
                wx.CallAfter(frame._set_handset_progress, handset_idx, "—")
            wx.CallAfter(self.offer_test_report, radio_name, firmware_path,
                         False, error_msg, radio_id, file_version)
        finally:
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)

    def flash_thread_btf(self, port, firmware_path, handset_idx, radio):
        # Single-port BTF flash. Mirrors flash_thread's structure (busy state,
        # per-handset status, log messages, post-flash version recording, test
        # report offer) but delegates the on-the-wire work to fw_btf.
        frame = self.frame
        # Set inside the try (so a failure there still releases the port
        # guard); defaults for the failure path.
        radio_name = t("fallback.radio_unknown")
        radio_id = None
        file_version = None
        sha256 = ""
        try:
            radio_name = radio["name"] if radio else radio_name
            # Derive once, up front, so both the success and failure paths
            # pass the same identity to record_flash and to the test-report
            # nag suppression.
            radio_id = radio["id"] if radio else None
            file_version = fv.extract_version_from_filename(
                os.path.basename(firmware_path))
            if handset_idx is not None:
                wx.CallAfter(frame._set_handset_status, handset_idx, STATUS_FLASHING)
                wx.CallAfter(frame._set_handset_progress, handset_idx, "0%")

            # Use the module-level `os` (see flash_thread): a function-local
            # `import os` would UnboundLocalError on the os.path.basename call
            # above.
            import hashlib

            fw_size = os.path.getsize(firmware_path)
            if fw_size > fw_btf.MAX_FIRMWARE_BYTES:
                raise ValueError(t("log.file_too_large").format(size=fw_size))
            with open(firmware_path, "rb") as f:
                firmware = f.read()

            fw_btf.validate_firmware(firmware, firmware_path)
            sha256 = hashlib.sha256(firmware).hexdigest()
            self.log_msg(t("log.firmware_path").format(path=firmware_path))
            self.log_msg(t("log.port").format(port=port))
            self.log_msg("")

            def log_cb(msg):
                self.log_msg(msg)

            def progress_cb(pct):
                self.set_progress(pct)
                if handset_idx is not None:
                    wx.CallAfter(frame._set_handset_progress,
                                 handset_idx, f"{int(pct)}%")

            fw_btf.flash_to_port(port, firmware,
                                 log_cb=log_cb, progress_cb=progress_cb)

            self.log_msg("")
            self.log_msg(t("log.flash_complete"))
            if handset_idx is not None:
                wx.CallAfter(frame._set_handset_status, handset_idx, STATUS_DONE)
                wx.CallAfter(frame._set_handset_progress, handset_idx, "100%")

            if radio and file_version:
                try:
                    fm.record_flash(radio["id"], file_version, sha256)
                    self.installed_cache.pop(radio["id"], None)
                    self.log_msg(t("log.recorded_flash").format(
                        version=file_version, radio=radio_name))
                except Exception:
                    # Same as the KDH path: history bookkeeping is best-effort
                    # and must not fail an already-successful flash.
                    pass

            frame._terminal_state = "complete"
            wx.CallAfter(self.offer_test_report, radio_name, firmware_path,
                         True, "", radio_id, file_version)

        except Exception as e:
            error_msg = str(e)
            self.log_msg(t("log.error_prefix").format(message=error_msg))
            if frame._is_permission_denied(e):
                frame._log_dialout_hint(port)
            else:
                self.log_msg(t("log.may_need_power_cycle"))
            frame._terminal_state = "failed"
            if handset_idx is not None:
                wx.CallAfter(frame._set_handset_status, handset_idx, STATUS_FAILED)
                wx.CallAfter(frame._set_handset_progress, handset_idx, "—")
            wx.CallAfter(self.offer_test_report, radio_name, firmware_path,
                         False, error_msg, radio_id, file_version)
        finally:
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)

    def offer_test_report(self, radio_name, firmware_path, success, error_msg,
                          radio_id=None, file_version=None):
        # Nag suppression: once a report was submitted or explicitly skipped for
        # this radio id + firmware version, don't offer again for that same
        # combination (keyed the same grain record_flash uses). A plain Skip
        # does not record anything, so it keeps prompting on future flashes.
        frame = self.frame
        if radio_id and fm.get_test_report_status(radio_id, file_version) in (
                "submitted", "skipped"):
            if success:
                self.offer_firmware_cleanup(firmware_path)
            return

        log_content = frame.log.GetValue()
        status = show_test_report_dialog(frame, radio_name, firmware_path,
                                         success, error_msg, log_content)
        if radio_id and status:
            try:
                fm.mark_test_report(radio_id, file_version, status)
            except Exception:
                # Recording the suppression state is best-effort: a corrupt or
                # unwritable state file must not turn a successful flash into
                # an error dialog. Worst case the user is asked again next time.
                pass
        if success:
            self.offer_firmware_cleanup(firmware_path)

    def offer_firmware_cleanup(self, firmware_path):
        """Ask user if they want to delete downloaded firmware files."""
        frame = self.frame
        import firmware_download as dl

        # Only offer cleanup if the firmware was downloaded by us
        if not firmware_path or not firmware_path.startswith(dl.DOWNLOAD_DIR):
            return

        try:
            download_dir = dl.DOWNLOAD_DIR
            files = os.listdir(download_dir)
            if not files:
                return

            total_size = sum(
                os.path.getsize(os.path.join(download_dir, f))
                for f in files
                if os.path.isfile(os.path.join(download_dir, f))
            )
            size_mb = total_size / (1024 * 1024)

            dlg = wx.MessageDialog(frame,
                t("dialog.cleanup_body").format(
                    size_mb=size_mb, path=download_dir),
                t("dialog.cleanup_title"),
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION)

            if dlg.ShowModal() == wx.ID_YES:
                import shutil
                shutil.rmtree(download_dir, ignore_errors=True)
                self.log_msg(t("log.cleanup_done"))
                # The firmware we just flashed lived in that dir and is now
                # gone. Clear the path field so the hint and workflow gating
                # reflect that no firmware is loaded (otherwise the textbox
                # shows a dead path and Flash stays enabled over a missing file).
                if firmware_path.startswith(download_dir):
                    frame.file_path.SetValue("")
                    frame._terminal_state = None
                    frame._update_workflow_gating()
            dlg.Destroy()
        except Exception:
            # The cleanup offer is a courtesy prompt after the flash finished;
            # any dialog/filesystem hiccup here is not worth surfacing.
            pass

    # ------------------------------------------------------------------
    # Dry-run worker
    # ------------------------------------------------------------------

    def on_dry_run(self, event):
        frame = self.frame
        if frame._busy:
            return
        firmware_path = frame.file_path.GetValue()
        if not firmware_path:
            wx.MessageBox(t("dialog.error_select_firmware_first"),
                          t("dialog.error_title"), wx.OK | wx.ICON_ERROR)
            return

        frame.log.Clear()
        frame.progress.SetValue(0)
        job = self.make_job(firmware_path)
        if not self.acquire_ports():
            return
        frame._busy = True
        frame._busy_state = "dryrun"
        frame._terminal_state = None
        self.set_buttons(False, now=True)
        frame._set_hint("dryrun")
        threading.Thread(target=self.dryrun_thread, args=(job,), daemon=True).start()

    def dryrun_thread(self, job):
        # Both protocols delegate to their driver's dry_run (packet-build
        # validation + CRC self-checks; no serial). The KDH path used to
        # hand-roll that validation/packet-build loop inline here — the same
        # work fw.dry_run already does and TestDryRun already covers — so it
        # had no shared source of truth. It now routes through
        # fw.dry_run(log_cb=…) exactly as the BTF branch already routed through
        # fw_btf.dry_run, selected via the frame's _driver_for dispatch.
        frame = self.frame
        firmware_path = job.firmware_path
        driver = job.driver
        try:
            self.log_msg(t("log.dryrun_header"))
            self.log_msg("")
            # KDH dry_run returns False on a validation failure; BTF dry_run
            # raises (caught below). Either signal means the dry run failed.
            ok = driver.dry_run(firmware_path, log_cb=self.log_msg)
            self.set_progress(100)
            frame._terminal_state = (
                "dryrun_complete" if ok is not False else "failed")
        except Exception as e:
            self.log_msg(t("log.error_prefix").format(message=e))
            frame._terminal_state = "failed"
        finally:
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)

    # ------------------------------------------------------------------
    # Diagnostics worker
    # ------------------------------------------------------------------

    def on_diag(self, event):
        frame = self.frame
        if frame._busy:
            return
        # Diagnostics runs on a single port — use the first checked handset.
        selected = frame._selected_handset_indices()
        if not selected:
            wx.MessageBox(t("dialog.error_no_handset_diag"),
                          t("dialog.error_no_handset_title"),
                          wx.OK | wx.ICON_ERROR)
            return
        job = self.make_job("", selected[:1])

        frame.log.Clear()
        frame.progress.SetValue(0)
        if not self.acquire_ports():
            return
        frame._busy = True
        frame._busy_state = "diagnostics"
        frame._terminal_state = None
        self.set_buttons(False, now=True)
        frame._set_hint("diagnostics")
        threading.Thread(target=self.diag_thread, args=(job,), daemon=True).start()

    def diag_thread(self, job):
        frame = self.frame
        port = job.ports[0][1]
        try:
            self.log_msg(t("log.diag_running").format(port=port))
            self.log_msg("")

            # Converged onto the driver's diagnostic_probe: opening the port,
            # sending the protocol-appropriate handshake/probe and reading the
            # reply was hand-rolled as serial.Serial inline here, so the
            # diagnostics path had no headless coverage. The probe is dispatched
            # through _driver_for so a BTF radio (RT-950 Pro) still gets its
            # CMD_PROBE rather than the KDH handshake; the driver returns the
            # raw exchange and the GUI formats the i18n log lines below.
            info = job.driver.diagnostic_probe(port)

            self.log_msg(t("log.diag_serial_info").format(
                baud=info["baudrate"], dtr=info["dtr"], rts=info["rts"]))
            self.log_msg(t("log.diag_modem_lines").format(
                cts=info["cts"], dsr=info["dsr"]))
            self.log_msg("")

            self.log_msg(t("log.diag_sending"))
            self.log_msg(t("log.diag_tx").format(hex=info["tx_hex"]))
            self.set_progress(50)
            if info["responding"]:
                self.log_msg(t("log.diag_rx").format(
                    count=info["rx_count"], hex=info["rx_hex"]))
                self.log_msg("")
                self.log_msg(t("log.diag_responding"))
                frame._terminal_state = "diag_complete"
            else:
                self.log_msg(t("log.diag_no_rx"))
                self.log_msg("")
                self.log_msg(t("log.diag_no_response"))
                self.log_msg(t("log.diag_check"))
                frame._terminal_state = "failed"

            self.set_progress(100)

        except Exception as e:
            self.log_msg(t("log.error_prefix").format(message=e))
            if frame._is_permission_denied(e):
                frame._log_dialout_hint(port)
            frame._terminal_state = "failed"
        finally:
            frame._busy = False
            self.release_ports()
            self.set_buttons(True)
