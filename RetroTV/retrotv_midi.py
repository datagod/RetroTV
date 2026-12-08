#!/usr/bin/env python3
"""Render Standard MIDI Files with libADLMIDI and send the PCM to ALSA."""

import ctypes
import errno
import math
import os
from pathlib import Path
import select
import sys

MIDI_SUFFIXES = frozenset({".mid", ".midi"})
AUDIO_SUFFIXES = MIDI_SUFFIXES | {".mp3"}
LIBRARY = Path(__file__).with_name("libADLMIDI.so")
RATE = 48000
FRAMES = 512
DOSBOX_OPL3 = 2


def bind(library, signatures):
    for name, (result, *arguments) in signatures.items():
        function = getattr(library, name)
        function.restype = result
        function.argtypes = arguments
    return library


class MidiSynth:
    def __init__(self):
        ptr, integer, number = ctypes.c_void_p, ctypes.c_int, ctypes.c_double
        self.lib = bind(ctypes.CDLL(str(LIBRARY)), {
            "adl_init": (ptr, ctypes.c_long),
            "adl_close": (None, ptr),
            "adl_switchEmulator": (integer, ptr, integer),
            "adl_setNumChips": (integer, ptr, integer),
            "adl_setBank": (integer, ptr, integer),
            "adl_setLoopEnabled": (None, ptr, integer),
            "adl_openFile": (integer, ptr, ctypes.c_char_p),
            "adl_totalTimeLength": (number, ptr),
            "adl_positionSeek": (None, ptr, number),
            "adl_play": (integer, ptr, integer, ctypes.POINTER(ctypes.c_short)),
            "adl_errorInfo": (ctypes.c_char_p, ptr),
        })
        self.player = self.lib.adl_init(RATE)
        if not self.player:
            raise RuntimeError("Could not initialize the MIDI synthesizer")
        try:
            self.check(self.lib.adl_switchEmulator(self.player, DOSBOX_OPL3))
            self.check(self.lib.adl_setNumChips(self.player, 1))
            self.check(self.lib.adl_setBank(self.player, 0))
        except (OSError, RuntimeError):
            self.close()
            raise

    def check(self, result):
        if result < 0:
            error = self.lib.adl_errorInfo(self.player)
            raise RuntimeError(os.fsdecode(error) if error else "MIDI synthesizer failed")

    def load(self, path):
        self.check(self.lib.adl_openFile(self.player, os.fsencode(path)))
        self.lib.adl_setLoopEnabled(self.player, 0)
        duration = self.lib.adl_totalTimeLength(self.player)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError(f"{path.name} has no playable MIDI duration")
        return round(duration * 1000)

    def seek(self, seconds):
        self.lib.adl_positionSeek(self.player, seconds)

    def render(self, pcm):
        samples = self.lib.adl_play(self.player, len(pcm), pcm)
        self.check(samples)
        return samples // 2

    def close(self):
        self.lib.adl_close(self.player)


def probe(path):
    synth = MidiSynth()
    try:
        return synth.load(path)
    finally:
        synth.close()


class PcmOutput:
    def __init__(self, device, latency_us=60000):
        ptr, integer, frames = ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong
        self.lib = bind(ctypes.CDLL("libasound.so.2"), {
            "snd_pcm_open": (integer, ctypes.POINTER(ptr), ctypes.c_char_p, integer, integer),
            "snd_pcm_set_params": (integer, ptr, integer, integer, ctypes.c_uint, ctypes.c_uint,
                                   integer, ctypes.c_uint),
            "snd_pcm_writei": (ctypes.c_long, ptr, ptr, frames),
            "snd_pcm_recover": (integer, ptr, integer, integer),
            "snd_pcm_delay": (integer, ptr, ctypes.POINTER(ctypes.c_long)),
            "snd_pcm_drain": (integer, ptr),
            "snd_pcm_drop": (integer, ptr),
            "snd_pcm_close": (integer, ptr),
            "snd_strerror": (ctypes.c_char_p, integer),
        })
        self.handle = ptr()
        self.check(self.lib.snd_pcm_open(ctypes.byref(self.handle), device, 0, 0))
        try:
            # S16_LE, RW_INTERLEAVED, stereo.
            self.check(self.lib.snd_pcm_set_params(self.handle, 2, 3, 2, RATE, 1, latency_us))
        except OSError:
            self.close()
            raise

    def check(self, result):
        if result < 0:
            raise OSError(-result, os.fsdecode(self.lib.snd_strerror(result)))

    def write(self, buffer, frames):
        written = 0
        while written < frames:
            result = self.lib.snd_pcm_writei(
                self.handle, ctypes.byref(buffer, written * 4), frames - written)
            if result < 0:
                self.check(self.lib.snd_pcm_recover(self.handle, result, 1))
                if result == -errno.EPIPE:
                    print("MIDI ALSA underrun recovered", file=sys.stderr, flush=True)
                continue
            if result == 0:
                raise OSError("ALSA accepted no MIDI samples")
            written += result

    def delay_frames(self):
        delay = ctypes.c_long()
        result = self.lib.snd_pcm_delay(self.handle, ctypes.byref(delay))
        if result == -errno.EPIPE:
            # There is no queued sound. The next write recovers the device.
            return 0
        self.check(result)
        return max(0, delay.value)

    def close(self, drain=False):
        try:
            if drain:
                self.check(self.lib.snd_pcm_drain(self.handle))
            else:
                self.lib.snd_pcm_drop(self.handle)
        finally:
            self.lib.snd_pcm_close(self.handle)


class MidiPlayer:
    """Implement the small remote-control protocol used by the music channel."""

    def __init__(self, device):
        self.synth = MidiSynth()
        self.device = device
        self.output = None
        self.loaded = False
        self.muted = False
        self.pcm = (ctypes.c_short * (FRAMES * 2))()
        self.silence = type(self.pcm)()

    def stop(self, drain=False):
        if self.output is not None:
            output, self.output = self.output, None
            output.close(drain)

    def command(self, line):
        command, _, argument = line.partition(b" ")
        if command == b"LOADPAUSED":
            self.stop()
            self.synth.load(Path(os.fsdecode(argument)))
            self.loaded = True
            print("@P 1", flush=True)
        elif command == b"JUMP":
            self.synth.seek(float(argument.removesuffix(b"s")))
            print("@J 0", flush=True)
        elif command == b"PAUSE" and self.loaded:
            if self.output is None:
                self.output = PcmOutput(self.device)
            else:
                self.stop(drain=True)
        elif command == b"VOLUME":
            self.muted = int(argument) == 0
        elif command == b"STOP":
            self.stop()
            self.loaded = False
            print("@P 0", flush=True)

    def run(self):
        fd = sys.stdin.fileno()
        pending = b""
        while True:
            ready, _, _ = select.select([fd], [], [], 0 if self.output else None)
            if ready:
                data = os.read(fd, 8192)
                if not data:
                    return
                *lines, pending = (pending + data).split(b"\n")
                for line in lines:
                    self.command(line)
            if self.output is None:
                continue
            frames = self.synth.render(self.pcm)
            if frames:
                self.output.write(self.silence if self.muted else self.pcm, frames)
            else:
                self.stop(drain=True)
                self.loaded = False
                print("@P 0", flush=True)

    def close(self):
        try:
            self.stop()
        finally:
            self.synth.close()


def main():
    try:
        player = MidiPlayer(os.fsencode(os.environ.get("RETROTV_MIDI_PCM", "default")))
        try:
            player.run()
        finally:
            player.close()
    except (OSError, RuntimeError, ValueError) as error:
        print("@E " + " ".join(str(error).splitlines()), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
