"""Tiny HTTP helpers on top of urllib (stdlib only)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "czhub/0.1 (CardputerZero)"


class HTTPError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


def request_json(url, method="GET", data=None, headers=None, timeout=25, retries=2):
    """GET requests are retried on network hiccups (timeouts, dropped
    connections, slow TLS handshakes on weak Wi-Fi). HTTP errors aren't."""
    attempts = 1 + (retries if method == "GET" else 0)
    for n in range(attempts):
        try:
            return _request_json(url, method, data, headers, timeout)
        except HTTPError:
            raise
        except (urllib.error.URLError, OSError):
            if n == attempts - 1:
                raise
            time.sleep((2, 5, 10)[min(n, 2)])


def _request_json(url, method, data, headers, timeout):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    hdrs.update(headers or {})
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise HTTPError(e.code, e.read().decode("utf-8", "replace")) from None
    return json.loads(raw) if raw else None
