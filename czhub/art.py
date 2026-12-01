"""App icons and screenshots for the GUI.

Icons come from, in order:
  1. the installed app's own launcher icon (no network)
  2. czhub's download cache (~/.cache/czhub/art)
  3. the App Store registry's icon URL, downloaded in the background
Screenshots (320x170, the Cardputer's screen size) are downloaded on demand.

Downloads run on one background thread and never block drawing; the GUI
redraws when something new arrives. Turn art off with Account & settings >
App art (writes ~/.config/czhub/no_art).
"""
import hashlib
import os
import queue
import re
import threading
import urllib.request

from PIL import Image

from . import config
from .http import USER_AGENT

APPLAUNCH = "/usr/share/APPLaunch"
MAX_BYTES = 3 * 1024 * 1024  # skip anything absurdly big
NO_ART_FILE = "no_art"


def enabled():
    return not os.path.exists(os.path.join(config.CONFIG_DIR, NO_ART_FILE))


def set_enabled(on):
    path = os.path.join(config.CONFIG_DIR, NO_ART_FILE)
    os.makedirs(config.CONFIG_DIR, mode=0o700, exist_ok=True)
    if on and os.path.exists(path):
        os.remove(path)
    elif not on:
        open(path, "w").close()
    return enabled()


def local_icon_path(package):
    """The icon an installed app registered with the launcher, if any."""
    desktop = f"{APPLAUNCH}/applications/{package}.desktop"
    try:
        with open(desktop) as f:
            m = re.search(r"^Icon=(.+)$", f.read(), re.M)
    except OSError:
        m = None
    candidates = []
    if m:
        icon = m.group(1).strip()
        candidates.append(icon if icon.startswith("/") else f"{APPLAUNCH}/{icon}")
    candidates.append(f"{APPLAUNCH}/share/images/{package}.png")
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


class Art:
    def __init__(self):
        self.dir = os.path.join(config.CACHE_DIR, "art")
        self._mem = {}          # (key, size) -> Image or None
        self._pending = set()
        self._failed = set()
        self._q = queue.Queue()
        self._changed = False
        self._lock = threading.Lock()
        self._worker = None

    # ── background downloads ──────────────────────────────────
    def _ensure_worker(self):
        if self._worker is None:
            self._worker = threading.Thread(target=self._run, daemon=True)
            self._worker.start()

    def _run(self):
        while True:
            url, path = self._q.get()
            try:
                self._download(url, path)
                with self._lock:
                    self._changed = True
            except Exception:
                with self._lock:
                    self._failed.add(url)
            finally:
                with self._lock:
                    self._pending.discard(url)

    def _download(self, url, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("too big")
        tmp = path + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        Image.open(tmp).verify()  # only keep real images
        os.replace(tmp, path)

    def _cache_path(self, url):
        ext = os.path.splitext(url.split("?")[0])[1].lower()
        ext = ext if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp") else ".png"
        return os.path.join(self.dir, hashlib.sha1(url.encode()).hexdigest()[:16] + ext)

    def _request(self, url):
        with self._lock:
            if url in self._pending or url in self._failed:
                return
            self._pending.add(url)
        self._ensure_worker()
        self._q.put((url, self._cache_path(url)))

    def pop_changed(self):
        with self._lock:
            c, self._changed = self._changed, False
        if c:
            self._mem.clear()  # re-resolve images that just arrived
        return c

    def busy(self):
        with self._lock:
            return bool(self._pending)

    # ── lookups (never block) ─────────────────────────────────
    def _load(self, path, size, fit=False):
        try:
            img = Image.open(path)
            img.load()
        except Exception:
            return None
        img = img.convert("RGBA")
        if fit:  # keep aspect, fit inside size
            img.thumbnail(size, Image.LANCZOS)
        elif img.size != size:
            img = img.resize(size, Image.LANCZOS)
        return img

    def icon(self, app, px):
        """RGBA icon of px*px, or None if not available (yet)."""
        key = (app["package"], "icon", px)
        if key in self._mem:
            return self._mem[key]
        img = None
        local = local_icon_path(app["package"]) if app.get("installed") else None
        if local:
            img = self._load(local, (px, px))
        elif enabled() and app.get("icon_url"):
            path = self._cache_path(app["icon_url"])
            if os.path.isfile(path):
                img = self._load(path, (px, px))
            elif app["icon_url"] in self._failed:
                img = None
            else:
                self._request(app["icon_url"])
                return None  # not cached in memory: retried after download
        self._mem[key] = img
        return img

    def screenshot(self, url, size=(320, 170)):
        """(image or None, state) where state is 'ok' | 'loading' | 'failed' | 'off'."""
        if not enabled():
            return None, "off"
        key = (url, "shot", size)
        if key in self._mem:
            return self._mem[key], "ok"
        path = self._cache_path(url)
        if os.path.isfile(path):
            img = self._load(path, size, fit=True)
            self._mem[key] = img
            return img, "ok" if img else "failed"
        with self._lock:
            if url in self._failed:
                return None, "failed"
        self._request(url)
        return None, "loading"

    def prefetch_shots(self, urls):
        if enabled():
            for u in urls:
                if not os.path.isfile(self._cache_path(u)):
                    self._request(u)
