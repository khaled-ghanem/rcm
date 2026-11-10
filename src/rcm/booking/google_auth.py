"""Connect the owner's Google Calendar to the booking service, once:

    python -m rcm.booking.google_auth [--env .env]          (make booking-google)

Needs RCM_GOOGLE_CLIENT_ID and RCM_GOOGLE_CLIENT_SECRET in the .env: an OAuth client of type "Desktop app" in the
owner's Google Cloud project, with the Google Calendar API enabled. Opens Google's consent page in the browser (and
prints its link), waits on 127.0.0.1 for Google's answer, and writes RCM_GOOGLE_REFRESH_TOKEN into the .env (mode
600). The token is never printed. Then it reads the busy times of the coming week to show the connection works.

Set the consent screen to "In production" first: Google ends the refresh tokens of apps left in "Testing" after seven
days. An unverified app works for its owner (Google shows a warning: Advanced -> continue).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import secrets
import sys
import time
import webbrowser
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from rcm.booking.google import SCOPES, TOKEN_URL, CalendarError, GoogleCalendar
from rcm.config import Settings
from rcm.config.settings import secret_value

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
WAIT_SECONDS = 300


def write_env(path: Path, values: dict[str, str]) -> None:
    """Set `values` in the .env (other lines kept as they were), mode 600."""
    lines = path.read_text().splitlines() if path.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    path.write_text("\n".join([*kept, *(f"{k}={v}" for k, v in values.items())]) + "\n")
    os.chmod(path, 0o600)


def _answer(port_holder: dict) -> tuple[HTTPServer, dict]:
    got: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (the http.server name)
            got.update({k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()})
            ok = "code" in got
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            text = ("Teriaq is connected to your calendar. You can close this tab. / تم ربط ترياق بالتقويم."
                    if ok else "Google did not give access. / لم يتم منح الإذن.")
            self.wfile.write(f"<p style='font:18px sans-serif;margin:3em'>{text}</p>".encode())

        def log_message(self, *args):  # the answer carries the code: never print it
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port_holder["port"] = server.server_address[1]
    return server, got


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--env", default=".env", help="the .env to read the client from and write the token into")
    ap.add_argument("--no-browser", action="store_true", help="only print the link")
    args = ap.parse_args(argv)
    env = Path(args.env)
    settings = Settings(_env_file=env if env.exists() else None)  # type: ignore[call-arg]
    if not (settings.google_client_id and secret_value(settings.google_client_secret)):
        print("Set RCM_GOOGLE_CLIENT_ID and RCM_GOOGLE_CLIENT_SECRET in the .env first (docs/OPERATIONS.md).", file=sys.stderr)
        return 2

    holder: dict = {}
    server, got = _answer(holder)
    redirect = f"http://127.0.0.1:{holder['port']}/"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    url = AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    print("Open this link and allow Teriaq to read your free times and add the meetings:\n\n" + url + "\n")
    if not args.no_browser:
        webbrowser.open(url)
    deadline = time.monotonic() + WAIT_SECONDS
    server.timeout = 5
    while "code" not in got and "error" not in got and time.monotonic() < deadline:
        server.handle_request()  # one request at a time (the browser may ask for a favicon too)
    server.server_close()
    if got.get("state") != state or "code" not in got:
        print("No answer from Google (or it was refused): nothing changed.", file=sys.stderr)
        return 1

    res = httpx.post(TOKEN_URL, data={"code": got["code"], "client_id": settings.google_client_id,
                                      "client_secret": secret_value(settings.google_client_secret), "redirect_uri": redirect,
                                      "grant_type": "authorization_code", "code_verifier": verifier}, timeout=20)
    token = res.json().get("refresh_token") if res.status_code == 200 else None
    if not token:
        print(f"Google did not give a refresh token ({res.status_code}): nothing changed.", file=sys.stderr)
        return 1
    granted = set(res.json().get("scope", "").split())
    missing = [s.rsplit("/", 1)[-1] for s in SCOPES if s not in granted]
    if missing:  # the consent page lets the owner untick a permission
        print(f"These permissions were not given: {', '.join(missing)}. Run it again and tick both.", file=sys.stderr)
        return 1
    write_env(env, {"RCM_GOOGLE_REFRESH_TOKEN": token})
    print(f"Saved RCM_GOOGLE_REFRESH_TOKEN in {env} (not shown).")
    calendar = GoogleCalendar(settings.google_client_id, secret_value(settings.google_client_secret), token, settings.google_calendar_id)
    now = datetime.now(UTC)
    try:
        busy = calendar.busy(now, now + timedelta(days=7))
    except CalendarError as exc:
        print(f"Connected, but reading the calendar failed: {exc}", file=sys.stderr)
        return 1
    print(f"Connected: {len(busy)} busy time(s) in the coming week. Send it to the demo server later: make demo-booking-keys")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
