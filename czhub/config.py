"""Config, token and cache storage. Nothing secret is hard-coded here.

Settings come from ~/.config/czhub/config.json, overridden by env vars:
  CZHUB_CLIENT_ID     GitHub App client ID (device flow enabled)
  CZHUB_REGISTRY_URL  URL or local path of the AppStore registry.json

If no client ID is set by the user, the one shipped with the package is used
(/usr/share/APPLaunch/apps/czhub/client_id). An OAuth client ID is public by
design (like the GitHub CLI's), but it's kept out of the source code anyway.
"""
import json
import os

CONFIG_DIR = os.path.join(
    os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "czhub"
)
CACHE_DIR = os.path.join(
    os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "czhub"
)
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
TOKEN_FILE = os.path.join(CONFIG_DIR, "token")
ONBOARDED_FILE = os.path.join(CONFIG_DIR, "onboarded")
SHIPPED_CLIENT_ID = "/usr/share/APPLaunch/apps/czhub/client_id"

# Global store registry (schema v2), from CardputerZero/packages update-index.yml
DEFAULT_REGISTRY_URL = "https://cardputerzero.github.io/generated/registry.json"


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip() or None
    except OSError:
        return None


def load_config():
    cfg = {}
    try:
        with open(CONFIG_FILE) as f:
            cfg = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    if os.environ.get("CZHUB_CLIENT_ID"):
        cfg["client_id"] = os.environ["CZHUB_CLIENT_ID"]
    if os.environ.get("CZHUB_REGISTRY_URL"):
        cfg["registry_url"] = os.environ["CZHUB_REGISTRY_URL"]
    if not cfg.get("client_id"):
        cfg["client_id"] = _read(SHIPPED_CLIENT_ID)
    cfg.setdefault("registry_url", DEFAULT_REGISTRY_URL)
    cfg.setdefault("repo_overrides", {})
    return cfg


def save_token(token):
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    # Create with 0600 from the start so the token is never world-readable.
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token.strip() + "\n")


def load_token():
    return _read(TOKEN_FILE)


def delete_token():
    try:
        os.remove(TOKEN_FILE)
        return True
    except FileNotFoundError:
        return False


def is_onboarded():
    return os.path.exists(ONBOARDED_FILE)


def set_onboarded(done=True):
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    if done:
        open(ONBOARDED_FILE, "w").close()
    elif os.path.exists(ONBOARDED_FILE):
        os.remove(ONBOARDED_FILE)


def cache_load(name, default=None):
    try:
        with open(os.path.join(CACHE_DIR, name)) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def cache_save(name, data):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = os.path.join(CACHE_DIR, name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, os.path.join(CACHE_DIR, name))
