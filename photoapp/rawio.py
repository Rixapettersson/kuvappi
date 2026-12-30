"""Reading RAW files. Files are only ever opened for reading."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import cv2
import numpy as np
import rawpy

from . import color, denoise

EXTENSIONS = {".arw", ".cr2", ".cr3", ".nef", ".nrw", ".dng", ".raf", ".orf", ".rw2", ".pef", ".srw"}
PROXY_EDGE = 2048


@dataclass
class Info:
    """What the engine needs to know about a photo besides its pixels."""
    wb: np.ndarray            # as-shot gains, R G B with G = 1
    xyz_to_cam: np.ndarray
    size: tuple[int, int]     # upright width, height at full resolution
    flip: int
    iso: float = 0
    shutter: float = 0
    aperture: float = 0
    focal: float = 0
    taken: str = ""
    temp: float = field(init=False)
    tint: float = field(init=False)

    def __post_init__(self):
        self.temp, self.tint = color.temperature(self.wb, self.xyz_to_cam)
        self.matrix = color.camera_to_prophoto(self.xyz_to_cam)


def upright(im: np.ndarray, flip: int) -> np.ndarray:
    k = {3: 2, 5: 1, 6: 3}.get(flip, 0)
    return np.ascontiguousarray(np.rot90(im, k)) if k else im


def _open(path) -> rawpy.RawPy:
    # Opened through a read-only handle, which also copes with any file name.
    raw = rawpy.RawPy()
    with open(path, "rb") as f:
        raw.open_buffer(f)
        raw.unpack()
    return raw


def _info(raw) -> Info:
    wb = np.array(raw.camera_whitebalance[:3], np.float64)
    if not (np.all(np.isfinite(wb)) and np.all(wb > 0)):
        wb = np.array(raw.daylight_whitebalance[:3], np.float64)
    s, o = raw.sizes, getattr(raw, "other", None)
    size = (s.height, s.width) if s.flip in (5, 6) else (s.width, s.height)
    i = Info(wb / wb[1], np.array(raw.rgb_xyz_matrix)[:3, :3], size, s.flip)
    if o is not None:
        i.iso, i.shutter, i.aperture, i.focal = o.iso_speed, o.shutter_speed, o.aperture, o.focal_length
        i.taken = str(o.timestamp or "")
    return i


def _layout(raw):
    """Positions of R, G1, G2, B in the 2x2 pattern, or None for other sensors."""
    p = raw.raw_pattern
    if p is None or p.shape != (2, 2) or raw.raw_image_visible.ndim != 2 or raw.num_colors != 3:
        return None
    pos = {int(p[y, x]): (y, x) for y in range(2) for x in range(2)}
    return [pos[c] for c in (0, 1, 3, 2)] if set(pos) == {0, 1, 2, 3} else None


def _levels(raw):
    black = np.array(raw.black_level_per_channel, np.float32)
    w = raw.camera_white_level_per_channel
    white = float(min(w)) if w is not None and min(w) > 0 else float(raw.white_level)
    return black, white


def reconstruct_highlights(im: np.ndarray, wb: np.ndarray) -> np.ndarray:
    """Estimate a clipped channel from the others, so bright areas keep their hue."""
    clip = np.asarray(wb, np.float32) * 0.985
    mask = im >= clip
    if not mask.any():
        return im
    small = cv2.blur(np.maximum(im, 0), (3, 3))
    root = np.cbrt(small)
    k = max(3, max(im.shape[:2]) // 300) | 1
    out = im.copy()
    for c in range(3):
        m = mask[..., c]
        if not m.any():
            continue
        o = [q for q in range(3) if q != c]
        ref = ((root[..., o[0]] + root[..., o[1]]) / 2) ** 3
        near = cv2.dilate(m.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)
        near &= ~mask.any(axis=2) & (im[..., c] > 0.2 * clip[c])
        offset = float(np.mean(im[..., c][near] - ref[near])) if np.count_nonzero(near) > 30 else 0.0
        out[..., c][m] = np.maximum(im[..., c][m], ref[m] + offset)
    return out


class Photo:
    """One decoded RAW file. `proxy()` is quick, `full()` is for 100% and export."""

    def __init__(self, path):
        self.path = os.fspath(path)
        self._mix = None
        with _open(self.path) as raw:
            self.info = _info(raw)
            self._layout = _layout(raw)
            self._black, self._white = _levels(raw)
            if self._layout:
                r = raw.raw_image_visible
                h, w = r.shape[0] // 2, r.shape[1] // 2
                self._raw = np.stack([r[y:2 * h:2, x:2 * w:2] for y, x in self._layout])
                self._offsets = np.array([self._black[raw.raw_pattern[y, x]] for y, x in self._layout],
                                         np.float32)[:, None, None]
                self._half = None
            else:
                self._raw = None
                self._half = self._process(raw, half=True)

    def _planes(self, luma=0, colour=0):
        p = self._raw - self._offsets
        if self._mix is not None and (luma > 0 or colour > 0):
            p = self._mix.mix(p, luma, colour)
        return p

    def denoise(self, threads: int = 4) -> None:
        if self._mix is None and self._raw is not None:
            wb = self.info.wb
            self._mix = denoise.Denoised(self._planes(), (wb[0], 1, 1, wb[2]),
                                         self._white - float(self._black.max()), threads)

    @property
    def denoised(self) -> bool:
        return self._mix is not None or self._raw is None

    def proxy(self, luma: float = 0, colour: float = 0, edge: int = PROXY_EDGE) -> np.ndarray:
        """Upright linear camera RGB, at most `edge` long."""
        if self._raw is None:
            im = self._half
        else:
            p = self._planes(luma, colour)
            im = np.stack([p[0], (p[1] + p[2]) / 2, p[3]], -1)
            im *= (self.info.wb / (self._white - float(self._black.max()))).astype(np.float32)
        h, w = im.shape[:2]
        s = edge / max(h, w)
        if s < 1:
            im = cv2.resize(im, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        return upright(reconstruct_highlights(im, self.info.wb), self.info.flip)

    def _process(self, raw, half=False):
        im = raw.postprocess(
            output_color=rawpy.ColorSpace.raw, gamma=(1, 1), output_bps=16, no_auto_bright=True,
            user_wb=[*self.info.wb, 1.0], highlight_mode=rawpy.HighlightMode.Ignore, half_size=half,
            user_sat=int(self._white - self._black.max()), adjust_maximum_thr=0, user_flip=0,
            demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD)
        # LibRaw scales by the largest gain; undo that so that clipped green is 1.
        return im.astype(np.float32) * np.float32(max(self.info.wb.max(), 1) / 65535)

    def full(self, luma: float = 0, colour: float = 0) -> np.ndarray:
        """Full resolution, upright, linear camera RGB."""
        if luma > 0 or colour > 0:
            self.denoise()
        with _open(self.path) as raw:
            if self._mix is not None and (luma > 0 or colour > 0):
                r = raw.raw_image_visible
                p = self._planes(luma, colour) + self._offsets + 0.5
                h, w = p.shape[1:]
                for q, (y, x) in zip(p, self._layout):
                    r[y:2 * h:2, x:2 * w:2] = np.clip(q, 0, self._white)
            im = self._process(raw)
        return upright(reconstruct_highlights(im, self.info.wb), self.info.flip)


def peek(path) -> tuple[np.ndarray | None, tuple[float | None, float] | None]:
    """The camera's own JPEG as upright RGB, and (time taken, focal length). Either can be None."""
    im = about = None
    try:
        with rawpy.RawPy() as raw:
            raw.open_file(os.fspath(path))  # reads only the parts it needs, so it's quick on a card
            flip, o = raw.sizes.flip, getattr(raw, "other", None)
            stamp = getattr(o, "timestamp", None)
            stamp = stamp.timestamp() if hasattr(stamp, "timestamp") else stamp
            about = float(stamp) if stamp else None, float(getattr(o, "focal_length", 0) or 0)
            t = raw.extract_thumb()
            if t.format == rawpy.ThumbFormat.JPEG:
                im = cv2.imdecode(np.frombuffer(t.data, np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
                im = None if im is None else upright(im[..., ::-1], flip)
            else:
                im = upright(np.array(t.data), flip)
    except (rawpy.LibRawError, OSError):
        pass
    return im, about


def embedded_preview(path) -> np.ndarray | None:
    """The camera's own JPEG as upright RGB, or None."""
    return peek(path)[0]
