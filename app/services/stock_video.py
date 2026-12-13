"""Licensed stock clips from Pixabay and Coverr; a missed search falls back to a drawn scene."""
import json
import re
import subprocess
from tempfile import NamedTemporaryFile
from pathlib import Path

import httpx

API_URL = "https://pixabay.com/api/videos/"
COVERR_URL = "https://api.coverr.co/videos"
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
            raise RuntimeError(f"Pixabay refused the search ({response.status_code})")
        found = _ranked(response.json().get("hits", []), seconds, list(chosen))
        if found:
            return found[skip % len(found)]  # skip = how many clips the user already sent away with "New clip"
    return None


def _coverr(key: str, query: str, seconds: float, skip: int) -> tuple[dict, dict] | None:
    words = [word for word in re.findall(r"\w+", query.lower()) if word not in STOP]
    if not words:
        return None
    response = httpx.get(COVERR_URL, headers={"x-api-key": key}, params={
        "query": " ".join(words), "page_size": 16, "urls": "true",
        "filter": "is_premium:false,is_ai_generated:false,is_vertical:false",
    }, timeout=12)
    if not response.is_success:
        raise RuntimeError(f"Coverr refused the search ({response.status_code})")
    results = []
    for item in response.json().get("hits", []):
        if (item.get("is_ai_generated") is not False or item.get("is_premium") is not False
                or item.get("is_sponsored") or item.get("sponsored") or item.get("is_vertical")):
            continue
        slug, asset_id = item.get("slug") or "", item.get("id") or ""
        url = (item.get("urls") or {}).get("mp4_download") or ""
        if (not re.fullmatch(r"[\w-]+", slug) or not re.fullmatch(r"[\w-]+", asset_id)
                or not url.startswith(("https://storage.coverr.co/", "https://cdn.coverr.co/"))):
            continue
        width, height = int(item.get("max_width") or 0), int(item.get("max_height") or 0)
        duration = float(item.get("duration") or 0)
        if height < 720 or width <= height or duration < 3:
            continue
        tags = " ".join([item.get("title") or "", *(item.get("tags") or [])])
        if not _on_topic({"tags": tags}, words):
            continue
        contributor = item.get("contributor") or {}
        creator, creator_slug = contributor.get("name") or "", contributor.get("slug") or ""
        if (item.get("contributor_id") or creator) and (not creator or not re.fullmatch(r"[\w-]+", creator_slug)):
            continue  # A listed contributor must be creditable before the clip can be used.
        hit = {"id": asset_id, "pageURL": f"https://coverr.co/videos/{slug}", "title": (item.get("title") or "").strip(),
               "user": creator, "creator_page": f"https://coverr.co/contributors/{creator_slug}" if creator_slug else "",
               "duration": duration}
        results.append((hit, {"url": url, "width": width, "height": height}))
    results.sort(key=lambda pair: (pair[0]["duration"] >= seconds, pair[1]["height"] >= 1080), reverse=True)
    return results[skip % len(results)] if results else None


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


def _download(url: str, destination: Path, coverr_key: str = "", asset_id: str = "") -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, suffix=".download", delete=False) as handle:
        raw = Path(handle.name)
    try:
        with httpx.stream("GET", url, timeout=60, follow_redirects=True) as response:
            response.raise_for_status()
            with raw.open("wb") as handle:
                for chunk in response.iter_bytes(1 << 16):
                    handle.write(chunk)
        with raw.open("rb") as handle:
            if handle.read(12)[4:8] != b"ftyp":
                raise RuntimeError("The downloaded clip was not an MP4")
        if coverr_key:
            tracked = httpx.patch(f"{COVERR_URL}/{asset_id}/stats/downloads", headers={"x-api-key": coverr_key}, timeout=8)
            if not tracked.is_success:
                raise RuntimeError(f"Coverr download tracking failed ({tracked.status_code})")
        raw.replace(destination)
    finally:
        raw.unlink(missing_ok=True)


def fetch(key: str, query: str, destination: Path, seconds: float = 4.0, ffmpeg: str = "", skip: int = 0,
          *, coverr_key: str = "") -> dict | None:
    """Download a relevant clip and store its public credit separately from the provider's download URL."""
    sources = []
    if key:
        sources.append(("pixabay", lambda: search(key, query, seconds, skip=skip)))
    if coverr_key:
        sources.append(("coverr", lambda: _coverr(coverr_key, query, seconds, skip)))
    errors = []
    for source, find in sources:
        try:
            found = find()
            if not found:
                continue
            hit, file = found
            _download(file["url"], destination, coverr_key if source == "coverr" else "", hit["id"])
        except RuntimeError as exc:
            errors.append(str(exc))
            continue
        except (httpx.HTTPError, ValueError, TypeError):
            errors.append(f"{source.title()} could not return a usable clip")
            continue
        info = {"query": query, "kind": "video", "source": source, "id": hit["id"], "page": hit["pageURL"],
                "user": hit.get("user", ""), "title": hit.get("title", ""), "creator_page": hit.get("creator_page", ""),
                "duration": hit.get("duration", 0), "width": file["width"], "height": file["height"],
                "file": destination.name, "crop": detect_bars(ffmpeg, destination) if ffmpeg else ""}
        destination.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        return info
    if errors:
        raise RuntimeError("; ".join(errors))
    return None
