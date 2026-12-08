"""Interactive Telnet client drawn in the RetroTV picture opening."""

import asyncio
from functools import lru_cache
import ipaddress
from itertools import groupby
import json
import os
from os.path import commonprefix
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit

from retrotv_screenshots import open_image_controls

HERE = Path(__file__).resolve().parent
for wheel in ("pyte-0.8.2-py3-none-any.whl", "wcwidth-0.2.13-py2.py3-none-any.whl",
              "telnetlib3-2.0.8-py2.py3-none-any.whl"):
    sys.path.insert(0, str(HERE / wheel))

import pyte
import telnetlib3

CONTROL = Path("/tmp/retrotv-terminal.sock")
HISTORY = "telnet-history.json"
COLUMNS, BBS_ROWS, DEFAULT_ROWS = 80, 25, 30
ENTER, UP, DOWN, PAGE_UP, PAGE_DOWN = (28, 96), 103, 108, 104, 109
COMMANDS = (
    ("? or help", "Show this help screen."),
    ("history", "Browse saved Telnet addresses and reconnect."),
    ("connect <address>", "Connect to a hostname or IP address."),
    ("<address>", "Connect by entering the address directly."),
)
ESC = "\x1b"
DISCONNECT = "\x1d"
KEYS = dict(zip(
    (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 26, 27, 39, 40, 41, 43, 51, 52, 53),
    zip("1234567890-=[];'`\\,./", "!@#$%^&*()_+{}:\"~|<>?"),
))
for codes, letters in ((range(16, 26), "qwertyuiop"), (range(30, 39), "asdfghjkl"),
                       (range(44, 51), "zxcvbnm")):
    KEYS.update(zip(codes, zip(letters, letters.upper())))
KEYPAD = dict(zip((82, 79, 80, 81, 75, 76, 77, 71, 72, 73, 83, 78, 74, 55, 98), "0123456789.+-*/"))
ARROWS = {103: "A", 108: "B", 106: "C", 105: "D"}
SPECIAL = {
    1: ESC, 14: "\x7f", 15: "\t", 28: "\r\n", 57: " ", 96: "\r\n",
    60: ESC + "OQ", 61: ESC + "OR", 62: ESC + "OS",
    63: ESC + "[15~", 64: ESC + "[17~", 65: ESC + "[18~", 66: ESC + "[19~",
    67: ESC + "[20~", 68: ESC + "[21~", 87: ESC + "[23~",
    102: ESC + "[H", 107: ESC + "[F", 104: ESC + "[5~", 109: ESC + "[6~",
    110: ESC + "[2~", 111: ESC + "[3~",
}
PALETTE = dict(zip(
    ("black", "red", "green", "brown", "blue", "magenta", "cyan", "white",
     "brightblack", "brightred", "brightgreen", "brightbrown", "brightblue",
     "brightmagenta", "brightcyan", "brightwhite"),
    ("000000", "aa0000", "00aa00", "aa5500", "0000aa", "aa00aa", "00aaaa", "aaaaaa",
     "555555", "ff5555", "55ff55", "ffff55", "5555ff", "ff55ff", "55ffff", "ffffff"),
))


def target(address):
    address = address.strip()
    if not address or any(char.isspace() for char in address):
        raise ValueError("Enter a hostname or IP address.")
    # Bare IPv6 is unambiguous when no port was specified.
    if address.count(":") > 1 and not address.startswith("[") and "://" not in address:
        return str(ipaddress.IPv6Address(address)), 23
    url = urlsplit(address if "://" in address else "telnet://" + address)
    if (url.scheme != "telnet" or not url.hostname or url.username is not None or
            url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("Use a hostname, IP address, or telnet:// address.")
    port = 23 if url.port is None else url.port
    if not port:
        raise ValueError("The port must be between 1 and 65535.")
    return url.hostname, port


def address_text(destination):
    host, port = destination
    if port == 23:
        return host
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


class AddressHistory:
    def __init__(self, path):
        self.path = path
        self.entries = []
        self.writable = True
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(saved, list):
                raise ValueError("Expected a list of Telnet addresses")
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            print(f"Could not read Telnet address history: {error}", file=sys.stderr)
            self.writable = False
            return

        unique = {}
        for address in saved:
            if not isinstance(address, str) or len(address) > 270 or not address.isascii() or not address.isprintable():
                continue
            try:
                unique[address_text(target(address))] = None
            except ValueError:
                continue
        self.entries = list(unique)

    def record(self, destination):
        address = address_text(destination)
        if self.entries[:1] == [address]:
            return
        if address in self.entries:
            self.entries.remove(address)
        self.entries.insert(0, address)
        if not self.writable:
            return
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".telnet-history-", delete=False) as output:
                pending = Path(output.name)
                try:
                    json.dump(self.entries, output, indent=2)
                    output.write("\n")
                    output.flush()
                    os.fsync(output.fileno())
                    output.close()
                    pending.replace(self.path)
                finally:
                    pending.unlink(missing_ok=True)
        except OSError as error:
            print(f"Could not save Telnet address history: {error}", file=sys.stderr)


class CommandLine:
    def __init__(self, history, text=""):
        self.history = history
        self.text, self.position = text, len(text)
        self.history_index = None
        self.draft = ("", 0)

    def remember(self):
        entry = self.text.strip()
        if entry and self.history[-1:] != [entry]:
            self.history.append(entry)

    def recall(self, step):
        if self.history_index is None:
            if step > 0 or not self.history:
                return
            self.draft = (self.text, self.position)
            self.history_index = len(self.history)
        self.history_index = min(len(self.history), max(0, self.history_index + step))
        if self.history_index == len(self.history):
            self.text, self.position = self.draft
            self.history_index = None
        else:
            self.text = self.history[self.history_index]
            self.position = len(self.text)

    def edit(self, code, value):
        before = self.text
        if code in (UP, DOWN):
            self.recall(-1 if code == UP else 1)
        elif code == 14 and self.position:
            self.text = self.text[:self.position - 1] + self.text[self.position:]
            self.position -= 1
        elif code == 111:
            self.text = self.text[:self.position] + self.text[self.position + 1:]
        elif code == 105:
            self.position = max(0, self.position - 1)
        elif code == 106:
            self.position = min(len(self.text), self.position + 1)
        elif code == 102:
            self.position = 0
        elif code == 107:
            self.position = len(self.text)
        elif value in ("\x15", ESC):
            self.text, self.position, self.history_index = "", 0, None
        elif len(value) == 1 and " " <= value <= "~" and len(self.text) < 270:
            self.text = self.text[:self.position] + value + self.text[self.position:]
            self.position += 1
        return before != self.text


class Keyboard:
    def __init__(self, port):
        self.port = port
        self.caps = False

    async def read(self, screen=None):
        while True:
            packet = await asyncio.get_running_loop().sock_recv(self.port, 8)
            if len(packet) != 3:
                continue
            code = int.from_bytes(packet[:2], "little")
            flags = packet[2]
            if code == 58:
                self.caps = not self.caps
                continue
            shift, control, alt = (bool(flags & bit) for bit in (1, 2, 4))
            value = self.translate(code, shift, control, alt, screen)
            if value:
                return code, value

    def translate(self, code, shift, control, alt, screen):
        if code in ARROWS:
            if shift or control or alt:
                modifier = 1 + shift + 2 * alt + 4 * control
                return f"{ESC}[1;{modifier}{ARROWS[code]}"
            application = screen is not None and (1 << 5) in screen.mode
            return ESC + ("O" if application else "[") + ARROWS[code]
        if code in KEYS:
            plain, upper = KEYS[code]
            value = upper if shift != (self.caps and plain.isalpha()) else plain
            if control and "@" <= value.upper() <= "_":
                value = chr(ord(value.upper()) & 31)
            elif control and value == "?":
                value = "\x7f"
        elif code == 15 and shift:
            return ESC + "[Z"
        elif code == 57 and control:
            value = "\x00"
        else:
            value = KEYPAD.get(code, SPECIAL.get(code, ""))
        return (ESC if value and alt else "") + value


class Screen(pyte.Screen):
    def __init__(self, rows=BBS_ROWS):
        self.saved_screen = None
        self.reply = None
        super().__init__(COLUMNS, rows)

    def write_process_input(self, data):
        if self.reply is not None:
            self.reply(data)

    def set_mode(self, *modes, **kwargs):
        if kwargs.get("private") and {47, 1047, 1049}.intersection(modes):
            if self.saved_screen is None:
                self.saved_screen = (self.buffer, self.cursor, self.margins, self.tabstops, self.mode.copy())
                alternate = pyte.Screen(self.columns, self.lines)
                self.buffer, self.cursor = alternate.buffer, alternate.cursor
                self.margins = None
            modes = tuple(mode for mode in modes if mode not in (47, 1047, 1049))
        super().set_mode(*modes, **kwargs)

    def reset_mode(self, *modes, **kwargs):
        if kwargs.get("private") and {47, 1047, 1049}.intersection(modes) and self.saved_screen is not None:
            self.buffer, self.cursor, self.margins, self.tabstops, self.mode = self.saved_screen
            self.saved_screen = None
        super().reset_mode(*modes, **kwargs)


@lru_cache(maxsize=1024)
def color(name, foreground, bold=False):
    if name == "default":
        name = "brightwhite" if foreground and bold else ("white" if foreground else "black")
    elif foreground and bold and "bright" + name in PALETTE:
        name = "bright" + name
    try:
        rgb = int(PALETTE.get(name, name), 16)
    except ValueError:
        rgb = 0xAAAAAA if foreground else 0
    packed = 0x8000 | ((rgb >> 19 & 31) << 10) | ((rgb >> 11 & 31) << 5) | (rgb >> 3 & 31)
    return packed.to_bytes(2, "little")


@lru_cache(maxsize=16)
def bitmap_positions(cell_size, font_size, join_edges):
    if cell_size < font_size:
        # Reduce glyphs only when the picture cannot fit their native size.
        return tuple(pixel * font_size // cell_size for pixel in range(cell_size))
    leading = (cell_size - font_size) // 2
    trailing = cell_size - font_size - leading
    return ((0 if join_edges else None,) * leading + tuple(range(font_size)) +
            (font_size - 1 if join_edges else None,) * trailing)


class Display:
    def __init__(self, layouts, publish, frame_interval):
        self.layouts = layouts
        self.publish = publish
        self.frame_interval = frame_interval
        self.pending = asyncio.Event()
        self.screen = None
        self.visible = None
        self.bank_rows = [None, None]
        source = (HERE / "assets/terminal-font-8x16.c").read_bytes()
        self.font = bytes(int(value, 16) for value in re.findall(rb"^\s*(0x[0-9a-fA-F]{2}),", source, re.M))
        if len(self.font) != 4096:
            raise ValueError("Invalid 8x16 terminal font")

    @lru_cache(maxsize=4096)
    def glyph(self, cell, cursor, width, height):
        foreground = color(cell.fg, True, cell.bold)
        background = color(cell.bg, False)
        if cell.reverse != cursor:
            foreground, background = background, foreground
        char = (cell.data[:1] or " ").encode("cp437", errors="replace")[0]
        # Leave the 8x16 glyph intact in larger cells. Only box drawing and
        # block art continue to the cell edges so neighboring pieces touch.
        join_edges = 0xB0 <= char <= 0xDF
        columns = bitmap_positions(width, 8, join_edges)
        scanlines = bitmap_positions(height, 16, join_edges)
        rows = []
        for y, scanline in enumerate(scanlines):
            if (cell.underscore and y == height - 2) or (cell.strikethrough and y == height // 2):
                rows.append(foreground * width)
                continue
            bits = self.font[char * 16 + scanline] if scanline is not None else 0
            rows.append(b"".join(foreground if x is not None and bits & (128 >> x) else background
                                 for x in columns))
        return rows

    @lru_cache(maxsize=512)
    def band(self, cells, cursor, width, glyph_w, glyph_h):
        glyphs = [self.glyph(cell, x == cursor, glyph_w, glyph_h) for x, cell in enumerate(cells)]
        unused = width - COLUMNS * glyph_w
        black = color("black", False)
        left = black * (unused // 2)
        right = black * (unused - unused // 2)
        return b"".join(left + b"".join(row) + right for row in zip(*glyphs))

    def rows(self, screen):
        default = screen.default_char
        blank = (default,) * COLUMNS
        for y in range(screen.lines):
            row = screen.buffer.get(y)
            cells = tuple(row.get(x, default) for x in range(COLUMNS)) if row else blank
            cursor = screen.cursor.x if not screen.cursor.hidden and y == screen.cursor.y else -1
            yield cells, cursor

    def patches(self, rows, bank):
        row_count = len(rows)
        previous = self.bank_rows[bank]
        if previous is not None and len(previous) != row_count:
            previous = None
        changed = [y for y, row in enumerate(rows) if previous is None or row != previous[y]]
        self.bank_rows[bank] = rows
        for width, height in self.layouts:
            glyph_w, glyph_h = width // COLUMNS, height // row_count
            top = (height - row_count * glyph_h) // 2
            stride = width * 2
            bands = [((top + y * glyph_h) * stride, self.band(*rows[y], width, glyph_w, glyph_h))
                     for y in changed]
            if previous is None:
                # Repaint margins and text when the row height changes or the bank is new.
                frame = bytearray(color("black", False) * width * height)
                for offset, data in bands:
                    frame[offset:offset + len(data)] = data
                yield ((0, frame),)
            else:
                yield bands

    def paint(self, screen):
        rows = tuple(self.rows(screen))
        if rows != self.visible:
            self.publish(lambda bank: self.patches(rows, bank))
            self.visible = rows

    def show(self, screen):
        self.screen = screen
        self.pending.set()

    async def refresh(self):
        loop = asyncio.get_running_loop()
        next_frame = 0
        while True:
            await self.pending.wait()
            if loop.time() < next_frame:
                await asyncio.sleep(next_frame - loop.time())
            # Use the latest state after the wait. Input and network processing keep running.
            self.pending.clear()
            self.paint(self.screen)
            next_frame = loop.time() + self.frame_interval


class Panel:
    BACKGROUND = "13;14;32"
    FIELD = "25;38;73"
    FRAME = "105;103;205"
    TEXT = "197;206;242"
    CYAN = "93;232;246"
    PINK = "255;117;214"
    GOLD = "255;208;115"

    def __init__(self):
        self.screen = Screen()
        self.stream = pyte.Stream(self.screen)

    def draw(self, row, column, text, foreground=None, background=None):
        fg = foreground or self.TEXT
        bg = background or self.BACKGROUND
        self.stream.feed(f"{ESC}[{row};{column}H{ESC}[38;2;{fg};48;2;{bg}m{text}{ESC}[0m")

    def border(self):
        self.draw(1, 1, "╔" + "═" * (COLUMNS - 2) + "╗", self.FRAME)
        for row in range(2, BBS_ROWS):
            self.draw(row, 1, "║" + " " * (COLUMNS - 2) + "║", self.FRAME)
        self.draw(BBS_ROWS, 1, "╚" + "═" * (COLUMNS - 2) + "╝", self.FRAME)


class AddressPanel(Panel):
    LOGO = {
        "R": ("#### ", "#   #", "#   #", "#### ", "# #  ", "#  # ", "#   #"),
        "E": ("#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#####"),
        "T": ("#####", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  "),
        "O": (" ### ", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "),
        "V": ("#   #", "#   #", "#   #", "#   #", "#   #", " # # ", "  #  "),
    }

    def __init__(self):
        super().__init__()
        self.encoding = self.message = self.visible_address = self.terminal_rows = None
        self.splash()

    def logo(self):
        pixels = [" ".join(self.LOGO[letter][row] for letter in "RETROTV") for row in range(7)]
        pixels.append(" " * len(pixels[0]))
        colors = ("217;255;247", "124;246;245", "61;221;241", "86;172;252",
                  "153;123;252", "216;103;245", "255;127;214", self.BACKGROUND)
        # CP437 half-blocks put two independently colored pixels in each cell.
        for y in range(0, len(pixels), 2):
            column = 30
            for (upper, lower), run in groupby(zip(pixels[y], pixels[y + 1])):
                count = sum(1 for _ in run)
                if upper == "#" or lower == "#":
                    fg = colors[y] if upper == "#" else self.BACKGROUND
                    bg = colors[y + 1] if lower == "#" else self.BACKGROUND
                    self.draw(4 + y // 2, column, "▀" * count, fg, bg)
                column += count
        self.draw(8, 41, "T E R M I N A L", self.CYAN)
        self.draw(9, 45, "by Datagod", self.GOLD)

    def splash(self):
        self.border()

        # A color-bar CRT and shaded blocks anchor the BBS-style title.
        cabinet = (
            "╔═══════════════╗",
            "║ ┌─────────┐ ▓ ║",
            "║ │         │ ▒ ║",
            "║ │         │ ░ ║",
            "║ └─────────┘ ■ ║",
            "╚═══════════════╝",
        )
        for row, art in enumerate(cabinet, 4):
            self.draw(row, 8, art, self.CYAN if row <= 6 else self.FRAME)
        for column, hue in enumerate((self.GOLD, "255;137;121", self.PINK, "189;119;248",
                                      "116;138;255", "84;195;248", self.CYAN,
                                      "119;244;174", "207;253;167"), 11):
            self.draw(6, column, "█", hue)
            self.draw(7, column, "▀", hue)
        self.draw(10, 13, "╘═════╛", self.FRAME)
        self.logo()
        self.draw(11, 1, "╟" + "─" * (COLUMNS - 2) + "╢", self.FRAME)
        self.draw(11, 36, "░▒▓", self.PINK)
        self.draw(11, 39, "████", self.CYAN)
        self.draw(11, 43, "▓▒░", self.PINK)

        self.draw(13, 5, "TELNET ADDRESS OR COMMAND", self.CYAN)
        self.draw(13, 61, "Default port 23")
        self.draw(17, 5, "Examples  bbs.example.org:2323  or  [2001:db8::1]:23")
        self.draw(17, 61, "Esc clears", self.GOLD)
        self.draw(20, 5, "? or help   Commands", self.CYAN)
        self.draw(20, 30, "history   Saved addresses", self.PINK)
        self.draw(20, 58, "Up/Down   Recall", self.GOLD)
        self.draw(22, 5, "Enter", self.GOLD)
        self.draw(22, 11, "Run")
        self.draw(22, 20, "F2", self.PINK)
        self.draw(22, 35, "F3", self.GOLD)
        self.draw(22, 53, "F1", self.CYAN)
        self.draw(22, 56, "Channel guide")

    def update(self, address, position, encoding, message, rows):
        shown_from = max(0, position - 65)
        visible = address[shown_from:shown_from + 68]
        if self.visible_address is None:
            self.draw(15, 5, "> ", self.CYAN, self.FIELD)
            self.draw(15, 7, visible.ljust(70), "245;248;255", self.FIELD)
        elif visible != self.visible_address:
            start = len(commonprefix((visible, self.visible_address)))
            length = max(len(visible), len(self.visible_address)) - start
            self.draw(15, 7 + start, visible[start:].ljust(length), "245;248;255", self.FIELD)
        self.visible_address = visible
        if encoding != self.encoding:
            self.draw(22, 23, encoding.upper().ljust(5))
            self.encoding = encoding
        if rows != self.terminal_rows:
            self.draw(22, 38, f"{COLUMNS}x{rows}")
            self.terminal_rows = rows
        if message != self.message:
            self.draw(19, 5, message[:72].ljust(72), self.GOLD)
            self.message = message
        self.screen.cursor_position(15, 7 + position - shown_from)
        return self.screen

async def show_help(display, keyboard):
    panel = Panel()
    panel.border()
    panel.draw(4, 5, "TERMINAL HELP", panel.CYAN)
    for row, (command, description) in enumerate(COMMANDS, 7):
        panel.draw(row, 5, command, panel.GOLD)
        panel.draw(row, 27, description)
    panel.draw(13, 5, "Up / Down", panel.CYAN)
    panel.draw(13, 27, "Recall commands at the RetroTV prompt.")
    panel.draw(14, 5, "F2", panel.CYAN)
    panel.draw(14, 27, "Switch between CP437 and UTF-8 at the prompt.")
    panel.draw(15, 5, "Ctrl+]", panel.CYAN)
    panel.draw(15, 27, "Disconnect and return to the prompt.")
    panel.draw(16, 5, "F1", panel.CYAN)
    panel.draw(16, 27, "Open the RetroTV channel guide.")
    panel.draw(17, 5, "Esc / Ctrl+U", panel.CYAN)
    panel.draw(17, 27, "Clear the command field at the prompt.")
    panel.draw(18, 5, "F3", panel.CYAN)
    panel.draw(18, 27, "Switch between 30 rows and classic 25-row mode.")
    panel.draw(22, 5, "Enter / Esc   Return to the prompt", panel.GOLD)
    panel.screen.cursor.hidden = True
    display.show(panel.screen)
    while True:
        code, value = await keyboard.read()
        if code in ENTER or value in (ESC, DISCONNECT):
            return


async def saved_addresses(display, keyboard, entries):
    panel = Panel()
    panel.border()
    panel.draw(4, 5, "SAVED TELNET ADDRESSES", panel.CYAN)
    panel.screen.cursor.hidden = True
    page_size = 15
    selected, drawn = 0, None
    if entries:
        panel.draw(22, 5, "Up/Down   Select   PgUp/PgDn   Page   Enter   Connect   Esc   Back", panel.GOLD)
    else:
        panel.draw(7, 5, "Successful Telnet connections will appear here.")
        panel.draw(22, 5, "Enter / Esc   Return to the prompt", panel.GOLD)

    while True:
        if entries and selected != drawn:
            first = selected // page_size * page_size
            if drawn is None or drawn // page_size != selected // page_size:
                panel.draw(4, 58, f"{first + 1}-{min(first + page_size, len(entries))} / {len(entries)}".ljust(18))
                redraw = range(first, first + page_size)
            else:
                redraw = (drawn, selected)
            for index in redraw:
                address = entries[index] if index < len(entries) else ""
                if len(address) > 68:
                    address = address[:50] + "..." + address[-15:]
                active = index == selected
                panel.draw(6 + index - first, 5, (("> " if active else "  ") + address).ljust(72),
                           panel.CYAN if active else panel.TEXT, panel.FIELD if active else panel.BACKGROUND)
            drawn = selected

        display.show(panel.screen)
        code, value = await keyboard.read()
        if value in (ESC, DISCONNECT):
            return None
        if code in ENTER:
            return entries[selected] if entries else None
        step = {UP: -1, DOWN: 1, PAGE_UP: -page_size, PAGE_DOWN: page_size}.get(code)
        if step is not None and entries:
            selected = min(len(entries) - 1, max(0, selected + step))


async def prompt(panel, display, keyboard, address, encoding, message, commands, addresses, rows):
    line = CommandLine(commands, address)
    while True:
        display.show(panel.update(line.text, line.position, encoding, message, rows))
        code, value = await keyboard.read()
        if code in ENTER:
            line.remember()
            command = line.text.strip()
            name, _, argument = command.partition(" ")
            if command.casefold() in ("?", "help"):
                await show_help(display, keyboard)
            elif command.casefold() == "history":
                chosen = await saved_addresses(display, keyboard, addresses.entries)
                if chosen is not None:
                    return chosen, encoding, rows, target(chosen)
            else:
                address = argument.strip() if name.casefold() == "connect" else command
                try:
                    return address, encoding, rows, target(address)
                except ValueError as error:
                    message = str(error)
                    line.history_index = None
                    continue
            line = CommandLine(commands)
            message = ""
        elif code == 60:
            encoding = "utf-8" if encoding == "cp437" else "cp437"
        elif code == 61:
            rows = BBS_ROWS if rows == DEFAULT_ROWS else DEFAULT_ROWS
        elif line.edit(code, value):
            message = ""


async def session(reader, writer, display, keyboard, rows):
    screen = Screen(rows)
    screen.reply = writer.write
    stream = pyte.Stream(screen)
    display.show(screen)
    receive = asyncio.create_task(reader.read(8192))
    key = asyncio.create_task(keyboard.read(screen))
    try:
        while True:
            done, _ = await asyncio.wait((receive, key), return_when=asyncio.FIRST_COMPLETED)
            if key in done:
                _, value = key.result()
                if value == DISCONNECT:
                    return "Disconnected. Enter an address or press Enter to reconnect."
                writer.write(value)
                await writer.drain()
                key = asyncio.create_task(keyboard.read(screen))
            if receive in done:
                data = receive.result()
                if not data:
                    return "Server closed the connection."
                stream.feed(data)
                display.show(screen)
                receive = asyncio.create_task(reader.read(8192))
    finally:
        for task in (receive, key):
            task.cancel()
        await asyncio.gather(receive, key, return_exceptions=True)


async def run(display, keyboard, addresses):
    panel = AddressPanel()
    commands = list(reversed(addresses.entries))
    address, encoding, message = "", "cp437", ""
    rows = DEFAULT_ROWS
    while True:
        address, encoding, rows, destination = await prompt(panel, display, keyboard, address, encoding,
                                                           message, commands, addresses, rows)
        host, port = destination
        display.show(panel.update(address, len(address), encoding, "Connecting...", rows))
        writer = None
        try:
            reader, writer = await asyncio.wait_for(telnetlib3.open_connection(
                host, port, term="ansi" if encoding == "cp437" else "xterm-256color",
                cols=COLUMNS, rows=rows, encoding=encoding, force_binary=True,
                connect_minwait=0.15, connect_maxwait=1), timeout=6)
            addresses.record(destination)
            message = await session(reader, writer, display, keyboard, rows)
        except asyncio.TimeoutError:
            message = "Connection timed out. Check the address and press Enter to retry."
        except OSError as error:
            message = str(error).encode("ascii", "replace").decode()
        finally:
            if writer is not None:
                writer.close()


def play(layouts, publish, frame_interval, folder):
    async def serve():
        display = Display(layouts, publish, frame_interval)
        addresses = AddressHistory(folder.parent.parent / HISTORY)
        await asyncio.gather(run(display, Keyboard(port), addresses), display.refresh())

    with open_image_controls(CONTROL) as port:
        port.setblocking(False)
        asyncio.run(serve())
