"""Read the CardputerZero AppStore registry.json and normalise each app.

Real schema (v2, from CardputerZero/packages oss/generate-registry.py):
  {"schema_version": 2, "apps": [
     {"title", "summary", "version", "source_repo", "author": {"github", ...},
      "download": {"package", "url", "sha256", ...}, "categories", ...}]}

The parser still accepts other shapes so a schema change doesn't break it.
"""
import json
import os
import re

from .github import parse_repo
from .http import request_json

NAME_KEYS = ("package", "package_name", "name", "id")
TITLE_KEYS = ("title", "app_name", "display_name", "name")
VERSION_KEYS = ("version", "ver")
SOURCE_KEYS = ("source_repo", "source", "source_url", "repository", "repo",
               "homepage", "url", "website")
LIST_KEYS = ("apps", "packages", "items", "data")

# Older publish flow: downloads in github.com/<dev>/packages/releases/...
_FORK_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/packages/releases/")


def load_registry(location):
    if not location:
        raise ValueError("No registry_url set.")
    if location.startswith(("http://", "https://")):
        return request_json(location, timeout=30)
    with open(os.path.expanduser(location)) as f:
        return json.load(f)


def _first(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v)


def _entries(registry):
    if isinstance(registry, list):
        return [(None, e) for e in registry if isinstance(e, dict)]
    if isinstance(registry, dict):
        for k in LIST_KEYS:
            if k in registry:
                return _entries(registry[k])
        if registry and all(isinstance(v, dict) for v in registry.values()):
            return list(registry.items())
    return []


def _source_repo(entry):
    for scope in (entry, entry.get("store") or {}, entry.get("meta") or {}):
        if isinstance(scope, dict):
            for k in SOURCE_KEYS:
                v = scope.get(k)
                if isinstance(v, dict):
                    v = v.get("url")
                if isinstance(v, str):
                    r = parse_repo(v)
                    if r and r[1] != "packages":
                        return r
    return None


def _publisher(entry):
    author = entry.get("author")
    if isinstance(author, dict) and author.get("github"):
        return author["github"]
    for s in _walk_strings(entry):
        m = _FORK_RE.search(s)
        if m:
            return m.group(1)
    return None


def _package(key, e):
    dl = e.get("download")
    if isinstance(dl, dict) and dl.get("package"):
        return dl["package"]
    return key or _first(e, NAME_KEYS)


def normalise(registry):
    apps = []
    for key, e in _entries(registry):
        pkg = _package(key, e)
        if not pkg:
            continue
        author = e.get("author") if isinstance(e.get("author"), dict) else {}
        apps.append({
            "package": pkg,
            "title": _first(e, TITLE_KEYS) or pkg,
            "summary": e.get("summary") or "",
            "description": e.get("description") or "",
            "version": _first(e, VERSION_KEYS),
            "author": author.get("display_name") or author.get("github") or "",
            "categories": e.get("categories") or [],
            "icon_url": e.get("icon") if isinstance(e.get("icon"), str) and
                        e["icon"].startswith("http") else "",
            "screenshots": [u for u in (e.get("screenshots") or [])
                            if isinstance(u, str) and u.startswith("http")][:6],
            "source": _source_repo(e),      # (owner, repo) or None
            "publisher": _publisher(e),     # GitHub user, for fallback matching
        })
    apps.sort(key=lambda a: a["title"].lower())
    return apps
