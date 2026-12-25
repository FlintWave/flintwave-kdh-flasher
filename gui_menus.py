#!/usr/bin/env python3
"""
The main window's menu bar (File, View, Tools, Help).

Every action that used to sit in the custom title bar or the clickable status
bar is here, with mnemonics and standard accelerators, so the whole app can be
used from the keyboard. ``MenuBar.items`` maps a short name to each wx.MenuItem
so the frame can enable/disable them (see gui_workflow.compute_menu_gates) and
retranslate them on a language switch.

Item labels are i18n keys; ``retranslate`` re-applies them. Accelerator text
is kept outside the translated string so translators cannot break it.
"""

try:
    import wx
except ImportError:
    wx = None

from gui_workflow import TEXT_SCALES

# (name, label key, accelerator) per menu; None = separator.
FILE_ITEMS = (
    ("open_file", "menu.file.open", "Ctrl+O"),
    ("preferences", "menu.file.preferences", "Ctrl+,"),
    None,
    ("quit", "menu.file.quit", "Ctrl+Q"),
)
TOOLS_ITEMS = (
    ("dry_run", "menu.tools.dry_run", ""),
    ("diagnostics", "menu.tools.diagnostics", ""),
    None,
    ("read_version", "menu.tools.read_version", ""),
    ("enter_version", "menu.tools.enter_version", ""),
    None,
    ("rollback", "menu.tools.rollback", ""),
)
HELP_ITEMS = (
    ("usage", "menu.help.usage", "F1"),
    ("check_updates", "menu.help.check_updates", ""),
    None,
    ("about", "menu.help.about", ""),
)
APPEARANCE_ITEMS = (
    ("appearance_system", "prefs.appearance.system"),
    ("appearance_light", "prefs.appearance.light"),
    ("appearance_dark", "prefs.appearance.dark"),
)

_STOCK = {}
if wx is not None:
    # Stock ids let macOS move these into the application menu.
    _STOCK = {"quit": wx.ID_EXIT, "preferences": wx.ID_PREFERENCES,
              "about": wx.ID_ABOUT, "open_file": wx.ID_OPEN}


def menu_label(text, accel=""):
    """Menu label with its accelerator after a tab (wx convention)."""
    return f"{text}\t{accel}" if accel else text


if wx is not None:

    class MenuBar(wx.MenuBar):
        """The frame's menu bar; ``handlers`` maps item names to callables."""

        def __init__(self, frame, handlers):
            super().__init__()
            from i18n import t
            self.items = {}
            self._keys = {}
            self._menu_keys = []

            def add(menu, name, key, accel="", kind=wx.ITEM_NORMAL):
                item = menu.Append(_STOCK.get(name, wx.ID_ANY),
                                   menu_label(t(key), accel), kind=kind)
                self.items[name] = item
                self._keys[name] = (key, accel)
                handler = handlers.get(name)
                if handler is not None:
                    frame.Bind(wx.EVT_MENU, lambda e, h=handler: h(), item)
                return item

            def fill(menu, spec):
                for entry in spec:
                    if entry is None:
                        menu.AppendSeparator()
                    else:
                        add(menu, *entry)

            file_menu = wx.Menu()
            fill(file_menu, FILE_ITEMS)

            view_menu = wx.Menu()
            self.text_menu = wx.Menu()
            for scale in TEXT_SCALES:
                item = self.text_menu.Append(wx.ID_ANY, f"{scale}%",
                                             kind=wx.ITEM_RADIO)
                self.items[f"scale_{scale}"] = item
                frame.Bind(wx.EVT_MENU,
                           lambda e, s=scale: handlers["text_scale"](s), item)
            self.text_menu.AppendSeparator()
            add(self.text_menu, "larger", "menu.view.larger", "Ctrl++")
            add(self.text_menu, "smaller", "menu.view.smaller", "Ctrl+-")
            add(self.text_menu, "reset_size", "menu.view.reset_size", "Ctrl+0")
            self._text_item = view_menu.AppendSubMenu(
                self.text_menu, t("menu.view.text_size"))
            self.appearance_menu = wx.Menu()
            for name, key in APPEARANCE_ITEMS:
                item = add(self.appearance_menu, name, key, kind=wx.ITEM_RADIO)
                value = name.split("_", 1)[1]
                frame.Bind(wx.EVT_MENU,
                           lambda e, v=value: handlers["appearance"](v), item)
            self._appearance_item = view_menu.AppendSubMenu(
                self.appearance_menu, t("menu.view.appearance"))
            add(view_menu, "language", "menu.view.language")
            view_menu.AppendSeparator()
            add(view_menu, "details", "menu.view.details", "Ctrl+D",
                kind=wx.ITEM_CHECK)

            tools_menu = wx.Menu()
            fill(tools_menu, TOOLS_ITEMS)
            help_menu = wx.Menu()
            fill(help_menu, HELP_ITEMS)

            for menu, key in ((file_menu, "menu.file"),
                              (view_menu, "menu.view"),
                              (tools_menu, "menu.tools"),
                              (help_menu, "menu.help")):
                self.Append(menu, t(key))
                self._menu_keys.append((self.GetMenuCount() - 1, key))

        def check_scale(self, scale):
            item = self.items.get(f"scale_{scale}")
            if item is not None:
                item.Check(True)

        def check_appearance(self, appearance):
            item = self.items.get(f"appearance_{appearance}")
            if item is not None:
                item.Check(True)

        def set_details_checked(self, shown):
            self.items["details"].Check(bool(shown))

        def apply_gates(self, gates):
            """Enable items from a gui_workflow.MenuGates tuple."""
            for name in gates._fields:
                item = self.items.get(name)
                if item is not None:
                    item.Enable(bool(getattr(gates, name)))

        def retranslate(self):
            from i18n import t
            for name, (key, accel) in self._keys.items():
                try:
                    self.items[name].SetItemLabel(menu_label(t(key), accel))
                except Exception:
                    pass
            self._text_item.SetItemLabel(t("menu.view.text_size"))
            self._appearance_item.SetItemLabel(t("menu.view.appearance"))
            for index, key in self._menu_keys:
                self.SetMenuLabel(index, t(key))

else:  # pragma: no cover
    MenuBar = None
