import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from kuvappi import edit as E
from kuvappi.project import Project
from kuvappi.ui import dialogs
from kuvappi.ui.gallery import Tile
from kuvappi.ui.style import STYLE
from kuvappi.ui.window import Window

N = 12


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE)
    card = tmp_path / "card"
    card.mkdir()
    for i in range(N):
        (card / f"DSC{i:05}.ARW").write_bytes(b"not a real photo")
    w = Window(tmp_path / "data", tmp_path / "cache", QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat),
               tmp_path / "events")
    w._use(Project.create(tmp_path / "events", "Test", card))
    w.show()
    app.processEvents()
    yield w
    w.close()


def names(w):
    return [w.project.edit(k)["saturation"] for k in w.project.files]


def click_box(w, row, how=QTest.mouseClick):
    at = Tile.box_rect(w.gallery.visualRect(w.photos.index(row))).center()
    how(w.gallery.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)


def click_all(w):
    QTest.mouseClick(w.all_box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(8, 12))


def menu(w, name):
    next(a for a in w.look_menu.actions() if a.data() == name).trigger()


def test_select_all_apply_and_undo(window):
    w = window
    k = w.project.files[3]
    w.project.set_edit(k, {**E.new(), "exposure": 1.5})
    assert w.all_box.checkState() == Qt.CheckState.PartiallyChecked
    click_all(w)
    assert len(w.selected()) == N and w.all_box.checkState() == Qt.CheckState.Checked
    assert w.apply.text() == f"Apply a look to {N} photos"
    menu(w, "Black and white")
    assert names(w) == [-100] * N
    assert w.project.edit(k)["exposure"] == 1.5
    w._undo()
    assert names(w) == [0] * N and w.project.edit(k)["exposure"] == 1.5
    click_all(w)
    assert not w.selected() and w.all_box.checkState() == Qt.CheckState.Unchecked and not w.apply.isEnabled()


def test_boxes_add_and_remove_single_photos(window):
    w = window
    click_box(w, 2)
    click_box(w, 4)
    assert w.selected() == [w.project.files[i] for i in (0, 2, 4)]
    click_box(w, 0)
    assert w.selected() == [w.project.files[i] for i in (2, 4)]
    menu(w, "Vivid")
    assert [i for i, s in enumerate(names(w)) if s] == [2, 4]
    click_all(w)
    click_box(w, 5)
    assert len(w.selected()) == N - 1 and w.all_box.checkState() == Qt.CheckState.PartiallyChecked


def test_double_click_on_a_box_stays_in_the_gallery(window):
    w = window
    click_box(w, 3)
    click_box(w, 3, QTest.mouseDClick)
    assert w.modes.currentIndex() == 0 and w.project.files[3] not in w.selected()


def test_select_all_takes_only_the_photos_shown(window):
    w = window
    for i in (1, 5, 6):
        w.project.set_pick(w.project.files[i], {"on": True})
    w.show_only("picked")
    click_all(w)
    menu(w, "Vivid")
    assert [i for i, s in enumerate(names(w)) if s] == [1, 5, 6]


def test_opening_an_unticked_photo_selects_only_it(window):
    w = window
    click_all(w)
    click_box(w, 5)
    w.show_editor()
    assert w.selected() == [w.project.files[5]]


def test_names_are_shown_as_they_are():
    QApplication.instance() or QApplication([])
    m = QMessageBox(QMessageBox.Icon.Warning, "", "<b>a</b>")
    m.setInformativeText("<b>b</b>")
    dialogs.only_plain(m)
    assert [l.textFormat() for l in m.findChildren(QLabel) if l.text().startswith("<b>")] == [Qt.TextFormat.PlainText] * 2
    assert dialogs.plain("<img src='x'>") == "<p style='white-space:pre'>&lt;img src=&#x27;x&#x27;&gt;</p>"
