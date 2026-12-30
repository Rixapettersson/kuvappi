"""The adjustment sliders, the tone curve and the list of looks."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QScrollArea, QSlider, QToolButton, QVBoxLayout,
                               QWidget)

from .. import color, edit
from ..engine import _curve_table
from ..presets import BUILT_IN

SWATCHES = ["#d64545", "#df8a3a", "#d9c43a", "#58a84e", "#45b3ad", "#4a78d0", "#8a5fd0", "#cc56a8"]


class _Slider(QSlider):
    def wheelEvent(self, e):
        e.ignore()  # the wheel scrolls the panel; it must not change a photo by accident


class _Spin(QDoubleSpinBox):
    def wheelEvent(self, e):
        e.ignore()


class _Label(QLabel):
    double_clicked = Signal()

    def mouseDoubleClickEvent(self, _):
        self.double_clicked.emit()


class Control(QWidget):
    """A name, a number and a slider that stay in step."""
    changed = Signal(float)
    released = Signal()

    def __init__(self, name, lo, hi, default=0.0, decimals=0, suffix="", mired=False, swatch=None):
        super().__init__()
        self.lo, self.hi, self.default, self.mired = lo, hi, default, mired
        self.label = _Label(name)
        self.label.setToolTip("Double-click to reset")
        self.spin = _Spin()
        self.spin.setRange(lo, hi)
        self.spin.setDecimals(decimals)
        self.spin.setSuffix(suffix)
        self.spin.setSingleStep({0: 1, 1: .1, 2: .1}[decimals] if not mired else 50)
        self.spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.spin.setKeyboardTracking(False)
        self.spin.setFixedWidth(76)
        self.spin.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.spin.setAccessibleName(name)
        self.slider = _Slider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.slider.setAccessibleName(name)
        g = QGridLayout(self)
        g.setContentsMargins(0, 2, 0, 2)
        g.setVerticalSpacing(2)
        if swatch:
            dot = QLabel()
            dot.setFixedSize(10, 10)
            dot.setStyleSheet(f"background:{swatch};border-radius:5px")
            g.addWidget(dot, 0, 0)
        g.addWidget(self.label, 0, 1)
        g.addWidget(self.spin, 0, 2)
        g.addWidget(self.slider, 1, 0, 1, 3)
        g.setColumnStretch(1, 1)
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(self.released)
        self.spin.valueChanged.connect(self._typed)
        self.label.double_clicked.connect(self.reset)
        self.set(default)

    def _to_slider(self, v):
        if self.mired:
            return round(1000 * (1 / self.lo - 1 / v) / (1 / self.lo - 1 / self.hi))
        return round(1000 * (v - self.lo) / (self.hi - self.lo))

    def _slid(self, i):
        if self.mired:
            v = round(1 / (1 / self.lo - i / 1000 * (1 / self.lo - 1 / self.hi)) / 10) * 10
        else:
            v = self.lo + i / 1000 * (self.hi - self.lo)
        v = round(v, self.spin.decimals())
        with QSignalBlocker(self.spin):
            self.spin.setValue(v)
        self.changed.emit(self.spin.value())

    def _typed(self, v):
        with QSignalBlocker(self.slider):
            self.slider.setValue(self._to_slider(v))
        self.changed.emit(v)
        self.released.emit()

    def set(self, v):
        v = min(max(v, self.lo), self.hi)
        with QSignalBlocker(self.slider), QSignalBlocker(self.spin):
            self.spin.setValue(v)
            self.slider.setValue(self._to_slider(v))

    def reset(self):
        self.set(self.default)
        self.changed.emit(self.default)
        self.released.emit()


class Curve(QWidget):
    """Five points that move up and down. Double-click puts one back."""
    changed = Signal(list)
    released = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(180)
        self.points = list(edit.CURVE_X)
        self._held = None
        self.setToolTip("Drag a point up to brighten or down to darken. Double-click a point to reset it.")

    def _box(self):
        return QRectF(self.rect()).adjusted(8, 8, -8, -8)

    def _pos(self, i):
        b = self._box()
        return QPointF(b.left() + edit.CURVE_X[i] * b.width(), b.bottom() - self.points[i] * b.height())

    def set(self, points):
        if self._held is None:
            self.points = list(points)
            self.update()

    def _near(self, pos):
        b = self._box()
        return min(range(5), key=lambda i: abs(pos.x() - b.left() - edit.CURVE_X[i] * b.width()))

    def mousePressEvent(self, e):
        self._held = self._near(e.position())
        if (self._pos(self._held) - e.position()).manhattanLength() > 60:
            self._held = None

    def mouseMoveEvent(self, e):
        if self._held is None:
            return
        i, b = self._held, self._box()
        lo = self.points[i - 1] if i else 0.0
        hi = self.points[i + 1] if i < 4 else 1.0
        self.points[i] = round(min(max((b.bottom() - e.position().y()) / b.height(), lo), hi), 3)
        self.update()
        self.changed.emit(list(self.points))

    def mouseReleaseEvent(self, _):
        if self._held is not None:
            self._held = None
            self.released.emit()

    def mouseDoubleClickEvent(self, e):
        i = self._near(e.position())
        lo = self.points[i - 1] if i else 0.0
        hi = self.points[i + 1] if i < 4 else 1.0
        self.points[i] = min(max(edit.CURVE_X[i], lo), hi)
        self.update()
        self.changed.emit(list(self.points))
        self.released.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        b = self._box()
        p.fillRect(b, QColor("#1f1f1f"))
        p.setPen(QPen(QColor("#383838"), 1))
        for i in range(5):
            x, y = b.left() + b.width() * i / 4, b.top() + b.height() * i / 4
            p.drawLine(QPointF(x, b.top()), QPointF(x, b.bottom()))
            p.drawLine(QPointF(b.left(), y), QPointF(b.right(), y))
        p.drawLine(b.bottomLeft(), b.topRight())
        t = _curve_table(self.points)
        p.setPen(QPen(QColor("#e8e8e8"), 1.6))
        if t is None:
            p.drawLine(b.bottomLeft(), b.topRight())
        else:
            p.drawPolyline(QPolygonF([QPointF(b.left() + b.width() * i / 1024, b.bottom() - b.height() * float(t[i]))
                                      for i in range(0, 1025, 8)]))
        p.setBrush(QColor("#e8a33d"))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(5):
            p.drawEllipse(self._pos(i), 5, 5)


class Section(QWidget):
    def __init__(self, title, open_=True):
        super().__init__()
        self.button = QToolButton()
        self.button.setText(title)
        self.button.setObjectName("section")
        self.button.setCheckable(True)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body = QWidget()
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(4, 0, 0, 10)
        self.box.setSpacing(2)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        v.addWidget(self.button)
        v.addWidget(self.body)
        self.button.toggled.connect(self._toggle)
        self.button.setChecked(open_)
        self._toggle(open_)

    def _toggle(self, on):
        self.body.setVisible(on)
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    def add(self, w):
        if isinstance(w, QWidget):
            self.box.addWidget(w)
        else:
            self.box.addLayout(w)
        return w


def small_button(text, tip="", checkable=False):
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return b


class Adjustments(QScrollArea):
    """Emits partial edits: {setting: value}."""
    changed = Signal(dict)
    released = Signal()
    pick_toggled = Signal(bool)
    crop_toggled = Signal(bool)
    ratio_chosen = Signal(object)
    reset_all = Signal()

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedWidth(312)
        inner = QWidget()
        inner.setObjectName("panel")
        v = QVBoxLayout(inner)
        v.setContentsMargins(12, 10, 14, 12)
        v.setSpacing(4)
        self.controls: dict[str, Control] = {}
        self.as_shot = (5500.0, 0.0)
        self.edit = edit.new()

        s = Section("Light")
        self._add(s, "exposure", "Exposure", -5, 5, decimals=2)
        for k in ("contrast", "highlights", "shadows"):
            self._add(s, k, k.capitalize(), -100, 100)
        v.addWidget(s)

        s = Section("Colour")
        self._add(s, "temp", "Temperature", color.TEMP_MIN, color.TEMP_MAX, 5500, suffix=" K", mired=True)
        self._add(s, "tint", "Tint", -color.TINT_MAX, color.TINT_MAX)
        row = QHBoxLayout()
        b = small_button("As shot", "Use the white balance that the camera chose")
        b.clicked.connect(lambda: (self.changed.emit({"temp": None, "tint": None}), self.released.emit()))
        self.pick = small_button("Pick neutral", "Then click something grey or white in the photo", True)
        self.pick.toggled.connect(self.pick_toggled)
        row.addWidget(b)
        row.addWidget(self.pick)
        s.add(row)
        self._add(s, "saturation", "Saturation", -100, 100)
        v.addWidget(s)

        s = Section("Crop and straighten")
        self._add(s, "angle", "Straighten", -15, 15, decimals=1, suffix="°")
        row = QHBoxLayout()
        self.crop = small_button("Crop", "Drag the corners. Press Crop again when you're done (R)", True)
        self.crop.toggled.connect(self.crop_toggled)
        self.ratio = QComboBox()
        self.ratio.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for n, r in (("Any shape", None), ("Original", 0), ("1 : 1", 1), ("4 : 5", .8), ("5 : 4", 1.25),
                     ("3 : 2", 1.5), ("2 : 3", 2 / 3), ("16 : 9", 16 / 9)):
            self.ratio.addItem(n, r)
        self.ratio.activated.connect(lambda _: self.ratio_chosen.emit(self.ratio.currentData()))
        self.ratio.setEnabled(False)
        self.crop.toggled.connect(self.ratio.setEnabled)
        row.addWidget(self.crop)
        row.addWidget(self.ratio)
        s.add(row)
        v.addWidget(s)

        s = Section("Tone curve", False)
        self.curve = s.add(Curve())
        self.curve.changed.connect(lambda c: self.changed.emit({"curve": c}))
        self.curve.released.connect(self.released)
        v.addWidget(s)

        s = Section("Colours one by one", False)
        self.mode = QComboBox()
        self.mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for n, k in (("Strength", "hue_saturation"), ("Brightness", "hue_lightness"), ("Hue", "hue")):
            self.mode.addItem(n, k)
        self.mode.currentIndexChanged.connect(lambda _: self.show_edit(self.edit))
        s.add(self.mode)
        self.hues = []
        for i, (n, c) in enumerate(zip(edit.HUES, SWATCHES)):
            w = s.add(Control(n.capitalize(), -100, 100, swatch=c))
            w.changed.connect(lambda x, i=i: self._hue(i, x))
            w.released.connect(self.released)
            self.hues.append(w)
        v.addWidget(s)

        s = Section("Detail")
        d = edit.LOOK_DEFAULTS
        self._add(s, "sharpening", "Sharpening", 0, 100, d["sharpening"])
        self._add(s, "noise_luma", "Grain removal", 0, 100, d["noise_luma"])
        self._add(s, "noise_colour", "Colour noise removal", 0, 100, d["noise_colour"])
        v.addWidget(s)

        b = small_button("Reset this photo", "Back to the unedited photo. You can undo this")
        b.clicked.connect(self.reset_all)
        v.addWidget(b)
        v.addStretch(1)
        self.setWidget(inner)

    def _add(self, section, key, name, lo, hi, default=0, **k):
        c = section.add(Control(name, lo, hi, default, **k))
        c.changed.connect(lambda v: self._one(key, v))
        c.released.connect(self.released)
        self.controls[key] = c

    def _one(self, key, v):
        if key in ("temp", "tint"):
            # The two belong together: the first change fixes both.
            self.changed.emit({"temp": self.controls["temp"].spin.value(),
                               "tint": self.controls["tint"].spin.value()} | {key: v})
        else:
            self.changed.emit({key: v})

    def _hue(self, i, v):
        k = self.mode.currentData()
        values = list(self.edit[k])
        values[i] = v
        self.changed.emit({k: values})

    def set_as_shot(self, temp, tint):
        self.as_shot = temp, tint
        self.controls["temp"].default = min(max(temp, color.TEMP_MIN), color.TEMP_MAX)
        self.controls["tint"].default = min(max(tint, -color.TINT_MAX), color.TINT_MAX)

    def show_edit(self, e):
        self.edit = e
        for k, c in self.controls.items():
            v = e[k]
            if v is None:
                v = self.as_shot[0 if k == "temp" else 1]
            c.set(v)
        self.curve.set(e["curve"])
        for c, v in zip(self.hues, e[self.mode.currentData()]):
            c.set(v)


class Looks(QWidget):
    chosen = Signal(str)
    save_wanted = Signal()
    delete_wanted = Signal(str)
    spread_wanted = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.setFixedWidth(208)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        t = QLabel("Looks")
        t.setObjectName("heading")
        v.addWidget(t)
        self.target = QLabel()
        self.target.setWordWrap(True)
        self.target.setObjectName("quiet")
        v.addWidget(self.target)
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemClicked.connect(lambda i: self.chosen.emit(i.data(Qt.ItemDataRole.UserRole)))
        self.list.currentItemChanged.connect(lambda *_: self._buttons())
        v.addWidget(self.list, 1)
        self.save = small_button("Save as a look…", "Keep these settings for other photos. Exposure, white balance "
                                                   "and crop stay with the photo")
        self.save.clicked.connect(self.save_wanted)
        v.addWidget(self.save)
        self.spread = small_button("Copy look to selected", "Give the other selected photos the look of this one")
        self.spread.clicked.connect(self.spread_wanted)
        v.addWidget(self.spread)
        self.delete = small_button("Delete look…")
        self.delete.clicked.connect(lambda: self.delete_wanted.emit(self.list.currentItem().data(
            Qt.ItemDataRole.UserRole)))
        v.addWidget(self.delete)
        self._buttons()

    def _buttons(self):
        i = self.list.currentItem()
        self.delete.setVisible(bool(i) and i.data(Qt.ItemDataRole.UserRole) not in BUILT_IN)

    def fill(self, names):
        self.list.clear()
        for n in names:
            i = QListWidgetItem(n)
            i.setData(Qt.ItemDataRole.UserRole, n)
            i.setToolTip("Built-in look" if n in BUILT_IN else "Your look")
            self.list.addItem(i)
        self._buttons()

    def mark(self, name):
        """Highlight the look that the photo has now, if it has one."""
        for r in range(self.list.count()):
            if self.list.item(r).data(Qt.ItemDataRole.UserRole) == name:
                self.list.setCurrentRow(r)
                return
        self.list.setCurrentRow(-1)
        self.list.clearSelection()
