"""Play a YouTube audio stream over a single thumbnail on RetroTV."""

from contextlib import suppress
import ctypes
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import subprocess
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, Request, build_opener
import ssl

from retrotv_live import (
    AUDIO_BYTES, HEIGHT, HERE, NoRedirect, Picture, SOURCE_HEIGHT, SOURCE_WIDTH, WIDTH,
)
from retrotv_loading import report as report_loading
from retrotv_midi import PcmOutput, RATE

TOOLS = Path("/media/fat/.rtv-yt")
CA = HERE / "retrotv-news-ca.pem"
MEDIA_HOST_SUFFIX = ".googlevideo.com"
MAX_THUMBNAIL = 1024 * 1024


def unprivileged():
    if os.geteuid() != 0:
        return {}
    account = pwd.getpwnam("nobody")
    return {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": []}


def open_https():
    context = ssl.create_default_context(cafile=str(CA) if CA.is_file() else None)
    return build_opener(HTTPSHandler(context=context), NoRedirect())


def resolver_cache(identity):
    parent = Path("/tmp/retrotv-youtube")
    parent.mkdir(mode=0o755, exist_ok=True)
    if parent.is_symlink() or parent.stat().st_uid != os.geteuid():
        raise OSError("Unexpected YouTube cache directory")
    cache = parent / "cache"
    if not cache.exists():
        cache.mkdir(mode=0o700)
        if identity:
            os.chown(cache, identity["user"], identity["group"], follow_symlinks=False)
    return cache


def resolve(video_id, resolver, runtime):
    identity = unprivileged()
    env = dict(os.environ, LD_LIBRARY_PATH=str(TOOLS / "lib"))
    if CA.is_file():
        env.update(SSL_CERT_FILE=str(CA), REQUESTS_CA_BUNDLE=str(CA))
    command = [
        str(resolver), "--ignore-config", "--no-plugin-dirs", "--no-playlist",
        "--cache-dir", str(resolver_cache(identity)), "-4",
        "--js-runtimes", runtime, "--socket-timeout", "6", "--retries", "1",
        "--extractor-retries", "0", "--skip-download", "--dump-json",
        "-f", "ba[vcodec=none][acodec=opus][protocol=https]",
        "https://www.youtube.com/watch?v=" + video_id,
    ]
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
        env=env, cwd=TOOLS, start_new_session=True, **identity,
    ) as resolver_process:
        try:
            stdout, _ = resolver_process.communicate(timeout=95)
        except BaseException:
            # A channel change must also stop the resolver's JavaScript child.
            with suppress(ProcessLookupError):
                os.killpg(resolver_process.pid, signal.SIGKILL)
            raise
    if resolver_process.returncode != 0:
        raise RuntimeError("YouTube could not resolve the audio stream")
    media = json.loads(stdout)
    endpoint = urlsplit(media["url"])
    if (endpoint.scheme != "https" or not endpoint.hostname or
            not endpoint.hostname.endswith(MEDIA_HOST_SUFFIX) or endpoint.username is not None or
            endpoint.port not in (None, 443)):
        raise ValueError("Unexpected YouTube media endpoint")
    return media


def show_cover(http, ffmpeg, video_id, picture, live_frames):
    thumbnail = None
    for name in ("maxresdefault", "hqdefault"):
        try:
            with http.open(f"https://i.ytimg.com/vi/{video_id}/{name}.jpg", timeout=8) as response:
                thumbnail = response.read(MAX_THUMBNAIL + 1)
            break
        except HTTPError as error:
            if error.code != 404:
                raise
    if not thumbnail or len(thumbnail) > MAX_THUMBNAIL:
        raise ValueError("Missing or oversized YouTube thumbnail")
    width, height, pixels = ((SOURCE_WIDTH, SOURCE_HEIGHT, "yuyv422") if live_frames
                             else (WIDTH, HEIGHT, "rgb555le"))
    layout = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:"
              f"out_color_matrix=bt601:out_range=tv,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-loglevel", "error", "-f", "mjpeg", "-i", "pipe:0", "-frames:v", "1",
         "-vf", layout, "-pix_fmt", pixels, "-f", "rawvideo", "pipe:1"],
        input=thumbnail, capture_output=True, timeout=10, **unprivileged(),
    )
    if result.returncode != 0 or len(result.stdout) != width * height * 2:
        raise ValueError("Could not decode the YouTube thumbnail")
    if live_frames:
        if not live_frames.render(result.stdout, .05):
            raise RuntimeError("The display buffer was busy")
    else:
        picture.render(bytearray(result.stdout))


def play_audio(http, ffmpeg, media):
    headers = {key: value for key, value in media["http_headers"].items()
               if key.lower() in {"user-agent", "accept", "referer"}}
    request = Request(media["url"], headers=headers)
    decoder = subprocess.Popen(
        [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "matroska",
         "-i", "pipe:0", "-map", "0:a:0", "-vn", "-threads", "1", "-ac", "2",
         "-ar", str(RATE), "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, **unprivileged(),
    )
    stopping = Event()
    errors = []

    def feed():
        try:
            with decoder.stdin as pipe, http.open(request, timeout=10) as response:
                while not stopping.is_set():
                    chunk = response.read(32768)
                    if not chunk:
                        break
                    pipe.write(chunk)
        except BrokenPipeError:
            pass
        except OSError as error:
            errors.append(error)

    reader = Thread(target=feed, daemon=True)
    output = None
    completed = False
    try:
        reader.start()
        starting_audio = decoder.stdout.read(RATE * 4 * 2)
        if errors:
            raise errors[0]
        if not starting_audio:
            raise RuntimeError("YouTube delivered no audio")
        output = PcmOutput(os.fsencode(os.environ.get("RETROTV_LIVE_PCM", "default")),
                           latency_us=160000)
        for offset in range(0, len(starting_audio), AUDIO_BYTES):
            send_pcm(output, starting_audio[offset:offset + AUDIO_BYTES])
            report_loading("ready")
        while True:
            block = decoder.stdout.read(AUDIO_BYTES)
            if errors:
                raise errors[0]
            if not block:
                break
            send_pcm(output, block)
        if decoder.wait(timeout=3) != 0:
            raise RuntimeError("Audio decoder stopped")
        completed = True
    finally:
        stopping.set()
        try:
            if output is not None:
                output.close(drain=completed)
        finally:
            if decoder.poll() is None:
                decoder.terminate()
                try:
                    decoder.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    decoder.kill()
                    decoder.wait()
            decoder.stdout.close()


def send_pcm(output, block):
    if len(block) % 4:
        raise ValueError("Incomplete stereo audio sample")
    buffer = (ctypes.c_char * len(block)).from_buffer_copy(block)
    output.write(buffer, len(block) // 4)


def play(video_id, layouts, publish, live_frames):
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Expected a YouTube video ID")
    picture = Picture(layouts, publish, title="CINEMOOD")
    bundled = HERE / "retrotv-ffmpeg"
    ffmpeg = str(bundled) if os.access(bundled, os.X_OK) else shutil.which("ffmpeg")
    resolver = TOOLS / "yt-dlp_linux_armv7l"
    node = TOOLS / "node"
    if not ffmpeg:
        picture.status("FFMPEG REQUIRED")
        return
    if not os.access(resolver, os.X_OK) or not os.access(node, os.X_OK):
        picture.status("INSTALL YOUTUBE TOOLS")
        return

    http = open_https()
    picture.status("CONNECTING")
    try:
        show_cover(http, ffmpeg, video_id, picture, live_frames)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"CineMood thumbnail unavailable: {type(error).__name__}", flush=True)
        picture.status("YOUTUBE AUDIO")
    while True:
        try:
            report_loading("loading")
            media = resolve(video_id, resolver, f"node:{node}")
            print(f"CineMood {video_id} streaming audio", flush=True)
            play_audio(http, ffmpeg, media)
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
            print(f"CineMood {video_id} retrying audio: {type(error).__name__}: "
                  + str(error).split("https://")[0].splitlines()[0], flush=True)
            report_loading("loading")
            time.sleep(6)
