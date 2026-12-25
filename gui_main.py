#!/usr/bin/env python3
"""
GUI frontend for FlintWave Flash.
Supports BTECH, Baofeng, Radtel, and other KDH-bootloader radios.
Cross-platform: works on Linux, macOS, and Windows.
"""

import os
import sys
import threading

# Classic (always visible) GTK scrollbars: overlay scrollbars only appear on
# pointer movement, which hides that the step column can scroll.
os.environ.setdefault("GTK_OVERLAY_SCROLLING", "0")

import wx  # noqa: E402
import wx.adv
import wx.lib.scrolledpanel

import flash_firmware as fw
import flash_btf as fw_btf
import firmware_download as dl
import firmware_manifest as fm
import i18n
import serial_perms
from i18n import t, t_radio_field, t_variant_field

from gui_dialogs import (
    show_about_dialog,
    show_serial_permission_dialog,
)
from gui_themes import apply_theme, apply_fonts, LIGHT_TOKENS
from gui_themes import _walk as _theme_walk, _style_widget as _theme_style_widget
from theme_tokens import normalize_appearance, resolve_theme
from gui_workflow import should_veto_close
from gui_workflow import (
    compute_gates,
    compute_menu_gates,
    HINT_STATES as WORKFLOW_HINT_STATES,
    RADIO_INFO_STATES,
    TEXT_SCALES,
    normalize_text_scale,
    text_points,
)
from gui_statusbar import StatusBar
from gui_menus import MenuBar
from gui_preferences import show_preferences_dialog
from gui_columns import (
    RadioStep, ConnectStep, FlashStep, DetailsCard, radio_display_name,
)
from gui_hints import HintPresenter, format_variant_prompt
from gui_download import DownloadController
from gui_flash import FlashController
from gui_handset import HandsetController, PortGuard

from version import VERSION



class FlasherFrame(wx.Frame):
    # Sentinel stored in _variant_choice when the user answers "I'm not sure"
    # to a hardware-variant question. Distinct from "unanswered" (absent key)
    # so the info panel can show the firmware_page confirm link.
    VARIANT_UNSURE = "__unsure__"

    def __init__(self):
        # Load English fallback synchronously, then load the saved language from
        # cache if available. A non-English code with no cache will fall back to
        # English here and re-request its catalog the next time the user picks
        # it from the dropdown.
        i18n.load_bundled_en()
        saved_language = fm.get_language(default="en")
        if saved_language != "en":
            i18n.set_language_sync_if_cached(saved_language)

        # System-native window frame: the OS draws the title bar, maximize
        # and edge resizing (the custom borderless chrome was removed in the
        # interface redesign).
        super().__init__(None, title=t("app.title"),
                         style=wx.DEFAULT_FRAME_STYLE | wx.CLIP_CHILDREN)
        self.SetSize(self.FromDIP(wx.Size(1180, 780)))
        self.SetMinSize(self.FromDIP(wx.Size(760, 520)))

        # Translation registry: list of (widget, kind, key) tuples populated by
        # _tr_label / _tr_tooltip. retranslate_ui walks this list to re-apply
        # translated labels in place. _rtl_targets holds container windows that
        # need an explicit SetLayoutDirection call on language change because
        # the propagation from the frame isn't reliable on all platforms.
        self._i18n_widgets = []
        self._rtl_targets = []
        self._prev_lang_index = i18n.index_of(i18n.current_code())

        # Interface preferences (Preferences dialog / View menu), persisted
        # in the state file via firmware_manifest.get_ui_pref.
        self.text_scale = normalize_text_scale(fm.get_ui_pref("text_scale"))
        self.font_size = text_points(self.text_scale)
        family = fm.get_ui_pref("font_family")
        self.font_family = family if family in ("sans", "serif", "dyslexic") \
            else "sans"
        self.appearance = normalize_appearance(fm.get_ui_pref("appearance"))
        self.current_theme = resolve_theme(self.appearance, detect_os_dark())
        self.current_theme_palette = LIGHT_TOKENS
        self._busy = False
        self._closing = False        # set on EVT_CLOSE so bg loops can stop
        self._terminal_state = None  # set to "complete"/"failed" by threads
        self._perm_dialog_shown = False  # serial-permission dialog: once per session
        # Handset-column behavior (port discovery, probe, poll, selection) lives
        # in HandsetController; the frame exposes thin delegators below.
        # One guard for every serial-port user (probe, flash, diagnostics,
        # dry run, version read) so no two open ports at the same time.
        self.port_guard = PortGuard()
        self.handset = HandsetController(self)
        # Instructions-panel presentation (hint state machine + per-radio info)
        # lives in HintPresenter; the frame exposes thin delegators below.
        self.hints = HintPresenter(self)
        # Firmware acquisition + update notification (download worker, firmware
        # discovery, updater/manifest background tasks) lives in
        # DownloadController; the frame exposes thin delegators below and a
        # `manifest` property shim over the controller.
        self.download = DownloadController(self)
        # Serial operation workers (flash / dry-run / diagnostics) plus their
        # log/progress/button plumbing live in FlashController; the frame
        # exposes thin delegators below (on_flash / on_dry_run / on_diag bound
        # by gui_columns, log_msg / set_progress / set_buttons reused by the
        # download worker).
        self.flash = FlashController(self)

        # Window icon
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_128.png")
        if os.path.exists(icon_path):
            self.SetIcon(wx.Icon(icon_path))

        panel = wx.Panel(self)
        self.panel = panel
        root_sizer = wx.BoxSizer(wx.VERTICAL)

        # ---- Menu bar (File / View / Tools / Help) ----
        self.menu_bar = MenuBar(self, self._menu_handlers())
        self.SetMenuBar(self.menu_bar)

        # Manifest state is owned by DownloadController (constructed above, so
        # it's resolvable before the first _update_radio_info) and exposed here
        # via the `manifest` property shim.
        self.radios = dl.load_radios()
        # Hardware-variant groups collapse their sibling members into one
        # dropdown "family" row. _variant_choice maps a group id to the
        # answer the user picked: a concrete member radio id (resolved),
        # the VARIANT_UNSURE sentinel ("I'm not sure" → stop safe), or absent
        # (not yet answered). Selection never guesses — an unresolved group
        # keeps Download disabled.
        self._variant_choice = {}
        self._reopen_step = None     # step the user reopened with "Change"
        self._last_active_step = None
        self._flash_total_blocks = None

        # ---- Body: three numbered steps (scrolls at large text sizes) on
        # the left, the Details card (log) on the right.
        body = wx.BoxSizer(wx.HORIZONTAL)
        self.steps_scroller = wx.ScrolledWindow(
            panel, style=wx.VSCROLL | wx.TAB_TRAVERSAL, name="steps")
        self.steps_scroller.SetScrollRate(0, self.FromDIP(16))
        # A fixed small minimum stops wrapped step text (sized for a wider
        # layout) from claiming the whole row and squeezing Details to 0.
        self.steps_scroller.SetMinSize(self.FromDIP(wx.Size(300, 120)))
        steps_sizer = wx.BoxSizer(wx.VERTICAL)
        self.step_radio = RadioStep(self.steps_scroller, self)
        self.step_connect = ConnectStep(self.steps_scroller, self)
        self.step_flash = FlashStep(self.steps_scroller, self)
        self.step_cards = {1: self.step_radio, 2: self.step_connect,
                           3: self.step_flash}
        for card in (self.step_radio, self.step_connect, self.step_flash):
            steps_sizer.Add(card, 0, wx.EXPAND)
        self.steps_scroller.SetSizer(steps_sizer)
        self._rtl_targets.append(self.steps_scroller)
        # Each step shows the hint text that belongs to it (gui_hints).
        self.hint_targets = {1: self.step_radio.hint, 2: self.step_connect.hint,
                             3: self.step_flash.hint}
        # Back-compat names: the hint presenter and theme code used to
        # write to one Instructions TextCtrl.
        self.hint_text = self.hint_title = self.hint_body = self.step_flash.hint

        self.details_card = DetailsCard(panel, self)
        pad = self.FromDIP(8)
        body.Add(self.steps_scroller, 3, wx.EXPAND | wx.LEFT | wx.TOP, pad)
        body.Add(self.details_card, 2, wx.EXPAND | wx.RIGHT | wx.TOP, pad)
        self._body_sizer = body
        root_sizer.Add(body, 1, wx.EXPAND | wx.BOTTOM, pad)
        # Narrow windows (or large text): Details goes under the steps.
        panel.Bind(wx.EVT_SIZE, self._on_body_size)
        self._rtl_targets.append(panel)

        # ---- Status line: version, language, text size + update notice ----
        self.status_bar_panel = StatusBar(panel, self)
        self.update_link = self.status_bar_panel.update_link
        self.restart_btn = self.status_bar_panel.restart_btn
        root_sizer.Add(self.status_bar_panel, 0, wx.EXPAND)

        panel.SetSizer(root_sizer)

        self.Centre()

        # Bind change events that update hint state
        self.file_path.Bind(wx.EVT_TEXT, self._on_state_change)

        # Stop background loops cleanly when the window closes. File > Quit
        # (Ctrl+Q) closes through the same veto-aware path; Ctrl+W too.
        self.Bind(wx.EVT_CLOSE, self._on_close)
        # Retain the id ref on the instance — a local would be garbage-collected
        # after __init__, freeing the id for recycling while the accelerator
        # table and Bind still reference its integer value.
        self._close_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), id=self._close_id)
        self.SetAcceleratorTable(wx.AcceleratorTable([
            wx.AcceleratorEntry(wx.ACCEL_CTRL, ord("W"), self._close_id),
        ]))
        self._apply_menu_state()
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._on_sys_colour_changed)
        if not self.details_shown():
            wx.CallAfter(self._layout_details, False)

        # Initial population. Don't probe or auto-check anything yet — the
        # Handset column is gated until a radio + firmware are chosen, and
        # we don't want to touch serial ports the user hasn't unlocked.
        # The first probe is fired from _update_workflow_gating the moment
        # the firmware gate flips on.
        self._update_radio_info()
        self._refresh_handset_ports(probe=False, preserve_checks=True)
        self._set_hint(self._compute_hint_state())
        # Initial gating state (locks Handset + Flash columns until firmware
        # is chosen). Done synchronously so the locked state is visible the
        # moment the window paints, not one event-loop tick later.
        self._update_workflow_gating()

        # Apply layout direction once at startup. For LTR languages this is a
        # no-op; for RTL (Arabic) it mirrors every sizer registered in
        # _rtl_targets so the first frame paints in the correct direction.
        if i18n.is_rtl():
            direction = wx.Layout_RightToLeft
            try:
                self.SetLayoutDirection(direction)
            except Exception:
                pass
            for target in self._rtl_targets:
                try:
                    target.SetLayoutDirection(direction)
                except Exception:
                    pass

        # If the user's saved language wasn't cached locally, kick off an
        # async download now so the UI reapplies the translation as soon as
        # the file lands. set_language_sync_if_cached returned False in that
        # case but i18n.current_code() is still "en".
        if saved_language != "en" and i18n.current_code() == "en":
            def _on_lang_loaded(success, _code=saved_language):
                if success:
                    wx.CallAfter(self.retranslate_ui)
            i18n.set_language(saved_language, on_done=_on_lang_loaded)

        # Background: update check, manifest fetch, port-change polling
        threading.Thread(target=self._check_update, daemon=True).start()
        threading.Thread(target=self._fetch_manifest, daemon=True).start()
        threading.Thread(target=self.handset.port_poll_loop, daemon=True).start()
        # Runs once the main loop is up: confirms a successful start to an
        # updater that is waiting to decide whether to roll back.
        wx.CallAfter(self.download.note_started)

    # ------------------------------------------------------------------
    # i18n helpers
    # ------------------------------------------------------------------

    def _tr_label(self, widget, key):
        """Register `widget` for live label retranslation and set its label."""
        try:
            widget.SetLabel(t(key))
        except Exception:
            pass
        self._i18n_widgets.append((widget, "label", key))
        return widget

    def _tr_tooltip(self, widget, key):
        """Register `widget` for live tooltip retranslation and set its tooltip."""
        try:
            widget.SetToolTip(t(key))
        except Exception:
            pass
        self._i18n_widgets.append((widget, "tooltip", key))
        return widget

    def _resolve_direction(self):
        return (wx.Layout_RightToLeft if i18n.is_rtl()
                else wx.Layout_LeftToRight)

    def _language_label(self):
        """Native label of the active language (status line)."""
        for code, label in i18n.LANGUAGES:
            if code == i18n.current_code():
                return label
        return i18n.current_code()

    def _open_language_dialog(self):
        """Modal language picker. Single-select listbox with native-script
        labels; OK applies the change (downloading the catalog if needed),
        Cancel reverts."""
        dlg = wx.Dialog(self, title=t("dialog.language.title"),
                        style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        dlg.SetMinSize(dlg.FromDIP(wx.Size(320, 360)))
        from gui_themes import prepare_dialog
        prepare_dialog(self, dlg)

        sizer = wx.BoxSizer(wx.VERTICAL)
        prompt = wx.StaticText(dlg, label=t("dialog.language.prompt"))
        sizer.Add(prompt, 0, wx.ALL, 12)

        # Unreviewed (machine-translated) catalogs get a "help review" tag so
        # native speakers know where help is wanted (see CONTRIBUTING.md).
        labels = [
            label if i18n.is_reviewed(code)
            else f"{label} — {t('dialog.language.unreviewed')}"
            for code, label in i18n.LANGUAGES
        ]
        listbox = wx.ListBox(dlg, choices=labels, style=wx.LB_SINGLE)
        try:
            listbox.SetSelection(i18n.index_of(i18n.current_code()))
        except Exception:
            pass
        # Double-click on an entry = OK.
        listbox.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: dlg.EndModal(wx.ID_OK))
        sizer.Add(listbox, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)

        from gui_dialogs import add_dialog_buttons
        add_dialog_buttons(dlg, sizer, primary=(wx.ID_OK, t("button.ok")),
                           cancel_label=t("button.cancel"), focus=listbox)
        dlg.SetSizer(sizer)

        # Re-use the existing dialog-theme helper so the modal matches the
        # current Latte/Mocha palette.
        try:
            from gui_themes import apply_theme_to_dialog
            apply_theme_to_dialog(self, dlg)
        except Exception:
            pass

        dlg.Centre()
        result = dlg.ShowModal()
        idx = listbox.GetSelection()
        dlg.Destroy()
        if result != wx.ID_OK or idx < 0 or idx >= len(i18n.LANGUAGES):
            return

        code, label = i18n.LANGUAGES[idx]
        if code == i18n.current_code():
            return
        self._switch_language(code)

    def _switch_language(self, code):
        """Switch the interface language, downloading the catalog if needed."""
        label = dict(i18n.LANGUAGES).get(code, code)
        try:
            self.log_msg(t("lang.downloading").format(language=label))
        except Exception:
            pass

        def on_done(success, _code=code, _label=label):
            def apply_on_gui():
                if success:
                    try:
                        fm.set_language(_code)
                    except Exception:
                        pass
                    self.retranslate_ui()
                else:
                    try:
                        self.log_msg(t("lang.download_failed").format(language=_label))
                    except Exception:
                        pass
            wx.CallAfter(apply_on_gui)

        i18n.set_language(code, on_done=on_done)

    def retranslate_ui(self):
        """Re-apply all translated labels/tooltips and adjust layout direction.

        Walks the registry populated by _tr_label / _tr_tooltip and re-fetches
        each string from the active catalog. Re-creates handset table column
        headers (their format flag doesn't auto-mirror) and refreshes the
        rendered status cells. Calls SetLayoutDirection on every container in
        _rtl_targets so RTL languages mirror the sizer layout reliably across
        platforms.
        """
        direction = self._resolve_direction()
        # Top-down direction propagation first, so subsequent label sets land
        # on widgets that already know whether to render LTR or RTL.
        try:
            self.SetLayoutDirection(direction)
        except Exception:
            pass
        for target in self._rtl_targets:
            try:
                target.SetLayoutDirection(direction)
            except Exception:
                pass

        # Window title (both wx.Frame.SetTitle and the custom title-bar label).
        try:
            self.SetTitle(t("app.title"))
        except Exception:
            pass
        try:
            self.menu_bar.retranslate()
        except Exception:
            pass

        # Re-apply every registered label / tooltip.
        for widget, kind, key in self._i18n_widgets:
            try:
                if kind == "label":
                    widget.SetLabel(t(key))
                elif kind == "text":
                    widget.set_text(t(key))
                elif kind == "tooltip":
                    widget.SetToolTip(t(key))
            except Exception:
                continue

        # Handset table columns + cells.
        self._apply_handset_columns()
        for idx, entry in enumerate(self._handset_ports):
            try:
                self.handset_list.SetItem(idx, 2, t(entry["status"]))
            except Exception:
                continue
        self._refresh_handset_summary()
        self._refresh_radio_dropdown()
        self._update_radio_info()
        # Hint panel re-renders with the new language.
        try:
            self._set_hint(self._compute_hint_state())
        except Exception:
            pass

        # If the update_link is already visible, re-pin its min size so the
        # newly-translated label isn't clipped by the cached sizer slot.
        try:
            if hasattr(self, "update_link") and self.update_link.IsShown():
                self.update_link.SetMinSize(self.update_link.GetBestSize())
                self.status_bar_panel.Layout()
        except Exception:
            pass

        # The status line names the active language.
        try:
            self.status_bar_panel.refresh_line()
        except Exception:
            pass

        # Force a relayout + repaint. On Windows the post-direction-change
        # state occasionally leaves residual artifacts; Refresh+Update clears
        # them.
        try:
            self.panel.Layout()
            self.panel.Refresh()
            self.Refresh()
            self.Update()
        except Exception:
            pass

    def _refresh_radio_dropdown(self):
        """Rebuild the radio combo so the placeholder is in the active language."""
        if not hasattr(self, "radio_combo"):
            return
        try:
            current = self.radio_combo.GetSelection()
            self.RADIO_PLACEHOLDER = t("radio.placeholder")
            self.radio_combo.SetItems(self.radio_dropdown_labels())
            self.radio_combo.SetSelection(max(0, current))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Layout builders
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Handset list management (port discovery, probe, checkboxes)
    # ------------------------------------------------------------------

    # --- Handset column: behavior delegated to HandsetController (gui_handset)
    # These thin wrappers keep the existing call sites (flash workers,
    # workflow gating, gui_columns, retranslate_ui) unchanged while the logic
    # lives in the controller.

    @property
    def _handset_ports(self):
        return self.handset.ports

    def _apply_handset_columns(self):
        self.handset.apply_columns()

    def _refresh_handset_ports(self, probe=False, preserve_checks=False):
        self.handset.refresh_ports(probe=probe, preserve_checks=preserve_checks)

    def _refresh_handset_summary(self):
        self.handset.refresh_summary()

    def _set_handset_status(self, idx, status):
        self.handset.set_status(idx, status)

    def _set_handset_progress(self, idx, text):
        self.handset.set_progress(idx, text)

    def _set_all_handsets_checked(self, checked):
        self.handset.set_all_checked(checked)

    def _on_handset_check_changed(self, event):
        self.handset.on_check_changed(event)

    def _selected_handset_indices(self):
        return self.handset.selected_indices()

    def _selected_handset_devices(self):
        return self.handset.selected_devices()

    # ------------------------------------------------------------------
    # Workflow gating: enforce Firmware → Handset → Flash order
    # ------------------------------------------------------------------

    def _firmware_ready(self):
        """True once a firmware file path has been chosen / downloaded."""
        try:
            path = self.file_path.GetValue().strip()
            return bool(path) and os.path.exists(path)
        except Exception:
            return False

    def _handset_ready(self):
        """True once at least one handset is checked in the list."""
        return bool(self._selected_handset_indices())

    def _update_workflow_gating(self):
        """Enable / disable buttons in each column based on workflow state.

        Workflow tiers:
          1. Pick a radio (step 1 picker) — Download stays disabled
             until a real radio is selected.
          2. Get a firmware file (Download or Browse) — the port controls
             in step 2 stay locked until file_path exists.
          3. Tick a port — Flash stays locked until at least one is ticked.
        Then the step cards and menu items are refreshed (_update_steps,
        _apply_menu_state); state is shown in words, nothing animates.
        """
        # Don't fight an in-progress flash by toggling buttons mid-operation.
        if self._busy:
            return

        radio_chosen = self._get_selected_radio() is not None
        firmware = self._firmware_ready()
        handset = self._handset_ready()
        gates = compute_gates(radio_chosen=radio_chosen,
                              firmware_ready=firmware,
                              handset_ready=handset)

        # Firmware column: Download requires a real radio. Browse is always
        # available (user may already have a .kdhx on disk).
        try:
            self.download_btn.Enable(gates.download)
            self.rollback_btn.Enable(gates.download)
        except Exception:
            pass

        # Handset column gate
        for w in (self.refresh_btn, self.select_all_btn, self.select_none_btn,
                  self.handset_list):
            try:
                w.Enable(gates.handset)
            except Exception:
                pass
        # Flash gate (dry run, diagnostics and version read are Tools menu
        # items, gated in _apply_menu_state).
        self.flash_btn.Enable(gates.flash)

        self._update_steps()
        self._apply_menu_state()

    # ------------------------------------------------------------------
    # Font controls (theme has a Mocha/Latte toggle in the status bar)
    # ------------------------------------------------------------------

    def _set_font_size(self, size):
        """Apply a body point size (and the font choice) to every widget.

        Roles set on widgets (``_fw_font_role``: heading/title/bold/mono/
        small) keep their relative sizes; dialogs get the same treatment via
        gui_themes.apply_theme_to_dialog."""
        self.font_size = size
        self.log._fw_mono = True
        apply_fonts(self.panel, self)
        self._size_hint_boxes()
        self._relayout_steps()
        self.panel.Refresh()

    # ------------------------------------------------------------------
    # Preferences: text size, font, appearance, language, updates
    # ------------------------------------------------------------------

    def _menu_handlers(self):
        return {
            "open_file": lambda: self.on_browse(None),
            "preferences": self.on_preferences,
            "quit": self.Close,
            "text_scale": self.set_text_scale,
            "larger": lambda: self._step_text_scale(+1),
            "smaller": lambda: self._step_text_scale(-1),
            "reset_size": lambda: self.set_text_scale(100),
            "appearance": self.set_appearance,
            "language": self._open_language_dialog,
            "details": self.toggle_details,
            "dry_run": lambda: self.on_dry_run(None),
            "diagnostics": lambda: self.on_diag(None),
            "read_version": lambda: self.on_read_version(None),
            "enter_version": self.on_enter_version,
            "rollback": lambda: self.on_rollback(None),
            "usage": lambda: self.on_usage_guide(None),
            "check_updates": self.on_check_updates_now,
            "about": lambda: self.on_about(None),
        }

    def _apply_menu_state(self):
        """Menu checks (text size, appearance, details) and gating."""
        bar = getattr(self, "menu_bar", None)
        if bar is None:
            return
        bar.check_scale(self.text_scale)
        bar.check_appearance(self.appearance)
        bar.set_details_checked(self.details_shown())
        try:
            gates = compute_menu_gates(
                firmware_ready=self._firmware_ready(),
                port_ticked=bool(self._selected_handset_indices()),
                radio_resolved=self._get_selected_radio() is not None,
                busy=self._busy)
        except Exception:
            return
        bar.apply_gates(gates)

    def set_text_scale(self, scale):
        self.text_scale = normalize_text_scale(scale)
        try:
            fm.set_ui_pref("text_scale", self.text_scale)
        except Exception:
            pass
        self._set_font_size(text_points(self.text_scale))
        self.status_bar_panel.refresh_line()
        self._apply_menu_state()
        self._fit_min_size()
        self._update_body_orientation()

    def _step_text_scale(self, direction):
        idx = TEXT_SCALES.index(self.text_scale)
        idx = max(0, min(len(TEXT_SCALES) - 1, idx + direction))
        self.set_text_scale(TEXT_SCALES[idx])

    def set_font_family(self, family):
        self.font_family = family if family in ("sans", "serif", "dyslexic") \
            else "sans"
        try:
            fm.set_ui_pref("font_family", self.font_family)
        except Exception:
            pass
        self._set_font_size(self.font_size)

    def set_appearance(self, appearance):
        self.appearance = normalize_appearance(appearance)
        try:
            fm.set_ui_pref("appearance", self.appearance)
        except Exception:
            pass
        self.apply_current_theme()
        self._apply_menu_state()

    def apply_current_theme(self):
        apply_theme(self, resolve_theme(self.appearance, detect_os_dark()))
        self._set_font_size(self.font_size)

    def _on_sys_colour_changed(self, event):
        event.Skip()
        if self.appearance == "system":
            wx.CallAfter(self.apply_current_theme)

    def details_shown(self):
        return bool(fm.get_ui_pref("details_shown"))

    def toggle_details(self):
        self.show_details(not self.details_shown())

    def show_details(self, shown):
        try:
            fm.set_ui_pref("details_shown", bool(shown))
        except Exception:
            pass
        self._layout_details(bool(shown))
        self._apply_menu_state()

    def _layout_details(self, shown):
        """Show or hide the Details card; the steps take the full width."""
        card = getattr(self, "details_card", None)
        if card is None:
            return
        card.Show(shown)
        pad = self.FromDIP(8)
        item = self._body_sizer.GetItem(self.steps_scroller)
        if item is not None:
            item.SetFlag(wx.EXPAND | wx.LEFT | wx.TOP |
                         (0 if shown else wx.RIGHT))
            item.SetBorder(pad)
        self.panel.Layout()
        if not shown and self.FindFocus() is None:
            self.steps_scroller.SetFocus()

    def _on_body_size(self, event):
        event.Skip()
        self._update_body_orientation()

    def _update_body_orientation(self):
        """Stack Details under the steps when the panel is too narrow."""
        width = self.panel.GetClientSize().width
        needed = self.FromDIP(int(470 * self.text_scale / 100.0) + 330)
        orient = wx.VERTICAL if width < needed else wx.HORIZONTAL
        body = self._body_sizer
        if body.GetOrientation() == orient:
            return
        body.SetOrientation(orient)
        pad = self.FromDIP(8)
        scroller = body.GetItem(self.steps_scroller)
        details = body.GetItem(self.details_card)
        if orient == wx.VERTICAL:
            scroller.SetFlag(wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP)
            details.SetFlag(wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP)
            details.SetProportion(1)
        else:
            details.SetProportion(2)
            scroller.SetFlag(wx.EXPAND | wx.LEFT | wx.TOP |
                             (0 if self.details_card.IsShown() else wx.RIGHT))
            details.SetFlag(wx.EXPAND | wx.RIGHT | wx.TOP)
        scroller.SetBorder(pad)
        details.SetBorder(pad)
        wx.CallAfter(self.panel.Layout)

    def copy_log(self):
        """Details > Copy: put the whole log on the clipboard."""
        if wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(self.log.GetValue()))
            finally:
                wx.TheClipboard.Close()

    def _fit_min_size(self):
        """Keep the minimum window size usable at the current text size."""
        base = self.FromDIP(wx.Size(760, 520))
        grow = (self.text_scale - 100) / 100.0
        self.SetMinSize(wx.Size(int(base.width * (1 + 0.35 * grow)),
                                int(base.height * (1 + 0.25 * grow))))

    def on_preferences(self):
        result = show_preferences_dialog(self)
        if result:
            self.apply_preferences(result)

    def apply_preferences(self, result):
        """Apply and persist a gui_preferences.preferences_result dict."""
        import updater
        if result["font_family"] != self.font_family:
            self.font_family = result["font_family"]
            try:
                fm.set_ui_pref("font_family", self.font_family)
            except Exception:
                pass
        if result["appearance"] != self.appearance:
            self.set_appearance(result["appearance"])
        self.set_text_scale(result["text_scale"])
        try:
            if result["auto_update"] != updater.auto_update_enabled():
                updater.set_auto_update(result["auto_update"])
        except Exception:
            pass
        if result["language"] != i18n.current_code():
            self._switch_language(result["language"])

    def on_enter_version(self):
        """Tools > Enter the version on my radio: the manual version entry
        (the same dialog the flash flow uses when no version is known)."""
        if self._busy:
            return
        radio = self._get_selected_radio()
        if not radio:
            return
        radio_name = radio.get("name", t("fallback.radio_name"))
        got = self.flash.ask_installed_version(
            radio, radio_name, fm.get_user_version(radio["id"]) or "")
        if got:
            self.log_msg(t("log.version_saved").format(
                version=got.version, radio=radio_name))
            self._refresh_installed_line()

    def _refresh_installed_line(self):
        """Hook for the step-1 installed-version line (stage 2)."""
        pass

    def on_check_updates_now(self):
        """Help > Check for updates now: run the manual check and report."""
        from gui_dialogs import update_status_text

        def done(result):
            try:
                wx.MessageBox(update_status_text(result), t("app.title"),
                              wx.OK | wx.ICON_INFORMATION, self)
            except RuntimeError:
                pass
        self.download.check_update_now(on_result=done)

    # ------------------------------------------------------------------
    # Hint state machine
    # ------------------------------------------------------------------

    # Set of hint state IDs. The (title, body) strings are resolved dynamically
    # from the active translation catalog by _get_hint_copy(); keeping this as a
    # set rather than a dict-of-strings means language changes are picked up
    # without rebuilding any structures.
    # Source of truth lives in gui_workflow so the pure logic and its tests
    # share one definition.
    HINT_STATES = WORKFLOW_HINT_STATES

    def _get_hint_copy(self, state):
        # Delegates to HintPresenter; kept as a same-named thin wrapper.
        return self.hints.get_hint_copy(state)

    # States during which it's useful to also show the per-radio info
    # (bootloader keys, connector type, notes from radios.json). Defined in
    # gui_workflow alongside the state machine that produces these keys.
    _RADIO_INFO_STATES = RADIO_INFO_STATES

    def _format_radio_info(self):
        # Delegates to HintPresenter; the pure string-building lives in
        # gui_hints.format_radio_info / format_variant_prompt.
        return self.hints.radio_info()

    def _clear_variant_panel(self):
        """Empty and hide the variant walkthrough controls."""
        panel = getattr(self, "_variant_panel", None)
        if panel is None:
            return
        panel.DestroyChildren()
        panel.GetSizer().Clear()
        if panel.IsShown():
            panel.Hide()
            panel.GetParent().Layout()

    def _render_variant_options(self, group_id, group):
        """(Re)build the variant walkthrough in the Firmware column: the
        translated identification question and steps, one radio button per
        member (translated variant_label), an "I'm not sure" option, and a
        firmware_page confirm link when unsure. Choosing an option resolves
        (or unresolves) the group and re-runs _update_radio_info.

        Idempotent and translation-aware: retranslate_ui re-invokes it (via
        _update_radio_info) so a language switch rebuilds every label.
        """
        panel = self._variant_panel
        panel.DestroyChildren()
        sizer = panel.GetSizer()
        sizer.Clear()

        current = self._variant_choice.get(group_id)
        label_by_id = {o.get("radio_id"): o.get("label", "")
                       for o in group.get("options", [])}

        # Question + steps in a borderless read-only TextCtrl: word-wraps at
        # any column width and compresses (scrolls) when the window is small,
        # so the answer buttons below are never pushed out of view — they are
        # the actionable part. The name line is omitted; the picker above
        # already shows it.
        prompt = format_variant_prompt(group_id, group, include_name=False)
        prompt_text = wx.TextCtrl(
            panel, value=prompt,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_BESTWRAP |
            wx.BORDER_NONE)
        try:
            prompt_text.SetCanFocus(False)  # no GTK focus ring on click
        except Exception:
            pass
        sizer.Add(prompt_text, 1, wx.EXPAND | wx.BOTTOM, 6)

        # Hidden group anchor: GTK force-selects the first button of a radio
        # group, which made the unanswered state *look* like the first variant
        # was chosen while Download stayed locked. The hidden anchor absorbs
        # "no answer yet" so no visible option shows selected until the user
        # actually picks one.
        anchor = wx.RadioButton(panel, style=wx.RB_GROUP)
        anchor.Hide()
        anchor.SetValue(True)

        for radio_id in dl.variant_members(group_id):
            label = t_radio_field(radio_id, "variant_label",
                                  label_by_id.get(radio_id, radio_id))
            rb = wx.RadioButton(panel, label=label)
            rb.SetValue(current == radio_id)
            rb.Bind(wx.EVT_RADIOBUTTON,
                    lambda e, rid=radio_id: self._on_variant_chosen(group_id, rid))
            sizer.Add(rb, 0, wx.BOTTOM, 4)

        rb_unsure = wx.RadioButton(panel, label=t("info.variant_not_sure"))
        rb_unsure.SetValue(current == self.VARIANT_UNSURE)
        rb_unsure.Bind(
            wx.EVT_RADIOBUTTON,
            lambda e: self._on_variant_chosen(group_id, self.VARIANT_UNSURE))
        sizer.Add(rb_unsure, 0, wx.BOTTOM, 4)

        # When the user says "I'm not sure", surface the vendor page so they can
        # confirm their hardware before risking a wrong-variant flash.
        if current == self.VARIANT_UNSURE:
            page = group.get("firmware_page")
            if page:
                link = wx.adv.HyperlinkCtrl(
                    panel, wx.ID_ANY, t("info.variant_confirm_link"), page)
                sizer.Add(link, 0, wx.TOP, 2)

        # Match the surrounding theme (children built after apply_theme ran).
        palette = self.current_theme_palette or LIGHT_TOKENS
        for w in _theme_walk(panel):
            _theme_style_widget(w, palette)
        apply_fonts(panel, self)

        panel.Show()
        panel.GetParent().Layout()

    def _on_variant_chosen(self, group_id, choice):
        """Record a variant answer and refresh the panel + Download gating."""
        self._variant_choice[group_id] = choice
        self._terminal_state = None
        self.download.sync_file_to_radio()
        self._update_radio_info()
        self._update_workflow_gating()

    def _set_hint(self, state):
        # Delegates to HintPresenter; kept as a same-named thin wrapper so
        # worker wx.CallAfter chains, retranslate_ui and HandsetController keep
        # calling frame._set_hint unchanged. Busy transitions arrive here, so
        # the step cards are refreshed too.
        self.hints.set_hint(state)
        self._update_steps()

    # ------------------------------------------------------------------
    # The three steps (state machine in gui_workflow.compute_step_state)
    # ------------------------------------------------------------------

    def reopen_step(self, step):
        """"Change" on a finished step (or "Continue" with None)."""
        self._reopen_step = step
        self._update_steps()
        card = self.step_cards.get(step or self._last_active_step)
        if card is not None:
            # Keyboard focus moves to the first control of the opened step.
            for child in card.body.GetChildren():
                if child.IsShown() and child.IsEnabled() and child.AcceptsFocus():
                    child.SetFocus()
                    break

    def _step_summary(self, step):
        """One/two-line summary shown on a finished step."""
        if step == 1:
            radio = self._get_selected_radio()
            name = radio_display_name(radio.get("name", ""),
                                      radio.get("manufacturer", "")) if radio else ""
            parts = [t("step.radio.summary").format(
                radio=name, file=os.path.basename(self.file_path.GetValue()))]
            installed = self._installed_text()
            if installed:
                parts.append(installed)
            return "\n".join(parts)
        if step == 2:
            devices = [os.path.basename(d) or d
                       for d in self._selected_handset_devices()]
            return t("step.connect.summary").format(
                count=len(devices), ports=", ".join(devices))
        return ""

    def _installed_text(self):
        radio = self._get_selected_radio()
        if not radio:
            return ""
        try:
            installed = self.flash.known_installed(radio)
        except Exception:
            installed = None
        if installed is None:
            return t("step.radio.installed_unknown")
        return t("step.radio.installed").format(
            version=installed.version, source=self.flash.source_label(installed))

    def _refresh_installed_line(self):
        try:
            self.step_radio.installed.set_text(self._installed_text())
            self.step_radio.installed.Show(bool(self._get_selected_radio()))
        except Exception:
            pass

    def _bootloader_steps(self):
        """Step 2's numbered instructions for the selected radio."""
        from gui_hints import format_bootloader_steps
        return format_bootloader_steps(self._get_selected_radio())

    def _update_steps(self):
        """Expand/collapse the step cards for the current state; probe the
        ports when step 2 opens (after the user can see its instructions)."""
        cards = getattr(self, "step_cards", None)
        if not cards or self._closing:
            return
        from gui_workflow import compute_step_state
        state = compute_step_state(
            radio_resolved=self._get_selected_radio() is not None,
            firmware_ready=self._firmware_ready(),
            handset_ready=self._handset_ready(),
            busy=self._busy, busy_state=getattr(self, "_busy_state", None),
            terminal_state=self._terminal_state, reopen=self._reopen_step)
        if self._reopen_step is not None and state.active != self._reopen_step:
            self._reopen_step = None
        self.Freeze()
        try:
            for number, card in cards.items():
                if number == state.active:
                    mode = "active"
                elif number in state.finished:
                    mode = "done"
                else:
                    mode = "later"
                card.set_mode(mode, self._step_summary(number) if mode == "done" else "")
                if hasattr(card, "continue_btn"):
                    card.continue_btn.Show(mode == "active" and number in state.finished
                                           and not self._busy)
            self.step_connect.instructions.set_text(self._bootloader_steps())
            flashing = self._busy and getattr(self, "_busy_state", None) == "flashing"
            self.step_flash.notice.Show(flashing)
            # The active step's main action is the window's default button
            # (Enter, and the native default-button look).
            primary = {2: self.step_connect.refresh_btn,
                       3: self.step_flash.flash_btn}.get(state.active)
            if primary is not None and primary.IsEnabled():
                primary.SetDefault()
            self._refresh_installed_line()
        finally:
            self.Thaw()
        self._relayout_steps()
        opened = state.active != self._last_active_step
        self._last_active_step = state.active
        if opened and state.active == 2 and not self._busy:
            # First touch of the serial ports happens only now: step 2 shows
            # the bootloader instructions and says the radio must be in
            # bootloader mode. "Check for radio" probes again.
            self._refresh_handset_ports(probe=True)
            self.steps_scroller.Scroll(0, 0)
        if opened:
            wx.CallAfter(self._scroll_to_active)

    def _scroll_to_active(self):
        """Bring the active step's top into view in the step column."""
        try:
            sc = self.steps_scroller
            card = self.step_cards[self._last_active_step]
            _x, unit = sc.GetScrollPixelsPerUnit()
            if not unit:
                return
            top = sc.CalcUnscrolledPosition(card.GetPosition()).y
            view_top = sc.GetViewStart()[1] * unit
            view_h = sc.GetClientSize().height
            if top < view_top or top + min(card.GetSize().height, view_h) > view_top + view_h:
                sc.Scroll(-1, max(0, top // unit))
        except Exception:
            pass

    def _relayout_steps(self):
        try:
            for card in self.step_cards.values():
                card.rewrap()
                card.Layout()
            self.steps_scroller.Layout()
            self.steps_scroller.FitInside()
            self.panel.Layout()
            self.step_connect.sync_columns()
        except (AttributeError, RuntimeError):
            pass

    def _size_hint_boxes(self):
        """Guidance boxes show about five lines at the current text size."""
        for ctrl in getattr(self, "hint_targets", {}).values():
            line = ctrl.GetCharHeight()
            ctrl.SetMinSize(wx.Size(-1, int(line * 5.5)))

    def _on_progress_value(self, value):
        """Progress label: what is happening, block N of M, percent as text."""
        from gui_workflow import progress_text_parts
        state = getattr(self, "_busy_state", None) if self._busy else None
        if state == "flashing" and self._flash_total_blocks is None:
            try:
                size = os.path.getsize(self.file_path.GetValue())
                self._flash_total_blocks = max(1, -(-size // 1024))
            except OSError:
                self._flash_total_blocks = 0
        if state != "flashing":
            self._flash_total_blocks = None
        block, total, pct = progress_text_parts(value, self._flash_total_blocks
                                                if state == "flashing" else None)
        if state == "flashing" and block is not None:
            text = t("step.flash.progress_block").format(block=block, total=total)
        elif state in ("downloading", "dryrun", "diagnostics"):
            text = t("step.flash.progress_" + state)
        elif pct >= 100:
            text = t("step.flash.progress_done")
        else:
            text = t("step.flash.progress_idle")
        flash = self.step_flash
        flash.progress_label.SetLabel(text)
        flash.progress_pct.SetLabel(t("step.flash.percent").format(pct=pct)
                                    if (self._busy or pct) else "")
        flash.body.Layout()

    def _compute_hint_state(self):
        # Delegates to HintPresenter (pure decision logic in gui_workflow).
        return self.hints.compute_hint_state()

    def _on_state_change(self, event):
        # Delegates to HintPresenter.
        self.hints.on_state_change(event)

    # ------------------------------------------------------------------
    # Menu / status bar action handlers (preserved)
    # ------------------------------------------------------------------

    def on_usage_guide(self, event):
        guide_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "USAGE.md")
        # Inside a Flatpak the bundled guide lives in the sandbox's private
        # /tmp, which the host browser cannot open; use the web copy instead.
        in_flatpak = bool(os.environ.get("FLATPAK_ID")) or os.path.exists("/.flatpak-info")
        if os.path.exists(guide_path) and not in_flatpak:
            # Path.as_uri() produces a valid file:// URI on every platform
            # (Windows needs file:///C:/… with forward slashes; naive string
            # concatenation yields file://C:\… which won't open).
            import pathlib
            wx.LaunchDefaultBrowser(pathlib.Path(guide_path).as_uri())
        else:
            wx.LaunchDefaultBrowser("https://github.com/FlintWave/flintwave-kdh-flasher/blob/master/USAGE.md")

    def on_github(self, event):
        wx.LaunchDefaultBrowser("https://github.com/FlintWave/flintwave-kdh-flasher")

    def on_about(self, event):
        show_about_dialog(self)

    def _on_restart_to_update(self):
        """Handle the 'Restart to Update' status-bar click."""
        if self._busy:
            wx.MessageBox(
                t("statusbar.update_busy_warning"),
                t("app.title"), wx.OK | wx.ICON_INFORMATION)
            return
        self.download._do_restart()

    def _on_close(self, event):
        # Closing mid-flash kills the worker and can leave the radio without
        # a bootable image: refuse while a flash runs (when the close can be
        # vetoed) and say why.
        if should_veto_close(self._busy, getattr(self, "_busy_state", None),
                             event.CanVeto()):
            event.Veto()
            wx.MessageBox(t("safety.close_while_flashing_body"),
                          t("safety.close_while_flashing_title"),
                          wx.OK | wx.ICON_WARNING, self)
            return
        # Signal the daemon background loops (port poll, update check) to stop
        # touching the frame, then let the default close proceed.
        self._closing = True
        event.Skip()

    # ------------------------------------------------------------------
    # Background tasks — behavior in DownloadController (gui_download).
    # These thin wrappers keep the __init__ daemon-thread targets and the
    # wx.CallAfter update-notification chain calling the same names.
    # ------------------------------------------------------------------

    def _fetch_manifest(self):
        self.download.fetch_manifest()

    def _check_update(self):
        self.download.check_update()

    def _notify_update(self, local_info, remote_info):
        self.download.notify_update(local_info, remote_info)

    def _show_update_link(self):
        self.download.show_update_link()

    def _radio_rows(self):
        """Ordered dropdown rows, one per line the combo shows (excluding the
        placeholder). Each row is a dict:
            {"kind": "radio", "radio": <radio dict>}          — ungrouped radio
            {"kind": "group", "group_id": <id>, "group": <group dict>}

        Members of a hardware-variant group collapse into a single family row
        at the position of the group's first member; ungrouped radios map 1:1.
        Shared by the dropdown builder, the placeholder-refresh, and
        _get_selected_radio so the row↔index mapping lives in one place.
        """
        groups = dl.load_variant_groups()
        rows = []
        seen = set()
        for r in self.radios:
            gid = r.get("variant_group")
            if gid and gid in groups:
                if gid in seen:
                    continue
                seen.add(gid)
                rows.append({"kind": "group", "group_id": gid,
                             "group": groups[gid]})
            else:
                rows.append({"kind": "radio", "radio": r})
        return rows

    def _radio_row_label(self, row):
        """Display label for one dropdown row (family name for a group,
        deduped manufacturer+model for a radio)."""
        if row["kind"] == "group":
            gid = row["group_id"]
            grp = row["group"]
            name = t_variant_field(gid, "name", grp.get("name", gid))
            return radio_display_name(name, grp.get("manufacturer", ""))
        r = row["radio"]
        return radio_display_name(r.get("name", ""), r.get("manufacturer", ""))

    def radio_dropdown_labels(self):
        """Combo choices including the placeholder at index 0."""
        return [self.RADIO_PLACEHOLDER] + [
            self._radio_row_label(row) for row in self._radio_rows()]

    def _selected_row(self):
        """The _radio_rows() entry for the current combo selection, or None
        for the placeholder / out-of-range."""
        idx = self.radio_combo.GetSelection()
        if idx < 1:
            return None
        rows = self._radio_rows()
        if (idx - 1) >= len(rows):
            return None
        return rows[idx - 1]

    def _get_selected_group(self):
        """Return (group_id, group_dict) when a variant-group family row is
        selected — resolved or not — else None. Lets the info panel render the
        walkthrough and gate Download."""
        row = self._selected_row()
        if row and row["kind"] == "group":
            return row["group_id"], row["group"]
        return None

    def _get_selected_radio(self):
        # Combo entry 0 is the "— Select your radio —" placeholder. For a plain
        # radio row we return its dict. For a variant-group family row we return
        # the concrete member ONLY once the user has resolved the variant; an
        # unanswered group or "I'm not sure" returns None (Download stays gated,
        # the app never guesses a variant).
        row = self._selected_row()
        if row is None:
            return None
        if row["kind"] == "radio":
            return row["radio"]
        gid = row["group_id"]
        choice = self._variant_choice.get(gid)
        if choice and choice != self.VARIANT_UNSURE:
            return dl.resolve_variant(gid, choice)
        return None

    def _driver_for(self, radio):
        # Return the protocol driver module that probes/flashes this radio.
        # Both modules expose the same interface: probe_port, flash_to_port,
        # validate_firmware, MAX_FIRMWARE_BYTES. Default is "kdh" for any
        # radio without an explicit `protocol` field (backward compatible).
        proto = (radio or {}).get("protocol", "kdh")
        return fw_btf if proto == "btf" else fw

    # --- Firmware discovery + download worker + updater: behavior delegated to
    # DownloadController (gui_download). These thin wrappers keep the existing
    # call sites (gui_columns bindings, hint presenter, flash workers,
    # retranslate_ui, __init__) calling the same names while the logic lives in
    # the controller. `manifest` is a property shim over the controller, exactly
    # as `_handset_ports` shims `handset.ports`.

    @property
    def manifest(self):
        return self.download.manifest

    def _get_firmware_url_and_version(self, radio):
        return self.download.get_firmware_url_and_version(radio)

    def _update_radio_info(self):
        self.download.update_radio_info()

    def on_radio_changed(self, event):
        self.download.on_radio_changed(event)

    def on_download(self, event):
        self.download.on_download(event)

    def _download_thread(self, radio, url=None, expected_sha256=None):
        self.download.download_thread(radio, url, expected_sha256)

    def on_browse(self, event):
        self.download.on_browse(event)

    def on_rollback(self, event):
        self.download.on_rollback(event)

    # ------------------------------------------------------------------
    # Serial operation workers — behavior in FlashController (gui_flash).
    # These thin wrappers keep the gui_columns button bindings (on_flash /
    # on_dry_run / on_diag), the DownloadController plumbing calls (log_msg /
    # set_progress / set_buttons) and the internal thread targets calling the
    # same names while the logic lives in the controller.
    # ------------------------------------------------------------------

    def log_msg(self, msg):
        self.flash.log_msg(msg)

    def set_progress(self, pct):
        self.flash.set_progress(pct)

    def set_buttons(self, enabled):
        self.flash.set_buttons(enabled)

    def on_flash(self, event):
        self.flash.on_flash(event)

    def _batch_flash_thread(self, job):
        self.flash.batch_flash_thread(job)

    def _prompt_continue_batch(self, port, err):
        return self.flash.prompt_continue_batch(port, err)

    def _flash_thread(self, job):
        self.flash.flash_thread(job)

    def _flash_thread_btf(self, port, firmware_path, handset_idx, radio):
        self.flash.flash_thread_btf(port, firmware_path, handset_idx, radio)

    # _is_permission_denied and _log_dialout_hint stay on the frame: they are
    # shared serial-error helpers HandsetController's probe thread also calls
    # (frame._log_dialout_hint), so moving them would only add a reverse
    # dependency for no benefit.
    def _is_permission_denied(self, exc):
        """True if the exception looks like a serial-port EACCES (Linux dialout)."""
        if isinstance(exc, PermissionError):
            return True
        msg = str(exc)
        return "[Errno 13]" in msg or "Permission denied" in msg

    def _log_dialout_hint(self, port, result=None):
        """Surface a friendly explanation when a serial port is denied.

        Uses the detected owning group and system-specific commands (image-based
        Fedora needs the group copied into /etc/group first).
        """
        if result is None:
            result = serial_perms.check([port] if port else None)
        group = result.group
        self.log_msg("")
        self.log_msg(t("log.dialout_intro"))
        if result.state == serial_perms.NEEDS_RELOGIN:
            self.log_msg(t("log.dialout_member_pending").format(group=group))
        else:
            self.log_msg(t("log.dialout_user").format(port=port, group=group))
            if result.needs_copy:
                self.log_msg(t("log.dialout_image_note").format(group=group))
            if result.flatpak:
                self.log_msg(t("log.dialout_terminal_note"))
            self.log_msg(t("log.dialout_fix_intro"))
            for cmd in result.commands:
                self.log_msg("  " + cmd)
        self.log_msg(t("log.dialout_relogin"))

    def _check_serial_permissions(self, devices=None):
        """Proactive permission check; one dialog per session, never blocking."""
        if self._perm_dialog_shown or self._closing:
            return
        try:
            result = serial_perms.check(devices)
            if not result.needs_action:
                return
            self._perm_dialog_shown = True
            self._log_dialout_hint(result.device, result)
            show_serial_permission_dialog(self, result)
        except Exception:
            # A failed advisory check must never disturb the app.
            pass

    def _offer_test_report(self, radio_name, firmware_path, success, error_msg,
                           radio_id=None, file_version=None):
        self.flash.offer_test_report(radio_name, firmware_path, success,
                                     error_msg, radio_id, file_version)

    def _offer_firmware_cleanup(self, firmware_path):
        self.flash.offer_firmware_cleanup(firmware_path)

    def on_dry_run(self, event):
        self.flash.on_dry_run(event)

    def _dryrun_thread(self, job):
        self.flash.dryrun_thread(job)

    def on_diag(self, event):
        self.flash.on_diag(event)

    def on_read_version(self, event):
        self.flash.on_read_version(event)

    def _diag_thread(self, job):
        self.flash.diag_thread(job)


def detect_os_dark():
    """True when the OS uses a dark colour scheme.

    wx.SystemSettings.GetAppearance() covers GTK, macOS and Windows; any
    error (older wxPython) reads as light."""
    try:
        return bool(wx.SystemSettings.GetAppearance().IsDark())
    except Exception:
        try:
            return bool(wx.SystemSettings.GetAppearance()
                        .IsUsingDarkBackground())
        except Exception:
            return False


def main():
    app = wx.App()
    frame = FlasherFrame()
    frame.Show()
    wx.CallAfter(frame._check_serial_permissions)
    # Theme and the persisted text size / font apply to every widget.
    frame.apply_current_theme()
    frame._fit_min_size()
    app.MainLoop()


if __name__ == "__main__":
    main()
