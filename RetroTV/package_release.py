#!/usr/bin/env python3
"""Assemble the RetroTV MiSTer installer from its three build inputs."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from install import FIREPLACE_CHANNEL
from retrotv_scenes import BACKGROUNDS, CABINETS, COMPACT_CABINETS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORKERS = (
    "retrotv-menu.sh", "retrotv-broadcast.py", "retrotv-music.py", "retrotv-news.py",
    "retrotv_loading.py", "retrotv_guide.py", "retrotv_moon.py", "retrotv_space.py", "retrotv_weather.py", "retrotv_stats.py",
    "retrotv_screenshots.py", "retrotv_scenes.py", "retrotv_watch.py",
    "retrotv_daily.py", "retrotv_twingalaxies.py", "retrotv_clock.py", "retrotv_artwork.py", "retrotv_midi.py",
    "astronomy_engine-2.1.19-py3-none-any.whl", "assets/music-stock.png", "assets/test-card-stock.png",
    "retrotv_live.py", "retrotv_youtube.py", "setup_youtube_runtime.py", "retrotv_telnet.py", "assets/terminal-font-8x16.c", "assets/terminal-font-COPYING",
    "pyte-0.8.2-py3-none-any.whl", "wcwidth-0.2.13-py2.py3-none-any.whl",
    "telnetlib3-2.0.8-py2.py3-none-any.whl",
)


def package(rbf, main, ca, archive, midi_dir=None, fireplace=None):
    files = [
        (HERE / "install.py", "install.py"),
        (ROOT / "INSTALL.md", "INSTALL.md"),
        (ROOT / "ATTRIBUTIONS.md", "ATTRIBUTIONS.md"),
        (ROOT / "COPYING", "COPYING"),
        (ROOT / "COPYING.LESSER", "COPYING.LESSER"),
        (ROOT / "LICENSE.txt", "LICENSE.txt"),
        (HERE / "THIRD_PARTY.md", "THIRD_PARTY.md"),
        (HERE / "RetroTV.mgl", "payload/_Other/RetroTV.mgl"),
        (rbf, "payload/_Other/.retrotv/RetroTV.rbf"),
        (main, "payload/linux/retrotv-main"),
        (ca, "payload/linux/retrotv-news-ca.pem"),
        (ROOT / "rtl/media_overlay_font.mem", "payload/linux/retrotv-news-font.mem"),
        (HERE / "Analyze_RetroTV_Channels.sh", "payload/Scripts/Analyze_RetroTV_Channels.sh"),
        (HERE / "v2/cabinet.raw", "payload/games/RetroTV/v2/cabinet.raw"),
    ]
    files.extend((HERE / name, "payload/linux/" + name) for name in WORKERS)
    if midi_dir is not None:
        midi_source = "libadlmidi-1.6.2.1.tar.gz"
        files += [(midi_dir / "libADLMIDI.so", "payload/linux/libADLMIDI.so"),
                  (midi_dir / midi_source, "sources/" + midi_source)]
    if fireplace is not None:
        destination = "payload/" + FIREPLACE_CHANNEL.as_posix()
        files += [(fireplace, destination + "/RetroTV-Fireplace.mpg"),
                  (HERE / "FIREPLACE.md", destination + "/SOURCES.md")]
    for name in COMPACT_CABINETS:
        frame = "compact/" + name + ".raw"
        files.append((HERE / frame, "payload/games/RetroTV/" + frame))
    scenery = [name + ".cab.gz" for name in CABINETS]
    scenery.extend(name + ".bg.gz" for name in BACKGROUNDS[1:])
    files.extend((HERE / "scenes" / name, "payload/games/RetroTV/scenes/" + name)
                 for name in scenery)
    for pattern in ("CH */.retrotv-news", "CH */.retrotv-telnet", "CH */.retrotv-live"):
        for marker in sorted((HERE / "channels").glob(pattern)):
            files.append((marker, "payload/games/RetroTV/" + marker.relative_to(HERE).as_posix()))

    for source, _ in files:
        if not source.is_file() or not source.stat().st_size:
            raise ValueError("Missing release file: " + str(source))

    archive.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
        for source, destination in files:
            bundle.write(source, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("rbf", "main", "ca", "archive"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--midi-dir", type=Path, help="output of build_midi_library.sh")
    parser.add_argument("--fireplace", type=Path, help="five-minute RetroTV Fireplace MPG")
    args = parser.parse_args()
    package(args.rbf, args.main, args.ca, args.archive, args.midi_dir, args.fireplace)
