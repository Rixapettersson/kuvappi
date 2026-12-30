"""Carries the camera's shooting details over to the exported JPEG."""
from __future__ import annotations

import struct
from datetime import datetime

_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}
_IFD0 = {0x010F, 0x0110, 0x0132, 0x013B, 0x8298}
_EXIF = {0x829A, 0x829D, 0x8822, 0x8827, 0x8830, 0x8832, 0x9003, 0x9004, 0x9010, 0x9011, 0x9012,
         0x9201, 0x9202, 0x9203, 0x9204, 0x9205, 0x9207, 0x9208, 0x9209, 0x920A, 0x9291, 0x9292,
         0xA402, 0xA403, 0xA405, 0xA406, 0xA432, 0xA433, 0xA434}
_MAX = 4096


def _read_ifd(f, e, offset):
    f.seek(offset)
    n = struct.unpack(e + "H", f.read(2))[0]
    if n > 500:
        raise ValueError("not an IFD")
    raw = f.read(12 * n)
    for i in range(n):
        tag, typ, count = struct.unpack(e + "HHI", raw[12 * i:12 * i + 8])
        size = _SIZES.get(typ, 0) * count
        if 0 < size <= _MAX:
            yield tag, typ, count, size, raw[12 * i + 8:12 * i + 12]


def _swap(data, typ, e):
    """Bring a value to little-endian."""
    w = {3: 2, 4: 4, 5: 4, 9: 4, 10: 4}.get(typ, 1)
    if e == "<" or w == 1:
        return data
    return b"".join(data[i:i + w][::-1] for i in range(0, len(data), w))


def read(path) -> tuple[dict, dict]:
    """(IFD0 tags, Exif tags) as {tag: (type, count, little-endian bytes)}."""
    zero, exif = {}, {}
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            e = {b"II": "<", b"MM": ">"}.get(head[:2])
            if e is None:
                return zero, exif
            pointer = None

            def collect(offset, wanted, into):
                nonlocal pointer
                for tag, typ, count, size, inline in list(_read_ifd(f, e, offset)):
                    if tag == 0x8769:
                        pointer = struct.unpack(e + "I", inline)[0]
                    elif tag in wanted:
                        if size > 4:
                            f.seek(struct.unpack(e + "I", inline)[0])
                            data = f.read(size)
                        else:
                            data = inline[:size]
                        if len(data) == size:
                            into[tag] = typ, count, _swap(data, typ, e)
            collect(struct.unpack(e + "I", head[4:8])[0], _IFD0, zero)
            if pointer:
                collect(pointer, _EXIF, exif)
    except (OSError, ValueError, struct.error):
        pass
    return zero, exif


def taken(path) -> float | None:
    """When the photo was taken by the camera's clock, in seconds, or None."""
    _, tags = read(path)
    try:
        t = datetime.strptime(tags[0x9003][2][:19].decode("ascii"), "%Y:%m:%d %H:%M:%S")
        part = tags[0x9291][2].split(b"\0")[0].decode("ascii").strip() if 0x9291 in tags else ""
        return (t - datetime(1970, 1, 1)).total_seconds() + (float("0." + part) if part.isdigit() else 0)
    except (KeyError, ValueError):
        return None


def _pack_ifd(tags, start):
    body, extra = b"", b""
    data_at = start + 2 + 12 * len(tags) + 4
    for tag in sorted(tags):
        typ, count, data = tags[tag]
        if len(data) > 4:
            value = struct.pack("<I", data_at + len(extra))
            extra += data + b"\0" * (len(data) % 2)
        else:
            value = data.ljust(4, b"\0")
        body += struct.pack("<HHI", tag, typ, count) + value
    return struct.pack("<H", len(tags)) + body + b"\0\0\0\0" + extra


def segment(path, size, software: str) -> bytes:
    """A JPEG APP1 segment for a finished picture of `size`."""
    zero, exif = read(path)
    zero[0x0112] = 3, 1, struct.pack("<H", 1)  # already upright
    s = software.encode("ascii", "replace") + b"\0"
    zero[0x0131] = 2, len(s), s
    exif[0xA001] = 3, 1, struct.pack("<H", 1)  # sRGB
    exif[0x9000] = 7, 4, b"0232"
    exif[0xA002] = 4, 1, struct.pack("<I", size[0])
    exif[0xA003] = 4, 1, struct.pack("<I", size[1])
    zero[0x8769] = 4, 1, b"\0\0\0\0"
    at = 8 + len(_pack_ifd(zero, 8))
    zero[0x8769] = 4, 1, struct.pack("<I", at)
    tiff = b"II*\0\x08\0\0\0" + _pack_ifd(zero, 8) + _pack_ifd(exif, at)
    payload = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
