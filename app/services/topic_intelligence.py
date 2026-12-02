"""Pre-production topic validation for long videos.

This runs before a project is created.  It uses YouTube autocomplete (free), one
YouTube Data API search when a key exists, and a few Wikipedia pages as a
starting source dossier.  The result is cached and travels with the project so
the writer and the creator see the same brief.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from ..config import get_config
from .explainer_research import API, autocomplete, _seconds
from .llm import Providers, ask_json


class Strategy(BaseModel):
    audience: str = "Hindi viewers interested in explainers"
    unique_angle: str = ""
    title_promise: str = ""
    opening_hook: str = ""
    why_now: str = ""
    risks: list[str] = []
    research_questions: list[str] = []


STRATEGY_PROMPT = """You are the commissioning editor of a high-quality Hindi YouTube explainer channel.
You receive a topic plus real search suggestions, recent competing videos and a few starting reference pages.
Choose an honest, specific angle that can sustain the video length given in `length`. Never promise virality. Do not copy a competitor title.
`title_promise` is one clear viewer benefit in Hinglish (Roman letters). `opening_hook` is a 1-2 sentence Hindi hook idea.
`risks` lists factual, safety, saturation or visual risks. `research_questions` lists 4-7 claims the writer must verify before scripting.
Reply with JSON only."""


def _cache_dir() -> Path:
    folder = get_config().explainer_output_dir.resolve().parent / "topic_analysis"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


MIN_SCORE = 55  # topic ideas under this opportunity score are not offered at all


def _suggestions(topic: str, search: str = "") -> list[str]:
    """What people really type: YouTube's own autocomplete for the short search phrase (a long idea sentence gets almost no suggestions)."""
    seeds = [search.strip()] if search.strip() else [topic]
    words = re.sub(r"\s+", " ", topic).strip().split()
    if not search.strip() and len(words) > 7:
        seeds.append(" ".join(words[:7]))
    found: list[str] = []
    for seed in seeds:
        for item in [seed, *autocomplete(seed)]:
            if item and item.casefold() not in {value.casefold() for value in found}:
                found.append(item)
    return found[:20]


def _recent_videos(api_key: str, topic: str, short: bool = False) -> tuple[list[dict], str]:
    """The most viewed videos of the last year for the topic, in the format being made: Shorts (up to 3 minutes) for a Short, 4-20 minute videos for a long video."""
    if not api_key:
        return [], "YOUTUBE_API_KEY is missing, so momentum and competition have low confidence."
    after = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        search = httpx.get(f"{API}/search", timeout=30, params={
            "part": "id", "type": "video", "videoDuration": "short" if short else "medium", "order": "viewCount",
            "q": topic, "maxResults": 25, "publishedAfter": after, "regionCode": "IN", "key": api_key,
        })
        if search.status_code >= 400:
            return [], f"YouTube topic search failed ({search.status_code})."
        ids = [item.get("id", {}).get("videoId") for item in search.json().get("items", [])]
        ids = [item for item in ids if item]
        if not ids:
            return [], f"No recent {'Shorts' if short else 'long videos'} were found for this exact topic."
        response = httpx.get(f"{API}/videos", timeout=30, params={
            "part": "snippet,statistics,contentDetails", "id": ",".join(ids), "key": api_key,
        })
        if response.status_code >= 400:
            return [], f"YouTube video details failed ({response.status_code})."
    except httpx.HTTPError as exc:
        return [], f"YouTube could not be reached ({type(exc).__name__})."
    now = datetime.now(timezone.utc)
    videos: list[dict] = []
    for item in response.json().get("items", []):
        seconds = _seconds(item.get("contentDetails", {}).get("duration", ""))
        if (seconds > 180) if short else (seconds < 240):
            continue
        snippet = item.get("snippet", {})
        try:
            published_at = datetime.fromisoformat(snippet.get("publishedAt", "").replace("Z", "+00:00"))
        except ValueError:
            published_at = now - timedelta(days=365)
        days = max(1, (now - published_at).days)
        views = int(item.get("statistics", {}).get("viewCount", 0))
        videos.append({
            "id": item.get("id", ""), "title": snippet.get("title", ""), "channel": snippet.get("channelTitle", ""),
            "views": views, "published": published_at.date().isoformat(), "days": days,
            "views_per_day": round(views / days), "minutes": round(seconds / 60),
            "url": f"https://www.youtube.com/watch?v={item.get('id', '')}",
        })
    return sorted(videos, key=lambda video: video["views_per_day"], reverse=True)[:15], ""


def _sources(topic: str) -> list[dict]:
    """A small, transparent starting bibliography. It is not treated as final fact verification."""
    try:
        response = httpx.get("https://en.wikipedia.org/w/api.php", timeout=20, params={
            "action": "query", "generator": "search", "gsrsearch": topic, "gsrlimit": 5,
            "prop": "extracts|info", "exintro": 1, "explaintext": 1, "inprop": "url", "format": "json", "origin": "*",
        })
        response.raise_for_status()
    except httpx.HTTPError:
        return []
    pages = (response.json().get("query") or {}).get("pages", {})
    found = []
    for page in sorted(pages.values(), key=lambda value: value.get("index", 99)):
        title = page.get("title", "")
        if not title:
            continue
        found.append({
            "title": title, "url": page.get("fullurl") or f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
            "summary": " ".join(page.get("extract", "").split())[:500], "kind": "starting reference",
        })
    return found


def _score(suggestions: list[str], videos: list[dict], short: bool = False) -> dict:
    demand = min(100, 22 + len(suggestions) * 5)
    if videos:
        top_velocity = max(video["views_per_day"] for video in videos)
        momentum = min(100, round(18 * math.log10(max(10, top_velocity / (4 if short else 1)))))  # Shorts get far more views a day, so their scale is shifted
        strong = sum(video["views_per_day"] >= (5000 if short else 1000) for video in videos)
        competition = min(100, 20 + strong * 10 + min(30, len(videos) * 2))
        recent = sum(video["days"] <= 90 for video in videos)
        freshness = min(100, 30 + recent * 12)
    else:
        momentum, competition, freshness = 25, 20, 25
    opportunity = max(0, min(100, round(demand * 0.32 + momentum * 0.30 + freshness * 0.20 + (100 - competition) * 0.18)))
    return {"demand": demand, "momentum": momentum, "freshness": freshness, "competition": competition, "opportunity": opportunity}


def verdict_for(opportunity: int) -> str:
    return "strong" if opportunity >= 70 else "promising" if opportunity >= MIN_SCORE else "needs_a_better_angle"


def quick_score(topic: str, short: bool = False, search: str = "") -> dict:
    """Only the numbers (autocomplete and one YouTube search, no writing model): used to rank topic ideas before they are offered."""
    config = get_config()
    phrase = search.strip() or topic
    videos, error = _recent_videos(config.youtube_api_key, phrase, short)
    scores = _score(_suggestions(topic, search), videos, short)
    return {"scores": scores, "verdict": verdict_for(scores["opportunity"]), "data_warning": error}


def analyze(topic: str, short: bool = False, search: str = "") -> dict:
    config = get_config()
    topic = re.sub(r"\s+", " ", topic).strip()
    suggestions = _suggestions(topic, search)
    videos, error = _recent_videos(config.youtube_api_key, search.strip() or topic, short)
    sources = _sources(search.strip() or topic)
    scores = _score(suggestions, videos, short)
    analytics_path = config.explainer_output_dir.resolve().parent / "youtube_analytics.json"
    try:
        channel_learnings = json.loads(analytics_path.read_text(encoding="utf-8")).get("learning", []) if analytics_path.is_file() else []
    except (ValueError, OSError):
        channel_learnings = []
    evidence = {
        "topic": topic, "suggestions": suggestions, "videos": videos[:10], "sources": sources,
        "scores": scores, "data_warning": error, "channel_learnings": channel_learnings[:6],
        "format": "short" if short else "long", "length": "a 45 to 90 second vertical YouTube Short" if short else "a 6 to 10 minute long video", "search": search.strip(),
    }
    providers = Providers("", "", "" if config.groq_api_key else config.gemini_api_key, config.gemini_text_model, config.groq_api_key, config.groq_model)
    try:
        strategy = Strategy.model_validate_json(ask_json(providers, STRATEGY_PROMPT, json.dumps(evidence, ensure_ascii=False), Strategy.model_json_schema())).model_dump()
    except Exception as exc:
        strategy = Strategy(
            unique_angle=f"Explain {topic} through one clear mystery, its evidence and its human consequence.",
            title_promise=topic[:90], opening_hook=f"Is topic ki sabse hairan karne wali baat kya hai: {topic}?",
            risks=[f"Editorial strategy model was unavailable: {str(exc)[:100]}"],
            research_questions=[f"What is the strongest reliable evidence about {topic}?", "Which popular claim is misleading?", "What changed over time?", "What should the viewer remember?"],
        ).model_dump()
    created = datetime.now(timezone.utc).isoformat()
    token = hashlib.sha1(f"{topic}\n{created}".encode()).hexdigest()[:16]
    verdict = verdict_for(scores["opportunity"])
    result = {"id": token, "created_at": created, "verdict": verdict, **evidence, "strategy": strategy}
    (_cache_dir() / f"{token}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def load(token: str, topic: str = "") -> dict | None:
    if not re.fullmatch(r"[a-f0-9]{16}", token or ""):
        return None
    path = _cache_dir() / f"{token}.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if topic and data.get("topic", "").casefold() != re.sub(r"\s+", " ", topic).strip().casefold():
        return None
    return data


def writer_brief(data: dict) -> str:
    strategy = data.get("strategy", {})
    questions = "\n".join(f"- {item}" for item in strategy.get("research_questions", []))
    sources = "\n".join(f"- {item['title']}: {item.get('summary', '')[:240]}" for item in data.get("sources", [])[:5])
    learnings = "\n".join(f"- {item.get('title', '')}: {item.get('text', '')}" for item in data.get("channel_learnings", [])[:6])
    return (
        f"\n\nCOMMISSIONING BRIEF (use this angle; verify uncertain claims):\n"
        f"Audience: {strategy.get('audience', '')}\nUnique angle: {strategy.get('unique_angle', '')}\n"
        f"Viewer promise: {strategy.get('title_promise', '')}\nOpening idea: {strategy.get('opening_hook', '')}\n"
        f"Questions the script must answer:\n{questions}\nWhat this channel's own analytics taught us:\n{learnings or '- No channel baseline yet.'}\n"
        f"Starting references (leads, not permission to invent facts):\n{sources}"
    )
