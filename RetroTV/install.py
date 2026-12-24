#!/usr/bin/env python3
"""Install the RetroTV release package on a MiSTer SD card."""

from datetime import datetime
import os
from pathlib import Path
import re
import sys
import tempfile

PAYLOAD = Path(__file__).resolve().parent / "payload"
CARD = Path("/media/fat")
CHRISTMAS_CHANNEL = Path("games/RetroTV/channels/CH 31 - Christmas")
SWING_CHANNEL = Path("games/RetroTV/channels/CH 32 - The Swing Lounge")
FIREPLACE_CHANNEL = Path("games/RetroTV/channels/CH 52 - Fireplace")
MAIN = b"main=MiSTer_RetroTV"
START_COMMAND = b"nohup /bin/sh /media/fat/Scripts/.config/retrotv/retrotv-menu.sh >/dev/null 2>&1 &"


def write(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(data)
            temp.close()
            staged.chmod(mode)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def core_setting(data, remove):
    if data.startswith(b"\xef\xbb\xbf"):
        return data[:3] + core_setting(data[3:], remove)
    end = b"\r\n" if b"\r\n" in data else b"\n"
    lines = data.splitlines(keepends=True)
    output = []
    found = False
    i = 0
    while i < len(lines):
        if not re.match(rb"^\s*\[RetroTV\]", lines[i], re.I):
            output.append(lines[i])
            i += 1
            continue
        header = lines[i]
        i += 1
        body = []
        removed = False
        while i < len(lines) and not re.match(rb"^\s*\[", lines[i]):
            line = lines[i]
            i += 1
            if re.match(rb"^\s*main\s*=", line, re.I):
                if not remove or line.strip() == MAIN:
                    removed = True
                    continue
            body.append(line)
        if remove and removed and not body and header.strip().lower() == b"[retrotv]":
            continue
        output.append(header)
        if not remove and not found:
            if not header.endswith(b"\n"):
                output.append(end)
            output.append(MAIN + end)
        found = True
        output.extend(body)
    if not found and not remove:
        if data and not data.endswith(b"\n"):
            output.append(end)
        output.extend([b"[RetroTV]" + end, MAIN + end])
    return b"".join(output)


def startup(data, remove):
    lines = data.splitlines(keepends=True)
    controller = re.compile(
        rb"(?:nohup\s+)?(?:(?:/bin/)?sh\s+)?/media/fat/"
        rb"(?:linux|Scripts/\.config/retrotv)/retrotv-menu\.sh"
        rb"(?:\s*>\s*/dev/null)?(?:\s+2>&1)?\s*&?"
    )
    # Remove the entire legacy guard to avoid leaving an empty then clause.
    if not remove:
        guard = b'if ! ps | grep -q "[r]etrotv-menu.sh"; then'
        for i in range(len(lines) - 3, -1, -1):
            if (i + 2 < len(lines) and lines[i].strip() == guard
                    and controller.fullmatch(lines[i + 1].strip()) and lines[i + 2].strip() == b"fi"):
                del lines[i:i + 3]
                if i and lines[i - 1].strip() == b"# RetroTV Escape returns to the main menu":
                    del lines[i - 1]
    kept = []
    for line in lines:
        managed = line.strip() == START_COMMAND
        if managed or (not remove and controller.fullmatch(line.strip())):
            if kept and kept[-1].strip() == b"# RetroTV channel controller":
                kept.pop()
        else:
            kept.append(line)
    if remove:
        return b"".join(kept)
    if not kept:
        kept.append(b"#!/bin/sh\n")
    index = next((i for i, line in enumerate(kept)
                  if re.match(rb"^\s*exit(?:\s|$)", line)), len(kept))
    if index and not kept[index - 1].endswith(b"\n"):
        kept[index - 1] += b"\n"
    kept.insert(index, b"# RetroTV channel controller\n" + START_COMMAND + b"\n")
    return b"".join(kept)


def configure_card(card, remove=False):
    if not remove:
        for name in ("MiSTer", "MiSTer_RetroTV", "_Other/.retrotv/RetroTV.rbf",
                     "_Other/RetroTV.mgl", "Scripts/.config/retrotv/retrotv-menu.sh"):
            if not (card / name).is_file():
                raise ValueError(f"Missing {name}. Run Downloader first.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    changes = []
    for name, edit, mode in (("MiSTer.ini", core_setting, 0o644),
                             ("linux/user-startup.sh", startup, 0o755)):
        path = card / name
        original = path.read_bytes() if path.exists() else b""
        updated = edit(original, remove)
        if original == updated:
            print(f"{name} unchanged")
            continue
        if path.exists():
            backup = path.with_name(f"{path.name}.retrotv-{stamp}.bak")
            with backup.open("xb") as stream:
                stream.write(original)
            print(f"Backup saved to {backup}")
        changes.append((path, updated, mode))
    for path, updated, mode in changes:
        write(path, updated, mode)
        print(f"Updated {path}")


def install(card, payload):
    if not (card / "MiSTer").is_file():
        raise ValueError("MiSTer executable missing from " + str(card))
    if not (payload / "_Other/.retrotv/RetroTV.rbf").is_file():
        raise ValueError("Extract the entire RetroTV release before installing.")
    existing_music = {channel for channel in (CHRISTMAS_CHANNEL, SWING_CHANNEL)
                      if any((card / channel).glob("*"))}
    fireplace = card / FIREPLACE_CHANNEL
    has_fireplace = any(path.is_file() and path.suffix.casefold() == ".mpg"
                        for path in fireplace.glob("*"))
    for source in sorted(payload.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(payload)
        target = card / relative
        if relative.parent in existing_music:
            continue
        if relative.parent == FIREPLACE_CHANNEL and has_fireplace:
            continue
        if source.name == ".retrotv-news" and target.exists():
            continue
        executable = source.suffix == ".sh" or source.name == "MiSTer_RetroTV"
        write(target, source.read_bytes(), 0o755 if executable else 0o644)

    (card / "games/RetroTV/backgrounds").mkdir(parents=True, exist_ok=True)
    configure_card(card)


if __name__ == "__main__":
    try:
        if sys.version_info < (3, 9):
            raise ValueError("RetroTV requires Python 3.9 or newer on the MiSTer.")
        if os.geteuid() != 0:
            raise ValueError("Run RetroTV setup from the MiSTer Scripts menu.")
        if sys.argv[1:] in (["--setup"], ["--remove"]):
            configure_card(CARD, remove=sys.argv[1] == "--remove")
        elif len(sys.argv) == 1:
            install(CARD, PAYLOAD)
        else:
            raise ValueError("Expected --setup or --remove")
    except (OSError, ValueError) as error:
        sys.exit("RetroTV configuration failed: " + str(error))
    print("RetroTV configuration complete. Reboot the MiSTer.")
