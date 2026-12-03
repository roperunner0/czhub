"""Build a .deb on the device from a release's source code.

Works for projects that follow the CardputerZero / AppBuilder packaging
convention (the same files M5Stack's scripts/pack-deb.sh uses):

    packaging/meta.env   (or scripts/packaging/meta.env)
        PKG_NAME, PKG_VERSION, PKG_REVISION, PKG_DESC, PKG_DEPENDS,
        APP_NAME, APP_EXEC, APP_TERMINAL, APP_ICON, [PKG_ARCH],
        [PKG_MAINTAINER | APP_MAINTAINER], [PKG_HOMEPAGE]
    packaging/build.sh   optional: compile / syntax-check (run as the user)
    packaging/stage.sh   required: copy files under $STAGE (run as the user)
    packaging/icon.png, app.desktop.in, preinst/postinst/prerm/postrm/config

This is a re-implementation of those conventions (not a copy of pack-deb.sh)
so czhub can set the version from the release tag and check the result.
Only dpkg/apt run as root; the developer's scripts run as the current user.
"""
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

from . import config
from .http import USER_AGENT
from .installer import InstallError, deb_version, system_arch

PACKAGING_DIRS = ("packaging", "scripts/packaging")
META_VARS = ("PKG_NAME", "PKG_VERSION", "PKG_REVISION", "PKG_DESC", "PKG_DEPENDS",
             "APP_NAME", "APP_EXEC", "APP_TERMINAL", "APP_ICON", "APP_SYSPLAUSE",
             "PKG_ARCH", "PKG_MAINTAINER", "APP_MAINTAINER", "PKG_HOMEPAGE")
INSTALL_PREFIX = "/usr/share/APPLaunch"
HOOKS = ("config", "preinst", "postinst", "prerm", "postrm")
BUILD_TIMEOUT = 45 * 60


# ───────────────────────────── preflight ─────────────────────────────

def preflight(gh, owner, repo, ref=None):
    """Which packaging dir the tag/branch has (e.g. 'scripts/packaging'), or
    None. ref=None means the default branch. Uses the contents API: one or
    two small requests, no download."""
    for d in PACKAGING_DIRS:
        if gh.file_exists(owner, repo, f"{d}/meta.env", ref=ref):
            return d
    return None


def branch_suffix(head):
    """'+git20261127.f07d36f' — sorts above the plain base version, and newer
    commits sort above older ones (by date)."""
    return f"+git{head['date'].replace('-', '')}.{head['sha'][:7]}"


# ───────────────────────────── download ─────────────────────────────

def source_url(owner, repo, tag=None, sha=None):
    if sha:
        return f"https://codeload.github.com/{owner}/{repo}/tar.gz/{sha}"
    return f"https://codeload.github.com/{owner}/{repo}/tar.gz/refs/tags/{tag}"


def download_source(owner, repo, tag, progress=None, cancelled=lambda: False, url=None):
    dest = os.path.join(config.CACHE_DIR, "src")
    os.makedirs(dest, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{owner}-{repo}-{tag}")
    path = os.path.join(dest, safe + ".tar.gz")
    req = urllib.request.Request(url or source_url(owner, repo, tag),
                                 headers={"User-Agent": USER_AGENT})
    got = 0
    with urllib.request.urlopen(req, timeout=60) as resp, open(path + ".part", "wb") as f:
        total = int(resp.headers.get("Content-Length") or 0)
        while True:
            if cancelled():
                f.close()
                os.remove(path + ".part")
                raise InstallError("Download cancelled.")
            chunk = resp.read(128 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress:
                progress(got, total)
    os.replace(path + ".part", path)
    return path


def extract(archive):
    """Extract safely (no absolute paths, no '..', no device files). Returns
    the project root (GitHub tarballs have one top-level folder)."""
    out = tempfile.mkdtemp(prefix="czhub-src-", dir=os.path.join(config.CACHE_DIR, "src"))
    with tarfile.open(archive, "r:gz") as tf:
        try:
            tf.extractall(out, filter="data")  # Python 3.12+: blocks unsafe members
        except TypeError:  # older Python: check by hand
            for m in tf.getmembers():
                p = os.path.normpath(m.name)
                if p.startswith(("/", "..")) or m.isdev() or (m.issym() and (
                        os.path.isabs(m.linkname) or ".." in m.linkname.split("/"))):
                    raise InstallError(f"Unsafe file in source archive: {m.name}")
            tf.extractall(out)
    entries = [e for e in os.listdir(out) if not e.startswith(".")]
    root = os.path.join(out, entries[0]) if len(entries) == 1 else out
    return out, root


# ───────────────────────────── packaging ─────────────────────────────

def find_packaging(root, hint=None):
    for d in ([hint] if hint else []) + list(PACKAGING_DIRS):
        if d and os.path.isfile(os.path.join(root, d, "meta.env")):
            return os.path.join(root, d)
    raise InstallError("This release has no CardputerZero packaging files "
                       "(packaging/meta.env), so czhub can't build it.")


def project_dir(root, pkg_dir):
    """Where build.sh / stage.sh run: the folder that holds packaging/
    (AppBuilder layout), or the repo root for scripts/packaging (RaspyJack)."""
    parent = os.path.dirname(pkg_dir)
    return root if os.path.basename(parent) == "scripts" else parent


def read_meta(pkg_dir):
    """Source meta.env in bash (it's shell syntax) and read the variables."""
    script = ('set -a; . "$1" >/dev/null; for v in ' + " ".join(META_VARS) +
              '; do printf "%s\\0" "${!v-}"; done')
    r = subprocess.run(["bash", "-c", script, "_", os.path.join(pkg_dir, "meta.env")],
                       capture_output=True, text=True, timeout=30, cwd=pkg_dir)
    if r.returncode != 0:
        raise InstallError("Couldn't read meta.env: " + r.stderr.strip()[-200:])
    vals = r.stdout.split("\0")
    meta = dict(zip(META_VARS, vals))
    for req in ("PKG_NAME", "PKG_DESC", "APP_EXEC"):
        if not meta.get(req):
            raise InstallError(f"meta.env is missing {req}.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", meta["PKG_NAME"]):
        raise InstallError(f"meta.env has an invalid package name: {meta['PKG_NAME']!r}")
    return meta


def _run(cmd, cwd, env, log, what, timeout=BUILD_TIMEOUT):
    log.append(f"-- {what}")
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise InstallError(f"{what} took too long and was stopped.")
    out = (r.stdout + r.stderr).strip().splitlines()
    log.extend(out[-60:])
    if r.returncode != 0:
        tail = out[-1] if out else ""
        raise InstallError(f"{what} failed. {tail[:120]}".strip())


def build_deb(root, tag, hint=None, step=None, log=None, version_suffix=None):
    """Run build.sh + stage.sh and pack the .deb. Returns (deb, package, version).
    With version_suffix (branch builds) the version is meta.env's PKG_VERSION
    plus the suffix, since there's no release tag to take it from."""
    log = log if log is not None else []
    say = step or (lambda s: None)
    pkg_dir = find_packaging(root, hint)
    proj = project_dir(root, pkg_dir)
    meta = read_meta(pkg_dir)
    stage_sh = os.path.join(pkg_dir, "stage.sh")
    if not os.path.isfile(stage_sh):
        raise InstallError("The packaging has no stage.sh, so czhub can't build it.")

    pkg = meta["PKG_NAME"]
    if version_suffix:
        upstream = (meta["PKG_VERSION"] or "0") + version_suffix
    else:
        upstream = deb_version(tag) if tag else (meta["PKG_VERSION"] or "0")
    revision = meta["PKG_REVISION"] or "m5stack1"
    version = f"{upstream}-{revision}"
    arch = meta["PKG_ARCH"] or system_arch()
    if arch not in ("all", system_arch()):
        raise InstallError(f"This project builds for {arch}, not this device ({system_arch()}).")
    app_dir = f"{INSTALL_PREFIX}/apps/{pkg}"
    log.append(f"== {pkg} {version} ({arch}) from {os.path.basename(root)}")

    env = dict(os.environ, PKG_NAME=pkg, PKG_VERSION=upstream, PKG_REVISION=revision,
               INSTALL_PREFIX=INSTALL_PREFIX, APP_INSTALL_DIR=app_dir,
               PACKAGING_DIR=os.path.relpath(pkg_dir, proj))

    build_sh = os.path.join(pkg_dir, "build.sh")
    if os.path.isfile(build_sh):
        say("build")
        _run(["bash", build_sh], proj, env, log, "build.sh")

    say("package")
    stage = tempfile.mkdtemp(prefix="czhub-stage-")
    try:
        for d in ("/DEBIAN", f"{INSTALL_PREFIX}/applications", f"{INSTALL_PREFIX}/bin",
                  f"{INSTALL_PREFIX}/share/images", app_dir):
            os.makedirs(stage + d, exist_ok=True)
        icon = os.path.join(pkg_dir, "icon.png")
        if os.path.isfile(icon):
            shutil.copy(icon, f"{stage}{INSTALL_PREFIX}/share/images/{pkg}.png")
        env["STAGE"] = stage
        _run(["bash", stage_sh], proj, env, log, "stage.sh")

        # .desktop
        fields = {"APP_NAME": meta["APP_NAME"] or pkg, "APP_EXEC": meta["APP_EXEC"],
                  "APP_TERMINAL": meta["APP_TERMINAL"] or "false",
                  "APP_ICON": meta["APP_ICON"] or f"share/images/{pkg}.png",
                  "APP_SYSPLAUSE": meta["APP_SYSPLAUSE"] or "true"}
        tmpl = os.path.join(pkg_dir, "app.desktop.in")
        if os.path.isfile(tmpl):
            with open(tmpl) as f:
                desktop = f.read()
            for k, v in fields.items():
                desktop = desktop.replace("{{" + k + "}}", v)
        else:
            desktop = ("[Desktop Entry]\n"
                       f"Name={fields['APP_NAME']}\nExec={fields['APP_EXEC']}\n"
                       f"Terminal={fields['APP_TERMINAL']}\nSysplause={fields['APP_SYSPLAUSE']}\n"
                       f"Icon={fields['APP_ICON']}\nType=Application\n")
        with open(f"{stage}{INSTALL_PREFIX}/applications/{pkg}.desktop", "w") as f:
            f.write(desktop)

        # control
        maint = meta["PKG_MAINTAINER"] or meta["APP_MAINTAINER"] or "unknown <noreply@localhost>"
        lines = [f"Package: {pkg}", f"Version: {version}", f"Architecture: {arch}",
                 f"Maintainer: {maint}", "Section: APPLaunch", "Priority: optional"]
        if meta["PKG_HOMEPAGE"]:
            lines.append(f"Homepage: {meta['PKG_HOMEPAGE']}")
        if meta["PKG_DEPENDS"]:
            lines.append(f"Depends: {meta['PKG_DEPENDS']}")
        lines.append(f"Description: {meta['PKG_DESC']}")
        lines.append(f" Built on this device by czhub from source "
                     f"{'tag ' + tag if tag else 'commit ' + (version_suffix or '')}.")
        with open(f"{stage}/DEBIAN/control", "w") as f:
            f.write("\n".join(lines) + "\n")

        for hook in HOOKS:
            src = os.path.join(pkg_dir, hook)
            if os.path.isfile(src):
                shutil.copy(src, f"{stage}/DEBIAN/{hook}")
                os.chmod(f"{stage}/DEBIAN/{hook}", 0o755)

        for base, _, files in os.walk(f"{stage}{INSTALL_PREFIX}/bin"):
            for fn in files:
                os.chmod(os.path.join(base, fn), 0o755)
        for base, _, files in os.walk(stage + app_dir):
            for fn in files:
                if fn.endswith(".sh"):
                    os.chmod(os.path.join(base, fn), 0o755)

        out_dir = os.path.join(config.CACHE_DIR, "downloads")
        os.makedirs(out_dir, exist_ok=True)
        deb = os.path.join(out_dir, f"{pkg}_{version}_{arch}.deb")
        _run(["dpkg-deb", "--root-owner-group", "-b", stage, deb], proj, env, log, "dpkg-deb",
             timeout=15 * 60)
        log.append(f"-- built {deb} ({os.path.getsize(deb) // 1024} KB)")
        return deb, pkg, version
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def install_from_source(owner, repo, tag, hint=None, expect_package=None, title=None,
                        progress=None, cancelled=lambda: False, step=None, confirm=None,
                        url=None, head=None):
    """Download → build → install → track. Returns a result dict like
    installer.install_candidate()."""
    from . import installer
    log = []
    say = step or (lambda s: None)
    workdir = None
    try:
        say("download")
        if head:  # branch build: exact commit, not a tag
            url = url or source_url(owner, repo, sha=head["sha"])
            label = f"{head['branch']}@{head['sha'][:7]}"
        else:
            label = tag
        archive = download_source(owner, repo, label, progress, cancelled, url=url)
        say("check")
        workdir, root = extract(archive)
        deb, pkg, version = build_deb(root, None if head else tag, hint, step=say, log=log,
                                      version_suffix=branch_suffix(head) if head else None)
        warnings = []
        if expect_package and pkg != expect_package:
            warnings.append(f"This builds a package named '{pkg}', not '{expect_package}'. "
                            "It will install alongside the store version.")
        if warnings and confirm and not confirm(warnings):
            raise InstallError("Cancelled.")
        if os.geteuid() != 0:
            # The helper installs only releases it downloads from GitHub itself,
            # never a .deb built here. The user installs this one by hand.
            keep = os.path.join(config.CACHE_DIR, "downloads", os.path.basename(deb))
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            shutil.copy(deb, keep)
            raise InstallError("Built, but not installed: czhub installs only GitHub "
                               "releases. To install this build, open the Terminal and "
                               f"run: sudo apt install {keep}")
        say("install")
        installer.install_deb(deb, log)
        installer.track(pkg, repo=f"{owner}/{repo}", tag=label, asset="source",
                        kind="source-branch" if head else "source", sha256=None,
                        verified=False, title=title or repo)
        say("done")
        return {"package": pkg, "version": version, "verified": False, "log": log,
                "wrapped": False, "from_source": True, "branch": bool(head)}
    except InstallError as e:
        e.log = log
        raise
    finally:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
