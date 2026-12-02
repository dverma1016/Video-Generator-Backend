"""Caption spelling: Hinglish (Roman Hindi) for every spoken word, written by a language model and cached per beat.

The rule-based transliterator in hinglish.py stays as the fallback, because spelling Hindi in Roman letters is a matter of
convention (ड़ is r or d, फ is f or ph, ी is i or ee) that rules alone cannot get right.
"""
import hashlib
import json
import re
from pathlib import Path

from ..schemas import CaptionBatch
from .llm import Providers, ask_json

__all__ = ["Providers", "build_captions", "romanize"]

DEVANAGARI = re.compile(r"[ऀ-ॿ]")

SYSTEM_PROMPT = """You write Hinglish subtitles (Hindi in Roman letters) for Instagram and YouTube Shorts, the way Indian creators and viewers actually type it.

You receive beats of a Hindi script. For each beat you get the full sentence for context and the list of its words. Return, for every beat, one Roman spelling for each word, in the same order, as {"beats": [{"beat_number": 1, "words": ["...", "..."]}, ...]}.

Rules:
- Use the common, natural spelling people write in WhatsApp and Reels captions: "hai", "nahi", "mein", "kya", "bahut", "ajeeb", "zindagi", "doston", "chahiye", "khoon", "poori", "thoda", "sirf", "team", "teen", "dost".
- English loanwords written in Devanagari go back to their English spelling: डॉक्टर -> doctor, फार्महाउस -> farmhouse, टीम -> team, बेडरूम -> bedroom.
- Names of people and places start with a capital letter (the story's character names are given in "names"). Everything else is lowercase.
- Remove punctuation. One word in, exactly one word out: never merge, split or drop words. A hyphenated word stays one word (e.g. "air-conditioned").
- Spell the same word the same way every time.
- Use only Latin letters (and a hyphen); no Devanagari in the output."""


def _source_key(words: list[str]) -> str:
    return hashlib.sha1("␟".join(words).encode("utf-8")).hexdigest()


def _valid(source: list[str], roman: list[str]) -> bool:
    return len(roman) == len(source) and all(word.strip() and " " not in word.strip() and not DEVANAGARI.search(word) for word in roman)


def romanize(beats: dict[int, tuple[str, list[str]]], providers: Providers, names: tuple[str, ...] = ()) -> dict[int, list[str]]:
    """beats: number -> (sentence, spoken words). Returns number -> Roman words, for the beats the model answered correctly."""
    if not beats:
        return {}
    request = json.dumps(
        {"names": list(names), "beats": [{"beat_number": number, "sentence": sentence, "words": words} for number, (sentence, words) in sorted(beats.items())]},
        ensure_ascii=False,
    )
    try:
        batch = CaptionBatch.model_validate_json(ask_json(providers, SYSTEM_PROMPT, request, CaptionBatch.model_json_schema()))
    except ValueError as exc:
        raise RuntimeError(f"Model returned invalid caption JSON: {exc}") from exc
    return {
        item.beat_number: [word.strip() for word in item.words]
        for item in batch.beats if item.beat_number in beats and _valid(beats[item.beat_number][1], item.words)
    }


def build_captions(root: Path, beats: dict[int, tuple[str, list[str]]], providers: Providers, names: tuple[str, ...] = ()) -> dict[int, list[str]]:
    """Roman words per beat. Beats whose text has not changed come from captions.json; the rest are asked from the model.

    A beat the model could not spell correctly is simply missing from the result, and the editor falls back to the rules.
    """
    path = root / "captions.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    result: dict[int, list[str]] = {}
    missing: dict[int, tuple[str, list[str]]] = {}
    for number, (sentence, words) in beats.items():
        entry = cache.get(str(number))
        if entry and entry.get("source") == _source_key(words) and _valid(words, entry.get("roman", [])):
            result[number] = entry["roman"]
        else:
            missing[number] = (sentence, words)
    for _ in range(2):  # one retry for beats that came back malformed
        if not missing:
            break
        for number, roman in romanize(missing, providers, names).items():
            cache[str(number)] = {"source": _source_key(missing[number][1]), "roman": roman}
            result[number] = roman
            del missing[number]
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return result
