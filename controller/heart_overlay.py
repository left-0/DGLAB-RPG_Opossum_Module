"""Antialiased heart artwork and per-pixel desktop transparency."""
import math
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter

HEART_RATE_HZ = 1.7


def heart_points(width, height, scale=1):
    size = min(width/1.12, height)
    left, top = (width-size*1.12)/2, (height-size)/2
    segments = (
        ((.56, .25), (.39, -.04), (.08, .08), (.10, .34)),
        ((.10, .34), (.11, .57), (.36, .77), (.56, .94)),
        ((.56, .94), (.76, .77), (1.01, .57), (1.02, .34)),
        ((1.02, .34), (1.04, .08), (.73, -.04), (.56, .25)),
    )
    points = []
    for segment in segments:
        for step in range(41):
            t = step/40
            weights = ((1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t*t, t**3)
            x = sum(weight*point[0] for weight, point in zip(weights, segment))
            y = sum(weight*point[1] for weight, point in zip(weights, segment))
            points.append(((left+size*x)*scale, (top+size*y)*scale))
    return points


def heart_hit(points, x, y, margin=8):
    """Return a sizing direction, interior drag, or None outside the heart."""
    if not points:
        return None
    inside, distance, nearest = False, float('inf'), points[0]
    for (ax, ay), (bx, by) in zip(points, points[1:]+points[:1]):
        dx, dy = bx-ax, by-ay
        length = dx*dx+dy*dy
        t = max(0., min(1., ((x-ax)*dx+(y-ay)*dy)/length)) if length else 0
        point = (ax+t*dx, ay+t*dy)
        gap = math.hypot(x-point[0], y-point[1])
        if gap < distance:
            distance, nearest = gap, point
        if (ay > y) != (by > y) and x < ax+(y-ay)*(bx-ax)/(by-ay):
            inside = not inside
    if distance > margin:
        return '' if inside else None
    xs, ys = zip(*points)
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    dx = (nearest[0]-(left+right)/2)/max(1, right-left)
    dy = (nearest[1]-(top+bottom)/2)/max(1, bottom-top)
    horizontal = 'w' if dx < 0 else 'e'
    vertical = 'n' if dy < 0 else 's'
    if abs(dx) > abs(dy)*1.6:
        return horizontal
    if abs(dy) > abs(dx)*1.6:
        return vertical
    return horizontal+vertical


class HeartMotion:
    """Use the stronger channel's actual output, with a short visual envelope."""
    def __init__(self):
        self.last_time = None
        self.level = 0.

    def update(self, strength, now, enabled=True):
        elapsed = .025 if self.last_time is None else max(0., min(.25, now-self.last_time))
        self.last_time = now
        if not enabled:
            self.level = 0.
            return 1., 0.
        target = max(0., min(200., strength))
        response = .022 if target > self.level else .07
        self.level += (target-self.level)*(1-math.exp(-elapsed/response))
        if self.level < .015:
            self.level = 0.
            return 1., 0.
        drive = math.sqrt(self.level/200)
        phase = (now*HEART_RATE_HZ) % 1
        beat = min(1., math.exp(-((phase-.16)/.085)**2)+.48*math.exp(-((phase-.36)/.10)**2))
        return 1.+.105*drive*beat, drive*(.45+.55*beat)


class HeartRenderer:
    def __init__(self):
        self.cache_key = None
        self.base = None
        self.glow = None
        self.outline = []
        self.previous_frame = None

    def clear_trail(self):
        self.previous_frame = None

    @staticmethod
    def tint(mask, color, opacity=1):
        result = Image.new('RGBA', mask.size, ImageColor.getrgb(color)+(0,))
        result.putalpha(mask if opacity == 1 else mask.point(lambda value: round(value*opacity)))
        return result

    def render(self, width, height, traces, colors, heart_color, background=None, handles=False,
               fill_color='#f05be6', zoom=1., glow=0., brightness=1., motion_room=1., ghost=False):
        # Work at double resolution, then downsample the entire composition.
        scale = 2
        size = (width*scale, height*scale)
        brightness = max(0., min(15., brightness))
        key = (width, height, heart_color, background, fill_color, brightness)
        if self.cache_key != key:
            self.clear_trail()
            points = heart_points(width-28, height-28, scale)
            points = [(x+14*scale, y+14*scale) for x, y in points]
            self.points = [(x/scale, y/scale) for x, y in points]
            fill = Image.new('L', size)
            ImageDraw.Draw(fill).polygon(points, fill=255)
            base = Image.new('RGBA', size, background or (0, 0, 0, 0))
            # Bloom comes from the whole silhouette, without a stroked contour.
            for radius, opacity in ((12, .38), (5, .25)):
                base = Image.alpha_composite(base, self.tint(
                    fill.filter(ImageFilter.GaussianBlur(radius*scale)), heart_color, min(1., opacity*brightness)))
            body = Image.new('RGBA', size, fill_color)
            shade = Image.new('RGBA', size, '#cd36c8')
            shade.putalpha(Image.linear_gradient('L').resize(size).point(lambda value: round(value*.32)))
            body = Image.alpha_composite(body, shade)
            body.putalpha(fill.filter(ImageFilter.GaussianBlur(.9*scale)))
            base = Image.alpha_composite(base, body)
            self.glow = Image.new('RGBA', size)
            for radius, opacity in ((16, .55), (7, .35)):
                self.glow = Image.alpha_composite(self.glow, self.tint(
                    fill.filter(ImageFilter.GaussianBlur(radius*scale)), heart_color, opacity))
            self.cache_key, self.base = key, base
        result = self.base.copy()
        glow = max(0., min(15., glow*brightness))
        if glow:
            bloom = self.glow.copy()
            bloom.putalpha(bloom.getchannel('A').point(lambda value: min(255, round(value*glow))))
            result = Image.alpha_composite(result, bloom)
        masks = []
        for points in traces:
            mask = Image.new('L', size)
            if len(points) >= 2:
                ImageDraw.Draw(mask).line([(x*scale, y*scale) for x, y in points], fill=255,
                                          width=2*scale, joint='curve')
            masks.append(mask)
        # Composite each channel only where it is unique. Intersections are drawn
        # once with a shared color, including perfectly coincident AB waveforms.
        overlap = ImageChops.darker(masks[0], masks[1])
        shared = '#%02x%02x%02x' % tuple(round((a+b)/2) for a, b in zip(ImageColor.getrgb(colors[0]), ImageColor.getrgb(colors[1])))
        layers = ((ImageChops.subtract(masks[0], overlap), colors[0]),
                  (ImageChops.subtract(masks[1], overlap), colors[1]), (overlap, shared))
        for mask, color in layers:
            if mask.getbbox():
                result = Image.alpha_composite(result, self.tint(mask.filter(ImageFilter.GaussianBlur(3*scale)), color, .6))
                result = Image.alpha_composite(result, self.tint(mask.filter(ImageFilter.MaxFilter(5)), '#25425e', .5))
                result = Image.alpha_composite(result, self.tint(mask, color))
        # Scale artwork within the existing desktop window. The drag/resize
        # hit area and saved window geometry stay still during each heartbeat.
        zoom = max(1., min(3.1, zoom))/max(1., min(2.995, motion_room))
        self.outline = [(width/2+(x-width/2)*zoom, height/2+(y-height/2)*zoom) for x, y in self.points]
        if zoom != 1:
            result = result.transform(size, Image.Transform.AFFINE,
                                      (1/zoom, 0, size[0]/2*(1-1/zoom),
                                       0, 1/zoom, size[1]/2*(1-1/zoom)), Image.Resampling.BICUBIC,
                                      fillcolor=background or (0, 0, 0, 0))
        current = result.resize((width, height), Image.Resampling.LANCZOS)
        if ghost and self.previous_frame is not None and self.previous_frame.size == current.size:
            trail = self.previous_frame.copy()
            trail.putalpha(trail.getchannel('A').point(lambda value: round(value*.18)))
            displayed = Image.alpha_composite(trail, current)
        else:
            displayed = current
        # Keep only the raw previous frame; never accumulate older afterimages.
        self.previous_frame = current if ghost else None
        return displayed


class LayeredSurface:
    """Present premultiplied RGBA through Windows' alpha-composited desktop."""
    def __init__(self, window):
        import ctypes as c
        from ctypes import wintypes as w
        self.c, self.w = c, w
        self.user, self.gdi = c.WinDLL('user32', use_last_error=True), c.WinDLL('gdi32', use_last_error=True)

        class BitmapInfoHeader(c.Structure):
            _fields_ = [('size', w.DWORD), ('width', w.LONG), ('height', w.LONG), ('planes', w.WORD),
                        ('bitCount', w.WORD), ('compression', w.DWORD), ('imageSize', w.DWORD),
                        ('xppm', w.LONG), ('yppm', w.LONG), ('used', w.DWORD), ('important', w.DWORD)]

        class BitmapInfo(c.Structure):
            _fields_ = [('header', BitmapInfoHeader), ('colors', w.DWORD*3)]

        class Blend(c.Structure):
            _fields_ = [('operation', c.c_ubyte), ('flags', c.c_ubyte), ('alpha', c.c_ubyte), ('format', c.c_ubyte)]

        self.info_type, self.blend_type = BitmapInfo, Blend
        self.user.GetAncestor.argtypes = (w.HWND, w.UINT)
        self.user.GetAncestor.restype = w.HWND
        self.hwnd = self.user.GetAncestor(window.winfo_id(), 2)
        self.user.GetWindowLongW.argtypes = (w.HWND, c.c_int)
        self.user.SetWindowLongW.argtypes = (w.HWND, c.c_int, w.LONG)
        self.user.GetDC.argtypes = (w.HWND,)
        self.user.GetDC.restype = w.HDC
        self.user.ReleaseDC.argtypes = (w.HWND, w.HDC)
        self.gdi.CreateCompatibleDC.argtypes = (w.HDC,)
        self.gdi.CreateCompatibleDC.restype = w.HDC
        self.gdi.DeleteDC.argtypes = (w.HDC,)
        self.gdi.CreateDIBSection.argtypes = (w.HDC, c.POINTER(BitmapInfo), w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD)
        self.gdi.CreateDIBSection.restype = w.HBITMAP
        self.gdi.SelectObject.argtypes = (w.HDC, w.HANDLE)
        self.gdi.SelectObject.restype = w.HANDLE
        self.gdi.DeleteObject.argtypes = (w.HANDLE,)
        self.user.UpdateLayeredWindow.argtypes = (w.HWND, w.HDC, c.POINTER(w.POINT), c.POINTER(w.SIZE),
                                                 w.HDC, c.POINTER(w.POINT), w.DWORD, c.POINTER(Blend), w.DWORD)
        self.dc = self.gdi.CreateCompatibleDC(None)
        if not self.dc:
            raise c.WinError(c.get_last_error())
        self.bitmap = self.original = None
        self.bits = c.c_void_p()
        self.size = None
        self.reset_style()

    def reset_style(self):
        style = self.user.GetWindowLongW(self.hwnd, -20)
        # Tk's global-alpha/color-key call must be cleared before switching to
        # per-pixel alpha. WS_EX_TOOLWINDOW keeps the ornament out of Alt+Tab.
        self.user.SetWindowLongW(self.hwnd, -20, style & ~0x80000)
        self.user.SetWindowLongW(self.hwnd, -20, style | 0x80000 | 0x80)

    def present(self, image, x, y, opacity):
        c, w = self.c, self.w
        width, height = image.size
        if self.size != image.size:
            if self.bitmap:
                self.gdi.SelectObject(self.dc, self.original)
                self.gdi.DeleteObject(self.bitmap)
            info = self.info_type()
            info.header.size = c.sizeof(info.header)
            info.header.width, info.header.height = width, -height
            info.header.planes, info.header.bitCount = 1, 32
            self.bitmap = self.gdi.CreateDIBSection(self.dc, c.byref(info), 0, c.byref(self.bits), None, 0)
            if not self.bitmap:
                raise c.WinError(c.get_last_error())
            self.original = self.gdi.SelectObject(self.dc, self.bitmap)
            self.size = image.size
        # Preserve alpha zero outside the artwork. Windows passes mouse input
        # through those pixels instead of capturing the whole backing rectangle.
        pixels = image.convert('RGBa').tobytes('raw', 'BGRa')
        c.memmove(self.bits, pixels, len(pixels))
        screen = self.user.GetDC(None)
        try:
            position, size, origin = w.POINT(x, y), w.SIZE(width, height), w.POINT(0, 0)
            blend = self.blend_type(0, 0, round(opacity*255), 1)
            if not self.user.UpdateLayeredWindow(self.hwnd, screen, c.byref(position), c.byref(size), self.dc,
                                                c.byref(origin), 0, c.byref(blend), 2):
                raise c.WinError(c.get_last_error())
        finally:
            self.user.ReleaseDC(None, screen)

    def close(self):
        if self.bitmap:
            self.gdi.SelectObject(self.dc, self.original)
            self.gdi.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.dc:
            self.gdi.DeleteDC(self.dc)
            self.dc = None
