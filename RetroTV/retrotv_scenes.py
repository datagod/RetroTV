"""Build and publish RetroTV's HDMI scenery without touching playback."""

from contextlib import contextmanager
from functools import lru_cache
import gzip
from itertools import takewhile
import mmap
import os
from pathlib import Path
import select
import socket
from struct import Struct
import time

from retrotv_artwork import Artwork, IMAGE_SUFFIXES
from retrotv_guide_art import GuideArtwork, READY as GUIDE_READY
from retrotv_clock import (
    FACES, FLIP_FACE, FLIP_STEPS, HEIGHT as CLOCK_HEIGHT, WIDTH as CLOCK_WIDTH,
    local_reading, position,
)

WIDTH, HEIGHT = 1920, 1080
BACKGROUND_PIXEL_LIMIT = 3840 * 2160
VIDEO = (600, 290, 1320, 770)
FRAME_BYTES = WIDTH * HEIGHT * 2
DDR_BASE = 0x36000000
BANK_BYTES = 0x400000
BANK_SETTLE = 0.05
FLIP_INTERVAL = 0.065
CLOCK_POSITIONS = (None, 0, 1, 2, 3)
CONTROL = Path("/tmp/retrotv-scenes.sock")
VISIBLE_BANK = Path("/tmp/retrotv-scene-bank")
SPAN = Struct("<II")

GAME_CABINETS = ("nintendo", "sega", "atari", "playstation", "turbografx")
ARCADE_CABINETS = ("arcade-star-patrol", "arcade-lunar-run", "arcade-pixel-drift",
                   "arcade-night-circuit", "arcade-robot-relay")
CLASSIC_ARCADE_CABINETS = ("arcade-defender", "arcade-robotron", "arcade-pac-man")
TRANSPARENT_CABINETS = GAME_CABINETS + ARCADE_CABINETS + CLASSIC_ARCADE_CABINETS
COMPACT_CABINETS = (
    "trinitron-xbr-1989", "zenith-space-command", "rca-colortrak-2000",
    "sharp-linytron", "panasonic-superflat", "jvc-d-series",
    "midcentury-1950s", "sony-pvm-1990s", "sears-color-1984", "weyland-yutani",
) + TRANSPARENT_CABINETS
CHRISTMAS_CABINET = "sears-christmas-1983"
CHRISTMAS_ROOM = "christmas-eve-1983"
FULL_HD_CABINETS = (
    "arcade-bubbatron-upright", "arcade-fpgatron-upright",
    "tyrell-inspection-crt", "tyrell-executive-crt",
    "tyrell-mechanical-console", "voight-kampff-console", CHRISTMAS_CABINET,
)
CABINETS = COMPACT_CABINETS + FULL_HD_CABINETS
BACKGROUNDS = (
    "black", "midcentury-living-room", "retro-media-room", "spacecraft-bay",
    "1941-radio-parlor", "1944-evening-parlor", "1948-bungalow-living-room",
    "1951-walnut-living-room", "1954-pastel-living-room", "1957-ranch-living-room",
    "1959-desert-living-room", "1962-danish-living-room", "1966-mod-living-room",
    "1969-sunken-living-room",
    "arcade-1980-mall", "arcade-1981-boardwalk", "arcade-1982-neon",
    "arcade-1983-pizza-parlor", "arcade-1984-skate-rink",
    "tropical-veranda", "operational-command-center",
    "tyrell-rain-terrace", "tyrell-sunset-atrium", CHRISTMAS_ROOM,
)


@lru_cache(maxsize=3)
def read_background(folder, name, revision=None):
    if isinstance(name, Path):
        return Artwork().pixels(name, WIDTH, HEIGHT, pixel_aspect=1, pixel_limit=BACKGROUND_PIXEL_LIMIT)
    if name == "black":
        return b"\x00\x80" * (WIDTH * HEIGHT)
    data = gzip.decompress((folder / (name + ".bg.gz")).read_bytes())
    if len(data) != FRAME_BYTES:
        raise ValueError("Invalid background frame: " + name)
    return data


def background_pixels(folder, name):
    if isinstance(name, Path):
        stat = name.stat()
        # A replacement under the same filename needs a fresh decode.
        return read_background(folder, name, (stat.st_mtime_ns, stat.st_size))
    return read_background(folder, name)


def next_background(folder, built_in, current, direction):
    try:
        images = tuple(sorted(
            (path for path in (folder.parent / "backgrounds").iterdir()
             if not path.name.startswith(".") and path.suffix.casefold() in IMAGE_SUFFIXES
             and path.is_file()),
            key=lambda path: (path.name.casefold(), path.name),
        ))
    except OSError:
        images = ()
    choices = built_in + images
    start = choices.index(current) if current in choices else 0
    for step in range(1, len(choices) + 1):
        candidate = choices[(start + step * direction) % len(choices)]
        if isinstance(candidate, Path):
            try:
                background_pixels(folder, candidate)
            except (OSError, ValueError) as error:
                print(f"Skipping background [{candidate.name}]: {error}", flush=True)
                continue
        return candidate
    return "black"


@lru_cache(maxsize=len(CABINETS))
def read_cabinet(folder, name):
    data = gzip.decompress((folder / (name + ".cab.gz")).read_bytes())
    spans = []
    index = 0
    previous_end = 0
    while index < len(data):
        if len(data) - index < SPAN.size:
            raise ValueError("Invalid cabinet span: " + name)
        start, size = SPAN.unpack_from(data, index)
        index += SPAN.size
        end = start + size
        if (start < previous_end or start % 2 or not size or size % 2
                or end > FRAME_BYTES or index + size > len(data)):
            raise ValueError("Invalid cabinet pixel range: " + name)
        spans.append((start, data[index:index + size]))
        previous_end = end
        index += size
    if not spans:
        raise ValueError("Empty cabinet: " + name)
    return spans


def compose(folder, cabinet, background):
    frame = bytearray(background_pixels(folder, background))
    for offset, pixels in read_cabinet(folder, cabinet):
        frame[offset:offset + len(pixels)] = pixels
    left, top, right, bottom = VIDEO
    glass = bytes((right - left) * 2)
    for row in range(top, bottom):
        start = (row * WIDTH + left) * 2
        frame[start:start + len(glass)] = glass
    return frame


def clock_rows(corner):
    x, y = position(corner, WIDTH, HEIGHT)
    start = (y * WIDTH + x) * 2
    return range(start, start + CLOCK_HEIGHT * WIDTH * 2, WIDTH * 2)


def write_clock(slots, bank_start, frame, old_corner, clock, flip_step=None):
    row_bytes = CLOCK_WIDTH * 2
    new_corner = clock[0] if clock else None
    if old_corner is not None and old_corner != new_corner:
        for offset in clock_rows(old_corner):
            start = bank_start + offset
            slots[start:start + row_bytes] = frame[offset:offset + row_bytes]
    if clock:
        corner, face, reading = clock
        panel = FACES[face](*(reading + flip_step if flip_step else reading))
        for row, offset in enumerate(clock_rows(corner)):
            start = bank_start + offset
            panel_start = row * row_bytes
            slots[start:start + row_bytes] = panel[panel_start:panel_start + row_bytes]


def write_guide(slots, bank_start, frame, panel, previous):
    left, top, right, bottom = VIDEO
    row_bytes = (right - left) * 2
    stride = WIDTH * 2
    offset = top * stride + left * 2
    if panel is None:
        for row in range(bottom - top):
            source = offset + row * stride
            dest = bank_start + source
            slots[dest:dest + row_bytes] = frame[source:source + row_bytes]
        return
    dest = bank_start + offset
    for index, strip in enumerate(panel):
        if previous is not None and strip is previous[index]:
            dest += len(strip) // row_bytes * stride
            continue
        for source in range(0, len(strip), row_bytes):
            slots[dest:dest + row_bytes] = strip[source:source + row_bytes]
            dest += stride


@contextmanager
def video_memory():
    memory = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    try:
        with mmap.mmap(memory, 2 * BANK_BYTES, offset=DDR_BASE) as slots:
            yield slots
    finally:
        os.close(memory)


def run_scenes(folder, publish, stop):
    cabinets = tuple(takewhile(lambda name: (folder / (name + ".cab.gz")).is_file(), CABINETS))
    if not cabinets:
        return
    built_in = tuple(name for name in BACKGROUNDS
                     if name == "black" or (folder / (name + ".bg.gz")).is_file())

    from retrotv_screenshots import open_image_controls

    cabinet_index = 0
    background = "black"
    clock_position = clock_face = 0
    bank = 0
    bank_scenes = [None, None]
    bank_corners = [None, None]
    bank_guides = [None, None]
    guide = requested_guide = guide_panel = guide_renderer = None
    scene = displayed = previous_clock = flip = None
    last_publish = 0.0
    try:
        with video_memory() as slots:
            with open_image_controls(CONTROL) as port:
                port.setblocking(False)
                try:
                    guide_renderer = GuideArtwork()
                    GUIDE_READY.touch()
                except (OSError, ValueError, AttributeError) as error:
                    print(f"Smoothed channel guide unavailable: {error}", flush=True)
                while not stop.is_set():
                    selection = cabinet_index, background
                    scene_changed = selection != scene
                    if scene_changed:
                        cabinet = cabinets[cabinet_index]
                        try:
                            frame = compose(folder, cabinet, background)
                        except (OSError, ValueError) as error:
                            if not isinstance(background, Path):
                                raise
                            print(f"Skipping background [{background.name}]: {error}", flush=True)
                            background = "black"
                            continue
                        scene = selection
                    corner = CLOCK_POSITIONS[clock_position]
                    clock = (corner, clock_face, local_reading()) if corner is not None else None
                    now = time.monotonic()
                    if clock != previous_clock:
                        flip = None
                        if (clock and previous_clock and clock_face == FLIP_FACE
                                and clock[:2] == previous_clock[:2]):
                            flip = previous_clock[2][0], now
                        previous_clock = clock
                    flip_step = None
                    if flip:
                        old_digits, started = flip
                        step = int((now - started) / FLIP_INTERVAL)
                        if step < len(FLIP_STEPS):
                            flip_step = old_digits, step
                        else:
                            flip = None
                    needs_publish = (scene, clock, flip_step, requested_guide) != displayed
                    bank_wait = max(0, last_publish + BANK_SETTLE - now)
                    if needs_publish and not bank_wait:
                        if requested_guide != guide:
                            try:
                                left, top, right, bottom = VIDEO
                                guide_panel = (guide_renderer.panel(requested_guide, right - left, bottom - top)
                                               if requested_guide is not None else None)
                                guide = requested_guide
                            except ValueError as error:
                                print(f"Could not render channel guide: {error}", flush=True)
                                requested_guide = guide
                        start = bank * BANK_BYTES
                        if bank_scenes[bank] != scene:
                            slots[start:start + FRAME_BYTES] = frame
                            bank_scenes[bank] = scene
                            bank_corners[bank] = None
                            bank_guides[bank] = None
                        if bank_guides[bank] is not guide_panel:
                            write_guide(slots, start, frame, guide_panel, bank_guides[bank])
                            bank_guides[bank] = guide_panel
                        write_clock(slots, start, frame, bank_corners[bank], clock, flip_step)
                        bank_corners[bank] = corner
                        if not publish(bytes((0xD6 + bank,))):
                            break
                        current = VISIBLE_BANK.with_suffix(".tmp")
                        current.write_text(str(bank) + "\n", encoding="ascii")
                        current.replace(VISIBLE_BANK)
                        last_publish = time.monotonic()
                        displayed = scene, clock, flip_step, guide
                        bank ^= 1
                        if scene_changed:
                            name = background.name if isinstance(background, Path) else background
                            print(f"Scene [{cabinet}] [{name}]", flush=True)
                    timeout = .2
                    if flip_step:
                        deadline = started + (step + 1) * FLIP_INTERVAL
                        timeout = max(0, deadline - time.monotonic())
                    if needs_publish and bank_wait:
                        timeout = min(timeout, bank_wait)
                    readable, _, _ = select.select([port], [], [], timeout)
                    if not readable:
                        continue
                    while True:
                        try:
                            command = port.recv(8192)
                        except BlockingIOError:
                            break
                        if command == b"g":
                            requested_guide = None
                        elif command.startswith(b"g\n") and guide_renderer is not None:
                            requested_guide = command[2:]
                        elif command == b"t":
                            clock_position = (clock_position + 1) % len(CLOCK_POSITIONS)
                        elif command == b"T":
                            clock_face = (clock_face + 1) % len(FACES)
                        elif command == b"x":
                            if CHRISTMAS_CABINET in cabinets and CHRISTMAS_ROOM in built_in:
                                cabinet_index = cabinets.index(CHRISTMAS_CABINET)
                                background = CHRISTMAS_ROOM
                        elif command == b"0":
                            cabinet_index = 0
                        elif command in (b"u", b"d"):
                            cabinet_index = (cabinet_index + (1 if command == b"u" else -1)) % len(cabinets)
                        elif command in (b"+", b"-"):
                            direction = 1 if command == b"+" else -1
                            background = next_background(folder, built_in, background, direction)
    except (OSError, EOFError, ValueError) as error:
        print(f"HDMI scenery unavailable: {error}", flush=True)
        publish(b"\xd8")
    finally:
        GUIDE_READY.unlink(missing_ok=True)
        VISIBLE_BANK.unlink(missing_ok=True)
        if guide_renderer is not None:
            guide_renderer.close()
