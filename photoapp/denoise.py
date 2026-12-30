"""Noise reduction on the raw sensor data, before demosaicing.

The sensor's noise is simple there: every sample is independent and its
variance grows linearly with brightness. The steps are:

1. measure that line from the photo itself (`noise_model`),
2. transform the samples so that the noise has the same strength everywhere,
3. rotate the four colour planes into one brightness and three colour planes,
4. remove noise with overlapping 8x8 cosine blocks, in two passes and at
   several scales, so that both grain and large colour blotches go away.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

_N = 8
_D = np.array([[math.sqrt((1 if k == 0 else 2) / _N) * math.cos(math.pi * (2 * n + 1) * k / (2 * _N))
                for n in range(_N)] for k in range(_N)], np.float32)
_K1 = np.kaiser(_N, 2.0).astype(np.float32)
_BLOCK = 8
# The 15th percentile of an 8x8 block's filtered variance, relative to the true
# variance, for pure white noise (measured by simulation; see the tests).
_QUANTILE = 15
_QUANTILE_BIAS = 0.680
_KERNEL = np.outer([1, -2, 1], [1, -2, 1]).astype(np.float32) / 6


def noise_model(planes: np.ndarray, white: float) -> tuple[float, float]:
    """Return (a, b) with noise variance = a * signal + b, in raw units."""
    means, variances, weights = [], [], []
    for p in planes:
        r = cv2.filter2D(p, -1, _KERNEL)
        h, w = (s // _BLOCK * _BLOCK for s in p.shape)
        size = (w // _BLOCK, h // _BLOCK)
        m = cv2.resize(p[:h, :w], size, interpolation=cv2.INTER_AREA).ravel()
        v = cv2.resize((r * r)[:h, :w], size, interpolation=cv2.INTER_AREA).ravel()
        ok = m < white * 0.85
        m, v = m[ok], v[ok]
        if len(m) < 400:
            continue
        order = np.argsort(m)
        for part in np.array_split(order, 16):
            means.append(float(np.mean(m[part])))
            variances.append(float(np.percentile(v[part], _QUANTILE)) / _QUANTILE_BIAS)
    if len(means) < 4:
        return 1e-3, 1.0
    m, v = np.array(means), np.maximum(np.array(variances), 1e-3)
    # Texture can only raise a measurement, so fit towards the lower side.
    w = 1 / v
    a, b = 0.0, float(np.min(v))
    for _ in range(12):
        A = np.stack([m, np.ones_like(m)], 1)
        a, b = np.linalg.lstsq(A * w[:, None], v * w, rcond=None)[0]
        if b < 0:
            b = 0.0
            a = float(np.sum(w * w * m * v) / max(np.sum(w * w * m * m), 1e-12))
        if a < 0:
            a, b = 0.0, float(np.sum(w * w * v) / np.sum(w * w))
        fit = np.maximum(a * m + b, 1e-3)
        w = 1 / fit * np.where(v > fit * 1.1, 0.15, 1.0)
    return max(float(a), 1e-3), max(float(b), 1e-2)


def _forward(x, a, b):
    return 2 / a * np.sqrt(np.maximum(a * x + 0.375 * a * a + b, 0))


def _inverse(y, a, b):
    return a / 4 * y * y - a / 8 - b / a


def _basis(wb) -> np.ndarray:
    """Orthonormal basis whose first axis is a neutral grey in this light."""
    u = 1 / np.sqrt(np.maximum(np.asarray(wb, np.float64), 1e-6))
    u /= np.linalg.norm(u)
    r = 1 / math.sqrt(2)
    seeds = np.array([u, [r, 0, 0, -r], [0, r, -r, 0], [.5, -.5, -.5, .5]])
    out = []
    for s in seeds:
        for o in out:
            s = s - o * (s @ o)
        out.append(s / np.linalg.norm(s))
    return np.array(out, np.float32)


def _dct2(x):
    H, W = x.shape
    y = np.matmul(_D, x.reshape(H // _N, _N, W)).reshape(-1, _N) @ _D.T
    return y.reshape(H // _N, _N, W // _N, _N)


def _idct2(c):
    a, _, b, _ = c.shape
    y = (c.reshape(-1, _N) @ _D).reshape(a, _N, b * _N)
    return np.matmul(_D.T, y).reshape(a * _N, b * _N)


def _shrink(x, lam, pilot, pool, step):
    """Average of block-wise shrinkage over shifted grids. Noise has std 1."""
    h, w = x.shape
    P = _N
    H, W = ((s + _N - 1) // _N * _N + _N for s in (h, w))
    def pad(q):
        return cv2.copyMakeBorder(q, P, H - h, P, W - w, cv2.BORDER_REFLECT)
    X = pad(x)
    R = pad(pilot) if pilot is not None else None
    win = np.outer(_K1, _K1)[None, :, None, :]

    def work(offsets):
        num = np.zeros(X.shape, np.float32)
        den = np.zeros(X.shape, np.float32)
        for dy, dx in offsets:
            s = np.s_[dy:dy + H, dx:dx + W]
            c = _dct2(X[s])
            if R is None:
                g = (np.abs(c) > lam).astype(np.float32)
            else:
                p = _dct2(R[s])
                p *= p
                g = p / (p + lam * lam)
            g[:, 0, :, 0] = 1
            weight = 1 / np.sum(g * g, axis=(1, 3), keepdims=True)
            c *= g
            ww = (weight * win).reshape(H, W)
            num[s] += _idct2(c) * ww
            den[s] += ww
        return num, den

    offs = [(i, j) for i in range(0, _N, step) for j in range(0, _N, step)]
    # A quincunx keeps the quality of the full grid at half the work.
    offs = [o for o in offs if (o[0] // step + o[1] // step) % 2 == 0]
    n = pool._max_workers
    parts = list(pool.map(work, [offs[i::n] for i in range(min(n, len(offs)))]))
    num = sum(p[0] for p in parts)
    den = sum(p[1] for p in parts)
    return (num / np.maximum(den, 1e-9))[P:P + h, P:P + w]


def _denoise_plane(x, pool, scales, step=2, hard=2.7, wiener=1.0):
    if scales > 1 and min(x.shape) >= 128:
        h, w = x.shape
        f = 4
        size = ((w + f - 1) // f, (h + f - 1) // f)
        X = cv2.copyMakeBorder(x, 0, size[1] * f - h, 0, size[0] * f - w, cv2.BORDER_REFLECT)
        lo = cv2.resize(X, size, interpolation=cv2.INTER_AREA) * f  # noise std is 1 again
        delta = _denoise_plane(lo, pool, scales - 1, step, hard, wiener) - lo
        x = x + cv2.resize(delta / f, (size[0] * f, size[1] * f), interpolation=cv2.INTER_CUBIC)[:h, :w]
    pilot = _shrink(x, hard, None, pool, step)
    return _shrink(x, wiener, pilot, pool, step)


class Denoised:
    """The result of the slow part. `mix` gives any strength from it quickly."""

    def __init__(self, planes: np.ndarray, wb, white: float, threads: int = 4):
        self.noise = noise_model(planes, white)
        self._basis = _basis(wb)
        y = self._to(planes)
        with ThreadPoolExecutor(threads) as pool:
            # Small numbers, so half precision is exact enough and saves memory.
            self._change = np.stack([(_denoise_plane(c, pool, 3 if i else 2) - c).astype(np.float16)
                                     for i, c in enumerate(y)])

    def _to(self, planes):
        y = _forward(planes, *self.noise)
        return (self._basis @ y.reshape(4, -1)).reshape(y.shape)

    def mix(self, planes: np.ndarray, luma: float, colour: float) -> np.ndarray:
        """`planes` with this much of the brightness and colour noise (0..1) removed."""
        k = np.array([luma, colour, colour, colour], np.float32)[:, None, None]
        z = self._to(planes) + k * self._change
        return _inverse((self._basis.T @ z.reshape(4, -1)).reshape(z.shape), *self.noise)
