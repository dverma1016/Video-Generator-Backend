"""Story types ("formats"), visual styles and narrator voices a video can be made with."""
from dataclasses import dataclass, replace

DEFAULT_FORMAT = "topic"  # no story type to choose: the video follows the topic the user gives
AUTO = "auto"

STYLE_SUFFIX = (
    " Vertical 9:16 portrait frame (1080x1920), full-bleed composition, subjects large and readable on a phone, the main action in the middle of the frame with space at the top and bottom. No text, no captions, no logos, no watermark."
)

# key -> (label shown in the app, prompt text given to the image model)
VISUAL_STYLES: dict[str, tuple[str, str]] = {
    "cinematic_anime": (
        "Cinematic animated film",
        "Premium 2D animated-film illustration: bold clean ink outlines, cel-shaded colour, rich cinematic lighting with strong "
        "contrast and depth, highly detailed painted backgrounds, expressive faces with clear emotion, dramatic composition.",
    ),
    "storybook": (
        "Soft storybook watercolour",
        "Soft hand-painted storybook illustration: gentle watercolour textures, warm pastel palette, rounded friendly character "
        "shapes, soft glowing light, cozy detailed backgrounds, tender expressive faces.",
    ),
    "cartoon_comedy": (
        "Bright comedy cartoon",
        "Bright exaggerated 2D cartoon: bouncy shapes, huge expressive eyes, saturated cheerful colours, funny over-the-top "
        "reactions, clean readable backgrounds, comic timing in every pose.",
    ),
    "comic": (
        "Comic book",
        "Bold comic-book illustration: thick black inks, halftone shading, dynamic camera angles, punchy saturated colours, "
        "expressive exaggerated faces, speed lines for motion.",
    ),
    "miniature": (
        "Indian miniature & epic",
        "Rich Indian miniature-painting inspired illustration: deep reds, blues and gold-leaf accents, intricate patterns and "
        "textiles, stylised faces with large eyes, flat ornate detail, glowing epic mythological mood.",
    ),
    "dark_graphic": (
        "Dark graphic novel",
        "Dark moody graphic-novel illustration: deep shadows, a limited cold palette with one glowing accent colour, heavy ink "
        "contrast, fog and silhouettes, unsettling atmosphere, suggestive rather than gory.",
    ),
    "pixar_3d": (
        "3D animated feature",
        "Polished 3D animated-feature look: soft global illumination, appealing stylised characters, glossy textures, shallow "
        "depth of field, warm cinematic colour grade.",
    ),
    "kids_cartoon": (
        "Bright kids cartoon",
        "Bright, cute 3D-style family cartoon in the look of popular kids' story channels: round friendly characters with big expressive "
        "eyes and simple rounded shapes, soft glossy textures, saturated happy colours, warm soft lighting, tidy colourful settings "
        "(a cosy home, a playground, a sunny garden, a classroom), clear emotions on every face and one clear action per picture.",
    ),
    "flat_explainer": (
        "Flat explainer",
        "Clean flat vector explainer illustration: bold simple shapes, a limited vibrant palette, clear icons and diagrams, "
        "generous negative space, a friendly guide character.",
    ),
    "realistic": (
        "Cinematic realistic",
        "Cinematic semi-realistic digital painting: dramatic film lighting, natural proportions, detailed textures, shallow "
        "depth of field, rich colour grade.",
    ),
}

MUSIC_MOODS = ("dark", "horror", "calm", "light", "epic")


@dataclass(frozen=True)
class StoryFormat:
    key: str
    label: str
    description: str
    story_block: str  # replaces the "THE STORY" section of the writer prompt
    polish_focus: str  # what the script doctor should protect for this type
    topic_hint: str  # what to invent when the user gives no topic
    visual: str  # default visual style key
    music: str  # sound-bed mood
    delivery_hint: str  # default performance direction for the narrator
    voice: str = "Algenib"  # narrator, chosen automatically from the story type
    pace: float = 1.1  # base speech speed for the story type
    accent: str = "boom"  # sound for the big moments: boom, sting, epic, rimshot, chime, ding or none


def _block(title: str, rules: str) -> str:
    return f"THE STORY ({title})\n{rules}"


FORMATS: dict[str, StoryFormat] = {f.key: f for f in [
    StoryFormat(
        "topic", "Follow the topic",
        "Makes the kind of video the topic asks for: a story, an explainer, a how-to or anything else, with no fixed twist or moral.",
        _block("follow the topic", """- Make exactly the kind of video the TOPIC asks for. Read the topic first and decide what it is (a true-feeling story, an explanation of facts, a how-to, a history or news explainer, a funny situation, a warning...), then use the structure that fits it. Do not add a twist, a moral or a life lesson unless the topic itself calls for one.
- Stay on the topic from the first line to the last: every beat is about it. Never drift to another subject.
- Structure: (1) HOOK: the most striking thing about the topic, in the first line. (2) The context the viewer needs, in a few lines. (3) The body: every beat gives a new fact, step, event or emotion. (4) An ending that fits the topic (the key takeaway, the result, or a last strong image).
- Only state facts you are confident are true and widely documented; say "lagbhag" (about) when a number is approximate. When the topic is a story, keep concrete people, places and details.
- Dialogue only where it helps, in about a quarter of the beats; a friendly guide character may appear when the topic is an explanation.
- `visual_prompt`s show what the topic is really about (its real subject, objects and places), not generic scenes."""),
        "staying on the topic, a strong hook and an ending that fits it",
        "a specific, interesting topic that people want to watch a short video about",
        "cinematic_anime", "calm", "natural, clear and engaging, matching the mood of the topic",
    ),
    StoryFormat(
        "suspense_twist", "Suspense + Twist",
        "A true-feeling anecdote with something odd, rising tension and a twist that reframes everything, ending with a life lesson.",
        _block("suspense with a twist", """- A short story that feels true: a concrete person in a concrete situation, with concrete details (names, numbers, places, objects, days passing).
- Structure: (1) HOOK: the very first line stops the scroll with a strange, dangerous or emotional fact and opens a question. (2) Setup. (3) Something odd that does not add up. (4) Escalation with ticking tension. (5) TWIST that recontextualises what we saw (the innocent thing was a threat / the kindness was a trap / the villain was right). (6) Emotional reaction. (7) A one-line LESSON spoken straight to the viewer ("aapko bhi ye seekh leni chahiye...") that connects the story to real life and ends on a punchy final line.
- One clear idea. Every beat gives a new fact or a new emotion. About 40% of beats are dialogue."""),
        "the hook, the twist reframing everything before it, and the one-line lesson",
        "a surprising, true-feeling anecdote or fable with a twist and a life lesson about relationships, trust, money, ego or work",
        "cinematic_anime", "dark", "calm, warm storytelling that turns hushed and tense",
    ),
    StoryFormat(
        "moral_fable", "Moral story (seekh)",
        "A simple, warm story about a choice and its consequence, ending with a clear lesson. Good for family audiences.",
        _block("moral story", """- A simple story with clear characters and one decision that matters: a person (or an animal) faces a temptation, a test or a mistake.
- Structure: (1) A gentle hook that shows the character and the problem in the first line. (2) Setup with one vivid detail. (3) The choice. (4) The consequence arrives, a little surprising. (5) Realisation. (6) The lesson, stated simply to the viewer in one memorable line.
- Warm, wise and unhurried but never boring. No cruelty. Dialogue in about a third of the beats."""),
        "a clear choice, a fair consequence and a memorable closing line",
        "a short moral story about honesty, kindness, greed, patience or gratitude, set in a village, a family or a small business",
        "storybook", "calm", "warm, wise, unhurried storytelling",
    ),
    StoryFormat(
        "horror", "Horror (darawani)",
        "Slow-building dread, a creeping detail that is wrong, and a chilling final line. Scary but not gory.",
        _block("horror", """- A believable setting (an old house, a night shift, a highway, a hostel, a village well) and ordinary people. Tell it as if it really happened.
- Structure: (1) HOOK: one unsettling line that promises something is wrong. (2) Normal life, with a single odd detail. (3) The detail repeats and grows. (4) Someone dismisses it. (5) The terrifying realisation. (6) A final line that leaves a chill.
- Dread comes from what is implied: sounds, shadows, small wrong details, silence. No gore, no violence on screen. Short sentences, slow rhythm, whispered lines.
- Dialogue is sparse and frightened. The narrator carries the mood."""),
        "creeping dread, the single wrong detail and a final line that chills",
        "a believable creepy story: a late-night encounter, an old house, a hostel, a highway or a village legend",
        "dark_graphic", "horror", "low, slow, hushed and unsettling, never shouting",
    ),
    StoryFormat(
        "comedy", "Comedy (hasi)",
        "A funny everyday situation that escalates, with a punchline ending. Light, quick and relatable.",
        _block("comedy", """- A relatable everyday situation (family, office, school, shopping, a wedding, a strict-parent moment) that goes more and more wrong.
- Structure: (1) HOOK: a funny, specific setup in the first line. (2) The plan. (3) First small mistake. (4) Escalation where each beat is funnier than the last (rule of three). (5) The biggest chaos. (6) A punchline last line, or a callback to the first line.
- Quick, snappy lines with comic timing and exaggerated reactions. Characters with clear quirks. Dialogue in about half of the beats. Keep it warm, never mean."""),
        "comic timing, escalation and a punchline that lands",
        "a funny, relatable situation with a family, office, school, shopping or wedding setting that escalates into chaos",
        "cartoon_comedy", "light", "playful, quick, with comic timing and exaggerated reactions",
    ),
    StoryFormat(
        "emotional", "Emotional (dil chhu lene wali)",
        "A heartfelt family or friendship story that builds to a moving, tear-bringing moment.",
        _block("emotional", """- A small, real human story: a parent and child, a grandparent, old friends, a sacrifice nobody noticed.
- Structure: (1) HOOK: a quiet line that makes the viewer lean in. (2) A simple everyday scene with one telling detail. (3) A misunderstanding or a silent struggle. (4) The reveal of what someone did out of love. (5) The tearful moment, written plainly. (6) A soft closing line that stays with the viewer.
- Understated, sincere, specific. No melodrama and no shouting. Let silence and small gestures carry the feeling. Dialogue in about 40% of the beats."""),
        "the quiet reveal, the sincere tearful moment and the soft last line",
        "a heartfelt story about a parent's sacrifice, a grandparent, a friendship or a small act of kindness that was never noticed",
        "storybook", "calm", "soft, sincere and gentle, with room to breathe",
    ),
    StoryFormat(
        "motivational", "Motivational (success journey)",
        "A struggle-to-breakthrough story that ends with a lesson that fires people up.",
        _block("motivational", """- A real-feeling journey: someone with nothing, a humiliating setback, a decision to keep going.
- Structure: (1) HOOK: the low point or a bold claim in the first line. (2) Where they started (concrete numbers and details). (3) The setback that should have ended it. (4) The turning decision. (5) The grind, shown in two or three sharp moments. (6) The breakthrough. (7) A lesson addressed to the viewer that makes them want to act today.
- Energetic, confident, specific. Avoid cliches like "never give up" unless the story earns them. Dialogue in about a third of the beats."""),
        "the low point, the turning decision and a lesson that makes the viewer want to act",
        "a struggle-to-success story about a small-town student, a street vendor, a failed founder or a late bloomer",
        "cinematic_anime", "epic", "energetic, confident and building in intensity",
    ),
    StoryFormat(
        "mystery", "Mystery / Detective",
        "A puzzle with fair clues and a clever reveal that makes viewers want to rewatch.",
        _block("mystery", """- A puzzle that can be solved from clues the viewer also sees: a missing object, an impossible alibi, a strange behaviour.
- Structure: (1) HOOK: the mystery stated in one gripping line. (2) The scene and the suspects. (3) Clue one, easy to miss. (4) A red herring. (5) Clue two that does not fit. (6) The detective's realisation. (7) The reveal that explains every clue, then a one-line wink at the viewer.
- Precise, clever, no cheating. Dialogue in about 40% of the beats, with a sharp detective voice."""),
        "fair clues, a red herring and a reveal that explains every clue",
        "a short detective puzzle: a locked room, a missing item, an impossible alibi or a strange habit that gives the culprit away",
        "comic", "dark", "sharp, curious and precise, then triumphant at the reveal",
    ),
    StoryFormat(
        "mythology", "Mythology & folk tales",
        "An original retelling in the spirit of world folk tales and myths: Aesop, Arabian Nights, Anansi, Panchatantra, village legends.",
        _block("folk tale", """- An original story told in the spirit of world folk tales: a clever minister and a king, a wise fool, animals who talk, a sage's test, a village legend. Do not retell a copyrighted modern work; do not mock any religion or sacred figure.
- Structure: (1) HOOK: a striking line about a king, a riddle or a curse. (2) The kingdom or the forest and its problem. (3) The first attempt that fails. (4) The clever idea. (5) The reversal. (6) A proverb-like moral in one line.
- A storyteller's voice, rhythmic and a little formal, with wit. Dialogue in about 40% of the beats."""),
        "wit, the clever reversal and a proverb-like closing line",
        "an original folk tale in the spirit of Aesop, the Arabian Nights or the Panchatantra about wit defeating pride or greed",
        "miniature", "epic", "a rich storyteller's voice, rhythmic with dry wit",
    ),
    StoryFormat(
        "kids", "Kids bedtime story",
        "A gentle, imaginative story with friendly animal characters and a soft lesson.",
        _block("kids bedtime story", """- A gentle story for children: friendly animals or a curious child, a small adventure, a kind solution.
- Structure: (1) A cosy hook that invites the child in ("ek tha chhota sa...") . (2) The character and what they want. (3) A small problem. (4) Help from a friend. (5) A happy solution. (6) A soft lesson and a goodnight line.
- Simple words, repetition and sound effects children enjoy, warm and slow. Nothing scary or violent. Dialogue in about half of the beats."""),
        "simplicity, warmth, a happy solution and a gentle goodnight line",
        "a gentle adventure of a small animal or curious child who learns to share, be brave, say sorry or ask for help",
        "storybook", "calm", "warm, slow and playful like a loving bedtime storyteller",
    ),
    StoryFormat(
        "facts", "Amazing facts / Explainer",
        "A surprising topic explained in a gripping way: a hook fact, a build-up of surprising facts and a mind-blowing payoff.",
        _block("explainer", """- Not a fictional story: it is a gripping explanation of one surprising topic (history, science, nature, money, the human body, a place, an invention). Only state facts you are confident are true and widely documented; avoid exact statistics you are unsure of and say "lagbhag" (about) when approximate.
- Structure: (1) HOOK: the most surprising fact, or a question the viewer can't resist. (2) Why it matters. (3) Three or four escalating surprising facts, each with a concrete detail or comparison. (4) A twist fact that changes how we see it. (5) A one-line takeaway or a question for the comments.
- Have one friendly recurring guide character (a curious kid, a wise owl, a presenter) who reacts and asks questions; only about a quarter of the beats are dialogue.
- `visual_prompt`s favour clear diagrams, comparisons, cutaways, maps and symbolic visuals that make the fact obvious at a glance."""),
        "factual accuracy, a hook fact, escalating surprises and a memorable takeaway",
        "one genuinely surprising, well-documented fact-based topic from science, history, nature, money or the human body",
        "flat_explainer", "light", "bright, curious and fast, with real excitement at the surprises",
    ),
    StoryFormat(
        "scam_alert", "Scam alert / Awareness",
        "A cautionary tale about a realistic fraud, showing how it works and how to stay safe.",
        _block("scam awareness", """- A realistic cautionary story about a common fraud (fake KYC call, OTP theft, fake job offer, investment group, parcel scam, digital arrest). It must teach people to spot and avoid it; never give a working recipe for committing fraud.
- Structure: (1) HOOK: someone loses something shocking in one line. (2) A normal day. (3) The call, message or offer that looks real. (4) The pressure and the red flags the victim ignores. (5) The moment the trap closes. (6) What to do instead: two or three clear, specific safety steps, spoken directly to the viewer, with a final one-line rule to remember.
- Tense but practical, never preachy. Dialogue in about 40% of the beats, including the scammer's smooth voice."""),
        "the red flags, the moment the trap closes and clear, practical safety steps",
        "a realistic cautionary tale about a common fraud such as a fake KYC call, OTP theft, fake job offer or investment group",
        "cinematic_anime", "dark", "tense and practical, then calm and clear when giving the safety steps",
    ),
]}

# Narrator, speaking pace and the sound used on big moments for each story type.
# Algenib (gravelly) is the studio's original narrator; the others suit the mood of their type.
_TUNING = {
    "topic": dict(voice="Algenib", pace=1.10, accent="ding"),
    "suspense_twist": dict(voice="Algenib", pace=1.10, accent="boom"),
    "moral_fable": dict(voice="Sadaltager", pace=1.05, accent="chime"),
    "horror": dict(voice="Algenib", pace=0.98, accent="sting"),
    "comedy": dict(voice="Puck", pace=1.20, accent="rimshot"),
    "emotional": dict(voice="Algenib", pace=1.00, accent="chime"),
    "motivational": dict(voice="Fenrir", pace=1.15, accent="epic"),
    "mystery": dict(voice="Orus", pace=1.08, accent="boom"),
    "mythology": dict(voice="Sadaltager", pace=1.05, accent="epic"),
    "kids": dict(voice="Achird", pace=1.00, accent="chime"),
    "facts": dict(voice="Charon", pace=1.15, accent="ding"),
    "scam_alert": dict(voice="Orus", pace=1.10, accent="boom"),
}
FORMATS = {key: replace(fmt, **_TUNING[key]) for key, fmt in FORMATS.items()}

LEGACY_GENRES = {
    "auto select": DEFAULT_FORMAT, "suspense": "suspense_twist", "twist ending": "suspense_twist", "moral story": "moral_fable",
    "horror": "horror", "comedy": "comedy", "emotional": "emotional", "mystery": "mystery",
}


def get_format(key: str | None) -> StoryFormat:
    """The story format for a stored key; older projects stored a plain genre word."""
    if key in FORMATS:
        return FORMATS[key]
    return FORMATS[LEGACY_GENRES.get((key or "").strip().lower(), DEFAULT_FORMAT)]


def style_key(chosen: str | None, fmt: StoryFormat) -> str:
    """The visual style to paint with: the user's pick, else the story type's default."""
    return chosen if chosen in VISUAL_STYLES else fmt.visual


def style_prompt(key: str) -> str:
    return VISUAL_STYLES.get(key, VISUAL_STYLES["cinematic_anime"])[1] + STYLE_SUFFIX


def catalog() -> dict:
    """What the create form needs to offer."""
    return {
        "formats": [
            {"key": f.key, "label": f.label, "description": f.description, "default_style": f.visual, "music": f.music, "voice": f.voice, "accent": f.accent}
            for f in FORMATS.values()
        ],
        "styles": [{"key": key, "label": label} for key, (label, _) in VISUAL_STYLES.items()],
        "default_format": DEFAULT_FORMAT,
    }
