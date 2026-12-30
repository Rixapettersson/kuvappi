"""Safe writing: a crash or a full disk never leaves a half-written file behind."""
from __future__ import annotations

import os
import re
import tempfile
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
    n = 1
    while True:
        target = Path(folder) / f"{stem}{'' if n == 1 else f'_{n}'}{suffix}"
        try:
            with open(target, "xb"):
                pass
            break
        except FileExistsError:
            n += 1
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
