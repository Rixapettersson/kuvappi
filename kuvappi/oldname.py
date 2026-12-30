"""Moves over what versions before 0.6 kept under the app's first name, photo-app."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

OLD, NEW = "photo-app", "kuvappi"
OLD_HOME = Path.home() / ".local/opt" / OLD


def _move(old: Path, new: Path) -> None:
    """Move a file or folder. What already exists at the new place is never replaced."""
    if old.is_dir() and new.is_dir():
        for p in list(old.iterdir()):
            _move(p, new / p.name)
        if not any(old.iterdir()):
            old.rmdir()
    elif old.exists() and not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(old, new)


def carry_over(data: Path, cache: Path, config: Path) -> None:
    """Looks, settings and cached pictures. The arguments are the user's folders for all programs."""
    for old, new in ((data / OLD, data / NEW), (cache / OLD, cache / NEW),
                     (config / OLD / f"{OLD}.conf", config / NEW / f"{NEW}.conf")):
        try:
            _move(old, new)
        except OSError as e:
            print(f"{old} couldn't be moved to {new}: {e}")
    try:
        (config / OLD).rmdir()
    except OSError:
        pass  # not there, or something else is in it


def remove_old_program(home: Path = OLD_HOME, processes: Path = Path("/proc")) -> bool:
    """Delete the old installation, unless a window of it is still open."""
    if not (home / OLD).is_file():
        return False
    for p in processes.glob("[0-9]*/cmdline"):
        try:
            if os.fsencode(f"{home}/") in p.read_bytes():
                return False
        except OSError:
            pass  # it ended meanwhile, or belongs to someone else
    shutil.rmtree(home, ignore_errors=True)
    return True
