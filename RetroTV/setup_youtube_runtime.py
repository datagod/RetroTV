#!/usr/bin/env python3
"""Prepare the official ARM YouTube tools for MiSTer's restricted account."""

import os
from pathlib import Path
import shutil
import struct
import sys

DIRECTORY = Path("/media/fat/.rtv-yt")
LOADER = Path("/lib/ld-linux-armhf.so.3")
LIBRARIES = (
    "libatomic.so.1", "libc.so.6", "libdl.so.2", "libgcc_s.so.1", "libm.so.6",
    "libpthread.so.0", "libstdc++.so.6", "libz.so.1", "librt.so.1",
    "libnss_dns.so.2", "libnss_files.so.2", "libresolv.so.2", "libutil.so.1",
)


def interpreter(binary):
    with binary.open("rb") as stream:
        header = stream.read(52)
        if len(header) != 52 or header[:6] != b"\x7fELF\x01\x01" or struct.unpack_from("<H", header, 18)[0] != 40:
            raise ValueError(f"Expected a 32-bit ARM ELF executable: {binary.name}")
        offset = struct.unpack_from("<I", header, 28)[0]
        size, count = struct.unpack_from("<HH", header, 42)
        if size < 32:
            raise ValueError(f"Invalid ARM executable header: {binary.name}")
        for index in range(count):
            stream.seek(offset + size * index)
            entry = stream.read(32)
            kind, location, _, _, capacity = struct.unpack_from("<IIIII", entry)
            if kind == 3:
                stream.seek(location)
                current = stream.read(capacity)
                return location, current
    raise ValueError(f"ARM interpreter not found: {binary.name}")


def configure():
    if DIRECTORY.resolve() != DIRECTORY:
        raise ValueError("Unexpected resolver directory")
    loader = DIRECTORY / "ld"
    target = os.fsencode(loader) + b"\0"
    expected = os.fsencode(LOADER)
    changes = []
    for name in ("yt-dlp_linux_armv7l", "node"):
        path = DIRECTORY / name
        location, current = interpreter(path)
        original = current.rstrip(b"\0")
        if original == target.rstrip(b"\0"):
            continue
        # A copy from the old installation already points to its private loader.
        if original not in (expected, b"/media/fat/linux/yt/ld") or len(target) > len(current):
            raise ValueError(f"Unexpected ARM interpreter: {name}")
        changes.append((path, location, target.ljust(len(current), b"\0")))
    lib = DIRECTORY / "lib"
    lib.mkdir(exist_ok=True)
    shutil.copyfile(LOADER, loader)
    loader.chmod(0o755)
    for name in LIBRARIES:
        source = LOADER.parent / name
        shutil.copyfile(source, lib / name)
    for path, location, data in changes:
        # Only the interpreter string changes. The official executables and their embedded payloads stay intact.
        with path.open("r+b") as stream:
            stream.seek(location)
            stream.write(data)
        path.chmod(0o755)


if __name__ == "__main__":
    try:
        configure()
    except (OSError, ValueError, struct.error) as error:
        sys.exit(str(error))
