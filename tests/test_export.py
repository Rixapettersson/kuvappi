"""Exporting from the window, with the developing itself left out."""
import os
import struct

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from kuvappi import exif, export
from kuvappi.project import Project
from kuvappi.ui.dialogs import ExportDialog
from kuvappi.ui.window import Window


def raw_file(path, taken=None):
    """Only the header of a RAW file, with the time it was taken."""
    tags = {0x9003: (2, 20, taken.encode() + b"\0")} if taken else {}
    path.parent.mkdir(parents=True, exist_ok=True)
    at = 8 + 2 + 12 + 4
    path.write_bytes(b"II*\0\x08\0\0\0" + exif._pack_ifd({0x8769: (4, 1, struct.pack("<I", at))}, 8)
                     + exif._pack_ifd(tags, at))


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    card = tmp_path / "card"
    raw_file(card / "100/DSC09999.ARW", "2026:06:13 10:00:00")
    raw_file(card / "100/DSC00001.ARW", "2026:06:13 10:00:05")  # the camera's counter started over
    raw_file(card / "101/DSC00002.ARW", "2026:06:13 09:00:00")
    raw_file(card / "101/DSC00003.ARW")

    def render(path, edit, base_ev, photo=None):
        if path.name in broken:
            raise export.ExportError("broken")
        done.append(path.name)
        return np.zeros((40, 60, 3), np.uint8)
    broken, done = set(), []
    monkeypatch.setattr(export, "render_full", render)
    w = Window(tmp_path / "data", tmp_path / "cache", QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat),
               tmp_path / "events")
    w._use(Project.create(tmp_path / "events", "Tori", card))
    w.show()
    app.processEvents()
    w.broken, w.done = broken, done
    yield w
    w.close()


def run(w, keys, folder):
    w.done.clear()
    w.start_export(keys, folder)
    for _ in range(500):
        if w.exporter is None:
            break
        QTest.qWait(20)
    assert w.exporter is None
    return list(w.done), sorted(p.name for p in folder.iterdir())


def test_files_are_numbered_in_shooting_order(window, tmp_path):
    w, out = window, tmp_path / "out"
    w.broken.add("DSC09999.ARW")
    done, names = run(w, w.project.files, out)
    assert done == ["DSC00002.ARW", "DSC00001.ARW", "DSC00003.ARW"]
    assert names == ["Tori_1.jpg", "Tori_2.jpg", "Tori_3.jpg"]  # no gap for the one that failed
    assert exif.taken(w.project.file("101/DSC00002.ARW")) < exif.taken(w.project.file("100/DSC09999.ARW"))
    before = (out / "Tori_1.jpg").stat().st_mtime_ns
    w.broken.clear()
    assert run(w, ["100/DSC09999.ARW"], out)[1] == ["Tori_1.jpg", "Tori_2.jpg", "Tori_3.jpg", "Tori_4.jpg"]
    assert (out / "Tori_1.jpg").stat().st_mtime_ns == before


def test_dialog_tells_the_names(window, tmp_path):
    d = ExportDialog(window, window.project, [], tmp_path / "out")
    assert any("Tori_1.jpg" in label.text() for label in d.findChildren(QLabel))
