"""Which versions the app accepts as updates: only those signed with the owner's key.

`release.json` on the main branch names one version, the commit it is in and a checksum of all its files, and carries
a signature of those. The private key is never on GitHub, so a change made there alone doesn't reach anyone.
tools/sign.py makes the signature with OpenSSH's own ssh-keygen; here it is only checked.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
from dataclasses import dataclass
from pathlib import Path

FILE = "release.json"
NAMESPACE = "kuvappi-release"  # so that the key's signatures for anything else aren't accepted here
# Public keys, as in an OpenSSH .pub file but without the comment. To change the key, add the new one, sign that
# version with the old one, and remove the old one in a later version.
KEYS: tuple[str, ...] = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJFAziMbcpG7LsiFBOYZameqPmM/U4FApAAtKPzJMgpH",
)


class BadRelease(ValueError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    commit: str
    files: str  # what digest() gives for the version's files

    def message(self) -> bytes:
        """What is signed."""
        return f"kuvappi {self.version}\ncommit {self.commit}\nfiles {self.files}\n".encode()


def digest(folder) -> str:
    """One checksum for the names and contents of all files in `folder`, apart from release.json itself."""
    folder, lines = Path(folder), []
    for p in folder.rglob("*"):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise BadRelease(f"{p.name} isn't an ordinary file.")
        name = p.relative_to(folder).as_posix()
        if "\n" in name:
            raise BadRelease("A file has a line break in its name.")
        if p.is_file() and name != FILE:
            lines.append(f"{name}\n{hashlib.sha256(p.read_bytes()).hexdigest()}\n")
    return hashlib.sha256("".join(sorted(lines)).encode()).hexdigest()


def read(text: str | bytes, keys: tuple[str, ...] | None = None) -> Release:
    """The release that `text` describes. Raises BadRelease unless it's signed with one of the keys."""
    try:
        d = json.loads(text)
        r = Release(d["version"], d["commit"], d["files"])
        signature = base64.b64decode(d["signature"], validate=True)
        ok = (re.fullmatch(r"\d+(\.\d+)*", r.version, re.ASCII) and re.fullmatch(r"[0-9a-f]{40}", r.commit)
              and re.fullmatch(r"[0-9a-f]{64}", r.files))
    except (ValueError, KeyError, TypeError, RecursionError) as e:
        raise BadRelease("The release information can't be read.") from e
    if not ok:
        raise BadRelease("The release information can't be read.")
    _verify(signature, r.message(), KEYS if keys is None else keys)
    return r


def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _strings(data: bytes, n: int) -> list[bytes]:
    """`data` as exactly `n` strings, each with its length in front."""
    out = []
    for _ in range(n):
        if len(data) < 4:
            raise BadRelease("The signature is damaged.")
        size = struct.unpack(">I", data[:4])[0]
        if len(data) < 4 + size:
            raise BadRelease("The signature is damaged.")
        out.append(data[4:4 + size])
        data = data[4 + size:]
    if data:
        raise BadRelease("The signature is damaged.")
    return out


def _verify(signature: bytes, message: bytes, keys) -> None:
    """Check a signature by `ssh-keygen -Y sign`. The format is in OpenSSH's PROTOCOL.sshsig."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if signature[:10] != b"SSHSIG\0\0\0\1":
        raise BadRelease("The signature is damaged.")
    key, namespace, reserved, hash_name, value = _strings(signature[10:], 5)
    if key not in [base64.b64decode(k.split()[1]) for k in keys]:
        raise BadRelease("It isn't signed with Kuvappi's key.")
    if namespace != NAMESPACE.encode() or hash_name not in (b"sha256", b"sha512"):
        raise BadRelease("The signature isn't meant for this.")
    kind, public = _strings(key, 2)
    value_kind, value = _strings(value, 2)
    if kind != b"ssh-ed25519" or value_kind != kind:
        raise BadRelease("The signature is of an unknown kind.")
    signed = b"SSHSIG" + b"".join(map(_string, (namespace, reserved, hash_name,
                                                hashlib.new(hash_name.decode(), message).digest())))
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(value, signed)
    except (InvalidSignature, ValueError) as e:
        raise BadRelease("The signature doesn't match.") from e
