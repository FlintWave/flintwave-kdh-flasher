#!/usr/bin/env python3
"""
The three workflow steps and the Details card.

Since the interface redesign (openspec/changes/interface-redesign) the main
window body is three numbered steps stacked on the left, each a
``gui_cards.RoundedCard``:

  1. Radio and firmware  (radio picker, variant question, Download, file +
     Browse, installed version, Install an older version)
  2. Connect the radio   (bootloader instructions as a numbered list, Check
     for radio, the port list with tick boxes, All / None)
  3. Flash               (Flash firmware…, the DO NOT INTERRUPT notice, the
     labelled progress area)

and a Details card (the log) on the right. As before, each component assigns
its widgets back onto the frame under the names the controllers use
(``frame.radio_combo``, ``frame.handset_list``, ``frame.progress`` …), so the
flash, download, handset and hint controllers keep their logic and only their
widget wiring changed.

The ``wx`` import is guarded so ``radio_display_name`` stays importable in a
headless test environment.
"""

try:
    import wx
except ImportError:
    wx = None


def radio_display_name(name, manufacturer):
    """Full radio label without double-stamping the manufacturer.

    If the model name already starts with the manufacturer (e.g.
    ``"BTECH BF-F8HP Pro"``), use it as-is; otherwise prefix the manufacturer
    (``"Baofeng" + "UV-25 Plus"`` → ``"Baofeng UV-25 Plus"``). Shared by the
    radio picker and the per-radio info so the rule lives in one place.
    """
    return name if name.startswith(manufacturer) else f"{manufacturer} {name}".strip()


if wx is not None:
    from gui_cards import RoundedCard, NumberBadge

    class WrapText(wx.StaticText):
        """StaticText that re-wraps its text to the width it is given."""

        def __init__(self, parent, text="", role=None, fg=None, name=None):
            super().__init__(parent, label="", name=name or "text")
            self._raw = ""
            self._wrap_width = 0
            if role:
                self._fw_font_role = role
            if fg:
                self._fw_fg = fg
            self.set_text(text)

        def set_text(self, text):
            self._raw = text or ""
            self._apply()

        def get_text(self):
            return self._raw

        def rewrap(self, width):
            width = max(40, int(width))
            if width != self._wrap_width:
                self._wrap_width = width
                self._apply()

        def SetFont(self, font):
            ok = super().SetFont(font)
            self._apply()
            return ok

        def _apply(self):
            self.SetLabel(self._raw)
            if self._wrap_width:
                self.Wrap(self._wrap_width)
            self.InvalidateBestSize()

    def _hint_ctrl(parent):
        """Read-only text for the step's guidance (the hint presenter writes
        rich text into it)."""
        ctrl = wx.TextCtrl(parent, style=wx.TE_MULTILINE | wx.TE_READONLY |
                           wx.TE_RICH2 | wx.TE_BESTWRAP | wx.BORDER_NONE,
                           name="guidance")
        return ctrl

    class StepCard(RoundedCard):
        """One numbered step: header (number, title, state in words, Change),
        a summary when finished, a description when not reached yet, and the
        body (``self.body``) when active."""

        def __init__(self, parent, frame, number, title_key, description_key):
            super().__init__(parent, name=f"step {number}")
            from i18n import t
            self._frame = frame
            self.number = number
            self.mode = None
            self._title_key = title_key
            self._description_key = description_key

            inner = wx.BoxSizer(wx.VERTICAL)
            header = wx.BoxSizer(wx.HORIZONTAL)
            self.badge = NumberBadge(self, number)
            self.badge._fw_font_role = "title"
            header.Add(self.badge, 0, wx.ALIGN_TOP | wx.RIGHT, self.FromDIP(12))
            titles = wx.BoxSizer(wx.VERTICAL)
            title_row = wx.BoxSizer(wx.HORIZONTAL)
            self.title = wx.StaticText(self, label=t(title_key))
            self.title._fw_font_role = "title"
            frame._tr_label(self.title, title_key)
            title_row.Add(self.title, 0, wx.ALIGN_CENTER_VERTICAL)
            self.state_text = wx.StaticText(self, label="")
            self.state_text._fw_fg = "success"
            title_row.Add(self.state_text, 0,
                          wx.ALIGN_CENTER_VERTICAL | wx.LEFT, self.FromDIP(6))
            titles.Add(title_row, 0)
            self.summary = WrapText(self, fg="muted")
            titles.Add(self.summary, 0, wx.TOP, self.FromDIP(2))
            self.description = WrapText(self, t(description_key), fg="muted")
            frame._i18n_widgets.append((self.description, "text", description_key))
            titles.Add(self.description, 0, wx.TOP, self.FromDIP(2))
            header.Add(titles, 1, wx.ALIGN_CENTER_VERTICAL)
            self.change_btn = wx.Button(self, label=t("step.change"))
            frame._tr_label(self.change_btn, "step.change")
            self.change_btn.Bind(wx.EVT_BUTTON,
                                 lambda e: frame.reopen_step(number))
            header.Add(self.change_btn, 0,
                       wx.ALIGN_CENTER_VERTICAL | wx.LEFT, self.FromDIP(12))
            inner.Add(header, 0, wx.EXPAND)

            self.body = wx.Panel(self, name=f"step {number} content")
            self.body._fw_bg = "card"
            self.body_sizer = wx.BoxSizer(wx.VERTICAL)
            self.body.SetSizer(self.body_sizer)
            inner.Add(self.body, 0, wx.EXPAND | wx.TOP, self.FromDIP(12))
            self.wrap(inner)
            self._wrap_labels = [self.summary, self.description]
            self.Bind(wx.EVT_SIZE, self._on_card_size)
            frame._rtl_targets.extend([self, self.body])

        def add_wrap(self, label):
            self._wrap_labels.append(label)
            return label

        def _on_card_size(self, event):
            event.Skip()
            self.rewrap()

        def rewrap(self):
            left, _top, right, _bottom = self.margins()
            width = self.GetClientSize().width - left - right
            if width <= 0:
                return
            badge = self.badge.GetSize().width + self.FromDIP(12)
            change = (self.change_btn.GetBestSize().width + self.FromDIP(12)
                      if self.change_btn.IsShown() else 0)
            for label in self._wrap_labels:
                in_header = label in (self.summary, self.description)
                label.rewrap(width - (badge + change if in_header else 0))

        def set_mode(self, mode, summary=""):
            """"active", "done" or "later"; ``summary`` for "done"."""
            from i18n import t
            self.mode = mode
            self.set_active(mode == "active")
            self.badge.set_state(mode)
            self.title._fw_font_role = "heading" if mode == "active" else "title"
            self.state_text.SetLabel(
                " · " + t("step.done") if mode == "done" else "")
            self.summary.set_text(summary)
            self.summary.Show(mode == "done" and bool(summary))
            self.description.Show(mode == "later")
            self.change_btn.Show(mode == "done")
            self.body.Show(mode == "active")
            self.rewrap()

    class RadioStep(StepCard):
        """Step 1: radio picker, variant question, Download, file + Browse,
        installed version, Install an older version."""

        def __init__(self, parent, frame):
            super().__init__(parent, frame, 1, "step.radio.title",
                             "step.radio.description")
            from i18n import t
            body, sizer = self.body, self.body_sizer
            gap = self.FromDIP(6)

            label = wx.StaticText(body, label=t("step.radio.radio_label"))
            label._fw_font_role = "bold"
            frame._tr_label(label, "step.radio.radio_label")
            sizer.Add(label, 0, wx.BOTTOM, gap)
            # First entry is a placeholder so the user actively picks a radio;
            # _get_selected_radio() treats index 0 as "no radio". Variant
            # groups collapse into one family row.
            frame.RADIO_PLACEHOLDER = t("radio.placeholder")
            self.radio_combo = wx.ComboBox(
                body, choices=frame.radio_dropdown_labels(),
                style=wx.CB_DROPDOWN | wx.CB_READONLY,
                name=t("step.radio.radio_label"))
            self.radio_combo.SetSelection(0)
            self.radio_combo.Bind(wx.EVT_COMBOBOX, frame.on_radio_changed)
            sizer.Add(self.radio_combo, 0, wx.EXPAND | wx.BOTTOM, gap * 2)

            # Hardware-variant question + answers (filled by
            # frame._render_variant_options; hidden for concrete radios).
            self.variant_box = wx.Panel(body, name="hardware version")
            self.variant_box._fw_bg = "card"
            self.variant_box.SetSizer(wx.BoxSizer(wx.VERTICAL))
            self.variant_box.Hide()
            sizer.Add(self.variant_box, 0, wx.EXPAND | wx.BOTTOM, gap * 2)

            self.download_btn = wx.Button(body, label=t("button.download_latest"))
            self.download_btn.Bind(wx.EVT_BUTTON, frame.on_download)
            # Label set by DownloadController.update_radio_info.
            sizer.Add(self.download_btn, 0, wx.BOTTOM, gap * 2)

            file_label = wx.StaticText(body, label=t("step.radio.file_label"))
            file_label._fw_font_role = "bold"
            frame._tr_label(file_label, "step.radio.file_label")
            sizer.Add(file_label, 0, wx.BOTTOM, gap)
            file_row = wx.BoxSizer(wx.HORIZONTAL)
            self.file_path = wx.TextCtrl(body, name=t("step.radio.file_label"))
            file_row.Add(self.file_path, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, gap)
            self.browse_btn = wx.Button(body, label=t("button.browse"))
            frame._tr_label(self.browse_btn, "button.browse")
            self.browse_btn.Bind(wx.EVT_BUTTON, frame.on_browse)
            file_row.Add(self.browse_btn, 0, wx.ALIGN_CENTER_VERTICAL)
            sizer.Add(file_row, 0, wx.EXPAND | wx.BOTTOM, gap * 2)

            self.installed = self.add_wrap(WrapText(body, fg="muted",
                                                    name="installed version"))
            sizer.Add(self.installed, 0, wx.EXPAND | wx.BOTTOM, gap)

            row = wx.BoxSizer(wx.HORIZONTAL)
            self.rollback_btn = wx.Button(body, label=t("button.rollback"))
            frame._tr_label(self.rollback_btn, "button.rollback")
            self.rollback_btn.Bind(wx.EVT_BUTTON, frame.on_rollback)
            row.Add(self.rollback_btn, 0, wx.RIGHT, gap)
            self.continue_btn = wx.Button(body, label=t("button.continue"))
            frame._tr_label(self.continue_btn, "button.continue")
            self.continue_btn.Bind(wx.EVT_BUTTON, lambda e: frame.reopen_step(None))
            self.continue_btn.Hide()
            row.Add(self.continue_btn, 0)
            sizer.Add(row, 0, wx.BOTTOM, gap * 2)

            self.hint = _hint_ctrl(body)
            sizer.Add(self.hint, 0, wx.EXPAND)

            frame.radio_combo = self.radio_combo
            frame.download_btn = self.download_btn
            frame.file_path = self.file_path
            frame.browse_btn = self.browse_btn
            frame.rollback_btn = self.rollback_btn
            frame._variant_panel = self.variant_box

    class PortListHeader(wx.Panel):
        """Visible header row for the port list (the native header is off
        so the header has readable colours in both themes)."""

        KEYS = ("handset.col_port", "handset.col_cable", "handset.col_status",
                "handset.col_percent")

        def __init__(self, parent, frame, listctrl):
            super().__init__(parent, name="port list header")
            from i18n import t
            self._fw_bg = "list_header_bg"
            self._list = listctrl
            self.labels = []
            sizer = wx.BoxSizer(wx.HORIZONTAL)
            for key in self.KEYS:
                label = wx.StaticText(self, label=t(key))
                label._fw_font_role = "bold"
                label._fw_fg = "list_header_ink"
                frame._tr_label(label, key)
                self.labels.append(label)
                sizer.Add(label, 0, wx.ALIGN_CENTER_VERTICAL | wx.TOP | wx.BOTTOM,
                          self.FromDIP(6))
            self.SetSizer(sizer)
            # Not in frame._rtl_targets: see sync().

        def sync(self, widths, first_offset):
            """Give each label its column's width. The list's columns are not
            mirrored for right-to-left languages (their text is right
            aligned instead), so the header stays left-to-right too and
            right-aligns its labels the same way."""
            import i18n
            rtl = i18n.is_rtl()
            try:
                self.SetLayoutDirection(wx.Layout_LeftToRight)
            except Exception:
                pass
            old = self.GetSizer()
            if old is not None:
                old.Clear(delete_windows=False)
            sizer = wx.BoxSizer(wx.HORIZONTAL)
            pad = self.FromDIP(6)
            for i, (label, width) in enumerate(zip(self.labels, widths)):
                slot = wx.BoxSizer(wx.HORIZONTAL)
                w = max(1, width + (first_offset if i == 0 else 0))
                slot.SetMinSize(wx.Size(w, -1))
                if rtl:
                    slot.AddStretchSpacer(1)
                    slot.Add(label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, pad)
                else:
                    slot.Add(label, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, pad)
                    slot.AddStretchSpacer(1)
                sizer.Add(slot, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, pad)
            self.SetSizer(sizer, deleteOld=True)
            self.Layout()

    class ConnectStep(StepCard):
        """Step 2: bootloader instructions, Check for radio, port list."""

        def __init__(self, parent, frame):
            super().__init__(parent, frame, 2, "step.connect.title",
                             "step.connect.description")
            from i18n import t
            body, sizer = self.body, self.body_sizer
            gap = self.FromDIP(6)

            self.instructions = self.add_wrap(WrapText(body, name="instructions"))
            sizer.Add(self.instructions, 0, wx.EXPAND | wx.BOTTOM, gap * 2)
            self.mode_notice = self.add_wrap(WrapText(
                body, t("step.connect.bootloader_notice"), role="bold"))
            frame._i18n_widgets.append(
                (self.mode_notice, "text", "step.connect.bootloader_notice"))
            sizer.Add(self.mode_notice, 0, wx.EXPAND | wx.BOTTOM, gap * 2)

            row = wx.BoxSizer(wx.HORIZONTAL)
            self.refresh_btn = wx.Button(body, label=t("step.connect.check"))
            self.refresh_btn._fw_font_role = "bold"
            frame._tr_label(self.refresh_btn, "step.connect.check")
            frame._tr_tooltip(self.refresh_btn, "tooltip.refresh")
            self.refresh_btn.Bind(
                wx.EVT_BUTTON, lambda e: frame._refresh_handset_ports(probe=True))
            row.Add(self.refresh_btn, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, gap * 2)
            self.handset_summary = wx.StaticText(
                body, label=t("handset.summary").format(selected=0, total=0))
            self.handset_summary._fw_fg = "muted"
            row.Add(self.handset_summary, 1, wx.ALIGN_CENTER_VERTICAL)
            sizer.Add(row, 0, wx.EXPAND | wx.BOTTOM, gap * 2)

            # Port list: one row per detected cable, a tick box per row,
            # status as text. A plain panel holds header + list so the pair
            # reads as one table.
            table = wx.Panel(body, name="ports")
            table._fw_bg = "card"
            tsizer = wx.BoxSizer(wx.VERTICAL)
            self.handset_list = wx.ListCtrl(
                table, style=wx.LC_REPORT | wx.LC_NO_HEADER | wx.BORDER_THEME,
                name=t("step.connect.ports_label"))
            checkboxes_supported = False
            try:
                self.handset_list.EnableCheckBoxes(True)
                checkboxes_supported = True
            except Exception:
                checkboxes_supported = False
            frame.handset_list = self.handset_list
            frame._handset_checkboxes_supported = checkboxes_supported
            frame._apply_handset_columns()
            self.header = PortListHeader(table, frame, self.handset_list)
            tsizer.Add(self.header, 0, wx.EXPAND)
            tsizer.Add(self.handset_list, 1, wx.EXPAND)
            table.SetSizer(tsizer)
            self.handset_list.SetMinSize(wx.Size(-1, self.FromDIP(96)))
            sizer.Add(table, 0, wx.EXPAND | wx.BOTTOM, gap)
            self.handset_list.Bind(wx.EVT_SIZE, self._on_list_size)

            if checkboxes_supported:
                self.handset_list.Bind(wx.EVT_LIST_ITEM_CHECKED,
                                       frame._on_handset_check_changed)
                self.handset_list.Bind(wx.EVT_LIST_ITEM_UNCHECKED,
                                       frame._on_handset_check_changed)
            else:
                self.handset_list.Bind(wx.EVT_LIST_ITEM_SELECTED,
                                       frame._on_handset_check_changed)
                self.handset_list.Bind(wx.EVT_LIST_ITEM_DESELECTED,
                                       frame._on_handset_check_changed)

            btn_row = wx.BoxSizer(wx.HORIZONTAL)
            self.select_all_btn = wx.Button(body, label=t("button.select_all"))
            frame._tr_label(self.select_all_btn, "button.select_all")
            frame._tr_tooltip(self.select_all_btn, "tooltip.select_all")
            self.select_all_btn.Bind(
                wx.EVT_BUTTON, lambda e: frame._set_all_handsets_checked(True))
            btn_row.Add(self.select_all_btn, 0, wx.RIGHT, gap)
            self.select_none_btn = wx.Button(body, label=t("button.select_none"))
            frame._tr_label(self.select_none_btn, "button.select_none")
            frame._tr_tooltip(self.select_none_btn, "tooltip.select_none")
            self.select_none_btn.Bind(
                wx.EVT_BUTTON, lambda e: frame._set_all_handsets_checked(False))
            btn_row.Add(self.select_none_btn, 0, wx.RIGHT, gap)
            self.continue_btn = wx.Button(body, label=t("button.continue"))
            frame._tr_label(self.continue_btn, "button.continue")
            self.continue_btn.Bind(wx.EVT_BUTTON, lambda e: frame.reopen_step(None))
            self.continue_btn.Hide()
            btn_row.Add(self.continue_btn, 0)
            sizer.Add(btn_row, 0, wx.BOTTOM, gap * 2)

            self.hint = _hint_ctrl(body)
            sizer.Add(self.hint, 0, wx.EXPAND)

            frame._rtl_targets.append(self.handset_list)
            frame.handset_summary = self.handset_summary
            frame.refresh_btn = self.refresh_btn
            frame.select_all_btn = self.select_all_btn
            frame.select_none_btn = self.select_none_btn

        def _on_list_size(self, event):
            event.Skip()
            wx.CallAfter(self.sync_columns)

        def sync_columns(self):
            """Share the list width out over the columns and line the header
            labels up with them."""
            try:
                lst = self.handset_list
                width = lst.GetClientSize().width
                if width <= 0 or lst.GetColumnCount() < 4:
                    return
                shares = (0.28, 0.27, 0.33, 0.12)
                widths = [int(width * s) for s in shares]
                widths[-1] = max(1, width - sum(widths[:-1]))
                for i, w in enumerate(widths):
                    if lst.GetColumnWidth(i) != w:
                        lst.SetColumnWidth(i, w)
                self.header.sync(widths, 0)
            except RuntimeError:
                pass

    class LabelledGauge(wx.Gauge):
        """wx.Gauge that tells the frame when its value changes, so the
        progress label ("block N of M", percent as text) follows it. The
        workers keep calling progress.SetValue as before."""

        def __init__(self, parent, on_change):
            super().__init__(parent, range=100, name="progress")
            self._on_change = on_change

        def SetValue(self, value):
            super().SetValue(value)
            try:
                self._on_change(value)
            except Exception:
                pass

    class FlashStep(StepCard):
        """Step 3: Flash firmware…, DO NOT INTERRUPT notice, progress."""

        def __init__(self, parent, frame):
            super().__init__(parent, frame, 3, "step.flash.title",
                             "step.flash.description")
            from i18n import t
            body, sizer = self.body, self.body_sizer
            gap = self.FromDIP(6)

            self.flash_btn = wx.Button(body, label=t("button.flash_firmware"))
            self.flash_btn._fw_font_role = "bold"
            frame._tr_label(self.flash_btn, "button.flash_firmware")
            self.flash_btn.Bind(wx.EVT_BUTTON, frame.on_flash)
            sizer.Add(self.flash_btn, 0, wx.BOTTOM, gap * 2)

            self.notice = RoundedCard(body, kind="warning", name="do not interrupt")
            ninner = wx.BoxSizer(wx.VERTICAL)
            self.notice_label = wx.StaticText(self.notice,
                                              label=t("step.flash.notice_label"))
            self.notice_label._fw_font_role = "bold"
            self.notice_label._fw_fg = "warning_label"
            frame._tr_label(self.notice_label, "step.flash.notice_label")
            ninner.Add(self.notice_label, 0, wx.BOTTOM, gap)
            self.notice_text = WrapText(self.notice, t("step.flash.notice_body"),
                                        fg="warning_ink")
            ninner.Add(self.notice_text, 0, wx.EXPAND)
            self.notice.wrap(ninner)
            self.notice.Hide()
            sizer.Add(self.notice, 0, wx.EXPAND | wx.BOTTOM, gap * 2)
            self.notice.Bind(wx.EVT_SIZE, self._on_notice_size)

            prow = wx.BoxSizer(wx.HORIZONTAL)
            self.progress_label = wx.StaticText(body, label=t("step.flash.progress_idle"))
            self.progress_label._fw_font_role = "bold"
            prow.Add(self.progress_label, 1, wx.ALIGN_CENTER_VERTICAL)
            self.progress_pct = wx.StaticText(body, label="")
            prow.Add(self.progress_pct, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, gap)
            sizer.Add(prow, 0, wx.EXPAND | wx.BOTTOM, gap)
            self.progress = LabelledGauge(body, frame._on_progress_value)
            sizer.Add(self.progress, 0, wx.EXPAND | wx.BOTTOM, gap * 2)

            self.hint = _hint_ctrl(body)
            sizer.Add(self.hint, 0, wx.EXPAND)

            frame.flash_btn = self.flash_btn
            frame.progress = self.progress

        def _on_notice_size(self, event):
            event.Skip()
            left, _t, right, _b = self.notice.margins()
            self.notice_text.rewrap(self.notice.GetClientSize().width - left - right)

    class DetailsCard(RoundedCard):
        """The log, with a header row (title, Copy, Hide) inside the card."""

        def __init__(self, parent, frame):
            super().__init__(parent, name="details")
            from i18n import t
            gap = self.FromDIP(6)
            inner = wx.BoxSizer(wx.VERTICAL)
            header = wx.BoxSizer(wx.HORIZONTAL)
            self.title = wx.StaticText(self, label=t("details.title"))
            self.title._fw_font_role = "title"
            frame._tr_label(self.title, "details.title")
            header.Add(self.title, 1, wx.ALIGN_CENTER_VERTICAL)
            self.copy_btn = wx.Button(self, label=t("details.copy"))
            frame._tr_label(self.copy_btn, "details.copy")
            self.copy_btn.Bind(wx.EVT_BUTTON, lambda e: frame.copy_log())
            header.Add(self.copy_btn, 0, wx.LEFT, gap)
            self.hide_btn = wx.Button(self, label=t("details.hide"))
            frame._tr_label(self.hide_btn, "details.hide")
            self.hide_btn.Bind(wx.EVT_BUTTON, lambda e: frame.show_details(False))
            header.Add(self.hide_btn, 0, wx.LEFT, gap)
            inner.Add(header, 0, wx.EXPAND | wx.BOTTOM, gap * 2)
            self.log = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY |
                                   wx.TE_BESTWRAP, name=t("details.title"))
            self.log._fw_mono = True
            self.log.SetMinSize(wx.Size(self.FromDIP(160), self.FromDIP(72)))
            inner.Add(self.log, 1, wx.EXPAND)
            self.wrap(inner)
            frame._rtl_targets.append(self)
            frame.log = self.log

    # Older names (the three columns before the redesign).
    FirmwareColumn = RadioStep
    HandsetColumn = ConnectStep
    FlashColumn = FlashStep

else:  # pragma: no cover - exercised only in wx-less test environments
    RadioStep = ConnectStep = FlashStep = DetailsCard = None
    FirmwareColumn = HandsetColumn = FlashColumn = None
