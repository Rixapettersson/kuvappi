"""Looks saved by the user, one small JSON file each, plus a few to start from."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import edit
from .files import write_atomic, write_new

SUFFIX = ".look"
BUILT_IN = {
    "Natural": {},
    "Soft": {"contrast": -20, "highlights": -40, "shadows": 30, "saturation": -8},
    "Vivid": {"contrast": 22, "highlights": -20, "shadows": 10, "saturation": 16},
    "Black and white": {"contrast": 18, "highlights": -20, "saturation": -100},
}


class Presets:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.reload()

    def reload(self) -> None:
        self.own: dict[str, tuple[Path, dict]] = {}
        for f in sorted(self.folder.glob("*" + SUFFIX)) if self.folder.is_dir() else []:
            try:
                d = json.loads(f.read_text("utf-8"))
                self.own[str(d["name"])] = f, edit.clean(d["look"], edit.LOOK_DEFAULTS)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                continue  # a damaged file only hides that one look

    def names(self) -> list[str]:
        return list(BUILT_IN) + sorted(self.own, key=str.lower)

    def look(self, name: str) -> dict:
        if name in self.own:
            return self.own[name][1]
        return edit.clean(BUILT_IN[name], edit.LOOK_DEFAULTS)

    def save(self, name: str, settings: dict) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Give the look a name.")
        if name in BUILT_IN:
            raise ValueError("That name belongs to a built-in look. Choose another one.")
        self.folder.mkdir(parents=True, exist_ok=True)
        look = {k: settings[k] for k in edit.LOOK_DEFAULTS}
        data = json.dumps({"format": 1, "name": name, "look": look}, ensure_ascii=False, indent=1).encode()
        if name in self.own:
            write_atomic(self.own[name][0], data)
        else:
            stem = re.sub(r"[^\w -]", "_", name).strip()[:60] or "look"
            write_new(self.folder, stem, SUFFIX, data)
        self.reload()
