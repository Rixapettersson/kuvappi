import ctypes

import pytest

from kuvappi import windowcheck


@pytest.mark.parametrize("missing,env,expected", [
    ((), {}, ""),
    (("libqxcb.so",), {}, "libqxcb.so"),
    (("libqxcb.so",), {"WAYLAND_DISPLAY": "wayland-0"}, ""),  # the desktop doesn't need the X11 libraries
    (("libqwayland.so",), {"WAYLAND_DISPLAY": "wayland-0"}, ""),  # Qt falls back to X11
    (("libqwayland.so", "libqxcb.so"), {"WAYLAND_DISPLAY": "wayland-0"}, "libqwayland.so"),
])
def test_what_keeps_a_window_from_opening(monkeypatch, missing, env, expected):
    def load(path):
        if path.endswith(missing):
            raise OSError(path.rsplit("/", 1)[-1])
    monkeypatch.setattr(ctypes, "CDLL", load)
    assert windowcheck.problem(env) == expected
