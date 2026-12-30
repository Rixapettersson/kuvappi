import functools
import http.server
import os
import tarfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from photoapp import update
from photoapp.project import Project
from photoapp.ui import window as window_module
from photoapp.ui.window import Window
from photoapp.update import NotPublished, Offline, Stopped, UpdateError, Updater


class Site:
    """Stands in for GitHub: a version file and an archive whose installer runs `install`."""

    def __init__(self, folder, url):
        self.folder, self.url = folder, url

    def publish(self, version, install="exit 0", inside=None):
        source = self.folder.parent / f"repo-{version}"
        (source / "photoapp").mkdir(parents=True)
        (source / "photoapp/__init__.py").write_text(f'__version__ = "{inside or version}"\n')
        (source / "install.sh").write_text(install)
        with tarfile.open(self.folder / "source", "w:gz") as t:
            t.add(source, source.name)
        (self.folder / "version").write_text(f'__version__ = "{version}"\n')


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@pytest.fixture
def github(tmp_path, monkeypatch):
    folder = tmp_path / "site"
    folder.mkdir()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = Site(folder, f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(update, "VERSION_URL", site.url + "/version")
    monkeypatch.setattr(update, "SOURCE_URL", site.url + "/source")
    yield site
    server.shutdown()
    server.server_close()


def test_only_a_newer_version_is_an_update(github):
    github.publish("0.10.0")
    assert Updater("0.9.3").check() == "0.10.0"
    assert Updater("0.10").check() is None
    assert Updater("1.0.0").check() is None


def test_why_a_check_fails(github, monkeypatch):
    with pytest.raises(NotPublished):
        Updater("0.1").check()
    (github.folder / "version").write_text("something else")
    with pytest.raises(UpdateError, match="can't be read"):
        Updater("0.1").check()
    monkeypatch.setattr(update, "VERSION_URL", "http://127.0.0.1:9/version")
    with pytest.raises(Offline):
        Updater("0.1").check()


def test_install_runs_the_installer_of_that_version(github, tmp_path):
    github.publish("0.5.0", f'cat "$(dirname "$0")/photoapp/__init__.py" > {tmp_path}/ran')
    assert Updater("0.4.0").install() == "0.5.0"
    assert "0.5.0" in (tmp_path / "ran").read_text()


def test_install_problems(github, tmp_path):
    github.publish("0.5.0", "echo no space left; exit 1")
    with pytest.raises(UpdateError) as e:
        Updater("0.4.0").install()
    assert "no space left" in e.value.details
    github.publish("0.6.0", f"touch {tmp_path}/ran", inside="0.4.0")
    with pytest.raises(UpdateError, match="isn't newer"):
        Updater("0.4.0").install()
    archive = github.folder / "source"
    archive.write_bytes(archive.read_bytes()[:60])
    with pytest.raises(UpdateError, match="damaged"):
        Updater("0.4.0").install()
    assert not (tmp_path / "ran").exists()


def test_stop_ends_the_installer_and_what_it_started(github, tmp_path):
    github.publish("0.5.0", f"touch {tmp_path}/started; (sleep 2; touch {tmp_path}/late) & wait")
    u, seen = Updater("0.4.0"), []

    def run():
        try:
            u.install()
        except Stopped as e:
            seen.append(e)
    t = threading.Thread(target=run)
    t.start()
    while not (tmp_path / "started").exists():
        time.sleep(.01)
    u.stop()
    t.join(1.5)
    assert seen and not t.is_alive()
    time.sleep(2.2)
    assert not (tmp_path / "late").exists()


# -- the button ---------------------------------------------------------------------

def wait(until):
    end = time.monotonic() + 10
    while not until():
        assert time.monotonic() < end
        QApplication.processEvents()
        time.sleep(.005)


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    w = Window(tmp_path / "data", tmp_path / "cache", QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat),
               tmp_path / "events", Updater("0.4.0"))
    w.show()
    app.processEvents()
    yield w
    w.close()


def test_button_updates_and_restarts_with_the_event_open(window, github, tmp_path, monkeypatch):
    w, u = window, window.updates
    github.publish("0.5.0")
    card = tmp_path / "card"
    card.mkdir()
    (card / "A.ARW").write_bytes(b"x")
    w._use(Project.create(tmp_path / "events", "Test", card))
    assert not u.action.isVisible()
    u.begin()
    wait(lambda: u.state == "available")
    assert u.action.isVisible() and u.action.text() == "Update"
    u.action.trigger()
    assert u.state == "installing" and not u.action.isEnabled()
    wait(lambda: u.state == "ready")
    started = []
    monkeypatch.setattr(window_module.QProcess, "startDetached", lambda *a: started.append(a) or (True, 1))
    w.apply_look("Vivid")  # an edit that isn't on the disk yet
    path = w.project.path
    u.action.trigger()
    assert started == [(str(update.LAUNCHER), [str(path)])] and not w.isVisible()
    assert Project.load(path).is_edited("A.ARW")


def test_failed_update_can_be_tried_again(window, github):
    u = window.updates
    github.publish("0.5.0", "echo broken; exit 1")
    u.check()
    wait(lambda: u.state == "available")
    u.press()
    wait(lambda: u.state == "available")
    box = window.findChild(QMessageBox)
    assert "still have version 0.4.0" in box.informativeText() and "broken" in box.detailedText()
    box.close()


def test_start_page_says_when_nothing_is_published(window, github):
    u = window.updates
    u.check()
    wait(lambda: u.state == "unpublished")
    assert not u.action.isVisible() and "aren't published" in u.text.text()


def test_no_button_when_run_from_source(tmp_path):
    QApplication.instance() or QApplication([])
    assert not update.installed()
    w = Window(tmp_path / "d", tmp_path / "c", QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat), tmp_path)
    assert w.updates is None
    w.close()
