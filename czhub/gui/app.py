"""Main loop: a stack of screens, background tasks, redraw on change."""
import threading
import time
import traceback

from PIL import Image, ImageDraw

from . import ui


class Task:
    """Runs fn in a background thread so the screen never freezes."""

    def __init__(self, fn, *args, **kwargs):
        self.done = False
        self.result = None
        self.error = None
        self.progress = None
        self.cancelled = False
        self._t = threading.Thread(target=self._run, args=(fn, args, kwargs), daemon=True)
        self._t.start()

    def _run(self, fn, args, kwargs):
        try:
            self.result = fn(*args, **kwargs)
        except Exception as e:  # shown on screen
            self.error = e
            traceback.print_exc()
        self.done = True

    def wait(self, timeout=None):
        self._t.join(timeout)
        return self


class App:
    def __init__(self, hub, display, keys, sync_tasks=False):
        self.hub = hub
        self.display = display
        self.keys = keys
        self.stack = []
        self.running = True
        self.dirty = True
        self.sync_tasks = sync_tasks  # --sim: finish tasks before each frame

    # navigation
    def push(self, screen):
        screen.app = self
        self.stack.append(screen)
        screen.enter()
        self.dirty = True

    def pop(self):
        if len(self.stack) > 1:
            self.stack.pop().leave()
            self.stack[-1].resume()
        else:
            self.running = False
        self.dirty = True

    def replace_all(self, screen):
        while self.stack:
            self.stack.pop().leave()
        self.push(screen)

    @property
    def top(self):
        return self.stack[-1]

    def task(self, fn, *args, background=False, **kwargs):
        t = Task(fn, *args, **kwargs)
        if self.sync_tasks and not background:
            t.wait(60)
        return t

    def render(self):
        img = Image.new("RGB", (ui.W, ui.H), ui.BG)
        d = ImageDraw.Draw(img)
        s = self.top
        s.render(d)
        if not getattr(s, "fullscreen", False):
            ui.footer(d, s.hints())
        self.display.show(img)
        self.dirty = False
        return img

    def handle(self, key):
        from .screens import HelpScreen
        s = self.top
        if key == "help" and not isinstance(s, HelpScreen):
            self.push(HelpScreen(s.help_topic))
            return
        if s.key(key) is False and key in ("back", "backspace"):
            self.pop()
        self.dirty = True

    def run(self, on_frame=None):
        while self.running and self.stack:
            if self.top.tick():
                self.dirty = True
            art = getattr(self.hub, "art", None)
            if art is not None and art.pop_changed():
                self.dirty = True
            if self.dirty:
                img = self.render()
                if on_frame:
                    on_frame(img)
            self.keys.typing = getattr(self.top, "typing", False)
            busy = self.top.busy() or bool(art is not None and art.busy())
            key = self.keys.read(0.1 if busy else 0.5)
            if key == "__end__":
                break
            if key:
                self.handle(key)
            if not key and busy:
                time.sleep(0)  # spinner animates via tick()
