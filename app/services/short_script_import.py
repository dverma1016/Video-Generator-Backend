"""Import a creator-written Short without rewriting its spoken words.

The creator owns the narration.  A text model is used only as a director: it
adds cast, delivery and picture directions, then this module puts the original
lines back before the package reaches the production pipeline.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ..schemas import StoryPackage
from .formats import get_format


class ShortScriptFormatError(ValueError):
    pass


@dataclass(frozen=True)
class SourceBeat:
    speaker: str
    text: str
    impact: bool = False


@dataclass(frozen=True)
class ParsedShortScript:
    title: str
    hook_title: str
    summary: str
    moral: str
    beats: tuple[SourceBeat, ...]


_META = re.compile(r"^(TITLE|HOOK_TITLE|SUMMARY|MORAL)\s*:\s*(.*)$", re.IGNORECASE)
_NUMBER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_SPEAKER = re.compile(r"^([^:]{1,40}):\s*(.+)$")
_NARRATORS = {"narrator", "narration", "वाचक", "नैरेटर"}


def parse(text: str, *, target_duration: int | None = None) -> ParsedShortScript:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) < 20:
        raise ShortScriptFormatError("The script is too short.")

    meta: dict[str, str] = {}
    spoken: list[SourceBeat] = []
    in_script = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.upper() in {"SCRIPT:", "SCRIPT", "BEATS:", "BEATS"}:
            in_script = True
            continue
        match = _META.match(line)
        if match and not in_script:
            meta[match.group(1).upper()] = match.group(2).strip()
            continue
        if line.startswith("##"):
            in_script = True
            continue
        if not in_script:
            raise ShortScriptFormatError(
                f"Line {number} appears before SCRIPT:. Add a TITLE line, then SCRIPT:, then put one spoken beat on each line."
            )
        line = _NUMBER.sub("", line).strip()
        impact = line.startswith("!")
        line = line[1:].strip() if impact else line
        speaker = "narrator"
        speaker_match = _SPEAKER.match(line)
        if speaker_match:
            speaker, line = speaker_match.group(1).strip(), speaker_match.group(2).strip()
        if not line:
            continue
        if len(line.split()) > 32:
            raise ShortScriptFormatError(
                f"Spoken line {len(spoken) + 1} has {len(line.split())} words. Split it into two shorter lines; the words will not be rewritten."
            )
        spoken.append(SourceBeat(speaker=speaker, text=line, impact=impact))

    title = meta.get("TITLE", "").strip()
    if not title:
        raise ShortScriptFormatError("Add a title at the top, for example: TITLE: Do Bomb, Ek Zindagi")
    if not 4 <= len(spoken) <= 80:
        raise ShortScriptFormatError(f"A Short needs 4 to 80 spoken lines; this script has {len(spoken)}.")
    if target_duration:
        words = sum(len(beat.text.split()) for beat in spoken)
        ceiling = max(40, round(target_duration * 2.15))
        if words > ceiling:
            raise ShortScriptFormatError(
                f"This script has {words} spoken words, too many for {target_duration} seconds. Keep it near {ceiling} words or choose a longer length."
            )
    return ParsedShortScript(
        title=title[:120],
        hook_title=(meta.get("HOOK_TITLE") or title)[:80],
        summary=(meta.get("SUMMARY") or title)[:500],
        moral=meta.get("MORAL", "")[:300],
        beats=tuple(spoken),
    )


def _speaker_key(label: str, story: StoryPackage) -> str:
    if label.casefold() in _NARRATORS:
        return "narrator"
    for character in story.characters:
        if label.casefold() in {character.name.casefold(), character.character_id.casefold()}:
            return character.character_id
    return "narrator"


def build(agent, source: str, *, genre: str, language: str, target_duration: int) -> StoryPackage:
    """Add production directions while enforcing the imported narration verbatim."""
    parsed = parse(source, target_duration=target_duration)
    fmt = get_format(genre)
    lines = [
        {"n": i, "speaker_label": beat.speaker, "exact_text": beat.text, "creator_impact": beat.impact}
        for i, beat in enumerate(parsed.beats, 1)
    ]
    system = f"""You are the picture, cast and voice director for a {language} YouTube Short.
The narration is locked. Do not rewrite, translate, shorten, join, split or add any spoken line.
Return exactly one beat for every numbered source line, in the same order, and copy exact_text verbatim into `text`.
Use speaker `narrator` for narrator labels. For named dialogue speakers, create a matching character and use its character_id.
Add useful English delivery notes, pauses, cinematic vertical-image prompts, environments, emotions and camera directions.
Every source line is a new visual moment: set new_image=true for every beat and give every beat a distinct prompt. Never stretch one picture across several lines.
The first image must stop the scroll. Use 3 to 5 impact beats, always preserving creator_impact=true.
Keep the depiction factual, respectful and advertiser-safe. The requested format is {fmt.label}: {fmt.description}
Return JSON only."""
    request = json.dumps(
        {
            "title": parsed.title,
            "hook_title": parsed.hook_title,
            "summary": parsed.summary,
            "moral": parsed.moral,
            "target_seconds": target_duration,
            "locked_lines": lines,
        },
        ensure_ascii=False,
    )
    try:
        directed = StoryPackage.model_validate_json(
            agent._json(system, request, StoryPackage.model_json_schema(), temperature=0.35, timeout=900)
        )
    except (RuntimeError, ValueError) as exc:
        raise RuntimeError(f"The studio could not direct the imported Short script: {exc}") from exc
    if len(directed.beats) != len(parsed.beats):
        raise RuntimeError(
            f"The director returned {len(directed.beats)} beats for {len(parsed.beats)} imported lines. Please retry."
        )

    directed.title = parsed.title
    directed.hook_title = parsed.hook_title
    directed.summary = parsed.summary
    directed.moral = parsed.moral
    for number, (source_beat, beat) in enumerate(zip(parsed.beats, directed.beats), 1):
        beat.beat_number = number
        beat.text = source_beat.text
        beat.speaker = _speaker_key(source_beat.speaker, directed)
        beat.impact = source_beat.impact or beat.impact
        beat.new_image = True  # creator-written Shorts get a fresh visual for every spoken line
        if source_beat.impact:
            beat.pause_before = max(0.6, beat.pause_before)
    return StoryPackage.model_validate(directed.model_dump())


def source_speaker_is_narrator(label: str) -> bool:
    """Small public helper used by tests and future format previews."""
    return label.casefold() in _NARRATORS
