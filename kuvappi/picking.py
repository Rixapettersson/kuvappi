"""Chooses the best photos of an event.

Each photo is measured once from the camera's own preview. Photos taken close
together that look alike form a situation, and a situation is split into views
where the framing changes. The best of each view is picked. Nothing is
uploaded, and the RAW files are only read.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import exif, rawio
from .faces import Faces

VERSION = 2          # of the measurements; a new number makes old cached ones unused
EDGE = 1200          # sharpness and faces are measured at this size
FINE_EDGE = 1920     # and the finest detail of faces at this size
BLURRY = 1.25        # see sharpness()
FACE_BLURRY = 1.15
EYES_CLOSED = 0.4
EYES_OPEN = 0.2      # up to this, eyes are as open as they need to be
IN_FOCUS = 0.4       # a face with less than this share of the best face's detail is background
FEW, MANY = "best", "good"   # how many to pick: the best of each view, or every good photo

FLAGS = {"blurry": "Blurry", "face": "Face not sharp", "eyes": "Eyes closed?", "dark": "Too dark",
         "error": "Can't be read"}
UNUSABLE = {"blurry", "face", "dark", "error"}  # never picked; closed eyes only if there's nothing better


@dataclass
class Measured:
    time: float | None = None    # seconds
    focal: float = 0.0
    sharp: float = 0.0           # of the sharpest parts of the whole photo
    face_sharp: float | None = None
    closed: float = 0.0          # share of the main faces in focus whose eyes look closed
    shut: float = 0.0            # how far their eyes are from open, on average
    smile: float = 0.0
    faces: int = 0
    light: float = 0.0           # mean brightness, 0-255
    clipped: float = 0.0         # share of burnt-out pixels
    colours: list = field(default_factory=list)  # for comparing photos
    small: list = field(default_factory=list)
    error: str = ""


# -- measuring one photo ----------------------------------------------------------
_KERNELS = [np.float32(k) for k in ([[0, 0, 0], [-1, 0, 1], [0, 0, 0]], [[0, -1, 0], [0, 0, 0], [0, 1, 0]],
                                    [[-.7, 0, 0], [0, 0, 0], [0, 0, .7]], [[0, 0, .7], [0, 0, 0], [-.7, 0, 0]])]


def sharpness(grey: np.ndarray, quantile=.995) -> float:
    """How much the strongest edges lose when blurred a little: about 1.6 for a
    sharp photo and 1.1 for a blurry one, whatever is in it.

    The worst of four directions counts, because camera shake only softens the
    edges across it. Noise hardly changes the result.
    """
    g = grey.astype(np.float32)
    a, b = cv2.GaussianBlur(g, (0, 0), 1), cv2.GaussianBlur(g, (0, 0), 2.5)
    worst = np.inf
    for k in _KERNELS:
        x, y = np.abs(cv2.filter2D(a, -1, k)), np.abs(cv2.filter2D(b, -1, k))
        strong = y >= np.quantile(y[::2, ::2], quantile)
        worst = min(worst, float(x[strong].mean() / (y[strong].mean() + .5)))
    return worst


def _detail(grey: np.ndarray, box) -> float:
    """Finest detail in the middle of a face, relative to its brightness. Unlike
    sharpness(), this tells a face in focus from one in the background."""
    x, y, w, h = box
    part = grey[max(round(y + .1 * h), 0):round(y + .9 * h), max(round(x + .15 * w), 0):round(x + .85 * w)]
    if not part.size:
        return 0.0
    part = part.astype(np.float32)
    return float((part - cv2.GaussianBlur(part, (0, 0), 1)).std() / (part.mean() + 1))


def _fit(im, edge):
    s = edge / max(im.shape[:2])
    return im if s >= 1 else cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def measure_image(rgb: np.ndarray, faces: Faces) -> Measured:
    im = np.ascontiguousarray(_fit(rgb, EDGE))
    grey = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    m = Measured(sharp=sharpness(grey), light=float(grey.mean()), clipped=float((grey > 250).mean()))
    found = [f for f in faces.find(im) if f.read]
    if found:
        size = [max(f.box[2:]) for f in found]
        main = [f for f, s in zip(found, size) if s >= .45 * max(size)]
        m.faces = len(main)
        fine = cv2.cvtColor(np.ascontiguousarray(_fit(rgb, FINE_EDGE)), cv2.COLOR_RGB2GRAY)
        scale = fine.shape[1] / grey.shape[1]
        detail = [_detail(fine, [v * scale for v in f.box]) for f in main]
        judged, sharp = [], []
        for f, d in zip(main, detail):
            if d < IN_FOCUS * max(detail):  # someone in the background
                continue
            x, y, w, h = (round(v) for v in f.box)
            part = grey[max(y, 0):y + h, max(x, 0):x + w]
            if min(part.shape) >= 60:  # sharpness can't be judged from a smaller one, but eyes can
                sharp.append(sharpness(part, .97))
                if sharp[-1] < FACE_BLURRY:
                    continue
            judged.append(f)
        if sharp:
            m.face_sharp = max(sharp)  # one person in focus is enough
        if judged:
            m.closed = float(np.mean([f.closed > EYES_CLOSED for f in judged]))
            m.shut = float(np.mean([max(f.closed - EYES_OPEN, 0) for f in judged]))
            m.smile = float(np.mean([f.smile for f in judged]))
    hsv = cv2.cvtColor(_fit(im, 800), cv2.COLOR_RGB2HSV)
    c = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    m.colours = np.round(cv2.normalize(c, None).ravel(), 5).tolist()
    m.small = cv2.resize(grey, (64, 36), interpolation=cv2.INTER_AREA).ravel().tolist()
    return m


def _taken(path, fallback: float | None) -> float | None:
    _, tags = exif.read(path)
    try:
        t = datetime.strptime(tags[0x9003][2][:19].decode("ascii"), "%Y:%m:%d %H:%M:%S")
        part = tags[0x9291][2].split(b"\0")[0].decode("ascii").strip() if 0x9291 in tags else ""
        return (t - datetime(1970, 1, 1)).total_seconds() + (float("0." + part) if part.isdigit() else 0)
    except (KeyError, ValueError):
        return fallback


def measure(path, faces: Faces) -> Measured:
    rgb, info = rawio.peek(path)
    if rgb is None or max(rgb.shape[:2]) < 700:
        from . import edit, engine, export
        photo = rawio.Photo(path)
        e = edit.new()
        w, h = engine.frame_size(photo.info.size, e)
        s = min(1, EDGE / max(w, h))
        rgb = engine.develop(photo.proxy(), photo.info, export.base_exposure(photo), e, (round(w * s), round(h * s)))
        info = info or (None, photo.info.focal)
    m = measure_image(rgb, faces)
    m.time, m.focal = _taken(path, info[0]), float(info[1])
    return m


def measure_cached(path, faces, folder) -> Measured:
    s = os.stat(path)
    ident = json.dumps([VERSION, str(path), s.st_size, s.st_mtime_ns])
    file = Path(folder) / (hashlib.sha1(ident.encode()).hexdigest() + ".json")
    try:
        return Measured(**json.loads(file.read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        pass
    m = measure(path, faces)
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=file.parent)
        with os.fdopen(fd, "w") as f:
            json.dump(asdict(m), f)
        os.replace(tmp, file)
    except OSError:
        pass  # the cache only saves time
    return m


# -- comparing photos --------------------------------------------------------------
def _gap(a, b):
    return abs(b.time - a.time) if a.time is not None and b.time is not None else None


def _same_situation(a, b):
    gap = _gap(a, b)
    if gap is None:
        gap = 0 if a.time is None and b.time is None else np.inf
    d = cv2.compareHist(np.float32(a.colours), np.float32(b.colours), cv2.HISTCMP_BHATTACHARYYA)
    return (gap <= 20 and d < .35 and a.focal == b.focal) or (gap <= 4 and d < .5)


def _same_view(a, b):
    return np.abs(np.float32(a.small) - np.float32(b.small)).mean() <= 28


def group(measured: dict[str, Measured]) -> list[list[list[str]]]:
    """Situations, each a list of views, each a list of photos in the order they were taken."""
    good = [k for k, m in measured.items() if not m.error]
    good.sort(key=lambda k: (measured[k].time is None, measured[k].time or 0, k))
    out = []
    for i, k in enumerate(good):
        m, last = measured[k], measured[good[i - 1]] if i else None
        if last is None or not _same_situation(last, m):
            out.append([[k]])
        elif not _same_view(last, m):
            out[-1].append([k])
        else:
            out[-1][-1].append(k)
    return sorted(out, key=lambda s: min(k.lower() for v in s for k in v))  # numbered as the gallery shows them


def flags(m: Measured, usual_light: float) -> list[str]:
    if m.error:
        return ["error"]
    out = []
    if m.sharp < BLURRY:
        out.append("blurry")
    elif m.face_sharp is not None and m.face_sharp < FACE_BLURRY:
        out.append("face")
    # An evening is dark on purpose, so a dark photo is compared with its neighbours.
    if m.light <= 12 or (m.light <= 40 and m.light < .6 * usual_light):
        out.append("dark")
    if m.closed > 0:
        out.append("eyes")
    return out


def score(m: Measured) -> float:
    sharp = m.sharp if m.face_sharp is None else (m.sharp + m.face_sharp) / 2
    return sharp - .5 * m.closed - m.shut + .06 * m.smile - .5 * m.clipped


def pick(measured: dict[str, Measured], how=FEW) -> dict[str, dict]:
    """{photo: {"on", "situation", "view", "flags"}}. Situations and views count from 1."""
    out = {k: {"on": False, "situation": 0, "view": 0, "flags": ["error"]} for k, m in measured.items() if m.error}
    for s, views in enumerate(group(measured), 1):
        light = float(np.median([measured[k].light for v in views for k in v]))
        for n, view in enumerate(views, 1):
            for k in view:
                out[k] = {"on": False, "situation": s, "view": n, "flags": flags(measured[k], light)}
            usable = [k for k in view if not UNUSABLE & set(out[k]["flags"])]
            open_eyes = [k for k in usable if "eyes" not in out[k]["flags"]]
            order = sorted(open_eyes or usable, key=lambda k: -score(measured[k]))
            if how == FEW:
                chosen = order[:1]
                if len(view) >= 10:  # a second one, from another moment
                    chosen += [k for k in order[1:] if abs(view.index(k) - view.index(order[0])) >= 3][:1]
            else:
                chosen = open_eyes or order[:1]
            for k in chosen:
                out[k]["on"] = True
    return out
