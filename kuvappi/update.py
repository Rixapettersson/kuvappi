"""Updates from the app's own GitHub repository.

The repository is public, so no account or sign-in is needed. Only a version signed by the app's owner is accepted
(see release.py), and it is fetched by its commit, so what is on the main branch meanwhile doesn't matter.
install.sh builds the new version beside the old one and switches at the very
end, so an update that fails or is interrupted changes nothing.
"""
from __future__ import annotations

import http.client
import io
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, release

REPO = "Rixapettersson/kuvappi"
RELEASE_URL = f"https://raw.githubusercontent.com/{REPO}/main/{release.FILE}"
SOURCE_URL = f"https://codeload.github.com/{REPO}/tar.gz/{{commit}}"
LIMIT = 200 << 20  # bytes; far more than a version of the app needs
HOME = Path.home() / ".local/opt/kuvappi"  # the same place as in install.sh
LAUNCHER = HOME / "kuvappi"


class UpdateError(Exception):
    def __init__(self, text, details=""):
        super().__init__(text)
        self.details = details


class NotPublished(UpdateError):
    pass


class Offline(UpdateError):
    pass


class Stopped(UpdateError):
    pass


def number(version: str) -> tuple[int, ...]:
    parts = [int(p) for p in version.split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def read_version(text: str) -> str:
    m = re.search(r'^__version__ = "(\d+(?:\.\d+)*)"', text, re.M)
    if not m:
        raise UpdateError("The version can't be read.")
    return m[1]


def installed() -> bool:
    """False when the app runs straight from its source code, which must not be updated this way."""
    return Path(__file__).resolve().is_relative_to(HOME.resolve())


class Updater:
    """One check or installation at a time. The calls block, so they belong in a thread."""

    def __init__(self, current: str = __version__):
        self.current = current
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._stopped = False

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._end()

    def _end(self):
        if self._process and self._process.poll() is None:
            try:
                os.killpg(self._process.pid, signal.SIGTERM)  # also what the program itself started
            except ProcessLookupError:
                pass

    def _run(self, args, env) -> tuple[int, str]:
        with self._lock:
            if self._stopped:
                raise Stopped("Stopped.")
            self._process = p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                 stderr=subprocess.STDOUT, env={**os.environ, **env},
                                                 start_new_session=True)
        out, _ = p.communicate()
        if self._stopped:
            raise Stopped("Stopped.")
        return p.returncode, out.decode(errors="replace")

    def _get(self, url, file=None) -> bytes:
        """Download into memory, or into `file`. No account is needed, and nothing about the user is sent."""
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "kuvappi"}),
                                        timeout=30) as r:
                out, size = file or io.BytesIO(), 0
                while block := r.read(1 << 16):
                    if self._stopped:
                        raise Stopped("Stopped.")
                    size += len(block)
                    if size > LIMIT:
                        raise UpdateError("The download is too big to be Kuvappi.")
                    out.write(block)
                return b"" if file else out.getvalue()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotPublished("The app's page on GitHub isn't public.") from e
            raise UpdateError("GitHub refused the request.", str(e)) from e
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
            raise Offline("GitHub can't be reached.", str(e)) from e

    def check(self) -> str | None:
        """The version on GitHub if it's newer than this one."""
        version = self._release().version
        return version if number(version) > number(self.current) else None

    def _release(self) -> release.Release:
        try:
            return release.read(self._get(RELEASE_URL))
        except release.BadRelease as e:
            raise UpdateError("The update on GitHub isn't signed by Kuvappi's owner, so it wasn't used.", str(e)) from e

    def install(self) -> str:
        """Install the newest version and return its number."""
        wanted = self._release()
        if number(wanted.version) <= number(self.current):
            raise UpdateError("The version on GitHub isn't newer than this one.", wanted.version)
        with tempfile.TemporaryDirectory(prefix="kuvappi-update-") as tmp:
            archive, folder = Path(tmp, "source.tar.gz"), Path(tmp, "source")
            with open(archive, "wb") as f:
                self._get(SOURCE_URL.format(commit=wanted.commit), f)
            try:
                with tarfile.open(archive) as t:
                    t.extractall(folder, filter="data")
                source, = folder.iterdir()
                same = release.digest(source) == wanted.files
                found = read_version((source / "kuvappi/__init__.py").read_text("utf-8")) if same else ""
            except (OSError, EOFError, ValueError, tarfile.TarError) as e:
                raise UpdateError("The download was damaged.", str(e)) from e
            if found != wanted.version:
                raise UpdateError("The download isn't the version that was signed, so it wasn't installed.", found)
            # The version that is running stays on the disk until the next update.
            keep = f"{Path(__file__).resolve().parent.parent.name} {Path(sys.prefix).name}"
            code, out = self._run(["bash", str(source / "install.sh")], {"KUVAPPI_KEEP": keep})
            if code:
                raise UpdateError("The new version couldn't be installed.", out.strip()[-3000:])
            return found
