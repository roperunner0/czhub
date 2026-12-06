"""Install apps from GitHub releases.

What can be installed (in order of preference):
  1. a .deb built for this CPU (or "all")      -> installed with apt/dpkg
  2. a single program built for this CPU       -> wrapped into a .deb
  3. a single Python script (.py)              -> wrapped into a .deb
Archives (.zip/.tar.gz) and source-only releases aren't installed: they
need a human to decide what to run.

Safety checks before anything is installed:
  - the download's SHA-256 must match GitHub's published digest (when GitHub
    provides one; it does for assets uploaded since mid-2025)
  - a .deb must be for this CPU, and its package name must match the store
    app (otherwise the user is warned and must confirm)
  - a program must be an ELF binary for this CPU
Nothing runs as root except dpkg/apt themselves. A normal user installs
and removes through czhub's root helper (helper.py), which downloads the
release from GitHub itself and runs the same checks again.
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request

from . import config
from .http import USER_AGENT

APP_PREFIX = "/usr/share/APPLaunch"
WRAP_PREFIX = "czgh-"            # package name prefix for wrapped apps
TRACK_FILE = "installed.json"     # in CONFIG_DIR

# ELF e_machine values
ELF_MACHINE = {"arm64": 183, "amd64": 62, "armhf": 40, "i386": 3}
ARCH_WORDS = {
    "arm64": ("arm64", "aarch64", "armv8"),
    "amd64": ("amd64", "x86_64", "x64"),
    "armhf": ("armhf", "armv7", "arm32", "armv6"),
    "i386": ("i386", "i686", "x86"),
}
SKIP_EXT = (".sha256", ".sha512", ".md5", ".sig", ".asc", ".txt", ".md", ".json",
            ".pem", ".sbom", ".spdx", ".intoto.jsonl")
ARCHIVE_EXT = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".7z", ".tar")


class InstallError(Exception):
    pass


# ───────────────────────────── system ─────────────────────────────

def system_arch():
    if os.environ.get("CZHUB_ARCH"):
        return os.environ["CZHUB_ARCH"]
    if shutil.which("dpkg"):
        r = subprocess.run(["dpkg", "--print-architecture"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    m = platform.machine().lower()
    return {"aarch64": "arm64", "x86_64": "amd64", "armv7l": "armhf"}.get(m, m)


def root_cmd(cmd):
    """The command as is when running as root. A normal user goes through
    czhub's helper instead, so this never reaches for sudo."""
    if os.geteuid() == 0:
        return cmd
    raise InstallError("czhub needs admin rights for this. Its installer service does "
                       "installs; run this as root only from the Terminal.")


def _run(cmd, log, timeout=900):
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    log.append("$ " + " ".join(cmd))
    log.extend((r.stdout + r.stderr).strip().splitlines()[-40:])
    return r.returncode


# ────────────────── apps on the launcher ──────────────────

def _app_paths():
    """Every path under APP_PREFIX that marks one app: an app directory and a
    .desktop entry. This reads the filesystem, not dpkg, so an app someone
    copied in by hand counts too."""
    out = []
    for sub, keep in (("apps", lambda n: True),
                      ("applications", lambda n: n.endswith(".desktop"))):
        d = os.path.join(APP_PREFIX, sub)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        out += [os.path.join(d, n) for n in names if keep(n)]
    return out


def _owners(paths):
    """{path: package} for the paths dpkg owns.

    One `dpkg -S` call with every path: `dpkg -S` per path would be dozens of
    processes on a 1 GHz Pi. Paths dpkg doesn't own are simply absent.
    """
    if not paths or not shutil.which("dpkg"):
        return {}
    r = subprocess.run(["dpkg", "-S"] + paths, capture_output=True, text=True)
    want = set(paths)
    out = {}
    for line in r.stdout.splitlines():
        pkg, sep, path = line.partition(": ")
        if not sep or path not in want:
            continue
        # "pkg1, pkg2: path" for a diverted file; the first owner will do.
        out[path] = pkg.split(",")[0].strip().split(":", 1)[0]
    return out


def _desktop_name(path):
    """The Name= of a .desktop entry: what the launcher calls the app."""
    try:
        with open(path, errors="replace") as f:
            for line in f:
                if line.startswith("Name="):
                    return line[5:].strip() or None
    except OSError:
        pass
    return None


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _title_fits(pkg, base, name):
    """Whether a .desktop Name= is the right title for the package that owns it.

    A package normally owns the entry named after it. But the launcher package
    owns one of the apps it ships, so its entry's name ("ZClaw") would be the
    wrong title for the package as a whole: fall back to the package name then.
    """
    if not name:
        return False
    if not pkg:
        return True
    p, b = _squash(pkg), _squash(base)
    related = b and (b == p or p.endswith(b) or p.startswith(b) or b.startswith(p))
    return bool(related) or _squash(name) == p


def launcher_apps():
    """Every app the launcher shows, as {key: {"package", "title"}}.

    key is the owning package name, or the app's own name on disk when no
    package owns it. package is None for a hand-copied app: czhub can list it
    but has no version to compare. title is the launcher's own Name=, when that
    name belongs to the app as a whole.
    """
    paths = _app_paths()
    owners = _owners(paths)
    apps = {}
    for p in paths:
        base = os.path.basename(p)
        desktop = base.endswith(".desktop")
        if desktop:
            base = base[:-len(".desktop")]
        pkg = owners.get(p)
        key = pkg or base
        info = apps.setdefault(key, {"package": pkg, "title": None})
        if pkg:
            info["package"] = pkg
        if desktop and not info["title"]:
            name = _desktop_name(p)
            if _title_fits(pkg, base, name):
                info["title"] = name
    return apps


def deb_homepages(packages):
    """{package: Homepage} for the installed packages that declare one.

    A hand-built .deb often points at its own GitHub repo here, which is the
    only automatic link czhub gets for an app that isn't in the store.
    """
    packages = [p for p in packages if p]
    if not packages or not shutil.which("dpkg-query"):
        return {}
    r = subprocess.run(["dpkg-query", "-W", "-f=${Package}\t${Homepage}\n"] + packages,
                       capture_output=True, text=True)
    out = {}
    for line in r.stdout.splitlines():
        pkg, sep, home = line.partition("\t")
        if sep and home.strip():
            out[pkg] = home.strip()
    return out


# ─────────────────────────── picking assets ───────────────────────────

def _arch_of_name(name):
    n = name.lower()
    if re.search(r"[_\-.]all\.deb$", n):
        return "all"
    for arch, words in ARCH_WORDS.items():
        if any(re.search(rf"(^|[^a-z0-9]){w}([^a-z0-9]|$)", n) for w in words):
            return arch
    return None


def classify(asset, arch):
    """('deb'|'bin'|'py'|None, reason) for one release asset."""
    n = asset["name"].lower()
    if n.endswith(SKIP_EXT):
        return None, "checksum/doc file"
    a = _arch_of_name(n)
    if n.endswith(".deb"):
        if a in (arch, "all"):
            return "deb", ""
        if a is None:
            return "deb", "CPU not in name; checked after download"
        return None, f"built for {a}"
    if n.endswith(ARCHIVE_EXT):
        return None, "archive (not installed automatically)"
    if n.endswith(".py"):
        return "py", ""
    if n.endswith((".exe", ".msi", ".dmg", ".pkg", ".apk", ".rpm", ".appimage", ".whl",
                   ".uf2", ".hex", ".img", ".iso")):
        return None, "not a Linux program for this device"
    if a == arch and not re.search(r"(darwin|macos|windows|win64|win32)", n):
        return "bin", "checked after download"  # ELF + CPU verified in check()
    return None, "no CPU type in the name"


def pick(assets, arch, package_hint=None):
    """Installable candidates, best first: [{'kind', 'asset', 'note'}]."""
    out = []
    for a in assets:
        kind, note = classify(a, arch)
        if not kind:
            continue
        score = {"deb": 300, "bin": 200, "py": 100}[kind]
        if _arch_of_name(a["name"]) == arch:
            score += 30
        elif _arch_of_name(a["name"]) == "all":
            score += 20
        n = a["name"].lower()
        if package_hint and n.startswith(package_hint.lower()):
            score += 15
        if re.search(r"(dbg|debug|dev|-src|source)", n):
            score -= 50
        out.append({"kind": kind, "asset": a, "note": note, "score": score})
    out.sort(key=lambda c: -c["score"])
    return out


# ───────────────────────────── download ─────────────────────────────

def download(asset, progress=None, cancelled=lambda: False):
    """Download to the cache dir and verify the digest. Returns the file path."""
    dest_dir = os.path.join(config.CACHE_DIR, "downloads")
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(asset["name"]) or "download"
    path = os.path.join(dest_dir, name)
    tmp = path + ".part"
    req = urllib.request.Request(asset["url"], headers={"User-Agent": USER_AGENT,
                                                        "Accept": "application/octet-stream"})
    h = hashlib.sha256()
    total = asset.get("size") or 0
    got = 0
    with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
        total = int(resp.headers.get("Content-Length") or total or 0)
        while True:
            if cancelled():
                f.close()
                os.remove(tmp)
                raise InstallError("Download cancelled.")
            chunk = resp.read(64 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if progress:
                progress(got, total)
    digest = (asset.get("digest") or "").lower()
    if digest.startswith("sha256:"):
        if h.hexdigest() != digest.split(":", 1)[1]:
            os.remove(tmp)
            raise InstallError("Download check failed: the file doesn't match GitHub's "
                               "checksum. Nothing was installed. Try again.")
        verified = True
    else:
        verified = False
    os.replace(tmp, path)
    return path, verified, h.hexdigest()


# ───────────────────────────── checks ─────────────────────────────

def deb_info(path):
    r = subprocess.run(["dpkg-deb", "-f", path, "Package", "Version", "Architecture"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise InstallError("That file isn't a valid .deb package.")
    info = {}
    for line in r.stdout.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            info[k.strip()] = v.strip()
    return info


def elf_arch_ok(path, arch):
    with open(path, "rb") as f:
        head = f.read(20)
    if head[:4] != b"\x7fELF":
        return False, "not a Linux program (no ELF header)"
    endian = "little" if head[5] == 1 else "big"
    machine = int.from_bytes(head[18:20], endian)
    want = ELF_MACHINE.get(arch)
    if want is not None and machine != want:
        names = {v: k for k, v in ELF_MACHINE.items()}
        return False, f"built for {names.get(machine, 'another CPU')}, not {arch}"
    return True, ""


def check(path, kind, arch, expect_package=None):
    """Inspect a downloaded file. Returns dict with info + warnings, or raises."""
    out = {"warnings": []}
    if kind == "deb":
        info = deb_info(path)
        out.update(package=info.get("Package"), version=info.get("Version"),
                   arch=info.get("Architecture"))
        if out["arch"] not in (arch, "all"):
            raise InstallError(f"This package is for {out['arch']} computers, "
                               f"not this one ({arch}).")
        if expect_package and out["package"] != expect_package:
            out["warnings"].append(
                f"Package is named '{out['package']}', not '{expect_package}'. "
                "It will install alongside the store version, not replace it.")
    elif kind == "bin":
        ok, why = elf_arch_ok(path, arch)
        if not ok:
            raise InstallError(f"This program can't run here: {why}.")
    elif kind == "py":
        with open(path, "rb") as f:
            if b"\0" in f.read(4096):
                raise InstallError("That .py file isn't a text Python script.")
    return out


# ───────────────────────────── wrapping ─────────────────────────────

def wrap_name(owner, repo):
    s = re.sub(r"[^a-z0-9]+", "-", f"{repo}".lower()).strip("-")
    o = re.sub(r"[^a-z0-9]+", "-", owner.lower()).strip("-")
    return f"{WRAP_PREFIX}{o}-{s}"[:60].rstrip("-")


def deb_version(tag):
    v = re.sub(r"^[^0-9]*", "", tag or "")
    v = re.sub(r"[^A-Za-z0-9.+~-]", ".", v)
    return v if v and v[0].isdigit() else "0~" + re.sub(r"[^A-Za-z0-9.+~]", "", tag or "0")


def wrap(path, kind, owner, repo, tag, title=None, terminal=True, icon=None):
    """Build a .deb around a single program or script. Returns (deb_path, package)."""
    pkg = wrap_name(owner, repo)
    ver = deb_version(tag)
    title = title or repo
    appdir = f"{APP_PREFIX}/apps/{pkg}"
    stage = tempfile.mkdtemp(prefix="czhub-wrap-")
    try:
        for d in ("/DEBIAN", f"{APP_PREFIX}/applications", f"{APP_PREFIX}/bin",
                  f"{APP_PREFIX}/share/images", appdir):
            os.makedirs(stage + d, exist_ok=True)
        fname = os.path.basename(path)
        target = stage + appdir + "/" + fname
        shutil.copy(path, target)
        os.chmod(target, 0o755)
        runner = f"python3 {appdir}/{fname}" if kind == "py" else f"{appdir}/{fname}"
        launcher = stage + f"{APP_PREFIX}/bin/{pkg}"
        with open(launcher, "w") as f:
            f.write(f'#!/bin/sh\ncd {appdir}\nexec {runner} "$@"\n')
        os.chmod(launcher, 0o755)
        icon_rel = f"share/images/{pkg}.png"
        icon_src = icon or os.path.join(os.path.dirname(__file__), "gui", "wrap_icon.png")
        if os.path.exists(icon_src):
            shutil.copy(icon_src, stage + f"{APP_PREFIX}/{icon_rel}")
        with open(stage + f"{APP_PREFIX}/applications/{pkg}.desktop", "w") as f:
            f.write("[Desktop Entry]\n"
                    f"Name={title}\n"
                    f"Exec={APP_PREFIX}/bin/{pkg}\n"
                    f"Terminal={'true' if terminal else 'false'}\n"
                    f"Icon={icon_rel}\n"
                    "Type=Application\n")
        depends = "Depends: python3\n" if kind == "py" else ""
        with open(stage + "/DEBIAN/control", "w") as f:
            f.write(f"Package: {pkg}\nVersion: {ver}\nArchitecture: "
                    f"{'all' if kind == 'py' else system_arch()}\n"
                    "Maintainer: czhub <noreply@localhost>\nSection: APPLaunch\n"
                    f"Priority: optional\nHomepage: https://github.com/{owner}/{repo}\n"
                    f"{depends}"
                    f"Description: {title} (installed from GitHub by czhub)\n"
                    f" Wrapped from release {tag} asset {fname}.\n")
        out_dir = os.path.join(config.CACHE_DIR, "downloads")
        os.makedirs(out_dir, exist_ok=True)
        deb = os.path.join(out_dir, f"{pkg}_{ver}.deb")
        r = subprocess.run(["dpkg-deb", "--root-owner-group", "-b", stage, deb],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise InstallError("Couldn't build the package: " + r.stderr.strip()[-200:])
        return deb, pkg
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ─────────────────────────── install / remove ───────────────────────────

def install_deb(path, log):
    """Install with apt (pulls in dependencies), falling back to dpkg.

    --reinstall matters: without it apt skips a .deb whose version is
    already installed ("already the newest version") and exits 0, so a
    rebuilt package with the same version number never lands.
    """
    path = os.path.abspath(path)
    if shutil.which("apt-get"):
        rc = _run(root_cmd(["apt-get", "install", "-y", "--reinstall", "--allow-downgrades",
                            "-o", "Dpkg::Options::=--force-confnew", path]), log)
        if rc == 0:
            return
        log.append("apt-get failed; trying dpkg directly")
    rc = _run(root_cmd(["dpkg", "-i", path]), log)
    if rc != 0:
        raise InstallError("Install failed. The package may need other packages that "
                           "aren't available. See the log.")


def uninstall_root(package, log):
    rc = _run(root_cmd(["dpkg", "-r", package]), log)
    if rc != 0:
        raise InstallError(f"Couldn't remove {package}. See the log.")


def uninstall(package, log):
    if os.geteuid() == 0:
        uninstall_root(package, log)
    else:
        from . import helper
        res = helper.call({"op": "remove", "package": package})
        log.extend(res.get("log") or [])
    untrack(package)


# ───────────────────────────── tracking ─────────────────────────────

def _track_path():
    return os.path.join(config.CONFIG_DIR, TRACK_FILE)


def _user_config_dirs():
    """This user's czhub config dir, plus every user's when running as root
    (the background checker runs as root and must see all users' installs)."""
    dirs = [config.CONFIG_DIR]
    if os.geteuid() == 0:
        import glob
        dirs += glob.glob("/home/*/.config/czhub") + ["/root/.config/czhub"]
    seen, out = set(), []
    for d in dirs:
        r = os.path.realpath(d)
        if r not in seen and os.path.isdir(r):
            seen.add(r)
            out.append(r)
    return out


def _load_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def tracked(all_users=False):
    if not all_users:
        return _load_json(_track_path())
    out = {}
    for d in _user_config_dirs():
        out.update(_load_json(os.path.join(d, TRACK_FILE)))
    return out


def track(package, **info):
    data = tracked()
    data[package] = dict(info, installed_at=int(time.time()))
    unskip(package)
    os.makedirs(config.CONFIG_DIR, mode=0o700, exist_ok=True)
    with open(_track_path(), "w") as f:
        json.dump(data, f, indent=1)


def untrack(package):
    data = tracked()
    if data.pop(package, None) is not None:
        with open(_track_path(), "w") as f:
            json.dump(data, f, indent=1)


# ───────────────────────────── one call ─────────────────────────────

def install_candidate(cand, owner, repo, tag, title=None, expect_package=None,
                      progress=None, cancelled=lambda: False, step=None, confirm=None):
    """Download, check, (wrap), install and track one candidate.

    step(name) is called as stages change; confirm(warnings) -> bool is
    called if checks produced warnings. Returns a result dict.
    """
    if os.geteuid() != 0:
        return _install_via_helper(cand, owner, repo, tag, title, expect_package, progress,
                                   cancelled, step, confirm)
    log = []
    try:
        return _install_candidate(cand, owner, repo, tag, title, expect_package, progress,
                                  cancelled, step, confirm, log)
    except InstallError as e:
        e.log = log
        raise


def _install_via_helper(cand, owner, repo, tag, title, expect_package, progress, cancelled,
                        step, confirm):
    from . import helper
    say = step or (lambda s: None)
    res = helper.call({"op": "install", "repo": f"{owner}/{repo}", "tag": tag,
                       "asset": cand["asset"]["name"], "title": title or repo,
                       "expect_package": expect_package},
                      step=say, progress=progress, confirm=confirm, cancelled=cancelled)
    track(res["package"], repo=f"{owner}/{repo}", tag=tag, asset=cand["asset"]["name"],
          kind=res.get("kind", cand["kind"]), sha256=res.get("sha256"),
          verified=bool(res.get("verified")), title=title or repo)
    say("done")
    return {"package": res["package"], "version": res.get("version"),
            "verified": bool(res.get("verified")), "log": res.get("log") or [],
            "wrapped": bool(res.get("wrapped"))}


def _install_candidate(cand, owner, repo, tag, title, expect_package, progress, cancelled,
                       step, confirm, log):
    arch = system_arch()
    say = step or (lambda s: None)
    say("download")
    path, verified, sha = download(cand["asset"], progress=progress, cancelled=cancelled)
    say("check")
    info = check(path, cand["kind"], arch, expect_package)
    if info["warnings"] and confirm and not confirm(info["warnings"]):
        raise InstallError("Cancelled.")
    if cand["kind"] in ("bin", "py"):
        say("wrap")
        path, pkg = wrap(path, cand["kind"], owner, repo, tag, title=title)
        version = deb_version(tag)
    else:
        pkg, version = info["package"], info["version"]
    say("install")
    install_deb(path, log)
    track(pkg, repo=f"{owner}/{repo}", tag=tag, asset=cand["asset"]["name"],
          kind=cand["kind"], sha256=sha, verified=verified, title=title or repo)
    say("done")
    return {"package": pkg, "version": version, "verified": verified, "log": log,
            "wrapped": cand["kind"] != "deb"}


# ───────────────────────── skipped versions ─────────────────────────
# "Skip this version": don't nag about one release tag of one app.

SKIP_FILE = "skipped.json"


def skipped(all_users=False):
    if not all_users:
        return _load_json(os.path.join(config.CONFIG_DIR, SKIP_FILE))
    out = {}
    for d in _user_config_dirs():
        out.update(_load_json(os.path.join(d, SKIP_FILE)))
    return out


def skip(package, tag):
    data = skipped()
    data[package] = tag
    os.makedirs(config.CONFIG_DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(config.CONFIG_DIR, SKIP_FILE), "w") as f:
        json.dump(data, f, indent=1)


def unskip(package):
    data = skipped()
    if data.pop(package, None) is not None:
        with open(os.path.join(config.CONFIG_DIR, SKIP_FILE), "w") as f:
            json.dump(data, f, indent=1)
