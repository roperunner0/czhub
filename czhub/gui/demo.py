"""Offline demo data: sample store apps, fake GitHub. For --demo / --sim / screenshots."""
import os
import time

from .. import service
from ..store import normalise
import json

_HERE = os.path.dirname(__file__)

INSTALLED = {"desk-mode": "1.0.1", "dualradio": "1.4.0", "magscan": "1.0.2",
             "calendar": "0.1.5-m5stack1", "zeroradio": "1.1.0", "ntfyzero": "0.1.0-rev1"}
RELEASES = {
    "InstantComet/cz-desk-mode": "v1.0.1",
    "RIAL0/DualRadio": "v1.5.0",
    "unagisan69/ICOMzero": "v0.19.1",
    "nerdosity/magscan": "1.0.2",
    "journey-ad/M5CardputerZero-CardShot": None,
    "CardputerZero/Calendar": "v0.1.6",
    "andreahaku/zeroradio": "v1.3.0",
    "matqua/ntfyzero": "v0.1.0",
    "bradmcnally/bitmap16dx": "v0.9.1",
    "Sudrien/ipdoit-for-cardputer-zero": "v0.3.1",
}
NOTES = """## What's new
- **Scanner view** is now 2x faster
- Added a dark theme toggle (press `T`)
- Fixed a crash when Wi-Fi drops mid-scan

## Install
Download the `.deb` below and run `sudo dpkg -i` on your CardputerZero.

![screenshot](shot.png)
"""
README = """# DualRadio

Listen to two internet radio stations and switch between them instantly.

## Features
* Station presets with the number keys
* Volume with the arrow keys
* Works over Wi-Fi or Ethernet

## Keys
| Key | Action |
|-----|--------|
| 1-9 | preset |
| Esc | quit |

Made with [LVGL](https://lvgl.io) for the M5Stack CardputerZero.
"""


class DemoHub(service.Hub):
    def __init__(self, signed_in=True, can_sign_in=True, offline=False):
        super().__init__()
        self.cfg["client_id"] = "demo" if can_sign_in else None
        self.gh.token = "demo" if signed_in else None
        self.user = None
        self.releases, self.guesses = {}, {}
        self.offline = offline
        self._rate = 4972 if signed_in else 41

    def net_check(self):
        if self.offline:
            return (False, "No internet", "Can't look up github.com. Connect to Wi-Fi from "
                    "Settings on the home screen, then press R to retry.")
        return (True, None, None)

    def load_user(self):
        if self.signed_in:
            self.user = "rabidgummy"
        return self.user

    def login_start(self):
        time.sleep(0.05)
        return {"device_code": "x", "user_code": "WDJB-MJHT",
                "verification_uri": "https://github.com/login/device",
                "expires_in": 900, "interval": 5}

    def login_poll(self, flow, sleep=time.sleep, cancelled=lambda: False):
        for _ in range(30):
            if cancelled():
                raise service.auth.AuthError("Cancelled.")
            time.sleep(0.1)
        self.gh.token = "demo"
        return self.load_user()

    def logout(self):
        self.gh.token = None
        self.user = None

    def rate(self):
        return (self._rate, 5000 if self.signed_in else 60)

    def check_installed(self, progress=None, force=False):
        ups = super().check_installed(progress, force)
        for a in self.apps:
            if a.get("present") and self.status(a) in ("update", "skipped") and \
                    not self.candidates(a):
                self.buildable(a)
        return ups

    def load_apps(self, force=False):
        if self.offline:
            raise OSError("urlopen error [Errno -3] Temporary failure in name resolution")
        with open(os.path.join(_HERE, "demo_registry.json")) as f:
            apps = normalise(json.load(f))
        for a in apps:
            a["source"] = list(a["source"]) if a["source"] else None
            a["matched_by"] = "source" if a["source"] else None
            a["installed"] = INSTALLED.get(a["package"])
            a["present"] = bool(a["installed"])
            a["store"] = True
            art = os.environ.get("CZHUB_DEMO_ART")  # test-only: folder of real store art
            if art and os.path.isdir(os.path.join(art, a["package"])):
                d = os.path.join(art, a["package"])
                files = sorted(os.listdir(d))
                if "icon.png" in files:
                    a["icon_url"] = "file://" + os.path.join(d, "icon.png")
                a["screenshots"] = ["file://" + os.path.join(d, f) for f in files
                                    if f != "icon.png"][:6]
        self.apps = apps
        self.registry_age = 60
        return apps

    def resolve(self, app):
        return app["source"]

    def release(self, app, force=False):
        if not app["source"]:
            return None
        key = "/".join(app["source"])
        tag = RELEASES.get(key)
        info = None
        if tag:
            from ..versions import clean_tag
            v = clean_tag(tag)
            pkg = app["package"]
            assets = [{"name": f"{pkg}_{v}_arm64.deb", "size": 1843200, "url": "demo",
                       "digest": "sha256:" + "ab" * 32},
                      {"name": f"{pkg}_{v}_amd64.deb", "size": 1900000, "url": "demo"},
                      {"name": "Source code.tar.gz", "size": 90000, "url": "demo"}]
            if key == "CardputerZero/Calendar":
                assets = [{"name": "calendar-src.zip", "size": 50000, "url": "demo"}]
            if key == "andreahaku/zeroradio":
                assets = []  # like RaspyJack: release predates the port, no .deb
            if key == "unagisan69/ICOMzero":
                assets = [{"name": "icomzero-linux-aarch64", "size": 2400000, "url": "demo"}]
            info = {"tag": tag, "version": v, "name": tag, "body": NOTES,
                    "date": "2026-11-20", "assets": assets}
        self.releases[key] = {"ts": time.time(), "rel": info}
        return info

    _bg = True

    def bg_status(self):
        return True, self._bg

    def bg_set(self, on):
        time.sleep(0.2)
        DemoHub._bg = on
        return on

    def _refresh_report(self):
        pass  # never write the real report from demo/sim

    def write_report(self, path=None):
        ups = self.updates()
        return {"ts": int(time.time()), "count": len(ups), "updates": []}

    @staticmethod
    def read_report():
        return {"ts": int(time.time()) - 2 * 3600, "count": 2, "updates": []}

    def candidates(self, app):
        from .. import installer
        rel = self.cached_release(app)
        return installer.pick(rel["assets"], "arm64", app["package"]) if rel else []

    def find_tracked_package(self, app):
        return None

    def buildable(self, app, force=False):
        rel = self.cached_release(app)
        if rel and app["source"] == ["CardputerZero", "Calendar"]:
            rel["buildable"] = "packaging"
        if rel and app["source"] == ["andreahaku", "zeroradio"]:
            rel.update(buildable=None, main_buildable="packaging", pre_port=True)
        return rel.get("buildable") if rel else None

    def branch_head(self, app, force=False):
        time.sleep(0.1)
        return {"branch": "main", "sha": "f07d36f9e1c2", "date": "2026-11-27",
                "message": "fix(install): add python3-pyte + python3-libgpiod"}

    def install_source(self, app, branch=False, progress=None, cancelled=lambda: False,
                       step=None, confirm=None):
        say = step or (lambda s: None)
        say("download")
        for i in range(1, 9):
            if progress:
                progress(i * 3_000_000, 0)
            time.sleep(0.12)
        for st in ("check", "build", "package", "install"):
            say(st)
            time.sleep(0.25)
        rel = self.cached_release(app)
        before = app["installed"]
        after = ("1.1.0+git20261127.f07d36f" if branch else rel["version"]) + "-m5stack1"
        app["installed"] = after
        app["present"] = True
        return {"package": app["package"], "version": after, "before": before, "after": after,
                "changed": True, "still_behind": False, "verified": False, "log": ["(demo)"],
                "wrapped": False, "from_source": True}

    def repo_app(self, owner, repo, package=None, title=None):
        a = super().repo_app(owner, repo, package, title)
        a["installed"] = None
        a["present"] = False
        return a

    def install(self, app, cand, progress=None, cancelled=lambda: False, step=None,
                confirm=None):
        say = step or (lambda s: None)
        say("download")
        total = cand["asset"]["size"]
        for i in range(1, 11):
            if cancelled():
                from ..installer import InstallError
                raise InstallError("Download cancelled.")
            if progress:
                progress(total * i // 10, total)
            time.sleep(0.15)
        say("check")
        time.sleep(0.3)
        if cand["kind"] != "deb":
            say("wrap")
            time.sleep(0.3)
        say("install")
        time.sleep(0.6)
        rel = self.cached_release(app)
        before = app["installed"]
        app["installed"] = rel["version"]
        app["present"] = True
        return {"package": app["package"], "version": rel["version"],
                "before": before, "after": rel["version"], "changed": before != rel["version"],
                "still_behind": False,
                "verified": bool(cand["asset"].get("digest")), "log": ["(demo)"],
                "wrapped": cand["kind"] != "deb"}

    def uninstall(self, app):
        time.sleep(0.5)
        app["installed"] = None
        app["present"] = False
        return []

    def readme(self, app):
        from ..textfmt import plain
        return plain(README)
