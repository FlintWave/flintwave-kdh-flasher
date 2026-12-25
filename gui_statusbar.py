#!/usr/bin/env python3
"""
Status line at the bottom of the main window.

Since the interface redesign (openspec/changes/interface-redesign) it is a
plain line of text (version, language, text size) plus the update notice.
Text size, appearance, language, the usage guide and About moved to the menu
bar and the Preferences dialog, where they are reachable by keyboard.
``DownloadController`` drives the update widgets (``update_progress``,
``update_link``, ``restart_btn``) exactly as before.

The ``wx`` import is guarded so the module and the pure
``status_line_text`` helper stay importable in a headless / pyserial-free test
environment; ``StatusBar`` itself is only defined when wx is present.
"""

try:
    import wx
    import wx.adv
except ImportError:
    wx = None

RELEASES_URL = "https://github.com/FlintWave/flintwave-kdh-flasher/releases/latest"


def status_line_text(version, language_label, text_scale, template):
    """The plain status line: version, language and text size.

    ``template`` is the translated "statusbar.line" string with {version},
    {language} and {scale} placeholders."""
    return template.format(version=version, language=language_label,
                           scale=text_scale)


if wx is not None:

    class StatusBar(wx.Panel):
        """Plain status line (version, language, text size) plus the update
        notice: progress text, an "Update available" link and a "Restart to
        update" button. The link and the button are real focusable controls;
        every other former status-bar action lives in the menus and the
        Preferences dialog."""

        def __init__(self, parent, frame):
            super().__init__(parent, name="status line")
            self._frame = frame
            self._fw_bg = "status_bg"
            self._build()

        def _build(self):
            frame = self._frame
            from i18n import t

            bar_sizer = wx.BoxSizer(wx.HORIZONTAL)
            self.line = wx.StaticText(self, label="")
            self.line._fw_fg = "muted"
            self.line._fw_font_role = "small"

            # Update progress text, shown while checking/downloading.
            self.update_progress = wx.StaticText(self, label="")
            self.update_progress._fw_font_role = "small"
            self.update_progress.Hide()

            # Shown by DownloadController.notify_update when a newer release
            # exists that this install cannot take automatically.
            self.update_link = wx.adv.HyperlinkCtrl(
                self, label=t("statusbar.update_available"), url=RELEASES_URL,
                style=wx.adv.HL_ALIGN_LEFT | wx.adv.HL_CONTEXTMENU)
            frame._tr_label(self.update_link, "statusbar.update_available")
            self.update_link._fw_font_role = "small"
            self.update_link.Hide()

            # Shown when a downloaded update waits for a restart.
            self.restart_btn = wx.Button(
                self, label=t("statusbar.restart_to_update"))
            frame._tr_label(self.restart_btn, "statusbar.restart_to_update")
            self.restart_btn.Bind(
                wx.EVT_BUTTON, lambda e: frame._on_restart_to_update())
            self.restart_btn.Hide()

            pad = self.FromDIP(12)
            bar_sizer.Add(self.line, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, pad)
            bar_sizer.Add(self.update_progress, 0,
                          wx.ALIGN_CENTER_VERTICAL | wx.LEFT, pad)
            bar_sizer.Add(self.update_link, 0,
                          wx.ALIGN_CENTER_VERTICAL | wx.LEFT, pad)
            bar_sizer.Add(self.restart_btn, 0, wx.ALIGN_CENTER_VERTICAL |
                          wx.LEFT | wx.TOP | wx.BOTTOM, self.FromDIP(4))
            bar_sizer.AddSpacer(pad)
            outer = wx.BoxSizer(wx.VERTICAL)
            outer.Add(bar_sizer, 1, wx.EXPAND | wx.TOP | wx.BOTTOM,
                      self.FromDIP(6))
            self.SetSizer(outer)
            frame._rtl_targets.append(self)
            self.refresh_line()

        def refresh_line(self):
            frame = self._frame
            from i18n import t
            from version import VERSION
            self.line.SetLabel(status_line_text(
                VERSION, frame._language_label(), frame.text_scale,
                t("statusbar.line")))
            self.Layout()

else:  # pragma: no cover - exercised only in wx-less test environments
    StatusBar = None
