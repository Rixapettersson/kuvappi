from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    from PySide6.QtCore import QEvent, QObject, QSettings, QStandardPaths, Qt
    from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QLineEdit

    from . import update
    from .ui.style import STYLE
    from .ui.window import APP, Window

    if "--check" in sys.argv:  # the installer: everything above could be loaded
        return 0
    app = QApplication(sys.argv)
    # The folders and settings keep the first name, so that looks and events from before the renaming stay.
    app.setApplicationName("photo-app")
    app.setApplicationDisplayName(APP)
    app.setDesktopFileName("photo-app")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    where = QStandardPaths.StandardLocation
    window = Window(Path(QStandardPaths.writableLocation(where.AppDataLocation)),
                    Path(QStandardPaths.writableLocation(where.CacheLocation)),
                    QSettings("photo-app", "photo-app"),
                    updater=update.Updater() if update.installed() else None)

    class Space(QObject):
        """Space shows the unedited photo for as long as it's held."""

        def eventFilter(self, obj, e):
            if e.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and e.key() == Qt.Key.Key_Space \
                    and window.isActiveWindow() and window.modes.currentIndex() == 1 \
                    and not isinstance(app.focusWidget(), (QLineEdit, QAbstractSpinBox)):
                if not e.isAutoRepeat():
                    window.hold(e.type() == QEvent.Type.KeyPress)
                return True
            return False
    space = Space()
    app.installEventFilter(space)
    window.show()
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():
        window.open_event(sys.argv[1])
    if window.updates:
        window.updates.begin()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
