"""The most-viewed English Shorts of the last year (YouTube Data API) as a browsable list of proven story ideas.
Only videos that look animated are kept, because the studio can recreate cartoons, not real people. The list is only YouTube data
(no language model), cached for the day. Without a YouTube key, or when its quota is used up, the ideas come from the model."""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from ..config import get_config
from .formats import FORMATS, get_format
from .ideas import trending_ideas

API = "https://www.googleapis.com/youtube/v3"
QUERIES = [
    "kids moral story cartoon", "sharing is caring story animation", "family love story animation", "kindness story cartoon for kids",
    "sad heartfelt animated story", "funny animal cartoon story", "animal rescue story animation",
]
KEEP = 60  # videos kept per day; the page shows them 20 at a time as it is scrolled
MAX_PER_CHANNEL = 3
NOT_STORY = re.compile(r"rhyme|nursery|lullaby|phonics|song|hindi|urdu|compilation|asmr|unboxing|roblox|minecraft|gta|toy story|poppy|disney|pixar|marvel|spider|kpop|k-pop|mario|huggy|brainrot", re.I)
REAL_PEOPLE = re.compile(r"prank|challenge|vlog|reaction|react|pregnan|couple|wedding|girlfriend|boyfriend|husband|hubby|wife|real life|irl|gym|mukbang|tiktok|dance|haul|vs real|live action|my baby|my son|my daughter|my mom|my dad", re.I)

ANIMATED = re.compile(r"animat|cartoon|toon|3d|2d|anime|kids story|story for kids|moral story|bedtime", re.I)


def animation_signal(item: dict, title: str) -> str:
    """Why this looks like a cartoon, from YouTube's own data ('' if nothing says so). Real-people videos rarely carry any of these signs."""
    snippet = item.get("snippet", {})
    text = " ".join([title, snippet.get("channelTitle", ""), " ".join(snippet.get("tags", [])), snippet.get("description", "")[:300]])
    if ANIMATED.search(text):
        return "cartoon or animation in its title, tags or channel"
    if snippet.get("categoryId") == "1":
        return "Film & Animation category"
    if item.get("status", {}).get("madeForKids"):
        return "made for kids"
    return ""


def _seconds(iso: str) -> int:
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not match:
        return 0
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def plain_title(title: str) -> str:
    return re.sub(r"#\w+|[^\w\s'!?,.&-]", "", title).strip(" -|") or title


def guess_genre(title: str) -> str:
    text = title.lower()
    for words, genre in ((("scary", "horror", "ghost", "haunted"), "horror"), (("funny", "prank", "comedy", "laugh"), "comedy"),
                         (("sad", "cry", "mother", "mom ", "family", "love", "heartfelt"), "emotional")):
        if any(word in text for word in words):
            return genre
    return "moral_fable"


def fetch_viral(api_key: str, months: int = 12) -> list[dict]:
    """The most-viewed English Shorts (under 3 minutes) for each search topic, with their view counts."""
    after = (datetime.now(timezone.utc) - timedelta(days=30 * months)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def search(query: str) -> list[str]:
        response = httpx.get(f"{API}/search", timeout=30, params={
            "part": "id", "type": "video", "videoDuration": "short", "order": "viewCount", "q": query, "maxResults": 50,
            "publishedAfter": after, "relevanceLanguage": "en", "regionCode": "US", "key": api_key,
        })
        if response.status_code >= 400:
            raise RuntimeError(f"YouTube search failed ({response.status_code}): {response.text[:300]}")
        return [item["id"]["videoId"] for item in response.json().get("items", []) if item.get("id", {}).get("videoId")]

    with ThreadPoolExecutor(max_workers=len(QUERIES)) as pool:
        ids = list(dict.fromkeys(video_id for found in pool.map(search, QUERIES) for video_id in found))
    videos: list[dict] = []
    for start in range(0, len(ids), 50):
        response = httpx.get(f"{API}/videos", timeout=30, params={
            "part": "snippet,statistics,contentDetails,status", "id": ",".join(ids[start:start + 50]), "key": api_key,
        })
        if response.status_code >= 400:
            raise RuntimeError(f"YouTube request failed ({response.status_code}): {response.text[:300]}")
        for item in response.json().get("items", []):
            snippet, stats = item.get("snippet", {}), item.get("statistics", {})
            title = snippet.get("title", "")
            language = (snippet.get("defaultAudioLanguage") or snippet.get("defaultLanguage") or "en").lower()
            if not language.startswith("en") or _seconds(item.get("contentDetails", {}).get("duration", "")) > 180:
                continue
            if NOT_STORY.search(title) or REAL_PEOPLE.search(title) or sum(ord(ch) > 0x2FFF for ch in title) > 2:  # rhymes, songs, fan IP, other-language titles
                continue
            signal = animation_signal(item, title)
            if not signal:
                continue
            thumbs = snippet.get("thumbnails", {})
            genre = guess_genre(title)
            videos.append({
                "id": item["id"], "title": plain_title(title), "source_title": title, "channel": snippet.get("channelTitle", ""),
                "views": int(stats.get("viewCount", 0)), "published": snippet.get("publishedAt", "")[:10],
                "thumbnail": (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", ""),
                "url": f"https://www.youtube.com/shorts/{item['id']}", "genre": genre, "genre_label": get_format(genre).label, "hook": "", "style": signal,
            })
    return videos


def pick(videos: list[dict], keep: int = KEEP) -> list[dict]:
    """The most-viewed videos, at most a few per channel so one channel cannot fill the page."""
    chosen, per_channel = [], {}
    for video in sorted(videos, key=lambda video: video["views"], reverse=True):
        if per_channel.get(video["channel"], 0) >= MAX_PER_CHANNEL:
            continue
        per_channel[video["channel"]] = per_channel.get(video["channel"], 0) + 1
        chosen.append(video)
        if len(chosen) == keep:
            break
    return chosen


def _cache_path() -> Path:
    return get_config().output_root.resolve().parent / "trending_cache.json"


def _from_model(gemini_model: str) -> list[dict]:
    config = get_config()
    items = []
    for genre in ("moral_fable", "suspense_twist", "comedy"):
        fmt = FORMATS[genre]
        for idea in trending_ideas(config.gemini_api_key, gemini_model, genre, fmt.label, fmt.description, groq_key=config.groq_api_key, groq_model=config.groq_model)[:4]:
            items.append({"id": f"{genre}-{len(items)}", "genre": genre, "genre_label": fmt.label, "title": idea["title"], "hook": idea["hook"]})
    return items


def get_trending(gemini_model: str, *, refresh: bool = False) -> dict:
    """Today's full list (cached for the day, so YouTube's quota is used once). The caller slices it for the page."""
    config = get_config()
    path = _cache_path()
    cached = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not refresh and cached.get("date") == date.today().isoformat() and cached.get("items"):
        return cached
    items: list[dict] = []
    error = ""
    if config.youtube_api_key:
        try:
            items = pick(fetch_viral(config.youtube_api_key))
        except (RuntimeError, httpx.HTTPError) as exc:
            error = str(exc)
    if not items and cached.get("source") == "youtube" and cached.get("items"):
        return {**cached, "error": error}  # YouTube could not answer now: yesterday's real list beats guesses
    source = "youtube" if items else "model"
    if not items:
        items = _from_model(gemini_model)
    result = {"date": date.today().isoformat(), "source": source, "error": error, "over_100m": sum(1 for item in items if item.get("views", 0) >= 100_000_000), "items": items}
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result
