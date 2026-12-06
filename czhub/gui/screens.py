"""All czhub screens. Each screen draws itself and handles keys."""
import time

from .. import config
from ..auth import AuthError
from ..http import HTTPError
from .. import service as S
from ..textfmt import wrap
from . import help as H
from . import ui
from .ui import (ACCENT, BODY_BOTTOM, BODY_TOP, FG, GREEN, LINE, MUTED,
                 ORANGE, PANEL, PURPLE, RED, ROW_H, W, font)


def friendly_error(e):
    if isinstance(e, HTTPError):
        if e.status in (403, 429) and "rate limit" in e.body.lower():
            return "GitHub's hourly limit reached. Sign in for more, or try again later."
        if e.status == 401:
            return "Your sign-in expired. Open Account and sign in again."
        return f"GitHub returned an error ({e.status}). Try again in a minute."
    if isinstance(e, AuthError):
        return str(e)
    from ..installer import InstallError
    if isinstance(e, InstallError):
        return str(e)
    from ..notice import ReadOnlyRc
    if isinstance(e, ReadOnlyRc):
        return str(e)
    s = str(e)
    if "Name or service" in s or "Temporary failure" in s or "urlopen" in s:
        return "No internet connection. Check Wi-Fi in Settings. Press H for help."
    return s[:140]


class Screen:
    title = ""
    help_topic = "start"
    typing = False

    def enter(self):
        pass

    def leave(self):
        pass

    def resume(self):
        pass

    def busy(self):
        return False

    def tick(self):
        return self.busy()  # keep the spinner moving

    def hints(self):
        return [("Esc", "Back"), ("H", "Help")]

    def key(self, k):
        return False

    def render(self, d):
        pass

    @property
    def hub(self):
        return self.app.hub

    def header_right(self):
        if self.hub.signed_in and self.hub.user:
            return "@" + self.hub.user
        return ""


# ───────────────────────── onboarding funnel ─────────────────────────

SETUP_STEPS = 4


class WelcomeScreen(Screen):
    title = "Welcome to czhub"

    def hints(self):
        return [("⏎", "Start setup"), ("S", "Skip"), ("H", "Help")]

    def key(self, k):
        if k == "enter":
            self.app.push(NetworkScreen())
        elif k in ("search", "no"):  # S = skip
            finish_setup(self.app)
        elif k in ("back", "quit"):
            self.app.running = False
        else:
            return False

    def render(self, d):
        ui.header(d, self.title, "Setup 1/4")
        ui.step_dots(d, 1, SETUP_STEPS)
        d.text((12, BODY_TOP + 4), "czhub", font=font(22, True), fill=FG)
        d.text((92, BODY_TOP + 13), "GitHub for your CardputerZero", font=font(10), fill=MUTED)
        y = BODY_TOP + 36
        for line in ("Check your apps for newer versions on GitHub",
                     "Read READMEs and release notes",
                     "See the code behind every store app"):
            d.ellipse([14, y + 4, 18, y + 8], fill=GREEN)
            d.text((26, y), line, font=font(11), fill=FG)
            y += 17
        ui.paragraph(d, "Setup takes about a minute: Wi-Fi check, then an optional GitHub sign-in.",
                     12, y + 6, W - 24, font(10), MUTED, max_lines=2)


class NetworkScreen(Screen):
    title = "Check connection"
    help_topic = "wifi"

    def enter(self):
        self.task = self.app.task(self.hub.net_check)

    def busy(self):
        return not self.task.done

    def hints(self):
        if self.busy():
            return [("Esc", "Back"), ("H", "Help")]
        ok = self.task.result and self.task.result[0]
        if ok:
            return [("⏎", "Next"), ("Esc", "Back")]
        return [("R", "Retry"), ("S", "Skip"), ("H", "Wi-Fi help")]

    def key(self, k):
        if self.busy():
            return False
        ok = self.task.result and self.task.result[0]
        if k == "enter" and ok:
            self.app.push(SignInIntroScreen())
        elif k == "refresh" or (k == "enter" and not ok):
            self.enter()
        elif k in ("search", "no"):
            self.app.push(SignInIntroScreen())
        else:
            return False

    def render(self, d):
        ui.header(d, self.title, "Setup 2/4")
        ui.step_dots(d, 2, SETUP_STEPS)
        cy = BODY_TOP + 22
        if self.busy():
            d.text((W // 2 - 8, cy), ui.spinner(), font=font(22), fill=ACCENT)
            msg = "Checking your connection to GitHub…"
            d.text(((W - ui.text_w(d, msg, font(11))) // 2, cy + 36), msg, font=font(11), fill=FG)
            return
        ok, problem, hint = self.task.result or (False, "Error", str(self.task.error))
        if ok:
            d.ellipse([W // 2 - 16, cy - 4, W // 2 + 16, cy + 28], fill=GREEN)
            d.text((W // 2 - 8, cy - 1), "✓", font=font(22, True), fill=PANEL)
            msg = "Connected to GitHub"
            d.text(((W - ui.text_w(d, msg, font(13, True))) // 2, cy + 38), msg,
                   font=font(13, True), fill=FG)
            sub = "Wi-Fi is working. Next: sign in."
            d.text(((W - ui.text_w(d, sub, font(10))) // 2, cy + 58), sub, font=font(10), fill=MUTED)
        else:
            d.text((12, BODY_TOP + 16), "✕ " + problem, font=font(14, True), fill=RED)
            ui.paragraph(d, hint, 12, BODY_TOP + 40, W - 24, font(11), FG, max_lines=5)


class SignInIntroScreen(Screen):
    title = "Sign in to GitHub"
    help_topic = "signin"

    def hints(self):
        if not self.hub.can_sign_in:
            return [("⏎", "Continue"), ("Esc", "Back"), ("H", "Help")]
        if self.hub.signed_in:
            return [("⏎", "Continue"), ("Esc", "Back")]
        return [("⏎", "Get code"), ("S", "Skip"), ("H", "Help")]

    def key(self, k):
        if k == "enter":
            if self.hub.can_sign_in and not self.hub.signed_in:
                self.app.push(DeviceCodeScreen(on_done=lambda: self.app.push(DoneScreen())))
            else:
                self.app.push(DoneScreen())
        elif k in ("search", "no"):
            self.app.push(DoneScreen())
        else:
            return False

    def render(self, d):
        ui.header(d, self.title, "Setup 3/4")
        ui.step_dots(d, 3, SETUP_STEPS)
        x, y, mw = 12, BODY_TOP + 10, W - 24
        if self.hub.signed_in:
            d.text((x, y + 10), "✓ Already signed in", font=font(14, True), fill=GREEN)
            return
        if not self.hub.can_sign_in:
            d.text((x, y), "Sign-in isn't set up in this copy", font=font(12, True), fill=ORANGE)
            ui.paragraph(d, "You can still use everything. GitHub just limits checks to "
                         "60 an hour. Developers: see Help > For developers.",
                         x, y + 22, mw, font(11), FG, max_lines=5)
            return
        d.text((x, y), "Optional, but recommended", font=font(12, True), fill=FG)
        y = ui.paragraph(d, "Signed in, czhub can make 5,000 checks an hour instead of 60. "
                         "It only reads public info and can't change your account.",
                         x, y + 20, mw, font(11), FG, max_lines=4)
        ui.paragraph(d, "No account? It's free at github.com/signup", x, y + 6, mw,
                     font(10), MUTED, max_lines=1)


class DeviceCodeScreen(Screen):
    """Shows the code to type at github.com/login/device and waits."""
    title = "Enter this code on your phone"
    help_topic = "signin"

    def __init__(self, on_done):
        self.on_done = on_done
        self.flow = None

    def enter(self):
        self.flow, self.poll = None, None
        self.start = self.app.task(self.hub.login_start)
        self.started_at = time.monotonic()

    def leave(self):
        if getattr(self, "poll", None):
            self.poll.cancelled = True

    def busy(self):
        return True  # countdown + spinner

    def tick(self):
        if self.flow is None and self.start.done and not self.start.error:
            self.flow = self.start.result
            self.started_at = time.monotonic()
            t = None

            def cancelled():
                return t is not None and t.cancelled
            t = self.poll = self.app.task(self.hub.login_poll, self.flow, cancelled=cancelled,
                                          background=True)
        if self.poll and self.poll.done and not self.poll.error and not self.poll.cancelled:
            self.poll.cancelled = True
            self.app.pop()
            self.on_done()
        return True

    def hints(self):
        if self.failed():
            return [("R", "Try again"), ("Esc", "Back"), ("H", "Help")]
        return [("Esc", "Cancel"), ("H", "Help")]

    def failed(self):
        return self.start.error or (self.poll and self.poll.done and self.poll.error)

    def key(self, k):
        if k == "refresh" and self.failed():
            self.enter()
        else:
            return False

    def render(self, d):
        ui.header(d, self.title, "Sign in")
        x = 12
        if self.failed():
            err = self.start.error or self.poll.error
            d.text((x, BODY_TOP + 14), "✕ Sign-in didn't finish", font=font(13, True), fill=RED)
            ui.paragraph(d, friendly_error(err), x, BODY_TOP + 38, W - 24, font(11), FG, max_lines=5)
            return
        if not self.flow:
            d.text((x, BODY_TOP + 30), ui.spinner() + "  Getting a code from GitHub…",
                   font=font(11), fill=FG)
            return
        d.text((x, BODY_TOP + 4), "1. On your phone or computer, go to:", font=font(10), fill=MUTED)
        url = self.flow.get("verification_uri", "https://github.com/login/device")
        url = url.replace("https://", "")
        d.text((x + 12, BODY_TOP + 18), url, font=font(14, True), fill=ACCENT)
        d.text((x, BODY_TOP + 40), "2. Type this code and tap Authorize:", font=font(10), fill=MUTED)
        code = self.flow["user_code"]
        cf = font(26, True, mono=True)
        cw = ui.text_w(d, code, cf)
        d.rounded_rectangle([(W - cw) // 2 - 10, BODY_TOP + 56, (W + cw) // 2 + 10, BODY_TOP + 90],
                            radius=5, fill=PANEL, outline=LINE)
        d.text(((W - cw) // 2, BODY_TOP + 58), code, font=cf, fill=FG)
        left = int(self.flow.get("expires_in", 900) - (time.monotonic() - self.started_at))
        status = f"{ui.spinner()} Waiting for you…   code expires in {max(0, left) // 60}:{max(0, left) % 60:02d}"
        d.text((x, BODY_TOP + 98), status, font=font(10), fill=MUTED)


class DoneScreen(Screen):
    title = "All set"

    def enter(self):
        self.task = self.app.task(self.hub.load_user) if self.hub.signed_in else None

    def busy(self):
        return bool(self.task and not self.task.done)

    def hints(self):
        return [("⏎", "Open czhub"), ("Esc", "Back")]

    def key(self, k):
        if k == "enter":
            finish_setup(self.app)
        else:
            return False

    def render(self, d):
        ui.header(d, self.title, "Setup 4/4")
        ui.step_dots(d, 4, SETUP_STEPS)
        d.text((12, BODY_TOP + 12), "✓ You're all set", font=font(16, True), fill=GREEN)
        if self.hub.signed_in:
            who = self.hub.user or ui.spinner()
            line = f"Signed in as @{who}"
        else:
            line = "Using czhub without signing in (60 checks/hour)."
        ui.paragraph(d, line, 12, BODY_TOP + 40, W - 24, font(11), FG, max_lines=2)
        ui.paragraph(d, "Tip: press H on any screen for help. You can run this setup again "
                     "from Help.", 12, BODY_TOP + 70, W - 24, font(10), MUTED, max_lines=3)


def finish_setup(app):
    config.set_onboarded(True)
    app.replace_all(HomeScreen())


# ───────────────────────────── main menu ─────────────────────────────

class HomeScreen(Screen):
    title = "czhub"
    help_topic = "start"

    def __init__(self):
        self.sel = 0
        self.load = None
        self.check = None
        self.check_note = ""

    def enter(self):
        self.start_load(force=False)

    def resume(self):
        pass

    def start_load(self, force):
        def work():
            if self.hub.signed_in:
                try:
                    self.hub.load_user()
                except Exception:
                    pass
            return self.hub.load_apps(force=force)
        self.load = self.app.task(work)
        self.check = None
        self.force = force

    def busy(self):
        return (self.load and not self.load.done) or (self.check and not self.check.done)

    def tick(self):
        if self.load and self.load.done and not self.load.error and self.check is None:
            def progress(i, n, title):
                self.check_note = f"Checking {i + 1}/{n}…"
            self.check = self.app.task(self.hub.check_installed, progress=progress,
                                       force=self.force)
        return self.busy()

    def items(self):
        hub = self.hub
        apps = hub.apps
        mine = [a for a in apps if a.get("present")]
        linked = sum(1 for a in apps if a["source"])
        if self.check and not self.check.done:
            r = hub.read_report()
            prev = f"{r['count']} at last check · " if r and r.get("count") else ""
            upd = (prev + (self.check_note or "Checking…"), ORANGE if prev else MUTED)
        elif self.check and self.check.error:
            upd = (friendly_error(self.check.error), RED)
        else:
            n = len(hub.updates())
            upd = (f"{n} available" if n else "All up to date", ORANGE if n else GREEN)
            errs = len(getattr(hub, "check_errors", []))
            if errs:
                upd = (upd[0] + f" · {errs} couldn't be checked", upd[1])
        acct = (f"Signed in as @{hub.user}" if hub.signed_in and hub.user else
                "Signed in" if hub.signed_in else "Not signed in: tap to sign in")
        return [
            ("Updates", upd[0], upd[1], lambda: self.app.push(AppListScreen("updates"))),
            ("My installed apps", f"{len(mine)} installed", MUTED,
             lambda: self.app.push(AppListScreen("installed"))),
            ("Browse store apps", f"{len(apps)} apps · {linked} on GitHub", MUTED,
             lambda: self.app.push(AppListScreen("all"))),
            ("Install from a GitHub repo", "Apps that aren't in the store", MUTED,
             lambda: self.app.push(RepoEntryScreen())),
            ("Account & settings", acct, MUTED if hub.signed_in else ORANGE,
             lambda: self.app.push(AccountScreen())),
            ("Help & setup", "Guides, keys, run setup again", MUTED,
             lambda: self.app.push(HelpScreen(None))),
        ]

    def hints(self):
        return [("⏎", "Open"), ("R", "Refresh"), ("H", "Help"), ("Q", "Quit")]

    def key(self, k):
        if self.load and self.load.error and k in ("enter", "refresh"):
            if k == "refresh":
                self.start_load(force=True)
                return
        items = self.items()
        if k == "up":
            self.sel = (self.sel - 1) % len(items)
        elif k == "down":
            self.sel = (self.sel + 1) % len(items)
        elif k == "enter":
            if self.load and not self.load.done and self.sel < 4:
                return
            items[self.sel][3]()
        elif k == "refresh":
            self.start_load(force=True)
        elif k in ("quit", "back"):
            self.app.running = False
        else:
            return False

    def render(self, d):
        right = self.header_right() or ("offline" if self.load and self.load.error else "")
        ui.header(d, "czhub", right)
        if self.load and not self.load.done:
            d.text((12, BODY_TOP + 50), ui.spinner() + "  Loading the App Store list…",
                   font=font(11), fill=FG)
            return
        if self.load and self.load.error:
            d.text((12, BODY_TOP + 12), "✕ Couldn't load the App Store list",
                   font=font(12, True), fill=RED)
            ui.paragraph(d, friendly_error(self.load.error), 12, BODY_TOP + 34, W - 24,
                         font(11), FG, max_lines=4)
            ui.paragraph(d, "Press R to retry, or H for Wi-Fi help.", 12, BODY_BOTTOM - 16,
                         W - 24, font(10), MUTED, max_lines=1)
            return
        items = self.items()
        row_h = 22

        def row(i, y, selected):
            title, sub, color, _ = items[i]
            d.text((12, y), title, font=font(11, True), fill=FG)
            d.text((12, y + 12), ui.ellipsize(d, sub, font(8), W - 30), font=font(8), fill=color)
            if i == 0 and self.hub.updates():
                ui.pill(d, W - 14, y + 4, str(len(self.hub.updates())), ORANGE)
        ui.list_rows(d, len(items), self.sel, 0, row, row_h=row_h)


# ───────────────────────────── app list ─────────────────────────────

FILTERS = ["all", "installed", "updates"]
FILTER_NAMES = {"all": "Store apps", "installed": "Installed", "updates": "Updates"}


def badge(d, hub, app, x_right, y):
    st = hub.status(app)
    rel = hub.cached_release(app)
    if st == S.UPDATE:
        return ui.pill(d, x_right, y, "UPDATE", ORANGE)
    if st == S.NEWER:
        return ui.pill(d, x_right, y, "NEWER", ACCENT)
    if st == S.CURRENT:
        return ui.pill(d, x_right, y, "✓", GREEN)
    if st == S.NO_REPO:
        return ui.pill(d, x_right, y, "no repo", MUTED, filled=False)
    if st == S.NO_VERSION:
        return ui.pill(d, x_right, y, "no version", MUTED, filled=False)
    if st == S.NO_RELEASE:
        return ui.pill(d, x_right, y, "no release", MUTED, filled=False)
    if st == S.SKIPPED:
        return ui.pill(d, x_right, y, "skipped", ORANGE, filled=False)
    if st == S.PRE_PORT:
        return ui.pill(d, x_right, y, "✓", GREEN)
    return x_right


class AppListScreen(Screen):
    help_topic = "statuses"

    def __init__(self, mode):
        self.mode = mode
        self.sel = 0
        self.top = 0
        self.query = ""
        self.typing = False

    def apps(self):
        hub = self.hub
        apps = hub.apps
        if self.mode == "installed":
            apps = [a for a in apps if a.get("present")]
        elif self.mode == "updates":
            apps = hub.updates()
        if self.query:
            q = self.query.lower()
            apps = [a for a in apps if q in a["title"].lower() or q in a["package"].lower()]
        return apps

    def hints(self):
        if self.typing:
            return [("⏎", "Done"), ("Esc", "Clear"), ("Type", "to filter")]
        if self.mode == "updates" and self.apps():
            return [("Y", "Review all"), ("⏎", "Open"), ("Tab", "Filter"), ("H", "Help")]
        return [("⏎", "Open"), ("S", "Search"), ("Tab", "Filter"), ("H", "Help")]

    def key(self, k):
        apps = self.apps()
        if k == "yes" and self.mode == "updates" and apps and not self.typing:
            self.app.push(ReviewScreen(apps))
            return
        if self.typing:
            if k.startswith("char:"):
                self.query += k[5:]
                self.sel = 0
            elif k == "backspace":
                self.query = self.query[:-1]
            elif k == "back":
                self.query, self.typing = "", False
            elif k == "enter":
                self.typing = False
            elif k in ("up", "down"):
                self.typing = False
                return self.key(k)
            return
        if k == "up" and apps:
            self.sel = (self.sel - 1) % len(apps)
        elif k == "down" and apps:
            self.sel = (self.sel + 1) % len(apps)
        elif k == "left":
            self.sel = max(0, self.sel - 6)
        elif k == "right" and apps:
            self.sel = min(len(apps) - 1, self.sel + 6)
        elif k == "enter" and apps:
            self.app.push(AppDetailScreen(apps[self.sel]))
        elif k == "search":
            self.typing = True
        elif k == "tab":
            self.mode = FILTERS[(FILTERS.index(self.mode) + 1) % len(FILTERS)]
            self.sel = self.top = 0
        elif k == "back" and self.query:
            self.query = ""
        else:
            return False

    def render(self, d):
        apps = self.apps()
        self.sel = min(self.sel, max(0, len(apps) - 1))
        pos = f"{self.sel + 1}/{len(apps)}" if apps else "0"
        ui.header(d, FILTER_NAMES[self.mode], pos)
        y0 = BODY_TOP
        if self.typing or self.query:
            d.rounded_rectangle([4, y0, W - 5, y0 + 15], radius=3, fill=PANEL,
                                outline=ACCENT if self.typing else LINE)
            cursor = "▏" if self.typing and int(time.monotonic() * 2) % 2 == 0 else ""
            d.text((9, y0 + 1), "Search: " + self.query + cursor, font=font(10), fill=FG)
            y0 += 18
        if not apps:
            msg = {"updates": "No updates. Your installed apps match GitHub.",
                   "installed": "No App Store apps installed yet."}.get(self.mode, "No matches.")
            if self.query:
                msg = f'No apps match "{self.query}".'
            ui.paragraph(d, msg, 12, y0 + 30, W - 24, font(11), MUTED, max_lines=3)
            return
        hub = self.hub

        def row(i, y, selected):
            a = apps[i]
            bx = badge(d, hub, a, W - 12, y + 2)
            if not ui.paste_icon(d, hub.art.icon(a, 14), 9, y + 1):
                ui.icon_placeholder(d, 9, y + 1, 14, (a["title"][:1] or "?").upper())
            tx = 28
            name_f = font(11, True) if a.get("present") else font(11)
            title = ui.ellipsize(d, a["title"], name_f, bx - tx - 14)
            d.text((tx, y + 1), title, font=name_f, fill=FG)
            if a.get("present"):
                tw = ui.text_w(d, title, name_f)
                d.ellipse([tx + tw + 5, y + 6, tx + tw + 9, y + 10], fill=GREEN)
        self.top = ui.list_rows(d, len(apps), self.sel, self.top, row, y0=y0)


# ──────────────────────────── app detail ────────────────────────────

class AppDetailScreen(Screen):
    help_topic = "statuses"

    def __init__(self, app_):
        self.a = app_
        self.sel = 0

    def enter(self):
        self.fetch(force=False)

    def fetch(self, force):
        def work():
            self.hub.resolve(self.a)
            rel = self.hub.release(self.a, force=force)
            if rel and not self.hub.candidates(self.a):
                try:
                    self.hub.buildable(self.a, force=force)
                except Exception:
                    pass  # just means the Build option isn't offered
            return rel
        self.task = self.app.task(work)

    def busy(self):
        return not self.task.done

    def actions(self):
        """(label, enabled, fn, color). Install/update first, uninstall last."""
        a, hub = self.a, self.hub
        rel = hub.cached_release(a)
        acts = []
        if rel and self.task.done:
            cands = hub.candidates(a)
            if cands:
                st = hub.status(a)
                installed = a["installed"] or hub.find_tracked_package(a)
                if not installed:
                    label, col = f"Install {rel['tag']} from GitHub", GREEN
                elif st in (S.UPDATE, S.SKIPPED):
                    label, col = f"Update to {rel['tag']} from GitHub", ORANGE
                else:
                    label, col = f"Reinstall {rel['tag']} from GitHub", FG
                acts.append((label, True, lambda: self.app.push(
                    InstallScreen(a, cands, update=bool(installed))), col))
            else:
                if rel.get("buildable"):
                    installed = a["installed"] or hub.find_tracked_package(a)
                    verb = "Update to" if installed and hub.status(a) in (S.UPDATE, S.SKIPPED) \
                        else ("Rebuild" if installed else "Build")
                    acts.append((f"{verb} {rel['tag']} from source", True, lambda: self.app.push(
                        BuildScreen(a, update=bool(installed))),
                        ORANGE if verb == "Update to" else GREEN))
                if rel.get("main_buildable"):
                    acts.append(("Build latest code (main branch)", True, lambda: self.app.push(
                        BuildScreen(a, update=bool(a["installed"]), branch=True)), ACCENT))
                if rel.get("pre_port"):
                    acts.append(("Why isn't 1.0.x an update?".replace("1.0.x", rel["tag"]), True,
                                 lambda: self.app.push(TextScreen(
                                     "Older GitHub release", text=pre_port_reason(a, rel))),
                                 MUTED))
                acts.append((f"Why no ready-made {rel['tag']} file?" if rel.get("buildable")
                             else f"Why can't {rel['tag']} be installed?", True,
                             lambda: self.app.push(TextScreen(
                                 "Nothing to install", text=no_install_reason(rel))), MUTED))
        if a["source"]:
            acts.append(("Read README", True, lambda: self.app.push(TextScreen(
                f"{a['title']} README", loader=lambda: hub.readme(a)
                or "This repo has no README.")), FG))
        if rel:
            body = rel["body"] or "No release notes were written for this release."
            from ..textfmt import plain
            acts.append((f"Release notes ({rel['tag']})", True, lambda: self.app.push(TextScreen(
                f"{a['title']} {rel['tag']}", text=plain(body))), FG))
        if a.get("screenshots"):
            n = len(a["screenshots"])
            acts.append((f"Screenshots ({n})", True,
                         lambda: self.app.push(ScreenshotScreen(a)), FG))
        if a.get("description") and a["description"] != a["summary"]:
            acts.append(("Store description", True, lambda: self.app.push(TextScreen(
                a["title"], text=a["description"])), FG))
        if not a["source"]:
            acts.append(("Why is there no repo?", True, lambda: self.app.push(TextScreen(
                H.TOPICS["norepo"][0], text=H.TOPICS["norepo"][1])), FG))
        st = hub.status(a)
        if rel and st == S.UPDATE:
            acts.append((f"Skip {rel['tag']} (don't remind me)", True,
                         lambda: (hub.skip_version(a), setattr(self, "sel", 0)), MUTED))
        elif rel and st == S.SKIPPED:
            from .. import installer as _inst
            acts.append((f"Stop skipping {rel['tag']}", True,
                         lambda: (_inst.unskip(a["package"]), hub._refresh_report()), FG))
        if a["installed"] or hub.find_tracked_package(a):
            acts.append(("Uninstall", True, lambda: self.app.push(ConfirmScreen(
                f"Uninstall {a['title']}?",
                "It will be removed from the launcher. Its settings in your home "
                "folder are kept.", lambda: self.app.push(RemoveScreen(a)))), RED))
        return acts

    def hints(self):
        return [("⏎", "Open"), ("R", "Recheck"), ("Esc", "Back"), ("H", "Help")]

    def key(self, k):
        acts = self.actions()
        if not acts:
            return False if k not in ("refresh",) else self.fetch(force=True)
        enabled_idx = [i for i, a in enumerate(acts) if a[1]] or [0]
        if self.sel not in enabled_idx:
            self.sel = enabled_idx[0]
        if k in ("up", "down"):
            j = enabled_idx.index(self.sel) + (1 if k == "down" else -1)
            self.sel = enabled_idx[j % len(enabled_idx)]
        elif k == "enter":
            label, enabled, fn = acts[self.sel][:3]
            if enabled:
                fn()
        elif k == "refresh":
            self.fetch(force=True)
        else:
            return False

    def render(self, d):
        a, hub = self.a, self.hub
        ui.header(d, a["title"], a["package"])
        x, y = 8, BODY_TOP + 1
        if not ui.paste_icon(d, hub.art.icon(a, 24), x, y + 1):
            ui.icon_placeholder(d, x, y + 1, 24, (a["title"][:1] or "?").upper())
        tx = x + 30
        meta = a["summary"] or a["package"]
        d.text((tx, y), ui.ellipsize(d, meta, font(10), W - tx - 8), font=font(10), fill=FG)
        y += 13
        who = a["author"] or a.get("publisher")
        # Apps that aren't in the store have no author to name; don't invent one.
        by = ("by " + who) if who else ("" if a.get("device") else "by unknown")
        if a["categories"]:
            by = (by + " · " if by else "") + a["categories"][0]
        if by:
            d.text((tx, y), ui.ellipsize(d, by, font(9), W - tx - 8), font=font(9), fill=MUTED)
        y += 15
        # version strip
        rel = hub.cached_release(a)
        if not self.task.done:
            ghv, ghc = ui.spinner(), MUTED
        elif self.task.error:
            ghv, ghc = "error", RED
        elif not a["source"]:
            ghv, ghc = "no repo", MUTED
        elif rel and rel.get("pre_port"):
            ghv, ghc = rel["version"] + " (old)", MUTED
        elif rel:
            ghv, ghc = rel["version"], FG
        else:
            ghv, ghc = "none", MUTED
        store_v = a["version"] or ("not in store" if not a.get("store", True) else "?")
        inst = a["installed"] or ("yes" if a.get("present") else "—")
        cols = [("Installed", inst, FG if a.get("present") else MUTED),
                ("Store", store_v, FG if a["version"] else MUTED), ("GitHub", ghv, ghc)]
        cw = (W - 16) // 3
        d.rounded_rectangle([x - 2, y, W - 7, y + 27], radius=4, fill=PANEL)
        for i, (lbl, val, col) in enumerate(cols):
            cx = x + 4 + i * cw
            d.text((cx, y + 2), lbl, font=font(8), fill=MUTED)
            d.text((cx, y + 12), ui.ellipsize(d, val, font(11, True), cw - 8),
                   font=font(11, True), fill=col)
        y += 31
        # status line
        st = hub.status(a)
        if self.task.done and self.task.error:
            line, col = friendly_error(self.task.error), RED
        else:
            line, col = {
                S.UPDATE: ("Newer version on GitHub than you have", ORANGE),
                S.NEWER: ("GitHub is ahead of the App Store", ACCENT),
                S.CURRENT: ("Up to date with GitHub", GREEN),
                S.NO_REPO: ("No GitHub repo found for this app", MUTED),
                S.NO_RELEASE: ("Repo has no releases to compare", MUTED),
                S.SKIPPED: ("Newer on GitHub, but you skipped this version", MUTED),
                S.PRE_PORT: ("GitHub's release is the older, pre-Cardputer version", GREEN),
            }.get(st, ("Checking GitHub…", MUTED))
        d.text((x, y), ui.ellipsize(d, line, font(10, True), W - 16), font=font(10, True), fill=col)
        y += 13
        if a["source"]:
            repo = "github.com/" + "/".join(a["source"])
            if a.get("matched_by") == "guess":
                repo += "  (guess)"
            d.text((x, y), ui.ellipsize(d, repo, font(9), W - 16), font=font(9), fill=PURPLE)
        y += 13
        acts = self.actions()
        if not acts:
            return
        self.sel = max(0, min(self.sel, len(acts) - 1))
        self.atop = getattr(self, "atop", 0)

        def row(i, ry, selected):
            label, enabled, _, col = acts[i]
            d.text((12, ry + 1), ("› " if enabled else "  ") + label,
                   font=font(10, i == 0 and col in (GREEN, ORANGE)), fill=col if enabled else MUTED)
        self.atop = ui.list_rows(d, len(acts), self.sel, self.atop, row, y0=y, row_h=15)


# ──────────────────────────── text reader ────────────────────────────

class TextScreen(Screen):
    help_topic = "keys"

    def __init__(self, title, text=None, loader=None, topic=None):
        self.title = title
        self.text = text
        self.loader = loader
        self.lines = None
        self.top = 0
        if topic:
            self.help_topic = topic

    def enter(self):
        self.task = self.app.task(self.loader) if self.loader and self.text is None else None

    def busy(self):
        return bool(self.task and not self.task.done)

    def hints(self):
        return [("↑↓", "Scroll"), ("←→", "Page"), ("Esc", "Back"), ("H", "Help")]

    def visible(self):
        return (BODY_BOTTOM - BODY_TOP - 2) // 13

    def key(self, k):
        if not self.lines:
            return False
        n, v = len(self.lines), self.visible()
        if k == "down":
            self.top = min(max(0, n - v), self.top + 1)
        elif k == "up":
            self.top = max(0, self.top - 1)
        elif k == "right":
            self.top = min(max(0, n - v), self.top + v - 1)
        elif k == "left":
            self.top = max(0, self.top - v + 1)
        else:
            return False

    def render(self, d):
        if self.task:
            if not self.task.done:
                ui.header(d, self.title)
                d.text((12, BODY_TOP + 40), ui.spinner() + "  Loading…", font=font(11), fill=FG)
                return
            if self.task.error:
                ui.header(d, self.title)
                ui.paragraph(d, friendly_error(self.task.error), 12, BODY_TOP + 20, W - 24,
                             font(11), RED, max_lines=5)
                return
            self.text, self.task = self.task.result, None
        f = font(11)
        if self.lines is None:
            self.lines = wrap(self.text or "", lambda s: ui.text_w(d, s, f), W - 22)
        n, v = len(self.lines), self.visible()
        pct = "" if n <= v else f"{min(100, (self.top + v) * 100 // n)}%"
        ui.header(d, self.title, pct)
        y = BODY_TOP + 1
        for ln in self.lines[self.top:self.top + v]:
            d.text((9, y), ln, font=f, fill=FG)
            y += 13
        if n > v:
            track = BODY_BOTTOM - BODY_TOP
            bar = max(10, track * v // n)
            by = BODY_TOP + (track - bar) * self.top // max(1, n - v)
            d.rounded_rectangle([W - 5, by, W - 3, by + bar], radius=1, fill=LINE)


# ────────────────────────────── account ──────────────────────────────

class AccountScreen(Screen):
    title = "Account & settings"
    help_topic = "privacy"

    def __init__(self):
        self.sel = 0
        self.bg = (False, False)

    def enter(self):
        self.refresh()

    def resume(self):
        self.refresh()

    def refresh(self):
        def work():
            user = self.hub.load_user() if self.hub.signed_in else None
            try:
                bg = self.hub.bg_status()
            except OSError:
                bg = (False, False)
            self.bg = bg
            return user, self.hub.rate()
        self.task = self.app.task(work)

    def busy(self):
        return not self.task.done

    def bg_label(self):
        avail, on = self.bg
        if not avail:
            return "Background checks: not available"
        r = self.hub.read_report()
        last = ""
        if r and r.get("ts"):
            mins = int((time.time() - r["ts"]) // 60)
            last = (" · checked " + (f"{mins}m ago" if mins < 60 else
                    f"{mins // 60}h ago" if mins < 2880 else f"{mins // 1440}d ago"))
        return f"Background checks: {'On' if on else 'Off'}{last}"

    def toggle_bg(self):
        avail, on = self.bg
        if not avail:
            self.app.push(TextScreen("Background checks", text=H.TOPICS["updates"][1]))
            return
        self.app.push(TaskScreen(
            "Background checks", lambda: self.hub.bg_set(not on),
            lambda res: (f"Background checks are {'on' if res else 'off'}. "
                         + ("czhub will check your apps four times a day and show a badge "
                            "when updates are ready." if res else
                            "Open czhub or press R on the main menu to check by hand."))))

    def check_now(self):
        def work():
            self.hub.load_apps(force=True)
            self.hub.check_installed(force=True)
            return self.hub.write_report()
        self.app.push(TaskScreen(
            "Check for updates", work,
            lambda r: (f"{r['count']} update(s) available. Open Updates to review them."
                       if r["count"] else "All your apps are up to date with GitHub.")))

    def toggle_art(self):
        from .. import art
        on = art.set_enabled(not art.enabled())
        self.hub.art._mem.clear()
        self.app.push(TaskScreen(
            "App art", lambda: on,
            lambda res: ("czhub will show app icons and screenshots, downloading them as "
                         "needed (small files, cached)." if res else
                         "czhub won't download icons or screenshots. Installed apps still "
                         "show their own icons.")))

    def toggle_notice(self):
        from .. import notice
        on = not notice.enabled()
        self.app.push(TaskScreen(
            "Terminal notice", lambda: notice.set_enabled(on),
            lambda res: ("When updates are waiting, opening the Terminal will show a one-line "
                         "notice. (Added to ~/.bashrc for this user.)" if res else
                         "The Terminal notice is off.")))

    def actions(self):
        from .. import notice
        from .. import art
        acts = [("Check for updates now", self.check_now),
                (self.bg_label(), self.toggle_bg),
                (f"Terminal notice: {'On' if notice.enabled() else 'Off'}", self.toggle_notice),
                (f"App art (icons, screenshots): {'On' if art.enabled() else 'Off'}",
                 self.toggle_art)]
        if self.hub.signed_in:
            return acts + [("Sign out", lambda: self.app.push(ConfirmScreen(
                "Sign out of GitHub?",
                "This deletes the sign-in token from this device. To cut off access "
                "everywhere, also revoke czhub at github.com/settings/applications.",
                self.do_logout))),
                    ("Privacy & permissions", lambda: self.app.push(
                        TextScreen(H.TOPICS["privacy"][0], text=H.TOPICS["privacy"][1])))]
        if not self.hub.can_sign_in:
            return acts + [("Why can't I sign in?", lambda: self.app.push(
                TextScreen(H.TOPICS["dev"][0], text=H.TOPICS["dev"][1])))]
        return acts + [("Sign in with GitHub", lambda: self.app.push(
            DeviceCodeScreen(on_done=lambda: None))),
                ("How sign-in works", lambda: self.app.push(
                    TextScreen(H.TOPICS["signin"][0], text=H.TOPICS["signin"][1])))]

    def do_logout(self):
        self.hub.logout()
        self.sel = 0

    def hints(self):
        return [("⏎", "Choose"), ("Esc", "Back"), ("H", "Help")]

    def key(self, k):
        acts = self.actions()
        if k == "up":
            self.sel = (self.sel - 1) % len(acts)
        elif k == "down":
            self.sel = (self.sel + 1) % len(acts)
        elif k == "enter":
            if self.busy() and self.sel == 1:
                return  # still reading the timer state
            acts[self.sel][1]()
        elif k == "refresh":
            self.refresh()
        else:
            return False

    def render(self, d):
        ui.header(d, self.title, self.header_right())
        x, y = 12, BODY_TOP + 3
        if self.hub.signed_in:
            who = self.hub.user or ui.spinner()
            d.text((x, y), "Signed in as", font=font(9), fill=MUTED)
            d.text((x + 64, y - 2), "@" + who, font=font(12, True), fill=FG)
        else:
            d.text((x, y), "Not signed in", font=font(12, True), fill=ORANGE)
            d.text((x + 92, y + 2), "(60 GitHub checks/hour)", font=font(9), fill=MUTED)
        y += 17
        if self.task.done and not self.task.error:
            rem, lim = self.task.result[1]
            if rem is not None and lim:
                d.text((x, y), f"GitHub checks left this hour: {rem:,} of {lim:,}",
                       font=font(9), fill=MUTED)
                bw = W - 2 * x
                d.rounded_rectangle([x, y + 13, x + bw, y + 17], radius=2, fill=PANEL)
                d.rounded_rectangle([x, y + 13, x + max(4, bw * rem // lim), y + 17], radius=2,
                                    fill=GREEN if rem > lim // 5 else ORANGE)
        elif self.task.done:
            d.text((x, y), friendly_error(self.task.error)[:60], font=font(9), fill=RED)
        else:
            d.text((x, y), ui.spinner() + " Checking…", font=font(9), fill=MUTED)
        acts = self.actions()
        self.sel = min(self.sel, len(acts) - 1)
        self.top = getattr(self, "top", 0)

        def row(i, ry, selected):
            label = acts[i][0]
            col = FG
            if i == 1:
                col = GREEN if self.bg[1] else (MUTED if not self.bg[0] else ORANGE)
            d.text((12, ry + 2), "› " + label, font=font(11), fill=col)
        self.top = ui.list_rows(d, len(acts), self.sel, self.top, row, y0=y + 24)


class TaskScreen(Screen):
    """Runs one job with a spinner, then shows a result sentence."""
    help_topic = "updates"

    def __init__(self, title, fn, done_text):
        self.title, self.fn, self.done_text = title, fn, done_text

    def enter(self):
        self.task = self.app.task(self.fn)

    def busy(self):
        return not self.task.done

    def hints(self):
        return [("", "Working…")] if self.busy() else [("⏎", "Done"), ("Esc", "Back")]

    def key(self, k):
        if self.busy():
            return None
        if k == "enter":
            self.app.pop()
        else:
            return False

    def render(self, d):
        ui.header(d, self.title)
        x = 12
        if self.busy():
            d.text((x, BODY_TOP + 44), ui.spinner() + "  Working…", font=font(11), fill=FG)
        elif self.task.error:
            d.text((x, BODY_TOP + 14), "✕ That didn't work", font=font(13, True), fill=RED)
            ui.paragraph(d, friendly_error(self.task.error), x, BODY_TOP + 38, W - 24,
                         font(10), FG, max_lines=5)
        else:
            d.text((x, BODY_TOP + 14), "✓ Done", font=font(14, True), fill=GREEN)
            ui.paragraph(d, self.done_text(self.task.result), x, BODY_TOP + 40, W - 24,
                         font(10), FG, max_lines=5)


class ConfirmScreen(Screen):
    def __init__(self, question, detail, on_yes):
        self.question, self.detail, self.on_yes = question, detail, on_yes
        self.title = question

    def hints(self):
        return [("Y", "Yes"), ("N", "No"), ("Esc", "Cancel")]

    def key(self, k):
        if k in ("yes",):
            self.app.pop()   # close the question first, then act
            self.on_yes()
        elif k in ("no", "back", "enter"):
            self.app.pop()

    def render(self, d):
        ui.header(d, "Confirm")
        d.text((12, BODY_TOP + 10), self.question, font=font(14, True), fill=FG)
        ui.paragraph(d, self.detail, 12, BODY_TOP + 34, W - 24, font(10), MUTED, max_lines=6)


# ──────────────────────────────── help ────────────────────────────────

class HelpScreen(Screen):
    title = "Help"
    help_topic = "keys"

    def __init__(self, context):
        self.context = context
        self.sel = 0

    def items(self):
        out = []
        if self.context and self.context in H.TOPICS:
            out.append(("context", "About this screen: " + H.TOPICS[self.context][0]))
        out += [(t, H.TOPICS[t][0]) for t in H.ORDER if t != self.context]
        out.append(("setup", "Run setup again"))
        return out

    def hints(self):
        return [("⏎", "Open"), ("Esc", "Back")]

    def key(self, k):
        items = self.items()
        if k == "up":
            self.sel = (self.sel - 1) % len(items)
        elif k == "down":
            self.sel = (self.sel + 1) % len(items)
        elif k == "enter":
            tid, _ = items[self.sel]
            if tid == "setup":
                config.set_onboarded(False)
                self.app.replace_all(WelcomeScreen())
                return
            if tid == "context":
                tid = self.context
            title, text = H.TOPICS[tid]
            self.app.push(TextScreen(title, text=text, topic="keys"))
        elif k == "help":
            pass
        else:
            return False

    def render(self, d):
        ui.header(d, "Help", "press H anywhere")
        items = self.items()
        self.top = getattr(self, "top", 0)

        def row(i, y, selected):
            tid, label = items[i]
            col = ACCENT if tid == "context" else (ORANGE if tid == "setup" else FG)
            d.text((12, y + 2), label, font=font(11, tid == "context"), fill=col)
        self.top = ui.list_rows(d, len(items), self.sel, self.top, row)


# ───────────────────────── install from GitHub ─────────────────────────

KIND_LABEL = {"deb": "Debian package", "bin": "Program, added to the launcher",
              "py": "Python script, added to the launcher"}


def no_install_reason(rel):
    from .. import installer
    arch = installer.system_arch()
    lines = [f"Release {rel['tag']} has no file czhub can install on this device ({arch}).",
             "", "czhub can install:",
             f"• a .deb package for {arch} (or 'all')",
             f"• a single Linux program for {arch}",
             "• a single Python script (.py)", "", "Files in this release:"]
    if not rel["assets"]:
        lines.append("• none (source code only).")
    lines += ["", "Build from source:"]
    if rel.get("buildable"):
        lines.append(f"✓ This release has CardputerZero packaging files ({rel['buildable']}/"
                     "meta.env), so czhub can build the .deb right here. Choose Build from source.")
    else:
        lines.append("✗ No CardputerZero packaging files (packaging/meta.env), so it can't be "
                     "built here. Ask the developer to attach an arm64 .deb to the release.")
    for a in rel["assets"]:
        kind, why = installer.classify(a, arch)
        lines.append(f"• {a['name']}: {why or 'ok'}")
    return "\n".join(lines)


def pre_port_reason(app_, rel):
    return (f"GitHub's latest release, {rel['tag']}, doesn't have the CardputerZero "
            "packaging files, but the main branch does.\n\n"
            f"That means {rel['tag']} is from before {app_['title']} was ported to the "
            "CardputerZero. It's a different (older) version line, even if its number looks "
            f"bigger than your {app_['installed'] or 'store'} version, so czhub doesn't "
            "count it as an update.\n\n"
            "Want the newest code anyway? Choose \"Build latest code (main branch)\". It builds "
            "the most recent commit. That's not an official release, so it may be less "
            "tested than the App Store version.")


def _mb(n):
    return f"{n / 1048576:.1f} MB" if n >= 104858 else f"{max(1, n // 1024)} KB"


class InstallScreen(Screen):
    help_topic = "install"

    def __init__(self, app_, cands, update=False, autostart=False):
        self.a, self.cands, self.update = app_, cands, update
        self.i = 0
        self.state = "confirm"   # confirm | working | warn | done | error
        self.task = None
        self.autostart = autostart

    def enter(self):
        if self.autostart:
            self.start()

    @property
    def cand(self):
        return self.cands[self.i]

    def busy(self):
        return self.state in ("working", "warn")

    def tick(self):
        if self.state == "working" and self.task and self.task.done:
            self.state = "error" if self.task.error else "done"
            if self.state == "done":
                self.hub.status(self.a)  # refresh labels
        return self.busy()

    def start(self):
        import threading
        self.state, self.stage, self.got, self.total = "working", "download", 0, 0
        self.cancel = False
        self.answer_evt, self.answer, self.warnings = threading.Event(), False, []

        def progress(got, total):
            self.got, self.total = got, total

        def step(name):
            self.stage = name

        def confirm(warnings):
            self.warnings, self.state = warnings, "warn"
            self.answer_evt.wait()
            self.state = "working"
            return self.answer
        self.task = self.app.task(self.hub.install, self.a, self.cand, progress=progress,
                                  cancelled=lambda: self.cancel, step=step, confirm=confirm,
                                  background=True)

    def hints(self):
        if self.state == "confirm":
            h = [("Y", "Install"), ("Esc", "Cancel")]
            if len(self.cands) > 1:
                h.insert(1, ("←→", "Other file"))
            return h + [("H", "Help")]
        if self.state == "warn":
            return [("Y", "Continue"), ("N", "Cancel")]
        if self.state == "working":
            return [("Esc", "Cancel")] if self.stage == "download" else [("", "Please wait…")]
        if self.state == "error":
            return [("R", "Try again"), ("L", "Log"), ("Esc", "Back"), ("H", "Help")]
        return [("⏎", "Done"), ("L", "Log")]

    def key(self, k):
        if self.state == "confirm":
            if k in ("yes", "enter", "install"):
                self.start()
            elif k == "left":
                self.i = (self.i - 1) % len(self.cands)
            elif k == "right":
                self.i = (self.i + 1) % len(self.cands)
            else:
                return False
        elif self.state == "warn":
            if k in ("yes", "no", "back"):
                self.answer = k == "yes"
                self.answer_evt.set()
        elif self.state == "working":
            if k == "back" and self.stage == "download":
                self.cancel = True
            return None  # don't leave mid-install
        elif self.state == "error":
            if k == "refresh":
                self.start()
            elif k == "log":
                self.show_log()
            else:
                return False
        elif self.state == "done":
            if k == "enter":
                self.app.pop()
            elif k == "log":
                self.show_log()
            else:
                return False

    def show_log(self):
        err = self.task.error if self.task else None
        log = (self.task.result or {}).get("log", []) if self.task and self.task.result else []
        if err is not None and hasattr(err, "log"):
            log = err.log
        text = "\n".join(log) or "No log output."
        if err:
            text = f"Error: {err}\n\n" + text
        self.app.push(TextScreen("Install log", text=text))

    def render(self, d):
        a = self.a
        verb = "Update" if self.update else "Install"
        ui.header(d, f"{verb} {a['title']}")
        x, y, mw = 10, BODY_TOP + 3, W - 20
        rel = self.hub.cached_release(a) or {}
        if self.state == "confirm":
            c = self.cand
            d.text((x, y), f"{rel.get('tag', '')} from github.com/{'/'.join(a['source'])}",
                   font=font(10), fill=MUTED)
            y += 16
            d.rounded_rectangle([x - 3, y, W - 8, y + 34], radius=4, fill=PANEL)
            d.text((x + 3, y + 3), ui.ellipsize(d, c["asset"]["name"], font(11, True), mw - 70),
                   font=font(11, True), fill=FG)
            if c["asset"].get("size"):
                sz = _mb(c["asset"]["size"])
                d.text((W - 14 - ui.text_w(d, sz, font(9)), y + 5), sz, font=font(9), fill=MUTED)
            label = KIND_LABEL[c["kind"]]
            if len(self.cands) > 1:
                label += f"   ({self.i + 1} of {len(self.cands)} files)"
            d.text((x + 3, y + 19), label, font=font(9), fill=MUTED)
            y += 40
            if c["asset"].get("digest", "") and str(c["asset"]["digest"]).startswith("sha256:"):
                d.text((x, y), "✓ GitHub checksum will be verified", font=font(10), fill=GREEN)
            else:
                d.text((x, y), "! No checksum from GitHub for this file", font=font(10), fill=ORANGE)
            y += 14
            d.text((x, y), "✓ CPU type checked before installing", font=font(10), fill=GREEN)
            y += 16
            if c["kind"] != "deb":
                ui.paragraph(d, "It will open in a terminal window from the launcher.",
                             x, y, mw, font(9), MUTED, max_lines=1)
            return
        if self.state == "warn":
            d.text((x, y + 4), "! Please check before continuing", font=font(12, True), fill=ORANGE)
            yy = BODY_TOP + 26
            for w in self.warnings:
                yy = ui.paragraph(d, w, x, yy, mw, font(10), FG, max_lines=4) + 4
            ui.paragraph(d, "Press Y to install anyway, or N to cancel.", x, BODY_BOTTOM - 14,
                         mw, font(9), MUTED, max_lines=1)
            return
        if self.state in ("working",):
            stages = [("download", "Download"), ("check", "Safety checks")]
            if self.cand["kind"] != "deb":
                stages.append(("wrap", "Add to the launcher"))
            stages.append(("install", "Install"))
            order = [s for s, _ in stages] + ["done"]
            cur = order.index(self.stage) if self.stage in order else 0
            yy = y + 4
            for idx, (sid, label) in enumerate(stages):
                if idx < cur:
                    mark, col = "✓", GREEN
                elif idx == cur:
                    mark, col = ui.spinner(), ACCENT
                else:
                    mark, col = "·", MUTED
                d.text((x, yy), mark, font=font(12), fill=col)
                d.text((x + 18, yy), label, font=font(11, idx == cur), fill=FG if idx <= cur else MUTED)
                if sid == "download" and idx == cur and self.total:
                    pct = self.got * 100 // max(1, self.total)
                    bx = x + 140
                    d.rounded_rectangle([bx, yy + 4, W - 14, yy + 10], radius=3, fill=PANEL)
                    d.rounded_rectangle([bx, yy + 4, bx + max(4, (W - 14 - bx) * pct // 100), yy + 10],
                                        radius=3, fill=ACCENT)
                yy += 19
            if self.stage == "install":
                ui.paragraph(d, "Installing can take a minute. Don't turn off the device.",
                             x, BODY_BOTTOM - 14, mw, font(9), MUTED, max_lines=1)
            return
        if self.state == "error":
            d.text((x, y + 6), "✕ Not installed", font=font(14, True), fill=RED)
            ui.paragraph(d, friendly_error(self.task.error), x, y + 30, mw, font(10), FG, max_lines=5)
            if "admin rights" in str(self.task.error):
                ui.paragraph(d, "Press H for how to fix this.", x, BODY_BOTTOM - 14, mw,
                             font(9), MUTED, max_lines=1)
            return
        res = self.task.result
        before, after = res.get("before"), res.get("after")
        if not res.get("changed", True):
            d.text((x, y + 6), "= Nothing changed", font=font(14, True), fill=ACCENT)
            d.text((x, y + 30), f"You already had version {after}.", font=font(11), fill=FG)
            ui.paragraph(d, "The GitHub release is the same version as the one installed, so "
                         "there was nothing to update.", x, y + 50, mw, font(10), MUTED,
                         max_lines=3)
            return
        d.text((x, y + 6), f"✓ {verb}d {a['title']}", font=font(14, True), fill=GREEN)
        if before and after:
            vf = font(13, True)
            d.text((x, y + 28), before, font=vf, fill=MUTED)
            bx = x + ui.text_w(d, before, vf) + 8
            d.text((bx, y + 28), "→", font=vf, fill=FG)
            d.text((bx + 22, y + 28), after, font=vf, fill=GREEN)
        else:
            d.text((x, y + 30), f"Version {after or res['version']}  ·  package {res['package']}",
                   font=font(10), fill=FG)
        lines = []
        if res.get("still_behind"):
            lines.append("Note: the package's own version is older than its GitHub release "
                         "tag, so czhub may still show UPDATE. That's a labeling mistake by "
                         "the developer.")
        else:
            lines.append("Find it in the launcher on the home screen.")
        if res["wrapped"]:
            lines.append("It opens in a terminal window.")
        if res.get("from_source"):
            lines.append("Built on this device from the release's source code.")
        elif not res["verified"]:
            lines.append("GitHub had no checksum for this file, so it wasn't verified.")
        ui.paragraph(d, " ".join(lines), x, y + 50, mw, font(10),
                     ORANGE if res.get("still_behind") else MUTED, max_lines=4)


class RemoveScreen(Screen):
    help_topic = "install"

    def __init__(self, app_):
        self.a = app_

    def enter(self):
        self.task = self.app.task(self.hub.uninstall, self.a, background=True)

    def busy(self):
        return not self.task.done

    def hints(self):
        if self.busy():
            return [("", "Removing…")]
        return [("⏎", "Done"), ("Esc", "Back")]

    def key(self, k):
        if self.busy():
            return None
        if k == "enter":
            self.app.pop()
        else:
            return False

    def render(self, d):
        ui.header(d, f"Uninstall {self.a['title']}")
        x = 12
        if self.busy():
            d.text((x, BODY_TOP + 40), ui.spinner() + f"  Removing {self.a['title']}…",
                   font=font(11), fill=FG)
        elif self.task.error:
            d.text((x, BODY_TOP + 14), "✕ Not removed", font=font(14, True), fill=RED)
            ui.paragraph(d, friendly_error(self.task.error), x, BODY_TOP + 38, W - 24,
                         font(10), FG, max_lines=5)
        else:
            d.text((x, BODY_TOP + 14), f"✓ Removed {self.a['title']}", font=font(14, True), fill=GREEN)
            ui.paragraph(d, "It's gone from the launcher. You can install it again any time.",
                         x, BODY_TOP + 40, W - 24, font(10), MUTED, max_lines=3)


class RepoEntryScreen(Screen):
    title = "Install from a GitHub repo"
    help_topic = "install"
    typing = True

    def __init__(self):
        self.text = ""
        self.task = None
        self.error = None

    def busy(self):
        return bool(self.task and not self.task.done)

    def tick(self):
        if self.task and self.task.done:
            t, self.task = self.task, None
            if t.error:
                self.error = friendly_error(t.error)
            elif not t.result[1]:
                self.error = "That repo has no releases yet, so there's nothing to install."
            else:
                app_ = t.result[0]
                self.app.stack.pop()
                self.app.push(AppDetailScreen(app_))
                return True
            self.typing = True
        return self.busy()

    def hints(self):
        return [("⏎", "Look up"), ("Esc", "Back"), ("?", "Help")]

    def key(self, k):
        if self.busy():
            return None
        if k.startswith("char:"):
            self.text += k[5:]
            self.error = None
        elif k == "backspace":
            if not self.text:
                return False
            self.text = self.text[:-1]
        elif k == "enter":
            self.lookup()
        else:
            return False

    def lookup(self):
        from ..github import parse_repo
        t = self.text.strip().rstrip("/")
        r = parse_repo(t) if "github.com" in t else (tuple(t.split("/", 1)) if t.count("/") == 1 else None)
        if not r or not all(r):
            self.error = "Type it as owner/repo, like RIAL0/DualRadio."
            return
        owner, repo = r
        match = next((a for a in self.hub.apps if a["source"] and
                      [s.lower() for s in a["source"]] == [owner.lower(), repo.lower()]), None)
        app_ = match or self.hub.repo_app(owner, repo)

        def work():
            return app_, self.hub.release(app_, force=True)
        self.typing = False
        self.task = self.app.task(work)

    def render(self, d):
        ui.header(d, self.title)
        x, y = 10, BODY_TOP + 6
        d.text((x, y), "Type the repo (owner/name) or paste its URL:", font=font(10), fill=MUTED)
        y += 16
        d.rounded_rectangle([x - 3, y, W - 8, y + 20], radius=4, fill=PANEL,
                            outline=ACCENT if not self.busy() else LINE)
        cursor = "▏" if int(time.monotonic() * 2) % 2 == 0 and not self.busy() else ""
        shown = self.text
        while shown and ui.text_w(d, shown + cursor, font(12, mono=True)) > W - 26:
            shown = shown[1:]
        d.text((x + 2, y + 3), shown + cursor, font=font(12, mono=True), fill=FG)
        y += 28
        if self.busy():
            d.text((x, y), ui.spinner() + "  Looking up the latest release…", font=font(10), fill=FG)
        elif self.error:
            ui.paragraph(d, self.error, x, y, W - 20, font(10), RED, max_lines=3)
        else:
            ui.paragraph(d, "Example: RIAL0/DualRadio", x, y, W - 20, font(10), MUTED, max_lines=1)
            ui.paragraph(d, "Only install apps from developers you trust. Apps from GitHub "
                         "aren't reviewed by the App Store.", x, y + 18, W - 20, font(9),
                         ORANGE, max_lines=3)


# ─────────────────────────── review updates ───────────────────────────

class ReviewScreen(Screen):
    """Walk through updates one at a time: Y update, N not now, S skip version."""
    help_topic = "updates"

    def __init__(self, apps):
        self.queue = list(apps)
        self.i = 0
        self.results = {"updated": [], "skipped": [], "later": [], "failed": []}
        self.waiting = None  # InstallScreen we pushed

    @property
    def cur(self):
        return self.queue[self.i] if self.i < len(self.queue) else None

    def resume(self):
        if self.waiting:
            st = self.waiting
            self.waiting = None
            done = st.task and st.task.done and not st.task.error
            if st.state == "confirm":  # left before starting
                return
            self.results["updated" if done else "failed"].append(self.cur["title"])
            self.i += 1

    def hints(self):
        if not self.cur:
            return [("⏎", "Done")]
        if not self.hub.candidates(self.cur):
            rel = self.hub.cached_release(self.cur) or {}
            if rel.get("buildable"):
                return [("B", "Build"), ("N", "Not now"), ("S", "Skip"), ("Esc", "Stop")]
            return [("N", "Next"), ("⏎", "Details"), ("Esc", "Stop")]
        return [("Y", "Update"), ("N", "Not now"), ("S", "Skip version"), ("Esc", "Stop")]

    def key(self, k):
        a = self.cur
        if not a:
            if k in ("enter", "back"):
                self.app.pop()
            return
        cands = self.hub.candidates(a)
        rel = self.hub.cached_release(a) or {}
        if k == "yes" and cands:
            self.waiting = InstallScreen(a, cands, update=True, autostart=True)
            self.app.push(self.waiting)
        elif k == "char:b" and not cands and rel.get("buildable"):
            self.waiting = BuildScreen(a, update=True)
            self.app.push(self.waiting)
        elif k == "no":
            self.results["later"].append(a["title"])
            self.i += 1
        elif k == "search":  # S
            self.hub.skip_version(a)
            self.results["skipped"].append(a["title"])
            self.i += 1
        elif k == "enter":
            self.app.push(AppDetailScreen(a))
        else:
            return False

    def render(self, d):
        a = self.cur
        if not a:
            r = self.results
            ui.header(d, "Review finished")
            y = BODY_TOP + 10
            for key, label, col in (("updated", "Updated", GREEN), ("failed", "Didn't install", RED),
                                    ("skipped", "Skipped (won't remind)", MUTED),
                                    ("later", "Not now", MUTED)):
                if r[key]:
                    d.text((12, y), f"{label}: {len(r[key])}", font=font(12, True), fill=col)
                    d.text((12, y + 15), ui.ellipsize(d, ", ".join(r[key]), font(9), W - 24),
                           font=font(9), fill=MUTED)
                    y += 32
            if not any(r.values()):
                d.text((12, y), "Nothing to review.", font=font(12), fill=MUTED)
            return
        ui.header(d, a["title"], f"update {self.i + 1} of {len(self.queue)}")
        rel = self.hub.cached_release(a) or {}
        x, y = 10, BODY_TOP + 3
        ui.paste_icon(d, self.hub.art.icon(a, 20), W - 30, y)
        cur_v, new_v = a["installed"] or "?", rel.get("version", "?")
        f = font(15, True)
        d.text((x, y), cur_v, font=f, fill=MUTED)
        cx = x + ui.text_w(d, cur_v, f) + 8
        d.text((cx, y), "→", font=f, fill=FG)
        d.text((cx + 24, y), new_v, font=f, fill=ORANGE)
        y += 22
        cands = self.hub.candidates(a)
        if cands:
            c = cands[0]
            check = ("✓ checksum" if str(c["asset"].get("digest") or "").startswith("sha256:")
                     else "! no checksum")
            line = f"{c['asset']['name']}  ·  {_mb(c['asset'].get('size') or 0)}  ·  {check}"
            d.text((x, y), ui.ellipsize(d, line, font(9), W - 20), font=font(9),
                   fill=GREEN if check.startswith("✓") else ORANGE)
        elif (self.hub.cached_release(a) or {}).get("buildable"):
            d.text((x, y), "No ready-made .deb, but it can be built here from source (B).",
                   font=font(9), fill=ACCENT)
        else:
            d.text((x, y), "No installable file in this release. Press Enter for details.",
                   font=font(9), fill=ORANGE)
        y += 15
        from ..textfmt import plain
        notes = plain(rel.get("body") or "") or "No release notes."
        d.line([x, y, W - 10, y], fill=LINE)
        ui.paragraph(d, notes, x, y + 4, W - 20, font(10), FG, max_lines=5)


# ─────────────────────────── build from source ───────────────────────────

class BuildScreen(InstallScreen):
    """Like InstallScreen, but downloads the release's source and builds the
    .deb on the device using its CardputerZero packaging files."""
    help_topic = "build"

    def __init__(self, app_, update=False, branch=False):
        super().__init__(app_, [{"kind": "source", "asset": {"name": "source"}}], update=update)
        self.branch = branch
        self.head_task = None

    def enter(self):
        if self.branch:
            self.head_task = self.app.task(self.hub.branch_head, self.a, True)

    def busy(self):
        return super().busy() or bool(self.head_task and not self.head_task.done)

    def start(self):
        import threading
        self.state, self.stage, self.got, self.total = "working", "download", 0, 0
        self.cancel = False
        self.answer_evt, self.answer, self.warnings = threading.Event(), False, []

        def progress(got, total):
            self.got, self.total = got, total

        def step(name):
            self.stage = name

        def confirm(warnings):
            self.warnings, self.state = warnings, "warn"
            self.answer_evt.wait()
            self.state = "working"
            return self.answer
        self.task = self.app.task(self.hub.install_source, self.a, branch=self.branch,
                                  progress=progress, cancelled=lambda: self.cancel, step=step,
                                  confirm=confirm, background=True)

    def hints(self):
        if self.state == "confirm":
            if self.head_task and (not self.head_task.done or self.head_task.error):
                return [("Esc", "Back"), ("H", "Help")]
            return [("Y", "Build & install"), ("Esc", "Cancel"), ("H", "Help")]
        return super().hints()

    def key(self, k):
        if self.state == "confirm" and k in ("left", "right"):
            return None
        if self.state == "confirm" and self.head_task and (
                not self.head_task.done or self.head_task.error) and k in ("yes", "enter"):
            return None
        return super().key(k)

    def render(self, d):
        a = self.a
        rel = self.hub.cached_release(a) or {}
        if self.state == "confirm" and self.branch:
            ui.header(d, f"Build latest {a['title']}")
            x, y, mw = 10, BODY_TOP + 3, W - 20
            ht = self.head_task
            if not ht.done:
                d.text((x, y + 30), ui.spinner() + "  Looking up the latest commit…",
                       font=font(11), fill=FG)
                return
            if ht.error:
                ui.paragraph(d, friendly_error(ht.error), x, y + 20, mw, font(10), RED,
                             max_lines=4)
                return
            h = ht.result
            d.text((x, y), f"{h['branch']} @ {h['sha'][:7]}  ·  {h['date']}", font=font(10, True),
                   fill=ACCENT)
            y = ui.paragraph(d, f"\u201c{h['message']}\u201d", x, y + 14, mw, font(9), MUTED,
                             max_lines=2) + 3
            y = ui.paragraph(d, "Builds the newest code from GitHub, not an official release. "
                             "It may be less tested than the App Store version.",
                             x, y, mw, font(10), FG, max_lines=3) + 3
            d.text((x, y), "! Runs the developer's build scripts on this device (as you,",
                   font=font(9), fill=ORANGE)
            d.text((x, y + 12), "  not admin). Source code has no GitHub checksum.",
                   font=font(9), fill=ORANGE)
            return
        if self.state == "confirm":
            ui.header(d, f"Build {a['title']} {rel.get('tag', '')}")
            x, y, mw = 10, BODY_TOP + 3, W - 20
            d.text((x, y), f"Source from github.com/{'/'.join(a['source'])}", font=font(10),
                   fill=MUTED)
            y += 16
            y = ui.paragraph(d, "There's no ready-made .deb in this release, but it has "
                             "CardputerZero packaging files. czhub will download the source "
                             "code, build the package here, then install it.",
                             x, y, mw, font(10), FG, max_lines=4) + 4
            d.text((x, y), "! Runs the developer's build scripts on this device (as you,",
                   font=font(9), fill=ORANGE)
            d.text((x, y + 12), "  not admin). Source code has no GitHub checksum.",
                   font=font(9), fill=ORANGE)
            d.text((x, y + 28), "Big repos can take a few minutes on Wi-Fi.", font=font(9),
                   fill=MUTED)
            return
        if self.state == "working":
            ui.header(d, f"Building {a['title']}")
            stages = [("download", "Download source"), ("check", "Unpack"),
                      ("build", "Run build.sh"), ("package", "Make the .deb"),
                      ("install", "Install")]
            order = [s_ for s_, _ in stages] + ["done"]
            cur = order.index(self.stage) if self.stage in order else 0
            x, yy = 10, BODY_TOP + 4
            for idx, (sid, label) in enumerate(stages):
                mark, col = (("✓", GREEN) if idx < cur else (ui.spinner(), ACCENT)
                             if idx == cur else ("·", MUTED))
                d.text((x, yy), mark, font=font(12), fill=col)
                d.text((x + 18, yy), label, font=font(11, idx == cur),
                       fill=FG if idx <= cur else MUTED)
                if sid == "download" and idx == cur and self.got:
                    txt = _mb(self.got) + (f" of {_mb(self.total)}" if self.total else "")
                    d.text((x + 150, yy + 1), txt, font=font(10), fill=MUTED)
                yy += 19
            return
        super().render(d)


# ─────────────────────────────── screenshots ───────────────────────────────

class ScreenshotScreen(Screen):
    """Full-screen store screenshots (they're 320x170, the Cardputer's size)."""
    help_topic = "keys"
    fullscreen = True

    def __init__(self, app_):
        self.a = app_
        self.i = 0

    OVERLAY_SECS = 2.5

    def enter(self):
        self.hub.art.prefetch_shots(self.a["screenshots"])
        self.touched = time.monotonic()

    def overlay_on(self):
        return time.monotonic() - self.touched < self.OVERLAY_SECS

    def busy(self):
        return self.hub.art.busy() or self.overlay_on()

    def tick(self):
        on = self.overlay_on()
        changed = on != getattr(self, "_was_on", None)
        self._was_on = on
        return changed or self.hub.art.busy()

    def key(self, k):
        self.touched = time.monotonic()
        n = len(self.a["screenshots"])
        if k in ("right", "down", "enter") and n:
            self.i = (self.i + 1) % n
        elif k in ("left", "up") and n:
            self.i = (self.i - 1) % n
        else:
            return False

    def render(self, d):
        urls = self.a["screenshots"]
        img, state = self.hub.art.screenshot(urls[self.i])
        if img is not None:
            ox, oy = (W - img.width) // 2, (ui.H - img.height) // 2
            d._image.paste(img, (ox, oy), img)
        else:
            msg = {"loading": ui.spinner() + "  Loading screenshot…",
                   "failed": "Couldn't load this screenshot.",
                   "off": "App art is off (Account & settings)."}[state]
            d.text(((W - ui.text_w(d, msg, font(11))) // 2, 70), msg, font=font(11), fill=MUTED)
        if img is not None and not self.overlay_on():
            return  # clean full-screen view; any key brings the label back
        # small overlay: position + keys
        label = f"{self.i + 1}/{len(urls)}  ←→  Esc"
        f = font(9, True)
        w = ui.text_w(d, label, f) + 10
        d.rounded_rectangle([W - w - 4, 4, W - 4, 17], radius=6, fill=(0, 0, 0))
        d.text((W - w + 1, 5), label, font=f, fill=FG)
