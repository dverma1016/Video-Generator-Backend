"""Story ideas that are trending right now for one story type (Gemini, with Google Search when the model allows it)."""
from typing import Any
import json
import re
from datetime import date

import httpx

from .chat_api import GROQ_URL, chat_json

_cache: dict[tuple[str, str, str], list[dict]] = {}


def _parse(text: str) -> list[dict]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("["), text.rfind("]")
    data = json.loads(text[start:end + 1]) if start >= 0 and end > start else []
    ideas = []
    for item in data:
        if isinstance(item, dict) and str(item.get("title", "")).strip():
            ideas.append({"title": str(item["title"]).strip(), "hook": str(item.get("hook", "")).strip(), "why": str(item.get("why", "")).strip()})
    return ideas


def trending_ideas(
    key: str, model: str, genre: str, label: str, description: str, *, refresh: bool = False, count: int = 8, language: str = "English",
    groq_key: str = "", groq_model: str = "openai/gpt-oss-120b",
) -> list[dict]:
    slot = (genre, date.today().isoformat(), language)
    if not refresh and slot in _cache:
        return _cache[slot]
    if not key and not groq_key:
        raise RuntimeError("GEMINI_API_KEY is empty. Put your key in .env")
    hindi = language == "Hindi"
    audience = "Indian viewers who watch Hindi" if hindi else "an English-speaking audience (USA, UK, Canada, Australia)"
    story_in = "a 90-second Hindi" if hindi else "a 90-second English"
    title_in = "short catchy Hinglish title in Devanagari or Roman letters" if hindi else "short catchy English title"
    style = (
        " Write title and hook in everyday spoken Hindi, the way people really talk (Hinglish: common English words such as किस, ब्रेन, साइंस, फ़ोन written in Devanagari, never heavy textbook Hindi)."
        " Make every title a surprising curiosity question that makes people click, for example a 'क्यों / क्या / कैसे' question about something familiar that most people have never wondered about"
        " (like \"बिल्ली हमेशा पैरों पर ही क्यों गिरती है?\"), and let the story answer it with a twist. Keep it family-safe and based on simple, well-established facts or classic folk-story themes."
        if hindi else ""
    )
    prompt = (
        f"Today is {date.today().isoformat()}. Suggest {count} short-video story ideas for the story type \"{label}\" ({description}) "
        f"that are likely to do well on YouTube Shorts for {audience} right now: use what is currently trending "
        "(festivals, news-worthy themes, viral formats, popular curiosity topics) where it fits, and otherwise evergreen ideas that always perform. "
        f"Each idea must work as {story_in} story told with cute cartoon characters.{style} "
        f'Reply with a JSON array only. Each item: {{"title": {title_in}, "hook": one sentence describing the story and its twist, '
        '"why": a few words on why it should trend}.'
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    last = ""
    for tools in ([{"google_search": {}}], None) if key else ():
        body: dict[str, Any] = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.9}}
        if tools:
            body["tools"] = tools
        try:
            response = httpx.post(url, headers={"x-goog-api-key": key}, json=body, timeout=120)
        except httpx.HTTPError as exc:
            last = str(exc)
            continue
        if response.status_code >= 400:
            last = f"{response.status_code}: {response.text[:300]}"
            continue
        parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        try:
            ideas = _parse("".join(part.get("text", "") for part in parts))
        except ValueError:
            ideas = []
        if ideas:
            _cache[slot] = ideas
            return ideas
        last = "the model returned no usable ideas"
    if groq_key:  # Gemini is busy: Groq cannot search the web, so these lean on the model's own sense of what works
        try:
            note = ' Reply with one JSON object only: {"ideas": [ ...the array described above... ]}.'
            text = chat_json(GROQ_URL, groq_key, groq_model, "You suggest short-video story ideas." + note, prompt, "Groq")
            data = json.loads(text)
            ideas = _parse(json.dumps(data.get("ideas", []) if isinstance(data, dict) else data))
            if ideas:
                _cache[slot] = ideas
                return ideas
        except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
            last = f"{last}; Groq backup: {exc}"
    raise RuntimeError(f"Could not get story ideas: {last}")
