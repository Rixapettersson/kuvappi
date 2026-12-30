import subprocess
import sys
from pathlib import Path

from kuvappi import oldname
from kuvappi.update import number, read_version

ROOT = Path(__file__).parent.parent


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_looks_settings_and_cache_carry_over(tmp_path):
    data, cache, config = (tmp_path / n for n in ("data", "cache", "config"))
    write(data / "photo-app/looks/Mine.json", "mine")
    write(data / "photo-app/looks/Both.json", "old")
    write(data / "kuvappi/looks/Both.json", "new")
    write(cache / "photo-app/thumbs/a.jpg", "a")
    write(config / "photo-app/photo-app.conf", "recent")
    for _ in range(2):  # the second start has nothing left to do
        oldname.carry_over(data, cache, config)
    assert (data / "kuvappi/looks/Mine.json").read_text() == "mine"
    assert (data / "kuvappi/looks/Both.json").read_text() == "new"
    assert (data / "photo-app/looks/Both.json").read_text() == "old"  # nothing is lost
    assert (cache / "kuvappi/thumbs/a.jpg").exists() and not (cache / "photo-app").exists()
    assert (config / "kuvappi/kuvappi.conf").read_text() == "recent" and not (config / "photo-app").exists()


def test_old_program_goes_when_it_is_closed(tmp_path):
    home = tmp_path / "photo-app"
    assert not oldname.remove_old_program(home)
    write(home / "photo-app", "")
    p = subprocess.Popen([sys.executable, "-c", "input()", f"{home}/env/bin/python"], stdin=subprocess.PIPE)
    try:
        assert not oldname.remove_old_program(home) and home.exists()
    finally:
        p.communicate(b"\n")
    assert oldname.remove_old_program(home) and not home.exists()


def test_versions_before_the_renaming_find_an_update():
    stub = read_version((ROOT / "photoapp/__init__.py").read_text())
    assert number("0.5.1") < number(stub) <= number(read_version((ROOT / "kuvappi/__init__.py").read_text()))
