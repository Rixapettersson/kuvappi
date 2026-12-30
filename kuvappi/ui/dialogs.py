from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from .. import picking
from ..export import ExportError, check_folder
from ..files import name_problem
from ..project import SUFFIX, find_raws


def pictures_dir() -> Path:
    p = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
    return Path(p) if p else Path.home() / "Pictures"


def count(n: int, word: str = "photo") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# Names of events, photos and looks can come from someone else's files. Qt would show formatting and pictures in them.
def plain(text: str) -> str:
    """`text` for a tooltip, which has no setting for this."""
    return f"<p style='white-space:pre'>{html.escape(text)}</p>"


def only_plain(box: QMessageBox) -> None:
    for l in box.findChildren(QLabel):
        l.setTextFormat(Qt.TextFormat.PlainText)


def _box(parent, icon, text, buttons):
    m = QMessageBox(icon, "Kuvappi", text, buttons, parent)
    only_plain(m)
    return m.exec()


def tell(parent, text: str) -> None:
    _box(parent, QMessageBox.Icon.Warning, text, QMessageBox.StandardButton.Ok)


def ask(parent, text: str) -> bool:
    b = QMessageBox.StandardButton
    return _box(parent, QMessageBox.Icon.Question, text, b.Yes | b.No) == b.Yes


class FolderRow(QWidget):
    def __init__(self, title, start=""):
        super().__init__()
        self.title = title
        self.line = QLineEdit(str(start))
        b = QPushButton("Choose…")
        b.setAutoDefault(False)
        b.clicked.connect(self._choose)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.line, 1)
        h.addWidget(b)

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, self.title, self.line.text() or str(Path.home()))
        if d:
            self.line.setText(d)

    def path(self) -> Path | None:
        t = self.line.text().strip()
        return Path(t).expanduser() if t else None


class NewEvent(QDialog):
    def __init__(self, parent=None, events_dir=None):
        super().__init__(parent)
        self.setWindowTitle("New event")
        self.setMinimumWidth(560)
        self.events_dir = events_dir or pictures_dir()
        self.name = QLineEdit()
        self.name.setPlaceholderText("What is the event called?")
        self.folder = FolderRow("Where are the photos?")
        self.folder.line.setPlaceholderText("Memory card or folder with RAW photos")
        self.found = QLabel()
        self.where = QLabel()
        self.problem = QLabel()
        for l in (self.where, self.problem):
            l.setTextFormat(Qt.TextFormat.PlainText)
        for l in (self.found, self.where):
            l.setObjectName("quiet")
            l.setWordWrap(True)
        self.problem.setStyleSheet("color:#ff9a8a")
        self.problem.setWordWrap(True)
        f = QFormLayout()
        f.setVerticalSpacing(10)
        f.addRow("Event name", self.name)
        f.addRow("Photos", self.folder)
        f.addRow("", self.found)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.addButton("Create event", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        v.addLayout(f)
        v.addWidget(self.where)
        v.addWidget(self.problem)
        v.addWidget(self.buttons)
        self.name.textChanged.connect(self._describe)
        self.folder.line.textChanged.connect(self._look)
        self._describe()

    def _look(self):
        p = self.folder.path()
        self.found.setText(f"{count(len(find_raws(p)), 'RAW photo')} found" if p and p.is_dir() else "")
        self.problem.clear()

    def _describe(self):
        self.problem.clear()
        n = self.name.text().strip()
        self.where.setText("Your originals are never changed. Edits and finished photos are kept in "
                           f"{self.events_dir / (n or '…')}")

    def _accept(self):
        n, p = self.name.text().strip(), self.folder.path()
        problem = name_problem(n)
        if not problem and (p is None or not p.is_dir()):
            problem = "Choose the folder with the photos."
        if not problem and not find_raws(p):
            problem = "There are no RAW photos in that folder."
        if not problem and (self.events_dir / n / (n + SUFFIX)).exists():
            problem = f"There is already an event called “{n}”. Open it from the start page, or use another name."
        if problem:
            self.problem.setText(problem)
        else:
            self.accept()


class PickDialog(QDialog):
    def __init__(self, parent, project, how):
        super().__init__(parent)
        self.setWindowTitle("Pick the best photos")
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        t = QLabel("How many should be picked?")
        t.setObjectName("heading")
        v.addWidget(t)
        self.few = QRadioButton("The best of each view")
        self.many = QRadioButton("Every good photo")
        for b, text in ((self.few, "One photo of each angle and situation, or two when there are ten or more alike."),
                        (self.many, "Everything that is sharp, bright enough and has open eyes, also when several "
                                    "look alike.")):
            v.addWidget(b)
            l = QLabel(text)
            l.setObjectName("quiet")
            l.setWordWrap(True)
            l.setIndent(24)
            v.addWidget(l)
        (self.many if how == picking.MANY else self.few).setChecked(True)
        own = sum(project.pick(k).get("by") == "you" for k in project.files)
        note = QLabel("The photos stay on this computer, and nothing is deleted. You can change any choice afterwards "
                      "with P." + (f" The {count(own)} you chose yourself won't change." if own else ""))
        note.setObjectName("quiet")
        note.setWordWrap(True)
        v.addWidget(note)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        box.addButton("Pick", QDialogButtonBox.ButtonRole.AcceptRole).setDefault(True)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        v.addWidget(box)

    def how(self):
        return picking.MANY if self.many.isChecked() else picking.FEW


class ExportDialog(QDialog):
    def __init__(self, parent, project, selected: list[str], start: Path):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setMinimumWidth(540)
        self.project = project
        edited = [k for k in project.files if project.is_edited(k)]
        picked = project.picked()
        self.choices = [(f"Selected ({len(selected)})", selected), (f"Picked ({len(picked)})", picked),
                        (f"Edited ({len(edited)})", edited), (f"All ({len(project.files)})", list(project.files))]
        self.group = QButtonGroup(self)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        t = QLabel("Which photos?")
        t.setObjectName("heading")
        v.addWidget(t)
        for i, (text, keys) in enumerate(self.choices):
            b = QRadioButton(text)
            b.setEnabled(bool(keys))
            self.group.addButton(b, i)
            v.addWidget(b)
        first = next((i for i in ((0, 1, 2, 3) if len(selected) > 1 else (1, 2, 0, 3)) if self.choices[i][1]), 3)
        self.group.button(first).setChecked(True)
        self.folder = FolderRow("Where should the finished photos go?", start)
        v.addWidget(QLabel("Folder"))
        v.addWidget(self.folder)
        note = QLabel(f"JPEG at full size and top quality, named {project.name}_1.jpg, {project.name}_2.jpg and so on in "
                      "the order they were taken. If the folder already has some, the numbers continue from there. "
                      "Nothing is overwritten.")
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setObjectName("quiet")
        note.setWordWrap(True)
        v.addWidget(note)
        self.problem = QLabel()
        self.problem.setTextFormat(Qt.TextFormat.PlainText)
        self.problem.setStyleSheet("color:#ff9a8a")
        self.problem.setWordWrap(True)
        v.addWidget(self.problem)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = box.addButton("Export", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        v.addWidget(box, alignment=Qt.AlignmentFlag.AlignRight)

    def keys(self):
        return self.choices[self.group.checkedId()][1]

    def _accept(self):
        p = self.folder.path()
        if p is None:
            self.problem.setText("Choose a folder.")
            return
        try:
            check_folder(p, self.project.source, self.project.path.parent)
            p.mkdir(parents=True, exist_ok=True)
        except (ExportError, OSError) as e:
            self.problem.setText(str(e))
            return
        self.accept()
