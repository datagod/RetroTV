"""Render the F1 channel list into RetroTV's 1080p artwork layer."""

import ctypes
from functools import lru_cache
import os
from pathlib import Path

from retrotv_artwork import Artwork, pack_opaque_pixels
from retrotv_midi import bind

READY = Path("/tmp/retrotv-guide-ready")
PAGE_SIZE = 20
LIST_TOP = 44
ROW_HEIGHT = 19
FOOTER_TOP = LIST_TOP + PAGE_SIZE * ROW_HEIGHT


class GuideArtwork(Artwork):
    def __init__(self):
        super().__init__()
        ptr, num, text = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        bind(self.lib, {
            "imlib_add_path_to_font_path": (None, text),
            "imlib_load_font": (ptr, text),
            "imlib_context_set_font": (None, ptr),
            "imlib_free_font": (None,),
            "imlib_context_set_anti_alias": (None, ctypes.c_char),
            "imlib_context_set_blend": (None, ctypes.c_char),
            "imlib_context_set_color": (None, num, num, num, num),
            "imlib_context_set_cliprect": (None, num, num, num, num),
            "imlib_create_image": (ptr, num, num),
            "imlib_image_set_has_alpha": (None, ctypes.c_char),
            "imlib_image_fill_rectangle": (None, num, num, num, num),
            "imlib_text_draw": (None, num, num, text),
            "imlib_get_text_size": (None, text, ctypes.POINTER(num), ctypes.POINTER(num)),
        })
        self.lib.imlib_add_path_to_font_path(os.fsencode(Path(__file__).with_name("assets")))
        self.font = self.lib.imlib_load_font(b"SourceSans3-Regular/14")
        if not self.font:
            raise ValueError("Could not load the channel guide font")
        self.strip = lru_cache(maxsize=160)(self._strip)

    def close(self):
        self.strip.cache_clear()
        self.lib.imlib_context_set_font(self.font)
        self.lib.imlib_free_font()

    def panel(self, packet, width, height):
        selected, page, footer, *rows = packet.split(b"\n", PAGE_SIZE + 3)
        selected = int(selected)
        if len(rows) > PAGE_SIZE or any(b"\0" in line for line in (page, footer, *rows)):
            raise ValueError("Invalid channel guide page")

        parts = [self.strip("header", page, width, LIST_TOP)]
        parts.extend(self.strip("selected" if index == selected else "row",
                                rows[index] if index < len(rows) else b"", width, ROW_HEIGHT)
                     for index in range(PAGE_SIZE))
        parts.append(self.strip("footer", footer, width, height - FOOTER_TOP))
        return tuple(parts)

    def _strip(self, kind, value, width, height):
        draw = self.lib
        image = draw.imlib_create_image(width, height)
        if not image:
            raise ValueError("Could not create a channel guide frame")
        draw.imlib_context_set_image(image)
        draw.imlib_image_set_has_alpha(b"\x01")
        draw.imlib_context_set_cliprect(0, 0, 0, 0)
        draw.imlib_context_set_font(self.font)
        draw.imlib_context_set_anti_alias(b"\x01")
        draw.imlib_context_set_blend(b"\x00")

        def fill(color, x, y, w, h):
            draw.imlib_context_set_color(*color, 255)
            draw.imlib_image_fill_rectangle(x, y, w, h)

        def label(value, x, y, color):
            draw.imlib_context_set_color(*color, 255)
            draw.imlib_text_draw(x, y, value)

        try:
            fill((16, 24, 32), 0, 0, width, height)
            bright, dim = (226, 237, 245), (158, 181, 201)
            if kind == "header":
                fill((40, 53, 64), 24, 39, width - 48, 1)
                draw.imlib_context_set_blend(b"\x01")
                label(b"Channel Guide", 28, 13, bright)
                page_width, page_height = ctypes.c_int(), ctypes.c_int()
                draw.imlib_get_text_size(value, ctypes.byref(page_width), ctypes.byref(page_height))
                label(value, width - 28 - page_width.value, 13, dim)
            elif kind == "footer":
                fill((40, 53, 64), 24, 436 - FOOTER_TOP, width - 48, 1)
                draw.imlib_context_set_blend(b"\x01")
                label(value, 28, 445 - FOOTER_TOP, dim)
            else:
                if kind == "selected":
                    fill((40, 77, 111), 24, 0, width - 48, height)
                if value:
                    draw.imlib_context_set_blend(b"\x01")
                    draw.imlib_context_set_cliprect(24, 0, width - 48, height)
                    label(value, 32, -1, bright)
            pixels = draw.imlib_image_get_data_for_reading_only()
            if not pixels:
                raise ValueError("Could not read the channel guide frame")
            packed = pack_opaque_pixels(pixels, width * height)
            if packed is None:
                raise ValueError("Channel guide frame must be opaque")
            return packed
        finally:
            draw.imlib_context_set_cliprect(0, 0, 0, 0)
            draw.imlib_free_image()
