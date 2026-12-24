#!/usr/bin/env python3
"""Index the exact RetroTV release ZIP for MiSTer Downloader."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import time
from zipfile import ZIP_DEFLATED, ZipFile

from install import FIREPLACE_CHANNEL
from package_release import RUNTIME, release_files

DB_ID = "datagod/RetroTV"
DB_URL = "https://raw.githubusercontent.com/datagod/RetroTV/db/db.json.zip"


def fingerprint(stream):
    digest = hashlib.md5()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
        size += len(block)
    return {"size": size, "hash": digest.hexdigest()}


def generate(archive, tag):
    if not re.fullmatch(r"(?:retrotv-)?v\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?", tag):
        raise ValueError("Use a concrete release tag such as retrotv-v0.2.0")
    if not re.fullmatch(r"RetroTV(?:-[A-Za-z0-9._-]+)?-mister\.zip", archive.name):
        raise ValueError("Expected RetroTV-mister.zip or RetroTV-<version>-mister.zip")
    with archive.open("rb") as stream:
        asset = fingerprint(stream)
    asset["url"] = f"https://github.com/datagod/RetroTV/releases/download/{tag}/{archive.name}"
    files, folders = {}, {}
    with ZipFile(archive) as bundle:
        names = bundle.namelist()
        midi = Path(".") if RUNTIME + "libADLMIDI.so" in names else None
        fireplace = Path(".") if any(n.startswith(f"payload/{FIREPLACE_CHANNEL.as_posix()}/")
                                    for n in names) else None
        expected = {n for _, n in release_files(None, None, None, midi, fireplace)
                    if n.startswith("payload/")}
        actual = {n for n in names if n.startswith("payload/")}
        if len(names) != len(set(names)) or actual != expected:
            raise ValueError(f"Duplicate entries or unexpected release layout: {actual ^ expected}")
        seen = set()
        for name in sorted(actual):
            dest = name[len("payload/"):]
            path = PurePosixPath(dest)
            if (path.is_absolute() or str(path) != dest or ".." in path.parts
                    or "\\" in dest or ":" in dest or dest.casefold() in seen
                    or path.parts[0] not in ("Scripts", "_Other", "games", "MiSTer_RetroTV")):
                raise ValueError(f"Unsafe or duplicate destination: {dest}")
            seen.add(dest.casefold())
            with bundle.open(name) as stream:
                entry = fingerprint(stream)
            if not entry["size"]:
                raise ValueError(f"Empty file: {dest}")
            entry.update(arc_id="retrotv", arc_at=name,
                         overwrite=not dest.startswith("games/RetroTV/channels/"))
            files[dest] = entry
            for parent in path.parents:
                if parent.parts:
                    folders[str(parent)] = {"arc_id": "retrotv"}
    return {
        "v": 1, "db_id": DB_ID, "db_url": DB_URL, "timestamp": int(time.time()),
        "files": {}, "folders": {}, "tag_dictionary": {},
        "archives": {"retrotv": {
            "format": "zip", "extract": "selective", "description": f"RetroTV {tag}",
            "archive_file": asset, "summary_inline": {"files": files, "folders": folders},
        }},
    }


def publish(database, output):
    output.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(database, sort_keys=True, indent=2).encode() + b"\n"
    (output / "db.json").write_bytes(encoded)
    with ZipFile(output / "db.json.zip", "w", ZIP_DEFLATED) as bundle:
        bundle.writestr("db.json", encoded)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("tag")
    parser.add_argument("--output", type=Path, default=Path("dist/db"))
    args = parser.parse_args()
    publish(generate(args.archive, args.tag), args.output)
