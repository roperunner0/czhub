"""Turn Markdown/HTML into plain text for a 320x170 screen."""
import re

_RULES = [
    (re.compile(r"<!--.*?-->", re.S), ""),
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), ""),               # images
    (re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)"), ""),  # badge links
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),           # links -> text
    (re.compile(r"<img[^>]*>", re.I), ""),
    (re.compile(r"<br\s*/?>", re.I), "\n"),
    (re.compile(r"</?[a-zA-Z][^>]*>"), ""),                  # other tags
    (re.compile(r"^\s{0,3}#{1,6}\s*(.*)$", re.M), r"\n\1"),   # headings get a gap
    (re.compile(r"^\s*```.*$", re.M), ""),                   # code fences
    (re.compile(r"(\*\*|__)(.+?)\1"), r"\2"),                # bold
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)"), r"\1"),  # italic
    (re.compile(r"`([^`]+)`"), r"\1"),                       # inline code
    (re.compile(r"^\s*[-*+]\s+", re.M), "• "),               # bullets
    (re.compile(r"^\s*>\s?", re.M), ""),                     # quotes
    (re.compile(r"^\s*\|?[\s:-]*-{3,}[\s|:-]*$", re.M), ""), # table rules
    (re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", re.M), ""), # hr
    (re.compile(r"&nbsp;"), " "),
    (re.compile(r"&amp;"), "&"),
    (re.compile(r"&lt;"), "<"),
    (re.compile(r"&gt;"), ">"),
    (re.compile(r"^[ \t]+(?=\S)", re.M), ""),                # leftover indents
    (re.compile(r"\n{3,}"), "\n\n"),
]


_TABLE_ROW = re.compile(r"^\s*\|(.+)\|\s*$", re.M)


def _table_row(m):
    cells = [c.strip() for c in m.group(1).split("|")]
    if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
        return "\x00"  # separator row, removed below
    return "  ".join(cells)


def plain(md):
    text = (md or "").replace("\r\n", "\n")
    text = _TABLE_ROW.sub(_table_row, text).replace("\x00\n", "").replace("\x00", "")
    for rx, rep in _RULES:
        text = rx.sub(rep, text)
    return text.strip()


def wrap(text, width_fn, max_width):
    """Word-wrap using a pixel width function. Returns a list of lines."""
    out = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        line = ""
        for word in para.split(" "):
            cand = word if not line else line + " " + word
            if width_fn(cand) <= max_width:
                line = cand
                continue
            if line:
                out.append(line)
            # hard-break words longer than a line (URLs etc.)
            while width_fn(word) > max_width:
                cut = len(word)
                while cut > 1 and width_fn(word[:cut]) > max_width:
                    cut -= 1
                out.append(word[:cut])
                word = word[cut:]
            line = word
        out.append(line)
    return out
