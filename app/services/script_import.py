"""Uses a script that was written outside the studio (for example by Claude) instead of letting the free model write one.

The narration is kept EXACTLY as pasted (every word, every dialogue line). The studio only adds what the writer does not do: for every line it
decides the picture to make, what the cartoon guide is doing, how the voice should sound and where a real clip or diagram fits. From there the
video goes through the same steps and approvals as any other (pictures, voice, music, sounds, render).

Format of the pasted text (see backend/docs/SCRIPT_FORMAT.md):

    TITLE: Why do we fall for some people?           (required, English)
    TITLE_HINDI: ...                                  (optional)
    MOOD: calm                                        (optional: the music of the whole video)
    SETTING: a warm cartoon world ...                 (optional, one English sentence about the look of the pictures)
    HEALTH: no                                        (optional: yes when the topic is body or health)

    ## First section | mood=light
    One line = one beat (one or two short spoken sentences, about 9 to 14 words).
    ! A line that starts with an exclamation mark is the big reveal of its section.
    ## Second section | mood=dark
    ...
"""
import re
from collections.abc import Callable

from pydantic import BaseModel

from ..config import get_config
from . import channels
from .explainer_story import DEVANAGARI, FACTS, PICTURE_RULES, SHORT_SECONDS_PER_BEAT, clean, finish_sections, section_mood, _ask
from .formats import MUSIC_MOODS
from .story_agent import StoryAgent

SECTION = re.compile(r"^#{1,3}\s*(.+?)\s*$")
BULLET = re.compile(r"^(?:[-•–]\s+|\d{1,3}[.)]\s+)")
SENTENCE_END = re.compile(r"(?<=[।.?!])\s+")
LATIN = re.compile(r"[A-Za-z]")
MAX_WORDS = 30  # a longer line is cut at its sentence ends
HARD_MAX_WORDS = 48
MIN_BEATS, MAX_BEATS = 10, 150
SECONDS_PER_BEAT = 6.5


class ScriptFormatError(ValueError):
    """The pasted text cannot be used; the message says what to change."""


# ---------------------------------------------------------------- reading the text
def _split_long(line: str, number: int) -> list[str]:
    """A line of more than MAX_WORDS words is cut at its sentence ends into beats of a normal length."""
    if len(line.split()) <= MAX_WORDS:
        return [line]
    pieces = [piece for piece in SENTENCE_END.split(line) if piece.strip()]
    beats: list[str] = []
    for piece in pieces:
        if beats and len(beats[-1].split()) + len(piece.split()) <= 22:
            beats[-1] = f"{beats[-1]} {piece}"
        else:
            beats.append(piece)
    if any(len(beat.split()) > HARD_MAX_WORDS for beat in beats):
        raise ScriptFormatError(f"Line {number} is too long ({len(line.split())} words) and has no sentence end to cut at. Write one or two short sentences per line (about 9 to 14 words).")
    return beats


PUBLISH_HEADERS = ("PUBLISH_TITLE", "PUBLISH_DESCRIPTION", "PUBLISH_TAGS", "PUBLISH_HASHTAGS", "THUMBNAIL_TEXT", "THUMBNAIL_SCENE")
HEADERS = ("TITLE_HINDI", "TITLE", "FORMAT", "HOOK_TITLE", "MOOD", "SETTING", "HEALTH", "CHARACTERS", "CAST", "OBJECTS", "SUMMARY", "MORAL", *PUBLISH_HEADERS)
ANY_HEADER = re.compile(r"^(" + "|".join(HEADERS) + r")\s*[:：]\s*(.*)$", re.IGNORECASE)
SCRIPT_MARK = re.compile(r"^[#*_\s]*(SCRIPT|BEATS)[*_\s]*(?:[:：\-–]|$)[*_\s]*(.*)$", re.IGNORECASE)  # "SCRIPT:", "**Script:**", "## SCRIPT", "SCRIPT: first line"
HOOK_HEADER = re.compile(r"^[*_\s]*HOOK_TITLE\s*[:：]", re.IGNORECASE | re.MULTILINE)
SPEAKER = re.compile(r"^([^:：“\"]{1,40})[:：]\s*(.+)$")
NOTE = re.compile(r"^\s*(picture|pic|visual|image|scene|तस्वीर|voice|delivery|आवाज़|आवाज|parallax|depth|layers|pause|stock|diagram|footage)\s*[:：]\s*(.+)$", re.IGNORECASE)
NARRATORS = {"narrator", "narration", "वाचक", "नैरेटर", "कथावाचक"}
GENDERS = {"male": "male", "man": "male", "boy": "male", "पुरुष": "male", "female": "female", "woman": "female", "girl": "female", "महिला": "female", "स्त्री": "female"}
AGES = {"child": "child", "kid": "child", "बच्चा": "child", "young": "young", "युवा": "young", "adult": "adult", "old": "old", "बूढ़ा": "old", "बुज़ुर्ग": "old"}
MIN_SHORT_BEATS = 6
LONG_PART = 8  # a long script without `##` headings is cut into parts of this many lines


def clean_paste(text: str) -> str:
    """Invisible characters that copying from Notepad, Word or a chat adds (a byte-order mark, no-break and zero-width spaces) are removed, so `TITLE:` and `SCRIPT:` are always found."""
    return text.replace("﻿", "").replace("​", "").replace("⁠", "").replace(" ", " ").replace(" ", " ")


def _plain(line: str) -> str:
    return line.strip().replace("**", "").replace("​", "")


def is_short_format(text: str) -> bool:
    """A Short: `FORMAT: short`, or (older Short scripts) a HOOK_TITLE line or a SCRIPT: line."""
    text = clean_paste(text)
    lines = [_plain(line) for line in text.replace("\r", "").split("\n")]
    declared = next((m.group(2).strip().lower() for line in lines if (m := ANY_HEADER.match(line)) and m.group(1).upper() == "FORMAT"), "")
    if declared:
        return declared.startswith("short")
    return bool(HOOK_HEADER.search(text.replace("**", ""))) or any(SCRIPT_MARK.match(line) for line in lines)


def _character(line: str) -> dict | None:
    """`- यामागुची = Tsutomu Yamaguchi | male | adult | a 29-year-old Japanese engineer, short black hair...` as a person of the story."""
    parts = [part.strip() for part in BULLET.sub("", line).split("|")]
    if not parts or not parts[0]:
        return None
    spoken, _, name = parts[0].partition("=")
    spoken, name = spoken.strip(), (name.strip() or spoken.strip())
    gender, age, look = "", "", []
    for part in parts[1:]:
        key = part.lower()
        if not gender and key in GENDERS:
            gender = GENDERS[key]
        elif not age and key in AGES:
            age = AGES[key]
        elif part:
            look.append(part)
    return {"name": clean(name)[:40], "spoken_name": clean(spoken)[:40], "gender": gender or "male", "age": age or "adult", "look": clean(", ".join(look))[:400]}


def _object(line: str) -> dict | None:
    """`- वॉयजर = Voyager 1 | spacecraft | a large white dish antenna on a ten-sided body... | photo: nasa:PIA14111` as a recurring object of the story."""
    parts = [part.strip() for part in BULLET.sub("", line).split("|")]
    if not parts or not parts[0]:
        return None
    spoken, _, name = parts[0].partition("=")
    spoken, name = spoken.strip(), (name.strip() or spoken.strip())
    kind, photo, look = "", "", []
    for part in parts[1:]:
        if re.match(r"^(photo|image|picture|तस्वीर)\s*[:：]", part, re.IGNORECASE):
            photo = re.split(r"[:：]", part, maxsplit=1)[1].strip()
        elif not kind and len(part.split()) <= 3:
            kind = part
        elif part:
            look.append(part)
    item = {"name": clean(name)[:40], "spoken_name": clean(spoken)[:40], "kind": clean(kind)[:30], "look": clean(", ".join(look))[:500], "photo": photo[:300], "object": True}
    return {**item, "id": re.sub(r"[^a-z0-9]+", "_", item["name"].lower()).strip("_") or "object"}


def _spoken(line: str, number: int) -> list[dict]:
    """One script line as beats: `!` marks the big reveal, `Name:` gives a character the line, `|| picture: ...` and `|| voice: ...` are the writer's own directions."""
    pieces = line.split("||")
    line, notes = pieces[0].strip(), {}
    for piece in pieces[1:]:
        note = NOTE.match(piece)
        if note:
            kind = note.group(1).lower()
            if kind in ("parallax", "depth"):  # `|| parallax: off | on | truck | arc | dolly_in | dolly_out | rise | drift`
                notes["parallax"] = clean(note.group(2)).lower().replace(" ", "_").replace("-", "_")
                continue
            if kind == "pause":  # `|| pause: 2` seconds of silence before this line (the picture stays, the music rises): a place to look at what was just said
                try:
                    notes["pause"] = max(0.0, min(4.0, float(re.sub(r"[^0-9.]", "", note.group(2)) or 0)))
                except ValueError:
                    pass
                continue
            if kind in ("stock", "diagram", "footage"):  # `|| stock: ancient ruins` / `|| diagram: human heart`: the writer asks for real footage / a real diagram here
                notes["media"] = "diagram" if kind == "diagram" else "stock"
                notes["stock_query"] = clean(note.group(2))
                continue
            if kind == "layers":
                notes["layers"] = clean(note.group(2))
                continue
            notes["voice" if kind in ("voice", "delivery", "आवाज़", "आवाज") else "picture"] = clean(note.group(2))
    impact = line.startswith("!")
    line = BULLET.sub("", line.lstrip("!").strip())
    speaker = ""
    named = SPEAKER.match(line)
    if named and not named.group(1).strip().isdigit():
        who, line = named.group(1).strip(), named.group(2).strip()
        if who.lower() not in NARRATORS:
            speaker = who
            line = "“" + line.strip("“”\"") + "”"  # a character's line is a quote: the voice step gives it that character's own voice
    if not clean(line):
        return []
    beats = []
    for index, part in enumerate(_split_long(clean(line), number)):
        beat = {"text": part, "impact": impact and index == 0, **({"speaker": speaker} if speaker else {})}
        if index == 0:
            beat.update(notes)
        beats.append(beat)
    return beats


def _heading(text: str) -> dict:
    heading, _, mood = text.rpartition("|")
    if not heading:  # no pipe: the whole text is the heading
        heading, mood = mood, ""
    mood = re.sub(r"^mood\s*=\s*", "", mood.strip(), flags=re.IGNORECASE).lower()
    if mood and mood not in MUSIC_MOODS and mood != "warm":  # the words after "|" are not a mood: they belong to the heading
        heading, mood = f"{heading}|{mood}", ""
    return {"heading": clean(heading), "mood": "calm" if mood == "warm" else mood, "beats": []}


def _inferred_title(lines: list[dict]) -> str:
    """A project title from the first spoken line, for a paste without TITLE:."""
    for beat in lines:
        title = clean(beat["text"]).strip(" .?!।\"'“”")
        if title:
            return title[:100]
    return "Untitled video"


def _read(text: str) -> tuple[dict[str, str], list[dict], list[dict], list[dict]]:
    """The one script format of the studio as (header, characters, lines before the first `##` heading, sections)."""
    head: dict[str, str] = {}
    characters: list[dict] = []
    loose: list[dict] = []
    sections: list[dict] = []
    in_cast = in_objects = False
    started = False  # a spoken line or a heading was seen: header lines are over
    for number, raw in enumerate(text.replace("\r", "").split("\n"), start=1):
        line = _plain(raw)
        if not line or line.startswith(("//", "<!--")):
            continue
        if not started:
            mark = SCRIPT_MARK.match(line)
            if mark:  # an older Short script: SCRIPT: is only a marker
                started, in_cast = True, False
                line = mark.group(2).strip()
                if not line:
                    continue
            header = None if started else ANY_HEADER.match(line)
            if header:
                key = header.group(1).upper()
                in_cast = key in ("CHARACTERS", "CAST", "OBJECTS")
                in_objects = key == "OBJECTS"
                if in_cast:
                    found = (_object if in_objects else _character)(header.group(2)) if header.group(2).strip() else None
                    characters += [found] if found else []
                else:
                    head[key] = header.group(2).strip()
                continue
            if in_cast and BULLET.match(line):
                found = (_object if in_objects else _character)(line)
                characters += [found] if found else []
                continue
        title = SECTION.match(line)
        if title:
            started, in_cast = True, False
            sections.append(_heading(title.group(1)))
            continue
        started, in_cast = True, False
        (sections[-1]["beats"] if sections else loose).extend(_spoken(line, number))
    return head, characters, loose, sections


def _sections_for(loose: list[dict], short: bool) -> list[dict]:
    """Lines without a `##` heading: a Short is cut into the hook (first two lines), the story and the ending (last quarter); a long video into parts of 8 lines."""
    if not loose:
        return []
    if short:
        ending = max(2, len(loose) // 4)
        parts = [("Hook", loose[:2]), ("Story", loose[2:len(loose) - ending]), ("Ending", loose[len(loose) - ending:])]
        return [{"heading": heading, "mood": "", "beats": beats} for heading, beats in parts if beats]
    chunks = [loose[index:index + LONG_PART] for index in range(0, len(loose), LONG_PART)]
    if len(chunks) > 1 and len(chunks[-1]) == 1:
        chunks[-2].append(chunks.pop()[0])
    return [{"heading": "Story" if len(chunks) == 1 else f"Part {index}", "mood": "", "beats": chunk} for index, chunk in enumerate(chunks, start=1)]


def parse(text: str, format_hint: str | None = None) -> dict:
    """The pasted text as {'title', 'title_hindi', 'mood', 'setting', 'health', 'characters', 'sections': [{'heading', 'mood', 'beats': [{'text', 'impact', ...}]}], 'warnings': [...]}.
    Long videos and Shorts use the same format. `FORMAT: short` (or the page it was pasted on, `format_hint`) makes it a Short: the result then also has 'short': True and 'hook_title'."""
    text = clean_paste(text)
    head, characters, loose, sections = _read(text)
    declared = head.get("FORMAT", "").strip().lower()
    short = declared.startswith("short") if declared else format_hint == "short" if format_hint else is_short_format(text)
    if not head.get("TITLE") and format_hint:  # a plain paste on a page: the title comes from its first line
        head["TITLE"] = _inferred_title(loose or [beat for section in sections for beat in section["beats"]])
    sections = _sections_for(loose, short) + sections
    parsed = _checked(head, [section for section in sections if section["beats"]], short=short)
    if head.get("PUBLISH_TITLE"):
        if len(head["PUBLISH_TITLE"]) > 100:
            raise ScriptFormatError("PUBLISH_TITLE must fit within 100 characters.")
        if not all(head.get(key) for key in ("PUBLISH_DESCRIPTION", "THUMBNAIL_TEXT", "THUMBNAIL_SCENE")):
            raise ScriptFormatError("PUBLISH_TITLE requires PUBLISH_DESCRIPTION, THUMBNAIL_TEXT and THUMBNAIL_SCENE.")
        parsed["publish_package"] = {key.lower(): head[key] for key in PUBLISH_HEADERS if head.get(key)}
    parsed["characters"] = [person for person in characters if person["name"] and not person.get("object")]
    parsed["objects"] = [{key: value for key, value in item.items() if key != "object"} for item in characters if item["name"] and item.get("object")]
    return parsed


def _checked(head: dict[str, str], sections: list[dict], short: bool = False) -> dict:
    if not head.get("TITLE"):
        raise ScriptFormatError("The first line must be: TITLE: your English title")
    total = sum(len(section["beats"]) for section in sections)
    if short and total < MIN_SHORT_BEATS:
        raise ScriptFormatError(f"The Short has only {total} lines. Write at least {MIN_SHORT_BEATS} (about {round(MIN_SHORT_BEATS * SHORT_SECONDS_PER_BEAT)} seconds).")
    if short and total * SHORT_SECONDS_PER_BEAT > 185:
        raise ScriptFormatError(f"The Short has {total} lines, about {round(total * SHORT_SECONDS_PER_BEAT)} seconds. A Short must stay under three minutes (about 40 lines).")
    if not short and total < MIN_BEATS:
        raise ScriptFormatError(f"The script has only {total} lines. A video needs at least {MIN_BEATS} (about {round(MIN_BEATS * SECONDS_PER_BEAT / 60, 1)} minutes); a 6 minute video has about 55.")
    least = get_config().explainer_import_min_minutes
    if not short and least and total >= MIN_BEATS and total * SECONDS_PER_BEAT / 60 < least:
        words = sum(len(beat["text"].split()) for section in sections for beat in section["beats"])
        raise ScriptFormatError(f"The script is too short for a long video: {total} lines, {words} words, about {total * SECONDS_PER_BEAT / 60:.1f} minutes. "
                                f"Write at least {round(least * 60 / SECONDS_PER_BEAT)} lines (about {round(least * 60 / SECONDS_PER_BEAT * 12)} words, {least:g}+ minutes): see backend/docs/SCRIPT_BRIEF.md.")
    if total > MAX_BEATS:
        raise ScriptFormatError(f"The script has {total} lines, more than the {MAX_BEATS} a video can hold. Split it into two videos.")
    warnings = []
    language = get_config().explainer_language
    narration = [beat["text"] for section in sections for beat in section["beats"]]
    if language == "hi":
        hindi = sum(1 for line in narration if len(DEVANAGARI.findall(line)) >= max(3, len(line) // 6))
        if hindi < len(narration) * 0.6:
            raise ScriptFormatError("The narration must be in Devanagari Hindi (English words written in Devanagari, like ब्रेन, फ़ीलिंग), because the voice reads it as written. Most of your lines are not.")
        latin = [i + 1 for i, line in enumerate(narration) if len(LATIN.findall(line)) > len(line) * 0.25]
        if latin:
            warnings.append(f"{len(latin)} lines have many English letters (for example line {latin[0]}). The voice may read them badly; write English words in Devanagari.")
    if any(len(section["beats"]) < 2 for section in sections):
        warnings.append("Some section has only one line.")
    return {
        "title": clean(head["TITLE"]), "title_hindi": clean(head.get("TITLE_HINDI", "")), "mood": head.get("MOOD", "").strip().lower(), "setting": clean(head.get("SETTING", "")),
        "health": head.get("HEALTH", "").strip().lower() in ("yes", "true", "haan", "ha", "1"), "sections": sections, "warnings": warnings,
        **({"short": True, "hook_title": clean(head.get("HOOK_TITLE", ""))} if short else {}),
    }


def estimated_minutes(parsed: dict) -> float:
    return sum(len(section["beats"]) for section in parsed["sections"]) * (SHORT_SECONDS_PER_BEAT if parsed.get("short") else SECONDS_PER_BEAT) / 60


# ---------------------------------------------------------------- the pictures and the voice for the writer's lines
DIRECTOR_SYSTEM = """You are the picture and voice director of a long explainer video. A friendly cartoon guide called {character} appears in many pictures. The narration was written by someone else: you do NOT write, change, shorten or add narration. For each numbered line you only decide how it looks and sounds.

{facts}

For every numbered line return one entry with the same `n`:
- `delivery`: a short director's note in English for the voice (for example "curious, warm storytelling", "hushed and amazed", "playful and teasing", "a calm, serious storyteller"). Keep it the same across neighbouring lines and change it when the emotion changes. Dialogue spoken by a character is read by the same narrator voice, so note the feeling (for example "a worried whisper").
- `image_prompt`: ONE dense English sentence describing what is visible in the picture for that line: the place, the objects and props, the lighting and the composition. Show what the line is about, big and clear. Follow the story: the setting, the people and the objects must match what the lines say. Change the place when the story moves, and vary the shots (wide, close-up, from above). Use a clear visual metaphor for abstract ideas. Never ask for written words, numbers, logos or real people's faces. Never a living room or a TV or screen showing the subject. {picture_rules}
- `bink`: "none" in most beats. {character} is shown ONLY where he is needed: when he speaks to the viewer, explains or points something out, or reacts at a key moment (a surprise, a joke, a question). Then give one English phrase for what he does and feels (for example "points at the cave painting with an amazed face"). Never in story scenes, scenery, close-ups of the subject, diagram pictures or scenes about real people and events: the story itself is the picture there. At most 2 of every 10 beats, and never in two beats in a row.
- `impact`: true for the single biggest reveal of this section (at most one line), otherwise false.
- `media`: "image" (a cartoon picture, the normal case), "stock" (a real video clip on a TV next to {character}) or "diagram" (a real drawing or diagram of the thing). Use "diagram" when the viewer must see what something really looks like or how it is built; use "stock" for something real that moves and is easy to find on a free stock-video site (a place, ruins, nature, the sky). Aim for about one line in four (at most one in three), never two in a row; a video with no real footage or diagram at all is wrong. Story scenes, dialogue and {character}'s actions are always "image".
- `stock_query`: for a stock or diagram line ONE or TWO plain English words used as tags (for example "old book", "human heart"); empty otherwise.
- `show_label`: for the ONE line of this section that states its most important fact (never in the first section), 2 to 4 plain words that name that fact; empty for every other line.
A line may end with (WRITER'S PICTURE: ...): then its `image_prompt` shows exactly that moment and only adds the details (place, era, light, people, composition). A line with (WRITER'S VOICE: ...) keeps that feeling in `delivery`.
Also return the section's `mood`: one of {moods} (a curious opening = light, a calm explanation = calm, danger or mystery = dark, a big wonder = epic).

The picture's world: {setting}.
Return one JSON object only: {{"mood": "...", "beats": [...]}} with exactly the lines given."""

SHORT_DIRECTOR_NOTE = (
    "\nTHIS IS A VERTICAL YOUTUBE SHORT: `media` is always \"image\" and `show_label` is always empty. "
    "Each picture is a tall 9:16 frame with one strong subject, large and close, readable on a phone."
)

SETTING_SYSTEM ="You describe the look of the pictures of a video. Reply with one JSON object {\"setting\": \"...\"}: ONE English sentence (Latin letters): FIRST the exact era and place of the story and what belongs to that time (clothes, buildings, tools, technology; for a story about the past, say so plainly and add that nothing modern appears), THEN the colour mood and the kinds of places the pictures travel through, never one single room."


class Direction(BaseModel):
    n: int
    delivery: str = "curious, warm storytelling"
    image_prompt: str = ""
    bink: str = "none"
    impact: bool = False
    media: str = "image"
    stock_query: str = ""
    show_label: str = ""


class SectionDirection(BaseModel):
    mood: str = ""
    beats: list[Direction]


class Setting(BaseModel):
    setting: str


def _check(items: list[Direction], wanted: int) -> str:
    if sorted(item.n for item in items) != list(range(1, wanted + 1)):
        return f"Return exactly {wanted} entries with n from 1 to {wanted}."
    if any(not item.image_prompt.strip() for item in items):
        return "Every entry needs an `image_prompt`."
    if any(DEVANAGARI.search(item.image_prompt) or DEVANAGARI.search(item.bink) or DEVANAGARI.search(item.delivery) for item in items):
        return "`image_prompt`, `bink` and `delivery` must be in English (Latin letters)."
    return ""


def build(
    agent: StoryAgent, text: str, language: str, character: str, progress: Callable[[int, int, str], None] | None = None,
    checkpoint: dict | None = None, save: Callable[[dict], None] | None = None, short: bool = False, no_character: bool = False,
) -> dict:
    """The script of the studio ({'title', 'title_hindi', 'hook', 'setting', 'mood', 'health', 'sections': [...]}) made from the pasted text. Narration is not changed.
    `checkpoint`/`save` keep the finished sections, so a stop (for example a quota pause) continues instead of starting over."""
    parts = checkpoint if checkpoint is not None else {}
    parts.setdefault("sections", {})
    parsed = parse(text, format_hint="short" if short else "long")
    if not parsed["setting"]:
        if "setting" not in parts:
            plan = "\n".join(f"- {section['heading']}" for section in parsed["sections"])
            parts["setting"] = clean(_ask(agent, SETTING_SYSTEM, f"Video: {parsed['title']}\nSections:\n{plan}", Setting, temperature=0.5).setting)
            if save:
                save(parts)
        parsed["setting"] = parts["setting"]
    default_mood = parsed["mood"] if parsed["mood"] in MUSIC_MOODS else get_config().explainer_music
    system = DIRECTOR_SYSTEM.format(character=character, facts=FACTS, moods=", ".join(MUSIC_MOODS), setting=parsed["setting"], picture_rules=PICTURE_RULES)
    if short:
        system += SHORT_DIRECTOR_NOTE
    if no_character:
        system += channels.NO_CHARACTER_RULE
    sections: list[dict] = []
    total = len(parsed["sections"])
    for index, section in enumerate(parsed["sections"], start=1):
        if progress:
            progress(index - 1, total, section["heading"])
        lines = [beat["text"] for beat in section["beats"]]
        if str(index) in parts["sections"]:
            saved = parts["sections"][str(index)]
            sections.append({"heading": section["heading"], "summary": "", "mood": section_mood(saved["mood"], default_mood), "beats": saved["beats"]})
            continue
        numbered = "\n".join(
            f"{n}. {beat['text']}" + (f" (WRITER'S PICTURE: {beat['picture']})" if beat.get("picture") else "") + (f" (WRITER'S VOICE: {beat['voice']})" if beat.get("voice") else "")
            for n, beat in enumerate(section["beats"], start=1)
        )
        context = "\n".join(f"- {other['heading']}" for other in parsed["sections"])
        user = f"VIDEO: {parsed['title']}\nALL SECTIONS:\n{context}\n\nDIRECT SECTION {index} of {total}: \"{section['heading']}\"\nLINES:\n{numbered}"
        result: SectionDirection | None = None
        problem = ""
        for _ in range(2):
            result = _ask(agent, system, user + (f"\nFix this: {problem}" if problem else ""), SectionDirection, temperature=0.4)
            problem = _check(result.beats, len(lines))
            if not problem:
                break
        if problem or result is None:
            raise RuntimeError(f"Section {index} ({section['heading']}) could not be directed: {problem}")
        directions = {item.n: item for item in result.beats}
        beats = []
        written = [n for n, beat in enumerate(section["beats"], start=1) if beat["impact"] and n > 1]  # the writer's own big reveal wins; otherwise the director's first one
        reveal = written[0] if written else next((n for n in sorted(directions) if directions[n].impact and n > 1), 0)
        for n, beat in enumerate(section["beats"], start=1):
            d = directions[n]
            beats.append({
                **({"speaker_hint": beat["speaker"]} if beat.get("speaker") else {}),
                **({"parallax": beat["parallax"]} if beat.get("parallax") else {}),  # the writer's own depth direction for this line
                **({"layers": beat["layers"]} if beat.get("layers") else {}),
                "text": beat["text"], "delivery": beat.get("voice") or clean(d.delivery) or "curious, warm storytelling",
                "image_prompt": f"{beat['picture'].rstrip('.')}. {clean(d.image_prompt)}" if beat.get("picture") else clean(d.image_prompt),  # the writer's own picture comes first
                "bink": "none" if not d.bink or d.bink.strip().lower() in ("none", "no", "n/a", "") else clean(d.bink),
                "impact": n == reveal, "pause_before": max(0.6 if n == 1 else 0.0, beat.get("pause", 0.0)),
                "show_label": clean(d.show_label)[:40] if n > 1 else "",
                **({"media": beat["media"], "stock_query": beat["stock_query"], "writer_media": True} if beat.get("media") else  # the writer asked for real footage / a diagram here: it wins
                   {"media": d.media if d.media in ("stock", "diagram") and clean(d.stock_query) else "image", "stock_query": clean(d.stock_query) if d.media in ("stock", "diagram") else ""}),
            })
        mood = section["mood"] if section["mood"] in MUSIC_MOODS else section_mood(result.mood, default_mood)
        sections.append({"heading": section["heading"], "summary": "", "mood": mood, "beats": beats})
        parts["sections"][str(index)] = {"mood": mood, "beats": beats}
        if save:
            save(parts)
    if progress:
        progress(total, total, "")
    finish_sections(sections, short)
    moods = [section["mood"] for section in sections]
    return {
        "title": parsed["title"], "title_hindi": parsed["title_hindi"], "hook": sections[0]["beats"][0]["text"], "setting": parsed["setting"],
        "mood": default_mood if parsed["mood"] in MUSIC_MOODS else max(set(moods), key=moods.count), "health": parsed["health"], "sections": sections, "imported": True,
        **({"hook_title": parsed["hook_title"]} if parsed.get("hook_title") else {}),
        **({"written_cast": parsed["characters"]} if parsed.get("characters") else {}),
        **({"objects": parsed["objects"]} if parsed.get("objects") else {}),
        **({"publish_package": parsed["publish_package"]} if parsed.get("publish_package") else {}),
    }
