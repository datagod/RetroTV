"""Draw the compact clock faces directly in the scene's ARGB1555 format."""

from functools import lru_cache
from math import isqrt
from pathlib import Path
from struct import Struct
import time

WIDTH, HEIGHT, MARGIN = 248, 88, 28
FONT = Path(__file__).with_name("retrotv-news-font.mem")
PIXEL = Struct("<H")
DIGITS = ("abcdef", "bc", "abdeg", "abcdg", "bcfg",
          "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")
TUBES = (
    ((10, 0), (3, 3), (0, 11), (0, 31), (3, 39), (10, 42), (17, 39),
     (20, 31), (20, 11), (17, 3), (10, 0)),
    ((3, 10), (11, 0), (11, 42)),
    ((0, 8), (4, 2), (12, 0), (18, 3), (20, 10), (18, 16), (2, 36), (0, 42), (20, 42)),
    ((0, 5), (6, 0), (14, 0), (20, 6), (20, 14), (15, 20), (9, 20),
     (15, 20), (20, 26), (20, 35), (15, 41), (7, 42), (0, 37)),
    ((15, 42), (15, 0), (0, 28), (21, 28)),
    ((20, 0), (2, 0), (0, 19), (8, 16), (15, 17), (20, 23),
     (20, 34), (15, 40), (7, 42), (0, 37)),
    ((18, 1), (11, 0), (4, 4), (0, 14), (0, 32), (4, 39), (10, 42),
     (17, 39), (20, 32), (20, 24), (16, 18), (9, 17), (0, 23)),
    ((0, 0), (20, 0), (11, 20), (6, 42)),
    ((10, 0), (3, 3), (0, 9), (3, 16), (17, 25), (20, 31), (17, 39),
     (10, 42), (3, 39), (0, 32), (3, 25), (17, 16), (20, 9), (17, 3), (10, 0)),
    ((20, 20), (14, 25), (6, 25), (0, 19), (0, 10), (4, 3), (10, 0),
     (17, 3), (20, 10), (20, 27), (16, 37), (10, 42), (2, 40)),
)


@lru_cache(maxsize=128)
def pixel(color):
    red, green, blue = color
    return PIXEL.pack(0x8000 | ((red >> 3) << 10) | ((green >> 3) << 5) | (blue >> 3))


@lru_cache(maxsize=1)
def font_rows():
    return tuple(int(row, 2) for row in FONT.read_text(encoding="ascii").splitlines()
                 if row and not row.startswith("//"))


class Panel:
    def __init__(self, color):
        self.data = bytearray(pixel(color) * (WIDTH * HEIGHT))

    def rect(self, left, top, right, bottom, color):
        row = pixel(color) * (right - left)
        for y in range(top, bottom):
            start = (y * WIDTH + left) * 2
            self.data[start:start + len(row)] = row

    def dot(self, x, y, radius, color):
        for dy in range(-radius, radius + 1):
            half = isqrt(radius * radius - dy * dy)
            self.rect(x - half, y + dy, x + half + 1, y + dy + 1, color)

    def tube_stroke(self, x, y, points, radius, color):
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            steps = max(abs(bx - ax), abs(by - ay))
            for step in range(steps + 1):
                dx = ax + (bx - ax) * step // steps
                dy = ay + (by - ay) * step // steps
                self.dot(x + dx, y + dy, radius, color)

    def label(self, x, y, text, color):
        font = font_rows()
        for char in text:
            for line in range(8):
                bits = font[ord(char) * 8 + line]
                for col in range(5):
                    if bits & (16 >> col):
                        self.rect(x + col, y + line, x + col + 1, y + line + 1, color)
            x += 6

    def segments(self, x, y, char, active, dormant):
        lit = DIGITS[int(char)] if char != " " else ""
        for name, top in (("a", 0), ("g", 23), ("d", 46)):
            color = active if name in lit else dormant
            for line, inset in enumerate((3, 2, 1, 0, 1, 2, 3)):
                self.rect(x + 5 + inset, y + top + line, x + 32 - inset,
                          y + top + line + 1, color)
        for name, left, top in (("f", 0, 5), ("b", 30, 5),
                                ("e", 0, 28), ("c", 30, 28)):
            color = active if name in lit else dormant
            for col, inset in enumerate((3, 2, 1, 0, 1, 2, 3)):
                self.rect(x + left + col, y + top + inset, x + left + col + 1,
                          y + top + 20 - inset, color)


def alarm_panel(digits, period):
    panel = Panel((34, 28, 29))
    panel.rect(1, 1, 247, 2, (110, 83, 82))
    panel.rect(3, 3, 245, 84, (53, 43, 45))
    panel.rect(7, 7, 241, 74, (20, 8, 10))
    panel.rect(8, 8, 240, 10, (64, 24, 26))
    panel.rect(8, 72, 240, 74, (78, 43, 44))
    panel.label(15, 77, "QUARTZ", (148, 129, 124))
    panel.label(220, 49, period, (250, 76, 65))
    for x, char in zip((28, 75, 127, 174), digits):
        panel.segments(x, 15, char, (255, 42, 30), (47, 13, 16))
    for y in (31, 50):
        panel.dot(119, y, 3, (255, 52, 33))
    return panel.data


def weyland_panel(digits, period):
    panel = Panel((34, 41, 34))
    panel.rect(2, 2, 246, 86, (66, 70, 45))
    panel.rect(5, 4, 243, 84, (19, 24, 19))
    panel.rect(8, 16, 240, 79, (7, 23, 11))
    panel.rect(9, 16, 239, 17, (61, 89, 44))
    panel.label(13, 6, "WEYLAND-YUTANI", (168, 175, 100))
    panel.label(188, 6, "LOCAL TIME", (121, 150, 103))
    panel.label(219, 59, period, (112, 229, 91))
    for x, char in zip((27, 74, 126, 173), digits):
        panel.segments(x, 21, char, (117, 250, 91), (20, 52, 21))
    for y in (37, 57):
        panel.rect(114, y, 122, y + 5, (137, 255, 110))
    for x in (4, 238):
        for y in (8, 77):
            panel.dot(x + 3, y, 2, (116, 117, 83))
    return panel.data


def pixie_panel(digits, period):
    panel = Panel((30, 22, 20))
    panel.rect(1, 1, 247, 3, (123, 84, 52))
    panel.rect(3, 3, 245, 82, (52, 34, 26))
    panel.rect(5, 5, 243, 74, (23, 16, 15))
    panel.rect(5, 74, 243, 81, (80, 48, 30))
    panel.label(223, 54, period, (255, 174, 69))
    for x, char in zip((25, 72, 126, 173), digits):
        panel.rect(x, 8, x + 38, 71, (62, 41, 32))
        panel.rect(x + 2, 6, x + 36, 72, (85, 60, 44))
        panel.rect(x + 4, 8, x + 34, 69, (33, 22, 19))
        panel.rect(x + 5, 9, x + 7, 62, (98, 66, 48))
        panel.rect(x + 29, 10, x + 32, 63, (65, 46, 33))
        panel.rect(x - 2, 68, x + 40, 73, (110, 74, 48))
        if char != " ":
            points = TUBES[int(char)]
            for radius, color in ((4, (79, 34, 15)), (2, (209, 71, 14)),
                                  (1, (255, 137, 32)), (0, (255, 205, 112))):
                panel.tube_stroke(x + 9, 16, points, radius, color)
    for y in (29, 49):
        panel.dot(118, y, 5, (104, 42, 16))
        panel.dot(118, y, 3, (240, 104, 21))
        panel.dot(118, y, 1, (255, 196, 87))
    return panel.data


CARD_WIDTH, CARD_HALF = 43, 29
HINGE = 42
FLIP_STEPS = ((True, 23), (True, 14), (True, 5), (False, 7), (False, 17), (False, 25))


@lru_cache(maxsize=1)
def flip_case():
    panel = Panel((38, 25, 18))
    panel.rect(1, 1, 247, 87, (104, 66, 41))
    for y in range(2, 86):
        grain = (19 * y + 7 * (y // 4)) % 27
        panel.rect(2, y, 246, y + 1, (77 + grain, 46 + grain // 2, 27 + grain // 3))
    panel.rect(5, 5, 243, 7, (163, 110, 66))
    panel.rect(6, 7, 242, 81, (152, 113, 75))
    panel.rect(8, 9, 240, 79, (31, 26, 22))
    panel.rect(10, 11, 238, 77, (14, 13, 12))
    panel.rect(7, 81, 241, 83, (56, 35, 22))
    for y in (32, 53):
        panel.dot(115, y, 3, (199, 182, 149))
    return bytes(panel.data)


@lru_cache(maxsize=11)
def digit_card(char):
    panel = Panel((22, 20, 18))
    panel.rect(1, 1, CARD_WIDTH - 1, CARD_HALF, (48, 45, 40))
    panel.rect(1, CARD_HALF, CARD_WIDTH - 1, 2 * CARD_HALF - 1, (36, 33, 30))
    panel.rect(3, 0, CARD_WIDTH - 3, 1, (81, 75, 66))
    panel.rect(3, 2 * CARD_HALF - 1, CARD_WIDTH - 3, 2 * CARD_HALF, (62, 56, 48))
    if char != " ":
        panel.tube_stroke(11, 8, TUBES[int(char)], 4, (204, 189, 161))
        panel.tube_stroke(11, 8, TUBES[int(char)], 3, (247, 235, 208))
    return tuple(bytes(panel.data[y * WIDTH * 2:(y * WIDTH + CARD_WIDTH) * 2])
                 for y in range(CARD_HALF * 2))


def paste_flap(panel, x, y, rows, height=CARD_HALF):
    for row in range(height):
        start = ((y + row) * WIDTH + x) * 2
        panel.data[start:start + CARD_WIDTH * 2] = rows[row * CARD_HALF // height]


def flip_panel(digits, period, old_digits=None, phase=0):
    panel = Panel((0, 0, 0))
    panel.data[:] = flip_case()
    panel.label(224, 52, period, (219, 185, 133))
    for x, old, new in zip((13, 61, 126, 174), old_digits or digits, digits):
        outgoing = digit_card(old)
        incoming = digit_card(new)
        paste_flap(panel, x, HINGE - CARD_HALF, incoming[:CARD_HALF])
        paste_flap(panel, x, HINGE + 2, outgoing[CARD_HALF:])
        if old != new:
            # The old top falls away before the new bottom lands.
            top, height = FLIP_STEPS[phase]
            if top:
                edge = HINGE - height
                paste_flap(panel, x, edge, outgoing[:CARD_HALF], height)
            else:
                paste_flap(panel, x, HINGE + 2, incoming[CARD_HALF:], height)
                edge = HINGE + height + 1
            panel.rect(x + 2, edge, x + CARD_WIDTH - 2, edge + 1, (108, 98, 82))
        for pin in (x + 1, x + CARD_WIDTH - 2):
            panel.dot(pin, HINGE, 1, (112, 102, 83))
    return panel.data


FACES = (alarm_panel, weyland_panel, pixie_panel, flip_panel)
FLIP_FACE = FACES.index(flip_panel)


def local_reading():
    now = time.localtime()
    return f"{now.tm_hour % 12 or 12:2d}{now.tm_min:02d}", "AM" if now.tm_hour < 12 else "PM"


def position(corner, screen_width, screen_height):
    x = screen_width - WIDTH - MARGIN if corner in (0, 1) else MARGIN
    y = screen_height - HEIGHT - MARGIN if corner in (1, 2) else MARGIN
    return x, y
