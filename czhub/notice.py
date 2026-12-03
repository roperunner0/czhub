"""Opt-in Terminal notice ("czhub: 2 app updates available").

The App Store doesn't let packages add files to /etc/profile.d, so the notice
is a guarded line in the user's own ~/.bashrc, added only when they turn it
on. The guard ([ -r ... ]) makes it a no-op if czhub is ever removed.
"""
import os

SCRIPT = "/usr/share/APPLaunch/apps/czhub/czhub-profile.sh"
START = "# >>> czhub update notice >>>"
END = "# <<< czhub update notice <<<"
BLOCK = f'{START}\n[ -r {SCRIPT} ] && . {SCRIPT}\n{END}\n'


def _rc():
    return os.path.join(os.path.expanduser("~"), ".bashrc")


def enabled():
    try:
        with open(_rc()) as f:
            return START in f.read()
    except OSError:
        return False


def set_enabled(on):
    rc = _rc()
    try:
        with open(rc) as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    if START in text:
        before, rest = text.split(START, 1)
        after = rest.split(END, 1)[1] if END in rest else ""
        text = before.rstrip("\n") + ("\n" if before.strip() else "") + after.lstrip("\n")
    if on:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + BLOCK
    try:
        with open(rc, "w") as f:
            f.write(text)
    except OSError:
        # Gh0st OS locks ~/.bashrc for apps, so a sandboxed app can't start
        # code in the Terminal. The Terminal itself isn't sandboxed.
        raise ReadOnlyRc("~/.bashrc is read-only for apps here (Gh0st OS). In the "
                         "Terminal, run: czhub notice " + ("on" if on else "off")) from None
    return enabled()


class ReadOnlyRc(OSError):
    pass
