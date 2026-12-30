#!/usr/bin/env python3
"""For Kuvappi's owner: make the signing key, and sign a version so that the app accepts it as an update.

    python3 tools/sign.py --new-key     once, on your own computer
    python3 tools/sign.py COMMIT        for each version

Needs only Python and OpenSSH. The private key and its passphrase never leave the computer. What this prints is
public and safe to share.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kuvappi import release, update  # noqa: E402


def new_key(key: Path) -> None:
    if key.exists():
        sys.exit(f"{key} exists already. It's kept as it is.\nIts public part is:\n\n{public(key)}")
    key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    print("Choose a passphrase when asked. Without one, anyone who copies the key file can sign updates.\n")
    subprocess.run(["ssh-keygen", "-t", "ed25519", "-C", "kuvappi-release", "-f", str(key)], check=True)
    print(f"\nKeep a copy of {key} somewhere safe, such as a USB stick. Never share it.\n"
          f"The public part, which is safe to share, is:\n\n{public(key)}")


def public(key: Path) -> str:
    return " ".join(key.with_name(key.name + ".pub").read_text().split()[:2])


def signature(key: Path, message: bytes) -> str:
    # Without this it asks for the passphrase in a window, which not every desktop has, instead of in the terminal.
    env = {**os.environ, "SSH_ASKPASS_REQUIRE": "never"}
    p = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", release.NAMESPACE],
                       input=message, stdout=subprocess.PIPE, check=True, env=env)
    return "".join(line for line in p.stdout.decode().splitlines() if not line.startswith("-----"))


def describe(folder: Path, commit: str) -> release.Release:
    version = update.read_version((folder / "kuvappi/__init__.py").read_text("utf-8"))
    return release.Release(version, commit, release.digest(folder))


def sign(key: Path, commit: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        sys.exit("Give the commit's full number, 40 characters.")
    if not key.exists():
        sys.exit(f"There is no key in {key}. Make one with --new-key.")
    with tempfile.TemporaryDirectory(prefix="kuvappi-sign-") as tmp:
        archive, folder = Path(tmp, "source.tar.gz"), Path(tmp, "source")
        try:
            with urllib.request.urlopen(update.SOURCE_URL.format(commit=commit), timeout=60) as r:
                archive.write_bytes(r.read())
        except urllib.error.URLError as e:
            sys.exit(f"The version couldn't be downloaded from GitHub: {e}")
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")
        source, = folder.iterdir()
        r = describe(source, commit)
    print(f"Version {r.version}\nChanges https://github.com/{update.REPO}/compare/main...{commit}\n"
          f"Files   {r.files}\n\nEveryone who uses Kuvappi will be offered this version.")
    if input("Type yes to sign it: ").strip().lower() != "yes":
        sys.exit("Nothing was signed.")
    out = {"version": r.version, "commit": r.commit, "files": r.files, "signature": signature(key, r.message())}
    print(f"\nThis goes into {release.FILE}:\n\n{json.dumps(out)}")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("commit", nargs="?")
    a.add_argument("--new-key", action="store_true")
    a.add_argument("--key", type=Path, default=Path.home() / ".ssh/kuvappi-release")
    o = a.parse_args()
    try:
        if o.new_key:
            new_key(o.key)
        elif o.commit:
            sign(o.key, o.commit)
        else:
            a.print_help()
    except FileNotFoundError as e:
        sys.exit(f"{e.filename or 'ssh-keygen'} is missing. Is OpenSSH installed?")
    except subprocess.CalledProcessError:
        sys.exit("ssh-keygen didn't finish, so nothing was made.")
