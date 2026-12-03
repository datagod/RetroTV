"""Report installed MiSTer core counts and a few local system details."""

import json
import mmap
import os
from pathlib import Path
import platform
import re
import time

from retrotv_daily import cached_bulletin

CORE_TYPES = ("Arcade", "Console", "Computer", "Utility", "Other")
CORE_DATE = re.compile(r"[_-]\d{8}$")
MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")
MOUNTINFO = Path("/proc/self/mountinfo")
MAIN_VERSION = re.compile(rb"\$VER:[ \t]*(\d{8}|\d{6})(?=\x00)")


def drives(card):
    try:
        lines = MOUNTINFO.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = ()
    mounted = {}
    for line in lines:
        left, separator, right = line.partition(" - ")
        fields, filesystem = left.split(), right.split()
        if separator and len(fields) >= 5 and len(filesystem) >= 2:
            path = MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), fields[4])
            mounted[Path(path)] = fields[2], filesystem[1]

    roots = [card]
    seen = {mounted.get(card, ("", ""))[0]}
    for path, (device, source) in sorted(mounted.items()):
        if (path != card and path.parent == card.parent and source.startswith("/dev/")
                and not source.startswith("/dev/loop") and device not in seen):
            roots.append(path)
            seen.add(device)
    return roots, mounted


def count_cores(card):
    names = {category: set() for category in CORE_TYPES}
    roots, mounted = drives(card)
    for root in roots:
        try:
            menus = [path for path in root.iterdir()
                     if path.name.startswith("_") and not path.is_symlink() and path.is_dir()]
        except OSError:
            continue
        for menu in menus:
            label = menu.name[1:].casefold()
            category = next((kind for kind in CORE_TYPES[:-1] if label.startswith(kind.casefold())), "Other")
            if menu in mounted:
                continue
            for directory, folders, files in os.walk(menu):
                folders[:] = [name for name in folders if Path(directory) / name not in mounted]
                for name in files:
                    if name.casefold().endswith(".rbf"):
                        names[category].add(CORE_DATE.sub("", name[:-4].casefold()))
    return {category: len(cores) for category, cores in names.items()}


def read_text(path):
    try:
        with path.open(encoding="utf-8", errors="replace") as source:
            return source.read(4096).strip()
    except OSError:
        return ""


def main_version(path):
    try:
        with path.open("rb") as binary:
            with mmap.mmap(binary.fileno(), 0, access=mmap.ACCESS_READ) as data:
                match = MAIN_VERSION.search(data)
                return match[1].decode("ascii") if match else "Unavailable"
    except (OSError, ValueError):
        return "Unavailable"


def system_rows(card):
    rows = [f"MiSTer Main: {main_version(card / 'MiSTer')}"]
    launcher = card / "linux/retrotv-main"
    if launcher.is_file():
        rows.append(f"RetroTV Main: {main_version(launcher)}")
    release = read_text(Path("/etc/os-release")).splitlines()
    distro = next((line.partition("=")[2].strip('"')
                   for line in release if line.startswith("PRETTY_NAME=")), "Linux")
    rows += [f"Linux: {distro}", f"Kernel: {platform.release()}"]

    try:
        disk = os.statvfs(card)
        available = disk.f_bavail * disk.f_frsize / 1024**3
        capacity = disk.f_blocks * disk.f_frsize / 1024**3
        rows.append(f"SD free: {available:.1f} of {capacity:.1f} GiB")
    except OSError:
        rows.append("SD free: Unavailable")

    model = read_text(Path("/proc/device-tree/model")).rstrip("\0")
    if model:
        rows.append(f"Board: {model}")
    try:
        minutes = int(float(read_text(Path("/proc/uptime")).split()[0])) // 60
        days, hours = divmod(minutes // 60, 24)
        age = f"{hours}H {minutes % 60:02d}M"
        rows.append(f"Uptime: {days}D {age}" if days else f"Uptime: {age}")
    except (IndexError, OverflowError, ValueError):
        pass
    return rows


def snapshot(card, normalize):
    counts = count_cores(card)
    rows = [f"{category}: {counts[category]:,}" for category in CORE_TYPES]
    rows.append(f"Total: {sum(counts.values()):,}")
    system = [normalize(row) for row in system_rows(card)]
    updated = int(time.time())
    title = normalize(time.strftime("AS OF %b %d %H:%M", time.localtime(updated)))
    return {"title": title or "CHANNEL BUILD SNAPSHOT", "updated": updated,
            "sections": [["Installed cores", rows], ["System and storage", system]]}


def load(path):
    try:
        with path.open("rb") as source:
            return cached_bulletin({"bulletin": json.loads(source.read(32 * 1024))})
    except (OSError, ValueError):
        return None
