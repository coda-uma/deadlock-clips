#!/usr/bin/env python3
"""One-time YouTube OAuth setup for SOULLOCK.

Requires a Google Cloud OAuth client (type: Desktop app) and these env vars:
    YOUTUBE_CLIENT_ID
    YOUTUBE_CLIENT_SECRET

Runs a local loopback consent flow, then stores ONLY the refresh token in
~/.soullock/youtube_oauth.json (override folder/file with YOUTUBE_TOKEN_FILE).
The token never gets printed and never lives inside the repo.

Usage:
    py -3.15 tools/youtube_auth.py            # consent flow + save refresh token
    py -3.15 tools/youtube_auth.py --check    # verify creds/token refresh works
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import sys
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import youtube_client as yc  # noqa: E402

CONSENT_TIMEOUT_SECONDS = 300


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        self.server.result = {k: v[0] for k, v in params.items()}  # type: ignore[attr-defined]
        ok = "code" in params and "error" not in params
        body = (b"<h2>SOULLOCK YouTube auth " + (b"complete. You can close this tab." if ok else b"failed. Check the terminal.") + b"</h2>")
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def run_consent_flow() -> int:
    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        print("Missing YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET environment variables.", file=sys.stderr)
        print("Create an OAuth 'Desktop app' client in Google Cloud (YouTube Data API v3 enabled),", file=sys.stderr)
        print("then set both env vars and rerun this script. See tools/README.md.", file=sys.stderr)
        return 1

    server = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    server.result = {}  # type: ignore[attr-defined]
    redirect_uri = f"http://127.0.0.1:{server.server_port}/"
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())

    query = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(yc.SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    auth_url = f"{yc.AUTH_URL}?{query}"
    print("Opening the Google consent page in your browser...")
    print("If it doesn't open, paste this URL into a browser:")
    print(auth_url)
    try:
        webbrowser.open(auth_url)
    except Exception:  # noqa: BLE001 - browser launch is best-effort; URL is printed above
        pass

    deadline = time.time() + CONSENT_TIMEOUT_SECONDS
    try:
        while not server.result and time.time() < deadline:  # type: ignore[attr-defined]
            server.timeout = 1
            server.handle_request()
    finally:
        result = dict(server.result)  # type: ignore[attr-defined]
        server.server_close()

    if not result:
        print("Timed out waiting for the Google consent callback.", file=sys.stderr)
        return 1
    if result.get("error"):
        print(f"Google returned an error: {str(result.get('error'))[:80]}", file=sys.stderr)
        return 1
    if result.get("state") != state:
        print("State mismatch in OAuth callback; aborting.", file=sys.stderr)
        return 1
    code = result.get("code", "")
    if not code:
        print("No authorization code in callback.", file=sys.stderr)
        return 1

    try:
        resp = requests.post(
            yc.TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
            timeout=yc.REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        print(f"Token exchange network error: {type(exc).__name__}", file=sys.stderr)
        return 1
    if resp.status_code != 200:
        reason = "unknown"
        try:
            reason = str(resp.json().get("error", "unknown"))
        except ValueError:
            pass
        print(f"Token exchange failed: HTTP {resp.status_code} ({reason})", file=sys.stderr)
        return 1
    try:
        payload = resp.json()
    except ValueError:
        print("Token endpoint returned invalid JSON.", file=sys.stderr)
        return 1
    refresh_token = str(payload.get("refresh_token", "")).strip()
    if not refresh_token:
        print("Google did not return a refresh token. Revoke the app's access at myaccount.google.com/permissions and rerun.", file=sys.stderr)
        return 1

    store = yc.token_store_path()
    store.parent.mkdir(parents=True, exist_ok=True)
    if store.exists():
        shutil.copy2(store, store.with_name(store.name + ".bak"))
    record = {
        "refresh_token": refresh_token,
        "scopes": str(payload.get("scope", " ".join(yc.SCOPES))).split(),
        "obtained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    store.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"Saved refresh token to {store}")
    print("Keep YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET set as env vars; the uploader reads the token from that file.")
    print("Next: py -3.15 tools/youtube_auth.py --check")
    return 0


def check() -> int:
    creds, missing = yc.load_credentials()
    if missing:
        print("Missing credentials: " + ", ".join(missing), file=sys.stderr)
        print("See tools/README.md -> 'YouTube upload' for the one-time setup.", file=sys.stderr)
        return 1
    try:
        _token, expires_in = yc.refresh_access_token(creds)
    except yc.YouTubeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"OK: credentials present and refresh token works (access token valid ~{expires_in}s).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SOULLOCK YouTube OAuth helper.")
    parser.add_argument("--check", action="store_true", help="Verify existing credentials by refreshing a token.")
    args = parser.parse_args(argv)
    return check() if args.check else run_consent_flow()


if __name__ == "__main__":
    raise SystemExit(main())
