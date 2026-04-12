"""One-time OAuth setup for Google Drive backup uploads.

Run this once on the machine where the backup daemon lives. It opens a
browser, lets you log into the Google account whose Drive quota should
hold the backups, and prints the refresh token you paste into .env.

Usage:
    python -m backend.scripts.gdrive_auth path/to/client_secret.json

The client_secret.json is downloaded from GCP → APIs & Services →
Credentials → OAuth client ID (type: "Desktop app").

After running, add to backend/.env:
    GDRIVE_OAUTH_CLIENT_ID=<client_id from the JSON>
    GDRIVE_OAUTH_CLIENT_SECRET=<client_secret from the JSON>
    GDRIVE_OAUTH_REFRESH_TOKEN=<refresh token printed by this script>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -m backend.scripts.gdrive_auth <path-to-client_secret.json>")
        return 1

    client_json = Path(sys.argv[1])
    if not client_json.exists():
        print(f"File not found: {client_json}")
        return 1

    from google_auth_oauthlib.flow import InstalledAppFlow

    print("Opening a browser for Google sign-in…")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_json), SCOPES)
    # run_local_server spins up a tiny HTTP server on localhost that Google
    # redirects to — the user just clicks "Allow" in the browser.
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")

    if not creds.refresh_token:
        print("No refresh token returned. Re-run with a fresh consent (delete any prior auth at https://myaccount.google.com/permissions).")
        return 2

    raw = json.loads(client_json.read_text())
    inner = raw.get("installed") or raw.get("web") or {}
    client_id = inner.get("client_id", "")
    client_secret = inner.get("client_secret", "")

    print("\n── Paste these into backend/.env ──")
    print(f"GDRIVE_OAUTH_CLIENT_ID={client_id}")
    print(f"GDRIVE_OAUTH_CLIENT_SECRET={client_secret}")
    print(f"GDRIVE_OAUTH_REFRESH_TOKEN={creds.refresh_token}")
    print("───────────────────────────────────\n")
    print("Then remove GDRIVE_SERVICE_ACCOUNT_JSON from .env (not needed with OAuth).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
