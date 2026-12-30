"""For the installer: can Qt open a window on this desktop? Prints what is missing.

Without a system library Qt ends the whole program at the start, with a message that only a terminal shows.
"""
import ctypes
import os
import sys


def problem(env=os.environ) -> str:
    """The first missing library, or nothing if a window can open."""
    from PySide6.QtCore import QLibraryInfo
    folder = os.path.join(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath), "platforms")
    # On Wayland the X11 libraries aren't needed. Without a desktop, as over SSH, X11 is checked: it needs more.
    names = (["libqwayland.so"] if env.get("WAYLAND_DISPLAY") else []) + ["libqxcb.so"]
    first = ""
    for name in names:
        try:
            ctypes.CDLL(os.path.join(folder, name))
            return ""
        except OSError as e:
            first = first or str(e)
    return first


if __name__ == "__main__":
    text = problem()
    print(text)
    sys.exit(bool(text))
