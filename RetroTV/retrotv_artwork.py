"""Decode JPEG and PNG artwork using the MiSTer's existing Imlib2 library."""

import array
import ctypes
import os
import sys

GLASS_WIDTH, GLASS_HEIGHT = 428, 379
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


# Lookup tables for the low and high bytes of an opaque ARGB1555 pixel.
BLUE_LOW = bytes(value >> 3 for value in range(256))
GREEN_LOW = bytes(((value >> 3) & 7) << 5 for value in range(256))
GREEN_HIGH = bytes(value >> 6 for value in range(256))
RED_HIGH = bytes(0x80 | ((value >> 3) << 2) for value in range(256))


def merge_byte_planes(left, right):
    # Use a bulk OR rather than visiting each byte in Python.
    combined = int.from_bytes(left, "little") | int.from_bytes(right, "little")
    return combined.to_bytes(len(left), "little")


def pack_opaque_pixels(rgba, count):
    pixels = ctypes.string_at(rgba, count * 4)
    if sys.byteorder == "big":
        alpha, red, green, blue = (pixels[offset::4] for offset in range(4))
    else:
        blue, green, red, alpha = (pixels[offset::4] for offset in range(4))
    if alpha.count(255) != count:
        return None
    packed = bytearray(count * 2)
    packed[::2] = merge_byte_planes(blue.translate(BLUE_LOW), green.translate(GREEN_LOW))
    packed[1::2] = merge_byte_planes(red.translate(RED_HIGH), green.translate(GREEN_HIGH))
    return packed


class Artwork:
    """Decode and pack artwork for the MiSTer scene and slideshow buffers."""

    def __init__(self):
        self.lib = ctypes.CDLL("libImlib2.so.1")
        signatures = {
            "imlib_load_image": (ctypes.c_void_p, ctypes.c_char_p),
            "imlib_load_image_immediately": (ctypes.c_void_p, ctypes.c_char_p),
            "imlib_context_set_image": (None, ctypes.c_void_p),
            "imlib_image_get_width": (ctypes.c_int,),
            "imlib_image_get_height": (ctypes.c_int,),
            "imlib_create_cropped_scaled_image": (ctypes.c_void_p, *([ctypes.c_int] * 6)),
            "imlib_image_get_data_for_reading_only": (ctypes.POINTER(ctypes.c_uint32),),
            "imlib_free_image": (None,),
        }
        for name, (result, *arguments) in signatures.items():
            function = getattr(self.lib, name)
            function.restype = result
            function.argtypes = arguments

    def pixels(self, path, frame_width=GLASS_WIDTH, frame_height=GLASS_HEIGHT,
               pixel_aspect=32 / 27, upscale=True, pixel_limit=None):
        load = self.lib.imlib_load_image if pixel_limit is not None else self.lib.imlib_load_image_immediately
        source = load(os.fsencode(path))
        if not source:
            raise ValueError("Could not decode artwork: %s" % path)
        self.lib.imlib_context_set_image(source)
        try:
            width = self.lib.imlib_image_get_width()
            height = self.lib.imlib_image_get_height()
            if pixel_limit is not None and not 0 < width * height <= pixel_limit:
                raise ValueError(f"Unsupported background size {width}x{height} (maximum {pixel_limit:,} pixels)")
            # The core's 720x480 raster is displayed at pixel aspect 32:27.
            scale = min(frame_width * pixel_aspect / width, frame_height / height)
            if not upscale:
                scale = min(scale, 1)
            out_w = max(1, round(width * scale / pixel_aspect))
            out_h = max(1, round(height * scale))
            scaled = self.lib.imlib_create_cropped_scaled_image(0, 0, width, height, out_w, out_h)
        finally:
            self.lib.imlib_free_image()
        if not scaled:
            raise ValueError("Could not scale artwork: %s" % path)

        self.lib.imlib_context_set_image(scaled)
        try:
            rgba = self.lib.imlib_image_get_data_for_reading_only()
            if not rgba:
                raise ValueError("Could not read artwork: %s" % path)
            left = (frame_width - out_w) // 2
            top = (frame_height - out_h) // 2
            packed = pack_opaque_pixels(rgba, out_w * out_h)
            if packed is not None:
                if out_w == frame_width and out_h == frame_height:
                    return packed
                frame = bytearray(b"\x00\x80" * (frame_width * frame_height))
                row_bytes = out_w * 2
                for row in range(out_h):
                    dest = ((top + row) * frame_width + left) * 2
                    src = row * row_bytes
                    frame[dest:dest + row_bytes] = packed[src:src + row_bytes]
                return frame

            # Preserve alpha blending for images with transparent pixels.
            words = array.array("H", [0x8000]) * (frame_width * frame_height)
            for row in range(out_h):
                start = (top + row) * frame_width + left
                source_row = row * out_w
                for col in range(out_w):
                    pixel = rgba[source_row + col]
                    alpha = pixel >> 24
                    red = ((pixel >> 16) & 255) * alpha // 255
                    green = ((pixel >> 8) & 255) * alpha // 255
                    blue = (pixel & 255) * alpha // 255
                    words[start + col] = 0x8000 | ((red >> 3) << 10) | ((green >> 3) << 5) | (blue >> 3)
            if sys.byteorder != "little":
                words.byteswap()
            return words.tobytes()
        finally:
            self.lib.imlib_free_image()
