"""The photo list shared by the gallery and the filmstrip."""
from __future__ import annotations

import json

from PySide6.QtCore import QAbstractListModel, QItemSelectionModel, QModelIndex, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QListView, QStyle, QStyledItemDelegate

from ..picking import FLAGS
from .dialogs import plain

PICTURE = Qt.ItemDataRole.UserRole + 1
EDITED = Qt.ItemDataRole.UserRole + 2
PICK = Qt.ItemDataRole.UserRole + 3
GREEN = QColor("#5fbf5a")
ORANGE = QColor("#e8a33d")
BOX = 16


def chip(p: QPainter, text: str, area: QRect, corner: Qt.AlignmentFlag, colour="#f0f0f0"):
    """A small label on top of the picture."""
    w = min(p.fontMetrics().horizontalAdvance(text) + 12, area.width())
    r = QStyle.alignedRect(Qt.LayoutDirection.LeftToRight, corner, QSize(w, p.fontMetrics().height() + 4), area)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(20, 20, 20, 205))
    p.drawRoundedRect(r, 4, 4)
    p.setPen(QColor(colour))
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)


def tick(p: QPainter, x: float, y: float, size: float):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(GREEN)
    p.drawEllipse(QRectF(x, y, size, size))
    p.setPen(QPen(QColor("#10240f"), size / 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline([QPointF(x + size * a, y + size * b) for a, b in ((.27, .53), (.44, .69), (.74, .34))])


def box(p: QPainter, r: QRect, state: Qt.CheckState):
    """A tick box, the same for one photo and for all of them."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    empty = state == Qt.CheckState.Unchecked
    p.setPen(QPen(QColor("#8a8a8a") if empty else ORANGE, 1.5))
    p.setBrush(QColor("#1f1f1f") if empty else ORANGE)
    p.drawRoundedRect(QRectF(r).adjusted(1, 1, -1, -1), 3, 3)
    if not empty:
        p.setPen(QPen(QColor("#1a1a1a"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        line = ((.27, .53), (.44, .69), (.74, .34)) if state == Qt.CheckState.Checked else ((.3, .5), (.7, .5))
        p.drawPolyline([QPointF(r.x() + r.width() * a, r.y() + r.height() * b) for a, b in line])
    p.restore()


class SelectAll(QCheckBox):
    """Ticked when every photo shown is selected, a dash when only some are."""

    def __init__(self):
        super().__init__("Select all")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the keys belong to the photos
        self.setToolTip("Select every photo shown here, or none (Ctrl+A selects all)")

    def sizeHint(self):
        m = self.fontMetrics()
        return QSize(BOX + 8 + m.horizontalAdvance(self.text()) + 4, max(BOX, m.height()) + 8)

    minimumSizeHint = sizeHint

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def show_count(self, n, total):
        self.setCheckState(Qt.CheckState.Unchecked if not n else Qt.CheckState.Checked if n == total
                           else Qt.CheckState.PartiallyChecked)

    def paintEvent(self, _):
        p = QPainter(self)
        box(p, QRect(0, (self.height() - BOX) // 2, BOX, BOX), self.checkState())
        p.setPen(QColor("#dcdcdc"))
        p.drawText(self.rect().adjusted(BOX + 8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class Photos(QAbstractListModel):
    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.project = None
        self.keys: list[str] = []
        self.rows: dict[str, int] = {}
        self.pictures: dict[str, tuple[str, QPixmap]] = {}
        self.asked: dict[str, str] = {}
        thumbs.ready.connect(self._ready)

    def show_project(self, project):
        self.beginResetModel()
        self.thumbs.clear()
        self.project = project
        self._set(project.files if project else [])
        self.pictures.clear()
        self.asked.clear()
        self.endResetModel()

    def _set(self, keys):
        self.keys = list(keys)
        self.rows = {k: i for i, k in enumerate(self.keys)}

    def show_keys(self, keys):
        """Show only some of the event's photos."""
        self.beginResetModel()
        self._set(keys)
        self.endResetModel()

    def _pick(self, row):
        """The photo's pick, and whether it's the first one shown of its situation."""
        p = self.project.pick(self.keys[row])
        before = self.project.pick(self.keys[row - 1]) if row else {}
        return {**p, "first": bool(p.get("situation")) and p["situation"] != before.get("situation")}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def _version(self, key):
        return json.dumps(self.project.edit(key)) if self.project.is_edited(key) else ""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        key = self.keys[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return key.rsplit("/", 1)[-1]
        if role == Qt.ItemDataRole.ToolTipRole:
            p = self.project.pick(key)
            notes = [f"Situation {p['situation']}, view {p['view']}"] if p.get("situation") else []
            notes += [FLAGS[f] for f in p.get("flags", []) if f in FLAGS]
            return plain("\n".join([key, *notes]))
        if role == PICK:
            return self._pick(index.row())
        if role == EDITED:
            return self.project.is_edited(key)
        if role == PICTURE:
            v = self._version(key)
            have = self.pictures.get(key)
            if (have is None or have[0] != v) and self.asked.get(key) != v:
                self.asked[key] = v
                p = self.project
                self.thumbs.request(key, v, p.file(key), p.edit(key) if v else None, p.base_ev(key))
            return have[1] if have else None
        return None

    def _ready(self, key, version, image):
        if key in self.rows and self.asked.get(key) == version:
            self.pictures[key] = version, QPixmap.fromImage(image)
            self.refresh(key)

    def refresh(self, key):
        if key in self.rows:
            i = self.index(self.rows[key])
            self.dataChanged.emit(i, i)

    def refresh_all(self):
        if self.keys:
            self.dataChanged.emit(self.index(0), self.index(len(self.keys) - 1))


class Tile(QStyledItemDelegate):
    def __init__(self, size: QSize, names: bool, parent=None):
        super().__init__(parent)
        self.size, self.names = size, names

    def sizeHint(self, *_):
        return self.size

    @staticmethod
    def box_rect(tile: QRect) -> QRect:
        """Where a photo's tick box is."""
        return QRect(tile.x() + 10, tile.bottom() - 3 - 20, BOX, BOX)

    def paint(self, p: QPainter, option, index):
        p.save()
        r = option.rect.adjusted(3, 3, -3, -3)
        selected = option.state & QStyle.StateFlag.State_Selected
        current = option.widget is not None and option.widget.currentIndex() == index
        p.fillRect(r, QColor("#4a4a4a" if selected else "#2c2c2c"))
        area = r.adjusted(6, 6, -6, -(24 if self.names else 6))
        pic = index.data(PICTURE)
        if pic is None or pic.isNull():
            p.setPen(QColor("#8a8a8a"))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "…" if pic is None else "Can't be read")
        else:
            s = pic.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            at = QRect(area.x() + (area.width() - s.width()) // 2, area.y() + (area.height() - s.height()) // 2,
                       s.width(), s.height())
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(at, pic)
        pick = index.data(PICK) or {}
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        inner = area.adjusted(4, 4, -4, -4)
        if pick.get("on") and pic is not None and not pic.isNull():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(GREEN, 3))
            p.drawRect(at)
        if self.names:
            if pick.get("first"):
                chip(p, f"Situation {pick['situation']}", inner, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
            notes = [FLAGS[f] for f in pick.get("flags", []) if f in FLAGS]
            if notes:
                chip(p, ", ".join(notes), inner, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, "#ffc36b")
        if pick.get("on"):
            tick(p, inner.x(), inner.y(), 24 if self.names else 16)
        if self.names:
            b = self.box_rect(option.rect)
            box(p, b, Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
            text = QRect(b.right() + 7, r.bottom() - 22, r.right() - 8 - b.right() - 7, 20)
            p.setPen(QColor("#d0d0d0"))
            p.drawText(text, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideMiddle, text.width() - 56))
            if index.data(EDITED):
                p.setPen(QColor("#e8a33d"))
                p.drawText(text, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "Edited")
        elif index.data(EDITED):
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor("#e8a33d"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(r.right() - 13, r.top() + 5, 8, 8)
        if current:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#e8a33d"), 2))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        p.restore()


class Grid(QListView):
    """The gallery. A click on a photo's tick box adds it to the selection or takes it out."""
    on_box = False

    def _toggle(self, e) -> bool:
        i = self.indexAt(e.position().toPoint())
        self.on_box = (i.isValid() and e.button() == Qt.MouseButton.LeftButton
                       and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier  # Shift selects a range as usual
                       and Tile.box_rect(self.visualRect(i)).adjusted(-6, -5, 6, 5).contains(e.position().toPoint()))
        if self.on_box:
            sm = self.selectionModel()
            sm.setCurrentIndex(i, QItemSelectionModel.SelectionFlag.NoUpdate)
            sm.select(i, QItemSelectionModel.SelectionFlag.Toggle)
        return self.on_box

    def mousePressEvent(self, e):
        if not self._toggle(e):
            super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if not self._toggle(e):  # two quick clicks on the box don't open the photo
            super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e):
        if not self.on_box:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.on_box:
            self.on_box = False
        else:
            super().mouseReleaseEvent(e)


def make_view(model, size: QSize, strip: bool) -> QListView:
    v = QListView() if strip else Grid()
    v.setModel(model)
    v.setItemDelegate(Tile(size, not strip, v))
    v.setViewMode(QListView.ViewMode.IconMode)
    v.setMovement(QListView.Movement.Static)
    v.setResizeMode(QListView.ResizeMode.Adjust)
    v.setUniformItemSizes(True)
    v.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    v.setSelectionRectVisible(not strip)
    v.setDragEnabled(False)
    if strip:
        v.setFlow(QListView.Flow.LeftToRight)
        v.setWrapping(False)
        v.setFixedHeight(size.height() + 14)
        v.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        v.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    else:
        v.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    return v
