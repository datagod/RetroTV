"""Receive and play Multiplex.FM HLS on MiSTer."""

from contextlib import ExitStack
import ctypes
import html
import mmap
import os
from pathlib import Path
import pwd
from queue import Empty, Full, Queue
import re
import shutil
import ssl
import subprocess
from threading import Event, Thread
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit
from urllib.request import build_opener, HTTPSHandler, HTTPRedirectHandler, Request

from retrotv_loading import report as report_loading
from retrotv_midi import PcmOutput, RATE
from retrotv_screenshots import FONT

HERE = Path(__file__).resolve().parent
PAGE = "https://readmultiplex.com/x-live.html"
LIVE_PLAYER = "https://studio.x.com/embed/broadcast/"
SOURCE_WIDTH, SOURCE_HEIGHT = 568, 320
WIDTH, HEIGHT, FPS = 320, 180, 15
SOURCE_FPS = 30
LIVE_BASE, LIVE_STRIDE, LIVE_BANKS = 0x38200000, 0x80000, 3
LIVE_BANK_COMMAND = 0xDC
AUDIO_FRAMES = 960
AUDIO_BYTES = AUDIO_FRAMES * 4
OPAQUE = bytes(value | 128 for value in range(256))
BLACK = b"\x00\x80"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, destination):
        return None


def media_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or
            not parsed.hostname.endswith(".video.pscp.tv") or
            parsed.username or parsed.port not in (None, 443)):
        raise ValueError("Unexpected X video host")
    return url


class Multiplex:
    def __init__(self):
        ca = HERE / "retrotv-news-ca.pem"
        context = ssl.create_default_context(cafile=str(ca) if ca.is_file() else None)
        self.http = build_opener(HTTPSHandler(context=context), NoRedirect())

    def read(self, url, limit):
        request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
        with self.http.open(request, timeout=7) as response:
            data = response.read(limit + 1)
        if not data or len(data) > limit:
            raise ValueError("Unexpected response size from live feed")
        return data

    def variant(self):
        page = self.read(PAGE, 200_000).decode("utf-8", "replace")
        broadcast = re.search(r'NIGHTLY_STREAM_URL\s*=\s*"https://x\.com/i/broadcasts/([A-Za-z0-9]+)"', page)
        if not broadcast:
            raise ValueError("No broadcast listed by Multiplex.FM")
        player = self.read(LIVE_PLAYER + broadcast[1], 2_000_000).decode("utf-8", "replace")
        player = html.unescape(player).replace("\\/", "/").replace("\\u0026", "&")
        manifest = re.search(r'https://[A-Za-z0-9.-]+\.video\.pscp\.tv/[^\s"\\<>]*?\.m3u8(?:\?[^\s"\\<>]+)?', player)
        if not manifest:
            raise ValueError("X has no direct video playlist for this broadcast")
        master = media_url(manifest[0])
        lines = self.read(master, 150_000).decode("utf-8").splitlines()
        for info, uri in zip(lines, lines[1:]):
            if info.startswith("#EXT-X-STREAM-INF:") and f"RESOLUTION={SOURCE_WIDTH}x{SOURCE_HEIGHT}," in info:
                parsed = urlsplit(media_url(urljoin(master, uri)))
                query = dict(parse_qsl(parsed.query))
                query["_HLS_skip"] = "YES"
                return parsed._replace(query=urlencode(query)).geturl()
        raise ValueError("The 320p video rendition is unavailable")

    def playlist(self, url):
        playlist = self.read(url, 8_000_000).decode("utf-8")
        if not playlist.startswith("#EXTM3U"):
            raise ValueError("Invalid live playlist")
        if "#EXT-X-ENDLIST" in playlist:
            raise ValueError("The X broadcast has ended")
        if "#EXT-X-KEY:" in playlist or "#EXT-X-MAP:" in playlist:
            raise ValueError("This live stream requires a different video format")
        sequence = re.search(r"^#EXT-X-MEDIA-SEQUENCE:(\d+)", playlist, re.M)
        skip = re.search(r"^#EXT-X-SKIP:SKIPPED-SEGMENTS=(\d+)", playlist, re.M)
        index = (int(sequence[1]) if sequence else 0) + (int(skip[1]) if skip else 0)
        segments = []
        discontinuity = False
        for line in playlist.splitlines():
            if line == "#EXT-X-DISCONTINUITY":
                discontinuity = True
            elif line and not line.startswith("#"):
                segments.append((index, line, discontinuity))
                index += 1
                discontinuity = False
        return segments

    def feed(self, url, into, stop):
        current, last_data = None, time.monotonic()
        with into:
            while not stop.is_set():
                available = self.playlist(url)
                if available and current is not None and current < available[0][0] - 1:
                    raise ValueError("The live feed moved past the local buffer")
                items = available[-2:] if current is None else [item for item in available if item[0] > current]
                for index, uri, discontinuity in items:
                    if stop.is_set():
                        return
                    if discontinuity and current is not None:
                        raise ValueError("The broadcaster restarted the stream")
                    data = self.read(media_url(urljoin(url, uri)), 3_000_000)
                    if data[:1] != b"\x47":
                        raise ValueError("Expected an MPEG transport stream segment")
                    into.write(data)
                    into.flush()
                    current, last_data = index, time.monotonic()
                if time.monotonic() - last_data > 12:
                    raise ValueError("The live feed stopped advancing")
                stop.wait(1.0)


def updates(layouts, frame):
    frame[1::2] = frame[1::2].translate(OPAQUE)
    image = memoryview(frame)
    rows = tuple(image[y*WIDTH*2:(y+1)*WIDTH*2] for y in range(HEIGHT))
    for width, height in layouts:
        half = width < 720
        pic_width, pic_height = (WIDTH // 2, HEIGHT // 2) if half else (WIDTH, HEIGHT)
        left = (width - pic_width) // 2
        top = (height - pic_height) // 2
        # Leave the black margins in DDR and copy only the changing pixels.
        pixels = (row.cast("H")[::2].tobytes() for row in rows[::2]) if half else rows
        yield tuple((((top + y) * width + left) * 2, row) for y, row in enumerate(pixels))


class Picture:
    def __init__(self, layouts, publish, title="MULTIPLEX.FM"):
        self.layouts, self.publish = layouts, publish
        self.title = title
        self.ready = [False, False]
        self.font = [int(line, 2) for line in FONT.read_text(encoding="ascii").splitlines()
                     if line and not line.startswith("//")]

    def render(self, frame):
        def patches(bank):
            for (w, h), rows in zip(self.layouts, updates(self.layouts, frame)):
                if self.ready[bank]:
                    yield rows
                else:
                    full = bytearray(BLACK * w * h)
                    for offset, data in rows:
                        full[offset:offset + len(data)] = data
                    yield ((0, full),)
            self.ready[bank] = True
        self.publish(patches)

    def status(self, message):
        self.ready = [False, False]
        def frames(_bank):
            for width, height in self.layouts:
                panel = b"\x48\x94"
                ink = b"\xff\xff"
                frame = bytearray(panel * width * height)
                for y, text in ((height // 2 - 22, self.title), (height // 2 + 12, message)):
                    left = (width - len(text) * 12) // 2
                    for row in range(7):
                        line = b"".join(
                            b"".join((ink if self.font[ord(char) * 8 + row] & (16 >> col)
                                      else panel) * 2 for col in range(5)) + panel * 2
                            for char in text)
                        for dy in range(2):
                            offset = 2 * ((y + row * 2 + dy) * width + left)
                            frame[offset:offset+len(line)] = line
                yield ((0, frame),)
        self.publish(frames)


class LiveFrames:
    def __init__(self, stack, tty):
        memory = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        stack.callback(os.close, memory)
        self.slots = stack.enter_context(mmap.mmap(memory, LIVE_BANKS * LIVE_STRIDE, offset=LIVE_BASE))
        self.port = stack.enter_context(tty.open("ab", buffering=0))
        self.bank = 0
        self.active = None
        self.reuse_after = [0.] * LIVE_BANKS
        self.max_write = 0.

    def render(self, frame, wait_budget):
        started = time.monotonic()
        wait = self.reuse_after[self.bank] - started
        if wait > wait_budget:
            return False
        if wait > 0:
            time.sleep(wait)
            started = time.monotonic()
        start = self.bank * LIVE_STRIDE
        self.slots[start:start + len(frame)] = frame
        self.port.write(bytes((LIVE_BANK_COMMAND + self.bank,)))
        published = time.monotonic()
        if self.active is not None:
            # The previous page can be scanned until the replacement is
            # latched at a frame boundary on the 30 Hz cabinet raster.
            self.reuse_after[self.active] = published + .045
        self.active = self.bank
        self.bank = (self.bank + 1) % LIVE_BANKS
        self.max_write = max(self.max_write, published - started)
        return True


class Playback:
    def __init__(self, source, url, ffmpeg, picture, live_frames):
        self.source, self.url, self.ffmpeg, self.picture = source, url, ffmpeg, picture
        self.live_frames = live_frames
        self.width, self.height, self.fps = (SOURCE_WIDTH, SOURCE_HEIGHT, SOURCE_FPS) if live_frames else (WIDTH, HEIGHT, FPS)
        self.video_bytes = self.width * self.height * 2
        self.stop = Event()
        self.errors = Queue()
        self.video, self.audio = Queue(64), Queue(140)
        self.audio_clock = (0.0, 0.0, 0.0)
        self.threads = []
        self.frames_shown = self.frames_dropped = 0
        self.max_late = 0.0
        self.bank_drops = 0

    def start(self, action, *args):
        def work():
            try:
                action(*args)
            except Exception as error:
                if not self.stop.is_set():
                    self.errors.put((action.__name__, error))
        thread = Thread(target=work, daemon=True)
        self.threads.append(thread)
        thread.start()

    def check(self):
        try:
            operation, error = self.errors.get_nowait()
        except Empty:
            return
        raise RuntimeError(f"{operation}: {error}") from error

    def reader(self, pipe, length, fifo):
        with pipe:
            index = 0
            while not self.stop.is_set():
                data = pipe.read(length)
                if len(data) < length:
                    raise EOFError("The live decoder stopped producing media")
                while not self.stop.is_set():
                    try:
                        fifo.put((index, data), timeout=.2)
                        break
                    except Full:
                        pass
                index += 1

    def sound(self):
        output = PcmOutput(os.fsencode(os.environ.get("RETROTV_LIVE_PCM", "default")), latency_us=160000)
        buffer_type = ctypes.c_char * AUDIO_BYTES
        try:
            while not self.stop.is_set():
                try:
                    index, data = self.audio.get(timeout=.2)
                except Empty:
                    continue
                samples = buffer_type.from_buffer_copy(data)
                output.write(samples, AUDIO_FRAMES)
                report_loading("ready")
                sent = (index+1) * AUDIO_FRAMES / RATE
                playing = max(0., sent - output.delay_frames() / RATE)
                self.audio_clock = playing, time.monotonic(), sent
        finally:
            output.close()

    def audio_position(self):
        position, sampled, sent = self.audio_clock
        return min(sent, position + time.monotonic() - sampled) if sampled else 0.

    def ffmpeg_args(self, audio_fd):
        if self.live_frames:
            video_filter = (f"fps={self.fps}:start_time=0,scale={self.width}:{self.height}:"
                            "flags=fast_bilinear:out_color_matrix=bt601:out_range=tv,format=yuyv422")
        else:
            video_filter = f"fps={self.fps}:start_time=0,scale={self.width}:{self.height}:flags=fast_bilinear,format=rgb555le"
        return [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "warning", "-threads", "2",
                "-filter_threads", "1", "-probesize", "180000", "-analyzeduration", "500000",
                "-protocol_whitelist", "pipe", "-f", "mpegts", "-i", "pipe:0",
                "-map", "0:v:0", "-an", "-vf", video_filter,
                "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "pipe:1",
                "-map", "0:a:0", "-vn", "-af", "aresample=48000:async=1000:first_pts=0",
                "-ac", "2", "-c:a", "pcm_s16le", "-f", "s16le", f"pipe:{audio_fd}"]

    def render(self, data, wait_budget=.015):
        if self.live_frames:
            return self.live_frames.render(data, wait_budget)
        self.picture.render(bytearray(data))
        return True

    def play(self):
        with ExitStack() as stack:
            audio_fd, audio_out = os.pipe()
            stack.callback(os.close, audio_fd)
            try:
                privileges = {}
                if os.geteuid() == 0:
                    nobody = pwd.getpwnam("nobody")
                    privileges = {"user": nobody.pw_uid, "group": nobody.pw_gid, "extra_groups": []}
                process = subprocess.Popen(self.ffmpeg_args(audio_out), stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, pass_fds=(audio_out,), **privileges)
            finally:
                os.close(audio_out)
            try:
                self.start(self.source.feed, self.url, process.stdin, self.stop)
                self.start(self.reader, process.stdout, self.video_bytes, self.video)
                self.start(self.reader, os.fdopen(os.dup(audio_fd), "rb"), AUDIO_BYTES, self.audio)
                deadline = time.monotonic() + 20
                while self.video.qsize() < 2 * self.fps or self.audio.qsize() < 2 * RATE // AUDIO_FRAMES:
                    self.check()
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Timed out buffering live television")
                    time.sleep(.035)
                self.check()
                _, first_frame = self.video.get_nowait()
                self.render(first_frame)
                if not self.live_frames:
                    # Initialize both legacy picture banks before starting audio.
                    self.render(first_frame)
                self.frames_shown = 1
                self.start(self.sound)
                mode = "YUYV" if self.live_frames else "RGB555"
                print(f"Multiplex.FM playing {self.width}x{self.height} at {self.fps} fps ({mode}) with PCM audio", flush=True)
                started = time.monotonic()
                report = started + 20
                last_frame = started
                while True:
                    self.check()
                    try:
                        index, data = self.video.get(timeout=.15)
                    except Empty:
                        if time.monotonic() - last_frame > 5:
                            raise TimeoutError("Live video buffer ran dry")
                        continue
                    timestamp = index / self.fps
                    while (ahead := timestamp - self.audio_position()) > .007:
                        self.check()
                        if time.monotonic() - last_frame > 5:
                            raise TimeoutError("Live audio clock stalled")
                        time.sleep(min(.014, ahead))
                    late = self.audio_position() - timestamp
                    if late > .075:
                        self.frames_dropped += 1
                    elif not self.render(data, min(.015, .075 - late)):
                        self.frames_dropped += 1
                        self.bank_drops += 1
                    else:
                        self.frames_shown += 1
                        self.max_late = max(self.max_late, self.audio_position() - timestamp)
                        last_frame = time.monotonic()
                    if time.monotonic() >= report:
                        timing = (f", bank busy {self.bank_drops}, max DDR write "
                                  f"{self.live_frames.max_write * 1000:.0f} ms") if self.live_frames else ""
                        print(f"Multiplex.FM {self.frames_shown} frames shown, {self.frames_dropped} dropped, "
                              f"max presentation lag {self.max_late * 1000:.0f} ms{timing}", flush=True)
                        report += 20
            finally:
                self.stop.set()
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=.4)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                for thread in self.threads:
                    thread.join(timeout=.12)


def play(layouts, publish, live_frames):
    picture = Picture(layouts, publish)
    bundled = HERE / "retrotv-ffmpeg"
    ffmpeg = str(bundled) if os.access(bundled, os.X_OK) else shutil.which("ffmpeg")
    if ffmpeg is None:
        picture.status("FFMPEG REQUIRED")
        print("Live TV needs an ARM FFmpeg executable at " + str(bundled), flush=True)
        while True:
            time.sleep(60)
    picture.status("CONNECTING")
    source = Multiplex()
    while True:
        try:
            Playback(source, source.variant(), ffmpeg, picture, live_frames).play()
        except (OSError, RuntimeError, ValueError) as error:
            print("Multiplex.FM reconnecting: " + str(error).splitlines()[0], flush=True)
            report_loading("loading")
            picture.status("WAITING FOR LIVE FEED")
            time.sleep(6)
