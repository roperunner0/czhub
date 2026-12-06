"""Keyboard input from evdev using only the standard library.

Produces simple action names: up, down, left, right, enter, back, help,
refresh, search, tab, quit, backspace, and 'char:x' for typed characters.
"""
import os
import re
import select
import struct

EVENT_FMT = "llHHi"  # struct input_event on 64-bit Linux
EVENT_SIZE = struct.calcsize(EVENT_FMT)
EV_KEY = 0x01

# Cardputer keypad, from M5Stack's examples (Demo_2048/main.c). Under Gh0st
# these paths are the app's own keyboard, the only input device it sees.
CARDPUTER_KBD = "/dev/input/by-path/platform-3f804000.i2c-event"
CARDPUTER_KBD_NAMED = "/dev/input/cardputer-zero-internal"

KEY_ESC, KEY_BACKSPACE, KEY_TAB, KEY_ENTER = 1, 14, 15, 28
KEY_LEFTSHIFT, KEY_RIGHTSHIFT, KEY_SPACE = 42, 54, 57
KEY_UP, KEY_LEFT, KEY_RIGHT, KEY_DOWN = 103, 105, 106, 108
KEY_PAGEUP, KEY_PAGEDOWN, KEY_KPENTER, KEY_F1 = 104, 109, 96, 59
KEY_SEMICOLON, KEY_COMMA, KEY_DOT, KEY_SLASH = 39, 51, 52, 53

_LETTERS = {16: "q", 17: "w", 18: "e", 19: "r", 20: "t", 21: "y", 22: "u", 23: "i",
            24: "o", 25: "p", 30: "a", 31: "s", 32: "d", 33: "f", 34: "g", 35: "h",
            36: "j", 37: "k", 38: "l", 44: "z", 45: "x", 46: "c", 47: "v", 48: "b",
            49: "n", 50: "m"}
_DIGITS = {2: "1", 3: "2", 4: "3", 5: "4", 6: "5", 7: "6", 8: "7", 9: "8", 10: "9",
           11: "0", 12: "-"}

_NAV = {KEY_UP: "up", KEY_DOWN: "down", KEY_LEFT: "left", KEY_RIGHT: "right",
        KEY_PAGEUP: "left", KEY_PAGEDOWN: "right", KEY_ENTER: "enter",
        KEY_KPENTER: "enter", KEY_ESC: "back", KEY_TAB: "tab", KEY_F1: "help",
        KEY_BACKSPACE: "backspace"}
# The Cardputer prints arrows on ; . , /  — accept them unshifted as a fallback.
_ARROW_FALLBACK = {KEY_SEMICOLON: "up", KEY_DOT: "down", KEY_COMMA: "left",
                   KEY_SLASH: "right"}

# CardputerZero built-in keyboard (tca8418c): the driver resolves the Sym layer
# itself and sends its own codes for the blue symbols, e.g. Sym+N sends 92 for
# '/'. Same 32 entries as the official launcher's cp0_keyboard_keymap.c. Only
# for the built-in keyboard: on a USB keyboard these codes mean other keys.
CP0_SYM = {26: "!", 27: "@", 39: "#", 40: "$", 41: "%", 43: "^", 51: "&",
           52: "*", 53: "(", 94: ")", 55: "~", 69: "`", 70: "_", 71: "-",
           72: "+", 73: "=", 74: "[", 75: "]", 76: "{", 77: "}", 79: ";",
           80: ":", 81: "'", 82: '"', 83: "<", 85: ">", 86: "\\", 89: "|",
           90: ",", 91: ".", 92: "/", 93: "?"}
_CP0_SYM_HELP = 93  # Sym '?' opens help, like Shift+/ on a PC keyboard


def translate(code, shift=False, typing=False, builtin=False):
    """Map a key code to an action. In typing mode letters become 'char:x'.

    builtin=True means the code came from the CardputerZero's own keyboard,
    whose Sym layer is looked up before the PC layout.
    """
    if code in _NAV:
        return _NAV[code]
    if builtin and code in CP0_SYM:
        if code == _CP0_SYM_HELP:
            return "help"
        if typing:
            return "char:" + CP0_SYM[code]
        # Outside text fields keep the old arrow fallback for ; . , /
        return {79: "up", 91: "down", 90: "left", 92: "right"}.get(code)
    if code == KEY_SLASH and shift:
        return "help"
    if typing:
        if code in _LETTERS:
            c = _LETTERS[code]
            return "char:" + (c.upper() if shift else c)
        if code in _DIGITS:
            if code == 12 and shift:
                return "char:_"
            return "char:" + _DIGITS[code]
        if code == KEY_SPACE:
            return "char: "
        if code == KEY_SLASH:
            return "char:/"
        if code == KEY_DOT:
            return "char:."
        if code == KEY_SEMICOLON and shift:
            return "char::"
        return None
    if code in _ARROW_FALLBACK:
        return _ARROW_FALLBACK[code]
    letter = _LETTERS.get(code)
    return {"h": "help", "r": "refresh", "s": "search", "q": "quit",
            "y": "yes", "n": "no", "i": "install", "l": "log",
            "b": "char:b"}.get(letter)


def _find_keyboards():
    env = os.environ.get("LV_LINUX_KEYBOARD_DEVICE")
    for path in (env, CARDPUTER_KBD_NAMED, CARDPUTER_KBD):
        if path and os.path.exists(path):
            return [path]
    # Same keyboard, under its /dev/input/eventN name.
    for dev, name in _input_devices():
        if "tca8418" in name.lower():
            return [dev]
    # Not a Cardputer (a PC while developing): any key device.
    found = []
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return found
    for b in blocks:
        name = re.search(r'N: Name="([^"]*)"', b)
        ev = re.search(r"B: EV=([0-9a-f]+)", b)
        handlers = re.search(r"H: Handlers=(.*)", b)
        if not (ev and handlers):
            continue
        bits = int(ev.group(1), 16)
        if not bits & 0x2 or bits & 0x4:  # needs EV_KEY, skip EV_REL (mice, HDMI CEC)
            continue
        if name and "cec" in name.group(1).lower():
            continue
        m = re.search(r"(event\d+)", handlers.group(1))
        if m:
            found.append("/dev/input/" + m.group(1))
    return found


BUS_I2C = 0x18  # the on-board keypad; USB is 0x03, Bluetooth 0x05


def _input_devices(full=False):
    """(/dev/input/eventN, device name) for each device; with full=True,
    (path, name, bus) so callers can tell USB/Bluetooth from on-board."""
    out = []
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return out
    for b in blocks:
        name = re.search(r'N: Name="([^"]*)"', b)
        m = re.search(r"H: Handlers=.*?(event\d+)", b)
        bus = re.search(r"I: Bus=([0-9a-fA-F]+)", b)
        if name and m:
            row = ("/dev/input/" + m.group(1), name.group(1))
            out.append(row + (int(bus.group(1), 16) if bus else None,) if full else row)
    return out


def is_builtin(path):
    """True if path is the CardputerZero's own keyboard.

    CZHUB_KEYMAP=cp0 or =pc forces the answer. Otherwise: the known device
    paths, a tca8418 name, or any keyboard on the I2C bus (the on-board
    keypad, whatever the image names it)."""
    force = os.environ.get("CZHUB_KEYMAP", "").lower()
    if force in ("cp0", "pc"):
        return force == "cp0"
    real = os.path.realpath(path)
    for p in (CARDPUTER_KBD_NAMED, CARDPUTER_KBD):
        if os.path.exists(p) and os.path.realpath(p) == real:
            return True
    for dev, name, bus in _input_devices(full=True):
        if os.path.realpath(dev) != real:
            continue
        if "tca8418" in name.lower():
            return True
        return bus == BUS_I2C
    return False


class KeyReader:
    def __init__(self):
        self.fds = []
        self.builtin = set()
        for path in _find_keyboards():
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            self.fds.append(fd)
            if is_builtin(path):
                self.builtin.add(fd)
        self.shift = False
        self.typing = False
        self.pending = []

    @property
    def ok(self):
        return bool(self.fds)

    def read(self, timeout):
        """Next action or None after timeout seconds."""
        if self.pending:
            return self.pending.pop(0)
        if not self.fds:
            select.select([], [], [], timeout)
            return None
        r, _, _ = select.select(self.fds, [], [], timeout)
        for fd in r:
            try:
                data = os.read(fd, EVENT_SIZE * 32)
            except BlockingIOError:
                continue
            for i in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
                _, _, etype, code, value = struct.unpack_from(EVENT_FMT, data, i)
                if etype != EV_KEY:
                    continue
                if code in (KEY_LEFTSHIFT, KEY_RIGHTSHIFT):
                    self.shift = value != 0
                    continue
                if value in (1, 2):  # press or auto-repeat
                    act = translate(code, self.shift, self.typing,
                                    builtin=fd in self.builtin)
                    if act:
                        self.pending.append(act)
        return self.pending.pop(0) if self.pending else None

    def close(self):
        for fd in self.fds:
            os.close(fd)


class ScriptedKeys:
    """Feeds a fixed list of actions (for --sim and tests)."""

    def __init__(self, actions):
        self.actions = list(actions)
        self.typing = False
        self.ok = True

    def read(self, timeout):
        if not self.actions:
            return "__end__"
        a = self.actions.pop(0)
        if a.startswith("wait:"):
            import time
            time.sleep(float(a[5:]))
            return "__tick__"
        return a

    def close(self):
        pass
