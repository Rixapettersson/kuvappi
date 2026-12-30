"""Full-quality JPEG export."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from . import __version__, engine, exif, rawio
from .files import inside, write_numbered

QUALITY = 97


class ExportError(Exception):
    pass


def check_folder(folder, source, event_folder=None) -> None:
    if inside(folder, source) and not (event_folder and inside(folder, event_folder)):
        raise ExportError("Choose a folder outside the one with your originals.")


def base_exposure(photo: rawio.Photo) -> float:
    return engine.match_exposure(photo.proxy(edge=600), photo.info, rawio.embedded_preview(photo.path))


def render_full(path, edit: dict, base_ev: float | None, photo: rawio.Photo | None = None):
    p = photo or rawio.Photo(path)
    if base_ev is None:
        base_ev = base_exposure(p)
    full = p.full(edit["noise_luma"] / 100, edit["noise_colour"] / 100)
    return engine.develop(full, p.info, base_ev, edit, guide=p.proxy(edge=1024))


def shooting_order(path):
    """Sort key: the time taken, then the file name. Photos without a time come last."""
    t = exif.taken(path)
    return t is None, t or 0, str(path).lower()


def export(path, edit: dict, base_ev: float | None, folder, source, name: str, event_folder=None) -> Path:
    """Develop one RAW file into `folder` as `name`_1.jpg, or the next number.
    Never replaces a file, and keeps out of the originals' folder (the event's
    own folder is fine wherever it is)."""
    folder = Path(folder)
    check_folder(folder, source, event_folder)
    im = render_full(path, edit, base_ev)
    h, w = im.shape[:2]
    ok, data = cv2.imencode(".jpg", cv2.cvtColor(im, cv2.COLOR_RGB2BGR), [
        cv2.IMWRITE_JPEG_QUALITY, QUALITY, cv2.IMWRITE_JPEG_OPTIMIZE, 1,
        cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
    if not ok:
        raise ExportError("The JPEG couldn't be made.")
    data = data.tobytes()
    data = data[:2] + exif.segment(path, (w, h), f"Kuvappi {__version__}") + data[2:]
    folder.mkdir(parents=True, exist_ok=True)
    out = write_numbered(folder, name, ".jpg", data)
    back = cv2.imdecode(np.fromfile(out, np.uint8), cv2.IMREAD_REDUCED_COLOR_8)
    if back is None or out.stat().st_size != len(data):
        raise ExportError(f"{out.name} was written but can't be read back.")
    return out
