"""Build and publish RetroTV's HDMI scenery without touching playback."""

from contextlib import contextmanager
from functools import lru_cache
import ctypes
import gzip
import re
import sys
import zlib
import mmap
import os
from pathlib import Path
import select
import socket
from struct import Struct, error as StructError
import subprocess
from tempfile import NamedTemporaryFile
from threading import Thread, current_thread, get_native_id
import time

from retrotv_artwork import Artwork, IMAGE_SUFFIXES, pack_opaque_pixels
from retrotv_guide_art import GuideArtwork, READY as GUIDE_READY
from retrotv_clock import (
    FACES, FLIP_FACE, FLIP_STEPS, HEIGHT as CLOCK_HEIGHT, WIDTH as CLOCK_WIDTH,
    font_rows, local_reading, pixel, position,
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


def png_cabinet(path):
    """Decode a full-screen PNG once per revision into opaque runs."""
    lib = Artwork().lib
    load = lib.imlib_load_image_without_cache
    load.restype = ctypes.c_void_p
    load.argtypes = [ctypes.c_char_p]
    image = load(os.fsencode(path))
    if not image:
        raise ValueError("Unreadable PNG")
    lib.imlib_context_set_image(image)
    try:
        if (lib.imlib_image_get_width(), lib.imlib_image_get_height()) != (WIDTH, HEIGHT):
            raise ValueError(f"Expected a {WIDTH}x{HEIGHT} PNG")
        data = lib.imlib_image_get_data_for_reading_only()
        if not data:
            raise ValueError("Incomplete PNG")
        pixels = bytearray(ctypes.string_at(data, WIDTH * HEIGHT * 4))
    finally:
        lib.imlib_free_image()

    # Use the built-in cabinet packer's one-bit alpha threshold.
    alpha = 3 if sys.byteorder == "little" else 0
    mask = pixels[alpha::4].translate(bytes(128) + b"\xff" * 128)
    pixels[alpha::4] = b"\xff" * (WIDTH * HEIGHT)
    packed = pack_opaque_pixels(bytes(pixels), WIDTH * HEIGHT)
    spans = []
    for match in re.finditer(b"\xff+", mask):
        start, end = match.span()
        spans.append(SPAN.pack(start * 2, (end - start) * 2) + packed[start * 2:end * 2])
        if len(spans) > 65536:
            raise ValueError("Too many transparent cutouts")
    if not spans:
        raise ValueError("Empty frame")
    return b"".join(spans)


def cabinet_choices(folder):
    try:
        installed = set(os.listdir(folder))
    except OSError:
        installed = set()
    names = [name for name in CABINETS if name + ".cab.gz" in installed]
    try:
        names.extend(sorted((path for path in (folder.parent / "frames").iterdir()
                             if not path.name.startswith(".") and path.suffix.lower() == ".png"
                             and path.is_file()), key=lambda path: path.name.casefold()))
    except OSError:
        pass
    return names


def select_cabinet(folder, current=None, direction=1):
    names = cabinet_choices(folder)
    index = names.index(current) if current in names else (-1 if direction > 0 else 0)
    if direction == 0:
        names = [current] if current in names else []
        index = 0
    for step in range(1, len(names) + 1):
        name = names[(index + step * direction) % len(names)]
        try:
            revision = file_revision(cabinet_path(folder, name))
            packed_cabinet(folder, name, revision)
            return name, revision
        except (OSError, ValueError, EOFError, zlib.error) as error:
            print(f"Skipping cabinet [{name}]: {error}", flush=True)
    return None, None


@lru_cache(maxsize=6)
def png_runs(path, revision):
    # The preloader must not share Imlib2's image context with the scene thread.
    if current_thread().name == "TV preload":
        try:
            return subprocess.check_output([sys.executable, __file__, "--png", str(path)])
        except subprocess.CalledProcessError as error:
            raise ValueError("PNG preloading failed") from error
    return png_cabinet(path)


@lru_cache(maxsize=len(CABINETS))
def built_in_cabinet(folder, name, revision):
    data = gzip.decompress((folder / (name + ".cab.gz")).read_bytes())
    # Validate once before admitting a cabinet into the selection.
    for _ in unpack_runs(data):
        pass
    return data


def packed_cabinet(folder, name, revision):
    if name is None:
        return b""
    if isinstance(name, Path):
        return png_runs(name, revision)
    return built_in_cabinet(folder, name, revision)


def unpack_runs(data):
    if not data:
        raise ValueError("Empty cabinet")
    index = previous_end = 0
    while index < len(data):
        if len(data) - index < SPAN.size:
            raise ValueError("Invalid cabinet span")
        start, size = SPAN.unpack_from(data, index)
        index += SPAN.size
        end = start + size
        if (start < previous_end or start % 2 or not size or size % 2
                or end > FRAME_BYTES or index + size > len(data)):
            raise ValueError("Invalid cabinet pixel range")
        yield start, data[index:index + size]
        previous_end = end
        index += size


SHADOW_HEADER = Struct("<4sQQH")
SHADOW_VERSION = b"RTS1"


def cabinet_path(folder, name):
    return name if isinstance(name, Path) else folder / (name + ".cab.gz")


def file_revision(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def make_shadow(spans):
    """Find the lower chassis and any feet from the opaque pixel runs."""
    silhouette = bytearray(WIDTH * HEIGHT)
    for offset, pixels in spans:
        silhouette[offset // 2:(offset + len(pixels)) // 2] = b"\1" * (len(pixels) // 2)
    rows = []
    for y in range(HEIGHT - 1, VIDEO[3] - 1, -1):
        row = silhouette[y * WIDTH:(y + 1) * WIDTH]
        if row.count(1) >= 12:
            rows.append((y, row))
        if rows and rows[0][0] - y >= 88:
            break
    if not rows:
        # A top-only overlay casts no tabletop shadow.
        return HEIGHT, b""

    bottom = rows[0][0]
    threshold = max(row.count(1) for _, row in rows) * 0.65
    lip, body = next((y, row) for y, row in rows if row.count(1) >= threshold)
    left, right = body.index(1), body.rindex(1)
    spread = min(120, max(24, (right - left) // 8))
    feet = []
    if bottom - lip >= 5:
        _, pads = min(rows, key=lambda item: abs(item[0] - (bottom - 3)))
        feet = [m.span() for m in re.finditer(b"\1{6,}", pads)]

    def profile(distance):
        return max(0, 1 - distance * distance) ** 2

    def gradient(runs, blur):
        # One spare byte per pixel lets us scale an entire row at once.
        row = bytearray(WIDTH * 2)
        for a, b in runs:
            for x in range(max(0, a - blur), min(WIDTH, b + blur + 1)):
                d = max(a - x, x - b, 0)
                row[2 * x] = max(row[2 * x], round(255 * profile(d / blur)))
        return int.from_bytes(row, "little")

    inset = min(spread // 2, (right - left) // 3)
    base = gradient([(left + inset, right - inset)], spread + spread // 2)
    pads = gradient(feet, 22)
    top = lip - 23
    shadow = []
    for y in range(top, min(HEIGHT, bottom + 62)):
        strength = round(185 * profile((y - lip) / (23 if y < lip else bottom + 62 - lip)))
        contact = round(72 * profile((y - bottom) / 13))
        shadow.append((base * strength + pads * contact).to_bytes(WIDTH * 2, "little")[1::2])
    return top, b"".join(shadow)


def shadow_path(folder, name):
    return folder.parent / "shadows" / (cabinet_path(folder, name).name + ".shadow")


def load_shadow(path, revision):
    try:
        with path.open("rb") as source:
            version, stamp, size, top = SHADOW_HEADER.unpack(source.read(SHADOW_HEADER.size))
            if version != SHADOW_VERSION or (stamp, size) != revision or top > HEIGHT:
                return None
            decoder = zlib.decompressobj()
            mask = decoder.decompress(source.read(FRAME_BYTES), WIDTH * (HEIGHT - top) + 1)
            if decoder.eof and not decoder.unused_data and len(mask) % WIDTH == 0 and (mask or top == HEIGHT):
                return top, mask
    except (OSError, StructError, zlib.error):
        pass
    return None


@lru_cache(maxsize=len(CABINETS) + 6)
def cabinet_shadow(folder, name, revision):
    path = shadow_path(folder, name)
    saved = load_shadow(path, revision)
    if saved is not None:
        return saved
    top, mask = make_shadow(unpack_runs(packed_cabinet(folder, name, revision)))
    # A file may still be arriving over the network. Never publish a partial revision.
    try:
        path.parent.mkdir(exist_ok=True)
        data = SHADOW_HEADER.pack(SHADOW_VERSION, *revision, top) + zlib.compress(mask, 3)
        output = NamedTemporaryFile(dir=path.parent, delete=False)
        temporary = Path(output.name)
        try:
            with output:
                output.write(data)
            if file_revision(cabinet_path(folder, name)) == revision:
                temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as error:
        print(f"Shadow cache unavailable: {error}", flush=True)
    return top, mask


def prepare_shadows(folder):
    """Run in a low-priority process with its own Imlib2 context."""
    os.nice(15)
    for name in cabinet_choices(folder):
        try:
            revision = file_revision(cabinet_path(folder, name))
            cabinet_shadow(folder, name, revision)
        except (OSError, ValueError, EOFError, zlib.error) as error:
            print(f"Skipping shadow [{name}]: {error}", flush=True)
        finally:
            built_in_cabinet.cache_clear()
            png_runs.cache_clear()


def watch_cabinets(folder, stop):
    if sys.platform == "linux":
        os.setpriority(os.PRIO_PROCESS, get_native_id(), 10)
    previous = None
    while not stop.is_set():
        try:
            current = tuple((name, file_revision(cabinet_path(folder, name)),
                             shadow_path(folder, name).is_file()) for name in cabinet_choices(folder))
            if current != previous:
                subprocess.run([sys.executable, __file__, "--shadows", str(folder)], check=True)
                # Warm the same bounded caches used by the render thread.
                # Avoid cycling through an unbounded custom collection.
                custom = [n for n, _, _ in current if isinstance(n, Path)][:6]
                for name, rev, _ in reversed(current):
                    if stop.is_set():
                        return
                    if isinstance(name, Path) and name not in custom:
                        continue
                    try:
                        packed_cabinet(folder, name, rev)
                        cabinet_shadow(folder, name, rev)
                    except (OSError, ValueError, EOFError, zlib.error) as error:
                        print(f"Cannot preload [{name}]: {error}", flush=True)
                previous = tuple((name, rev, shadow_path(folder, name).is_file())
                                 for name, rev, _ in current)
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Shadow scan unavailable: {error}", flush=True)
        stop.wait(10)


@lru_cache(maxsize=3)
def shaded_strip(strip, opacity):
    """Darken the RGB555 tabletop in bulk, preserving the wood grain."""
    size = len(strip)
    return b"".join(shade_rows(strip[i:i + 8192], opacity[i // 2:i // 2 + 4096])
                    for i in range(0, size, 8192))


def shade_rows(strip, opacity):
    size = len(strip)
    source = int.from_bytes(strip, "little")
    ones = int.from_bytes(b"\x01\x00" * len(opacity), "little")
    # Parallel 16-bit lanes avoid a slow per-pixel loop on the MiSTer's ARM.
    # Accumulate opacity * channel, then divide by 256 with rounding.
    alpha = bytearray(size)
    alpha[::2] = opacity
    alpha = int.from_bytes(alpha, "little")
    for shift in (0, 5, 10):
        channel = source >> shift
        loss = 128 * ones
        for bit in range(5):
            mask = ((channel >> bit) & ones) * 255
            loss += (alpha & mask) << bit
        source -= ((loss >> 8) & (31 * ones)) << shift
    return source.to_bytes(size, "little")


@lru_cache(maxsize=1)
def native_overlay():
    try:
        render = ctypes.CDLL(str(Path(__file__).with_name("retrotv_overlay.so"))).retrotv_overlay
    except (OSError, AttributeError):
        return None
    render.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32,
                       ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32]
    render.restype = ctypes.c_int
    return render


def compose(folder, cabinet, background, revision=None):
    frame = bytearray(background_pixels(folder, background))
    top, mask = 0, b""
    if cabinet is not None and revision is None:
        revision = file_revision(cabinet_path(folder, cabinet))
    if cabinet is not None and background != "black":
        top, mask = cabinet_shadow(folder, cabinet, revision)
    runs = packed_cabinet(folder, cabinet, revision)
    render = native_overlay()
    if render:
        dest = ctypes.addressof(ctypes.c_char.from_buffer(frame))
        if render(dest, len(frame), runs, len(runs), mask, top * WIDTH, len(mask)):
            raise ValueError("Invalid cabinet or shadow buffer")
    elif runs:
        if mask:
            start = top * WIDTH * 2
            surface = slice(start, start + len(mask) * 2)
            frame[surface] = shaded_strip(bytes(frame[surface]), mask)
        for offset, pixels in unpack_runs(runs):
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


def write_volume(slots, bank_start, guide, level):
    """Rebuild just the meter strip over the current guide or transparent glass."""
    left, top, right, bottom = VIDEO
    width, height = right - left, 40
    y = bottom - 96
    size = width * height * 2
    if guide is None:
        strip = bytearray(size)
    else:
        offset = (y - top) * width * 2
        strip = bytearray(b"".join(guide)[offset:offset + size])

    def rect(x, y, w, h, color):
        line = pixel(color) * w
        for row in range(y, y + h):
            start = (row * width + x) * 2
            strip[start:start + len(line)] = line

    if level is not None:
        # Five-by-seven phosphor lettering with a black keyline for bright footage.
        font = font_rows()
        shapes = []
        for x, text in ((100, "VOLUME" if level else "MUTE"), (576, f"{level:02}")):
            for char in text:
                for row in range(8):
                    bits = font[ord(char) * 8 + row]
                    for col in range(5):
                        if bits & (16 >> col):
                            shapes.append((x + col * 4, 4 + row * 4, 4, 4))
                x += 24
        # Three bars per hardware step. Unlit positions remain as short ticks.
        for i in range(24):
            h = 28 if i < level * 3 else 5
            shapes.append((260 + i * 13, 34 - h, 9, h))
        for x, y0, w, h in shapes:
            rect(x - 2, y0 - 2, w + 4, h + 4, (0, 0, 0))
        for x, y0, w, h in shapes:
            rect(x, y0, w, h, (64, 255, 96))

    dest = bank_start + (y * WIDTH + left) * 2
    for start in range(0, size, width * 2):
        slots[dest:dest + width * 2] = strip[start:start + width * 2]
        dest += WIDTH * 2


@contextmanager
def video_memory():
    memory = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    try:
        with mmap.mmap(memory, 2 * BANK_BYTES, offset=DDR_BASE) as slots:
            yield slots
    finally:
        os.close(memory)


def run_scenes(folder, publish, stop):
    try:
        (folder.parent / "frames").mkdir(exist_ok=True)
    except OSError as error:
        print(f"Cannot create custom frame directory: {error}", flush=True)
    built_in = tuple(name for name in BACKGROUNDS
                     if name == "black" or (folder / (name + ".bg.gz")).is_file())

    from retrotv_screenshots import open_image_controls

    Thread(target=watch_cabinets, name="TV preload", args=(folder, stop), daemon=True).start()
    cabinet, revision = select_cabinet(folder)
    background = "black"
    clock_position = clock_face = 0
    bank = 0
    bank_scenes = [None, None]
    bank_corners = [None, None]
    bank_guides = [None, None]
    bank_volumes = [None, None]
    volume = None
    volume_until = 0.0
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
                    selection = cabinet, revision, background
                    scene_changed = selection != scene
                    if scene_changed:
                        try:
                            frame = compose(folder, cabinet, background, revision)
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
                    if now >= volume_until:
                        volume = None
                    needs_publish = (scene, clock, flip_step, requested_guide, volume) != displayed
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
                            bank_volumes[bank] = None
                        guide_changed = bank_guides[bank] is not guide_panel
                        if guide_changed:
                            write_guide(slots, start, frame, guide_panel, bank_guides[bank])
                            bank_guides[bank] = guide_panel
                        if volume != bank_volumes[bank] or (guide_changed and volume is not None):
                            write_volume(slots, start, guide_panel, volume)
                            bank_volumes[bank] = volume
                        write_clock(slots, start, frame, bank_corners[bank], clock, flip_step)
                        bank_corners[bank] = corner
                        if not publish(bytes((0xD6 + bank,))):
                            break
                        current = VISIBLE_BANK.with_suffix(".tmp")
                        current.write_text(str(bank) + "\n", encoding="ascii")
                        current.replace(VISIBLE_BANK)
                        last_publish = time.monotonic()
                        displayed = scene, clock, flip_step, guide, volume
                        bank ^= 1
                        if scene_changed:
                            name = background.name if isinstance(background, Path) else background
                            print(f"Scene [{cabinet}] [{name}]", flush=True)
                    timeout = .2
                    if flip_step:
                        deadline = started + (step + 1) * FLIP_INTERVAL
                        timeout = max(0, deadline - time.monotonic())
                    if volume is not None:
                        timeout = min(timeout, max(0, volume_until - time.monotonic()))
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
                        elif len(command) == 2 and command[:1] == b"v" and command[1] <= 8:
                            volume = command[1]
                            volume_until = time.monotonic() + 2.0
                        elif command == b"t":
                            clock_position = (clock_position + 1) % len(CLOCK_POSITIONS)
                        elif command == b"T":
                            clock_face = (clock_face + 1) % len(FACES)
                        elif command == b"x":
                            if CHRISTMAS_ROOM in built_in:
                                preset = select_cabinet(folder, CHRISTMAS_CABINET, 0)
                                if preset[0] is not None:
                                    cabinet, revision = preset
                                background = CHRISTMAS_ROOM
                        elif command == b"0":
                            cabinet, revision = select_cabinet(folder)
                        elif command in (b"u", b"d"):
                            cabinet, revision = select_cabinet(folder, cabinet, 1 if command == b"u" else -1)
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


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--shadows":
    prepare_shadows(Path(sys.argv[2]))

if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--png":
    sys.stdout.buffer.write(png_cabinet(Path(sys.argv[2])))
