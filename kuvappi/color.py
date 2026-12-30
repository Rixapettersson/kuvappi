"""Colour matrices and white balance.

Images in the engine are linear camera RGB that already carries the camera's
own white balance, scaled so that a clipped green sample is 1.
"""
from __future__ import annotations

import numpy as np

# linear ProPhoto (D50) -> linear sRGB (D65)
PROPHOTO_TO_SRGB = np.array([[2.03408, -0.72733, -0.30675],
                             [-0.22881, 1.23173, -0.00292],
                             [-0.00856, -0.15327, 1.16183]], np.float64)
SRGB_TO_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                        [0.2126729, 0.7151522, 0.0721750],
                        [0.0193339, 0.1191920, 0.9503041]], np.float64)
SRGB_TO_REC2020 = np.array([[0.6274, 0.3293, 0.0433],
                            [0.0691, 0.9195, 0.0114],
                            [0.0164, 0.0880, 0.8956]], np.float64)
PROPHOTO_Y = np.array([0.2880, 0.7119, 0.0001], np.float32)
TEMP_MIN, TEMP_MAX = 2000, 12000
TINT_MAX = 100


def camera_to_prophoto(xyz_to_cam: np.ndarray) -> np.ndarray:
    cam = np.asarray(xyz_to_cam, np.float64)[:3, :3] @ SRGB_TO_XYZ
    if not np.any(cam):
        return np.linalg.inv(PROPHOTO_TO_SRGB)
    cam /= cam.sum(axis=1, keepdims=True)
    return np.linalg.inv(PROPHOTO_TO_SRGB) @ np.linalg.inv(cam)


def _locus(t):
    u = (0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) / (1 + 8.42420235e-4 * t + 7.08145163e-7 * t * t)
    v = (0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) / (1 - 2.89741816e-5 * t + 1.61456053e-7 * t * t)
    return np.array([u, v])


def _normal(t):
    d = _locus(t * 1.001) - _locus(t * 0.999)
    n = np.array([-d[1], d[0]]) / np.hypot(*d)
    return n if n[1] > 0 else -n  # towards green


def multipliers(temp: float, tint: float, xyz_to_cam) -> np.ndarray:
    """Channel gains (R, G, B; G = 1) that make this light neutral."""
    u, v = _locus(temp) + _normal(temp) * tint / 3000
    d = 2 * u - 8 * v + 4
    x, y = 3 * u / d, 2 * v / d
    n = np.asarray(xyz_to_cam, np.float64)[:3, :3] @ np.array([x / y, 1, (1 - x - y) / y])
    m = 1 / np.maximum(n, 1e-4)
    return m / m[1]


def temperature(mul, xyz_to_cam) -> tuple[float, float]:
    """The (temp, tint) whose `multipliers` are `mul`."""
    M = np.asarray(xyz_to_cam, np.float64)[:3, :3]
    if not np.any(M):
        return 5500.0, 0.0
    X, Y, Z = np.linalg.solve(M, 1 / np.asarray(mul, np.float64)[:3])
    p = np.array([4 * X, 6 * Y]) / (X + 15 * Y + 3 * Z)
    lo, hi = 1e6 / 25000, 1e6 / 1500
    for _ in range(5):
        mired = np.linspace(lo, hi, 60)
        dist = [np.hypot(*(p - _locus(1e6 / q))) for q in mired]
        i = int(np.argmin(dist))
        lo, hi = mired[max(i - 1, 0)], mired[min(i + 1, 59)]
    t = 2e6 / (lo + hi)
    return float(t), float((p - _locus(t)) @ _normal(t) * 3000)
