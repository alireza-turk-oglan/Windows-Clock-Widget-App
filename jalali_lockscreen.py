"""Jalali date and time on the Windows lock screen.

Windows does not let ordinary programs draw on the lock screen, so the text is
painted onto the lock screen picture, which is replaced whenever it changes.
The user's own picture is kept and put back when the feature is turned off.
"""
import glob
import hashlib
import os
import queue
import threading
import time
from concurrent.futures import Future

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen)

# --- Drawing ------------------------------------------------------------------
def make_font(family, px):
    f = QFont()
    f.setFamilies([family, "Vazir"])      # Vazir covers letters a font lacks
    f.setPixelSize(max(1, round(px)))
    f.setBold(True)
    return f


def text_path(text, family, px):
    """Outline of a line of text, centered on the origin."""
    font = make_font(family, px)
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)      # joined Persian letters overlap
    path.addText(QPointF(0, 0), font, text)
    fm = QFontMetricsF(font)
    return path.translated(-path.boundingRect().center().x(),
                           (fm.ascent() - fm.descent()) / 2)


def cover(image, w, h):
    """Scale and crop to fill the screen."""
    if image is None or image.isNull():
        out = QImage(w, h, QImage.Format_RGB32)
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor("#12263f"))
        g.setColorAt(0.55, QColor("#1f5673"))
        g.setColorAt(1, QColor("#c8795a"))
        p = QPainter(out)
        p.fillRect(out.rect(), g)
        p.end()
        return out
    s = image.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return s.copy((s.width() - w) // 2, (s.height() - h) // 2, w, h).convertToFormat(
        QImage.Format_RGB32)


def blurred(image, factor):
    """Cheap wide blur: shrink by the factor in halves, then enlarge in doubles."""
    if factor <= 1:
        return image
    w, h = image.width(), image.height()
    sizes = [(w, h)]
    while factor > 2:
        factor /= 2
        w, h = max(1, w // 2), max(1, h // 2)
        sizes.append((w, h))
        image = image.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    image = image.scaled(max(1, round(w / factor)), max(1, round(h / factor)),
                         Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    for size in reversed(sizes):
        image = image.scaled(*size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return image


def blur_factor(percent, screen_height):
    """0 to 100 percent as a shrink factor that looks the same at any resolution."""
    return 2 ** (percent * 0.07) * screen_height / 1080 if percent else 1


class Canvas:
    """The picture being drawn, and what the styles need to know about it."""

    def __init__(self, base, cfg):
        self.w, self.h = base.width(), base.height()
        self.blur = blur_factor(cfg["lock_blur"], self.h)
        self.base = blurred(base, blur_factor(cfg["lock_bg_blur"], self.h))
        self.image = QImage(self.base)
        self.p = QPainter(self.image)
        self.p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)

    def glass(self, rect, radius, u, panel, border):
        """Frosted panel showing the blurred background."""
        p, shape = self.p, QPainterPath()
        shape.addRoundedRect(rect, radius, radius)
        tint = QColor(panel)
        tint.setAlpha(95)
        p.save()
        p.setClipPath(shape)
        p.drawImage(0, 0, blurred(self.base, self.blur))
        p.fillPath(shape, tint)
        p.restore()
        if border is not None:
            line = QColor(border)
            line.setAlpha(90)
            p.setPen(QPen(line, 1.5 * u))
            p.setBrush(Qt.NoBrush)
            p.drawPath(shape)
        return shape

    def shadow(self, path, u):
        self.p.fillPath(path.translated(0, 2 * u), QColor(0, 0, 0, 110))

    def glow(self, path, size, color, filled=True):
        """Smooth neon light; size is the reach of the light in pixels."""
        reach = 2.2 * size
        area = path.boundingRect().adjusted(-reach, -reach, reach, reach).toAlignedRect()
        light = QImage(area.size(), QImage.Format_ARGB32_Premultiplied)
        light.fill(Qt.transparent)
        q = QPainter(light)
        q.setRenderHint(QPainter.Antialiasing)
        q.translate(-area.topLeft())
        q.setPen(QPen(color, size * 0.16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        q.setBrush(color if filled else Qt.NoBrush)
        q.drawPath(path)
        q.end()
        # A wide soft halo, then tighter and brighter light close to the shape.
        for spread, opacity in ((0.75, 0.85), (0.35, 0.8), (0.14, 0.9)):
            self.p.setOpacity(opacity)
            self.p.drawImage(area.topLeft(), blurred(light, max(1.01, size * spread)))
        self.p.setOpacity(1)

    def neon_text(self, path, px, color):
        # In proportion to the letters, so that small text stays readable.
        self.glow(path, px * 0.3, color)
        core = QColor(*(255 - (255 - v) // 14
                        for v in (color.red(), color.green(), color.blue())))
        self.p.fillPath(path, core)


# --- Styles -------------------------------------------------------------------
# A style is called twice. With canvas None it only returns the width and height
# of its block; then it draws the block centered on cx, cy. u is the size of a
# pixel on a 1080p screen, times the chosen scale; c holds the colors by role.
def style_line(canvas, cx, cy, u, d, t, fonts, c):
    text = f"{d} - ساعت {t}" if t else d
    path = text_path(text, fonts[1], 40 * u)
    size = path.boundingRect().width() + 88 * u, 96 * u
    if canvas:
        path.translate(cx, cy)
        canvas.glass(QRectF(cx - size[0] / 2, cy - size[1] / 2, *size), size[1] / 2, u,
                     c["panel"], c["border"])
        canvas.shadow(path, u)
        canvas.p.fillPath(path, c["text"])
    return size


def two_lines(cx, cy, u, d, t, fonts, time_px, date_px, gap):
    """Outlines of the time over the date (time may be missing), and their width."""
    big = None
    if t:
        big = text_path(t, fonts[0], time_px * u).translated(cx, cy - 42 * u)
        cy += gap * u
    small = text_path(d, fonts[1], date_px * u).translated(cx, cy)
    return big, small, max(x.boundingRect().width() for x in (big, small) if x)


def style_glass(canvas, cx, cy, u, d, t, fonts, c):
    big, small, content = two_lines(cx, cy, u, d, t, fonts, 96, 36, 78)
    size = max(520 * u, content + 110 * u), (260 if t else 130) * u
    if canvas:
        canvas.glass(QRectF(cx - size[0] / 2, cy - size[1] / 2, *size), 32 * u, u,
                     c["panel"], c["border"])
        if big:
            canvas.shadow(big, u)
            canvas.p.fillPath(big, c["time"])
            canvas.p.fillRect(QRectF(cx - 40 * u, cy + 32 * u, 80 * u, 3 * u), c["accent"])
        canvas.p.fillPath(small, c["date"])
    return size


def style_neon(canvas, cx, cy, u, d, t, fonts, c):
    big, small, content = two_lines(cx, cy, u, d, t, fonts, 125, 48, 90)
    if canvas:
        canvas.p.fillRect(canvas.image.rect(), QColor(6, 4, 20, 120))
        if big:
            canvas.neon_text(big, 125 * u, c["time"])
        canvas.neon_text(small, 48 * u, c["date"])
    return content + 60 * u, (260 if t else 90) * u


def style_neon_glass(canvas, cx, cy, u, d, t, fonts, c):
    big, small, content = two_lines(cx, cy, u, d, t, fonts, 104, 42, 78)
    size = max(540 * u, content + 110 * u), (280 if t else 140) * u
    if canvas:
        shape = canvas.glass(QRectF(cx - size[0] / 2, cy - size[1] / 2, *size),
                             36 * u, u, c["panel"], None)
        canvas.glow(shape, 26 * u, c["border"], filled=False)
        canvas.p.setBrush(Qt.NoBrush)
        canvas.p.setPen(QPen(c["border"].lighter(150), 2 * u))
        canvas.p.drawPath(shape)
        if big:
            canvas.neon_text(big, 104 * u, c["time"])
        canvas.neon_text(small, 42 * u, c["date"])
    return size


# key: (name, drawing function, {role: (name, default color)})
STYLES = {
    "line": ("یک خط شیشه‌ای", style_line, {
        "text": ("متن", "#ffffff"), "panel": ("شیشه", "#0a121e"),
        "border": ("حاشیه", "#ffffff")}),
    "glass": ("کارت شیشه‌ای", style_glass, {
        "time": ("ساعت", "#ffffff"), "date": ("تاریخ", "#eef2f5"),
        "accent": ("خط وسط", "#7fd1ff"), "panel": ("شیشه", "#0a121e"),
        "border": ("حاشیه", "#ffffff")}),
    "neon": ("نئون", style_neon, {
        "time": ("ساعت", "#27e8ff"), "date": ("تاریخ", "#ff4fd8")}),
    "neon_glass": ("نئون شیشه‌ای", style_neon_glass, {
        "time": ("ساعت", "#27e8ff"), "date": ("تاریخ", "#ff4fd8"),
        "border": ("حاشیه", "#8a5bff"), "panel": ("شیشه", "#0a0820")}),
}
DEFAULT_STYLE = "line"
DEFAULT_FONT = "Vazir"
MARGIN = 0.04                     # kept free at the screen edges, of its height


def style_key(cfg):
    return cfg["lock_style"] if cfg["lock_style"] in STYLES else DEFAULT_STYLE


def style_roles(cfg):
    return STYLES[style_key(cfg)][2]


def style_colors(cfg):
    """Colors of the current style: the user's own where chosen, else the defaults."""
    own = cfg["lock_colors"].get(style_key(cfg), {})
    colors = {}
    for role, (_, default) in style_roles(cfg).items():
        color = QColor(own.get(role, default))
        colors[role] = color if color.isValid() else QColor(default)
    return colors


def layout(w, h, cfg, d, t):
    """Return (drawing arguments, block rectangle, free width, free height).

    The free sizes are how far the block can travel between the screen edges;
    lock_x and lock_y are percentages of them.
    """
    draw = STYLES[style_key(cfg)][1]
    text_font = cfg["lock_font"] or DEFAULT_FONT
    fonts, colors = (cfg["lock_time_font"] or text_font, text_font), style_colors(cfg)
    margin = MARGIN * h
    u = min(h / 1080, w / 1100) * cfg["lock_scale"] / 100
    bw, bh = draw(None, 0, 0, u, d, t, fonts, colors)
    fit = min((w - 2 * margin) / bw, (h - 2 * margin) / bh)
    if fit < 1:                   # too large for this screen: draw it smaller
        u *= fit * 0.99
        bw, bh = draw(None, 0, 0, u, d, t, fonts, colors)
    free_w, free_h = max(0, w - 2 * margin - bw), max(0, h - 2 * margin - bh)
    rect = QRectF(margin + free_w * cfg["lock_x"] / 100,
                  margin + free_h * cfg["lock_y"] / 100, bw, bh)
    return (rect.center().x(), rect.center().y(), u, d, t, fonts, colors), rect, free_w, free_h


def render(base, cfg, d, t):
    """Draw the date d and time t (may be empty) on a copy of the background."""
    args = layout(base.width(), base.height(), cfg, d, t)[0]
    canvas = Canvas(base, cfg)
    STYLES[style_key(cfg)][1](canvas, *args)
    canvas.p.end()
    return canvas.image


# --- Windows lock screen picture ----------------------------------------------
def read_picture():
    from winrt.windows.storage.streams import DataReader
    from winrt.windows.system.userprofile import LockScreen
    stream = LockScreen.get_image_stream()
    size = stream.size
    reader = DataReader(stream.get_input_stream_at(0))
    reader.load_async(size).get()
    data = bytearray(size)
    reader.read_bytes(data)
    return bytes(data)


def set_picture(path):
    from winrt.windows.storage import StorageFile
    from winrt.windows.system.userprofile import LockScreen
    file = StorageFile.get_file_from_path_async(path).get()
    LockScreen.set_image_file_async(file).get()


class LockScreen(QObject):
    """Keeps the lock screen picture up to date from a background thread.

    Slow or failing Windows calls therefore never disturb the taskbar clock.
    Qt also makes the main thread a single-threaded COM apartment, where waiting
    for WinRT calls is not allowed.
    """
    status = Signal(str)
    RETRY_SECONDS = 60

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.original = os.path.join(folder, "original.img")
        # Hash of the picture as Windows returned it after the last restore.
        self.marker = os.path.join(folder, "restored.txt")
        self.cfg = None                # saved settings while turned on
        self.message = ""
        self._shown = None             # texts of the last request
        self._retry_at = 0.0
        self._job = None
        self._base = (None, None)      # (key, background); worker thread only
        self._queue = queue.Queue()
        self._thread = None

    # Main thread
    def configure(self, cfg):
        """Apply saved settings."""
        was_on = self.cfg is not None
        self.cfg = dict(cfg) if cfg["lock_enabled"] else None
        self._shown, self._retry_at = None, 0.0
        if was_on and self.cfg is None:
            self._submit(self._restore)

    def poll(self, texts, size):
        """Called every second; replaces the picture when the text has changed.

        texts maps the settings to (date, time), size is the screen in pixels.
        """
        if (self.cfg is None or time.monotonic() < self._retry_at
                or (self._job is not None and not self._job.done())):
            return
        now = (*texts(self.cfg), size)
        if now != self._shown:
            self._shown = now
            self._job = self._submit(self._publish, self.cfg, *now)

    def suspend(self, timeout=4.0):
        """Put the user's picture back while the program is not running.

        Otherwise the lock screen would keep showing the time of the last exit.
        """
        if self.cfg is None:
            return
        self._shown = None
        self._retry_at = time.monotonic() + self.RETRY_SECONDS   # if sign-out is canceled
        try:
            self._submit(self._restore).result(timeout)
        except Exception:              # timed out; reported by the worker otherwise
            pass

    def _submit(self, function, *args):
        if self._thread is None:
            # A daemon, so a hanging Windows call cannot keep the program alive.
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()
        job = Future()
        self._queue.put((job, function, args))
        return job

    # Worker thread
    def _work(self):
        ready = False
        while True:
            job, function, args = self._queue.get()
            try:
                if not ready:
                    from winrt.runtime import ApartmentType, init_apartment
                    init_apartment(ApartmentType.MULTI_THREADED)
                    ready = True
                os.makedirs(self.folder, exist_ok=True)
                self._report(function(*args))
            except Exception as e:
                self._retry_at = time.monotonic() + self.RETRY_SECONDS
                self._shown = None
                self._report(f"خطا: {e}")
            job.set_result(None)

    def _report(self, message):
        self.message = message
        self.status.emit(message)

    def _back_up(self):
        """Save the user's own picture, never one of ours."""
        have = os.path.exists(self.original)
        if have and not os.path.exists(self.marker):
            return                     # still ours on the lock screen
        data = read_picture()
        if have:
            with open(self.marker, encoding="ascii") as f:
                unchanged = f.read() == hashlib.sha256(data).hexdigest()
        if not have or not unchanged:
            with open(self.original + ".tmp", "wb") as f:
                f.write(data)
            os.replace(self.original + ".tmp", self.original)
        if have:
            os.remove(self.marker)

    def _publish(self, cfg, d, t, size):
        self._back_up()
        source = cfg["lock_image"] or self.original
        key = (source, os.path.getmtime(source), size)
        if self._base[0] != key:
            image = QImage(source)
            if image.isNull():
                raise OSError(f"عکس خوانده نشد: {source}")
            self._base = (key, cover(image, *size))
        # A new name every time, because Windows may cache a picture by its path.
        # Full quality: JPEG otherwise smears the neon colors around the text.
        path = os.path.join(self.folder, f"lock-{time.time_ns()}.jpg")
        if not render(self._base[1], cfg, d, t).save(path, "JPG", 100):
            raise OSError(f"فایل نوشته نشد: {path}")
        set_picture(path)
        self._clean(path)
        return "فعال؛ آخرین به‌روزرسانی " + time.strftime("\u202d%H:%M\u202c")

    def _restore(self):
        if not os.path.exists(self.original) or os.path.exists(self.marker):
            return "غیرفعال"
        # The picture's type is unknown, so convert it to one Windows accepts.
        path = os.path.join(self.folder, f"lock-{time.time_ns()}.png")
        if not QImage(self.original).save(path):
            raise OSError(f"عکس قبلی خوانده نشد: {self.original}")
        set_picture(path)
        with open(self.marker, "w", encoding="ascii") as f:
            f.write(hashlib.sha256(read_picture()).hexdigest())
        self._clean()
        return "غیرفعال؛ عکس قبلی برگشت"

    def _clean(self, keep=None):
        for old in glob.glob(os.path.join(self.folder, "lock-*.*")):
            if old != keep:
                try:
                    os.remove(old)
                except OSError:
                    pass
