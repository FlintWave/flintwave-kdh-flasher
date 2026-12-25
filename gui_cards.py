#!/usr/bin/env python3
"""
Rounded cards for the step column and the Details panel.

``RoundedCard`` is an ordinary ``wx.Panel`` that paints only its own
background: a soft drop shadow, a rounded fill and one outline that is
complete on all four sides (1 px, or 2 px accent when the card is active).
Its children are normal native controls, so keyboard focus, focus rings and
screen readers work as usual. Nothing here owner-draws a control.

The shadow is the expensive part, so it is rendered once per (size, theme,
active, DPI scale) into a bitmap and reused until one of those changes.

``card_geometry`` and ``shadow_cache_key`` are pure so their maths is tested
without a display; the wx classes are only defined when wx is importable.
"""

try:
    import wx
except ImportError:
    wx = None

from theme_tokens import hex_to_rgb

# Design values in DIP (device-independent pixels), from the mockups.
RADIUS = 16
SHADOW_BLUR = 10       # how far the shadow spreads past the card edge
SHADOW_OFFSET_Y = 4
OUTLINE = 1
OUTLINE_ACTIVE = 2


def card_geometry(width, height, scale=1.0, active=False):
    """Rectangles for a card painted inside a ``width`` x ``height`` panel.

    Returns a dict with the card body rect ``(x, y, w, h)``, the corner
    ``radius``, the outline ``pen`` width and the ``margin`` reserved round
    the body for the shadow (left/top/right/bottom). All values are device
    pixels for the given DPI ``scale``. The outline is drawn inset by half
    the pen so the whole line stays inside the body on every side.
    """
    s = max(0.5, float(scale))
    blur = int(round(SHADOW_BLUR * s))
    off = int(round(SHADOW_OFFSET_Y * s))
    pen = int(round((OUTLINE_ACTIVE if active else OUTLINE) * s)) or 1
    left = right = blur
    top = max(0, blur - off)
    bottom = blur + off
    w = max(0, width - left - right)
    h = max(0, height - top - bottom)
    radius = min(int(round(RADIUS * s)), w // 2, h // 2)
    return {
        "body": (left, top, w, h),
        "radius": radius,
        "pen": pen,
        "margin": (left, top, right, bottom),
        "outline": (left + pen / 2.0, top + pen / 2.0,
                    max(0.0, w - pen), max(0.0, h - pen)),
    }


def shadow_cache_key(width, height, theme, active, scale):
    """Key under which a rendered shadow bitmap is cached."""
    return (int(width), int(height), str(theme), bool(active),
            round(float(scale), 3))


if wx is not None:

    def _rgb(value):
        return wx.Colour(*hex_to_rgb(value))

    class RoundedCard(wx.Panel):
        """A panel that paints a rounded card behind its native children.

        ``kind`` is "card" (default) or "warning" (the DO NOT INTERRUPT
        notice: warning fill and outline, no shadow).
        """

        def __init__(self, parent, kind="card", name="card"):
            super().__init__(parent, style=wx.TAB_TRAVERSAL | wx.FULL_REPAINT_ON_RESIZE,
                             name=name)
            self.kind = kind
            self._active = False
            self._tokens = None
            self._theme_name = "light"
            self._shadow_cache = {}
            self._fw_bg = "warning_bg" if kind == "warning" else "card"
            self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
            self.Bind(wx.EVT_PAINT, self._on_paint)
            self.Bind(wx.EVT_SIZE, self._on_size)

        # -- public ------------------------------------------------------ #
        def margins(self):
            """(left, top, right, bottom) device pixels the sizer must leave
            free round the children (shadow + outline + padding)."""
            g = card_geometry(100, 100, self._scale(), self._active)
            pad = self.FromDIP(16)
            if self.kind == "warning":
                pad = self.FromDIP(12)
                return (pad, pad, pad, pad)
            left, top, right, bottom = g["margin"]
            return (left + pad, top + pad, right + pad, bottom + pad)

        def wrap(self, inner_sizer):
            """Set ``inner_sizer`` as the content, padded by ``margins``."""
            left, top, right, bottom = self.margins()
            outer = wx.BoxSizer(wx.VERTICAL)
            row = wx.BoxSizer(wx.HORIZONTAL)
            row.AddSpacer(left)
            row.Add(inner_sizer, 1, wx.EXPAND)
            row.AddSpacer(right)
            outer.AddSpacer(top)
            outer.Add(row, 1, wx.EXPAND)
            outer.AddSpacer(bottom)
            self.SetSizer(outer)
            return outer

        def set_active(self, active):
            active = bool(active)
            if active != self._active:
                self._active = active
                self.Refresh()

        def is_active(self):
            return self._active

        def on_theme_changed(self, tokens):
            """Called by gui_themes.apply_theme: drop cached shadows."""
            self._tokens = tokens
            self._theme_name = tokens.get("card", "")
            self._shadow_cache.clear()
            self.Refresh()

        # -- painting ---------------------------------------------------- #
        def _scale(self):
            try:
                return self.GetDPIScaleFactor()
            except Exception:
                return 1.0

        def _on_size(self, event):
            # Cached shadows are per size; keep only the current one.
            self._shadow_cache = {k: v for k, v in self._shadow_cache.items()
                                  if (k[0], k[1]) == tuple(self.GetSize())}
            self.Refresh()
            event.Skip()

        def _parent_bg(self):
            parent = self.GetParent()
            return parent.GetBackgroundColour() if parent else wx.WHITE

        def _shadow_bitmap(self, width, height):
            key = shadow_cache_key(width, height, self._theme_name,
                                   self._active, self._scale())
            bmp = self._shadow_cache.get(key)
            if bmp is not None:
                return bmp
            tokens = self._tokens or {}
            r, g, b = tokens.get("shadow", (30, 35, 60))
            geo = card_geometry(width, height, self._scale(), self._active)
            x, y, w, h = geo["body"]
            # Fully transparent to start (an Image's InitAlpha is opaque).
            bmp = wx.Bitmap.FromRGBA(width, height, 0, 0, 0, 0)
            mdc = wx.MemoryDC(bmp)
            gc = wx.GraphicsContext.Create(mdc)
            if gc is not None:
                blur = geo["margin"][0]
                off = geo["margin"][3] - blur
                # Layered translucent rounded rects approximate a blur.
                steps = max(1, blur)
                base_alpha = 60 if self._active else 42
                for i in range(steps, 0, -1):
                    alpha = int(base_alpha * (1 - i / (steps + 1.0)) / steps * 2.2)
                    gc.SetBrush(wx.Brush(wx.Colour(r, g, b, max(1, alpha))))
                    gc.SetPen(wx.TRANSPARENT_PEN)
                    gc.DrawRoundedRectangle(x - i, y + off - i + 1,
                                            w + 2 * i, h + 2 * i,
                                            geo["radius"] + i)
                del gc
            mdc.SelectObject(wx.NullBitmap)
            self._shadow_cache[key] = bmp
            return bmp

        def _on_paint(self, _event):
            dc = wx.AutoBufferedPaintDC(self)
            width, height = self.GetClientSize()
            dc.SetBackground(wx.Brush(self._parent_bg()))
            dc.Clear()
            if width <= 0 or height <= 0:
                return
            tokens = self._tokens or {}
            gc = wx.GraphicsContext.Create(dc)
            if gc is None:
                return
            if self.kind == "warning":
                pen = max(1, self.FromDIP(1))
                gc.SetBrush(wx.Brush(_rgb(tokens.get("warning_bg", "#fff7db"))))
                gc.SetPen(wx.Pen(_rgb(tokens.get("warning_outline", "#8a6a00")), pen))
                r = self.FromDIP(10)
                gc.DrawRoundedRectangle(pen / 2.0, pen / 2.0,
                                        width - pen, height - pen, r)
                return
            gc.DrawBitmap(self._shadow_bitmap(width, height), 0, 0,
                          width, height)
            geo = card_geometry(width, height, self._scale(), self._active)
            ox, oy, ow, oh = geo["outline"]
            outline_key = "accent" if self._active else "card_outline"
            gc.SetBrush(wx.Brush(_rgb(tokens.get("card", "#ffffff"))))
            gc.SetPen(wx.Pen(_rgb(tokens.get(outline_key, "#d5d8e0")),
                             geo["pen"]))
            gc.DrawRoundedRectangle(ox, oy, ow, oh, geo["radius"])

    class NumberBadge(wx.Panel):
        """The step number in a small rounded square.

        Decoration only (not focusable): the step's title text carries the
        meaning for screen readers. States: "active" (filled accent),
        "done" (success outline), "later" (muted outline).
        """

        def __init__(self, parent, number):
            super().__init__(parent, name="step %d" % number)
            self.number = number
            self.state = "later"
            self._tokens = None
            self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
            self.Bind(wx.EVT_PAINT, self._on_paint)
            self._fit()

        def AcceptsFocus(self):
            return False

        def AcceptsFocusFromKeyboard(self):
            return False

        def _fit(self):
            side = max(self.FromDIP(32), int(self.GetFont().GetPixelSize().height * 1.9))
            self.SetMinSize((side, side))
            self.SetSize((side, side))

        def SetFont(self, font):
            ok = super().SetFont(font)
            self._fit()
            return ok

        def set_state(self, state):
            if state != self.state:
                self.state = state
                self.Refresh()

        def on_theme_changed(self, tokens):
            self._tokens = tokens
            self.Refresh()

        def _on_paint(self, _event):
            dc = wx.AutoBufferedPaintDC(self)
            tokens = self._tokens or {}
            parent = self.GetParent()
            dc.SetBackground(wx.Brush(_rgb(tokens.get("card", "#ffffff"))
                                      if parent else wx.WHITE))
            dc.Clear()
            w, h = self.GetClientSize()
            gc = wx.GraphicsContext.Create(dc)
            if gc is None:
                return
            pen = max(2, self.FromDIP(2))
            r = self.FromDIP(10)
            if self.state == "active":
                gc.SetBrush(wx.Brush(_rgb(tokens.get("accent", "#1d4ed8"))))
                gc.SetPen(wx.TRANSPARENT_PEN)
                ink = tokens.get("on_accent", "#ffffff")
            else:
                key = "success" if self.state == "done" else "muted"
                gc.SetBrush(wx.Brush(_rgb(tokens.get("card", "#ffffff"))))
                gc.SetPen(wx.Pen(_rgb(tokens.get(key, "#3d4354")), pen))
                ink = tokens.get(key, "#3d4354")
            gc.DrawRoundedRectangle(pen / 2.0, pen / 2.0, w - pen, h - pen, r)
            font = self.GetFont().Bold()
            gc.SetFont(font, _rgb(ink))
            text = str(self.number)
            tw, th = gc.GetTextExtent(text)[:2]
            gc.DrawText(text, (w - tw) / 2.0, (h - th) / 2.0)

else:  # pragma: no cover
    RoundedCard = None
    NumberBadge = None
