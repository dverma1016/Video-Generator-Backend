"""YouTube channel analytics and locally stored Studio-only metrics.

The Analytics API exposes watch behaviour, traffic and retention, but not every
metric visible in YouTube Studio (notably impressions/CTR). Those fields can be
entered once in this dashboard and are stored next to the local video projects.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from . import channels, youtube_upload

ANALYTICS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
YOUTUBE_URL = "https://www.googleapis.com/youtube/v3"
REQUIRED_SCOPES = {
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
}
CACHE_HOURS = 4


def _root(config) -> Path:
    root = config.explainer_output_dir.resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    return root


def _cache(config, channel: str = youtube_upload.DEFAULT_CHANNEL) -> Path:
    # the first channel keeps its old file name, so its stored data still counts
    return _root(config) / ("youtube_analytics.json" if channel == youtube_upload.DEFAULT_CHANNEL else f"youtube_analytics_{channel}.json")


def _manual_file(config) -> Path:
    return _root(config) / "youtube_studio_metrics.json"


def read_manual(config) -> dict:
    path = _manual_file(config)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def save_manual(config, video_id: str, values: dict) -> dict:
    if not video_id or len(video_id) > 40:
        raise ValueError("Invalid YouTube video id")
    saved = read_manual(config)
    current = dict(saved.get(video_id, {}))
    for key in ("impressions", "ctr", "retention_30s", "notes"):
        if key in values and values[key] is not None:
            current[key] = values[key]
    current["updated_at"] = datetime.now(timezone.utc).isoformat()
    saved[video_id] = current
    _manual_file(config).write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    return current


def _uploaded(config) -> list[dict]:
    """Videos uploaded by any of the three workspaces, newest first."""
    found: dict[str, dict] = {}

    def add(data: dict, kind: str, project_id: str, title: str = "") -> None:
        video_id = data.get("id", "") if isinstance(data, dict) else ""
        if video_id:
            found[video_id] = {"id": video_id, "url": data.get("url", f"https://www.youtube.com/watch?v={video_id}"), "kind": kind, "project_id": project_id, "title": title}

    short_root = Path(config.output_root)
    if short_root.is_dir():
        for marker in short_root.glob("*/youtube_upload.json"):
            try:
                add(json.loads(marker.read_text(encoding="utf-8")), "short", marker.parent.name)
            except (ValueError, OSError):
                pass
    long_root = Path(config.explainer_output_dir)
    if long_root.is_dir():
        for state_file in long_root.glob("*/state.json"):
            try:
                state = json.loads(state_file.read_text(encoding="utf-8"))
                if channels.channel_of(state) == channels.DEFAULT_CHANNEL:  # the Bink AI channel is read from YouTube itself
                    add(state.get("youtube", {}), "long", state_file.parent.name, state.get("title", ""))
            except (ValueError, OSError):
                pass
    clips_root = Path(config.clips_output_dir)
    if clips_root.is_dir():
        for state_file in clips_root.glob("*/state.json"):
            try:
                state = json.loads(state_file.read_text(encoding="utf-8"))
                for moment_id, upload in state.get("uploads", {}).items():
                    add(upload, "clip", f"{state_file.parent.name}:{moment_id}", state.get("title", ""))
            except (ValueError, OSError):
                pass
    return list(reversed(list(found.values())))


def _channel_uploads(token: str, limit: int = 10) -> list[dict]:
    """Newest videos of the connected channel, read from YouTube itself (for a channel whose videos are not all made in this studio)."""
    channel = _get(f"{YOUTUBE_URL}/channels", token, {"part": "contentDetails", "mine": "true"}).get("items", [{}])[0]
    playlist = channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", "")
    if not playlist:
        return []
    items = _get(f"{YOUTUBE_URL}/playlistItems", token, {"part": "contentDetails,snippet", "playlistId": playlist, "maxResults": limit}).get("items", [])
    return [{"id": item["contentDetails"]["videoId"], "url": f"https://www.youtube.com/watch?v={item['contentDetails']['videoId']}", "kind": "channel", "project_id": "", "title": item.get("snippet", {}).get("title", "")} for item in items]


ACTIVATION = re.compile(r"https://console\.developers\.google\.com/apis/api/[\w.\-]+/overview\?project=\d+")
API_NAMES = {"youtubeanalytics.googleapis.com": "YouTube Analytics API", "youtube.googleapis.com": "YouTube Data API v3"}


def friendly_error(status: int, detail: str, body: str = "") -> str:
    """What a failed Google request means, in plain words and with the one thing to do (the API that is switched off is named and its enable link is given)."""
    if status == 403 and ("has not been used" in detail or "is disabled" in detail or "SERVICE_DISABLED" in body):
        link = ACTIVATION.search(detail) or ACTIVATION.search(body)
        service = next((name for host, name in API_NAMES.items() if host in (link.group(0) if link else "") or host in body), "YouTube Analytics API")
        return (f"{service} is switched off in your Google Cloud project, so Google refuses the request (403). It is a one-time setting, not a bug: open "
                f"{link.group(0) if link else 'Google Cloud Console > APIs & Services > Library'}, press ENABLE, wait 2 to 5 minutes, then press Retry.")
    if status in (401, 403) and ("insufficient" in detail.lower() or "scope" in detail.lower()):
        return "The YouTube login does not have the Analytics permission yet. Run backend/.venv/Scripts/python backend/scripts/youtube_auth.py once more, allow every permission, restart the backend, then press Retry."
    return f"YouTube analytics request failed ({status}): {detail}"


def _get(url: str, token: str, params: dict) -> dict:
    response = httpx.get(url, params=params, headers={"Authorization": f"Bearer {token}"}, timeout=45)
    if response.status_code >= 400:
        detail = response.json().get("error", {}).get("message", response.text[:180]) if response.headers.get("content-type", "").startswith("application/json") else response.text[:180]
        raise RuntimeError(friendly_error(response.status_code, detail, response.text))
    return response.json()


def _rows(data: dict) -> list[dict]:
    names = [item.get("name", "") for item in data.get("columnHeaders", [])]
    return [dict(zip(names, row)) for row in data.get("rows", [])]


def _report(token: str, start: date, end: date, metrics: str, dimensions: str = "", filters: str = "", sort: str = "", max_results: int = 0) -> list[dict]:
    params = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(), "metrics": metrics}
    if dimensions:
        params["dimensions"] = dimensions
    if filters:
        params["filters"] = filters
    if sort:
        params["sort"] = sort
    if max_results:
        params["maxResults"] = max_results
    return _rows(_get(ANALYTICS_URL, token, params))


def _weighted(rows: list[dict], key: str) -> float:
    views = sum(float(row.get("views", 0)) for row in rows)
    return round(sum(float(row.get(key, 0)) * float(row.get("views", 0)) for row in rows) / views, 1) if views else 0.0


def _window(rows: list[dict], days: int) -> dict:
    subset = rows[-days:]
    return {
        "views": int(sum(float(row.get("views", 0)) for row in subset)),
        "watch_hours": round(sum(float(row.get("estimatedMinutesWatched", 0)) for row in subset) / 60, 1),
        "average_view_duration": round(_weighted(subset, "averageViewDuration")),
        "average_percentage_viewed": _weighted(subset, "averageViewPercentage"),
        "subscribers": int(sum(float(row.get("subscribersGained", 0)) - float(row.get("subscribersLost", 0)) for row in subset)),
        "likes": int(sum(float(row.get("likes", 0)) for row in subset)),
        "comments": int(sum(float(row.get("comments", 0)) for row in subset)),
        "shares": int(sum(float(row.get("shares", 0)) for row in subset)),
    }


def _retention(token: str, video_id: str, start: date, end: date) -> list[dict]:
    try:
        rows = _report(token, start, end, "audienceWatchRatio,relativeRetentionPerformance", "elapsedVideoTimeRatio", f"video=={video_id}", "elapsedVideoTimeRatio")
    except RuntimeError:
        return []
    return [{"position": round(float(row.get("elapsedVideoTimeRatio", 0)) * 100), "watch_ratio": round(float(row.get("audienceWatchRatio", 0)) * 100, 1), "relative": round(float(row.get("relativeRetentionPerformance", 0)) * 100, 1)} for row in rows]


def _seconds(iso: str) -> int:
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    return int(match.group(1) or 0) * 3600 + int(match.group(2) or 0) * 60 + int(match.group(3) or 0) if match else 0


def reach_notes(videos: list[dict], today: date | None = None) -> list[dict]:
    """Plain-words findings about packaging and reach from the channel's own videos (the sample is small: it says so). Impressions and CTR are not in the API, so they come from the Studio numbers typed in by hand."""
    today = today or date.today()
    notes: list[dict] = []
    seen = [item for item in videos if item.get("published")]
    silent = [item for item in seen if item.get("views", 0) == 0 and (today - date.fromisoformat(item["published"])).days >= 2 and item.get("privacy", "public") == "public"]
    if silent:
        notes.append({"tone": "warn", "title": f"{len(silent)} public video(s) got zero views",
                      "text": "YouTube showed them to almost nobody, which usually means the title and thumbnail failed to earn the first clicks: " + "; ".join(item["title"][:40] for item in silent[:4]) + ". Type each one's Impressions and CTR from YouTube Studio so the real cause can be told."})
    with_data = [item for item in seen if item.get("avg_percentage") is not None and item.get("views", 0) >= 3]
    long_videos = [item for item in with_data if item.get("duration", 0) > 70]
    if long_videos:
        average = sum(item["avg_percentage"] for item in long_videos) / len(long_videos)
        watched = sum(item.get("avg_duration", 0) for item in long_videos) / len(long_videos)
        notes.append({"tone": "warn" if average < 30 else "info", "title": "Long videos are left early",
                      "text": f"The long videos keep {average:.0f}% of the video on average (about {watched:.0f} seconds watched). Most people leave in the first minute: the first 30 seconds must show the payoff, not the setup."})
    if len(with_data) >= 3:
        best = max(with_data, key=lambda item: item.get("views", 0))
        rest = sorted(item.get("views", 0) for item in with_data if item is not best)
        median = rest[len(rest) // 2] if rest else 0
        if best["views"] >= 3 * max(median, 1):
            notes.append({"tone": "info", "title": "One video clearly beat the others", "text": f"\"{best['title'][:60]}\" has {best['views']} views, the others about {median} (middle value). Copy what it did differently: its title promise, thumbnail and topic."})
    if len(videos) < 15:
        notes.append({"tone": "info", "title": "Small sample", "text": f"Only {len(videos)} videos are measured, so these are hints, not proof. Test one change at a time."})
    return notes


def _learning(windows: dict, traffic: list[dict], retention: list[dict], manual: dict) -> list[dict]:
    notes: list[dict] = []
    avg = windows["28d"]["average_percentage_viewed"]
    if avg >= 50:
        notes.append({"tone": "good", "title": "Strong watch depth", "text": f"Average percentage viewed is {avg:.1f}%. Preserve this structure in the next video."})
    elif avg:
        notes.append({"tone": "warn", "title": "Pacing needs attention", "text": f"Average percentage viewed is {avg:.1f}%. Tighten setup and add earlier payoffs."})
    if retention:
        early = [point for point in retention if point["position"] <= 30]
        if early:
            lowest = min(early, key=lambda point: point["watch_ratio"])
            if lowest["watch_ratio"] < 55:
                notes.append({"tone": "warn", "title": "Early retention drop", "text": f"Only {lowest['watch_ratio']:.1f}% remains near {lowest['position']}% of the video. Rework the opening promise and context."})
    if traffic:
        top = max(traffic, key=lambda row: row.get("views", 0))
        notes.append({"tone": "info", "title": "Main discovery source", "text": f"{top.get('insightTrafficSourceType', 'Unknown')} brings the most measured views. Package future videos for that surface."})
    ctr = float(manual.get("ctr", 0) or 0)
    if ctr and ctr < 4:
        notes.append({"tone": "warn", "title": "Packaging opportunity", "text": f"Studio CTR is {ctr:.1f}%. Test a clearer thumbnail promise and shorter title."})
    if not notes:
        notes.append({"tone": "info", "title": "Collecting a baseline", "text": "Publish and reconnect Analytics; useful learning notes appear when enough data is available."})
    return notes


def dashboard(config, refresh: bool = False, channel: str = youtube_upload.DEFAULT_CHANNEL) -> dict:
    if channel not in youtube_upload.CHANNELS:
        raise ValueError(f"Unknown channel: {channel}")
    cache = _cache(config, channel)
    if cache.is_file() and not refresh:
        age = datetime.now(timezone.utc) - datetime.fromtimestamp(cache.stat().st_mtime, timezone.utc)
        if age < timedelta(hours=CACHE_HOURS):
            return json.loads(cache.read_text(encoding="utf-8"))
    uploads = _uploaded(config) if channel == youtube_upload.DEFAULT_CHANNEL else []  # the videos made in this studio (the channel's other videos are added from YouTube below)
    manual = read_manual(config)
    base = {"channel_id": channel, "connected": youtube_upload.configured(config, channel), "analytics_ready": False, "needs_reconnect": False, "uploads": uploads, "manual": manual, "generated_at": datetime.now(timezone.utc).isoformat()}
    if not base["connected"]:
        script = "youtube_auth.py" + ("" if channel == youtube_upload.DEFAULT_CHANNEL else f" --channel {channel}")
        return {**base, "message": f"Connect YouTube once to load channel analytics (backend/scripts/{script}).", "windows": {}, "daily": [], "traffic": [], "search_terms": [], "videos": [], "learning": []}
    token = youtube_upload.access_token(config, channel)
    try:
        known = {item["id"] for item in uploads}
        uploads = uploads + [item for item in _channel_uploads(token, 15) if item["id"] not in known]  # every video of the channel, not only the ones this studio uploaded
    except RuntimeError:
        pass
    try:
        token_info = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": token}, timeout=20).json()
        scopes = set(str(token_info.get("scope", "")).split())
    except httpx.HTTPError:
        scopes = set()
    missing = sorted(REQUIRED_SCOPES - scopes)
    if missing:
        return {**base, "needs_reconnect": True, "missing_scopes": missing, "message": "Reconnect YouTube once with Analytics permissions.", "windows": {}, "daily": [], "traffic": [], "search_terms": [], "videos": [], "learning": []}
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=27)
    metrics = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost,likes,comments,shares"
    daily = _report(token, start, end, metrics, "day", sort="day")
    traffic = _report(token, start, end, "views,estimatedMinutesWatched", "insightTrafficSourceType", sort="-views")[:8]
    try:
        search_terms = _report(token, start, end, "views,estimatedMinutesWatched", "insightTrafficSourceDetail", "insightTrafficSourceType==YT_SEARCH", "-views", 12)
    except RuntimeError:
        search_terms = []
    channel = _get(f"{YOUTUBE_URL}/channels", token, {"part": "snippet,statistics", "mine": "true"}).get("items", [{}])[0]
    ids = [item["id"] for item in uploads[:15]]
    video_rows = _get(f"{YOUTUBE_URL}/videos", token, {"part": "snippet,statistics,contentDetails,status", "id": ",".join(ids)}).get("items", []) if ids else []
    by_id = {item["id"]: item for item in video_rows}
    try:  # what viewers did in each video (the last year): share of the video watched, seconds watched, new subscribers
        behaviour = {row["video"]: row for row in _report(token, end - timedelta(days=364), end, "views,averageViewPercentage,averageViewDuration,estimatedMinutesWatched,subscribersGained", "video", sort="-views", max_results=200)}
    except RuntimeError:
        behaviour = {}
    videos = []
    for upload in uploads[:15]:
        item = by_id.get(upload["id"], {})
        snippet, stats, seen = item.get("snippet", {}), item.get("statistics", {}), behaviour.get(upload["id"], {})
        seconds = _seconds(item.get("contentDetails", {}).get("duration", ""))
        videos.append({**upload, "title": snippet.get("title") or upload.get("title") or upload["id"], "published": snippet.get("publishedAt", "")[:10], "views": int(stats.get("viewCount", 0)), "likes": int(stats.get("likeCount", 0)),
                       "comments": int(stats.get("commentCount", 0)), "manual": manual.get(upload["id"], {}), "duration": seconds, "format": "short" if 0 < seconds <= 70 else "long", "privacy": item.get("status", {}).get("privacyStatus", "public"),
                       "avg_percentage": round(float(seen["averageViewPercentage"]), 1) if "averageViewPercentage" in seen else None, "avg_duration": round(float(seen.get("averageViewDuration", 0))), "subscribers": int(seen.get("subscribersGained", 0))})
    videos.sort(key=lambda item: item["published"], reverse=True)
    uploads = [{key: item[key] for key in ("id", "url", "kind", "project_id", "title")} for item in videos]
    retention = _retention(token, uploads[0]["id"], start, end) if uploads else []
    windows = {"latest": _window(daily, 1), "7d": _window(daily, 7), "28d": _window(daily, 28)}
    result = {
        **base, "analytics_ready": True, "message": "", "channel": {"title": channel.get("snippet", {}).get("title", "YouTube channel"), **channel.get("statistics", {})},
        "windows": windows, "daily": daily, "traffic": traffic, "search_terms": search_terms, "videos": videos, "retention": {"video_id": uploads[0]["id"] if uploads else "", "points": retention},
        "learning": [*reach_notes(videos), *_learning(windows, traffic, retention, manual.get(uploads[0]["id"], {}) if uploads else {})],
    }
    cache.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result
