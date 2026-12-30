"""The update button, and what it needs: a check now and then, and an installation in the background."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from ..update import NotPublished, Offline, Stopped, UpdateError, Updater
from .dialogs import only_plain

SIX_HOURS = 6 * 3600 * 1000


class Updates(QObject):
    """`row` belongs on the start page and always says where things stand. `action` belongs in the toolbar and is
    only there when there is something to do."""
    restart_wanted = Signal()
    _done = Signal(str, object)  # what was done, its result or the exception

    def __init__(self, window, updater: Updater):
        super().__init__(window)
        self.window, self.updater = window, updater
        self.state = "idle"
        self.new: str | None = None
        self.thread: threading.Thread | None = None
        self.row = QWidget()
        self.text = QLabel()
        self.text.setObjectName("quiet")
        self.button = QPushButton()
        self.button.clicked.connect(self.press)
        h = QHBoxLayout(self.row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        h.addWidget(self.text)
        h.addWidget(self.button)
        h.addStretch(1)
        self.action = QAction(self)
        self.action.triggered.connect(self.press)
        self._done.connect(self._finished)
        self.timer = QTimer(self)
        self.timer.setInterval(SIX_HOURS)
        self.timer.timeout.connect(self.check)
        self._show("idle")

    def begin(self):
        self.timer.start()
        self.check()

    @property
    def installing(self):
        return self.state == "installing"

    def _show(self, state):
        self.state = state
        mine, new = f"Version {self.updater.current}", self.new
        text, button = {
            "idle": (mine, "Check for updates"),
            "checking": (f"{mine}. Checking for updates…", ""),
            "newest": (f"{mine} is the newest", "Check again"),
            "offline": (f"{mine}. GitHub can't be reached, so updates weren't checked", "Check again"),
            "problem": (f"{mine}. Checking for updates didn't work", "Check again"),
            "unpublished": (f"{mine}. Updates aren't published yet", "Check again"),
            "available": (f"Version {new} is available. You have {self.updater.current}", f"Update to {new}"),
            "installing": (f"Installing version {new}. You can keep working", ""),
            "ready": (f"Version {new} is installed", "Restart to finish"),
        }[state]
        self.text.setText(text)
        self.button.setText(button)
        self.button.setVisible(bool(button))
        main = state in ("available", "ready")
        self.button.setObjectName("primary" if main else "")
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)
        self.action.setVisible(main or state == "installing")
        self.action.setEnabled(main)
        self.action.setText({"available": "Update", "installing": "Updating…", "ready": "Restart"}.get(state, ""))
        self.action.setToolTip({
            "available": f"Install version {new}. You can keep working meanwhile",
            "installing": text,
            "ready": f"Restart to use version {new}. Your edits are saved, and this event opens again"}.get(state, ""))

    def press(self):
        if self.state == "available":
            self._show("installing")
            self._start("install", self.updater.install)
        elif self.state == "ready":
            self.restart_wanted.emit()
        else:
            self.check()

    def check(self):
        if self.state not in ("checking", "installing", "ready"):
            self._show("checking")
            self._start("check", self.updater.check)

    def _start(self, what, work):
        def run():
            try:
                result = work()
            except Exception as e:
                if not isinstance(e, UpdateError):
                    traceback.print_exc()
                result = e
            self._done.emit(what, result)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def _finished(self, what, result):
        if isinstance(result, Stopped):
            return
        if what == "install":
            if isinstance(result, Exception):
                self._show("available")
                m = QMessageBox(QMessageBox.Icon.Warning, "Update", f"The update didn't work. {result}",
                                QMessageBox.StandardButton.Ok, self.window)
                m.setInformativeText(f"You still have version {self.updater.current}, and it works as before. "
                                     "You can try again.")
                if details := getattr(result, "details", ""):
                    m.setDetailedText(details)
                only_plain(m)
                m.open()
            else:
                self.new = result
                self._show("ready")
            return
        if isinstance(result, Exception):
            self._show("offline" if isinstance(result, Offline) else
                       "unpublished" if isinstance(result, NotPublished) else "problem")
        else:
            self.new = result
            self._show("available" if result else "newest")

    def stop(self):
        self.timer.stop()
        self.updater.stop()
        if self.thread:
            self.thread.join(5)
