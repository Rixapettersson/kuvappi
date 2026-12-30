import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from kuvappi import release, update
from kuvappi.project import Project
from kuvappi.ui import window as window_module
from kuvappi.ui.window import Window
from kuvappi.update import NotPublished, Offline, Stopped, UpdateError, Updater

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
import sign  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="OpenSSH is needed to sign test versions")
COMMIT = "0123456789abcdef" * 2 + "01234567"


class Site:
    """Stands in for GitHub: signed release information, and an archive whose installer runs `install`."""

    def __init__(self, folder, url, key):
        self.folder, self.url, self.key = folder, url, key

    def publish(self, version, install="exit 0", inside=None, **changed):
        """`changed` replaces parts of the release information after it was signed."""
        source = self.folder.parent / f"repo-{version}"
        (source / "kuvappi").mkdir(parents=True)
        (source / "kuvappi/__init__.py").write_text(f'__version__ = "{inside or version}"\n')
        (source / "install.sh").write_text(install)
        with tarfile.open(self.folder / "source", "w:gz") as t:
            t.add(source, source.name)
        r = release.Release(version, COMMIT, release.digest(source))
        d = {"version": version, "commit": r.commit, "files": r.files, "signature": sign.signature(self.key, r.message())}
        (self.folder / release.FILE).write_text(json.dumps(d | changed))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def make_key(path):
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(path)], check=True)
    return path


@pytest.fixture
def github(tmp_path, monkeypatch):
    folder = tmp_path / "site"
    folder.mkdir()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    key = make_key(tmp_path / "key")
    site = Site(folder, f"http://127.0.0.1:{server.server_port}", key)
    monkeypatch.setattr(release, "KEYS", (sign.public(key),))
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(update, "RELEASE_URL", f"{site.url}/{release.FILE}")
    monkeypatch.setattr(update, "SOURCE_URL", site.url + "/source?{commit}")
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
    (github.folder / release.FILE).write_text("something else")
    with pytest.raises(UpdateError, match="isn't signed"):
        Updater("0.1").check()
    monkeypatch.setattr(update, "RELEASE_URL", "http://127.0.0.1:9/x")
    with pytest.raises(Offline):
        Updater("0.1").check()


def test_install_runs_the_installer_of_that_version(github, tmp_path):
    github.publish("0.5.0", f'cat "$(dirname "$0")/kuvappi/__init__.py" > {tmp_path}/ran')
    assert Updater("0.4.0").install() == "0.5.0"
    assert "0.5.0" in (tmp_path / "ran").read_text()


def test_install_problems(github, tmp_path):
    github.publish("0.5.0", "echo no space left; exit 1")
    with pytest.raises(UpdateError) as e:
        Updater("0.4.0").install()
    assert "no space left" in e.value.details
    github.publish("0.6.0", f"touch {tmp_path}/ran", inside="0.4.0")
    with pytest.raises(UpdateError, match="isn't the version that was signed"):
        Updater("0.4.0").install()
    archive = github.folder / "source"
    archive.write_bytes(archive.read_bytes()[:60])
    with pytest.raises(UpdateError, match="damaged"):
        Updater("0.4.0").install()
    assert not (tmp_path / "ran").exists()


def test_only_the_owners_versions_are_installed(github, tmp_path, monkeypatch):
    ran = tmp_path / "ran"

    def refused(match):
        with pytest.raises(UpdateError, match=match):
            Updater("0.4.0").install()
        assert not ran.exists()
    # Someone who can change everything on GitHub, but doesn't have the key.
    github.publish("0.5.0", f"touch {ran}")
    honest = json.loads((github.folder / release.FILE).read_text())
    github.publish("0.6.0", f"touch {ran}", signature=honest["signature"])
    refused("isn't signed")
    github.key = make_key(tmp_path / "other")
    github.publish("0.7.0", f"touch {ran}")
    refused("isn't signed")
    (github.folder / release.FILE).write_text(json.dumps(honest))  # the signed information, but other files
    refused("isn't the version that was signed")
    (github.folder / release.FILE).write_text(json.dumps(honest | {"version": "9.0"}))
    refused("isn't signed")
    with pytest.raises(UpdateError, match="isn't newer"):  # an old version, properly signed
        (github.folder / release.FILE).write_text(json.dumps(honest))
        Updater("0.5.0").install()
    monkeypatch.setattr(release, "KEYS", ())
    refused("isn't signed")


def test_a_signature_made_for_something_else_is_refused(tmp_path, monkeypatch):
    key = make_key(tmp_path / "key")
    r = release.Release("1.0", COMMIT, "0" * 64)
    d = {"version": r.version, "commit": r.commit, "files": r.files}
    good = json.dumps(d | {"signature": sign.signature(key, r.message())})
    keys = (sign.public(key),)
    assert release.read(good, keys) == r
    monkeypatch.setattr(release, "NAMESPACE", "git")
    other = json.dumps(d | {"signature": sign.signature(key, r.message())})
    monkeypatch.undo()
    with pytest.raises(release.BadRelease, match="isn't meant"):
        release.read(other, keys)
    text = json.loads(good)["signature"]
    for i in range(0, len(text), 7):  # damaged anywhere, it's refused and never causes another error
        with pytest.raises(release.BadRelease):
            release.read(json.dumps(d | {"signature": text[:i]}), keys)
        with pytest.raises(release.BadRelease):
            release.read(json.dumps(d | {"signature": text[:i] + ("A" if text[i] != "A" else "B") + text[i + 1:]}), keys)


def test_checksum_covers_names_contents_and_nothing_hidden(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a/b").write_text("x")
    seen = {release.digest(tmp_path)}
    (tmp_path / release.FILE).write_text("not counted")
    assert release.digest(tmp_path) in seen
    (tmp_path / "a/b").write_text("y")
    seen.add(release.digest(tmp_path))
    (tmp_path / "a/b").rename(tmp_path / "a/c")
    seen.add(release.digest(tmp_path))
    (tmp_path / ".extra").write_text("")
    seen.add(release.digest(tmp_path))
    assert len(seen) == 4
    (tmp_path / "link").symlink_to("a/c")
    with pytest.raises(release.BadRelease):
        release.digest(tmp_path)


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


def test_the_apps_own_key_is_there():
    """Without it a published version could never be updated again."""
    assert release.KEYS and all(k.startswith("ssh-ed25519 ") and len(k.split()) == 2 for k in release.KEYS)
