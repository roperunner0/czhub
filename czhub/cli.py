"""czhub command line (the GUI is `python3 -m czhub.gui`).

  czhub login        sign in with a code entered on your phone
  czhub logout       delete the saved token
  czhub whoami       show the signed-in account
  czhub store        list store apps and the GitHub repo each maps to
  czhub check        check installed apps for newer GitHub releases
  czhub keytest      show what each key press sends (typing problems)
"""
import argparse
import json
import os
import struct
import sys
import urllib.error

from . import auth
from .http import HTTPError
from .service import UPDATE, Hub, net_check


def cmd_login(hub, args):
    if not hub.can_sign_in:
        raise auth.AuthError("No client_id configured. See README, 'Developer setup'.")
    flow = hub.login_start()
    print(f"\nOn your phone open:  {flow['verification_uri']}")
    print(f"Enter code:          {flow['user_code']}\n")
    print("Waiting for approval...", flush=True)
    print(f"Signed in as {hub.login_poll(flow)}.")


def cmd_logout(hub, args):
    hub.logout()
    print("Signed out.")


def cmd_whoami(hub, args):
    if not hub.signed_in:
        print("Not signed in. Run: czhub login")
        return 1
    print(hub.load_user())


def cmd_doctor(hub, args):
    ok, problem, hint = net_check()
    print("Network:  " + ("OK" if ok else f"{problem}: {hint}"))
    print("Sign-in:  " + ("available" if hub.can_sign_in else "no client_id configured"))
    print("Account:  " + (hub.load_user() if hub.signed_in and ok else "not signed in"))
    if ok:
        rem, lim = hub.rate()
        print(f"API:      {rem}/{lim} requests left this hour")


def cmd_store(hub, args):
    apps = hub.load_apps(force=args.refresh)
    if args.resolve:
        for a in apps:
            hub.resolve(a)
    if args.json:
        print(json.dumps(apps, indent=2))
        return
    for a in apps:
        repo = "/".join(a["source"]) if a["source"] else "-"
        tag = f" ({a['matched_by']})" if a["matched_by"] not in (None, "source") else ""
        print(f"{a['title'][:22]:22} {a['version'] or '?':>12}  {repo}{tag}")
    linked = sum(1 for a in apps if a["source"])
    print(f"\n{linked}/{len(apps)} apps linked to a GitHub repo")


def cmd_check(hub, args):
    hub.load_apps()
    hub.check_installed(force=args.refresh)
    mine = [a for a in hub.apps if a.get("present")]
    for a in mine:
        rel = hub.cached_release(a)
        gh = rel["version"] if rel else "-"
        inst = a["installed"] or "?"
        print(f"{a['title'][:20]:20} inst={inst:>12} gh={gh:>10}  {hub.status(a)}")
    n = sum(1 for a in mine if hub.status(a) == UPDATE)
    linked = sum(1 for a in mine if a["source"])
    print(f"\n{len(mine)} app(s) on this device, {linked} linked to a repo, "
          f"{n} with a newer GitHub release")


def cmd_check_updates(hub, args):
    """Background check (systemd timer) or manual: writes the update report."""
    import time
    hub.load_apps(force=True)
    if not args.quiet:
        mine = sum(1 for a in hub.apps if a.get("present"))
        print(f"Checking {mine} installed app(s) against GitHub…", flush=True)
    hub.check_installed(force=True)
    report = hub.write_report()
    if not args.quiet:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(report["ts"]))
        print(f"Checked at {when}: {report['count']} update(s) available")
        for u in report["updates"]:
            print(f"  {u['title']}: {u['installed']} -> {u['latest']}  (github.com/{u['repo']})")
        if report["failed"]:
            print(f"{len(report['failed'])} app(s) couldn't be checked this time "
                  f"({', '.join(report['failed'][:5])}). They'll be retried next check.")
        if report["count"]:
            print("Open czhub > Updates > Review updates to install them.")


def cmd_updates(hub, args):
    r = Hub.read_report()
    if not r:
        print("No update check has run yet. Run: czhub check-updates")
        return
    import time
    print(f"Last check: {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['ts']))}")
    for u in r["updates"]:
        print(f"  {u['title']}: {u['installed']} -> {u['latest']}")
    print(f"{r['count']} update(s) available")


def cmd_notice(hub, args):
    from . import notice
    if args.state in ("on", "off"):
        notice.set_enabled(args.state == "on")
    on = notice.enabled()
    print(f"Terminal update notice is {'on' if on else 'off'} for this user"
          + (" (in ~/.bashrc)." if on else "."))
    if not on:
        print("Turn it on with: czhub notice on")


def cmd_keytest(hub, args):
    """Show what the keyboard sends, for debugging typing problems."""
    import select
    import time
    from .gui import keys
    paths = keys._find_keyboards()
    if not paths:
        print("No keyboard found. Are you in the 'input' group?")
        return 1
    fds = {}
    for path in paths:
        try:
            fds[os.open(path, os.O_RDONLY | os.O_NONBLOCK)] = path
        except OSError as e:
            print(f"Can't open {path}: {e}")
    for dev, name, bus in keys._input_devices(full=True):
        if any(os.path.realpath(dev) == os.path.realpath(p) for p in paths):
            print(f"{dev}  name={name!r}  bus=0x{bus or 0:02x}")
    for fd, path in fds.items():
        print(f"reading {path}  built-in layout: {keys.is_builtin(path)}")
    print(f"Press keys (Sym+N etc.) for {args.seconds}s. Ctrl+C to stop.", flush=True)
    end = time.time() + args.seconds
    shift = False
    while time.time() < end:
        r, _, _ = select.select(list(fds), [], [], 0.5)
        for fd in r:
            data = os.read(fd, keys.EVENT_SIZE * 32)
            for i in range(0, len(data) - keys.EVENT_SIZE + 1, keys.EVENT_SIZE):
                _, _, etype, code, value = struct.unpack_from(keys.EVENT_FMT, data, i)
                if etype != keys.EV_KEY:
                    continue
                if code in (keys.KEY_LEFTSHIFT, keys.KEY_RIGHTSHIFT):
                    shift = value != 0
                if value != 1:
                    continue
                b = fd in fds and keys.is_builtin(fds[fd])
                print(f"code {code:3}  shift={int(shift)}  typing -> "
                      f"{keys.translate(code, shift, True, builtin=b)}", flush=True)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="czhub")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("login", "logout", "whoami", "doctor"):
        sub.add_parser(name)
    s = sub.add_parser("store")
    s.add_argument("--json", action="store_true")
    s.add_argument("--refresh", action="store_true")
    s.add_argument("--resolve", action="store_true",
                   help="guess repos for apps with no source_repo (uses API)")
    c = sub.add_parser("check")
    c.add_argument("--refresh", action="store_true")
    cu = sub.add_parser("check-updates", help="check all installed apps, save the report")
    cu.add_argument("--quiet", action="store_true")
    cu.add_argument("--system", action="store_true",
                    help="include every user's GitHub installs (used by the timer)")
    sub.add_parser("updates", help="show the last update report")
    n = sub.add_parser("notice", help="Terminal notice when updates are waiting")
    n.add_argument("state", nargs="?", choices=["on", "off", "status"], default="status")
    k = sub.add_parser("keytest", help="show what each key press sends")
    k.add_argument("seconds", nargs="?", type=int, default=20)
    args = p.parse_args(argv)
    try:
        hub = Hub(system=getattr(args, "system", False))
        return globals()[f"cmd_{args.cmd.replace('-', '_')}"](hub, args) or 0
    except (auth.AuthError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except HTTPError as e:
        print(f"GitHub error: {e}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:  # no network, DNS, TLS
        print(f"Network error: {e.reason}. Check Wi-Fi, or run: czhub doctor", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
