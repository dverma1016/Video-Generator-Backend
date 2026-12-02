"""Research for a video's YouTube package: what people really type into YouTube (autocomplete) and which videos on the topic already do well.

Both parts are best effort: without a YouTube key, or when its daily quota is used up, the package is still written from the autocomplete ideas alone."""
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx

SUGGEST_URL = "https://suggestqueries.google.com/complete/search"
API = "https://www.googleapis.com/youtube/v3"
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
MIN_SECONDS = 240  # the videos made here are long-form, so long-form videos are the ones to learn from


def autocomplete(query: str) -> list[str]:
    """What YouTube itself suggests when someone starts typing this (free, no quota)."""
    language = "hi" if DEVANAGARI.search(query) else "en"
    try:
        response = httpx.get(SUGGEST_URL, params={"client": "firefox", "ds": "yt", "q": query, "hl": language}, timeout=15)
        return [item for item in json.loads(response.content.decode("utf-8", "replace"))[1] if isinstance(item, str)][:10]
    except (httpx.HTTPError, ValueError, IndexError):
        return []


def seeds_for(script: dict, topic: str) -> list[str]:
    """The phrases to research: the video's titles and the plain topic."""
    first_sentence = re.split(r"[.?!।]", topic)[0].strip()
    seeds = [script.get("title", ""), script.get("title_hindi", ""), first_sentence]
    return [seed for index, seed in enumerate(seeds) if seed and seed not in seeds[:index]]


def keyword_ideas(seeds: list[str], limit: int = 30) -> list[str]:
    ideas: list[str] = []
    for seed in seeds:
        for suggestion in [seed, *autocomplete(seed)]:
            if suggestion.lower() not in (idea.lower() for idea in ideas):
                ideas.append(suggestion)
    return ideas[:limit]


def _seconds(iso: str) -> int:
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not match:
        return 0
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def competing_videos(api_key: str, queries: list[str], months: int = 24, per_query: int = 25, keep: int = 12) -> list[dict]:
    """The most-viewed long videos on these searches (each search costs 100 units of the free daily YouTube quota)."""
    after = (datetime.now(timezone.utc) - timedelta(days=30 * months)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: list[str] = []
    for query in queries[:2]:
        response = httpx.get(f"{API}/search", timeout=30, params={
            "part": "id", "type": "video", "videoDuration": "medium", "order": "viewCount", "q": query, "maxResults": per_query,
            "publishedAfter": after, "regionCode": "IN", "key": api_key,
        })
        if response.status_code >= 400:
            raise RuntimeError(f"YouTube search failed ({response.status_code}): {response.text[:160]}")
        ids += [item["id"]["videoId"] for item in response.json().get("items", []) if item.get("id", {}).get("videoId")]
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    response = httpx.get(f"{API}/videos", timeout=30, params={"part": "snippet,statistics,contentDetails", "id": ",".join(ids[:50]), "key": api_key})
    if response.status_code >= 400:
        raise RuntimeError(f"YouTube request failed ({response.status_code}): {response.text[:160]}")
    videos = []
    for item in response.json().get("items", []):
        seconds = _seconds(item.get("contentDetails", {}).get("duration", ""))
        if seconds < MIN_SECONDS:
            continue
        snippet = item.get("snippet", {})
        videos.append({
            "id": item["id"], "title": snippet.get("title", ""), "channel": snippet.get("channelTitle", ""), "views": int(item.get("statistics", {}).get("viewCount", 0)),
            "published": snippet.get("publishedAt", "")[:10], "minutes": round(seconds / 60), "tags": snippet.get("tags", [])[:25], "url": f"https://www.youtube.com/watch?v={item['id']}",
        })
    return sorted(videos, key=lambda video: video["views"], reverse=True)[:keep]


def research(api_key: str, script: dict, topic: str) -> dict:
    """{'seeds', 'suggestions', 'videos', 'common_tags', 'error'}: whatever could be found."""
    seeds = seeds_for(script, topic)
    result: dict = {"seeds": seeds, "suggestions": keyword_ideas(seeds), "videos": [], "common_tags": [], "error": ""}
    if not api_key:
        result["error"] = "No YOUTUBE_API_KEY, so only YouTube's search suggestions were used."
        return result
    try:
        result["videos"] = competing_videos(api_key, seeds)
    except (RuntimeError, httpx.HTTPError) as exc:
        result["error"] = f"Competing videos could not be read ({str(exc)[:120]}); the suggestions were still used."
        return result
    counts = Counter(tag.lower() for video in result["videos"] for tag in video["tags"])
    result["common_tags"] = [tag for tag, _ in counts.most_common(25)]
    return result


def brief(data: dict) -> str:
    """The research as a short text for the model that writes the package."""
    lines = ["WHAT PEOPLE SEARCH FOR ON YOUTUBE (autocomplete):", ", ".join(data["suggestions"]) or "none found"]
    if data["videos"]:
        lines += ["", "MOST-VIEWED LONG VIDEOS ON THIS TOPIC (title | views | minutes):"]
        lines += [f"- {video['title']} | {video['views']:,} | {video['minutes']} min" for video in data["videos"][:10]]
        lines += ["", "TAGS THESE VIDEOS SHARE:", ", ".join(data["common_tags"][:20]) or "none"]
    else:
        lines += ["", "No competing videos could be read: rely on the search phrases and general YouTube practice."]
    return "\n".join(lines)
