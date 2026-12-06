"""Shared logic for the GUI and CLI: apps, repo matching, release checks."""
import json
import os
import re
import socket
import ssl
import time
import urllib.error

from . import auth, config, installer
from .github import GitHub, parse_repo
from .http import HTTPError, request_json
from .store import load_registry, normalise
from .textfmt import plain
from .versions import clean_tag, installed_all, newer

REGISTRY_TTL = 6 * 3600
RELEASE_TTL = 3 * 3600
CACHE_VERSION = 2  # bump when the cached release shape changes

# App status values
UPDATE = "update"          # installed and GitHub has newer
NEWER = "newer"            # not installed; GitHub newer than store
CURRENT = "current"
NO_REPO = "no_repo"
NO_RELEASE = "no_release"
UNCHECKED = "unchecked"
NO_VERSION = "no_version"  # on the launcher, but no package: nothing to compare
PRE_PORT = "pre_port"      # latest release predates the CardputerZero version
SKIPPED = "skipped"        # update exists but the user skipped this version

# Written by the background checker (root, systemd timer); readable by all.
SYSTEM_REPORT = "/var/lib/czhub/updates.json"
USER_REPORT = "updates.json"  # in the cache dir, when not running as root


def net_check():
    """(ok, problem, hint) for reaching GitHub."""
    try:
        request_json("https://api.github.com/rate_limit", timeout=10)
        return True, None, None
    except HTTPError:
        return True, None, None  # we reached GitHub; an HTTP error still means online
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, ssl.SSLError) or "CERTIFICATE" in str(reason).upper():
            return False, "Secure connection failed", (
                "The clock is probably wrong. Check the date and time in "
                "Settings, then press R to retry.")
        if isinstance(reason, socket.gaierror):
            return False, "No internet", (
                "Can't look up github.com. Connect to Wi-Fi from Settings on "
                "the home screen, then press R to retry.")
        return False, "Can't reach GitHub", (
            f"{reason}. Check Wi-Fi in Settings, then press R to retry.")
    except (socket.timeout, TimeoutError):
        return False, "Connection timed out", (
            "Wi-Fi may be weak or offline. Move closer or reconnect, then press R.")
    except OSError as e:
        return False, "Network error", f"{e}. Press R to retry."


def _device_title(name):
    """A readable title for an app that has no store entry and no .desktop
    Name=: 'm5cardputerzero-ir-remote' -> 'IR Remote'. Display only."""
    base = re.sub(r"^(m5)?cardputerzero[-_]?", "", name, flags=re.I) or name
    words = [w for w in re.split(r"[-_.]+", base) if w]
    return " ".join(w.upper() if w.isalpha() and len(w) <= 3 else w.capitalize()
                    for w in words) or name


class Hub:
    def __init__(self, system=False):
        self.system = system  # background mode: see every user's installs
        self.cfg = config.load_config()
        self.gh = GitHub(config.load_token())
        self.user = None
        self.apps = []
        self.registry_age = None
        self.installed = {}
        rel = config.cache_load("releases.json", {})
        self.releases = rel if rel.get("_v") == CACHE_VERSION else {"_v": CACHE_VERSION}
        from .art import Art
        self.art = Art()
        self.guesses = config.cache_load("guesses.json", {})

    def net_check(self):
        return net_check()

    # ── account ──────────────────────────────────────────────
    @property
    def signed_in(self):
        return bool(self.gh.token)

    @property
    def can_sign_in(self):
        return bool(self.cfg.get("client_id"))

    def load_user(self):
        if self.signed_in and not self.user:
            self.user = self.gh.user().get("login")
        return self.user

    def login_start(self):
        return auth.start(self.cfg.get("client_id"))

    def login_poll(self, flow, sleep=time.sleep, cancelled=lambda: False):
        def _sleep(s):
            end = time.monotonic() + s
            while time.monotonic() < end:
                if cancelled():
                    raise auth.AuthError("Cancelled.")
                sleep(0.2)
        token = auth.poll(self.cfg["client_id"], flow["device_code"],
                          interval=flow.get("interval", 5),
                          expires_in=flow.get("expires_in", 900), sleep=_sleep)
        config.save_token(token)
        self.gh = GitHub(token)
        self.user = None
        return self.load_user()

    def logout(self):
        config.delete_token()
        self.gh = GitHub(None)
        self.user = None

    def rate(self):
        return self.gh.rate_limit()

    # ── apps ─────────────────────────────────────────────────
    def load_apps(self, force=False):
        cached = config.cache_load("registry.json")
        if cached and not force and time.time() - cached["ts"] < REGISTRY_TTL:
            apps, ts = cached["apps"], cached["ts"]
        else:
            try:
                apps = normalise(load_registry(self.cfg["registry_url"]))
                ts = time.time()
                for a in apps:
                    a["source"] = list(a["source"]) if a["source"] else None
                config.cache_save("registry.json", {"ts": ts, "apps": apps})
            except Exception:
                if not cached:
                    raise
                apps, ts = cached["apps"], cached["ts"]  # offline: use stale copy
        self.registry_age = time.time() - ts
        self.installed = installed_all()
        overrides = self.cfg.get("repo_overrides", {})
        for a in apps:
            a["matched_by"] = "source" if a["source"] else None
            if a["package"] in overrides:
                a["source"], a["matched_by"] = overrides[a["package"]].split("/", 1), "manual"
            elif not a["source"] and a["package"] in self.guesses:
                g = self.guesses[a["package"]]
                if g:
                    a["source"], a["matched_by"] = g, "guess"
            a["installed"] = self.installed.get(a["package"])
            a["present"] = bool(a["installed"])
            a["store"] = True
        apps += self._github_only_apps({a["package"] for a in apps})
        apps += self._device_apps({a["package"] for a in apps})
        apps.sort(key=lambda a: a["title"].lower())
        self.apps = apps
        return apps

    def _github_only_apps(self, store_pkgs):
        """Apps czhub installed from GitHub that aren't in the store."""
        out = []
        for pkg, info in installer.tracked(all_users=self.system).items():
            if pkg in store_pkgs:
                continue
            if pkg not in self.installed:  # removed outside czhub
                if not self.system:
                    installer.untrack(pkg)
                continue
            out.append(self.repo_app(*info["repo"].split("/", 1), package=pkg,
                                     title=info.get("title")))
        return out

    def _device_apps(self, known):
        """Apps on this device that neither the store nor czhub's own records
        account for: the launcher's own apps, whatever shipped on the image, and
        anything copied in by hand.

        Without this pass such an app is checked by nothing at all. czhub skips
        it because it isn't in the registry, and apt can't help either: these
        packages came from local .deb files, so no apt source offers a newer
        one. Listing them with "no repo" is honest, and a repo_overrides entry
        (or a Homepage: field in the .deb) turns one into a real check.
        """
        found = installer.launcher_apps()
        new = {k: i for k, i in found.items() if k not in known}
        homes = installer.deb_homepages(sorted(i["package"] for i in new.values()
                                               if i["package"]))
        out = []
        for key, info in sorted(new.items()):
            pkg = info["package"]
            if pkg and pkg not in self.installed:
                continue  # config files left behind by a package that's gone
            out.append(self.device_app(key, self.installed.get(pkg) if pkg else None,
                                       title=info.get("title"),
                                       homepage=homes.get(pkg)))
        return out

    def device_app(self, name, version, title=None, homepage=None):
        """An app entry for something installed outside the store."""
        source, matched = None, None
        override = self.cfg.get("repo_overrides", {}).get(name)
        if override:
            source, matched = override.split("/", 1), "manual"
        elif homepage:
            r = parse_repo(homepage)
            if r:
                source, matched = list(r), "homepage"
        return {"package": name, "title": title or _device_title(name),
                "summary": ("On this device, not in the store" if version else
                            "Copied onto this device by hand"),
                "description": "", "version": None, "author": "", "categories": [],
                "icon_url": "", "screenshots": [],
                "source": source, "publisher": None, "matched_by": matched,
                "installed": version, "present": True, "store": False, "device": True}

    def repo_app(self, owner, repo, package=None, title=None):
        """An app entry for any GitHub repo (used for non-store installs)."""
        pkg = package or installer.wrap_name(owner, repo)
        return {"package": pkg, "title": title or repo, "summary": f"From github.com/{owner}/{repo}",
                "description": "", "version": None, "author": owner, "categories": [],
                "icon_url": "", "screenshots": [],
                "source": [owner, repo], "publisher": owner, "matched_by": "manual",
                "installed": self.installed.get(pkg),
                "present": bool(self.installed.get(pkg)), "store": False}

    def find_tracked_package(self, app):
        """If czhub installed this app (maybe under another package name), that name."""
        repo = "/".join(app["source"] or [])
        for pkg, info in installer.tracked().items():
            if info.get("repo") == repo and pkg in self.installed:
                return pkg
        return None

    def resolve(self, app):
        """Try to find a repo for an app with no source_repo (uses the API once)."""
        if app["source"] or not app.get("publisher") or app["package"] in self.guesses:
            return app["source"]
        guess = self.gh.find_repo_by_name(app["publisher"], app["package"])
        self.guesses[app["package"]] = list(guess) if guess else None
        config.cache_save("guesses.json", self.guesses)
        if guess:
            app["source"], app["matched_by"] = list(guess), "guess"
        return app["source"]

    def release(self, app, force=False):
        """Latest GitHub release info for an app (cached), or None."""
        if not app["source"]:
            return None
        key = "/".join(app["source"])
        c = self.releases.get(key)
        if c and not force and time.time() - c["ts"] < RELEASE_TTL:
            return c["rel"]
        rel = self.gh.latest_release(*app["source"])
        info = None
        if rel:
            info = {"tag": rel.get("tag_name"), "version": clean_tag(rel.get("tag_name")),
                    "name": rel.get("name") or rel.get("tag_name"),
                    "body": rel.get("body") or "", "date": (rel.get("published_at") or "")[:10],
                    "assets": [{"name": a["name"], "size": a.get("size", 0),
                                "url": a.get("browser_download_url"),
                                "digest": a.get("digest")}
                               for a in rel.get("assets", [])]}
        self.releases[key] = {"ts": time.time(), "rel": info}
        config.cache_save("releases.json", self.releases)
        return info

    def cached_release(self, app):
        if not app["source"]:
            return None
        c = self.releases.get("/".join(app["source"]))
        return c["rel"] if c else False  # False = never checked

    def status(self, app):
        if not app["source"]:
            return NO_REPO
        rel = self.cached_release(app)
        if rel is False:
            return UNCHECKED
        if rel is None:
            return NO_RELEASE
        if rel.get("pre_port"):
            return PRE_PORT
        if app.get("present") and not app["installed"]:
            return NO_VERSION
        if app["installed"]:
            if not newer(rel["version"], app["installed"]):
                return CURRENT
            if installer.skipped(all_users=self.system).get(app["package"]) == rel["tag"]:
                return SKIPPED
            return UPDATE
        return NEWER if newer(rel["version"], app["version"]) else CURRENT

    def check_installed(self, progress=None, force=False):
        """Check every app on this device. One slow or failing app doesn't stop
        the rest; failures are listed in self.check_errors. Raises only if every
        app we tried to reach failed for network reasons (i.e. we're offline).

        Most devices carry apps with no repo to check - the ones that shipped on
        the image, and anything installed by hand. They are listed, and skipped
        here without touching the network, so they must not count towards either
        side of that "everything failed" test.
        """
        mine = [a for a in self.apps if a.get("present")]
        self.check_errors = []
        tried, net_fail, last = 0, 0, None
        for i, a in enumerate(mine):
            if progress:
                progress(i, len(mine), a["title"])
            if not (a["source"] or a.get("publisher")):
                continue  # no repo to reach: nothing to ask GitHub about
            tried += 1
            try:
                self.resolve(a)
                self.release(a, force=force)
                if self.status(a) in (UPDATE, SKIPPED) and not self.candidates(a):
                    try:
                        self.buildable(a, force=force)  # can it be built here instead?
                    except (HTTPError, OSError):
                        pass  # optional extra: never counts as a failed check
            except HTTPError as e:
                self.check_errors.append((a["title"], f"GitHub error {e.status}"))
            except OSError as e:  # URLError, timeouts, TLS errors
                net_fail, last = net_fail + 1, e
                self.check_errors.append((a["title"], "network"))
        if tried and net_fail == tried:
            raise last
        return [a for a in mine if self.status(a) == UPDATE]

    def updates(self):
        return [a for a in self.apps if a.get("present") and self.status(a) == UPDATE]

    def skip_version(self, app):
        rel = self.cached_release(app)
        if rel:
            installer.skip(app["package"], rel["tag"])
            self._refresh_report()

    def _refresh_report(self):
        try:
            self.write_report()
        except OSError:
            pass  # e.g. not root and no cache dir: the next check rewrites it

    # ── background checks (systemd timer) ──────────────────────────
    def bg_status(self):
        from . import background
        avail = background.available()
        return avail, avail and background.enabled()

    def bg_set(self, on):
        from . import background
        return background.set_enabled(on)

    # ── update report (shared with the background checker) ───────
    def write_report(self, path=None):
        ups = self.updates()
        report = {"ts": int(time.time()), "count": len(ups),
                  "failed": [t for t, _ in getattr(self, "check_errors", [])], "updates": [
            {"package": a["package"], "title": a["title"], "installed": a["installed"],
             "latest": self.cached_release(a)["version"], "tag": self.cached_release(a)["tag"],
             "repo": "/".join(a["source"])} for a in ups]}
        if path is None:
            path = SYSTEM_REPORT if os.geteuid() == 0 else os.path.join(config.CACHE_DIR, USER_REPORT)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(report, f, indent=1)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        return report

    @staticmethod
    def read_report():
        """Newest report from the background checker or this user's last check."""
        best = None
        for p in (SYSTEM_REPORT, os.path.join(config.CACHE_DIR, USER_REPORT)):
            try:
                with open(p) as f:
                    r = json.load(f)
                if not best or r.get("ts", 0) > best.get("ts", 0):
                    best = r
            except (OSError, json.JSONDecodeError):
                pass
        return best

    def candidates(self, app):
        """Installable files in the app's latest release (best first)."""
        rel = self.cached_release(app)
        if not rel:
            return []
        return installer.pick(rel["assets"], installer.system_arch(), app["package"])

    def install(self, app, cand, **kw):
        rel = self.cached_release(app)
        owner, repo = app["source"]
        expect = app["package"] if app.get("store") else None
        before = installed_all()
        res = installer.install_candidate(cand, owner, repo, rel["tag"], title=app["title"],
                                          expect_package=expect, **kw)
        self.installed = installed_all()
        app["installed"] = self.installed.get(app["package"]) or self.installed.get(res["package"])
        app["present"] = bool(app["installed"])
        # What actually changed, so the result screen can say so plainly.
        res["before"] = before.get(res["package"])
        res["after"] = self.installed.get(res["package"])
        res["changed"] = res["before"] != res["after"]
        res["still_behind"] = newer(rel["version"], res["after"]) if res["after"] else False
        if not app.get("store"):
            app["package"] = res["package"]
        self._refresh_report()
        return res

    def buildable(self, app, force=False):
        """Packaging dir if the latest release can be built on the device, else
        None. Cached with the release (one or two small API requests)."""
        rel = self.cached_release(app)
        if not rel or not app["source"]:
            return None
        stale = "buildable" not in rel or (not rel["buildable"] and "main_buildable" not in rel)
        if stale or force:
            from . import builder
            rel["buildable"] = builder.preflight(self.gh, *app["source"], rel["tag"])
            if not rel["buildable"]:
                # No packaging in the release, but on the main branch? Then the
                # release is from before the CardputerZero port (RaspyJack v1.0.7
                # vs store 0.1.4): not an update, and main can be built instead.
                main = builder.preflight(self.gh, *app["source"], None)
                rel["main_buildable"] = main
                rel["pre_port"] = bool(main) and bool(app.get("store"))
            config.cache_save("releases.json", self.releases)
        return rel["buildable"]

    def branch_head(self, app, force=False):
        """Latest commit on the default branch (cached with the release)."""
        rel = self.cached_release(app)
        if rel is None or rel is False:
            return None
        if "branch_head" not in rel or force:
            rel["branch_head"] = self.gh.branch_head(*app["source"])
            config.cache_save("releases.json", self.releases)
        return rel["branch_head"]

    def install_source(self, app, branch=False, **kw):
        from . import builder
        rel = self.cached_release(app)
        owner, repo = app["source"]
        expect = app["package"] if app.get("store") else None
        before = installed_all()
        head = self.branch_head(app, force=True) if branch else None
        hint = rel.get("main_buildable") if branch else rel.get("buildable")
        res = builder.install_from_source(owner, repo, rel["tag"], hint=hint, head=head,
                                          expect_package=expect, title=app["title"], **kw)
        self.installed = installed_all()
        app["installed"] = self.installed.get(app["package"]) or self.installed.get(res["package"])
        app["present"] = bool(app["installed"])
        if not app.get("store"):
            app["package"] = res["package"]
        res["before"] = before.get(res["package"])
        res["after"] = self.installed.get(res["package"])
        res["changed"] = res["before"] != res["after"]
        res["still_behind"] = (False if branch or rel.get("pre_port") else
                               newer(rel["version"], res["after"]) if res["after"] else False)
        self._refresh_report()
        return res

    def uninstall(self, app):
        log = []
        pkg = self.find_tracked_package(app) or app["package"]
        installer.uninstall(pkg, log)
        self.installed = installed_all()
        app["installed"] = self.installed.get(app["package"])
        app["present"] = bool(app["installed"])
        self._refresh_report()
        return log

    def readme(self, app):
        if not app["source"]:
            return None
        text = self.gh.readme(*app["source"])
        return plain(text) if text else None
