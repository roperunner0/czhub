"""Minimal GitHub REST client: just what the companion app needs."""
import base64
import re

from .http import HTTPError, request_json

API = "https://api.github.com"
_REPO_RE = re.compile(r"github\.com[/:]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")


def parse_repo(url):
    """'https://github.com/o/r(.git)(/...)' -> ('o', 'r') or None."""
    if not url:
        return None
    m = _REPO_RE.search(url)
    if not m:
        return None
    owner, repo = m.group(1), m.group(2)
    if repo.endswith(".git"):
        repo = repo[:-4]
    return owner, repo


class GitHub:
    def __init__(self, token=None):
        self.token = token

    def _get(self, path):
        headers = {"Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return request_json(API + path, headers=headers)

    def user(self):
        return self._get("/user")

    def rate_limit(self):
        """Doesn't count against the limit. Returns (remaining, limit)."""
        core = self._get("/rate_limit").get("resources", {}).get("core", {})
        return core.get("remaining"), core.get("limit")

    def latest_release(self, owner, repo):
        """Latest non-draft, non-prerelease release, or None if the repo has none."""
        try:
            return self._get(f"/repos/{owner}/{repo}/releases/latest")
        except HTTPError as e:
            if e.status == 404:
                return None
            raise

    def branch_head(self, owner, repo):
        """Latest commit on the default branch: {branch, sha, date, message}."""
        info = self._get(f"/repos/{owner}/{repo}")
        branch = info.get("default_branch") or "main"
        c = self._get(f"/repos/{owner}/{repo}/commits/{branch}")
        commit = c.get("commit", {})
        return {"branch": branch, "sha": c.get("sha", ""),
                "date": (commit.get("committer") or {}).get("date", "")[:10],
                "message": (commit.get("message") or "").splitlines()[0][:100]}

    def file_exists(self, owner, repo, path, ref=None):
        q = f"?ref={ref}" if ref else ""
        try:
            self._get(f"/repos/{owner}/{repo}/contents/{path}{q}")
            return True
        except HTTPError as e:
            if e.status == 404:
                return False
            raise

    def readme(self, owner, repo):
        """README as plain text, or None."""
        try:
            data = self._get(f"/repos/{owner}/{repo}/readme")
        except HTTPError as e:
            if e.status == 404:
                return None
            raise
        return base64.b64decode(data.get("content", "")).decode("utf-8", "replace")

    def find_repo_by_name(self, owner, package):
        """Fallback matcher: look in a developer's repos for one named like the package."""
        want = _norm(package)
        if len(want) < 3:
            return None
        page = 1
        while page <= 3:  # cap at 300 repos
            try:
                repos = self._get(f"/users/{owner}/repos?per_page=100&page={page}")
            except HTTPError as e:
                if e.status == 404:  # user gone: a real "no repo"
                    return None
                raise  # network/limit errors must not be remembered as "no repo"
            if not repos:
                return None
            for r in repos:
                if r["name"] == "packages":
                    continue
                n = _norm(r["name"])
                if n == want or n.endswith(want) or n.startswith(want):
                    return owner, r["name"]
            page += 1
        return None


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())
