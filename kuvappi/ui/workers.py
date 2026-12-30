"""Background threads. None of them touch widgets; results arrive as signals."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import threading
import time
import traceback
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .. import edit as E
from .. import engine, export, picking, rawio
from ..faces import Faces

THUMB = 360


def to_qimage(rgb: np.ndarray) -> QImage:
    rgb = np.ascontiguousarray(rgb)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def explain(e: Exception) -> str:
    if isinstance(e, FileNotFoundError):
        return "The file isn't there. Is the card or disk connected?"
    if isinstance(e, MemoryError):
        return "The computer ran out of memory."
    return f"{e}" or type(e).__name__


class _Threads(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cond = threading.Condition()
        self.stopping = False
        self._threads = []

    def start(self, *targets):
        for t in targets:
            th = threading.Thread(target=self._loop, args=(t,), daemon=True)
            th.start()
            self._threads.append(th)

    def _loop(self, step):
        while not self.stopping:
            try:
                step()
            except Exception:  # a bug in one job must not end the thread
                traceback.print_exc()
                time.sleep(0.2)

    def stop(self):
        with self.cond:
            self.stopping = True
            self.cond.notify_all()

    def join(self, timeout=8):
        for t in self._threads:
            t.join(timeout)


class Entry:
    def __init__(self, photo, base_ev):
        self.photo, self.base_ev = photo, base_ev
        self._proxy = None

    def proxy(self, edit):
        k = (edit["noise_luma"] / 100, edit["noise_colour"] / 100) if self.photo.denoised else (0, 0)
        p = self._proxy
        if p is None or p[0] != k:
            p = self._proxy = k, self.photo.proxy(*k)
        return p[1]


class Store(_Threads):
    """Keeps the open photo and its neighbours decoded in memory.

    One thread reads files, another does the slow work, so that moving to
    the next photo never waits for noise reduction.
    """
    loaded = Signal(str, float)
    improved = Signal(str)       # noise reduction or full resolution is ready
    failed = Signal(str, str)
    KEEP = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: OrderedDict[str, Entry] = OrderedDict()
        self.errors: dict[str, str] = {}
        self.wanted: list[tuple[str, Path, float | None]] = []
        self.noise = (0.5, 1.0)
        self.want_full = False
        self.full = None  # (key, noise, pixels)
        self.start(self._read_step, self._work_step)

    def want(self, items, noise, full: bool):
        with self.cond:
            self.wanted, self.noise, self.want_full = items, noise, full
            if self.full and items and self.full[0] != items[0][0]:
                self.full = None
            self.cond.notify_all()

    def clear(self):
        with self.cond:
            self.entries.clear()
            self.errors.clear()
            self.wanted, self.full = [], None

    def get(self, key) -> Entry | None:
        with self.cond:
            return self.entries.get(key)

    def full_for(self, key, edit):
        f = self.full
        k = (key, (edit["noise_luma"] / 100, edit["noise_colour"] / 100))
        return f[2] if f and f[:2] == k else None

    def _wait_for(self, find):
        with self.cond:
            while not self.stopping:
                job = find()
                if job:
                    return job
                self.cond.wait()

    def _read_step(self):
        def find():
            return next((w for w in self.wanted if w[0] not in self.entries and w[0] not in self.errors), None)
        job = self._wait_for(find)
        if not job:
            return
        key, path, base = job
        try:
            photo = rawio.Photo(path)
            if base is None:
                base = export.base_exposure(photo)
        except Exception as e:
            with self.cond:
                self.errors[key] = explain(e)
            self.failed.emit(key, explain(e))
            return
        with self.cond:
            if key not in {w[0] for w in self.wanted}:
                return
            self.entries[key] = Entry(photo, base)
            names = [w[0] for w in self.wanted]
            for old in [k for k in self.entries if k not in names]:
                if len(self.entries) > self.KEEP:
                    del self.entries[old]
            self.cond.notify_all()
        self.loaded.emit(key, base)

    def _work_step(self):
        def find():
            for i, (key, path, _) in enumerate(self.wanted):
                e = self.entries.get(key)
                if e is None or key in self.errors:
                    if i == 0:
                        return None
                    continue
                if any(self.noise) and not e.photo.denoised:
                    return "denoise", key, e, None
                if i == 0 and self.want_full and (self.full is None or self.full[:2] != (key, self.noise)):
                    return "full", key, e, self.noise
            return None
        job = self._wait_for(find)
        if not job:
            return
        what, key, e, noise = job
        try:
            if what == "denoise":
                e.photo.denoise()
            else:
                px = e.photo.full(*noise)
                with self.cond:
                    if self.wanted and self.wanted[0][0] == key:
                        self.full = key, noise, px
        except Exception as x:
            with self.cond:
                self.errors[key] = explain(x)
            self.failed.emit(key, explain(x))
            return
        self.improved.emit(key)


class Renderer(_Threads):
    """Draws the newest request; older ones that haven't started are dropped."""
    done = Signal(object, object, object)  # request, after, before (or None)

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        self._next = None
        self._before = None
        self.start(self._step)

    def request(self, **r):
        with self.cond:
            self._next = r
            self.cond.notify_all()

    def _step(self):
        with self.cond:
            while self._next is None and not self.stopping:
                self.cond.wait()
            r, self._next = self._next, None
        if r is None:
            return
        entry = self.store.get(r["key"])
        if entry is None:
            return
        after = self._draw(entry, r, r["edit"])
        before = None
        if r["compare"]:
            e = E.before(r["edit"])
            k = json.dumps([r["key"], e, r["out"], r["region"], entry.photo.denoised,
                            self.store.full_for(r["key"], e) is not None])
            if self._before is None or self._before[0] != k:
                self._before = k, self._draw(entry, r, e)
            before = self._before[1]
        self.done.emit(r, after, before)

    def _draw(self, entry, r, edit):
        proxy = entry.proxy(edit)
        source = proxy
        if r["region"]:
            full = self.store.full_for(r["key"], r["edit"])
            source = proxy if full is None else full
        return to_qimage(engine.develop(source, entry.photo.info, entry.base_ev, edit, r["out"], r["region"], proxy))


class Thumbs(_Threads):
    """Gallery pictures. The ones asked for last come first: those are on screen."""
    ready = Signal(str, str, QImage)  # key, version, picture

    def __init__(self, cache_dir, parent=None):
        super().__init__(parent)
        self.cache = Path(cache_dir)
        self.jobs: OrderedDict[str, tuple] = OrderedDict()
        self.start(self._step, self._step)

    def request(self, key, version, path, edit, base_ev):
        with self.cond:
            self.jobs.pop(key, None)
            self.jobs[key] = version, path, edit, base_ev
            self.cond.notify()

    def clear(self):
        with self.cond:
            self.jobs.clear()

    def _step(self):
        with self.cond:
            while not self.jobs and not self.stopping:
                self.cond.wait()
            if self.stopping:
                return
            key, (version, path, edit, base_ev) = self.jobs.popitem()
        try:
            im = self._cached(path, edit, base_ev)
        except Exception:
            im = None
        self.ready.emit(key, version, QImage() if im is None else to_qimage(im))

    def _cached(self, path, edit, base_ev):
        s = os.stat(path)
        ident = json.dumps([1, str(path), s.st_size, s.st_mtime_ns, edit, base_ev if edit else None], sort_keys=True)
        file = self.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".jpg")
        if file.exists():
            im = cv2.imdecode(np.fromfile(file, np.uint8), cv2.IMREAD_COLOR)
            if im is not None:
                return im[..., ::-1]
        im = self._make(path, edit, base_ev)
        if im is not None:
            try:
                self.cache.mkdir(parents=True, exist_ok=True)
                tmp = file.with_suffix(f".{threading.get_ident()}.tmp")
                tmp.write_bytes(cv2.imencode(".jpg", im[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes())
                os.replace(tmp, file)
            except OSError:
                pass  # the cache only saves time
        return im

    @staticmethod
    def _fit(w, h):
        s = THUMB / max(w, h)
        return max(1, round(w * s)), max(1, round(h * s))

    def _make(self, path, edit, base_ev):
        if not edit:
            im = rawio.embedded_preview(path)
            if im is not None:
                return cv2.resize(im, self._fit(im.shape[1], im.shape[0]), interpolation=cv2.INTER_AREA)
            edit = E.new()
        photo = rawio.Photo(path)
        if base_ev is None:
            base_ev = export.base_exposure(photo)
        out = self._fit(*engine.frame_size(photo.info.size, edit))
        return engine.develop(photo.proxy(edge=900), photo.info, base_ev, edit, out)


class Picker(_Threads):
    """Measures every photo of an event, a few at a time."""
    progress = Signal(int, int)
    finished = Signal(dict, bool)  # {photo: Measured}, cancelled

    def __init__(self, jobs, cache_dir, parent=None):
        super().__init__(parent)
        self.jobs, self.cache = jobs, cache_dir
        self.local = threading.local()
        self._threads = [threading.Thread(target=self._run, daemon=True)]

    def begin(self):
        self._threads[0].start()

    def _one(self, path):
        if self.stopping:
            return None
        try:
            if not hasattr(self.local, "faces"):
                self.local.faces = Faces()
            return picking.measure_cached(path, self.local.faces, self.cache)
        except Exception as e:
            return picking.Measured(error=explain(e))

    def _run(self):
        out = {}
        with concurrent.futures.ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            waiting = {pool.submit(self._one, path): key for key, path in self.jobs}
            for i, f in enumerate(concurrent.futures.as_completed(waiting), 1):
                if f.result() is not None:
                    out[waiting[f]] = f.result()
                    self.progress.emit(i, len(self.jobs))
        self.finished.emit(out, self.stopping)


class Exporter(_Threads):
    progress = Signal(int, int, str)
    finished = Signal(list, list, bool)  # files, [(name, problem)], cancelled

    def __init__(self, jobs, folder, source, name, event_folder, parent=None):
        super().__init__(parent)
        self.jobs, self.folder, self.source = jobs, folder, source
        self.name, self.event_folder = name, event_folder
        self._threads = [threading.Thread(target=self._run, daemon=True)]

    def begin(self):
        """Separate from creation, so that no signal is sent before someone listens."""
        self._threads[0].start()

    def _run(self):
        files, problems = [], []
        # A number is given when a file is written, so a photo that fails leaves no gap.
        for i, (path, edit, base_ev) in enumerate(sorted(self.jobs, key=lambda j: export.shooting_order(j[0]))):
            if self.stopping:
                break
            self.progress.emit(i, len(self.jobs), path.name)
            try:
                files.append(export.export(path, edit, base_ev, self.folder, self.source, self.name,
                                           self.event_folder))
            except Exception as e:
                problems.append((path.name, explain(e)))
                if isinstance(e, OSError) and e.errno in (28, 30, 122):  # disk full, read-only, quota
                    break
        self.finished.emit(files, problems, self.stopping)
