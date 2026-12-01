"""GitHub OAuth device flow.

The device shows a short code; you enter it at github.com/login/device on
your phone. Uses a GitHub App with Device Flow enabled: only its client ID
is needed (no client secret), and tokens are limited to the app's
permissions, so a copied client ID can't be used to request more access.
"""
import time

from .http import request_json

DEVICE_CODE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
GRANT = "urn:ietf:params:oauth:grant-type:device_code"

# Reading public releases needs no scopes; a token just raises the rate
# limit from 60 to 5,000 requests/hour.
DEFAULT_SCOPE = ""


class AuthError(Exception):
    pass


def start(client_id, scope=DEFAULT_SCOPE):
    """Step 1: get a user code to show on screen.

    Returns dict with device_code, user_code, verification_uri,
    expires_in, interval.
    """
    if not client_id:
        raise AuthError("No client_id set. See README: register an OAuth App.")
    resp = request_json(
        DEVICE_CODE_URL, method="POST", data={"client_id": client_id, "scope": scope}
    )
    if "error" in resp:
        raise AuthError(resp.get("error_description") or resp["error"])
    return resp


def poll(client_id, device_code, interval=5, expires_in=900, sleep=time.sleep,
         on_wait=None):
    """Step 2: poll until the user approves. Returns the access token."""
    deadline = time.monotonic() + expires_in
    while time.monotonic() < deadline:
        sleep(interval)
        resp = request_json(
            TOKEN_URL,
            method="POST",
            data={"client_id": client_id, "device_code": device_code,
                  "grant_type": GRANT},
        )
        if "access_token" in resp:
            return resp["access_token"]
        err = resp.get("error")
        if err == "authorization_pending":
            if on_wait:
                on_wait()
            continue
        if err == "slow_down":
            interval = resp.get("interval", interval + 5)
            continue
        if err == "expired_token":
            raise AuthError("Code expired. Run login again.")
        if err == "access_denied":
            raise AuthError("Sign-in was cancelled.")
        raise AuthError(resp.get("error_description") or err or "Unknown error")
    raise AuthError("Code expired. Run login again.")
