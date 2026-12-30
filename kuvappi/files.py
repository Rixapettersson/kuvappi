"""Safe writing: a crash or a full disk never leaves a half-written file behind."""
from __future__ import annotations

import os
import re
import tempfile
from itertools import count
from pathlib import Path


def write_atomic(path: Path, data: bytes, backup: bool = False) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if backup and path.exists():
            os.replace(path, path.with_name(path.name + ".bak"))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_new(folder: Path, stem: str, suffix: str, data: bytes) -> Path:
    """Write to `stem + suffix`, or stem_2, stem_3... Never replaces a file."""
    return _write_first_free((Path(folder) / f"{stem}{'' if n == 1 else f'_{n}'}{suffix}" for n in count(1)), data)


def write_numbered(folder: Path, name: str, suffix: str, data: bytes) -> Path:
    """Write to name_1, name_2... continuing after the highest number in the
    folder, so that a gap is never filled out of order. Never replaces a file."""
    if Path(name).name != name:
        raise ValueError("The name can't lead to another folder.")
    # Six digits at most: name_20260613.jpg is a date, not a number to go on from.
    used = re.compile(re.escape(name) + r"_(\d{1,6})" + re.escape(suffix), re.IGNORECASE)
    last = max((int(m[1]) for m in map(used.fullmatch, os.listdir(folder)) if m), default=0)
    return _write_first_free((Path(folder) / f"{name}_{n}{suffix}" for n in count(last + 1)), data)


def _write_first_free(targets, data: bytes) -> Path:
    for target in targets:
        try:
            with open(target, "xb"):
                pass
            break
        except FileExistsError:
            pass
    try:
        write_atomic(target, data)
    except BaseException:
        target.unlink(missing_ok=True)  # only our own empty placeholder
        raise
    return target


def name_problem(name: str) -> str | None:
    """Why `name` can't be a folder name on Linux and Windows, or None."""
    if not name.strip():
        return "Give the event a name."
    bad = sorted(set(re.findall(r'[<>:"/\\|?*\x00-\x1f]', name)))
    if bad:
        return "The name can't contain " + " ".join(bad)
    if name != name.strip() or name.endswith(".") or name.startswith("."):
        return "The name can't start or end with a dot or a space."
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        return "Windows reserves that name. Choose another one."
    if len(name.encode()) > 120:
        return "The name is too long."
    return None


def inside(path, folder) -> bool:
    return Path(path).resolve().is_relative_to(Path(folder).resolve())
