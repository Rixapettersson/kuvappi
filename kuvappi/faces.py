"""Finds faces and tells whether their eyes are open. Runs on this computer only.

Uses three small models from Google's MediaPipe (see models/README.md) through
OpenCV, so no other program or connection is needed.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MODELS = Path(__file__).parent / "models"
MIN_FACE = 0.035      # of the photo's long edge; smaller faces are background
_loading = threading.Lock()  # OpenCV fails if two threads load their first model at once
_GRID = 48
_EDGE = 192
# The landmarks that the expression model reads, in its order.
_SUBSET = np.array([
    0, 1, 4, 5, 6, 7, 8, 10, 13, 14, 17, 21, 33, 37, 39, 40, 46, 52, 53, 54, 55, 58, 61, 63, 65, 66, 67, 70, 78, 80,
    81, 82, 84, 87, 88, 91, 93, 95, 103, 105, 107, 109, 127, 132, 133, 136, 144, 145, 146, 148, 149, 150, 152, 153,
    154, 155, 157, 158, 159, 160, 161, 162, 163, 168, 172, 173, 176, 178, 181, 185, 191, 195, 197, 234, 246, 249, 251,
    263, 267, 269, 270, 276, 282, 283, 284, 285, 288, 291, 293, 295, 296, 297, 300, 308, 310, 311, 312, 314,
    317, 318, 321, 323, 324, 332, 334, 336, 338, 356, 361, 362, 365, 373, 374, 375, 377, 378, 379, 380, 381, 382, 384,
    385, 386, 387, 388, 389, 390, 397, 398, 400, 402, 405, 409, 415, 454, 466, 468, 469, 470, 471, 472, 473, 474, 475,
    476, 477])
_BLINK = [9, 10]
_SMILE = [44, 45]


@dataclass
class Face:
    box: tuple[float, float, float, float]  # left, top, width, height in pixels of the given picture
    score: float
    closed: float = 0.0   # 0 is wide open, 1 is shut; the more open eye counts
    smile: float = 0.0
    read: bool = False    # whether the expression could be read
    eyes: np.ndarray | None = None  # the two eye centres


class Faces:
    """Not safe to share between threads: make one for each."""

    def __init__(self):
        with _loading:
            self.detector, self.landmarks, self.expression = (
                cv2.dnn.readNetFromTFLite(str(MODELS / f"face_{n}.tflite"))
                for n in ("detector", "landmarks", "expression"))
        g = (np.arange(_GRID, dtype=np.float32) + .5) / _GRID
        self.anchors = np.stack(np.meshgrid(g, g), -1).reshape(-1, 2)

    def find(self, rgb: np.ndarray) -> list[Face]:
        h, w = rgb.shape[:2]
        found = []
        for x, y, side in _windows(w, h):
            found += self._detect(rgb, x, y, side)
        keep = []
        for score, box, points in sorted(found, key=lambda f: -f[0]):
            if max(box[2:]) >= MIN_FACE * max(w, h) and all(_overlap(box, k[1]) < .35 for k in keep):
                keep.append((score, box, points))
        return [self._read(rgb, *f) for f in keep[:30]]

    def _detect(self, rgb, x, y, side):
        h, w = rgb.shape[:2]
        # A window can reach past the photo; the rest of it is black.
        part = rgb[max(y, 0):min(y + side, h), max(x, 0):min(x + side, w)]
        s = _EDGE / side
        small = cv2.resize(part, (max(1, round(part.shape[1] * s)), max(1, round(part.shape[0] * s))),
                           interpolation=cv2.INTER_AREA)
        ox, oy = round((max(x, 0) - x) * s), round((max(y, 0) - y) * s)
        im = np.zeros((_EDGE, _EDGE, 3), np.float32)
        small = small[:_EDGE - oy, :_EDGE - ox]
        im[oy:oy + small.shape[0], ox:ox + small.shape[1]] = small
        self.detector.setInput((im / 127.5 - 1).transpose(2, 0, 1)[None])
        out = self.detector.forward(self.detector.getUnconnectedOutLayersNames())
        boxes, scores = sorted((o.reshape(_GRID * _GRID, -1) for o in out), key=lambda o: -o.shape[1])
        scores = 1 / (1 + np.exp(-np.clip(scores[:, 0], -100, 100)))
        for i in np.flatnonzero(scores > .6):
            b = boxes[i].reshape(-1, 2) / _EDGE
            c = (b[0] + self.anchors[i]) * side + (x, y)
            size = b[1] * side
            points = (b[2:] + self.anchors[i]) * side + (x, y)
            yield float(scores[i]), (*(c - size / 2).tolist(), *size.tolist()), points

    def _read(self, rgb, score, box, points) -> Face:
        face = Face(box, score, eyes=points[:2])
        d = points[1] - points[0]
        angle = float(np.arctan2(d[1], d[0]))
        c = np.array([box[0] + box[2] / 2, box[1] + box[3] / 2])
        side = max(box[2:]) * 1.5
        co, si = np.cos(angle) * side / 256, np.sin(angle) * side / 256
        m = np.array([[co, -si, c[0] - 128 * co + 128 * si], [si, co, c[1] - 128 * si - 128 * co]])
        im = cv2.warpAffine(rgb, m, (256, 256), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        self.landmarks.setInput((im.astype(np.float32) / 255).transpose(2, 0, 1)[None])
        out = [np.asarray(o).ravel() for o in self.landmarks.forward(["Identity", "Identity_1"])]
        if out[1][0] < .5:
            return face
        p = out[0].reshape(-1, 3)[:, :2]
        p = np.c_[p, np.ones(len(p))] @ m.T
        self.expression.setInput(p[_SUBSET].astype(np.float32)[None])
        e = self.expression.forward().ravel()
        face.closed, face.smile, face.read = float(min(e[_BLINK])), float(np.mean(e[_SMILE])), True
        face.eyes = np.stack([p[[33, 133]].mean(0), p[[362, 263]].mean(0)])
        return face


def _windows(w, h):
    """The whole photo, then overlapping squares, so that smaller faces are found too."""
    yield (w - max(w, h)) // 2, (h - max(w, h)) // 2, max(w, h)
    for side in (min(w, h), min(w, h) // 2):
        nx, ny = (1 if q == side else int(np.ceil((q - side) / (side * .7))) + 1 for q in (w, h))
        for y in np.linspace(0, h - side, ny).astype(int):
            for x in np.linspace(0, w - side, nx).astype(int):
                yield int(x), int(y), side


def _overlap(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    # Also counts a small box inside a big one: a window's edge can cut a face.
    return w * h / min(a[2] * a[3], b[2] * b[3])
