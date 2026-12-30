"""Needs no photos, except the tests marked with `raw`: set RAW_DIR to a folder of RAW files for those."""
import hashlib
import json
import os
from pathlib import Path

import kuvappi  # noqa: F401  (sets thread limits before numpy)
import numpy as np
import pytest

from kuvappi import color, denoise, edit, engine, export, files, rawio
from kuvappi.presets import Presets
from kuvappi.project import Project, ProjectError, find_raws

RAWS = sorted(Path(os.environ["RAW_DIR"]).rglob("*.ARW")) if os.environ.get("RAW_DIR") else []
raw = pytest.mark.skipif(not RAWS, reason="RAW_DIR isn't set")
M = np.array([[.5838, -.143, -.0246], [-.3497, 1.1477, .2297], [-.0748, .1885, .5778]])


def info(size=(400, 300)):
    return rawio.Info(color.multipliers(5000, 5, M), M, size, 0)


def scene(h=256, w=256):
    y, x = np.mgrid[:h, :w].astype(np.float32)
    g = 200 + 3000 * x / w + 1500 * ((x // 32 + y // 32) % 2)
    return np.stack([g * .5, g, g, g * .6])


@pytest.mark.parametrize("a,b", [(2.0, 200.0), (15.0, 5000.0)])
def test_noise_is_measured_and_removed(a, b):
    rng = np.random.default_rng(1)
    clean = scene(512, 512)
    noisy = (clean + rng.normal(size=clean.shape) * np.sqrt(a * clean + b)).astype(np.float32)
    ga, gb = denoise.noise_model(noisy, 16000)
    assert np.allclose(ga * 1500 + gb, a * 1500 + b, rtol=.12)
    d = denoise.Denoised(noisy, (2, 1, 1, 1.6), 16000)
    out = d.mix(noisy, 1, 1)
    assert np.std(out - clean) < .4 * np.std(noisy - clean)
    assert abs(np.mean(out - clean)) < .01 * clean.mean()
    assert np.allclose(d.mix(noisy, 0, 0), noisy, atol=a)


@pytest.mark.parametrize("t,tint", [(2500, -20), (3200, 10), (5500, 0), (9000, 40)])
def test_white_balance_round_trip(t, tint):
    gt, gtint = color.temperature(color.multipliers(t, tint, M), M)
    assert abs(gt - t) < t * .01 and abs(gtint - tint) < 1


def grey(**k):
    im = np.empty((300, 400, 3), np.float32)
    i = info()
    im[:] = .1  # neutral in the as-shot light
    return engine.develop(im, i, .7, edit.clean(k)).astype(int).reshape(-1, 3).mean(0)


def test_white_balance_directions():
    r, g, b = grey()
    assert max(r, g, b) - min(r, g, b) <= 1
    r, g, b = grey(temp=8000, tint=5)
    assert r > b + 10  # a higher temperature is warmer
    r, g, b = grey(temp=5000, tint=60)
    assert g < min(r, b) - 3  # a higher tint is more magenta


def test_exposure_shadows_and_highlights_directions():
    base = grey()[1]
    assert grey(exposure=1)[1] > base + 20 > grey(exposure=-1)[1] + 40
    x = np.linspace(.001, 1, 400, dtype=np.float32)
    im = np.repeat(np.repeat(x[None, :, None], 300, 0), 3, 2)
    n, s, h = (engine.develop(im, info(), .7, edit.clean(k)).astype(int)[150, :, 1]
               for k in ({}, {"shadows": 80}, {"highlights": -80}))
    assert s[10] > n[10] + 5 and abs(s[-10] - n[-10]) < 4
    assert h[-40] < n[-40] - 5 and abs(h[10] - n[10]) < 4


def test_black_and_white_has_no_colour():
    im = np.random.default_rng(0).random((300, 400, 3)).astype(np.float32)
    out = engine.develop(im, info(), 0, edit.clean({"saturation": -100})).astype(int)
    assert np.ptp(out, axis=2).max() <= 1


def test_hue_sliders_only_touch_their_colour():
    im = np.full((300, 400, 3), .05, np.float32)
    im[:, :200, 2] = .3   # blue
    im[:, 200:, 0] = .3   # red
    a = engine.develop(im, info(), 1, edit.clean({"sharpening": 0})).astype(int)
    e = [0] * 8
    e[5] = -100
    b = engine.develop(im, info(), 1, edit.clean({"sharpening": 0, "hue_saturation": e})).astype(int)
    assert np.ptp(b[150, 100]) < np.ptp(a[150, 100]) / 2
    assert np.array_equal(a[150, 300], b[150, 300])


@pytest.mark.parametrize("angle", [-15, -3, 7, 15])
def test_straightening_leaves_no_empty_corners(angle):
    im = np.zeros((300, 400, 3), np.float32)
    m = engine._placement((400, 300), edit.clean({"angle": angle}), (400, 300))
    for x, y in ((0, 0), (399, 0), (0, 299), (399, 299)):
        px, py = m @ [x, y, 1]
        assert -1 <= px <= 400 and -1 <= py <= 300
    assert engine.develop(im, info(), 0, edit.clean({"angle": angle})).shape == (300, 400, 3)


def test_region_matches_the_whole():
    rng = np.random.default_rng(0)
    im = np.repeat(np.repeat(rng.random((30, 40, 3)), 10, 0), 10, 1).astype(np.float32) * .5
    e = edit.clean({"shadows": 50, "highlights": -60, "angle": 4, "crop": [.1, .1, .8, .9]})
    whole = engine.develop(im, info(), .5, e)
    part = engine.develop(im, info(), .5, e, region=(60, 50, 100, 80))
    assert np.abs(whole[50:130, 60:160].astype(int) - part).max() <= 2


def test_rotation_of_upright_frames():
    a = np.arange(6).reshape(2, 3)
    assert rawio.upright(a, 6).tolist() == [[3, 0], [4, 1], [5, 2]]   # quarter turn clockwise
    assert rawio.upright(a, 5).tolist() == [[2, 5], [1, 4], [0, 3]]


def test_edits_survive_nonsense():
    e = edit.clean({"exposure": "x", "contrast": 900, "curve": [1], "crop": [.5, .5, .5, .5], "temp": 5000,
                    "hue": [None] * 8, "other": 1, "shadows": float("nan")})
    assert e == {**edit.new(), "contrast": 100}


def test_look_leaves_the_photo_settings_alone():
    e = edit.clean({"exposure": 1.5, "temp": 4000, "tint": 3, "angle": 2, "contrast": 5})
    out = edit.with_look(e, {"contrast": 30, "exposure": -4})
    assert out["contrast"] == 30 and all(out[k] == e[k] for k in edit.PHOTO_DEFAULTS)


@pytest.fixture
def card(tmp_path):
    d = tmp_path / "card" / "DCIM" / "100MSDCF"
    d.mkdir(parents=True)
    for n in ("DSC1.ARW", "DSC2.arw", "DSC1.JPG", ".hidden.ARW"):
        (d / n).write_bytes(b"x")
    return tmp_path / "card"


def test_project_saves_resumes_and_recovers(card, tmp_path):
    p = Project.create(tmp_path / "Pictures", "Äiti 60 v", card)
    k = p.files[0]
    assert p.files == ["DCIM/100MSDCF/DSC1.ARW", "DCIM/100MSDCF/DSC2.arw"]
    p.set_edit(k, edit.clean({"contrast": 12}))
    p.save()
    d = json.loads(p.path.read_text("utf-8"))
    d["picks"] = [1]  # from a later version
    p.path.write_text(json.dumps(d), "utf-8")
    q = Project.load(p.path)
    assert q.edit(k)["contrast"] == 12 and q.is_edited(k)
    q.set_edit(k, edit.clean({"contrast": 20}))
    q.save()
    assert json.loads(q.path.read_text("utf-8"))["picks"] == [1]
    q.path.write_text("{ broken", "utf-8")
    r = Project.load(p.path)
    assert r.recovered and r.edit(k)["contrast"] == 12
    r.set_edit(k, edit.clean({"contrast": 13}))
    r.save()
    assert Project.load(p.path).edit(k)["contrast"] == 13
    with pytest.raises(ProjectError):
        Project.create(tmp_path / "Pictures", "Äiti 60 v", card)


def test_project_finds_moved_photos(card, tmp_path):
    p = Project.create(tmp_path / "P", "a", card)
    p.set_edit(p.files[0], edit.clean({"contrast": 1}))
    p.save()
    card.rename(tmp_path / "elsewhere")
    q = Project.load(p.path)
    assert not q.files and q.missing == 1
    with pytest.raises(ProjectError):
        q.relocate(tmp_path / "P")
    q.relocate(tmp_path / "elsewhere")
    assert len(q.files) == 2 and q.missing == 0


def test_nothing_is_overwritten(tmp_path):
    a = files.write_new(tmp_path, "a", ".jpg", b"1")
    b = files.write_new(tmp_path, "a", ".jpg", b"2")
    assert (a.name, b.name, a.read_bytes()) == ("a.jpg", "a_2.jpg", b"1")
    assert sorted(x.name for x in tmp_path.iterdir()) == ["a.jpg", "a_2.jpg"]


def test_numbers_continue_and_nothing_is_replaced(tmp_path):
    def write():
        return files.write_numbered(tmp_path, "Tori (1)", ".jpg", b"new").name
    assert [write(), write()] == ["Tori (1)_1.jpg", "Tori (1)_2.jpg"]
    for other in ("Tori (1)_9.JPG", "Tori (1)_20260613.jpg", "Tori (1)_ilta_40.jpg", "Tori_50.jpg"):
        (tmp_path / other).write_bytes(b"old")
    (tmp_path / "Tori (1)_1.jpg").unlink()
    assert [write(), write()] == ["Tori (1)_10.jpg", "Tori (1)_11.jpg"]
    assert (tmp_path / "Tori (1)_9.JPG").read_bytes() == b"old"


def test_exports_stay_out_of_the_originals_folder(tmp_path):
    export.check_folder(tmp_path / "out", tmp_path / "card")
    export.check_folder(tmp_path / "card/Event/JPEG", tmp_path / "card", tmp_path / "card/Event")
    with pytest.raises(export.ExportError):
        export.check_folder(tmp_path / "card/x", tmp_path / "card", tmp_path / "Event")


@pytest.mark.parametrize("name,ok", [("Häät 2026", True), ("", False), ("a/b", False), ("..", False),
                                     ("con", False), ("x.", False)])
def test_event_names(name, ok):
    assert (files.name_problem(name) is None) == ok


def test_presets(tmp_path):
    p = Presets(tmp_path / "looks")
    p.save("Tori / kesä", edit.clean({"contrast": 7, "exposure": 3}))
    p.save("Tori / kesä", edit.clean({"contrast": 8}))
    (tmp_path / "looks" / "bad.look").write_text("?")
    q = Presets(tmp_path / "looks")
    assert list(q.own) == ["Tori / kesä"] and q.look("Tori / kesä")["contrast"] == 8
    assert "exposure" not in q.look("Tori / kesä")
    with pytest.raises(ValueError):
        q.save("Soft", edit.new())


@raw
def test_preview_matches_export_and_original_is_untouched(tmp_path):
    import cv2
    f = RAWS[-1]
    before = hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns
    e = edit.clean({"shadows": 40, "highlights": -40, "sharpening": 0, "angle": 1, "crop": [.1, .1, .9, .9]})
    p = rawio.Photo(f)
    ev = export.base_exposure(p)
    p.denoise()
    small = engine.develop(p.proxy(.5, 1), p.info, ev, e, (900, 602))
    out = export.export(f, e, ev, tmp_path / "out", f.parent, "Tori")
    big = cv2.imread(str(out))[..., ::-1]
    assert big.shape[1::-1] == engine.frame_size(p.info.size, e)
    a, b = (cv2.resize(x, (90, 60), interpolation=cv2.INTER_AREA).astype(int) for x in (small, big))
    assert np.abs(a - b).mean() < 1.5
    assert export.export(f, e, ev, tmp_path / "out", f.parent, "Tori").name == "Tori_2.jpg"
    assert (hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns) == before
    assert find_raws(f.parent)


def event(folder, **changed):
    (folder / "card").mkdir(exist_ok=True)
    (folder / "card/A.ARW").write_bytes(b"raw")
    d = {"format": 1, "name": "a", "source": str(folder / "card"), "photos": {}} | changed
    path = folder / "Market.photoevent"
    path.write_text(json.dumps(d))
    return path


@pytest.mark.parametrize("name", ["../elsewhere/x", "/tmp/x", "a/b", "..", "", "a\\b", "x\n"])
def test_event_name_from_a_file_cant_lead_elsewhere(tmp_path, name):
    p = Project.load(event(tmp_path, name=name))
    assert p.name == "Market"
    with pytest.raises(ValueError):
        files.write_numbered(tmp_path, "../x", ".jpg", b"")


@pytest.mark.parametrize("photos", [[], {"A.ARW": 5}, {"A.ARW": {"edit": 7}}, {"A.ARW": {"edit": None}}])
def test_damaged_event_gives_a_message(tmp_path, photos):
    with pytest.raises(ProjectError, match="can't be read"):
        Project.load(event(tmp_path, photos=photos))


def test_strange_event_files_do_no_harm(tmp_path):
    p = Project.load(event(tmp_path, photos={"A.ARW": {"pick": {"on": True, "flags": 5}}}))
    assert p.pick("A.ARW") == {}
    path = event(tmp_path)
    path.write_text("[" * 200000)
    with pytest.raises(ProjectError):
        Project.load(path)
