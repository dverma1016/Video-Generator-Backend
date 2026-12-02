"""Uploads a finished video to the user's own YouTube channel (YouTube Data API v3, resumable upload, OAuth refresh token).

Needs YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET and YOUTUBE_REFRESH_TOKEN in backend/.env (made once by backend/scripts/youtube_auth.py)."""
import threading
import time
from pathlib import Path

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
CATEGORIES = {"Education": "27", "Entertainment": "24", "Science & Technology": "28", "People & Blogs": "22", "Film & Animation": "1"}


class YouTubeNotConnected(RuntimeError):
    pass


DEFAULT_CHANNEL = "bink"  # the channel connected so far (Bink appears in its videos); "binkai" is the second one (no Bink)
CHANNELS = ("bink", "binkai")


def credentials(config, channel: str = DEFAULT_CHANNEL) -> tuple[str, str, str]:
    """(client id, client secret, refresh token) of a channel. Bink AI reuses the main OAuth client when it has none of its own."""
    if channel == "binkai":
        return (config.binkai_youtube_client_id or config.youtube_client_id, config.binkai_youtube_client_secret or config.youtube_client_secret, config.binkai_youtube_refresh_token)
    if channel == DEFAULT_CHANNEL:
        return config.youtube_client_id, config.youtube_client_secret, config.youtube_refresh_token
    raise ValueError(f"Unknown channel: {channel}")


def configured(config, channel: str = DEFAULT_CHANNEL) -> bool:
    return all(credentials(config, channel))


def access_token(config, channel: str = DEFAULT_CHANNEL) -> str:
    if not configured(config, channel):
        script = "backend/scripts/youtube_auth.py" + ("" if channel == DEFAULT_CHANNEL else f" --channel {channel}")
        raise YouTubeNotConnected(f"YouTube ({channel}) is not connected. Run {script} once (see README) and restart the backend.")
    client_id, secret, refresh = credentials(config, channel)
    response = httpx.post(TOKEN_URL, data={
        "client_id": client_id, "client_secret": secret,
        "refresh_token": refresh, "grant_type": "refresh_token",
    }, timeout=30)
    if response.status_code >= 400:
        raise YouTubeNotConnected(f"Google refused the login for {channel} ({response.status_code}): {response.text[:200]}. Run backend/scripts/youtube_auth.py again.")
    return response.json()["access_token"]


_accounts: dict[tuple[str, str], tuple[float, dict]] = {}


def account(config, channel: str = DEFAULT_CHANNEL) -> dict:
    """Which YouTube channel a login really uploads to, and whether the login still works: {"ok": bool | None, "expired": bool, "name": str, "problem": str}.
    ok is None when it could not be checked (no internet); the answer is kept for 10 minutes."""
    import time
    if not configured(config, channel):
        return {"ok": False, "expired": False, "name": "", "problem": "not connected"}
    refresh = credentials(config, channel)[2]
    cached = _accounts.get((channel, refresh))
    if cached and time.monotonic() - cached[0] < 600:
        return cached[1]
    client_id, secret, _ = credentials(config, channel)
    try:
        response = httpx.post(TOKEN_URL, data={"client_id": client_id, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"}, timeout=20)
        if response.status_code >= 400:
            expired = "invalid_grant" in response.text
            result = {"ok": False, "expired": expired, "name": "", "problem": "the login has expired or was revoked" if expired else f"Google refused the login ({response.status_code})"}
        else:
            mine = httpx.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                             headers={"Authorization": f"Bearer {response.json()['access_token']}"}, timeout=20)
            items = mine.json().get("items", []) if mine.status_code == 200 else []
            result = {"ok": True, "expired": False, "name": items[0]["snippet"]["title"] if items else "", "problem": ""}
    except (httpx.HTTPError, ValueError, KeyError):
        return {"ok": None, "expired": False, "name": "", "problem": "could not be checked right now"}
    _accounts[(channel, refresh)] = (time.monotonic(), result)
    return result


def clean_tags(tags: list[str], limit: int = 450) -> list[str]:
    out, used = [], 0
    for tag in tags:
        tag = tag.strip().lstrip("#")
        if tag and used + len(tag) + 1 <= limit:
            out.append(tag)
            used += len(tag) + 1
    return out


CHUNK = 16 * 1024 * 1024  # YouTube wants a multiple of 256 KiB; the progress moves after every chunk
_progress: dict[str, dict] = {}
_progress_lock = threading.Lock()


def progress(key: str) -> dict:
    """How far an upload is: {"state": "none" | "uploading" | "done" | "failed", "sent", "total", "percent", "speed", "eta"} (bytes, bytes/second, seconds)."""
    with _progress_lock:
        item = dict(_progress.get(key) or {})
    if not item:
        return {"state": "none", "sent": 0, "total": 0, "percent": 0.0, "speed": 0.0, "eta": None}
    elapsed = max(0.001, time.monotonic() - item["started"])
    speed = item["sent"] / elapsed if item["state"] == "uploading" else 0.0
    eta = round((item["total"] - item["sent"]) / speed) if speed > 0 and item["state"] == "uploading" else None
    return {"state": item["state"], "sent": item["sent"], "total": item["total"], "percent": round(100 * item["sent"] / max(1, item["total"]), 1), "speed": round(speed), "eta": eta}


def _track(key: str, **changes) -> None:
    if not key:
        return
    with _progress_lock:
        _progress.setdefault(key, {"state": "uploading", "sent": 0, "total": 0, "started": time.monotonic()}).update(changes)


def _send(url: str, video: Path, size: int, key: str) -> dict:
    """Sends the file in chunks (YouTube's resumable upload), so the progress is known; a chunk that fails is asked about and sent again from where YouTube stopped."""
    sent, failures = 0, 0
    with video.open("rb") as handle:
        while sent < size:
            handle.seek(sent)
            data = handle.read(min(CHUNK, size - sent))
            last = sent + len(data) - 1
            try:
                response = httpx.put(url, content=data, timeout=httpx.Timeout(30, read=600, write=600),
                                     headers={"Content-Type": "video/mp4", "Content-Length": str(len(data)), "Content-Range": f"bytes {sent}-{last}/{size}"})
            except httpx.HTTPError:
                response = None
            if response is not None and response.status_code in (200, 201):
                _track(key, sent=size)
                return response.json()
            if response is not None and response.status_code == 308:
                held = response.headers.get("Range", "")  # "bytes=0-16777215": what YouTube has kept
                sent = int(held.rsplit("-", 1)[1]) + 1 if "-" in held else 0
                failures = 0
                _track(key, sent=sent)
                continue
            failures += 1  # a network error or a 5xx: ask where YouTube is, then go on from there
            if failures > 6 or (response is not None and response.status_code < 500):
                raise RuntimeError(f"The upload failed ({response.status_code if response is not None else 'no connection'}): {response.text[:300] if response is not None else 'the internet connection was lost'}")
            time.sleep(min(30, 3 * failures))
            try:
                ask = httpx.put(url, headers={"Content-Length": "0", "Content-Range": f"bytes */{size}"}, timeout=60)
            except httpx.HTTPError:
                continue
            if ask.status_code in (200, 201):
                _track(key, sent=size)
                return ask.json()
            held = ask.headers.get("Range", "")
            sent = int(held.rsplit("-", 1)[1]) + 1 if "-" in held else 0
            _track(key, sent=sent)
    raise RuntimeError("The upload ended without YouTube confirming the video")


def upload(config, video: Path, title: str, description: str, tags: list[str], *, category: str = "Education",
           privacy: str | None = None, thumbnail: Path | None = None, publish_at: str | None = None, synthetic: bool = True, language: str = "hi", channel: str = DEFAULT_CHANNEL,
           progress_key: str = "") -> dict:
    """Returns {"id", "url", "privacy", "note"}. `publish_at` (ISO time) keeps the video private until then. `progress_key`: where progress() reports how far the upload is."""
    if progress_key:
        with _progress_lock:
            _progress[progress_key] = {"state": "uploading", "sent": 0, "total": video.stat().st_size, "started": time.monotonic()}
    try:
        return _upload(config, video, title, description, tags, category=category, privacy=privacy, thumbnail=thumbnail, publish_at=publish_at, synthetic=synthetic, language=language, channel=channel, progress_key=progress_key)
    except BaseException:
        _track(progress_key, state="failed")
        raise


def _upload(config, video: Path, title: str, description: str, tags: list[str], *, category: str, privacy: str | None, thumbnail: Path | None, publish_at: str | None,
            synthetic: bool, language: str, channel: str, progress_key: str) -> dict:
    token = access_token(config, channel)
    privacy = "private" if publish_at else (privacy or config.youtube_privacy)
    body: dict = {
        "snippet": {"title": title[:100], "description": description[:4900], "tags": clean_tags(tags),
                    "categoryId": CATEGORIES.get(category, "27"), "defaultLanguage": language, "defaultAudioLanguage": language},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": synthetic}  # AI-made pictures or voice: true; a real recording: false,
    }
    if publish_at:
        body["status"]["publishAt"] = publish_at
    headers = {"Authorization": f"Bearer {token}"}
    size = video.stat().st_size
    start = httpx.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=body, timeout=60,
                       headers={**headers, "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"})
    if start.status_code >= 400:
        raise RuntimeError(f"YouTube did not accept the upload ({start.status_code}): {start.text[:300]}")
    video_id = _send(start.headers["Location"], video, size, progress_key)["id"]
    note = ""
    if thumbnail and thumbnail.is_file():
        thumb = httpx.post(THUMB_URL, params={"videoId": video_id}, content=thumbnail.read_bytes(), timeout=120,
                           headers={**headers, "Content-Type": "image/jpeg"})
        if thumb.status_code >= 400:  # a new channel must be phone-verified before custom thumbnails work
            note = f"The video is up but the thumbnail was not set ({thumb.status_code}): verify your channel in YouTube Studio, then set it by hand."
    _track(progress_key, state="done", sent=size)
    return {"id": video_id, "url": f"https://www.youtube.com/watch?v={video_id}", "privacy": privacy, "note": note}
