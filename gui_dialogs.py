"""
Dialog windows for FlintWave Flash.
About dialog and Test report dialog.

Port discovery and batch flash are now built into the main window's
Handset column; their old wizard dialogs (PortFinderDialog, BatchFlashDialog)
have been removed.
"""

import os
import platform
import urllib.parse

import wx
import wx.adv

from gui_themes import apply_theme_to_dialog
from i18n import t, is_rtl

# Base URL and label for the community test-report GitHub issue. The
# maintainer-side triage convention keys off this exact `test-report` label
# plus the `Radio:` line that build_report_body() emits as the body's first
# line (see openspec/changes/one-click-test-reports/design.md).
REPORT_ISSUE_URL = "https://github.com/FlintWave/flintwave-kdh-flasher/issues/new"
REPORT_LABEL = "test-report"

# The in-app log is truncated to its last N characters before it goes into the
# report body. Percent-encoding can expand each character up to ~3x (a newline
# becomes "%0A"), so this cap is chosen to keep the fully encoded issues/new URL
# comfortably under the ~8000-char practical browser/GitHub ceiling even for a
# worst-case log. TestReportURLs.test_url_length_budget guards this.
LOG_TRUNCATE_CHARS = 2000


def build_report_subject(radio_name, success):
    """Build the GitHub issue title for a flash report. No wx dependency."""
    status = (t("dialog.report.result_success") if success
              else t("dialog.report.result_failure"))
    return t("dialog.report.subject").format(radio=radio_name, status=status)


def build_report_body(radio_name, firmware_path, success, error_msg,
                      log_content=""):
    """Build the prefilled GitHub issue body for a flash report.

    Pure string construction with no wx dependency so it is unit-testable
    without a display. Includes, in order: radio name, firmware basename,
    result, OS name/release, Python version, the error message (on failure),
    an additional-notes placeholder, and (if a log was captured) the last
    LOG_TRUNCATE_CHARS characters of the in-app log under a log header.
    """
    status = (t("dialog.report.result_success") if success
              else t("dialog.report.result_failure"))
    fw_file = os.path.basename(firmware_path) if firmware_path else "unknown"

    report_body = (
        t("dialog.report.body_radio").format(radio=radio_name)
        + t("dialog.report.body_firmware").format(firmware=fw_file)
        + t("dialog.report.body_result").format(status=status)
        + t("dialog.report.body_os").format(
            os=f"{platform.system()} {platform.release()}")
        + t("dialog.report.body_python").format(python=platform.python_version())
    )
    if error_msg:
        report_body += t("dialog.report.body_error").format(error=error_msg)
    report_body += t("dialog.report.body_notes")
    if log_content:
        # Truncate log to last LOG_TRUNCATE_CHARS chars to keep URL manageable
        truncated = (log_content[-LOG_TRUNCATE_CHARS:]
                     if len(log_content) > LOG_TRUNCATE_CHARS else log_content)
        report_body += t("dialog.report.body_log_header") + truncated + "\n"
    return report_body


def build_report_url(title, body):
    """Build the full GitHub issues/new URL with title/body/labels prefilled.

    urlencode percent-escapes special characters (`<`, `>`, `"`, `&`, newlines,
    ...) so the returned URL never carries them raw. No wx dependency.
    """
    return REPORT_ISSUE_URL + "?" + urllib.parse.urlencode({
        "title": title,
        "body": body,
        "labels": REPORT_LABEL,
    })


def _apply_direction(window):
    """Mirror the dialog's layout direction with the active language."""
    try:
        window.SetLayoutDirection(
            wx.Layout_RightToLeft if is_rtl() else wx.Layout_LeftToRight
        )
    except Exception:
        pass


def show_about_dialog(frame):
    """Show the About dialog with version, links, and license."""
    VERSION = "26.12.2"

    dlg = wx.Dialog(frame, title=t("dialog.about.title"), size=(420, 440),
                    style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    dlg.SetMinSize((420, 440))
    dlg.SetMaxSize((420, 560))
    _apply_direction(dlg)

    notebook = wx.Notebook(dlg)
    _apply_direction(notebook)

    # About page
    about_panel = wx.Panel(notebook)
    about_sizer = wx.BoxSizer(wx.VERTICAL)
    about_sizer.AddSpacer(15)

    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_128.png")
    if os.path.exists(icon_path):
        img = wx.Image(icon_path).Rescale(64, 64, wx.IMAGE_QUALITY_HIGH)
        about_sizer.Add(wx.StaticBitmap(about_panel, bitmap=wx.Bitmap(img)),
                        0, wx.ALIGN_CENTER)
        about_sizer.AddSpacer(10)

    title = wx.StaticText(about_panel, label=t("app.title"))
    title.SetFont(wx.Font(14, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
    about_sizer.Add(title, 0, wx.ALIGN_CENTER)

    ver = wx.StaticText(about_panel,
                        label=t("dialog.about.version").format(version=VERSION))
    about_sizer.Add(ver, 0, wx.ALIGN_CENTER | wx.TOP, 5)
    about_sizer.AddSpacer(10)

    desc = wx.StaticText(about_panel,
        label=t("app.about_blurb"),
        style=wx.ALIGN_CENTRE_HORIZONTAL)
    about_sizer.Add(desc, 0, wx.ALIGN_CENTER)
    about_sizer.AddSpacer(15)

    copy_text = wx.StaticText(about_panel, label=t("app.copyright"))
    about_sizer.Add(copy_text, 0, wx.ALIGN_CENTER)
    about_sizer.AddSpacer(5)

    gh_link = wx.adv.HyperlinkCtrl(about_panel,
        label=t("dialog.about.github_link"),
        url="https://github.com/FlintWave/flintwave-kdh-flasher")
    about_sizer.Add(gh_link, 0, wx.ALIGN_CENTER)
    about_sizer.AddSpacer(2)

    license_link = wx.adv.HyperlinkCtrl(about_panel,
        label=t("dialog.about.license_link"),
        url="https://www.gnu.org/licenses/gpl-3.0.html")
    about_sizer.Add(license_link, 0, wx.ALIGN_CENTER)

    about_panel.SetSizer(about_sizer)
    notebook.AddPage(about_panel, t("dialog.about.tab_about"))

    # License page
    license_panel = wx.Panel(notebook)
    license_sizer = wx.BoxSizer(wx.VERTICAL)
    license_text = wx.TextCtrl(license_panel,
        style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP)
    license_text.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE,
                                 wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
    license_text.SetValue(t("dialog.about.license_text"))
    license_sizer.Add(license_text, 1, wx.EXPAND | wx.ALL, 10)
    license_panel.SetSizer(license_sizer)
    notebook.AddPage(license_panel, t("dialog.about.tab_license"))

    dlg_sizer = wx.BoxSizer(wx.VERTICAL)
    dlg_sizer.Add(notebook, 1, wx.EXPAND | wx.ALL, 5)
    close_btn = wx.Button(dlg, wx.ID_CLOSE, t("button.close"))
    close_btn.Bind(wx.EVT_BUTTON, lambda e: dlg.EndModal(wx.ID_CLOSE))
    dlg_sizer.Add(close_btn, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)
    dlg.SetSizer(dlg_sizer)

    # Apply current theme to dialog (recursive walk handles all widgets)
    apply_theme_to_dialog(frame, dlg)

    # Subtle copyright color via the palette's subtext1
    palette = getattr(frame, "current_theme_palette", None)
    if palette:
        copy_text.SetOwnForegroundColour(wx.Colour(*palette[4]))
        license_text.SetOwnForegroundColour(wx.Colour(*palette[5]))  # green for that terminal feel

    # Apply current font size
    ui_font = wx.Font(frame.font_size, wx.FONTFAMILY_DEFAULT,
                      wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    mono_font = wx.Font(frame.font_size, wx.FONTFAMILY_TELETYPE,
                        wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    title.SetFont(wx.Font(frame.font_size + 4, wx.FONTFAMILY_DEFAULT,
                          wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
    ver.SetFont(ui_font)
    desc.SetFont(ui_font)
    copy_text.SetFont(ui_font)
    license_text.SetFont(mono_font)

    dlg.Centre()
    dlg.ShowModal()
    dlg.Destroy()


def show_test_report_dialog(frame, radio_name, firmware_path, success, error_msg, log_content=""):
    """Show the test report submission dialog after a flash attempt.

    Returns the nag-suppression status the caller should persist for this
    radio+firmware combination:
      - "submitted" — the user clicked Submit (a submitted report always
        suppresses future offers).
      - "skipped"   — the user dismissed with "don't ask again" checked.
      - None        — a plain Skip, which must NOT suppress future offers.
    """
    report_body = build_report_body(radio_name, firmware_path, success,
                                    error_msg, log_content)
    subject = build_report_subject(radio_name, success)

    dlg = wx.Dialog(frame, title=t("dialog.report.title"), size=(520, 500))
    dlg.SetMinSize((480, 400))
    dlg.SetMaxSize((600, 600))
    _apply_direction(dlg)
    sizer = wx.BoxSizer(wx.VERTICAL)

    ui_font = wx.Font(11, wx.FONTFAMILY_DEFAULT,
                      wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    mono_font = wx.Font(10, wx.FONTFAMILY_TELETYPE,
                        wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)

    msg = t("dialog.report.success") if success else t("dialog.report.failure")

    msg_text = wx.StaticText(dlg, label=msg)
    msg_text.SetFont(ui_font)
    sizer.Add(msg_text, 0, wx.LEFT | wx.TOP | wx.RIGHT, 15)

    preview = wx.TextCtrl(dlg, value=report_body,
                          style=wx.TE_MULTILINE)
    preview.SetFont(mono_font)
    preview.SetInsertionPointEnd()
    sizer.Add(preview, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 15)

    sizer.AddSpacer(10)

    hint = wx.StaticText(dlg, label=t("dialog.report.email_hint"))
    hint.SetFont(wx.Font(9, wx.FONTFAMILY_DEFAULT,
                          wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
    sizer.Add(hint, 0, wx.ALIGN_CENTER)

    sizer.AddSpacer(10)

    # Explicit, opt-in suppression. Distinct from the Skip button: a plain
    # Skip keeps prompting on future flashes, only this checkbox persists a
    # "skipped" record for this radio+firmware.
    dont_ask = wx.CheckBox(dlg, label=t("dialog.report.dont_ask_again"))
    dont_ask.SetFont(ui_font)
    sizer.Add(dont_ask, 0, wx.ALIGN_CENTER | wx.LEFT | wx.RIGHT, 15)

    sizer.AddSpacer(10)

    btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

    submit_btn = wx.Button(dlg, label=t("button.submit"))
    submit_btn.SetFont(ui_font)
    submit_btn.Bind(wx.EVT_BUTTON, lambda e: (
        wx.LaunchDefaultBrowser(build_report_url(subject, preview.GetValue())),
        dlg.EndModal(wx.ID_OK)
    ))
    btn_sizer.Add(submit_btn, 0, wx.RIGHT, 8)

    skip_btn = wx.Button(dlg, wx.ID_CANCEL, label=t("button.skip"))
    skip_btn.SetFont(ui_font)
    btn_sizer.Add(skip_btn, 0)

    sizer.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.BOTTOM, 15)

    dlg.SetSizer(sizer)

    # Apply parent theme to all widgets in the dialog
    apply_theme_to_dialog(frame, dlg)
    palette = getattr(frame, "current_theme_palette", None)
    if palette:
        hint.SetOwnForegroundColour(wx.Colour(*palette[4]))  # subtext1

    dlg.Centre()
    result = dlg.ShowModal()
    # Read the checkbox before destroying the dialog. Submit always suppresses;
    # a Skip only suppresses when "don't ask again" was checked.
    if result == wx.ID_OK:
        status = "submitted"
    elif dont_ask.GetValue():
        status = "skipped"
    else:
        status = None
    dlg.Destroy()
    return status


def show_serial_permission_dialog(frame, result):
    """Explain a Linux serial-port permission problem (shown once a session).

    ``result`` is a serial_perms.PermResult. The commands sit in a read-only,
    focusable multi-line text control (selectable with the keyboard) with a
    "Copy commands" button. Meaning is carried by text, not colour.
    """
    import serial_perms
    relogin = result.state == serial_perms.NEEDS_RELOGIN
    dlg = wx.Dialog(frame, title=t("dialog.serialperm.title"),
                    style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    dlg.SetMinSize((520, 360))
    _apply_direction(dlg)
    ui_font = wx.Font(11, wx.FONTFAMILY_DEFAULT,
                      wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    mono_font = wx.Font(11, wx.FONTFAMILY_TELETYPE,
                        wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    sizer = wx.BoxSizer(wx.VERTICAL)

    parts = [t("dialog.serialperm.body_relogin" if relogin
               else "dialog.serialperm.body").format(group=result.group)]
    if result.needs_copy:
        parts.append(t("dialog.serialperm.image_note").format(group=result.group))
    if result.flatpak and not relogin:
        parts.append(t("dialog.serialperm.flatpak_note"))
    body = wx.StaticText(dlg, label="\n\n".join(parts))
    body.SetFont(ui_font)
    body.Wrap(480)
    sizer.Add(body, 0, wx.EXPAND | wx.ALL, 15)

    cmd_ctrl = None
    copy_btn = None
    if not relogin:
        label = wx.StaticText(dlg, label=t("dialog.serialperm.commands_label"))
        label.SetFont(ui_font)
        sizer.Add(label, 0, wx.LEFT | wx.RIGHT, 15)
        cmd_ctrl = wx.TextCtrl(dlg, value=result.commands_text(),
                               style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP,
                               size=(-1, 70), name=t("dialog.serialperm.commands_label"))
        cmd_ctrl.SetFont(mono_font)
        sizer.Add(cmd_ctrl, 0, wx.EXPAND | wx.ALL, 15)

    relogin_note = wx.StaticText(dlg, label=t("log.dialout_relogin"))
    relogin_note.SetFont(ui_font)
    relogin_note.Wrap(480)
    sizer.Add(relogin_note, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 15)

    status = wx.StaticText(dlg, label="")
    status.SetFont(ui_font)
    sizer.Add(status, 0, wx.LEFT | wx.RIGHT, 15)

    btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
    if cmd_ctrl is not None:
        copy_btn = wx.Button(dlg, label=t("dialog.serialperm.copy"))
        copy_btn.SetFont(ui_font)

        def on_copy(_e):
            if wx.TheClipboard.Open():
                try:
                    wx.TheClipboard.SetData(wx.TextDataObject(result.commands_text()))
                finally:
                    wx.TheClipboard.Close()
                status.SetLabel(t("dialog.serialperm.copied"))
                dlg.Layout()

        copy_btn.Bind(wx.EVT_BUTTON, on_copy)
        btn_sizer.Add(copy_btn, 0, wx.RIGHT, 8)
    close_btn = wx.Button(dlg, wx.ID_OK, label=t("button.close"))
    close_btn.SetFont(ui_font)
    close_btn.SetDefault()
    btn_sizer.Add(close_btn, 0)
    sizer.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 15)

    dlg.SetSizerAndFit(sizer)
    apply_theme_to_dialog(frame, dlg)
    (copy_btn or close_btn).SetFocus()
    dlg.Centre()
    dlg.ShowModal()
    dlg.Destroy()
