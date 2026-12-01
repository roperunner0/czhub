"""Theme and drawing helpers for the 320x170 screen."""
import time

from PIL import ImageFont

W, H = 320, 170
HEADER_H = 18
FOOTER_H = 15
BODY_TOP = HEADER_H + 2
BODY_BOTTOM = H - FOOTER_H - 1
ROW_H = 18

# GitHub dark palette
BG = (13, 17, 23)
PANEL = (22, 27, 34)
LINE = (48, 54, 61)
FG = (230, 237, 243)
MUTED = (139, 148, 158)
ACCENT = (47, 129, 247)
SELECT = (31, 64, 112)
GREEN = (63, 185, 80)
ORANGE = (219, 157, 36)
RED = (248, 81, 73)
PURPLE = (163, 113, 247)

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
_cache = {}


def font(size=12, bold=False, mono=False):
    key = (size, bold, mono)
    if key not in _cache:
        name = "DejaVuSans" + ("Mono" if mono else "") + ("-Bold" if bold else "") + ".ttf"
        try:
            _cache[key] = ImageFont.truetype(FONT_DIR + name, size)
        except OSError:
            try:
                _cache[key] = ImageFont.load_default(size=size)
            except TypeError:
                _cache[key] = ImageFont.load_default()
    return _cache[key]


def text_w(d, s, f):
    return d.textlength(s, font=f)


def ellipsize(d, s, f, max_w):
    if text_w(d, s, f) <= max_w:
        return s
    while s and text_w(d, s + "…", f) > max_w:
        s = s[:-1]
    return s + "…"


def spinner():
    return "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(time.monotonic() * 10) % 10]


def spin_text():
    return "|/-\\"[int(time.monotonic() * 8) % 4]


def header(d, title, right="", right_color=MUTED):
    d.rectangle([0, 0, W, HEADER_H - 1], fill=PANEL)
    d.line([0, HEADER_H - 1, W, HEADER_H - 1], fill=LINE)
    rf = font(10)
    rw = text_w(d, right, rf) if right else 0
    d.text((6, 2), ellipsize(d, title, font(12, True), W - rw - 18), font=font(12, True), fill=FG)
    if right:
        d.text((W - rw - 6, 4), right, font=rf, fill=right_color)


def footer(d, hints):
    """hints: list of (key, label)."""
    y = H - FOOTER_H
    d.rectangle([0, y, W, H], fill=PANEL)
    d.line([0, y, W, y], fill=LINE)
    x = 5
    kf, lf = font(9, True), font(9)
    for key, label in hints:
        if not key:
            d.text((x, y + 3), label, font=lf, fill=MUTED)
            x += text_w(d, label, lf) + 9
            continue
        kw = text_w(d, key, kf)
        need = kw + 6 + 3 + text_w(d, label, lf) + 9
        if x + need > W:
            break
        d.rounded_rectangle([x, y + 3, x + kw + 6, y + 13], radius=2, fill=LINE)
        d.text((x + 3, y + 3), key, font=kf, fill=FG)
        x += kw + 9
        d.text((x, y + 3), label, font=lf, fill=MUTED)
        x += text_w(d, label, lf) + 9


def pill(d, x_right, y, label, color, filled=True):
    f = font(9, True)
    w = text_w(d, label, f) + 8
    x = x_right - w
    if filled:
        d.rounded_rectangle([x, y, x_right, y + 12], radius=6, fill=color)
        d.text((x + 4, y + 1), label, font=f, fill=BG)
    else:
        d.rounded_rectangle([x, y, x_right, y + 12], radius=6, outline=color)
        d.text((x + 4, y + 1), label, font=f, fill=color)
    return x


def list_rows(d, count, sel, top, draw_row, y0=BODY_TOP, y1=BODY_BOTTOM, row_h=ROW_H):
    """Draw a scrolling list. Returns the new top index."""
    visible = max(1, (y1 - y0) // row_h)
    if sel < top:
        top = sel
    elif sel >= top + visible:
        top = sel - visible + 1
    top = max(0, min(top, max(0, count - visible)))
    for i in range(top, min(count, top + visible)):
        y = y0 + (i - top) * row_h
        selected = i == sel
        if selected:
            d.rounded_rectangle([3, y, W - 8, y + row_h - 2], radius=3, fill=SELECT)
            d.rectangle([3, y + 2, 5, y + row_h - 4], fill=ACCENT)
        draw_row(i, y, selected)
    if count > visible:  # scrollbar
        track = y1 - y0
        bar = max(10, track * visible // count)
        by = y0 + (track - bar) * top // max(1, count - visible)
        d.rounded_rectangle([W - 5, by, W - 3, by + bar], radius=1, fill=LINE)
    return top


def paragraph(d, text, x, y, max_w, f=None, fill=FG, line_h=None, max_lines=None):
    """Draw wrapped text; returns the y after the last line."""
    from ..textfmt import wrap
    f = f or font(11)
    line_h = line_h or (f.size + 3)
    lines = wrap(text, lambda s: text_w(d, s, f), max_w)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = ellipsize(d, lines[-1] + "…", f, max_w)
    for ln in lines:
        d.text((x, y), ln, font=f, fill=fill)
        y += line_h
    return y


def step_dots(d, step, total, y=BODY_TOP + 2):
    x = W - 8 - total * 10
    for i in range(total):
        c = ACCENT if i < step else LINE
        d.ellipse([x + i * 10, y, x + i * 10 + 5, y + 5], fill=c)


def paste_icon(d, img, x, y):
    """Draw an RGBA icon onto the frame behind ImageDraw d."""
    if img is None:
        return False
    d._image.paste(img, (int(x), int(y)), img)
    return True


def icon_placeholder(d, x, y, px, letter):
    d.rounded_rectangle([x, y, x + px - 1, y + px - 1], radius=max(2, px // 5), fill=LINE)
    f = font(max(7, int(px * 0.6)), True)
    w = text_w(d, letter, f)
    d.text((x + (px - w) / 2, y + px * 0.12), letter, font=f, fill=MUTED)
