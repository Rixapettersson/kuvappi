"""An event: where its RAW files are, and the settings of each photo.

The project file is plain JSON in the event's own folder. The RAW files are
never written to, moved or deleted.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import __version__, edit
from .files import name_problem, write_atomic
from .rawio import EXTENSIONS

SUFFIX = ".photoevent"
FORMAT = 1


class ProjectError(Exception):
    pass


def find_raws(source) -> list[str]:
    """RAW files under `source`, as relative paths with forward slashes."""
    found = []
    for folder, dirs, names in os.walk(source):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for n in names:
            if not n.startswith(".") and os.path.splitext(n)[1].lower() in EXTENSIONS:
                found.append(Path(folder, n).relative_to(source).as_posix())
    return sorted(found, key=str.lower)


class Project:
    def __init__(self, path: Path, name: str, source: Path, photos: dict | None = None, extra: dict | None = None):
        self.path, self.name, self.source = Path(path), name, Path(source)
        self._photos = photos or {}
        self._extra = extra or {}  # fields from a newer version, kept as they are
        self.dirty = False
        self.recovered = False
        self.files: list[str] = []
        self.rescan()

    @classmethod
    def create(cls, events_dir, name: str, source) -> "Project":
        folder = Path(events_dir) / name
        path = folder / (name + SUFFIX)
        if path.exists():
            raise ProjectError(f"There is already an event called “{name}”.")
        p = cls(path, name, Path(source).resolve())
        if not p.files:
            raise ProjectError("There are no RAW photos in that folder.")
        folder.mkdir(parents=True, exist_ok=True)
        p.dirty = True
        p.save()
        return p

    @classmethod
    def load(cls, path) -> "Project":
        path = Path(path)
        error = None
        for candidate in (path, path.with_name(path.name + ".bak")):
            try:
                d = json.loads(candidate.read_text("utf-8"))
                if d["format"] > FORMAT:
                    raise ProjectError("This event was saved by a newer version of the app.")
                if not isinstance(d["photos"], dict) or not all(
                        isinstance(p, dict) and isinstance(p.get("edit", {}), dict) for p in d["photos"].values()):
                    raise ValueError("its list of photos is damaged")
                name = str(d["name"])
                if name_problem(name):  # it becomes part of file names, and the file may come from someone else
                    name = path.name.removesuffix(SUFFIX)
                extra = {k: v for k, v in d.items() if k not in ("format", "app", "name", "source", "photos")}
                p = cls(path, name, Path(d["source"]), d["photos"], extra)
                p.recovered = candidate != path
                return p
            except ProjectError:
                raise
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
                error = error or e
        raise ProjectError(f"The event file can't be read: {error}")

    def save(self) -> None:
        if not self.dirty:
            return
        d = {**self._extra, "format": FORMAT, "app": __version__, "name": self.name,
             "source": str(self.source), "photos": self._photos}
        # After a recovery the main file is the damaged one: don't let it
        # replace the good backup.
        write_atomic(self.path, json.dumps(d, ensure_ascii=False, indent=1).encode(), backup=not self.recovered)
        self.recovered = False
        self.dirty = False

    def rescan(self) -> None:
        self.files = find_raws(self.source)

    @property
    def missing(self) -> int:
        """How many edited or picked photos can't be found, for example with the card removed."""
        return len({k for k in self._photos if self.is_edited(k) or self.is_picked(k)} - set(self.files))

    def relocate(self, source) -> None:
        found = set(find_raws(source))
        if not found or (self._photos and not found & set(self._photos)):
            raise ProjectError("That folder doesn't have this event's photos.")
        self.source = Path(source).resolve()
        self.dirty = True
        self.rescan()

    def file(self, key: str) -> Path:
        return self.source / key

    def edit(self, key: str) -> dict:
        return edit.clean(self._photos.get(key, {}).get("edit", {}))

    def set_edit(self, key: str, value: dict) -> None:
        changed = {k: v for k, v in edit.clean(value).items() if v != edit.DEFAULTS[k]}
        if changed != self._photos.get(key, {}).get("edit", {}):
            self._photos.setdefault(key, {})["edit"] = changed
            self.dirty = True

    def is_edited(self, key: str) -> bool:
        return bool(self._photos.get(key, {}).get("edit"))

    # Picking: {"on": picked, "by": "you" if chosen by hand, "situation", "view", "flags"}
    def pick(self, key: str) -> dict:
        v = self._photos.get(key, {}).get("pick")
        return dict(v) if isinstance(v, dict) and isinstance(v.get("flags", []), list) else {}

    def set_pick(self, key: str, value: dict) -> None:
        if value != self.pick(key):
            entry = self._photos.setdefault(key, {})
            if value:
                entry["pick"] = value
            else:
                entry.pop("pick", None)
            self.dirty = True

    def is_picked(self, key: str) -> bool:
        return bool(self.pick(key).get("on"))

    def picked(self) -> list[str]:
        return [k for k in self.files if self.is_picked(k)]

    def to_check(self) -> list[str]:
        """Where a person should look: doubtful picks, and views that nothing was picked from."""
        picks = {k: self.pick(k) for k in self.files}
        have = {(p.get("situation"), p.get("view")) for p in picks.values() if p.get("on")}
        return [k for k, p in picks.items() if p and p.get("by") != "you"
                and (p.get("flags") if p.get("on") else (p.get("situation"), p.get("view")) not in have)]

    def base_ev(self, key: str) -> float | None:
        v = self._photos.get(key, {}).get("base_ev")
        return float(v) if isinstance(v, (int, float)) else None

    def set_base_ev(self, key: str, value: float) -> None:
        if self.base_ev(key) != value:
            self._photos.setdefault(key, {})["base_ev"] = value
            self.dirty = True
