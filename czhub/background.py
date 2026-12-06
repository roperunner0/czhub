"""Turn the background update checker (a systemd timer) on or off."""
import shutil
import subprocess

import os

from .installer import InstallError, root_cmd

TIMER = "czhub-update-check.timer"
INTERVAL_TEXT = "four times a day"


def available():
    if not shutil.which("systemctl"):
        return False
    r = subprocess.run(["systemctl", "cat", TIMER], capture_output=True, text=True)
    return r.returncode == 0


def enabled():
    r = subprocess.run(["systemctl", "is-enabled", TIMER], capture_output=True, text=True)
    return r.stdout.strip() == "enabled"


def set_enabled(on):
    if os.geteuid() != 0:
        from . import helper
        helper.call({"op": "timer", "on": bool(on)})
        return enabled()
    action = ["enable", "--now"] if on else ["disable", "--now"]
    r = subprocess.run(root_cmd(["systemctl"] + action + [TIMER]),
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise InstallError("Couldn't change background checks: " +
                           (r.stderr.strip() or r.stdout.strip())[-160:])
    return enabled()
