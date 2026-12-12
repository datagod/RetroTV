#!/usr/bin/env python3
"""Show folder slideshows, with optional MP3 or FM MIDI on the broadcast clock."""

import argparse
import contextlib
import ctypes
import json
import mmap
import os
import random
import selectors
import shutil
import signal
import subprocess
import tempfile
import sys
import time
import unicodedata
from pathlib import Path

from retrotv_loading import artwork_ready, report as report_loading
from retrotv_artwork import Artwork, GLASS_HEIGHT, GLASS_WIDTH, IMAGE_SUFFIXES
from retrotv_midi import AUDIO_SUFFIXES, MIDI_SUFFIXES, probe as probe_midi
from retrotv_screenshots import FONT, SLIDESHOW_CONTROL, open_image_controls
from retrotv_scenes import ARCADE_CABINETS, CLASSIC_ARCADE_CABINETS, GAME_CABINETS


STOCK_IMAGE = Path(__file__).resolve().parent / "assets" / "music-stock.png"
STOCK_TEST_CARD = STOCK_IMAGE.with_name("test-card-stock.png")
TRACK_LIST_CHANNEL = "CH 23 - FM MIDI"
TRACK_LIST_CONTROL = Path("/tmp/retrotv-track-list.sock")


def probe_ffmpeg(path):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_name,duration",
            "-of", "json", str(path.resolve()),
        ],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(result.stdout)["streams"]
    if not streams or streams[0].get("codec_name") != "mp3":
        raise ValueError("%s does not contain MP3 audio" % path.name)
    duration_ms = round(float(streams[0]["duration"]) * 1000)
    return duration_ms


def probe_mpg123(path):
    """Measure the original file with the audio library installed on MiSTer."""
    lib = ctypes.CDLL("libmpg123.so.0")
    ptr = ctypes.c_void_p
    intp = ctypes.POINTER(ctypes.c_int)
    length_name = "mpg123_length_64" if hasattr(lib, "mpg123_length_64") else "mpg123_length"
    signatures = {
        "mpg123_init": (ctypes.c_int,),
        "mpg123_exit": (None,),
        "mpg123_new": (ptr, ctypes.c_char_p, intp),
        "mpg123_delete": (None, ptr),
        "mpg123_open": (ctypes.c_int, ptr, ctypes.c_char_p),
        "mpg123_scan": (ctypes.c_int, ptr),
        "mpg123_getformat": (ctypes.c_int, ptr, ctypes.POINTER(ctypes.c_long), intp, intp),
        length_name: (ctypes.c_int64 if length_name.endswith("_64") else ctypes.c_long, ptr),
    }
    for name, (result, *arguments) in signatures.items():
        function = getattr(lib, name)
        function.restype = result
        function.argtypes = arguments

    if lib.mpg123_init() != 0:
        raise RuntimeError("Could not initialize libmpg123")
    try:
        error = ctypes.c_int()
        handle = lib.mpg123_new(None, ctypes.byref(error))
        if not handle:
            raise RuntimeError("Could not open libmpg123 decoder (%d)" % error.value)
        try:
            if lib.mpg123_open(handle, os.fsencode(path)) != 0 or lib.mpg123_scan(handle) != 0:
                raise ValueError("Could not scan %s" % path.name)
            rate = ctypes.c_long()
            channels = ctypes.c_int()
            encoding = ctypes.c_int()
            if lib.mpg123_getformat(handle, ctypes.byref(rate), ctypes.byref(channels),
                                    ctypes.byref(encoding)) != 0 or rate.value <= 0:
                raise ValueError("Could not read the sample rate of %s" % path.name)
            return round(getattr(lib, length_name)(handle) * 1000 / rate.value)
        finally:
            lib.mpg123_delete(handle)
    finally:
        lib.mpg123_exit()


def index_tracks(folder):
    probe_mp3 = probe_ffmpeg if shutil.which("ffprobe") else probe_mpg123
    files = sorted(folder.iterdir(), key=lambda path: (path.name.casefold(), path.name))

    tracks = []
    for path in files:
        suffix = path.suffix.casefold()
        if path.name.startswith(".") or suffix not in AUDIO_SUFFIXES or not path.is_file():
            continue
        duration_ms = probe_midi(path) if suffix in MIDI_SUFFIXES else probe_mp3(path)
        if duration_ms <= 0:
            raise ValueError("%s has no playable duration" % path.name)
        tracks.append(dict(audio=path.name, duration_ms=duration_ms))

    if not tracks:
        raise ValueError("No MP3 or MIDI files in %s" % folder)
    return tracks


def select_track(tracks, elapsed_ms, random_start=False):
    total_ms = sum(track["duration_ms"] for track in tracks)
    if total_ms <= 0:
        raise ValueError("The music channel has no playable tracks")
    position = random.randrange(total_ms) if random_start else max(0, elapsed_ms) % total_ms
    for index, track in enumerate(tracks):
        if position < track["duration_ms"]:
            return dict(track, index=index, offset_ms=position, total_ms=total_ms)
        position -= track["duration_ms"]


def elapsed_since_epoch(state):
    for line in state.read_text(encoding="utf-8").splitlines():
        if line.startswith("epoch\t"):
            return int((time.time() - float(line.split("\t", 1)[1])) * 1000)
    raise ValueError("Broadcast epoch missing from %s" % state)



def slideshow_images(folder, fallback=STOCK_IMAGE):
    return sorted(
        (path for path in folder.iterdir()
         if path.suffix.casefold() in IMAGE_SUFFIXES and path.is_file()),
        key=lambda path: (path.name.casefold(), path.name),
    ) or [fallback]


SLIDE_SECONDS = 20.0
ART_BANK_SETTLE = 0.035
ART_BASE = 0x30E80000
ART_STRIDE = 0x50000
COMPACT_CABINET_BASE = 0x31000000
COMPACT_SLOT_BYTES = 0x100000
COMPACT_CABINET_NAMES = ("cabinet", "wood", "portable", "vhs", "sony")
COMPACT_ART_BASE = 0x31500000
COMPACT_ART_SIZE = (640, 480)
TRINITRON_CABINET_BASE = 0x31700000
TRINITRON_CABINET_FILE = "trinitron-720.raw"
TRINITRON_ART_BASE = 0x31900000
TRINITRON_ART_SIZE = (720, 480)
XBR_CABINET_FILE = "trinitron-xbr-1989.raw"
XBR_CABINET_BASE = 0x31B00000
XBR_EXTRA_CABINET_BASE = 0x35800000
XBR_GAME_CABINET_BASE = 0x36800000
XBR_ARCADE_CABINET_BASE = 0x37200000
XBR_CLASSIC_ARCADE_CABINET_BASE = 0x37C00000
XBR_CABINET_SIZE = (1024, 720)
XBR_SLOT_BYTES = 0x200000
XBR_GALLERY_FILES = (
    XBR_CABINET_FILE,
    "zenith-space-command.raw",
    "rca-colortrak-2000.raw",
    "sharp-linytron.raw",
    "panasonic-superflat.raw",
    "jvc-d-series.raw",
)
XBR_EXTRA_GALLERY_FILES = (
    "midcentury-1950s.raw",
    "sony-pvm-1990s.raw",
    "sears-color-1984.raw",
    "weyland-yutani.raw",
)
XBR_GAME_GALLERY_FILES = tuple(name + ".raw" for name in GAME_CABINETS)
XBR_ARCADE_GALLERY_FILES = tuple(name + ".raw" for name in ARCADE_CABINETS)
XBR_CLASSIC_ARCADE_GALLERY_FILES = tuple(name + ".raw" for name in CLASSIC_ARCADE_CABINETS)
NATIVE_CABINETS = {
    "load-trinitron": (TRINITRON_CABINET_BASE, (960, 624), 0xCF),
    "load-xbr": (XBR_CABINET_BASE, XBR_CABINET_SIZE, 0xD1),
}


def write_cabinet_frames(base, stride, frames):
    memory = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    try:
        length = (len(frames) - 1) * stride + len(frames[-1])
        with mmap.mmap(memory, length, offset=base) as slots:
            for slot, frame in enumerate(frames):
                offset = slot * stride
                slots[offset:offset + len(frame)] = frame
    finally:
        os.close(memory)


def load_compact_cabinets(folder, tty):
    frames = [(folder / (name + ".raw")).read_bytes() for name in COMPACT_CABINET_NAMES]
    if any(len(frame) != 832 * 624 * 2 for frame in frames):
        raise ValueError("Expected five 832x624 ARGB1555 cabinet files")
    write_cabinet_frames(COMPACT_CABINET_BASE, COMPACT_SLOT_BYTES, frames)
    notify_core(tty, 0xCE)


def native_cabinet_pixels(path, size):
    frame = path.read_bytes()
    width, height = size
    if len(frame) != width * height * 2:
        raise ValueError("Expected a %dx%d ARGB1555 cabinet file at %s" % (width, height, path))
    return frame


def load_native_cabinet(path, tty, base, size, ready_code):
    frame = native_cabinet_pixels(path, size)
    write_cabinet_frames(base, len(frame), (frame,))
    notify_core(tty, ready_code)


def load_xbr_gallery(folder, tty):
    frames = [native_cabinet_pixels(folder / filename, XBR_CABINET_SIZE)
              for filename in XBR_GALLERY_FILES]
    write_cabinet_frames(XBR_CABINET_BASE, XBR_SLOT_BYTES, frames)
    codes = bytearray((0xD2,))
    notify_core(tty, 0xD2)
    for names, base, code in (
        (XBR_EXTRA_GALLERY_FILES, XBR_EXTRA_CABINET_BASE, 0xD3),
        (XBR_GAME_GALLERY_FILES, XBR_GAME_CABINET_BASE, 0xD9),
        (XBR_ARCADE_GALLERY_FILES, XBR_ARCADE_CABINET_BASE, 0xDA),
        (XBR_CLASSIC_ARCADE_GALLERY_FILES, XBR_CLASSIC_ARCADE_CABINET_BASE, 0xDB),
    ):
        paths = [folder / name for name in names]
        if not all(path.is_file() for path in paths):
            break
        try:
            frames = [native_cabinet_pixels(path, XBR_CABINET_SIZE) for path in paths]
            write_cabinet_frames(base, XBR_SLOT_BYTES, frames)
        except (OSError, ValueError) as error:
            print("Could not load the remaining cabinets: %s" % error, file=sys.stderr, flush=True)
            break
        notify_core(tty, code)
        codes.append(code)
    return codes.hex()


class Slideshow:
    def __init__(self, images, slots, tty, native_slots=(), fallback=STOCK_IMAGE):
        self.images = images
        self.slots = slots
        self.native_slots = native_slots
        self.fallback = fallback
        self.tty = tty
        self.artwork = Artwork()
        self.index = None
        self.bank = 0
        self.deadline = 0.0
        self.last_display = 0.0

    def show_due(self):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            self.advance(1)

    def key(self, command):
        if command in (b"n", b"p"):
            self.advance(1 if command == b"n" else -1)

    def advance(self, direction):
        if self.index is None:
            index = 0
        elif len(self.images) == 1:
            return
        else:
            index = (self.index + direction) % len(self.images)

        while True:
            path = self.images[index]
            try:
                pixels = self.artwork.pixels(path)
                native_pixels = [
                    self.artwork.pixels(path, *size, pixel_aspect=1, upscale=False)
                    for _, size in self.native_slots
                ]
            except (OSError, ValueError) as error:
                if path == self.fallback:
                    raise
                print("Skipping artwork: %s" % error, file=sys.stderr, flush=True)
                self.images.pop(index)
                if not self.images:
                    self.images.append(self.fallback)
                if direction < 0:
                    index -= 1
                index %= len(self.images)
            else:
                break

        # Give the core time to retire the outgoing bank during rapid key presses.
        time.sleep(max(0, self.last_display + ART_BANK_SETTLE - time.monotonic()))
        start = self.bank * ART_STRIDE
        self.slots[start:start + len(pixels)] = pixels
        for (slots, _), frame in zip(self.native_slots, native_pixels):
            start = self.bank * COMPACT_SLOT_BYTES
            slots[start:start + len(frame)] = frame
        notify_core(self.tty, 0xCC + self.bank)
        print("Slide %s" % path.name, flush=True)
        self.bank ^= 1
        self.index = index
        self.last_display = time.monotonic()
        self.deadline = self.last_display + SLIDE_SECONDS if len(self.images) > 1 else None


class TrackList:
    def __init__(self, tracks, layouts, publish):
        self.names = [self.display_name(track["audio"]) for track in tracks]
        self.layouts = layouts
        self.publish = publish
        self.font = tuple(int(line, 2) for line in FONT.read_text(encoding="ascii").splitlines()
                          if line.strip() and not line.startswith("//"))
        self.cursor = None
        self.playing = None
        self.choice = None
        self.shuffle = False
        self.shuffle_pending = False
        self.upcoming = []
        self.bank_selections = [None, None]
        self.glyphs = {}

    @staticmethod
    def display_name(name):
        # The shared bitmap font uses ASCII. Keep accented letters legible and
        # show a replacement character for text outside its character set.
        name = "".join(char for char in unicodedata.normalize("NFKD", name)
                       if not unicodedata.combining(char))
        return "".join(char if 32 <= ord(char) < 127 else "?" for char in name)

    def keys(self, port):
        old_cursor, old_shuffle = self.cursor, self.shuffle
        while True:
            try:
                command = port.recv(8)
            except BlockingIOError:
                break
            if command == b"p":
                self.cursor = max(0, self.cursor - 1)
            elif command == b"n":
                self.cursor = min(len(self.names) - 1, self.cursor + 1)
            elif command == b"play":
                self.choice = self.cursor
                self.shuffle_pending = False
            elif command == b"shuffle":
                self.shuffle = not self.shuffle
                self.shuffle_pending = self.shuffle
                self.upcoming.clear()
                if self.shuffle:
                    self.choice = None
        if (self.cursor, self.shuffle) != (old_cursor, old_shuffle):
            self.paint()

    def next_track(self, current):
        if not self.shuffle:
            return (current + 1) % len(self.names)
        if not self.upcoming:
            self.upcoming = [index for index in range(len(self.names)) if index != current]
            random.shuffle(self.upcoming)
        return self.upcoming.pop() if self.upcoming else current

    def take_choice(self):
        if self.shuffle_pending:
            self.shuffle_pending = False
            self.cursor = self.next_track(self.playing)
            return self.cursor
        choice, self.choice = self.choice, None
        return choice

    def on_track(self, index):
        if index in self.upcoming:
            self.upcoming.remove(index)
        if self.cursor == self.playing:
            self.cursor = index
        self.playing = index
        self.paint()

    def paint(self):
        self.publish(self.updates)

    def updates(self, bank):
        previous = self.bank_selections[bank]
        self.bank_selections[bank] = self.cursor, self.playing, self.shuffle
        return (tuple(self.regions(width, height, previous)) for width, height in self.layouts)

    def glyph_rows(self, ink, paper, scale):
        key = ink, paper, scale
        if key not in self.glyphs:
            patterns = tuple(b"".join((ink if mask & (16 >> column) else paper) * scale
                                      for column in range(5)) + paper * scale
                             for mask in range(32))
            self.glyphs[key] = tuple(
                tuple(patterns[self.font[char * 8 + row] & 31] for char in range(32, 127))
                for row in range(7)
            )
        return self.glyphs[key]

    def regions(self, width, height, previous):
        scale = 2 if width >= 640 else 1
        margin = 13 * scale
        stride = width * 2
        columns = (width - 2 * margin) // (6 * scale)
        background = b"\x44\x84"
        highlight = b"\x0e\x91"
        panel = b"\xa8\x88"
        text_color = b"\x9e\xf7"
        muted = b"\x38\xd7"
        cyan = b"\x5f\xc7"
        old_cursor, old_playing, old_shuffle = previous or (None, None, None)

        def draw(frame, top, label, ink, paper):
            if len(label) > columns:
                label = label[:columns - 3] + "..."
            codes = [ord(char) - 32 for char in label]
            for y, glyphs in enumerate(self.glyph_rows(ink, paper, scale)):
                row = b"".join(glyphs[code] for code in codes)
                for replica in range(scale):
                    start = (top + y * scale + replica) * stride + 2 * margin
                    frame[start:start + len(row)] = row

        footer = height - 15 * scale
        top = 37 * scale
        step = 11 * scale
        page_size = (footer - top - 4 * scale) // step
        page_start = self.cursor // page_size * page_size
        if previous is None:
            yield 0, background * width * height

        if self.playing != old_playing:
            header = bytearray(panel * width * 30 * scale)
            draw(header, 7 * scale, "FM MIDI", cyan, panel)
            draw(header, 19 * scale, "Playing: " + self.names[self.playing], text_color, panel)
            yield 0, header

        if old_cursor is None or old_cursor // page_size != self.cursor // page_size:
            changed = range(page_start, page_start + page_size)
        else:
            changed = sorted({index for index in (self.cursor, old_cursor, self.playing, old_playing)
                              if index is not None and page_start <= index < page_start + page_size
                              and ((index == self.cursor) != (index == old_cursor) or
                                   (index == self.playing) != (index == old_playing))})
        for index in changed:
            y = top + (index - page_start) * step - scale
            row = bytearray(background * width * step)
            if index < len(self.names):
                paper = highlight if index == self.cursor else background
                if index == self.cursor:
                    row[:9 * stride * scale] = highlight * width * (9 * scale)
                marker = "> " if index == self.playing else "  "
                draw(row, scale, marker + self.names[index], cyan if index == self.playing else text_color, paper)
            yield y * stride, row

        if self.cursor != old_cursor or self.shuffle != old_shuffle:
            status = bytearray(panel * width * (height - footer))
            controls = "PGUP/PGDN SELECT  ENTER PLAY  R SHUFFLE"
            if self.shuffle:
                controls += " ON"
            position = f"{self.cursor + 1}/{len(self.names)}"
            draw(status, 4 * scale, controls.ljust(columns - len(position)) + position, muted, panel)
            yield footer * stride, status


class MusicPlayer:
    def __init__(self, midi):
        self.midi = midi
        command = ([sys.executable, str(Path(__file__).with_name("retrotv_midi.py"))] if midi
                   else ["mpg123", "-R", "-o", "alsa"])
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        self.events = selectors.DefaultSelector()
        self.events.register(self.process.stdout, selectors.EVENT_READ, "player")
        self.player_output = b""
        self.control_output = b""
        self.controls = []
        self.slideshow = None
        self.track_list = None
        self.paused = False
        self.muted = False

    def send(self, command):
        self.process.stdin.write(os.fsencode(command) + b"\n")
        self.process.stdin.flush()

    def events_for(self, timeout):
        for key, _ in self.events.select(timeout):
            if key.data == "slideshow":
                self.slideshow.key(key.fileobj.recv(8))
                continue
            if key.data == "track-list":
                self.track_list.keys(key.fileobj)
                continue
            data = os.read(key.fd, 65536)
            if key.data == "player":
                if not data:
                    raise RuntimeError("Music player closed its control stream")
                messages = (self.player_output + data).split(b"\n")
                self.player_output = messages.pop()
                for message in messages:
                    if message.startswith(b"@E"):
                        raise RuntimeError(os.fsdecode(message))
                    if message.startswith((b"@P ", b"@J ")):
                        yield message
            else:
                controls = (self.control_output + data).split(b"\n")
                self.control_output = controls.pop()
                self.controls.extend(controls)

    def wait_for(self, expected):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if any(message.startswith(expected) for message in list(self.events_for(max(0, deadline - time.monotonic())))):
                return
        raise RuntimeError("Music player did not reply to %s" % os.fsdecode(expected))

    def queue(self, path, offset_ms):
        if "\n" in str(path) or "\r" in str(path):
            raise ValueError("Track path contains a line break")
        self.send("LOADPAUSED " + str(path.resolve()))
        self.wait_for(b"@P 1")
        if self.midi and offset_ms > 0:
            self.send("JUMP %.3fs" % (offset_ms / 1000))
            self.wait_for(b"@J ")
        elif not self.midi and offset_ms >= 1000:
            self.send("JUMP %ds" % (offset_ms // 1000))
            self.wait_for(b"@J ")

    def set_mute(self, message):
        self.muted = message == b"mute"
        self.send("VOLUME %d" % (0 if self.muted else 100))

    def play_until_next(self, duration_ms, track_index):
        slideshow = self.slideshow
        list(self.events_for(0))
        for message in self.controls:
            if message in (b"mute", b"unmute"):
                self.set_mute(message)
        self.controls = [message for message in self.controls if message not in (b"mute", b"unmute")]
        self.send("PAUSE")
        report_loading("ready")
        self.paused = False
        deadline = time.monotonic() + duration_ms / 1000 + 2
        remaining = 0.0
        while True:
            now = time.monotonic()
            timeout = None if self.paused else max(0, deadline - now)
            if slideshow is not None and slideshow.deadline is not None:
                slide_timeout = max(0, slideshow.deadline - now)
                timeout = slide_timeout if timeout is None else min(timeout, slide_timeout)
            messages = list(self.events_for(0 if self.controls else timeout))
            messages.extend(self.controls)
            self.controls.clear()
            choice = self.track_list.take_choice() if self.track_list is not None else None
            if choice is not None:
                self.controls.extend(message for message in messages if message in (b"mute", b"unmute"))
                return choice - track_index
            for message in messages:
                if message == b"@P 0" or message == b"next":
                    return self.advance_step(track_index)
                if message == b"previous":
                    return -1
                if message == b"pause":
                    self.send("PAUSE")
                    if self.paused:
                        deadline = time.monotonic() + remaining
                    else:
                        remaining = max(0, deadline - time.monotonic())
                    self.paused = not self.paused
                if message in (b"mute", b"unmute"):
                    self.set_mute(message)
            if slideshow is not None:
                slideshow.show_due()
            if not self.paused and time.monotonic() >= deadline:
                print("Music track exceeded its indexed duration", file=sys.stderr, flush=True)
                return self.advance_step(track_index)

    def advance_step(self, track_index):
        return self.track_list.next_track(track_index) - track_index if self.track_list is not None else 1

    def close(self):
        self.events.close()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()


def notify_core(tty, code):
    with tty.open("ab", buffering=0) as port:
        port.write(bytes((code,)))
    if code in (0xCC, 0xCD):
        artwork_ready()


def open_art_buffers(stack, folder):
    memory = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    stack.callback(os.close, memory)
    slots = stack.enter_context(mmap.mmap(memory, 2 * ART_STRIDE, offset=ART_BASE))

    # Let the core retire the preceding bank before reusing bank 0.
    time.sleep(ART_BANK_SETTLE)
    cabinet_folder = folder.parent.parent / "compact"
    native_slots = []
    for filenames, base, size in (
        (("cabinet.raw",), COMPACT_ART_BASE, COMPACT_ART_SIZE),
        ((TRINITRON_CABINET_FILE, XBR_CABINET_FILE), TRINITRON_ART_BASE, TRINITRON_ART_SIZE),
    ):
        if any((cabinet_folder / filename).is_file() for filename in filenames):
            layout_slots = stack.enter_context(mmap.mmap(
                memory, 2 * COMPACT_SLOT_BYTES, offset=base))
            native_slots.append((layout_slots, size))
    return slots, native_slots


def open_slideshow(stack, args, fallback=STOCK_IMAGE, shuffle=False):
    slots, native_slots = open_art_buffers(stack, args.folder)
    images = slideshow_images(args.folder, fallback)
    if shuffle:
        random.shuffle(images)
    slideshow = Slideshow(images, slots, args.tty, native_slots, fallback)
    slideshow.show_due()
    return slideshow


def play_slideshow(args):
    with contextlib.ExitStack() as stack:
        port = stack.enter_context(open_image_controls(SLIDESHOW_CONTROL))
        controls = stack.enter_context(selectors.DefaultSelector())
        controls.register(port, selectors.EVENT_READ)
        fallback = STOCK_TEST_CARD if args.command == "testcards" else STOCK_IMAGE
        slideshow = open_slideshow(stack, args, fallback)
        while True:
            timeout = None if slideshow.deadline is None else max(0, slideshow.deadline - time.monotonic())
            if controls.select(timeout):
                slideshow.key(port.recv(8))
            else:
                slideshow.show_due()


def play_test_card(args):
    with contextlib.ExitStack() as stack:
        open_slideshow(stack, args, STOCK_TEST_CARD, shuffle=True)
        time.sleep(args.seconds)


def open_art_display(stack, args, *, partial=False):
    slots, native_slots = open_art_buffers(stack, args.folder)
    layouts = [(GLASS_WIDTH, GLASS_HEIGHT), *(size for _, size in native_slots)]
    banks = [(slots, ART_STRIDE), *((slot, COMPACT_SLOT_BYTES) for slot, _ in native_slots)]
    bank = 0
    last_display = 0.0

    def publish(frames):
        nonlocal bank, last_display
        updates = tuple(frames(bank)) if partial else tuple(((0, frame),) for frame in frames)
        time.sleep(max(0, last_display + ART_BANK_SETTLE - time.monotonic()))
        for (slot, stride), regions in zip(banks, updates):
            for offset, pixels in regions:
                start = bank * stride + offset
                slot[start:start + len(pixels)] = pixels
        notify_core(args.tty, 0xCC + bank)
        bank ^= 1
        last_display = time.monotonic()

    return layouts, publish


def play_screenshots(args):
    from retrotv_screenshots import Gallery

    artwork = Artwork()
    with contextlib.ExitStack() as stack:
        layouts, publish = open_art_display(stack, args)

        def load(path):
            return (artwork.pixels(path, upscale=False), *(
                artwork.pixels(path, *size, pixel_aspect=1, upscale=False)
                for size in layouts[1:]))

        Gallery(args.folder, layouts, load, publish).run()


def play_channel(args, tracks, elapsed_ms):
    selected = select_track(tracks, elapsed_ms, args.random)
    track_index, offset_ms = selected["index"], selected["offset_ms"]
    player = None
    try:
        with contextlib.ExitStack() as stack:
            control = os.open(args.control, os.O_RDWR | os.O_NONBLOCK)
            stack.callback(os.close, control)
            track_list = slideshow = None
            if args.folder.name == TRACK_LIST_CHANNEL:
                port = stack.enter_context(open_image_controls(TRACK_LIST_CONTROL))
                port.setblocking(False)
                layouts, publish = open_art_display(stack, args, partial=True)
                track_list = TrackList(tracks, layouts, publish)
                track_list.on_track(track_index)
                display_event = "track-list"
            else:
                port = stack.enter_context(open_image_controls(SLIDESHOW_CONTROL))
                slideshow = open_slideshow(stack, args)
                display_event = "slideshow"
            while True:
                track = tracks[track_index]
                path = args.folder / track["audio"]
                midi = path.suffix.casefold() in MIDI_SUFFIXES
                if player is None or player.midi != midi:
                    previous, player = player, None
                    if previous is not None:
                        previous.close()
                    player = MusicPlayer(midi)
                    player.slideshow = slideshow
                    player.track_list = track_list
                    player.events.register(control, selectors.EVENT_READ, "control")
                    player.events.register(port, selectors.EVENT_READ, display_event)
                    if previous is not None:
                        player.controls.extend(previous.controls)
                        player.control_output = previous.control_output
                        if previous.muted:
                            player.controls.insert(0, b"mute")
                player.queue(path, offset_ms)
                if track_list is not None and track_list.playing != track_index:
                    track_list.on_track(track_index)
                print("Music %s +%dms" % (track["audio"], offset_ms), flush=True)
                step = player.play_until_next(track["duration_ms"] - offset_ms, track_index)
                player.send("STOP")
                player.wait_for(b"@P 0")
                track_index = (track_index + step) % len(tracks)
                offset_ms = 0
    finally:
        if player is not None:
            player.close()


def stop_worker(_signum, _frame):
    raise SystemExit(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("index", help="Read track durations and write music.json")
    build.add_argument("folder", type=Path)
    plan = commands.add_parser("plan", help="Select the current track from music.json")
    plan.add_argument("folder", type=Path)
    cabinets = commands.add_parser("load-cabinets", help="Load the compact cabinet frames into MiSTer DDR")
    cabinets.add_argument("folder", type=Path)
    cabinets.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    for name in NATIVE_CABINETS:
        cabinet = commands.add_parser(name, help="Load a native cabinet bezel into MiSTer DDR")
        cabinet.add_argument("path", type=Path)
        cabinet.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    gallery = commands.add_parser("load-xbr-gallery", help="Load the F4 cabinet gallery into MiSTer DDR")
    gallery.add_argument("folder", type=Path)
    gallery.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    slides = commands.add_parser("slideshow", help="Display a folder of images without audio")
    slides.add_argument("folder", type=Path)
    slides.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    cards = commands.add_parser("testcards", help="Play the Channel 0 slideshow")
    cards.add_argument("folder", type=Path)
    cards.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    card = commands.add_parser("test-card", help="Show one random test card for a movie break")
    card.add_argument("folder", type=Path)
    card.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    card.add_argument("--seconds", type=float, required=True)
    shots = commands.add_parser("screenshots", help="View and manage RetroTV screenshots")
    shots.add_argument("folder", type=Path)
    shots.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    live = commands.add_parser("live", help="Play a streaming channel")
    live.add_argument("folder", type=Path)
    live.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    terminal = commands.add_parser("telnet", help="Open the interactive Telnet channel")
    terminal.add_argument("folder", type=Path)
    terminal.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    play = commands.add_parser("play", help="Play an indexed music channel on MiSTer")
    play.add_argument("folder", type=Path)
    play.add_argument("--control", type=Path, required=True)
    play.add_argument("--tty", type=Path, default=Path("/dev/ttyS1"))
    for command in (plan, play):
        position = command.add_mutually_exclusive_group()
        position.add_argument("--random", action="store_true")
        position.add_argument("--elapsed-ms", type=int)
        command.add_argument("--state", type=Path, default=Path("/tmp/retrotv-broadcast"))
    args = parser.parse_args()
    try:
        if args.command == "load-xbr-gallery":
            print(load_xbr_gallery(args.folder, args.tty))
            return 0
        if args.command in NATIVE_CABINETS:
            load_native_cabinet(args.path, args.tty, *NATIVE_CABINETS[args.command])
            return 0
        if args.command == "load-cabinets":
            load_compact_cabinets(args.folder, args.tty)
            return 0
        if args.command == "live":
            from retrotv_live import LiveFrames, play as play_live

            marker = (args.folder / ".retrotv-live").read_text(encoding="utf-8").strip()
            signal.signal(signal.SIGTERM, stop_worker)
            with contextlib.ExitStack() as stack:
                layouts, publish = open_art_display(stack, args, partial=True)
                live_frames = None if os.environ.get("RETROTV_LIVE_RGB") == "1" else LiveFrames(stack, args.tty)
                if marker.startswith("youtube:"):
                    from retrotv_youtube import play as play_youtube

                    play_youtube(marker.removeprefix("youtube:"), layouts, publish, live_frames)
                else:
                    play_live(layouts, publish, live_frames)
            return 0
        if args.command == "telnet":
            from retrotv_telnet import play as play_terminal

            signal.signal(signal.SIGTERM, stop_worker)
            with contextlib.ExitStack() as stack:
                layouts, publish = open_art_display(stack, args, partial=True)
                play_terminal(layouts, publish, ART_BANK_SETTLE, args.folder)
            return 0
        if args.command in {"slideshow", "screenshots", "testcards", "test-card"}:
            signal.signal(signal.SIGTERM, stop_worker)
            if args.command == "screenshots":
                play_screenshots(args)
            elif args.command == "test-card":
                play_test_card(args)
            else:
                play_slideshow(args)
            return 0
        manifest = args.folder / "music.json"
        if args.command == "index":
            tracks = index_tracks(args.folder)
            with tempfile.NamedTemporaryFile(dir=args.folder, prefix=".music-", delete=False) as output:
                temporary = Path(output.name)
                try:
                    output.write((json.dumps(tracks, indent=2) + "\n").encode("utf-8"))
                    output.close()
                    temporary.replace(manifest)
                finally:
                    if temporary.exists():
                        temporary.unlink()
        else:
            tracks = json.loads(manifest.read_text(encoding="utf-8"))
            elapsed_ms = args.elapsed_ms
            if elapsed_ms is None:
                elapsed_ms = 0 if args.random else elapsed_since_epoch(args.state)
            if args.command == "play":
                signal.signal(signal.SIGTERM, stop_worker)
                play_channel(args, tracks, elapsed_ms)
            else:
                track = select_track(tracks, elapsed_ms, args.random)
                first_slide = slideshow_images(args.folder)[0]
                track["image"] = str(STOCK_IMAGE) if first_slide == STOCK_IMAGE else first_slide.name
                print(json.dumps(track))
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, "%s\n" % error)


if __name__ == "__main__":
    main()
