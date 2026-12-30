"""The large picture: fit or 100%, before/after, crop and the neutral picker."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

BACK = QColor("#1c1c1c")


class Viewer(QWidget):
    view_changed = Signal()             # needs a new render
    picked = Signal(float, float)       # position in the finished picture, 0..1
    crop_changed = Signal(list)
    zoom_toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.full_size = None       # finished picture at 100%
        self.actual = False         # showing 100%
        self.centre = QPointF(.5, .5)
        self.after = self.before = None
        self.shown = None           # (region, out size) of the current pictures
        self.compare = self.hold_before = self.picking = self.cropping = False
        self.crop = [0., 0., 1., 1.]
        self.ratio = None           # width / height in frame fractions, or None
        self.split = .5
        self.message = ""
        self._drag = None

    # -- geometry, in physical pixels ---------------------------------------
    def _screen(self):
        r = self.devicePixelRatioF()
        return max(1, round(self.width() * r)), max(1, round(self.height() * r))

    def _origin(self, out):
        """Where the picture's top left corner is on screen."""
        w, h = self._screen()
        if not self.actual:
            return (w - out[0]) // 2, (h - out[1]) // 2
        def place(size, screen, c):
            if size <= screen:
                return (screen - size) // 2
            return -round(min(max(c * size - screen / 2, 0), size - screen))
        return place(out[0], w, self.centre.x()), place(out[1], h, self.centre.y())

    def layout_for(self):
        """(out size, region or None) that a render should have now."""
        if not self.full_size:
            return None
        W, H = self.full_size
        w, h = self._screen()
        if self.actual:
            x, y = self._origin((W, H))
            x0, y0 = max(0, -x), max(0, -y)
            return (W, H), (x0, y0, min(W - x0, w), min(H - y0, h))
        m = round(16 * self.devicePixelRatioF())
        s = min((w - 2 * m) / W, (h - 2 * m) / H, 1.0)
        return (max(1, round(W * s)), max(1, round(H * s))), None

    def _picture_rect(self):
        lay = self.layout_for()
        if not lay:
            return QRectF()
        r = self.devicePixelRatioF()
        x, y = self._origin(lay[0])
        return QRectF(x / r, y / r, lay[0][0] / r, lay[0][1] / r)

    # -- state ----------------------------------------------------------------
    def set_photo(self, size):
        self.after = self.before = self.shown = None
        self.full_size = size
        self.message = ""
        self.update()

    def set_size(self, size):
        if size != self.full_size:
            self.full_size = size
            self.view_changed.emit()

    def set_pictures(self, after, before, out, region):
        self.after, self.before, self.shown = after, before, (out, region)
        self.message = ""
        self.update()

    def set_message(self, text):
        self.message = text
        self.update()

    def set_actual(self, on, centre=None):
        if self.cropping:
            on = False
        if on != self.actual:
            self.actual = on
            if centre is not None:
                self.centre = centre
            self.zoom_toggled.emit(on)
            self.view_changed.emit()
        self._cursor()
        self.update()

    def _cursor(self):
        self.setCursor(Qt.CursorShape.CrossCursor if self.picking else
                       Qt.CursorShape.OpenHandCursor if self.actual else Qt.CursorShape.ArrowCursor)

    def set_picking(self, on):
        self.picking = on
        self._cursor()

    # -- painting ---------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), BACK)
        r = self.devicePixelRatioF()
        if self.after is not None and self.full_size:
            out, region = self.shown
            now = self.layout_for()[0]
            x, y = self._origin(now)
            k = now[0] / out[0], now[1] / out[1]  # differs only until the next render arrives
            gx, gy, gw, gh = region or (0, 0, *out)
            target = QRectF((x + gx * k[0]) / r, (y + gy * k[1]) / r, gw * k[0] / r, gh * k[1] / r)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, abs(k[0] - 1) > 1e-6)
            showing = self.before if self.hold_before and self.before is not None else self.after
            p.drawImage(target, showing)
            if self.compare and self.before is not None and not self.hold_before and not self.cropping:
                self._paint_split(p, target)
            elif self.hold_before and self.before is not None:
                self._tag(p, "Before", 14, False)
            if self.cropping:
                self._paint_crop(p)
        if self.message:
            f = p.font()
            f.setPointSizeF(f.pointSizeF() * 1.1)
            p.setFont(f)
            box = p.boundingRect(self.rect().adjusted(40, 0, -40, -24),
                                 Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom
                                 | Qt.TextFlag.TextWordWrap, self.message).adjusted(-14, -8, 14, 8)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 190))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor("#e6e6e6"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)

    def _split_x(self):
        r = self._picture_rect().intersected(QRectF(self.rect()))
        return r.left() + r.width() * self.split

    def _paint_split(self, p, target):
        x = self._split_x()
        p.save()
        p.setClipRect(QRectF(0, 0, x, self.height()))
        p.drawImage(target, self.before)
        p.restore()
        v = self._picture_rect().intersected(QRectF(self.rect()))
        p.setPen(QPen(QColor(0, 0, 0, 120), 4))
        p.drawLine(QPointF(x, v.top()), QPointF(x, v.bottom()))
        p.setPen(QPen(QColor("white"), 2))
        p.drawLine(QPointF(x, v.top()), QPointF(x, v.bottom()))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("white"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(x, v.center().y()), 9, 9)
        self._tag(p, "Before", x - 10, True)
        self._tag(p, "After", x + 10, False)

    def _tag(self, p, text, x, right):
        m = p.fontMetrics()
        w = m.horizontalAdvance(text) + 14
        top = max(self._picture_rect().top(), 0) + 10
        box = QRectF(x - w if right else x, top, w, m.height() + 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QColor("white"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    # -- crop ---------------------------------------------------------------------
    def _crop_rect(self):
        f = self._picture_rect()
        l, t, r, b = self.crop
        return QRectF(f.x() + l * f.width(), f.y() + t * f.height(), (r - l) * f.width(), (b - t) * f.height())

    def _paint_crop(self, p):
        f, c = self._picture_rect(), self._crop_rect()
        dark = QColor(0, 0, 0, 150)
        p.fillRect(QRectF(f.left(), f.top(), f.width(), c.top() - f.top()), dark)
        p.fillRect(QRectF(f.left(), c.bottom(), f.width(), f.bottom() - c.bottom()), dark)
        p.fillRect(QRectF(f.left(), c.top(), c.left() - f.left(), c.height()), dark)
        p.fillRect(QRectF(c.right(), c.top(), f.right() - c.right(), c.height()), dark)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        for i in (1, 2):
            x, y = c.left() + c.width() * i / 3, c.top() + c.height() * i / 3
            p.drawLine(QPointF(x, c.top()), QPointF(x, c.bottom()))
            p.drawLine(QPointF(c.left(), y), QPointF(c.right(), y))
        p.setPen(QPen(QColor("white"), 1.5))
        p.drawRect(c)
        p.setBrush(QColor("white"))
        for q in (c.topLeft(), c.topRight(), c.bottomLeft(), c.bottomRight()):
            p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))

    def _corner(self, pos):
        c = self._crop_rect()
        for name, q in (("lt", c.topLeft()), ("rt", c.topRight()), ("lb", c.bottomLeft()), ("rb", c.bottomRight())):
            if (pos - q).manhattanLength() < 28:
                return name
        return "move" if c.contains(pos) else None

    def _drag_crop(self, pos):
        kind, start, (l, t, r, b) = self._drag
        f = self._picture_rect()
        dx, dy = (pos.x() - start.x()) / f.width(), (pos.y() - start.y()) / f.height()
        if kind == "move":
            dx, dy = min(max(dx, -l), 1 - r), min(max(dy, -t), 1 - b)
            self.crop = [l + dx, t + dy, r + dx, b + dy]
        else:
            low = .05
            fx, fy = (r if kind[0] == "l" else l), (b if kind[1] == "t" else t)  # the corner that stays
            sx, sy = (-1 if kind[0] == "l" else 1), (-1 if kind[1] == "t" else 1)
            mw, mh = (fx if sx < 0 else 1 - fx), (fy if sy < 0 else 1 - fy)
            w = min(max((r - l) + sx * dx, low), mw)
            h = min(max((b - t) + sy * dy, low), mh)
            if self.ratio:
                w = max(w, h * self.ratio)
                w = min(w, mw, mh * self.ratio)
                h = w / self.ratio
            x, y = fx + sx * w, fy + sy * h
            self.crop = [min(fx, x), min(fy, y), max(fx, x), max(fy, y)]
        self.update()

    def set_ratio(self, ratio):
        """Fit the largest frame with this shape around the current centre."""
        self.ratio = ratio
        if ratio:
            l, t, r, b = self.crop
            cx, cy, w, h = (l + r) / 2, (t + b) / 2, r - l, b - t
            w, h = (w, w / ratio) if w / ratio >= h else (h * ratio, h)
            s = min(1, 1 / w, 1 / h)
            w, h = w * s, h * s
            l, t = min(max(cx - w / 2, 0), 1 - w), min(max(cy - h / 2, 0), 1 - h)
            self.crop = [l, t, l + w, t + h]
            self.crop_changed.emit(list(self.crop))
        self.update()

    # -- mouse ----------------------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or self.after is None:
            return
        pos = e.position()
        if self.cropping:
            kind = self._corner(pos)
            self._drag = (kind, pos, list(self.crop)) if kind else None
        elif self.picking:
            r = self._picture_rect()
            if r.contains(pos):
                self.picked.emit((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())
        elif self.compare and abs(pos.x() - self._split_x()) < 14:
            self._drag = ("split",)
        elif self.actual:
            self._drag = ("pan", pos, QPointF(self._picture_rect().topLeft()))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self._drag:
            if self.cropping:
                k = self._corner(pos)
                self.setCursor({"lt": Qt.CursorShape.SizeFDiagCursor, "rb": Qt.CursorShape.SizeFDiagCursor,
                                "rt": Qt.CursorShape.SizeBDiagCursor, "lb": Qt.CursorShape.SizeBDiagCursor,
                                "move": Qt.CursorShape.SizeAllCursor}.get(k, Qt.CursorShape.ArrowCursor))
            elif self.compare and not self.picking and abs(pos.x() - self._split_x()) < 14:
                self.setCursor(Qt.CursorShape.SplitHCursor)
            else:
                self._cursor()
            return
        if self.cropping:
            self._drag_crop(pos)
        elif self._drag[0] == "split":
            r = self._picture_rect().intersected(QRectF(self.rect()))
            self.split = min(max((pos.x() - r.left()) / max(r.width(), 1), 0), 1)
            self.update()
        else:
            _, start, origin = self._drag
            r = self._picture_rect()
            x, y = origin.x() + pos.x() - start.x(), origin.y() + pos.y() - start.y()
            cx = min(max((self.width() / 2 - x) / r.width(), 0), 1)
            cy = min(max((self.height() / 2 - y) / r.height(), 0), 1)
            self.centre = QPointF(cx, cy)
            self.view_changed.emit()
            self.update()

    def mouseReleaseEvent(self, _):
        if self._drag and self.cropping:
            self.crop_changed.emit(list(self.crop))
        self._drag = None
        self._cursor()

    def mouseDoubleClickEvent(self, e):
        if self.cropping or self.picking or self.after is None:
            return
        r = self._picture_rect()
        c = QPointF(min(max((e.position().x() - r.x()) / max(r.width(), 1), 0), 1),
                    min(max((e.position().y() - r.y()) / max(r.height(), 1), 0), 1))
        self.set_actual(not self.actual, c)

    def resizeEvent(self, _):
        self.view_changed.emit()
