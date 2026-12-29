#!/usr/bin/env python3
"""Small YouTube Data API v3 client (OAuth refresh-token flow, no Google SDK).

Credentials are read from the environment first; the refresh token may also
live in a local token file outside the repo (see token_store_path()). Nothing
in here prints or logs secret values.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
API_BASE = "https://www.googleapis.com/youtube/v3"
UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3"

# Least privilege for the upload phase: insert/update own videos + set thumbnails.
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

REQUEST_TIMEOUT = 15
TOKEN_FILE_ENV = "YOUTUBE_TOKEN_FILE"
DEFAULT_TOKEN_FILE = Path.home() / ".soullock" / "youtube_oauth.json"


class YouTubeError(Exception):
    """Safe-to-print failure. Messages never include tokens or credentials."""


def token_store_path() -> Path:
    override = os.environ.get(TOKEN_FILE_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_TOKEN_FILE


def load_credentials() -> tuple[dict, list[str]]:
    """Return (credentials dict, missing env/file items). Values stay in memory."""
    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    token_file = token_store_path()
    if not refresh_token and token_file.is_file():
        try:
            data = json.loads(token_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                refresh_token = str(data.get("refresh_token", "")).strip()
        except (OSError, ValueError):
            refresh_token = ""
    missing = []
    if not client_id:
        missing.append("YOUTUBE_CLIENT_ID")
    if not client_secret:
        missing.append("YOUTUBE_CLIENT_SECRET")
    if not refresh_token:
        missing.append("YOUTUBE_REFRESH_TOKEN")
    return {"client_id": client_id, "client_secret": client_secret, "refresh_token": refresh_token}, missing


def refresh_access_token(creds: dict) -> tuple[str, int]:
    """Exchange the refresh token for a short-lived access token."""
    try:
        resp = requests.post(
            TOKEN_URL,
            data={
                "client_id": creds["client_id"],
                "client_secret": creds["client_secret"],
                "refresh_token": creds["refresh_token"],
                "grant_type": "refresh_token",
            },
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise YouTubeError(f"Token refresh network error: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        reason = "unknown"
        try:
            reason = str(resp.json().get("error", "unknown"))
        except ValueError:
            pass
        raise YouTubeError(f"Token refresh failed: HTTP {resp.status_code} ({reason}). Re-run tools/youtube_auth.py.")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise YouTubeError("Token endpoint returned invalid JSON.") from exc
    token = payload.get("access_token")
    if not token:
        raise YouTubeError("Token endpoint response has no access_token.")
    return token, int(payload.get("expires_in", 0) or 0)


def api_error(resp: requests.Response) -> str:
    """Sanitized API error text (status + reason/message only, never headers)."""
    detail = ""
    try:
        err = resp.json().get("error", {})
        if isinstance(err, dict):
            msg = str(err.get("message", ""))[:300]
            reasons = [str(e.get("reason", "")) for e in err.get("errors", []) if isinstance(e, dict)]
            detail = " | ".join(x for x in [msg, ",".join(r for r in reasons if r)] if x)
        else:
            detail = str(err)[:300]
    except ValueError:
        detail = ""
    return f"HTTP {resp.status_code}" + (f": {detail}" if detail else "")
