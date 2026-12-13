"""One-time: log in to your YouTube channel and save the refresh token into backend/.env.

Usage (from the repository root): backend\\.venv\\Scripts\\python backend\\scripts\\youtube_auth.py [--channel binkai | --channel both]
--channel both logs in the two channels one after the other.
IMPORTANT: if the Google Cloud OAuth consent screen is in "Testing", Google expires the login after 7 DAYS. Set its Publishing status to "In production"
(Google Cloud Console > APIs & Services > OAuth consent screen > Publish app) once, and the login stays valid until you revoke it.
--channel binkai logs in the second channel (Bink AI) and saves BINKAI_YOUTUBE_REFRESH_TOKEN; without it, the first channel is used.
Needs YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET already in backend/.env (a Google Cloud "Desktop app" OAuth client)."""
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

ENV = Path(__file__).resolve().parent.parent / ".env"
PORT = 8765
SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)


def env_value(name: str) -> str:
    match = re.search(rf"^{name}=(.*)$", ENV.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1).strip().strip('"') if match else ""


def main() -> None:
    channel = sys.argv[sys.argv.index("--channel") + 1] if "--channel" in sys.argv[:-1] else "bink"
    if channel == "both":
        for name in ("bink", "binkai"):
            connect(name)
        return
    connect(channel)


def connect(channel: str) -> None:
    if channel not in ("bink", "binkai"):
        sys.exit("Channel must be bink, binkai or both.")
    prefix = "" if channel == "bink" else "BINKAI_"
    client_id = env_value(f"{prefix}YOUTUBE_CLIENT_ID") or env_value("YOUTUBE_CLIENT_ID")
    secret = env_value(f"{prefix}YOUTUBE_CLIENT_SECRET") or env_value("YOUTUBE_CLIENT_SECRET")
    if not client_id or not secret:
        sys.exit("Put YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in backend/.env first.")
    redirect = f"http://localhost:{PORT}"
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            query = parse_qs(urlparse(self.path).query)
            result["code"] = (query.get("code") or [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h2>Done. You can close this tab and go back to the terminal.</h2>")
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *args):
            pass

    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent"})
    print(f"Opening the browser. Choose the Google account that owns the YouTube channel '{channel}'.")
    webbrowser.open(url)
    HTTPServer(("localhost", PORT), Handler).serve_forever()
    if not result.get("code"):
        sys.exit("No code received.")
    response = httpx.post("https://oauth2.googleapis.com/token", data={
        "code": result["code"], "client_id": client_id, "client_secret": secret,
        "redirect_uri": redirect, "grant_type": "authorization_code"}, timeout=30)
    token = response.json().get("refresh_token")
    if not token:
        sys.exit(f"Google did not return a refresh token: {response.text[:300]}")
    text = ENV.read_text(encoding="utf-8")
    name = f"{prefix}YOUTUBE_REFRESH_TOKEN"
    if re.search(rf"^{name}=", text, re.MULTILINE):
        text = re.sub(rf"^{name}=.*$", lambda _: f"{name}={token}", text, flags=re.MULTILINE)
    else:
        text += "\n" + f"{name}={token}" + "\n"
    ENV.write_text(text, encoding="utf-8")
    print(f"Saved {name} in backend/.env.")
    access = httpx.post("https://oauth2.googleapis.com/token", data={"client_id": client_id, "client_secret": secret, "refresh_token": token, "grant_type": "refresh_token"}, timeout=30)
    mine = httpx.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"}, headers={"Authorization": f"Bearer {access.json().get('access_token', '')}"}, timeout=30) if access.status_code == 200 else None
    items = mine.json().get("items", []) if mine is not None and mine.status_code == 200 else []
    if items:
        print(f"Checked: this login uploads to the YouTube channel '{items[0]['snippet']['title']}'. If that is the wrong channel, run this again and pick the right one in the Google window.")
    else:
        print("Warning: the login was saved but no YouTube channel could be read with it. Is a channel created on that Google account?")
    print("Restart the backend (backend\\scripts\\start.ps1) so it uses the new login.")


if __name__ == "__main__":
    main()
