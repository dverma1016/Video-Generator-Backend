"""Free stock video from Pixabay (1080p clips for the beats that show something real: a city, a laboratory, an old book).

Needs PIXABAY_API_KEY in .env. A search that finds nothing returns None: the video then simply uses an AI picture for that beat."""
import json
import re
import subprocess
from pathlib import Path

import httpx

API_URL = "https://pixabay.com/api/videos/"
STOP = {"a", "an", "the", "of", "in", "on", "and", "with", "to", "for"}


def _on_topic(hit: dict, words: list[str]) -> bool:
    """Pixabay matches loosely (a search for 'clay tablet' also returns tablets and clay pots), so a clip is used only when its own tags contain every search word."""
    tags = " ".join(re.sub(r"[^\w\s]", " ", hit.get("tags", "")).lower().split())
    return all(word[:5] in tags for word in words)


def _ranked(hits: list[dict], seconds: float, words: list[str]) -> list[tuple[dict, dict]]:
    """Every usable clip for a beat, best first: on topic, 1080p (the 'medium' size; 'large' is usually 4K) and long enough, otherwise 720p."""
    ranked: list[tuple[int, dict, dict]] = []
    for hit in hits:
        if not _on_topic(hit, words):
            continue
        for size in ("medium", "small"):
            file = (hit.get("videos") or {}).get(size) or {}
            if not file.get("url") or file.get("height", 0) < 720:
                continue
            score = (2 if file["width"] >= 1920 else 1) * 1000 + (500 if hit.get("duration", 0) >= seconds else 0) - (hit.get("duration", 0) < 3) * 900
            ranked.append((score, hit, file))
            break
    ranked.sort(key=lambda item: -item[0])
    return [(hit, file) for _, hit, file in ranked]


def search(key: str, query: str, seconds: float = 4.0, video_type: str = "film", skip: int = 0) -> tuple[dict, dict] | None:
    """(hit, file) for the query, or None. Tries the full query, then its first two words; a clip must be on topic (see _on_topic)."""
    words = [word for word in re.sub(r"[^\w\s]", " ", query.lower()).split() if word not in STOP]
    attempts = [words, words[:2], words[-2:]]  # never a single word of a longer query: 'excavation' alone finds a molehill
    for chosen in dict.fromkeys(tuple(item) for item in attempts if item):
        text = " ".join(chosen)
        response = httpx.get(API_URL, params={"key": key, "q": text[:100], "video_type": video_type, "safesearch": "true", "per_page": 30, "order": "popular"}, timeout=30)
        if response.status_code >= 400:
            raise RuntimeError(f"Pixabay refused the search ({response.status_code}): {response.text[:120]}")
        found = _ranked(response.json().get("hits", []), seconds, list(chosen))
        if found:
            return found[skip % len(found)]  # skip = how many clips the user already sent away with "New clip"
    return None


def detect_bars(ffmpeg: str, clip: Path) -> str:
    """Some stock clips have black bars baked in (cinema crop). Returns 'w:h:x:y' to cut them off, or '' when the picture fills the frame."""
    try:
        result = subprocess.run([ffmpeg, "-hide_banner", "-ss", "1", "-i", str(clip), "-t", "3", "-vf", "cropdetect=limit=24:round=2", "-f", "null", "-"], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", result.stderr)
    if not found:
        return ""
    w, h, x, y = (int(v) for v in found[-1])
    probe = re.search(r"Stream #0.*?(\d{3,5})x(\d{3,5})", result.stderr)
    if probe and (w >= int(probe.group(1)) * 0.98 and h >= int(probe.group(2)) * 0.98):
        return ""
    return f"{w}:{h}:{x}:{y}" if w >= 640 and h >= 360 else ""


def fetch(key: str, query: str, destination: Path, seconds: float = 4.0, ffmpeg: str = "", skip: int = 0) -> dict | None:
    """Download the best 1080p clip for the query to `destination`. Returns what is needed for the credit line, or None."""
    found = search(key, query, seconds, skip=skip)
    if not found:
        return None
    hit, file = found
    destination.parent.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", file["url"], timeout=120, follow_redirects=True) as response:
        response.raise_for_status()
        with destination.open("wb") as handle:
            for chunk in response.iter_bytes(1 << 16):
                handle.write(chunk)
    info = {"query": query, "id": hit["id"], "page": hit["pageURL"], "user": hit.get("user", ""), "duration": hit.get("duration", 0), "width": file["width"], "height": file["height"], "file": destination.name, "crop": detect_bars(ffmpeg, destination) if ffmpeg else ""}
    destination.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info
