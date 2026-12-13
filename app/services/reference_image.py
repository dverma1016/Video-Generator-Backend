"""Real reference pictures (anatomy drawings, maps, old diagrams) for beats that explain what something really looks like.

Sources, tried one after the other until one has a good picture (so a site that is down never blocks a beat):
  1. Wikimedia Commons  2. Openverse (including NASA and Smithsonian)  3. Pixabay illustrations, vectors and photos
Only licences that YouTube monetisation can live with are accepted: public domain / CC0 and CC BY (credit required, written into the video description);
Pixabay's licence does not require credit. NonCommercial, NoDerivatives and ShareAlike files are excluded.
A search that finds nothing anywhere returns None: the beat then gets an AI picture."""
import json
import re
import subprocess
import time
from pathlib import Path

import httpx

API_URL = "https://api.openverse.org/v1/images/"
COMMONS_URL = "https://commons.wikimedia.org/w/api.php"
PIXABAY_URL = "https://pixabay.com/api/"
HEADERS = {"User-Agent": "BINKStudio/1.0 (educational video tool)"}
SOURCES = "wellcome_collection,rawpixel,wikimedia,svgsilh,nasa,smithsonian,met,cleveland,europeana,nypl,rijksmuseum,brooklynmuseum"
STOP = {"a", "an", "the", "of", "in", "on", "and", "with", "to", "for"}
BAD_WORDS = ("nude", "naked", "sex", "porn", "gore", "surgery photo", "autopsy", "corpse", "logo", "trademark")
FREE_LICENCES = frozenset(("cc0", "pdm", "by", "pixabay"))
_DOWN: dict[str, float] = {}  # site -> do not ask it again before this moment


def _get(url: str, **kwargs) -> httpx.Response:
    """GET with two quiet retries: these free sites answer 502/503/504 now and then and are fine a few seconds later."""
    host = url.split("/")[2]
    if time.monotonic() < _DOWN.get(host, 0):  # this site failed a moment ago: do not wait for it again, the next site gets its turn
        raise RuntimeError(f"{host} is not answering right now")
    response = None
    for attempt in range(2):
        try:
            response = httpx.get(url, headers=HEADERS, timeout=8, **kwargs)
        except httpx.HTTPError:
            response = None
        if response is not None and response.status_code in (401, 403):
            _DOWN[host] = time.monotonic() + 300
            return response
        if response is not None and response.status_code < 500 and response.status_code != 429:
            return response
        time.sleep(1.5 * (attempt + 1))
    _DOWN[host] = time.monotonic() + 300
    raise RuntimeError(f"{url.split('/')[2]} is not answering ({response.status_code if response is not None else 'no connection'})")


def _usable(hit: dict, words: list[str], licenses: frozenset[str]) -> bool:
    text = f"{hit.get('title') or ''} {' '.join(tag.get('name', '') for tag in hit.get('tags') or [])}".lower()
    if any(bad in text for bad in BAD_WORDS) or hit.get("mature"):
        return False
    license_id = (hit.get("license") or "").lower()
    if license_id not in licenses or not (hit.get("url") or "").startswith("https://"):
        return False
    if license_id == "by" and (not hit.get("foreign_landing_url") or not hit.get("license_version")):
        return False
    width, height = hit.get("width") or 0, hit.get("height") or 0
    if (width and width < 700) or (height and height < 500):
        return False
    return all(word[:5] in text for word in words)


def _score(hit: dict) -> int:
    score = 0
    if (hit.get("license") or "").lower() in ("cc0", "pdm", "pixabay"):
        score += 40  # no credit needed
    if (hit.get("category") or "") == "illustration" or any(key in (hit.get("title") or "").lower() for key in ("diagram", "anatomy", "illustration", "drawing", "chart", "map")):
        score += 30
    if hit.get("source") in ("wellcome_collection", "rawpixel", "nasa", "smithsonian", "pixabay"):
        score += 15
    return score + min((hit.get("width") or 0) // 400, 10)


def _licence(short_name: str) -> tuple[str, str]:
    """Wikimedia's licence text -> (our licence key, version) or ('', '') when we may not use it."""
    name = short_name.lower().replace("-", " ").strip()
    if re.fullmatch(r"cc0(?:\s+1\.0)?", name):
        return "cc0", "1.0"
    if name in ("public domain", "public domain mark", "public domain mark 1.0", "pd"):
        return "pdm", ""
    match = re.fullmatch(r"cc by (\d\.\d)", name)
    return ("by", match.group(1)) if match else ("", "")


def _commons(words: list[str]) -> list[dict]:
    response = _get(COMMONS_URL, params={
        "action": "query", "generator": "search", "gsrsearch": f"{' '.join(words)} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 40,
        "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1920, "format": "json"})
    if response.status_code >= 400:
        raise RuntimeError(f"Wikimedia Commons refused the request ({response.status_code})")
    hits = []
    for page in (response.json().get("query") or {}).get("pages", {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        licence, version = _licence((meta.get("LicenseShortName") or {}).get("value", ""))
        if not licence or not info.get("thumburl"):
            continue
        title = re.sub(r"^File:|\.\w+$", "", page.get("title", "")).replace("_", " ")
        hits.append({"url": info["thumburl"], "title": title, "creator": re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")), "license": licence, "license_version": version,
                     "width": info.get("width"), "height": info.get("height"), "foreign_landing_url": info.get("descriptionurl"), "source": "wikimedia", "tags": []})
    return hits


def _openverse(words: list[str], licenses: frozenset[str]) -> list[dict]:
    response = _get(API_URL, params={"q": " ".join(words), "license": ",".join(sorted(licenses)),
                                    "source": SOURCES, "page_size": 20, "mature": "false", "extension": "png,jpg,jpeg"})
    if response.status_code >= 400:
        raise RuntimeError(f"Openverse refused the request ({response.status_code})")
    return response.json().get("results", [])


def _pixabay(words: list[str], key: str) -> list[dict]:
    hits = []
    for kind in ("illustration", "vector", "photo"):
        response = _get(PIXABAY_URL, params={"key": key, "q": " ".join(words)[:100], "image_type": kind, "safesearch": "true", "per_page": 20, "min_width": 1000})
        if response.status_code >= 400:
            raise RuntimeError(f"Pixabay refused the picture search ({response.status_code})")
        for item in response.json().get("hits", []):
            hits.append({"url": item.get("largeImageURL") or item.get("webformatURL"), "title": item.get("tags", ""), "creator": item.get("user", ""), "license": "pixabay", "license_version": "",
                         "width": item.get("imageWidth"), "height": item.get("imageHeight"), "foreign_landing_url": item.get("pageURL"), "source": "pixabay", "category": kind,
                         "tags": [{"name": tag.strip()} for tag in item.get("tags", "").split(",")]})
    return hits


def _candidates(query: str, skip: int, pixabay_key: str, licenses: frozenset[str], wikimedia: bool, openverse: bool):
    words = [word for word in re.sub(r"[^\w\s]", " ", query.lower()).split() if word not in STOP]
    if not words:
        return
    licenses = licenses & FREE_LICENCES
    open_licenses = licenses - {"pixabay"}
    sources = []
    if wikimedia and open_licenses:
        sources.append(_commons)
    if openverse and open_licenses:
        sources.append(lambda chosen: _openverse(chosen, open_licenses))
    if pixabay_key and "pixabay" in licenses:
        sources.append(lambda chosen: _pixabay(chosen, pixabay_key))
    errors, answered = [], False
    seen = set()
    for chosen in dict.fromkeys([tuple(words), tuple(words[:2])]):
        for source in sources:
            try:
                hits = [hit for hit in source(list(chosen)) if _usable(hit, list(chosen), licenses)]
            except RuntimeError as exc:
                errors.append(str(exc))
                continue
            answered = True
            hits.sort(key=lambda hit: -_score(hit))
            if hits:
                start = skip % len(hits)
                for hit in (hits[start:] + hits[:start])[:3]:
                    if hit["url"] not in seen:
                        seen.add(hit["url"])
                        yield hit
    if errors and not answered:
        raise RuntimeError("; ".join(dict.fromkeys(errors))[:160])


def search(query: str, skip: int = 0, pixabay_key: str = "", *, licenses: frozenset[str] = FREE_LICENCES,
           wikimedia: bool = True, openverse: bool = True) -> dict | None:
    return next(_candidates(query, skip, pixabay_key, licenses, wikimedia, openverse), None)


def fetch(query: str, destination: Path, ffmpeg: str, skip: int = 0, pixabay_key: str = "", *,
          licenses: frozenset[str] = FREE_LICENCES, wikimedia: bool = True, openverse: bool = True) -> dict | None:
    """Try the next eligible picture, including another source, when a file is unavailable or unreadable."""
    raw = destination.with_suffix(".download")
    destination.parent.mkdir(parents=True, exist_ok=True)
    for hit in _candidates(query, skip, pixabay_key, licenses, wikimedia, openverse):
        try:
            with httpx.stream("GET", hit["url"], headers=HEADERS, timeout=15, follow_redirects=True) as response:
                response.raise_for_status()
                with raw.open("wb") as handle:
                    for chunk in response.iter_bytes(1 << 16):
                        handle.write(chunk)
            result = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), "-vf", "scale='min(1920,iw)':-2",
                                     "-frames:v", "1", "-q:v", "2", str(destination)],
                                    capture_output=True, text=True, timeout=45, check=False)
            if result.returncode == 0 and destination.is_file():
                break
            destination.unlink(missing_ok=True)
        except httpx.HTTPError:
            continue
        finally:
            raw.unlink(missing_ok=True)
    else:
        return None
    kind = (hit.get("license") or "").lower()
    license_name = "Pixabay licence (free, no credit needed)" if kind == "pixabay" else f"{kind.upper()} {hit.get('license_version') or ''}".strip()
    info = {
        "query": query, "kind": "image", "title": re.sub(r"<[^>]+>", "", hit.get("title") or "")[:120], "user": re.sub(r"<[^>]+>", "", hit.get("creator") or "")[:80],
        "license": license_name, "credit_needed": kind == "by", "page": hit.get("foreign_landing_url") or hit.get("url"),
        "license_url": hit.get("license_url") or (f"https://creativecommons.org/licenses/by/{hit['license_version']}/" if kind == "by" else ""),
        "source": hit.get("source", ""), "file": destination.name, "crop": "",
    }
    destination.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info
