import hashlib
import json

import cv2
import numpy as np
import pytest

from photoapp import picking
from photoapp.faces import Face, Faces
from photoapp.picking import Measured, pick, sharpness
from photoapp.project import Project
from test_core import RAWS, card, raw  # noqa: F401


def picture(seed=0):
    rng = np.random.default_rng(seed)
    im = np.full((800, 1200, 3), 90, np.uint8)
    for _ in range(150):
        x, y, r = rng.integers(0, 1200), rng.integers(0, 800), int(rng.integers(8, 70))
        cv2.circle(im, (int(x), int(y)), r, tuple(int(v) for v in rng.integers(0, 255, 3)), -1, cv2.LINE_AA)
    return im


def noisy(im, amount):
    n = np.random.default_rng(5).normal(size=im.shape) * amount
    return np.clip(im + n, 0, 255).astype(np.uint8)


@pytest.mark.parametrize("noise", [0, 12])
def test_blur_and_shake_are_told_from_sharp(noise):
    grey = picture()[..., 0]
    shake = np.zeros((15, 15), np.float32)
    shake[7] = 1 / 15
    sharp, blurred, shaken = (sharpness(noisy(g, noise)) for g in (
        grey, cv2.GaussianBlur(grey, (0, 0), 3), cv2.filter2D(grey, -1, shake)))
    assert sharp > picking.BLURRY + .1
    assert blurred < picking.BLURRY and shaken < picking.BLURRY


def m(t, sharp=1.5, view=100, colour=0, **k):
    c = [0.] * 128
    c[colour] = 1.
    return Measured(time=t, focal=35, sharp=sharp, light=k.pop("light", 100), colours=c, small=[view] * (64 * 36), **k)


def on(r):
    return {k for k, v in r.items() if v["on"]}


def test_the_best_of_each_view_is_picked():
    r = pick({"a": m(0, 1.4), "b": m(2, 1.6), "c": m(4, 1.5),   # one view
              "d": m(6, 1.5, view=180),                        # reframed
              "e": m(300, 1.4),                                # later
              "f": m(302, 1.5, colour=9)})                     # somewhere else
    assert on(r) == {"b", "d", "e", "f"}
    assert [(r[k]["situation"], r[k]["view"]) for k in "abcdef"] == [(1, 1)] * 3 + [(1, 2), (2, 1), (3, 1)]


def test_faults_are_not_picked():
    r = pick({"a": m(0, 1.1), "b": m(1, 1.6, closed=1.), "c": m(2, 1.4), "d": m(3, 1.7, light=20),
              "e": m(4, 1.6, face_sharp=1.05), "x": Measured(error="broken"), "g": m(500, 1.1)})
    assert on(r) == {"c"}
    assert [r[k]["flags"] for k in "abcdexg"] == [["blurry"], ["eyes"], [], ["dark"], ["face"], ["error"], ["blurry"]]


def test_closed_eyes_are_kept_when_there_is_nothing_better():
    assert on(pick({"a": m(0, 1.1), "b": m(1, 1.5, closed=1.)})) == {"b"}


def test_a_dark_evening_is_not_a_fault():
    assert on(pick({k: m(i, 1.4 + i / 100, light=25) for i, k in enumerate("abc")})) == {"c"}


class Found:
    """Stands in for Faces, with faces at known places."""

    def __init__(self, *faces):
        self.faces = [Face(box, 1., closed=closed, read=True) for box, closed in faces]

    def find(self, _):
        return self.faces


def test_eyes_are_read_from_small_faces_but_not_from_the_background():
    im = noisy(picture(), 12)
    im[:, 600:] = cv2.GaussianBlur(im, (0, 0), 4)[:, 600:]
    front, behind = (100, 100, 200, 200), (800, 100, 200, 200)
    a = picking.measure_image(im, Found((front, .1), (behind, .9)))
    assert a.closed == 0 and a.shut == 0 and a.face_sharp > picking.FACE_BLURRY
    b = picking.measure_image(im, Found(((100, 100, 45, 45), .9), ((200, 100, 45, 45), .1)))
    assert b.closed == .5 and b.shut > 0 and b.face_sharp is None


def test_eyes_that_are_more_open_win():
    assert on(pick({"a": m(0, 1.55, shut=.15), "b": m(1, 1.5)})) == {"b"}


def test_long_series_get_two_and_every_good_photo_can_be_kept():
    s = {f"{i:02}": m(i, 1.5 + i / 1000) for i in range(12)}
    s["05"] = m(5, 1.1)
    assert on(pick(s)) == {"11", "08"}
    assert on(pick(s, picking.MANY)) == set(s) - {"05"}


def test_photos_without_a_time_still_work():
    assert on(pick({"a": m(None), "b": m(None, 1.6), "c": m(3)})) == {"b", "c"}


def test_faces_need_no_connection_and_find_none_in_shapes():
    assert Faces().find(picture()) == []


def test_picks_are_saved_and_edits_survive(card, tmp_path):  # noqa: F811
    p = Project.create(tmp_path / "Pictures", "a", card)
    a, b = p.files
    p.set_edit(a, {"contrast": 5})
    p.set_pick(a, {"on": True, "situation": 1, "view": 1, "flags": ["eyes"]})
    p.set_pick(b, {"on": False, "situation": 2, "view": 1, "flags": ["blurry"]})
    p.save()
    q = Project.load(p.path)
    assert q.picked() == [a] and q.edit(a)["contrast"] == 5 and q.to_check() == [a, b]
    q.set_pick(b, {**q.pick(b), "on": True, "by": "you"})
    assert q.picked() == [a, b] and q.to_check() == [a]
    q.set_pick(b, {})
    q.save()
    assert "pick" not in json.loads(q.path.read_text("utf-8"))["photos"].get(b, {})


@raw
def test_measuring_leaves_the_original_alone(tmp_path):
    f = RAWS[0]
    before = hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns
    a = picking.measure_cached(f, Faces(), tmp_path)
    assert a.time and a.sharp > 1 and picking.measure_cached(f, None, tmp_path) == a
    assert (hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns) == before
