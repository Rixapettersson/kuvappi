from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QFile, QItemSelectionModel, QLockFile, QProcess, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QToolBar,
                               QVBoxLayout, QWidget)

from .. import color, edit as E
from .. import engine, picking
from ..presets import Presets
from ..project import SUFFIX, Project, ProjectError
from ..update import LAUNCHER
from .dialogs import ExportDialog, NewEvent, PickDialog, count, pictures_dir
from .gallery import Photos, SelectAll, make_view
from .panels import Adjustments, Looks
from .updates import Updates
from .viewer import Viewer
from .workers import Exporter, Picker, Renderer, Store, Thumbs

APP = "Kuvappi"


class Change(QUndoCommand):
    """New settings for one or more photos."""

    def __init__(self, window, text, changes: dict[str, tuple[dict, dict]]):
        super().__init__(text)
        self.window, self.changes = window, changes

    def redo(self):
        self.window.put({k: new for k, (_, new) in self.changes.items()})

    def undo(self):
        self.window.put({k: old for k, (old, _) in self.changes.items()})


class PickChange(QUndoCommand):
    """Photos picked or left out."""

    def __init__(self, window, text, changes: dict[str, tuple[dict, dict]]):
        super().__init__(text)
        self.window, self.changes = window, changes

    def redo(self):
        self.window.put_picks({k: new for k, (_, new) in self.changes.items()})

    def undo(self):
        self.window.put_picks({k: old for k, (old, _) in self.changes.items()})


SHOW = {"all": "All photos", "picked": "Picked", "rest": "Not picked", "check": "To check"}


class Window(QMainWindow):
    def __init__(self, data_dir: Path, cache_dir: Path, settings: QSettings, events_dir: Path | None = None,
                 updater=None):
        super().__init__()
        self.updates = Updates(self, updater) if updater else None
        self.restart: list[str] | None = None
        self.settings = settings
        self.events_dir = events_dir or pictures_dir()
        self.project: Project | None = None
        self.lock: QLockFile | None = None
        self.key: str | None = None
        self.edit = E.new()
        self.exporter: Exporter | None = None
        self.picker: Picker | None = None
        self.measure_dir = cache_dir / "measured"
        self.last_folder: Path | None = None
        self.dragging = False
        self.presets = Presets(data_dir / "looks")
        self.store = Store(self)
        self.renderer = Renderer(self.store, self)
        self.thumbs = Thumbs(cache_dir / "thumbs", self)
        self.photos = Photos(self.thumbs, self)
        self.undo = QUndoStack(self)
        self.undo.setUndoLimit(300)
        self.setWindowTitle(APP)
        self.resize(1440, 900)

        self._build()
        self._toolbar()

        self.store.loaded.connect(self._loaded)
        self.store.improved.connect(self._improved)
        self.store.failed.connect(self._failed)
        self.renderer.done.connect(self._drawn)
        self.commit_timer = self._timer(600, self.commit)
        self.save_timer = self._timer(1000, self.save)
        self.settle_timer = self._timer(140, self._settle)
        self._mode()

    def _timer(self, ms, slot):
        t = QTimer(self)
        t.setSingleShot(True)
        t.setInterval(ms)
        t.timeout.connect(slot)
        return t

    # -- building ---------------------------------------------------------------
    def _build(self):
        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)
        # start page
        start = QWidget()
        start.setObjectName("page")
        self.recent = QListWidget()
        self.recent.setFixedWidth(520)
        self.recent.setMaximumHeight(300)
        self.recent.itemActivated.connect(lambda i: self.open_event(i.data(Qt.ItemDataRole.UserRole)))
        self.recent.itemClicked.connect(lambda i: self.open_event(i.data(Qt.ItemDataRole.UserRole)))
        title = QLabel(APP)
        title.setObjectName("title")
        sub = QLabel("Choose a memory card or a folder of RAW photos to begin. Your originals are never changed.")
        sub.setObjectName("quiet")
        new = QPushButton("New event…")
        new.setObjectName("primary")
        new.clicked.connect(self.new_event)
        open_ = QPushButton("Open event…")
        open_.clicked.connect(self.choose_event)
        row = QHBoxLayout()
        row.addWidget(new)
        row.addWidget(open_)
        row.addStretch(1)
        self.recent_title = QLabel("Recent events")
        self.recent_title.setObjectName("heading")
        col = QVBoxLayout()
        col.setSpacing(14)
        col.addStretch(2)
        for w in (title, sub):
            col.addWidget(w)
        col.addLayout(row)
        col.addSpacing(18)
        col.addWidget(self.recent_title)
        col.addWidget(self.recent)
        col.addStretch(3)
        if self.updates:
            self.updates.restart_wanted.connect(self.restart_app)
            col.addWidget(self.updates.row)
            col.addSpacing(16)
        h = QHBoxLayout(start)
        h.addStretch(1)
        h.addLayout(col)
        h.addStretch(1)
        self.pages.addWidget(start)
        # working page
        work = QWidget()
        self.looks = Looks()
        self.looks.chosen.connect(self.apply_look)
        self.looks.save_wanted.connect(self.save_look)
        self.looks.delete_wanted.connect(self.delete_look)
        self.looks.spread_wanted.connect(self.spread_look)
        self.gallery = make_view(self.photos, QSize(232, 200), False)
        self.strip = make_view(self.photos, QSize(128, 96), True)
        self.strip.setSelectionModel(self.gallery.selectionModel())
        self.gallery.doubleClicked.connect(lambda _: self.show_editor())
        self.gallery.installEventFilter(self)
        sm = self.gallery.selectionModel()
        sm.currentChanged.connect(lambda i, _: self._current(i))
        sm.selectionChanged.connect(lambda *_: self._selected())
        self.viewer = Viewer()
        self.viewer.view_changed.connect(self.draw)
        self.viewer.picked.connect(self._picked)
        self.viewer.crop_changed.connect(lambda c: (self.change({"crop": c}), self.commit()))
        self.panel = Adjustments()
        self.panel.changed.connect(self.change)
        self.panel.released.connect(self.commit)
        self.panel.pick_toggled.connect(self.viewer.set_picking)
        self.panel.crop_toggled.connect(self._crop_mode)
        self.panel.ratio_chosen.connect(self._ratio)
        self.panel.reset_all.connect(self.reset_photo)
        editor = QWidget()
        left = QVBoxLayout()
        left.setSpacing(0)
        left.addWidget(self.viewer, 1)
        left.addWidget(self.strip)
        eh = QHBoxLayout(editor)
        eh.setContentsMargins(0, 0, 0, 0)
        eh.setSpacing(0)
        eh.addLayout(left, 1)
        eh.addWidget(self.panel)
        self.modes = QStackedWidget()
        self.modes.addWidget(self._gallery_page())
        self.modes.addWidget(editor)
        wh = QHBoxLayout(work)
        wh.setContentsMargins(0, 0, 0, 0)
        wh.setSpacing(0)
        wh.addWidget(self.looks)
        wh.addWidget(self.modes, 1)
        self.pages.addWidget(work)
        # status
        self.note = QLabel()
        self.bar = QProgressBar()
        self.bar.setFixedWidth(220)
        self.bar.setTextVisible(False)
        self.cancel = QPushButton("Cancel export")
        self.cancel.clicked.connect(lambda: self._cancel_picking() if self.picker else self._cancel_export())
        s = self.statusBar()
        s.setSizeGripEnabled(False)
        s.addWidget(self.note, 1)
        s.addPermanentWidget(self.bar)
        s.addPermanentWidget(self.cancel)
        self.bar.hide()
        self.cancel.hide()

    def _gallery_page(self):
        """The photos, and above them a bar for working on many at once."""
        self.all_box = SelectAll()
        self.all_box.clicked.connect(self._all_or_none)
        self.chosen = QLabel()
        self.chosen.setObjectName("quiet")
        self.look_menu = QMenu(self)
        self.look_menu.triggered.connect(lambda a: self.apply_look(a.data()))
        self.apply = QPushButton()
        self.apply.setObjectName("primary")
        self.apply.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.apply.setToolTip("Choose a look for every selected photo. Exposure, white balance and crop don't change")
        self.apply.setMenu(self.look_menu)
        bar = QWidget()
        bar.setObjectName("bar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(13, 7, 12, 7)
        h.setSpacing(14)
        h.addWidget(self.all_box)
        h.addWidget(self.chosen)
        h.addStretch(1)
        h.addWidget(self.apply)
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(self.gallery, 1)
        return page

    def _all_or_none(self):
        if len(self.selected()) == len(self.photos.keys):
            self.gallery.clearSelection()
        else:
            self.gallery.selectAll()
        self._selected()  # the box shows what is selected, also when nothing changed
        self.gallery.setFocus()

    def _fill_looks(self):
        names = self.presets.names()
        self.looks.fill(names)
        self.look_menu.clear()
        for n in names:
            self.look_menu.addAction(n.replace("&", "&&")).setData(n)

    def _action(self, text, slot, keys=(), tip="", checkable=False):
        a = QAction(text, self)
        a.setShortcuts([QKeySequence(k) for k in keys])
        a.setCheckable(checkable)
        shown = f" ({QKeySequence(keys[0]).toString(QKeySequence.SequenceFormat.NativeText)})" if keys else ""
        a.setToolTip((tip or text) + shown)
        (a.toggled if checkable else a.triggered).connect(slot)
        self.addAction(a)
        return a

    def _toolbar(self):
        t = QToolBar()
        t.setMovable(False)
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(t)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.a_events = self._action("Events", self.close_event, tip="Back to the start page")
        self.a_gallery = self._action("Gallery", self.show_gallery, ("G",))
        self.a_edit = self._action("Edit", self.show_editor, ("E",))
        self.a_undo = self._action("Undo", self._undo, ("Ctrl+Z",))
        self.a_redo = self._action("Redo", self._redo, ("Ctrl+Shift+Z", "Ctrl+Y"))
        self.undo.indexChanged.connect(lambda _: self._undo_state())
        self._undo_state()
        self.a_compare = self._action("Before / after", self._compare, ("B",),
                                      "Split view. Hold Space to see only the unedited photo", True)
        self.a_actual = self._action("100%", lambda on: self.viewer.set_actual(on), ("Z",),
                                     "Every pixel at full size. You can also double-click the photo", True)
        self.viewer.zoom_toggled.connect(self.a_actual.setChecked)
        self.a_prev = self._action("Previous", lambda: self._step(-1), ("Left",), "Previous photo")
        self.a_next = self._action("Next", lambda: self._step(1), ("Right",), "Next photo")
        self.a_crop = self._action("Crop", lambda: self.panel.crop.toggle(), ("R",))
        self.a_all = self._action("Select all", self.gallery.selectAll, ("Ctrl+A",))
        self.a_export = self._action("Export…", self.export, ("Ctrl+E",))
        self.a_best = self._action("Pick best…", self.pick_best, tip="Let the app choose the best photos")
        self.a_pick = self._action("Pick", self.toggle_pick, ("P",), "Pick the selected photos, or leave them out")
        self.show_box = QComboBox()
        self.show_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # letter keys belong to the photos
        self.show_box.setToolTip("Which photos to show. “To check” has doubtful picks, and views that nothing was "
                                 "picked from")
        self.show_box.setMinimumWidth(150)
        for k, text in SHOW.items():
            self.show_box.addItem(text, k)
        self.show_box.activated.connect(lambda _: self.show_only(self.show_box.currentData()))
        for a in (self.a_events, self.a_gallery, self.a_edit):
            t.addAction(a)
        t.addSeparator()
        t.addAction(self.a_best)
        t.addAction(self.a_pick)
        t.addWidget(self.show_box)
        t.addSeparator()
        for a in (self.a_undo, self.a_redo):
            t.addAction(a)
        t.addSeparator()
        for a in (self.a_prev, self.a_next, self.a_compare, self.a_actual):
            t.addAction(a)
        gap = QWidget()
        gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        t.addWidget(gap)
        if self.updates:
            t.addAction(self.updates.action)
            t.widgetForAction(self.updates.action).setObjectName("primary")
        t.addAction(self.a_export)
        self.toolbar = t

    def _mode(self):
        working = self.project is not None
        editing = working and self.modes.currentIndex() == 1
        self.toolbar.setVisible(working)
        self.pages.setCurrentIndex(int(working))
        for a in (self.a_gallery, self.a_edit, self.a_all, self.a_pick):
            a.setEnabled(working)
        self._busy()
        for a in (self.a_prev, self.a_next, self.a_compare, self.a_actual, self.a_crop):
            a.setVisible(editing)
            a.setEnabled(editing)
        self.looks.save.setVisible(editing)
        self.looks.spread.setVisible(editing)
        self.setWindowTitle(f"{self.project.name} – {APP}" if working else APP)
        if not working:
            self._recent()

    def say(self, text, seconds=6):
        self.note.setText(text)
        if seconds:
            QTimer.singleShot(seconds * 1000, lambda: self.note.text() == text and self.note.clear())

    # -- events --------------------------------------------------------------------
    def _recent_paths(self):
        v = self.settings.value("recent", [])
        return [v] if isinstance(v, str) else list(v or [])

    def _recent(self):
        self.recent.clear()
        for p in self._recent_paths():
            if Path(p).exists():
                i = QListWidgetItem(Path(p).stem)
                i.setToolTip(p)
                i.setData(Qt.ItemDataRole.UserRole, p)
                self.recent.addItem(i)
        some = self.recent.count() > 0
        self.recent.setVisible(some)
        self.recent_title.setVisible(some)

    def new_event(self):
        d = NewEvent(self, self.events_dir)
        if d.exec():
            try:
                p = Project.create(self.events_dir, d.name.text().strip(), d.folder.path())
            except (ProjectError, OSError) as e:
                QMessageBox.warning(self, APP, f"The event couldn't be created.\n\n{e}")
                return
            self._use(p)

    def choose_event(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open event", str(self.events_dir), f"Events (*{SUFFIX})")
        if f:
            self.open_event(f)

    def open_event(self, path):
        try:
            p = Project.load(path)
        except ProjectError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self._use(p)

    def _use(self, project: Project):
        lock = QLockFile(str(project.path) + ".lock")
        lock.setStaleLockTime(0)
        if not lock.tryLock(100) and lock.error() == QLockFile.LockError.LockFailedError:
            QMessageBox.warning(self, APP, "This event is already open in another window.")
            return
        if not project.files:
            b = QMessageBox.question(
                self, APP, f"The photos of “{project.name}” aren't in\n{project.source}\n\nIf they're on a card or a "
                "disk, connect it and open the event again. If they have moved, you can show where they are now.\n\n"
                "Choose the folder now?")
            d = b == QMessageBox.StandardButton.Yes and QFileDialog.getExistingDirectory(
                self, "Where are the photos now?", str(Path.home()))
            try:
                if d:
                    project.relocate(d)
            except ProjectError as e:
                QMessageBox.warning(self, APP, str(e))
            if not project.files:
                lock.unlock()
                return
        if self.project:
            self.close_event()
        self.project, self.lock = project, lock
        paths = [str(project.path)] + [p for p in self._recent_paths() if p != str(project.path)]
        self.settings.setValue("recent", paths[:12])
        self.undo.clear()
        self.photos.show_project(project)
        self.show_box.setCurrentIndex(0)
        self._counts()
        self.modes.setCurrentIndex(0)
        self._fill_looks()
        self._mode()
        self.gallery.setCurrentIndex(self.photos.index(0))
        self.gallery.setFocus()
        self._selected()
        text = count(len(project.files))
        if project.recovered:
            text += ". The event file was damaged, so the previous save was opened"
        elif project.missing:
            text += f". {count(project.missing, 'edited or picked photo')} can't be found in {project.source}"
        self.say(text, 0 if project.recovered or project.missing else 6)
        self.save_timer.start()

    def close_event(self) -> bool:
        if self.project is None:
            return True
        if self.exporter:
            QMessageBox.information(self, APP, "Photos are still being exported. Wait for it, or cancel it first.")
            return False
        self._drop_picker()
        self.commit()
        if not self.save():
            if QMessageBox.question(self, APP, "The latest edits couldn't be saved. Close anyway and lose them?") \
                    != QMessageBox.StandardButton.Yes:
                return False
        self.panel.crop.setChecked(False)
        self.key = None
        self.store.clear()
        self.project = None
        self.photos.show_project(None)
        self.undo.clear()
        self.viewer.set_photo(None)
        if self.lock:
            self.lock.unlock()
            self.lock = None
        self._mode()
        return True

    def save(self) -> bool:
        if self.project:
            try:
                self.project.save()
            except OSError as e:
                self.say(f"Your edits couldn't be saved: {e}. Trying again soon.", 0)
                self.save_timer.start(10000)
                return False
            self.save_timer.setInterval(1000)
        return True

    # -- choosing photos --------------------------------------------------------------
    def selected(self) -> list[str]:
        rows = sorted(i.row() for i in self.gallery.selectionModel().selectedIndexes())
        return [self.photos.keys[r] for r in rows]

    def _selected(self):
        n, total = len(self.selected()), len(self.photos.keys)
        self.all_box.show_count(n, total)
        self.chosen.setText(f"{n} of {total} selected")
        self.apply.setText(f"Apply a look to {count(n)}" if n else "Apply a look")
        self.apply.setEnabled(n > 0)
        self.looks.target.setText("A click changes the selected photo." if n == 1 else f"A click changes all {n} selected photos." if n else "Select a photo first.")
        self.looks.list.setEnabled(n > 0)
        self._pick_text()
        self.looks.spread.setEnabled(n > 1)

    def _current(self, index):
        self.commit()
        if not self.project or not index.isValid():
            return
        self.panel.pick.setChecked(False)
        self.panel.crop.setChecked(False)
        self.key = self.photos.keys[index.row()]
        self.edit = self.project.edit(self.key)
        self.viewer.set_photo(None)
        if self.modes.currentIndex() == 1:
            self._open_current()
        self._mark_look()

    def _step(self, d):
        if self.key:
            r = min(max(self.photos.rows[self.key] + d, 0), len(self.photos.keys) - 1)
            self.gallery.selectionModel().setCurrentIndex(self.photos.index(r),
                                                          QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def show_gallery(self):
        if not self.project:
            return
        self.commit()
        self.panel.crop.setChecked(False)
        self.modes.setCurrentIndex(0)
        self._mode()
        if self.key:
            self.gallery.scrollTo(self.photos.index(self.photos.rows[self.key]))
        self.gallery.setFocus()

    def show_editor(self):
        if self.project and self.key:
            here = self.photos.index(self.photos.rows[self.key])
            sm = self.gallery.selectionModel()
            if not sm.isSelected(here):  # a look must not go to other photos than the one being edited
                sm.select(here, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.modes.setCurrentIndex(1)
            self._mode()
            self.strip.setFocus()
            self._open_current()

    def _open_current(self):
        self.strip.scrollTo(self.photos.index(self.photos.rows[self.key]), self.strip.ScrollHint.PositionAtCenter)
        self._want()
        entry = self.store.get(self.key)
        if entry:
            self._loaded(self.key, entry.base_ev)
        else:
            self.panel.show_edit(self.edit)
            self.panel.setEnabled(False)
            self.viewer.set_message(self.store.errors.get(self.key) or "Opening…")

    def _want(self):
        """Tell the reader what to have ready: this photo, the next and the previous."""
        r = self.photos.rows[self.key]
        near = [i for i in (r, r + 1, r - 1) if 0 <= i < len(self.photos.keys)]
        keys = [self.photos.keys[i] for i in near]
        self.store.want([(k, self.project.file(k), self.project.base_ev(k)) for k in keys],
                        (self.edit["noise_luma"] / 100, self.edit["noise_colour"] / 100), self.viewer.actual)

    def _loaded(self, key, base):
        if not self.project or key not in self.photos.rows:
            return
        self.project.set_base_ev(key, base)
        self.save_timer.start()
        entry = self.store.get(key)
        if key != self.key or not entry or self.modes.currentIndex() != 1:
            return
        i = entry.photo.info
        self.panel.set_as_shot(i.temp, i.tint)
        self.panel.show_edit(self.edit)
        self.panel.setEnabled(True)
        self.viewer.set_photo(self._frame(entry))
        self.draw()
        shot = [self.key.rsplit("/", 1)[-1]]
        if i.iso:
            shot.append(f"ISO {i.iso:.0f}")
        if i.shutter:
            shot.append(f"{i.shutter:.1f} s" if i.shutter >= .4 else f"1/{1 / i.shutter:.0f} s")
        if i.aperture:
            shot.append(f"f/{i.aperture:.1f}")
        if i.focal:
            shot.append(f"{i.focal:.0f} mm")
        self.say("   ".join(shot), 0)

    def _improved(self, key):
        if key == self.key:
            self.draw()

    def _failed(self, key, problem):
        if key == self.key:
            self.viewer.set_photo(None)
            self.viewer.set_message(f"This photo can't be opened. {problem}")

    # -- picking -------------------------------------------------------------------------
    def _busy(self):
        """Export and picking share the progress bar, so only one of them runs at a time."""
        free = self.project is not None and not self.exporter and not self.picker
        self.a_export.setEnabled(free)
        self.a_best.setEnabled(free)

    def pick_best(self):
        if not self.project or self.exporter or self.picker:
            return
        d = PickDialog(self, self.project, self.settings.value("pick_how", picking.FEW))
        if d.exec():
            self.settings.setValue("pick_how", d.how())
            self.start_picking(d.how())

    def start_picking(self, how):
        self.commit()
        self.pick_how = how
        p = self.project
        self.picker = Picker([(k, p.file(k)) for k in p.files], self.measure_dir, self)
        self.picker.progress.connect(self._pick_progress)
        self.picker.finished.connect(self._measured)
        self.pick_started = time.monotonic()
        self.bar.setRange(0, len(p.files))
        self.bar.setValue(0)
        self.bar.show()
        self.cancel.setText("Cancel picking")
        self.cancel.setEnabled(True)
        self.cancel.show()
        self._busy()
        self.say("Looking through the photos…", 0)
        self.picker.begin()

    def _pick_progress(self, done, total):
        if self.sender() is not self.picker:
            return
        self.bar.setValue(done)
        s = (time.monotonic() - self.pick_started) / done * (total - done)
        left = f", about {s / 60:.0f} min left" if s > 90 else f", about {s:.0f} s left" if done > 8 else ""
        self.say(f"Looking through the photos: {done} of {total}{left}", 0)

    def _cancel_picking(self):
        self._drop_picker()
        self.say("Picking was cancelled. Nothing changed")

    def _drop_picker(self):
        if self.picker:
            self.picker.stop()
            self.picker = None
            self.bar.hide()
            self.cancel.hide()
            self._busy()

    def _measured(self, measured, cancelled):
        if self.sender() is not self.picker:
            return  # cancelled, or its event was closed
        self._drop_picker()
        unread = [m for m in measured.values() if m.error]
        if len(unread) == len(measured):
            self.say("", 0)
            QMessageBox.warning(self, APP, f"None of the photos could be read, so nothing was picked.\n\n{unread[0].error}")
            return
        new = picking.pick(measured, self.pick_how)
        for k, v in new.items():
            old = self.project.pick(k)
            if old.get("by") == "you":
                v.update(on=bool(old.get("on")), by="you")
        self._push_picks("pick best", new)
        text = f"Picked {len(self.project.picked())} of {count(len(self.project.files))}"
        check = len(self.project.to_check())
        if check:
            text += f". {check} to check"
        if unread:
            text += f". {count(len(unread))} couldn't be read"
        self.say(text + ". P changes a choice, Ctrl+Z undoes", 0)

    def toggle_pick(self):
        keys = self.selected()
        if not keys:
            return
        on = not all(self.project.is_picked(k) for k in keys)
        self._push_picks("pick" if on else "leave out", {k: {**self.project.pick(k), "on": on, "by": "you"} for k in keys})
        self.say(f"{'Picked' if on else 'Left out'}: {count(len(keys))}. {len(self.project.picked())} picked in all")

    def _pick_text(self):
        keys = self.selected() if self.project else []
        self.a_pick.setText("Leave out" if keys and all(self.project.is_picked(k) for k in keys) else "Pick")

    def _push_picks(self, text, new):
        self.commit()
        changes = {k: (self.project.pick(k), v) for k, v in new.items() if v != self.project.pick(k)}
        if changes:
            self.undo.push(PickChange(self, text, changes))

    def put_picks(self, picks):
        for k, v in picks.items():
            self.project.set_pick(k, v)
        self._pick_text()
        self.photos.refresh_all()
        self._counts()
        self.save_timer.start()

    def _shown(self, what):
        p = self.project
        if what == "picked":
            return p.picked()
        if what == "rest":
            return [k for k in p.files if not p.is_picked(k)]
        return p.to_check() if what == "check" else p.files

    def _counts(self):
        for i, (k, text) in enumerate(SHOW.items()):
            self.show_box.setItemText(i, f"{text} ({len(self._shown(k))})")

    def show_only(self, what):
        """Show some of the photos. A photo whose pick changes stays in view until this is chosen again."""
        keys = self._shown(what)
        if not keys:
            self.show_box.setCurrentIndex(0)
            self.say("There are no photos to show there")
            what, keys = "all", self.project.files
        self.commit()
        self.show_box.setCurrentIndex(list(SHOW).index(what))
        old = self.key
        self.photos.show_keys(keys)
        self.gallery.setCurrentIndex(self.photos.index(self.photos.rows.get(old, 0)))
        self._selected()
        if self.modes.currentIndex() == 0:
            self.gallery.scrollTo(self.gallery.currentIndex())
            self.gallery.setFocus()

    # -- drawing ------------------------------------------------------------------------
    def _drawn_edit(self):
        return {**self.edit, "crop": [0., 0., 1., 1.]} if self.viewer.cropping else self.edit

    def _frame(self, entry):
        return engine.frame_size(entry.photo.info.size, self._drawn_edit())

    def draw(self):
        entry = self.store.get(self.key) if self.key else None
        if entry is None or self.modes.currentIndex() != 1:
            return
        self.viewer.full_size = self._frame(entry)
        self._want()
        out, region = self.viewer.layout_for()
        if self.dragging and region is None and out[0] * out[1] > 500_000:
            out = (out[0] // 2, out[1] // 2)  # quick while the slider moves, sharp when it stops
        self.renderer.request(key=self.key, edit=dict(self._drawn_edit()), out=out, region=region,
                              compare=self.a_compare.isChecked() or self.viewer.hold_before)

    def _settle(self):
        self.dragging = False
        self.draw()

    def _drawn(self, r, after, before):
        if r["key"] == self.key and self.project:
            self.viewer.set_pictures(after, before, r["out"], r["region"])

    def _compare(self, on):
        self.viewer.compare = on
        self.viewer.update()
        self.draw()

    def eventFilter(self, obj, e):
        if obj is self.gallery and e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.show_editor()
            return True
        return super().eventFilter(obj, e)

    def hold(self, on):
        """Space bar: only the unedited photo while it's held down."""
        if self.viewer.hold_before != on:
            self.viewer.hold_before = on
            self.draw()
            self.viewer.update()

    # -- editing -----------------------------------------------------------------------
    def change(self, values: dict):
        if not self.key or not self.panel.isEnabled():
            return
        self.edit = E.clean({**self.edit, **values})
        self.panel.show_edit(self.edit)
        self.dragging = True
        self.settle_timer.start()
        self.commit_timer.start()
        self._undo_state(True)
        self.draw()

    def _undo_state(self, pending=False):
        self.a_undo.setEnabled(pending or self.undo.canUndo())
        self.a_redo.setEnabled(self.undo.canRedo())

    def _undo(self):
        self.commit()  # a slider movement that isn't a step yet becomes one first
        self.undo.undo()

    def _redo(self):
        self.commit()
        self.undo.redo()

    def commit(self):
        """Turn what the sliders did into one undo step."""
        self.commit_timer.stop()
        if self.project and self.key:
            old = self.project.edit(self.key)
            if old != self.edit:
                self.undo.push(Change(self, "change", {self.key: (old, self.edit)}))

    def put(self, edits: dict[str, dict]):
        for k, e in edits.items():
            self.project.set_edit(k, e)
            self.photos.refresh(k)
        if self.key in edits:
            self.edit = self.project.edit(self.key)
            self.panel.show_edit(self.edit)
            if self.viewer.cropping:
                self.viewer.crop = list(self.edit["crop"])
                self.viewer.update()
            self.draw()
        self._mark_look()
        self.save_timer.start()

    def apply_to(self, keys, make, text):
        self.commit()
        changes = {}
        for k in keys:
            old = self.project.edit(k)
            new = make(old)
            if new != old:
                changes[k] = old, new
        if changes:
            self.undo.push(Change(self, text, changes))
        return len(changes)

    def apply_look(self, name):
        look, keys = self.presets.look(name), self.selected()
        if not keys:
            return
        n = self.apply_to(keys, lambda e: E.with_look(e, look), f"look “{name}”")
        self._mark_look()
        if n:
            self.say(f"“{name}” is now on {count(len(keys))}. Undo with Ctrl+Z")
        else:
            self.say(f"The selected {'photos already have' if len(keys) > 1 else 'photo already has'} “{name}”")

    def spread_look(self):
        look = E.look(self.edit)
        n = self.apply_to([k for k in self.selected() if k != self.key], lambda e: E.with_look(e, look), "copied look")
        self.say(f"Look copied to {count(n)}" if n else "The selected photos already have this look")

    def _mark_look(self):
        if self.project and self.key:
            now = E.look(self.edit)
            self.looks.mark(next((n for n in self.presets.names() if self.presets.look(n) == now), None))

    def save_look(self):
        name, ok = QInputDialog.getText(self, "Save as a look", "Name of the look")
        name = name.strip()
        if not ok:
            return
        if name in self.presets.own and QMessageBox.question(
                self, APP, f"Replace your look “{name}”? Photos that already use it don't change.") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            self.presets.save(name, self.edit)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, APP, f"The look wasn't saved. {e}")
            return
        self._fill_looks()
        self._mark_look()
        self.say(f"Saved “{name}”")

    def delete_look(self, name):
        if QMessageBox.question(self, APP, f"Move your look “{name}” to the recycle bin? Photos that use it keep "
                                "their settings.") != QMessageBox.StandardButton.Yes:
            return
        if not QFile.moveToTrash(str(self.presets.own[name][0])):
            QMessageBox.warning(self, APP, "It couldn't be moved to the recycle bin, so nothing was deleted.")
        self.presets.reload()
        self._fill_looks()
        self._mark_look()

    def reset_photo(self):
        self.panel.crop.setChecked(False)
        self.apply_to([self.key], lambda _: E.new(), "reset")

    def _picked(self, x, y):
        entry = self.store.get(self.key)
        self.panel.pick.setChecked(False)
        if entry is None:
            return
        proxy = entry.proxy(self.edit)
        h, w = proxy.shape[:2]
        m = engine._placement((w, h), self._drawn_edit(), (1000, 1000))
        px, py = (m @ np.array([x * 1000, y * 1000, 1])).round().astype(int)
        s = proxy[max(0, py - 5):py + 6, max(0, px - 5):px + 6].reshape(-1, 3).mean(0) if s_ok(px, py, w, h) else None
        info = entry.photo.info
        if s is None or min(s) < 1e-4 or max(s / info.wb) > .95:
            self.say("That spot is too dark or too bright to measure. Try another one")
            return
        t, tint = color.temperature(info.wb * s[1] / s, info.xyz_to_cam)
        self.change({"temp": round(min(max(t, color.TEMP_MIN), color.TEMP_MAX)),
                     "tint": round(min(max(tint, -color.TINT_MAX), color.TINT_MAX), 1)})
        self.commit()

    def _crop_mode(self, on):
        entry = self.store.get(self.key) if self.key else None
        if on and entry is None:
            self.panel.crop.setChecked(False)
            return
        if on:
            self.viewer.set_actual(False)
            self.viewer.crop = list(self.edit["crop"])
            self.viewer.ratio = None
            self.panel.ratio.setCurrentIndex(0)
        self.viewer.cropping = on
        if entry:
            self.draw()
        self.viewer.update()

    def _ratio(self, ratio):
        entry = self.store.get(self.key)
        if entry:
            w, h = entry.photo.info.size
            self.viewer.set_ratio(None if ratio is None else 1 if ratio == 0 else ratio * h / w)

    # -- export ---------------------------------------------------------------------------
    def export(self):
        if not self.project or self.exporter or self.picker:
            return
        self.commit()
        d = ExportDialog(self, self.project, self.selected(), self.last_folder or self.project.path.parent / "JPEG")
        if d.exec():
            self.start_export(d.keys(), d.folder.path())

    def start_export(self, keys, folder):
        p = self.project
        self.last_folder = folder
        jobs = [(p.file(k), p.edit(k), p.base_ev(k)) for k in keys]
        self.exporter = Exporter(jobs, folder, p.source, p.name, p.path.parent, self)
        self.exporter.progress.connect(self._export_progress)
        self.exporter.finished.connect(self._exported)
        self.export_started = time.monotonic()
        self.bar.setRange(0, len(jobs))
        self.bar.setValue(0)
        self.bar.show()
        self.cancel.setText("Cancel export")
        self.cancel.setEnabled(True)
        self.cancel.show()
        self._busy()
        self.exporter.begin()

    def _export_progress(self, done, total, name):
        self.bar.setValue(done)
        left = ""
        if done:
            s = (time.monotonic() - self.export_started) / done * (total - done)
            left = f", about {s / 60:.0f} min left" if s > 90 else f", about {s:.0f} s left"
        self.say(f"Exporting {done + 1} of {total}{left}", 0)

    def _cancel_export(self):
        if self.exporter:
            self.cancel.setEnabled(False)
            self.say("Finishing the photo in progress…", 0)
            self.exporter.stop()

    def _exported(self, files, problems, cancelled):
        folder = self.exporter.folder
        self.exporter = None
        self.last_folder = folder
        self.bar.hide()
        self.cancel.hide()
        self._busy()
        text = f"{count(len(files))} exported to {folder}"
        self.say(text, 0)
        if self.closing_after_export:
            self.close()
            return
        m = QMessageBox(self)
        m.setWindowTitle("Export")
        m.setText(("Cancelled. " if cancelled else "") + text)
        if problems:
            m.setIcon(QMessageBox.Icon.Warning)
            m.setInformativeText(f"{count(len(problems))} failed:\n" +
                                 "\n".join(f"{n}: {e}" for n, e in problems[:8]))
        show = m.addButton("Open folder", QMessageBox.ButtonRole.ActionRole)
        m.addButton(QMessageBox.StandardButton.Ok)
        m.finished.connect(lambda _: m.clickedButton() is show and
                           QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        m.open()

    closing_after_export = False

    # -- window --------------------------------------------------------------------------------
    def restart_app(self):
        """Start the version that an update installed, with the same event open."""
        if self.exporter or self.picker:
            self.say(f"Restart when {'the export' if self.exporter else 'picking'} is finished, or cancel it first")
            return
        self.restart = [str(self.project.path)] if self.project else []
        if not self.close():
            self.restart = None

    def closeEvent(self, e):
        if self.exporter:
            if QMessageBox.question(self, APP, "Photos are still being exported. Stop after the current one and close?") \
                    == QMessageBox.StandardButton.Yes and self.exporter:
                self.closing_after_export = True
                self._cancel_export()
            if self.exporter:
                e.ignore()
                return
        if self.updates and self.updates.installing and QMessageBox.question(
                self, APP, "An update is being installed. Close anyway? You keep the version you have, and can update "
                "later.") != QMessageBox.StandardButton.Yes:
            e.ignore()
            return
        if not self.close_event():
            e.ignore()
            return
        if self.updates:
            self.updates.stop()
        for w in (self.store, self.renderer, self.thumbs):
            w.stop()
        for w in (self.store, self.renderer, self.thumbs):
            w.join()
        if self.restart is not None:
            self.settings.sync()
            if not QProcess.startDetached(str(LAUNCHER), self.restart)[0]:
                QMessageBox.information(self, APP, "The new version is installed. Open it from the application menu.")
        e.accept()


def s_ok(x, y, w, h):
    return 0 <= x < w and 0 <= y < h
