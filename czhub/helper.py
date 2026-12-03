"""czhub's root helper: the only part of czhub that runs as root.

The app runs as a normal user. To install, remove, or switch the background
checker it asks this helper over a Unix socket. systemd starts one helper
per connection (czhub-helper.socket, Accept=yes), so nothing runs at idle.

The helper trusts nothing the app sends it:
  - install takes a repo, a release tag and an asset name. The helper asks
    GitHub for that release and downloads the asset itself, so only a file
    really published on GitHub can be installed. The SHA-256 is checked
    against GitHub's digest when GitHub has one.
  - the package must be an APPLaunch app (it ships a .desktop file in
    /usr/share/APPLaunch/applications) and must not replace a package the
    system needs (Essential, or Priority required/important).
  - remove only takes packages that are APPLaunch apps, with the same
    system-package guard.
  - the timer op switches czhub's own update-check timer and nothing else.

Protocol: one JSON object per line, both ways.
  app -> helper: {"op":"install","repo":"o/r","tag":"v1","asset":"x.deb",
                  "title":"X","expect_package":"x"}
                 {"op":"remove","package":"x"}  {"op":"timer","on":true}
                 {"op":"ping"}
  helper -> app: {"type":"step","step":"download|check|wrap|install"}
                 {"type":"progress","done":N,"total":N}
                 {"type":"confirm","warnings":[...]}  (app replies {"accept":bool})
                 {"type":"done",...}  or  {"type":"error","msg":"...","log":[...]}
"""
import fcntl
import json
import os
import re
import socket
import struct
import subprocess
import sys
import urllib.parse

from . import installer
from .installer import InstallError

SOCKET = "/run/czhub-helper.sock"
STATE = "/var/lib/czhub/helper-installed.json"
LOCK = "/run/czhub-helper.lock"
TIMER = "czhub-update-check.timer"
API = "https://api.github.com"
APP_DIR = "/usr/share/APPLaunch/applications/"

REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,99}$")
MAX_LINE = 64 * 1024


class Refused(Exception):
    pass


# ───────────────────────────── link ─────────────────────────────

class Link:
    """One JSON line each way over a stream socket."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = b""
        self.dead = False

    def send(self, obj):
        if self.dead:
            return
        try:
            self.sock.sendall((json.dumps(obj) + "\n").encode())
        except OSError:
            self.dead = True  # the app went away: treat as cancel

    def recv(self):
        while b"\n" not in self.buf:
            if len(self.buf) > MAX_LINE:
                raise Refused("Request too large.")
            data = self.sock.recv(4096)
            if not data:
                self.dead = True
                return None
            self.buf += data
        line, self.buf = self.buf.split(b"\n", 1)
        try:
            msg = json.loads(line)
        except ValueError:
            raise Refused("Bad request.") from None
        if not isinstance(msg, dict):
            raise Refused("Bad request.")
        return msg


def peer_uid(sock):
    data = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", data)[1]


# ───────────────────────────── guards ─────────────────────────────

def _text(msg, key, limit=200):
    v = msg.get(key)
    if not isinstance(v, str) or not v or len(v) > limit or "\n" in v or "\0" in v:
        raise Refused(f"Missing or bad '{key}'.")
    return v


def _protected(package):
    """True if the system needs this package (never replace or remove it)."""
    r = subprocess.run(["dpkg-query", "-W", "-f=${Essential}\t${Priority}\t${Status}", package],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return False  # not installed
    essential, priority, status = (r.stdout.split("\t") + ["", "", ""])[:3]
    if "installed" not in status:
        return False
    return essential == "yes" or priority in ("required", "important")


def _deb_is_app(path):
    r = subprocess.run(["dpkg-deb", "-c", path], capture_output=True, text=True)
    if r.returncode != 0:
        return False
    for line in r.stdout.splitlines():
        name = line.split()[-1] if line.split() else ""
        name = name.lstrip(".")
        if name.startswith(APP_DIR) and name.endswith(".desktop"):
            return True
    return False


def _installed_is_app(package):
    r = subprocess.run(["dpkg-query", "-L", package], capture_output=True, text=True)
    return r.returncode == 0 and any(
        p.startswith(APP_DIR) and p.endswith(".desktop") for p in r.stdout.splitlines())


def _load_state():
    try:
        with open(STATE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(data):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, STATE)


class _Lock:
    """One install or remove at a time (apt would fail on its own lock)."""

    def __enter__(self):
        self.f = open(LOCK, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.f.close()


# ───────────────────────────── ops ─────────────────────────────

def fetch_release(repo, tag):
    from .http import request_json
    return request_json(f"{API}/repos/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}")


def op_install(link, msg):
    repo = _text(msg, "repo", 141)
    if not REPO_RE.match(repo):
        raise Refused("Bad repo name.")
    tag = _text(msg, "tag")
    name = _text(msg, "asset")
    title = msg.get("title") if isinstance(msg.get("title"), str) else None
    title = (title or repo.split("/")[1])[:80].replace("\n", " ")
    expect = msg.get("expect_package")
    expect = expect if isinstance(expect, str) and PKG_RE.match(expect) else None
    owner, rname = repo.split("/")

    rel = fetch_release(repo, tag)
    asset = next((a for a in (rel or {}).get("assets", []) if a.get("name") == name), None)
    if not asset:
        raise Refused(f"'{name}' isn't in release {tag} of {repo}.")
    arch = installer.system_arch()
    kind, why = installer.classify(asset, arch)
    if not kind:
        raise Refused(f"'{name}' can't be installed: {why}.")

    link.send({"type": "step", "step": "download"})
    last = [0]

    def progress(done, total):
        if done - last[0] >= 64 * 1024 or done == total:
            last[0] = done
            link.send({"type": "progress", "done": done, "total": total})

    path, verified, sha = installer.download(asset, progress=progress,
                                             cancelled=lambda: link.dead)
    files = [path]
    try:
        link.send({"type": "step", "step": "check"})
        info = installer.check(path, kind, arch, expect)
        if info["warnings"]:
            link.send({"type": "confirm", "warnings": info["warnings"]})
            answer = link.recv()
            if not answer or answer.get("accept") is not True:
                raise Refused("Cancelled.")
        if kind in ("bin", "py"):
            link.send({"type": "step", "step": "wrap"})
            path, pkg = installer.wrap(path, kind, owner, rname, tag, title=title)
            files.append(path)
            version = installer.deb_version(tag)
        else:
            pkg, version = info["package"], info["version"]
        if not pkg or not PKG_RE.match(pkg):
            raise Refused("The package has a bad name.")
        if not _deb_is_app(path):
            raise Refused("This package isn't an APPLaunch app (it has no launcher entry), "
                          "so czhub won't install it.")
        if _protected(pkg):
            raise Refused(f"'{pkg}' is a system package. czhub won't replace it.")
        if link.dead:
            raise Refused("Cancelled.")
        link.send({"type": "step", "step": "install"})
        log = []
        with _Lock():
            installer.install_deb(path, log)
            state = _load_state()
            state[pkg] = {"repo": repo, "tag": tag, "asset": name}
            _save_state(state)
        return {"package": pkg, "version": version, "verified": verified, "sha256": sha,
                "kind": kind, "wrapped": kind != "deb", "log": log}
    finally:
        for f in files:
            try:
                os.remove(f)
            except OSError:
                pass


def op_remove(link, msg):
    pkg = _text(msg, "package", 100)
    if not PKG_RE.match(pkg):
        raise Refused("Bad package name.")
    if not _installed_is_app(pkg):
        raise Refused(f"'{pkg}' isn't an installed APPLaunch app.")
    if _protected(pkg):
        raise Refused(f"'{pkg}' is a system package. czhub won't remove it.")
    log = []
    with _Lock():
        installer.uninstall_root(pkg, log)
        state = _load_state()
        if state.pop(pkg, None) is not None:
            _save_state(state)
    return {"package": pkg, "log": log}


def op_timer(link, msg):
    on = msg.get("on")
    if not isinstance(on, bool):
        raise Refused("Missing 'on'.")
    action = ["enable", "--now"] if on else ["disable", "--now"]
    r = subprocess.run(["systemctl"] + action + [TIMER], capture_output=True, text=True)
    if r.returncode != 0:
        raise Refused("Couldn't change background checks: " +
                      (r.stderr.strip() or r.stdout.strip())[-160:])
    return {"on": on}


OPS = {"install": op_install, "remove": op_remove, "timer": op_timer,
       "ping": lambda link, msg: {"pong": True}}


def serve(sock):
    link = Link(sock)
    try:
        uid = peer_uid(sock)
        if uid != 0 and uid < 1000:
            raise Refused("Only a login user can ask czhub's helper.")
        msg = link.recv()
        if msg is None:
            return
        op = OPS.get(msg.get("op"))
        if not op:
            raise Refused("Unknown request.")
        link.send(dict(op(link, msg), type="done"))
    except (Refused, InstallError) as e:
        link.send({"type": "error", "msg": str(e), "log": getattr(e, "log", [])})
    except Exception as e:  # tell the app instead of leaving it hanging
        link.send({"type": "error", "msg": f"Helper failed: {e}"})
        raise


def main():
    if os.geteuid() != 0:
        sys.exit("czhub helper must run as root (started by czhub-helper.socket).")
    os.environ.setdefault("XDG_CACHE_HOME", "/var/cache")
    os.umask(0o022)
    serve(socket.socket(fileno=0))  # systemd hands over the connection on stdin


# ───────────────────────────── client ─────────────────────────────

def call(req, step=None, progress=None, confirm=None, cancelled=lambda: False,
         path=None):
    """Send one request and wait for the answer. Returns the 'done' message,
    or raises InstallError with the helper's message and log."""
    path = path or os.environ.get("CZHUB_HELPER_SOCKET", SOCKET)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(path)
    except OSError:
        s.close()
        raise InstallError("czhub's installer service isn't running. Reinstall czhub, "
                           "or restart the device.") from None
    s.settimeout(0.5)
    link = Link(s)
    try:
        link.send(req)
        while True:
            if cancelled():
                raise InstallError("Cancelled.")
            try:
                msg = link.recv()
            except socket.timeout:
                continue
            if msg is None:
                raise InstallError("czhub's installer service stopped unexpectedly.")
            t = msg.get("type")
            if t == "step" and step:
                step(msg.get("step"))
            elif t == "progress" and progress:
                progress(msg.get("done", 0), msg.get("total", 0))
            elif t == "confirm":
                ok = bool(confirm and confirm(msg.get("warnings") or []))
                link.send({"accept": ok})
            elif t == "error":
                e = InstallError(msg.get("msg") or "The installer refused.")
                e.log = msg.get("log") or []
                raise e
            elif t == "done":
                return msg
    finally:
        s.close()


if __name__ == "__main__":
    main()
