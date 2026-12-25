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

from gui_themes import apply_theme_to_dialog, prepare_dialog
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


def add_dialog_buttons(dlg, sizer, primary=None, cancel_label=None,
                       secondary=(), cancel_default=False):
    """Shared button row for every custom dialog.

    Order (mirrored automatically for right-to-left languages): Cancel and
    any secondary buttons on the left, the primary action on the right.
    ``primary`` is (id, label) or None; ``secondary`` is a list of
    (id, label). With ``cancel_default`` (risky choices) Cancel is the
    default button and has focus; otherwise the primary button is the default.
    Returns the primary button (or Cancel when there is no primary).
    Buttons with an id other than OK/Cancel end the dialog with that id.
    """
    row = wx.BoxSizer(wx.HORIZONTAL)
    gap = dlg.FromDIP(8)
    cancel = None
    if cancel_label:
        cancel = wx.Button(dlg, wx.ID_CANCEL, label=cancel_label)
        row.Add(cancel, 0, wx.RIGHT, gap)
    for button_id, label in secondary:
        b = wx.Button(dlg, button_id, label=label)
        if button_id not in (wx.ID_OK, wx.ID_CANCEL):
            b.Bind(wx.EVT_BUTTON, lambda _e, i=button_id: dlg.EndModal(i))
        row.Add(b, 0, wx.RIGHT, gap)
    row.AddStretchSpacer(1)
    main = None
    if primary is not None:
        button_id, label = primary
        main = wx.Button(dlg, button_id, label=label)
        main._fw_font_role = "bold"
        if button_id not in (wx.ID_OK, wx.ID_CANCEL):
            main.Bind(wx.EVT_BUTTON, lambda _e, i=button_id: dlg.EndModal(i))
        row.Add(main, 0)
    if cancel_default and cancel is not None:
        cancel.SetDefault()
        wx.CallAfter(lambda: cancel and cancel.SetFocus())
    elif main is not None:
        main.SetDefault()
    pad = dlg.FromDIP(16)
    sizer.Add(row, 0, wx.EXPAND | wx.ALL, pad)
    return main or cancel


def show_about_dialog(frame):
    """Show the About dialog with version, links, and license."""
    from version import VERSION

    dlg = wx.Dialog(frame, title=t("dialog.about.title"), size=(440, 560),
                    style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    dlg.SetMinSize(dlg.FromDIP(wx.Size(440, 520)))
    prepare_dialog(frame, dlg)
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
    about_sizer.AddSpacer(15)

    # Updates: the off switch for automatic updates and a manual check.
    import updater
    auto_cb = wx.CheckBox(about_panel, label=t("dialog.about.auto_update"))
    auto_cb.SetValue(updater.auto_update_enabled())
    auto_cb.Bind(wx.EVT_CHECKBOX,
                 lambda e: updater.set_auto_update(auto_cb.GetValue()))
    about_sizer.Add(auto_cb, 0, wx.ALIGN_CENTER)
    about_sizer.AddSpacer(6)
    check_btn = wx.Button(about_panel, label=t("dialog.about.check_now"))
    about_sizer.Add(check_btn, 0, wx.ALIGN_CENTER)
    update_status = wx.StaticText(about_panel, label="",
                                  style=wx.ALIGN_CENTRE_HORIZONTAL)
    about_sizer.Add(update_status, 0, wx.ALIGN_CENTER | wx.TOP, 6)
    dialog_open = [True]

    def _on_check_result(result):
        if not dialog_open[0]:
            return
        try:
            update_status.SetLabel(update_status_text(result))
            update_status.Wrap(380)
            check_btn.Enable()
            about_panel.Layout()
        except RuntimeError:
            pass  # dialog already destroyed

    def _on_check_now(_e):
        check_btn.Disable()
        update_status.SetLabel(t("dialog.about.update_checking"))
        about_panel.Layout()
        frame.download.check_update_now(on_result=_on_check_result)

    check_btn.Bind(wx.EVT_BUTTON, _on_check_now)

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

    # Roles for the shared theme/font pass: the text size and font choice
    # from Preferences apply here like everywhere else.
    title._fw_font_role = "heading"
    copy_text._fw_fg = "muted"
    license_text._fw_mono = True
    apply_theme_to_dialog(frame, dlg)

    dlg.Centre()
    dlg.ShowModal()
    dialog_open[0] = False
    dlg.Destroy()


def update_status_text(result):
    """One-line outcome of a manual update check for the About dialog."""
    status = getattr(result, "status", None)
    version = getattr(result, "version", None) or ""
    if status == "ready":
        return t("dialog.about.update_ready").format(version=version)
    if status == "link":
        return t("dialog.about.update_link").format(version=version)
    if status == "current":
        return t("dialog.about.update_current")
    if status == "busy":
        return t("dialog.about.update_busy")
    return t("dialog.about.update_failed")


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
    prepare_dialog(frame, dlg)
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
    hint._fw_fg = "muted"
    apply_theme_to_dialog(frame, dlg)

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
    prepare_dialog(frame, dlg)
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


# --------------------------------------------------------------------------
# Firmware version detection / rollback dialogs.
# State is carried by text, every dialog is keyboard-usable, and the safe
# choice (Cancel / Skip) is the default button. Fonts are 11 pt or larger.
# --------------------------------------------------------------------------

def _version_dialog_base(frame, title):
    dlg = wx.Dialog(frame, title=title,
                    style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    dlg.SetMinSize((480, 260))
    prepare_dialog(frame, dlg)
    _apply_direction(dlg)
    font = wx.Font(11, wx.FONTFAMILY_DEFAULT,
                   wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    return dlg, font


def show_version_entry_dialog(frame, radio_name, hint, remembered=""):
    """Ask for the version shown on the radio. Returns the typed text
    (stripped, possibly empty) on Continue, or None when the user skips."""
    dlg, font = _version_dialog_base(frame, t("dialog.version_entry.title"))
    sizer = wx.BoxSizer(wx.VERTICAL)
    body = wx.StaticText(dlg, label=t("dialog.version_entry.body").format(
        radio=radio_name) + "\n\n" + hint)
    body.SetFont(font)
    body.Wrap(440)
    sizer.Add(body, 0, wx.EXPAND | wx.ALL, 15)
    label = wx.StaticText(dlg, label=t("dialog.version_entry.label"))
    label.SetFont(font)
    sizer.Add(label, 0, wx.LEFT | wx.RIGHT, 15)
    field = wx.TextCtrl(dlg, value=remembered or "",
                        name=t("dialog.version_entry.label"))
    field.SetFont(font)
    sizer.Add(field, 0, wx.EXPAND | wx.ALL, 15)
    btns = wx.BoxSizer(wx.HORIZONTAL)
    cont = wx.Button(dlg, wx.ID_OK, label=t("button.continue"))
    skip = wx.Button(dlg, wx.ID_CANCEL, label=t("button.skip"))
    for b in (cont, skip):
        b.SetFont(font)
        btns.Add(b, 0, wx.RIGHT, 8)
    cont.SetDefault()  # Enter in the field keeps the typed value; Esc skips
    sizer.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 15)
    dlg.SetSizerAndFit(sizer)
    apply_theme_to_dialog(frame, dlg)
    field.SetFocus()
    dlg.Centre()
    result = None
    if dlg.ShowModal() == wx.ID_OK:
        result = field.GetValue().strip()
    dlg.Destroy()
    return result


def show_version_decision_dialog(frame, title, body, confirm_label,
                                 ack_label=None):
    """Cancel-by-default confirmation. Returns True only when the user
    activates the confirm button (after ticking ``ack_label`` when given)."""
    dlg, font = _version_dialog_base(frame, title)
    sizer = wx.BoxSizer(wx.VERTICAL)
    text = wx.StaticText(dlg, label=body)
    text.SetFont(font)
    text.Wrap(440)
    sizer.Add(text, 0, wx.EXPAND | wx.ALL, 15)
    ack = None
    if ack_label:
        ack = wx.CheckBox(dlg, label=ack_label)
        ack.SetFont(font)
        sizer.Add(ack, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 15)
    btns = wx.BoxSizer(wx.HORIZONTAL)
    cancel = wx.Button(dlg, wx.ID_CANCEL, label=t("button.cancel"))
    confirm = wx.Button(dlg, wx.ID_OK, label=confirm_label)
    for b in (cancel, confirm):
        b.SetFont(font)
        btns.Add(b, 0, wx.RIGHT, 8)
    cancel.SetDefault()
    if ack is not None:
        confirm.Enable(False)
        ack.Bind(wx.EVT_CHECKBOX, lambda _e: confirm.Enable(ack.GetValue()))
    sizer.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 15)
    dlg.SetSizerAndFit(sizer)
    apply_theme_to_dialog(frame, dlg)
    cancel.SetFocus()
    dlg.Centre()
    ok = dlg.ShowModal() == wx.ID_OK
    dlg.Destroy()
    return ok


def show_rollback_chooser(frame, entries):
    """Pick an older release to download, or a file from disk.

    ``entries`` are validated manifest ``older_versions`` dicts. Returns
    ("manifest", entry), ("disk", None) or None (cancelled).
    """
    dlg, font = _version_dialog_base(frame, t("dialog.rollback_chooser.title"))
    sizer = wx.BoxSizer(wx.VERTICAL)
    intro = wx.StaticText(dlg, label=t("dialog.rollback_chooser.body"))
    intro.SetFont(font)
    intro.Wrap(440)
    sizer.Add(intro, 0, wx.EXPAND | wx.ALL, 15)
    listbox = None
    if entries:
        rows = []
        for e in entries:
            parts = [e["version"]]
            if e.get("date"):
                parts.append(e["date"])
            if e.get("notes"):
                parts.append(e["notes"])
            rows.append("  |  ".join(parts))
        listbox = wx.ListBox(dlg, choices=rows, name=t("dialog.rollback_chooser.list"))
        listbox.SetFont(font)
        listbox.SetSelection(0)
        sizer.Add(listbox, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 15)
    else:
        none = wx.StaticText(dlg, label=t("dialog.rollback_chooser.none"))
        none.SetFont(font)
        sizer.Add(none, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 15)
    btns = wx.BoxSizer(wx.HORIZONTAL)
    cancel = wx.Button(dlg, wx.ID_CANCEL, label=t("button.cancel"))
    disk = wx.Button(dlg, wx.ID_OPEN, label=t("dialog.rollback_chooser.disk"))
    use = None
    if listbox is not None:
        use = wx.Button(dlg, wx.ID_OK, label=t("dialog.rollback_chooser.download"))
    for b in (use, disk, cancel):
        if b is not None:
            b.SetFont(font)
            btns.Add(b, 0, wx.RIGHT, 8)
    cancel.SetDefault()
    disk.Bind(wx.EVT_BUTTON, lambda _e: dlg.EndModal(wx.ID_OPEN))
    sizer.Add(btns, 0, wx.ALIGN_CENTER | wx.ALL, 15)
    dlg.SetSizerAndFit(sizer)
    apply_theme_to_dialog(frame, dlg)
    (listbox or disk).SetFocus()
    dlg.Centre()
    rc = dlg.ShowModal()
    chosen = listbox.GetSelection() if listbox is not None else -1
    dlg.Destroy()
    if rc == wx.ID_OK and 0 <= chosen < len(entries):
        return ("manifest", entries[chosen])
    if rc == wx.ID_OPEN:
        return ("disk", None)
    return None
