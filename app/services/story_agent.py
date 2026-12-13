import json
import time

import httpx

from ..config import PROJECT_ROOT
from ..schemas import StoryPackage, YouTubeMetadata
from .chat_api import GROQ_URL, chat_json
from .formats import StoryFormat, get_format

SECONDS_PER_BEAT = 5.0
SCRIPT_MODE_CHARS = 400  # a topic this long is the creator's own script, not just an idea

SCRIPT_MODE = (
    "The creator supplied a complete script below. Do NOT invent a different story. Keep its characters, the order of events, its key lines, "
    "its twist and its final line (spoken straight to the viewer) faithfully. Turn it into beats: rewrite each line as natural spoken {language} of "
    "{beat_words} words per beat (a sentence may be split across beats) and give lines a character speaks in the first person to that character. "
    "Tighten the wording where needed so the whole thing fits the requested length. Follow the creator's own notes on the title, the voice "
    "(for example a heavy, emotional voice and a pause before the twist: use pause_before for that) and the visuals. "
    "Ignore hashtags and platform tips; never speak them. If the creator gave a title, use it (shortened to a 3-7 word {hook_language} hook) as hook_title."
)

SYSTEM_PROMPT = """You are the head writer of a {channel}. Your reels make people watch to the very last second and share them. You write the complete production script: every spoken line (who speaks and how) plus the illustration for every beat.

{story_block}

SPOKEN LANGUAGE (field `text`)
- {spoken_rules}
- Use DIALOGUE in the proportion the story type above asks for: characters speak in the first person with real emotion. Do not add "he said" tags to a dialogue beat: the speaker's voice already shows who is talking. The narrator (speaker "narrator") links scenes and builds tension.
- Each beat is {beat_words} spoken words (about 4-5 seconds). A long sentence may be split across two beats. Keep the whole script tight: total spoken length must fit the requested duration.
- Example of the rhythm only (short spoken lines, concrete detail; match the mood of the story type above; do NOT reuse this story):
{example}

DELIVERY (field `delivery`, English)
- A short, concrete director's note for the voice actor that matches exactly what is happening in that line: the emotion, the energy and the pace, e.g. "calm, warm storytelling", "hushed and ominous, slowing down", "bewildered, voice rising", "stern, low and measured", "shocked whisper", "panicked and breathless, fast", "gentle, wise, reflective", "smug and boastful". Characters speak in their own personality, a frightened old man differs from a confident tycoon. Keep the same note across consecutive beats and change it whenever the emotion changes.
- Default narrator direction for this story type: {delivery_hint}.
- `pause_before` (seconds): 0.6-0.9 right before the big reveal / punchline and before the final line, 0.3 at scene changes, otherwise 0.

VISUALS (all English)
- One beat = one image shown for about 4-5 seconds (the editor adds extra cuts inside longer beats). `visual_prompt` is one dense sentence describing the frozen dramatic moment: who, what they are doing, facial expression, camera angle, lighting and key props. Vary the shots (extreme close-up on eyes, wide establishing shot, low angle, over-the-shoulder, top-down, silhouette against light). Never repeat the same composition twice in a row.
- Tell the story visually: symbolic objects, shadows and silhouettes where they fit the mood, a diagram or cutaway when something is being explained, and a final symbolic image for the ending.
- `new_image`: true for every beat. Every spoken line needs its own distinct visual moment; never stretch one still picture across multiple lines.
- `impact`: true on 3-5 big beats (the hook, the twist or punchline, the climax, the final line).
- `character_ids`: the characters visible in the picture. `environment`, `emotion`, `camera_direction`: a few words each.

CHARACTERS
- 2-4 characters. `appearance_en`: one dense sentence with age, face, skin tone, build, hair/beard, exact clothing and colours, and one signature accessory, enough for an illustrator to redraw the same person in every image. `gender` and `age_group` decide their voice. {names_rule}

TITLE
- `hook_title`: {hook_rule} `hook_highlight`: one word from it to highlight.
- `moral`: the lesson in one {language} sentence.

Return only JSON matching the schema."""

POLISH_PROMPT = """You are a ruthless script doctor for viral {language} story shorts. You receive a draft production script as JSON. Return an improved version as JSON with the same schema and about the same number of beats.

Fix, in this order:
1. HOOK: make beat 1 impossible to scroll past (instant curiosity gap or suspense).
2. Cut filler, repetition and generic lines. Replace them with concrete, surprising details.
3. Make the {language} sound like a real person talking (not translated, not bookish). Shorten long lines to {beat_words} words.
4. Make dialogue feel emotional and distinct per character; remove "he said" tags from dialogue beats.
5. Sharpen the payoff for this story type: {polish_focus}.
6. Check logic and continuity: nothing contradicts, every beat adds a fact or an emotion.
7. Keep `delivery` notes consistent across consecutive beats; keep 3-5 `impact` beats; keep the story type's structure and tone; keep `visual_prompt` cinematic, specific and varied, consistent with the characters' `appearance_en`.
8. RETENTION & MONETIZATION SAFETY: Ensure the ending punchline or twist makes viewers watch again or spark comments (>85% retention). Keep content 100% advertiser-friendly (zero slurs, no graphic gore, safe for Green Dollar monetization).
Do not add commentary. Return only the JSON."""


METADATA_PROMPT = """You are a YouTube Shorts growth editor for an English story-time channel aimed at viewers in the USA, UK, Canada and Australia. You receive the script of one finished Short and write the upload metadata in English.

TITLES (`titles`, exactly 3 options, each under 50 characters, ending with #Shorts)
- Option 1: a punchy curiosity hook with one fitting emoji + #Shorts (under 50 chars so mobile screens never truncate it).
- Option 2: an irresistible question the video answers + #Shorts.
- Option 3: a bold claim or shocking revelation + #Shorts.
- Never reveal the twist or the ending. Promise a payoff. No clickbait lies, no ALL CAPS shouting.

DESCRIPTION (`description`)
- Lines 1-2 are what viewers see before "more": a strong hook that repeats the video's core curiosity (not the twist).
- Then 2-3 short sentences teasing the story without spoiling the ending.
- Then one engagement question for the comments, and a short call to like, share and subscribe.
- Then a line of 3-5 hashtags (always include #Shorts, #Story, #Viral).
- Then a short line "Topics:" with a few keywords that people really search.
- Add an altered-content transparency note at the bottom: "[Made with AI assistance - Creative storytelling & animation compliant with YouTube guidelines]".
- Plain text, no markdown, no emojis beyond one or two.

HASHTAGS (`hashtags`): 5 items, each starting with #, mixing broad (#Shorts, #Storytime) and specific to this story.
TAGS (`tags`): 12-15 English search keywords, no # sign; the combined length must stay under 450 characters.
PINNED COMMENT (`pinned_comment`): one thought-provoking question or dilemma that compels viewers to comment (e.g. "What would YOU do in his place? 👇").
THUMBNAIL TEXT (`thumbnail_text`): at most 4 words, English, high curiosity.

Return only JSON matching the schema."""


def load_video_rules() -> str:
    rules_file = PROJECT_ROOT / "docs" / "VIDEO_RULES.md"
    if not rules_file.exists():
        rules_file = PROJECT_ROOT / "rules.md"
    if rules_file.exists():
        try:
            content = rules_file.read_text(encoding="utf-8").strip()
            if content:
                return (
                    "\n\nCREATOR CONTENT & VIDEO PRODUCTION GUIDELINES (from VIDEO_RULES.md):\n"
                    f"{content}\n"
                    "\nEXECUTION NOTE: Follow the above guidelines as creative compass and quality standards to ensure high retention and monetization compliance. Maintain natural storytelling flow without mechanical over-rigidity.\n"
                )
        except Exception:
            return ""
    return ""


HINDI_EXAMPLE = """  नैरेटर: सऊदी के एक शेख ने दस फीट लंबा अजगर पाल रखा था।
  नैरेटर: वो उसे अपने बच्चे की तरह प्यार करता था।
  नैरेटर: फिर एक दिन अचानक, उस अजगर ने खाना-पीना सब छोड़ दिया।
  शेख: डॉक्टर साहब, मेरा दोस्त मर रहा है... कुछ कीजिए!
  एक्सपर्ट: सावधान हो जाइए। ये भूखा रहकर आपको निगलने की तैयारी कर रहा है।"""
ENGLISH_PARTS = {
    "channel": "viral English-language short-video channel for a global audience (USA, UK, Canada, Australia)",
    "spoken_rules": (
        "Natural spoken English exactly as people talk: simple, vivid, conversational, never bookish or translated, and no slang that only one country understands. "
        "Short punchy sentences; mix quick hits with one longer sentence for rhythm. Write numbers, symbols and abbreviations the way they are said aloud "
        '("ten feet", "fifty dollars") so the voice reads them correctly.'
    ),
    "example": """  narrator: A sheikh in Saudi Arabia kept a ten-foot python as his pet.
  narrator: He loved it like his own child.
  narrator: Then one day, out of nowhere, the python stopped eating.
  sheikh: Doctor, please... my friend is dying. Do something!
  expert: Be careful. It is not sick. It is starving itself so it can swallow you.""",
    "names_rule": 'Use names that are easy to say for an international English-speaking audience (for example "Sheikh Rashid", "Maya", "Mr. Cole").',
    "hook_rule": 'a 3-6 word curiosity hook in English, like "The Trap Nobody Saw Coming".',
    "beat_words": "8-14", "hook_language": "English",
}
HINDI_PARTS = {
    "channel": "viral Hindi short-video channel for Indian viewers",
    "example": HINDI_EXAMPLE,
    "names_rule": 'Use Roman-script names (for example "Sheikh Rashid", "Ramesh", "Meera").',
    "hook_rule": 'a 3-6 word curiosity hook in Roman Hindi (Hinglish), like "Pyaar ka ek khatarnaak jaal".',
    "beat_words": "9-15", "hook_language": "Roman Hindi (Hinglish)",
}


def localize(text: str, language: str = "English") -> str:
    """Fill the language placeholders of a prompt. English gets the wording the prompts always had; Hindi gets everyday Hinglish in Devanagari, like the long videos."""
    from .explainer_story import LANGUAGE_RULES  # the same wording rules as the long videos (imported here: that module imports this one)

    parts = dict(ENGLISH_PARTS)
    if language == "Hindi":
        parts.update(HINDI_PARTS)
        parts["spoken_rules"] = LANGUAGE_RULES["hi"] + " Short punchy sentences; mix quick hits with one longer sentence for rhythm."
    parts["language"] = language
    for key, value in parts.items():
        text = text.replace("{" + key + "}", value)
    return text


def build_system_prompt(fmt: StoryFormat, language: str = "English") -> str:
    base = localize(SYSTEM_PROMPT.replace("{story_block}", fmt.story_block).replace("{delivery_hint}", fmt.delivery_hint), language)
    rules = load_video_rules()
    if rules:
        base += rules
    return base


def build_polish_prompt(fmt: StoryFormat, language: str = "English") -> str:
    return build_system_prompt(fmt, language) + "\n\n" + localize(POLISH_PROMPT.replace("{polish_focus}", fmt.polish_focus), language)


WORDS_PER_SECOND = 2.3  # measured on finished videos: spoken words per second including pauses and delivery pace


HINDI_WORDS_PER_SECOND = 1.7  # measured on the Hindi long videos: Gemini's Hindi voice speaks about 1.5-1.8 words a second including pauses


def word_budget(duration: int, language: str = "English") -> tuple[int, int]:
    """(target, ceiling) for the number of spoken words that fits a video of this length."""
    if language == "Hindi":
        return round(duration * HINDI_WORDS_PER_SECOND), round(duration * 2.0)
    return round(duration * WORDS_PER_SECOND), round(duration * 2.6)


def is_script(topic: str | None) -> bool:
    return bool(topic) and len(topic or "") >= SCRIPT_MODE_CHARS


def creator_brief(topic: str | None, fmt: StoryFormat, language: str = "English") -> str:
    """What the creator asked for: a whole script to follow, an idea or instructions, or nothing (the type's own idea)."""
    if is_script(topic):
        return f"CREATOR SCRIPT. {localize(SCRIPT_MODE, language)}\n\n{topic}\n\nTopic or instructions from the creator: see the script above."
    return f"Topic or instructions from the creator: {topic or 'none given, so choose ' + fmt.topic_hint}."


FAITHFUL = (
    "The creator's own script is the source of truth: keep its story, events, twist and final line exactly; "
    "only improve the spoken {language}, rhythm, delivery notes and visuals.\n\n"
)  # {language} is filled in by localize()


GROQ_LIMITS = {"reasoning_effort": "low", "max_completion_tokens": 6000}  # keeps each request small, so the free per-minute token limit lasts longer


class StoryAgent:
    _gemini_skip_until = 0.0  # monotonic time until which Gemini is skipped (shared by all agents) after it failed while a backup exists

    def __init__(self, gemini_key: str, gemini_model: str, groq_key: str = "", groq_model: str = "", backup_models: list[str] | None = None) -> None:
        self.gemini_key = gemini_key
        self.gemini_model = gemini_model
        self.groq_key = groq_key
        self.groq_model = groq_model
        self.backup_models = [m for m in (backup_models or []) if m and m != gemini_model]  # other Gemini models (each has its own free quota), tried before Groq

    def _json(self, system: str, user: str, schema: dict, *, temperature: float, timeout: int) -> str:
        """Gemini first, then the other Gemini models in `backup_models`; when every one is overloaded or out of quota, the same request goes to Groq (if a key is set)."""
        if self.backup_models:
            errors = []
            for model in (self.gemini_model, *self.backup_models):
                try:
                    return self._gemini_json(system, user, schema, temperature=temperature, timeout=timeout, attempts=2, model=model)
                except RuntimeError as exc:
                    if "GEMINI_API_KEY is empty" in str(exc):
                        raise
                    errors.append(f"{model}: {str(exc)[:90]}")
            if not self.groq_key:
                daily = all("daily" in error.lower() or "per day" in error.lower() for error in errors)
                raise RuntimeError(("Every Gemini model has used up its free daily quota" if daily else "Every Gemini model is overloaded right now") + " (" + "; ".join(errors) + ")")
        if self.groq_key and time.monotonic() < StoryAgent._gemini_skip_until:
            gemini_error: RuntimeError | None = RuntimeError("Gemini was overloaded a moment ago")
        else:
            try:
                return self._gemini_json(system, user, schema, temperature=temperature, timeout=timeout, attempts=2 if self.groq_key else 4)
            except RuntimeError as exc:
                if not self.groq_key or "GEMINI_API_KEY is empty" in str(exc):
                    raise
                gemini_error = exc
                StoryAgent._gemini_skip_until = time.monotonic() + 300  # Gemini is busy or out of quota: the next calls go straight to Groq for a few minutes
        if gemini_error is not None:
            note = "\n\nReply with one JSON object only that follows this JSON schema:\n" + json.dumps(schema, ensure_ascii=False)
            try:
                return chat_json(GROQ_URL, self.groq_key, self.groq_model or "openai/gpt-oss-120b", system + note, user, "Groq", extra=GROQ_LIMITS)
            except RuntimeError as groq_error:
                raise RuntimeError(f"Gemini failed ({gemini_error}); the Groq backup failed too ({groq_error})") from groq_error

    def _gemini_json(self, system: str, user: str, schema: dict, *, temperature: float, timeout: int, attempts: int = 4, model: str = "") -> str:
        if not self.gemini_key:
            raise RuntimeError("GEMINI_API_KEY is empty. Create a key at aistudio.google.com and put it in .env")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model or self.gemini_model}:generateContent"
        schema_text = json.dumps(schema, ensure_ascii=False)
        use_schema_field = True
        last_detail = ""
        for attempt in range(attempts):
            generation: dict = {"responseMimeType": "application/json", "temperature": temperature}
            prompt = user
            if use_schema_field:
                generation["responseJsonSchema"] = schema
            else:
                prompt = f"{user}\n\nReturn JSON that validates against this JSON schema:\n{schema_text}"
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": generation,
            }
            try:
                response = httpx.post(url, headers={"x-goog-api-key": self.gemini_key}, json=body, timeout=timeout)
            except httpx.HTTPError as exc:
                last_detail = str(exc)
                if attempt < attempts - 1:
                    time.sleep(5 * (attempt + 1))
                continue
            if response.status_code == 429 and "PerDay" in response.text:
                raise RuntimeError("Gemini's free daily quota for this model is used up (it resets daily)")
            if response.status_code in (429, 500, 503):
                last_detail = f"{response.status_code}: {response.text[:300]}"
                if attempt < attempts - 1:
                    time.sleep(15 * (attempt + 1))
                continue
            if response.status_code == 400 and use_schema_field:
                use_schema_field = False  # this API version rejected the schema field; fall back to a prompt-embedded schema
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"Gemini story request failed ({response.status_code}): {response.text[:500]}")
            parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            text = "".join(part.get("text", "") for part in parts).strip()
            if text:
                return text
            last_detail = "empty response"
        raise RuntimeError(f"Gemini story request failed after retries: {last_detail}")

    def generate(self, *, topic: str | None, genre: str, duration: int, recent_titles: list[str], language: str = "English") -> StoryPackage:
        fmt = get_format(genre)
        beat_count = max(6, min(60, round(duration / SECONDS_PER_BEAT)))
        target_words, ceiling_words = word_budget(duration, language)
        request = (
            f"Write a {fmt.label} short video of about {duration} seconds with about {beat_count} beats. "
            f"The narration and dialogue together must total about {target_words} {language} words and never more than {ceiling_words}: "
            f"that is what fits {duration} seconds once pauses and the pace of speech are counted, and the video must not run longer. "
            f"{creator_brief(topic, fmt, language)} "
            f"Avoid similarity to these recent titles: {', '.join(recent_titles[-10:]) or 'none'}."
        )
        schema = StoryPackage.model_json_schema()
        draft_text = self._json(build_system_prompt(fmt, language), request, schema, temperature=0.9, timeout=900)
        try:
            draft = StoryPackage.model_validate_json(draft_text)
        except ValueError as exc:
            raise RuntimeError(f"Model returned invalid structured story JSON: {exc}") from exc
        try:
            polished_text = self._json(
                build_polish_prompt(fmt, language),
                f"Target length: about {duration} seconds, about {beat_count} beats, about {target_words} words and never more than {ceiling_words}.\n\n"
                f"{localize(FAITHFUL, language) if is_script(topic) else ''}DRAFT SCRIPT:\n{draft_text}",
                schema, temperature=0.6, timeout=900,
            )
            story = StoryPackage.model_validate_json(polished_text)
            if len(story.beats) < max(4, round(len(draft.beats) * 0.7)):
                story = draft
        except (RuntimeError, ValueError):
            story = draft
        known = {character.character_id for character in story.characters}
        for beat in story.beats:
            beat.character_ids = [item for item in beat.character_ids if item in known]
            if beat.speaker != "narrator" and beat.speaker not in known:
                beat.speaker = "narrator"
        return story


METADATA_PROMPT_HINDI = """You are a YouTube Shorts growth editor for a Hindi story-time channel. You receive the script of one finished Short and write the upload metadata.

TITLES (`titles`, exactly 3 options, each at most 70 characters)
- Option 1: Hinglish (Roman letters) curiosity hook with one fitting emoji.
- Option 2: Devanagari Hindi version with a different angle.
- Option 3: A question or a bold claim in Hinglish.
- Never reveal the twist or the ending. Promise a payoff. No clickbait lies, no ALL CAPS shouting. Use everyday words (किस, साइंस, ब्रेन), never textbook Hindi.

DESCRIPTION (`description`)
- Lines 1-2 are what viewers see before "more": a strong hook that repeats the video's core curiosity (not the twist).
- Then 2-3 short sentences teasing the story in Hindi (Devanagari) without spoiling the ending.
- Then one engagement question for the comments, and a short call to like, share and subscribe.
- Then a line of 3-5 hashtags (always include #Shorts and #Hindi).
- Then a short line "Topics:" with a few Hinglish and Hindi keywords that people really search.
- Add an altered-content transparency note at the bottom: "[Made with AI assistance - Creative storytelling & animation compliant with YouTube guidelines]".
- Plain text, no markdown, no emojis beyond one or two.

HASHTAGS (`hashtags`): 5 items, each starting with #, mixing broad (#Shorts, #HindiKahani) and specific to this story.
TAGS (`tags`): 12-15 search keywords (Hinglish and Hindi), no # sign; the combined length must stay under 450 characters.
PINNED COMMENT (`pinned_comment`): one thought-provoking question or dilemma in Hinglish that makes viewers comment.
THUMBNAIL TEXT (`thumbnail_text`): at most 4 words, Hinglish, high curiosity.

Return only JSON matching the schema."""


def metadata_prompt(language: str = "English") -> str:
    return METADATA_PROMPT_HINDI if language == "Hindi" else METADATA_PROMPT


def metadata_request(story: dict) -> str:
    """The user message for the YouTube-details writer: the finished script, in short."""
    script = {
        "title": story.get("title"), "hook_title": story.get("hook_title"), "moral": story.get("moral"),
        "summary": story.get("summary"), "characters": [c.get("name") for c in story.get("characters", [])],
        "lines": [beat.get("text") for beat in story.get("beats", [])],
    }
    return "SCRIPT OF THE SHORT:\n" + json.dumps(script, ensure_ascii=False)


def parse_metadata(text: str) -> YouTubeMetadata:
    try:
        meta = YouTubeMetadata.model_validate_json(text)
    except ValueError as exc:
        raise RuntimeError(f"Model returned invalid YouTube metadata: {exc}") from exc
    meta.titles = [title.strip() for title in meta.titles][:3]
    meta.hashtags = [tag if tag.startswith("#") else "#" + tag.lstrip("#") for tag in (t.strip().replace(" ", "") for t in meta.hashtags) if tag]
    kept, size = [], 0
    for tag in (t.strip().lstrip("#") for t in meta.tags):
        if tag and size + len(tag) + 1 <= 480:
            kept.append(tag)
            size += len(tag) + 1
    meta.tags = kept
    return meta
