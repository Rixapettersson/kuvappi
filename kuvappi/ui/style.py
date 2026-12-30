STYLE = """
* { font-size: 10pt; color: #dcdcdc; }
QMainWindow, QDialog, QMessageBox, QStackedWidget, #page { background: #232323; }
#panel, QScrollArea { background: #2a2a2a; border: none; }
#heading { font-size: 13pt; font-weight: 600; }
#title { font-size: 22pt; font-weight: 600; }
#quiet { color: #a2a2a2; }
#section { border: none; font-weight: 600; padding: 5px 0; background: transparent; }
QToolBar { background: #2a2a2a; border: none; border-bottom: 1px solid #1b1b1b; padding: 4px 8px; spacing: 4px; }
QToolBar QToolButton { padding: 6px 11px; border-radius: 5px; background: transparent; border: none; }
QToolBar QToolButton:hover, QPushButton:hover { background: #424242; }
QToolBar QToolButton:checked, QPushButton:checked { background: #e8a33d; color: #1a1a1a; }
QToolBar QToolButton:disabled { color: #6d6d6d; }
QPushButton { background: #383838; border: none; border-radius: 5px; padding: 7px 12px; }
QPushButton:default, #primary { background: #e8a33d; color: #1a1a1a; font-weight: 600; }
#primary:hover { background: #f2b456; }
#primary:disabled { background: #303030; color: #757575; }
#bar { background: #232323; border-bottom: 1px solid #1b1b1b; }
QPushButton:disabled { color: #757575; background: #303030; }
QLineEdit, QComboBox, QDoubleSpinBox { background: #1f1f1f; border: 1px solid #404040; border-radius: 4px; padding: 3px 6px; selection-background-color: #e8a33d; selection-color: #1a1a1a; }
QLineEdit:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: #e8a33d; }
QComboBox QAbstractItemView, QMenu { background: #2f2f2f; border: 1px solid #444; selection-background-color: #4a4a4a; }
QMenu::item { padding: 6px 22px; } QMenu::item:selected { background: #4a4a4a; }
QListView, QListWidget { background: #232323; border: none; outline: 0; }
QListWidget { background: transparent; }
QListWidget::item { padding: 7px 8px; border-radius: 4px; }
QListWidget::item:hover { background: #363636; }
QListWidget::item:selected { background: #454545; color: #ffffff; }
QSlider::groove:horizontal { height: 3px; background: #4b4b4b; border-radius: 1px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: #cfcfcf; }
QSlider::handle:horizontal:hover { background: #e8a33d; }
QToolBar::separator { background: #454545; width: 1px; margin: 6px 6px; }
QRadioButton::indicator { width: 14px; height: 14px; border-radius: 8px; border: 1px solid #777; background: #1f1f1f; }
QRadioButton::indicator:checked { border: 4px solid #e8a33d; width: 8px; height: 8px; background: #1a1a1a; }
QRadioButton:disabled { color: #757575; }
QStatusBar { background: #2a2a2a; } QStatusBar QLabel { padding: 5px 8px; } QStatusBar::item { border: none; }
QProgressBar { background: #1f1f1f; border: none; border-radius: 4px; height: 10px; text-align: center; }
QProgressBar::chunk { background: #e8a33d; border-radius: 4px; }
QToolTip { background: #111; color: #eee; border: 1px solid #444; padding: 4px; }
QScrollBar:vertical { background: transparent; width: 10px; } QScrollBar:horizontal { background: transparent; height: 10px; }
QScrollBar::handle { background: #4d4d4d; border-radius: 4px; min-height: 30px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
"""
