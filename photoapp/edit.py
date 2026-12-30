"""The settings of one photo, and which of them make up a look (preset)."""
from __future__ import annotations

import copy

HUES = ["red", "orange", "yellow", "green", "aqua", "blue", "purple", "magenta"]
HUE_ANGLES = [0, 30, 60, 120, 180, 225, 270, 315]
CURVE_X = [0.0, 0.25, 0.5, 0.75, 1.0]

# Belongs to the photo: never stored in a preset or copied as part of a look.
PHOTO_DEFAULTS = {
    "exposure": 0.0,        # stops, on top of the photo's measured base exposure
    "temp": None,           # kelvin; None is as shot
    "tint": None,
    "angle": 0.0,           # degrees, clockwise
    "crop": [0.0, 0.0, 1.0, 1.0],  # left, top, right, bottom of the upright frame
}
# The look: all -100..100 or 0..100.
LOOK_DEFAULTS = {
    "contrast": 0, "highlights": 0, "shadows": 0, "saturation": 0,
    "sharpening": 40, "noise_luma": 50, "noise_colour": 100,
    "curve": list(CURVE_X),
    "hue": [0] * 8, "hue_saturation": [0] * 8, "hue_lightness": [0] * 8,
}
DEFAULTS = {**PHOTO_DEFAULTS, **LOOK_DEFAULTS}

_LIMITS = {"exposure": (-5, 5), "temp": (1500, 25000), "tint": (-150, 150), "angle": (-45, 45),
           "sharpening": (0, 100), "noise_luma": (0, 100), "noise_colour": (0, 100)}


def _number(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise ValueError
    return min(max(v, lo), hi)


def clean(values: dict, defaults: dict = DEFAULTS) -> dict:
    """A complete, valid copy of `values`; anything unusable becomes the default."""
    out = copy.deepcopy(defaults)
    for k, d in defaults.items():
        if k not in values:
            continue
        v = values[k]
        try:
            if v is None:
                if d is not None:
                    continue
                out[k] = None
            elif isinstance(d, list):
                lo, hi = (0, 1) if k in ("curve", "crop") else (-100, 100)
                if not isinstance(v, (list, tuple)) or len(v) != len(d):
                    continue
                out[k] = [_number(q, lo, hi) for q in v]
            else:
                out[k] = _number(v, *_LIMITS.get(k, (-100, 100)))
        except ValueError:
            pass
    if "crop" in out:
        l, t, r, b = out["crop"]
        if r - l < 0.02 or b - t < 0.02:
            out["crop"] = [0.0, 0.0, 1.0, 1.0]
    if (out.get("temp", 0) is None) != (out.get("tint", 0) is None):
        out["temp"] = out["tint"] = None
    return out


def new() -> dict:
    return copy.deepcopy(DEFAULTS)


def look(edit: dict) -> dict:
    return {k: copy.deepcopy(edit[k]) for k in LOOK_DEFAULTS}


def with_look(edit: dict, values: dict) -> dict:
    return {**copy.deepcopy(edit), **clean(values, LOOK_DEFAULTS)}


def before(edit: dict) -> dict:
    """The unedited photo, framed the same way so that both sides line up."""
    e = new()
    e["crop"], e["angle"] = list(edit["crop"]), edit["angle"]
    return e
