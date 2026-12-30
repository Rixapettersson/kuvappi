"""Develops linear camera RGB into a finished sRGB picture.

The same code draws previews, 100% views and exports. Everything that depends
on neighbouring pixels is measured relative to the full photo, so a preview
shows what the export will look like.
"""
from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from . import color
from .edit import CURVE_X, HUE_ANGLES
from .rawio import Info

GREY = 0.1845
_P2R = (color.SRGB_TO_REC2020 @ color.PROPHOTO_TO_SRGB).astype(np.float32)
_R2S = np.linalg.inv(color.SRGB_TO_REC2020).astype(np.float32)
_LUMA = np.array([[0.2126, 0.7152, 0.0722]], np.float32)
_BASE_EDGE = 640
_pool = ThreadPoolExecutor(max(2, min(8, os.cpu_count() or 4)), thread_name_prefix="render")


def frame_size(size, edit) -> tuple[int, int]:
    """Pixel size of the finished picture for an upright photo of `size`."""
    l, t, r, b = edit["crop"]
    return max(1, round(size[0] * (r - l))), max(1, round(size[1] * (b - t)))


def _fill_zoom(w, h, angle):
    """How much a photo must grow so that turning it leaves no empty corners."""
    a = abs(math.radians(angle))
    return max(math.cos(a) + math.sin(a) * h / w, math.cos(a) + math.sin(a) * w / h)


def _placement(size, edit, out, offset=(0, 0)):
    """Matrix from an output pixel to a source pixel. `out` is the full output size."""
    w, h = size
    l, t, r, b = edit["crop"]
    sx, sy = w * (r - l) / out[0], h * (b - t) / out[1]
    a = -math.radians(edit["angle"])
    z = _fill_zoom(w, h, edit["angle"])
    c, s = math.cos(a) / z, math.sin(a) / z
    # output pixel -> upright frame, relative to its centre
    x0, y0 = (offset[0] + .5) * sx + l * w - w / 2, (offset[1] + .5) * sy + t * h - h / 2
    return np.array([[c * sx, -s * sy, c * x0 - s * y0 + w / 2 - .5],
                     [s * sx, c * sy, s * x0 + c * y0 + h / 2 - .5]], np.float64)


def _warp(im, m, size):
    if np.allclose(m, np.eye(2, 3)) and im.shape[1::-1] == tuple(size):
        return im
    zoom = math.hypot(m[0, 0], m[1, 0])
    if zoom > 1.5:  # shrinking: average first, or fine detail turns into jaggies
        h, w = im.shape[:2]
        nw, nh = max(1, round(w / zoom)), max(1, round(h / zoom))
        im = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)
        fx, fy = nw / w, nh / h
        m = np.array([[m[0, 0] * fx, m[0, 1] * fx, (m[0, 2] + .5) * fx - .5],
                      [m[1, 0] * fy, m[1, 1] * fy, (m[1, 2] + .5) * fy - .5]])
    return cv2.warpAffine(im, m, tuple(size), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def _curve_table(points) -> np.ndarray | None:
    """Smooth monotone curve through the five points, as a 1024-step table."""
    y = np.maximum.accumulate(np.asarray(points, np.float64))
    x = np.asarray(CURVE_X)
    if np.allclose(y, x):
        return None
    d = np.diff(y) / np.diff(x)
    m = np.empty(5)
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, 4):
        m[i] = 0 if d[i - 1] * d[i] <= 0 else 2 * d[i - 1] * d[i] / (d[i - 1] + d[i])
    t = np.linspace(0, 1, 1025)
    i = np.minimum((t * 4).astype(int), 3)
    s, h = t * 4 - i, 0.25
    out = ((2 * s**3 - 3 * s**2 + 1) * y[i] + (s**3 - 2 * s**2 + s) * h * m[i]
           + (3 * s**2 - 2 * s**3) * y[i + 1] + (s**3 - s**2) * h * m[i + 1])
    return np.clip(out, 0, 1).astype(np.float32)


def _hue_tables(edit):
    if not any(any(edit[k]) for k in ("hue", "hue_saturation", "hue_lightness")):
        return None
    a = np.arange(720) / 2
    xs = HUE_ANGLES + [360]
    def table(v):
        # cosine steps between neighbouring colours, so there is no visible edge
        i = np.clip(np.searchsorted(xs, a, side="right") - 1, 0, 7)
        x = np.asarray(xs, float)
        s = (a - x[i]) / (x[i + 1] - x[i])
        s = (1 - np.cos(np.pi * s)) / 2
        v = np.array(list(v) + [v[0]], float)
        return (v[i] * (1 - s) + v[i + 1] * s).astype(np.float32) / 100
    return table(edit["hue"]) * 30, table(edit["hue_saturation"]), table(edit["hue_lightness"])


class Developer:
    """Settings worked out once per picture, then applied to strips of pixels."""

    def __init__(self, info: Info, base_ev: float, edit: dict):
        gain = np.ones(3)
        if edit["temp"] is not None:
            gain = color.multipliers(edit["temp"], edit["tint"], info.xyz_to_cam) / info.wb
        self.ev = base_ev + edit["exposure"]
        self.matrix = (info.matrix @ np.diag(gain) * 2.0**self.ev).astype(np.float32)
        self.shadows = edit["shadows"] / 100 * 1.6
        self.highlights = edit["highlights"] / 100 * 1.3
        self.contrast = 1.5 * 2 ** (edit["contrast"] / 100 * 0.7)
        # Where the sensor clips becomes white at the photo's own exposure.
        self.white = min(max(2.0**base_ev * 1.1, 1.5), 8.0)
        self.saturation = 1.1 * (1 + edit["saturation"] / 100)
        self.curve = _curve_table(edit["curve"])
        self.hues = _hue_tables(edit)
        self.sharpening = edit["sharpening"] / 100

    # -- shadows and highlights -------------------------------------------
    def base_maps(self, source):
        """Edge-aware brightness map (as a, b of a guided filter) for the whole photo."""
        h, w = source.shape[:2]
        f = min(1.0, _BASE_EDGE / max(h, w))
        s = cv2.resize(source, (max(1, round(w * f)), max(1, round(h * f))), interpolation=cv2.INTER_AREA)
        l = self._log_luma(cv2.transform(s, self.matrix))
        r = (max(l.shape) // 40,) * 2
        m = cv2.blur(l, r)
        v = cv2.blur(l * l, r) - m * m
        a = v / (v + 0.6)
        return np.dstack([cv2.blur(a, r), cv2.blur(m - a * m, r)])

    @staticmethod
    def _log_luma(im):
        y = cv2.transform(im, color.PROPHOTO_Y.reshape(1, 3))
        return np.log2(np.maximum(y, 1e-5) / GREY)

    def _tone(self, x):
        g = GREY * (1 / GREY - 1) ** (1 / self.contrast)
        def f(v):
            return 1 / (1 + (g / v) ** self.contrast)
        return np.minimum(1 / (cv2.pow(g / np.maximum(x, 1e-6), self.contrast) + 1) / f(self.white), 1)

    def strip(self, lin, maps):
        """Linear camera RGB -> sRGB 0..1, before sharpening."""
        x = np.maximum(cv2.transform(lin, self.matrix), 0)
        if maps is not None:
            base = maps[..., 0] * self._log_luma(x) + maps[..., 1]
            ev = self.shadows * np.clip(-base / 4, 0, 1) + self.highlights * np.clip(base / 2.5, 0, 1.4)
            x *= np.exp2(ev)[..., None]
        # Bending each channel in Rec. 2020 matched the cameras' own colours best
        # in tests. In a wider space bright yellow turned orange or pink.
        x = np.maximum(cv2.transform(x, _P2R), 0)
        x = cv2.transform(self._tone(x), _R2S)
        l = cv2.transform(x, _LUMA)[..., None]
        d = x - l
        d *= self.saturation
        # Colours outside sRGB move towards grey instead of being cut off.
        m = np.maximum(d.max(2, keepdims=True) / np.maximum(1 - l, 1e-5),
                       -d.min(2, keepdims=True) / np.maximum(l, 1e-5))
        x = l + d / np.maximum(1, m)
        x = np.clip(x, 0, 1)
        x = np.where(x <= .0031308, 12.92 * x, 1.055 * cv2.pow(x, 1 / 2.4) - .055).astype(np.float32)
        if self.hues is not None:
            x = self._shift_hues(x)
        if self.curve is not None:
            x = self._apply_curve(x)
        return x

    def _shift_hues(self, x):
        hue, sat, light = self.hues
        hsv = cv2.cvtColor(x, cv2.COLOR_RGB2HSV)
        i = (hsv[..., 0] * 2).astype(np.int32) % 720
        # near-greys have no reliable hue: fade the effect in with saturation
        k = np.clip(hsv[..., 1] / 0.25, 0, 1)
        k = k * k * (3 - 2 * k)
        l = cv2.transform(x, _LUMA)
        if hue.any():
            hsv[..., 0] = (hsv[..., 0] + hue[i] * k) % 360
            x = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
            x += (l - cv2.transform(x, _LUMA))[..., None]
        g = np.exp2(light[i] * k)[..., None]
        s = (1 + sat[i] * k)[..., None]
        l = l[..., None]
        return np.clip((l + (x - l) * s) * g, 0, 1)

    def _apply_curve(self, x):
        def f(v):
            p = v * 1024
            i = np.minimum(p.astype(np.int32), 1023)
            q = p - i
            return self.curve[i] * (1 - q) + self.curve[i + 1] * q
        lo, hi = x.min(2, keepdims=True), x.max(2, keepdims=True)
        tlo, thi = f(lo), f(hi)
        return tlo + (x - lo) * ((thi - tlo) / np.maximum(hi - lo, 1e-6))


def develop(source: np.ndarray, info: Info, base_ev: float, edit: dict, out=None, region=None,
            guide: np.ndarray | None = None) -> np.ndarray:
    """Render to 8-bit sRGB.

    `out` is the size of the whole finished picture (default: the source's own
    resolution) and `region` an (x, y, w, h) part of it. `guide` is a smaller
    version of the photo for measuring shadows and highlights.
    """
    h, w = source.shape[:2]
    if out is None:
        out = frame_size((w, h), edit)
    X, Y, W, H = region or (0, 0, *out)
    dev = Developer(info, base_ev, edit)
    scale = out[0] / max(1, info.size[0] * (edit["crop"][2] - edit["crop"][0]))  # output / full size
    pad = 4 if dev.sharpening else 0
    x0, y0, x1, y1 = max(0, X - pad), max(0, Y - pad), min(out[0], X + W + pad), min(out[1], Y + H + pad)
    size = (x1 - x0, y1 - y0)
    lin = _warp(source, _placement((w, h), edit, out, (x0, y0)), size)
    maps = None
    if dev.shadows or dev.highlights:
        m = dev.base_maps(source if guide is None else guide)
        mh, mw = m.shape[:2]
        place = _placement((mw, mh), edit, out, (x0, y0))
        maps = cv2.warpAffine(m, place, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_REPLICATE)
    res = np.empty((size[1], size[0], 3), np.float32)
    step = max(16, min(128, 260000 // max(size[0], 1)))

    def work(i):
        s = np.s_[i:i + step]
        res[s] = dev.strip(lin[s], None if maps is None else maps[s])
    list(_pool.map(work, range(0, size[1], step)))
    if dev.sharpening:
        # Below full size there is less to sharpen: shrinking already did it.
        amount = dev.sharpening * 1.25 * min(1.0, 0.35 + scale)
        l = cv2.cvtColor(res, cv2.COLOR_RGB2GRAY)
        d = l - cv2.GaussianBlur(l, (0, 0), max(0.6, min(scale, 1.0)))
        res += (amount * np.sign(d) * np.maximum(np.abs(d) - .004, 0))[..., None]
    res = res[Y - y0:Y - y0 + H, X - x0:X - x0 + W]
    return cv2.convertScaleAbs(np.maximum(res, 0), alpha=255)


def match_exposure(proxy: np.ndarray, info: Info, reference: np.ndarray | None) -> float:
    """Base exposure that gives the photo the brightness of the camera's own JPEG."""
    from . import edit as E
    if reference is None:
        return 0.7
    h, w = proxy.shape[:2]
    small = cv2.resize(proxy, (max(1, round(w * 300 / max(h, w))), max(1, round(h * 300 / max(h, w)))),
                       interpolation=cv2.INTER_AREA)
    rh, rw = reference.shape[:2]
    # In-camera 16:9 and similar formats are centre crops of the sensor.
    e = E.new()
    e["sharpening"] = 0
    f = (rw / rh) / (w / h)
    if f > 1.02:
        e["crop"] = [0, .5 - .5 / f, 1, .5 + .5 / f]
    elif f < .98:
        e["crop"] = [.5 - .5 * f, 0, .5 + .5 * f, 1]

    def light(im):
        s = cv2.resize(im, (48, 32), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        return float(np.mean(cv2.cvtColor(s, cv2.COLOR_RGB2LAB)[..., 0]))
    target = light(reference)
    lo, hi = -3.0, 6.0
    for _ in range(9):
        mid = (lo + hi) / 2
        if light(develop(small, info, mid, e)) < target:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 2)
